"""Screenshots of the dialogs (map chooser, calibration, Monster Wizard) under the modern theme.
Usage: .venv-ui\\Scripts\\python.exe tools\\modern_dialog_shots.py <out_dir> [suffix]"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "live_runs", "modern")
SUF = sys.argv[2] if len(sys.argv) > 2 else ""
os.makedirs(OUT, exist_ok=True)
from msbot.capture import enable_dpi_awareness                           # noqa: E402

enable_dpi_awareness()
import cv2                                                                # noqa: E402
from PySide6.QtWidgets import QApplication                              # noqa: E402

app = QApplication([])
from msbot import maplib                                                 # noqa: E402
from msbot.config import ConfigStore                                    # noqa: E402
from msbot.ui.modern import theme                                       # noqa: E402

theme.apply(app)
from types import SimpleNamespace                                       # noqa: E402

from msbot.ui.calibration import CalibrationDialog                      # noqa: E402
from msbot.ui.map_chooser import MapChooser                             # noqa: E402
from msbot.ui.monster_wizard import MonsterWizard                       # noqa: E402


def shot(w, name, size):
    w.resize(*size); w.show()
    for _ in range(10):
        app.processEvents()
    w.grab().save(os.path.join(OUT, f"dialog_{name}{SUF}.png")); w.close()


store = ConfigStore(tempfile.mkdtemp())
old = ConfigStore(os.path.join(ROOT, "data"))
packs = maplib.load_packs()
shot(MapChooser(store, packs, grab=lambda: None, old_store=old), "map_chooser", (780, 560))
prof, _ = old.load_profile("forest_of_wisdom")
frame = cv2.imread(os.path.join(ROOT, "live_runs", "setup_forest_of_wisdom", "023.png"))
shot(CalibrationDialog(prof, frame, grab_frame=lambda: frame), "calibration", (1100, 760))
latest = lambda: SimpleNamespace(image=frame, obs=SimpleNamespace(player=None, frame_id=1, t=0.0))
wz = MonsterWizard(prof, latest); wz.timer.stop()
shot(wz, "monster_wizard", (900, 700))
print("saved to", OUT)
