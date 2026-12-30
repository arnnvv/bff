#!/usr/bin/env python3
"""Like differential.py, for inputs of a few MB, which bff searches on several threads.

    python3 test/large.py --bff PATH [--seeds FIRST:COUNT]

Each case runs with 1, 3 and 8 threads and every output must equal fzf's.
"""

import argparse
import random

import differential

THREADS = ["1", "3", "8"]


def random_large_case(seed):
    r = random.Random(seed)
    group = r.choice(["ascii", "path", "path", "case", "accent", "wide", "space"])
    alphabet = differential.ALPHABETS[group]
    lines = [b"".join(map(differential.to_bytes, differential.random_line(r, alphabet, r.choice([1, 5, 20, 40])))) for _ in range(3000)]
    records = [r.choice(lines) + (b"%d" % r.randrange(1000) if r.random() < 0.5 else b"") for _ in range(r.choice([30000, 80000, 150000]))]
    query = differential.random_query(r, list(map(differential.to_bytes, differential.random_line(r, alphabet, 20))), set()).replace(b"\0", b"")
    return differential.Case(records, query, differential.random_options(r, alphabet), set())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bff", required=True)
    parser.add_argument("--seeds", default="0:20")
    options = parser.parse_args()
    first, count = map(int, options.seeds.split(":"))
    failures = 0
    for seed in range(first, first + count):
        case = random_large_case(seed)
        fzf = differential.run("fzf", case.stdin(), case.arguments())
        for threads in THREADS:
            bff = differential.run(options.bff, case.stdin(), [*case.arguments(), f"--threads={threads}"])
            if bff != fzf and differential.allowed_rule(RULES, case, "") is None:
                failures += 1
                print("DIFFERENT seed", seed, "threads", threads, "status", fzf[0], bff[0], "bytes", len(fzf[1]), len(bff[1]), *case.arguments())
    print(f"{count} large inputs from {first}: {failures} differences")
    return failures > 0


if __name__ == "__main__":
    RULES = differential.json.loads((differential.HERE / "allowed.json").read_text())
    raise SystemExit(main())
