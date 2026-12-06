"""The stable launcher, <install root>\\MSFarmBot.exe (msbot.install_layout.LAUNCHER_EXE): the Start-menu shortcut's
target. It reads current.json, starts the current version's application EXE with the same arguments, and exits.

Nothing else: no rollback and no 'started' record (R4 / M9), no state of its own, no window, never an input host (the
key-release guard is the application EXE itself, so the launcher refuses the guard's flag). A missing or invalid
record, or a current version that is not complete, starts nothing and tells the user to reinstall: their data lives in
the per-user data folder and is kept."""
import os
import subprocess
import sys
from pathlib import Path

from msbot import install_layout as L

GUARD_FLAG = "--msbot-release-guard"         # msbot.farm.release_guard.FROZEN_FLAG (not imported: keeps this EXE small)
TITLE = "MS Farm Bot"


def _message(text):
    try:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, 0x10)          # MB_ICONERROR
    except Exception:
        print(text, file=sys.stderr)


def target(root):
    """The application EXE the launcher starts: the current version's, if that version folder is complete."""
    state = L.read_state(root)
    if not L.startable(root, state.current):
        raise L.LayoutError(f"version {state.current} is not installed completely")
    return L.app_exe(root, state.current)


def main(argv=None, root=None, popen=subprocess.Popen):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == [GUARD_FLAG]:
        _message("The launcher is never a key-release guard."); return 2
    root = Path(sys.executable).resolve().parent if root is None else Path(root)
    try:
        exe = target(root)
    except L.LayoutError as e:
        _message(f"MS Farm Bot cannot start: {e}.\n\nPlease reinstall MS Farm Bot. Your settings and data are kept.")
        return 2
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"          # the application is another frozen program: its own runtime
    popen([str(exe), *argv], cwd=str(exe.parent), env=env, close_fds=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
