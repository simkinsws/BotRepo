"""End-to-end without the game: a stand-in 'MapleStory' window plays real 1366x768 Forest screenshots; the REAL bot
window captures it (dry run, no input), recognises, and draws the markers on the overlay above it.
Saves: what you would see (stand-in + overlay), what the BOT captured (must not contain the overlay)."""
import glob
import os
import shutil
import sys
import tempfile
import time

ROOT = r"C:\GIT\MapleStoryFarmingBot"; sys.path.insert(0, ROOT); os.chdir(ROOT)
OUT = sys.argv[1]
import cv2                                                               # noqa: E402
import numpy as np                                                       # noqa: E402
from PySide6.QtCore import Qt                                            # noqa: E402
from PySide6.QtGui import QImage, QPainter, QPixmap                      # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget                      # noqa: E402

from msbot.capture import enable_dpi_awareness                           # noqa: E402

enable_dpi_awareness()
app = QApplication([])
from msbot.config import ConfigStore                                    # noqa: E402
from msbot.ui.main_window import MainWindow                             # noqa: E402

shots = sorted(glob.glob(os.path.join(ROOT, "live_runs", "setup_forest_of_wisdom", "*.png")))
frames = [cv2.imread(f) for f in shots]


tmp = tempfile.mkdtemp()
store = ConfigStore(tmp)
from msbot import maplib                                                  # the map pack v2 (poses grouped)
pack = [k for k in maplib.load_packs() if k.id == "forest_of_wisdom"][0]
maplib.build_profile(store, pack, old_store=ConfigStore(os.path.join(ROOT, "data")))
store.save_app({"window_title": "MSBotStandinGame", "active_profile": "forest_of_wisdom", "overlay": True})

import subprocess
FRAME = 23                                             # the screenshot with the 3 slimes on the platform
game = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(__file__), "standin_game.py"), "25", str(FRAME), "0"])
from msbot.capture import Win32Api
t = time.time()
while time.time() - t < 10 and not Win32Api().find("MSBotStandinGame"):
    time.sleep(0.2)
time.sleep(0.5)
w = MainWindow(store); w.move(1420, 40); w.show()
print("overlay on:", w.game_overlay is not None, "| capture hidden:", getattr(w.game_overlay, "capture_hidden", None))
w.start()
import ctypes
_gh = Win32Api().find("MSBotStandinGame")[0][0]
for _ in range(3):
    app.processEvents(); time.sleep(0.1)
print("stand-in brought to front:", bool(ctypes.windll.user32.SetForegroundWindow(_gh)))
t0 = time.time()
while time.time() - t0 < 3:
    app.processEvents(); time.sleep(0.02)
w.farm.mode.setCurrentIndex(0); w.farm.start_farm()                    # DRY RUN: never any input


def run(seconds):
    t = time.time()
    while time.time() - t < seconds:
        app.processEvents(); time.sleep(0.02)


run(3.0)
ov = w.game_overlay; r = w.worker.latest()
api = w.worker.source.api; hwnd = w.worker.source.hwnd
rect = api.client_rect(hwnd)
print("stand-in client rect:", rect, "| overlay geometry:", ov.geometry().getRect() if ov else None,
      "| overlay visible:", ov.isVisible() if ov else None)
print("frame shown:", FRAME, "| bot sees: player", r.obs.player is not None, "monsters", len(r.obs.monsters),
      "bars", len(r.obs.monster_bars), "| farm:", w.farm.loop.snapshot().state, "-", w.farm.loop.snapshot().reason[:60])
# what the bot captured vs what the stand-in shows (identical = the overlay is invisible to the bot)
shown = frames[FRAME]
cap = api.grab((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
diff = np.abs(cap.astype(int) - shown.astype(int)).max(axis=2)
print(f"bot capture vs displayed game picture: {(diff > 40).mean():.4%} pixels differ (overlay leaking would be ~1-3 %)")
cv2.imwrite(os.path.join(OUT, "e2e_bot_capture.png"), cap)
# what YOU see: the overlay's own rendering over the game picture (the overlay itself can't be screen-captured)
pm = ov.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
o = np.frombuffer(pm.constBits(), np.uint8).reshape(pm.height(), pm.bytesPerLine())[:, :pm.width() * 3].reshape(pm.height(), pm.width(), 3)
o = cv2.cvtColor(o, cv2.COLOR_RGB2BGR)
o = cv2.resize(o, (shown.shape[1], shown.shape[0]), interpolation=cv2.INTER_NEAREST)
key = (o[..., 0] <= 2) & (o[..., 1] <= 2) & (o[..., 2] <= 2)
seen = shown.copy(); seen[~key] = o[~key]
cv2.imwrite(os.path.join(OUT, "e2e_what_you_see.png"), seen)
w.grab().save(os.path.join(OUT, "e2e_bot_window.png"))
w.farm.stop_farm(); w.close(); app.processEvents(); game.terminate()
shutil.rmtree(tmp, True)
