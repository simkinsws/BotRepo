"""Recording and resource lifecycle in the two configurations (2026-12-02) - OFFLINE: offscreen Qt, synthetic frames,
a mocked keyboard. No game, no input.

- DEVELOPMENT / LAB (a checkout run from source - how every launcher and test runs today): the authorized recording
  and diagnostic capabilities are unchanged; recordings are not limited.
- CUSTOMER / RELEASE (a frozen build, or MSBOT_RELEASE=1): nothing of the frames is persisted without the user's
  consent in the session; a consented recording is bounded.
- In both: consent is never saved and the page cannot switch it on; frames do not accumulate in RAM.
(The Lie Detector screenshot, the start-up-check snapshot, the R-B8 session measurements and the environment-controlled
diagnostic recorder have their own tests next to their existing ones.)"""
import gc
import json
import os
import shutil
import tempfile
import time
import unittest
import weakref
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from msbot import capture as C  # noqa: E402
from msbot import release  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from msbot.settings_model import SPEC, SettingsModel  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_farm_ui import _Base  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402
from tests.test_ui import pump  # noqa: E402

app = QApplication.instance() or QApplication([])
R, REC = release.RELEASE_ENV, release.RECORDING_ENV


def configuration(**env):
    """The environment of one configuration: nothing set = development / lab; MSBOT_RELEASE='1' = release."""
    clean = {k: v for k, v in os.environ.items() if k not in (R, REC)}
    return mock.patch.dict(os.environ, {**clean, **env}, clear=True)


class TestConfiguration(unittest.TestCase):
    def test_a_frozen_build_is_the_release_configuration(self):
        self.assertFalse(release.is_release({}, frozen=False))               # a checkout run from source
        self.assertTrue(release.is_release({}, frozen=True))                 # the installed build: no setting needed
        self.assertTrue(release.is_release({R: "1"}, frozen=False))          # chosen from source, to exercise it
        self.assertFalse(release.is_release({R: "0"}, frozen=False))
        with configuration():
            self.assertFalse(release.is_release())                           # how this test run itself is configured

    def test_recording_default_per_configuration(self):
        for env, frozen, want in (({}, False, True),                         # development / lab: recordings as before
                                  ({}, True, False),                         # release: nothing without consent
                                  ({R: "1"}, False, False),
                                  ({REC: "1"}, True, True),                  # the launcher's explicit choice, either way
                                  ({REC: "0"}, False, False),
                                  ({REC: "yes"}, True, False), ({REC: ""}, True, False)):
            self.assertIs(release.recording_default(env, frozen), want, (env, frozen))

    def test_recordings_are_bounded_only_in_the_release_configuration(self):
        self.assertIsNone(release.recording_limits({}, frozen=False))        # lab evidence is not limited here
        lim = release.recording_limits({}, frozen=True)
        self.assertEqual(set(lim), {"series", "lines", "evidence", "diag_frames"})
        self.assertTrue(all(isinstance(v, int) and v > 0 for v in lim.values()))

    def test_the_bare_setting_is_the_privacy_preserving_one(self):
        self.assertIs(SPEC["diagnostic_recording"][1], False); self.assertFalse(SettingsModel().diagnostic_recording)


class TestWindowConfiguration(_Base):
    def make(self):
        return self.window(lambda: WindowSource("MapleStory", api=FakeApi()))

    def test_development_and_lab_start_with_recording_as_before(self):
        with configuration():
            w = self.make()
            self.assertTrue(w.settings_model.diagnostic_recording); self.assertTrue(w.farm.recording_consent())

    def test_release_starts_without_consent_and_consent_is_never_saved(self):
        with configuration(**{R: "1"}):
            w = self.make()
            self.assertFalse(w.settings_model.diagnostic_recording); self.assertFalse(w.farm.recording_consent())
            w.settings_model.set("diagnostic_recording", True)             # the user consents in this session ...
            self.assertTrue(w.farm.recording_consent())
            w.close(); app.processEvents()
            self.assertNotIn("diagnostic_recording", json.dumps(self.store.load_app()))   # ... it is written nowhere
            self.assertFalse(self.make().settings_model.diagnostic_recording)             # the next start: none again

    def test_the_page_cannot_switch_recording_on(self):
        from msbot.ui.command_bridge import CommandBridge
        self.assertNotIn("diagnostic_recording", CommandBridge.SETTINGS)


class TestWalkRun(_Base):
    """A Walk run with a mocked keyboard (no key is ever sent)."""

    def walk(self, **env):
        with configuration(**env):
            w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(1); w.farm.watching.setChecked(True)
        p = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); p.start(); self.addCleanup(p.stop)
        w.farm.start_farm()
        self.assertTrue(w.farm.loop.snapshot().running)
        return w

    def frames(self):
        return list((self.d / "farm_runs").glob("*/frames/*.jpg"))

    def test_development_and_lab_record_a_walk_run_as_before(self):
        w = self.walk()
        self.assertTrue(w.farm.recorder.active)
        self.assertTrue(pump(lambda: len(self.frames()) >= 2, 10))
        self.assertTrue(list((self.d / "farm_runs").glob("*/trace.jsonl")))
        w.stop()

    def test_release_without_consent_writes_nothing(self):
        w = self.walk(**{R: "1"})
        pump(lambda: False, 1.5)                                            # the run goes on; the UI keeps polling
        self.assertTrue(w.farm.loop.snapshot().running); self.assertFalse(w.farm.recorder.active)
        w.stop()
        for folder in ("farm_runs", "alerts", "diagnostics", "rb8_sessions"):
            self.assertFalse((self.d / folder).exists(), folder)            # no folder, no trace, no frame

    def test_release_with_consent_records_and_withdrawing_consent_ends_the_recording(self):
        with configuration(**{R: "1"}):
            w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.settings_model.set("diagnostic_recording", True)                  # the user's consent in this session
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(1); w.farm.watching.setChecked(True)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard"):
            w.farm.start_farm()
            self.assertTrue(w.farm.recorder.active)
            self.assertTrue(pump(lambda: len(self.frames()) >= 2, 10))
            w.settings_model.set("diagnostic_recording", False)             # consent withdrawn while it runs
            self.assertTrue(pump(lambda: not w.farm.recorder.active, 5))
            n = len(self.frames()); pump(lambda: False, 0.8)
            self.assertEqual(len(self.frames()), n)                         # nothing more is written
            self.assertTrue(w.farm.loop.snapshot().running)                 # the run itself is not affected
            w.stop()


class TestRecorderLimits(unittest.TestCase):
    def feed(self, rec, n):
        import numpy as np
        from rb8.diagnostics import Result
        img = np.zeros((60, 80, 3), np.uint8)
        for i in range(n):
            rec.detection(Result(i, time.monotonic() + i, "999", "ok", 4, (), {}, 100.0 + i), 5.0, img)
            rec.presented(0.3, 0.1)

    def test_development_and_lab_recordings_are_complete_as_before(self):
        from rb8.diagnostics import Recorder
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        rec = Recorder(d, evidence_every_s=1e-6)                             # no limits: the lab's own recorder
        self.feed(rec, 30)
        self.assertEqual((len(rec.det), len(rec.age_pic)), (30, 30))         # every sample
        out = rec.close(); folder, = d.glob("*")
        lines = [json.loads(x) for x in (folder / "metrics.jsonl").read_text().splitlines()]
        self.assertEqual((len(lines), [x for x in lines if x["k"] == "truncated"]), (60, []))   # every line
        self.assertEqual(len(list((folder / "evidence").glob("*.jpg"))), 30)                    # every evidence frame
        self.assertEqual((out["detections"], out["evidence_frames"]), (30, 30))

    def test_a_release_recording_is_bounded_in_ram_and_on_disk(self):
        from rb8.diagnostics import Recorder
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        rec = Recorder(d, evidence_every_s=1e-6, limits={"series": 5, "lines": 12, "evidence": 2})
        self.feed(rec, 30)
        for series in (rec.cap, rec.det, rec.age_pic, rec.age_res):
            self.assertEqual(len(series), 5)                                 # the newest only
        self.assertEqual(list(rec.det), [125.0, 126.0, 127.0, 128.0, 129.0])
        out = rec.close(); folder, = d.glob("*")
        lines = [json.loads(x) for x in (folder / "metrics.jsonl").read_text().splitlines()]
        self.assertEqual(len(lines), 13); self.assertEqual(lines[-1]["k"], "truncated")   # 12 lines + ONE note
        self.assertEqual(len(list((folder / "evidence").glob("*.jpg"))), 2)
        self.assertEqual((out["detections"], out["evidence_frames"]), (30, 2))            # the true total is reported

    def test_the_release_limits_are_far_above_an_ordinary_session(self):
        lim = release.RECORDING_LIMITS      # a 300 s session writes about 9,000 lines and keeps about 9,000 samples
        self.assertGreaterEqual(lim["series"], 100_000); self.assertGreaterEqual(lim["lines"], 500_000)


class TestNoFrameAccumulation(unittest.TestCase):
    def test_the_vision_worker_keeps_only_the_newest_frames(self):
        from msbot.engine import PerceptionEngine, VisionWorker

        class Source:
            def __init__(self):
                self.refs, self.n = [], 0

            def grab(self):
                img = S.scene().copy(); self.n += 1; self.refs.append(weakref.ref(img))
                s0, d0 = C.check_image(img)
                return C.Frame(img, s0, d0, time.monotonic(), self.n, True, "test")

            def close(self):
                pass

        counts = []
        for frames in (25, 100):
            src = Source()
            w = VisionWorker(src, PerceptionEngine(S.profile()), max_fps=0, draw=lambda img, obs: img.copy())
            w.start()
            end = time.monotonic() + 60
            while src.n < frames and time.monotonic() < end:
                time.sleep(0.01)
            w.stop(); self.assertGreaterEqual(src.n, frames)
            latest = w.latest(); self.assertIsNotNone(latest.image)
            gc.collect()
            counts.append(sum(1 for r in src.refs if r() is not None))
            del latest, w
        self.assertLessEqual(counts[1], 3, counts)                          # a handful, whatever the run length
        self.assertLessEqual(counts[1], counts[0] + 1, counts)              # 4 times the frames: no more retained


if __name__ == "__main__":
    unittest.main()
