"""Lie Detector (in-game verification): recognised on the real recording, never on other frames; the farm panel
stops the farm, sounds the PC alarm, sends the phone push (only with a channel set) and keeps a screenshot.
The bot never interacts with the window."""
import glob
import os
import unittest
from pathlib import Path
from unittest import mock

import cv2

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import notify                                                    # noqa: E402
from msbot.config import PROJECT_DIR                                        # noqa: E402
from msbot.perception.verification import THRESHOLD, find_lie_detector     # noqa: E402
from tests import synthetic as S                                            # noqa: E402
from tests.test_farm_ui import _Base                                        # noqa: E402
from tests.test_ui import Loop, pump                                        # noqa: E402

RUN = PROJECT_DIR / "data" / "farm_runs" / "farm_20261122-144942"
HAVE = (RUN / "frames" / "000018.jpg").exists()


def frame(n):
    return cv2.imread(str(RUN / "frames" / f"{n:06d}.jpg"))


@unittest.skipUnless(HAVE, "lie detector recording missing")
class TestDetector(unittest.TestCase):
    def test_recorded_window_is_found_on_every_frame_that_shows_it(self):
        for n in range(16, 29):
            self.assertGreaterEqual(find_lie_detector(frame(n))[0], THRESHOLD, n)
        for n in range(1, 16):                                               # before it appeared
            self.assertLess(find_lie_detector(frame(n))[0], 0.6, n)

    def test_no_false_alarm_on_other_recordings_and_screenshots(self):
        files = [f for f in sorted(glob.glob(str(PROJECT_DIR / "data/farm_runs/*/frames/*.jpg"))) if "144942" not in f][::5]
        files += glob.glob(str(PROJECT_DIR / "live_runs/setup_forest_of_wisdom/*.png"))
        worst = max(find_lie_detector(cv2.imread(f))[0] for f in files)
        self.assertLess(worst, 0.6)


class TestTopic(unittest.TestCase):
    def test_channel_names(self):
        t = notify.suggest_topic()
        self.assertTrue(notify.valid_topic(t)); self.assertTrue(t.startswith("msbot-"))
        self.assertNotEqual(t, notify.suggest_topic())                      # random
        for bad in ("", "short", "has space in it!", "x" * 80, "a/b/../c-12345678"):
            self.assertFalse(notify.valid_topic(bad), bad)

    def test_nothing_is_sent_without_a_channel(self):
        opener = mock.Mock()
        self.assertEqual(notify.push("", "t", "m", opener=opener, wait=True), (False, "no valid channel name set"))
        opener.assert_not_called()

    def test_push_request(self):
        seen = {}

        class R:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req, timeout):
            seen.update(url=req.full_url, data=req.data, title=req.get_header("Title"),
                        prio=req.get_header("Priority")); return R()
        ok, _ = notify.push("msbot-abcdef123456", "MapleStory: Lie Detector!", "stopped", opener=opener, wait=True)
        self.assertTrue(ok)
        self.assertEqual(seen["url"], "https://ntfy.sh/msbot-abcdef123456")
        self.assertEqual((seen["data"], seen["title"], seen["prio"]), (b"stopped", "MapleStory: Lie Detector!", "urgent"))


@unittest.skipUnless(HAVE, "lie detector recording missing")
class TestPanelStops(_Base):
    def scene_with_window(self):
        img = S.scene(char=(640, 400, "left"))
        win = frame(18)[130:290, 560:840]                                    # the recorded window
        img[500:500 + win.shape[0], 900:900 + win.shape[1]] = win
        return img

    def run_panel(self, topic, recording=None):
        img = self.scene_with_window()
        w = self.window(lambda: Loop(S.scene(char=(640, 400, "left"))))
        w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        w.farm.alert_topic.setText(topic)
        if recording is not None:                                            # None: the configuration's own default
            w.settings_model.set("diagnostic_recording", recording)
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None and w.worker.latest().obs.player is not None))
        w.farm.mode.setCurrentIndex(0); w.farm.start_farm()
        self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5))
        w.farm.refresh()
        self.assertTrue(w.farm.loop.snapshot().running)                      # no window yet: keeps running
        w.worker.source.image = img                                          # the Lie Detector appears
        self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 10))
        return w

    def test_farm_stops_alarm_push_and_screenshot(self):
        w = self.run_panel("msbot-abcdef123456")                             # development / lab: unchanged
        self.assertIn("LIE DETECTOR", w.farm.loop.snapshot().stopped_reason)
        w.farm.alarm.assert_called_once()
        topic, title, msg = w.farm.push.call_args[0]
        self.assertEqual(topic, "msbot-abcdef123456"); self.assertIn("Lie Detector", title)
        self.assertEqual(len(list((self.store.root / "alerts").glob("lie_detector_*.png"))), 1)
        pump(lambda: "LIE DETECTOR" in w.farm.labels["Stopped"].text(), 3)
        self.assertIn("LIE DETECTOR", w.farm.labels["Stopped"].text())

    def test_without_recording_consent_the_stop_and_alerts_are_the_same_but_no_screenshot_is_kept(self):
        w = self.run_panel("msbot-abcdef123456", recording=False)            # as a release build without consent
        self.assertIn("LIE DETECTOR", w.farm.loop.snapshot().stopped_reason)
        w.farm.alarm.assert_called_once(); w.farm.push.assert_called_once()
        self.assertFalse((self.store.root / "alerts").exists())              # nothing was written
        pump(lambda: "LIE DETECTOR" in w.farm.labels["Stopped"].text(), 3)
        self.assertIn("LIE DETECTOR", w.farm.labels["Stopped"].text())

    def test_without_channel_only_the_pc_alarm(self):
        w = self.run_panel("")
        w.farm.alarm.assert_called_once(); w.farm.push.assert_not_called()


if __name__ == "__main__":
    unittest.main()
