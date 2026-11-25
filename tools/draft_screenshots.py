"""Screenshots of the Draft label: modern map chooser (full width) with a draft map selected, and the Dashboard
header for a draft map. Uses a temporary copy of maps/ in which the given map ids are drafts (or the real maps/ when
none are given). Usage: .venv-ui\\Scripts\\python.exe tools\\draft_screenshots.py OUTDIR [draft_id ...]"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from msbot import maplib  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui.modern import theme  # noqa: E402

theme.apply(app)
from msbot.ui.modern.dialogs import ModernMapChooser  # noqa: E402
from msbot.ui.modern.window import ModernWindow  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); drafts = sys.argv[2:]
tmp = Path(tempfile.mkdtemp()); maps = tmp / "maps"; shutil.copytree(maplib.MAPS_DIR, maps)
for pid in drafts:
    f = maps / pid / "map.json"; j = json.loads(f.read_text(encoding="utf-8")); j["status"] = "draft"
    f.write_text(json.dumps(j), encoding="utf-8")
packs = maplib.load_packs(maps)


def run(s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)


store = ConfigStore(tmp / "data")
ch = ModernMapChooser(store, packs, grab=None); ch.move(40, 30); ch.resize(1180, 860); ch.show(); run(0.6)
target = next((i for i, p in enumerate(packs) if p.draft), 0)
ch.cards[target].mousePressEvent(None); run(0.5)
ch.grab().save(str(out / "chooser_draft_full.png"))
ch.resize(760, 980); run(0.6); ch.grab().save(str(out / "chooser_draft_narrow.png"))
p = packs[target]; ch.close()
w = ModernWindow(store); w.set_map(f"Map: {p.name} ({p.region})" + (maplib.DRAFT_SUFFIX if p.draft else ""), lambda: None)
w.setWindowTitle(f"MS Farm Bot - {p.shown_name}"); w.move(40, 30); w.resize(1360, 860); w.show(); run(0.8)
w.grab().save(str(out / "dashboard_draft.png")); w.resize(550, 980); run(0.8); w.grab().save(str(out / "dashboard_draft_compact.png"))
w.close(); app.processEvents(); shutil.rmtree(tmp, True)
print("saved to", out, "| draft shown:", p.shown_name)
