"""Map Calibration wizard (modern UI; lab only; display only) over the validated backend msbot.map_titles.
Lossless fixtures from existing frames, a fake capture, temp catalog + temp store."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_farm_ui import _Base  # noqa: F401,E402  (QApplication)
from tests.test_map_titles import HHG1, HHG2, HHG3, MG, T, Base, fx, title_rect  # noqa: E402
from msbot.ui.modern.map_title_wizard import IDENTITY_NOTE, MapTitleWizard, summarize  # noqa: E402


class FakeCapture:
    def __init__(self, *names):
        self.names = list(names); self.i = 0

    def __call__(self):
        n = self.names[min(self.i, len(self.names) - 1)]; self.i += 1
        frame, rect, _ = fx(n)
        return frame, rect, 100.0 + 0.3 * self.i               # like the app: capture time of each grab


def rough(name, mid):
    frame, rect, _ = fx(name); x1, y1, x2, y2 = title_rect(frame, rect, T[mid])
    return (x1 - 4, y1 - 3, x2 - 2, y2 + 3)                     # a loose user drag around the map-name line


class TestWizard(Base):
    builtin = (HHG1,)                                           # HHG II is calibrated through the wizard

    def wizard(self, *names):
        self.changed = 0
        w = MapTitleWizard(self.cat, self.store, FakeCapture(*names), on_change=self._changed)
        w.sleep = lambda s: None; self.addCleanup(w.close)
        return w

    def _changed(self):
        self.changed += 1; self.cat.reload_titles()

    def ids(self, w):
        return [w.table.item(i, 0).data(0x0100) for i in range(w.table.rowCount())]

    def capture_and_check(self, w, mid=HHG2, frame="hhg2_a"):
        w.select_map(mid); w.next_step(); self.assertTrue(w.grab_frame()); w.set_selection(rough(frame, HHG2))
        return w.check()

    def test_happy_path_three_steps_and_live_verification(self):
        w = self.wizard("hhg2_a", "hhg2_a", "hhg2_b", "hhg2_a", "hhg2_b", "hhg2_b")
        self.assertEqual(w.pages.currentIndex(), 0); self.assertFalse(w.next1.isEnabled())
        w.search.setText("henesys hunting ground ii"); self.assertEqual(self.ids(w), [HHG2])
        w.select_map(HHG2); self.assertTrue(w.next1.isEnabled()); w.next_step()
        self.assertEqual(w.pages.currentIndex(), 1); self.assertFalse(w.check_btn.isEnabled())
        self.assertFalse(w.next2.isEnabled())                   # nothing checked yet
        w.grab_frame(); w.set_selection(rough("hhg2_a", HHG2)); self.assertTrue(w.check_btn.isEnabled())
        r = w.check(); self.assertTrue(r.ok, r.reasons)
        self.assertEqual([ok for _, ok, _ in summarize(r)], [True] * 4)
        self.assertIn("ready for live verification", w.verdict_title.text())
        w.next_step(); self.assertEqual(w.pages.currentIndex(), 2)
        self.assertEqual(w.state_title.text(), "Ready for live verification")          # not a success yet
        self.assertFalse(w.save_btn.isEnabled())                                      # explicit confirmation first
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1])           # pending: not used
        w.confirm.setChecked(True); self.assertTrue(w.save_btn.isEnabled())
        c = w.verify_and_save(); self.assertTrue(c.ok, c.reasons)
        self.assertEqual(w.state_title.text(), "Calibration saved"); self.assertEqual(self.changed, 1)
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1, HHG2])
        self.assertFalse(w.save_btn.isVisible() and w.save_btn.isEnabled())
        w.restart(); self.assertEqual(w.pages.currentIndex(), 0); self.assertIsNone(w.mid)

    def test_filters_default_to_maps_with_geometry(self):
        w = self.wizard("hhg1_a")
        self.assertEqual(w.filter, "geometry")
        self.assertEqual(sorted(self.ids(w)), self.cat.valid())                    # every map with geometry, not 4,416 names
        w.search.setText("henesys hunting"); self.assertEqual(self.ids(w), [HHG1, HHG2])
        w.set_filter("all"); self.assertEqual(self.ids(w), [HHG1, HHG2, HHG3])
        w.select_map(HHG3); self.assertTrue(w.next1.isEnabled())                          # R-B8: title-only calibration
        self.assertIn("No geometry for this map", w.select_note.text())
        self.assertEqual(w.info_geo.text(), "Geometry: None (title only)")
        w.next_step(); self.assertEqual(w.pages.currentIndex(), 1)
        self.assertIn("title only", w.facts["geo"].text()); self.assertIn("no geometry", w.confirm_text.text())
        w.go(0)
        w.set_filter("todo"); self.assertEqual(self.ids(w), [HHG2])                       # HHG I is built in
        w.set_filter("done"); self.assertEqual(self.ids(w), [HHG1])
        w.search.setText(""); w.set_filter("all"); self.assertEqual(w.table.rowCount(), 200)
        self.assertIn("refine the search", w.count.text())

    def test_stale_results_are_invalidated(self):
        w = self.wizard("hhg2_a", "hhg2_b")
        self.assertTrue(self.capture_and_check(w).ok); self.assertTrue(w.next2.isEnabled())
        w.set_selection(rough("hhg2_a", HHG2)); self.assertIsNone(w.result); self.assertFalse(w.next2.isEnabled())
        w.check(); w.grab_frame(); self.assertIsNone(w.sel); self.assertIsNone(w.result)        # new frame
        w.set_selection(rough("hhg2_b", HHG2)); w.check(); w.go(0); w.select_map(HHG1)       # another map
        self.assertIsNone(w.frame); self.assertIsNone(w.result)
        w.go(2); self.assertEqual(w.pages.currentIndex(), 0)                                  # step 3 needs a check

    def test_wrong_map_shows_a_clear_error_and_cannot_be_saved(self):
        w = self.wizard("hhg2_a")
        r = self.capture_and_check(w, mid=MG); self.assertFalse(r.ok)
        groups = dict((g, ok) for g, ok, _ in summarize(r))
        # HHG II has no title yet, so nothing conflicts with it: the geometry check is what rejects this selection
        self.assertTrue(groups["Conflicting titles"]); self.assertFalse(groups["Geometry alignment"])
        self.assertEqual(w.verdict_title.text(), "Not ready")
        self.assertFalse(w.next2.isEnabled()); self.assertIn("did not pass", w.next2.toolTip())   # Next blocked
        w.next_step(); self.assertEqual(w.pages.currentIndex(), 1); w.go(2); self.assertEqual(w.pages.currentIndex(), 1)
        self.assertFalse(w.save_btn.isEnabled())

    def test_usable_at_800x600(self):
        w = self.wizard("hhg2_a", "hhg2_a", "hhg2_b", "hhg2_a", "hhg2_b", "hhg2_b")
        w.resize(800, 560); w.show(); self.assertTrue(w.compact)
        self.assertTrue(w.minimumWidth() <= 800 and w.minimumHeight() <= 560)
        self.assertTrue(all(f.isHidden() for f in w.left_cards))                  # step 2 info becomes one line
        self.assertTrue(self.capture_and_check(w).ok); self.assertFalse(w.info_compact.isHidden())
        self.assertIn("Henesys Hunting Ground II", w.info_compact.text())
        w.next_step(); w.confirm.setChecked(True); self.assertTrue(w.verify_and_save().ok)
        w.resize(1280, 800); self.assertFalse(w.compact); self.assertFalse(any(f.isHidden() for f in w.left_cards))

    def test_layout_keeps_validation_and_buttons_visible(self):
        """C1: the Validation scroll area leaves room for its vertical scroll bar (no clipped card); C2: the geometry
        preview never grows its own size hint from its picture (no footer pushed out of the window)."""
        import numpy as np
        from PySide6.QtWidgets import QApplication
        w = self.wizard("hhg2_a", "hhg2_a", "hhg2_b", "hhg2_a", "hhg2_b", "hhg2_b")
        for size in ((1750, 820), (800, 560)):
            w.resize(*size); w.show(); QApplication.processEvents()
            sa = w.check_scroll
            self.assertGreaterEqual(sa.minimumWidth(), w.check_card.minimumWidth() + sa.verticalScrollBar().sizeHint().width())
        hint = w.preview.minimumSizeHint()
        w.preview.set(np.zeros((400, 900, 3), np.uint8), True)
        for k in range(3):
            w.preview.resize(900 + 50 * k, 600); QApplication.processEvents()
        self.assertEqual(w.preview.minimumSizeHint(), hint); self.assertEqual(w.preview.sizeHint(), hint)
        self.assertTrue(self.capture_and_check(w).ok); w.next_step(); w.confirm.setChecked(True)
        w.resize(1750, 820); QApplication.processEvents()
        for b in (w.save_btn, w.close_btn):
            self.assertLessEqual(b.mapTo(w, b.rect().bottomRight()).x(), w.width())        # fully inside the window

    def test_failed_live_verification_keeps_the_existing_calibration(self):
        w = self.wizard("hhg2_a", "hhg2_a", "hhg2_b", "hhg2_a", "hhg2_b", "hhg2_b",          # calibrate
                        "hhg2_a", "hhg2_fade")                                                   # recalibrate: fade
        self.capture_and_check(w); w.next_step(); w.confirm.setChecked(True); self.assertTrue(w.verify_and_save().ok)
        w.restart(); self.capture_and_check(w); w.next_step(); w.confirm.setChecked(True)
        self.assertFalse(w.verify_and_save().ok)
        self.assertEqual(w.state_title.text(), "Live verification failed")
        self.assertIn("existing calibration is unchanged", w.state_text.text())
        self.assertEqual(list(self.store.active("cosmic")), [HHG2])

    def test_delete_needs_confirmation(self):
        w = self.wizard(*(("hhg2_a",) + ("hhg2_a", "hhg2_b") * 3))
        self.capture_and_check(w); w.next_step(); w.confirm.setChecked(True); w.verify_and_save(); w.go(0)
        self.assertTrue(w.delete_btn.isEnabled())
        w.ask = lambda *a: False; self.assertFalse(w.delete_calibration()); self.assertEqual(list(self.store.active("cosmic")), [HHG2])
        w.ask = lambda *a: True; self.assertTrue(w.delete_calibration()); self.assertEqual(self.store.active("cosmic"), {})
        self.assertFalse(w.delete_btn.isEnabled())

    def test_identity_warning_and_no_frame_message(self):
        self.assertIn("cannot prove", IDENTITY_NOTE)
        w = MapTitleWizard(self.cat, self.store, lambda: None); self.addCleanup(w.close)
        w.select_map(HHG2); w.next_step(); self.assertFalse(w.grab_frame())
        self.assertEqual(w.verdict_title.text(), "No game frame")


class TestWindows(unittest.TestCase):
    def window(self, lab):
        import shutil, tempfile
        from pathlib import Path
        from msbot.config import ConfigStore
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"} if lab else {}, clear=False):
            if not lab:
                os.environ.pop("MSBOT_LAB", None)
            w = MainWindow(st); self.addCleanup(w.close)
        return w

    def test_only_the_lab_window_offers_map_calibration(self):
        self.assertTrue(hasattr(self.window(True), "map_title_btn"))
        w = self.window(False)
        self.assertFalse(hasattr(w, "map_title_btn")); self.assertIsNone(w.calibrate_map_title())


if __name__ == "__main__":
    unittest.main()
