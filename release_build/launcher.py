"""The stable launcher, <install root>\\MSFarmBot.exe (msbot.install_layout.LAUNCHER_EXE): the Start-menu shortcut's
target. It asks the update core which version to start, starts that version's application EXE with the same
arguments, and exits.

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
handle is normally opened on the right process."""
import os
import subprocess
import sys
from pathlib import Path

from msbot import install_layout as L
from msbot import release
from msbot.update.startup import app_running, choose_version, without_records

GUARD_FLAG = "--msbot-release-guard"         # msbot.farm.release_guard.FROZEN_FLAG (not imported: keeps this EXE small)
AFTER_UPDATE = "--after-update"              # msbot.ui.update_commands.AFTER_UPDATE (the application sends it)
AFTER_UPDATE_WAIT_S = 60
POLL_MS = 250
TITLE = "MS Farm Bot"
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0


def _message(text):
    try:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, 0x10)          # MB_ICONERROR
    except Exception:
        print(text, file=sys.stderr)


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


def main(argv=None, root=None, popen=subprocess.Popen, data=None, wait=None):
    """`root`: the install root (default: the folder of this EXE); `data`: the user's data root (default:
    msbot.release.data_root(), the per-user folder in a frozen build); `popen`: the process starter (tests inject
    one: nothing is started); `wait(pid, timeout_s)`: the after-update wait (default wait_for_exit)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == [GUARD_FLAG]:
        _message("The launcher is never a key-release guard."); return 2
    if argv[:1] == [AFTER_UPDATE]:
        pid = after_update_pid(argv)
        if pid is None:
            _message("MS Farm Bot could not restart after the update (invalid arguments).\n\n"
                     "Please start MS Farm Bot again."); return 2
        if not (wait_for_exit if wait is None else wait)(pid, AFTER_UPDATE_WAIT_S):
            _message("MS Farm Bot was updated, but the previous window did not close in time.\n\n"
                     "Please start MS Farm Bot again."); return 3
        argv = []                                        # then a normal start
    root = Path(sys.executable).resolve().parent if root is None else Path(root)
    try:
        exe, _decision = target(root, data)
    except L.LayoutError as e:
        _message(f"MS Farm Bot cannot start: {e}.\n\nPlease reinstall MS Farm Bot. Your settings and data are kept.")
        return 2
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"          # the application is another frozen program: its own runtime
    popen([str(exe), *argv], cwd=str(exe.parent), env=env, close_fds=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
