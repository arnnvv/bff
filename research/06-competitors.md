# Competitors other than fzf, and the bar `bff` has to clear

Date: 2026-12-30. File references are relative to `ref`. `owner/repo#n` means `https://github.com/owner/repo/issues/n`; `HN n` means `https://news.ycombinator.com/item?id=n`.

Labels: **[P]** claim by the project itself. **[I]** independent user or third party. **[C]** read in the source. **[R]** run here (only installed fzf 0.77.0, `--filter`, inputs of 1-4 lines or one long line). **[M]** result of my Python port of a scoring formula, not of the real program.

Nothing was built or benchmarked for this report. Every speed or memory figure for a competitor is therefore someone else's, on other hardware.

## Summary

1. No competitor beats fzf overall. Each wins on one axis: skim on large-input throughput (own graphs), frizbee on matcher speed (own graphs), fff on file ranking with context, television on usable defaults, zf on filename-first ranking.
2. The clearest ranking gap: for `app.js`, fzf puts `app.json` above `src/lib/app.js` [R], also with `--scheme=path`. In my ports nucleo, television, skim, fzy and zf do the same; only fff's exact-filename bonus gets it right [M].
3. Nobody publishes key-to-paint latency. That metric is open, and it is the one users feel.
4. Reported pains repeat across projects: memory per item, races when input restarts mid-match, frecency overruling match quality, and rewrites that lose flags.
5. "Fastest matcher" and "most features" are not realistic first claims for a pre-alpha language. "Best ranking on a published test set" and "lowest measured key-to-paint" could be.

Versions read:

| Project | Commit, date | Version | Stars / open issues |
|---|---|---|---|
| skim | 903ae4b, 2026-12-29 | 5.9.0 + unreleased 6.0 | 7056 / 7 |
| television | d91ab5b, 2026-11-15 | 0.15.9 + unreleased | 6491 / 110 |
| fff | 81e971a, 2026-12-29 | 0.12.2 nightly | 11391 / 100 |
| nucleo | 8c16d47, 2026-06-23 | 0.5.0 (changelog 2024-04) | 1539 / 35 |
| frizbee | a9d87a9, 2026-11-18 | 0.13.0 | 610 / 5 |
| zf | e00f9e9, 2026-10-04 | after 0.10.2 | 619 / 11 |
| fzy | 34b8886, 2025-07-29 | 1.1 | 3327 / 58 |
| peco | 84e12d9, 2026-12-29 | 0.6.0 | 7917 / 2 |
| fzf, for reference | f344eab, 2026-12-27 | 0.77.0 | 85113 / 332 |

## 1. Serious competitors

### skim (`sk`): the closest full replacement

**Better than fzf**
- Throughput at 1M+ items [P]. v4.0.0, 10M paths, query `test`: 3.83 s / 1589 MB / 529% CPU against fzf 0.70 at 5.42 s / 2015 MB / 1301% (`skim/CHANGELOG.md:561-625`).
- Current HEAD against fzf 0.76, read by eye off log-scale graphs in `skim/bench.png` [P]: 1M about 0.065 s vs 0.12 s; 10M about 0.41 s vs 2.1 s; 100M about 4.7 s vs 53 s. Memory at 10M about 0.6 GB vs 2.3 GB. Startup about 7-20 ms vs 23-35 ms. The bench README says it is "by no means a precise" benchmark.
- Features fzf lacks or refuses: typo tolerance (`--typos`, off by default since 4.0, `CHANGELOG.md:574`), `--hide-nth`, regex mode, `--split-match`, a Rust library API.

**Worse**
- Memory at small sizes: about 9 MB vs 7 MB at one item, and fzf stays slightly lower below about 100k items [P, by eye]. In September 2026 the maintainer wrote that skim is "faster but more resource-intensive than fzf" (skim-rs/skim#1173). HEAD is newer, so the two statements may both be true.
- Default ranking has no length tiebreak: score, begin, end (`skim/src/options.rs:1268`) [C].
- Lines that are not valid UTF-8 are silently dropped (`skim/src/helper/item_reader.rs:462`) [C].
- The rewrite left flags accepted but ignored until 6.0 (`skim/MIGRATING.md`). Replacing fzf by symlink breaks joshuto and zoxide (skim-rs/skim#628).

**Why people switch:** speed, Rust, result order ("I like the result ordering better than fzf", HN 20364173; "basically faster (anecdotally)", HN 27507994) [I].
**Why they return:** "it wasn't quite there yet. fzf is incredible" (HN 40598783, 2024); "fzf Just Works" (HN 26032861) [I]. fzf-lua kept a tracker of sk-only bugs (ibhagwan/fzf-lua#2527) [I].

### television (`tv`): better out of the box

**Better:** channels defined in TOML, previews without configuration, shell autocompletion that picks a channel from the command being typed, frecency. A July 2026 review after two months of use calls it snappier in feel, with no measurements (https://jpk.io/dev-tools/television-fuzzy-finder-review/, affiliate disclosure) [I]. Another user switched for the UI and cross-shell integration (https://efterklang-github-io.pages.dev/television) [I].

**Worse**
- No per-channel UI height (alexpasmantier/television#641), no floating popup (#979), no Vim mode (#804), no image preview (#133, its most-voted request), no regex (#760).
- Memory: about 11 GB with ANSI and 5 GB without for `tv text` over 35M lines (#1015) [I].
- History ranking: a user reports none of the four frecency/no-sort combinations sorts as well as `fzf --scheme=history` (#996) [I]. Unreleased code now limits frecency promotion to exact substring matches (`television/CHANGELOG.md:20`).
- Wrong highlights from the new frizbee matcher (#1149, open). Non-UTF-8 lines dropped (`television/television/channels/channel.rs:477`) [C].

**Why people return or stay:** the same reviewer keeps fzf for shared scripts and CI, and calls tv "younger and less battle-tested". "I still prefer fzf" (HN 47468743, March 2026) [I].

### fff: best file ranking, different product

A resident index with git status, frecency, typo tolerance and content grep; used from Neovim, as a library and over MCP. It does not read a list from stdin.
- **Better:** ranks with context (section 3). Finds typos by default.
- **Worse:** no official CLI, the most-wanted request (dmtrKovalenko/fff#290). Reliability: about 30 GiB across sessions and a kernel watchdog reset on v0.5.2 (#883; the maintainer says since mitigated), SIGBUS when a memory-mapped file is truncated (#926), LMDB crash (#664).
- **Relevance:** it is the ranking bar for files, not a replacement for a pipe-friendly picker.

### nucleo (Helix's picker) and frizbee (blink.cmp, tv unreleased, fff fork, atuin)

Both are libraries. They matter as engines that others embed.
- nucleo [P]: 2.1-9.5 ms vs skim 16.9-35 ms on Linux file lists (`nucleo/README.md`, 2023, 5950X, self-described as unscientific). It predates fzf's 0.70-0.74 speedups. Maintenance is slow: no crates.io release (helix-editor/nucleo#86), an open race that can read uninitialised items (#109), undefined behaviour found by Miri (#107).
- frizbee [P]: ordered matching of `linux`, 8 threads: 3.48 ms vs fzf 16.4 and nucleo 36.8. Unicode: 0.48 ms vs 22.15 and 9.49 (`frizbee/BENCHMARKS.md`, Ryzen 9950X3D with AVX-512). No arm64 numbers. Unicode matching is by code point with no accent folding.
- **Correction to a nucleo claim:** its README says fzf misses the best alignment of `foo` in `xf foo`. With fzf 0.77.0, `xf foo` and `xg foo` tie in both input orders [R], so the score is the optimal one. I did not check the highlighted positions.

### Smaller tools

| Tool | Better than fzf | Worse | Evidence |
|---|---|---|---|
| fzy | Ranking many users liked; it led to fzf's v2 algorithm | No multi-select, preview or multi-term (jhawthorn/fzy#93, #67); space is literal; no score above 1024 characters | junegunn/fzf#638; HN 26034326 [I]; `fzy/src/match.h:14` |
| zf | Filename before path; strict path segments when the query has `/` | Reads all of stdin first (natecraddock/zf#38); 300k files 2.29 s vs fzf 0.17 s (#46) [I]; exact name can lose (#41) | `zf/src/zf/filter.zig:142-215` |
| peco | Freeze results, zoom to surrounding lines, regex filters | Not fuzzy-ranked by default; sort was wrong over 1000 lines until fixed (peco/peco#557); lost mouse support in the 0.6 rewrite (#735) | `peco/Changes` |
| command-t, telescope-fzf-native | Editor integration; command-t has a bounded exact scorer | Not standalone | `command-t/.../lib/score.c` |
| snacks.nvim | Rechecks old top results first; field search | Lost case before scoring (folke/snacks.nvim#1599) | `lua/snacks/picker/core/matcher.lua` |
| gum filter | Trivial to script | Matches synchronously in the UI update; "Too slow on big files" (charmbracelet/gum#346, maintainer could not reproduce) | `filter/filter.go` |
| atuin | History with context and sync | Ranking regressions: `cargo run` gave `cargo uninstall` (atuinsh/atuin#5018, closed Dec 2026). Users going back to fzf: HN 47466402, 39077418, 50469813 [I] | |
| fzf-lua | Wraps fzf or sk | Inherits both | |

## 2. Architecture

| | skim | television (unreleased) | nucleo | fff | fzf |
|---|---|---|---|---|---|
| Ingestion | 256 KB reads, parsed by workers | 64 KB reads, flush at 4 MB or 200 ms | caller pushes to lock-free vector | walks and watches the tree | reader into 1024-item chunks |
| Item memory | text pages + one end offset per line, 4096-item pages | `Box<str>` per line | `Utf32String`, 1 byte/char when ASCII | 8-byte string handle into shared chunk arena | chunked items over byte slices |
| Matching | own typo-aware DP | frizbee SIMD | two-matrix optimal DP | frizbee fork, SIMD | v2 DP with prefilter |
| Threads | 1/3 reader, 2/3 matcher; one page per job | one worker drives frizbee's threads | rayon | rayon, small claimed ranges | workers over chunks |
| Cancellation | flag every 64 items | between chunks of 512K-8M items | flag per item, cancellable sort | per call | between chunks |
| Longer query | full rematch | full rematch | rescans survivors only | full rematch | per-chunk bitmap cache |
| Partial results | only when a pass ends | after each chunk | on a 10 ms tick | paged top-k | progress shown, list at end of pass |
| Rendering | ratatui, 10 ms debounce | ratatui, synchronized update | host editor | host editor | own renderer, synchronized since 0.74.1 |

Sources: `skim/src/{item.rs:349,matcher.rs:426-430,thread_pool.rs:23}`, `skim/src/tui/app.rs:1611-1690,1906`, `skim/src/helper/item.rs:56`; `television/television/matcher/worker.rs:10-14,293-301,367-392`, `channels/channel.rs:295-301`; `nucleo/src/worker.rs:175-270`; `fff.nvim/crates/fff-core/src/{simd_path.rs:78,score.rs}`; `fzf/src/cache.go`. The fzf column is from a light read; another report owns that.

### Take
1. **Rank first, compute highlights only for visible rows** (skim `matcher.rs:430`).
2. **Append-only text pages plus offsets**, no per-line allocation (skim). A match record of index + score is 8 bytes.
3. **Rescan only survivors when a query is extended** (nucleo, snacks; fzf caches bitmaps). Exclude negation, OR and typo mode, where a longer query can match more. frizbee's author found it helps only when few items survive, under about 20% (saghen/frizbee#5).
4. **Check the previous top results first** so a good list can appear before the pass ends (snacks).
5. **Merge queued keystrokes before starting a pass, publish partial results** (tv), but cancel every 64 items as skim does, not every 512K.
6. **A generation number guards publication**, so a stale pass can never overwrite a newer one (skim `matcher.rs:41,77`).
7. **Score depends only on matched positions**, with a constant consecutive bonus, and a **work cap whose fallback can only under-rank** (command-t `score.c`).
8. **SIMD prefilter**, only if Blood can express it. Copy the idea, not the unsafe code.
9. **Context bonuses that are small and bounded**, and a "chosen before for this query" bonus (fff).

### Avoid: tried and dropped, or repeatedly fixed
| Idea | What happened |
|---|---|
| Grouping lines by length for cross-line SIMD | Dropped by frizbee (README) |
| Keeping score matrices between keystrokes | Larger match records cost more than was saved (saghen/frizbee#5) |
| Typo budget that steps with query length | Results jumped as the user typed; skim now penalises typos in the score (`skim/CHANGELOG.md:706-710`). tv (1 per 4 characters, max 2) and fff (length/4, clamped 2-6) still step |
| Frecency placed above match quality | tv narrowed it after #996; reworked several times for speed |
| Redrawing for every progress event | tv 0.11.6 felt slower (#459), fixed by drawing fewer frames |
| Memory-mapping files that can change | fff SIGBUS (#926) |
| Persistent store that can fill up | fff's frecency stops permanently when LMDB is full (reported under #883) |
| Lock-free growable vector in unsafe code | nucleo #107, #109 |
| Mixing byte and character positions | skim #1160, tv #1149 |
| Restarting input during a match | skim 3.0.1, #947; nucleo 0.4.1, #109 |
| `--tac` as an afterthought | skim 4.x took 8-9 s on 150k history lines (#1087, fixed in 4.8.0) |
| Swapping the UI framework in one step | skim and peco both lost features |
| Waiting for the end of stdin | zf #38, and fzy by design |

## 3. Ranking

| Tool | Paths and filenames | Tie order | Frecency | Typos |
|---|---|---|---|---|
| fzf | `--scheme=path` favours filename; default does not | length, then input order | none; `--scheme=history` keeps order | none, by design (junegunn/fzf#3648) |
| skim | `--scheme=path` | begin, end, input | history file only | optional, scored |
| tv | delimiter bonus only | input order | Mozilla-style buckets by exact entry | optional, unreleased |
| nucleo | `match_paths` in Helix | length, input | none | none |
| fff | exact filename +40%, other filename match up to 30 points | modified time | decayed sum, 10-day half-life | on by default |
| zf | filename first, coverage | length, then alphabetical | none | none |
| fzy | slash bonus 0.9 | input | none | none |

fff also adds: up to 15% for files with git changes, a distance penalty from the current file, a penalty for the current file, and a bonus for a file picked earlier with the same query (`fff.nvim/crates/fff-core/src/score.rs:555-720`).

### Test set
44 scored cases and 7 Unicode cases. **O** = objective: exact name, whole word, contiguity or case clearly decides. **T** = taste: a reasonable person could want the other order, so do not gate a release on it.

**How it was run.** fzf and fzf path columns are the real fzf 0.77.0 [R], in both input orders. The other columns are my ports of the scoring code [M], default settings without typo mode. `tie` means the ranking does not separate the lines, so input order decides (file modification time in fff); `miss` means the expected line does not match. I checked the ports against a few published results (fff#722, zf#41) and no further. **Run the real programs before quoting any competitor column in public.** fff is modelled without git, frecency or typos.

| # | Kind | Query | Expected first | Must rank below | fzf | fzf path | nucleo | tv | fff | skim | fzy | zf | Why |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | O | `lsp` | `lsp.lua` | `lsp/typos_lsp.lua` | ok | ok | ok | tie | ok | tie | ok | ok | Query is the exact file stem; fff#722 shows the near miss |
| 2 | O | `.vimrc` | `.vimrc` | `vimrc.d/vimrcs/a`<br>`vimrc.d/vimrcs/b` | ok | ok | fail | ok | ok | ok | ok | ok | Exact entry; fzf#4795, fixed in 0.73 |
| 3 | O | `zf` | `complete/zf` | `complete/_zf` | ok | ok | ok | tie | ok | ok | ok | fail | Exact filename; zf#41 |
| 4 | O | `dragon` | `dragon` | `fire-dragon` | ok | ok | ok | ok | ok | ok | ok | fail | Exact entry; fzf#2285 |
| 5 | O | `workspace` | `workspace` | `workspace/project` | ok | ok | ok | ok | ok | tie | ok | ok | Exact entry; fzf#926 |
| 6 | O | `cargo run` | `cargo run --release` | `cargo uninstall ripgrep` | ok | ok | ok | ok | ok | ok | ok | ok | Second term is a word, not scattered letters; atuin#5018 |
| 7 | T | `make` | `GNUmakefile` | `source/blender/makesdna/DNA_genfile.h` | fail | fail | fail | fail | ok | fail | fail | ok | Filename over directory (zf README); fzf's word-start bonus is a defensible opposite |
| 8 | O | `hello` | `hello` | `Hello`<br>`hEllo` | tie | tie | tie | ok | ok | fail | tie | fail | Case-exact should break a tie; fzf#1755 |
| 9 | T | `lsp` | `AstroLSP.lua` | `luasnip.lua`<br>`telescope.lua` | ok | ok | ok | ok | tie | ok | ok | ok | Contiguous acronym at camel boundary; snacks#1599 |
| 10 | T | `docelm` | `Documents/elm` | `Documents/old/projects/exports/legacy/modules` | ok | ok | ok | ok | ok | ok | ok | ok | Contiguous tail at a segment start; fzf#638 |
| 11 | O | `item.rs` | `src/models/item.rs` | `src/item_sync/file.rs` | ok | ok | ok | ok | ok | ok | ok | ok | Exact filename |
| 12 | O | `username.rs` | `src/username.rs` | `src/user_name_handler.rs` | ok | ok | ok | ok | ok | ok | ok | ok | Exact filename |
| 13 | T | `a/m/f/b/baz` | `app/models/foo/bar/baz.rb` | `app/monsters/dungeon/foo/bar/baz.rb` | ok | ok | ok | ok | ok | ok | ok | ok | Segment initials, shorter gaps |
| 14 | O | `main.go` | `cmd/main.go` | `cmd/domain.go`<br>`cmd/main_test.go` | ok | ok | ok | ok | ok | ok | ok | fail | Exact filename |
| 15 | O | `test` | `src/test.rs` | `src/latest.rs`<br>`src/t_e_s_t.rs` | ok | ok | ok | ok | ok | ok | ok | ok | Whole word over mid-word and scattered |
| 16 | O | `config` | `config` | `src/reconfigure.c`<br>`docs/config/intro.md` | ok | ok | ok | ok | ok | ok | ok | ok | Exact entry |
| 17 | T | `user` | `app/models/user.rb` | `app/user/views/index.html` | ok | ok | ok | tie | ok | fail | ok | ok | Filename over directory |
| 18 | O | `fb` | `foo_bar.c` | `foobar.c` | ok | ok | ok | ok | ok | ok | ok | ok | Boundary initial over mid-word |
| 19 | T | `fbz` | `FooBarBaz.txt` | `fabulozity.txt` | ok | ok | ok | ok | fail | fail | ok | fail | Camel initials |
| 20 | O | `readme` | `README.md` | `packages/a/docs/readme/index.md` | ok | ok | ok | ok | ok | ok | ok | ok | Filename stem, short entry |
| 21 | O | `abc` | `a_____b__c__abc` | `a_____b__c__xbc` | ok | ok | ok | tie | tie | ok | ok | ok | Best alignment must be found, not the first |
| 22 | O | `util` | `src/util/build.rs` | `src/utility/build.rs` | ok | ok | ok | tie | tie | tie | ok | ok | Whole segment over a prefix of a longer one |
| 23 | O | `attr panic` | `compiler/attr/panic.rs` | `compiler/attr/p_a_n_i_c.rs` | ok | ok | ok | ok | ok | ok | miss | ok | Second term must be scored for contiguity; skim#526 |
| 24 | O | `git push` | `git push origin main` | `git pull --rebase upstream shared` | ok | ok | ok | ok | ok | ok | ok | ok | Whole words |
| 25 | T | `index` | `src/index.ts` | `src/components/index.ts` | ok | ok | ok | tie | tie | ok | ok | ok | Shallower path on equal match |
| 26 | O | `code_lens` | `code_lens` | `lsp_code_lens` | ok | ok | ok | ok | ok | ok | ok | fail | Exact entry; nucleo#92 |
| 27 | O | `init.py` | `pkg/__init__.py` | `pkg/__init__.pyc` | ok | ok | ok | tie | tie | tie | ok | ok | Match reaches the end of the name |
| 29 | T | `webview` | `src/gui/util/webview.py` | `packaging/app/PrinterTray.app/Contents/MacOS/gui/util/webview.py` | ok | ok | ok | tie | tie | ok | ok | ok | Shorter path on equal match; fzf#926 |
| 30 | O | `Makefile` | `Makefile` | `src/makefile.old/Makefile.am` | ok | ok | ok | ok | ok | ok | ok | fail | Exact entry |
| 31 | T | `controller` | `app/api/controller.rb` | `app/controllers/api/v1/base.rb` | ok | ok | ok | tie | ok | fail | ok | ok | Filename over directory |
| 32 | O | `ls` | `ls` | `lsblk`<br>`false` | ok | ok | ok | ok | ok | tie | ok | ok | Exact entry |
| 33 | O | `src/user` | `src/user.rs` | `resources/used/render.js` | ok | ok | ok | ok | ok | ok | ok | ok | Contiguous including the separator |
| 34 | T | `amor` | `app/models/order.rb` | `app/models/zamorano.rb` | ok | ok | ok | ok | fail | ok | ok | fail | Segment initials; arguable |
| 35 | T | `user` | `app/models/user.rb` | `user/seed.sql` | fail | ok | fail | fail | tie | fail | fail | ok | Filename over directory, although the directory is at the start |
| 36 | T | `index` | `src/pages/index.ts` | `src/index/a.ts` | fail | ok | fail | tie | ok | fail | fail | ok | As 35 |
| 37 | T | `pytrains` | `python/trains/models.py` | `python/examples/rails/nested.py` | fail | ok | ok | ok | ok | ok | ok | ok | Segment starts over scattered letters; fzf#638 |
| 38 | O | `serach` | `search_icon.svg` | (must match at all) | miss | miss | miss | miss | miss | miss | miss | miss | One transposition should still find it; fzf#3648 (fzf: by design) |
| 46 | T | `model user` | `model/user.rb` | `user/model.rb` | ok | tie | ok | tie | fail | ok | miss | fail | Term order follows the path |
| 47 | O | `foo bar` | `foo/bar.c` | `foobaz/bar_old.c` | ok | ok | ok | tie | tie | tie | miss | ok | Both terms whole words |
| 50 | T | `gst` | `git status` | `logs/rust.txt` | ok | ok | ok | ok | ok | ok | ok | ok | Word initials |
| 51 | O | `app.js` | `lib/app.js` | `src/app.json` | ok | ok | ok | tie | ok | tie | ok | fail | Exact filename |
| 52 | O | `app.js` | `src/lib/app.js` | `app.json` | fail | fail | fail | fail | ok | fail | fail | fail | Exact filename; longer path must not beat it |
| 53 | O | `foo.c` | `src/deep/dir/foo.c` | `foo.cpp` | fail | fail | fail | fail | ok | fail | fail | fail | As 52 |
| 54 | T | `readme` | `docs/README.md` | `readme/a.md` | fail | ok | fail | fail | ok | fail | fail | ok | Filename over directory |

Unicode, fzf only [R]:

| # | Kind | Query | Candidates | Expected | fzf 0.77.0 |
|---|---|---|---|---|---|
| U1 | O | `über` | `uber.txt`, `über.txt` composed, `über.txt` decomposed | both `über` match and tie | match; decomposed always first, in either input order |
| U2 | O | `uber` | `u_b_e_r.txt`, `über.txt` composed | `über.txt` | ok |
| U3 | O | `uber` | `u_b_e_r.txt`, `über.txt` decomposed | `über.txt` | ok |
| U4 | O | `한글` composed | `한글.txt` decomposed | matches | ok |
| U5 | O | `e` | `é` decomposed, `e` | `e` | ok |
| U6 | T | `ｆｏｏ` full width | `foo.txt` | matches | miss |
| U7 | T | `strasse` | `straße.txt` | matches | miss |

Also worth a test: query `abc` on a long line that ends in ` abc` after 35,000 characters of `a_x_b_x_c_`. fzf finds the good alignment up to about 34,000 characters and falls back to the greedy one by 35,000 [R]. By their source, fzy and frizbee give up at 1024 and nucleo at 2048.

Objective cases (28) by result:

| | ok | tie | fail | miss |
|---|---|---|---|---|
| fzf (default and path) | 24 | 1 | 2 | 1 |
| fff [M] | 23 | 4 | 0 | 1 |
| nucleo [M] | 23 | 1 | 3 | 1 |
| fzy [M] | 22 | 1 | 2 | 3 |
| tv [M] | 18 | 7 | 2 | 1 |
| skim [M] | 17 | 7 | 3 | 1 |
| zf [M] | 18 | 0 | 9 | 1 |

Do not read this as a league table. I chose the cases, many from bug reports, so tools with public complaints are over-represented. The one miss shared by all is the typo case (38), where typo mode was off.

### What it says about scoring
- **Reward a match that is the whole filename or ends at a word end** (51-53, 27, 22). It is cheap and objective; of the tools compared, only fff got 52 and 53 right.
- **Break ties by length, then exact case** (8, 25, 27, 29). The missing length tiebreak causes most tv and skim ties. fzf has an open request for case (junegunn/fzf#1755).
- **Detect paths.** `--scheme=path` takes fzf from 11 to 14 of 16 taste cases, and piped input does not get it by default.
- **Charge typos in the score**, never let a typo match beat a clean one of similar shape.

## 4. The bar per metric

| Metric | Holder | Number | Confidence |
|---|---|---|---|
| Throughput, whole tool | skim HEAD at 1M+ | about 0.065 s at 1M, 0.41 s at 10M | Low: own graph, read by eye |
| Throughput, matcher only | frizbee | 3.48 ms ordered list, 8 threads | Medium: own benchmark, fzf side corrected by fzf's author; x86 only |
| Keystroke to paint | nobody publishes it | none | Unknown |
| Memory | skim at 1M+, fzf below about 100k | 0.6 GB at 10M; 7 MB at start | Low |
| Startup | skim among those plotted | about 7-20 ms | Low; fzy is probably lower, unmeasured |
| Ranking, general lists | fzf | 24 of 28 objective cases | Medium: real run, my cases |
| Ranking, files | fff | 23 of 28, none wrong | Low: my port |
| Ranking, history | fzf `--scheme=history` | user reports only | Low |
| Unicode correctness | fzf 0.76+ | U1-U5 match | Medium; nucleo is better on graphemes per its README |
| Unicode speed | frizbee | 0.48 ms vs 22 ms | Medium, own benchmark |
| Features | fzf; tv for defaults | | High |
| Reliability | fzf | used in scripts and CI | Medium: reputation and issue history, not a measurement |

The project's own `research/00-baseline.md` is the only same-machine data: fzf at 150 ms and 220 MB for a selective query on 2M paths. Use that, not the figures above, as the local target.

## 5. Where there is room, and where there is not

**Open**
1. A published ranking test set that any tool can run. No one has one.
2. Filename-aware ranking for piped input, with path detection and no daemon. fff needs an index; zf has the idea but weak scoring and speed.
3. Measured key-to-paint latency with percentiles, during input as well as after.
4. Structured rows: search some columns, show others, return the full record. fzf's request is open (junegunn/fzf#4257). skim's `--hide-nth` covers part of it.
5. Typo tolerance that does not make results jump.
6. Kitty keyboard shortcuts (junegunn/fzf#3208, 28 votes).
7. Keeping lines that are not valid UTF-8. skim and tv drop them.

**Unrealistic for now**
1. Beating frizbee's kernel without equal SIMD access. Being faster than fzf on selective queries is already shown by the baseline; being fastest of all is a different claim.
2. Matching fzf's flags, shell bindings, plugins and Windows support. Support the common subset and say which.
3. fzf's reputation for reliability. That takes years; fuzzing and a race-free design only start it.
4. Rivalling fff's resident index and grep, or atuin's synced history.
5. "Best in class" without an independent benchmark. skim's own claims show how little weight self-run graphs get.

## 6. Not verified
- No tool but fzf was run. Competitor rankings come from ports.
- All competitor speed, memory and startup figures are project claims, none on Apple silicon.
- skim's HEAD figures are read off a graph.
- tv's frizbee switch, typo mode and removed frame cap are unreleased.
- Few people say they went back to fzf from skim or tv. The evidence is short HN comments, not a trend.
- helix, snacks, gum, atuin and fzf-lua were read in part, on the web.
- Memory reports for fff and tv come from single users.
