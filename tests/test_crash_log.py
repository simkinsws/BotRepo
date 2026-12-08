"""The application's crash log (msbot.diagnostics.enable_crash_log / crash_log_guard; user-approved 2026-12-08 after the
0.1.3-diag1 native crash): Python's built-in fault handler writes every thread's Python stack to logs/crash_python.log.

The FATAL path itself (an access violation) is CPython's own and is not exercised here: crashing a process would make
Windows write another crash dump, which can evict older dumps (WER LocalDumps keeps a fixed count). The same output
routine is exercised through faulthandler.dump_traceback on the enabled file."""
import faulthandler
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from msbot import diagnostics as DG


class _Restore(unittest.TestCase):
    def setUp(self):
        self._was = faulthandler.is_enabled()
        self._saved = dict(DG._crash)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "logs"

    def tearDown(self):
        faulthandler.disable()
        f = DG._crash["file"]
        if f is not None and f is not self._saved["file"]:
            f.close()
        DG._crash.clear(); DG._crash.update(self._saved)
        if self._was:
            faulthandler.enable()
        self.tmp.cleanup()


class TestEnable(_Restore):
    def test_enabled_with_a_header_and_every_thread_is_written(self):
        path = DG.enable_crash_log(self.dir)
        self.assertEqual(path, self.dir / DG.CRASH_LOG)
        self.assertTrue(faulthandler.is_enabled())
        stop = threading.Event()

        def parked_worker_for_the_crash_log_test():
            stop.wait(5)
        t = threading.Thread(target=parked_worker_for_the_crash_log_test, name="crash-log-test-worker", daemon=True)
        t.start()
        try:
            faulthandler.dump_traceback(file=DG._crash["file"], all_threads=True)   # the handler's own output routine
        finally:
            stop.set(); t.join(5)
        DG._crash["file"].flush()
        text = path.read_text(encoding="utf-8")
        self.assertRegex(text.splitlines()[0], r"^=== start \d{4}-\d\d-\d\d \d\d:\d\d:\d\d pid \d+ version \S+$")
        self.assertIn("parked_worker_for_the_crash_log_test", text)       # the other thread's stack
        self.assertIn("test_enabled_with_a_header_and_every_thread_is_written", text)   # the current thread's stack
        self.assertIn("Current thread 0x", text)
        self.assertGreaterEqual(text.lower().count("thread 0x"), 2)        # the current thread and the other one

    def test_a_large_file_is_rotated_at_start_up(self):
        self.dir.mkdir(parents=True)
        (self.dir / DG.CRASH_LOG).write_text("old crash\n" + "x" * 200, encoding="utf-8")
        DG.enable_crash_log(self.dir, max_bytes=100, header="=== new\n")
        self.assertTrue((self.dir / (DG.CRASH_LOG + ".1")).read_text(encoding="utf-8").startswith("old crash"))
        self.assertEqual((self.dir / DG.CRASH_LOG).read_text(encoding="utf-8"), "=== new\n")

    def test_a_small_file_is_appended_to(self):
        self.dir.mkdir(parents=True)
        (self.dir / DG.CRASH_LOG).write_text("earlier\n", encoding="utf-8")
        DG.enable_crash_log(self.dir, header="=== again\n")
        self.assertEqual((self.dir / DG.CRASH_LOG).read_text(encoding="utf-8"), "earlier\n=== again\n")
        self.assertFalse((self.dir / (DG.CRASH_LOG + ".1")).exists())

    def test_a_failure_never_blocks_the_start(self):
        with mock.patch("faulthandler.enable", side_effect=RuntimeError("no")):
            self.assertIsNone(DG.enable_crash_log(self.dir))


class TestGuard(_Restore):
    def test_switched_off_past_twice_the_limit(self):
        DG.enable_crash_log(self.dir, max_bytes=50, header="=== h\n")
        self.assertTrue(DG.crash_log_guard())
        DG._crash["file"].write("y" * 120); DG._crash["file"].flush()
        self.assertFalse(DG.crash_log_guard())
        self.assertFalse(faulthandler.is_enabled())

    def test_nothing_enabled_is_false(self):
        DG._crash.update(file=None)
        self.assertFalse(DG.crash_log_guard())


class TestWiring(unittest.TestCase):
    def test_the_customer_start_up_enables_it_after_logging(self):
        from msbot import modern_app as M
        order = []
        store = mock.Mock(root=Path("x"))
        with mock.patch("msbot.farm.release_guard.dispatch"), \
                mock.patch("msbot.release.data_root", return_value=Path("d")), \
                mock.patch("msbot.capture.enable_dpi_awareness"), \
                mock.patch("msbot.maplib.user_store", return_value=store), \
                mock.patch("msbot.diagnostics.setup_logging", side_effect=lambda d: order.append(("log", d))), \
                mock.patch("msbot.diagnostics.enable_crash_log", side_effect=lambda d: order.append(("crash", d))), \
                mock.patch("msbot.client.load"), mock.patch.dict("os.environ", {}, clear=False):
            self.assertIs(M._start_up([]), store)
        self.assertEqual(order, [("log", Path("x") / "logs"), ("crash", Path("x") / "logs")])

    def test_each_poll_stats_window_checks_the_bound(self):
        from msbot.ui.main_window import PollStats
        t = [0.0]
        ps = PollStats(every_s=1.0, clock=lambda: t[0], logger=mock.Mock())
        with mock.patch("msbot.diagnostics.crash_log_guard") as g:
            ps.begin(); t[0] = 1.5; ps.end()
        g.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
