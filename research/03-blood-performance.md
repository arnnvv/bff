# Blood 0.0.26 as the engine for bff

Toolchain: `blood 0.0.26 (#26b18274)`, Apple M2 (4P+4E), Apple clang 21. Source refs are relative to `ref/blood` (HEAD ed0e723, dated 2026-12-29, one day after the v0.0.26 release), so std source may be slightly ahead of the installed binary; every API used below was compiled with the installed binary.

Evidence labels: **[ran]** = I compiled it with `blood check`, built it, and ran a small correctness case. **[asm]** = I read the generated code. **[src]** = read in source. **[issue]** = reported on GitHub, not reproduced by me. No benchmarks were run, so there are no speed numbers of mine here.

## Bottom line

Blood can express the whole engine safely: persistent workers, shared immutable chunks, generation-based cancellation, append while scanning, reusable scratch. SIMD lowers to the instructions you would choose by hand, with a few gaps. Nothing found is a hard blocker.

Recommended shape:

1. Reader task reads stdin into fresh `Bytes` blocks, cuts at the last newline, freezes each as `Shared<Chunk>` and appends the handle to `Mutex<Vec<Shared<Chunk>>>`; `ready: Atomic<u64>` is the published length.
2. N workers live inside one `scope`, one `Channel` each, asleep in `recv`.
3. A keystroke bumps `latest: Atomic<u64>` and sends one `Shared<Scan>` to each worker. `Scan` holds the needle, the frozen `upto`, and an atomic claim cursor.
4. Workers check `latest` once per chunk claim (add a check inside the chunk if chunks are large), keep scratch in locals, and send one `Part` back.
5. Selection exits with `std.sys.Process.exit(code)` after restoring the terminal, because a reader blocked in `read(2)` cannot be joined.

## 1. How bgrep and bfd get their speed

| Area | What they do | Where |
|---|---|---|
| Ingest, small files | One 64 KiB read into a warm per-worker buffer, no zero-fill, no trailing EOF read under 64 KiB | `apps/bgrep/file/read.blood:1-21` |
| Ingest, large files | 256 KiB streaming blocks (`CHUNK`, sized to stay in L2); from 2 MiB (`HUGE`) parallel `pread` stripes | `apps/bgrep/file/read.blood:10,19`, `file/pread_par.blood` |
| mmap | Mostly avoided. Walked files are mapped only on Linux; explicit files only under `--mmap` | `apps/bgrep/file/huge.blood:103,116,189` |
| Scheduling, one big input | `std.tasks.run_workers` plus an `Atomic<u64>` claim index | `apps/bgrep/file/pread_par.blood:501-526, 589-593` |
| Scheduling, tree walk | Private LIFO stack per worker; the shallow half is donated through a `Channel` only when the idle counter is non-zero | `pkg/walk/par_walk.blood:273` (donate), `:300` (`next_job`) |
| Worker cap | bgrep auto-caps at 16 (4 for a single file); bfd caps macOS at 8 because of APFS contention | `apps/bgrep/walk/workers.blood:5-9`, `apps/bfd/par_walk.blood:147-150` |
| Output | Private `Bytes` sink per worker, flushed whole under one mutex; ordered output uses a reorder frontier with byte caps | `apps/bgrep/walk/explicit.blood:42-51`, `walk/reorder_sink.blood`, `walk/workers.blood:35-39` |
| Allocation | Scratch structs owned by the worker, `.clear()` between items, capacity trimmed past a cap; buffer pools across waves | `apps/bfd/par_walk.blood:9,140-145`, `pread_par.blood:8-42` |
| SIMD | `u8x32` compare, then OR + `any()` to skip, `bitmask()` only on a hit; byte-lane accumulators for counting | `std/bytes/ops.blood:575-600`, `apps/bgrep/prefilter/count.blood:64-95` |
| Directory listing | `getattrlistbulk(2)` on macOS: names, kinds and sizes in one syscall | `pkg/walk/darwin_bulk.blood` |

`bench/1brc` adds two ideas: 32 MiB mmap windows claimed by an atomic counter, and a packed hot table flushed into an exact cold one (`blood_1brc.blood:1-26`).

bfzf already fans out with `par_map` over newline-aligned spans, one bounded top-K heap per worker, then a merge (`apps/bfzf/main.blood:1322-1365`). It only does so from 2 MiB and 65,536 records (`:1368-1369`), forks afresh each call, has no cancellation, and reads all input first when sorting. Those four are what bff must replace.

### Reusable versus private

| Reusable package | App-private: copy the idea |
|---|---|
| `pkg/fuzzy`: `Matcher.new`, `Matcher.scan_ascii_records` (`fuzzy.blood:3169`), `score_ascii_window`, `match_indices_folded_into`, `ScanHit`, query parser (`next_query_token`, `parse_query_token`), `AnchorSlot` | bfzf `QueryPlan`, `push_top_k`, `merge_runs`, `split_records`, `bucket_order_*` (all `priv` or bare `fn` in an app) |
| `pkg/walk`: `StealShared`, `StealWorker`, ignore rules, bulk listing (needs `allow_ffi: true`) | bgrep prefilters, reorder sink, pread waves |
| `std.bytes.find_byte/2/3`, `find_stop_nibble`, `rfind_byte`, `find_non_ascii`, `load_u64_le` | bfd output formatting |

`Matcher` keeps its score rows, bonus table and backtrack matrix between calls (`fuzzy.blood:1018-1042`), so one per worker is the right granularity. Its DP is already vectorized at `i16x16` within one candidate (`:1549-1760`); a frizbee-style inter-candidate kernel would be new code. Its limits are a 256-byte needle and a 4,096-byte window (`:112,116`).

## 2. Concurrency patterns

All snippets are one package, `app`, that passes `blood check`, `blood build` and 4 small tests. The built program reported `hits 8000 16000` (correct before and after appending to a live pool), and `(printf 'a\nb'; sleep 0.3; printf 'c\nd\n') | app` reported 7 bytes in 2 chunks, so partial reads and line carry-over work.

| Capability | Possible? | API |
|---|---|---|
| One read-only buffer, N workers | Yes | capture a `[u8]` in `fork` / `run_workers` |
| Pool that survives keystrokes | Yes | `scope` + `fork` + `Channel`, or `std.sys.Thread.spawn` |
| Cancel a running scan | Yes, cooperative only | `Atomic<u64>` generation, or `CancelSource` |
| Append while readers scan | Yes with immutable chunks; no with one growing `Vec` | `Mutex<Vec<Shared<Chunk>>>` + `Atomic` length |
| Per-worker scratch | Yes | worker locals, or `par_for_chunks_mut` slots |
| Atomics | Yes | `std.sync.Atomic<T>`, `std.sync.fence` |
| mmap | Yes, but `ReadMap` cannot go in a `Shared` | `std.os.mmap_ro`, `mmap_ro_fd_at`, `ReadMap.advise` |
| Partial stdin reads | Yes | `std.sys.Stdio.read_in`, `read_in_max` |

### Key signatures

```text
std.tasks.run_workers<T>(workers: u64, run_one: |u64| -> T from {}) -> Vec<T> needs { Tasks }
std.tasks.par_for_chunks_mut<T: std.Portable>(mut items: [T], chunk_len: u64, f: |u64, mut [T]| -> () from {}) needs { Tasks }
std.sync.Atomic.{new, load, store, swap, fetch_add, fetch_sub, fetch_and, fetch_or, compare_exchange}; no fetch_max
std.sync.Shared.new<T: ?Discard + std.Portable + std.Shareable>(move value: T) -> Shared<T>      (linear)
std.sync.Shared.share(s) -> Shared<T>; Shared.with(s, f: |T| -> R) -> R; Shared.release(move s)
std.sync.Mutex.with(m: view Mutex<T>, body: (mut T) -> R fails E) -> R fails E
std.sync.Channel.{new(cap), unbounded(), send, try_send, recv, try_recv, recv_timeout(timeout_ns), close, drain}
std.sys.Thread.spawn<A, T>(move arg: A, options, entry: (move A) -> T) -> Result<Thread<T>, SpawnError<A>> needs { Threads }
std.sys.Stdio.read_in(mut into: std.bytes.Bytes) -> u64 fails { IoError }      (one read; 0 = EOF)
std.os.mmap_ro(path: str) -> std.ReadMap needs { std.os.Libc } fails { std.os.Errno }
std.os.mmap_ro_fd_at(fd: std.os.BorrowedFd, offset: u64, len: u64) -> std.ReadMap
std.ReadMap.view_of(m) -> [u8]; std.ReadMap.advise(m, std.sys.AccessAdvice); std.ReadMap.close(move m)
```

### 2.1 Shared read-only buffer **[ran]**

```blood
namespace app

/// P1: one read-only buffer borrowed by N workers, atomic chunk claiming, per-worker results.
pub fn count_byte(text: [u8], needle: u8, workers: u64) -> u64 needs { std.tasks.Tasks } {
    let next: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0)
    let parts: Vec<u64> = std.tasks.run_workers<u64>(workers, |_w: u64| -> u64 {
        let n: u64 = 0
        loop {
            let i = next.fetch_add(1, std.sync.Ordering.Relaxed)
            let lo = i * 65_536
            if lo >= text.len() { break }
            let hi = std.num.min(lo + 65_536, text.len())
            for b in text[lo..hi] { if b == needle { n += 1 } }
        }
        n
    })
    let _ = std.sync.Atomic.into_inner<u64>(move next)
    let sum: u64 = 0
    for p in parts { sum += p }
    sum
}

test "p1" {
    provide { std.tasks.PoolTasks } {
        let v: Vec<u8> = Vec.filled(200_000, 'a')
        v[70_000] = 'b'
        v[199_999] = 'b'
        assert count_byte(v.view_of(), 'b', 4) == 2
    }
}
```

### 2.2 Persistent pool, cancellation, append-while-scanning **[ran]**

```blood
namespace app

/// One immutable block of whole records. Never mutated after publication.
pub struct Chunk { pub text: std.bytes.Bytes, pub ends: Vec<u32> }

/// Append-only corpus: the reader pushes frozen chunks, workers copy a handle out under the lock.
pub struct Corpus { pub chunks: std.sync.Mutex<Vec<std.sync.Shared<Chunk>>>, pub ready: std.sync.Atomic<u64> }

pub fn Corpus.new() -> Corpus {
    let none: Vec<std.sync.Shared<Chunk>> = Vec.new_linear<std.sync.Shared<Chunk>>()
    Corpus { chunks: std.sync.Mutex.new(move none), ready: std.sync.Atomic.new<u64>(0) }
}

/// Publishes one frozen chunk; `ready` is the snapshot length readers load.
pub fn Corpus.push(c: Corpus, move chunk: Chunk) {
    let h: Option<std.sync.Shared<Chunk>> = .Some(std.sync.Shared.new<Chunk>(move chunk))
    c.chunks.with({ mut v: Vec<std.sync.Shared<Chunk>> =>
        if move std.mem.replace(mut h, .None) is .Some(x) { v.push_linear(move x) }
    })
    if move h is .Some(x) { std.sync.Shared.release<Chunk>(move x) }
    let _ = c.ready.fetch_add(1, std.sync.Ordering.Release)
}

pub fn Corpus.at(c: Corpus, i: u64) -> std.sync.Shared<Chunk> {
    c.chunks.with({ mut v: Vec<std.sync.Shared<Chunk>> => std.sync.Shared.share<Chunk>(v[i]) })
}

pub fn Corpus.close(move c: Corpus) {
    let Corpus { chunks, ready: _ } = move c
    std.sync.Mutex.into_inner(move chunks).drain_with({ move x => std.sync.Shared.release<Chunk>(move x) })
}

/// A scan request. `upto` freezes the snapshot; `next` is the shared claim cursor.
pub struct Scan { pub gen: u64, pub needle: u8, pub upto: u64, pub next: std.sync.Atomic<u64> }

/// What one worker reports for one scan.
pub struct Part { pub gen: u64, pub worker: u64, pub hits: u64, pub finished: bool }

/// Long-lived worker: owns its scratch, sleeps in `recv`, drops a scan when `latest` moves on.
pub fn work(
    id: u64, corpus: Corpus, latest: std.sync.Atomic<u64>,
    jobs: std.sync.Channel<std.sync.Shared<Scan>>, done: std.sync.Channel<Part>,
) needs { std.tasks.Tasks } {
    let scratch: Vec<u32> = Vec.with_capacity(4096) // reused for every chunk of every keystroke
    while move (try jobs.recv()) is .Ok(job) {
        let part = std.sync.Shared.with<Scan, Part>(job, { s: Scan =>
            let hits: u64 = 0
            let ok = true
            loop {
                if latest.load(std.sync.Ordering.Relaxed) != s.gen { ok = false; break }
                let i = s.next.fetch_add(1, std.sync.Ordering.Relaxed)
                if i >= s.upto { break }
                let h = corpus.at(i)
                hits += std.sync.Shared.with<Chunk, u64>(h, { c: Chunk => scan_chunk(c, s.needle, mut scratch) })
                std.sync.Shared.release<Chunk>(move h)
            }
            Part { gen: s.gen, worker: id, hits, finished: ok }
        })
        std.sync.Shared.release<Scan>(move job)
        let _ = done.send(part)
    }
}

priv fn scan_chunk(c: Chunk, needle: u8, mut scratch: Vec<u32>) -> u64 {
    scratch.clear()
    let t: [u8] = c.text.view_of()
    for i in 0..t.len() { if t[i] == needle { scratch.push(i.to_u32()) } }
    scratch.len()
}

/// One jobs channel per worker, so every worker sees every scan exactly once.
pub fn session(workers: u64) -> (u64, u64, u64) needs { std.tasks.Tasks } {
    let corpus = Corpus.new()
    let latest: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0)
    let done: std.sync.Channel<Part> = std.sync.Channel.unbounded<Part>()
    let boxes: Vec<std.sync.Channel<std.sync.Shared<Scan>>> = Vec.new_linear<std.sync.Channel<std.sync.Shared<Scan>>>()
    for _ in 0..workers { boxes.push_linear(std.sync.Channel.unbounded<std.sync.Shared<Scan>>()) }
    let first: u64 = 0
    let second: u64 = 0
    let stale: u64 = 0
    scope {
        let tasks: Vec<std.tasks.Task<(), std.tasks.NoError>> = Vec.new_linear<std.tasks.Task<(), std.tasks.NoError>>()
        for w in 0..workers { tasks.push_linear(fork { work(w, corpus, latest, boxes[w], done) }) }
        for _ in 0..8u64 { corpus.push(Chunk { text: std.bytes.Bytes.from_vec(Vec.filled(1000, 'x')), ends: [] }) }
        let a = submit(corpus, latest, boxes.view_linear(), 'x')
        for _ in 0..workers { let p = done.recv() ?? Part { gen: 0, worker: 0, hits: 0, finished: false }; if p.gen == a { first += p.hits } }
        // append while the pool lives, then supersede one scan with the next
        for _ in 0..8u64 { corpus.push(Chunk { text: std.bytes.Bytes.from_vec(Vec.filled(1000, 'x')), ends: [] }) }
        let _ = submit(corpus, latest, boxes.view_linear(), 'x')
        let b = submit(corpus, latest, boxes.view_linear(), 'x')
        for _ in 0..workers * 2 { let p = done.recv() ?? Part { gen: 0, worker: 0, hits: 0, finished: false }; if p.gen == b { second += p.hits } else if !p.finished { stale += 1 } }
        for w in 0..workers { boxes[w].close() }
        tasks.drain_with({ move t => std.tasks.Task.join_ok(move t) })
    }
    boxes.drain_with({ move c => c.close_drain({ move s => std.sync.Shared.release<Scan>(move s) }) })
    done.release()
    corpus.close()
    (first, second, stale)
}

/// Publishing the new generation is the cancel signal for every older scan.
pub fn submit(corpus: Corpus, latest: std.sync.Atomic<u64>, boxes: [std.sync.Channel<std.sync.Shared<Scan>>], needle: u8) -> u64 {
    let gen = latest.fetch_add(1, std.sync.Ordering.AcqRel) + 1
    let job = std.sync.Shared.new<Scan>(Scan { gen, needle, upto: corpus.ready.load(std.sync.Ordering.Acquire), next: std.sync.Atomic.new<u64>(0) })
    for i in 0..boxes.len() {
        match move boxes[i].send(std.sync.Shared.share<Scan>(job)) {
            .Ok(_) => (),
            .Err(.Full { item }) => std.sync.Shared.release<Scan>(move item),
            .Err(.Closed { item }) => std.sync.Shared.release<Scan>(move item),
        }
    }
    std.sync.Shared.release<Scan>(move job)
    gen
}

test "p2" {
    provide { std.tasks.PoolTasks } {
        let (a, b, _) = session(3)
        assert a == 8000
        assert b == 16000
    }
}
```

Notes:

- `WaitFlag` and `Latch` are single-use (there is no reset), so they cannot wake a pool repeatedly. Use `Channel` (or `Barrier`, which has generations).
- One channel per worker gives each worker each scan exactly once. A single MPMC channel does not guarantee that.
- The corpus lock is taken once per chunk claim, so chunks need enough lines to make that negligible.
- Every `Shared` handle is linear: each path must `release` it. The compiler enforces this.
- `std.tasks.scope_token().cancel()` called from a helper can cancel nothing (#11483 **[issue]**). A plain generation atomic avoids the question.
- `Channel.recv` parks with no periodic wakeups; `recv_timeout`, `sleep` and `Poll.wait` wake about once a second on macOS (#4106 **[issue]**).
- Copy-on-write snapshots (arc-swap) are not available: #271 and #5702 are open, and there is no `RwLock` (#2282).

### 2.3 Streaming stdin **[ran]**

```blood
namespace app

/// P3: partial stdin reads, cut at the last newline, carry the tail into the next chunk.
pub fn ingest(corpus: Corpus, step: u64) -> u64 needs { std.sys.Stdio } fails { std.sys.IoError } {
    let tail: std.bytes.Bytes = std.bytes.Bytes.new()
    let total: u64 = 0
    loop {
        let b: std.bytes.Bytes = std.bytes.Bytes.with_capacity(step + tail.len() + std.sys.READ_SPARE)
        b.push_bytes(tail.view_of())
        tail.clear()
        let eof = false
        while b.len() + std.sys.READ_SPARE <= b.cap() {
            let n = std.sys.Stdio.read_in(mut b)? // one read(2); gives the pool token back while blocked
            if n == 0 { eof = true; break }
            total += n
            if std.bytes.rfind_byte(b.view_of(), '\n') is .Some(_) { break } // publish early: first paint
        }
        if !eof {
            let cut = match std.bytes.rfind_byte(b.view_of(), '\n') { .Some(i) => i + 1, .None => 0 }
            tail.push_bytes(b.view_of()[cut..b.len()])
            b.truncate(cut)
        }
        if b.len() > 0 { corpus.push(freeze(move b)) }
        if eof { return total }
    }
}

pub fn freeze(move text: std.bytes.Bytes) -> Chunk {
    let ends: Vec<u32> = []
    let t: [u8] = text.view_of()
    let at: u64 = 0
    while at < t.len() {
        let e = std.bytes.find_byte(t, at, t.len(), '\n')
        ends.push(e.to_u32())
        at = e + 1
    }
    Chunk { text, ends }
}
```

`read_in` needs only `Stdio`, no FFI, and returns the task pool's run token while blocked (`std/sys/host.blood:370-372`). It always wants at least `READ_SPARE` = 4,096 bytes free and grows the buffer otherwise, hence the capacity guard. As written it publishes one chunk per read that contains a newline: good for first paint, but it makes many small chunks from a slow pipe, so coalesce after the first few. Avoid `Stdio.read_all_bytes`: about 3.1x input size in peak RSS (#8195 **[issue]**).

### 2.4 mmap **[ran]**

```blood
namespace app

/// P4: map a file once and share the view with the pool.
pub fn count_file(path: str, needle: u8) -> u64 needs { std.os.Libc, std.tasks.Tasks } fails { std.os.Errno } {
    let map: std.ReadMap = std.os.mmap_ro(path)?
    defer std.ReadMap.close(move map) ?? ()
    map.advise(.Sequential) ?? ()
    count_byte(map.view_of(), needle, std.tasks.Tasks.width())
}

/// P4b: `ReadMap` itself is not `Shareable`; borrow its view across scoped forks instead.
pub fn two_readers(path: str) -> u64 needs { std.os.Libc, std.tasks.Tasks } fails { std.os.Errno } {
    let map: std.ReadMap = std.os.mmap_ro(path)?
    defer std.ReadMap.close(move map) ?? ()
    let text: [u8] = map.view_of()
    let half = text.len() / 2
    scope {
        let a = fork { std.bytes.find_byte(text, 0, half, '\n') }
        let b = fork { std.bytes.find_byte(text, half, text.len(), '\n') }
        std.tasks.Task.join_ok(move a) + std.tasks.Task.join_ok(move b)
    }
}
```

`Shared<ReadMap>` is refused: `no impl of Shareable`. To mix mapped and piped input, copy blocks into `Bytes`, or keep the map alive in the frame that owns the `scope` and lend its view. `std.os.*` calls need `ffi: Ffi {}` in `package.blood`; `std.sys.Fs.mmap_ro_os(path)` needs only `Fs` and worked in a package with no `ffi` field **[ran]**.

### 2.5 Dedicated OS thread, padded counters, cancel token **[ran]**

```blood
namespace app

/// P5: a dedicated OS reader thread with its own capability root; talks through a `Sink`.
pub struct ReaderArg { pub out: std.sync.Sink<std.bytes.Bytes>, pub cap: u64 }

pub fn spawn_reader(ch: std.sync.Channel<std.bytes.Bytes>) -> bool needs { std.sys.Threads, std.sys.Stdio } {
    let arg = ReaderArg { out: ch.sink(), cap: 65_536 }
    match move std.sys.Thread.spawn(move arg, { move a: ReaderArg => read_loop(move a) }) {
        .Ok(t) => { std.sys.Thread.join(move t); true },
        .Err(e) => {
            let std.sys.Thread.SpawnError { arg: back, error: _ } = move e
            let ReaderArg { out, cap: _ } = move back
            out.release()
            false
        },
    }
}

priv fn read_loop(move a: ReaderArg) needs { std.sys.Stdio } {
    let ReaderArg { out, cap } = move a
    loop {
        let b = std.bytes.Bytes.with_capacity(cap)
        let n = std.sys.Stdio.read_in(mut b) ?? 0
        if n == 0 { break }
        if out.send(move b) is .Err(_) { break }
    }
    out.release()
}

/// P5b: false-sharing-free per-worker counters.
pub struct Stats { pub slots: Vec<std.sync.CachePadded<std.sync.Atomic<u64>>> }
pub fn Stats.new(n: u64) -> Stats {
    let slots: Vec<std.sync.CachePadded<std.sync.Atomic<u64>>> = Vec.with_capacity(n)
    for _ in 0..n { slots.push(std.sync.CachePadded.new(std.sync.Atomic.new<u64>(0))) }
    Stats { slots }
}
pub fn Stats.add(s: Stats, w: u64, n: u64) {
    let r: [std.sync.CachePadded<std.sync.Atomic<u64>>] = s.slots.view_of()
    let _ = std.sync.Atomic.fetch_add(r[w].value, n, .Relaxed)
}

/// P5c: cooperative cancel through the structured token instead of a generation.
pub fn cancel_demo() -> bool needs { std.tasks.Tasks } {
    let src = std.tasks.CancelSource.new()
    let flag: std.sync.Atomic<u32> = std.sync.Atomic.new<u32>(0)
    scope {
        let t = fork { while !src.is_cancelled() { flag.store(1, std.sync.Ordering.Release) } }
        while flag.load(std.sync.Ordering.Acquire) == 0 {}
        src.cancel()
        std.tasks.Task.join_ok(move t)
    }
    std.tasks.CancelSource.close(move src)
    true
}
test "p5" { provide { std.tasks.PoolTasks } { assert cancel_demo() } }
```

- `Thread.spawn` closures capture nothing; everything goes through `arg`. For bff, forks in one scope are simpler because they can borrow locals.
- `s.slots[w].value.fetch_add(..)` on a `Vec<CachePadded<Atomic>>` is refused with a misleading `not_copyable`; take `view_of()` first, as above.
- Returning a `CachePadded` value from `fork` compiles and then traps (#12046 **[issue]**). Return plain values.

### 2.6 Disjoint mutable scratch, timed wait, lane shift **[ran]**

```blood
namespace app
/// P6b: per-worker scratch owned by the caller, one disjoint `mut` slot per worker, kept across calls.
pub struct Scratch { pub hits: Vec<u32>, pub row: Vec<i16> }
pub fn wave(text: [u8], mut slots: Vec<Scratch>, needle: u8) -> u64 needs { std.tasks.Tasks } {
    let w = slots.len()
    std.tasks.par_for_chunks_mut(mut slots, 1, { i: u64, mut s: [Scratch] =>
        s[0].hits.clear()
        let lo = text.len() * i / w
        let hi = text.len() * (i + 1) / w
        for at in lo..hi { if text[at] == needle { s[0].hits.push(at.to_u32()) } }
    })
    let n: u64 = 0
    for s in slots { n += s.hits.len() }
    n
}
/// P6c: hot-path allocation check for a warmed worker.
test "p6 warm wave allocates nothing per hit" {
    provide { std.tasks.PoolTasks } {
        let slots: Vec<Scratch> = [Scratch { hits: Vec.with_capacity(1000), row: [] }, Scratch { hits: Vec.with_capacity(1000), row: [] }]
        let v: Vec<u8> = Vec.filled(1000, 'z')
        assert wave(v.view_of(), mut slots, 'z') == 1000
        assert wave(v.view_of(), mut slots, 'z') == 1000
    }
}
/// P6d: scheduler-friendly timed wait: UI blocks for a result or the frame deadline.
pub fn wait_part(done: std.sync.Channel<Part>, ns: u64) -> Option<Part> {
    match move done.recv_timeout(ns) { .Ok(p) => .Some(p), .Err(_) => .None }
}
/// P6e: consecutive lane shift of an i16 DP row (the lowering is `ext`/`tbl` or `vpslldq`).
@inline(always) @overflow(wrap)
pub fn shl1(v: simd<i16, 8>, fill: i16) -> simd<i16, 8> {
    let x = v.to_array()
    std.simd.i16x8.from_array([fill, x[0], x[1], x[2], x[3], x[4], x[5], x[6]])
}
@inline(always)
pub fn umax16(a: simd<u16, 16>, b: simd<u16, 16>) -> simd<u16, 16> { std.simd.u16x16.select(a > b, a, b) }
```

The `umax16` and `shl1` helpers there are checked but not exercised by a test. The same shapes were checked in assembly (section 3).

Growing a `Vec` that a fork has borrowed is refused at compile time (`live_view: cannot mutate or move v while a view of it is still live`), so that data race cannot be written by accident.

### 2.7 Leaving while the reader is blocked **[ran]**

```blood
namespace ex
/// Forked reader blocked in read(2) on a silent pipe; `Process.exit` leaves without joining it.
fn reader(got: std.sync.Atomic<u64>) needs { std.sys.Stdio } {
    let b = std.bytes.Bytes.with_capacity(65_536)
    loop {
        let n = std.sys.Stdio.read_in(mut b) ?? 0
        if n == 0 { break }
        let _ = got.fetch_add(n, .Relaxed)
        b.clear()
    }
}
pub fn main() -> u8 {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let got: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0)
        scope {
            let t = fork { reader(got) }
            std.sys.Clock.sleep(std.time.millis(100))
            std.sys.Stdio.eprintln("got ${got.load(.Relaxed)} width ${std.tasks.Tasks.width()}")
            std.sys.Process.exit(3)
            std.tasks.Task.join_ok(move t)
        }
    }
    0
}
```

With `(echo abc; sleep 2) | ex`, this printed `got 4` and exited 3 without waiting for the pipe to close. Joining instead would hang until EOF. `defer`s do not run on that path, so close the terminal host first. `std.sys.read_fd_within` offers a timed alternative, but reads at most 4,096 bytes per call and needs `std.os.Libc`.

## 3. SIMD

### Lowering **[asm]**

arm64 is the installed compiler's object code. x86 is Blood's emitted IR compiled with Apple clang at `-O2 -march=x86-64-v3`, since cross-archiving needs `llvm-ar`, which is not installed.

| Operation | arm64 | x86-64-v3 |
|---|---|---|
| `u8x16 ==` + `.bitmask()` | `cmeq`, `and`, 3x `addp` + constant load | `vpcmpeqb`, `vpmovmskb` |
| `u8x32 ==` + `.bitmask()` | 2x `cmeq`, 2x `and`, 3x `addp` | same two, on ymm |
| `u8x64 ==` + `.bitmask()` | 4x `cmeq`, 4x `and`, 4x `addp` | not checked |
| `.any()` on `boolx16` | `cmeq`, `shrn`, `fmov` | `vpmovmskb` |
| `u8x16.swizzle(tbl, idx)` | one `tbl` | `vpaddusb` + `vpshufb`; only `vpshufb` if `idx & 15` is visible |
| `sat_add` / `sat_sub` u8 | `uqadd` / `uqsub` | `vpaddusb` / `vpsubusb` |
| `u8x16.max`, `i16x8.max` | `umax`, `smax` | `vpmaxub`, `vpmaxsw` |
| u16 max via `select(x > y, x, y)` | `umax.8h` | `vpmaxuw` |
| `alignr` | `ext` | `vpalignr` |
| `i16x16.widen_u8` | `ushll` / `ushll2` | `vpmovzxbw` |
| i16 lane shift via `to_array` / `from_array` | one `tbl` | `vpslldq` |
| i16 horizontal max via array + loop | `smaxv` | `vphminposuw` |
| `a + b` without `@overflow(wrap)` | adds `uqadd`, `eor`, `umaxv` and a branch | adds `vpmaxub`, `vpxor`, `vptest` |

Consequences: 64-byte masks are the best value on arm64 (barely more reduction work than 16 bytes). On x86 the guide recommends two `u8x32` over one `u8x64` (`docs/guide/perf.md`). To skip non-matching blocks on arm64, test `.any()` and build the mask only on a hit, as `find_byte` does.

### Present and missing

`u8x16`, `u8x32` and `u8x64` have splat, load, store, load_tail, compare, select, min, max, sat_add, sat_sub, swizzle, alignr, in_range, to_ascii_lower, popcount, compress, reduce_add, wrapping_add/sub. `i16x8` and `i16x16` have min, max, saturating and wrapping arithmetic, madd and widening.

| Missing | Workaround |
|---|---|
| **`u16x8` entirely** (`std.simd.u16x8.splat` is `unbound_name`) | `i16x8` (scores fit in i16), or `u16x16` |
| `u16x16.min` / `max` / `wrapping_add` | `select(a > b, a, b)`; `+` under `@overflow(wrap)` |
| Narrowing i16 to u8 (#11667) | keep the DP in one width; the array route is slow |
| Bitcast between vector shapes (#8397) | `store` then `load` through a stack array |
| Horizontal max on u8/i16 | array + loop, which LLVM recognised for i16 |
| Tables over 16 entries, gather, prefetch in the public API | two swizzles plus select; scalar loads |
| `compress` off AVX-512 | portable fallback, so assume slow |

### Vectors passing through memory (#11724)

Confirmed on 0.0.26. An `@inline(never)` helper taking and returning `simd<u8, 16>` returned through memory on arm64 (`str q0, [x0]`, reloaded by the caller), and passed both arguments and result through memory on x86. The issue measured a 5x slower loop when even a cold, never-taken call through a function value did this.

Rules for bff:

- Mark every helper with a vector parameter or result `@inline(always)`.
- Pass slices and offsets, or integer masks, across real call boundaries. `pkg/fuzzy` passes `u64` masks this way.
- No calls through stored function values in a loop that holds live vectors.
- Large programs can silently leave `@inline(always)` functions out of line (#2423 **[issue]**), so check hot functions with `blood profile bff.main --fn NAME --asm`.

`BLOOD_CPU` defaults to `apple-m1` on Macs and `x86-64-v3` on x86, so default x86 builds need AVX2. `std.cpu.has_*()` feature tests exist (`std/cpu/lib.blood`), but I did not test choosing a kernel at run time.

## 4. Checks, clones and profiling

There is no unchecked index in the public API; you restructure until LLVM removes the check. Results from arm64 assembly:

| Pattern | Result |
|---|---|
| `for i in 0..t.len() { t[i] }` and `for b in t` | no check, vectorized |
| `for i in a..b { t[i] }` or `for x in t[a..b]` | one check before the loop, vectorized |
| `while i + 32 <= t.len()` with `u8x32.load(t, i)` | no per-iteration bounds check |
| the same without `@overflow(wrap)` | keeps a trap edge |
| `lut[b.to_u64()]` with `lut: [u8; 256]`, `b: u8` | no check |
| `o[i] = a[i] + b[i]` over three slices | checks remain, about 94 instructions |
| the same after `if b.len() < n \|\| o.len() < n { return }` | no checks, about 54 instructions |
| offsets loaded from an array (`t[ends[i]]`) | a check on every access |
| `i32` sum, checked | **not vectorized**: `adds` + `b.vs` per element |
| `i32` sum under `@overflow(wrap)` | vectorized |

So:

1. Put `@overflow(wrap)` on every kernel. Prove ranges by design and test them; division by zero still traps.
2. Compare all slice lengths once at kernel entry.
3. Recompute masks locally from `len()`; a mask stored in a struct field keeps its check (#10763 **[issue]**).
4. For line offsets, slice the line once (`let line = text[a..b]`) and work inside it.
5. Closures passed to non-`@inline` functions go through a pointer: `sort_unstable_by` is about 2x `sort_unstable` (#2542 **[issue]**). Give the hit type an `Ord` or a packed `u64` key. (Small callees can still be inlined: `slice.any` was in my build.)
6. Avoid the cloning defaults: `Vec.get`, `Vec.slice`, `filter`, `find`, `Map.get`. Use `v[i]`, `view_of()[a..b]`, `get_view`, `retain`.
7. Bind `let line: view str = s[a..b]`; without the annotation it becomes an owned `str` that allocates above 23 bytes.
8. Allocation is not free even in release: growth touches TLS counters and atomics (#10764 **[issue]**). Preallocate.

### Tools

| Need | Command |
|---|---|
| Hot lines, callers | `blood profile bff.main --lines`, `--callers NAME` |
| Assembly of one function | `blood profile bff.main --fn NAME --asm` |
| Remaining traps and spills | `blood profile bff.main --static` **[ran]** |
| Which checks the front end proved | `blood profile bff.main --prove` **[ran]** (before LLVM, so it overstates what survives) |
| Allocations | `--alloc`, `--heap-live`; in code `std.perf.heap_allocs()`, `buffer_copies()` (per thread) |
| Regression gate | `--save TAG`, `--compare TAG` (exit 2 if instructions, allocations or copies rise) |
| Against fzf | `--against CMD` |

`blood bench` cannot run code that `needs` anything, including `PoolTasks` (#9150). `BLOOD_KEEP_SYMS=1 blood build` keeps names for `objdump`. Release options worth measuring: `--opt 3`, `--lto thin`, `--pgo`, and `--symbols`, which compiles std with the program and so inlines helpers the prebuilt std calls out of line (#10675 **[issue]**).

## 5. Rough edges, ranked

| # | Problem | Impact on bff | Workaround |
|---|---|---|---|
| 1 | `pkg/tui`'s `run_with_host` is `priv` (`pkg/tui/engine/settle.blood:779`, #2929) | `tui.run` expects the keyboard on fd 0, which is our pipe | Drive `pkg/terminal` directly: `terminal.host_open_fds(tty_fd, out_fd, opts)` is public (`pkg/terminal/host.blood:402`). See `spike/tty` |
| 2 | A blocked stdin reader cannot be joined | Enter would hang on an endless pipe | 2.7: restore the terminal, then `Process.exit` |
| 3 | Vectors cross calls through memory (#11724) | Several-fold slowdown in a kernel | `@inline(always)`, integer masks, check asm |
| 4 | Any trap in any worker ends the process, exit 101 (#9085) | One bad index loses the session | Fuzz the kernels against a scalar reference |
| 5 | Small blocks freed by another thread are not reused promptly; growth can be unbounded (#2670, seen on macOS) | Leak over a long session if workers send `str` or small `Vec`s | Send plain numbers or recycle big buffers; never per-line owned strings |
| 6 | macOS keeps freed large buffers resident (#5309) | Memory numbers look bad if buffers regrow | Fixed-size chunks, no doubling, reuse result buffers |
| 7 | No atomic snapshot swap or `RwLock` | A lock per chunk claim | Mutex over the handle list, larger chunks |
| 8 | `blood check` misses errors `blood build` reports (`worker_violation`, #2658) | False green | Run `blood build` in the gate |
| 9 | `v[i] + f()?` can skip the bounds check on `v[i]` when `f` fails (#3996) | A wrong index stays hidden; no bad memory read | `let x = v[i]` first |
| 10 | Mutex and channel spin loops lack a pause hint (#11325) | Some waste under contention | Do not contend: claim big chunks |
| 11 | Hot-loop speed can vary with code alignment, about 1.7x in one report (#598) | Noisy benchmarks | Compare several builds before believing small deltas |
| 12 | False TSan report when a `Thread` and a task share a channel (#9134) | Noise | Use forks only |
| 13 | bfzf has open Unicode (NFD, #10747) and early-exit (#11518) bugs | Inherited if we copy its code | Normalize at ingest; stream |

## Not verified

- Any runtime speed: throughput, wake latency of `Channel`, cost of `Shared` reference counts, or whether `PoolTasks` places workers on performance cores.
- Items marked **[issue]**: reported by others, some on Linux, Windows or older versions.
- x86 behaviour on real hardware, and what Blood's own x86 driver flags produce.
- Whether `Vec<CachePadded<T>>` storage is really 128-byte aligned on the heap.
- `--opt 3`, `--lto`, `--pgo` effects; long-session memory behaviour.
- Linux and Windows builds of any snippet.
