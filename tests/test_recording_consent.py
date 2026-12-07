"""Recording and resource lifecycle in the two configurations (2026-12-02) - OFFLINE: offscreen Qt, synthetic frames,
a mocked keyboard. No game, no input.

- DEVELOPMENT / LAB (a checkout run from source - how every launcher and test runs today): the authorized recording
  and diagnostic capabilities are unchanged; recordings are not limited.
- CUSTOMER / RELEASE (a frozen build, or MSBOT_RELEASE=1; the user's V1 decision of 2026-12-07): nothing of the
  frames is ever persisted. No setting, source, environment variable, saved file, start value or page command can
  switch recording on; there is no consent path, no recording budget and no retention.
- In both: the setting is never saved; frames do not accumulate in RAM.
(tests/test_release_no_screen_images drives every screen-image writer in both configurations; the Lie Detector
screenshot, the start-up-check snapshot, the R-B8 session measurements and the environment-controlled diagnostic
recorder also keep their own tests next to their existing ones.)"""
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


RECORDERS = ("MSBOT_DIAG_RECORD", "MSBOT_DIAG_RECORD_MAX", "MSBOT_RB8_EVIDENCE", "MSBOT_SMART_PATROL_DRY")


def configuration(**env):
    """The environment of one configuration: nothing set = development / lab; MSBOT_RELEASE='1' = release."""
    clean = {k: v for k, v in os.environ.items() if k not in (R, REC) + RECORDERS}
    return mock.patch.dict(os.environ, {**clean, **env}, clear=True)


def every_recording_variable(folder):
    """Every environment variable that has anything to do with recording, all asking for it at once."""
    return {REC: "1", "MSBOT_DIAG_RECORD": str(folder), "MSBOT_RB8_EVIDENCE": "1", "MSBOT_SMART_PATROL_DRY": "1"}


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
                                  ({REC: "1"}, False, True),
                                  ({REC: "0"}, False, False),                # the lab launcher may switch them off
                                  ({REC: "yes"}, False, True), ({REC: ""}, False, True),
                                  ({}, True, False),                         # release: never ...
                                  ({R: "1"}, False, False),
                                  ({REC: "1"}, True, False),                 # ... whatever a variable says
                                  ({R: "1", REC: "1"}, False, False),
                                  ({R: "0", REC: "1"}, True, False)):        # a frozen build cannot be talked out of it
            self.assertIs(release.recording_default(env, frozen), want, (env, frozen))

    def test_the_bare_setting_is_the_privacy_preserving_one(self):
        self.assertIs(SPEC["diagnostic_recording"][1], False); self.assertFalse(SettingsModel().diagnostic_recording)


class TestWindowConfiguration(_Base):
    def make(self):
        return self.window(lambda: WindowSource("MapleStory", api=FakeApi()))

    def test_development_and_lab_start_with_recording_as_before(self):
        with configuration():
            w = self.make()
            self.assertTrue(w.settings_model.diagnostic_recording); self.assertTrue(w.farm.recording_consent())

    def test_release_starts_with_recording_off_and_nothing_switches_it_on_or_saves_it(self):
        with configuration(**{R: "1"}):
            w = self.make()
            self.assertFalse(w.settings_model.diagnostic_recording); self.assertFalse(w.farm.recording_consent())
            with self.assertRaises(PermissionError):
                w.settings_model.set("diagnostic_recording", True)
            self.assertFalse(w.farm.recording_consent())
            w.close(); app.processEvents()
            self.assertNotIn("diagnostic_recording", json.dumps(self.store.load_app()))   # written nowhere
            self.assertFalse(self.make().settings_model.diagnostic_recording)             # the next start: off again


class TestWalkRun(_Base):
    """A Walk run with a mocked keyboard (no key is ever sent) in development / lab; in release, the customer Start
    (Smart Patrol, the only mode there; F-13 D9), which the lab verification pre-check refuses (F-13 completion)."""

    def walk(self, **env):
        c = configuration(**env); c.start(); self.addCleanup(c.stop)        # the configuration of the WHOLE run
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(1); w.farm.watching.setChecked(True)
        p = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); p.start(); self.addCleanup(p.stop)
        w.farm.start_farm()
        self.assertTrue(w.farm.loop.snapshot().running)
        return w

    def release_start(self, **env):
        """F-13 (D9): the release configuration's Start is Smart Patrol, its only mode. F-13 completion (the approved
        start order): in release the lab verification pre-check (V0-V4) runs first and refuses here, before anything
        is built - no loop, guard or keyboard. The REAL input gate stays installed (the base class stubs it). No
        account provider is connected (nothing left behind by earlier tests), so the pre-check refuses in a clean shell
        and in an agent shell alike; which V-check refuses first depends on the shell, so only the refusal's frame is
        asserted."""
        from msbot.farm import lab_verification as LV
        from msbot.farm.input import input_blocked_reason
        LV.end(); LV.set_account(None); self.addCleanup(LV.end); self.addCleanup(LV.set_account, None)
        c = configuration(**env); c.start(); self.addCleanup(c.stop)        # the configuration of the WHOLE run
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.farm.input_blocked = input_blocked_reason
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        self.assertEqual(w.farm.mode.currentData(), "smart_patrol"); w.farm.watching.setChecked(True)
        p = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); kb = p.start(); self.addCleanup(p.stop)
        w.farm.start_farm()
        shown = self.warned.call_args[0][0]                                 # the lab verification's refusal
        self.assertTrue(shown.startswith("Smart Patrol cannot send game input here: "), shown)
        self.assertTrue(shown.endswith("No input is sent."), shown)
        self.assertIsNone(w.farm.loop); self.assertEqual(self.guards, []); kb.assert_not_called()
        return w

    def frames(self):
        return list((self.d / "farm_runs").glob("*/frames/*.jpg"))

    def test_development_and_lab_record_a_walk_run_as_before(self):
        w = self.walk()
        self.assertTrue(w.farm.recorder.active)
        self.assertTrue(pump(lambda: len(self.frames()) >= 2, 10))
        self.assertTrue(list((self.d / "farm_runs").glob("*/trace.jsonl")))
        w.stop()

    def test_release_writes_nothing(self):
        w = self.release_start(**{R: "1"})                                  # F-13 (D9): the release Start, refused
        pump(lambda: False, 1.5)                                            # the capture goes on; the UI keeps polling
        self.assertIsNone(w.farm.loop); self.assertFalse(w.farm.recorder.active)
        w.stop()
        for folder in ("farm_runs", "alerts", "diagnostics", "rb8_sessions"):
            self.assertFalse((self.d / folder).exists(), folder)            # no folder, no trace, no frame

    def test_development_switching_recording_off_mid_run_ends_the_recording(self):
        w = self.walk()                                                     # development / lab: records as before
        self.assertTrue(w.farm.recorder.active)
        self.assertTrue(pump(lambda: len(self.frames()) >= 2, 10))
        w.settings_model.set("diagnostic_recording", False)                 # switched off while it runs
        self.assertTrue(pump(lambda: not w.farm.recorder.active, 5))
        n = len(self.frames()); pump(lambda: False, 0.8)
        self.assertEqual(len(self.frames()), n)                             # nothing more is written
        self.assertTrue(w.farm.loop.snapshot().running)                     # the run itself is not affected
        w.stop()

    def test_release_with_every_recording_variable_set_still_writes_nothing(self):
        """Every recording variable at once, in the release configuration -> nothing on disk."""
        from msbot.ui.main_window import MainWindow
        diag = self.d / "diag_by_variable"
        w = self.release_start(**{R: "1", **every_recording_variable(diag)})   # F-13 (D9): the release Start
        self.assertFalse(w.settings_model.diagnostic_recording); self.assertFalse(w.farm.recorder.active)
        self.assertIsNone(w.worker._diag)                                   # the every-frame recorder did not start
        MainWindow._sync_smart_patrol_dry(w); self.assertIsNone(w.sp_dry)   # the decision log did not start
        with mock.patch("msbot.ui.qt_requests.QMessageBox"):
            self.assertIsNotNone(w.diagnostics())                           # the start-up checks run; no snapshot
        w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        w.farm.on_lie_detector(w.worker.latest().image, 0.99, (10, 10))     # the stop and the alarm; no screenshot
        w.farm.alarm.assert_called_once(); self.assertIsNone(w.farm.loop)  # nothing ran (refused at Start)
        pump(lambda: False, 0.5)
        w.stop()
        self.assertFalse(diag.exists())
        for folder in ("farm_runs", "alerts", "diagnostics", "rb8_sessions", "smart_patrol_runs"):
            self.assertFalse((self.d / folder).exists(), folder)


class TestReleaseCannotRecord(_Base):
    """Customer / release: recording cannot be switched on at all (the user's V1 decision of 2026-12-07)."""

    def test_nothing_switches_recording_on(self):
        with configuration(**{R: "1"}):
            with self.assertRaises(PermissionError):
                SettingsModel(diagnostic_recording=True)                    # not as a start value
            m = SettingsModel(diagnostic_recording=release.recording_default())
            for source in (None, "page", object(), True, "consent"):        # no caller, widget or token can
                with self.assertRaises(PermissionError):
                    m.set("diagnostic_recording", True, source=source)
                self.assertFalse(m.diagnostic_recording)
            self.assertFalse(m.set("diagnostic_recording", False))          # off stays off (no change)
        with configuration():                                               # development / lab: unrestricted, as before
            m = SettingsModel(diagnostic_recording=True); m.set("diagnostic_recording", False)
            self.assertTrue(m.set("diagnostic_recording", True)); self.assertTrue(m.diagnostic_recording)

    def test_a_frozen_build_is_release_whatever_the_environment_says(self):
        env = {R: "0", **every_recording_variable(self.d / "x")}
        self.assertTrue(release.is_release(env, frozen=True))
        self.assertFalse(release.recording_default(env, frozen=True))
        self.assertFalse(release.env_recorders_allowed(env, frozen=True))
        self.assertFalse(release.may_write_screen_images(env, frozen=True))
        self.assertTrue(release.env_recorders_allowed({}, frozen=False))    # development / lab keeps its recorders
        self.assertTrue(release.may_write_screen_images({}, frozen=False))

    def test_a_saved_file_cannot_switch_recording_on(self):
        app_settings = self.store.load_app(); app_settings["diagnostic_recording"] = True
        self.store.save_app(app_settings)                                   # as if someone had edited the file
        with configuration(**{R: "1"}):
            w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
            self.assertFalse(w.settings_model.diagnostic_recording); self.assertFalse(w.farm.recording_consent())

    def test_the_page_cannot_switch_recording_on(self):
        from msbot.ui.command_bridge import CommandBridge
        self.assertNotIn("diagnostic_recording", CommandBridge.SETTINGS)

    def test_no_consent_path_exists(self):
        """V1 ships no consent control (the user's decision of 2026-12-07): the R2 consent service and its token are
        gone, and no module in msbot or rb8 names them or imports msbot.consent."""
        import ast
        root = Path(release.__file__).resolve().parents[1]
        self.assertFalse((root / "msbot" / "consent.py").exists())
        files = {str(f.relative_to(root)).replace(os.sep, "/"): f
                 for folder in ("msbot", "rb8") for f in (root / folder).rglob("*.py")}

        def imports_consent(rel, tree):
            package = rel[:-3].split("/")[:-1]                     # msbot/ui/x.py -> ["msbot", "ui"]
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = ".".join(package[:len(package) - node.level + 1] if node.level else [])
                    mod = ".".join(p for p in (base, node.module or "") if p)
                    names = [mod] + [f"{mod}.{a.name}" for a in node.names]
                else:
                    continue
                if any(n == "msbot.consent" or n.startswith("msbot.consent.") for n in names):
                    return True
            return False
        names = ("USER_CONSENT", "ConsentService", "may_enable_recording", "msbot.consent")
        users = sorted(rel for rel, f in files.items()
                       if imports_consent(rel, ast.parse(f.read_text(encoding="utf-8")))
                       or any(n in f.read_text(encoding="utf-8") for n in names))
        self.assertEqual(users, [])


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

    def test_explicit_limits_bound_one_recording_in_ram_and_on_disk(self):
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
