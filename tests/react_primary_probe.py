"""Subprocess probe for R1 (React as the primary window). Real Windows platform (windows placed off-screen), synthetic
scene, fixture page; no game, no input. Prints one JSON line."""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "windows"
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
WEB = Path(tempfile.mkdtemp(prefix="msbot_rpp_page_"))
(WEB / "index.html").write_text("<!doctype html><html><body><script>window.__got=[];"
                                "window.__msbotSnapshot=function(s){window.__got.push(s.seq);};</script></body></html>",
                                encoding="utf-8")
os.environ["MSBOT_REACT_PREVIEW"] = str(WEB); os.environ["MSBOT_REACT_PRIMARY"] = "1"

from msbot.ui import react_preview as RP  # noqa: E402
assert RP.prepare() and RP.primary()
from PySide6.QtCore import QEventLoop, QTimer, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication([]); app.setQuitOnLastWindowClosed(False)            # the probe ends itself
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui.modern.window import ModernWindow  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_ui import Loop  # noqa: E402


def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()


def make():
    d = Path(tempfile.mkdtemp(prefix="msbot_rpp_data_")); st = ConfigStore(d); st.save_profile(S.profile())
    w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); w.move(-4000, -4000)
    p = RP.open_preview(w); p.move(-3000, -3000)
    for _ in range(60):
        if p.loaded:
            break
        wait(100)
    return w, p, d


out = {}
w, p, d = make()
c = w.classic; c.start(); t = time.time()
while c.worker.latest() is None and time.time() - t < 5:
    wait(50)
wait(600)
out["qt_hidden_at_start"] = not w.isVisible(); out["react_visible"] = p.isVisible()
out["primary"] = p.primary; out["quit_on_close"] = p.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose)
out["title"] = p.windowTitle()
p.commands.handle('{"id":1,"cmd":"ui.show","args":{"page":"logs"}}'); wait(300)
out["qt_shown_by_command"] = w.isVisible()
ctypes.windll.user32.PostMessageW(int(w.winId()), 0x0010, 0, 0)            # WM_CLOSE = the user closing the window
wait(600)
out["user_close_only_hides"] = (not w.isVisible()) and p.isVisible() and c.worker.running and not p.service.closed
w.close(); wait(500)                                                       # programmatic close (as Change map)
out["programmatic_close_closes_both"] = (not p.isVisible()) and p.service.closed and not c.worker.running
shutil.rmtree(d, True)
w2, p2, d2 = make()
c2 = w2.classic; c2.start(); wait(800)
p2.close(); wait(600)                                                      # closing React closes the app's window
out["closing_react_stops_capture"] = (not c2.worker.running) and (not w2.isVisible()) and p2.service.closed
shutil.rmtree(d2, True); shutil.rmtree(WEB, True)
print("PROBE " + json.dumps(out))
