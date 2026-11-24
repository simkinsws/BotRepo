"""tools/botview.py: each command runs on real screenshots/recordings and writes its picture."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import cv2

from msbot.config import PROJECT_DIR

sys.path.insert(0, str(PROJECT_DIR / "tools"))
import botview                                                             # noqa: E402

FOREST_SHOT = PROJECT_DIR / "live_runs" / "setup_forest_of_wisdom" / "000.png"
PERION_SHOT = PROJECT_DIR / "live_runs" / "live_first.png"
RUN = PROJECT_DIR / "data" / "farm_runs" / "farm_20261122-131130"


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = botview.main([str(a) for a in args])
    return res, buf.getvalue()


@unittest.skipUnless(FOREST_SHOT.exists() and PERION_SHOT.exists() and RUN.exists(), "screenshots/recordings missing")
class TestBotview(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.out, True)

    def test_detect_screenshot(self):
        f, text = run("detect", FOREST_SHOT, "--map", "forest_of_wisdom", "--out", self.out)
        self.assertTrue(Path(f).exists())
        self.assertIn("monsters found: 3", text)                            # the 3 slimes on the platform

    def test_detect_recording_frame_shows_what_the_bot_did(self):
        frame = RUN / "frames" / "000185.jpg"
        f, text = run("detect", frame, "--map", "forest_of_wisdom", "--out", self.out)
        self.assertIn("bot then:", text); self.assertTrue(Path(f).exists())

    def test_sheet(self):
        f, text = run("sheet", RUN, "--map", "forest_of_wisdom", "--tiles", "4", "--cols", "2", "--out", self.out)
        img = cv2.imread(str(f)); self.assertEqual(img.shape[:2], (2 * int(560 * 0.36), 2 * 560))

    def test_hsv_finds_the_minimap_dot_colour(self):
        f, text = run("hsv", PERION_SHOT, "--rect", 71, 133, 80, 142, "--out", self.out)
        self.assertIn("suggested range: lower (2", text)                    # yellow hue (~20-35)
        self.assertTrue(Path(f).exists())

    def test_pack_check(self):
        ok, text = run("pack-check", "perion_street_corner", "--runs", PROJECT_DIR / "data/farm_runs/farm_20261122-121001",
                       "--every", "20", "--out", self.out)
        self.assertIn("VERDICT", text); self.assertIn("dark_stump", text)

    def test_unknown_map_is_explained(self):
        with self.assertRaises(SystemExit) as e:
            botview.load_profile("nowhere")
        self.assertIn("forest_of_wisdom", str(e.exception.code))


if __name__ == "__main__":
    unittest.main()
