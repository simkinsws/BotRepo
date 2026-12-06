"""Which version the launcher starts, the record that a version started, and rollback (R4 design A5, A6, A7;
OFFLINE, 2026-12-06). Pure file logic: no process is started here and nothing of the bot runtime is imported.

THE LAUNCHER (R3, release_build/launcher.py) calls, before it starts anything:

    from msbot import install_layout, release
    from msbot.update.startup import choose_version
    decision = choose_version(install_root, release.data_root())    # install_root: the folder the launcher is in
    exe = install_layout.app_exe(install_root, decision.version)    # start exe, then exit

  A LayoutError means that nothing can be started safely (no valid current.json, or no complete version folder to
  start): start nothing and show the error. decision.rolled_back and decision.reason are for the launcher's log.

THE APPLICATION calls, once per start, AFTER its own start-up checks passed and BEFORE any update check (every version,
also the one a rollback went back to, which then removes the failed version's folder):

    from msbot.update.startup import mark_started
    found = install_layout.running_install()                        # None from source: nothing to record
    if found:
        mark_started(found[0], release.data_root(), found[1])

Records in the per-user data folder (msbot.release.data_root()), in <data>\\update\\, each replaced atomically:
  start-attempts.json   {"format": "msbot-start-attempts/1", "version": "1.0.1", "attempts": 2, "first": <time>}
                        the launches of the PENDING version so far, and the wall-clock time of the first one.
  failed-versions.json  {"format": "msbot-failed-versions/1", "failed": ["1.0.1"]}: versions rolled back. An update
                        check withholds them (Updater(withheld=failed_versions(data))) and apply refuses them, until a
                        newer version is offered (A5).

choose_version, when current.json's pending names the current version (applied, not yet proven):
  - each launch counts one attempt;
  - ROLLBACK when MAX_START_ATTEMPTS launches did not record "started", when START_DEADLINE_S passed since the first
    one, when the new version's folder is incomplete, or when the attempt cannot be read or recorded (an unbounded
    number of failing starts is never risked). Rollback, in this order: the failed version is recorded; the migration
    backup is restored (A6); current.json becomes current = previous, previous = null, pending = null (atomic); the
    backup and the start record are removed. If current.json cannot be written, the previous version is still the one
    started, and the next launch rolls back again.
  - With no complete previous version to go back to, the new version is started (nothing better exists).
mark_started(version) clears pending (the new version has proven that it starts), removes the migration backup and the
start record, and keeps exactly the current and one previous version folder (cleanup.prune_versions)."""
import json
import logging
import math
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .. import install_layout as L
from . import migration
from .cleanup import is_link, prune_versions
from .errors import ApplyError
from .manifest import parse_version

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


@dataclass(frozen=True)
class StartDecision:
    version: str                       # the version folder to start
    rolled_back: bool = False
    reason: str = "current"
    attempt: int = None                # the pending version's launch count, this one included


# ------------------------------------------------------------------ the records
def _records(data):
    d = Path(data) / RECORDS_DIR
    if is_link(data) or is_link(d):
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


# ------------------------------------------------------------------ the launcher's decision
def choose_version(root, data, now=None):
    """The version the launcher starts now (module docstring); rolls back when the pending version has failed to
    start. Raises LayoutError when nothing can be started safely."""
    now = time.time() if now is None else now
    if data is None:
        raise L.LayoutError("the user's data root is required (the start records live there)")
    state = L.read_state(root)
    L.separate(root, data)
    if state.pending is None:
        if not L.startable(root, state.current):
            raise L.LayoutError(f"version {state.current} is not a complete version folder")
        return StartDecision(state.current)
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
            L.write_state(root, L.InstallState(version, state.previous))
        except (L.LayoutError, OSError) as e:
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
