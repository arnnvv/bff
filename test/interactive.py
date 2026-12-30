#!/usr/bin/env python3
"""Drives bff and the real fzf in the same pseudo terminal with the same keys, and compares the
screens after every step, what they print, the exit status and what they leave behind.

    python3 test/interactive.py                 all cases
    python3 test/interactive.py -k preview      only cases whose name contains this
    python3 test/interactive.py -v              show the differing rows
    python3 test/interactive.py --list

Exit status: 0 every case passed or is listed in KNOWN, 1 otherwise, 2 fzf or bff missing.
Colours are compared as well as text. Cases marked `alone` have no counterpart in fzf and check bff
against what must be true."""
import argparse, copy, concurrent.futures, fcntl, os, pathlib, re, select, shutil, signal, struct, subprocess, sys, tempfile, termios, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / ".deps"))
import pyte

BFF = os.environ.get("BFF", str(HERE / "bin/bff"))
FZF = os.environ.get("FZF", shutil.which("fzf") or "")
VERSION = "0.77"

UP, DOWN, RIGHT, LEFT = b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D"
HOME, END, PGUP, PGDN, DEL = b"\x1b[H", b"\x1b[F", b"\x1b[5~", b"\x1b[6~", b"\x1b[3~"
ENTER, ESC, TAB, BTAB, BS = b"\r", b"\x1b", b"\t", b"\x1b[Z", b"\x7f"


def ctrl(c): return bytes([ord(c) & 31])
def alt(c): return b"\x1b" + c.encode()
def mouse(button, x, y, up=False): return b"\x1b[<%d;%d;%d%s" % (button, x, y, b"m" if up else b"M")
def click(x, y, button=0): return mouse(button, x, y) + mouse(button, x, y, True)


class Term:
    """A program under `sh` as the session leader of a fresh terminal, like a real pipeline."""

    def __init__(s, script, tool, data=b"", rows=24, cols=80, before="", env=None):
        s.dir = tempfile.mkdtemp(prefix="bffui")
        (s.path("in")).write_bytes(data)
        os.mkdir(s.dir + "/home"); os.mkdir(s.dir + "/tmp"); os.mkdir(s.dir + "/bin")
        os.symlink(tool, s.dir + "/bin/fzf")
        s.master, s.slave = os.openpty()
        s.raw, s.held, s.last, s.normal = b"", b"", b"", None
        s.screen = pyte.Screen(cols, rows); s.stream = pyte.ByteStream(s.screen)
        s.size(rows, cols)
        def lead():
            os.setsid(); fcntl.ioctl(s.slave, termios.TIOCSCTTY, 0)
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("FZF_", "TMUX", "KITTY", "GHOSTTY", "TERM_"))}
        clean.update(dict(PATH=s.dir + "/bin:/usr/bin:/bin:/usr/sbin:/sbin", D=s.dir, TERM="xterm-256color", HOME=s.dir + "/home", TMPDIR=s.dir + "/tmp",
                     LC_ALL="en_US.UTF-8", SHELL="/bin/sh", PS1="$ "), **(env or {}))
        full = "stty -g </dev/tty >$D/before\n" + (f"printf '{before}' >/dev/tty\n" if before else "") + script + \
               "\necho $? >$D/rc\nstty -g </dev/tty >$D/after\necho done >$D/done\nsleep 0.4\n"
        s.p = subprocess.Popen(["/bin/sh", "-c", full], preexec_fn=lead, stdin=subprocess.DEVNULL,
                               stdout=open(s.dir + "/shout", "wb"), stderr=open(s.dir + "/sherr", "wb"), env=clean)

    def path(s, name): return pathlib.Path(s.dir) / name
    def read(s, name): return s.path(name).read_bytes() if s.path(name).exists() else None

    def size(s, rows, cols):
        fcntl.ioctl(s.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        if (s.screen.lines, s.screen.columns) != (rows, cols): s.screen.resize(rows, cols)

    def feed(s, data):
        """Shows output and answers the terminal's questions where they stand in it."""
        data = s.held + data
        cut = re.search(rb"\x1b(\[[0-9;?<>=$]*)?$|\x1bP[^\x1b]*$", data)
        s.held = data[cut.start():] if cut else b""
        if cut: data = data[:cut.start()]
        for part in re.split(rb"(\x1b\[6n|\x1b\[\?2004\$p|\x1b\[\?1049[hl])", data):
            if part == b"\x1b[6n": s.key(b"\x1b[%d;%dR" % (s.screen.cursor.y + 1, min(s.screen.cursor.x, s.screen.columns - 1) + 1)); continue
            if part in (b"\x1b[?1049h", b"\x1b[?1049l"): s.alternate(part[-1:] == b"h"); continue
            if part == b"\x1b[?2004$p": s.key(b"\x1b[?2004;2$y"); continue
            # pyte has no REP, and prints private sequences that it does not know.
            joined = s.last + part
            joined = re.sub(rb"([\x00-\x7f]|[\xc0-\xff][\x80-\xbf]+)\x1b\[(\d+)b", lambda m: m[1] * (1 + int(m[2])), joined, flags=re.S)[len(s.last):]
            s.last = (re.findall(rb"[\x00-\x7f]$|[\xc0-\xff][\x80-\xbf]*$", joined) or [s.last])[-1]
            s.stream.feed(re.sub(rb"\x1b\[[><=?][0-9;$]*[upqm]|\x1bP.*?\x1b\\", b"", joined, flags=re.S))

    def alternate(s, on):
        """The alternate screen, which pyte lacks."""
        if on and s.normal is None:
            s.normal = (copy.deepcopy(s.screen.buffer), s.screen.cursor.y, s.screen.cursor.x); s.screen.erase_in_display(2)
        elif not on and s.normal is not None:
            s.screen.buffer, y, x = s.normal; s.normal = None; s.screen.cursor_position(y + 1, x + 1); s.screen.dirty.update(range(s.screen.lines))

    def pump(s, seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            if until and until(): return True
            if select.select([s.master], [], [], 0.005)[0]:
                got = os.read(s.master, 65536); s.raw += got; s.feed(got)
        return bool(until and until())

    def settle(s, quiet=0.13, most=4.0, least=0.0):
        """Until nothing has been drawn for a while."""
        start = seen = time.time(); size = len(s.raw)
        while time.time() - start < most:
            s.pump(0.01)
            if len(s.raw) != size: size, seen = len(s.raw), time.time()
            elif time.time() - seen > quiet and time.time() - start >= least: return

    def key(s, k): os.write(s.master, k if isinstance(k, bytes) else k.encode())
    def rows(s): return [l.rstrip() for l in s.screen.display]
    def see(s, text, seconds=5): return s.pump(seconds, lambda: any(text in l for l in s.screen.display))
    def done(s, seconds=5): return s.pump(seconds, lambda: s.read("done") is not None)

    def looks(s):
        def look(c):
            plain = c.data == " " and not (c.underscore or c.strikethrough or c.reverse)
            return (c.data, c.bg) if plain else (c.data, c.fg, c.bg, c.bold, c.italics, c.underscore, c.strikethrough, c.reverse)
        return [[look(s.screen.buffer[y][x]) for x in range(s.screen.columns)] for y in range(s.screen.lines)]

    def children(s):
        """Everything still running below the shell: (pid, command)."""
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout
        kids = {}
        for line in out.splitlines():
            pid, parent, command = line.split(None, 2); kids.setdefault(int(parent), []).append((int(pid), command))
        found, todo = [], [s.p.pid]
        while todo:
            for kid in kids.get(todo.pop(), []): found.append(kid); todo.append(kid[0])
        return found

    def finder(s):
        return next((pid for pid, command in s.children() if command.split()[0].endswith("/bin/fzf") or command.split()[0] == "fzf"), None)

    def left_over(s):
        """What a finished program must not leave: terminal modes and settings, and files."""
        bad = []
        state = {}
        for mode, value in re.findall(rb"\x1b\[\?(\d+)([hl])", s.raw): state[mode] = value
        bad += ["mode " + m.decode() for m, v in state.items() if (v == b"h") != (m in (b"25", b"7"))]
        if len(re.findall(rb"\x1b\[>\d+u", s.raw)) != len(re.findall(rb"\x1b\[<u", s.raw)): bad.append("kitty keys")
        plain = lambda b: re.sub(rb"lflag=([0-9a-f]+)", lambda m: b"lflag=%x" % (int(m[1], 16) & ~0x20000000), b or b"?")
        if plain(s.read("before")) != plain(s.read("after")): bad.append("tty settings")
        bad += ["file " + f for f in os.listdir(s.dir + "/tmp")]
        return bad

    def end(s):
        try: os.killpg(s.p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
        # macOS lets nobody leave a terminal before its output has been read.
        while s.p.poll() is None:
            if select.select([s.master], [], [], 0.02)[0]: os.read(s.master, 65536)
        os.close(s.master); os.close(s.slave); shutil.rmtree(s.dir, ignore_errors=True)


class Case:
    def __init__(s, name, args="", steps=(), data=None, rows=16, cols=60, before="", env=None, text_only=False, script=None):
        s.name, s.args, s.steps, s.rows, s.cols, s.before, s.env, s.text_only = name, args, list(steps), rows, cols, before, env, text_only
        s.data = SMALL if data is None else data
        s.script = script or "fzf {args} <$D/in >$D/out"


# Its only file has a newline in its name.
NO_INPUT = "mkdir $D/w; cd $D/w; echo x >\"two\nlines\"; fzf {args} </dev/tty >$D/out"


def numbers(n): return b"".join(b"%d\n" % i for i in range(1, n + 1))


SMALL = b"apple pie\nbanana split\ncherry tart\ngrape juice\norange cake\npineapple\nblueberry muffin\nraspberry\n"
WORDS = b"".join(b"%s-%d\n" % (w, i) for i in range(20) for w in (b"src/main.go", b"lib/util.go", b"test/app.rb", b"doc/read me.md"))
LONG = b"".join(b"line %d " % i + b"abcdefghij " * 12 + b"needle%d end\n" % i for i in range(30))
WIDE = "日本語テキスト one\n한국어 두 번째\nemoji 👍🏽 three\ncombining e\u0301 four\ntab\there five\n".encode()
COLORS = b"\x1b[31mred apple\x1b[0m plain\n\x1b[1;32mbold green\x1b[m x\n\x1b[38;5;208morange\x1b[0m\n\x1b[48;2;10;20;30mrgb bg\x1b[0m tail\n"
TABLE = b"id name value\n--- ---- ----\n" + b"".join(b"%d item%d %d\n" % (i, i, i * i) for i in range(1, 30))
MULTILINE = b"first\nsecond line\0one\0two\nthree\nfour\0last"

CASES = [
    Case("default", steps=["", "an", ENTER]),
    Case("move up", steps=[UP, UP, ctrl("k"), DOWN, ENTER]),
    Case("abort esc", steps=[ESC]),
    Case("abort ctrl-c", steps=["ab", ctrl("c")]),
    Case("abort ctrl-g", steps=[ctrl("g")]),
    Case("ctrl-d empty", steps=[ctrl("d")]),
    Case("no match enter", steps=["zzzz", ENTER]),
    Case("many items", data=numbers(1000), steps=[UP, PGUP, PGUP, PGDN, "99", UP, UP, ENTER]),
    Case("scroll far", data=numbers(1000), steps=[UP * 30, DOWN * 10, ENTER]),
    Case("query option", "--query 'an ' --print-query", [ENTER]),
    Case("edit line", steps=["hello world foo", ctrl("w"), ctrl("a"), RIGHT, "X", ctrl("e"), ctrl("b"), ctrl("h"), alt("b"), alt("d"), ctrl("y"), ctrl("u"), ctrl("y"), HOME, DEL, ctrl("k"), ctrl("c")]),
    Case("alt keys", steps=["foo bar baz", alt("b"), alt("b"), alt("f"), b"\x1b\x7f", ctrl("c")]),
    Case("transpose of wide query", data=WIDE, steps=["日本", LEFT, "x", BS, ctrl("e"), BS, ctrl("c")]),
    Case("long query", steps=["abcdefghij " * 8, ctrl("a"), RIGHT * 5, ctrl("e"), LEFT * 60, ctrl("c")]),
    Case("bracketed paste", steps=[b"\x1b[200~an\x1b[201~", ENTER]),
    Case("wide text", data=WIDE, steps=["o", ENTER]),
    Case("extended search", data=WORDS, steps=["^src 1$ | 2$", ctrl("u"), "'go !main", ENTER]),
    Case("long lines", data=LONG, steps=["needle1", UP, ENTER]),
    Case("long lines no hscroll", "--no-hscroll", ["needle1", ENTER], LONG),
    Case("hscroll-off", "--hscroll-off 3", ["needle1", ENTER], LONG),
    Case("ellipsis", "--ellipsis '…'", ["needle1", ENTER], LONG),
    Case("keep-right", "--keep-right", [ENTER], LONG),
    Case("freeze-left", "--freeze-left 1", ["needle2", ENTER], LONG),
    Case("freeze-right", "--freeze-right 1", ["abc", ENTER], LONG),
    Case("wrap", "--wrap", [UP, UP, "needle2", ENTER], LONG),
    Case("wrap word", "--wrap word", [UP, UP, ENTER], LONG),
    Case("wrap-sign", "--wrap --wrap-sign '>>'", [UP, ENTER], LONG),
    Case("toggle-wrap", "--bind ctrl-t:toggle-wrap", [ctrl("t"), UP, ctrl("t"), ENTER], LONG),
    Case("tabstop", "--tabstop 4", [ENTER], b"a\tb\n\tc\nabc\td\n"),
    # Layouts
    Case("reverse", "--reverse", ["an", UP, DOWN, ENTER]),
    Case("reverse-list", "--layout reverse-list", ["an", UP, DOWN, ENTER]),
    Case("height", "--height 8", ["an", ENTER], before="line one\\nline two\\n"),
    Case("height at bottom", "--height 8", ["an", ENTER], before="\\n" * 14 + "last\\n"),
    Case("height after prompt", "--height 6", [UP, ENTER], before="a\\nprompt $ "),
    Case("height percent", "--height 40% --min-height 5", [ENTER], before="x\\n"),
    Case("height adaptive", "--height ~100%", ["an", ENTER], before="x\\n"),
    Case("height adaptive reverse", "--height ~10 --reverse", [ESC], before="x\\n"),
    Case("height negative", "--height -4", [ESC], before="x\\n"),
    Case("height reverse border", "--height 10 --reverse --border", ["a", ESC], before="x\\n"),
    Case("height no-clear", "--height 8 --no-clear", [ESC], before="x\\n"),
    Case("border", "--border", ["an", ENTER]),
    *[Case("border " + b, "--border " + b, [UP, ENTER]) for b in "rounded sharp bold block thinblock double horizontal vertical top bottom left right none line".split()],
    Case("border label", "--border --border-label ' hello ' --border-label-pos 3", [ENTER]),
    Case("border label bottom", "--border --border-label ' hello ' --border-label-pos -3:bottom", [ENTER]),
    Case("style full", "--style full", ["an", UP, ENTER]),
    Case("style full double", "--style full:double --header foo", [UP, ENTER], rows=20),
    Case("style minimal", "--style minimal", ["an", ENTER]),
    Case("style default", "--style default", ["an", ENTER]),
    Case("style full reverse", "--style full --reverse --header h --footer f", ["an", ENTER], rows=22),
    Case("section labels", "--style full --list-label ' L ' --input-label ' I ' --header h --header-label ' H '", [ENTER], rows=22),
    Case("margin padding", "--margin 1,3 --padding 1 --border", ["an", ENTER], rows=20),
    Case("margin percent", "--margin 10%,5%,2,10%", [ENTER]),
    # Info, prompt, pointers
    *[Case("info " + i, "--info '%s'" % i, ["an", ENTER]) for i in ("default", "right", "hidden", "inline", "inline: <- ", "inline-right", "inline-right: > ")],
    Case("no-separator", "--no-separator", ["an", ENTER]),
    Case("separator", "--separator '-='", ["an", ENTER]),
    Case("prompt", "--prompt 'find: '", ["an", ENTER]),
    Case("pointer marker", "--pointer '->' --marker '*' -m", [TAB, UP, TAB, ENTER]),
    Case("no-pointer", "--pointer '' --marker ''", [UP, ENTER]),
    Case("gutter", "--gutter ' '", [UP, ENTER]),
    Case("ghost", "--ghost 'type here'", ["a", BS, ENTER]),
    Case("no-unicode", "--no-unicode --border -m", [TAB, "an", ENTER], numbers(100)),
    Case("no-scrollbar", "--no-scrollbar", [PGUP, ENTER], numbers(100)),
    Case("scrollbar", "--scrollbar '|'", [PGUP, PGUP, ENTER], numbers(100)),
    Case("highlight-line", "--highlight-line -m", [TAB, "a", ENTER]),
    Case("gap", "--gap", [UP, UP, "a", ENTER]),
    Case("gap line", "--gap 2 --gap-line '~'", [UP, UP, ENTER]),
    # Colours
    *[Case("color " + c, "--color " + c, [UP, "an", ENTER]) for c in ("dark", "light", "16", "bw", "base16", "fg:#ff0000,hl:underline,bg+:240,pointer:red:bold", "dark,fg:regular,prompt:italic:blue", "alt-bg:236")],
    Case("no-color", "--no-color", ["an", ENTER]),
    Case("NO_COLOR", "", ["an", ENTER], env={"NO_COLOR": "1"}),
    Case("no-bold", "--no-bold", ["an", ENTER]),
    Case("black", "--black", ["an", ENTER]),
    Case("ansi", "--ansi", ["a", UP, ENTER], COLORS),
    Case("ansi off", "", ["a", ENTER], COLORS),
    Case("term xterm", "", ["an", ENTER], env={"TERM": "xterm"}),
    # Header and footer
    Case("header", "--header 'hello there'", ["an", ENTER]),
    Case("header lines", "--header-lines 2", ["item1", UP, ENTER], TABLE),
    Case("header both", "--header $'a\\nb' --header-lines 2", [UP, ENTER], TABLE),
    Case("header both reverse", "--reverse --header 'a' --header-lines 2", [UP, ENTER], TABLE),
    Case("header first", "--header-first --header 'a' --header-lines 2", [UP, ENTER], TABLE),
    Case("header border", "--header a --header-border --header-lines 1 --header-lines-border", [ENTER], TABLE, rows=20),
    Case("footer", "--footer 'the end'", ["an", ENTER]),
    Case("footer border", "--footer 'the end' --footer-border", ["an", ENTER], rows=20),
    Case("header actions", "--header h --bind 'ctrl-t:toggle-header,ctrl-x:change-header(x\ny)'", [ctrl("t"), ctrl("t"), ctrl("x"), ENTER]),
    # Selecting
    Case("multi", "-m", [TAB, TAB, UP, TAB, BTAB, ENTER]),
    Case("multi order", "-m", [UP, UP, TAB, DOWN, DOWN, DOWN, TAB, ENTER]),
    Case("multi limit", "-m 2", [TAB, TAB, TAB, ENTER]),
    Case("multi filtered", "-m", ["an", TAB, ctrl("u"), "berry", TAB, ENTER]),
    Case("select-all", "-m --bind ctrl-a:select-all,ctrl-t:toggle-all,ctrl-d:deselect-all", ["an", ctrl("a"), ctrl("u"), ctrl("t"), "ap", ctrl("d"), ENTER]),
    Case("change-multi", "--bind 'ctrl-t:change-multi(2),ctrl-x:change-multi(0)' -m", [TAB, ctrl("t"), TAB, TAB, TAB, ctrl("x"), ENTER]),
    Case("print0", "-m --print0", [TAB, TAB, ENTER]),
    Case("cycle", "--cycle", [DOWN, UP, DOWN, ENTER]),
    Case("tac", "--tac", ["a", ENTER]),
    Case("no-sort", "--no-sort", ["a", UP, ENTER]),
    Case("tail", "--tail 5", [ENTER]),
    Case("read0 multi-line", "--read0", [UP, UP, "o", ENTER], MULTILINE),
    Case("read0 no-multi-line", "--read0 --no-multi-line", [UP, "o", ENTER], MULTILINE),
    Case("read0 reverse gap", "--read0 --reverse --gap", [DOWN, DOWN, ENTER], MULTILINE),
    Case("exact", "-e", ["ap", ENTER]),
    Case("no-input", "--no-input", [UP, ENTER]),
    Case("disabled", "--disabled", ["zz", ENTER]),
    Case("scroll-off", "--scroll-off 5", [UP * 12, DOWN * 4, ENTER], numbers(100)),
    Case("nth", "--nth 2", ["i1", ENTER], TABLE),
    Case("with-nth", "--with-nth 2..", ["i1", ENTER], TABLE),
    Case("accept-nth", "--accept-nth 2", ["item1", ENTER], TABLE),
    Case("nth color", "--nth 2 --color nth:red,fg:240", ["i1", ENTER], TABLE),
    Case("delimiter", "-d / --with-nth 2 --nth 1", ["go", ENTER], WORDS),
    # Leaving
    Case("print-query", "--print-query", ["zzz", ENTER]),
    Case("expect", "--expect ctrl-v,f1", [UP, ctrl("v")]),
    Case("expect enter", "--expect ctrl-v,f1 --print-query", ["an", ENTER]),
    Case("expect f1", "--expect ctrl-v,f1", [b"\x1bOP"]),
    Case("select-1", "--select-1 --query cherry"),
    Case("select-1 many", "--select-1 --query an", [ENTER]),
    Case("exit-0", "--exit-0 --query zzz"),
    Case("exit-0 print-query", "--exit-0 --query zzz --print-query --expect a"),
    Case("exit-0 some", "--exit-0 --query a", [ENTER]),
    Case("sync", "--sync", ["a", ENTER]),
    Case("bad option", "--nope"),
    Case("bad bind", "--bind x"),
    Case("accept-non-empty", "--bind enter:accept-non-empty", ["zzz", ENTER, ctrl("u"), ENTER]),
    Case("accept-or-print-query", "--bind enter:accept-or-print-query", ["zzz", ENTER]),
    Case("print-query action", "--bind enter:print-query", ["zzz", ENTER]),
    Case("replace-query", "--bind ctrl-r:replace-query", ["an", ctrl("r"), ENTER]),
    Case("print", "--bind 'ctrl-p:print(hello)+accept'", [ctrl("p")]),
    Case("cancel", "--bind ctrl-x:cancel", ["abc", ctrl("x"), ctrl("y"), ctrl("x"), ctrl("x")]),
    Case("become", "--bind 'enter:become(echo got {} {q} {n})'", ["an", ENTER]),
    Case("become multi", "-m --bind 'enter:become(printf \"[%s]\" {+})'", [TAB, TAB, ENTER]),
    # Actions
    Case("chain", "--bind 'ctrl-t:up+up+toggle+down' -m", [ctrl("t"), ENTER]),
    Case("first last pos", "--bind 'ctrl-a:first,ctrl-e:last,ctrl-t:pos(3),ctrl-y:pos(-2)'", [ctrl("e"), ctrl("a"), ctrl("t"), ctrl("y"), ENTER], numbers(50)),
    Case("half page offset", "--bind 'ctrl-d:half-page-down,ctrl-u:half-page-up,ctrl-e:offset-up,ctrl-y:offset-down,ctrl-t:offset-middle'",
         [ctrl("u"), ctrl("u"), ctrl("d"), ctrl("e"), ctrl("e"), ctrl("y"), ctrl("t"), ENTER], numbers(100)),
    Case("jump", "--bind ctrl-j:jump,ctrl-t:jump-accept -m", [ctrl("j"), "d", ctrl("j"), ESC, ctrl("t"), "s"], numbers(50)),
    Case("change prompt", "--bind 'ctrl-t:change-prompt(new> ),ctrl-y:change-query(ap)'", [ctrl("t"), ctrl("y"), ENTER]),
    Case("transform", "--bind 'ctrl-t:transform:echo \"change-prompt({q}> )+up\"'", ["a", ctrl("t"), ENTER]),
    Case("transform-query", "--bind 'ctrl-t:transform-query(echo {} | tr a-z A-Z)'", [ctrl("t"), ENTER]),
    Case("transform-header", "--bind 'ctrl-t:transform-header(echo {}; echo two)'", [ctrl("t"), UP, ctrl("t"), ENTER]),
    Case("bg-transform-header", "--bind 'ctrl-t:bg-transform-header(sleep 0.05; echo {})'", [ctrl("t"), "", ENTER]),
    Case("change-nth", "--bind 'ctrl-t:change-nth(2|3|)'", ["1", ctrl("t"), ctrl("t"), ctrl("t"), ctrl("t"), ENTER], TABLE),
    Case("change-with-nth", "--with-nth 1 --bind 'ctrl-t:change-with-nth(2|3|)'", [ctrl("t"), ctrl("t"), ctrl("t"), ENTER], TABLE),
    Case("search action", "--bind 'ctrl-t:search(an)' --disabled", ["b", ctrl("t"), "c", ENTER]),
    Case("toggle-search", "--bind 'ctrl-t:toggle-search'", ["an", ctrl("t"), "zz", ctrl("t"), ENTER]),
    Case("toggle-sort", "--toggle-sort ctrl-t", ["a", ctrl("t"), ctrl("t"), ENTER]),
    Case("unbind", "--bind 'ctrl-t:unbind(up)+up,ctrl-y:rebind(up),ctrl-x:toggle-bind(up)'", [ctrl("t"), UP, ctrl("y"), UP, ctrl("x"), UP, ENTER]),
    Case("exclude", "--bind ctrl-t:exclude,ctrl-x:exclude-multi -m", [ctrl("t"), UP, TAB, TAB, ctrl("x"), ENTER]),
    Case("restore-excluded", "--bind ctrl-t:exclude,ctrl-x:restore-excluded,ctrl-y:exclude+down,ctrl-r:transform:echo restore-excluded+up", [ctrl("t"), UP, ctrl("t"), "a", ctrl("x"), ctrl("y"), ctrl("r"), ENTER]),
    Case("change-header-lines", "--bind 'ctrl-t:change-header-lines(3|1|),ctrl-x:transform-header-lines(echo 4)' -m", [UP, UP, TAB, UP, ctrl("t"), "1", ctrl("t"), ctrl("t"), ctrl("x"), UP, ENTER], TABLE),
    Case("change-header-lines of selected", "--bind 'ctrl-t:change-header-lines(5)' -m", [TAB, UP, TAB, ctrl("t"), ENTER], TABLE),
    *[Case("tty-default " + d, "--tty-default " + d, ["an", ENTER], script="fzf {args} <$D/in >$D/out 2>$D/err") for d in ("/dev/tty", "/dev/nope", "''")],
    # Without input: the walker, or FZF_DEFAULT_COMMAND
    Case("walker", script=NO_INPUT, steps=["", "lines", ENTER]),
    Case("walker then reload", "--bind 'ctrl-t:reload(printf \"a\\nb\\n\")'", ["", ctrl("t"), "b", ENTER], script=NO_INPUT),
    Case("default command", script=NO_INPUT, steps=["", UP, ENTER], env={"FZF_DEFAULT_COMMAND": "seq 5"}),
    Case("filter from the walker", "--filter lines", script=NO_INPUT),
    Case("filter from the walker, print0", "--filter lines --print0", script=NO_INPUT),
    Case("filter from a command", "--filter 3", script=NO_INPUT, env={"FZF_DEFAULT_COMMAND": "seq 15"}),
    Case("filter from a command that finds nothing", "--filter x --print-query", script=NO_INPUT, env={"FZF_DEFAULT_COMMAND": "seq 15"}),
    Case("filter fields", "--filter item1 --header-lines 2 --accept-nth 3", data=TABLE),
    Case("raw", "--raw --bind ctrl-t:toggle-raw,ctrl-x:best", ["an", UP, ctrl("t"), ctrl("t"), ctrl("x"), ENTER]),
    Case("track", "--track", [UP, UP, UP, "a", "p", BS, BS, ENTER]),
    Case("track-current", "--bind ctrl-t:track-current", [UP, UP, UP, ctrl("t"), "r", "a", BS, BS, ENTER]),
    Case("toggle-input", "--bind ctrl-t:toggle-input", ["an", ctrl("t"), "zz", ctrl("t"), ENTER]),
    Case("events", "--bind 'load:change-prompt(L> ),change:first,focus:transform-header(echo f {}),one:print(one),zero:change-prompt(Z> )'",
         [UP, "an", "zzz", ctrl("u"), "ch", ENTER]),
    Case("start event", "--bind 'start:change-prompt(S> )+change-query(ap)'", [ENTER]),
    Case("result event", "--bind 'result:transform-prompt(echo \"$FZF_MATCH_COUNT> \")'", ["an", ENTER]),
    Case("backward-eof", "--bind backward-eof:abort", ["a", BS, BS]),
    Case("multi event", "-m --bind 'multi:transform-prompt(echo \"$FZF_SELECT_COUNT> \")'", [TAB, TAB, BTAB, ENTER]),
    Case("execute-silent", "--bind 'ctrl-t:execute-silent(echo {} >>$D/log)+up,enter:become(cat $D/log)'", [ctrl("t"), ctrl("t"), ENTER]),
    Case("execute", "--bind 'ctrl-t:execute(echo running {}; read x </dev/tty; echo $x >$D/log),enter:become(cat $D/log)'", [ctrl("t"), "abc\n", ENTER]),
    Case("execute height", "--height 8 --bind 'ctrl-t:execute(echo running {}; read x </dev/tty; echo $x >$D/log)'", [ctrl("t"), "abc\n", ENTER], before="x\\n"),
    Case("reload", "--bind 'ctrl-t:reload(seq 5),ctrl-y:reload-sync(sleep 0.1; seq 7)'", ["", ctrl("t"), UP, ctrl("y"), "", ENTER]),
    Case("reload query", "--disabled --bind 'change:reload:echo got {q}; seq 3'", ["ab", "c", ENTER]),
    Case("reload fail", "--bind 'ctrl-t:reload(exit 1)'", [ctrl("t"), ENTER]),
    Case("start reload", "--bind 'start:reload(seq 9)'", [ENTER]),
    Case("wait", "--bind 'ctrl-t:change-query(ap)+wait+last'", [ctrl("t"), ENTER]),
    Case("exclude and reload", "--bind 'ctrl-x:exclude+reload(printf \"keep1\\nkeep2\\nkeep3\\n\")'", [ctrl("x"), "1", ENTER]),
    Case("exclude, later reload", "--bind 'ctrl-x:exclude,ctrl-t:reload(seq 8)'", [ctrl("x"), ctrl("t"), "1", ENTER]),
    Case("stray files", "--bind 'ctrl-x:reload(cat {f})+reload(cat {f}),ctrl-y:reload(cat {f})+accept'", [ctrl("x"), ctrl("y")]),
    Case("reload wait", "--bind 'ctrl-t:reload-sync(sleep 0.1; seq 30)+wait+last'", [ctrl("t"), "", ENTER]),
    Case("id-nth track", "--track --id-nth 1 --bind 'ctrl-t:reload(seq 20 -1 1)'", [UP, UP, UP, ctrl("t"), "", ENTER], numbers(20)),
    Case("info-command", "--info-command 'echo \"<$FZF_INFO> $FZF_POS\"'", ["an", UP, "", ENTER]),
    Case("history", "--history $D/hist --bind 'enter:become(cat $D/hist)'", [ctrl("p"), ctrl("p"), ctrl("n"), "x", ENTER], script="printf 'one\\ntwo\\n' >$D/hist; fzf {args} <$D/in >$D/out"),
    Case("default command", script="fzf </dev/tty >$D/out", env={"FZF_DEFAULT_COMMAND": "seq 12"}, steps=["1", ENTER]),
    Case("default opts", env={"FZF_DEFAULT_OPTS": "--reverse --prompt 'x '"}, steps=["a", ENTER]),
    # Preview
    Case("preview", "--preview 'echo [{}]; seq 3'", ["", UP, "an", ENTER]),
    Case("preview scroll", "--preview 'seq 100' --bind ctrl-t:preview-down,ctrl-y:preview-half-page-down,ctrl-x:preview-up,ctrl-o:preview-bottom,ctrl-s:preview-top",
         ["", ctrl("t"), ctrl("y"), ctrl("x"), ctrl("o"), ctrl("t"), ctrl("s"), ENTER]),
    *[Case("preview " + w, "--preview 'seq 30' --preview-window '%s'" % w, ["", UP, ENTER], rows=20) for w in
      ("up", "down,40%", "left,20", "right,30%,border-left", "up,3,border-none", "+10", "~2,+10/2", "wrap,right,10", "hidden", "follow", "up,border-bottom", "noinfo", "down,1,border-top", "cycle", "right,80%", "next")],
    Case("preview threshold", "--preview 'seq 30' --preview-window 'right,50%,<70(up,4)'", ["", ("size", 20, 90), ("size", 20, 60), ENTER], rows=20),
    Case("preview wrap", "--preview 'echo {} {} {} {}' --preview-window wrap --bind ctrl-t:toggle-preview-wrap", ["", ctrl("t"), ENTER]),
    Case("preview label", "--preview 'echo x' --preview-label ' P ' --bind 'ctrl-t:change-preview-label( Q )'", ["", ctrl("t"), ENTER]),
    Case("preview ansi", "--preview 'printf \"\\033[31mred\\033[0m \\033[44mblue bg\\033[0m\\n\\ttab\\n日本語\\n\"'", ["", ENTER]),
    Case("toggle-preview", "--preview 'echo x' --bind ctrl-t:toggle-preview", ["", ctrl("t"), ctrl("t"), "", ENTER]),
    Case("change-preview", "--preview 'echo a' --bind 'ctrl-t:change-preview(echo b),ctrl-y:preview(echo c),ctrl-x:refresh-preview'", ["", ctrl("y"), ctrl("t"), ctrl("y"), ctrl("x"), ENTER]),
    Case("change-preview-window", "--preview 'seq 30' --bind 'ctrl-t:change-preview-window(up|left,20|hidden|)'", ["", ctrl("t"), ctrl("t"), ctrl("t"), ctrl("t"), "", ENTER], rows=20),
    Case("preview multi", "-m --preview 'echo {+}; echo {q} {n}'", [TAB, TAB, "a", "", ENTER]),
    Case("preview env", "--preview 'echo $FZF_PREVIEW_LINES $FZF_PREVIEW_COLUMNS $FZF_PREVIEW_TOP $FZF_PREVIEW_LEFT $FZF_LINES $FZF_COLUMNS $FZF_QUERY $FZF_PROMPT $FZF_TOTAL_COUNT $FZF_POS'", ["an", "", ENTER]),
    Case("preview reverse border", "--reverse --border --preview 'seq 30' --info inline", ["", UP, ENTER]),
    Case("preview style full", "--style full --preview 'seq 30'", ["", UP, ENTER], rows=20),
    Case("preview scroll offset", "--preview 'seq 100' --preview-window '+{1}-2'", ["", UP, UP, ENTER], numbers(50)),
    Case("preview height", "--height 10 --preview 'seq 30'", ["", ENTER], before="x\\n"),
    # Mouse
    Case("click", steps=[click(5, 12), click(5, 10), ENTER]),
    Case("double click", steps=[click(5, 12) + click(5, 12)]),
    Case("right click", "-m", [click(5, 12, 2), click(5, 11, 2), ENTER]),
    Case("wheel", steps=[mouse(64, 5, 5), mouse(64, 5, 5), mouse(65, 5, 5), ENTER], data=numbers(100)),
    Case("click prompt", steps=["abcdef", click(5, 16), "X", ctrl("c")]),
    Case("click header", "--header 'one two three' --bind 'click-header:transform-prompt(echo $FZF_CLICK_HEADER_LINE $FZF_CLICK_HEADER_COLUMN $FZF_CLICK_HEADER_WORD $FZF_CLICK_HEADER_NTH)'", [click(8, 14), ENTER]),
    Case("click footer", "--footer 'one two three' --bind 'click-footer:transform-prompt(echo $FZF_CLICK_FOOTER_LINE $FZF_CLICK_FOOTER_COLUMN $FZF_CLICK_FOOTER_WORD)'", [click(8, 16), click(8, 15), click(8, 14), ENTER]),
    Case("wheel preview", "--preview 'seq 100'", ["", mouse(65, 50, 5), mouse(65, 50, 5), mouse(64, 50, 5), ENTER]),
    Case("wheel multi", "-m", [mouse(68, 5, 5), mouse(69, 5, 5), ENTER]),
    Case("click reverse", "--reverse", [click(5, 5), ENTER]),
    Case("click height", "--height 8", [click(5, 8), ENTER], before="a\\nb\\n"),
    Case("no-mouse", "--no-mouse", [ENTER]),
    # Size
    Case("resize", steps=["an", ("size", 10, 40), ("size", 24, 80), ENTER]),
    Case("resize many", steps=[UP * 20, ("size", 8, 40), ("size", 24, 80), ENTER], data=numbers(100)),
    Case("resize event", "--bind 'resize:transform-prompt(echo $FZF_COLUMNS)'", [("size", 12, 50), ("size", 16, 60), ENTER]),
    Case("tiny", steps=["a", ENTER], rows=3, cols=10),
    Case("two rows", steps=["a", ENTER], rows=2, cols=20),
    Case("tiny border", "--border", ["a", ENTER], rows=4, cols=8),
    Case("tiny preview", "--preview 'seq 9'", ["a", ENTER], rows=5, cols=14),
    Case("narrow", steps=["berry", ENTER], cols=6),
    Case("zoom", "--height 8 --bind ctrl-t:toggle-zoom", [ctrl("t"), UP, ctrl("t"), ENTER], before="x\\n"),
]

# Differences that are meant or accepted: name -> why. research/14-ui.md explains them.
KNOWN = {
    "tty-default /dev/nope": "fzf takes the device number of the file behind stderr for a terminal; bff falls back to /dev/tty",
    "tty-default ''": "the same",
}


def run_case(case, tool):
    t = Term(case.script.replace("{args}", case.args), tool, case.data, case.rows, case.cols, case.before, case.env)
    shots = []
    try:
        t.pump(5, lambda: b"\x1b[?2004h" in t.raw or t.read("done") is not None)
        t.settle(least=0.25)
        shots.append(("start", t.looks(), t.rows()))
        for step in case.steps:
            if t.read("done") is not None: break
            if isinstance(step, tuple): t.size(step[1], step[2])
            elif step: t.key(step)
            t.settle(least=0.18 if step == "" or isinstance(step, tuple) else 0.05)
            shots.append((step, t.looks(), t.rows()))
        ended = t.done(2)
        if ended: t.settle(quiet=0.03)
        home = t.dir.encode()
        err = (t.read("sherr") or b"").replace(home, b"")
        return dict(shots=shots, ended=ended, rc=(t.read("rc") or b"").strip(), out=(t.read("out") or b"").replace(home, b""), err=err, left=t.left_over() if ended else ["still running"])
    finally:
        t.end()


def differences(case, bff, fzf):
    out = []
    for i, (a, b) in enumerate(zip(bff["shots"], fzf["shots"])):
        if a[2] != b[2]:
            rows = [f"      {y:2} bff {x!r}\n         fzf {z!r}" for y, (x, z) in enumerate(zip(a[2], b[2])) if x != z]
            out.append(f"text after step {i} {a[0]!r}:\n" + "\n".join(rows))
        elif a[1] != b[1] and not case.text_only:
            rows = []
            for y, (x, z) in enumerate(zip(a[1], b[1])):
                spots = [c for c in range(len(x)) if x[c] != z[c]]
                if spots: rows.append(f"      {y:2} column {spots[0]} ({len(spots)} cells) bff {x[spots[0]]} fzf {z[spots[0]]}")
            out.append(f"colours after step {i} {a[0]!r}:\n" + "\n".join(rows))
    if len(bff["shots"]) != len(fzf["shots"]): out.append(f"steps: bff {len(bff['shots'])} fzf {len(fzf['shots'])}")
    for what in ("ended", "rc", "out", "err"):
        if bff[what] != fzf[what]: out.append(f"{what}: bff {bff[what]!r} fzf {fzf[what]!r}")
    if bff["left"]: out.append("left behind: " + ", ".join(bff["left"]))
    return out


def compare(case):
    for attempt in range(2):
        found = differences(case, run_case(case, BFF), run_case(case, FZF))
        if not found: break
    return found


def main():
    p = argparse.ArgumentParser()
    p.add_argument("-k", default=""); p.add_argument("-v", action="store_true"); p.add_argument("--list", action="store_true"); p.add_argument("-j", type=int, default=14)
    p.add_argument("--part", default="1/1", help="first of 3 parts is 1/3")
    o = p.parse_args()
    from interactive_alone import ALONE
    cases = [c for c in CASES if o.k in c.name]
    alone = [(n, f) for n, f in ALONE if o.k in n]
    part, parts = map(int, o.part.split("/"))
    cases, alone = cases[part - 1::parts], alone[part - 1::parts]
    if o.list: print("\n".join([c.name for c in cases] + ["alone: " + n for n, _ in alone])); return 0
    if not os.access(BFF, os.X_OK) or not FZF: print("need bff (BFF=...) and fzf"); return 2
    version = subprocess.run([FZF, "--version"], capture_output=True, text=True).stdout
    if not version.startswith(VERSION): print("need fzf " + VERSION + ", found " + version); return 2
    failed = known = 0
    with concurrent.futures.ProcessPoolExecutor(o.j) as pool:
        for case, found in zip(cases, pool.map(compare, cases)):
            if not found: continue
            if case.name in KNOWN: known += 1; print(f"known {case.name}: {KNOWN[case.name]}"); continue
            failed += 1
            print(f"FAIL {case.name}   {case.args}")
            for f in found[:None if o.v else 1]: print("   " + (f if o.v else f.split("\n")[0]))
    print(f"compared with fzf: {len(cases) - failed - known} of {len(cases)} the same, {known} known, {failed} different", flush=True)
    bad = 0
    with concurrent.futures.ProcessPoolExecutor(min(o.j, 4)) as pool:
        for (name, _), problem in zip(alone, pool.map(run_alone, [n for n, _ in alone])):
            if problem: bad += 1; print(f"FAIL alone: {name}: {problem}")
    print(f"alone: {len(alone) - bad} of {len(alone)} passed")
    return 1 if failed or bad else 0


def run_alone(name):
    from interactive_alone import ALONE
    try: return dict(ALONE)[name]()
    except Exception as e: return f"{type(e).__name__}: {e}"


if __name__ == "__main__": sys.exit(main())
