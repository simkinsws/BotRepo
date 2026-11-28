"""Safety isolation (Option A): the UI-side safety checks (Lie Detector, map guard) must have run within
SAFETY_STALE_S, otherwise an input mode LATCHES a stop with every key released (fail closed); only a new Start
resumes. Simulated stalls and fake inputs only - no real keyboard, no game."""
import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.farm.loop import SAFETY_STALE_S  # noqa: E402
from tests.test_farm_input import at, ev, loop, mon  # noqa: E402


class LoopLatch(unittest.TestCase):
    def setup(self, age, mode="movement_only"):
        fl, kb, es, clk, notes = loop(mode)
        fl.safety_age = age
        return fl, kb, es, clk, notes

    def walk(self, fl, clk, n=2):
        for i in range(n):
            fl.tick(at(clk, dict(monsters=[mon(900 - 40 * i)], marker=(100.0 + i, 60.0))))

    def test_fresh_checks_change_nothing(self):
        fl, kb, *_ , clk, _ = self.setup(lambda: 0.05)
        self.walk(fl, clk)
        self.assertEqual(ev(kb), [("down", "right")]); self.assertTrue(fl.status.running)

    def test_stale_checks_latch_and_release_every_key(self):
        a = [0.05]
        fl, kb, *_ , clk, notes = self.setup(lambda: a[0])
        self.walk(fl, clk); self.assertEqual(fl.engine.held, {"right"})
        a[0] = SAFETY_STALE_S + 0.01                                         # the UI stopped running the checks
        fl.tick(at(clk, dict(monsters=[mon(800)], marker=(103.0, 60.0))))
        self.assertFalse(fl.status.running); self.assertEqual(fl.engine.held, set())
        self.assertIn("SAFETY CHECKS DELAYED", fl.status.stopped_reason); self.assertIn("latched", fl.status.stopped_reason)
        self.assertEqual(ev(kb)[-1], ("up", "right")); self.assertTrue(notes)
        a[0] = 0.01; n = len(kb.events)                                      # checks recover: NO automatic resume
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(104.0, 60.0))))
        self.assertFalse(fl.status.running); self.assertEqual(len(kb.events), n)

    def test_never_ran_or_failing_provider_fails_closed(self):
        def boom():
            raise RuntimeError("provider broken")
        for age in (lambda: None, boom):
            fl, kb, *_ , clk, _ = self.setup(age)
            self.walk(fl, clk, 1)
            self.assertFalse(fl.status.running); self.assertEqual(kb.events, [])  # nothing was ever pressed
            self.assertIn("SAFETY CHECKS DELAYED", fl.status.stopped_reason)

    def test_dry_run_unchanged_and_emergency_stop_first(self):
        fl, kb, *_ , clk, _ = self.setup(lambda: 99.0, mode="dry_run")
        fl.engine = None                                                     # as in the app: no input engine in Practice
        self.walk(fl, clk); self.assertTrue(fl.status.running)
        fl, kb, es, clk, _ = self.setup(lambda: 99.0)
        es.trigger("UI button")
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        self.assertIn("emergency stop", fl.status.stopped_reason)            # the existing latch keeps priority


from tests.test_farm_ui import _Base, pump  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402


class PanelStall(_Base):
    def test_simulated_ui_stall_latches_and_start_needs_the_confirmation_again(self):
        """Real MainWindow + FarmPanel + farm-loop thread with a fake keyboard; the UI thread is blocked for 1.2 s
        (as the measured stall). The loop latches within the limit, releases every key, and only a new Start (with
        the movement confirmation) runs again."""
        from PySide6.QtCore import QTimer
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        f = w.farm
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        f.mode.setCurrentIndex(1); f.watching.setChecked(True)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            f.start_farm(); self.assertTrue(f.loop.snapshot().running)
            pump(lambda: False, 0.5)                                         # running, checks fresh
            self.assertTrue(f.loop.snapshot().running)
            t0 = time.monotonic()
            QTimer.singleShot(0, lambda: time.sleep(1.2))                    # the UI thread stalls (no poll / checks)
            pump(lambda: not f.loop.snapshot().running, 5)
            latched_after = time.monotonic() - t0
            s = f.loop.snapshot()
            self.assertFalse(s.running); self.assertIn("SAFETY CHECKS DELAYED", s.stopped_reason)
            self.assertLess(latched_after, 3.0)
            pump(lambda: False, 1.0)                                         # checks fresh again: stays stopped
            self.assertFalse(f.loop.snapshot().running)
            calls = f.confirm.call_count
            f.start_farm()                                                   # explicit Start: gates + confirmation
            self.assertEqual(f.confirm.call_count, calls + 1); self.assertTrue(f.loop.snapshot().running)
            self.assertGreaterEqual(kb.call_count, 1)
            w.stop()


if __name__ == "__main__":
    unittest.main()
