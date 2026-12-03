"""C1 (2026-12-02): combat-path integration of the Smart Patrol session - offline, mocked keys only (FakeKeyboard, the
mock game; no real key, no game). Covers:
  - keep_walking parity: a "no new information" planner WAIT lets the bot's own running walk continue on its lease
    (combat sessions only, fresh frames only, never near a platform end); movement-only sessions are unchanged;
  - S7 from a SENT burst: an ATTACK decision that sent no burst (turn tap, interval, refused) withdraws its mark;
  - perception-failure stops: no usable monster picture (combat) or no fresh observation for perception_stall_s ->
    latched stop, every key released, one blocker record and ONE notice; short outages never stop;
  - shared state: the gate's target tracking resets on a displacement / level change; combat + potions + navigation
    together in the integrated mock (tests/smart_patrol_sim_vitals.CombatGame; SIMULATOR ASSUMPTIONS labelled there)."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from smart_patrol_sim_vitals import CombatGame, run_vitals  # noqa: E402
from test_input_owner import engine  # noqa: E402
from test_smart_patrol_i1_safety import mon, obs_at  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.smart_patrol import controller as C  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView, usable  # noqa: E402
from msbot.smart_patrol.world import State as WState  # noqa: E402

POT = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end", mp_potion_pct=20.0)
COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)


def walk_held(r):
    return bool(set(r.get("held") or []) & {"left", "right"})


def combat_run(mid="104030001", seed=1, seconds=120, farm_cfg=POT, **gkw):
    notes = []
    g = CombatGame(mid, seed, contact_dmg=gkw.pop("contact_dmg", 8.0), **{**CombatGame.MEASURED, **gkw})
    out = run_vitals(mid, seed, seconds, farm_cfg=farm_cfg, game=g, cfg=COMBAT, exec_cfg=ExecConfig(allow_attack=True),
                     notify=notes.append)
    return out + (notes,)


BLANK = np.zeros((600, 800, 3), np.uint8)       # a frame without a Lie Detector (attacks need the check)


def attack(x, direction):
    d = Decision(State.ATTACK, "in range", "attack", direction, mon(x), x - 400.0)
    return Intent("ATTACK", "attack", "in range", 3, decision=d)


def make(intents, cfg=COMBAT, limits=SessionLimits(max_seconds=1e9), notify=None, allow_attack=True):
    """the real session with a scripted controller (as tests/test_smart_patrol_i1_safety); its tick is replaced."""
    kb, es, clk, eng = engine(None)
    ctl = Controller(S.geojson("104040001"), FarmConfig(), cfg)
    it = iter(intents)
    ctl.tick = lambda *a, **k: next(it)
    ses = SmartPatrolSession(ctl, eng, es, None, ExecConfig(allow_attack=allow_attack), limits, clock=clk,
                             notify=notify)
    return kb, es, clk, eng, ses


def tick(ses, clk, mv=None, dt=0.1, age=0.0, offset=(2, 1, 0.9), hp=100.0, player=True, image=BLANK):
    clk.t = round(clk.t + dt, 3)
    o = obs_at(clk.t - age, hp=hp)
    if not player:
        o = replace(o, player=None)
    m = mv(clk.t) if callable(mv) else mv
    return ses.tick(o, offset, m, image=image)


def good_mv(t):
    return MonsterView("rb8", True, (), t - 0.3, int(t * 10))


# ---------------------------------------------------------------------------------------------------------- keep_walking
class TestKeepWalkingController(unittest.TestCase):
    """the real Controller on mock frames; the planner's decisions are scripted after the platform is confirmed."""

    def setUp(self):
        mid = "104030001"
        g0 = S.SimGame(mid, 1)
        p, (a, b) = max(((q, sp) for q in g0.region for sp in g0.w.spans[q]), key=lambda v: v[1][1] - v[1][0])
        self.g = S.SimGame(mid, 1, start=(p, (a + b) / 2), n_monsters=0)
        self.mid_x = (a + b) / 2 + self.g.off[0]                    # marker x of the middle (registration offset)
        self.bounds = (a + self.g.off[0], b + self.g.off[0])

    def ctl_on_platform(self, cfg=COMBAT):
        ctl = Controller(self.g.j, FarmConfig(), cfg)
        wait = Decision(State.WAIT, "no monster visible - not searching yet")
        ctl.planner.decide = lambda *a, **k: wait
        for _ in range(40):                                         # stand still: calibrate + confirm the platform
            o, off, mv = self.g.observe(); it = ctl.tick(o, off, mv, self.g.t); self.g.apply(None)
        self.assertEqual((ctl.mode, ctl.platform), ("FARM", self.g.s.platform), it.reason)
        return ctl

    def step(self, ctl, d, age=0.0, marker_x=None):
        ctl.planner.decide = lambda *a, **k: d
        o, off, mv = self.g.observe()
        if marker_x is not None:
            o = replace(o, marker=(marker_x, o.marker[1]))
        it = ctl.tick(replace(o, t=o.t - age), off, mv, self.g.t)
        self.g.apply(None)
        return it

    WALK = Decision(State.APPROACH, "mock 200 px to the right", "right", "right")
    CACHED = Decision(State.WAIT, "monster list is cached (500 ms old) - waiting for a fresh scan", keep_walking=True)

    def test_a_cached_wait_after_its_own_walk_keeps_that_walk(self):
        ctl = self.ctl_on_platform()
        self.assertEqual(self.step(ctl, self.WALK).action, "right")
        it = self.step(ctl, self.CACHED)
        self.assertEqual((it.state, it.action, it.keep_walking), ("WAIT", None, "right"))
        self.assertEqual(self.step(ctl, self.CACHED).keep_walking, "right")          # still the same running walk

    def test_movement_only_old_frames_other_waits_and_no_own_walk_never_keep(self):
        ctl = self.ctl_on_platform(SmartPatrolConfig(enabled=True, movement_only=True))
        self.step(ctl, self.WALK); self.assertIsNone(self.step(ctl, self.CACHED).keep_walking)
        ctl = self.ctl_on_platform()
        self.assertIsNone(self.step(ctl, self.CACHED).keep_walking)                  # no walk of its own runs
        self.step(ctl, self.WALK)
        self.assertIsNone(self.step(ctl, self.CACHED, age=0.5).keep_walking)        # frame older than max_obs_age_s
        self.step(ctl, self.WALK)
        hold = Decision(State.WAIT, "holding: engaged target not visible for 0.2s")  # no keep_walking flag
        self.assertIsNone(self.step(ctl, hold).keep_walking)
        self.assertIsNone(self.step(ctl, self.CACHED).keep_walking)                  # that WAIT ended the walk

    def test_never_near_the_platform_end_in_the_walk_direction(self):
        ctl = self.ctl_on_platform()
        self.g.s = WState(platform=self.g.s.platform, x=self.bounds[1] - self.g.off[0] - 2.0)   # 2 px before the end
        for _ in range(3):
            self.step(ctl, self.WALK)
        self.assertLess(self.bounds[1] - self.g.observe()[0].marker[0], 2 * ctl.planner.cfg.edge_lookahead_px)
        self.assertIsNone(self.step(ctl, self.CACHED).keep_walking)                  # toward the end: stopped
        self.step(ctl, replace(self.WALK, action="left", direction="left"))
        self.assertEqual(self.step(ctl, self.CACHED).keep_walking, "left")           # away from it: kept

    def test_the_stuck_tracking_survives_a_kept_walk(self):
        ctl = self.ctl_on_platform()
        self.step(ctl, self.WALK); w = ctl.walk
        self.step(ctl, self.CACHED)
        self.assertEqual(ctl.walk, w)                                                # not reset by the continuation


class TestKeepWalkingSession(unittest.TestCase):
    def test_the_session_keeps_exactly_that_held_walk_and_sends_nothing(self):
        walk, keep = Intent("APPROACH", "right", "walk", 3), Intent("WAIT", None, "cached", 3, keep_walking="right")
        kb, es, clk, eng, ses = make([walk, keep, keep, Intent("WAIT", None, "no monster", 3)])
        tick(ses, clk, good_mv); n = len(kb.events)
        r1 = tick(ses, clk, good_mv); r2 = tick(ses, clk, good_mv)
        self.assertTrue(r1["sent"].startswith("still walking") and r2["sent"].startswith("still walking"))
        self.assertEqual(len(kb.events), n); self.assertEqual(kb.down_keys, {"right"})   # no renewal, no release
        tick(ses, clk, good_mv)                                                    # an ordinary WAIT releases it
        self.assertEqual(kb.down_keys, set())

    def test_the_lease_still_ends_the_kept_walk(self):
        walk, keep = Intent("APPROACH", "right", "walk", 3), Intent("WAIT", None, "cached", 3, keep_walking="right")
        kb, es, clk, eng, ses = make([walk] + [keep] * 10)
        tick(ses, clk, good_mv)
        for _ in range(10):
            tick(ses, clk, good_mv); eng.check_leases()
        self.assertEqual(kb.down_keys, set())                                      # released by the lease (0.5 s)

    def test_nothing_held_or_another_key_set_is_never_kept(self):
        keep = Intent("WAIT", None, "cached", 3, keep_walking="right")
        kb, es, clk, eng, ses = make([Intent("TRAVEL", "right+up", "entry", 3), keep, keep])
        tick(ses, clk, good_mv); self.assertEqual(kb.down_keys, {"right", "up"})
        r = tick(ses, clk, good_mv)
        self.assertFalse(r["sent"].startswith("still walking")); self.assertEqual(kb.down_keys, set())
        r = tick(ses, clk, good_mv)
        self.assertEqual(r["sent"], "-")


class TestKeepWalkingClosedLoop(unittest.TestCase):
    def test_combat_walks_are_no_longer_cut_by_cached_pictures_and_nothing_unsafe_follows(self):
        g, ctl, ses, kb, recs, truth, notes = combat_run(seconds=120)
        cut = sum(1 for a, b in zip(recs, recs[1:]) if walk_held(a) and b["state"] == "WAIT" and not walk_held(b)
                  and not b["sent"].startswith("still walking"))
        kept = sum(1 for r in recs if r["sent"].startswith("still walking"))
        self.assertGreater(kept, 10); self.assertLessEqual(cut, 3)
        self.assertIsNone(ses.early); self.assertEqual(g.violations, []); self.assertEqual(ses.events["displaced"], 0)
        self.assertGreater(g.kills, 0)

    def test_movement_only_decisions_are_identical_with_or_without_the_c1_semantics(self):
        def run(c1):
            if not c1:
                kw, nb = C.Controller._keep_walk, C.Controller.no_burst
                C.Controller._keep_walk = lambda self, d, obs, now: None; C.Controller.no_burst = lambda self: None
            try:
                g = CombatGame("100040000", 2, contact_dmg=8.0, **CombatGame.MEASURED)
                return run_vitals("100040000", 2, 120, farm_cfg=POT, game=g,
                                  cfg=SmartPatrolConfig(enabled=True, movement_only=True))[4]
            finally:
                if not c1:
                    C.Controller._keep_walk, C.Controller.no_burst = kw, nb
        key = lambda r: (r["state"], r["action"], r["reason"], r["sent"], tuple(r["held"]), r.get("potion"))  # noqa: E731
        self.assertEqual([key(r) for r in run(True)], [key(r) for r in run(False)])


# ---------------------------------------------------------------------------------------------------------- S7
class TestS7FromASentBurst(unittest.TestCase):
    def test_no_burst_withdraws_only_the_last_decision_mark(self):
        ctl = Controller(S.geojson("104040001"), FarmConfig(), COMBAT)
        ctl._s7_prev, ctl.last_attack_t = 1.0, 5.0                 # as _farm leaves it after an ATTACK decision at 5.0
        ctl.no_burst(); self.assertEqual(ctl.last_attack_t, 1.0)
        ctl.no_burst(); self.assertEqual(ctl.last_attack_t, 1.0)   # only once

    def test_a_turn_tap_withdraws_the_mark_a_burst_keeps_it(self):
        kb, es, clk, eng, ses = make([attack(360.0, "left"), attack(430.0, "right")])
        ses.ctl._s7_prev, ses.ctl.last_attack_t = -1e9, 0.1
        r = tick(ses, clk, good_mv)                                  # facing right, target left: a turn tap only
        self.assertIn("turning left", r["sent"]); self.assertEqual(ses.ctl.last_attack_t, -1e9)
        ses.ctl._s7_prev, ses.ctl.last_attack_t = -1e9, 0.2
        clk.t += 0.5
        r = tick(ses, clk, good_mv)                                  # target in front: a burst
        self.assertIn("attack burst", r["sent"]); self.assertEqual(ses.ctl.last_attack_t, 0.2)

    def test_closed_loop_bursts_only_on_pictures_after_the_previous_burst_and_never_stale(self):
        for mid in ("104030001", "105050000"):
            g, ctl, ses, kb, recs, truth, notes = combat_run(mid, seconds=120)
            last = None; n = 0
            for r in recs:
                if r["burst"]:
                    n += 1
                    self.assertIsNotNone(r["mv_t"]); self.assertLessEqual(r["t"] - r["mv_t"], 0.8 + 1e-6, mid)
                    if last is not None:
                        self.assertGreater(r["mv_t"], last, mid)
                    self.assertIsNotNone(r["game_platform"], mid)
                    self.assertNotIn(r["state"], ("CLIMB", "JUMP"), mid)
                    last = r["t"]
            self.assertGreater(n, 5, mid)


# ---------------------------------------------------------------------------------------------------------- stalls
class TestPerceptionStall(unittest.TestCase):
    def test_a_permanent_monster_recognition_stall_stops_once_with_a_notice(self):
        g, ctl, ses, kb, recs, truth, notes = combat_run(seconds=80, outages=[(20.0, 1e9)])
        self.assertIn("no usable monster picture for 30 s", ses.early)
        self.assertEqual(ses.blocker["component"], "monster recognition")
        self.assertTrue(49.5 <= ses.blocker["t"] <= 51.0, ses.blocker)              # last usable picture ~20 s + 30 s
        self.assertEqual(len(notes), 1); self.assertIn("monster recognition failed", notes[0])
        self.assertEqual(ses.keydowns_after_stop, 0); self.assertEqual(ses.keys_held_after_stop, [])

    def test_short_outages_and_a_slow_spell_never_stop_and_combat_resumes(self):
        g, ctl, ses, kb, recs, truth, notes = combat_run(seconds=120, outages=[(20.0, 30.0), (60.0, 70.0)])
        self.assertIsNone(ses.early); self.assertEqual(notes, [])
        self.assertTrue(any(r["burst"] for r in recs if r["t"] > 72.0))

    def test_a_source_reporting_failure_or_only_too_old_pictures_stops(self):
        g, ctl, ses, kb, recs, truth, notes = combat_run(seconds=80, rb8_bad=[(10.0, 60.0)])
        self.assertIn("no usable monster picture", ses.early)
        g, ctl, ses, kb, recs, truth, notes = combat_run(seconds=40, rb8_lat=(0.9, 1.0))
        self.assertIn("no usable monster picture", ses.early)
        self.assertEqual(sum(r["burst"] for r in recs), 0)                         # S6: never an attack meanwhile

    def test_movement_only_never_needs_a_monster_source(self):
        kb, es, clk, eng, ses = make([Intent("WAIT", None, "no monster", 3)] * 700,
                                       cfg=SmartPatrolConfig(enabled=True, movement_only=True))
        for _ in range(700):
            tick(ses, clk, None)
        self.assertIsNone(ses.stopped)

    def test_a_capture_stall_stops_after_30_s_a_short_one_resumes(self):
        notes = []
        kb, es, clk, eng, ses = make([Intent("WAIT", None, "standing", 3)] * 800,
                                       cfg=SmartPatrolConfig(enabled=True, movement_only=True), notify=notes.append)
        for _ in range(50):
            tick(ses, clk, age=1.0)                                  # 5 s of stale frames
        tick(ses, clk); self.assertIsNone(ses.stopped)
        recs = [tick(ses, clk, age=1.0) for _ in range(305)]
        self.assertIn("capture stalled", ses.stopped); self.assertEqual(ses.blocker["component"], "capture")
        self.assertEqual(len(notes), 1); self.assertEqual(kb.events, [])
        self.assertTrue(recs[298]["sent"].startswith("stale observation"))         # paused until 30 s

    def test_existing_perception_stops_get_the_record_other_stops_do_not(self):
        for case, comp in (("lost", "character detection"), ("hp", "HP bar reading"), ("map", "map registration"),
                           ("estop", None), ("low_hp", None)):
            notes = []
            kb, es, clk, eng, ses = make([Intent("WAIT", None, "standing", 3)] * 200, notify=notes.append)
            tick(ses, clk, good_mv)
            for _ in range(80):
                if case == "lost":
                    tick(ses, clk, good_mv, player=False)
                elif case == "hp":
                    clk.t = round(clk.t + 0.1, 3)
                    ses.tick(replace(obs_at(clk.t), hp=None), (2, 1, 0.9), good_mv(clk.t), image=BLANK)
                elif case == "map":
                    tick(ses, clk, good_mv, offset=None)
                elif case == "estop":
                    es.trigger("test"); tick(ses, clk, good_mv)
                else:
                    tick(ses, clk, good_mv, hp=20.0)
                if ses.stopped:
                    break
            self.assertIsNotNone(ses.stopped, case)
            if comp is None:
                self.assertIsNone(ses.blocker, case); self.assertEqual(notes, [], case)
            else:
                self.assertEqual(ses.blocker["component"], comp, case); self.assertEqual(len(notes), 1, case)
            if case in ("lost", "hp"):                                            # the stop texts are unchanged
                self.assertEqual(ses.stopped, {"lost": "character lost", "hp": "HP unreadable"}[case])

    def test_a_failing_notifier_never_prevents_the_stop(self):
        def boom(text):
            raise RuntimeError("notifier down")
        kb, es, clk, eng, ses = make([Intent("SEARCH", "right", "walk", 3)] * 400, notify=boom,
                                       limits=SessionLimits(max_seconds=1e9, perception_stall_s=2.0))
        for _ in range(30):
            tick(ses, clk, None)
        self.assertIn("no usable monster picture", ses.stopped); self.assertEqual(kb.down_keys, set())

    def test_a_picture_dated_in_the_future_is_not_usable(self):
        self.assertTrue(usable(MonsterView("rb8", True, (), 9.6), 10.0, 0.8))
        self.assertFalse(usable(MonsterView("rb8", True, (), 10.2), 10.0, 0.8))   # another clock
        self.assertFalse(usable(MonsterView("rb8", False, (), 9.9), 10.0, 0.8))
        self.assertFalse(usable(MonsterView("rb8", True, (), 9.0), 10.0, 0.8))
        self.assertFalse(usable(None, 10.0, 0.8))


# ---------------------------------------------------------------------------------------------------------- shared state
class TestSharedState(unittest.TestCase):
    def test_the_gate_forgets_its_target_after_a_displacement_or_a_level_change(self):
        for ev in (dict(recovered="displaced"), dict(accepted_level_change=(3, 4))):
            kb, es, clk, eng, ses = make([attack(430.0, "right")] * 3 + [Intent("WAIT", None, "moved", 4, **ev)])
            for _ in range(3):
                tick(ses, clk, good_mv)
            self.assertGreater(ses.attack_gate._atk_bursts, 0)
            tick(ses, clk, good_mv)
            self.assertEqual(ses.attack_gate._atk_bursts, 0, ev); self.assertIsNone(ses.attack_gate._atk_x, ev)

    def test_combat_potions_and_navigation_together(self):
        """the integrated mock on 3 maps, measured latency: nothing unsafe, potions on platforms only, verified only."""
        for mid in ("104030001", "100040000", "101010102"):
            g, ctl, ses, kb, recs, truth, notes = combat_run(mid, seconds=150, contact_dmg=12.0)
            with self.subTest(map=mid):
                self.assertEqual(ses.keydowns_after_stop, 0); self.assertEqual(ses.keys_held_after_stop, [])
                self.assertTrue(all(d[3] for d in g.drinks))                   # potions only on a platform
                self.assertFalse([r for r in recs if r["burst"] and (r["game_platform"] is None
                                                                     or r["state"] in ("CLIMB", "JUMP"))])
                self.assertFalse([r for r in recs if r.get("level_change") and r.get("verified") is False
                                  and ctl.cfg.validate_transitions])
                self.assertEqual(g.violations, [])
                if ses.early:                                                  # only genuine safety stops
                    self.assertRegex(ses.early, "HP|no movement|character|map")


# ------------------------------------------------------------------------------------------------ HP unreadable (D47)
class TestHpUnreadable(unittest.TestCase):
    """Combat sessions follow the farm loop's rule (D47): a foreground frame without an HP reading releases every key
    and pauses - no burst, no potion, no walk on it. Found 2026-12-03 by the end-to-end rehearsal: on recorded HHG II
    frames without an HP reading the combat session sent 2 attack bursts. Movement-only sessions are unchanged."""

    def unread(self, ses, clk, mv=good_mv):
        clk.t = round(clk.t + 0.1, 3)
        return ses.tick(replace(obs_at(clk.t), hp=None), (2, 1, 0.9), mv(clk.t) if callable(mv) else mv, image=BLANK)

    def test_no_burst_and_no_walk_on_a_frame_without_hp(self):
        kb, es, clk, eng, ses = make([attack(430.0, "right")] * 4 + [Intent("SEARCH", "right", "walk", 3)] * 4)
        tick(ses, clk, good_mv)                                                  # a burst on a normal frame ...
        self.assertTrue([e for e in kb.events if e[:2] == ("down", "ctrl")])
        n, bursts = len(kb.events), ses.attack_gate.status.attacks
        r = self.unread(ses, clk)                                                # ... none on a frame without HP
        self.assertEqual(r["sent"], "HP not readable: paused, keys released")
        self.assertEqual((ses.attack_gate.status.attacks, eng.held), (bursts, set()))
        self.assertFalse([e for e in kb.events[n:] if e[0] == "down"])
        self.assertIsNone(ses.stopped)                                           # a pause, not a stop

    def test_a_walk_is_released_at_once_and_resumes_on_the_next_readable_frame(self):
        kb, es, clk, eng, ses = make([Intent("SEARCH", "right", "walk", 3)] * 6)
        tick(ses, clk, good_mv); self.assertEqual(eng.held, {"right"})
        self.unread(ses, clk); self.assertEqual(eng.held, set())
        tick(ses, clk, good_mv); self.assertEqual(eng.held, {"right"})

    def test_the_stop_after_one_second_is_unchanged(self):
        kb, es, clk, eng, ses = make([Intent("WAIT", None, "standing", 3)] * 40)
        tick(ses, clk, good_mv)
        for _ in range(9):
            self.unread(ses, clk)
        self.assertIsNone(ses.stopped)                                           # 0.9 s: paused only
        for _ in range(3):
            self.unread(ses, clk)
        self.assertEqual(ses.stopped, "HP unreadable"); self.assertEqual(ses.blocker["component"], "HP bar reading")

    def test_a_background_frame_is_not_unreadable(self):
        kb, es, clk, eng, ses = make([Intent("SEARCH", "right", "walk", 3)] * 4)
        clk.t = round(clk.t + 0.1, 3)
        r = ses.tick(replace(obs_at(clk.t), hp=None, foreground=False), (2, 1, 0.9), good_mv(clk.t), image=BLANK)
        self.assertNotEqual(r["sent"], "HP not readable: paused, keys released")   # no verdict (B2), as the farm loop

    def test_movement_only_sessions_are_unchanged(self):
        kb, es, clk, eng, ses = make([Intent("SEARCH", "right", "walk", 3)] * 4,
                                     cfg=SmartPatrolConfig(enabled=True, movement_only=True), allow_attack=False)
        tick(ses, clk, None); self.assertEqual(eng.held, {"right"})
        r = self.unread(ses, clk, None)
        self.assertNotEqual(r["sent"], "HP not readable: paused, keys released"); self.assertEqual(eng.held, {"right"})

    def test_closed_loop_with_unreadable_hp_windows(self):
        """The integrated mock with HP unreadable on 3 % of frames and two 0.5 s windows: no burst and no potion on
        such a frame, nothing unsafe, no extra stop."""
        g, ctl, ses, kb, recs, truth, notes = combat_run("104030001", seconds=150, contact_dmg=12.0,
                                                          unreadable_p=0.03, unreadable=((40.0, 40.5), (90.0, 90.5)))
        paused = [r for r in recs if r.get("sent") == "HP not readable: paused, keys released"]
        self.assertGreater(len(paused), 20)
        self.assertFalse([r for r in paused if r["burst"]])
        self.assertFalse([r for r in recs if r["burst"] and r.get("hp") is None])
        self.assertEqual(ses.keydowns_after_stop, 0); self.assertEqual(g.violations, [])
        self.assertNotEqual(ses.early, "HP unreadable")
        self.assertGreater(g.kills, 0)                                           # combat still works around the pauses


# ------------------------------------------------------------------------------------------------------------ lifecycle
class TestTickAfterStop(unittest.TestCase):
    def test_a_tick_after_stop_reports_stopped_and_sends_nothing(self):
        """A host that ticks once more after stop() gets the 'stopped' record, also when the session wrote a log:
        stop() has closed it by then. (Found by the end-to-end rehearsal, 2026-12-02: that tick raised ValueError
        from the closed log - with every key already released, but a host loop would have ended in an exception.)"""
        import shutil
        import tempfile
        kb, es, clk, eng, ses = make([attack(430.0, "right")] * 3)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        ses.log = open(d / "session.jsonl", "w", encoding="utf-8")
        tick(ses, clk, good_mv)
        self.assertEqual(ses.stop("stopped by the host"), "stopped by the host")
        n = len(kb.events)
        for _ in range(3):
            r = tick(ses, clk, good_mv)
            self.assertEqual(r["sent"], "stopped: stopped by the host")
        self.assertEqual(eng.held, set()); self.assertFalse([e for e in kb.events[n:] if e[0] == "down"])
        rows = (d / "session.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 2); self.assertIn('"end": "stopped by the host"', rows[-1])   # the log ends at the stop


if __name__ == "__main__":
    unittest.main()
