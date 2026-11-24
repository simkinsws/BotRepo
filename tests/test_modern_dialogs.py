"""The redesigned dialogs must behave EXACTLY like the classic ones: the existing classic dialog tests are rerun with
the modern subclasses swapped in, plus checks of the new presentation (steps, empty state, cards, gallery).
Skipped without QFluentWidgets (the normal .venv)."""
import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HAVE = importlib.util.find_spec("qfluentwidgets") is not None

if HAVE:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from msbot.ui.modern import theme
    theme.apply(app)
    from msbot.ui.modern.dialogs import ModernCalibrationDialog, ModernMapChooser, ModernMonsterWizard
    from tests import test_generic_maps, test_map_library, test_monster_wizard, test_stabilization, test_ui

    def swapped(base, *targets):
        """The classic test class, rerun with the modern dialog(s) patched in at the given import paths."""
        class T(base):
            def setUp(self):
                for path, cls in targets:
                    p = mock.patch(path, cls); p.start(); self.addCleanup(p.stop)
                super().setUp()
        T.__name__ = f"Modern{base.__name__}"
        return T

    CAL = [("tests.test_ui.CalibrationDialog", ModernCalibrationDialog),
           ("msbot.ui.calibration.CalibrationDialog", ModernCalibrationDialog)]
    ModernCalibrationUI = unittest.skipUnless(HAVE, "")(swapped(test_ui.TestMainWindow, *CAL))
    ModernQuickSetup = swapped(test_generic_maps.TestQuickMonsterSetup, *CAL)
    ModernWizardFlow = swapped(test_monster_wizard.TestWizardFlow,
                               ("msbot.ui.monster_wizard.MonsterWizard", ModernMonsterWizard))
    ModernChooser = swapped(test_map_library.TestChooser, ("msbot.ui.map_chooser.MapChooser", ModernMapChooser))
    for name in dir(test_stabilization):
        obj = getattr(test_stabilization, name)
        if isinstance(obj, type) and issubclass(obj, unittest.TestCase) and obj is not unittest.TestCase:
            import inspect
            if "CalibrationDialog" in inspect.getsource(obj):
                globals()[f"Modern{name}"] = swapped(obj, *CAL)


@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestModernPresentation(unittest.TestCase):
    def test_wizard_steps_empty_state_and_footer(self):
        from types import SimpleNamespace
        from tests import synthetic as S
        prof = S.profile()
        img = S.scene(char=(640, 400, "left"))
        from msbot.observation import PlayerObs
        px, feet = S.expected_player((640, 400, "left"))
        player = PlayerObs(x=float(px), feet_y=float(feet), box=(int(px - 7), int(feet - 60), int(px + 8), int(feet - 45)),
                           confidence=1.0, facing="left")
        w = ModernMonsterWizard(prof, lambda: SimpleNamespace(image=img, obs=SimpleNamespace(player=player, frame_id=1, t=0)))
        self.addCleanup(w.deleteLater); w.timer.stop()
        self.assertIs(w.canvas.currentWidget(), w.empty)                     # meaningful empty state first
        self.assertEqual((w.steps.current, w.step_text.text()), (0, "Step 1 of 4"))
        self.assertFalse(w.next1.isEnabled())
        w.capture_btn.click()
        self.assertIs(w.canvas.currentWidget(), w.view); self.assertFalse(w.retake.isHidden())
        w._on_box(400, 400, 402, 402)                                        # too small -> amber feedback
        self.assertIn(theme.WARNING, w.sel_info.styleSheet())
        w._on_box(int(px) + 80, int(feet) - 40, int(px) + 130, int(feet) + 2)
        self.assertIn("Monster box set", w.sel_info.text()); self.assertIn(theme.SUCCESS, w.sel_info.styleSheet())
        w.name.setText("snail"); self.assertTrue(w.next1.isEnabled())
        w.next1.click(); app.processEvents()
        self.assertEqual((w.pages.currentIndex(), w.steps.current), (1, 1))
        self.assertTrue(w.back_btn.isVisibleTo(w)); w.back_btn.click()
        self.assertEqual(w.pages.currentIndex(), 0)
        self.assertFalse(any(b.autoDefault() for b in w.findChildren(type(w.next1))))   # no accidental blue

    def test_map_chooser_cards_drive_the_classic_list(self):
        from msbot import maplib
        from msbot.config import ConfigStore
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        ch = ModernMapChooser(ConfigStore(d), maplib.load_packs(), grab=None); self.addCleanup(ch.deleteLater)
        self.assertEqual(len(ch.cards), len(ch.packs))
        ch.cards[1].mousePressEvent(None)                                    # click the 2nd map card
        self.assertEqual(ch.maps.currentRow(), 1); self.assertEqual(ch.cards[1].property("selected"), True)
        n = ch.mon_box.count(); self.assertEqual(n, ch.mons.count())
        card = ch.mon_box.itemAt(0).widget(); card.box.setChecked(False)
        self.assertEqual(ch.mons.item(0).checkState(), Qt.CheckState.Unchecked)   # same source of truth
        self.assertEqual(ch.start_btn.property("primary"), True)

    def test_calibration_gallery_and_advanced(self):
        from tests import synthetic as S
        prof = S.profile()
        dlg = ModernCalibrationDialog(prof, S.scene()); self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.prev_grid.count(), len(prof.templates))        # one gallery tile per template
        self.assertFalse(dlg.advanced.content.isVisible())                   # technical settings folded away
        self.assertIs(dlg.char_thr.window(), dlg)
        self.assertTrue(dlg.apply_btn.property("primary"))
        self.assertIn("templates", dlg.status.text())

    def test_calibration_short_options_keep_the_keys(self):
        from msbot.ui.calibration import TARGETS
        from tests import synthetic as S
        dlg = ModernCalibrationDialog(S.profile(), S.scene()); self.addCleanup(dlg.deleteLater)
        self.assertEqual([dlg.target.itemData(i) for i in range(dlg.target.count())], [k for k, _ in TARGETS])
        self.assertTrue(all(len(dlg.target.itemText(i)) <= 40 for i in range(dlg.target.count())))
        dlg.target.setCurrentIndex(dlg.target.findData("hp"))
        self.assertIn("HP bar", dlg.how.text())                              # the instructions sit underneath

    def test_map_descriptions_are_user_facing(self):
        from msbot import maplib
        for p in maplib.load_packs():
            for word in ("v2", "Gates", "corrected", "Tested live"):
                self.assertNotIn(word, p.notes, p.id)

    def test_checked_boxes_have_a_checkmark_image(self):
        self.assertIn("QCheckBox::indicator:checked { image: url(", app.styleSheet())
        path = app.styleSheet().split("QCheckBox::indicator:checked { image: url(")[1].split(")")[0]
        self.assertTrue(Path(path).exists())


if __name__ == "__main__":
    unittest.main()
