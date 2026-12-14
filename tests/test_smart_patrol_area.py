"""Restricted Patrol Area at run time (0.1.7; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
RESTRICTED_PATROL_AREA_RUNTIME_DESIGN.md, owner decisions OD-1..OD-10 of 2026-12-14). Covers:
  - area.py: the allowed platforms (the editor's platforms_in), the clip and its widening (OD-8), the way back;
  - the controller hooks: OFF = no policy (and strict validation / no recovery never get one); the planner span; the
    rope round's targets; T1 escapes and T2 landings (OD-7); goals limited to the area (OD-5);
  - outside the area (OD-1, OD-2, OD-4): the way back first, transit of a goal route, "no known way back", and the
    functional stop after area.OUTSIDE_MAX_S;
  - closed loop (SIMULATED: the FSoE physics harness of test_smart_patrol_jumps in the combat product configuration of
    test_m5_progress, no monster): ON(whole map) == OFF tick for tick; leaving the area and the way back; a single
    platform; a narrow clip; transit; no way back -> the functional stop.
Geometry: The Forest South of Ellinia (100040000) - only as test data; the code has no map id."""
import sys
import unittest
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m5_progress as M  # noqa: E402
import test_smart_patrol_jumps as J  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot import patrol_area as PA  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.observation import MonsterObs  # noqa: E402
from msbot.smart_patrol import area as AREA  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import map_data  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol import sightings as SG  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.world import World  # noqa: E402

FSOE = "100040000"
CAT = GC.Catalog(GC.ROOT)
GEO = PA.geometry_for(CAT, FSOE)


def pick(p):
    """the editor's click-a-platform rectangle: exactly platform p."""
    r = PA.area_for_platform(GEO, p)
    assert {h.id for h in PA.platforms_in(r, GEO)} == {p}, (p, PA.platforms_in(r, GEO))
    return tuple(r)


# ONE rectangle each (the editor's), with the platforms that count in it (checked in TestPolicy)
RECTS = {"8+14": ((47.0, 120.0, 91.3, 151.0), {8, 14}),          # both partly (a rope links them)
         "9+13": ((49.2, 150.0, 65.7, 155.5), {9, 13}),
         "13+14": ((57.9, 140.0, 96.9, 153.4), {13, 14}),
         "24+26": ((106.0, 140.0, 166.0, 153.0), {24, 26}),
         "0+13": ((58.0, 150.5, 104.0, 157.0), {0, 13}),          # the ground partly (63.7-104), 13 partly; 9 outside
         "ground": ((80.0, 152.8, 120.0, 158.0), {0})}            # the ground between x 80 and 120


def ctl(area=None, **kw):
    return Controller(J.GEO, FarmConfig(), SmartPatrolConfig(**{"enabled": True, "movement_only": False,
                                                                "patrol_area": area, **kw}))


def ready(c, p, now=0.0):
    c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = p, True, 8.0, 8.0
    c._progress_t, c._idle_since = now, (p, now)
    c.snap, c.mode = SimpleNamespace(identity=P.RECOGNIZED), "FARM"
    return c


def combat(area=None, **kw):
    return replace(M.COMBAT, patrol_area=area, **kw)


def rows(recs):
    return [(r["state"], r["action"], r["reason"], r["platform"]) for r in recs]


class TestPolicy(unittest.TestCase):
    def test_the_whole_map_allows_every_platform_and_leaves_every_span(self):
        w = World(J.GEO)
        a = AREA.AreaPolicy(w, AREA.WHOLE_MAP)
        self.assertEqual(a.allowed_set, frozenset(w.spans))
        for p, sp in w.spans.items():
            for lo, hi in sp:
                for margin in (0.0, 3.0, 4.5, 40.0):              # even a tiny platform with a huge margin
                    self.assertEqual(a.span(p, lo, hi, margin), (lo, hi))

    def test_allowed_is_what_the_editor_highlights(self):
        for r, ids in [(pick(13), {13})] + list(RECTS.values()):
            a = AREA.AreaPolicy(World(J.GEO), r)
            self.assertEqual(a.allowed_set, ids)
            self.assertEqual(a.allowed_set, {h.id for h in PA.validate(PA.PatrolArea(FSOE, *r, GEO.pin), GEO).platforms})

    def test_a_partial_platform_is_clipped_and_a_narrow_clip_widened(self):
        w = World(J.GEO)
        a = AREA.AreaPolicy(w, RECTS["ground"][0])
        lo, hi = w.spans[0][0]
        self.assertEqual(a.span(0, lo, hi, 3.0), (80.0, 120.0))
        self.assertEqual(a.span(0, 90.0, hi, 3.0), (90.0, 120.0))   # a physical edge inside the clip narrows it
        n = AREA.AreaPolicy(w, (100.0, 152.8, 104.0, 158.0))         # 4 px: widened to 2 x 3 + 1 = 7 px, centred
        s = n.span(0, lo, hi, 3.0)
        self.assertAlmostEqual(s[1] - s[0], 7.0); self.assertAlmostEqual((s[0] + s[1]) / 2, 102.0)
        self.assertAlmostEqual(n.span(0, lo, hi, 0.0)[1] - n.span(0, lo, hi, 0.0)[0], 4.0)   # never narrowed
        e = AREA.AreaPolicy(w, (lo, 150.0, lo + 4.0, 165.0))         # at the platform's end: shifted inside it
        self.assertEqual(e.span(0, lo, hi, 3.0), (lo, lo + 7.0))
        self.assertEqual(n.span(9, *w.spans[9][0], 3.0), w.spans[9][0])   # not allowed: unchanged

    def test_no_platform_inside_is_an_error_never_the_whole_map(self):
        with self.assertRaises(ValueError):
            AREA.AreaPolicy(World(J.GEO), (180.0, 1.0, 200.0, 3.0))   # sky
        with self.assertRaises(ValueError):
            AREA.AreaPolicy(World(J.GEO), (1.0, 2.0, "x", 4.0))

    def test_the_way_back(self):
        a = AREA.AreaPolicy(World(J.GEO), RECTS["24+26"][0]); a.allowed_set = frozenset({13, 26})   # (a pure search)
        fwd = {0: [(9, "jump", "e09"), (24, "jump", "e024")], 9: [(13, "jump", "e913")], 24: [(26, "jump", "e2426")]}
        r = a.plan_return(0, fwd)
        self.assertEqual((r["goal"], r["first"], r["transitions"]), (13, (9, "jump", "e09"), 2))   # tie: lowest id
        self.assertEqual(a.plan_return(0, fwd, prefer=26)["first"], (24, "jump", "e024"))      # a goal in progress
        self.assertEqual(a.plan_return(0, fwd, prefer=14)["goal"], 13)                          # (unreachable: nearest)
        r = a.plan_return(0, fwd, feasible=lambda kind, e: e != "e09")                          # first transition only
        self.assertEqual(r["goal"], 26)
        self.assertIsNone(a.plan_return(0, fwd, feasible=lambda kind, e: False))
        self.assertIsNone(a.plan_return(5, fwd))

    def test_the_editor_and_the_run_number_the_platforms_alike_on_every_catalog_map(self):
        """R7: the ids the editor saves the area on (patrol_area.geometry_for) are the run's (map_data.load, the file
        assembly.build gives the controller): the same walkable spans per platform id on all catalog maps."""
        n = 0
        for mid in CAT.maps:
            g = PA.geometry_for(CAT, mid)
            if g is None:
                continue
            j, _, _ = map_data.load(CAT, mid, FarmConfig())
            self.assertEqual({p: tuple(s) for p, s in World(j).spans.items()}, dict(g.spans), mid)
            n += 1
        self.assertGreater(n, 250)


class TestSwitch(unittest.TestCase):
    def test_off_by_default_and_never_in_strict_validation_or_without_recovery(self):
        self.assertIsNone(SmartPatrolConfig().patrol_area)
        self.assertIsNone(ctl().area)
        self.assertIsNone(ctl().nav.targets)
        self.assertIsNone(ctl(pick(13), validate_transitions=True).area)
        self.assertIsNone(ctl(pick(13), recovery=False).area)
        c = ctl(pick(13))
        self.assertEqual((c.area.allowed_set, c.nav.targets), ({13}, {13}))

    def test_the_qa_helper_turns_the_whole_map_on_for_every_controller(self):
        import patrol_area_whole as WM
        WM.install(); self.addCleanup(WM.uninstall)
        WM.install()                                              # idempotent
        c = Controller(J.GEO, FarmConfig(), SmartPatrolConfig(enabled=True))
        self.assertEqual((c.cfg.patrol_area, c.area.allowed_set), (AREA.WHOLE_MAP, frozenset(World(J.GEO).spans)))
        self.assertEqual(ctl(pick(13)).area.allowed_set, {13})    # an explicit area is kept
        self.assertIsNone(ctl(validate_transitions=True).area)    # strict validation: never
        WM.uninstall()
        self.assertIsNone(ctl().area)

    def test_the_transition_sets_stay_the_whole_maps(self):
        off, on = ctl(), ctl(pick(13))
        for k in ("jump_edges", "rope_platforms", "rope_jumps", "drop_edges", "drop_edges_base", "exit_drops",
                  "n1_home", "sole_links"):
            self.assertEqual(getattr(off, k), getattr(on, k), k)


class TestHooks(unittest.TestCase):
    def test_the_planner_span_is_clipped_on_an_allowed_platform_only(self):
        w = World(J.GEO)
        c = ready(ctl(RECTS["ground"][0]), 0)
        cfg = c._planner_cfg(0, 100.0, (1, -53))
        self.assertEqual((cfg.left_bound, cfg.right_bound), (81.0, 121.0))
        self.assertEqual(c._span(0, 100.0), w.spans[0][0])                 # take-offs, drops, alignment: unclipped
        cfg = c._planner_cfg(14, 80.0, (1, -53))
        self.assertEqual((cfg.left_bound, cfg.right_bound), (w.spans[14][0][0] + 1, w.spans[14][0][1] + 1))
        off = ready(ctl(), 0)
        self.assertEqual(off._planner_cfg(0, 100.0, (1, -53)), ctl(AREA.WHOLE_MAP)._planner_cfg(0, 100.0, (1, -53)))

    def test_the_rope_round_targets_the_area_and_crosses_other_platforms(self):
        c = ctl(RECTS["8+14"][0])                                 # 14 -> 8 by rope
        self.assertEqual(c.nav.region_platforms(14), [8, 14])
        leg = c.nav.next_leg(14, 0.0)
        self.assertEqual((leg.start, leg.to), (14, 8))
        one = ctl(pick(14))                                       # a single rope platform: no rope leg, nothing new
        self.assertIsNone(one.nav.next_leg(14, 0.0)); self.assertFalse(one.nav.has_unvisited(14))

    def test_a_single_rope_less_platform_is_never_left_by_a_t1_escape(self):
        c = ready(ctl(pick(13)), 13)                              # OD-7: 13 -> 14 is today's escape
        self.assertIsNotNone(ready(ctl(), 13)._start_jump(13, SimpleNamespace(x=60.0), 0.0))
        self.assertIsNone(c._start_jump(13, SimpleNamespace(x=60.0), 0.0))
        two = ready(ctl(RECTS["13+14"][0]), 13)                   # the escape's target in the area: unchanged
        self.assertIsNotNone(two._start_jump(13, SimpleNamespace(x=60.0), 0.0))

    def test_t2_drops_land_in_the_area_only(self):
        loc = SimpleNamespace(x=140.0)                           # 26: drop-through to the ground, walk-off to 24
        off = ready(ctl(), 26)
        self.assertIn("drop leg: platform 26 -> 0 (drop-through", off._start_drop(26, loc, None, 0.0).reason)
        two = ready(ctl(RECTS["24+26"][0]), 26)                   # the ground is outside: the walk-off to 24 only
        self.assertIn("drop leg: platform 26 -> 24 (walk-off", two._start_drop(26, loc, None, 0.0).reason)
        one = ready(ctl(pick(26)), 26)
        self.assertIsNone(one._start_drop(26, loc, None, 0.0))
        self.assertEqual(one.drop_seen, {26})                    # nothing unseen in the area: a new round, no drop

    def test_goals_target_the_area_only(self):
        c = ready(ctl(RECTS["24+26"][0]), 24)
        c.sightings.live = lambda now: {0: 9, 26: 2}             # the ground is busier but outside: no goal there
        with mock.patch.object(c, "_goal_feasible", return_value=True):
            it = c._goal_step(24, SimpleNamespace(x=110.0), None, 10.0, None)
        self.assertIn("monster goal: platform 26", it.reason)
        c = ready(ctl(pick(13)), 13)
        c.sightings.live = lambda now: {24: 9}
        self.assertIsNone(c._goal_step(13, SimpleNamespace(x=60.0), None, 10.0, None))
        c._progress_t = 0.0; c._idle_since = (13, 0.0)           # M5: stalled, but no other platform in the area
        self.assertIsNone(c._goal_step(13, SimpleNamespace(x=60.0), None, SG.STALL_S + 5.0, None))
        self.assertIsNone(c.goal)


@dataclass(frozen=True)
class Obs:
    marker: tuple
    t: float
    player: object = None
    monster_bars: tuple = ()


def farm(c, p, now, x, monsters=()):
    """ONE patrol tick through Controller._farm with the planner's own decision on a stub observation."""
    obs = Obs((x + 1.0, 100.0), now)
    loc = SimpleNamespace(x=x, offset=(1, -53), status="PLATFORM", platform=p)
    with mock.patch.multiple(c, _on_platform=lambda o, l, m, s: m, _obs_for_planner=lambda o, m, n: m,
                             _funnel=lambda *a: None, _travel=lambda *a: Intent("TRAVEL", "right", "to rope", c.platform)), \
            mock.patch.object(c.planner, "decide",
                              side_effect=lambda po, now, facing=None: Decision(State.ATTACK, "attack", action="attack")
                              if getattr(po, "monsters", ()) else Decision(State.SEARCH, "searching", action="right")):
        return c._farm(obs, loc, SimpleNamespace(monsters=monsters), now)


class TestOutside(unittest.TestCase):
    def test_the_way_back_comes_first_and_ends_inside(self):
        c = ready(ctl(pick(13)), 0)
        it = farm(c, 0, 5.0, 40.0, monsters=("a monster",))       # OD-1: no fight outside
        self.assertEqual(it.state, "JUMP")
        self.assertIn("outside the patrol area - returning to platform 13 (2 transitions, 0 s outside) - jump leg: "
                      "platform 0 -> 9", it.reason)
        self.assertEqual(c.goal, (13, 5.0, "return")); self.assertEqual(c._outside_t, 5.0)
        c.mode = "FARM"; c.platform = 9                           # (the leg verified) - the next transition at once
        it = farm(c, 9, 9.0, 53.0)
        self.assertIn("returning to platform 13 (1 transitions, 4 s outside) - jump leg: platform 9 -> 13", it.reason)
        c.mode = "FARM"; c.platform = 13
        it = farm(c, 13, 12.0, 60.0)                               # inside: farmed normally, the route over
        self.assertEqual((it.state, c.goal, c._outside_t), ("SEARCH", None, None))

    def test_a_goal_route_crosses_outside_platforms_to_its_target(self):
        c = ready(ctl(RECTS["0+13"][0]), 9)                       # OD-2: transit
        c.goal = (13, 1.0, "progress")
        it = farm(c, 9, 5.0, 53.0)
        self.assertIn("outside the patrol area - in transit to platform 13 (1 transitions", it.reason)
        self.assertEqual(c.goal, (13, 1.0, "progress"))

    def test_no_known_way_back_walks_without_farming_then_the_functional_stop(self):
        c = ready(ctl(pick(26)), 13)                              # 13 reaches 26 only through the ground: drops held
        c.jump_blocked |= {c._ekey(e) for es in c.drop_edges.values() for e in es}
        c.jump_blocked |= {c._ekey(e) for es in c.jump_edges.values() for e in es}
        it = farm(c, 13, 10.0, 60.0, monsters=("a monster",))
        self.assertEqual((it.state, it.action), ("SEARCH", "right"))   # a walk, never an attack
        self.assertEqual(it.reason, "outside the patrol area - no known way back: searching")
        self.assertIsNone(c.goal)
        it = farm(c, 13, 10.0 + AREA.OUTSIDE_MAX_S - 0.1, 61.0)    # (it walked: no physical edge here)
        self.assertEqual(it.state, "SEARCH")
        it = farm(c, 13, 10.0 + AREA.OUTSIDE_MAX_S, 62.0)
        self.assertEqual(it.state, "LATCHED")
        self.assertEqual(it.reason, "outside the patrol area for 120 s without getting back (limit 120 s, PROVISIONAL) "
                                    "- functional stop, not a safety stop: platform 13")
        self.assertEqual(AREA.OUTSIDE_MAX_S, 120.0)

    def test_the_timer_restarts_inside(self):
        c = ready(ctl(pick(13)), 0)
        farm(c, 0, 0.0, 40.0)
        c.mode, c.platform = "FARM", 13
        farm(c, 13, 100.0, 60.0)
        self.assertIsNone(c._outside_t)
        c.mode, c.platform = "FARM", 0
        it = farm(c, 0, 150.0, 40.0)
        self.assertNotEqual(it.state, "LATCHED"); self.assertEqual(c._outside_t, 150.0)

    def test_a_pending_jump_attack_lands_first(self):
        c = ready(ctl(pick(13)), 0)
        with mock.patch.object(c, "_airborne", return_value=True):
            it = farm(c, 0, 5.0, 40.0)
        self.assertEqual(it.reason, "outside the patrol area - landing first: searching")


def first(recs, text):
    return next((r for r in recs if text in (r.get("reason") or "")), None)


class TestClosedLoop(unittest.TestCase):
    """SIMULATED (the jumps harness's FSoE physics, combat product configuration, no monster)."""

    def test_the_whole_map_is_today_tick_for_tick(self):
        for body in (lambda: J.Body(0, 40.0, unlandable={13}), lambda: J.Body(14, 80.0)):
            _, off = M.run_combat(body(), 150.0)
            _, on = M.run_combat(body(), 150.0, cfg=combat(AREA.WHOLE_MAP))
            self.assertEqual(rows(on), rows(off))

    def test_leaving_the_area_then_staying_on_its_single_platform(self):
        """start on the ground outside an area of ONE rope-less platform (13): the way back by verified jumps 0 -> 9 ->
        13, then 13 is never left (no T1 escape, drop, goal or progress route)."""
        c, recs = M.run_combat(J.Body(0, 40.0), 240.0, cfg=combat(pick(13)))
        ch = J.changes(recs)
        self.assertEqual([tuple(x) for x, _ in ch], [(0, 9), (9, 13)], ch)
        self.assertTrue(all(v for _, v in ch))
        t = next(r["t"] for r in recs if r["level_change"] and tuple(r["level_change"]) == (9, 13))
        self.assertEqual({r["body"] for r in recs if r["t"] > t}, {13})
        self.assertTrue(first(recs, "outside the patrol area - returning to platform 13"))
        self.assertFalse([r for r in recs if r["state"] in ("LATCHED", "ATTACK")])
        self.assertTrue(recs[-1]["t"] - t > 120.0)                # long enough for M5 to have tried

    def test_a_narrow_clip_stays_put(self):
        """an area 4 px wide on the long ground (OD-8, widened to 2 x 3 + 1 = 7 px): the bot walks into it and patrols
        there - no leg, no level change, never beyond the widened clip. Measured in this mock, not asserted: the two
        turn points are one marker pixel apart, so this clip turns on almost every walk tick (398 turns in 399 walk
        ticks over 40 s; a 9-px clip 80; today's 7.8-px platform 13 100) - reported with the PROVISIONAL value,
        unchanged here."""
        w = World(J.GEO)
        c, recs = M.run_combat(J.Body(0, 80.0), 90.0, cfg=combat((100.0, 152.8, 104.0, 158.0)))
        self.assertFalse(J.changes(recs))
        self.assertFalse([r for r in recs if r["state"] in ("JUMP", "TRAVEL", "CLIMB", "LATCHED")])
        late = [r for r in recs if r["t"] > 30.0]
        xs = [r["marker"][0] - J.OFF[0] for r in late]
        lo, hi = c.area.span(0, *w.spans[0][0], c._turn_margin())
        self.assertGreaterEqual(min(xs), lo - 2.0); self.assertLessEqual(max(xs), hi + 2.0)
        acts = [r["action"] for r in late if r["action"] in ("left", "right")]
        self.assertEqual(set(acts), {"left", "right"})             # it patrols, both ways

    def test_transit_through_an_outside_platform(self):
        """an area of the ground and 13 (9 between them is outside): M5's progress route 0 -> 13 crosses 9 without
        farming it (OD-2)."""
        c, recs = M.run_combat(J.Body(0, 80.0), 200.0, cfg=combat(RECTS["0+13"][0]))
        self.assertTrue(first(recs, "outside the patrol area - in transit to platform 13"))
        ch = [tuple(x) for x, v in J.changes(recs) if v]
        self.assertIn((9, 13), ch)
        on9 = [r for r in recs if r["platform"] == 9 and r["state"] == "SEARCH"]
        self.assertFalse(on9, [r["reason"] for r in on9[:3]])

    def test_no_way_back_ends_with_the_functional_stop(self):
        """9 cannot be landed on, so the way back to 13 fails and is held back: the bot walks the ground, re-plans, and
        ends area.OUTSIDE_MAX_S after its first tick outside - a functional stop, never a safety stop."""
        c, recs = M.run_combat(J.Body(0, 40.0, unlandable={9}), 300.0, cfg=combat(pick(13)))
        last = recs[-1]
        self.assertEqual(last["state"], "LATCHED", last["reason"])
        self.assertIn("functional stop, not a safety stop", last["reason"])
        t0 = first(recs, "outside the patrol area")["t"]
        self.assertAlmostEqual(last["t"] - t0, AREA.OUTSIDE_MAX_S, delta=0.25)
        self.assertTrue(first(recs, "outside the patrol area - no known way back"))
        self.assertFalse([r for r in recs if r["state"] == "ATTACK" or "recovery exhausted" in (r["reason"] or "")])


if __name__ == "__main__":
    unittest.main()
