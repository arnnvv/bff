# 13. Command line, shell scripts, walker and history

What `src/cli`, `src/shell`, `src/walk` and `src/history` do, how they were compared with fzf 0.77.0, and what is still open.

## Options

`bff.cli.load` reads `$FZF_DEFAULT_OPTS_FILE`, `$FZF_DEFAULT_OPTS` and the arguments into one typed `Options`. Every option, key, event and action of fzf 0.77 is parsed, in all forms, with fzf's error texts.

- **Word splitting is not a shell's.** `#` starts a comment, `;` or `|` ends the text, `\n` in double quotes is a newline, `$HOME` stays as it is. Taken from the behaviour of the real program.
- **`--version`** prints `0.77.0 (bff 0.1.0)`. The number is what plugins compare.
- **Out-of-range numbers** are only refused after the last argument, because a later option may replace them.
- `bff --compat` prints the lists below; `src/cli/compat.blood` holds them.

| No effect | Refused, exit 2 |
|---|---|
| `--tmux`, `--popup` | `--listen`, `--listen-unsafe` |
| `--ambidouble` | `--fish`, `--nushell` |
| `--no-winpty`, `--proxy-script`, `--force-tty-in` | `--bench`, `--profile-*` |
| `FZF_TMUX`, `FZF_TMUX_OPTS`, `FZF_API_KEY` | `--preview2` and its actions, `restore-excluded`, `change-header-lines` (refused by the UI) |

New options: `--compat`, `--doctor`, `--link=DIR`.

## Shell scripts

`--bash` and `--zsh` are fzf's scripts, merged into one per shell, calling `bff`. Functions and widgets keep fzf's names, because user configurations refer to them. fzf's licence is in both scripts and in `THIRD-PARTY-NOTICES.md`.

- `--link=DIR` makes `DIR/fzf` a link to bff. It never replaces a file.
- `--doctor` shows the programs, the settings and who owns Ctrl-T, Ctrl-R, Alt-C and Tab. It changes nothing itself, but starts the user's shell once in a session of its own, which runs the start-up files.

## Walker

Up to 8 threads. Each keeps the directories it finds and gives some away only when others wait. With `follow`, links to a directory above the root are skipped by comparing device and inode, not paths.

On macOS writing to a pipe whose reader has left kills the process, so `walk.open` ignores SIGPIPE. `src/walk`'s test caught this; a `reload` during the walk would have ended bff.

Walk and `--filter ''` together, one run each, with `bff.filter.stream` (times include the start of the program):

| Tree | Paths | fzf | bff |
|---|---|---|---|
| `ref/`, `file,follow,hidden` | 10,426 | 0.058 s | 0.015 s |
| `/usr/share`, `file,follow,hidden` | 35,676 | 0.132 s | 0.041 s |
| `/usr/share`, `file,dir,hidden` | 20,157 | 0.035 s | 0.027 s |

These are single runs on a machine other work was using, not a benchmark.

## Checks

| Check | Result |
|---|---|
| `test/options.py`: command lines against fzf, exit status and output | 13,684 command lines, 9,585 of them rejected by fzf: 0 differ in status or output, 26 in the wording of an error |
| `test/walker.py`: sets of paths, generated tree and real directories | 192 walks, 0 differ |
| `test/shell.py`: keys in interactive zsh 5.9 and bash 3.2, private HOME | 35 checks, 0 fail |
| `cli_tests`, `history_tests`, `walk_tests` (most cases from fzf's `options_test.go`) | 17 tests, all pass |

Two kinds of paths are left out of the walker comparison on purpose: fzf shortens names that begin with `.\` and roots like `.//a` to paths that do not exist.

## Not verified

- The bindings of the bash script for bash 4 and later. Only bash 3.2 was available; the script passes `bash -n` there. bash 3 takes another path for all three keys.
- The scripts ran against the option parser and `--filter`, not the interactive finder.
- Linux: nothing was run there.
- A path with a newline is one item in fzf. Here it is split, unless `--read0` is set, because the walker feeds the engine through a pipe.
