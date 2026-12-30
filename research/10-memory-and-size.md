# Memory and binary size

Mac M2 (4P+4E), 8 GB, battery, **low power mode**, load average 3-9 from other work. Blood 0.0.26. MB = 1e6 bytes. RSS and "footprint" are peaks from `/usr/bin/time -l`; medians of 3-9 rounds, order shuffled, input piped from `cat` unless noted. Wall times are noisy at the 10-20% level; memory repeats within about 1 MB.

Code: `spike/store` (`st`). Harness: `measure.py`. Data: `paths-2m.txt` (2M synthetic lines, 74.0 MB) and a real `find` listing of this Mac (700k lines, 92.7 MB, median line 125 bytes, in directory order; kept in scratch, not in the repo).

**The spike's matcher is a stand-in** (case-insensitive subsequence, score = span then length). Memory, sets, counts and order are tested. Its times are not a claim about fzf's scoring kernel.

## Answer

| 2M lines, peak RSS MB | bff spike | fzy | zf | fzf |
|---|---|---|---|---|
| `--filter`, no match | **4.3** | 94 | | |
| `--filter srvauth` (43k hits) | **8.3** | 95 | 205 | 221 |
| `--filter s` (1.79M hits, sorted) | **58** | 205 | 205 | 540 |
| Everything held for interactive use, packed | **40** | 95 | 205 | 221 |
| Same, raw text | 76 | | | |

fzy, zf and fzf were only run in filter mode; the last two rows compare against their selective filter runs.

Three ideas do nearly all of it:
1. **`--filter` never stores the input.** Match each block as it arrives, keep only hits.
2. **LZ4-pack 64 KiB blocks** as they arrive. Text drops below its input size: 2.1x on synthetic paths, 9.4x on the real listing.
3. **Top-K plus exact counts**, never a list of all matches.

## 1. Ingest

`cat` into fixed chunks, bytes read into their final place; only the line cut by a chunk end is copied.

| Layout, 1 MiB chunks | RSS | Footprint | Wall ms | Index bytes/line |
|---|---|---|---|---|
| `cat` (floor) | 1.2 | 1.2 | 17 | |
| Text only | 76.0 | 75.6 | 34 | 0 |
| + every 64th line start (u32) | 76.2 | 75.8 | 37 | 0.06 |
| + u16 starts | 80.9 | 80.5 | 42 | 2 |
| + u32 starts | 84.4 | 83.9 | 42 | 4 |
| u16, 64 KiB chunks | 82.3 | 81.8 | 34 | 2 |
| u16, 256 KiB / 4 MiB chunks | 80.4 / 80.6 | 79.9 / 80.2 | 40 / 42 | 2 |

- Text only costs 2.0 MB above the input, 1.2 of which any process pays.
- u16 starts work in chunks over 64 KiB with a small table of the first line in each 64 KiB page.
- Finding every line, one thread, 2M lines: 7.6 ms from newline masks with **no index**, 2.2 ms from u16 starts, 19.5 ms calling `find_byte` per line. Random access to one line: 82 ns with u16, 217 ns with the sparse index.
- **Recommendation: no per-line index.** The kernel reads the text anyway, so it should take newlines from the same vector load.

**Exactness.** Rebuilt output matched the input checksum for all four layouts at 4 KiB, 64 KiB and 1 MiB chunks: empty input, no final newline, 3 MB and 5 MB lines, blank lines, random bytes, and the 2M file. NUL-separated input was checked at 64 KiB for all four, and 1-byte writes (98k reads) for u16 at 64 KiB.

**Regular file on stdin** (74 MB)

| | RSS | Footprint | 50 full passes, wall ms |
|---|---|---|---|
| `mmap` | 76.2 | **1.4** | 75 |
| `pread` each pass, store nothing | **3.1** | 2.3 | 119 |
| Read into raw chunks | 76.7 | 75.9 | 86 |
| Read and pack | 41.1 | 40.3 | 299 |
| fzy / bfzf, one filter run | 95 / 79 | 95 / 78 | |

`mmap` does not save RSS: touched file pages count in full. It does save footprint, because clean file pages can be dropped by the kernel. Quoting only the footprint would flatter us. Both `mmap` and `pread` go wrong if the file changes during the session (`mmap` crashes if it shrinks), so copy and pack for interactive use. `--filter` streams either way: 9.3 MB from a file.

## 2. Optional columns (2M lines, one thread)

| Column | Bytes/line | RSS added | Build ms, beyond walking lines |
|---|---|---|---|
| 8-byte signature | 8 | +16.3 | 23 |
| 4-byte signature | 4 | +8.1 | 24 |
| Trimmed length, u16 | 2 | +4.7 | 1.5 |
| Flags, u8 | 1 | +2.1 | 2.4 |

Lines passing the signature test:

| Query | Matches | 8-byte | 4-byte |
|---|---|---|---|
| test | 593,221 | 1,580,428 | same |
| srvauth | 42,959 | 194,065 | same |
| srcmain | 64,811 | 646,077 | same |
| main.go | 29,764 | 374,646 | same |
| token77 | 3,160 | 95,714 | 232,274 |

- **4 bytes filter as well as 8 on every query tried except the one with digits.** If a signature is kept, use 4 bytes: 26 letters, 3 bits for digits, 3 for the rest. Scanning either column takes 0.3-1.2 ms on one thread.
- Drop length and flags. Length is known once newlines are found; keep "all ASCII" as one bit per block.
- Beside packed text (17 bytes/line synthetic), a 4-byte signature adds 24%. It cannot skip unpacking unless a whole block fails, and at 10% pass rate with about 1,800 lines per block that will not happen. The kernel work must show that it pays.

## 3. Search-time memory (8 threads)

| After 50 queries, broad and narrow | RSS | Over loaded text |
|---|---|---|
| Loaded only | 76.2 | |
| Top 128 + exact count | 76.5 | **+0.3** |
| + one survivor bit per line | 76.9 | +0.7 |
| All matches kept and sorted | 144.1 | +67.9 |
| All matches, after 1 query | 117.0 | +40.7 |

Top-K memory is flat from query 1 to 50. Reused per-worker buffers are what keep it flat.

**Full sorted output.** Hits stay packed with a 4-byte rank each. Ranks are sampled and cut into ranges; each pass unpacks only one range, sorts it and prints it. A single rank too big for a pass is streamed in input order with no sort.

| `--filter s`, 1.79M hits | RSS | Wall ms |
|---|---|---|
| Passes of 8 MB (10) | 58 | 150 |
| Passes of 4 MB (23) | 53 | 250 |
| fzy | 205 | 263 |

Checked byte for byte against a keep-everything Python sort: 18 cases, including 20 KB passes, heavy ties, giant lines and the real listing.

## 4. Compression pays

I expected to kill this. The measurements say keep it.

| | Input | Packed text | Peak RSS | Ingest wall | Extra per full scan |
|---|---|---|---|---|---|
| Synthetic | 74.0 | 34.7 | **40.2** (raw 76.3) | 46 ms (raw 35-49) | **+3.8 ms** |
| Real listing | 92.7 | 9.9 | **15.1** (raw 95.1) | 34 ms (raw 43) | **+1.1 ms** |

- Extra per scan = (packed - raw) wall over 50 passes on 8 threads, counting newlines only, i.e. the worst case for relative cost.
- Loading is not slower because buffers are recycled and stay in cache. It does cost CPU: 170 ms against 10 ms on synthetic data.
- Unpacking runs at 2.7 GB/s on one thread (stock `lz4` 1-thread: 3.3 GB/s synthetic, 9.4 GB/s real).
- With the stand-in matcher, 50 queries took 797 ms packed against 657 raw (+21%), and 385 against 318 (+21%) on the real listing. **A faster kernel makes that percentage worse; the milliseconds stay.**
- Blocks that shrink by less than 1/8 are stored raw.
- Round trips matched checksums on 8 inputs. The codec is about 100 lines of safe Blood; std has no LZ4. `pkg/lz4` exists and was not compared.

**Front coding was not built.** LZ4 already takes the shared prefixes, and it also handles unsorted input.

**Trade-off to decide.** Packing is not free on key latency. Raw already beats fzy on memory (76 against 95), so there are two honest choices: pack always (40 MB, about +4 ms per broad key at 2M lines), or keep raw text up to a limit and pack past it. I recommend the second with a limit near 32 MB: small and medium lists lose nothing, and the 2M case stays well under everyone. *Expected, not built:* about 55 MB on the synthetic file.

## 5. Small inputs

| Peak RSS / footprint MB | cat | bff filter | bff raw + 10 searches | fzy | zf | fzf |
|---|---|---|---|---|---|---|
| 10 lines | 1.1 / 1.2 | 2.1 / 1.3 | 2.3 / 1.5 | **1.6** / 1.3 | **1.5** / 1.1 | 6.5 / 3.9 |
| 10k lines | 1.2 / 1.2 | 2.7 / **1.9** | 2.7 / 1.9 | **2.5** / 2.2 | 2.7 / 2.3 | 9.8 / 7.1 |
| 100k lines | 1.2 / 1.2 | **7.2 / 6.4** | 6.0 / 5.2 | 9.0 / 8.7 | 13.6 / 13.2 | 24.0 / 21.2 |

- **On tiny inputs we do not win RSS**: fzy and zf are about 0.5 MB lower at 10 lines. The gap between our RSS and footprint (0.8 MB, against 0.3 for fzy) is probably mapped program pages, so a smaller binary should narrow it. Not proven.
- Threads are cheap: at 10k lines, 8 threads instead of 1 cost +0.25 MB in top-K search. Worker stacks are 512 KiB of address space, and only touched pages count.
- The first 1 MiB runs on the reading thread with no pool. That cut 10k-line filter from 4.6 to 2.7 MB.
- The terminal UI is not in these numbers.

## 6. Binary size

**81 KB (fzy) is not reachable.** A Blood program whose `main` returns 0 is 85 KB at the smallest setting tried. Adding the task pool alone brings it to 220 KB.

| Program, bytes | default (= `--opt 3`) | `--opt s --lto full` | `--opt z --lto full` |
|---|---|---|---|
| Empty `main` | 152,776 | 85,448 | 85,432 |
| Raw read and write | 169,592 | | 102,248 |
| + task pool | 387,016 | 252,712 | 220,136 |
| + pool and channels | 403,688 | 269,304 | 236,776 |
| Plain OS threads and a channel, no pool | 386,968 | | 220,200 |
| Print + `cli` derived parser, 4 options | 683,368 | 499,464 | 434,632 |
| Case folding + display width | 219,256 | 151,800 | 151,896 |
| This store spike | 636,192 | 401,984 | 353,408 |
| The tty spike | 835,352 | 568,312 | 486,888 |

- **`cli` is the heavy one:** about +400 KB over a hello-world at `s` (102 KB). bff parses fzf's grammar itself, so do not use it.
- Avoiding the pool by using plain threads saves nothing.
- Unicode folding and width cost about 50 KB.
- In a `--symbols` build of the tty spike (686 KB of code), `std.rt` is 334 KB: 109 KB pool, 44 KB task execution, 28 KB profiling, 21 KB lock checking. I found no flag that drops the last two.
- `strip` saves nothing: release builds are already stripped. `--symbols` adds 200-360 KB, so never ship it.

| Store spike build | Bytes | Broad filter | 50 unpack passes | 20 searches |
|---|---|---|---|---|
| `--opt 3` (default) | 636,192 | 149 ms | 287 ms | 308 ms |
| `--opt 2` | 585,872 | 150 | 289 | 285 |
| `--opt s` | 453,440 | 150 | 289 | 298 |
| **`--opt s --lto full`** | **401,984** | 149 | 293 | 299 |
| `--opt z` | 403,856 | 165 | 292 | 320 |
| `--opt z --lto full` | 353,408 | 167 | 298 | 334 |
| `--opt 3 --lto full` | 600,016 | 148 | 290 | 278 |

**Use `--opt s --lto full`:** 37% smaller, with no loss beyond noise on filter and unpacking, and at most a few percent on the scalar search loop. `z` costs about 10%. Re-check with the real scoring kernel, which leans on inlining: `s` may hurt it more.

**Target for the full tool** (*expected, not measured*): 0.7-0.9 MB with `--opt s --lto full`. The tty spike is already 0.57 MB, before the scorer, option grammar, bindings and preview. That is above fzy (81 KB) and zf (433 KB), below bfzf (1.2 MB), and about 7x smaller than fzf (5.6 MB).

## Recommended layout

| Part | Bytes per line, synthetic / real |
|---|---|
| Packed 64 KiB blocks, back to back in 1 MiB segments | 17.4 / 14.1 (input: 37 / 132) |
| Block record (40 bytes per block) | 0.02 / 0.08 |
| Line index, length, flags | 0 |
| Signature, only if the kernel proves it | 4 |
| Per worker: 64 KiB unpack buffer, 16 KiB pack table, top-K | fixed |
| Blocks in flight: 24 x 64 KiB | 1.6 MB fixed |

Interactive use needs one thing the spike lacks: a partly filled block must be searchable at once, so publish a copy of the open tail at most once per frame and replace it when the block fills. Cache the text of visible rows, since drawing 50 rows could unpack 50 blocks (about 1 ms, *estimated*).

## Dead ends

- Keeping all matches: +41 to +68 MB for nothing the screen shows.
- u32 line starts, and 8-byte signatures: twice the memory for little or no gain.
- `mmap` as a memory win: footprint only.
- Growing buffers by doubling: old copies stay resident. Reserving gather buffers up front cut the broad filter from 70 to 58 MB.
- Starting the pool for small inputs.
- Spilling the pipe to a temp file: would hide memory in the page cache and write the user's data to disk. Not tried.

## Not verified

Linux; long interactive sessions; real logs or shuffled real paths (the real listing is in directory order, which flatters LZ4); mains power; memory with fzf's real scorer and its scratch space; other rivals beyond the table above in broad or small cases.
