"""The React shell host (msbot/ui/shell/host.py) and its map session (msbot/ui/shell/session.py), V1 React UI
2026-12-07 - OFFLINE: helpers in process, the session with a fake shell, and the Qt WebEngine window in a subprocess
probe (tests/react_shell_probe.py: offscreen, a fixture page instead of the React build, a synthetic scene). No game,
no input, no real web build, no GPU dependency."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from msbot import release  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui import prompts as P  # noqa: E402
from msbot.ui.shell import host as H  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------------------------------------ host helpers
class TestHostHelpers(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)

    def test_the_build_folder_in_development_and_release(self):
        self.assertEqual(H.build_dir({}), release.resource_path(release.WEB_UI))
        self.assertEqual(H.build_dir({H.ENV: str(self.t)}), self.t)            # development: another build folder
        self.assertEqual(H.build_dir({H.ENV: "  "}), release.resource_path(release.WEB_UI))
        self.assertEqual(H.build_dir({H.ENV: str(self.t), "MSBOT_RELEASE": "1"}),   # release: the bundled one only
                         release.resource_path(release.WEB_UI))
        self.assertEqual(release.WEB_UI, "msbot/ui/web")
        self.assertIn(release.WEB_UI, release.BUNDLED_RESOURCES)

    def test_available_needs_the_index(self):
        self.assertFalse(H.available(None)); self.assertFalse(H.available(self.t))
        (self.t / "index.html").write_text("x", encoding="utf-8")
        self.assertTrue(H.available(self.t)); self.assertTrue(H.available(str(self.t)))

    def test_navigation_stays_inside_the_build_folder(self):
        root = self.t / "web"
        self.assertTrue(H.allowed(str(root / "index.html"), root))
        self.assertTrue(H.allowed(str(root / "assets" / "a.js"), root))
        self.assertTrue(H.allowed(str(root), root))
        for bad in (None, "", str(self.t / "web2" / "index.html"), str(root / ".." / "x.html"),
                    r"C:\Windows\win.ini", str(self.t)):
            self.assertFalse(H.allowed(bad, root), bad)

    def test_what_the_page_may_load(self):
        """M5: its own folder's files and data: URLs; any other local file or scheme is blocked; a junction inside the
        folder that points outside is outside (links resolved); a path that cannot be resolved is refused."""
        root = self.t / "web"; (root / "onboarding").mkdir(parents=True)
        (root / "onboarding" / "feet_ok.png").write_bytes(b"x")
        self.assertTrue(H.may_load("file", str(root / "onboarding" / "feet_ok.png"), root))
        self.assertTrue(H.may_load("file", str(root / "assets" / "index.js"), root))
        self.assertTrue(H.may_load("data", None, root)); self.assertTrue(H.may_load("DATA", None, root))
        for scheme, path in (("file", str(self.t / "settings.json")), ("file", r"C:\Windows\win.ini"),
                             ("file", str(root / ".." / "x.json")), ("file", None), ("file", "a\0b"),
                             ("http", None), ("https", None), ("ws", None), ("wss", None), ("blob", None),
                             ("qrc", None), ("ftp", None), ("", None), (None, None),
                             ("http", str(root / "index.html"))):
            self.assertFalse(H.may_load(scheme, path, root), (scheme, path))
        try:
            import _winapi
            outside = self.t / "data"; outside.mkdir(); (outside / "settings.json").write_text("{}")
            _winapi.CreateJunction(str(outside), str(root / "link"))
        except (ImportError, AttributeError, OSError) as e:
            self.skipTest(f"no junction here: {e}")
        self.addCleanup(os.rmdir, root / "link")                       # the junction only (never its target)
        self.assertFalse(H.allowed(str(root / "link" / "settings.json"), root))
        self.assertFalse(H.may_load("file", str(root / "link" / "settings.json"), root))
        self.assertTrue(H.allowed(str(root / "onboarding" / "feet_ok.png"), root))

    def _no_filesystem(self):
        """Every filesystem entry point realpath uses (and stat / lstat) records its call and fails: (calls, stack)."""
        import ntpath
        from contextlib import ExitStack
        calls, stack = [], ExitStack()

        def rec(name):
            def f(*a, **k):
                calls.append(name); raise OSError("no filesystem access in this test")
            return f
        stack.enter_context(mock.patch("os.path.realpath", rec("realpath")))
        stack.enter_context(mock.patch("os.stat", rec("stat"))); stack.enter_context(mock.patch("os.lstat", rec("lstat")))
        for name in ("_getfinalpathname", "_getfinalpathname_nonstrict", "_nt_readlink", "_findfirstfile"):
            if hasattr(ntpath, name):
                stack.enter_context(mock.patch.object(ntpath, name, rec(name)))
        return calls, stack

    def test_unc_device_and_other_drive_paths_are_refused_without_filesystem_access(self):
        """Review S-m1: a UNC path (file://host/share/x), a device / namespace path (file://./pipe/x's pipe, \\\\?\\UNC\\...,
        //?/C:/..., \\\\.\\pipe\\...) and a path on another drive letter are refused LEXICALLY, before any filesystem call
        on the page-supplied path (no SMB connection, no pipe opened on the UI thread). Proven by recording realpath,
        its internal filesystem calls, stat and lstat: none is called (abspath is GetFullPathName: lexical). With the
        guard's BuildRoot (resolved once, S-n1) and with a plain folder (its lexical drive is read first)."""
        from PySide6.QtCore import QUrl
        root = self.t / "web"; (root / "assets").mkdir(parents=True); (root / "index.html").write_text("x")
        build = H.BuildRoot(root)                                              # as the guard: before any request
        drive = os.path.splitdrive(os.path.abspath(root))[0]
        other = next(f"{c}:" for c in "ZYXWVU" if f"{c}:".lower() != drive.lower())

        def local(url):                                                        # what the interceptor hands over
            u = QUrl(url); self.assertTrue(u.isLocalFile(), url); return u.toLocalFile()
        self.assertEqual(local("file://host/share/x"), "//host/share/x")
        self.assertEqual(local("file:////./pipe/x"), "//./pipe/x")
        bad = [local("file://host/share/x"), local("file:////host/share/x"), local("file://localhost/C:/x"),
               local("file:////./pipe/x"), "//./pipe/x", "\\\\.\\pipe\\x",                  # file://./pipe/x's pipe
               "\\\\?\\UNC\\host\\share\\x", "//?/UNC/host/share/x", "\\\\?\\" + str(root / "index.html"),
               "//?/" + str(root / "index.html"), local("file:///%5C%5Chost/share/x"), "/\\host/share/x",
               other + "\\web\\index.html", local(f"file:///{other}/web/index.html"), other + "x"]
        calls, stack = self._no_filesystem()
        with stack:
            for path in bad:
                for r in (build, root, str(root)):
                    self.assertFalse(H.allowed(path, r), (path, r))
                    self.assertFalse(H.may_load("file", path, r), (path, r))
        self.assertEqual(calls, [])
        # Qt marks file://./pipe/x itself invalid and hands over "/pipe/x": a plain path on the current drive, outside
        # the folder - refused by the unchanged containment check (local disk only, no pipe)
        self.assertEqual(local("file://./pipe/x"), "/pipe/x")
        self.assertFalse(H.may_load("file", local("file://./pipe/x"), build))
        self.assertTrue(H.may_load("file", str(root / "index.html"), build))  # the folder's own files still load
        self.assertTrue(H.may_load("file", local(QUrl.fromLocalFile(str(root / "assets" / "a.js")).toString()), build))

    def test_the_build_folder_is_resolved_once(self):
        """Review S-n1: the guard's BuildRoot resolves the folder once; a request then resolves only its own path. A
        folder that is a UNC / device path or cannot be resolved allows nothing (fails closed)."""
        root = self.t / "web"; root.mkdir()
        build = H.BuildRoot(root)
        self.assertEqual(build.path, os.path.normcase(os.path.realpath(root)))
        with mock.patch("os.path.realpath", wraps=os.path.realpath) as rp:
            self.assertTrue(H.allowed(str(root / "index.html"), build))
            self.assertEqual(rp.call_count, 1)                                 # the request's path only
            self.assertTrue(H.allowed(str(root / "index.html"), root))
            self.assertEqual(rp.call_count, 3)                                 # a plain folder: resolved on the call
        for bad_root in ("//host/share/web", "\\\\?\\" + str(root), "//./pipe/web", None):
            b = H.BuildRoot(bad_root)
            self.assertIsNone(b.path, bad_root)
            self.assertFalse(H.allowed(str(root / "index.html"), b), bad_root)
            self.assertFalse(H.allowed(str(root / "index.html"), bad_root), bad_root)

    def test_script_text_is_ascii_json(self):
        payload = {"title": "Snail \u00e9 </script> \"x\"", "n": [1, None, True]}
        for js in (H.push_js("app", payload), H.deliver_js("prompt", payload), H.js_call("__msbotReply", payload)):
            self.assertTrue(js.isascii(), js)
        js = H.push_js("app", payload)
        args = js[js.index("__msbotPush(") + len("__msbotPush("):-1]
        self.assertEqual(json.loads("[" + args + "]"), ["app", payload])
        d = H.deliver_js("prompt", {"id": 3})
        self.assertIn("return true", d); self.assertIn("return false", d)          # true only when the page took it
        self.assertTrue(H.js_call("__msbotReply", {}).startswith("window.__msbotReply&&window.__msbotReply("))
        self.assertEqual(H.to_js('{"a":1}'), 'window.__msbotSnapshot&&window.__msbotSnapshot({"a":1})')

    def test_the_extension_context(self):
        sent = []
        shell = SimpleNamespace(map=None, push=lambda c, p: sent.append((c, p)))
        ctx = H.ExtensionContext(shell)
        self.assertIsNone(ctx.controller); self.assertIs(ctx.prompts, P)
        self.assertIs(ctx.window, shell)                                      # a dialog's owner (none opens one now)
        shell.map = SimpleNamespace(classic="controller")
        self.assertEqual(ctx.controller, "controller")                        # read on every call (Change map)
        ctx.push("calib", {"step": 1})
        self.assertEqual(sent, [("calib", {"step": 1})])
        for bad in H.RESERVED + ("", None, 3):
            with self.assertRaises(ValueError):
                ctx.push(bad, {})
        self.assertEqual(len(sent), 1)

    def test_the_extension_list(self):
        self.assertEqual(H.EXTENSIONS, (("msbot.ui.calibration_commands", False), ("msbot.account.commands", True),
                                        ("msbot.ui.update_commands", True), ("msbot.ui.dashboard_commands", False),
                                        ("msbot.ui.onboarding_commands", True), ("msbot.ui.keys_commands", False),
                                        ("msbot.ui.combat_commands", False), ("msbot.ui.patrol_area_commands", False)))

    def test_later_in_both_forms_and_a_failing_call_is_contained(self):
        calls, ran = [], []
        ctx = H.ExtensionContext(SimpleNamespace(map=None, later=lambda ms, fn: calls.append((ms, fn))))
        ctx.later(lambda: ran.append("a")); ctx.later(50, lambda: ran.append("b")); ctx.later(0, lambda: 1 / 0)
        self.assertEqual([ms for ms, _ in calls], [0, 50, 0])
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            for _, fn in calls:
                fn()                                                           # the 1/0 is logged, not raised
        self.assertEqual(ran, ["a", "b"])
        for bad in ((None,), (-1, lambda: 0), (True, lambda: 0), ("5", lambda: 0), (5, None)):
            with self.assertRaises(ValueError):
                ctx.later(*bad)
        self.assertEqual(len(calls), 3)

    def test_the_farm_start_block(self):
        c, old = object(), object()
        screens = SimpleNamespace(calib=None, wizard=None)                     # as calibration_commands.Screens
        self.assertIsNone(H.farm_block_reason([], c))
        self.assertIsNone(H.farm_block_reason([screens], c))
        screens.calib = SimpleNamespace(controller=old)                        # left over from another map
        self.assertIsNone(H.farm_block_reason([screens], c))
        screens.calib = SimpleNamespace(controller=c)
        self.assertEqual(H.farm_block_reason([screens], c), "close calibration first")
        screens.calib, screens.wizard = None, SimpleNamespace(controller=c)
        self.assertEqual(H.farm_block_reason([screens], c), "close the Monster Wizard first")
        own = SimpleNamespace(farm_start_blocked=lambda: None, calib=SimpleNamespace(controller=c))
        self.assertIsNone(H.farm_block_reason([own], c))                       # its own check decides
        own.farm_start_blocked = lambda: "sign in first"
        self.assertEqual(H.farm_block_reason([own, screens], c), "sign in first")

        def boom():
            raise RuntimeError("x")
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            self.assertEqual(H.farm_block_reason([SimpleNamespace(farm_start_blocked=boom)], c),
                             "the start check failed")

    def test_the_facade_start_is_refused_while_blocked(self):
        from msbot.ui.shell.facade import AppFacade
        started, deferred = [], []
        worker = SimpleNamespace(running=False, latest=lambda: "frame")
        c = SimpleNamespace(worker=worker, farm=SimpleNamespace(start_farm=lambda: started.append(1)),
                            start=lambda: setattr(worker, "running", True))
        a = AppFacade(c, later=lambda ms, fn: deferred.append(fn))
        a.start_blocked = lambda: "close calibration first"
        with self.assertLogs("msbot.ui", "WARNING"):
            self.assertFalse(a.start())
        self.assertFalse(worker.running); self.assertEqual((started, deferred), ([], []))   # nothing happened
        a.start_blocked = lambda: None
        self.assertTrue(a.start()); self.assertTrue(worker.running); self.assertEqual(len(deferred), 1)
        a.start_blocked = lambda: "close the Monster Wizard first"                  # opened while it waited
        with self.assertLogs("msbot.ui", "WARNING"):
            deferred.pop()()
        self.assertEqual(started, [])
        a.start_blocked = None
        self.assertTrue(a.start()); self.assertEqual(started, [1])                  # connected: the farm start

        def boom():
            raise RuntimeError("x")
        a.start_blocked = boom                                                      # fails closed
        with self.assertLogs("msbot.ui", "ERROR"):
            self.assertEqual(a.blocked(), "the start check failed")

    def test_web_engine_only_on_first_use_and_the_page_heap_cap(self):
        env = {k: v for k, v in os.environ.items() if k not in (H.ENV, "QTWEBENGINE_CHROMIUM_FLAGS")}
        code = ("import sys, os; import msbot.modern_app, msbot.ui.shell.host as h, msbot.ui.react_preview; "
                "a = any(m.startswith('PySide6.QtWebEngine') for m in sys.modules); h.prepare(); "
                "print(a, any(m.startswith('PySide6.QtWebEngine') for m in sys.modules), "
                "os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS'))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.stdout.strip().splitlines()[-1], f"False True --js-flags=--max-old-space-size={H.JS_HEAP_MB}",
                         r.stderr[-2000:])

    def test_the_preview_module_is_a_shim_of_the_shell(self):
        from msbot.ui import react_preview as RP
        self.assertIs(RP.prepare, H.prepare); self.assertIs(RP.build_dir, H.build_dir); self.assertIs(RP.to_js, H.to_js)
        self.assertEqual(RP.ENV, H.ENV); self.assertEqual(RP.JS_HEAP_MB, H.JS_HEAP_MB)
        self.assertEqual(RP.parse_log("18:38:27 WARNING msbot.farm: HP 38% - close"),
                         ["18:38:27", "WARNING", "HP 38% - close"])


# ------------------------------------------------------------------------------------------ the map session
class FakeShell:
    def __init__(self):
        self.calls, self.phase, self.session = [], "choose_map", None

    def show_chooser(self, note=None):
        self.calls.append(("chooser", note))

    def set_detected(self, pack_id):
        self.calls.append(("detected", pack_id))

    def attach(self, w, text, current, title):
        self.phase = "main"; self.calls.append(("attach", w, text, current, title))

    def detach(self):
        self.calls.append(("detach",))


class FakeWindow:
    def __init__(self, store, log=None):
        self.store, self.log, self.title, self.shown = store, log if log is not None else [], None, False
        self.profile = SimpleNamespace(name="p")

    def setWindowTitle(self, t):
        self.title = t

    def show(self):
        self.shown = True

    def stop(self):
        self.log.append("stop")

    def close(self):
        self.log.append("close")

    def deleteLater(self):
        pass


def pack(pid, name, region="R", draft=False, preview=None):
    return SimpleNamespace(id=pid, name=name, shown_name=name + (" (draft)" if draft else ""), region=region,
                           draft=draft, preview=preview, label=f"{name} [{pid}]")


ROWS = {"m1": [("Snail", "Snail", np.zeros((8, 8, 3), np.uint8), True), ("Blue Snail", "Blue Snail", None, False)],
        "m2": [("Slime", "Slime", None, False)]}


class TestShellSession(unittest.TestCase):
    def setUp(self):
        app()
        from msbot.ui.shell.session import ShellSession
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.store = ConfigStore(self.t)
        self.store.save_app({"active_profile": "m2"})
        self.packs = [pack("m1", "Map One", preview=np.full((40, 60, 3), 90, np.uint8)), pack("m2", "Map Two", draft=True)]
        self.shell, self.wlog, self.frame, self.shown = FakeShell(), [], np.zeros((4, 4, 3), np.uint8), None
        self.s = ShellSession(self.shell, self.store, self.packs, grab=lambda: self.frame,
                              window_factory=lambda st: FakeWindow(st, self.wlog))
        self.built = []
        profile = SimpleNamespace(templates={"character_left": 1})
        for target, kw in (("msbot.ui.map_chooser.monster_rows", dict(side_effect=lambda st, p: ROWS[p.id])),
                           ("msbot.maplib.recognised", dict(side_effect=lambda f, packs: self.shown)),
                           ("msbot.maplib.build_profile",
                            dict(side_effect=lambda *a, **k: (self.built.append((a, k)), self.profile)[1])),
                           ("msbot.maplib.lab_mode", dict(return_value=False))):
            p = mock.patch(target, **kw); p.start(); self.addCleanup(p.stop)
        self.profile = profile
        self.prompts = []
        for name, value in (("info", None), ("confirm", True), ("notify", None)):
            p = mock.patch.object(P, name, side_effect=lambda *a, _n=name, _v=value, **k: (self.prompts.append((_n,) + a),
                                                                                           _v)[1])
            p.start(); self.addCleanup(p.stop)

    def test_the_session_registers_with_its_shell(self):
        self.assertIs(self.shell.session, self.s)

    def test_rows_carry_picture_detection_and_the_monsters_to_hunt(self):
        self.shown = self.packs[1]
        rows = self.s.chooser_rows()
        self.assertEqual([(r["id"], r["name"], r["region"], r["draft"], r["detected"]) for r in rows],
                         [("m1", "Map One", "R", False, False), ("m2", "Map Two (draft)", "R", True, True)])
        self.assertTrue(rows[0]["picture"].startswith("data:image/png;base64,")); self.assertIsNone(rows[1]["picture"])
        self.assertEqual([(m["id"], m["name"], m["checked"]) for m in rows[0]["monsters"]],
                         [("Snail", "Snail", True), ("Blue Snail", "Blue Snail", False)])
        self.assertTrue(rows[0]["monsters"][0]["picture"].startswith("data:image/png;base64,"))
        self.assertIsNone(rows[0]["monsters"][1]["picture"])
        json.dumps(rows)                                                        # JSON-safe as sent to the page
        self.assertEqual(self.s.last_choice(), "m2")

    def test_ticks_from_the_page_until_the_chooser_opens_again(self):
        self.s.set_ticks("m1", ["Blue Snail"])
        self.assertEqual([m["checked"] for m in self.s.monsters(self.packs[0])], [False, True])
        self.assertTrue(self.s.choose("why"))
        self.assertEqual(self.shell.calls[-1], ("chooser", "why"))
        self.assertEqual([m["checked"] for m in self.s.monsters(self.packs[0])], [True, False])   # the saved choice

    def test_opening_needs_a_ticked_monster(self):
        self.s.set_ticks("m1", [])
        self.assertFalse(self.s.open_choice("m1"))
        self.assertEqual(self.prompts, [("info", "VORQETIX", "Tick at least one monster to hunt.")])
        self.assertEqual(self.built, []); self.assertIsNone(self.s.window)
        self.assertFalse(self.s.open_choice("nope"))

    def test_another_map_in_the_game_is_asked_and_no_means_nothing_opens(self):
        self.shown = self.packs[1]
        with mock.patch.object(P, "confirm", side_effect=lambda *a, **k: (self.prompts.append(("confirm",) + a), False)[1]):
            self.assertFalse(self.s.open_choice("m1"))
        self.assertEqual(self.prompts[-1][1:], ("VORQETIX", "The game shows Map Two, but you chose Map One.\n\n"
                                                             "Open the bot with Map One anyway?"))
        self.assertNotIn("<", self.prompts[-1][2])                            # plain text, no HTML
        self.assertEqual(self.built, []); self.assertIsNone(self.s.window)
        self.assertFalse(self.s._opening)

    def test_opening_builds_the_profile_with_the_ticked_monsters_and_attaches_hidden(self):
        self.shown = self.packs[1]
        self.s.set_ticks("m1", ["Blue Snail", "Snail"])
        self.assertTrue(self.s.open_choice("m1"))
        (args, kw), = self.built
        self.assertEqual(args[1].id, "m1"); self.assertEqual(kw["enabled"], {"Snail", "Blue Snail"})
        self.assertEqual(self.store.load_app()["active_profile"], "m1")
        _, w, text, current, title = self.shell.calls[-1]
        self.assertEqual((text, current, title), ("Map: Map One (R)", "m1", "VORQETIX - Map One"))
        self.assertIs(w, self.s.window); self.assertFalse(w.shown)            # the controller is never shown
        self.assertEqual(w.title, title)
        self.assertEqual([p[0] for p in self.prompts], ["confirm"])           # character set up: no notice
        self.assertFalse(self.s.open_choice("m2"))                            # a map is open: nothing more opens

    def test_a_character_that_is_not_set_up_is_told_after_opening(self):
        self.profile = SimpleNamespace(templates={})
        self.frame = None                                                     # no game picture: no map question
        self.s.set_ticks("m2", ["Slime"])                                     # its saved choice has none ticked
        with mock.patch("msbot.maplib.lab_mode", return_value=True):
            self.assertTrue(self.s.open_choice("m2"))
        self.assertEqual(self.prompts[-1][0], "info"); self.assertIn("not set up yet", self.prompts[-1][2])
        self.assertEqual(self.shell.calls[-1][4], "[COSMIC LAB] VORQETIX - Map Two (draft)")
        self.assertTrue(self.shell.calls[-1][2].startswith("Map: Map Two (R)"))

    def test_find_my_map(self):
        self.frame = None
        self.assertIsNone(self.s.detect_map())
        self.assertEqual(self.prompts[-1][:3], ("notify", "warning", "Find my map"))
        self.assertNotIn(("detected", None), self.shell.calls)               # nothing changes without a picture
        self.frame, self.shown = np.zeros((4, 4, 3), np.uint8), None
        self.assertIsNone(self.s.detect_map())
        self.assertEqual(self.shell.calls[-1], ("detected", None)); self.assertEqual(self.prompts[-1][1], "warning")
        self.shown = self.packs[0]
        self.assertEqual(self.s.detect_map(), "m1")
        self.assertEqual(self.shell.calls[-1], ("detected", "m1"))
        self.assertEqual(self.prompts[-1][1:], ("success", "Find my map", "The game shows Map One."))

    def test_change_map_detaches_the_shell_before_the_controller_closes(self):
        self.assertTrue(self.s.open_choice("m1"))
        w = self.s.window
        with mock.patch("msbot.maps_app.unsaved_changes", return_value=False):
            self.assertTrue(self.s.change_map())
        self.assertEqual(self.wlog, ["stop", "close"])
        i_detach = self.shell.calls.index(("detach",))
        self.assertEqual(self.shell.calls[i_detach + 1], ("chooser", None))   # then the chooser shows again
        self.assertIsNone(self.s.window); self.assertIsNot(w, None)

    def test_change_map_asks_to_save_through_the_prompts(self):
        self.assertTrue(self.s.open_choice("m1"))
        for answer, keeps in (("cancel", True), (None, True), ("discard", False)):
            if self.s.window is None:
                self.s.open_choice("m1")
            with mock.patch("msbot.maps_app.unsaved_changes", return_value=True), \
                    mock.patch.object(P, "choice", return_value=answer) as ch:
                self.s.change_map()
            (title, text, buttons), kw = ch.call_args[0][:3], ch.call_args[1]
            self.assertEqual(title, "Change map"); self.assertNotIn("<", text)
            self.assertEqual([b.key for b in buttons], ["save", "discard", "cancel"])
            self.assertEqual(kw["default_key"], "save")
            self.assertEqual(self.s.window is not None, keeps, answer)        # closed / unanswered = cancel

    def test_customer_presentation_hides_lab_title(self):
        self.s.customerPresentation = True
        with mock.patch("msbot.maplib.lab_mode", return_value=True):
            self.s.open_choice("m1")
        title = self.shell.calls[-1][4]
        self.assertNotIn("COSMIC LAB", title)
        self.assertIn("VORQETIX", title)

    def test_customer_presentation_hides_rb8_settings_data(self):
        from msbot.ui.page_data import PageData
        pd = PageData(SimpleNamespace(), None, customerPresentation=True)
        pd.w = SimpleNamespace(classic=SimpleNamespace(rb8_chk=object(), rb8=None))
        self.assertIsNone(pd.rb8())

    def test_lab_presentation_keeps_rb8_settings_data_available(self):
        from msbot.ui.page_data import PageData
        class RB8:
            running = False
        pd = PageData(SimpleNamespace(), None, customerPresentation=False)
        pd.w = SimpleNamespace(classic=SimpleNamespace(rb8_chk=object(), rb8=RB8()))
        self.assertIsNotNone(pd.rb8())

    def test_customer_presentation_lab_no_game_uses_catalog_rows(self):
        self.frame = None
        self.s.customerPresentation = True
        self.s.catalog = SimpleNamespace(valid=lambda: ["m1"])
        with mock.patch("msbot.maplib.lab_mode", return_value=True), \
                mock.patch.object(self.s, "cosmic_catalog", return_value=False), \
                mock.patch.object(self.s, "catalog_rows", return_value=[{"id": "m1", "kind": "catalog"}]) as catalog:
            rows = self.s.chooser_rows()
        self.assertEqual(rows, [{"id": "m1", "kind": "catalog"}])
        catalog.assert_called_once_with()


# ------------------------------------------------------------------------------------------ the window (subprocess)
class TestShellWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, MSBOT_OS_INPUT_TEST="0")
        r = subprocess.run([sys.executable, "-m", "tests.react_shell_probe"], cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=240)
        line = [x for x in r.stdout.splitlines() if x.startswith("PROBE ")]
        cls.err = r.stdout[-1500:] + r.stderr[-3000:]
        cls.p = json.loads(line[-1][6:]) if line else None

    def setUp(self):
        self.assertIsNotNone(self.p, self.err)

    def test_hardened_page(self):
        p = self.p
        self.assertTrue(p["loaded"]); self.assertTrue(p["off_the_record"])
        self.assertFalse(p["web_channel"]); self.assertEqual(p["qt_object"], "undefined")
        self.assertEqual(p["window_open"], "null")
        self.assertTrue(p["url_unchanged"]); self.assertTrue(any("win.ini" in u for u in p["refused"]))
        self.assertTrue(p["loaded_after_refused_navigation"])

    def test_the_page_loads_only_its_own_files(self):
        """M5 (C-7 security review): the profile's interceptor lets the page load its own folder's files and data: URLs;
        a file outside its folder (the data folder, Windows, a junction inside the folder that points outside) and a
        remote URL are refused - the outside files by the interceptor itself."""
        m = self.p["m5"]
        page = m["page"]
        self.assertEqual(page.get("fetch_own"), 'read {"own": 1}')
        self.assertEqual((page.get("img_own"), page.get("img_data_url")), ("loaded 1", "loaded 1"))
        for k in ("fetch_data_folder", "img_data_folder", "fetch_windows", "fetch_remote"):
            self.assertEqual(page.get(k), "refused", k)
        want = ["<data folder>/pic.png", "<data folder>/settings.json", "file:///C:/Windows/win.ini"]
        if m["link"]:
            self.assertEqual(page.get("fetch_through_link"), "refused")
            want.append("<page folder>/link/settings.json")
        self.assertEqual([u for u in m["blocked"] if not u.startswith("http")], sorted(want))

    def test_app_channel_and_the_chooser(self):
        p = self.p
        first = p["first_app"][0]
        self.assertEqual((first["phase"], first["version"], first["lab"], first["release"], first["maps"], first["note"]),
                         ("account", "9.9.9", False, False, [], None))           # the shell starts at the account
        a = p["chooser_app"]
        self.assertEqual((a["phase"], a["current_map"], a["note"]), ("choose_map", "m2", "why it opened"))
        self.assertEqual([r["id"] for r in a["maps"]], ["m1", "m2"])
        self.assertEqual(a["title"], "VORQETIX - choose your map")
        r = p["chooser_replies"]
        self.assertEqual({k: v for k, v in r.items()}, {"1": [True], "2": [False], "3": [False], "4": [True],
                                                        "5": [False], "6": [False], "7": [False], "8": [True]})
        self.assertEqual(p["farm_start_detail"], ["open a map first"])
        self.assertEqual(p["session_calls"], [["ticks", "m1", ["Blue Snail"]], ["detect"], ["open", "m2"]])
        self.assertEqual(p["rows_after_ticks"], [["Snail", False], ["Blue Snail", True]])
        self.assertEqual(p["app_after_detect"], "m1"); self.assertEqual(p["detected_rows"], [True, False])

    def test_prompts_are_answered_in_the_page_and_fail_closed(self):
        p = self.p
        self.assertEqual(p["prompt_results"], {"confirm": True, "bad_key": False, "text": "Hunter", "unanswered": False})
        pl = p["prompt_payload"]
        self.assertEqual((pl["kind"], pl["title"], pl["text"]), ("confirm", "Open <b>it</b>?", "Line 1\nLine 2"))
        self.assertEqual([b["key"] for b in pl["buttons"]], ["yes", "no"])
        self.assertNotIn("parent", pl)
        self.assertEqual(p["prompt_closed"][:4], ["answered", "timeout", "answered", "timeout"])
        self.assertEqual(p["bad_key_reply"], [False])                         # not one of its keys: refused
        self.assertEqual(p["notify"], [{"level": "success", "title": "Find my map", "text": "The game shows Map One."}])

    def test_main_phase_status_and_commands(self):
        p = self.p
        a = p["main_app"]
        self.assertEqual((a["phase"], a["current_map"], a["maps"], a["note"], a["title"]),
                         ("main", "m2", [], None, "MS Farm Bot - Map Two"))
        self.assertTrue(p["classic_hidden"])
        self.assertEqual(p["startup_checks_prompt"], [["info", "Startup checks"]])   # a prompt, not a native dialog
        self.assertEqual(p["main_replies"], {"20": [True], "21": [False], "22": [False]})
        self.assertGreaterEqual(p["status_pushes"], 3)
        self.assertEqual(p["map_messages"], 1)                                # the static map picture: once per map
        self.assertEqual(p["pages"], "alerts,diagnostics,farming,logs,maps,monsters,settings")
        self.assertEqual(p["subscribed"], 2); self.assertTrue(p["timer_running"])
        self.assertLess(p["tick_ms_p95"], 25.0)

    def test_change_map_detaches_and_closing_the_shell_closes_the_application(self):
        p = self.p
        self.assertEqual(p["after_detach"], {"service_closed": True, "tokens": 0, "timer": False, "map": True})
        self.assertEqual(p["after_detach_reply"], [[False], ["open a map first"]])
        self.assertTrue(p["first_classic_stopped"])
        c = p["close"]
        self.assertTrue(c["running_before"]); self.assertTrue(c["capture_stopped"])        # classic.close(): stopped
        self.assertTrue(c["service_closed"]); self.assertTrue(c["presenter_closed"])
        self.assertFalse(c["active_presenter_is_react"]); self.assertFalse(c["timer"])
        self.assertEqual(p["after_close_prompt"], "closed")
        self.assertTrue(p["active_presenter_is_react"])

    def test_extensions_are_registered_when_the_module_exists(self):
        import importlib.util
        p = self.p
        self.assertEqual(p["real_extensions"], [m for m, _ in H.EXTENSIONS])
        self.assertEqual(sorted(n for n in p["extensions"] if n.startswith("fixt.")), ["fixt.block", "fixt.later",
                                                                                        "fixt.ping"])
        self.assertTrue(all("." in n for n in p["extensions"]))                # the missing module is skipped
        has_calib = importlib.util.find_spec("msbot.ui.calibration_commands") is not None
        self.assertEqual(any(n.startswith("calib.") for n in p["extensions"]), has_calib)
        ch = p["ext_chooser"]
        self.assertEqual(ch["ping"], [[True], ["pong"]])                       # ANY_PHASE: no map needed
        self.assertEqual(ch["calib"], [False])                                 # a map extension: open a map first
        self.assertEqual(ch["later"], [True]); self.assertEqual(ch["account"], [True])
        self.assertEqual(p["ext_later_pushes"], ["now", "later"])              # ctx.later(fn), ctx.later(50, fn)
        self.assertEqual(p["ext_main_ping"], ["pong (map open)"])
        self.assertTrue({"account.state", "account.login", "account.logout"} <= set(p["extensions"]))

    def test_the_account_phase(self):
        p = self.p
        self.assertEqual(p["account_pushes"], ["signed_out"])                 # the account module, on a fake service
        a = p["account_phase"]                                                # signed out: the session waits
        self.assertEqual((a["phase"], a["started"], a["app"], a["farm"]), ("account", [], "account", "sign in first"))
        self.assertEqual(p["after_sign_in"], {"started": ["account"], "phase": "choose_map"})   # then it starts
        self.assertEqual(p["running_stop"], ["account: trial expired"])        # the normal stop, once
        s = p["signed_out"]
        self.assertEqual((s["phase"], s["app"], s["map_kept"]), ("account", "account", True))
        self.assertEqual(s["stops"], ["account: trial expired", "account: signed out"])
        self.assertEqual(s["farm_start"], [[False], ["open a map first"]])     # the map's commands do not reach it
        refused = [[False], ["open a map first"]]
        self.assertEqual(s["refused"], {"55": refused, "56": refused, "57": refused, "58": refused, "59": refused,
                                        "60": [[True], ["account state sent"]]})    # the account's own: allowed
        self.assertEqual(p["signed_in_again"], {"phase": "main", "farm": None, "logs": [True]})   # back to the map
        e = p["expired_idle"]                                                  # trial expired, no farm running
        self.assertEqual((e["phase"], e["logs"], e["farm"], e["stops"]),
                         ("account", [[False], ["open a map first"]], "sign in first", 2))
        self.assertEqual(p["expired_then_allowed"], "main")

    def test_no_file_reaches_the_page(self):
        """Keyboard Mapping C-7 (spec 9.4, MINOR-9): a page file input and each File System Access picker, after a real
        user activation (a Qt mouse event on the view), reach HardenedPage.chooseFiles - which gives nothing - and no
        window opens; the page gets no file; the File System Access requests are wired to a rejection."""
        f = self.p["file_pickers"]
        self.assertEqual(f["requests"], ["FileSelectOpen", "FileSelectOpen", "FileSelectSave", "FileSelectUploadFolder",
                                         "FileSelectOpen"])                     # 4 clicks + the script's click()
        self.assertEqual((f["opened"], f["modal"]), ([0, 0, 0, 0], [False] * 4))
        self.assertEqual(f["files"], 0)
        log = f["log"]
        self.assertEqual([x for x in log if x[0] == "click"],
                         [["click", n, True] for n in ("input", "showOpenFilePicker", "showSaveFilePicker",
                                                       "showDirectoryPicker")])  # each a real user activation
        self.assertNotIn("change", [x[0] for x in log])
        self.assertEqual([x for x in log if x[0] == "cancel"], [["cancel", 0], ["cancel", 0]])
        for name in ("showOpenFilePicker", "showSaveFilePicker", "showDirectoryPicker"):
            self.assertEqual([x for x in log if x[0] == name], [[name, "rejected", "AbortError"]], name)
        self.assertEqual(f["fsa_connected"], 1)

    def test_the_keys_import_in_the_shell(self):
        """C-7: keys.capture takes the bot's current picture (the probe's synthetic scene) and pushes its display copy;
        Change map clears it ("cleared", reason "map"); closing the shell drops it; ctx.window is the shell window."""
        k = self.p["keys_capture"]
        self.assertEqual(k["replies"], [[[False], ["expected no arguments"]], [[True], ["picture taken"]]])
        (kind, source, _, w, h, image), = k["pushes"]
        self.assertEqual((kind, source, image), ("picture", "game", "data:image/png;base64,"))
        self.assertGreater(w * h, 0)
        self.assertTrue(k["held"]); self.assertIsNone(k["farm"]); self.assertTrue(k["window_is_shell"])
        d = self.p["keys_after_detach"]
        self.assertFalse(d["held"])
        self.assertEqual([x[:3] for x in d["pushes"]][-1], ["cleared", None, "map"])
        c = self.p["keys_close"]
        self.assertEqual(c["reply"], [[True], ["picture taken"]])
        self.assertEqual((c["held_before"], c["held_after"]), (True, False))

    def test_the_farm_start_is_refused_while_an_extension_screen_is_open(self):
        b = self.p["farm_blocked"]
        why = "close the fixture screen first"
        self.assertEqual(b["reply"], [[False], [why]])
        self.assertEqual((b["shell"], b["facade"], b["facade_start"]), (why, why, False))
        self.assertIsNone(self.p["farm_unblocked"])
        # M3: the farm panel's own start chain (the deferred S1 start enters there) asks the same veto; refused with its
        # text as the panel's warning in the page, nothing built
        self.assertEqual(self.p["farm_blocked_panel"], {"same_veto": True, "loop": True, "guard": True,
                                                         "warnings": [["warning", why]]})


if __name__ == "__main__":
    unittest.main()
