# 15: Child processes, placeholders and ANSI text

Code: `src/child` (placeholders, environment, processes, preview text) and `src/ansi` (colours, links, cells).

## How it works

- Every command except `execute` and `become` leads its own process group and has one thread, which reads its
  output, waits for it, deletes its temporary files and only then gives up the pid. Killing and giving up the pid
  share a lock, so a reused pid can't be hit.
- Output waits in a queue of 16 messages of at most 64 KiB; then the command is held back by its full pipe.
- `Preview` keeps at most 32 MiB: the beginning, or the end with `follow`.
- C calls are declared in `child/process.blood`, because `std.sys.Command` can't give raw bytes and a pid together.

## Checked against fzf 0.77.0

- Tables ported from `terminal_test.go` and `ansi_test.go`.
- 123 random commands (7 placeholders each; 1 to 4 items; 8 delimiters; sh, fish and nushell quoting) run through
  `become` in both programs under a pty: no difference except the first one below.
- The names of the `FZF_*` variables with default options.

## Differences from fzf

- Invalid UTF-8 in items reaches the command unchanged. fzf passes U+FFFD.
- A replaced preview is killed at once. fzf lets one that has shown nothing run for another 500 ms.
- `execute-silent` and `transform` have their own process group and are killed on exit.
- Links with control characters, and images in previews (sixel, kitty, iTerm2), are dropped.

## Limits

- An argument can't hold a NUL, and the system limits its size (macOS: 1 MiB with the environment; Linux: 128 KiB).
  Larger items need `{f}`. The command then reports why it did not start.
- A process that a command left in the background after ending is not killed, as in fzf. One that calls `setsid` is
  never killed.
- If bff itself is killed with SIGKILL, its commands and temporary files stay.
- `become` leaves its temporary files, as fzf does.
