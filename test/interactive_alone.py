"""Cases of interactive.py that check bff alone: speed, robustness, cleaning up and job control.
Each returns None, or what was wrong."""
import os, random, re, select, signal, subprocess, time
from interactive import BFF, BS, DOWN, ENTER, ESC, TAB, UP, Term, ctrl, numbers

SMALL = numbers(50)
RUN = "fzf %s <$D/in >$D/out"


def finish(t, rc=None, out=None, after=5):
    """Checks the end of a program that was told to leave."""
    if not t.done(after): return "still running"
    t.settle(quiet=0.05)
    got = (t.read("rc") or b"").strip()
    if rc is not None and got != b"%d" % rc: return f"exit status {got!r}, not {rc}; {t.read('sherr')!r}"
    if out is not None and t.read("out") != out: return f"printed {t.read('out')[:60]!r}, not {out[:60]!r}"
    if t.left_over(): return "left behind: " + ", ".join(t.left_over())


def with_term(check, *args, **options):
    t = Term(*args, **options)
    try: return check(t)
    finally: t.end()


def cpu(pid):
    out = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    parts = re.split("[:.]", out)
    return int(parts[0]) * 60 + int(parts[1]) + int(parts[2]) / 100


# Speed and order

def early():
    def check(t):
        if not t.see("first", 1): return "nothing shown while the input is open"
        t.key(ENTER); return finish(t, 0, b"first\n")
    return with_term(check, "(echo first; sleep 3; echo second) | fzf >$D/out", BFF)


def idle():
    def check(t):
        t.see("50/50"); t.settle(); pid, before, drawn = t.finder(), None, len(t.raw)
        before = cpu(pid); t.pump(3); used = cpu(pid) - before
        if used > 0.01 or len(t.raw) != drawn: return f"{used} s of CPU and {len(t.raw) - drawn} bytes while idle"
        t.key(ESC); return finish(t, 130)
    return with_term(check, RUN % "--preview 'echo {}'", BFF, SMALL)


def wakes():
    """Output of commands shows up while nobody types."""
    def check(t):
        t.see("50/50")
        for want in ("late one", "late two"):
            if not t.see(want, 2): return f"no {want!r}"
        t.key(ctrl("t"))
        if not t.see("in the back>", 2): return "no output of the background transform"
        t.key(ESC); return finish(t, 130)
    return with_term(check, RUN % "--preview 'sleep 0.4; echo late one; sleep 0.6; echo late two' --bind 'ctrl-t:bg-transform-prompt(sleep 0.5; echo \"in the back>\")'", BFF, SMALL)


def reload_sync():
    def check(t):
        t.see("50/50"); t.key(ctrl("t")); t.pump(0.5)
        if not any("50/50" in l for l in t.rows()): return "the old list did not stay: " + repr(t.rows()[-2:])
        t.key(UP); t.pump(0.1)
        if not any(l.startswith("▌ 2") for l in t.rows()): return "the old list can't be used"
        if not t.see("20/20", 3): return "the new list did not come: " + repr(t.rows()[-2:])
        t.key(ENTER); return finish(t, 0)
    return with_term(check, RUN % "--bind 'ctrl-t:reload-sync(seq 101 110; sleep 0.9; seq 111 120)'", BFF, SMALL)


# Input

def burst():
    def check(t):
        t.see("50/50"); text = "".join(random.choice("abcdefghij") for _ in range(280))
        t.key(text); t.settle(); t.key(ENTER); return finish(t, 1, text.encode() + b"\n")
    return with_term(check, RUN % "--print-query", BFF, SMALL)


def split_escape():
    def check(t):
        t.see("50/50")
        for part in (b"\x1b", b"[", b"A", b"\x1b[", b"A", b"\x1bO", b"A"): t.key(part); time.sleep(0.01)
        t.settle(); t.key(ENTER); return finish(t, 0, b"4\n")
    return with_term(check, RUN % "", BFF, SMALL)


def split_character():
    def check(t):
        t.see("50/50")
        for byte in "é日".encode(): t.key(bytes([byte])); time.sleep(0.01)
        t.settle(); t.key(ENTER); return finish(t, 1, "é日\n".encode())
    return with_term(check, RUN % "--print-query", BFF, SMALL)


def typed_before():
    """Keys typed before the program starts are not lost."""
    def check(t):
        t.key("4"); t.key("2"); t.see("> 42"); t.settle(); t.key(ENTER); return finish(t, 0, b"42\n")
    return with_term(check, "sleep 0.3; stty -icanon </dev/tty; " + RUN % "--height 10" + "; r=$?; stty icanon </dev/tty; (exit $r)", BFF, SMALL)


def kitty():
    def check(t):
        t.see("50/50"); t.key(b"\x1b[52;1u" + b"\x1b[50;1u"); t.settle()
        if "> 42" not in t.rows(): return "keys not understood: " + repr(t.rows()[-1])
        t.key(b"\x1b[99;5u"); return finish(t, 130)
    return with_term(check, RUN % "", BFF, SMALL, env={"TERM": "xterm-kitty"})


# Hostile input

def exact(data, query, want):
    def check(t):
        t.settle(least=0.3); t.key(query); t.settle(quiet=0.4, most=8); t.key(ENTER); return finish(t, 0, want, 10)
    return lambda: with_term(check, RUN % "", BFF, data)


HUGE = b"start " + b"x" * 10_000_000 + b" needle"

# Hostile terminals

def one_cell():
    def check(t):
        t.settle(least=0.3); t.key("a"); t.settle(); t.key(ENTER); return finish(t, 0, b"ab\n")
    return with_term(check, RUN % "--preview 'echo {}' --border", BFF, b"zzz\nab\nyyy\n", rows=1, cols=1)


def storm():
    def check(t):
        dice = random.Random(7); t.see("100000/100000"); end = time.time() + 1.5
        while time.time() < end:
            t.size(dice.randint(1, 60), dice.randint(1, 200)); t.key(dice.choice(["1", "2", BS, UP, DOWN])); t.pump(0.005)
        t.size(24, 80); t.settle(least=0.3); t.key(ctrl("u")); t.key("777"); t.settle(least=0.3)
        rows = t.rows()
        if rows[-1] != "> 777" or not rows[-3].startswith("▌ 777"): return "wrong screen: " + repr([l[:20] for l in rows[-4:]]) + repr(t.raw[-600:])
        t.key(ENTER); return finish(t, 0, b"777\n")
    return with_term(check, RUN % "", BFF, numbers(100000))


def storm_inline():
    def check(t):
        dice = random.Random(8); t.see("50/50")
        for _ in range(60): t.size(dice.randint(2, 40), dice.randint(5, 120)); t.key(UP); t.pump(0.01)
        t.size(24, 80); t.settle(least=0.4); t.key("42"); t.settle(); t.key(ENTER); return finish(t, 0, b"42\n")
    return with_term(check, RUN % "--height 40%", BFF, SMALL)


def stale(count, wait):
    def check(t):
        t.pump(wait) if wait else t.see(f"{count}/{count}", 10)
        t.key(b"4242\r")
        if not t.done(10): return "still running"
        if t.read("out") != b"4242\n": return f"printed {t.read('out')!r}"
        return finish(t, 0)
    return lambda: with_term(check, RUN % "", BFF, numbers(count))


# Leaving

BUSY = ("--preview 'echo ready; cat {f} >/dev/null; sleep 987.1' "
        "--bind 'ctrl-t:reload(echo 1; echo {+f} >/dev/null; sleep 987.2),ctrl-x:bg-transform-header(cat {f} >/dev/null; sleep 987.3),"
        "ctrl-y:become(echo became)' --with-shell \"$D/sh -c\"")


def sleepers(): return subprocess.run(["pgrep", "-f", "sleep 987[.]"], capture_output=True, text=True).stdout.split()


def leaves(how, rc, break_shell=False):
    """No command and no temporary file is left however bff ends."""
    def check(t):
        t.see("ready"); t.key(ctrl("x")); t.pump(0.2); t.key(ctrl("t")); t.pump(0.3)
        mine = {str(pid) for pid, command in t.children() if "sleep 987" in command}
        if len(mine) < 3: return f"only {len(mine)} commands were running"
        if not os.listdir(t.dir + "/tmp"): return "there was no temporary file"
        if break_shell: os.remove(t.dir + "/sh")
        if isinstance(how, bytes): t.key(how)
        else: os.kill(t.finder(), how)
        wrong = finish(t, rc); t.pump(0.1)
        left = mine & set(sleepers())
        return wrong or (f"{len(left)} commands still run" if left else None)
    return lambda: with_term(check, 'ln -s /bin/sh $D/sh; ' + RUN % BUSY, BFF, SMALL)


def terminal_gone():
    t = Term('ln -s /bin/sh $D/sh; ' + RUN % BUSY, BFF, SMALL)
    try:
        t.see("ready"); t.key(ctrl("t")); t.pump(0.3)
        mine = {str(pid) for pid, command in t.children() if "sleep 987" in command}; pid = t.finder()
        master, t.master = t.master, os.open("/dev/null", os.O_RDWR); os.close(master)
        slave, t.slave = t.slave, os.open("/dev/null", os.O_RDWR); os.close(slave)
        time.sleep(1)
        alive = subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0
        if alive: os.kill(pid, signal.SIGKILL); return "still running without a terminal"
        if mine & set(sleepers()): return "commands still run"
        if os.listdir(t.dir + "/tmp"): return "temporary files are left"
    finally: t.end()


def endless_sigterm():
    def check(t):
        t.pump(1); start = time.time(); os.kill(t.finder(), signal.SIGTERM); wrong = finish(t, 130)
        return wrong or (f"took {time.time() - start:.1f} s" if time.time() - start > 0.7 else None)
    return with_term(check, "yes abcdef | fzf >$D/out", BFF)


# Job control, in an interactive shell

def in_shell(check, line):
    t = Term("bash --norc --noprofile -i </dev/tty >/dev/tty 2>/dev/tty", BFF, SMALL)
    try:
        t.see("$ "); t.key(line + "\r"); return check(t)
    finally: t.end()


def suspend(options):
    def check(t):
        if not t.see("50/50"): return "did not start"
        t.key("4"); t.settle(); t.key(ctrl("z"))
        if not t.see("Stopped", 2): return "did not stop: " + repr([l for l in t.rows() if l])
        t.key("echo in the shell\r")
        if not t.see("in the shell", 2): return "the shell does not work"
        t.key("fg\r"); t.settle(least=0.4)
        if "> 4" not in t.rows() or not any("14/50" in l for l in t.rows()): return "not redrawn: " + repr(t.rows())
        t.key("2"); t.settle(); t.key(ENTER); t.settle(least=0.2)
        if t.read("out") != b"42\n": return f"printed {t.read('out')!r}"
    return lambda: in_shell(check, f"fzf {options} --bind ctrl-z:ignore,ctrl-z:toggle-sort,ctrl-z:ignore <$D/in >$D/out".replace(" --bind ctrl-z:ignore,ctrl-z:toggle-sort,ctrl-z:ignore", ""))


def reload_sync_typing():
    """The old list still answers while the new one is being made."""
    def check(t):
        t.see("50/50"); t.key(ctrl("t")); t.pump(0.2); t.key("33")
        if not t.see("1/50", 1): return "the old list was not searched: " + repr([l for l in t.rows() if l])
        t.key(ENTER); return finish(t, 0, b"33\n")
    return with_term(check, RUN % "--bind 'ctrl-t:reload-sync(sleep 2; echo zz)'", BFF, SMALL)


def reload_sync_background():
    """A process left in the background may keep the output of `reload-sync` open for ever."""
    def check(t):
        t.see("50/50"); t.key(ctrl("t")); t.pump(0.5); t.key("x")
        if not t.see("> x", 1): return "a key was not drawn"
        t.key(ctrl("c")); return finish(t, 130, after=1)
    return with_term(check, RUN % "--bind 'ctrl-t:reload-sync(echo a; sleep 4 &)'", BFF, SMALL)


def tail_selection():
    """A selected line that `--tail` drops is no longer selected."""
    def check(t):
        t.see("10/10"); t.pump(0.2); t.key(TAB)
        if not t.see("(1)", 1): return "nothing was selected"
        if not t.see("(0)", 4): return "still selected"
        t.settle(); t.key(ENTER); return finish(t, 0, b"51\n")
    return with_term(check, "(seq 20; sleep 1; seq 21 60; sleep 1) | fzf -m --tail 10 >$D/out", BFF)


def stray_signals():
    """Signals that would end bff with the terminal in raw mode."""
    def check(t):
        t.see("50/50"); pid = t.finder()
        for number in (signal.SIGUSR1, signal.SIGUSR2, signal.SIGALRM, signal.SIGPIPE): os.kill(pid, number); t.pump(0.05)
        t.key("33"); t.see("1/50"); t.key(ENTER); return finish(t, 0, b"33\n")
    return with_term(check, RUN % "", BFF, SMALL)


def no_temporary():
    def check(t):
        if not t.see("can't write a temporary file", 2): return "no message"
        t.key(ESC); return finish(t, 130)
    return with_term(check, "TMPDIR=/nonexistent fzf --preview 'cat {f}' <$D/in >$D/out", BFF, SMALL, cols=200)


def huge_sizes():
    most = 2 ** 63 - 1
    for option in (f"--margin={most}", f"--padding={most}", f"--header-lines={most}", f"--threads={most}", f"--preview 'echo hi' --preview-window={most}"):
        def check(t):
            t.see(">", 2); t.key(ESC); return finish(t, 130)
        wrong = with_term(check, RUN % option, BFF, SMALL)
        if wrong: return option + ": " + wrong


def execute_suspend():
    """Ctrl-Z in a command of `execute` stops it alone or is ignored, but bff must come back."""
    def check(t):
        if not t.see("50/50"): return "did not start"
        t.key(ctrl("t"))
        if not t.see("in the command", 2): return "the command did not run"
        t.key(ctrl("z")); t.pump(0.4); t.key("done\r"); t.settle(least=0.4)
        if any("Stopped" in l for l in t.rows()): t.key("fg\r"); t.settle(least=0.4); t.key("done\r"); t.settle(least=0.4)
        if not any("50/50" in l for l in t.rows()): return "bff did not come back: " + repr([l for l in t.rows() if l])
        t.key(ENTER); t.settle(least=0.2)
        if t.read("out") != b"1\n": return f"printed {t.read('out')!r}"
    return in_shell(check, "fzf --bind 'ctrl-t:execute(echo in the command; read x </dev/tty)' <$D/in >$D/out")


ALONE = [
    ("first list before the input ends", early), ("idle", idle), ("commands wake the screen", wakes), ("reload-sync keeps the old list", reload_sync),
    ("reload-sync while typing", reload_sync_typing), ("reload-sync with a background process", reload_sync_background),
    ("tail drops a selection", tail_selection), ("stray signals", stray_signals), ("no temporary files", no_temporary), ("huge sizes", huge_sizes),
    ("burst of keys", burst), ("split escape sequences", split_escape), ("split characters", split_character), ("keys typed before the start", typed_before),
    ("kitty keys", kitty),
    ("badutf8", exact(b"zzz\na\xffb\xc3(c\nyyy\n", "b", b"a\xffb\xc3(c\n")), ("nul", exact(b"zzz\na\0b\nyyy\n", "b", b"a\0b\n")),
    ("crlf", exact(b"zzz\r\nab\r\nyyy\r\n", "b", b"ab\r\n")), ("nofinal", exact(b"zzz\nyyy\nab", "b", b"ab\n")),
    ("long10m", exact(b"zzz\n" + HUGE + b"\nyyy\n", "needle", HUGE + b"\n")),
    ("one cell", one_cell), ("storm of sizes", storm), ("storm of sizes with height", storm_inline),
    ("stale", stale(100000, 0)), ("stale2m", stale(2000000, 0)), ("staleload", stale(2000000, 0.5)),
    ("leaves nothing: accept", leaves(ENTER, 0)), ("leaves nothing: abort", leaves(ESC, 130)), ("leaves nothing: ctrl-c", leaves(ctrl("c"), 130)),
    ("leaves nothing: become", leaves(ctrl("y"), 0)), ("leaves nothing: become fails", leaves(ctrl("y"), None, True)),
    ("leaves nothing: SIGINT", leaves(signal.SIGINT, 130)), ("leaves nothing: SIGTERM", leaves(signal.SIGTERM, 130)), ("leaves nothing: SIGHUP", leaves(signal.SIGHUP, 130)),
    ("leaves nothing: terminal gone", terminal_gone), ("SIGTERM in endless input", endless_sigterm),
    ("suspend", suspend("")), ("suspend with height", suspend("--height 10")), ("ctrl-z in execute", execute_suspend),
]
