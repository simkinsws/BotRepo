"""R5: the status-bar statistics reader (msbot/perception/stats.py).

- Fixture tests (committed files only, never skipped): small crops of lab video frames (tests/fixtures/stats, text
  read by eye in cases.json), lossless captures of ANOTHER client and character (tests/fixtures/live/perion_*.png,
  levels 8 and 9), and the user's lab-client level captures (tests/fixtures/stats/levels, levels 2-7, 23, 45, 67, 123,
  145, 167; levels.json). Negative cases: altered glyphs, a covered label, degraded frames, unknown level digits.
- Fail-closed guards (review fix cycle 1): covered or dimmed level tiles, vanished text glyphs, malformed strings,
  partly covered or duplicated labels; each guard has a test that fails when the guard is weakened.
- Tracker tests (GROSS EXP, user 2026-12-06; EXP-only accounting, review F1): synthetic reading sequences (the
  user's example, deaths, level transitions, the review's F1 probes, deep single-step gains, delayed or misread level
  tiles, open falls, unreadable stretches), the real fixture readings across a level-up, and seeded property checks
  that no figure contradicts the truth (also with many deep gains at low and high levels).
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

    def test_composed_crops_never_give_a_wrong_level(self):
        # QA: each tight crop pasted into the real level box (its tile removed) at every placement over the tile
        # span. Crops that cut the 11 x 13 tile border (3, 4, 5, 6, 45, 145) cannot read; none may give another level
        box = cv2.imread(str(LEVELS_FIX / "level_2_box.png"))
        frame = np.full((600, 800, 3), 38, np.uint8)
        frame[600 - box.shape[0]:, :box.shape[1]] = box
        reader = stats.StatsReader()
        self.assertEqual(reader.read(frame).level, 2)
        lx, ly = reader._lv_at
        th, tw = reader.lv_tpl.shape
        y0 = 600 - box.shape[0]
        box, ly = box.copy(), ly - y0                    # work on the box alone
        x0, rows = lx + tw, slice(ly - 3, ly + th + 3)
        box[rows, x0:x0 + stats.TILE_SPAN + 2] = box[rows, x0 + 2:x0 + 3]       # plain box left of the tile
        self.assertEqual(stats.level_tiles(box, (lx, ly), (th, tw)), [])
        for name, case in self.cases.items():
            if case["kind"] != "tile crop":
                continue
            crop = cv2.imread(str(LEVELS_FIX / name))
            h, w = crop.shape[:2]
            mid = ly - 2 + (th + 4 - h) // 2
            for dy in range(-3, 4):
                for dx in range(0, stats.TILE_SPAN - w + 1):
                    g = box.copy()
                    g[mid + dy:mid + dy + h, x0 + dx:x0 + dx + w] = crop
                    level, _ = stats.parse_level(stats.level_tiles(g, (lx, ly), (th, tw)), self.tile)
                    self.assertIn(level, (None, case["level"]), (name, dx, dy))

    def test_unconfirmed_key_gives_none(self):
        # every reference holds only at its measured offset: the same bitmap 1 px off (the '4' key is assembled from
        # two partial crops, '4' and '5' are not confirmed end to end) has no reference, so the level reads None
        for (bm, (ox, oy)), ch in self.tile.items():
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                with self.subTest(ch=ch, d=(dx, dy)):
                    self.assertEqual(stats.parse_level([(0, bm, (ox + dx, oy + dy))], self.tile)[0], None)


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


NEED_100 = 8_250_000                                     # a level-100 requirement inside the recorded bounds
NEED_101 = 8_800_000


def at(exp, need, level):
    """(exp, displayed % in hundredths, level) for a value; the display truncates (need_bounds admits it)."""
    return exp, exp * 10000 // need, level


class TestTracker(unittest.TestCase):
    """GROSS EXP (user, 2026-12-06): the sum of positive increments; a loss is never deducted. The EXP decides every
    step; the level tile is display only (review F1)."""

    def feed(self, seq, confirm=2, dt=0.5):
        tr = stats.ExpTracker(confirm)
        t = 0.0
        for item in seq:
            for _ in range(confirm):
                tr.update(t, reading(*item))
                t += dt
        return tr.summary()

    def run_readings(self, seq, dt=0.5):
        """One reading per item (level changes inside a value, transients, unread frames)."""
        tr = stats.ExpTracker()
        for k, item in enumerate(seq):
            tr.update(k * dt, reading(*item))
        return tr.summary()

    def assert_exact(self, s, gained, levels):
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.partial), (gained, (gained, gained), False))
        self.assertEqual((s.levels_gained, s.levels_gained_min), (levels, levels))

    def assert_partial(self, s, lo, levels=None):
        """A lower bound; levels_gained None unless the EXP proves the level change (`levels`)."""
        self.assertTrue(s.partial)
        self.assertEqual(s.exp_gained_range, (lo, None))
        self.assertEqual((s.exp_gained, s.exp_per_hour, s.levels_gained), (None, None, levels))
        self.assertIsNone(s.exp_per_hour_range[1])
        self.assertGreater(s.excluded, 0)
        self.assertIsNotNone(s.unresolved)

    def assert_range(self, s, truth, levels):
        """A bounded range that holds the truth; the level-ups exact."""
        lo, hi = s.exp_gained_range
        self.assertLessEqual(lo, truth)
        self.assertGreaterEqual(hi, truth)
        self.assertFalse(s.partial)
        self.assertEqual((s.levels_gained, s.levels_gained_min), (levels, levels))

    def test_users_example(self):
        # earn 50,000, lose 10,000 by a death, earn 20,000: 70,000 gained; 30 minutes: 140,000 EXP/hour
        tr = stats.ExpTracker()
        plan = [(0, 100_000), (600, 150_000), (1200, 140_000), (1500, 160_000)]
        for t in range(1801):
            exp = [e for start, e in plan if start <= t][-1]
            tr.update(float(t), reading(*at(exp, 1_000_000, 50)))
        s = tr.summary()
        self.assertEqual(s.elapsed_s, 1800.0)
        self.assert_exact(s, 70_000, 0)
        self.assertEqual(s.exp_per_hour, 140_000.0)
        self.assertEqual(s.exp_per_hour_range, (140_000.0, 140_000.0))
        self.assertEqual((s.start, s.current, s.unresolved), ((50, 100_000, 10.0), (50, 160_000, 16.0), None))

    def test_same_level_gains_and_rate(self):
        s = self.feed([(4160, 5, 100), (4180, 5, 100), (4500, 5, 100)])
        self.assert_exact(s, 340, 0)
        self.assertEqual(s.excluded, 0)
        self.assertAlmostEqual(s.exp_per_hour, 340 * 3600 / s.elapsed_s)
        self.assertEqual(s.current, (100, 4500, 0.05))

    def test_session_duration_and_now(self):
        tr = stats.ExpTracker()
        for t, exp in ((10.0, 4160), (11.0, 4160), (12.0, 4500), (13.0, 4500)):
            tr.update(t, reading(exp, 5, 100))
        self.assertEqual(tr.summary().elapsed_s, 3.0)
        s = tr.summary(now=3610.0)                       # the session went on without a new reading
        self.assertEqual(s.elapsed_s, 3600.0)
        self.assertEqual(s.exp_per_hour, 340.0)

    def test_deaths_are_never_deducted(self):
        # level 30, need 10,000: 50 % -> death 45 % -> 47 % -> death 42 % -> 43 %: gross 200 + 100. Each death is
        # decided at once: the value after it fits the same requirement and lies below the next level's
        need = 10_000
        self.assert_exact(self.feed([at(e, need, 30) for e in (5000, 4500, 4700, 4200, 4300)]), 300, 0)
        s = self.feed([at(e, need, 30) for e in (5000, 4500)])          # a death right after the start
        self.assert_exact(s, 0, 0)
        self.assertEqual(s.exp_per_hour, 0.0)
        self.assert_exact(self.feed([at(e, need, None) for e in (5000, 4500, 4700)]), 200, 0)   # level never read

    def test_loss_after_hidden_readings_is_a_lower_bound(self):
        # a kill (5,100) seen once, then the death: the kill may be hidden in the step, so the figure is "at least".
        # The level is proven unchanged: 4,600 shares the requirement and lies below the next level's (S2, S6)
        need = 10_000
        s = self.run_readings([at(5000, need, 30)] * 2 + [at(5100, need, 30)] + [at(4600, need, 30)] * 2)
        self.assert_partial(s, 0, levels=0)
        s = self.run_readings([at(5000, need, 30)] * 2 + [(None, None, None)] + [at(4500, need, 30)] * 2)
        self.assert_partial(s, 0, levels=0)
        self.assert_exact(self.run_readings([at(5000, need, 30)] * 2 + [at(4500, need, 30)] * 2), 0, 0)

    def test_single_frame_misread_is_not_counted(self):
        tr = stats.ExpTracker()
        for t, item in enumerate([(4160, 5, 100), (4160, 5, 100), (9999, 5, 100), (4160, 5, 100),
                                  (4180, 5, 100), (4180, 5, 100)]):
            tr.update(float(t), reading(*item))
        self.assertEqual(tr.summary().exp_gained, 20)

    def test_confirmed_misread_is_kept(self):
        # stated assumption S1 (review M2): a confirmed value is taken as displayed. A misread confirmed on two
        # readings is accounted like a real value: 5000 -> 4900 (read as a death) -> 5000 counts 100, exactly
        need = 10_000
        self.assert_exact(self.feed([at(e, need, 30) for e in (5000, 4900, 5000)]), 100, 0)
        # at 0.05 % the same misread leaves the fall open: at least the 60, as a range
        self.assertEqual(self.feed([(4160, 5, 100), (4100, 4, 100), (4160, 5, 100)]).exp_gained_range[0], 60)

    def test_unreadable_frames_do_not_break_confirmation(self):
        tr = stats.ExpTracker()
        for t, item in enumerate([(100, 1, 100), (None, None, None), (100, 1, 100), (150, 1, 100),
                                  (None, None, 100), (150, 1, 100)]):
            tr.update(float(t), reading(*item))
        s = tr.summary()
        self.assertEqual(s.exp_gained, 50)
        self.assertEqual((s.frames, s.frames_read, s.frames_level), (6, 4, 5))

    def test_level_up_with_real_values_is_exact(self):
        # the other client's real readings, in value order: need(8) = 840 is pinned, so the gain is exact
        s = self.feed([(827, 9845, 8), (835, 9940, 8), (26, 209, 9), (77, 620, 9)])
        self.assert_exact(s, (840 - 827) + 26 + (77 - 26), 1)

    def test_level_up_with_a_loose_requirement_gives_a_range(self):
        # level 100 at 99.39 %: the requirement is known within ~1,250 EXP, so the level-up gain is a range
        s = self.feed([at(8_190_000, NEED_100, 100), at(8_200_000, NEED_100, 100), at(3000, 8_500_000, 101)])
        self.assert_range(s, 10_000 + (NEED_100 - 8_200_000) + 3000, 1)
        lo, hi = s.exp_gained_range
        self.assertLess(lo, hi)
        self.assertEqual((s.exp_gained, s.exp_per_hour), (None, None))
        self.assertEqual(s.exp_per_hour_range, (lo * 3600 / s.elapsed_s, hi * 3600 / s.elapsed_s))

    def test_deep_gain_level_up_is_decided_by_the_exp(self):
        # one step that gains over half a level lands near 0 %: the % falls less than LEVELUP_DROP_H, so the fall is
        # open until the EXP shows another requirement. Level 8 (need 840) at 50 %, +500: 80 [6.44%] at level 9
        # (need 1,242) cannot share 840: a level-up, decided at once
        self.assert_exact(self.feed([(420, 5000, 8), at(80, 1242, 9)]), 840 - 420 + 80, 1)
        # level 100 at 40 %, +65 % of a level: 4.68 % at level 101
        s = self.feed([at(3_300_000, NEED_100, 100), at(412_500, NEED_101, 101)])
        self.assert_range(s, NEED_100 - 3_300_000 + 412_500, 1)
        # landing at 0 [0.00%]: open (a death or a level-up), the range holds both; the next kill decides it
        s = self.feed([at(336, 840, 8), (0, 0, 9)])
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.partial), (None, (0, 840 - 336), False))
        self.assertEqual((s.levels_gained, s.levels_gained_min), (None, 0))
        self.assertIn("not yet determined", s.unresolved)
        self.assert_exact(self.feed([at(336, 840, 8), (0, 0, 9), at(100, 1242, 9)]), 840 - 336 + 100, 1)

    def test_several_level_ups_and_levels_gained(self):
        seq = [(827, 9845, 8), (835, 9940, 8), (26, 209, 9), (1200, 9661, 9), (30, 172, 10), (900, 5172, 10)]
        s = self.feed(seq)                               # need(9) 1,242, need(10) 1,740 (pinned by the readings)
        self.assert_exact(s, 8 + (840 - 835 + 26) + (1200 - 26) + (1242 - 1200 + 30) + (900 - 30), 2)

    def test_f1_probe_level_up_with_the_tile_a_value_late(self):
        # review F1 probe 1 (need(8) 840, need(9) 1,242; each value read twice): the level-up's first value still
        # shows level 8 (or no level), the next level 9. 5b0aea6 counted 940 EXACT; the truth is 440 + 100
        for tile in (8, None):
            with self.subTest(tile=tile):
                s = self.run_readings([(400, 4762, 8)] * 2 + [(0, 0, tile)] * 2 + [(100, 805, 9)] * 2)
                self.assert_exact(s, 540, 1)
                self.assertEqual(s.current, (9, 100, 8.05))

    def test_f1_probe_level_up_hidden_by_a_gap(self):
        # review F1 probe 2: level 100 at 48.48 %, 38 s unread, then 900 [0.01%] read as level 100 and 90,000 at 101.
        # 5b0aea6 gave the lower bound 8,338,224, above the truth 4,340,000. Now: a lower bound below the truth
        truth = NEED_100 - 4_000_000 + 90_000
        for tiles in ((100, 101), (None, None)):
            with self.subTest(tiles=tiles):
                tr = stats.ExpTracker()
                for t, item in ((0, at(4_000_000, NEED_100, 100)), (0.5, at(4_000_000, NEED_100, 100)),
                                (38.5, at(900, NEED_101, tiles[0])), (39, at(900, NEED_101, tiles[0])),
                                (39.5, at(90_000, NEED_101, tiles[1])), (40, at(90_000, NEED_101, tiles[1]))):
                    tr.update(t, reading(*item))
                s = tr.summary()
                self.assert_partial(s, 90_000 - 900)
                self.assertLessEqual(s.exp_gained_range[0], truth)
                self.assertEqual(s.levels_gained_min, 0)
        # the same values without the gap: the fall is open at 900, a level-up from 90,000 on (another requirement)
        seq = [at(4_000_000, NEED_100, 100), at(900, NEED_101, 100)]
        s = self.feed(seq)
        lo, hi = s.exp_gained_range
        self.assertEqual((lo, s.levels_gained, s.levels_gained_min, s.partial), (0, None, 0, False))
        self.assertGreaterEqual(hi, NEED_100 - 4_000_000 + 900)
        self.assert_range(self.feed(seq + [at(90_000, NEED_101, None)]), truth, 1)

    def test_loss_followed_by_a_read_plus_one(self):
        # a real death, then the tile reads + 1: on a rise (a misread) it changes nothing; on a real level-up the
        # level-up counts once, from the requirement of the death's own level
        need = 10_000
        s = self.feed([at(5000, need, 30), at(4500, need, 30), at(4600, need, 31), at(4700, need, 31)])
        self.assert_exact(s, 200, 0)
        s = self.feed([at(600, 840, 8), at(516, 840, 8), at(830, 840, 8), at(20, 1242, 9)])
        self.assert_exact(s, (830 - 516) + (840 - 830 + 20), 1)

    def test_level_tile_never_decides_a_step(self):
        # delayed tile, tile first, tile unread: the same figures; the current level is the latest one read
        for seq in ([(835, 9940, 8)] * 2 + [(26, 209, 8), (26, 209, 9), (26, 209, 9)],
                    [(835, 9940, 8)] * 2 + [(835, 9940, 9)] * 2 + [(26, 209, 9)] * 2,
                    [(835, 9940, None)] * 2 + [(26, 209, None)] * 2 + [(26, 209, 9)]):
            with self.subTest(seq=seq):
                s = self.run_readings(seq)
                self.assert_exact(s, 840 - 835 + 26, 1)
                self.assertEqual(s.current, (9, 26, 2.09))

    def test_current_level_follows_the_tile(self):
        # review M1: a value confirmed while the tile is unread takes the level read on it later (display only)
        s = self.run_readings([(4160, 5, None)] * 2 + [(4160, 5, 100)] * 10)
        self.assertEqual((s.start, s.current), ((100, 4160, 0.05), (100, 4160, 0.05)))
        self.assert_exact(s, 0, 0)

    def test_case_b_level_tile_lagging_a_whole_value(self):
        # review 0.00 case B: a real level-up whose first value carries the OLD level. The EXP alone decides it
        pre = [at(e, NEED_100, 100) for e in (8_190_000, 8_200_000)]
        lag = [at(3000, 8_500_000, 100)] * 2 + [at(3000, 8_500_000, 101)] * 2
        post = [at(e, 8_500_000, 101) for e in (5000, 7000)]
        s = self.run_readings([v for v in pre for _ in range(2)] + lag + [v for v in post for _ in range(2)])
        self.assert_range(s, 10_000 + (NEED_100 - 8_200_000) + 3000 + 4000, 1)
        self.assertEqual(s.current, (101, 7000, 0.08))

    def test_case_a_level_misread_after_a_death(self):
        # review 0.00 case A: a death (60 % -> 50 %) whose value is read one level too high: a death by the EXP
        pre = [at(e, NEED_100, 100) for e in (4_940_000, 4_950_000)]
        death = at(4_125_000, NEED_100, 101)
        after = [at(e, NEED_100, 100) for e in (4_125_000, 4_127_000, 4_130_000)]
        self.assert_exact(self.feed(pre + [death] + after), 10_000 + 5000, 0)
        self.assert_exact(self.feed(pre + [death] + [at(e, NEED_100, 101) for e in (4_127_000, 4_130_000)]),
                          10_000 + 5000, 0)

    def test_open_fall_stays_a_range(self):
        # level 100 at 0.05 % dies to 0: the requirement is too loose to tell a death from a level-up, so the step
        # stays the range [0, need_hi - 4,160]; a second death closes it as that range
        s = self.feed([(4160, 5, 100), (0, 0, 100), (20_000, 24, 100)])
        lo, hi = s.exp_gained_range
        self.assertEqual((lo, s.levels_gained, s.levels_gained_min, s.partial), (20_000, None, 0, False))
        self.assertGreater(hi, 20_000 + NEED_100 - 4160)
        s = self.feed([(4160, 5, 100), (0, 0, 100), (20_000, 24, 100), (0, 0, 100), (100, 0, 100)])
        lo, hi = s.exp_gained_range
        self.assertEqual((lo, s.levels_gained, s.levels_gained_min, s.partial), (20_100, None, 0, False))
        self.assertGreater(hi, 20_100 + NEED_100)
        self.assertGreaterEqual(s.excluded, 1)
        # the same EXP from a level-up (a 99.95 % gain, synthetic): the open fall, closed by a later (decided) death,
        # keeps its range, which holds the level-up's gain
        s = self.feed([(4160, 5, 100), (0, 0, 101), at(20_000, NEED_101, 101), at(4_400_000, NEED_101, 101),
                       at(3_520_000, NEED_101, 101)])
        self.assertEqual((s.exp_gained_range[0], s.levels_gained, s.levels_gained_min, s.partial),
                         (4_400_000, None, 0, False))
        self.assertGreaterEqual(s.exp_gained_range[1], NEED_100 - 4160 + 4_400_000)

    def test_rise_without_level_counts(self):
        self.assert_exact(self.feed([(4160, 5, None), (4500, 5, None)]), 340, 0)
        s = self.feed([(4160, 5, 100), (4180, 5, None), (4200, 5, None), (4220, 5, 100), (4300, 5, 100)])
        self.assert_exact(s, 140, 0)

    def test_unreadable_stretch_gives_a_lower_bound_and_recovers(self):
        tr = stats.ExpTracker()
        for t in (0.0, 0.5):
            tr.update(t, reading(4160, 5, 100))
        for k in range(40):                              # 20 s without the EXP text
            tr.update(1.0 + k * 0.5, reading(None, None, 100))
        for t, exp in ((21.0, 4500), (21.5, 4500), (22.0, 4520), (22.5, 4520), (23.0, 4560), (23.5, 4560)):
            tr.update(t, reading(exp, 5, 100))
        s = tr.summary()
        self.assert_partial(s, 400)                      # the 340 across the gap counts as a lower bound
        self.assertIn("without a reading", s.unresolved)
        self.assertEqual(s.current, (100, 4560, 0.05))
        self.assertEqual(s.exp_per_hour_range, (400 * 3600 / 23.5, None))

    def test_long_gap_with_a_level_up_counts_nothing_of_it(self):
        # a level-up across 29 s unread: deaths may hide there too, so neither its gain nor its level counts
        tr = stats.ExpTracker()
        for t, item in ((0, (835, 9940, 8)), (1, (835, 9940, 8)), (30, (26, 209, 9)), (31, (26, 209, 9))):
            tr.update(float(t), reading(*item))
        s = tr.summary()
        self.assert_partial(s, 0)
        self.assertEqual(s.levels_gained_min, 0)

    def test_break_level_change_from_the_exp(self):
        # D-4: after a break the EXP stays a lower bound for the session (a death inside it cannot be seen), but its
        # LEVEL change is decided from the EXP when the readings prove it (S2, S6), as an open fall's is
        need, nxt = 100_000, 106_000

        def run(items):
            tr = stats.ExpTracker()
            for t, item in items:
                tr.update(float(t), reading(*item))
            return tr.summary()
        # the same level after 20 s unread (a focus pause): proven at once, and a later level-up is counted exactly
        s = run([(0, at(50_000, need, 30)), (0.5, at(50_000, need, 30)), (20.5, at(56_000, need, 30)),
                 (21, at(56_000, need, 30))])
        self.assert_partial(s, 6_000, levels=0)
        self.assertIn("without a reading", s.unresolved)
        s = run([(0, at(50_000, need, 30)), (0.5, at(50_000, need, 30)), (20.5, at(99_000, need, 30)),
                 (21, at(99_000, need, 30)), (21.5, at(900, nxt, 31)), (22, at(900, nxt, 31))])
        self.assert_partial(s, 49_000 + 99_990 - 99_000 + 900, levels=1)     # the requirement read as 99,990-100,000:
        self.assertLessEqual(s.exp_gained_range[0], 49_000 + 1_900)            # the bound takes its low end
        # a value too low to tell first (0.04 %: the requirement could be the next level's), decided by the chain's
        # next value (5.00 %: below what the next level would need)
        early = [(0, at(50_000, need, 30)), (0.5, at(50_000, need, 30)), (20.5, at(45, need, 30)),
                 (21, at(45, need, 30))]
        s = run(early)
        self.assertEqual((s.partial, s.levels_gained, s.levels_gained_min), (True, None, 0))
        self.assert_partial(run(early + [(21.5, at(5_000, need, 30)), (22, at(5_000, need, 30))]), 4_955, levels=0)
        # review MINOR-1 b: the same opening at the NEXT level (45 is 0.04 % of 106,000 too: the same reading),
        # revealed by its next value (5.00 % of 106,000 cannot share 100,000): a level-up, their count unknown
        early_up = early[:2] + [(20.5, at(45, nxt, 31)), (21, at(45, nxt, 31))]
        self.assertEqual(at(45, nxt, 31)[:2], at(45, need, 30)[:2])
        s = run(early_up + [(21.5, at(5_300, nxt, 31)), (22, at(5_300, nxt, 31))])
        self.assert_partial(s, 5_255)
        self.assertEqual(s.levels_gained_min, 0)
        # still undecided at the next fall: unknown for the session
        s = run(early + [(21.5, at(30, need, 30)), (22, at(30, need, 30))])
        self.assert_partial(s, 0)
        self.assertEqual(s.levels_gained_min, 0)
        # another requirement after the break: at least one level-up, how many unknown (also test_long_gap_...)
        s = run([(0, at(50_000, need, 30)), (0.5, at(50_000, need, 30)), (60.5, at(20_000, nxt, 31)),
                 (61, at(20_000, nxt, 31))])
        self.assert_partial(s, 0)
        self.assertEqual(s.levels_gained_min, 0)

    def run_at(self, items):
        """(t, item) readings at the given times."""
        tr = stats.ExpTracker()
        for t, item in items:
            tr.update(float(t), reading(*item))
        return tr.summary()

    def test_break_across_the_shared_requirement(self):
        # review MAJOR-1 / MINOR-1 a: Cosmic's levels 162 and 163 both need 223,471,711 (REQ_SHARED, ExpTable.java),
        # so S6 cannot rule out a level-up hidden in a break there. 95.00 % of level 162, 20 s unread, then 1.00 % of
        # level 163 (the level-up's gain hidden) reads as one requirement: the level change is unknown, never "none"
        need = stats.REQ_SHARED[0]
        self.assertEqual(at(212_298_126, need, 162)[1], 9500)
        self.assertEqual(at(2_234_718, need, 163)[1], 100)
        s = self.run_at([(0, at(212_298_126, need, 162)), (0.5, at(212_298_126, need, 162)),
                         (20.5, at(2_234_718, need, 163)), (21, at(2_234_718, need, 163))])
        self.assert_partial(s, 0)
        self.assertEqual(s.levels_gained_min, 0)
        # the reviewer's numbers (both requirements 222,000,000: not a requirement two Cosmic levels share) cannot
        # hold REQ_SHARED: "none", as before (S6)
        s = self.run_at([(0, (210_900_000, 9500, 162)), (0.5, (210_900_000, 9500, 162)), (20.5, (2_220_000, 100, 163)),
                         (21, (2_220_000, 100, 163))])
        self.assert_partial(s, 0, levels=0)

    def test_break_onto_zero_stays_undecided(self):
        # review MINOR-1 d: 0 [0.00%] after a break fits every requirement, so the level change stays undecided (the
        # levels unknown) while it is read, until a value shows the requirement (5.00 % of 100,000: P's, none)
        need = 100_000
        pre = [(0, at(50_000, need, 30)), (0.5, at(50_000, need, 30))]
        zero = [(20.5 + 0.5 * k, (0, 0, 30)) for k in range(20)]       # 10 s on 0 [0.00%], read every 0.5 s
        s = self.run_at(pre + zero)
        self.assert_partial(s, 0)
        self.assertEqual(s.levels_gained_min, 0)
        s = self.run_at(pre + zero + [(31, at(5_000, need, 30)), (31.5, at(5_000, need, 30))])
        self.assert_partial(s, 5_000, levels=0)

    def test_unread_stretch_on_zero_makes_the_levels_unknown(self):
        # review MINOR-2: on 0 [0.00%] a whole level, then a death back to 0, can hide in an unread stretch that ends
        # on 0 [0.00%] again. Longer than GAP_MAX_S, the levels are unknown for the session; the EXP is not affected
        need = 10_000
        for unread, levels in ((4.0, 0), (20.0, None)):
            with self.subTest(unread=unread):
                s = self.run_at([(0, (0, 0, 30)), (0.5, (0, 0, 30)), (0.5 + unread, (0, 0, 30)),
                                 (1 + unread, (0, 0, 30)), (1.5 + unread, at(500, need, 30)),
                                 (2 + unread, at(500, need, 30))])
                self.assertEqual((s.exp_gained, s.exp_gained_range, s.partial), (500, (500, 500), False))
                self.assertEqual((s.levels_gained, s.levels_gained_min), (levels, 0))
                if levels is None:
                    self.assertIn("a level-up may hide there", s.unresolved)
        # the same stretch on another value: a level hides there only if a death lands on exactly it (accounted)
        s = self.run_at([(0, at(5_000, need, 30)), (0.5, at(5_000, need, 30)), (20.5, at(5_000, need, 30)),
                         (21, at(5_000, need, 30))])
        self.assert_exact(s, 0, 0)

    def test_unexplained_changes_are_breaks(self):
        cases = {
            "small fall onto another, smaller requirement": ([(5000, 60, 50), (4500, 90, 50)], 0),
            "a level-up fall onto a smaller requirement": ([(100, 8000, 8), (5, 500, 10)], 0),
            "a rise onto another requirement": ([(1000, 1000, 50), (2000, 1000, 50)], 1000),
            "character switch without reset": ([(800, 8000, None), (50, 500, None)], 0),
        }
        for name, (seq, lo) in cases.items():
            with self.subTest(name):
                self.assert_partial(self.feed(seq), lo)

    def test_impossible_values(self):
        s = self.feed([(0, 5, 100)])                     # never a value: no start
        self.assertEqual((s.start, s.exp_gained_range, s.excluded), (None, None, 1))
        self.assertIn("impossible", s.unresolved)
        s = self.feed([(0, 5, 100), (10, 5, 100), (11, 5, 100)])     # the session starts at the first possible one
        self.assertEqual((s.start, s.exp_gained), ((100, 10, 0.05), 1))
        s = self.feed([(10, 5, 100), (0, 5, 100), (11, 5, 100)])     # the step across it: a break
        self.assert_partial(s, 1)

    def test_no_reading_yet(self):
        s = stats.ExpTracker().summary()
        self.assertEqual((s.start, s.exp_gained, s.exp_gained_range, s.exp_per_hour_range), (None,) * 4)
        self.assertEqual(s.unresolved, "no confirmed EXP reading yet")

    def test_reset(self):
        tr = stats.ExpTracker()
        for k, item in enumerate([(1000, 1000, 50)] * 2 + [(2000, 1000, 50)] * 2):
            tr.update(k * 0.5, reading(*item))
        self.assertTrue(tr.summary().partial)
        tr.reset()
        fresh = stats.ExpTracker()
        for k, item in enumerate([(835, 9940, 8)] * 2 + [(26, 209, 9)] * 2):
            tr.update(k * 0.5, reading(*item))
            fresh.update(k * 0.5, reading(*item))
        self.assertEqual(tr.summary(), fresh.summary())
        self.assert_exact(tr.summary(), 840 - 835 + 26, 1)


def need_of(level):
    """A requirement table that grows >= 4.8 % per level (the tracker's REQ_GROWTH_PCT 2 % holds)."""
    if level <= 50:
        return 15 + int(12 * level ** 2.4)
    return int(need_of(50) * 1.0545 ** (level - 50))


def simulate(rng, seconds=600, levels=(1, 120), deep=0.03):
    """A synthetic session read at 1 Hz: (readings, true gross EXP and true level-ups so far, per second). Kills
    (<= 5 % of a level), DEEP single-step gains (50-99 % of a level, often landing near 0 % of the next; nothing else
    happens for GAP_MAX_S + 1 s after one), deaths (10 % of the level, floored at 0; never within 6 s after a kill,
    and no kill within 6 s after a death: the respawn), level-ups. The level tile lags 0-3 readings, is misread or
    unread (the tracker never uses it to account). Unread EXP texts and unreadable stretches up to 40 s; rounded or
    truncated %."""
    level = int(rng.integers(*levels))
    exp = int(rng.integers(0, need_of(level)))
    gross = ups = 0
    lag, rnd = int(rng.integers(0, 4)), bool(rng.integers(0, 2))
    history, readings, truth = [], [], []
    last_kill = last_death = last_event = -99
    unread_until = misread_until = -1
    misread_by = 0
    quiet = int(stats.GAP_MAX_S) + 2                     # nothing else this close to a deep gain, before or after
    for t in range(seconds):
        if t - last_event >= 3 and rng.random() < 0.3:
            if rng.random() < 0.05 and t - last_kill >= 6:
                exp, last_death, last_event = max(0, exp - need_of(level) // 10), t, t
            elif t - last_death >= 6:
                if t - last_event >= quiet and rng.random() < deep:
                    g, last_event = max(1, int(need_of(level) * rng.uniform(0.5, 0.99))), t + quiet
                else:
                    g, last_event = max(1, int(need_of(level) * rng.uniform(0.0005, 0.05))), t
                gross, exp, last_kill = gross + g, exp + g, t
                if exp >= need_of(level):
                    exp, level, ups = exp - need_of(level), level + 1, ups + 1
        history.append(level)
        truth.append((gross, ups))
        pct = exp * 10000 / need_of(level)
        pct_h = min(9999, int(pct + 0.5)) if rnd else int(pct)
        shown = history[max(0, t - lag)]
        if t >= misread_until and rng.random() < 0.003:
            misread_until, misread_by = t + int(rng.integers(5, 60)), int(rng.choice([-1, 1]))
        if t < misread_until:
            shown += misread_by
        if rng.random() < 0.01:
            shown += int(rng.choice([-1, 1]))
        if rng.random() < 0.02:
            shown = None
        if t >= unread_until and rng.random() < 0.004:
            unread_until = t + int(rng.integers(2, 40))
        if t < unread_until or rng.random() < 0.02:
            readings.append((float(t), None, None, shown))
        else:
            readings.append((float(t), exp, pct_h, shown))
    return readings, truth


def check_session(test, readings, truth):
    """Run one session; assert the invariant (never an exact figure other than the truth, never a lower bound above
    it, never an upper bound below it); returns the summary."""
    tr = stats.ExpTracker()
    for t, exp, pct_h, level in readings:
        tr.update(t, reading(exp, pct_h, level))
    s = tr.summary()
    if tr.start is None:
        return s
    # the figures run from the first confirmed reading to the latest one (a value read once is not yet in)
    base, end = truth[int(tr.start[3])], truth[int(tr.current[3])]
    gross, ups = end[0] - base[0], end[1] - base[1]
    lo, hi = s.exp_gained_range
    test.assertLessEqual(lo, gross)
    if hi is not None:
        test.assertGreaterEqual(hi, gross)
    if s.exp_gained is not None:
        test.assertEqual(s.exp_gained, gross)
    test.assertLessEqual(s.levels_gained_min, ups)
    if s.levels_gained is not None:
        test.assertEqual(s.levels_gained, ups)
    return s


class TestGrossProperties(unittest.TestCase):
    """Never invented precision, on seeded synthetic sessions (the tracker's stated assumptions hold in them)."""

    def test_figures_never_contradict_the_truth(self):
        rng = np.random.default_rng(20261206)
        exact = 0
        for k in range(150):
            with self.subTest(session=k):
                exact += check_session(self, *simulate(rng)).exp_gained is not None
        self.assertGreater(exact, 0)                     # the regime is harsh, but not every session is inexact

    def test_deep_gains_at_low_and_high_levels(self):
        # review M3: many deep single-step gains (over half a level, landing near 0 %)
        rng = np.random.default_rng(61206)
        for levels in ((1, 30), (80, 150)):
            for k in range(40):
                with self.subTest(levels=levels, session=k):
                    check_session(self, *simulate(rng, seconds=300, levels=levels, deep=0.3))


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
