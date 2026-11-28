"""Monster Wizard (semi-automatic fight-to-calibrate) on a SYNTHETIC fight: snails appear fresh, get an HP bar when
hit, die and respawn. Checks the core (proposals, held-out validation, verdict), the grouping of poses into one
monster, and the wizard flow (box -> record -> analyse -> approve -> save)."""
import os
import unittest
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.calib.fight import Calibrator, make_sample                     # noqa: E402
from msbot.config import MonsterConfig                                    # noqa: E402
from msbot.observation import MonsterObs                                  # noqa: E402
from msbot.perception.monsters import _merge_groups                       # noqa: E402
from tests import synthetic as S                                          # noqa: E402

CHAR = (640, 400, "left")                                                 # feet at 464
SNAIL_H = S.MONSTERS["snail"].shape[0]


def draw_bar(img, cx, top, frac=0.6):
    """A monster HP bar as the game draws it: dark, light, dark, fill, dark, light, dark (10 rows, 48 px)."""
    x1 = int(cx - 24)
    img[top + 0, x1:x1 + 48] = (0, 0, 0); img[top + 1, x1:x1 + 48] = (210, 210, 210); img[top + 2, x1:x1 + 48] = (0, 0, 0)
    img[top + 3:top + 7, x1:x1 + 48] = (20, 20, 20); img[top + 3:top + 7, x1:x1 + int(48 * frac)] = (0, 200, 0)
    img[top + 7, x1:x1 + 48] = (0, 0, 0); img[top + 8, x1:x1 + 48] = (210, 210, 210); img[top + 9, x1:x1 + 48] = (0, 0, 0)


def fight(n=96, dt=0.2):
    """[(t, image, player)]: 3 snails, each cycling fresh (8) -> hit, with bar (12) -> gone (3) -> respawn."""
    from msbot.observation import PlayerObs
    px, feet = S.expected_player(CHAR)
    player = PlayerObs(x=float(px), feet_y=float(feet), box=(int(px - 7.5), int(feet - S.CHAR_FEET),
                                                             int(px + 7.5), int(feet - S.CHAR_FEET + 15)),
                       confidence=1.0, facing="left")
    out = []
    for k in range(n):
        mons, bars = [], []
        for i in range(3):
            phase = (k + 7 * i) % 23
            if phase >= 20:
                continue                                                  # dead, respawning
            cycle = (k + 7 * i) // 23
            x = (470, 700, 790)[i] + (cycle * 37 + i * 13) % 50 - 25 + (phase % 4)  # clear of the character (x 640)
            y = 464 - SNAIL_H
            mons.append(("snail", x, y, "left" if (cycle + i) % 2 else "right"))
            if phase >= 8:
                bars.append((x + S.MONSTERS["snail"].shape[1] / 2, y - 15))
        img = S.scene(char=CHAR, monsters=tuple(mons))
        for cx, top in bars:
            draw_bar(img, cx, top)
        out.append((k * dt, img, player))
    return out


class TestCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = fight()
        cls.samples = [make_sample(t, img, p) for t, img, p in cls.rec]
        x, y = 470 - 25, 464 - SNAIL_H                                    # user box on the first snail (fresh)
        cls.cal = Calibrator(cls.samples, user_box=(x - 2, y - 2, x + 40, 466))
        cls.props = cls.cal.rank()

    def test_recording_is_usable_and_bars_are_found(self):
        self.assertEqual(self.cal.enough(), (True, ""))
        self.assertGreater(len(self.cal.hit), 50); self.assertGreater(len(self.cal.pre), 5)

    def test_best_proposal_is_on_the_snail_and_passes_on_unseen_samples(self):
        p = self.props[0]
        v = self.cal.validate([p])
        self.assertGreaterEqual(v["damaged"], 0.9); self.assertGreaterEqual(v["undamaged"], 0.9)
        self.assertLess(v["per_sample"], 4)
        ok, problems = self.cal.verdict([p], v)
        self.assertTrue(ok, problems)
        top = self.samples[p.src[0]].feet - p.feet                        # feet offset puts the snail on the ground
        self.assertTrue(464 - SNAIL_H - 2 <= top <= 464, (p.feet, top))

    def test_no_proposal_overlaps_an_hp_bar_or_the_character(self):
        for p in self.props:
            i, x, y = p.src; s = self.samples[i]
            h, w = p.template.shape[:2]
            for cx, top, bw in s.bars:
                self.assertFalse(x < cx + bw / 2 and x + w > cx - bw / 2 and y < top + 10 and y + h > top)
            self.assertFalse(abs(x + w / 2 - s.px) <= 22 and y + h > s.pbox[1] and y < s.feet)

    def test_uncertain_result_is_not_saveable(self):
        bad = replace(self.props[0], feet_iqr=40.0)
        ok, problems = self.cal.verdict([bad], self.cal.validate([bad]))
        self.assertFalse(ok); self.assertTrue(any("feet" in x for x in problems))

    def test_too_short_recording_is_refused(self):
        ok, why = Calibrator(self.samples[:30]).enough()
        self.assertFalse(ok); self.assertIn("too short", why)


class TestGrouping(unittest.TestCase):
    def test_poses_of_one_monster_are_one_target(self):
        prof = replace(S.profile(), monsters=(MonsterConfig("pig", group="pig"), MonsterConfig("pig_pose2", group="pig"),
                                              MonsterConfig("snail")))
        mk = lambda n, x, c: MonsterObs(name=n, x=float(x), feet_y=500.0, box=(x - 5, 480, x + 5, 490), confidence=c, facing="left")
        found = [mk("pig", 600, 0.9), mk("pig_pose2", 606, 0.95), mk("pig_pose2", 800, 0.9), mk("snail", 602, 0.9)]
        out = sorted((o.name, o.x) for o in _merge_groups(found, prof))
        self.assertEqual(out, [("pig", 606.0), ("pig", 800.0), ("snail", 602.0)])   # no duplicate pig at 600/606


class TestWizardFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_box_record_analyse_approve_save(self):
        from msbot.engine import PerceptionEngine  # noqa: F401  (import check)
        from msbot.ui.monster_wizard import MonsterWizard
        rec = fight()
        state = {"k": 0, "t": 0.0}

        def latest():
            t, img, p = rec[min(state["k"], len(rec) - 1)]
            obs = SimpleNamespace(player=p, frame_id=state["k"], t=t)
            return SimpleNamespace(image=img, obs=obs)
        prof = S.profile(); prof = replace(prof, monsters=(), templates={k: v for k, v in prof.templates.items()
                                                                          if k.startswith("character_")})
        w = MonsterWizard(prof, latest, clock=lambda: state["t"]); self.addCleanup(w.deleteLater)
        w.timer.stop()
        w.take_picture()
        x, y = 470 - 25, 464 - SNAIL_H
        w._on_box(x - 2, y - 2, x + 40, 466); w.name.setText("pig")
        self.assertTrue(w.next1.isEnabled())
        w.start_recording()
        for k in range(1, len(rec)):
            state["k"], state["t"] = k, k * 0.3
            if w._rec_t0 is None:
                break
            w.record_tick()
        if w._rec_t0 is not None:
            w._rec_t0 = None
        w.analyse(wait=True)
        self.assertEqual(w.pages.currentIndex(), 3, w.res_text.text())           # a suggestion is shown
        w.approve()
        while w.pages.currentIndex() == 3:                                       # decline extra poses
            w.reject_proposal()
        self.assertTrue(w.save_btn.isEnabled(), w.res_text.text())
        w.save()
        p = w.result_profile
        self.assertEqual([m.group for m in p.monsters], ["pig"] * len(p.monsters))
        t = p.template("monster_pig_left")
        self.assertTrue((p.template("monster_pig_right") == t[:, ::-1]).all())
        self.assertGreater(p.monsters[0].feet_offset, 0)


class TestWizardCloses(unittest.TestCase):
    """F9 (acceptance M8): X, Esc, Cancel and Close must close the wizard without saving, on any page, in the classic
    wizard and in the modern one opened from React. 'No' on a suggestion must NOT close it."""
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _wizards(self):
        from msbot.ui.modern.dialogs import ModernMonsterWizard
        from msbot.ui.monster_wizard import MonsterWizard
        prof = S.profile()
        for cls in (MonsterWizard, ModernMonsterWizard):
            w = cls(prof, lambda: None); self.addCleanup(w.deleteLater); w.timer.stop()
            yield w

    def _closes(self, w, how, page):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDialog, QPushButton
        w.show(); w.pages.setCurrentIndex(page)
        if how == "x":
            w.close()
        elif how == "esc":
            QTest.keyClick(w, Qt.Key.Key_Escape)
        elif how == "cancel":
            w.cancel_btn.click()
        else:
            next(b for b in w.findChildren(QPushButton) if b.text() == "Close").click()
        self.assertFalse(w.isVisible(), f"{type(w).__name__} {how} on page {page}")
        self.assertEqual(w.result(), QDialog.DialogCode.Rejected)
        self.assertIsNone(getattr(w, "result_profile", None))

    def test_x_esc_cancel_close_close_the_wizard(self):
        for w in self._wizards():
            for how, page in (("x", 0), ("esc", 0), ("x", 4), ("esc", 4), ("close", 4)) + \
                    ((("cancel", 0), ("cancel", 4)) if hasattr(w, "cancel_btn") else ()):
                self._closes(w, how, page)

    def test_no_on_a_suggestion_keeps_the_wizard_open(self):
        for w in self._wizards():
            w.show(); w._adding = True; w.chosen = []
            w.cal = SimpleNamespace(validate=lambda c: None, verdict=lambda c, v: (False, ["no pictures"]),
                                    screenshots=lambda *a, **k: [])
            w.no_btn.click()
            self.assertTrue(w.isVisible()); self.assertEqual(w.pages.currentIndex(), 4)
            w.close()


if __name__ == "__main__":
    unittest.main()
