"""Keyboard Mapping Import Level 2 (C-9), msbot.key_scan: the per-client reference data (schema, loader, checks), the
window search and the per-cell decision on SYNTHETIC pictures (no game picture, no window, no input). The owner's
screenshots and the D-4 gate (tools/km_scan_eval.py) are what measure it; nothing here is evidence of accuracy on the
game. Identical pictures are ALWAYS Check (owner O-2); nothing is ever applied here."""
import dataclasses
import hashlib
import json
import shutil
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

from msbot import character_keys as CK
from msbot import key_scan as KS

ROOT = Path(__file__).resolve().parent.parent
TH = {"anchor_score": 0.9, "anchor_margin": 0.1, "search_px": 3, "mask_alpha": 250, "min_pixels": 60,
      "found_score": 0.95, "found_margin": 0.03, "check_score": 0.85, "check_band": 0.05, "max_candidates": 6,
      "shortlist": 24, "empty_rms": 6.0, "diff_px": 24, "max_unexplained": 0.02}
CODES = {"KeyA", "KeyS", "KeyD", "KeyF", "KeyG", "KeyH", "Digit1", "F12"}
WIN = (220, 120)
CELL = 34
SLOTS = (("KeyA", 10, 40), ("KeyS", 50, 40), ("KeyD", 90, 40), ("KeyF", 130, 40), ("KeyG", 170, 40),
         ("KeyH", 10, 80), ("Digit1", 50, 80), ("F12", 90, 80))


def png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def icon(seed, h=30, w=28, corner=True):
    """A textured BGRA icon with transparent corners (like the game's)."""
    r = np.random.default_rng(seed)
    a = np.zeros((h, w, 4), np.uint8)
    a[:, :, :3] = r.integers(20, 236, (h, w, 3))
    a[:, :, 3] = 255
    if corner:
        a[:3, :3, 3] = a[:3, -3:, 3] = a[-3:, :3, 3] = 0
        a[3, 3:6, 3] = 128                              # a soft edge pixel: below mask_alpha
    return a


def slot_background():
    y, x = np.mgrid[0:CELL, 0:CELL]
    return np.dstack([40 + x, 50 + y, 60 + (x + y) // 2]).astype(np.uint8)


def window_picture():
    r = np.random.default_rng(7)
    win = r.integers(0, 255, (WIN[1], WIN[0], 3)).astype(np.uint8)
    for _, x, y in SLOTS:
        win[y:y + CELL, x:x + CELL] = slot_background()
    return win


def draw(win_or_pic, a, x, y, oy=None, ox=None):
    """Alpha-blend icon `a` into the cell at (x, y): bottom-aligned, centred (the game's own placement is unknown)."""
    h, w = a.shape[:2]
    oy = max(0, CELL - h - 1) if oy is None else oy
    ox = (CELL - w) // 2 if ox is None else ox
    reg = win_or_pic[y + oy:y + oy + h, x + ox:x + ox + w].astype(np.float32)
    al = a[:, :, 3:4].astype(np.float32) / 255.0
    win_or_pic[y + oy:y + oy + h, x + ox:x + ox + w] = (a[:, :, :3] * al + reg * (1 - al) + 0.5).astype(np.uint8)


def doc(**over):
    d = {"schema": KS.SCHEMA, "client": "testc", "pack": "testpack", "version": "test.1",
         "provisional": "PROVISIONAL: synthetic test data", "game_image": "synthetic: not a game image",
         "window": {"w": WIN[0], "h": WIN[1]},
         "anchor": {"file": "anchor.png", "sha256": "0" * 64, "x": 0, "y": 0, "w": 60, "h": 20},
         "empty": {"file": "empty.png", "sha256": "0" * 64},
         "cells": [{"code": c, "x": x, "y": y, "w": CELL, "h": CELL, "empty": True} for c, x, y in SLOTS],
         "thresholds": dict(TH)}
    d.update(over)
    return d


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, True)

    def write_data(self, folder, d=None, anchor=None, empty=None, mask=None):
        folder.mkdir(parents=True, exist_ok=True)
        win = window_picture()
        anchor = win[0:20, 0:60] if anchor is None else anchor
        empty = win if empty is None else empty
        d = doc() if d is None else d
        for k, img in (("anchor", anchor), ("empty", empty), ("mask", mask)):
            if d.get(k):
                data = png(img)
                (folder / d[k]["file"]).write_bytes(data)
                d[k]["sha256"] = hashlib.sha256(data).hexdigest()
        (folder / "scan.json").write_text(json.dumps(d), encoding="utf-8")
        return win


# ------------------------------------------------------------------------------------------ the reference data
class TestData(_Tmp):
    def test_a_valid_document_has_no_problem(self):
        self.assertEqual(KS.data_problems(doc(), CODES), [])
        full = doc(mask={"file": "mask.png", "sha256": "0" * 64}, sources=[{"file": "shot1.png", "sha256": "0" * 64}],
                   count={"y": 19, "h": 11, "folders": ["consume"], "provisional": "one sample"})
        self.assertEqual(KS.data_problems(full, CODES), [])

    def test_each_problem_is_named(self):
        cases = [
            (dict(schema="keyscan.0"), "schema"), (dict(provisional=""), "provisional"),
            (dict(game_image=None), "game_image"), (dict(client="Cosmic"), "client"),
            (dict(window={"w": 10, "h": 120}), "window"),
            (dict(anchor={"file": "../a.png", "sha256": "0" * 64, "x": 0, "y": 0, "w": 60, "h": 20}), "anchor"),
            (dict(anchor={"file": "a.png", "sha256": "0" * 64, "x": 200, "y": 0, "w": 60, "h": 20}), "not inside"),
            (dict(cells=[]), "cells missing"),
            (dict(cells=[{"code": "KeyA", "x": 0, "y": 0, "w": 34, "h": 34}] * 2), "twice"),
            (dict(cells=[{"code": "Pause", "x": 0, "y": 0, "w": 34, "h": 34}]), "not a layout code"),
            (dict(cells=[{"code": "KeyA", "x": 200, "y": 0, "w": 34, "h": 34}]), "not inside the window"),
            (dict(cells=[{"code": "KeyA", "x": 0, "y": 0, "w": 34, "h": 34, "empty": 1}]), "true / false"),
            (dict(empty=None), "empty without an empty picture"),
            (dict(empty=None), "empty {file, sha256} missing"),
            (dict(cells=[{"code": ["KeyA"], "x": 0, "y": 0, "w": 34, "h": 34}]), "not a layout code"),
            (dict(cells=[{"code": {"k": 1}, "x": 0, "y": 0, "w": 34, "h": 34}]), "not a layout code"),
            (dict(thresholds=dict(TH, found_score=1.5)), "found_score"),
            (dict(thresholds={k: v for k, v in TH.items() if k != "shortlist"}), "shortlist"),
            (dict(thresholds=dict(TH, search_px=2.5)), "search_px"),
            (dict(thresholds=dict(TH, guess=1)), "unknown thresholds"),
            (dict(thresholds=dict(TH, check_score=0.97)), "check_score is above"),
            (dict(mask={"file": "m.png"}), "mask"),
            (dict(count={"y": 19, "h": 11, "folders": ["consume"]}), "count"),
            (dict(count={"y": 19, "h": 0, "folders": ["consume"], "provisional": "x"}), "count"),
            (dict(count={"y": 19, "h": 11, "folders": [], "provisional": "x"}), "count"),
            (dict(count={"y": 19, "h": 11, "folders": ["Consume/"], "provisional": "x"}), "count"),
            (dict(sources=[]), "sources"),
            (dict(sources=[{"file": "shot1.png"}]), "sources"),
        ]
        for over, word in cases:
            bad = KS.data_problems(doc(**over), CODES)
            self.assertTrue(any(word in b for b in bad), (over, bad))
        self.assertEqual(KS.data_problems([], CODES), ["not a JSON object"])

    def test_the_default_codes_are_the_layout_and_f12(self):
        cells = [{"code": c, "x": 0, "y": 0, "w": 34, "h": 34} for c in ("KeyA", "F12", "ControlLeft")]
        self.assertEqual(KS.data_problems(doc(cells=cells)), [])
        self.assertIn("F12", {c["code"] for c in cells})

    def test_load_from_reads_and_checks_the_pictures(self):
        win = self.write_data(self.t / "ok")
        d = KS.load_from(self.t / "ok", CODES)
        self.assertEqual((d.client, d.pack, d.window, d.anchor_at, len(d.cells)), ("testc", "testpack", WIN, (0, 0), 8))
        self.assertTrue(np.array_equal(d.anchor, win[0:20, 0:60]))
        self.assertTrue(np.array_equal(d.cells[0].empty, win[40:74, 10:44]))
        self.assertEqual(d.thresholds, TH)
        d2 = doc(cells=[{"code": "KeyA", "x": 10, "y": 40, "w": CELL, "h": CELL}])         # no empty flag: no reference
        self.write_data(self.t / "noref", d2)
        self.assertIsNone(KS.load_from(self.t / "noref", CODES).cells[0].empty)

    def test_load_from_refuses(self):
        flat = np.full((20, 60, 3), 90, np.uint8)
        alpha = np.dstack([window_picture()[0:20, 0:60], np.full((20, 60), 200, np.uint8)])
        for name, kw, word in (("flat", dict(anchor=flat), "too little detail"),
                               ("alpha", dict(anchor=alpha), "transparent"),
                               ("size", dict(empty=np.zeros((10, 10, 3), np.uint8)), "not a PNG of 220 x 120"),
                               ("bad", dict(d=doc(window={"w": 10})), "window")):
            self.write_data(self.t / name, **kw)
            with self.assertRaises(KS.ScanDataError) as e:
                KS.load_from(self.t / name, CODES)
            self.assertIn(word, str(e.exception), name)
        self.write_data(self.t / "hash")
        (self.t / "hash" / "anchor.png").write_bytes(png(np.zeros((20, 60, 3), np.uint8)))
        with self.assertRaisesRegex(KS.ScanDataError, "SHA-256"):
            KS.load_from(self.t / "hash", CODES)
        (self.t / "json").mkdir()
        (self.t / "json" / "scan.json").write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(KS.ScanDataError, "not readable JSON"):
            KS.load_from(self.t / "json", CODES)
        with self.assertRaisesRegex(KS.ScanDataError, "^no reference data$"):
            KS.load_from(self.t / "missing", CODES)

    def test_load_never_raises_and_only_cosmic_has_data(self):
        KS.load.cache_clear()
        self.addCleanup(KS.load.cache_clear)
        self.assertEqual(KS.load(None), (None, "the game client is not known"))
        self.assertEqual(KS.load("../x"), (None, "the game client is not known"))
        self.assertEqual(KS.load("classic"), (None, "no reference data"))         # Level 1 only there
        self.assertEqual(KS.data_folder("cosmic"), ROOT / "msbot" / "assets" / "keys" / "scan" / "cosmic")
        d, why = KS.load("cosmic")
        self.assertIsNone(why)
        self.assertEqual((d.client, d.pack, d.window, len(d.cells)), ("cosmic", "cosmic", (629, 373), 71))
        self.assertTrue(all(c.empty is not None and c.excl is not None and c.excl.any() for c in d.cells))
        self.assertEqual(d.count, KS.Count(19, 13, frozenset({"consume"})))

    def test_the_reference_data_is_bundled_only_under_the_game_asset_gate(self):
        """GAME IMAGES (O-4, INV-46). Owner Option A (2026-12-10): the scan data is in the bundle; a distributable build
        is refused while GAME_ASSET_DISTRIBUTION_DECISION is open (licenses.decision_problems), and the gate's text
        names this data. The README is not bundled."""
        from release_build import bundle_manifest as BM
        from release_build import decisions as DEC
        entry = next(e for e in BM.ENTRIES if e.dest == "msbot/assets")
        for rel in ("keys/scan/cosmic/scan.json", "keys/scan/cosmic/anchor.png", "keys/scan/cosmic/empty.png",
                    "keys/scan/cosmic/mask.png"):
            self.assertTrue(any(PurePosixPath(rel).full_match(p) for p in entry.include), rel)
        self.assertFalse(any(PurePosixPath("keys/scan/README.md").full_match(p) for p in entry.include))
        self.assertIn("GAME_ASSET_DISTRIBUTION_DECISION", entry.why)
        self.assertIn("keys/scan/", entry.why)
        self.assertIn("GAME_ASSET_DISTRIBUTION_DECISION", [n for n, _ in DEC.GATES])   # a distribution needs it
        from release_build import licenses as LIC
        with mock.patch.object(DEC, "GAME_ASSET_DISTRIBUTION_DECISION", None):        # open: refused
            self.assertTrue(any("GAME_ASSET_DISTRIBUTION_DECISION is None" in p for p in LIC.decision_problems()))
        self.assertIn("msbot/assets/keys/scan/", DEC.__doc__)
        self.assertIn("keys/icons/*/*/*.png", entry.include)          # the item pictures themselves are C-6's
        readme = (ROOT / "msbot" / "assets" / "keys" / "scan" / "README.md").read_text(encoding="utf-8")
        for word in ("GAME IMAGE", "INV-46", "PROVISIONAL", "internal portable candidate", "Option A"):
            self.assertIn(word, readme)


# ------------------------------------------------------------------------------------------ a synthetic pack
def make_pack(root, icons):
    """root/testpack/pack.json + PNGs for {key: BGRA}; returns the pack root."""
    p = root / "testpack"
    recs = {}
    for key, a in icons.items():
        f = p / f"{key}.png"
        f.parent.mkdir(parents=True, exist_ok=True)
        data = png(a)
        f.write_bytes(data)
        recs[key] = {"file": f"{key}.png", "sha256": hashlib.sha256(data).hexdigest(), "width": a.shape[1],
                     "height": a.shape[0]}
    (p / "pack.json").write_text(json.dumps({"icons": recs}), encoding="utf-8")
    return root


def item(n, id_, art, retired=False, clients=("testc",)):
    return CK.Item(n, id_, id_, "skill", "sword", None, clients, retired, None, art and f"testpack/{art}")


class _Scan(_Tmp):
    def setUp(self):
        super().setUp()
        big = icon(1, 32, 32)
        near = icon(2)
        near2 = near.copy()
        near2[10, 10, :3] = (near2[10, 10, :3].astype(int) + 60) % 256   # one pixel differs: a near tie
        self.icons = {"skill/a": icon(3), "skill/b": icon(4, 32, 32), "skill/twin1": icon(5), "skill/twin2": icon(5),
                      "skill/near1": near, "skill/near2": near2, "skill/part": big[0:16, 0:16].copy(),
                      "skill/old": icon(6), "skill/solo": icon(9, 26, 24)}
        self.big = big
        make_pack(self.t / "icons", self.icons)
        self.catalog = CK.Catalog("t.1", (
            item(1, "a", "skill/a"), item(2, "b", "skill/b"), item(3, "twin_one", "skill/twin1"),
            item(4, "twin_two", "skill/twin2"), item(5, "near_one", "skill/near1"), item(6, "near_two", "skill/near2"),
            item(7, "part", "skill/part"), item(8, "old", "skill/old", retired=True), item(9, "solo", "skill/solo"),
            item(10, "other_client", "skill/solo", clients=("otherc",)), item(11, "no_art", None)), "")
        self.tp = KS.build_templates("testpack", TH["mask_alpha"], "testc", self.catalog, self.t / "icons")
        self.write_data(self.t / "data")
        self.data = KS.load_from(self.t / "data", CODES)

    def picture(self, draws, at=(300, 200)):
        pic = np.random.default_rng(11).integers(0, 60, (600, 800, 3)).astype(np.uint8)
        win = window_picture()
        for code, a in draws.items():
            _, x, y = next(s for s in SLOTS if s[0] == code)
            draw(win, a, x, y)
        x, y = at
        x0, y0 = max(0, x), max(0, y)
        pic[y0:y + WIN[1], x0:x + WIN[0]] = win[y0 - y:600 - y, x0 - x:800 - x]
        return pic

    def cells(self, pic):
        r = KS.scan(pic, self.data, self.tp)
        self.assertEqual(r.status, "done")
        return {c["code"]: c for c in r.cells}


class TestTemplates(_Scan):
    def test_groups_by_identical_opaque_pixels_with_the_selectable_items(self):
        by = {g.items: g for g in self.tp.groups}
        self.assertIn(("twin_one", "twin_two"), by)                       # identical pixels: ONE group, both items
        self.assertIn((), by)                                             # the retired item's picture still competes
        self.assertIn(("solo",), by)                                      # another client's item is not offered
        self.assertEqual(len(self.tp.groups), 8)
        self.assertEqual(self.tp.hist.shape, (8, 512))
        g = by[("a",)]
        self.assertEqual(g.pixels, 30 * 28 - 3 * 9 - 3)                  # alpha >= mask_alpha only
        self.assertTrue(g.foot[3, 3] and not g.foot[0, 0])               # the soft edge is in the footprint

    def test_an_alias_picture_counts_for_its_canonical_entry(self):
        """Catalog cleanup (2026-12-10): identical pictures of ONE label are one candidate; an alias's own picture
        names its entry; an alias of nothing or of a retired entry adds no candidate (its picture still competes)."""
        alias = lambda x, of: dataclasses.replace(x, alias_of=of)
        cat = CK.Catalog("t.2", (
            item(1, "twin_one", "skill/twin1"), alias(item(2, "twin_two", "skill/twin2", retired=True), "twin_one"),
            item(3, "solo", "skill/solo"), alias(item(4, "old", "skill/old", retired=True), "solo"),
            alias(item(5, "a", "skill/a", retired=True), "gone"), item(6, "part", "skill/part", retired=True),
            alias(item(7, "b", "skill/b", retired=True), "part"),
            alias(item(8, "near_one", "skill/near1", retired=True, clients=("otherc",)), "solo")), "")
        tp = KS.build_templates("testpack", TH["mask_alpha"], "testc", cat, self.t / "icons")
        items = [g.items for g in tp.groups]
        self.assertIn(("twin_one",), items)                              # was ("twin_one", "twin_two"): one label
        self.assertEqual(items.count(("solo",)), 2)                       # its own picture and its alias's picture
        self.assertEqual(items.count(()), 5)                              # a, part, b, near1 (other client), near2

    def test_a_broken_pack_is_an_error_and_a_broken_icon_is_left_out(self):
        with self.assertRaises(KS.ScanDataError):
            KS.build_templates("nopack", 250, "testc", self.catalog, self.t / "icons")
        pj = self.t / "icons" / "testpack" / "pack.json"
        doc_ = json.loads(pj.read_text(encoding="utf-8"))
        doc_["icons"]["skill/a"]["sha256"] = "0" * 64
        pj.write_text(json.dumps(doc_), encoding="utf-8")
        tp = KS.build_templates("testpack", 250, "testc", self.catalog, self.t / "icons")
        self.assertNotIn(("a",), {g.items for g in tp.groups})


class TestLocate(_Scan):
    def test_found_cut_off_not_found_and_not_unique(self):
        self.assertEqual(KS.locate(self.picture({}), self.data)[:2], ("done", (300, 200, WIN[0], WIN[1])))
        st, box, _ = KS.locate(self.picture({}, at=(700, 200)), self.data)
        self.assertEqual((st, box), ("cut_off", (700, 200, WIN[0], WIN[1])))
        blank = np.random.default_rng(3).integers(0, 255, (600, 800, 3)).astype(np.uint8)
        self.assertEqual(KS.locate(blank, self.data)[0], "not_found")
        self.assertEqual(KS.locate(np.zeros((600, 800, 3), np.uint8), self.data)[0], "not_found")
        two = self.picture({})
        two[400:400 + WIN[1], 20:20 + WIN[0]] = window_picture()
        self.assertEqual(KS.locate(two, self.data)[0], "not_found")       # two windows: never a guess
        self.assertEqual(KS.locate(np.zeros((10, 10, 3), np.uint8), self.data)[0], "not_found")

    def test_a_result_without_the_window_has_no_cells(self):
        r = KS.scan(np.zeros((600, 800, 3), np.uint8), self.data, self.tp)
        self.assertEqual((r.status, r.cells, r.window), ("not_found", (), None))
        r = KS.scan(self.picture({}, at=(650, 200)), self.data, self.tp)
        self.assertEqual((r.status, r.cells), ("cut_off", ()))


class TestCells(_Scan):
    def test_found_check_and_empty(self):
        c = self.cells(self.picture({"KeyA": self.icons["skill/a"], "KeyS": self.icons["skill/b"],
                                     "KeyD": self.icons["skill/twin1"], "KeyF": self.icons["skill/near1"],
                                     "Digit1": self.icons["skill/solo"], "F12": self.icons["skill/a"]}))
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "found", "item": "a"})
        self.assertEqual(c["KeyS"], {"code": "KeyS", "status": "found", "item": "b"})
        self.assertEqual(c["Digit1"], {"code": "Digit1", "status": "found", "item": "solo"})
        # O-2: identical pictures are ALWAYS Check, every member offered, none chosen
        self.assertEqual(c["KeyD"], {"code": "KeyD", "status": "check", "candidates": ["twin_one", "twin_two"]})
        # a near tie (one pixel differs): Check with both
        self.assertEqual(c["KeyF"]["status"], "check")
        self.assertEqual(set(c["KeyF"]["candidates"]), {"near_one", "near_two"})
        self.assertEqual(c["KeyG"], {"code": "KeyG", "status": "empty"})
        self.assertEqual(c["KeyH"], {"code": "KeyH", "status": "empty"})
        # F12 is reported as seen; the page's review never applies it (keysImport.buildReview: "not applied")
        self.assertEqual(c["F12"], {"code": "F12", "status": "found", "item": "a"})

    def test_never_a_guess(self):
        unknown = icon(42)                                                # not in the pack at all
        c = self.cells(self.picture({"KeyA": unknown, "KeyS": self.icons["skill/old"], "KeyD": self.big}))
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "check", "candidates": []})
        self.assertEqual(c["KeyS"], {"code": "KeyS", "status": "check", "candidates": []})   # retired: never offered
        # the big icon is not in the pack; its top-left quarter is ('part'): a perfect partial match that does not
        # explain the cell -> Check, never 'found part'
        self.assertEqual(c["KeyD"]["status"], "check")
        self.assertIn("part", c["KeyD"]["candidates"])

    def test_without_the_cells_empty_reference_nothing_is_found_or_empty(self):
        """B (review): Found needs the cell's empty reference (nothing else shows the icon explains the cell)."""
        d = doc(cells=[{"code": c, "x": x, "y": y, "w": CELL, "h": CELL} for c, x, y in SLOTS])     # no 'empty' flag
        self.write_data(self.t / "noempty", d)
        data = KS.load_from(self.t / "noempty", CODES)
        r = KS.scan(self.picture({"KeyA": self.icons["skill/a"]}), data, self.tp)
        c = {x["code"]: x for x in r.cells}
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "check", "candidates": ["a"]})
        self.assertEqual(c["KeyG"], {"code": "KeyG", "status": "check", "candidates": []})     # blank: not 'empty'

    def test_an_icon_where_the_reference_says_empty_is_check(self):
        th = dict(self.data.thresholds, empty_rms=255.0)                  # every cell 'looks empty'
        data = KS.ScanData(**{**self.data.__dict__, "thresholds": th})
        r = KS.scan(self.picture({"KeyA": self.icons["skill/a"]}), data, self.tp)
        c = {x["code"]: x for x in r.cells}
        self.assertEqual(c["KeyA"]["status"], "check")                    # a conflict is never resolved by a guess
        self.assertEqual(c["KeyG"]["status"], "empty")

    def test_a_tiny_icon_is_never_found(self):
        th = dict(self.data.thresholds, min_pixels=2000)
        data = KS.ScanData(**{**self.data.__dict__, "thresholds": th})
        c = {x["code"]: x for x in KS.scan(self.picture({"KeyA": self.icons["skill/a"]}), data, self.tp).cells}
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "check", "candidates": ["a"]})

    def test_the_picture_is_not_changed_and_cancel_stops(self):
        pic = self.picture({"KeyA": self.icons["skill/a"]})
        before = pic.copy()
        r = KS.scan(pic, self.data, self.tp)
        self.assertTrue(np.array_equal(pic, before))
        self.assertEqual(r.counts(), {"found": 1, "check": 0, "empty": 7})
        self.assertGreaterEqual(r.ms, 0)
        calls = []
        with self.assertRaises(KS.Cancelled):
            KS.scan(pic, self.data, self.tp, cancel=lambda: calls.append(1) or len(calls) > 3)
        with self.assertRaises(ValueError):
            KS.scan(pic[:, :, 0], self.data, self.tp)


class TestNoGuessAcrossTheShortlist(_Tmp):
    """A (review MAJOR): a twin is one group whatever its canvas; a group that could not be compared, or one cut from
    the shortlist while scoring exactly as one taken, never lets another be Found."""

    def scan_with(self, icons, catalog_items, drawn, **th):
        make_pack(self.t / "icons", icons)
        cat = CK.Catalog("t.1", tuple(catalog_items), "")
        tp = KS.build_templates("testpack", TH["mask_alpha"], "testc", cat, self.t / "icons")
        self.write_data(self.t / "data")
        data = KS.load_from(self.t / "data", CODES)
        data = KS.ScanData(**{**data.__dict__, "thresholds": dict(data.thresholds, **th)})
        pic = np.random.default_rng(11).integers(0, 60, (600, 800, 3)).astype(np.uint8)
        win = window_picture()
        draw(win, drawn, 10, 40)                                          # KeyA
        pic[200:200 + WIN[1], 300:300 + WIN[0]] = win
        r = KS.scan(pic, data, tp)
        return tp, {c["code"]: c for c in r.cells}["KeyA"]

    def test_a_twin_on_a_larger_canvas_is_the_same_group(self):
        a = icon(3, 30, 30)                                               # real-pack shape: 30 x 30 in a 32 canvas ...
        small = np.zeros((32, 32, 4), np.uint8)
        small[1:31, 1:31] = a
        large = np.zeros((36, 36, 4), np.uint8)                           # ... and the same pixels in a 36 canvas
        large[3:33, 2:32] = a
        tp, c = self.scan_with({"skill/s": small, "skill/l": large, "skill/x": icon(9)},
                               [item(1, "small", "skill/s"), item(2, "large", "skill/l"), item(3, "x", "skill/x")],
                               small, search_px=0)                        # searched region 34 x 34 < the 36 canvas
        g = next(g for g in tp.groups if "small" in g.items)
        self.assertEqual((g.items, g.bgr.shape[:2], g.foot_at), (("small", "large"), (30, 30), (0, 0)))
        self.assertEqual(c, {"code": "KeyA", "status": "check", "candidates": ["small", "large"]})   # O-2

    def test_a_group_too_large_to_compare_blocks_found(self):
        a = icon(3)
        big = np.dstack([cv2.resize(a[:, :, :3], (40, 40), interpolation=cv2.INTER_NEAREST),
                         np.full((40, 40), 255, np.uint8)])               # the same colours, 40 x 40 opaque
        _, c = self.scan_with({"skill/a": a, "skill/big": big}, [item(1, "a", "skill/a"), item(2, "big", "skill/big")],
                              a, search_px=0)
        self.assertEqual(c, {"code": "KeyA", "status": "check", "candidates": ["a", "big"]})
        _, c = self.scan_with({"skill/a": a, "skill/big": big}, [item(1, "a", "skill/a"), item(2, "big", "skill/big")],
                              a, search_px=3)                             # region 40: compared, and 'a' is found
        self.assertEqual(c, {"code": "KeyA", "status": "found", "item": "a"})
        _, c = self.scan_with({"skill/a": a, "skill/big": big}, [item(1, "a", "skill/a"), item(2, "big", "skill/big")],
                              a, search_px=0, max_candidates=1)           # NIT (review): the cut keeps it offered
        self.assertEqual(c, {"code": "KeyA", "status": "check", "candidates": ["a", "big"]})

    def test_equal_colour_scores_are_compared_and_never_cut_silently(self):
        a = icon(3)                                                       # 30 x 28: eight flips / turns, one colour
        turns = [a, a[:, ::-1], a[::-1], a[::-1, ::-1]]                   # histogram, eight different pictures
        turns += [np.ascontiguousarray(x.transpose(1, 0, 2)) for x in turns]
        icons = {f"skill/t{i}": np.ascontiguousarray(x) for i, x in enumerate(turns)}
        icons["skill/x"] = icon(9)
        items = [item(i + 1, f"t{i}", f"skill/t{i}") for i in range(8)] + [item(9, "x", "skill/x")]
        for shortlist, found in ((2, False), (3, False), (4, True), (8, True)):   # equals taken up to 2 x shortlist
            _, c = self.scan_with(icons, items, a, shortlist=shortlist)
            if found:
                self.assertEqual(c, {"code": "KeyA", "status": "found", "item": "t0"}, shortlist)
            else:
                self.assertEqual(c["status"], "check", shortlist)         # equals still left off: never Found
                self.assertIn("t0", c["candidates"])


LABEL = (slice(4, 15), slice(4, 15))                # a drawn key label in the cell (rows, columns)


def label(win, x, y):
    """Draw a red key label with a white outline into the cell at (x, y), as the game does on every slot."""
    win[y + 3:y + 16, x + 3:x + 16] = (255, 255, 255)
    win[y + 4:y + 15, x + 4:x + 15] = (34, 34, 255)


def label_mask():
    """The window mask of the labels of every slot: the label +- 1 px (white = never compared)."""
    m = np.zeros((WIN[1], WIN[0]), np.uint8)
    for _, x, y in SLOTS:
        m[y + 3:y + 16, x + 3:x + 16] = 255
    return m


class TestMasks(_Tmp):
    """The data mask (the key's drawn label, fixed to the cell while the icon slides), the stack-count band (consumable
    pictures only) and O-2 under the mask: icons identical on the compared pixels are ONE group, always Check."""

    def setUp(self):
        super().setUp()
        self.a, self.b = icon(3, 32, 32), icon(4, 32, 32)
        self.a_twin = self.a.copy()                               # differs from 'a' ONLY under the label
        self.a_twin[6:12, 6:12, :3] = 255 - self.a_twin[6:12, 6:12, :3]
        self.potion = icon(8, 30, 27)
        make_pack(self.t / "icons", {"skill/a": self.a, "skill/b": self.b, "skill/twin": self.a_twin,
                                     "consume/p": self.potion})
        self.catalog = CK.Catalog("t.1", (item(1, "a", "skill/a"), item(2, "b", "skill/b"), item(3, "twin", "skill/twin"),
                                          item(4, "potion", "consume/p")), "")
        self.tp = KS.build_templates("testpack", TH["mask_alpha"], "testc", self.catalog, self.t / "icons")

    def data(self, mask=True, count=True, **over):
        empty = window_picture()
        for _, x, y in SLOTS:
            label(empty, x, y)
        d = doc(**over)
        if mask:
            d["mask"] = {"file": "mask.png", "sha256": ""}
        if count:
            d["count"] = {"y": 19, "h": 11, "folders": ["consume"], "provisional": "test"}
        name = f"d{len(list(self.t.iterdir()))}"
        self.write_data(self.t / name, d, anchor=empty[0:20, 0:60], empty=empty, mask=label_mask() if mask else None)
        return KS.load_from(self.t / name, CODES)

    def scan(self, data, draws, digits=()):
        pic = np.random.default_rng(11).integers(0, 60, (600, 800, 3)).astype(np.uint8)
        win = window_picture()
        for code, a in draws.items():
            _, x, y = next(s for s in SLOTS if s[0] == code)
            draw(win, a, x, y)
        for code in digits:                                       # a stack count over rows 20-28 of the cell
            _, x, y = next(s for s in SLOTS if s[0] == code)
            win[y + 20:y + 29, x + 9:x + 24] = 0
            win[y + 22:y + 27, x + 11:x + 22] = 255
        for _, x, y in SLOTS:
            label(win, x, y)
        pic[200:200 + WIN[1], 300:300 + WIN[0]] = win
        r = KS.scan(pic, data, self.tp)
        self.assertEqual(r.status, "done")
        return {c["code"]: c for c in r.cells}

    def test_the_mask_is_loaded_and_checked(self):
        d = self.data()
        c = d.cells[0]
        self.assertEqual(c.excl.shape, (CELL + 2 * KS.MARGIN, CELL + 2 * KS.MARGIN))
        m = KS.MARGIN
        self.assertTrue(c.excl[m + 3:m + 16, m + 3:m + 16].all())
        self.assertEqual(int(c.excl.sum()), 13 * 13)
        self.assertEqual(d.count, KS.Count(19, 11, frozenset({"consume"})))
        grey = label_mask()
        grey[0, 0] = 128
        dd = doc(mask={"file": "mask.png", "sha256": ""})
        self.write_data(self.t / "grey", dd, mask=grey)
        with self.assertRaisesRegex(KS.ScanDataError, "black .* and white"):
            KS.load_from(self.t / "grey", CODES)
        self.assertIsNone(self.data(mask=False).cells[0].excl)

    def test_a_label_over_the_icon_is_left_out(self):
        with_mask = self.scan(self.data(), {"KeyS": self.b})
        self.assertEqual(with_mask["KeyS"], {"code": "KeyS", "status": "found", "item": "b"})
        self.assertEqual(with_mask["KeyG"], {"code": "KeyG", "status": "empty"})
        without = self.scan(self.data(mask=False), {"KeyS": self.b})
        self.assertEqual(without["KeyS"]["status"], "check")             # the label spoils the comparison: no guess

    def test_icons_identical_under_the_mask_are_one_group(self):
        """O-2 recomputed under the mask: 'a' and 'twin' differ only under the label -> Check with both."""
        c = self.scan(self.data(), {"KeyA": self.a, "KeyD": self.a_twin})
        for code in ("KeyA", "KeyD"):
            self.assertEqual(c[code]["status"], "check", code)
            self.assertEqual(set(c[code]["candidates"][:2]), {"a", "twin"}, code)
        alone = self.scan(self.data(), {"KeyA": self.b})                  # control: 'b' has no twin under the mask
        self.assertEqual(alone["KeyA"], {"code": "KeyA", "status": "found", "item": "b"})
        self.assertEqual(len([g for g in self.tp.groups if set(g.items) & {"a", "twin"}]), 2)   # two pictures

    def test_the_count_band_only_for_consumable_pictures(self):
        c = self.scan(self.data(), {"KeyA": self.potion, "KeyS": self.b}, digits=("KeyA", "KeyS"))
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "found", "item": "potion"})
        self.assertEqual(c["KeyS"]["status"], "check")                   # a skill picture: its count rows compared
        no_band = self.scan(self.data(count=False), {"KeyA": self.potion}, digits=("KeyA",))
        self.assertEqual(no_band["KeyA"]["status"], "check")

    def test_a_twin_cut_from_the_shortlist_still_blocks_found(self):
        """MAJOR-1 (review): pictures identical on the compared pixels but different under the label or in the count
        band rank apart by colour; with one per kind shortlisted the twin is cut, and the whole-pack check still makes
        the cell Check with both (without it: 'a' / 'potion' alone at 1.0, Found - the wrong item on KeyS / KeyF)."""
        a = self.a.copy()                                         # a hole under the label; 'twin' is opaque there:
        a[6:12, 6:12, 3] = 0                                      # more pixels, a lower colour agreement
        potion = self.potion.copy()                               # a hole in the count band (cell rows 19-29) ...
        potion[17:25, 2:20, 3] = 0
        twin, potion_b = self.a, self.potion                      # ... the same pictures, opaque there
        make_pack(self.t / "icons2", {"skill/a": a, "skill/twin": twin, "skill/b": self.b,
                                      "consume/p": potion, "consume/pb": potion_b})
        cat = CK.Catalog("t.2", (item(1, "a", "skill/a"), item(2, "twin", "skill/twin"), item(3, "b", "skill/b"),
                                 item(4, "potion", "consume/p"), item(5, "potion_b", "consume/pb")), "")
        self.tp = KS.build_templates("testpack", TH["mask_alpha"], "testc", cat, self.t / "icons2")
        data = self.data()
        data = KS.ScanData(**{**data.__dict__, "thresholds": dict(data.thresholds, shortlist=1)})
        short = KS._shortlist                                     # the shortlist alone names one of each pair
        seen = []
        KS._shortlist = lambda *a, **k: seen.append((a[1].code, short(*a, **k))) or seen[-1][1]
        try:
            c = self.scan(data, {"KeyA": a, "KeyS": twin, "KeyD": potion, "KeyF": potion_b,
                                 "KeyG": self.b}, digits=("KeyD", "KeyF"))
        finally:
            KS._shortlist = short
        names = [{i for j in x[0] for i in self.tp.groups[j].items} for code, x in seen if code in ("KeyS", "KeyF")]
        self.assertTrue(all(len(n) == 2 and not ({"a", "twin"} <= n or {"potion", "potion_b"} <= n) for n in names))
        for code, pair in (("KeyA", {"a", "twin"}), ("KeyS", {"a", "twin"}), ("KeyD", {"potion", "potion_b"}),
                           ("KeyF", {"potion", "potion_b"})):
            self.assertEqual(c[code]["status"], "check", code)
            self.assertEqual(set(c[code]["candidates"][:2]), pair, code)
        self.assertEqual(c["KeyG"], {"code": "KeyG", "status": "found", "item": "b"})   # control: no twin

    def test_too_few_compared_pixels_is_never_found(self):
        data = self.data()
        data = KS.ScanData(**{**data.__dict__, "thresholds": dict(data.thresholds, min_pixels=32 * 32 - 13 * 13 + 1)})
        self.assertEqual(self.scan(data, {"KeyS": self.b})["KeyS"], {"code": "KeyS", "status": "check",
                                                                    "candidates": ["b"]})

    def test_the_masked_comparison_is_exact(self):
        """_Planes against a direct sum at every placement; with nothing left out it equals OpenCV's masked TM_SQDIFF."""
        r = np.random.default_rng(5)
        region = r.integers(0, 256, (38, 40, 3)).astype(np.uint8)
        keep = r.random((38, 40)) > 0.3
        for g in self.tp.groups:
            h, w = g.mask.shape
            sims = np.zeros((39 - h, 41 - w))
            for y in range(39 - h):
                for x in range(41 - w):
                    m = keep[y:y + h, x:x + w] & (g.mask > 0)
                    d = region[y:y + h, x:x + w].astype(np.float64) - g.bgr
                    sims[y, x] = 1 - np.sqrt((d[m] ** 2).sum() / (3 * m.sum())) / 255
            s, at, n = KS._Planes(region, keep).compare(g)
            self.assertAlmostEqual(s, sims.max(), places=12)
            self.assertEqual(at, tuple(int(v) for v in np.unravel_index(np.argmax(sims), sims.shape)))
            y, x = at
            self.assertEqual(n, int((keep[y:y + h, x:x + w] & (g.mask > 0)).sum()))
            s2, at2, n2 = KS._Planes(region, np.ones((38, 40), bool)).compare(g)
            s3, at3, n3 = KS._exact(region, g)
            self.assertAlmostEqual(s2, s3, places=4)
            self.assertEqual((at2, n2), (at3, n3))


class TestCosmicData(unittest.TestCase):
    """The committed Cosmic data (cut from the owner's T pictures shot 1 + shot 9) on pictures COMPOSED from its own
    empty reference and the pack (drawn as the game draws them: alpha-blended on the key cap, the label on top). A
    regression of the data and the scanner together; the E / N pictures and the D-4 gate are what measure accuracy."""

    @classmethod
    def setUpClass(cls):
        cls.data = KS.load_from(KS.data_folder("cosmic"))
        cls.tp = KS.templates(cls.data.pack, cls.data.thresholds["mask_alpha"], cls.data.client)
        folder = KS.data_folder("cosmic")
        cls.empty = cv2.imread(str(folder / "empty.png"))
        cls.mask = cv2.imread(str(folder / "mask.png"), cv2.IMREAD_GRAYSCALE) > 0
        cls.slot = {c.code: (c.x, c.y) for c in cls.data.cells}

    def compose(self, draws, at=(90, 150)):
        win = self.empty.copy()
        icons = KS.release.resource_path("msbot/assets/keys/icons") / "cosmic"
        for code, art, (ox, oy), count in draws:
            a = cv2.imread(str(icons / f"{art}.png"), cv2.IMREAD_UNCHANGED)
            x, y = self.slot[code]
            h, w = a.shape[:2]
            al = a[:, :, 3:4].astype(np.float64) / 255.0
            reg = win[y + oy:y + oy + h, x + ox:x + ox + w].astype(np.float64)
            win[y + oy:y + oy + h, x + ox:x + ox + w] = np.floor(a[:, :, :3] * al + reg * (1 - al) + 0.5)
            if count:                                                     # a stack count: rows 20-30, bottom left
                win[y + 20:y + 31, x:x + 24] = 0
                win[y + 22:y + 29, x + 2:x + 22] = 255
        win[self.mask] = self.empty[self.mask]                            # the labels are drawn over the icons
        pic = np.random.default_rng(3).integers(0, 255, (600, 800, 3)).astype(np.uint8)
        pic[at[1]:at[1] + 373, at[0]:at[0] + 629] = win
        r = KS.scan(pic, self.data, self.tp)
        self.assertEqual((r.status, r.window), ("done", (at[0], at[1], 629, 373)))
        return r

    def test_the_empty_window_is_all_empty(self):
        r = self.compose([])
        self.assertEqual(r.counts(), {"found": 0, "check": 0, "empty": 71})

    def test_composed_keys(self):
        r = self.compose([("ControlLeft", "function/52", (0, 0), False), ("KeyA", "skill/4101004", (0, 0), False),
                          ("KeyQ", "consume/2000000", (3, 2), True), ("Delete", "consume/2000002", (3, 2), True),
                          ("KeyZ", "consume/2000000", (3, 2), False)])
        c = {x["code"]: x for x in r.cells}
        self.assertEqual(c["ControlLeft"], {"code": "ControlLeft", "status": "found", "item": "attack"})
        self.assertEqual(c["KeyQ"], {"code": "KeyQ", "status": "found", "item": "red_potion"})      # under its count
        self.assertEqual(c["KeyZ"], {"code": "KeyZ", "status": "found", "item": "red_potion"})      # no count drawn
        # catalog cleanup (2026-12-10): Haste (three jobs' identical pictures) and White Potion (two item ids) are ONE
        # label each, so they are found as that entry; a genuine twin of two names stays Check (test below)
        self.assertEqual(c["KeyA"], {"code": "KeyA", "status": "found", "item": "skill_4101004"})
        self.assertEqual(c["Delete"], {"code": "Delete", "status": "found", "item": "consume_2000002"})
        self.assertEqual(r.counts(), {"found": 5, "check": 0, "empty": 66})

    def test_identical_pictures_of_different_names_stay_check(self):
        """Genuine ambiguity is kept: Orange Potion and Orange Potion for Beginners share one picture."""
        r = self.compose([("KeyQ", "consume/2000001", (3, 2), False)])
        c = {x["code"]: x for x in r.cells}
        self.assertEqual(c["KeyQ"]["status"], "check")
        self.assertEqual({CK.catalog().by_id[i].name for i in c["KeyQ"]["candidates"]},
                         {"Orange Potion", "Orange Potion for Beginners"})


class TestRealPack(unittest.TestCase):
    """The bundled Cosmic pack on SYNTHETIC lossless cells (every 5th group): single-item pictures found, identical
    groups Check, nothing wrong. Synthetic placement and background: NOT evidence for the game's own window."""

    def test_the_pack_on_synthetic_cells(self):
        tp = KS.build_templates("cosmic", TH["mask_alpha"], "cosmic")
        multi = [g for g in tp.groups if len(g.items) > 1]
        # O-2's identical groups of DIFFERENT labels (100 groups / 296 ids before the catalog cleanup of 2026-12-10)
        self.assertEqual((len(multi), sum(len(g.items) for g in multi)), (41, 115))
        bg = slot_background()
        cell = KS.Cell("KeyA", 0, 0, CELL, CELL, bg)
        pack = KS._Pack(tp)                                               # shared, as scan() shares it
        right = wrong = check_all = 0
        groups = [g for g in tp.groups if g.items and max(g.bgr.shape[:2]) <= CELL][::5]   # larger ones: not here
        t0 = time.perf_counter()
        for g in groups:
            pic = np.zeros((CELL + 10, CELL + 10, 3), np.uint8)
            pic[5:5 + CELL, 5:5 + CELL] = bg
            a = np.dstack([g.bgr, g.mask])
            draw(pic[5:5 + CELL, 5:5 + CELL], a, 0, 0)
            out = KS.scan_cell(pic, (5, 5, CELL, CELL), cell, tp, TH, pack=pack)
            if out["status"] == "found":
                right += out["item"] == g.items[0] and len(g.items) == 1
                wrong += out["item"] != g.items[0] or len(g.items) != 1
            else:
                self.assertEqual(out["status"], "check")
                check_all += len(g.items) > 1 and set(g.items) <= set(out["candidates"])
        ms = (time.perf_counter() - t0) / len(groups) * 1000
        self.assertEqual(wrong, 0)
        self.assertEqual(right + check_all, len(groups), (right, check_all, len(groups)))
        print(f"\n  real pack, synthetic cells: {len(groups)} cells, {right} found, {check_all} identical-group "
              f"checks, 0 wrong, {ms:.1f} ms per cell (lab desktop; not a gate)")


class TestPackCheck(unittest.TestCase):
    """MAJOR-1 (review): _Pack.near names EVERY group whose exact similarity (_Planes, on its own compared pixels)
    reaches the floor, and nothing far below it."""

    def test_near_is_a_tight_superset_of_the_exact_comparison(self):
        r = np.random.default_rng(21)
        groups = []
        for j in range(60):
            h, w = int(r.integers(6, 33)), int(r.integers(6, 33))
            m = np.where(r.random((h, w)) > 0.15, 255, 0).astype(np.uint8)
            m[0, :] = m[-1, :] = m[:, 0] = m[:, -1] = 255         # its box is its opaque box
            bgr = (r.integers(0, 256, (h, w, 3)) * (m[:, :, None] > 0)).astype(np.uint8)
            groups.append(KS.Group((f"i{j}",), bgr, m, m > 0, int((m > 0).sum()), (0, 0),
                                   frozenset({"consume" if j % 2 else "skill"})))
        region = r.integers(0, 256, (36, 36, 3)).astype(np.uint8)
        planted = []
        for (y, x, noise) in ((1, 1, 0), (19, 18, 5), (1, 19, 32)):                  # at, above and below floors
            g = next(g for g in groups if g.mask.shape[0] <= 16 and g.mask.shape[1] <= 16 and g not in planted)
            h, w = g.mask.shape
            sub = region[y:y + h, x:x + w]
            sub[g.mask > 0] = np.clip(g.bgr[g.mask > 0].astype(int) + r.integers(-noise, noise + 1, (g.pixels, 3)),
                                      0, 255)
            planted.append(g)
        keep = np.ones((36, 36), bool)
        keep[3:14, 2:15] = False                                  # a label
        band = keep.copy()
        band[21:34] = False                                       # a count band
        tp = KS.Templates(tuple(groups), None, None)
        pack = KS._Pack(tp, KS.Count(19, 13, frozenset({"consume"})))
        exact = [KS._Planes(region, band if "consume" in g.folders else keep).compare(g)[0] for g in groups]
        for floor in (0.8, 0.9, 0.95, 0.97, 0.99, 1.0):
            near, whole = pack.near(region, keep, band, floor)
            self.assertTrue(whole)
            named = set(int(j) for j in near)
            self.assertEqual({j for j, e in enumerate(exact) if e >= floor} - named, set(), floor)
            self.assertTrue(all(exact[j] >= floor - KS._Pack.SLACK - 1e-9 for j in named), floor)
        ix = [groups.index(g) for g in planted]
        self.assertEqual([exact[j] for j in ix][0], 1.0)
        self.assertTrue(0.95 < exact[ix[1]] < 1.0 and 0.9 < exact[ix[2]] < 0.95, [exact[j] for j in ix])
        self.assertEqual([sorted(set(ix) & set(int(j) for j in pack.near(region, keep, band, f)[0]))
                          for f in (0.9, 0.95, 1.0)], [sorted(ix), sorted(ix[:2]), ix[:1]])
        small = KS._Pack(tp)                                      # no count: one keep, larger groups refused
        self.assertFalse(small.near(region[:20, :20], None, None, 0.9)[1])


class TestRealPackUnderTheCosmicMask(unittest.TestCase):
    """MAJOR-1 (review): EVERY picture of the bundled pack drawn (its opaque pixels) into the Cosmic cell with the most
    label pixels, the label drawn over it, scanned with the committed data (mask, count band, thresholds): never Found
    as another group; pictures identical to another on the compared pixels are Check. SYNTHETIC cells: not evidence
    for the game's own window."""

    def test_every_pack_picture_in_a_cosmic_cell(self):
        data = KS.load_from(KS.data_folder("cosmic"))
        tp = KS.templates(data.pack, data.thresholds["mask_alpha"], data.client)
        folder = KS.data_folder("cosmic")
        empty = cv2.imread(str(folder / "empty.png"))
        mask = cv2.imread(str(folder / "mask.png"), cv2.IMREAD_GRAYSCALE) > 0
        cell = max(data.cells, key=lambda c: int(mask[c.y:c.y + c.h, c.x:c.x + c.w].sum()))
        pack = KS._Pack(tp, data.count)
        found = check = 0
        t0 = time.perf_counter()
        for g in tp.groups:
            win = empty.copy()
            h, w = g.mask.shape
            y, x = cell.y + (cell.h - h) // 2, cell.x + (cell.w - w) // 2
            win[y:y + h, x:x + w][g.mask > 0] = g.bgr[g.mask > 0]
            win[mask] = empty[mask]                                       # the label over the icon
            out = KS.scan_cell(win, (0, 0, *data.window), cell, tp, data.thresholds, count=data.count, pack=pack)
            if out["status"] == "found":
                self.assertEqual((out["item"],), g.items, g.items)    # its own single item, never another group's
                found += 1
            else:
                self.assertEqual(out["status"], "check", g.items)
                self.assertTrue(set(g.items) <= set(out["candidates"]) or len(out["candidates"]) >= 6, g.items)
                check += 1
        ms = (time.perf_counter() - t0) / len(tp.groups) * 1000
        self.assertEqual(found + check, len(tp.groups))
        print(f"\n  real pack under the Cosmic mask ({cell.code}): {len(tp.groups)} pictures, {found} found (own "
              f"item), {check} check, 0 wrong, {ms:.1f} ms per cell (lab desktop; not a gate)")


if __name__ == "__main__":
    unittest.main()
