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
        c = ctl()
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
        g = CombatGame("105050000", 2, contact_dmg=8.0, **CombatGame.MEASURED)
        recs = run_vitals("105050000", 2, 120, game=g, cfg=COMBAT, exec_cfg=ExecConfig(allow_attack=True))[4]
        started = [r for r in recs if "monster goal" in (r.get("reason") or "")]
        self.assertTrue(started)                                           # the mock run where a goal starts
        self.assertTrue(any(r.get("goal") is not None for r in recs))
        self.assertTrue(all("goal" in r for r in recs))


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
        #  goal margin and its next jump (8 -> 2) failed 2 of 2 live (open issue P-7); the rope needs a jump-grab


if __name__ == "__main__":
    unittest.main()
