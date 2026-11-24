"""CPU / memory of the classic window vs the modern Dashboard, same session: live capture of the stand-in game
(tools/standin_game.py must be running), markers on, dry-run farm. Usage: python tools/ui_benchmark.py classic|modern
Prints one JSON line."""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
MODE = sys.argv[1]; SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 30
t_start = time.perf_counter()
from msbot.capture import enable_dpi_awareness                           # noqa: E402

enable_dpi_awareness()
from PySide6.QtWidgets import QApplication                              # noqa: E402

app = QApplication([])
from msbot import maplib                                                 # noqa: E402
from msbot.config import ConfigStore                                    # noqa: E402


class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t), ("PrivateUsage", ctypes.c_size_t)]


def mem():
    c = PMC(); c.cb = ctypes.sizeof(c)
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 2**20, c.PeakWorkingSetSize / 2**20, c.PrivateUsage / 2**20


def run(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.005)


tmp = tempfile.mkdtemp(); store = ConfigStore(tmp)
pack = [k for k in maplib.load_packs() if k.id == "forest_of_wisdom"][0]
maplib.build_profile(store, pack, old_store=ConfigStore(os.path.join(ROOT, "data")))
store.save_app({"window_title": "MSBotStandinGame", "active_profile": "forest_of_wisdom", "overlay": True})
if MODE == "modern":
    from msbot.ui.modern import theme
    theme.apply(app)
    from msbot.ui.modern.window import ModernWindow
    w = ModernWindow(store); c = w.classic; w.resize(550, 900)
else:
    from msbot.ui.main_window import MainWindow
    w = c = MainWindow(store)
w.move(1430, 30); w.show(); run(0.5)
startup_s = time.perf_counter() - t_start
c.start(); run(1.5)
c.farm.mode.setCurrentIndex(0); c.farm.start_farm()
run(3.0)                                                                  # warm-up
cpu0, wall0 = time.process_time(), time.perf_counter()
frames0 = c.worker.latest().obs.frame_id
run(SECONDS)
cpu, wall = time.process_time() - cpu0, time.perf_counter() - wall0
frames = c.worker.latest().obs.frame_id - frames0
ws, peak, private = mem()
print(json.dumps(dict(mode=MODE, cpu_pct_of_one_core=round(100 * cpu / wall, 1), capture_fps=round(frames / wall, 1),
                      working_set_mb=round(ws), peak_working_set_mb=round(peak), private_mb=round(private),
                      startup_s=round(startup_s, 2), overlay=c.game_overlay is not None)))
w.close(); app.processEvents(); shutil.rmtree(tmp, True)
