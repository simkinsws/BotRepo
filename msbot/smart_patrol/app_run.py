"""The application's Smart Patrol run (F-13 slice 1 and the F-13 completion, 2026-12-07; plan
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md).

SmartPatrolRun drives Smart Patrol from the application's own capture, with the FarmLoop interface the farm panel and
the screens already read (start / stop / snapshot, a FarmStatus). Two modes:

NO_KEY_MODE "smart_patrol_dry" (slice 1, development / lab only), unchanged:
  - an InputEngine on assembly.RecordingKeyboard ONLY: key events are recorded (bounded), never sent;
  - the production profile (profile.product, movement only, no combat) and the default farm settings;
  - the session limits with only the open-loop watchdogs off (assembly.no_key_limits, decision D3): nothing moves the
    character, so 'no movement while walking', 'no progress', the climb cap and the time cap cannot hold. Every other
    guard of the session stays: the emergency stop, the Lie Detector, focus (a background frame pauses), character
    lost, HP, stale / stalled capture and the map registration.

INPUT_MODE "smart_patrol" (F-13 completion, package A3): the VALIDATED lab configuration with game input.
  - Keys go ONLY through the InputEngine the CALLER built and injected (the farm panel: the real keyboard behind every
    gate, the key-release guard, F12). Without an injected engine AND a resolved configuration (app_config.resolve)
    prepare / start raise and build nothing. This module never imports or names the real keyboard, the key-release
    guard, the F12 poller or an input owner (a static test checks its imports and names).
  - The session: profile.product with the resolved capabilities (combat, J2, the located walk), the REAL limits
    (the time cap = the session length, no movement, no progress - the no-key relief D3 never applies to input; NO
    session-wide climb test cap: app_config.APP_CLIMB_CAP), the resolved farm settings (the React attack key, HP
    potions only; MP potions never).
  - On the run thread, BEFORE the first tick: the registration START gate (assembly.registration_gate, the lab
    tool's, on the run's own frames: the capture's newest result + assembly.register; FLOOR_OK). Refused: the run ends
    with the gate's reason and no key was sent.
  - R-B8: the caller's loaded Diagnostics (native as resolved) is started by the run (the map's profile, then the
    thread, as the lab tool; a failure there with combat ends the run before any key, without combat the run goes on
    without R-B8) on the run's OWN frames (the newest captured frame, no second capture), stopped and joined at the
    end. Its result reaches the session as the monster source (monster_source.from_rb8) ONLY with combat. A native
    fault (rb8.fatal) stops the run: "R-B8 native fault: session stopped", every key released. A native fallback (requested, not active) is DEGRADED in the status
    and the summary, never silent. rb8.presented() is called only by the run's own R-B8 log row (as the lab tool):
    the status carries the latest boxes for the overlay, which never calls it.
  - Evidence (any configuration, only when the caller gives log_root): session_<ts>/ with the session log, summary.json
    in the lab session tool's field names, rb8_log.jsonl (one row per decision tick, joined with the session log by
    msbot.smart_patrol.session_checks) and the R-B8 metrics (rb8/diagnostics.Recorder in its TEXT-ONLY form: never an
    image, in any configuration). TEXT ONLY and BOUNDED: per-file byte caps (a capped file stops growing and says so;
    the summary names it) and evidence_room(root) for the caller's Start check when the folder is full. The program
    never deletes detailed evidence. 0.1.6 D-2 / D-3: that is the DETAILED evidence (msbot.release.detailed_diagnostics,
    decided once at Start; its caps scale with the session length). An input run in STANDARD mode writes only
    summary.json and a capped events.log in a marked run_<ts>/ folder; retention (prune_standard_runs) deletes only
    those marked folders beyond the newest STANDARD_KEEP / STANDARD_TOTAL_CAP.
  - Measurement only (0.1.3 D-P0; no decision reads it): each rb8_log row also carries the age of the observation the
    tick decided on (obs_age_ms = decision time - capture time) and the character's facing / player_x; the profile
    has the value "decision: observation age ms", the thread groups of the app ("loop thread" = this run's thread,
    "vision worker", "Qt main thread") and the React UI's WebEngine child processes' CPU (process: webengine_cores,
    webengine_processes); summary.json's app.calibration holds the character calibration the run started with (sizes
    and offsets only, never an image), when the caller gave the profile.

Thread: one daemon thread ticks the session at most every TICK_S on NEW frames; a repeated frame is ticked again only
once it is older than the session's stale_s, so the stale-observation pause and the capture-stall stop still work.
C1 (decision D-2, 0.1.3-perf1; switch PACED_ENV): an input run asks the host to grab at the decision rate once its start
gate passed (MainWindow._paced_run), and each such paced frame is decided as soon as it is seen (_paced_frame).
C2 (decision D-2; switch NEWEST_ENV): the run's R-B8 analyses the capture's newest raw frame while the run's decisions
pass their hand-off (_rb8_source); otherwise the run's own decided frame, as before.
SmartPatrolSession is not thread-safe (R10): decide() and stop() are serialised by one lock, and the thread is joined
outside it. snapshot() reads a copy under its own lock (any thread); the status's dict / tuple fields are replaced,
never changed in place, so a snapshot may share them."""
import json
import logging
import math
import os
import re
import shutil
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from ..farm.loop import SAFETY_STALE_S, FarmStatus
from . import assembly

log = logging.getLogger("msbot.smart_patrol")

NO_KEY_MODE = "smart_patrol_dry"
INPUT_MODE = "smart_patrol"
TICK_S = 0.1                    # at most 10 decisions per second
PACED_ENV = "MSBOT_RUN_PACED"   # C1 switch, read when a run starts: "0" = the capture's full rate during runs (as before)
PACE_TOL_S = 0.01               # C1: a frame whose grab began >= TICK_S - this after the last decided one's is paced
NEWEST_ENV = "MSBOT_RB8_NEWEST" # C2 switch, read when a run starts: "0" = R-B8 analyses the run's decided frame (as before)
EVENTS_MAX = 2000               # recorded (never sent) key events kept: bounded memory
LD_REASON = "LIE DETECTOR"      # the session's own Lie Detector stop reason starts with it (status_view reads it too)
NATIVE_FAULT_STOP = "R-B8 native fault: session stopped"   # the lab session tool's text
GATE_FRAME_WAIT_S = 1.0         # start gate: the longest wait for a NEW frame; none -> a sample without a minimap
NATIVE_CHECK_S = 1.0            # the native path's state is re-read this often (a recoverable fallback mid-run)
TEARDOWN_WAIT_S = 5.0           # stop() waits this long for a teardown running on the run thread (R-B8 join <= 3 s)
_REGISTER = object()            # decide(): register the frame's minimap here (the default)
_FAILED = object()              # _end: a step of the stop that raised (run-stop fix, 0.1.6)

# Evidence caps (text only). Measured on the V3 lab sessions (batch_20261206-092130, 300 s each): session.jsonl about
# 1.8 MB, rb8_log.jsonl about 0.2 MB, R-B8 metrics.jsonl about 0.6 MB, summary.json about 12 KB - so a 2,400 s session
# writes about 15 / 1.6 / 5 MB. Each cap is several times that.
SESSION_LOG_CAP = 64 * 2**20    # session.jsonl (the executor's log)
RB8_LOG_CAP = 16 * 2**20        # rb8_log.jsonl
RB8_METRICS_CAP = 32 * 2**20    # the R-B8 recorder's metrics.jsonl
RB8_SERIES = 30_000             # R-B8 recorder samples kept in RAM per measure (2,400 s x 10 Hz = 24,000)
RB8_ROWS_MAX = 30_000           # rb8_log statistics rows kept in RAM (one per tick)
# Review n-6, a known limitation (0.1.6 D-1, up to 300 minutes): these windows (and stage_profile.MAX_SAMPLES) were sized
# for 40 minutes, so RAM stays bounded but on a long run summary.json's R-B8 and profile statistics cover only about the
# last 50 / 33 minutes (`logged` < `ticks` shows it). No decision reads them. RAM over 300 minutes is not measured live.
SUMMARY_RESERVE = 2**20         # summary.json + the recorder's summary.json (both written once, about 12 KB)
SESSION_MAX_BYTES = SESSION_LOG_CAP + RB8_LOG_CAP + RB8_METRICS_CAP + SUMMARY_RESERVE   # one session, at most
RUNS_TOTAL_CAP = 2 * 2**30      # the whole runs folder: a Start is refused once one more session might not fit
MIN_FREE_BYTES = 2**30          # free disk space kept beyond one session
# 0.1.6 D-1 / D-2: a DETAILED run's caps scale with its length (up to 300 minutes); the caps above stay the minimums.
# Measured (owner's plan): session.jsonl about 0.5-0.6 MB per minute, rb8_log.jsonl about 0.08 MB per minute, the R-B8
# metrics about 0.12 MB per minute (V3: 0.6 MB per 300 s). Each rate below is about twice the measured one.
SESSION_LOG_PER_MIN = 2**20             # session.jsonl
RB8_LOG_PER_MIN = 160 * 2**10           # rb8_log.jsonl
RB8_METRICS_PER_MIN = 256 * 2**10       # the R-B8 metrics
# 0.1.6 D-3: a STANDARD run (customer builds by default) writes only summary.json and a small events log in its own
# run_<ts>/ folder, marked as the app's (STANDARD_MARK). Retention (prune_standard_runs) keeps the newest STANDARD_KEEP
# of THOSE folders within STANDARD_TOTAL_CAP and deletes nothing else.
STANDARD_PREFIX = "run_"
STANDARD_MARK = ".msbot_standard_run"   # the marker file, written first in a folder this app created
# The marker's exact text (standard_run_size compares it). Version-free (review n-3): no count or bound in it, so a later
# change of STANDARD_KEEP / STANDARD_TOTAL_CAP never orphans older folders outside the retention.
STANDARD_MARK_TEXT = "MSFarmBot standard run folder: the app deletes old ones automatically.\n"
EVENTS_LOG = "events.log"
EVENTS_LOG_CAP = 2 * 2**20              # events.log: stops, safety events, warnings, potions, level changes, statistics
EVENTS_STOP_RESERVE = 4 * 2**10         # of it, kept for the run's own stop line (review m-1: it always gets in)
STANDARD_MAX_BYTES = EVENTS_LOG_CAP + SUMMARY_RESERVE + 4096   # one standard run, at most (+ the marker)
STANDARD_KEEP = 30                      # standard run folders kept (the new one included)
STANDARD_TOTAL_CAP = 64 * 2**20         # and their total size (the new one's maximum included)
STANDARD_FILES = frozenset((STANDARD_MARK, "summary.json", EVENTS_LOG))   # all a standard folder may hold
ROW_MARGIN = 64 * 2**10         # a tick's rows are written only while BOTH logs have this much room left (so the
                                # two files always hold the same ticks: one row each, joined by session_checks)
RUN_THREAD = "smart-patrol-app"  # the decision loop's thread (the profile's "loop thread")
OBS_AGE = "decision: observation age ms"   # profile value: decision time - the observation's capture time


def _app_authorize(cap):
    """0.1.6 C3: the app run's authorization by name for the session's execution checks (jump_attack.refused), read
    at call time: app_config.c2_authorize (0.1.6: grants skill, mp_potions and jump_attack only)."""
    from . import app_config as AC
    return AC.c2_authorize(cap)


def _ms_since(t, now):
    """(now - t) in ms rounded to 0.1, or None when either is not a number (measurement only: never raises)."""
    try:
        return round((float(now) - float(t)) * 1000.0, 1)
    except (TypeError, ValueError):
        return None


def _num(v):
    try:
        return None if v is None else round(float(v), 1)
    except (TypeError, ValueError):
        return None


def calibration_facts(profile):
    """The character calibration of `profile` (msbot.config.Profile) as text facts for summary.json - never an image:
    the head template size per facing ("WxH", None when missing), whether the right head template is the exact mirror of
    the left (None when one is missing), feet_offset, name_dx, name_dy and the name template size. None without a
    profile; an error is named, never raised."""
    if profile is None:
        return None
    try:
        import numpy as np
        from ..config import character_key
        size = lambda a: None if a is None else f"{a.shape[1]}x{a.shape[0]}"           # noqa: E731
        left, right = profile.template(character_key("left")), profile.template(character_key("right"))
        name = profile.template(character_key("name"))
        mirror = None if left is None or right is None else bool(
            left.shape == right.shape and np.array_equal(right, left[:, ::-1]))
        c = profile.character
        return dict(profile=profile.name, head_left=size(left), head_right=size(right), right_is_mirror_of_left=mirror,
                    feet_offset=c.feet_offset, name_dx=c.name_dx, name_dy=c.name_dy, name=size(name))
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


class _Stopped(Exception):
    """the run was told to stop while it waited for a frame (start gate)."""


def _new_log_dir(root, prefix="app_session_"):
    """A NEW folder for one run's evidence: two Starts in the same second never share (overwrite) one."""
    base = prefix + time.strftime("%Y%m%d-%H%M%S")
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        d = root / (base if n == 1 else f"{base}_{n}")
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise OSError(f"no free session log folder for {base} in {root}")


# ------------------------------------------------------------------ 0.1.6 D-2 / D-3: detailed caps, standard runs
def detailed_caps(seconds=None):
    """A detailed run's byte caps for a session of `seconds` (None: the minimums, today's caps): each file's per-minute
    rate x the length, never below its minimum, the length bounded by app_config.MAX_SECONDS (300 minutes). A length
    that is not a finite number counts as the longest allowed."""
    from . import app_config as AC
    try:
        s = 0.0 if seconds is None else float(seconds)
    except (TypeError, ValueError):
        s = AC.MAX_SECONDS
    if not math.isfinite(s):
        s = AC.MAX_SECONDS
    m = min(max(0.0, s), AC.MAX_SECONDS) / 60.0
    return dict(session_log=max(SESSION_LOG_CAP, int(m * SESSION_LOG_PER_MIN)),
                rb8_log=max(RB8_LOG_CAP, int(m * RB8_LOG_PER_MIN)),
                rb8_metrics=max(RB8_METRICS_CAP, int(m * RB8_METRICS_PER_MIN)))


def detailed_max_bytes(seconds=None):
    """One detailed run of `seconds`, at most (every cap full + the summaries); = SESSION_MAX_BYTES up to 64 minutes."""
    return sum(detailed_caps(seconds).values()) + SUMMARY_RESERVE


def _new_standard_dir(root):
    """A NEW standard run folder run_<ts>/ with its marker written FIRST (retention deletes only marked folders)."""
    d = _new_log_dir(root, STANDARD_PREFIX)
    (d / STANDARD_MARK).write_text(STANDARD_MARK_TEXT, encoding="utf-8")
    return d


def _standard_stamp(name):
    """(stamp, n) of a standard run folder name run_YYYYmmdd-HHMMSS[_n], or None for any other name."""
    m = re.fullmatch(re.escape(STANDARD_PREFIX) + r"([0-9]{8}-[0-9]{6})(?:_([0-9]{1,3}))?", name)   # ASCII digits
    return None if m is None else (m.group(1), int(m.group(2) or 1))


def standard_run_size(d):
    """The size in bytes of `d` when it is a standard run folder THIS APP created, else None (never delete it):
    a real folder (not a link or junction) named run_<ts>[_n], holding the marker with its exact text and nothing but
    STANDARD_FILES, each a regular file (not a link)."""
    from ..release import _is_link
    try:
        if _standard_stamp(d.name) is None or _is_link(d) or not d.is_dir():
            return None
        mark = d / STANDARD_MARK
        if _is_link(mark) or not mark.is_file() or mark.read_text(encoding="utf-8") != STANDARD_MARK_TEXT:
            return None
        size = 0
        for p in d.iterdir():
            if p.name not in STANDARD_FILES or _is_link(p) or not p.is_file():
                return None
            size += p.stat().st_size
        return size
    except (OSError, UnicodeError):
        return None


def prune_standard_runs(root, keep=None, total=None):
    """0.1.6 D-3 retention, before a NEW standard run folder is made under `root`: the newest standard run folders
    (standard_run_size: made and marked by this app) are kept while they number at most keep - 1 AND their size + one
    new standard run (STANDARD_MAX_BYTES) stays within `total`; the first that does not fit and every older one are
    deleted (their files, the marker last, then the empty folder). Nothing else is ever deleted: detailed session_*
    folders, unmarked or changed folders, any other file. Errors are logged, never raised (the Start goes on).
    -> the names of the deleted folders."""
    keep = STANDARD_KEEP if keep is None else int(keep)
    total = STANDARD_TOTAL_CAP if total is None else int(total)
    root = Path(root)
    gone = []
    try:
        if not root.is_dir():
            return gone
        runs = []
        for d in root.iterdir():
            size = standard_run_size(d)
            if size is not None:
                runs.append((_standard_stamp(d.name), d, size))
    except OSError as e:
        log.warning("standard run logs: retention skipped (%s)", e)
        return gone
    # Newest first, by the folder names' LOCAL time (review n-4, a known limitation): after a clock change or the end of
    # daylight saving time a newer folder can sort older and be deleted first. Only standard run logs are affected.
    runs.sort(key=lambda r: r[0], reverse=True)
    kept, used, full = 0, STANDARD_MAX_BYTES, False
    for _, d, size in runs:
        if not full and kept + 1 < keep and used + size <= total:
            kept += 1; used += size
            continue
        full = True
        if standard_run_size(d) is None:                        # review n-1: checked again right before the delete
            log.warning("standard run logs: %s changed since the scan: not deleted", d.name)
            continue
        try:
            for name in (EVENTS_LOG, "summary.json", STANDARD_MARK):
                p = d / name
                if p.is_file() and not p.is_symlink():
                    p.unlink()
            d.rmdir()
            gone.append(d.name)
        except OSError as e:
            log.warning("standard run logs: %s not deleted (%s)", d.name, e)
    if gone:
        log.info("standard run logs: %d old run folder(s) deleted (the newest %d are kept)", len(gone), kept)
    return gone


def events_line(record):
    """0.1.6 D-3: does a log record go to a standard run's events.log? Warnings and errors (never the periodic
    recognition / measurement lines: diagnostics.periodic_line), the potion lines of the farm loop's potion step, and
    the 60 s session statistics line. The run writes its own lines (start, stop, pauses, level changes) itself."""
    from ..diagnostics import periodic_line
    try:
        if periodic_line(record):
            return False
        if record.levelno >= logging.WARNING:
            return True
        if record.levelno < logging.INFO:
            return False
        if record.name.startswith("msbot.farm") and isinstance(record.msg, str) and " potion" in record.msg:
            return True
        return record.name == "msbot.ui.dashboard_commands" and record.getMessage().startswith("session statistics (")
    except Exception:
        return False


def _clip(text, limit):
    """`text` cut to at most `limit` UTF-8 bytes (whole characters; "..." marks a cut)."""
    b = text.encode("utf-8")
    if len(b) <= limit:
        return text
    return b[:max(0, limit - 3)].decode("utf-8", "ignore") + "..."


def _unclaimed(text, failed):
    """Run-stop fix (0.1.6): the stop reason after a step of the run's stop raised. Every release claim is removed
    (input._ANY_CLAIM, the claim wording the stuck-key audit defined: the stop never claims a release it did not
    evidence) and a short plain note names the failed steps' exception types. Part A's pending-key note (release_note)
    stays last and unchanged, so push_text / release_note still read it."""
    from ..farm.input import _ANY_CLAIM, release_note
    t = str(text or "")
    tail = release_note(t) or ""
    head = _ANY_CLAIM.sub("", t[:len(t) - len(tail)]).strip().rstrip(":,;- ").strip()
    note = "stop step failed: " + ", ".join(dict.fromkeys(type(e).__name__ for e in failed))
    head = f"{head} - {note}" if head else note
    return f"{head} - {tail}" if tail else head


class _EventsLog(logging.Handler):
    """A standard run's events.log (0.1.6 D-3): attached to the "msbot" logger from the run's start to its end,
    events_line records plus the run's own lines (note), behind ONE byte cap (EVENTS_LOG_CAP). Every line but the run's
    own stop line stops at the cap minus EVENTS_STOP_RESERVE (then one truncation line); the FIRST stop line
    (note(level="STOP")) is written from that reserve, clipped to fit, so it always gets in and the file never passes
    the cap (review m-1). Thread-safe (the handler's lock); a write error never reaches the caller."""

    FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    STOP = "STOP"

    def __init__(self, path, cap=None):
        super().__init__(logging.INFO)
        cap = EVENTS_LOG_CAP if cap is None else int(cap)
        # newline="\n": the cap counts the bytes written, so Windows must not add a "\r" per line (re-check MINOR-1)
        self.out = _CappedText(open(path, "w", encoding="utf-8", newline="\n"), max(0, cap - EVENTS_STOP_RESERVE),
                               EVENTS_LOG)
        self._stop_written = False
        self.setFormatter(logging.Formatter(self.FMT))
        self.addFilter(events_line)

    def _write(self, line):
        try:
            self.out.write(line + "\n"); self.out.flush()
        except Exception:
            pass

    def emit(self, record):
        try:
            line = self.format(record)
        except Exception:
            return
        self._write(line)                               # Handler.handle holds the lock

    def note(self, text, level="EVENT"):
        """one line of the run itself (no logger needed, so it is written whatever the logging level). The first STOP
        line comes from the reserve (always written, clipped to EVENTS_STOP_RESERVE - 256 bytes: the rest of the
        reserve covers the one truncation line)."""
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {level:<7} run: {text}"
        self.acquire()
        try:
            if level == self.STOP and not self._stop_written:
                self._stop_written = True
                try:
                    self.out.write_reserved(_clip(line, EVENTS_STOP_RESERVE - 257) + "\n"); self.out.flush()
                except Exception:
                    pass
            else:
                self._write(line)
        finally:
            self.release()

    @property
    def truncated(self):
        return self.out.truncated

    def close(self):
        self.acquire()
        try:
            if not self.out.closed:
                self.out.close()
        finally:
            self.release()
        super().close()


class _CappedText:
    """A text file that stops growing at `cap` bytes: the write that would pass it - and every later one - is dropped
    and ONE truncation line (no 't' field, so the session checks ignore it) says so. final(): exactly one more write
    goes through (the session log's end row, written by SmartPatrolSession.stop). The file object interface the
    executor uses (write, flush, close, closed)."""

    def __init__(self, f, cap, name):
        self.f, self.cap, self.name = f, int(cap), name
        self.n, self.truncated, self._final = 0, None, False

    @property
    def closed(self):
        return self.f.closed

    def room(self):
        return self.cap - self.n

    def write(self, s):
        if self.f.closed:
            return 0
        b = len(s.encode("utf-8"))
        if self._final:
            self._final = False
        elif self.truncated is None and self.n + b > self.cap:
            self.truncate(f"byte cap {self.cap} reached")
        if self.truncated is not None and b and not s.startswith('{"end"'):
            return 0
        self.n += b
        return self.f.write(s)

    def truncate(self, why):
        if self.truncated is None and not self.f.closed:
            self.truncated = why
            line = json.dumps({"truncated": why, "file": self.name}) + "\n"
            self.n += len(line.encode("utf-8")); self.f.write(line); self.f.flush()

    def final(self):
        self._final = True

    def write_reserved(self, s):
        """ONE write past the cap, whatever was truncated: the events log's stop line, which its caller bounds by its
        reserve (_EventsLog). Nothing once closed."""
        if self.f.closed:
            return 0
        self.n += len(s.encode("utf-8"))
        return self.f.write(s)

    def flush(self):
        if not self.f.closed:
            self.f.flush()

    def close(self):
        self.f.close()


def evidence_room(root, detailed=True, seconds=None):
    """(ok, reason): may a new run write its evidence under `root`?
    DETAILED (the default; 0.1.6 D-2: msbot.release.detailed_diagnostics): False when the folder already holds so much
    that one more session of `seconds` (detailed_max_bytes, every cap full; None: SESSION_MAX_BYTES) could pass
    RUNS_TOTAL_CAP - the program never deletes detailed evidence -, when the disk has less than that session +
    MIN_FREE_BYTES free, or when the check itself fails (fail closed).
    STANDARD (0.1.6 D-3): the folder's size never refuses (retention bounds the standard runs); only the free disk
    space (one standard run + MIN_FREE_BYTES) and a failed check (fail closed). The caller refuses the Start with the
    reason."""
    try:
        root = Path(root)
        one = detailed_max_bytes(seconds) if detailed else STANDARD_MAX_BYTES
        if detailed:
            used = sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0
            if used + one > RUNS_TOTAL_CAP:
                return False, (f"The Smart Patrol evidence folder is full: {used / 2**20:.0f} MiB used of "
                               f"{RUNS_TOTAL_CAP / 2**20:.0f} MiB, and one session may need {one / 2**20:.0f} "
                               f"MiB. The program never deletes evidence: move or delete old session folders in "
                               f"{root}, then press Start again.")
        probe = root
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        need = one + MIN_FREE_BYTES
        if free < need:
            return False, (f"Not enough free disk space for the Smart Patrol evidence: {free / 2**30:.2f} GiB free, "
                           f"{need / 2**30:.2f} GiB needed. Free some space, then press Start again.")
        return True, ""
    except Exception as e:
        return False, f"The Smart Patrol evidence folder could not be checked ({type(e).__name__}: {e})."


def off_level_stretch(stretch, funnel, now):
    """W1 C.5 (display only; the F1 feet hint): the stretch of the planner's FARM decisions that recognised monsters
    and found NONE on the character's level, from the controller's existing F0 funnel of the tick (measurement only:
    rec = recognised, own = kept on the platform, ends = on the level beyond the platform's ends, level = on another
    level). stretch: (first, latest) decision time, or None. A decision with a monster on the level (own or ends) or
    without a monster source (movement only) ends it; one with monsters only on other levels starts or extends it; a
    decision that recognised nothing, and a tick that made no FARM decision (funnel None), leave it as it is. Nothing
    here is read by a decision."""
    if not isinstance(funnel, dict):
        return stretch
    if funnel.get("rec") is None or (funnel.get("own") or 0) > 0 or (funnel.get("ends") or 0) > 0:
        return None
    if (funnel.get("level") or 0) > 0:
        return (now if stretch is None else stretch[0], now)
    return stretch


@dataclass
class SmartPatrolStatus(FarmStatus):
    """FarmStatus (what the screens read) + the Smart Patrol facts of the run. Input mode also fills: attempted (the
    REAL keys sent on the last tick and the keys held), attacks / turns (the farm loop's attack gate), hp_potions /
    potion (its potion step), native, rb8_age_ms, monsters, plan, reg_score, features and gate."""
    navigation: str = "smart_patrol"
    map_id: str = ""
    verified: int = 0           # accepted level changes with their strict evidence (verified=True)
    unverified: int = 0         # accepted level changes WITHOUT it: never counted as a success
    native: str = ""            # input mode: "active" / "off (...)" / "DEGRADED: <state>: <reason>" / "FAULT: ..."
    rb8_age_ms: float = None    # age of the R-B8 picture at the last decision (ms); None: no picture
    monsters: dict = None       # the latest R-B8 result for the overlay: map, frame, frame_t, status, boxes, heights
    plan: dict = None           # what the controller is doing (read-only, from the session row): state, platform,
                                # rope / direction / rope_x of the leg, goal, marker, offset
    reg_score: float = None     # the map registration score of the last decision
    features: dict = None       # Resolved.as_features(): capabilities on / off and why
    gate: dict = None           # the registration start gate: ok, reason, confirmed / need / of
    sent: str = ""              # the executor's text of what it sent on the last tick (real keys in input mode)
    held: tuple = ()            # keys held after the last tick
    off_level_s: float = None   # W1 C.5 (display only): seconds the planner's FARM decisions have recognised monsters,
                                # none of them on the character's level (off_level_stretch); None: no such stretch
    started: bool = False       # W1 fix round item 6 (display only): a decision of this run passed the session's guards
                                # (the game in front, an intent) at least once; the status says "to begin" only before


class SmartPatrolRun:
    def __init__(self, latest, catalog, map_id, estop, minimap_cfg=None, notify=None, clock=time.monotonic,
                 log_root=None, rb8_interval_s=0.2, safety_age=None, profile=None, detailed=None):
        """latest() -> the capture's newest result (obs, image) or None (VisionWorker.latest); catalog: the geometry
        catalog; map_id: a catalog map id WITH geometry (the caller checked it); estop: the application's emergency
        stop; minimap_cfg: the profile's minimap settings (reference marker); notify(text): the panel's stop notice
        (farm-loop parity); log_root: a folder for the evidence (None: nothing written); rb8_interval_s: R-B8's
        detection period (the profile's monster_interval_s); safety_age() (input mode, optional): seconds since the
        panel's UI-side safety checks last ran, or None - older than the farm loop's SAFETY_STALE_S stops the run with
        the farm loop's text (FarmLoop parity); profile (optional, measurement only): the perception profile, whose
        character calibration summary.json records (calibration_facts) - nothing else reads it. detailed (0.1.6 D-2):
        the input run's evidence mode, decided ONCE by the caller at Start (msbot.release.detailed_at_start); None =
        that rule without a saved choice (development detailed, release standard). It never changes while the run
        lives. The no-key run (development only) always writes the detailed evidence."""
        if detailed is None:
            from ..release import detailed_diagnostics
            detailed = detailed_diagnostics()[0]
        self.detailed = bool(detailed)
        self.latest, self.catalog, self.map_id, self.estop = latest, catalog, str(map_id), estop
        self.minimap_cfg, self.notify, self.clock, self.log_root = minimap_cfg, notify, clock, log_root
        self.rb8_interval_s, self.safety_age, self.profile = rb8_interval_s, safety_age, profile
        self.engine = self.session = self.ctl = self.map_info = self._reg = None
        self.mode = None; self.resolved = self.rb8 = None
        self._ld_image = None           # the frame on which the session's OWN Lie Detector check stopped the run
        self.paced = False              # C1: an input run asked for the run rate (PACED_ENV, read by start())
        self.newest_capture = None      # C2: the host's VisionWorker.latest_capture (MainWindow attaches it)
        self._rb8_newest = False        # C2: NEWEST_ENV, read by start()
        self.status = SmartPatrolStatus(map_id=self.map_id)
        self._tick_lock = threading.Lock(); self._status_lock = threading.Lock()
        self._stop_ev = threading.Event(); self._thread = None; self._ended = False
        self._done = threading.Event()
        self._reset_input()

    def _reset_input(self):
        self.log_dir = self.profiler = self.gate_check = None
        self._slog = self._rlog = None; self._rb8_rows = None; self._rb8_frame = None
        self._rb8_tick_ok = False       # C2: the latest decision tick handed its frame to R-B8 (decide)
        self._rb8_handed = None         # C2 (review m1): the frame id last handed to R-B8 (_rb8_source)
        self._rb8_started = False; self._rb8_err = None; self._rb8_alive = None; self._rb8_rec = None
        self._native_fault = None; self._native_t = None; self._ticks = 0
        self._off_level = None          # W1 C.5: (first, latest) decision time of the current off-level stretch
        self._wall0 = time.monotonic(); self._cpu0 = time.process_time(); self._ram = None
        self._calibration = None
        self._caps = detailed_caps(None)                # the detailed caps (input mode: scaled by the length)
        self._events = None; self._pause = None; self._pruned = None    # 0.1.6 D-3: the standard run's events.log

    # ---------------------------------------------------------------- control (UI thread)
    def prepare(self, mode=NO_KEY_MODE, engine=None, resolved=None, rb8=None):
        """Build the session (no thread, no watchdog): the closed-loop tests drive decide() themselves.
        NO_KEY_MODE: its own recording keyboard (engine / resolved / rb8 must not be given). INPUT_MODE: the caller's
        InputEngine, the Resolved configuration (app_config.resolve, without a refusal) and, for combat, the loaded R-B8
        Diagnostics - else ValueError and NOTHING is built."""
        if mode == NO_KEY_MODE:
            if engine is not None or resolved is not None or rb8 is not None:
                raise ValueError("the no-key run builds its own recording keyboard: no engine, configuration or R-B8")
            return self._prepare_no_key(mode)
        if mode != INPUT_MODE:
            raise ValueError(f"mode {mode!r} is not available for the app's Smart Patrol run")
        return self._prepare_input(engine, resolved, rb8)

    def _prepare_no_key(self, mode):
        from ..farm.config import FarmConfig
        from ..farm.input import InputEngine
        from . import profile as PROFILE
        from .. import client as game_client
        _, self._reg = assembly.registration(self.catalog, self.map_id, client=game_client.client())   # 0.1.7
        self.engine = InputEngine(assembly.RecordingKeyboard(maxlen=EVENTS_MAX), lambda: True, self.estop,
                                  clock=self.clock)
        sp_cfg, ex_cfg, limits = PROFILE.product(combat=False)
        log_dir = None if self.log_root is None else _new_log_dir(self.log_root)
        self.session, self.ctl, _, self.map_info = assembly.build(
            self.catalog, self.map_id, FarmConfig(), self.engine, self.estop, log_dir, sp_cfg, ex_cfg,
            assembly.no_key_limits(limits), clock=self.clock)
        self._cap_session_log()
        for n in self.map_info["notes"]:
            log.info("smart patrol run: %s", n)
        self.mode = mode
        with self._status_lock:
            self.status = SmartPatrolStatus(mode=mode, running=True, state="-", reason="starting",
                                            attempted="nothing sent: no-key run", map_id=self.map_id)
            self._ld_image = None
        self._ended = False; self._done = threading.Event()

    def _prepare_input(self, engine, resolved, rb8):
        if engine is None or resolved is None:
            raise ValueError("Smart Patrol with game input needs the caller's input engine and a resolved "
                             "configuration (app_config.resolve) - nothing was built")
        if resolved.refusal:
            raise ValueError(f"Smart Patrol refused: {resolved.refusal}")
        if str(resolved.map_id) != self.map_id:
            raise ValueError(f"the configuration was resolved for map {resolved.map_id}, not {self.map_id}")
        from . import app_config as AC
        from . import skill as SKILL                     # 0.1.6 C2: the two live constants AND the run authorization
        if resolved.farm_cfg.mp_potion_key and not (SKILL.mp_live()                  # naming each (M1), checked
                                                    and AC.c2_authorize(SKILL.CAPABILITY_MP)[0] is True):   # HERE
            raise ValueError("MP potions are not authorized (outstanding V1 requirement) - nothing was built")
        # 0.1.6 settings (review MINOR-1): like the skill's key (m6), the MP potion key must be one of the run's keys
        # AND of the key-release guard's (resolve() never yields another; a hand-made configuration is refused)
        mp = resolved.farm_cfg.mp_potion_key
        if mp and (mp not in resolved.session_keys or mp not in resolved.release_keys):
            raise ValueError("the MP potion key is not one of this session's keys - nothing was built")
        skill = getattr(resolved, "skill", None)
        if skill is not None and not (resolved.combat and SKILL.skill_live()
                                      and AC.c2_authorize(SKILL.CAPABILITY_SKILL)[0] is True):
            raise ValueError("the combat skill is not approved for this build - nothing was built")
        from . import jump_attack as JA                  # 0.1.6 C3: the live constant AND the authorization naming it
        jump = tuple(getattr(resolved, "jump_attack", ()) or ())
        if jump and not (resolved.combat and JA.live() and JA.authorized(AC.c2_authorize)[0] is True):
            raise ValueError("jump attacks are not approved for this build - nothing was built")
        explore = bool(getattr(resolved, "explore_unseen", False))   # INV-80: the approval constant AND combat, again
        if explore and not (resolved.combat and AC.approved("APP_EXPLORE_UNSEEN_APPROVED")):
            raise ValueError("exploration (INV-80) is not approved for this build - nothing was built")
        area = getattr(resolved, "patrol_area", None)           # 0.1.7: the approval constant again; a refused area
        if getattr(resolved, "area_refusal", None):              # never runs as the whole map (OD-3)
            raise ValueError(f"Smart Patrol refused: {resolved.area_refusal}")
        if area is not None and not AC.approved("APP_PATROL_AREA_APPROVED"):
            raise ValueError("the patrol area is not approved for this build - nothing was built")
        if resolved.combat and rb8 is None:
            raise ValueError("combat needs R-B8 (its monster source) - nothing was built")
        if rb8 is not None and getattr(rb8, "fatal", None):
            raise ValueError(f"{NATIVE_FAULT_STOP} before the start ({rb8.fatal}) - nothing was built")
        from . import profile as PROFILE
        from ..stage_profile import StageProfiler
        from .. import client as game_client
        _, reg = assembly.registration(self.catalog, self.map_id, client=game_client.client())   # 0.1.7: Classic rule
        sp_cfg, ex_cfg, limits = PROFILE.product(combat=resolved.combat, stand_jump_grab=resolved.stand_jump_grab,
                                                 located_walk=resolved.located_walk, seconds=resolved.seconds,
                                                 explore_unseen=explore, patrol_area=area)
        ex_cfg = replace(ex_cfg, key_attack=resolved.farm_cfg.key_attack)   # the React key (resolve checked it)
        if skill is not None:                                               # 0.1.6 C2: resolve's skill (its key is
            ex_cfg = replace(ex_cfg, skill=skill,                           # in session_keys, so the guard's list;
                             session_keys=tuple(resolved.session_keys))     # m6: the executor checks it again)
        if jump:                                                            # 0.1.6 C3: resolve's kinds (jump_attack.
            ex_cfg = replace(ex_cfg, jump_attack=jump, authorize=_app_authorize,   # setup); the session checks the
                             session_keys=tuple(resolved.session_keys))     # constant, the name and the keys again
        limits = replace(limits, max_climb_attempts=AC.APP_CLIMB_CAP)       # REAL limits, no no-key relief; product
                                                                            # behaviour: no climb TEST cap (= resolve)
        if limits.max_climb_attempts != resolved.climb_cap or limits.max_seconds != resolved.seconds:
            raise ValueError("the session limits differ from the resolved configuration - nothing was built")
        self._close_events()                            # never a previous run's events.log left attached
        self._reset_input()
        if self.log_root is None:
            log_dir = None
        elif self.detailed:                             # detailed: today's evidence, the caps scaled by the length
            self._caps = detailed_caps(resolved.seconds)
            log_dir = _new_log_dir(self.log_root, "session_")
        else:                                           # 0.1.6 D-3 standard: retention first, then the marked folder
            self._pruned = prune_standard_runs(self.log_root)
            log_dir = _new_standard_dir(self.log_root)
        self.session, self.ctl, _, self.map_info = assembly.build(
            self.catalog, self.map_id, resolved.farm_cfg, engine, self.estop, log_dir if self.detailed else None,
            sp_cfg, ex_cfg, limits, clock=self.clock)       # standard: no session.jsonl
        self._reg, self.engine, self.resolved, self.rb8, self.log_dir = reg, engine, resolved, rb8, log_dir
        self.mode = INPUT_MODE
        from ..stage_profile import WEBENGINE_EXE
        self.profiler = sp = StageProfiler(loop_thread=RUN_THREAD, children={"webengine": WEBENGINE_EXE})
        self._calibration = (calibration_facts(self.profile) if self.profile is not None else
                             {"error": "the caller gave the run no profile"})
        self.session.profiler = sp
        if rb8 is not None:
            rb8.profiler = sp
        self._cap_session_log()
        if log_dir is not None and rb8 is not None:
            if self.detailed:                           # standard: the summary's R-B8 statistics only (in RAM)
                self._rlog = _CappedText(open(log_dir / "rb8_log.jsonl", "w", encoding="utf-8"),
                                         self._caps["rb8_log"], "rb8_log.jsonl")
            self._rb8_rows = deque(maxlen=RB8_ROWS_MAX)
        for n in self.map_info["notes"]:
            log.info("smart patrol run: %s", n)
        for n in resolved.notes:
            log.info("smart patrol run: %s", n)
        with self._status_lock:
            self.status = SmartPatrolStatus(mode=INPUT_MODE, running=True, state="-",
                                            reason="checking the map registration (start gate)", attempted="-",
                                            map_id=self.map_id, features=resolved.as_features(),
                                            native=self._native_text())
            self._ld_image = None
        self._ended = False; self._done = threading.Event()

    # ---------------------------------------------------------------- 0.1.6 D-3: a standard run's events.log
    def _open_events(self):
        """A STANDARD input run with evidence writes events.log (events_line records of the "msbot" logger and the
        run's own notes) from its start to its end; detailed runs and the no-key run write none. A failure is logged and
        the run goes on without it. Review m-2: an events.log handler still attached to the "msbot" logger (an earlier
        run whose end failed) is detached and closed first, so it never writes into an old run folder or holds it open."""
        if self.mode != INPUT_MODE or self.detailed or self.log_dir is None or self._events is not None:
            return
        root = logging.getLogger("msbot")
        for old in [h for h in root.handlers if isinstance(h, _EventsLog)]:
            root.removeHandler(old)
            try:
                old.close()
            except Exception:
                pass
            log.warning("smart patrol run: an earlier run's events.log was still attached: detached and closed")
        try:
            ev = _EventsLog(self.log_dir / EVENTS_LOG)
        except Exception as e:
            log.warning("smart patrol run: events.log not opened (%s: %s)", type(e).__name__, e)
            return
        self._events = ev
        root.addHandler(ev)
        if self._pruned:
            self._note(f"retention: {len(self._pruned)} old standard run folder(s) deleted")

    def _note(self, text, level="EVENT"):
        """one line of the run itself in a standard run's events.log (nothing otherwise; never raises)."""
        ev = self._events
        if ev is not None:
            try:
                ev.note(text, level)
            except Exception:
                pass

    def _pause_note(self, pause, now):
        """ONE events.log line per guard pause (the executor's paused texts: focus, stale, character missing, HP not
        readable), written when it ends (a decision, another pause, the run's end) with its length. Review n-7: the
        caller holds self._tick_lock (decide -> _show, and _end), the one lock for self._pause."""
        old = self._pause
        if old is not None and pause != old[0]:
            self._note(f"guard pause {max(0.0, now - old[1]):.1f} s: {old[0]}", "WARNING")
        if pause is None:
            self._pause = None
        elif old is None or pause != old[0]:
            self._pause = (pause, now)

    def _close_events(self):
        """detach and close events.log (idempotent) -> its truncation reason (None: complete, or no events.log)."""
        ev, self._events = self._events, None
        if ev is None:
            return None
        logging.getLogger("msbot").removeHandler(ev)
        try:
            ev.close()
        except Exception:
            pass
        return ev.truncated

    def _cap_session_log(self):
        """the executor's session.jsonl behind its byte cap (same file, same rows; it stops growing at the cap)."""
        lg = None if self.session is None else getattr(self.session, "log", None)
        if lg is not None and not isinstance(lg, _CappedText):
            self._slog = self.session.log = _CappedText(lg, max(SESSION_LOG_CAP, self._caps["session_log"]),
                                                        "session.jsonl")

    def start(self, mode, engine=None, resolved=None, rb8=None):
        """Build the session and start the decision thread (input mode: and R-B8 on the run's frames). Arguments as
        prepare()."""
        self.prepare(mode, engine, resolved, rb8)
        self._open_events()                             # 0.1.6 D-3: a standard input run's events.log, from here on
        # C1 (decision D-2): an input run asks the host for the run rate (MainWindow._paced_run) and ticks every paced
        # frame; the switch is read once, here. "0": the capture's full rate during the run, exactly as before.
        self.paced = self.mode == INPUT_MODE and os.environ.get(PACED_ENV, "1").strip() != "0"
        self._rb8_newest = os.environ.get(NEWEST_ENV, "1").strip() != "0"     # C2, read once, here
        self.engine.start_watchdog()                    # releases held keys when their lease runs out
        if self.mode == INPUT_MODE and self.rb8 is not None:
            try:                                        # as the lab tool: the map's profile, then the thread
                rec_dir = None if self.log_dir is None or not self.detailed else self.log_dir / "rb8"
                self.rb8.map_profile(self.map_id)       # the map's R-B8 references (cached; the caller loaded R-B8)
                self.rb8.start(self._rb8_source, lambda: self.map_id, interval_s=self.rb8_interval_s,
                               record_dir=rec_dir, record_limits={"series": RB8_SERIES,
                                                                  "bytes": self._caps["rb8_metrics"]},
                               record_text_only=True)
                self._rb8_started = True
                st = self._native_status()
                log.info("smart patrol run: R-B8 started, pre-pass %s (%s; self-test %s ms)", st.get("state"),
                         st.get("reason"), st.get("self_test_ms"))
            except Exception as e:
                self._rb8_err = f"not started: {type(e).__name__}: {e}"
                if self.resolved.combat:                # no monster source: no combat run (fail closed)
                    why = f"R-B8 could not start ({type(e).__name__}: {e}) - no key sent"
                    self._end(why)
                    raise RuntimeError(why) from e
                log.warning("smart patrol run: R-B8 %s (no combat: the run goes on without it)", self._rb8_err)
        self._stop_ev.clear()
        self._thread = threading.Thread(target=self._run, name=RUN_THREAD, daemon=True)
        self._thread.start()
        if self.mode == INPUT_MODE:
            log.info("smart patrol run started WITH GAME INPUT: map %s, %.0f s, keys %s", self.map_id,
                     self.resolved.seconds, list(self.resolved.session_keys))
            self._note(f"started WITH GAME INPUT: map {self.map_id}, {self.resolved.seconds:.0f} s, run logs "
                       f"{'detailed' if self.detailed else 'standard'}")
        else:
            log.info("smart patrol run started (no keys are sent): map %s", self.map_id)

    _unconfirmed = None     # stuck-key Part A: the registry's pending keys at the stop (summary unconfirmed_at_stop)

    def stop(self, reason="stopped by user"):
        """End the run (idempotent; any thread): the thread is told to end and joined OUTSIDE the decision lock, then
        the session stops (it keeps its first stop reason) and every key is released; then R-B8 stops and the evidence
        is written (input mode). Waits for a teardown the run thread is doing (at most TEARDOWN_WAIT_S). Stuck-key
        Part A: the first step clears the engine's `accepting` flag (no pending key-up is re-sent once the stop has
        begun, also not while the thread is joined)."""
        from ..farm.input import stop_accepting
        stop_accepting(self.engine)
        self._stop_ev.set()
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(2.0)
        self._thread = None
        self._end(reason)
        if th is not threading.current_thread():
            self._done.wait(TEARDOWN_WAIT_S)

    def snapshot(self):
        with self._status_lock:
            return replace(self.status, latency_ms=deque(self.status.latency_ms))

    def take_lie_detector(self):
        """The frame on which the session's OWN Lie Detector check (executor, every LD_CHECK_S) stopped this run, ONCE
        (then None). The farm panel raises its alarm and phone push for it (F-13 review M1): the session's check can
        latch before the panel's, and the panel alerts once whichever saw it first. Final once stop() has returned
        (stop waits for a decision in progress)."""
        with self._status_lock:
            image, self._ld_image = self._ld_image, None
        return image

    # ---------------------------------------------------------------- decisions (run thread, or tests)
    def decide(self, obs, image=None, offset=_REGISTER):
        """ONE Smart Patrol decision on observation `obs` (its frame `image`). offset: the minimap registration
        (dx, dy, score) when the caller already has it (the closed-loop mock); by default it is computed here from the
        frame exactly as the lab tool does (assembly.register). Input mode: the R-B8 result reaches the session only
        with combat, and one rb8_log row is written per session row. Returns the session's record, or None once
        ended."""
        rec, why = None, None
        with self._tick_lock:
            if self._ended or self.session is None:
                return None
            why = self._input_stop()
            self._rb8_tick_ok = why is None and self.mode == INPUT_MODE and image is not None   # C2: _rb8_source
            if why is None:
                inp = self.mode == INPUT_MODE
                if inp and image is not None:
                    self._rb8_frame = (image, obs.frame_id, obs.t, None)   # R-B8 analyses the run's own frame
                if offset is _REGISTER:
                    obs, offset = (assembly.register(obs, image, self._reg, self.minimap_cfg, self._timed)
                                   if image is not None else (obs, None))
                r8 = mv = None
                if inp and self.rb8 is not None:
                    r8 = self.rb8.latest()
                    if self.resolved.combat and r8 is not None:
                        from .monster_source import from_rb8
                        mv = from_rb8(r8)               # movement only: None (R-B8 never reaches the session)
                if inp:
                    self._before_tick()
                before = self.session.stopped
                t_dec = self.clock()
                rec = self._timed("decision: session tick", lambda: self.session.tick(obs, offset, mv, image=image))
                if inp:
                    self._ticks += 1
                    obs_age = _ms_since(getattr(obs, "t", None), t_dec)   # measurement only: the observation's age
                    if self.profiler is not None:
                        self.profiler.value(OBS_AGE, obs_age)
                    if self.rb8 is not None:
                        self._timed("recording: R-B8 log", lambda: self._rb8_row(r8, t_dec, obs, obs_age))
                self._show(rec)
                why = self.session.stopped
                if why and not before and image is not None and str(why).startswith(LD_REASON):
                    with self._status_lock:
                        self._ld_image = image              # the panel alerts for it (take_lie_detector)
        if why:
            self._end(why, own=True)
        return rec

    def _timed(self, name, fn):
        p = self.profiler
        if p is None:
            return fn()
        tok = p.start()
        try:
            return fn()
        finally:
            p.stop(name, tok)

    def _input_stop(self):
        """Input mode, before each decision: a native fault in R-B8 (memory can no longer be trusted: the run stops, it
        does not go on) and the panel's safety heartbeat (FarmLoop parity). None: go on."""
        if self.mode != INPUT_MODE:
            return None
        fatal = None if self.rb8 is None else getattr(self.rb8, "fatal", None)
        if fatal:
            self._native_fault = self._native_fault or str(fatal)
            return NATIVE_FAULT_STOP
        if self.safety_age is not None:
            try:
                age = self.safety_age()
            except Exception:
                age = None
            if age is None or age > SAFETY_STALE_S:             # the farm loop's latch text (msbot/farm/loop.py)
                return ("SAFETY CHECKS DELAYED - the Lie Detector / map checks " +
                        ("have not run yet" if age is None else f"have not run for {age:.1f}s (window not responding)") +
                        " - stopped (latched), all keys released. Press Start to continue.")
        return None

    def _before_tick(self):
        """Evidence bound: the tick's two rows (session log, R-B8 log) are written only while BOTH files have
        ROW_MARGIN left - so they always hold the same ticks."""
        s, r = self._slog, self._rlog
        full = [f for f in (s, r) if f is not None and f.truncated is None and f.room() < ROW_MARGIN]
        if full:
            why = f"byte cap reached ({', '.join(f.name for f in full)})"
            for f in (s, r):
                if f is not None:
                    f.truncate(why)

    def _rb8_row(self, r, now, obs=None, obs_age=None):
        """one row per decision tick (the lab tool's rb8_note): what a decision at `now` could have seen. Measurement
        only (0.1.3 D-P0): obs_age_ms (the age of the observation the tick decided on, decision time - capture time),
        and the character's facing / player_x (head template centre, screen px) on it, None when not found."""
        age = None if r is None or r.frame_t is None else now - r.frame_t
        pl = getattr(obs, "player", None)
        with self._status_lock:
            self.status.rb8_age_ms = None if age is None else round(age * 1000, 1)
            self.status.monsters = None if r is None else dict(
                map=r.map_id, frame=r.frame_id, frame_t=r.frame_t, status=r.status, boxes=tuple(r.monsters),
                heights=dict(r.heights or {}))
        try:
            if self._rb8_rows is not None:
                self._rb8_rows.append((age, None if r is None else r.status, None if r is None else r.ms))
            if r is not None:
                self.rb8.presented(r, now)                  # the Recorder's own picture-age measure (run only)
            if self._rlog is not None:
                self._rlog.write(json.dumps({
                    "t": round(now - self.session.t0, 3), "age_ms": None if age is None else round(age * 1000, 1),
                    "status": None if r is None else r.status, "frame": None if r is None else r.frame_id,
                    "det_ms": None if r is None else round(r.ms, 1),
                    "boxes": None if r is None else len(r.monsters), "obs_age_ms": obs_age,
                    "facing": getattr(pl, "facing", None), "player_x": _num(getattr(pl, "x", None))}) + "\n")
        except Exception as e:
            self._rb8_err = self._rb8_err or f"log: {type(e).__name__}: {e}"

    def _show(self, rec):
        state = rec.get("state") or "PAUSED"              # a guard's pause (focus, stale, missing) has no intent
        reason = rec.get("reason") if rec.get("state") else rec.get("sent")
        lc = rec.get("level_change")
        inp = self.mode == INPUT_MODE
        native = None
        if inp and (self._native_t is None or self.clock() - self._native_t >= NATIVE_CHECK_S):
            self._native_t = self.clock(); native = self._native_text()
        with self._status_lock:
            s = self.status
            s.state, s.reason = state, str(reason or "")
            s.started = s.started or bool(rec.get("state"))
            if inp:
                held = tuple(rec.get("held") or ())
                s.sent, s.held = str(rec.get("sent") or "-"), held
                s.attempted = f"{s.sent} | held: {', '.join(held) or 'none'}"
                s.reg_score = rec.get("reg_score")
                leg = rec.get("leg")
                s.plan = dict(state=rec.get("state"), platform=rec.get("platform"),
                              rope=None if not leg else leg[0], direction=None if not leg else leg[1],
                              rope_x=None if not leg else leg[3], goal=rec.get("goal"), marker=rec.get("marker"),
                              offset=rec.get("offset"), loc=rec.get("loc"))
                g = self.session.attack_gate
                if g is not None:
                    s.attacks, s.turns = g.status.attacks, g.status.turns
                p = self.session.potion_gate
                if p is not None:
                    s.hp_potions, s.mp_potions, s.potion = p.status.hp_potions, p.status.mp_potions, p.status.potion
                if native is not None:
                    s.native = native
                self._off_level = off_level_stretch(self._off_level, rec.get("funnel"), self.clock())
                s.off_level_s = None if self._off_level is None else round(self._off_level[1] - self._off_level[0], 1)
            else:
                s.attempted = f"nothing sent (no-key run): {rec.get('sent') or '-'}"
            if lc:
                if rec.get("verified"):
                    s.verified += 1
                else:
                    s.unverified += 1
        if inp and self._events is not None:            # 0.1.6 D-3: the standard run's events.log
            self._pause_note(None if rec.get("state") else str(rec.get("sent") or "paused"), self.clock())
            if lc:
                self._note(f"level change {lc}: " + ("verified" if rec.get("verified") else
                                                     "NOT verified (never counted as a success)"))

    def _native_status(self):
        f = None if self.rb8 is None else getattr(self.rb8, "native_status", None)
        try:
            return dict(f()) if callable(f) else {}
        except Exception as e:
            return {"state": "unknown", "reason": f"{type(e).__name__}: {e}"}

    def _native_text(self):
        """The native pre-pass state for the status and the summary - a requested path that is not active is DEGRADED,
        never silent."""
        res = self.resolved
        if res is None:
            return ""
        if not res.native:
            note = next((n for n in res.notes if n.startswith("native R-B8 pre-pass")), "native R-B8 pre-pass: off")
            return note.split(": ", 1)[1] if ": " in note else note
        if self._native_fault:
            return f"FAULT: {self._native_fault}"
        if self.rb8 is None:
            return "DEGRADED: R-B8 is not running"
        st = self._native_status()
        if st.get("fatal"):
            return f"FAULT: {st.get('fatal')}"
        if st.get("state") == "active":
            return "active"
        return f"DEGRADED: {st.get('state')}: {st.get('reason')}"

    def _end(self, why, own=False):
        """Stuck-key Part A: the FIRST step (before waiting for a decision in progress) clears the engine's `accepting`
        flag; after every key is released the stop reason names any key whose release may not have reached the game,
        with the remedy, instead of "all keys released" (input.stop_text: unchanged when nothing is pending), and the
        pending keys are kept for the summary (unconfirmed_at_stop). Review m-2: the call that ends the run ALWAYS
        detaches events.log and sets the teardown event at its end (outer finally), whatever raised before.
        Run-stop fix (0.1.6, owner 2026-12-13): EVERY step runs even when an earlier one raised - the watchdog's stop
        (the second release) always follows the session's stop, and the status always ends not running with a reason.
        Each failure is logged once; the reason then claims no release and names the failed steps (_unclaimed). When
        NEITHER release step returned normally, the engine's release_all runs once more, inside the stop (key-ups for the
        keys it still holds; nothing held, nothing sent). The FIRST failure still reaches the caller, after every step and
        the outer finally. Without a failure: the same calls in the same order as before.
        The key-release guard (safety review of the fix): after a failed stop, the panel's next refresh may disarm the
        guard (stop_farm runs again and run.stop then returns normally). With the real InputEngine the engine holds no
        key after any Exception path here: release_all cannot raise (each key-up's error is caught and the key leaves
        the held set), and stop_watchdog can raise only in release_owner, after its release_all. Keeping the guard
        armed, or letting it release before it is disarmed, would add a key-up source after the stop (the rejected C-A1
        class), so neither is done. Known limitation (review M-1): a stop the panel starts itself (_panel_stop) whose
        run.stop raises loses its notice and push; the next refresh finishes the stop order without them."""
        from ..farm.input import pending_report, stop_accepting, stop_text
        stop_accepting(self.engine)
        owner, failed = False, []

        def step(name, fn, *args):
            """one step of the stop: fn(*args), or _FAILED when it raised (logged once, kept in `failed`)."""
            try:
                return fn(*args)
            except Exception as e:
                log.exception("smart patrol run stop: %s failed", name)
                failed.append(e)
                return _FAILED
        try:
            with self._tick_lock:
                if self._ended:
                    return
                self._ended = owner = True
                self._stop_ev.set()
                released = False                        # the session's stop returned normally (its release_all ran)
                if self.session is not None:
                    if self._slog is not None:          # the session log's end row is always written
                        step("the session log's end row", self._slog.final)
                    released = step("the session's stop", self.session.stop, why) is not _FAILED   # keeps the
                    why = self.session.stopped or why   # session's own first reason; releases every key
                if self.engine is not None:             # also releases every held key
                    watchdog = step("the watchdog's stop", self.engine.stop_watchdog) is not _FAILED
                    if not (released or watchdog):      # no release step returned normally: the same primitive once
                        step("the key release", self.engine.release_all)       # more, still inside the stop
                text = step("the stop text", stop_text, why, self.engine)   # Level 0: the release claim only with
                why = why if text is _FAILED else text  # nothing pending
                report = step("the pending-key report", pending_report, self.engine)
                self._unconfirmed = None if report is _FAILED else report   # None: not tracked
                said = why                              # the reason before any failure note (review N-1)
                if failed:
                    why = _unclaimed(said, failed)      # never a release claim the stop did not evidence
                with self._status_lock:
                    mine = self.status.running
                    if mine:
                        self.status.running = False; self.status.stopped_reason = why
                if self._pause is not None:             # 0.1.6 D-3: a pause open at the stop (n-7: under this lock)
                    if step("the pause note", lambda: self._pause_note(None, self.clock())) is _FAILED:
                        why = _unclaimed(said, failed)  # N-1: its failure joins the note, as every other step's
                        if mine:
                            with self._status_lock:
                                self.status.stopped_reason = why
            log.info("smart patrol run stopped: %s", why)
            self._note(f"stopped: {why}", _EventsLog.STOP)      # then the stop itself (always written: its reserve)
            if own and self.notify is not None:         # the run stopped BY ITSELF: the panel's notice (farm parity)
                try:
                    self.notify(why)
                except Exception:
                    log.exception("smart patrol stop notice failed")
            try:
                if self.mode == INPUT_MODE and self.session is not None:
                    self._teardown(why)                 # after every key is released
            except Exception:
                log.exception("smart patrol run teardown failed")
        finally:
            if owner:
                self._close_events()                    # 0.1.6 D-3 (idempotent: the teardown closed it already)
                self._done.set()
        if failed:
            raise failed[0]                             # the FIRST failure, after every step (the caller's contract)

    def _teardown(self, why):
        """Input mode, after every key was released: the profile, R-B8 stopped and joined, the R-B8 log closed, then
        summary.json (when evidence is written)."""
        sp = self.profiler
        if sp is not None:
            try:
                sp.finish()                             # every thread's CPU, BEFORE R-B8's thread is stopped
            except Exception:
                log.exception("smart patrol run profile")
        if self.rb8 is not None and self._rb8_started:
            th = getattr(self.rb8, "_thread", None)
            self._rb8_rec = getattr(self.rb8, "recorder", None)
            try:
                self.rb8.stop()
                self._rb8_alive = bool(th is not None and th.is_alive())
            except Exception as e:
                self._rb8_err = self._rb8_err or f"stop: {type(e).__name__}: {e}"
            self._rb8_started = False
        if self._rlog is not None and not self._rlog.closed:
            self._rlog.close()
        ev_cut = self._close_events()                   # 0.1.6 D-3: events.log complete before the summary names it
        if self.log_dir is not None:
            self._write_summary(why, ev_cut)

    def _write_summary(self, why, events_truncated=None):
        """summary.json in the lab session tool's field names (tools/smart_patrol_session.py), text only."""
        ses, res = self.session, self.resolved
        wall = max(0.1, time.monotonic() - self._wall0)
        gc = self.gate_check
        gate = None if gc is not None and gc.get("ok") else (
            "start gate not run" if gc is None else f"start gate refused: {gc.get('reason')}")
        rec = self._rb8_rec
        out = dict(live=True, gate=gate, gate_check=gc, map=self.map_id, map_data=self.map_info, mode="product",
                   jump_grab=self.ctl.cfg.jump_grab, stand_jump_grab=res.stand_jump_grab,
                   located_walk=res.located_walk, seconds=round(self.clock() - ses.t0, 1), end=why,
                   counts=ses.counts, events=ses.events,
                   cpu_cores=round((time.process_time() - self._cpu0) / wall, 2),
                   unconfirmed_at_stop=self._unconfirmed,   # Part A: [{key, reason, pending_s, pid, this_game}]; None = not tracked
                   ram_mb=None if self._ram is None else [round(self._ram, 1)], estop_release_ms=None, keys_down=None,
                   release_guard=None, native_fault=self._native_fault, native_state=self._native_text(),
                   features=res.as_features(), blocker=ses.blocker,
                   app=dict(run=INPUT_MODE, ticks=self._ticks, verified=self.status.verified,
                            unverified=self.status.unverified, attacks=self.status.attacks,
                            hp_potions=self.status.hp_potions, calibration=self._calibration,
                            evidence=self._evidence_facts(rec, events_truncated)))
        try:
            out["profile"] = self.profiler.summary()    # measurement only (msbot/stage_profile.py)
        except Exception as e:                          # a profile never costs the session's record
            out["profile"] = {"error": f"{type(e).__name__}: {e}"}
        if self.rb8 is not None:
            from .controller import SmartPatrolConfig
            out["rb8_log"] = dict(assembly.rb8_stats(list(self._rb8_rows or ()), SmartPatrolConfig().max_monster_age_s,
                                                     self._ticks),
                                  started=self._rb8_err is None or not self._rb8_err.startswith("not started"),
                                  thread_alive_after_stop=self._rb8_alive, error=self._rb8_err,
                                  native_requested=res.native, native_note=None, native=self._native_status())
        (self.log_dir / "summary.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")

    def _evidence_facts(self, rec, events_truncated):
        """summary.json app.evidence: text only, the run's evidence mode (0.1.6 D-2 / D-3), its caps and what was cut.
        rec: the R-B8 recorder (detailed runs only write its metrics)."""
        if self.detailed:
            return dict(text_only=True, diagnostics="detailed", caps=dict(self._caps),
                        truncated={"session.jsonl": None if self._slog is None else self._slog.truncated,
                                   "rb8_log.jsonl": None if self._rlog is None else self._rlog.truncated,
                                   "rb8 metrics": getattr(rec, "truncated", None)})
        return dict(text_only=True, diagnostics="standard", caps=dict(events_log=EVENTS_LOG_CAP),
                    truncated={EVENTS_LOG: events_truncated},
                    retention=dict(keep=STANDARD_KEEP, total_bytes=STANDARD_TOTAL_CAP,
                                   deleted_at_start=list(self._pruned or ())))

    # ---------------------------------------------------------------- the run thread
    def _gate(self):
        """The registration START gate before the first tick (input mode): the lab tool's assembly.registration_gate on
        the run's own NEW frames. True: passed; False: the run ended with the gate's reason (no key was sent)."""
        from .localize import FLOOR_OK
        seen = [None]

        def frame():
            end = time.monotonic() + GATE_FRAME_WAIT_S
            while True:
                if self._stop_ev.is_set():
                    raise _Stopped()
                r = self.latest()
                obs = getattr(r, "obs", None)
                if obs is not None and obs.frame_id != seen[0]:
                    break
                if time.monotonic() >= end:             # no new frame: a sample without a minimap (fail closed)
                    return None, None, None
                self._stop_ev.wait(0.02)
            seen[0] = obs.frame_id
            image = getattr(r, "image", None)
            if image is None:
                return r, obs, None
            self._rb8_frame = (image, obs.frame_id, obs.t, None)
            o, off = assembly.register(obs, image, self._reg, self.minimap_cfg, self._timed)
            return r, o, off
        ok, rec = assembly.registration_gate(frame, FLOOR_OK, self.clock)
        self.gate_check = rec
        with self._status_lock:
            self.status.gate = dict(ok=ok, reason=rec["reason"], confirmed=rec["confirmed"], need=rec["need"],
                                    of=rec["of"])
            if ok:
                self.status.reason = "start gate passed"
        if ok:
            log.info("smart patrol run: start gate passed (%s)", rec["reason"])
            return True
        self._end(f"start gate: the geometry of map {self.map_id} does not match the live minimap ({rec['reason']}) "
                  f"- no key sent", own=True)
        return False

    def _rb8_source(self):
        """C2: R-B8's get_frame (its own thread): _rb8_pick's tuple, but never a step back in time (review m1). When the
        newest capture is refused (e.g. the game lost the foreground), the fallback - the run's own decided frame - can be
        OLDER than the capture R-B8 analysed last; R-B8 would then analyse it (its loop only checks a changed id) and its
        frame ids would stop being monotonic. Such a tuple is withheld (None: R-B8 reads that as no new frame) until
        the run's frames pass the last id handed out. The switch off (MSBOT_RB8_NEWEST=0): exactly today's tuple."""
        got = self._rb8_pick()
        if not self._rb8_newest or got is None:
            return got
        last, fid = self._rb8_handed, got[1]
        if last is not None and fid is not None and fid < last:
            return None
        self._rb8_handed = fid
        return got

    def _rb8_pick(self):
        """C2 (decision D-2, 0.1.3-perf1): the frame for R-B8. The capture's NEWEST raw frame (the host's
        VisionWorker.latest_capture: grabbed, possibly not processed yet) - (image, frame id, its TRUE capture time,
        None), the same ids and times as the run's own frames - ONLY while all of these hold: the switch is on, a
        source is attached, the run's latest decision tick passed today's hand-off (decide(): no input stop and an
        image), the run has not ended, that capture is OK and in the foreground, and it is not older than the run's own
        frame. Otherwise, and on any error, exactly today's tuple: the run's own decided frame (also during the start
        gate, before the first decision)."""
        own = self._rb8_frame
        src = self.newest_capture
        if not (self._rb8_newest and self._rb8_tick_ok) or src is None or own is None or self._ended:
            return own
        try:
            c = src()
            if (c is None or c.image is None or not c.ok or c.foreground is not True or c.frame_id is None
                    or c.frame_id < own[1]):
                return own
            return (c.image, c.frame_id, c.t, None)
        except Exception:                               # never take R-B8 down: today's frame
            return own

    def _paced_frame(self, obs, last_id, grab, last_grab):
        """C1: a NEW frame whose grab began at least TICK_S (less PACE_TOL_S) after the grab of the last decided frame
        is decided at once. With the capture paced at the decision rate, waiting for TICK_S since the last DECISION
        could only delay that frame, or skip it when the next one arrived meanwhile. A frame grabbed sooner (the full
        rate, e.g. a calibration opened during the run), a repeated stale frame, a result without grab_t and the switch
        off keep the TICK_S rule. So every decision is TICK_S after the previous one or on a frame grabbed at least
        TICK_S - PACE_TOL_S after the previous decided frame: still about 1 / TICK_S decisions per second at most."""
        return (self.paced and obs.frame_id != last_id and grab is not None and last_grab is not None
                and grab - last_grab >= TICK_S - PACE_TOL_S)

    def _run(self):
        last_id, last_t, prev_s, last_grab = None, None, None, None
        stale_s = self.session.lim.stale_s
        inp = self.mode == INPUT_MODE
        ram = None
        if inp:
            try:
                from rb8.diagnostics import _process_ram_mb as ram
            except Exception:                           # pragma: no cover
                ram = None
        try:
            if inp and not self._gate():
                return
            while not self._stop_ev.is_set():
                if inp:
                    why = self._input_stop()            # also while no new frame comes
                    if why:
                        self._end(why, own=True); return
                    if ram is not None and self.profiler is not None:
                        self.profiler.sample(ram)
                        if self.profiler.ram:
                            self._ram = self.profiler.ram[-1][1]
                r = self.latest()
                obs = getattr(r, "obs", None)
                now = self.clock()
                if obs is None or (obs.frame_id == last_id and now - obs.t <= stale_s):
                    self._stop_ev.wait(0.02); continue
                grab = getattr(r, "grab_t", None)
                if last_t is not None and now - last_t < TICK_S and not self._paced_frame(obs, last_id, grab, last_grab):
                    self._stop_ev.wait(TICK_S - (now - last_t)); continue
                last_id, last_t, last_grab = obs.frame_id, now, grab
                s = time.perf_counter()
                if inp and prev_s is not None and self.profiler is not None:
                    self.profiler.value("loop: tick period ms", (s - prev_s) * 1000)
                prev_s = s
                if self.decide(obs, getattr(r, "image", None)) is None:
                    return
                if inp and self.profiler is not None:
                    self.profiler.value("loop: busy ms", (time.perf_counter() - s) * 1000)
        except _Stopped:
            return
        except Exception as e:                          # never leave a key held on an error
            log.exception("smart patrol run error")
            self._end(f"error: {type(e).__name__}: {e}", own=True)
        finally:
            if self.profiler is not None:               # measurement only: a Stop joins this thread before the
                self.profiler.thread_exit()             # profile is finished, so it keeps this thread's CPU
