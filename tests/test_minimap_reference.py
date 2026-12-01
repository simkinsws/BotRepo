"""Smart Patrol's reference marker (2026-12-01, MARKER_ALTERNATIVES_REPORT.md): with a CONFIRMED registration of the
map's catalog minimap art, the marker-coloured pixels that match that art are left out and the unchanged marker rules
decide (find_marker_ref / reference_marker). Without a confirmed reference the observation is unchanged.
Synthetic minimaps with a known true centre, real labelled HHG II / FSoE crops, and one end-to-end dry session of the
real session tool on a recorded HHG II stall frame."""
import json
import os
import tempfile
import time
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot.config import MinimapConfig
from msbot.observation import CaptureStatus, MinimapObs, Observation, Status
from msbot.perception.minimap import find_marker, find_marker_ref, find_minimap_rect
from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset, reference_marker

CFG = MinimapConfig()
BG, BALE, GRASS = (60, 58, 56), (40, 190, 220), (40, 160, 70)
MARK, PALE = (2, 233, 238), (136, 255, 255)
RING = ("..##..", ".####.", "##oo##", "##oo##", ".####.", "..##..")     # Cosmic marker (measured 2026-11-26)
DISC = ("..##..", ".####.", "######", "######", ".####.", "..##..")     # Classic marker
BALE_ROWS = ("####..", "######", ".#####", "..####", "..####", "...###")
RECT = (20, 30, 180, 140)                                   # minimap rect in the frame (crop 160 x 110)
OFF = (10, 5)                                               # art origin inside the crop (the registration)


def paint(img, x, y, rows, colours):
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch in colours:
                img[y + j, x + i] = colours[ch]


def catalog_art():
    """the map's own minimap image: black background, a grass strip and two hay bales (marker-coloured)."""
    a = np.zeros((90, 130, 3), np.uint8)
    a[60:63, 5:125] = GRASS
    paint(a, 60, 54, BALE_ROWS, {"#": BALE}); paint(a, 100, 54, BALE_ROWS, {"#": BALE})
    paint(a, 30, 57, ("###", "###", "###"), {"#": BALE})        # a small piece (merges with a marker into <= 10 px)
    return a


ART = catalog_art()
REG = types.SimpleNamespace(geo={"art": ART})


def frame(marker=None, rows=RING, extra=(), art_shift=(0, 0)):
    """a client frame: the minimap = grey window + the art at OFF (+ art_shift) + the marker drawn ON TOP (crop coords)."""
    f = np.full((200, 220, 3), 30, np.uint8)
    crop = np.full((RECT[3] - RECT[1], RECT[2] - RECT[0], 3), BG, np.uint8)
    dx, dy = OFF[0] + art_shift[0], OFF[1] + art_shift[1]
    m = ART.sum(axis=2) > 0
    region = crop[dy:dy + ART.shape[0], dx:dx + ART.shape[1]]
    region[m] = ART[m]
    for x, y in extra:
        paint(crop, x, y, rows, {"#": MARK, "o": PALE})
    if marker is not None:
        paint(crop, marker[0], marker[1], rows, {"#": MARK, "o": PALE})
    f[RECT[1]:RECT[3], RECT[0]:RECT[2]] = crop
    return f


def truth(m):
    return m[0] + 2.5, m[1] + 2.5


def obs(marker=None, style="cosmic", minimap=True):
    return Observation(frame_id=1, t=0.0, capture=CaptureStatus.OK,
                       minimap=MinimapObs(RECT, "auto", marker_style=style) if minimap else None,
                       marker=marker, marker_status=Status.OK if marker else Status.AMBIGUOUS, marker_detail="engine")


def dist(p, q):
    return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5


GOOD = OFF + (1.0,)
BALE1 = (OFF[0] + 60, OFF[1] + 54)                           # first bale's top-left in crop coords
PIECE = (OFF[0] + 30, OFF[1] + 57)                           # the small piece's top-left in crop coords


class TestReferenceMarker(unittest.TestCase):
    def test_marker_touching_map_art_is_placed_at_its_true_centre(self):
        m = (PIECE[0] - 6, PIECE[1] - 1)                     # right tip touches the small piece
        f = frame(m)
        old = find_marker(f, RECT, CFG, truth(m), "cosmic")[0]
        o = reference_marker(obs(old), f, REG, GOOD, CFG)
        self.assertEqual(o.marker_status, Status.OK, o.marker_detail)
        self.assertLessEqual(dist(o.marker, truth(m)), 0.01)
        self.assertGreater(dist(old, truth(m)), 1.0)         # the unchanged rule alone: merged, biased centroid

    def test_marker_drawn_over_map_art_keeps_its_own_pixels(self):
        for k in (1, 2, 3, 4):                               # 1-4 columns of the bale under the marker
            m = (BALE1[0] - 6 + k, BALE1[1])
            o = reference_marker(obs(None), frame(m), REG, GOOD, CFG)
            self.assertEqual(o.marker_status, Status.OK, (k, o.marker_detail))
            self.assertLessEqual(dist(o.marker, truth(m)), 0.01, k)

    def test_stationary_marker_same_answer_every_frame_and_nothing_is_kept(self):
        m = (BALE1[0] - 3, BALE1[1]); f = frame(m); o0 = obs(None); art0 = ART.copy()
        res = {reference_marker(o0, f, REG, GOOD, CFG).marker for _ in range(60)}
        self.assertEqual(res, {truth(m)})
        self.assertIsNone(o0.marker)                         # the input observation is not changed
        self.assertTrue(np.array_equal(ART, art0))           # nor the catalog art; no state anywhere

    def test_without_learned_anything_a_fresh_start_on_art_is_found(self):
        m = (BALE1[0] - 2, BALE1[1])                         # the session starts with the marker on the bale
        o = reference_marker(obs(None), frame(m), REG, GOOD, CFG)
        self.assertLessEqual(dist(o.marker, truth(m)), 0.01)

    # ---------------------------------------------------------------- negative cases
    def test_absent_marker_gives_no_position_never_map_art(self):
        f = frame(None)
        o = reference_marker(obs(None), f, REG, GOOD, CFG)
        self.assertIsNone(o.marker); self.assertEqual(o.marker_status, Status.NOT_FOUND)
        engine_on_bale = (BALE1[0] + 3, BALE1[1] + 2.5)       # the engine took a bale for the marker
        o = reference_marker(obs(engine_on_bale), f, REG, GOOD, CFG)
        self.assertIsNone(o.marker, o.marker_detail)         # authoritative: the bale is never returned

    def test_ambiguous_observations_stay_ambiguous(self):
        f = frame(None, extra=((20, 20), (120, 20)))          # two marker-like dots, neither is map art
        o = reference_marker(obs(None), f, REG, GOOD, CFG)
        self.assertIsNone(o.marker); self.assertEqual(o.marker_status, Status.AMBIGUOUS)
        o = reference_marker(obs((24.0, 23.0)), f, REG, GOOD, CFG)   # the engine's hint: unchanged continuity rule
        self.assertEqual(o.marker, (22.5, 22.5))

    def test_marker_hidden_in_art_of_its_own_colour_gives_no_position(self):
        art = ART.copy(); paint(art, 20, 40, DISC, {"#": MARK})      # map art that looks exactly like the marker
        reg = types.SimpleNamespace(geo={"art": art})
        f = frame((OFF[0] + 20, OFF[1] + 40), rows=DISC)
        o = reference_marker(obs(None, "classic"), f, reg, GOOD, CFG)
        self.assertIsNone(o.marker)

    def test_invalid_registration_leaves_the_observation_unchanged(self):
        f = frame((BALE1[0] - 6, BALE1[1]))
        o0 = obs((70.0, 60.0))
        for off in (None, OFF + (FLOOR_OK - 0.01,), OFF + (0.0,), (900, 900, 1.0), (-900, -900, 1.0)):
            self.assertIs(reference_marker(o0, f, REG, off, CFG), o0, off)
        self.assertIs(reference_marker(replace(o0, minimap=None), f, REG, GOOD, CFG).minimap, None)
        self.assertIs(reference_marker(o0, None, REG, GOOD, CFG), o0)
        self.assertIsNone(reference_marker(None, f, REG, GOOD, CFG))

    def test_misregistered_art_never_moves_the_marker_or_returns_art(self):
        m = (BALE1[0] - 6, BALE1[1] + 1)
        for sh in ((1, 0), (-1, 0), (0, 1), (3, 2)):          # a 'confirmed' offset that is in fact wrong
            o = reference_marker(obs(None), frame(m, art_shift=sh), REG, GOOD, CFG)
            self.assertTrue(o.marker is None or dist(o.marker, truth(m)) <= 1.0, (sh, o.marker, o.marker_detail))

    def test_the_engine_marker_style_is_used(self):
        f = np.full((200, 220, 3), 30, np.uint8); crop = f[RECT[1]:RECT[3], RECT[0]:RECT[2]]; crop[:] = BG
        paint(crop, 20, 20, RING, {"#": MARK, "o": PALE}); paint(crop, 120, 20, DISC, {"#": MARK})
        self.assertEqual(reference_marker(obs(None, "cosmic"), f, REG, (60, 80, 1.0), CFG).marker, (22.5, 22.5))
        self.assertEqual(reference_marker(obs(None, "classic"), f, REG, (60, 80, 1.0), CFG).marker, (122.5, 22.5))

    def test_find_marker_ref_reports_no_reference_without_overlap(self):
        crop = frame(None)[RECT[1]:RECT[3], RECT[0]:RECT[2]]
        self.assertIsNone(find_marker_ref(crop, ART, (500, 0), CFG))


FIX = Path(__file__).parent / "fixtures" / "real" / "marker_reference"
CAT = Path(__file__).resolve().parent.parent / "geometry_catalog" / "source"
GEO = {"104040001": CAT / "101040001" / "104040001", "100040000": CAT / "104040000" / "100040000"}


@unittest.skipUnless((FIX / "labels.json").exists(), "marker reference fixture missing")
class TestRealLabelled(unittest.TestCase):
    """real minimap crops (HHG II sessions 1-2, FSoE) with visually labelled marker centres; the real registration."""

    @classmethod
    def setUpClass(cls):
        with open(FIX / "labels.json", encoding="utf-8") as fh:
            cls.L = json.load(fh)
        cls.regs = {}

    def reg(self, mid):
        if mid not in self.regs:
            self.regs[mid] = RegistrationOffset(str(GEO[mid]) + ".json", str(GEO[mid]) + ".png")
        return self.regs[mid]

    def _obs(self, crop, engine_marker):
        h, w = crop.shape[:2]
        return Observation(frame_id=1, t=0.0, capture=CaptureStatus.OK, minimap=MinimapObs((0, 0, w, h), "auto", marker_style="cosmic"),
                           marker=None if engine_marker is None else tuple(engine_marker))

    def test_labelled_crops(self):
        for name, s in self.L["labels"].items():
            crop = cv2.imread(str(FIX / f"{name}.png")); reg = self.reg(s["map"]); off = reg(crop)
            with self.subTest(sample=name, case=s["case"], off=off):
                self.assertGreaterEqual(off[2], FLOOR_OK)
                o = reference_marker(self._obs(crop, s["engine_marker"]), crop, reg, off, CFG)
                self.assertEqual(o.marker_status, Status.OK, o.marker_detail)
                self.assertLessEqual(dist(o.marker, s["gt"]), 1.0)

    def test_real_crop_with_invalid_or_wrong_registration(self):
        name = "s2_0039.50"; s = self.L["labels"][name]; crop = cv2.imread(str(FIX / f"{name}.png"))
        reg = self.reg(s["map"]); dx, dy, _ = reg(crop); o0 = self._obs(crop, s["engine_marker"])
        self.assertIs(reference_marker(o0, crop, reg, (dx, dy, 0.5), CFG), o0)
        for sh in ((2, 0), (0, 2), (-3, 1)):
            o = reference_marker(o0, crop, reg, (dx + sh[0], dy + sh[1], 1.0), CFG)
            self.assertTrue(o.marker is None or dist(o.marker, s["gt"]) <= 1.0, (sh, o.marker))


@unittest.skipUnless((FIX / "labels.json").exists(), "marker reference fixture missing")
class TestSessionToolEndToEnd(unittest.TestCase):
    """the REAL session tool (dry run, no keyboard) on a recorded HHG II stall frame: the logged marker is the
    reference marker, where the engine alone has no position or a wrong one."""

    def setUp(self):
        # the session tool sets the lab environment for its start gate; restore the whole process environment after
        # every test, also when it fails, so later test modules never run in lab mode (as tests/test_lab_warp.py)
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)

    def test_dry_session_logs_the_reference_marker(self):
        from msbot import capture as C
        from msbot.config import ConfigStore
        from tools import smart_patrol_session as T
        with open(FIX / "labels.json", encoding="utf-8") as fh:
            sf = json.load(fh)["stall_frame"]
        gx, gy = sf["gt_frame"]
        img = cv2.imread(str(FIX / sf["file"])); n = [0]

        def grab():
            n[0] += 1; s0, d0 = C.check_image(img)
            return C.Frame(img, s0, d0, time.monotonic(), n[0], True, "replay")
        store = ConfigStore(T.ROOT / "data_lab"); prof = store.load_profile(store.load_app()["active_profile"])[0]
        rect, det = find_minimap_rect(img, prof.minimap)                      # the rect MinimapLock locks on
        self.assertIsNotNone(rect, det)
        gt = (gx - rect[0], gy - rect[1])
        alone = find_marker(img, rect, prof.minimap, None, "classic")[0]      # the unchanged rule alone (no reference)
        with tempfile.TemporaryDirectory() as tmp:
            rc = T.main(["--map", sf["map"], "--seconds", "4", "--runs-dir", tmp], source=types.SimpleNamespace(grab=grab),
                        confirm=lambda: self.fail("asked for confirmation in a dry run"))
            self.assertEqual(rc, 0)
            d, = Path(tmp).glob("session_*")
            rows = [json.loads(line) for p in d.glob("*.jsonl") for line in p.read_text(encoding="utf-8").splitlines()]
        marks = [r["marker"] for r in rows if r.get("marker") is not None]
        self.assertGreater(len(marks), 3, rows[:3])
        self.assertTrue(all(dist(m, gt) <= 1.0 for m in marks), (marks[:5], gt))
        self.assertTrue(alone is None or dist(alone, gt) > 1.0, alone)          # what the engine alone reports

    def test_ui_dry_run_uses_the_reference_marker(self):
        from msbot import geometry_catalog as GC
        from msbot.smart_patrol import live
        with open(FIX / "labels.json", encoding="utf-8") as fh:
            sf = json.load(fh)["stall_frame"]
        img = cv2.imread(str(FIX / sf["file"])); rect, _ = find_minimap_rect(img, CFG)
        gt = (sf["gt_frame"][0] - rect[0], sf["gt_frame"][1] - rect[1])
        with tempfile.TemporaryDirectory() as tmp:
            d = live.DryRun(GC.Catalog(GC.ROOT), Path(tmp))
            d.stats = dict(ticks=0, states={}, loc={}, ages=[], tick_ms=[], cpu_thread=[], cpu_proc=[], ram=[], latches=[],
                           climbs=0, maps=set(), t0=0.0)
            o = Observation(frame_id=1, t=1.0, capture=CaptureStatus.OK, minimap=MinimapObs(rect, "auto"),
                            minimap_status=Status.OK, marker=None, marker_status=Status.AMBIGUOUS)
            rec = d.tick(types.SimpleNamespace(obs=o, image=img), None, sf["map"], 1.0)
        self.assertIsNotNone(rec["marker"], rec)
        self.assertLessEqual(dist(rec["marker"], gt), 1.0)


if __name__ == "__main__":
    unittest.main()
