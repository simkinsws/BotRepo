"""Which version the launcher starts, the record that a version started, and rollback (R4 design A5, A6, A7;
OFFLINE, 2026-12-06). Pure file logic: no process is started here and nothing of the bot runtime is imported.

THE LAUNCHER (R3, release_build/launcher.py) calls, before it starts anything:

    from msbot import install_layout, release
    from msbot.update.startup import choose_version
    decision = choose_version(install_root, release.data_root())    # install_root: the folder the launcher is in
    exe = install_layout.app_exe(install_root, decision.version)    # start exe, then exit

  A LayoutError means that nothing can be started safely (no valid current.json, or no complete version folder to
  start): start nothing and show the error. decision.rolled_back and decision.reason are for the launcher's log.

THE APPLICATION calls, once per start, AFTER its own start-up checks passed, WHILE it holds its single-instance lock
and BEFORE any update check (every version, also the one a rollback went back to, which then removes the failed
version's folder):

    from msbot.update.startup import on_application_start
    on_application_start()      # running_install() -> mark_started -> Updater(withheld=...).sweep_stale(); a no-op
                                # from source; never raises

  M9 call site (msbot/modern_app.py is not changed by the update package): in modern_app.main(), right after
  `if not prepare_data(store): return 1` - the lock is held (single_instance.acquire) and the start-up checks
  (migrate_user_data, prepare_data) have passed - and before the session starts.

Records in the per-user data folder (msbot.release.data_root()), in <data>\\update\\, each replaced atomically:
  start-attempts.json   {"format": "msbot-start-attempts/1", "version": "1.0.1", "attempts": 2, "first": <time>}
                        the launches of the PENDING version so far, and the wall-clock time of the first one.
  failed-versions.json  {"format": "msbot-failed-versions/1", "failed": ["1.0.1"]}: versions rolled back. An update
                        check withholds them (Updater(withheld=failed_versions(data))) and apply refuses them, until a
                        newer version is offered (A5).
  install-state.lock    LOCK_FILE: the state lock (review M2). Every read-modify-write of current.json by the update
                        code (the launcher's count and rollback, mark_started, apply's pointer flip) holds a byte-range
                        lock on it, so the launcher and the application never overwrite each other's state (compare-
                        and-swap: under the lock the state is read again before it is written). Windows releases the
                        lock when its holder ends, also after a crash.
The data root is resolved once (review m4): a data root that is itself a junction or link (the user moved the folder)
is followed like every other use of the data folder; a link BELOW it (the records folder, a record) is still refused.

choose_version, when current.json's pending names the current version (applied, not yet proven):
  - while the application runs (its single-instance lock is held, app_running()), a launch is NOT counted and nothing
    is rolled back (review M2): the extra click starts nothing new (the application is single-instance), and a
    rollback would restore the migration backup under the running version;
  - each other launch counts one attempt;
  - ROLLBACK when MAX_START_ATTEMPTS launches did not record "started", when START_DEADLINE_S passed since the first
    one, when the new version's folder is incomplete, or when the attempt cannot be read or recorded (an unbounded
    number of failing starts is never risked). Rollback, in this order: the failed version is recorded; the migration
    backup is restored (A6); current.json becomes current = previous, previous = null, pending = null (atomic); the
    backup and the start record are removed. If current.json cannot be written, the previous version is still the one
    started, and the next launch rolls back again.
  - With no complete previous version to go back to, the new version is started (nothing better exists).
  - The count and the rollback run under the state lock, on the state read again under it. If another program holds
    the lock for longer than LOCK_WAIT_S, nothing is counted or rolled back and the current version is started.
  - Residual (documented): between the new version's process start and its single-instance lock (about 1-2 s in the
    internal build) a launch still counts.
mark_started(version) clears pending (the new version has proven that it starts; under the state lock, only if
current.json is still the state it read), removes the migration backup and the start record, and keeps exactly the
current and one previous version folder (cleanup.prune_versions)."""
import ctypes
import json
import logging
import math
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .. import install_layout as L
from .. import release, single_instance
from . import migration
from .cleanup import is_link, prune_versions, resolved
from .errors import ApplyError
from .manifest import parse_version
from .source import NoUpdateSource
from .updater import Updater

log = logging.getLogger("msbot.update")

MAX_START_ATTEMPTS = 3                 # PROVISIONAL: launches of a pending version without "started", then rollback
START_DEADLINE_S = 10 * 60             # PROVISIONAL: seconds from its first launch for a pending version to start
RECORDS_DIR = "update"                 # below the data root
START_RECORD = "start-attempts.json"
START_FORMAT = "msbot-start-attempts/1"
FAILED_RECORD = "failed-versions.json"
FAILED_FORMAT = "msbot-failed-versions/1"
MAX_RECORD_BYTES = 16 * 1024
MAX_FAILED = 32                        # the newest failed versions kept in the record
LOCK_FILE = "install-state.lock"       # below RECORDS_DIR: the state lock (review M2)
LOCK_WAIT_S = 10.0                     # PROVISIONAL: how long a launcher or the application waits for the state lock
LOCK_POLL_S = 0.05
RUNNING = "the application is running: this launch is not counted, nothing rolled back"


class StateBusy(ApplyError):
    """Another program held the state lock for longer than the wait: nothing was read, counted or written."""


@dataclass(frozen=True)
class StartDecision:
    version: str                       # the version folder to start
    rolled_back: bool = False
    reason: str = "current"
    attempt: int = None                # the pending version's launch count, this one included


# ------------------------------------------------------------------ the records
def _records(data):
    base = resolved(data)
    d = base / RECORDS_DIR
    if is_link(base) or is_link(d):
        raise ApplyError(f"{d} is a link or junction: the update records are not kept there")
    return d


def _strict(raw):
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out:
                raise ValueError(f"duplicate key {k!r}")
            out[k] = v
        return out

    def constant(name):
        raise ValueError(f"{name} is not allowed")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def _read(data, name, fmt):
    """The record's object, None when there is none; ValueError when it is unreadable or not the format."""
    path = _records(data) / name
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_RECORD_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ValueError(f"{name} cannot be read ({e})") from None
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError(f"{name} is too large")
    obj = _strict(raw)
    if not isinstance(obj, dict) or obj.get("format") != fmt:
        raise ValueError(f"{name} is not a {fmt} record")
    return obj


def _write(data, name, obj):
    """Replace the record atomically: a temporary file in the same folder, fsync, then os.replace."""
    d = _records(data)
    d.mkdir(parents=True, exist_ok=True)
    _records(data)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / name)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _remove(data, name):
    path = _records(data) / name
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _start_record(data):
    """(version, attempts, first) or None; ValueError when it is not a valid record."""
    obj = _read(data, START_RECORD, START_FORMAT)
    if obj is None:
        return None
    version, attempts, first = obj.get("version"), obj.get("attempts"), obj.get("first")
    parse_version(version)
    if type(attempts) is not int or not 0 <= attempts <= 1000:
        raise ValueError("attempts must be a small whole number")
    if type(first) not in (int, float) or not math.isfinite(first):
        raise ValueError("first must be a time")
    return version, attempts, float(first)


def failed_versions(data):
    """The versions that a rollback recorded as failed (A5). An unreadable record is logged and read as empty: such a
    version would at worst be offered, fail and roll back again."""
    try:
        obj = _read(data, FAILED_RECORD, FAILED_FORMAT)
        failed = [] if obj is None else obj.get("failed")
        if not isinstance(failed, list):
            raise ValueError("failed must be a list")
        for v in failed:
            parse_version(v)
        return frozenset(failed)
    except (ApplyError, ValueError, UnicodeDecodeError, RecursionError) as e:
        log.warning("update: the failed-versions record is unreadable (%s)", e)
        return frozenset()


def _record_failed(data, version):
    failed = set(failed_versions(data)) | {version}
    newest = sorted(failed, key=parse_version)[-MAX_FAILED:]
    _write(data, FAILED_RECORD, {"format": FAILED_FORMAT, "failed": newest})


# ------------------------------------------------------------------ the state lock (review M2)
def _lock(data, wait_s):
    """Take the state lock; returns its file descriptor. StateBusy when another program holds it for longer than
    wait_s; ApplyError / OSError when the records folder or the lock file is unusable (a link, not a file)."""
    try:
        import msvcrt
    except ImportError:
        raise ApplyError("the update state lock needs Windows") from None
    d = _records(data)
    d.mkdir(parents=True, exist_ok=True)
    _records(data)
    path = d / LOCK_FILE
    if is_link(path):
        raise ApplyError(f"{path} is a link: the state lock is never taken through one")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0), 0o600)
    try:
        if not os.path.isfile(path) or is_link(path):
            raise ApplyError(f"{path} is not a regular file")
        deadline = time.monotonic() + wait_s
        while True:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return fd
            except OSError:
                if time.monotonic() >= deadline:
                    raise StateBusy(f"the update state is locked by another program (waited {wait_s:g} s)") from None
                time.sleep(LOCK_POLL_S)
    except BaseException:
        os.close(fd)
        raise


def _unlock(fd):
    try:
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except (ImportError, OSError):
        pass                                                # closing the descriptor releases it as well
    finally:
        os.close(fd)


@contextmanager
def state_lock(data, wait_s=None):
    """Hold the state lock (LOCK_FILE below the records folder) for one read-modify-write of current.json. Exclusive
    between every handle, also within one process (not re-entrant). Waits at most wait_s (default LOCK_WAIT_S), then
    StateBusy; ApplyError / OSError when the records folder is unusable. Released on exit, or by Windows when the
    holder ends."""
    fd = _lock(data, LOCK_WAIT_S if wait_s is None else wait_s)
    try:
        yield
    finally:
        _unlock(fd)


_SYNCHRONIZE = 0x00100000
_ERROR_FILE_NOT_FOUND, _ERROR_ACCESS_DENIED = 2, 5


def app_running(name=None):
    """True while the application holds its single-instance lock: the named mutex (msbot.single_instance.NAME) exists.
    The mutex is only OPENED, never created (creating it here could make the application's own start refuse), and
    closed at once. Access denied means that it exists (an elevated instance): True. Any other failure is False, so a
    launch is counted as before and the rollback guarantee holds."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    k.OpenMutexW.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    k.CloseHandle.restype = wintypes.BOOL
    handle = k.OpenMutexW(_SYNCHRONIZE, False, single_instance.NAME if name is None else name)
    if handle:
        k.CloseHandle(handle)
        return True
    err = ctypes.get_last_error()
    if err == _ERROR_ACCESS_DENIED:
        return True
    if err != _ERROR_FILE_NOT_FOUND:
        log.warning("update: the application's single-instance lock could not be checked (Windows error %d)", err)
    return False


# ------------------------------------------------------------------ the launcher's decision
def choose_version(root, data, now=None, *, running=None):
    """The version the launcher starts now (module docstring); rolls back when the pending version has failed to
    start. `running`: whether the application runs now (None: app_running()). Raises LayoutError when nothing can be
    started safely (by design the only error it raises)."""
    now = time.time() if now is None else now
    if data is None:
        raise L.LayoutError("the user's data root is required (the start records live there)")
    data = resolved(data)
    state = L.read_state(root)
    L.separate(root, data)
    if state.pending is None:
        if not L.startable(root, state.current):
            raise L.LayoutError(f"version {state.current} is not a complete version folder")
        return StartDecision(state.current)
    is_running = app_running if running is None else (lambda: running)
    if is_running():
        return _unchanged(root, state, RUNNING)
    try:
        fd = _lock(data, LOCK_WAIT_S)
    except StateBusy as e:
        return _unchanged(root, state, f"{e}: this launch is not counted, nothing rolled back")
    except (ApplyError, OSError) as e:
        # The records folder is unusable, so nothing can take the lock there (the application's mark_started and
        # apply cannot write current.json either). Decide as before the lock existed: the start record cannot be read,
        # so a pending version with a previous one rolls back (fail closed).
        log.warning("update: the state lock is unavailable (%s)", e)
        return _pending(root, data, now, is_running)
    try:
        return _pending(root, data, now, is_running)
    finally:
        _unlock(fd)


def _unchanged(root, state, reason):
    """Start without counting or changing anything: the current version, else the previous one."""
    for version in (state.current, state.previous):
        if version is not None and L.startable(root, version):
            log.warning("update: %s (%s)", reason, version)
            return StartDecision(version, reason=reason)
    raise L.LayoutError(f"version {state.current} is incomplete and no previous version can be started")


def _pending(root, data, now, is_running):
    """The pending branch, normally under the state lock: current.json and the application's lock are read again."""
    state = L.read_state(root)
    L.separate(root, data)
    if state.pending is None:                           # proven (mark_started) or rolled back meanwhile
        if not L.startable(root, state.current):
            raise L.LayoutError(f"version {state.current} is not a complete version folder")
        return StartDecision(state.current)
    if is_running():                                    # the application took its lock meanwhile
        return _unchanged(root, state, RUNNING)
    back = state.previous if state.previous is not None and L.startable(root, state.previous) else None
    if not L.startable(root, state.current):
        if back is None:
            raise L.LayoutError(f"version {state.current} is incomplete and no previous version can be started")
        return _roll_back(root, data, state, f"the new version {state.current} is incomplete")
    if back is None:
        log.warning("update: %s is not yet proven, but no previous version is kept to roll back to", state.current)
        return StartDecision(state.current, reason="pending, no previous version to roll back to")
    if state.current in failed_versions(data):            # an earlier rollback recorded it as failed (A5)
        return _roll_back(root, data, state, f"{state.current} is recorded as a failed version")
    try:
        record = _start_record(data)
    except (ApplyError, ValueError, UnicodeDecodeError, RecursionError) as e:
        return _roll_back(root, data, state, f"the start record is unreadable ({e})")
    if record is None or record[0] != state.current:
        record = (state.current, 0, float(now))
    _, attempts, first = record
    if attempts >= MAX_START_ATTEMPTS:
        return _roll_back(root, data, state, f"{state.current} did not start after {attempts} attempts")
    if attempts and 0 <= first <= now and now - first > START_DEADLINE_S:
        return _roll_back(root, data, state, f"{state.current} did not start within {START_DEADLINE_S} s")
    try:
        _write(data, START_RECORD, {"format": START_FORMAT, "version": state.current, "attempts": attempts + 1,
                                    "first": first})
    except (ApplyError, OSError) as e:
        return _roll_back(root, data, state, f"the start attempt cannot be recorded ({e})")
    return StartDecision(state.current, reason="pending", attempt=attempts + 1)


def _roll_back(root, data, state, reason):
    failed, back = state.current, state.previous
    log.error("update: rolling back from %s to %s: %s", failed, back, reason)
    try:
        _record_failed(data, failed)
    except (ApplyError, OSError) as e:
        log.error("update: the failed version %s could not be recorded (%s)", failed, e)
    restored = True
    try:
        migration.restore_backup(data, back, failed)
    except (ApplyError, OSError) as e:
        restored = False
        log.error("update: the data backup was not fully restored (%s); it is kept", e)
    try:
        L.write_state(root, L.InstallState(back))
    except (L.LayoutError, OSError) as e:
        log.error("update: current.json could not be rolled back (%s); %s is started anyway", e, back)
        return StartDecision(back, True, f"{reason}; current.json not yet rolled back")
    try:
        if restored:
            migration.discard_backup(data, back, failed)
        _remove(data, START_RECORD)
    except (ApplyError, OSError) as e:
        log.warning("update: rollback cleanup incomplete (%s)", e)
    return StartDecision(back, True, reason)


# ------------------------------------------------------------------ the application's record
def mark_started(root, data, version):
    """Record that `version` started: called by the application after its own start-up checks passed. Clears pending
    when it names `version`, removes the migration backup and the start record, and prunes the version folders. True
    when `version` is the current version and its start is recorded; False (logged) otherwise. Never raises for a
    layout, record or removal problem: the application keeps running."""
    try:
        if data is None:
            raise L.LayoutError("the user's data root is required")
        data = resolved(data)
        state = L.read_state(root)
        L.separate(root, data)
    except L.LayoutError as e:
        log.warning("update: the start of %s is not recorded (%s)", version, e)
        return False
    if state.current != version:
        log.warning("update: %s is not the installed current version (%s); nothing recorded", version, state.current)
        return False
    if state.pending == version:
        try:
            with state_lock(data):                       # compare-and-swap (review M2): a launcher's rollback is
                again = L.read_state(root)               # either complete before this read or never starts
                if again != state:
                    log.warning("update: current.json changed meanwhile (%s); the start of %s is not recorded",
                                again, version)
                    return False
                L.write_state(root, L.InstallState(version, state.previous))
        except (L.LayoutError, ApplyError, OSError) as e:
            log.error("update: the start of %s could not be recorded (%s)", version, e)
            return False
        log.info("update %s started; it is now the proven current version", version)
        if state.previous is not None:
            try:
                migration.discard_backup(data, state.previous, version)
            except (ApplyError, OSError) as e:
                log.warning("update: the data backup was not removed (%s)", e)
    try:
        _remove(data, START_RECORD)
    except (ApplyError, OSError) as e:
        log.warning("update: the start record was not removed (%s)", e)
    try:
        prune_versions(root, data)
    except (L.LayoutError, OSError) as e:
        log.warning("update: old version folders were not removed (%s)", e)
    return True


# ------------------------------------------------------------------ the application's start hook (M9)
@dataclass(frozen=True)
class AppStart:
    root: Path                         # the install root of the running version
    version: str                       # the running version
    started: bool                      # mark_started's result: the start is recorded
    swept: int                         # stale staging folders removed


def on_application_start(*, found=None, data=None, staging_parent=None):
    """The application's update hook ("the application's calls" in the R4 report). Call ONCE per start, after the
    start-up checks passed, while the single-instance lock is held, and before any update check (call site: the module
    docstring). It does, in this order:
        found = install_layout.running_install()                      # None from source: NOTHING is done
        mark_started(found[0], release.data_root(), found[1])
        Updater(version, NoUpdateSource(), withheld=failed_versions(data)).sweep_stale()
    The Updater gets a source that refuses every fetch and the built-in keys; only its sweep runs (staging folders a
    crashed run left; the lock guarantees no other run uses one). Nothing is downloaded, checked or applied.
    Returns an AppStart, or None in a development checkout or when anything failed (logged). Never raises an Exception
    into the application's start. `found`, `data` and `staging_parent` are for tests (defaults: the running build,
    the per-user data root, the user's temporary folder)."""
    try:
        found = L.running_install() if found is None else found
        if not found:
            return None
        root, version = found
        data = release.data_root() if data is None else data
        started = mark_started(root, data, version)
        updater = Updater(version, NoUpdateSource(), staging_parent=staging_parent, withheld=failed_versions(data))
        swept = updater.sweep_stale()
        log.info("update: start of %s %s; %d stale staging folder(s) removed", version,
                 "recorded" if started else "NOT recorded", swept)
        return AppStart(Path(root), version, started, swept)
    except Exception as e:                                   # the application starts regardless
        log.error("update: the start-up hook failed (%s: %s); the application continues", type(e).__name__, e)
        return None
