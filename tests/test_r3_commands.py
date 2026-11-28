"""R3: bot controls from React, approved scope = controlled Cosmic Lab PRACTICE. Every command calls the existing
controller method; all gates stay in Python; Walk modes cannot be selected or started from React; the emergency stop
is the engine-side latch (synchronous, independent of the page). Offline: fake window API, keyboard patched - no
real input is ever possible."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_modern_ui import HAVE  # noqa: E402

if HAVE:
    from msbot.capture import WindowSource
    from msbot.config import ConfigStore
    from msbot.ui import command_bridge as CB, status_service as SS
    from msbot.ui.modern.window import ModernWindow
    from tests import synthetic as S
    from tests.test_foundation import FakeApi
    from tests.test_ui import pump


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class R3(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: WindowSource("MapleStory", api=FakeApi()))
        self.addCleanup(self.w.close)
        self.c = self.w.classic; self.f = self.c.farm
        self.f.warn = self.warned = mock.Mock(); self.f.confirm = mock.Mock(return_value=True)
        self.f.input_blocked = lambda hwnd: None
        self.replies, self.t = [], [0.0]
        self.b = CB.CommandBridge(self.w, SS.for_window(self.w), self.replies.append, clock=lambda: self.t[0])
        kb = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); self.kb = kb.start(); self.addCleanup(kb.stop)

    def cmd(self, cmd, args=None, settle=True):
        self.t[0] += 0.5
        self.b.handle(json.dumps({"id": 1, "cmd": cmd, **({} if args is None else {"args": args})}))
        if settle:
            pump(lambda: False, 0.4)                                     # the deferred controller call runs
        return self.replies[-1]

    def running(self):
        return self.f.loop is not None and self.f.loop.snapshot().running

    def test_practice_start_and_stop_use_the_dashboard_methods(self):
        r = self.cmd("farm.start"); self.assertTrue(r["ok"], r)
        pump(self.running, 6)
        self.assertTrue(self.running()); self.assertEqual(self.f.loop.snapshot().mode, "dry_run")
        self.kb.assert_not_called()                                      # Practice: no input engine at all
        self.assertIn("already running", self.cmd("farm.start")["detail"])
        self.assertTrue(self.cmd("farm.stop")["ok"]); pump(lambda: not self.running(), 3)
        self.assertFalse(self.running()); self.kb.assert_not_called()

    def test_walk_modes_cannot_be_selected_or_started_here(self):
        for m in ("movement_only", "attack"):
            self.assertIn("only Practice", self.cmd("settings.set", {"name": "mode", "value": m})["detail"])
        self.assertEqual(self.c.settings_model.mode, "dry_run")
        self.f.mode.setCurrentIndex(1)                                   # Walk only chosen in the MAIN window
        self.assertIn("only Practice", self.cmd("farm.start")["detail"])
        pump(lambda: False, 0.5); self.assertFalse(self.running()); self.kb.assert_not_called()

    def test_emergency_stop_is_the_engine_latch_and_reset_goes_through_the_controller(self):
        self.cmd("farm.start"); pump(self.running, 6)
        r = self.cmd("estop.trigger", settle=False)                      # synchronous: no deferred call needed
        self.assertTrue(r["ok"]); self.assertTrue(self.f.estop.latched)
        self.assertEqual(self.f.estop.reason, "React UI button")
        pump(lambda: not self.running(), 3); self.assertFalse(self.running())
        self.assertIn("latched", self.cmd("farm.start")["detail"])      # gate: reset first
        self.assertTrue(self.cmd("estop.reset")["ok"]); self.assertFalse(self.f.estop.latched)
        self.assertIn("not latched", self.cmd("estop.reset")["detail"])

    def test_settings_go_to_the_bound_widgets_with_validation(self):
        key = self.f.attack_key.itemData(2)
        for name, value in (("watching", True), ("attack_range_px", 150), ("platform_tol_px", 7), ("attack_key", key),
                            ("overlay", False)):
            self.assertTrue(self.cmd("settings.set", {"name": name, "value": value})["ok"], name)
        self.assertEqual((self.f.watching.isChecked(), self.f.range.value(), self.f.tol.value(),
                          self.f.attack_key.currentData()), (True, 150, 7, key))
        for name, value in (("attack_range_px", 601), ("platform_tol_px", -1), ("attack_key", "nope"),
                            ("watching", "yes"), ("alert_topic", "x"), ("speed", 1)):
            self.assertFalse(self.cmd("settings.set", {"name": name, "value": value})["ok"], name)
        if getattr(self.c, "geometry_chk", None) is None:
            self.assertFalse(self.cmd("settings.set", {"name": "geometry", "value": True})["ok"])
        self.cmd("farm.start"); pump(self.running, 6)
        self.assertIn("stop farming first", self.cmd("settings.set", {"name": "attack_range_px", "value": 90})["detail"])
        self.cmd("farm.stop")

    def test_connect_disconnect_edges_and_save(self):
        self.assertTrue(self.cmd("capture.connect")["ok"]); pump(lambda: self.c.worker and self.c.worker.latest(), 6)
        self.assertIn("already", self.cmd("capture.connect")["detail"])
        self.cmd("farm.start"); pump(self.running, 6)
        self.assertIn("stop farming first", self.cmd("capture.disconnect")["detail"])
        self.cmd("farm.stop"); pump(lambda: not self.running(), 3)
        with mock.patch.object(self.f, "set_bound") as sb:               # the existing method, called as the Qt button
            self.assertTrue(self.cmd("edges.set", {"side": "left"})["ok"]); sb.assert_called_once_with("left")
        self.assertFalse(self.cmd("edges.set", {"side": "up"})["ok"])
        with mock.patch.object(self.f, "clear_bounds") as cb, mock.patch.object(self.f, "save") as sv:
            self.cmd("edges.clear"); self.cmd("farm.save"); cb.assert_called_once(); sv.assert_called_once()
        if self.c.worker is not None and self.c.worker.running:
            self.assertTrue(self.cmd("capture.disconnect")["ok"]); pump(lambda: not self.c.worker.running, 3)
            self.assertFalse(self.c.worker.running)
        self.kb.assert_not_called()


if __name__ == "__main__":
    unittest.main()
