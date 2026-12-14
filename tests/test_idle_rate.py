"""D1 (user-approved 2026-12-08, 0.1.3 stability and performance recovery): the capture worker runs at engine.IDLE_FPS
while only displays use its frames, and the EXISTING full rate is restored BEFORE a run begins.

- VisionWorker.set_idle / wait_newer: the idle cap, the immediate wake on restore, stop during an idle wait.
- MainWindow: what keeps the full rate (_frames_busy), full_rate_now (the full rate plus one frame grabbed at it).
- FarmPanel.start_farm: the full rate before the first check, kept while the start runs (the real window and start
  chain of tests.test_f13_app_wiring); a refused start falls back to idle afterwards.
- The React calibration and Monster Wizard keep the full rate while open, under their own names (review m6).
- Review m4: a start inside another start's confirmation keeps the full rate until the outer start returns.
- Review m5: the map-scale meter learns at the full rate only (its frame-to-frame method is validated there).
No game window, no input; fake sources only. Timing margins are wide (an idle period is made 1 s where it matters), so
the tests hold under load."""
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MSBOT_OS_INPUT_TEST", "0")

import msbot.engine as E  # noqa: E402
from msbot.ui.main_window import FRESH_WAIT_S, MainWindow  # noqa: E402
from tests.test_p0_diagnostics import FakeEngine, FakeSource  # noqa: E402


def frames_in(w, seconds):
    """Results published by w within `seconds` (counted by frame id)."""
    r0 = w.latest(); id0 = r0.obs.frame_id if r0 is not None else 0
    threading.Event().wait(seconds)
    return w.latest().obs.frame_id - id0


class TestWorkerRate(unittest.TestCase):
    def worker(self, max_fps=30.0):
        w = E.VisionWorker(FakeSource(10 ** 7), FakeEngine(), max_fps=max_fps, draw=None)
        w.start(); self.addCleanup(w.stop)
        self.assertIsNotNone(w.wait_newer(None, 2.0))
        return w

    def test_idle_caps_the_rate_and_full_restores_it(self):
        w = self.worker()
        full = frames_in(w, 1.0)                                       # 30 fps max: ~30 frames
        self.assertGreaterEqual(full, 2 * (E.IDLE_FPS + 1))
        self.assertTrue(w.set_idle(True)); self.assertTrue(w.idle())
        threading.Event().wait(0.25)                                   # the current wait ends
        self.assertLessEqual(frames_in(w, 1.0), E.IDLE_FPS + 1)
        self.assertTrue(w.set_idle(False)); self.assertFalse(w.idle())
        self.assertGreaterEqual(frames_in(w, 1.0), 2 * (E.IDLE_FPS + 1))

    def test_restoring_wakes_the_worker_at_once(self):
        """It never sleeps out the rest of an idle period (made 1 s here)."""
        with mock.patch.object(E, "IDLE_FPS", 1.0):
            w = self.worker()
            w.set_idle(True)
            r = w.wait_newer(w.latest().obs.frame_id, 2.0)             # a frame just published: ~1 s wait ahead
            self.assertIsNotNone(r)
            t0 = time.perf_counter()
            w.set_idle(False)
            self.assertIsNotNone(w.wait_newer(r.obs.frame_id, 2.0))
            self.assertLess(time.perf_counter() - t0, 0.5)

    def test_idempotent_and_never_above_the_full_rate(self):
        w = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=30.0)
        self.assertFalse(w.set_idle(False))                            # already full
        self.assertTrue(w.set_idle(True)); self.assertFalse(w.set_idle(True))
        self.assertEqual(w._fps, E.IDLE_FPS)
        slow = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=E.IDLE_FPS / 2)
        self.assertFalse(slow.set_idle(True)); self.assertFalse(slow.idle())   # a slower source keeps its own rate
        free = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=0)      # unthrottled (tests): capped when idle
        self.assertTrue(free.set_idle(True)); self.assertEqual(free._fps, E.IDLE_FPS)

    def test_stop_during_an_idle_wait_is_prompt(self):
        with mock.patch.object(E, "IDLE_FPS", 1.0):                     # an idle period of 1 s
            w = self.worker()
            w.set_idle(True); w.wait_newer(w.latest().obs.frame_id, 2.0)
        waiter = {}

        def wait():
            waiter["r"] = w.wait_newer(10 ** 9, 5.0)                  # never newer: only stop ends it
        th = threading.Thread(target=wait); th.start()
        t0 = time.perf_counter(); w.stop(); th.join(2.0)
        self.assertLess(time.perf_counter() - t0, 0.5)
        self.assertFalse(th.is_alive())

    def test_the_map_scale_learns_at_the_full_rate_only(self):
        """Review m5: idle frames (5 fps) never feed the map-scale meter; the full rate does, as before D1."""
        eng = FakeEngine()
        w = E.VisionWorker(FakeSource(0), eng, max_fps=30.0)
        self.assertTrue(w.set_idle(True)); self.assertFalse(eng.scale_learning)
        self.assertTrue(w.set_idle(False)); self.assertTrue(eng.scale_learning)
        slow_eng = FakeEngine()
        slow = E.VisionWorker(FakeSource(0), slow_eng, max_fps=E.IDLE_FPS / 2)
        self.assertFalse(slow.set_idle(True)); self.assertFalse(hasattr(slow_eng, "scale_learning"))   # rate unchanged

    def test_the_engine_feeds_the_meter_no_image_while_not_learning(self):
        from msbot.capture import CaptureStatus
        from tests import synthetic as S
        from tests.test_calibration_checks import _frame
        eng = E.PerceptionEngine(S.profile())
        self.assertTrue(eng.scale_learning)                            # the default: every other caller unchanged
        eng._minimap = lambda img, now, cfg=None: {"marker": (10.0, 10.0)}       # a marker, so only the switch decides
        fed = []
        eng.scale_meter.feed = lambda *a: fed.append(a[1] is not None)
        eng.process(_frame(S.scene(), CaptureStatus.OK, "t"))
        eng.scale_learning = False
        eng.process(_frame(S.scene(), CaptureStatus.OK, "t"))
        self.assertEqual(fed, [True, False])                           # None breaks the meter's walk segment

    def test_wait_newer_times_out_without_a_frame(self):
        w = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=30.0)  # never started
        t0 = time.perf_counter()
        self.assertIsNone(w.wait_newer(None, 0.05))
        self.assertGreaterEqual(time.perf_counter() - t0, 0.04)


class TestP95Rank(unittest.TestCase):
    """With D1 a short window can hold 2 samples: their p95 is the larger one (it was the smaller); every other n
    keeps the existing rank, so POLL_STATS / VISION_STATS stay comparable with diag1."""

    def test_ranks(self):
        self.assertEqual(E.p95_rank(1), 0); self.assertEqual(E.p95_rank(2), 1)
        for n in (3, 4, 25, 150, 1024):
            self.assertEqual(E.p95_rank(n), int(0.95 * (n - 1)))
        self.assertEqual(E._ms_q([5.0, 1.0])["p95"], 5.0)


def stub(**kw):
    farm = SimpleNamespace(starting=False, _sp=None, loop=None)
    s = SimpleNamespace(farm=farm, rb8=None, sp_dry=None, _frames_wanted=set(), worker=None)
    s.__dict__.update(kw)
    return s


def loop(running):
    return SimpleNamespace(snapshot=lambda: SimpleNamespace(running=running))


class TestWhatKeepsTheFullRate(unittest.TestCase):
    def test_only_displays_means_idle(self):
        self.assertFalse(MainWindow._frames_busy(stub()))
        s = stub(); s.farm.loop = loop(False)                          # a stopped loop
        self.assertFalse(MainWindow._frames_busy(s))

    def test_each_consumer_keeps_it(self):
        cases = {
            "start in progress": lambda s: setattr(s.farm, "starting", True),
            "running loop": lambda s: setattr(s.farm, "loop", loop(True)),
            "Smart Patrol stop order not finished": lambda s: setattr(s.farm, "_sp", {"run": None}),
            "R-B8 display": lambda s: setattr(s, "rb8", SimpleNamespace(running=True)),
            "dry run": lambda s: setattr(s, "sp_dry", SimpleNamespace(running=True)),
            "calibration": lambda s: s._frames_wanted.add("calibration"),
        }
        for name, apply in cases.items():
            with self.subTest(name):
                s = stub(); apply(s)
                self.assertTrue(MainWindow._frames_busy(s))

    def test_frames_wanted_applies_at_once(self):
        w = mock.Mock(running=True)
        s = stub(worker=w)
        s._sync_rate = lambda: MainWindow._sync_rate(s); s._frames_busy = lambda: MainWindow._frames_busy(s)
        s._paced_run = lambda: MainWindow._paced_run(s)               # C1: the run rate (tests.test_run_pacing)
        MainWindow.frames_wanted(s, "monster wizard", True); w.set_idle.assert_called_with(False)
        MainWindow.frames_wanted(s, "monster wizard", False); w.set_idle.assert_called_with(True)


class TestFullRateNow(unittest.TestCase):
    def test_waits_for_one_frame_at_full_rate(self):
        old, new = SimpleNamespace(obs=SimpleNamespace(frame_id=7)), object()
        w = mock.Mock(running=True); w.latest.return_value = old; w.set_idle.return_value = True
        w.wait_newer.return_value = new
        self.assertIs(MainWindow.full_rate_now(stub(worker=w)), new)
        w.set_idle.assert_called_once_with(False); w.wait_newer.assert_called_once_with(7, FRESH_WAIT_S)

    def test_no_wait_when_already_full(self):
        w = mock.Mock(running=True); w.set_idle.return_value = False
        MainWindow.full_rate_now(stub(worker=w))
        w.wait_newer.assert_not_called()

    def test_a_timeout_falls_back_to_the_newest_frame(self):
        r = SimpleNamespace(obs=SimpleNamespace(frame_id=3))
        w = mock.Mock(running=True); w.latest.return_value = r; w.set_idle.return_value = True
        w.wait_newer.return_value = None
        with self.assertLogs("msbot.ui", "WARNING"):
            self.assertIs(MainWindow.full_rate_now(stub(worker=w)), r)

    def test_no_worker(self):
        self.assertIsNone(MainWindow.full_rate_now(stub()))
        self.assertIsNone(MainWindow.full_rate_now(stub(worker=mock.Mock(running=False))))

    def test_the_bound_stays_below_the_stall_log(self):
        from msbot.ui.main_window import STALL_LOG_S
        self.assertLess(FRESH_WAIT_S, STALL_LOG_S)


class TestStartFarmOrder(unittest.TestCase):
    def test_full_rate_first_then_the_unchanged_start_and_reset_after(self):
        from msbot.ui.farm_panel import FarmPanel
        order = []
        f = SimpleNamespace(starting=False)
        f.main = SimpleNamespace(full_rate_now=lambda: order.append(("full", f.starting)))
        f._start_farm = lambda: order.append(("start", f.starting))
        FarmPanel.start_farm(f)
        self.assertEqual(order, [("full", True), ("start", True)]); self.assertFalse(f.starting)
        f._start_farm = mock.Mock(side_effect=RuntimeError("x"))
        with self.assertRaises(RuntimeError):
            FarmPanel.start_farm(f)
        self.assertFalse(f.starting)

    def test_a_start_inside_a_start_keeps_the_full_rate(self):
        """Review m4: e.g. a queued React start run inside the first start's confirmation event loop."""
        from msbot.ui.farm_panel import FarmPanel
        seen = []
        f = SimpleNamespace(starting=0, main=SimpleNamespace(full_rate_now=lambda: None))

        def outer():
            f._start_farm = lambda: seen.append(("inner", f.starting))
            FarmPanel.start_farm(f)                                    # the inner start returns first
            seen.append(("outer after inner", f.starting))
        f._start_farm = outer
        FarmPanel.start_farm(f)
        self.assertEqual(seen, [("inner", 2), ("outer after inner", 1)])
        self.assertEqual(f.starting, 0)
        self.assertFalse(MainWindow._frames_busy(stub(farm=SimpleNamespace(starting=0, _sp=None, loop=None))))
        self.assertTrue(MainWindow._frames_busy(stub(farm=SimpleNamespace(starting=1, _sp=None, loop=None))))


from tests.test_f13_app_wiring import _Panel  # noqa: E402
from tests.test_ui import pump  # noqa: E402


class TestOnTheRealWindow(_Panel):
    """The real MainWindow and Smart Patrol start chain (fakes for every input-side object, as test_f13_app_wiring)."""

    def test_idle_without_a_run_full_rate_from_the_first_check_and_while_it_runs(self):
        self.make()
        w, f = self.w, self.w.farm
        self.assertTrue(pump(lambda: w.worker.idle(), 10))               # connected, no run: idle rate
        id0 = w.worker.latest().obs.frame_id
        seen = []
        check, confirm = f.start_check_map, f.confirm
        f.start_check_map = lambda: (seen.append(("check", w.worker.idle(), w.worker.latest().obs.frame_id)),
                                     check())[1]
        f.confirm = lambda title, text: (seen.append(("confirm", w.worker.idle(), f.starting)), confirm(title, text))[1]
        f.start_farm()
        self.assertEqual(seen[0][:2], ("check", False))
        self.assertGreater(seen[0][2], id0)                               # a frame grabbed at the full rate
        self.assertEqual(seen[1], ("confirm", False, True))
        self.assertTrue(self.runs and self.runs[-1].snapshot().running)
        self.assertFalse(f.starting)
        for _ in range(5):
            w.poll()
        self.assertFalse(w.worker.idle())                                 # the running run keeps it
        f.stop_farm("test")
        self.assertTrue(pump(lambda: w.worker.idle(), 10))               # stopped: idle again

    def test_a_refused_start_returns_to_idle(self):
        self.make()
        w, f = self.w, self.w.farm
        self.assertTrue(pump(lambda: w.worker.idle(), 10))
        f.watching.setChecked(False)                                      # refused: "I am watching" not ticked
        f.start_farm()
        self.assertIsNone(f.loop); self.assertFalse(f.starting)
        self.assertTrue(pump(lambda: w.worker.idle(), 10))


class TestReactCalibrationKeepsTheFullRate(unittest.TestCase):
    def test_open_and_close(self):
        from tests import synthetic as S
        from tests.test_calibration_commands import FakeController, make
        h, sc, c, ctx, log = make(S.profile(), frames=[S.scene()])
        c.frames_wanted = mock.Mock()
        h["calib.open"]({}); c.frames_wanted.assert_called_with("React calibration", True)
        h["calib.close"]({}); c.frames_wanted.assert_called_with("React calibration", False)
        self.assertIsInstance(c, FakeController)

    def test_own_names_never_clear_a_qt_dialogs_reason(self):
        """Review m6: the developer-only Qt dialogs use "calibration" / "monster wizard"; closing a React screen must not
        clear theirs (the worker would go idle while a dialog is still open)."""
        from msbot.ui.calibration_commands import REASON
        self.assertTrue(set(REASON.values()).isdisjoint({"calibration", "monster wizard"}))


if __name__ == "__main__":
    unittest.main()
