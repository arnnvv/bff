# Running the tests

You need fzf 0.77 in your `PATH`, because most tests run the same thing through bff and fzf and compare. Put a build of bff at `test/bin/bff`.

The terminal tests also need pyte:

```sh
pip install --target test/.deps pyte
```

The unit tests:

```sh
cd src && blood test
```

The rest, from the top directory:

```sh
python3 test/differential.py --seeds 0:500    # --filter on random input
python3 test/interactive.py                   # what's on the screen, key by key
python3 test/options.py                       # which command lines are accepted
python3 test/walker.py                        # listing files
python3 test/shell.py                         # the shell scripts
python3 test/shell_interactive.py             # Ctrl-R, Ctrl-T, Alt-C and ** in bash and zsh
python3 test/plugins.py --plugins DIR         # fzf.vim, fzf-lua and fzf-tab, cloned into DIR
```

`bench/scoreboard.sh` measures speed and memory. It needs the other finders in `bench/rivals` and test data in `bench/data`, neither of which is in the repository.
