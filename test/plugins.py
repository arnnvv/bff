#!/usr/bin/env python3
"""Real plugins with the finder behind them: fzf.vim in Vim, fzf-lua in Neovim and fzf-tab in zsh.
Every case runs with bff and with fzf as the `fzf` on PATH, and must give the same result and,
except in Vim, the same screen once settled.

    python3 test/plugins.py --plugins DIR [-k NAME] [-v]     DIR holds clones of the three

BFF and FZF name the programs, as in interactive.py; the fzf sources are in ref/fzf."""
import argparse, concurrent.futures, os, shutil, sys
import interactive as I
from interactive import ENTER, ESC, TAB, UP, ctrl

ROOT = I.HERE.parent
NVIM = shutil.which("nvim")
FILES = {"src/main.go": "package main\n\nfunc main() {\n\tneedle()\n}\n", "src/util.go": "package main\n\nfunc needle() {}\n",
         "doc/read me.md": "# Title\nsome needle text\n", "doc/it's.txt": "odd name\n", "test/app_test.rb": "puts 1\n"}
VIMRC = "set nocompatible hidden noswapfile viminfo= shortmess+=I rtp^={fzf},{P}/fzf.vim\nfiletype plugin on\nlet g:fzf_layout = {layout}\n"
LUARC = "vim.o.swapfile=false; vim.o.shadafile='NONE'; vim.o.hidden=true; vim.opt.shortmess:append('I'); vim.opt.rtp:prepend('{P}/fzf-lua')\n" \
        "require('fzf-lua').setup({{ winopts = {{ preview = {{ default = 'builtin' }} }}, files = {{ git_icons = false, file_icons = false }}, grep = {{ file_icons = false }} }})\n"
ZSHRC = "PS1='READY '\nautoload -U compinit; compinit -u -D\nsource {P}/fzf-tab/fzf-tab.plugin.zsh\nzstyle ':completion:*:descriptions' format '[%d]'\n"
ASK = ":call writefile([expand('%'), line('.'), getline('.'), len(getqflist())], $D.'/result')\r"

# editor, name, what to type first, the text that shows the list is ready, then the keys in the finder
CASES = [
    ("vim", "Files", ":Files\r", "app_test", ["util", ENTER]),
    ("vim", "Files odd name", ":Files\r", "app_test", ["it's", ENTER]),
    ("vim", "Files cancelled", ":Files\r", "app_test", ["util", ESC]),
    ("vim", "Files to quickfix", ":Files\r", "app_test", ["src", TAB, TAB, ENTER]),
    ("vim", "Files split", ":Files\r", "app_test", ["read", ctrl("x")]),
    ("vim", "BLines", ":e src/main.go\r:BLines\r", "needle", ["needle", ENTER]),
    ("vim", "Lines", ":e src/main.go\r:e src/util.go\r:Lines\r", "needle", ["func main", ENTER]),
    ("vim", "Buffers", ":e src/main.go\r:e src/util.go\r:Buffers\r", "main.go", ["main", ENTER]),
    ("vim", "Commands", ":Commands\r", "Buffers", ["^BLines", ESC]),
    ("vim", "Helptags", ":Helptags\r", "$", ["'fzf-vim-command", ESC]),
    ("vim", "fzf#run in a split", ":call fzf#run({'source': 'seq 100', 'sink': 'e', 'down': '40%'})\r", "100", ["42", ENTER]),
    ("nvim", "files", ":FzfLua files\r", "app_test", ["util", ENTER]),
    ("nvim", "files odd name", ":FzfLua files\r", "app_test", ["read", ENTER]),
    ("nvim", "files cancelled", ":FzfLua files\r", "app_test", ["util", ESC]),
    ("nvim", "files to quickfix", ":FzfLua files\r", "app_test", ["src", TAB, TAB, ENTER]),
    ("nvim", "grep_project", ":FzfLua grep_project\r", "needle", ["needle text", ENTER]),
    ("nvim", "live_grep", ":FzfLua live_grep\r", "Grep", ["some need", 0.8, ENTER]),
    ("nvim", "blines", ":e src/main.go\r:FzfLua blines\r", "needle", ["needle", ENTER]),
    ("nvim", "buffers", ":e src/main.go\r:e src/util.go\r:FzfLua buffers\r", "main.go", ["main", ENTER]),
    ("nvim", "builtin", ":FzfLua builtin\r", "buffers", ["'live_grep_glob", ESC]),
    ("nvim", "command_history", ":echo 1234\r:FzfLua command_history\r", "1234", [ESC]),
    ("zsh", "file", "cat src/" + "\t", "util.go", ["util", ENTER]),
    ("zsh", "cd", "cd " + "\t", "doc", ["test", ENTER]),
    ("zsh", "two files", "cat src/" + "\t", "util.go", [b"\x00", b"\x00", ENTER]),
    ("zsh", "options", "sort -" + "\t", "-", [ESC]),
    ("zsh", "cancelled", "cat src/" + "\t", "util.go", ["util", ESC]),
]


def run(case, tool, plugins):
    editor, name, open_, ready, keys = case
    names = dict(P=plugins, fzf=ROOT / "ref/fzf", layout="{'down': '60%'}" if "split" in name else "{'window': {'width': 0.95, 'height': 0.9}}")
    command = {"vim": "/usr/bin/vim -u $D/rc", "nvim": f"{NVIM} -u $D/rc.lua", "zsh": "ZDOTDIR=$D/home exec zsh -i"}[editor]
    # Paths on the screen must be equally long for both tools.
    s = I.Term("while [ ! -e $D/go ]; do sleep 0.02; done; mkdir -p $D/w; cd $D/w; (" + command + ") </dev/tty >/dev/tty 2>/dev/null", tool, rows=30, cols=100,
               env=dict(FZF_DEFAULT_COMMAND="find . -type f | sort", XDG_CONFIG_HOME="/nonexistent", SHELL="/bin/bash" if editor != "zsh" else "/bin/zsh"))
    try:
        for f, text in FILES.items(): p = s.path("w") / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
        s.path("rc").write_text(VIMRC.format(**names)); s.path("rc.lua").write_text(LUARC.format(**names)); (s.path("home") / ".zshrc").write_text(ZSHRC.format(**names))
        s.path("go").write_text("")
        s.settle(0.5, 10, 0.8)
        for part in open_.replace("\t", "\r\t").split("\r") if editor != "zsh" else [open_]:
            if part: s.key(part + ("\r" if editor != "zsh" else "")); s.settle(0.25)
        shown = s.see(ready, 8); s.settle(0.4); screens = [s.rows()]
        for k in keys:
            if isinstance(k, float): s.pump(k)
            else: s.key(k); s.settle(0.4)
            screens.append(s.rows())
        if editor == "zsh":
            s.key("\x01echo \x05 >$D/result\r"); s.pump(3, lambda: s.read("result")); s.settle()
        else:
            s.key(b"\x1b"); s.settle(); s.key(ASK); s.pump(3, lambda: s.read("result"))
        result = (s.read("result") or b"NOTHING").decode()
        clean = lambda t: t.replace(os.path.realpath(s.dir), "$D").replace(s.dir, "$D").replace(os.path.basename(s.dir), "$D")
        return dict(shown=shown, result=clean(result), screens=[[clean(l) for l in rows] for rows in screens])
    finally: s.end()


def main():
    a = argparse.ArgumentParser(); a.add_argument("--plugins", required=True); a.add_argument("-k", default=""); a.add_argument("-v", action="store_true")
    a.add_argument("-j", type=int, default=2); a = a.parse_args()
    cases = [c for c in CASES if (" " + " ".join(c[:2])).find(a.k) >= 0 and (c[0] != "nvim" or NVIM)]; bad = 0
    with concurrent.futures.ThreadPoolExecutor(a.j) as pool:
        both = [(c, pool.submit(run, c, I.BFF, os.path.abspath(a.plugins)), pool.submit(run, c, I.FZF, os.path.abspath(a.plugins))) for c in cases]
        for c, b, f in both:
            b, f = b.result(), f.result(); why = []
            if not f["shown"]: why.append("the list never showed with fzf: the case tests nothing")
            if b["shown"] != f["shown"]: why.append("list shown: bff %s, fzf %s" % (b["shown"], f["shown"]))
            if b["result"] != f["result"]: why.append("result: bff %r, fzf %r" % (b["result"], f["result"]))
            # Vim's own terminal breaks wide characters at read boundaries, with either tool: only results count there.
            for i, (x, y) in enumerate([] if c[0] == "vim" else zip(b["screens"], f["screens"])):
                rows = [n for n in range(len(x)) if x[n] != y[n]]
                if rows: why.append(f"screen {i}: {len(rows)} rows differ" + "".join(f"\n    bff {x[n]}\n    fzf {y[n]}" for n in rows[: 30 if a.v else 2])); break
            bad += bool(why); print(("FAIL " if why else "ok   ") + " ".join(c[:2]) + ("" if why else "   -> " + repr(b["result"])), *why, sep="\n  " if why else "", flush=True)
    print(f"{len(cases) - bad} of {len(cases)} the same"); return bad > 0


if __name__ == "__main__": sys.exit(main())
