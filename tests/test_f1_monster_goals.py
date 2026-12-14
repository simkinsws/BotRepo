"""F1 (2026-12-03, PRODUCT_EFFECTIVENESS_PROPOSAL.md revision 3, 6.2): monster-directed patrol. Covers:
  - the sightings memory: two distinct pictures, expiry, clearing on screen, trips without an attack;
  - placement on ONE platform (ambiguous / none ignored);
  - the goal search: fewest transitions, more monsters first, the way-back guard on every platform of the path, the
    first-transition feasibility check, the transition limit;
  - today's executable edges only: the T1 rule kept, the goal-jump margin, blocked jumps and cooling-down ropes;
  - the switch: off in strict validation, movement-only and without recovery; a failed / unexpected transition ends a
    goal; the session row names the goal;
  - recorded evidence (the B0 baseline sessions, when present): with the switch off nothing changes; with it on, FSoE's
    idle ground leads to platform 26 over 0 -> 24, and HHG II's ground has no guarded way up (documented limits)."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import f1_replay as F  # noqa: E402
from smart_patrol_sim_vitals import CombatGame, run_vitals  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import sightings as SG  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig  # noqa: E402
from msbot.observation import MonsterObs  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402

FSOE, HHG2 = "100040000", "104040001"
COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)


def ctl(mid=FSOE, **kw):
    e = GC.Catalog(GC.ROOT).maps[mid]
    return Controller(GG.load(GC.ROOT / e["json"]), FarmConfig(),
                      SmartPatrolConfig(**{"enabled": True, "movement_only": False, **kw}))


class TestMemory(unittest.TestCase):
    def test_two_distinct_pictures_and_expiry(self):
        m = SG.Memory()
        m.add(26, 10.0, 7, 140.0); m.add(26, 10.1, 7, 150.0)           # one picture, two monsters
        self.assertEqual(m.live(10.2), {})                               # one picture is not enough
        m.add(26, 10.5, 8, 141.0)
        self.assertEqual(m.live(10.6), {26: 2})                          # best picture: 2 monsters
        self.assertEqual(m.live(10.0 + SG.SIGHTING_TTL_S + 0.2), {})     # picture 7 expired: one picture left

    def test_clear_only_what_was_on_screen(self):
        m = SG.Memory()
        for fid, x in ((1, 20.0), (2, 21.0), (3, 120.0), (4, 121.0)):
            m.add(0, 1.0, fid, x)
        m.clear(0, 0.0, 50.0)
        self.assertEqual(sorted(x for _, _, x in m.seen[0]), [120.0, 121.0])

    def test_trips_without_an_attack(self):
        m = SG.Memory()
        m.trip(5, 0.0); self.assertFalse(m.suppressed(5, 1.0))
        m.trip(5, 10.0); self.assertTrue(m.suppressed(5, 11.0))
        self.assertFalse(m.suppressed(5, 10.0 + SG.TRIP_WINDOW_S + 1))
        m.attacked(5); m.trip(5, 200.0); self.assertFalse(m.suppressed(5, 201.0))


class TestPlacementAndPlan(unittest.TestCase):
    def test_place_on_one_platform_only(self):
        c = ctl()
        y = c.world.surface_y(26, 140.0)
        self.assertEqual(SG.place(c.world, 140.0, y, 1.25), 26)
        self.assertIsNone(SG.place(c.world, 140.0, y - 6.0, 1.25))       # in the air: no platform
        world = SimpleNamespace(spans={1: [(0, 10)], 2: [(0, 10)]}, span_at=lambda q, x: (0, 10),
                                surface_y=lambda q, x, near=None: 5.0 if q == 1 else 5.5)
        self.assertIsNone(SG.place(world, 3.0, 5.2, 1.25))               # two surfaces fit: ambiguous

    def test_plan_guard_feasibility_preference_limit(self):
        fwd = {0: [(1, "rope", "a"), (2, "jump", "b")], 1: [(3, "rope", "c")], 2: [], 3: []}
        back = {1: {0}, 2: set(), 3: {1}}
        self.assertEqual(SG.plan(0, {2: 5}, fwd, back), None)            # no way back from 2
        self.assertEqual(SG.plan(0, {3: 1}, fwd, back)["first"][:2], (1, "rope"))
        self.assertIsNone(SG.plan(0, {3: 1}, fwd, back, feasible=lambda k, e: k != "rope"))
        self.assertIsNone(SG.plan(0, {3: 1}, fwd, back, max_n=1))         # two transitions needed
        r = SG.plan(0, {1: 1, 3: 4}, fwd, back)
        self.assertEqual(r["goal"], 3)                                     # more monsters first
        back3 = {1: {0}, 2: set(), 3: set()}
        self.assertEqual(SG.plan(0, {3: 4, 1: 1}, fwd, back3)["goal"], 1)  # 3 fails the guard: the next goal

    def test_fsoe_edges_keep_the_t1_rule_and_the_blocks(self):
        c = ctl(rope_jumps=False)                                           # F1 alone (N1: tests/test_n1_rope_jumps.py)
        fwd, back = SG.edges(c, 0.0)
        self.assertIn((24, "jump"), [(q, k) for q, k, _ in fwd[0]])
        self.assertFalse([1 for q, k, _ in fwd[8] if k == "jump"])        # 8 has a rope: no jumps from it
        r = SG.plan(0, {26: 3}, fwd, back)
        self.assertEqual((r["goal"], r["first"][0], r["first"][1], r["transitions"]), (26, 24, "jump", 2))
        self.assertIsNone(SG.plan(0, {21: 3}, fwd, back))                 # 21: no guarded route (open issue P-3)
        e = next(x for q, k, x in fwd[0] if q == 24)
        c.jump_blocked.add(c._ekey(e))
        self.assertIsNone(SG.plan(0, {26: 3}, *SG.edges(c, 0.0)))          # a blocked jump is not used
        c.nav.block(2, 100.0); c.nav.block(3, 100.0)
        self.assertFalse([1 for q, k, x in SG.edges(c, 50.0)[0][14] if k == "rope" and q == 8])   # cooling down
        self.assertTrue([1 for q, k, x in SG.edges(c, 150.0)[0][14] if k == "rope" and q == 8])


class TestSwitch(unittest.TestCase):
    def test_off_in_validation_movement_only_and_without_recovery(self):
        self.assertTrue(ctl()._goals_on())
        for kw in (dict(validate_transitions=True), dict(movement_only=True), dict(recovery=False),
                   dict(monster_goals=False)):
            self.assertFalse(ctl(**kw)._goals_on(), kw)

    def test_a_failed_or_unexpected_transition_ends_the_goal(self):
        for rec in ("abandoned", "displaced"):
            c = ctl(); c.goal = (26, 1.0)
            with mock.patch.object(c, "_tick", return_value=Intent("WAIT", None, "x", 0, recovered=rec)):
                c.tick(None, None, None, 2.0)
            self.assertIsNone(c.goal, rec)

    def test_the_session_row_names_the_goal(self):
        # The fixture is a mock run in which a goal starts. Seed 2 was one until M1b (da5bb12, rope alignment from
        # rest) changed that run's timeline: its patrol then reaches no idle stretch with sightings elsewhere in 120 s
        # (none in 240 s either), while seeds 1, 3 and 4 still start monster goals. Seed 4 starts its first at ~61 s.
        g = CombatGame("105050000", 4, contact_dmg=8.0, **CombatGame.MEASURED)
        recs = run_vitals("105050000", 4, 120, game=g, cfg=COMBAT, exec_cfg=ExecConfig(allow_attack=True))[4]
        started = [r for r in recs if "monster goal" in (r.get("reason") or "")]
        self.assertTrue(started)                                           # the mock run where a goal starts
        self.assertTrue(any(r.get("goal") is not None for r in recs))
        self.assertTrue(all("goal" in r for r in recs))


def ready(c, p):
    c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = p, True, 8.0, 8.0
    return c


def seen_on(c, q, x, n=2, t=10.0):
    for fid in range(n):
        c.sightings.add(q, t + 0.3 * fid, 100 + fid, x)


class TestControllerGoals(unittest.TestCase):
    """the F1 hooks of the controller, each on its own (review of 2026-12-03, S1-S5)."""

    def test_leave_only_after_the_idle_time(self):
        c = ready(ctl(), 0); seen_on(c, 26, 140.0)
        loc = SimpleNamespace(x=60.0)
        c._idle_since = (0, 11.0)
        self.assertIsNone(c._goal_step(0, loc, None, 12.0, None))                    # idle 1 s: stays
        c._idle_since = (0, 8.0)
        it = c._goal_step(0, loc, None, 12.0, None)
        self.assertEqual(it.state, "JUMP"); self.assertIn("monster goal: platform 26", it.reason)
        self.assertEqual(c.goal[0], 26)

    def test_the_route_in_progress_is_not_cut_by_the_trips_rule(self):
        c = ready(ctl(), 14); seen_on(c, 8, 70.0)
        c.sightings.trip(8, 1.0); c.sightings.trip(8, 2.0)                           # 2 trips: 8 is suppressed ...
        c._idle_since = (14, 0.0)
        with mock.patch.object(c, "_travel", return_value=Intent("TRAVEL", "left", "to rope 2", 14)):
            self.assertIsNone(c._goal_step(14, SimpleNamespace(x=80.0), None, 12.0, None))   # ... as a new goal
            c.goal = (8, 3.0)                                                         # but a route already under way
            it = c._goal_step(14, SimpleNamespace(x=80.0), None, 12.0, None)
        self.assertEqual(it.state, "TRAVEL"); self.assertIn("monster goal: platform 8", it.reason)

    def test_a_route_in_progress_continues_without_the_idle_wait(self):
        c = ready(ctl(), 14); seen_on(c, 8, 70.0)
        c._idle_since = (14, 12.0)                                                    # idle for 0 s on this platform
        with mock.patch.object(c, "_travel", return_value=Intent("TRAVEL", "left", "to rope 2", 14)):
            self.assertIsNone(c._goal_step(14, SimpleNamespace(x=80.0), None, 12.0, None))   # a new goal waits
            c.goal = (8, 3.0)
            self.assertEqual(c._goal_step(14, SimpleNamespace(x=80.0), None, 12.0, None).state, "TRAVEL")

    def test_goals_never_touch_the_navigator_clock(self):
        c = ready(ctl(), 0); c.nav.now = 5.0; c._idle_since = (0, 0.0)
        seen_on(c, 21, 150.0)                                                         # no guarded route to 21
        self.assertIsNone(c._goal_step(0, SimpleNamespace(x=60.0), None, 12.0, None))
        seen_on(c, 26, 140.0)
        self.assertIsNotNone(c._goal_step(0, SimpleNamespace(x=60.0), None, 12.0, None))
        self.assertEqual(c.nav.now, 5.0)

    def test_arrival_ends_the_route_and_the_stepping_stone_escape(self):
        c = ctl(); c.goal, c.jump_chain = (26, 1.0), True
        c._goal_arrival(24)
        self.assertEqual((c.goal, c.jump_chain), ((26, 1.0), True))                  # a stepping stone: the route runs
        c._goal_arrival(26)
        self.assertEqual((c.goal, c.jump_chain), (None, False))

    def test_a_step_back_a_latch_or_an_unverified_arrival_ends_the_goal_and_legs_end_idle_time(self):
        for it in (Intent("RECOVER", "down", "x", 0, recovered="step back"), Intent("LATCHED", None, "x", 0),
                   Intent("WAIT", None, "x", 8, accepted_level_change=(14, 8), verified=False)):
            c = ctl(); c.goal, c._idle_since = (26, 1.0), (0, 1.0)
            with mock.patch.object(c, "_tick", return_value=it):
                c.tick(None, None, None, 2.0)
            self.assertIsNone(c.goal, it)
        c = ctl(); c.goal, c._idle_since = (26, 1.0), (0, 1.0)
        with mock.patch.object(c, "_tick", return_value=Intent("JUMP", None, "jump: in the air", 0)):
            c.tick(None, None, None, 2.0)
        self.assertEqual((c.goal, c._idle_since), ((26, 1.0), None))               # a running leg keeps its goal

    def test_sightings_use_the_position_at_the_pictures_capture_time(self):
        c = ctl(); c.platform = 0
        sc = c.farm_cfg.screen_px_per_minimap_px
        y26, y50 = c.world.surface_y(26, 140.0), c.world.surface_y(0, 50.0)
        c._hist.append((10.0, 0, 50.0, y50, 400.0, 450.0))                         # where the bot stood at 10.0
        obs = SimpleNamespace(player=SimpleNamespace(x=400.0, feet_y=450.0))
        mon = MonsterObs("m", 400.0 + (140.0 - 50.0) * sc, 450.0 + (y26 - y50) * sc, (0, 0, 1, 1), 0.9, "left")
        c._sight(MonsterView("rb8", True, (mon,), 10.0, 7), obs, SimpleNamespace(x=100.0), 10.3)   # now at x 100
        self.assertEqual([round(x, 1) for _, _, x in c.sightings.seen.get(26, ())], [140.0])
        c._sight(MonsterView("rb8", True, (mon,), 10.0, 7), obs, SimpleNamespace(x=100.0), 10.4)   # same picture
        self.assertEqual(len(c.sightings.seen[26]), 1)
        c._sight(MonsterView("rb8", True, (mon,), 9.6, 8), obs, SimpleNamespace(x=100.0), 10.35)   # no position
        self.assertEqual(len(c.sightings.seen[26]), 1)                               # within 0.25 s: ignored

    def test_goal_feasibility_matches_the_t1_starter(self):
        from msbot.smart_patrol import jumps as JM
        base = ctl()
        for p in sorted(base.world.spans):
            if p in base.rope_platforms:
                continue
            e = JM.escape(p, base.jump_edges, base.rope_platforms)
            if e is None or e.start != p:
                continue
            a, b = base.world.spans[p][0][0], base.world.spans[p][-1][1]
            for x in (a + 0.5, (a + b) / 2, b - 0.5):
                c = ready(ctl(), p)
                tx = c._jump_tx(e, SimpleNamespace(x=x))
                it = c._start_jump(p, SimpleNamespace(x=x), 1.0)
                self.assertEqual(it is not None, tx is not None, (p, x))
                if it is not None:
                    self.assertAlmostEqual(c.jx, tx)


@unittest.skipUnless((F.B0_FSOE / "session.jsonl").exists() and (F.B0_HHG2 / "session.jsonl").exists(),
                     "the B0 baseline recordings are not here")
class TestRecordedBaselines(unittest.TestCase):
    def test_switch_off_changes_nothing_and_on_goes_to_26_first(self):
        _, off = F.replay(F.B0_FSOE, FSOE, goals=False)
        _, on = F.replay(F.B0_FSOE, FSOE, goals=True)
        self.assertFalse([1 for _, it in off if "monster goal" in (it.reason or "")])
        k = next(i for i, (_, it) in enumerate(on) if "monster goal" in (it.reason or ""))
        self.assertEqual([(it.state, it.action, it.reason) for _, it in off[:k]],
                         [(it.state, it.action, it.reason) for _, it in on[:k]])   # identical up to the first goal
        r, it = on[k]
        self.assertIn("monster goal: platform 26", it.reason)
        self.assertIn("platform 0 -> 24", it.reason)
        self.assertEqual((it.state, r["platform"]), ("JUMP", 0))            # leaves the idle ground

    def test_hhg2_ground_has_no_guarded_way_up(self):
        c, on = F.replay(F.B0_HHG2, HHG2, goals=True, until=200)
        self.assertTrue(c.sightings.live(on[-1][0]["t"]))                  # monsters were seen above ...
        self.assertFalse([1 for _, it in on if "monster goal" in (it.reason or "")])   # ... but no goal route:
        self.assertEqual(SG.goal_reach(c)[0], set())                       # the only jump up (rise 4.1) exceeds the
        #  goal margin and its next jump (8 -> 2) failed 2 of 2 live (open issue P-7); the rope needs a jump-grab.
        #  Today's T1 escape still lifts the bot onto 8, and from 8 the goals can try 8 -> 2 (review S6):
        self.assertIn(2, SG.goal_reach(c)[8])

    def test_the_baseline_measure_is_frozen(self):
        """O-3 keeps the definition B0 was measured with (review B1): F1's goal graph must not change it."""
        from msbot.smart_patrol import session_checks as SC
        for d, mid, want, reach0 in ((F.B0_FSOE, FSOE, 0.1717, {8, 9, 13, 14, 24, 26}),
                                     (F.B0_HHG2, HHG2, 0.7169, {1, 2, 7, 8})):
            c = ctl(mid)
            self.assertEqual(SC.goal_reach(c)[0], reach0, mid)
            self.assertAlmostEqual(SC.check(d, ctl=c)["engagement"]["reachable_idle_share"], want, places=4)


if __name__ == "__main__":
    unittest.main()
