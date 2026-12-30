#!/usr/bin/env python3
"""Separates matching from output and mmap: user/sys split, piped stdin, and few-line output."""
import os, statistics, subprocess, time
here = os.path.dirname(os.path.abspath(__file__)); D = here + "/data/paths-2m.txt"
env = {k: v for k, v in os.environ.items() if not k.startswith("FZF_")}
B = here + "/bin/bfzf-head"
def run(argv, piped):
    src = subprocess.Popen(["cat", D], stdout=subprocess.PIPE) if piped else None
    fin = src.stdout if piped else open(D, "rb")
    t = time.perf_counter()
    p = subprocess.Popen(argv, stdin=fin, stdout=subprocess.DEVNULL, env=env)
    fin.close()
    _, st, ru = os.wait4(p.pid, 0); w = time.perf_counter() - t
    p.returncode = 0
    if src: src.wait()
    return w*1e3, ru.ru_utime*1e3, ru.ru_stime*1e3, ru.ru_maxrss/1e6
cases = [("s", ["fzf","--filter","s"], [B,"-f","s"]),
         ("srvauth", ["fzf","--filter","srvauth"], [B,"-f","srvauth"]),
         # matches ~everything except it prints few lines: broad AND a rare exact term
         ("s 'token77.go", ["fzf","--filter","s 'token77.go"], [B,"-f","s 'token77.go"])]
if __name__ == "__main__": print(f"{'query':16}{'stdin':6}{'tool':6}{'wall':>7}{'user':>7}{'sys':>7}{'rss':>6}")
for q, a, b in (cases if __name__ == "__main__" else []):
    for piped in (False, True):
        for n, argv in (("fzf", a), ("bfzf", b)):
            m = [statistics.median(c) for c in zip(*[run(argv, piped) for _ in range(5)])]
            print(f"{q:16}{'pipe' if piped else 'file':6}{n:6}" + "".join(f"{x:7.0f}" for x in m[:3]) + f"{m[3]:6.0f}")
