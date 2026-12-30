#!/usr/bin/env python3
r"""Compares the paths that the walkers of bff and the real fzf find.

    python3 test/walker.py [--bff PATH] [--fzf PATH] [DIRECTORY...]

Uses a generated tree with links, loops, hidden files, odd names and an unreadable directory, and the
given directories. Left out on purpose: names that begin with `.\` and roots like `.//a`, which fzf
cuts to paths that do not exist.
"""

import argparse
import collections
import itertools
import os
import pathlib
import pty
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
KINDS = ["file", "dir", "file,dir", "file,follow", "dir,follow", "file,dir,follow,hidden", "file,hidden", "file,dir,hidden", "follow", "dir,hidden"]
SKIPS = [None, "", "a", "a/b", "/b", "b/c,node_modules", ".git,sub,x y", "./a", "up", "a/"]
ROOTS = [None, ["."], ["a"], ["./a"], ["a/"], [".hidden"], ["a", "sub"], ["a", "a"], [".."], ["../tree"], ["link-to-a"], ["a/b/../b"], ["loop"], ["."] * 2, ["sub/deep/down"], ["locked"], ["./"], ["link-to-a/"], ["ABSOLUTE"], ["ABSOLUTE/a"], ["../tree/a/.."], ["a//b"]]


def make_tree(base):
    tree = base / "tree"
    for directory in ["a/b/c", ".hidden/in", "sub/deep/down/under", "node_modules/m", ".git/objects", "x y", "locked/in", "empty", "sub/a/b", "sub/.dot/z", "uml\u00e4ut", "ab", "b", "sub/node_modules/n"]:
        (tree / directory).mkdir(parents=True)
    for file in ["f", ".dotfile", "a/1", "a/.2", "a/b/3", "a/b/c/4", ".hidden/5", ".hidden/in/6", "sub/7", "sub/deep/down/8", "sub/deep/down/under/9", "node_modules/m/10", ".git/config", "x y/a b", "locked/11",
                 "locked/in/12", "sub/a/b/13", "sub/.dot/z/14", "uml\u00e4ut/\u00f6", "ab/15", "b/16", "sub/node_modules/n/17", "'quote\"", "-dash", "a/\ttab", "..double", "back\\slash"]:
        (tree / file).write_text("")
    for link, target in {"link-to-a": "a", "link-to-file": "f", "dangling": "nowhere", "loop": ".", "sub/up": "..", "sub/deep/to-sub": "../../sub", "to-root": "/", "a/b/to-link": "../../link-to-a", "self": "self",
                         ".hidden-link": "a", "sub/deep/abs": str(tree / "a/b"), "outside": str(base / "other"), "sub/parent": str(base), "hidden-target": ".hidden", "sub/tree-link": "../../tree"}.items():
        (tree / link).symlink_to(target)
    os.mkfifo(tree / "pipe")
    (base / "other/back").mkdir(parents=True)
    (base / "other/file").write_text("")
    (base / "other/back/tree").symlink_to(tree)
    (base / "other/loop").symlink_to("../other")
    (tree / "locked").chmod(0o000)
    return tree


def walk(program, arguments, directory):
    """The paths a program lists with a terminal as input, and the seconds it took."""
    parent, child = pty.openpty()
    env = {k: v for k, v in os.environ.items() if not k.startswith("FZF_")}
    started = time.monotonic()
    try:
        done = subprocess.run([program, "--filter", "", *arguments], stdin=child, capture_output=True, cwd=directory, env=env, timeout=15)
    finally:
        os.close(parent)
        os.close(child)
    return collections.Counter(done.stdout.split(b"\n")[:-1]), time.monotonic() - started, done


def compare(args, arguments, directory):
    theirs, slow, _ = walk(args.fzf, arguments, directory)
    ours, fast, done = walk(args.bff, arguments, directory)
    if theirs == ours:
        return True, sum(ours.values()), slow, fast
    print("DIFFERENT", arguments, directory, done.returncode, done.stderr[:200])
    print("   only fzf:", sorted((theirs - ours).elements())[:12])
    print("   only bff:", sorted((ours - theirs).elements())[:12])
    return False, sum(ours.values()), slow, fast


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bff", default=str(HERE / "bin/bff"))
    parser.add_argument("--fzf", default=shutil.which("fzf"))
    parser.add_argument("directories", nargs="*")
    args = parser.parse_args()
    failed = count = 0
    base = pathlib.Path(tempfile.mkdtemp()).resolve()
    tree = make_tree(base)
    try:
        cases = [(k, s, None) for k, s in itertools.product(KINDS, SKIPS)] + [(k, None, r) for k, r in itertools.product(KINDS[2:6], ROOTS)]
        for kinds, skip, roots in cases:
            arguments = ["--walker", kinds]
            if skip is not None:
                arguments += ["--walker-skip", skip]
            if roots is not None:
                arguments += ["--walker-root", *[r.replace("ABSOLUTE", str(tree)) for r in roots]]
            count += 1
            failed += not compare(args, arguments, tree)[0]
        for directory in args.directories:
            for kinds in ["file,follow,hidden", "file,dir,hidden"]:
                same, paths, slow, fast = compare(args, ["--walker", kinds], directory)
                count += 1
                failed += not same
                print(f"{directory} {kinds}: {paths} paths, fzf {slow:.3f} s, bff {fast:.3f} s")
    finally:
        (tree / "locked").chmod(0o755)
        shutil.rmtree(base)
    print(f"{count} walks, {failed} differ")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
