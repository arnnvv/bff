#!/usr/bin/env python3
"""Compares `bff --filter` with the real fzf on random input: output bytes, order and exit status.

    python3 test/differential.py                  seeds 0 to 499
    python3 test/differential.py --seeds 500:2000 2000 seeds from 500
    python3 test/differential.py --group long     only one kind of input
    python3 test/differential.py --unicode 0/6    every character, instead of seeds; first of 6 parts

Exit status: 0 no unexplained difference, 1 a difference or a feature that was never tested, 2 fzf or bff missing.
A difference may only be ignored by a rule in allowed.json. Put shrunk failures in regressions.json.
"""

import argparse
import collections
import concurrent.futures
import dataclasses
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import typing
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
FZF_VERSION = "0.77"
ENVIRONMENT = {k: v for k, v in os.environ.items() if not k.startswith("FZF_")}
# Extra arguments for bff, set by --threads.
BFF_ONLY = []
# fzf's fuzzy matcher becomes greedy above this many characters times pattern characters.
GREEDY_ABOVE = 102400

ALPHABETS = {
    "ascii": list("abcABC01/_-. ,:"),
    "case": list("aAbBßİıſKσςΣǅⅧⅷⒶ"),
    "accent": ["a", "á", "à", "â", "e", "é", "è", "ö", "ø", "n\u0303", "ñ", "c\u0327", "ü", "u\u0308", "\u0323", "\u212b", "ắ", "Ệ", "ợ"],
    "wide": list("가각ㄱ\u1100\u1161\u11a8漢字ＡａБб"),
    "space": list("a b\u00a0\u3000\tc\r\v\u2028\u0085"),
    "path": ["src", "/", "lib", ".", "_", "main", "App", "test", "-", "\\", "2", "go", "js"],
    "invalid": [b"a", b"B", b"\xff", b"\xc3", b"\xc3\xa9", b"\xe2\x82", b"\xed\xa0\x80", b"\xf0\x9f\x98\x80", b"/", b" ", b"\0", b"\r"],
}
GROUPS = list(ALPHABETS) + ["long", "error"]

DELIMITERS = [",", ":", "/", " ", "a", "\\t", "/a", "가", "", "(", "[", "[/:.]", "[ab]+", "\\s+", "a|ab", "x*", "^a", "a$", ".", "..", "[^a]", "(?=a)", "\\W", "\\pL", "a++"]
RANGES = ["1", "2", "-1", "-2", "2..", "..2", "..-2", "-2..", "1..2", "2..-1", "..", "9"]
TEMPLATES = ["{1}", "{2}-{1}", "{n}:{..}", "x{-1} {0}{2..}", "{1} "]
TIEBREAKS = ["length", "chunk", "pathname", "begin", "end"]
ERRORS = [
    ("--nth=0",), ("--nth=a",), ("--nth=1..0",), ("--nth=-1..1",), ("--nth=",), ("--nth",), ("-n1,,2",), ("--with-nth=x",), ("--with-nth=0",), ("--with-nth=",),
    ("--tiebreak=foo",), ("--tiebreak=index,length",), ("--tiebreak=end,end",), ("--tiebreak=length,chunk,begin,end",), ("--tiebreak=",),
    ("--scheme=x",), ("--algo=v3",), ("--tail=0",), ("--tail=x",), ("--tail",), ("--sort=x",), ("--no-such-option",), ("--tac=1",), ("word",),
]


class Option(typing.NamedTuple):
    name: str
    value: str = ""
    arguments: tuple = ()  # If spelled in another way than `--name value`.

    def spelled(self):
        return self.arguments or ((self.name, self.value) if self.value else (self.name,))


@dataclasses.dataclass
class Case:
    records: list
    query: bytes
    options: list  # Of Option.
    features: set
    final_separator: bool = True

    def has(self, name):
        return any(option.name == name for option in self.options)

    def stdin(self):
        separator = b"\0" if self.has("--read0") else b"\n"
        return separator.join(self.records) + (separator if self.final_separator else b"")

    def arguments(self):
        return [os.fsencode(a) for option in self.options for a in option.spelled()] + [b"--filter", self.query]


def to_bytes(piece):
    return piece if isinstance(piece, bytes) else piece.encode()


def random_term(r, pieces, features):
    """A term whose letters come from a line, usually in order so that it matches."""
    pieces = [p for p in pieces if to_bytes(p) not in (b" ", b"\0")]
    if not pieces or r.random() < 0.1:
        text = b"zq"
    elif r.random() < 0.3:
        text = b"".join(to_bytes(r.choice(pieces)) for _ in range(r.randint(1, 4)))
    elif r.random() < 0.4:
        start = r.randrange(len(pieces))
        text = b"".join(map(to_bytes, pieces[start : start + r.randint(1, 5)]))
    else:
        at = sorted(r.sample(range(len(pieces)), min(len(pieces), r.randint(1, 5))))
        text = b"".join(to_bytes(pieces[i]) for i in at)
    prefix = r.choice(["", "", "", "'", "^", "!", "!^", "!'"])
    suffix = r.choice(["", "", "", "$", "'"])
    features.update(f"operator {name}" for name in (prefix, suffix and "x" + suffix) if name)
    if r.random() < 0.05:
        features.add("operator \\ ")
        text += b"\\ " + text
    return prefix.encode() + text + suffix.encode()


def random_query(r, line, features):
    if r.random() < 0.03:
        return b""
    if r.random() < 0.05:
        soup = ["|", "!", "'", "^", "$", "\\ ", " ", "''", "a", "\t", "\\"]
        return "".join(r.choice(soup) for _ in range(r.randint(1, 8))).encode()
    query = random_term(r, line, features)
    for _ in range(r.choice([0, 0, 1, 2])):
        joiner = r.choice([b" ", b" ", b"  ", b" | "])
        features.add("operator |" if b"|" in joiner else "operator and")
        query += joiner + random_term(r, line, features)
    return query


def random_options(r, alphabet):
    options = []

    def maybe(probability, *names):
        if r.random() < probability:
            options.append(Option(r.choice(names)))

    def maybe_value(probability, name, values, short=None):
        if r.random() < probability:
            value = r.choice(values)
            spellings = [(name, value), (f"{name}={value}",)]
            if short and value:
                spellings += [(short, value), (short + value,)]
            options.append(Option(name, value, r.choice(spellings)))

    maybe(0.2, "--exact", "-e")
    maybe(0.15, "--no-extended", "+x")
    maybe(0.3, "-i", "+i", "--smart-case")
    maybe(0.15, "--literal")
    maybe_value(0.15, "--algo", ["v1", "v2"])
    maybe_value(0.4, "--scheme", ["default", "path", "history"])
    names = r.sample(TIEBREAKS, r.randint(0, 3))
    if not names or len(names) < 3 and r.random() < 0.3:
        names.append("index")
    maybe_value(0.5, "--tiebreak", [",".join(names)])
    maybe(0.1, "--no-sort", "+s")
    maybe_value(0.05, "--sort", ["0", "1", "1000"])
    maybe(0.15, "--tac")
    maybe_value(0.1, "--tail", ["1", "7", "40", "5000"])
    maybe(0.1, "--read0")
    maybe(0.1, "--print0")
    maybe(0.1, "--print-query")
    maybe_value(0.35, "--delimiter", [d for d in alphabet if isinstance(d, str)] + DELIMITERS, "-d")
    maybe_value(0.3, "--nth", [",".join(r.sample(RANGES, r.randint(1, 2)))], "-n")
    maybe_value(0.15, "--with-nth", RANGES + TEMPLATES + ["2,1", "3..,1"])
    r.shuffle(options)
    return options


def features_of(options):
    """Names each option, and each choice of those with a few choices."""
    for name, value, _ in options:
        yield f"option {name}"
        if name in ("--scheme", "--tiebreak", "--algo"):
            yield from (f"option {name} {v}" for v in value.split(","))


def random_line(r, alphabet, length):
    return [r.choice(alphabet) for _ in range(length)]


def random_long_case(r):
    """A few lines with lengths around the point where fuzzy matching becomes greedy, or beyond 16 bits."""
    features = {"input long"}
    wide = r.random() < 0.3
    alphabet = r.choice([list("ab/_ "), list("abcdefgh/ ."), list("aaaaaaaaaab"), ["x"] * 60 + ["a", "b", "/"]])
    if wide:
        alphabet = alphabet + ["é", "漢"]
    letters = [c for c in alphabet if c != " "]
    m = r.choice([1, 2, 3, 5, 10])
    query = "".join(r.choice(letters) for _ in range(m))
    lengths = [GREEDY_ABOVE // m + r.choice([-1, 0, 1, 2]) for _ in range(2)]
    lengths += r.sample([10, 300, 9000, 65534, 65536, 70000, 131072], 3)
    if m > 1 and any(n * m > GREEDY_ABOVE for n in lengths):
        features.add("input greedy")
    records = []
    for n in lengths:
        indent = r.choice([0, 0, 3])
        records.append((" " * indent + "".join(r.choice(alphabet) for _ in range(n - indent))).encode())
    if r.random() < 0.2:
        query += "Q"
    if r.random() < 0.2:
        query = r.choice(["'", "!", "^", "a "]) + query
    options = [o for o in random_options(r, alphabet) if o.name not in ("--delimiter", "--with-nth")]
    return Case(records, query.encode(), options, features)


def random_error_case(r):
    return Case([b"a"], b"a", random_options(r, ["a"]) + [Option("error", arguments=r.choice(ERRORS))], {"input error"})


def random_case(seed, group=None):
    r = random.Random(seed)
    group = group or r.choice(GROUPS)
    if group == "error":
        return random_error_case(r)
    if group == "long":
        case = random_long_case(r)
    else:
        alphabet = ALPHABETS[group]
        lines = [random_line(r, alphabet, r.choice([0, 1, 5, 20, 60])) for _ in range(r.choice([1, 50, 300, 1500]))]
        features = {f"input {group}"}
        query = random_query(r, r.choice(lines), features).replace(b"\0", b"")
        records = [b"".join(map(to_bytes, line)) for line in lines]
        case = Case(records, query, random_options(r, alphabet), features, r.random() < 0.9)
    case.features.update(features_of(case.options))
    return case


def run(tool, stdin, arguments):
    done = subprocess.run([tool, *arguments], input=stdin, env=ENVIRONMENT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    return done.returncode, done.stdout


def as_go_text(output):
    """Every byte outside a valid UTF-8 sequence becomes a U+FFFD of its own."""
    return re.sub("[\udc80-\udcff]", "\ufffd", output.decode(errors="surrogateescape")).encode()


def difference(tools, case):
    """The kind of difference, if any, and fzf's exit status."""
    fzf = run(tools[0], case.stdin(), case.arguments())
    bff = run(tools[1], case.stdin(), case.arguments() + BFF_ONLY)
    if fzf == bff:
        return None, fzf[0]
    separator = b"\0" if case.has("--print0") else b"\n"
    # Both print the query as it was given.
    skip = len(case.query + separator) if case.has("--print-query") else 0
    if fzf[0] == bff[0] and fzf[1] == bff[1][:skip] + as_go_text(bff[1][skip:]):
        return "invalid bytes kept", fzf[0]
    if fzf[0] != bff[0]:
        return f"exit status {fzf[0]} and {bff[0]}", fzf[0]
    same_lines = sorted(fzf[1].split(separator)) == sorted(bff[1].split(separator))
    return "order" if same_lines else "lines", fzf[0]


def shorter(items):
    """Copies of a sequence with a part left out, largest parts first."""
    size = len(items)
    while size:
        for start in range(0, len(items), size):
            yield items[:start] + items[start + size :]
        size //= 2


def smaller_cases(case):
    for field in ("options", "records", "query"):
        for value in shorter(getattr(case, field)):
            yield dataclasses.replace(case, **{field: value})
    for i, record in enumerate(case.records):
        for value in shorter(record):
            yield dataclasses.replace(case, records=case.records[:i] + [value] + case.records[i + 1 :])


def shrink(tools, case, attempts=1500):
    kind = difference(tools, case)[0]
    smaller = smaller_cases(case)
    while attempts:
        attempts -= 1
        candidate = next(smaller, None)
        if candidate is None:
            break
        if difference(tools, candidate)[0] == kind:
            case = candidate
            smaller = smaller_cases(case)
    return case


def allowed_rule(rules, case, kind):
    """A rule applies to one kind of difference, or if its pattern is found in the arguments, joined by NUL."""
    arguments = b"\0".join(case.arguments()).decode(errors="surrogateescape")
    return next((rule["id"] for rule in rules if (rule["kind"] == kind if "kind" in rule else re.search(rule["arguments"], arguments))), None)


def describe(case, tools):
    print("  arguments:", *(repr(a) for a in case.arguments()))
    stdin = case.stdin()
    print("  input:    ", stdin if len(stdin) < 600 else f"{stdin[:300]} ... {len(stdin)} bytes")
    for tool in tools:
        status, output = run(tool, stdin, case.arguments())
        print(f"  {pathlib.Path(tool).name:4}", status, output[:600])


def regressions():
    for entry in json.loads((HERE / "regressions.json").read_text()):
        records = [record.encode("latin-1") for record in entry["records"]]
        yield entry["name"], Case(records, entry["query"].encode("latin-1"), [Option("", arguments=tuple(o)) for o in entry["options"]], set())


def unicode_cases():
    """Class, case, accent and spellings of every character that has any."""
    scalars = [c for c in range(1, 0x110000) if not 0xD800 <= c <= 0xDFFF and c != 10]
    # The bonus of a letter or digit depends on the class of the character before it.
    for follower in "xX1":
        records = [(chr(c) + follower).encode() for c in scalars]
        for scheme in ("default", "path", "history"):
            yield Case(records, b"'" + follower.encode(), [Option("--scheme", scheme)], set())
    records = [chr(c).encode() for c in scalars]
    for letter in range(33, 127):
        if chr(letter) not in "!'^$|":
            yield Case(records, bytes([letter]), [], set())

    # Python's tables may be older than fzf's, so take all of the newest blocks with case.
    special = [c for c in scalars if chr(c).lower() != chr(c) or chr(c).upper() != chr(c) or unicodedata.normalize("NFD", chr(c)) != chr(c)]
    special += [*range(0x16EA0, 0x16EE0), *range(0xA7CB, 0xA7F8), 0x1C89, 0x1C8A]
    special = [c for c in special if not 0xAC00 <= c <= 0xD7A3] + [0xAC00, 0xAC01, 0xD7A3]
    records = []
    for c in map(chr, special):
        records += {"a" + c, c + "X", unicodedata.normalize("NFD", c), unicodedata.normalize("NFC", c)}
    records = [record.encode() for record in records]
    for c in map(chr, special):
        for text in {c, unicodedata.normalize("NFD", c)}:
            for options in ([], [Option("--algo", "v1"), Option("-i")]):
                yield Case(records, text.encode(), options, set())


def check_unicode(tools, part, parts):
    failures = 0
    cases = [case for i, case in enumerate(unicode_cases()) if i % parts == part]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for case, (kind, _) in zip(cases, pool.map(lambda case: difference(tools, case), cases)):
            if kind:
                failures += 1
                print("DIFFERENT", kind, *case.arguments())
    print(f"characters, part {part}/{parts}: {len(cases)} queries, {failures} differences")
    return failures


def uncovered(counts):
    """Features not seen with both a match and a miss. An error can only be an error."""
    for feature, statuses in sorted(counts.items()):
        wanted = [2] if feature == "input error" else [0, 1]
        for status in wanted:
            if not statuses[status]:
                yield f"{feature}: never exit status {status}"


def expected_features(group):
    features = {f"input {g}" for g in ([group] if group else GROUPS)}
    if not group:
        features |= {"input greedy"}
        features |= {f"operator {o}" for o in ("'", "^", "!", "!^", "!'", "x$", "x'", "\\ ", "|", "and")}
        features |= {f"option --tiebreak {t}" for t in TIEBREAKS + ["index"]}
        features |= {f"option --scheme {s}" for s in ("default", "path", "history")}
        features |= {f"option {o}" for o in "--exact --no-extended -i +i --literal --algo --no-sort --sort --tac --tail --read0 --print0 --print-query --delimiter --nth --with-nth".split()}
    return features


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bff", default=str(HERE / "bin/bff"))
    parser.add_argument("--fzf", default="fzf")
    parser.add_argument("--seeds", default="0:500", help="FIRST:COUNT")
    parser.add_argument("--group", choices=GROUPS)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--threads", type=int, help="search threads of bff")
    parser.add_argument("--unicode", metavar="PART/PARTS")
    options = parser.parse_args()
    if options.threads:
        BFF_ONLY.append(f"--threads={options.threads}".encode())

    tools = [shutil.which(options.fzf), shutil.which(options.bff)]
    if None in tools:
        print("SKIP: fzf or bff not found")
        return 2
    version = subprocess.run([tools[0], "--version"], stdout=subprocess.PIPE, text=True).stdout.strip()
    if not version.startswith(FZF_VERSION):
        print(f"SKIP: need fzf {FZF_VERSION}, found {version}")
        return 2
    if options.unicode:
        return 1 if check_unicode(tools, *map(int, options.unicode.split("/"))) else 0

    failures = 0
    for name, case in regressions():
        if difference(tools, case)[0]:
            failures += 1
            print("DIFFERENT regression", name)
            describe(case, tools)

    rules = json.loads((HERE / "allowed.json").read_text())
    counts = {feature: collections.Counter() for feature in expected_features(options.group)}
    ignored = collections.Counter()
    first, count = map(int, options.seeds.split(":"))

    def check(seed):
        case = random_case(seed, options.group)
        return seed, case, difference(tools, case)

    with concurrent.futures.ThreadPoolExecutor(options.jobs) as pool:
        for seed, case, (kind, status) in pool.map(check, range(first, first + count)):
            for feature in case.features:
                counts.setdefault(feature, collections.Counter())[status] += 1
            if not kind:
                continue
            if rule := allowed_rule(rules, case, kind):
                ignored[rule] += 1
                continue
            failures += 1
            print(f"DIFFERENT seed {seed}: {kind}")
            if failures <= 5:
                describe(shrink(tools, case), tools)

    gaps = list(uncovered(counts))
    for gap in gaps:
        print("NOT COVERED", gap)
    for rule, times in ignored.items():
        print(f"allowed {times} times: {rule}")
    print(f"{count} seeds from {first}, fzf {version}: {failures} unexplained differences, {len(gaps)} coverage gaps")
    return 1 if failures or gaps else 0


if __name__ == "__main__":
    sys.exit(main())
