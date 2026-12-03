"""N1 (2026-12-03): monster-goal jumps may also start on a platform that has a rope. Covers:
  - the switch: N1 edges exist only where monster goals are on (not with the switch off, in strict validation,
    movement-only, without recovery or with goals off) - and then the drop set is exactly the one without N1;
  - the edges: exactly the jump edges from rope platforms within the goal margin (FSoE 2->3, 8->5, 35->41; HHG II
    14->17); the T1 stepping-stone escape and its starter are unchanged;
  - the drops N1 keeps: a superset of the set without N1; on FSoE the 18 listed; each starts on a platform that the
    transitions without N1 never reach from the ground, so the patrol of the area reachable before is unchanged;
  - the goal graph and its way-back guard: from 8 a goal to 5 (jump 8->5) and to 21 (then the walk-off 5->21); from
    the ground still none (transition limit 4); a blocked N1 jump is not used;
  - the frozen F0 reachable-idle measure ignores N1;
  - controller level: on 8 with sightings on 5, the goal starts the jump 8 -> 5 through the existing jump leg;
  - recorded evidence (B0 / B1 sessions, when present): replays are identical up to the first N1 goal decision.
Modelled reachability only: none of this shows that the jumps or the round trip work in the game."""
import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import f1_replay as F  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import jumps as JM  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol import sightings as SG  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402

FSOE, HHG2 = "100040000", "104040001"
NEW_FSOE_DROPS = {(1, 0, "drop"), (3, 2, "drop"), (3, 2, "off"), (5, 0, "drop"), (5, 1, "drop"), (5, 1, "off"),
                  (5, 8, "drop"), (21, 0, "drop"), (21, 8, "off"), (21, 14, "drop"), (21, 24, "drop"),
                  (21, 26, "drop"), (21, 38, "drop"), (37, 38, "drop"), (38, 0, "drop"), (38, 0, "off"),
                  (41, 35, "drop"), (41, 35, "off")}


def ctl(mid=FSOE, **kw):
    e = GC.Catalog(GC.ROOT).maps[mid]
    return Controller(GG.load(GC.ROOT / e["json"]), FarmConfig(),
                      SmartPatrolConfig(**{"enabled": True, "movement_only": False, **kw}))


def drops(d):
    return {(p, e.to, e.kind) for p, es in d.items() for e in es}


def reach(g, s):
    seen, q = {s}, deque([s])
    while q:
        u = q.popleft()
        for v in g.get(u, ()):
            if v not in seen:
                seen.add(v); q.append(v)
    return seen


class TestSwitch(unittest.TestCase):
    def test_only_with_monster_goals_and_then_nothing_else_changes(self):
        on = ctl()
        self.assertTrue(on.rope_jumps)
        for kw in (dict(rope_jumps=False), dict(monster_goals=False), dict(validate_transitions=True),
                   dict(movement_only=True), dict(recovery=False)):
            c = ctl(**kw)
            self.assertEqual(c.rope_jumps, {}, kw)
            self.assertEqual(drops(c.drop_edges), drops(c.drop_edges_base), kw)     # the set without N1
            self.assertEqual(drops(c.drop_edges_base), drops(on.drop_edges_base), kw)
        fwd = SG.edges(ctl(rope_jumps=False), 0.0)[0]
        self.assertFalse([1 for p in on.rope_platforms for _, k, _ in fwd[p] if k == "jump"])   # F1's T1 rule


class TestEdges(unittest.TestCase):
    def test_exactly_the_rope_platform_jumps_within_the_goal_margin(self):
        for mid, want in ((FSOE, {(2, 3), (8, 5), (35, 41)}), (HHG2, {(14, 17)})):
            c = ctl(mid)
            lim = c.jump_px - JM.MARGIN - SG.GOAL_JUMP_MARGIN
            got = {(p, e.to) for p, es in c.rope_jumps.items() for e in es}
            self.assertEqual(got, want, mid)
            self.assertTrue(all(p in c.rope_platforms and e.rise <= lim for p, es in c.rope_jumps.items() for e in es))
            above = {(p, e.to) for p, es in c.jump_edges.items() if p in c.rope_platforms for e in es if e.rise > lim}
            self.assertFalse(got & above, mid)                                   # e.g. FSoE 8 -> 21 (rise 4.19): never

    def test_the_t1_escape_is_unchanged(self):
        on, off = ctl(), ctl(rope_jumps=False)
        for p in sorted(on.world.spans):
            a = JM.escape(p, on.jump_edges, on.rope_platforms)
            b = JM.escape(p, off.jump_edges, off.rope_platforms)
            self.assertEqual(a and (a.start, a.to), b and (b.start, b.to), p)
        c = ctl(); c.platform, c.height_trusted, c.walk_speed_steady = 8, True, 8.0
        self.assertIsNone(c._start_jump(8, SimpleNamespace(x=66.6), 1.0))        # the starter: never from a rope platform


class TestDrops(unittest.TestCase):
    def test_fsoe_new_drops_only_leave_the_newly_reached_platforms(self):
        c = ctl()
        old, new = drops(c.drop_edges_base), drops(c.drop_edges)
        self.assertTrue(old <= new)
        self.assertEqual(new - old, NEW_FSOE_DROPS)
        g = {p: [q for q, _, _ in c.nav._edges(p)] for p in c.world.spans}         # every transition WITHOUT N1
        for p, es in c.jump_edges.items():
            if p not in c.rope_platforms:
                g[p] += [e.to for e in es]
        for p, q, _ in old:
            g[p].append(q)
        before = reach(g, 0)
        self.assertFalse({p for p, _, _ in new - old} & before)                  # no new drop where the bot went before
        self.assertTrue({5, 21} <= reach({p: [q for q, _, _ in v] for p, v in SG.edges(c, 0.0)[0].items()}, 8))

    def test_hhg2_new_drops(self):
        c = ctl(HHG2)
        self.assertEqual(drops(c.drop_edges) - drops(c.drop_edges_base), {(17, 14, "drop"), (17, 14, "off")})


class TestGoals(unittest.TestCase):
    def test_from_8_to_5_and_21_with_a_way_back_none_from_the_ground(self):
        c = ctl()
        fwd, back = SG.edges(c, 0.0)
        self.assertIn((5, "jump"), [(q, k) for q, k, _ in fwd[8]])
        r = SG.plan(8, {5: 2}, fwd, back)
        self.assertEqual((r["goal"], r["first"][:2], r["transitions"]), (5, (5, "jump"), 1))
        r = SG.plan(8, {21: 3}, fwd, back)
        self.assertEqual((r["goal"], r["first"][:2], r["transitions"]), (21, (5, "jump"), 2))
        self.assertEqual(SG.plan(14, {21: 3}, fwd, back)["transitions"], 3)       # rope 14 -> 8 first
        self.assertIsNone(SG.plan(0, {21: 3}, fwd, back))                          # 5 transitions: over the limit 4
        self.assertTrue(0 in reach(back, 21) and 8 in reach(back, 5))            # the way back: the kept drops

    def test_a_blocked_n1_jump_is_not_used(self):
        c = ctl()
        e = next(e for e in c.rope_jumps[8] if e.to == 5)
        c.jump_blocked.add(c._ekey(e))
        self.assertIsNone(SG.plan(8, {5: 2}, *SG.edges(c, 0.0)))

    def test_the_frozen_baseline_measure_ignores_n1(self):
        for mid in (FSOE, HHG2):
            self.assertEqual(SC.goal_reach(ctl(mid)), SC.goal_reach(ctl(mid, rope_jumps=False)), mid)

    def test_controller_starts_the_jump_8_to_5(self):
        c = ctl()
        c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = 8, True, 8.0, 8.0
        for fid in range(2):
            c.sightings.add(5, 10.0 + 0.3 * fid, 100 + fid, 66.0)
        c._idle_since = (8, 0.0)
        it = c._goal_step(8, SimpleNamespace(x=60.0), None, 12.0, None)
        self.assertEqual(it.state, "JUMP")
        self.assertIn("monster goal: platform 5", it.reason)
        self.assertIn("jump leg: platform 8 -> 5", it.reason)
        self.assertEqual((c.jleg.start, c.jleg.to, c.goal[0]), (8, 5, 5))
        self.assertTrue(c.jleg.lo <= c.jx <= c.jleg.hi)


@unittest.skipUnless(all((d / "session.jsonl").exists() for d in (F.B0_FSOE, F.B0_HHG2, F.B1_S1, F.B1_S2)),
                     "the B0 / B1 recordings are not here")
class TestRecorded(unittest.TestCase):
    def test_identical_up_to_the_first_n1_goal(self):
        for d, mid, first in ((F.B0_FSOE, FSOE, "monster goal: platform 21"), (F.B1_S1, FSOE, "monster goal: platform 21"),
                              (F.B1_S2, FSOE, "monster goal: platform 5"), (F.B0_HHG2, HHG2, None)):
            _, on = F.replay(d, mid)
            _, off = F.replay(d, mid, rope_jumps=False)
            a = [(it.state, it.action, it.reason) for _, it in on]
            b = [(it.state, it.action, it.reason) for _, it in off]
            k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
            if first is None:
                self.assertIsNone(k, mid); continue
            self.assertIsNotNone(k, d.name)
            self.assertIn(first, a[k][2], d.name)                                 # the first difference: an N1 goal


if __name__ == "__main__":
    unittest.main()
