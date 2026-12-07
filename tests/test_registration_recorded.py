"""Map registration (smart_patrol.localize.RegistrationOffset) on the recorded real Cosmic minimaps (read-only runs:
Mushroom Garden 1-2, Ant Tunnel I static + scrolling, The Forest South of Ellinia). Independent references, not the
registration itself (poc_readiness/REGISTRATION_ASSESSMENT.md):
  - climb anchors: while the marker climbs a rope its x is that rope's minimap x -> true dx = marker x - rope x
    (Mushroom Garden -0.4, Ant Tunnel I +0.3, Forest South of Ellinia -0.4; +-0.5 marker quantization);
  - The Forest South of Ellinia: the minimap window shows the lower part of the map; the dataset floors lie on the live
    platforms at dy -53 (overlay inspected: registration_visual/FSoE_overlay_wide_1_-53.png).
Before the correction: dx 2 everywhere (+1.7..+2.4 px), Forest South of Ellinia never confirmed (dy outside the fixed
range), a full 0.6-0.7 s search on every scroll step. A remaining ~1 px marker / art convention offset is documented."""
import json
import unittest
from pathlib import Path

import cv2

from msbot import geometry_catalog as GC
from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
STILLS = OUT / "registration_stills.json"
RUNS = {"mg1": ("top_entry_20261129_222229_131227", "104030001", -0.4),
        "at1": ("movement_105050000_20261130_002510", "105050000", 0.3),
        "at1_scroll": ("movement_105050000_20261130_003006", "105050000", None),
        "fsoe": ("movement_100040000_20261130_003507", "100040000", -0.4)}


def crops(run, n):
    S = [s for s in json.loads(STILLS.read_text()) if s["run"] == run and s.get("minimap")][:n]
    for s in S:
        img = cv2.imread(str(OUT / run / s["still"])); x1, y1, x2, y2 = s["minimap"]
        yield s, img[y1:y2, x1:x2]


def provider(mid):
    e = GC.Catalog(GC.ROOT).maps[mid]
    return RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])


def development_maps():
    """the catalog maps placed by hand for development (not bulk-imported by msbot.map_import, 2026-12-06): the
    wrong-map evidence below was established on them; the imported maps' wrong-map rejection is not measured here (a
    full search per map and frame: hours over the whole catalog)."""
    from msbot.map_import import IMPORT_DIR
    return [m for m, e in GC.Catalog(GC.ROOT).maps.items() if not e["json"].startswith(f"source/{IMPORT_DIR}/")]


@unittest.skipUnless(STILLS.exists(), "recorded registration stills not available")
class TestRecordedRegistration(unittest.TestCase):
    def test_x_is_within_one_and_a_half_px_of_the_climb_anchor(self):
        for key in ("mg1", "at1", "fsoe"):
            run, mid, true_dx = RUNS[key]; reg = provider(mid)
            out = [reg(c) for _, c in crops(run, 20)]
            ok = [o for o in out if o[2] >= FLOOR_OK]
            self.assertTrue(ok, key)
            for dx, dy, fe in ok:
                self.assertLessEqual(abs(dx - true_dx), 1.5, (key, dx))          # was 1.7-2.4 (dx 2)

    def test_scrolled_window_is_confirmed_at_the_inspected_offset(self):
        run, mid, _ = RUNS["fsoe"]; reg = provider(mid)
        out = [reg(c) for _, c in crops(run, 20)]
        ok = [o for o in out if o[2] >= FLOOR_OK]
        self.assertGreaterEqual(len(ok), 10)                                       # was 0 of 20
        self.assertTrue(all(abs(dy - (-53)) <= 1 for _, dy, _ in ok), ok)

    def test_vertical_offset_unchanged_on_static_views(self):
        """one constant dy on a static view. The logged values came from the floor-on-edge registration, which favours the
        row below the walking surface (REGISTRATION_METRIC_FINDINGS.md): the colour-art peak keeps Ant Tunnel I's dy and is
        one row higher on Mushroom Garden (48/48 stills) - at most one row from the old value, never a different alignment."""
        for key in ("mg1", "at1"):
            run, mid, _ = RUNS[key]; reg = provider(mid); dys = set()
            for s, c in crops(run, 15):
                dx, dy, fe = reg(c)
                if fe >= FLOOR_OK and s.get("logged_reg"):
                    dys.add(dy)
                    self.assertLessEqual(abs(dy - s["logged_reg"][1]), 1, (key, s["frame"]))
            self.assertEqual(len(dys), 1, (key, dys))

    def test_scrolling_is_tracked_without_full_searches(self):
        run, mid, _ = RUNS["at1_scroll"]; reg = provider(mid)
        out = [reg(c) for _, c in crops(run, 25)]
        self.assertTrue(all(o[2] >= FLOOR_OK for o in out[1:]))
        self.assertLessEqual(reg.registrations, 2)                                 # was a full search per scroll step

    def test_wrong_maps_are_never_confirmed(self):
        """every other development catalog map (2026-12-04: all of them, since a failed full search now also checks the
        other coarse regions - REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md; 2026-12-06: the bulk-imported maps excluded)."""
        for key, (run, mid, _) in RUNS.items():
            sample = [c for _, c in crops(run, 40)][5::12]
            for other in development_maps():
                if other == mid:
                    continue
                for c in sample:
                    self.assertLess(provider(other)(c)[2], FLOOR_OK, (key, other))


GROUND = OUT / "movement_100040000_20261130_210127"     # read-only FSoE ground walk x 6 -> 163.5 (no input sent)


@unittest.skipUnless((GROUND / "observations.jsonl").exists(), "FSoE ground recording not available")
class TestForestGround(unittest.TestCase):
    """M3-G runs 4 / 5 froze at ground x 155-165: the floor-on-edge share confirmed a 1-row-wrong dy -52 on the way and then
    rejected the correct -53 where the game scene behind the translucent minimap is busy (0/28 frames). The colour-art
    peak confirms one constant offset along the whole recorded ground (REGISTRATION_METRIC_FINDINGS.md)."""

    def test_the_whole_ground_is_confirmed_at_one_offset_including_the_freeze_spot(self):
        reg = provider("100040000"); out = []
        for r in map(json.loads, (GROUND / "observations.jsonl").read_text(encoding="utf8").splitlines()):
            if r.get("still") and r.get("marker") and (GROUND / r["still"]).exists():
                out.append((r["marker"], reg(cv2.imread(str(GROUND / r["still"]))[71:185, 5:223])))
        self.assertGreaterEqual(len(out), 60)
        self.assertTrue([m for m, _ in out if m[0] >= 160])                        # the freeze spot is covered
        self.assertTrue(all(o[2] >= FLOOR_OK for _, o in out), [(m, o) for m, o in out if o[2] < FLOOR_OK][:3])
        self.assertEqual({o[:2] for _, o in out}, {(1, -53)})


if __name__ == "__main__":
    unittest.main()
