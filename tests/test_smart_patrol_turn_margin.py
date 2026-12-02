"""Speed-aware patrol turn margin (D72, user-approved 2026-11-30; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/PLATFORM_END_OVERSHOOT.md).

Real evidence: run 7 (operator-chosen start, The Forest South of Ellinia, the operator's Haste buff active) walked
11.1-11.7 minimap px/s (every earlier session 7-9 px/s). The patrol turned a FIXED 3 px (edge_lookahead_px) before a
platform end; after the turn decision the character kept moving 2-3 px (0-1 px at normal speed) and 4 of 6 upper-platform
turns ran over the open end. Rule (Controller._track_speed / _planner_cfg): the margin is max(edge_lookahead_px, measured
walking speed x turn_stop_s). The speed comes from VALID walking frames only; nothing is assumed about class, buff or map.
Replays check decisions; the physical result needs a supervised run with Haste."""
import unittest
from dataclasses import replace

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Loc
from tests.test_smart_patrol_edge_recovery import OUT, live_differences, replay

FSOE = "100040000"
RUN6 = OUT / "m3g_run6_product_session_20261130-213947"
RUN7 = OUT / "run7_operator_start_session_20261130-215319"
CFG = SmartPatrolConfig(enabled=True, movement_only=True)


def ctl():
    c = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[FSOE]["json"]), FarmConfig(), CFG)
    c.platform = 0
    return c


def walk(c, x0, speed, seconds, side="right", t0=0.0, dt=0.1, offset=(1, -53), status="PLATFORM", stable=0):
    """feed plain-walk frames to the speed tracker (the previous decision = the same walk)."""
    sgn = 1 if side == "right" else -1; n = int(round(seconds / dt)); x = x0
    for k in range(n + 1):
        t = t0 + k * dt; x = x0 + sgn * speed * k * dt
        c._prev_walk = side
        c._track_speed(Loc(status, platform=0 if status == "PLATFORM" else None, x=round(x * 2) / 2, offset=offset), stable, t)
    return t, x


class TestSpeedFromValidWalkingOnly(unittest.TestCase):
    def margin(self, c):
        return c._planner_cfg(0, 100.0, (1, -53)).edge_lookahead_px

    def test_normal_speed_keeps_the_existing_margin(self):
        c = ctl(); walk(c, 50, 7.5, 1.0)
        self.assertAlmostEqual(c.walk_speed, 7.5, delta=0.8)
        self.assertEqual(self.margin(c), FarmConfig().edge_lookahead_px)

    def test_faster_walking_widens_the_margin(self):
        c = ctl(); walk(c, 50, 11.5, 1.0)
        self.assertAlmostEqual(c.walk_speed, 11.5, delta=0.8)
        self.assertAlmostEqual(self.margin(c), c.walk_speed * CFG.turn_stop_s, places=6)
        self.assertGreater(self.margin(c), 3.5)

    def test_the_margin_follows_a_buff_ending(self):
        c = ctl(); t, x = walk(c, 50, 11.5, 1.0)
        walk(c, x, 7.5, 1.5, t0=t + 0.1)
        self.assertEqual(self.margin(c), FarmConfig().edge_lookahead_px)

    def test_knock_back_fall_jump_and_non_walk_frames_are_ignored(self):
        """each interruption ends the walking run at that frame (its motion is never measured); the next estimate comes
        only from the walking after it."""
        cases = {                                             # the interrupting frame
            "knock-back": dict(dx=-3.0, restart=True),                                # moved against the walk key
            "fall / jump": dict(dx=1.0, status="UNCERTAIN", stable=None, restart=False),
            "horizontal scroll": dict(dx=1.0, offset=(2, -53), restart=True),
            "not a plain walk": dict(dx=1.0, plain=False, restart=False),
        }
        for name, k in cases.items():
            c = ctl()
            t, x = walk(c, 50, 10.0, 0.3)                     # too short for an estimate (< 0.4 s)
            xi = x + k["dx"]
            c._prev_walk = "right" if k.get("plain", True) else None
            c._track_speed(Loc(k.get("status", "PLATFORM"), platform=0, x=xi, offset=k.get("offset", (1, -53))),
                           k.get("stable", 0), t + 0.1)
            self.assertEqual(len(c._run), 1 if k["restart"] else 0, name)          # the run before it is gone
            self.assertEqual(c.walk_speed, 0.0, name)
            walk(c, xi + 2.0, 20.0, 0.6, t0=t + 0.2, offset=k.get("offset", (1, -53)))   # walking resumes, faster
            self.assertGreater(c.walk_speed, 15.0, name)     # measured from the new walking, not mixed with the old
        c = ctl(); walk(c, 50, 10.0, 0.6)                     # control: one uninterrupted 0.6 s run gives an estimate
        self.assertAlmostEqual(c.walk_speed, 10.0, delta=1.0)

    def test_a_vertical_scroll_does_not_break_the_run(self):
        c = ctl(); dy = [-35]
        for k in range(11):                                    # run 7 platform 2: dy -35 -> -40 while walking
            c._prev_walk = "right"
            c._track_speed(Loc("PLATFORM", platform=0, x=50 + 1.1 * k, offset=(1, -35 - k // 2)), 0, 0.1 * k)
        self.assertAlmostEqual(c.walk_speed, 11.0, delta=0.6)


def turns(out):
    """patrol turns: (t, marker x, new direction) of every SEARCH direction change, decided vs live."""
    dec = [(round(r["t"], 2), r["marker"][0], it.action) for i, (r, it, _) in enumerate(out)
           if i and it.state == "SEARCH" and out[i - 1][1].state == "SEARCH" and it.action != out[i - 1][1].action]
    live = [(round(r["t"], 2), r["marker"][0], r["action"]) for i, (r, it, _) in enumerate(out)
            if i and r["state"] == "SEARCH" and out[i - 1][0]["state"] == "SEARCH" and r["action"] != out[i - 1][0]["action"]]
    return dec, live


@unittest.skipUnless(RUN7.exists() and RUN6.exists(), "run 6 / run 7 session logs not available")
class TestRecordedTurns(unittest.TestCase):
    def test_run7_fall_turns_are_decided_earlier(self):
        """live: turned 2.5 / 2.1 / 1.7 px before the ends of platforms 2 / 5 / 21 and fell; the replay (same frames)
        turns one frame earlier, >= 3.1 px before each end (the margin follows the measured 10-11 px/s)."""
        _, out = replay(RUN7, validate=False)
        dec, live = turns(out)
        for live_t, end in ((4.84, 49.0), (10.71, 93.6), (20.26, 181.2)):
            lt = next(x for x in live if x[0] == live_t)
            d = next(x for x in dec if abs(x[0] - live_t) < 0.3 and x[2] == lt[2])
            self.assertLess(d[0], lt[0], live_t)                                   # earlier
            self.assertGreaterEqual(end - d[1], 3.0, (live_t, d))                  # was 1.7-2.5 px

    def test_run6_normal_speed_turns_are_unchanged(self):
        """D71 (run 6, accepted live): at run 6's walking speed the speed-aware margin changes nothing.
        1. Margin differential, code level: the same recorded frames with the speed-aware margin and with the fixed
           3 px margin (turn_stop_s 0) give identical decisions. It checks the margin only - NOT live correctness.
        2. Versus live: the replayed turns equal the live turns while the open-loop replay still follows the live run
           (live_differences; L2's standing-frame pauses excepted). It leaves it at 26.4 s (a T2 drop leg where live
           travelled to rope 2); after that the recorded frames no longer answer the replay's decisions - e.g. the L2
           replay 'finds' a physical edge at x 71.5 at 46.1 s because live was paused there and sent no key - so no
           later turn is compared or expected, neither live nor replayed. Live slope behaviour needs a live check."""
        _, out = replay(RUN6, validate=False)
        _, fixed = replay(RUN6, validate=False, mutate=lambda c, r: setattr(c, "cfg", replace(c.cfg, turn_stop_s=0.0)))
        self.assertEqual([(it.state, it.action) for _, it, _ in out], [(it.state, it.action) for _, it, _ in fixed])
        diff = live_differences(out, float("inf"))
        until = diff[0][0] if diff else float("inf")
        dec, live = turns(out)
        live = [x for x in live if x[0] < until]
        self.assertGreaterEqual(len(live), 2)                      # 5.37 s and 19.63 s (platform 8's far left end)
        self.assertEqual([x for x in dec if x[0] < until], live)


if __name__ == "__main__":
    unittest.main()
