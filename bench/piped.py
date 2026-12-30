#!/usr/bin/env python3
"""Piped-stdin filter runs, tools alternated in random order; per-round ratios."""
import random, statistics
from fair import run, B
for q in ["zzzqqq", "srvauth", "main.go", "s 'token77.go"]:
    f, b = [], []
    for _ in range(15):
        order = [("f", ["fzf", "--filter", q]), ("b", [B, "-f", q])]
        random.shuffle(order)
        for n, a in order: (f if n == "f" else b).append(run(a, True))
    r = sorted(x[0] / y[0] for x, y in zip(f, b))
    med = lambda v, i: statistics.median(x[i] for x in v)
    print(f"{q:16} fzf {med(f,0):5.0f} ms  bfzf {med(b,0):5.0f} ms  ratio {statistics.median(r):.2f} (middle 11 of 15: {r[2]:.2f}-{r[-3]:.2f})  rss {med(f,3):.0f}/{med(b,3):.0f} MB")
