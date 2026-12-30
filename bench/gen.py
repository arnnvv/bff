#!/usr/bin/env python3
"""Deterministic path corpus: gen.py LINES OUT"""
import random, sys
n, out = int(sys.argv[1]), sys.argv[2]
r = random.Random(42)
D = "src lib pkg server client api auth cache config core utils internal test docs build vendor node_modules components hooks services models handlers middleware storage search index render terminal matcher".split()
W = "user session token index main handler parser reader writer buffer stream queue worker matcher router service auth login account order payment invoice report chart table list item view page modal button input form Widget Layout Theme README".split()
X = "go rs ts tsx js py md json toml blood c h".split()
with open(out, "w") as f:
    for i in range(n):
        p = [r.choice(D) for _ in range(r.randint(1, 5))]
        s = r.choice("_-.") .join(r.choice(W) for _ in range(r.randint(1, 2)))
        f.write("/".join(p) + f"/{s}{r.randint(0,999)}.{r.choice(X)}\n")
