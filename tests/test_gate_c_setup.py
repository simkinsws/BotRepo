"""Gate C prerequisites (user, 2026-11-22): one bot instance only, input only to the real MapleStory process,
attack mode offered but never default."""
import sys
import unittest

from msbot import single_instance
from msbot.capture import WindowSource
from tests.test_foundation import FakeApi


class TestSingleInstance(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows mutex")
    def test_second_instance_is_refused(self):
        name = "Local\\MSFarmBot.UnitTest"
        a = single_instance.acquire(name)
        self.addCleanup(single_instance.release, a)
        self.assertTrue(a)
        self.assertFalse(single_instance.acquire(name))


class ProcApi(FakeApi):
    def __init__(self, windows, procs):
        super().__init__(); self.windows = windows; self.procs = procs; self.alive = {h for h, _ in windows}

    def process_name(self, h):
        return self.procs.get(h)


class TestGameWindowSelection(unittest.TestCase):
    def test_real_game_process_wins_over_consoles_and_explorer(self):
        # exactly the 4 windows seen live (2026-11-22 09:23): two bot consoles, an Explorer folder, the game
        wins = [(1, "C:\\GIT\\MapleStoryFarmingBot\\.venv\\Scripts\\python.exe"), (2, "MapleStoryFarmingBot"),
                (3, "C:\\GIT\\MapleStoryFarmingBot\\.venv\\Scripts\\python.exe"), (4, "MapleStory")]
        api = ProcApi(wins, {1: "python.exe", 2: "explorer.exe", 3: "python.exe", 4: "maplestory.exe"})
        self.assertEqual(WindowSource("MapleStory", api=api)._choose(wins), 4)
        wins2 = [(5, "MapleStory"), (6, "MapleStory guide")]          # same title in a browser: process decides
        api2 = ProcApi(wins2, {5: "msedge.exe", 6: "maplestory.exe"})
        self.assertEqual(WindowSource("MapleStory", api=api2)._choose(wins2), 6)

    @unittest.skipUnless(sys.platform == "win32", "Win32")
    def test_input_is_blocked_for_a_window_that_is_not_the_game(self):
        import ctypes
        from msbot.farm.input import input_blocked_reason
        hwnd = ctypes.WinDLL("user32").GetDesktopWindow()            # owned by a process that is not MapleStory
        reason = input_blocked_reason(hwnd)                         # normal launcher: S1 blocks all input (D38)
        self.assertIsNotNone(reason)
        from unittest import mock
        with mock.patch.dict("os.environ", {"MSBOT_LAB": "1"}):     # even in the lab: not the Cosmic client
            reason = input_blocked_reason(hwnd)
        self.assertIsNotNone(reason); self.assertIn("no input is sent", reason)   # unknown or wrong process: refused


class TestAttackModeInUi(unittest.TestCase):
    def test_attack_mode_is_offered_but_never_the_default(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from tests.test_farm_ui import _Base  # noqa: F401  (creates the QApplication)
        import shutil, tempfile
        from pathlib import Path
        from msbot.config import ConfigStore
        from msbot.ui.main_window import MainWindow
        from tests import synthetic as S
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        store = ConfigStore(d); store.save_profile(S.profile())
        store.save_app({"window_title": "MapleStory", "active_profile": "test"})
        w = MainWindow(store); self.addCleanup(w.close)
        modes = [w.farm.mode.itemData(i) for i in range(w.farm.mode.count())]
        self.assertEqual(modes, ["dry_run", "movement_only", "attack", "smart_patrol", "smart_patrol_dry"])   # F-13 (dev)
        self.assertEqual(w.farm.mode.currentData(), "dry_run")
