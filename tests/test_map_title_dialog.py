"""Self-service map-title calibration DIALOG (lab only, display only) driving msbot.map_titles. Lossless fixtures from
existing frames; a fake capture; temp catalog + temp store."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_farm_ui import _Base  # noqa: F401,E402  (QApplication)
from tests.test_map_titles import HHG1, HHG2, HHG3, MG, META, T, Base, fx, title_rect  # noqa: E402
from msbot.ui.map_title_dialog import CAUTION, MapTitleDialog  # noqa: E402


class FakeCapture:
    def __init__(self, *names):
        self.names = list(names); self.i = 0

    def __call__(self):
        n = self.names[min(self.i, len(self.names) - 1)]; self.i += 1
        frame, rect, _ = fx(n)
        return frame, rect, 100.0 + 0.3 * self.i                 # like the app: capture time of each grab


class TestDialog(Base):
    builtin = (HHG1,)                                       # HHG II is calibrated through the dialog

    def dialog(self, *names):
        self.changed = 0
        d = MapTitleDialog(self.cat, self.store, FakeCapture(*names), on_change=self._changed)
        d.sleep = lambda s: None; d.ask = lambda *a: True; self.addCleanup(d.close)
        return d

    def _changed(self):
        self.changed += 1; self.cat.reload_titles()

    def rough(self, name, mid):
        frame, rect, _ = fx(name); x1, y1, x2, y2 = title_rect(frame, rect, T[mid])
        return (x1 - 3, y1 - 2, x2 - 2, y2 + 2)                # a loose user drag around the map-name line

    def test_full_flow_search_grab_select_check_confirm(self):
        d = self.dialog("hhg2_a", "hhg2_a", "hhg2_b", "hhg2_a", "hhg2_b", "hhg2_b")
        d.search.setText("henesys hunting ground ii")
        self.assertTrue(d.select(HHG2)); self.assertIn("Henesys Hunting Ground II", d.map_status.text())
        self.assertFalse(d.check_btn.isEnabled())
        self.assertTrue(d.grab_frame()); d.set_selection(self.rough("hhg2_a", HHG2))
        r = d.check(); self.assertTrue(r.ok, r.reasons)
        self.assertIn("PENDING", d.results.toPlainText()); self.assertIn("PASS geometry alignment", d.results.toPlainText())
        self.assertFalse(d.use_btn.isEnabled())                 # explicit confirmation needed
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1])        # pending is not used
        d.confirm_chk.setChecked(True); self.assertTrue(d.use_btn.isEnabled())
        c = d.live_confirm(); self.assertTrue(c.ok, c.reasons)
        self.assertEqual(self.changed, 1); self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1, HHG2])
        self.assertIn("calibrated (v", d.table.item(0, 4).text())

    def test_caution_is_shown_and_never_claims_proof(self):
        d = self.dialog("hhg2_a")
        self.assertIn("do NOT prove", d.caution.text()); self.assertEqual(d.caution.text(), CAUTION)

    def test_wrong_map_selection_is_not_saved_for_use(self):
        d = self.dialog("hhg2_a")
        d.search.setText("mushroom garden"); self.assertTrue(d.select(MG))
        d.grab_frame(); d.set_selection(self.rough("hhg2_a", HHG2))
        r = d.check(); self.assertFalse(r.ok)
        self.assertIn("FAIL geometry alignment", d.results.toPlainText()); self.assertIsNone(d.pending)
        self.assertFalse(d.confirm_chk.isEnabled()); self.assertFalse(d.use_btn.isEnabled())

    def test_map_without_geometry_cannot_be_calibrated(self):
        d = self.dialog("hhg1_a")
        d.search.setText("henesys hunting ground iii"); self.assertTrue(d.select(HHG3))
        self.assertIn("cannot be calibrated", d.map_status.text()); self.assertFalse(d.grab_btn.isEnabled())

    def test_live_check_failure_keeps_nothing_active(self):
        d = self.dialog("hhg2_a", "hhg2_fade")                  # the live frames are a fade
        d.search.setText(HHG2); d.select(HHG2); d.grab_frame(); d.set_selection(self.rough("hhg2_a", HHG2))
        self.assertTrue(d.check().ok); d.confirm_chk.setChecked(True)
        self.assertFalse(d.live_confirm().ok); self.assertEqual(self.store.active("cosmic"), {})

    def test_recalibration_and_deletion(self):
        frames = ("hhg2_a",) + ("hhg2_a", "hhg2_b") * 6
        d = self.dialog(*frames)
        for _ in range(2):                                      # calibrate, then recalibrate
            d.search.setText(HHG2); d.select(HHG2); d.grab_frame(); d.set_selection(self.rough("hhg2_a", HHG2))
            d.check(); d.confirm_chk.setChecked(True); self.assertTrue(d.live_confirm().ok)
        states = [v["state"] for v in self.store.record("cosmic", HHG2)["versions"]]
        self.assertEqual(states, ["recalibrated", "confirmed"])
        self.assertTrue(d.delete_btn.isEnabled()); self.assertTrue(d.delete())
        self.assertEqual(self.store.active("cosmic"), {}); self.assertEqual(self.changed, 3)

    def test_no_frame_without_a_located_minimap(self):
        d = MapTitleDialog(self.cat, self.store, lambda: None); self.addCleanup(d.close)
        d.select(HHG2) or (d.search.setText(HHG2), d.select(HHG2))
        self.assertFalse(d.grab_frame()); self.assertIn("No frame", d.results.toPlainText())


class TestWindows(unittest.TestCase):
    def window(self, lab):
        import shutil, tempfile
        from pathlib import Path
        from msbot.config import ConfigStore
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        env = {"MSBOT_LAB": "1"} if lab else {}
        with mock.patch.dict(os.environ, env, clear=False):
            if not lab:
                os.environ.pop("MSBOT_LAB", None)
            w = MainWindow(st); self.addCleanup(w.close)
        return w

    def test_only_the_lab_window_offers_title_calibration(self):
        self.assertTrue(hasattr(self.window(True), "map_title_btn"))
        w = self.window(False)
        self.assertFalse(hasattr(w, "map_title_btn")); self.assertIsNone(w.calibrate_map_title())


if __name__ == "__main__":
    unittest.main()
