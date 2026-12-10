"""M3 (C-7 security review, 2026-12-10): every farm start asks the React shell's start veto (FarmPanel.start_blocked =
ReactShell.farm_blocked: the account gate, then each extension's farm_start_blocked() - the account, an update install,
a running key scan (C-9; the keys file dialog until INV-67) - or a calibration / Monster Wizard screen) where the start actually begins:
- the top of the start chain, which the deferred S1 start after the R-B8 preparation's wait also enters (before M3 it
  ran start_farm() directly and skipped every veto);
- again after each confirmation (the question runs in a nested event loop: the account may change meanwhile), in the
  Smart Patrol chain and the development Walk chain.
A refusal shows the veto's own text (the panel's warning, as the bridge's reply shows it) and builds, arms or sends
nothing. No veto (no shell: the developer window, tools): the chain is unchanged.

OFFLINE ONLY: the fakes of tests/test_f13_app_wiring and tests/test_rb8_prepare (fake window API, recording keyboard
mock, fake guard, fake lab verification, fake R-B8). Nothing can reach the OS. The real composition of the veto
(host.farm_block_reason) with the providers' real texts."""
import unittest
from types import SimpleNamespace
from unittest import mock

from msbot.capture import WindowSource
from msbot.ui import keys_commands as KC
from msbot.ui import update_commands as UC
from msbot.ui.shell import host as H
from tests import test_farm_ui as TF
from tests.test_foundation import FakeApi
from tests.test_rb8_prepare import _Prep
from tests.test_ui import pump

CALIB = "close calibration first"
ACCOUNT = "account: trial expired"            # msbot.account.commands.AccountCommands.farm_start_blocked's form


class Veto:
    """The shell's veto over the real host.farm_block_reason: an account, an update and a keys provider (their real
    texts) and the calibration screens of the controller. reason(...) sets what refuses now."""

    def __init__(self, controller):
        self.controller, self.asked = controller, 0
        self.account = SimpleNamespace(farm_start_blocked=lambda: None)
        self.update = SimpleNamespace(farm_start_blocked=lambda: None)
        self.keys = SimpleNamespace(farm_start_blocked=lambda: None)
        self.screens = SimpleNamespace(calib=None, wizard=None)

    def __call__(self):
        self.asked += 1
        return H.farm_block_reason([self.account, self.update, self.keys, self.screens], self.controller)

    def reason(self, which):
        for o in (self.account, self.update, self.keys):
            o.farm_start_blocked = lambda: None
        self.screens.calib = None
        if which == "account":
            self.account.farm_start_blocked = lambda: ACCOUNT
        elif which == "update":
            self.update.farm_start_blocked = lambda: UC.FARM_BLOCKED["installing"]
        elif which == "keys":
            self.keys.farm_start_blocked = lambda: KC.SCANNING
        elif which == "calibration":
            self.screens.calib = SimpleNamespace(controller=self.controller)


TEXTS = {"account": ACCOUNT, "update": UC.FARM_BLOCKED["installing"], "keys": KC.SCANNING, "calibration": CALIB}


class TestSmartPatrolStart(_Prep):
    """The Smart Patrol input chain (fakes of tests/test_f13_app_wiring) with the R-B8 preparation (S1)."""

    def veto(self, w):
        v = w.farm.start_blocked = Veto(w)
        return v

    def deferred(self, which):
        """The M3 finding: a Start waits for the R-B8 preparation; meanwhile a screen opens (or the account / an update /
        a running key scan refuses); when the preparation ends, start_farm runs again from the top - and is refused
        there with the veto's text: no guard, question, verification, keyboard, F12, R-B8 or run."""
        w, f = self.prepared(gate=self.gate)
        v = self.veto(w)
        self.calls.clear()
        f.start_farm()                                                  # allowed now: the Start waits
        self.assertEqual(self.calls, ["F12.start"]); self.assertIsNotNone(f._rb8_wait)
        v.reason(which)                                                 # opened while it waits
        self.gate.set()
        self.assertTrue(pump(lambda: f._rb8_wait is None, 5))
        self.assertEqual(self.calls, ["F12.start", "F12.stop"])         # the wait ended; nothing else ran
        self.assertEqual(self.warned.call_args[0][0], TEXTS[which])
        self.nothing_built()
        self.assertEqual(self.runs, [])
        v.reason(None)                                                  # closed again: Start works as before
        run = self.started()
        self.assertTrue(run.snapshot().running)
        f.stop_farm()

    def test_the_deferred_start_asks_the_account(self):
        self.deferred("account")

    def test_the_deferred_start_asks_the_update(self):
        self.deferred("update")

    def test_the_deferred_start_asks_the_keys_file_dialog(self):
        self.deferred("keys")

    def test_the_deferred_start_asks_the_calibration_screen(self):
        self.deferred("calibration")

    def test_a_vetoed_start_does_nothing_at_all(self):
        """Refused at the top of the chain: not even the R-B8 wait or its F12 watch starts."""
        w, f = self.prepared(gate=self.gate)
        v = self.veto(w); v.reason("calibration")
        self.calls.clear()
        f.start_farm()
        self.assertEqual(self.calls, []); self.assertIsNone(f._rb8_wait)
        self.assertEqual(self.warned.call_args[0][0], CALIB)
        self.nothing_built()

    def test_asked_again_after_the_confirmation(self):
        """The account changes while the Smart Patrol question is open: refused after the Yes, through the chain's one
        refusal path (the guard disarmed); no verification, keyboard or run."""
        w = self.make(); f = w.farm
        f.rb8_prep = None                                               # the inline load (no preparation)
        v = self.veto(w)

        def yes_but(title, text):
            self.calls.append("confirm"); v.reason("account"); return True
        f.confirm = yes_but
        self.calls.clear()
        f.start_farm()
        self.assertIn("confirm", self.calls); self.assertNotIn("lab.begin", self.calls)
        self.assertEqual(self.warned.call_args[0][0], ACCOUNT)
        self.nothing_built(guard=True)
        self.assertGreaterEqual(v.asked, 2)                             # at the top, and again after the question

    def test_a_failing_veto_refuses(self):
        w = self.make(); f = w.farm
        f.rb8_prep = None

        def boom():
            raise RuntimeError("x")
        f.start_blocked = boom
        with self.assertLogs("msbot.ui", "ERROR"):
            f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "the start check failed")
        self.nothing_built()

    def test_a_reason_that_is_not_text_is_shown_as_text(self):
        """Review S-n2: whatever the provider returns, the warning gets its text (str)."""
        w = self.make(); f = w.farm
        f.rb8_prep = None

        class Reason:
            def __str__(self):
                return "close the dialog first"
        f.start_blocked = Reason
        f.start_farm()
        shown = self.warned.call_args[0][0]
        self.assertIsInstance(shown, str); self.assertEqual(shown, "close the dialog first")
        self.nothing_built()

    def test_no_veto_the_chain_is_unchanged(self):
        w = self.make(); f = w.farm
        f.rb8_prep = None
        self.assertIsNone(f.start_blocked)                              # no shell: no extra check
        run = self.started()
        self.assertTrue(run.snapshot().running)
        f.stop_farm()


class TestWalkStart(TF._Base):
    """The development Walk chain (movement only): asked again after its confirmation."""

    def test_asked_again_after_the_confirmation(self):
        api = FakeApi()
        w = self.window(lambda: WindowSource("MapleStory", api=api))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        f = w.farm
        f.mode.setCurrentIndex(f.mode.findData("movement_only")); f.watching.setChecked(True)
        v = f.start_blocked = Veto(w)
        f.confirm.side_effect = lambda title, text: (v.reason("update"), True)[1]
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            f.start_farm()
            kb.assert_not_called()
        self.assertEqual(self.warned.call_args[0][0], UC.FARM_BLOCKED["installing"])
        self.assertIsNone(f.loop); self.assertIsNone(f.guard)
        self.assertEqual(self.guards[-1].events, ["start", "disarm"])  # armed for the question, then sent away
        self.assertFalse(f.estop._poller is not None and not f.estop._stop_poll.is_set())   # no F12 watch
        f.confirm.side_effect = None; v.reason(None)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            f.start_farm()                                              # allowed: the Walk starts as before
            kb.assert_called_once()
        self.assertTrue(f.loop.snapshot().running)
        f.stop_farm()


if __name__ == "__main__":
    unittest.main()
