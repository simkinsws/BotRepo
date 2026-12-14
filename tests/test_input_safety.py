"""S1 (D38, 2026-11-27): environment gate for automated input - mocked only, nothing is ever sent.

Automated gameplay input exists ONLY in the Cosmic lab (MSBOT_LAB=1) and ONLY to the Cosmic lab client process.
Classic (maplestory.exe), unrelated applications and anything unverifiable are refused (fail closed), independent of
the UI mode, at START and on every key-down."""
import os
import sys
import unittest
import uuid
from unittest import mock

from msbot.farm import input as inp
from msbot.farm.input import (CLASSIC_GAME_EXE, LAB_GAME_EXE, EmergencyStop, InputEngine, InputOwnedElsewhere,
                              InputOwner, InputRefused, authorized_foreground, environment_blocked_reason, input_blocked_reason,
                              target_blocked_reason)

UNRELATED = ("calculator.exe", "calc.exe", "notepad.exe", "explorer.exe", "python.exe", "msedge.exe", "chrome.exe",
             "citrix.exe", "maplestory_launcher.exe", "heavenms-localhost-window.exe.bak", "maplestory.exe ",
             "MapleStory.exe")


def lab(on=True):
    env = dict(os.environ)
    if on:
        env["MSBOT_LAB"] = "1"
    else:
        env.pop("MSBOT_LAB", None)
    return mock.patch.dict(os.environ, env, clear=True)


win = mock.patch.object(inp.sys, "platform", "win32")


class TestEnvironment(unittest.TestCase):
    def test_classic_and_normal_launchers_follow_the_app_approval(self):
        with lab(False), win:
            self.assertIsNotNone(environment_blocked_reason())
        for v in ("0", "true", "yes", "", " 1"):
            with mock.patch.dict(os.environ, {"MSBOT_LAB": v}), win:
                self.assertIsNotNone(environment_blocked_reason(), v)
        with mock.patch.dict(os.environ, {"MSBOT_CLASSIC_INPUT": "1"}, clear=True), win:
            self.assertIsNotNone(environment_blocked_reason())
            self.assertIsNone(target_blocked_reason(CLASSIC_GAME_EXE))
        with mock.patch.dict(os.environ, {"MSBOT_CLASSIC_INPUT": "0"}, clear=True), win:
            self.assertIsNotNone(environment_blocked_reason())
            self.assertIsNone(target_blocked_reason(CLASSIC_GAME_EXE))
        with mock.patch.dict(os.environ, {"MSBOT_CLASSIC_INPUT": "1"}, clear=True), win, \
                mock.patch("msbot.release.is_release", return_value=True):
            self.assertIsNotNone(environment_blocked_reason())
            self.assertIsNone(target_blocked_reason(CLASSIC_GAME_EXE))

    def test_unapproved_normal_launchers_keep_the_cosmic_gate(self):
        with mock.patch("msbot.smart_patrol.app_config.APP_CLASSIC_INPUT_APPROVED", False), lab(False), win:
            self.assertIn("Cosmic lab launcher", environment_blocked_reason())
        for v in ("0", "true", "yes", "", " 1"):
            with mock.patch("msbot.smart_patrol.app_config.APP_CLASSIC_INPUT_APPROVED", False), \
                    mock.patch.dict(os.environ, {"MSBOT_LAB": v}), win:
                self.assertIsNotNone(environment_blocked_reason(), v)


class TestTarget(unittest.TestCase):
    def test_classic_is_allowed_under_app_approval(self):
        self.assertIsNone(target_blocked_reason(CLASSIC_GAME_EXE))
        self.assertIsNone(target_blocked_reason("MAPLESTORY.EXE"))


class TestStartGate(unittest.TestCase):
    """input_blocked_reason = the START check of Walk only / Walk + attack."""

    def test_classic_launcher_refuses_even_the_lab_client(self):
        with lab(False), win:
            r = input_blocked_reason(1234, process_name=lambda h: LAB_GAME_EXE)
        self.assertIsNotNone(r)

    def test_lab_classic_unrelated_unknown_and_no_window(self):
        with lab(True), win:
            self.assertIsNone(input_blocked_reason(1, process_name=lambda h: CLASSIC_GAME_EXE))
            for name in ("calculator.exe", "notepad.exe", "python.exe", None):
                self.assertIsNotNone(input_blocked_reason(1, process_name=lambda h, n=name: n), name)
            self.assertIsNotNone(input_blocked_reason(None, process_name=lambda h: LAB_GAME_EXE))
            self.assertIsNotNone(input_blocked_reason(0, process_name=lambda h: LAB_GAME_EXE))

            def boom(h):
                raise OSError("access denied")
            self.assertIsNotNone(input_blocked_reason(1, process_name=boom))      # lookup error -> fail closed

    @unittest.skipUnless(sys.platform == "win32", "Win32 elevation check")
    def test_lab_client_passes_the_environment_gate(self):
        with lab(True), mock.patch.object(inp, "_elevated_pid", return_value=False):
            self.assertIsNone(input_blocked_reason(1, process_name=lambda h: LAB_GAME_EXE))


class TestPerKeyGate(unittest.TestCase):
    """authorized_foreground = re-checked on every key-down and every watchdog pass."""

    def ok(self, fg=7, hwnd=7, name=LAB_GAME_EXE, lab_on=True):
        with lab(lab_on), win:
            return authorized_foreground(hwnd, foreground=lambda: fg, process_name=lambda h: name)

    def test_only_the_lab_client_in_front_is_authorized(self):
        self.assertTrue(self.ok())
        self.assertTrue(self.ok(hwnd=None))

    def test_refusals(self):
        self.assertFalse(self.ok(lab_on=False))                      # normal Cosmic outside the lab
        self.assertTrue(self.ok(lab_on=False, name=CLASSIC_GAME_EXE))  # reviewed Classic target

    def test_errors_fail_closed(self):
        def boom(*a):
            raise OSError("x")
        with lab(True), win:
            self.assertFalse(authorized_foreground(7, foreground=boom, process_name=lambda h: LAB_GAME_EXE))
            self.assertFalse(authorized_foreground(7, foreground=lambda: 7, process_name=boom))


@unittest.skipUnless(sys.platform == "win32", "Win32Keyboard needs Windows")
class TestKeyboardRefusesKeyDowns(unittest.TestCase):
    def kb(self, authorize=None):
        # I1a: an input owner of its own per keyboard (never the session-wide one: a test must not hold real input,
        # and one keyboard's ownership must not make the next keyboard's S1 refusals pass for the wrong reason)
        k = inp.Win32Keyboard(authorize=authorize, owner=InputOwner("Local\\MSFarmBot.S1Test." + uuid.uuid4().hex))
        self.addCleanup(k.release_owner)
        k.user32 = mock.Mock(); k.user32.SendInput.return_value = 1     # never the real SendInput
        return k

    def test_default_gate_refuses_outside_the_lab(self):
        with lab(False):
            k = self.kb()
            self.assertIs(k.authorize, authorized_foreground)
            with self.assertRaises(InputRefused) as cm:
                k.down("right")
            self.assertNotIsInstance(cm.exception, InputOwnedElsewhere)       # refused by S1, not by ownership
            k.user32.SendInput.assert_not_called()

    def test_classic_or_unrelated_foreground_target_behavior(self):
        for name in ("calculator.exe", None):
            with lab(True), mock.patch.object(inp, "_foreground_hwnd", return_value=5), \
                    mock.patch("msbot.capture.window_process_name", return_value=name):
                k = self.kb()
                with self.assertRaises(InputRefused) as cm:
                    k.down("left")
                self.assertNotIsInstance(cm.exception, InputOwnedElsewhere, name)   # refused by S1, not by ownership
                k.user32.SendInput.assert_not_called()

    def test_approved_classic_in_front_gets_the_key(self):
        with lab(False), mock.patch.object(inp, "_foreground_hwnd", return_value=5), \
                mock.patch("msbot.capture.window_process_name", return_value=CLASSIC_GAME_EXE):
            k = self.kb()
            k.down("left"); k.up("left")
        self.assertEqual(k.user32.SendInput.call_count, 2)

    def test_lab_client_in_front_gets_the_key(self):
        with lab(True), mock.patch.object(inp, "_foreground_hwnd", return_value=5), \
                mock.patch("msbot.capture.window_process_name", return_value=LAB_GAME_EXE):
            k = self.kb()
            k.down("left"); k.up("left")
        self.assertEqual(k.user32.SendInput.call_count, 2)

    def test_key_up_is_always_allowed(self):
        k = self.kb(authorize=lambda: False)
        k.up("left")
        k.user32.SendInput.assert_called_once()


class RefusingKb:
    def __init__(self):
        self.events = []

    def down(self, key):
        raise InputRefused("refused")

    def up(self, key):
        self.events.append(("up", key))


class TestEngineWithRefusedKeys(unittest.TestCase):
    """A refused key-down: nothing held, no key-up for a key never pressed, D47/E-stop paths unchanged."""

    def test_pulse_refused_sends_nothing(self):
        kb = RefusingKb(); eng = InputEngine(kb, lambda: True, EmergencyStop())
        r = eng.pulse("right", 0.1)
        self.assertFalse(r.sent); self.assertIn("refused", r.reason)
        self.assertEqual(kb.events, []); self.assertEqual(eng.held, set())

    def test_hold_refused_sends_nothing(self):
        kb = RefusingKb(); eng = InputEngine(kb, lambda: True, EmergencyStop())
        r = eng.hold("left", 0.3)
        self.assertFalse(r.sent); self.assertEqual(kb.events, []); self.assertEqual(eng.held, set())


class TestFarmPanelUsesTheRealGate(unittest.TestCase):
    def test_farm_panel_defaults_are_the_s1_gate(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from msbot.ui import farm_panel
        self.assertIs(farm_panel.input_blocked_reason, input_blocked_reason)
        self.assertIs(farm_panel.authorized_foreground, authorized_foreground)

    def test_classic_start_of_walk_mode_is_refused_with_the_real_gate(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from msbot.capture import WindowSource
        from tests.test_farm_ui import _Base, pump
        from tests.test_foundation import FakeApi

        class T(_Base):
            def runTest(self):
                pass
        t = T(); t.setUp()
        try:
            w = t.window(lambda: WindowSource("MapleStory", api=FakeApi()))
            w.farm.input_blocked = input_blocked_reason                 # the REAL gate (the base test stubs it)
            w.start(); pump(lambda: w.worker.latest() is not None, 10)
            w.farm.mode.setCurrentIndex(1); w.farm.watching.setChecked(True)
            with lab(False), mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
                w.farm.start_farm()
                kb.assert_not_called()
            self.assertIn("Classic", w.farm.warn.call_args[0][0])
            self.assertTrue(w.farm.loop is None or not w.farm.loop.snapshot().running)
            w.stop()
        finally:
            t.doCleanups()


if __name__ == "__main__":
    unittest.main()
