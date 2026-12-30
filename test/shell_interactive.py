#!/usr/bin/env python3
"""The scripts of `bff --zsh` and `bff --bash` with the real finder on the screen: presses CTRL-R,
CTRL-T, ALT-C and ** in an interactive shell with a private HOME, chooses with the keyboard, and
checks what the shell gets. test/shell.py covers the scripts' options.

    python3 test/shell_interactive.py [--shell bash|zsh] [-v]

BFF=/path/to/fzf runs fzf's own scripts, to see what they do."""
import argparse, fcntl, os, subprocess, sys, termios
import interactive as I
from interactive import ctrl, alt, ENTER, ESC, TAB, UP

HISTORY = ["echo first", "echo 'needle in history' > $OUT", "echo first", "echo third"]


class Shell(I.Term):
    def __init__(s, name):
        s.name = name
        super().__init__("true", I.BFF, rows=24, cols=90)
        s.p.wait()
        # The end of the first session took its terminal away.
        os.close(s.master); os.close(s.slave)
        s.master, s.slave = os.openpty(); s.size(24, 90); s.raw = b""
        home, work = s.path("home"), s.path("work")
        for d in ("sub dir/inner", "other"): (work / d).mkdir(parents=True)
        for f in ("plain", "it's odd", "sub dir/inner/deep file", "other/$x"): (work / f).write_text(f"content of {f!r}\n")
        if not I.BFF.endswith("/fzf"): os.symlink(I.BFF, s.dir + "/bin/bff")
        script = subprocess.run([I.BFF, "--" + name], capture_output=True, check=True).stdout
        (home / "script").write_bytes(script)
        (home / ".history").write_text("\n".join(HISTORY) + "\n")
        sizes = "HISTSIZE=100 SAVEHIST=100" if name == "zsh" else ""
        (home / (".zshrc" if name == "zsh" else ".bashrc")).write_text(f"HISTFILE=~/.history {sizes}\nPS1='READY '\nsource ~/script\n")
        env = dict(HOME=str(home), PATH=s.dir + "/bin:/usr/bin:/bin:/usr/sbin:/sbin", TERM="xterm-256color", LC_ALL="en_US.UTF-8",
                   TMPDIR=s.dir + "/tmp", OUT=s.dir + "/result", SHELL="/bin/" + name, BASH_SILENCE_DEPRECATION_WARNING="1")
        def lead():
            os.setsid(); fcntl.ioctl(s.slave, termios.TIOCSCTTY, 0)
        s.p = subprocess.Popen(["/bin/" + name, "-i"], preexec_fn=lead, stdin=s.slave, stdout=s.slave, stderr=s.slave, env=env, cwd=work)
        if not s.see("READY", 10): raise SystemExit("no prompt: " + repr(s.raw[-300:]))
        s.settle()

    def pick(s, typed, key, query, expect_on_screen, *choose):
        """Opens the finder with `key`, filters, and chooses. False if the list never showed the wanted line."""
        s.key(typed); s.settle()
        start = len(s.raw); s.key(key)
        if not s.pump(8, lambda: b"\x1b[?2004h" in s.raw[start:] and any("/" in l and "─" in l for l in s.rows())): return False
        s.settle(); s.key(query)
        shown = s.see(expect_on_screen); s.settle()
        for k in choose: s.key(k); s.settle()
        return shown

    def result(s, line):
        """What the finished command line leaves in $OUT."""
        s.key(line); s.pump(5, lambda: s.read("result")); s.settle()
        out = s.read("result"); (s.path("result")).unlink(missing_ok=True)
        s.key(ctrl("c")); s.settle(); s.key("clear\r"); s.settle()
        return None if out is None else out.decode().rstrip("\n")


def checks(s):
    work = os.path.realpath(s.dir + "/work")
    yield "CTRL-T one file", s.pick("cat ", ctrl("t"), "odd", "it's odd", ENTER) and s.result(" > $OUT\r"), '''content of "it's odd"'''
    yield "CTRL-T two files", s.pick("cat ", ctrl("t"), "odd | $x", "other/$x", TAB, TAB, ENTER) and s.result(" > $OUT\r"), '''content of "it's odd"\ncontent of 'other/$x\''''
    yield "CTRL-T cancelled", s.pick("echo kept ", ctrl("t"), "odd", "it's odd", ESC) and s.result("> $OUT\r"), "kept"
    yield "CTRL-R", s.pick("", ctrl("r"), "needle", "needle in history", ENTER) and s.result("\r"), "needle in history"
    # The Readline macro for bash 3 loses the line, in fzf's script too.
    if s.name == "zsh": yield "CTRL-R cancelled", s.pick("echo typed > $OUT", ctrl("r"), "", "echo", ESC) and s.result("\r"), "typed"
    yield "ALT-C", s.pick("", alt("c"), "inner", "sub dir/inner", ENTER) and s.result("pwd > $OUT\r"), work + "/sub dir/inner"
    s.key("cd ../..\r"); s.settle()
    yield "ALT-C cancelled", s.pick("", alt("c"), "inner", "sub dir/inner", ESC) and s.result("pwd > $OUT\r"), work
    yield "** for a file", s.pick("cat **", TAB, "plain", "plain", ENTER) and s.result(" > $OUT\r"), "content of 'plain'"
    yield "** below a directory", s.pick("cat sub\\ dir/**", TAB, "deep", "deep file", ENTER) and s.result(" > $OUT\r"), "content of 'sub dir/inner/deep file'"
    yield "cd **", s.pick("cd **", TAB, "oth", "other", ENTER) and s.result("\rpwd > $OUT\r"), work + "/other"
    s.key("cd ..\r"); s.settle()
    yield "unset **", s.pick("unset **", TAB, "HOME", "HOME", ENTER) and s.result("\x01echo \x05> $OUT\r"), "unset HOME"
    yield "** cancelled", s.pick("cat plain**", TAB, "", "plain", ESC) and s.result("\x05 > $OUT\r"), "content of 'plain'"
    yield "no temporary files", os.listdir(s.dir + "/tmp"), []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shell", choices=["bash", "zsh"], action="append")
    parser.add_argument("-v", action="store_true")
    args, failed = parser.parse_args(), 0
    for name in args.shell or ["bash", "zsh"]:
        s, bad, count = Shell(name), 0, 0
        for what, found, expected in checks(s):
            count += 1
            if found != expected:
                bad += 1; print(f"{name}: {what}: {found!r}, not {expected!r}")
                if args.v: print("\n".join("    " + r for r in s.rows() if r))
        s.end(); failed += bad
        print(f"{name}: {count} checks, {bad} failed")
    return 1 if failed else 0


if __name__ == "__main__": sys.exit(main())
