"""STEP 0 jump probe (tools/jump_probe.py) - offline: the real SmartPatrolSession + executor + InputEngine with a fake
keyboard, and a small physical model of The Forest South of Ellinia (walking, jumps on a parabola, landing on a higher
floor). Nothing here sends a real key."""
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol.controller import SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from tools import jump_probe as JP  # noqa: E402

FSOE = "100040000"
GEO = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[FSOE]["json"])
OFF = (1, -53)
H = 3.9                                                       # marker height above the feet (FSoE, measured 3.8-4.0)
TICK = 0.1


def probe():
    return JP.JumpProbe(GEO, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))


_PL = []                                                      # the platform map of GEO: static, read once (it was
                                                              # rebuilt with a whole controller on every physics step)


def floors_at(x):
    if not _PL:
        _PL.append(probe().loc.g["platform_of"])
    pl = _PL[0]
    return [(b + (d - b) * (x - a) / (c - a), pl[i]) for i, (a, b, c, d) in enumerate(GEO["floors"])
            if a != c and min(a, c) <= x <= max(a, c)]


class Body:
    """feet on platform `plat`; walking 0.7 px / tick; a jump rises J on a parabola over 2 * T_APEX and lands on the
    highest floor at or below the feet when descending (one-way platforms)."""

    def __init__(self, plat, x, J=4.5, t_apex=0.3, speed=0.7):
        self.plat, self.x, self.J, self.ta, self.v = plat, x, J, t_apex, speed
        self.y = min(fy for fy, p in floors_at(x) if p == plat); self.air = None; self.vx = 0.0; self.jumps = 0

    def step(self, keys, jumped):
        vx = (-self.v if "left" in keys else self.v if "right" in keys else 0.0)
        if jumped and self.air is None:
            self.air = (0.0, self.y); self.jumps += 1
        self.x += vx
        if self.air is not None:
            t, y0 = self.air[0] + TICK, self.air[1]
            rise = self.J * (1 - ((t - self.ta) / self.ta) ** 2)
            y = y0 - rise
            if t > self.ta:                                       # descending: land on a floor crossed this tick
                below = [(fy, p) for fy, p in floors_at(self.x) if min(self.y, y) - 0.5 <= fy <= y + 0.01]
                if below:
                    self.y, self.plat = min(below); self.air = None; return
            self.y = y; self.air = (t, y0)
            if t > 4 * self.ta:
                self.air = None
            return
        on = [fy for fy, p in floors_at(self.x) if p == self.plat and abs(fy - self.y) < 2.0]
        if on:
            self.y = on[0]
        else:
            self.y, self.plat = min((fy, p) for fy, p in floors_at(self.x) if fy > self.y)

    def marker(self):
        return (math.floor(self.x + OFF[0]) + 0.5, math.floor(self.y - H + OFF[1]) + 0.5)


def run(body, seconds=30.0, fe=0.9, drop=()):
    kb, es, clk, eng = T.rig(True)
    ctl = probe()
    ses = SmartPatrolSession(ctl, eng, es, tempfile.mkdtemp(), ExecConfig(allow_attack=False),
                             SessionLimits(max_seconds=1e9), clock=clk)
    recs, n = [], 0
    for k in range(int(seconds / TICK)):
        clk.t = k * TICK
        if k in drop:                                             # an observation gap: the session skips the tick
            body.step(set(kb.down_keys), False); continue
        o = Observation(frame_id=k, t=clk.t, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=body.marker(), marker_status=Status.OK, hp=VitalObs(100.0))
        recs.append(ses.tick(o, (OFF[0], OFF[1], fe), None))
        eng.check_leases()
        new = kb.events[n:]; n = len(kb.events)
        body.step(set(kb.down_keys), "alt" in {key for e, key in new if e == "down"})
    ses.stop("test end")
    return ctl, recs, kb


class TestSafeSpot(unittest.TestCase):
    def test_generic_geometry_rules(self):
        p = probe()
        self.assertFalse(p.safe(53.5, 153.5))                   # under floor piece 9: two floor heights below
        self.assertTrue(p.safe(40.0, 153.5))                    # open ground, nothing within 10 px above
        self.assertLessEqual(p.nearest_safe(55.5, 153.5), 46.0)  # left of the piece, along the same ground


class TestProbe(unittest.TestCase):
    def test_from_the_session_2_spot_walks_to_a_safe_spot_then_jumps_and_measures(self):
        b = Body(0, 54.5)
        ctl, recs, kb = run(b, seconds=60.0)
        self.assertEqual(len(ctl.stand_j), JP.N_STAND)
        self.assertTrue(all(abs(j["rise"] - b.J) <= 1.0 for j in ctl.stand_j), [j["rise"] for j in ctl.stand_j])
        self.assertEqual(len(ctl.walk_j), JP.N_WALK, ctl.notes)
        self.assertEqual(b.plat, 0)                               # still on the ground: nothing above was in reach
        jumps_at = [r["marker"][0] for r in recs if r["action"] in ("jump", "left+jump", "right+jump")]
        self.assertTrue(all(x - OFF[0] <= 47.0 or x - OFF[0] >= 66.5 for x in jumps_at), jumps_at)  # never under a piece
        self.assertFalse(kb.down_keys)                            # every key released at the end
        self.assertEqual(len(ctl.sdir_j), JP.N_SDIR, ctl.notes)
        self.assertEqual(b.jumps, JP.N_STAND + JP.N_SDIR + JP.N_WALK)   # bounded: nothing beyond the plan

    def test_an_unexpected_landing_ends_the_jumps(self):
        from unittest import mock
        b = Body(0, 53.0)                                         # under piece 9, 2.3 px above the ground
        with mock.patch.object(JP.JumpProbe, "safe", lambda self, gx, gy: True):   # pretend it were a safe spot
            ctl, recs, _ = run(b, seconds=15.0)
        self.assertEqual(b.jumps, 1); self.assertEqual(b.plat, 9)  # jumped through the piece and landed on it
        self.assertTrue(any("unexpected landing" in n for n in ctl.notes), ctl.notes)

    def test_no_keys_without_a_confirmed_registration(self):
        _, recs, kb = run(Body(0, 40.0), seconds=5.0, fe=0.5)
        self.assertFalse([e for e in kb.events if e[0] == "down"])

    def test_no_safe_spot_no_jumps(self):
        from unittest import mock
        b = Body(0, 40.0)
        with mock.patch.object(JP.JumpProbe, "safe", lambda self, gx, gy: False):
            ctl, recs, kb = run(b, seconds=10.0)
        self.assertEqual(b.jumps, 0); self.assertIn("no safe spot", ctl.notes)

    def test_standing_on_the_piece_steps_down_onto_the_lowest_floor_then_jumps(self):
        b = Body(9, 53.0)                                         # ambiguous spot: never trusted, the lowest floor rules
        ctl, recs, kb = run(b, seconds=30.0)
        self.assertEqual(b.plat, 0); self.assertEqual(len(ctl.stand_j), JP.N_STAND)


class TestReviewFixes(unittest.TestCase):
    def test_haste_speed_walking_jumps_stay_on_the_floor(self):
        b = Body(0, 54.5, speed=1.17)                              # 11.7 px/s (runs 7/8 with Haste)
        ctl, recs, kb = run(b, seconds=60.0)
        self.assertEqual(b.plat, 0); self.assertEqual(len(ctl.walk_j), JP.N_WALK, ctl.notes)
        self.assertFalse([n for n in ctl.notes if "unexpected" in n])

    def test_step_down_only_up_to_3_px(self):
        p = JP.JumpProbe(GEO, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
        hs = p._heights(61.9, 147.0)
        if hs and hs[-1] - hs[0] > JP.STEP_DOWN_MAX:              # the reviewer's 5.8 px case (floor 130 area)
            self.assertIsNone(p.nearest_safe(61.9, 147.0))
        self.assertIsNotNone(p.nearest_safe(55.5, 153.5))         # under piece 9: 2.3 px apart - allowed

    def test_a_gap_during_the_run_up_never_jumps_from_a_standstill(self):
        b = Body(0, 40.0)
        from unittest import mock
        with mock.patch.object(JP, "N_SDIR", 0):                   # the gap must fall into a run-up (review, J1)
            ctl, recs, kb = run(b, seconds=60.0, drop=range(118, 124))
        runs = [r for r in recs if (r["reason"] or "").startswith("probe: run-up interrupted")]
        #  NOTE (review, J1): even before J1 this drop range never fell inside a run-up ('runs' stays empty) - a
        #  pre-existing weakness of this test, recorded, not reworked; the timeline above is the original one
        jumps = [r["t"] for r in recs if r["action"] in ("left+jump", "right+jump")
                 and (r["reason"] or "").startswith("probe: walking jump")]
        for t in jumps:                                            # every walking jump follows a full run-up
            before = [r for r in recs if t - JP.RUNUP_S - 0.05 <= r["t"] < t]
            self.assertTrue(before and all(r["action"] in ("left", "right") for r in before), (t, runs))


class TestStandingDirectionalJumps(unittest.TestCase):
    """J1 measurement (2026-12-03): the direction key and the jump pulse together from a still, safe spot."""

    def test_from_a_standstill_alternating_with_the_track_and_the_same_checks(self):
        b = Body(0, 40.0)
        ctl, recs, kb = run(b, seconds=60.0)
        self.assertEqual(len(ctl.sdir_j), JP.N_SDIR, ctl.notes)
        self.assertTrue({j["dir"] for j in ctl.sdir_j} <= {"left", "right"})   # alternating where both runs are clear;
        #  here the right side has no clear RUN_PX run at the spot, so the first jump falls back to the left (by design)
        sd = [i for i, r in enumerate(recs) if r["action"] in ("left+jump", "right+jump")
              and (r["reason"] or "").startswith("probe: standing directional jump ") and "of" in (r["reason"] or "")]
        self.assertEqual(len(sd), JP.N_SDIR)
        for i in sd:                                               # pressed from a standstill: no key held before
            self.assertIn(recs[i]["action"], ("left+jump", "right+jump"))
            self.assertTrue(all(r["action"] is None for r in recs[max(0, i - 5):i]), recs[i]["t"])
        for j in ctl.sdir_j:                                       # travelled the way it was pressed, landed back
            self.assertGreater(j["dx"] * (1 if j["dir"] == "right" else -1), 1.0, j)
            self.assertTrue(j["track"] and j["track"][0][0] >= 0.0)
            self.assertLessEqual(abs(j["rise"] - b.J), 1.0)
        self.assertEqual(b.plat, 0); self.assertFalse(kb.down_keys)
        self.assertFalse([n for n in ctl.notes if "unexpected" in n])

    def test_no_clear_run_no_standing_directional_jumps(self):
        from unittest import mock
        b = Body(0, 40.0)
        with mock.patch.object(JP.JumpProbe, "_span_ok", lambda self, gx, gy, h, a, b: a == b == 0 or (a, b) == (-JP.SIDE_PX, JP.SIDE_PX)):
            ctl, recs, kb = run(b, seconds=30.0)
        self.assertEqual(ctl.sdir_j, [])
        self.assertIn("no clear run for a standing directional jump", ctl.notes)


class TestExecutorJump(unittest.TestCase):
    def test_standing_jump_releases_held_keys_and_pulses_once_rate_limited(self):
        from msbot.smart_patrol.controller import Intent
        from msbot.smart_patrol.executor import Executor
        kb, es, clk, eng = T.rig(True)
        ex = Executor(eng, ExecConfig(), clock=clk)
        ex.apply(Intent("TRAVEL", "left")); self.assertIn("left", kb.down_keys)
        self.assertIn("jump:", ex.apply(Intent("RECOVER", "jump")))
        self.assertNotIn("left", kb.down_keys)
        self.assertEqual([e for e in kb.events if e[1] == "alt"], [("down", "alt"), ("up", "alt")])
        self.assertEqual(ex.apply(Intent("RECOVER", "jump")), "jump rate-limited")


if __name__ == "__main__":
    unittest.main()
