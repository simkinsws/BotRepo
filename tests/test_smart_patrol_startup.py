"""Arbitrary-position start-up (roadmap step 3, user-approved 2026-11-30; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/STARTUP_PROPOSAL.md).

Real evidence: 22 recorded open-ground starts calibrate in ~2 s (unchanged). Starts where the unchanged height
calibration can never sample stayed paused for good: a platform EDGE (run 8 start 1, FSoE: the marker 1.1 px beyond
platform 15's stored end), NEXT TO a rope / ladder (O3 run B2, Ant Tunnel I: ladder 3 at 2.1 px), ON a rope, a floor
piece at the marker's height (mock Land of Wild Boar seed 2). Rule (M1, C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
ARCHITECTURE_DECISION_2026-12-04.md section 8; it replaced Controller._startup_step and its startup_steps budget):
after startup_wait_s without a sample (fresh frames, registration CONFIRMED, marker still) ONE recovery episode opens
(Controller._recover): walk toward the nearest spot where the calibration rule would sample, then the other way; 'down'
only after both walks answered 'none' at the same spot on a verified rope, once per episode (M1 completion: no floor
below the marker is not evidence of hanging, so the former first-rung climb-down is gone). No rung starts while the
calibration takes samples. Each rung waits for its Response to settle; probe_cycles cycles, then the functional stop.
Replays check decisions only (open loop); the physical start needs supervised validation."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.localize import H_MAX, H_MIN  # noqa: E402
from msbot.smart_patrol.response import SETTLE_N  # noqa: E402
from test_smart_patrol_edge_recovery import OUT, replay  # noqa: E402

CFG = SmartPatrolConfig(enabled=True, movement_only=True)
RUNGS = 5 * CFG.probe_cycles       # M1: the ONE budget - per cycle at most walk, its repeat, other walk, its repeat, down
EDGE = OUT / "run8_start1_calibration_session_20261130-222151"          # FSoE, platform 15's left end
NEAR_LADDER = OUT / "o3_runB2_session_20261130-130958"                   # Ant Tunnel I, ladder 3 at 2.1 px
OPEN = OUT / "m3g_run6_product_session_20261130-213947"                  # FSoE, the usual open-ground start
cat = GC.Catalog(GC.ROOT)


def start_at(mid, marker, dx, dy, fe=0.9, seconds=4.0, cfg=CFG, move=0.0):
    """a fresh controller fed the same frame, or one whose x alternates by `move` px: the first start-up rung,
    calibration or nothing."""
    c = Controller(geograph.load(GC.ROOT / cat.maps[mid]["json"]), FarmConfig(), cfg)
    for k in range(int(seconds / 0.1)):
        mk = (marker[0] + move * (k % 2), marker[1])
        o = Observation(frame_id=k, t=0.1 * k, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
        it = c.tick(o, (dx, dy, fe), None, 0.1 * k)
        if it.recovered == "startup step" or c.platform is not None:
            return c, it
    return c, it


def steps(out):
    return [(round(r["t"], 2), it.action) for r, it, _ in out if it.recovered == "startup step"]


@unittest.skipUnless(EDGE.exists() and NEAR_LADDER.exists() and OPEN.exists(), "session logs not available")
class TestRecordedStarts(unittest.TestCase):
    def test_platform_edge_start_walks_onto_the_platform(self):
        _, out = replay(EDGE, validate=False)                    # live: 8.9 s 'calibrating' until the operator stopped
        st = steps(out)
        self.assertTrue(st and st[0][0] >= CFG.startup_wait_s and st[0][1] == "right", st)   # platform 15 is right
        self.assertLessEqual(len(st), RUNGS)                      # open loop: the frames never change -> bounded
        self.assertNotIn("down", [a for _, a in st])              # not at a rope: never 'down' (M1 R-walk)

    def test_start_next_to_a_ladder_walks_away_from_it(self):
        _, out = replay(NEAR_LADDER, map_id="105050000", validate=False)   # live: never localized
        st = steps(out)
        self.assertTrue(st and st[0][1] == "right", st)           # ladder 3 is 2.1 px to the left
        # a floor is in range: never a climb-down. OPEN LOOP the recorded frames cannot move, so the walk 'does not
        # move' and the ONE bounded descent attempt follows (HANGING_START_PROPOSAL.md; live the walk moves a standing
        # character, as in run 9): at most one 'down', never first, only right after a walk.
        downs = [k for k, (_, a) in enumerate(st) if a == "down"]
        self.assertLessEqual(len(downs), 1, st)
        self.assertTrue(all(k > 0 and st[k - 1][1] in ("left", "right") for k in downs), st)

    def test_open_ground_start_is_unchanged(self):
        ctl, out = replay(OPEN, validate=False)
        self.assertFalse(steps(out))
        first = next(r["t"] for r, it, l in out if ctl is not None and it.state not in ("PAUSED",))
        self.assertLess(first, 2.5)


class TestRules(unittest.TestCase):
    EDGE_MK = ("100040000", (70.5, 53.5), 1, -44)                # run 8 start 1

    def test_nothing_without_a_confirmed_registration_or_in_strict_validation_or_while_moving(self):
        mid, mk, dx, dy = self.EDGE_MK
        self.assertEqual(start_at(mid, mk, dx, dy)[1].recovered, "startup step")           # the positive control
        self.assertIsNone(start_at(mid, mk, dx, dy, fe=0.75)[1].recovered)                 # carried / unconfirmed
        strict = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        self.assertIsNone(start_at(mid, mk, dx, dy, cfg=strict)[1].recovered)
        self.assertIsNone(start_at(mid, mk, dx, dy, move=2.0)[1].recovered)              # moving on its own
        # a 1-px flicker is NOT movement: the episode opens as with a still marker (review MAJOR-1; the base reached it
        # through the Step 1 probe's 1-px test, M1 through the episode's own opening test)
        self.assertEqual(start_at(mid, mk, dx, dy, move=1.0)[1].recovered, "startup step")

    def test_a_flickering_marker_ends_bounded_never_a_silent_pause(self):
        """review MAJOR-1 (cycle 1): with the opening test 'marker strictly still' alone, a still character whose raw
        marker alternates by 0.5 / 1 px paused for good (300 / 300 ticks over 30 s; live the watchdog counts any 0.5 px
        change as progress). The episode opens and ends in the functional stop; never 'down' (not at a rope)."""
        mid, mk, dx, dy = self.EDGE_MK
        for amp in (0.5, 1.0):
            c = Controller(geograph.load(GC.ROOT / cat.maps[mid]["json"]), FarmConfig(), CFG)
            out = []
            for k in range(300):
                o = Observation(frame_id=k, t=0.1 * k, capture=CaptureStatus.OK, foreground=True,
                                player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"),
                                player_status=Status.OK, marker=(mk[0] + amp * (k % 2), mk[1]), marker_status=Status.OK,
                                hp=VitalObs(100.0))
                out.append((0.1 * k, c.tick(o, (dx, dy, 0.9), None, 0.1 * k)))
                if out[-1][1].state == "LATCHED":
                    break
            last, gaps = 0.0, []
            for t, it in out:                                    # the longest stretch without a rung's key
                if it.action:
                    gaps.append(t - last); last = t
            self.assertEqual(out[-1][1].state, "LATCHED", amp)
            self.assertTrue(out[-1][1].reason.startswith("recovery exhausted (functional stop"), amp)
            self.assertLess(max(gaps + [out[-1][0] - last]), 6.0, amp)               # P1: never a 6 s silent pause
            self.assertNotIn("down", [it.action for _, it in out], amp)

    def test_one_recovery_budget_and_a_settled_response_before_each_rung(self):
        """(formerly test_at_most_startup_steps_per_session_and_a_wait_before_each; M1 replaced the start-up step's own
        budget and 2 s wait between steps with the ONE recovery episode: each rung starts only after the previous rung's
        key was released and its Response settled, and the episode's probe_cycles budget ends in the functional stop.)"""
        mid, mk, dx, dy = self.EDGE_MK
        c, it = start_at(mid, mk, dx, dy, seconds=20.0)
        self.assertEqual(it.recovered, "startup step")
        out = [it]
        for k in range(400):                                    # keep feeding the unchanged frame
            o = Observation(frame_id=k, t=4.0 + 0.1 * k, capture=CaptureStatus.OK, foreground=True,
                            player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                            marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
            it = c.tick(o, (dx, dy, 0.9), None, 4.0 + 0.1 * k)
            out.append(it)
            if it.state == "LATCHED":
                break
        rungs = [k for k, a in enumerate(out) if a.recovered == "startup step"]
        self.assertLessEqual(len(rungs), RUNGS)
        for a, b in zip(rungs, rungs[1:]):
            between = out[a + 1:b]
            # only the rung's own continuation - nothing else takes the keys - then its Response settles keyless
            self.assertFalse([x for x in between if x.state != "RECOVER" or not x.reason.startswith("start-up step")])
            self.assertGreaterEqual(len([x for x in between if x.action is None]), SETTLE_N)
        # never up / a jump; finally the functional stop, safe termination and not success (no silent pause)
        self.assertFalse([a for a in out if a.state == "RECOVER" and ("up" in (a.action or "").split("+")
                                                                     or "jump" in (a.action or ""))])
        self.assertEqual(it.state, "LATCHED")
        self.assertTrue(it.reason.startswith("recovery exhausted (functional stop"), it.reason)
        self.assertEqual(c.episode.cycles, CFG.probe_cycles)

    def test_interruptions_restart_the_wait(self):
        mid, mk, dx, dy = self.EDGE_MK
        c = Controller(geograph.load(GC.ROOT / cat.maps[mid]["json"]), FarmConfig(), CFG)
        for k in range(60):                                      # a character-missing frame every 1.5 s
            if k % 15 == 14:
                c.interrupt_observation(); continue
            o = Observation(frame_id=k, t=0.1 * k, capture=CaptureStatus.OK, foreground=True,
                            player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                            marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
            self.assertIsNone(c.tick(o, (dx, dy, 0.9), None, 0.1 * k).recovered)


class TestEveryRecordedPositionAsAStart(unittest.TestCase):
    """every 3rd distinct recorded position (supervised session logs + read-only observation recordings; FSoE and Ant
    Tunnel I) used as a start, with the position its own calibrated localizer established there."""

    def test_never_a_climb_as_the_first_rung_and_hanging_positions_still_descend_after_two_walks(self):
        """(formerly test_never_a_climb_where_the_character_stood_and_a_climb_only_with_nothing_to_stand_on: the R-geo
        rung climbed down FIRST where nothing lay within H_MIN..H_MAX below a recorded ROPE position. M1 completion,
        contract change: no floor below the marker is not evidence of hanging - a STANDING marker shows none at a platform
        end - so no recorded position, ROPE included, gets 'down' as its first rung; at those same positions the R-walk
        'down' still follows two 'none' walks (open loop: the recorded frame cannot move), at least as often as R-geo
        climbed before (> 3).)"""
        starts = {}
        for d in sorted(OUT.iterdir()):
            if (d / "session.jsonl").exists() and (d / "summary.json").exists():
                mid = json.loads((d / "summary.json").read_text()).get("map")
                for r in map(json.loads, (d / "session.jsonl").read_text(encoding="utf8").splitlines()):
                    loc = r.get("loc")
                    if r.get("marker") and r.get("offset") and loc and loc[0] in ("PLATFORM", "ROPE") and not loc[5]:
                        starts.setdefault((mid, tuple(r["marker"]), r["offset"][0], r["offset"][1]), loc[0])
            elif (d / "observations.jsonl").exists():
                for r in map(json.loads, (d / "observations.jsonl").read_text(encoding="utf8").splitlines()):
                    reg = r.get("registration")
                    if r.get("marker") and reg and reg[2] >= 0.8 and r.get("status") in ("PLATFORM", "ROPE") and not r.get("reason"):
                        starts.setdefault((r.get("map"), tuple(r["marker"]), reg[0], reg[1]), r["status"])
        keys = sorted(k for k in starts if k[0] in cat.maps)[::3]
        if len(keys) < 100:
            self.skipTest("recordings not available")
        climbs = moves = 0
        for mid, mk, dx, dy in keys:
            c, it = start_at(mid, mk, dx, dy)
            if it.recovered != "startup step":
                continue
            moves += 1
            self.assertIn(it.action, ("left", "right"), (mid, mk, it.reason))                # never 'down' first
            if starts[(mid, mk, dx, dy)] == "ROPE" and not [g for g, _ in c.loc.floors_below(mk[0] - dx, mk[1] - dy)
                                                            if H_MIN <= g <= H_MAX]:       # R-geo's former positions
                seq, t1 = [it.action], c.episode.t0              # (the first rung's tick)
                for k in range(1, 121):                          # the same recorded frame, 12 s more
                    t = round(t1 + 0.1 * k, 3)
                    o = Observation(frame_id=1000 + k, t=t, capture=CaptureStatus.OK, foreground=True,
                                    player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"),
                                    player_status=Status.OK, marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
                    nx = c.tick(o, (dx, dy, 0.9), None, t)
                    if nx.recovered == "startup step":
                        seq.append(nx.action)
                    if nx.action == "down" or nx.state == "LATCHED":
                        break
                if "down" in seq:
                    climbs += 1
                    k = seq.index("down")
                    self.assertGreaterEqual(k, 2, (mid, mk, seq))                            # after two walks
                    self.assertTrue(all(a in ("left", "right") for a in seq[:k]), (mid, mk, seq))
        self.assertGreater(moves, 20); self.assertGreater(climbs, 3)


class TestClosedLoopMock(unittest.TestCase):
    """the two mock starts that never calibrated (ladder_hang_mock_check settings) now localize and navigate."""

    def test_formerly_stuck_mock_starts_navigate(self):
        """L2 (2026-12-02): the Land of Wild Boar start no longer needs the step (its calibration band skips the floor
        piece and it calibrates in place); Ant Tunnel IV still takes one, so the step path stays exercised here."""
        steps = {}
        for mid, seed in (("101040001", 2), ("105050300", 2)):
            g = S.SimGame(mid, seed, quantize=True, grab_px=0.15)
            o0 = g.observe
            g.observe = lambda o0=o0: (lambda o, off, mv: (o, (off[0] + 1, off[1], off[2]), mv))(*o0())
            _, ctl, ses, _, _, recs = T.run_keys(mid, seed, 60, SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True),
                                                game=g, limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None))
            steps[mid] = ses.events["startup step"]
            self.assertLessEqual(steps[mid], 1, mid)                       # bounded
            self.assertIsNotNone(ctl.platform, mid)
            self.assertTrue({"SEARCH", "TRAVEL"} & {r["state"] for r in recs}, mid)
            self.assertIsNone(ses.early, mid)
            self.assertFalse([r for r in recs if r["state"] == "PAUSED" and r["held"]], mid)
        self.assertGreaterEqual(sum(steps.values()), 1, steps)            # the start-up step still runs closed-loop


LADDER_HANG = OUT / "run10b_ladder_hang_start_session_20261201-063926"     # FSoE, hanging low on ladder (rope) 2
ROPE_HANG = OUT / "run10c_rope_hang_start_session_20261201-064020"         # FSoE, hanging low on rope 3
HANG_MK, HANG_OFF = (87.5, 80.5), (1, -53)                                  # run 10b's start frame


def feed(c, t0, seconds, marker=lambda t: HANG_MK, fe=0.9, stop=None):
    """feed frames from t0 for seconds (or until stop(intent)); marker(t) gives the raw marker, fe a registration score
    or fe(t). Returns [(t, intent)]."""
    out = []
    for k in range(int(round(seconds / 0.1))):
        t = round(t0 + 0.1 * k, 3)
        o = Observation(frame_id=k, t=t, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=marker(t), marker_status=Status.OK, hp=VitalObs(100.0))
        out.append((t, c.tick(o, (HANG_OFF[0], HANG_OFF[1], fe(t) if callable(fe) else fe), None, t)))
        if stop is not None and stop(out[-1][1]):
            break
    return out


def fsoe(cfg=CFG):
    return Controller(geograph.load(GC.ROOT / cat.maps["100040000"]["json"]), FarmConfig(), cfg)


class TestDescentAttempt(unittest.TestCase):
    """Hanging start (HANGING_START_PROPOSAL.md, user-approved 2026-12-01). Live run 10b/10c: hanging low on FSoE's
    short ladder 2 / rope 3 the floor below lay inside the calibration range, the walk branch ran, left/right did nothing
    on the rope, and the bot stayed paused. ONE bounded descent attempt may follow a start-up walk on a verified rope's
    ROPE reading that did not move at all; 'down' stays held only while the map position answers by moving down. The
    missing movement establishes nothing; a downward response confirms a response to the attempt, not that the
    character was hanging."""

    @unittest.skipUnless(LADDER_HANG.exists() and ROPE_HANG.exists(), "run 10 session logs not available")
    def test_recorded_hanging_starts_get_one_bounded_attempt_after_the_walk(self):
        for d, rope in ((LADDER_HANG, 2), (ROPE_HANG, 3)):
            _, out = replay(d, validate=False)
            st = steps(out)
            seq = [a for _, a in st]
            self.assertIn(seq[0], ("left", "right"))
            other = "right" if seq[0] == "left" else "left"
            # M1 (contract 1.1, R-walk): walk, the other walk, then the ONE attempt - only after both walks answered
            # 'none' at the same spot (formerly walk, attempt, walk)
            self.assertEqual(seq[:3], [seq[0], other, "down"], (d.name, st))
            self.assertEqual(seq.count("down"), 1, (d.name, st))                 # once per episode
            self.assertLessEqual(len(seq), RUNGS, (d.name, st))
            att = [(r["t"], it) for r, it, _ in out if it.state == "RECOVER" and it.action == "down"
                   and not it.reason.startswith("probe")]       # (Step 1's later bounded probes are not this attempt)
            self.assertIn(f"descent attempt on rope {rope}", att[0][1].reason)
            # open loop: no response -> released within climb_no_move_s (+ one frame)
            self.assertLessEqual(att[-1][0] - att[0][0], CFG.climb_no_move_s + 0.15, d.name)
            self.assertFalse([it for _, it in att if "response observed" in it.reason])

    @unittest.skipUnless(LADDER_HANG.exists(), "run 10 session logs not available")
    def test_never_on_a_rope_that_is_not_a_verified_link(self):
        def unlink(ctl, r):
            ctl.world.links.pop(2, None)
        _, out = replay(LADDER_HANG, validate=False, mutate=unlink)
        self.assertNotIn("down", [a for _, a in steps(out)])

    def test_a_downward_response_keeps_the_key_until_it_stops(self):
        c = fsoe()
        pre = feed(c, 0.0, 8.0, stop=lambda it: it.action == "down")
        self.assertEqual(pre[-1][1].action, "down")              # walk (no movement) -> the attempt at ~4.1 s
        t0 = pre[-1][0]
        y = lambda t: HANG_MK[1] + max(0.0, round((t - t0 - 0.2) * 5.0 * 2) / 2)      # ~5 px/s down (live 4.1-6.2)
        out = feed(c, round(t0 + 0.1, 3), 1.6, marker=lambda t: (HANG_MK[0], y(t)))
        self.assertTrue(all(it.action == "down" for _, it in out), [(t, it.action, it.reason) for t, it in out])
        self.assertIn("downward response observed", out[-1][1].reason)
        t1 = round(t0 + 1.7, 3)
        stop = feed(c, t1, 1.5, marker=lambda t: (HANG_MK[0], y(t1 - 0.1)))           # the response stops
        self.assertNotEqual(stop[-1][1].action, "down")
        self.assertLessEqual(next(t for t, it in stop if it.action != "down") - t1, CFG.climb_no_move_s + 0.15)

    def test_no_attempt_without_a_motionless_walk_carried_registration_strict_mode_or_twice(self):
        # the first walk MOVED (one marker pixel): no attempt after it; the next step is a walk again
        c = fsoe()
        moved = lambda t: (HANG_MK[0] - (1.0 if 2.4 <= t < 4.0 else 0.0), HANG_MK[1])
        st = [it.action for _, it in feed(c, 0.0, 6.0, marker=moved) if it.recovered == "startup step"]
        self.assertEqual(st[:2], ["left", "left"], st)
        # registration carried / unconfirmed at the decision: no step at all
        self.assertFalse([it for _, it in feed(fsoe(), 0.0, 8.0, fe=0.75) if it.action])
        # strict validation: never
        strict = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        self.assertFalse([it for _, it in feed(fsoe(strict), 0.0, 8.0) if it.action])
        # at most once per episode, within the ONE recovery budget (M1); then the functional stop, not a silent pause
        c = fsoe(); out = feed(c, 0.0, 20.0)
        starts = [it.action for _, it in out if it.recovered == "startup step"]
        self.assertEqual(starts.count("down"), 1, starts)
        self.assertLessEqual(len(starts), RUNGS, starts)
        self.assertEqual(out[-1][1].state, "LATCHED")
        self.assertTrue(out[-1][1].reason.startswith("recovery exhausted (functional stop"), out[-1][1].reason)

    def test_no_down_on_a_registration_only_carried_after_the_walks(self):
        """review BLOCKER-1 (cycle 1): the registration CONFIRMED through both walks, then only carried over (same
        offset, score 0.75 < FLOOR_OK) at the decision: no start-up rung, 'down' included (contract 1.1; the base's
        start-up step refused on it too). The positive control presses 'down' on the same frames."""
        ctl = fsoe()
        t_down = next(t for t, it in feed(ctl, 0.0, 8.0) if it.action == "down")
        cut = round(t_down - 0.3, 3)                             # carried from before the decision tick
        out = feed(fsoe(), 0.0, 8.0, fe=lambda t: 0.9 if t < cut else 0.75)
        self.assertTrue([t for t, it in out if t < cut and it.action in ("left", "right")])   # both walks ran
        self.assertFalse([(t, it.action) for t, it in out if t >= cut and it.action], t_down)
        self.assertFalse([it for _, it in out if it.state == "LATCHED"])                    # waits, as the base did

    def test_the_r_walk_down_needs_the_marker_strictly_still(self):
        """review cycle 2, MINOR-A: both walks answered 'none'; the decision waits on a carried registration; once it is
        confirmed again a phased 1-px flicker reads the SAME spot (within 0.5 px) but not strictly still -> no 'down', the
        cycle closes and a walk follows. (Forcing _marker_still True presses 'down' here: the rule decides it.)"""
        t_down = next(t for t, it in feed(fsoe(), 0.0, 8.0) if it.action == "down")
        cut = round(t_down - 0.3, 3); back = round(cut + 1.0, 3)
        mk = lambda t: (HANG_MK if t < round(back - 0.2, 3)                         # noqa: E731
                        else (HANG_MK[0], HANG_MK[1] + (int(round(t * 10)) + 1) % 2))
        out = feed(fsoe(), 0.0, 12.0, marker=mk, fe=lambda t: 0.75 if cut <= t < back else 0.9)
        self.assertNotIn("down", [it.action for _, it in out])
        self.assertTrue([t for t, it in out if t >= back and it.action in ("left", "right")])   # the next cycle

    def test_no_down_on_a_flickering_marker_bounded(self):
        """review MAJOR-1: a 1-px flicker opens the episode, but 'down' (the R-walk) needs the marker strictly still; the
        episode still ends bounded in the functional stop."""
        out = feed(fsoe(), 0.0, 30.0, marker=lambda t: (HANG_MK[0], HANG_MK[1] + int(round(t * 10)) % 2),
                   stop=lambda it: it.state == "LATCHED")
        self.assertTrue([it for _, it in out if it.recovered == "startup step"])
        self.assertNotIn("down", [it.action for _, it in out])
        self.assertEqual(out[-1][1].state, "LATCHED")
        self.assertTrue(out[-1][1].reason.startswith("recovery exhausted (functional stop"), out[-1][1].reason)

    def test_no_down_before_the_first_platform_off_a_verified_rope(self):
        """review MINOR-3: the height established but no platform yet (the 'pause' cause): 'down' is allowed only as the
        R-walk on a verified rope's ROPE reading, as at start-up (contract 1.1 I3). Run 8 start 1's frame, the height
        set: an unexplained spot beyond platform 15's end - two 'none' walks never lead to 'down'."""
        mid, mk, dx, dy = TestRules.EDGE_MK
        c = Controller(geograph.load(GC.ROOT / cat.maps[mid]["json"]), FarmConfig(), CFG)
        c.loc.gaps.extend([4.65] * 30)                           # the FSoE marker height, established (MIN_N 20)
        self.assertIsNotNone(c.loc.height())
        out = []
        for k in range(400):
            o = Observation(frame_id=k, t=0.1 * k, capture=CaptureStatus.OK, foreground=True,
                            player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                            marker=(mk[0] - 3.0, mk[1]), marker_status=Status.OK, hp=VitalObs(100.0))
            out.append(c.tick(o, (dx, dy, 0.9), None, 0.1 * k))
            if out[-1].state == "LATCHED":
                break
        self.assertIsNone(c.platform)
        self.assertTrue([it for it in out if it.recovered == "probe"])                # the pause cause ran
        self.assertNotIn("down", [it.action for it in out])
        self.assertEqual(out[-1].state, "LATCHED")
        # positive control on a verified rope (run 10b's frame): the R-walk 'down', logged as the start-up descent
        # (review cycle 2, MINOR-B: session_checks.startup lists it apart, not as a forbidden vertical key)
        c = fsoe()
        c.loc.gaps.extend([4.65] * 30)
        downs = [it for _, it in feed(c, 0.0, 12.0) if it.action == "down"]
        self.assertTrue(downs and downs[0].recovered == "probe", downs[:1])            # the 'pause' cause
        self.assertTrue(downs[0].reason.startswith("start-up: descent attempt on rope 2"), downs[0].reason)
        self.assertTrue(all(it.reason.startswith(("start-up: descent", "start-up descent")) for it in downs))

    def test_closed_loop_mock_hanging_low_descends_and_calibrates_standing_beside_is_unchanged(self):
        g0 = S.SimGame("100040000", 1)
        for rope in (2, 3):
            r = g0.w.links[rope]
            for d in (2.0, 5.0, 8.0):                            # inside the calibration range of the bottom floor
                g = S.SimGame("100040000", 1, quantize=True, grab_px=0.15, start_rope=(rope, r["bottom"] - d))
                _, ctl, ses, _, _, recs = T.run_keys("100040000", 1, 20, CFG, game=g,
                                                    limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None))
                why = [x.get("reason") or "" for x in recs]
                self.assertTrue([w for w in why if w.startswith("start-up: descent attempt")], (rope, d))
                self.assertTrue([w for w in why if "downward response observed" in w], (rope, d))
                self.assertIsNotNone(ctl.platform, (rope, d))
                self.assertFalse(g.violations, (rope, d))
                self.assertFalse([x for x in recs if x["state"] == "PAUSED" and x["held"]], (rope, d))
            for dx in (-2.0, 2.0):                               # STANDING beside the bottom: the walk moves, no attempt
                g = S.SimGame("100040000", 1, quantize=True, grab_px=0.15, start=(r["bottom_platform"], r["x"] + dx))
                _, ctl, ses, _, _, recs = T.run_keys("100040000", 1, 20, CFG, game=g,
                                                    limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None))
                self.assertFalse([x for x in recs if (x.get("reason") or "").startswith("start-up: descent")], (rope, dx))
                self.assertIsNotNone(ctl.platform, (rope, dx))


if __name__ == "__main__":
    unittest.main()
