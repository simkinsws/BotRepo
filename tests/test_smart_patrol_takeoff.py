"""v016 navigation package N-d (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/CLIMBABLE_ENTRY_SIMPLIFICATION.md 3d), offline: a
jump / drop take-off is positioned by the rope entries' routine (Controller._step): a walk when far, else a tap only FROM
REST, the direction changes counted (max_tap_flips gives the attempt up), the jump only from rest; the take-off window is
never narrower than one step (the marker's whole pixel or a tap's reach from rest) where the interval allows, and once the
taps went back and forth around the take-off point (2 direction changes) a spot within one step of it is taken - the rope
rule's 'closest reachable position'.

Measured case (0.1.5, session 20261211-140831, drop 9 -> 0, interval 40.1..41.1 at 7.16 px/s): a tap on EVERY tick moved
the marker 39.5 <-> 43.5 for 12 s until the leg budget ran out. Nothing here sends a real key."""
import dataclasses
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_smart_patrol_jumps as J  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402


def L(x):
    return Loc("PLATFORM", platform=0, x=x, offset=J.OFF, height=J.H)


class TakeOff(unittest.TestCase):
    """the standing jump 0 -> 9 on the FSoE ground (interval 50.7..56.2), narrowed per test."""

    def start(self, lo=None, hi=None, v=7.0, kind=None):
        self.c = c = J.ctl()
        e = next(e for e in c.jump_edges[0] if e.to == 9)
        if lo is not None:
            e = dataclasses.replace(e, lo=lo, hi=hi, x=(lo + hi) / 2)
        if kind is not None:
            e = dataclasses.replace(e, kind=kind)
        self.e, c.platform, c.walk_speed, c.walk_speed_steady = e, 0, v, v
        c._begin_jump(e, 0, L(40.0), 0.0, e.x)
        return e

    def tick(self, x, rest=True, now=1.0):
        with mock.patch.object(self.c, "_at_rest", return_value=rest), \
                mock.patch.object(self.c, "_marker_still", return_value=rest):
            return self.c._jump(None, L(x), 0, now)


class TestFromRest(TakeOff):
    def test_far_walks(self):
        self.start()
        self.assertEqual(self.tick(40.0).action, "right")

    def test_near_taps_only_from_rest(self):
        self.start(52.95, 53.95)
        it = self.tick(52.5, rest=False)
        self.assertIsNone(it.action)
        self.assertIn("settling", it.reason)
        self.assertEqual(self.tick(52.5).action, "tap_right")

    def test_jumps_only_from_rest(self):
        self.start()
        it = self.tick(53.5, rest=False)
        self.assertIsNone(it.action)
        self.assertIn("standing still at the take-off point", it.reason)
        self.assertEqual(self.tick(53.5).action, "jump")

    def test_a_drop_through_is_positioned_the_same_way(self):
        self.start(52.95, 53.95, kind="drop")
        self.assertIsNone(self.tick(52.5, rest=False).action)
        self.assertEqual(self.tick(52.5).action, "tap_right")
        self.assertEqual(self.tick(53.5).action, "down+jump")

    def test_each_leg_starts_without_direction_changes(self):
        self.start()
        self.c.flips, self.c.last_tap, self.c.walk = 5, "tap_left", ("right", 40.0, 0.0)
        self.c._begin_jump(self.e, 0, L(40.0), 2.0, self.e.x)
        self.assertEqual((self.c.flips, self.c.last_tap, self.c.walk), (0, None, None))   # (walk clock: review m-4)

    def test_a_retry_starts_a_new_walk_clock(self):
        """review m-4: a walk before the leg (or before a retry) never counts as 'walking does not move'."""
        self.start()
        self.c.walk = ("right", 40.0, 0.0)
        self.c._jump_attempt_failed("jump leg 0 -> 9: test", 5.0)
        self.assertIsNone(self.c.walk)
        self.assertEqual(self.tick(40.0, now=5.1).action, "right")


class TestWindow(TakeOff):
    def window(self, it):
        a, b = it.reason.split("interval ")[1].split("..")
        return float(a), float(b)

    def test_never_narrower_than_one_step(self):
        """a 3 px interval: before v016 the window was its inner 1 px at every speed (m = 1.0)."""
        for v, w in ((7.0, 1.05), (12.0, 1.8)):
            self.start(50.0, 53.0, v=v)
            a, b = self.window(self.tick(45.0))
            self.assertLessEqual(abs((b - a) - w), 0.11, (v, a, b))           # (the log shows 0.1 px)
            self.assertTrue(50.0 <= a and b <= 53.0)                           # never beyond the interval

    def test_a_wide_interval_keeps_its_margin(self):
        self.start(50.0, 56.0, v=12.0)
        self.assertEqual(self.window(self.tick(45.0)), (51.0, 55.0))

    def test_settled_after_two_direction_changes(self):
        """a 1 px interval at 12 px/s (one step 1.8 px): taps went back and forth -> take off within one step."""
        self.start(52.95, 53.95, v=12.0)
        self.c.flips, self.c.last_tap = 1, "tap_left"
        self.assertEqual(self.tick(54.5).action, "tap_left")                 # not yet settled
        self.c.flips = 2
        self.assertEqual(self.tick(54.5).action, "jump")                     # 1.05 px from the take-off point
        self.start(52.95, 53.95, v=12.0)
        self.c.flips, self.c.last_tap = 2, "tap_left"
        self.assertEqual(self.tick(55.3).action, "tap_left")                 # 1.85 px away: more than one step

    def test_oscillation_gives_the_attempt_up(self):
        """the backstop: max_tap_flips direction changes end the attempt (a counted miss), never a jump from there."""
        self.start(52.95, 53.95, v=7.0)
        acts = []
        for k in range(20):
            it = self.tick(52.3 if k % 2 else 54.7, now=1.0 + k)
            acts.append(it.action)
            if it.action is None or not it.action.startswith("tap_"):
                break
        self.assertIn("cannot line up at the take-off (8 direction changes)", it.reason)
        self.assertNotIn("jump", acts)
        self.assertEqual(self.c.jump_fail.get((0, 9)), 1)


class TestClosedLoop(unittest.TestCase):
    """SIMULATED: the FSoE jump harness (taps 0.6 x walking speed per tick, glide halves the speed each tick without a
    key) with the take-off interval of 0 -> 9 narrowed to 1 px, walking speeds 7 and 12 px/s."""

    def run_one(self, v, x0):
        real = J.ctl

        def narrow(cfg=J.CFG):
            c = real(cfg)
            c.jump_edges[0] = [dataclasses.replace(e, lo=e.x - 0.5, hi=e.x + 0.5) if e.to == 9 else e
                               for e in c.jump_edges[0]]
            return c
        b = J.Body(0, x0, speed=v / 10.0, glide=True)
        with mock.patch.object(J, "ctl", narrow):
            c, recs, kb = J.run(b, 120.0, until=lambda b, c: b.jumps >= 1)
        taps = [r["action"] for r in recs if r["state"] == "JUMP" and (r["action"] or "").startswith("tap_")]
        return b, recs, sum(1 for a, b_ in zip(taps, taps[1:]) if a != b_)

    def test_no_oscillation_at_1_px_intervals(self):
        for v in (7.0, 12.0):
            for x0 in (20.0, 62.0):
                b, recs, flips = self.run_one(v, x0)
                self.assertEqual(b.jumps, 1, (v, x0, [r["reason"] for r in recs if r["state"] == "JUMP"][-3:]))
                self.assertLessEqual(flips, 2, (v, x0))
                self.assertFalse([r for r in recs if "direction changes" in (r["reason"] or "")
                                  or "did not finish" in (r["reason"] or "")], (v, x0))


if __name__ == "__main__":
    unittest.main()
