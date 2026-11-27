"""Display-only map-title confirmation for the lab geometry layer (msbot.title_check; F1/F2 2026-11-27)."""
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

from msbot import maplib as M
from msbot import title_check as TC

ROOT = Path(__file__).resolve().parent.parent
T1 = cv2.imread(str(ROOT / "maps" / "henesys_hunting_ground_1" / "title.png"))      # "Henesys Hunting Ground I"
T2 = np.concatenate([T1, T1[:, -12:]], axis=1)                                          # "... I" + one more letter
AT = (60, 40)


def screen(title=T1, scale=1.0, clip=None):
    """A game frame whose minimap header (filled with the title's own background colour) shows `title`."""
    f = np.full((600, 800, 3), 40, np.uint8)
    bg = T1[0, 0]
    f[AT[1] - 6:AT[1] + T1.shape[0] + 6, AT[0] - 10:AT[0] + T2.shape[1] + 40] = bg
    if title is not None:
        t = title.astype(np.float32) * scale
        if clip is not None:
            t = np.minimum(t, clip)
        h, w = title.shape[:2]; f[AT[1]:AT[1] + h, AT[0]:AT[0] + w] = np.clip(t, 0, 255).astype(np.uint8)
    return f


TITLES = [("hhg1", T1), ("hhg2", T2)]


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class TestObservation(unittest.TestCase):
    def test_hhg1_screen_is_hhg1_and_the_longer_hhg2_title_is_rejected_by_missing_letters(self):
        o = {x.id: x for x in TC.observe(screen(T1), TITLES)}
        self.assertGreaterEqual(o["hhg2"].score, M.TITLE_MIN)               # the old matcher alone would accept it
        self.assertGreater(o["hhg2"].missing, 0)
        self.assertEqual(TC.decide(o.values())[:2], ("MATCH", "hhg1"))

    def test_hhg2_screen_is_hhg2_and_the_shorter_hhg1_title_continues(self):
        o = {x.id: x for x in TC.observe(screen(T2), TITLES)}
        self.assertTrue(o["hhg1"].continues)
        self.assertEqual(TC.decide(o.values())[:2], ("MATCH", "hhg2"))

    def test_brightness_boundary_uses_the_existing_white_level(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1, clip=M.TITLE_WHITE), TITLES))[0], "MATCH")       # 250
        st, mid, why = TC.decide(TC.observe(screen(T1, clip=M.TITLE_WHITE - 1), TITLES))                   # 249
        self.assertEqual((st, mid), ("UNRELIABLE", None)); self.assertIn("transition", why)

    def test_fading_and_loading_frames_are_never_identified(self):
        for scale in (0.97, 0.8, 0.5, 0.2):                                 # fade out / loading dark frames
            o = TC.observe(screen(T2, scale=scale), TITLES)
            self.assertTrue(any(x.matches for x in o), scale)               # the matcher still "sees" a title ...
            self.assertEqual(TC.decide(o)[0], "UNRELIABLE", scale)          # ... but it is not trusted
        self.assertEqual(TC.decide(TC.observe(np.zeros((600, 800, 3), np.uint8), TITLES))[0], "NONE")
        self.assertEqual(TC.decide(TC.observe(screen(None), TITLES))[0], "NONE")

    def test_two_identical_titles_are_ambiguous(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1), [("a", T1), ("b", T1.copy())]))[:2], ("AMBIGUOUS", None))

    def test_title_band_stays_inside_the_title_roi_and_finds_the_same_title(self):
        f = screen(T1); band = TC.title_roi((40, 80, 190, 200), f.shape)
        X1, Y1, X2, Y2 = M.TITLE_ROI
        self.assertTrue(X1 <= band[0] < band[2] <= X2 and Y1 <= band[1] < band[3] <= Y2)
        self.assertEqual(TC.decide(TC.observe(f, TITLES, band))[:2], TC.decide(TC.observe(f, TITLES))[:2])
        self.assertEqual(TC.decide(TC.observe(f, TITLES, TC.title_roi((40, 300, 190, 420), f.shape)))[0], "NONE")

    def test_missing_template_or_tiny_frame(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1), [("x", None)]))[0], "NONE")
        self.assertEqual(TC.decide(TC.observe(np.zeros((5, 5, 3), np.uint8), TITLES))[0], "NONE")


class TestConfirmation(unittest.TestCase):
    def setUp(self):
        self.clk = Clock(); self.c = TC.TitleConfirmer(clock=self.clk)

    def step(self, frame, dt=TC.CHECK_S):
        self.clk.t += dt
        return self.c.update(frame, TITLES)

    def test_needs_two_agreeing_checks(self):
        self.assertEqual(self.step(screen(T1)).status, "PENDING")
        self.assertFalse(self.c.state.verified)
        self.assertEqual(self.step(screen(T1), 0.1).status, "PENDING")       # < CHECK_S: no second check yet
        st = self.step(screen(T1), TC.CHECK_S)
        self.assertEqual((st.status, st.map_id), ("VERIFIED", "hhg1"))

    def test_stale_identity_dropped_on_the_first_failing_check_after_at_most_check_s(self):
        self.step(screen(T1)); self.step(screen(T1)); self.assertTrue(self.c.state.verified)
        self.assertTrue(self.step(screen(T1, scale=0.6), 0.2).verified)     # detection delay: not checked yet
        st = self.step(screen(T1, scale=0.6), TC.CHECK_S - 0.2)             # the check: dropped immediately
        self.assertEqual((st.status, st.map_id), ("UNRELIABLE", None))
        self.assertEqual(self.step(screen(T1)).status, "PENDING")           # back: needs 2 checks again
        self.assertTrue(self.step(screen(T1)).verified)

    def test_map_change_hhg1_to_hhg2_never_verifies_the_old_map_on_the_new_screen(self):
        self.step(screen(T1)); self.step(screen(T1))
        st = self.step(screen(T2))
        self.assertEqual((st.status, st.map_id), ("PENDING", "hhg2"))
        self.assertEqual((self.step(screen(T2)).status, self.c.state.map_id), ("VERIFIED", "hhg2"))

    def test_no_frame_resets_at_once(self):
        self.step(screen(T1)); self.step(screen(T1))
        self.assertEqual(self.c.update(None, TITLES).status, "NONE")


class TestDisplayOnly(unittest.TestCase):
    def test_no_decision_or_safety_module_uses_title_check(self):
        src = ROOT / "msbot"
        for f in list((src / "farm").glob("*.py")) + [src / "engine.py", src / "maplib.py", src / "capture.py",
                                                       src / "ui" / "farm_panel.py", src / "maps_app.py"]:
            self.assertNotIn("title_check", f.read_text(encoding="utf-8"), f.name)

    def test_lab_window_confirms_geometry_with_title_check(self):
        import shutil, tempfile
        from msbot.config import ConfigStore
        from tests.test_farm_ui import _Base  # noqa: F401  (QApplication)
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            w = MainWindow(st); self.addCleanup(w.close)
        clk = Clock(); w.geo_title.clock = clk; w.geometry.run_async = False; w.geometry.set_enabled(True)
        pack = SimpleNamespace(id="henesys_hunting_ground_1", title=T1)
        mm = SimpleNamespace(rect=(40, 80, 190, 200))                        # minimap below the title at AT
        r = lambda img, m=mm: SimpleNamespace(image=img, obs=SimpleNamespace(minimap=m))     # noqa: E731
        with mock.patch.object(w.farm, "expected_map", return_value=pack):
            clk.t += 1; _, text = w._geometry_for(r(screen(T1)))
            self.assertIn("map not confirmed", text); self.assertIn("PENDING", text)          # 1st check only
            clk.t += 1; _, text = w._geometry_for(r(screen(T1)))
            self.assertNotIn("map not confirmed", text)                      # title VERIFIED -> alignment stage
            clk.t += 1; _, text = w._geometry_for(r(screen(T1, scale=0.6)))
            self.assertIn("map not confirmed", text); self.assertIn("UNRELIABLE", text)
            clk.t += 1; _, text = w._geometry_for(r(screen(T1), None))
            self.assertIn("minimap not found", text); self.assertFalse(w.geo_title.state.verified)


if __name__ == "__main__":
    unittest.main()
