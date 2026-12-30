#!/usr/bin/env python3
"""Filter-mode wall/CPU/RSS, min and median of RUNS: filter.py DATA RUNS"""
import os, statistics, sys, time
data, runs = sys.argv[1], int(sys.argv[2])
here = os.path.dirname(os.path.abspath(__file__))
T = {"fzf": lambda q: ["fzf", "--filter", q],
     "bfzf": lambda q: [here + "/bin/bfzf-head", "-f", q]}
env = {k: v for k, v in os.environ.items() if not k.startswith("FZF_")}
def once(argv):
    i, o = os.open(data, os.O_RDONLY), os.open("/dev/null", os.O_WRONLY)
    t = time.perf_counter()
    pid = os.posix_spawnp(argv[0], argv, env, file_actions=[(os.POSIX_SPAWN_DUP2, i, 0), (os.POSIX_SPAWN_DUP2, o, 1)])
    _, st, ru = os.wait4(pid, 0)
    w = time.perf_counter() - t
    os.close(i); os.close(o)
    return w * 1e3, (ru.ru_utime + ru.ru_stime) * 1e3, ru.ru_maxrss / 1e6, os.waitstatus_to_exitcode(st)
print(f"{'query':10}{'tool':6}{'min ms':>9}{'med ms':>9}{'cpu ms':>9}{'rss MB':>9}  exit")
for q in ["zzzqqq", "srvauth", "main.go", "s", "e", "src"]:
    res = {t: [] for t in T}
    for _ in range(runs):
        for t in T: res[t].append(once(T[t](q)))
    for t, x in res.items():
        print(f"{q:10}{t:6}{min(a[0] for a in x):9.0f}{statistics.median(a[0] for a in x):9.0f}{statistics.median(a[1] for a in x):9.0f}{max(a[2] for a in x):9.0f}  {x[0][3]}")
