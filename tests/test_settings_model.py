"""Phase 3 settings model: UI-independent, validated, notifying, owner-thread writes; the existing Qt widgets are bound
two-way so the controller reads exactly what the widgets show. Offline, no game, no input."""
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.settings_model import MODES, SPEC, SettingsModel  # noqa: E402
from tests.test_modern_ui import HAVE  # noqa: E402

if HAVE:
    from msbot.config import ConfigStore
    from msbot.ui.main_window import MainWindow
    from tests import synthetic as S
    from tests.test_ui import Loop


class Model(unittest.TestCase):
    def test_values_validation_and_notification(self):
        m = SettingsModel(); got = []
        m.subscribe(lambda *a: got.append(a))
        self.assertEqual(set(m.values()), set(SPEC)); self.assertEqual(m.mode, "dry_run")
        self.assertTrue(m.set("mode", "attack", source="x")); self.assertEqual(got, [("mode", "attack", "x")])
        self.assertFalse(m.set("mode", "attack")); self.assertEqual(len(got), 1)            # equal -> no-op
        for name, bad in (("mode", "fly"), ("watching", 1), ("attack_range_px", 4), ("attack_range_px", 601),
                          ("platform_tol_px", True), ("attack_key", ""), ("alert_topic", None)):
            with self.assertRaises(ValueError):
                m.set(name, bad)
        with self.assertRaises(KeyError):
            m.set("speed", 1)
        self.assertEqual(m.mode, "attack"); self.assertEqual(sorted(MODES), sorted(("dry_run", "movement_only", "attack",
                                                                                  "smart_patrol", "smart_patrol_dry")))

    def test_threads_and_failing_subscriber(self):
        m = SettingsModel(); err, ok = [], []
        m.subscribe(lambda *a: 1 / 0); m.subscribe(lambda *a: ok.append(a))
        m.set("watching", True); self.assertEqual(len(ok), 1)                               # isolated
        th = threading.Thread(target=lambda: err.append(self._try(lambda: m.set("watching", False))))
        th.start(); th.join(); self.assertEqual(err, [True]); self.assertTrue(m.watching)
        seen = []
        th = threading.Thread(target=lambda: seen.append(m.values()["watching"])); th.start(); th.join()
        self.assertEqual(seen, [True])                                                       # reads from any thread

    @staticmethod
    def _try(f):
        try:
            f(); return False
        except RuntimeError:
            return True


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class Bound(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = MainWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(self.w.close)
        self.f = self.w.farm; self.m = self.w.settings_model
        # the app's own modal notice when the on-game overlay cannot be created (always so on the offscreen test
        # platform) would block the test run: record it instead
        from unittest import mock
        pt = mock.patch("msbot.ui.qt_requests.QMessageBox.information"); self.info = pt.start(); self.addCleanup(pt.stop)
        self.assertIs(self.f.settings_model, self.m)

    def widgets(self):
        f, w = self.f, self.w
        return {"mode": f.mode.currentData(), "watching": f.watching.isChecked(), "attack_key": f.attack_key.currentData(),
                "attack_range_px": f.range.value(), "platform_tol_px": f.tol.value(), "alert_topic": f.alert_topic.text(),
                "overlay": w.overlay_chk.isChecked()}

    def test_model_equals_the_widgets_both_ways(self):
        v = self.m.values(); self.assertEqual({k: v[k] for k in self.widgets()}, self.widgets())    # initial
        f = self.f
        f.mode.setCurrentIndex(2); f.watching.setChecked(True); f.range.setValue(77); f.tol.setValue(9)
        f.attack_key.setCurrentIndex(3); f.alert_topic.setText("abc"); self.w.overlay_chk.setChecked(False)
        v = self.m.values(); self.assertEqual({k: v[k] for k in self.widgets()}, self.widgets())    # widget -> model
        self.assertEqual((v["mode"], v["attack_range_px"], v["alert_topic"], v["overlay"]), ("attack", 77, "abc", False))
        for name, val in (("mode", "movement_only"), ("watching", False), ("attack_range_px", 200), ("platform_tol_px", 0),
                          ("attack_key", f.attack_key.itemData(1)), ("alert_topic", "xyz"), ("overlay", True)):
            self.m.set(name, val)                                                              # model -> widget
        v = self.m.values(); self.assertEqual({k: v[k] for k in self.widgets()}, self.widgets())
        self.assertEqual(f._current_cfg().attack_range_px, 200); self.assertEqual(f._current_cfg().platform_tol_px, 0)

    def test_start_gates_read_the_same_values(self):
        """The safety gates in start_farm now read the model: with the widget unticked, Walk only is refused exactly
        as before (screenshot source -> refused even earlier, at the live-window check)."""
        f = self.f; warns = []; f.warn = warns.append
        self.w.start()
        from tests.test_ui import pump
        pump(lambda: self.w.worker.latest() is not None, 5)
        f.mode.setCurrentIndex(1)                                              # Walk only, from the widget
        self.assertEqual(self.m.mode, "movement_only")
        f.start_farm(); self.assertIsNone(f.loop)
        self.assertTrue(any("live game window" in t for t in warns))            # file source: never any input
        f.mode.setCurrentIndex(0); self.assertTrue(f._lab_read_only() in (True, False))
        self.w.stop()

    def test_overlay_refusal_keeps_the_model_in_step(self):
        class Refuse:
            def prepare(self):
                return False

            def deleteLater(self):
                pass
        self.w.overlay_factory = Refuse
        n = self.info.call_count
        self.w.overlay_chk.setChecked(False); self.w.overlay_chk.setChecked(True)   # refused, signals blocked
        self.assertEqual(self.info.call_count, n + 1)                            # the same notice as before the change
        self.assertFalse(self.w.overlay_chk.isChecked()); self.assertFalse(self.m.overlay)


if __name__ == "__main__":
    unittest.main()
