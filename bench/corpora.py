#!/usr/bin/env python3
"""Rebuild the corpora in bench/data that are not there yet: corpora.py [--check]

paths-10 / paths-100k   first lines of paths-2m.txt (gen.py 2000000, seed 42)
paths-real.txt          find /usr /System/Library /opt/homebrew /Library/Developer (this machine; NOT reproducible elsewhere)
real-100k.txt           every k-th line of paths-real.txt, 100,000 lines
log-200k.txt            200,000 log lines of 80-400 bytes, one in 2,000 is about 10,000 bytes, seed 42
unicode-200k.txt        accents (half decomposed), CJK, Hangul, Cyrillic, emoji; seed 42
Prints lines, bytes and SHA-256 of each."""
import hashlib, os, random, subprocess, sys, unicodedata
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data") + "/"
W = "user session token index main handler parser reader writer buffer stream queue worker matcher router service auth login account order payment invoice report chart table".split()

def head(n, out):
    with open(D + "paths-2m.txt", "rb") as f, open(D + out, "wb") as o:
        for _ in range(n): o.write(f.readline())

def real():
    with open(D + "paths-real.tmp", "wb") as o:
        subprocess.run(["find", "/usr", "/System/Library", "/opt/homebrew", "/Library/Developer"], stdout=o, stderr=subprocess.DEVNULL)
    left = 100_000_000                              # keep it under 100 MB, whole lines
    with open(D + "paths-real.tmp", "rb") as f, open(D + "paths-real.txt", "wb") as o:
        for l in f:
            left -= len(l)
            if left < 0: break
            o.write(l)
    os.remove(D + "paths-real.tmp")

def real100k():
    lines = open(D + "paths-real.txt", "rb").read().split(b"\n")[:-1]
    k = len(lines) / 100000
    if k < 1: sys.exit("paths-real.txt has under 100,000 lines")
    with open(D + "real-100k.txt", "wb") as o:
        for i in range(100000): o.write(lines[int(i * k)] + b"\n")

def log(n=200000):
    r = random.Random(42)
    with open(D + "log-200k.txt", "w") as o:
        for i in range(n):
            size = r.randint(80, 400) if i % 2000 else r.randint(9000, 11000)
            s = "2026-12-%02dT%02d:%02d:%02d.%03dZ %s [%s.%s] " % (1 + i // 8000, i // 3600 % 24, i // 60 % 60, i % 60,
                r.randint(0, 999), r.choice(("INFO", "INFO", "INFO", "DEBUG", "WARN", "ERROR")), r.choice(W), r.choice(W))
            while len(s) < size: s += r.choice(W) + r.choice((" ", "=", ": ", '","')) + (str(r.randint(0, 99999)) + " " if r.random() < .4 else "")
            o.write(s[:size].rstrip() + "\n")

def uni(n=200000):
    r = random.Random(42)
    lat = "café naïve façade Zürich señor Ångström crème œuvre København Łódź résumé Straße".split()
    cjk = [chr(c) for c in range(0x4E00, 0x4E00 + 800)]
    han = [chr(c) for c in range(0xAC00, 0xAC00 + 2000, 3)]
    cyr = "файл поиск строка сервер запрос пользователь очередь отчёт".split()
    emo = list("😀🚀📁🔥✅🎉🐛📦")
    def word():
        k = r.random()
        if k < .40:
            w = r.choice(lat); return unicodedata.normalize("NFD", w) if r.random() < .5 else w
        if k < .65: return "".join(r.choice(cjk) for _ in range(r.randint(1, 4)))
        if k < .85: return "".join(r.choice(han) for _ in range(r.randint(1, 4)))
        if k < .95: return r.choice(cyr)
        return r.choice(emo)
    with open(D + "unicode-200k.txt", "w", encoding="utf-8") as o:
        for i in range(n):
            o.write("/".join(word() for _ in range(r.randint(2, 7))) + "/" + r.choice(W) + "%d.txt\n" % r.randint(0, 999))

ALL = {"paths-10.txt": lambda: head(10, "paths-10.txt"), "paths-100k.txt": lambda: head(100000, "paths-100k.txt"),
       "paths-2m.txt": lambda: sys.exit("run gen.py 2000000 data/paths-2m.txt first"),
       "paths-real.txt": real, "real-100k.txt": real100k, "log-200k.txt": log, "unicode-200k.txt": uni}
for name, make in ALL.items():
    if not os.path.exists(D + name):
        if "--check" in sys.argv: print("missing", name); continue
        make()
    h, n, size = hashlib.sha256(), 0, 0
    with open(D + name, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b); n += b.count(b"\n"); size += len(b)
    print(f"{name:18}{n:>9} lines {size:>11} bytes  {h.hexdigest()}", flush=True)
