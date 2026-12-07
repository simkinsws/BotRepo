"""Lightweight per-component profiling for lab sessions (2026-12-03). Measurement only: no decision reads it.

Per STAGE (a named piece of work, e.g. "capture", "perception: character", "recording: frames"):
  - wall latency of every call (perf_counter): count, calls per second, median / p95 / max over the newest
    MAX_SAMPLES calls (bounded RAM);
  - CPU of the calling thread. Windows counts thread CPU TIME only in clock ticks (about 15.6 ms), too coarse for one
    call, but it counts thread CYCLES exactly (QueryThreadCycleTime). Each call's cycles are converted to seconds with
    the ratio of that thread's CPU time to its cycles over the whole run. Without the cycle counter: CPU time deltas.
Per THREAD GROUP: CPU of the loop thread (the main thread, unless the caller names the loop's own thread), the R-B8
thread, the R-B8 matching pool, other Python threads, and the rest of the process (native threads, e.g. OpenCV's own
workers) from the process total. When the caller names the loop thread (the application's Smart Patrol run, 0.1.3
D-P0), two more groups are split off 'other Python threads': "vision worker" (the application's capture / perception
thread, VISION_THREAD) and "Qt main thread" (the main thread, which is then not the loop). Without a loop thread name
(the lab session tool) the groups are unchanged. Snapshot with finish() BEFORE those threads are stopped.
Process: CPU cores; working set sampled at most once a second (bounded): first, median, peak, last, growth.
children (optional, 0.1.3 D-P0): CPU of this process's live DIRECT child processes by executable name (the React UI's
QtWebEngineProcess.exe), read once at construction and once at finish(), read-only (child_processes_cpu_s).
values(): plain measurements reported as given (e.g. the loop's tick period, R-B8's own detection time)."""
import collections
import ctypes
import os
import statistics
import sys
import threading
import time
from contextlib import contextmanager

MAX_SAMPLES = 20_000            # per stage / value: the newest ~33 min at 10 Hz
MAX_RAM_SAMPLES = 7_200         # one per second: 2 h
WARM_UP_S = 30.0                # RAM growth is measured after this
VISION_THREAD = "vision-worker"           # msbot.engine.VisionWorker's thread name
WEBENGINE_EXE = "QtWebEngineProcess.exe"  # the React UI's Chromium child processes (renderer, GPU, utility)
_TH32CS_SNAPPROCESS = 0x2
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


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


class _ProcessEntry(ctypes.Structure):
    """PROCESSENTRY32W (tlhelp32.h)."""
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


_PROCESS_API = []                         # [kernel32] once its process functions have their signatures


def _process_api():
    """kernel32 with the process functions' signatures (set once), or None."""
    if _K is None:
        return None
    if not _PROCESS_API:
        k, h, dw, ptr = _K, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER
        k.CreateToolhelp32Snapshot.argtypes = [dw, dw]; k.CreateToolhelp32Snapshot.restype = h
        for f in (k.Process32FirstW, k.Process32NextW):
            f.argtypes = [h, ptr(_ProcessEntry)]; f.restype = ctypes.c_int
        k.OpenProcess.argtypes = [dw, ctypes.c_int, dw]; k.OpenProcess.restype = h
        k.GetProcessTimes.argtypes = [h] + [ptr(ctypes.c_uint64)] * 4; k.GetProcessTimes.restype = ctypes.c_int
        _PROCESS_API.append(k)
    return _PROCESS_API[0]


def child_processes_cpu_s(exe_name, pid=None):
    """{(child pid, creation time): CPU seconds (user + kernel)} of the live DIRECT child processes of `pid` (default:
    this process) whose executable is `exe_name` (case-insensitive). Read-only: one Toolhelp32 process snapshot, then
    each matching child is opened ONLY with PROCESS_QUERY_LIMITED_INFORMATION for GetProcessTimes and closed at once -
    nothing is ever killed, signalled or changed. A child that cannot be opened is left out. None where it cannot be
    read at all (not Windows, any failure): fail-soft, it never raises. Cost: one snapshot of the system's processes
    (milliseconds) - called at the start and the end of a run, never per tick."""
    try:
        k = _process_api()
        if k is None:
            return None
        me = os.getpid() if pid is None else int(pid)
        want = str(exe_name).lower()
        snap = k.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        kids = []
        try:
            e = _ProcessEntry(); e.dwSize = ctypes.sizeof(_ProcessEntry)
            ok = k.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if e.th32ParentProcessID == me and e.th32ProcessID != me and e.szExeFile.lower() == want:
                    kids.append(int(e.th32ProcessID))
                ok = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(ctypes.c_void_p(snap))
        out = {}
        for cp in kids:
            h = k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, cp)
            if not h:
                continue
            try:
                c, x, kt, ut = (ctypes.c_uint64() for _ in range(4))
                if k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
                    out[(cp, c.value)] = (kt.value + ut.value) * 1e-7
            finally:
                k.CloseHandle(ctypes.c_void_p(h))
        return out
    except Exception:
        return None


def _python_threads():
    return {t.native_id: t.name for t in threading.enumerate() if getattr(t, "native_id", None)}


def _q(v):
    v = sorted(v)
    if not v:
        return None
    return dict(median=round(statistics.median(v), 2), p95=round(v[int(0.95 * (len(v) - 1))], 2), max=round(v[-1], 2))


def _group(name, main_name, loop_name=None):
    """The thread group of thread `name`. loop_name None: the loop is the main thread (the lab session tool; groups as
    before). Named (the application's run): the main thread is the Qt main thread, and the vision worker has its own
    group."""
    if name == (main_name if loop_name is None else loop_name):
        return "loop thread"
    if name.startswith("rb8-diagnostics"):
        return "R-B8 thread"
    if name.startswith("msbot-monsters"):
        return "R-B8 matching pool"
    if loop_name is not None and name == VISION_THREAD:
        return "vision worker"
    if loop_name is not None and name == main_name:
        return "Qt main thread"
    return "other Python threads"


def _children_cpu(children):
    return {label: child_processes_cpu_s(exe) for label, exe in (children or {}).items()}


class StageProfiler:
    def __init__(self, loop_thread=None, children=None):
        """loop_thread: the name of the decision loop's thread when it is not the main thread (the application's run);
        children: {label: executable name} of child processes whose CPU is reported as <label>_cores /
        <label>_processes in the summary's process section (the application: {"webengine": WEBENGINE_EXE})."""
        self._lock = threading.Lock()
        self._cyc = _cycle_counter()
        self.stages = {}                 # name -> [calls, deque(wall ms), CPU units, thread ident]
        self._threads = {}               # ident -> [first thread_time, first units, last thread_time, last units]
        self._values = {}
        self.ram = collections.deque(maxlen=MAX_RAM_SAMPLES); self._ram_t = -1e9
        self.t0, self.p0 = time.monotonic(), time.process_time()
        self._main = threading.main_thread().name
        self._loop = loop_thread
        self._children = dict(children or {})
        self._child0 = _children_cpu(self._children); self._child1 = None
        self._thr0 = {nid: thread_cpu_s(nid) for nid in _python_threads()}
        self._ended = {}                 # native id -> (name, CPU s): threads that ended before finish (thread_exit)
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

    def thread_exit(self):
        """A measured thread's last action (the application's run thread, 0.1.3 D-P0): its CPU so far is kept for
        finish(), which can no longer read a thread that has ended (a Stop joins the run thread BEFORE the profile is
        finished). A no-op after finish(). Measurement only."""
        nid = threading.get_native_id()
        cpu = thread_cpu_s(nid)
        if cpu is None or self.end is not None:
            return
        with self._lock:
            self._ended[nid] = (threading.current_thread().name, cpu - (self._thr0.get(nid) or 0.0))

    def finish(self):
        """End of the measured run: wall, process CPU and every Python thread's CPU - call it BEFORE the threads stop.
        A thread that already ended counts with the CPU it recorded through thread_exit(); while it is still readable,
        its live reading counts instead (never both)."""
        thr = {}
        for nid, name in _python_threads().items():
            now = thread_cpu_s(nid)
            if now is not None:
                thr[nid] = (name, now - (self._thr0.get(nid) or 0.0))
        with self._lock:
            ended = dict(self._ended)
        for nid, (name, cpu) in ended.items():
            live = thr.get(nid)
            if live is None:
                thr[nid] = (name, cpu)
            elif live[0] != name:            # the native id was reused by another thread: keep both
                thr[("ended", nid)] = (name, cpu)
        self.end = (time.monotonic() - self.t0, time.process_time() - self.p0, thr)
        self._child1 = _children_cpu(self._children)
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
            groups[_group(name, self._main, self._loop)] += c
        known = sum(groups.values())
        cores = {g: round(c / wall, 3) for g, c in sorted(groups.items())}
        cores["native threads and rest of the process"] = round(max(0.0, cpu - known) / wall, 3)
        r = [v for _, v in ram]
        warm = [v for t, v in ram if t >= WARM_UP_S] or r
        third = max(1, len(warm) // 3)
        process = dict(cpu_cores=round(cpu / wall, 3), ram_mb=None if not r else dict(
            first=round(r[0], 1), median=round(statistics.median(r), 1), peak=round(max(r), 1), last=round(r[-1], 1),
            growth_after_warm_up=round(statistics.median(warm[-third:]) - statistics.median(warm[:third]), 1),
            samples=len(r)))
        for label in self._children:
            process.update(self._child_cores(label, wall))
        return dict(
            seconds=round(wall, 1), cpu_attribution="thread cycles" if self._cyc else "thread CPU time",
            process=process, threads_cpu_cores=cores, stages=stages, values=values)

    def _child_cores(self, label, wall):
        """{<label>_cores, <label>_processes}: the CPU the child processes used between the construction and finish()
        (a child that started in between counts from its start; one that ended in between is not counted: it can no
        longer be read), and how many were alive at finish(). Both None when a probe could not read them."""
        a = (self._child0 or {}).get(label); b = (self._child1 or {}).get(label)
        if a is None or b is None:
            return {f"{label}_cores": None, f"{label}_processes": None}
        used = sum(max(0.0, cpu - a.get(key, 0.0)) for key, cpu in b.items())
        return {f"{label}_cores": round(used / wall, 3), f"{label}_processes": len(b)}
