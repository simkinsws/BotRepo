"""Screenshots of the modern Dashboard with LIVE data: a stand-in game window (separate program, real Forest
screenshot) is captured by the real bot (dry run, no input). Saves full-width and compact (550 px) shots.
Usage: .venv-ui\\Scripts\\python.exe tools\\modern_screenshots.py <out_dir>"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "live_runs", "modern")
os.makedirs(OUT, exist_ok=True)
from msbot.capture import Win32Api, enable_dpi_awareness                 # noqa: E402

enable_dpi_awareness()
from PySide6.QtWidgets import QApplication                              # noqa: E402

app = QApplication([])
from msbot import maplib                                                 # noqa: E402
from msbot.config import ConfigStore                                    # noqa: E402
from msbot.ui.modern import theme                                       # noqa: E402

theme.apply(app)
from msbot.ui.modern.window import ModernWindow                         # noqa: E402

game = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "standin_game.py"), "40", "23", "0"])
t = time.time()
while time.time() - t < 15 and not Win32Api().find("MSBotStandinGame"):
    time.sleep(0.2)
tmp = tempfile.mkdtemp(); store = ConfigStore(tmp)
pack = [k for k in maplib.load_packs() if k.id == "forest_of_wisdom"][0]
maplib.build_profile(store, pack, old_store=ConfigStore(os.path.join(ROOT, "data")))
store.save_app({"window_title": "MSBotStandinGame", "active_profile": "forest_of_wisdom", "overlay": True,
                "ntfy_topic": "lie-detector"})


def run(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)


w = ModernWindow(store)
w.set_map(f"Map: {pack.name} ({pack.region})", lambda: None)
w.move(1430, 30); w.resize(1360, 820); w.show(); run(0.5)
w.dashboard.start_btn.click()                       # the real START (classic controller)
run(2.0)
w.classic.farm.mode.setCurrentIndex(0); w.classic.farm.start_farm()   # dry run: never any input
run(3.0)
w.grab().save(os.path.join(OUT, "dashboard_full.png"))
w.resize(1000, 900); run(0.6)                       # drag narrower: the sidebar closes to icons first
w.resize(550, 900); run(1.0)
print("compact width:", w.width())
w.grab().save(os.path.join(OUT, "dashboard_compact.png"))
w.nav.expand(useAni=False); run(0.6)
w.grab().save(os.path.join(OUT, "dashboard_compact_menu_open.png"))
w.close(); app.processEvents(); game.terminate()
shutil.rmtree(tmp, True)
print("saved to", OUT)
