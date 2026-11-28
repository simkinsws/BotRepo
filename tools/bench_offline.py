"""D57 offline performance benchmark (repeatable; no game, no input, no network).

Runs the REAL lab window (ModernWindow: capture worker -> engine -> poll -> title check -> overlay data -> status
service + pages data) for a fixed time on recorded 1366x768 frames from the repository (tests/fixtures/real,
tests/fixtures/live), cycled, with the Unknown-map set-up (whole monster library = the heaviest monster search).
Qt runs offscreen; React is not started (its cost is the status/pages publishing measured here).

Measured (MEASURED, this machine): processing FPS (engine results/s), engine latency per frame (median / p95, and the
stages the engine reports), process CPU (cores used = CPU time / wall time), working set (start / end / peak),
UI responsiveness (a 20 ms Qt timer: lateness median / p95 / max = main-thread stalls), title check per check
(median / p95 / count), status service tick (median / p95), stability (worker errors, status errors, exceptions).

  python tools/bench_offline.py [--seconds 30] [--root REPO] [--json OUT] [--label NAME]
--root: run another checkout (e.g. a worktree of the tag pre-map-simplification) with THIS script, for before/after.
Prints one JSON line. Compare runs only on the same machine, same --seconds, nothing else heavy running.
"""
import argparse
import ctypes
import glob
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--seconds", type=float, default=30)
ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
ap.add_argument("--frames", default=str(Path(__file__).resolve().parents[1] / "tests" / "fixtures"))
ap.add_argument("--json"); ap.add_argument("--label", default="")
A = ap.parse_args()
OUT_JSON = Path(A.json).resolve() if A.json else None          # before the chdir below
ROOT = Path(A.root).resolve(); sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
os.environ.update(QT_QPA_PLATFORM="offscreen", MSBOT_LAB="1", MSBOT_TEST_800X600="1")
DATA = Path(tempfile.mkdtemp(prefix="msbot_bench_")); os.environ["MSBOT_DATA_DIR"] = str(DATA)


class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetCurrentProcess.restype = wintypes.HANDLE
_k32.K32GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD)
_k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL


def mem_mb():
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    _k32.K32GetProcessMemoryInfo(_k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 2**20, c.PeakWorkingSetSize / 2**20


def q(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(p * len(xs)))], 2) if xs else None


def med(xs):
    return round(statistics.median(xs), 2) if xs else None


import cv2  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from msbot import capture as C  # noqa: E402
from msbot import maplib  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui.modern.window import ModernWindow  # noqa: E402

frames = [cv2.imread(f) for f in sorted(glob.glob(str(Path(A.frames) / "real" / "*.png")))
          + sorted(glob.glob(str(Path(A.frames) / "live" / "*.png")))]
frames = [f for f in frames if f is not None and f.shape[:2] == (768, 1366)]


class Cycle:
    """The recorded frames, cycled, through the real Frame construction (like a capture source)."""
    def __init__(self):
        self.i = 0

    def grab(self):
        img = frames[self.i % len(frames)]; self.i += 1
        st, det = C.check_image(img)
        return C._frame(img.copy(), st, det, True, "bench")

    def close(self):
        pass


def wait(ms):
    lp = QEventLoop(); QTimer.singleShot(int(ms), lp.quit); lp.exec()


st = ConfigStore(DATA)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # tests.synthetic from THIS checkout (same profile)
from tests import synthetic as S  # noqa: E402
st.save_profile(S.profile(name="bench_character", monsters=()), character_time=1.0)
maplib.build_profile(st, maplib.unknown_pack())
st.save_app({"window_title": "MapleStory", "active_profile": maplib.UNKNOWN_MAP_ID, "overlay": False})
mem0 = mem_mb()[0]
w = ModernWindow(st, source_factory=Cycle)
c = w.classic
from msbot.ui import status_service as SS  # noqa: E402
svc = SS.for_window(w)
pages = []; svc.subscribe_pages(pages.append) if hasattr(svc, "subscribe_pages") else None
snaps = []; svc.subscribe(snaps.append)
lag, last = [], [None]


def beat():
    now = time.perf_counter()
    if last[0] is not None:
        lag.append(max(0.0, (now - last[0]) * 1000 - 20))
    last[0] = now


hb = QTimer(); hb.timeout.connect(beat); hb.start(20)
c.start(); wait(2000)                                           # warm-up (templates, first results)
ids, lat, stages = set(), [], {}
gt = getattr(c, "geo_title", None); tt0 = len(gt.timings_ms) if gt is not None else 0
tick0 = len(svc.tick_ms); lag.clear(); last[0] = None
cpu0, wall0 = time.process_time(), time.perf_counter(); peak = 0.0
end = wall0 + A.seconds
while time.perf_counter() < end:
    wait(50)
    r = c.worker.latest() if c.worker is not None else None
    if r is not None and r.obs.frame_id not in ids:
        ids.add(r.obs.frame_id)
        tm = getattr(r.obs, "timings_ms", {}) or {}
        if tm:
            lat.append(sum(v for v in tm.values() if isinstance(v, (int, float))))
            for k, v in tm.items():
                if isinstance(v, (int, float)):
                    stages.setdefault(k, []).append(v)
    peak = max(peak, mem_mb()[0])
wall = time.perf_counter() - wall0; cpu = time.process_time() - cpu0
n_frames = (c.worker.frames_done if hasattr(c.worker, "frames_done") else None)
err = getattr(c.worker, "error", None)
c.stop(); hb.stop()
tt = list(gt.timings_ms[tt0:]) if gt is not None else []
out = {"label": A.label, "root": str(ROOT), "seconds": round(wall, 1), "frames_in_set": len(frames),
       "processing_fps": round(len(ids) / wall, 2), "results_seen": len(ids),
       "engine_ms": {"median": med(lat), "p95": q(lat, .95)},
       "engine_stage_median_ms": {k: med(v) for k, v in sorted(stages.items())},
       "cpu_cores_used": round(cpu / wall, 3),
       "memory_mb": {"start": round(mem0, 1), "end": round(mem_mb()[0], 1), "peak": round(max(peak, mem_mb()[1]), 1)},
       "ui_timer_lateness_ms": {"median": med(lag), "p95": q(lag, .95), "max": round(max(lag), 1) if lag else None,
                                "over_100ms": sum(1 for x in lag if x > 100)},
       "title_check_ms": {"count": len(tt), "median": med(tt), "p95": q(tt, .95)} if gt is not None else None,
       "status_tick_ms": {"median": med(list(svc.tick_ms)[tick0:]), "p95": q(list(svc.tick_ms)[tick0:], .95)},
       "status_published": len(snaps), "pages_published": len(pages),
       "stability": {"worker_error": err, "status_errors": svc.errors}}
w.close(); wait(200); shutil.rmtree(DATA, ignore_errors=True)
line = json.dumps(out)
print(line)
if OUT_JSON:
    OUT_JSON.write_text(line + "\n", encoding="utf-8")
