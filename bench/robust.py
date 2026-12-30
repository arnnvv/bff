#!/usr/bin/env python3
"""Hostile input and hostile terminals: robust.py CASE[,CASE...] TOOLS [--repeat N]
Prints one line per case and tool, and appends JSON to results/robust.jsonl.

bytes cases (the picker must hand a chosen line back byte for byte; filter mode too):
  badutf8  nul  crlf  nofinal  long10m
terminal cases:
  tiny       1x1 terminal: type a, Enter, must print the match
  storm      300 random resizes in 1.5 s while typing on 100k lines, then 40x120: right list?
  sigterm    SIGTERM 1 s into an endless input: exits? how fast? terminal restored?
  stale      loaded list, query and Enter in ONE write: is the line returned a match, and the best one?
  stale2m    the same on 2M lines
  staleload  the same 0.7 s into a 2M-line load"""
import json, os, random, signal, struct, subprocess, sys, tempfile, time
import fcntl, termios
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import latency as L, tools as T
HERE = os.path.dirname(os.path.abspath(__file__))
D = tempfile.mkdtemp(prefix="bffrobust")
LONG = b"start " + b"x" * 10_000_000 + b" needle"
#            input, query, line that must come back
BYTES = {"badutf8": (b"zzz\na\xffb\xc3(c\nyyy\n", b"b", b"a\xffb\xc3(c\n"),
         "nul": (b"zzz\na\0b\nyyy\n", b"b", b"a\0b\n"),
         "crlf": (b"zzz\r\nab\r\nyyy\r\n", b"b", b"ab\r\n"),
         "nofinal": (b"zzz\nyyy\nab", b"b", b"ab\n"),
         "long10m": (b"zzz\n" + LONG + b"\nyyy\n", b"needle", LONG + b"\n")}


def wait(s, ms):
    e = L.now() + int(ms * 1e6)
    while L.now() < e: s.pump(e)


def feed(s):
    for _, d in s.chunks: s.screen.feed(d)
    s.chunks = []


def show(b): return repr(b[:40]) + ("" if len(b) <= 40 else " (%d bytes)" % len(b))


def short(r): return {k: r[k] for k in ("exit_ms", "exit_code", "exit_via", "modes_left_on", "tty_settings_restored")}


def bytes_case(t, name):
    data, q, want = BYTES[name]
    f, o = D + "/in", D + "/out"
    open(f, "wb").write(data)
    r = {}
    if t.filt:
        try:
            t0 = time.time()
            p = subprocess.run(t.filt + [q], stdin=open(f, "rb"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=T.clean_env(), timeout=20)
            r["filter"] = "ok" if p.stdout == want else "WRONG exit %d %s %s" % (p.returncode, show(p.stdout), p.stderr.decode(errors="replace")[:120])
            r["filter_s"] = round(time.time() - t0, 2)
        except subprocess.TimeoutExpired: r["filter"] = "TIMEOUT 20 s"
    s = L.Session(t.argv, f, 40, 120, True, out=open(o, "wb"))
    wait(s, 3000 if name == "long10m" else 1000)
    s.send(q); wait(s, 3000 if name == "long10m" else 1000); feed(s)
    seen = [l for l in s.screen.text() if l.strip()]
    c = s.close(b"\r")
    got = open(o, "rb").read()
    r["pick"] = "ok" if got == want else "WRONG %s" % show(got)
    if got != want: r["screen"] = seen[:3] + ["..."] + seen[-3:]
    r.update(short(c)); return r


def tiny(t):
    o = D + "/out"
    open(D + "/in", "wb").write(b"zzz\nab\nyyy\n")
    s = L.Session(t.argv, D + "/in", 1, 1, True, out=open(o, "wb"))
    wait(s, 700); alive = not s.poll()
    if alive: s.send(b"a"); wait(s, 500)
    alive2 = not s.poll()
    feed(s); raw = s.screen.text()
    c = s.close(b"\r") if alive2 else s.close(b"")
    got = open(o, "rb").read()
    return dict(result="ok" if got == b"ab\n" else "WRONG " + show(got), alive_after_start=alive, alive_after_key=alive2, screen=raw, **short(c))


def storm(t, seed):
    path = HERE + "/data/paths-100k.txt"
    exp = T.expected(t, path, ["", "s", "sr", "srv"]); s = L.Session(t.argv, path, 40, 120, True)
    rnd = random.Random(seed); sizes = []; wait(s, 1500); feed(s)
    for i in range(300):
        rows, cols = rnd.randint(1, 60), rnd.randint(1, 200)
        try: fcntl.ioctl(s.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError: wait(s, 50); break       # the picker is gone, and with it the terminal
        if s.poll(): break
        if i in (50, 150, 250): sizes.append([rows, cols])
        s.screen.resize(rows, cols)
        if i in (50, 150, 250): s.send(b"srv"[i // 100:i // 100 + 1])
        wait(s, 5); feed(s)
    r = dict(alive=not s.poll())
    if r["alive"]:
        for rows in (41, 40):
            fcntl.ioctl(s.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 120, 0, 0)); feed(s); s.screen.resize(rows, 120); wait(s, 300)
        x, end = s.screen, L.now() + int(10e9)
        while True:                              # up to 10 s, so slow is not taken for lost
            wait(s, 700); feed(s)
            good = t.shows(x, "srv") and t.rows_ok(x, "srv") and (t.count_from is None or (t.counts(x) or (0,))[0] == exp["srv"])
            if good or L.now() > end: break
        r["result"] = "ok" if good else "WRONG screen"
        if not good: tx = [l for l in x.text() if l.strip()]; r["screen"] = tx[:4] + ["..."] + tx[-4:]; r["size_at_keys"] = sizes
    else: r["result"] = "DIED"; r["screen"] = [l for l in s.screen.text() if l.strip()][-5:]
    r.update(short(s.close(t.quit))); r["seed"] = seed; return r


def sigterm(t):
    p = L.Producer(L.stream_file(), 500000, True); s = L.Session(t.argv, p, 40, 120)
    p.go(); wait(s, 1000)
    t0 = L.now(); os.kill(s.proc.pid, signal.SIGTERM)
    while not s.poll() and L.now() < t0 + 3_000_000_000: s.pump(L.now() + 200_000)
    gone = s.status is not None; took = (L.now() - t0) / 1e6
    c = short(s.close(t.quit)); c.pop("exit_ms")
    return dict(result=("exited" if gone else "IGNORED for 3 s"), after_ms=round(took, 1), **c)


def is_match(q, line):
    it = iter(line.lower()); return all(c in it for c in q)


def stale_one(t, data, load_rate=None):
    """Query and Enter in one write."""
    q, o = ("srvauth", D + "/out") if not load_rate else (L.WORD, D + "/out")
    if load_rate:
        cut = D + "/stream"                      # without line 0, which matches every query
        if not os.path.exists(cut):
            with open(L.stream_file(), "rb") as f, open(cut, "wb") as g: f.seek(L.STREAM_LINE); g.write(f.read())
        p = L.Producer(cut, load_rate, False)
        s = L.Session(t.argv, p, 40, 120, out=open(o, "wb")); p.go(); wait(s, 700)
    else:
        path = HERE + "/data/" + data
        n = T.count_lines(path)
        s = L.Session(t.argv, path, 40, 120, True, out=open(o, "wb"))
        ok = (lambda x: (t.counts(x) or (0,))[0] == n) if t.count_from else (lambda x: t.shows(x, ""))
        if not s.settle(ok, int(400e6), L.now() + int(20e9))[2]:
            return dict(result="did not load", **short(s.close(t.quit)))
    c = short(s.close(q.encode() + b"\r", 15))
    got = open(o, "rb").read().decode(errors="replace")
    if got == "": return dict(result="NOTHING returned", **c)
    r = "STALE" if not is_match(q, got) else "match"
    if r == "match" and not load_rate and t.filt:
        top = subprocess.run(t.filt + [q], stdin=open(path, "rb"), stdout=subprocess.PIPE, env=T.clean_env()).stdout.split(b"\n")[0].decode()
        r = "ok (best match)" if got.strip() == top.strip() else "match, but best is %r" % top[:60]
    return dict(result=r, got=got.strip()[:70], **c)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rep = int(sys.argv[sys.argv.index("--repeat") + 1]) if "--repeat" in sys.argv else 1
    os.makedirs(HERE + "/results", exist_ok=True)
    for case in args[0].split(","):
        for n in range(rep):
            for t in args[1].split(","):
                tool = T.TOOLS[t]
                if case in BYTES: r = bytes_case(tool, case)
                elif case == "tiny": r = tiny(tool)
                elif case == "storm": r = storm(tool, 7 + n)
                elif case == "sigterm": r = sigterm(tool)
                elif case == "stale": r = stale_one(tool, "paths-100k.txt")
                elif case == "stale2m": r = stale_one(tool, "paths-2m.txt")
                elif case == "staleload": r = stale_one(tool, None, 1000000)
                else: sys.exit("unknown case " + case)
                with open(HERE + "/results/robust.jsonl", "a") as f: f.write(json.dumps(dict(case=case, tool=t, r=r)) + "\n")
                print(case, t, json.dumps(r, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try: main()
    finally: subprocess.run(["rm", "-rf", D])
