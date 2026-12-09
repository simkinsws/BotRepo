"""Subprocess probe for tests/test_react_shell.py: the React shell host (msbot/ui/shell/host.py) with a tiny fixture
page in place of the React build. Qt WebEngine must be imported before the QApplication, so it runs in its own
process. Offscreen platform, synthetic scene; no game, no input, no real web build. Prints one JSON line "PROBE {...}".

The page records every push (window.__msbotPush), status snapshot, page data and command reply, and answers each
prompt with what window.__answer(prompt) returns (null: no answer). It also holds a file input and a full-page button
whose click (a Qt mouse event on the view: a real user activation, never OS input) tries the file input or one File
System Access picker (Keyboard Mapping C-7: no chooser or picker gives the page a file, nothing opens). M5: the page
tries to read files outside its folder (a stand-in data folder, Windows, through a junction inside its folder) and a
remote URL, and loads its own files and a data: URL."""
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
PAGE = r"""<!doctype html><html><body>
<input type="file" id="f" style="position:fixed;left:0;top:0;width:8px;height:8px">
<button id="go" style="position:fixed;left:0;top:0;width:100%;height:100%;opacity:0.01;border:0"></button>
<script>
window.__files = []; window.__next = null;
(function () {
  var f = document.getElementById('f');
  f.addEventListener('change', function () { window.__files.push(['change', f.files.length]); });
  f.addEventListener('cancel', function () { window.__files.push(['cancel', f.files.length]); });
  function picker(name) {
    if (typeof window[name] !== 'function') { window.__files.push([name, 'missing']); return; }
    window[name]().then(function (h) { window.__files.push([name, 'resolved']); },
                        function (e) { window.__files.push([name, 'rejected', e && e.name]); });
  }
  document.getElementById('go').addEventListener('click', function () {
    var n = window.__next;
    window.__files.push(['click', n, !!(navigator.userActivation && navigator.userActivation.isActive)]);
    if (n === 'input') { f.click(); } else if (n) { picker(n); }
  });
})();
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
# the calibration commands, the account commands on a FAKE service (never the account server), a fixture extension
# (any phase) and a module that does not exist; the update / dashboard modules are not loaded here
from tests.shell_ext_fixture import install_fake_account  # noqa: E402
acct = install_fake_account()
host.EXTENSIONS = (("msbot.ui.calibration_commands", False), ("msbot.account.commands", True),
                   ("tests.shell_ext_fixture", False), ("msbot.ui.keys_commands", False),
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

# ------------------------------------------- M5: the page loads only its own folder's files and data: URLs
from PySide6.QtCore import QUrl  # noqa: E402
PNG = bytes.fromhex("89504e470d0a1a0a0000000d494844520000000100000001080600000"
                    "01f15c4890000000d49444154789c6360f8cfc0000003010100c9fe92ef0000000049454e44ae426082")
DATA = Path(tempfile.mkdtemp(prefix="msbot_shell_data_folder_"))           # stands in for the user's data folder
(DATA / "settings.json").write_text('{"secret": 42}', encoding="utf-8"); (DATA / "pic.png").write_bytes(PNG)
(WEB / "own.json").write_text('{"own": 1}', encoding="utf-8"); (WEB / "own.png").write_bytes(PNG)
link = False
try:                                                                       # a junction inside the folder, to outside
    import _winapi
    _winapi.CreateJunction(str(DATA), str(WEB / "link")); link = True
except (ImportError, AttributeError, OSError):
    pass
out_url = QUrl.fromLocalFile(str(DATA)).toString()
js(page, """window.__m5 = {}; (function () {
  function f(k, u) { fetch(u).then(function (r) { return r.text(); }).then(function (t) { window.__m5[k] = 'read ' + t; },
                                    function (e) { window.__m5[k] = 'refused'; }); }
  function im(k, u) { var i = new Image(); i.onload = function () { window.__m5[k] = 'loaded ' + i.naturalWidth; };
                      i.onerror = function () { window.__m5[k] = 'refused'; }; i.src = u; }
  f('fetch_data_folder', %(o)s + '/settings.json'); im('img_data_folder', %(o)s + '/pic.png');
  f('fetch_windows', 'file:///C:/Windows/win.ini'); f('fetch_remote', 'http://127.0.0.1:9/x');
  if (%(l)s) { f('fetch_through_link', './link/settings.json'); }
  f('fetch_own', './own.json'); im('img_own', './own.png');
  im('img_data_url', 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNg+M/AAAADAQEAyf6S7wAAAABJRU5ErkJggg==');
})(); 1""" % {"o": json.dumps(out_url), "l": "true" if link else "false"})
wait(2500)
web_url = QUrl.fromLocalFile(str(WEB)).toString()
out["m5"] = {"page": json.loads(js(page, "JSON.stringify(window.__m5)") or "{}"), "link": link,
             "blocked": sorted(u.replace(out_url, "<data folder>").replace(web_url, "<page folder>")
                               for u in shell.interceptor.blocked)}
if link:
    os.rmdir(WEB / "link")                                                 # the junction only (never its target)
shutil.rmtree(DATA, True)

# ------------------------------------------- no chooser or picker gives the page a file (Keyboard Mapping C-7)
from PySide6.QtCore import SIGNAL, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
shell.show(); wait(300)                                            # the customer window is on screen (offscreen)
target = shell.view.focusProxy()
shown = lambda: len([w for w in app.topLevelWidgets() if w.isVisible()])   # noqa: E731
n_shown, opened, modal = shown(), [], []
for what in ("input", "showOpenFilePicker", "showSaveFilePicker", "showDirectoryPicker"):
    js(page, "window.__next = %s; 1" % json.dumps(what))
    QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target.rect().center())
    wait(600)
    opened.append(shown() - n_shown); modal.append(app.activeModalWidget() is not None)
js(page, "window.__next = null; document.getElementById('f').click(); 1")   # from a script
wait(400)
out["file_pickers"] = {"log": json.loads(js(page, "JSON.stringify(window.__files)") or "[]"),
                       "files": js(page, "document.getElementById('f').files.length"),
                       "requests": list(page.file_requests), "opened": opened, "modal": modal,
                       "fsa_connected": page.receivers(
                           SIGNAL("fileSystemAccessRequested(QWebEngineFileSystemAccessRequest)"))}

# ---------------------------------------------------------------- phase "account": extensions before a map
send(shell, "fixt.ping", {}, 40)                                  # ANY_PHASE module: works without a map
send(shell, "calib.state", {}, 41)                                # a map extension: refused without a map
send(shell, "fixt.later", {}, 42)
send(shell, "account.state", {}, 43)                              # the account's commands work in this phase
wait(400)
out["ext_chooser"] = {"ping": reply(shell, 40), "calib": reply(shell, 41)[0], "later": reply(shell, 42)[0],
                      "account": reply(shell, 43)[0]}
out["ext_later_pushes"] = [x["what"] for x in pushes(shell, "fixt")]
out["account_pushes"] = [x["state"] for x in pushes(shell, "account")][-1:]

# the map session starts only once the account allows a new session
fake = FakeSession(shell); shell.session = fake
started = []
shell.when_entitled(lambda: (started.append(shell.phase), shell.show_chooser("why it opened")))
wait(1300)                                                         # the account ticks every second
out["account_phase"] = {"phase": shell.phase, "started": list(started), "app": pushes(shell, "app")[-1]["phase"],
                        "farm": shell.farm_blocked()}
acct.set("trial", (True, "trial active"))
for _ in range(30):
    if shell.phase == "choose_map":
        break
    wait(100)
wait(200)

# ---------------------------------------------------------------- phase "choose_map"
out["after_sign_in"] = {"started": started, "phase": shell.phase}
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
# M3: the farm panel's own start chain asks the same veto (what the deferred S1 start after the R-B8 wait calls); its
# refusal is the panel's warning, answered in the page; nothing is built
n_prompts = len(pushes(shell, "prompt"))
js(page, "window.__answer = function (p) { return {id: p.id, key: p.buttons[0].key}; }; 1")      # OK on the warning
classic.farm.start_farm()
wait(600)
js(page, "window.__answer = function (p) { return null; }; 1")                              # as before this step
out["farm_blocked_panel"] = {"same_veto": classic.farm.start_blocked == shell.farm_blocked,
                             "loop": classic.farm.loop is None, "guard": classic.farm.guard is None,
                             "warnings": [[p["kind"], p["text"]] for p in pushes(shell, "prompt")[n_prompts:]]}
send(shell, "fixt.block", {"on": False}, 52)
out["farm_unblocked"] = shell.farm_blocked()
send(shell, "fixt.ping", {}, 53)
out["ext_main_ping"] = reply(shell, 53)[1]

# the account: a running farm the account no longer allows gets the normal stop ONCE; signing out returns to
# "account" (no farm runs here: the stop is the facade's normal stop, recorded)
stops = []
_stop = shell.map.app.stop
shell.map.app.stop = lambda reason="stopped by user (STOP FARM)": (stops.append(reason), _stop(reason=reason))
acct.running = (False, "trial expired")
shell.gate.tick(True); shell.gate.tick(True)
out["running_stop"] = list(stops)
shell.gate.tick(False); acct.running = (True, "trial active")
acct.set("signed_out", (False, "signed out"))
for _ in range(30):
    if shell.phase == "account":
        break
    wait(100)
send(shell, "farm.start", {}, 54)
# while "account" shows, the open map's commands are refused (calibration, Connect, settings, Change map, even
# read-only ones); the account's own commands work
for rid, cmd, args in ((55, "settings.set", {}), (56, "capture.connect", {}), (57, "map.change", {}),
                       (58, "calib.state", {}), (59, "logs.history", {}), (60, "account.state", {})):
    send(shell, cmd, args, rid)
out["signed_out"] = {"phase": shell.phase, "app": pushes(shell, "app")[-1]["phase"], "stops": list(stops),
                     "farm_start": reply(shell, 54), "map_kept": shell.map is not None,
                     "refused": {str(i): reply(shell, i) for i in range(55, 61)}}
acct.set("trial", (True, "trial active"))
for _ in range(30):
    if shell.phase == "main":
        break
    wait(100)
send(shell, "logs.history", {}, 61)                                # back: the map's commands reach it again
out["signed_in_again"] = {"phase": shell.phase, "farm": shell.farm_blocked(), "logs": reply(shell, 61)[0]}
# a terminal account state with no farm running (trial expired): back to "account", the map's commands refused
acct.set("expired", (False, "trial expired"))
for _ in range(30):
    if shell.phase == "account":
        break
    wait(100)
send(shell, "logs.history", {}, 62)
out["expired_idle"] = {"phase": shell.phase, "logs": reply(shell, 62), "farm": shell.farm_blocked(),
                       "stops": len(stops)}
acct.set("trial", (True, "trial active"))
for _ in range(30):
    if shell.phase == "main":
        break
    wait(100)
out["expired_then_allowed"] = shell.phase
shell.map.app.stop = _stop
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

# the keys import (C-7): the bot's current picture, held in RAM; its display copy on "keys_import"
keys = shell.extension_by_prefix.get("keys")


def keys_pushes():
    return [[p["kind"], p.get("source"), p.get("reason"), p.get("width"), p.get("height"),
             str(p.get("image", ""))[:22]] for p in pushes(shell, "keys_import")]


send(shell, "keys.capture", {"x": 1}, 70)
send(shell, "keys.capture", {}, 71)
wait(300)
out["keys_capture"] = {"replies": [reply(shell, 70), reply(shell, 71)], "pushes": keys_pushes(),
                       "held": keys is not None and keys.picture is not None, "farm": shell.farm_blocked(),
                       "window_is_shell": shell.ctx.window is shell}

# Change map: the session detaches the shell before the controller closes (ShellSession._closing)
shell.detach()
wait(300)
out["after_detach"] = {"service_closed": svc.closed, "tokens": len(shell.tokens), "timer": shell.timer.isActive(),
                       "map": shell.map is None}
out["keys_after_detach"] = {"held": keys is not None and keys.picture is not None, "pushes": keys_pushes()}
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
send(shell, "keys.capture", {}, 72)
wait(300)
held_before_close = keys is not None and keys.picture is not None
shell.close(); wait(500)
out["keys_close"] = {"reply": reply(shell, 72), "held_before": held_before_close,
                     "held_after": keys is not None and keys.picture is not None}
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
