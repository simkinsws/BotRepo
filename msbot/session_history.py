"""Local session history (V1 foundation, 2026-12-13): one record per farm run, in a bounded, append-only JSON-lines file
in the app's data folder. Offline, text only, no UI. Nothing here sends a key, reads a frame or stops a run.

FILE: <data folder>/session_history.jsonl (path_for(root)). The app's data folder is its controller's store.root - the
folder of its settings, logs and run folders (data_maps; data_lab in the lab; the per-user folder in release). UTF-8
(ASCII in practice), one JSON object per line. EVERY line is a COMPLETE record of one run (`id`); a later line of the
same id replaces the earlier ones: the start line (status "running"), a progress line about once a minute (the host's
running-statistics line, msbot.ui.dashboard_commands.LOG_S) and the end line. Readers take the LAST line of each id, in
the order the runs first appeared. A new file: older versions never read it, nothing else on disk changes.

Record (SCHEMA 1). None = unknown, never 0; every None figure has its reason in `unknown` ({field: reason}; stats fields
as "stats.<name>", one "stats.exp" for the EXP figures, "stats" while there are no figures yet):
  schema, id, app_version,
  mode            the farm loop's mode ("smart_patrol" = game input; development: "smart_patrol_dry", FarmLoop modes)
  log_mode        "detailed" / "standard" (a Smart Patrol input run's run-log mode, decided at its Start), else None
  run_folder      the NAME of the run's text-evidence folder below smart_patrol_runs (never a path), else None
  map_id, map_name   the run's own map id; the name from the map-name catalog (msbot.map_names) when it has one
  status          "running" | "completed" (ended by its time limit) | "stopped_by_user" (a Stop button) |
                  "emergency_stop" (the user's emergency stop: F12 or an emergency-stop button) | "app_closed" (the app
                  or its map was closed during the run) | "restarted" (a new Start replaced the run) | "stopped" (a
                  safety or functional stop; end_reason says which) | "error" | "interrupted" (no end recorded: a
                  crash, a forced close, the PC shutting down - set by the reader / the next start). Owner 2026-12-13
                  (H-1 / H-2 / H-3): app close, the emergency stop and a restart each have their own status.
  end_reason      the run's own stop text, unchanged (clipped to TEXT_MAX)
  started_at, started_local, ended_at, ended_local    ISO 8601 to the second: UTC (+00:00) and the local offset
  last_seen_at    UTC: the latest moment the run was known to run (the start, each progress line, the end)
  duration_s      the run's length by the host's monotonic clock (None until it ended; never for "interrupted")
  duration_min_s  how long it is known to have run (= duration_s once ended; the bound of an "interrupted" run)
  stats           None before the first figures, else (stats_from): scope ("run", or "since_reset" after a Dashboard
                  Reset during the run) and reset_at; final (True: taken at the end; False: as of last_seen_at);
                  exp_exactness "exact" | "range" | "at_least" | "unknown"; exp_gained (exact only), exp_gained_min,
                  exp_gained_max (None while "at_least" / "unknown"); exp_per_hour (exact only), exp_per_hour_min /
                  _max; levels_gained (None when not every level change is determined), levels_gained_min; level (the
                  last level read); attack_bursts, hp_potions, mp_potions (the run's own counts); exp_note (the
                  provider's unresolved text)
  unknown         {field: reason}
The figures are the EXISTING providers' values passed on: msbot.dashboard_stats.DashboardSnapshot (EXP, levels, EXP per
hour; its exactness rules) and the run's FarmStatus counts. Nothing is estimated here.

BOUND: MAX_RECORDS runs (1,000). When a run begins and the file holds more than COMPACT_LINES lines (2,000) or
COMPACT_BYTES bytes (4 MiB), it is compacted: rewritten atomically (a temporary file beside it, then os.replace) with
the last line of each of the newest MAX_RECORDS - 1 runs, corrupt lines dropped. So the file holds at most COMPACT_LINES
lines / about COMPACT_BYTES, plus the current run's lines (one per minute of the run). A record line is about 1 KB
(measured 0.6-1.1 KB). Cost on the UI thread (measured, lab desktop): an append about 1 ms; the first begin() of a
process about 20 ms (it reads the file); a compaction of a full file about 60 ms (once every few dozen runs). A reader
reads at most READ_MAX bytes (the file's tail).

INCOMPLETE RUNS: a "running" record of an EARLIER process (the app is single-instance) has no end: the reader shows it
as "interrupted" (end and duration unknown, duration_min_s the bound, EXP "at_least" from its last figures), and the
first begin() of a process writes that conversion to the file once.

FAILURES: a write that fails is logged ONCE (per SessionHistory) and counted (errors); it never raises, never retries in a
loop and never blocks: one small append per call, a file read only at the first begin() of a process and at compaction.
The reader skips corrupt or partial lines (counted in its info) and keeps every field it does not know, so a later
version's records survive this reader (and its compaction) unchanged. A failed read never compacts (nothing is lost).
Not thread-safe across processes: one app instance writes it (msbot.single_instance)."""
import json
import logging
import math
import os
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("msbot.session_history")

SCHEMA = 1
FILE_NAME = "session_history.jsonl"
MAX_RECORDS = 1000              # runs kept (the bound); compaction keeps the newest
COMPACT_LINES = 2 * MAX_RECORDS  # a begin() compacts above this many lines ...
COMPACT_BYTES = 4 * 2**20       # ... or this many bytes
READ_MAX = 32 * 2**20           # a reader reads at most the file's last READ_MAX bytes
TEXT_MAX = 1000                 # a stored text (stop reason, note) is clipped to this many characters

RUNNING, COMPLETED, STOPPED_BY_USER, STOPPED, ERROR, INTERRUPTED = (
    "running", "completed", "stopped_by_user", "stopped", "error", "interrupted")
EMERGENCY_STOP, APP_CLOSED_STATUS, RESTARTED = "emergency_stop", "app_closed", "restarted"     # owner H-1 / H-2 / H-3
STATUSES = (RUNNING, COMPLETED, STOPPED_BY_USER, EMERGENCY_STOP, APP_CLOSED_STATUS, RESTARTED, STOPPED, ERROR,
            INTERRUPTED)
EXACT, RANGE, AT_LEAST, UNKNOWN = "exact", "range", "at_least", "unknown"

APP_CLOSED = "the app (or its map) was closed while the run was active"
NO_END = "no end was recorded: the app ended without recording the run's end (for example a crash, a forced close or " \
         "the PC shutting down)"
NOT_ENDED = "the run has not ended yet"
NO_REASON = "the run's stop reason could not be read"
NO_FIGURES = "no session figures were recorded"

# The stop texts classify() reads (they are the runs' own, unchanged): the executor's time limit
# (msbot.smart_patrol.executor: "session time limit <s> s"), the Stop buttons (msbot.ui.farm_panel / shell facade:
# "stopped by user ..."), the emergency stop latch ("emergency stop: <EmergencyStop.reason>"; the user's own triggers:
# the buttons "UI button" / "React UI button" and the hotkey "hotkey (vk 0x..) pressed"), the run errors
# ("error: <type>: ..."; a run that did not start: "not started: ..."; a failed stop step: "... stop step failed: ...").
_TIME_LIMIT = "session time limit"
_USER_STOP = "stopped by user"
_ESTOP = "emergency stop: "
_ESTOP_BY_USER = ("ui button", "hotkey (")
_ERRORS = ("error:", "not started:")
_RESTARTED = "restarted"         # the farm panel's stop reason when a new Start replaces a run (kept explicit, H-3)
_STOP_FAILED = "stop step failed"


# ---------------------------------------------------------------------------------------------- small helpers
def path_for(root):
    """The history file of the data folder `root`."""
    return Path(root) / FILE_NAME


def default_path():
    """The app's history file: below msbot.maplib.user_data_dir() (the React app's store.root)."""
    from . import maplib
    return path_for(maplib.user_data_dir())


def _count(v):
    """A count: an int >= 0, else None (a bool, a negative or a float too)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _num(v):
    """A finite number (int kept an int), else None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _rounded(v, nd=1):
    v = _num(v)
    return v if v is None or isinstance(v, int) else round(v, nd)


def _text(v):
    if v is None:
        return None
    s = str(v)
    return s if len(s) <= TEXT_MAX else s[:TEXT_MAX - 3] + "..."


def iso(wall):
    """(UTC, local) ISO 8601 strings to the second of the epoch time `wall`; (None, None) when it is not a time."""
    try:
        u = datetime.fromtimestamp(float(wall), timezone.utc)
        return u.isoformat(timespec="seconds"), u.astimezone().isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError, TypeError):
        return None, None


def map_name(map_id):
    """The map-name catalog's label of `map_id` ("name (street)"), or None when it has no name (never a placeholder)."""
    if map_id is None:
        return None
    from . import map_names as MN
    e = MN.load().get(MN.norm_id(map_id) or str(map_id))
    if not isinstance(e, dict) or not e.get("name"):
        return None
    return f"{e['name']} ({e['street']})" if e.get("street") else str(e["name"])


def classify(reason):
    """The status of a run that ended with the stop text `reason` (the run's own text, unchanged): COMPLETED (its time
    limit), STOPPED_BY_USER (a Stop button), EMERGENCY_STOP (the emergency stop the user triggered: a button or the
    hotkey; owner H-2: never mixed with an ordinary Stop), RESTARTED (a new Start replaced the run; H-3), ERROR (a run
    error, a run that did not start, a stop step that failed), else STOPPED (a safety or functional stop - the
    emergency-stop latch fired by a failed watch included, which is not the user's; also a missing reason). The app
    being closed (APP_CLOSED_STATUS, H-1) is the host's own verdict (end(status=...)), not a stop text."""
    low = str(reason or "").strip().lower()
    if not low:
        return STOPPED
    if low.startswith(_ERRORS) or _STOP_FAILED in low:
        return ERROR
    if low.startswith(_TIME_LIMIT):
        return COMPLETED
    if low.startswith(_USER_STOP):
        return STOPPED_BY_USER
    if low.startswith(_ESTOP) and any(k in low[len(_ESTOP):] for k in _ESTOP_BY_USER):
        return EMERGENCY_STOP
    if low == _RESTARTED or low.startswith(_RESTARTED + " "):
        return RESTARTED
    return STOPPED


# ---------------------------------------------------------------------------------------------- figures
def stats_from(dash, run=None, scope="run", reset_at=None, final=False):
    """(stats dict, {stats.<field>: reason}) of one msbot.dashboard_stats.DashboardSnapshot `dash` (None: unreadable) and
    the run's status `run` (its FarmStatus: attacks, hp_potions, mp_potions; None: unreadable). The provider's values
    unchanged; None = unknown. Duck-typed: anything unreadable is unknown, never an error."""
    unk = {}
    g = (lambda name: getattr(dash, name, None)) if dash is not None else (lambda name: None)
    rng = g("exp_gained_range")
    lo, hi = (rng[0], rng[1]) if isinstance(rng, (tuple, list)) and len(rng) == 2 else (None, None)
    lo, hi, exact = _num(lo), _num(hi), _num(g("exp_gained"))
    note = _text(g("unresolved"))
    prange = g("exp_per_hour_range")
    plo, phi = (prange[0], prange[1]) if isinstance(prange, (tuple, list)) and len(prange) == 2 else (None, None)
    if dash is None:
        ex, why = UNKNOWN, NO_FIGURES
    elif g("unknown") is True or lo is None:
        ex, why = UNKNOWN, "no EXP value was confirmed on the status bar during the run"
    elif exact is not None:
        ex, why = EXACT, None
    elif hi is None:
        ex, why = AT_LEAST, "only a lower bound is known: " + (note or "a stretch was not accounted")
    else:
        ex, why = RANGE, "only a range is known: " + (note or "the readings do not pin the figure")
    s = {"scope": scope, "reset_at": reset_at, "final": bool(final), "exp_exactness": ex,
         "exp_gained": exact if ex == EXACT else None,
         "exp_gained_min": exact if ex == EXACT else (lo if ex != UNKNOWN else None),
         "exp_gained_max": exact if ex == EXACT else (hi if ex == RANGE else None),
         "exp_per_hour": _rounded(g("exp_per_hour")) if ex == EXACT else None,
         "exp_per_hour_min": _rounded(plo) if ex in (RANGE, AT_LEAST) else None,
         "exp_per_hour_max": _rounded(phi) if ex == RANGE else None,
         "levels_gained": _count(g("levels_gained")), "levels_gained_min": _count(g("levels_gained_min")),
         "level": _count(g("level")), "exp_note": note}
    if why is not None:                             # one reason for every EXP figure that is None ("stats.exp")
        unk["stats.exp"] = why
    elif s["exp_per_hour"] is None:
        unk["stats.exp_per_hour"] = "not measured: the session figures cover no time"
    if s["levels_gained"] is None:
        unk["stats.levels_gained"] = (NO_FIGURES if dash is None else
                                      "not every level change was determined" + (f": {note}" if note else ""))
    if s["levels_gained_min"] is None:
        unk["stats.levels_gained_min"] = NO_FIGURES if dash is None else "no EXP value was confirmed"
    if s["level"] is None:
        unk["stats.level"] = NO_FIGURES if dash is None else "the level was not read"
    for key, attr in (("attack_bursts", "attacks"), ("hp_potions", "hp_potions"), ("mp_potions", "mp_potions")):
        s[key] = _count(getattr(run, attr, None)) if run is not None else None
        if s[key] is None:
            unk[f"stats.{key}"] = "the run's status could not be read" if run is None else "not reported by this run"
    return s, unk


def interrupted(rec):
    """A copy of record `rec` (a "running" line of a run whose end was never recorded) as INTERRUPTED: no end, no
    reason, the duration only bounded (duration_min_s), the figures as of last_seen_at, EXP at most a lower bound.
    Every other field (a later version's too) is kept."""
    r = dict(rec)
    unk = dict(r["unknown"]) if isinstance(r.get("unknown"), dict) else {}
    r.update(status=INTERRUPTED, end_reason=None, ended_at=None, ended_local=None, duration_s=None)
    bound = _num(r.get("duration_min_s"))
    unk.update({"end_reason": NO_END, "ended_at": NO_END,
                "duration_s": NO_END + (f"; it ran at least {bound:.0f} s" if bound is not None else "")})
    s = r.get("stats")
    if isinstance(s, dict):
        s = dict(s)
        s["final"] = False
        why = f"the run's end was not recorded: a lower bound as of {r.get('last_seen_at')}"
        if s.get("exp_exactness") in (EXACT, RANGE, AT_LEAST) and _num(s.get("exp_gained_min")) is not None:
            s["exp_exactness"] = AT_LEAST
            for k in ("exp_gained", "exp_gained_max", "exp_per_hour", "exp_per_hour_min", "exp_per_hour_max"):
                s[k] = None
            unk["stats.exp"] = why
            unk.pop("stats.exp_per_hour", None)
        if "levels_gained" in s:
            s["levels_gained"] = None
            unk["stats.levels_gained"] = why
        r["stats"] = s
    r["unknown"] = unk
    return r


# ---------------------------------------------------------------------------------------------- reading
def read(path):
    """(records, info) of the history file at `path`. records: the LAST line of each id, in the order the ids first
    appeared (oldest run first), every field kept. info: {"lines", "corrupt", "bytes", "error"}: non-empty lines seen,
    lines skipped (not JSON, not an object with a string id, cut off), the file's size, and the read error (None: read).
    A missing file is an empty history. Reads at most READ_MAX bytes (the tail; its first, cut line is skipped).
    = parse(read_raw(path)): the file I/O and the parsing are separate so that a history view can read the bytes on the
    UI thread (about 1 ms) and parse them elsewhere (dash.history), never opening the file off the UI thread."""
    return parse(read_raw(path))


def read_raw(path):
    """The file part of read(): (raw bytes or None, info, cut). None: a missing file (info unchanged) or a read error
    (info["error"]). cut: the file was over READ_MAX (raw is its tail). The bytes are not kept anywhere else."""
    info = {"lines": 0, "corrupt": 0, "bytes": 0, "error": None}
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = info["bytes"] = f.tell()
            cut = size > READ_MAX
            f.seek(size - READ_MAX if cut else 0)
            return f.read(), info, cut
    except FileNotFoundError:
        return None, info, False
    except OSError as e:
        info["error"] = f"{type(e).__name__}: {e}"
        return None, info, False


def parse(raw):
    """The parsing part of read(): (records, info) of read_raw()'s result `raw`. Pure (no file access): safe in any
    thread on bytes read elsewhere."""
    data, info, cut = raw
    info = dict(info)
    if data is None:
        return [], info
    lines = data.split(b"\n")
    if cut:
        lines, info["corrupt"] = lines[1:], 1
    by_id = {}
    for line in lines:
        if not line.strip():
            continue
        info["lines"] += 1
        try:
            rec = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            info["corrupt"] += 1
            continue
        if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or not rec["id"]:
            info["corrupt"] += 1
            continue
        by_id[rec["id"]] = rec            # a later line of the same id replaces it (its first position kept)
    return list(by_id.values()), info


def load(path, open_id=None, raw=None):
    """(records, info) as read(), with every "running" record but `open_id` (the run this process is recording) shown as
    INTERRUPTED. Oldest run first. raw: read_raw()'s result to parse instead of reading `path` (path is then unused)."""
    records, info = read(path) if raw is None else parse(raw)
    return [interrupted(r) if r.get("status") == RUNNING and r.get("id") != open_id else r for r in records], info


def totals(records):
    """Simple totals of `records` (load()'s): sessions and the count per status; play time - play_time_s (the runs with
    a known duration), play_time_unknown (runs without one), play_time_min_s (adds the known part of running /
    interrupted runs); EXP - exp_gained (the exact sum, only when every run's EXP is exact), exp_gained_min (the sum of
    the lower bounds: a run with unknown EXP adds nothing, gross EXP is never negative), exp_gained_max (None when any
    run has no upper bound), exp_unknown (runs whose EXP is unknown)."""
    by = Counter()
    play = play_min = 0.0
    play_unknown = exp_unknown = 0
    exp_min = exp_max = 0
    all_exact, max_known = True, True
    for r in records:
        by[str(r.get("status"))] += 1
        d, dm = _num(r.get("duration_s")), _num(r.get("duration_min_s"))
        if d is not None:
            play += d; play_min += d
        else:
            play_unknown += 1
            play_min += dm or 0.0
        s = r.get("stats") if isinstance(r.get("stats"), dict) else {}
        ex, lo, hi = s.get("exp_exactness"), _num(s.get("exp_gained_min")), _num(s.get("exp_gained_max"))
        if ex not in (EXACT, RANGE, AT_LEAST) or lo is None:
            exp_unknown += 1
            all_exact = max_known = False
            continue
        exp_min += lo
        if ex != EXACT:
            all_exact = False
        if hi is None:
            max_known = False
        else:
            exp_max += hi
    return {"sessions": len(records), "by_status": dict(by), "play_time_s": round(play, 1),
            "play_time_unknown": play_unknown, "play_time_min_s": round(play_min, 1),
            "exp_gained": exp_min if all_exact and records else None, "exp_gained_min": exp_min,
            "exp_gained_max": exp_max if max_known else None, "exp_unknown": exp_unknown}


# ---------------------------------------------------------------------------------------------- the history view
VIEW_SCHEMA = 1
PAGE = 50                       # a view's default page: the newest 50 runs
PAGE_MAX = 100                  # ... at most this many runs per view
OFFSET_MAX = 1_000_000
VIEW_TEXT = ("id", "app_version", "mode", "map_id", "map_name", "status", "end_reason", "started_at", "started_local",
             "ended_at", "ended_local", "last_seen_at")
VIEW_NUM = ("duration_s", "duration_min_s")


def _str(v):
    return _text(v) if isinstance(v, str) else None


def _scalar(v):
    """A JSON-safe scalar of a stored value: a bool, a finite number, a (clipped) text, else None."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, str):
        return _text(v)
    return _number(v)


def _number(v):
    """A stored number (int or float, finite), else None - a text is never read as a number here."""
    return _num(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _row(r):
    """One run of a view: the list's fields of record `r` (load()'s), JSON-safe; a stored value of the wrong type is
    None (unknown), never guessed. stats: the record's figures as stored (scalars only), None before the first ones;
    unknown: the record's {field: reason}."""
    row = {k: _str(r.get(k)) for k in VIEW_TEXT}
    row.update({k: _number(r.get(k)) for k in VIEW_NUM})
    s = r.get("stats")
    row["stats"] = {str(k): _scalar(v) for k, v in s.items()} if isinstance(s, dict) else None
    u = r.get("unknown")
    row["unknown"] = {k: _text(v) for k, v in u.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(u, dict) else {}
    return row


def _started(r):
    """The epoch time (s) of record `r`'s started_at, or None when it has none or it cannot be read."""
    v = r.get("started_at")
    if not isinstance(v, str):
        return None
    try:
        return datetime.fromisoformat(v).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _maps(records):
    """The maps of `records` for a map filter: [{id, name, count}], most runs first; a run without a map id is not
    listed; the name is the newest run's that has one (None: the catalog had none)."""
    by = {}
    for r in records:
        mid = r.get("map_id")
        if not isinstance(mid, str) or not mid:
            continue
        m = by.setdefault(mid, {"id": mid, "name": None, "count": 0})
        m["count"] += 1
        if isinstance(r.get("map_name"), str) and r["map_name"]:
            m["name"] = _text(r["map_name"])
    return sorted(by.values(), key=lambda m: (-m["count"], m["name"] or m["id"]))


def view(path, open_id=None, limit=PAGE, offset=0, raw=None, since=None, map_id=None, statuses=None):
    """READ-ONLY view of the history file at `path` for a history list (msbot.ui.dashboard_commands dash.history):
    {schema, readable, count, count_all, offset, limit, more, corrupt_lines, sessions, totals, maps, status_counts}.
    Filters (None: not filtered): since - runs that started at or after this epoch time (s; a run whose start cannot be
    read is left out); map_id - that map's runs; statuses - runs with one of these statuses (as shown: an unfinished run
    of an earlier process is "interrupted"). sessions: the filtered runs newest first, `offset` skipped, at most `limit`
    (1..PAGE_MAX); every "running" run but `open_id` (the run this process is recording) shown as INTERRUPTED (load()).
    count: the filtered runs; count_all: every run in the file; more: older filtered runs beyond this page; totals:
    totals() of the filtered runs; maps: _maps() of EVERY run (the map filter's choices); status_counts: {status: n} of
    the runs within the date and map filters (the status filter ignored: its choices); corrupt_lines: the lines skipped
    (read()). readable False: the file could not be read (logged; nothing in the view - never an error text with a
    path). A missing file is an empty history. Never writes, never raises (a failure is an unreadable view), JSON-safe.
    raw: read_raw()'s result to use instead of reading `path` - then no file is opened (pure: dash.history parses it
    off the UI thread)."""
    limit = max(1, min(PAGE_MAX, int(limit)))
    offset = max(0, min(OFFSET_MAX, int(offset)))
    out = {"schema": VIEW_SCHEMA, "readable": True, "count": 0, "count_all": 0, "offset": offset, "limit": limit,
           "more": False, "corrupt_lines": 0, "sessions": [], "totals": totals([]), "maps": [], "status_counts": {}}
    try:
        records, info = load(path, open_id, raw)
        if info["error"] is not None:
            log.warning("session history: the history could not be read: %s", info["error"])
            out["readable"] = False
            return out
        scoped = [r for r in records
                  if (since is None or ((t := _started(r)) is not None and t >= since))
                  and (map_id is None or r.get("map_id") == map_id)]
        chosen = scoped if statuses is None else [r for r in scoped if r.get("status") in statuses]
        newest = chosen[::-1]
        out.update(count=len(chosen), count_all=len(records), more=len(newest) > offset + limit,
                   corrupt_lines=int(info["corrupt"]), sessions=[_row(r) for r in newest[offset:offset + limit]],
                   totals=totals(chosen), maps=_maps(records),
                   status_counts=dict(Counter(str(r.get("status")) for r in scoped)))
        json.dumps(out, allow_nan=False)            # JSON-safe, or the unreadable view below
        return out
    except Exception:
        log.exception("session history: the history view failed")
        return {**out, "readable": False, "count": 0, "count_all": 0, "more": False, "sessions": [],
                "totals": totals([]), "maps": [], "status_counts": {}}


# ---------------------------------------------------------------------------------------------- writing
def _dump(rec):
    return json.dumps(rec, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class SessionHistory:
    """The history file of one data folder. The host calls begin() when a run starts, progress() now and then (about
    once a minute) while it runs, mark_reset() when its statistics restart during the run (a Dashboard Reset), and end()
    when it ends. `now` is the host's monotonic clock (s), `wall` the epoch time (s); both default to the system's.
    Every method returns normally (never raises): a failure is logged once and counted in `errors`."""

    def __init__(self, path, max_records=MAX_RECORDS, version=None):
        self.path = Path(path)
        self.max_records = max(2, int(max_records))
        self.compact_lines = 2 * self.max_records      # COMPACT_LINES for the default bound
        self.compact_bytes = COMPACT_BYTES
        self.version = version
        self.errors = 0
        self._warned = False
        self._lock = threading.Lock()
        self._checked = False           # the file was read once by this process (interrupted runs converted)
        self._lines = self._bytes = 0   # lines / bytes in the file, as far as this process knows
        self._open = None               # the run being recorded: {"base", "unknown", "t0", "scope", "reset_at", ...}

    @property
    def open_id(self):
        o = self._open
        return None if o is None else o["base"]["id"]

    # ------------------------------------------------------------------ host calls
    def begin(self, now=None, wall=None, mode=None, map_id=None, log_mode=None, run_folder=None, name=None):
        """A run starts: its start line ("running"). Returns its id, or None when nothing could be prepared. `name`:
        the map's name (default: map_name(map_id))."""
        now, wall = _clock(now), _wall(wall)
        with self._lock:
            try:
                if self._open is not None:          # defensive: a run whose end was never given
                    self._close(now, wall, None, STOPPED, "a new run began before this run's end was seen")
                self._open = self._new(now, wall, mode, map_id, log_mode, run_folder, name)
                lines = self._prepare()
                lines.append(_dump(self._line(RUNNING, now, wall)))
                self._write(lines)
                return self.open_id
            except Exception as e:
                self._failed("begin", e)
                return self.open_id

    def progress(self, dash=None, run=None, now=None, wall=None):
        """The run is still running: its figures so far (stats_from(dash, run)) and last_seen_at, as one line."""
        now, wall = _clock(now), _wall(wall)
        with self._lock:
            try:
                if self._open is None:
                    return False
                self._figures(dash, run, final=False)
                self._write([_dump(self._line(RUNNING, now, wall))])
                return True
            except Exception as e:
                self._failed("progress", e)
                return False

    def mark_reset(self, wall=None):
        """The host's statistics restarted during the run (a Dashboard Reset): the figures from here on cover only the
        time since (stats.scope "since_reset", reset_at). Written with the next line."""
        with self._lock:
            try:
                if self._open is not None:
                    self._open["scope"], self._open["reset_at"] = "since_reset", iso(_wall(wall))[0]
                    return True
            except Exception as e:
                self._failed("reset", e)
            return False

    def end(self, reason, dash=None, run=None, now=None, wall=None, status=None):
        """The run ended with the stop text `reason` (None: unknown): its end line. status: classify(reason) unless
        given. False when no run is open (idempotent)."""
        now, wall = _clock(now), _wall(wall)
        with self._lock:
            try:
                if self._open is None:
                    return False
                self._figures(dash, run, final=True)
                self._close(now, wall, reason, status or classify(reason), None if reason is not None else NO_REASON)
                return True
            except Exception as e:
                self._open = None                   # never left open by a failure
                self._failed("end", e)
                return False

    # ------------------------------------------------------------------ accessors (a future history UI)
    def load(self):
        """(records, info): load() of this file, the run being recorded shown as running. Oldest first."""
        try:
            return load(self.path, self.open_id)
        except Exception as e:                      # pragma: no cover - read() itself never raises
            self._failed("read", e)
            return [], {"lines": 0, "corrupt": 0, "bytes": 0, "error": f"{type(e).__name__}: {e}"}

    def recent(self, limit=50):
        """The newest `limit` runs, newest first."""
        records = self.load()[0]
        return records[::-1][:max(0, int(limit))]

    def totals(self):
        return totals(self.load()[0])

    def view(self, limit=PAGE, offset=0, **filters):
        """view() of this file, the run being recorded shown as running."""
        return view(self.path, self.open_id, limit, offset, **filters)

    # ------------------------------------------------------------------ internals (under the lock)
    def _new(self, now, wall, mode, map_id, log_mode, run_folder, name):
        started, local = iso(wall)
        mid = None if map_id is None or str(map_id).strip() == "" else str(map_id)
        if name is None and mid is not None:
            try:
                name = map_name(mid)
            except Exception:                       # the name is optional: never at the cost of the record
                name = None
        version = self.version
        if version is None:
            from .version import VERSION as version
        base = {"schema": SCHEMA, "id": f"{(started or 'unknown')[:19].replace(':', '').replace('-', '')}-"
                                         f"{uuid.uuid4().hex[:8]}",
                "app_version": str(version), "mode": None if mode is None else str(mode),
                "log_mode": log_mode if log_mode in ("detailed", "standard") else None,
                "run_folder": None if run_folder is None else Path(str(run_folder)).name or None,
                "map_id": mid, "map_name": None if name is None else _text(name),
                "started_at": started, "started_local": local}
        unk = {}
        if mid is None:
            unk["map_id"] = "the run does not name its map"
        if base["map_name"] is None:
            unk["map_name"] = "the map-name catalog has no name for this map" if mid is not None else unk["map_id"]
        if started is None:
            unk["started_at"] = "the start time could not be read"
        return {"base": base, "unknown": unk, "t0": now, "scope": "run", "reset_at": None, "stats": None,
                "stats_unknown": {"stats": NO_FIGURES}}

    def _figures(self, dash, run, final):
        o = self._open
        o["stats"], o["stats_unknown"] = stats_from(dash, run, o["scope"], o["reset_at"], final)

    def _line(self, status, now, wall, reason=None, ended=False, why=None):
        o = self._open
        rec = dict(o["base"])
        unk = {**o["unknown"], **o["stats_unknown"]}
        seen, local = iso(wall)
        ran = round(max(0.0, float(now) - float(o["t0"])), 3)
        rec.update(status=status, end_reason=_text(reason), ended_at=seen if ended else None,
                   ended_local=local if ended else None, last_seen_at=seen, duration_s=ran if ended else None,
                   duration_min_s=ran, stats=o["stats"], unknown=unk)
        if not ended:
            unk.update(end_reason=NOT_ENDED, ended_at=NOT_ENDED, duration_s=NOT_ENDED)
        elif why is not None:
            unk["end_reason"] = why
        return rec

    def _close(self, now, wall, reason, status, why):
        """The end line of the open run; the run is closed BEFORE the write (a failed write never leaves it open)."""
        rec = self._line(status, now, wall, reason, ended=True, why=why)
        self._open = None
        self._write([_dump(rec)])

    def _prepare(self):
        """Before a start line: the first time in this process, the file is read and every run left "running" by an
        earlier process becomes INTERRUPTED; the file is compacted when it is over its bound. -> lines to append first."""
        if self._checked and self._lines < self.compact_lines and self._bytes < self.compact_bytes:
            return []
        records, info = read(self.path)
        if info["error"] is not None:               # never compact (or convert) what could not be read
            self._failed("read", OSError(info["error"]))
            return []
        self._checked = True
        self._lines, self._bytes = info["lines"], info["bytes"]
        fixed = [interrupted(r) if r.get("status") == RUNNING else r for r in records]
        converted = [_dump(n) for r, n in zip(records, fixed) if n is not r]
        if self._lines + len(converted) + 1 > self.compact_lines or self._bytes > self.compact_bytes:
            self._compact(fixed[-(self.max_records - 1):], info)     # room for the new run's line
            return []
        return converted

    def _compact(self, records, info):
        """Rewrite the file with `records` (one line each): a temporary file beside it, then os.replace (atomic)."""
        data = "".join(_dump(r) + "\n" for r in records).encode("ascii")
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        log.info("session history compacted: %d runs kept of %d lines (%d corrupt dropped)", len(records),
                 info["lines"], info["corrupt"])
        self._lines, self._bytes = len(records), len(data)

    def _write(self, lines):
        """Append `lines` (each a complete record). A file that does not end with a newline (a line cut off by a crash)
        gets one first, so a new line never joins a broken one."""
        if not lines:
            return
        data = "".join(ln + "\n" for ln in lines).encode("ascii")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a+b") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            if end:
                f.seek(end - 1)
                if f.read(1) != b"\n":
                    data = b"\n" + data
            f.write(data)
        self._lines += len(lines)
        self._bytes += len(data)

    def _failed(self, what, e):
        self.errors += 1
        if not self._warned:                        # once; every failure is counted
            self._warned = True
            log.warning("session history: %s failed (counted, ignored; the run is not affected): %s: %s", what,
                        type(e).__name__, e)


def _clock(now):
    return time.monotonic() if now is None else float(now)


def _wall(wall):
    return time.time() if wall is None else wall
