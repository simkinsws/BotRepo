"""Recorded monster knock-back on Mushroom Garden (read-only top-entry run 20261129_222229, frames 160-235): the
character is hit off the top platform's edge, falls to the ground, climbs rope 0 back and is knocked off again.
Replayed offline through the real Localizer / Controller (observations as logged; no images, no input).
Checks: localisation never reports a wrong platform during a fall; Stage 2 validation latches on the unexpected
landing (safety stop, not a functional pass); recovery mode re-plans from the platform it actually landed on."""
import json
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig

RUN = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\top_entry_20261129_222229_131227")
FALLS = ((166, 175), (220, 228))           # first frame of the hit .. first frame confirmed on the ground (labelled)


def rows():
    return [json.loads(l) for l in (RUN / "observations.jsonl").read_text(encoding="utf8").splitlines()]


def obs(r):
    pl = PlayerObs(r["player_x"], r["feet_y"], (0, 0, 0, 0), 1.0, "left") if r["player_x"] is not None else None
    return Observation(frame_id=r["frame"], t=r["elapsed"], capture=CaptureStatus.OK, foreground=True, player=pl,
                       player_status=Status.OK if pl else Status.NOT_FOUND,
                       marker=tuple(r["marker"]) if r["marker"] else None,
                       marker_status=Status.OK if r["marker"] else Status.NOT_FOUND, hp=VitalObs(100.0))


def replay(cfg):
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["104030001"]["json"])
    c = Controller(geo, FarmConfig(), cfg); events = []
    for r in rows():
        it = c.tick(obs(r), tuple(r["registration"]) if r["registration"] else None, None, r["elapsed"])
        events.append((r["frame"], it))
        if it.state == "LATCHED":
            break
    return c, events


@unittest.skipUnless((RUN / "observations.jsonl").exists(), "recorded knock-back run not available")
class TestRecordedKnockBack(unittest.TestCase):
    def test_localisation_never_reports_a_wrong_platform_while_falling(self):
        R = {r["frame"]: r for r in rows()}
        for a, b in FALLS:
            seen = [(R[f]["status"], R[f]["platform"]) for f in range(a + 1, b) if f in R]
            self.assertTrue(all(s != "PLATFORM" or p == 0 for s, p in seen), seen)       # never platform 1 mid-fall
            self.assertEqual((R[b]["status"], R[b]["platform"]), ("PLATFORM", 0))

    def test_stage2_validation_latches_on_the_unexpected_landing(self):
        c, ev = replay(SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))
        frame, it = ev[-1]
        self.assertEqual(it.state, "LATCHED"); self.assertIn("platform 1 -> 0", it.reason)
        self.assertTrue(FALLS[0][0] <= frame <= FALLS[0][1] + 5, frame)

    def test_recovery_replans_from_the_platform_it_landed_on(self):
        c, ev = replay(SmartPatrolConfig(enabled=True, movement_only=True))
        disp = [(f, it) for f, it in ev if it.recovered == "displaced"]
        self.assertTrue(disp)
        f, it = disp[0]
        self.assertEqual(it.platform, 0); self.assertTrue(FALLS[0][0] <= f <= FALLS[0][1] + 5, f)
        self.assertIsNone(c.latched)


if __name__ == "__main__":
    unittest.main()
