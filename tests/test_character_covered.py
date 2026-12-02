"""L1b (2026-12-02): a head covered ACROSS the face - msbot/perception/character._track_covered + the engine's bound.

Real fixtures: tests/fixtures/real/head_covered - 320x320 crops (origin 300,120) of the L1 live recording (FSoE platform
14 beside ladder rope 2). A ladder rail runs down the right side of the face and a rung crosses it at eye level: every
template half misses (best 0.92 < 0.98) and the full template scores ~0.80, so L1 lost the character (session 1, 7th
pass: 3.3 s missed). Head boxes come from the perception path (direct match / the covered step) and are cross-checked:
the name tag in each crop lies exactly at the right-facing offset (-6.5, 11.5) from them. t242_0 is session 2's FIRST
frame (a covered start), recorded with the character on the same spot.
The rule needs the name tag at that facing's offset LEARNED this session; a start has none, so a covered START is not
recognized (documented limitation; the character-lost stop applies). minimap_impostor_*: the strongest head-like
spots measured on 2,612 lab frames (inside the minimap overlay, up to 0.76 of the head's pixels) - never accepted."""
import json
import sys
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import engine as E  # noqa: E402
from msbot.capture import Frame, check_image  # noqa: E402
from msbot.config import ConfigStore, character_key  # noqa: E402
from msbot.observation import PlayerObs, Status  # noqa: E402
from msbot.perception import character as CH  # noqa: E402
from msbot.perception.matching import split_mask  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "real" / "head_covered"
LAB = Path(__file__).resolve().parent.parent / "data_lab"
OFF = {"left": (2.5, 11.5), "right": (-6.5, 11.5)}          # the per-facing medians the engine learns (lab measurement)
COVERED = ("t237_6.png", "t238_5.png", "t240_3.png")


def lab_profile():
    store = ConfigStore(LAB)
    return store.load_profile(store.load_app()["active_profile"])[0]


@unittest.skipUnless((FIX / "labels.json").exists() and LAB.exists(), "covered-head fixtures or lab profile missing")
class TestCoveredHead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = lab_profile()
        cls.labels = json.loads((FIX / "labels.json").read_text(encoding="utf-8"))

    def img(self, name):
        return cv2.imread(str(FIX / name))

    def centre(self, name):
        x, y = self.labels[name]["head_box_xy"]
        return x + 7.5, y + 7.5

    def erased(self, name, box):
        f = self.img(name).copy(); m = np.zeros(f.shape[:2], np.uint8)
        m[box[1]:box[3], box[0]:box[2]] = 255
        return cv2.inpaint(f, m, 5, cv2.INPAINT_TELEA)

    def test_missed_by_every_earlier_step_and_tracked_with_the_name_tag(self):
        prev = "t237_0.png"                                                     # the last DIRECT head match
        for name in COVERED:
            f, near = self.img(name), self.centre(prev)
            with self.subTest(frame=name):
                st0 = CH.detect_character(f, self.p, near, track_r=60, partial=True)[1]      # L1: lost
                self.assertEqual(st0, Status.NOT_FOUND)
                p, st, det = CH.detect_character(f, self.p, near, track_r=60, partial=True, name_off=OFF)
                self.assertEqual(st, Status.OK, det)
                self.assertIn("tracked", det); self.assertIn("covered head", det)
                x, y = self.labels[name]["head_box_xy"]
                self.assertLessEqual(abs(p.box[0] - x), 1); self.assertLessEqual(abs(p.box[1] - y), 1)
                self.assertEqual(p.facing, "right")
                self.assertTrue(CH.COVER_HEAD <= p.confidence < 0.9)                   # a covered head, reported so
            prev = name

    def test_the_learned_offset_tolerates_a_pixel_of_pose(self):
        f = self.img("t238_5.png")
        for dy in (10.5, 11.5, 12.5):                                            # the direct frames read 10.5
            p, st, det = CH.detect_character(f, self.p, self.centre("t237_6.png"), track_r=60, partial=True,
                                             name_off={"right": (-6.5, dy)})
            self.assertEqual(st, Status.OK, (dy, det))

    def test_an_uncovered_head_is_unchanged(self):
        for name in ("t236_9.png", "t237_0.png"):
            f, near = self.img(name), self.centre(name)
            a = CH.detect_character(f, self.p, near, partial=True)
            b = CH.detect_character(f, self.p, near, partial=True, name_off=OFF)
            self.assertEqual(a, b); self.assertEqual(a[1], Status.OK); self.assertNotIn("tracked", a[2])

    def test_without_the_name_tag_the_covered_head_is_not_accepted(self):
        for name in COVERED:
            nb = self.labels[name]["name_box"]
            f = self.erased(name, (nb[0] - 3, nb[1] - 3, nb[2] + 3, nb[3] + 3))
            p, st, det = CH.detect_character(f, self.p, self.centre(name), track_r=60, partial=True, name_off=OFF,
                                             allow_full=False)
            self.assertEqual(st, Status.NOT_FOUND, (name, det))

    def test_the_name_tag_without_the_head_is_not_accepted(self):
        for name in COVERED:
            x, y = self.labels[name]["head_box_xy"]
            f = self.erased(name, (x - 4, y - 4, x + 19, y + 19))
            p, st, det = CH.detect_character(f, self.p, self.centre(name), track_r=60, partial=True, name_off=OFF,
                                             allow_full=False)
            self.assertEqual(st, Status.NOT_FOUND, (name, det))

    def test_only_an_offset_learned_for_that_facing(self):
        f, near = self.img("t238_5.png"), self.centre("t237_6.png")
        for off in ({}, {"left": OFF["left"]},                                  # right-facing offset not learned
                    {"right": (self.p.character.name_dx, self.p.character.name_dy)}):   # the profile default: 8.5 px off
            p, st, det = CH.detect_character(f, self.p, near, track_r=60, partial=True, name_off=off, allow_full=False)
            self.assertEqual(st, Status.NOT_FOUND, (off, det))

    def test_a_covered_start_is_not_recognized(self):
        """documented limitation: no recent position and no learned offset at a session start (session 2)."""
        f = self.img("t242_0.png")
        self.assertEqual(CH.detect_character(f, self.p, None, partial=True, name_off=OFF)[1], Status.NOT_FOUND)
        x, y = self.centre("t242_0.png")
        self.assertIsNone(CH._track_covered(f, self.p, (x + 90, y), 40, OFF))   # never outside the radius

    def test_the_strongest_measured_impostors_are_never_accepted(self):
        for name, lab in self.labels.items():
            if lab["kind"] != "impostor":
                continue
            f = self.img(name); x, y = lab["impostor_box_xy"]
            t = split_mask(self.p.template(character_key(lab["impostor_facing"])))[0]
            inl = CH._inliers(np.ascontiguousarray(f[..., :3]), np.ascontiguousarray(t[..., :3]))
            self.assertGreaterEqual(float(inl[y, x]), CH.COVER_HEAD, name)             # head-like on its own
            self.assertIsNone(CH._track_covered(f, self.p, (x + 7.5, y + 7.5), 100, OFF), name)


class TestEngineBound(unittest.TestCase):
    """the engine passes learned name offsets only while partial tracking is allowed (PARTIAL_MAX_S after the last
    DIRECT head match) and only for facings learned this session."""

    def test_learned_offsets_within_the_bound_only(self):
        if not LAB.exists():
            self.skipTest("lab profile missing")
        eng = E.PerceptionEngine(lab_profile()); eng.monster_search = False
        self.assertEqual(eng._learned_name_offsets(), {})                        # nothing learned: never the default
        eng._name_dx["right"] = deque([-6.5, -6.5, -7.0], maxlen=30); eng._name_dy = deque([11.5, 11.5, 10.5], maxlen=30)
        self.assertEqual(eng._learned_name_offsets(), {"right": (-6.5, 11.5)})
        seen = []

        def fake(img, p, near=None, allow_full=True, track_r=None, partial=False, name_off=None):
            seen.append((partial, name_off))
            pl = PlayerObs(400.0, 450.0, (393, 390, 408, 405), 0.69, "right")
            if len(seen) == 1:
                return pl, Status.OK, "right 0.9990"                                  # a direct head match
            return pl, Status.OK, "right 0.69 of the head visible, name tag 0.77 at its offset: covered head tracked"
        img = np.random.default_rng(0).integers(0, 255, (600, 800, 3), dtype=np.uint8)
        with mock.patch.object(E, "detect_character", fake):
            for k in range(80):                                                       # 8 s at 10 Hz
                eng.process(Frame(img, *check_image(img, expect=(800, 600)), k * 0.1, k, True, "test"))
        self.assertEqual(seen[0], (False, None))                                      # no hint yet
        within = seen[1:int(E.PARTIAL_MAX_S * 10)]
        self.assertTrue(all(o == (True, {"right": (-6.5, 11.5)}) for o in within), within[:3])
        self.assertTrue(all(o == (False, None) for o in seen[int(E.PARTIAL_MAX_S * 10) + 2:]))   # bounded


if __name__ == "__main__":
    unittest.main()
