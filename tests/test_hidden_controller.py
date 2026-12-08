"""A4 (0.1.3-perf1, the review's B3): the React shell's controller (the legacy MainWindow, WA_DontShowOnScreen, never on
screen) no longer draws a preview picture for nobody:
- its vision worker has no draw (no draw_observation copy per frame), and poll skips view.set_image;
- everything else poll does is unchanged: the recognition table (the React Dashboard's advanced rows and Diagnostics
  page read it, so _fill_table stays), the map identity (_observe_map), R-B8 (_sync_rb8) and the game overlay
  (_update_overlay, drawn from the observation);
- a window that can be shown (development tools) keeps the preview exactly as before;
- the worker reads its draw ONCE per frame, so switching it off from the UI thread can never stop the worker;
- nothing but the never-shown preview consumes WorkerResult.annotated (a source scan).
Offscreen Qt, synthetic frames, no game window, no input."""
import ast
import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MSBOT_OS_INPUT_TEST", "0")

from PySide6.QtCore import Qt  # noqa: E402

import msbot.engine as E  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_farm_ui import _Base  # noqa: E402
from tests.test_p0_diagnostics import FakeEngine, FakeSource  # noqa: E402
from tests.test_ui import Loop, pump  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def tearDownModule():
    from tests.test_ui import tearDownModule as close_windows      # every Qt window closed before Python shuts down
    close_windows()


class TestHiddenController(_Base):
    def started(self, hidden, before_start=True):
        w = self.window(lambda: Loop(S.scene(char=(640, 400, "left"), hp=55)))
        if hidden and before_start:
            w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)     # as msbot.ui.shell.session.open_window
        calls = {k: 0 for k in ("observe_map", "sync_rb8", "update_overlay", "set_image")}
        for name, attr in (("observe_map", "_observe_map"), ("sync_rb8", "_sync_rb8"),
                           ("update_overlay", "_update_overlay")):
            real = getattr(w, attr)
            setattr(w, attr, lambda *a, _n=name, _f=real: (calls.__setitem__(_n, calls[_n] + 1), _f(*a))[1])
        set_image = w.view.set_image
        w.view.set_image = lambda img: (calls.__setitem__("set_image", calls["set_image"] + 1), set_image(img))[1]
        w.start(); self.addCleanup(w.stop)
        if hidden and not before_start:
            w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        return w, calls

    def table_filled(self, w):
        return w.table.item(2, 1) is not None and w.table.item(2, 1).text() == "OK"

    def test_hidden_no_draw_no_preview_everything_else_kept(self):
        w, calls = self.started(hidden=True)
        self.assertIsNone(w.worker.draw)
        self.assertTrue(pump(lambda: self.table_filled(w) and calls["update_overlay"] >= 3, 10))
        self.assertIsNone(w.worker.latest().annotated)                   # no copy drawn
        self.assertEqual(calls["set_image"], 0)
        self.assertGreaterEqual(calls["observe_map"], 3); self.assertGreaterEqual(calls["sync_rb8"], 3)
        self.assertIn("conf", w.table.item(2, 0).text())                 # the table the React screens read
        from msbot.ui.shell.facade import AppFacade
        adv = dict(AppFacade(w).view().advanced)
        self.assertIn("Recognition: Character", adv); self.assertIn("OK", adv["Recognition: Character"])

    def test_a_window_that_can_be_shown_is_unchanged(self):
        w, calls = self.started(hidden=False)
        self.assertIsNotNone(w.worker.draw)
        self.assertTrue(pump(lambda: self.table_filled(w) and calls["set_image"] >= 3, 10))
        self.assertIsNotNone(w.worker.latest().annotated)
        self.assertGreaterEqual(calls["update_overlay"], 3)

    def test_hidden_after_connect_switches_the_draw_off(self):
        w, calls = self.started(hidden=True, before_start=False)
        self.assertTrue(pump(lambda: w.worker.draw is None, 10))
        n = calls["set_image"]
        self.assertTrue(pump(lambda: w.worker.latest() is not None and w.worker.latest().annotated is None
                             and calls["update_overlay"] >= 3, 10))
        pump(lambda: False, 0.3)
        self.assertLessEqual(calls["set_image"], n + 1)                  # at most the poll that switched it


class TestWorkerReadsDrawOnce(unittest.TestCase):
    def test_switching_draw_off_mid_frame_never_stops_the_worker(self):
        """The UI thread may set worker.draw = None at any moment: the worker uses the value it read (before A4 it read
        the attribute twice, and a None between the two reads raised and stopped the worker)."""
        box = {}

        class Draw:
            def __bool__(self):
                box["w"].draw = None                                     # the switch, between the check and the call
                return True

            def __call__(self, img, o):
                return "drawn"
        w = box["w"] = E.VisionWorker(FakeSource(3), FakeEngine(), max_fps=0, draw=Draw())
        w.start(); w._thread.join(5.0)
        self.assertIsNone(w.error)
        self.assertEqual(w.latest().obs.frame_id, 4)                    # ran to the source's end


class TestAnnotatedConsumers(unittest.TestCase):
    def test_only_the_preview_reads_annotated(self):
        """WorkerResult.annotated is read only by MainWindow.poll's preview (the source tree, tools included)."""
        readers = []
        for base in ("msbot", "tools", "rb8"):
            for p in (ROOT / base).rglob("*.py"):
                tree = ast.parse(p.read_text(encoding="utf-8"))
                for n in ast.walk(tree):
                    if isinstance(n, ast.Attribute) and n.attr == "annotated":
                        readers.append(p.relative_to(ROOT).as_posix())
        self.assertEqual(set(readers), {"msbot/ui/main_window.py"}, readers)


if __name__ == "__main__":
    unittest.main()
