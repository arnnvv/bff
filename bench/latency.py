#!/usr/bin/env python3
"""Keystroke-to-stable-paint latency of a fuzzy picker, measured through a pseudo-terminal.

    latency.py --input FILE --query srvauth --runs 10 [--oracle "fzf --filter {q}"] -- fzf
    latency.py --input FILE --query main --runs 30 --against fzf -- bff
    latency.py --input FILE --query main --tool sk    # adapter from tools.py: prompt, counter, oracle, row check
    latency.py --stream 1000000 --tool fzf      # type while 2M lines arrive at 1M lines/s
    latency.py --stream 200000 --endless 4 --tool fzf   # the input never ends; type for 4 s
    latency.py --selftest                       # error against a fake picker that logs its paints
    latency.py --calibrate                      # floor of this harness: echo round trip of /bin/cat

Needs only the Python 3.8+ standard library. Prints one JSON object.

How "paint done" is decided. The picker runs with a pty as its controlling terminal. Every read
from the pty is stored with the time the read returned; nothing is interpreted while the clock
matters. After --quiet ms without output, the bytes are replayed through a small terminal
emulator and the following must hold, or waiting goes on until --timeout:
  1. a row starts with PROMPT + the query typed so far;
  2. the counter on screen (--counter, "matched/total") shows every input line as the total;
  3. with --oracle, the matched count equals the count the oracle command prints for that query.
"paint" is then the time of the read that made the visible screen (text, colours, cursor) equal to
that final screen for good. Later output that changes nothing visible does not count, and neither
does the quiet time. Output inside a synchronized update (DEC mode 2026) becomes visible only when
the update ends, as in a real terminal. "echo" is the first read after which condition 1 holds.

Error. A read can return late, never early, so times are upper bounds: by the wake-up of this
process and, under load, by scheduling. --selftest measures that error directly. A change arriving later than --quiet after the last output is missed
unless a condition above was still unmet; --oracle is what rules out counting a stale list.
Real terminals add their own parsing and rendering time, which is not measured here.
Without --oracle or --tool a tool that needs longer than --quiet to replace its list is timed on its
OLD list. That happened with skim, fzy and zf, so a run without either prints a warning.

Typing while input loads (--stream). The input is data/stream-2m.txt, sent at a fixed rate. Each
40-byte line holds the first c letters of "quartz" (c = its class, 0 to 6) and no other letter of
that word, so after typing j letters exactly the lines of class >= j match, all with the same score
and length. The best rows are then the first lines of class >= j, and some of them have class
exactly j. So a list shows the answer to query j if and only if the lowest class on screen is j.
No timing assumption is needed. Keys are sent on schedule, whether or not the tool keeps up.
  echo_ms     key sent -> first presented frame whose prompt shows the new query
  reflect_ms  key sent -> first presented frame whose prompt shows the new query and whose rows
              answer it. If the next key comes first, the value is that interval, marked "missed":
              the true delay is longer.
  gap_ms      longest time, from the first list until the input has ended (or typing stops, with
              --endless), without a presented frame that changes the counter or any item row
Only keys sent before the producer has written its last line count.
"""
import argparse, atexit, copy, ctypes, errno, fcntl, json, os, platform, random, re, select, shlex, shutil, signal
import statistics, struct, subprocess, sys, tempfile, termios, time, tty, unicodedata

MAC = sys.platform == "darwin"
CLOCK = time.CLOCK_UPTIME_RAW if MAC else time.CLOCK_MONOTONIC   # the same in every process


def now(): return time.clock_gettime_ns(CLOCK)


# ---------------------------------------------------------------- terminal emulator

class Screen:
    """Enough of xterm to compare pictures: cursor movement, erasing, scrolling, SGR, modes."""
    CSI = re.compile(rb"\x1b\[([<-?]?)([0-9;:]*)([ -/]*)([@-~])")
    STR = re.compile(rb"\x1b[\]PX^_].*?(?:\x07|\x1b\\)", re.S)

    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.y = self.x = 0
        self.wrap = False
        self.sgr = ""
        self.top, self.bot = 0, rows - 1
        self.modes = {25: True, 7: True}
        self.saved = (0, 0)
        self.main = None
        self.unknown = {}
        self.pending = b""
        self.cells = self.blank()

    def blank(self):
        return [[(" ", "")] * self.cols for _ in range(self.rows)]

    def resize(self, rows, cols):
        """As xterm on its alternate screen: keep the top left part, no reflow."""
        fit = lambda g: [(r + [(" ", "")] * cols)[:cols] for r in (g + [[] for _ in range(rows)])[:rows]]
        self.cells, self.main = fit(self.cells), self.main and fit(self.main)
        self.rows, self.cols, self.top, self.bot, self.wrap = rows, cols, 0, rows - 1, False
        self.y, self.x = min(self.y, rows - 1), min(self.x, cols - 1)

    def picture(self):
        cursor = (self.y, self.x) if self.modes.get(25) else None
        return tuple(map(tuple, self.cells)), cursor

    def text(self):
        return ["".join(c for c, _ in row).rstrip() for row in self.cells]

    def scroll(self, n):
        for _ in range(min(abs(n), self.rows)):
            if n > 0:
                del self.cells[self.top]
                self.cells.insert(self.bot, [(" ", "")] * self.cols)
            else:
                del self.cells[self.bot]
                self.cells.insert(self.top, [(" ", "")] * self.cols)

    def newline(self):
        if self.y == self.bot:
            self.scroll(1)
        elif self.y < self.rows - 1:
            self.y += 1

    def put(self, ch):
        if unicodedata.combining(ch) or ch in "\u200d\ufe0f":
            if self.x:
                c, a = self.cells[self.y][self.x - 1]
                self.cells[self.y][self.x - 1] = (c + ch, a)
            return
        w = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if (self.wrap or self.x + w > self.cols) and self.modes.get(7):
            self.x = 0
            self.newline()
        self.wrap = False
        self.cells[self.y][self.x] = (ch, self.sgr)
        if w == 2 and self.x + 1 < self.cols:
            self.cells[self.y][self.x + 1] = ("", self.sgr)
        self.x += w
        if self.x >= self.cols:
            self.x, self.wrap = self.cols - 1, True

    def feed(self, data):
        """Apply bytes; returns the replies a terminal would send."""
        data, self.pending = self.pending + data, b""
        out, i, n = b"", 0, len(data)
        while i < n:
            b = data[i]
            if b == 0x1B:
                m = self.CSI.match(data, i)
                if m:
                    out += self.csi(*m.groups())
                    i = m.end()
                    continue
                m = self.STR.match(data, i)
                if m:
                    if m.group()[:5] in (b"\x1b]10;", b"\x1b]11;") and b"?" in m.group():
                        out += m.group()[:5] + b"rgb:0000/0000/0000\x1b\\"
                    i = m.end()
                    continue
                if i + 1 >= n or data[i + 1:i + 2] in (b"[", b"]", b"P", b"X", b"^", b"_"):
                    if n - i > 1 << 20:      # never terminated: treat as text
                        i += 1
                        continue
                    break                    # cut by the end of the read
                c = data[i + 1:i + 2]
                i += 3 if c in (b"(", b")") else 2
                if c == b"7": self.saved = (self.y, self.x)
                elif c == b"8": self.y, self.x = self.saved
                elif c == b"M":
                    if self.y == self.top: self.scroll(-1)
                    else: self.y = max(0, self.y - 1)
                elif c in (b"D", b"E"):
                    self.newline()
                    if c == b"E": self.x = 0
                continue
            if b >= 0x20 and b != 0x7F:
                j = i + 1
                while j < n and data[j] >= 0x20 and data[j] != 0x7F:
                    j += 1
                raw = data[i:j]
                try:
                    s = raw.decode()
                except UnicodeDecodeError as e:
                    if j == n and e.end == len(raw) and len(raw) - e.start < 4 and "end of data" in e.reason:
                        s, j = raw[:e.start].decode(), i + e.start
                        for ch in s: self.put(ch)
                        i = j
                        break
                    s = raw.decode(errors="replace")
                for ch in s:
                    self.put(ch)
                i = j
                continue
            i += 1
            self.wrap = False
            if b == 13: self.x = 0
            elif b in (10, 11, 12): self.newline()
            elif b == 8: self.x = max(0, self.x - 1)
            elif b == 9: self.x = min(self.cols - 1, self.x // 8 * 8 + 8)
        self.pending = data[i:]
        return out

    def csi(self, priv, params, inter, final):
        p = [int(v) if v else 0 for v in params.replace(b":", b";").split(b";")]
        a, f = max(1, p[0]), final.decode()
        if f == "m" and not priv:
            s = params.decode()
            self.sgr = "" if s in ("", "0") else (s[2:] if s.startswith("0;") else self.sgr + ";" + s)
            return b""
        if priv == b"?" and f in "hl":
            for m in p:
                if m == 1049 and (f == "h") != bool(self.modes.get(1049)):
                    if f == "h": self.main, self.cells = self.cells, self.blank()
                    elif self.main: self.cells = self.main
                self.modes[m] = f == "h"
            return b""
        if priv == b"?" and inter == b"$" and f == "p":
            state = 1 if self.modes.get(p[0]) else 2
            return b"\x1b[?%d;%d$y" % (p[0], state)
        if priv == b"?" and f == "u": return b"\x1b[?0u"
        if priv in (b">", b"<", b"=") and f in "umc":
            return b"\x1b[>0;0;0c" if f == "c" else b""
        if f == "c": return b"\x1b[?62;22c"
        if f == "n":
            return b"\x1b[%d;%dR" % (self.y + 1, self.x + 1) if p[0] == 6 else b"\x1b[0n"
        self.wrap = False
        row = self.cells[self.y]
        blank = (" ", self.sgr if "48" in self.sgr else "")
        if f in "Hf":
            self.y = min(self.rows, a) - 1
            self.x = min(self.cols, max(1, p[1] if len(p) > 1 else 1)) - 1
        elif f == "A": self.y = max(0, self.y - a)
        elif f in "Be": self.y = min(self.rows - 1, self.y + a)
        elif f in "Ca": self.x = min(self.cols - 1, self.x + a)
        elif f == "D": self.x = max(0, self.x - a)
        elif f == "E": self.y, self.x = min(self.rows - 1, self.y + a), 0
        elif f == "F": self.y, self.x = max(0, self.y - a), 0
        elif f in "G`": self.x = min(self.cols, a) - 1
        elif f == "d": self.y = min(self.rows, a) - 1
        elif f == "K":
            lo, hi = [(self.x, self.cols), (0, self.x + 1), (0, self.cols)][min(p[0], 2)]
            row[lo:hi] = [blank] * (hi - lo)
        elif f == "J":
            lo, hi = [(self.y + 1, self.rows), (0, self.y), (0, self.rows)][min(p[0], 2)]
            for y in range(lo, hi): self.cells[y] = [blank] * self.cols
            if p[0] < 2:
                lo, hi = [(self.x, self.cols), (0, self.x + 1)][p[0]]
                row[lo:hi] = [blank] * (hi - lo)
        elif f == "X": row[self.x:self.x + a] = [blank] * min(a, self.cols - self.x)
        elif f == "P":
            del row[self.x:self.x + a]
            row += [blank] * (self.cols - len(row))
        elif f == "@":
            row[self.x:self.x] = [blank] * a
            del row[self.cols:]
        elif f in "LM":
            top, self.top = self.top, self.y
            self.scroll(a if f == "M" else -a)
            self.top = top
        elif f == "S": self.scroll(a)
        elif f == "T": self.scroll(-a)
        elif f == "r":
            self.top = a - 1
            self.bot = (p[1] if len(p) > 1 and p[1] else self.rows) - 1
            self.y = self.x = 0
        elif f == "s": self.saved = (self.y, self.x)
        elif f == "u": self.y, self.x = self.saved
        elif f not in "hltq":
            self.unknown[f] = self.unknown.get(f, 0) + 1
        return b""


# ---------------------------------------------------------------- process accounting

class Usage(ctypes.Structure):          # struct rusage_info_v4 (macOS, <sys/resource.h>)
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user_time system_time pkg_idle_wkups interrupt_wkups pageins wired_size resident_size "
        "phys_footprint proc_start_abstime proc_exit_abstime child_user_time child_system_time "
        "child_pkg_idle_wkups child_interrupt_wkups child_pageins child_elapsed_abstime "
        "diskio_bytesread diskio_byteswritten qos_default qos_maintenance qos_background "
        "qos_utility qos_legacy qos_user_initiated qos_user_interactive billed_system_time "
        "serviced_system_time logical_writes lifetime_max_phys_footprint instructions cycles "
        "billed_energy serviced_energy interval_max_phys_footprint runnable_time").split()]


def usage(pid):
    """(cpu seconds, wake-ups, peak memory footprint in bytes) of a live process, or None."""
    if MAC:
        lib, u, tb = ctypes.CDLL(None), Usage(), (ctypes.c_uint32 * 2)()
        if lib.proc_pid_rusage(pid, 4, ctypes.byref(u)):
            return None
        lib.mach_timebase_info(ctypes.byref(tb))
        cpu = (u.user_time + u.system_time) * tb[0] / tb[1] / 1e9
        return cpu, u.pkg_idle_wkups + u.interrupt_wkups, u.lifetime_max_phys_footprint
    try:
        f = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK"), None, None
    except OSError:
        return None


# ---------------------------------------------------------------- a picker under a pty

HOME = None


def private_home():
    """An empty HOME, so that no user configuration is read and none is written (tv writes some)."""
    global HOME
    if HOME is None:
        HOME = tempfile.mkdtemp(prefix="bffbench")
        atexit.register(shutil.rmtree, HOME, True)
    return HOME


class Session:
    def __init__(self, argv, stdin_path, rows, cols, piped=False, out=None):
        self.master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.tty_before = termios.tcgetattr(self.master)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("FZF_", "BFF_", "SKIM_", "GUM_", "TELEVISION_", "XDG_", "TMUX", "ZELLIJ", "TERM_PROGRAM"))}
        env.update(HOME=private_home(), TERM="xterm-256color", COLORTERM="truecolor", LANG="en_US.UTF-8")
        self.feeder = None
        if stdin_path is None:
            fin = os.dup(slave)
        elif isinstance(stdin_path, Producer):
            self.feeder = stdin_path.proc
            fin = self.feeder.stdout.fileno()
        elif piped:
            self.feeder = subprocess.Popen(["cat", stdin_path], stdout=subprocess.PIPE)
            fin = self.feeder.stdout.fileno()
        else:
            fin = os.open(stdin_path, os.O_RDONLY)
        self.out = out or open(os.devnull, "wb")
        self.start = now()
        self.proc = subprocess.Popen(
            argv, stdin=fin, stdout=slave if stdin_path is None else self.out, stderr=slave, env=env,
            start_new_session=True, close_fds=True,
            preexec_fn=lambda: fcntl.ioctl(2, termios.TIOCSCTTY, 0))
        if self.feeder: self.feeder.stdout.close()
        else: os.close(fin)
        self.slave = slave                  # kept open so the last output can still be read
        self.screen = Screen(rows, cols)    # what has been replayed so far
        self.chunks = []                    # (time, bytes) not replayed yet
        self.rusage = self.status = None

    QUERY = re.compile(rb"\x1b\[(?:[>=?]?[0-9;]*[cnu]|\?[0-9;]*\$p)|\x1b\]1[01];\?")

    def pump(self, until):
        """Read until the given time or one chunk; returns False on timeout or hang-up."""
        wait = (until - now()) / 1e9
        if wait <= 0 or not select.select([self.master], [], [], wait)[0]:
            return False
        try:
            data = os.read(self.master, 65536)
        except OSError as e:
            if e.errno != errno.EIO: raise
            data = b""
        if not data:
            return False
        self.chunks.append((now(), data))
        # Terminal queries (cursor position, DA, DECRQM, ...) need an answer now. They are rare,
        # so replaying early here costs nothing during a measurement.
        if self.QUERY.search(data):
            probe = copy.deepcopy(self.screen)
            for _, d in self.chunks[:-1]: probe.feed(d)
            reply = probe.feed(data)
            if reply: os.write(self.master, reply)
        return True

    def send(self, data):
        t = now()
        os.write(self.master, data)
        return t

    def settle(self, ok, quiet_ns, deadline, marks=()):
        """Wait for quiet output and ok(screen). Returns (times of marks, time of final paint, ok)."""
        frames, first = [], [None] * len(marks)
        met = False
        while True:
            last = self.chunks[-1][0] if self.chunks else now()
            if self.pump(min(max(last, now() - quiet_ns) + quiet_ns, deadline)):
                continue
            for t, data in self.chunks:
                self.screen.feed(data)
                if self.screen.modes.get(2026):     # not presented yet
                    continue
                frames.append((t, self.screen.picture()))
                for i, m in enumerate(marks):
                    if first[i] is None and m(self.screen): first[i] = t
            self.chunks = []
            met = ok(self.screen)
            if met or now() >= deadline or self.poll():
                break
        paint = None
        if frames:
            final = frames[-1][1]
            for t, pic in reversed(frames):
                if pic != final: break
                paint = t
        return first, paint, met

    def poll(self):
        if self.status is None:
            pid, st, ru = os.wait4(self.proc.pid, os.WNOHANG)
            if pid:
                self.status, self.rusage = st, ru
                self.proc.returncode = os.WTERMSIG(st) * -1 if os.WIFSIGNALED(st) else os.WEXITSTATUS(st)
        return self.status is not None

    def close(self, key, wait=3):
        """Quit with a key; returns the exit time in ms and whether the terminal was put back."""
        t, via = now(), "key"
        if not self.poll():
            t = self.send(key)
        for limit, sig in ((wait, signal.SIGTERM), (1, signal.SIGKILL), (3, None)):
            end = now() + int(limit * 1e9)
            while not self.poll() and now() < end:
                self.pump(now() + 200_000)
            if self.status is not None or sig is None: break
            via = sig.name
            os.kill(self.proc.pid, sig)     # our own child, not reaped yet
        took = (now() - t) / 1e6
        while self.pump(now() + 20_000_000): pass
        for _, d in self.chunks: self.screen.feed(d)
        left = [m for m in (1000, 1002, 1003, 1006, 1049, 2004, 2026) if self.screen.modes.get(m)]
        if not self.screen.modes.get(25): left.append(25)
        try:
            tty_ok = termios.tcgetattr(self.master) == self.tty_before
        except termios.error:
            tty_ok = None
        os.close(self.slave); os.close(self.master); self.out.close()
        if self.feeder:
            if self.feeder.stdin: self.feeder.kill()        # a paced producer, possibly endless
            self.feeder.wait()
        return dict(exit_ms=round(took, 2), exit_code=self.proc.returncode, exit_via=via,
                    modes_left_on=left, tty_settings_restored=tty_ok)


# ---------------------------------------------------------------- measurement

def power():
    """Low power mode changes every number here several-fold, so it is part of the record."""
    if not MAC: return None
    try:
        t = subprocess.run(["pmset", "-g"], stdout=subprocess.PIPE, universal_newlines=True).stdout
        b = subprocess.run(["pmset", "-g", "batt"], stdout=subprocess.PIPE, universal_newlines=True).stdout
    except OSError:
        return None
    return dict(low_power_mode=bool(re.search(r"lowpowermode\s+1", t)), on_battery="Battery Power" in b)


def ms(a, b): return None if a is None or b is None else round((a - b) / 1e6, 3)


def summary(v):
    v = sorted(x for x in v if x is not None)
    if not v: return None
    q = lambda p: v[min(len(v) - 1, max(0, -(-len(v) * p // 100) - 1))]    # nearest rank
    r = random.Random(1)
    meds = sorted(statistics.median(r.choices(v, k=len(v))) for _ in range(1000))
    return dict(n=len(v), min=v[0], p50=round(statistics.median(v), 3), p90=q(90),
                p99=q(99) if len(v) >= 100 else None, max=v[-1],
                p50_ci95=[round(meds[25], 3), round(meds[974], 3)])


def one_run(a, total, expect, seen=None):
    tool = getattr(a, "tool", None)
    if tool: return tool_run(a, tool, total, expect)
    counter = re.compile(a.counter)
    def counts(s):
        for line in s.text():
            m = counter.search(line)
            if m: return int(m[1].replace(",", "")), int(m[2].replace(",", ""))
    def shows(s, q): return any(l.startswith((a.prompt + q).rstrip()) and
                                len(l) <= len(a.prompt + q) + a.echo_slack for l in s.text())
    loaded = lambda x: counts(x) == (total, total)
    good = lambda i, q: lambda x: shows(x, q) and (counts(x) or (0, 0))[1] == total and (
        q not in expect or counts(x)[0] == expect[q])
    return drive(a, counts, shows, loaded, good, a.quit_key.encode().decode("unicode_escape").encode("latin-1"), seen)


def tool_run(a, tool, total, expect, reference=None):
    """As one_run, with the checks of a tools.py adapter. reference: the settled screens of an earlier
    slow run, for a tool without a counter."""
    def text(s): return "\n".join(s.text())
    if tool.count_from is None:
        counts = lambda s: (1, None) if any(re.search(r"\w", l) for l in s.text()[1:3]) else None
        loaded = lambda x: counts(x) is not None and tool.shows(x, "")
        good = lambda i, q: lambda x: tool.shows(x, q) and tool.rows_ok(x, q) and (
            reference is None or text(x) == reference[i])
    else:
        counts = tool.counts
        loaded = lambda x: counts(x) is not None and counts(x)[0] == total and counts(x)[1] in (total, None)
        good = lambda i, q: lambda x: tool.shows(x, q) and counts(x) is not None and counts(x)[0] == expect[q] and \
            counts(x)[1] in (total, None) and tool.rows_ok(x, q)
    return drive(a, counts, tool.shows, loaded, good, tool.quit)


def drive(a, counts, shows, all_loaded, good, quit_key, seen=None):
    quiet, limit = int(a.quiet * 1e6), int(a.timeout * 1e9)
    s = Session(a.cmd, a.input, a.rows, a.cols, a.stdin == "pipe")
    t0, res = s.start, {"keys": []}
    try:
        (prompt, listed, full), loaded, ok = s.settle(
            all_loaded, quiet, now() + limit,
            (lambda x: shows(x, ""), lambda x: (counts(x) or (0, 0))[0] > 0, all_loaded))
        res.update(loaded=ok, counted_ms=ms(full, t0), prompt_ms=ms(prompt, t0), first_list_ms=ms(listed, t0),
                   load_ms=ms(loaded, t0))
        if not ok:
            res["screen"] = s.screen.text()
            return res
        if a.idle:
            before, t = usage(s.proc.pid), now()
            end = t + int(a.idle * 1e9)
            n = len(s.chunks)
            while now() < end: s.pump(end)
            after, dt = usage(s.proc.pid), (now() - t) / 1e9
            if before and after:
                res["idle"] = dict(seconds=round(dt, 2), cpu_percent=round((after[0] - before[0]) / dt * 100, 4),
                                   wakeups_per_s=None if after[1] is None else round((after[1] - before[1]) / dt, 2),
                                   bytes_written=sum(len(d) for _, d in s.chunks[n:]))
        steps = [(a.query[:i + 1], a.query[i].encode()) for i in range(len(a.query))]
        if a.backspace:
            steps += [(a.query[:i], b"\x7f") for i in range(len(a.query) - 1, -1, -1)]
        if a.interval:                      # open loop: type at a fixed rate, time the last key
            t = now()
            for i, (q, key) in enumerate(steps):
                due = t + int(i * a.interval * 1e6)
                while now() < due: s.pump(due)
                sent = s.send(key)
            q = steps[-1][0]
            g = good(len(steps) - 1, q)
            (echo, right), paint, ok = s.settle(g, quiet, now() + limit, (lambda x: shows(x, q), g))
            res["keys"].append(dict(query=q, ok=ok, matched=(counts(s.screen) or [None])[0],
                                    echo_ms=ms(echo, sent), right_ms=ms(right, sent), paint_ms=ms(paint, sent)))
            if not ok: res["screen"] = s.screen.text()
        else:
            for i, (q, key) in enumerate(steps):
                s.settle(lambda x: True, 0, now() + 1)
                time.sleep(a.think / 1e3 * (0.5 + random.random()))   # avoid locking onto timers
                sent = s.send(key)
                g = good(i, q)
                (echo, right), paint, ok = s.settle(g, quiet, now() + limit, (lambda x: shows(x, q), g))
                res["keys"].append(dict(query=q, ok=ok, matched=(counts(s.screen) or [None])[0],
                                        echo_ms=ms(echo, sent), right_ms=ms(right, sent), paint_ms=ms(paint, sent)))
                if getattr(a, "keep_screens", False): res.setdefault("screens", []).append("\n".join(s.screen.text()))
                if seen is not None: seen.append(paint)
                if not ok:
                    res["screen"] = s.screen.text()
                    break
        u = usage(s.proc.pid)
        if u: res["cpu_ms"], res["peak_footprint_mb"] = round(u[0] * 1e3, 1), u[2] and round(u[2] / 1e6, 1)
    finally:
        res.update(s.close(quit_key))
        if s.rusage: res["peak_rss_mb"] = round(s.rusage.ru_maxrss * (1 if MAC else 1024) / 1e6, 1)
        if s.screen.unknown: res["unhandled_sequences"] = s.screen.unknown
    return res


# ---------------------------------------------------------------- typing while input loads

WORD, STREAM_LINE = "quartz", 40
HIDE = re.compile(r"\bpkg/(\d{7})/([a-z-]{6})/")
SHARE = (1000, 800, 500, 250, 100, 50, 25)       # lines per 1,000 of class >= j


def stream_class(i):
    k = i * 387 % 1000                           # spreads the classes evenly
    return max(j for j in range(7) if k < SHARE[j])


def stream_count(j, n):
    """How many of the first n lines have class >= j."""
    return n // 1000 * SHARE[j] + sum(i * 387 % 1000 < SHARE[j] for i in range(n % 1000))


def stream_file(lines=2_000_000):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "stream-2m.txt")
    if not os.path.exists(path):
        tail = [WORD[:c] + "-" * (6 - c) for c in range(7)]
        cls = [stream_class(i) for i in range(1000)]
        with open(path + ".tmp", "w") as f:
            for i in range(lines):
                f.write(("pkg/%07d/%s/indexblock.co" % (i, tail[cls[i % 1000]])).ljust(39, "e") + "\n")
        os.rename(path + ".tmp", path)
    return path


PRODUCER = r"""
import os, sys, time
path, rate, loop, clock = sys.argv[1], float(sys.argv[2]), sys.argv[3] == "1", int(sys.argv[4])
data = memoryview(open(path, "rb").read()); L = 40; lines = len(data) // L
os.read(0, 1); start = t = time.clock_gettime(clock); sent = 0
while loop or sent < lines:
    due = min(int((time.clock_gettime(clock) - start) * rate) + 1, sent + 65536)
    if not loop: due = min(due, lines)
    while sent < due:
        a = sent % lines; b = min(lines, a + due - sent)
        view = data[a * L:b * L]
        while view:
            try: view = view[os.write(1, view):]
            except BrokenPipeError: os._exit(0)
        sent += b - a
    time.sleep(0.001)
os.write(2, b"%d\n" % int(time.clock_gettime(clock) * 1e9))
"""


class Producer:
    """Writes the stream file at a fixed rate (lines/s) from the moment go() is called."""
    def __init__(self, path, rate, endless):
        self.proc = subprocess.Popen([sys.executable, "-c", PRODUCER, path, str(rate), "1" if endless else "0", str(CLOCK)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(0.4)                          # let it read the file first
        self.err = self.proc.stderr

    def go(self): self.proc.stdin.write(b"g"); self.proc.stdin.flush(); return now()

    def finished(self):
        """When the last line was written, or None."""
        if self.proc.poll() is None: return None
        t = self.err.read().strip()
        return int(t) if t else None


def stream_run(a, tool, rate, endless, every=300, first=200):
    """One picker, one paced input, keys on a fixed schedule. Everything is recorded and only judged
    afterwards, so judging costs no time while the clock runs."""
    rnd = random.Random()
    p = Producer(stream_file(), rate, bool(endless))
    s = Session(tool.argv, p, a.rows, a.cols)
    log, res = [], dict(tool=tool.name)
    try:
        t0 = p.go()
        length = endless * 1e9 if endless else stream_lines() / rate * 1e9
        plan, t, j, step = [], t0 + first * 1e6, 0, 1
        while t < t0 + length - 50e6:
            j += step; plan.append((int(t), j, WORD[j - 1].encode() if step > 0 else b"\x7f"))
            step = -1 if j == 6 else 1 if j == 0 else step
            t += every * 1e6 * (0.8 + 0.4 * rnd.random())
        for due, j, key in plan:
            while now() < due: s.pump(due)
            log.append((s.send(key), j))
        end = t0 + int(length)
        while now() < end: s.pump(end)
        done = None if endless else p.finished()
        stop = now() + int(10e9)
        while not endless and done is None and now() < stop:       # the picker reads slower than we send
            s.pump(now() + 5_000_000); done = p.finished()
        done = done or now()
        after = now() + 400_000_000
        while now() < after: s.pump(after)
        u = usage(s.proc.pid)
        if u: res["peak_footprint_mb"] = round(u[2] / 1e6, 1) if u[2] else None
        res.update(judge(s, tool, log, t0, done))
        res["input_done_ms"], res["input_due_ms"] = ms(done, t0), round(length / 1e6)
    finally:
        res.update(s.close(tool.quit))
        if s.rusage: res["peak_rss_mb"] = round(s.rusage.ru_maxrss * (1 if MAC else 1024) / 1e6, 1)
    return res


def stream_lines(): return os.path.getsize(stream_file()) // STREAM_LINE


def judge(s, tool, log, t0, done):
    frames = []                                  # (time, prompt j or None, lowest class or None, counter, rows)
    scr = s.screen
    for t, data in s.chunks:
        scr.feed(data)
        if scr.modes.get(2026): continue
        rows = HIDE.findall("\n".join(scr.text()))
        shown = next((j for j in range(6, -1, -1) if tool.shows(scr, WORD[:j])), None)
        low = min((len(c.rstrip("-")) for _, c in rows), default=None)
        frames.append((t, shown, low, tool.counts(scr), tuple(n for n, _ in rows)))
    s.chunks = []
    keys = []
    for i, (sent, j) in enumerate(log):
        if sent >= done: break
        until = log[i + 1][0] if i + 1 < len(log) else frames[-1][0] + 1 if frames else sent
        mine = [f for f in frames if sent < f[0] <= until]
        echo = next((f[0] for f in mine if f[1] == j), None)
        right = next((f for f in mine if f[1] == j and f[2] == j), None)
        k = dict(j=j, back=i > 0 and log[i - 1][1] > j, echo_ms=ms(echo, sent), echo_missed=echo is None,
                 reflect_ms=ms(right[0], sent) if right else ms(until, sent), missed=right is None)
        if right and right[3]:                   # is the counter in that frame possible for this query?
            m, n = k["matched"], k["total"] = right[3]
            most = n and stream_count(j, n)
            k["counter"] = None if not n else "stale" if m > most else "partial" if m < 0.9 * most else "ok"
        keys.append(k)
    listed = next((f[0] for f in frames if f[2] is not None), None)
    gap, prev, last = None, None, None
    if listed is not None:
        for t, _, _, c, rows in frames:
            if t > done: break
            if t < listed: continue
            if (c, rows) != prev:
                if last is not None: gap = max(gap or 0, t - last)
                prev, last = (c, rows), t
        if last is not None: gap = max(gap or 0, done - last)
    return dict(first_list_ms=ms(listed, t0), gap_ms=None if gap is None else round(gap / 1e6, 1), keys=keys,
                frames=len(frames))


STREAM_FAKE = r"""
import os, re, select, sys, threading, time, tty
delay, hole, log, clock = float(sys.argv[1]) / 1e3, float(sys.argv[2]) / 1e3, open(sys.argv[3], "a"), int(sys.argv[4])
fd = os.open("/dev/tty", os.O_RDWR); tty.setraw(fd)
now = lambda: time.clock_gettime_ns(clock)
best, n, rest = [[] for _ in range(7)], 0, b""
def read():
    global n, rest
    while True:
        b = os.read(0, 1 << 16)
        if not b: return
        *ls, rest = (rest + b).split(b"\n"); n += len(ls)
        if len(best[6]) < 20:
            for l in ls:
                c = len(l[12:18].rstrip(b"-"))
                for j in range(c + 1):
                    if len(best[j]) < 20: best[j].append(l.decode())
threading.Thread(target=read, daemon=True).start()
def frame(q, j):
    return ("\x1b[?2026h\x1b[1;1H\x1b[K> %s\x1b[2;1H\x1b[K  %d/%d" % (q, n, n) + "".join("\x1b[%d;1H\x1b[K%s" % (3 + i, l) for i, l in enumerate(best[j]))).encode()
END = b"\x1b[?2026l"
os.write(fd, b"\x1b[2J"); q, listed, begin, hold = "", 0, now(), False
while True:
    if select.select([fd], [], [], 0 if hold else 0.03)[0]:
        k = os.read(fd, 1)
        if k == b"\x03": break
        old, q = q, q[:-1] if k == b"\x7f" else q + k.decode()
        t = now(); os.write(fd, frame(q, len(old)) + END); log.write("echo %d\n" % t)
        if hold: log.write("over %d\n" % t); hold = False
        time.sleep(delay)
        os.write(fd, frame(q, len(q))); time.sleep(0.002); t = now(); os.write(fd, END); log.write("list %d\n" % t)
        if len(q) == 3 and hole: log.write("hole %d\n" % t); time.sleep(hole); hole = 0; hold = True
    else:
        t = now(); os.write(fd, frame(q, len(q)) + END)
        if hold: log.write("over %d\n" % t); hold = False
    log.flush()
"""


def stream_selftest(a):
    """Checks reflect_ms, echo_ms and gap_ms against a fake picker that logs when it painted what."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from tools import Tool
    err = dict(echo=[], reflect=[], gap=[])
    with tempfile.TemporaryDirectory() as d:
        for delay in (5, 60, 120):
            for _ in range(a.runs // 3 or 1):
                log = d + "/log"; open(log, "w").close()
                fake = Tool("fake", [sys.executable, "-c", STREAM_FAKE, str(delay), "250", log, str(CLOCK)], counter_row=1)
                real = {"echo": [], "list": [], "hole": [], "over": []}
                sent = []
                keep, Session.send = Session.send, lambda self, x: (sent.append(keep(self, x)), sent[-1])[1]
                try: r = stream_run(a, fake, 200000, 2)
                finally: Session.send = keep
                for l in open(log): k, t = l.split(); real[k].append(int(t))
                for i, k in enumerate(r["keys"]):
                    if k["missed"] or k["echo_missed"]: continue
                    err["echo"].append(k["echo_ms"] - (real["echo"][i] - sent[i]) / 1e6)
                    err["reflect"].append(k["reflect_ms"] - (real["list"][i] - sent[i]) / 1e6)
                assert sum(k["missed"] for k in r["keys"]) <= 1, r
                err["gap"].append(r["gap_ms"] - (real["over"][0] - real["hole"][0]) / 1e6)
    return {k: summary([round(x, 3) for x in v]) for k, v in err.items()}


def calibrate(n):
    """Round trip of one byte through a pty to /bin/cat and back: the floor of every number here."""
    master, slave = os.openpty()
    tty.setraw(slave)
    p = subprocess.Popen(["cat"], stdin=slave, stdout=slave, start_new_session=True)
    got = []
    try:
        time.sleep(0.2)
        for _ in range(n):
            t = now(); os.write(master, b"x")
            select.select([master], [], [], 2); os.read(master, 64)
            got.append((now() - t) / 1e6)
            time.sleep(0.005 * (0.5 + random.random()))
    finally:
        p.kill(); p.wait(); os.close(master); os.close(slave)
    return {k: [round(x, 3) for x in v] if isinstance(v, list) else v if k == "n" or v is None
            else round(v, 3) for k, v in summary(got).items()}


FAKE = r"""
import os, sys, time, tty
total, delay, log = int(sys.argv[1]), float(sys.argv[2]) / 1e3, open(sys.argv[3], "a")
fd = os.open("/dev/tty", os.O_RDWR); tty.setraw(fd)
w = lambda s: os.write(fd, s.encode())
def frame(q, n, tag):
    return "\x1b[?2026h\x1b[1;1H\x1b[K> %s\x1b[2;1H\x1b[K  %d/%d\x1b[3;1H\x1b[Kitem %s" % (q, n, total, tag)
w("\x1b[2J" + frame("", total, "") + "\x1b[?2026l")
q = ""
while True:
    k = os.read(fd, 1).decode()
    if k == "\x03": break
    old, q = q, q + k
    w(frame(q, total, old) + "\x1b[?2026l")                 # echo with the old list
    time.sleep(delay)
    w(frame(q, total, q)); time.sleep(0.002)                # the frame ends in a second write
    t = time.clock_gettime_ns(int(sys.argv[4])); w("\x1b[?2026l")
    time.sleep(0.02); w(frame(q, total, q) + "\x1b[?2026l")  # identical repaint: must not count
    log.write("%d\n" % t); log.flush()
"""


def selftest(a):
    """Times a fake picker that logs when it really painted; the difference is this harness's error."""
    import tempfile
    out = {}
    with tempfile.TemporaryDirectory() as d:
        data, log = d + "/in", d + "/log"
        open(data, "w").write("x\n" * 10)
        a.input, a.prompt, a.echo_slack, a.counter = data, "> ", 0, r"(\d+)/(\d+)"
        a.idle, a.interval, a.backspace, a.quit_key = 0, None, False, r"\x03"
        for delay in (0, 5, 50):
            open(log, "w").close()
            a.cmd = [sys.executable, "-c", FAKE, "10", str(delay), log, str(CLOCK)]
            seen = []
            for _ in range(a.runs):
                r = one_run(a, 10, {}, seen)
                assert r["loaded"] and all(k["ok"] for k in r["keys"]), r
            true = [int(x) for x in open(log)]
            assert len(true) == len(seen)
            out["painted_after_%d_ms" % delay] = summary([round((s - t) / 1e6, 3) for s, t in zip(seen, true)])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="file given to the picker on standard input")
    ap.add_argument("--query", default="main")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=1, help="leading runs left out of the summary")
    ap.add_argument("--quiet", type=float, default=150, metavar="MS")
    ap.add_argument("--timeout", type=float, default=20, metavar="S")
    ap.add_argument("--think", type=float, default=40, metavar="MS", help="mean pause before each key")
    ap.add_argument("--interval", type=float, metavar="MS", help="type at this rate without waiting; times the last key")
    ap.add_argument("--backspace", action="store_true", help="also delete the query key by key")
    ap.add_argument("--idle", type=float, default=0, metavar="S", help="measure idle CPU this long after load")
    ap.add_argument("--stdin", choices=("file", "pipe"), default="file")
    ap.add_argument("--oracle", metavar="CMD", help="prints the matches of {q} for the input on stdin")
    ap.add_argument("--prompt", default="> ")
    ap.add_argument("--echo-slack", type=int, default=0, help="characters allowed after the query on its row")
    ap.add_argument("--counter", default=r"([\d,]+)/([\d,]+)")
    ap.add_argument("--quit-key", default=r"\x03")
    ap.add_argument("--rows", type=int, default=40)
    ap.add_argument("--cols", type=int, default=120)
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="measure this harness's error on a fake picker")
    ap.add_argument("--against", metavar="CMD", help="second picker, run in alternation with the first")
    ap.add_argument("--full", action="store_true", help="include every run, not only the summary")
    ap.add_argument("--tool", metavar="NAME[=CMD]", help="use an adapter from tools.py: " + "prompt, counter, oracle, row check")
    ap.add_argument("--stream", type=float, metavar="LINES_PER_S", help="type while 2M lines arrive at this rate; needs --tool")
    ap.add_argument("--endless", type=float, default=0, metavar="S", help="with --stream: the input never ends, type for S seconds")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.tool:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import tools
        name, _, cmd = a.tool.partition("=")
        a.tool = copy.copy(tools.TOOLS[name])
        if cmd: a.tool.argv = shlex.split(cmd)
        if cmd and a.tool.filt: a.tool.filt = [shlex.split(cmd)[0], a.tool.filt[1]]
    a.cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    host = dict(machine=platform.machine(), system=platform.platform(), cpus=os.cpu_count(), power=power(),
                load_before=[round(x, 2) for x in os.getloadavg()])
    floor = calibrate(200)
    if a.calibrate:
        print(json.dumps(dict(host=host, pty_round_trip_ms=floor), indent=1)); return 0
    if a.selftest:
        print(json.dumps(dict(host=host, pty_round_trip_ms=floor, paint_error_ms=selftest(a),
                              stream_error_ms=stream_selftest(a)), indent=1)); return 0
    if a.stream:
        if not a.tool: ap.error("--stream needs --tool")
        rs = [stream_run(a, a.tool, a.stream, a.endless) for _ in range(a.runs)]
        ks = [k for r in rs for k in r["keys"]]
        print(json.dumps(dict(host=host, reflect_ms=summary([k["reflect_ms"] for k in ks]), missed=sum(k["missed"] for k in ks),
                              echo_ms=summary([k["echo_ms"] for k in ks]), gap_ms=summary([r["gap_ms"] for r in rs]), runs=rs), indent=1))
        return 0
    if a.tool:
        a.cmd = a.tool.argv
        if a.against or a.oracle: ap.error("--tool brings its own oracle; compare tools with score.py")
    elif not a.oracle: print("warning: no --oracle and no --tool: a slow tool can be timed on its old list", file=sys.stderr)
    if not a.input or not a.cmd or not a.query: ap.error("need --input, --query and -- COMMAND")
    with open(a.input, "rb") as f:
        total, last = 0, b"\n"
        for block in iter(lambda: f.read(1 << 20), b""):
            total += block.count(b"\n"); last = block[-1:]
        total += last != b"\n"
    expect = {}
    if a.tool:
        expect = tools.expected(a.tool, a.input, [a.query[:i] for i in range(len(a.query) + 1)])
    if a.oracle:
        for i in range(1, len(a.query) + 1):
            argv = [x.replace("{q}", a.query[:i]) for x in shlex.split(a.oracle)]
            with open(a.input, "rb") as f:
                env = {k: v for k, v in os.environ.items() if not k.startswith("FZF_")}
                r = subprocess.run(argv, stdin=f, stdout=subprocess.PIPE, env=env)
            if r.returncode not in (0, 1): sys.exit("oracle failed: %r" % argv)
            expect[a.query[:i]] = r.stdout.count(b"\n")
        expect[""] = total
    base = dict(input=dict(path=a.input, lines=total, bytes=os.path.getsize(a.input)), host=host,
                settings=dict(rows=a.rows, cols=a.cols, quiet_ms=a.quiet, think_ms=a.think, interval_ms=a.interval,
                              runs=a.runs, warmup=a.warmup, stdin=a.stdin, oracle=a.oracle),
                pty_round_trip_ms=floor)
    cmds = [a.cmd] + ([shlex.split(a.against)] if a.against else [])
    runs = [[] for _ in cmds]
    for n in range(a.warmup + a.runs):          # A B, B A, A B, ... so drift hits both alike
        for c in (range(len(cmds)) if n % 2 == 0 else reversed(range(len(cmds)))):
            a.cmd = cmds[c]
            runs[c].append(one_run(a, total, expect))
    base["results"] = [report(a, c, r) for c, r in zip(cmds, runs)]
    if a.against:
        base["ratio_first_over_second"] = ratios([r[a.warmup:] for r in runs])
    host["load_after"] = [round(x, 2) for x in os.getloadavg()]
    print(json.dumps(base, indent=1, ensure_ascii=False))
    return 1 if any(r["failed_runs"] for r in base["results"]) else 0


def report(a, cmd, runs):
    kept = runs[a.warmup:]
    keys = [k for r in kept for k in r["keys"] if k["ok"]]
    bad = [r for r in runs if not r.get("loaded") or any(not k["ok"] for k in r["keys"])]
    col = lambda name: summary([r.get(name) for r in kept])
    order = list(dict.fromkeys((i, k["query"]) for r in kept for i, k in enumerate(r["keys"])))
    out = dict(
        command=cmd, failed_runs=len(bad),
        key_paint_ms=summary([k["paint_ms"] for k in keys]), key_echo_ms=summary([k["echo_ms"] for k in keys]),
        per_key=[dict(query=q, matched=next(r["keys"][i]["matched"] for r in kept if len(r["keys"]) > i),
                      paint_ms=summary([r["keys"][i]["paint_ms"] for r in kept if len(r["keys"]) > i and r["keys"][i]["ok"]]))
                 for i, q in order],
        prompt_ms=col("prompt_ms"), first_list_ms=col("first_list_ms"), load_ms=col("load_ms"),
        exit_ms=col("exit_ms"), peak_rss_mb=col("peak_rss_mb"), peak_footprint_mb=col("peak_footprint_mb"),
        cpu_ms=col("cpu_ms"), idle=[r["idle"] for r in kept if "idle" in r] or None,
        terminal_restored=all(not r["modes_left_on"] and r["tty_settings_restored"] is True for r in runs),
        exit_codes=sorted({r["exit_code"] for r in runs}, key=str))
    if bad: out["first_failure"] = bad[0]
    if a.full: out["runs"] = runs
    return out


def ratios(pair):
    """Median over run pairs of first/second, with a 95% interval from resampling whole pairs."""
    def value(r, name):
        if name == "key_paint_p50_ms":
            v = [k["paint_ms"] for k in r["keys"] if k["ok"] and k["paint_ms"] is not None]
            return statistics.median(v) if v else None
        return r.get(name)
    out, rnd = {}, random.Random(1)
    for name in ("key_paint_p50_ms", "first_list_ms", "load_ms", "exit_ms", "peak_rss_mb", "cpu_ms"):
        v = [value(x, name) / value(y, name) for x, y in zip(*pair) if value(x, name) and value(y, name)]
        if v:
            b = sorted(statistics.median(rnd.choices(v, k=len(v))) for _ in range(2000))
            out[name] = dict(pairs=len(v), median=round(statistics.median(v), 3), ci95=[round(b[50], 3), round(b[1949], 3)])
    return out


if __name__ == "__main__":
    sys.exit(main())
