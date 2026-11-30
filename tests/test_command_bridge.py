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


GAMEPLAY = ("start", "stop", "connect", "disconnect", "mode.set", "watching.set", "calibrate", "map.change",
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
                                                "alerts.copy_channel", "ui.show", "logs.history",
                                                "alerts.new_channel", "alerts.test", "ui.open_dialog", "alerts.set_channel",
                                                "farm.start", "farm.stop", "estop.trigger", "estop.reset",
                                                "settings.set", "capture.connect", "capture.disconnect",
                                                "edges.set", "edges.clear", "farm.save", "setup.save", "capture.config"})
        for name in GAMEPLAY:
            r = self.cmd(name); self.assertFalse(r["ok"], name); self.assertIn("not allowed", r["detail"])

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

    def test_native_dialogs_open_through_the_controller_methods(self):
        """R2: the EXISTING dialogs via the controller's own methods, after the reply; nothing else is reachable."""
        c = self.c; called = []
        for meth in ("monster_wizard", "calibrate", "diagnostics", "calibrate_map_title"):
            setattr(c, meth, (lambda m=meth: called.append(m)))
        for name, meth in (("monster_wizard", "monster_wizard"), ("calibration", "calibrate"),
                           ("startup_checks", "diagnostics")):
            r = self.cmd("ui.open_dialog", {"name": name}); self.assertTrue(r["ok"], r)
            self.assertEqual(called, [])                                   # not inside the bridge call ...
            pump(lambda: called, 2); self.assertEqual(called, [meth]); called.clear()   # ... but right after
        lab = getattr(c, "geometry_chk", None) is not None
        r = self.cmd("ui.open_dialog", {"name": "map_title_wizard"}); self.assertEqual(r["ok"], lab)
        for args in ({"name": "change_map"}, {"name": "farm"}, {}, {"name": "calibration", "x": 1}, {"name": "classic"}):
            self.assertFalse(self.cmd("ui.open_dialog", args)["ok"], args)
        self.w.hide(); self.assertTrue(self.cmd("ui.show", {"page": "dashboard"})["ok"])
        self.assertTrue(self.w.isVisible())                                # a hidden (React-primary) window is shown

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
            self.assertTrue(self.cmd("ui.show", {"page": "logs"})["ok"])
            self.assertIs(self.w.stack.currentWidget(), self.w.pages["logs"])
        finally:
            for (obj, n), v in saved.items():
                setattr(obj, n, v)
        self.assertEqual(c.settings_model.values(), before)                          # no setting changed
        c.stop()


if __name__ == "__main__":
    unittest.main()
