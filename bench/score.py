#!/usr/bin/env python3
"""One short round of one measurement for several tools, in random order; appends JSON lines to
results/raw.jsonl. Run it many times under the lock, then read the medians with board.py.

  score.py keys   DATA QUERY TOOLS        type QUERY, delete it again (closed loop)
  score.py burst  DATA QUERY TOOLS        type QUERY at 30 ms per key, time the last key
  score.py stream RATE SECONDS TOOLS      type while lines arrive; SECONDS 0 = 2M lines, else endless
  score.py idle   DATA SECONDS TOOLS      CPU and wake-ups after load
  score.py quit   DATA KEY TOOLS          load, press KEY, press the quit key 3 ms later
  score.py quitload RATE - TOOLS          quit after 1 s of endless input
  score.py filter DATA QUERY TOOLS        cat DATA | tool --filter QUERY | cat, wall, CPU, memory
  score.py start  DATA - TOOLS            first paint only
TOOLS is comma separated; --rounds N repeats, --timeout S per step."""
import argparse, json, os, random, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import latency as L, tools as T
HERE = os.path.dirname(os.path.abspath(__file__))


def ns(**kw):
    d = dict(rows=40, cols=120, quiet=150, timeout=8, think=40, idle=0, interval=None, backspace=False, query="", stdin="pipe",
             keep_screens=False)
    d.update(kw); return argparse.Namespace(**d)


REF = {}


def interactive(tool, data, query, o, **kw):
    path = HERE + "/data/" + data
    a = ns(cmd=tool.argv, input=path, query=query, timeout=o.timeout, **kw)
    n = T.count_lines(path)
    exp = T.expected(tool, path, [query[:i] for i in range(len(query) + 1)])
    ref = None
    if tool.count_from is None and query and not a.interval:       # reference screens from two slow runs that agree
        k = (tool.name, data, query, a.backspace)
        if k not in REF:
            slow = argparse.Namespace(**{**vars(a), "quiet": 1500, "keep_screens": True})
            x, y = (L.tool_run(slow, tool, n, exp).get("screens") for _ in range(2))
            REF[k] = x if x and x == y else "unstable"
        ref = REF[k]
        if ref == "unstable": return dict(loaded=False, why="no stable reference screen")
    r = L.tool_run(a, tool, n, exp, ref)
    r.pop("screens", None)
    return r


def quit_scan(tool, data, key, o):
    path, a = HERE + "/data/" + data, ns(timeout=o.timeout)
    n = T.count_lines(path)
    s = L.Session(tool.argv, path, 40, 120, True)
    ok = lambda x: tool.counts(x) is not None and tool.counts(x)[0] == n if tool.count_from else tool.shows(x, "")
    r = {}
    try:
        r["loaded"] = s.settle(ok, int(150e6), L.now() + int(o.timeout * 1e9))[2]
        s.send(key.encode()); end = L.now() + 3_000_000
        while L.now() < end: s.pump(end)
    finally: r.update(s.close(tool.quit))
    return r


def quit_load(tool, rate, o):
    p = L.Producer(L.stream_file(), rate, True)
    s = L.Session(tool.argv, p, 40, 120)
    try:
        end = p.go() + int(1e9)
        while L.now() < end: s.pump(end)
    finally: r = s.close(tool.quit)
    return r


def filt(tool, data, query):
    src = subprocess.Popen(["cat", HERE + "/data/" + data], stdout=subprocess.PIPE)
    env = dict(T.clean_env(), HOME=L.private_home())
    t = L.now()
    p = subprocess.Popen(tool.filt + [query], stdin=src.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    sink = subprocess.Popen(["cat"], stdin=p.stdout, stdout=subprocess.DEVNULL)
    src.stdout.close(); p.stdout.close()
    # wait without reaping, so that the footprint of the dead process can still be read
    foot = None
    q = L.select.kqueue()
    try: q.control([L.select.kevent(p.pid, L.select.KQ_FILTER_PROC, L.select.KQ_EV_ADD, L.select.KQ_NOTE_EXIT)], 0)
    except OSError: pass
    else: q.control(None, 1, 60)
    wall = L.now() - t
    u = L.usage(p.pid)
    _, st, ru = os.wait4(p.pid, 0); p.returncode = st >> 8
    src.wait(); sink.wait()
    return dict(wall_ms=round(wall / 1e6, 2), cpu_ms=round((ru.ru_utime + ru.ru_stime) * 1e3, 1), exit=p.returncode,
                peak_rss_mb=round(ru.ru_maxrss / 1e6, 2), peak_footprint_mb=u and u[2] and round(u[2] / 1e6, 2))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what"); p.add_argument("x"); p.add_argument("y"); p.add_argument("tools")
    p.add_argument("--rounds", type=int, default=1); p.add_argument("--timeout", type=float, default=8)
    p.add_argument("--out", default=HERE + "/results/raw.jsonl")
    o = p.parse_args()
    ts = [T.TOOLS[t] for t in o.tools.split(",")]
    os.makedirs(os.path.dirname(o.out), exist_ok=True)
    for rnd in range(o.rounds):
        for t in random.sample(ts, len(ts)):
            load = os.getloadavg()[0]
            if o.what == "keys": r = interactive(t, o.x, o.y, o, backspace=True)
            elif o.what == "burst": r = interactive(t, o.x, o.y, o, interval=30)
            elif o.what == "start": r = interactive(t, o.x, "", o)
            elif o.what == "idle": r = interactive(t, o.x, "", o, idle=float(o.y))
            elif o.what == "stream": r = L.stream_run(ns(), t, float(o.x), float(o.y))
            elif o.what == "quit": r = quit_scan(t, o.x, o.y, o)
            elif o.what == "quitload": r = quit_load(t, float(o.x), o)
            elif o.what == "filter": r = filt(t, o.x, o.y)
            else: sys.exit("unknown measurement")
            rec = dict(what=o.what, x=o.x, y=o.y, tool=t.name, load=round(load, 2), at=int(time.time()), r=r)
            with open(o.out, "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            bad = r.get("loaded") is False or any(not k.get("ok", True) for k in r.get("keys", []))
            short = {k: v for k, v in r.items() if k not in ("keys", "screen", "modes_left_on", "tty_settings_restored")}
            print(t.name, "FAILED" if bad else "ok", json.dumps(short), " ".join("%s:%s" % (k.get("query", k.get("j")),
                  k.get("paint_ms", k.get("reflect_ms"))) for k in r.get("keys", [])), flush=True)
            if bad: print("   ", "\n    ".join([l for l in r.get("screen", []) if l.strip()][:3] + ["..."] + [l for l in r.get("screen", []) if l.strip()][-3:]))


if __name__ == "__main__": main()
