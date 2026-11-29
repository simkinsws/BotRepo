"""Recorded Mushroom Garden top entrances (read-only runs, private Cosmic client, operator-driven, monsters present).
The existing rope_screen.entry_hit is re-run unchanged on the saved stills with the logged player, marker and
registration, and compared with the visible shaft read from the pixels (visual references in each run's
top_entry_analysis.json / visual_reference.json). Run 1 passes today. Run 2 documents an OPEN defect (expectedFailure):
the coarse centre inherits Mushroom Garden's ~2 minimap px registration x ambiguity (~30 screen px), the real shaft
falls outside the +-24 px window and cliff-texture edges are returned instead."""
import json
import types
import unittest
from pathlib import Path

import cv2

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph
from msbot.smart_patrol.navigator import Leg
from msbot.smart_patrol.rope_screen import entry_hit
from msbot.smart_patrol.world import World

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
RUN1, RUN2 = OUT / "top_entry_20261129_222229_131227", OUT / "top_entry_20261129_231440_133349"
SHAFT_X = 236.0          # visible rope 0 column in both runs (run 1: Codex, blind; run 2: Claude, ruler crops)


def hit_at(run, frame):
    rows = {r["frame"]: r for r in map(json.loads, (run / "observations.jsonl").read_text(encoding="utf8").splitlines())}
    r = rows[frame]
    e = GC.Catalog(GC.ROOT).maps["104030001"]; rope = World(geograph.load(GC.ROOT / e["json"])).links[0]
    leg = Leg(0, rope["x"], "down", rope["top_platform"], rope["bottom_platform"], "down")
    obs = types.SimpleNamespace(player=types.SimpleNamespace(x=r["player_x"], feet_y=r["feet_y"], box=(0, 0, 0, 0)),
                                marker=tuple(r["marker"]))
    h = entry_hit(cv2.imread(str(run / f"frame_{frame:04d}.png")), obs, tuple(r["registration"]), leg,
                  FarmConfig().screen_px_per_minimap_px)
    return None if h is None else h.x


@unittest.skipUnless(RUN1.exists() and RUN2.exists(), "recorded top-entry runs not available")
class TestRecordedTopEntry(unittest.TestCase):
    def test_run1_detector_on_the_visible_shaft(self):
        for frame in (118, 142):                                    # 118 eligible sample, 142 diagnostic only
            self.assertLessEqual(abs(hit_at(RUN1, frame) - SHAFT_X), 1.5, frame)

    @unittest.expectedFailure
    def test_run2_detector_on_the_visible_shaft_OPEN_DEFECT(self):
        """1 of 5 eligible stills today; see the module docstring. Remove expectedFailure once fixed."""
        for frame in (119, 153, 181, 225, 254):
            h = hit_at(RUN2, frame)
            self.assertTrue(h is not None and abs(h - SHAFT_X) <= 4.0, (frame, h))


if __name__ == "__main__":
    unittest.main()
