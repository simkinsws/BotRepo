"""Real-screenshot regression tests (Classic UI, Southperry + Mushroom Garden).

Fixtures: Xbox Game Bar video frames (1376x776, compressed) scaled to 1366x768. They are REAL game pixels, but not a
live lossless 1366x768 capture, and cover one character, one monster type and two maps. Templates are cut from one
frame and searched in OTHER frames (different positions, poses, backgrounds). Expected answers were checked by eye."""
import unittest
from dataclasses import replace
from pathlib import Path

import cv2

from msbot.config import MinimapConfig, MonsterConfig, Profile, character_key, monster_key
from msbot.engine import PerceptionEngine
from msbot.observation import Status
from msbot.perception.character import detect_character
from msbot.perception.minimap import find_marker, find_minimap_rect
from msbot.perception.monsters import detect_monsters
from msbot.perception.vitals import bar_percent
from tests.test_foundation import Src

D = Path(__file__).parent / "fixtures" / "real"
HP, MP = (503, 752, 607, 763), (611, 752, 715, 763)      # measured on these frames


def img(name):
    return cv2.imread(str(D / f"{name}.png"))


def char_profile(method="ccoeff_color", threshold=0.90):
    head = img("SP_00092")[482:497, 413:428].copy()       # 15x15: hair + eyes of 'IArcherGod', facing right
    p = Profile(name="real")
    p = replace(p, character=replace(p.character, method=method, threshold=threshold))
    return p.with_template(character_key("right"), head).with_template(character_key("left"), head[:, ::-1].copy())


def mushroom_profile(threshold=0.88):
    cap = img("MG_00000")[80:90, 731:741].copy()          # 10x10 Orange Mushroom cap, facing left
    p = Profile(name="real", monsters=(MonsterConfig("orange_mushroom", threshold=threshold),))
    return p.with_template(monster_key("orange_mushroom", "left"), cap).with_template(
        monster_key("orange_mushroom", "right"), cap[:, ::-1].copy())


@unittest.skipUnless(D.exists(), "real fixtures missing")
class TestRealCharacter(unittest.TestCase):
    def test_character_found_in_other_frames_at_the_right_place(self):
        for name, (x, y) in {"SP_00138": (645, 482), "SP_00552": (603, 522)}.items():
            p, st, det = detect_character(img(name), char_profile())
            self.assertEqual(st, Status.OK, f"{name}: {det}")
            self.assertLessEqual(abs(p.box[0] - x), 2, name); self.assertLessEqual(abs(p.box[1] - y), 2, name)
            self.assertGreaterEqual(p.confidence, 0.95)

    def test_facing_left_is_found_with_the_mirrored_template(self):
        # SP_00782: the character faces LEFT (checked by eye); only the mirrored template can find it
        p, st, det = detect_character(img("SP_00782"), char_profile())
        self.assertEqual(st, Status.OK, det); self.assertEqual(p.facing, "left")
        self.assertLessEqual(abs(p.box[0] - 553), 2); self.assertLessEqual(abs(p.box[1] - 447), 2)

    def test_other_player_and_odd_pose_are_not_taken_for_the_character(self):
        # SP_00000: character inside the portal effect, another player 'Yoona' visible (best 0.83);
        # SP_00460: attack pose 0.89 -> refused, not guessed
        for name in ("SP_00000", "SP_00460"):
            p, st, det = detect_character(img(name), char_profile())
            self.assertIsNone(p, name); self.assertEqual(st, Status.NOT_FOUND, f"{name}: {det}")

    def test_researched_grayscale_threshold_is_too_strict_on_these_frames(self):
        # documents WHY the default differs: 0.995 grayscale CCORR misses a clearly visible character here
        p, st, det = detect_character(img("SP_00552"), char_profile("ccorr_gray", 0.995))
        self.assertEqual(st, Status.NOT_FOUND, det)


@unittest.skipUnless(D.exists(), "real fixtures missing")
class TestRealMonsters(unittest.TestCase):
    def test_orange_mushrooms_both_facings_no_false_hits(self):
        expect = {"MG_00000": 3, "MG_00138": 3, "MG_00322": 4}      # counted by eye; MG_00138 has 2 overlapping
        for name, n in expect.items():
            found, st, det = detect_monsters(img(name), mushroom_profile())
            self.assertEqual(st, Status.OK, det)
            self.assertEqual(len(found), n, f"{name}: {[(m.x, m.feet_y, m.confidence, m.facing) for m in found]}")
        facings = {m.facing for m in detect_monsters(img("MG_00322"), mushroom_profile())[0]}
        self.assertEqual(facings, {"left", "right"})


@unittest.skipUnless(D.exists(), "real fixtures missing")
class TestRealMinimapAndVitals(unittest.TestCase):
    def test_minimap_rect_is_stable_and_marker_moves_with_the_player(self):
        r0, _ = find_minimap_rect(img("SP_00000"), MinimapConfig())
        r1, _ = find_minimap_rect(img("SP_00092"), MinimapConfig(), prefer=r0)
        self.assertEqual(r0, (5, 72, 217, 211)); self.assertEqual(r1, r0)
        m0, st0, _ = find_marker(img("SP_00000"), r0, MinimapConfig())
        m1, st1, _ = find_marker(img("SP_00092"), r1, MinimapConfig())
        self.assertEqual((st0, st1), (Status.OK, Status.OK))
        self.assertGreater(m1[0] - m0[0], 10)          # player walked right from the portal (~325 screen px)
        r, _ = find_minimap_rect(img("MG_00000"), MinimapConfig())
        self.assertIsNotNone(r)
        self.assertEqual(find_marker(img("MG_00000"), r, MinimapConfig())[1], Status.OK)

    def test_hp_mp_against_the_numbers_shown_in_game(self):
        # in-game text: SP_00000 / MG_00000 HP 98/98 MP 41/41; MG_00322 HP 93/98 (94.9%) MP 41/41
        truth = {"SP_00000": (100, 100), "MG_00000": (100, 100), "MG_00322": (94.9, 100)}
        for name, (hp, mp) in truth.items():
            for rect, kind, want in ((HP, "hp", hp), (MP, "mp", mp)):
                v, st, det = bar_percent(img(name), rect, kind)
                self.assertEqual(st, Status.OK, det)
                self.assertAlmostEqual(v.percent, want, delta=3.0, msg=f"{name} {kind}")

    def test_partial_bar_made_from_real_pixels(self):
        # real bar pixels; the right 40% replaced with the real empty-bar colour sampled left of the bar.
        # (A partially filled real bar was not available in the fixtures.)
        f = img("SP_00000").copy()
        x1, y1, x2, y2 = HP
        cut = x1 + int(0.6 * (x2 - x1))
        f[y1:y2, cut:x2] = f[y1:y2, x1 - 6:x1 - 5].mean(axis=(0, 1))
        v, st, det = bar_percent(f, HP, "hp")
        self.assertEqual(st, Status.OK, det); self.assertAlmostEqual(v.percent, 60, delta=2)

    def test_engine_end_to_end_on_a_real_frame(self):
        p = char_profile()
        p = replace(p, monsters=mushroom_profile().monsters, templates={**p.templates, **mushroom_profile().templates},
                    vitals=replace(p.vitals, hp_rect=HP, mp_rect=MP))
        eng = PerceptionEngine(p)
        for _ in range(3):                                   # still screen: minimap lock settles on 3 frames
            o = eng.process(Src([img("SP_00552")]).grab())
        self.assertEqual(o.player_status, Status.OK)
        self.assertEqual(o.monsters_status, Status.OK); self.assertEqual(o.monsters, ())   # no mushrooms in Southperry
        self.assertEqual(o.minimap_status, Status.OK); self.assertEqual(o.marker_status, Status.OK)
        self.assertEqual((o.hp_status, o.mp_status), (Status.OK, Status.OK))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(D.exists(), "real fixtures missing")
class TestFastMonsterSearch(unittest.TestCase):
    def test_fast_search_matches_the_exact_search_on_real_frames(self):
        for name in ("MG_00000", "MG_00138", "MG_00322"):
            fast = detect_monsters(img(name), mushroom_profile(), coarse=True)
            exact = detect_monsters(img(name), mushroom_profile())
            self.assertEqual({m.box for m in fast[0]}, {m.box for m in exact[0]}, name)
        eng = PerceptionEngine(mushroom_profile())
        eng.process(Src([img("MG_00322")]).grab())
        self.assertTrue(eng.coarse_ok)                       # verified on its first run, stays enabled
