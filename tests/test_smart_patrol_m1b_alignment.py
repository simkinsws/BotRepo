"""M1b (2026-12-04): stationary rope lining up (down legs, J2 jump-grab legs) on ONE held target with a platform-end
bound. C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md.

Real evidence: V1 (batch_20261204-164543, Monkey Swamp I). Vine 10 hangs 1.2 px inside platform 13's left end. The
coarse prior (biased about +1.3 px) and the screen took turns for 3.5 s (5 reversals). Then a walk toward the end and a
tap carried the character 2 marker px in one tick, off the log and into the swamp grass, where the session ended.

Covered: the closed-loop V1-class harness (SIMULATED, tests/m1b_align_harness.py: real Controller, real rope detector
on rendered frames, measured tap / glide / marker model), a second structure 35 px away (Ant Tunnel IV class), V1's
recorded frames (REPLAY, decisions only) and the bound's rules in isolation. Nothing sends a key."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1b_align_harness as H  # noqa: E402
from msbot.smart_patrol import controller as C  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402

MS1 = "107000401"
ROOT = Path(__file__).resolve().parents[1]
V1 = ROOT / "data_lab/lab_batches/batch_20261204-164543/s01/session_20261204-164544"


def vine10():
    return next(l for l, _ in H.legs(MS1) if l.rope == 10 and l.direction == "up")


class TestV1ClassClosedLoop(unittest.TestCase):
    """A1 (SIMULATED). Base f3867ee on this same 120-run grid: 60 FELL (poc_readiness/m1b/m1b_a1_grid.py,
    poc_out/m1b/a1_grid_base.json). Starts are to the right only: vine 10 hangs 1.2 px inside platform 13's LEFT end,
    so there is no standing start on its left (the catalog sweep, A3, covers both sides of every rope)."""

    def test_no_fall_at_vine_10(self):
        leg, out = vine10(), {}
        for v_seen, steady in ((None, None), (4.33, 0.0)):        # speed measured / V1's under-measured 4.33 px/s
            for bias in (-1.4, -0.9, 0.0, 0.7):
                for dx in (2.0, 4.0, 6.0):
                    for seed in range(5):
                        o, why = H.Run(MS1, leg, dx, bias, seed, v_seen=v_seen, steady_seen=steady).run()
                        out.setdefault(o, []).append(why)
                        self.assertNotEqual(o, "FELL", (v_seen, bias, dx, seed, why))
        self.assertEqual(set(out) - {"GRAB", "MISS", "ABANDON"}, set(), out.keys())
        self.assertGreater(len(out.get("GRAB", [])), 60)          # most runs still line up and press
        for why in out.get("ABANDON", []):                        # every give-up is the bound, bounded and explained
            self.assertIn("without nearing the left end of platform 13", why)

    def test_once_a_target_is_held_no_move_heads_away_from_the_rope(self):
        """review re-check m2 (2026-12-04): the closed-loop form of A4. Once a screen target is held (learned from a
        hit at rest), no walk or tap goes AWAY from the true rope by more than half a marker pixel - in particular
        never toward the biased prior. Marker lag 1 and 2 ticks (MEASURED live 1-2), every bias."""
        leg, held_runs = vine10(), 0
        for lag in (1, 2):
            for bias in (-1.4, -0.9, 0.0, 0.7):
                for dx in (2.0, 4.0, 6.0):
                    for seed in range(3):
                        r = H.Run(MS1, leg, dx, bias, seed, marker_lag=lag)
                        r.run()
                        rx = r.rope["x"]
                        held = False
                        for t, x, _mk, state, act, why, h in r.log:
                            held = held or h
                            side = "left" if "left" in (act or "") else "right" if "right" in (act or "") else None
                            if not held or side is None or abs(rx - x) <= 0.5:
                                continue
                            toward = "right" if rx > x else "left"
                            self.assertEqual(side, toward, (lag, bias, dx, seed, t, x, rx, act, why))
                        held_runs += held
        self.assertGreater(held_runs, 30)                         # most runs do hold a screen target

    def test_far_from_an_end_the_bound_never_intervenes(self):
        """a rope with room on both sides: no end-bound wait or abandon (the bound only acts near an end; ordinary
        waits for rest happen anywhere and are not asserted here)."""
        leg = next(l for l, sp in H.legs("104040001") if l.rope == 0 and l.direction == "down")   # 23.5 px of room
        for bias in (-1.4, 0.0):
            for dx in (-4.0, 4.0):
                r = H.Run("104040001", leg, dx, bias, 0)
                o, _ = r.run()
                self.assertIn(o, ("GRAB", "MISS"), r.log[-3:])
                self.assertFalse([x for x in r.log if "end of platform" in (x[5] or "")])


class TestSecondStructure(unittest.TestCase):
    """A2 (SIMULATED): a second rope-like structure 35 px from the rope (Ant Tunnel IV: two hits 35 px apart won in
    turn; the anchor never confirmed; 'cannot line up' twice). Once a target is held, the probe is centred on it and
    the other structure stays outside the window: no oscillation abandon."""

    def test_one_structure_is_held(self):
        leg = vine10()
        for seed in range(6):
            for dx in (3.0, 5.0):
                r = H.Run(MS1, leg, dx, -0.9, seed, decoy_px=35.0)
                o, why = r.run()
                self.assertNotIn("cannot line up under rope 10 on screen", why)
                self.assertNotEqual(o, "FELL", why)


@unittest.skipUnless(V1.exists(), "V1 session log not available")
class TestV1RecordedFrames(unittest.TestCase):
    """A4 (REPLAY, open loop: decisions only). The live character never stood still in this episode (the base code
    never waited), so M1b's target - learned only from a hit taken at rest (review m1) - is not learned in this replay;
    the closed-loop harness (TestV1ClassClosedLoop, the catalog sweep) shows the held target."""

    @classmethod
    def setUpClass(cls):
        import f1_replay as F
        _, cls.out = F.replay(V1, MS1, until=12.3, jump_grab=True, stand_jump_grab=True, located_walk=True)

    def test_the_fatal_moves_toward_the_end_are_not_sent(self):
        for r, it in self.out:
            if round(r["t"], 2) in (11.51, 11.6):                 # live: walk left, then tap left -> 2 px -> off the log
                self.assertIn(r["action"], ("left", "tap_left"))
                self.assertIsNone(it.action, (r["t"], it.reason))  # no key at all: M1b waits for rest (a tap's
                self.assertTrue("settling" in it.reason or "standing still under rope 10" in it.reason, it.reason)
                #  'settling' or the press's 'standing still'), whichever the estimate asks for

    def test_between_the_seen_vine_and_the_biased_prior_it_never_heads_for_the_prior(self):
        """the screen puts vine 10 at marker ~103.3, the coarse prior at 104.6: at marker 103.5 the live code tapped
        RIGHT three times (toward the prior); after the first identity-checked hit (8.49 s) M1b never moves right
        there."""
        live = [r for r, it in self.out if r["t"] >= 8.49 and r["marker"][0] == 103.5 and r["action"] == "tap_right"]
        self.assertEqual(len(live), 3)
        new = [(r["t"], it.action) for r, it in self.out if r["t"] >= 8.49 and r["marker"][0] == 103.5
               and it.action in ("right", "tap_right")]
        self.assertEqual(new, [])

    def test_identical_until_the_leg_starts(self):
        before = [(r["t"], r["action"], it.action) for r, it in self.out if r["t"] < 7.8
                  and (r["state"], r["action"]) != (it.state, it.action)]
        self.assertEqual(before, [])


class TestBoundRules(unittest.TestCase):
    """the bound's outcomes and the fine phase from rest, in isolation (Monkey Swamp I vine 10, J2; the screen sees the
    rope this tick). `rest` stands for Controller._at_rest (marker still over confirm_frames, no move for JG_SETTLE_S)."""

    def setUp(self):
        self.leg = vine10()
        self.c = H.Run(MS1, self.leg, 2.0, 0.0, 0).ctl              # in TRAVEL on platform 13, speeds 8 px/s

    def tick(self, d_px, now, marker_x=105.5, rest=True):
        obs = SimpleNamespace(marker=(marker_x, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                              box=(393, 390, 407, 405)), t=now)
        loc = Loc("PLATFORM", platform=self.leg.start, x=marker_x - 1, offset=(1, 1), height=H.HEIGHT)
        with mock.patch.object(self.c, "_at_rest", return_value=rest):
            return self.c._travel(obs, loc, now, fine=lambda probe: 400.0 + d_px)

    def test_room_for_a_walk_walks(self):
        for rest in (True, False):                                 # a walk does not wait for rest
            it = self.tick(-40.0, 11.0, rest=rest)                 # 2.5 px right of the vine, room 3.2 >= la 3
            self.assertEqual(it.action, "left")

    def test_a_hit_is_learned_only_at_rest(self):
        """review m1 (2026-12-04): the target compares the marker with the screen; while the character moves the
        whole-pixel marker lags, so a hit then is used to steer but never learned."""
        self.assertEqual((self.c._anchor_bs, self.c.anchor), ([], None))
        self.tick(-12.0, 11.0, rest=False)
        self.assertEqual(self.c._anchor_bs, [])
        self.tick(-12.0, 11.5, rest=True)
        self.assertEqual(len(self.c._anchor_bs), 1)

    def test_a_walk_without_room_becomes_a_tap(self):
        it = self.tick(-34.0, 11.0)                                # room 2.9 < la 3; from rest a tap reaches 1.2
        self.assertEqual(it.action, "tap_left")

    def test_a_tap_while_the_character_still_moves_waits(self):
        for d in (-12.0, +6.0, -34.0):                             # toward the end, away from it, a walk turned tap
            it = self.tick(d, 11.0, rest=False)
            self.assertEqual((it.state, it.action), ("TRAVEL", None), d)
            self.assertIn("settling", it.reason)
        self.assertIn("to the left end of platform 13", self.tick(-12.0, 11.0, rest=False).reason)

    def test_a_tap_at_rest_without_room_gives_up_the_leg(self):
        it = self.tick(-6.0, 11.0)                                 # room 1.1 < 1.2 at rest
        self.assertEqual(it.recovered, "abandoned")
        self.assertIn("without nearing the left end of platform 13", it.reason)

    def test_moves_away_from_the_end_are_never_bounded(self):
        it = self.tick(+6.0, 11.0)
        self.assertEqual(it.action, "tap_right")

    def test_the_press_window_comes_first(self):
        it = self.tick(-3.0, 11.0)
        self.assertEqual((it.state, it.action), ("CLIMB", "up+jump"))

    def test_the_press_waits_for_rest_too(self):
        it = self.tick(-3.0, 11.0, rest=False)
        self.assertEqual((it.state, it.action), ("TRAVEL", None))
        self.assertIn("jump-grab: standing still under rope 10", it.reason)

    def test_at_rest_reads_the_marker_and_the_last_move(self):
        c = self.c
        c.mxs, c.ys, c._last_walk = [105.5] * 3, [100.5] * 3, ("left", 10.0)
        self.assertTrue(c._at_rest(11.0))
        self.assertFalse(c._at_rest(10.2))                         # a move 0.2 s ago (< JG_SETTLE_S)
        c.mxs = [104.5, 105.5, 105.5]
        self.assertFalse(c._at_rest(11.0))                         # the marker moved within confirm_frames

    def test_unmeasured_speed_uses_the_turn_margin(self):
        self.c.walk_speed = self.c.walk_speed_steady = 0.0
        it = self.tick(-34.0, 11.0)                                # room 2.9 < la 3 at rest: no tap either
        self.assertEqual(it.recovered, "abandoned")


class TestNaturalUpEntriesUnchanged(unittest.TestCase):
    def test_the_up_entry_still_uses_only_the_confirmed_anchor_and_the_one_pixel_look(self):
        c = H.Run("104040001", next(l for l, _ in H.legs("104040001") if l.direction == "up"), 3.0, 0.0, 0).ctl
        c.cfg = C.replace(c.cfg, stand_jump_grab=False)
        leg = C.replace(c.leg, entry="up")
        c.leg = leg
        asked = []
        obs = SimpleNamespace(marker=(leg.x + 1 + 3.0, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                                   box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=leg.start, x=leg.x + 3.0, offset=(1, 1), height=H.HEIGHT)
        c._anchor_key, c._anchor_bs = (leg, 1, 1), [1.0, 1.1]          # provisional hits exist, no confirmed anchor
        it = c._travel(obs, loc, 11.0, fine=lambda probe: asked.append(probe) or None)
        self.assertEqual(asked, [])                                   # 3 px away: not asked (|dx| > 1.0)
        self.assertIn("walking to rope", it.reason)
        self.assertIn("(-48 px)", it.reason)                          # the bare prior: provisional not used


if __name__ == "__main__":
    unittest.main()
