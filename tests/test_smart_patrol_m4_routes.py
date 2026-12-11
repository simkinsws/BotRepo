"""M4 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M4_PLAN.md), offline: a temporary traversal failure never removes a
reachable route for the session.

M4.1 jump edges: after `jump_tries` misses an edge is HELD BACK for rope_cooldown_s, doubled by each later miss since
its last verified jump (the rope rule of M1b F-A). Live failing case: V2 FSoE A1 / A2 (batch_20261205-224049) - the side
jump 9 -> 13 missed twice, the edge was avoided for the session and the bot searched the ground for 190-230 s.

Closed loop on the existing FSoE jump harness (tests/test_smart_patrol_jumps.py: the real session, executor and
InputEngine on a fake keyboard, a small physical model). Nothing here sends a real key."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_jumps as J  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.localize import ROPE_X, Loc  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402

FSOE = "100040000"
PRODUCT = SmartPatrolConfig(enabled=True)
STRICT = SmartPatrolConfig(enabled=True, validate_transitions=True)


class MissFirst(J.Body):
    """the side jump 9 -> 13 passes through platform 13 on its first `misses` attempts and lands on later ones (a P-7
    miss that does not repeat for ever; the harness's own physics otherwise)."""

    def __init__(self, *a, misses=2, **k):
        super().__init__(*a, **k)
        self.misses, self.from9 = misses, 0

    def step(self, keys, jumped):
        if jumped and self.air is None and self.plat == 9:
            self.from9 += 1
        self.unlandable = {13} if self.from9 <= self.misses else set()
        super().step(keys, jumped)


def jumps_from(recs, start, to):
    return [r["t"] for r in recs if (r["reason"] or "").startswith(f"jump: side jump {start} -> {to}")
            or (r["reason"] or "").startswith(f"jump: standing jump {start} -> {to}")]


class TestJumpEdgeIsHeldNotRemoved(unittest.TestCase):
    def test_a_side_jump_that_missed_twice_is_tried_again_and_reaches_14(self):
        """the V2 FSoE case: two misses of 9 -> 13, then the jump lands. Base: the edge is avoided for the session and
        the bot stays on the ground; M4.1: tried again after the hold, verified 9 -> 13 -> 14."""
        b = MissFirst(0, 40.0, misses=2)
        c, recs, kb = J.run(b, 300.0, until=lambda b, c: c.platform == 14)
        ch = [tuple(x) for x, ok in J.changes(recs) if ok]
        self.assertEqual(c.platform, 14, (ch, c.jump_fail, c.jump_blocked))
        self.assertIn((9, 13), ch)
        self.assertTrue(all(ok for _, ok in J.changes(recs)))             # nothing unverified counted
        self.assertNotIn((9, 13), c.jump_fail)                            # a verified jump clears its misses
        held = [r["reason"] for r in recs if "held back for 60 s" in (r["reason"] or "")]
        self.assertTrue(held, [r["reason"] for r in recs if "jump leg" in (r["reason"] or "")][-4:])

    def test_an_unreachable_target_is_held_each_time(self):
        """9 -> 13 never lands: held 60 s after two misses, then again after each later miss - bounded retries, never a
        jump while held, never a level change counted. 9 -> 13 is the only way off the FSoE ground, so the hold stays the
        plain 60 s (v016 N-c; was 60, 120, ...: tests/test_smart_patrol_sole_links.py keeps the doubling elsewhere)."""
        b = J.Body(0, 40.0, unlandable={13})
        c, recs, kb = J.run(b, 400.0)
        holds = [int(r["reason"].split("held back for ")[1].split(" s")[0]) for r in recs
                 if "held back for" in (r["reason"] or "")]
        self.assertIn((9, 13), c.sole_links)
        self.assertEqual(holds[:2], [60, 60], holds)
        side = jumps_from(recs, 9, 13)
        self.assertLessEqual(len(side), 2 + len(holds), (side, holds))    # 2 before the first hold, then 1 per expiry
        self.assertGreaterEqual(len(side), 3, (side, holds))              # tried again after the first hold
        for t0, t1 in zip(side[1:], side[2:]):
            self.assertGreaterEqual(t1 - t0, 60.0, side)                  # never jumped while held
        self.assertFalse([x for x, ok in J.changes(recs) if tuple(x) == (9, 13)])

    def test_a_too_low_jump_is_bounded_by_the_hold(self):
        """the harness's 'too low a jump' case under the rope rule: no level change, at most jump_tries jumps before
        the first hold and one more per expired hold, and the patrol keeps walking meanwhile. 0 -> 9 is the only way
        off the FSoE ground: the plain 60 s each time (v016 N-c; was 60, 120)."""
        b = J.Body(0, 40.0, J=1.5)
        c, recs, kb = J.run(b, 200.0)                                     # first jump ~56 s, held to ~118 s
        self.assertFalse(J.changes(recs))
        holds = [r["reason"].split("held back for ")[1].split(" s")[0] for r in recs
                 if "held back for" in (r["reason"] or "")]
        self.assertIn((0, 9), c.sole_links)
        self.assertEqual(holds, ["60", "60", "60"], holds)
        self.assertEqual(b.jumps, c.cfg.jump_tries + len(holds) - 1)     # 2, then 1 after each expired hold
        self.assertIn((0, 9), c.jump_blocked)                             # held again (60 s) at the end
        tail = recs[-50:]
        self.assertTrue(any(r["held"] for r in tail), [r["reason"] for r in tail[-3:]])


class LadderTwoTakesRopeThree(S.SimGame):
    """SIMULATOR ASSUMPTION encoding the live SEQUENCE for FSoE ladder 2 / rope 3 (3.1 px apart, both 14 <-> 8): the M1c
    audit's 6 video-confirmed grabs of rope 3 on ladder-2 legs, and all 11 recorded live 'on rope 3 instead of rope 2'
    abandons ('reached rope 2 walking', 'grabbing rope 2 walking' x 2-3, then a rope-3 reading; e.g. batch_20261205-
    182037 s02 at 52-55 s). The mock's walk-through turns back at the rope and never reaches rope 3, so the outcome is
    encoded, not its dynamics: a walk-through never takes ladder 2; after up has been held within 1 px of it on 2
    walk-through ticks in a row, the character is on rope 3, at its bottom. Single 'up' / 'down' presses, other ropes
    and the rest of the mock physics are unchanged."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.near = self.swapped = 0

    def _compound(self, act):
        if self.s.rope is not None or "up" not in act.split("+") or self.s.platform != 14:
            self.near = 0
            return super()._compound(act)
        ladder, x0, links = self.w.links[2]["x"], self.s.x, self.w.links
        self.w.links = {k: v for k, v in links.items() if k != 2}
        try:
            out = super()._compound(act)
        finally:
            self.w.links = links
        if self.s.rope is None and min(abs(x0 - ladder), abs(self.s.x - ladder)) <= 1.0:
            self.near += 1
            if self.near >= 2:
                self.s = self.w.step(State(platform=14, x=links[3]["x"]), "CLIMB_UP"); self.swapped += 1; self.near = 0
        else:
            self.near = 0
        return out


def fsoe_climb(cfg, seconds):
    """the real session, executor and InputEngine (fake keyboard) from FSoE platform 14 left of ladder 2; the supervised
    test profile's climb cap (10) stays on, so the attempt count is the executor's own."""
    g = LadderTwoTakesRopeThree(FSOE, 1, start=(14, 72.0))
    return T.run_keys(FSOE, 1, seconds, cfg, game=g, limits=SessionLimits(max_seconds=1e9))


class TestEquivalentRope(unittest.TestCase):
    """M4.2: another VERIFIED rope linking the SAME two platforms as the leg's rope is the same transition."""

    def test_rope_3_on_a_ladder_2_leg_climbs_to_8_verified(self):
        """base: 'did not get onto rope 2' / 'on rope 3 instead of rope 2' - the leg is abandoned, rope 2 cools down."""
        g, ctl, ses, kb, eng, recs = fsoe_climb(PRODUCT, 12.0)                   # one climb (the goal leg at ~6 s)
        climb = [r["leg"] for r in recs if r["state"] == "CLIMB"]
        self.assertEqual(climb[0][:2], [2, "up"], climb[:1])                     # the plan: ladder 2
        self.assertEqual(g.swapped, 1, g.grabs)                                  # one grab, onto rope 3 (assumption)
        self.assertEqual(climb[-1][:2], [3, "up"], climb[-1:])                   # the leg continued on rope 3
        self.assertFalse([r["reason"] for r in recs if r["recovered"] or "instead of rope" in (r["reason"] or "")])
        self.assertTrue([r for r in recs if "equivalent to rope 2" in (r["reason"] or "")])
        self.assertEqual(J.changes(recs), [((14, 8), True)])                     # verified: observed climb + arrival
        self.assertEqual((g.s.platform, g.s.rope), (8, None))                    # the mock's truth
        self.assertEqual(ses.attempts, 1, ses.attempts)                          # the switch is NOT another attempt
        self.assertFalse(ses.early, ses.early)                                   # no stop before the run's end

    def test_no_climb_offset_sample_after_the_switch(self):
        """a 3 px pair's identity is ambiguous: the climb that continued on rope 3 teaches no calibration."""
        g, ctl, ses, kb, eng, recs = fsoe_climb(PRODUCT, 12.0)
        self.assertTrue(J.changes(recs))
        self.assertEqual(ctl.climb_offsets, [], ctl.climb_offsets)

    def test_an_abandon_after_the_switch_holds_both_ropes(self):
        """a climb that failed after continuing on rope 3 holds back rope 3 AND the planned rope 2 (otherwise the next
        ladder-2 leg is planned at once and its walk-through lands on the same rope)."""
        g = S.SimGame(FSOE, 1); c = Controller(g.j, FarmConfig(), PRODUCT); c.platform = 14
        c.mode, c.leg = "CLIMB", Leg(3, 90.9, "up", 14, 8, "up", via=2)
        it = c._abandon("stuck on rope 3: no progress while climbing", 10.0)
        self.assertEqual(it.recovered, "abandoned")
        self.assertEqual({k: c.nav.blocked.get(k) for k in (2, 3)}, {2: 70.0, 3: 70.0})
        self.assertIn("rope 3 (and rope 2) avoided for 60 s", it.reason)

    def direct(self, mid, rope):
        """a product controller climbing `rope` up from its bottom platform (decision level, no game)."""
        c = Controller(S.geojson(mid), FarmConfig(), PRODUCT); r = c.world.links[rope]
        c.platform, c.mode, c.mode_t = r["bottom_platform"], "CLIMB", 0.0
        c.leg = Leg(rope, r["x"], "up", r["bottom_platform"], r["top_platform"], "up")
        return c

    def test_the_switch_keeps_the_progress_baseline_and_a_switch_back_keeps_via(self):
        """(review m4) a ROPE reading's y is the marker's whichever rope is named, so the baseline is kept; back on the
        planned rope the leg still carries `via` (no calibration sample) and an abandon names one rope."""
        c = self.direct(FSOE, 2); c.progress = (140.0, 0.5)
        it = c._climb(None, Loc("ROPE", rope=3, y=139.0, verified_link=True), 1.0)
        self.assertIn("equivalent to rope 2", it.reason)
        self.assertEqual((c.leg.rope, c.leg.via, c.progress), (3, 2, (140.0, 0.5)))
        c._climb(None, Loc("ROPE", rope=2, y=138.5, verified_link=True), 1.1)
        self.assertEqual((c.leg.rope, c.leg.via), (2, 2))
        it = c._abandon("stuck on rope 2: no progress while climbing", 10.0)
        self.assertIn(", rope 2 avoided for 60 s", it.reason)
        self.assertNotIn("and rope", it.reason)

    def test_a_far_twin_is_still_a_wrong_rope(self):
        """(review M2) the catalog has 4 pairs of verified ropes linking the same two platforms; only FSoE 2 / 3 lies
        within 2 x ROPE_X (their reading zones touch). A reading of a far twin (MS1 vines 7 / 9, 11.3 px) is not the
        measured confusion: the leg is abandoned as before."""
        c = self.direct("107000401", 7)
        a, b = c.world.links[7], c.world.links[9]
        self.assertEqual((a["bottom_platform"], a["top_platform"]), (b["bottom_platform"], b["top_platform"]))
        self.assertGreater(abs(a["x"] - b["x"]), 2 * ROPE_X)                         # 11.3 px: a far twin
        it = c._climb(None, Loc("ROPE", rope=9, y=c.world.links[9]["bottom"] - 2, verified_link=True), 1.0)
        self.assertEqual(it.recovered, "abandoned", it.reason)
        self.assertIn("on rope 9 instead of rope 7", it.reason)
        self.assertIsNone(c.leg)

    def test_strict_validation_still_latches(self):
        g, ctl, ses, kb, eng, recs = fsoe_climb(STRICT, 60.0)
        self.assertGreaterEqual(g.swapped, 1, g.grabs)
        self.assertIn("on rope 3 instead of rope 2", ctl.latched or "", [r["reason"] for r in recs][-3:])
        self.assertFalse(J.changes(recs))


if __name__ == "__main__":
    unittest.main()
