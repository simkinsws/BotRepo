"""Test-only 800x600 game window (run_test_800.cmd): accepted only with MSBOT_TEST_800X600=1, never by default."""
import os
import unittest
from unittest import mock

import numpy as np

from msbot.capture import CaptureStatus, check_image
from msbot.config import game_sizes


def img(w, h):
    rng = np.random.default_rng(1)
    return rng.integers(0, 255, (h, w, 3), dtype=np.uint8)


class TestGameSize(unittest.TestCase):
    def test_default_accepts_only_1366x768(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MSBOT_TEST_800X600", None)
            self.assertEqual(game_sizes(), [(1366, 768)])
            self.assertEqual(check_image(img(1366, 768))[0], CaptureStatus.OK)
            st, det = check_image(img(800, 600))
            self.assertEqual(st, CaptureStatus.WRONG_RESOLUTION); self.assertIn("expected 1366x768", det)

    def test_test_switch_adds_800x600_only(self):
        with mock.patch.dict(os.environ, {"MSBOT_TEST_800X600": "1"}):
            self.assertEqual(game_sizes(), [(1366, 768), (800, 600)])
            self.assertEqual(check_image(img(800, 600))[0], CaptureStatus.OK)
            self.assertEqual(check_image(img(1366, 768))[0], CaptureStatus.OK)
            st, det = check_image(img(1024, 768))
            self.assertEqual(st, CaptureStatus.WRONG_RESOLUTION); self.assertIn("1366x768 or 800x600", det)

    def test_explicit_expect_still_works(self):
        self.assertEqual(check_image(img(640, 480), expect=(640, 480))[0], CaptureStatus.OK)

    def test_launcher_sets_the_switch_and_its_own_data_folder(self):
        from msbot.config import PROJECT_DIR
        s = (PROJECT_DIR / "run_test_800.cmd").read_text(encoding="utf-8")
        self.assertIn("set MSBOT_TEST_800X600=1", s); self.assertIn("data_test800", s)
        for other in ("run.cmd", "run_maps.cmd", "run_modern.cmd"):
            self.assertNotIn("MSBOT_TEST_800X600", (PROJECT_DIR / other).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
