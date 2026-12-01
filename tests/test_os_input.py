"""Real Windows SendInput test into OUR OWN test window (never the game).

Keys are only sent while the test window is the foreground window (same guard as the farm loop). If Windows does not
let the test window come to the front, the test is skipped and nothing is sent anywhere. Opt-in: MSBOT_OS_INPUT_TEST=1
(so a normal test run never sends real keystrokes)."""
import ctypes
import os
import sys
import time
import unittest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from msbot.farm.input import EmergencyStop, InputEngine, Win32Keyboard


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("MSBOT_OS_INPUT_TEST") == "1",
                     "set MSBOT_OS_INPUT_TEST=1 to send real keystrokes into a test window")
class TestRealSendInput(unittest.TestCase):
    def test_scan_code_pulses_reach_the_focused_window(self):
        app = QApplication.instance() or QApplication([])
        got = []

        class W(QWidget):
            def keyPressEvent(self, e):
                if not e.isAutoRepeat():
                    got.append(("down", e.key(), time.monotonic()))

            def keyReleaseEvent(self, e):
                if not e.isAutoRepeat():
                    got.append(("up", e.key(), time.monotonic()))
        w = W(); w.setWindowTitle("msbot input test (not the game)"); w.resize(300, 120); w.show()
        hwnd = int(w.winId())
        u = ctypes.WinDLL("user32")
        for _ in range(50):
            w.raise_(); w.activateWindow(); u.SetForegroundWindow(hwnd); app.processEvents(); time.sleep(0.02)
            if u.GetForegroundWindow() == hwnd:
                break
        is_fg = lambda: u.GetForegroundWindow() == hwnd
        if not is_fg():
            w.close(); self.skipTest("Windows did not bring the test window to the front: nothing was sent")
        # our OWN test window (not a game): its own foreground check replaces the S1 lab-client gate for this test only
        eng = InputEngine(Win32Keyboard(authorize=is_fg), is_fg, EmergencyStop())
        self.addCleanup(eng.release_owner)       # I1a: real keys -> the real input owner, released after the test
        lat = []
        for key, qt_key in (("right", Qt.Key.Key_Right), ("left", Qt.Key.Key_Left)) * 3:
            n = len(got)
            r = eng.pulse(key, 0.05)
            self.assertTrue(r.sent, r.reason)
            end = time.monotonic() + 1
            while len(got) < n + 2 and time.monotonic() < end:
                app.processEvents(); time.sleep(0.001)
            self.assertEqual([(g[0], g[1]) for g in got[n:n + 2]], [("down", qt_key), ("up", qt_key)])
            lat.append((got[n][2] - r.t_down) * 1000)
        w.close(); app.processEvents()
        print(f"\nSendInput -> window key event latency: max {max(lat):.1f} ms over {len(lat)} pulses")
        self.assertEqual(eng.held, set())


if __name__ == "__main__":
    unittest.main()
