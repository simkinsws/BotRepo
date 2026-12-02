"""UI tests (offscreen Qt): the real MainWindow and CalibrationDialog driven programmatically."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from msbot.config import ConfigStore, Profile, character_key, monster_key  # noqa: E402
from msbot.observation import Status  # noqa: E402
from msbot.ui.calibration import CalibrationDialog  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_foundation import Src  # noqa: E402

app = QApplication.instance() or QApplication([])


def tearDownModule():
    """Destroy every Qt window before Python shuts down (otherwise PySide may crash in interpreter teardown)."""
    import gc
    for w in app.topLevelWidgets():
        w.close(); w.deleteLater()
    app.processEvents(); gc.collect(); app.processEvents()


def pump(cond, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.01)
        if cond():
            return True
    return False


class Loop(Src):
    def __init__(self, image):
        super().__init__([]); self.image = image

    def grab(self):
        self.images = [self.image]
        return super().grab()


class TestMainWindow(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.store = ConfigStore(self.d)
        self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test"})
        self.char = (640, 400, "left")
        self.w = MainWindow(self.store, source_factory=lambda: Loop(S.scene(char=self.char, hp=55)))

    def tearDown(self):
        self.w.close(); self.w.deleteLater(); app.processEvents()

    def test_live_preview_status_table_and_clean_stop(self):
        w = self.w
        self.assertEqual(w.profile.name, "test")
        w.start()
        self.assertTrue(pump(lambda: w.table.item(5, 1) is not None and w.table.item(5, 1).text() == "OK"))
        self.assertEqual(w.table.item(2, 1).text(), "OK")                    # character
        self.assertIn("conf", w.table.item(2, 0).text())
        self.assertAlmostEqual(float(w.table.item(6, 0).text().rstrip("%")), 55, delta=1.5)   # HP
        self.assertIn("in minimap", w.table.item(5, 0).text())
        seen = w._shown_id
        self.assertTrue(pump(lambda: w._shown_id != seen))                    # keeps updating
        w.stop(); self.assertFalse(w.worker.running)

    def test_calibration_builds_a_working_profile_from_scratch_and_persists_it(self):
        w = self.w
        self.store.save_profile(Profile(name="fresh")); w._load_profile_list("fresh")
        frame = S.scene(char=self.char, monsters=(("snail", 900, 430, "left"),), hp=70, mp=40)
        dlg = CalibrationDialog(w.profile, frame)
        warn = mock.patch.object(QMessageBox, "warning"); warn.start(); self.addCleanup(warn.stop)

        def do(target, sel=None, point=None):
            dlg.target.setCurrentIndex(dlg.target.findData(target))
            if sel:
                dlg._on_rect(*sel)
            if point:
                dlg._on_point(*point)
            dlg.apply()

        hx, hy = self.char[0] + S.HEAD[0], self.char[1] + S.HEAD[1]
        do("char_left", sel=(hx, hy, hx + 15, hy + 15))
        dlg.target.setCurrentIndex(dlg.target.findData("char_left")); dlg.mirror_left()
        do("char_feet", point=(hx + 7, self.char[1] + S.CHAR.shape[0]))
        self.assertEqual(dlg.profile.character.feet_offset, S.CHAR_FEET)
        dlg.add_monster("snail")
        mx, my = 900 + S.MON_PART[0], 430 + S.MON_PART[1]
        do("mon_left", sel=(mx, my, mx + 10, my + 10))
        do("mon_feet", point=(mx + 5, 430 + S.MONSTERS["snail"].shape[0]))
        do("hp", sel=S.HP_RECT); do("mp", sel=S.MP_RECT)
        do("marker", point=(S.MAP_RECT[0] + 60, S.MAP_RECT[1] + 90))
        dlg.test()
        txt = dlg.result.toPlainText()
        self.assertIn("Character: OK", txt); self.assertIn("snail left", txt)
        self.assertIn("Marker: OK", txt); self.assertRegex(txt, r"HP: OK (69|70)\.")
        p = dlg.result_profile()
        self.assertIsNotNone(p.template(character_key("right"))); self.assertIsNotNone(p.template(monster_key("snail", "left")))
        self.assertEqual(p.monsters[0].feet_offset, S.MON_FEET["snail"])
        self.store.save_profile(p)
        q, err = self.store.load_profile("fresh")
        self.assertIsNone(err); self.assertEqual(q.vitals.hp_rect, S.HP_RECT)
        warn.stop()

    def test_calibration_refuses_bad_input(self):
        dlg = CalibrationDialog(Profile(name="x"), S.scene())
        with mock.patch.object(QMessageBox, "warning") as warn:
            dlg.target.setCurrentIndex(dlg.target.findData("char_feet")); dlg._on_point(10, 10); dlg.apply()
            self.assertIn("must be recognised", warn.call_args[0][2])
            dlg.target.setCurrentIndex(dlg.target.findData("mon_left")); dlg._on_rect(10, 10, 20, 20); dlg.apply()
            self.assertIn("Add a monster", warn.call_args[0][2])
            dlg.target.setCurrentIndex(dlg.target.findData("char_left")); dlg._on_rect(10, 10, 200, 200); dlg.apply()
            self.assertIn("between 4x4 and 80x80", warn.call_args[0][2])
            dlg.target.setCurrentIndex(dlg.target.findData("marker")); dlg._on_point(700, 760); dlg.apply()
        self.assertEqual(dlg.profile.templates, {})

    def test_diagnostics_snapshot(self):
        w = self.w; w.start()
        self.assertTrue(pump(lambda: w.table.item(5, 1) is not None and w.table.item(5, 1).text() == "OK"))
        with mock.patch.object(QMessageBox, "information") as info:
            checks = w.diagnostics()                                         # development / lab: unchanged
        self.assertTrue(all(p in (True, None) for _, p, _ in checks), checks)
        self.assertIn("PASS", info.call_args[0][2]); self.assertIn("Snapshot saved to", info.call_args[0][2])
        self.assertEqual(len(list((self.d / "diagnostics").glob("*/frame.png"))), 1)
        w.settings_model.set("diagnostic_recording", False)                  # as a release build without consent
        with mock.patch.object(QMessageBox, "information") as info:
            again = w.diagnostics()
        self.assertEqual(len(again), len(checks))                            # the checks still run and are shown ...
        self.assertIn("PASS", info.call_args[0][2]); self.assertIn("No snapshot was saved", info.call_args[0][2])
        self.assertEqual(len(list((self.d / "diagnostics").glob("*/frame.png"))), 1)   # ... nothing more on disk

    def test_missing_window_is_reported_not_crashing(self):
        from msbot.capture import WindowSource
        from tests.test_foundation import FakeApi
        api = FakeApi(); api.windows = []
        w = MainWindow(self.store, source_factory=lambda: WindowSource("MapleStory", api=api))
        self.addCleanup(w.close)
        w.start()
        self.assertTrue(pump(lambda: w.table.item(0, 1) is not None))
        self.assertEqual(w.table.item(0, 1).text(), "WINDOW_NOT_FOUND")
        self.assertEqual(w.table.item(2, 1).text(), Status.SKIPPED.value)
        self.assertIsNone(w.worker.latest().obs.player)


if __name__ == "__main__":
    unittest.main()
