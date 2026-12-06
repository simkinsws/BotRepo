"""The frozen build's entry script (PyInstaller runs it as __main__ inside MSFarmBot.exe).

FIRST the key-release guard: a frozen build has no `python -m`, so msbot.farm.release_guard.command() starts the guard
as this same EXE with FROZEN_FLAG. dispatch() then runs the guard and exits, before the interface, a data folder or any
heavy library is imported. Every other start runs the customer application (ENTRY_MODULE), whose own main() calls the
same dispatch first as well.

ENTRY_MODULE is the modern interface. F-08 (the UI library licence, release_build/decisions.py) is open; if the user's
decision ships another interface, this name changes, nothing else."""
import sys

ENTRY_MODULE = "msbot.modern_app"


def run():
    from msbot.farm import release_guard
    release_guard.dispatch()                 # FROZEN_FLAG: the guard runs and the process exits here
    from msbot.modern_app import main        # static import: the build's analysis must see the application
    return main()


if __name__ == "__main__":
    sys.exit(run())
