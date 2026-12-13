"""Phone notifications about a Smart Patrol run with game input (v0.1.7, owner list 2026-12-13). UI-framework
independent: the user's preferences, the texts, the periodic status timing and the delivery status. No network here:
the farm panel (msbot/ui/farm_panel.py) decides WHEN and sends through its transport (msbot.notify.push, on its own
daemon thread).

When (the farm panel):
- STARTED: once per run, after the whole start chain succeeded (guard, verification, input check, F12, R-B8,
  run.start) and the run is running; never before;
- FINISHED: once per run, when the run ends BY ITSELF at its session time limit (the executor's "session time limit"
  stop) with no key named as possibly still down. It takes the run's ONE stop push (FarmPanel._sp_push: sp["pushed"]),
  so a completion push and a stop push never both fire for one end;
- STATUS (optional, off by default): every 15 / 30 / 60 minutes while the run runs, from the panel's refresh (UI
  thread), never before the start chain finished or once a stop push claimed the run;
- STOPPED / KEY / LIE_DETECTOR / WRONG_MAP: the existing pushes, unchanged in content and conditions. The STOPPED push
  (an unexpected stop) can be switched off; KEY (a stop that names a key that may still be down), the Lie Detector and
  the wrong-map alerts are always sent when a channel is set.
Nothing is sent without a channel (the delivery status then says "channel not set").

Preferences: optional app settings (config.json, next to "ntfy_topic"); absent or not understood = the default. The
0.1.6 code keeps unknown app settings as they are (ConfigStore.load_app merges, save_app writes the dict back), so a
config saved here still loads there (rollback).

EXP: as the Dashboard shows it (webui/src/screens/dashboard/stats.ts figure): the exact gain, a range "lo-hi", "at least
lo" while only a lower bound is known, or "not read yet"; omitted when the statistics are not available."""
import math
import threading
import time

# notification kinds (the delivery status names them)
TEST, STARTED, FINISHED, STATUS, STOPPED, KEY, LIE_DETECTOR, WRONG_MAP = (
    "test", "started", "finished", "status", "stopped", "key", "lie_detector", "wrong_map")
LABELS = {TEST: "Test", STARTED: "Session started", FINISHED: "Session finished", STATUS: "Status update",
          STOPPED: "Unexpected stop", KEY: "Key may still be down", LIE_DETECTOR: "Lie Detector",
          WRONG_MAP: "Wrong map"}
NO_CHANNEL = "channel not set"

STATUS_MINUTES = (15, 30, 60)
SETTING = {"started": "notify_started", "finished": "notify_finished", "stops": "notify_stops",
           "status": "notify_status", "status_min": "notify_status_min"}      # the app settings' names
DEFAULTS = {"started": True, "finished": True, "stops": True, "status": False, "status_min": 15}
PREF_OF = {STARTED: "started", FINISHED: "finished", STATUS: "status", STOPPED: "stops"}   # other kinds: always

TITLES = {STARTED: "MapleStory: Smart Patrol started", FINISHED: "MapleStory: Smart Patrol finished",
          STATUS: "MapleStory: Smart Patrol status"}
PRIORITY = {STARTED: "default", FINISHED: "default", STATUS: "low"}
TAGS = {STARTED: "arrow_forward", FINISHED: "checkered_flag", STATUS: "bar_chart"}


# ------------------------------------------------------------------------------------------------ preferences
def _valid(name, v):
    if name == "status_min":
        return isinstance(v, int) and not isinstance(v, bool) and v in STATUS_MINUTES
    return isinstance(v, bool)


def prefs(settings):
    """The preferences {started, finished, stops, status, status_min} of the app settings dict; a value absent or not
    understood is its default. Never raises."""
    s = settings if isinstance(settings, dict) else {}
    out = {}
    for name, default in DEFAULTS.items():
        v = s.get(SETTING[name], default)
        out[name] = v if _valid(name, v) else default
    return out


def wanted(settings, kind):
    """Does the user want notifications of `kind`? Kinds without a preference (the Lie Detector, wrong map, a key that
    may still be down, the test): always."""
    p = PREF_OF.get(kind)
    return True if p is None else prefs(settings)[p]


def setting_changes(args):
    """The app settings to save for the page's {name: value} (any non-empty subset of DEFAULTS' names), checked
    strictly; ValueError (nothing to save) for anything else."""
    if not isinstance(args, dict) or not args or set(args) - set(DEFAULTS):
        raise ValueError(f"expected some of: {', '.join(DEFAULTS)}")
    for name, v in args.items():
        if not _valid(name, v):
            raise ValueError(f"{name}: expected one of {', '.join(map(str, STATUS_MINUTES))} minutes"
                             if name == "status_min" else f"{name}: expected true or false")
    return {SETTING[name]: v for name, v in args.items()}


# ------------------------------------------------------------------------------------------------ texts
def duration_text(s):
    """45 -> "45 s", 750 -> "12 min", 3930 -> "1 h 05 min" (whole units, rounded down: the Dashboard's duration());
    None for an unknown or negative time."""
    if s is None or isinstance(s, bool) or not isinstance(s, (int, float)) or not math.isfinite(s) or s < 0:
        return None
    t = int(s)
    if t < 60:
        return f"{t} s"
    m = t // 60
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60:02d} min"


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def exp_text(snap):
    """The session's EXP gained as the Dashboard shows it (stats.ts figure): exact "12,345", a range "12,000-12,500"
    (low rounded down, high rounded up), "at least 12,000" while only a lower bound is known, else "not read yet".
    None without a statistics snapshot (nothing is said about EXP then)."""
    if snap is None:
        return None
    exact = _num(getattr(snap, "exp_gained", None))
    if exact is not None:
        return f"{round(exact):,}"
    rng = getattr(snap, "exp_gained_range", None)
    try:
        lo, hi = rng
    except (TypeError, ValueError):
        return "not read yet"
    lo, hi = _num(lo), _num(hi)
    if lo is None:
        return "not read yet"
    low = f"{math.floor(lo):,}"
    if hi is None:
        return f"at least {low}"
    high = f"{math.ceil(hi):,}"
    return low if low == high else f"{low}-{high}"


def _figures(snap):
    """" EXP gained: ... Level ..." (each part only when known), or ""."""
    out = ""
    e = exp_text(snap)
    if e is not None:
        out += f" EXP gained: {e}."
    lvl = _num(getattr(snap, "level", None)) if snap is not None else None
    if lvl is not None:
        out += f" Level {int(lvl)}."
    return out


def started_text(limit_s):
    d = duration_text(limit_s)
    return f"Smart Patrol started. It stops by itself after {d}." if d else "Smart Patrol started."


def finished_text(elapsed_s, snap):
    d = duration_text(elapsed_s)
    return ("Session time is over: Smart Patrol stopped" + (f" after {d}." if d else ".")) + _figures(snap)


def status_text(elapsed_s, paused, snap):
    d = duration_text(elapsed_s) or "unknown time"
    head = (f"Paused - MapleStory is not in focus ({d} since the start)." if paused else f"Running for {d}.")
    return head + _figures(snap)


def status_due(now, t0, last, minutes):
    """A periodic status is due `minutes` after the run's start (t0), then `minutes` after the previous one (last)."""
    base = t0 if last is None else last
    return now - base >= minutes * 60


def dashboard_figures(dash, controller):
    """The Dashboard's session figures (msbot.ui.dashboard_commands.Dashboard: DashboardStats.snapshot) while it
    follows a farm session of `controller` (running, or stopped and not cleared), else None. Read-only (public
    attributes only); any thread; never raises."""
    try:
        if dash is None or controller is None or getattr(dash, "controller", None) is not controller:
            return None
        stats = getattr(dash, "stats", None)
        if stats is None:
            return None
        snap = stats.snapshot(dash.clock())
        return None if getattr(snap, "state", "idle") == "idle" else snap
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------ delivery status
class Delivery:
    """The LAST notification: its kind, local time and result - "sending", "sent" (ntfy.sh accepted it; delivery to
    the phone is never confirmed) or "failed" with a reason. Thread-safe (the UI, run and push threads). A result that
    arrives after a newer notification began is not shown (the newer one is the last)."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._seq = 0
        self._last = None

    def begin(self, kind):
        """A notification of `kind` is being sent: it is the last one now. -> its token for done()."""
        at = time.strftime("%H:%M:%S", time.localtime(self.clock()))
        with self._lock:
            self._seq += 1
            self._last = {"kind": kind, "label": LABELS.get(kind, str(kind)), "at": at, "state": "sending",
                          "detail": ""}
            return self._seq

    def done(self, token, ok, detail=""):
        with self._lock:
            if token == self._seq and self._last is not None:
                self._last["state"] = "sent" if ok else "failed"
                self._last["detail"] = "" if ok else str(detail or "unknown reason")[:160]

    def failed(self, kind, detail):
        """A notification of `kind` that could not be sent at all (e.g. no channel)."""
        self.done(self.begin(kind), False, detail)

    def last(self):
        with self._lock:
            return None if self._last is None else dict(self._last)
