"""Phase 4: UI-independent confirmation requests. Fail closed: only an explicit, timely "yes" confirms; no / cancel /
no answerer / error / expired never start anything. The Qt adapter shows the same dialogs as before.
Offline; no real input is ever created (Win32Keyboard patched)."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.confirmations import RequestBroker  # noqa: E402
from tests.test_farm_ui import _Base, pump  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402


class Broker(unittest.TestCase):
    def test_only_an_explicit_timely_yes_confirms(self):
        t = [0.0]
        for answer, state in ((True, "yes"), (False, "no"), (None, "cancelled"), ("yes", "cancelled"), (1, "cancelled")):
            b = RequestBroker(lambda r, a=answer: a, clock=lambda: t[0])
            self.assertEqual(b.confirm("T", "x"), state == "yes", answer); self.assertEqual(b.history[-1].state, state)
        b = RequestBroker(None); self.assertFalse(b.confirm("T", "x")); self.assertEqual(b.history[-1].state, "unanswered")

        def boom(r):
            raise RuntimeError("UI gone")
        b = RequestBroker(boom); self.assertFalse(b.confirm("T", "x")); self.assertEqual(b.history[-1].state, "error")

    def test_late_yes_expires_and_says_so(self):
        t = [0.0]; shown = []

        def slow_yes(r):
            if r.kind == "confirm":
                t[0] += 61; return True                          # answered after the 60 s limit
            shown.append(r.text)
        b = RequestBroker(slow_yes, clock=lambda: t[0])
        self.assertFalse(b.confirm("Movement only", "Start?"))
        self.assertEqual([r.state for r in b.history], ["expired", "shown"])
        self.assertIn("expired", shown[0]); self.assertIn("Nothing was started", shown[0])

    def test_warnings_are_shown_and_failures_contained(self):
        got = []; b = RequestBroker(lambda r: got.append((r.kind, r.title, r.text)))
        b.warn("careful"); self.assertEqual(got, [("warn", "Farming", "careful")])
        RequestBroker(None).warn("nobody")                                 # no UI: logged, no exception
        b = RequestBroker(lambda r: 1 / 0); b.warn("x"); self.assertEqual(b.history[-1].state, "error")


class QtAdapter(unittest.TestCase):
    def test_same_dialogs_as_before(self):
        from PySide6.QtWidgets import QMessageBox
        from msbot.ui.qt_requests import qt_answerer
        a = qt_answerer("parent"); SB = QMessageBox.StandardButton
        for button, expect in ((SB.Yes, True), (SB.No, False), (SB.Escape, None), (SB.Close, None)):
            with mock.patch("msbot.ui.qt_requests.QMessageBox.question", return_value=button) as q:
                b = RequestBroker(a); ok = b.confirm("Movement only", "Start?")
                q.assert_called_once_with("parent", "Movement only", "Start?")
                self.assertEqual(ok, expect is True)
        with mock.patch("msbot.ui.qt_requests.QMessageBox.warning") as w:
            RequestBroker(a).warn("Tick 'I am watching the game' first.")
            w.assert_called_once_with("parent", "Farming", "Tick 'I am watching the game' first.")
        with mock.patch("PySide6.QtWidgets.QApplication.activeWindow", return_value="react-window"),                 mock.patch("msbot.ui.qt_requests.QMessageBox.question", return_value=SB.No) as q:
            RequestBroker(a).confirm("Movement only", "Start?")              # over the window in use (React primary)
            q.assert_called_once_with("react-window", "Movement only", "Start?")


class StartGate(_Base):
    def test_start_farm_fails_closed_through_the_broker(self):
        """The real FarmPanel with its real broker: Movement only with every other gate passed starts ONLY on a
        timely Yes; No, cancel, no UI, error and a late Yes create nothing."""
        api = FakeApi()
        w = self.window(lambda: WindowSource("MapleStory", api=api))
        f = w.farm; warned = []
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        f.mode.setCurrentIndex(1); f.watching.setChecked(True)
        t = [0.0]

        def late(r):
            if r.kind == "confirm":
                t[0] += 61; return True
            warned.append(r.text)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            for answerer in (lambda r: False, lambda r: None, None, lambda r: 1 / 0, late):
                f.requests = RequestBroker(answerer, clock=lambda: t[0])
                f.confirm, f.warn = f.requests.confirm, f.requests.warn        # the panel's own wiring
                f.start_farm()
                kb.assert_not_called(); self.assertIsNone(f.loop)
            self.assertTrue(any("expired" in x for x in warned))
            f.requests = RequestBroker(lambda r: True); f.confirm, f.warn = f.requests.confirm, f.requests.warn
            f.start_farm(); kb.assert_called_once(); self.assertTrue(f.loop.snapshot().running)
            w.stop(); self.assertFalse(f.loop.snapshot().running)

    def test_panel_uses_the_broker_with_the_qt_adapter(self):
        from msbot.ui.main_window import MainWindow
        w = MainWindow(self.store); self.addCleanup(w.close)
        self.assertIsInstance(w.farm.requests, RequestBroker)
        self.assertEqual(w.farm.confirm, w.farm.requests.confirm); self.assertEqual(w.farm.warn, w.farm.requests.warn)
        with mock.patch("msbot.ui.qt_requests.QMessageBox.warning") as qw:
            w.farm.start_farm()                                                 # not connected: the same warning
            qw.assert_called_once_with(w.farm, "Farming", "Press START (capture) first.")


# 0.1.7 Classic compatibility: a 1366x768 fake game window identifies the Classic client (msbot.client keeps it in a
# process global); later test modules start with the identification found before this one (the combat data and the
# session EXP rules follow the identified client)
_CLIENT = []


def setUpModule():
    from msbot import client
    _CLIENT.append((client.measured(), client.manual()))


def tearDownModule():
    from msbot import client
    client.observe(_CLIENT[-1][0]); client.set_manual(_CLIENT[-1][1])


if __name__ == "__main__":
    unittest.main()
