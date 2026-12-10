"""INV-65 / review m6 (owner-approved 2026-12-10): the F12 emergency-stop watch never fails silently.

- EmergencyStop.start_hotkey: an unexpected exception inside the watch loop is logged (ERROR, traceback) and LATCHES
  the stop (the existing trigger: every consumer stops and releases exactly as for an F12 press); the thread then ends,
  with no retry and nothing sent.
- watching / watch_lost (read only): an input run whose watch thread is no longer alive - and was not ended by
  stop_hotkey() - is stopped by the existing stop path: the panel's refresh (the release-guard-lost path, _panel_stop),
  the session tool's loop (ses.stop), movement_test's pulse plan. Never after an intentional stop, outside a run or in
  the R-B8 wait (it sends no keys).

OFFLINE ONLY: the REAL watch thread on a fake key state (never the OS's). A watch that ends unseen by its handler is
simulated by end_unseen (how a thread could end so is immaterial to the liveness checks). Fakes of
tests/test_f13_app_wiring (Smart Patrol), tests/test_farm_guard (Walk), tests/test_rb8_prepare (the wait),
tests/test_input_owner_lifecycle (the session tool: the real Win32Keyboard with SendInput replaced by a recorder) and
FakeKeyboard. No key is ever sent."""
import logging
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.farm import input as I  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import EmergencyStop, InputEngine  # noqa: E402
from tests import test_f13_app_wiring as F13  # noqa: E402
from tests import test_farm_guard as FG  # noqa: E402
from tests import test_farm_ui as FUI  # noqa: E402
from tests import test_input_owner_lifecycle as OL  # noqa: E402
from tests import test_rb8_prepare as RP  # noqa: E402
from tests.test_farm_input import FakeKeyboard  # noqa: E402
from tests.test_ui import pump  # noqa: E402

F12 = 0x7B
LOST = "F12 EMERGENCY STOP WATCH LOST"                    # the panel's stop text (a part of it)
TOOL_LOST = "F12 emergency stop watch lost"               # the session tool's stop reason
FAILED = "emergency-stop watch failed: RuntimeError"      # the latch reason of a watch that raised


class Watch:
    """The fake key state of a REAL watch thread: never pressed; raises `error` once it is set."""

    def __init__(self):
        self.error, self.polls = None, 0

    def pressed(self):
        self.polls += 1
        if self.error is not None:
            raise self.error
        return False


def watch_f12(es, calls=None):
    """es.start_hotkey starts the REAL watch thread on a Watch (returned); calls: a harness's call list."""
    w = Watch()

    def start(vk=F12):
        if calls is not None:
            calls.append("F12.start")
        EmergencyStop.start_hotkey(es, vk, is_pressed=w.pressed)
    es.start_hotkey = start
    return w


def end_unseen(es):
    """The watch thread ends WITHOUT stop_hotkey() and without its handler (simulated on the controlling thread: the
    loop told to end, joined, the 'not stopped' state restored). F12 is then not watched although it should be."""
    t = es._poller
    es._stop_poll.set(); t.join(2.0); es._stop_poll.clear()
    assert not t.is_alive()


def thread_alive(es):
    """The watch thread runs (read from the thread itself: the injections work the same on the base commit)."""
    return es._poller is not None and es._poller.is_alive()


class TestWatchThread(unittest.TestCase):
    def check_failure(self, error, reason):
        kb, es = FakeKeyboard(), EmergencyStop()
        eng = InputEngine(kb, lambda: True, es); self.addCleanup(eng.release_all)
        eng.hold("left", 5.0); self.assertEqual(eng.held, {"left"})
        w = Watch(); w.error = error
        with self.assertLogs("msbot.input", "ERROR") as logs:
            es.start_hotkey(F12, is_pressed=w.pressed)
            self.assertTrue(es.wait(2.0), "the failed watch did not latch the emergency stop")
            es._poller.join(2.0)
        self.assertFalse(es._poller.is_alive())                         # the thread ended ...
        time.sleep(0.1); self.assertEqual(w.polls, 1)                   # ... with no retry
        self.assertEqual(es.reason, reason)
        errors = [r for r in logs.records if r.levelno >= logging.ERROR]
        self.assertEqual(len(errors), 1); self.assertIsNotNone(errors[0].exc_info)      # the traceback is logged
        self.assertIs(errors[0].exc_info[0], type(error))
        self.assertEqual(eng.held, set())                                # released by the existing latch ...
        self.assertEqual([e[:2] for e in kb.events], [("down", "left"), ("up", "left")])  # ... and nothing else sent

    def test_an_exception_latches_logs_releases_and_ends_the_thread(self):
        self.check_failure(RuntimeError("injected key-state failure"), FAILED)

    def test_a_system_exit_in_the_watch_latches_too(self):
        self.check_failure(SystemExit(), "emergency-stop watch failed: SystemExit")

    def test_the_liveness_properties(self):
        es, w = EmergencyStop(), Watch()
        self.assertEqual((es.watching, es.watch_lost), (False, False))          # never started
        es.start_hotkey(F12, is_pressed=w.pressed)
        self.assertEqual((es.watching, es.watch_lost), (True, False))
        es.stop_hotkey(); es._poller.join(2.0)
        self.assertEqual((es.watching, es.watch_lost), (False, False))          # an intentional stop is never 'lost'
        es.start_hotkey(F12, is_pressed=w.pressed)                               # the next run's watch
        self.assertEqual((es.watching, es.watch_lost), (True, False))
        end_unseen(es)
        self.assertEqual((es.watching, es.watch_lost), (False, True))           # ended unseen: lost
        self.assertFalse(es.latched)                                             # (only the liveness checks see it)
        es.stop_hotkey(); self.assertFalse(es.watch_lost)
        w.error = RuntimeError("x"); es.start_hotkey(F12, is_pressed=w.pressed)
        self.assertTrue(es.wait(2.0)); es._poller.join(2.0)
        self.assertEqual((es.watching, es.watch_lost), (False, True))           # a failed watch is lost AND latched


class TestPanelSmartPatrol(F13._Panel):
    """A Smart Patrol input run at the panel (tests/test_f13_app_wiring's harness)."""

    def test_a_dead_watch_stops_the_run_through_the_panels_stop_path(self):
        w = self.make(); watch_f12(w.farm.estop, self.calls)
        run = self.started()
        self.assertFalse(pump(lambda: not run.snapshot().running, 0.3))   # a healthy watch: the run goes on
        end_unseen(w.farm.estop)
        self.assert_stopped(run, LOST)                                    # the guard-lost path: keys, guard, F12, R-B8
        self.assertEqual(self.downs(), ["right"])                         # no new input: the run's one key, released
        self.assertFalse(w.farm.estop.latched)                            # the liveness check, not a latch
        self.restart()                                                    # Start works again (a fresh watch)

    def test_an_exception_in_the_watch_latches_and_stops_the_run(self):
        w = self.make(); ctl = watch_f12(w.farm.estop, self.calls)
        run = self.started()
        try:
            ctl.error = RuntimeError("injected key-state failure")
            self.assert_stopped(run, f"emergency stop: {FAILED}")         # exactly the F12 / red-button stop
            self.assertTrue(w.farm.estop.latched)
            self.assertEqual(self.downs(), ["right"])
        finally:
            w.farm.estop.reset()

    def test_no_false_stop_with_a_healthy_watch_after_a_normal_stop_or_between_runs(self):
        w = self.make(); watch_f12(w.farm.estop, self.calls); es = w.farm.estop
        run = self.started()
        self.assertFalse(pump(lambda: not run.snapshot().running, 0.5))
        self.assertEqual((es.watching, es.watch_lost), (True, False))
        w.farm.stop_farm("stopped by user (STOP FARM)")
        self.assert_stopped(run, "stopped by user (STOP FARM)")
        self.assertTrue(pump(lambda: not es.watching, 2))                 # the watch ended after the stop ...
        self.assertFalse(es.watch_lost)                                   # ... intentionally: never 'lost'
        pump(lambda: False, 0.3)                                          # refreshes between runs
        self.assertNotIn(LOST, w.farm.labels["Stopped"].text())
        self.restart()
        self.assertFalse(es.watch_lost); self.assertNotIn(LOST, w.farm.labels["Stopped"].text())


class TestPanelWalk(FUI._Base):
    """A Walk (movement only) run at the panel (tests/test_farm_guard's harness)."""
    ready = FG.TestApplicationGuard.ready

    def test_a_dead_watch_stops_the_walk_loop(self):
        w = self.ready(); watch_f12(w.farm.estop); self.addCleanup(w.farm.estop.stop_hotkey)
        with mock.patch(FG.KEYBOARD):
            w.farm.start_farm(); self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5), self.warned.call_args)
            self.assertFalse(pump(lambda: not w.farm.loop.snapshot().running, 0.3))
            end_unseen(w.farm.estop)
            self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 5))
            s = w.farm.loop.snapshot()
            self.assertIn(LOST, s.stopped_reason); self.assertEqual(set(w.farm.loop.engine.held), set())
            self.assertIsNone(w.farm.guard); self.assertEqual(self.guards[0].events, ["start", "disarm"])
            self.assertTrue(pump(lambda: LOST in w.farm.labels["Stopped"].text(), 3))
            self.assertFalse(w.farm.estop.latched); self.assertFalse(w.farm.estop.watch_lost)   # stop_hotkey ran


class TestWaitScope(RP._Prep):
    """The R-B8 wait sends no keys: the liveness check does not act there (a watch that raises still latches)."""

    def test_the_wait_is_not_stopped_and_the_run_gets_a_fresh_watch(self):
        w, f = self.prepared(gate=self.gate); watch_f12(f.estop, self.calls)
        f.start_farm(); self.assertIsNotNone(f._rb8_wait)
        end_unseen(f.estop); self.assertTrue(f.estop.watch_lost)         # the wait's watch is gone ...
        self.assertFalse(pump(lambda: f._rb8_wait is None, 0.4))         # ... the wait goes on (it sends no keys)
        self.assertFalse(f.estop.latched); self.assertEqual(self.runs, [])
        self.gate.set()
        self.assertTrue(pump(lambda: self.runs and self.runs[-1].snapshot().running, 5), self.calls)
        self.assertEqual((f.estop.watching, f.estop.watch_lost), (True, False))   # the run's own, fresh watch
        self.assertFalse(pump(lambda: not self.runs[-1].snapshot().running, 0.3))
        f.stop_farm()


@unittest.skipUnless(sys.platform == "win32" and (OL.FIX / "labels.json").exists(), "Win32 + fixture")
class TestSessionTool(unittest.TestCase):
    """tools/smart_patrol_session.py through tests/test_input_owner_lifecycle's harness (mocked OS: SendInput replaced
    by a recorder, a recorded guard, a replayed frame)."""
    run_tool = OL.TestToolOwnershipLifecycle.run_tool
    check_released = OL.TestToolOwnershipLifecycle.check_released
    check_guard = OL.TestToolOwnershipLifecycle.check_guard

    def tool(self, mode, seconds=8.0):
        """mode: at the first moment a key is held, the watch ends unseen ('die', on the tool's own thread) or raises
        ('fail', on the watch thread); or 'healthy'. (result, the tool's EmergencyStop)"""
        stops, engines = [], []

        class Engine(InputEngine):
            def __init__(self, *a, **k):
                super().__init__(*a, **k); engines.append(self)

            def hold_set(self, *a, **k):
                r = super().hold_set(*a, **k)
                if mode == "die" and self.held and thread_alive(stops[0]):
                    end_unseen(stops[0])
                return r

        class Watched(EmergencyStop):
            def __init__(self):
                super().__init__(); stops.append(self)

            def start_hotkey(self, vk=F12, **k):                          # the REAL thread, a fake key state
                EmergencyStop.start_hotkey(self, vk, is_pressed=self.pressed)

            def pressed(self):
                if mode == "fail" and any(e.held for e in engines):
                    raise RuntimeError("injected key-state failure")
                return False
        r = self.run_tool(seconds=seconds, patches=(mock.patch.object(I, "EmergencyStop", Watched),
                                                    mock.patch.object(I, "InputEngine", Engine)))
        self.assertEqual(len(stops), 1)
        return r, stops[0]

    def test_a_dead_watch_ends_the_session_with_every_key_released(self):
        r, es = self.tool("die")
        self.assertIsNone(r["err"]); self.assertEqual(r["summary"]["end"], TOOL_LOST)
        self.assertTrue(any(e == "down" for e, _ in r["rec"].events), "no key was ever held")
        self.check_released(r)                                            # keys, input owner, guard after the keys
        self.assertFalse(es.latched)

    def test_an_exception_in_the_watch_latches_and_ends_the_session(self):
        r, es = self.tool("fail")
        self.assertIsNone(r["err"]); self.assertIn(FAILED, r["summary"]["end"])
        self.assertTrue(any(e == "down" for e, _ in r["rec"].events), "no key was ever held")
        self.check_released(r)
        self.assertTrue(es.latched)

    def test_a_healthy_watch_never_stops_the_session(self):
        r, es = self.tool("healthy", seconds=5.0)
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"])
        self.assertNotIn("F12", r["summary"]["end"]); self.assertNotIn("emergency", r["summary"]["end"])
        self.check_released(r)
        es._poller.join(2.0)
        self.assertFalse(es.watching); self.assertFalse(es.watch_lost)   # ended by the tool's stop_hotkey


class TestMovementTest(unittest.TestCase):
    """tools/movement_test.py's pulse plan (every OS object replaced; FakeKeyboard)."""

    def run_plan(self, mode):
        from tools import movement_test as MT
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        kb, stops = FakeKeyboard(), []

        class Watched(EmergencyStop):
            def __init__(self):
                super().__init__(); stops.append(self)

            def start_hotkey(self, vk=F12, **k):                          # the REAL thread, a fake key state
                EmergencyStop.start_hotkey(self, vk, is_pressed=self.pressed)

            def pressed(self):
                if mode == "fail":
                    raise RuntimeError("injected key-state failure")
                return False

        def in_front(hwnd):                                               # the tool's own thread, before the plan
            if mode == "die" and thread_alive(stops[0]):
                end_unseen(stops[0])
            return True
        o = types.SimpleNamespace(player=types.SimpleNamespace(x=600.0), marker=(50.0, 60.0), t=time.monotonic(),
                                  player_status=None, marker_status=None)
        src = types.SimpleNamespace(grab=lambda: None, hwnd=1, api=types.SimpleNamespace(is_foreground=in_front))
        store = types.SimpleNamespace(load_app=lambda: {}, profiles_dir=tmp,
                                      load_profile=lambda n: (types.SimpleNamespace(name="p"), None))
        with mock.patch.multiple(MT, OUT=tmp / "out", ConfigStore=lambda: store, load_farm=lambda d: FarmConfig(),
                                 WindowSource=lambda t: src, PerceptionEngine=lambda p: types.SimpleNamespace(
                                     process=lambda f: o), input_blocked_reason=lambda h: None,
                                 Win32Keyboard=lambda: kb, EmergencyStop=Watched, enable_dpi_awareness=lambda: None):
            rep = MT.main()
        self.assertEqual(kb.events, []); self.assertEqual(rep["pulses"], []); self.assertEqual(rep["held_after"], [])
        return rep, stops[0]

    def test_a_dead_watch_stops_the_plan_before_any_key(self):
        rep, es = self.run_plan("die")
        self.assertEqual(rep["result"], "STOPPED: F12 emergency stop watch lost"); self.assertFalse(es.latched)

    def test_an_exception_in_the_watch_stops_the_plan_before_any_key(self):
        rep, es = self.run_plan("fail")
        self.assertEqual(rep["result"], f"STOPPED by emergency stop ({FAILED})"); self.assertTrue(es.latched)


if __name__ == "__main__":
    unittest.main()
