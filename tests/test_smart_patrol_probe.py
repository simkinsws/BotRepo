"""Step 1 of the architectural review (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_REVIEW_2026-12-03.md):
a navigation pause with VALID sensing never ends in silence (product mode).

Real evidence: Monkey Swamp I session 2 (2026-12-03). Standing on platform 13 just past its stored left end, next to
vine 10, the localizer read ROPE; after the abandoned climb and the one step back the bot paused 117 s without a key until
the 120 s no-progress stop. The operator confirmed: standing under the vine, not hanging on it.

Covered here (decisions; the physical effect needs a supervised lab run):
  - the recorded session: identical decisions up to the pause, then a bounded probe toward the spot the geometry explains;
    with a character that answers the walk, the platform is confirmed again (recovered) and the episode ends;
  - open loop (nothing answers): bounded probes, then a FUNCTIONAL stop - never a silent pause, never 'up' or a jump;
  - invalid sensing (registration not confirmed, no marker, the game not in front) and strict validation: no key;
  - hanging on a rope that answers only 'down' (closed-loop mock): down, then recovered; stuck both ways: bounded stop;
  - the session-log checks P1 (silent pause), P2 (climbing without a cause) and the episode outcomes."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
from f1_replay import replay as _replay  # noqa: E402
from unittest import mock  # noqa: E402
from msbot.smart_patrol.controller import Controller  # noqa: E402


def replay(*a, **k):
    """Step 2 (test_smart_patrol_stance) holds platform 13 at this recording's ambiguous spot, so the false natural
    entry and the 117 s pause these Step 1 tests need no longer arise in it. The REPLAYED ticks therefore run on the
    pre-Step-2 decision path (the stance's product-mode seam off, a test-only patch). Afterwards the stance is set
    UNKNOWN (as after a sensing gap), so it cannot explain the spot: the ticks a test sends next run the current code,
    Step 1 included, with no hold - the situation Step 1 must still handle."""
    with mock.patch.object(Controller, "_product", lambda self: False):
        ctl, out = _replay(*a, **k)
    ctl.stance = None
    return ctl, out
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol.controller import SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402
from test_smart_patrol_recovery_unified import MAP, MOVE, SEED, blocked_rope, run  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MS1_S2 = ROOT / "data_lab/lab_batches/batch_20261203-194315/s01/session_20261203-194316"
B1_S1 = ROOT / "data_lab/lab_batches/batch_20261203-142438/s01/session_20261203-142440"
PAUSE_T = 12.397          # MS1 session 2: first row of the 117 s pause ('position rope', rope 10)
KW = dict(jump_grab=True, stand_jump_grab=True)            # that session's configuration (combat, J2)
KEYS = {"left", "right", "down"}


def frame(t, marker, fg=True):
    return Observation(frame_id=int(t * 10), t=t, capture=CaptureStatus.OK, foreground=fg,
                       player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                       marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))


def probes(out):
    return [(r, it) for r, it in out if it.recovered == "probe"]


def settling(it):
    """M1 (ARCHITECTURE_DECISION_2026-12-04.md section 8 step 6): after a rung's key is released, the recovery episode
    waits for its Response to settle - a RECOVER tick WITHOUT a key (the former code paused without a key there)."""
    return it.state == "RECOVER" and it.action is None and "released: settling" in it.reason


def in_rung(ctl):
    """a rung of the recovery episode has started and its Response is not judged yet"""
    return ctl.episode is not None and ctl.episode.resp is not None


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestMonkeySwampSessionTwo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctl, cls.out = replay(MS1_S2, "107000401", **KW)

    def test_same_decisions_until_the_pause_then_a_probe_instead_of_silence(self):
        # live decisions reproduced; the one start-up step of the recording (2.28 s) is now a rung of the recovery
        # episode: the same key, then its Response settles without a key where the recording paused without one
        # M1b (2026-12-04): the lining up under vine 10 (1.2 px from platform 13's left end, 8.3-9.5 s) is the one
        # intended difference - the platform-end bound turns a walk toward that end into a tap or waits while the
        # character still glides, and the held screen target replaces the biased coarse prior
        def m1b(r, it):
            return (8.3 <= r["t"] <= 9.5 and r["state"] == it.state == "TRAVEL"
                    and ((r["action"], it.action) == ("left", "tap_left")
                         or (it.action is None and ("settling" in it.reason or "jump-grab: standing still" in it.reason))))
        r, it = probes(self.out)[0]
        # M2.1: the recording's step back (11.5-12.27 s, climbing back down vine 10) is the FIRST rung of the one
        # recovery episode (its keys and reasons as live); after its Response settles the probe follows in the SAME
        # episode as its cycle 2 - no second opening wait of probe_after_s (before: a fresh episode at the pause + 2 s)
        before = [(q["t"], q["state"], q["action"], i.state, i.action) for q, i in self.out
                  if q["t"] < r["t"] and (q["state"], q["action"]) != (i.state, i.action)
                  and not (q["state"] == "PAUSED" and q["action"] is None and settling(i)) and not m1b(q, i)]
        self.assertEqual(before, [])
        self.assertTrue([q for q, i in self.out if m1b(q, i) and (q["action"], i.action) != (None, None)])
        self.assertEqual([q["t"] for q, i in self.out if q["t"] < PAUSE_T and settling(i)], [2.578, 2.679, 2.783])
        steps = [(q["t"], i.action) for q, i in self.out if i.recovered == "step back"]
        self.assertEqual([a for _, a in steps], ["down"])                  # the live step back, unchanged
        self.assertGreater(r["t"], PAUSE_T)
        self.assertLess(r["t"], PAUSE_T + SmartPatrolConfig().probe_after_s)
        self.assertTrue(it.reason.startswith("probe 2.1:"), it.reason)     # cycle 2 of the step back's episode
        self.assertEqual((it.state, it.action), ("RECOVER", "right"))       # toward platform 13
        self.assertIn("toward a spot the geometry explains", it.reason)

    def test_open_loop_bounded_then_a_functional_stop(self):
        # the recorded character never answers: every rung ends without movement, the cycles run out
        acts = {it.action for r, it in self.out if it.state == "RECOVER" and r["t"] >= PAUSE_T}
        self.assertTrue(acts <= KEYS | {None}, acts)                         # never up, never a jump (None: settling)
        stop = [(r["t"], it.reason) for r, it in self.out if it.state == "LATCHED"]
        self.assertTrue(stop and "recovery exhausted (functional stop, not a safety stop)" in stop[0][1], stop)
        self.assertLess(stop[0][0], PAUSE_T + 40.0)                         # well before the 120 s watchdog
        cycles = SmartPatrolConfig().probe_cycles
        # walk, other walk, down - each cycle; M2.1: ONE budget - the step back (climb back) before the pause was
        # cycle 1 of the same episode (before: a fresh budget of probe_cycles after it)
        self.assertEqual(len(probes(self.out)), 3 * (cycles - 1))
        self.assertEqual(len([it for r, it in self.out if it.recovered == "step back"]), 1)
        silent, t0 = 0.0, None                                              # no silent stretch beyond one wait
        for r, it in self.out:
            if r["t"] < PAUSE_T or it.state == "LATCHED":
                continue
            if it.state == "PAUSED":
                t0 = r["t"] if t0 is None else t0; silent = max(silent, r["t"] - t0)
            else:
                t0 = None
        self.assertLess(silent, SmartPatrolConfig().probe_after_s + 0.5)

    def test_a_character_that_answers_the_walk_is_recovered(self):
        ctl, out = replay(MS1_S2, "107000401", until=probes(self.out)[0][0]["t"], **KW)
        r, it = out[-1]
        self.assertEqual(it.recovered, "probe")
        mk, t, act, seen = list(r["marker"]), r["t"], it.action, []
        for k in range(30):                                                 # closed loop: a walk moves the marker
            t = round(t + 0.1, 3)
            if act == "right":
                mk[0] = r["marker"][0] + 1.0
            it = ctl.tick(frame(t, tuple(mk)), (r["offset"][0], r["offset"][1], 0.9),
                          MonsterView("rb8", True, (), t, k), t)              # a fresh picture without monsters
            act = it.action; seen.append((it.state, it.action))
        self.assertEqual(ctl.platform, 13)
        # normal activity again (M1b: after the late grab missed, the held screen target of vine 10 - measured at
        # 9.1-9.3 s, same leg and registration offset - puts the character under the vine, so the standing jump-grab
        # follows; before M1b the biased coarse prior kept it tapping right)
        self.assertIn(seen[-1][0], ("SEARCH", "WAIT", "APPROACH", "TRAVEL", "CLIMB"))
        self.assertIsNone(ctl.episode)                                      # the episode ended
        self.assertIsNone(ctl.latched)

    def test_session_log_checks(self):
        rc = SC.recovery(SC._rows(MS1_S2 / "session.jsonl"))
        self.assertEqual(len(rc["silent_pauses"]), 1)
        self.assertGreater(rc["silent_pauses"][0]["seconds"], 100)
        self.assertEqual([c["t"] for c in rc["climbing_without_cause"]], [9.595])
        last = rc["episodes"][-1]
        self.assertEqual((last["outcome"], last["sensing"], last["end"]), ("stopped", "valid", "no progress for 120 s"))


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestNoProbeWithoutValidSensing(unittest.TestCase):
    """the distinction kept: invalid sensing pauses without a key, however long; strict validation is unchanged."""

    def tail(self, cfg_kw=None, offset=None, marker=True, fg=True):
        ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T, **{**KW, **(cfg_kw or {})})
        r = out[-1][0]
        off = offset or (r["offset"][0], r["offset"][1], 0.9)
        return [ctl.tick(frame(PAUSE_T + 0.1 * k, tuple(r["marker"]) if marker else None, fg), off, None,
                         PAUSE_T + 0.1 * k) for k in range(1, 300)]

    # M2.1: the replayed step back (a rung of the one episode since M2.1) settles first - RECOVER without a key
    def test_registration_not_confirmed(self):
        its = self.tail(offset=(5, 9, 0.5))                                  # another offset, low score: not carried
        self.assertTrue(all((it.state == "PAUSED" or settling(it)) and it.action is None for it in its))
        self.assertEqual(its[-1].state, "PAUSED")

    def test_no_marker(self):
        its = self.tail(marker=False)
        self.assertTrue(all((it.state == "PAUSED" or settling(it)) and it.action is None for it in its))
        self.assertEqual(its[-1].state, "PAUSED")

    def test_game_not_in_front(self):
        its = self.tail(fg=False)
        self.assertFalse([it for it in its if it.recovered == "probe" or it.state == "LATCHED"])

    def test_strict_validation(self):
        # (a strict replay latches at the stuck climb and never reaches the pause, review: vacuous) - the same pause,
        # with strict validation switched on at it
        ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T, **KW)
        ctl.cfg = replace(ctl.cfg, validate_transitions=True)
        r = out[-1][0]
        its = [ctl.tick(frame(PAUSE_T + 0.1 * k, tuple(r["marker"])), (r["offset"][0], r["offset"][1], 0.9), None,
                        PAUSE_T + 0.1 * k) for k in range(1, 300)]
        self.assertTrue(all(it.state == "PAUSED" and it.action is None for it in its))

    def test_positive_control(self):
        its = self.tail()
        self.assertTrue([it for it in its if it.recovered == "probe"])

    @staticmethod
    def until_probe(ctl, t, mk, off, old=None):
        for _ in range(100):                                               # bounded: a probe within 10 s of pause
            t = round(t + 0.1, 3); ctl.tick(frame(t, mk), off, None, t)
            if (in_rung(ctl) and ctl.episode.resp is not old               # a NEW rung (not the settling one) - a
                    and ctl.episode.act[0] == "pause"):                    # PROBE (M2.1: the replayed step back is a
                return t                                                   # rung of the same episode too)
        raise AssertionError("no probe started")

    def test_a_probe_in_progress_ends_on_invalid_sensing_and_counts(self):
        ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T, **KW)
        r = out[-1][0]; off = (r["offset"][0], r["offset"][1], 0.9); mk = tuple(r["marker"])
        t = self.until_probe(ctl, PAUSE_T, mk, off)
        c0 = ctl.episode.cycles
        for n, bad in enumerate(("background", "registration")):
            resp = ctl.episode.resp
            t = round(t + 0.1, 3)
            if bad == "background":
                it = ctl.tick(frame(t, mk, fg=False), off, None, t)
            else:
                it = ctl.tick(frame(t, mk), (7, 9, 0.5), None, t)          # another offset, low score: not carried
            self.assertIsNone(it.action, bad)                                # the key is released at once
            self.assertFalse(resp.valid, bad)                                # the rung lost its evidence
            self.assertNotEqual(resp.phase, "acting", bad)
            t = self.until_probe(ctl, t, mk, off, resp)                    # the next rung after a valid pause
            self.assertEqual(resp.result, "unknown", bad)                    # never read as 'no movement' (M1 1.3)
            self.assertIsNot(ctl.episode.resp, resp, bad)                    # the rung is used up
            # ... and it COUNTS (review SF3, the bound): the first 'unknown' uses the walk's one repeat, the second
            # closes the cycle - interruptions can never repeat a rung without a bound
            self.assertEqual((ctl.episode.retried, ctl.episode.cycles), ((True, c0), (False, c0 + 1))[n], bad)

    def test_a_frame_gap_uses_up_the_rung(self):
        ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T, **KW)
        r = out[-1][0]; off = (r["offset"][0], r["offset"][1], 0.9); mk = tuple(r["marker"])
        t = self.until_probe(ctl, PAUSE_T, mk, off)
        resp, c0 = ctl.episode.resp, ctl.episode.cycles
        ctl.interrupt_observation()                                        # the executor: stale / character missing
        self.assertFalse(resp.valid)                                       # the rung lost its evidence: 'unknown'
        self.assertNotEqual(resp.phase, "acting")                          # its key counts as released
        self.until_probe(ctl, t, mk, off, resp)                            # the next rung after a valid pause
        self.assertEqual(resp.result, "unknown")
        self.assertEqual((ctl.episode.retried, ctl.episode.cycles), (True, c0))   # the gap used the one repeat (SF3)

    def test_no_step_back_after_a_probe_in_the_episode(self):
        its = self.tail()
        k = next(i for i, it in enumerate(its) if it.recovered == "probe")
        self.assertFalse([it for it in its[k:] if it.recovered == "step back"])

    def test_a_one_pixel_flicker_does_not_prevent_the_probe_or_its_bound(self):
        ctl, out = replay(MS1_S2, "107000401", until=PAUSE_T, **KW)
        r = out[-1][0]; off = (r["offset"][0], r["offset"][1], 0.9)
        # (vertical: a horizontal flicker would step onto platform 13's end, 0.9 px away, and be a real reading)
        its = [ctl.tick(frame(PAUSE_T + 0.1 * k, (r["marker"][0], r["marker"][1] + (k % 2))), off, None,
                        PAUSE_T + 0.1 * k) for k in range(1, 600)]
        self.assertTrue([it for it in its if it.recovered == "probe"])
        self.assertTrue([it for it in its if it.state == "LATCHED" and it.reason.startswith("recovery exhausted")])


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestLabLabels(unittest.TestCase):
    """the batch still stops on the functional stop (D69: any blocker -> stop, notify), but never calls it a safety
    stop - neither in its report nor in the phone text."""

    def test_batch_and_phone(self):
        from tools import lab_batch, lab_notify
        end = "recovery exhausted (functional stop, not a safety stop): position rope still unexplained"
        why = lab_batch.stop_reason(dict(session=1, killed=False, end=end, live=True, gate=None, returncode=0),
                                    True, 0)
        self.assertTrue(why and "functional stop" in why and "safety / unexpected" not in why, why)
        msg = lab_notify.batch_message(why)
        self.assertIn("functional stop - recovery exhausted, not a safety stop", msg)
        self.assertNotIn("safety / unexpected", msg)


FREEZES = ["dry_session_20261130-084846_knockback", "m3g_run3b_operator_session_20261130-165109",
           "m3g_run3c_operator_session_20261130-165138", "run10b_ladder_hang_start_session_20261201-063926",
           "run10c_rope_hang_start_session_20261201-064020"]
OUT = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out")


@unittest.skipUnless(all((OUT / f / "session.jsonl").exists() for f in FREEZES), "recorded freeze logs not available")
class TestSilentPauseCheckOnTheRecordedFreezes(unittest.TestCase):
    def test_every_recorded_valid_sensing_freeze_is_flagged(self):
        for f in FREEZES:
            rc = SC.recovery(SC._rows(OUT / f / "session.jsonl"))
            self.assertTrue(rc["silent_pauses"], f)
        rc = SC.recovery(SC._rows(OUT / "m3g_run4_product_session_20261130-193829" / "session.jsonl"))
        self.assertFalse(rc["silent_pauses"])                              # registration lost: invalid sensing
        self.assertIn(("stopped", "invalid"), {(e["outcome"], e["sensing"]) for e in rc["episodes"]})


class TestHangingOnARope(unittest.TestCase):
    """closed-loop mock (tests/smart_patrol_sim): an abandoned climb, then hanging on the rope."""

    def test_down_answers_recovered_without_up(self):
        def hook(k, g, ctl):                                                 # no step back: direction forgotten
            if ctl.abandoned is not None and ctl.mode == "FARM":
                ctl.abandoned = None
        g = S.SimGame(MAP, SEED); blocked_rope(g, both=False)                 # only the leg's own direction blocked
        ctl, out = run(MOVE, g, 60, hook=hook)
        pr = [(t, it, s) for t, it, s in out if it.recovered == "probe" or (it.state == "RECOVER" and s.rope is not None)]
        self.assertTrue(pr)
        self.assertFalse([it for _, it, s in pr if it.action not in KEYS | {None}])   # never up / jump on the rope
        down = [t for t, it, s in out if it.state == "RECOVER" and it.action == "down"]
        self.assertTrue(down)
        t_off = next(t for t, it, s in out if t > down[0] and s.rope is None)  # it left the rope
        self.assertLess(t_off - down[0], 10.0)
        self.assertFalse([it for _, it, _ in out if it.state == "LATCHED"])
        self.assertTrue([it for t, it, _ in out if t > t_off and it.state in ("SEARCH", "WAIT", "TRAVEL", "CLIMB")])

    def test_stuck_both_ways_bounded_then_a_functional_stop(self):
        g = S.SimGame(MAP, SEED); blocked_rope(g, both=True)
        ctl, out = run(MOVE, g, 90)
        self.assertTrue("recovery exhausted (functional stop, not a safety stop)" in (ctl.latched or ""), ctl.latched)
        rec = [it for _, it, _ in out if it.recovered == "probe"]
        # M2.1: ONE budget - the step back (the climb back after the abandoned climb) is cycle 1 of the same episode
        self.assertEqual(len(rec), 3 * (MOVE.probe_cycles - 1))
        self.assertEqual(len([it for _, it, _ in out if it.recovered == "step back"]), 1)
        self.assertFalse([it for _, it, _ in out if it.recovered == "probe" and it.action not in KEYS])


class TestStartUpCalibrationNotInterrupted(unittest.TestCase):
    def test_open_ground_start(self):
        for seed in range(4):
            g = S.SimGame(MAP, seed)
            ctl, out = run(MOVE, g, 12)
            self.assertFalse([it for _, it, _ in out if it.recovered == "probe"], seed)
            self.assertIsNotNone(ctl.platform, seed)


@unittest.skipUnless(B1_S1.exists(), "B1 session 1 log not available")
class TestChecksOnAnOrdinarySession(unittest.TestCase):
    def test_no_flags(self):
        rc = SC.recovery(SC._rows(B1_S1 / "session.jsonl"))
        self.assertEqual((rc["silent_pauses"], rc["climbing_without_cause"]), ([], []))
        self.assertEqual(rc["outcomes"]["stopped"], 0)


if __name__ == "__main__":
    unittest.main()
