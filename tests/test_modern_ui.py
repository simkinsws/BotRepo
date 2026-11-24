"""Modern UI prototype (Dashboard): REAL mouse clicks / typing on the new widgets must reach the same classic
controller logic (capture start/stop, profile switch, markers, dialogs, farm status) - nothing is reimplemented.
Skipped when QFluentWidgets is not installed (the normal .venv)."""
import importlib.util
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HAVE = importlib.util.find_spec("qfluentwidgets") is not None

if HAVE:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QBoxLayout

    from msbot.config import ConfigStore
    from tests import synthetic as S
    from tests.test_game_overlay import FakeU32
    from tests.test_ui import Loop, pump

    app = QApplication.instance() or QApplication([])
    from msbot.ui.modern import theme
    theme.apply(app)
    from msbot.ui.game_overlay import GameOverlay
    from msbot.ui.modern.window import ModernWindow


def click(w):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton)
    app.processEvents()


@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestDashboard(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.store.save_profile(S.profile()); self.store.save_profile(replace(S.profile(), name="second"))
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
        self.c = self.w.classic; self.d = self.w.dashboard
        self.w.resize(1300, 800); self.w.show(); app.processEvents()
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))

    def test_start_and_stop_clicks_drive_the_real_capture(self):
        click(self.d.start_btn)
        self.assertTrue(pump(lambda: self.c.worker is not None and self.c.worker.latest() is not None, 10))
        self.assertTrue(self.c.worker.running)
        self.assertTrue(pump(lambda: (self.d.refresh(), self.d.stop_btn.isEnabled())[1], 3))
        self.assertFalse(self.d.start_btn.isEnabled())
        self.assertTrue(pump(lambda: (self.d.refresh(), "capture OK" in self.d.status.text())[1], 5), self.d.status.text())
        click(self.d.stop_btn)
        self.assertFalse(self.c.worker.running)
        self.d.refresh(); self.assertTrue(self.d.start_btn.isEnabled())

    def test_typing_the_title_and_source_reach_the_controller(self):
        self.d.title_edit.clear()
        QTest.keyClicks(self.d.title_edit, "MapleStory Classic"); app.processEvents()
        self.assertEqual(self.c.title_edit.text(), "MapleStory Classic")
        self.c.file_path = "x.png"; self.d.source.setCurrentIndex(1)
        self.assertEqual(self.c.source_box.currentIndex(), 1)

    def test_profile_switch(self):
        self.d.refresh()
        self.assertEqual([self.d.profile.itemText(i) for i in range(self.d.profile.count())], ["second", "test"])
        self.d.profile.setCurrentText("second"); app.processEvents()
        self.assertEqual(self.c.profile.name, "second")
        self.d.refresh(); self.assertEqual(self.d.profile.currentText(), "second")

    def test_buttons_call_the_same_classic_methods(self):
        for btn, meth in ((self.d.new_btn, "new_profile"), (self.d.save_btn, "save_profile"),
                          (self.d.calib_btn, "calibrate"), (self.d.wizard_btn, "monster_wizard"),
                          (self.d.diag_btn, "diagnostics")):
            with mock.patch.object(type(self.c), meth) as m:
                d = ModernWindow(self.store, classic=self.c).dashboard          # fresh wiring to the patched method
                click(d.__dict__[next(k for k, v in self.d.__dict__.items() if v is btn)])
                m.assert_called_once()

    def test_markers_switch_uses_the_classic_overlay_toggle(self):
        self.c.overlay_factory = lambda: GameOverlay(win32=FakeU32(True))
        click(self.d.markers)
        self.assertTrue(self.c.overlay_chk.isChecked()); self.assertIsNotNone(self.c.game_overlay)
        click(self.d.markers)
        self.assertFalse(self.c.overlay_chk.isChecked()); self.assertIsNone(self.c.game_overlay)
        self.c.overlay_factory = lambda: GameOverlay(win32=FakeU32(False))     # Windows refuses the protection
        with mock.patch("msbot.ui.main_window.QMessageBox"):
            click(self.d.markers)
        self.assertFalse(self.d.markers.isChecked())                           # switch follows the refusal

    def test_farm_status_is_mirrored(self):
        click(self.d.start_btn)
        pump(lambda: self.c.worker.latest() is not None, 10)
        self.c.farm.mode.setCurrentIndex(0); self.c.farm.start_farm()
        self.assertTrue(pump(lambda: (self.d.refresh(), "dry_run" in self.d.farm_rows["State"].value.text())[1], 10))
        self.assertEqual(self.d.farm_rows["Reason / pause"].value.text(), self.c.farm.labels["Reason / pause"].text())

    def test_compact_and_full_layout(self):
        self.w.resize(1000, 800); app.processEvents()                      # dragging narrower: the sidebar
        pump(lambda: self.w.nav.width() < 100, 2)                              # closes to icons first
        self.w.resize(550, 900); app.processEvents()
        self.assertEqual(self.w.width(), 550)
        self.assertTrue(self.w.compact)
        self.assertEqual(self.d.cards.direction(), QBoxLayout.Direction.TopToBottom)
        self.w.resize(1300, 800); app.processEvents()
        self.assertFalse(self.w.compact)
        self.assertEqual(self.d.cards.direction(), QBoxLayout.Direction.LeftToRight)

    def test_other_screens_open_the_classic_window(self):
        self.w.show_page("logs")
        page = self.w.pages["logs"]
        self.assertIs(self.w.stack.currentWidget(), page)
        click(page.open_btn)
        self.assertTrue(self.c.isVisible()); self.assertEqual(self.c.tabs.tabText(self.c.tabs.currentIndex()), "Log")
        self.c.hide()

    def test_change_map_button_and_closing(self):
        called = []
        self.w.set_map("Map: Test (Region)", lambda: called.append(1))
        self.assertFalse(self.d.change_map_btn.isHidden())
        click(self.d.change_map_btn); self.assertEqual(called, [1])
        click(self.d.start_btn); pump(lambda: self.c.worker.latest() is not None, 10)
        self.w.close(); app.processEvents()
        self.assertFalse(self.c.worker.running)                                # closing stops capture (classic)


if __name__ == "__main__":
    unittest.main()
