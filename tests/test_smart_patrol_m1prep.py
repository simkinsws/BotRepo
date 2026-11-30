"""M1-prep (D63-D65): natural up entry with concurrent keys, stacked-rope ambiguity, test vs product session limits.

Real evidence used: the O1 watch-only recording of Ant Tunnel I rope 5 (2026-11-30 105044). The mock is the existing
tests/smart_patrol_sim (compound keys: the walked path is checked for the grab; single actions unchanged)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402

O1 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\movement_105050000_20261130_105044")
CLIMBS = ((369, 380), (438, 448), (468, 479))       # the three recorded rope-5 climbs, platform 3 -> 4


def replay_climb(a, b, strict, rope_override=None):
    rows = {r["frame"]: r for r in map(json.loads, (O1 / "observations.jsonl").read_text(encoding="utf8").splitlines())}
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["105050000"]["json"])
    ctl = Controller(geo, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=strict))
    r5 = ctl.world.links[5]
    ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.6] * 30)
    out = []
    for f in range(a, b + 1):
        r = rows[f]
        if f == a:
            ctl.mode, ctl.mode_t, ctl.leg = "CLIMB", r["elapsed"], Leg(5, r5["x"], "up", 3, 4, "jump_up")
        rope = rope_override if (rope_override and r["status"] == "ROPE" and r.get("rope") == 3) else r.get("rope")
        off = tuple(r["registration"][:2])
        loc = Loc(r["status"], platform=r.get("platform"), x=r.get("loc_x"), rope=rope, y=r.get("loc_y"),
                  verified_link=True if r["status"] == "ROPE" else None, reason=r.get("reason") or "", offset=off, height=r.get("height"))
        ctl.loc.locate = lambda *aa, _l=loc, **kk: _l
        o = Observation(frame_id=f, t=r["elapsed"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(r["player_x"], r["feet_y"], tuple(r["player_box"]), 1.0, "left"), player_status=Status.OK,
                        marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))
        it = ctl.tick(o, (off[0], off[1], 0.9), None, r["elapsed"])
        out.append((f, r["status"], it))
        if it.state == "LATCHED" or it.accepted_level_change:
            break
    return out


@unittest.skipUnless((O1 / "observations.jsonl").exists(), "O1 recording not available")
class TestStackedRopeOnRealClimbs(unittest.TestCase):
    """every recorded rope-5 climb reads ROPE 3 (stacked above, starting on platform 4) just before platform 4; before
    M1-prep each of them latched 'on rope 3 instead of rope 5'."""

    def test_the_climb_is_accepted_only_on_the_confirmed_platform(self):
        for a, b in CLIMBS:
            for strict in (True, False):
                out = replay_climb(a, b, strict)
                f, status, it = out[-1]
                self.assertEqual(it.accepted_level_change, (3, 4), (a, strict, it.reason))
                self.assertEqual(status, "PLATFORM", (a, strict))                 # never on an ambiguous rope frame
                self.assertFalse([x for x in out if x[2].state == "LATCHED"])

    def test_an_unrelated_rope_still_latches(self):
        for a, b in CLIMBS:
            f, status, it = replay_climb(a, b, True, rope_override=1)[-1]
            self.assertEqual(it.state, "LATCHED"); self.assertIn("on rope 1 instead of rope 5", it.reason)


class TestNaturalUpEntry(unittest.TestCase):
    def run_m(self, start, seconds=60, bias=0, strict=False):
        g = S.SimGame("105050000", 1, start=start, quantize=True, grab_px=0.15)
        if bias:
            o0 = g.observe
            g.observe = lambda: (lambda o, off, mv: (o, (off[0] + bias, off[1], off[2]), mv))(*o0())
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=strict)
        return T.run_keys("105050000", 1, seconds, cfg, game=g)

    def up_legs(self, recs):
        return [r for r in recs if r["leg"] is not None and r["leg"][1] == "up"]

    def test_jump_rope_is_climbed_while_walking_without_taps(self):
        for bias in (0, 1):
            g, ctl, ses, kb, eng, recs = self.run_m((3, 112.0), bias=bias)
            ups = [r for r in recs if r["level_change"] == (3, 4)]
            self.assertTrue(ups, bias)
            self.assertFalse([r for r in ups if r["game_platform"] != 4])
            self.assertFalse([r for r in self.up_legs(recs) if (r["action"] or "").startswith("tap_")], bias)
            self.assertTrue([r for r in recs if (r["action"] or "").endswith("+up+jump")], bias)
            self.assertFalse(g.violations); self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]])

    def test_up_only_rope_is_grabbed_while_walking(self):
        g, ctl, ses, kb, eng, recs = self.run_m((0, 40.0))
        self.assertTrue([r for r in recs if r["level_change"] == (0, 1) and r["game_platform"] == 1])
        self.assertFalse([r for r in self.up_legs(recs) if (r["action"] or "").startswith("tap_")])

    def test_down_entries_keep_the_stationary_path(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15)
        g, ctl, ses, kb, eng, recs = T.run_keys("104030001", 1, 60, SmartPatrolConfig(enabled=True, movement_only=True), game=g)
        down = [r for r in recs if r["leg"] is not None and r["leg"][1] == "down"]
        self.assertTrue(down)
        self.assertFalse([r for r in down if "+" in (r["action"] or "")])                # no compound keys
        self.assertTrue([r for r in recs if r["level_change"] == (1, 0) and r["game_platform"] == 0])


class TestSessionLimits(unittest.TestCase):
    """the session-wide climb cap is a SUPERVISED TEST-session limit; product behaviour (None) relies on the other
    guards (per-rope cooldown, climb timeouts, no-movement / no-progress watchdogs, HP, E-stop)."""

    def test_supervised_default_keeps_the_cap(self):
        self.assertEqual(SessionLimits().max_climb_attempts, 10)

    def test_product_limits_have_no_cap_and_keep_the_other_guards(self):
        lim = SessionLimits(max_seconds=1e9, max_climb_attempts=None)
        g, ctl, ses, kb, eng, recs = T.run_keys("105050300", 1, 300, SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True),
                                                limits=lim)
        self.assertFalse(ses.early and "climb attempt limit" in ses.early)
        self.assertGreater(sum(1 for r in recs if r["level_change"]), 10)                 # beyond the test cap
        self.assertFalse([r for r in recs if r["level_change"] and r["game_platform"] != r["level_change"][1]])
        self.assertEqual(lim.no_progress_s, 120.0); self.assertEqual(lim.no_move_s, 3.0)


if __name__ == "__main__":
    unittest.main()
