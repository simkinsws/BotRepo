"""Subprocess probe for tests/test_react_shell.py: the React shell host (msbot/ui/shell/host.py) with a tiny fixture
page in place of the React build. Qt WebEngine must be imported before the QApplication, so it runs in its own
process. Offscreen platform, synthetic scene; no game, no input, no real web build. Prints one JSON line "PROBE {...}".

The page records every push (window.__msbotPush), status snapshot, page data and command reply, and answers each
prompt with what window.__answer(prompt) returns (null: no answer)."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("MSBOT_RELEASE", None)                  # development: build_dir() honours the preview folder
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
WEB = Path(tempfile.mkdtemp(prefix="msbot_shell_page_"))
PAGE = r"""<!doctype html><html><body><script>
window.__push = []; window.__got = []; window.__pages = []; window.__maps = []; window.__replies = [];
window.__send = function (o) { console.log('MSBOT_CMD ' + (typeof o === 'string' ? o : JSON.stringify(o))); };
window.__answer = function (p) { return {id: p.id, key: p.buttons[0].key}; };
window.__msbotPush = function (ch, p) {
  window.__push.push([ch, p]);
  if (ch === 'prompt') {
    var a = window.__answer(p);
    if (a) { setTimeout(function () { window.__send({id: 1000 + p.id, cmd: 'prompt.answer', args: a}); }, 30); }
  }
};
window.__msbotSnapshot = function (s) { window.__got.push(s); };
window.__msbotPages = function (x) { window.__pages.push(Object.keys(x).sort().join(',')); };
window.__msbotMap = function (m) { window.__maps.push(m); };
window.__msbotReply = function (r) { window.__replies.push(r); };
</script></body></html>"""
(WEB / "index.html").write_text(PAGE, encoding="utf-8")
os.environ["MSBOT_REACT_PREVIEW"] = str(WEB)

from msbot.ui.shell import host  # noqa: E402
assert host.build_dir() == WEB and host.available(WEB)
assert host.prepare()
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication([]); app.setQuitOnLastWindowClosed(False)            # the probe ends itself
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui import prompts as P  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_ui import Loop  # noqa: E402


def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()


def js(page, code):
    loop, res = QEventLoop(), {}
    page.runJavaScript(code, 0, lambda v: (res.update(v=v), loop.quit())); loop.exec(); return res.get("v")


def send(shell, cmd, args=None, rid=None):
    msg = {"id": rid, "cmd": cmd, "args": args or {}}
    js(shell.page, "window.__send(%s); 1" % json.dumps(msg))
    wait(150)                                                           # the bridge allows 10 commands per second


def reply(shell, rid):
    r = js(shell.page, "JSON.stringify(window.__replies.filter(function (r) { return r.id === %d; }))" % rid)
    got = json.loads(r or "[]")
    return [x["ok"] for x in got], [x["detail"] for x in got]


def pushes(shell, channel):
    return json.loads(js(shell.page, "JSON.stringify(window.__push.filter(function (x) { return x[0] === %s; })"
                                     ".map(function (x) { return x[1]; }))" % json.dumps(channel)) or "[]")


class FakeSession:
    """What ReactShell reads from its ShellSession in phase "choose_map"."""

    def __init__(self, shell):
        self.shell, self.calls = shell, []

    def chooser_rows(self):
        mon = lambda n, on: {"id": n, "name": n, "picture": None, "checked": on}   # noqa: E731
        return [{"id": "m1", "name": "Map One", "region": "R", "draft": False, "picture": None, "detected": False,
                 "monsters": [mon("Snail", True), mon("Blue Snail", False)]},
                {"id": "m2", "name": "Map Two", "region": "R", "draft": True, "picture": None, "detected": False,
                 "monsters": [mon("Slime", True)]}]

    def last_choice(self):
        return "m2"

    def set_ticks(self, pack_id, names):
        self.calls.append(["ticks", pack_id, list(names)])

    def detect_map(self):
        self.calls.append(["detect"]); self.shell.set_detected("m1")

    def open_choice(self, pack_id):
        self.calls.append(["open", pack_id])

    def change_map(self):
        self.calls.append(["change"])


out = {}


def _watchdog():                                       # a prompt nobody answers must not hang the test run
    print("PROBE_TIMEOUT " + json.dumps(out, default=str), flush=True)
    os._exit(3)


import threading  # noqa: E402
_dog = threading.Timer(150.0, _watchdog); _dog.daemon = True; _dog.start()
out["real_extensions"] = [m for m, _ in host.EXTENSIONS]
# the calibration commands, a fixture extension (any phase) and a module that does not exist; the account / update /
# dashboard modules are not loaded here (no network, no timers of other developers' modules in this probe)
host.EXTENSIONS = (("msbot.ui.calibration_commands", False), ("tests.shell_ext_fixture", False),
                   ("msbot.no_such_extension", False))
shell = host.ReactShell(WEB, lab=False, version="9.9.9")
for _ in range(80):
    if shell.loaded:
        break
    wait(100)
wait(300)
page = shell.page
out["loaded"] = shell.loaded
out["active_presenter_is_react"] = P.active() is shell.presenter
out["first_app"] = pushes(shell, "app")[:1]
out["extensions"] = list(shell.extensions)
out["web_channel"] = page.webChannel() is not None
out["qt_object"] = js(page, "typeof qt")                       # Qt's channel transport exists only with a channel
out["window_open"] = js(page, "String(window.open('about:blank'))")
out["off_the_record"] = shell.profile.isOffTheRecord()
before = page.url().toString()
js(page, "location.href = 'file:///C:/Windows/win.ini'; 1")      # outside the build folder: must be refused
wait(500)
out["url_unchanged"] = page.url().toString() == before
out["refused"] = list(page.refused)
out["loaded_after_refused_navigation"] = shell.loaded

# ---------------------------------------------------------------- extensions in phase "choose_map"
send(shell, "fixt.ping", {}, 40)                                  # ANY_PHASE module: works without a map
send(shell, "calib.state", {}, 41)                                # a map extension: refused without a map
send(shell, "fixt.later", {}, 42)
wait(400)
out["ext_chooser"] = {"ping": reply(shell, 40), "calib": reply(shell, 41)[0], "later": reply(shell, 42)[0]}
out["ext_later_pushes"] = [x["what"] for x in pushes(shell, "fixt")]

# ---------------------------------------------------------------- phase "choose_map"
fake = FakeSession(shell); shell.session = fake
shell.show_chooser("why it opened")
wait(300)
out["chooser_app"] = pushes(shell, "app")[-1]
send(shell, "map.monsters", {"id": "m1", "checked": ["Blue Snail"]}, 1)
send(shell, "map.monsters", {"id": "m1", "checked": ["Dragon"]}, 2)
send(shell, "map.monsters", {"id": "m9", "checked": []}, 3)
send(shell, "map.detect", {}, 4)
send(shell, "map.choose", {"id": "zz"}, 5)
send(shell, "farm.start", {}, 6)                                  # no map open: refused before any handler
send(shell, "input.key", {}, 7)
send(shell, "map.choose", {"id": "m2"}, 8)
wait(300)
out["chooser_replies"] = {str(i): reply(shell, i)[0] for i in range(1, 9)}
out["farm_start_detail"] = reply(shell, 6)[1]
out["session_calls"] = fake.calls
out["rows_after_ticks"] = [[m["id"], m["checked"]] for m in shell.rows[0]["monsters"]]
out["app_after_detect"] = [a["current_map"] for a in pushes(shell, "app")][-1]
out["detected_rows"] = [r["detected"] for r in pushes(shell, "app")[-1]["maps"]]

# ---------------------------------------------------------------- prompts answered in the page
res = {}
QTimer.singleShot(0, lambda: res.update(confirm=P.confirm("Open <b>it</b>?", "Line 1\nLine 2")))
wait(1200)
js(page, "window.__answer = function (p) { return {id: p.id, key: 'maybe'}; }; 1")         # not one of its keys
QTimer.singleShot(0, lambda: res.update(bad_key=P.confirm("Bad key", "x", timeout_s=1.0)))
wait(1800)
js(page, "window.__answer = function (p) { return {id: p.id, key: 'ok', text: 'Hunter'}; }; 1")
QTimer.singleShot(0, lambda: res.update(text=P.text_input("Name", "New name:")))
wait(1200)
js(page, "window.__answer = function (p) { return null; }; 1")                              # never answered
QTimer.singleShot(0, lambda: res.update(unanswered=P.confirm("Wait", "x", timeout_s=0.8)))
wait(1500)
out["prompt_results"] = res
pr = pushes(shell, "prompt")
out["prompt_payload"] = pr[0] if pr else None
out["prompt_closed"] = [c["state"] for c in pushes(shell, "prompt_closed")]
out["presenter_history"] = [h[3] for h in shell.presenter.history]
out["bad_key_reply"] = reply(shell, 1000 + pr[1]["id"])[0] if len(pr) > 1 else None
P.notify("success", "Find my map", "The game shows Map One.")
wait(300)
out["notify"] = pushes(shell, "notify")[-1:]

# ---------------------------------------------------------------- phase "main": a hidden classic controller
d = Path(tempfile.mkdtemp(prefix="msbot_shell_data_"))
st = ConfigStore(d); st.save_profile(S.profile())
classic = MainWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
shell.attach(classic, "Map: Map Two (R)", "m2", "MS Farm Bot - Map Two")
wait(300)
# the farm start is refused while an extension's screen is open (the fixture's generic check; no farm ever starts
# here: an accepted farm.start would reach the real start gates and the key-release guard)
send(shell, "fixt.block", {"on": True}, 50)
send(shell, "farm.start", {}, 51)
out["farm_blocked"] = {"reply": reply(shell, 51), "shell": shell.farm_blocked(),
                       "facade": shell.map.app.blocked(), "facade_start": shell.map.app.start()}
send(shell, "fixt.block", {"on": False}, 52)
out["farm_unblocked"] = shell.farm_blocked()
send(shell, "fixt.ping", {}, 53)
out["ext_main_ping"] = reply(shell, 53)[1]
out["main_app"] = pushes(shell, "app")[-1]
out["classic_hidden"] = not classic.isVisible()
js(page, "window.__answer = function (p) { return {id: p.id, key: p.buttons[0].key}; }; 1")   # OK on messages
send(shell, "ui.open_dialog", {"name": "startup_checks"}, 20)    # no picture yet: an "info" prompt in the page
wait(800)
out["startup_checks_prompt"] = [[p["kind"], p["title"]] for p in pushes(shell, "prompt")][-1:]
send(shell, "map.choose", {"id": "m1"}, 21)                       # a map is open: the chooser commands are refused
send(shell, "map.monsters", {"id": "m1", "checked": []}, 22)
out["main_replies"] = {"20": reply(shell, 20)[0], "21": reply(shell, 21)[0], "22": reply(shell, 22)[0]}
classic.start()                                                   # watch only (synthetic source): status flows
t = time.time()
while classic.worker.latest() is None and time.time() - t < 5:
    wait(50)
wait(1500)
out["status_pushes"] = js(page, "window.__got.length")
out["map_messages"] = js(page, "window.__maps.length")
out["pages"] = js(page, "window.__pages.length ? window.__pages[window.__pages.length-1] : ''")
svc = shell.service
out["subscribed"] = len(shell.tokens)
out["timer_running"] = shell.timer.isActive()

# Change map: the session detaches the shell before the controller closes (ShellSession._closing)
shell.detach()
wait(300)
out["after_detach"] = {"service_closed": svc.closed, "tokens": len(shell.tokens), "timer": shell.timer.isActive(),
                       "map": shell.map is None}
send(shell, "farm.stop", {}, 30)
out["after_detach_reply"] = reply(shell, 30)
classic.close(); classic.deleteLater(); wait(200)
out["first_classic_stopped"] = classic.worker is None or not classic.worker.running

# a second map, then closing the shell = closing the application
classic2 = MainWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
shell.show_chooser(None)
shell.attach(classic2, "Map: Map One (R)", "m1", "MS Farm Bot - Map One")
classic2.start()
t = time.time()
while classic2.worker.latest() is None and time.time() - t < 5:
    wait(50)
wait(500)
svc2 = shell.service
running_before = classic2.worker is not None and classic2.worker.running
shell.close(); wait(500)
out["close"] = {"running_before": running_before,
                "capture_stopped": classic2.worker is None or not classic2.worker.running,
                "service_closed": svc2.closed, "presenter_closed": shell.presenter.closed,
                "active_presenter_is_react": P.active() is shell.presenter, "timer": shell.timer.isActive()}
late = shell.presenter.present(P.Prompt("confirm", "After close", "x", P.YES_NO, "no", timeout_s=0.3))
out["after_close_prompt"] = late.state                           # (P.confirm would now be a Qt box: not called)
tick = sorted(shell.tick_ms)
out["tick_ms_p95"] = tick[int(len(tick) * 0.95) - 1] if tick else None
classic2.deleteLater(); wait(100)
shutil.rmtree(d, True); shutil.rmtree(WEB, True)
_dog.cancel()
print("PROBE " + json.dumps(out))
