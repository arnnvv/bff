#!/usr/bin/env python3
"""Tables from results/raw.jsonl: board.py [--since UNIX_TIME] [FILE]
Cells: median [95% interval, whole runs resampled]; p99 is given from 100 samples up, else max.
A failed run is counted, never timed."""
import collections, json, os, random, statistics as st, sys
HERE = os.path.dirname(os.path.abspath(__file__))
since = float(sys.argv[sys.argv.index("--since") + 1]) if "--since" in sys.argv else 0
rest = [a for a in sys.argv[1:] if a.endswith(".jsonl")]
G = collections.defaultdict(lambda: collections.defaultdict(list)); loads = []
for l in open(rest[0] if rest else HERE + "/results/raw.jsonl"):
    d = json.loads(l)
    if d["at"] >= since: G[(d["what"], d["x"], d["y"])][d["tool"]].append(d["r"]); loads.append(d["load"])
ORDER = ["fzf", "bff", "sk", "sk-frizbee", "tv", "zf", "fzy", "peco", "gum", "bfzf"]
f = lambda v: "-" if v is None else ("%.0f" % v if abs(v) >= 100 else "%.1f" % v if abs(v) >= 10 else "%.2f" % v)


def cell(runs, get, p99=False):
    """get(run) -> list of values"""
    per = [[x for x in get(r) if x is not None] for r in runs]; per = [p for p in per if p]
    if not per: return "-"
    rnd = random.Random(1)
    allv = sorted(x for p in per for x in p)
    b = sorted(st.median([x for p in rnd.choices(per, k=len(per)) for x in p]) for _ in range(500))
    s = "%s [%s-%s]" % (f(st.median(allv)), f(b[12]), f(b[487]))
    if p99:
        q = allv[-(-len(allv) * 99 // 100) - 1]
        s += " / %s%s" % (f(q), "" if len(allv) >= 100 else " max")
    return s


def table(title, tools, cols):
    print("\n**%s**\n\n| tool | n | %s |\n|---|---:|%s" % (title, " | ".join(c[0] for c in cols), "---|" * len(cols)))
    for t in [t for t in ORDER if t in tools]:
        print("| %s | %d | %s |" % (t, len(tools[t]), " | ".join(c[1](tools[t]) for c in cols)))


def ok(r): return r.get("loaded", True) and all(k.get("ok", True) for k in r.get("keys", []))
def one(name): return lambda rs: cell([r for r in rs if r.get("loaded", True)], lambda r: [r.get(name)])
fails = ("failed runs", lambda rs: str(sum(not ok(r) for r in rs)))


def keys(kind, field="paint_ms"):
    def get(r):
        if not r.get("loaded"): return []
        n = len(r["keys"]); half = n // 2; out = []
        for i, k in enumerate(r["keys"]):
            if not k["ok"]: continue
            broad = (k["matched"] or 0) > 0.3 * max(x["matched"] or 0 for x in r["keys"])
            if kind == "all" or (kind == "broad" and i < half and broad) or (kind == "sel" and i < half and not broad) or (
                    kind == "del" and i >= half and k["query"]): out.append(k[field])
        return out
    return lambda rs: cell(rs, get, True)


print("load average: median %.1f, range %.1f to %.1f; %d records" % (st.median(loads), min(loads), max(loads), len(loads)))
for (what, x, y), T in sorted(G.items()):
    name = "%s %s %s" % (what, x, y)
    if what == "start": table(name, T, [fails, ("prompt ms", one("prompt_ms")), ("first items ms", one("first_list_ms")), ("all counted ms", one("counted_ms")), ("RSS MB", one("peak_rss_mb"))])
    elif what == "keys": table(name, T, [fails, ("all keys p50 / p99", keys("all")), ("broad typed", keys("broad")), ("selective typed", keys("sel")), ("deleting", keys("del")),
        ("right list, all keys", keys("all", "right_ms")), ("right list, broad", keys("broad", "right_ms")), ("right list, selective", keys("sel", "right_ms")), ("right list, deleting", keys("del", "right_ms")),
        ("echo p50 / p99", keys("all", "echo_ms")), ("all counted ms", one("counted_ms")), ("CPU ms", one("cpu_ms")), ("exit ms", one("exit_ms")), ("footprint MB", one("peak_footprint_mb")), ("RSS MB", one("peak_rss_mb"))])
    elif what == "burst": table(name, T, [fails, ("last key to final paint", keys("all")), ("to right list", keys("all", "right_ms"))])
    elif what == "stream":
        K = lambda n, sel=lambda k: True: lambda rs: cell(rs, lambda r: [k[n] for k in r["keys"] if sel(k)], True)
        cnt = lambda g: lambda rs: "%d of %d" % (sum(g(k) for r in rs for k in r["keys"]), sum(len(r["keys"]) for r in rs))
        table(name, T, [("echo p50 / p99", K("echo_ms")), ("reflects query p50 / p99", K("reflect_ms")), ("missed", cnt(lambda k: k["missed"])),
            ("counter wrong then", cnt(lambda k: k.get("counter") == "stale")), ("partial then", cnt(lambda k: k.get("counter") == "partial")),
            ("longest gap ms", one("gap_ms")), ("first list ms", one("first_list_ms")), ("input done ms", one("input_done_ms")), ("footprint MB", one("peak_footprint_mb"))])
    elif what == "idle": table(name, T, [fails, ("CPU %", lambda rs: cell(rs, lambda r: [r.get("idle", {}).get("cpu_percent")])),
        ("wake-ups/s", lambda rs: cell(rs, lambda r: [r.get("idle", {}).get("wakeups_per_s")])), ("bytes written", lambda rs: cell(rs, lambda r: [r.get("idle", {}).get("bytes_written")]))])
    elif what in ("quit", "quitload"): table(name, T, [("exit ms", lambda rs: cell(rs, lambda r: [r["exit_ms"]], True)), ("needed a signal", lambda rs: str(sum(r["exit_via"] != "key" for r in rs))),
        ("terminal not restored", lambda rs: str(sum(bool(r["modes_left_on"]) or r["tty_settings_restored"] is False for r in rs)))])
    elif what == "filter": table(name, T, [("wall ms", one("wall_ms")), ("CPU ms", one("cpu_ms")), ("RSS MB", one("peak_rss_mb")), ("footprint MB", one("peak_footprint_mb")), ("exit codes", lambda rs: str(sorted({r["exit"] for r in rs})))])
