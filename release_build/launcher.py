"""The stable launcher, <install root>\\MSFarmBot.exe (msbot.install_layout.LAUNCHER_EXE): the Start-menu shortcut's
target. It asks the update core which version to start, starts that version's application EXE with the same
arguments, and exits: at once for a settled install; for a PENDING version after watching it, at most START_DEADLINE_S
(10 minutes; "A PENDING version" below).

Which version: msbot.update.startup.choose_version(install root, msbot.release.data_root()) - the current version of
current.json; while an applied update is pending (not yet proven to start) it also counts the launch and rolls back to
the previous version when the new one failed to start (R4 design A5; the records live in the user's data folder). It
starts nothing else: no state of its own, no window, never an input host (the key-release guard is the application EXE
itself, so the launcher refuses the guard's flag). A missing or invalid record, or no complete version to start
(LayoutError), starts nothing and tells the user to reinstall: their data lives in the per-user data folder and is
kept. A data folder that cannot be determined or resolved never stops a start (review M-3): the current version is
started as before M9, and a pending one's launch is not counted.

After an update (F-14 automatic relaunch): the application that has just installed an update starts this launcher with
exactly `AFTER_UPDATE <its process id>` and then closes. The launcher first waits, at most AFTER_UPDATE_WAIT_S, until
that process has exited AND the application's single-instance lock is free (msbot.update.startup.app_running), then
starts as usual WITHOUT those arguments: choose_version counts the pending version's start (it would not while the old
process still runs) and rolls back when it fails. On the timeout it starts nothing and asks the user to start MS Farm
Bot again (the update stays installed and pending; the next start decides as usual). Invalid arguments start nothing.
The wait is Win32 only (OpenProcess + WaitForSingleObject, then a poll of the lock); it has no rollback of its own.
Residual: a process id reused by another process between the application's exit and this wait only makes the wait
longer (at most AFTER_UPDATE_WAIT_S, then the message); the application starts the launcher while it still runs, so the
handle is normally opened on the right process.

A PENDING version (Auto Update completion, 2026-12-09): when choose_version counted this launch of a pending version
(decision.attempt set), the launcher does not exit at once: watch_pending() waits until the version is READY (its
application recorded the start at readiness - msbot.update.startup, READINESS - so current.json no longer names it as
pending), at most START_DEADLINE_S. When the application process ends BEFORE that with a non-zero exit code (a crash, an
exception, a failed start-up check, a hang the user ended), the launcher decides again at once - choose_version counts
the next attempt or, after MAX_START_ATTEMPTS, rolls back - and starts the result; so a version that cannot start is
rolled back without the user starting it three more times. Bounded: every automatic start is one more counted attempt
in the user's data folder (at most MAX_START_ATTEMPTS starts of the new version in all, then the previous one, which is
settled and never watched); a launch that is not counted (the application runs, the state lock is busy, no records)
starts nothing more. At START_DEADLINE_S the watch only stops: nothing is ended, started or rolled back because of
time, and a version still not ready is counted again at the next launch (owner decision, 2026-12-09: elapsed time never
triggers a rollback; only the count does). A clean exit (code 0: the user closed the window before it was ready) is not
restarted; the attempt stays counted. The launcher never ends or signals the application; it only reads its exit code. After a
rollback (here or in a plain launch) the launcher starts the previous version, then tells the user
(rolled_back_text(): neutral, "did not finish starting" - the launcher cannot tell a crash from an interrupted start).

Degraded session (review m-2; documented, no condition added for it): when the pending version runs but its readiness
is never recorded (its page never sent update.ready), the user may still use it, a farm run included. If it then ends
with a non-zero exit code within the watch's START_DEADLINE_S, the launcher starts the pending version again (a counted
attempt) or rolls back. That start is the same as the user's own click on the shortcut: the application opens idle;
the launcher sends no input and starts no farm run and no key-release guard; the ended application's own guard
releases its keys (msbot.farm.release_guard), independently of this restart. After START_DEADLINE_S the launcher has
stopped watching, and a later exit starts nothing."""
import os
import subprocess
import sys
import time
from pathlib import Path

from msbot import install_layout as L
from msbot import release
from msbot import branding
from msbot.update.startup import MAX_START_ATTEMPTS, START_DEADLINE_S, app_running, choose_version, without_records

GUARD_FLAG = "--msbot-release-guard"         # msbot.farm.release_guard.FROZEN_FLAG (not imported: keeps this EXE small)
AFTER_UPDATE = "--after-update"              # msbot.ui.update_commands.AFTER_UPDATE (the application sends it)
AFTER_UPDATE_WAIT_S = 60
POLL_MS = 250
WATCH_POLL_S = 0.5                           # how often the pending version's readiness and process are looked at
TITLE = branding.PRODUCT_NAME                # display only; the EXE keeps its name (msbot.install_layout.LAUNCHER_EXE)
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0
_MB_ICONERROR, _MB_ICONWARNING = 0x10, 0x30


def _message(text, icon=_MB_ICONERROR):
    try:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, icon)
    except Exception:
        print(text, file=sys.stderr)


def rolled_back_text(failed, back):
    """What the user is told after a rollback (the launcher's box; the update card says the same). `failed`: the
    version that did not finish starting, or None when it could not be read. Neutral (review M-3): to the launcher a
    crash and an interrupted start look the same."""
    if not failed:
        return (f"The update did not finish starting, so {TITLE} went back to version {back}.\n\n"
                f"Your settings, profiles and calibration are kept.")
    return (f"The update to version {failed} did not finish starting, so {TITLE} went back to version {back}."
            f"\n\n"
            f"Your settings, profiles and calibration are kept. Version {failed} will not be offered again; "
            f"a newer version will be.")


def pending_version(root):
    """The version current.json names as current AND pending (applied, not yet ready), or None (settled, or the
    state cannot be read)."""
    try:
        s = L.read_state(root)
    except L.LayoutError:
        return None
    return s.current if s.pending is not None and s.pending == s.current else None


def watch_pending(root, data, proc, decision, start, *, sleep=time.sleep, clock=time.monotonic,
                  deadline_s=START_DEADLINE_S):
    """After this launcher started a PENDING version (decision.attempt set; module docstring): wait until it is ready,
    retry a failed start, or roll back. `proc`: the started application (poll() -> None while it runs, else its exit
    code); `start(exe)` starts an application EXE and returns such a process. Returns the launcher's exit code. It
    returns 0 at once when the version is no longer pending (ready, or rolled back by another launch), when the
    application closed cleanly (exit code 0) before it was ready, after deadline_s without readiness (the watch only
    stops; the next launch counts again, and only the count rolls back - never elapsed time), and when a new decision
    was not counted (nothing is started then). Every automatic start is a counted attempt; at most
    MAX_START_ATTEMPTS + 1 starts in all."""
    version = decision.version
    end = clock() + deadline_s
    starts = 1
    while True:
        if pending_version(root) != version:
            return 0                                    # ready: its start is recorded (or the state changed)
        rc = proc.poll()
        if rc is None:
            if clock() >= end:
                return 0                                # still starting: the watch stops; the next launch counts it
            sleep(WATCH_POLL_S)
            continue
        if pending_version(root) != version:
            return 0                                    # it recorded readiness, then closed
        if rc == 0 or starts > MAX_START_ATTEMPTS:
            return 0                                    # closed by the user before it was ready: not restarted
        try:
            exe, nxt = target(root, data)               # counts the next attempt, or rolls back
        except L.LayoutError as e:
            _message(f"{TITLE} cannot start: {e}.\n\nPlease reinstall {TITLE}. Your settings and data are "
                     f"kept.")
            return 2
        if nxt.rolled_back:
            start(exe)                                  # the previous version: settled, never watched
            _message(rolled_back_text(version, nxt.version), _MB_ICONWARNING)
            return 0
        if nxt.attempt is None or nxt.version != version:
            return 0                                    # not counted (running, lock busy, no records): start nothing
        proc = start(exe)
        starts += 1


def after_update_pid(argv):
    """The process id of `AFTER_UPDATE <pid>` (exactly these two arguments, a decimal id that is not this process), or
    None."""
    if len(argv) != 2 or argv[0] != AFTER_UPDATE:
        return None
    text = argv[1]
    if not (isinstance(text, str) and text.isascii() and text.isdigit() and len(text) <= 10):
        return None
    pid = int(text)
    if not 0 < pid <= 0xFFFFFFFF or pid == os.getpid():
        return None
    return pid


def wait_for_exit(pid, timeout_s=AFTER_UPDATE_WAIT_S, running=None):
    """True once the process `pid` has exited and the application's single-instance lock is free, within timeout_s;
    False on the timeout or any failure (then nothing is started). `running`: the lock check (default app_running)."""
    running = app_running if running is None else running
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.OpenProcess.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
        k.CloseHandle.restype = wintypes.BOOL
        k.GetTickCount64.argtypes = ()
        k.GetTickCount64.restype = ctypes.c_uint64
        k.Sleep.argtypes = (wintypes.DWORD,)
        k.Sleep.restype = None
        deadline = k.GetTickCount64() + max(0, int(timeout_s * 1000))
        handle = k.OpenProcess(_SYNCHRONIZE, False, pid)
        if handle:                           # else it has exited already (or cannot be opened: the lock decides)
            try:
                left = max(0, deadline - k.GetTickCount64())
                if k.WaitForSingleObject(handle, min(left, 0xFFFFFFFE)) != _WAIT_OBJECT_0:
                    return False
            finally:
                k.CloseHandle(handle)
        while running():
            if k.GetTickCount64() >= deadline:
                return False
            k.Sleep(POLL_MS)
        return True
    except Exception:
        return False


def target(root, data=None):
    """(the application EXE the launcher starts, the StartDecision): the version choose_version decides (it may count
    a pending version's launch or roll back), then that version's APP_EXE. `data`: the user's data root (default:
    msbot.release.data_root()). When that cannot be determined (RuntimeError without LOCALAPPDATA and a profile
    folder, or OSError), the update core decides without its records (review M-3): the current version starts and
    nothing is counted. LayoutError when nothing can be started safely."""
    try:
        data = release.data_root() if data is None else data
    except (OSError, RuntimeError) as e:
        decision = without_records(root, f"the user's data folder cannot be determined ({e})")
    else:
        decision = choose_version(root, data)
    return L.app_exe(root, decision.version), decision


def main(argv=None, root=None, popen=subprocess.Popen, data=None, wait=None, watch=None):
    """`root`: the install root (default: the folder of this EXE); `data`: the user's data root (default:
    msbot.release.data_root(), the per-user folder in a frozen build); `popen`: the process starter (tests inject
    one: nothing is started); `wait(pid, timeout_s)`: the after-update wait (default wait_for_exit);
    `watch(root, data, proc, decision, start)`: the pending version's watch (default watch_pending)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == [GUARD_FLAG]:
        _message("The launcher is never a key-release guard."); return 2
    if argv[:1] == [AFTER_UPDATE]:
        pid = after_update_pid(argv)
        if pid is None:
            _message(f"{TITLE} could not restart after the update (invalid arguments).\n\n"
                     f"Please start {TITLE} again."); return 2
        if not (wait_for_exit if wait is None else wait)(pid, AFTER_UPDATE_WAIT_S):
            _message(f"{TITLE} was updated, but the previous window did not close in time.\n\n"
                     f"Please start {TITLE} again."); return 3
        argv = []                                        # then a normal start
    root = Path(sys.executable).resolve().parent if root is None else Path(root)
    pending = pending_version(root)                      # before the decision: the version a rollback names
    try:
        exe, decision = target(root, data)
    except L.LayoutError as e:
        _message(f"{TITLE} cannot start: {e}.\n\nPlease reinstall {TITLE}. Your settings and data are kept.")
        return 2
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"          # the application is another frozen program: its own runtime

    def start(path):
        return popen([str(path), *argv], cwd=str(Path(path).parent), env=env, close_fds=True)
    proc = start(exe)
    if decision.rolled_back:
        _message(rolled_back_text(pending, decision.version), _MB_ICONWARNING)
        return 0
    if decision.attempt is not None:                     # a counted launch of a pending version: watch it
        return (watch_pending if watch is None else watch)(root, data, proc, decision, start)
    return 0


if __name__ == "__main__":
    sys.exit(main())
