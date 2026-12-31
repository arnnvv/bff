# bff: Blood fuzzy finder

Design from the research in `research/00` to `11`. **[measured]** means timed on this Mac; **[source]** means read in code; bff's own results are in [README.md](README.md) and `research/12` to `15`.

## Goal

A drop-in replacement for fzf with the lowest typing lag on large and still-loading lists, the same ranking by default, and no stale results.

UNIX rules: one job, plain lines in and out, input bytes returned unchanged, useful exit codes, silent when idle, no config files, daemon or network by default.

Not goals for v1: Windows, fish, Nushell, `--listen`, tmux popups, JSON/CSV parsing.

## What the evidence says

- Blood's existing filter beats fzf 2.3-3.0x on piped selective queries over 2M lines [measured, alternated runs, low power mode]. Peak memory there is about equal, 211 vs 221 MB.
- fzf's lag on 100k lines is already about 4 ms per key [measured]. No visible win exists there. Aim for parity.
- **Typing while loading is the best opening.** fzf takes 155 ms at the median and 214 ms at p99 [measured]. skim is faster but shows wrong lists after a deletion.
- Matching can be 7-34x faster than fzf's matcher on most queries over real paths, one thread, same scores and top 200 [measured in `spike/kernel`, not yet in a whole program]. One-letter queries can be near parity (`s`: 1.1x).
- The full 74 MB list fits in 41 MB, and a selective filter runs in 8 MB [measured in `spike/store`, simplified matcher].
- Query plus Enter in one write returns a non-matching line in fzf, skim and peco every time [measured].
- Only 8% of the finder bugs in fzf's changelog are matching bugs; 43% are rendering, previews and stale state. Correct UI state matters as much as speed.
- `bfzf` differs from fzf on 264 of 600 random queries, so its matcher cannot be reused as is.

## Decisions

| Question | Decision | Why |
|---|---|---|
| Default ranking | Exactly fzf's, quirks included | Scripts and muscle memory; it is testable against the real binary |
| Better file ranking (`app.js` finds `src/lib/app.js` first) | Opt-in scheme, later | Improves on fzf without breaking compatibility |
| Matcher | Scan 64-byte blocks of joined text; score only lines whose upper bound can reach the visible rows, best bound first | Exact counts and order, no per-line memory (`research/09`) |
| Signature columns (5 bytes per line) | Only if they pay inside the real engine | 1.9x faster on selective `linux`, but cost memory and about 100 ms of one core to build; untested with packed text |
| Lane-parallel SIMD kernel | Not now | Pruning may remove the work it would speed up |
| UI library | `pkg/terminal` | `pkg/tui` cannot take a custom tty; the spike works without it |
| Input storage | Fixed immutable chunks. Raw up to 32 MB, LZ4-packed beyond | One growing buffer caused 116-129 ms key stalls. Packing halves memory or better for about 4 ms per broad key at 2M lines |
| `--filter` memory | Stream: drop non-matching lines while reading | 8 MB against fzy's 95 |
| Invalid UTF-8 | Return the original bytes. A listed difference from fzf, which prints U+FFFD | A picker must not corrupt a filename.  |
| Command-line parser | Our own, not `std.cli` | `std.cli` adds about 400 KB |
| Typo tolerance | Opt-in, ranked below all exact matches | Changes the matched set, so it would break scripts if on by default |
| Structured input | Items keep three views (original, display, search). No parsers | Little demand; the views also give hidden-column search |

## Architecture

```
stdin/walker -> reader -> chunks (immutable, append-only)
                             |
tty keys -> UI loop --query--> worker pool --top-K + counts--> UI loop -> render -> tty
              |                                                   |
              +------------------ selection --------------------> stdout
```

Packages, each testable alone:

| Package | Owns | Must not know about |
|---|---|---|
| `bff.query` | Parsing fzf's search syntax | Items, threads |
| `bff.match` | Reference scorer and fast kernels | Threads, terminal |
| `bff.store` | Chunks, offsets, signatures, the three item views | Queries |
| `bff.engine` | Worker pool, cancellation, per-chunk cache, top-K, merge | Terminal |
| `bff.ui` | State machine, key bindings, `render(state, size) -> grid` | Threads |
| `bff.cli` | fzf 0.77 option grammar, exit codes, shell scripts | |

Rules:
1. Every result carries input, query and option revisions. A mismatched result is dropped.
2. **Enter waits for the result of the query on screen.** fzf can return a stale item here.
3. New input scans only new chunks and merges. It never restarts the search.
4. Nothing sleeps or polls. Keys redraw at once; new input redraws at most every 8 ms (skim's longest gap is 13 ms).
5. A plain reference scorer exists, and every fast path must equal it.
6. Match counts are always exact. Scoring beyond the visible top-K is deferred until scrolling or full output needs it.
7. Workers exchange numbers, not strings (Blood #2670, reported leak). Kernels use `@overflow(wrap)` and inline helpers (#11724). Ties compare the full sort key, since workers finish out of order.
8. One restore routine covers every exit. On macOS open the real `/dev/ttysNNN`, because waiting on `/dev/tty` spins a core.

## What is built

Everything above, checked against fzf 0.77: matching, options, bindings and actions, preview, reload, walker, bash and zsh scripts. Later, and opt-in: hidden-column search, typo tolerance, better file ranking.

Added in the second round:

- `engine/blocks.blood`, `match/kept.blood`: a round leaves copies of the lines it found, and a longer query scans only those.
- `match/loose.blood`: lines beyond ASCII are left out by their bytes before they are rewritten. A test covers every character.
- `filter/sieve.blood`: `--filter` groups the lines of a chunk by key and merges groups, not lines.
- `ui/grid.blood`: 16-byte cells with numbered pens. A new query is drawn first, alone, and the list follows.
- Search starts with one thread; the others start once the first chunk is full.

## Targets: the best rival on each measure

Set before the build, from rival numbers in low power mode (`research/11`). README.md has the results on mains power.

| Measure | Best rival | bff target | Outlook |
|---|---|---|---|
| Key to list while loading, p50 / p99 | peco 52 / 123 ms, unranked; fzf 155 / 214 | 10 / 50 ms, never wrong | Biggest win |
| Key to list, 2M lines, p50 / p99 | fzf 40 / 113 ms | 20 / 55 ms | Good |
| Key to list, 100k lines | fzf 4.1 ms | 4 ms | Parity |
| Fast typing, 2M lines | fzf 8.5 ms | 8 ms | Hard: needs reuse of the previous result |
| First list, 100k / 2M lines | fzy 8.9 / skim 14 ms | 8 / 12 ms | Good |
| Filter 2M, selective / broad | fzy 100 / 288 ms (`bfzf` 52 / 109) | 50 / 105 ms | Good; packed spike took 155 ms broad, so this needs work |
| Memory, filter 2M, selective | fzy 95 MB | 15 MB | Spike: 8 MB |
| Memory, interactive 2M after typing | zf 257 MB (fzf 632) | 70 MB | Spike: 41 MB without UI |
| Quit, during scan / load | fzf 9 / skim 22 ms | 8 / 20 ms | Good |
| Idle wake-ups | zf, fzy, peco: 0 | 0 | Tie |
| Hostile input, signals, resize | none passes everything | pass all of `bench/robust.py` | Good |
| Memory, 10 lines | fzy 1.7 MB | under 5 MB | **Will not lead** |
| Binary size | fzy 81 KB | under 1 MB (fzf 5.6 MB) | **Will not lead**; an empty Blood program is 85 KB |

"Best in class" means: leads or ties every row above except the last two, with the differential test passing. Among tools with fzf's features, bff should lead those two as well.

## Open risks

1. Blood is pre-alpha. Pin 0.0.26 and upgrade deliberately.
2. On Linux the tests passed in containers, on ARM and on Intel (emulated). The zsh scripts were last run there for 0.1.0, on ARM. tmux, ssh, real terminal apps and Intel Macs are untested; everything ran in an emulated terminal.
3. fzf's own Ruby tests were not run: they need tmux.
4. Memory with 2M lines rose from 70 to 95 MB when longer queries began to reuse the lines that the last one found (`engine/blocks.blood`). `MOST_KEPT` sets the balance: 1 MB gives 74 MB of memory and 10 ms for a burst, 8 MB gives 95 MB and 4 ms.
5. One very long line is still scanned and highlighted without a chance to cancel: with a 100 MB line, a key and then Esc take about a second (fzf: 1.3 s).
