"""tools/lab_video.py OFFLINE: the MP4 recorder on synthetic frames (no game, no keys) and the user's retention
policy (2026-12-01): <= 5 GB of test videos, >= 15 GB free; only the oldest videos of APPROVED milestones are ever
deleted; unreviewed and failure-evidence videos, logs and reports are kept; no recording when the limits can't be met."""
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tools import lab_video as V


class Src:
    def __init__(self):
        self.i = 0

    def grab(self):
        self.i += 1
        img = np.full((600, 800, 3), 40, np.uint8); img[200:260, (self.i * 7) % 700:(self.i * 7) % 700 + 50] = (0, 0, 255)
        return types.SimpleNamespace(image=img)


class TestRecorder(unittest.TestCase):
    def test_mp4_at_30_fps_native_size_only_while_in_front(self):
        import cv2
        tmp = Path(tempfile.mkdtemp())
        out, t0 = tmp / "v.mp4", time.monotonic()
        n, skipped = V.record(Src(), out, lambda: time.monotonic() - t0 > 1.0)
        c = cv2.VideoCapture(str(out))
        self.assertEqual((int(c.get(cv2.CAP_PROP_FRAME_WIDTH)), int(c.get(cv2.CAP_PROP_FRAME_HEIGHT))), (800, 600))
        self.assertAlmostEqual(c.get(cv2.CAP_PROP_FPS), 30.0, delta=0.5)
        self.assertGreaterEqual(int(c.get(cv2.CAP_PROP_FRAME_COUNT)), 20); self.assertEqual(skipped, 0)
        c.release()
        out2, t0 = tmp / "covered.mp4", time.monotonic()                   # the game window never in front
        n, skipped = V.record(Src(), out2, lambda: time.monotonic() - t0 > 0.5, foreground=lambda: False)
        self.assertEqual(n, 0); self.assertGreater(skipped, 5); self.assertFalse(out2.exists())

    def test_larger_windows_are_capped_at_720p(self):
        import cv2
        class Big(Src):
            def grab(self):
                return types.SimpleNamespace(image=np.zeros((1080, 1920, 3), np.uint8))
        out, t0 = Path(tempfile.mkdtemp()) / "big.mp4", time.monotonic()
        V.record(Big(), out, lambda: time.monotonic() - t0 > 0.3)
        c = cv2.VideoCapture(str(out))
        self.assertEqual((int(c.get(cv2.CAP_PROP_FRAME_WIDTH)), int(c.get(cv2.CAP_PROP_FRAME_HEIGHT))), (1280, 720))


class TestRetention(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(V, "VIDEO_DIR", self.dir), mock.patch.object(V, "MAX_TOTAL_BYTES", 1000),
                        mock.patch.object(V, "MIN_FREE_BYTES", 500)]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        videos = []
        for k, (status, size) in enumerate((("approved", 300), ("unreviewed", 300), ("approved", 300),
                                           ("failure", 300), ("approved", 300))):
            f = self.dir / f"v{k}.mp4"; f.write_bytes(b"x" * size)
            videos.append(dict(file=f.name, milestone=f"m{k}", status=status, agent=True, created=1000 + k, bytes=size))
        (self.dir / "manifest.json").write_text(json.dumps(dict(videos=videos)))
        (self.dir / "report.md").write_text("not a video")

    def test_only_the_oldest_approved_go_until_the_limits_hold(self):
        ok, deleted = V.prune(disk_free=lambda: 10_000)                     # 1500 B > 1000 B: 2 approved must go
        self.assertTrue(ok); self.assertEqual(deleted, ["v0.mp4", "v2.mp4"])
        left = {p.name for p in self.dir.iterdir()}
        self.assertTrue({"v1.mp4", "v3.mp4", "v4.mp4", "report.md", "manifest.json"} <= left)
        self.assertIn("DELETED v0.mp4", (self.dir / "retention.log").read_text())

    def test_unreviewed_and_failure_videos_are_never_deleted_then_no_recording(self):
        V.mark("m0", "unreviewed"); V.mark("m2", "failure"); V.mark("m4", "unreviewed")
        ok, deleted = V.prune(disk_free=lambda: 10_000)
        self.assertFalse(ok); self.assertEqual(deleted, [])
        self.assertEqual(len(list(self.dir.glob("*.mp4"))), 5)
        with mock.patch.object(V, "usage", return_value=(1500, 10_000)), mock.patch.object(V, "prune", return_value=(False, [])):
            self.assertIsInstance(V.start(self.dir, "m9", 1.0, 1), str)        # a reason, no recorder started

    def test_free_disk_space_is_the_second_limit(self):
        ok, deleted = V.prune(disk_free=lambda: 300)                        # free 300 < 500: free 300 B at a time
        self.assertTrue(ok); self.assertEqual(deleted, ["v0.mp4", "v2.mp4", "v4.mp4"][:len(deleted)])
        self.assertGreaterEqual(len(deleted), 1)

    def test_review_round3_deletion_safety(self):
        """I2: only plain .mp4 names inside the folder; I3: approving never touches failure evidence; I4: unlisted
        videos count and are never deleted; an unreadable manifest is set aside; unreachable limits delete nothing."""
        m = json.loads((self.dir / "manifest.json").read_text())
        outside = self.dir.parent / f"outside_{self.dir.name}.mp4"; outside.write_bytes(b"o" * 10)
        for bad in ("../" + outside.name, str(outside), "report.md", "manifest.json", "sub/v9.mp4"):
            m["videos"].append(dict(file=bad, milestone="mx", status="approved", agent=True, created=1, bytes=10))
        (self.dir / "manifest.json").write_text(json.dumps(m))
        (self.dir / "unlisted.mp4").write_bytes(b"u" * 300)                   # e.g. after a hard-killed runner
        self.assertEqual(V.usage(lambda: 10_000)[0], 1800)                     # 5 x 300 listed + 300 unlisted
        ok, deleted = V.prune(disk_free=lambda: 10_000)
        self.assertTrue(set(deleted) <= {"v0.mp4", "v2.mp4", "v4.mp4"}, deleted)
        for keep in (outside, self.dir / "report.md", self.dir / "unlisted.mp4", self.dir / "v1.mp4", self.dir / "v3.mp4"):
            self.assertTrue(keep.exists(), keep)
        outside.unlink()
        V.mark("m3", "failure"); V.mark("m3", "approved")                       # m3 is failure evidence
        self.assertEqual([v["status"] for v in json.loads((self.dir / "manifest.json").read_text())["videos"]
                          if v["milestone"] == "m3"], ["failure"])
        (self.dir / "manifest.json").write_text("{not json")
        self.assertEqual(V.prune(disk_free=lambda: 0), (False, []))             # nothing deletable
        self.assertTrue(list(self.dir.glob("manifest.unreadable.*.json")))     # set aside, not overwritten
        with self.assertRaises(ValueError):
            V.mark("../x", "approved")
        self.assertIsInstance(V.start(self.dir, "a/b", 1.0, 1), str)

    def test_unreachable_limits_delete_nothing(self):
        V.mark("m0", "unreviewed")                                             # left approved: v2, v4 (600 B)
        ok, deleted = V.prune(disk_free=lambda: 10_000, expected_bytes=1_000)  # 1500 - 600 + 1000 > 1000: hopeless
        self.assertEqual((ok, deleted), (False, []))
        self.assertEqual(len(list(self.dir.glob("*.mp4"))), 5)

    def test_frames_are_grabbed_first_and_kept_only_while_the_lab_client_is_in_front(self):
        """review B1: the live capture finds its window on the first grab, so grab() must run before the check."""
        src, fronts = Src(), iter([False] * 5 + [True] * 10_000)
        out = self.dir / "b1.mp4"                                   # stop by frames, not time: opening the H.264
        n, skipped = V.record(src, out, lambda: src.i >= 20, foreground=lambda: next(fronts))   # encoder takes ~0.6 s
        self.assertGreater(src.i, n); self.assertEqual(skipped, 5); self.assertGreater(n, 5)

    def test_mark_and_register(self):
        self.assertEqual(V.mark("m1", "approved"), 1)
        with self.assertRaises(ValueError):
            V.mark("m1", "deleted")
        (self.dir / "new.mp4").write_bytes(b"y" * 10)
        V.register(self.dir / "new.mp4", "m7")
        v = [x for x in json.loads((self.dir / "manifest.json").read_text())["videos"] if x["file"] == "new.mp4"][0]
        self.assertEqual((v["status"], v["milestone"], v["agent"]), ("unreviewed", "m7", True))


if __name__ == "__main__":
    unittest.main()
