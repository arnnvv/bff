"""How to run and read each picker: command line, prompt, counter, item rows, quit key, and the
independent source of the right match count. Used by latency.py --tool and score.py.

count_from:  "own"   the tool's own filter mode on the same input
             "fzf"   fzf --filter; valid because this tool matches plain lower-case ASCII queries as
                     subsequences too (checked: settled counts are equal, or the run fails)
             None    the tool shows no counter; score.py compares with a recorded reference screen
Every accepted screen must also have only item rows that contain the query as a subsequence."""
import hashlib, json, os, re, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
R = HERE + "/rivals/"
NUM = r"([\d,]+)"


class Tool:
    def __init__(self, name, argv, filt=None, count_from="own", prompt="> ", prompt_re=None, counter=NUM + "/" + NUM,
                 counter_row=None, items=(0, -2), quit=b"\x03", waits_for_eof=False, version=None):
        self.name, self.argv, self.filt, self.count_from = name, argv, filt, count_from
        self.prompt, self.prompt_re, self.counter = prompt, prompt_re, re.compile(counter)
        self.counter_row, self.item_rows, self.quit = counter_row, items, quit
        self.waits_for_eof = waits_for_eof       # shows nothing until its input ends

    def shows(self, s, q):
        """The query row shows exactly q. The rest of the row may hold a counter after two spaces."""
        for l in s.text():
            l = l.strip("│ ") if self.prompt_re == "box" else l
            if l == (self.prompt + q).rstrip(): return True
            if l.startswith(self.prompt + q) and (self.prompt_re and re.match(r"  +\S", l[len(self.prompt + q):])): return True
            if not q and self.prompt_re and re.match(re.escape(self.prompt.rstrip()) + r"  +\S", l): return True
            if self.name == "gum" and not q and l == "> Filter...": return True
        return False

    def counts(self, s):
        """(matched, total) on screen; total is None if the tool doesn't show it."""
        rows = s.text()
        if self.counter_row is not None: rows = [rows[self.counter_row]] if len(rows) > abs(self.counter_row) else []
        for l in rows:
            m = self.counter.search(l)
            if m:
                g = [int(x.replace(",", "")) for x in m.groups()]
                return g[0], (g[1] if len(g) > 1 else None)

    def rows_ok(self, s, q):
        """False if a visible, uncut item row does not contain q as a subsequence (a stale list)."""
        if not q: return True
        rows = s.text()
        for l in rows[self.item_rows[0]:len(rows) + self.item_rows[1] if self.item_rows[1] < 0 else None]:
            if not re.search(r"\w", l) or "…" in l or ".." in l or len(l.rstrip("│▐ ")) > s.cols - 6: continue
            it = iter(l.lower())
            if not all(c in it for c in q.lower()): return False
        return True


BFF = os.environ.get("BFF", HERE + "/bin/bff")
ALL = [
    Tool("fzf", ["fzf"], ["fzf", "--filter"], counter_row=-2),
    Tool("bff", [BFF], [BFF, "--filter"], counter_row=-2),
    Tool("sk", [R + "skim/skim-aarch64-apple-darwin/sk"], [R + "skim/skim-aarch64-apple-darwin/sk", "--filter"], counter_row=-2),
    Tool("tv", [R + "tv/tv-0.15.9-aarch64-apple-darwin/tv"], None, "fzf", prompt_re="box",
         counter=r"\d+ / " + NUM, counter_row=1, items=(4, -2)),
    Tool("zf", [R + "zf/zf-0.10.2-aarch64-macos", "--height", "39"], [R + "zf/zf-0.10.2-aarch64-macos", "-f"],
         prompt_re="tail", counter_row=0, items=(1, 0), waits_for_eof=True),
    Tool("fzy", [R + "fzy/fzy", "-i", "-l", "37"], [R + "fzy/fzy", "-e"], counter=r"^\[" + NUM + "/" + NUM + r"\]",
         counter_row=1, items=(2, 0), waits_for_eof=True),
    Tool("peco", [R + "peco/peco", "--initial-filter", "Fuzzy"], None, "fzf", prompt="QUERY> ", prompt_re="tail",
         counter=r"\[" + NUM + r" \(", counter_row=0, items=(1, -1)),
    Tool("gum", [R + "gum/gum_2.0.2_Darwin_arm64/gum", "filter"], None, None, prompt_re=None, items=(1, -3), waits_for_eof=True),
]
# filter mode only
ALL += [Tool("sk-frizbee", None, [R + "skim/skim-aarch64-apple-darwin/sk", "--algo", "frizbee", "--no-typos", "--filter"]),
        Tool("bfzf", None, [HERE + "/bin/bfzf-head", "-f"])]
TOOLS = {t.name: t for t in ALL}


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("FZF_", "BFF_", "SKIM_", "GUM_", "TELEVISION_"))}


def count_lines(path):
    n, last = 0, b"\n"
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): n += b.count(b"\n"); last = b[-1:]
    return n + (last != b"\n")


def expected(tool, path, queries):
    """{query: match count}, from the tool's own filter mode or fzf's; cached in data/oracle.json."""
    if tool.count_from is None: return {}
    argv = tool.filt if tool.count_from == "own" else TOOLS["fzf"].filt
    st, cache = os.stat(path), HERE + "/data/oracle.json"
    try: known = json.load(open(cache))
    except (OSError, ValueError): known = {}
    exe = subprocess.run(["which", argv[0]], stdout=subprocess.PIPE).stdout.decode().strip() or argv[0]
    out, new = {}, False
    for q in queries:
        if q == "": out[q] = count_lines(path) if "" not in out else out[q]; continue
        k = hashlib.sha1(repr((os.path.basename(path), st.st_size, os.stat(exe).st_mtime, argv, q)).encode()).hexdigest()[:16]
        if k not in known:
            with open(path, "rb") as f:
                r = subprocess.run(argv + [q], stdin=f, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env())
            if r.returncode not in (0, 1): raise SystemExit("oracle failed: %r %r" % (argv, r.returncode))
            known[k] = r.stdout.count(b"\n"); new = True
        out[q] = known[k]
    if new: json.dump(known, open(cache, "w"))
    return out
