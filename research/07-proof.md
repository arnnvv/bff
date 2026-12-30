# 07. How we prove bff

Measured on 30 Dec 2026: MacBook Air (Mac14,2; 4 performance and 4 efficiency cores; 8 GB), macOS 27.3, fzf 0.77.0 from Homebrew. fzf sources: `ref/fzf` at f344eab.

**Read this first: the Mac was on battery in low power mode (`pmset -g` shows `lowpowermode 1`) with other jobs running (load average 3 to 5).** The same fzf command had a median keystroke-to-paint of 2.2 ms in one session and 11.3 ms a few minutes later. Absolute times taken that night, by any script here, can't be compared across sessions. Only alternating runs of both tools can.

## 1. What has broken in fzf

### How this was counted

- **Changelog (main count).** A script pulled every bullet in `CHANGELOG.md` that mentions fix, crash, race, leak, regression, panic or hang, plus every sub-bullet of a "Bug fixes" or "Security fixes" heading: 353 bullets. I read each (cut at 170 characters) and gave it one class. 77 were not bugs (features, credits, continuation lines). That leaves 276, of which 75 concern shell scripts, the Vim plugin, Windows or the installer. **201 concern the finder.**
- **Commit subjects (cross-check).** Subjects of all 3,874 commits, filtered to fixes in the core and sorted by ordered regular expressions: 375, of which 59 matched no rule and were not read one by one. This one is automatic, so less reliable.
- Assigning a single class is a judgement. Treat counts as good to roughly ±20%. Old releases often say only "Bug fixes", so early bugs are under-counted.

| Class | Changelog | Commits | Typical bug |
|---|---:|---:|---|
| Rendering and layout | 38 | 74 | Old text left when a line gets shorter (#4953); one-line picker overwrites the line above (#4958) |
| Preview and child processes | 26 | 58 | Preview not killed on exit (#4667); `follow` misses the end when output is slow |
| Stale state, event order, races | 23 | 39 | Stale list after `reload` (#4070); fast keys drop a `reload`; data races in preview and result cache (#4947) |
| Unicode width, ANSI, tabs | 18 | 36 | Zero-width characters shift colours (#4620); cluster cut in half (#4920) |
| Terminal input | 17 | 30 | Escape sequence split across reads leaks into the query (#4899); key lost next to a sequence |
| Quoting, environment, security | 17 | 4 | Item over 64 KB or with NUL breaks child commands (#4806); C1 control characters reach the terminal |
| Matching, ranking, fields | 16 | 35 | Highlight positions varied from run to run; ranking wrong with `--nth` |
| Crashes, bounds, overflow | 14 | 29 | Pattern past column 32,768; 32-bit overflow in the matcher; very small terminal |
| Options and actions | 11 | in unclassified | `change-nth` output run as a command |
| Signals, exit, restoring the terminal | 8 | 9 | SIGHUP not handled (#4668); paste mode left on |
| Speed | 7 | 2 | Quadratic parsing lets one 1 MB request block for about 30 s |
| Reader and file walker | 6 | in unclassified | Long line ends reading early (#248); symlink to an ancestor |
| **Total** | **201** | **375, incl. 59 unclassified** | |

Three points for the design:

1. Rendering, previews and stale state are 87 of 201 (43%). Matching is 8%. A bff that only proves its matcher has proved the easy part.
2. Memory safety removes few of these. In Blood a bad index or an overflow is still a trap, so a crash is still a crash; it just can't corrupt memory.
3. Old classes keep coming back: 0.77.0 alone lists more than ten fixes for stale or dropped updates.

### Rule and test for each class

| Class | Design rule for bff | Test that enforces it |
|---|---|---|
| Rendering | `render(state, size) -> grid` is a pure function. One differ turns old grid and new grid into bytes. Nothing else writes to the terminal. | Property test: random states and sizes; incremental output replayed through an emulator equals a full repaint. Include sizes 1x1, 1xN and Nx1. |
| Preview, children | One owner per child, each in its own process group. Output carries a generation number; old generations are dropped. | Scripted children that are slow, endless, ignore SIGTERM, fork, or print nothing. After exit, no process from the group is left. |
| Stale state | One loop owns all state. Every request and result carries `(input revision, query revision, options revision)`; a result that doesn't match is dropped. Never store "latest" flags in two places. | `pkg/verify` model of keys, reads, reloads and results in any order. Invariant: when quiet, the list equals a fresh `--filter` of the current input and query. |
| Unicode, ANSI | One function turns bytes into cells, used by list, prompt, preview and header. Strip or show C0, C1 and unknown escapes. Width is never computed elsewhere. | Unicode's grapheme break test file; fuzz with random ANSI: cells per row never exceed the width and no cluster is cut. |
| Terminal input | Byte-at-a-time state machine that keeps its state between reads. Unknown sequences are swallowed whole. | For every known sequence, cut at every position and joined to a following key: same events as when sent at once. Fuzz: no byte of a sequence reaches the query. |
| Quoting, security | Placeholders are quoted in one place, by shell. Large or NUL items go through files, never the environment. Network listener off by default. | Hostile items (quotes, `$()`, newline, leading `-`, NUL, 1 MB) reach a child that prints its arguments; compare bytes. |
| Matching | One reference scorer, slow and plain. Every fast path must equal it. Ties end on the input index, so output never depends on threads. | Section 2. |
| Crashes | Clamp sizes once, when read. Bounded queues and query length. | Fuzz every parser. Run the pty tests at tiny sizes. |
| Options, actions | Parse to a typed value first; output of a command is data, never re-parsed as a command unless the action says so. | Port `options_test.go`; round-trip property. |
| Signals, exit | One restore routine for every exit, trap included. A signal only writes to a pipe that the loop reads. | Kill with INT, TERM, HUP during load, search, preview and suspend; check modes and tty settings (the harness already does this for normal exit). |
| Speed | No work proportional to the input on the input thread. | Double the input, time must at most double, for each parser and for paste, long lines and long queries. |
| Reader | Line length and chunk size are independent. | Lines of 0, 1, 64K-1, 64K, 64K+1 and 10 MB bytes; input in 1-byte writes; no last newline; read errors. |

## 2. Conformance

### What to port

| fzf tests | Size | Use in bff |
|---|---|---|
| `src/algo/algo_test.go` | 57 literal rows, most run for two algorithms and both directions | Port as a table. Rows use constants (`scoreMatch` and so on), so keep those names. Ranking parity depends on these. |
| `src/algo/fastpath_equiv_test.go` | every string up to 6 characters over `a B / 1 _ space`, all 1- and 2-character patterns | Port the method: exhaustive check of each bff fast path against the reference scorer. Best value of all. |
| `src/algo/runeprefilter_test.go`, `indexbyte2_test.go` | 23 functions | Port the idea for SIMD scanning: every length and alignment, match at each lane edge. |
| `src/pattern_test.go`, `result_test.go`, `merger_test.go`, `tokenizer_test.go` | 29 functions | Port parsing, sort-key and field tables. Skip tests of Go internals. |
| `src/ansi_test.go`, `util/chars_test.go`, `tui/light_csi_test.go`, `light_escape_test.go`, `light_query_test.go` | 55 functions | Port inputs and expected events. |
| `src/matcher_test.go` | 2 functions | Port both: progress must not block, the latest request wins. |
| `test/test_filter.rb` | 28 tests | Run as is. They only need `FZF` to point at bff. |
| `test/test_core.rb`, `test_layout.rb`, `test_exec.rb`, `test_preview.rb`, `test_raw.rb` | 633 tests, 625 of which use tmux | Run with bff in place of `bin/fzf`, with a list of expected failures that may only shrink. |
| `test_server.rb`, `test_tmux.rb`, `test_shell_integration.rb` | 62 tests | Later, if those features are in scope. |

To run the Ruby tests, copy the tree and change the `FZF` constant in `test/lib/common.rb`; tmux, Ruby and the gems are needed (tmux isn't installed here, so I did not run them). The layout tests expect fzf's exact borders. Fail those on purpose where bff looks different, one written reason each. The helper retries for up to 10 s, so these tests prove function, not speed, and can hide a brief wrong frame. The pty property tests cover that gap.

### Differential testing against real fzf

Follow `bconform`: same corpus, same arguments, both tools; compare exit status, standard output and errors; every accepted difference needs an id and a one-line reason; a missing tool is SKIP, never PASS. What it lacks and bff needs: random cases, and a pseudo-terminal (its README says tty cases are skipped).

- **Compare** `--filter` output byte for byte, order included, plus exit status (0 match, 1 none, 2 error).
- **Pin** the fzf version and record it. Clear every `FZF_*` variable. Set the scheme and tiebreak explicitly in half the cases.
- **Generate** from a seed. Lines: 0, 1, 5, 20 or 60 characters from one of five alphabets (ASCII with separators; case pairs with `ß İ ı ſ K σ ς`; accents both composed and decomposed; Hangul, CJK, full-width, Cyrillic; unusual spaces), plus real paths. Queries: mostly subsequences of a real line so that they match, with `' ^ $ !`, `|` and escaped spaces, 1 to 3 terms. Options: `-e +x -i +i --literal --no-sort --tac --tail --nth --with-nth --delimiter --tiebreak --scheme --read0`.
- **Report** the class of a difference: exit, set of lines, or order only. Then shrink: drop lines, then query characters.
- **Avoid empty passes.** Fail the run unless each alphabet, operator and option was seen with both a match and a miss.
- **Repeat** the bff side with 1, 3 and 8 threads and with a random chunk size: output must be identical. fzf passes this check: six repeats and 1, 3 and 8 threads gave one checksum on 100,000 lines.
- **Budget**: 500 fixed seeds per commit, one hour of new seeds nightly. Each failure becomes a permanent case.

I tried this generator on `bench/bin/bfzf-head` versus fzf, 600 cases, about 120 per alphabet. **264 differed**: 222 in order only, 33 in the set of lines, 9 in exit status. So today's `bfzf` is not a drop-in for fzf's ranking or its Unicode matching. Examples to start from:

| Query | Difference |
|---|---|
| `^σσb` | fzf finds nothing, bfzf matches a line starting `ςς` |
| `!a` | the lines returned differ on the Hangul, CJK and full-width alphabet |
| `eö` | the lines returned differ on mixed composed and decomposed accents |
| `a` (50 short lines) | same lines, different order |

### Differences to allow

| Allow | Condition |
|---|---|
| Wording of errors and `--help` | Exit status still equal |
| Unicode matching where bff is deliberately better, such as mixed composed and decomposed text | Off in a `--compat` run, which must still match exactly |
| Typo-tolerant results | Only with typos on. Off, results must equal fzf's. On, results without typos keep their relative order and come first |
| Different order from an "optimal alignment" scorer | Only as an opt-in scheme. By default it isn't allowed: a silent ranking change is what users notice first |
| fzf bugs | Link to an issue; recheck when the pinned version changes |

Not allowed: tie order, blank lines, CRLF, NUL or invalid UTF-8 handling. fzf passes these bytes through unchanged (checked: `a\xffb`, `ab\r`, `a\0b`, and a missing final newline is added).

**Interactive differential.** Drive both tools through the pty harness with the same keys. When settled, compare the query, the counter, the selected line and the visible items with each other and with `--filter`. This ties the interactive engine to the checked filter.

## 3. Benchmark specification

### Corpora

Generate each with a fixed seed, then **pin the SHA-256** in the repository. Python doesn't promise the same random sequence across versions; the checksum catches it.

| Name | Lines | Bytes per line | Source |
|---|---|---|---|
| `paths-100k`, `paths-2m` | 100,000; 2,000,000 | about 37 | `bench/gen.py`, seed 42 (exists) |
| `linux` | about 90,000 | real | `git ls-files` at a pinned commit |
| `chromium` | 1.4 million | median 67 | frizbee's list, pinned |
| `log-1m` | 1,000,000 | 80 to 400, a few of 10,000 | time, level, module, message and JSON tail |
| `unicode-500k` | 500,000 | 20 to 120 | 40% Latin with accents, 25% CJK, 20% Hangul, 10% Cyrillic, 5% emoji; half of the accents decomposed |
| `ansi-200k` | 200,000 | 60 to 200 | coloured output, for `--ansi` |
| `long` | 1,000 | 100 KB | minified files |

The generated paths use about 60 words, so `s` matches 89% of lines. Real lists behave differently. **Any claim must hold on `linux` or `chromium` as well as on generated data.** On 8 GB, 2 million lines is the largest interactive size to use for comparisons.

### Queries

For each corpus: no match (`zzzqqq`), rare (under 0.1%), selective (about 2%, `srvauth`), broad (over 50%, `s`), several terms with a negation, one non-ASCII, and one with 40 characters. Typed scripts: a word one key at a time; the word and then backspaces; a burst at 30 ms per key; and a mistake, two backspaces and a correction. Store the match count of each; a tool that reports another count is disqualified for that row, not timed.

### Metrics

| Metric | Definition | How |
|---|---|---|
| First paint | start of the process to the first screen with a prompt; and with at least one item | `prompt_ms`, `first_list_ms` |
| Load complete | start to the screen showing all lines counted | `load_ms` |
| Echo | key sent to the prompt showing it | `key_echo_ms` |
| Keystroke to paint | key sent to the final screen for that query, p50 and p99 | `key_paint_ms` |
| Cancel latency | burst typed at 30 ms per key: last key to final screen, minus the settled time for that same key | `--interval 30`, compared with a normal run |
| Filter time | `--filter` wall time, user and system CPU | child's resource usage, as in `bench/filter.py` |
| Match only | scan time without reading or printing | `fzf --bench 5s --filter Q`; bff needs the same option |
| Peak memory | highest resident size, and highest footprint on macOS | `peak_rss_mb`, `peak_footprint_mb` |
| Idle cost | CPU share and wake-ups per second over 30 s after load | `--idle 30` |
| Exit | quit key to process end, and the terminal put back | `exit_ms`, `terminal_restored` |

### Rules that keep it honest

1. **Alternate the tools** (A B, B A, ...). Never compare numbers from separate sessions. Report the ratio, with its interval.
2. **Run fzf against fzf first.** The gate for a claim is a 95% interval that lies outside the one seen for fzf against itself. Here: 1.04 with interval 1.00 to 1.21 (15 pairs), so on this Mac in this state a gain under about 20% is not provable.
3. **Mains power, low power mode off, load below 1**, nothing else running, 10 s pause between groups. The harness records power state and load; reject a run that breaks this.
4. **Same settings.** Same terminal size, `--height`, colours, thread count, input route. No previews. Record both versions and build flags. fzf from its release build, bff from its release build.
5. **Same work.** Check match counts and, for `--filter`, the output's checksum before timing. A tool that skips sorting or shows only the top rows early is measured to its *final* screen; its early list is reported separately.
6. **Warm-up.** Drop the first 2 runs. Read the corpus once so it is in the file cache. Report cold start separately; it is a different claim.
7. **Runs.** At least 30 pairs for interactive work, 20 for filters. p99 only from 100 samples or more. Keys in one run are related, so intervals must resample whole runs. The harness's ratio does this; its plain `p50_ci95` for pooled keys does not and is only a guide.
8. **Medians and p99, not means or best-of.** Publish the raw JSON, including losing rows.
9. **Output cost.** For broad queries, printing dominates. Time three cases separately: `--bench` (match only), `> /dev/null` (match and format), and `| cat > /dev/null` (with a pipe). Never time into a terminal, or into `wc` or `head`. A tool may detect `/dev/null`, so the pipe case is the one to quote. Claim "matching is X times faster" only from the first.
10. **Input route.** Test both a file and a pipe. A tool that maps the file gains only in the first; most real use is a pipe.
11. **Think time is random**, 20 to 60 ms between keys, so that no tool's timer gets lucky.
12. **Count waiting.** In burst mode keys are sent on schedule whether or not the tool keeps up.

skim's own harness (`benches/cli.rs`) polls tmux every 5 ms and waits until the counts stop changing for a while. That suits long loads but is too coarse for key latencies of 1 to 10 ms. nucleo's benchmark covers the matcher alone on Linux paths.

## 4. The latency harness: `bench/latency.py`

Python 3.8+ standard library, macOS and Linux (Linux is written for but untested).

```sh
python3 bench/latency.py --selftest --runs 12                     # its own error
python3 bench/latency.py --input F --query srvauth --runs 30 --backspace \
    --oracle 'fzf --filter {q}' --against fzf -- bff              # paired comparison
```

It opens a pty as the picker's controlling terminal, gives it the file on standard input, answers the terminal's queries (cursor position and the like), waits for load, then types.

**When is a paint done?** Reads from the pty are stored with their time and not interpreted while the clock runs. After 150 ms without output the bytes are replayed through a small terminal emulator. The state is accepted only if the prompt shows the query, the counter shows all lines, and, with `--oracle`, the match count equals the one from `--filter`; otherwise it keeps waiting until a timeout, which counts as a failure. The paint time is the read after which the visible screen (characters, colours, cursor) equals that final screen for good. So the 150 ms is not included, identical repaints don't count, and a frame inside a synchronized update counts only when the update ends. fzf wraps each frame this way.

**Error.** Measured with a fake picker that logs when it wrote each final frame, with a stale list first, a frame split over two writes and an identical repaint afterwards. 360 paints: the harness was late by **0.07 to 0.08 ms at the median, at most 0.45 ms at p99, 0.57 ms at worst**. A later, shorter run saw one 1.8 ms outlier. It was never early. Rules: differences under 0.5 ms are not evidence, and p99 values carry about that much doubt on a busy machine.

**What it can't see:**
- Drawing time of a real terminal, which is the same for both tools only if they send similar bytes.
- Without `--oracle`, a list that arrives more than 150 ms after the prompt. **Always pass `--oracle` on large inputs.**
- A wrong list with the right count. The interactive differential test covers that.
- Typing or quitting while input is still loading. It always waits for load; this needs adding before cancel-during-load can be claimed.
- Emoji joined into one cluster, whose width the emulator may get wrong. That affects both frames alike, not the timing.
- Memory of previews. Peak memory is for the picker process.

I checked that it fails when it should: with a deliberately wrong oracle (`fzf --exact`) it reported a failed run at the second key.

### fzf 0.77, 100,000 generated paths (3.7 MB), 120x40, `srvauth`

Low power mode, other jobs running; read these as ranges, not as fzf's speed.

| | Session 1: 15 runs, typed then deleted | fzf against itself: 15 pairs, typed only |
|---|---|---|
| Key to paint, p50 / p99 | 2.2 / 15.2 ms (210 keys) | 11.3 / 20.7 and 10.1 / 23.2 ms (105 keys each) |
| Echo, p50 / p99 | 0.20 / 5.5 ms | 0.52 / 11.1 and 0.52 / 6.8 ms |
| Slowest key (`sr`, 71,281 matches), p50 | 7.7 ms | 18.9 and 20.4 ms |
| First paint, p50 | 21.9 ms | 29.3 and 29.8 ms |
| Peak resident memory, p50 | 41.1 MB | 41.3 and 41.3 MB |
| Exit, p50 | 1.5 ms | 5.2 and 4.8 ms |
| Failed runs, terminal restored | 0, yes | 0, yes |

- Typed at 30 ms per key (10 runs): last key to final paint 3.6 ms at the median, 7.1 ms at worst.
- Idle: 0.02% to 0.14% CPU, no output, but 30 to 39 wake-ups per second.
- First paint can't beat about 20 ms: `constants.go` sets `initialDelay` to 20 ms. An easy win for bff.
- Session 1 includes deletions, whose results fzf often has cached, so part of the gap between columns is the workload. Per key, `srvauth` alone went from 3.2 ms to 9.3 and 7.6 ms.

## 5. Targets

Ratios are bff over fzf from alternating runs on the same machine, with the whole 95% interval inside the target. **Every ratio is a guess until measured.** "Basis" says what it rests on.

| Metric | Workload | Pass | Basis |
|---|---|---|---|
| Correctness | 500 seeds per commit, one hour nightly | 0 unexplained differences | requirement |
| Ported fzf tests | algorithm tables, 28 filter tests | 100% | requirement |
| Terminal restored, no processes left | every exit and signal test | 100% | requirement |
| First paint | `paths-100k`, file and pipe | ≤ 0.5x | fzf's 20 ms delay is known; bff's start-up time is a guess |
| Load complete | `paths-2m`, pipe | ≤ 0.8x | guess |
| Echo p99 | `paths-2m`, while scanning | ≤ 1.0x and ≤ 8 ms | guess; fzf's median is already 0.1 to 0.5 ms, so there is no win to claim |
| Key to paint p50 | `paths-2m`, `linux`, `chromium`, selective | ≤ 0.7x | guess |
| Key to paint p99 | same, broad first key | ≤ 0.5x | guess; most visible to a user, so the headline metric |
| Key to paint | `paths-100k` | ≤ 1.0x | guess; both are under a frame at best, so parity is enough |
| Cancel latency | `paths-2m`, 30 ms burst | ≤ 0.5x and ≤ 16 ms | guess |
| Match only | `chromium`, `linux`, 1 thread and all | ≤ 0.5x | guess. frizbee reports 22 ms against 121 ms for fzf on 1 thread and 3.5 against 16.4 ms on 8, but on a Ryzen 9950X3D with another scorer |
| Filter through a pipe, selective | `paths-2m` | ≤ 0.9x | guess; mostly reading |
| Filter through a pipe, broad | `paths-2m` | ≤ 0.8x | guess |
| Unicode match | `unicode-500k` | ≤ 0.5x | guess |
| Peak memory | `paths-2m` | ≤ 0.7x | guess |
| Idle | after load | ≤ 0.05% CPU, ≤ 1 wake-up per second, 0 bytes written | fzf measured at 30 or more wake-ups; bff's figure is a guess |
| Exit | during a scan of `paths-2m` | ≤ 20 ms | guess; needs the harness addition above |

**Never slower**: no row may be worse than 1.1x, or beyond the fzf-against-itself interval if that is wider. "Beats fzf" may be said only when correctness passes, both p99 rows pass, and no row breaks this limit.

**In CI**, shared runners are too noisy for times. Gate there on correctness and on instruction, allocation and copy counts (`blood profile --compare`, `@budget` on the hot paths). Run timing gates on one fixed machine.

## Not verified

- No large-input numbers, by instruction. No fzf timing with low power mode off.
- fzf's Ruby tests were not run (no tmux). Their counts come from the sources.
- The pty harness has only driven fzf and its own fake picker. bff's prompt and counter must match `--prompt` and `--counter`, or those options must be set.
- Commit classes come from regular expressions, not from reading.

## Appendix: core of the random generator

```python
ALPH = {"ascii": "abcABC01/_-. ,:", "case": "aAbBßİıſKσςΣ", "accent": "aáàâeéèoöøn\u0303ñc\u0327ü\u0308",
        "wide": "가각ㄱ\u1100\u1161漢字ＡａБб", "space": "a b\u00a0\u3000\tc"}

def term(r, line, alphabet):
    if r.random() < .3 or not line: text = "".join(r.sample(line, min(len(line), r.randint(1, 4))))
    else:                                              # a subsequence, so that it matches something
        at = sorted(r.sample(range(len(line)), min(len(line), r.randint(1, 5))))
        text = "".join(line[i] for i in at)
    text = "".join(c for c in text if not c.isspace()) or "a"
    return r.choice(["", "", "", "'", "^", "!", "!^"]) + text + r.choice(["", "", "", "$", "'"])

def case(seed):
    r = random.Random(seed); alphabet = ALPH[r.choice(list(ALPH))]
    lines = ["".join(r.choice(alphabet) for _ in range(r.choice([0, 1, 5, 20, 60])))
             for _ in range(r.choice([1, 50, 300]))]
    query = r.choice([" ", " ", " | "]).join(term(r, r.choice(lines), alphabet) for _ in range(r.randint(1, 3)))
    return lines, query        # both tools: --filter query; compare exit status and bytes
```

## Correction

This report says fzf passes invalid UTF-8 through unchanged. It does not: fzf 0.77 prints U+FFFD for each bad byte (`08`, `11`).
