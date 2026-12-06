"""R5: the status-bar statistics reader (msbot/perception/stats.py).

- Fixture tests (committed files only, never skipped): small crops of lab video frames (tests/fixtures/stats, text
  read by eye in cases.json) and lossless captures of ANOTHER client and character (tests/fixtures/live/perion_*.png,
  levels 8 and 9). Negative cases: altered glyphs, a covered label, degraded frames, unknown level digits.
- Tracker tests: synthetic reading sequences, plus the real fixture readings across a level-up.
- Video test: skipped when the lab recording is not on this machine.
"""
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from msbot.observation import Status
from msbot.perception import stats

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
STATS_FIX = FIX / "stats"
VIDEO = Path("C:/GIT/MapleStoryFarmingBot/data_lab/lab_videos/batch_20261206-085950_v3-fsoe.mp4")

# lossless captures of another client (1366x768) and character; text read by eye
PERION = {
    "perion_hp0.png": (827, 9845, 8),
    "perion_blink.png": (827, 9845, 8),
    "perion_template_source.png": (827, 9845, 8),
    "perion_hp_dark_flash.png": (835, 9940, 8),
    "perion_hp_drain_anim.png": (26, 209, 9),
    "perion_many_monsters.png": (77, 620, 9),
}
# frames of a lower-quality recording (blurred status bar): EXP 1 [1.09%] / 7 [7.61%], level 4 (no tile reference)
DEGRADED = {"MG_00000.png": (1, 109), "MG_00138.png": (1, 109), "MG_00322.png": (1, 109),
            "SP_00000.png": (7, 761), "SP_00092.png": (7, 761), "SP_00138.png": (7, 761), "SP_00460.png": (7, 761),
            "SP_00552.png": (7, 761), "SP_00782.png": (7, 761)}


def lab_frame(name):
    """An 800x600 lab-sized frame: a dark canvas with the fixture's level box and EXP text at their own positions."""
    case = json.loads((STATS_FIX / "cases.json").read_text())[name]
    canvas = np.full((600, 800, 3), 38, np.uint8)
    for part, box in (("lv", case["lv_box"]), ("exp", case["exp_box"])):
        x0, y0, x1, y1 = box
        canvas[y0:y1, x0:x1] = cv2.imread(str(STATS_FIX / f"{name}_{part}.png"))
    return canvas, case


def reading(exp, pct_h, level):
    return stats.StatsReading(exp, pct_h, level, Status.OK if exp is not None else Status.NOT_FOUND, "")


class TestAssets(unittest.TestCase):
    def test_references_are_unique_and_named(self):
        small, tile = stats.load_glyphs()
        self.assertEqual(sorted(small.values()), sorted("0123456789.%"))
        self.assertEqual(sorted(tile.values()), ["0", "1", "8", "9"])     # only digits seen in recordings
        data = json.loads((stats.ASSETS / "glyphs.json").read_text())
        for table in ("small", "tile"):
            for ch, g in data[table].items():
                self.assertTrue(g["sources"], f"{table} '{ch}' has no recorded source")


class TestLabFixtures(unittest.TestCase):
    def test_reads_exp_percentage_and_level(self):
        for name in ("lab_4160", "lab_25910", "lab_2870", "lab_0"):
            with self.subTest(name):
                frame, case = lab_frame(name)
                r = stats.StatsReader().read(frame)
                self.assertEqual(r.status, Status.OK, r.detail)
                self.assertEqual((r.exp, r.pct_h, r.level), (case["exp"], case["pct_h"], case["level"]))

    def test_label_position_is_found_again_after_a_move(self):
        reader = stats.StatsReader()
        frame, case = lab_frame("lab_4160")
        self.assertEqual(reader.read(frame).exp, 4160)
        moved = np.full_like(frame, 38)
        moved[:-5, 7:] = frame[5:, :-7]                 # the whole bar 5 px up, 7 px right
        r = reader.read(moved)
        self.assertEqual((r.exp, r.pct_h, r.level), (4160, 5, 100))

    def test_one_altered_pixel_in_a_digit_gives_none(self):
        frame, _ = lab_frame("lab_25910")
        reader = stats.StatsReader()
        self.assertEqual(reader.read(frame).exp, 25910)
        x, y = reader._exp_at
        runs = stats.exp_glyphs(frame, (x, y), reader.exp_tpl.shape)
        gx = runs[1][0]                                  # the '5'
        patch = frame[y + stats.GLYPH_TOP + 3, gx + 2]
        frame[y + stats.GLYPH_TOP + 3, gx + 2] = 255 if patch.min() < 128 else 50
        r = reader.read(frame)
        self.assertIsNone(r.exp)
        self.assertIsNone(r.pct_h)
        self.assertEqual(r.status, Status.NOT_FOUND)
        self.assertEqual(r.level, 100)                   # the level is read on its own

    def test_covered_exp_label_gives_none(self):
        frame, _ = lab_frame("lab_4160")
        frame[565:582, 436:466] = 38
        r = stats.StatsReader().read(frame)
        self.assertEqual((r.exp, r.pct_h, r.status), (None, None, Status.NOT_FOUND))
        self.assertEqual(r.level, 100)

    def test_unknown_level_digit_gives_level_none(self):
        frame, _ = lab_frame("lab_4160")
        reader = stats.StatsReader()
        self.assertEqual(reader.read(frame).level, 100)
        # draw a light bar into the left half of the last tile's '0' hole: a shape no recorded digit has
        tiles = stats.level_tiles(frame, reader._lv_at, reader.lv_tpl.shape)
        tx, ly = tiles[2][0], reader._lv_at[1]
        frame[ly + 8:ly + 10, tx + 4:tx + 6] = (230, 235, 255)
        self.assertNotEqual(stats.level_tiles(frame, reader._lv_at, reader.lv_tpl.shape)[2][1], tiles[2][1])
        r = reader.read(frame)
        self.assertIsNone(r.level)
        self.assertEqual(r.exp, 4160)                    # the EXP text is unaffected

    def test_no_status_bar_gives_none(self):
        rng = np.random.default_rng(1)
        for frame in (np.zeros((600, 800, 3), np.uint8), rng.integers(0, 256, (600, 800, 3), dtype=np.uint8)):
            r = stats.StatsReader().read(frame)
            self.assertEqual((r.exp, r.pct_h, r.level), (None, None, None))
        self.assertEqual(stats.StatsReader().read(None).status, Status.SKIPPED)


class TestOtherClientFixtures(unittest.TestCase):
    """Lossless 1366x768 captures of a different client and character (levels 8 and 9)."""

    def test_reads_every_capture(self):
        reader = stats.StatsReader()
        for name, want in PERION.items():
            with self.subTest(name):
                r = reader.read(cv2.imread(str(FIX / "live" / name)))
                self.assertEqual((r.exp, r.pct_h, r.level), want, r.detail)

    def test_degraded_frames_never_give_a_wrong_value(self):
        reader = stats.StatsReader()
        for name, (exp, pct_h) in DEGRADED.items():
            with self.subTest(name):
                r = reader.read(cv2.imread(str(FIX / "real" / name)))
                self.assertIn(r.exp, (None, exp))
                self.assertIn(r.pct_h, (None, pct_h))
                self.assertIsNone(r.level)               # '4' has no recorded reference: never guessed


class TestNeedBounds(unittest.TestCase):
    def test_real_readings_pin_the_requirement(self):
        # level 8 of the other client: 827 [98.45%] and 835 [99.40%] both admit exactly 840
        self.assertEqual(stats.need_bounds(827, 9845), (840, 840))
        self.assertEqual(stats.need_bounds(835, 9940), (840, 840))
        lo, hi = stats._meet(stats.need_bounds(26, 209), stats.need_bounds(77, 620))
        self.assertLessEqual(lo, hi)
        self.assertEqual(stats.need_bounds(0, 0), (1, None))


class TestTracker(unittest.TestCase):
    def feed(self, seq, confirm=2, dt=0.5):
        tr = stats.ExpTracker(confirm)
        t = 0.0
        for item in seq:
            for _ in range(confirm):
                tr.update(t, reading(*item))
                t += dt
        return tr.summary()

    def test_same_level_gains_and_rate(self):
        s = self.feed([(4160, 5, 100), (4180, 5, 100), (4500, 5, 100)])
        self.assertEqual(s.exp_gained, 340)
        self.assertEqual(s.exp_gained_range, (340, 340))
        self.assertEqual(s.levels_gained, 0)
        self.assertAlmostEqual(s.exp_per_hour, 340 * 3600 / s.elapsed_s)
        self.assertEqual(s.current, (100, 4500, 0.05))

    def test_single_frame_misread_is_not_counted(self):
        tr = stats.ExpTracker()
        for t, item in enumerate([(4160, 5, 100), (4160, 5, 100), (9999, 5, 100), (4160, 5, 100),
                                  (4180, 5, 100), (4180, 5, 100)]):
            tr.update(float(t), reading(*item))
        self.assertEqual(tr.summary().exp_gained, 20)

    def test_unreadable_frames_do_not_break_confirmation(self):
        tr = stats.ExpTracker()
        for t, item in enumerate([(100, 1, 100), (None, None, None), (100, 1, 100), (150, 1, 100),
                                  (None, None, 100), (150, 1, 100)]):
            tr.update(float(t), reading(*item))
        s = tr.summary()
        self.assertEqual(s.exp_gained, 50)
        self.assertEqual((s.frames, s.frames_read), (6, 4))

    def test_level_up_read_from_the_tiles_with_real_values(self):
        # the other client's real readings, in value order: need(8) = 840 is pinned, so the gain is exact
        s = self.feed([(827, 9845, 8), (835, 9940, 8), (26, 209, 9), (77, 620, 9)])
        self.assertEqual(s.exp_gained, (840 - 827) + 26 + (77 - 26))
        self.assertEqual((s.levels_gained, s.levels_inferred), (1, 0))

    def test_level_up_with_loose_requirement_gives_a_range_only(self):
        s = self.feed([(4160, 5, 100), (12, 0, 101)])
        self.assertIsNone(s.exp_gained)
        lo, hi = s.exp_gained_range
        self.assertLess(lo, hi)
        self.assertEqual(s.levels_gained, 1)
        self.assertIsNone(s.exp_per_hour)

    def test_level_up_inferred_from_a_percentage_fall_without_levels(self):
        s = self.feed([(827, 9845, None), (835, 9940, None), (26, 209, None)])
        self.assertEqual(s.exp_gained, (840 - 827) + 26)
        self.assertEqual((s.levels_gained, s.levels_inferred), (1, 1))

    def test_loss_at_the_same_level_counts_negative(self):
        s = self.feed([(5000, 6, 100), (4500, 5, 100)])
        self.assertEqual(s.exp_gained, -500)

    def test_unexplained_changes_stop_the_figures(self):
        cases = {
            "small fall, no level": [(5000, 60, None), (4500, 54, None)],
            "two levels": [(100, 9000, 8), (5, 50, 10)],
            "level drop": [(100, 50, 9), (120, 60, 8)],
            "inconsistent percentage": [(1000, 1000, 50), (2000, 1000, 50)],
        }
        for name, seq in cases.items():
            with self.subTest(name):
                s = self.feed(seq)
                self.assertIsNone(s.exp_gained)
                self.assertIsNone(s.levels_gained)
                self.assertIsNotNone(s.unresolved)

    def test_long_gap_without_level_is_unresolved_but_fine_with_level(self):
        for level, resolved in ((None, False), (100, True)):
            tr = stats.ExpTracker()
            for t, exp in ((0, 4160), (1, 4160), (30, 4500), (31, 4500)):
                tr.update(float(t), reading(exp, 5, level))
            self.assertEqual(tr.summary().exp_gained is not None, resolved)

    def test_reset(self):
        tr = stats.ExpTracker()
        for t in range(2):
            tr.update(float(t), reading(5, 0, 100))
        tr.reset()
        self.assertIsNone(tr.summary().start)


@unittest.skipUnless(VIDEO.exists(), "lab recording not available")
class TestRecordedSession(unittest.TestCase):
    """V3 FSoE session 1: the report reads the game counter 4,160 -> 6,740 (+2,580)."""

    def test_session_gain_matches_the_report(self):
        cap = cv2.VideoCapture(str(VIDEO))
        fps = cap.get(cv2.CAP_PROP_FPS)
        reader, tr, i = stats.StatsReader(), stats.ExpTracker(), 0
        while i / fps < 303.0:
            if i % 15:
                ok = cap.grab()
            else:
                ok, f = cap.read()
                if ok:
                    tr.update(i / fps, reader.read(f))
            if not ok:
                break
            i += 1
        cap.release()
        s = tr.summary()
        self.assertEqual(s.start, (100, 4160, 0.05))
        self.assertEqual(s.current[1], 6740)
        self.assertEqual(s.exp_gained, 2580)
        self.assertEqual(s.levels_gained, 0)
        self.assertGreater(s.frames_read / s.frames, 0.95)


if __name__ == "__main__":
    unittest.main()
