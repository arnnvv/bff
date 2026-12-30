#!/usr/bin/env python3
"""Runs bff's shell scripts in interactive shells with a private HOME and checks what the keys do.

    python3 test/shell.py [--bff PATH] [--shell NAME] [--verbose]

The `bff` that the scripts find is a wrapper. It notes its arguments and standard input and then runs
the real one with `--filter`, so the options of the scripts have to be valid and the lists real.
"""

import argparse
import os
import pathlib
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent

WRAPPER = r"""#!/bin/sh
printf '%s\n' "$@" > "$NOTES/arguments"
printf '%s\n' "$FZF_DEFAULT_OPTS" > "$NOTES/options"
[ -t 0 ] || { cat > "$NOTES/input"; exec < "$NOTES/input"; }
unset FZF_DEFAULT_OPTS_FILE
"$REAL" "$@" --filter "$(cat "$NOTES/want")" 2> "$NOTES/errors" | if grep -q -e '--read0' "$NOTES/options"; then tr '\0' '\n' | head -n "$(cat "$NOTES/count")"; else head -n "$(cat "$NOTES/count")"; fi
"""

HISTORY = ["echo old", "echo 'tail of history' > result", "echo old"]


class Terminal:
    """An interactive shell in a pseudo terminal."""

    def __init__(self, shell, base, verbose):
        self.base, self.verbose = base, verbose
        env = {"HOME": str(base / "home"), "PATH": f"{base}/bin:/usr/bin:/bin:/usr/sbin:/sbin", "TERM": "xterm-256color", "NOTES": str(base / "notes"),
               "REAL": str(base / "real"), "LC_ALL": "en_US.UTF-8", "TMPDIR": str(base / "tmp"), "FZF_ALT_C_OPTS": "--no-color", "SHELL": shell}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(base / "work")
            os.execve(shell, [shell, "-i"], env)
        self.wait_for("READY")

    def read(self, seconds):
        seen = b""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if select.select([self.fd], [], [], 0.05)[0]:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    break
                # Bash asks for the cursor position to redraw after a completion.
                if b"\x1b[5n" in data:
                    os.write(self.fd, b"\x1b[0n")
                seen += data
        if self.verbose:
            print(repr(seen.decode(errors="replace")))
        return seen.decode(errors="replace")

    def wait_for(self, text):
        seen = ""
        for _ in range(100):
            seen += self.read(0.1)
            if text in seen:
                return
        raise SystemExit(f"the shell never showed {text!r}: {seen[-500:]!r}")

    def type(self, *keys):
        for key in keys:
            os.write(self.fd, key.encode())
            self.read(0.7)

    def close(self):
        os.close(self.fd)
        os.waitpid(self.pid, 0)


class Test:
    def __init__(self, name, args):
        self.name, self.failed, self.count = name, 0, 0
        self.base = pathlib.Path(tempfile.mkdtemp()).resolve()
        for directory in ["home/.ssh", "bin", "notes", "tmp", "work/sub dir/inner", "work/other"]:
            (self.base / directory).mkdir(parents=True)
        for file in ["work/plain", "work/it's odd", "work/sub dir/inner/deep file", "work/other/$x"]:
            (self.base / file).write_text(f"content of {file}\n")
        (self.base / "home/.ssh/config").write_text("Host alpha beta*\nHost gamma\n")
        (self.base / "bin/bff").write_text(WRAPPER)
        (self.base / "bin/bff").chmod(0o755)
        shutil.copy(args.bff, self.base / "real")
        script = subprocess.run([args.bff, "--" + name], capture_output=True, text=True, check=True).stdout
        (self.base / "home/script").write_text(script)
        start = "PS1='READY '\nsource ~/script\n"
        if name == "zsh":
            (self.base / "home/.zshrc").write_text("HISTFILE=~/.history HISTSIZE=100 SAVEHIST=100\n" + start)
            (self.base / "home/.history").write_text("\n".join(HISTORY) + "\n")
        else:
            (self.base / "home/.bashrc").write_text("HISTFILE=~/.history\n" + start)
            (self.base / "home/.history").write_text("\n".join(HISTORY) + "\n")
        self.terminal = Terminal("/bin/" + name, self.base, args.verbose)

    def want(self, query, count=1):
        for old in (self.base / "notes").iterdir():
            old.unlink()
        (self.base / "notes/want").write_text(query)
        (self.base / "notes/count").write_text(str(count))
        result = self.base / "work/result"
        if result.exists():
            result.unlink()

    def note(self, name):
        path = self.base / "notes" / name
        return path.read_text() if path.exists() else None

    def result(self):
        for _ in range(20):
            path = self.base / "work/result"
            if path.exists() and path.read_text():
                return path.read_text().rstrip("\n")
            self.terminal.read(0.1)
        return None

    def check(self, what, found, expected):
        self.count += 1
        good = expected(found) if callable(expected) else found == expected
        errors = self.note("errors")
        if not good or errors:
            self.failed += 1
            print(f"{self.name}: {what}: {found!r}, bff says {errors!r}")

    def run(self):
        t = self.terminal
        self.want("odd | $x", 2)
        t.type("ls ", "\x14", "> result\r")
        self.check("CTRL-T inserts quoted names", self.result(), "it's odd\nother/$x")
        self.check("CTRL-T reads FZF_CTRL_T_OPTS and walks paths", self.note("options"), lambda o: "--scheme=path" in o and "--walker=file,dir,follow,hidden" in o)

        self.want("tail")
        t.type("tail of", "\x12", "\r")
        self.check("CTRL-R runs a command from the history", self.result(), "tail of history")
        # Like fzf's, the script can't see the typed text in bash 3.
        if self.name == "zsh":
            self.check("CTRL-R starts with the typed text", self.note("arguments") + self.note("options"), lambda a: "tail of" in a)
        self.check("CTRL-R lists each command once", self.note("input"), lambda i: i.count("echo old") == 1)

        self.want("inner")
        t.type("\x1bc", "pwd > ~/../work/result\r")
        self.check("ALT-C changes the directory", self.result(), str(self.base / "work/sub dir/inner"))
        self.check("ALT-C reads FZF_ALT_C_OPTS", self.note("options"), lambda o: "--no-color" in o and "--walker=dir,follow,hidden" in o)
        t.type("cd ../..\r")

        self.want("plain")
        t.type("cat **", "\t", "> result\r")
        self.check("** completes a path", self.result(), "content of work/plain")

        self.want("deep")
        t.type("cat sub\\ dir/**", "\t", "> result\r")
        self.check("** completes below a directory", self.result(), "content of work/sub dir/inner/deep file")
        self.check("** starts at the directory", self.note("arguments"), lambda a: "--walker-root=sub dir" in a)

        self.want("oth")
        t.type("cd **", "\t", "\r", "pwd > ../result\r")
        self.check("cd ** completes a directory", self.result(), str(self.base / "work/other"))
        self.check("cd ** lists directories only", self.note("arguments"), lambda a: "dir,follow" in a and "file" not in a)
        t.type("cd ..\r")

        self.want("alpha")
        t.type("ssh **", "\t", "\x01echo \x05> result\r")
        self.check("ssh ** completes a host", self.result(), "ssh alpha")
        self.check("ssh ** lists the hosts", self.note("input"), lambda i: "gamma" in i and "beta" not in i)

        self.want("HOME")
        t.type("unset **", "\t", "\x01echo \x05> result\r")
        self.check("unset ** completes a variable", self.result(), "unset HOME")

        self.want("bin/" + self.name)
        t.type("kill **", "\t", "\x01echo \x05> result\r")
        self.check("kill ** completes a process", self.result(), lambda r: r and re.fullmatch(r"kill \d+", r))

        self.want("nothing matches this")
        t.type("echo kept", "\x14", " > result\r")
        self.check("no choice changes nothing", self.result(), lambda r: r and r.split() == ["kept"])
        t.close()
        shutil.rmtree(self.base)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bff", default=str(HERE / "bin/bff"))
    parser.add_argument("--shell", choices=["bash", "zsh"], action="append")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    failed = 0
    for name in args.shell or ["bash", "zsh"]:
        syntax = subprocess.run(["/bin/" + name, "-n"], input=subprocess.run([args.bff, "--" + name], capture_output=True).stdout, capture_output=True)
        test = Test(name, args)
        test.check("the script has no syntax error", (syntax.returncode, syntax.stderr), (0, b""))
        test.run()
        print(f"{name}: {test.count} checks, {test.failed} failed")
        failed += test.failed
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
