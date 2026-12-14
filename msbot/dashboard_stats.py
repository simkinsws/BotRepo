"""Data layer of the V1 Dashboard and Mini Dashboard (F-15, roadmap M8). UI-framework independent: no UI, no host.

`DashboardStats` turns the game frames the host's loop already has into one immutable `DashboardSnapshot`:
- HP % and MP %: the existing vitals reader (`perception.vitals.bar_percent`, the customer's calibrated bar regions),
  on every update, as the perception engine reads them;
- current level, current EXP and EXP %, GROSS session EXP gained, EXP/hour, levels gained: the R5 status-bar reader
  (`perception.stats.StatsReader`) and its `ExpTracker`, read at most every EXP_READ_INTERVAL_S.
Every figure is passed on exactly as the tracker reports it: exact, a range, or partial (a lower bound). Nothing is
estimated here; an unknown value is None, never 0. The only rules added are the two ends of the session the tracker
cannot see (see `snapshot`). Mesos are NOT read (optional F-15 item, not implemented: they are not on the status bar).

Threads: one loop thread calls update(); any thread may call snapshot() while it runs (the readers work outside the
state lock, so a snapshot never waits for a frame to be read). start / stop / reset may come from any thread. A UI
polls snapshot() at most about 10 Hz and never spins on it: a spinning thread starves the loop of the GIL.
Privacy and memory: a frame is read in RAM and no reference to it is kept after update() returns; nothing is written
to disk; the state is a fixed set of numbers (the optional profiler keeps its own bounded samples)."""
import logging
import threading
from dataclasses import dataclass

import numpy as np

from .config import VitalsConfig
from .observation import Status
from .perception.stats import GAP_MAX_S, SERVER_DATA_CLIENTS, ExpTracker, StatsReader, StatsReading
from .perception.vitals import bar_percent

log = logging.getLogger(__name__)

EXP_READ_INTERVAL_S = 1 / 3   # EXP / level reads: about 3 Hz, the rate of R5's replay evidence (3 Hz: 41 / 41 sessions
                              # identical; 1 Hz: 40 / 41). The tracker needs >= 1 Hz (a value needs 2 readings)
STAGE_VITALS = "dashboard: hp/mp"       # optional profiler stages (msbot.stage_profile.StageProfiler)
STAGE_EXP = "dashboard: exp/level"
IDLE, RUNNING, STOPPED = "idle", "running", "stopped"


def _count(attacks):
    """A run's count of sent attack bursts: an int >= 0, else None (unknown; a bool, a negative or a float too)."""
    return attacks if isinstance(attacks, int) and not isinstance(attacks, bool) and attacks >= 0 else None


@dataclass(frozen=True)
class DashboardSnapshot:
    """One immutable view of the session. None = unknown (never shown as 0). A range (lo, hi) holds the true figure;
    hi None = partial, only the lower bound is known."""
    state: str                        # "idle" (before start / after reset), "running", "stopped"
    session_s: float | None           # session duration: start(now) -> the latest update (or snapshot's now; frozen
                                      # at stop). None while idle
    hp_pct: float | None              # HP % of the latest update; None when unreadable or not calibrated
    mp_pct: float | None
    hp_status: Status | None          # why: OK, NOT_CONFIGURED, EMPTY_OR_MISALIGNED (e.g. the damage animation), ...
    mp_status: Status | None          # None before the first update
    level: int | None                 # current level: the latest level read on the current EXP value (display only)
    exp: int | None                   # current EXP value and EXP % (the latest CONFIRMED status-bar value)
    exp_pct: float | None
    exp_gained: int | None            # GROSS session EXP (a death's loss never deducted), only when EXACT
    exp_gained_range: tuple | None    # (lo, hi): lo <= gross EXP <= hi; hi None while partial
    exp_per_hour: float | None        # exp_gained per hour of session_s, only when exact
    exp_per_hour_range: tuple | None  # exp_gained_range per hour of session_s (hi None while partial)
    levels_gained: int | None         # level-ups, only when every step's level change is determined (also after a
                                      # break whose EXP proves the level unchanged: ExpTracker); None while an end
                                      # rule applies
    levels_gained_min: int | None     # level-ups the EXP establishes: a lower bound (= levels_gained when that is given)
    unknown: bool                     # no confirmed EXP reading in this session yet: no EXP figure at all
    partial: bool                     # only lower bounds: a stretch was not accounted. Not latched (it can clear)
    excluded: int                     # tracker steps not (fully) accounted
    unresolved: str | None            # the latest reason recorded (an open fall, a step not accounted, an end rule).
                                      # It can be set while exp_gained is exact (e.g. an impossible value was skipped):
                                      # never infer exactness from it; use exp_gained / partial
    exp_reads: int                    # status-bar reads in this session (rate-limited)
    exp_reads_ok: int                 # ... of which gave the EXP and the percentage
    read_errors: int                  # reader exceptions (contained: that value reads None)


class DashboardStats:
    """Session figures for the dashboard. Host contract: start(now, attacks) when the session starts (a new start, or
    reset(), at every character change: another character reads like a death or a level-up); update(frame, now,
    attacks) with every loop frame (BGR ndarray of the game client; at least 1 Hz); snapshot() from any thread, at most
    about 10 Hz, never in a spinning loop; stop(now, attacks) at the end. `now` is the host's monotonic clock in
    seconds, the same for every call; `attacks` the run's attack bursts sent so far, None when unknown. `vitals` is the
    customer's calibration (`config.VitalsConfig`); without it HP / MP read NOT_CONFIGURED."""

    def __init__(self, vitals=None, reader=None, confirm=2, exp_interval_s=EXP_READ_INTERVAL_S, profiler=None):
        self.vitals = vitals if vitals is not None else VitalsConfig()
        self.profiler = profiler          # optional msbot.stage_profile.StageProfiler: measurement only
        self.exp_interval_s = exp_interval_s
        self._reader = reader if reader is not None else StatsReader()
        self._tracker = ExpTracker(confirm)
        self._update_lock = threading.Lock()   # one update at a time (the reader keeps its label positions)
        self._lock = threading.Lock()          # the session state (update writes it, snapshot reads it)
        self._gen = 0
        self._clear()

    # ------------------------------------------------------------------------------------------------ control
    def _clear(self, client=None):
        self._gen += 1                    # an update still reading for the old session is discarded
        self._state = IDLE
        self._t_start = self._t_first = self._t_last = self._t_stop = self._next_exp = None
        self._hp = self._mp = self._hp_status = self._mp_status = None
        self._run_key = self._run_front = self._late = None
        self._front_s, self._front = 0.0, False   # O-1: time with frames before the first EXP value; the last frame
        # the latest update (or the stop) at which an attack burst may have been sent (the count changed, or was
        # unknown), the run's count then (start(): its count at the start), and how the start-side counting began
        self._atk_t, self._atk_n, self._atk_why = None, 0, None
        self._errors = 0
        self._tracker.reset(client, keep=False)

    def start(self, now, attacks=None, client=None):
        """A new session at `now` (clears the previous one). `attacks`: the run's attack bursts sent so far at `now`
        (a Reset during a run: its count then); the session counts bursts from it. None, or not an int >= 0: 0 (any
        count above it then reads as a burst: conservative). `client` (0.1.7): the game client of the session
        (msbot.client); None or Cosmic: as before; another (Classic): the EXP tracker assumes no Cosmic EXP rule
        (perception.stats.ExpTracker) - logged."""
        attacks = _count(attacks)
        if client not in SERVER_DATA_CLIENTS:
            log.info("session EXP: the death / level-up rules are Cosmic data, not verified for the %s client - "
                     "after a fall the EXP is a lower bound and the levels gained unknown", client)
        with self._lock:
            self._clear(client)
            self._state = RUNNING
            self._t_start = self._t_last = self._next_exp = float(now)
            self._atk_n = 0 if attacks is None else attacks

    def stop(self, now=None, attacks=None):
        """End of the session: the figures stay, the duration is frozen at `now` (default: the latest update).
        `attacks`: the run's final count of sent bursts, by update's rule (None = unknown: a burst may have been sent
        up to the stop)."""
        attacks = _count(attacks)
        with self._lock:
            if self._state == RUNNING:
                self._t_stop = self._t_last if now is None else max(float(now), self._t_last)
                self._state = STOPPED
                self._attacked(self._t_stop, attacks)

    def _attacked(self, t, attacks):
        """Under the lock: an update (or the stop) at `t` with the run's count `attacks` (None = unknown). A count that
        changed, or is unknown, means a burst may have been sent since the previous one (a count that fell is no loop's
        own count: the same, conservative); its time is kept."""
        if attacks is None or attacks != self._atk_n:
            if self._atk_t is None:
                self._atk_why = ("after an attack burst may have been sent" if attacks is not None else
                                 "with the bot's attack count unknown")
            self._atk_t = t
            if attacks is not None:
                self._atk_n = attacks

    def reset(self):
        """Back to idle: every figure unknown until the next start()."""
        with self._lock:
            self._clear()

    # ------------------------------------------------------------------------------------------------ reading
    def update(self, frame, now, attacks=None):
        """Read one frame: HP / MP always, the status bar when EXP_READ_INTERVAL_S has passed. False when ignored (not
        running, or `now` earlier than the previous update). The frame is not kept. `attacks`: the run's attack bursts
        sent so far (an int >= 0, sampled after the frame was taken); None, or anything else, = unknown, counted as a
        burst that may have been sent (see `snapshot`)."""
        now, attacks = float(now), _count(attacks)
        with self._update_lock:
            with self._lock:
                if self._state != RUNNING or now < self._t_last:
                    return False
                gen, read_exp = self._gen, now >= self._next_exp
                if read_exp:                       # about 3 Hz; after a stall one read, then the rate again
                    self._next_exp += self.exp_interval_s
                    if self._next_exp <= now:
                        self._next_exp = now + self.exp_interval_s
            usable = isinstance(frame, np.ndarray) and frame.ndim == 3
            errors = []
            vit = self._read_vitals(frame if usable else None, errors)
            reading = self._read_exp(frame if usable else None, errors) if read_exp else None
            with self._lock:
                if self._gen != gen or self._state != RUNNING:
                    return False                   # stopped or restarted meanwhile
                first_error = bool(errors) and self._errors == 0
                self._errors += len(errors)
                self._attacked(now, attacks)
                if self._t_first is None:
                    self._t_first = now                # the session's first update: the start-side rule counts from it
                elif self._late is None and self._atk_t is not None and (usable or self._front):
                    self._front_s += now - self._t_last    # before the first EXP value, after a burst may have been
                                                           # sent (this gap included), with a frame at either end
                self._front = usable
                self._t_last = max(self._t_last, now)
                (self._hp, self._hp_status), (self._mp, self._mp_status) = vit
                if reading is not None:
                    self._feed(now, reading)
            if first_error:                        # once per session; every failure is counted in read_errors
                log.warning("dashboard read failed (counted, value unknown): %s", errors[0])
            return True

    def _timed(self):
        prof = self.profiler
        return (prof, prof.start()) if prof is not None else (None, None)

    def _read_vitals(self, frame, errors):
        prof, tok = self._timed()
        try:
            out = []
            for kind, rect in (("hp", self.vitals.hp_rect), ("mp", self.vitals.mp_rect)):
                if frame is None:
                    out.append((None, Status.SKIPPED))
                    continue
                try:
                    obs, st, _ = bar_percent(frame, rect, kind, self.vitals.min_column_fraction)
                    out.append((None if obs is None else obs.percent, st))
                except Exception as e:             # a broken reader never stops the loop: that value is unknown
                    errors.append(f"{kind}: {type(e).__name__}: {e}")
                    out.append((None, Status.ERROR))
            return out
        finally:
            if tok is not None:
                prof.stop(STAGE_VITALS, tok)

    def _read_exp(self, frame, errors):
        prof, tok = self._timed()
        try:
            return self._reader.read(frame)        # None / unusable frame: an unread reading (counts as a failed read)
        except Exception as e:
            errors.append(f"status bar: {type(e).__name__}: {e}")
            return StatsReading(None, None, None, Status.ERROR, "reader failed")
        finally:
            if tok is not None:
                prof.stop(STAGE_EXP, tok)

    def _feed(self, now, reading):
        """Under the lock. The tracker gets every read, failed ones too (an unread reading before a fall is evidence).
        The run of identical values mirrors the tracker's candidate: its first read is when the accounting began, and
        the time with frames before it is the start value's `_late`."""
        if reading.exp is not None and reading.pct_h is not None:
            key = (reading.exp, reading.pct_h)
            if key != self._run_key:
                self._run_key, self._run_front = key, self._front_s
        self._tracker.update(now, reading)
        if self._late is None and self._tracker.start is not None:
            self._late = self._run_front

    # ------------------------------------------------------------------------------------------------ snapshot
    def snapshot(self, now=None):
        """The current figures (any thread). `now` (host clock) extends a running session's duration past the latest
        update. Passed on from the tracker unchanged, except at the two ends of the session it cannot see, where an
        unaccounted stretch over the tracker's own GAP_MAX_S makes the figures partial (lower bounds), never exact. The
        bot earns EXP only through the attack bursts it sends (update's `attacks`: the run's count of sent bursts; the
        basic attack, a skill and the jump attacks are all bursts), so both ends count only where a burst may have
        landed unmeasured (owner, 2026-12-13: the bound only where EXP may genuinely have been gained without being
        measured). An unknown count (None) always counts as a burst that may have been sent (conservative: the rules
        before 2026-12-13):
        - START (owner decision O-1, 2026-12-12, refined by the owner 2026-12-13): the session's EXP baseline is its
          FIRST VALID (confirmed) EXP reading, however long after start() it comes. A late first reading does not by
          itself make a figure a bound: time without a frame (the host gives None while the game is not in front, its
          B2 rule, and the bot sends no key then; or no update at all) counts nothing, and neither does time before the
          bot's first attack burst of the session (switching to the game, or waiting there, before the first
          reading). The bound stays only where, from the first update whose count differs from the one start() was
          given (0 at a run's start; the run's count at a Reset during it), or is unknown, frames reached the reader
          for more than GAP_MAX_S in total before the first read of the start value with the EXP bar unread (the game in
          front, e.g. a menu over the status bar, while the bot fights): gains then are unknown, for the whole
          session. The gap that ends at that first update counts whole (the burst may have been sent at its start); a
          gap between updates counts when a frame came at either end of it, and a frame given while the foreground is
          unknown counts as in front (all conservative). Neither the session duration (from start()) nor EXP per hour
          by it changes;
        - END: the current EXP value was last read more than GAP_MAX_S before the session's end (now, or the stop),
          AND the count changed, or was unknown, at an update (or at the stop: its final count) later than GAP_MAX_S
          before that last read (the margin: EXP of a burst sent just before the last read can show after it): gains
          since are unknown. With no burst
          since then the stale value is exact: no burst, no EXP. Not latched: it clears when the value is read again
          (as the tracker's own flag).
        RESIDUAL, not handled: a stretch of GAP_MAX_S or less at either end is taken as accounted. At the start there
        is no previous value, so a gain while frames came before the first read of the start value (or in the last
        GAP_MAX_S before the end) is missing from a figure shown as exact: an exact UNDER-count by that gain. A gain
        with no frame before the first reading (the game not in front, so the bot is paused; it can still happen, e.g.
        the bot's last attack landing after focus loss, or party or summon EXP) is before the baseline: outside the
        figure by O-1's definition. The count is sampled once per update, after its frame was taken, and dated at
        the frame's time: a burst can be dated up to that frame's age (plus the loop's own lag in counting it, one of
        its ticks) early, so the END margin is that much shorter; while running, a burst sent after the last update
        is not seen by the END rule until the next update (a stop takes the run's final count). After a Reset during a
        run, EXP of a burst sent just before the Reset that shows only after it, before the first reading, is before
        the baseline (O-1). EXP not earned by the bot's bursts (the player's own attacks, e.g. during a run that sends
        no attack; party or summon EXP) is seen by neither rule: an exact UNDER-count by it at either end."""
        with self._lock:
            if self._state == IDLE:
                return DashboardSnapshot(IDLE, None, None, None, None, None, None, None, None, None, None, None, None,
                                         None, None, True, False, 0, None, 0, 0, 0)
            if self._state == STOPPED:
                end = self._t_stop
            else:
                end = self._t_last if now is None else max(float(now), self._t_last)
            state, session = self._state, end - self._t_start
            s = self._tracker.summary(now=end)
            last_read = None if self._tracker.current is None else self._tracker.current[3]
            hp, mp, hps, mps, errors = self._hp, self._mp, self._hp_status, self._mp_status, self._errors
            late, atk_t, atk_why = self._late, self._atk_t, self._atk_why
        known = s.start is not None
        rng, exact, levels, partial = s.exp_gained_range, s.exp_gained, s.levels_gained, s.partial
        reasons = [s.unresolved] if s.unresolved else []
        if known:
            stale = end - last_read
            burst = atk_t is not None and atk_t > last_read - GAP_MAX_S     # may have landed after the last read
            ends = ([f"EXP bar unread for {late:.1f} s {atk_why}, before its first reading"]
                    if late > GAP_MAX_S else []) + \
                   ([f"EXP not read for the last {stale:.1f} s"] if stale > GAP_MAX_S and burst else [])
            if ends:
                rng, exact, levels, partial = (rng[0], None), None, None, True
                reasons += ends

        def per_hour(v):
            return None if v is None or session <= 0 else v * 3600.0 / session
        cur = s.current
        return DashboardSnapshot(
            state=state, session_s=session, hp_pct=hp, mp_pct=mp, hp_status=hps, mp_status=mps,
            level=None if cur is None else cur[0], exp=None if cur is None else cur[1],
            exp_pct=None if cur is None else cur[2], exp_gained=exact, exp_gained_range=rng,
            exp_per_hour=per_hour(exact),
            exp_per_hour_range=None if rng is None or session <= 0 else (per_hour(rng[0]), per_hour(rng[1])),
            levels_gained=levels, levels_gained_min=s.levels_gained_min if known else None, unknown=not known,
            partial=partial, excluded=s.excluded, unresolved="; ".join(reasons) or None, exp_reads=s.frames,
            exp_reads_ok=s.frames_read, read_errors=errors)
