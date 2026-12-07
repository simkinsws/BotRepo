"""The React shell's account phase (msbot/ui/shell/account_gate.py), V1 2026-12-07 - OFFLINE, plain Python: a fake
account object (what msbot.account.commands.AccountCommands offers the shell: entitled(running), listeners). The
window's wiring is exercised by tests/react_shell_probe.py (tests/test_react_shell.py). No network, no game, no input."""
import unittest

from msbot.ui.shell import account_gate as G


class FakeAccount:
    def __init__(self):
        self.listeners, self.new, self.running, self.calls = [], (False, "signed out"), (False, "signed out"), []

    def entitled(self, running=False):
        self.calls.append(running)
        return self.running if running else self.new

    def send(self, state, new=None, running=None):
        self.new = new if new is not None else self.new
        self.running = running if running is not None else self.running
        for fn in list(self.listeners):
            fn({"state": state, "entitled": self.new[0]})


class Case(unittest.TestCase):
    def setUp(self):
        self.acct, self.changes, self.stops = FakeAccount(), [], []
        self.g = G.AccountGate(self.acct, lambda: self.changes.append(self.g.open), self.stops.append)

    def sign_in(self):
        self.acct.send("trial", new=(True, "trial active"), running=(True, "trial active"))


class TestTheGate(Case):
    def test_it_starts_closed_and_opens_only_when_a_new_session_is_allowed(self):
        self.assertEqual(self.acct.listeners, [self.g.on_account])
        self.assertFalse(self.g.open); self.g.update(); self.assertFalse(self.g.open)
        self.assertEqual(self.g.farm_blocked(), "sign in first")
        self.acct.send("checking")                                         # signed in, not checked yet
        self.acct.send("offline", new=(False, "the account server could not be reached"))
        self.assertEqual(self.changes, [])
        self.sign_in()
        self.assertTrue(self.g.open); self.assertEqual(self.changes, [True])
        self.assertIsNone(self.g.farm_blocked()); self.assertIsNone(self.g.note())
        self.acct.send("trial")                                            # already open: no second change
        self.assertEqual(self.changes, [True]); self.assertEqual(self.stops, [])

    def test_signing_out_stops_once_and_closes(self):
        self.sign_in()
        self.acct.send("signed_out", new=(False, "signed out"), running=(False, "signed out"))
        self.assertFalse(self.g.open); self.assertEqual(self.changes, [True, False])
        self.assertEqual(self.stops, ["signed out"])
        self.acct.send("signed_out")                                       # the same state again: nothing more
        self.assertEqual(self.stops, ["signed out"]); self.assertEqual(self.changes, [True, False])
        self.assertEqual(self.g.farm_blocked(), "sign in first")
        self.sign_in()                                                     # back: the gate opens, the latch is clear
        self.assertTrue(self.g.open); self.assertIsNone(self.g.stopped)

    def test_a_new_start_needs_the_new_session_rule_while_the_open_map_stays(self):
        self.sign_in()
        self.acct.send("trial", new=(False, "the account check is too old"))   # idle: the map stays shown
        self.assertTrue(self.g.open); self.assertEqual(self.changes, [True])
        self.assertEqual(self.g.farm_blocked(), "the account check is too old")

    def test_a_running_farm_the_account_no_longer_allows_is_stopped_once(self):
        self.sign_in()
        for _ in range(3):
            self.g.tick(True)
        self.assertEqual(self.stops, []); self.assertIn(True, self.acct.calls)     # the RUNNING rule is asked
        self.acct.running = (False, "trial expired")
        for _ in range(5):
            self.g.tick(True)                                              # the farm did not stop yet: no repeat
        self.assertEqual(self.stops, ["trial expired"])
        self.g.tick(False)                                                 # stopped: the latch clears
        self.g.tick(True)                                                  # a run that is still not allowed
        self.assertEqual(self.stops, ["trial expired", "trial expired"])
        self.assertTrue(self.g.open)                                       # not signed out: the map stays

    def test_a_terminal_state_closes_the_gate_while_no_farm_runs(self):
        for state, why in (("expired", "trial expired"), ("no_trial", "no trial started"),
                           ("verify_email", "email not verified")):
            with self.subTest(state=state):
                self.setUp()
                self.sign_in()
                self.assertTrue(self.g.commands_allowed(False))
                self.acct.send(state, new=(False, why), running=(False, why))      # no farm: closes at once
                self.assertFalse(self.g.open); self.assertEqual(self.changes, [True, False])
                self.assertEqual(self.stops, [])                                   # nothing ran: nothing to stop
                self.assertEqual(self.g.farm_blocked(), "sign in first")
                self.assertFalse(self.g.commands_allowed(False))                   # the open map's commands: refused
                self.assertTrue(self.g.commands_allowed(True))                     # (stop / e-stop while one runs)
                self.g.tick(False); self.acct.send(state)                          # stays closed
                self.assertFalse(self.g.open); self.assertEqual(self.changes, [True, False])
                self.sign_in()                                                     # entitled again: it reopens
                self.assertTrue(self.g.open); self.assertEqual(self.changes, [True, False, True])

    def test_while_a_farm_runs_the_running_rule_stops_it_first_then_the_gate_closes(self):
        self.sign_in()
        self.g.tick(True)
        self.acct.send("expired", new=(False, "trial expired"), running=(False, "trial expired"))
        self.assertTrue(self.g.open); self.assertEqual(self.changes, [True])        # the farm still runs: open
        self.assertTrue(self.g.commands_allowed(True))
        self.g.tick(True)
        self.assertEqual(self.stops, ["trial expired"])                              # the running rule: once
        self.g.tick(True)
        self.assertTrue(self.g.open); self.assertEqual(self.stops, ["trial expired"])
        self.g.tick(False)                                                           # stopped: now it closes
        self.assertFalse(self.g.open); self.assertEqual(self.changes, [True, False])
        self.assertFalse(self.g.commands_allowed(False))
        self.assertEqual(self.g.farm_blocked(), "sign in first")

    def test_a_non_terminal_refusal_keeps_the_open_map(self):
        self.sign_in()
        for state in ("offline", "checking", "trial"):
            self.acct.send(state, new=(False, "the account server could not be reached"))
            self.g.tick(False)
            self.assertTrue(self.g.open, state)
        self.assertEqual(self.changes, [True])
        self.assertEqual(self.g.farm_blocked(), "the account server could not be reached")

    def test_it_fails_closed(self):
        self.sign_in()

        def boom(running=False):
            raise RuntimeError("x")
        self.acct.entitled = boom
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            self.assertEqual(self.g.farm_blocked(), "account state unknown")
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            self.g.tick(True)
        self.assertEqual(self.stops, ["account state unknown"])
        self.acct.entitled = lambda running=False: ("yes", "odd")          # only True counts
        self.assertEqual(self.g.entitled(False), (False, "odd"))

    def test_a_failing_stop_is_logged_and_not_repeated(self):
        self.sign_in()
        self.g.stop = lambda why: 1 / 0
        self.acct.running = (False, "trial expired")
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            self.g.tick(True)
        self.g.tick(True)
        self.assertEqual(self.g.stopped, "trial expired")

    def test_close_removes_the_listener(self):
        self.g.close(); self.g.close()
        self.assertEqual(self.acct.listeners, [])
        self.sign_in(); self.assertFalse(self.g.open)


class TestWithoutTheAccount(unittest.TestCase):
    def test_the_gate_never_opens_and_every_start_is_refused(self):
        changes, stops = [], []
        with self.assertLogs("msbot.ui.shell", "ERROR"):
            g = G.AccountGate(None, lambda: changes.append(1), stops.append)
        g.update()
        self.assertFalse(g.open); self.assertEqual(changes, [])
        self.assertEqual(g.farm_blocked(), G.UNAVAILABLE); self.assertEqual(g.note(), G.UNAVAILABLE)
        self.assertEqual(g.entitled(True), (False, G.UNAVAILABLE))
        g.tick(True)
        self.assertEqual(stops, [G.UNAVAILABLE])
        g.close()


if __name__ == "__main__":
    unittest.main()
