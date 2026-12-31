# bff

bff is a fuzzy finder for the terminal, written in [Blood](https://github.com/anomalyco/blood). Pipe a list into it, type a few letters, and pick the line you want. Run it on its own and it lists the files under the current directory.

```sh
bff
git branch | bff
vim "$(bff --preview 'cat {}')"
```

It's meant to stand in for [fzf](https://github.com/junegunn/fzf). It takes fzf's options, reads your `FZF_*` settings and ranks results the same way. A few things are missing, so read [what's different](#whats-different-from-fzf) before you switch.

## Installing it

With Homebrew:

```sh
brew install arnnvv/tap/bff
```

Without it:

```sh
curl -fsSL https://raw.githubusercontent.com/arnnvv/bff/main/install.sh | sh
```

The script puts `bff` in `~/.local/bin`. To put it somewhere else, set `BFF_BIN` for the script: `... | BFF_BIN=/usr/local/bin sh`. Run it again to update, and delete the file to uninstall.

There are builds for macOS 15 or later and for any Linux, on ARM and on Intel or AMD. On Windows, use WSL. The Intel Mac build hasn't been tried on a real machine yet.

To build it yourself you need Blood 0.0.26:

```sh
cd src
blood build --release --opt s --lto full bff.main -o ../bff
```

## Using it in place of fzf

For Ctrl-R, Ctrl-T, Alt-C and `**<Tab>`, add one of these to your shell config:

```sh
source <(bff --zsh)     # ~/.zshrc
eval "$(bff --bash)"    # ~/.bashrc
```

Vim plugins and scripts usually start a program called `fzf`. To give them bff instead, make a link in a directory that comes before the real fzf in your `PATH`:

```sh
mkdir -p "$HOME/.local/bff-bin"
bff --link="$HOME/.local/bff-bin"
```

This won't overwrite an `fzf` that's already there. To go back, delete the link.

If something looks wrong, `bff --doctor` checks your setup. `bff --man` explains every option.

## In scripts

`--filter` skips the screen and prints the matches, best first:

```sh
git branch | bff --filter main
```

## What's different from fzf

This is compared with fzf 0.77. `bff --compat` prints the detailed list.

These don't work yet:

- `--listen`, a second preview window, and the fish and Nushell scripts. bff stops with an error if you ask for them.
- `--tmux`. bff opens in the current pane instead of a popup.
- Images in the preview.

These behave differently:

- If you press Enter while a search is still running, bff waits for it to finish. You won't get a line that doesn't match what you typed.
- Lines that aren't valid UTF-8 come out exactly as they went in. fzf replaces the bad bytes.

## Is it faster?

Than fzf, yes, in everything we timed. The difference is easiest to feel on big lists. This is from an M2 MacBook with 8 GB of memory:

| | bff | fzf |
|---|---|---|
| Results update after a key, 100,000 lines | 2.2 ms | 5.2 ms |
| Results update after a key, 2 million lines | 4 to 12 ms | 43 to 50 ms |
| `--filter` with few matches, 2 million lines | 16 ms | 166 ms |
| Memory after typing, 2 million lines | 95 MB | 637 MB |

It doesn't win everything. If your lists are tiny, [fzy](https://github.com/jhawthorn/fzy) starts about a millisecond sooner, uses less memory, and is a much smaller program. It does a lot less, too.

These are medians of a few runs, so don't read much into small gaps. The [full results](bench/results/2026-12-30-second.md) include the other finders and the cases bff loses.

## Working on bff

[DESIGN.md](DESIGN.md) explains how it works, [test/README.md](test/README.md) how to run the tests. The notes from before and during the work are in `research/`.

## License

bff is [MIT licensed](LICENSE). Its shell scripts are adapted from fzf, which is MIT licensed too. [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) lists that and the other code and data in bff.
