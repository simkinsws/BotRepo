"""Cosmic lab launcher (MSBOT_LAB=1): lab minimap titles, isolated data folder, and the read-only rule - a map that
the lab cannot confirm allows Dry run only (warning), Movement / attacks stay refused / stopped as before."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                                  # noqa: E402

from msbot import maplib                                                     # noqa: E402
from msbot.config import PROJECT_DIR, ConfigStore                           # noqa: E402
from tests import synthetic as S                                             # noqa: E402
from tests.test_ui import Loop, pump                                        # noqa: E402

app = QApplication.instance() or QApplication([])
LAB = {"MSBOT_LAB": "1"}


class TestLabTitles(unittest.TestCase):
    def test_normal_launch_keeps_the_classic_titles(self):
        with mock.patch.dict(os.environ, {"MSBOT_LAB": ""}):
            self.assertFalse(maplib.lab_mode())
            p = {x.id: x for x in maplib.load_packs()}
            self.assertTrue(all(x.title is not None for x in p.values()))
            self.assertEqual(maplib.user_data_dir().name, "data_maps")

    def test_lab_uses_only_lab_titles_and_its_own_data_folder(self):
        with mock.patch.dict(os.environ, LAB):
            p = {x.id: x for x in maplib.load_packs()}
            lab = cv2.imread(str(PROJECT_DIR / "lab_titles" / "perion_street_corner.png"))
            self.assertTrue((p["perion_street_corner"].title == lab).all())
            for pid, x in p.items():
                self.assertEqual(x.title is not None, (PROJECT_DIR / "lab_titles" / f"{pid}.png").exists(), pid)
            self.assertEqual(maplib.user_data_dir().name, "data_lab")
            self.assertTrue(str(maplib.user_store().root).endswith("data_lab"))


class TestLabReadOnly(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, LAB); patch.start(); self.addCleanup(patch.stop)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.store.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        pack = [p for p in maplib.load_packs() if p.id == "forest_of_wisdom"][0]       # no lab title
        self.assertIsNone(pack.title)
        maplib.build_profile(self.store, pack)
        self.store.save_app({"window_title": "MapleStory", "active_profile": "forest_of_wisdom", "overlay": False})

    def window(self):
        from msbot.ui.main_window import MainWindow
        w = MainWindow(self.store, source_factory=lambda: Loop(S.scene()))
        w.farm.warn = self.warned = mock.Mock(); w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        self.t = [1000.0]; w.farm.clock = lambda: self.t[0]
        self.addCleanup(lambda: (w.farm.loop and w.farm.loop.stop("test"), w.close(), w.deleteLater(),
                                 app.processEvents()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        return w

    def test_unconfirmed_map_dry_run_only_warns_and_keeps_running(self):
        w = self.window()
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("dry_run")); w.farm.start_farm()
        self.warned.assert_not_called()
        s = w.farm.loop.snapshot()
        self.assertTrue(s.running); self.assertEqual(s.mode, "dry_run")
        self.assertIsNone(w.farm.loop.engine)                      # no input engine at all: nothing can be sent
        self.assertIn("Practice only", w.farm._note)
        self.t[0] += 10; self.assertEqual(w.farm.check_map(), "unseen"); self.t[0] += 10; w.farm.check_map()
        self.assertTrue(w.farm.loop.snapshot().running); w.farm.alarm.assert_not_called()

    def test_unconfirmed_map_refuses_movement(self):
        w = self.window()
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("movement_only")); w.farm.start_farm()
        self.assertIn("cannot confirm the map", self.warned.call_args[0][0])
        self.assertIsNone(w.farm.loop)

    def test_the_running_loops_mode_decides_not_the_combo_box(self):
        w = self.window()
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("dry_run"))
        w.farm.loop = mock.Mock(); w.farm.loop.snapshot.return_value = mock.Mock(running=True, mode="attack")
        self.assertFalse(w.farm._lab_read_only())
        w.farm.loop = None


if __name__ == "__main__":
    unittest.main()
