"""Optional character name-tag reference (Phase 3): matcher, backward compatibility, engine rules (a direct head match
is never changed; the name supplies the position when the head is hidden), calibration target."""
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.capture import _frame                                          # noqa: E402
from msbot.config import ConfigStore, character_key, profile_from_dict    # noqa: E402
from msbot.engine import PerceptionEngine                                   # noqa: E402
from msbot.observation import CaptureStatus                                 # noqa: E402
from msbot.perception.name_tag import find_name, tight_to_text             # noqa: E402
from tests import synthetic as S                                            # noqa: E402


def draw_name(img, text, cx, cy):
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.4, 1)
    x1, y1 = int(cx - tw / 2) - 3, int(cy - th / 2) - 3
    box = img[y1:y1 + th + 7, x1:x1 + tw + 6].astype(np.float32)
    img[y1:y1 + th + 7, x1:x1 + tw + 6] = (box * 0.35).astype(np.uint8)          # translucent dark tag box
    cv2.putText(img, text, (int(cx - tw / 2), int(cy + th / 2)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
    return img


def scene(char=(640, 400, "left"), name="Tester", seed=0, hide_head=False):
    img = S.scene(char=char, seed=seed, monsters=())
    x, y, _ = char
    if hide_head:                                       # rope / back view: the face is not visible
        img[y:y + 22, x:x + 40] = (150, 150, 150)
    if name:
        draw_name(img, name, x + 20, y + 64 + 11)
    return img


def name_template(seed=0):
    img = scene(seed=seed)
    t, _ = tight_to_text(img[465:488, 615:685])
    return t


def frame(img, t):
    f = _frame(img, CaptureStatus.OK, "test")
    return replace(f, t=t) if hasattr(f, "t") else f


class TestMatcher(unittest.TestCase):
    def test_name_is_found_over_other_backgrounds_and_tight_to_the_text(self):
        t = name_template(seed=0)
        self.assertLess(t.shape[0], 16)                              # text only, not the whole selection
        for seed in (1, 2, 3):
            s, box = find_name(scene(char=(300, 200, "right"), seed=seed), t)
            self.assertGreaterEqual(s, 0.80, seed)
            self.assertLess(abs((box[0] + box[2]) / 2 - 320), 6)

    def test_hud_rows_are_never_searched_and_other_names_do_not_match(self):
        t = name_template()
        img = S.scene(char=None, monsters=()); draw_name(img, "Tester", 300, 745)     # the HUD shows the name too
        self.assertLess(find_name(img, t)[0], 0.80)
        self.assertLess(find_name(scene(name="Robin"), t)[0], 0.80)
        self.assertEqual(find_name(scene(), None), (0.0, None))


class TestBackwardCompatibility(unittest.TestCase):
    def test_old_profile_files_load_and_engine_behaviour_is_unchanged_without_a_name(self):
        d = json.loads(json.dumps({"name": "old", "character": {"threshold": 0.9, "feet_offset": 62}}))
        p = profile_from_dict(d)
        self.assertEqual((p.character.name_threshold, p.character.name_dx, p.character.name_dy), (0.80, 0, 11))
        prof = S.profile()
        o = PerceptionEngine(prof).process(frame(scene(), 1.0))
        self.assertEqual((o.player_source, o.name_box, o.name_score), ("head", None, 0.0))
        self.assertNotIn("name", o.timings_ms)

    def test_profile_with_name_round_trips(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); p = S.profile().with_template(character_key("name"), name_template())
        p = replace(p, character=replace(p.character, name_dx=-1, name_dy=12))
        st.save_profile(p); q, err = st.load_profile(p.name)
        self.assertIsNone(err); self.assertEqual((q.character.name_dx, q.character.name_dy), (-1, 12))
        self.assertTrue((q.template(character_key("name")) == p.template(character_key("name"))).all())


class TestEngineRules(unittest.TestCase):
    def prof(self):
        return S.profile().with_template(character_key("name"), name_template())

    def test_direct_head_is_never_changed_by_the_name(self):
        char = (640, 400, "left"); img = scene(char)
        base = PerceptionEngine(S.profile()).process(frame(img, 1.0))
        o = PerceptionEngine(self.prof()).process(frame(img, 1.0))
        self.assertEqual(o.player_source, "head"); self.assertEqual(o.player, base.player)
        self.assertGreaterEqual(o.name_score, 0.80); self.assertIsNotNone(o.name_box)

    def test_hidden_head_gets_its_position_from_the_name(self):
        e = PerceptionEngine(self.prof()); char = (640, 400, "left")
        for i in range(4):                                           # learn the offsets while the head is visible
            o = e.process(frame(scene(char), 1.0 + i * 0.1))
        head = o.player
        o2 = e.process(frame(scene((660, 400, "left"), hide_head=True), 2.0))
        self.assertEqual(o2.player_source, "name"); self.assertIn("from name tag", o2.player_detail)
        self.assertLess(abs(o2.player.x - (head.x + 20)), 4)
        self.assertLess(abs(o2.player.feet_y - head.feet_y), 4)
        self.assertEqual(o2.player.facing, "left")                   # last known facing

    def test_hidden_head_and_another_name_gives_no_position(self):
        e = PerceptionEngine(self.prof())
        o = e.process(frame(scene(name="Robin", hide_head=True), 1.0))
        self.assertIsNone(o.player); self.assertEqual(o.player_source, "")


class TestCalibrationTarget(unittest.TestCase):
    def test_name_target_stores_a_text_only_template_and_its_offset(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from msbot.ui.calibration import CalibrationDialog
        char = (640, 400, "left"); img = scene(char)
        dlg = CalibrationDialog(S.profile(), img); self.addCleanup(dlg.deleteLater)
        dlg._sel = (612, 462, 690, 490)                                # a loose box around the name
        msg = dlg._apply("char_name")
        t = dlg.profile.template(character_key("name"))
        self.assertIn("Name tag set", msg); self.assertLess(t.shape[0], 16)
        px, feet = S.expected_player(char)
        self.assertLess(abs(dlg.profile.character.name_dx - (660 - px)), 4)
        self.assertLess(abs(dlg.profile.character.name_dy - (475 - feet)), 4)
        dlg._sel = (100, 100, 140, 120)                                # no white text there
        with self.assertRaises(ValueError):
            dlg._apply("char_name")


if __name__ == "__main__":
    unittest.main()
