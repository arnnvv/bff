# 11. Scoreboard: what bff has to beat

Measured 30 Dec 2026, 01:01 to 03:05, on the MacBook Air of `07-proof.md` (M2, 8 cores, 8 GB, macOS 27.3), **on battery, low power mode on, about 5 GB of swap in use, other agents working**. Load average: median 2.9, range 1.8 to 8.1. Absolute times are only good against each other. bff itself was not measured.

Tools: fzf 0.77.0, skim 5.9.0 (`sk`), television 0.15.9 (`tv`), zf 0.10.2, fzy (built from source), peco 0.6.0, gum 2.0.2, and `bfzf` (`bench/bin/bfzf-head`, Blood, filter mode only, not fzf-compatible). `sk-frizbee` is `sk --algo frizbee --no-typos`.

Cells are `median [95% interval]`, whole runs resampled. After a slash: p99 from 100 samples up, else the largest value, marked `max`. Terminal 120x40, input through a pipe, tools in random order within a round, rounds spread over an hour and a half.

## 1. Leader per aspect, and what bff needs

"Leader" is the best rival. `bfzf` is listed apart because it shows what Blood can do.

| Aspect | Leader | Number | bff needs | Realistic? |
|---|---|---|---|---|
| Start to first list, 10 lines | fzy | 5.3 ms (zf 8.4, sk 19, fzf 25) | under 5 ms | Tight. `bfzf` needs 2.8 ms for a whole filter run, so 2 ms remain for the terminal |
| Start to first list, 100k | fzy | 8.9 ms (sk 17, fzf 23) | under 8 ms, by painting before the input ends | Yes |
| Start to first list, 2M | sk | 14 ms (fzf 33, fzy 75) | under 12 ms | Yes |
| All 2M lines loaded and counted | fzy | 75 ms (zf 89, fzf 126) | under 70 ms | Yes: `bfzf` reads and searches the same pipe in 44 ms |
| Key to right list, 100k | fzf | 4.1 ms, p99 17.6 | under 4 ms, p99 under 15 | p99 yes. The median is close to noise |
| Key to right list, 2M, all keys | fzf | 40 ms, p99 113 | under 35 ms, p99 under 100; design target is half | Yes |
| ... broad first keys | fzf | 87 ms, max 121 (fzy 114) | under 80 ms | Yes, if only visible rows are ranked |
| ... selective keys | fzf | 31 ms, max 81 (fzy 54, max 79) | under 30 ms | Yes |
| ... deleting | fzf | 46 ms, max 105 | under 40 ms | Yes: keep the results of shorter queries |
| Key to right list, 789k real paths | fzf | 55 ms, max 73 (fzy 73) | under 50 ms | Yes |
| Key to right list, long log lines | fzy | 57 ms, max 85 (fzf 63, max 114) | under 55 ms | Yes |
| Echo of a key, 2M | fzy = fzf | 0.37 and 0.39 ms; p99 1.0 and 6.2 | p99 under 1 ms | Median is a tie at the harness floor. p99 yes |
| Typing while loading: key to list | see section 2 | sk 10 ms but wrong after deletions; best correct tool is peco, 52 ms, p99 123; fzf 155, p99 214 | **under 10 ms, p99 under 100, right after deletions** | Yes. Best opening of all |
| Longest gap between updates while loading | sk | 23 ms at 1M lines/s, 13 ms at 200k (fzf 107 and 115) | under 20 ms and under 13 ms | Yes, but a 16 ms redraw limit misses the second |
| Fast typing (30 ms per key), 2M: last key to list | fzf | 8.5 ms, max 9.8 (fzy 35, sk 85) | under 8 ms | Hard: fzf reuses results of the prefix. Needs the same cache |
| ... on 100k | fzf | 5.2 ms, max 8.9 | under 5 ms | Within noise |
| Quit during a 2M scan | fzf | 9.0 ms, max 13 | under 8 ms | Yes |
| Quit while input is still arriving | sk = tv | 22 ms (fzf 87) | under 20 ms | Yes |
| Memory, interactive, 10 lines | fzy | 1.7 MB (zf 5.9, sk 7.8, fzf 8.9) | under 1.7 MB | **Unlikely.** `bfzf` uses 2.4 MB without a UI. Second place is realistic |
| Memory, interactive, 100k, after typing | zf | 20 MB (tv 22, fzy 23, fzf 39) | under 20 MB | Yes |
| Memory, interactive, 2M, loaded only | fzf = fzy | 213 and 214 MB | under 200 MB | Yes |
| Memory, interactive, 2M, after typing | zf | 257 MB (tv 289, fzy 349, fzf 632, sk 925) | under 200 MB | Yes. Floor about 100 MB: 74 of text, 8 of offsets, 16 of signatures |
| Memory, filter, 10 lines | zf | 1.54 MB resident, 1.13 footprint | under 1.5 MB | **Unlikely**: `bfzf` is at 2.44 resident, 1.26 footprint |
| Memory, filter, 100k | fzy | 7.9 MB (`bfzf` 10.1, zf 13.6, fzf 19) | under 7.5 MB | Yes, if lines that don't match are dropped while reading |
| Memory, filter, 2M, selective | fzy | 95 MB for a 74 MB file (`bfzf` 212, fzf 221) | under 90 MB | Same condition. Keeping all input makes it impossible |
| Memory, filter, 2M, broad | zf = fzy | 205 MB (fzf 520) | under 200 MB | Yes |
| Idle | zf, fzy, peco | 0 wake-ups, 0% CPU (fzf 31/s, tv 63/s, sk 136/s) | exactly 0 | Yes, a tie. The design's "at most 1/s" would lose |
| Binary size | fzy | 81 kB (zf 433 kB, `bfzf` 1.2 MB, peco 4.5, fzf 5.6, sk 6.8, tv 7.2, gum 13.9 MB) | under 81 kB | **No.** Smaller than fzf is easy; zf is doubtful |
| Dynamic libraries | fzy, zf, `bfzf` | libSystem only | the same | Yes, a tie |
| Filter, 2M, selective | fzy | 100 ms (fzf 152); `bfzf` 52 | under 52 ms | Yes |
| Filter, 2M, broad | fzy | 288 ms (fzf 1507); `bfzf` 109 | under 109 ms | Yes |
| Filter, real paths, selective | fzy = sk-frizbee | 98 ms (fzf 137); `bfzf` 70 | under 70 ms | Yes |
| Filter, long log lines | sk-frizbee | 77 ms (fzf 142); `bfzf` 57 | under 57 ms | Yes |
| Filter, Cyrillic query | fzy | 15.5 ms (fzf 93); **`bfzf` 19.8** | under 15 ms | Hard: fzy compares bytes and folds no case beyond ASCII |
| Hostile input | none is clean | section 5 | pass all | Yes |

**Being best in every single row isn't realistic.** Binary size and memory on tiny inputs belong to fzy and zf, which are small C and Zig programs. Being best among tools with fzf's features is realistic in every row.

## 2. Typing while input is loading

**Definition.** A producer writes 40-byte lines at a fixed rate. Each line holds the first *c* letters of `quartz`, *c* from 0 to 6, and no other letter of that word. After *j* typed letters the best rows are the first lines with *c* >= *j*, and some have exactly *j*. A list therefore answers the current query if and only if the lowest *c* on screen is *j*. Keys go out every 240 to 360 ms, whether or not the tool keeps up.

- **Echo**: key sent to the first presented frame whose prompt shows the new query.
- **Reflects**: key sent to the first presented frame with the new prompt and rows that answer it. If the next key comes first, the key is **missed**, and the interval is used as a lower bound.
- **Longest gap**: longest time without a visible change of counter or rows, from first list to end of input.

2M lines over 2 s (19 runs):

| tool | echo p50 / p99 | reflects p50 / p99 | missed | counter wrong at that moment | longest gap ms | footprint MB |
|---|---|---|---|---|---|---|
| fzf | 0.18 / 9.1 | **155 [148-166] / 214** | 0 of 120 | 0 | 107 [105-111] | 281 |
| sk | 0.90 / 37 | 10.1 [8.3-16.5] / 343 | 8 of 122 | **86 of 122** | 23 [20-24] | 315 |
| tv | 42 / 76 | 90 [76-95] / 217 | 0 of 121 | 0 (shows no total) | 110 [102-119] | 183 |
| peco | 0.25 / 33 | 51.6 [51.6-52.6] / 123 | 0 of 118 | 0 (shows no total) | 102 [100-104] | 611 |

Endless input, 200k lines/s, typing for 4 s (10 runs; includes deletions):

| tool | echo p50 / p99 | reflects p50 / p99 | missed | longest gap ms | footprint MB |
|---|---|---|---|---|---|
| fzf | 0.33 / 5.2 | **159 [150-164] / 214** | 0 of 129 | 115 [113-118] | 307 |
| sk | 0.72 / 6.7 | 241 [23-249] / 694 | **66 of 130** | 13 [11-17] | 278 |
| tv | 29 / 82 | 73 [70-82] / 146 | 0 of 130 | 161 [141-180] | 98 |

- **fzf's "up to 200 ms" is confirmed**, slightly exceeded: p99 214 ms, largest 228 ms. The prompt still echoes at once. After loading, the same tool answers a key on 2M lines in 40 ms, so most of the delay is waiting. That fits the coordinator's sleep of up to 100 ms per loop in `core.go`; I did not instrument fzf to prove it.
- **skim has a bug here.** After deleting a character while input arrives, it keeps the list of the longer query. In three separate checks it was still wrong 4 s later (458,000 matches shown, about 300,000 true). fzf corrected itself in 127 to 148 ms, tv in 88 to 100 ms.
- peco lists matches in input order, without ranking, which makes its job easier.
- zf, fzy and gum show nothing until input ends, so typing while loading **can't be measured**. With endless input they never appear.

## 3. Interactive results

"Right list" is the first presented frame with the right match count and only matching rows. "Final paint" is the last visible change. They differ only for skim, which shows an activity indicator and removes it about 0.5 s later. The old harness could only report the second, and it would have charged skim 713 ms instead of 401.

**2M generated paths, `srvauth` typed and deleted (10 runs; peco 4)**

| tool | all keys p50 / p99 | broad typed | selective typed | deleting | echo p50 / p99 | CPU ms | RSS MB |
|---|---|---|---|---|---|---|---|
| fzf | 40 [37-44] / 113 | 87 [80-93] / 121 max | 31 [30-38] / 81 max | 46 [40-49] / 105 max | 0.39 / 6.2 | 3974 | 632 |
| sk | 187 [183-191] / 494 | 401 [385-416] / 526 max | 111 [106-115] / 394 max | 185 [171-191] / 494 max | 14 / 29 | 11763 | 925 |
| tv | 170 [166-179] / 301 | 240 [226-253] / 305 max | 100 [97-115] / 214 max | 192 [188-209] / 287 max | 47 / 82 | 7055 | 289 |
| zf | 293 [289-298] / 866 | 820 [796-828] / 895 max | 205 [199-210] / 481 max | 359 [342-369] / 866 max | 293 / 866 | 5688 | 257 |
| fzy | 64 [63-69] / 129 | 114 [110-117] / 124 max | 54 [52-56] / 79 max | 73 [70-74] / 145 max | 0.37 / 1.0 | 6873 | 349 |
| peco | 472 [456-483] / 757 max | 655 [655-658] | 140 [133-149] | 507 [505-514] | 0.82 / 62 max | 21336 | 1510 |

**100k generated paths, same query (10 runs; peco 6, gum 1)**

| tool | all keys p50 / p99 | broad typed | selective typed | deleting | echo p50 / p99 | RSS MB |
|---|---|---|---|---|---|---|
| fzf | 4.1 [3.7-4.5] / 17.6 | 9.5 [7.5-10.5] | 6.3 [5.5-8.0] | 2.1 [1.9-2.4] | 0.40 / 3.2 | 39 |
| sk | 23 [22-25] / 46 | 35 [33-38] | 19 [18-22] | 24 [22-26] | 7.5 / 18 | 74 |
| tv | 63 [52-72] / 146 | 94 [72-98] | 50 [46-51] | 77 [71-96] | 48 / 77 | 22 |
| zf | 27 [26-30] / 54 | 42 [37-44] | 26 [24-27] | 28 [26-33] | 27 / 54 | 20 |
| fzy | 6.9 [5.8-8.9] / 17.8 | 15.8 [14-17] | 5.2 [4.4-6.9] | 7.5 [6.1-11.7] | 0.40 / 1.1 | 23 |
| peco | 90 [77-95] / 119 max | 104 [89-111] | 65 [63-68] | 96 [92-102] | 1.1 / 54 max | 90 |
| gum | 83 to 1676 | about 1600 | 83 to 1410 | 142 to 1624 | same as list | 124 |

**Other corpora, all keys, typed and deleted (6 runs)**

| tool | 789k real paths, `frwkbun` | 100k real paths, `frwkbun` | 200k log lines, `tokenwrk` | 200k non-ASCII, `файл` (final paint) |
|---|---|---|---|---|
| fzf | 55 [54-57] / 73 max | 9.3 [7.7-10.4] / 32 max | 63 [62-64] / 114 max | 4.1 [4.0-5.5] / 41 max |
| sk | 185 [181-188] / 261 max | 42 [42-43] / 63 max | 235 [235-237] / 307 max | 60 [58-66] / 78 max |
| tv | 127 [120-143] / 226 max | 85 [76-92] / 144 max | 144 [141-161] / 250 max | 74 [71-76] / 124 max |
| zf | 269 [268-272] / 366 max | 48 [46-51] / 71 max | 173 [169-174] / 194 max | 6 of 6 failed |
| fzy | 73 [71-76] / 107 max | 13.7 [13-15] / 23 max | 57 [56-60] / 85 max | 10.6 [9.8-12.9] / 18 max |

zf's failures are its own: Backspace removes one byte of a Cyrillic letter, so the prompt shows a broken character and matches change (10,858 instead of 10,877). For that query most prefixes have the same count, so only the final paint is meaningful there.

**Start, load, cancel, quit, idle**

| tool | first list, 10 lines | first list, 100k | first list / all counted, 2M | burst 100k | burst 2M | quit in 2M scan | quit while loading | idle CPU % | wake-ups/s |
|---|---|---|---|---|---|---|---|---|---|
| fzf | 25 [24-27] | 23 [22-24] | 33 / 126 | 5.2 / 8.9 | 8.5 [8.5-8.8] / 9.8 | 9.0 / 13 | 87 / 96 | 0.12 | 31 |
| sk | 19 [15-22] | 17 [16-18] | 14 / 167 | 9.0 / 13 | 85 [84-86] / 90 | 62 / 69 | 22 / 31 | 0.93 | 136 |
| tv | 104 [100-114] | 110 [82-129] | 99 / 291 | 46 / 59 | 97 [93-114] / 123 | 25 / 37 | 22 / 24 | 0.79 | 63 |
| zf | 8.4 [7.7-8.6] | 12.8 [12-14] | 89 / 89 | 11 / 11 | **2533** / 2694 | **869** / 1992 | no exit in 3 s | 0 | 0 |
| fzy | 5.3 [4.8-5.8] | 8.9 [7.0-9.8] | 75 / 75 | 7.0 / 11 | 35 [34-37] / 41 | 102 / 108 | no exit in 3 s | 0 | 0 |
| peco | 19 [17-28] | 14 [11-18] | 11-25 / 1810 | - | - | - | - | 0 | 0 |
| gum | 76 [70-96] | about 690 | about 14,600 | - | - | - | - | **49** | 217 |

After a slash: largest value. Burst is last key to right list, keys 30 ms apart. Quit times run from the quit key to the end of the process. 100k start: 10 runs; 2M start: 3 runs; idle: 6 runs of 10 s.

## 4. Filter mode, memory, size

Wall ms, `cat FILE | tool --filter Q | cat` (10 runs, 20 for the small ones):

| tool | 10 lines | 100k `srvauth` | 2M `srvauth` | 2M `s` | 2M no match | real `frwkbun` | real `f` | log `tokenwrk` | `zurich` | `файл` |
|---|---|---|---|---|---|---|---|---|---|---|
| fzf | 4.25 | 11.8 | 152 [150-154] | 1507 [1463-1529] | 101 | 137 | 431 | 142 | 92 | 93 |
| sk | 5.51 | 14.5 | 165 [164-168] | 795 [727-915] | 141 | 165 | 245 | 271 | 46 | 58 |
| sk-frizbee | 5.49 | 13.9 | 154 [150-155] | 700 [576-735] | 134 | 98 | 158 | 77 | 27 | 27 |
| zf | 2.56 | 16.8 | 285 [283-287] | 2750 [2713-2904] | 178 | 264 | 1004 | 257 | 43 | 39 |
| fzy | 2.63 | 7.4 | 100 [100-102] | 288 [284-334] | 85 | 98 | 147 | 91 | 16 | 15.5 |
| bfzf | 2.84 | 5.1 | 52 [51-53] | 109 [106-116] | 44 | 70 | 82 | 57 | 10 | 19.8 |

The tools don't return the same sets on every query: fzf finds `Zürich` for `zurich` (27,964 lines, skim 14,535). Read the non-ASCII columns as cost, not as equal work. tv, peco and gum have no filter mode.

Peak resident MB:

| tool | filter 10 | filter 100k | filter 2M `srvauth` | filter 2M `s` | interactive 10 | 100k loaded / typed | 2M loaded / typed |
|---|---|---|---|---|---|---|---|
| fzf | 6.6 | 19.2 | 221 | 520 | 8.9 | 20 / 39 | 213 / 632 |
| sk | 6.0 | 24.3 | 265 | 685 | 7.8 | 55 / 74 | 647 / 925 |
| tv | - | - | - | - | 10.4 | 22 / 22 | 288 / 289 |
| zf | 1.54 | 13.6 | 205 | 205 | 5.9 | 20 / 20 | 257 / 257 |
| fzy | 1.59 | 7.9 | 95 | 205 | 1.7 | 12 / 23 | 214 / 349 |
| peco | - | - | - | - | 10.6 | 28 / 90 | - / 1510 |
| gum | - | - | - | - | 25 | - / 124 | 1114 (footprint 1396) / - |
| bfzf | 2.44 | 10.1 | 212 | 284 | - | - | - |

fzf triples its memory once you type on 2M lines. Footprint values are in the raw data; they are 1 to 3 MB lower for small runs and within a few percent for large ones.

| tool | binary bytes | stripped | stripped, `xz -9` | dynamic libraries (all part of macOS) |
|---|---|---|---|---|
| fzy | 80,688 | 70,216 | 9,164 | libSystem |
| zf | 432,896 | 383,400 | 134,084 | libSystem |
| bfzf | 1,215,174 | 1,215,176 | 431,228 | libSystem |
| peco | 4,481,042 | 4,481,080 | 1,273,956 | libSystem, libresolv |
| fzf | 5,563,650 | 5,563,688 | 1,635,088 | libSystem, libresolv |
| sk | 6,810,656 | 6,810,680 | 1,854,704 | libSystem, libiconv |
| tv | 7,227,744 | 7,227,752 | 2,319,632 | libSystem, libiconv, libobjc, Foundation, CoreFoundation |
| gum | 13,881,018 | 13,881,018 | 3,356,868 | libSystem, libresolv |

## 5. Robustness

One run each unless noted. "ok" for the byte cases means that filter mode and picking with Enter both returned the exact bytes.

| Case | fzf | sk | tv | zf | fzy | peco | gum |
|---|---|---|---|---|---|---|---|
| Invalid UTF-8, `a\xffb\xc3(c` | **changed**: bad bytes become `EF BF BD` | **line dropped** (0/2) | **no match**; Enter returns the query `b` | ok | ok | ok | **changed** to `EF BF BD` |
| NUL in line, `a\0b` | ok | ok | ok | ok | **cut at NUL**, 0 matches | ok | **no match** |
| CRLF | ok | **`\r` removed** | ok | ok | ok | **`\r` removed** | ok |
| No final newline | ok | ok | ok | ok | ok | ok | ok |
| 10 MB line | ok | ok | **no output, killed after 3 s** | ok | ok, 0.5 s to exit | **0 matches** | **still on `ne` after 3 s, killed** |
| 1x1 terminal | ok | ok | ok | **crash**, SIGABRT | **hangs**, terminal left raw | ok | ok |
| 300 resizes in 1.5 s, typing `srv` (3 runs) | **first key lost**, shows `rv` (2 of 3) | ok | **all keys lost** (3 of 3) | **crash**, integer overflow | ok | **broken rows** (2 of 3) | ok |
| SIGTERM while loading | ok, 86 ms, exit 130 | 4 ms, **terminal not restored** | 6 ms, **not restored** | ok, 5 ms | 4 ms, **tty settings not restored** | ok, 8 ms | ok, 9 ms |
| Query and Enter in one write, 100k (5 runs, gum 1) | **stale 5 of 5** | **stale 5 of 5** | a match, 5 of 5 | best match | best match | **stale 5 of 5** | a match, after 5 s |
| Same, 2M (1 run) | **stale** | **stale** | **stale** | best match, 2.8 s | best match, 54 ms | **stale** | - |
| Same, 0.7 s into loading (5 runs) | **stale 5 of 5** | **stale 5 of 5** | **stale 4 of 5** | **no answer in 15 s** (1 run) | a match, after input ended (1 run) | **stale 5 of 5** | - |

- "Stale" means the returned line does not match the typed query. Example: `srvauth` + Enter gives `src/service.router142.h` in fzf, sk and peco. This backs design rule 2.
- **`07-proof.md` is wrong on one point**: it says fzf passes `a\xffb` through unchanged. fzf 0.77 returned `61 ef bf bd 62` in every form I tried (`--filter b`, `--filter ''`, `--literal --no-sort`). bff must choose between copying this and keeping the bytes; the differential test must know.
- fzf's lost key was checked separately: without resizes `srv` arrives, with resizes the first key vanished in 4 of 4 runs, also at one resize every 30 ms. A single resize lost nothing.
- skim also prints `Error: Broken pipe` when its output goes to `head`.
- zf's silence after early typing looks like discarded type-ahead; I did not confirm that in its source.

## 6. Harness changes

- `latency.py`: **stale screens.** Without an oracle it accepted any screen that stayed quiet for 150 ms, so slow tools were timed on their old list. `--tool NAME` now uses an adapter from `tools.py` (prompt, counter position, quit key) and accepts a screen only if the match count equals an independent count **and** every visible uncut row contains the query as a subsequence. Runs without `--tool` or `--oracle` print a warning.
- **Source of the count**: each tool's own filter mode for fzf, sk, zf, fzy. tv and peco have none; `fzf --filter` serves, since all match plain lower-case queries as subsequences, and every settled count agreed. gum shows no counter: two slow runs record its screens, which must agree, and a timed run must reach the same screens.
- **zf's 4 failed runs**: zf prints its counter on the prompt row. With `--echo-slack 0` that row never counted as showing the query, so every run failed (reproduced). The adapter handles it, and zf then passed all its ASCII runs.
- `--stream` and `--endless` measure typing while loading. `--selftest` checks them against a fake picker that logs its paints: echo late by 0.17 ms (max 0.30), list by 0.07 ms (max 0.50), gap by 0.19 ms (max 0.30). Never early. An earlier run had one 0.9 ms echo and one 3.8 ms paint outlier.
- Tools now get an empty private `HOME`, because tv writes configuration files. My first look, before this, created `~/.config/television` and two files in `~/Library/Application Support/com.television`; I removed those. An empty `television.log` from an earlier run remains there.
- New: `score.py` (one round of one measurement), `scoreboard.sh` (all rounds), `board.py` (tables), `robust.py`, `corpora.py`.

## 7. Commands

```sh
cd bench
python3 corpora.py                                  # builds missing corpora, prints SHA-256
lockf -k .lock python3 latency.py --selftest --runs 9
./scoreboard.sh 10                                  # takes the lock for each short run
for i in $(seq 9); do lockf -k .lock python3 score.py stream 1000000 0 fzf,sk,tv,peco
                      lockf -k .lock python3 score.py burst paths-2m.txt srvauth fzf,sk,tv,fzy; done
for i in 1 2 3; do lockf -k .lock python3 score.py start paths-2m.txt - fzf,sk,tv,zf,fzy; done
lockf -k .lock python3 score.py keys  paths-100k.txt srvauth gum --timeout 6
lockf -k .lock python3 score.py start paths-2m.txt - gum --timeout 40
python3 board.py                                    # every table, from results/raw.jsonl
for c in badutf8,nul,crlf,nofinal long10m tiny sigterm stale; do
  lockf -k .lock python3 robust.py $c fzf,sk,tv,zf,fzy,peco,gum; done
lockf -k .lock python3 robust.py storm fzf --repeat 3       # same for each tool
lockf -k .lock python3 robust.py stale2m fzf                # one tool at a time
lockf -k .lock python3 robust.py staleload fzf,sk,tv,peco
BFF=/path/to/bff ./scoreboard.sh 10 fzf,bff,sk,tv,zf,fzy    # when bff has a UI; untested
```

Raw data: `bench/results/raw.jsonl`, `gum.jsonl`, `robust.jsonl`; all tables in `results/board.md`.

| Corpus | Lines | Bytes | Source |
|---|---:|---:|---|
| `paths-2m`, `paths-100k`, `paths-10` | 2,000,000 and its first lines | 74,025,397 | `gen.py`, seed 42 |
| `paths-real` | 789,192 | 92,774,017 | `find /usr /System/Library /opt/homebrew /Library/Developer` on this Mac |
| `real-100k` | 100,000 | 11,752,596 | evenly spaced lines of `paths-real` |
| `log-200k` | 200,000 | 49,216,353 | seed 42, 80 to 400 bytes, one line in 2,000 about 10,000 |
| `unicode-200k` | 200,000 | 10,722,020 | seed 42, accents (half decomposed), CJK, Hangul, Cyrillic, emoji |
| `stream-2m` | 2,000,000 | 80,000,000 | `latency.py` |

## 8. Not measured, and doubts

- **Typing while loading** for zf, fzy, gum: they show nothing before end of input.
- **gum**: not timed key by key on 2M lines (14.6 s to the first list, then it had to be killed). Its 100k numbers are one run.
- **peco** on 2M: 4 runs. No burst or quit test for peco and gum.
- **Mains power, low power mode off**: not possible tonight. Battery fell from 62% to 14%.
- fzf's own runs on 2M, split in alternating halves, gave 41.8 and 37.6 ms. **Differences under about 15% are not evidence.**
- The real corpus is one developer Mac. `paths-real` can't be rebuilt elsewhere.
- tv's idle and echo figures reflect its default tick rate; no tool was tuned.
- Terminal drawing time, Linux, tmux and ssh are not covered. Wake-ups count the picker process only.
- Best guess, not measured: the 100 MB memory floor and every "Realistic?" verdict.
