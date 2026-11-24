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
from msbot.diagnostics import setup_logging                             # noqa: E402
setup_logging(os.path.join(tmp, "logs"))                                 # as the real launcher: log lines reach the UI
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
w.move(1430, 30); w.resize(1360, 860); w.show(); run(0.8)
w.grab().save(os.path.join(OUT, "dashboard_full_ready.png"))           # before Start
w.dashboard.mode.setCurrentIndex(0)                                   # Practice (dry run): never any input
w.dashboard.start_btn.click()                                         # the real Start (classic controller)
run(5.0)
w.grab().save(os.path.join(OUT, "dashboard_full.png"))
w.dashboard.advanced.set_open(True); run(0.6)
w.grab().save(os.path.join(OUT, "dashboard_full_advanced.png"))
w.dashboard.advanced.set_open(False)
w.resize(550, 980); run(1.0)
print("compact width:", w.width())
w.grab().save(os.path.join(OUT, "dashboard_compact.png"))
w.sidebar.set_expanded(True); run(0.4)
w.grab().save(os.path.join(OUT, "dashboard_compact_menu_open.png"))
w.sidebar.set_expanded(False)
for k in ("farming", "monsters", "alerts", "diagnostics", "logs"):
    if k not in w.pages:
        continue
    w.show_page(k); run(0.4); w.grab().save(os.path.join(OUT, f"page_{k}_compact.png"))
w.resize(1360, 860); run(0.6)
for k in ("dashboard", "farming", "alerts", "logs", "diagnostics", "monsters"):
    if k in w.pages:
        w.show_page(k); run(0.4); w.grab().save(os.path.join(OUT, f"page_{k}_full.png"))
w.open_classic(None); run(0.8)                                          # the fallback, under the same theme
w.classic.resize(626, 1000); run(0.4); w.classic.grab().save(os.path.join(OUT, "classic_window_themed.png"))
w.classic.hide()
w.close(); app.processEvents(); game.terminate()
shutil.rmtree(tmp, True)
print("saved to", OUT)
