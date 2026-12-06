"""R5: the status-bar statistics reader (msbot/perception/stats.py).

- Fixture tests (committed files only, never skipped): small crops of lab video frames (tests/fixtures/stats, text
  read by eye in cases.json), lossless captures of ANOTHER client and character (tests/fixtures/live/perion_*.png,
  levels 8 and 9), and the user's lab-client level captures (tests/fixtures/stats/levels, levels 2-7, 23, 45, 67, 123,
  145, 167; levels.json). Negative cases: altered glyphs, a covered label, degraded frames, unknown level digits.
- Fail-closed guards (review fix cycle 1): covered or dimmed level tiles, vanished text glyphs, malformed strings,
  partly covered or duplicated labels; each guard has a test that fails when the guard is weakened.
- Tracker tests: synthetic reading sequences, plus the real fixture readings across a level-up.
- Video test: skipped when the lab recording is not in this checkout's data_lab/lab_videos.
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
LEVELS_FIX = STATS_FIX / "levels"
VIDEO = HERE.parent / "data_lab" / "lab_videos" / "batch_20261206-085950_v3-fsoe.mp4"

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


def erase_glyph(frame, reader, index):
    """Paint the index-th inked run of the EXP text with the background column just left of it."""
    x, y = reader._exp_at
    th = reader.exp_tpl.shape[0]
    gx, w = stats.exp_glyphs(frame, (x, y), reader.exp_tpl.shape)[index][:2]
    frame[y:y + th, gx:gx + w] = frame[y:y + th, gx - 1:gx]
    return frame


def synthetic_runs(text, gaps=None, first_gap=2, x0=100):
    """Runs as exp_glyphs gives them, for a text drawn with the recorded glyph bitmaps; gaps[i] = empty columns
    after the i-th character (default 1)."""
    small, _ = stats.load_glyphs()
    bitmap = {ch: bm for bm, ch in small.items()}
    runs, x = [], x0 + first_gap
    for i, ch in enumerate(text):
        if ch in "[]":
            runs.append((x, 2, "green", None))
            w = 2
        else:
            w = len(bitmap[ch].split("/")[0])
            runs.append((x, w, "white", bitmap[ch]))
        x += w + (gaps or {}).get(i, 1)
    return runs


class TileScene:
    """lab_4160 (level 100) and the same row with its second tile replaced by the first: 110 (both recorded tiles)."""

    def setUp(self):
        self.f100, _ = lab_frame("lab_4160")
        reader = stats.StatsReader()
        reader.read(self.f100)
        (self.lx, self.ly), (self.th, self.tw) = reader._lv_at, reader.lv_tpl.shape
        self.tx = [x for x, _, _ in stats.level_tiles(self.f100, reader._lv_at, reader.lv_tpl.shape)]
        self.f110 = self.f100.copy()
        rows = slice(self.ly - 2, self.ly + self.th + 2)
        self.f110[rows, self.tx[1]:self.tx[1] + 12] = self.f100[rows, self.tx[0]:self.tx[0] + 12]
        self.bg = self.f100[self.ly + 5, self.lx + self.tw + 39].copy()      # the box right of the last tile

    def level(self, frame):
        return stats.StatsReader().read(frame).level

    def cover(self, frame, xa, xb, alpha=None):
        g = frame.copy()
        box = (slice(self.ly - 3, self.ly + self.th + 3), slice(xa, xb))
        g[box] = self.bg if alpha is None else (g[box] * alpha).astype(np.uint8)
        return g

    def row(self, digits, start):
        """The lab box with its tiles removed (a box column repeated), then recorded tiles '1' / '0' (each with its
        1 px shadow) drawn as `digits` from `start` px right of the label: any layout, recorded or hypothetical."""
        rows, x0 = slice(self.ly - 3, self.ly + self.th + 3), self.lx + self.tw
        g = self.f100.copy()
        g[rows, x0:x0 + stats.TILE_SPAN + 4] = self.f100[rows, x0 + 39:x0 + 40]
        cells = {"1": self.f100[rows, self.tx[0]:self.tx[0] + 12], "0": self.f100[rows, self.tx[1]:self.tx[1] + 12]}
        for k, d in enumerate(digits):
            g[rows, x0 + start + 12 * k:x0 + start + 12 * k + 12] = cells[d]
        return g

    def paint(self, frame, xa, xb, colour, alpha=1.0):
        g = frame.copy()
        box = (slice(self.ly - 3, self.ly + self.th + 3), slice(xa, xb))
        g[box] = np.clip(np.round(alpha * np.array(colour, float) + (1 - alpha) * g[box]), 0, 255).astype(np.uint8)
        return g


class TestAssets(unittest.TestCase):
    def test_references_are_unique_and_named(self):
        small, tile = stats.load_glyphs()
        self.assertEqual(sorted(small.values()), sorted("0123456789.%"))
        self.assertEqual(sorted(tile.values()), list("0123456789"))     # every digit (2-7: the user's captures)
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


class TestLevelAnchor(TileScene, unittest.TestCase):
    """B1: the level row is anchored (centred, plain box around it); any covered tile position gives None."""

    def test_composed_row_reads(self):
        self.assertEqual((self.level(self.f100), self.level(self.f110)), (100, 110))

    def test_hidden_tiles_give_none(self):
        t = self.tx
        hides = {"tile 3": (t[2] - 1, t[2] + 12), "tiles 2-3": (t[1] - 1, t[2] + 12), "leading tile": (t[0] - 1, t[0] + 12),
                 "tiles 1-2": (t[0] - 1, t[1] + 12), "middle tile": (t[1] - 1, t[1] + 12)}
        for level, frame in ((100, self.f100), (110, self.f110)):
            for name, (xa, xb) in hides.items():
                with self.subTest(level=level, hidden=name):
                    self.assertIsNone(self.level(self.cover(frame, xa, xb)))

    def test_translucent_box_gives_none(self):
        t, end = self.tx, self.lx + self.tw + stats.TILE_SPAN
        boxes = {"edge between tiles 2 and 3": (t[2] - 1, end, 0.4), "edge between tiles 1 and 2": (t[1] - 1, end, 0.4),
                 "over the label and tile 1": (self.lx - 5, t[0] + 12, 0.4), "light over tile 3": (t[2] - 1, end, 0.6)}
        for level, frame in ((100, self.f100), (110, self.f110)):
            for name, (xa, xb, alpha) in boxes.items():
                with self.subTest(level=level, box=name):
                    self.assertIsNone(self.level(self.cover(frame, xa, xb, alpha)))

    def test_cover_beside_a_hypothetical_row_gives_none(self):
        # N1: if a 2-digit row were drawn right- or left-aligned, one cover would leave a single centred tile; the
        # box colour beside it rejects it. The recorded tooltip turns the box's (19, 19, 19) into (53, 9, 13).
        x0 = self.lx + self.tw
        self.assertEqual(self.level(self.row("1", 14)), 1)          # a centred single tile reads
        tooltip = lambda a: (np.array([53, 9, 13], float) - (1 - a) * 19) / a       # noqa: E731
        cases = {"10 right-aligned, tile 2 covered": ("10", 14, x0 + 26, x0 + 50),
                 "11 left-aligned, tile 1 covered": ("11", 2, x0, x0 + 14),
                 "11 left-aligned, label and tile 1 covered": ("11", 2, self.lx - 5, x0 + 14)}
        for name, (digits, start, xa, xb) in cases.items():
            plain = self.row(digits, start)
            self.assertIsNone(self.level(plain), name)              # off-centre as drawn
            for cover, (colour, alpha) in {"tooltip a=0.8": (tooltip(0.8), 0.8), "tooltip opaque": ((53, 9, 13), 1.0),
                                           "black opaque": ((0, 0, 0), 1.0),
                                           "mid grey opaque": ((100, 100, 100), 1.0)}.items():
                with self.subTest(name, cover=cover):
                    self.assertIsNone(self.level(self.paint(plain, xa, xb, colour, alpha)))

    def test_narrower_last_tile_gives_none(self):
        # TILE_W admits 10-12 px: a last tile measured 10 px wide moves the sum to 38, outside (39, 41)
        g = self.f100.copy()
        rows, last = slice(self.ly - 3, self.ly + self.th + 3), self.tx[2] + 10
        g[rows, last] = self.f100[rows, last + 1]        # the tile's last column becomes its shadow ...
        g[rows, last + 1] = self.f100[rows, last + 3]    # ... and the shadow column becomes box
        self.assertIsNone(self.level(g))

    def test_light_mark_beside_the_tiles_gives_none(self):
        x0 = self.lx + self.tw
        # between the label and tile 1; right of the last tile; the last tile's own shadow column (which only
        # TILE_BG_V checks: the box colour check skips the shadows)
        for x in (x0, x0 + 39, self.tx[2] + 11):
            with self.subTest(x=x - x0):
                g = self.f110.copy()
                g[self.ly + 4:self.ly + 7, x] = 255  # 3 light pixels: too few for a tile column
                self.assertIsNone(self.level(g))


class TestTextGuards(unittest.TestCase):
    """Each fail-closed rule of the EXP text, on real fixture glyphs and on recorded glyph bitmaps."""

    def test_vanished_glyph_gives_none(self):
        cases = {"the '1' of 25910": ("lab_25910", 3), "the '1' of 0.31%": ("lab_25910", 9), "the '.'": ("lab_4160", 6),
                 "the '['": ("lab_4160", 4), "the ']'": ("lab_4160", 10), "the leading '4'": ("lab_4160", 0)}
        for name, (fixture, index) in cases.items():
            with self.subTest(name):
                frame, case = lab_frame(fixture)
                reader = stats.StatsReader()
                self.assertEqual(reader.read(frame).exp, case["exp"])
                r = reader.read(erase_glyph(frame, reader, index))
                self.assertEqual((r.exp, r.pct_h, r.status), (None, None, Status.NOT_FOUND), r.detail)

    def test_recorded_gaps_read(self):
        # a leading '1' starts 3 px after the label; two '1's are 4 px apart (both recorded)
        runs = synthetic_runs("11[0.11%]", gaps={0: 4, 5: 4}, first_gap=3)
        self.assertEqual(stats.parse_exp_text(runs, stats.load_glyphs()[0], 100)[:2], (11, 11))
        self.assertEqual(stats.parse_exp_text(synthetic_runs("4160[0.05%]"), stats.load_glyphs()[0], 100)[:2],
                         (4160, 5))

    def test_a_wider_gap_ends_the_text(self):
        # 5 px: what a vanished '.' leaves between two digits; the first glyph 5 px from the label
        small = stats.load_glyphs()[0]
        self.assertEqual(stats.parse_exp_text(synthetic_runs("4160[0.05%]", gaps={0: 5}), small, 100)[:2], (None, None))
        self.assertEqual(stats.parse_exp_text(synthetic_runs("4160[0.05%]", first_gap=5), small, 100)[:2], (None, None))

    def test_malformed_strings_give_none(self):
        small = stats.load_glyphs()[0]
        for text in ("4160[005%]", "4160[0.05]", "4160[0.05%", "04160[0.05%]", "4160[0.5%]", "4160[100.00%]",
                     "4160[.05%]", "[0.05%]", "4160", "4160[0.05%%]", "4160[0..05%]"):
            with self.subTest(text):
                self.assertEqual(stats.parse_exp_text(synthetic_runs(text), small, 100)[:2], (None, None))


class TestLabelGuards(unittest.TestCase):
    def test_partly_covered_label_gives_none(self):
        frame, _ = lab_frame("lab_4160")
        reader = stats.StatsReader()
        reader.read(frame)
        (ex, ey), (lx, ly) = reader._exp_at, reader._lv_at
        for w in (5, 7):                             # label scores 0.84 and 0.78 at the true position
            with self.subTest(exp_label_cover=w):
                g = frame.copy()
                g[ey:ey + 17, ex:ex + w] = 38
                r = stats.StatsReader().read(g)
                self.assertEqual((r.exp, r.level), (None, 100))
        g = frame.copy()
        g[ly:ly + 17, lx:lx + 5] = 38                # score 0.77
        r = stats.StatsReader().read(g)
        self.assertEqual((r.exp, r.level), (4160, None))

    def test_duplicated_label_gives_none(self):
        frame, _ = lab_frame("lab_4160")
        reader = stats.StatsReader()
        reader.read(frame)
        (ex, ey), (lx, ly) = reader._exp_at, reader._lv_at
        for cover in (0, 5):                         # an exact copy (1.00) and a near copy (0.84)
            with self.subTest(copy_cover=cover):
                g = frame.copy()
                g[500:517, 100:220] = frame[ey:ey + 17, ex:ex + 120]
                g[500:517, 100:100 + cover] = 38
                r = stats.StatsReader().read(g)
                self.assertEqual((r.exp, r.level), (None, 100))
        g = frame.copy()
        g[500:521, 300:367] = frame[ly - 2:ly + 19, lx:lx + 67]
        r = stats.StatsReader().read(g)
        self.assertEqual((r.exp, r.level), (4160, None))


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
                self.assertIn(r.level, (None, 4))        # never a wrong level (blurred: reads None today)


class TestLevelReferences(unittest.TestCase):
    """The user's lab-client level captures (2026-12-06): every digit 0-9, and the 1-, 2- and 3-tile row layouts."""

    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads((LEVELS_FIX / "levels.json").read_text())
        cls.tile = stats.load_glyphs()[1]
        cls.by_bitmap = {bm: ch for (bm, _), ch in cls.tile.items()}
        cls.offset = {ch: off for (_, off), ch in cls.tile.items()}

    def test_level_boxes_read_their_level(self):
        # the level box of a full status bar, at the bottom of an 800x600 frame: read end to end; the tiles sit at
        # the recorded centred positions (+14; +8 / +20; +2 / +14 / +26)
        boxes = {n: c for n, c in self.cases.items() if c["kind"].startswith("level box")}
        self.assertEqual(sorted(c["level"] for c in boxes.values()), [2, 23, 123])
        for name, case in boxes.items():
            with self.subTest(name):
                box = cv2.imread(str(LEVELS_FIX / name))
                frame = np.full((600, 800, 3), 38, np.uint8)
                frame[600 - box.shape[0]:, :box.shape[1]] = box
                reader = stats.StatsReader()
                r = reader.read(frame)
                self.assertEqual(r.level, case["level"], r.detail)
                tiles = stats.level_tiles(frame, reader._lv_at, reader.lv_tpl.shape)
                edge = reader._lv_at[0] + reader.lv_tpl.shape[1]
                self.assertEqual([x - edge for x, _, _ in tiles], case["tile_x"])

    def test_tile_crops_give_their_digits(self):
        # tight crops of the tiles (no label): each run is one digit; a whole tile (11 x 13) matches its reference
        # exactly, a tile the crop cut on one side still matches its bitmap and its offset along the whole dimension
        crops = {n: c for n, c in self.cases.items() if c["kind"] == "tile crop"}
        self.assertEqual(len(crops), 12)
        for name, case in crops.items():
            with self.subTest(name):
                cells = stats.tile_cells(cv2.imread(str(LEVELS_FIX / name)))
                digits = "".join(self.by_bitmap.get(bm, "?") for _, _, _, bm, _ in cells)
                self.assertEqual(digits, str(case["level"]))
                for (i, j, h, bm, off), ch in zip(cells, digits):
                    if j - i == 11:
                        self.assertEqual(off[0], self.offset[ch][0])
                    if h == 13:
                        self.assertEqual(off[1], self.offset[ch][1])
                    if (j - i, h) == (11, 13):
                        self.assertEqual(self.tile[(bm, off)], ch)

    def test_every_digit_is_seen_whole_in_each_dimension(self):
        # every reference offset is measured, not assumed: each digit appears in some fixture with a whole width and
        # in some fixture with a whole height (the '4' only in two different crops)
        seen = {}
        for name, case in self.cases.items():
            img = cv2.imread(str(LEVELS_FIX / name))
            if case["kind"] == "tile crop":
                cells = stats.tile_cells(img)
            else:
                frame = np.full((600, 800, 3), 38, np.uint8)
                frame[600 - img.shape[0]:, :img.shape[1]] = img
                reader = stats.StatsReader()
                reader.read(frame)
                lx, ly = reader._lv_at
                th, tw = reader.lv_tpl.shape
                cells = stats.tile_cells(frame[ly - 2:ly + th + 2, lx + tw:lx + tw + stats.TILE_SPAN])
            for (i, j, h, bm, off), ch in zip(cells, str(case["level"])):
                s = seen.setdefault(ch, [False, False])
                s[0] |= j - i == 11
                s[1] |= h == 13
        self.assertEqual({ch: s for ch, s in seen.items() if s != [True, True]}, {})
        self.assertEqual(sorted(seen), list("1234567"))


class TestNeedBounds(unittest.TestCase):
    def test_real_readings_pin_the_requirement(self):
        # level 8 of the other client: 827 [98.45%] and 835 [99.40%] both admit exactly 840
        self.assertEqual(stats.need_bounds(827, 9845), (840, 840))
        self.assertEqual(stats.need_bounds(835, 9940), (840, 840))
        lo, hi = stats._meet(stats.need_bounds(26, 209), stats.need_bounds(77, 620))
        self.assertLessEqual(lo, hi)
        self.assertEqual(stats.need_bounds(0, 0), (1, None))

    def test_impossible_pairs_have_no_bounds(self):
        # 0 EXP cannot show 0.05 %; 5 EXP cannot show 99.99 % (no integer requirement fits): no inverted range
        self.assertIsNone(stats.need_bounds(0, 5))
        self.assertIsNone(stats.need_bounds(5, 9999))
        self.assertIsNone(stats._meet(None, (1, None)))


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
        self.assertEqual((s.exp_gained_range, s.accounted_range, s.partial), ((340, 340), (340, 340), False))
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
        self.assertEqual((s.levels_gained, s.levels_read, s.levels_inferred, s.assumptions), (1, 1, 0, ()))

    def test_level_up_with_loose_requirement_gives_a_range_only(self):
        s = self.feed([(4160, 5, 100), (12, 0, 101)])
        self.assertIsNone(s.exp_gained)
        lo, hi = s.exp_gained_range
        self.assertLess(lo, hi)
        self.assertEqual(s.levels_gained, 1)
        self.assertIsNone(s.exp_per_hour)

    def test_level_up_inferred_from_a_percentage_fall_without_levels(self):
        s = self.feed([(827, 9845, None), (835, 9940, None), (26, 209, None)])
        self.assertIsNone(s.exp_gained)                  # rests on assumptions: the range only, labelled
        self.assertIsNone(s.levels_gained)
        self.assertIsNone(s.exp_per_hour)
        self.assertEqual(s.exp_gained_range, ((840 - 827) + 26,) * 2)
        self.assertEqual((s.levels_read, s.levels_inferred), (0, 1))
        self.assertEqual(s.assumptions, tuple(sorted((stats.ASSUME_LEVEL_UP, stats.ASSUME_SAME_LEVEL))))

    def test_rise_without_level_is_labelled_as_assumed(self):
        s = self.feed([(4160, 5, None), (4500, 5, None)])
        self.assertIsNone(s.exp_gained)
        self.assertIsNone(s.levels_gained)
        self.assertEqual((s.exp_gained_range, s.assumptions), ((340, 340), (stats.ASSUME_SAME_LEVEL,)))
        self.assertEqual((s.accounted_range, s.partial), ((340, 340), False))   # assumed, but nothing excluded

    def test_value_read_again_adds_no_assumption(self):
        tr = stats.ExpTracker()
        for t, item in enumerate([(4160, 5, None)] * 2 + [(9999, 5, None)] + [(4160, 5, None)] * 2):
            tr.update(float(t), reading(*item))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.levels_gained, s.assumptions), (0, 0, ()))

    def test_long_gap_fall_without_level_is_unresolved(self):
        # 300 s without a readable status bar, during which two level-ups happened: never one inferred level-up, and
        # no figure that a consumer could show as the session gain (review MAJOR 2): only the accounted part, partial
        tr = stats.ExpTracker()
        for t in (0.0, 0.5):
            tr.update(t, reading(800, 8000, None))
        for k in range(600):
            tr.update(1.0 + k * 0.5, reading(None, None, None))
        for t in (301.0, 301.5):
            tr.update(t, reading(300, 3000, None))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.levels_gained, s.exp_per_hour), (None,) * 4)
        self.assertEqual((s.accounted_range, s.partial), ((0, 0), True))
        self.assertEqual((s.excluded, s.levels_inferred), (1, 0))
        self.assertIn(stats.ASSUME_GAP_EXCLUDED, s.assumptions)
        self.assertNotIn(stats.ASSUME_LEVEL_UP, s.assumptions)
        self.assertIsNotNone(s.unresolved)
        self.assertEqual(s.current, (None, 300, 30.0))

    def test_character_switch_without_reset_never_gives_an_exact_figure(self):
        # character A 800 [80%] -> character B 50 [5%], no reset(), levels not read
        for gap, resolved in ((0.5, True), (20.0, False)):
            with self.subTest(gap=gap):
                tr = stats.ExpTracker()
                for t in (0.0, 0.5):
                    tr.update(t, reading(800, 8000, None))
                for t in (0.5 + gap, 1.0 + gap):
                    tr.update(t, reading(50, 500, None))
                s = tr.summary()
                self.assertIsNone(s.exp_gained)
                self.assertIsNone(s.levels_gained)
                self.assertIsNone(s.exp_per_hour)
                self.assertEqual(s.unresolved is None, resolved)
                if resolved:                             # only as a labelled assumption
                    self.assertIn(stats.ASSUME_LEVEL_UP, s.assumptions)

    def test_figures_recover_after_an_excluded_stretch(self):
        # a death with an unreadable level: that stretch is excluded, the current progress does not freeze and the
        # accounting resumes with the next valid readings (user, 2026-12-06), labelled, never exact
        s = self.feed([(5000, 6000, None), (4500, 5400, None), (4600, 5520, None)])
        self.assertIsNotNone(s.unresolved)
        self.assertIsNone(s.exp_gained)
        self.assertIsNone(s.exp_per_hour)
        self.assertEqual(s.current, (None, 4600, 55.2))
        self.assertEqual((s.exp_gained_range, s.accounted_range, s.partial, s.excluded), (None, (100, 100), True, 1))
        self.assertEqual(s.assumptions, tuple(sorted((stats.ASSUME_GAP_EXCLUDED, stats.ASSUME_SAME_LEVEL))))
        tr = stats.ExpTracker()                          # a long unreadable stretch, then readings again
        for t in (0.0, 0.5):
            tr.update(t, reading(4160, 5, 100))
        for k in range(40):
            tr.update(1.0 + k * 0.5, reading(None, None, None))
        for t, exp in ((21.0, 4500), (21.5, 4500), (22.0, 4520), (22.5, 4520), (23.0, 4560), (23.5, 4560)):
            tr.update(t, reading(exp, 5, None))
        s = tr.summary()
        self.assertEqual((s.exp_gained_range, s.accounted_range, s.excluded, s.exp_gained), (None, (60, 60), 1, None))
        self.assertEqual(s.current, (None, 4560, 0.05))

    def test_first_step_after_an_exclusion_never_reads_a_level_up(self):
        # a level drop (doubtful levels) is excluded; the next level change rests on the level-less rules only
        s = self.feed([(100, 8000, 9), (120, 8000, 8), (5, 50, 9)])
        self.assertEqual((s.levels_read, s.levels_inferred, s.levels_gained, s.excluded), (0, 1, None, 1))
        self.assertIn(stats.ASSUME_LEVEL_UP, s.assumptions)

    def test_doubtful_level_never_gives_a_read_level_up(self):
        # review MAJOR 1: level 9 throughout (need 125; 100 / 110 / 115 / 120 EXP at 80 / 88 / 92 / 96 %), one level
        # misread on confirmed values. A real level-up resets the EXP, so its % falls: a read +1 without that fall is
        # a contradiction and is excluded. No figure may then contain a level requirement (the plain rises total 20)
        cases = {
            # 9 -> 8 excluded; the misread 8 is then used and 8 -> 9 read: 5d97e57 counted a level-up (range 135)
            "S1 level misread lower on two values": ([(100, 8000, 9), (110, 8800, 8), (115, 9200, 8), (120, 9600, 9)],
                                                    (5, 5), 2),
            # a +1 misread before any doubt: 5d97e57 counted 9 -> 10 as a read level-up (range 140)
            "S2 level misread higher on one value": ([(100, 8000, 9), (110, 8800, 10), (115, 9200, 9),
                                                      (120, 9600, 9)], (10, 10), 1),
        }
        for name, (seq, accounted, excluded) in cases.items():
            with self.subTest(name):
                s = self.feed(seq)
                self.assertEqual((s.levels_read, s.levels_inferred), (0, 0))
                self.assertEqual((s.accounted_range, s.excluded, s.partial), (accounted, excluded, True))
                self.assertEqual((s.exp_gained, s.exp_gained_range, s.levels_gained, s.exp_per_hour), (None,) * 4)
                self.assertNotIn(stats.ASSUME_LEVEL_UP, s.assumptions)

    def test_level_up_without_a_percentage_fall_is_excluded(self):
        # the same rule on its own: a +1 level with a rising % is excluded and labelled; with a falling % it is read
        s = self.feed([(100, 8000, 9), (110, 8800, 10)])
        self.assertEqual((s.levels_read, s.excluded, s.partial, s.accounted_range), (0, 1, True, (0, 0)))
        self.assertIn("did not fall", s.unresolved)
        s = self.feed([(100, 8000, 9), (110, 8000, 10)])  # an unchanged % is no fall either
        self.assertEqual((s.levels_read, s.excluded), (0, 1))
        s = self.feed([(100, 8000, 9), (110, 80, 10)])
        self.assertEqual((s.levels_read, s.excluded, s.partial, s.exp_gained_range), (1, 0, False, (135, 135)))

    def test_same_value_at_the_next_level_is_never_a_level_up(self):
        # review minor 2: one (exp, %) re-confirmed at level + 1 (a transient between) gives no exact figure
        tr = stats.ExpTracker()
        for t, item in enumerate([(835, 9940, 100)] * 2 + [(1, 1, 100)] + [(835, 9940, 101)] * 2):
            tr.update(float(t) * 0.5, reading(*item))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.levels_gained, s.levels_read, s.excluded), (None, None, 0, 1))
        self.assertEqual((s.exp_gained_range, s.accounted_range), (None, (0, 0)))

    def test_same_value_after_a_level_less_reconfirmation_is_never_a_level_up(self):
        # review minor 1: the value is re-confirmed WITHOUT a level in between, then at level + 1; single readings
        # 0.5 s apart. 5d97e57 adopted 101 without any step and gave an exact -834 for (835 -> 1) at "the same level"
        seq = ([(835, 9940, 100)] * 2 + [(1, 1, 100)] + [(835, 9940, None)] * 2 + [(1, 1, 100)]
               + [(835, 9940, 101)] * 2 + [(1, 11, 101)] * 2)
        tr = stats.ExpTracker()
        for k, item in enumerate(seq):
            tr.update(k * 0.5, reading(*item))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.levels_gained, s.exp_per_hour, s.exp_gained_range), (None,) * 4)
        self.assertEqual((s.levels_read, s.excluded, s.partial), (0, 1, True))
        self.assertEqual(s.unresolved, "EXP 835 [99.40%] read at level 100 and at level 101")
        lo, hi = s.accounted_range
        self.assertGreaterEqual(lo, 0)                   # never the "same level" loss of 834

    def test_same_value_at_another_level_takes_the_level_path(self):
        # 100 -> 99 -> 100 on one EXP value: never a read level-up with an exact gain
        tr = stats.ExpTracker()
        seq = ([(827, 9845, 100)] * 2 + [(835, 9940, 100)] * 2 + [(1, 1, 100)] + [(835, 9940, 99)] * 2
               + [(1, 1, 100)] + [(26, 209, 100)] * 2)
        for t, item in enumerate(seq):
            tr.update(float(t) * 0.5, reading(*item))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.levels_gained, s.levels_read), (None, None, 0))
        self.assertIsNotNone(s.unresolved)

    def test_level_less_stretch_between_the_same_level_stays_exact(self):
        s = self.feed([(4160, 5, 100), (4180, 5, None), (4200, 5, None), (4220, 5, 100), (4300, 5, 100)])
        self.assertEqual((s.exp_gained, s.levels_gained, s.assumptions), (140, 0, ()))
        self.assertIsNotNone(s.exp_per_hour)

    def test_level_less_stretch_otherwise_stays_a_range(self):
        cases = {
            "still open at the end": [(4160, 5, 100), (4180, 5, None)],
            "no level read before it": [(4160, 5, None), (4180, 5, None), (4200, 5, 100)],
            "another level read after it": [(4160, 5, 100), (4180, 5, None), (4200, 5, 101)],
            "an inferred level-up inside it": [(827, 9845, 8), (835, 9940, None), (26, 209, None), (77, 620, 9)],
        }
        for name, seq in cases.items():
            with self.subTest(name):
                s = self.feed(seq)
                self.assertIsNone(s.unresolved)
                self.assertIsNone(s.exp_gained)
                self.assertIsNone(s.levels_gained)
                self.assertIn(stats.ASSUME_SAME_LEVEL, s.assumptions)
        tr = stats.ExpTracker()                          # a step longer than GAP_MAX_S inside it: that step excluded
        for t, item in ((0, (4160, 5, 100)), (0.5, (4160, 5, 100)), (1, (4180, 5, None)), (1.5, (4180, 5, None)),
                        (10, (4200, 5, None)), (10.5, (4200, 5, None)), (11, (4220, 5, 100)), (11.5, (4220, 5, 100))):
            tr.update(float(t), reading(*item))
        s = tr.summary()
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.accounted_range, s.excluded), (None, None, (40, 40), 1))
        self.assertEqual(s.assumptions, tuple(sorted((stats.ASSUME_GAP_EXCLUDED, stats.ASSUME_SAME_LEVEL))))
        self.assertIsNotNone(s.unresolved)

    def test_impossible_first_reading_is_excluded(self):
        s = self.feed([(0, 5, 100), (10, 5, 100)])
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.accounted_range, s.partial), (None, None, (0, 0), True))
        self.assertEqual(s.unresolved, "inconsistent EXP percentage")
        self.assertIn(stats.ASSUME_GAP_EXCLUDED, s.assumptions)
        self.assertEqual(s.current, (100, 10, 0.05))
        s = self.feed([(0, 5, 100), (10, 5, 100), (11, 5, 100)])     # resumes at the first consistent value
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.accounted_range, s.excluded), (None, None, (1, 1), 2))

    def test_an_excluded_step_is_rolled_back_completely(self):
        # review minor 3: a level-up step to an impossible value (0 EXP cannot show 0.05 %) is excluded: its EXP, its
        # level-up and its assumption are all undone
        s = self.feed([(827, 9845, 8), (835, 9940, 8), (0, 5, 9)])          # read level-up, then rolled back
        self.assertEqual((s.levels_read, s.levels_inferred, s.excluded, s.accounted_range), (0, 0, 1, (8, 8)))
        s = self.feed([(827, 9845, None), (835, 9940, None), (0, 5, None)])  # inferred level-up, then rolled back
        self.assertEqual((s.levels_read, s.levels_inferred, s.excluded, s.accounted_range), (0, 0, 1, (8, 8)))
        self.assertNotIn(stats.ASSUME_LEVEL_UP, s.assumptions)
        self.assertEqual(s.assumptions, tuple(sorted((stats.ASSUME_GAP_EXCLUDED, stats.ASSUME_SAME_LEVEL))))

    def test_reason_after_an_exclusion_names_the_unused_level(self):
        # review minor 2: the step after an exclusion has both levels READ, but not used: the reason must say so
        s = self.feed([(827, 9845, 8), (835, 9940, 8), (0, 5, 9), (2, 1, 9)])
        self.assertEqual(s.excluded, 2)
        self.assertIn("level not used", s.unresolved)
        self.assertNotIn("without a readable level", s.unresolved)
        s = self.feed([(5000, 6000, None), (4500, 5400, None)])            # truly unread: the old wording stays
        self.assertIn("without a readable level", s.unresolved)

    def test_loss_at_the_same_level_counts_negative(self):
        s = self.feed([(5000, 6, 100), (4500, 5, 100)])
        self.assertEqual(s.exp_gained, -500)

    def test_unexplained_changes_are_excluded(self):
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
            s = tr.summary()
            self.assertEqual(s.unresolved is None, resolved)
            self.assertEqual(s.exp_gained, 340 if resolved else None)

    def test_reset(self):
        tr = stats.ExpTracker()
        for t in range(2):
            tr.update(float(t), reading(5, 0, 100))
        tr.reset()
        self.assertIsNone(tr.summary().start)

    def test_reset_clears_exclusions_and_the_distrusted_level(self):
        # review minor 3: after an excluded level drop (partial, the next step's level not used), reset() must give a
        # tracker that behaves exactly like a new one: a read level-up right after it is read, exact and complete
        tr = stats.ExpTracker()
        for k, item in enumerate([(100, 8000, 9)] * 2 + [(110, 8800, 8)] * 2):
            tr.update(k * 0.5, reading(*item))
        self.assertEqual((tr.summary().excluded, tr.summary().partial), (1, True))
        tr.reset()
        fresh = stats.ExpTracker()
        for k, item in enumerate([(835, 9940, 8)] * 2 + [(26, 209, 9)] * 2):
            tr.update(k * 0.5, reading(*item))
            fresh.update(k * 0.5, reading(*item))
        s = tr.summary()
        self.assertEqual(s, fresh.summary())
        self.assertEqual((s.excluded, s.partial, s.unresolved, s.assumptions), (0, False, None, ()))
        self.assertEqual((s.exp_gained, s.levels_gained, s.levels_read), ((840 - 835) + 26, 1, 1))


class TestRecordedSession(unittest.TestCase):
    """V3 FSoE session 1: the report reads the game counter 4,160 -> 6,740 (+2,580)."""

    @classmethod
    def setUpClass(cls):
        if not VIDEO.exists():
            raise unittest.SkipTest("lab recording not in this checkout's data_lab/lab_videos")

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
