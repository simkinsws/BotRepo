"""Real knock-back on Ant Tunnel I (live DRY session 2026-11-30, no key sent; operator-confirmed: knocked off the left
edge of platform 3 by a monster, landed on platform 2, then climbed back by hand). The session log holds the
localizer's result per frame (no registration offset), so the logged positions are fed to the real Controller with the
Localizer stubbed. Checks: Stage 2 validation latches on the unexpected landing (safety stop, as live); recovery mode
re-plans from the platform it landed on instead of stopping (final POC requirement)."""
import json
import unittest
from pathlib import Path

from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot import geometry_catalog as GC
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Loc

LOG = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\dry_session_20261130-084846_knockback\session.jsonl")


def rows():
    out = [json.loads(l) for l in LOG.read_text(encoding="utf8").splitlines() if l.startswith('{"t"')]
    return [r for r in out if r["loc"] is not None and r["marker"] is not None]


def replay(cfg, start_t=76.0):
    ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["105050000"]["json"]), FarmConfig(), cfg)
    out = []
    for r in rows():
        if r["t"] < start_t:
            continue
        s, p, x, rope, h, why = r["loc"]
        loc = Loc(s, platform=p, x=x, rope=rope, reason=why, offset=(1, 0), height=h)
        ctl.loc.locate = lambda *a, _l=loc, **k: _l
        o = Observation(frame_id=0, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))
        it = ctl.tick(o, (1, 0, 0.9), None, r["t"])
        out.append((r["t"], it))
        if it.state == "LATCHED":
            break
    return ctl, out


@unittest.skipUnless(LOG.exists(), "recorded Ant Tunnel I knock-back not available")
class TestRecordedKnockBackAntTunnel(unittest.TestCase):
    def test_validation_latches_on_the_landing(self):
        ctl, out = replay(SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=True))
        t, it = out[-1]
        self.assertEqual(it.state, "LATCHED"); self.assertIn("platform 3 -> 2", it.reason)
        self.assertTrue(88.2 <= t <= 90.0, t)

    def test_recovery_replans_from_the_lower_platform(self):
        ctl, out = replay(SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True))
        disp = [(t, it) for t, it in out if it.recovered == "displaced"]
        self.assertTrue(disp)
        t, it = disp[0]
        self.assertEqual(it.platform, 2); self.assertTrue(88.2 <= t <= 90.0, t)
        self.assertIsNone(ctl.latched)
        self.assertFalse([it for _, it in out if it.state == "LATCHED"])


if __name__ == "__main__":
    unittest.main()
