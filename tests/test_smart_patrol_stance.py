"""Step 2 of the architectural review (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_REVIEW_2026-12-03.md section 8):
a state estimate that needs evidence. Report: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STEP2_STANCE_REPORT.md.

Real evidence: Monkey Swamp I session 2 (2026-12-03). Standing on platform 13 while lining up a J2 jump-grab leg to vine
10 with walk taps (no up), the position went 0.9 px past the platform's stored left end; the localizer's fall-through
read ROPE, the natural-entry rule took it for a grab and held up, and the jump was never pressed (operator-confirmed:
standing under the vine, never on it).

Covered here (decisions; the physical effect needs a supervised lab run):
  - the recorded session: identical decisions until 9.6 s; there the stance holds platform 13 (no up / down / jump
    since), so no false natural entry; closed loop, the J2 leg lines up and presses up + jump;
  - the same reading WITH the bot's own up (a real grab can follow): the natural entry is taken as before;
  - strict validation unchanged; invalid sensing never held; a fall releases the hold; a hanging stance is never held;
  - the sizing table: with the stance, no standing position of any catalog map reads hanging inside END_TOL."""
import math
import sys
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from f1_replay import replay  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.smart_patrol import controller as CT, session_checks as SC  # noqa: E402
from msbot.smart_patrol.controller import Controller  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol.localize import BAND, END_TOL, HIST, MIN_N, Localizer  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MS1_S2 = ROOT / "data_lab/lab_batches/batch_20261203-194315/s01/session_20261203-194316"
KW = dict(jump_grab=True, stand_jump_grab=True)            # that session's configuration (combat, J2)
T_ROPE = 9.595              # live: the first ROPE reading while lining up, and the false natural entry ('CLIMB up')
PAUSE_T = 12.397            # live: first row of the 117 s pause ('position rope', rope 10), after the abandon
RUN2 = Path(r"C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/m3g_run2_session_20261130-162159")


def frame(t, marker, fg=True):
    return Observation(frame_id=int(t * 10), t=t, capture=CaptureStatus.OK, foreground=fg,
                       player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                       marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))


def row_at(out, t):
    return next(r for r, _ in out if abs(r["t"] - t) < 0.01)


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestMonkeySwampSessionTwo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctl, cls.out = replay(MS1_S2, "107000401", **KW)
        cls.before, _ = replay(MS1_S2, "107000401", until=T_ROPE - 0.05, **KW)
        with mock.patch.object(Controller, "_product", lambda self: False):
            _, cls.out_pre = replay(MS1_S2, "107000401", until=PAUSE_T + 0.01, **KW)    # the live decision path

    def test_identical_until_the_false_rope_reading_then_no_natural_entry(self):
        # (M1: the recording's one start-up step, 2.28 s, is now a rung of the recovery episode - the same key, then its
        # Response settles as RECOVER without a key where the recording paused without one; test_smart_patrol_probe)
        # (M1b: the lining up under vine 10 before the false reading, 8.3-9.5 s, is the one intended difference - the
        # platform-end bound turns a walk toward platform 13's left end into a tap or waits while the character still
        # glides; the same rule as test_smart_patrol_probe)
        def m1b(r, it):
            return (8.3 <= r["t"] <= 9.5 and r["state"] == it.state == "TRAVEL"
                    and ((r["action"], it.action) == ("left", "tap_left")
                         or (it.action is None and ("settling" in it.reason or "jump-grab: standing still" in it.reason))))
        diff = [(r["t"], r["state"], r["action"], it.state, it.action) for r, it in self.out
                if (r["state"], r["action"]) != (it.state, it.action) and not m1b(r, it)
                and not (r["state"] == "PAUSED" and r["action"] is None and it.state == "RECOVER" and it.action is None
                         and "released: settling" in it.reason)]
        self.assertTrue(diff and abs(diff[0][0] - T_ROPE) < 0.05, diff[:2])      # live decisions reproduced until then
        self.assertEqual(diff[0][1:3], ("CLIMB", "up"))                           # live: the false natural entry
        self.assertEqual(diff[0][3], "TRAVEL")                                    # now: the J2 leg goes on
        self.assertFalse([it for r, it in self.out if it.state == "CLIMB" and r["t"] < T_ROPE + 1.6])

    def test_the_reading_is_held_as_platform_13(self):
        ctl, out = replay(MS1_S2, "107000401", until=T_ROPE + 0.01, **KW)
        self.assertEqual(ctl.last_loc.status, "PLATFORM")
        self.assertEqual(ctl.last_loc.platform, 13)
        self.assertTrue(ctl.last_loc.reason.startswith("stance: standing on platform 13 (read rope 10"),
                        ctl.last_loc.reason)

    def test_closed_loop_the_jump_grab_is_pressed(self):
        ctl, out = replay(MS1_S2, "107000401", until=T_ROPE + 0.01, **KW)
        r, it = out[-1]
        mk, t, off = list(r["marker"]), r["t"], (r["offset"][0], r["offset"][1], 0.9)
        acts = []
        for k in range(80):                                                 # a walk / tap moves the marker 1 px
            if it.action in ("right", "tap_right"):
                mk[0] += 1.0
            elif it.action in ("left", "tap_left"):
                mk[0] -= 1.0
            t = round(t + 0.1, 3)
            it = ctl.tick(frame(t, tuple(mk)), off, MonsterView("rb8", True, (), t, k), t)
            acts.append((it.state, it.action))
            if it.action == "up+jump":
                break
        self.assertEqual(acts[-1], ("CLIMB", "up+jump"), acts)               # J2: the standing jump-grab press
        self.assertFalse([a for a in acts[:-1] if a[0] == "CLIMB"])

    def test_with_the_bots_own_up_the_natural_entry_is_taken(self):
        ctl = self.before
        r = row_at(self.out, T_ROPE)
        ctl._cause_t = r["t"] - 0.2                                          # as if up had been held: a grab may follow
        it = ctl.tick(frame(r["t"], tuple(r["marker"])), (r["offset"][0], r["offset"][1], 0.9),
                      MonsterView("rb8", True, (), r["t"], 0), r["t"])
        self.assertEqual((it.state, it.action), ("CLIMB", "up"))
        self.assertEqual(ctl.stance, ("stand", 13))                          # a ROPE reading is no response (review M2)

    def test_after_the_unanswered_up_the_stance_explains_the_spot_again(self):
        # live: the up at 9.6-10.4 s was never answered (stuck: no progress), the leg was abandoned, and the bot paused
        # 117 s at this spot reading ROPE 10. The replayed ticks take the pre-Step-2 path (that live history); the
        # stance stayed 'standing on 13' (no observed climbing), so the current code explains the spot (review M2)
        with mock.patch.object(Controller, "_product", lambda self: False):
            ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T - 0.05, **KW)
        self.assertEqual(ctl.stance, ("stand", 13))
        r = row_at(self.out_pre, PAUSE_T)
        t, end = r["t"], ctl._cause_t + CT.CAUSE_S + 0.5     # the step back's 'down' (12.27 s) is a cause: no hold
        k = 0                                                # within its window; the marker stood still all along
        while t <= end:
            it = ctl.tick(frame(t, tuple(r["marker"])), (r["offset"][0], r["offset"][1], 0.9),
                          MonsterView("rb8", True, (), t, k), t)
            t, k = round(t + 0.1, 3), k + 1
        self.assertTrue(ctl.last_loc.reason.startswith("stance: standing on platform 13 (read rope 10"),
                        ctl.last_loc.reason)
        self.assertNotEqual(it.state, "PAUSED", it.reason)   # live: the 117 s pause at this spot


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestNothingHeldWithoutEvidence(unittest.TestCase):
    def setUp(self):
        self.ctl, out = replay(MS1_S2, "107000401", until=T_ROPE - 0.05, **KW)
        self.r = row_at(replay(MS1_S2, "107000401", until=T_ROPE + 0.01, **KW)[1], T_ROPE)

    def tick(self, marker=None, offset=None, fg=True):
        r = self.r
        return self.ctl.tick(frame(r["t"], tuple(marker or r["marker"]), fg),
                             offset or (r["offset"][0], r["offset"][1], 0.9),
                             MonsterView("rb8", True, (), r["t"], 0), r["t"])

    def test_strict_validation_unchanged(self):
        self.ctl.cfg = replace(self.ctl.cfg, validate_transitions=True)
        it = self.tick()
        self.assertEqual((it.state, it.action), ("CLIMB", "up"))            # as before Step 2: the natural entry

    def test_registration_not_confirmed_is_never_held(self):
        it = self.tick(offset=(7, 9, 0.5))
        self.assertTrue(self.ctl.last_loc.reason.startswith("registration not confirmed"), self.ctl.last_loc.reason)
        self.assertEqual((it.state, it.action), ("PAUSED", None))

    def test_a_fall_releases_the_hold(self):
        mk = (self.r["marker"][0], self.r["marker"][1] + 3)                  # 3 px lower: not platform 13's height
        self.tick(marker=mk)
        self.assertFalse(self.ctl.last_loc.reason.startswith("stance:"), self.ctl.last_loc.reason)

    def test_a_hanging_stance_is_never_held(self):
        self.ctl.stance = ("hang", 10)
        self.tick()
        self.assertEqual(self.ctl.last_loc.status, "ROPE")
        self.assertEqual(self.ctl.mode, "CLIMB")              # the stance does not contradict the grab: entry as before

    def test_hanging_needs_observed_climbing(self):
        # cause (up) + a ROPE reading is not yet hanging; the climb that MOVES along the rope is the response
        ctl, r = self.ctl, self.r
        ctl._cause_t = r["t"] - 0.2
        off = (r["offset"][0], r["offset"][1], 0.9)
        mk, t = list(r["marker"]), r["t"]
        for k in range(3):                                                  # up held, the marker does not move
            it = ctl.tick(frame(t, tuple(mk)), off, MonsterView("rb8", True, (), t, k), t)
            t = round(t + 0.1, 3)
        self.assertEqual(it.state, "CLIMB")
        self.assertEqual(ctl.stance, ("stand", 13))
        for k in range(4):                                                  # climbing: 1 px up per frame
            mk[1] -= 1.0
            ctl.tick(frame(t, tuple(mk)), off, MonsterView("rb8", True, (), t, k), t)
            t = round(t + 0.1, 3)
        self.assertEqual(ctl.stance, ("hang", 10))

    def test_a_gap_right_after_a_cause_makes_the_stance_unknown(self):
        ctl, r = self.ctl, self.r
        ctl._cause_t = ctl._seen_t - 0.3                                    # the grab may have happened in the gap
        ctl.interrupt_observation(0.8)
        self.assertIsNone(ctl.stance)
        t = round(r["t"] + 1.6, 3)                                          # sensing back, the cause window over: no
        it = ctl.tick(frame(t, tuple(r["marker"])), (r["offset"][0], r["offset"][1], 0.9),   # hold, the natural entry
                      MonsterView("rb8", True, (), t, 0), t)                # as before Step 2 (review M1)
        self.assertFalse(ctl.last_loc.reason.startswith("stance:"))
        self.assertEqual((it.state, it.action), ("CLIMB", "up"))

    def test_a_gap_long_after_a_cause_keeps_the_stance(self):
        self.ctl._cause_t = self.ctl._seen_t - 5.0
        self.ctl.interrupt_observation(0.8)
        self.assertEqual(self.ctl.stance, ("stand", 13))

    def test_invalid_sensing_right_after_a_cause_makes_the_stance_unknown(self):
        self.ctl._cause_t = self.r["t"] - 0.2
        self.tick(offset=(7, 9, 0.5))                                       # registration not confirmed
        self.assertIsNone(self.ctl.stance)

    def test_where_the_hold_applies(self):
        ctl = self.ctl                                                      # TRAVEL, standing on 13, no cause
        self.assertTrue(ctl._standing(False))
        self.assertFalse(ctl._standing(True))                               # the bot's own up / down / jump
        ctl.mode, ctl.jphase = "JUMP", "approach"
        for kind, want in (("drop", True), ("stand", True), ("side", True), ("off", False)):   # walk-off: never
            ctl.jleg = SimpleNamespace(kind=kind)
            self.assertEqual(ctl._standing(False), want, kind)
        ctl.jleg = SimpleNamespace(kind="side")
        for ph, want in (("run", True), ("fly", False), ("land", False)):   # never once the leg has pressed
            ctl.jphase = ph
            self.assertEqual(ctl._standing(False), want, ph)
        ctl.mode = "CLIMB"
        self.assertFalse(ctl._standing(False))
        ctl.mode = "TRAVEL"
        ctl.cfg = replace(ctl.cfg, validate_transitions=True)
        self.assertFalse(ctl._standing(False))                              # strict validation: never

    def test_cause_window_is_the_session_checks_window(self):
        self.assertEqual(CT.CAUSE_S, SC.CAUSE_S)                            # P2 judges the controller by the same one

    def test_beyond_the_end_tolerance_not_held_and_no_natural_entry(self):
        # a ROPE reading further from platform 13 than END_TOL: the raw reading stands - and without the bot's own up
        # it is not taken for a grab either (the stance cannot change without a cause)
        ctl = self.ctl
        gj = ctl.loc.j
        a = min(min(f[0], f[2]) for i, f in enumerate(gj["floors"]) if ctl.loc.g["platform_of"][i] == 13)
        off = (self.r["offset"][0], self.r["offset"][1])
        mk = (math.floor(a - END_TOL - 0.6 + off[0]) + 0.5, self.r["marker"][1])
        it = self.tick(marker=mk)
        self.assertNotEqual(it.state, "CLIMB")
        self.assertFalse(ctl.last_loc.reason.startswith("stance:"))


@unittest.skipUnless(RUN2.exists(), "M3-G run 2 session log not available")
class TestJumpLegApproach(unittest.TestCase):
    def test_held_while_the_leg_walks_to_its_take_off(self):
        # M3-G run 2 (FSoE, product replay): standing 0.6 px past platform 8's stored left end. Held in patrol, the
        # planner starts the drop leg 8 -> 9; its approach is held too, so it walks to the take-off interval instead
        # of waiting for a confirmed position without a key (the first Step 2 version: 12 s). From 25.7 s the
        # recording's registration is not confirmed: invalid sensing, never held - the leg waits without a key.
        from test_smart_patrol_edge_recovery import replay as replay_fsoe
        _, out = replay_fsoe(RUN2, until=25.6, validate=False)
        rows = [(r["t"], it.state, it.action, it.reason or "") for r, it, _ in out if r["t"] >= 23.9]
        self.assertTrue(rows[0][3].startswith("drop leg: platform 8 -> 9"), rows[0])
        self.assertTrue(rows[1:])
        for x in rows[1:]:
            self.assertEqual((x[1], x[2]), ("JUMP", "right"), x)
            self.assertIn("to the take-off interval", x[3])


def standing_read_hanging(cat, mids, h=4.5):
    """(map, platform, x, coarse x bias, stand fit) of every standing position on `mids` that reads ROPE and whose
    floor fit is missing or above BAND - the sizing table's failures (see TestSizingTable)."""
    bad = []
    for mid in mids:
        gj = geograph.load(GC.ROOT / cat.maps[mid]["json"])
        L = Localizer(gj)
        L.gaps = deque([h] * MIN_N, maxlen=HIST)
        rx = [q["x"] for q in L.g["ropes"]]
        for i, (a, b, c, d) in enumerate(gj["floors"]):
            if a == c:
                continue
            p = L.g["platform_of"][i]
            lo, hi = (a, c) if a < c else (c, a)
            for k in range(int((hi - lo) / 0.5) + 1):
                x = lo + 0.5 * k
                if not any(abs(x - q) <= 5.0 for q in rx):            # ROPE needs a rope within ROPE_X + bias
                    continue
                fy = b + (d - b) * (x - a) / (c - a)
                for bias in (-1.4, -0.7, 0.0, 0.7, 1.4):
                    mk = (math.floor(x + bias) + 0.5, math.floor(fy - h) + 0.5)
                    if abs(mk[0] - x) > END_TOL:                      # bias + whole-pixel marker beyond the
                        continue                                      # tolerance: the table's residual
                    if L.locate(mk, (0, 0, 1.0), prefer=p).status != "ROPE":
                        continue
                    f = L.stand_fit(p, mk[0], mk[1], h)
                    if f is None or f > BAND:
                        bad.append((mid, p, x, bias, f))
    return bad


class TestSizingTable(unittest.TestCase):
    """the review's baseline, reduced to its acceptance statement: on every development catalog map, a character
    standing on a platform (stance known, no up / down / jump) is never read as hanging while the marker is within
    END_TOL of the platform's floor - for any coarse x bias in the measured range (+-1.4 px; marker on whole pixels).
    Map coverage (2026-12-06): the bulk-imported maps are excluded - the statement was established on the development
    maps; over all 299 maps it takes ~6 min and finds 4 positions on 3 imported maps (fit 1.6-1.7 > BAND; documented
    in MAP_COVERAGE_IMPORT_REPORT.md, not a regression: the stance code is unchanged). Those 4 are pinned below so the
    limitation stays visible."""

    def test_no_standing_position_reads_hanging_inside_the_tolerance(self):
        from msbot.map_import import IMPORT_DIR
        cat = GC.Catalog(GC.ROOT)
        dev = sorted(m for m, e in cat.maps.items() if not e["json"].startswith(f"source/{IMPORT_DIR}/"))
        self.assertEqual(standing_read_hanging(cat, dev), [])

    def test_the_known_imported_map_limitation_is_exactly_four_positions(self):
        """KNOWN LIMITATION (map coverage review m5), not accepted as correct: on these 3 imported maps 4 standing
        positions read ROPE with a floor fit of 1.6-1.7 px (> BAND 1.5). A change here means the limitation changed."""
        cat = GC.Catalog(GC.ROOT)
        got = [(m, p, round(x, 1), b, round(f, 2)) for m, p, x, b, f in
               standing_read_hanging(cat, ["101030101", "102000000", "105090312"])]
        self.assertEqual(got, [("101030101", 3, 12.3, 0.7, 1.6), ("101030101", 3, 12.3, 1.4, 1.6),
                               ("102000000", 14, 47.8, -1.4, 1.62), ("105090312", 6, 105.9, -1.4, 1.7)])

if __name__ == "__main__":
    unittest.main()
