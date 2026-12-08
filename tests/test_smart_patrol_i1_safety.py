"""I1a (2026-12-01): Smart Patrol session guard parity with the farm loop / panel. Fake keyboards and the mock game only -
no real key is ever sent. The session stops on another input owner, on the Lie Detector, on an unconfirmed map (6 s);
attacks go only through the farm loop's own rules (turn first, max turn taps, max bursts per target) and need a recent
Lie Detector check; every stop path releases every key; the live tool stays movement-only without attacks."""
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from test_input_owner import engine, owner_name  # noqa: E402
from test_minimap_reference import FIX, GEO  # noqa: E402
from test_smart_patrol_stage2 import run_keys  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import InputOwner  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.observation import CaptureStatus, MinimapObs, MonsterObs, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.perception.verification import TEMPLATE  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import MAP_UNCONFIRMED_STOP_S, ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.localize import CARRY_MIN_FE, FLOOR_OK, RegistrationOffset  # noqa: E402


def mon(x, feet=450.0, name="mock"):
    return MonsterObs(name, x, feet, (int(x) - 20, int(feet) - 40, int(x) + 20, int(feet)), 0.95, "left")


def obs_at(t, facing="right", hp=100.0):
    return Observation(frame_id=int(t * 10), t=t, capture=CaptureStatus.OK, foreground=True,
                       player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, facing), player_status=Status.OK,
                       minimap=MinimapObs((5, 72, 200, 200), "auto"), minimap_status=Status.OK, marker=(50.0, 60.0),
                       marker_status=Status.OK, hp=VitalObs(hp), hp_status=Status.OK)


class TestSessionGuards(unittest.TestCase):
    """the real SmartPatrolSession with a scripted controller (exact, deterministic stop paths)."""

    def session(self, intents, allow_attack=True, owner=None, limits=SessionLimits(max_seconds=1e9)):
        kb, es, clk, eng = engine(owner)
        ctl = Controller(S.geojson("104040001"), FarmConfig(), SmartPatrolConfig(enabled=True))
        it = iter(intents)
        ctl.tick = lambda *a, **k: next(it)                        # scripted decisions; the session is real
        ses = SmartPatrolSession(ctl, eng, es, None, ExecConfig(allow_attack=allow_attack), limits, clock=clk)
        return kb, es, clk, eng, ses

    def attack(self, x, direction):
        d = Decision(State.ATTACK, "in range", "attack", direction, mon(x), x - 400.0)
        return Intent("ATTACK", "attack", "in range", 3, decision=d)

    BLANK = np.zeros((600, 800, 3), np.uint8)                     # a frame without a Lie Detector (attacks need the check)

    def run_ticks(self, ses, clk, n, facing="right", offset=(2, 1, 0.9), image=BLANK, hp=100.0):
        out = []
        for _ in range(n):
            clk.t = round(clk.t + 0.1, 3)
            f = facing(clk.t) if callable(facing) else facing
            out.append(ses.tick(obs_at(clk.t, f, hp), offset, None, image=image))
        return out

    def test_attack_turns_toward_a_target_behind_first(self):
        kb, es, clk, eng, ses = self.session([self.attack(360.0, "left")] * 3)
        recs = self.run_ticks(ses, clk, 1, facing="right")
        self.assertEqual([k for e, k in kb.events if e == "down"], ["left"])      # a turn tap, no attack yet
        self.assertIn("turning left", recs[0]["sent"])
        self.run_ticks(ses, clk, 2, facing="left")                                # the tap turned the character
        self.assertIn("ctrl", [k for e, k in kb.events if e == "down"])
        self.assertEqual(kb.down_keys, set())

    def test_attack_limit_latches_and_releases_everything(self):
        kb, es, clk, eng, ses = self.session([self.attack(430.0, "right")] * 200)
        self.run_ticks(ses, clk, 200, facing="right")
        self.assertIn("attack bursts", ses.stopped); self.assertEqual(kb.down_keys, set())
        n = len(kb.events); self.run_ticks(ses, clk, 5)
        self.assertEqual(len(kb.events), n)                                       # nothing after the stop

    def test_turn_limit_latches(self):
        kb, es, clk, eng, ses = self.session([self.attack(360.0, "left")] * 200)
        self.run_ticks(ses, clk, 200, facing="right")                             # the taps never turn it
        self.assertIn("turn taps did not turn", ses.stopped); self.assertEqual(kb.down_keys, set())

    def test_no_attack_without_a_recent_lie_detector_check(self):
        kb, es, clk, eng, ses = self.session([self.attack(430.0, "right")] * 5)
        recs = self.run_ticks(ses, clk, 5, image=None)                           # no frame: the check cannot run
        self.assertNotIn("ctrl", [k for e, k in kb.events]); self.assertIn("Lie Detector", recs[-1]["sent"])

    def test_attacks_stay_suppressed_unless_allowed(self):
        kb, es, clk, eng, ses = self.session([self.attack(430.0, "right")] * 5, allow_attack=False)
        self.run_ticks(ses, clk, 5)
        self.assertNotIn("ctrl", [k for e, k in kb.events]); self.assertIsNone(ses.attack_gate)

    def test_another_owner_stops_the_session(self):
        n = owner_name(); other = InputOwner(n); self.assertTrue(other.acquire())
        kb, es, clk, eng, ses = self.session([Intent("SEARCH", "right", "searching", 3)] * 5, owner=InputOwner(n))
        self.run_ticks(ses, clk, 3)
        other.release(); eng.release_owner()
        self.assertIn("owned by another controller", ses.stopped); self.assertEqual(kb.events, [])

    def test_lie_detector_on_screen_stops(self):
        frame = np.zeros((600, 800, 3), np.uint8)
        tpl = cv2.imread(str(TEMPLATE)); frame[100:100 + tpl.shape[0], 200:200 + tpl.shape[1]] = tpl
        kb, es, clk, eng, ses = self.session([Intent("SEARCH", "right", "searching", 3)] * 10)
        self.run_ticks(ses, clk, 2, image=np.zeros((600, 800, 3), np.uint8))   # clean frames: walking
        self.assertIn("right", kb.down_keys)
        self.run_ticks(ses, clk, 6, image=frame)                                  # within LD_CHECK_S
        self.assertIn("LIE DETECTOR", ses.stopped); self.assertEqual(kb.down_keys, set())

    def test_map_not_confirmed_for_6_s_stops_but_short_and_carried_dips_do_not(self):
        kb, es, clk, eng, ses = self.session([Intent("WAIT", None, "waiting", 3)] * 400)   # standing (no walk backstop)
        self.run_ticks(ses, clk, 10)
        self.run_ticks(ses, clk, 30, offset=(2, 1, 0.5))                         # 3 s below CARRY_MIN_FE: fine
        self.run_ticks(ses, clk, 5)
        self.run_ticks(ses, clk, 150, offset=(2, 1, 0.76))                       # 15 s carried dip (seen live): fine
        self.assertIsNone(ses.stopped)
        self.run_ticks(ses, clk, int(MAP_UNCONFIRMED_STOP_S * 10) + 2, offset=None)  # minimap gone
        self.assertIn("map not confirmed", ses.stopped); self.assertEqual(kb.down_keys, set())
        self.assertEqual(kb.events, [])

    def test_a_wrong_map_score_stops(self):
        kb, es, clk, eng, ses = self.session([Intent("WAIT", None, "waiting", 3)] * 200)
        self.run_ticks(ses, clk, 5)
        self.run_ticks(ses, clk, int(MAP_UNCONFIRMED_STOP_S * 10) + 2, offset=(9, 4, 0.30))   # wrong maps score <= ~0.3
        self.assertIn("map not confirmed", ses.stopped)

    def test_every_stop_path_releases_every_key(self):
        cases = {"estop": None, "hp": None, "exception": None, "stop": None}
        for case in cases:
            kb, es, clk, eng, ses = self.session([Intent("SEARCH", "right", "searching", 3)] * 50)
            self.run_ticks(ses, clk, 3)
            self.assertIn("right", kb.down_keys, case)
            if case == "estop":
                es.trigger("test"); self.run_ticks(ses, clk, 1)
            elif case == "hp":
                self.run_ticks(ses, clk, 1, hp=20.0)
            elif case == "exception":
                def boom(*a, **k):
                    raise RuntimeError("boom")
                ses.ctl.tick = boom; self.run_ticks(ses, clk, 1)
            else:
                ses.stop()
            self.assertIsNotNone(ses.stopped, case); self.assertEqual(kb.down_keys, set(), case)
            n = len(kb.events); self.run_ticks(ses, clk, 3)
            self.assertEqual(len(kb.events), n, case)                             # no input after any stop

    def test_stale_observation_pauses_with_no_key_held(self):
        kb, es, clk, eng, ses = self.session([Intent("SEARCH", "right", "searching", 3)] * 10)
        self.run_ticks(ses, clk, 3); self.assertIn("right", kb.down_keys)
        clk.t += 0.1
        rec = ses.tick(obs_at(clk.t - 1.0), (2, 1, 0.9), None)                     # a 1 s old observation
        self.assertIn("stale", rec["sent"]); self.assertEqual(kb.down_keys, set()); self.assertIsNone(ses.stopped)

    def test_an_attack_without_a_farm_loop_decision_is_refused(self):
        bare = Intent("ATTACK", "attack", "in range", 3)                           # no decision: not through the gate
        kb, es, clk, eng, ses = self.session([bare, Intent("SEARCH", "right+attack", "x", 3)] * 3)
        recs = self.run_ticks(ses, clk, 6)
        self.assertNotIn("ctrl", [k for e, k in kb.events])                       # no burst without LD / facing / limits
        self.assertIn("attack refused", recs[0]["sent"]); self.assertIn("attack refused", recs[1]["sent"])
        self.assertIn("right", [k for e, k in kb.events if e == "down"])         # the walk part of the compound runs

    def test_gate_counters_reset_on_a_new_walk_key_down_only(self):
        walk = Intent("SEARCH", "right", "searching", 3)
        kb, es, clk, eng, ses = self.session([self.attack(430.0, "right")] * 4 + [walk] * 2)
        self.run_ticks(ses, clk, 4)
        self.assertGreater(ses.attack_gate._atk_bursts, 0)
        self.run_ticks(ses, clk, 1)                                                # a NEW walk key-down: other target
        self.assertEqual(ses.attack_gate._atk_bursts, 0); self.assertIn("right", kb.down_keys)
        ses.attack_gate._atk_bursts = 5
        self.run_ticks(ses, clk, 1)                                                # the key stays held: no new key-down
        self.assertEqual(ses.attack_gate._atk_bursts, 5)

    @unittest.skipUnless((FIX / "labels.json").exists(), "marker reference fixture missing")
    def test_real_minimaps_registered_against_another_map_stop_the_session(self):
        labels = json.loads((FIX / "labels.json").read_text(encoding="utf-8"))["labels"]
        regs = {m: RegistrationOffset(str(GEO[m]) + ".json", str(GEO[m]) + ".png") for m in GEO}
        other = {"104040001": "100040000", "100040000": "104040001"}
        wrong_offsets = []
        for name, s in labels.items():
            crop = cv2.imread(str(FIX / f"{name}.png"))
            right, wrong = regs[s["map"]](crop), regs[other[s["map"]]](crop)
            with self.subTest(sample=name, right=right, wrong=wrong):
                self.assertGreaterEqual(right[2], FLOOR_OK)                        # its own map: confirmed
                self.assertTrue(wrong is None or wrong[2] < CARRY_MIN_FE)         # another map: never resets the guard
            wrong_offsets.append(wrong)
        kb, es, clk, eng, ses = self.session([Intent("WAIT", None, "waiting", 3)] * 200)
        for k in range(int(MAP_UNCONFIRMED_STOP_S * 10) + 2):                      # the real wrong-map results, in turn
            self.run_ticks(ses, clk, 1, offset=wrong_offsets[k % len(wrong_offsets)])
        self.assertIn("map not confirmed", ses.stopped)


class TestBackgroundFramesB2(unittest.TestCase):
    """V1 foreground safety F6 (user, 2026-12-07): Smart Patrol gets the farm loop's B2 rule (msbot/farm/loop.py,
    tests/test_farm_input test_b2_*). A frame with the game NOT in front sends no key, releases every held key, reads
    paused, and counts toward no 'character lost', 'HP unreadable' or 'map not confirmed' stop; those timers restart on
    fresh foreground frames. The capture-stall, monster-picture and no-progress timers are suspended (review M1).
    Foreground frames keep every stop at its unchanged time; the session time limit counts."""
    session, BLANK = TestSessionGuards.session, TestSessionGuards.BLANK       # the same real session, scripted ctl
    FOCUS = "game window not in front: paused, keys released"
    WALK = Intent("SEARCH", "right", "searching", 3)

    def background(self, ses, clk, n):
        out = []
        for _ in range(n):                    # what a covered game captures: no character, no HP bar, no minimap
            clk.t = round(clk.t + 0.1, 3)
            o = obs_at(clk.t)
            out.append(ses.tick(replace(o, foreground=False, player=None, hp=None, marker=None), None, None,
                                image=self.BLANK))
        return out

    def ticks(self, ses, clk, n, player=True, hp=True, offset=(2, 1, 0.9)):
        out = []
        for _ in range(n):
            clk.t = round(clk.t + 0.1, 3)
            o = obs_at(clk.t)
            o = replace(o, player=o.player if player else None, hp=o.hp if hp else None)
            out.append(ses.tick(o, offset, None, image=self.BLANK))
            if ses.stopped:
                break
        return out

    def test_background_frames_pause_release_and_never_stop(self):
        kb, es, clk, eng, ses = self.session([self.WALK] * 400)
        self.ticks(ses, clk, 3); self.assertEqual(kb.down_keys, {"right"})
        n = len(kb.events)
        recs = self.background(ses, clk, 100)                                     # 10 s > 3 s / 1 s / 6 s
        self.assertIsNone(ses.stopped)
        self.assertTrue(all(r["sent"] == self.FOCUS and r["state"] is None for r in recs))
        self.assertEqual(kb.down_keys, set()); self.assertEqual(eng.held, set())
        self.assertEqual([e for e in kb.events[n:] if e[0] == "down"], [])          # no key-down while not in front
        self.ticks(ses, clk, 2)                                                   # focus back: it simply goes on
        self.assertIsNone(ses.stopped); self.assertEqual(kb.down_keys, {"right"})

    def test_foreground_stops_keep_their_unchanged_time_after_a_background_period(self):
        """character lost (3 s), HP unreadable (> 1 s), map not confirmed (6 s): counted from the first foreground
        frame, exactly as in a session that never lost focus."""
        for what, kw, stop in (("lost", dict(player=False), "character lost"),
                               ("hp", dict(hp=False), "HP unreadable"),
                               ("map", dict(offset=None), "map not confirmed")):
            n_ref = None
            for focus_lost in (False, True):
                with self.subTest(what, focus_lost=focus_lost):
                    kb, es, clk, eng, ses = self.session([Intent("WAIT", None, "waiting", 3)] * 400)
                    self.ticks(ses, clk, 3)
                    (self.background if focus_lost else self.ticks)(ses, clk, 100)    # the same clock either way
                    self.assertIsNone(ses.stopped)
                    recs = self.ticks(ses, clk, 100, **kw)
                    self.assertIn(stop, ses.stopped); self.assertEqual(kb.down_keys, set())
                    n_ref = len(recs) if n_ref is None else n_ref
                    self.assertEqual(len(recs), n_ref)                            # the same tick after focus returned

    def test_stall_and_progress_stops_count_foreground_time_only(self):
        """Review M1 (2026-12-07): background frames SUSPEND the capture-stall (30 s), monster-picture (30 s) and
        no-progress (120 s) timers; they never reset them. With ONE background frame every 25 s of foreground (c49577a:
        the stop never fired) or 30 s of background every 25 s (c49577a: the stop came late), each stop fires at the
        same FOREGROUND time as in a session that never lost focus."""
        from msbot.smart_patrol.monster_source import MonsterView
        step = 0.5                                                                # multiples of 0.5 s: exact floats
        good = lambda t: MonsterView("rb8", True, (), t - 0.3, int(t * 10))       # noqa: E731 (usable, 0.3 s old)
        for stop, limit, age, mv in (("capture stalled", 30.0, 1.0, None),           # every frame 1 s old
                                     ("no usable monster picture", 30.0, 0.0, None),  # fresh, no monster picture
                                     ("no progress for 120 s", 120.0, 0.0, good)):    # fresh, usable; marker still
            ref = None
            for bg_frames in (0, 1, 60):      # 0: the reference (always in front); 1 or 60 frames (30 s) every 25 s
                with self.subTest(stop, bg_frames=bg_frames):
                    kb, es, clk, eng, ses = self.session([Intent("WAIT", None, "waiting", 3)] * 2000)
                    fg_t = run = 0.0
                    while ses.stopped is None and fg_t < 4 * limit:
                        if bg_frames and run >= 25.0:
                            for _ in range(bg_frames):
                                clk.t = round(clk.t + step, 3)
                                o = replace(obs_at(clk.t), foreground=False, player=None, hp=None, marker=None)
                                self.assertEqual(ses.tick(o, None, None)["sent"], self.FOCUS)
                            run = 0.0
                        clk.t = round(clk.t + step, 3)
                        ses.tick(obs_at(clk.t - age), (2, 1, 0.9), mv(clk.t) if mv else None)
                        fg_t += step; run += step
                    self.assertIsNotNone(ses.stopped, "never stopped: the background frames reset its timer")
                    self.assertIn(stop, ses.stopped); self.assertEqual(kb.down_keys, set())
                    ref = fg_t if ref is None else ref
                    self.assertEqual(fg_t, ref)                                   # the same foreground time
                    self.assertGreaterEqual(fg_t, limit)

    def test_a_stale_background_frame_is_a_stalled_capture(self):
        """Review MINOR 1: the capture stalls right after a background frame and the host keeps ticking that old
        observation. Once older than stale_s it is the stale path (same text, blocker 'capture', keys released) and
        the session stops after perception_stall_s - not a pause until the time limit. A FRESH background run (200 s,
        longer than every stop time) still never stops."""
        step, STALE = 0.5, "stale observation: paused, keys released"
        kb, es, clk, eng, ses = self.session([self.WALK] * 400)
        self.ticks(ses, clk, 3); self.assertEqual(kb.down_keys, {"right"})
        clk.t = round(clk.t + step, 3)
        old = replace(obs_at(clk.t), foreground=False, player=None, hp=None, marker=None)
        first = None
        for _ in range(200):                                                      # the same, ever older frame
            rec = ses.tick(old, None, None)
            if ses.stopped is not None:
                break
            self.assertIn(rec["sent"], (self.FOCUS, STALE))
            self.assertEqual(rec["sent"] == STALE, clk.t - old.t > ses.lim.stale_s)
            first = clk.t if first is None and rec["sent"] == STALE else first
            self.assertEqual(kb.down_keys, set())
            clk.t = round(clk.t + step, 3)
        self.assertIsNotNone(ses.stopped, "never stopped: a stalled capture read as a focus pause")
        self.assertIn("capture stalled", ses.stopped); self.assertEqual(ses.blocker["component"], "capture")
        self.assertAlmostEqual(clk.t - first, ses.lim.perception_stall_s, places=6)
        self.assertEqual(kb.down_keys, set()); self.assertEqual(eng.held, set())
        kb, es, clk, eng, ses = self.session([self.WALK] * 400)
        self.ticks(ses, clk, 3)
        for _ in range(400):
            clk.t = round(clk.t + step, 3)
            o = replace(obs_at(clk.t), foreground=False, player=None, hp=None, marker=None)
            self.assertEqual(ses.tick(o, None, None)["sent"], self.FOCUS)
        self.assertIsNone(ses.stopped); self.assertEqual(kb.down_keys, set())

    def test_the_session_time_limit_still_counts_while_paused(self):
        kb, es, clk, eng, ses = self.session([self.WALK] * 50, limits=SessionLimits(max_seconds=2.0))
        self.ticks(ses, clk, 3)
        self.background(ses, clk, 30)
        self.assertIn("session time limit", ses.stopped); self.assertEqual(kb.down_keys, set())

    def test_the_emergency_stop_still_acts_on_background_frames(self):
        kb, es, clk, eng, ses = self.session([self.WALK] * 50)
        self.ticks(ses, clk, 3)
        es.trigger("test"); self.background(ses, clk, 1)
        self.assertIn("emergency stop", ses.stopped); self.assertEqual(kb.down_keys, set())


class TestClosedLoopCombat(unittest.TestCase):
    def test_dense_monster_platform_stays_productive_under_the_farm_attack_rules(self):
        g0 = S.SimGame("104040001", 2); p = g0.s.platform; spans = [(p, a, b) for a, b in g0.w.spans[p] if b - a >= 4]
        g = S.SimGame("104040001", 2, n_monsters=8, monster_spans=spans)
        g2, ctl, ses, kb, eng, recs = run_keys("104040001", 2, 120, SmartPatrolConfig(enabled=True),
                                                 exec_cfg=ExecConfig(allow_attack=True), game=g)
        self.assertGreater(g.kills, 10); self.assertIsNone(ses.early)
        self.assertTrue(any("turning" in str(r["sent"]) for r in recs))         # the facing rule is in force


class TestToolConfig(unittest.TestCase):
    def test_attack_and_walk_keys_match_what_lab_batch_releases(self):
        f, x = FarmConfig(), ExecConfig()
        self.assertEqual((f.key_attack, f.key_left, f.key_right), (x.key_attack, x.key_left, x.key_right))

    def test_live_tool_stays_movement_only_without_attacks(self):
        import json as _json
        import time as _time
        import types
        from msbot import capture as C
        from msbot.smart_patrol import executor as E
        from tools import smart_patrol_session as T
        fix = Path(__file__).parent / "fixtures" / "real" / "marker_reference"
        img = cv2.imread(str(fix / _json.loads((fix / "labels.json").read_text())["stall_frame"]["file"])); n = [0]

        def grab():
            n[0] += 1; s0, d0 = C.check_image(img)
            return C.Frame(img, s0, d0, _time.monotonic(), n[0], True, "replay")
        seen = []

        class Spy(E.SmartPatrolSession):
            def __init__(self, ctl, engine, estop, log_dir=None, exec_cfg=ExecConfig(), *a, **k):
                seen.append((ctl.cfg.movement_only, exec_cfg.allow_attack)); super().__init__(ctl, engine, estop, log_dir, exec_cfg, *a, **k)
        # T.main is the lab tool's own process entry: it switches the lab mode on in os.environ for the rest of ITS
        # process. Run in-process here, the environment is restored afterwards, or every later window in this test
        # process is built in lab mode (test_f13_app_wiring test_b12_no_geometry_and_classic failed after this test).
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(E, "SmartPatrolSession", Spy), \
                mock.patch.dict(os.environ):
            T.main(["--map", "104040001", "--seconds", "1", "--runs-dir", tmp], source=types.SimpleNamespace(grab=grab),
                   confirm=lambda: self.fail("asked in a dry run"))
        self.assertEqual(seen, [(True, False)])


if __name__ == "__main__":
    unittest.main()
