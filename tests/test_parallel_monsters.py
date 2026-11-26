"""Phase 2: the bounded parallel monster search returns exactly what the sequential search returns."""
import glob
import os
import unittest
from pathlib import Path
from unittest import mock

import cv2

from msbot import maplib
from msbot.config import Profile
from msbot.perception import monsters as M
from tests import synthetic as S

ROOT = Path(__file__).resolve().parents[1]


class TestParallelSearchIsIdentical(unittest.TestCase):
    def compare(self, im, prof):
        for coarse in (False, True):
            with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": "1"}):
                a = M.detect_monsters(im, prof, coarse)
            with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": "4"}):
                b = M.detect_monsters(im, prof, coarse)
            self.assertEqual(a, b)

    def test_real_frames_with_three_packs(self):
        files = sorted(glob.glob(str(ROOT / "tests" / "fixtures" / "*" / "*.png")))[::4]   # a few real frames
        self.assertTrue(files)
        packs = [p for p in maplib.load_packs()                   # one tested pack + the two with added looks
                 if p.id in ("perion_street_corner", "henesys_hunting_ground_1", "forest_south_of_ellinia")]
        for f in files:
            im = cv2.imread(f)
            for p in packs:
                with self.subTest(frame=Path(f).name, pack=p.id):
                    self.compare(im, Profile(name=p.id, monsters=p.monsters, templates=p.templates))

    def test_synthetic_scene_and_status(self):
        self.compare(S.scene(monsters=(("snail", 900, 430, "left"), ("snail", 300, 430, "right"))), S.profile())

    def test_worker_count_is_bounded(self):
        with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": "999"}):
            self.assertLessEqual(M._workers(), os.cpu_count() or 1)
        with mock.patch.dict(os.environ, {"MSBOT_MONSTER_THREADS": "nonsense"}):
            self.assertGreaterEqual(M._workers(), 1)


if __name__ == "__main__":
    unittest.main()
