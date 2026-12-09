"""Session statistics of the React Dashboard and Mini Dashboard (F-15, V1 React UI, 2026-12-07).

handlers(ctx) -> {"dash.state": fn, "dash.reset": fn}, fn(args: dict) -> detail str, registered by the React shell with
CommandBridge.extend (as msbot.ui.calibration_commands), so they pass the bridge's checks and audit. Each handler checks
its own arguments strictly and raises Rejected for anything else: nothing is done then.

One msbot.dashboard_stats.DashboardStats for the open map (ctx.controller; a new one when the map changes), driven by a
timer on the UI thread every FEED_MS:
- the session follows the farm session (the provider's host contract): start(now) when the controller's farm loop starts
  running (a new loop object running = a new session), stop(now) when it stops. Read from FarmPanel.loop.snapshot(), as
  calibration_commands reads it; an unreadable state changes nothing;
- while it runs, the vision worker's newest frame (controller.worker.latest(), the same result the farm loop reads) is
  given to update(frame, obs.t) once per frame id. A frame taken while the game is NOT in front is given as None (the
  farm loop's B2 rule: unavailable information), so HP / MP read unknown instead of another window's pixels. The frame
  is not kept: only its frame id (an int) is remembered;
- the HP / MP regions follow the controller's profile (DashboardStats.vitals), so a recalibration applies at once;
- channel "dash": the full state (payload()), at most once per PUSH_S and only while a map is open (phase "main"). A
  snapshot that cannot be taken or sent is skipped (logged once), never raised.
Never a key, never a disk write, no frame kept: the provider's guarantees, and nothing here adds a reference.

Channel "dash" (schema 1), JSON-safe (None for unknown or a non-finite number, lists for ranges):
  {schema, state: "idle"|"running"|"stopped", session_s, hp_pct, mp_pct, hp_status, mp_status (Status names or null),
   level, exp, exp_pct, exp_gained, exp_gained_range: [lo, hi|null]|null, exp_per_hour, exp_per_hour_range,
   levels_gained, levels_gained_min, unknown, partial, excluded, unresolved, exp_reads, exp_reads_ok, read_errors,
   mesos: null, seq, wall_ms}
Every figure is the provider's DashboardSnapshot field unchanged (None = unknown, never 0; a range's hi None = partial).
Mesos are not read (optional F-15 item, not implemented): always null.
seq / wall_ms (Dashboard display honesty G9, 2026-12-09; additive): the push's number (1, 2, ... per Dashboard) and
its wall-clock time in ms, for the log and for diagnostics. The page does NOT use them today: it judges a silent
channel by its own receive time (webui/src/screens/dashboard/use-dash.ts: no push for more than 3 s marks the figures
stale with their age, never blanked). payload(s) alone gives seq 0 and wall_ms null.

Commands:
- dash.state {}: push the full state now;
- dash.reset {}: new session figures, the provider's rule (start() = a new session; reset() = back to idle): while the
  farm runs a new session starts now, otherwise the figures go back to unknown until the next farm start;
- dash.readiness {}: the Dashboard's readiness line (G10; WP2 review M1 / m1 / m3), in the REPLY only: "" when Smart
  Patrol may start, "Not ready to start: <label> — <reason>; ..." for the Start blockers, or NOT_CHECKED. Read-only
  (FarmPanel.sp_readiness: the same report as the Start refusal and the setup wizard). Nothing is pushed: the setup
  wizard's state, and with it its first-run opening, is untouched. The page asks again when the situation changes
  (event-driven, never polled). Refused while a farm run is active or its state cannot be read (re-check N1)."""
import logging
import math
import time

from ..dashboard_stats import DashboardStats
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.dashboard_commands")

CHANNEL = "dash"
SCHEMA = 1
FEED_MS = 250          # the timer period: frames fed at about 4 Hz (the provider reads the status bar at most ~3 Hz and
                       # needs >= 1 Hz), the farm state polled; the same period as the shell's session tick
PUSH_S = 1.0           # at most one "dash" push per second


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return int(v)
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _range(r):
    if r is None:
        return None
    lo, hi = r
    return [_num(lo), _num(hi)]


def _status(s):
    return None if s is None else str(getattr(s, "name", s))


def payload(s, seq=0, wall_ms=None):
    """The "dash" message of one DashboardSnapshot (JSON-safe); seq / wall_ms: the push's number and time (G9)."""
    return {
        "seq": int(seq), "wall_ms": _num(wall_ms),
        "schema": SCHEMA, "state": str(s.state), "session_s": _num(s.session_s),
        "hp_pct": _num(s.hp_pct), "mp_pct": _num(s.mp_pct), "hp_status": _status(s.hp_status),
        "mp_status": _status(s.mp_status), "level": _num(s.level), "exp": _num(s.exp), "exp_pct": _num(s.exp_pct),
        "exp_gained": _num(s.exp_gained), "exp_gained_range": _range(s.exp_gained_range),
        "exp_per_hour": _num(s.exp_per_hour), "exp_per_hour_range": _range(s.exp_per_hour_range),
        "levels_gained": _num(s.levels_gained), "levels_gained_min": _num(s.levels_gained_min),
        "unknown": bool(s.unknown), "partial": bool(s.partial), "excluded": int(s.excluded),
        "unresolved": None if s.unresolved is None else str(s.unresolved), "exp_reads": int(s.exp_reads),
        "exp_reads_ok": int(s.exp_reads_ok), "read_errors": int(s.read_errors), "mesos": None,
    }


NOT_CHECKED = "Readiness could not be checked"


def readiness_line(report):
    """The Dashboard's readiness line (G10) of a msbot.readiness.evaluate report: "" when start_ok is True; the Start
    blockers in order, "<label> — <reason>" each, when it is False; NOT_CHECKED for anything that is not a verdict (a
    malformed report, start_ok missing or not a bool, a "not ready" without a named blocker). Never "see Setup": an
    unknown verdict is never shown as a known one (WP2 review m1)."""
    ok = report.get("start_ok") if isinstance(report, dict) else None
    if ok is True:
        return ""
    if ok is not False:
        return NOT_CHECKED
    items = {i.get("id"): i for i in report.get("items") or () if isinstance(i, dict)}
    parts = []
    for iid in report.get("blocking") or ():
        it = items.get(iid) or {}
        label, reason = str(it.get("label") or iid), str(it.get("reason") or "")
        parts.append(f"{label} — {reason}" if reason else label)
    return f"Not ready to start: {'; '.join(parts)}" if parts else NOT_CHECKED


def _keys(a):
    if not isinstance(a, dict) or a:
        raise Rejected("expected no arguments")


def _vitals(c):
    return getattr(getattr(c, "profile", None), "vitals", None)


def _loop(c):
    f = getattr(c, "farm", None)
    return getattr(f, "loop", None) if f is not None else None


class Dashboard:
    """The open map's session statistics (one per shell; the handlers are its bound methods)."""

    def __init__(self, ctx, ticker=None, clock=time.monotonic, factory=None, wall=time.time):
        """ticker(callback): an object with start(ms) / stop() calling callback (default: a Qt timer on the UI thread).
        clock: the host's monotonic clock (the frames' obs.t are time.monotonic()). factory(vitals) -> DashboardStats.
        wall: the wall clock (s) of the push's time stamp (G9)."""
        self.ctx, self.clock, self.wall = ctx, clock, wall
        self.seq = 0                   # pushes sent (G9: the page tells a new push from a silent channel)
        self.factory = factory or (lambda vitals: DashboardStats(vitals=vitals))
        self.controller = self.stats = None
        self._loop = None              # the farm loop of the running session (a new loop running = a new session)
        self.farming = False
        self._fed = None               # frame id of the last frame given to the provider (no frame is kept)
        self._pushed = None            # clock time of the last push
        self.errors, self._logged = 0, False
        self.ticker = (ticker or _qt_ticker)(self.tick)
        self.ticker.start(FEED_MS)

    def close(self):
        """Optional, for the host on closing: the timer stops and the session is stopped."""
        if self.ticker is not None:
            self.ticker.stop(); self.ticker = None
        if self.stats is not None and self.farming:
            self.stats.stop(self.clock())
        self.farming = False

    # ------------------------------------------------------------------ the timer
    def tick(self):
        """Every FEED_MS on the UI thread. Never raises."""
        try:
            now = self.clock()
            self._sync(now)
            if self.controller is None:
                return
            if self.farming:
                self._feed()
            if self._pushed is None or now - self._pushed >= PUSH_S:
                self._push(now)
        except Exception:
            self._failed("dashboard statistics tick failed")

    def _failed(self, what):
        self.errors += 1
        if not self._logged:                      # once; every failure is counted
            self._logged = True
            log.exception("%s (counted, the figures stay as they are)", what)

    def _sync(self, now):
        """Follow the open map and its farm session."""
        c = self.ctx.controller
        if c is not self.controller:              # Change map (or closed): a new session object for the new map
            if self.stats is not None and self.farming:
                self.stats.stop(now)
            self.controller, self._loop, self.farming, self._fed, self._pushed = c, None, False, None, None
            self.stats = self.factory(_vitals(c)) if c is not None else None
        if c is None:
            return
        loop = _loop(c)
        try:
            running = loop is not None and bool(loop.snapshot().running)
        except Exception:                         # unknown farm state: no change
            return
        if running and (not self.farming or loop is not self._loop):
            self.stats.start(now)
            self.farming, self._loop, self._fed = True, loop, None
        elif not running and self.farming:
            self.stats.stop(now)
            self.farming = False

    def _feed(self):
        v = _vitals(self.controller)
        if v is not None and v != self.stats.vitals:     # a recalibration of the HP / MP regions applies at once
            self.stats.vitals = v
        w = getattr(self.controller, "worker", None)
        r = w.latest() if w is not None else None
        o = getattr(r, "obs", None)
        if o is None or o.frame_id == self._fed:
            return
        self._fed = o.frame_id
        self.stats.update(None if o.foreground is False else r.image, o.t)

    def _push(self, now):
        """True when the state was sent. Only while a map is open; skipped (never raised) when it cannot be taken."""
        self._pushed = now
        if self.ctx.controller is None or self.stats is None:
            return False
        try:
            msg = payload(self.stats.snapshot(now), self.seq + 1, round(self.wall() * 1000, 1))
            self.ctx.push(CHANNEL, msg)
            self.seq += 1                         # counted only once it was sent
            return True
        except Exception:
            self._failed("dashboard statistics could not be sent")
            return False

    # ------------------------------------------------------------------ commands
    def _open(self):
        if self.ctx.controller is None:
            raise Rejected("open a map first")
        now = self.clock()
        self._sync(now)
        return now

    def dash_state(self, a):
        _keys(a)
        if not self._push(self._open()):
            raise Rejected("the session statistics are not available now")
        return "sent"

    def dash_reset(self, a):
        _keys(a)
        now = self._open()
        if self.farming:
            self.stats.start(now)
            self._fed = None
            detail = "new session started"
        else:
            self.stats.reset()
            detail = "session statistics cleared"
        self._push(now)
        return detail

    def dash_readiness(self, a):
        """G10: the readiness line in the reply (readiness_line). Read-only: no push, no state, no session change.
        Refused while a farm run is active, and when that cannot be read (fail-closed; re-check N1): the line answers
        a Start, and the page never asks while farming."""
        _keys(a)
        c = self.ctx.controller
        if c is None:
            raise Rejected("open a map first")
        loop = _loop(c)
        try:
            running = loop is not None and bool(loop.snapshot().running)
        except Exception:
            raise Rejected("readiness is not checked: the farm state could not be read") from None
        if running:
            raise Rejected("readiness is not checked while a farm run is active")
        try:
            return readiness_line(c.farm.sp_readiness())
        except Exception:
            log.exception("dashboard: the readiness check failed")
            return NOT_CHECKED


def _qt_ticker(callback):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.timeout.connect(callback)
    return t


COMMANDS = ("state", "reset", "readiness")


def handlers(ctx, ticker=None, clock=time.monotonic, factory=None, wall=time.time):
    """The dash.* commands for CommandBridge.extend (one Dashboard per shell; handler.__self__ is the Dashboard). The
    Dashboard's timer starts here."""
    d = Dashboard(ctx, ticker, clock, factory, wall)
    return {f"dash.{n}": getattr(d, f"dash_{n}") for n in COMMANDS}
