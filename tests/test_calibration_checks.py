"""Release 0.1.3, package W2 part 2a: the calibration selection checks (msbot.calibration_flow).

- A head box (char_left / char_right) must pass the EXISTING background-like patch check of the monster quick setup
  (auto_template: flat colour, more than MAX_HITS places at its THRESHOLD), in head-specific words; the refusal carries
  the count for the page; nothing changes and nothing is asked.
- The name tag's text must lie inside the engine's own name search window (engine.NAME_WIN_*), built exactly as
  engine._name_step builds it.
Synthetic frames always; the REAL FSoE stills of the W1 examples (tools/onboarding_examples, outside the repository,
SHA-256 checked) on the lab desktop, skipped elsewhere. No game, no input."""
import json
import os
import unittest
from dataclasses import replace
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import engine as E                                                 # noqa: E402
from msbot.calibration_flow import FLAT_STD, CalibrationFlow, head_problem, name_window  # noqa: E402
from msbot.capture import _frame                                              # noqa: E402
from msbot.config import Profile, character_key                               # noqa: E402
from msbot.observation import CaptureStatus                                   # noqa: E402
from msbot.perception.auto_template import MAX_HITS, check_patch              # noqa: E402
from tests import synthetic as S                                              # noqa: E402
from tests.test_name_tag import draw_name, name_template, scene as name_scene  # noqa: E402


def flow(profile, frame):
    """A flow whose questions are NOT answered: any question raises calibration_flow.Question (fail closed)."""
    return CalibrationFlow(profile, frame)


def apply(fl, target, rect):
    fl.target = target
    fl.select_rect(*rect)
    return fl.apply()


def tiled(tile, n, seed=0):
    """A noise frame with n copies of `tile`, far enough apart to count as n places."""
    f = np.random.default_rng(seed).integers(0, 256, (S.H, S.W, 3), dtype=np.uint8)
    h, w = tile.shape[:2]
    for i in range(n):
        x, y = 100 + (i % 10) * 100, 100 + (i // 10) * 100
        f[y:y + h, x:x + w] = tile
    return f


def gray_patch(std, size=10):
    """A two-tone grey patch with exactly this grey standard deviation (half a, half a + 2 * std)."""
    a = 100
    p = np.full((size, size, 3), a, np.uint8)
    p[:, size // 2:] = a + int(round(2 * std))
    p[size // 2:] = p[size // 2:, ::-1]                       # a checker of four blocks: a structure, not a ramp
    return p


class TestHeadBox(unittest.TestCase):
    def test_a_distinctive_head_is_accepted(self):
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        fl = flow(Profile(), S.scene())
        said = apply(fl, "char_left", (hx, hy, hx + 15, hy + 15))
        self.assertFalse(said.error, said.text)
        self.assertIsNone(said.extra)
        self.assertIsNotNone(fl.profile.template(character_key("left")))

    def test_a_background_like_box_is_refused_with_its_count(self):
        tile = S.sprite(7, 15, 15)
        for target in ("char_left", "char_right"):
            with self.subTest(target):
                fl = flow(Profile(), tiled(tile, 12))
                before = fl.profile
                said = apply(fl, target, (100, 100, 115, 115))           # one of the 12 copies
                self.assertTrue(said.error)
                self.assertEqual(said.extra, {"check": {"kind": "head_alike", "places": 12, "max_places": MAX_HITS}})
                self.assertIn("looks like 11 other place(s)", said.text)
                self.assertIn("top of the hair, centred between the hair's edges", said.text)
                self.assertIn("about 15x15 is recommended", said.text)
                self.assertIs(fl.profile, before)                        # nothing changed, nothing asked
                self.assertEqual(fl.undo_stack, [])
                self.assertIsNotNone(fl.sel)                             # the selection is kept for a retry

    def test_the_limit_is_check_patchs(self):
        """More than MAX_HITS places = refused, exactly as auto_template.check_patch decides (the same count)."""
        tile = S.sprite(8, 15, 15)
        for n in (MAX_HITS, MAX_HITS + 1):
            with self.subTest(places=n):
                f = tiled(tile, n)
                why_head = head_problem(f, f[100:115, 100:115].copy())
                _, why_monster = check_patch(f, (100, 100, 115, 115))
                self.assertEqual(why_head is None, why_monster is None)
                self.assertEqual(why_head is None, n <= MAX_HITS)

    def test_a_flat_box_is_refused_exactly_where_check_patch_refuses_it(self):
        for std, flat in ((FLAT_STD - 0.5, True), (FLAT_STD + 0.5, False)):
            with self.subTest(std=std):
                patch = gray_patch(std)
                f = np.random.default_rng(1).integers(0, 256, (S.H, S.W, 3), dtype=np.uint8)
                f[300:310, 300:310] = patch
                _, why_monster = check_patch(f, (300, 300, 310, 310))
                why_head = head_problem(f, patch)
                self.assertEqual(why_monster is not None and "flat colour" in why_monster, flat)
                self.assertEqual(why_head is not None and why_head.check["kind"] == "head_flat", flat)
        f = np.random.default_rng(2).integers(0, 256, (S.H, S.W, 3), dtype=np.uint8)
        f[300:315, 300:315] = 128                                        # a 15x15 box of one colour, through the flow
        fl = flow(Profile(), f)
        said = apply(fl, "char_left", (300, 300, 315, 315))
        self.assertTrue(said.error)
        self.assertEqual(said.extra["check"]["kind"], "head_flat")
        self.assertIn("almost one flat colour", said.text)

    def test_the_size_rule_is_unchanged(self):
        fl = flow(Profile(), S.scene())
        for rect in ((10, 10, 13, 30), (10, 10, 200, 200)):
            said = apply(fl, "char_left", rect)
            self.assertEqual(said.text, "Template must be between 4x4 and 80x80 px (recommended: 15x15 head, "
                                        "10x10 monster).")
            self.assertIsNone(said.extra)

    def test_monster_boxes_are_not_checked_here(self):
        """The monster targets keep their own rules (the quick setup checks with check_patch itself)."""
        tile = S.sprite(7, 15, 15)
        fl = flow(S.profile(), tiled(tile, 12))
        fl.confirm = lambda title, text: True
        said = apply(fl, "mon_left", (100, 100, 115, 115))
        self.assertFalse(said.error, said.text)


class TestNameTag(unittest.TestCase):
    CHAR = (640, 400, "left")
    NAME_RECT = (612, 462, 690, 490)                    # around the drawn name (tests/test_name_tag, test_readiness_013)

    def test_the_window_is_the_engines(self):
        """name_window = the rectangle engine._name_step gives find_name under a directly matched head."""
        p = S.profile().with_template(character_key("name"), name_template())
        eng = E.PerceptionEngine(p)
        seen = []
        real = E.find_name

        def spy(img, t, rect=None, **kw):
            seen.append(rect)
            return real(img, t, rect=rect, **kw)
        with mock.patch.object(E, "find_name", spy):
            o = eng.process(_frame(name_scene(self.CHAR), CaptureStatus.OK, "test"))
        self.assertEqual(o.player_source, "head")
        self.assertEqual(seen, [name_window(o.player)])

    def test_the_name_under_the_feet_is_accepted(self):
        fl = flow(S.profile(), name_scene(self.CHAR))
        said = apply(fl, "char_name", self.NAME_RECT)
        self.assertFalse(said.error, said.text)
        self.assertIsNotNone(fl.profile.template(character_key("name")))

    def test_text_outside_the_engines_window_is_refused(self):
        img = name_scene(self.CHAR, name=None)
        draw_name(img, "Tester", 660, 400 + S.HEAD[1] + S.CHAR_FEET + 90)   # 90 px below the feet: never searched
        fl = flow(S.profile(), img)
        before = fl.profile
        said = apply(fl, "char_name", (612, 537, 710, 565))
        self.assertTrue(said.error)
        c = said.extra["check"]
        self.assertEqual((c["kind"], c["feet_set"]), ("name_window", True))
        self.assertGreater(c["name_dy"], E.NAME_WIN_DOWN)
        self.assertEqual(c["window"], [round(float(v), 1) for v in c["window"]])
        self.assertIn("UNDER your character's feet", said.text)
        self.assertIn("below the feet", said.text)
        self.assertIs(fl.profile, before)
        json.dumps(said.extra)                                           # page data: JSON as it is sent

    def test_with_the_feet_not_set_the_feet_come_first(self):
        """Feet 0 (not calibrated): the engine's window lies around the head top, the name under the feet is outside."""
        p0 = replace(S.profile(), character=replace(S.profile().character, feet_offset=0))
        fl = flow(p0, name_scene(self.CHAR))
        said = apply(fl, "char_name", self.NAME_RECT)
        self.assertTrue(said.error)
        self.assertTrue(said.text.startswith("Set the feet point first"), said.text)
        self.assertFalse(said.extra["check"]["feet_set"])


RESULT_KEYS = {"status", "player", "name", "hp", "mp", "frame_size"}
PLAYER_KEYS = {"facing", "x", "top", "feet_y", "confidence", "status"}


class TestTestResult(unittest.TestCase):
    """'Test on this frame' keeps its text and adds what the engine found as data (gap 5)."""
    CHAR = (640, 400, "left")

    def test_found_character_name_and_bars(self):
        p = S.profile().with_template(character_key("name"), name_template())
        fl = flow(p, name_scene(self.CHAR))
        said = fl.test()
        self.assertFalse(said.error)
        self.assertTrue(said.text.startswith("Capture: OK"))
        r = said.extra["result"]
        json.dumps(r)                                                   # page data: JSON as it is sent
        self.assertEqual(set(r), RESULT_KEYS)
        self.assertEqual(r["status"], "OK")
        pl = r["player"]
        self.assertEqual(set(pl), PLAYER_KEYS)
        x, feet = S.expected_player(self.CHAR)
        self.assertEqual((pl["facing"], pl["x"], pl["feet_y"], pl["status"]), ("left", x, feet, "OK"))
        self.assertEqual(pl["top"], 400 + S.HEAD[1])
        self.assertGreaterEqual(pl["confidence"], 0.9)
        self.assertEqual(set(r["name"]), {"x", "y", "dx"})
        self.assertAlmostEqual(r["name"]["dx"], r["name"]["x"] - x, places=1)
        self.assertGreater(r["name"]["y"], feet)                         # under the feet
        self.assertEqual(r["hp"], {"percent": 100.0, "status": "OK"})
        self.assertEqual(r["mp"], {"percent": 100.0, "status": "OK"})
        self.assertEqual(r["frame_size"], [S.W, S.H])

    def test_nothing_found(self):
        fl = flow(Profile(), S.scene(char=None, monsters=()))
        r = fl.test().extra["result"]
        self.assertEqual(set(r), RESULT_KEYS)
        self.assertIsNone(r["player"]); self.assertIsNone(r["name"])
        self.assertIsNone(r["hp"]); self.assertIsNone(r["mp"])             # not calibrated: no reading
        self.assertNotEqual(r["status"], "OK")

    def test_a_misplaced_bar_reports_its_status(self):
        p = replace(S.profile(), vitals=replace(S.profile().vitals, hp_rect=(20, 300, 120, 310)))
        r = flow(p, S.scene()).test().extra["result"]
        self.assertEqual(r["hp"]["status"], "EMPTY_OR_MISALIGNED")
        self.assertIsNone(r["hp"]["percent"])


class TestTexts(unittest.TestCase):
    def test_name_tag_is_recommended_and_the_head_how_to(self):
        from msbot.calibration_flow import TARGET_HOW, TARGET_SHORT, TARGETS
        self.assertEqual(TARGET_SHORT["char_name"], "Character name tag (required for ropes)")   # INV-78 (D-2)
        self.assertTrue(TARGET_HOW["char_name"].startswith("Required for ropes:"))
        self.assertNotIn("optional", (TARGET_SHORT["char_name"] + TARGET_HOW["char_name"] +
                                      dict(TARGETS)["char_name"]).lower())
        self.assertIn("about 15x15 is recommended, centred between the hair's edges, from the top of the hair to "
                      "just above the eyebrows (the eyes blink)", TARGET_HOW["char_left"])
        self.assertIn("RIGHT = mirror of LEFT, or drag the same part of the head while facing right",
                      TARGET_HOW["char_right"])


# --------------------------------------------------------------------------------------------- real frames
class TestOnTheFsoeStills(unittest.TestCase):
    """The W1 examples' REAL FSoE stills (lossless 800x600; tests/test_onboarding_examples uses the same files).
    One character: evidence for this character, not a rule for every one."""

    @classmethod
    def setUpClass(cls):
        from tools import onboarding_examples as OE
        cls.OE = OE
        cls.frames = OE.load_sources()
        if cls.frames is None:
            raise unittest.SkipTest(f"source stills not found under {OE.SOURCE_ROOT}")

    def head(self, source, target, rect):
        return apply(flow(Profile(), self.frames[source]), target, rect)

    def test_the_validated_head_boxes_and_2px_shifts_are_accepted(self):
        L, R = self.OE.HEAD_L, self.OE.HEAD_R               # the lab's working 15x15 head box, both facings
        for source, target, (x1, y1, x2, y2) in (("left", "char_left", L), ("right", "char_right", R)):
            for dx in (0, -2, 2):
                with self.subTest(target=target, dx=dx):
                    said = self.head(source, target, (x1 + dx, y1, x2 + dx, y2))
                    self.assertFalse(said.error, said.text)

    def test_a_face_side_10x8_box_like_the_installed_one_is_refused(self):
        """The installed 0.1.2 box sat 4 px left / 5 px below the validated box facing left (its mirror facing right),
        10x8 on the flat skin (INSTALLED_0_1_2_RUNTIME_INVESTIGATION.md 0.6 / 0.10). The same place here."""
        x1, y1 = self.OE.HEAD_L[:2]
        rx1, ry1 = self.OE.HEAD_R[:2]
        for source, target, rect in (("left", "char_left", (x1 - 4, y1 + 5, x1 + 6, y1 + 13)),
                                     ("right", "char_right", (rx1 + 9, ry1 + 5, rx1 + 19, ry1 + 13))):
            with self.subTest(target=target):
                said = self.head(source, target, rect)
                self.assertTrue(said.error, said.text)
                c = said.extra["check"]
                self.assertEqual(c["kind"], "head_alike")
                self.assertGreater(c["places"], MAX_HITS)

    def test_name_boxes(self):
        fp = self.OE.feet_profile(self.frames)              # head, then feet (the flow itself)
        ok = apply(flow(fp, self.frames["left"]), "char_name", self.OE.NAME)
        self.assertFalse(ok.error, ok.text)
        fl = flow(fp, self.frames["left"])
        whole = apply(fl, "char_name", self.OE.example("name_bad_whole_character").rect)   # cut to the eyes
        self.assertTrue(whole.error, whole.text)
        c = whole.extra["check"]
        self.assertEqual(c["kind"], "name_window")
        self.assertLess(c["name_dy"], -E.NAME_WIN_UP)       # measured -38 (above the window's top, feet - 30)
        self.assertIs(fl.profile, fp)


if __name__ == "__main__":
    unittest.main()
