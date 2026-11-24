"""Map guard (map-library profiles): the bot refuses to start / stops when the game shows another map than the
profile belongs to, or when the chosen map's minimap title stays invisible. Classic profiles are not affected.
Real 1366x768 screenshots: Forest of Wisdom and Perion Street Corner."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                                  # noqa: E402

from msbot import maplib                                                     # noqa: E402
from msbot.config import PROJECT_DIR, ConfigStore                           # noqa: E402
from tests.test_ui import Loop, pump                                        # noqa: E402

app = QApplication.instance() or QApplication([])
FOREST = PROJECT_DIR / "live_runs" / "setup_forest_of_wisdom" / "023.png"
PERION = PROJECT_DIR / "live_runs" / "20261121-204904" / "frames" / "000007.png"   # alive, HP > 30 %
OLD = PROJECT_DIR / "data"
HAVE = FOREST.exists() and PERION.exists() and (OLD / "profiles" / "forest_of_wisdom").exists()


@unittest.skipUnless(HAVE, "screenshots / profiles missing")
class TestMapGuard(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        pack = [p for p in maplib.load_packs() if p.id == "forest_of_wisdom"][0]
        maplib.build_profile(self.store, pack, old_store=ConfigStore(OLD))
        self.store.save_app({"window_title": "MapleStory", "active_profile": "forest_of_wisdom", "overlay": False})
        self.forest, self.perion = cv2.imread(str(FOREST)), cv2.imread(str(PERION))
        covered = self.forest.copy(); covered[0:200, 0:300] = (120, 160, 190)   # minimap closed / covered
        self.covered = covered

    def window(self, image, store=None):
        from msbot.ui.main_window import MainWindow
        self.src = Loop(image)
        w = MainWindow(store or self.store, source_factory=lambda: self.src)
        w.farm.warn = self.warned = mock.Mock(); w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        w.farm.alert_topic.setText("msbot-abcdef123456")
        self.t = [1000.0]; w.farm.clock = lambda: self.t[0]
        self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        return w

    def start(self, w):
        w.farm.mode.setCurrentIndex(0); w.farm.start_farm()

    def test_right_map_starts_and_keeps_running(self):
        w = self.window(self.forest)
        self.assertEqual(w.farm.expected_map().id, "forest_of_wisdom")
        self.start(w); self.warned.assert_not_called()
        self.assertTrue(w.farm.loop.snapshot().running)
        self.t[0] += 2.5; self.assertEqual(w.farm.check_map(), "ok")
        self.assertTrue(w.farm.loop.snapshot().running); w.farm.alarm.assert_not_called()

    def test_wrong_map_is_refused_at_start(self):
        w = self.window(self.perion)
        self.start(w)
        self.assertIn("Perion Street Corner", self.warned.call_args[0][0])
        self.assertIsNone(w.farm.loop)                                       # never started

    def test_map_change_while_farming_stops_and_alerts(self):
        w = self.window(self.forest); self.start(w)
        self.src.image = self.perion                                         # e.g. walked through a portal
        self.assertTrue(pump(lambda: np.array_equal(w.worker.latest().image, self.perion), 5))
        self.t[0] += 2.5; self.assertEqual(w.farm.check_map(), "wrong")
        s = w.farm.loop.snapshot()
        self.assertFalse(s.running); self.assertIn("WRONG MAP", s.stopped_reason)
        self.assertIn("Perion Street Corner", s.stopped_reason)
        w.farm.alarm.assert_called_once()
        self.assertEqual(w.farm.push.call_args[0][0], "msbot-abcdef123456")

    def test_minimap_hidden_too_long_stops(self):
        w = self.window(self.forest); self.start(w)
        self.src.image = self.covered
        self.assertTrue(pump(lambda: np.array_equal(w.worker.latest().image, self.covered), 5))
        self.t[0] += 2.5; self.assertEqual(w.farm.check_map(), "unseen")
        self.assertTrue(w.farm.loop.snapshot().running)                      # a short cover is tolerated
        self.t[0] += 3.0; w.farm.check_map()
        self.assertTrue(w.farm.loop.snapshot().running)
        self.t[0] += 3.5; w.farm.check_map()                                 # > 6 s unseen
        s = w.farm.loop.snapshot()
        self.assertFalse(s.running); self.assertIn("MAP NOT CONFIRMED", s.stopped_reason)

    def test_classic_profiles_are_not_affected(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        classic = ConfigStore(d)
        prof, _ = ConfigStore(OLD).load_profile("forest_of_wisdom"); classic.save_profile(prof)
        classic.save_app({"window_title": "MapleStory", "active_profile": "forest_of_wisdom", "overlay": False})
        w = self.window(self.perion, store=classic)
        self.assertIsNone(w.farm.expected_map())
        self.start(w); self.warned.assert_not_called()                       # exactly as before: no map check
        self.assertEqual(w.farm.check_map(), None)


@unittest.skipUnless(HAVE, "screenshots / profiles missing")
class TestNoProfileSwitchInMapLauncher(unittest.TestCase):
    def test_profile_dropdown_and_new_are_hidden(self):
        from PySide6.QtWidgets import QPushButton
        from msbot.maps_app import MapSession
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        store = ConfigStore(d)
        pack = [p for p in maplib.load_packs() if p.id == "forest_of_wisdom"][0]
        maplib.build_profile(store, pack, old_store=ConfigStore(OLD))
        store.save_app({"window_title": "MapleStory", "active_profile": "forest_of_wisdom", "overlay": False})
        s = MapSession(store, maplib.load_packs())
        s.open_window(pack); w = s.window
        self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        self.assertTrue(w.profile_box.isHidden())
        news = [b for b in w.centralWidget().findChildren(QPushButton) if b.text() == "New..."]
        self.assertTrue(news and all(b.isHidden() for b in news))
        self.assertFalse(w.change_map_btn.isHidden())
        self.assertTrue(json.loads((store.profiles_dir / "forest_of_wisdom" / "map_pack.json").read_text())["pack"])


if __name__ == "__main__":
    unittest.main()
