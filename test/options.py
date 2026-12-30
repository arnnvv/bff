#!/usr/bin/env python3
"""Compares how bff and the real fzf read a command line: exit status, error text and filter output.

    python3 test/options.py [--bff PATH] [--fzf PATH] [--random N] [--verbose]

Every case runs both programs with `--filter` on a small input. Exit status 1 if any case differs.
Options that bff refuses on purpose (`bff --compat`) are not among the cases.
"""

import argparse
import concurrent.futures
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
FZF_SOURCE = HERE.parent / "ref/fzf"

SWITCHES = """
-x --extended +x --no-extended -e --exact +e --no-exact --extended-exact --literal --no-literal --smart-case
-i --ignore-case +i --no-ignore-case --no-expect --enabled --no-phony --disabled --phony --no-input --no-id-nth
+s --no-sort --raw --no-raw --track --no-track --tac --no-tac --no-tail +m --no-multi --ansi --no-ansi --no-mouse
+c --no-color +2 --no-256 --black --no-black --bold --no-bold --reverse --no-reverse --cycle --no-cycle
--highlight-line --no-highlight-line --no-wrap --wrap-word --no-wrap-word --multi-line --no-multi-line --keep-right
--no-keep-right --hscroll --no-hscroll --filepath-word --no-filepath-word --no-info-command --no-info --no-spinner
--inline-info --no-inline-info --no-separator --no-scrollbar -1 --select-1 +1 --no-select-1 -0 --exit-0 +0
--no-exit-0 --read0 --no-read0 --print0 --no-print0 --print-query --no-print-query --sync --no-sync --async
--no-history --no-header --no-header-lines --no-footer --header-first --no-header-first --no-gap --no-gap-line
--no-preview --no-preview2 --no-preview-border --no-preview2-border --no-height --no-margin --no-padding --no-border
--no-list-border --no-list-label --no-header-border --no-header-lines-border --no-header-label --no-footer-border
--no-footer-label --no-input-border --no-input-label --no-border-label --no-preview-label --no-preview2-label
--no-unicode --unicode --ambidouble --no-ambidouble --no-listen --no-listen-unsafe --clear --no-clear --no-tmux
--no-popup --no-tty-default --force-tty-in --no-force-tty-in --no-winpty --
""".split()

BORDERS = "rounded sharp bold block thinblock double dashed horizontal vertical top bottom left right line inline none up down x Rounded".split() + [""]
NUMBERS = ["0", "1", "10", "-1", "+3", "x", "", "1.5", "99999999999999999999", "2147483647", " 1", "1 "]
SIZES = ["50%", "10", "0", "0%", "100%", "101%", "33.3%", "1.5", "-5", "-5%", "x", "%", "", "1e1%", "+5%", "+5", "49%", "50%,1", "1e1"]
RANGES = ["1", "2..", "..-2", "..", "1..3", "-1", "0", "1,2", "1,,2", "", "a", "3..1", "-1..1", "1..0", "1-2", "1..2..3", "{1}", "{n}", "{1} {2..}", "{}", "x", "{0}", "{x}"]
SIGNS = ["", ">", ">>", ">>>", "아", "아이", "😀", "a\nbcd", "e\u0301", "\u0301", "\t", "│", "·", "👨‍👩‍👧", "🇰🇷", "\x1b", "x\u200b"]

VALUES = {
    "-q --query": ["", "a", "-x", "--foo"],
    "-f --filter": ["", "b", "!b", "^a"],
    "--algo": ["v1", "v2", "v3", "", "V1"],
    "--scheme": ["default", "path", "history", "PATH", "x", ""],
    "--tiebreak": ["index", "length", "begin,index", "end,length,chunk", "length,chunk,begin,end", "index,length", "length,length", "index,index", "pathname", "x", "", "LENGTH", "length,"],
    "-d --delimiter": [",", "\\t", "[0-9", "[a]", "", ".", "(?=a)", "-"],
    "-n --nth": RANGES,
    "--with-nth --accept-nth": RANGES,
    "--id-nth": RANGES,
    "--freeze-left --freeze-right --tabstop --hscroll-off --scroll-off --header-lines --tail --threads --history-size": NUMBERS,
    "--with-shell --prompt --ghost --info-command --wrap-sign --preview-wrap-sign --preview2-wrap-sign --separator --preview --preview2 --tty-default --proxy-script": ["", "x", "-x", "a b"],
    "--header --footer": ["", "a", "a\nb\n", "\n"],
    "--border-label --list-label --input-label --header-label --footer-label --preview-label --preview2-label": ["", "x", "-x"],
    "--border-label-pos --list-label-pos --input-label-pos --header-label-pos --footer-label-pos --preview-label-pos --preview2-label-pos":
        ["0", "center", "3", "-3", "3:bottom", "bottom:3", "top,2", "x", "", "CENTER", "3,", ":3", "+1", "3::bottom"],
    "--layout": ["default", "reverse", "reverse-list", "x", "", "Reverse"],
    "--info": ["default", "right", "hidden", "inline", "inline-right", "inline:x", "inline-right:x", "inline: ", "x", "", "hidden:x", "Inline"],
    "--style": ["default", "minimal", "full", "full:double", "full:line", "full:", "full:x", "full:none", "full:inline", "FULL", "Default", "x", "", "MINIMAL", "default:x"],
    "--pointer --marker --gutter --gutter-raw --ellipsis --spinner": SIGNS,
    "--marker-multi-line": ["", "abc", "ab", "╻┃╹", "aabbcc", "가나다", "가a", "abcd", "a\nb", "e\u0301bc"],
    "--scrollbar": ["", "|", "|#", "|#┃", "abcd", "|#界", "|#\u0301", "-", "\t"],
    "--jump-labels": ["", "abc", "aé", "a b", "a\n"],
    "--height": SIZES + ["~10", "~50%", "~-3", "-3", "-~3", "~", "~~3", "-50%", "--5", "-"],
    "--min-height": ["10", "10+", "0", "0+", "-1", "-1+", "x", "", "+", "1++", "+5", "1.5"],
    "--margin --padding": SIZES + ["1,2", "1,2,3", "1,2,3,4", "1,2,3,4,5", "1,x", ",", "1,,2", "10%,20%"],
    "--expect": ["a", "ctrl-t,ctrl-x,ctrl-v", "/,alt-enter,", "", ",", "foo", "ctrl-", "f13", "a,,b", ",,"],
    "--toggle-sort": ["ctrl-r", "a,b", "a,a", "", "foo", ","],
    "--walker": ["file", "dir", "file,dir,follow,hidden", "FILE", "", "hidden", "x", "file,", "file,x"],
    "--walker-skip": ["", ".git", "a,b,,c"],
    "--walker-root": [".", "/nonexistent", ""],
    "--history": ["", "/nonexistent/x", "/"],
    "--preview-window --preview2-window": [
        "", "up", "top", "down", "bottom", "left", "right", "next", "50%", "99%", "100%", "0", "10", "50.5%", "up:30%", "up,30%,wrap,hidden",
        "wrap", "nowrap", "wrap-word", "cycle", "nocycle", "follow", "nofollow", "info", "noinfo", "nohidden", "default", "default:70%", "border", "noborder",
        "rounded", "sharp", "bold", "border-up", "border-down", "border-inline", "border-line", "border-x", "border-", "+3", "+{2}", "+{2}/2", "+{2}-5", "+{2}+3/3",
        "+{2}+3-1-2/2", "+{-1}", "+{n}", "+{n}-/2", "+{x}", "+{}", "+3/0", "+3/2/2", "/2", "-/2", "+", "-", "+{2", "~3", "~0", "~", "~03", "~-1", "~3,+{2}+3/3",
        "<30(up)", "<30(up,40%)", "right,<50(hidden)", "<30(up", "<0(up)", "<30()", "<30(x)", "up<30(down)", "<30(up)down", "<30(<20(up))", "::up", "up::", ",,,",
        "nohidden:right:0", "up,border-bottom,+{2}+3/3,~3", "x", "UP", "+99999999999999999999", "~99999999999999999999"],
    "--color": [
        "", "dark", "light", "16", "base16", "bw", "no", "fg:1", "fg:-1", "fg:-2", "fg:256", "fg:255", "fg:#ff0000", "fg:#FF00aa", "fg:#ff00", "fg:red:bold", "fg",
        "fg:", "fg::", "foo:1", "fg:foo", "fg:1,bg:2", "dark,hl:1  hl+:2", "fg:1\nbg:2", "DARK,FG:1", "nth:dim", "nth:regular", "nth:1", "nth:dim:-1", "fg:+5", "fg:01",
        "fg+:bright-blue:underline-curly", "header:gray:strip", ",", " ", "preview2-fg:1", "hl-bg:1,current-hl-bg:2,selected-hl-bg:3:bold", "dark:1", ":1", "bg+:1:2:3", "x"],
    "--tmux --popup": ["", "center", "top", "bottom,30%", "left,10,20%", "center,1,2,3", "10%", "10%,20%", "10%,20%,30%", "border-native", "center,border-native", "x", "top,x", "top,1,2,border-native", "101%", "a,b,c,d,e", "up", "down"],
    "--gap --sort --multi -s -m": ["", "0", "1", "3", "x", "-1", "1x"],
    "--gap-line --wrap": ["", "-", "x", "char", "word"],
}
for name in ["--border", "--list-border", "--input-border", "--header-border", "--header-lines-border", "--footer-border", "--preview-border", "--preview2-border"]:
    VALUES[name] = BORDERS

ATTACHED = ["-q", "-qa", "-fb", "-d,", "-d", "-n2", "-n0", "-nx", "-n", "-s", "-s5", "-sx", "-m", "-m3", "-mx", "-m-1", "-m0", "+m3", "+s1", "-xe", "-ex", "-1a", "-", "+", "", "a", "-z", "-v",
            "--tac=1", "--no-tac=", "--=x", "--foo", "--foo=x", "--no-foo", "--fil", "--preview2-wrap", "--no-preview2=foo", "--Exact", "--print-query=true", "--no-color=x", "--no-exact-match"]

COMBINATIONS = [
    ["--height=~50%", "--margin=10%"], ["--height=~50%", "--margin=1,10%"], ["--height=~50%", "--padding=10%"], ["--height=~5", "--margin=10%", "--no-margin"],
    ["--height=~5", "--margin=10%", "--tmux"], ["--tmux", "--height=~5", "--margin=10%"], ["--height=~5", "--tmux", "--no-tmux", "--margin=10%"],
    ["--style=full:line", "--list-border"], ["--style=full:inline"], ["--style=full:line", "--border"], ["--header-border=inline", "--header-lines-border=sharp"],
    ["--header-border=inline", "--header-lines-border=none"], ["--header-border=inline", "--header-lines-border=inline"], ["--header-border=inline", "--header-lines-border"],
    ["--hscroll-off=-1", "--hscroll-off=1"], ["--header-lines=-1", "--no-header-lines"], ["--tabstop=0", "--tabstop=1"], ["--jump-labels=é", "--jump-labels=a"],
    ["--walker-root", ".", "/", "--tac"], ["--walker-root=x", ".", "--tac"], ["--walker-root=x", "nonexistent"], ["--walker-root"],
    ["--color", "--tac"], ["--color", "x"], ["--border", "--tac"], ["--border", "+s"], ["--border", "sharp"], ["--multi", "5"], ["--multi", "x"], ["--sort", "5"], ["--sort", "x"],
    ["--gap", "2", "--tac"], ["--wrap", "word"], ["--wrap", "--tac"], ["--scrollbar", "|"], ["--query", "-x"], ["--query"], ["--prompt", "--tac"], ["--tmux", "x"],
    ["--style=minimal", "--pointer=>>", "--marker=> "], ["--no-color", "--color=fg:1"], ["--color=bw", "--color=nth:1"], ["--version", "--foo"], ["--help", "--nth=0"],
]

KEYS = """up down left right enter return space backspace bspace bs ctrl-space ctrl-^ ctrl-6 ctrl-/ ctrl-_ ctrl-\\ ctrl-] change backward-eof start load focus result
result-final resize one zero jump jump-cancel click-header click-footer multi alt-enter alt-return alt-space alt-bs alt-bspace alt-backspace ctrl-bs ctrl-alt-bs ctrl-alt-backspace
tab btab shift-tab esc delete del home end insert pgup page-up pgdn page-down left-click right-click shift-left-click shift-right-click double-click scroll-up scroll-down
shift-scroll-up shift-scroll-down preview-scroll-up preview2-scroll-down f1 f9 f10 f12 f13 f0 F5 ctrl-a CTRL-Z ctrl-1 alt-a alt-A alt-가 alt-ab ctrl-alt-a ctrl-alt-1 ctrl-alt-h ctrl-h
가 @ + : ; every(1) every(0.5) every(0) every(-1) every() every(x) every(2147484) every(1 EVERY(1) shift-a shift-insert shift-ctrl-alt-up ctrl-shift-a alt-del alt-pgup ctrl-[ escape""".split()
for modifiers in ["", "shift-", "alt-", "ctrl-", "alt-shift-", "shift-alt-", "ctrl-alt-", "alt-ctrl-", "ctrl-shift-", "shift-ctrl-", "ctrl-alt-shift-", "alt-ctrl-shift-"]:
    KEYS += [modifiers + key for key in ["up", "down", "left", "right", "home", "end", "delete", "page-up", "page-down"]]

BINDS = [
    "a", "a:", ":", ",", "", "a:up,", ",a:up", "a:+up", "a:up+", "a:up+down", "a:up++down", "a:UP+Down", "a:foo", "a:up(x)", "a:accept,b", "a,b:up", "a,b:up,c:down", "a:up;b:down", "a b:up",
    "ctrl-a:kill-line,ctrl-b:toggle-sort+up+down,c:page-up,alt-z:page-down,f1:execute(ls {+})+abort+execute(echo \n{+})+select-all,f2:execute/echo {}, {}, {}/,f3:execute[echo '({})'],f4:execute;less {};,"
    "alt-a:execute-Multi@echo (,),[,],/,:,;,%,{}@,alt-b:execute;echo (,),[,],/,:,@,%,{};,x:Execute(foo+bar),X:execute/bar+baz/,f1:+first,f1:+top,,:abort,::accept,+:execute:++\nfoobar,Y:execute(baz)+up",
    ",:abort", "::accept", "+:accept", ",,:abort", "::", ":::up", "a:up,::down", "alt-,:up", "alt-::up", "alt-+:up", "alt-,:up,a:down", "a:execute", "a:execute()", "a:execute:", "a:execute(x", "a:execute(x)y",
    "a:execute(x)+y", "a:execute(x),b:up", "a:execute(a),b)", "a:execute:x,b:foo", "a:reload(a)+reload(b)", "a:put", "ctrl-a:put", "space:put", "start:put", "a:put(x)", "ctrl-a:put(x)", "a:put()", "alt-a:put",
    "a:unbind(b)", "a:unbind()", "a:unbind", "a:unbind(foo)", "a:rebind(b,c)", "a:toggle-bind(start)", "a:rebind(,)", "a:trigger(foo)", "a:trigger()", "a:pos(x)", "a:pos(-1)", "a:pos", "a:change-multi", "a:change-multi(x)",
    "a:change-multi()", "a:change-multi:3", "a:change-preview-window(up|down)", "a:change-preview-window(x)", "a:change-preview-window()", "a:change-preview-window(up|x)", "a:change-preview2-window(20%|30%)",
    "a:change-preview2-window(20%|up)", "a:change-preview-window(<30(up))", "a:change-nth(x)", "a:change-search(x)", "a:transform-search(x)", "a:search(x)", "a:bg-transform-search(x)", "a:transform-foo(x)", "a:transform",
    "a:change-foo(x)", "a:change-label(x)", "a:become(x)", "a:become", "a:print(x)", "a:print", "a:print()", "a:preview-label(x)", "start,load:up", "start,foo:up", "enter:print(k)+accept", "zero:+abort", "start:+foo",
    "a:execute-silent(x)", "a:execute-foo(x)", "a:reload-sync:x", "a:toggle-preview2", "a:preview2(x)", "a:preview2", "a:up2", "a:preview2-up", "a:preview-page-up", "a:change-preview2-label(x)", "a:transform-preview2-label(x)",
    "a:transform(printf up+)", "a:execute<x>", "a:execute{x}", "a:execute'x'", "a:execute\"x\"", "a:execute~x~", "a:execute|x|+up", "a:execute|x|up", "a:toggle-down", "a:toggle_up", "every(1):up", "every(0):up", "every(1,2):up",
    "ctrl-r:reload(ps -ef),ctrl-/:toggle-preview", "f2:reload:a,b,c+d", "a:change-header(a,b)+up,b:down", "a:change-header( )+up", "alt-(:up", "(:up", "):up", "a:(x)", "a:execute(x))", "a:execute((x))", "a:execute(x)+(y)",
]

WORDS = [
    "# foo", "--exact # foo", "--exact#foo", "a#b", '"#x"', "\\#x", "# foo\nbar", "''", '"" x', "''#x", "''#x\nfoo", '--prompt "a # b" zz', "`#x y`", "a;b", "; b", "2>x", "x>y", "x2>y", "a|b", "$(a b)", "$(a #b)",
    "(a)", "a)", "a) b)", '"a\\nb"', "'a\\nb'", "\\", '"a\\"b"', "$HOME", "a'b c'd", "\"a'b\"", "`a b` c", "x '' y", '"a"#b', "#", "#\n--foo", "zz\v b", "'a", '"a', "`a", "$(a", "a\\ b", "a\\\nb", "--tac & foo", "--nth=0",
    "--tac\n--exact\n", "--bind 'a:up,b:foo'", "--bind='a:execute(ls \"x\")'", "--color=fg:1 --color bg:2", "  ", "--exact\r\n--tac\r\n", "'\\'", "가 나", "\"$(a)\"", "$(a) b)", "a(b", "--prompt='$ '", "\"a\"'b'c",
]

# Cases where bff differs on purpose: a word that the arguments contain.
def cases():
    for switch in SWITCHES:
        yield [switch], {}
        yield [switch + "=x"], {}
    for names, values in VALUES.items():
        for name in names.split():
            yield [name], {}
            yield [name, "--tac"], {}
            for value in values:
                yield [name, value], {}
                if name.startswith("--"):
                    yield [name + "=" + value], {}
    for word in ATTACHED:
        yield [word], {}
    for arguments in COMBINATIONS:
        yield arguments, {}
    for key in KEYS:
        yield ["--bind", key + ":up"], {}
        yield ["--expect", key], {}
        yield ["--bind", "a:unbind(" + key + ")"], {}
    for bind in BINDS:
        yield ["--bind", bind], {}
    for name in action_names():
        for argument in ["", "(x)", ":x", "()"]:
            yield ["--bind", "a:" + name + argument], {}
            yield ["--bind", "ctrl-a:up+" + name + argument + ",b:down"], {}
    for text in WORDS:
        yield [], {"FZF_DEFAULT_OPTS": text}
        yield [], {"OPTS_FILE_TEXT": text}
    yield [], {"FZF_DEFAULT_OPTS_FILE": "/nonexistent"}
    yield ["--no-exact"], {"FZF_DEFAULT_OPTS": "--exact", "OPTS_FILE_TEXT": "--tac"}
    yield [], {"NO_COLOR": "1"}


def action_names():
    """Every action name in fzf's source, and some with a typo."""
    source = (FZF_SOURCE / "src/options.go").read_text()
    start, end = source.index("func parseActionList"), source.index("func parseToggleSort")
    names = set()
    for line in source[start:end].splitlines():
        if line.strip().startswith("case \""):
            names.update(part.strip().strip('":') for part in line.strip()[5:].rstrip(":").split(","))
    names.discard("")
    second = {n.replace("preview", "preview2", 1) for n in names if "preview" in n}
    return sorted(names | second | {n + "x" for n in names} | {n.upper() for n in names})


def random_cases(count, seed=1):
    rng = random.Random(seed)
    everything = [arguments for arguments, env in cases() if not env and arguments]
    pieces = ["a", ":", ",", "+", "up", "execute", "(", ")", "x", "reload", "/", "preview", "2", "-", "change-query", "ctrl-a", "alt-", " ", "transform", "[", "]", "print", "put", "foo", "{", "}", "every(1)", "|", "\n"]
    window = [",", ":", "up", "50%", "+", "{", "2", "}", "/", "<", "30", "(", ")", "~", "wrap", "border-", "left", "-", "hidden", "default"]
    shell = [" ", "'", '"', "\\", "#", "a", "--tac", "\n", "`", "$", "(", ")", ";", "2>", "x"]
    for i in range(count):
        kind = i % 4
        if kind == 0:
            yield sum(rng.choices(everything, k=rng.randint(2, 5)), []), {}
        elif kind == 1:
            yield ["--bind", "".join(rng.choices(pieces, k=rng.randint(2, 9)))], {}
        elif kind == 2:
            yield ["--preview-window", "".join(rng.choices(window, k=rng.randint(1, 7)))], {}
        else:
            yield [], {"FZF_DEFAULT_OPTS": "".join(rng.choices(shell, k=rng.randint(1, 8)))}


def run(program, arguments, extra, directory):
    env = {k: v for k, v in os.environ.items() if not k.startswith("FZF_") and k != "NO_COLOR"}
    extra = dict(extra)
    text = extra.pop("OPTS_FILE_TEXT", None)
    env.update(extra)
    if text is not None:
        path = pathlib.Path(directory) / f"opts-{abs(hash(text))}"
        path.write_bytes(text.encode())
        env["FZF_DEFAULT_OPTS_FILE"] = str(path)
    try:
        done = subprocess.run([program, "--filter=b", *arguments], input=b"abc\nbar foo\nxyz\nb\n", capture_output=True, env=env, timeout=20, cwd=directory)
    except subprocess.TimeoutExpired:
        return "timeout", b"", b""
    except ValueError:
        return None
    return done.returncode, done.stdout if "--help" not in arguments and "--version" not in arguments else b"", done.stderr


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bff", default=str(HERE / "bin/bff"))
    parser.add_argument("--fzf", default=shutil.which("fzf"))
    parser.add_argument("--random", type=int, default=2000)
    parser.add_argument("--part", default="0/1", help="i/n: only every n-th case, from i")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    todo, seen = [], set()
    for arguments, env in [*cases(), *random_cases(args.random)]:
        key = (tuple(arguments), tuple(sorted(env.items())))
        # These start other programs or print, which this test is not about.
        if key in seen or any(a.startswith(("--man", "--listen", "--bench")) for a in arguments):
            continue
        seen.add(key)
        todo.append((arguments, env))
    part, parts = map(int, args.part.split("/"))
    todo = todo[part::parts]
    status_only = differ = 0
    with tempfile.TemporaryDirectory() as directory, concurrent.futures.ThreadPoolExecutor(8) as pool:
        def compare(case):
            return case, run(args.fzf, *case, directory), run(args.bff, *case, directory)
        rejected = 0
        for case, theirs, ours in pool.map(compare, todo):
            rejected += theirs is not None and theirs[0] == 2
            if theirs == ours:
                continue
            if theirs and ours and theirs[0] == ours[0] == 2:
                status_only += 1
                if args.verbose:
                    print("message", case, theirs[2], ours[2], sep="\n   ")
                continue
            differ += 1
            print("DIFFERENT", case, theirs, ours, sep="\n   ", flush=True)
    print(f"{len(todo)} command lines ({rejected} that fzf rejects): {differ} differ, {status_only} more only in the error text")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
