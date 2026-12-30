# 08. The reference matcher

Step 1 of `DESIGN.md`: fzf 0.77's query parser, scorer and ranking in plain Blood, with `bff --filter` on top. It is written to be checked, not to be fast. Later kernels must return exactly what it returns.

## What exists

| Path | Contents |
|---|---|
| `src/query` | `bff.query`: search syntax to groups of terms |
| `src/match` | `bff.match`: `line` (classes, bonuses), `find` (the match functions), `rank` (sort key) |
| `src/fields` | `bff.fields`: `--delimiter`, `--nth`, `--with-nth` |
| `src/text` | `bff.text`: decoding, character classes, lower case, accents, NFC and NFD. `tables.blood` is generated |
| `src/cli`, `src/filter`, `src/main.blood` | Options, `--filter`, exit codes 0, 1 and 2 |
| `src/tests` | 35 Blood tests, with the tables of fzf's `algo_test.go`, `tokenizer_test.go` and term parsing |
| `test/differential.py` | Random comparison with the real fzf |
| `test/allowed.json` | Differences that are allowed, each with an id and a reason |
| `test/regressions.json` | Shrunk failures, run every time |
| `test/gen_tables` | Go program that writes `src/text/tables.blood` |

## How to run it

```sh
cd src
blood check && blood lint && blood test
blood build -o ../test/bin/bff
cd ..
python3 test/differential.py                   # seeds 0 to 499
python3 test/differential.py --seeds 500:2000
python3 test/differential.py --group long
python3 test/differential.py --unicode 0/6     # every character; parts 0 to 5
```

A run fails on any unexplained difference, and also if an alphabet, operator or option was not seen with both a match and a miss. Wrong option values only need exit status 2, because messages may differ.

## Supported options

`-f -x -e -i` and their opposites, `--extended-exact --smart-case --literal --algo --scheme --tiebreak -d -n --with-nth -s --tac --tail --read0 --print0 --print-query --sync`, and their `--no-` forms. Anything else exits 2 with a message. In particular `--ansi`, `--accept-nth` and `--header-lines` are missing, and `FZF_DEFAULT_OPTS` is ignored without a message.

## What the earlier research got wrong or missed

1. **Accent table.** The Python spec in `01` reads only the `0x...` rows of `normalize.go`. Another 60 rows, all Vietnamese letters, are written as characters (`'ắ': 'a'`). Copy the spec's loader and `a` won't match `ắ`.
2. **Invalid UTF-8 is not passed through.** `07` says it is. fzf prints U+FFFD for each invalid byte, unless `--with-nth` is given, which keeps the original line.
3. **`--nth ..` is dropped** when it is the only range, or with `+x`. It matters: a field starts after the indent, so the first letter would get another bonus.
4. **Match positions are clipped to 65535** before the `chunk` and `pathname` tiebreaks, except for a query of one fuzzy term without `--nth`, which takes a shortcut. `ab` and `'ab` therefore rank long lines differently.
5. **The V2 case quirk is wider than title case.** V2 lowercases only `Lu`, so `Ⅷ` and `Ⓐ` don't fold either.
6. **The V1 fallback uses the length of the field** when `--nth` is given, not of the whole line.
7. **More than 30 marks in a row** make Go's normalizer insert U+034F, so fzf then treats the query as neither NFC nor NFD.
8. **Two Unicode versions.** The Homebrew binary classifies with Unicode 17 (Go 1.27.5) and normalizes with 15 (x/text 0.28.0). An fzf built with another Go can differ, so regenerate the tables when the pinned version changes.
9. In a delimiter expression, `\s` excludes the vertical tab.

## Limits

- One allowed difference, `go-regex-dialect`: Go's and Blood's regex packages disagree on rare delimiter syntax. The exact patterns are in `test/allowed.json`. A probe of about 80 expressions found no other difference.
- fzf's own `test/test_filter.rb` passes 21 of 28 tests. The other 7 use the missing options `--header-lines`, `--accept-nth`, `--ansi` and `--no-ansi`.
- A run with `--group` and few seeds can report a coverage gap by chance. Only a run over all groups is the gate.
- Only fzf 0.77.0 from Homebrew on arm64 macOS was compared.
