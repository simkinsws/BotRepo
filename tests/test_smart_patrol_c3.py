"""0.1.6 "Combat & Job Support", package C3 = M6.4 (jump attack in place) + M6.5 (moving jump attack), OFFLINE, phase A.

msbot/smart_patrol/jump_attack.py; proposal C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md
(revision 3: C3 row, R2.2, R2.3). LIVE USE IS NOT APPROVED: JUMP_ATTACK_LIVE_APPROVED is False and no run
authorization can name "jump_attack"; the tests below that exercise the new paths PATCH the constant and pass a
test-only authorization naming it. Covered:
  - inert: not requested, not live, not authorized BY NAME (a C2-style authorization does not cover it), not a combat
    session, unknown kinds or keys outside the session's list -> no jump attack, the decisions and keys of C2;
  - the policy row: RECOGNIZED, combat, patrol, on a verified platform, decided with its room - never LOCATED / MISSING,
    climb, jump approach / air, recover, travel or paused;
  - the controller's choice (real Controller on mock frames): in place at rest, advance on an approach within the
    measured reach, retreat at contact when the range still reaches, the speed-aware end margin on both sides, the
    overhead rule, no measured speed -> no moving kind, the double-tap key rule; the landing (WAIT within the airtime,
    verified on the same platform, the existing displaced path elsewhere - never verified);
  - the session's sequence on a fake keyboard: the exact key order per kind, the gate's turn-first / interval rules
    unchanged, every refusal sends NOTHING (never the jump or the attack alone), defence in depth at execution;
  - small closed loops (SIMULATED; tests/smart_patrol_sim_drops.PhysGame + JumpGame below: SIMULATOR ASSUMPTIONS):
    0 falls caused, every jump-attack landing on its take-off platform and verified, no key while airborne outside the
    sequence, the end margin at every take-off, every key in the session's list, K1 / K2 on the rows, and identity
    with jump attacks not set up.
Fake keyboards only: no real key, no game, no grant."""
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from smart_patrol_sim_drops import PhysGame  # noqa: E402
from test_input_owner import engine  # noqa: E402
from test_smart_patrol_i1_safety import mon  # noqa: E402
from test_smart_patrol_stage2 import rig  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.smart_patrol import jump_attack as JA  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol.controller import Controller, Episode, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402
from msbot.smart_patrol.world import State as WState  # noqa: E402

COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)
KEYS = ("alt", "ctrl", "down", "left", "right", "up")            # a combat session's keys (basic attack on Ctrl)
MID, PLAT = "104030001", 1                                       # a long platform with no floor just above it


def ALLOW(cap):
    """a run authorization that names jump attacks (tests only: none exists)."""
    return (True, None) if cap == JA.CAPABILITY else (False, f"no run authorization names {cap!r}")


def C2_ONLY(cap):
    """an authorization that names the C2 capabilities only: it must NOT cover jump attacks."""
    return (cap in ("skill", "mp_potions"), None)


@contextmanager
def live(value=True):
    with mock.patch.object(JA, "JUMP_ATTACK_LIVE_APPROVED", value):
        yield


def exec_cfg(kinds=JA.KINDS, authorize=ALLOW, keys=KEYS, **kw):
    return ExecConfig(allow_attack=True, jump_attack=kinds, authorize=authorize, session_keys=keys, **kw)


def downs(kb):
    return [k for e, k in kb.events if e == "down"]


# ------------------------------------------------------------------------------------------------------------- inert
class TestInert(unittest.TestCase):
    def session(self, ex, value=False, cfg=COMBAT):
        kb, es, clk, eng = engine(None)
        ctl = Controller(S.geojson(MID), FarmConfig(), cfg)
        with live(value):
            ses = SmartPatrolSession(ctl, eng, es, None, ex, SessionLimits(max_seconds=1e9), clock=clk)
        return ctl, ses

    def test_the_constant_is_false_and_the_capability_has_its_own_name(self):
        self.assertIs(JA.JUMP_ATTACK_LIVE_APPROVED, False)
        self.assertEqual(JA.CAPABILITY, "jump_attack")
        self.assertEqual(ExecConfig().jump_attack, ()); self.assertIsNone(ExecConfig().authorize)

    def test_not_requested_nothing_is_set_up_and_nothing_is_recorded(self):
        ctl, ses = self.session(ExecConfig(allow_attack=True, session_keys=KEYS), value=True)
        self.assertIsNone(ctl.jattack); self.assertIsNone(ses.jump_refused)

    def test_every_missing_condition_refuses_fail_closed(self):
        boom = mock.Mock(side_effect=RuntimeError("x"))
        cases = [(exec_cfg(), False, "JUMP_ATTACK_LIVE_APPROVED is False"),
                 (exec_cfg(authorize=None), True, "no run authorization names 'jump_attack'"),
                 (exec_cfg(authorize=C2_ONLY), True, "no run authorization names 'jump_attack'"),
                 (exec_cfg(authorize=lambda cap: ("yes", None)), True, "no run authorization names 'jump_attack'"),
                 (exec_cfg(authorize=lambda cap: True), True, "an invalid answer"),
                 (exec_cfg(authorize=boom), True, "could not be checked"),
                 (exec_cfg(keys=("ctrl", "left", "right")), True, "keys ['alt'] are not this session's keys"),
                 (exec_cfg(keys=()), True, "are not this session's keys"),
                 (exec_cfg(kinds=("backflip",)), True, "unknown jump attack kinds"),
                 (replace(exec_cfg(), allow_attack=False), True, "not a combat session")]
        for ex, value, why in cases:
            with self.subTest(why=why):
                ctl, ses = self.session(ex, value)
                self.assertIsNone(ctl.jattack); self.assertIn(why, ses.jump_refused)

    def test_set_up_only_with_everything(self):
        ctl, ses = self.session(exec_cfg(), True)
        self.assertIsInstance(ctl.jattack, JA.JumpAttacks); self.assertIsNone(ses.jump_refused)
        self.assertEqual(ctl.jattack.kinds, JA.KINDS)

    def test_the_end_record_says_why_or_what(self):
        for value, key in ((False, "jump_attack_refused"), (True, "jump_attack")):
            with self.subTest(live=value):
                kb, es, clk, eng = engine(None)
                tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
                ctl = Controller(S.geojson(MID), FarmConfig(), COMBAT)
                with live(value):
                    ses = SmartPatrolSession(ctl, eng, es, tmp, exec_cfg(), SessionLimits(max_seconds=1e9), clock=clk)
                ses.stop("test end")
                end = [ln for ln in (tmp / "session.jsonl").read_text().splitlines() if '"end"' in ln][-1]
                self.assertIn(f'"{key}"', end)


# ------------------------------------------------------------------------------------------------------------ policy
class TestPolicyRow(unittest.TestCase):
    OK = P.Activity("patrol", True, True, False, True, False, True, True)

    def test_allowed_only_recognized_patrol_on_a_verified_platform_with_its_room(self):
        rec, loc_, miss = P.Snapshot(P.RECOGNIZED), P.Snapshot(P.LOCATED), P.Snapshot(P.MISSING)
        self.assertEqual(P.permit(rec, JA.ACTION, self.OK), (True, ""))
        for snap in (loc_, miss):
            self.assertFalse(P.permit(snap, JA.ACTION, self.OK)[0])
        loc_act = replace(self.OK, located_walk=True)
        self.assertFalse(P.permit(loc_, JA.ACTION, loc_act)[0])                      # LOCATED: walks only
        for change in (dict(phase="climb"), dict(phase="jump approach"), dict(phase="jump air"), dict(phase="recover"),
                       dict(phase="travel"), dict(phase="paused"), dict(phase="latched"), dict(phase="other"),
                       dict(on_platform=False), dict(verified=False), dict(combat=False), dict(jump_room=False)):
            with self.subTest(**change):
                ok, why = P.permit(rec, JA.ACTION, replace(self.OK, **change))
                self.assertFalse(ok); self.assertTrue(why.startswith(("jump attack refused", "attack refused")), why)

    def test_never_combined_with_other_keys_and_the_old_rows_are_unchanged(self):
        rec = P.Snapshot(P.RECOGNIZED)
        self.assertFalse(P.permit(rec, JA.ACTION + "+left", self.OK)[0])
        base = P.Activity("patrol", True, True, False, True, False, True)               # C2's Activity (no room)
        for action in ("attack", "left", "jump", "up", "potion", "mp_potion"):
            self.assertEqual(P.permit(rec, action, base), P.permit(rec, action, self.OK))


# ------------------------------------------------------------------------------------------------ controller choice
class TestChoice(unittest.TestCase):
    """the real Controller on mock frames (as tests/test_smart_patrol_c1.TestKeepWalkingController); the planner's
    decisions are scripted after the platform is confirmed; the jump attacks are attached as the session would."""

    def setUp(self):
        self.g = S.SimGame(MID, 1, start=(PLAT, 60.0), n_monsters=0)
        self.ctl = Controller(self.g.j, FarmConfig(), COMBAT)
        self.ctl.jattack = JA.JumpAttacks(JA.KINDS, 16.0)
        wait = Decision(State.WAIT, "no monster visible - not searching yet")
        self.ctl.planner.decide = lambda *a, **k: wait
        for _ in range(40):
            o, off, mv = self.g.observe(); it = self.ctl.tick(o, off, mv, self.g.t); self.g.apply(None)
        self.assertEqual((self.ctl.mode, self.ctl.platform), ("FARM", PLAT), it.reason)
        self.assertTrue(self.ctl.height_trusted and self.ctl._marker_still())

    def step(self, d, age=0.0, n=1, burst=False):
        """n ticks deciding d; no session here, so no burst is sent: the S7 mark is withdrawn as the session does
        (Controller.no_burst) unless burst=True."""
        self.ctl.planner.decide = lambda *a, **k: d
        for _ in range(n):
            o, off, mv = self.g.observe()
            it = self.ctl.tick(replace(o, t=o.t - age), off, mv, self.g.t)
            self.g.apply(None)
            if not burst:
                self.ctl.no_burst()
        return it

    @staticmethod
    def attack(dx, direction="right"):
        return Decision(State.ATTACK, f"mock in range ({abs(dx):.0f} <= 70 px)", "attack", direction, mon(400.0 + dx),
                        dx)

    @staticmethod
    def approach(dx, direction="right", feet=450.0):
        return Decision(State.APPROACH, f"mock {abs(dx):.0f} px to the {direction}", direction, direction,
                        mon(400.0 + dx, feet), dx)

    def kinds(self, *k):
        self.ctl.jattack.kinds = k

    def test_in_place_at_rest_replaces_the_standing_attack_and_keeps_the_reason(self):
        self.kinds("in_place")
        it = self.step(self.attack(20.0), burst=True)
        self.assertEqual((it.state, it.action), ("ATTACK", JA.ACTION))
        self.assertEqual(it.reason, "mock in range (20 <= 70 px)")                    # K1 case B reads it
        self.assertTrue(self.ctl.jattack.ready(it)); self.assertEqual(self.ctl.jattack.plan.kind, "in_place")
        self.assertAlmostEqual(self.ctl.last_attack_t, self.g.t - S.TICK, places=6)    # the S7 mark of an ATTACK
        self.assertTrue(self.ctl.activity(it, combat=True).jump_room)

    def test_in_place_needs_rest_a_fresh_frame_patrol_no_episode_and_a_trusted_height(self):
        self.kinds("in_place")
        self.assertEqual(self.step(self.attack(20.0), age=0.5).action, "attack")      # older than max_obs_age_s
        for name, attr, value in (("moving", "_marker_still", lambda: False), ("climb", "mode", "CLIMB"),
                                  ("travel", "mode", "TRAVEL"), ("jump leg", "mode", "JUMP"),
                                  ("episode", "episode", Episode(0.0)),
                                  ("untrusted height", "height_trusted", False)):
            with self.subTest(name):
                saved = getattr(self.ctl, attr)
                setattr(self.ctl, attr, value)
                d = self.attack(20.0)
                it = self.ctl.jattack.decide(self.ctl, d, self.g.observe()[0], self.ctl.last_loc, self.g.t)
                setattr(self.ctl, attr, saved)
                self.assertIs(it, d); self.assertIsNone(self.ctl.jattack.plan)

    def test_a_stance_held_or_located_reading_never_jumps(self):
        self.kinds("in_place")
        o = self.g.observe()[0]; d = self.attack(20.0)
        held = replace(self.ctl.last_loc, reason="stance: standing on platform 1 (read rope 0; no up / down / jump since)")
        self.assertIs(self.ctl.jattack.decide(self.ctl, d, o, held, self.g.t), d)
        self.ctl.snap = P.Snapshot(P.LOCATED)
        self.assertIs(self.ctl.jattack.decide(self.ctl, d, o, self.ctl.last_loc, self.g.t), d)

    def test_never_within_the_turn_margin_of_an_end(self):
        self.kinds("in_place")
        a, b = self.ctl._span(PLAT, 60.0)
        for x in (a + 1.0, b - 1.0):
            with self.subTest(x=x):
                self.g.s = WState(platform=PLAT, x=x)
                self.step(Decision(State.WAIT, "no monster visible"), n=4)
                self.assertTrue(self.ctl._marker_still())
                it = self.step(self.attack(20.0))
                self.assertEqual((it.state, it.action), ("ATTACK", "attack"))          # the standing attack, unchanged

    def test_moving_kinds_need_a_measured_speed_and_the_moving_margin_on_both_sides(self):
        self.kinds("advance")
        self.ctl.walk_speed = self.ctl.walk_speed_steady = 0.0
        self.assertEqual(self.step(self.approach(100.0)).action, "right")             # no speed: the approach walk
        self.ctl.walk_speed = 10.0
        it = self.step(self.approach(100.0))
        self.assertEqual((it.state, it.action), ("ATTACK", JA.ACTION))
        self.assertIn("jump attack advancing", it.reason)
        self.assertEqual(self.ctl.planner.engaged_dir, "right")
        a, b = self.ctl._span(PLAT, 60.0)
        need = self.ctl._turn_margin() + 10.0 * (JA.AIR_S + JA.AIR_MARGIN_S)
        for x, expect in ((a + need - 0.5, "right"), (a + need + 0.5, JA.ACTION),     # just inside / outside the
                          (b - need + 0.5, "right"), (b - need - 0.5, JA.ACTION)):    # moving margin, both ends
            with self.subTest(x=x):
                self.g.s = WState(platform=PLAT, x=x)
                self.step(Decision(State.WAIT, "no monster visible"), n=4)
                self.ctl.walk_speed = 10.0
                self.assertAlmostEqual(self.ctl._turn_margin() + 10.0 * (JA.AIR_S + JA.AIR_MARGIN_S), need)
                self.assertEqual(self.step(self.approach(100.0)).action, expect)

    def test_advance_never_on_a_cached_monster_list(self):
        self.kinds("advance"); self.ctl.walk_speed = 10.0
        self.assertEqual(self.step(self.approach(100.0)).action, JA.ACTION)
        self.ctl.last_attack_t = self.g.t + 1.0                                        # S7: no picture after it
        self.assertEqual(self.step(self.approach(100.0)).action, "right")

    def test_advance_only_within_the_measured_reach_and_the_height_band(self):
        self.kinds("advance"); self.ctl.walk_speed = 10.0
        reach = 70 + 10.0 * JA.ADVANCE_S * 16.0                                         # 134 px
        self.assertEqual(self.step(self.approach(reach - 1)).action, JA.ACTION)
        self.assertEqual(self.step(self.approach(reach + 2)).action, "right")
        self.assertEqual(self.step(self.approach(100.0, feet=450.0 + 41)).action, "right")

    def test_retreat_at_contact_only_when_the_range_still_reaches_after_the_jump(self):
        self.kinds("retreat", "in_place"); self.ctl.walk_speed = 10.0
        it = self.step(self.attack(10.0))
        self.assertEqual(self.ctl.jattack.plan.kind, "in_place")                       # 70 px: the jump would leave it
        self.ctl.farm_cfg = replace(self.ctl.farm_cfg, attack_range_px=290)            # a long-range attack (C2 skill)
        self.step(Decision(State.WAIT, "no monster visible"), n=2)
        it = self.step(self.attack(10.0))
        self.assertEqual((it.action, self.ctl.jattack.plan.kind), (JA.ACTION, "retreat"))
        self.assertEqual((self.ctl.jattack.plan.toward, self.ctl.jattack.plan.away), ("right", "left"))
        self.step(Decision(State.WAIT, "no monster visible"), n=2)
        self.assertEqual(self.ctl.jattack.plan, None)
        self.assertEqual(self.step(self.attack(60.0)).action, JA.ACTION)              # not contact: in place
        self.assertEqual(self.ctl.jattack.plan.kind, "in_place")

    def test_a_recent_walk_blocks_a_new_key_press_but_not_a_continuing_advance(self):
        self.kinds("advance", "retreat"); self.ctl.walk_speed = 10.0
        self.ctl.farm_cfg = replace(self.ctl.farm_cfg, attack_range_px=290)
        self.ctl._last_walk = ("left", self.g.t - 0.1)
        self.assertEqual(self.step(self.attack(10.0)).action, "attack")                 # retreat refused: standing
        self.ctl._last_walk = ("left", self.g.t - 0.1); self.ctl._prev_walk = "left"
        self.assertEqual(self.step(self.approach(300.0)).action, "right")              # a new 'right' press: refused
        self.ctl._last_walk = ("right", self.g.t - 0.1); self.ctl._prev_walk = "right"
        self.assertEqual(self.step(self.approach(300.0)).action, JA.ACTION)            # the running walk goes on

    def test_the_overhead_rule(self):
        w = self.ctl.world
        x = 60.0; y0 = w.surface_y(PLAT, x)
        self.assertTrue(JA.JumpAttacks.clear(self.ctl, x, 5.0))
        for dy, blocked in ((2.0, True), (JA.RISE_X * self.ctl.jump_px - 0.2, True), (JA.RISE_X * self.ctl.jump_px + 0.5,
                                                                                    False)):
            with self.subTest(dy=dy):
                with mock.patch.dict(w.segs, {99: [(x - 1.0, y0 - dy, x + 1.0, y0 - dy)]}):
                    self.assertEqual(JA.JumpAttacks.clear(self.ctl, x, 5.0), not blocked)
        with mock.patch.dict(w.segs, {99: [(x + 6.0, y0 - 2.0, x + 9.0, y0 - 2.0)]}):   # outside the interval
            self.assertTrue(JA.JumpAttacks.clear(self.ctl, x, 5.0))
        self.kinds("in_place")
        with mock.patch.dict(w.segs, {99: [(x - 1.0, y0 - 2.0, x + 1.0, y0 - 2.0)]}):
            self.assertEqual(self.step(self.attack(20.0)).action, "attack")

    def test_the_landing_waits_then_is_verified_on_the_same_platform(self):
        self.kinds("in_place")
        it = self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.ctl.jattack.sent(plan, True, True, PLAT, self.g.t)
        it = self.step(self.attack(20.0))
        self.assertEqual((it.state, it.action), ("WAIT", None)); self.assertIn("jump attack: landing", it.reason)
        act = self.ctl.activity(it, combat=True)                   # the airtime: no potion / jump attack row allows it
        self.assertEqual(act.phase, "jump air")
        for action in ("potion", "mp_potion", JA.ACTION):
            self.assertFalse(P.permit(P.Snapshot(P.RECOGNIZED), action, act)[0], action)
        other = replace(it, reason="no monster visible")             # any other WAIT: patrol as before
        self.assertEqual(self.ctl.activity(other, combat=True).phase, "patrol")
        self.step(Decision(State.WAIT, "no monster visible"), n=int(JA.AIR_S / S.TICK) + 1)
        self.assertIsNone(self.ctl.jattack.pending); self.assertEqual(self.ctl.jattack.landed, 1)
        self.assertIn("landing verified on platform 1", self.ctl.jattack.take_note())

    def test_a_landing_elsewhere_is_the_existing_displaced_path_never_verified(self):
        self.kinds("in_place")
        self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.ctl.jattack.sent(plan, True, True, PLAT, self.g.t)
        self.g.s = WState(platform=0, x=60.0)                                          # the character is elsewhere
        rows = [self.step(Decision(State.WAIT, "no monster visible")) for _ in range(12)]
        self.assertTrue(any(r.recovered == "displaced" for r in rows), [r.reason for r in rows])
        self.assertEqual((self.ctl.jattack.landed, self.ctl.jattack.elsewhere), (0, 1))
        self.assertIsNone(self.ctl.jattack.pending)

    def test_without_jump_attacks_the_controller_is_unchanged(self):
        self.ctl.jattack = None
        for d in (self.attack(20.0), self.approach(100.0)):
            self.assertEqual(self.step(d).action, d.action)
        self.assertFalse(self.ctl.activity(None).jump_room)


# ----------------------------------------------------------------------------------------------- session sequence
class TestSequence(unittest.TestCase):
    """the real session (gate, policy rows) with a scripted controller; each jump attack Intent carries the plan's own
    Decision, as Controller._farm builds it."""

    def make(self, script, ex=None, value=True, facing="right"):
        self.kb, self.es, self.clk, self.eng = engine(None)
        ctl = self.ctl = Controller(S.geojson(MID), FarmConfig(), COMBAT)
        self.script, self.facing = list(script), facing
        with live(value):
            self.ses = SmartPatrolSession(ctl, self.eng, self.es, None, ex or exec_cfg(), SessionLimits(max_seconds=1e9),
                                          clock=self.clk)

        def tick(*a, **k):
            ctl.mode, ctl.platform = "FARM", PLAT
            ctl.last_loc = Loc("PLATFORM", platform=PLAT, x=60.0)
            step = self.script.pop(0)
            if isinstance(step, Intent):
                return step
            kind, dx, direction = step
            d = Decision(State.ATTACK, f"mock in range ({abs(dx):.0f} <= 70 px)", JA.ACTION, direction,
                         mon(400.0 + dx), dx)
            if ctl.jattack is not None:
                ctl.jattack.plan = JA.Plan(kind, direction, "left" if direction == "right" else "right", d, self.clk.t)
            return Intent("ATTACK", JA.ACTION, d.reason, PLAT, decision=d)
        ctl.tick = tick
        return self.ses

    def tick(self, dt=0.1):
        from test_smart_patrol_c1 import BLANK, good_mv
        from test_smart_patrol_i1_safety import obs_at
        self.clk.t = round(self.clk.t + dt, 3)
        return self.ses.tick(obs_at(self.clk.t, facing=self.facing), (2, 1, 0.9), good_mv(self.clk.t), image=BLANK)

    def run_live(self, n=1, dt=0.1):
        with live(True):
            return [self.tick(dt) for _ in range(n)]

    def test_in_place_jump_then_the_gate_burst(self):
        self.make([("in_place", 20.0, "right")])
        r = self.run_live()[0]
        self.assertEqual(self.kb.events, [("down", "alt"), ("up", "alt"), ("down", "ctrl"), ("up", "ctrl")])
        self.assertTrue(r["sent"].startswith("attack burst 1 on mock: sent"), r["sent"])
        self.assertIn("; jump attack in_place: jump sent, attack sent", r["sent"])
        self.assertEqual(self.ses.attack_gate.status.attacks, 1); self.assertEqual(self.eng.held, set())
        self.assertEqual(self.ctl.jattack.pending[:2], ("in_place", PLAT))
        self.assertTrue(set(downs(self.kb)) <= set(KEYS))

    def test_advance_keeps_the_running_walk_and_releases_everything(self):
        walk = Intent("APPROACH", "right", "mock 120 px to the right", PLAT)
        self.make([walk, ("advance", 120.0, "right")])
        self.run_live(2)
        self.assertEqual(self.kb.events, [("down", "right"), ("down", "alt"), ("up", "alt"), ("down", "ctrl"),
                                          ("up", "ctrl"), ("up", "right")])            # 'right' pressed ONCE
        self.assertEqual(self.ctl.jattack.counts["advance"], {"decided": 0, "jumped": 1, "bursts": 1})

    def test_advance_from_rest_presses_its_walk_key_only_when_rested(self):
        self.make([("advance", 120.0, "right")])
        self.ctl._last_walk = ("right", -1.0)
        self.run_live()
        self.assertEqual(downs(self.kb), ["right", "alt", "ctrl"]); self.assertEqual(self.eng.held, set())
        self.make([("advance", 120.0, "right")])
        self.ctl._last_walk = ("right", 0.05)                                          # released 0.05 s ago
        r = self.run_live()[0]
        self.assertEqual(self.kb.events, []); self.assertIn("double-tap", r["sent"])
        self.assertEqual(self.ses.attack_gate.status.attacks, 0)

    def test_retreat_away_jump_turn_in_the_air_then_the_burst(self):
        self.make([("retreat", 10.0, "right")])
        r = self.run_live()[0]
        self.assertEqual(self.kb.events, [("down", "left"), ("down", "alt"), ("up", "alt"), ("up", "left"),
                                          ("down", "right"), ("up", "right"), ("down", "ctrl"), ("up", "ctrl")])
        self.assertIn("jump attack retreat: left held, jump sent, turn right sent, attack sent", r["sent"])

    def test_the_gate_turns_first_and_no_jump_goes_with_a_turn_tap(self):
        self.make([("in_place", 20.0, "right")] * 2, facing="left")
        r = self.run_live()[0]
        self.assertEqual(downs(self.kb), ["right"]); self.assertIn("turning right", r["sent"])
        self.assertIsNone(self.ctl.jattack.pending)

    def test_the_gate_interval_and_the_jump_rate_limit_send_nothing(self):
        self.make([("in_place", 20.0, "right")] * 3)
        self.run_live()
        n = len(self.kb.events)
        r = self.run_live(dt=0.3)[0]                                                   # inside the 0.6 s interval
        self.assertEqual(len(self.kb.events), n); self.assertIn("attack interval", r["sent"])
        self.ses.ex.last_jump = self.clk.t + 0.5                                       # the executor's jump limit
        r = self.run_live(dt=0.5)[0]
        self.assertEqual(len(self.kb.events), n); self.assertIn("jump rate-limited", r["sent"])
        self.assertEqual(self.ses.attack_gate.status.attacks, 1)

    def test_refusals_at_execution_send_nothing_at_all(self):
        def withdrawn(cap):
            return False, "withdrawn"
        cases = [("live flipped off", lambda: None, False, "JUMP_ATTACK_LIVE_APPROVED is False"),
                 ("authorization withdrawn", lambda: setattr(self.ses.ex, "cfg", replace(self.ses.ex.cfg,
                                                                                      authorize=withdrawn)), True,
                  "withdrawn"),
                 ("another tick's plan", lambda: setattr(self.ctl.jattack, "ready", lambda it: False), True,
                  "no jump attack decided with its room on this tick"),
                 ("a climb", lambda: None, True, "jump attack refused: climb")]
        for name, change, value, why in cases:
            with self.subTest(name):
                self.make([("in_place", 20.0, "right")])
                change()
                if name == "a climb":
                    tick = self.ctl.tick

                    def climbing(*a, **k):
                        it = tick(*a, **k); self.ctl.mode = "CLIMB"; return it
                    self.ctl.tick = climbing
                with live(value):
                    r = self.tick()
                self.assertEqual(self.kb.events, []); self.assertIn(why, r["sent"])
                self.assertIn("nothing sent", r["sent"]); self.assertEqual(self.ses.attack_gate.status.attacks, 0)

    def test_a_jump_attack_intent_without_a_session_setup_or_decision_sends_nothing(self):
        d = Decision(State.ATTACK, "mock in range (20 <= 70 px)", JA.ACTION, "right", mon(420.0), 20.0)
        for ex, it in ((ExecConfig(allow_attack=True, session_keys=KEYS), Intent("ATTACK", JA.ACTION, "x", PLAT,
                                                                                 decision=d)),
                       (exec_cfg(), Intent("ATTACK", JA.ACTION, "x", PLAT))):
            with self.subTest(ex=ex.jump_attack):
                self.make([it], ex=ex)
                r = self.run_live()[0]
                self.assertEqual(self.kb.events, []); self.assertIn("nothing sent", r["sent"])

    def test_the_jump_not_sent_means_no_attack(self):
        self.make([("in_place", 20.0, "right")])
        real = self.eng.pulse

        def pulse(key, s):
            from msbot.farm.input import PulseResult
            return PulseResult(False, "game window is not in front - nothing sent", key) if key == "alt" else real(key, s)
        self.eng.pulse = pulse
        r = self.run_live()[0]
        self.assertEqual(self.kb.events, []); self.assertIn("jump not sent", r["sent"])
        self.assertNotIn(": sent", r["sent"]); self.assertIsNone(self.ctl.jattack.pending)
        self.assertIs(self.ses.attack_gate.engine, self.eng)                           # the gate's own engine again

    def test_the_gate_gets_its_own_engine_back_even_after_an_error(self):
        self.make([("in_place", 20.0, "right")])
        eng = self.ses.attack_gate.engine
        with mock.patch.object(JA.Sequence, "run", side_effect=RuntimeError("boom")):
            r = self.run_live()[0]
        self.assertIs(self.ses.attack_gate.engine, eng); self.assertEqual(self.eng.held, set())
        self.assertTrue(self.ses.stopped.startswith("error")); self.assertIn("keys released", r["sent"])


# ------------------------------------------------------------------------------------------------------- closed loop
class JumpGame(PhysGame):
    """SIMULATOR ASSUMPTIONS (C3, test-side), on PhysGame's measured jump (rise 79 world px, apex 0.28 s; a walking jump
    keeps the walking speed): an attack burst hits the nearest monster on the character's platform within reach_px
    screen px of the character at the press (monsters die after 3 hits, respawn after 5 s - SimGame); no contact damage;
    the retreat's turn tap in the air changes nothing (PhysGame: taps never change the air velocity)."""

    def strike(self, reach_px):
        if self.air is not None or self.s.platform is None:
            return
        near = [m for m in self.mons if m[1] == self.s.platform and abs(m[2] - self.s.x) * self.scale <= reach_px]
        if near:
            m = min(near, key=lambda m: abs(m[2] - self.s.x)); m[4] -= 1
            if m[4] <= 0:
                self.mons.remove(m); self.dead.append((self.t + 5.0, m[0])); self.kills += 1


def run_jump(seconds, kinds=JA.KINDS, value=True, farm_cfg=FarmConfig(), seed=1, start=(PLAT, 60.0),
             spans=((PLAT, 30.0, 100.0),), reach_px=None, ex=None):
    """closed loop: JumpGame -> the REAL controller + session (gate, policy) -> InputEngine on a fake keyboard -> keys
    -> JumpGame. The keys of one tick are replayed in order: a jump takes the walk key held at its key-down (a side
    jump), the attack key strikes at the take-off. Returns (game, ctl, ses, kb, rows, takeoffs)."""
    g = JumpGame(MID, seed, start=start, n_monsters=3, monster_spans=list(spans))
    kb, es, clk, eng = rig(True)
    ctl = Controller(g.j, farm_cfg, COMBAT)
    ex = ex or exec_cfg(kinds)
    tmp = Path(tempfile.mkdtemp())
    with live(value):
        ses = SmartPatrolSession(ctl, eng, es, tmp, ex, SessionLimits(max_seconds=1e9, max_climb_attempts=None),
                                 clock=clk)
        rows, takeoffs, n, held, ja_air = [], [], 0, set(), False
        reach = reach_px if reach_px is not None else farm_cfg.attack_range_px
        for _ in range(int(seconds / S.TICK)):
            clk.t = g.t
            air0 = ja_air and g.air is not None                      # airborne after a jump attack's take-off
            o, off, mv = g.observe()
            span = None if g.air is not None or g.s.platform is None else g.w.span_at(g.s.platform, g.s.x)
            x0, p0 = g.s.x, g.s.platform
            margin, v = ctl._turn_margin(), max(ctl.walk_speed, ctl.walk_speed_steady)
            rec = ses.tick(o, off, mv, image=g.screen())
            eng.check_leases()
            new = kb.events[n:]; n = len(kb.events)
            jump_dirs, attacked = None, False
            for e, k in new:                                         # replay the tick's key order
                if e == "down" and k == ex.key_jump:
                    jump_dirs = [d for d in ("left", "right") if d in held]
                if e == "down" and k == ex.key_attack:
                    attacked = True
                (held.add if e == "down" else held.discard)(k)
            held = set(kb.down_keys)
            if attacked:
                g.strike(reach)
            if jump_dirs is not None:
                act = "+".join(jump_dirs + ["jump"])
            else:
                toks = [a for a in ("left", "right", "up", "down") if a in held]
                pulsed = {k for e, k in new if e == "down"}
                act = ("+".join(toks) if len(toks) > 1 else toks[0] if toks else
                       next((("tap_" + k) for k in ("left", "right") if k in pulsed), None))
            if jump_dirs is not None and "jump attack" in str(rec.get("sent")):
                takeoffs.append(dict(t=g.t, p=p0, x=x0, span=span, margin=margin, v=v, act=act, sent=rec["sent"],
                                     n_land=len(g.landings)))
                ja_air = True
            g.apply(act)
            ja_air = ja_air and g.air is not None
            pic = None if mv is None else dict(t=clk.t, age_ms=round((clk.t - mv.picture_t) * 1000.0, 1),
                                               status="ok" if mv.ok else "error", frame=mv.frame_id)
            rec.update(downs=[k for e, k in new if e == "down"], air0=air0, pic=pic)
            rows.append(rec)
        ses.stop("test end")
    shutil.rmtree(tmp, True)
    return g, ctl, ses, kb, rows, takeoffs


def k1_k2(rows):
    """session_checks' K1 (burst_evidence) and K2 over the closed-loop rows, as tests/test_smart_patrol_c2.k1_k2."""
    from msbot.smart_patrol.session_checks import burst_evidence
    bad, prev = [], None
    for r in rows:
        sent = str(r.get("sent") or "")
        if sent.startswith("attack burst") and ": sent" in sent:
            if (r.get("loc") or [None])[0] != "PLATFORM" or r.get("state") in ("CLIMB", "JUMP"):
                bad.append(("K2", r["t"], sent))
            case, why = burst_evidence(r, r["pic"], prev)
            if case is None:
                bad.append(("K1", r["t"], why))
            prev = {} if r["pic"] is None else r["pic"]
    return bad


class TestClosedLoop(unittest.TestCase):
    """SIMULATED (JumpGame): what the scenarios show is the controller + session logic against the mock's assumed
    physics, never the game."""

    def check(self, g, ctl, ses, kb, rows, takeoffs, moving):
        self.assertTrue(takeoffs, "no jump attack in the scenario")
        for to in takeoffs:                                          # the end margin at every take-off (game truth)
            a, b = to["span"]
            need = to["margin"] + (to["v"] * (JA.AIR_S + JA.AIR_MARGIN_S) if moving and to["act"] != "jump" else 0.0)
            self.assertGreaterEqual(min(to["x"] - a, b - to["x"]), need - 1e-6, to)
            lands = [ln for ln in g.landings[to["n_land"]:] if ln[0] > to["t"]][:1]
            if lands:                                                # every jump-attack landing: its own platform
                self.assertEqual((lands[0][2], lands[0][3]), (to["p"], to["p"]), (to, lands))
        jumped = sum(c["jumped"] for c in ctl.jattack.counts.values())
        self.assertEqual(jumped, len(takeoffs))
        self.assertEqual(ctl.jattack.elsewhere, 0)
        self.assertGreaterEqual(ctl.jattack.landed, jumped - 1)                       # the last may still be landing
        self.assertEqual(ses.events["displaced"], 0)                                   # 0 falls caused
        self.assertEqual(k1_k2(rows), [])
        self.assertTrue({k for e, k in kb.events} <= set(KEYS))                        # the session's keys only
        for r in rows:
            if r["air0"]:                                            # airborne: no key outside the gated sequence
                self.assertEqual(r["downs"], [], r)
            if "jump attack" in str(r.get("sent")) and "nothing sent" not in str(r.get("sent")):
                self.assertEqual((r["state"], (r["loc"] or [None])[0]), ("ATTACK", "PLATFORM"), r)
        self.assertIsNone(ses.stopped if ses.stopped != "test end" else None)

    def test_in_place_kills_monsters_with_verified_landings_and_no_fall(self):
        g, ctl, ses, kb, rows, takeoffs = run_jump(60.0, kinds=("in_place",))
        self.check(g, ctl, ses, kb, rows, takeoffs, moving=False)
        self.assertGreater(g.kills, 0)
        self.assertEqual(set(to["act"] for to in takeoffs), {"jump"})

    def test_moving_kinds_with_a_long_range_attack(self):
        cfg = replace(FarmConfig(), attack_range_px=290)
        g, ctl, ses, kb, rows, takeoffs = run_jump(90.0, kinds=JA.KINDS, farm_cfg=cfg, seed=2)
        self.check(g, ctl, ses, kb, rows, takeoffs, moving=True)
        self.assertGreater(g.kills, 0)
        print(f"\n[C3 closed loop, SIMULATED] kinds {ctl.jattack.counts} landed {ctl.jattack.landed} kills {g.kills}")

    def test_advance_with_the_basic_range(self):
        g, ctl, ses, kb, rows, takeoffs = run_jump(60.0, kinds=("advance",), seed=3)
        self.check(g, ctl, ses, kb, rows, takeoffs, moving=True)
        self.assertTrue(any(to["act"] in ("left+jump", "right+jump") for to in takeoffs))

    def test_identity_when_jump_attacks_are_not_set_up(self):
        base = run_jump(30.0, ex=ExecConfig(allow_attack=True, session_keys=KEYS), value=True)
        for name, ex, value in (("not live", exec_cfg(), False), ("not authorized", exec_cfg(authorize=C2_ONLY), True)):
            with self.subTest(name):
                other = run_jump(30.0, ex=ex, value=value)
                self.assertIsNone(other[1].jattack)
                self.assertEqual(base[3].events, other[3].events)
                strip = [{k: v for k, v in r.items() if k != "t"} for r in base[4]]
                self.assertEqual(strip, [{k: v for k, v in r.items() if k != "t"} for r in other[4]])
                self.assertEqual(base[5], [])


if __name__ == "__main__":
    unittest.main()
