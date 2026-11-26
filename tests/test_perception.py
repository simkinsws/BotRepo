"""Unit tests per perception component on synthetic frames (algorithm behaviour, not real-game accuracy)."""
import unittest
from dataclasses import replace

import cv2
import numpy as np

from msbot.config import MinimapConfig, MonsterConfig, character_key, monster_key
from msbot.observation import Status
from msbot.perception import matching
from msbot.perception.character import detect_character
from msbot.perception.minimap import find_marker, find_minimap_rect
from msbot.perception.monsters import detect_monsters
from msbot.perception.vitals import bar_percent
from tests import synthetic as S


class TestMatching(unittest.TestCase):
    def test_peaks_merge_and_nan_safety(self):
        s = np.zeros((50, 50), np.float32); s[10, 10] = 0.9; s[11, 12] = 0.85; s[40, 40] = 0.95; s[0, 0] = np.nan
        s = np.nan_to_num(s)
        c = matching.peaks(s, 0.8)
        self.assertEqual([(k.x, k.y) for k in c], [(40, 40), (10, 10), (12, 11)])
        self.assertEqual([(k.x, k.y) for k in matching.merge_close(c, 15)], [(40, 40), (10, 10)])

    def test_template_larger_than_image_and_flat_area(self):
        self.assertIsNone(matching.score_map(np.zeros((5, 5, 3), np.uint8), np.zeros((10, 10, 3), np.uint8),
                                             cv2.TM_CCOEFF_NORMED))
        s = matching.score_map(np.full((40, 40, 3), 90, np.uint8), np.full((10, 10, 3), 90, np.uint8), cv2.TM_CCOEFF_NORMED)
        self.assertTrue(np.isfinite(s).all())

    def test_alpha_becomes_mask(self):
        t = np.zeros((10, 10, 4), np.uint8); t[..., 3] = 255; t[:3, :, 3] = 0
        bgr, mask = matching.split_mask(t)
        self.assertEqual(bgr.shape, (10, 10, 3)); self.assertEqual(int((mask == 0).sum()), 30)
        self.assertIsNone(matching.split_mask(np.dstack([t[..., :3], np.full((10, 10), 255, np.uint8)]))[1])


class TestCharacter(unittest.TestCase):
    def test_finds_both_facings_at_the_right_place(self):
        for char in ((640, 400, "left"), (300, 500, "right")):
            p, st, det = detect_character(S.scene(char=char), S.profile())
            self.assertEqual(st, Status.OK, det)
            ex, ey = S.expected_player(char)
            self.assertAlmostEqual(p.x, ex, delta=1); self.assertAlmostEqual(p.feet_y, ey, delta=1)
            self.assertEqual(p.facing, char[2]); self.assertGreaterEqual(p.confidence, 0.995)

    def test_absent_character_is_not_invented(self):
        p, st, det = detect_character(S.scene(char=None), S.profile())
        self.assertIsNone(p); self.assertEqual(st, Status.NOT_FOUND); self.assertIn("best score", det)

    def test_two_identical_characters_are_ambiguous(self):
        f = S.scene(char=(400, 400, "left")); S.paste(f, S.CHAR, 900, 380)
        p, st, det = detect_character(f, S.profile())
        self.assertIsNone(p); self.assertEqual(st, Status.AMBIGUOUS, det)

    def test_search_rect_and_missing_templates(self):
        f = S.scene(char=(400, 400, "left")); S.paste(f, S.CHAR, 900, 380)
        prof = S.profile(); prof = replace(prof, character=replace(prof.character, search_rect=(700, 300, 1100, 600)))
        p, st, _ = detect_character(f, prof)
        self.assertEqual(st, Status.OK); self.assertGreater(p.x, 900)
        bare = S.profile().without_template(character_key("left")).without_template(character_key("right"))
        self.assertEqual(detect_character(f, bare)[1], Status.NOT_CONFIGURED)
        one = S.profile().without_template(character_key("right"))
        p, st, det = detect_character(S.scene(char=(640, 400, "left")), one)
        self.assertEqual(st, Status.OK); self.assertIn("only left", det)


class TestMonsters(unittest.TestCase):
    def test_many_monsters_both_facings_no_duplicates(self):
        mons = (("snail", 800, 430, "left"), ("snail", 1000, 430, "right"), ("mushroom", 200, 300, "right"))
        found, st, det = detect_monsters(S.scene(monsters=mons), S.profile())
        self.assertEqual(st, Status.OK, det)
        self.assertEqual(sorted((m.name, m.facing) for m in found),
                         [("mushroom", "right"), ("snail", "left"), ("snail", "right")])
        snail = next(m for m in found if m.name == "snail" and m.facing == "left")
        self.assertAlmostEqual(snail.feet_y, 430 + S.MONSTERS["snail"].shape[0], delta=1)

    def test_no_monsters_is_ok_and_empty(self):
        found, st, _ = detect_monsters(S.scene(monsters=()), S.profile())
        self.assertEqual(st, Status.OK); self.assertEqual(found, ())

    def test_generic_template_is_dropped_as_too_many(self):
        f = S.scene(monsters=(("snail", 800, 430, "left"),))
        for i in range(40):                                          # 40 identical blobs: a 'generic' pattern
            cv2.rectangle(f, (300 + 22 * i, 600), (309 + 22 * i, 609), (0, 0, 0), -1)
            cv2.rectangle(f, (302 + 22 * i, 602), (307 + 22 * i, 607), (255, 255, 255), -1)
        blob = f[600:610, 300:310].copy()
        prof = S.profile(monsters=(MonsterConfig("blob", threshold=0.95), MonsterConfig("snail")))
        prof = prof.with_template(monster_key("blob", "left"), blob)
        found, st, det = detect_monsters(f, prof)
        self.assertEqual(st, Status.TOO_MANY); self.assertIn("blob", det)
        self.assertEqual([m.name for m in found], ["snail"])         # other types still reported

    def test_disabled_and_unconfigured(self):
        prof = S.profile(monsters=(MonsterConfig("snail", enabled=False),))
        self.assertEqual(detect_monsters(S.scene(), prof)[1], Status.NOT_CONFIGURED)


class TestMinimap(unittest.TestCase):
    def test_auto_rect_and_marker_position(self):
        f = S.scene(marker=(60, 90))
        rect, det = find_minimap_rect(f, MinimapConfig())
        self.assertIsNotNone(rect, det)
        for a, b in zip(rect, S.MAP_RECT):
            self.assertLessEqual(abs(a - b), 1, (rect, S.MAP_RECT))
        pos, st, _ = find_marker(f, rect, MinimapConfig())
        self.assertEqual(st, Status.OK)
        self.assertLessEqual(abs(pos[0] + rect[0] - (S.MAP_RECT[0] + 60)), 1)
        self.assertLessEqual(abs(pos[1] + rect[1] - (S.MAP_RECT[1] + 90)), 1)

    def test_no_marker_and_two_markers(self):
        rect, det = find_minimap_rect(S.scene(marker=None), MinimapConfig())
        self.assertIsNone(rect)                        # a yellowish background blob may exist, but no rect holds it
        self.assertTrue("no marker" in det or "none contains the marker" in det, det)
        f = S.scene(marker=(60, 90), extra_markers=((150, 40),))
        pos, st, det = find_marker(f, S.MAP_RECT, MinimapConfig())
        self.assertIsNone(pos); self.assertEqual(st, Status.AMBIGUOUS)

    def test_framed_box_in_the_game_scene_is_not_taken_for_the_minimap(self):
        # Cosmic 800x600 (2026-11-26, Henesys Hunting Ground II): the search ROI covers part of the game scene; a small
        # framed box there with a yellow fleck must not beat the minimap content, which lies inside the window frame.
        f = S.scene(marker=(60, 90))
        cv2.rectangle(f, (300, 300), (369, 349), (60, 90, 120), -1)
        cv2.rectangle(f, (300, 300), (369, 349), (235, 235, 235), 1)
        cv2.circle(f, (334, 324), 3, (0, 230, 255), -1)
        rect, det = find_minimap_rect(f, MinimapConfig())
        self.assertIsNotNone(rect, det)
        for a, b in zip(rect, S.MAP_RECT):
            self.assertLessEqual(abs(a - b), 1, (rect, S.MAP_RECT))

    @staticmethod
    def _paint(f, x, y, rows, colours):
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch in colours:
                    f[y + j, x + i] = colours[ch]

    def test_cosmic_marker_profile_and_classic_unchanged(self):
        # Measured 2026-11-26 (raw captures): Classic = filled pale-yellow disc; Cosmic = saturated yellow diamond
        # outline around a pale near-white 2x2 centre (left out of the colour range). Plus two 'hay bale' blobs.
        disc = ("..##..", ".####.", "######", "######", ".####.", "..##..")
        ring = ("..##..", ".####.", "##oo##", "##oo##", ".####.", "..##..")
        bale = ("#####", "#####", "#####")
        mx, my = S.MAP_RECT[0], S.MAP_RECT[1]

        def scene(marker_rows, colours):
            f = S.scene(marker=None)
            self._paint(f, mx + 40, my + 50, marker_rows, colours)
            self._paint(f, mx + 120, my + 30, bale, {"#": (40, 190, 220)})
            self._paint(f, mx + 150, my + 90, bale, {"#": (40, 190, 220)})
            return f
        classic = scene(disc, {"#": (51, 230, 255)})
        cosmic = scene(ring, {"#": (2, 233, 238), "o": (136, 255, 255)})
        r = S.MAP_RECT
        pos, st, det = find_marker(classic, r, MinimapConfig())                    # Classic: unchanged behaviour
        self.assertEqual(st, Status.OK, det); self.assertLessEqual(abs(pos[0] - 42.5), 1)
        pos, st, _ = find_marker(cosmic, r, MinimapConfig())                       # Classic rule: the ring is no 'dot'
        self.assertEqual(st, Status.AMBIGUOUS)
        pos, st, det = find_marker(cosmic, r, MinimapConfig(), style="cosmic")     # Cosmic profile
        self.assertEqual(st, Status.OK, det)
        self.assertLessEqual(abs(pos[0] - 42.5), 1); self.assertLessEqual(abs(pos[1] - 52.5), 1)
        self.assertEqual(find_marker(classic, r, MinimapConfig(), style="cosmic")[1], Status.AMBIGUOUS)  # never guess

    def test_marker_outside_frame_rect_and_colour_mismatch(self):
        f = S.scene()
        self.assertEqual(find_marker(f, (1300, 700, 1500, 900), MinimapConfig())[1], Status.OUT_OF_FRAME)
        blue_only = MinimapConfig(marker_hsv_lower=(100, 150, 150), marker_hsv_upper=(130, 255, 255))
        self.assertEqual(find_marker(f, S.MAP_RECT, blue_only)[1], Status.NOT_FOUND)


class TestVitals(unittest.TestCase):
    def test_fill_percentages(self):
        for hp, mp in ((100, 100), (63, 20), (5, 97)):
            f = S.scene(hp=hp, mp=mp)
            v, st, d = bar_percent(f, S.HP_RECT, "hp"); self.assertEqual(st, Status.OK, d)
            self.assertAlmostEqual(v.percent, hp, delta=1.5)
            v, st, d = bar_percent(f, S.MP_RECT, "mp"); self.assertEqual(st, Status.OK, d)
            self.assertAlmostEqual(v.percent, mp, delta=1.5)

    def test_refuses_empty_misaligned_or_unset(self):
        f = S.scene(hp=0)
        self.assertEqual(bar_percent(f, S.HP_RECT, "hp")[1], Status.EMPTY_OR_MISALIGNED)
        self.assertEqual(bar_percent(f, S.MP_RECT, "hp")[1], Status.EMPTY_OR_MISALIGNED)   # MP region read as HP
        g = S.scene(hp=0); g[750:757, 590:593] = (30, 20, 210)                              # stray red pixels
        v, st, det = bar_percent(g, S.HP_RECT, "hp")
        self.assertIsNone(v); self.assertEqual(st, Status.EMPTY_OR_MISALIGNED, det)
        self.assertEqual(bar_percent(f, None, "hp")[1], Status.NOT_CONFIGURED)
        self.assertEqual(bar_percent(f, (1300, 760, 1400, 770), "hp")[1], Status.OUT_OF_FRAME)


if __name__ == "__main__":
    unittest.main()
