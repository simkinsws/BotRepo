"""A brief character-detection gap does not discard observed climb evidence (2026-11-30, user-approved focused fix).

Real evidence (M3-G run 3, supervised, The Forest South of Ellinia, ladder rope 2 up 14 -> 8): climbing observed for 1.9 s
(marker y 81.5 -> 74.6 at the ladder's x), then the character detector missed the character for 2 frames (14.15, 14.24 s)
at the ladder top. The executor's 'character missing' guard called Controller.interrupt_observation(), which also cleared
climb_advanced; the next frames read platform 8 at the ladder's x (the correct destination) and strict validation latched
'unverified arrival'. The operator saw the character standing on platform 8.
Rule: the evidence survives only when the next localized frame follows the last one within the executor's existing
stale-observation limit (SessionLimits.stale_s); stale observations and every other caller still clear it at once. The
arrival checks (destination platform, at the rope's x, confirm_frames) are unchanged."""
import unittest
from pathlib import Path

from msbot.observation import CaptureStatus, Observation, Status, VitalObs
from msbot.smart_patrol.controller import ROPE_X
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession
from tests.test_smart_patrol_edge_recovery import OUT, fresh, replay
from tests.test_smart_patrol_stage2 import rig

RUN3 = OUT / "m3g_run3_session_20261130-165012"
GAP = (14.15, 14.25)                                       # the two 'character missing' frames at the ladder top


def replay3(validate=True, mutate=None):
    """Run 3 as it happened live: its start height (5.65, the provisional-start case) is kept as recorded, so the
    replay follows the live frames to the ladder top; the start-height rule has its own tests."""
    def m(ctl, r):
        ctl.loc._start = None
        if mutate:
            mutate(ctl, r)
    return replay(RUN3, validate=validate, mutate=m)


@unittest.skipUnless(RUN3.exists(), "M3-G run 3 session log not available")
class TestRecordedGap(unittest.TestCase):
    def test_identical_until_the_gap_then_the_arrival_is_accepted(self):
        _, out = replay3()
        for r, it, _ in out:
            if r["t"] < GAP[0] and fresh(r):
                self.assertEqual((it.state, it.action), (r["state"], r["action"]), r["t"])
        after = [(r, it) for r, it, _ in out if r["t"] > GAP[1]]
        self.assertEqual([it.state for _, it in after], ["CLIMB", "CLIMB", "WAIT"])      # live: PAUSED, PAUSED, LATCHED
        self.assertEqual(after[-1][1].accepted_level_change, (14, 8))
        self.assertEqual(after[-1][1].reason, "climb done: platform 14 -> 8")

    def test_a_long_gap_still_discards_the_evidence(self):
        def late(ctl, r):                                   # the same frames, the observation resumes after > stale_s
            if r["t"] > GAP[1]:
                r["t"] += SessionLimits().stale_s
        _, out = replay3(mutate=late)
        self.assertEqual(out[-1][1].state, "LATCHED")
        self.assertIn("unverified arrival on platform 8", out[-1][1].reason)

    def test_the_arrival_must_still_be_at_the_ladder(self):
        def away(ctl, r):                                   # after the gap, platform 8 but away from the ladder's x
            if r["t"] > GAP[1]:
                r["marker"] = [r["marker"][0] + ROPE_X + 1.5, r["marker"][1]]
        _, out = replay3(mutate=away)
        self.assertFalse([it for _, it, _ in out if it.accepted_level_change])
        self.assertTrue([it for r, it, _ in out if r["t"] > GAP[1] and it.state in ("PAUSED", "LATCHED")])


@unittest.skipUnless(RUN3.exists(), "M3-G run 3 session log not available")
class TestProductModeMark(unittest.TestCase):
    """D70: product mode does not latch on an arrival, but every accepted climb records whether the strict evidence
    (observed climbing + arrival at the rope's x) was present, so an unverified one is never counted as a success."""

    def accepted(self, mutate=None):
        _, out = replay3(validate=False, mutate=mutate)
        return [it for _, it, _ in out if it.accepted_level_change]

    def test_an_accepted_climb_with_the_evidence_is_marked_verified(self):
        acc = self.accepted()
        self.assertEqual([(it.accepted_level_change, it.verified) for it in acc], [((14, 8), True)])

    def test_without_the_evidence_product_mode_continues_but_marks_it_unverified(self):
        def forget(ctl, r):
            if r["t"] > GAP[1]:
                ctl.climb_advanced = False
        acc = self.accepted(forget)
        self.assertEqual([(it.accepted_level_change, it.verified) for it in acc], [((14, 8), False)])


class TestRule(unittest.TestCase):
    def setUp(self):
        from msbot import geometry_catalog as GC
        from msbot.farm.config import FarmConfig
        from msbot.smart_patrol import geograph
        from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
        self.ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["100040000"]["json"]), FarmConfig(),
                              SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))

    def test_default_callers_still_clear_at_once(self):
        self.ctl.climb_advanced = True
        self.ctl.interrupt_observation()                    # stale observations, replays without a limit
        self.assertFalse(self.ctl.climb_advanced)

    def test_a_stale_frame_inside_a_short_gap_clears_it(self):
        self.ctl.climb_advanced = True
        self.ctl.interrupt_observation(keep_s=0.8)
        self.assertTrue(self.ctl.climb_advanced)            # pending: decided by the next localized frame
        self.ctl.interrupt_observation()                    # then a stale observation
        self.assertFalse(self.ctl.climb_advanced)

    def test_the_executor_passes_its_stale_limit_for_a_missed_character(self):
        kb, es, clk, eng = rig()
        lim = SessionLimits(max_seconds=1e9)
        ses = SmartPatrolSession(self.ctl, eng, es, None, ExecConfig(), lim, clock=clk)
        seen = []
        self.ctl.interrupt_observation = lambda keep_s=0.0: seen.append(keep_s)
        o = Observation(frame_id=1, t=clk(), capture=CaptureStatus.OK, foreground=True, player=None,
                        player_status=Status.NOT_FOUND, marker=(80.0, 80.0), marker_status=Status.OK, hp=VitalObs(100.0))
        ses.tick(o, (1, -53, 0.9), None)
        self.assertEqual(seen, [lim.stale_s])
        self.assertEqual(eng.held, set())                   # keys still released on the missing frame


if __name__ == "__main__":
    unittest.main()
