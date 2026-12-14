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
  is not kept: only its frame id (an int) is remembered. With each frame goes the run's count of sent attack bursts
  (one snapshot of the session's farm loop: FarmStatus.attacks; None when it cannot be read), and start / stop get the
  count of the snapshot the session check already took (a Reset during a run: one snapshot), so that the provider
  bounds the EXP only where a burst may have earned EXP unmeasured (owner, 2026-12-13);
- the HP / MP regions follow the controller's profile (DashboardStats.vitals), so a recalibration applies at once;
- channel "dash": the full state (payload()), at most once per PUSH_S and only while a map is open (phase "main"). A
  snapshot that cannot be taken or sent is skipped (logged once), never raised.
Never a key, no frame kept: the provider's guarantees, and nothing here adds a reference. Its only disk write is the
local session history (msbot.session_history, 2026-12-13; text only, bounded): the farm session it follows is one record
in <the controller's store.root>/session_history.jsonl - begin() where the session starts, progress() with the
running-session log line (every LOG_S), mark_reset() on dash.reset during a run, end() where the session stops (with the
run's own stop reason, once this timer sees the run stopped), and end() with APP_CLOSED when the map or the shell
closes during the run (map_closed / close; the host stops the farm after it). All on the UI thread and never on the
run's stop path (the run, the farm loop and the panel's stop order do not call it); one small append per call; a
history that fails is logged once and ignored. A controller without a store (store None) writes no history.
0.1.6 settings (A4): the session's figures go to the app's EXISTING log (logger "msbot", msbot.diagnostics.setup_logging:
a RotatingFileHandler on msbot.log, 2,000,000 bytes x 3 backups - size-bounded) as ONE INFO line when the farm session's
statistics stop (the run stopped, the map changed, a new run replaced it, the shell closed) and one every LOG_S while it
runs: the snapshot's own figures unchanged (stats_line; None stays None, nothing rounded or composed).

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
run_limit_s / run_left_s (Dashboard package 2026-12-09, "Remaining session time"; additive, presentation only): the
running farm run's OWN enforced time limit and the time left of it (run_time below), else null. Only a Smart Patrol run
with game input has one (its Start configuration's minutes, executor SessionLimits.max_seconds, counted by the session
from its own start); the no-key run, the FarmLoop modes and no run give null: never an invented limit.

Channel "resources" (System Resources card; msbot/ui/app_resources.py has what is measured and how): while the card asks
for it (dash.resources {"on": true}) a background sampler reads the app's CPU and RAM at most once every 5 s; the timer
here only reads its cached reading and pushes it when it changed (never sampled on the UI thread):
  {schema, on, available (null while the first reading is pending), cpu_pct (null until the second reading), ram_mb,
   processes, cpus, interval_s, reason}
dash.resources {"on": false}, a map change and the shell's close switch the sampler off ({on: false} is pushed once).

Commands:
- dash.state {}: push the full state now;
- dash.reset {}: new session figures, the provider's rule (start() = a new session; reset() = back to idle): while the
  farm runs a new session starts now, otherwise the figures go back to unknown until the next farm start;
- dash.resources {"on": bool}: the System Resources card is shown (true) or gone / hidden (false); exactly that
  argument, else Rejected and nothing done;
- dash.readiness {}: the Dashboard's readiness line (G10; WP2 review M1 / m1 / m3), in the REPLY only: "" when Smart
  Patrol may start, "Not ready to start: <label> — <reason>; ..." for the Start blockers, or NOT_CHECKED. Read-only
  (FarmPanel.sp_readiness: the same report as the Start refusal and the setup wizard). Nothing is pushed: the setup
  wizard's state, and with it its first-run opening, is untouched. The page asks again when the situation changes
  (event-driven, never polled). Refused while a farm run is active or its state cannot be read (re-check N1).
  W1 (R-8 / C.4): the reply is JSON {"line", "fix", "caps"} (readiness_reply) from the same ONE report: the line as
  above, the Setup step of the first blocker (the Start refusal's step) and each capability's readiness row. A failed
  check replies the plain NOT_CHECKED line, as before.
  Review M-3: the report is asked WITH game input (sp_readiness(check_input=True): the Start chain's own pre-checks,
  read only), so where Smart Patrol cannot send game input the line is "Not ready to start: Game input — <reason>"
  (no Setup step): "Not available in this version: ..." where it is not available in this build (each switched-on
  capability then reads "On - not available in this version"); otherwise the refusal's own text - the account's
  (V2-E, e.g. an expired trial) or the game window's - and the capabilities read "On - NOT READY: <it>".
- dash.history {} / {"limit": n, "offset": k, "request": r, "since": t, "map_id": m, "statuses": [s]} (0.1.7, the
  Session History screen; the filters are applied here, so they hold across pages): the session history list, ASYNCHRONOUS - the reply {"request": r} at once, then on channel "history"
  {schema, request: r, view}: msbot.session_history.view() of the open map's data folder - the runs newest first (a
  page), the totals of every run, the corrupt lines skipped; the run this Dashboard records reads "running", any other
  unfinished run "interrupted". The bytes are read on the UI thread (~1 ms), the parse (~40-80 ms for a full history,
  measured 2026-12-14) runs in a background thread. Read-only: nothing synced or written.
Channel "history_changed" {schema, seq}: the history file changed (a run's start, progress or end line, written by this
timer), at most once per HISTORY_PUSH_S, so an open history view asks again. Sent by the timer only: never on a run's
stop path or the input path (a run's end is seen by this timer after the run stopped)."""
import json
import logging
import math
import os
import threading
import time

from .. import session_history as SH
from ..dashboard_stats import DashboardStats
from .app_resources import INTERVAL_S as RESOURCE_INTERVAL_S, ResourceSampler
from .command_bridge import Rejected

log = logging.getLogger("msbot.ui.dashboard_commands")

CHANNEL = "dash"
RESOURCES = "resources"
HISTORY = "history"                    # a dash.history result: {schema, request, view} (session_history.view())
HISTORY_CHANGED = "history_changed"    # the history file changed (a run began, progressed or ended): {schema, seq}
HISTORY_PUSH_S = 1.0                   # at most one "history_changed" per second
HISTORY_JOB_MAX_S = 10.0               # a history parse not done by then is given up (an unreadable view is sent)
REQUEST_MAX = 2**31 - 1                # dash.history's "request": the page's own number, echoed
SCHEMA = 1
INPUT_MODE = "smart_patrol"   # msbot.smart_patrol.app_run.INPUT_MODE (not imported: that module is heavy; a test pins it)
FEED_MS = 250          # the timer period: frames fed at about 4 Hz (the provider reads the status bar at most ~3 Hz and
                       # needs >= 1 Hz), the farm state polled; the same period as the shell's session tick
PUSH_S = 1.0           # at most one "dash" push per second
LOG_S = 60.0           # 0.1.6 settings (A4): one INFO line of the running session's figures per minute
LOG_FIGURES = ("session_s", "exp_gained", "exp_gained_range", "partial", "levels_gained", "levels_gained_min",
               "exp_per_hour", "exp_per_hour_range", "level", "exp_pct")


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


def run_time(loop):
    """(limit s, left s) of the farm run's own enforced time limit, else (None, None). Only a Smart Patrol run with
    game input has one: its session stops at SessionLimits.max_seconds after its own start (session.t0, its own
    clock). The no-key run (no time limit), a FarmLoop mode, a run not built yet and anything unreadable give
    (None, None). Read-only: three attributes and the session's clock; never raises."""
    try:
        if getattr(loop, "mode", None) != INPUT_MODE:
            return None, None
        ses = getattr(loop, "session", None)
        limit = _num(getattr(getattr(ses, "lim", None), "max_seconds", None))
        t0 = _num(getattr(ses, "t0", None))
        if limit is None or t0 is None or not 0 < limit < 1e8:
            return None, None
        elapsed = float(ses.clock()) - t0
        if not math.isfinite(elapsed):
            return None, None
        return limit, max(0.0, limit - elapsed)
    except Exception:
        return None, None


def resources_payload(on, reading=None):
    """The "resources" message: on = the sampler is switched on; reading = its latest cached reading (None: pending)."""
    r = reading if isinstance(reading, dict) else {}
    avail = r.get("available")
    return {"schema": SCHEMA, "on": bool(on), "available": None if not on or not r else bool(avail),
            "cpu_pct": _num(r.get("cpu_pct")) if on else None, "ram_mb": _num(r.get("ram_mb")) if on else None,
            "processes": _num(r.get("processes")) if on else None, "cpus": _num(r.get("cpus")) if on else None,
            "interval_s": RESOURCE_INTERVAL_S, "reason": (str(r["reason"]) if on and r.get("reason") else None)}


def stats_line(s, what):
    """0.1.6 settings (A4): the log line of one DashboardSnapshot - `what` ("running" / "stopped" / ...) and LOG_FIGURES
    exactly as the snapshot holds them (repr: None stays None, a range stays its tuple, nothing rounded)."""
    return f"session statistics ({what}): " + ", ".join(f"{k}={getattr(s, k)!r}" for k in LOG_FIGURES)


def payload(s, seq=0, wall_ms=None, run=(None, None)):
    """The "dash" message of one DashboardSnapshot (JSON-safe); seq / wall_ms: the push's number and time (G9); run:
    run_time() of the running farm run."""
    limit, left = run
    return {
        "seq": int(seq), "wall_ms": _num(wall_ms), "run_limit_s": _num(limit), "run_left_s": _num(left),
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


def readiness_fix(report):
    """W1 R-8: the Setup step of the FIRST Start blocker that HAS one (review R-m2: a blocker no step fixes - game input
    where this build sends none - is passed over, so "Fix this" still names e.g. Character feet; where the first
    blocker has a step, it is the step the Start refusal names: readiness.refusal), or None - no "not ready" verdict, or
    no blocker has a step a wizard step can fix."""
    from .. import readiness as RD
    if not readiness_line(report).startswith("Not ready to start"):
        return None
    items = {i.get("id"): i for i in report.get("items") or () if isinstance(i, dict)}
    for iid in report.get("blocking") or ():
        fix = (items.get(iid) or {}).get("fix")
        if fix in RD.STEPS:
            return fix
    return None


def readiness_caps(report):
    """W1 C.4: each Smart Patrol capability's REAL readiness row of the report (readiness._caps: "On - ready",
    "On - NOT READY: <the item it needs>", "On - not verified yet", "Off (...)"; review M-3: "On - not available in
    this version", and the native row's "On - checked at Start" / its self-test result), by its app_config name; {}
    without a verdict. Copied, never composed: a row missing from the report is missing here."""
    from .. import readiness as RD
    if readiness_line(report) == NOT_CHECKED:
        return {}
    items = {i.get("id"): i for i in report.get("items") or () if isinstance(i, dict)}
    out = {}
    for cap, iid in RD.CAP_IDS.items():
        it = items.get(iid) or {}
        if isinstance(it.get("status"), str) and isinstance(it.get("reason"), str):
            out[cap] = {"status": it["status"], "reason": it["reason"]}
    return out


def readiness_reply(report):
    """The reply of dash.readiness (W1): {"line": readiness_line, "fix": readiness_fix, "caps": readiness_caps} as JSON
    (keys.save's precedent of a JSON reply), all three from the ONE report."""
    return json.dumps({"line": readiness_line(report), "fix": readiness_fix(report), "caps": readiness_caps(report)})


def _keys(a):
    if not isinstance(a, dict) or a:
        raise Rejected("expected no arguments")


def _vitals(c):
    """The HP / MP bar calibration the Dashboard reads: the identified game client's own (0.1.7 C1; Cosmic and a client
    not identified yet: the profile's own fields, exactly as before)."""
    p = getattr(c, "profile", None)
    if p is not None:
        try:
            from .. import client as CL, config as CF
            p = CF.for_client(p, CL.calibration_client())
        except Exception:
            pass                                  # the profile's own bars, as before
    return getattr(p, "vitals", None)


def _client():
    """0.1.7: the session's game client for the EXP figures (msbot.client.calibration_client(): Cosmic while not
    identified, as before; Classic gets no Cosmic EXP rule - dashboard_stats.start)."""
    try:
        from .. import client as CL
        return CL.calibration_client()
    except Exception:
        return None                               # not named: Cosmic's rules, as before


def _loop(c):
    f = getattr(c, "farm", None)
    return getattr(f, "loop", None) if f is not None else None


def _count(snap):
    """The run's attack bursts sent so far in one loop snapshot (FarmStatus.attacks: every burst its attack gate sent -
    the basic attack, a skill, the jump attacks); None (unknown: counted conservatively by the provider) when it cannot
    be read."""
    try:
        return snap.attacks
    except Exception:
        return None


def _run_status(loop):
    """One snapshot of the farm run `loop` (its FarmStatus), or None when there is none or it cannot be taken."""
    if loop is None:
        return None
    try:
        return loop.snapshot()
    except Exception:
        return None


def _attacks(loop):
    """_count of one new snapshot of `loop`; None when it cannot be taken."""
    try:
        snap = loop.snapshot()
    except Exception:
        return None
    return _count(snap)


class Dashboard:
    """The open map's session statistics (one per shell; the handlers are its bound methods)."""

    def __init__(self, ctx, ticker=None, clock=time.monotonic, factory=None, wall=time.time, sampler=None, history=None,
                 start=None):
        """ticker(callback): an object with start(ms) / stop() calling callback (default: a Qt timer on the UI thread).
        clock: the host's monotonic clock (the frames' obs.t are time.monotonic()). factory(vitals) -> DashboardStats.
        wall: the wall clock (s) of the push's time stamp (G9) and of the session history. sampler: the System Resources
        sampler (default: msbot.ui.app_resources.ResourceSampler, off until dash.resources switches it on). history: a
        msbot.session_history.SessionHistory for every run (tests); None: the history of the controller's data folder
        (store.root), resolved when a run starts. start(fn): fn in a background thread (dash.history's parse; default:
        a daemon thread)."""
        self.ctx, self.clock, self.wall = ctx, clock, wall
        self._history_given = history
        self.history = None            # the session history of the run followed (None: none written)
        self._hist_logged = False
        self.start = start or _thread
        self._hist_job = None          # the dash.history parse running (a _HistoryJob), at most one
        self._hist_next = None         # the latest request waiting for it (an older waiting one is replaced)
        self._hist_dirty = False       # the history file changed since the last "history_changed"
        self._hist_seq = 0             # "history_changed" pushes sent
        self._hist_sent = None         # clock time of the last one
        self.resources = sampler if sampler is not None else ResourceSampler()
        self._res_v = None             # the sampler version last looked at
        self._res_sent = None          # the "resources" message last sent (pushed only when it changes)
        self.seq = 0                   # pushes sent (G9: the page tells a new push from a silent channel)
        self.factory = factory or (lambda vitals: DashboardStats(vitals=vitals))
        self.controller = self.stats = None
        self._loop = None              # the farm loop of the running session (a new loop running = a new session)
        self.farming = False
        self._fed = None               # frame id of the last frame given to the provider (no frame is kept)
        self._pushed = None            # clock time of the last push
        self._log_at = None            # A4: clock time of the next running-session log line
        self.errors, self._logged = 0, False
        self.ticker = (ticker or _qt_ticker)(self.tick)
        self.ticker.start(FEED_MS)

    def close(self):
        """Optional, for the host on closing: the timer and the resource sampler stop and the session is stopped."""
        self.resources.stop()
        if self.ticker is not None:
            self.ticker.stop(); self.ticker = None
        self._hist_job = self._hist_next = None           # a parse still running is ignored
        if self.stats is not None and self.farming:
            now = self.clock()
            self.stats.stop(now)
            self._log_stats(now, "stopped")
            self._hist_end(now, closing=True)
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
                if self._log_at is not None and now >= self._log_at:
                    self._log_at = now + LOG_S
                    self._log_stats(now, "running")
                    self._hist_progress(now)
            if self._pushed is None or now - self._pushed >= PUSH_S:
                self._push(now)
            self._push_resources()
        except Exception:
            self._failed("dashboard statistics tick failed")
        self._hist_tick()

    def _hist_tick(self):
        """The history view's part of the timer: a finished dash.history parse is sent ("history") and the next waiting
        request started; a history change is announced ("history_changed", at most once per HISTORY_PUSH_S). Never
        raises (logged once)."""
        try:
            now = self.clock()
            job = self._hist_job
            if job is not None and (job.done.is_set() or now - job.t0 > HISTORY_JOB_MAX_S):
                self._hist_job = None
                if job.controller is self.ctx.controller:       # a map change drops it (the page asks again)
                    view = job.view if job.done.is_set() and job.view is not None else _empty_history(
                        job.limit, job.offset, readable=False)
                    self.ctx.push(HISTORY, {"schema": SCHEMA, "request": job.request, "view": view})
                self._hist_begin_job()
            if self._hist_dirty and (self._hist_sent is None or now - self._hist_sent >= HISTORY_PUSH_S):
                self._hist_dirty, self._hist_sent, self._hist_seq = False, now, self._hist_seq + 1
                self.ctx.push(HISTORY_CHANGED, {"schema": SCHEMA, "seq": self._hist_seq})
        except Exception:
            self._hist_failed("the history view's push")

    def _push_resources(self):
        """The resource sampler's cached reading, sent when it changed (the UI thread never samples). Off: one
        {on: false} after it was on."""
        on = self.resources.running
        if not on and (self._res_sent is None or not self._res_sent["on"]):
            return                                        # off, and the page already knows (or never asked)
        v, reading = self.resources.latest()
        if on and v == self._res_v:
            return
        msg = resources_payload(on, reading if on else None)
        self._res_v = v
        if msg == self._res_sent:
            return
        self.ctx.push(RESOURCES, msg)
        self._res_sent = msg

    def map_closed(self):
        """The open map closes (Change map) or the shell closes (host.py): the resource sampler is switched off, and a
        run still followed ends in the session history (APP_CLOSED; the host stops the farm after this call)."""
        self.resources.stop()
        if self.farming:
            self._hist_end(self.clock(), closing=True)

    def _failed(self, what):
        self.errors += 1
        if not self._logged:                      # once; every failure is counted
            self._logged = True
            log.exception("%s (counted, the figures stay as they are)", what)

    def _log_stats(self, now, what):
        """A4: one INFO line of the session's figures (stats_line) to the app's log. Never raises (a failure is counted
        as any other, and the figures stay as they are)."""
        try:
            log.info(stats_line(self.stats.snapshot(now), what))
        except Exception:
            self._failed("dashboard statistics could not be logged")

    # ------------------------------------------------------------------ the session history (msbot.session_history)
    def _history_for(self, c):
        """The SessionHistory for controller `c`'s runs: the given one, else the one of its data folder (store.root,
        the folder of the app's settings, logs and run folders), else None (no store: nothing written)."""
        if self._history_given is not None:
            return self._history_given
        root = getattr(getattr(c, "store", None), "root", None)
        if root is None:
            return None
        path = SH.path_for(root)
        if self.history is None or self.history.path != path:
            return SH.SessionHistory(path)
        return self.history

    def _hist_failed(self, what):
        """A history step that raised here (the history itself never raises): logged once, never counted as a
        dashboard error, the figures and the run untouched."""
        if not self._hist_logged:
            self._hist_logged = True
            log.exception("session history: %s failed (ignored)", what)

    def _hist_begin(self, now, loop, snap):
        """The run `loop` (its first running snapshot `snap`) begins: its start record."""
        try:
            self.history = h = self._history_for(self.controller)
            if h is None:
                return
            mode = getattr(snap, "mode", None)
            mode = mode if isinstance(mode, str) and mode else getattr(loop, "mode", None)
            mid = getattr(snap, "map_id", None) or getattr(loop, "map_id", None)
            detailed = getattr(loop, "detailed", None)
            log_dir = getattr(loop, "log_dir", None)
            h.begin(now=now, wall=self.wall(), mode=mode if isinstance(mode, str) else None,
                    map_id=mid if isinstance(mid, (str, int)) and not isinstance(mid, bool) else None,
                    log_mode=(("detailed" if detailed else "standard")
                              if mode == INPUT_MODE and isinstance(detailed, bool) else None),
                    run_folder=log_dir if isinstance(log_dir, (str, os.PathLike)) else None)
            self._hist_dirty = True                 # an open history view refreshes (the timer announces it)
        except Exception:
            self._hist_failed("the run's start")

    def _hist_progress(self, now):
        """With the running-session log line: the run's figures so far."""
        h = self.history
        if h is None or h.open_id is None:
            return
        try:
            h.progress(self._hist_figures(now), _run_status(self._loop), now=now, wall=self.wall())
            self._hist_dirty = True
        except Exception:
            self._hist_failed("the run's progress")

    def _hist_reset(self):
        """dash.reset during the run: the history's figures from now on cover the time since."""
        h = self.history
        if h is None or h.open_id is None:
            return
        try:
            h.mark_reset(self.wall())
        except Exception:
            self._hist_failed("the run's reset mark")

    def _hist_end(self, now, snap=None, closing=False):
        """The run followed ends (idempotent: nothing once ended). Its stop reason: its own (snap, or a new snapshot of
        the run followed), when it is no longer running; APP_CLOSED (status app_closed) when the map or the shell closes
        while it runs (closing); else unknown."""
        h = self.history
        if h is None or h.open_id is None:
            return
        try:
            if snap is None:
                snap = _run_status(self._loop)
            reason, status = None, None
            if snap is not None and getattr(snap, "running", None) is False:
                r = getattr(snap, "stopped_reason", None)
                reason = r if isinstance(r, str) and r.strip() else None
            elif closing:
                reason, status = SH.APP_CLOSED, SH.APP_CLOSED_STATUS       # owner H-1: its own status
            h.end(reason, self._hist_figures(now), snap, now=now, wall=self.wall(), status=status)
            self._hist_dirty = not closing          # closing: the map / app goes, no view to refresh
        except Exception:
            self._hist_failed("the run's end")

    def _hist_figures(self, now):
        try:
            return self.stats.snapshot(now)
        except Exception:
            return None                           # the history records the figures as unknown

    def _sync(self, now):
        """Follow the open map and its farm session."""
        c = self.ctx.controller
        if c is not self.controller:              # Change map (or closed): a new session object for the new map
            if self.stats is not None and self.farming:
                self.stats.stop(now)
                self._log_stats(now, "stopped")
                self._hist_end(now, closing=True)  # (normally ended already by map_closed: then nothing)
            self.controller, self._loop, self.farming, self._fed, self._pushed = c, None, False, None, None
            self._log_at = None
            self.stats = self.factory(_vitals(c)) if c is not None else None
        if c is None:
            return
        loop = _loop(c)
        try:
            snap = loop.snapshot() if loop is not None else None
            running = snap is not None and bool(snap.running)
        except Exception:                         # unknown farm state: no change
            return
        if running and (not self.farming or loop is not self._loop):
            if self.farming:                      # a new run replaced the one the session followed: its last figures
                self._log_stats(now, "ended, a new run started")
                self._hist_end(now)               # the replaced run's own stop reason (before the figures restart)
            self.stats.start(now, _count(snap), client=_client())   # the new run's count: its bursts count from it
            self.farming, self._loop, self._fed, self._log_at = True, loop, None, now + LOG_S
            self._hist_begin(now, loop, snap)
        elif not running and self.farming:        # the run's final count, when this snapshot is of that run
            self.stats.stop(now, _count(snap) if loop is self._loop else None)
            self.farming, self._log_at = False, None
            self._log_stats(now, "stopped")
            self._hist_end(now, snap if loop is self._loop else None)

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
        self.stats.update(None if o.foreground is False else r.image, o.t, _attacks(self._loop))

    def _push(self, now):
        """True when the state was sent. Only while a map is open; skipped (never raised) when it cannot be taken."""
        self._pushed = now
        if self.ctx.controller is None or self.stats is None:
            return False
        try:
            msg = payload(self.stats.snapshot(now), self.seq + 1, round(self.wall() * 1000, 1),
                          run_time(self._loop) if self.farming else (None, None))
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
            self.stats.start(now, _attacks(self._loop), client=_client())   # bursts before the Reset: not this one's
            self._fed = None
            self._hist_reset()                            # the run's figures from now on: since the Reset
            detail = "new session started"
        else:
            self.stats.reset()
            detail = "session statistics cleared"
        self._push(now)
        return detail

    def dash_resources(self, a):
        """The System Resources card is shown ({"on": true}) or gone / hidden ({"on": false}). Exactly that argument;
        the sampler runs only while on (at most once every 5 s, off the UI thread)."""
        if not isinstance(a, dict) or set(a) != {"on"} or not isinstance(a["on"], bool):
            raise Rejected('expected {"on": true} or {"on": false}')
        if a["on"]:
            if self.ctx.controller is None:
                raise Rejected("open a map first")
            self.resources.start()
            return "on"
        self.resources.stop()
        return "off"

    def dash_readiness(self, a):
        """G10: the readiness line, its Setup step and the capability rows in the reply (readiness_reply). Read-only: no
        push, no state, no session change.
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
            return readiness_reply(c.farm.sp_readiness(check_input=True))     # review M-3: with game input
        except Exception:
            log.exception("dashboard: the readiness check failed")
            return NOT_CHECKED

    def dash_history(self, a):
        """The session history list (0.1.7). ASYNCHRONOUS (a full history takes about 40-80 ms to parse, measured: never
        on the UI thread): the reply is {"request": n} at once, the view follows on the channel "history" as {schema,
        request, view} - msbot.session_history.view() of the open map's data folder (store.root: the file the runs are
        recorded in; lab and normal folders stay separate, H-4), the run this Dashboard records shown as running, every
        other unfinished run as interrupted. Arguments: {} or any of {"limit": 1..PAGE_MAX, "offset": >= 0, "request":
        the page's own number, echoed}, else Rejected. The file's bytes are read on the UI thread when the parse starts
        (about 1 ms; the only file access, so never concurrent with the writer, which runs on the UI thread too); the
        parse runs in a background thread on those bytes only; the timer sends its result. One parse at a time: a newer
        request waiting replaces an older one. READ-ONLY: no sync, no write; a controller without a store has no
        history (an empty view); a parse that fails or is given up sends an unreadable view."""
        filters = _history_args(a)
        c = self.ctx.controller
        if c is None:
            raise Rejected("open a map first")
        request = a.get("request", 0)
        self._hist_next = _HistoryJob(c, request, a.get("limit", SH.PAGE), a.get("offset", 0), filters)
        self._hist_begin_job()
        return json.dumps({"request": request})

    def _hist_source(self, c):
        """(history file, the id of the run being recorded in it) of controller `c`; (None, None): no store."""
        h = self._history_given
        if h is not None:
            return h.path, h.open_id
        root = getattr(getattr(c, "store", None), "root", None)
        if root is None:
            return None, None
        path = SH.path_for(root)
        h = self.history
        return path, (h.open_id if h is not None and h.path == path else None)

    def _hist_begin_job(self):
        """UI thread: the waiting request's parse starts when none runs - its source resolved and its bytes read here,
        the parse in a background thread. Never raises: a failure is an unreadable view (sent by the timer)."""
        job = self._hist_next
        if job is None or self._hist_job is not None:
            return
        self._hist_next = None
        if job.controller is not self.ctx.controller:
            return                                          # the map changed: the page asks again
        job.t0 = self.clock()
        self._hist_job = job
        try:
            path, job.open_id = self._hist_source(job.controller)
            if path is None:
                job.finish(_empty_history(job.limit, job.offset))
                return
            job.raw = SH.read_raw(path)
            self.start(job.run)
        except Exception:
            self._hist_failed("the history view's read")
            job.finish(_empty_history(job.limit, job.offset, readable=False))


HISTORY_ARGS = {"limit", "offset", "request", "since", "map_id", "statuses"}
MAP_ID_MAX = 40                         # a map filter's id: a catalog id is 9 digits


def _history_args(a):
    """dash.history's arguments checked (Rejected, nothing done, for anything else) -> its filters for view()."""
    def bad():
        return Rejected(f'expected {{}} or any of {{"limit": 1-{SH.PAGE_MAX}, "offset": 0 or more, "request": 0 or more, '
                        f'"since": epoch seconds, "map_id": a map id, "statuses": [statuses]}} (null: no filter)')
    if not isinstance(a, dict) or set(a) - HISTORY_ARGS:
        raise bad()
    for k, lo, hi in (("limit", 1, SH.PAGE_MAX), ("offset", 0, SH.OFFSET_MAX), ("request", 0, REQUEST_MAX)):
        v = a.get(k, lo)
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise bad()
    since, map_id, statuses = a.get("since"), a.get("map_id"), a.get("statuses")
    if since is not None and (not isinstance(since, (int, float)) or isinstance(since, bool) or not math.isfinite(since)
                              or not 0 <= since <= 1e11):
        raise bad()
    if map_id is not None and (not isinstance(map_id, str) or not 0 < len(map_id) <= MAP_ID_MAX):
        raise bad()
    if statuses is not None and (not isinstance(statuses, list) or len(statuses) > len(SH.STATUSES)
                                 or any(x not in SH.STATUSES for x in statuses)):
        raise bad()
    return {"since": since, "map_id": map_id, "statuses": None if statuses is None else tuple(statuses)}


class _HistoryJob:
    """One dash.history request. run() (a background thread) parses bytes read on the UI thread; it opens no file. The
    bytes are dropped once parsed; view and done are read by the UI thread after done is set."""

    def __init__(self, controller, request, limit, offset, filters=None):
        self.controller, self.request, self.limit, self.offset = controller, request, limit, offset
        self.filters = dict(filters or {})
        self.raw = self.open_id = self.view = None
        self.t0 = 0.0
        self.done = threading.Event()

    def run(self):
        try:
            self.view = SH.view(None, self.open_id, self.limit, self.offset, raw=self.raw, **self.filters)   # never raises
        except Exception:                                   # defensive: the timer then sends an unreadable view
            log.exception("dashboard: the session history view failed")
        finally:
            self.raw = None
            self.done.set()

    def finish(self, view):
        self.view, self.raw = view, None
        self.done.set()


def _empty_history(limit, offset, readable=True):
    """A dash.history view with no runs (readable: no store, so no history is written; not readable: a failed read)."""
    return {"schema": SH.VIEW_SCHEMA, "readable": readable, "count": 0, "count_all": 0, "offset": offset, "limit": limit,
            "more": False, "corrupt_lines": 0, "sessions": [], "totals": SH.totals([]), "maps": [], "status_counts": {}}


def _thread(fn):
    threading.Thread(target=fn, name="dash-history", daemon=True).start()


def _qt_ticker(callback):
    from PySide6.QtCore import QTimer
    t = QTimer()
    t.timeout.connect(callback)
    return t


COMMANDS = ("state", "reset", "readiness", "resources", "history")


def handlers(ctx, ticker=None, clock=time.monotonic, factory=None, wall=time.time, sampler=None, history=None,
             start=None):
    """The dash.* commands for CommandBridge.extend (one Dashboard per shell; handler.__self__ is the Dashboard). The
    Dashboard's timer starts here."""
    d = Dashboard(ctx, ticker, clock, factory, wall, sampler, history, start)
    return {f"dash.{n}": getattr(d, f"dash_{n}") for n in COMMANDS}
