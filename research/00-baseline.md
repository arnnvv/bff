# Baseline: bfzf (Blood HEAD ed0e723) vs fzf 0.77, filter mode

M2, 8 cores, 8 GB. 2M synthetic paths, 74 MB (`bench/gen.py 2000000`). Median of 5, output to /dev/null.
Load average was about 4 during the runs, so treat differences under ~15% as noise. Reproduce: `bench/filter.py`, `bench/fair.py`.

| query | stdin | fzf wall / user / sys ms / RSS MB | bfzf wall / user / sys ms / RSS MB |
|---|---|---|---|
| srvauth | file | 150 / 305 / 48 / 220 | 20 / 48 / 10 / 79 |
| srvauth | pipe | 157 / 308 / 48 / 221 | 50 / 53 / 24 / 212 |
| s | file | 1885 / 1181 / 1193 / 469 | 64 / 91 / 20 / 175 |
| s | pipe | 1879 / 1071 / 1159 / 502 | 91 / 94 / 30 / 281 |
| s 'token77.go | pipe | 154 / 463 / 38 / 226 | 55 / 54 / 28 / 211 |

- Selective queries: about 3x faster piped, 7x from a file. The earlier claim that fzf is near the hardware floor here is wrong.
- `s`: the ~20-30x gap is NOT matching speed. fzf spends most of it printing 1.8M lines; an interactive picker never does that.
- Memory: the 2.8x saving exists only when stdin is a file. Piped, bfzf uses about as much as fzf.
- Same matched set as fzf for srvauth, main.go, src (sorted output hashes equal). Ranking differs: top 20 equal only for src.
- Not measured: interactive latency, real-world corpora, Unicode, long lines.

## Correction and rerun

The Mac was on battery in low power mode for all of these. The `fair.py` table above ran each tool's five runs back to back, not alternated. `bench/piped.py` reran piped input with the tools in random order, 15 rounds (2M lines, median):

| query | fzf ms | bfzf ms | ratio | RSS MB |
|---|---|---|---|---|
| zzzqqq | 103 | 46 | 2.28 | 211 / 210 |
| srvauth | 161 | 53 | 3.04 | 221 / 212 |
| main.go | 145 | 52 | 2.77 | 219 / 211 |
| s 'token77.go | 142 | 53 | 2.68 | 226 / 211 |

`bfzf` is not fzf-compatible (07-proof.md: 264 of 600 random cases differ), so this shows what Blood can do, not what bff does.
