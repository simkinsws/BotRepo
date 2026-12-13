"""Logging (rotating file + an in-memory queue the UI drains), startup checks and diagnostic snapshots."""
import json
import logging
import logging.handlers
import queue
import re
import time
from pathlib import Path

import cv2

from .observation import CaptureStatus, Status

ui_queue = queue.Queue(maxsize=5000)          # log lines for the UI log panel (UI thread drains it)


class _QueueHandler(logging.Handler):
    def emit(self, record):
        try:
            ui_queue.put_nowait(self.format(record))
        except queue.Full:
            pass


# 0.1.6 (owner decision D-2): the PERIODIC diagnostic lines. In the standard (customer) mode they are treated as below
# INFO in msbot.log, so a long run does not rotate the start-up and safety lines out of the bounded file (2 MB x 4):
# the 5 s measurement lines and the recognition components' state-change lines (the vision worker logs every change of
# the character / monster / minimap / marker / HP / MP reading: INFO when it reads, WARNING when it does not). Never an
# ERROR, never another WARNING (safety, stops, errors), never the capture's own state, never another line.
# Review n-5: the CHARACTER / MARKER / HP / MP state-change WARNING lines (that reading was lost) are KEPT in the standard
# mode too: logged only on change, they are the text context before a character-lost or HP-unreadable pause or stop.
PERIODIC_PREFIXES = ("POLL_STATS ", "VISION_STATS ", "MONSTER_STATS ")
PERIODIC_RECOGNITION = re.compile(r"(?:CHARACTER|MONSTERS|MINIMAP|MARKER|HP|MP)_RECOGNITION ")
KEPT_RECOGNITION_WARNINGS = re.compile(r"(?:CHARACTER|MARKER|HP|MP)_RECOGNITION ")
_log_mode = {"detailed": True}       # set_detailed_log; setup_logging starts it from the configuration


def periodic_line(record):
    """True for a periodic diagnostic line at INFO or WARNING: PERIODIC_PREFIXES, and PERIODIC_RECOGNITION except a
    KEPT_RECOGNITION_WARNINGS line at WARNING."""
    if record.levelno > logging.WARNING:
        return False
    try:
        msg = record.getMessage()
    except Exception:
        return False
    if msg.startswith(PERIODIC_PREFIXES):
        return True
    if PERIODIC_RECOGNITION.match(msg) is None:
        return False
    return not (record.levelno >= logging.WARNING and KEPT_RECOGNITION_WARNINGS.match(msg) is not None)


class PeriodicFilter(logging.Filter):
    """msbot.log's one filter: in the standard mode (set_detailed_log(False)) a periodic_line is not written - as if it
    were logged below INFO. Detailed mode and every other line: unchanged. The UI log panel is not filtered."""

    def filter(self, record):
        return _log_mode["detailed"] or not periodic_line(record)


def set_detailed_log(on):
    """The msbot.log mode: True = every line as before (detailed diagnostics), False = standard (PeriodicFilter). Set by
    the Smart Patrol Start from msbot.release.detailed_diagnostics (read once per run)."""
    _log_mode["detailed"] = bool(on)


def detailed_log():
    return _log_mode["detailed"]


def setup_logging(log_dir, level=logging.INFO):
    log_dir = Path(log_dir); log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("msbot")
    if getattr(root, "_msbot_configured", False):
        return root
    from . import release
    set_detailed_log(not release.is_release())          # until a run decides: development detailed, release standard
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(log_dir / "msbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s"))
    fh.addFilter(PeriodicFilter())
    qh = _QueueHandler(); qh.setFormatter(fmt)
    root.addHandler(fh); root.addHandler(qh); root.setLevel(level)
    root._msbot_configured = True
    return root


CRASH_LOG = "crash_python.log"
CRASH_LOG_MAX = 1_000_000       # bytes: rotated at start-up beyond this (one old copy); switched off at 2x while running
STALL_LOG = "ui_stall.log"      # the UI-thread stall dumps: their OWN file, so stalls never use the crash log's room
STALL_LOG_MAX = 300_000         # bytes: rotated at start-up beyond this; the stall watch stops (alone) once it is passed
_crash = {"file": None, "path": None, "max": CRASH_LOG_MAX}
_stall = {"file": None, "path": None, "max": STALL_LOG_MAX, "armed": -1e9}


def _open_log(path, max_bytes, header):
    """Opens one diagnostic text log for appending, after rotating it to <name>.1 when it is larger than max_bytes.
    A failed rotation (the file held by another program) only means appending to the large file."""
    import os
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError as e:
        logging.getLogger("msbot.diag").warning("%s not rotated (%s); appending", path.name, e)
    f = open(path, "a", encoding="utf-8")
    try:
        f.write(header); f.flush()
    except Exception:
        f.close(); raise
    return f


def enable_crash_log(log_dir, max_bytes=CRASH_LOG_MAX, header=None, stall_max=STALL_LOG_MAX):
    """Python's built-in fault handler (standard library faulthandler) for the application process (user-approved
    2026-12-08, after the 0.1.3-diag1 native crash). On a fatal native error (on Windows: an access violation or other
    fatal exception; also SIGSEGV / SIGFPE / SIGABRT / SIGILL) it writes EVERY Python thread's stack to
    <log_dir>/crash_python.log, so a crash names the Python code on each thread. Windows still writes its crash dump.
    Text only, never an image (allowed in every configuration). No thread, no timer, no cost while nothing fails.
    Bounded: a file over max_bytes is renamed to crash_python.log.1 at start-up (replacing the older copy), and
    crash_log_guard() switches the handler off once the file passes 2x max_bytes while running (a burst of first-chance
    exceptions). Each start writes one header line (time, process id, version) to match a crash to its process.
    It also opens <log_dir>/ui_stall.log for stall_watch() (its own file and bound, review MAJOR-1). Called after the
    single-instance lock, so a refused second start never writes into the running instance's logs.
    Returns the crash log's path, or None when it could not be enabled (fail-soft: it never blocks the start)."""
    import faulthandler
    import os
    from . import version as V
    head = header or f"=== start {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} version {V.VERSION}\n"
    f = None
    try:
        path = Path(log_dir) / CRASH_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        f = _open_log(path, max_bytes, head)
        faulthandler.enable(file=f, all_threads=True)
    except Exception as e:                                       # never blocks the start
        if f is not None:
            try:
                f.close()
            except Exception:
                pass
        logging.getLogger("msbot.diag").warning("crash log not enabled (%s: %s)", type(e).__name__, e)
        return None
    stall_watch_stop()                                           # nothing armed on a file about to be replaced
    old = _crash["file"]
    _crash.update(file=f, path=path, max=max_bytes)              # kept open for the process: faulthandler writes to it
    if old is not None and old is not f:
        try:
            old.close()
        except Exception:
            pass
    sf, spath = None, Path(log_dir) / STALL_LOG
    try:
        sf = _open_log(spath, stall_max, head)
    except Exception as e:
        logging.getLogger("msbot.diag").warning("stall log not opened (%s: %s)", type(e).__name__, e)
    old = _stall["file"]
    _stall.update(file=sf, path=spath if sf is not None else None, max=stall_max, armed=-1e9)
    if old is not None and old is not sf:
        try:
            old.close()
        except Exception:
            pass
    logging.getLogger("msbot.diag").info("crash log enabled: %s", path)
    return path


def crash_log_guard():
    """Cheap bound for the running process (one fstat): the fault handler is switched off when its file has grown past
    2x its limit, i.e. many handled first-chance exceptions were logged. True while it is enabled. Called every 5 s by
    the bot window's poll statistics and by the React shell's timer (also before the bot window exists)."""
    import faulthandler
    import os
    f = _crash["file"]
    if f is None or not faulthandler.is_enabled():
        return False
    try:
        if os.fstat(f.fileno()).st_size <= 2 * _crash["max"]:
            return True
        stall_watch_stop()
        faulthandler.disable()
        logging.getLogger("msbot.diag").warning("crash log switched off: %s passed its size limit", _crash["path"])
    except Exception:
        pass
    return False


STALL_DUMP_S = 0.6      # the UI thread has not re-armed for this long: every thread's stack goes to the stall log
STALL_REARM_S = 0.2     # the watch is re-armed at most this often (one re-arm costs ~70 us: it restarts a C thread)
STALL_FROM_S = STALL_DUMP_S - STALL_REARM_S   # so a poll gap of 0.4-0.6 s or more may get a dump; 0.6 s always does


def stall_watch(now):
    """UI-thread stall dump (0.1.3 stability, after diag1's "SAFETY CHECKS DELAYED" stop): the Qt main thread calls
    this from every poll (`now`: its perf_counter). It re-arms the standard library's faulthandler watchdog
    (dump_traceback_later, a C thread that needs no GIL) at most every STALL_REARM_S, so a poll gap of STALL_DUMP_S
    (from STALL_FROM_S) writes the stack of EVERY thread once to logs/ui_stall.log (text only, its own file), naming
    what blocked the UI thread. Nothing is stopped or changed: the safety heartbeat (SAFETY_STALE_S) is unchanged.
    Bounded: once the stall log passes its limit, only the stall watch stops (the crash log is not touched).
    Known limit (faulthandler): the watchdog reads other threads' stacks without the GIL; in rare cases a dump can
    itself crash the process - a "Timeout" header followed by a fatal error on the watchdog thread means exactly that.
    Only while the fault handler is enabled. True while armed."""
    import faulthandler
    import os
    f = _stall["file"]
    if f is None or _crash["file"] is None or not faulthandler.is_enabled():
        return False
    if now - _stall["armed"] < STALL_REARM_S:
        return True
    try:
        if os.fstat(f.fileno()).st_size > _stall["max"]:
            stall_watch_stop(); _stall["file"] = None
            logging.getLogger("msbot.diag").warning("stall dumps stopped: %s passed its size limit", _stall["path"])
            try:
                f.close()
            except Exception:
                pass
            return False
        faulthandler.dump_traceback_later(STALL_DUMP_S, repeat=False, file=f, exit=False)
    except Exception:
        return False
    _stall["armed"] = now
    return True


def stall_watch_stop():
    """Cancels the stall dump (the application is closing, or a log was switched off or replaced)."""
    import faulthandler
    try:
        faulthandler.cancel_dump_traceback_later()
    except Exception:
        pass
    _stall["armed"] = -1e9


CV_THREADS_MAX = 4      # at or below this many threads in OpenCV's own default pool, the default is kept as it is
CV_THREADS_ABOVE = 1    # above it, OpenCV's own pool gets this many threads (0.1.3-perf1 A1, user decision D-7 (a))


def limit_opencv_threads(n_default=None):
    """CPU efficiency (0.1.3 P0; 0.1.3-perf1 A1, user decision D-7 option (a), 2026-12-08). OpenCV's default pool
    spreads single calls (a full-frame template match, the perception steps) over every logical processor, which costs
    more CPU in total and competes with the R-B8 search threads. When OpenCV's own default (n_default; it respects the
    process affinity) is above CV_THREADS_MAX, OpenCV's own pool is set to CV_THREADS_ABOVE (1) thread: the lab desktop
    12 -> 1 (before perf1: 12 -> 4). Measured OFFLINE on the lab desktop only (IMAGE_PROCESSING_ARCHITECTURE_ASSESSMENT
    B4): the colour TM_CCOEFF_NORMED maps are bit-identical at 1 / 2 / 4 / 12 threads, and R-B8 detections,
    detect_character and the Lie Detector match give identical results; the cost moves to the calling thread (the
    Lie Detector wall +3 to +7 ms, the character step +1.8 ms per frame) for less CPU in total (OpenCV's fan-out:
    +36-38 % CPU on these calls). At or below CV_THREADS_MAX nothing is called at all: OpenCV's default stays exactly
    as it is (the approved rule until the low-spec measurement D4; the low-spec effect is UNMEASURED). Results,
    references, thresholds and freshness rules are not touched. Logged; returns the thread count in force, or None
    (fail-soft: a failure never blocks the start)."""
    try:
        n = int(n_default if n_default is not None else cv2.getNumThreads())
        if n > CV_THREADS_MAX:
            cv2.setNumThreads(CV_THREADS_ABOVE)
        logging.getLogger("msbot.diag").info("OpenCV threads: %d (default %d)", cv2.getNumThreads(), n)
        return cv2.getNumThreads()
    except Exception as e:
        logging.getLogger("msbot.diag").warning("OpenCV threads not limited (%s: %s)", type(e).__name__, e)
        return None


def startup_checks(o):
    """[(name, passed, detail)] for an Observation: what must work before a strategy could ever run."""
    checks = [("Game window captured at a supported size", o.capture == CaptureStatus.OK,
               ("captured %dx%d" % tuple(o.frame_size) if any(o.frame_size) else "no picture")   # F10: actual size
               + (" - " + o.capture_detail if o.capture_detail else " - OK"))]
    checks.append(("Game window in front", o.foreground is True if o.foreground is not None else None,
                   "unknown for screenshot files" if o.foreground is None else ("yes" if o.foreground else "no")))
    checks.append(("Character recognised", o.player_status == Status.OK, f"{o.player_status.value}: {o.player_detail}"))
    checks.append(("Monster templates searched", o.monsters_status in (Status.OK,),
                   f"{o.monsters_status.value}: {len(o.monsters)} found; {o.monsters_detail}"))
    checks.append(("Minimap found", o.minimap_status == Status.OK,
                   f"{o.minimap_status.value} ({o.minimap.source if o.minimap else '-'}) {o.minimap_detail}"))
    checks.append(("Player marker on minimap", o.marker_status == Status.OK, f"{o.marker_status.value}: {o.marker_detail}"))
    for k in ("hp", "mp"):
        v, st, det = getattr(o, k), getattr(o, f"{k}_status"), getattr(o, f"{k}_detail")
        checks.append((f"{k.upper()} bar read", st == Status.OK, f"{st.value}: {v.percent:.1f}%" if v else f"{st.value}: {det}"))
    return checks


def save_snapshot(diag_dir, image, obs, checks):
    """Frame PNG + observation/checks JSON for a bug report. Returns the folder.
    Release configuration: writes nothing (no folder, no frame) and returns None (msbot.release)."""
    from . import release
    if not release.may_write_screen_images():
        logging.getLogger("msbot.diag").info("start-up-check snapshot not saved: %s", release.NO_SCREEN_IMAGES)
        return None
    d = Path(diag_dir) / time.strftime("%Y%m%d-%H%M%S")
    d.mkdir(parents=True, exist_ok=True)
    if image is not None:
        cv2.imwrite(str(d / "frame.png"), image)
    (d / "observation.json").write_text(json.dumps({"observation": obs.to_dict(),
                                                    "checks": [dict(name=n, passed=p, detail=t) for n, p, t in checks]},
                                                   indent=2, default=str), encoding="utf-8")
    return d
