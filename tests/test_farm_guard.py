"""The application's farm loop and the key-release guard (2026-12-02) - OFFLINE: offscreen Qt, synthetic frames, a
mocked keyboard class. No game, no key is ever sent.

The gap this closes: the application's input modes (Walk only / Walk + attack) hold keys from the application's own
process. If that process dies while a key is down, nothing in it can release the key. The session tool already
starts the key-release guard (msbot.farm.release_guard); now the application does too:
- no guard, no input: the guard is armed before any key can be sent, and a start without it is refused;
- the guard is told to go - it then sends nothing - only after the loop has stopped and released its own keys;
- a guard that is lost while the loop runs stops the loop.
Every test uses a fake guard, except one that arms the REAL guard process in record-only mode (it writes what it
would release to a file and sends nothing)."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from msbot.capture import WindowSource  # noqa: E402
from msbot.farm import release_guard as RG  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import SCAN  # noqa: E402
from msbot.ui import farm_panel as FP  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402
from tests.test_farm_ui import FakeGuard, _Base, pump  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402

app = QApplication.instance() or QApplication([])
KEYBOARD = "msbot.ui.farm_panel.Win32Keyboard"


class TestGuardKeys(unittest.TestCase):
    def test_the_keys_come_from_the_farm_configuration(self):
        self.assertEqual(FP.guard_keys(FarmConfig()), ["ctrl", "left", "right"])            # potions off: no key
        c = FarmConfig(key_attack="z", hp_potion_key="delete", mp_potion_key="end")
        self.assertEqual(FP.guard_keys(c), ["delete", "end", "left", "right", "z"])
        self.assertTrue(all(k in SCAN for k in FP.guard_keys(c)))

    def test_every_key_field_of_the_configuration_is_covered(self):
        """No second list to drift: a key field added to FarmConfig later is released by the guard without a change
        here (fields named key_* or *_key)."""
        fields = [f for f in vars(FarmConfig()) if "key" in f]
        self.assertEqual(sorted(fields), ["hp_potion_key", "key_attack", "key_left", "key_right", "mp_potion_key"])
        self.assertTrue(all(f.startswith("key_") or f.endswith("_key") for f in fields))


class TestApplicationGuard(_Base):
    def ready(self, mode=1):
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(mode); w.farm.watching.setChecked(True)
        return w

    def test_the_default_guard_is_the_real_one_and_never_record_only(self):
        w = MainWindow(self.store, source_factory=lambda: WindowSource("MapleStory", api=FakeApi()))
        self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        g = w.farm.release_guard(["left"], "guard.log")                  # built, NOT started
        self.assertIsInstance(g, RG.ReleaseGuard)
        self.assertEqual((g.keys, g.log, g.record, g.proc, g.pid), (["left"], "guard.log", None, None, os.getpid()))

    def test_practice_mode_needs_no_guard(self):
        w = self.ready(mode=0)
        with mock.patch(KEYBOARD) as kb:
            w.farm.start_farm(); self.assertTrue(w.farm.loop.snapshot().running)
            kb.assert_not_called()
        self.assertEqual(self.guards, []); self.assertIsNone(w.farm.guard)
        w.stop()

    def test_the_guard_is_armed_before_the_question_and_before_any_keyboard_exists(self):
        w = self.ready(); order = []

        class Guard(FakeGuard):
            def start(self, timeout=8.0):
                order.append("guard armed")
                return super().start(timeout)
        w.farm.release_guard = lambda keys, log: (self.guards.append(Guard(keys, log)), self.guards[-1])[1]
        w.farm.confirm = mock.Mock(side_effect=lambda *a: (order.append("question"), True)[1])
        with mock.patch(KEYBOARD, side_effect=lambda *a, **k: (order.append("keyboard"), mock.MagicMock())[1]):
            w.farm.start_farm()
            self.assertEqual(order, ["guard armed", "question", "keyboard"])
            g, = self.guards
            self.assertIs(w.farm.guard, g); self.assertTrue(g.alive())
            c = w.farm.cfg                                               # exactly the keys this loop can press
            self.assertEqual(g.keys, sorted({c.key_left, c.key_right, c.key_attack}))
            self.assertEqual(len(g.keys), 3)
            self.assertEqual(Path(g.log), self.d / "logs" / "release_guard.jsonl")
            self.assertTrue(w.farm.loop.snapshot().running)
            w.stop()

    def test_with_a_character_keys_file_the_guard_releases_its_role_keys(self):
        """Keyboard Mapping C-5 (spec 4.2 K-4; re-check item 4): the Start validates the character's role keys and
        the guard's list is built from the same configuration, so it holds them."""
        from msbot import character_keys as CK
        p = CK.keys_path(self.d); p.parent.mkdir(parents=True)
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "z", "hp_potion_key": "x", "hp_potion_pct": 50}')
        w = self.ready()
        with mock.patch(KEYBOARD):
            w.farm.start_farm()
            g, = self.guards
            self.assertEqual(w.farm.cfg.key_attack, "z")
            self.assertEqual(g.keys, FP.guard_keys(w.farm.cfg))
            self.assertTrue({"left", "right", "z", "x"} <= set(g.keys)); self.assertNotIn("ctrl", g.keys)
            self.assertTrue(w.farm.loop.snapshot().running)
            w.stop()

    def test_no_guard_no_input(self):
        w = self.ready()
        w.farm.release_guard = lambda keys, log: (self.guards.append(FakeGuard(keys, log, ok=False)), self.guards[-1])[1]
        with mock.patch(KEYBOARD) as kb:
            w.farm.start_farm()
            kb.assert_not_called(); w.farm.confirm.assert_not_called()   # refused before the user is even asked
        self.assertIsNone(w.farm.loop); self.assertIsNone(w.farm.guard)
        self.assertIn("key-release guard could not be started", self.warned.call_args[0][0])
        self.assertFalse(w.farm.estop._poller is not None)               # nothing of an input mode was started

    def test_a_no_from_the_user_sends_the_guard_away(self):
        w = self.ready(); w.farm.confirm.return_value = False
        with mock.patch(KEYBOARD) as kb:
            w.farm.start_farm(); kb.assert_not_called()
        g, = self.guards
        self.assertEqual(g.events, ["start", "disarm"]); self.assertIsNone(w.farm.guard); self.assertIsNone(w.farm.loop)

    def test_a_guard_lost_while_the_question_is_open_refuses_the_start(self):
        w = self.ready()
        w.farm.confirm = mock.Mock(side_effect=lambda *a: (setattr(self.guards[-1], "running", False), True)[1])
        with mock.patch(KEYBOARD) as kb:
            w.farm.start_farm(); kb.assert_not_called()
        self.assertIsNone(w.farm.loop); self.assertIsNone(w.farm.guard)
        self.assertIn("key-release guard stopped", self.warned.call_args[0][0])

    def test_the_guard_goes_only_after_the_loop_stopped_and_released_its_keys(self):
        w = self.ready(); seen = []

        class Guard(FakeGuard):
            def disarm(self, timeout=5.0):
                loop = w.farm.loop
                seen.append((loop.snapshot().running, set(loop.engine.held), loop._thread))
                return super().disarm(timeout)
        w.farm.release_guard = lambda keys, log: (self.guards.append(Guard(keys, log)), self.guards[-1])[1]
        with mock.patch(KEYBOARD):
            w.farm.start_farm(); self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5))
            pump(lambda: False, 0.4)
            self.assertEqual(seen, [])                                    # armed for the whole run
            w.farm.stop_farm("stopped by user (STOP FARM)")
        self.assertEqual(seen, [(False, set(), None)])                    # loop stopped, no key held, thread gone
        self.assertIsNone(w.farm.guard); self.assertEqual(self.guards[0].events, ["start", "disarm"])

    def test_a_restart_replaces_the_guard_and_closing_the_window_sends_it_away(self):
        w = self.ready()
        with mock.patch(KEYBOARD):
            w.farm.start_farm(); w.farm.start_farm()
            first, second = self.guards
            self.assertEqual(first.events, ["start", "disarm"]); self.assertTrue(second.alive())
            self.assertIs(w.farm.guard, second)
            w.close(); app.processEvents()                               # normal exit of the application
        self.assertEqual(second.events, ["start", "disarm"]); self.assertIsNone(w.farm.guard)

    def test_a_lost_guard_stops_the_running_loop(self):
        w = self.ready()
        with mock.patch(KEYBOARD):
            w.farm.start_farm(); self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5))
            self.guards[0].running = False                               # the guard process is gone
            self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 5))
            s = w.farm.loop.snapshot()
            self.assertIn("KEY-RELEASE GUARD LOST", s.stopped_reason); self.assertEqual(set(w.farm.loop.engine.held), set())
            self.assertIsNone(w.farm.guard)
            self.assertTrue(pump(lambda: "KEY-RELEASE GUARD LOST" in w.farm.labels["Stopped"].text(), 3))
            calls = w.farm.confirm.call_count
            w.farm.start_farm()                                          # only a new Start (gates + question) resumes
            self.assertEqual(w.farm.confirm.call_count, calls + 1); self.assertTrue(self.guards[-1].alive())
            w.stop()

    def test_a_latched_stop_keeps_the_guard_until_stop_or_start(self):
        """An emergency stop releases the keys inside the application; the guard stays armed (harmless: it only ever
        sends key-ups) and goes with the next Stop, Start or exit."""
        w = self.ready()
        with mock.patch(KEYBOARD):
            w.farm.start_farm(); self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5))
            w.farm.estop.trigger("test")
            self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 5))
            pump(lambda: False, 0.3)
            self.assertTrue(self.guards[0].alive()); self.assertIs(w.farm.guard, self.guards[0])
            w.farm.stop_farm(); self.assertEqual(self.guards[0].events, ["start", "disarm"])
            w.farm.reset_estop()

    def test_the_guard_log_is_bounded(self):
        w = self.ready(); f = self.d / "logs" / "release_guard.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"x" * 100)
        self.assertEqual(w.farm._guard_log(), f); self.assertEqual(f.stat().st_size, 100)      # small: kept
        f.write_bytes(b"x" * (FP.GUARD_LOG_MAX + 1))
        self.assertEqual(w.farm._guard_log(), f)
        self.assertFalse(f.exists()); self.assertEqual((self.d / "logs" / "release_guard.jsonl.1").stat().st_size,
                                                       FP.GUARD_LOG_MAX + 1)                    # one older file

    def test_the_real_guard_process_record_only_around_a_walk_run(self):
        """The REAL guard process, record-only: armed while the Walk run is on, gone after Stop, nothing released."""
        w = self.ready(); rec = self.d / "would_release.jsonl"
        w.farm.release_guard = lambda keys, log: RG.ReleaseGuard(keys, log=log, record=str(rec))
        w.farm.confirm = mock.Mock(side_effect=lambda *a: (pump(lambda: False, 0.15), True)[1])   # as a dialog: the UI runs
        with mock.patch(KEYBOARD):
            w.farm.start_farm()
            g = w.farm.guard
            self.addCleanup(lambda: g.proc is not None and g.proc.poll() is None and g.proc.kill())
            self.assertIsInstance(g, RG.ReleaseGuard); self.assertTrue(g.alive()); self.assertEqual(g.state, "armed")
            self.assertNotEqual(g.proc.pid, os.getpid())                  # a separate process
            self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5)); pump(lambda: False, 0.3)
            self.assertTrue(w.farm.loop.snapshot().running, w.farm.loop.snapshot().stopped_reason)
            w.farm.stop_farm("stopped by user (STOP FARM)")
        self.assertEqual((g.state, g.proc.returncode), ("disarmed", RG.EXIT_CLEAN)); self.assertIsNone(w.farm.guard)
        self.assertFalse(rec.exists())                                    # a clean stop: the guard released nothing
        events = [json.loads(x) for x in (self.d / "logs" / "release_guard.jsonl").read_text().splitlines()]
        self.assertEqual([e["event"] for e in events], ["armed", "disarmed"])
        c = w.farm.cfg
        self.assertEqual((events[0]["keys"], events[0]["host"], events[0]["watching"]),
                         (sorted({c.key_left, c.key_right, c.key_attack}), os.getpid(), True))


class TestFrozenEntryPoints(unittest.TestCase):
    """A frozen single-EXE build has no `python -m`: its guard is the same EXE started with a flag. Every entry point
    of the application hands over to the guard FIRST - before a window, a data folder or anything else."""

    def test_every_application_entry_point_dispatches_the_guard_first(self):
        import importlib
        argv = ["MSFarmBot.exe", RG.FROZEN_FLAG, "--pid", "4242", "--keys", "left,right"]
        for name in ("msbot.app", "msbot.maps_app", "msbot.modern_app"):
            mod = importlib.import_module(name)
            env = dict(os.environ)
            with mock.patch.object(sys, "argv", argv), mock.patch.object(RG, "main", return_value=7) as guard, \
                    mock.patch("PySide6.QtWidgets.QApplication", side_effect=AssertionError("the UI was started")):
                with self.assertRaises(SystemExit) as stop:
                    mod.main()
            self.assertEqual(stop.exception.code, 7, name)
            guard.assert_called_once_with(argv[2:])
            self.assertEqual(dict(os.environ), env, name)                 # nothing else ran (no data folder chosen)

    def test_a_normal_start_is_not_a_guard(self):
        with mock.patch.object(RG, "main", side_effect=AssertionError("guard started")):
            RG.dispatch(["python", "-m"]); RG.dispatch(["MSFarmBot.exe"]); RG.dispatch(["MSFarmBot.exe", "--other"])


if __name__ == "__main__":
    unittest.main()
