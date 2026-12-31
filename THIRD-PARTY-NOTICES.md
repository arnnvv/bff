# Third-party notices

bff contains parts of the software below.

## fzf

<https://github.com/junegunn/fzf>

The shell scripts that `bff --bash` and `bff --zsh` print (`src/shell/bash.blood`, `src/shell/zsh.blood`) are adapted from fzf 0.77's `shell/` directory. The scripts carry this notice too.

The matcher follows fzf's matching and scoring, the table of accented letters in `src/text/tables.blood` is made from fzf's `src/algo/normalize.go`, and the tests in `src/ansi/ansi_tests.blood` are ported from fzf's.

```
The MIT License (MIT)

Copyright (c) 2013-2026 Junegunn Choi

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## Blood

<https://github.com/anomalyco/blood>

bff is built with Blood 0.0.26 and contains parts of its standard library and packages, under the MIT license in [`licenses/blood/LICENSE`](licenses/blood/LICENSE). Blood itself has code and data from other projects. Its own list is in [`licenses/blood/THIRD-PARTY-NOTICES.md`](licenses/blood/THIRD-PARTY-NOTICES.md), copied whole, so it also names things that bff doesn't use.

## memchr

<https://github.com/BurntSushi/memchr>

Blood's byte search uses this Rust library's table of how common each byte is. Blood says so in its source but not in its list. License: [`licenses/memchr.txt`](licenses/memchr.txt).

## Unicode

<https://www.unicode.org>

The tables in `src/text/tables.blood` and in Blood's library are made from Unicode's data files. License: [`licenses/blood/UNICODE-LICENSE.txt`](licenses/blood/UNICODE-LICENSE.txt).

## Go

<https://go.dev>

`test/gen_tables` makes `src/text/tables.blood` with Go's `unicode` package and `golang.org/x/text`. License: [`licenses/go.txt`](licenses/go.txt).

## musl

<https://musl.libc.org>

Only the Linux builds contain musl. Its notice is in the Linux downloads, taken from the copy they were built with.

## GCC

<https://gcc.gnu.org>

The Linux builds also contain a few small arithmetic routines from GCC's support library, libgcc. Its [runtime library exception](https://www.gnu.org/licenses/gcc-exception-3.1.html) allows that in a program under any license.

---

In the downloads, all of `licenses/` is in one file, `LICENSES-OF-LIBRARIES.txt`.
