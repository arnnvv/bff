# 09 - Kernel experiments

Code: `spike/kernel/`. Everything here is **measured** unless marked *expected* or *not tested*.
M2, battery, low power mode, one thread, lines preloaded, Blood 0.0.26, fzf 0.77 algo package with Go 1.27. Medians of 5 alternated rounds. Worst max/min in a cell: 1.45 on real paths, 1.19 on synthetic, so treat gaps under about 15% as noise.

## Result

fzf's exact scores and exact top 200 order at **9-34x** its matcher's speed on seven of nine queries over real paths, using the better of two scan paths per query. The no-match query is 56x. The exception is `s`: only **1.1x**, because fzf stops at the first good `s` in each line. On synthetic paths: 5-19x, and 313x with no match.

ns per item. `fzf` is its matcher alone, without building a top K; the bff columns include count and top 200.

| Query | Real: matches | fzf | block | columns | Synthetic: matches | fzf | block | columns |
|---|---|---|---|---|---|---|---|---|
| e | 99.9% | 171.6 | **19.7** | 39.7 | 98.0% | 78.5 | **10.7** | 21.0 |
| s | 99.4% | 23.8 | **21.3** | 40.0 | 89.5% | 41.2 | **8.6** | 19.2 |
| sr | 97.1% | 428.4 | **24.9** | 50.5 | 71.3% | 123.1 | **6.6** | 21.6 |
| lin | 91.5% | 935.9 | **50.2** | 74.5 | 38.4% | 119.1 | **19.5** | 23.2 |
| test | 87.8% | 1155.2 | **33.8** | 63.6 | 29.7% | 154.5 | **8.7** | 21.9 |
| linux | 13.4% | 211.8 | 34.8 | **17.2** | 1.3% | 52.6 | 8.6 | **3.4** |
| srcmain | 38.1% | 867.1 | 99.1 | **84.6** | 3.2% | 74.2 | 12.0 | **9.4** |
| srvauth | 12.2% | 314.9 | 49.2 | **27.7** | 2.1% | 59.5 | 11.4 | **4.2** |
| zzzqqq | 0 | 15.6 | 20.4 | **0.28** | 0 | 12.5 | 6.4 | **0.04** |

ns per match, better path (real / synthetic): e 20/11, s 22/10, sr 26/9, lin 55/51, test 39/29, linux 128/254, srcmain 222/290, srvauth 227/194.

Corpora: `paths-real.txt`, 789,170 lines, mean 117 bytes, 91% over 64 bytes (22 non-ASCII lines removed); `paths-2m.txt`, 2,000,000 lines, mean 36 bytes. **Real lines are 3x longer than the synthetic ones the design assumed**, so one 64-bit mask per line is the exception, not the rule.

Reference points (ns/item, real, `test` / `linux`): Blood `pkg/fuzzy` 190 / 41 (its own scores, not fzf's), fzy 677 / 297 (its own scores; includes a `strlen` per line).

## Decisions

| # | Experiment | Outcome | Decision |
|---|---|---|---|
| 0 | Oracle | 0 differences in score and end. Exhaustive: 55,986 lines x 1,554 patterns, 265,719 x 1,092, case-sensitive 55,986 x 310. Random: 60,000 lines to 400 bytes x 400, 300 lines to 30,000 bytes x 400 (V1 fallback). Both corpora x 9 queries | **Pass** for score and end. **Highlights not tested** |
| 1 | Masks + sparse DP, every match scored (`line`) | Real: lin 10.5x, test 8.6x, linux 6.0x. Synthetic: 3.2x, 3.6x, 2.8x | **Pass** (needed 2x) |
| 2 | 64-bit signature per line (`linesig`) | Synthetic: linux -76%, srcmain -45%. Real: linux -36%, **srcmain -2%**, because long lines contain most letters. `test` unchanged | **Mixed: fails on real srcmain.** Replace it with the column form below |
| 3 | Top-K pruning, K = 200 | `test`: 97.3% of matches skip the DP on real, 99.9% on synthetic. Counts and order identical | **Pass** (needed 30%) |
| 4 | One character, 2M lines, 8 threads | Synthetic: e 4.5 ms, s 3.4 ms. Real: 3.3 ms for 789K lines, which is 8.4 ms per 2M | **Pass on synthetic, misses 5 ms on real-length lines** |

Top-K checks (match count and ordered keys: score, trimmed length, offset): 0 differ in 1,316 pattern/corpus pairs for each of `bound:64` and `cols:64`, final build.

## Recommended kernel

1. **Text stays joined, newlines included.** Cut into segments of at most 16 KiB at line ends.
2. **Dense queries: block scan** (`block.blood`, `scan_seg`). Load 64 bytes, build one mask per distinct pattern character, then decide the subsequence test for every line in the block with one add-with-carry per pattern character: `f = ((h + ~nl + carry) ^ ~nl) | h` spreads from a hit to the end of its line. No per-line branch. The count is a popcount.
3. **Once the heap is saturated** (worst kept score above `25m + 6`), `scan_prune` finds in the same pass the only lines that can still matter: a contiguous occurrence starting at a word boundary, or a character that can earn the bonus of 10.
4. **Selective queries: signature columns** (`main.blood`, `search_cols`). The signature is stored as 40 bit columns, one bit per line each. A query ANDs only the columns it needs and reads only surviving lines. 5 bytes per line instead of 8, and the no-match query drops from 0.92 to 0.28 ns/item on real paths.
5. **Per-line evaluation** (`line.blood`, `eval_line`): exact subsequence test, a score bound from the columns each row can legally use, and the DP over those columns only.
6. **Best bound first** (`Defer`). Queue bound keys, score the best bucket first, drop what falls below the threshold. A 1/64 sample first gives a starting threshold. Real: `linux` scores 2,628 of 105,529 matches, `srcmain` 54,274 of 300,449.
7. **DP** (`score_line`): visits matching positions left to right with one event per row, rows from last to first. No matrix and no second pass over the row above.
8. **Sort key in one u64**: `(65535 - score) << 48 | trimmed length << 32 | offset`. Offsets rise with the item index, so no index is needed while scanning.

**Choosing the path:** a popcount of the ANDed columns. Use columns below about 50% passing, else the block scan. *Not implemented; the table shows both paths.* Under that rule real `srcmain` (94% pass) takes the block scan, 8.7x instead of 10.2x.

**Extra memory:** 5 bytes per line for columns, plus line offsets (4 bytes here; 2 would do inside a segment, *not tested*). The block path needs neither. Building the columns takes 102 ms for the real corpus on one thread with a plain byte loop.

**Path scheme:** score and end position are exact with the same kernel (`Tables.path`; short, case-sensitive and real-corpus sets, 0 differ). Its second sort key needs the match start, so it still needs fzf's traceback. Ranking, long lines and speed under this scheme are **not done**.

## Alternatives tried

| Idea | Outcome |
|---|---|
| Rarest character first, jumping between hits | Helps only when the character is almost absent. Slower than the block scan on `linux` (47 vs 39) and `srvauth` (78 vs 56). Columns cover the useful case |
| Whole block at once instead of line by line | Best for dense queries once pruning works. With every match scored it is slower than per-line on real paths (`test` 152 vs 136) |
| Previous keystroke's survivors (`inc`) | On top of columns: real srcmain -15%, srvauth -16%; synthetic srcmain -49%. No gain on `test` or `linux` on real paths. The real-path gains are close to the noise. Costs one bit per line. Counts checked, order not |
| Visiting segments in a scattered order | Raised the threshold sooner, but broke a tie rule that assumed rising offsets. Dropped for the sample |
| Sample alone, no queue | Not enough: `linux` still scored 84K lines |
| Per-block signature | On real paths, 16 KiB blocks pass 93% for `linux`; useless |
| Inter-sequence SIMD (experiment 5) | Not built. Pruning removed most of the work it would speed up |

Assembly of `scan_seg` was read: no bounds checks in the inner loops, masks are `cmeq`/`and`/`addp`, carries are `adds`. Nothing to fix there.

## Bugs found on the way

- **Endless loop in `Defer.flush`** with fewer than 256 keys queued: `65536 << 48` wrapped to 0 under `@overflow(wrap)`, so no key was ever taken. It held the shared lock for 12 minutes. Fixed by comparing bounds instead of shifted keys; each pass now removes at least one key. `line_tests.blood` covers it, and timed out on the old code.
- **Negative V1 scores** (possible on long lines) corrupted the sort key. fzf clamps them to 0; `key_of` now does too.
- **Equal-score ties** must compare the offset unless lines are visited strictly in order. This matters for the worker pool: use the full key everywhere.

## Not verified

- Highlight positions, non-ASCII items, multi-term queries, exact/prefix/suffix terms.
- Order of results from the threaded mode (`par`) and `inc`: only counts were compared.
- Mains power, x86, logs or source code as input. Long lines above 512 bytes use the slow reference scorer in `eval_line`.
- Whole-program gain. fzf also spends time outside its matcher, so end-to-end ratios will be smaller (*expected*).

## Reproduce

`build.sh`, then `verify.sh bound:64 cols:64` (order), `oracle.sh block short` (scores), `cmp.py real 5 sat,bound:64,cols:64 fzf` (timing). `limit.sh SECONDS CMD` takes the shared lock and kills the command with all its children.
