"""0.1.6 "Combat & Job Support", package C3 = M6.4 (jump attack in place) + M6.5 (moving jump attack), OFFLINE, A + B.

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
    sequence, the end margin at every take-off (the moving margin for every moving take-off AND for every in-place
    take-off that was not at rest - the controller's own still marker and walk-key age on the deciding tick: review
    M4), every key in the session's list, K1 / K2 on the rows, and identity with jump attacks not set up.
Phase B (the C2 pattern of the combat skill / MP potions; classes after the closed loop):
  - configuration: combat.json's optional "jump_attack" field, ONE switch ON by default (0.1.6 settings: missing = on,
    [] = off, an older list = on with every kind; a file without it unchanged; the Farming page's skill save keeps it;
    a damaged list = the file damaged, off); jump_attack.parse_kinds;
  - the app path: app_config.resolve / jump_live / as_features and app_run._prepare_input - inert while not live, the
    default ON with every kind and Alt in every key list (and the Start line without kind names) when live, the
    constant alone (no authorization naming "jump_attack") gives the same keys and configuration with a note, set up
    only with the constant AND that named authorization; a key missing from the session keys or the guard = off;
  - readiness and texts (readiness.jump_attack, combat_config.jump_attack_text / page): the item only while switched on
    AND an app run may jump-attack (0.1.6 settings: on by default), the page's one switch; ready only with
    the constant AND the authorization, otherwise "not used" / unavailable, identical with the constant alone;
  - keys: every key a jump attack presses (Alt, fixed; the arrows; the attack key) in the session keys and in every
    release list (session_keys.release_keys_lab, the batch's base_keys / bot_keys, the app's guard check);
  - the lab session tool's --jump-attack (parse, jump_attack_setup, a DRY session's summary): refused without a lab
    batch run authorization naming it - and no lab grant names it; tests/test_lab_batch.py: the batch's pass-through;
  - session_checks: the double-tap metric, I3 (the 'jump attack' exception), I7 and K2 see a sequence's key-downs.
Review fixes (the independent C3 safety review of A + B: READY WITH FIXES, no blocker / major), the F5 tests:
  (a) / (b) an emergency stop / a focus loss in the MIDDLE of a sequence: no later key-down, every key up;
  (c) F1: no jump attack decided inside the jump rate limit; the execution's own refusal keeps the approach's walk key
      (no key-up / re-press double tap); (d) F2: the planner's engagement memory only after a SENT advance burst;
  (e) F6: an overlapping monster (dx 0) never yields a retreat, and its 'away' is never the observed side; F7: the Step 2
      cause from a SENT jump only.
Re-check MINOR fixes: N1, a monster behind the character (dx against the planner's direction) never retreats;
N2, session_checks' I3 cause marker and 'jump attack' exception count a jump attack's jump only when it was SENT.
Fake keyboards only: no real key, no game, no grant."""
import json
import shutil
import sys
import tempfile
import types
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
from test_smart_patrol_c2 import (_Store, approvals, CAT, GUARD_ALL, LAY, LUCKY7,  # noqa: E402  (phase B: C2's data
                                  MAP as C2_MAP, SAVED)                               # folder; no tests of its own)

from msbot import character_keys as CK  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot import combat_config as CC  # noqa: E402
from msbot import combat_profile as CPROF  # noqa: E402
from msbot import readiness as RD  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol import session_keys as SK  # noqa: E402
from msbot.smart_patrol import skill as _SKILL  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.smart_patrol import jump_attack as JA  # noqa: E402
from msbot.smart_patrol import jumps as JM  # noqa: E402
from msbot.smart_patrol import map_data  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol.controller import Controller, Episode, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, Executor, SessionLimits, SmartPatrolSession  # noqa: E402
from tests.client_isolation import setUpModule, tearDownModule  # noqa: F401,E402  (an unidentified client, as run alone)
from msbot.smart_patrol.localize import Loc  # noqa: E402
from msbot.smart_patrol.world import State as WState, World  # noqa: E402

# 0.1.6: the tests marked INERT_PIN pin the inert state (the live constants False, no app authorization naming skill /
# mp_potions / jump_attack, their texts). Skipped while the live constants are on: the combat test builds and, since
# the owner's D-a (2026-12-13), the 0.1.6 release (tests/test_v016_test_build.py covers that state).
INERT_PIN = unittest.skipIf(_SKILL.SKILL_ATTACK_LIVE_APPROVED or _SKILL.MP_POTION_LIVE_APPROVED
                            or JA.JUMP_ATTACK_LIVE_APPROVED,
                            "0.1.6: the live constants are on (test builds; the release since owner D-a)")

COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)
MF1 = "100040101"     # Monkey Forest I (real catalog + WZ data): ground ends at the map edge, low platforms in reach
WAIT = Decision(State.WAIT, "no monster visible")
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

    @INERT_PIN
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
        self.ctl.jattack = JA.JumpAttacks(JA.KINDS, 16.0, Executor(None, ExecConfig()))   # the jump limit's owner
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
        self.assertIsNone(self.ctl.planner.engaged_dir)                    # F2: a decision alone writes no memory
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

    def test_the_overhead_rule_is_reach_not_proximity(self):
        """S3 revision 2: a floor blocks only within the jump's reach (the measured rise + the jump planner's MARGIN)
        above the current floor over the span; beyond reach (the old 1.5 x rise rule blocked up to 7.2 px) never.
        R2 (2026-12-12): that strict rule now refuses an in-place jump only while R2 is off (TestReachableFloors)."""
        w = self.ctl.world
        x = 60.0; y0 = w.surface_y(PLAT, x)
        reach = self.ctl.jump_px + JM.MARGIN                                             # 4.94 + 0.7
        self.assertTrue(JA.JumpAttacks.clear(self.ctl, x, 5.0)); self.assertIsNone(JA.JumpAttacks.blocker(self.ctl, x, 5.0))
        for dy, blocked in ((2.0, True), (reach - 0.05, True), (reach + 0.05, False), (1.5 * self.ctl.jump_px - 0.2, False),
                            (0.03, False)):
            with self.subTest(dy=dy):
                with mock.patch.dict(w.segs, {99: [(x - 1.0, y0 - dy, x + 1.0, y0 - dy)]}):
                    self.assertEqual(JA.JumpAttacks.clear(self.ctl, x, 5.0), not blocked)
                    if blocked:
                        self.assertAlmostEqual(JA.JumpAttacks.blocker(self.ctl, x, 5.0), dy, places=6)
        with mock.patch.dict(w.segs, {99: [(x + 6.0, y0 - 2.0, x + 9.0, y0 - 2.0)]}):   # outside the span
            self.assertTrue(JA.JumpAttacks.clear(self.ctl, x, 5.0))
        self.kinds("in_place")
        with mock.patch.dict(w.segs, {99: [(x - 1.0, y0 - 2.0, x + 1.0, y0 - 2.0)]}):   # directly above, reachable
            self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)              # R2: in place under it
            self.assertIsNone(self.ctl.jattack.take_note())
            self.ctl.jattack.r2_off = "test"                                               # R2 off: the strict rule
            self.assertEqual(self.step(self.attack(20.0)).action, "attack")
            self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: a floor 32 px above (within jump reach)")
        with mock.patch.dict(w.segs, {99: [(x - 1.0, y0 - reach - 0.3, x + 1.0, y0 - reach - 0.3)]}):   # beyond reach
            self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)

    def test_a_floor_only_beside_never_blocks_an_in_place_jump_at_rest(self):
        """the in-place span at rest is +- BODY_PX (the old rule used +- the turn margin, 3 px: 32 of S3's 100 refusals
        had nothing directly overhead). The strict rule (R2 off) - the same span R2's landed cooldown uses."""
        self.kinds("in_place"); self.ctl.jattack.r2_off = "test"
        w = self.ctl.world
        x = 60.0; y0 = w.surface_y(PLAT, x)
        self.assertGreaterEqual(self.ctl._turn_margin(), 3.0)
        for seg, decided in (((x + JA.BODY_PX + 0.2, x + 3.0), True), ((x - 3.0, x - JA.BODY_PX - 0.2), True),
                             ((x + JA.BODY_PX - 0.2, x + 3.0), False)):
            with self.subTest(seg=seg):
                with mock.patch.dict(w.segs, {99: [(seg[0], y0 - 2.0, seg[1], y0 - 2.0)]}):
                    self.step(Decision(State.WAIT, "no monster visible"), n=2)
                    self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION if decided else "attack")

    def test_j1_a_moving_in_place_jump_needs_room_for_the_carry(self):
        self.kinds("in_place")
        w = self.ctl.world
        x = 60.0; y0 = w.surface_y(PLAT, x)
        self.ctl._marker_still = lambda: False                                           # walking / gliding
        self.ctl.walk_speed = self.ctl.walk_speed_steady = 0.0
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")                  # no measured speed
        self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: moving: no measured walking speed")
        self.ctl.walk_speed = 10.0
        it = self.step(self.attack(20.0))
        self.assertEqual((it.action, self.ctl.jattack.plan.kind), (JA.ACTION, "in_place"))
        move = self.ctl._turn_margin() + 10.0 * (JA.AIR_S + JA.AIR_MARGIN_S)
        with mock.patch.dict(w.segs, {99: [(x + move - 1.0, y0 - 2.0, x + move + 3.0, y0 - 2.0)]}):   # in the carry
            self.step(Decision(State.WAIT, "no monster visible"), n=2)                   # span, not over the body
            self.ctl.walk_speed = 10.0
            self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)              # R2: in place under it
            self.ctl.jattack.take_note(); self.ctl.jattack.r2_off = "test"                # R2 off: the strict rule
            self.step(Decision(State.WAIT, "no monster visible"), n=2)
            self.ctl.walk_speed = 10.0
            self.assertEqual(self.step(self.attack(20.0)).action, "attack")
            self.assertIn("moving: a floor 32 px above within the carry span", self.ctl.jattack.take_note())
            del self.ctl._marker_still                                                     # at rest: the body span only
            self.step(Decision(State.WAIT, "no monster visible"), n=4)
            self.assertTrue(self.ctl._marker_still())
            self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        a, b = self.ctl._span(PLAT, 60.0)
        self.g.s = WState(platform=PLAT, x=a + self.ctl._turn_margin() + 1.0)              # room for a turn, not a carry
        self.step(Decision(State.WAIT, "no monster visible"), n=4)
        self.ctl._marker_still = lambda: False; self.ctl.walk_speed = 10.0
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")
        self.assertIn("moving: no room for the carry", self.ctl.jattack.take_note())

    def test_m1_a_walk_on_the_previous_tick_is_not_at_rest_even_with_a_still_marker(self):
        """review M1: a walk decided on the previous tick (the marker still: the mock does not move) gives no at-rest
        in-place jump without carry room; after KEY_GAP_S without a walk key it is at rest again."""
        self.kinds("in_place")
        a, b = self.ctl._span(PLAT, 60.0)
        self.g.s = WState(platform=PLAT, x=a + self.ctl._turn_margin() + 1.0)   # room for a turn, not a carry
        self.step(Decision(State.WAIT, "no monster visible"), n=4)
        self.step(self.approach(100.0))                                                  # the bot walks right ...
        self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: advance: off")   # (that tick's own note)
        self.assertEqual(self.ctl._last_walk, ("right", self.g.t - S.TICK))
        self.assertTrue(self.ctl._marker_still())                                        # ... the marker still
        self.ctl.walk_speed = 10.0
        it = self.step(self.attack(20.0))
        self.assertEqual(it.action, "attack")
        self.assertRegex(self.ctl.jattack.take_note(),
                         r"^no jump attack: a walk key within 0\.5 s: no room for the carry \(")
        self.step(Decision(State.WAIT, "no monster visible"), n=int(JA.KEY_GAP_S / S.TICK) + 1)
        self.assertTrue(self.ctl._marker_still())
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                 # at rest: the turn margin

    def test_j3_the_refusal_reason_is_in_the_ticks_note(self):
        self.kinds("in_place", "advance")
        ex = self.ctl.jattack.ex
        ex.last_jump = self.g.t - 0.1
        self.step(self.attack(20.0))
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: jump rate limit \(\d+\.\d s\)$")
        ex.last_jump = -1e9
        self.step(self.attack(20.0), age=0.5)
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: observation 0\.\d\d s old$")
        self.ctl.walk_speed = self.ctl.walk_speed_steady = 0.0
        self.step(self.approach(100.0))
        self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: no measured walking speed")
        self.kinds("advance")
        self.step(self.attack(20.0))
        self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: in place: off")
        a, b = self.ctl._span(PLAT, 60.0)
        self.kinds("in_place")
        self.g.s = WState(platform=PLAT, x=a + 1.0)
        self.step(Decision(State.WAIT, "no monster visible"), n=4)
        self.assertIsNone(self.ctl.jattack.take_note())                                  # no attack decision: none
        self.step(self.attack(20.0))
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: no room to the platform end \(1\.0 < ")
        self.ctl.episode = Episode(0.0)
        self.ctl.jattack.decide(self.ctl, self.attack(20.0), self.g.observe()[0], self.ctl.last_loc, self.g.t)
        self.assertEqual(self.ctl.jattack.take_note(), "no jump attack: recovery episode")

    def test_the_landing_waits_then_is_verified_on_the_same_platform(self):
        self.kinds("in_place")
        it = self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.ctl.jattack.sent(self.ctl, plan, True, True, self.g.t)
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
        """a jump attack that lands on ANOTHER platform (S3 revision 2: no complexity to prevent it): the existing
        displacement path - no latch, no stop, never a verified transition, re-planned from the landing platform. R2
        (corrected after S7): platform 0 lies BELOW the take-off floor - ordinary knock-back, explained: no cooldown, R2
        stays on, no warning. The plan records the take-off reading (x, its frame's capture time) and floor."""
        self.kinds("in_place")
        o, _, _ = self.g.observe()
        self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.assertEqual((plan.x, plan.cap, plan.y, plan.edges),
                         (60.0, o.t, self.ctl.world.surface_y(PLAT, 60.0), ()))
        self.ctl.jattack.sent(self.ctl, plan, True, True, self.g.t)
        self.g.s = WState(platform=0, x=60.0)                                          # the character is elsewhere
        rows, notes = [], []
        with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
            for _ in range(12):
                rows.append(self.step(Decision(State.WAIT, "no monster visible")))
                notes.append(self.ctl.jattack.take_note())
        ja = self.ctl.jattack
        self.assertEqual((ja.r2_off, ja.cool, ja.explained, ja.untrusted), (None, {}, 1, set()))
        self.assertTrue(any(n and "explained (a floor level with or below the take-off): ordinary knock-back - no "
                            "cooldown" in n for n in notes), notes)
        self.assertTrue(any(r.recovered == "displaced" for r in rows), [r.reason for r in rows])
        self.assertEqual((self.ctl.jattack.landed, self.ctl.jattack.elsewhere), (0, 1))
        self.assertIsNone(self.ctl.jattack.pending)
        self.assertFalse(any(r.state == "LATCHED" for r in rows), [r.reason for r in rows])          # no latch / stop
        self.assertIsNone(self.ctl.latched)
        self.assertFalse(any(r.accepted_level_change or r.verified for r in rows))      # never a verified transition
        self.assertEqual((self.ctl.mode, self.ctl.platform), ("FARM", 0))               # re-planned from platform 0
        self.assertTrue(any(n and n.startswith("in_place jump attack from platform 1: landed on platform 0 - displaced")
                            for n in notes), notes)

    def test_a_single_frame_jump_is_unexplained_but_the_same_lower_landing_alone_is_explained(self):
        """R2 (corrected after S7): the character appears 20 px sideways in ONE frame (0.1 s: a jump beyond
        max(TELEPORT_STEP_PX, TELEPORT_SPEED x 0.1) = 4 px) on platform 3 below: the watch calls it a sudden jump -
        unexplained, R2 off with ONE warning, no cooldown, the existing displaced path, never verified. decide() alone
        (no watch) explains the same landing: platform 3 lies below the take-off floor (ordinary knock-back)."""
        self.kinds("in_place")
        self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        w = self.ctl.world
        self.assertGreater(w.surface_y(3, 80.0), plan.y)
        self.ctl.jattack.sent(self.ctl, plan, True, True, self.g.t)
        self.g.s = WState(platform=3, x=80.0)
        rows, notes = [], []
        with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
            for _ in range(12):
                rows.append(self.step(Decision(State.WAIT, "no monster visible")))
                notes.append(self.ctl.jattack.take_note())
        ja = self.ctl.jattack
        self.assertEqual(len([m for m in lg.output if "unexplained landing" in m]), 1)
        self.assertRegex(ja.r2_off, r"^a sudden jump of 20\.0 minimap px in 0\.\d\d s between frames$")
        self.assertTrue(any(n and n.startswith("unexplained jump-attack landing (a sudden jump of 20.0 minimap px")
                            for n in notes), notes)
        self.assertEqual((ja.cool, ja.elsewhere, ja.landed), ({}, 1, 0))
        self.assertTrue(any(r.recovered == "displaced" for r in rows), [r.reason for r in rows])
        self.assertFalse(any(r.accepted_level_change or r.verified or r.state == "LATCHED" for r in rows))
        self.assertEqual((self.ctl.mode, self.ctl.platform), ("FARM", 3))
        ja.r2_off, ja.explained = None, 0                      # the decide-level rule alone (the watch did not see it)
        ja.pending = ("in_place", PLAT, 0.0, plan)
        with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
            ja.decide(self.ctl, Decision(State.WAIT, "no monster visible"), None, self.ctl.last_loc, self.g.t)
        self.assertEqual((ja.r2_off, ja.explained, ja.cool), (None, 1, {}))
        self.assertIn("ordinary knock-back - no cooldown", ja.take_note())

    def test_a_step_proportional_to_a_long_frame_interval_is_not_a_sudden_jump(self):
        """the per-frame rule: |x2 - x1| > max(TELEPORT_STEP_PX 4, TELEPORT_SPEED 30 x (t2 - t1)) by CAPTURE time.
        12 px after 0.5 s (15 px allowed: a slow tick or missed frames while walking or drifting) is not a sudden jump;
        12 px after 0.3 s (9 px allowed) is; a repeated or older frame is no step; no step without a capture time."""
        self.kinds("in_place")
        self.step(self.attack(20.0)); plan, ja = self.ctl.jattack.plan, self.ctl.jattack
        self.ctl.snap = P.Snapshot(P.RECOGNIZED, True, True, True)
        on = lambda x: Loc("UNCERTAIN", x=x, reason="between surfaces")              # airborne, never paused
        for dt, off in ((0.5, None), (0.3, "a sudden jump of 12.0 minimap px in 0.30 s between frames")):
            with self.subTest(dt=dt):
                ja.r2_off = None
                ja.sent(self.ctl, plan, True, True, self.g.t)                          # the chain: the take-off
                c = plan.cap + 0.1
                ja.watch(self.ctl, on(61.0), c + 5.0, c)                                # 1 px in 0.1 s
                ja.watch(self.ctl, on(73.0), c + 5.0, c)                                # the same frame: no step
                ja.watch(self.ctl, on(73.0), c + 5.0, c - 0.05)                         # an older frame: no step
                ja.watch(self.ctl, on(85.0), c + 5.0, None)                             # no capture time: no step
                self.assertIsNone(ja.r2_off)
                if off is None:
                    with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
                        ja.watch(self.ctl, on(73.0), c + 5.0, c + dt)
                else:
                    with self.assertLogs("msbot.smart_patrol", "WARNING"):
                        ja.watch(self.ctl, on(73.0), c + 5.0, c + dt)
                self.assertEqual(ja.r2_off, off)
        ja.r2_off = None
        ja.sent(self.ctl, plan, True, True, self.g.t)
        with self.assertLogs("msbot.smart_patrol", "WARNING"):                          # from the take-off reading
            ja.watch(self.ctl, on(65.0), plan.cap + 10.0, plan.cap + 0.1)              # 5 px in 0.1 s
        self.assertEqual(ja.r2_off, "a sudden jump of 5.0 minimap px in 0.10 s between frames")

    def test_the_watch_pauses_only_on_a_genuine_take_off_platform_reading_captured_after_the_airtime(self):
        """review M1 as re-checked (MAJOR-1): watch() never settles, verifies or clears a landing; it only skips its
        R2-off checks on a GENUINE reading of the take-off platform (RECOGNIZED or LOCATED, valid sensing, PLATFORM with
        no reason, the controller still on it) from a frame CAPTURED at or after t0 + AIR_S. Shown with a 24 px jump in
        one frame on that platform (a LOCATED reading included): paused, R2 stays on. The same frames captured before
        the airtime ends (processed late: now is late), carried over, without valid sensing, UNCERTAIN or on another
        platform are judged - a LOCATED reading that is not paused (before the airtime, UNCERTAIN) by the step rule."""
        self.kinds("in_place")
        self.step(self.attack(20.0)); plan, ja = self.ctl.jattack.plan, self.ctl.jattack
        t0 = self.g.t
        late, after, before = t0 + JA.AIR_S + JA.AIR_MARGIN_S + 0.5, t0 + JA.AIR_S + 0.01, t0 + JA.AIR_S - 0.15
        rec, located = P.Snapshot(P.RECOGNIZED, True, True, True), P.Snapshot(P.LOCATED, True, True, True)
        far = Loc("PLATFORM", platform=PLAT, x=85.0)                                   # 24 px from x 61
        jump = "a sudden jump of 24.0 minimap px in 0.10 s between frames"
        for snap, loc, c, off in (
                (located, far, after, None),                                           # a LOCATED reading: paused
                (rec, far, after, None),                                               # recognized: paused
                (rec, far, before, jump),                                              # captured before the airtime
                (located, far, before, jump),                                          # LOCATED, before the airtime
                (rec, replace(far, x=61.0, reason="registration carried over (score 0.75)"), after,
                 "registration uncertain after the jump (carried over)"),
                (P.Snapshot(P.RECOGNIZED, False, True, False), replace(far, x=61.0), after,
                 "localization or registration lost after the jump"),
                (rec, Loc("UNCERTAIN", x=85.0, reason="between surfaces"), after, jump),
                (located, Loc("UNCERTAIN", x=85.0, reason="between surfaces"), after, jump)):   # LOCATED, UNCERTAIN
            with self.subTest(identity=snap.identity, loc=loc.status, reason=loc.reason, cap=c):
                ja.r2_off, self.ctl.snap = None, rec
                ja.sent(self.ctl, plan, True, True, t0); ja.take_note()
                ja.watch(self.ctl, Loc("PLATFORM", platform=PLAT, x=61.0), late, c)   # first a reading at x 61
                self.assertIsNone(ja.r2_off)
                self.ctl.snap = snap
                if off is None:
                    with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
                        ja.watch(self.ctl, loc, late, c + 0.1)
                else:
                    with self.assertLogs("msbot.smart_patrol", "WARNING"):
                        ja.watch(self.ctl, loc, late, c + 0.1)
                self.assertEqual(ja.r2_off, off)
                self.assertEqual((ja.pending[:2], ja.landed, ja.elsewhere), (("in_place", PLAT), 0, 0))
        ja.r2_off, self.ctl.snap = None, rec
        ja.sent(self.ctl, plan, True, True, t0)
        ja.watch(self.ctl, Loc("PLATFORM", platform=PLAT, x=61.0), late, after)
        self.ctl.platform = 0                                                          # S4 re-planned from platform 0
        with self.assertLogs("msbot.smart_patrol", "WARNING"):
            ja.watch(self.ctl, Loc("PLATFORM", platform=0, x=85.0), late, after + 0.1)   # another platform: judged
        self.ctl.platform = PLAT
        self.assertEqual(ja.r2_off, jump)
        self.assertEqual((ja.landed, ja.elsewhere), (0, 0)); self.assertIsNotNone(ja.pending)

    def test_without_jump_attacks_the_controller_is_unchanged(self):
        self.ctl.jattack = None
        for d in (self.attack(20.0), self.approach(100.0)):
            self.assertEqual(self.step(d).action, d.action)
        self.assertFalse(self.ctl.activity(None).jump_room)

    # -------------------------------------------------------------------- C3 review fixes (F1, F2, F6, F7) + F5 tests
    def test_f1_no_jump_attack_is_decided_while_the_jump_would_be_rate_limited(self):
        """F5 (c), decision side: the executor's jump rate limit is asked BEFORE deciding (ef8a068..469859e decided,
        then refused at execution - with the approach's walk key released)."""
        self.kinds("in_place", "advance"); self.ctl.walk_speed = 10.0
        ex = self.ctl.jattack.ex
        ex.last_jump = self.g.t - 0.1                                       # a jump went out 0.1 s ago (any path)
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")               # the plain gated attack
        self.assertEqual(self.step(self.approach(100.0)).action, "right")             # the approach walk
        self.assertIsNone(self.ctl.jattack.plan)
        ex.last_jump = self.g.t - ex.cfg.jump_every_s - 0.01                # just past the limit: allowed again
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        self.ctl.jattack.ex = None                                          # no executor: none decided (fail closed)
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")

    def test_f2_an_advance_decision_alone_never_writes_the_planner_engagement_memory(self):
        """F5 (d), decision side (ef8a068..469859e wrote last_attack_t / engaged_dir at the decision)."""
        self.kinds("advance"); self.ctl.walk_speed = 10.0
        pl = self.ctl.planner; before = (pl.last_attack_t, pl.engaged_dir)
        it = self.step(self.approach(100.0)); plan = self.ctl.jattack.plan
        self.assertEqual((it.state, it.action, plan.kind), ("ATTACK", JA.ACTION, "advance"))
        self.assertEqual((pl.last_attack_t, pl.engaged_dir), before)
        self.ctl.jattack.sent(self.ctl, plan, True, False, self.g.t)        # jumped, the attack refused: no burst
        self.assertEqual((pl.last_attack_t, pl.engaged_dir), before)
        self.ctl.jattack.sent(self.ctl, plan, True, True, self.g.t)         # the burst went out
        self.assertEqual((pl.last_attack_t, pl.engaged_dir), (self.g.t, "right"))

    def test_f6_an_overlapping_monster_never_yields_a_retreat_and_away_is_never_its_side(self):
        """F5 (e): dx 0 = the side is not known (the planner's direction is the facing there): no retreat; otherwise
        the retreat's sides come from the observed dx (N1: and only when it is the planner's direction, in front)."""
        self.kinds("retreat", "in_place"); self.ctl.walk_speed = 10.0
        self.ctl.farm_cfg = replace(self.ctl.farm_cfg, attack_range_px=290)            # the retreat's long range
        for facing in ("right", "left"):
            with self.subTest(dx=0.0, facing=facing):
                self.step(Decision(State.WAIT, "no monster visible"), n=2)
                self.assertEqual(self.step(self.attack(0.0, facing)).action, JA.ACTION)
                self.assertEqual(self.ctl.jattack.plan.kind, "in_place")
        for dx, facing in ((10.0, "left"), (-10.0, "right"), (10.0, "right"), (-10.0, "left")):
            with self.subTest(dx=dx, facing=facing):
                self.step(Decision(State.WAIT, "no monster visible"), n=2)
                self.step(self.attack(dx, facing))
                plan = self.ctl.jattack.plan
                side = "right" if dx > 0 else "left"
                if side != facing:                                          # N1: behind the character - in place
                    self.assertEqual(plan.kind, "in_place")
                    continue
                self.assertEqual(plan.kind, "retreat")
                self.assertEqual((plan.toward, plan.away), (side, "left" if side == "right" else "right"))

    def test_n1_a_monster_behind_the_character_never_retreats(self):
        """review N1 (fails on d854fee: a retreat toward the observed side while the planner's direction - the gate's
        burst direction - is the facing). Only the retreat enabled: the plain gated attack takes it."""
        self.kinds("retreat"); self.ctl.walk_speed = 10.0
        self.ctl.farm_cfg = replace(self.ctl.farm_cfg, attack_range_px=290)
        for dx, facing in ((10.0, "left"), (-10.0, "right"), (1.0, "left"), (-JA.CONTACT_PX, "right")):
            with self.subTest(dx=dx, facing=facing):
                self.step(Decision(State.WAIT, "no monster visible"), n=2)
                it = self.step(self.attack(dx, facing))
                self.assertEqual((it.action, self.ctl.jattack.plan), ("attack", None))
        self.step(Decision(State.WAIT, "no monster visible"), n=2)
        self.assertEqual(self.step(self.attack(-10.0, "left")).action, JA.ACTION)      # in front: the retreat
        self.assertEqual(self.ctl.jattack.plan.kind, "retreat")

    def test_f7_the_step2_cause_comes_from_a_sent_jump_never_from_the_decision(self):
        """ef8a068..469859e set Controller._cause_t on the decision tick, also for a sequence refused later."""
        self.kinds("in_place")
        c0 = self.ctl._cause_t
        it = self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.assertEqual(it.action, JA.ACTION); self.assertEqual(self.ctl._cause_t, c0)
        self.ctl.jattack.sent(self.ctl, plan, True, False, self.g.t + 0.05)  # the jump went out
        self.assertEqual(self.ctl._cause_t, self.g.t + 0.05)


# ----------------------------------------------------------------- R1 (verified map-edge ends) + R2 (reachable floors)
class _Mf1(unittest.TestCase):
    """the real Controller on Monkey Forest I's geometry WITH its WZ semantics (map_data.load: the foothold extent comes
    from the real sidecar), mock frames from SimGame on the same floors; the planner scripted as in TestChoice."""
    X0 = 20.0

    def setUp(self):
        self.j, self.fc, _ = map_data.load(GC.Catalog(GC.ROOT), MF1, FarmConfig())
        w = World(self.j)
        self.G = max(w.spans, key=lambda p: max(s[1] for s in w.segs[p]))             # the ground
        self.make(self.j)

    def make(self, j, x0=None):
        self.g = S.SimGame(MF1, 1, start=(self.G, x0 or self.X0), n_monsters=0)
        self.ctl = Controller(j, self.fc, COMBAT)
        self.ctl.jattack = JA.JumpAttacks(JA.KINDS, self.fc.screen_px_per_minimap_px, Executor(None, ExecConfig()))
        self.step(Decision(State.WAIT, "no monster visible - not searching yet"), n=40)
        self.assertEqual((self.ctl.mode, self.ctl.platform), ("FARM", self.G))
        self.assertTrue(self.ctl.height_trusted and self.ctl._marker_still())
        self.ctl.jattack.take_note()

    step = TestChoice.step
    kinds = TestChoice.kinds
    attack = staticmethod(TestChoice.attack)
    approach = staticmethod(TestChoice.approach)

    def at(self, x, p=None):
        """the character stands still at x on platform p (the ground by default); the tick notes are dropped."""
        self.g.s = WState(platform=self.G if p is None else p, x=x)
        self.step(WAIT, n=6)
        self.assertTrue(self.ctl._marker_still()); self.ctl.jattack.take_note()

    def span(self):
        return self.ctl.world.span_at(self.G, 50.0)


class TestMapEdges(_Mf1):
    """R1 (owner, 2026-12-12; revised after the review): a VERIFIED map-edge end - the span's end at the map's WZ
    foothold extent (x_extent: ALL footholds, walls included), nothing below it within max(the carry bound, BODY_PX +
    PUSH_PX), not contradicted this session - needs no end or carry margin for a jump attack. Every other end (an
    interior ledge, a floor below, no x_extent) is UNCERTAIN, its protection unchanged; nothing is clipped."""

    def test_both_ground_ends_are_verified_and_an_at_rest_in_place_jump_needs_no_margin(self):
        self.kinds("in_place")
        a, b = self.span()
        self.assertEqual(self.ctl.world.x_extent, (2.5, 112.88))                           # the real sidecar
        for x, side, toward in ((a + 1.0, "left", "left"), (b - 1.0, "right", "right")):
            with self.subTest(side):
                self.at(x)
                self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, x, 11.0), ((True, True), (a, b)))
                it = self.step(self.attack(20.0 if toward == "right" else -20.0, toward))
                self.assertEqual((it.state, it.action), ("ATTACK", JA.ACTION))
                self.assertRegex(self.ctl.jattack.take_note(), rf"^in_place at the map edge \(WZ\): the {side} end's "
                                                               rf"margin waived \(1\.0 < 3\.0 minimap px\)$")
                self.assertEqual(self.ctl.jattack.plan.edges, ((side, a if side == "left" else b),))
        self.at(50.0)
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        self.assertIsNone(self.ctl.jattack.take_note())                                   # no end waived: no note
        self.assertEqual(self.ctl.jattack.plan.edges, ())

    def test_moving_in_place_and_advance_within_the_old_moving_margin(self):
        a, b = self.span()
        self.at(a + 1.0)
        self.kinds("in_place")
        self.ctl._marker_still = lambda: False; self.ctl.walk_speed = 10.0                 # gliding
        it = self.step(self.attack(-20.0, "left"))
        self.assertEqual((it.action, self.ctl.jattack.plan.kind), (JA.ACTION, "in_place"))
        self.assertRegex(self.ctl.jattack.take_note(), r"^in_place at the map edge \(WZ\): the left end's margin "
                                                       r"waived \(1\.0 < 1\d\.\d minimap px\)$")
        del self.ctl._marker_still
        self.at(a + 1.0); self.kinds("advance"); self.ctl.walk_speed = 10.0
        it = self.step(self.approach(-100.0, "left"))                                      # toward the map edge
        self.assertEqual((it.action, self.ctl.jattack.plan.kind), (JA.ACTION, "advance"))
        self.assertIn("advance at the map edge (WZ): the left end's margin waived", self.ctl.jattack.take_note())

    def test_an_end_short_of_the_foothold_extent_refuses_as_before(self):
        """the left ground end 1 px inside the footholds' extent (as on the 21 maps whose footholds reach beyond the
        floors): an ordinary, uncertain end; the right end stays a map edge."""
        a, b = self.span()
        self.make(dict(self.j, x_extent=[a - 1.0, self.j["x_extent"][1]])); self.kinds("in_place")
        self.at(a + 1.0)
        self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, a + 1.0, 11.0)[0], (False, True))
        self.assertEqual(self.step(self.attack(-20.0, "left")).action, "attack")
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: no room to the platform end \(1\.0 < 3\.0 ")
        self.at(b - 1.0)
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                   # the right end: the edge

    def test_a_map_edge_end_with_a_floor_below_within_the_bound_is_uncertain(self):
        """M3 (review): the bound is max(the carry bound, BODY_PX + PUSH_PX) - at rest the turn margin (3 px) alone
        was smaller than a hit's push; a lower floor 6 px beyond the end now makes it uncertain."""
        a, b = self.span()
        self.kinds("in_place"); self.at(a + 1.0)
        w, y = self.ctl.world, self.ctl.world.surface_y(self.G, a)
        dist = max(self.ctl._turn_margin(), JA.BODY_PX + JA.PUSH_PX)                        # at rest: 9.5
        self.assertEqual(dist, 9.5)
        for seg, verified in (((a - 2.0, y + 3.0, a + 0.5, y + 3.0), False),               # below the end
                              ((a - 7.0, y + 3.0, a - 5.0, y + 3.0), False),               # below, 5-7 px out (M3)
                              ((a - dist - 3.0, y + 3.0, a - dist - 0.2, y + 3.0), True),  # below, beyond the bound
                              ((a - 2.0, y - 2.0, a + 0.5, y - 2.0), True)):               # above it: not below
            with self.subTest(seg=seg):
                with mock.patch.dict(w.segs, {999: [seg]}):
                    self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, a + 1.0, dist)[0][0], verified)
                    self.assertEqual(self.step(self.attack(-20.0, "left")).action, JA.ACTION if verified else "attack")
                    self.ctl.jattack.take_note()

    def test_no_x_extent_refuses_as_before(self):
        a, b = self.span()
        self.make({k: v for k, v in self.j.items() if k != "x_extent"})                    # a sidecar before schema 3
        self.kinds("in_place")
        for x in (a + 1.0, b - 1.0):
            self.at(x)
            self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, x, 11.0)[0], (False, False))
            self.assertEqual(self.step(self.attack(20.0)).action, "attack")
            self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: no room to the platform end")

    def test_a_lower_landing_after_a_map_edge_waived_margin_makes_that_one_end_uncertain(self):
        """a jump attack whose margin the LEFT map edge waived (the plan records it) lands on a LOWER platform: the
        map-edge evidence is contradicted - that end is uncertain for the rest of the session (today's protection: it
        refuses), ONE warning and the row note; the right end keeps its map edge. The landing itself is classified by
        R2 as usual (by height: higher within reach cools 999, level or lower is ordinary knock-back). A level or higher
        landing contradicts nothing."""
        a, b = self.span()
        ja, w, y = self.ctl.jattack, self.ctl.world, self.ctl.world.surface_y(self.G, a)
        self.kinds("in_place")
        self.at(50.0)
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION); self.assertEqual(ja.plan.edges, ())
        for seg, where in (((a + 9.7, y - 2.0, a + 10.3, y - 2.0), "higher"),             # nothing contradicted
                           ((a + 9.7, y, a + 10.3, y), "level"),                         # nothing contradicted
                           ((a + 9.7, y + 3.0, a + 10.3, y + 3.0), "lower")):            # the left end
            lower = where == "lower"
            with self.subTest(where):
                with mock.patch.dict(w.segs, {999: [seg]}):
                    self.at(a + 1.0)
                    it = self.step(self.attack(-20.0, "left"))
                    self.assertEqual(it.action, JA.ACTION); ja.take_note()
                    plan = ja.plan
                    self.assertEqual((plan.edges, plan.y), ((("left", a),), y))
                    ja.pending = ("in_place", self.G, self.g.t, plan)
                    self.ctl.platform = 999                                         # S4 re-planned from there
                    landing = Loc("PLATFORM", platform=999, x=a + 10.0)
                    if lower:
                        with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
                            ja.decide(self.ctl, WAIT, None, landing, self.g.t)
                    else:
                        with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
                            ja.decide(self.ctl, WAIT, None, landing, self.g.t)
                    self.ctl.platform = self.G
                    note = ja.take_note()
                self.assertEqual((ja.r2_off, ja.explained > 0), (None, True))         # R2: explained, R2 stays on
                self.assertIn("no in-place jump attack under platform 999" if where == "higher" else
                              "ordinary knock-back - no cooldown", note)
                if not lower:
                    self.assertEqual(ja.untrusted, set()); ja.cool.clear()
        warn = lg.output
        self.assertEqual(len(warn), 1)
        self.assertIn(f"a jump attack at the map edge (WZ) of platform {self.G} landed lower, on platform 999: the left "
                      f"end (x {a:.1f}) no longer trusted as a map edge for the rest of the session (uncertain)",
                      warn[0])
        self.assertIn("no longer trusted as a map edge", note)
        self.assertEqual(ja.untrusted, {(self.G, "left", round(a, 3))})
        self.assertEqual(ja.summary()["edges_untrusted"], [(self.G, "left", round(a, 3))])
        self.at(a + 1.0)                                                            # the same end: uncertain now
        self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, a + 1.0, 11.0, ja.untrusted)[0], (False, True))
        self.assertEqual(JA.JumpAttacks.map_edges(self.ctl, a + 1.0, 11.0)[0], (True, True))   # the WZ data unchanged
        self.assertEqual(self.step(self.attack(-20.0, "left")).action, "attack")
        self.assertRegex(ja.take_note(), r"^no jump attack: no room to the platform end \(1\.0 < 3\.0 ")
        self.at(b - 1.0)                                                            # the other end keeps its edge
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        self.assertRegex(ja.take_note(), r"^in_place at the map edge \(WZ\): the right end's margin waived")
        self.assertEqual(ja.plan.edges, (("right", b),))

    def test_one_genuine_reading_then_a_fall_is_landed_elsewhere_and_contradicts_the_map_edge(self):
        """review MAJOR-1 (the reviewer's sequence): after a jump attack at the left map edge, ONE genuine reading of
        the take-off platform after the airtime (the marker 0.4 px past the end still reads it), then UNCERTAIN, then
        a LOWER landing on another platform: watch() settles nothing, so decide() classifies the landing elsewhere
        (never verified), as at 911862c, and R1's contradiction makes that end uncertain."""
        a, b = self.span()
        ja, w, y = self.ctl.jattack, self.ctl.world, self.ctl.world.surface_y(self.G, a)
        self.kinds("in_place")
        with mock.patch.dict(w.segs, {999: [(a + 9.7, y + 3.0, a + 10.3, y + 3.0)]}):   # lower, in the jump window
            self.at(a + 1.0)
            self.assertEqual(self.step(self.attack(-20.0, "left")).action, JA.ACTION); ja.take_note()
            plan, t0 = ja.plan, self.g.t
            self.assertEqual(plan.edges, (("left", a),))
            ja.sent(self.ctl, plan, True, True, t0)
            self.ctl.snap = P.Snapshot(P.RECOGNIZED, True, True, True)
            t1, t2 = t0 + JA.AIR_S + 0.02, t0 + JA.AIR_S + JA.AIR_MARGIN_S + 0.01
            ja.watch(self.ctl, Loc("PLATFORM", platform=self.G, x=a - 0.4), t1, t1)
            ja.watch(self.ctl, Loc("UNCERTAIN", x=a - 0.5, reason="between surfaces"), t2, t2)
            self.assertEqual((ja.pending[1], ja.landed, ja.elsewhere, ja.r2_off), (self.G, 0, 0, None))
            self.ctl.platform = 999                                                     # S4 re-planned from there
            with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
                ja.decide(self.ctl, WAIT, None, Loc("PLATFORM", platform=999, x=a + 10.0), t0 + 1.2)
            self.ctl.platform = self.G
        note = ja.take_note()
        self.assertEqual((ja.pending, ja.landed, ja.elsewhere, ja.explained, ja.r2_off), (None, 0, 1, 1, None))
        self.assertIn(f"in_place jump attack from platform {self.G}: landed on platform 999 - displaced, re-planned "
                      f"(not verified)", note)
        self.assertIn("ordinary knock-back - no cooldown", note)
        self.assertEqual(ja.untrusted, {(self.G, "left", round(a, 3))})
        self.assertEqual(len(lg.output), 1); self.assertIn("no longer trusted as a map edge", lg.output[0])

    def test_the_strict_reach_rule_is_not_clipped_at_the_map_edge(self):
        """review step 4: no floor-above clip - an advance at the map edge is refused by a reachable floor over its
        carry span on either side of the end (nothing in the geometry lies beyond a real map edge)."""
        a, b = self.span()
        self.at(a + 1.0); self.kinds("advance")
        w, y = self.ctl.world, self.ctl.world.surface_y(self.G, a)
        for seg in ((a - 6.0, y - 2.0, a - 0.1, y - 2.0), (a + 4.0, y - 2.0, a + 6.0, y - 2.0)):
            with self.subTest(seg=seg):
                with mock.patch.dict(w.segs, {999: [seg]}):
                    self.ctl.walk_speed = 10.0
                    self.assertEqual(self.step(self.approach(-100.0, "left")).action, "left")
                    self.assertIn("a floor 32 px above within the carry span (within jump reach)",
                                  self.ctl.jattack.take_note())
        self.ctl.walk_speed = 10.0
        self.assertEqual(self.step(self.approach(-100.0, "left")).action, JA.ACTION)        # without it: decided


class TestReachableFloors(_Mf1):
    """R2 (owner, 2026-12-12, as amended and corrected after S7): a reachable floor above no longer refuses an
    IN-PLACE jump attack (at rest or moving) by itself; a jump-attack landing elsewhere goes through the existing
    displaced path (never verified): EXPLAINED at or below the take-off floor (knock-back, no cooldown) or above it
    within the jump's reach (that one platform cools for LANDED_COOLDOWN_S), at any horizontal distance; UNEXPLAINED
    (R2 off for the session, one warning) above beyond reach, or by watch's signs (a sudden position jump between
    frames, sensing lost, registration carried). Advance and retreat keep the strict rule."""
    X0 = 21.6

    def setUp(self):
        super().setUp()
        self.P = next(iter(JA.JumpAttacks.floors_above(self.ctl, 28.0, 0.5)))      # the low platform over x 28
        self.pe = min(sa for sa, _, _, _ in self.ctl.world.segs[self.P])               # its left edge
        self.Q = next(iter(JA.JumpAttacks.floors_above(self.ctl, 55.0, 0.5)))      # another low platform
        self.assertNotEqual(self.P, self.Q); self.assertAlmostEqual(self.pe - self.X0, 2.6)

    def land(self, p, x, n=12):
        """the character lands on platform p at x (a jump attack is pending); the rows and notes of n ticks."""
        self.g.s = WState(platform=p, x=x)
        rows, notes = [], []
        for _ in range(n):
            rows.append(self.step(WAIT)); notes.append(self.ctl.jattack.take_note())
        return rows, notes

    def jump(self):
        it = self.step(self.attack(20.0)); plan = self.ctl.jattack.plan
        self.assertEqual(it.action, JA.ACTION)
        self.ctl.jattack.sent(self.ctl, plan, True, True, self.g.t); self.ctl.jattack.take_note()
        return plan

    def test_in_place_under_a_reachable_floor_at_rest_and_moving_but_advance_keeps_the_strict_rule(self):
        self.at(28.0)
        self.kinds("in_place")
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                   # at rest under P
        self.ctl._marker_still = lambda: False; self.ctl.walk_speed = 10.0
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                   # moving under P
        del self.ctl._marker_still
        self.at(28.0); self.kinds("advance"); self.ctl.walk_speed = 10.0
        self.assertEqual(self.step(self.approach(100.0)).action, "right")
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: a floor \d+ px above within the carry span "
                                                       r"\(within jump reach\)$")

    def test_s5_188s_a_push_onto_the_floor_beside_the_jump_is_explained_and_cools_only_that_platform(self):
        """S5 at 188 s: an in-place jump 2.6 px beside P, a hit pushed the character about 6 px sideways onto P (2 px
        per frame: no sudden jump)."""
        self.kinds("in_place")
        plan = self.jump()
        self.assertEqual((round(plan.x, 1), plan.y), (self.X0, self.ctl.world.surface_y(self.G, self.X0)))
        t0 = self.g.t
        self.land(self.G, self.X0 + 2.0, n=1); self.land(self.G, self.X0 + 4.0, n=1)
        rows, notes = self.land(self.P, self.X0 + 6.0)
        ja = self.ctl.jattack
        self.assertTrue(any(r.recovered == "displaced" for r in rows), [r.reason for r in rows])   # the existing path
        self.assertFalse(any(r.accepted_level_change or r.verified or r.state == "LATCHED" for r in rows))
        self.assertEqual((self.ctl.platform, ja.elsewhere, ja.explained, ja.r2_off), (self.P, 1, 1, None))
        self.assertTrue(t0 + JA.LANDED_COOLDOWN_S < ja.cool[self.P] <= self.g.t + JA.LANDED_COOLDOWN_S)
        self.assertTrue(any(n and f"no in-place jump attack under platform {self.P} for 30 s" in n for n in notes),
                        notes)
        self.at(28.0)                                                                       # back on the ground
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")                    # under P: cooling
        self.assertRegex(self.ctl.jattack.take_note(),
                         r"^no jump attack: a floor \d+ px above: landed on it, under it again in \d+ s$")
        self.at(self.pe - 3.0)                                       # P beside the body span, inside the carry span
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                   # at rest: P not over it
        self.ctl._marker_still = lambda: False; self.ctl.walk_speed = 10.0                 # moving: the carry span
        self.assertEqual(self.step(self.attack(20.0)).action, "attack")
        self.assertRegex(self.ctl.jattack.take_note(), r"^no jump attack: moving: a floor \d+ px above within the carry "
                                                       r"span: landed on it, under it again in \d+ s$")
        del self.ctl._marker_still
        for x in (55.0, 47.0):                                                              # under Q; nothing above
            with self.subTest(x=x):
                self.at(x)
                self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        ja.cool[self.P] = self.g.t + 0.15                                                   # the 30 s run out
        self.at(28.0)
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)
        self.assertEqual(ja.summary()["landed_elsewhere_explained"], 1)

    def test_a_later_landing_restarts_the_fixed_cooldown(self):
        ja = self.ctl.jattack

        def land(t):
            plan = JA.Plan("in_place", "right", "left", None, t, self.X0, None,
                           self.ctl.world.surface_y(self.G, self.X0))
            ja.pending = ("in_place", self.G, t, plan)
            self.ctl.platform = self.P
            ja.decide(self.ctl, WAIT, None, self.ctl.last_loc, t)
            self.ctl.platform = self.G
        land(100.0); self.assertEqual(ja.cool[self.P], 130.0)
        land(120.0); self.assertEqual(ja.cool[self.P], 150.0)                              # restarted, never doubled
        self.assertEqual((ja.explained, ja.r2_off, list(ja.cool)), (2, None, [self.P]))

    def test_s7_a_knock_back_drift_off_the_end_and_a_fall_onto_a_lower_platform_is_explained(self):
        """S7 (Monkey Forest I, session_20261212-202245, 280 s): an in-place jump attack at rest on platform 2 at x 39.5
        (5.9 px from its right end); hits drifted the marker 1-2 px per frame, about 13 px in 0.9 s, off the end and
        down onto low platform 14 (outside the old span + PUSH_PX window, 39.5 +- 9.5). Ordinary knock-back with a
        fall: explained, R2 stays on, no cooldown, no warning; the existing displaced path, never verified."""
        self.at(39.5, p=2)
        self.assertEqual(self.ctl.platform, 2)
        self.kinds("in_place")
        plan = self.jump()
        self.assertEqual(round(plan.x, 1), 39.5)
        w = self.ctl.world
        self.assertGreater(w.surface_y(14, 52.5), plan.y)                               # 14 lies below platform 2
        self.assertGreater(min(sa for sa, _, _, _ in w.segs[14]), 39.5 + JA.BODY_PX + JA.PUSH_PX)   # the old window
        rows, notes = [], []
        with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
            for k in range(1, 10):                                                     # 13 px in 9 frames (0.9 s)
                x = 39.5 + 13.0 * k / 9
                r, n = self.land(2 if x <= w.span_at(2, 40.0)[1] else 14, x, n=1)
                rows += r; notes += n
            r, n = self.land(14, 52.5); rows += r; notes += n
        ja = self.ctl.jattack
        self.assertEqual((ja.r2_off, ja.cool, ja.elsewhere, ja.explained, ja.landed), (None, {}, 1, 1, 0))
        self.assertTrue(any(n and "landed on platform 14 - displaced, re-planned (not verified); explained (a floor "
                            "level with or below the take-off): ordinary knock-back - no cooldown" in n for n in notes),
                        notes)
        self.assertTrue(any(r.recovered == "displaced" for r in rows), [r.reason for r in rows])
        self.assertFalse(any(r.accepted_level_change or r.verified or r.state == "LATCHED" for r in rows))
        self.assertEqual((self.ctl.mode, self.ctl.platform), ("FARM", 14))

    def test_a_landing_far_away_in_one_frame_is_a_sudden_jump_r2_off_for_the_session_with_one_warning(self):
        """the character appears on Q, 33 px away, in ONE frame (a teleport): unexplained by the watch, R2 off for the
        session with one warning; decide() then settles the landing elsewhere WITHOUT classifying it (no explained
        count, no cooldown on Q, its own row note) - the strict rule applies everywhere."""
        self.kinds("in_place")
        self.jump()
        with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
            rows, notes = self.land(self.Q, 55.0)
        ja = self.ctl.jattack
        self.assertEqual(len([m for m in lg.output if "unexplained landing" in m]), 1)
        self.assertRegex(ja.r2_off, r"^a sudden jump of 33\.4 minimap px in 0\.\d\d s between frames$")
        self.assertTrue(any(n and n.startswith("unexplained jump-attack landing (a sudden jump") for n in notes), notes)
        self.assertTrue(any(r.recovered == "displaced" for r in rows))                       # the existing path
        self.assertFalse(any(r.accepted_level_change or r.verified or r.state == "LATCHED" for r in rows))
        self.assertEqual((ja.elsewhere, ja.explained, list(ja.cool)), (1, 0, []))
        self.assertTrue(any(n and f"landed on platform {self.Q}: R2 off - not classified" in n for n in notes), notes)
        self.assertFalse(any(n and any(k in n for k in ("explained (", "ordinary knock-back", "landed on it, under it"))
                             for n in notes), notes)
        for x in (28.0, 55.0):                                                              # the strict rule everywhere
            with self.subTest(x=x):
                self.at(x)
                self.assertEqual(self.step(self.attack(20.0)).action, "attack")
                self.assertRegex(self.ctl.jattack.take_note(),
                                 r"^no jump attack: a floor \d+ px above \(within jump reach\)$")
        self.at(47.0)
        self.assertEqual(self.step(self.attack(20.0)).action, JA.ACTION)                   # nothing above: unchanged
        self.assertEqual(ja.summary()["reachable_floors_off"], ja.r2_off)

    def test_landings_elsewhere_are_classified_by_height_at_any_horizontal_distance(self):
        """decide() alone (no watch): a platform above beyond the jump's reach (10: 7.5 px above, reach 5.6) is
        UNEXPLAINED - R2 off, one warning, no cooldown; one above within reach far sideways (Q at x 55, 33 px from the
        take-off) is explained and cools Q only (P, also within reach, does not cool); an unknown take-off floor
        explains nothing."""
        ja, w = self.ctl.jattack, self.ctl.world
        y = w.surface_y(self.G, self.X0)
        reach = self.ctl.jump_px + JA.JM.MARGIN
        self.assertGreater(y - w.surface_y(10, 35.0), reach); self.assertLess(y - w.surface_y(self.Q, 55.0), reach)
        plan = JA.Plan("in_place", "right", "left", None, 0.0, self.X0, None, y)
        for q, x, t in ((self.Q, 55.0, 1.0), (10, 35.0, 2.0)):
            ja.pending = ("in_place", self.G, 0.0, plan)
            self.ctl.platform = q
            if q == 10:
                with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
                    ja.decide(self.ctl, WAIT, None, Loc("PLATFORM", platform=q, x=x), t)
            else:
                with self.assertNoLogs("msbot.smart_patrol", "WARNING"):
                    ja.decide(self.ctl, WAIT, None, Loc("PLATFORM", platform=q, x=x), t)
            self.ctl.platform = self.G
            note = ja.take_note()
            if q == self.Q:
                self.assertIn(f"explained (a floor above within the jump's reach): no in-place jump attack under "
                              f"platform {self.Q} for 30 s", note)
                self.assertEqual((ja.r2_off, ja.cool, ja.explained), (None, {self.Q: 31.0}, 1))
        self.assertEqual(len(lg.output), 1)
        self.assertEqual(ja.r2_off, f"landed on platform 10, {y - w.surface_y(10, 35.0):.1f} minimap px above the "
                                    f"take-off floor, beyond the jump's reach ({reach:.1f})")
        self.assertEqual((ja.cool, ja.explained, ja.elsewhere), ({self.Q: 31.0}, 1, 2))
        self.assertIn("unexplained jump-attack landing (landed on platform 10", note)
        ja.r2_off = None
        ja.pending = ("in_place", self.G, 0.0, replace(plan, y=None))
        self.ctl.platform = self.P
        with self.assertLogs("msbot.smart_patrol", "WARNING"):
            ja.decide(self.ctl, WAIT, None, Loc("PLATFORM", platform=self.P, x=28.0), 3.0)
        self.ctl.platform = self.G
        self.assertEqual(ja.r2_off, f"landed on platform {self.P}, the take-off floor unknown")

    def test_lost_or_uncertain_registration_after_the_jump_is_unexplained_and_the_tick_is_unchanged(self):
        """the safeguard only turns R2 off: the tick's own result (the existing pause on a lost registration, the
        landing WAIT on a carried one) is the one the same tick gives without it."""
        for score, why, state in ((0.5, "localization or registration lost after the jump", "PAUSED"),
                                  (0.75, "registration uncertain after the jump (carried over)", "WAIT")):
            with self.subTest(score=score):
                out = []
                for watch in (False, True):
                    self.make(self.j); self.kinds("in_place")
                    self.jump()
                    o, off, mv = self.g.observe()
                    if watch:
                        with self.assertLogs("msbot.smart_patrol", "WARNING"):
                            it = self.ctl.tick(o, (off[0], off[1], score), mv, self.g.t)
                    else:
                        with mock.patch.object(JA.JumpAttacks, "watch", lambda *a: None):
                            it = self.ctl.tick(o, (off[0], off[1], score), mv, self.g.t)
                    out.append((it.state, it.action, it.reason, it.recovered))
                self.assertEqual(self.ctl.jattack.r2_off, why)
                self.assertEqual(out[0], out[1]); self.assertEqual(out[1][:2], (state, None))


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

    # ------------------------------------------------------------------------------- C3 review: F5 tests (a)-(d)
    WALK = Intent("APPROACH", "right", "mock 120 px to the right", PLAT)
    ADVANCE = ("advance", 120.0, "right")

    def after_the_jump(self, event):
        """event() runs right after the jump pulse: the advance's walk key held, the jump sent, the attack pending.
        self.cut = the number of keyboard events at that moment."""
        real, self.cut = self.eng.pulse, None

        def pulse(key, s):
            r = real(key, s)
            if key == "alt" and self.cut is None:
                self.cut = len(self.kb.events); event()
            return r
        self.eng.pulse = pulse

    def assert_nothing_after_the_cut(self):
        self.assertEqual(self.kb.events[:self.cut], [("down", "right"), ("down", "alt"), ("up", "alt")])
        self.assertEqual([k for e, k in self.kb.events[self.cut:] if e == "down"], [])   # no later key-down
        self.assertEqual(self.kb.down_keys, set()); self.assertEqual(self.eng.held, set())   # every key up
        self.assertEqual(self.ses.attack_gate.status.attacks, 0)

    def test_f5a_an_emergency_stop_in_the_middle_of_a_sequence(self):
        self.make([self.WALK, self.ADVANCE, self.WALK, ("in_place", 20.0, "right")])
        self.after_the_jump(lambda: self.es.trigger("F12 (test)"))
        rows = self.run_live(4)
        self.assert_nothing_after_the_cut()
        self.assertIn("jump sent, attack not sent (emergency stop latched", rows[1]["sent"])
        self.assertTrue(self.ses.stopped.startswith("emergency stop"), self.ses.stopped)

    def test_f5b_focus_loss_in_the_middle_of_a_sequence(self):
        from test_smart_patrol_c1 import BLANK, good_mv
        from test_smart_patrol_i1_safety import obs_at
        self.make([self.WALK, self.ADVANCE, self.WALK, self.WALK])
        self.after_the_jump(lambda: setattr(self.eng, "is_foreground", lambda: False))   # another window in front
        rows = self.run_live(2)
        with live(True):
            for _ in range(2):                                              # background frames, then a frame that
                self.clk.t = round(self.clk.t + 0.1, 3)                     # still reads 'in front' (a stale reading)
                rows.append(self.ses.tick(replace(obs_at(self.clk.t), foreground=False), (2, 1, 0.9),
                                          good_mv(self.clk.t), image=BLANK))
            rows += self.run_live(1)
        self.assert_nothing_after_the_cut()
        self.assertIn("jump sent, attack not sent (game window is not in front", rows[1]["sent"])
        self.assertEqual(self.ctl.jattack.pending[:2], ("advance", PLAT))   # the jump went out: its landing is pending

    def test_f5c_f1_a_rate_limit_refusal_keeps_the_approach_walk_no_double_tap(self):
        """F1 defence in depth (ef8a068..469859e: 'right' up at the refusal, down again on the next approach tick)."""
        self.make([self.WALK, self.ADVANCE, self.WALK])
        self.run_live()
        self.ses.ex.last_jump = self.clk.t + 0.05                           # a jump inside the limit at the sequence
        rows = self.run_live(2)
        self.assertEqual(self.kb.events, [("down", "right")])               # pressed once, never released in between
        self.assertEqual(self.eng.held, {"right"})
        self.assertIn("; jump attack advance: jump rate-limited, right kept (no key-up: its lease runs on) - no burst",
                      rows[0]["sent"])
        self.assertEqual(SC.jump_attack_downs(rows[0]["sent"]), ("advance", []))
        self.assertEqual(self.ses.attack_gate.status.attacks, 0); self.assertIsNone(self.ctl.jattack.pending)
        self.assertIsNone(self.ctl._cause_t)                                # F7: a refused sequence is no cause
        self.assertEqual(self.ctl.planner.engaged_dir, None)               # F2

    def test_f5d_f2_the_planner_memory_only_after_a_sent_advance_burst(self):
        self.make([self.WALK, self.ADVANCE, self.WALK, self.ADVANCE, self.WALK, self.ADVANCE])
        pl = self.ctl.planner; before = (pl.last_attack_t, pl.engaged_dir)
        self.run_live()
        self.ses.attack_gate._last_burst_t = self.clk.t                     # the gate's attack interval runs
        r = self.run_live()[0]
        self.assertIn("attack interval", r["sent"]); self.assertEqual((pl.last_attack_t, pl.engaged_dir), before)
        self.run_live(dt=1.0)
        self.ses.ex.last_jump = self.clk.t                                  # refused at execution (defence in depth)
        r = self.run_live()[0]
        self.assertIn("jump rate-limited", r["sent"]); self.assertEqual((pl.last_attack_t, pl.engaged_dir), before)
        self.assertIsNone(self.ctl._cause_t)
        self.run_live(dt=1.0)
        r = self.run_live()[0]
        self.assertIn("; jump attack advance: right kept held, jump sent, attack sent", r["sent"])
        self.assertEqual((pl.last_attack_t, pl.engaged_dir), (self.clk.t, "right"))
        self.assertEqual(self.ctl._cause_t, self.clk.t)                     # F7: the sent jump is the cause
        self.assertEqual(downs(self.kb), ["right", "alt", "ctrl"])          # 'right' pressed once in the whole run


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
                # review M4: at rest as the controller judged it on THIS tick (its marker history holds this frame and
                # an in-place jump presses no walk key, so both read the same after the tick), with its own margin / v
                rest = ctl._marker_still() and (ctl._last_walk is None or clk.t - ctl._last_walk[1] >= JA.KEY_GAP_S)
                takeoffs.append(dict(t=g.t, p=p0, x=x0, span=span, margin=margin, v=v, act=act, sent=rec["sent"],
                                     n_land=len(g.landings), rest=rest, margin1=ctl._turn_margin(),
                                     v1=max(ctl.walk_speed, ctl.walk_speed_steady)))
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
            if to["act"] == "jump" and not to["rest"]:               # M4: an in-place jump not at rest: the carry
                need = max(need, to["margin1"] + to["v1"] * (JA.AIR_S + JA.AIR_MARGIN_S))
                self.assertGreater(to["v1"], 0.0, to)                # (only with a measured speed)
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


# ======================================================================================================== PHASE B
DOC = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8}   # _Store's combat.json (C1 / C2 fields)
PROF = CPROF.profile()
NEED = {"alt", "left", "right"}                                  # every jump attack: the jump key and both walk keys


def today(cap, *a):
    """the lab batch check as today's grants answer it: combat / potions / native only (no grant can name more)."""
    return None if cap in ("combat", "potions", "native") else f"the lab grant does not cover {cap}"


BAD_ANSWERS = (C2_ONLY, lambda cap: ("yes", None), lambda cap: (1, None), lambda cap: True,   # each leaves jump
               lambda cap: 1 / 0)                                                   # attacks off (only an explicit True)


class TestConfiguration(_Store):
    """combat.json's optional "jump_attack" field (combat_config; 0.1.6 settings: ONE switch, ON by default): missing =
    on, [] = off, any older list of kinds = on (every kind); C1 / C2 files unchanged by a save that keeps it."""

    def jump_file(self, kinds):
        self.write_combat(dict(DOC, jump_attack=list(kinds)))

    def saved(self):
        return json.loads(CC.combat_path(self.root).read_text(encoding="utf-8"))

    def test_parse_kinds(self):
        self.assertEqual(JA.parse_kinds(None), ((), None)); self.assertEqual(JA.parse_kinds(""), ((), None))
        self.assertEqual(JA.parse_kinds("retreat, in_place"), (("in_place", "retreat"), None))   # KINDS order
        self.assertEqual(JA.parse_kinds(["advance"]), (("advance",), None))
        for bad, why in (("backflip", "unknown jump attack kinds ['backflip']"), (["advance", "advance"], "twice"),
                         ([1], "unknown"), (5, "not a list")):
            with self.subTest(bad=bad):
                kinds, w = JA.parse_kinds(bad)
                self.assertEqual(kinds, ()); self.assertIn(why, w)

    def test_missing_is_on_and_a_file_without_it_stays_as_it_was(self):
        cfg, note = CC.read(self.root)
        self.assertIsNone(note); self.assertIsNone(cfg.jump_attack); self.assertTrue(CC.jump_on(cfg, note))
        self.assertEqual(JA.configured(self.root), JA.KINDS)                           # ON by default: every kind
        CC.combat_path(self.root).unlink()                                             # no combat.json at all: on
        self.assertEqual((CC.read(self.root), JA.configured(self.root)), ((CC.NONE, None), JA.KINDS))
        self.write_combat(DOC)
        self.assertEqual(set(CC.Config(LUCKY7, True, 8).to_json()), set(CC.FIELDS))
        self.assertEqual(set(CC.NONE.to_json()), set(CC.FIELDS))
        CC.save(self.root, CC.Config(LUCKY7, True, 8))
        self.assertEqual(self.saved(), DOC)                                            # no new field written
        CC.save(self.root, CC.check_args(dict(skill=LUCKY7, enabled=True, passive_level=8), PROF, CAT))
        self.assertEqual(self.saved(), DOC)

    def test_an_older_list_is_on_with_every_kind_and_an_empty_list_switches_them_off(self):
        self.jump_file(["retreat", "in_place"])                                        # an older per-kind save
        self.assertEqual(CC.read(self.root)[0].jump_attack, ("in_place", "retreat"))
        self.assertEqual(JA.configured(self.root), JA.KINDS)                           # ON: every kind
        CC.save(self.root, CC.check_args(dict(skill=LUCKY7, enabled=False, passive_level=8), PROF, CAT))
        self.assertEqual(self.saved(), dict(DOC, enabled=False, jump_attack=["in_place", "retreat"]))   # kept
        r = CC.save(self.root, CC.check_args(dict(skill=LUCKY7, enabled=True, passive_level=8, jump_attack=[]),
                                             PROF, CAT))
        self.assertEqual((r["outcome"], r[CC.JUMP_FIELD]), ("verified", []))
        self.assertEqual(self.saved(), dict(DOC, jump_attack=[]))                      # off: [] written
        self.assertEqual(JA.configured(self.root), ()); self.assertFalse(CC.jump_on(*CC.read(self.root)))
        CC.save(self.root, CC.check_args(dict(skill=LUCKY7, enabled=True, passive_level=8), PROF, CAT))
        self.assertEqual(self.saved(), dict(DOC, jump_attack=[]))                      # a skill save keeps it off
        CC.save(self.root, CC.check_args(dict(skill=LUCKY7, enabled=True, passive_level=8, jump_attack=list(JA.KINDS)),
                                         PROF, CAT))
        self.assertEqual(self.saved(), dict(DOC, jump_attack=list(JA.KINDS)))           # on again (the page's save)
        self.assertEqual(JA.configured(self.root), JA.KINDS)

    def test_a_damaged_list_is_a_damaged_file_and_nothing_is_used(self):
        for bad in ("in_place", ["backflip"], ["advance", "advance"], [1], {"a": 1}, None):
            with self.subTest(bad=bad):
                self.write_combat(dict(DOC, jump_attack=bad))
                cfg, note = CC.read(self.root)
                self.assertIsNotNone(note); self.assertEqual(cfg, CC.NONE)
                self.assertEqual(JA.configured(self.root), ()); self.assertIsNone(RD.jump_attack(self.root))
        base = dict(skill=LUCKY7, enabled=True, passive_level=8)
        for bad in ("in_place", ["backflip"], {"in_place": True}):
            with self.subTest(arg=bad), self.assertRaises(CK.Refusal) as e:
                CC.check_args(dict(base, jump_attack=bad), PROF, CAT)
            self.assertEqual(e.exception.code, "args"); self.assertIn("jump attacks", e.exception.reason)
        with self.assertRaises(CK.Refusal):
            CC.check_args(dict(base, jump=["in_place"]), PROF, CAT)                    # any other field: refused

    @INERT_PIN
    def test_the_page_carries_one_switch_on_by_default(self):
        p0 = CC.page(self.root, PROF, CAT, LAY.codes)                                  # no field: on
        self.jump_file(["advance"])                                                    # an older list: on
        p1 = CC.page(self.root, PROF, CAT, LAY.codes)
        self.jump_file([])                                                             # switched off
        p2 = CC.page(self.root, PROF, CAT, LAY.codes)
        self.write_combat(dict(DOC, jump_attack="in_place"))                           # damaged: off (its note)
        p3 = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual([(p["jump_attacks"], p["jump_text"]) for p in (p0, p1, p2, p3)],
                         [(True, CC.JUMP_NOT_USED), (True, CC.JUMP_NOT_USED), (False, CC.JUMP_NOT_USED),
                          (False, CC.JUMP_NOT_USED)])                                  # release: never used
        self.assertIsNotNone(p3["note"])
        for p in (p0, p1, p2):
            self.assertFalse({"jump_kinds", CC.JUMP_FIELD} & set(p)); json.dumps(p)
        jump = ("jump_attacks", "jump_text")
        self.assertEqual({k: v for k, v in p2.items() if k not in jump}, {k: v for k, v in p0.items() if k not in jump})


class TestAppPath(_Store):
    """app_config.resolve / jump_live / as_features and app_run._prepare_input (the C2 pattern)."""

    def jump_file(self, kinds=JA.KINDS):
        self.write_combat(dict(DOC, jump_attack=list(kinds)))

    def resolve(self, guard=GUARD_ALL, request=None):
        with mock.patch("msbot.map_settings.load", return_value=(SAVED, "map settings")), approvals(True):
            return AC.resolve(self.store, C2_MAP, request or AC.RunRequest(), "z", list(guard))

    @INERT_PIN
    def test_not_live_nothing_is_read_and_nothing_changes(self):
        base = self.resolve()
        self.jump_file()
        with mock.patch.object(JA, "configured", side_effect=AssertionError("combat.json read")):
            r = self.resolve()
            with mock.patch.object(AC, "c2_authorize", ALLOW):                         # the name alone: nothing
                r2 = self.resolve()
                self.assertFalse(AC.jump_live())
        self.assertEqual(r, base); self.assertEqual(r2, base)
        self.assertEqual(r.jump_attack, ())
        f = r.as_features()
        self.assertEqual((f["jump_attack"], f["jump_attack_live_approved"]), ([], False))

    @INERT_PIN
    def test_the_constant_alone_gives_the_same_keys_and_configuration_with_a_note(self):
        self.jump_file()
        base = self.resolve()
        for authorize in (None,) + BAD_ANSWERS:
            with self.subTest(authorize=authorize), live():
                if authorize is None:
                    r = self.resolve()
                else:
                    with mock.patch.object(AC, "c2_authorize", authorize):
                        r = self.resolve()
                self.assertFalse(AC.jump_live())
            self.assertEqual(r.jump_attack, ())
            self.assertEqual((r.session_keys, r.farm_cfg, r.refusal, r.release_keys),
                             (base.session_keys, base.farm_cfg, base.refusal, base.release_keys))
            extra = [n for n in r.notes if n not in base.notes]
            self.assertEqual(len(extra), 1, r.notes)
            self.assertTrue(extra[0].startswith("jump attacks off (standing attacks are used): "), extra)
            self.assertEqual([n for n in r.notes if n in base.notes], list(base.notes))

    def test_on_by_default_with_no_field_every_kind_alt_in_every_key_list_and_the_start_line(self):
        """CRITICAL (0.1.6 settings): a combat.json without the field - and no combat.json at all - is ON: with the
        constant and the named authorization the run sets up every kind, and the jump key Alt is in the session keys,
        the release list and the guard's list; the Start confirmation names it without kind names."""
        from msbot.ui.farm_panel import FarmPanel
        self.write_combat(DOC)                                                         # no jump_attack field
        for name, setup in (("no field", lambda: None), ("no file", lambda: CC.combat_path(self.root).unlink())):
            with self.subTest(name):
                setup()
                with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
                    r = self.resolve()
                self.assertEqual(r.jump_attack, JA.KINDS); self.assertIsNone(r.refusal)
                self.assertIn("alt", r.session_keys); self.assertIn("alt", r.release_keys)
                self.assertTrue(set(r.session_keys) <= set(GUARD_ALL))
                panel = types.SimpleNamespace(_map_label=lambda m: f"map {m}")
                text = FarmPanel.sp_confirm_text(panel, C2_MAP, r)
                self.assertIn("Jump attacks: ON (jump key Alt).", text)
                self.assertNotRegex(text, r"in place|toward the monster|away from the monster|advance|retreat")
        self.write_combat(dict(DOC, jump_attack=[]))                                   # switched off: none, no line
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            r = self.resolve()
        self.assertEqual(r.jump_attack, ())
        self.assertNotIn("Jump attacks", FarmPanel.sp_confirm_text(panel, C2_MAP, r))
        self.assertIn("alt", r.session_keys); self.assertIn("alt", r.release_keys)    # (always: the bot's jump key)

    @INERT_PIN
    def test_release_default_on_is_inert(self):
        """the release (JUMP_ATTACK_LIVE_APPROVED False): the default ON sets nothing up, reads nothing, adds no note
        and no Start line; the page's line says jump attacks are not used."""
        from msbot.ui.farm_panel import FarmPanel
        self.write_combat(DOC)
        with mock.patch.object(JA, "configured", side_effect=AssertionError("combat.json read")):
            r = self.resolve()
        self.assertEqual(r.jump_attack, ()); self.assertFalse(any("jump attack" in n for n in r.notes))
        panel = types.SimpleNamespace(_map_label=lambda m: f"map {m}")
        self.assertNotIn("Jump attacks", FarmPanel.sp_confirm_text(panel, C2_MAP, r))
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual((p["jump_attacks"], p["jump_text"], p["jump_use_text"]),
                         (True, CC.JUMP_NOT_USED, CC.JUMP_NOT_USED))
        self.assertIsNone(RD.jump_attack(self.root))

    @INERT_PIN
    def test_set_up_only_with_the_constant_and_the_authorization_naming_it(self):
        base = self.resolve()
        self.jump_file()
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            r = self.resolve()
            self.assertTrue(AC.jump_live())
            r_off = self.resolve(request=replace(AC.RunRequest(), combat=False, hp_potions=False))
        self.assertEqual(r.jump_attack, JA.KINDS)
        self.assertIn("jump attacks: in_place, advance, retreat (jump key 'alt', fixed)", r.notes)
        self.assertEqual(r.session_keys, base.session_keys)                            # no new key
        self.assertTrue(NEED | {"z"} <= set(r.session_keys) <= set(r.release_keys), r.session_keys)
        self.assertIsNone(r.refusal); self.assertEqual(r.as_features()["jump_attack"], list(JA.KINDS))
        self.assertEqual(r_off.jump_attack, ()); self.assertFalse(any("jump attack" in n for n in r_off.notes))
        self.write_combat(dict(DOC, jump_attack=[]))                                   # switched off: no note
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            r = self.resolve()
        self.assertEqual(r.jump_attack, ()); self.assertFalse(any("jump attack" in n for n in r.notes))

    def test_a_key_the_guard_would_not_release_means_off(self):
        """(the app's own rules act first: combat off and / or the Start refused - jump attacks are never set up;
        jump_attack.setup's own key rule: TestKeys)"""
        self.jump_file()
        for missing in sorted(NEED | {"z"}):
            with self.subTest(missing=missing), live(), mock.patch.object(AC, "c2_authorize", ALLOW):
                r = self.resolve(guard=[k for k in GUARD_ALL if k != missing])
            self.assertEqual(r.jump_attack, ())
            self.assertTrue(not r.combat or r.refusal, (r.combat, r.refusal))
            self.assertFalse(any(n.startswith("jump attacks:") for n in r.notes), r.notes)

    @INERT_PIN
    def test_the_app_run_refuses_them_unapproved_and_builds_them_with_both(self):
        from msbot import geometry_catalog as GC
        from msbot.farm.input import InputEngine
        from msbot.smart_patrol import app_run as AR
        from test_smart_patrol_app_run_input import FakeRb8
        from test_smart_patrol_stage2 import FakeKeyboard, FastEStop
        self.jump_file()
        run = AR.SmartPatrolRun.__new__(AR.SmartPatrolRun); run.map_id = C2_MAP
        bad = replace(self.resolve(), jump_attack=("in_place",))
        for name, value, authorize, res in (("nothing", False, None, bad), ("the constant alone", True, None, bad),
                                            ("the name alone", False, ALLOW, bad),
                                            ("no combat", True, ALLOW, replace(bad, combat=False))):
            with self.subTest(name), live(value), mock.patch.object(AC, "c2_authorize", authorize or AC.c2_authorize), \
                    self.assertRaisesRegex(ValueError, "jump attacks are not approved"):
                run._prepare_input(object(), res, object())
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            res = self.resolve()
            run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), C2_MAP, FastEStop())
            run.prepare(AR.INPUT_MODE, engine=InputEngine(FakeKeyboard(), lambda: True, FastEStop()), resolved=res,
                        rb8=FakeRb8())
            self.addCleanup(run.stop, "test end")
            ses = run.session
            self.assertEqual(ses.ex.cfg.jump_attack, JA.KINDS); self.assertIs(ses.ex.cfg.authorize, AR._app_authorize)
            self.assertEqual(ses.ex.cfg.session_keys, res.session_keys)
            self.assertIsInstance(run.ctl.jattack, JA.JumpAttacks); self.assertIsNone(ses.jump_refused)
        with live():                                   # execution asks the app's authorization at call time: refused
            self.assertIn("no run authorization names 'jump_attack'", JA.refused(ses, None))


class TestReadinessAndTexts(_Store):
    """readiness.jump_attack and the combat_config texts: the item only while switched on (ON by default) AND an app
    run may jump-attack - the constant AND the named authorization (app_config.jump_live), never the constant alone."""

    def report(self):
        from tests import synthetic as SYN
        return RD.evaluate(SYN.profile(), connected=False, now=1.0, keys_root=self.root)

    def texts(self):
        return dict(item=RD.jump_attack(self.root), use=CC.jump_use_text(),
                    page=CC.page(self.root, PROF, CAT, LAY.codes)["jump_text"], report=self.report())

    @INERT_PIN
    def test_nothing_when_switched_off_whatever_is_approved(self):
        self.write_combat(dict(DOC, jump_attack=[]))
        base = self.texts()
        self.assertIsNone(base["item"]); self.assertEqual(base["page"], CC.JUMP_NOT_USED)
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            t = self.texts()
        self.assertIsNone(t["item"]); self.assertEqual(t["page"], CC.JUMP_OFF)
        self.assertEqual(t["report"], base["report"])
        self.assertIsNone(RD.jump_attack(None))

    @INERT_PIN
    def test_one_optional_ready_item_only_while_a_run_may_jump_never_blocking(self):
        base = self.report()                                                           # DOC: no field = on
        self.assertIsNone(RD.jump_attack(self.root))                                   # release: no item
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            rep = self.report()
        self.assertEqual(rep["items"][:-1], base["items"])
        it = rep["items"][-1]
        self.assertEqual({k: it[k] for k in ("id", "label", "level", "status", "reason", "fix")},
                         {"id": "jump_attack", "label": "Jump attacks", "level": "optional", "status": RD.READY,
                          "reason": "Jump attacks: on. " + CC.JUMP_USED, "fix": None})
        self.assertIn("the jump key Alt (fixed)", it["evidence"]); self.assertIn("the default", it["evidence"])
        self.assertEqual((rep["start_ok"], rep["blocking"]), (base["start_ok"], base["blocking"]))

    @INERT_PIN
    def test_texts_follow_the_authorization_not_the_constant_alone(self):
        self.write_combat(dict(DOC, jump_attack=list(JA.KINDS)))
        off = self.texts()
        self.assertEqual((off["item"], off["use"], off["page"]), (None, CC.JUMP_NOT_USED, CC.JUMP_NOT_USED))
        with live():
            self.assertEqual(self.texts(), off)                                        # the constant alone
        with mock.patch.object(AC, "c2_authorize", ALLOW):
            self.assertEqual(self.texts(), off)                                        # the name alone
        for authorize in BAD_ANSWERS:
            with self.subTest(authorize=authorize), live(), mock.patch.object(AC, "c2_authorize", authorize):
                self.assertEqual(self.texts(), off)
        with live(), mock.patch.object(AC, "c2_authorize", ALLOW):
            t = self.texts()
        self.assertEqual((t["item"]["status"], t["use"], t["page"]), (RD.READY, CC.JUMP_USED, CC.JUMP_USED))
        self.assertTrue(t["report"]["start_ok"] == off["report"]["start_ok"])


class TestKeys(unittest.TestCase):
    """no new key: Alt (fixed), the arrows and the attack key - in the session keys and every release list; a key
    missing from either list = jump attacks off (jump_attack.setup, fail closed)."""

    def test_every_key_a_jump_attack_presses_is_in_every_release_list(self):
        from tools import lab_batch as LB
        ex = ExecConfig()
        self.assertEqual(ex.key_jump, "alt")
        pressed = {ex.key_jump, ex.key_attack} | set(JA._walk_keys(ex).values())      # walk, jump, turn, attack
        self.assertEqual(pressed, NEED | {"ctrl"})
        self.assertTrue(pressed <= set(SK.session_keys(ExecConfig(allow_attack=True), FarmConfig(), True, True)))
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        self.assertTrue(pressed <= set(SK.release_keys_lab(tmp)))
        self.assertTrue(NEED | {"z"} <= set(SK.release_keys_lab(tmp, ExecConfig(key_attack="z"))))
        self.assertTrue(pressed <= LB.base_keys())
        self.assertTrue(pressed <= set(LB.bot_keys([])))                               # a batch's resolved list
        self.assertTrue(NEED | {"z"} <= set(LB.bot_keys(["z"])))

    def test_setup_is_the_one_rule_and_fails_closed(self):
        ex = ExecConfig()
        self.assertEqual(JA.setup((), True, KEYS, KEYS, ALLOW, ex), ((), None))
        asked = mock.Mock(return_value=(True, None))
        with live(False):                                                             # the release constant (either
            got, note = JA.setup(JA.KINDS, True, KEYS, KEYS, asked, ex)                 # build): False
        self.assertEqual(got, ()); self.assertIn("JUMP_ATTACK_LIVE_APPROVED is False", note)
        asked.assert_not_called()                                                     # asked only after the constant
        with live():
            self.assertIn("they need combat", JA.setup(JA.KINDS, False, KEYS, KEYS, ALLOW, ex)[1])
            for authorize in (None,) + BAD_ANSWERS:
                got, note = JA.setup(JA.KINDS, True, KEYS, KEYS, authorize, ex)
                self.assertEqual(got, (), authorize); self.assertTrue(note.startswith("jump attacks off"), note)
            for missing in sorted(NEED | {"ctrl"}):
                less = tuple(k for k in KEYS if k != missing)
                got, note = JA.setup(JA.KINDS, True, less, KEYS, ALLOW, ex)
                self.assertEqual(got, ()); self.assertIn(f"keys ['{missing}'] are not this session's keys", note)
                got, note = JA.setup(JA.KINDS, True, KEYS, less, ALLOW, ex)
                self.assertEqual(got, ()); self.assertIn(f"would not release: ['{missing}']", note)
            self.assertEqual(JA.setup(("advance",), True, KEYS, KEYS, ALLOW, ex),
                             (("advance",), "jump attacks: advance (jump key 'alt', fixed)"))


class TestLabTool(unittest.TestCase):
    """the lab session tool's --jump-attack (parse, jump_attack_setup): on the real game window only in a lab batch
    session whose run authorization NAMES 'jump_attack' - no lab grant can (tests/test_lab_batch.py: no capability);
    tests/test_input_owner_lifecycle.py runs a batch session's main() with it."""
    A = types.SimpleNamespace(map=MID, parent_pid=4242)
    BATCH = {"MSBOT_LAB_BATCH": "1"}

    def setup(self, *, kinds=JA.KINDS, combat=True, keys=KEYS, guard=KEYS, live_input=True, source=None, env=None,
              check=today):
        from tools import smart_patrol_session as T
        return T.jump_attack_setup(kinds, combat, keys, guard, self.A, live_input, source,
                                   env=self.BATCH if env is None else env, batch_check=check)

    def test_parse(self):
        from tools import smart_patrol_session as T
        self.assertEqual(T.parse([]).jump_attack, ())
        self.assertEqual(T.parse(["--jump-attack", "retreat,in_place"]).jump_attack, ("in_place", "retreat"))
        for bad in ("backflip", "", ",", "advance,advance"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                T.parse(["--jump-attack", bad])

    @INERT_PIN
    def test_the_real_window_refuses_it_without_an_authorization_naming_it(self):
        got, note, auth = self.setup()                                                # the constant False
        self.assertEqual((got, auth), ((), None)); self.assertIn("JUMP_ATTACK_LIVE_APPROVED is False", note)
        with live():
            for kw, why in (({}, "no run authorization names 'jump_attack': the lab grant does not cover jump_attack"),
                            ({"live_input": False}, "no game input for 'jump_attack'"),
                            ({"env": {}}, "only a lab batch run authorization naming 'jump_attack'"),
                            ({"check": lambda *a: 1 / 0}, "could not be checked"),
                            ({"combat": False}, "they need combat")):
                with self.subTest(**{k: str(v) for k, v in kw.items()}):
                    got, note, auth = self.setup(**kw)
                    self.assertEqual((got, auth), ((), None)); self.assertIn(why, note)

    def test_with_a_naming_authorization_the_keys_still_decide(self):
        seen = []
        with live():
            got, note, auth = self.setup(check=lambda *a: seen.append(a))
            self.assertEqual(got, JA.KINDS); self.assertEqual(auth(JA.CAPABILITY), (True, None))
            self.assertEqual(seen[0], ("jump_attack", MID, 4242))                      # asked BY ITS OWN NAME
            got, note, auth = self.setup(check=lambda *a: None, guard=("ctrl", "down", "left", "right", "up"))
            self.assertEqual((got, auth), ((), None)); self.assertIn("would not release: ['alt']", note)

    @INERT_PIN
    def test_injected_frames_the_constant_decides(self):
        with live():
            got, note, auth = self.setup(source=object(), check=lambda *a: self.fail("asked on injected frames"))
            self.assertEqual(got, JA.KINDS); self.assertEqual(auth(JA.CAPABILITY), (True, None))
        self.assertEqual(self.setup(source=object())[0], ())


class TestSessionChecks(unittest.TestCase):
    """session_checks sees a jump attack sequence's key-downs (its note): double taps, I3, I7, K2."""
    make, tick, run_live = TestSequence.make, TestSequence.tick, TestSequence.run_live   # the real session's notes

    def test_the_note_parser_reads_the_real_sequence_notes(self):
        self.make([("retreat", 10.0, "right")])
        r = self.run_live()[0]
        self.assertEqual(SC.jump_attack_downs(r["sent"]), ("retreat", ["left", "jump", "right", "attack"]))
        self.assertEqual(downs(self.kb), ["left", "alt", "right", "ctrl"])            # the same order
        self.make([Intent("APPROACH", "right", "mock 120 px to the right", PLAT), ("advance", 120.0, "right")])
        r = self.run_live(2)[1]
        self.assertEqual(SC.jump_attack_downs(r["sent"]), ("advance", ["jump", "attack"]))   # 'right kept held'
        self.make([("in_place", 20.0, "right")])
        real = self.eng.pulse
        from msbot.farm.input import PulseResult
        self.eng.pulse = lambda key, s: (PulseResult(False, "game window is not in front - nothing sent", key)
                                         if key == "ctrl" else real(key, s))
        r = self.run_live()[0]
        self.assertEqual(SC.jump_attack_downs(r["sent"]), ("in_place", ["jump"]))     # the attack refused
        self.assertNotIn(": sent", r["sent"])
        self.assertIsNone(SC.jump_attack_downs("attack burst 1 on mock: sent"))

    @staticmethod
    def row(t, sent, state="ATTACK", action=None, **kw):
        return dict(t=t, state=state, action=action, reason="mock in range (20 <= 70 px)", sent=sent, held=[],
                    loc=["PLATFORM", 1], **kw)

    def test_double_taps_see_a_jump_attack_walk_key_and_its_jumps_are_counted(self):
        ret = "attack burst 1 on m: sent; jump attack retreat: left held, jump sent, turn right sent, attack sent"
        rows = [self.row(1.0, "tap left: sent"), self.row(1.1, ret, action="jump_attack"),
                self.row(1.25, "tap right: sent")]
        e = SC.engagement(rows)
        self.assertEqual(e["double_taps"], 2); self.assertEqual(e["jump_attacks"], {"retreat": 1})
        kept = "attack burst 1 on m: sent; jump attack advance: left kept held, jump sent, attack sent"
        e = SC.engagement([self.row(1.0, "tap left: sent"), self.row(1.1, kept, action="jump_attack")])
        self.assertEqual(e["double_taps"], 0); self.assertEqual(e["jump_attacks"], {"advance": 1})
        self.assertNotIn("jump_attacks", SC.engagement([self.row(1.0, "tap left: sent")]))   # older logs: as before

    def test_i3_excuses_only_the_jump_attack_decision(self):
        ja = "attack burst 1 on m: sent; jump attack in_place: jump sent, attack sent"
        v = SC.invariants([self.row(1.0, ja, action="jump_attack")])
        self.assertEqual(v["I3"], []); self.assertEqual(v["exceptions"]["jump attack"], [1.0])
        for name, r in (("a plain jump", self.row(1.0, "jump: sent", action="jump")),
                        ("in an episode", self.row(1.0, ja, action="jump_attack", episode=[1, 1])),
                        ("not ATTACK", self.row(1.0, ja, state="WAIT", action="jump_attack"))):
            with self.subTest(name):
                v = SC.invariants([r])
                self.assertEqual(len(v["I3"]), 1, v); self.assertNotIn("jump attack", v["exceptions"])
        self.assertNotIn("jump attack", SC.invariants([self.row(1.0, "tap left: sent")])["exceptions"])

    def test_i7_and_k2_see_a_refused_sequence_after_the_stop(self):
        refused = ("attack burst 2 on m: jump attack refused (turn 'right' in the air not sent (x)) - nothing sent; "
                   "jump attack retreat: left held, jump sent, turn 'right' in the air not sent (x) - no burst")
        nothing = "attack burst 2 on m: jump attack refused (x) - nothing sent; jump attack in_place: x - no burst"
        self.assertEqual(SC.jump_attack_downs(refused)[1], ["left", "jump"])
        self.assertEqual(SC.jump_attack_downs(nothing)[1], [])
        for sent, n in ((refused, 1), (nothing, 0)):
            rows = [self.row(1.0, "tap left: sent"), self.row(2.0, "stopped: test end", state=None),
                    self.row(2.1, sent, action="jump_attack")]
            with self.subTest(n=n):
                self.assertEqual(len(SC.invariants(rows)["I7"]), n)
                tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
                (tmp / "session.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
                k2 = [x for x in SC.check(tmp)["violations"] if x["rule"] == "K2"]
                self.assertEqual(len(k2), n, k2)

    def test_n2_an_unsent_jump_attack_is_no_cause_for_i3(self):
        """review N2 (fails on d854fee: a jump_attack row whose jump never went out - only the gate's attack interval
        answered - counted as a jump cause, so a later 'down' while upright passed I3: the M2 / M3 class)."""
        from test_session_checks_m2 import TestInvariants, row as m2row      # (local: no extra test class here)
        plat2 = ["PLATFORM", 2, 50.0, None, 4.0, None]
        confirm = [m2row(0.1 * k, loc=plat2, platform=2, stance=["stand", 2]) for k in range(3)]
        ladder = TestInvariants.ladder(None, before=["stand", 2], t0=1.0)
        refused = ("attack burst 0 on m: jump attack refused (jump rate-limited); jump attack advance: jump "
                   "rate-limited, right kept (no key-up: its lease runs on) - no burst")
        for sent, upright in (("attack interval (0.60s) - next burst soon", True), (refused, True),
                              ("jump attack refused: x - nothing sent (fail closed)", True),
                              ("attack burst 1 on m: sent; jump attack in_place: jump sent, attack sent", False)):
            with self.subTest(sent=sent[:40]):
                ja = m2row(0.5, "ATTACK", "jump_attack", loc=plat2, platform=2, stance=["stand", 2], sent=sent)
                v = SC.invariants(confirm + [ja] + ladder)
                if upright:                                                 # no jump went out: no cause, no exception
                    self.assertEqual(len(v["I3"]), 1, v["I3"]); self.assertIn("'down' while upright", v["I3"][0][1])
                    self.assertNotIn("jump attack", v["exceptions"])
                else:                                                       # the sent jump: a cause and the exception
                    self.assertEqual(v["I3"], []); self.assertEqual(v["exceptions"]["jump attack"], [0.5])
                    self.assertEqual(len(v["exceptions"]["ladder down"]), 1)


class TestIdentityPhaseB(unittest.TestCase):
    """the app's and the lab tool's real authorization paths with the constant True: the closed loop's rows and key
    events are those of a session without jump attacks (SIMULATED, JumpGame)."""

    @INERT_PIN
    def test_the_app_and_lab_authorizations_change_nothing_today(self):
        from msbot.smart_patrol import app_run as AR
        from tools import smart_patrol_session as T
        base = run_jump(30.0, ex=ExecConfig(allow_attack=True, session_keys=KEYS), value=True)
        lab = lambda cap: T.c2_authorized(cap, TestLabTool.A, True, env=TestLabTool.BATCH, batch_check=today)  # noqa
        for name, authorize in (("app", AR._app_authorize), ("lab batch", lab)):
            with self.subTest(name):
                other = run_jump(30.0, ex=exec_cfg(authorize=authorize), value=True)
                self.assertIsNone(other[1].jattack)
                self.assertIn("no run authorization names 'jump_attack'", other[2].jump_refused)
                self.assertEqual(base[3].events, other[3].events)
                strip = [{k: v for k, v in r.items() if k != "t"} for r in base[4]]
                self.assertEqual(strip, [{k: v for k, v in r.items() if k != "t"} for r in other[4]])


if __name__ == "__main__":
    unittest.main()
