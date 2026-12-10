"""tools/km_save_frame.py (shot 6, O-1 (b)): a FAKE capture only - no real window is ever found or grabbed."""
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from msbot.capture import Frame
from msbot.observation import CaptureStatus
from tools import km_save_frame as K

ROOT = Path(__file__).resolve().parents[1]
DEV = dict(env={}, frozen=False)


class FakeSource:
    def __init__(self, image, status=CaptureStatus.OK, foreground=True, detail=""):
        self.frame = Frame(image, status, detail, 0.0, 1, foreground, "fake window")
        self.grabs = self.closed = 0

    def grab(self):
        self.grabs += 1
        return self.frame

    def close(self):
        self.closed += 1


def picture():
    return np.random.default_rng(6).integers(0, 256, (600, 800, 3), dtype=np.uint8)


class TestSaveFrame(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "shot6.png"

    def test_one_lossless_png_and_the_frame_size(self):
        img = picture()
        src = FakeSource(img)
        code, msg = K.save_frame(self.out, source=src, **DEV)
        self.assertEqual((code, src.grabs, src.closed), (0, 1, 1))
        self.assertIn("800 x 600", msg)
        self.assertTrue(np.array_equal(cv2.imread(str(self.out), cv2.IMREAD_UNCHANGED), img))   # lossless, BGR
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ["shot6.png"])  # ONE file

    def test_an_existing_file_is_never_overwritten(self):
        self.out.write_bytes(b"owner's file")
        src = FakeSource(picture())
        code, msg = K.save_frame(self.out, source=src, **DEV)
        self.assertEqual((code, src.grabs), (2, 0))
        self.assertEqual(self.out.read_bytes(), b"owner's file")

    def test_refused_when_frozen_or_in_the_release_configuration(self):
        for kw in (dict(env={}, frozen=True), dict(env={"MSBOT_RELEASE": "1"}, frozen=False)):
            src = FakeSource(picture())
            code, msg = K.save_frame(self.out, source=src, **kw)
            self.assertEqual((code, msg, src.grabs), (2, K.REFUSED_RELEASE, 0))
            self.assertFalse(self.out.exists())

    def test_no_usable_picture_writes_nothing(self):
        for src in (FakeSource(None, CaptureStatus.WINDOW_NOT_FOUND, detail="no window"),
                    FakeSource(picture()[:, :, :1].copy()),
                    FakeSource(picture().astype(np.uint16))):
            code, _ = K.save_frame(self.out, source=src, **DEV)
            self.assertEqual(code, 1)
            self.assertFalse(self.out.exists())
        code, _ = K.save_frame(self.out.with_suffix(".jpg"), source=FakeSource(picture()), **DEV)   # lossless only
        self.assertEqual(code, 2)

    def test_the_window_title_is_read_only_with_the_apps_default(self):
        d = Path(self.tmp.name)
        self.assertEqual(K.window_title(d), "MapleStory")                       # no config.json
        (d / "config.json").write_text('{"window_title": "  MapleStory Cosmic "}', encoding="utf-8")
        self.assertEqual(K.window_title(d), "MapleStory Cosmic")
        (d / "config.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(K.window_title(d), "MapleStory")
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["config.json"])  # nothing created or quarantined

    def test_never_imported_by_the_application_and_not_bundled(self):
        from release_build import bundle_manifest as BM
        self.assertIn("tools", BM.EXCLUDED_MODULES)
        users = [p for p in (ROOT / "msbot").rglob("*.py") if "km_save_frame" in p.read_text(encoding="utf-8")]
        self.assertEqual(users, [])


if __name__ == "__main__":
    unittest.main()
