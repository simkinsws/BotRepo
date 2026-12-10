"""The application's own CPU and RAM for the Dashboard's System Resources card (owner specification 2026-12-09, A.6;
DASHBOARD_IMPLEMENTATION_SPEC.md, lead interpretation C "Resource figures"). Measurement for display only: nothing
decides on it, nothing is written to disk, no process is ever changed.

What is measured: THIS process (the app: Python core, Qt, the React host) and every live QtWebEngineProcess.exe below
it in the process tree (Chromium's renderer, GPU and utility processes of the React UI). Nothing else: other programs,
the game client and the key-release guard process are not counted.

How (Windows only; elsewhere every reading is "not available"):
- one Toolhelp32 process snapshot per sample (the same ctypes code as msbot/stage_profile.py: _process_api,
  _ProcessEntry), then each process of the app is opened ONLY with PROCESS_QUERY_LIMITED_INFORMATION for
  GetProcessTimes and K32GetProcessMemoryInfo and closed at once. Read-only. A process that has ENDED since the
  snapshot (OpenProcess: no such process, or its exit code is set) is left out. A LIVE app process that cannot be
  opened or read is still listed, without figures: the RAM figure is then not available (review fix: never a partial
  sum); its CPU time cannot be counted (the CPU figure covers the processes that could be read). No psutil, no new
  dependency;
- CPU % = the increase of (user + kernel) CPU time of those processes / the wall time between two samples / the logical
  processors (os.cpu_count()) x 100: the Task Manager convention, so 100 % = every logical processor busy. A process
  counts only between two samples it was seen in, by (pid, creation time): one first seen in a sample counts from the
  NEXT sample, and the CPU a process used between the previous sample and its end is not counted (it can no longer be
  read). The first sample of a session therefore has RAM but no CPU yet;
- RAM (INV-66, owner 2026-12-10: an understandable, accurate PHYSICAL memory figure, the same counter and process scope
  as Task Manager) = the sum of the processes' PRIVATE WORKING SET (PROCESS_MEMORY_COUNTERS_EX2.PrivateWorkingSetSize,
  Windows 10 version 1809 and later): the pages of that process alone that are in physical memory now. It is the
  counter of Task Manager's "Memory" column (Details: "Memory (active private working set)"); over this scope it equals
  the app's MSFarmBot row + its QtWebEngineProcess rows added up on Details, or the app's grouped row on the Processes
  tab (which during a run also holds the key-release guard, not counted here). Offline check against two independent
  Windows readings of the same counter: poc_readiness/poc_out/visual_fixes_2026-12-10/resource_check.json. Shared
  pages (DLLs, shared sections, the file cache) are not private, so nothing is counted twice across the processes.
  Committed memory that is not in RAM (paged out, or reserved and never touched) is not counted: that is "Commit size",
  the figure shown up to 0.1.5 (PrivateUsage), which is always >= this one. Bytes / 2**20 = MiB (Task Manager writes
  it as "MB"). Where Windows does not fill PrivateWorkingSetSize (an older version), or a live app process cannot be
  opened or read, the RAM figure is NOT AVAILABLE: no other counter is shown in its place, and no partial sum is shown;

When: a ResourceSampler runs ONE background thread ("dashboard-resources"), and only while it is switched on (the
Dashboard's resource card is mounted and the page visible: dash.resources, msbot/ui/dashboard_commands.py). It samples
at once, then every INTERVAL_S (5 s, never more often), keeps the latest reading in RAM (latest()), and stops when it
is switched off. The 5 s also hold across switching off and on (review m4): the time the last sample began is kept, and
a session that starts within INTERVAL_S of it waits for the rest of that interval before its first sample, so leaving
and opening the Dashboard (or hiding and showing the window) never samples more often. The UI thread only reads the
cached reading; it never samples."""
import ctypes
import os
import threading
import time

from ..stage_profile import (WEBENGINE_EXE, _PROCESS_QUERY_LIMITED_INFORMATION, _TH32CS_SNAPPROCESS, _ProcessEntry,
                             _process_api)

INTERVAL_S = 5.0                 # the owner's limit: never more often than once every 5 s
THREAD_NAME = "dashboard-resources"
_SIZE_T = ctypes.c_size_t


class _MemoryCounters(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX2 (psapi.h; Windows 10 version 1809 and later)."""
    _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32), ("PeakWorkingSetSize", _SIZE_T),
                ("WorkingSetSize", _SIZE_T), ("QuotaPeakPagedPoolUsage", _SIZE_T), ("QuotaPagedPoolUsage", _SIZE_T),
                ("QuotaPeakNonPagedPoolUsage", _SIZE_T), ("QuotaNonPagedPoolUsage", _SIZE_T),
                ("PagefileUsage", _SIZE_T), ("PeakPagefileUsage", _SIZE_T), ("PrivateUsage", _SIZE_T),
                ("PrivateWorkingSetSize", _SIZE_T), ("SharedCommitUsage", ctypes.c_uint64)]


_UNSET = ctypes.c_size_t(-1).value   # PrivateWorkingSetSize before the call: still this afterwards = not filled in
_STILL_ACTIVE = 259                  # GetExitCodeProcess of a process that has not ended
_NO_SUCH_PROCESS = 87                # OpenProcess's last error (ERROR_INVALID_PARAMETER) for a pid that no longer exists


_MEM_API = []                    # [kernel32] once K32GetProcessMemoryInfo has its signature


def _api():
    """kernel32 with the process functions' signatures (stage_profile's) and K32GetProcessMemoryInfo, or None."""
    k = _process_api()
    if k is None:
        return None
    if not _MEM_API:
        f = k.K32GetProcessMemoryInfo
        f.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MemoryCounters), ctypes.c_uint32]; f.restype = ctypes.c_int
        g = k.GetExitCodeProcess
        g.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]; g.restype = ctypes.c_int
        _MEM_API.append(k)
    return _MEM_API[0]


def app_processes(root=None, exe_name=WEBENGINE_EXE):
    """[(pid, creation time, CPU seconds (user + kernel), private working set bytes or None)] of the app process `root`
    (default: this process) and every live `exe_name` process below it (a child, or a child of a counted child, created
    after its parent: a reused parent pid never adds a stranger). A live child that cannot be opened or read is listed
    as (pid, None, None, None): no RAM figure then (its creation time cannot be checked either, so the fail-safe side is
    "not available", never a partial sum); its own children are not walked. A child that has ended is left out. None
    where it cannot be read at all (not Windows, the snapshot failed, this process itself unreadable). Read-only,
    fail-soft: it never raises."""
    try:
        k = _api()
        if k is None:
            return None
        me = os.getpid() if root is None else int(root)
        want = str(exe_name).lower()
        snap = k.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        kids = {}                                           # parent pid -> [child pid] of the wanted executable
        try:
            e = _ProcessEntry(); e.dwSize = ctypes.sizeof(_ProcessEntry)
            ok = k.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                pid, parent = int(e.th32ProcessID), int(e.th32ParentProcessID)
                if pid != me and pid != parent and e.szExeFile.lower() == want:
                    kids.setdefault(parent, []).append(pid)
                ok = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(ctypes.c_void_p(snap))
        root_row = _read(k, me)
        if root_row is None or root_row is _UNREADABLE:
            return None
        out, todo, seen = [root_row], [root_row], {me}
        while todo:
            parent = todo.pop()
            for cp in kids.get(parent[0], ()):
                if cp in seen:
                    continue
                seen.add(cp)
                row = _read(k, cp)
                if row is None:                               # ended since the snapshot: left out
                    continue
                if row is _UNREADABLE:                        # live but unreadable: listed without figures
                    out.append((cp, None, None, None))
                elif row[1] >= parent[1]:                     # created after its parent: not a reused parent pid
                    out.append(row); todo.append(row)
        return out
    except Exception:
        return None


_UNREADABLE = object()          # _read(): the process is there, but it could not be opened or read


def _read(k, pid):
    """(pid, creation time, CPU s, private working set bytes or None) of one process, opened with the limited query
    right only and closed at once. None: it has ENDED (OpenProcess: no such process, or its exit code is set).
    _UNREADABLE: it could not be opened (any other refusal) or its times could not be read. The memory is None when
    Windows refuses the call or does not fill PrivateWorkingSetSize (the module text: not available, no substitute)."""
    h = k.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
    if not h:
        return None if ctypes.get_last_error() == _NO_SUCH_PROCESS else _UNREADABLE
    try:
        code = ctypes.c_uint32(_STILL_ACTIVE)
        if k.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != _STILL_ACTIVE:
            return None                                       # ended (its handle is still open somewhere)
        c, x, kt, ut = (ctypes.c_uint64() for _ in range(4))
        if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(kt), ctypes.byref(ut)):
            return _UNREADABLE
        return int(pid), int(c.value), (kt.value + ut.value) * 1e-7, _private_ws(k, h)
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def _private_ws(k, h):
    """PrivateWorkingSetSize of an open process, or None (refused, not filled in, or not within the working set)."""
    m = _MemoryCounters(); m.cb = ctypes.sizeof(_MemoryCounters)
    m.PrivateWorkingSetSize = _UNSET
    if not k.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
        return None
    v = int(m.PrivateWorkingSetSize)
    return v if v != _UNSET and v <= int(m.WorkingSetSize) else None


class ResourceMeter:
    """CPU % and RAM of the app from successive app_processes() readings (the module text: normalisation and
    accounting). reader() -> rows or None; clock: monotonic seconds; cpus: the logical processors."""

    def __init__(self, reader=app_processes, clock=time.monotonic, cpus=None):
        self.reader, self.clock = reader, clock
        self.cpus = int(cpus or os.cpu_count() or 1)
        self._prev = None                                  # (t, {(pid, created): CPU s})

    def sample(self):
        """One reading: {available, cpu_pct (None until a second sample), ram_mb (MiB of private working set; None when
        any process's could not be read), processes, cpus, reason}."""
        rows = self.reader()
        now = self.clock()
        if not rows:
            self._prev = None
            return {"available": False, "cpu_pct": None, "ram_mb": None, "processes": None, "cpus": self.cpus,
                    "reason": "the app's processes could not be read"}
        cur = {(pid, created): cpu for pid, created, cpu, _ in rows if cpu is not None}   # unreadable: no CPU
        cpu_pct = None
        if self._prev is not None and now > self._prev[0]:
            t0, before = self._prev
            used = sum(max(0.0, cpu - before[key]) for key, cpu in cur.items() if key in before)
            cpu_pct = round(100.0 * used / (now - t0) / self.cpus, 1)
        self._prev = (now, cur)
        ram = None if any(r[3] is None for r in rows) else round(sum(r[3] for r in rows) / 2 ** 20)   # MiB, all or none
        return {"available": True, "cpu_pct": cpu_pct, "ram_mb": ram, "processes": len(rows), "cpus": self.cpus,
                "reason": None}


class ResourceSampler:
    """The background sampler (module text). start() / stop() from the UI thread; latest() from any thread:
    (version, reading or None); the version increases with every new reading and with every start (a new session's
    first reading never repeats an old one)."""

    def __init__(self, meter_factory=ResourceMeter, interval_s=INTERVAL_S, thread_factory=threading.Thread,
                 clock=time.monotonic):
        self.meter_factory, self.interval_s, self.thread_factory = meter_factory, max(INTERVAL_S, interval_s), \
            thread_factory
        self.clock = clock
        self._lock = threading.Lock()
        self._latest, self._version = None, 0
        self._last_t = None                                # clock() when the last sample began (any session)
        self._stop = None                                  # the running session's stop event (None: off)
        self.samples = 0                                   # readings taken (all sessions): for the tests and the log

    @property
    def running(self):
        return self._stop is not None

    def start(self):
        """Switch on (no-op when on): a new meter (a fresh CPU baseline), the cached reading cleared."""
        if self._stop is not None:
            return False
        stop = threading.Event()
        with self._lock:
            self._latest = None
            self._version += 1
        self._stop = stop
        t = self.thread_factory(target=self._run, args=(stop, self.meter_factory()), name=THREAD_NAME, daemon=True)
        t.start()
        return True

    def stop(self):
        """Switch off (no-op when off): the thread ends at its next wake-up, at once when it is waiting."""
        stop, self._stop = self._stop, None
        if stop is None:
            return False
        stop.set()
        return True

    def latest(self):
        with self._lock:
            return self._version, self._latest

    def first_wait(self):
        """Seconds a session starting now waits before its first sample: the rest of the interval since the last
        sample of ANY session (0 when there was none, or it began at least interval_s ago)."""
        with self._lock:
            last = self._last_t
        return 0.0 if last is None else max(0.0, last + self.interval_s - self.clock())

    def _run(self, stop, meter):
        wait = self.first_wait()
        if wait > 0 and stop.wait(wait):                   # switched off while waiting: no sample
            return
        while not stop.is_set():
            with self._lock:
                self._last_t = self.clock()                # when it begins: an abandoned reading counts too
            try:
                r = meter.sample()
            except Exception:                              # never raised into anything: the card says not available
                r = {"available": False, "cpu_pct": None, "ram_mb": None, "processes": None, "cpus": None,
                     "reason": "the reading failed"}
            with self._lock:
                if stop.is_set():                          # switched off meanwhile: this reading is not shown
                    break
                self._latest = r
                self._version += 1
                self.samples += 1
            if stop.wait(self.interval_s):
                break
