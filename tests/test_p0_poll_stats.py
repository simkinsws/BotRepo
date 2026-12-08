"""0.1.3 P0 "D-P0 diagnostics", item 6 (2026-12-07): the Qt main thread's MainWindow.poll cost, measurement only
(msbot/ui/main_window.py PollStats). OFFLINE: a fake clock, and the real MainWindow offscreen on synthetic frames (as
tests/test_ui.py); no game, no input. Nothing in poll reads the statistics."""
import logging
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from msbot.config import ConfigStore  # noqa: E402
from msbot.ui import main_window as MW  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_ui import Loop, pump  # noqa: E402

app = QApplication.instance() or QApplication([])


def tearDownModule():
    """Destroy every Qt window before Python shuts down (as tests/test_ui.py)."""
    import gc
    for w in app.topLevelWidgets():
        w.close(); w.deleteLater()
    app.processEvents(); gc.collect(); app.processEvents()


class FakePolls:
    """PollStats on a fake clock: every poll lasts drain 1 ms + refresh 2 ms; every other poll has a new frame and then
    set_image 4 ms; polls start 33 ms apart."""

    def __init__(self):
        self.now, self.i = 0.0, 0
        self.ps = MW.PollStats(every_s=5.0, clock=lambda: self.now)

    def run(self, seconds):
        end = self.now + seconds
        while self.now < end:
            start = self.now
            self.ps.begin()
            self.now += 0.001; self.ps.lap("drain_log")
            self.now += 0.002; self.ps.lap("farm.refresh")
            if self.i % 2 == 0:
                self.now += 0.004; self.ps.lap("set_image"); self.ps.end(frame=True)
            else:
                self.ps.end()
            self.now = start + 0.033; self.i += 1


class TestPollStats(unittest.TestCase):
    def test_one_line_per_period_with_each_parts_time(self):
        f = FakePolls()
        with self.assertLogs("msbot.ui", logging.INFO) as logs:
            f.run(4.9)
            self.assertIsNone(f.ps.last())                                          # no line before the period
            logging.getLogger("msbot.ui").info("marker")                            # assertLogs needs one record
            f.run(0.2)
            s = f.ps.last()
            self.assertIsNotNone(s)
            f.run(5.0)
        lines = [x for x in logs.output if "POLL_STATS" in x]
        self.assertEqual(len(lines), 2, logs.output)                                # 10.1 s: two windows
        self.assertGreaterEqual(s["seconds"], 5.0); self.assertLess(s["seconds"], 5.05)
        self.assertEqual(s["frames"], (s["polls"] + 1) // 2)
        self.assertAlmostEqual(s["polls_per_s"], 1 / 0.033, delta=0.3)
        p = s["parts"]
        self.assertEqual((p["drain_log"]["median"], p["farm.refresh"]["median"], p["set_image"]["median"]),
                         (1.0, 2.0, 4.0))
        self.assertEqual(p["set_image"]["n"], s["frames"]); self.assertEqual(p["total"]["n"], s["polls"])
        self.assertEqual(p["total"]["p95"], 7.0)
        self.assertEqual(p["frame total"]["n"], s["frames"])                        # frame polls only: 7 ms each
        self.assertEqual((p["frame total"]["median"], p["frame total"]["p95"]), (7.0, 7.0))
        busy = (3.0 * s["polls"] + 4.0 * s["frames"]) / 1000.0 / s["seconds"]
        self.assertAlmostEqual(s["busy_share"], busy, delta=0.001)
        self.assertIn("POLL_STATS last 5.0s", lines[0]); self.assertIn("set_image 4.00 / 4.00", lines[0])
        self.assertIn("frame total 7.00 / 7.00", lines[0])
        self.assertLess(lines[0].index("ms median / p95: total"), lines[0].index("frame total"))   # whole polls first
        self.assertLess(lines[0].index("frame total"), lines[0].index("drain_log"))

    def test_an_unfinished_poll_is_not_counted(self):
        f = FakePolls()
        f.ps.begin(); f.now += 0.5; f.ps.lap("drain_log")                         # a part raised: no end()
        f.run(5.2)
        s = f.ps.last()
        self.assertEqual(s["parts"]["total"]["n"], s["polls"])
        self.assertEqual(s["parts"]["total"]["p95"], 7.0)

    def test_cost_per_poll(self):
        """A3: begin + 9 laps + end per poll (the real perf_counter)."""
        ps = MW.PollStats(every_s=1e9)
        parts = ("drain_log", "farm.refresh", "worker.latest", "observe_map", "sync_rb8", "sync_sp_dry",
                 "update_overlay", "set_image", "fill_table")
        costs = []
        for _ in range(3000):
            a = time.perf_counter()
            ps.begin()
            for k in parts:
                ps.lap(k)
            ps.end(frame=True)
            costs.append((time.perf_counter() - a) * 1000.0)
        costs.sort()
        med = costs[len(costs) // 2]
        print(f"\nA3 POLL_STATS added work per poll: median {med * 1000:.1f} us, p95 "
              f"{costs[int(0.95 * len(costs))] * 1000:.1f} us")
        self.assertLess(med, 0.2)
        t = time.perf_counter(); ps._close(5.0); close_ms = (time.perf_counter() - t) * 1000.0   # every 5 s
        print(f"A3 POLL_STATS window close (every {MW.POLL_STATS_S:.0f} s, {MW.POLL_STATS_MAX} samples x 10 parts): "
              f"{close_ms:.2f} ms")


class TestMainWindowPoll(unittest.TestCase):
    """The real MainWindow (offscreen) on synthetic frames: its timer's polls log POLL_STATS with every part."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.store = ConfigStore(self.d)
        self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test"})
        self.w = MW.MainWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"), hp=55)))

    def tearDown(self):
        self.w.stop(); self.w.close(); self.w.deleteLater(); app.processEvents()

    def test_poll_stats_line_with_every_part(self):
        w = self.w
        self.assertIsNone(w.poll_stats())
        w._poll_stats.every_s = 0.5                                                 # the test's period
        with self.assertLogs("msbot.ui", logging.INFO) as logs:
            w.start()
            self.assertTrue(pump(lambda: (w.poll_stats() or {}).get("frames", 0) > 0, 15))
        s = w.poll_stats()
        self.assertTrue(any("POLL_STATS" in x for x in logs.output), logs.output)
        want = {"total", "frame total", "drain_log", "farm.refresh", "worker.latest", "observe_map", "sync_rb8",
                "sync_sp_dry", "update_overlay", "set_image", "fill_table"}
        self.assertTrue(want <= set(s["parts"]), s["parts"])
        for k, q in s["parts"].items():
            self.assertTrue(0.0 <= q["median"] <= q["p95"], (k, q))
        self.assertGreater(s["polls_per_s"], 0); self.assertLessEqual(s["frames"], s["polls"])
        self.assertEqual(s["parts"]["fill_table"]["n"], s["frames"])
        self.assertEqual(s["parts"]["frame total"]["n"], s["frames"])
        self.assertEqual(w.table.item(2, 1).text(), "OK")                           # poll did its usual work


if __name__ == "__main__":
    unittest.main()
