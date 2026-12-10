"""tools/km_cut_scan_data.py (C-9, internal, development checkout only): the label mask and the count band on SYNTHETIC
pictures, the committed Cosmic data against the tool's tables, and - when the owner's two T pictures are on this PC - a
byte-for-byte re-cut. No game, no window, no input."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from msbot import key_scan as KS
from tools import km_cut_scan_data as CUT

T_PICTURES = Path("C:/MapleBot_KM_inputs")


class TestLabelMask(unittest.TestCase):
    def test_red_and_blue_labels_grown_by_two_within_the_cells(self):
        win = np.full((100, 200, 3), 230, np.uint8)
        cells = [("KeyA", 20, 20), ("F1", 100, 20)]
        win[24:30, 24:30] = (34, 34, 255)                                 # red label fill (BGR)
        win[24:30, 104:110] = (221, 153, 0)                               # blue label fill (an F-key)
        win[80:90, 170:180] = (34, 34, 255)                               # red, far from every cell
        win[40:44, 40:44] = (40, 40, 180)                                 # a darker red: not the label colour
        m = CUT.label_mask(win, cells)
        self.assertEqual(m.dtype, np.uint8)
        self.assertEqual(set(np.unique(m)), {0, 255})
        self.assertTrue((m[22:32, 22:32] == 255).all() and (m[22:32, 102:112] == 255).all())
        self.assertEqual(int((m > 0).sum()), 2 * 10 * 10)                 # 6 x 6 + 2 px each side, nothing else
        self.assertFalse(m[80:90, 170:180].any())


class TestCountBand(unittest.TestCase):
    def test_the_rows_where_only_the_count_differs(self):
        r = np.random.default_rng(1)
        empty = r.integers(150, 250, (32, 32, 3)).astype(np.uint8)
        icon = np.zeros((26, 24, 4), np.uint8)
        icon[:, :, :3] = r.integers(0, 120, (26, 24, 3))
        icon[:, :, 3] = 255
        icon[0, 0, 3] = 0
        cell = empty.copy()
        cell[4:30, 5:29] = np.where(icon[:, :, 3:4] == 255, icon[:, :, :3], cell[4:30, 5:29])
        cell[21:27, 1:15] = 0                                              # the count: rows 21-26
        keep = np.ones((32, 32), bool)
        keep[6:12, 6:14] = False                                          # a label
        self.assertEqual(CUT.count_band(cell, empty, keep, icon)[:2], (20, 8))   # rows 20-27: +- 1
        with self.assertRaises(SystemExit):
            CUT.count_band(empty.copy(), empty, keep, np.dstack([empty[:2, :2], np.zeros((2, 2), np.uint8)]))


class TestCommittedData(unittest.TestCase):
    def setUp(self):
        self.folder = KS.data_folder("cosmic")
        self.doc = json.loads((self.folder / "scan.json").read_text(encoding="utf-8"))

    def test_the_data_is_what_the_tool_cuts(self):
        self.assertEqual(KS.data_problems(self.doc), [])
        self.assertEqual(self.doc["thresholds"], CUT.THRESHOLDS)
        self.assertEqual([(c["code"], c["x"], c["y"], c["w"], c["h"], c["empty"]) for c in self.doc["cells"]],
                         [(c, x, y, CUT.SLOT, CUT.SLOT, True) for c, x, y in CUT.CELLS])
        self.assertEqual(len(CUT.CELLS), 71)
        self.assertEqual((self.doc["count"]["y"], self.doc["count"]["h"], self.doc["count"]["folders"]),
                         (19, 13, ["consume"]))
        self.assertEqual([s["file"] for s in self.doc["sources"]], ["shot1.png", "shot9.png"])
        self.assertIn("PROVISIONAL", self.doc["provisional"])
        self.assertIn("INV-46", self.doc["game_image"])

    def test_a_re_cut_from_the_t_pictures_is_byte_identical(self):
        shots = [T_PICTURES / "shot1.png", T_PICTURES / "shot9.png"]
        if not all(p.is_file() for p in shots):
            self.skipTest("the owner's T pictures are not on this PC")
        if [CUT.read(p)[1] for p in shots] != [s["sha256"] for s in self.doc["sources"]]:
            self.skipTest("the T pictures on this PC are not the ones the data was cut from")
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        CUT.cut(*shots, out=out)
        for name in ("scan.json", "anchor.png", "empty.png", "mask.png"):
            self.assertEqual((out / name).read_bytes(), (self.folder / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()
