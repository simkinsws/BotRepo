"""Desktop check of the detection overlay switched on from the MODERN Dashboard: placed exactly over the stand-in
game window and absent from the bot's own capture. Usage: .venv-ui\\Scripts\\python.exe tools\\modern_overlay_check.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
TITLE = "MapleStory (overlay check)"
from msbot.capture import Win32Api, enable_dpi_awareness                 # noqa: E402

enable_dpi_awareness()
import cv2                                                                # noqa: E402
import numpy as np                                                        # noqa: E402
from PySide6.QtWidgets import QApplication                              # noqa: E402

app = QApplication([])
from msbot import maplib                                                 # noqa: E402
from msbot.config import ConfigStore                                    # noqa: E402
from msbot.ui.modern import theme                                       # noqa: E402

theme.apply(app)
from msbot.ui.modern.window import ModernWindow                         # noqa: E402

game = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "standin_game.py"), "40", "23", "0", TITLE])
t = time.time()
while time.time() - t < 15 and not Win32Api().find(TITLE):
    time.sleep(0.2)
tmp = tempfile.mkdtemp(); store = ConfigStore(tmp)
pack = [k for k in maplib.load_packs() if k.id == "forest_of_wisdom"][0]
maplib.build_profile(store, pack, old_store=ConfigStore(os.path.join(ROOT, "data")))
store.save_app({"window_title": TITLE, "active_profile": "forest_of_wisdom", "overlay": False})


def run(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)


w = ModernWindow(store); w.move(1430, 30); w.resize(1200, 820); w.show(); run(0.5)
w.dashboard.markers.setChecked(True); run(0.3)                           # the modern switch
w.dashboard.mode.setCurrentIndex(0); w.dashboard.start_btn.click(); run(4.0)
c = w.classic; ov = c.game_overlay
api, hwnd = c.worker.source.api, c.worker.source.hwnd
rect = api.client_rect(hwnd)
print("overlay on:", ov is not None, "| hidden from capture:", getattr(ov, "capture_hidden", None),
      "| visible:", ov.isVisible() if ov else None)
print("game client rect:", tuple(rect), "| overlay rect:", ov.geometry().getRect() if ov else None)
shown = cv2.imread(os.path.join(ROOT, "live_runs", "setup_forest_of_wisdom", "023.png"))
cap = api.grab((rect[0], rect[1], rect[0] + rect[2], rect[1] + rect[3]))
diff = np.abs(cap.astype(int) - shown.astype(int)).max(axis=2)
print(f"bot capture vs game picture: {(diff > 40).mean():.4%} pixels differ (overlay leaking would be ~1-3 %)")
print("bot sees: player", c.worker.latest().obs.player is not None, "monsters", len(c.worker.latest().obs.monsters))
w.close(); app.processEvents(); game.terminate(); shutil.rmtree(tmp, True)
