"""Release 0.1.3, package W1: the onboarding wizard's annotated examples (tools/onboarding_examples.py).

Always (no game, no input, no source stills needed):
- every picture exists in webui/public/onboarding at its recorded size;
- every mark lies inside its picture's crop and the 800x600 Cosmic client;
- every manual calibration target the wizard uses has a correct example, every step an incorrect one;
- each mark meets the limits of the REAL code, imported, never copied: the head-size rule by running
  CalibrationFlow itself, the feet offset against auto_template.FEET_RANGE and the farm platform tolerance, the bars
  through perception.vitals.bar_percent, the minimap rectangle against perception.minimap MIN_W / MIN_H and
  config.validate, the title box inside maplib.TITLE_ROI.
On the lab desktop (the source stills present, their SHA-256 checked): each example does with the real code what it
shows (onboarding_examples.verify), and the committed pictures equal a fresh rendering."""
import unittest
from dataclasses import replace

import cv2
import numpy as np

from msbot import maplib
from msbot.calibration_flow import POINT_TARGETS, TARGET_KEYS, CalibrationFlow
from msbot.config import COSMIC_SIZE, MinimapConfig, Profile, VitalsConfig, validate
from msbot.farm.config import FarmConfig
from msbot.observation import Status
from msbot.perception.auto_template import FEET_RANGE
from msbot.perception.minimap import MIN_H, MIN_W
from msbot.perception.vitals import bar_percent
from tools import onboarding_examples as OE

MANUAL_TARGETS = ("char_left", "char_right", "char_feet", "char_name", "hp", "mp", "minimap", "marker")
STEPS = ("map", "appearance", "feet", "name", "bars")


def _inside(rect, box):
    return box[0] <= rect[0] < rect[2] <= box[2] and box[1] <= rect[1] < rect[3] <= box[3]


class TestAssets(unittest.TestCase):
    def test_every_picture_exists_at_its_size(self):
        for ex in OE.EXAMPLES:
            with self.subTest(ex.id):
                p = OE.OUT / f"{ex.id}.png"
                self.assertTrue(p.is_file(), p)
                img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
                self.assertIsNotNone(img)
                self.assertEqual((img.shape[1], img.shape[0]), ex.size)
                self.assertEqual(img.shape[2], 3)

    def test_no_stray_pictures(self):
        names = {p.stem for p in OE.OUT.glob("*")}
        self.assertEqual(names, {ex.id for ex in OE.EXAMPLES})

    def test_examples_are_well_formed(self):
        ids = [ex.id for ex in OE.EXAMPLES]
        self.assertEqual(len(ids), len(set(ids)))
        client = (0, 0) + tuple(COSMIC_SIZE)
        for ex in OE.EXAMPLES:
            with self.subTest(ex.id):
                self.assertIn(ex.source, OE.SOURCES)
                self.assertIn(ex.check, OE.CHECKS)
                self.assertIn(ex.target, TARGET_KEYS + ("map",))
                self.assertTrue(_inside(ex.crop, client))
                if ex.target in POINT_TARGETS:
                    self.assertIsNone(ex.rect)
                    x, y = ex.point
                    self.assertTrue(ex.crop[0] <= x < ex.crop[2] and ex.crop[1] <= y < ex.crop[3])
                else:
                    self.assertIsNone(ex.point)
                    self.assertTrue(_inside(ex.rect, ex.crop), (ex.rect, ex.crop))
                self.assertEqual(ex.ok, ex.id.endswith("_ok"))

    def test_every_manual_target_and_step_is_covered(self):
        for t in MANUAL_TARGETS:
            with self.subTest(t):
                self.assertTrue(any(ex.ok and ex.target == t for ex in OE.EXAMPLES), f"no correct example for {t}")
        for t in ("char_feet", "char_name", "hp", "mp", "minimap", "marker"):
            with self.subTest(t):
                self.assertTrue(any(not ex.ok and ex.target == t for ex in OE.EXAMPLES), f"no incorrect example: {t}")
        for s in STEPS:
            with self.subTest(s):
                self.assertTrue(any(ex.ok and ex.step == s for ex in OE.EXAMPLES))
        self.assertTrue(any(not ex.ok and ex.step == "appearance" for ex in OE.EXAMPLES))
        self.assertTrue(any(ex.ok and ex.target == "map" for ex in OE.EXAMPLES))


class TestMarksAgainstTheRealLimits(unittest.TestCase):
    """Without the source stills: the marks against the real code's rules."""

    def test_head_boxes_through_the_flow_size_rule(self):
        noise = np.random.default_rng(0).integers(0, 256, (COSMIC_SIZE[1], COSMIC_SIZE[0], 3), dtype=np.uint8)
        for ex in OE.EXAMPLES:
            if ex.target not in ("char_left", "char_right"):
                continue
            with self.subTest(ex.id):
                fl = CalibrationFlow(Profile(), noise)
                fl.select_rect(*ex.rect)
                said = fl.apply(ex.target)
                # the size refusal is the only refusal on a noise frame (no monster, no other template)
                self.assertEqual(said.error, ex.check == "flow_refused", said.text)

    def test_feet_offsets(self):
        head = {ex.source: ex.rect for ex in OE.EXAMPLES if ex.ok and ex.target in ("char_left", "char_right")}
        ok = [ex for ex in OE.EXAMPLES if ex.check == "feet_ok"]
        self.assertTrue(ok)
        good = ok[0].point[1] - head[ok[0].source][1]          # the flow: click y - the recognised head box top
        tol = FarmConfig().platform_tol_px
        for ex in OE.EXAMPLES:
            if ex.target != "char_feet":
                continue
            with self.subTest(ex.id):
                off = ex.point[1] - head[ex.source][1]
                if ex.check == "feet_ok":
                    self.assertTrue(FEET_RANGE[0] <= off <= FEET_RANGE[1], off)
                elif ex.check == "feet_at_head":
                    self.assertLess(off, FEET_RANGE[0])
                else:
                    self.assertEqual(ex.check, "feet_too_low")
                    self.assertTrue(FEET_RANGE[0] <= off <= FEET_RANGE[1], off)
                    self.assertGreater(off - good, tol)

    def test_bar_rectangles(self):
        for ex in OE.EXAMPLES:
            if ex.target not in ("hp", "mp"):
                continue
            with self.subTest(ex.id):
                validate(Profile(vitals=VitalsConfig(**{f"{ex.target}_rect": tuple(ex.rect)})))
                if ex.ok:                       # the reader takes this rectangle: a full bar painted there reads 100 %
                    f = np.zeros((COSMIC_SIZE[1], COSMIC_SIZE[0], 3), np.uint8)
                    x1, y1, x2, y2 = ex.rect
                    f[y1:y2, x1:x2] = (0, 0, 220) if ex.target == "hp" else (230, 60, 30)
                    obs, st, det = bar_percent(f, ex.rect, ex.target)
                    self.assertEqual(st, Status.OK, det)
                    self.assertEqual(obs.percent, 100.0)

    def test_minimap_rectangles_and_title(self):
        for ex in OE.EXAMPLES:
            with self.subTest(ex.id):
                if ex.target == "minimap":
                    validate(Profile(minimap=replace(MinimapConfig(), manual_rect=tuple(ex.rect), mode="manual")))
                    if ex.ok:
                        self.assertGreaterEqual(ex.rect[2] - ex.rect[0], MIN_W)
                        self.assertGreaterEqual(ex.rect[3] - ex.rect[1], MIN_H)
                if ex.target == "map":
                    self.assertTrue(_inside(ex.rect, maplib.TITLE_ROI))


class TestOnTheSourceStills(unittest.TestCase):
    """The lab desktop only: the source stills are outside the repository (their paths and SHA-256 are recorded)."""

    @classmethod
    def setUpClass(cls):
        cls.frames = OE.load_sources()
        if cls.frames is None:
            raise unittest.SkipTest(f"source stills not found under {OE.SOURCE_ROOT}")

    def test_each_example_does_what_it_shows(self):
        for ex in OE.EXAMPLES:
            with self.subTest(ex.id):
                passed, detail = OE.verify(ex, self.frames)
                self.assertTrue(passed, detail)

    def test_committed_pictures_equal_a_fresh_rendering(self):
        for ex in OE.EXAMPLES:
            with self.subTest(ex.id):
                img = cv2.imread(str(OE.OUT / f"{ex.id}.png"), cv2.IMREAD_COLOR)
                self.assertTrue(np.array_equal(img, OE.render(ex, self.frames)))


if __name__ == "__main__":
    unittest.main()
