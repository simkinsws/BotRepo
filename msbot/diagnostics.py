"""Logging (rotating file + an in-memory queue the UI drains), startup checks and diagnostic snapshots."""
import json
import logging
import logging.handlers
import queue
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


def setup_logging(log_dir, level=logging.INFO):
    log_dir = Path(log_dir); log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("msbot")
    if getattr(root, "_msbot_configured", False):
        return root
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(log_dir / "msbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s"))
    qh = _QueueHandler(); qh.setFormatter(fmt)
    root.addHandler(fh); root.addHandler(qh); root.setLevel(level)
    root._msbot_configured = True
    return root


CRASH_LOG = "crash_python.log"
CRASH_LOG_MAX = 1_000_000       # bytes: rotated at start-up beyond this (one old copy); switched off at 2x while running
_crash = {"file": None, "path": None, "max": CRASH_LOG_MAX}


def enable_crash_log(log_dir, max_bytes=CRASH_LOG_MAX, header=None):
    """Python's built-in fault handler (standard library faulthandler) for the application process (user-approved
    2026-12-08, after the 0.1.3-diag1 native crash). On a fatal native error (on Windows: an access violation or other
    fatal exception; also SIGSEGV / SIGFPE / SIGABRT / SIGILL) it writes EVERY Python thread's stack to
    <log_dir>/crash_python.log, so a crash names the Python code on each thread. Windows still writes its crash dump.
    Text only, never an image (allowed in every configuration). No thread, no timer, no cost while nothing fails.
    Bounded: a file over max_bytes is renamed to crash_python.log.1 at start-up (replacing the older copy), and
    crash_log_guard() switches the handler off once the file passes 2x max_bytes while running (a burst of first-chance
    exceptions). Each start writes one header line (time, process id, version) to match a crash to its process.
    Returns the file path, or None when it could not be enabled (fail-soft: it never blocks the start)."""
    import faulthandler
    import os
    from . import version as V
    f = None
    try:
        path = Path(log_dir) / CRASH_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > max_bytes:
            os.replace(path, path.with_name(CRASH_LOG + ".1"))
        f = open(path, "a", encoding="utf-8")
        f.write(header or f"=== start {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} version {V.VERSION}\n")
        f.flush()
        faulthandler.enable(file=f, all_threads=True)
    except Exception as e:                                       # never blocks the start
        if f is not None:
            try:
                f.close()
            except Exception:
                pass
        logging.getLogger("msbot.diag").warning("crash log not enabled (%s: %s)", type(e).__name__, e)
        return None
    old = _crash["file"]
    _crash.update(file=f, path=path, max=max_bytes)              # kept open for the process: faulthandler writes to it
    if old is not None and old is not f:
        try:
            old.close()
        except Exception:
            pass
    logging.getLogger("msbot.diag").info("crash log enabled: %s", path)
    return path


def crash_log_guard():
    """Cheap bound for the running process (one fstat): the fault handler is switched off when its file has grown past
    2x its limit, i.e. many handled first-chance exceptions were logged. True while it is enabled."""
    import faulthandler
    import os
    f = _crash["file"]
    if f is None or not faulthandler.is_enabled():
        return False
    try:
        if os.fstat(f.fileno()).st_size <= 2 * _crash["max"]:
            return True
        faulthandler.disable()
        stall_watch_stop()
        logging.getLogger("msbot.diag").warning("crash log switched off: %s passed its size limit", _crash["path"])
    except Exception:
        pass
    return False


STALL_DUMP_S = 0.6      # the UI thread has not polled for this long: every thread's stack goes to the crash log
STALL_REARM_S = 0.2     # the watch is re-armed at most this often (one re-arm costs ~70 us: it restarts a C thread)


def stall_watch(now):
    """UI-thread stall dump (0.1.3 stability, after diag1's 0.8 s "SAFETY CHECKS DELAYED" stop): the Qt main thread
    calls this from every poll (`now`: its perf_counter). It re-arms the standard library's faulthandler watchdog
    (dump_traceback_later, a C thread that needs no GIL), so when the UI thread has not polled for STALL_DUMP_S the
    stack of EVERY thread is written to the crash log once (text only), naming what blocked it. Nothing is stopped or
    changed: the safety heartbeat (the farm panel's SAFETY_STALE_S rule) is unchanged. Only while the crash log is
    enabled. True while armed."""
    import faulthandler
    f = _crash["file"]
    if f is None or not faulthandler.is_enabled():
        return False
    if now - _crash.get("armed", -1e9) < STALL_REARM_S:
        return True
    try:
        faulthandler.dump_traceback_later(STALL_DUMP_S, repeat=False, file=f, exit=False)
    except Exception:
        return False
    _crash["armed"] = now
    return True


def stall_watch_stop():
    """Cancels the stall dump (the application is closing, or the crash log was switched off)."""
    import faulthandler
    try:
        faulthandler.cancel_dump_traceback_later()
    except Exception:
        pass
    _crash["armed"] = -1e9


CV_THREADS_MAX = 4      # OpenCV's own worker pool: at most this many threads (default: one per logical processor)


def limit_opencv_threads(n_cpu=None):
    """CPU efficiency (0.1.3 P0, measured offline 2026-12-08 on the lab desktop, 12 logical processors): OpenCV's
    default pool spreads single calls (a full-frame template match, the perception steps) over every logical processor,
    which costs more CPU in total (the Lie Detector match: 56 ms CPU over 12 threads vs 40 ms on one) and competes with
    the R-B8 search threads. min(CV_THREADS_MAX, logical processors): the lab desktop 12 -> 4 (perception during a run
    -16 % CPU per frame, idle with the monster search -32 %, recognition results identical on the run path); a machine
    with 4 or fewer logical processors keeps OpenCV's own default (unchanged, unmeasured there). Results, references,
    thresholds and freshness rules are not touched. Returns the thread count set, or None (fail-soft)."""
    import os
    try:
        n = max(1, min(CV_THREADS_MAX, int(n_cpu or os.cpu_count() or 1)))
        cv2.setNumThreads(n)
        logging.getLogger("msbot.diag").info("OpenCV threads: %d (of %s logical processors)", cv2.getNumThreads(),
                                             n_cpu or os.cpu_count())
        return n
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
