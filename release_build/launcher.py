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
started as before M9, and a pending one's launch is not counted."""
import os
import subprocess
import sys
from pathlib import Path

from msbot import install_layout as L
from msbot import release
from msbot.update.startup import choose_version, without_records

GUARD_FLAG = "--msbot-release-guard"         # msbot.farm.release_guard.FROZEN_FLAG (not imported: keeps this EXE small)
TITLE = "MS Farm Bot"


def _message(text):
    try:
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, 0x10)          # MB_ICONERROR
    except Exception:
        print(text, file=sys.stderr)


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


def main(argv=None, root=None, popen=subprocess.Popen, data=None):
    """`root`: the install root (default: the folder of this EXE); `data`: the user's data root (default:
    msbot.release.data_root(), the per-user folder in a frozen build); `popen`: the process starter (tests inject
    one: nothing is started)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == [GUARD_FLAG]:
        _message("The launcher is never a key-release guard."); return 2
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
