"""Today's features, end to end THROUGH THE MODERN WINDOW (run_modern.cmd's window), on real recordings and
screenshots: Lie Detector stop + alerts, map guard, Change map, corrected positions from the map pack, the
follow-the-knocked-back-monster rule, the detection overlay switch, the hidden profile switch.
The phone push and the PC beep are mocks here: nothing is sent. Skipped without QFluentWidgets."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HAVE = importlib.util.find_spec("qfluentwidgets") is not None

import cv2                                                                    # noqa: E402
import numpy as np                                                            # noqa: E402

from msbot.config import PROJECT_DIR                                          # noqa: E402

LD_RUN = PROJECT_DIR / "data" / "farm_runs" / "farm_20261122-144942"
FOREST = PROJECT_DIR / "live_runs" / "setup_forest_of_wisdom" / "023.png"
PERION = PROJECT_DIR / "live_runs" / "20261121-204904" / "frames" / "000007.png"
OLD = PROJECT_DIR / "data"
DATA = all(p.exists() for p in (LD_RUN, FOREST, PERION, OLD / "profiles" / "forest_of_wisdom"))

if HAVE:
    from PySide6.QtWidgets import QApplication, QDialog

    from msbot import maplib
    from msbot.config import ConfigStore
    from tests.test_game_overlay import FakeU32
    from tests.test_ui import Loop, pump

    app = QApplication.instance() or QApplication([])
    from msbot.ui.modern import theme
    theme.apply(app)
    from msbot.ui.game_overlay import GameOverlay
    from msbot.ui.modern.window import ModernWindow


def screen(run, d, minimap=None):
    """A recorded crop placed where it was on the 1366x768 game screen (+ the map's minimap window, which the
    recorder does not keep, so the map guard sees the map as in the game)."""
    crop = cv2.imread(str(run / "frames" / d["frame"]))
    img = np.zeros((768, 1366, 3), np.uint8)
    if minimap is not None:
        img[0:200, 0:300] = minimap
    x, y = d["origin"]; h, w = crop.shape[:2]
    img[y:y + h, x:x + w] = crop[:768 - y, :1366 - x]
    return img


@unittest.skipUnless(HAVE and DATA, "needs QFluentWidgets (.venv-ui) and the recordings")
class TestTodayThroughTheModernWindow(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.pack = [p for p in maplib.load_packs() if p.id == "forest_of_wisdom"][0]
        maplib.build_profile(self.store, self.pack, old_store=ConfigStore(OLD))      # as the map launcher does
        self.store.save_app({"window_title": "MapleStory", "active_profile": "forest_of_wisdom", "overlay": False,
                             "ntfy_topic": "msbot-abcdef123456"})
        self.forest, self.perion = cv2.imread(str(FOREST)), cv2.imread(str(PERION))

    def window(self, image):
        self.src = Loop(image)
        w = ModernWindow(self.store, source_factory=lambda: self.src)
        f = w.classic.farm
        f.alarm = mock.Mock(); f.push = mock.Mock(); f.warn = mock.Mock()
        self.t = [1000.0]; f.clock = lambda: self.t[0]
        w.set_map(f"Map: {self.pack.name} ({self.pack.region})", lambda: None)
        w.resize(1200, 820); w.show(); app.processEvents()
        self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        return w

    def start_practice(self, w):
        w.dashboard.mode.setCurrentIndex(0); w.dashboard.start_btn.click()
        self.assertTrue(pump(lambda: w.classic.farm.loop is not None and w.classic.farm.loop.snapshot().running, 10))

    # ------------------------------------------------------------------ Lie Detector
    def test_lie_detector_recording_stops_alerts_and_the_dashboard_says_so(self):
        trace = [json.loads(x) for x in open(LD_RUN / "trace.jsonl")]
        first = next(d for d in trace if d.get("player"))
        mm = self.forest[0:200, 0:300]                                        # the Forest minimap window
        w = self.window(screen(LD_RUN, first, mm)); self.start_practice(w)
        f = w.classic.farm
        for d in trace:                                                       # the recorded frames, in order
            if not d.get("player"):
                continue
            self.src.image = screen(LD_RUN, d, mm)
            pump(lambda: False, 0.12); self.t[0] += 0.6
            if not f.loop.snapshot().running:
                break
        s = f.loop.snapshot()
        self.assertFalse(s.running); self.assertIn("LIE DETECTOR", s.stopped_reason)
        f.alarm.assert_called_once(); self.assertEqual(f.push.call_args[0][0], "msbot-abcdef123456")
        v = w.dashboard.refresh()
        self.assertEqual((v.headline, v.tone), ("Stopped", "bad")); self.assertIn("Lie Detector", v.detail)

    # ------------------------------------------------------------------ map guard
    def test_map_guard_refuses_start_on_the_wrong_map(self):
        w = self.window(self.perion)
        w.dashboard.mode.setCurrentIndex(0); w.dashboard.start_btn.click()
        pump(lambda: w.classic.farm.warn.called, 10)
        self.assertIn("Perion Street Corner", w.classic.farm.warn.call_args[0][0])
        self.assertTrue(w.classic.farm.loop is None or not w.classic.farm.loop.snapshot().running)
        v = w.dashboard.refresh()
        self.assertEqual({t.key: t.value for t in v.tiles}["map"], "Wrong map")

    def test_map_guard_stops_when_the_game_changes_map(self):
        w = self.window(self.forest); self.start_practice(w)
        self.src.image = self.perion
        self.assertTrue(pump(lambda: np.array_equal(w.classic.worker.latest().image, self.perion), 5))
        self.t[0] += 2.5; w.classic.farm.check_map()
        s = w.classic.farm.loop.snapshot()
        self.assertFalse(s.running); self.assertIn("WRONG MAP", s.stopped_reason)
        self.assertEqual(w.dashboard.refresh().detail, "Wrong map - use Change map")

    def test_change_map_flow_with_the_modern_window(self):
        from msbot.maps_app import MapSession
        test = self

        class Chooser:
            def __init__(self):
                self.pack = test.pack

            def exec(self):
                return QDialog.DialogCode.Accepted

            def deleteLater(self):
                pass

        class S(MapSession):
            def open_window(self, pack):
                self.pack = pack
                w = ModernWindow(self.store, source_factory=lambda: Loop(test.forest))
                w.set_map(f"Map: {pack.name}", self.change_map); self.window = w; w.show()
        s = S(self.store, maplib.load_packs(), ask_save=lambda t: "discard"); s.make_chooser = Chooser
        s.choose(); w1 = s.window
        self.addCleanup(lambda: s.window is not None and s.window.deleteLater())
        self.assertTrue(w1.pages["monsters"].setup.isHidden())                   # no unchecked profile switch
        w1.dashboard.change_map_btn.click(); app.processEvents()
        self.assertIsNot(s.window, w1); self.assertIsNotNone(s.window)

    # ------------------------------------------------------------------ positions, follow rule, overlay
    def test_map_pack_positions_are_used(self):
        w = self.window(self.forest)
        offs = {m.name: m.x_offset for m in w.classic.profile.monsters}
        self.assertEqual((offs["slime"], offs["slime_open"]), (14, 12))       # pack v2, not the old 0

    def test_follow_rule_is_in_the_planner_the_modern_window_uses(self):
        w = self.window(self.forest)
        self.assertEqual(w.classic.farm.cfg.follow_px, 40)
        from msbot.farm.planner import Planner
        self.assertTrue(hasattr(Planner, "_follow"))

    def test_detection_overlay_switch(self):
        w = self.window(self.forest)
        w.classic.overlay_factory = lambda: GameOverlay(win32=FakeU32(True))
        w.dashboard.markers.setChecked(True); app.processEvents()             # the user's toggle
        self.assertIsNotNone(w.classic.game_overlay); self.assertTrue(w.classic.game_overlay.capture_hidden)


if __name__ == "__main__":
    unittest.main()
