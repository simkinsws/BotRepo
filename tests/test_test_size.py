"""Accepted game window sizes (2026-12-07): 1366x768 (Classic) and 800x600 (Cosmic) in every configuration, so the
client can be identified by its window size (msbot.client). Before, 800x600 needed the test switch of
run_test_800.cmd (MSBOT_TEST_800X600); that switch no longer changes anything. Other sizes stay refused."""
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
    def test_both_client_sizes_in_every_configuration(self):
        for env in ({}, {"MSBOT_TEST_800X600": "1"}, {"MSBOT_TEST_800X600": "0"}):
            with mock.patch.dict(os.environ, env):
                if not env:
                    os.environ.pop("MSBOT_TEST_800X600", None)
                self.assertEqual(game_sizes(), [(1366, 768), (800, 600)], env)
                self.assertEqual(check_image(img(1366, 768))[0], CaptureStatus.OK, env)
                self.assertEqual(check_image(img(800, 600))[0], CaptureStatus.OK, env)

    def test_other_sizes_are_refused(self):
        for w, h in ((1024, 768), (1280, 720), (801, 600), (1366, 767)):
            st, det = check_image(img(w, h))
            self.assertEqual(st, CaptureStatus.WRONG_RESOLUTION, (w, h)); self.assertIn("1366x768 or 800x600", det)

    def test_blank_and_empty_checks_unchanged(self):
        self.assertEqual(check_image(np.zeros((600, 800, 3), np.uint8))[0], CaptureStatus.EMPTY_FRAME)
        self.assertEqual(check_image(None)[0], CaptureStatus.CAPTURE_FAILED)

    def test_explicit_expect_still_works(self):
        self.assertEqual(check_image(img(640, 480), expect=(640, 480))[0], CaptureStatus.OK)
        self.assertEqual(check_image(img(800, 600), expect=(1366, 768))[0], CaptureStatus.WRONG_RESOLUTION)

    def test_the_test_launcher_keeps_its_own_data_folder(self):
        from msbot.config import PROJECT_DIR
        self.assertIn("data_test800", (PROJECT_DIR / "run_test_800.cmd").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
