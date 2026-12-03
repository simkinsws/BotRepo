"""Lightweight per-component profiling for lab sessions (2026-12-03). Measurement only: no decision reads it.

Per STAGE (a named piece of work, e.g. "capture", "perception: character", "recording: frames"):
  - wall latency of every call (perf_counter): count, calls per second, median / p95 / max over the newest
    MAX_SAMPLES calls (bounded RAM);
  - CPU of the calling thread. Windows counts thread CPU TIME only in clock ticks (about 15.6 ms), too coarse for one
    call, but it counts thread CYCLES exactly (QueryThreadCycleTime). Each call's cycles are converted to seconds with
    the ratio of that thread's CPU time to its cycles over the whole run. Without the cycle counter: CPU time deltas.
Per THREAD GROUP: CPU of the loop (main) thread, the R-B8 thread, the R-B8 matching pool, other Python threads, and
the rest of the process (native threads, e.g. OpenCV's own workers) from the process total. Snapshot with finish()
BEFORE those threads are stopped.
Process: CPU cores; working set sampled at most once a second (bounded): first, median, peak, last, growth.
values(): plain measurements reported as given (e.g. the loop's tick period, R-B8's own detection time)."""
import collections
import ctypes
import statistics
import sys
import threading
import time
from contextlib import contextmanager

MAX_SAMPLES = 20_000            # per stage / value: the newest ~33 min at 10 Hz
MAX_RAM_SAMPLES = 7_200         # one per second: 2 h
WARM_UP_S = 30.0                # RAM growth is measured after this


def _kernel32():
    if sys.platform != "win32":
        return None
    try:
        return ctypes.WinDLL("kernel32", use_last_error=True)
    except OSError:
        return None


_K = _kernel32()


def _cycle_counter():
    """A function returning the CALLING thread's cycle count, or None where it does not exist."""
    if _K is None:
        return None
    try:
        f = _K.QueryThreadCycleTime
        f.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint64)]; f.restype = ctypes.c_int
        _K.GetCurrentThread.restype = ctypes.c_void_p
        me = _K.GetCurrentThread()                       # a pseudo handle: "the calling thread", in every thread

        def cycles():
            c = ctypes.c_uint64(); f(me, ctypes.byref(c)); return c.value
        return cycles if cycles() > 0 else None
    except (AttributeError, OSError):
        return None


def thread_cpu_s(native_id):
    """CPU seconds (user + kernel) of a live thread by its native id; None if it cannot be read."""
    if _K is None or not native_id:
        return None
    ft = ctypes.c_uint64
    try:
        _K.OpenThread.restype = ctypes.c_void_p
        h = _K.OpenThread(0x0800, False, int(native_id))   # THREAD_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            c, e, k, u = ft(), ft(), ft(), ft()
            ok = _K.GetThreadTimes(ctypes.c_void_p(h), ctypes.byref(c), ctypes.byref(e), ctypes.byref(k),
                                   ctypes.byref(u))
            return (k.value + u.value) * 1e-7 if ok else None
        finally:
            _K.CloseHandle(ctypes.c_void_p(h))
    except (AttributeError, OSError):
        return None


def _python_threads():
    return {t.native_id: t.name for t in threading.enumerate() if getattr(t, "native_id", None)}


def _q(v):
    v = sorted(v)
    if not v:
        return None
    return dict(median=round(statistics.median(v), 2), p95=round(v[int(0.95 * (len(v) - 1))], 2), max=round(v[-1], 2))


def _group(name, main_name):
    if name == main_name:
        return "loop thread"
    if name.startswith("rb8-diagnostics"):
        return "R-B8 thread"
    if name.startswith("msbot-monsters"):
        return "R-B8 matching pool"
    return "other Python threads"


class StageProfiler:
    def __init__(self):
        self._lock = threading.Lock()
        self._cyc = _cycle_counter()
        self.stages = {}                 # name -> [calls, deque(wall ms), CPU units, thread ident]
        self._threads = {}               # ident -> [first thread_time, first units, last thread_time, last units]
        self._values = {}
        self.ram = collections.deque(maxlen=MAX_RAM_SAMPLES); self._ram_t = -1e9
        self.t0, self.p0 = time.monotonic(), time.process_time()
        self._main = threading.main_thread().name
        self._thr0 = {nid: thread_cpu_s(nid) for nid in _python_threads()}
        self.end = None

    # ------------------------------------------------------------------------------------------- measuring
    def _units(self):
        return self._cyc() if self._cyc is not None else time.thread_time()

    def start(self):
        return time.perf_counter(), self._units()

    def stop(self, name, token):
        wall = (time.perf_counter() - token[0]) * 1000.0
        u = self._units(); tt = time.thread_time(); ident = threading.get_ident()
        with self._lock:
            s = self.stages.get(name)
            if s is None:
                s = self.stages[name] = [0, collections.deque(maxlen=MAX_SAMPLES), 0.0, ident]
            s[0] += 1; s[1].append(wall); s[2] += u - token[1]
            th = self._threads.get(ident)
            if th is None:
                self._threads[ident] = [tt, u, tt, u]
            else:
                th[2], th[3] = tt, u

    @contextmanager
    def stage(self, name):
        tok = self.start()
        try:
            yield
        finally:
            self.stop(name, tok)

    def value(self, name, v):
        if v is None:
            return
        with self._lock:
            d = self._values.get(name)
            if d is None:
                d = self._values[name] = collections.deque(maxlen=MAX_SAMPLES)
            d.append(float(v))

    def sample(self, ram_mb_fn):
        """At most once a second: the process working set."""
        now = time.monotonic()
        if now - self._ram_t < 1.0:
            return
        self._ram_t = now
        try:
            v = ram_mb_fn()
        except Exception:
            v = None
        if v is not None:
            self.ram.append((now - self.t0, float(v)))

    def finish(self):
        """End of the measured run: wall, process CPU and every Python thread's CPU - call it BEFORE the threads stop."""
        thr = {}
        for nid, name in _python_threads().items():
            now = thread_cpu_s(nid)
            if now is not None:
                thr[nid] = (name, now - (self._thr0.get(nid) or 0.0))
        self.end = (time.monotonic() - self.t0, time.process_time() - self.p0, thr)
        return self

    # ------------------------------------------------------------------------------------------- reporting
    def _seconds_per_unit(self, ident):
        th = self._threads.get(ident)
        if self._cyc is None:
            return 1.0
        if th is None or th[3] <= th[1] or th[2] <= th[0]:
            return None                  # too short to calibrate
        return (th[2] - th[0]) / (th[3] - th[1])

    def summary(self):
        if self.end is None:
            self.finish()
        wall, cpu, thr = self.end
        wall = max(wall, 1e-6)
        with self._lock:
            stages = {}
            for name, (n, w, units, ident) in sorted(self.stages.items()):
                spu = self._seconds_per_unit(ident)
                cpu_s = None if spu is None else units * spu
                stages[name] = dict(calls=n, per_s=round(n / wall, 2), wall_ms=_q(w),
                                    cpu_ms_per_call=None if cpu_s is None else round(cpu_s * 1000 / max(1, n), 3),
                                    cpu_cores=None if cpu_s is None else round(cpu_s / wall, 4))
            values = {k: dict(n=len(v), **(_q(v) or {})) for k, v in sorted(self._values.items())}
            ram = list(self.ram)
        groups = collections.Counter()
        for name, c in thr.values():
            groups[_group(name, self._main)] += c
        known = sum(groups.values())
        cores = {g: round(c / wall, 3) for g, c in sorted(groups.items())}
        cores["native threads and rest of the process"] = round(max(0.0, cpu - known) / wall, 3)
        r = [v for _, v in ram]
        warm = [v for t, v in ram if t >= WARM_UP_S] or r
        third = max(1, len(warm) // 3)
        return dict(
            seconds=round(wall, 1), cpu_attribution="thread cycles" if self._cyc else "thread CPU time",
            process=dict(cpu_cores=round(cpu / wall, 3), ram_mb=None if not r else dict(
                first=round(r[0], 1), median=round(statistics.median(r), 1), peak=round(max(r), 1), last=round(r[-1], 1),
                growth_after_warm_up=round(statistics.median(warm[-third:]) - statistics.median(warm[:third]), 1),
                samples=len(r))),
            threads_cpu_cores=cores, stages=stages, values=values)
