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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
from f1_replay import replay  # noqa: E402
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


@unittest.skipUnless(MS1_S2.exists(), "Monkey Swamp I session 2 log not available")
class TestMonkeySwampSessionTwo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctl, cls.out = replay(MS1_S2, "107000401", **KW)

    def test_same_decisions_until_the_pause_then_a_probe_instead_of_silence(self):
        before = [(r["t"], r["state"], r["action"], it.state, it.action) for r, it in self.out
                  if r["t"] < PAUSE_T + 1.9 and (r["state"], r["action"]) != (it.state, it.action)]
        self.assertEqual(before, [])                                       # live decisions reproduced
        r, it = probes(self.out)[0]
        self.assertGreaterEqual(r["t"], PAUSE_T + SmartPatrolConfig().probe_after_s - 0.01)
        self.assertLess(r["t"], PAUSE_T + 3.0)
        self.assertEqual((it.state, it.action), ("RECOVER", "right"))       # toward platform 13
        self.assertIn("toward a spot the geometry explains", it.reason)

    def test_open_loop_bounded_then_a_functional_stop(self):
        # the recorded character never answers: every rung ends without movement, the cycles run out
        acts = {it.action for r, it in self.out if it.state == "RECOVER" and r["t"] >= PAUSE_T}
        self.assertTrue(acts <= KEYS, acts)                                  # never up, never a jump
        stop = [(r["t"], it.reason) for r, it in self.out if it.state == "LATCHED"]
        self.assertTrue(stop and "recovery exhausted (functional stop, not a safety stop)" in stop[0][1], stop)
        self.assertLess(stop[0][0], PAUSE_T + 40.0)                         # well before the 120 s watchdog
        cycles = SmartPatrolConfig().probe_cycles
        self.assertEqual(len(probes(self.out)), 3 * cycles)                 # walk, other walk, down - each cycle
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
        self.assertIn(seen[-1][0], ("SEARCH", "WAIT", "APPROACH", "TRAVEL"))  # normal activity again
        self.assertEqual((ctl._probe_cycle, ctl._probe_rung), (0, 0))        # the episode ended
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

    def test_registration_not_confirmed(self):
        its = self.tail(offset=(5, 9, 0.5))                                  # another offset, low score: not carried
        self.assertTrue(all(it.state == "PAUSED" and it.action is None for it in its))

    def test_no_marker(self):
        its = self.tail(marker=False)
        self.assertTrue(all(it.state == "PAUSED" and it.action is None for it in its))

    def test_game_not_in_front(self):
        its = self.tail(fg=False)
        self.assertFalse([it for it in its if it.recovered == "probe" or it.state == "LATCHED"])

    def test_strict_validation(self):
        ctl, out = replay(MS1_S2, "107000401", validate_transitions=True, **KW)
        self.assertFalse(probes(out))

    def test_positive_control(self):
        its = self.tail()
        self.assertTrue([it for it in its if it.recovered == "probe"])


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
        self.assertFalse([it for _, it, s in pr if it.action not in KEYS])   # never up / jump on the rope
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
        self.assertEqual(len(rec), 3 * MOVE.probe_cycles)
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
