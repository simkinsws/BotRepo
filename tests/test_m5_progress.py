"""M5 session progress (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M5_PLAN.md; ARCHITECTURE_DECISION_2026-12-04.md section 7).

Progress = an ATTACK decision, or standing on a platform not stood on for NEW_W s (the first one included). After
STALL_S without progress, an idle FARM tick with no plannable monster goal starts a PROGRESS goal: a platform not stood
on for NEW_W s, over today's goal transitions (SG.edges / SG.plan: cool-downs, holds, the way-back guard and the first
transition's feasibility unchanged). Product mode with monster goals only.

Closed loop (C1 / C2): the FSoE physics harness of test_smart_patrol_jumps (Body) in the COMBAT product configuration,
with an empty monster source (no monster ever recognised: every FARM tick is idle). SIMULATED.
  (a) ground start, 9 -> 13 never lands - the recorded V2 / VM2 / VM4 class: the base stays on 0 / 9 for 400 s;
  (b) start on 14, its ropes never grab (the harness has no ropes) - the base loops 14 -> 0 -> 9 -> 13 -> 14 and never
      reaches 24 or 26."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_smart_patrol_jumps as J  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol import sightings as SG  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.observation import MonsterObs  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402

FSOE = "100040000"
COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)


def ctl(mid=FSOE, **kw):
    e = GC.Catalog(GC.ROOT).maps[mid]
    return Controller(GG.load(GC.ROOT / e["json"]), FarmConfig(),
                      SmartPatrolConfig(**{"enabled": True, "movement_only": False, **kw}))


def ready(c, p, progress_t=0.0):
    c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = p, True, 8.0, 8.0
    c._progress_t, c._idle_since = progress_t, (p, 0.0)
    return c


def run_combat(body, seconds, cfg=COMBAT, monsters=None, no_burst=False):
    """J.run with the combat session: an R-B8-like source with fresh pictures - empty (never a monster) unless
    monsters(t, k) gives the screen monsters of a picture. no_burst: after every tick the controller hears that no
    burst went out (as from an attack gate that never sends), so no ATTACK decision counts as progress."""
    kb, es, clk, eng = T.rig(True)
    c = J.ctl(cfg)
    ses = SmartPatrolSession(c, eng, es, tempfile.mkdtemp(), ExecConfig(allow_attack=False),
                             SessionLimits(max_seconds=1e9, max_climb_attempts=None), clock=clk)
    recs, n = [], 0
    for k in range(int(seconds / J.TICK)):
        clk.t = k * J.TICK
        o = Observation(frame_id=k, t=clk.t, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=body.marker(), marker_status=Status.OK, hp=VitalObs(100.0))
        mons = () if monsters is None else tuple(monsters(clk.t, k))
        rec = ses.tick(o, (J.OFF[0], J.OFF[1], 0.9), MonsterView("rb8", True, mons, clk.t, k))
        rec["body"] = body.plat; recs.append(rec)
        if no_burst:
            c.no_burst()
        eng.check_leases()
        new = kb.events[n:]; n = len(kb.events)
        pressed = {key for e, key in new if e == "down"}
        taps = {x for x in ("left", "right") if x in pressed and x not in kb.down_keys}
        body.step(set(kb.down_keys) | {"tap_" + x for x in taps}, "alt" in pressed)
        if ses.stopped:
            break
    ses.stop("test end")
    return c, recs


def progress_marks(recs, new_w=120.0):
    """the test's own progress clock from the rows (independent of the controller's): ATTACK decisions and arrivals on
    a platform not stood on for new_w s (the first one included)."""
    last, marks = {}, []
    for r in recs:
        p = r.get("platform")
        if r.get("state") == "ATTACK" or (p is not None and r["t"] - last.get(p, -1e9) > new_w):
            marks.append(r["t"])
        if p is not None:
            last[p] = r["t"]
    return marks


def goal_starts(recs):
    return [r for r in recs if "progress goal: platform" in (r.get("reason") or "")]


class TestProgressClock(unittest.TestCase):
    def test_first_tick_attack_and_new_platform_are_progress_a_repeat_is_not(self):
        c = ctl()
        self.assertIsNone(c._last_progress())                                 # no clock before the first tick
        c._progress(1.0)
        self.assertEqual(c._last_progress(), 1.0)                             # the session's start
        c.platform = 0; c._progress(2.0)
        self.assertEqual(c._last_progress(), 2.0)                             # the first platform
        c._progress(50.0)
        self.assertEqual(c._last_progress(), 2.0)                             # standing on it is not
        c.platform = 9; c._progress(51.0)
        self.assertEqual(c._last_progress(), 51.0)                            # a platform not stood on before
        c.platform = 0; c._progress(60.0)
        self.assertEqual(c._last_progress(), 51.0)                            # back on 0 within NEW_W: not progress
        c.last_attack_t = 70.0                                                # an attack (the S7 mark) ...
        self.assertEqual(c._last_progress(), 70.0)
        c._s7_prev = 51.0; c.no_burst()                                       # ... withdrawn: no burst went out
        self.assertEqual(c._last_progress(), 51.0)
        c.platform = 9; c._progress(51.0 + SG.NEW_W + 1)
        self.assertEqual(c._last_progress(), 51.0 + SG.NEW_W + 1)             # 9 again after NEW_W: progress

    def test_the_constants_are_the_planned_ones(self):
        self.assertEqual((SG.STALL_S, SG.NEW_W), (60.0, 120.0))


class TestProgressGoal(unittest.TestCase):
    """_goal_step on its own (FSoE ground, idle long enough, height trusted)."""

    def test_no_progress_goal_before_the_stall_time(self):
        c = ready(ctl(), 0, progress_t=50.0)
        self.assertIsNone(c._goal_step(0, SimpleNamespace(x=60.0), None, 50.0 + SG.STALL_S - 1, None))
        self.assertIsNone(c.goal)
        it = c._goal_step(0, SimpleNamespace(x=60.0), None, 50.0 + SG.STALL_S, None)
        self.assertIsNotNone(it)
        self.assertIn("progress goal: platform", it.reason)
        self.assertEqual(c.goal[2:], ("progress",))

    def test_never_without_a_progress_clock(self):
        c = ready(ctl(), 0); c._progress_t = None                            # (direct calls before any tick)
        self.assertIsNone(c._goal_step(0, SimpleNamespace(x=60.0), None, 500.0, None))

    def test_recently_stood_platforms_are_not_candidates(self):
        c = ready(ctl(), 0)
        it = c._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        first = c.goal[0]
        c2 = ready(ctl(), 0); c2._stood[first] = 90.0                         # stood on 10 s ago
        c2._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        self.assertIsNotNone(c2.goal, it.reason)
        self.assertNotEqual(c2.goal[0], first)

    def test_a_plannable_monster_goal_comes_first(self):
        c = ready(ctl(), 0)
        for fid in range(2):
            c.sightings.add(26, 90.0 + 0.3 * fid, 100 + fid, 140.0)
        it = c._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        self.assertIn("monster goal: platform 26", it.reason)
        self.assertEqual(c.goal[2:], ())

    def test_unreachable_sightings_do_not_block_a_progress_goal(self):
        c = ready(ctl(), 0)
        for fid in range(2):
            c.sightings.add(21, 90.0 + 0.3 * fid, 100 + fid, 150.0)          # 21: no guarded way back (P-3)
        it = c._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        self.assertIsNotNone(it)
        self.assertIn("progress goal: platform", it.reason)
        self.assertNotEqual(c.goal[0], 21)

    def test_the_way_back_guard_is_kept(self):
        """from 15 (drop) and 2 (rope 0 down), platform 5 is ONE feasible transition away; only the way-back guard
        rejects it (P-3: no way back from 5)."""
        for start, x in ((15, 74.9), (2, 30.8)):
            c = ready(ctl(), start)
            loc = SimpleNamespace(x=x)
            for q in c.world.spans:
                if q not in (start, 5):
                    c._stood[q] = 95.0                                        # only 5 qualifies
            self.assertIsNone(c._goal_step(start, loc, None, 100.0, None), start)
            self.assertIsNone(c.goal)
            fwd, _ = SG.edges(c, 100.0, n1=False)                             # counter-check: without the guard
            anyway = {q: set(c.world.spans) for q in c.world.spans}           # 5 is planned
            res = SG.plan(start, {5: 0}, fwd, anyway, feasible=lambda k, e: c._goal_feasible(k, e, start, loc))
            self.assertEqual((res["goal"], res["transitions"]), (5, 1), start)

    def test_the_trips_rule_moves_on(self):
        c = ready(ctl(), 0)
        c._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        q = c.goal[0]
        c.goal = None; c._idle_since = (0, 0.0)                               # the route failed (tick() clears it)
        c._goal_step(0, SimpleNamespace(x=60.0), None, 110.0, None)
        self.assertEqual(c.goal[0], q)                                        # second trip
        c.goal = None; c._idle_since = (0, 0.0)
        c._goal_step(0, SimpleNamespace(x=60.0), None, 120.0, None)
        self.assertNotEqual(c.goal[0], q)                                     # suppressed: another platform

    def test_a_route_in_progress_continues_without_sightings_and_ends_on_arrival(self):
        c = ready(ctl(), 0)
        c._goal_step(0, SimpleNamespace(x=60.0), None, 100.0, None)
        q = c.goal
        c._idle_since = (0, 105.0)                                            # idle 0 s, nothing seen anywhere
        self.assertIsNotNone(c._goal_step(0, SimpleNamespace(x=60.0), None, 105.0, None))
        self.assertEqual(c.goal, q)                                           # not re-planned, not cut
        c._goal_arrival(q[0])
        self.assertIsNone(c.goal)

    def test_a_fight_on_a_stepping_stone_ends_the_route(self):
        """review MAJOR-1: a route (24 -> 26) whose stepping stone 24 had an attack after the route began is ended:
        24 is farmed normally (no stepping-stone escape either)."""
        c = ready(ctl(), 24); c.goal, c.jump_chain = (26, 90.0, "progress"), True
        c._idle_since = (24, 110.0)
        c.last_attack_t = 85.0                                                # before the route: it continues
        self.assertIsNotNone(c._goal_step(24, SimpleNamespace(x=110.0), None, 110.0, None))
        c.mode, c.goal, c.jump_chain = "FARM", (26, 90.0, "progress"), True
        c.last_attack_t = 109.0                                               # fought on 24 since the route began
        self.assertIsNone(c._goal_step(24, SimpleNamespace(x=110.0), None, 110.0, None))
        self.assertEqual((c.goal, c.jump_chain), (None, False))


class TestClosedLoop(unittest.TestCase):
    def check_route(self, recs, ok):
        starts = goal_starts(recs)
        self.assertTrue(starts, [r["reason"] for r in recs[-3:]])
        marks = progress_marks(recs)
        t0 = starts[0]["t"]
        last = max(m for m in marks if m < t0)
        self.assertGreaterEqual(t0 - last, SG.STALL_S - 0.15, (t0, last))  # only after STALL_S without progress
        self.assertTrue(ok(recs), sorted({r["body"] for r in recs}))
        self.assertTrue(all(v for _, v in J.changes(recs)), J.changes(recs))   # nothing unverified counted

    def test_a_ground_stall_leaves_for_another_platform(self):
        """(a): the base stays on 0 / 9 for 400 s (measured); M5 leaves by a verified transition."""
        c, recs = run_combat(J.Body(0, 40.0, unlandable={13}), 400.0)
        new = lambda rs: [r for r in rs if r["level_change"] and r["verified"] and r["level_change"][1] not in (0, 9)]  # noqa: E731
        self.check_route(recs, new)

    def test_a_rope_platform_loop_reaches_a_platform_it_never_reached(self):
        """(b): ropes never grab; the base loops 14 -> 0 -> 9 -> 13 -> 14 (measured); M5 reaches 24 or 26."""
        a, b = ctl().world.spans[14][0]
        c, recs = run_combat(J.Body(14, (a + b) / 2), 400.0)
        self.check_route(recs, lambda rs: {24, 26} & {r["body"] for r in rs})

    def test_strict_validation_never_starts_a_progress_goal(self):
        c, recs = run_combat(J.Body(0, 40.0, unlandable={13}), 200.0,
                             cfg=SmartPatrolConfig(enabled=True, movement_only=False, validate_transitions=True))
        self.assertFalse(goal_starts(recs))

    def test_movement_only_and_no_recovery_never_start_one(self):
        """the same stall as (a), where the product combat session leaves after ~117 s: movement-only (the jumps
        harness's own session) and a session without recovery stay."""
        c, recs, kb = J.run(J.Body(0, 40.0, unlandable={13}), 200.0)
        self.assertFalse(goal_starts(recs))
        c, recs = run_combat(J.Body(0, 40.0, unlandable={13}), 200.0,
                             cfg=SmartPatrolConfig(enabled=True, movement_only=False, recovery=False))
        self.assertFalse(goal_starts(recs))

    def test_never_while_engaged(self):
        """a monster stands in front of the character for the whole run and no burst ever goes out (every ATTACK mark
        is withdrawn, so the clock sees no attack): the stall time passes, but an engaged bot never starts a progress
        goal (re-check MINOR-5: the run must really pass STALL_S without progress)."""
        mon = MonsterObs("m", 440.0, 450.0, (420, 410, 460, 450), 0.9, "left")
        c, recs = run_combat(J.Body(0, 40.0, unlandable={13}), 150.0, monsters=lambda t, k: (mon,), no_burst=True)
        engaged = [r for r in recs if r["state"] in ("APPROACH", "ATTACK")]
        self.assertGreater(len(engaged), 0.8 * len(recs), {r["state"] for r in recs})
        self.assertGreaterEqual(recs[-1]["t"] - c._last_progress(), SG.STALL_S + 30.0)   # stalled for > 90 s
        self.assertFalse(goal_starts(recs))


class TestMeasure(unittest.TestCase):
    def test_stretches_and_goal_outcomes(self):
        rows = [dict(t=0.0, state="PAUSED", platform=None)]
        rows += [dict(t=1.0 + i, state="SEARCH", platform=0) for i in range(70)]           # 0 is new at 1 s
        rows += [dict(t=71.0, state="JUMP", platform=0, goal=24,
                      reason="progress goal: platform 24 (no progress for 70 s, 1 transitions) - jump leg")]
        rows += [dict(t=72.0, state="WAIT", platform=24, goal=None, level_change=[0, 24], verified=True)]
        rows += [dict(t=73.0 + i, state="SEARCH", platform=24) for i in range(5)]
        rows += [dict(t=78.0, state="ATTACK", platform=24, sent="attack burst: sent")]
        m = SC.progress(rows)
        self.assertEqual(m["over"], 1)
        self.assertAlmostEqual(m["longest"], 72.0)                           # session start -> 72.0 (24 is new)
        self.assertEqual(m["goals"], dict(started=1, reached=1, ended=0, open=0))

    def test_unverified_displaced_abandoned_and_open_routes_are_not_reached(self):
        start = dict(t=1.0, state="TRAVEL", platform=14, goal=8, reason="progress goal: platform 8 (x) - to rope 2")
        for arrival in (dict(level_change=[14, 8], verified=False), dict(recovered="displaced")):
            rows = [start, dict(t=2.0, state="WAIT", platform=8, goal=None, **arrival)]
            self.assertEqual(SC.progress(rows)["goals"], dict(started=1, reached=0, ended=1, open=0), arrival)
        rows = [start, dict(t=2.0, state="WAIT", platform=14, goal=None, recovered="abandoned")]
        self.assertEqual(SC.progress(rows)["goals"], dict(started=1, reached=0, ended=1, open=0))
        rows = [start, dict(t=2.0, state="CLIMB", platform=14, goal=8)]
        self.assertEqual(SC.progress(rows)["goals"], dict(started=1, reached=0, ended=0, open=1))


if __name__ == "__main__":
    unittest.main()
