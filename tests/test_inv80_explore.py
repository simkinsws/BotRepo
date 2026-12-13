"""INV-80 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/INV80_DESIGN.md, sections 2.1-2.4): look where you cannot see.
SmartPatrolConfig.explore_unseen, OFF by default, only where monster goals are on. Covers:
  - sightings.in_view: what one picture shows (picture size, the character's screen / map position, the map scale; the
    picture's top margin and the bottom HUD; a camera clamped at a map edge needs nothing extra);
  - the memory: last time in view per platform; nothing is 'unseen' before the first picture;
  - the switch: OFF by default and wherever monster goals are off; OFF never fills the view memory;
  - the exploration goal: before monster goals, at most once per EXPLORE_GAP_S, toward the platform out of view longest
    (>= UNSEEN_S), with the goal guards; it ends once the platform was in view after the trip began, or on a fight;
  - the progress goal's target: the platform out of view longest (OFF: the nearest);
  - D-INV80-1: the goal decision note, in the session row of its tick only.
Geometry: Henesys Hunting Ground II (the recorded INV-80 case) - only as test data; the code has no map id."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_smart_patrol_stage2 as T  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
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

    def test_the_trip_ends_once_the_platform_was_in_view_or_on_a_fight(self):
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
            c.last_attack_t = 200.5                                    # fought on the way: farm here
            self.assertIsNone(c._goal_step(14, LOC, None, 201.0, None))
            self.assertIsNone(c.goal)

    def test_the_way_back_guard_still_decides(self):
        c = ready(ctl(jump_grab=False, stand_jump_grab=False), 14); looked(c)   # no rope up from 12: no way back
        with travel(c):
            it = c._goal_step(14, LOC, None, 200.0, None)
        self.assertTrue(it is None or "explore goal" not in it.reason, it and it.reason)
        self.assertNotEqual((c.goal or (None,))[0], 12)

    def test_a_failed_transition_ends_the_trip(self):
        c = ctl(); c.goal = (12, 1.0, "explore")
        with mock.patch.object(c, "_tick", return_value=Intent("WAIT", None, "x", 14, recovered="abandoned")):
            c.tick(None, None, None, 2.0)
        self.assertIsNone(c.goal)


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


if __name__ == "__main__":
    unittest.main()
