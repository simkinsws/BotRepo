"""Subprocess probe for tests/test_react_preview.py (Qt WebEngine must be imported before the QApplication, so it runs
in its own process). Offline: synthetic scene, a tiny fixture page; no game, no input. Prints one JSON line."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
WEB = Path(tempfile.mkdtemp(prefix="msbot_rp_page_"))
(WEB / "index.html").write_text("""<!doctype html><html><body><script>
window.__got = []; window.__msbotSnapshot = function (s) { window.__got.push(s); };
</script></body></html>""", encoding="utf-8")
os.environ["MSBOT_REACT_PREVIEW"] = str(WEB)

from msbot.ui import react_preview as RP  # noqa: E402
assert RP.prepare()
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication([])
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui.modern.window import ModernWindow  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_ui import Loop  # noqa: E402


def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()


def js(page, code):
    loop, res = QEventLoop(), {}
    page.runJavaScript(code, 0, lambda v: (res.update(v=v), loop.quit())); loop.exec(); return res.get("v")


d = Path(tempfile.mkdtemp(prefix="msbot_rp_data_"))
st = ConfigStore(d); st.save_profile(S.profile())
w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
w.classic.start()
t = time.time()
while w.classic.worker.latest() is None and time.time() - t < 5:
    wait(50)
p = RP.open_preview(w)
out = {"opened": p is not None}
for _ in range(60):
    if p.loaded:
        break
    wait(100)
wait(1500)
page = p.page
out["web_channel"] = page.webChannel() is not None
out["got"] = js(page, "window.__got.length")
out["last_headline"] = js(page, "window.__got[window.__got.length-1].view.headline")
out["py_headline"] = w.dashboard.view().headline
out["qt_object"] = js(page, "typeof qt")                           # Qt's channel transport exists only with a channel
out["window_open"] = js(page, "String(window.open('about:blank'))")
before = page.url().toString()
js(page, "location.href = 'file:///C:/Windows/win.ini'; 1")           # outside the build folder: must be refused
wait(500)
out["url_unchanged"] = page.url().toString() == before
out["refused"] = list(page.refused)
out["title"] = p.windowTitle()
ticks = sorted(p.tick_ms)
out["tick_ms_p95"] = ticks[int(len(ticks) * 0.95) - 1] if ticks else None
out["seq"] = p.seq
w.close(); wait(300)
out["closed_with_window"] = not p.isVisible()
w.classic.stop(); shutil.rmtree(d, True); shutil.rmtree(WEB, True)
print("PROBE " + json.dumps(out))
