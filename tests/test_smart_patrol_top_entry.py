"""Recorded Mushroom Garden top entrances (read-only runs, private Cosmic client, operator-driven, monsters present).
The current rope_screen.entry_hit (top entry: top_entry_hit) is re-run on the saved stills with the logged player, marker and
registration, and compared with the visible shaft read from the pixels (visual references in each run's
top_entry_analysis.json / visual_reference.json). 
History: before the top-entry correction run 2 gave 1 correct / 4 false positives (cliff texture; the coarse centre
inherits the ~2 minimap px registration x ambiguity and the real shaft fell outside the +-24 px window). After it
(rope_screen.top_entry_hit): 4 correct / 0 false positives / 1 miss (frame 225: coarse error ~46 px > the +-40 px
range - a safe miss, kept as an expected failure rather than widened to fit one frame).
v016 N-b (2026-12-11, one climbable rule): the down entry uses the general 24-row run; every shaft reading is unchanged,
and a frame without the shaft in its window can now return a scenery HINT (frame 225: 265.5; the scenery 80 px beside
the rope). A hint only chooses the first press; it never gates an entry or counts as a traversal (controller)."""
import cv2
import json
import types
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph
from msbot.smart_patrol.navigator import Leg
from msbot.smart_patrol.rope_screen import entry_hit
from msbot.smart_patrol.world import World

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
RUN1, RUN2 = OUT / "top_entry_20261129_222229_131227", OUT / "top_entry_20261129_231440_133349"
SHAFT_X = 236.0          # visible rope 0 column in both runs (run 1: Codex, blind; run 2: Claude, ruler crops)


def hit_at(run, frame, shift=0.0):
    rows = {r["frame"]: r for r in map(json.loads, (run / "observations.jsonl").read_text(encoding="utf8").splitlines())}
    r = rows[frame]
    e = GC.Catalog(GC.ROOT).maps["104030001"]; rope = World(geograph.load(GC.ROOT / e["json"])).links[0]
    leg = Leg(0, rope["x"], "down", rope["top_platform"], rope["bottom_platform"], "down")
    obs = types.SimpleNamespace(player=types.SimpleNamespace(x=r["player_x"] + shift, feet_y=r["feet_y"], box=(0, 0, 0, 0)),
                                marker=tuple(r["marker"]))
    h = entry_hit(cv2.imread(str(run / f"frame_{frame:04d}.png")), obs, tuple(r["registration"]), leg,
                  FarmConfig().screen_px_per_minimap_px)
    return None if h is None else h.x


@unittest.skipUnless(RUN1.exists() and RUN2.exists(), "recorded top-entry runs not available")
class TestRecordedTopEntry(unittest.TestCase):
    def test_run1_detector_on_the_visible_shaft(self):
        for frame in (118, 142):                                    # 118 eligible sample, 142 diagnostic only
            self.assertLessEqual(abs(hit_at(RUN1, frame) - SHAFT_X), 1.5, frame)

    def test_run2_shaft_readings(self):
        """every eligible still with the shaft inside the window reads the visible shaft (as before v016 N-b); frame 225
        (the shaft ~46 px from the coarse centre, outside the window) reads a scenery hint at most."""
        hits = {f: hit_at(RUN2, f) for f in (119, 153, 181, 254)}
        self.assertFalse({f: h for f, h in hits.items() if h is None or abs(h - SHAFT_X) > 4.0})

    @unittest.expectedFailure
    def test_run2_every_eligible_still_detected_OPEN(self):
        """frame 225 is missed (coarse error ~46 px beyond the +-40 px range). Remove expectedFailure once covered."""
        for frame in (119, 153, 181, 225, 254):
            h = hit_at(RUN2, frame)
            self.assertTrue(h is not None and abs(h - SHAFT_X) <= 4.0, (frame, h))

    def test_scenery_never_moves_a_shaft_reading(self):
        """v016 N-b acceptance 1: wherever the removed down-only rule (a pair continuous over half the band) read the
        shaft, the one climbable rule reads the same column (cliff scenery 80 px beside it may now give a hint)."""
        from msbot.smart_patrol import rope_screen as RS
        n = 0
        for run in (RUN1, RUN2):
            rows = {r["frame"]: r for r in map(json.loads, (run / "observations.jsonl").read_text(encoding="utf8")
                                               .splitlines())}
            for f in sorted(rows):
                p = run / f"frame_{f:04d}.png"
                r = rows[f]
                if not p.exists() or not r.get("marker") or not r.get("registration") or r.get("player_x") is None:
                    continue
                img = cv2.imread(str(p))
                e = GC.Catalog(GC.ROOT).maps["104030001"]; x = World(geograph.load(GC.ROOT / e["json"])).links[0]["x"]
                c = r["player_x"] + (x + r["registration"][0] - r["marker"][0]) * 16.0
                a, b = r["feet_y"] + RS.TOP_ROWS[0], r["feet_y"] + RS.TOP_ROWS[1]
                old = RS.detect(img, c, [(a, b)], half_window=40.0, min_run=max(RS.MIN_RUN, int(0.5 * int(
                    min(img.shape[0], b) - max(0, a)))))
                if old is not None:
                    n += 1
                    self.assertEqual(hit_at(run, f), old.x, (run.name, f))
        self.assertGreaterEqual(n, 20)


if __name__ == "__main__":
    unittest.main()
