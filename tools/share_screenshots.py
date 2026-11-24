r"""Screenshots of every screen at a normal desktop size (1200 x 820, sidebar open) with live demo data, for sharing.
Usage: .venv-ui\Scripts\python.exe tools\share_screenshots.py [out_dir]"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "live_runs", "share")
os.makedirs(OUT, exist_ok=True)
TITLE = "MapleStory (demo)"
from msbot.capture import Win32Api, enable_dpi_awareness                 # noqa: E402

enable_dpi_awareness()
import cv2                                                                # noqa: E402
from PySide6.QtWidgets import QApplication                              # noqa: E402

app = QApplication([])
from msbot import maplib                                                 # noqa: E402
from msbot.config import ConfigStore                                    # noqa: E402
from msbot.diagnostics import setup_logging                             # noqa: E402
from msbot.ui.modern import theme                                       # noqa: E402

theme.apply(app)
from msbot.ui.modern.window import ModernWindow                         # noqa: E402

game = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "standin_game.py"), "60", "23", "0", TITLE])
t = time.time()
while time.time() - t < 15 and not Win32Api().find(TITLE):
    time.sleep(0.2)
tmp = tempfile.mkdtemp(); store = ConfigStore(tmp); setup_logging(os.path.join(tmp, "logs"))
pack = [k for k in maplib.load_packs() if k.id == "forest_of_wisdom"][0]
old = ConfigStore(os.path.join(ROOT, "data"))
maplib.build_profile(store, pack, old_store=old)
store.save_app({"window_title": TITLE, "active_profile": "forest_of_wisdom", "overlay": True, "ntfy_topic": "msbot-example-channel"})


def run(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)


w = ModernWindow(store)
w.set_map(f"Map: {pack.name} ({pack.region})", lambda: None)
w.move(1430, 30); w.resize(1200, 820); w.show(); run(0.8)
w.dashboard.mode.setCurrentIndex(0); w.dashboard.start_btn.click(); run(5.0)    # Practice: no keys pressed
for i, k in enumerate(("dashboard", "farming", "monsters", "alerts", "logs", "diagnostics"), 1):
    w.show_page(k); w.pages[k].verticalScrollBar().setValue(0); run(0.6)
    w.grab().save(os.path.join(OUT, f"{i}_{k}.png"))
w.show_page("dashboard"); w.dashboard.advanced.set_open(True); run(0.8)
w.grab().save(os.path.join(OUT, "1b_dashboard_advanced.png")); w.dashboard.advanced.set_open(False)
w.close(); app.processEvents(); game.terminate()

from types import SimpleNamespace                                       # noqa: E402

from msbot.ui.modern.dialogs import ModernCalibrationDialog as CalibrationDialog  # noqa: E402
from msbot.ui.modern.dialogs import ModernMapChooser as MapChooser      # noqa: E402
from msbot.ui.modern.dialogs import ModernMonsterWizard as MonsterWizard  # noqa: E402


def shot(d, name, size):
    d.resize(*size); d.show(); run(0.4); d.grab().save(os.path.join(OUT, name)); d.close()


shot(MapChooser(ConfigStore(tempfile.mkdtemp()), maplib.load_packs(), grab=lambda: None, old_store=old),
     "7_map_chooser.png", (1120, 720))
prof, _ = old.load_profile("forest_of_wisdom")
frame = cv2.imread(os.path.join(ROOT, "live_runs", "setup_forest_of_wisdom", "023.png"))
shot(CalibrationDialog(prof, frame, grab_frame=lambda: frame), "8_calibration.png", (1360, 880))
wz = MonsterWizard(prof, lambda: SimpleNamespace(image=frame, obs=SimpleNamespace(player=None, frame_id=1, t=0.0)))
wz.timer.stop()
shot(wz, "9_monster_wizard.png", (920, 780))
wz2 = MonsterWizard(prof, lambda: SimpleNamespace(image=frame, obs=SimpleNamespace(player=SimpleNamespace(x=686, feet_y=488, box=(680, 430, 692, 445), facing="right"), frame_id=1, t=0.0)))
wz2.timer.stop(); wz2.take_picture(); wz2._on_box(400, 430, 470, 492); wz2.name.setText("slime")
shot(wz2, "9b_monster_wizard_box.png", (920, 780))
shutil.rmtree(tmp, True)
print("saved to", OUT)
