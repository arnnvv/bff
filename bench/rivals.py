#!/usr/bin/env python3
"""All filter-capable pickers, piped stdin, order shuffled each round. rivals.py DATA ROUNDS QUERY..."""
import os, random, statistics, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__)); R = here + "/rivals/"
data, rounds, qs = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
SK = R + "skim/skim-aarch64-apple-darwin/sk"
T = {"fzf": ["fzf", "--filter"], "bfzf": [here + "/bin/bfzf-head", "-f"],
     "sk": [SK, "--filter"], "sk-frizbee": [SK, "--algo", "frizbee", "--no-typos", "--filter"],
     "fzy": [R + "fzy/fzy", "-e"], "zf": [R + "zf/zf-0.10.2-aarch64-macos", "-f"]}
env = {k: v for k, v in os.environ.items() if not k.startswith(("FZF_", "SKIM_"))}
def once(argv):
    src = subprocess.Popen(["cat", data], stdout=subprocess.PIPE)
    out = open("/dev/null", "wb")
    t = time.perf_counter(); p = subprocess.Popen(argv, stdin=src.stdout, stdout=out, stderr=subprocess.DEVNULL, env=env)
    src.stdout.close(); _, st, ru = os.wait4(p.pid, 0); w = time.perf_counter() - t; p.returncode = 0; src.wait()
    return w * 1e3, (ru.ru_utime + ru.ru_stime) * 1e3, ru.ru_maxrss / 1e6, os.waitstatus_to_exitcode(st) if hasattr(os, "waitstatus_to_exitcode") else st >> 8
print("load", os.getloadavg()[0])
for q in qs:
    res = {t: [] for t in T}
    for _ in range(rounds):
        for t in random.sample(list(T), len(T)): res[t].append(once(T[t] + [q]))
    for t, x in res.items():
        m = [statistics.median(c) for c in zip(*x)]
        n = subprocess.run(T[t] + [q], stdin=open(data, "rb"), capture_output=True, env=env).stdout.count(b"\n")
        print(f"{q:10}{t:11}{m[0]:7.0f} ms  min {min(a[0] for a in x):6.0f}  cpu {m[1]:6.0f}  rss {m[2]:5.0f} MB  exit {x[0][3]}  lines {n}", flush=True)
