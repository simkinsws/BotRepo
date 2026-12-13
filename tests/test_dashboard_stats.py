"""F-15 / M8: the dashboard data layer (msbot/dashboard_stats.py).

- Real readers on committed fixtures (no video): the lab status-bar crops composed into 800x600 frames
  (tests/fixtures/stats, via tests.test_stats_reader.lab_frame, with HP / MP bars painted at known regions) and the
  other client's lossless 1366x768 captures (tests/fixtures/live/perion_*.png: real HP / MP bars, a real level 8 -> 9
  EXP sequence, a real damage animation that leaves HP unreadable).
- Synthetic readings through a stand-in reader for long sequences (the user's example, deaths, delays).
- Privacy (no disk write, no frame kept), bounded memory, the 3 Hz rate limit, concurrent snapshots, and the measured
  cost per update (printed by TestCost)."""
import dataclasses
import gc
import io
import os
import pathlib
import shutil
import statistics
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import weakref
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot import dashboard_stats as ds
from msbot.config import VitalsConfig
from msbot.observation import Status
from msbot.perception import stats
from msbot.stage_profile import StageProfiler
from tests.test_stats_reader import NEED_100, at, lab_frame

LIVE = Path(__file__).resolve().parent / "fixtures" / "live"
PERION_VITALS = VitalsConfig(hp_rect=(503, 751, 608, 765), mp_rect=(611, 751, 716, 765))   # tests/test_stabilization
LAB_VITALS = VitalsConfig(hp_rect=(200, 586, 300, 594), mp_rect=(310, 586, 410, 594))     # painted by lab_bars
FRAME = np.zeros((600, 800, 3), np.uint8)


def lab_bars(name, hp_cols=60, mp_cols=100):
    """A lab fixture frame with an HP bar filled hp_cols / 100 columns and an MP bar mp_cols / 100."""
    f, _ = lab_frame(name)
    x1, y1, x2, y2 = LAB_VITALS.hp_rect
    f[y1:y2, x1:x1 + hp_cols] = (0, 0, 200)
    x1, y1, x2, y2 = LAB_VITALS.mp_rect
    f[y1:y2, x1:x1 + mp_cols] = (200, 0, 0)
    return f


def perion(name):
    return cv2.imread(str(LIVE / f"perion_{name}.png"))


class FakeReader:
    """Stands in for StatsReader: returns the value the test set (None: the EXP text was not read)."""

    def __init__(self):
        self.value, self.calls = None, 0

    def read(self, frame):
        self.calls += 1
        if self.value is None:
            return stats.StatsReading(None, None, None, Status.NOT_FOUND, "")
        exp, pct_h, level = self.value
        return stats.StatsReading(exp, pct_h, level, Status.OK, "")


def synthetic(**kw):
    fake = FakeReader()
    return ds.DashboardStats(reader=fake, **kw), fake


def play(dash, fake, seq, t=0.0, dt=0.5, each=2):
    """Each value read `each` times, dt apart (dt >= the read interval, so every update reads); returns the next t."""
    for item in seq:
        for _ in range(each):
            fake.value = item
            dash.update(FRAME, t)
            t += dt
    return t


UNKNOWN_FIGURES = ("level", "exp", "exp_pct", "exp_gained", "exp_gained_range", "exp_per_hour", "exp_per_hour_range",
                   "levels_gained", "levels_gained_min")


class TestSessionStart(unittest.TestCase):
    def assert_unknown(self, snap):
        for f in UNKNOWN_FIGURES:
            self.assertIsNone(getattr(snap, f), f)
        self.assertTrue(snap.unknown)
        self.assertFalse(snap.partial)

    def test_idle_is_unknown(self):
        dash, _ = synthetic()
        s = dash.snapshot()
        self.assertEqual((s.state, s.session_s, s.hp_pct, s.mp_pct, s.hp_status), ("idle", None, None, None, None))
        self.assert_unknown(s)

    def test_fields_at_session_start_are_unknown_not_zero(self):
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(10.0)
        s = dash.snapshot()
        self.assertEqual((s.state, s.session_s, s.hp_pct, s.mp_pct), ("running", 0.0, None, None))
        self.assert_unknown(s)
        self.assertEqual(s.unresolved, "no confirmed EXP reading yet")
        f = lab_bars("lab_4160")
        dash.update(f, 10.0)                             # one read: HP / MP known, the EXP not confirmed yet
        s = dash.snapshot()
        self.assertEqual((s.hp_pct, s.mp_pct, s.hp_status, s.mp_status), (60.0, 100.0, Status.OK, Status.OK))
        self.assert_unknown(s)
        dash.update(f, 10.4)                             # the second read confirms it: 0 gained is now a real 0
        s = dash.snapshot()
        self.assertEqual((s.level, s.exp, s.exp_pct), (100, 4160, 0.05))
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.exp_per_hour), (0, (0, 0), 0.0))
        self.assertEqual((s.levels_gained, s.levels_gained_min, s.unknown, s.partial), (0, 0, False, False))
        self.assertEqual((s.exp_reads, s.exp_reads_ok, s.unresolved), (2, 2, None))


class TestFigures(unittest.TestCase):
    def test_users_example(self):
        # earn 50,000, lose 10,000 by a death, earn 20,000: 70,000 gross; 30 minutes: 140,000 EXP/hour
        dash, fake = synthetic()
        plan = [(0, 100_000), (600, 150_000), (1200, 140_000), (1500, 160_000)]
        dash.start(0.0)
        for t in range(1801):
            fake.value = at([e for start, e in plan if start <= t][-1], 1_000_000, 50)
            dash.update(FRAME, float(t))
        s = dash.snapshot()
        self.assertEqual(s.session_s, 1800.0)
        self.assertEqual((s.exp_gained, s.exp_gained_range), (70_000, (70_000, 70_000)))
        self.assertEqual((s.exp_per_hour, s.exp_per_hour_range), (140_000.0, (140_000.0, 140_000.0)))
        self.assertEqual((s.levels_gained, s.levels_gained_min, s.partial, s.unknown), (0, 0, False, False))
        self.assertEqual((s.level, s.exp, s.exp_pct), (50, 160_000, 16.0))

    def test_real_frames_across_a_level_up(self):
        # the other client's real captures in value order: 827 [98.45%] and 835 [99.40%] at level 8, 26 [2.09%] and
        # 77 [6.20%] at level 9; HP 0, 28.6, unreadable (damage animation), 35.2
        dash = ds.DashboardStats(vitals=PERION_VITALS)
        dash.start(0.0)
        t, seen = 0.0, {}
        for name in ("hp0", "hp_dark_flash", "hp_drain_anim", "many_monsters"):
            f = perion(name)
            for _ in range(2):
                self.assertTrue(dash.update(f, t))
                t += 0.5
            seen[name] = dash.snapshot()
        self.assertEqual([seen[n].hp_pct for n in seen], [0.0, 28.6, None, 35.2])
        self.assertEqual(seen["hp_drain_anim"].hp_status, Status.EMPTY_OR_MISALIGNED)
        self.assertEqual(seen["hp_dark_flash"].level, 8)
        s = seen["many_monsters"]
        self.assertEqual((s.level, s.exp, s.exp_pct, s.mp_pct), (9, 77, 6.2, 100.0))
        self.assertEqual((s.exp_gained, s.levels_gained, s.levels_gained_min), ((840 - 827) + 26 + (77 - 26), 1, 1))
        self.assertFalse(s.partial)

    def test_level_up_with_a_loose_requirement_gives_a_rate_range(self):
        dash, fake = synthetic()
        dash.start(0.0)
        play(dash, fake, [at(8_190_000, NEED_100, 100), at(8_200_000, NEED_100, 100), at(3000, 8_500_000, 101)])
        s = dash.snapshot()
        lo, hi = s.exp_gained_range
        self.assertLess(lo, hi)
        self.assertEqual((s.exp_gained, s.exp_per_hour, s.levels_gained, s.partial), (None, None, 1, False))
        self.assertEqual(s.exp_per_hour_range, (lo * 3600 / s.session_s, hi * 3600 / s.session_s))

    def test_deaths_are_never_deducted(self):
        # level 30, need 10,000: 50 % -> death 45 % -> 47 % -> death 42 % -> 43 %: gross 200 + 100
        dash, fake = synthetic()
        dash.start(0.0)
        t, lows = 0.0, []
        for e in (5000, 4500, 4700, 4200, 4300):
            t = play(dash, fake, [at(e, 10_000, 30)], t=t)
            lows.append(dash.snapshot().exp_gained_range[0])
        self.assertEqual(lows, [0, 0, 200, 200, 300])     # never lowered by a death
        s = dash.snapshot()
        self.assertEqual((s.exp_gained, s.levels_gained, s.partial), (300, 0, False))
        self.assertEqual((s.exp, s.exp_pct), (4300, 43.0))

    def test_real_frames_death_keeps_the_gain(self):
        # 4160 -> 25910 (+21,750) -> 4160 at level 100 (a death by the EXP): never deducted. At 0.05 % of level 100
        # the EXP cannot tell this fall from a level-up yet (R5's accepted main cost): a range, not partial
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(0.0)
        t = 0.0
        for name in ("lab_4160", "lab_25910", "lab_4160"):
            f = lab_bars(name)
            for _ in range(2):
                dash.update(f, t)
                t += 0.5
        s = dash.snapshot()
        self.assertEqual(s.exp_gained_range[0], 21_750)
        self.assertGreater(s.exp_gained_range[1], 21_750)
        self.assertEqual((s.exp_gained, s.levels_gained, s.levels_gained_min, s.partial), (None, None, 0, False))
        self.assertIn("not yet determined", s.unresolved)
        self.assertEqual((s.exp, s.level), (4160, 100))


class TestDelayedReadings(unittest.TestCase):
    def test_level_tile_redrawn_late_changes_no_figure(self):
        dash, fake = synthetic()
        dash.start(0.0)
        play(dash, fake, [(835, 9940, 8)] * 2 + [(26, 209, 8), (26, 209, 9), (26, 209, 9)], each=1)
        s = dash.snapshot()
        self.assertEqual((s.exp_gained, s.levels_gained, s.level), (840 - 835 + 26, 1, 9))

    def test_first_reading_late(self):
        # O-1's residual case, kept: the game in front (frames reach the reader) and the bot fighting (an attack burst
        # sent from the first update) with the EXP bar unread for more than GAP_MAX_S before the first reading: gains
        # then are unknown, so the figures are a bound. An unknown attack count (None) counts the same (conservative).
        # ADAPTED (owner, 2026-12-13): only the reason's wording changed, the figures are those of the earlier rule
        for attacks, why in ((1, "after an attack burst may have been sent"),
                             (None, "with the bot's attack count unknown")):
            for late, partial in ((4.0, False), (6.0, True)):
                with self.subTest(attacks=attacks, late=late):
                    dash, fake = synthetic()
                    dash.start(0.0)
                    t = 0.0
                    while t < late:                      # the status bar not readable yet, the game in front
                        dash.update(FRAME, t, attacks)
                        t += 0.5
                    for v in (at(1000, 10_000, 50), at(1200, 10_000, 50)):
                        fake.value = v
                        for _ in range(2):
                            dash.update(FRAME, t, attacks)
                            t += 0.5
                    s = dash.snapshot()
                    self.assertEqual(s.partial, partial)
                    self.assertEqual(s.exp_gained_range, (200, None) if partial else (200, 200))
                    self.assertEqual(s.exp_gained, None if partial else 200)
                    self.assertEqual(s.levels_gained, None if partial else 0)
                    self.assertEqual(s.levels_gained_min, 0)
                    if partial:
                        self.assertIn(f"EXP bar unread for 6.0 s {why}, before its first reading", s.unresolved)
                        self.assertIsNone(s.exp_per_hour)
                        self.assertIsNone(s.exp_per_hour_range[1])

    def test_switching_to_the_game_before_the_first_attack(self):
        # owner, 2026-12-13: the bot earns EXP only through the attack bursts it sends. The game in front (frames
        # reach the reader) with the EXP bar unread for 20 s, no attack burst yet (count 0), then the first reading:
        # exact, however late the reading. Bursts first seen at the reading's update add that one gap only (0.5 s)
        for after in (0, 3):
            with self.subTest(attacks_from_the_reading=after):
                dash, fake = synthetic()
                dash.start(0.0)
                t = 0.0
                while t < 20.0:
                    dash.update(FRAME, t, 0)
                    t += 0.5
                for v in (at(1000, 10_000, 50), at(1200, 10_000, 50)):
                    fake.value = v
                    for _ in range(2):
                        dash.update(FRAME, t, after)
                        t += 0.5
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained, s.exp_gained_range, s.unresolved),
                                 (False, 200, (200, 200), None))
                self.assertEqual((s.levels_gained, s.levels_gained_min, s.unknown), (0, 0, False))
                self.assertEqual(s.session_s, t - 0.5)                   # the duration still runs from start()
                self.assertAlmostEqual(s.exp_per_hour, 200 * 3600 / s.session_s)

    def test_unread_time_counts_from_the_first_attack(self):
        # 20 s in front without an attack (count 0), the first burst seen at the update of 20.0 s, the bar still
        # unread: from then on the time counts, including the gap that ends at that update (the burst may have been
        # sent at its start, 19.5 s). First read at 24.0 s -> 4.5 s (exact); at 26.0 s -> 6.5 s (a bound)
        for first_read, partial in ((24.0, False), (26.0, True)):
            with self.subTest(first_read=first_read):
                dash, fake = synthetic()
                dash.start(0.0)
                t, n = 0.0, 0
                while t < first_read:
                    n = 1 if t >= 20.0 else 0
                    dash.update(FRAME, t, n)
                    t += 0.5
                for v in (at(1000, 10_000, 50), at(1200, 10_000, 50)):
                    fake.value = v
                    for _ in range(2):
                        dash.update(FRAME, t, n)
                        t += 0.5
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained), (partial, None if partial else 200))
                self.assertEqual(s.exp_gained_range, (200, None) if partial else (200, 200))
                if partial:
                    self.assertIn("EXP bar unread for 6.5 s after an attack burst may have been sent, before its first "
                                  "reading", s.unresolved)
                else:
                    self.assertIsNone(s.unresolved)

    def test_end_rule_needs_a_burst_that_may_have_landed_unmeasured(self):
        # owner, 2026-12-13: the bar read until 10.0 s (4160 -> 4500), then unread to 20.0 s. The stale value is exact
        # unless the attack count rose (or was unknown) at an update later than 10.0 - GAP_MAX_S = 5.0 s: a burst
        # just before the last read may show its EXP after it
        cases = ((None, False), (1.0, False), (5.0, False), (5.5, True), (15.0, True), ("unknown", True))
        for rise, partial in cases:
            with self.subTest(rise=rise):
                dash, fake = synthetic()
                dash.start(0.0)
                t, n = 0.0, 0
                while t <= 20.0:
                    if t == rise:
                        n += 1
                    fake.value = None if t > 10.0 else (4160, 5, 100) if t < 2.0 else (4500, 5, 100)
                    dash.update(FRAME, t, None if rise == "unknown" and t >= 19.0 else n)
                    t += 0.5
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained), (partial, None if partial else 340))
                self.assertEqual(s.exp_gained_range, (340, None) if partial else (340, 340))
                self.assertEqual(s.levels_gained, None if partial else 0)
                if partial:
                    self.assertIn("EXP not read for the last 10.0 s", s.unresolved)
                else:
                    self.assertIsNone(s.unresolved)
                dash.stop(now=30.0, attacks=n)           # stopped 20 s after the last read, no burst since: unchanged
                self.assertEqual(dash.snapshot().partial, partial)

    def test_a_burst_right_before_the_stop(self):
        # review MINOR-1: the value already stale (last read 10.0 s, stopped at 20.2 s, no burst while unread); the
        # stop's own count decides: unchanged -> exact; one more burst, or unknown (None, the default) -> a bound
        for final, partial in ((0, False), (1, True), (None, True)):
            with self.subTest(final=final):
                dash, fake = synthetic()
                dash.start(0.0, 0)
                t = 0.0
                while t <= 20.0:
                    fake.value = None if t > 10.0 else (4160, 5, 100) if t < 2.0 else (4500, 5, 100)
                    dash.update(FRAME, t, 0)
                    t += 0.5
                self.assertFalse(dash.snapshot().partial)
                dash.stop(now=20.2, attacks=final)
                s = dash.snapshot()
                self.assertEqual((s.state, s.partial, s.exp_gained), ("stopped", partial, None if partial else 340))
                if partial:
                    self.assertIn("EXP not read for the last 10.2 s", s.unresolved)

    def test_count_changes_and_invalid_values(self):
        # review MINOR-3, the rule pinned: start(0, 5), the count 5 at every update except from (a fall to 3) or at
        # (None, or an invalid value: True, -1, 3.0, each taken as None) the update of `at`; the bar read until 10.0 s,
        # then unread to 20.0 s. The marked update is the latest one at which a burst may have been sent: a fall is
        # kept as the new count (later 3s mark nothing), an unknown value leaves the count at 5 (the 5 after it marks
        # nothing). A bound only when that update is later than 10.0 - GAP_MAX_S
        for value in (3, None, True, -1, 3.0):
            falling = type(value) is int and value == 3              # 3.0 == 3 and True are not counts
            for at_t in (4.0, 6.0):
                with self.subTest(value=value, at=at_t):
                    dash, fake = synthetic()
                    dash.start(0.0, 5)
                    t = 0.0
                    while t <= 20.0:
                        fake.value = None if t > 10.0 else (4160, 5, 100) if t < 2.0 else (4500, 5, 100)
                        dash.update(FRAME, t, value if (t >= at_t if falling else t == at_t) else 5)
                        t += 0.5
                    self.assertEqual((dash._atk_t, dash._atk_n), (at_t, 3 if falling else 5))
                    self.assertEqual(dash.snapshot().partial, at_t > 5.0)

    def test_falling_count_before_the_first_reading(self):
        # review MINOR-3 / NIT-1: a count that falls (no loop's own count) counts as a burst: the start bound, worded
        # for a burst that may have been sent (not "the bot's first attack")
        dash, fake = synthetic()
        dash.start(0.0, 5)
        t = 0.0
        while t < 6.0:
            dash.update(FRAME, t, 3)
            t += 0.5
        for v in (at(1000, 10_000, 50), at(1200, 10_000, 50)):
            fake.value = v
            for _ in range(2):
                dash.update(FRAME, t, 3)
                t += 0.5
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained_range), (True, (200, None)))
        self.assertIn("EXP bar unread for 6.0 s after an attack burst may have been sent, before its first reading",
                      s.unresolved)

    def test_start_counts_bursts_from_its_own_count(self):
        # review MAJOR-1: a session started during a run (a Reset) with the run's count at 50: the bar unread 6 s in
        # front with no burst since -> exact; one burst after the start -> a bound. An invalid start count is 0
        for later, partial in ((50, False), (51, True)):
            with self.subTest(later=later):
                dash, fake = synthetic()
                dash.start(0.0, 50)
                t = 0.0
                while t < 6.0:
                    dash.update(FRAME, t, later)
                    t += 0.5
                for v in (at(1000, 10_000, 50), at(1200, 10_000, 50)):
                    fake.value = v
                    for _ in range(2):
                        dash.update(FRAME, t, later)
                        t += 0.5
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained), (partial, None if partial else 200))
                if partial:
                    self.assertIn("EXP bar unread for 6.0 s after an attack burst may have been sent", s.unresolved)
        for bad in (None, True, -1, 3.0):
            dash, _ = synthetic()
            dash.start(0.0, bad)
            self.assertEqual(dash._atk_n, 0, bad)

    def test_first_reading_after_the_game_came_to_the_front(self):
        # owner decision O-1 (2026-12-12): the EXP baseline is the first valid reading. 6 s (or 60 s) with the game
        # not in front after Start (frame None: the host's B2 rule; the bot sends nothing) make no figure a bound
        for away in (6.0, 60.0):
            with self.subTest(away=away):
                dash, fake = synthetic()
                dash.start(0.0)
                fake.value, t = None, 0.0                # no frame: nothing read (the real reader: SKIPPED)
                while t < away:
                    dash.update(None, t)
                    t += 0.5                             # >= the read interval: play()'s first update reads
                t = play(dash, fake, [at(1000, 10_000, 50), at(1200, 10_000, 50)], t=t)
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained, s.exp_gained_range, s.unresolved),
                                 (False, 200, (200, 200), None))
                self.assertEqual((s.levels_gained, s.levels_gained_min, s.unknown), (0, 0, False))
                self.assertEqual(s.session_s, t - 0.5)                   # the duration still runs from start()
                self.assertAlmostEqual(s.exp_per_hour, 200 * 3600 / s.session_s)

    def test_frames_before_the_first_reading_add_up(self):
        # O-1's residual: the time with frames (the game in front, the bar unread) adds up across a focus pause. A gap
        # between updates counts when a frame came at either end of it: 3 + 1.5 s in front -> 5.0 s (exact), 3 + 3 s
        # -> 6.5 s (a bound)
        for second, partial in ((1.5, False), (3.0, True)):
            with self.subTest(second=second):
                dash, fake = synthetic()
                dash.start(0.0)
                t = 0.0
                for span, frame in ((3.0, FRAME), (10.0, None), (second, FRAME)):
                    for _ in range(int(span / 0.5)):
                        dash.update(frame, t)
                        t += 0.5
                play(dash, fake, [at(1000, 10_000, 50), at(1200, 10_000, 50)], t=t)
                s = dash.snapshot()
                self.assertEqual((s.partial, s.exp_gained), (partial, None if partial else 200))
                self.assertEqual(s.levels_gained, None if partial else 0)
                if partial:
                    self.assertIn("EXP bar unread for 6.5 s", s.unresolved)

    def test_late_baseline_then_a_long_session(self):
        # O-1 through a 2-hour session (the host's 4 Hz feed): the first reading 6 s after Start (the game not in front
        # before), exact from there; two level-ups counted (each a narrow range: the requirement is not pinned); a
        # 30 s focus pause whose kill changed the value: "at least" from then on, the level count kept (the EXP proves
        # the level unchanged), EXP per hour by session time; the figures follow the truth every minute
        dash, fake = synthetic()
        dash.start(0.0)

        def need(level):
            return int(100_000 * 1.06 ** (level - 50))
        level, e, gross, ups, k = 50, 97_000, 0, 0, 0
        pause, seen = (3000.0, 3030.0), []
        while k * 0.25 <= 7200.0:
            t = k * 0.25
            front = t >= 6.0 and not pause[0] <= t < pause[1]
            if t == 3010.0:                              # the bot's last attack lands after the pause began
                e, gross = e + 500, gross + 500
            elif front and t >= 7.0 and t % 2.0 == 1.0:  # +60 EXP every 2 s while the bot runs (never on a check)
                e, gross = e + 60, gross + 60
            if e >= need(level):
                e, level, ups = e - need(level), level + 1, ups + 1
            fake.value = at(e, need(level), level) if front else None    # no frame: nothing read
            dash.update(FRAME if front else None, t)
            if t >= 60.0 and t % 60.0 == 0:
                s = dash.snapshot()
                lo, hi = s.exp_gained_range
                self.assertLessEqual(lo, gross, t)
                self.assertTrue(hi is None or hi >= gross, t)
                self.assertEqual(s.partial, t > pause[0], t)
                self.assertEqual((s.levels_gained, s.levels_gained_min), (ups, ups), t)
                self.assertEqual(s.exp_per_hour_range[0], lo * 3600 / t, t)
                self.assertEqual((s.session_s, s.state), (t, "running"), t)
                seen.append((t, s, gross))
            k += 1
        self.assertEqual(ups, 2)
        t, s, g = seen[0]                                # 60 s: 27 kills since the first reading, exact
        self.assertEqual((s.exp_gained, s.exp_per_hour, s.partial, s.unresolved), (g, g * 60.0, False, None))
        self.assertEqual(g, 27 * 60)
        for t, s, g in seen:
            lo, hi = s.exp_gained_range
            if t <= pause[0]:                            # exact, or a range a few EXP wide per level-up
                self.assertLessEqual(hi - lo, 10 * ups, t)
            else:                                        # "at least" for the rest of the session
                self.assertEqual((hi, s.exp_gained, s.exp_per_hour), (None, None, None), t)
                self.assertIn("without a reading", s.unresolved, t)
                self.assertLessEqual(g - lo, 10 * ups, t)     # nothing was taken back: the bound stays close
        lows = [s.exp_gained_range[0] for _, s, _ in seen]
        self.assertTrue(all(b > a for a, b in zip(lows, lows[1:])), "the figures update every minute")

    def test_start_well_before_the_first_frame(self):
        # review MINOR-2: the start-side rule counts from the first update, not from start(): a host that starts the
        # session 10 s before its first frame, with the bar readable on that frame, gets exact figures
        dash, fake = synthetic()
        dash.start(0.0)
        play(dash, fake, [at(1000, 10_000, 50), at(1200, 10_000, 50)], t=10.0)
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained, s.exp_gained_range, s.unresolved), (False, 200, (200, 200), None))
        self.assertEqual((s.session_s, s.levels_gained), (11.5, 0))           # the duration still runs from start()
        self.assertAlmostEqual(s.exp_per_hour, 200 * 3600 / 11.5)

    def test_loop_stall_counts_a_lower_bound(self):
        # the host's loop stalls 20 s: the tracker's own GAP_MAX_S rule, the visible rise only
        dash, fake = synthetic()
        dash.start(0.0)
        play(dash, fake, [(4160, 5, 100)])
        play(dash, fake, [(4500, 5, 100), (4520, 5, 100)], t=21.0)
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained_range, s.exp_gained, s.levels_gained), (True, (360, None), None, None))
        self.assertIn("without a reading", s.unresolved)

    def test_unread_present_is_partial_and_clears(self):
        dash, fake = synthetic()
        dash.start(0.0)
        t = play(dash, fake, [(4160, 5, 100), (4500, 5, 100)])          # last read of 4500 at 1.5 s
        fake.value = None
        while t <= 8.0:                                  # the EXP text unreadable
            dash.update(FRAME, t)
            if t == 6.5:
                self.assertEqual(dash.snapshot().exp_gained, 340)      # 5.0 s since the last read: still exact
            t += 0.5
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained, s.exp_gained_range), (True, None, (340, None)))
        self.assertIn("not read for the last", s.unresolved)
        self.assertEqual(s.exp, 4500)                    # the last confirmed value stays the current one
        play(dash, fake, [(4500, 5, 100)], t=t, each=1)                  # the same value read again: not latched
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained, s.unresolved), (False, 340, None))
        self.assertTrue(dash.snapshot(now=t + 6.0).partial)               # a host clock past the last read

    def test_end_rule_after_stop(self):
        # review MINOR-4: stopped more than GAP_MAX_S after the last read: partial, and it stays so (frozen)
        for gap, partial in ((5.0, False), (6.5, True)):
            with self.subTest(gap=gap):
                dash, fake = synthetic()
                dash.start(0.0)
                play(dash, fake, [(4160, 5, 100), (4500, 5, 100)])      # last read of 4500 at 1.5 s
                dash.stop(now=1.5 + gap)
                s = dash.snapshot()
                self.assertEqual((s.state, s.partial, s.session_s), ("stopped", partial, 1.5 + gap))
                self.assertEqual((s.exp_gained, s.exp_gained_range), (None, (340, None)) if partial else
                                 (340, (340, 340)))
                self.assertEqual(s.levels_gained, None if partial else 0)
                if partial:
                    self.assertIn("not read for the last 6.5 s", s.unresolved)
                    self.assertEqual(dash.snapshot(now=1000.0), s)


class TestUnreadable(unittest.TestCase):
    def test_unusable_frames_give_unknown(self):
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(0.0)
        for k, f in enumerate((None, np.zeros((600, 800, 3), np.uint8), np.zeros((600, 800), np.uint8), "frame",
                               np.zeros((10, 10, 3), np.uint8))):
            self.assertTrue(dash.update(f, k * 0.5))
        s = dash.snapshot()
        self.assertEqual((s.exp_reads, s.exp_reads_ok, s.read_errors), (5, 0, 0))
        self.assertEqual((s.hp_pct, s.mp_pct), (None, None))
        self.assertIn(s.hp_status, (Status.EMPTY_OR_MISALIGNED, Status.OUT_OF_FRAME, Status.SKIPPED))
        for f in UNKNOWN_FIGURES:
            self.assertIsNone(getattr(s, f), f)

    def test_unreadable_stretch_on_real_frames(self):
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(0.0)
        t = 0.0
        for f in [lab_bars("lab_4160")] * 2 + [np.zeros((600, 800, 3), np.uint8)] * 14 + [lab_bars("lab_25910")] * 2:
            dash.update(f, t)
            t += 0.5
        s = dash.snapshot()
        self.assertEqual((s.partial, s.exp_gained_range, s.exp_gained, s.exp), (True, (21_750, None), None, 25_910))
        self.assertEqual(s.levels_gained_min, 0)
        self.assertIsNone(s.levels_gained)

    def test_reader_failures_are_contained(self):
        class Broken:
            def read(self, frame):
                raise RuntimeError("broken")
        dash = ds.DashboardStats(reader=Broken(), vitals=VitalsConfig(hp_rect=(790, 590, 900, 610)))
        dash.start(0.0)
        with self.assertLogs("msbot.dashboard_stats", "WARNING") as logs:
            for k in range(3):
                self.assertTrue(dash.update(FRAME, k * 0.5))
        self.assertEqual(len(logs.records), 1)           # logged once, counted every time
        s = dash.snapshot()
        self.assertEqual((s.read_errors, s.exp_reads, s.exp_reads_ok, s.unknown), (3, 3, 0, True))
        self.assertEqual((s.hp_pct, s.hp_status, s.mp_status), (None, Status.OUT_OF_FRAME, Status.NOT_CONFIGURED))

    def test_vitals_failures_are_contained(self):
        # review MINOR-4: the HP / MP reader raising: Status.ERROR, None, counted, never raised; the EXP still reads
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(0.0)
        f = lab_bars("lab_4160")
        with mock.patch.object(ds, "bar_percent", side_effect=ValueError("bad region")), \
                self.assertLogs("msbot.dashboard_stats", "WARNING") as logs:
            for k in range(3):
                self.assertTrue(dash.update(f, k * 0.5))
        self.assertEqual(len(logs.records), 1)
        self.assertIn("bad region", logs.output[0])
        s = dash.snapshot()
        self.assertEqual((s.hp_pct, s.mp_pct, s.hp_status, s.mp_status), (None, None, Status.ERROR, Status.ERROR))
        self.assertEqual((s.read_errors, s.exp_reads_ok, s.exp, s.exp_gained), (6, 3, 4160, 0))
        dash.update(f, 1.5)                              # the reader works again: the next update reads HP / MP
        self.assertEqual((dash.snapshot().hp_pct, dash.snapshot().hp_status), (60.0, Status.OK))


class TestRateLimit(unittest.TestCase):
    def test_exp_about_3_hz_vitals_every_update(self):
        self.assertAlmostEqual(ds.EXP_READ_INTERVAL_S, 1 / 3)
        dash, fake = synthetic(vitals=LAB_VITALS, profiler=StageProfiler())
        fake.value = (4160, 5, 100)
        dash.start(0.0)
        for k in range(1000):                            # 100 Hz for 10 s
            dash.update(FRAME, k * 0.01)
        self.assertIn(fake.calls, (30, 31))
        st = dash.profiler.summary()["stages"]
        self.assertEqual((st[ds.STAGE_VITALS]["calls"], st[ds.STAGE_EXP]["calls"]), (1000, fake.calls))
        self.assertEqual(dash.snapshot().exp_reads, fake.calls)

    def test_one_read_after_a_stall(self):
        dash, fake = synthetic()
        fake.value = (4160, 5, 100)
        dash.start(0.0)
        for k in range(10):
            dash.update(FRAME, k * 0.1)
        before = fake.calls
        for k in range(4):                               # resumed 10 s later at 10 Hz: 11.0, 11.1, 11.2, 11.3
            dash.update(FRAME, 11.0 + k * 0.1)
        self.assertEqual(fake.calls - before, 1)         # no catch-up burst
        dash.update(FRAME, 11.35)
        self.assertEqual(fake.calls - before, 2)


class TestLifecycle(unittest.TestCase):
    def test_stop_reset_restart(self):
        dash, fake = synthetic()
        dash.start(100.0)
        play(dash, fake, [(4160, 5, 100), (4500, 5, 100)], t=100.0)
        dash.stop(now=104.0)                             # 2.5 s after the last read of 4500
        s = dash.snapshot(now=500.0)                     # the duration stays frozen at the stop
        self.assertEqual((s.state, s.session_s, s.exp_gained), ("stopped", 4.0, 340))
        self.assertAlmostEqual(s.exp_per_hour, 340 * 900)
        self.assertFalse(dash.update(FRAME, 111.0))      # ignored after stop
        self.assertEqual(dash.snapshot(), s)
        dash.reset()
        self.assertEqual(dash.snapshot().state, "idle")
        self.assertFalse(dash.update(FRAME, 112.0))
        dash.start(200.0)
        play(dash, fake, [(26, 209, 9)], t=200.0)
        s = dash.snapshot()
        self.assertEqual((s.state, s.exp_gained, s.exp, s.levels_gained), ("running", 0, 26, 0))

    def test_clock_going_back_is_ignored(self):
        dash, fake = synthetic()
        dash.start(10.0)
        play(dash, fake, [(4160, 5, 100)], t=10.0)
        self.assertFalse(dash.update(FRAME, 9.0))
        self.assertEqual(dash.snapshot().session_s, 0.5)

    def test_snapshot_is_immutable(self):
        dash, _ = synthetic()
        dash.start(0.0)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            dash.snapshot().exp_gained = 1


class TestPrivacyAndMemory(unittest.TestCase):
    def test_no_disk_writes(self):
        dash = ds.DashboardStats(vitals=LAB_VITALS, profiler=StageProfiler())
        frames = [lab_bars("lab_4160"), lab_bars("lab_25910"), perion("hp0")]
        targets = ["builtins.open", "io.open", "os.open", "os.makedirs", "os.mkdir", "os.replace", "os.rename",
                   "shutil.copyfile", "shutil.move", "tempfile.mkstemp", "tempfile.mkdtemp",
                   "tempfile.NamedTemporaryFile", "tempfile.TemporaryFile", "cv2.imwrite", "cv2.VideoWriter",
                   "numpy.save", "numpy.savez", "numpy.savez_compressed"]
        mocks = {}
        with mock.patch.multiple(pathlib.Path, write_text=mock.DEFAULT, write_bytes=mock.DEFAULT, touch=mock.DEFAULT,
                                 mkdir=mock.DEFAULT, open=mock.DEFAULT) as path_mocks:
            patches = [mock.patch(name, side_effect=AssertionError(f"disk write: {name}")) for name in targets]
            for name, p in zip(targets, patches):
                mocks[name] = p.start()
            try:
                dash.start(0.0)
                for k in range(30):
                    dash.update(frames[(k // 4) % 3], k * 0.4)
                    dash.snapshot()
                dash.stop()
                dash.snapshot()
                dash.reset()
            finally:
                for p in patches:
                    p.stop()
            mocks.update({f"Path.{k}": v for k, v in path_mocks.items()})
        self.assertEqual({k: m.call_count for k, m in mocks.items() if m.call_count}, {})
        self.assertIs(io.open, open)
        self.assertTrue(callable(os.open) and callable(shutil.copyfile) and callable(tempfile.mkstemp))

    def test_frame_not_kept(self):
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        dash.start(0.0)
        f = lab_bars("lab_4160")
        ref = weakref.ref(f)
        dash.update(f, 0.0)
        dash.update(f, 0.5)
        self.assertEqual(dash.snapshot().exp, 4160)
        del f
        gc.collect()
        self.assertIsNone(ref())

    def test_memory_bounded(self):
        # review MINOR-4: the growth over 2N updates must not exceed the growth over N by more than 2 KB, i.e. under
        # about 5 bytes per update: a list that keeps even one pointer (8 bytes) per update fails
        n = 400
        dash = ds.DashboardStats(vitals=LAB_VITALS)
        frames = [lab_bars("lab_4160"), lab_bars("lab_25910")]
        dash.start(0.0)
        t = 0.0

        def run(count):
            nonlocal t
            for k in range(count):
                dash.update(frames[(k // 50) % 2], t)    # every update reads the status bar
                dash.snapshot()
                t += 0.4

        def traced():
            gc.collect()
            return tracemalloc.get_traced_memory()[0]
        tracemalloc.start()
        try:
            run(100)                                     # warm-up
            base = traced()
            run(n)
            grown_n = traced() - base
            run(n)
            grown_2n = traced() - base
        finally:
            tracemalloc.stop()
        self.assertLess(grown_2n - grown_n, 2048, f"N: {grown_n} bytes, 2N: {grown_2n} bytes")
        self.assertLess(grown_2n, 64 * 1024)
        self.assertEqual(dash.snapshot().exp_reads, 100 + 2 * n)


class TestConcurrency(unittest.TestCase):
    def test_snapshots_while_updating(self):
        dash = ds.DashboardStats(vitals=PERION_VITALS)
        frames = [perion(n) for n in ("hp0", "hp_dark_flash", "hp_drain_anim", "many_monsters")]
        dash.start(0.0)
        done, errors, count = threading.Event(), [], [0]

        def ui():                                        # checks every snapshot inline (keeps none: bounded)
            prev = 0.0
            try:
                while not done.is_set():
                    s = dash.snapshot()
                    assert isinstance(s, ds.DashboardSnapshot) and s.state == "running", s
                    assert s.session_s >= prev, (s.session_s, prev)
                    rng = s.exp_gained_range
                    assert rng is None or rng[1] is None or rng[0] <= rng[1], rng
                    assert s.exp_gained is None or rng == (s.exp_gained, s.exp_gained), s
                    prev = s.session_s
                    count[0] += 1
                    time.sleep(0.0005)                   # a UI polls; a busy loop would only starve the loop of the GIL
            except Exception as e:                       # reported below
                errors.append(e)
        th = threading.Thread(target=ui)
        th.start()
        try:
            for k in range(200):
                dash.update(frames[min(3, k // 50)], k * 0.35)
        finally:
            done.set()
            th.join(10)
        self.assertEqual(errors, [])
        self.assertGreater(count[0], 10)
        s = dash.snapshot()
        self.assertEqual((s.exp_gained, s.levels_gained, s.level), ((840 - 827) + 26 + (77 - 26), 1, 9))

    def test_stop_and_reset_from_another_thread(self):
        dash = ds.DashboardStats(vitals=PERION_VITALS)
        f = perion("hp0")
        dash.start(0.0)
        th = threading.Thread(target=lambda: [dash.stop(), dash.reset(), dash.start(50.0)])
        for k in range(40):
            if k == 20:
                th.start()
            dash.update(f, k * 0.35)
        th.join(10)
        self.assertEqual(dash.snapshot().state, "running")

    def race(self, interrupt):
        """An update blocked inside the status-bar reader while another thread calls `interrupt(dash)`."""
        class Blocking:
            def __init__(self):
                self.entered, self.release = threading.Event(), threading.Event()

            def read(self, frame):
                self.entered.set()
                if not self.release.wait(10):
                    raise TimeoutError("not released")
                return stats.StatsReading(4160, 5, 100, Status.OK, "")
        reader = Blocking()
        dash = ds.DashboardStats(reader=reader, vitals=LAB_VITALS)
        f = lab_bars("lab_4160")
        dash.start(0.0)
        result = []
        th = threading.Thread(target=lambda: result.append(dash.update(f, 0.0)))
        th.start()
        try:
            self.assertTrue(reader.entered.wait(10))
            interrupt(dash)
        finally:
            reader.release.set()
            th.join(10)
        return result, dash.snapshot()

    def test_update_racing_a_stop_is_discarded(self):
        # review MINOR-3: deterministic; pinned by the state check
        result, s = self.race(lambda d: d.stop())
        self.assertEqual((result, s.state, s.exp_reads, s.hp_pct, s.hp_status), ([False], "stopped", 0, None, None))

    def test_update_racing_a_restart_is_discarded(self):
        # review MINOR-3: deterministic; only the session generation check tells the old session's update apart
        result, s = self.race(lambda d: d.start(0.0))
        self.assertEqual((result, s.state, s.exp_reads, s.hp_pct, s.hp_status), ([False], "running", 0, None, None))


def measure_cost(dash, frames, n, dt):
    """Wall ms of every update() call (dt below the read interval mixes updates with and without a status-bar read)."""
    reads, plain = [], []
    dash.start(0.0)
    for k in range(n):
        before = dash.snapshot().exp_reads
        t0 = time.perf_counter()
        dash.update(frames[k % len(frames)], k * dt)
        ms = (time.perf_counter() - t0) * 1000
        (reads if dash.snapshot().exp_reads > before else plain).append(ms)
    return reads, plain


class TestCost(unittest.TestCase):
    def test_cost_per_update(self):
        """CPU-only cost on the fixtures, printed for the report; asserts only that the hook measured each read."""
        lines = []
        for label, vitals, frames in (
                ("1366x768 real", PERION_VITALS, [perion(n) for n in ("hp0", "hp_dark_flash", "many_monsters")]),
                ("800x600 lab", LAB_VITALS, [lab_bars("lab_4160"), lab_bars("lab_25910")])):
            dash = ds.DashboardStats(vitals=vitals)
            measure_cost(dash, frames, 30, 0.1)                       # warm-up, not measured
            prof = dash.profiler = StageProfiler()
            reads, plain = measure_cost(dash, frames, 600, 0.1)       # a 10 Hz loop: about every 3rd update reads
            st = prof.summary()["stages"]
            self.assertEqual(st[ds.STAGE_VITALS]["calls"], 600)
            self.assertEqual(st[ds.STAGE_EXP]["calls"], len(reads))

            def q(v):
                v = sorted(v)
                return f"median {statistics.median(v):.3f} p95 {v[int(0.95 * (len(v) - 1))]:.3f} max {v[-1]:.3f}"
            lines.append(f"{label}: update with status-bar read ({len(reads)}) ms {q(reads)}; HP/MP only "
                         f"({len(plain)}) ms {q(plain)}; stage CPU ms/call: hp/mp "
                         f"{st[ds.STAGE_VITALS]['cpu_ms_per_call']}, exp/level {st[ds.STAGE_EXP]['cpu_ms_per_call']}")
        snaps = []
        for _ in range(1000):
            t0 = time.perf_counter()
            dash.snapshot()
            snaps.append((time.perf_counter() - t0) * 1000)
        lines.append(f"snapshot() ms {q(snaps)}")
        print("\n" + "\n".join(lines), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
