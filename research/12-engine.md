# 12. The engine

Code: `src/store`, `src/match`, `src/engine`, `src/filter`. The API is `src/engine/session.blood`.

## How a query runs

1. **Input** is cut into chunks of whole records, 64 KiB each (`store/gather.blood`). Beyond 32 MB, idle search threads replace chunks by LZ4-packed ones. If input comes faster than they pack, the reader helps.
2. **Plan** (`match/plan.blood`): the query as byte patterns. Text that isn't ASCII is rewritten to one byte per character (`lane.blood`), so the same scans work on it.
3. **Block scan** (`scan.blood`): decides 16 KiB of lines at a time, for fuzzy and exact terms, alternatives, and `!`. Groups stop at the first one that leaves no line.
4. **One fuzzy word ranked by score and length** (`Plan.simple_segment`): lines get a cheap upper bound first, and a score only if that bound can still reach the best 256.
5. **Everything else** (`Plan.any_segment`): byte versions of fzf's matchers for each line the scan leaves. A match's start is traced only if its score can still reach the best 256.
6. **Rounds** (`engine/core.blood`): threads claim chunks, share the worst key worth keeping, and stop after their chunk when a newer query arrives. New input is searched alone. A longer query skips chunks in which the shorter one found nothing.
7. **Ranks beyond 256** are computed when somebody asks (`deep.blood`).
8. **A new input** (`feed_fd`) takes over with its first record, or with `hold` once it is complete. Exclusions are record numbers of one input, so they end at that moment. Each input has its own separator.
9. **`--tail`** (`Core.settle`): each answer holds the chunks it needs, and the store drops the older ones when the answer is made. Memory stays small even if nobody calls `view`.
10. **`--filter`** (`src/filter`) matches while reading and keeps only matching lines. With `--no-sort` it prints them at once.

## What still uses the reference scorer

Results are exact there too, only slower:

- `--nth` with a delimiter that is a regular expression or contains letters or digits
- a chunk with one of about 56 rare characters (small capitals, some phonetic letters) that fold in a way a byte can't express
- a needle that contains the record separator, or more than 32 different characters beyond ASCII
- chunks that contain an excluded record

## Tests

| Test | Covers |
|---|---|
| `engine/scan_tests.blood` | Fast paths against the reference: random lines, queries, options; every character with a case or accent |
| `engine/session_tests.blood` | Typing, erasing and changing options while input arrives, 1, 3 and 8 threads, packed or not; views checked against the reference |
| `store/store_tests.blood` | Packing, skipping records, a record read in 1,000 pieces, what an answer keeps after the store forgets it |
| `test/differential.py --threads N` | `--filter` against fzf |
| `test/large.py` | The same with inputs large enough for several threads, at 1, 3 and 8 |

## Bugs the tests found

- A match with the worst possible key was lost with `--tac`.
- `Ɪ` (U+A7AE) matched `i`: it was folded twice. Found by `--unicode`; the random tests had missed it, so there is now a test over all such characters.
- Three tests timed out for others. They were slow, not stuck: a sample showed all search threads asleep and the test's own reference scorer at work, which is slow in unoptimised builds.

An independent review found these; each has a regression test unless noted:

- Exclusions outlived a reload and hid unrelated records.
- With `--tail`, memory grew while the UI thread was busy: now 7 to 8 MB during `execute` at about 200 MB/s, fzf 13 to 15 (not in the suite; `t14.py` of the review).
- The order of records wrapped after 2^32. It has 64 bits now, which fit in the padding of `Hit`.
- A long line was searched again from its start with every read.
- The finder scored the whole line to draw it, even without a query, and twice with one (no test, only measured below).
- `--threads 3000` left no thread for the reader. The limit is four per processor.

## A decided difference

bff prints lines exactly as read; fzf prints U+FFFD for each invalid byte. The rule `invalid-bytes-kept` in `test/allowed.json` applies only if the outputs are equal once bff's invalid bytes are replaced the same way.

## Measurements

30 December 2026, `bench/engine.py BFF DATA 7 QUERY...`: input from a pipe, output to `/dev/null`, medians of 7 runs, all tools alternating. Mains power, low power mode off, load about 4 from other work.

`--filter`, milliseconds / peak MB:

| Input | Query | bff | fzf | bfzf | fzy |
|---|---|---|---|---|---|
| paths-2m | `srcmain` | 34 / 13 | 176 / 227 | 52 / 212 | 103 / 95 |
| | `test` | 59 / 62 | 677 / 362 | 68 / 240 | 158 / 132 |
| | `linux` | 31 / 9 | 135 / 217 | 45 / 211 | 92 / 95 |
| paths-real | `srcmain` | 53 / 76 | 411 / 215 | 90 / 240 | 153 / 120 |
| | `test` | 73 / 136 | 778 / 289 | 93 / 257 | 186 / 146 |
| | `linux` | 37 / 33 | 177 / 178 | 57 / 233 | 97 / 108 |
| log-200k | `error` | 44 / 78 | 322 / 117 | 71 / 125 | 112 / 65 |
| | `timeout` | 39 / 64 | 268 / 111 | 70 / 124 | 111 / 62 |
| | `'err` | 20 / 26 | 91 / 80 | 31 / 120 | 37 / 53 |
| unicode-200k | `test` | 14 / 10 | 78 / 63 | **12** / 30 | 16 / 16 |
| | `cafe` | 15 / 12 | 97 / 65 | **10** / 30 | 17 / 17 |
| | `é` | 15 / 16 | 142 / 68 | 18 / 30 | 17 / 17 |

One line of 100 MB:

| | bff before | bff | fzf |
|---|---|---|---|
| `--filter`, from a pipe | 1.24 s | 0.07 s | 0.06 s |
| Finder: first shown | 2.7 s | 0.07 s | 0.07 s |
| Finder: memory once shown | 1,440 MB | 354 MB | 1,067 MB |
| Finder: a key, then Esc, until exit | 2.0 s | 1.0 s | 1.3 s |

The rest of the last row is the UI thread marking the matched characters of the line, not a scan: the search threads were asleep.

Where bff doesn't win: bfzf is faster for ASCII queries on unicode-200k, and often uses less processor time; fzy needs less memory for two of the log queries.

Measured earlier, on battery with low power mode on: other options on paths-real against fzf (best of 3, same output), ms: `--scheme=path` 213 to 416 and 461 to 886; `--nth=-1` 41 to 225; `--with-nth` 246 to 1328; `--nth` with a regular expression 418 to 658; `--ansi` 106 to 833; `--no-sort` 83 to 1698.

A session, from a query to its complete answer (engine only, without the terminal), medians of 15 runs, before and after the fixes above:

| Input | Loaded in | Slowest key of `srcmain` | Rank 300 |
|---|---|---|---|
| paths-2m | 30.2, now 32.8 ms | 12.5, now 12.4 ms | 10 to 16 ms |
| paths-real | 28.3, now 30.7 ms | 26.0, now 26.0 ms | 7 to 32 ms |

Loading got about 2 ms slower. The instruction count is the same but there are more context switches; reverting parts of the change one at a time didn't show which part does it.

20 idle seconds added no processor time and no context switches.

## Not done or not verified

- Path scheme is only about twice as fast as fzf in `--filter`, because every match has to be traced.
- `--with-nth` and `--ansi` keep a second copy of the text; its memory was not measured.
- Skipping chunks by the shorter query is tested for correctness, but what it saves was not measured on its own.
- The scan of one chunk can't be cancelled. That only matters for lines of many megabytes, and mostly for those that need the reference scorer; the time for those was not measured.
- Signature columns: not tried.
- A `--with-nth` template that contains the record separator, together with a delimiter that contains it, may split fields differently from fzf.
