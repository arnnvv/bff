# 02 - Matcher and scoring kernels

All `file:line` paths are relative to `ref/`. Nothing here was benchmarked on this machine.

Evidence labels:
- **[src]** read in source.
- **[model]** checked with a small Python port of fzf's scorer (about 21,000 random cases, 7,003 of them matching; see "What was checked").
- **[est]** my arithmetic, unmeasured.
- **[claim]** someone else's published number, not reproduced.

## 0. Recommendation

1. **Keep fzf's exact score as the contract.** Use fzf V2's recurrence bit for bit, including its two non-optimal quirks (section 2). Affine-gap SIMD kernels (frizbee, Farrar, prefix scan) and nucleo do not reproduce it.
2. **Default kernel: position masks plus a sparse DP.** Build one 64-bit occurrence mask per distinct pattern character, use the masks as the subsequence prefilter, then run fzf's recurrence only at matching positions. It equalled the dense recurrence on every modelled case.
3. **Do less work before making the work faster.** A 64-bit character signature per item rejects or counts items, and top-K pruning skips the DP for items whose score upper bound cannot reach the screen. Both keep the visible order exact.
4. **Second kernel, only if it earns its place: inter-sequence SIMD.** 16 items (NEON) or 32 (AVX2) per batch, u8 lanes. It is the SIMD layout that reproduces fzf exactly, because each lane runs the scalar recurrence column by column.
5. **Positions only for visible rows**, from a direct scalar port of fzf's traceback.
6. **Typos: a separate kernel, chosen once per query**, whose results rank below every exact match.

## 1. What each implementation does

| | Prefilter | DP and optimality | SIMD | Traceback | Unicode | Cost |
|---|---|---|---|---|---|---|
| **fzf V2** `fzf/src/algo/algo.go` | Hop from char to char with two-byte SIMD search, then last occurrence of the last char to trim the window (420-470) | One score matrix plus a run-length matrix (853-917). Falls back to greedy V1 when `N*M > 102400` or `M > 1000` (740; slab size `fzf/src/constants.go:44`) | Byte search only: 32-byte blocks on NEON and AVX2 (`SIMD.md`). DP is scalar i16 | Phase 4 (920-955), only when positions are requested | ASCII items stay bytes, others become a rune array (`util/chars.go:142`); folds accents | O(N) reject, O(NM) match, O(NM) memory |
| fzf 1 and 2 char paths | none / same | Scalar, no matrices (514-554, 562-719) | byte search | Two rows if requested | ASCII only | O(N) |
| **nucleo** `nucleo/matcher/src` | memchr per char (`prefilter.rs:26-66`); Unicode checks only first and last char (69-97) | Two-state Gotoh, one stored row (`fuzzy_optimal.rs:69-108, 183-267`). Greedy above 100K cells (`matrix.rs:9,162-168`) | memchr only | 2 bits per cell (`matrix.rs:119-128`) | Graphemes to `char` (`utf32_str.rs:107-111`) | O(NM) time, O(N-M) memory for score only |
| **frizbee** `frizbee/src` | Loads each chunk once and consumes needle chars with a bitmask (`prefilter/algo/ascii.rs:7-55`) | Smith-Waterman with affine gaps, mismatches and needle skips (`smith_waterman/algo/ascii.rs:114-157`). Greedy above 1024 bytes (`algo/mod.rs:16`) | **Intra-sequence** row-wise, gaps by log-step prefix max (`algo/ascii_gap.rs:62-96`). u8 when the score fits, else u16 (`mod.rs:160-184`). Lanes: 16 NEON, 32 AVX2, 64 AVX-512 for u8 | Separate scalar DP (`alignment.rs:77-140`) | Matches UTF-8 bytes, one row per needle char; no accent folding | O(NM / lanes), plus a log(lanes) scan per row |
| **fzy** `fzy/src/match.c` | `strpbrk` per char (14-29) | Two matrices D and M, optimal for its own scoring (70-108). No score above 1024 bytes (120-126) | none | Full matrices (180-216) | none (bytes) | O(NM), floating point |
| **zf** `zf/src/zf/filter.zig` | none separate | Greedy scan from each occurrence of the first char, keeps the best (206-212, `scanToEnd`). Heuristic | none | Re-runs the scan (`highlightNeedle`) | none (bytes) | O(N x occurrences of first char) |
| **telescope-fzf-native** `telescope-fzf-native/src/fzf.c` | Scalar byte loop, two passes for case (65, 342-367) | Port of an older fzf V2 (524-765): single boundary bonus, no whitespace/delimiter split (307-319) | none | Same as fzf | Largely absent (TODO at the lowercase step) | O(NM) |
| **fff.nvim** `fff.nvim/crates/fff-core/src` | frizbee fork | frizbee (`score.rs:13, 254-256`) with `max_typos = clamp(len/4, 2, 6)` (`file_picker.rs:1352`) | frizbee | frizbee | frizbee | Its bigram index is a content-search index, not a path matcher |
| **Blood `pkg/fuzzy`** `blood/pkg/fuzzy/fuzzy.blood` | Masks over two overlapping loads (706-756, 2933-2955) | Two-state DP, exact for its own scoring up to 256 x 4096 (109-113) | **Sparse mask DP** up to 64 bytes (1815-1990) and 65-128 (3032), i16x16 prefix-scan rows for wider (1709) | Parents, or masks reused as positions | Decodes scalars, simple folding | O(match positions) for short items |

Also relevant:
- **Command-T** already combines a 26-letter bitmask with a score upper bound against a top-K heap (`command-t/lua/wincent/commandt/lib/matcher.c:458-469, 526-560`). It is the direct precedent for section 4.
- **skim** has an anti-diagonal i16x8 kernel for patterns up to 8 chars (`skim/src/fuzzy_matcher/arinae/wavefront.rs:1-10`).

**Blood's current scores are not fzf's.** Its weights are first byte 16, path 10, camel 9, delimiter 8, consecutive 12, case penalty 1 (`fuzzy.blood:5-18, 88-97`). fzf uses 10/9/8/7 with a doubled first character, an inherited run bonus and no case penalty (`algo.go:112-154`). The mask structure is reusable; the arithmetic is not.

## 2. fzf's recurrence, and what breaks it

For row `i`, column `j`, with `B[j]` the position bonus (`algo.go:876-912`):

```
s2 = H[i][j-1] - (inGap ? 1 : 3)
if text[j] == pat[i]:
    s1 = H[i-1][j-1] + 16;  run = C[i-1][j-1] + 1;  b = B[j]
    if run > 1:
        fb = B[j - run + 1]                 # bonus where the run began
        if b >= 8 and b > fb: run = 1
        else: b = max(b, 4, fb)
    if s1 + b < s2: s1 += B[j]; run = 0
    else:           s1 += b
inGap = s1 < s2
H[i][j] = max(s1, s2, 0)
```

Two properties matter:

- **The gap state is a flag, not a second matrix.** When a match beats or ties the running gap by 0 or 1 points, fzf still charges 3 for the next step, although extending the old gap would cost 1. A true affine recurrence keeps both options and can score higher.
- **The run bonus depends on the path taken.** Each cell keeps one run, so fzf's result is not guaranteed optimal under its own criteria.

**[model]** Replacing the flag with a true affine gap changed the score in 89 of 3,086 matching short strings and 143 of 3,917 longer ones (about 3-4%). In the short set 88 were higher and 1 lower. Example: `a//_a` in `aa_/ bbBb/_ /  B_b/cac a-.` is 90 in fzf and 91 with affine gaps. The strings were random and adversarial, so real corpora may differ less often, but a prefix-max kernel cannot claim identical ranking.

### Which optimisations preserve fzf scores

| Optimisation | Same score? | Same order? |
|---|---|---|
| Signature reject, mask prefilter, window trimming | Yes | Yes |
| Sparse DP at match positions with closed-form gap decay | Yes [model] | Yes |
| Inter-sequence u8 lanes with saturating subtract, M <= 9 | Yes [model] | Yes |
| Carrying the run's first bonus instead of looking up `B[j-run+1]` | Yes [model] | Yes |
| Top-K skipping by upper bound | Skipped items have no score | Yes for the first K; deeper rows need more scoring |
| Prefix-max or striped (Farrar) gap propagation | **No** | **No** |
| nucleo's two-state DP and constants | **No**: camelCase bonus is 5, not 7 (`score.rs:31`) | **No** |
| frizbee scoring | **No**: different weights, mismatches allowed | **No** |
| Bit-parallel LCS | **No**: gives a length, not this score | Prefilter only |
| Greedy for long lines | Only if it is fzf's V1 at fzf's exact cutoff | Same condition |

### Quirks to copy

- **One character.** The forward scan stops at the first occurrence with bonus >= 8, even if a later one would earn 9 or 10 (`algo.go:529-533`).
- **Long lines.** The V1 cutoff uses the full item length, before trimming, and applies to one-character queries too (740, checked before 746).
- **`--scheme=path`** scans backward and requests positions for every match, because its second key is the pathname (`options.go:1342`, `core.go:214-231`). Ties then keep the last maximum, and the start offset needs a traceback. The score-only path does not cover this mode; it needs a parent pointer per sparse event.
- **Default order** is score, then trimmed length, then input index (`result.go:55-115`).

## 3. Which speed claims hold up

| Claim | What was compared | Verdict |
|---|---|---|
| frizbee ~4x nucleo, ~5x fzf (`frizbee/README.md`) | `linux` on 1.4M Chromium paths, 1 thread, no typos: 22.36 / 90.53 / 120.84 ms (`BENCHMARKS.md`) | **Plausible for that query on that CPU; does not transfer to M2.** The CPU is a Ryzen 9950X3D, where the u8 kernel has 64 AVX-512 lanes against 16 on NEON. One selective query (8% match), so it mostly measures the prefilter |
| The FZF row in those tables | `thread::sleep` of a hard-coded duration (`benches/match_list/mod.rs:116, 181`; values in `benches/lib.rs:12-39`), taken from `fzf --bench` | **A recorded number, not a side-by-side run.** The fzf version is not stated |
| frizbee 46x / 41x nucleo on Arabic / Korean | nucleo's `match_list` rebuilds its grapheme array for every item on every call (`nucleo/matcher/src/pattern.rs:389-393`) | **Mostly conversion cost.** With items converted beforehand, nucleo's 8-thread run is 12.6x its own 1-thread run, which thread scaling cannot explain. The 8-thread gap is 19.7x / 17.7x. fzf 0.74.3 later claimed 12-16x on non-ASCII (`fzf/CHANGELOG.md`, 0.74.3) |
| frizbee 10.6x nucleo on 8 threads (Chromium) | frizbee's direct call against nucleo's full worker, including tick and snapshot | **Not kernel against kernel.** nucleo scales only 2.5x there; fzf scales 7.4x and frizbee 6.4x |
| frizbee "No Match" 11x | Haystacks with all needle characters removed (`benches/match_list/generate.rs`) | True but unrepresentative: every item dies on first contact |
| frizbee typo tolerance is cheap | Same table: 1 typo 60.8 ms, 2 typos 99.2 ms, 3 typos 142.4 ms, against 22.4 ms without | **Not cheap: 2.7x, 4.4x and 6.4x slower** |
| frizbee "always finds the best alignment" | Its scoring kernel ignores the typo budget; only the position pass enforces it (`alignment.rs:18-21`; `prefilter/mod.rs:5-9` admits score-level false positives) | True for its unrestricted recurrence. The score and the highlighted positions can describe different alignments |
| nucleo "exact same scoring system as fzf" (`nucleo/README.md`) | Constants in source | **False today**: camelCase bonus and run handling differ (`score.rs:22-31`, `fuzzy_optimal.rs:69-98`) |
| nucleo: fzf matches `xf foo` as `xf_oo` | README example | **Not reproduced.** The modelled current fzf ends on the contiguous `foo` with score 88, and a hand trace of its traceback gives positions 3, 4, 5 |
| nucleo far faster than fzf on `///.` | Two screencasts, 3M items, labelled unscientific by its author | **Out of date.** fzf has since added SIMD search, short-query paths and work sharing |
| fzf: 1-char up to 2.4x, 2-char up to 1.4x faster (0.74.2) | Against its own previous release | Credible: the specialised code is present (`algo.go:514-719`). Self-reported |
| skim beats fzf by 29% throughput (4.0.0) | fzf 0.70.0, one query (`test`), 10M items, tmux polling | Whole program, not matcher, and older than fzf's 0.74 work |
| fff "way faster than fzf" | Long-lived process with an index, against a CLI | Different workload |
| Inter-sequence SIMD beats striped by ~6x (Rognes 2011, SWIPE) | Protein search, queries of 24-5478 residues | **Direction is relevant, factor is not.** I saw search summaries only; the paper was blocked |

frizbee's own history is a useful counterweight. It dropped inter-sequence SIMD because interleaving and length bucketing cancelled the gain and hurt threading (`smith_waterman/mod.rs:47-50`). That was against a dense affine kernel that bff cannot use, so the question is still open here.

**Bit-parallel methods.** Hyyro-style LCS and BitPAl pack score differences into words, but BitPAl's published scheme uses fixed match, mismatch and indel weights. fzf's match value depends on position and on the run's history. I found no bit-parallel method for that. Use the bit-parallel idea for membership only.

## 4. Pipeline

### Data layout

Per chunk (for example 1,024 items, matching fzf's cache granularity at `constants.go:40`):

```
text   : [u8]   items back to back, 64 bytes of padding after the last
off    : [u32]  start offsets
sig    : [u64]  character signature
rank   : [u16]  trimmed length, for the tie-break
flags  : [u8]   non-ASCII, irregular, has whitespace
proj   : [u8]   one byte per rune, only for non-ASCII items
```

The padding lets every 16- or 32-byte load stay in bounds, so safe Blood needs no page-boundary trick. Cost is about 15 bytes per item on top of text, or 30 MB for 2M items [est].

**Signature.** One bit each for a-z (case folded) and 0-9, leaving 28 bits for common punctuation and hashed leftovers. An item can match only if `sig & need == need`, so there are no false negatives. Build it from `proj` for non-ASCII items, otherwise `é` would wrongly fail a query for `e`; give `irregular` items an all-ones signature and verify them (they also need checking in the one-character count).

How well it filters depends on the query. On a 5,000-line sample of `bench/data/paths-2m.txt` (synthetic, mean 36 bytes) [model]:

| Query | Match | Pass signature | DP events per match | Dense cells per match |
|---|---|---|---|---|
| `e` | 98.1% | 98.1% | 3.8 | 21.2 |
| `sr` | 71.8% | 82.1% | 4.6 | 39.2 |
| `lin` | 38.1% | 59.2% | 5.1 | 62.0 |
| `test` | 29.1% | 79.2% | 10.0 | 109.2 |
| `linux` | 1.5% | 7.8% | 8.8 | 178.1 |
| `config` | 9.3% | 9.9% | 8.1 | 85.2 |
| `srcmain` | 3.7% | 32.8% | 11.9 | 215.4 |

Two conclusions: the signature helps most on selective queries and little on `test`, and the sparse DP visits 5-20x fewer cells than the dense one.

### (a) Selective queries: signature, masks, sparse DP

```
need = OR of bit(c) for c in pattern
for each item:
    if sig[item] & need != need: continue

    # masks: one per distinct pattern character, 64 bytes at a time
    for each distinct c:
        mask[c] = bitmask(is_letter(c) && fold ? (v | 0x20) == c : v == c) & valid

    # subsequence test; also yields the first legal column of each row
    from = ALL_ONES
    for i in 0..M:
        m = mask[pat[i]] & from
        if m == 0: reject
        row[i] = m
        from = ALL_ONES << (ctz(m) + 1)     # 0 when ctz(m) == 63

    count += 1
    if topk.full() and upper_bound(item) cannot beat topk.worst(): continue
    topk.offer(sparse_score(row), rank[item], index)
```

```
sparse_score:                       # event = (pos, h, run, fb); run=false means in a gap
    prev = [(j, 16 + 2*B(j), true, B(j)) for j in bits(row[0])]
    for i in 1..M:
        cur = [];  last = none
        for j in bits(row[i]):
            e = latest event in prev with e.pos < j        # two-pointer walk
            d = j - 1 - e.pos
            diag = d == 0 ? e.h : max(e.h - d - (e.run ? 2 : 0), 0)
            b = B(j);  fb = b
            if d == 0 and e.run and not (b >= 8 and b > e.fb):
                b = max(b, 4, e.fb);  fb = e.fb
            s1 = diag + 16 + b
            s2 = last ? last.h - (j - last.pos) - (last.run ? 2 : 0) : -inf
            last = s1 < s2 ? (j, s2, false, 0) : (j, s1, true, fb)
            cur.push(last)
        prev = cur
    return first maximum of prev
```

`B(j)` is a 7x7 table lookup on the classes of bytes `j-1` and `j`, computed only at events. The class at position 0 follows the scheme's initial class.

**Instructions.** NEON: `cmeq`, `orr`, `and`, `addp`, `fmov`, scalar `rbit`/`clz`. AVX2: `vpcmpeqb`, `vpor`, `vpmovmskb`, `tzcnt`, `blsr`. All are reachable from `std.simd` (`load`, `==`, `|`, `bitmask`) and Blood already lowers NEON masks with `addp` (`blood/compiler/llvm/simd/movemask.blood:5-10`).

### (b) Broad 1-2 character queries

Nearly everything matches, so counting and selecting should replace scoring.

**One ASCII character.**
- **Count:** the signature bit is exact for case-insensitive a-z and 0-9, so the match count is a linear scan of `sig` (16 MB for 2M items).
- **Score:** it can only be 16 + 2 x {0, 7, 8, 9, 10}. From the occurrence mask and class masks, take the first occurrence with bonus >= 8, else the best remaining one. No DP.
- **Select:** once K items hold the top score (36 in the default scheme), another item must be shorter than the current worst, or equal in length and earlier. Check `rank` first and skip the text entirely when it loses.

**Two characters.** Use the sparse kernel with M = 2: 4.6 events per match in the sample. Prune with the bounds below.

**Score upper bounds.** In the default scheme all three held on all 7,003 matching cases [model]:

```
U0 = 36 + 26*(M-1)                                   # needs nothing
U1 = U0 - 3   when the pattern is not a contiguous substring
U2 = 16*M + 2*b0 + (M-1)*max(4, bAll) - (contiguous ? 0 : 3)
     b0   = best bonus at any occurrence of pat[0]
     bAll = best bonus at any occurrence of any pattern character
```

U0 generalises to other schemes as `16*M + 2*bmax + (M-1)*bmax`. When a bound equals the current worst score, compare length and index before skipping.

The effect grows as typing continues. Once K results are contiguous and start at a good boundary, scattered matches can be counted without being scored. Contiguity comes from the existing masks: AND of `row[i] >> i`.

**What the UI must respect:** counts stay exact because the subsequence test always runs. Scrolling past K needs more scoring, so finish the full scores in the background, or rerun with a larger K. `--filter`, select-all and any full output need the unpruned path.

### Inter-sequence kernel (for broad queries with M >= 3)

Collect survivors of the masks and bounds, group by similar window length, transpose 16 or 32 windows, then:

```
state per row i: H[i], FB[i] (255 = not in a run), GAP[i], ACT[i]
for each column j:
    ch, B = folded byte and bonus of all lanes; lanes past their end use ch = 0
    for i in M-1 down to 1:                       # in place, so row i-1 is still column j-1
        eq = ch == pat[i]
        on = ACT[i] | (ACT[i-1] & eq)
        s2 = sat_sub(H[i], select(GAP[i], 1, 3))
        inherit = FB[i-1] != 255 & !(B >= 8 & B > FB[i-1])
        b  = select(inherit, max(B, 4, FB[i-1]), B)
        s1 = select(eq, H[i-1] + 16 + b, 0)
        lose = s1 < s2
        H[i]   = select(on, max(s1, s2), H[i])
        FB[i]  = select(on & eq & !lose, select(inherit, FB[i-1], B), 255)
        GAP[i] = on & lose;  ACT[i] = on
    row 0: H = eq ? 16 + 2*B : sat_sub(H, GAP ? 1 : 3);  FB = eq ? B : 255
           GAP = !eq;  ACT |= eq
    best = max(best, H[M-1] where ACT[M-1])
```

- **Width:** the default scheme's maximum is 244 at M = 9, so u8 is exact up to 9 characters. Longer patterns use the sparse kernel or u16 lanes.
- **Instructions:** NEON `cmeq`, `cmhi`, `uqsub`, `umax`, `bsl`, `tbl`, `zip1/zip2`. AVX2 `vpcmpeqb`, `vpsubusb`, `vpmaxub`, `vpblendvb`, `vpshufb`, `vpunpck*`.
- **Blood gaps:** I found no zip/interleave operation in `std/simd.blood`, so the transpose must be built from `swizzle`, `alignr` or `from_array`. `max` is written as compare plus select (`simd.blood:298`). Check the generated assembly for both.
- **Expected gain [est]:** about 70 cycles per item on NEON for M = 4 and 50 columns, before transposing, against perhaps 150-250 for the sparse kernel. That is at most 2-3x, and the transpose, bucketing and padding come out of it.

### (c) Long lines

1. If `len * M > 102400`, run a port of fzf's V1: forward to the first complete match, backward to tighten it, one linear score. Drive both scans from the masks. This matches fzf exactly.
2. Otherwise use the sparse kernel over consecutive 64-byte blocks. State between blocks is the event list, so nothing else changes.
3. Scan blocks lazily: stop at the first failing needle character, and find the last occurrence of the final character from the end, as fzf does.
4. If events exceed a set budget, switch to a dense scalar row. Never switch to a greedy score below fzf's cutoff.

### (d) Non-ASCII

fzf counts gaps in runes, so running on UTF-8 bytes changes scores. frizbee documents this effect for ASCII needles (`frizbee/README.md`, Limitations).

**ASCII pattern, non-ASCII item (the common case).** At ingestion, build `proj` with one byte per rune:
- ASCII runes map to themselves.
- A rune that folds to an ASCII letter with the same class maps to that letter (`é` to `e`, `É` to `E`).
- Any other rune maps to `0x80 | class`.
- Runes whose behaviour differs by case mode or whose class would change set the `irregular` flag and use the scalar path.

The same kernels then run on `proj` unchanged, with rune-accurate gaps and bonuses. `--literal` turns folding off, so it needs a projection built without it. This design is not modelled or tested.

**Non-ASCII pattern.** Decode to runes, build masks by comparing `u16` or `u32` lanes, and feed the same sparse DP. Skip the search when the pattern has a non-ASCII rune and the item is pure ASCII (`algo.go:434-437`). Query normalisation also matters: fzf tries the NFC form and then the NFD form (`pattern.go:180-190`, 458-460, 484-486).

### Positions

Run a direct port of fzf's phases 2-4 for the visible rows only, including `preferMatch` (`algo.go:920-955`). At about 50 rows the cost is irrelevant, so favour the plainest code. Assert in tests that its score equals the kernel's.

### Dispatch

```
query -> typo mode on?         -> typo kernel (section 5)
      -> M == 1, ASCII         -> signature count + class masks
      -> len*M > 102400        -> V1 port            (per item)
      -> irregular / non-ASCII pattern -> scalar rune path (per item)
      -> M <= 9, broad, lanes enabled  -> inter-sequence batches
      -> otherwise             -> masks + sparse DP
```

Decide "broad" from the pass rate of the first few chunks.

## 5. Typo tolerance

**Definition.** With budget `k`, an item matches if deleting at most `k` pattern characters leaves a subsequence. Deletion alone is enough:

| Mistake | Why deletion covers it |
|---|---|
| Extra character | Delete it |
| Wrong character | Delete it; the gap absorbs the real one |
| Swapped pair | Delete one of the two |
| Missing character | Already matches as a gap |

**Score** = best fzf score over the shortened patterns, minus a fixed penalty per deletion. This is simple to state and to test against a brute-force oracle.

**Cost when off: one branch per query.** The typo path is a separate function, so the normal loop has no extra parameter, state or test.

**When on:**
1. Run the normal search first. Exact results keep their exact fzf order.
2. Search for typos only among the rejected items, and list them below all exact results. Optionally start only when exact results do not fill the screen.
3. Prefilter: `popcount(need & ~sig) <= k`. This never loses a match, since one deletion removes at most one distinct character.
4. Confirm with `k + 1` parallel subsequence cursors over the same masks, as in frizbee (`prefilter/algo/ascii_typos.rs:17-112`).
5. Score with the sparse kernel for each shortened pattern. Rows before the deleted character are shared, so k = 1 costs roughly M/2 extra runs on survivors only [est].

**Limits:** k = 0 below 4 characters, 1 for 4-7, 2 from 8. A short pattern with a deletion matches almost everything. Do not copy fff's floor of 2 typos.

## 6. Risks

- **Compiler output.** Blood may keep bounds checks or miss `umax`, `uqsub` or `bsl` patterns. Inspect assembly before judging any kernel.
- **Corpus.** `paths-2m.txt` is synthetic, built from 66 words and 12 extensions, mean length 36. The event counts above will differ on real trees, logs and code. Add the Linux or Chromium path list and a long-line log before tuning.
- **Memory bandwidth.** On an 8 GB M2, several threads scanning short items may be limited by memory rather than the kernel. Measure single-thread and all-core results separately.
- **Moving target.** This fzf checkout already has short-query, work-sharing and Unicode improvements. Compare against this build only.
- **Hidden order dependence.** Top-K per thread is deterministic only if the comparison includes the input index.
- **Extended search.** Multi-term queries add scores and use exact, prefix and suffix scorers (`pattern.go:465-535`). Sum the bounds across terms, or disable pruning for those queries.

## 7. Experiments, in order

Record p50 and p95 over at least 20 runs, at 1 thread and all cores, for `e`, `sr`, `lin`, `test`, `linux`, `srcmain` and a no-match query.

| # | Experiment | Continue if | Kill if |
|---|---|---|---|
| 0 | **Oracle.** Scalar Blood port of V1, V2 and the short paths, checked against fzf's Go code: exhaustive short strings over one character per class (as in `fastpath_equiv_test.go`), plus random long ones | Zero differences in score, end position and highlights | Any unexplained difference stops kernel work |
| 1 | **Masks + sparse DP** against fzf's matcher, 1 thread | >= 2x on `lin`, `test`, `linux` | < 1.3x after an assembly check. Then profile load and reject cost before trying another DP |
| 2 | **Signature column** | >= 20% off total time on `linux` and `srcmain` | < 10% there, or any slowdown > 3% on `test`. Keep it only for one-character counts |
| 3 | **Top-K pruning** with U0, U1, then U2 | >= 30% of matches skip the DP on `test` with K = 200, and order is identical | U2 costs more than the DP it saves: keep U0 and U1 only |
| 4 | **One-character path** | Under 5 ms for 2M items on all cores | Slower than a byte scan with class masks: drop the signature count |
| 5 | **Inter-sequence u8** on survivors of 1-3, transpose included | >= 1.5x over sparse on `test` and `lin` | < 1.3x end to end, or a hand-built transpose above 25% of kernel time |
| 6 | **Projection column** on Latin, Cyrillic and CJK text | Exact against the oracle and >= 3x the scalar rune path | More than 1% of real non-ASCII items are irregular |
| 7 | **Typo kernel** | Normal search unchanged within noise; k = 1 under 3x normal time | Any measurable cost when off |

Do 0 to 3 first. If they succeed, the inter-sequence kernel may not be worth its complexity, because pruning removes the matches it would speed up.

## What was checked, and what was not

**Checked [model].** Scripts are not in the repository (`m.py`, `m2.py`). They compare score and end column only, for case-insensitive ASCII patterns of 2-9 characters, default scheme, forward direction, items up to 90 characters. Sparse and lane recurrences both had zero differences in 7,003 matching cases, and no bound was violated. The reference is my own port of the Go code, not the Go code itself; experiment 0 closes that gap.

**Not checked:**
- Any timing on this machine. Every cycle estimate is arithmetic.
- frizbee, nucleo, skim and fzf published timings.
- The one-character mask rule, V1 port, path and history schemes, backward scans, positions, projection column and typo design, by any test.
- Whether Blood emits the listed instructions.
- The Smith-Waterman review (PMC8419822), BitPAl and SWIPE papers in full: access was blocked, so I relied on abstracts or search summaries.

## External sources

- [Rognes 2011, inter-sequence SIMD (SWIPE)](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3120707/)
- [BitPAl, Loving et al. 2014](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC4221118/)
- [Hyyro, Mining bit-parallel LCS-length algorithms, 2017](https://trepo.tuni.fi/bitstream/10024/119236/2/mining_bit_parallel%20_LCS_length_algorithms_2017.pdf)
- [Review of parallel Smith-Waterman implementations](https://pmc.ncbi.nlm.nih.gov/articles/PMC8419822/)
- [frizbee](https://github.com/saghen/frizbee)
