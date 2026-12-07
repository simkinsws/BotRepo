"""V1 release rule (the user's decision of 2026-12-07) - OFFLINE: synthetic frames, temporary folders, fake panels; no
game, no window capture, no input.

Customer / release configuration (a frozen build, or MSBOT_RELEASE=1 from source): NO screen image - frame, crop,
screenshot, evidence picture or video - is ever written to disk, by any writer, whatever a setting, saved file or
environment variable says (msbot.release.may_write_screen_images). Each writer refuses at its own write point:
  the start-up-check snapshot (msbot.diagnostics.save_snapshot, and MainWindow.diagnostics that calls it),
  the farm-run recorder (msbot.farm.recorder.FarmRecorder),
  the Lie Detector screenshot (FarmPanel.on_lie_detector - the stop, the alarm and the push still happen),
  the R-B8 session recorder and its evidence frames (rb8.diagnostics.Recorder / Diagnostics.start, MainWindow._sync_rb8;
  the app's Smart Patrol run asks it for the TEXT measurements only, which never contain an image),
  the every-frame recorder (msbot.diag_record.DiagRecorder).
Every release case runs twice: MSBOT_RELEASE=1 from source, and a simulated frozen build with MSBOT_RELEASE=0. Both set
every recording variable and feed the writers a "recording on" setting where they take one. cv2.imwrite / imencode /
VideoWriter are spied, and the output folder must stay EMPTY (no file, no folder).
Development / lab (a checkout run from source): the same writers write exactly as before - the same files, and image
bytes equal to an independent encoding with the same parameters.
Calibration that the user saves explicitly (character head, name tag and monster templates) and the map-title
calibration are local settings, allowed by the user's decision, and are not covered here."""
import ast
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import msbot.perception.monsters  # noqa: E402,F401  (everything R-B8 imports, before a frozen flag is simulated)
import msbot.perception.native_match  # noqa: E402,F401
import rb8.diagnostics as RD  # noqa: E402
from msbot import diag_record, diagnostics, release  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.farm.loop import FarmStatus  # noqa: E402
from msbot.farm.recorder import FarmRecorder  # noqa: E402
from msbot.observation import CaptureStatus, Observation  # noqa: E402
from msbot.settings_model import SettingsModel  # noqa: E402
from msbot.ui.farm_panel import FarmPanel  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402

IMG = np.random.default_rng(7).integers(0, 256, (60, 80, 3), dtype=np.uint8)
OBS = Observation(frame_id=1, t=0.5, capture=CaptureStatus.OK)
VARS = ("MSBOT_DIAGNOSTIC_RECORDING", "MSBOT_DIAG_RECORD", "MSBOT_DIAG_RECORD_MAX", "MSBOT_RB8_EVIDENCE",
        "MSBOT_SMART_PATROL_DRY")
RELEASE_KINDS = ("release switch", "frozen build")
# The screen-image writers of the program and the one rule each asks (a new writer must be added here on purpose).
WRITERS = {"msbot/diagnostics.py": "may_write_screen_images", "msbot/diag_record.py": "may_write_screen_images",
           "msbot/farm/recorder.py": "may_write_screen_images", "msbot/ui/farm_panel.py": "may_write_screen_images",
           "rb8/diagnostics.py": "_may_record"}


@contextlib.contextmanager
def configuration(kind, diag_dir=None):
    """'development': a checkout run from source, no recording variable. 'release switch': MSBOT_RELEASE=1 from
    source. 'frozen build': a simulated frozen build that MSBOT_RELEASE=0 cannot turn into a development one. Both
    release kinds also set every recording variable, all asking for a recording."""
    env = {k: v for k, v in os.environ.items() if k not in (release.RELEASE_ENV,) + VARS}
    if kind != "development":
        env.update({release.RELEASE_ENV: "1" if kind == "release switch" else "0", "MSBOT_DIAGNOSTIC_RECORDING": "1",
                    "MSBOT_DIAG_RECORD": str(diag_dir or Path(tempfile.gettempdir()) / "msbot-never-created"),
                    "MSBOT_DIAG_RECORD_MAX": "5", "MSBOT_RB8_EVIDENCE": "1", "MSBOT_SMART_PATROL_DRY": "1"})
    with mock.patch.dict(os.environ, env, clear=True):
        if kind == "frozen build":
            with mock.patch.object(sys, "frozen", True, create=True):
                yield
        else:
            yield


@contextlib.contextmanager
def image_spy():
    """Every cv2.imwrite / imencode / VideoWriter call made inside (they still run)."""
    calls = {"imwrite": [], "imencode": [], "VideoWriter": []}
    real = {k: getattr(cv2, k) for k in calls}

    def spy(name):
        def f(*a, **k):
            calls[name].append(a)
            return real[name](*a, **k)
        return f
    with mock.patch.object(cv2, "imwrite", spy("imwrite")), mock.patch.object(cv2, "imencode", spy("imencode")), \
            mock.patch.object(cv2, "VideoWriter", spy("VideoWriter")):
        yield calls


def encoded(ext, img, params=()):
    ok, buf = cv2.imencode(ext, img, list(params))
    assert ok
    return buf.tobytes()


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)

    def root(self, name):
        d = self.t / name; d.mkdir(); return d

    def assertNothingWritten(self, root, calls, kind):
        self.assertEqual(sorted(str(p.relative_to(root)) for p in root.rglob("*")), [], kind)   # no file, no folder
        self.assertEqual(calls, {"imwrite": [], "imencode": [], "VideoWriter": []}, kind)


# ------------------------------------------------------------------------------------------------ the rule itself
class TestRule(unittest.TestCase):
    def test_one_predicate_per_configuration(self):
        self.assertTrue(release.may_write_screen_images({}, frozen=False))              # development / lab
        for env, frozen in (({}, True), ({release.RELEASE_ENV: "1"}, False), ({release.RELEASE_ENV: "0"}, True),
                            ({release.RELEASE_ENV: "0", **{v: "1" for v in VARS}}, True)):
            self.assertFalse(release.may_write_screen_images(env, frozen), (env, frozen))
            self.assertFalse(release.recording_default(env, frozen))
            self.assertEqual(release.recording_room(None, env, frozen), (False, release.NO_SCREEN_IMAGES))
        self.assertTrue(release.recording_default({}, frozen=False))
        self.assertFalse(release.recording_default({release.RECORDING_ENV: "0"}, frozen=False))  # the lab off switch
        self.assertEqual(release.recording_room(None, {}, frozen=False), (True, ""))

    def test_no_setting_or_settings_file_can_switch_recording_on_in_release(self):
        t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, t, True)
        store = ConfigStore(t); store.save_app({"window_title": "MapleStory", "diagnostic_recording": True})
        for kind in RELEASE_KINDS:
            with configuration(kind):
                saved = store.load_app()["diagnostic_recording"]
                with self.assertRaises(PermissionError):
                    SettingsModel(diagnostic_recording=saved)
                m = SettingsModel(diagnostic_recording=release.recording_default())
                self.assertFalse(m.diagnostic_recording)
                for source in (None, "page", object(), True):
                    with self.assertRaises(PermissionError):
                        m.set("diagnostic_recording", True, source=source)
                self.assertFalse(m.diagnostic_recording)

    def test_every_screen_image_writer_asks_the_rule(self):
        """A tripwire: the modules of msbot and rb8 that call cv2.imwrite or cv2.VideoWriter are exactly WRITERS, and
        each names the rule. (Calibration templates and map titles are saved through cv2.imencode as explicit user
        settings, allowed by the user's decision of 2026-12-07.)"""
        root = release.SOURCE_ROOT
        users = {}
        for folder in ("msbot", "rb8"):
            for f in (root / folder).rglob("*.py"):
                rel = str(f.relative_to(root)).replace(os.sep, "/")
                if "/tests/" in rel:
                    continue
                text = f.read_text(encoding="utf-8")
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                            and node.func.attr in ("imwrite", "VideoWriter"):
                        users[rel] = text
        self.assertEqual(sorted(users), sorted(WRITERS))
        for rel, rule in WRITERS.items():
            self.assertIn(rule, users[rel], rel)


# ------------------------------------------------------------------------------------- the start-up-check snapshot
class TestStartupSnapshot(_Tmp):
    def test_release_writes_no_snapshot(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind)
            with configuration(kind), image_spy() as calls:
                self.assertIsNone(diagnostics.save_snapshot(root / "diagnostics", IMG, OBS, []))
            self.assertNothingWritten(root, calls, kind)

    def test_release_window_runs_the_checks_and_saves_nothing_even_with_recording_forced_on(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind)
            fake = mock.Mock(); fake.worker.latest.return_value = SimpleNamespace(image=IMG, obs=OBS)
            fake.store.root = root; fake.settings_model.diagnostic_recording = True        # a forged "on"
            with configuration(kind), image_spy() as calls, mock.patch("msbot.ui.main_window.P") as prompts:
                checks = MainWindow.diagnostics(fake)
            self.assertTrue(checks)                                                        # the checks still run
            self.assertIn("No snapshot was saved", prompts.info.call_args[0][1])          # P.info(title, text, parent)
            self.assertNothingWritten(root, calls, kind)

    def test_development_saves_the_snapshot_as_before(self):
        root = self.root("dev")
        with configuration("development"), image_spy() as calls:
            folder = diagnostics.save_snapshot(root / "diagnostics", IMG, OBS, [])
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["frame.png", "observation.json"])
        self.assertEqual((folder / "frame.png").read_bytes(), encoded(".png", IMG))
        self.assertEqual(len(calls["imwrite"]), 1); self.assertEqual(len(calls["imwrite"][0]), 2)   # no parameters
        self.assertEqual(json.loads((folder / "observation.json").read_text("utf-8"))["checks"], [])


# ------------------------------------------------------------------------------------------- the farm-run recorder
class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class TestFarmRecorder(_Tmp):
    def feed(self, rec, clk, n):
        st = FarmStatus(state="WAIT", reason="x", attempted="-")
        saved = 0
        for _ in range(n):
            saved += rec.feed(IMG, OBS, st); clk.t += 0.25
        return saved

    def test_release_never_records(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind); clk = _Clock()
            with configuration(kind), image_spy() as calls:
                rec = FarmRecorder(root / "farm_runs", period_s=0.2, clock=clk); rec.start()
                self.assertFalse(rec.active)
                self.assertEqual(self.feed(rec, clk, 3), 0)
                rec.stop()
            self.assertNothingWritten(root, calls, kind)

    def test_a_recording_that_meets_the_release_configuration_stops_without_writing(self):
        root = self.root("flip"); clk = _Clock()
        with configuration("development"):
            rec = FarmRecorder(root / "farm_runs", period_s=0.2, clock=clk); rec.start()
            self.assertEqual(self.feed(rec, clk, 1), 1)
        with configuration("release switch"), image_spy() as calls:
            self.assertEqual(self.feed(rec, clk, 3), 0)
        self.assertFalse(rec.active); self.assertEqual(calls["imwrite"], [])
        self.assertEqual(len(list(root.rglob("*.jpg"))), 1)

    def test_development_records_as_before(self):
        root = self.root("dev"); clk = _Clock()
        with configuration("development"), image_spy() as calls:
            rec = FarmRecorder(root / "farm_runs", period_s=0.2, clock=clk); rec.start()
            self.assertEqual(self.feed(rec, clk, 3), 3)
            folder = rec.dir; rec.stop()
        frames = sorted((folder / "frames").glob("*.jpg"))
        self.assertEqual([f.name for f in frames], ["000001.jpg", "000002.jpg", "000003.jpg"])
        want = encoded(".jpg", IMG, [cv2.IMWRITE_JPEG_QUALITY, 85])                 # no character: the whole frame
        self.assertTrue(all(f.read_bytes() == want for f in frames))
        self.assertEqual([c[2] for c in calls["imwrite"]], [[cv2.IMWRITE_JPEG_QUALITY, 85]] * 3)
        self.assertEqual(len((folder / "trace.jsonl").read_text("utf-8").splitlines()), 3)


# ------------------------------------------------------------------------------------- the Lie Detector screenshot
class TestLieDetectorScreenshot(_Tmp):
    def panel(self, root):
        fake = mock.Mock(); fake.main.store.root = root; fake.clock.return_value = 0.0
        fake.settings_model.alert_topic = "msbot-abcdef123456"
        fake.recording_consent.return_value = True                                  # a forged "recording on"
        return fake

    def test_release_alerts_and_stops_but_keeps_no_screenshot(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind); fake = self.panel(root)
            with configuration(kind), image_spy() as calls:
                FarmPanel.on_lie_detector(fake, IMG, 0.99, (5, 5))
            fake.stop_farm.assert_called_once(); fake.alarm.assert_called_once()           # the alert itself happens
            self.assertIn("Lie Detector", fake.push.call_args[0][1])
            self.assertNothingWritten(root, calls, kind)

    def test_development_keeps_the_screenshot_as_before(self):
        root = self.root("dev"); fake = self.panel(root)
        with configuration("development"), image_spy() as calls:
            FarmPanel.on_lie_detector(fake, IMG, 0.99, (5, 5))
        fake.alarm.assert_called_once(); fake.push.assert_called_once()
        shot, = (root / "alerts").glob("lie_detector_*.png")
        self.assertEqual(shot.read_bytes(), encoded(".png", IMG))
        self.assertEqual(len(calls["imwrite"]), 1); self.assertEqual(len(calls["imwrite"][0]), 2)


# ----------------------------------------------------------------------------- the R-B8 recorder and its evidence
def detections(rec):
    return sum(m["detections"] for m in rec.maps.values())


class TestRb8Recording(_Tmp):
    def run_diagnostics(self, record_dir, wait_for, **kw):
        """Diagnostics.start with an explicit record_dir and evidence on every frame; a missing catalog (R-B8 then
        shows nothing, as designed) - only the recording matters here."""
        cat = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, cat, True)
        d = RD.Diagnostics(cat / "no_catalog", cat / "cache")
        n = {"i": 0}

        def frame():
            n["i"] += 1
            return IMG, n["i"], time.monotonic(), 5.0
        d.start(frame, lambda: None, interval_s=0.02, record_dir=record_dir, evidence_every_s=1e-6, **kw)
        end = time.monotonic() + 10
        while not wait_for(d, n) and time.monotonic() < end:
            time.sleep(0.02)
        rec = d.recorder; d.stop()
        return rec, n["i"]

    def test_release_creates_no_recorder_and_writes_nothing(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind)
            with configuration(kind), image_spy() as calls:
                with self.assertRaises(PermissionError):
                    RD.Recorder(root / "rb8_sessions", evidence_every_s=1e-6)
                rec, frames = self.run_diagnostics(root / "rb8_sessions", lambda d, n: n["i"] >= 3)
            self.assertIsNone(rec); self.assertGreaterEqual(frames, 3)                     # R-B8 itself ran, in RAM
            self.assertNothingWritten(root, calls, kind)

    def test_a_recorder_that_meets_the_release_configuration_writes_no_evidence_frame(self):
        root = self.root("flip")
        with configuration("development"):
            rec = RD.Recorder(root / "rb8_sessions", evidence_every_s=1e-6)
        r = RD.Result(1, time.monotonic(), "999", "ok", 4, (), {}, 100.0)
        with configuration("frozen build"), image_spy() as calls:
            rec.detection(r, 5.0, IMG)
        self.assertEqual((rec.ev_n, calls["imwrite"]), (0, []))
        with configuration("development"):
            rec.close()
        self.assertEqual(list(root.rglob("*.jpg")), [])

    def test_development_records_measurements_and_evidence_as_before(self):
        root = self.root("dev")
        with configuration("development"), image_spy() as calls:
            rec, _ = self.run_diagnostics(root / "rb8_sessions",
                                          lambda d, n: d.recorder is not None and d.recorder.ev_n >= 2)
        folder, = (root / "rb8_sessions").iterdir()
        self.assertTrue((folder / "metrics.jsonl").is_file()); self.assertTrue((folder / "summary.json").is_file())
        ev = sorted((folder / "evidence").glob("ev_*.jpg")); self.assertGreaterEqual(len(ev), 2)
        want = encoded(".jpg", IMG, [cv2.IMWRITE_JPEG_QUALITY, 90])
        self.assertTrue(all(f.read_bytes() == want for f in ev))
        self.assertTrue(all(c[2] == [cv2.IMWRITE_JPEG_QUALITY, 90] for c in calls["imwrite"]))

    def test_text_only_writes_the_measurements_and_never_an_image_in_every_configuration(self):
        """F-13 completion A4 / B22: the app's Smart Patrol run asks for the TEXT measurements only (metrics.jsonl,
        summary.json) - also in release. Evidence on every frame is requested and must be ignored: before / after
        scan, no image file, no evidence folder, no cv2 image call."""
        for kind in RELEASE_KINDS + ("development",):
            root = self.root(kind)
            self.assertEqual(list(root.rglob("*")), [], kind)                           # before
            with configuration(kind), image_spy() as calls:
                rec, frames = self.run_diagnostics(root / "rb8", lambda d, n: d.recorder is not None
                                                   and detections(d.recorder) >= 3, record_text_only=True)
                direct = RD.Recorder(root / "direct", evidence_every_s=1e-6, text_only=True)
                direct.detection(RD.Result(1, time.monotonic(), "999", "ok", 4, (), {}, 100.0), 5.0, IMG)
                direct.close()
            self.assertIsNotNone(rec, kind); self.assertGreaterEqual(detections(rec), 3, kind)
            self.assertEqual((rec.ev_n, direct.ev_n, rec.ev_every, direct.ev_every), (0, 0, None, None), kind)
            files = sorted((p.parent.parent.name, p.name) for p in root.rglob("*") if p.is_file())
            self.assertEqual(files, [("direct", "metrics.jsonl"), ("direct", "summary.json"),
                                     ("rb8", "metrics.jsonl"), ("rb8", "summary.json")], kind)    # after
            self.assertEqual([p for p in root.rglob("*") if p.is_dir() and p.name == "evidence"], [], kind)
            self.assertEqual(calls, {"imwrite": [], "imencode": [], "VideoWriter": []}, kind)
            for f in root.rglob("*"):
                if f.is_file():
                    self.assertNotIn(f.suffix.lower(), (".jpg", ".jpeg", ".png", ".bmp", ".mp4", ".avi"), kind)
            lines = [json.loads(x) for x in next((root / "rb8").iterdir()).joinpath("metrics.jsonl")
                     .read_text(encoding="utf-8").splitlines()]
            self.assertTrue(lines and all(x.get("evidence") is None for x in lines if x["k"] == "det"), kind)

    def test_without_text_only_the_release_refusal_is_unchanged(self):
        for kind in RELEASE_KINDS:
            with configuration(kind):
                with self.assertRaises(PermissionError):
                    RD.Recorder(self.root(kind) / "rb8", evidence_every_s=None, text_only=False)

    def test_a_byte_limit_stops_the_metrics_file_with_one_line_and_says_so(self):
        root = self.root("cap")
        with configuration("frozen build"):
            rec = RD.Recorder(root / "rb8", limits={"bytes": 400}, text_only=True)
            for i in range(50):
                rec.note("x", {"i": i, "pad": "p" * 20})
            out = rec.close()
        text = (rec.dir / "metrics.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(x) for x in text.splitlines()]
        self.assertEqual(rows[-1], {"k": "truncated", "reason": "byte limit 400 reached"})
        self.assertEqual([r for r in rows if r["k"] == "truncated"], rows[-1:])           # once
        self.assertLessEqual(len(text.encode("utf-8")) - len(json.dumps(rows[-1])) - 1, 400)
        self.assertEqual(out["truncated"], "byte limit 400 reached")
        self.assertEqual(json.loads((rec.dir / "summary.json").read_text(encoding="utf-8"))["truncated"],
                         "byte limit 400 reached")

    def sync(self, root):
        fake = mock.Mock(); fake.rb8_active.return_value = True; fake.map_identity.return_value = None
        fake.engine = None; fake.worker = None; fake.rb8 = mock.Mock(running=False)
        fake.settings_model.diagnostic_recording = True                             # a forged "recording on"
        fake.profile.monster_interval_s = 0.2; fake.store.root = root
        MainWindow._sync_rb8(fake)
        return fake.rb8.start.call_args.kwargs

    def test_release_window_starts_r_b8_without_a_recording(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind)
            with configuration(kind):                                               # MSBOT_RB8_EVIDENCE=1 is set
                kw = self.sync(root)
            self.assertEqual((kw["record_dir"], kw["evidence_every_s"]), (None, None), kind)

    def test_development_window_records_as_before(self):
        root = self.root("dev")
        with configuration("development"):
            self.assertEqual(self.sync(root), {"interval_s": 0.2, "record_dir": root / "rb8_sessions",
                                               "evidence_every_s": None})
            with mock.patch.dict(os.environ, {"MSBOT_RB8_EVIDENCE": "1"}):          # the validation launcher
                self.assertEqual(self.sync(root)["evidence_every_s"], 2.0)


# -------------------------------------------------------------------------------------- the every-frame recorder
class TestEveryFrameRecorder(_Tmp):
    def frame(self, i):
        from msbot.capture import Frame
        return Frame(image=IMG, status=CaptureStatus.OK, detail="", t=1000.0 + i, frame_id=i)

    def test_release_never_records(self):
        for kind in RELEASE_KINDS:
            root = self.root(kind)
            with configuration(kind, diag_dir=root / "diag"), image_spy() as calls:
                self.assertIsNone(diag_record.DiagRecorder.from_env())              # MSBOT_DIAG_RECORD is set
                with self.assertRaises(PermissionError):
                    diag_record.DiagRecorder(root / "diag")
            self.assertNothingWritten(root, calls, kind)

    def test_a_recorder_that_meets_the_release_configuration_writes_no_frame(self):
        root = self.root("flip")
        with configuration("development"):
            rec = diag_record.DiagRecorder(root / "diag")
        with configuration("release switch"), image_spy() as calls:
            rec.write(self.frame(1), OBS)
        self.assertFalse(rec.ok); self.assertEqual(calls["imwrite"], [])
        self.assertEqual(list(root.rglob("*.jpg")), [])

    def test_development_records_as_before(self):
        root = self.root("dev")
        with configuration("development"), mock.patch.dict(os.environ, {diag_record.ENV: str(root / "diag")}), \
                image_spy() as calls:
            rec = diag_record.DiagRecorder.from_env()
            for i in range(3):
                rec.write(self.frame(i), OBS)
            rec.close()
        frames = sorted((root / "diag" / "frames").glob("*.jpg")); self.assertEqual(len(frames), 3)
        want = encoded(".jpg", IMG, [cv2.IMWRITE_JPEG_QUALITY, 85])
        self.assertTrue(all(f.read_bytes() == want for f in frames))
        self.assertEqual([c[2] for c in calls["imwrite"]], [[cv2.IMWRITE_JPEG_QUALITY, 85]] * 3)
        self.assertEqual(len((root / "diag" / "session.jsonl").read_text("utf-8").splitlines()), 4)


if __name__ == "__main__":
    unittest.main()
