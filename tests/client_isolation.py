"""Test isolation for msbot.client's process-wide state (0.1.7 RC regression, 2026-12-14).

msbot.client keeps the game window's measured size and the manual choice in module globals. The capture layer sets the
size whenever a test grabs a window or picture, and several test modules leave it behind (for example 800x600 or
1366x768). In one full-discovery process a later module then runs with an identified Cosmic or Classic client, while
run alone it sees an unidentified client. Modules that assume the unidentified client import these module fixtures:

    from tests.client_isolation import setUpModule, tearDownModule  # noqa: F401,E402

setUpModule pins the client to unidentified (no measured size, manual choice Automatic), exactly the state of a module
run alone; tearDownModule restores whatever was there before, so every later module runs exactly as it did without this
fixture. Test-only: nothing in msbot changes."""
from msbot import client as _game_client

_saved = []


def setUpModule():
    _saved.append((_game_client.manual(), _game_client.measured()))
    _game_client.observe(None)
    _game_client.set_manual(_game_client.AUTO)


def tearDownModule():
    manual, size = _saved.pop()
    _game_client.set_manual(manual)
    _game_client.observe(size)
