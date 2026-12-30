# fzf engine teardown (fzf 0.77.0, commit f344eab)

All `file:line` references are relative to `ref/fzf/src/`. The Homebrew `fzf` on this machine is also 0.77.0.

Evidence labels:
- **[source]**: read directly from the code.
- **[tested]**: checked by running the unmodified algorithm, pattern and cache code in a scratch copy. Single-threaded, reduced priority, under a second per run. No timings were taken.
- **[changelog]**: fzf's own published numbers. Hardware not stated.
- **[estimate]**: my reasoning. Not measured.

## 0. Summary

1. **An idle fzf is well built.** With loading finished there are no sleeps between key and paint. The cost is the scan, the scoring and the full sort.
2. **During loading it is slow by design.** The coordinator sleeps up to 100 ms per loop, and both the keystroke and its result can hit that sleep.
3. **Broad queries of 3+ characters are the scan hot spot.** fzf runs a scalar O(N*M) DP for every match, then sorts every match, to show about 50 rows. The SIMD covers only byte search.
4. **Four avoidable costs that need no new algorithm:**
   - a multi-term query keeps evaluating terms after one has failed;
   - `foo !bar` cannot reuse the cached result of `foo`;
   - the `path` scheme computes match positions for every match and discards them;
   - exact terms use a scalar scan restarted from index 0.
5. **Memory is about 64 B per item plus the text**, before Go's GC headroom.
6. **Ranking can be copied exactly.** The Python spec in the appendix, a separate implementation, agreed with fzf on 60,000 randomized cases (18,979 matches) in match decision and all four sort keys.

## 1. One keystroke, end to end

| # | Step | Where | Cost |
|---|---|---|---|
| 1 | Input goroutine reads a key and sends it on the unbuffered `keyChan` | `terminal.go:7062-7075` | O(1) |
| 2 | Main loop edits the query, builds a `searchRequest`, submits `EvtSearchNew`. Query is capped at 1000 runes | `terminal.go:7165`, `9022-9059`, `7127` | O(query) |
| 3 | Prompt is repainted by the render loop **independently of the search** | `terminal.go:9017-9018`, `6894` | O(1) |
| 4 | **Coalescing A:** one slot per event type. A pending `EvtSearchNew` is replaced; `changed` and any reload command are merged in | `terminal.go:849-865`, `util/eventbox.go:49-70` | O(1) |
| 5 | Coordinator wakes, clones the chunk pointer list, copies the partial last chunk | `core.go:436`, `602`, `chunklist.go:238-247` | O(N/1024) + up to 57 KB |
| 6 | `resetMatcher(true)`: builds or reuses the `Pattern`, bumps `generation`, posts the request | `core.go:626`, `matcher.go:244-256` | O(query) |
| 7 | **Coalescing B:** `reqBox` holds one `reqMatch`; the newest wins | `matcher.go:255` | O(1) |
| 8 | **Cancel:** the scan coordinator compares `generation` each time a chunk count arrives; workers check a flag after each chunk | `matcher.go:187`, `215-217` | up to one chunk per worker |
| 9 | **Merger cache:** the exact query string returns the earlier result. Only results under 100,000 matches; dropped when item count, sort or revision changes | `matcher.go:104-115`, `129`, `constants.go:51` | O(1) |
| 10 | Workers (default `NumCPU`) take 1024-item chunks from an atomic counter | `matcher.go:62-65`, `166-197` | O(N/1024) dispatch |
| 11 | **Chunk cache:** bitmap for the exact key, else the longest cached prefix or suffix | `pattern.go:343-361`, `cache.go:60-104` | up to 3 global-mutex sections per chunk |
| 12 | Match and score each candidate; append a 16-byte `Result` | `pattern.go:381-409` | O(candidates) |
| 13 | Each worker radix-sorts all its matches | `matcher.go:192-194`, `result.go:354-436` | **O(matches)** |
| 14 | `NewMerger` stores the sorted lists and merges nothing yet | `matcher.go:227`, `merger.go:57-76` | O(workers) |
| 15 | `EvtSearchFin` -> coordinator -> `UpdateList` -> `reqList` | `matcher.go:135`, `core.go:635-664`, `terminal.go:2133` | O(1) normally; see 1.2 |
| 16 | `printList` pulls visible rows; each `Get` does a linear min over the worker lists | `terminal.go:3974-4010`, `merger.go:174-202` | O((offset + rows) * workers), memoized |
| 17 | Highlight positions are recomputed for rows being redrawn | `terminal.go:4314-4328` | O(viewport) DP |

There is no progressive result. The list repaints only when the whole scan and all sorts finish. Only a percentage is emitted early, after 200 ms (`matcher.go:231-237`, `constants.go:37`).

### 1.1 Proportional to what

- **N items:** cache probe and dispatch per chunk (N/1024), then the per-item prefilter for every item not excluded by a cached bitmap.
- **N matches:** DP scoring, `TrimLength` on first use (`chars.go:271-298`), result building, slice growth, sort.
- **Viewport:** merge and highlight.
- **Empty query:** no item scan at all. `PassMerger` sums chunk counts and indexes directly (`matcher.go:157-160`, `merger.go:31-54`, `134-149`).

### 1.2 Conditional O(matches) work outside the scan

- `--raw`: `ToMap()` builds a Go map of every match on each update, under the terminal lock (`terminal.go:2178-2180`).
- `--track`: `FindIndex` walks and merges until it finds the item (`terminal.go:2271`, `merger.go:115-131`).
- Preview commands that use the full match list: `sameItems` can walk both mergers (`terminal.go:6930`, `merger.go:89-105`, `preview.go:410-415`).
- Jumping to the end merges the whole list at O(workers) per item.

### 1.3 Cancellation gaps

- The radix sort and the final gather never check for cancellation (`matcher.go:192-195`, `211-226`).
- A cancelled scan waits for all workers before the next starts (`matcher.go:199-203`).

## 2. Exact scoring semantics

The appendix is an executable version of this section. If prose and appendix disagree, trust the appendix.

### 2.1 Constants and character classes (`algo.go:112-242`)

| Name | Value |
|---|---|
| match | +16 |
| gap start / extension | -3 / -1 |
| boundary, non-word | 8 |
| camelCase or letter-to-digit | 7 |
| minimum consecutive bonus | 4 |
| first pattern character | bonus x2 |

| Scheme | bonusWhite | bonusDelimiter | Delimiters | Class assumed before index 0 |
|---|---|---|---|---|
| default | 10 | 9 | `/ , : ; \|` | White |
| path | 8 | 9 | `/` (Windows also `\`) | Delimiter |
| history | 8 | 8 | `/ , : ; \|` | White |

Classes: White=0, NonWord=1, Delimiter=2, Lower=3, Upper=4, Letter=5, Number=6.
- ASCII white is space, `\t \n \v \f \r`.
- Non-ASCII tests in order: IsLower, IsUpper, IsNumber, IsLetter, IsSpace, else NonWord (`algo.go:244-259`).

`bonus(prev, cur)` (`algo.go:268-296`), first rule that applies:
1. `cur` is not White: prev White -> bonusWhite; prev Delimiter -> bonusDelimiter; prev NonWord -> 8.
2. Lower -> Upper, or non-Number -> Number: 7.
3. `cur` NonWord or Delimiter: 8.
4. `cur` White: bonusWhite.
5. Otherwise 0.

### 2.2 FuzzyMatchV2, the default (`algo.go:722-959`)

Let `T` be the folded text, `P` the pattern, `B[j]` the bonus at `j`, `F[i]` the first position where `P[0..i]` is a subsequence (greedy).

- **Row 0.** Match: `H = 16 + 2*B[j]`, `C = 1`. Otherwise `H = max(prev - (inGap ? 1 : 3), 0)`, `C = 0`.
- **Row i, from `F[i]` to the last occurrence of `P[M-1]`**, with left `H` starting at 0 and `inGap` false:
  - `s2 = Hleft - (inGap ? 1 : 3)`, `s1 = 0`, `C = 0`.
  - If `T[j] == P[i]`: `s1 = Hdiag + 16`, `b = B[j]`, `C = Cdiag + 1`.
    - If `C > 1`: `fb = B[j-C+1]`. If `b >= 8 && b > fb`, set `C = 1`; else `b = max(b, 4, fb)`.
    - If `s1 + b < s2`: `s1 += B[j]`, `C = 0`. Else `s1 += b`.
  - `inGap = s1 < s2`; `H = max(s1, s2, 0)`.
- **Winner** is on the last row: first maximum when `forward`, last maximum when not.

**Fallback to V1** (`algo.go:740`): when `len(text) * len(pattern) > 102400`, or pattern over 1000. The length is the **whole line in runes**, not the trimmed scope. A 10-character query falls back above 10,240 characters.

One- and two-character ASCII patterns on ASCII text use fused fast paths meant to be equivalent (`algo.go:514-720`, `fastpath_equiv_test.go`).

### 2.3 FuzzyMatchV1 (`algo.go:1022-1101`)

1. Scan in the current direction for the first full subsequence.
2. Walk back from its end to shorten it.
3. Score with `calculateScore` (`algo.go:962-1019`).

`calculateScore` is a straight walk with no clamp at 0. A later boundary raises the run's bonus only if it is `>= 8` and larger than the run's first bonus.

`--algo=v1` selects it everywhere (`options.go:949-957`).

### 2.4 Exact, boundary, prefix, suffix, equal (`algo.go:1112-1341`)

- **Exact:** among occurrences, choose by the bonus at the **first character only**. Stop at the first with bonus >= 8, else keep the first best. Direction follows `forward`. Score with `calculateScore`.
- **Boundary (`'word'`):** both neighbours must be White, NonWord, Delimiter or the string edge.
  - Score = `bonus + 16*M + bonusWhite*(M+1)`, minus underscore penalties.
  - Let `d = bonus - 7`. Left `_`: subtract `d+1`, then set `d = 1`. Right `_`: subtract `d`.
- **Prefix / suffix:** ignore leading / trailing whitespace unless the pattern itself starts / ends with whitespace.
- **Equal:** trims both sides the same way. Fixed score `(16 + bonusWhite)*M + bonusWhite`.

### 2.5 Query parsing (`pattern.go:82-290`)

1. Extended mode trims leading spaces, and trailing spaces unless the query ends in `\ `.
2. `\ ` becomes a tab internally; split on runs of spaces; tabs become spaces.
3. Per token, in this order: lowercase if case-insensitive; test for `|`; strip `!`; strip trailing `$`; then `'word'`, `'` or `^`.
4. Terms are ANDed. `|` joins neighbours into an OR group.

| Token | Default mode | With `-e` |
|---|---|---|
| `foo` | fuzzy | exact |
| `'foo` | exact | fuzzy |
| `'foo'` | boundary | boundary |
| `^foo`, `foo$`, `^foo$` | prefix, suffix, equal | same |
| `!foo` | inverse exact | inverse exact |
| `!'foo` | inverse fuzzy | inverse fuzzy |

- **Smart case** is per term in extended mode, whole query with `+x`.
- **Normalization** applies to a term only if its lowercase form contains nothing that normalizes. So `e` matches `é`, but `é` does not match `e`. The table is `algo/normalize.go`; its values are ASCII.
- **NFC/NFD:** with normalization on, the query is converted to NFC and its NFD form is tried only if NFC fails (`pattern.go:183-196`, `485-487`). Item text is never recomposed.
- **Score** is the sum over AND groups, clamped to 0..65535 for the sort key.

### 2.6 Sort key (`result.go:55-118`, `options.go:1336-1406`)

Up to four 16-bit values compared in order, lowest first, then item index ascending (descending with `--tac`).

| Criterion | Value |
|---|---|
| score | `65535 - score` |
| length | trimmed length of the **whole item** in runes, even with `--nth` |
| chunk | width of the whitespace-delimited span around the match |
| pathname | `start - lastSeparator` if `lastSeparator <= start`, else 65535. Separators are `/` **and** `\` |
| begin | `minEnd - leadingWhitespace` (uses the match **end**) |
| end | `65535 - 65535*(maxEnd - leadingWhitespace)/(trimLen+1)`, integer division |

- Defaults: `default` = score, length. `path` = score, pathname, length. `history` = score.
- **`path` is chosen automatically** when stdin is a TTY and neither scheme nor tiebreak is set (`options.go:4018-4033`).
- At most three tiebreaks. An offset counts only when `begin < end`.
- Direction and positions come from the criteria (`core.go:216-231`), earliest-listed tiebreak winning on direction: `end` and `pathname` search backward, `begin` forward. `chunk` and `pathname` also request positions.

### 2.7 `--nth` (`tokenizer.go`, `pattern.go:518-553`)

- Default tokens are `\S+\s*`, where whitespace is only tab, space and LF. Leading whitespace belongs to no field.
- A string delimiter splits **after** each delimiter and can yield an empty last field. A regex delimiter does not.
- A single character, or text with no regex metacharacters, is a plain string (`options.go:917-939`).
- With a custom delimiter, the trailing delimiter is stripped from the last selected range only.
- Ranges are tried in the order given and **the first that matches wins**, not the best.

### 2.8 Quirks a compatible implementation must copy

1. A single-character query stops at the first bonus >= 8 when searching forward. `b` on `a_b b` scores 32, although the second `b` would score 36.
2. In an OR group the first matching term wins, not the best.
3. `'foo$` is exact `foo`; the `$` is stripped and its meaning lost.
4. A first `|`, or a second consecutive `|`, is a literal term.
5. A literal tab in the query becomes a space.
6. Exact matching treats index 0 as `bonusWhite` when choosing an occurrence, even in the `path` scheme.
7. Without positions, V2's reported start is the first occurrence of the first pattern character, not the true start (`algo.go:955-958`).
8. V2 lowercases only runes classed Upper, so titlecase letters such as `ǅ` do not fold there. The other matchers do fold them.
9. A query with only inverse terms is not sorted; it keeps input order (`pattern.go:109-127`).
10. Whitespace characters themselves earn bonusWhite.
11. Invalid UTF-8 bytes each become U+FFFD.

## 3. Ingest, memory and latency

### 3.1 Pipeline (`reader.go:154-240`, `chunklist.go:98-116`)

1. One goroutine reads up to 64 KB at a time into a 128 KB slab.
2. `bytes.IndexByte` finds each newline. Lines are slices of the slab, not copies, unless they straddle a read.
3. Per line: a mutex lock, a closure call, an ASCII check 8 bytes at a time (`chars.go:101-119`), and a write of one `Item`.
4. Non-ASCII lines are decoded into a new `[]rune`, 4 bytes per character (`chars.go:142-168`).

The built-in walker is parallel but pushes through the same mutex (`reader.go:356`).

### 3.2 Bytes per item

| Part | Bytes | Evidence |
|---|---|---|
| `Item` | 56 | [tested] `unsafe.Sizeof` |
| Chunk rounding | about 8 | `Chunk` is 57,360 B [tested], 16 over seven 8 KB pages, so Go's large-object allocator gives it 65,536 B (`runtime/mcache.go` allocLarge) |
| Text | length + 1 | shares the read slab |
| **ASCII total** | **about 65 + length** | |
| Non-ASCII | adds 4 B per character | the slab is also retained if other items use it |
| `--with-nth` | adds original bytes plus a 24 B slice header | `core.go:178` |
| `--nth`, after first search | adds a 40 B struct, 16 B per range, plus text headers and copies | `item.go:9-14`, `pattern.go:526-535` |

- Each match costs a 16-byte `Result`, plus append growth, plus a sort scratch buffer that is **kept** between searches (`matcher.go:51`, `193`).
- No `GOGC` or memory-limit setting exists in the source, so Go's default GC lets the heap grow to about twice live data before collecting.
- For the 74 MB, 2M-line benchmark file: about 128 MB of items plus 74 MB of text live. [estimate]

### 3.3 Every engine delay

| Delay | Value | Effect |
|---|---|---|
| Reader poll | starts 10 ms, +5 ms per idle poll, max 50 ms (`reader.go:53-75`) | First data is usually announced about 15 ms after start |
| EOF | `fin()` waits for that poller (`reader.go:77-91`) | EOF can be reported up to 50 ms late |
| **Coordinator** | `ticks * 10 ms`, max 100 ms, after any loop that handled no search change, **while reading** (`core.go:673-678`) | A key or a finished result waits it out |
| Initial paint | 20 ms, or 100 ms with `--tac`, 0 with `--sync` (`terminal.go:1026-1034`, `6820-6826`) | Output is suppressed until then, or until EOF is processed |
| Progress | 200 ms (`matcher.go:232`) | Info line only |
| Spinner | 100 ms | Info line only |

**Worst case while loading:** a key waits up to 100 ms for the coordinator, then the result can wait up to 100 ms more if a read event was handled in between. That is up to about 200 ms plus the scan. [source for each sleep; the sum is reasoning, not measured]

Each new snapshot while loading also drops the merger cache and rescans. Full chunks reuse a bitmap only when at most half their items matched (`cache.go:41`, `constants.go:48`), and candidates are still rescored and all matches re-sorted.

## 4. Where fzf uses SIMD

| Operation | arm64 | amd64 |
|---|---|---|
| Find either case of a letter, forward and backward | NEON, 32 B per loop (`indexbyte2_arm64.s`) | AVX2 32 B when supported and input >= 32 B; else SSE2 16 B (`indexbyte2_amd64.s`) |
| Find a single byte (digits, symbols, case-sensitive) | Go's `bytes.IndexByte` | same |
| Rune-mode text | the same scanners over the rune array as bytes (`runeindex_x86.go`, built for arm64 too) | same |
| ASCII check | 8-byte word tricks, not SIMD | same |
| **Scoring DP, exact substring, sort** | **scalar** | **scalar** |

The prefilter makes one forward call per pattern character plus one backward call on a hit (`algo.go:420-472`).

## 5. Weaknesses, ranked

Gains are **estimates** unless marked. Each needs a benchmark before it becomes a claim.

**1. Latency while loading.**
- Mechanism: the coordinator sleep and the rescan per snapshot (3.3).
- Exposed by: typing while a large or slow producer is still running.
- Gain: worst case from about 200 ms + scan to about one frame + scan. Largest user-visible win.
- Approach: event-driven wakeups; scan only new chunks and merge them into the current result.

**2. Full DP for every match of a broad query.**
- Mechanism: scalar int16 matrices, ASCII widened to 32-bit runes, every match scored.
- Exposed by: queries of 3+ characters that match a large share of items.
- Evidence [changelog, 0.70.0]: over about 5.35M items on one thread, `lin` (66% match) took 2231 ms and `linuxlinux` (0.23%) took 332 ms. That is roughly 417 vs 62 ns per item.
- Gain: 2-4x on such queries from byte-wide or SIMD DP; possibly more by skipping DP when an upper bound cannot reach the top K.
- Caveat: skipping must still give the exact match count and exact order once the user scrolls.

**3. Sorting everything to show one screen.**
- Mechanism: up to 8 radix passes over 16-byte records containing pointers.
- Exposed by: one- and two-character queries on millions of items.
- Gain: most of the sort time and the scratch memory. Sort's share of the total is unmeasured.
- Approach: per-worker top K, full sort deferred until needed.

**4. No short-circuit between terms** (`pattern.go:478-514`). [tested]
- Mechanism: after a term fails, later terms still run; the result is rejected only by a count check at line 434.
- Exposed by: multi-term queries whose first term is selective.
- Gain: up to about the number of terms on the match phase. Evaluating the most selective term first adds more.
- Constraint: sum scores and positions as if evaluated in query order.

**5. Inverse, OR and exact terms lose the cache.** [tested for `foo !bar`]
- Mechanism: a non-cacheable pattern skips the exact-key lookup, and `Search` tries only *shorter* keys. After searching `foo`, the query `foo !bar` has key `foo`, finds nothing under it, and rescans unless `fo` or `oo` is cached (`pattern.go:348-353`, `cache.go:91-102`).
- Gain: turns a full rescan into a scan of the previous matches when refining.

**6. The `path` scheme computes and discards positions.**
- Mechanism: `withPos` is true, so every match runs the backtrace and makes 2 heap allocations [tested], but the caller keeps only the start (`pattern.go:387`).
- Exposed by: plain `fzf` with no piped input, its default mode. A `--filter` benchmark on piped stdin uses the default scheme and will **not** show it.
- Gain: 1.2-2x on broad path queries.

**7. Item layout.**
- Mechanism: 64 B per item plus a pointer to text elsewhere.
- Gain: 32-bit offsets into one text buffer need 4-8 B, cutting live memory on the 2M-line file from about 202 MB to 82-90 MB, before GC headroom. Fewer cache misses when few candidates remain.

**8. No per-item character signature.**
- Mechanism: each surviving item costs at least one SIMD call into its text.
- Gain: an 8-byte bitmask could reject many items without touching text: perhaps 1.5-4x on selective queries, near zero on common letters. It costs 8 B per item and ingest time. Benchmark before adopting.

**9. Scalar exact matching.**
- Mechanism: the prefilter's position is thrown away and a naive search restarts at index 0, one rune at a time (`algo.go:1132-1195`).
- Exposed by: `'foo`, `!foo`, `-e`.
- Gain: 2-5x on those queries with SIMD substring search.

**10. `--nth` allocates heavily on first use.**
- Mechanism: every examined item is tokenized into heap objects on the first query after a field change; regex delimiters are slower still.
- Gain: large for that first query if field offsets are stored compactly.

**11. Long lines.**
- Above roughly 2,000 characters in scope the rune buffer no longer fits the slab, and larger matrices do not either. A 7,000-character line with an 8-character query makes 2 allocations per attempt [tested].
- Above the V1 threshold, ranking quality drops. Improving that means **deviating** from fzf's order.

**12. Smaller items.**
- Scores are computed even with `--no-sort` or inverse-only queries, where order ignores them.
- `--raw` and `--track` do O(matches) work per update (1.2).
- A finished scan's sort cannot be cancelled.
- Deleting from the middle of a query cannot use the bitmap cache, which knows only prefixes and suffixes.

## 6. Already near-optimal: aim for parity

- Newline splitting, and the two-case byte search.
- Selective queries over plain ASCII text, unless item 8 proves out.
- Work distribution: an atomic counter over 1024-item chunks.
- Keystroke coalescing and generation-based cancellation.
- Empty-query display.
- Refining by typing at the end of a plain fuzzy query, and returning to a recent query.
- Highlighting only redrawn rows; repainting the prompt before the search completes.
- One-character queries, which already have a no-allocation path.

## 7. Not verified

- **No timings were taken**, as instructed. All gains in section 5 are estimates.
- The changelog numbers have no stated hardware and predate the 0.74.2 and 0.74.3 matcher optimizations. Use them for shape only.
- The spec test covered lines up to 29 characters and mostly short terms, a chosen set of Unicode characters, and four `--nth` ranges. **Not covered:** the long-line switch to V1, invalid UTF-8, other range forms, Windows, `--tac` order and merging across workers.
- The amd64 assembly was never run. Feature detection and the forward search were read in full; the backward search was only skimmed (it has the same AVX2 dispatch).
- The test copy used `golang.org/x/text` v0.33.0, because fzf's pinned v0.28.0 was not available offline.
- Terminal rendering was read only where it touches the engine.

## Appendix: executable ranking spec

Usage: `python3 -I spec.py gold.txt <path to algo/normalize.go>`. Each gold line is `scheme|criteria|fuzzy ext norm case v1 nth|hex query|hex line|matched p3 p2 p1 p0`. It favours clarity over speed. Changing the consecutive bonus from 4 to 5 produced 14 mismatches, and removing quirk 1 produced 29, so the comparison does detect errors.

```python
import re, sys, unicodedata as U
gold, normfile = sys.argv[1], sys.argv[2]
NORM = {}
for l in open(normfile, encoding='utf8'):
    m = re.match(r"\s*0x([0-9A-F]+): '(\\?.)'", l)
    if m: NORM[int(m[1],16)] = m[2][-1]
nz = lambda c: NORM.get(ord(c), c)
WS = set('\t\n\v\f\r \x85\xa0\u1680\u2028\u2029\u202f\u205f\u3000') | {chr(c) for c in range(0x2000,0x200b)}
def low1(c):  # Go unicode.ToLower: simple mapping
    return 'i' if c=='\u0130' else c.lower() if len(c.lower())==1 else c
def low(s): return ''.join(map(low1, s))
W,NW,D,L,UP,LT,N = range(7)
class S: pass
def init(scheme):
    S.white = 10 if scheme=='default' else 8
    S.delimb = 8 if scheme=='history' else 9
    S.delims = '/' if scheme=='path' else '/,:;|'
    S.init = D if scheme=='path' else W
def cls(c):
    if c < '\x80':
        if 'a'<=c<='z': return L
        if 'A'<=c<='Z': return UP
        if '0'<=c<='9': return N
        if c in WS: return W
        return D if c in S.delims else NW
    k = U.category(c)
    if k=='Ll': return L
    if k=='Lu': return UP
    if k[0]=='N': return N
    if k[0]=='L': return LT
    if c in WS: return W
    return NW
def bon(p,c):
    if c!=W:
        if p==W: return S.white
        if p==D: return S.delimb
        if p==NW: return 8
    if (p==L and c==UP) or (p!=N and c==N): return 7
    if c in (NW,D): return 8
    if c==W: return S.white
    return 0
def fold(c, cs, norm, v2=False):
    if not cs:
        if v2:
            if cls(c)==UP: c = low1(c)
        else: c = low1(c)
    return nz(c) if norm else c
def bonuses(T):
    p=S.init; o=[]
    for c in T: k=cls(c); o.append(bon(p,k)); p=k
    return o
def bonus_at(T,i): return S.white if i==0 else bon(cls(T[i-1]),cls(T[i]))
def calc(T,P,s,e,cs,norm):
    B=bonuses(T); pi=sc=cons=fb=0; gap=False
    for i in range(s,e):
        if fold(T[i],cs,norm)==P[pi]:
            b=B[i]; sc+=16
            if cons==0: fb=b
            else:
                if b>=8 and b>fb: fb=b
                b=max(b,fb,4)
            sc += b*2 if pi==0 else b
            gap=False; cons+=1; pi+=1
        else:
            sc += -1 if gap else -3
            gap=True; cons=0; fb=0
    return sc
def v1(T,P,cs,norm,fwd):
    F=[fold(c,cs,norm) for c in T]; n=len(T)
    A=F if fwd else F[::-1]; Q=P if fwd else P[::-1]
    pi=0; e=-1
    for i,c in enumerate(A):
        if c==Q[pi]:
            pi+=1
            if pi==len(Q): e=i+1; break
    if e<0: return None
    pi=len(Q)-1; s=0
    for i in range(e-1,-1,-1):
        if A[i]==Q[pi]:
            pi-=1
            if pi<0: s=i; break
    if not fwd: s,e=n-e,n-s
    return s,e,calc(T,P,s,e,cs,norm)
def v2(T,P,cs,norm,fwd,wp):
    M,n=len(P),len(T)
    if M>n: return None
    if n*M>102400 or M>1000: return v1(T,P,cs,norm,fwd)
    F=[fold(c,cs,norm,True) for c in T]; B=bonuses(T)
    f=[]; 
    for i,c in enumerate(F):
        if len(f)<M and c==P[len(f)]: f.append(i)
    if len(f)<M: return None
    better=(lambda a,b:a>b) if fwd else (lambda a,b:a>=b)
    if M==1:
        ms,mp=0,-1
        for i,c in enumerate(F):
            if c==P[0]:
                s=16+2*B[i]
                if better(s,ms):
                    ms,mp=s,i
                    if fwd and B[i]>=8: break
        return mp,mp+1,ms
    H=[[0]*n for _ in P]; C=[[0]*n for _ in P]
    prev=0; gap=False
    for i,c in enumerate(F):
        if c==P[0]: H[0][i]=16+2*B[i]; C[0][i]=1; gap=False
        else: H[0][i]=max(prev-(1 if gap else 3),0); gap=True
        prev=H[0][i]
    last=max(i for i,c in enumerate(F) if c==P[-1])
    ms,mp=0,0
    for r in range(1,M):
        gap=False; left=0
        for j in range(f[r],last+1):
            s1=0; s2=left-(1 if gap else 3); k=0
            if F[j]==P[r]:
                s1=H[r-1][j-1]+16; b=B[j]; k=C[r-1][j-1]+1
                if k>1:
                    fb=B[j-k+1]
                    if b>=8 and b>fb: k=1
                    else: b=max(b,4,fb)
                if s1+b<s2: s1+=B[j]; k=0
                else: s1+=b
            C[r][j]=k; gap=s1<s2; left=H[r][j]=max(s1,s2,0)
            if r==M-1 and better(left,ms): ms,mp=left,j
    st=f[0]
    if wp:
        i,j,pref=M-1,mp,True
        while True:
            s=H[i][j]; s1=H[i-1][j-1] if i>0 and j>=f[i] else 0; s2=H[i][j-1] if j>f[i] else 0
            row=i
            if s>s1 and (s>s2 or s==s2 and pref):
                if i==0: break
                i-=1
            pref = C[row][j]>1 or (row+1<M and j<last and j+1>=f[row+1] and C[row+1][j+1]>0)
            j-=1
        st=j
    return st,mp+1,ms
def exact(T,P,cs,norm,fwd,bd):
    n,M=len(T),len(P); F=[fold(c,cs,norm) for c in T]
    best=None; bb=-1
    R=range(n-M+1) if fwd else range(n-M,-1,-1)
    for s in R:
        if F[s:s+M]!=P: continue
        b=bonus_at(T,s); e=s+M
        if bd:
            if fwd: ok=b>=8
            else: ok=(bonus_at(T,e) if e<n else S.white)>=8
            ok = ok and (s==0 or cls(T[s-1])<=D) and (e==n or cls(T[e])<=D)
            if not ok: continue
        if b>bb: best,bb=s,b
        if b>=8: break
    if best is None: return None
    s,e=best,best+M
    if bd:
        sc=bb; d=bb-8+1
        if s>0 and T[s-1]=='_': sc-=d+1; d=1
        if e<n and T[e]=='_': sc-=d
        return s,e,sc+16*M+S.white*(M+1)
    return s,e,calc(T,P,s,e,cs,norm)
def lead(T):
    i=0
    while i<len(T) and T[i] in WS: i+=1
    return i
def trail(T): return lead(T[::-1])
def prefix(T,P,cs,norm):
    s=0 if P[0] in WS else lead(T)
    if [fold(c,cs,norm) for c in T[s:s+len(P)]]!=P: return None
    return s,s+len(P),calc(T,P,s,s+len(P),cs,norm)
def suffix(T,P,cs,norm):
    e=len(T)-(0 if P and P[-1] in WS else trail(T))
    if not P: return e,e,0
    s=e-len(P)
    if s<0 or [fold(c,cs,norm) for c in T[s:e]]!=P: return None
    return s,e,calc(T,P,s,e,cs,norm)
def equal(T,P,cs,norm):
    if not P: return None
    s=0 if P[0] in WS else lead(T); e=len(T)-(0 if P[-1] in WS else trail(T))
    if e-s!=len(P): return None
    if [fold(c,cs,norm) for c in T[s:e]]!=([nz(c) for c in P] if norm else P): return None
    return s,e,(16+S.white)*len(P)+S.white
def nfd(s):
    d=U.normalize('NFD',s); return list(d) if d!=s else None
def tonfc(s):
    c=U.normalize('NFC',s)
    return (c,True) if c==s or U.normalize('NFD',s)==s else (s,False)
def smart(t,cm): return cm==2 or cm==0 and t!=low(t)
def terms(q,fuzzy,cm,norm):
    alt=False
    if norm: q,alt=tonfc(q)
    q=q.replace('\\ ','\t'); sets=[]; cur=[]; sw=bar=False
    for tok in re.split(' +',q):
        t=tok.replace('\t',' '); lo=low(t); cs=smart(t,cm)
        tn=norm and lo==''.join(map(nz,lo))
        if not cs: t=lo
        ty='fuzzy' if fuzzy else 'exact'; inv=False
        if cur and not bar and t=='|': sw=False; bar=True; continue
        bar=False
        if t.startswith('!'): inv=True; ty='exact'; t=t[1:]
        if t!='$' and t.endswith('$'): ty='suffix'; t=t[:-1]
        if len(t.encode())>2 and t[0]=="'" and t[-1]=="'": ty='boundary'; t=t[1:-1]
        elif t.startswith("'"): ty='exact' if fuzzy and not inv else 'fuzzy'; t=t[1:]
        elif t.startswith('^'): ty='equal' if ty=='suffix' else 'prefix'; t=t[1:]
        if t:
            if sw: sets.append(cur); cur=[]
            cur.append((ty,inv,list(''.join(map(nz,t)) if tn else t),nfd(t) if alt else None,cs,tn)); sw=True
    if cur: sets.append(cur)
    return sets
def tokenize(s,d):
    if d is None:
        p=len(s)-len(s.lstrip(' \t\n')); return re.findall(r'[^ \t\n]+[ \t\n]*',s),p
    out=[]; b=0
    for m in re.finditer(d,s): out.append(s[b:m.end()]); b=m.end()
    if d=='/' or b<len(s): out.append(s[b:])
    return out,0
def nthparts(s,ranges,d):
    toks,p=tokenize(s,d); off=[]
    for t in toks: off.append(p); p+=len(t)
    n=len(toks); r=[]
    for b,e in ranges:
        if b==e: b=e=b+n+1 if b<0 else b
        else: e=n
        b0=max(0,b-1) if 1<=b<=n or b!=e else 0
        r.append([''.join(toks[i-1] for i in range(b,e+1) if 1<=i<=n), off[b0] if b0<n else 0])
    if d and r:
        t=r[-1][0]
        ms=list(re.finditer(d,t))
        if ms and ms[-1].end()==len(t): r[-1][0]=t[:ms[-1].start()]
    return r
def run(line,q,scheme,crit,fuzzy,ext,norm,cm,al,nm):
    init(scheme); fwd,wp=True,False
    for c in reversed(crit[1:]):
        if c==1: wp=True
        if c==4: fwd=False
        if c==3: fwd=True
        if c==5: wp=True; fwd=False
    T=line
    parts={0:lambda:nthparts(T,[(2,2)],None),1:lambda:nthparts(T,[(-1,-1),(1,1)],'/'),2:lambda:nthparts(T,[(2,0)],'[/:]')}.get(nm,lambda:[[T,0]])()
    def it(ty,P,cs,nn):
        for t,off in parts:
            if ty=='fuzzy': r=v1(t,P,cs,nn,fwd) if al else v2(t,P,cs,nn,fwd,wp)
            elif ty in('exact','boundary'): r=exact(t,P,cs,nn,fwd,ty=='boundary')
            else: r={'prefix':prefix,'suffix':suffix,'equal':equal}[ty](t,P,cs,nn)
            if r: return r[0]+off,r[1]+off,r[2]
    offs=[]; score=0
    if ext:
        q=q.lstrip(' ')
        while q.endswith(' ') and not q.endswith('\\ '): q=q[:-1]
        for st in terms(q,fuzzy,cm,norm):
            got=None
            for ty,inv,P,alt,cs,nn in st:
                r=it(ty,P,cs,nn) or (alt and it(ty,alt,cs,nn))
                if r and not inv: got=r; break
                if not r and inv: got=(0,0,0)
            if got is None: return None
            offs.append(got[:2]); score+=got[2]
    else:
        alt=False
        if norm: q,alt=tonfc(q)
        lo=low(q); norm=norm and lo==''.join(map(nz,lo)); cs=smart(q,cm)
        if not cs: q=lo
        a=nfd(q) if alt else None
        if not q: offs.append((0,0))
        else:
            ty='fuzzy' if fuzzy else 'exact'
            r=it(ty,list(q),cs,norm) or (a and it(ty,a,cs,norm))
            if not r: return None
            offs.append(r[:2]); score=r[2]
    u16=lambda x:max(0,min(65535,x))
    v=[o for o in offs if o[0]<o[1]]; ok=bool(v)
    if ok: mb=min(o[0] for o in v); me=min(o[1] for o in v); mx=max(o[1] for o in v)
    n=len(T); trim=0 if lead(T)==n else n-lead(T)-trail(T); pts=[]
    for c in crit:
        x=65535
        if c==0: x=65535-u16(score)
        elif c==2: x=u16(trim)
        elif ok:
            if c==1:
                b,e=mb,mx
                while b>0 and T[b-1] not in WS: b-=1
                while e<n and T[e] not in WS: e+=1
                x=u16(e-b)
            elif c==5:
                ld=max(T.rfind('/'),T.rfind('\\'))
                if ld<=mb: x=u16(mb-ld)
            else:
                w=min(lead(T),mb,n-1)
                x=u16(me-w) if c==3 else u16(65535-65535*(mx-w)//(trim+1))
        pts.append(x)
    return pts+[0]*(4-len(pts))
bad=0; tot=m=0
for l in open(gold):
    sch,cr,fl,q,line,res=l.rstrip('\n').split('|')
    fl=list(map(int,fl.split())); res=list(map(int,res.split())); cr=list(map(int,cr[1:-1].split()))
    q=bytes.fromhex(q).decode(); line=bytes.fromhex(line).decode()
    r=run(line,q,sch,cr,*fl); tot+=1; m+=res[0]
    if (r or None)!=(res[1:] if res[0] else None):
        bad+=1
        if bad<=12: print(sch,cr,fl,repr(q),repr(line),'go',res,'py',r)
print('total',tot,'matched',m,'mismatch',bad)
```
