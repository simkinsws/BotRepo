"""An established marker height is not corrupted by unexplained observations (M2-V run 2, 2026-11-30, real game).

Measured: after a monster knock-back the character stood 4 s at the right end of Ant Tunnel I platform 3, where the
frozen floor is ~1.5 px off. Those frames (gap 2.62, height 4.16) were UNEXPLAINED (between surfaces), but they were
still added to the height estimate, which flipped 4.16 -> 2.62. From then on every position was wrong: the operator-
confirmed ladder-1 descent ended on platform 5, but it read 'still on rope 1' and latched 'stuck'.
Fix (Localizer.locate): once the height is established, only frames it explains (a floor within BAND) refine it; and a
marker BELOW the standing height over the current platform's own floor, no rope near, is standing on that platform
(the character cannot be under the floor it stands on). Everything else is unchanged."""
import json
import unittest
from pathlib import Path
from unittest import mock

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import ROPE_X, Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Localizer
from msbot.smart_patrol.navigator import Leg

RUN2 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\m2v_run2_session_20261130-153513")
AT1 = "105050000"


def rows():
    return [r for r in map(json.loads, (RUN2 / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]


def geo():
    return geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[AT1]["json"])


def obs(k, r):
    return Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                       player=PlayerObs(r["player_x"], 450.0, (int(r["player_x"]) - 7, 390, int(r["player_x"]) + 8, 405), 1.0, "left"),
                       player_status=Status.OK, marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))


@unittest.skipUnless(RUN2.exists(), "M2-V run 2 session log not available")
class TestEstablishedHeightIsNotCorrupted(unittest.TestCase):
    def test_the_whole_recorded_session_keeps_the_height(self):
        L = Localizer(geo()); heights = set(); prefer = None
        for r in rows():
            loc = L.locate(tuple(r["marker"]), (r["offset"][0], r["offset"][1], 0.9), prefer=prefer)
            if loc.status == "PLATFORM":
                prefer = loc.platform
            if loc.height is not None:
                heights.add(loc.height)
        self.assertEqual(heights, {4.16})                                     # live: 4.16 -> 2.62 at 17.6 s

    def test_the_knock_back_spot_reads_standing_on_the_current_platform(self):
        """the controller (platform 3 known, the established height kept): standing still there is platform 3 after
        the settle frames, instead of 4.4 s PAUSED that only ended by corrupting the height.
        L2 (2026-12-02): the floor test spans the marker pixel, so the localizer alone already reads platform 3 at this
        spot (before L2: UNCERTAIN, 1.54 px off at the pixel centre); it still keeps the established height."""
        L = Localizer(geo()); L.gaps.extend([4.16] * 60)
        spot = [r for r in rows() if 13.5 <= r["t"] <= 17.5]
        self.assertTrue(spot)
        for r in spot:
            loc = L.locate(tuple(r["marker"]), (r["offset"][0], r["offset"][1], 0.9), prefer=3)
            self.assertEqual((loc.status, loc.platform), ("PLATFORM", 3), r["t"])
        self.assertAlmostEqual(L.height(), 4.16, delta=0.01)                   # not refined toward the 2.62 gap
        ctl = Controller(geo(), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                                validate_transitions=True))
        ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.16] * 60)
        states = []
        for k, r in enumerate(rows()):
            if 13.0 <= r["t"] <= 17.5:
                it = ctl.tick(obs(k, r), (r["offset"][0], r["offset"][1], 0.9), None, r["t"], None)
                states.append((r["t"], ctl.last_loc.status, it.state))
        late = [s for s in states if s[0] >= 13.6]
        self.assertTrue(late and all(st == "PLATFORM" for _, st, _ in late), states[:8])
        self.assertFalse([s for s in late if s[2] in ("PAUSED", "LATCHED")])
        self.assertEqual(ctl.platform, 3); self.assertAlmostEqual(ctl.loc.height(), 4.16, delta=0.01)

    def test_a_jump_is_not_settled_and_stays_uncertain(self):
        ctl = Controller(geo(), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))
        ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.16] * 60)
        x = 118.5; fy = ctl.loc.floors_below(x, 0)[0][0]
        for k, up in enumerate((0.0, 1.0, 2.0, 3.0, 2.0)):                       # marker rising and falling
            gy = fy - 4.16 - up
            ctl.tick(obs(k, dict(t=k * 0.1, player_x=400.0, marker=(x + 1, 30.0))), (1, 30.0 - gy, 0.9), None, k * 0.1)
            if up >= 2.0:
                self.assertEqual(ctl.last_loc.status, "UNCERTAIN", up)

    def test_airborne_and_rope_frames_are_unchanged(self):
        L = Localizer(geo()); L.gaps.extend([4.16] * 60)
        # marker 3 px ABOVE the standing height over platform 3 (a jump): still between surfaces
        x = 118.5; floor = L.floors_below(x, 0)[0]
        jump = L.locate((x + 1, 0 + 1), (1, 1 - (floor[0] - 4.16 - 3.0), 0.9), prefer=3)
        self.assertEqual(jump.status, "UNCERTAIN")
        # the recorded rope-1 descent frames are still ROPE 1 (a rope is near: the new rule does not apply)
        for r in rows():
            if 23.45 <= r["t"] <= 24.5:
                loc = L.locate(tuple(r["marker"]), (r["offset"][0], r["offset"][1], 0.9), prefer=3)
                self.assertEqual((loc.status, loc.rope), ("ROPE", 1), r["t"])


@unittest.skipUnless(RUN2.exists(), "M2-V run 2 session log not available")
class TestRecordedLadderDescentIsAccepted(unittest.TestCase):
    def test_the_operator_confirmed_ladder_descent_is_accepted_on_platform_5(self):
        """the ladder-1 leg as it ran (22.13-25.49 s), with the height this session had established (4.16) and the
        climb offset it had learned (-1.4): every logged decision until the arrival, then the accepted 3 -> 5.
        M1b (2026-12-04): live, the press came at 22.66 s while the character still moved; M1b presses from rest
        (test_the_press_now_waits_for_rest). Open loop, the recording continues from its own press, so this replay
        keeps that press (Controller._at_rest) - its subject is the arrival after it."""
        with mock.patch.object(Controller, "_at_rest", lambda self, now: True):
            self._replay()

    def test_the_press_now_waits_for_rest(self):
        for validate in (True, False):
            ctl = Controller(geo(), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                                     validate_transitions=validate))
            r1 = ctl.world.links[1]
            ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.16] * 60)
            ctl.climb_offsets = [-1.4] * 10
            ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 22.13, 0, Leg(1, r1["x"], "down", 3, 5, "down")
            withheld = 0
            for k, r in enumerate(rows()):
                if r["t"] < 22.13:
                    continue
                it = ctl.tick(obs(k, r), (r["offset"][0], r["offset"][1], 0.9), None, r["t"], lambda leg: None)
                if (it.state, it.action) == (r["state"], r["action"]):
                    continue
                if r["state"] == "CLIMB":
                    break
                # before it: a tap the recording sent while the character still moved is withheld (no other key)
                self.assertEqual((r["state"], it.state, it.action), ("TRAVEL", "TRAVEL", None), (validate, r["t"]))
                self.assertTrue(r["action"].startswith("tap_") and "settling" in it.reason, (validate, r["t"]))
                withheld += 1
            self.assertEqual((round(r["t"], 2), r["state"], r["action"]), (22.66, "CLIMB", "down"))   # the live press
            self.assertEqual((it.state, it.action), ("TRAVEL", None), validate)
            self.assertIn("down: standing still under rope 1", it.reason)
            self.assertGreater(withheld, 0)

    def _replay(self):
        for validate in (True, False):
            ctl = Controller(geo(), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                                     validate_transitions=validate))
            r1 = ctl.world.links[1]
            ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.16] * 60)
            ctl.climb_offsets = [-1.4] * 10
            ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 22.13, 0, Leg(1, r1["x"], "down", 3, 5, "down")
            last = None
            for k, r in enumerate(rows()):
                if r["t"] < 22.13:
                    continue
                it = ctl.tick(obs(k, r), (r["offset"][0], r["offset"][1], 0.9), None, r["t"], lambda leg: None)
                if r["t"] < 24.6:
                    self.assertEqual((it.state, it.action), (r["state"], r["action"]), (validate, r["t"]))
                last = it
                if it.accepted_level_change or it.state == "LATCHED":
                    break
            self.assertEqual(last.accepted_level_change, (3, 5), (validate, last.reason))   # live: 'stuck on rope 1'


class TestStandingRuleChecksRopesAtThisHeight(unittest.TestCase):
    """The 'standing still on the current platform' rule refuses positions near a rope - only a rope that reaches the
    character's height (Localizer.near_rope, the localizer's own rope-end test). M3-G runs 3b/3c (The Forest South of
    Ellinia): standing on the rope bridge at x 75.5, platform 14 below at a valid gap, but rope 1 at x 74.7 hangs ~44
    minimap px higher on another level; the x-only check blocked the rule and the pause never ended."""

    def setUp(self):
        self.ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["100040000"]["json"]), FarmConfig(),
                              SmartPatrolConfig(enabled=True, movement_only=True))
        start = self.ctl.loc.floor_below(83.5 - 1, 85.5 + 53)[0]  # the run-3b/3c start spot: 5.6538 (the live value)
        self.ctl.loc.gaps.extend([start] * 30)               # that wrong start height, already locked
        self.ctl.platform = 14; self.ctl.nav.arrive(14)

    def tick(self, marker, k):
        o = Observation(frame_id=k, t=k * 0.1, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 408, 405), 1.0, "left"), player_status=Status.OK,
                        marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))
        return self.ctl.tick(o, (1, -53, 0.9), None, k * 0.1, None)

    def test_a_rope_on_another_level_does_not_block_it(self):
        """L2 (2026-12-02): the localizer alone now explains the former spot (76.5, 90.5); the runs' stall frame
        (77.5, 90.5) - live 'between surfaces' until F12, 1.8 px from rope 1 in x - still needs the standing rule."""
        rope1 = next(q for q in self.ctl.loc.g["ropes"] if abs(q["x"] - 74.7) < 0.05)
        self.assertGreater(143.5 - rope1["bottom"], 40)           # far below rope 1's bottom
        self.assertFalse(self.ctl.loc.near_rope(75.5, 143.5))
        self.assertFalse(self.ctl.loc.near_rope(76.5, 143.5))
        self.assertLess(abs(76.5 - rope1["x"]), ROPE_X)            # an x-only rope check would block the rule here
        self.assertEqual(self.ctl.loc.locate((77.5, 90.5), (1, -53, 0.9)).status, "UNCERTAIN")   # 'between surfaces'
        for k in range(5):                                        # standing still at the run-3b/3c stall frame
            self.tick((77.5, 90.5), k)
        self.assertEqual((self.ctl.last_loc.status, self.ctl.last_loc.platform), ("PLATFORM", 14))

    def test_a_rope_at_this_height_still_blocks_it(self):
        rope1 = next(q for q in self.ctl.loc.g["ropes"] if abs(q["x"] - 74.7) < 0.05)
        self.assertTrue(self.ctl.loc.near_rope(75.5, rope1["bottom"]))
        self.assertTrue(self.ctl.loc.near_rope(75.5, rope1["bottom"] + 0.5))
        self.assertFalse(self.ctl.loc.near_rope(75.5, rope1["bottom"] + 1.0))


if __name__ == "__main__":
    unittest.main()
