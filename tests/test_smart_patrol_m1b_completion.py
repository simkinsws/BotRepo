"""M1b completion cycle (2026-12-04; user: M1b offline acceptance NOT approved - F-A, F-B, the decoy regression).
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md section 0.9. Written BEFORE the fixes: every class
below failed on 4a03ede (tag m1b-rope-alignment-offline). SIMULATED (the closed-loop mock and the M1b alignment
harness: real Controller, real rope detector on rendered frames); nothing sends a key.

F-A  A reachable rope became unusable. After a down press missed near the rope's centre, the retry was allowed only
     CLOSER than the miss (|d| < |d_miss|). From-rest taps move whole steps (mock 4 screen px; live median 5.5, max
     14.5), so no closer spot was reachable: the taps alternated across the rope until max_tap_flips gave the leg up.
     Product: a second such abandon avoided the rope for the rest of the session (mock 101040001 seed 2: 0 climbs, the
     bot stranded ~220 s on platform 22; base 3). Strict: the same cycle at rope 3 (mock 104040000 seed 2).
F-B  A walk toward a platform end must stop before the end on the live timing. MEASURED: the frame decided on is as old
     as its processing (synchronous loop; >= 0.24 s on 1.4 % of TRAVEL ticks, p99.9 0.38 s); the marker trails the
     sprite of the same frame by only 0.02-0.04 s. The bound now covers the frame's actual age, the next decision
     interval up to two live ticks and the stop.
DECOY A look-alike structure 35 px from the rope was held as the target; the end bound located the character from that
     structure as if it were the rope and a tap carried it off the end (base: GRAB, 4a03ede: FELL)."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1b_align_harness as H  # noqa: E402
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.smart_patrol.controller import SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402

FSOE = "100040000"


def mock_run(mid, seed, strict, hook=None):
    """the M1b mock check's run (poc_readiness/m1b/m1b_mock_check.py): quantized marker, grab within 0.15 minimap px,
    the registration offset given to the controller biased by +1 px."""
    g = S.SimGame(mid, seed, quantize=True, grab_px=0.15)
    o0 = g.observe
    g.observe = lambda: (lambda o, off, mv: (o, (off[0] + 1, off[1], off[2]), mv))(*o0())
    cfg = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=strict)
    lim = SessionLimits(max_seconds=1e9) if strict else SessionLimits(max_seconds=1e9, max_climb_attempts=None)
    return T.run_keys(mid, seed, 300, cfg, game=g, limits=lim, hook=hook)[-1]


def climbs(recs):
    """(rope, verified) of every accepted climb: the leg of the tick before 'climb done'"""
    out, leg = [], None
    for r in recs:
        if (r["reason"] or "").startswith("climb done") and leg is not None:
            out.append((leg, r["verified"]))
        leg = r["leg"][0] if r["leg"] else leg
    return out


def with_escalation(made):
    """a Controller factory: every rope starts with three abandons behind it"""
    real = T.Controller

    def make(*a, **kw):
        c = real(*a, **kw)
        c.abandon_count = {r["i"]: 3 for r in c.loc.g["ropes"]}
        made.append(c)
        return c
    return make


def leg_of(mid, rope, direction):
    return next((l, s) for l, s in H.legs(mid) if l.rope == rope and l.direction == direction)


class TestFARetryReachesAnotherSpot(unittest.TestCase):
    """F-A, in isolation: the retry after a missed down press may press from any spot inside the press window that lies
    toward the rope's centre from the miss OR across it; never again from the missed spot or farther out on its side."""

    def setUp(self):
        legs = [(l, s) for l, s in H.legs(FSOE) if l.direction == "down"]
        self.leg, _ = max(legs, key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))   # far from both ends
        self.c = H.Run(FSOE, self.leg, 2.0, 0.0, 0).ctl
        self.c.attempts = 1                                         # the first press missed ...

    def tick(self, d_px, missed_at):
        mx = self.leg.x + 1 + 0.5
        self.c._tried = [(mx, missed_at)]                           # ... at this screen offset
        obs = SimpleNamespace(marker=(mx, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                        box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=self.leg.start, x=mx - 1, offset=(1, 1), height=H.HEIGHT)
        with mock.patch.object(self.c, "_at_rest", return_value=True):
            return self.c._travel(obs, loc, 11.0, fine=lambda probe: 400.0 + d_px)

    def test_a_miss_at_plus_2_is_retried_from_minus_2(self):        # 4a03ede: |-2| < 2 false -> taps -> flips abandon
        self.assertEqual(self.tick(-2.0, +2.0).state, "CLIMB")

    def test_a_miss_at_minus_3_is_retried_from_plus_1_and_minus_1(self):
        for d in (+1.0, -1.0, +3.0):
            self.assertEqual(self.tick(d, -3.0).state, "CLIMB", d)

    def test_never_again_from_the_missed_spot_or_farther_out(self):
        for d, f in ((+2.0, +2.0), (+3.0, +2.0), (-4.0, -3.0)):
            it = self.tick(d, f)
            self.assertEqual(it.state, "TRAVEL", (d, f))
            self.assertEqual(it.action, "tap_right" if d > 0 else "tap_left", (d, f))     # toward the centre

    def test_a_miss_at_the_centre_is_retried_from_any_other_spot(self):
        self.assertEqual(self.tick(0.0, 0.0).state, "TRAVEL")
        self.assertEqual(self.tick(-3.0, 0.0).state, "CLIMB")

    def test_a_coarse_press_leaves_no_screen_offset_behind(self):
        """the base kept the |d| of an earlier leg's screen press when a later press was coarse (no screen): the next
        retry was compared with a stale value. Every down press now records its own offset (None without a screen);
        v016 N-a: a visit's first press starts the visit's record of press spots (map cell, screen offset)."""
        c = self.c
        c.attempts, c._tried = 0, [(0.5, 1.0)]                      # an earlier visit's screen press
        mx = self.leg.x + 1 + 0.25                                 # |dx| 0.25 <= align_px: a coarse press, no screen
        obs = SimpleNamespace(marker=(mx, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                        box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=self.leg.start, x=mx - 1, offset=(1, 1), height=H.HEIGHT)
        with mock.patch.object(c, "_at_rest", return_value=True):
            self.assertEqual(c._travel(obs, loc, 11.0, fine=lambda probe: None).state, "CLIMB")
        self.assertEqual(c._tried, [(mx - 1, None)])                 # map x = marker - offset


class TestFAMockRuns(unittest.TestCase):
    """F-A, closed loop (the two mock runs of report 0.8 Q4; ~20 s each)."""

    def test_product_run_101040001_seed_2_is_not_stranded(self):
        recs = mock_run("101040001", 2, strict=False)
        reasons = [r["reason"] or "" for r in recs]
        self.assertFalse([w for w in reasons if "cannot line up under rope 6 on screen" in w])     # 4a03ede: twice
        self.assertIn((6, True), climbs(recs))                     # rope 6 (platform 22's exit) climbed, verified
        self.assertGreaterEqual(sum(1 for r in recs if r["level_change"]), 3)            # base 3, 4a03ede 0
        self.assertFalse([r for r in recs if r["level_change"] and r["game_platform"] != r["level_change"][1]])

    def test_a_verified_climb_clears_the_ropes_escalation(self):
        """the doubling cooldown counts abandons since the rope's last VERIFIED traversal: every rope starts with three
        abandons behind it; the ropes the bot then climbs (verified) lose them, the others keep them."""
        made = []
        with mock.patch.object(T, "Controller", with_escalation(made)):
            recs = mock_run("101040001", 2, strict=False)
        c = made[0]
        cleared = {r["i"] for r in c.loc.g["ropes"] if c.abandon_count.get(r["i"], 0) < 3}
        self.assertTrue(cleared, "no climb cleared its rope's escalation")
        self.assertLessEqual(cleared, {q for q, ok in climbs(recs) if ok})

    def test_an_unverified_climb_keeps_the_escalation(self):
        """negative: the same run with the observed-climb evidence withheld - every accepted climb is unverified
        (product mode records it, never counts it) and no rope's escalation is cleared"""
        made = []

        def withhold(k, g, es):
            if made:
                made[0].climb_advanced = False
        with mock.patch.object(T, "Controller", with_escalation(made)):
            recs = mock_run("101040001", 2, strict=False, hook=withhold)
        c = made[0]
        done = climbs(recs)
        self.assertTrue(done, "no climb accepted - the negative case was not exercised")
        self.assertFalse([q for q, ok in done if ok])
        self.assertFalse([r["i"] for r in c.loc.g["ropes"] if c.abandon_count.get(r["i"], 0) < 3])

    def test_strict_run_104040000_seed_2_has_no_retry_cycle(self):
        recs = mock_run("104040000", 2, strict=True)
        reasons = [r["reason"] or "" for r in recs]
        self.assertFalse([w for w in reasons if "cannot line up under rope 3 on screen" in w])
        self.assertTrue(any(r["level_change"] and r["level_change"][1] == 8 for r in recs))   # rope 3 down to 8


class TestFBLiveTiming(unittest.TestCase):
    """F-B: FSoE rope 1, a J2 leg 4.1 px from platform 15's right end, Haste speed, coarse bias -1.4, no calibration."""

    def setUp(self):
        self.leg, _ = leg_of(FSOE, 1, "up")

    def test_the_two_tick_marker_replay_grabs(self):             # base and 4a03ede: FELL (end 79.2)
        out, why = H.Run(FSOE, self.leg, 4.0, -1.4, 1, v=11.5, marker_lag=2).run()
        self.assertEqual(out, "GRAB", why)

    def test_two_tick_old_frames_on_every_tick_grab(self):
        """every frame 0.24 s old AND decided 0.24 s apart (the live two-tick case, on every tick): base FELL 8 / 8"""
        for s in range(4):
            for dx in (2.0, 4.0):
                out, why = H.Run(FSOE, self.leg, dx, -1.4, s, v=11.5, timing=0.24).run(40.0)
                self.assertEqual(out, "GRAB", (s, dx, why))

    def test_the_walk_room_includes_the_frames_actual_age(self):
        """Monkey Swamp I vine 10 (1.2 px inside platform 13's left end), the character 2.5 px right of it: room 3.2 px
        to the end at 8 px/s. A fresh frame walks (needs max(turn margin 3.0, 8 x (0 + 0.24 + 0.125) = 2.9)); a frame
        0.24 s old taps (needs 8 x (0.24 + 0.24 + 0.125) = 4.8)."""
        leg = next(l for l, _ in H.legs("107000401") if l.rope == 10 and l.direction == "up")
        c = H.Run("107000401", leg, 2.0, 0.0, 0).ctl

        def tick(age):
            obs = SimpleNamespace(marker=(105.5, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                               box=(393, 390, 407, 405)), t=11.0 - age)
            loc = Loc("PLATFORM", platform=leg.start, x=104.5, offset=(1, 1), height=H.HEIGHT)
            with mock.patch.object(c, "_at_rest", return_value=True):
                return c._travel(obs, loc, 11.0, fine=lambda probe: 400.0 - 40.0)
        self.assertEqual(tick(0.0).action, "left")
        self.assertEqual(tick(0.24).action, "tap_left")


class TestDecoyBesideTheEnd(unittest.TestCase):
    """DECOY: FSoE rope 6, a J2 leg 2.6 px from platform 39's right end; a look-alike 35 px right of the rope (0.4 px
    inside the end). Before the session's climb calibration a screen hit's identity is unproven, so the end bound must
    hold for every structure the identity check accepts, not only for the held one."""

    def test_the_regression_run_does_not_fall(self):
        """base GRAB, 4a03ede FELL at 199.52 (end 199.5). Now the end-bound ABANDON: the held target is the look-alike
        (1.2 px from the end), the character stands between it and the rope, so a step toward the held target
        approaches the end. An abandon is a failed attempt, never a traversal: which structure is the rope before the
        session's calibration is the frozen detector / identity's question (escalated, report 0.9)."""
        leg, _ = leg_of(FSOE, 6, "up")
        out, why = H.Run(FSOE, leg, 3.0, -0.9, 1, decoy_px=35.0, v=8.0).run()
        self.assertEqual(out, "ABANDON", why)
        self.assertIn("without nearing the right end of platform 39", why)

    def test_the_decoy_cells_at_this_leg(self):
        """the decoy sweep's cells at this leg (both starts, seeds 0-2): base 1 GRAB / 5 FELL; now no fall, and the
        leg is grabbed in some cells (a later visit starts elsewhere)"""
        leg, _ = leg_of(FSOE, 6, "up")
        outs = [H.Run(FSOE, leg, dx, -0.9, s, decoy_px=35.0, v=8.0).run() for dx in (-3.0, 3.0) for s in range(3)]
        self.assertFalse([o for o in outs if o[0] == "FELL"], outs)
        self.assertGreaterEqual(sum(1 for o, _ in outs if o == "GRAB"), 3, outs)
        self.assertFalse([o for o in outs if o[0] == "ABANDON" and "without nearing the" not in o[1]], outs)

    def test_a_tick_without_a_screen_hit_keeps_the_cover(self):
        """review M1: on a tick without a screen hit (coarse), a target held from unproven hits keeps the nearer
        structure the cover found on this leg's last screen tick; none checked yet -> the identity tolerance (2.5 px)
        instead of one structure (1.0). MS1 vine 10, 1.2 px inside platform 13's left end, the character 3.8 px right
        of the held target at 8 px/s: room 4.0 px with one structure, the walk needs 3.24."""
        leg = next(l for l, _ in H.legs("107000401") if l.rope == 10 and l.direction == "up")
        c = H.Run("107000401", leg, 2.0, 0.0, 0).ctl

        def tick(cover, away=3.8, now=11.0):
            c._anchor_key, c._anchor_bs, c.anchor = (leg, 1, 1), [0.0], None       # held from the screen, no anchor
            c._cover = cover                                                         # side -> (held target, room taken)
            mx = leg.x + 1 + away
            obs = SimpleNamespace(marker=(mx, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                            box=(393, 390, 407, 405)), t=now)
            loc = Loc("PLATFORM", platform=leg.start, x=mx - 1, offset=(1, 1), height=H.HEIGHT)
            with mock.patch.object(c, "_at_rest", return_value=True):
                return c._travel(obs, loc, now, fine=lambda probe: None)
        self.assertEqual(tick({"left": (0.0, 0.0)}).action, "left")       # checked: no nearer structure
        self.assertEqual(tick({}).action, "tap_left")                     # unchecked: the identity tolerance
        self.assertEqual(tick({"left": (0.0, 2.0)}).action, "tap_left")   # a nearer structure 2 px closer to the end
        self.assertEqual(tick({"left": (2.2, 0.0)}).action, "tap_left")   # checked for ANOTHER held structure (N2)
        # review N1: 2.3 px from the target (room 2.5 with one structure): checked -> a tap; unchecked -> the identity
        # tolerance leaves 1.0 < a tap's 1.2 - no key until the screen measures again, the leg is NOT given up
        self.assertEqual(tick({"left": (0.0, 0.0)}, 2.3).action, "tap_left")
        it = tick({}, 2.3)
        self.assertIsNone(it.action)
        self.assertEqual((it.state, it.recovered), ("TRAVEL", None), it.reason)
        self.assertIn("waiting for the screen", it.reason)
        self.assertIn("waiting for the screen", tick({}, 2.3, now=12.9).reason)     # still within travel_stuck_s
        it = tick({}, 2.3, now=13.1)                     # review W1: a screen blind for travel_stuck_s (2 s) -> the
        self.assertEqual(it.recovered, "abandoned", it.reason)                     # end-bound abandon as before
        self.assertIn("without nearing the left end", it.reason)

    def test_a_calibrated_session_holds_the_rope_not_the_look_alike(self):
        """the regression case once the session has a climb calibration: the detector's window around the calibrated
        target (J2 legs keep the frozen detector's own +-24 screen px; down legs CAL_WINDOW) does not reach the
        look-alike 35 px away. A look-alike within 24 px of a J2 rope would still be in reach after calibration."""
        leg, _ = leg_of(FSOE, 6, "up")
        out, why = H.Run(FSOE, leg, 3.0, -0.9, 1, cal=-0.9, decoy_px=35.0, v=8.0).run()
        self.assertEqual(out, "GRAB", why)


if __name__ == "__main__":
    unittest.main()
