"""L1 (2026-12-02): partly covered head tracking (msbot/perception/character._track_partial + the engine's bound).

Real fixtures: tests/fixtures/real/head_occlusion - crops of the live T2 recording (FSoE platform 14, beside ladder
rope 2) where the ladder rail is drawn IN FRONT of the head: the full template falls to ~0.6, the uncovered half
still matches 0.99+. Head boxes in labels.json were measured with the left half of the right-facing template and
checked visually. Uses the lab profile's own head templates (skipped without data_lab)."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import engine as E  # noqa: E402
from msbot.capture import Frame, check_image  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.observation import PlayerObs, Status  # noqa: E402
from msbot.perception import character as CH  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "real" / "head_occlusion"
LAB = Path(__file__).resolve().parent.parent / "data_lab"


def lab_profile():
    store = ConfigStore(LAB)
    return store.load_profile(store.load_app()["active_profile"])[0]


@unittest.skipUnless((FIX / "labels.json").exists() and LAB.exists(), "occlusion fixtures or lab profile missing")
class TestPartialHead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = lab_profile()
        cls.labels = json.loads((FIX / "labels.json").read_text(encoding="utf-8"))

    def img(self, name):
        return cv2.imread(str(FIX / name))

    def centre(self, name):
        x, y = self.labels[name]["head_box_xy"]
        return x + 7.5, y + 7.5

    def test_the_covered_head_is_missed_without_and_found_with_partial_tracking(self):
        prev = "t205_7.png"
        for name in ("t206_0.png", "t206_5.png", "t207_4.png", "t208_5.png"):
            f, near = self.img(name), self.centre(prev)
            with self.subTest(frame=name):
                p0, st0, _ = CH.detect_character(f, self.p, near)                      # before: lost
                self.assertEqual(st0, Status.NOT_FOUND)
                p1, st1, det = CH.detect_character(f, self.p, near, track_r=60, partial=True)
                self.assertEqual(st1, Status.OK, det)
                self.assertIn("tracked", det); self.assertIn("partly covered", det)
                x, y = self.labels[name]["head_box_xy"]
                self.assertLessEqual(abs(p1.box[0] - x), 1); self.assertLessEqual(abs(p1.box[1] - y), 1)
                self.assertEqual(p1.facing, "right")
            prev = name

    def test_an_uncovered_head_is_unchanged_by_partial_tracking(self):
        f = self.img("t205_7.png"); near = self.centre("t205_7.png")
        a = CH.detect_character(f, self.p, near)
        b = CH.detect_character(f, self.p, near, partial=True)
        self.assertEqual(a, b); self.assertEqual(a[1], Status.OK); self.assertNotIn("tracked", a[2])

    def test_an_erased_head_is_not_found(self):
        for name in ("t206_5.png", "t207_4.png"):
            f = self.img(name).copy(); x, y = self.labels[name]["head_box_xy"]
            m = np.zeros(f.shape[:2], np.uint8); m[y - 4:y + 19, x - 4:x + 19] = 255
            f = cv2.inpaint(f, m, 5, cv2.INPAINT_TELEA)                               # the head is gone
            p, st, det = CH.detect_character(f, self.p, self.centre(name), track_r=100, partial=True,
                                             allow_full=False)
            self.assertEqual(st, Status.NOT_FOUND, (name, det))

    def test_never_without_a_recent_position_and_never_outside_the_radius(self):
        f = self.img("t206_5.png"); x, y = self.centre("t206_5.png")
        self.assertEqual(CH.detect_character(f, self.p, None, partial=True)[1], Status.NOT_FOUND)
        far = CH._track_partial(f, self.p, (x + 90, y), track_r=40)
        self.assertIsNone(far)

    def test_no_partial_match_on_head_free_scenery(self):
        rng = np.random.default_rng(1)
        for name in ("t206_0.png", "t207_4.png"):
            f = self.img(name).copy(); x, y = self.labels[name]["head_box_xy"]
            f[max(0, y - 40):y + 120, max(0, x - 40):x + 60] = f[0:min(160, y + 120 - max(0, y - 40)), 220:220 + min(100, x + 60 - max(0, x - 40))]
            for _ in range(20):                                                      # random hints over the scenery
                near = (float(rng.uniform(40, 280)), float(rng.uniform(40, 280)))
                t = CH._track_partial(f, self.p, near, track_r=100)
                if t is not None:                                                    # only the (erased) head area
                    self.fail(f"{name}: partial match at {t[0].box} near {near}: {t[2]}")


class TestEngineBound(unittest.TestCase):
    """the engine allows partial tracking only within PARTIAL_MAX_S of the last DIRECT head match."""

    def test_partial_is_bounded_by_the_last_direct_head(self):
        if not LAB.exists():
            self.skipTest("lab profile missing")
        eng = E.PerceptionEngine(lab_profile()); eng.monster_search = False
        seen = []

        def fake(img, p, near=None, allow_full=True, track_r=None, partial=False, name_off=None):
            seen.append(partial)
            pl = PlayerObs(400.0, 450.0, (393, 390, 408, 405), 0.99, "right")
            if not seen[:-1]:
                return pl, Status.OK, "right 0.9990"                                  # a direct head match
            return pl, Status.OK, "right 0.9900 (left half): partly covered head tracked near the last position"
        img = np.random.default_rng(0).integers(0, 255, (600, 800, 3), dtype=np.uint8)   # a usable (non-blank) frame
        with mock.patch.object(E, "detect_character", fake):
            for k in range(80):                                                       # 8 s at 10 Hz
                t = k * 0.1
                eng.process(Frame(img, *check_image(img, expect=(800, 600)), t, k, True, "test"))
        self.assertFalse(seen[0])                                                     # no hint yet
        within = seen[1:int(E.PARTIAL_MAX_S * 10)]
        self.assertTrue(all(within))
        self.assertFalse(any(seen[int(E.PARTIAL_MAX_S * 10) + 2:]))                   # bounded, never indefinite


if __name__ == "__main__":
    unittest.main()
