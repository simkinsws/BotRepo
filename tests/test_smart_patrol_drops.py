"""T2 planned drops (msbot/smart_patrol/jumps.py drop_edges + Controller drop legs), offline - mocked keys only.

Geometry: drop-through and walk-off edges onto the first floor below, kept only inside a strongly connected component of
the executable transitions (never into a dead end). Closed loop: the REAL session + executor + InputEngine (fake
keyboard) on tests/smart_patrol_sim_drops.PhysGame (SIMULATOR ASSUMPTIONS labelled there: gravity of the measured jump,
one-way landings, walk-off falls). Each drop counts only when VERIFIED (target platform, airtime, still marker, the only
floor at the established height). Nothing here sends a real key."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smart_patrol_sim_drops import PhysGame, run_phys  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import geograph as GG, jumps as JM  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402

FSOE = "100040000"
CFG = SmartPatrolConfig(enabled=True, movement_only=True)
CAT = GC.Catalog(GC.ROOT)


def ctl(mid=FSOE, cfg=CFG):
    return Controller(GG.load(GC.ROOT / CAT.maps[mid]["json"]), FarmConfig(), cfg)


def game(seed=1, start_platform=14, **kw):
    g0 = PhysGame(FSOE, seed)
    a, b = g0.w.spans[start_platform][0]
    return PhysGame(FSOE, seed, start=(start_platform, (a + b) / 2), n_monsters=0, quantize=True, **kw)


def transitions(recs):
    return [(r["level_change"], r["verified"], r["reason"]) for r in recs if r.get("level_change")]


class TestDropEdges(unittest.TestCase):
    def test_fsoe_drops_into_the_cycle_and_away_from_rope_tops(self):
        c = ctl()
        kinds = {(e.start, e.to, e.kind) for es in c.drop_edges.values() for e in es}
        for want in ((14, 0, "drop"), (14, 0, "off"), (8, 14, "drop")):
            self.assertIn(want, kinds)
        for es in c.drop_edges.values():
            for e in es:
                if e.kind == "drop":
                    for r in c.world.g["ropes"]:
                        y = JM._surface(c.world, e.start, r["x"])
                        if y is not None and abs(r["top"] - y) <= 2.0:   # a rope top on this platform
                            self.assertFalse(e.lo - JM.ROPE_CLEAR < r["x"] < e.hi + JM.ROPE_CLEAR, (e, r["i"]))

    def test_every_kept_drop_stays_in_one_no_dead_end_component(self):
        for mid in sorted(CAT.maps):
            c = ctl(mid)
            g = {p: [q for q, _, _ in c.nav._edges(p)] for p in c.world.spans}
            for p, es in c.jump_edges.items():
                if p not in c.rope_platforms:
                    g.setdefault(p, []).extend(e.to for e in es)
            for p, es in c.drop_edges.items():
                g.setdefault(p, []).extend(e.to for e in es)
            comp = JM.scc(list(c.world.spans), g)
            for es in c.drop_edges.values():
                for e in es:
                    self.assertEqual(comp[e.start], comp[e.to], (mid, e))
                    self.assertGreaterEqual(e.drop, JM.DROP_MIN, (mid, e))

    def test_a_walk_off_landing_range_covers_the_fastest_assumed_walk(self):
        c = ctl()
        for es in c.drop_edges.values():
            for e in es:
                if e.kind != "off":
                    continue
                s = 1 if e.direction == "right" else -1
                reach = JM.OFF_SPEED * JM.fall_s(e.drop, c.jump_px - JM.MARGIN)
                self.assertGreaterEqual(e.hi - e.lo, reach, e)
                y = JM._surface(c.world, e.start, e.x)
                for k in range(1, int(reach / 0.25) + 1):
                    self.assertEqual(JM._first_below(c.world, e.start, e.x + s * k * 0.25, y)[1], e.to, e)

    def test_off_by_config_and_in_strict_validation(self):
        self.assertEqual(ctl(cfg=SmartPatrolConfig(enabled=True, movement_only=True, drops=False)).drop_edges, {})
        g = game()
        c, ses, kb, recs = run_phys(g, 120, SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))
        self.assertFalse([r for r in recs if "drop leg" in (r["reason"] or "")])


class TestDropClosedLoop(unittest.TestCase):
    def test_fsoe_cycle_rope_drop_ground_jumps_all_verified(self):
        g = game()
        c, ses, kb, recs = run_phys(g, 300, CFG)
        t = transitions(recs)
        self.assertTrue(all(v for _, v, _ in t), t)                                # never counted unverified
        drops = [x for x, _, why in t if why.startswith("drop done")]
        self.assertIn((14, 0), drops); self.assertGreaterEqual(len(drops), 2)
        self.assertIn((14, 8), [x for x, _, why in t if why.startswith("climb done")])   # ropes still used
        self.assertEqual({r["game_platform"] for r in recs if r["game_platform"] is not None}, {0, 8, 9, 13, 14})
        self.assertEqual(g.violations, []); self.assertIsNone(ses.stopped if ses.stopped != "test end" else None)
        self.assertLess(sum(r["state"] == "PAUSED" for r in recs), 0.05 * len(recs))
        self.assertEqual([x for x in g.landings if x[3] is None], [])                # never out of the map

    def test_without_drops_the_bot_stays_in_the_rope_region(self):
        g = game()
        c, ses, kb, recs = run_phys(g, 120, SmartPatrolConfig(enabled=True, movement_only=True, drops=False))
        self.assertEqual({r["game_platform"] for r in recs if r["game_platform"] is not None}, {8, 14})

    def test_a_down_jump_the_game_ignores_is_held_back_after_two_failures_and_nothing_counts(self):
        g = game(drop_through=False)
        c, ses, kb, recs = run_phys(g, 240, CFG)
        t = transitions(recs)
        self.assertTrue(all(v for _, v, _ in t), t)
        self.assertFalse([x for x in g.landings if x[1] == "drop"])                  # the game never dropped
        tried = [r for r in recs if "drop-through 14 -> 0" in (r["reason"] or "")]
        self.assertTrue(not tried or any(k[0] == 14 and k[1] == 0 for k in c.jump_until),   # M4.1: held back (a
                        [r["reason"] for r in tried][-3:])                                    # hold, not a session block)
        self.assertIn((14, 0), [x for x, _, why in t if why.startswith("drop done")])  # the walk-off took over
        self.assertEqual(g.violations, [])

    def test_a_wall_at_the_end_records_a_physical_edge_and_is_not_walked_off_again(self):
        c0 = ctl()
        off = next(e for e in c0.drop_edges[14] if e.kind == "off")
        g = game(drop_through=False, walls={(14, off.direction): off.x - (0.5 if off.direction == "right" else -0.5)})
        c, ses, kb, recs = run_phys(g, 200, CFG)
        self.assertFalse([x for x in g.landings if x[1] == "off" and x[2] == 14 and x[3] == off.to])   # blocked end
        self.assertIn((14, off.direction), c.edges)
        tries = [r for r in recs if (r["reason"] or "").startswith("walk-off leg: walking off")]
        self.assertTrue(tries)
        self.assertTrue(all(v for _, v, _ in transitions(recs)))

    def test_no_drop_leg_on_an_untrusted_height(self):
        g = game()
        orig = Controller._start_drop

        def gated(self, *a, **k):
            self.height_trusted = False
            return orig(self, *a, **k)
        Controller._start_drop = gated
        try:
            c, ses, kb, recs = run_phys(g, 120, CFG)
        finally:
            Controller._start_drop = orig
        self.assertFalse([r for r in recs if "drop leg" in (r["reason"] or "")])

    def test_a_walk_off_is_not_planned_faster_than_its_landing_range_covers(self):
        c = ctl()
        c.height_trusted = True; c.walk_speed_steady = JM.OFF_SPEED + 1.0
        c.drop_seen = {14}
        c.drop_edges = c.drop_edges_base = {14: [e for e in c.drop_edges[14] if e.kind == "off"]}   # (N1: both sets)
        from types import SimpleNamespace
        loc = SimpleNamespace(x=80.0)
        c.nav.has_unvisited = lambda p: False
        self.assertIsNone(c._start_drop(14, loc, None, 0.0))
        c.walk_speed_steady = 8.0
        self.assertIsNotNone(c._start_drop(14, loc, None, 0.0))


class TestExitDrops(unittest.TestCase):
    """dead-end exits (2026-12-03, live Monkey Swamp I: the warp arrival platform 7 has drops in the geometry but none
    was kept - nothing leads back to it - so a session starting there never left it, EXP +0)."""
    MS1 = "107000401"

    @staticmethod
    def mctl(mid, **kw):
        return Controller(GG.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"]), FarmConfig(),
                          SmartPatrolConfig(**{"enabled": True, "movement_only": True, **kw}))

    def test_only_dead_end_groups_get_exits_and_every_exit_reaches_the_main_network(self):
        for mid in GC.Catalog(GC.ROOT).maps:
            on, off = self.mctl(mid), self.mctl(mid, exit_drops=False)
            self.assertEqual(off.exit_drops, {}, mid)
            same = lambda d: {(p, e.to, e.kind) for p, es in d.items() for e in es}          # noqa: E731
            self.assertEqual(same(on.drop_edges_base), same(off.drop_edges_base), mid)    # today's sets unchanged
            self.assertEqual(same(on.drop_edges), same(off.drop_edges), mid)
            raw = JM.drop_edges(on.world, on.jump_px - JM.MARGIN)
            P = list(on.world.spans)
            g = {p: [q for q, _, _ in on.nav._edges(p)] for p in P}                      # the drop filter's graph
            ex = {p: list(g[p]) for p in P}                                              # today's executable graph
            for p, es in on.jump_edges.items():
                if p not in on.rope_platforms:
                    g[p] += [e.to for e in es]; ex[p] += [e.to for e in es]
            for p, es in raw.items():
                g[p] += [e.to for e in es]
            for p, es in on.drop_edges_base.items():
                ex[p] += [e.to for e in es]
            comp = JM.scc(P, g)
            sizes = {}
            for p in P:
                sizes[comp[p]] = sizes.get(comp[p], 0) + 1
            main = {p for p in P if sizes[comp[p]] == max(sizes.values())}
            for p, es in on.exit_drops.items():
                grp = {q for q in P if comp[q] == comp[p]}
                self.assertFalse([u for u in P if u not in grp for v in g[u] if v in grp], (mid, p))   # nothing in
                self.assertFalse([v for u in grp for v in ex[u] if v not in grp], (mid, p))           # no way out
                for e in es:
                    self.assertIn(e, raw.get(p, []), (mid, p))                                       # real drops
                    self.assertNotIn(e.to, grp, (mid, p))
                    self.assertIn(e.to, main, (mid, p, e.to))                    # lands IN the main network (review)

    def test_ms1_arrival_platform_has_a_way_out_and_the_patrol_takes_it(self):
        from types import SimpleNamespace
        for kw in ({}, {"jump_grab": True, "stand_jump_grab": True}):
            c = self.mctl(self.MS1, **kw)
            self.assertIn(7, c.exit_drops, kw)
            c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = 7, True, 8.0, 8.0
            c.nav.has_unvisited = lambda q: False
            e = c.exit_drops[7][0]
            it = c._start_drop(7, SimpleNamespace(x=e.x), None, 1.0)
            self.assertIsNotNone(it, kw); self.assertIn("drop leg: platform 7 ->", it.reason)
            off = self.mctl(self.MS1, exit_drops=False, **kw)
            off.platform, off.height_trusted, off.walk_speed_steady = 7, True, 8.0
            off.nav.has_unvisited = lambda q: False
            self.assertIsNone(off._start_drop(7, SimpleNamespace(x=e.x), None, 1.0))       # today's trap


    def test_exits_are_offered_beside_internal_drops_and_despite_the_coverage_round(self):
        from types import SimpleNamespace
        c = self.mctl(self.MS1)
        c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = 7, True, 8.0, 8.0
        c.nav.has_unvisited = lambda q: False
        exits = c.exit_drops[7]
        c.drop_seen = {e.to for e in exits}                          # every exit target already seen this round
        internal = JM.JumpEdge(7, 7, "drop", exits[0].x, None, 0.0, 0.0, lo=exits[0].lo, hi=exits[0].hi, drop=3.0)
        c.drop_edges_base = {**c.drop_edges_base, 7: [internal]}       # (review: an internal kept drop in the group)
        c.drop_seen.add(7)
        it = c._start_drop(7, SimpleNamespace(x=exits[0].x), None, 1.0)
        self.assertIsNotNone(it); self.assertIn(f"drop leg: platform 7 -> {exits[0].to}", it.reason)


if __name__ == "__main__":
    unittest.main()
