"""D-4 (owner, 2026-12-12): live cumulative session statistics through a whole session of up to 5 hours.

Offline replays through the dashboards' provider (msbot.dashboard_stats.DashboardStats and its ExpTracker), driven the
way the app drives it (msbot.ui.dashboard_commands): one update every FEED_S (the host's 4 Hz timer), the status bar
read about 3 times a second by the provider's own rate limit (5 h = about 54,000 readings), a frame taken while the
game is NOT in front given as None (the host's B2 rule). Readings come from a stand-in reader with a known truth
(gross EXP, level-ups), so every figure can be checked against it:
- the owner's example: 200,000 EXP in hour 1 + 220,000 in hour 2 -> 420,000 exact, 210,000 per hour, 2 h; with
  level-ups the same session is a narrow range that holds 420,000 (the readings do not pin a requirement exactly);
- a scripted 5-hour session, the game in front only 6 s after Start (owner decision O-1: the first reading is the
  baseline, exact from there): level-ups, deaths, short unread stretches (<= GAP_MAX_S: exact), focus pauses with
  nothing changing (temporarily "at least", exact again on the next read), and the breaks that really happen: a kill
  landing after the focus pause began, a death while paused, a menu over the status bar while fighting, a kill +
  death in one pause, and a level-up while paused (the EXP the lower bound misses, beyond the few EXP a level-up's
  requirement leaves open). After a break the EXP stays "at least" for the session; the level count stays exact
  where the EXP proves it, and unknown from the hidden level-up on;
- bounded state: no growth of the provider's traced memory from hour 1 to hour 5, a flat cost per update.
The tracker's stated assumptions (S1-S6, msbot/perception/stats.py) hold in these sessions; they are synthetic, not
recorded (no recorded session is longer than 30 minutes)."""
import sys
import time
import tracemalloc
import unittest

import numpy as np

from msbot.perception import stats
from tests.test_dashboard_stats import FRAME, synthetic

FEED_S = 0.25          # msbot.ui.dashboard_commands.FEED_MS
HOUR = 3600.0
CHECK_S = 60.0         # a check of the figures every minute (the app logs them every LOG_S = 60 s)


def need_table(base, level0, growth=1.06):
    """A requirement table growing 6 % per level (REQ_GROWTH_PCT 2 % holds; Cosmic's ExpTable grows >= 5.4 %)."""
    return lambda level: int(base * growth ** (level - level0))


class Character:
    """The truth: EXP, level, gross EXP and level-ups since the session began. The client rounds the percentage
    (recorded: 77 of 1,242 shows 6.20), capped at 99.99."""

    def __init__(self, need, level, exp):
        self.need, self.level, self.exp, self.gross, self.ups = need, level, exp, 0, 0

    def kill(self, gain):
        self.gross += gain
        self.exp += gain
        if self.exp >= self.need(self.level):         # one kill never gains a whole level here
            self.exp -= self.need(self.level)
            self.level += 1
            self.ups += 1

    def die(self):
        self.exp = max(0, self.exp - self.need(self.level) // 10)     # Cosmic: need / 10, or all the EXP when less

    @property
    def pct_h(self):
        n = self.need(self.level)
        return min(9999, (self.exp * 20000 + n) // (2 * n))

    def shown(self):
        return self.exp, self.pct_h, self.level


class Host:
    """The app's feed: update(frame or None, t) every FEED_S; snapshot(now) as the page reads it."""

    def __init__(self, character):
        self.dash, self.fake = synthetic()
        self.ch = character
        self.k = 0
        self.dash.start(0.0)

    @property
    def t(self):
        return self.k * FEED_S

    def feed(self, readable=True, front=True):
        """One host tick: the game in front (front) and its EXP text readable (readable), else unread."""
        self.fake.value = self.ch.shown() if readable and front else None
        self.dash.update(FRAME if front else None, self.t)
        self.k += 1

    def snap(self):
        return self.dash.snapshot(now=(self.k - 1) * FEED_S)


def assert_truth(test, s, ch, where):
    """Never a figure that contradicts the truth: an exact figure is the truth, a lower bound is never above it, an
    upper bound never below it; EXP/hour is the same figure per hour of session time."""
    lo, hi = s.exp_gained_range
    test.assertLessEqual(lo, ch.gross, where)
    if hi is not None:
        test.assertGreaterEqual(hi, ch.gross, where)
    if s.exp_gained is not None:
        test.assertEqual(s.exp_gained, ch.gross, where)
        test.assertEqual(s.exp_gained_range, (ch.gross, ch.gross), where)
    test.assertLessEqual(s.levels_gained_min, ch.ups, where)
    if s.levels_gained is not None:
        test.assertEqual(s.levels_gained, ch.ups, where)
    rate = s.exp_per_hour_range
    test.assertEqual(rate, (lo * 3600 / s.session_s, None if hi is None else hi * 3600 / s.session_s), where)
    test.assertEqual(s.exp_per_hour, None if s.exp_gained is None else s.exp_gained * 3600 / s.session_s, where)
    test.assertEqual(s.partial, hi is None, where)


class TestOwnerExample(unittest.TestCase):
    """200,000 EXP in hour 1 + 220,000 in hour 2: EXP gained 420,000, EXP/hour 210,000, duration 2 h."""

    def run_two_hours(self, need, level, exp):
        ch = Character(need, level, exp)
        host = Host(ch)
        # hour 2's kills leave 100 s free (4791-4891 s) for a 60 s focus pause: the paused bot kills nothing
        kills = [(1.8 + 3.6 * i, 200) for i in range(1000)] + \
            [(HOUR + 1.8 + 3.5 * i + (100 if i >= 340 else 0), 220) for i in range(1000)]
        unread = {int((97.0 * m + 11) / FEED_S) + j for m in range(74) for j in range(1 + m % 16)}   # 0.25-4 s each
        pause = range(int(4810 / FEED_S), int(4870 / FEED_S))          # 60 s with the game not in front, bot paused
        seen, i = {}, 0
        while host.t <= 2 * HOUR:
            while i < len(kills) and kills[i][0] <= host.t:
                ch.kill(kills[i][1])
                i += 1
            host.feed(readable=host.k not in unread, front=host.k not in pause)
            if host.k - 1 in (int(HOUR / FEED_S), int(4860 / FEED_S), int(2 * HOUR / FEED_S)):
                seen[(host.k - 1) * FEED_S] = (host.snap(), ch.gross, ch.ups)
        return seen

    def test_without_level_up_exact(self):
        seen = self.run_two_hours(lambda level: 5_000_000, 70, 1_000_000)
        s, gross, _ = seen[HOUR]
        self.assertEqual((s.exp_gained, s.exp_per_hour, s.session_s, s.partial), (200_000, 200_000.0, HOUR, False))
        s, _, _ = seen[4860.0]                           # 50 s into the pause: unknown since, "at least", not latched
        self.assertEqual((s.partial, s.exp_gained, s.levels_gained), (True, None, None))
        self.assertIn("EXP not read for the last", s.unresolved)
        s, gross, ups = seen[2 * HOUR]
        self.assertEqual((gross, ups), (420_000, 0))
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.exp_per_hour), (420_000, (420_000, 420_000), 210_000.0))
        self.assertEqual((s.session_s, s.levels_gained, s.levels_gained_min, s.partial), (2 * HOUR, 0, 0, False))
        self.assertGreater(s.exp_reads, 21_500)          # about 3 Hz over 2 h (less the 60 s pause: read, unread)

    def test_with_level_ups_a_narrow_range(self):
        # the same kills from level 40 (need about 107,000): 3 level-ups. Each level-up's requirement is known only
        # within the bounds the readings allow, so the figure is a range that holds 420,000 (never a made-up number)
        seen = self.run_two_hours(need_table(80_000, 35), 40, 10_000)
        s, gross, ups = seen[2 * HOUR]
        self.assertEqual((gross, ups), (420_000, 3))
        lo, hi = s.exp_gained_range
        self.assertTrue(lo <= 420_000 <= hi, (lo, hi))
        self.assertLessEqual(hi - lo, 3 * 20, (lo, hi))  # a few EXP per level-up
        self.assertEqual((s.levels_gained, s.partial, s.session_s), (3, False, 2 * HOUR))
        self.assertEqual(s.exp_per_hour_range, (lo / 2, hi / 2))
        print(f"\nowner's example with 3 level-ups: {lo:,}-{hi:,} (width {hi - lo})", file=sys.stderr)


class FiveHours:
    """A scripted 5-hour session from level 35 (need 60,000, +6 % per level). The game comes to the front 6 s after
    Start (owner decision O-1: the first reading is the baseline, the figures exact from it). The bot kills every
    2.2-3.8 s for 150-260 EXP (about 225,000 EXP/hour), never on a check or in the 1.5 s before it. A scripted event
    waits until the character is between 20 % and 90 % of its level (no level-up hides inside an event, a death is
    decided at once; except the level-up pause), neither starts nor ends within 8 s of a check (a check never falls on
    an edge of the GAP_MAX_S rules), and a focus pause starts 1.5 s or more after the last kill (its value confirmed
    before the game goes away):
    - short unread stretches (the EXP text not read while the bot fights): 0.5-4 s, <= GAP_MAX_S: exact. One is
      scheduled every 5 min; one that cannot start within a minute of its time is dropped;
    - focus pauses (the game not in front: frame None, the bot sends nothing): EXP unchanged unless scripted. The last
      one hides a level-up (review MINOR-1 c: a gain of over a whole level lands while the game is away; the step
      after it is a fall): the levels are unknown from then on;
    - deaths (need / 10, as in Cosmic: LEVELUP_DROP_H) while the bot runs: no kill 6.5 s before or 8 s after (the
      respawn)."""

    AWAY_AT_START = 6.0
    PAUSES = [(1190, 30, None), (3000, 4, None), (4990, 600, None), (8000, 20, "kill"), (11000, 45, "death"),
              (16000, 40, "kill+death"), (17000, 100, None), (17200, 30, "level-up")]
    MENU = (14000, 30)                                    # a menu over the status bar while the bot fights: a break
    DEATHS = (2500, 12700)

    def __init__(self, seed=20261212):
        self.rng = np.random.default_rng(seed)
        self.ch = Character(need_table(60_000, 35), 35, 18_000)
        self.host = Host(self.ch)
        events = [(t, "pause", (n, what)) for t, n, what in self.PAUSES] + [(self.MENU[0], "menu", (self.MENU[1],))]
        events += [(t, "death", ()) for t in self.DEATHS] + [(300.0 * m + 37, "unread", ()) for m in range(1, 60)]
        self.pending = sorted(events, key=lambda e: e[0])
        self.away = (0.0, self.AWAY_AT_START)             # (since, until): the game not in front
        self.menu = None                                  # (since, until): the EXP text covered, the bot fighting
        self.unread_until = -1.0
        self.unread_n = 0                                 # short unread stretches that happened
        self.death_due = False
        self.free_from = 0.0                              # events are at least 10 s apart (never merged)
        self.timed = []                                   # (t, "kill" | "death") inside the current pause
        self.next_kill, self.last_kill, self.quiet_until = self.AWAY_AT_START + 1.0, -99.0, -1.0
        self.breaks_from = None                           # the first break ends here: lower bounds from then on
        self.levels_from = None                           # the hidden level-up's pause ends here: levels unknown
        self.paused_gain = 0                              # gross EXP gained in the current pause
        self.hidden = 0                                   # gross EXP a death took back inside an unread stretch
        self.hidden_up = 0                                # gross EXP of the level-up hidden in a pause

    @staticmethod
    def near_check(t, margin=8.0):
        return t % CHECK_S > CHECK_S - margin or t % CHECK_S < margin

    def busy(self, t):
        return (self.away and t < self.away[1]) or (self.menu and t < self.menu[1]) or t < self.unread_until \
            or self.death_due

    def start_event(self, t):
        while self.pending and self.pending[0][1] == "unread" and self.pending[0][0] < t - CHECK_S:
            self.pending.pop(0)                           # a short unread stretch long overdue (a pause took its time)
        if not self.pending or self.pending[0][0] > t or self.busy(t) or t < self.free_from:
            return
        _, kind, arg = self.pending[0]
        if not (kind == "pause" and arg[1] == "level-up" or 2000 <= self.ch.pct_h <= 9000):
            return
        n = float(self.rng.uniform(0.5, 4.0)) if kind == "unread" else (arg[0] if arg else 0.0)
        if self.near_check(t) or self.near_check(t + n):
            return
        if kind == "pause" and t - self.last_kill < 1.5:
            return                                        # the last kill read and confirmed before the game goes away
        self.pending.pop(0)
        self.free_from = t + n + 10.0
        if kind == "unread":
            self.unread_until = t + n
            self.unread_n += 1
        elif kind == "menu":
            self.menu = (t, t + n)
            self.breaks_from = self.breaks_from or t + n
        elif kind == "death":
            self.death_due = True                         # no kill now; the death once the last kill is 6.5 s old
        else:
            what = arg[1]
            self.away, self.paused_gain = (t, t + n), 0
            self.next_kill = max(self.next_kill, t + n + 1.0)     # the bot attacks again after the game is back
            if what is not None:
                self.breaks_from = self.breaks_from or t + n
            if what in ("kill", "kill+death"):
                self.timed.append((t + 0.5, "kill"))      # the bot's last attack lands after the pause began
            if what in ("death", "kill+death"):
                self.timed.append((t + n / 2, "death"))   # monsters keep hitting the paused character
            if what == "level-up":
                self.levels_from = t + n
                self.timed.append((t + n / 2, "level-up"))    # a gain across the level's end, hidden by the pause

    def tick(self):
        t = self.host.t
        self.start_event(t)
        front = not (self.away and t < self.away[1])
        for when, what in [e for e in self.timed if e[0] <= t]:
            self.timed.remove((when, what))
            if what == "kill":
                self.ch.kill(200)
                self.paused_gain += 200
            elif what == "level-up":                      # the rest of the level + 300: 300 [~0.2%] at the next one
                self.hidden_up = self.ch.need(self.ch.level) - self.ch.exp + 300
                self.ch.kill(self.hidden_up)
            else:
                before = self.ch.exp
                self.ch.die()
                self.hidden += min(self.paused_gain, before - self.ch.exp)
        if self.death_due and t - self.last_kill >= 6.5 and not self.near_check(t, 3.0):
            self.ch.die()
            self.death_due, self.quiet_until = False, t + 8.0
        if front and not self.death_due and t >= max(self.next_kill, self.quiet_until) \
                and 0.5 <= t % CHECK_S <= CHECK_S - 1.5:
            self.ch.kill(int(self.rng.integers(150, 261)))
            self.last_kill, self.next_kill = t, t + float(self.rng.uniform(2.2, 3.8))
        covered = self.menu is not None and t < self.menu[1]
        self.host.feed(readable=t >= self.unread_until and not covered, front=front)

    def unread_since(self, t):
        """How long the EXP text has been unread at t by a pause or the menu (0: read)."""
        for span in (self.away, self.menu):
            if span and span[0] <= t < span[1]:
                return t - span[0]
        return 0.0


def provider_memory():
    """Bytes currently allocated by the provider's own code (traced), not by this test's harness."""
    snap = tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, "*dashboard_stats.py"),
                                                      tracemalloc.Filter(True, "*perception*stats.py")])
    return sum(st.size for st in snap.statistics("filename"))


class TestFiveHourSession(unittest.TestCase):
    def test_five_hours(self):
        sim = FiveHours()
        host, ch = sim.host, sim.ch
        n = int(5 * HOUR / FEED_S) + 1
        tick_ms = np.zeros(n)                             # preallocated: the harness adds nothing while traced
        lows = np.zeros(int(5 * HOUR / CHECK_S) + 1, np.int64)
        mem, width, levels_lost = {}, 0, 0
        tracemalloc.start()
        try:
            for k in range(n):
                t0 = time.perf_counter()
                sim.tick()
                tick_ms[k] = (time.perf_counter() - t0) * 1000
                t = k * FEED_S
                if t % CHECK_S:
                    continue
                s = host.snap()
                where = f"t={t:.0f} s"
                if t == 0:                                # the game not in front yet: nothing read, all unknown
                    self.assertEqual((s.unknown, s.exp_gained_range, s.levels_gained_min), (True, None, None))
                    continue
                assert_truth(self, s, ch, where)
                lows[int(t / CHECK_S)] = s.exp_gained_range[0]
                temporary = sim.unread_since(t) > GAP_S + 1.0
                latched = sim.breaks_from is not None and t >= sim.breaks_from
                self.assertEqual(s.partial, temporary or latched, where)     # O-1: exact from the first reading
                if not s.partial:
                    width = max(width, s.exp_gained_range[1] - s.exp_gained_range[0])
                if temporary:
                    self.assertIn("EXP not read for the last", s.unresolved, where)
                elif sim.levels_from is not None and t >= sim.levels_from:     # the hidden level-up: unknown since
                    self.assertEqual((s.levels_gained, s.levels_gained_min), (None, ch.ups - 1), where)
                    levels_lost += 1
                else:                                     # a break that kept the level keeps the count exact
                    self.assertEqual((s.levels_gained, s.levels_gained_min), (ch.ups, ch.ups), where)
                if t in (HOUR, 5 * HOUR):
                    mem[t] = provider_memory()
        finally:
            tracemalloc.stop()
        s = host.snap()
        self.assertEqual([e for e in sim.pending if e[1] != "unread"], [])     # every scripted event happened
        self.assertGreaterEqual(sim.unread_n, 30)
        self.assertEqual(s.session_s, 5 * HOUR)
        self.assertTrue(53_900 <= s.exp_reads <= 54_100, s.exp_reads)
        self.assertGreaterEqual(ch.ups, 10)
        self.assertEqual((s.partial, s.exp_gained, s.levels_gained, s.levels_gained_min),
                         (True, None, None, ch.ups - 1))
        self.assertGreater(levels_lost, 0)
        lo = s.exp_gained_range[0]
        self.assertEqual(sim.hidden, 200)                 # the kill + death in one pause: hidden from the readings
        self.assertGreater(sim.hidden_up, 0)              # the level-up in a pause: its fall counts nothing
        missed = sim.hidden + sim.hidden_up
        self.assertLessEqual(lo, ch.gross - missed)       # the lower bound misses at least that ...
        self.assertLess(ch.gross - lo, missed + 10 * ch.ups)    # ... and otherwise only a few EXP per level-up
        # live through the whole session: the bound never falls, and it rises in every 11 minutes (a pause holds 10)
        self.assertTrue((np.diff(lows[1:]) >= 0).all())
        self.assertTrue(all(lows[k + 11] > lows[k] for k in range(1, len(lows) - 11)))
        grown = mem[5 * HOUR] - mem[HOUR]
        self.assertLessEqual(grown, 1024, f"the provider's traced memory grew {grown} bytes from hour 1 to hour 5")
        per_hour = [float(np.median(tick_ms[h * int(HOUR / FEED_S):(h + 1) * int(HOUR / FEED_S)])) for h in range(5)]
        self.assertLess(per_hour[4], 2 * per_hour[0] + 0.05, per_hour)
        print(f"\n5 h: {ch.ups} level-ups ({levels_lost} checks with the levels unknown after the hidden one), "
              f"{sim.unread_n} short unread stretches, gross {ch.gross:,}, shown at least {lo:,} (a death in a pause "
              f"hid {sim.hidden}, the hidden level-up {sim.hidden_up:,}); widest range before the first break "
              f"{width}; reads {s.exp_reads:,}; the provider's traced memory hour 1 -> 5 {grown:+d} bytes "
              f"({mem[HOUR]:,} at hour 1); "
              f"median ms per tick by hour {', '.join(f'{m:.4f}' for m in per_hour)} (traced)", file=sys.stderr)


GAP_S = stats.GAP_MAX_S


if __name__ == "__main__":
    unittest.main()
