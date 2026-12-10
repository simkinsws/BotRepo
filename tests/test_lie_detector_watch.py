"""D2 (user-approved 2026-12-08 ONLY IF every safety guarantee, independent safeguard, detection coverage and response
deadline is preserved): the farm panel's own Lie Detector check moves off the UI thread (farm_panel.LieDetectorWatch).

What must hold, and is tested here:
- the same check (the capture's newest frame, find_lie_detector, LD_THRESHOLD), at least as often (LD_WATCH_S 0.45 s
  <= the former 0.5 s), never on the UI thread;
- a detection: stored first, then a Smart Patrol run stopped AT ONCE from the watch's thread; the alarm, push and stop
  order exactly once on the UI thread, in the same refresh as the stop order (review M1: tests.test_f13_app_wiring
  TestStopPaths.test_b6_lie_detector); one detection per watch (review m1); a Start before the UI acted is refused with
  the alert, including a detection still in flight (review m2);
- fail-closed: a stuck, failing or dead check ages the safety heartbeat, so the UNCHANGED SAFETY_STALE_S rule stops an
  input run (real window, real farm-loop thread, fake keyboard);
- the run's own check is untouched (tests.test_smart_patrol_app_run covers both checks together).
No game window, no input."""
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MSBOT_OS_INPUT_TEST", "0")

from msbot.farm.loop import SAFETY_STALE_S  # noqa: E402
from msbot.ui import farm_panel as FP  # noqa: E402
from msbot.ui.farm_panel import LD_MSG, LD_WATCH_S, FarmPanel, LieDetectorWatch  # noqa: E402

FIND = "msbot.ui.farm_panel.find_lie_detector"
IMG = object()


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        threading.Event().wait(0.005)
    return cond()


class TestWatch(unittest.TestCase):
    def watch(self, find, frame=lambda: IMG, stop_now=None, period=LD_WATCH_S, start=True):
        w = LieDetectorWatch("owner", frame, time.monotonic, stop_now=stop_now, period=period)
        p = mock.patch(FIND, side_effect=find); p.start(); self.addCleanup(p.stop)
        self.addCleanup(w.stop)
        return w.start() if start else w

    def test_the_period_is_not_longer_than_before(self):
        self.assertLessEqual(LD_WATCH_S, 0.5)                          # the UI check's former period

    def test_attempts_at_its_period_on_its_own_thread(self):
        threads = []
        t0 = time.monotonic()
        w = self.watch(lambda img: (threads.append(threading.current_thread().name), (0.1, (0, 0)))[1])
        self.assertTrue(wait_until(lambda: w.attempts >= 3, 5.0))      # at 0, 0.45, 0.9 s (load only delays them)
        self.assertGreaterEqual(time.monotonic() - t0, 2 * LD_WATCH_S - 0.02)   # never faster than its period
        self.assertEqual(set(threads), {"lie-detector-watch"})
        self.assertIsNone(w.take())

    def test_a_missing_frame_is_an_attempt_as_before(self):
        w = self.watch(lambda img: self.fail("no frame: no match"), frame=lambda: None)
        self.assertTrue(wait_until(lambda: w.attempts >= 1))
        self.assertLessEqual(w.beat(), time.monotonic() + LD_WATCH_S)

    def test_a_hit_is_stored_before_the_run_is_stopped_at_once(self):
        order, box = [], {}

        def stop_now(msg):
            order.append(("stop", msg, box["w"]._hit is not None))
        w = box["w"] = self.watch(lambda img: (0.99, (3, 4)), stop_now=stop_now, start=False)
        w.start()
        self.assertTrue(wait_until(lambda: order))
        self.assertEqual(order, [("stop", LD_MSG, True)])              # stored first
        self.assertEqual(w.take(), (IMG, 0.99, (3, 4))); self.assertIsNone(w.take())   # once
        self.assertTrue(wait_until(lambda: not w.alive))               # one stop, then the watch ends
        threading.Event().wait(0.6); self.assertEqual(len(order), 1)

    def test_without_an_any_thread_stop_one_detection_ends_the_watch(self):
        """A FarmLoop (Walk modes): the UI acts on the stored hit at its next refresh. Review m1: the watch ends at its
        first hit, so a second attempt can never store a second alarm for the same Lie Detector."""
        w = self.watch(lambda img: (0.99, (3, 4)))
        self.assertTrue(wait_until(lambda: not w.alive, 2.0))
        self.assertEqual(w.attempts, 1)
        threading.Event().wait(LD_WATCH_S + 0.1); self.assertEqual(w.attempts, 1)
        self.assertEqual(w.take()[1], 0.99); self.assertIsNone(w.take())

    def test_an_exception_is_not_an_attempt(self):
        w = self.watch(lambda img: (_ for _ in ()).throw(RuntimeError("cv")), period=0.05, start=False)
        with self.assertLogs("msbot.ui", "ERROR") as logs:
            w.start()
            self.assertTrue(wait_until(lambda: w.errors >= 5))
        self.assertEqual(w.attempts, 0)
        self.assertEqual(len([x for x in logs.output if "Lie Detector check failed" in x]), 1)   # throttled
        self.assertAlmostEqual(w.beat(), w._t0 + 0.05)                 # still the start: the heartbeat ages

    def test_beat_follows_the_last_finished_attempt(self):
        gate = threading.Event()
        w = self.watch(lambda img: (gate.wait(5), (0.1, (0, 0)))[1], period=0.05)
        self.assertAlmostEqual(w.beat(), w._t0 + 0.05)                 # blocked in its first attempt
        threading.Event().wait(0.2)
        self.assertAlmostEqual(w.beat(), w._t0 + 0.05)                 # stuck: no advance
        gate.set()
        self.assertTrue(wait_until(lambda: w.beat() > w._t0 + 0.05))

    def test_stop_never_blocks(self):
        gate = threading.Event()
        w = self.watch(lambda img: (gate.wait(5), (0.1, (0, 0)))[1])
        t0 = time.perf_counter(); w.stop()
        self.assertLess(time.perf_counter() - t0, 0.1)                 # the attempt waits up to 5 s
        gate.set(); self.assertTrue(wait_until(lambda: not w.alive))

    def test_stop_with_a_wait_keeps_a_detection_in_flight(self):
        """Review m2: where the panel lets go of a watch it waits (bounded) for the attempt in flight, so a Lie Detector
        that attempt finds is still taken, and no run is stopped from a watch that was told to stop."""
        entered, gate, stops = threading.Event(), threading.Event(), []
        w = self.watch(lambda img: (entered.set(), gate.wait(5), (0.99, (5, 6)))[2], stop_now=stops.append)
        self.assertTrue(entered.wait(2.0))
        threading.Timer(0.05, gate.set).start()
        w.stop(1.0)
        self.assertFalse(w.alive)
        self.assertEqual(w.take(), (IMG, 0.99, (5, 6)))
        self.assertEqual(stops, [])

    def test_the_wait_is_bounded(self):
        entered, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        w = self.watch(lambda img: (entered.set(), gate.wait(5), (0.1, (0, 0)))[2])
        self.assertTrue(entered.wait(2.0))
        t0 = time.perf_counter(); w.stop(FP.LD_JOIN_S)
        self.assertLess(time.perf_counter() - t0, FP.LD_JOIN_S + 0.3)
        self.assertLess(FP.LD_JOIN_S, LD_WATCH_S)


class FakeWatch:
    def __init__(self, hit=None, beat=0.0):
        self.hit, self._beat, self.stopped, self.owner, self.waited = hit, beat, False, None, None

    def take(self):
        h, self.hit = self.hit, None
        return h

    def stop(self, wait_s=0.0):
        self.stopped = True; self.waited = wait_s

    def beat(self):
        return self._beat


def panel(loop=None, watch=None, now=100.0):
    f = SimpleNamespace(loop=loop, _ld_watch=watch, clock=lambda: now, on_lie_detector=mock.Mock(),
                        _run_lie_detector=mock.Mock(return_value=None), _ld_frame=lambda: None,
                        start_blocked=None, warn=mock.Mock())
    f._vetoed = lambda: FarmPanel._vetoed(f)        # M3 (eb9e094): the real start veto, first in _start_farm
    return f


def run(running=True):
    return SimpleNamespace(snapshot=lambda: SimpleNamespace(running=running), stop=mock.Mock())


class TestPanelCheck(unittest.TestCase):
    def test_one_watch_per_running_loop(self):
        from msbot.smart_patrol.app_run import SmartPatrolRun
        loop = run()
        f = panel(loop)
        with mock.patch.object(FP.LieDetectorWatch, "start", lambda self: self):
            self.assertFalse(FarmPanel.check_lie_detector(f))
            w = f._ld_watch
            self.assertIs(w.owner, loop); self.assertIsNone(w.stop_now)        # not a Smart Patrol run: the UI stops
            FarmPanel.check_lie_detector(f); self.assertIs(f._ld_watch, w)     # once
            sp = mock.Mock(spec=SmartPatrolRun); sp.snapshot.return_value = SimpleNamespace(running=True)
            f.loop = sp
            FarmPanel.check_lie_detector(f)                                     # a new loop: a new watch
        self.assertIsNot(f._ld_watch, w); self.assertTrue(w._ev.is_set())
        self.assertEqual(f._ld_watch.stop_now, sp.stop)                        # its any-thread stop

    def test_a_hit_is_acted_on_once_even_after_the_watch_stopped_the_run(self):
        watch = FakeWatch(hit=(IMG, 0.99, (1, 2)))
        loop = run(running=False); watch.owner = loop
        f = panel(loop, watch)
        self.assertTrue(FarmPanel.check_lie_detector(f))
        f.on_lie_detector.assert_called_once_with(IMG, 0.99, (1, 2))
        self.assertTrue(watch.stopped); self.assertIsNone(f._ld_watch)
        self.assertEqual(watch.waited, FP.LD_JOIN_S)                            # an attempt in flight first (m2)
        self.assertFalse(FarmPanel.check_lie_detector(f))                       # nothing twice
        f.on_lie_detector.assert_called_once()

    def test_the_runs_own_stop_is_still_alerted(self):
        loop = run(running=False)
        f = panel(loop); f._run_lie_detector.return_value = IMG
        self.assertTrue(FarmPanel.check_lie_detector(f))
        f.on_lie_detector.assert_called_once_with(IMG, None, None)

    def test_a_start_before_the_ui_acted_alerts_and_does_not_start(self):
        watch = FakeWatch(hit=(IMG, 0.99, (1, 2)))
        f = panel(run(), watch)
        f.on_lie_detector.side_effect = lambda *a: setattr(f, "acted", True)
        FarmPanel._start_farm(f)                                               # returns before every other step
        f.on_lie_detector.assert_called_once_with(IMG, 0.99, (1, 2))
        self.assertTrue(watch.stopped); self.assertIsNone(f._ld_watch)
        self.assertEqual(watch.waited, FP.LD_JOIN_S)
        f.loop.stop.assert_not_called()

    def test_a_vetoed_start_keeps_a_pending_detection_for_the_next_check(self):
        """M3 (eb9e094) puts the start veto first: a refused start stops, takes and builds nothing, so a detection the
        UI has not acted on yet is still alerted by the panel's next check."""
        watch = FakeWatch(hit=(IMG, 0.99, (1, 2)))
        f = panel(run(), watch); f.start_blocked = lambda: "an update is being installed"
        FarmPanel._start_farm(f)
        f.warn.assert_called_once_with("an update is being installed")
        self.assertIs(f._ld_watch, watch); self.assertFalse(watch.stopped)
        f.on_lie_detector.assert_not_called(); f.loop.stop.assert_not_called()
        self.assertTrue(FarmPanel.check_lie_detector(f))                       # the next check alerts it, once
        f.on_lie_detector.assert_called_once_with(IMG, 0.99, (1, 2))

    def test_the_heartbeat_is_capped_by_the_check(self):
        f = panel(watch=FakeWatch(beat=99.0), now=100.0)
        self.assertEqual(FarmPanel._safety_beat(f), 99.0)                      # 1.0 s old: stale (> 0.75)
        self.assertGreater(100.0 - FarmPanel._safety_beat(f), SAFETY_STALE_S)
        f._ld_watch = FakeWatch(beat=100.3)
        self.assertEqual(FarmPanel._safety_beat(f), 100.0)                     # never in the future
        f._ld_watch = None
        self.assertEqual(FarmPanel._safety_beat(f), 100.0)                     # no loop: as before

    def test_the_failure_deadline_is_not_longer_than_before(self):
        """A check that stops: the loop latches at most LD_WATCH_S + SAFETY_STALE_S after its last finished attempt.
        Before: a UI thread stuck in its check latched SAFETY_STALE_S after its last refresh, which came up to 0.5 s
        after its last check."""
        self.assertLessEqual(LD_WATCH_S + SAFETY_STALE_S, 0.5 + SAFETY_STALE_S)


from tests.test_farm_ui import _Base, pump  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402


class TestOnTheRealWindow(_Base):
    """Real MainWindow + FarmPanel + farm-loop thread (movement only) with a fake keyboard, as
    tests.test_safety_isolation.PanelStall."""

    def started(self):
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        f = w.farm
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        f.mode.setCurrentIndex(1); f.watching.setChecked(True)
        p = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); p.start(); self.addCleanup(p.stop)
        f.start_farm(); self.assertTrue(f.loop.snapshot().running)
        self.addCleanup(w.stop)
        return w, f

    def test_never_on_the_ui_thread_and_the_run_keeps_going(self):
        names = []
        with mock.patch(FIND, side_effect=lambda img: (names.append(threading.current_thread().name), (0.1, (0, 0)))[1]):
            w, f = self.started()
            pump(lambda: False, 1.2)
            self.assertTrue(f.loop.snapshot().running)                          # fresh heartbeat: no stop
        self.assertGreaterEqual(len(names), 2)
        self.assertEqual(set(names), {"lie-detector-watch"})
        f.stop_farm("test")

    def test_a_detection_stops_and_alerts_once(self):
        w, f = self.started()
        f.alarm = mock.Mock(); f.push = mock.Mock()
        with mock.patch(FIND, return_value=(0.99, (1, 2))):
            self.assertTrue(pump(lambda: not f.loop.snapshot().running, 3))
            pump(lambda: False, 1.0)
        self.assertIn("LIE DETECTOR", f.loop.snapshot().stopped_reason)
        f.alarm.assert_called_once()

    def test_a_stuck_check_latches_the_run(self):
        """Fail-closed: the check hangs (as a UI thread stuck in it did): the UNCHANGED SAFETY_STALE_S rule stops it."""
        w, f = self.started()
        pump(lambda: False, 0.5); self.assertTrue(f.loop.snapshot().running)
        gate = threading.Event(); self.addCleanup(gate.set)
        with mock.patch(FIND, side_effect=lambda img: (gate.wait(10), (0.1, (0, 0)))[1]):
            t0 = time.monotonic()
            self.assertTrue(pump(lambda: not f.loop.snapshot().running, 5))
            latched_after = time.monotonic() - t0
        s = f.loop.snapshot()
        self.assertIn("SAFETY CHECKS DELAYED", s.stopped_reason)
        self.assertLess(latched_after, LD_WATCH_S + SAFETY_STALE_S + 0.8)

    def test_a_failing_check_latches_the_run(self):
        w, f = self.started()
        pump(lambda: False, 0.5)
        with mock.patch(FIND, side_effect=RuntimeError("cv")), self.assertLogs("msbot.ui", "ERROR"):
            self.assertTrue(pump(lambda: not f.loop.snapshot().running, 5))
        self.assertIn("SAFETY CHECKS DELAYED", f.loop.snapshot().stopped_reason)


if __name__ == "__main__":
    unittest.main()
