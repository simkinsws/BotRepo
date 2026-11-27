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
window.__maps = []; window.__msbotMap = function (m) { window.__maps.push(m); };
window.__pages = []; window.__msbotPages = function (x) { window.__pages.push(Object.keys(x).sort().join(",")); };
window.__replies = []; window.__msbotReply = function (r) { window.__replies.push(r); };
window.__send = function (o) { console.log('MSBOT_CMD ' + (typeof o === 'string' ? o : JSON.stringify(o))); };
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
out["map_messages"] = js(page, "window.__maps.length")
out["pages"] = js(page, "window.__pages.length ? window.__pages[window.__pages.length-1] : ''")
# phase 5: commands go through ONE console line; allowed and rejected ones both get a reply, nothing else happens
js(page, "window.__send({id: 1, cmd: 'ui.show', args: {page: 'logs'}}); window.__send({id: 2, cmd: 'farm.start'}); "
         "window.__send('not json'); console.log('MSBOT_CMD ' + JSON.stringify({id: 3, cmd: 'diag.copy'})); 1")
wait(600)
out["replies"] = js(page, "JSON.stringify(window.__replies.map(r => [r.id, r.cmd, r.ok]))")
out["shown_page"] = [k for k, v in w.pages.items() if v is w.stack.currentWidget()]
out["farm_loop_after_commands"] = w.classic.farm.loop is None                 # the static picture: once per map, not per update
out["map_ref"] = js(page, "JSON.stringify(window.__got[window.__got.length-1].map_preview)")
out["schema"] = js(page, "window.__got[0].schema")
out["fresh_first"] = js(page, "window.__got[window.__got.length-1].freshness")
out["seq_increasing"] = js(page, "window.__got.every((s, i, a) => i === 0 || s.seq > a[i-1].seq)")
# stale data: the engine result stops changing (simulated: latest() keeps returning one result) -> "stale" reaches the page
wk = w.classic.worker; frozen = wk.latest(); wk.latest = lambda: frozen
wait(2800); out["fresh_frozen"] = js(page, "window.__got[window.__got.length-1].freshness")
out["loaded_after_refused_navigation"] = p.loaded
del wk.latest; wait(600); out["fresh_after"] = js(page, "window.__got[window.__got.length-1].freshness")
# lifecycle: closing the preview unsubscribes (service idle); a new preview subscribes again
svc = p.service; p.close(); wait(300)
out["subs_after_preview_close"] = svc.subscribers; out["timer_after_preview_close"] = svc._timer.isActive()
p = RP.open_preview(w)
for _ in range(60):
    if p.loaded:
        break
    wait(100)
wait(800); out["got_after_reopen"] = js(p.page, "window.__got.length")
w.close(); wait(300)
out["closed_with_window"] = not p.isVisible()
out["service_closed_with_window"] = svc.closed and svc.subscribers == 0 and not svc._timer.isActive()
w.classic.stop(); shutil.rmtree(d, True); shutil.rmtree(WEB, True)
print("PROBE " + json.dumps(out))
