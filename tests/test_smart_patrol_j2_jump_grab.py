"""J2 (2026-12-03): ropes / ladders out of reach of 'up' entered by a STANDING jump-grab (switch stand_jump_grab, OFF):
the descents' stationary lining up, a still marker, then up + jump; up stays held through the airtime only; the existing
grab window, retry and abandon rules decide a miss. With the switch off the walking jump-grab (jump_grab) and every
other entry are unchanged. Offline: decisions only, nothing sends a key."""
import unittest
from types import SimpleNamespace
from unittest import mock

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph as GG
from msbot.smart_patrol import jumps as JM
from msbot.smart_patrol import controller as C
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Loc
from msbot.smart_patrol.navigator import Leg

HHG2 = "104040001"
OFF = (1, -53)


def ctl(mid=HHG2, **kw):
    return Controller(GG.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"]), FarmConfig(),
                      SmartPatrolConfig(**{"enabled": True, "movement_only": True, "jump_grab": True, **kw}))


def jump_leg(c):
    r = next(r for r in sorted(c.world.links.values(), key=lambda r: r["i"]) if c.nav.entry(r["i"], "up") == "jump_up")
    return Leg(r["i"], r["x"], "up", r["bottom_platform"], r["top_platform"], "jump_up")


def at(c, leg, dx):
    """observation / position with the marker dx minimap px LEFT of the rope (so the rope is dx to the right)."""
    obs = SimpleNamespace(marker=(leg.x + OFF[0] - dx, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0), t=10.0)
    return obs, Loc("PLATFORM", platform=leg.start, x=leg.x - dx, offset=OFF)


def travelling(c, leg):
    c.platform, c.mode, c.leg, c.mode_t, c.attempts = leg.start, "TRAVEL", leg, 0.0, 0
    return c


class TestSwitch(unittest.TestCase):
    def test_off_keeps_the_walking_jump_grab_and_its_reach(self):
        c = ctl()
        self.assertEqual(c.nav.jump_reach, c.cfg.jump_reach_px)
        leg = jump_leg(c); travelling(c, leg)
        obs, loc = at(c, leg, 0.0)
        it = c._travel(obs, loc, 1.0, fine=None)
        self.assertIn("+up", it.action or "")                      # today's walking entry, unchanged

    def test_on_plans_only_ropes_within_the_measured_jump(self):
        for mid in GC.Catalog(GC.ROOT).maps:
            c = ctl(mid, stand_jump_grab=True)
            lim = c.jump_px - JM.MARGIN + c.cfg.grab_reach_px
            self.assertAlmostEqual(c.nav.jump_reach, min(c.cfg.jump_reach_px, lim))
            for r in c.world.links.values():
                if c.nav.entry(r["i"], "up") == "jump_up":
                    gap = c.world.surface_y(r["bottom_platform"], r["x"]) - r["bottom"]
                    self.assertLessEqual(gap, lim + 1e-6, (mid, r["i"], gap))


class TestStandingJumpGrab(unittest.TestCase):
    def test_lines_up_waits_until_still_then_up_plus_jump(self):
        c = ctl(stand_jump_grab=True)
        leg = jump_leg(c); travelling(c, leg)
        it = c._travel(*at(c, leg, 5.0), 1.0, fine=None)
        self.assertEqual(it.action, "right")                        # far: walk toward the rope
        it = c._travel(*at(c, leg, 1.0), 1.1, fine=None)
        self.assertEqual((it.state, it.action), ("TRAVEL", None))   # close, 0.1 s after the walk: M1b taps from rest
        self.assertIn("settling", it.reason)
        t_tap = 1.0 + C.JG_SETTLE_S + 0.01
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._travel(*at(c, leg, 1.0), t_tap, fine=None)
        self.assertEqual(it.action, "tap_right")                    # at rest: taps (the descents' lining up)
        with mock.patch.object(c, "_marker_still", return_value=False):
            it = c._travel(*at(c, leg, 0.0), t_tap + 0.1, fine=None)
        self.assertEqual((it.state, it.action), ("TRAVEL", None))   # under the rope but moving: wait
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._travel(*at(c, leg, 0.0), t_tap + 0.2, fine=None)
            self.assertEqual((it.state, it.action), ("TRAVEL", None))   # 0.2 s after the tap: settling (review S3)
            it = c._travel(*at(c, leg, 0.0), t_tap + C.JG_SETTLE_S + 0.01, fine=None)
        self.assertEqual((it.state, it.action), ("CLIMB", "up+jump"))
        self.assertIn("jump-grab at rope", it.reason)

    def test_up_is_held_through_the_airtime_only_then_the_usual_rules(self):
        c = ctl(stand_jump_grab=True)
        leg = jump_leg(c); travelling(c, leg)
        with mock.patch.object(c, "_marker_still", return_value=True):
            c._travel(*at(c, leg, 0.0), 1.0, fine=None)
        obs = SimpleNamespace(marker=(leg.x + OFF[0], 98.5), player=None, t=1.1)
        it = c._climb(obs, Loc("PLATFORM", platform=leg.start, x=leg.x, offset=OFF), 1.1)
        self.assertEqual(it.action, "up")                            # still on the start platform: up only, no walk
        air = Loc("UNCERTAIN", x=leg.x, y=95.0, offset=OFF, reason="between surfaces")
        self.assertEqual(c._climb(obs, air, 1.3).action, "up")       # in the air under the rope: up held
        it = c._climb(obs, air, 1.0 + 2 * JM.APEX_S + 0.3)
        self.assertEqual(it.state, "PAUSED")                         # after the airtime: the usual pause
        r = c.world.links[leg.rope]
        on = Loc("ROPE", x=leg.x, rope=leg.rope, y=r["bottom"] - 1.0, verified_link=True, offset=OFF)
        self.assertEqual(c._climb(obs, on, 1.4).action, "up")        # grabbed: the existing climb

    def test_a_miss_is_retried_once_then_abandoned_by_the_existing_rules(self):
        c = ctl(stand_jump_grab=True)
        leg = jump_leg(c); travelling(c, leg)
        with mock.patch.object(c, "_marker_still", return_value=True):
            c._travel(*at(c, leg, 0.0), 1.0, fine=None)
        obs = SimpleNamespace(marker=(leg.x + OFF[0], 100.5), player=None, t=3.0)
        start = Loc("PLATFORM", platform=leg.start, x=leg.x, offset=OFF)
        it = c._climb(obs, start, 1.0 + c.cfg.grab_window_s + 0.1)
        self.assertEqual((it.state, c.mode, c.attempts), ("TRAVEL", "TRAVEL", 1))   # once more
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._travel(*at(c, leg, 0.0), 5.0, fine=None)
        self.assertEqual(it.action, "up+jump")
        it = c._climb(obs, start, 5.0 + c.cfg.grab_window_s + 0.1)
        self.assertEqual(it.recovered, "abandoned")                   # then the existing abandon / avoidance


class TestReviewFixes(unittest.TestCase):
    """review of 2026-12-03 (B1, S1, S4)."""

    def pressed(self, **kw):
        c = ctl(stand_jump_grab=True, **kw)
        leg = jump_leg(c); travelling(c, leg)
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._travel(*at(c, leg, 0.0), 1.0, fine=None)
        self.assertEqual(it.action, "up+jump")
        return c, leg

    def test_no_up_hold_on_an_unknown_position(self):
        c, leg = self.pressed()
        obs = SimpleNamespace(marker=None, player=None, t=1.1)
        for loc in (Loc("MISSING"), Loc("UNCERTAIN", reason="registration not confirmed"),
                    Loc("UNCERTAIN", reason="no minimap / geometry offset")):
            self.assertEqual(c._climb(obs, loc, 1.2).state, "PAUSED", loc)

    def test_in_air_rope_frames_are_not_climbing_or_calibration(self):
        c, leg = self.pressed()
        r = c.world.links[leg.rope]
        obs = SimpleNamespace(marker=(leg.x + OFF[0], 97.5), player=None, t=1.2)
        for k, y in enumerate((r["bottom"] + 0.5, r["bottom"] - 0.5, r["bottom"] + 0.2)):     # rise and fall
            it = c._climb(obs, Loc("ROPE", x=leg.x, rope=leg.rope, y=y, verified_link=True, offset=OFF), 1.1 + 0.1 * k)
            self.assertEqual(it.action, "up")
        self.assertEqual((c.climb_offsets, c.climb_advanced, c.progress), ([], False, None))
        it = c._climb(obs, Loc("ROPE", x=leg.x, rope=leg.rope, y=r["bottom"] - 1.0, verified_link=True, offset=OFF),
                      1.0 + 2 * JM.APEX_S + 0.3)
        self.assertIsNotNone(c.progress)                             # after the airtime: the ordinary climb rules

    def test_strict_validation_keeps_the_screen_requirement(self):
        c = ctl(stand_jump_grab=True, validate_transitions=True)
        leg = jump_leg(c); travelling(c, leg)
        c.climb_offsets = [-1.0, -1.0, -1.0]                         # a calibrated estimate exists
        # M1b review m3 (2026-12-04): judged from rest, like the press it guards - while the character still moves
        # the whole-pixel marker lags and the window can sit beside the rope: no abandon, no key yet
        with mock.patch.object(c, "_marker_still", return_value=False):
            it = c._travel(*at(c, leg, 1.0), 1.0, fine=lambda probe: None)
        self.assertEqual((it.state, it.action, it.recovered), ("TRAVEL", None, None), it.reason)
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._travel(*at(c, leg, 1.0), 1.5, fine=lambda probe: None)     # at rest, no screen hit
        self.assertEqual(it.recovered, "abandoned"); self.assertIn("no screen measurement", it.reason)


if __name__ == "__main__":
    unittest.main()
