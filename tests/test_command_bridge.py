"""Phase 5: the allowlisted NON-GAMEPLAY command bridge (React page -> Python). Rejected commands do nothing; allowed
commands only touch the clipboard, a fixed export folder and the window's page; no gameplay or safety method is ever
reached; the private alert channel never goes back to the page. Offline, no game, no input."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.ui import command_bridge as CB  # noqa: E402
from tests.test_modern_ui import HAVE  # noqa: E402

if HAVE:
    from msbot.config import ConfigStore
    from msbot.ui import status_service as SS
    from msbot.ui.modern.window import ModernWindow
    from tests import synthetic as S
    from tests.test_ui import Loop, pump


def _dispose(w):
    """close AND destroy the test window: close() only hides it, and under the offscreen platform a hidden window can
    stay QApplication.activeWindow() for later test modules (test_confirmations then saw it as the dialog parent)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    w.close(); w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class Clip:
    def __init__(self):
        self.text = None

    def setText(self, t):
        self.text = t


GAMEPLAY = ("start", "stop", "connect", "disconnect", "mode.set", "watching.set", "calibrate", "ui.show",
            "monster.wizard", "overlay.set", "geometry.set", "farm.attack", "input.key", "estop.disable",
            "settings.delete", "eval", "__import__", "", "logs.copy ")


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class Bridge(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True); self.d = d
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(_dispose, self.w)
        self.c = self.w.classic; self.svc = SS.for_window(self.w)
        self.replies, self.maps, self.clip, self.t, self.hist = [], [], Clip(), [0.0], []
        self.b = CB.CommandBridge(self.w, self.svc, self.replies.append, self.maps.append, self.clip, d / "exports",
                                  clock=lambda: self.t[0], send_history=self.hist.append)

    def cmd(self, cmd, args=None, rid=1, advance=0.2):
        self.t[0] += advance
        self.b.handle(json.dumps({"id": rid, "cmd": cmd, **({} if args is None else {"args": args})}))
        return self.replies[-1]

    def test_allowlist_is_exactly_the_non_gameplay_actions(self):
        self.assertEqual(set(self.b.HANDLERS), {"logs.copy", "logs.export", "map.preview", "diag.copy",
                                                "alerts.copy_channel", "logs.history", "prompt.answer",
                                                "map.choose", "map.monsters", "map.detect", "map.change", "app.quit",
                                                "alerts.new_channel", "alerts.test", "ui.open_dialog", "alerts.set_channel",
                                                "farm.start", "farm.stop", "estop.trigger", "estop.reset",
                                                "settings.set", "capture.connect", "capture.disconnect",
                                                "edges.set", "edges.clear", "farm.save", "setup.save", "capture.config",
                                                "farm.potion",     # F-13: configuration only, refused while running
                                                "settings.diagnostics",    # 0.1.6 D-2: likewise
                                                "alerts.prefs"})           # v0.1.7: notification preferences
        for name in GAMEPLAY:
            r = self.cmd(name); self.assertFalse(r["ok"], name); self.assertIn("not allowed", r["detail"])

    def test_v016_the_detailed_run_logs_switch(self):
        """0.1.6 D-2: settings.diagnostics saves the user's choice (config.json, msbot.release); on needs the exact
        consent text the page showed; anything else is refused and saves nothing. (Refused while a run is going:
        test_f13_app_wiring.TestPageAndBridge.)"""
        from msbot import release
        for args in (None, {}, {"on": "on"}, {"on": 1}, {"on": True}, {"on": True, "consent": "ok"},
                     {"on": False, "x": 1}):
            r = self.cmd("settings.diagnostics", args)
            self.assertFalse(r["ok"], args)
        self.assertIsNone(release.load_detailed(self.c.store))
        r = self.cmd("settings.diagnostics", {"on": True, "consent": release.DETAILED_CONSENT})
        self.assertTrue(r["ok"], r); self.assertIs(release.load_detailed(self.c.store), True)
        r = self.cmd("settings.diagnostics", {"on": False})
        self.assertTrue(r["ok"], r); self.assertIs(release.load_detailed(self.c.store), False)

    def test_malformed_oversized_and_flooding_commands_are_rejected(self):
        for raw, why in (("{nope", "not JSON"), ("[1,2]", "malformed"), ('{"id":1,"cmd":"logs.copy","x":1}', "malformed"),
                         ('{"id":"1","cmd":"logs.copy"}', "malformed"), ('{"id":true,"cmd":"logs.copy"}', "malformed"),
                         ('{"id":1,"cmd":"logs.copy","args":[]}', "malformed"), ("x" * 3000, "too long")):
            self.t[0] += 1; self.b.handle(raw)
            self.assertFalse(self.replies[-1]["ok"]); self.assertIn(why, self.replies[-1]["detail"])
        for args, why in (({"level": "DEBUG"}, "bad filter"), ({"query": "x" * 101}, "bad filter"),
                          ({"path": "C:/Windows"}, "unknown argument")):
            self.assertIn(why, self.cmd("logs.export", args)["detail"])
        for args in ({"id": "1234"}, {"id": 104040000}, {"id": "../../x"}, {"id": "104040000", "png": "x"}, {"id": "999999999"}):
            self.assertFalse(self.cmd("map.preview", args)["ok"], args)
        for args in ({"page": "settings"}, {"page": "classic"}, {}, {"page": "logs", "x": 1}):
            self.assertFalse(self.cmd("ui.show", args)["ok"], args)
        self.assertFalse(self.cmd("diag.copy", {"x": 1})["ok"])
        self.t[0] += 2; n0 = len(self.replies)                              # a fresh second
        for i in range(12):                                                 # 12 within one second
            self.cmd("diag.copy", advance=0.01)
        self.assertEqual(sum(1 for r in self.replies[n0:] if "too many" in r["detail"]), 2)
        self.assertFalse(list((self.d / "exports").glob("*")) if (self.d / "exports").exists() else [])

    def test_k7_one_writer_of_the_role_keys_while_a_keys_file_exists(self):
        """Keyboard Mapping C-5 (spec 4.2 K-7): settings.set attack_key and farm.potion are refused while the
        character's keys file exists, readable or not, with the command's id; without it they behave as before."""
        from unittest import mock
        from msbot import character_keys as CK
        self.b._later = lambda fn, *a: fn(*a)
        self.c.farm.warn = warned = mock.Mock()                                  # no modal box in a test
        r = self.cmd("settings.set", {"name": "attack_key", "value": "z"}, rid=4)
        self.assertTrue(r["ok"], r); self.assertEqual(self.c.settings_model.attack_key, "z")
        self.assertTrue(self.cmd("farm.potion", {"key": "delete", "pct": 50})["ok"])   # no file: as before (the
        self.assertNotIn(CK.KEYS_PAGE, str(warned.call_args))                  # panel then names its own reason)
        p = CK.keys_path(self.d); p.parent.mkdir(parents=True)
        for raw in (b'{"schema": 1, "rev": 1, "attack_key": "x", "hp_potion_key": "", "hp_potion_pct": 50}', b"{"):
            p.write_bytes(raw)
            r = self.cmd("settings.set", {"name": "attack_key", "value": "c"}, rid=5)
            self.assertEqual((r["ok"], r["id"], r["detail"]), (False, 5, CK.KEYS_PAGE))
            r = self.cmd("farm.potion", {"key": "delete", "pct": 50}, rid=6)
            self.assertEqual((r["ok"], r["id"], r["detail"]), (False, 6, CK.KEYS_PAGE))
            self.assertEqual(self.c.settings_model.attack_key, "z")
            self.assertTrue(self.cmd("settings.set", {"name": "attack_range_px", "value": 300})["ok"])   # others: as before
        p.unlink()
        self.assertTrue(self.cmd("settings.set", {"name": "attack_key", "value": "c"})["ok"])
        self.assertEqual(self.c.settings_model.attack_key, "c")

    def test_nit6_the_k7_text_comes_before_the_unknown_key_text(self):
        """Review NIT 6: where both apply (a keys file exists AND the key is not one the combo offers), settings.set
        attack_key answers with the K-7 text; without a keys file the unknown key is refused as before."""
        from msbot import character_keys as CK
        self.b._later = lambda fn, *a: fn(*a)
        before = self.c.settings_model.attack_key
        r = self.cmd("settings.set", {"name": "attack_key", "value": "f13"}, rid=8)
        self.assertEqual((r["ok"], r["id"], r["detail"]), (False, 8, "unknown attack key"))
        p = CK.keys_path(self.d); p.parent.mkdir(parents=True)
        for raw in (b'{"schema": 1, "rev": 1, "attack_key": "x", "hp_potion_key": "", "hp_potion_pct": 50}', b"{"):
            p.write_bytes(raw)
            for value, rid in (("f13", 9), (None, 10), ("z", 11)):      # unknown, not a key, and a valid one
                r = self.cmd("settings.set", {"name": "attack_key", "value": value}, rid=rid)
                self.assertEqual((r["ok"], r["id"], r["detail"]), (False, rid, CK.KEYS_PAGE), (raw, value))
        self.assertEqual(self.c.settings_model.attack_key, before)

    def test_console_entry_point(self):
        self.assertFalse(self.b.handle_console("ordinary log line", True))          # not a command: ignored
        self.assertTrue(self.b.handle_console(CB.PREFIX + json.dumps({"id": 9, "cmd": "diag.copy"}), False))
        self.assertFalse(self.replies[-1]["ok"]); self.assertIn("local page", self.replies[-1]["detail"])
        self.assertIsNone(self.clip.text)
        self.assertTrue(self.b.handle_console(CB.PREFIX + json.dumps({"id": 10, "cmd": "diag.copy"}), True))
        self.assertTrue(self.replies[-1]["ok"]); self.assertIsNotNone(self.clip.text)

    def test_log_history_and_alert_channel_actions(self):
        from unittest import mock
        c, f = self.c, self.c.farm
        c.log_view.appendPlainText("12:00:00 INFO    msbot.ui: an info line")
        c.log_view.appendPlainText("12:00:01 WARNING msbot.farm: a warning line")
        r = self.cmd("logs.history", {"level": "WARNING"}); self.assertTrue(r["ok"])
        self.assertEqual([x[3] for x in self.hist[-1]], ["a warning line"])
        self.assertIn("no channel", self.cmd("alerts.test")["detail"])                # nothing to send to
        r = self.cmd("alerts.new_channel"); self.assertTrue(r["ok"])
        name = c.settings_model.alert_topic
        from msbot import notify
        self.assertTrue(notify.valid_topic(name)); self.assertEqual(f.alert_topic.text(), name)
        self.assertEqual(c.store.load_app().get("ntfy_topic"), name)                 # saved like the Qt button
        f.push = mock.Mock(return_value=(True, "HTTP 200"))
        r = self.cmd("alerts.test", advance=20); self.assertTrue(r["ok"])
        pump(lambda: getattr(self.w, "_alert_test", {}).get("state") == "ok", 5)
        f.push.assert_called_once_with(name, "MS Farm Bot test", "Test alert - phone alerts work.", priority="default", wait=True)
        self.assertIn("less than 10 s", self.cmd("alerts.test", advance=1)["detail"])  # rate limited
        self.assertEqual(f.push.call_count, 1)
        from msbot.ui.page_data import PageData
        a = PageData(self.w, self.svc.map_preview).alerts(); self.assertEqual(a["last_test"]["state"], "ok")
        self.assertEqual((a["last"]["kind"], a["last"]["state"], a["last"]["detail"]), ("test", "sent", ""))  # v0.1.7
        self.assertNotIn(name, json.dumps(self.replies) + json.dumps(a))              # the name never reaches the page
        # G2: own channel typed in React - validated, saved as the Qt field; '' turns alerts off; never echoed
        for bad in ("short", "has space in it!!", 12, None):
            r = self.cmd("alerts.set_channel", {"name": bad}); self.assertFalse(r["ok"])
        self.assertFalse(self.cmd("alerts.set_channel", {"name": "x" * 20, "extra": 1})["ok"])
        self.assertEqual(c.settings_model.alert_topic, name)                         # rejected = unchanged
        own = "my-own_channel-2026"
        with self.assertLogs("msbot", "INFO") as lg:
            r = self.cmd("alerts.set_channel", {"name": "  " + own + " "}); self.assertTrue(r["ok"], r)
        self.assertNotIn(own, " ".join(lg.output))                                  # the name is not logged
        self.assertEqual((c.settings_model.alert_topic, f.alert_topic.text()), (own, own))
        self.assertEqual(c.store.load_app().get("ntfy_topic"), own)
        r = self.cmd("alerts.set_channel", {"name": ""}); self.assertTrue(r["ok"]); self.assertIn("off", r["detail"])
        self.assertEqual(c.store.load_app().get("ntfy_topic"), "")
        self.assertEqual(PageData(self.w, self.svc.map_preview).alerts()["channel"], "not set")
        self.assertNotIn(own, json.dumps(self.replies))
        self.assertEqual(f.push.call_count, 1)                                       # no notification sent by setting
        dg = PageData(self.w, self.svc.map_preview).diagnostics()
        self.assertEqual((dg["file"], dg["scale"]), (c.file_path, c.scale_chk.isChecked()))

    def test_v017_notification_preferences(self):
        """alerts.prefs: any subset of started / finished / stops / status (bool) and status_min (15 / 30 / 60), checked
        strictly - a refusal saves nothing; saved with the app settings next to the channel, the channel and unknown
        keys kept; it sends nothing."""
        from unittest import mock
        from msbot.ui.page_data import PageData
        c, f = self.c, self.c.farm
        f.push = mock.Mock(return_value=(True, "HTTP 200"))
        self.assertEqual(self.cmd("alerts.new_channel")["ok"], True); name = c.store.load_app()["ntfy_topic"]
        before = c.store.load_app()
        for bad in (None, {}, {"started": 1}, {"status_min": 20}, {"status_min": True}, {"status_min": "15"},
                    {"other": True}, {"started": True, "x": 1}, [1]):
            r = self.cmd("alerts.prefs", bad); self.assertFalse(r["ok"], bad)
        self.assertEqual(c.store.load_app(), before)                                 # refused = nothing saved
        r = self.cmd("alerts.prefs", {"status": True, "status_min": 30}); self.assertTrue(r["ok"], r)
        r = self.cmd("alerts.prefs", {"started": False}); self.assertTrue(r["ok"], r)
        app = c.store.load_app()
        self.assertEqual((app["notify_status"], app["notify_status_min"], app["notify_started"], app["ntfy_topic"]),
                         (True, 30, False, name))
        self.assertEqual(PageData(self.w, self.svc.map_preview).alerts()["prefs"],
                         {"started": False, "finished": True, "stops": True, "status": True, "status_min": 30})
        f.push.assert_not_called()

    def test_dialogs_open_through_the_controller_methods(self):
        """V1: the start-up checks (an "info" prompt) via the controller's own method, after the reply. Calibration and
        the Monster Wizard are React screens (extension commands): no dialog opener. The OS file dialog and the lab's
        map title wizard are development only (refused in a release build); ui.show is gone."""
        from unittest import mock
        c = self.c; called = []
        for meth in ("monster_wizard", "calibrate", "diagnostics", "calibrate_map_title", "choose_file"):
            setattr(c, meth, (lambda m=meth: called.append(m)))
        r = self.cmd("ui.open_dialog", {"name": "startup_checks"}); self.assertTrue(r["ok"], r)
        self.assertEqual(called, [])                                       # not inside the bridge call ...
        pump(lambda: called, 2); self.assertEqual(called, ["diagnostics"]); called.clear()   # ... but right after
        lab = getattr(c, "geometry_chk", None) is not None
        r = self.cmd("ui.open_dialog", {"name": "map_title_wizard"}); self.assertEqual(r["ok"], lab)
        self.assertTrue(self.cmd("ui.open_dialog", {"name": "choose_file"})["ok"])
        pump(lambda: "choose_file" in called, 2); called.clear()
        with mock.patch.dict(os.environ, {"MSBOT_RELEASE": "1"}):          # the customer path: no native dialog
            for name in ("choose_file", "map_title_wizard"):
                r = self.cmd("ui.open_dialog", {"name": name}); self.assertFalse(r["ok"], name)
            self.assertTrue(self.cmd("ui.open_dialog", {"name": "startup_checks"})["ok"])
        pump(lambda: called, 2); self.assertEqual(called, ["diagnostics"])
        for args in ({"name": "change_map"}, {"name": "farm"}, {}, {"name": "calibration"}, {"name": "monster_wizard"},
                     {"name": "startup_checks", "x": 1}, {"name": "classic"}):
            self.assertFalse(self.cmd("ui.open_dialog", args)["ok"], args)
        self.assertIn("not allowed", self.cmd("ui.show", {"page": "dashboard"})["detail"])

    def test_allowed_actions_do_only_their_ui_job(self):
        c, f = self.c, self.c.farm
        c.start(); pump(lambda: c.worker.latest() is not None, 5); c.poll()
        f.alert_topic.setText("my-private-channel-123")
        c.log_view.appendPlainText("12:00:00 INFO    msbot.ui: an info line")
        c.log_view.appendPlainText("12:00:01 WARNING msbot.farm: a warning line")

        def boom(*a, **k):
            raise AssertionError("a UI command reached a bot control")
        saved = {}
        for obj, names in ((f, ("start_farm", "stop_farm", "reset_estop", "set_bound", "clear_bounds", "save", "push")),
                           (f.estop, ("trigger", "reset", "start_hotkey", "stop_hotkey")),
                           (c, ("start", "stop", "save_profile", "set_overlay", "set_geometry", "calibrate",
                                "calibrate_map_title", "monster_wizard"))):
            for n in names:
                saved[(obj, n)] = getattr(obj, n); setattr(obj, n, boom)
        before = c.settings_model.values()
        try:
            self.assertTrue(self.cmd("logs.copy", {"level": "ALL"})["ok"]); self.assertTrue(self.clip.text)
            r = self.cmd("logs.export", {"level": "WARNING", "query": ""}); self.assertTrue(r["ok"])
            files = list((self.d / "exports").glob("log_*.txt")); self.assertEqual(len(files), 1)
            self.assertTrue(all("WARNING" in line for line in files[0].read_text(encoding="utf-8").splitlines() if line))
            r = self.cmd("map.preview", {"id": "104040001"}); self.assertTrue(r["ok"])
            self.assertEqual(self.maps[-1]["id"], "104040001")
            self.assertTrue(self.cmd("diag.copy")["ok"]); self.assertIn("Emergency stop: not latched", self.clip.text)
            r = self.cmd("alerts.copy_channel"); self.assertTrue(r["ok"])
            self.assertEqual(self.clip.text, "my-private-channel-123")
            self.assertNotIn("my-private-channel-123", json.dumps(self.replies))      # never back to the page
        finally:
            for (obj, n), v in saved.items():
                setattr(obj, n, v)
        self.assertEqual(c.settings_model.values(), before)                          # no setting changed
        c.stop()


# ------------------------------------------------------------------------------------------ bridge contract v1
class FakePrompts:
    """The React presenter's bridge API: pending + answer(id, key, text) -> None (accepted) or the refusal."""

    def __init__(self):
        self.pending, self.calls = None, []

    def answer(self, pid, key, text=None):
        self.calls.append((pid, key, text))
        return None if self.pending is not None and pid == self.pending else "no open question with this id"


class FakeShell:
    def __init__(self):
        self.ids, self.mons, self.calls = ["a_map", "b_map"], {"a_map": ["snail", "slime"], "b_map": []}, []

    def chooser_ids(self):
        return list(self.ids)

    def monster_ids(self, pid):
        return list(self.mons.get(pid, ()))

    def set_monsters(self, pid, names):
        self.calls.append(("monsters", pid, list(names)))

    def detect_map(self):
        self.calls.append(("detect",))

    def choose_map(self, pid):
        self.calls.append(("choose", pid))

    def quit(self):
        self.calls.append(("quit",))


class Contract(unittest.TestCase):
    """Contract v1 commands, the phase rule, the open-prompt rule and the extension API with fakes (no Qt window)."""

    def setUp(self):
        from types import SimpleNamespace as NS
        from unittest import mock
        self.replies, self.t, self.later = [], [0.0], []
        self.prompts, self.shell = FakePrompts(), FakeShell()
        self.b = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0], prompts=self.prompts,
                                  shell=self.shell)
        self.b._later = lambda fn, *a: self.later.append((fn, a))           # deferred calls recorded, run by hand
        self.app = NS(can_change_map=True, change_map=mock.Mock(), start=mock.Mock(), stop=mock.Mock())
        estop = NS(latched=False, reason="", trigger=mock.Mock())
        self.classic = NS(settings_model=NS(mode="movement_only"), farm=NS(estop=estop, loop=None))
        self.win = NS(app=self.app, classic=self.classic)

    def cmd(self, cmd, args=None, rid=1):
        self.t[0] += 0.2
        self.b.handle(json.dumps({"id": rid, "cmd": cmd, **({} if args is None else {"args": args})}))
        return self.replies[-1]

    def run_later(self):
        calls, self.later[:] = list(self.later), []
        for fn, a in calls:
            fn(*a)

    def test_without_a_map_only_the_chooser_prompts_and_quit_are_reachable(self):
        for cmd in ("farm.start", "farm.stop", "estop.trigger", "logs.copy", "map.change", "settings.set", "diag.copy"):
            self.assertIn("open a map first", self.cmd(cmd)["detail"], cmd)
        self.assertTrue(self.cmd("map.detect", {})["ok"])
        self.assertTrue(self.cmd("map.monsters", {"id": "a_map", "checked": ["slime"]})["ok"])
        self.assertTrue(self.cmd("map.choose", {"id": "a_map"})["ok"])
        self.assertTrue(self.cmd("app.quit", {})["ok"])
        self.assertEqual(self.shell.calls, [("monsters", "a_map", ["slime"])])   # set at once (no window, no key)
        self.run_later()
        self.assertEqual(self.shell.calls[1:], [("detect",), ("choose", "a_map"), ("quit",)])

    def test_chooser_commands_are_strictly_validated(self):
        for args in ({"id": "c_map", "checked": []}, {"id": "a_map", "checked": ["bat"]},
                     {"id": "a_map", "checked": "snail"}, {"id": "a_map", "checked": ["snail", "snail"]},
                     {"id": "a_map", "checked": [1]}, {"id": "a_map"}, {"id": "a_map", "checked": [], "x": 1},
                     {"id": 5, "checked": []}, {"id": "a_map", "checked": ["x" * 65]},
                     {"id": "a_map", "checked": ["snail"] * (CB.CHECKED_MAX + 1)}):
            self.assertFalse(self.cmd("map.monsters", args)["ok"], args)
        self.assertTrue(self.cmd("map.monsters", {"id": "b_map", "checked": []})["ok"])     # untick all: allowed
        for args in ({"id": "c_map"}, {"id": ""}, {"id": 3}, {}, {"id": "a_map", "x": 1}):
            self.assertFalse(self.cmd("map.choose", args)["ok"], args)
        for cmd in ("map.detect", "app.quit"):
            self.assertFalse(self.cmd(cmd, {"x": 1})["ok"], cmd)
        self.assertEqual(self.shell.calls, [("monsters", "b_map", [])]); self.run_later(); self.assertEqual(self.later, [])
        no_shell = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])
        for cmd, args in (("map.choose", {"id": "a_map"}), ("map.detect", {}), ("app.quit", {}),
                          ("map.monsters", {"id": "a_map", "checked": []})):
            self.t[0] += 0.2; no_shell.handle(json.dumps({"id": 1, "cmd": cmd, "args": args}))
            self.assertFalse(self.replies[-1]["ok"], cmd)

    def test_with_a_map_open_the_chooser_is_closed_and_map_change_is_the_launchers_flow(self):
        self.b.attach(self.win, None)
        for cmd, args in (("map.choose", {"id": "a_map"}), ("map.detect", {}),
                          ("map.monsters", {"id": "a_map", "checked": []})):
            self.assertIn("a map is open", self.cmd(cmd, args)["detail"], cmd)
        self.assertTrue(self.cmd("map.change", {})["ok"]); self.app.change_map.assert_not_called()
        self.run_later(); self.app.change_map.assert_called_once_with()
        self.app.can_change_map = False
        self.assertIn("not available", self.cmd("map.change", {})["detail"])
        self.assertFalse(self.cmd("map.change", {"x": 1})["ok"])
        self.b.detach()
        self.assertIn("open a map first", self.cmd("farm.start")["detail"])

    def test_every_mode_reaches_the_controllers_own_start(self):
        """Parity (V1): no React-only Practice rule. The bridge refuses only what the Qt Start button refuses
        (emergency stop latched, already running); every other gate is FarmPanel.start_farm's, after the reply."""
        self.b.attach(self.win, None)
        for mode in ("dry_run", "movement_only", "attack"):
            self.classic.settings_model.mode = mode
            r = self.cmd("farm.start"); self.assertTrue(r["ok"], r); self.assertIn(mode, r["detail"])
        self.app.start.assert_not_called(); self.run_later(); self.assertEqual(self.app.start.call_count, 3)
        self.classic.farm.estop.latched = True
        self.assertIn("latched", self.cmd("farm.start")["detail"]); self.run_later()
        self.assertEqual(self.app.start.call_count, 3)

    def test_while_a_prompt_is_open_only_safe_commands_pass(self):
        self.b.attach(self.win, None)
        self.prompts.pending = 7
        for cmd in ("farm.start", "settings.set", "map.change", "capture.connect", "setup.save"):
            self.assertIn("answer it first", self.cmd(cmd)["detail"], cmd)
        self.assertTrue(self.cmd("estop.trigger")["ok"]); self.classic.farm.estop.trigger.assert_called_once()
        self.assertTrue(self.cmd("farm.stop")["ok"])
        self.assertTrue(self.cmd("prompt.answer", {"id": 7, "key": "yes"})["ok"])
        self.assertEqual(self.prompts.calls[-1], (7, "yes", None))

    def test_prompt_answer_validation_and_refusals(self):
        self.prompts.pending = 4
        for args in ({"id": 4}, {"key": "yes"}, {"id": "4", "key": "yes"}, {"id": True, "key": "yes"},
                     {"id": 4, "key": 1}, {"id": 4, "key": ""}, {"id": 4, "key": "k" * 41},
                     {"id": 4, "key": "ok", "text": 5}, {"id": 4, "key": "ok", "text": "x" * (CB.TEXT_MAX + 1)},
                     {"id": 4, "key": "ok", "extra": 1}):
            self.assertFalse(self.cmd("prompt.answer", args)["ok"], args)
        self.assertEqual(self.prompts.calls, [])                             # the presenter never saw them
        r = self.cmd("prompt.answer", {"id": 3, "key": "yes"})
        self.assertFalse(r["ok"]); self.assertIn("no open question", r["detail"])   # the presenter's own refusal
        self.assertTrue(self.cmd("prompt.answer", {"id": 4, "key": None})["ok"])
        self.assertTrue(self.cmd("prompt.answer", {"id": 4, "key": "ok", "text": "x" * CB.TEXT_MAX})["ok"])
        bare = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])
        bare.handle(json.dumps({"id": 1, "cmd": "prompt.answer", "args": {"id": 4, "key": "yes"}}))
        self.assertFalse(self.replies[-1]["ok"])

    def test_extensions_pass_the_same_checks_and_audit(self):
        seen = []

        def ok(a):
            seen.append(a); return "done"

        def bad(a):
            raise CB.Rejected("bad step")

        def boom(a):
            raise RuntimeError("bug")
        names = self.b.extend("calib", {"calib.open": ok, "calib.bad": bad, "calib.boom": boom})
        self.assertEqual(names, ("calib.bad", "calib.boom", "calib.open"))
        self.assertEqual(self.b.extensions["calib"], names)
        for prefix, handlers in (("calib", {"calib.x": ok}), ("farm", {"farm.x": ok}), ("Calib2", {"Calib2.x": ok}),
                                 ("monster", {"calib.open": ok}), ("monster", {"monster": ok}),
                                 ("monster", {"monster.x": "not callable"}), ("monster", {"monster.Bad": ok}),
                                 ("m", {"m.x": ok}), (5, {})):
            with self.assertRaises(ValueError, msg=(prefix, handlers)):
                self.b.extend(prefix, handlers)
        self.assertNotIn("monster.x", self.b.HANDLERS)
        self.assertIn("open a map first", self.cmd("calib.open", {"a": 1})["detail"])   # the phase rule applies
        self.b.attach(self.win, None)
        self.assertEqual(self.cmd("calib.open", {"a": 1})["detail"], "done"); self.assertEqual(seen, [{"a": 1}])
        r = self.cmd("calib.bad", {}); self.assertFalse(r["ok"]); self.assertEqual(r["detail"], "bad step")
        r = self.cmd("calib.boom", {}); self.assertFalse(r["ok"]); self.assertIn("RuntimeError", r["detail"])
        self.prompts.pending = 1
        self.assertIn("answer it first", self.cmd("calib.open", {})["detail"])
        self.assertEqual(seen, [{"a": 1}])
        self.assertEqual([x[:2] for x in self.b.audit][-5:], [("calib.open", False), ("calib.open", True),
                                                            ("calib.bad", False), ("calib.boom", False),
                                                            ("calib.open", False)])

    def test_an_any_phase_extension_works_without_a_map_and_keeps_the_prompt_rule(self):
        seen = []
        self.b.extend("account", {"account.state": lambda a: (seen.append(a), "state")[1]}, any_phase=True)
        self.b.extend("dash", {"dash.state": lambda a: "dash"})
        self.assertEqual(self.cmd("account.state", {})["detail"], "state")             # the chooser shows: allowed
        self.assertIn("open a map first", self.cmd("dash.state", {})["detail"])         # a map extension: refused
        self.prompts.pending = 2
        self.assertIn("answer it first", self.cmd("account.state", {})["detail"])     # the open-prompt rule stays
        self.prompts.pending = None
        self.b.attach(self.win, None)
        self.assertTrue(self.cmd("account.state", {})["ok"]); self.assertTrue(self.cmd("dash.state", {})["ok"])
        self.assertEqual(len(seen), 2)
        self.assertNotIn("account.state", CB.PHASELESS)                                # per bridge, not global

    def test_the_farm_start_is_refused_while_a_calibration_screen_is_open(self):
        self.b.attach(self.win, None)
        self.shell.farm_blocked = lambda: "close calibration first"
        r = self.cmd("farm.start"); self.assertFalse(r["ok"]); self.assertEqual(r["detail"], "close calibration first")
        self.run_later(); self.app.start.assert_not_called()
        self.assertTrue(self.cmd("farm.stop")["ok"])                                    # stopping is never blocked
        self.shell.farm_blocked = lambda: None
        self.assertTrue(self.cmd("farm.start")["ok"]); self.run_later(); self.app.start.assert_called_once_with()

    def test_stop_and_emergency_stop_pass_after_a_command_burst(self):
        """V1 foreground safety F5 (user, 2026-12-07): farm.stop and estop.trigger never count toward or meet the rate
        limit; every other command stays limited, and the two still pass the other checks (form, allow-list, phase)."""
        self.b.attach(self.win, None)

        def send(rid, cmd):                                                                # the clock stands still:
            self.b.handle(json.dumps({"id": rid, "cmd": cmd})); return self.replies[-1]   # all within one second
        burst = [send(i, "map.detect")["detail"] for i in range(12)]
        self.assertEqual(burst.count("too many commands"), 2)
        for _ in range(3):
            self.assertEqual(send(90, "map.detect")["detail"], "too many commands")      # others: still limited
            r = send(91, "farm.stop"); self.assertTrue(r["ok"], r)
            r = send(92, "estop.trigger"); self.assertTrue(r["ok"], r)
        self.assertEqual(self.classic.farm.estop.trigger.call_count, 3)                   # immediate, every time
        self.run_later(); self.assertEqual(self.app.stop.call_count, 3)
        for raw, why in (('{"id":93,"cmd":"farm.stop","x":1}', "malformed"),
                         ('{"id":94,"cmd":"farm.stop","args":{"now":1}}', "takes no arguments"),
                         ('{"id":95,"cmd":"estop.trigger","args":[]}', "malformed")):
            self.b.handle(raw); self.assertFalse(self.replies[-1]["ok"]); self.assertIn(why, self.replies[-1]["detail"])
        self.b.detach(); self.b.handle(json.dumps({"id": 96, "cmd": "farm.stop"}))
        self.assertIn("open a map first", self.replies[-1]["detail"])                    # the phase rule stays

    def test_the_game_client_choice_is_accepted_only_while_not_farming(self):
        """React Settings 'Game client' (msbot.client; settings_model SPEC 'game_client'): auto / cosmic / classic go
        to the settings model like every other setting; anything else is refused; refused while farming."""
        from types import SimpleNamespace as NS
        from unittest import mock
        self.b.attach(self.win, None); self.classic.settings_model.set = setter = mock.Mock()
        for v in ("cosmic", "classic", "auto"):
            r = self.cmd("settings.set", {"name": "game_client", "value": v}); self.assertTrue(r["ok"], r)
        for v in ("maplestory", "", None, 1):
            self.assertIn("invalid value", self.cmd("settings.set", {"name": "game_client", "value": v})["detail"], v)
        self.run_later()
        self.assertEqual([c.args for c in setter.call_args_list],
                         [("game_client", "cosmic"), ("game_client", "classic"), ("game_client", "auto")])
        self.classic.farm.loop = NS(snapshot=lambda: NS(running=True))
        r = self.cmd("settings.set", {"name": "game_client", "value": "cosmic"})
        self.assertIn("stop farming first", r["detail"])
        self.run_later(); self.assertEqual(setter.call_count, 3)

    def test_watching_is_refused_while_farming(self):
        """Review m3 (user, 2026-12-07: no repeated confirmation at resume): 'I am watching' is part of the start-time
        authorization, so it never changes under a running session; accepted again once the session stopped."""
        from types import SimpleNamespace as NS
        from unittest import mock
        self.b.attach(self.win, None); self.classic.settings_model.set = setter = mock.Mock()
        running = [True]
        self.classic.farm.loop = NS(snapshot=lambda: NS(running=running[0]))
        for v in (False, True):
            r = self.cmd("settings.set", {"name": "watching", "value": v})
            self.assertFalse(r["ok"]); self.assertIn("stop farming first", r["detail"])
        self.run_later(); setter.assert_not_called()
        running[0] = False
        r = self.cmd("settings.set", {"name": "watching", "value": False}); self.assertTrue(r["ok"], r)
        self.run_later(); self.assertEqual([c.args for c in setter.call_args_list], [("watching", False)])


if __name__ == "__main__":
    unittest.main()
