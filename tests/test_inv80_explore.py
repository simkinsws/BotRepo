"""INV-80 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/INV80_DESIGN.md, sections 2.1-2.4): look where you cannot see.
SmartPatrolConfig.explore_unseen, OFF by default, only where monster goals are on. Covers:
  - sightings.in_view: what one picture shows (picture size, the character's screen / map position, the map scale; the
    picture's top margin and the bottom HUD; a camera clamped at a map edge needs nothing extra);
  - the memory: last time in view per platform; nothing is 'unseen' before the first picture;
  - the switch: OFF by default and wherever monster goals are off; OFF never fills the view memory;
  - the exploration goal: before monster goals, at most once per EXPLORE_GAP_S, toward the platform out of view longest
    (>= UNSEEN_S), with the goal guards; it ends once the platform was in view after the trip began, or after
    EXPLORE_TRIP_MAX_S; cycle 2 R1: a fight on the way pauses it until the platform is idle again (a progress route
    still ends on a fight); R2: two trips that ended without seeing a platform suppress it for EXPLORE_OFF_S;
  - the progress goal's target: the platform out of view longest (OFF: the nearest);
  - D-INV80-1: the goal decision note, in the session row of its tick only.
Geometry: Henesys Hunting Ground II (the recorded INV-80 case) - only as test data; the code has no map id."""
import sys
import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_smart_patrol_app_run_input as RI  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import InputEngine  # noqa: E402
from msbot.farm.planner import Decision, State  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.smart_patrol import profile as PROFILE  # noqa: E402
from msbot.observation import MonsterObs  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol import sightings as SG  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402

HHG2 = "104040001"
LOC = SimpleNamespace(x=60.0)


def ctl(**kw):
    e = GC.Catalog(GC.ROOT).maps[HHG2]
    return Controller(GG.load(GC.ROOT / e["json"]), FarmConfig(),
                      SmartPatrolConfig(**{"enabled": True, "movement_only": False, "jump_grab": True,
                                           "stand_jump_grab": True, "explore_unseen": True, **kw}))


def ready(c, p, progress_t=0.0):
    c.platform, c.height_trusted, c.walk_speed_steady, c.walk_speed = p, True, 8.0, 8.0
    c._progress_t, c._idle_since = progress_t, (p, 0.0)
    return c


def travel(c):
    """a rope leg's first tick (the walk to the rope reads a full observation - not this test's subject)."""
    return mock.patch.object(c, "_travel", return_value=Intent("TRAVEL", "right", "to rope", c.platform))


def view(c, p, x, px=400.0, py=370.0, w=800, h=600):
    return set(SG.in_view(c.world, x, c.world.surface_y(p, x), px, py, w, h, c.farm_cfg.screen_px_per_minimap_px))


class TestInView(unittest.TestCase):
    def test_looking_up_works_looking_down_does_not(self):
        c = ctl()
        v14 = view(c, 14, 60.0)
        self.assertIn(14, v14); self.assertIn(16, v14)                # 16 lies 240 px above 14
        self.assertNotIn(12, v14)                                     # 12 lies 240 px below: under the picture
        v12 = view(c, 12, 60.0)
        self.assertIn(12, v12); self.assertIn(14, v12)                # from 12, 14 is in view

    def test_the_bottom_hud_and_the_top_margin(self):
        c = ctl()
        self.assertNotIn(13, view(c, 14, 33.0))                       # 13's floor at y ~544 of 600: behind the HUD
        self.assertIn(13, view(c, 14, 33.0, py=300.0))                # the character higher on screen: 13 in view
        self.assertIn(16, view(c, 14, 60.0))                          # 16 at y ~130
        self.assertNotIn(16, view(c, 14, 60.0, py=280.0))             # ... at y ~40: a monster there would be cut off

    def test_the_picture_is_placed_by_the_characters_own_screen_position(self):
        c = ctl()                                                     # a camera clamped at a map edge: the character
        self.assertIn(17, view(c, 14, 40.0, px=100.0))                # is not centred - the picture reaches farther
        self.assertNotIn(17, view(c, 14, 40.0, px=700.0))             # to one side; nothing map-specific
        self.assertEqual(view(c, 14, 60.0, w=0, h=0), set())          # no picture size: nothing in view

    def test_a_part_long_enough_or_the_whole_span(self):
        w = SimpleNamespace(spans={1: [(74.0, 200.0)], 2: [(70.0, 200.0)], 3: [(68.0, 200.0)], 4: [(74.0, 75.0)]},
                            surface_y=lambda q, x: 10.0)
        got = set(SG.in_view(w, 50.0, 10.0, 400.0, 370.0, 800, 600, 16.0))   # x 25..75 in view; 100 px = 6.25 px
        self.assertEqual(got, {3, 4})                                 # 1 px / 5 px of a long one: not; 7 px: yes;
        #                                                               a 1 px ledge wholly in view: yes


class TestMemory(unittest.TestCase):
    def test_last_time_in_view_and_nothing_unseen_before_the_first_picture(self):
        m = SG.Memory()
        self.assertEqual(m.unseen([1, 2], 50.0), {})                  # no picture yet: nothing is known
        m.saw([1], 10.0)
        self.assertEqual(m.unseen([1, 2], 50.0), {1: 40.0, 2: 40.0})  # 2: never in view - since the first picture
        m.saw([2], 30.0); m.saw([1], 5.0)                             # an older picture never moves a time back
        self.assertEqual(m.unseen([1, 2], 50.0), {1: 40.0, 2: 20.0})


class TestSwitch(unittest.TestCase):
    def test_off_by_default_and_wherever_monster_goals_are_off(self):
        self.assertFalse(SmartPatrolConfig().explore_unseen)
        self.assertTrue(ctl()._explore_on())
        self.assertFalse(ctl(explore_unseen=False)._explore_on())
        for kw in (dict(validate_transitions=True), dict(movement_only=True), dict(recovery=False),
                   dict(monster_goals=False)):
            self.assertFalse(ctl(**kw)._explore_on(), kw)

    def test_off_never_fills_the_view_memory(self):
        for on in (False, True):
            c = ctl(explore_unseen=on); c.platform = 14
            x, y = 60.0, c.world.surface_y(14, 60.0)
            c._hist.append((10.0, 14, x, y, 400.0, 370.0))
            obs = SimpleNamespace(player=SimpleNamespace(x=400.0, feet_y=370.0), frame_size=(800, 600))
            c._sight(MonsterView("rb8", True, (), 10.0, 7), obs, SimpleNamespace(x=x), 10.2)
            self.assertEqual(16 in c.sightings.last_seen, on)
            self.assertEqual(c.sightings.view_t0, 10.0 if on else None)


def seen_on(c, q, x, t, n=2):
    for fid in range(n):
        c.sightings.add(q, t + 0.3 * fid, 100 + int(t) + fid, x)


def looked(c, t_old=10.0, t_new=150.0, old=(12,)):
    """every platform in view at t_new, those in `old` only at t_old (the first picture at 0)."""
    c.sightings.saw([], 0.0)
    c.sightings.saw(list(old), t_old)
    c.sightings.saw([q for q in c.world.spans if q not in old], t_new)


class TestExploreGoal(unittest.TestCase):
    def test_before_monster_goals_toward_the_platform_out_of_view_longest(self):
        c = ready(ctl(), 14); looked(c); seen_on(c, 16, 60.0, 190.0)
        with travel(c):
            it = c._goal_step(14, LOC, None, 200.0, None)
        self.assertIn("explore goal: platform 12 (out of view 190 s, 1 transitions)", it.reason)
        self.assertEqual(c.goal, (12, 200.0, "explore"))
        self.assertEqual(c._explore_t, 200.0)

    def test_switch_off_takes_the_monster_goal(self):
        c = ready(ctl(explore_unseen=False), 14); looked(c); seen_on(c, 16, 60.0, 190.0)
        with travel(c):
            it = c._goal_step(14, LOC, None, 200.0, None)
        self.assertIn("monster goal: platform 16", it.reason)
        self.assertEqual(c.goal, (16, 200.0))

    def test_at_most_once_per_gap_then_monster_goals(self):
        c = ready(ctl(), 14); looked(c)
        with travel(c):
            c._goal_step(14, LOC, None, 200.0, None)
            c.goal = None; c._idle_since = (14, 0.0)                  # the trip failed (tick() clears it)
            now = 200.0 + SG.EXPLORE_GAP_S - 1
            seen_on(c, 16, 60.0, now - 5.0)
            self.assertIn("monster goal: platform 16", c._goal_step(14, LOC, None, now, None).reason)
            c.goal = None
            self.assertIn("explore goal: platform 12", c._goal_step(14, LOC, None, now + 1, None).reason)

    def test_nothing_out_of_view_long_enough_and_no_picture_yet(self):
        c = ready(ctl(), 14); looked(c, t_old=200.0 - SG.UNSEEN_S + 1); seen_on(c, 16, 60.0, 190.0)
        with travel(c):
            self.assertIn("monster goal: platform 16", c._goal_step(14, LOC, None, 200.0, None).reason)   # 12: 119 s
        c = ready(ctl(), 14); seen_on(c, 16, 60.0, 190.0)                # no picture yet: nothing counts as unseen
        with travel(c):
            self.assertIn("monster goal: platform 16", c._goal_step(14, LOC, None, 200.0, None).reason)

    def test_the_trip_ends_once_the_platform_was_in_view_or_after_its_maximum(self):
        c = ready(ctl(), 14); looked(c)
        with travel(c):
            c._goal_step(14, LOC, None, 200.0, None)
            c.sightings.saw([12], 199.0)                              # a picture from before the trip: still going
            self.assertIsNotNone(c._goal_step(14, LOC, None, 201.0, None))
            self.assertEqual(c.goal[0], 12)
            c.sightings.saw([12], 201.5)                              # in view since the trip began: done
            self.assertIsNone(c._goal_step(14, LOC, None, 202.0, None))
            self.assertIsNone(c.goal)
            c = ready(ctl(), 14); looked(c)
        with travel(c):
            c._goal_step(14, LOC, None, 200.0, None)
            self.assertIsNotNone(c._goal_step(14, LOC, None, 200.0 + SG.EXPLORE_TRIP_MAX_S - 1, None))
            self.assertIsNone(c._goal_step(14, LOC, None, 200.0 + SG.EXPLORE_TRIP_MAX_S, None))   # R1: too long
            self.assertIsNone(c.goal)

    def test_a_fight_on_the_way_pauses_the_trip_until_the_platform_is_idle_again(self):
        c = ready(ctl(), 14); looked(c)
        with travel(c):
            c._goal_step(14, LOC, None, 200.0, None)                  # the trip's first leg starts
            c.last_attack_t = 210.0                                    # R1: fought here after it
            c._idle_since = (14, 211.0)                                # idle again since 211
            self.assertIsNone(c._goal_step(14, LOC, None, 213.0, None))   # 2 s idle: farm here normally ...
            self.assertEqual(c.goal, (12, 200.0, "explore"))          # ... the trip is kept
            it = c._goal_step(14, LOC, None, 214.0, None)             # idle LEAVE_AFTER_S: it resumes
            self.assertIn("explore goal: platform 12", it.reason)
            self.assertEqual(c._trip_go_t, 214.0)
            self.assertIsNotNone(c._goal_step(14, LOC, None, 214.5, None))   # (that fight no longer pauses it)

    def test_a_fight_still_ends_a_progress_route(self):
        c = ready(ctl(), 14); c.goal = (12, 200.0, "progress")
        c.last_attack_t = 210.0; c._idle_since = (14, 211.0)
        with travel(c):
            self.assertIsNone(c._goal_step(14, LOC, None, 220.0, None))
        self.assertIsNone(c.goal)

    def test_the_way_back_guard_still_decides(self):
        c = ready(ctl(jump_grab=False, stand_jump_grab=False), 14); looked(c)   # no rope up from 12: no way back
        with travel(c):
            it = c._goal_step(14, LOC, None, 200.0, None)
        self.assertTrue(it is None or "explore goal" not in it.reason, it and it.reason)
        self.assertNotEqual((c.goal or (None,))[0], 12)

    def test_a_failed_transition_ends_the_trip(self):
        c = ctl(); c.sightings.saw([], 0.0)                           # (review NIT-3: a real trip in force, so the
        c.goal = c._trip = (12, 1.0, "explore")                       # end is also booked for R2)
        with mock.patch.object(c, "_tick", return_value=Intent("WAIT", None, "x", 14, recovered="abandoned")):
            c.tick(None, None, None, 2.0)
        self.assertIsNone(c.goal); self.assertIsNone(c._trip)
        self.assertEqual(c.sightings.fails, {12: 1})


class TestExploreSuppression(unittest.TestCase):
    """R2: two exploration trips to a platform that ended without seeing it suppress it for exploration."""

    def test_memory(self):
        m = SG.Memory()
        m.explored(12, 10.0, False)
        self.assertFalse(m.explore_off(12, 11.0))
        m.explored(12, 20.0, True)                                   # seen: the count starts again
        m.explored(12, 30.0, False)
        self.assertFalse(m.explore_off(12, 31.0))
        m.explored(12, 40.0, False)                                  # the second trip in a row that did not see it
        self.assertTrue(m.explore_off(12, 40.0 + SG.EXPLORE_OFF_S - 1))
        self.assertFalse(m.explore_off(12, 40.0 + SG.EXPLORE_OFF_S))
        self.assertFalse(m.explore_off(13, 41.0))

    def end_trip(self, c, now, platform=14, seen_t=None):
        c.goal = c._trip = (12, now - 5.0, "explore"); c.platform = platform
        if seen_t is not None:
            c.sightings.saw([12], seen_t)
        with mock.patch.object(c, "_tick", return_value=Intent("WAIT", None, "x", platform, recovered="abandoned")):
            c.tick(None, None, None, now)
        self.assertIsNone(c.goal); self.assertIsNone(c._trip)

    def test_every_way_a_trip_ends_is_counted_and_two_misses_suppress_it(self):
        c = ctl(); c.sightings.saw([], 0.0)
        self.end_trip(c, 100.0)
        self.assertEqual(c.sightings.fails[12], 1)
        self.end_trip(c, 200.0, seen_t=197.0)                        # in view since that trip began: a success
        self.assertEqual(c.sightings.fails[12], 0)
        self.end_trip(c, 300.0, platform=12)                         # standing on it, but no picture since the trip
        self.assertEqual(c.sightings.fails[12], 1)                   # began showed it: a miss (review NIT-2: a
        self.end_trip(c, 400.0, platform=12, seen_t=397.0)           # position without a verified arrival is no
        #                                                              evidence; TestTripBooking); in view: a
        self.assertEqual(c.sightings.fails[12], 0)                   # success
        self.end_trip(c, 500.0, seen_t=490.0)                        # seen before the trip began: a miss
        self.end_trip(c, 600.0)
        self.assertTrue(c.sightings.explore_off(12, 601.0))
        ready(c, 14, progress_t=605.0); c._explore_t = -1e9         # suppressed: not an exploration goal now (the
        looked(c, t_old=10.0, t_new=600.0)                           # only platform out of view long enough; no
        with travel(c):                                              # progress stall: R2 is for exploration only)
            self.assertIsNone(c._goal_step(14, LOC, None, 610.0, None))
            self.assertIn("explore goal: platform 12",
                          c._goal_step(14, LOC, None, 600.0 + SG.EXPLORE_OFF_S, None).reason)   # ... until it expires

    def test_switch_off_records_nothing(self):
        c = ctl(explore_unseen=False); c.goal = (12, 1.0)
        with mock.patch.object(c, "_tick", return_value=Intent("WAIT", None, "x", 14, recovered="abandoned")):
            c.tick(None, None, None, 2.0)
        self.assertEqual((c.sightings.fails, c._trip), ({}, None))


class TestProgressTarget(unittest.TestCase):
    def test_out_of_view_longest_instead_of_the_nearest(self):
        res = {}
        for on in (False, True):
            c = ready(ctl(explore_unseen=on), 16)
            c._explore_t = 100.0                                      # (an exploration trip just ran)
            c._stood[16] = 99.0
            looked(c, t_old=5.0, t_new=95.0)
            with travel(c):
                c._goal_step(16, LOC, None, 100.0, None)
            res[on] = c.goal
        self.assertEqual(res[True][::2], (12, "progress"))            # 12: out of view longest
        self.assertEqual(res[False][2:], ("progress",))
        self.assertNotEqual(res[False][0], 12)                        # OFF: the nearest (one transition)


class TestGoalNote(unittest.TestCase):
    def test_the_decision_and_its_candidates_in_the_row_of_its_tick_only(self):
        c = ready(ctl(), 14); looked(c); seen_on(c, 16, 60.0, 190.0)
        with travel(c):
            c._goal_step(14, LOC, None, 200.0, None)
        t, note = c.goal_note
        self.assertEqual((t, note["kind"], note["to"]), (200.0, "explore", 12))
        self.assertEqual(note["top"], [[12, 190, 1]])                 # (platform, out-of-view s, transitions)
        self.assertEqual(note["since_progress"], 200)
        kb, es, clk, eng = T.rig(True)
        ses = SmartPatrolSession(c, eng, es, Path(tempfile.mkdtemp()), ExecConfig(), SessionLimits(), clock=clk)
        it = Intent("JUMP", None, "x", 14)
        ses.screen_measurement = None                                 # (tick() sets it before every row)
        self.assertEqual(ses._w(200.0, it, "-").get("goal_note"), note)
        self.assertNotIn("goal_note", ses._w(200.1, it, "-"))
        ses.stop("test end")

    def test_switch_off_rows_are_the_base_rows(self):
        """review MINOR-1: with the switch OFF a goal decision writes no note, so the session row has exactly the base
        fields (the same monster-goal decision with the switch ON adds the note)."""
        rows = {}
        for on in (False, True):
            c = ready(ctl(explore_unseen=on), 14); seen_on(c, 16, 60.0, 190.0)
            with travel(c):
                it = c._goal_step(14, LOC, None, 200.0, None)
            self.assertIn("monster goal: platform 16", it.reason)
            self.assertEqual(c.goal_note is None, not on)
            kb, es, clk, eng = T.rig(True)
            ses = SmartPatrolSession(c, eng, es, Path(tempfile.mkdtemp()), ExecConfig(), SessionLimits(), clock=clk)
            ses.screen_measurement = None
            rows[on] = ses._w(200.0, it, "-")
            ses.stop("test end")
        self.assertNotIn("goal_note", rows[False])
        self.assertEqual(rows[True].pop("goal_note")["kind"], "monster")
        self.assertEqual(set(rows[False]), set(rows[True]))           # otherwise the same fields


def farm(c, now, x=60.0):
    """ONE idle patrol tick through Controller._farm: the planner says SEARCH (nothing on this platform); perception
    stubs only (not this test's subject). Returns (intent, the patrol starters that were asked: T2 drop / rope round /
    T1 jump)."""
    asked = []
    started = lambda name: (lambda *a, **k: asked.append(name) or Intent("JUMP", None, f"{name} leg", c.platform))  # noqa: E731
    c.snap, c.mode = SimpleNamespace(identity=P.RECOGNIZED), "FARM"
    c.nav.reached = {"left", "right"}                                 # the platform is scanned
    obs = SimpleNamespace(player=None, monster_bars=())
    loc = SimpleNamespace(x=x, offset=(0, 0))
    with mock.patch.multiple(c, _planner_cfg=lambda *a: c.planner.cfg, _on_platform=lambda *a: (),
                             _obs_for_planner=lambda *a: None, _funnel=lambda *a: None, _keep_walk=lambda *a: False,
                             _walked=lambda *a: 0.0, _start_drop=started("T2 drop"), _start_jump=started("T1 jump")), \
            mock.patch.object(c.planner, "decide", return_value=Decision(State.SEARCH, "searching", action="right")), \
            mock.patch.object(c.nav, "next_leg", side_effect=lambda *a: asked.append("rope round")), \
            mock.patch.object(c.nav, "observe"):
        return c._farm(obs, loc, None, now), asked


class TestPausedTripAtFarmLevel(unittest.TestCase):
    """review MAJOR-1: while an exploration trip is paused by a fight (R1), the ordinary patrol starts no leg of its own
    (T2 drop, rope round, T1 jump) - no N1 excursion or R2 booking can come from one; on a jump chain's rope-less
    stepping stone the trip resumes at once instead (as any goal route)."""

    def paused(self, p, x=60.0):
        c = ready(ctl(), p); looked(c)
        with travel(c):
            it = c._goal_step(p, SimpleNamespace(x=x), None, 200.0, None)
        self.assertIn("explore goal: platform 12", it.reason)
        c.mode = "FARM"                                               # (the leg is over; the trip goes on)
        c.last_attack_t, c._idle_since = 210.0, (p, 211.0)            # fought after the trip's leg began; idle 1 s
        return c

    def test_no_patrol_leg_under_a_paused_trip(self):
        c = self.paused(14)
        n1, goal = c.n1_trip, c.goal
        it, asked = farm(c, 212.0)
        self.assertEqual((it.state, it.reason), ("SEARCH", "searching"))   # farms here normally
        self.assertEqual(asked, [])                                   # no T2 drop, rope round or T1 jump
        self.assertEqual((c.goal, c.n1_trip, c.mode), (goal, n1, "FARM"))
        c.goal = None                                                 # the same tick with no goal: the patrol's own
        _, asked = farm(c, 212.5)                                     # starters are asked (unchanged behaviour)
        self.assertEqual(asked[0], "T2 drop")

    def test_the_trip_resumes_once_idle_again(self):
        c = self.paused(14)
        with travel(c):
            it, asked = farm(c, 214.5)                                # idle LEAVE_AFTER_S since 211
        self.assertIn("explore goal: platform 12", it.reason)
        self.assertEqual(asked, [])

    def test_on_a_jump_chain_stepping_stone_the_trip_resumes_at_once(self):
        p = 3
        self.assertNotIn(p, ctl().rope_platforms)                      # (HHG II 3: rope-less, a jump to 12)
        c = self.paused(p, x=14.0)
        c.jump_chain = True
        it, asked = farm(c, 212.0, x=14.0)                            # idle only 1 s: no pause here
        self.assertEqual(it.state, "JUMP")
        self.assertIn("explore goal: platform 12", it.reason)
        self.assertIn("jump leg: platform 3 -> 12", it.reason)
        self.assertEqual(asked, [])
        c = self.paused(14); c.jump_chain = True                      # a rope platform: still paused
        it, _ = farm(c, 212.0)
        self.assertEqual(it.state, "SEARCH")


class TestViewPairing(unittest.TestCase):
    """review MINOR-2 / MINOR-4: a picture marks platforms in view only from a position paired within VIEW_PAIR_S and
    never while a jump attack is pending (now, or at the paired tick); the monster placement keeps its 0.25 s."""

    def setup(self, pending_then=False):
        c = ctl(); c.platform = 14
        x, y = 60.0, c.world.surface_y(14, 60.0)
        c._hist.append((10.0, 14, x, y, 400.0, 370.0, pending_then))
        sc = c.farm_cfg.screen_px_per_minimap_px
        y16 = c.world.surface_y(16, 60.0)
        mon = MonsterObs("m", 400.0, 370.0 + (y16 - y) * sc, (0, 0, 1, 1), 0.9, "left")   # a monster on 16
        obs = SimpleNamespace(player=SimpleNamespace(x=400.0, feet_y=370.0), frame_size=(800, 600))
        return c, obs, SimpleNamespace(x=x), mon

    def sight(self, c, obs, loc, mon, picture_t, now):
        c._sight(MonsterView("rb8", True, (mon,), picture_t, int(picture_t * 1000)), obs, loc, now)
        return 16 in c.sightings.last_seen, len(c.sightings.seen.get(16, ()))

    def test_pairing(self):
        for picture_t, want in ((10.05, (True, 1)),                   # within VIEW_PAIR_S: in view + placed
                                (10.15, (False, 1)),                  # 0.15 s: placed (0.25 s), no view
                                (10.3, (False, 0))):                  # beyond 0.25 s: neither
            with self.subTest(picture_t=picture_t):                   # (now 0.4 s later: this tick's own position
                c, obs, loc, mon = self.setup()                       # is not the nearest to the picture)
                self.assertEqual(self.sight(c, obs, loc, mon, picture_t, picture_t + 0.4), want)

    def test_no_picture_size(self):
        c, obs, loc, mon = self.setup()
        self.assertEqual(self.sight(c, replace_size(obs, (0, 0)), loc, mon, 10.0, 10.1), (False, 1))
        self.assertIsNone(c.sightings.view_t0)

    def test_never_while_a_jump_attack_is_pending(self):
        c, obs, loc, mon = self.setup()
        c.jattack = SimpleNamespace(pending=("in_place", 14, 9.9, None))   # pending now
        self.assertEqual(self.sight(c, obs, loc, mon, 10.0, 10.1), (False, 1))
        c, obs, loc, mon = self.setup(pending_then=True)              # pending at the paired tick only
        c.jattack = SimpleNamespace(pending=None)
        self.assertEqual(self.sight(c, obs, loc, mon, 10.0, 10.1), (False, 1))
        c, obs, loc, mon = self.setup()
        c.jattack = SimpleNamespace(pending=None)                     # landed: in view again
        self.assertEqual(self.sight(c, obs, loc, mon, 10.0, 10.1), (True, 1))

    def test_the_history_records_a_pending_jump_attack(self):
        c, obs, loc, _ = self.setup()
        c.jattack = SimpleNamespace(pending=("advance", 14, 11.0, None))
        c._sight(None, obs, loc, 11.1)
        self.assertIs(c._hist[-1][6], True)


def replace_size(obs, size):
    return SimpleNamespace(player=obs.player, frame_size=size)


class TestTripBooking(unittest.TestCase):
    """review MINOR-4 / NIT-1: every way an exploration trip ends is booked for R2 through tick() - the ends inside
    _goal_step (in view, the maximum, no longer plannable) and displaced, LATCHED, unverified and after-occlusion ends;
    also a trip that starts and ends in the same tick."""

    def trip(self, p=14):
        c = ready(ctl(), p); looked(c)
        with travel(c):
            c._goal_step(p, LOC, None, 200.0, None)
        self.assertEqual((c.goal, c._trip), ((12, 200.0, "explore"),) * 2)
        return c

    def tick(self, c, now, it=None, step=False):
        def body(*a, **k):
            if step:
                with travel(c):
                    out = c._goal_step(c.platform, LOC, None, now, None)
                return out or Intent("SEARCH", "right", "searching", c.platform)
            return it
        with mock.patch.object(c, "_tick", side_effect=body):
            c.tick(None, None, None, now)

    def test_ends_inside_the_goal_step(self):
        c = self.trip(); c.sightings.saw([12], 201.0)                 # in view since the trip began: seen
        self.tick(c, 202.0, step=True)
        self.assertEqual((c.goal, c._trip, c.sightings.fails[12]), (None, None, 0))
        c = self.trip()                                               # the maximum: a miss
        self.tick(c, 200.0 + SG.EXPLORE_TRIP_MAX_S, step=True)
        self.assertEqual((c.goal, c.sightings.fails[12]), (None, 1))
        c = self.trip()                                               # no longer plannable: a miss
        with mock.patch.object(SG, "plan", return_value=None):
            self.tick(c, 205.0, step=True)
        self.assertEqual((c.goal, c.sightings.fails[12]), (None, 1))

    def test_failed_and_unexpected_ends(self):
        for name, it in (("displaced", Intent("WAIT", None, "x", 0, recovered="displaced")),
                         ("LATCHED", Intent("LATCHED", None, "x", 14)),
                         ("unverified", Intent("WAIT", None, "x", 12, accepted_level_change=(14, 12), verified=False))):
            with self.subTest(name):
                c = self.trip()
                self.tick(c, 205.0, it=it)
                self.assertEqual((c.goal, c._trip, c.sightings.fails), (None, None, {12: 1}))

    def test_after_an_occlusion(self):
        c = self.trip()                                               # the trip's rope leg is in TRAVEL
        self.assertEqual(c.mode, "TRAVEL")
        c.after_occlusion(205.0)                                      # the leg is given up; the goal ends there
        self.assertIsNone(c.goal)
        self.tick(c, 205.1, it=Intent("SEARCH", "right", "searching", 14))   # booked at the next tick
        self.assertEqual((c._trip, c.sightings.fails), (None, {12: 1}))

    def arrive(self, c, verified, to=12, now=205.0):
        """the trip's leg is accepted on platform `to` (the arrival tick: the controller's climb / jump 'done')."""
        self.tick(c, now, it=Intent("WAIT", None, f"climb done: platform 14 -> {to}", to,
                                    accepted_level_change=(14, to), verified=verified))

    def test_a_verified_arrival_on_the_target_is_a_success(self):
        """option (a): a VERIFIED arrival on the target counts as seen - booked when the goal ends (the next FARM
        tick there, _goal_arrival), not toward suppression: one earlier miss is cleared, not completed to two."""
        c = self.trip(); c.sightings.fails[12] = 1                   # one earlier miss; no picture of 12 since 200
        self.arrive(c, True)
        self.assertEqual((c.goal, c._trip, c._trip_hit), ((12, 200.0, "explore"),) * 2 + ((12, 200.0),))
        self.assertEqual(c.sightings.fails[12], 1)                   # nothing booked yet: the goal is still in force
        c.platform = 12

        def body(*a, **k):                                            # the next FARM tick on 12: the goal ends there
            c._goal_arrival(12)
            return Intent("SEARCH", "right", "searching", 12)
        with mock.patch.object(c, "_tick", side_effect=body):
            c.tick(None, None, None, 205.1)
        self.assertEqual((c.goal, c._trip, c._trip_hit, c.sightings.fails[12]), (None, None, None, 0))
        self.assertFalse(c.sightings.explore_off(12, 205.1))

    def test_an_unverified_arrival_is_a_failed_trip(self):
        """NIT-2 kept: an UNVERIFIED arrival is neither reached nor seen - the goal ends at once (F1) and the trip is a
        miss; with one earlier miss the target is suppressed for exploration."""
        c = self.trip(); c.sightings.fails[12] = 1
        self.arrive(c, False)
        self.assertEqual((c.goal, c._trip, c._trip_hit), (None, None, None))
        self.assertTrue(c.sightings.explore_off(12, 205.0))
        self.assertEqual(c.sightings.off_until[12], 205.0 + SG.EXPLORE_OFF_S)

    def test_a_verified_arrival_elsewhere_or_from_another_trip_is_no_success(self):
        c = self.trip(); c._trip_hit = (12, 100.0)                   # an earlier trip's arrival: not this trip's
        self.arrive(c, True, to=13)                                  # a verified arrival on another platform
        self.assertEqual((c.goal, c._trip_hit), ((12, 200.0, "explore"), (12, 100.0)))
        self.tick(c, 200.0 + SG.EXPLORE_TRIP_MAX_S, step=True)        # the trip then ends at its maximum: a miss
        self.assertEqual((c.goal, c._trip_hit, c.sightings.fails[12]), (None, None, 1))

    def test_a_trip_that_starts_and_ends_in_one_tick(self):
        c = ready(ctl(), 14); looked(c)

        def body(*a, **k):                                            # the goal starts its leg, which fails at once
            with travel(c):
                c._goal_step(14, LOC, None, 200.0, None)
            return Intent("WAIT", None, "x", 14, recovered="abandoned")
        with mock.patch.object(c, "_tick", side_effect=body):
            c.tick(None, None, None, 200.0)
        self.assertEqual((c.goal, c._trip, c.sightings.fails), (None, None, {12: 1}))


class TestAppWiring(unittest.TestCase):
    """Owner D-1 (a): the app's Smart Patrol run takes explore_unseen only from app_config.APP_EXPLORE_UNSEEN_APPROVED
    AND combat - no setting, no key. The approval was the 0.1.6 test build's only; since the owner's D-a (2026-12-13) it
    is True in the 0.1.6 release. With it False the run, its notes, features and Start confirmation carry nothing of it;
    a hand-made configuration cannot switch it on."""

    FSOE = "100040000"
    LINE = "Exploration of platforms out of view (INV-80): ON."

    def approval(self, value):
        """the INV-80 approval constant patched to `value`; None: its committed value."""
        return nullcontext() if value is None else mock.patch.object(AC, "APP_EXPLORE_UNSEEN_APPROVED", value)

    def resolve(self, request=None, approved=None):
        with self.approval(approved):
            return RI.resolved(self.FSOE, request)                   # (the other app approvals patched True)

    def prepare(self, res, approved=None):
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), self.FSOE, T.FastEStop())
        with self.approval(approved):
            run.prepare(AR.INPUT_MODE, engine=InputEngine(T.FakeKeyboard(), lambda: True, T.FastEStop()), resolved=res,
                        rb8=RI.FakeRb8() if res.combat else None)
        self.addCleanup(run.stop, "test end")
        return run

    @staticmethod
    def confirm(res):
        from msbot.ui.farm_panel import FarmPanel
        return FarmPanel.sp_confirm_text(SimpleNamespace(_map_label=lambda mid: "a map"), "100040000", res)

    def test_without_the_approval_it_is_never_enabled(self):
        """the approval patched False (the release state before the owner's D-a): off, no note, no feature, no Start
        line, and a hand-made configuration is refused."""
        self.assertFalse(PROFILE.product(combat=True)[0].explore_unseen)   # every other caller: OFF
        for req in (AC.RunRequest(), replace(AC.RunRequest(), combat=False, hp_potions=False)):
            with self.approval(False):                                # resolve, features and the run all read it
                res = self.resolve(req)
                self.assertIs(res.explore_unseen, False)
                self.assertNotIn(AC.EXPLORE_NOTE, res.notes)
                f = res.as_features()
                self.assertEqual((f["explore_unseen"], f["explore_unseen_approved"]), (False, False))
                self.assertNotIn("Exploration", self.confirm(res))
                run = self.prepare(res)
                self.assertFalse(run.ctl.cfg.explore_unseen); self.assertFalse(run.ctl._explore_on())
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), self.FSOE, T.FastEStop())
        eng = InputEngine(T.FakeKeyboard(), lambda: True, T.FastEStop())
        with self.approval(False), \
                self.assertRaisesRegex(ValueError, r"exploration \(INV-80\) is not approved"):   # a hand-made
            run.prepare(AR.INPUT_MODE, engine=eng, resolved=replace(self.resolve(), explore_unseen=True),
                        rb8=RI.FakeRb8())
        self.assertIsNone(run.session)                                # nothing was built
        self.assertEqual(eng.kb.events, [])

    def test_the_release_turns_it_on_with_combat_only(self):
        """0.1.6 release (owner D-a, 2026-12-13; build 6 candidate before, owner D-1): no TEST_BUILD and the committed
        approval True, so a combat run explores, and a run without combat does not."""
        self.assertIsNone(AC.TEST_BUILD)
        self.assertIs(AC.APP_EXPLORE_UNSEEN_APPROVED, True)
        res = self.resolve()                                          # the committed value, nothing patched
        self.assertIs(res.explore_unseen, True); self.assertIn(AC.EXPLORE_NOTE, res.notes)
        self.assertEqual(AC.EXPLORE_NOTE, "exploration of platforms out of view (INV-80): on")
        self.assertEqual((res.as_features()["explore_unseen"], res.as_features()["explore_unseen_approved"]),
                         (True, True))
        self.assertIn(self.LINE, self.confirm(res).split("\n"))
        self.assertNotIn("TEST BUILD", self.confirm(res))
        run = self.prepare(res)
        self.assertTrue(run.ctl.cfg.explore_unseen); self.assertTrue(run.ctl._explore_on())
        off = self.resolve(replace(AC.RunRequest(), combat=False, hp_potions=False))
        self.assertIs(off.explore_unseen, False); self.assertNotIn(AC.EXPLORE_NOTE, off.notes)   # it follows combat
        self.assertNotIn("Exploration", self.confirm(off))

    def test_the_approval_turns_it_on_with_combat_only(self):
        res = self.resolve(approved=True)
        self.assertIs(res.explore_unseen, True); self.assertIn(AC.EXPLORE_NOTE, res.notes)
        self.assertEqual(res.as_features()["explore_unseen"], True)
        self.assertIn(self.LINE, self.confirm(res).split("\n"))
        run = self.prepare(res, approved=True)
        self.assertTrue(run.ctl.cfg.explore_unseen); self.assertTrue(run.ctl._explore_on())
        off = self.resolve(replace(AC.RunRequest(), combat=False, hp_potions=False), approved=True)
        self.assertIs(off.explore_unseen, False); self.assertNotIn(AC.EXPLORE_NOTE, off.notes)   # follows combat
        self.assertNotIn("Exploration", self.confirm(off))
        rel = self.resolve(approved=False)                            # only that line differs from the release text
        self.assertEqual(self.confirm(res).replace(self.LINE + "\n", "", 1), self.confirm(rel))

if __name__ == "__main__":
    unittest.main()
