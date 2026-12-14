"""Capture, configuration and engine integration tests (synthetic frames, fake windows, temp data folders)."""
import json
import logging
import shutil
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from msbot import capture as C
from msbot.config import ConfigStore, MonsterConfig, Profile, character_key, crop, profile_from_dict, validate
from msbot.diagnostics import save_snapshot, startup_checks
from msbot.engine import PerceptionEngine, VisionWorker
from msbot.observation import CaptureStatus, Status
from msbot.overlay import draw_observation
from tests import synthetic as S


class FakeApi:
    def __init__(self, image=None, size=(1366, 768)):
        self.windows = [(101, "MapleStory")]; self.minimized = False; self.fg = True
        self.size = size; self.image = S.scene() if image is None else image; self.fail = None; self.alive = {101}

    def find(self, t): return [w for w in self.windows if t.lower() in w[1].lower()]
    def exists(self, h): return h in self.alive
    def is_minimized(self, h): return self.minimized
    def is_foreground(self, h): return self.fg
    def client_rect(self, h): return (100, 50) + self.size

    def grab(self, bbox):
        if self.fail:
            raise OSError(self.fail)
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        return cv2.resize(self.image, (w, h)) if (w, h) != (1366, 768) else self.image.copy()


class TestCapture(unittest.TestCase):
    def test_window_states(self):
        api = FakeApi(); src = C.WindowSource("maplestory", api=api)
        f = src.grab(); self.assertEqual(f.status, CaptureStatus.OK); self.assertTrue(f.foreground)
        api.fg = False; f = src.grab()
        self.assertEqual(f.status, CaptureStatus.OK); self.assertIn("not in front", f.detail)
        api.minimized = True; self.assertEqual(src.grab().status, CaptureStatus.WINDOW_MINIMIZED); api.minimized = False
        api.size = (1280, 720); f = src.grab()
        self.assertEqual(f.status, CaptureStatus.WRONG_RESOLUTION); self.assertIn("1280x720", f.detail)
        api.size = (1366, 768); api.fail = "screen locked"
        self.assertEqual(src.grab().status, CaptureStatus.CAPTURE_FAILED); api.fail = None
        api.image = np.zeros((768, 1366, 3), np.uint8); self.assertEqual(src.grab().status, CaptureStatus.EMPTY_FRAME)

    def test_window_closed_then_reopened(self):
        api = FakeApi(); src = C.WindowSource("MapleStory", api=api)
        self.assertTrue(src.grab().ok)
        api.alive, api.windows = set(), []
        self.assertEqual(src.grab().status, CaptureStatus.WINDOW_NOT_FOUND)
        api.alive, api.windows = {202}, [(202, "MapleStory")]
        self.assertTrue(src.grab().ok); self.assertEqual(src.hwnd, 202)

    def test_file_source_and_scaling(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        cv2.imwrite(str(d / "a.png"), S.scene()); cv2.imwrite(str(d / "b.png"), cv2.resize(S.scene(), (1376, 776)))
        src = C.FileSource(d)
        self.assertTrue(src.grab().ok); self.assertEqual(src.grab().status, CaptureStatus.WRONG_RESOLUTION)
        f = C.FileSource(d / "b.png", scale_to_game=True).grab()
        self.assertTrue(f.ok); self.assertIn("scaled from 1376x776", f.source)
        ids = [C.FileSource(d).grab().frame_id for _ in range(3)]
        self.assertEqual(len(set(ids)), 3)                                   # every grab is a new frame id


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d)
        self.store = ConfigStore(self.d)

    def test_round_trip_with_templates(self):
        p = S.profile()
        self.store.save_profile(p)
        q, err = self.store.load_profile("test")
        self.assertIsNone(err)
        self.assertEqual(q.character, p.character); self.assertEqual(q.monsters, p.monsters)
        self.assertEqual(q.vitals, p.vitals); self.assertEqual(q.minimap, p.minimap)
        self.assertEqual(sorted(q.templates), sorted(p.templates))
        self.assertTrue(np.array_equal(q.template(character_key("left")), p.template(character_key("left"))))
        self.store.save_profile(q.without_template(character_key("left")))      # removed in UI -> file deleted
        self.assertFalse((self.d / "profiles/test/templates/character_left.png").exists())
        self.assertEqual(self.store.list_profiles(), ["test"])

    def test_corrupt_profile_is_kept_and_defaults_used(self):
        f = self.d / "profiles/bad/profile.json"; f.parent.mkdir(parents=True); f.write_text("{not json")
        p, err = self.store.load_profile("bad")
        self.assertIsInstance(p, Profile); self.assertIn("unreadable", err)
        self.assertTrue(list(f.parent.glob("profile.json.corrupt-*")))
        (self.d / "config.json").write_text("[[[")
        self.assertEqual(self.store.load_app()["window_title"], "MapleStory")

    def test_validation_and_unknown_fields(self):
        with self.assertRaises(ValueError):
            validate(Profile(name="bad/name"))
        with self.assertRaises(ValueError):
            validate(Profile(monsters=(MonsterConfig("a"), MonsterConfig("a"))))
        with self.assertRaises(ValueError):
            validate(replace(Profile(), vitals=replace(Profile().vitals, hp_rect=(10, 10, 5, 20))))
        with self.assertLogs("msbot.config", logging.WARNING):
            p = profile_from_dict({"name": "x", "character": {"threshold": 0.9, "future_field": 1}})
        self.assertEqual(p.character.threshold, 0.9)
        self.assertIsNone(crop(np.zeros((10, 10, 3), np.uint8), (20, 20, 30, 30)))


class Src:
    """Replays given frames through the real Frame construction."""

    def __init__(self, images):
        self.images = list(images)

    def grab(self):
        img = self.images.pop(0) if self.images else None
        if img is None:
            return C._frame(None, CaptureStatus.SOURCE_ENDED, "end")
        st, det = C.check_image(img)
        return C._frame(img, st, det, True, "test")

    def close(self):
        pass


class TestEngineIntegration(unittest.TestCase):
    def test_full_observation_on_a_synthetic_frame(self):
        char = (640, 400, "right")
        eng = PerceptionEngine(S.profile())
        src = Src([S.scene(char=char, hp=72, mp=31)] * 3)
        for _ in range(3):
            o = eng.process(src.grab())
        self.assertEqual(o.capture, CaptureStatus.OK)
        self.assertEqual(o.player_status, Status.OK); self.assertEqual(o.player.facing, "right")
        self.assertAlmostEqual(o.player.x, S.expected_player(char)[0], delta=1)
        self.assertEqual(o.monsters_status, Status.OK); self.assertEqual(len(o.monsters), 1)
        self.assertLessEqual(o.monsters_age_s, eng.profile.monster_interval_s)   # fresh or a labelled recent cache
        self.assertEqual(o.minimap_status, Status.OK); self.assertEqual(o.minimap.source, "auto")
        self.assertEqual(o.marker_status, Status.OK)
        self.assertAlmostEqual(o.hp.percent, 72, delta=1.5); self.assertAlmostEqual(o.mp.percent, 31, delta=1.5)
        self.assertTrue(all(c[1] in (True, None) for c in startup_checks(o)), startup_checks(o))
        self.assertTrue(startup_checks(o)[0][2].startswith("captured 1366x768"), startup_checks(o)[0])   # F10
        json.dumps(o.to_dict(), default=str)
        self.assertEqual(draw_observation(S.scene(), o).shape, (768, 1366, 3))

    def test_monster_cache_is_labelled_and_expires(self):
        clock = [100.0]
        eng = PerceptionEngine(replace(S.profile(), monster_interval_s=0.2))
        src = Src([S.scene()] * 3)
        f1 = src.grab(); f1.t = 100.0; o1 = eng.process(f1)
        f2 = src.grab(); f2.t = 100.1; o2 = eng.process(f2)
        self.assertTrue(o1.monsters_fresh); self.assertFalse(o2.monsters_fresh)
        self.assertEqual(o2.monsters_frame_id, f1.frame_id); self.assertAlmostEqual(o2.monsters_age_s, 0.1, places=3)
        self.assertEqual(o2.monsters, o1.monsters)
        f3 = src.grab(); f3.t = 100.25; o3 = eng.process(f3)
        self.assertTrue(o3.monsters_fresh); self.assertEqual(o3.monsters_frame_id, f3.frame_id)

    def test_invalid_capture_skips_perception_and_clears_cache(self):
        eng = PerceptionEngine(S.profile())
        eng.process(Src([S.scene()]).grab())
        bad = Src([cv2.resize(S.scene(), (1280, 720))]).grab()
        o = eng.process(bad)
        self.assertEqual(o.capture, CaptureStatus.WRONG_RESOLUTION)
        self.assertIsNone(o.player); self.assertEqual(o.player_status, Status.SKIPPED)
        self.assertEqual(o.monsters, ()); self.assertIsNone(eng._mon)

    def test_minimap_lock_acquire_verify_cover_and_release(self):
        eng = PerceptionEngine(S.profile())

        def at(img, t):
            f = Src([img]).grab(); f.t = t
            return eng.process(f)
        o = at(S.scene(), 10.0)
        self.assertEqual(o.minimap_status, Status.NOT_FOUND); self.assertIn("acquiring", o.minimap_detail)
        self.assertIsNone(o.marker)                                         # no position before the lock
        at(S.scene(), 10.1); o = at(S.scene(), 10.2)
        self.assertEqual(o.minimap.source, "auto"); locked = o.minimap.rect
        o = at(S.scene(marker=None), 10.3)                                   # marker gone, minimap still there
        self.assertEqual(o.minimap.source, "auto"); self.assertEqual(o.marker_status, Status.NOT_FOUND)
        covered = S.scene(); covered[0:240, 0:240] = (90, 90, 90)           # minimap covered by a window
        o = at(covered, 11.0)
        self.assertEqual(o.minimap.source, "previous"); self.assertAlmostEqual(o.minimap.age_s, 0.7, places=2)   # last verified at 10.3
        self.assertEqual(o.minimap.rect, locked)                             # same rectangle, labelled not verified
        with self.assertLogs("msbot.engine", logging.WARNING) as logs:
            o = at(covered, 12.5)
        self.assertEqual(o.minimap_status, Status.NOT_FOUND); self.assertIn("released", logs.output[0])

    def test_minimap_never_switches_silently_between_nested_rectangles(self):
        # regression: per-frame detection picked different nested frame lines on real frames; once locked, a frame
        # whose own best detection is a DIFFERENT rectangle must still report the locked one (verified by its edges)
        from msbot.perception import minimap as M
        eng = PerceptionEngine(S.profile())
        for i in range(3):
            o = eng.process(Src([S.scene()]).grab())
        locked = o.minimap.rect
        from unittest import mock
        with mock.patch.object(M, "find_minimap_rect", return_value=((4, 4, 225, 225), "outer")):
            o = eng.process(Src([S.scene()]).grab())
        self.assertEqual(o.minimap.rect, locked); self.assertEqual(o.minimap.source, "auto")

    def test_manual_minimap_mode(self):
        prof = S.profile(); prof = replace(prof, minimap=replace(prof.minimap, mode="manual", manual_rect=S.MAP_RECT))
        o = PerceptionEngine(prof).process(Src([S.scene(marker=(30, 50))]).grab())
        self.assertEqual(o.minimap.source, "manual"); self.assertEqual(o.marker, (30.0, 50.0))
        prof2 = replace(prof, minimap=replace(prof.minimap, manual_rect=None))
        self.assertEqual(PerceptionEngine(prof2).process(Src([S.scene()]).grab()).minimap_status, Status.NOT_CONFIGURED)

    def test_one_failing_detector_does_not_stop_the_others(self):
        from unittest import mock
        with mock.patch("msbot.engine.detect_monsters", side_effect=RuntimeError("boom")), \
                self.assertLogs("msbot.engine", logging.ERROR):
            o = PerceptionEngine(S.profile()).process(Src([S.scene()]).grab())
        self.assertEqual(o.monsters_status, Status.ERROR); self.assertIn("boom", o.monsters_detail)
        self.assertEqual(o.player_status, Status.OK); self.assertEqual(o.hp_status, Status.OK)

    def test_profile_swap_discards_old_detections(self):
        eng = PerceptionEngine(S.profile())
        eng.process(Src([S.scene()]).grab())
        eng.set_profile(S.profile(monsters=()))
        o = eng.process(Src([S.scene()]).grab())
        self.assertEqual(o.monsters, ()); self.assertEqual(o.monsters_status, Status.NOT_CONFIGURED)

    def test_worker_thread_publishes_logs_changes_and_stops(self):
        frames = [S.scene()] * 5 + [S.scene(char=None)] * 5
        w = VisionWorker(Src(frames), PerceptionEngine(S.profile()), max_fps=200, draw=draw_observation)
        with self.assertLogs("msbot.engine", logging.INFO) as logs:
            w.start(); end = time.monotonic() + 10
            while w.running and time.monotonic() < end:
                time.sleep(0.01)
        self.assertFalse(w.running)
        txt = "\n".join(logs.output)
        self.assertIn("CHARACTER_RECOGNITION OK", txt); self.assertIn("CHARACTER_RECOGNITION NOT_FOUND", txt)
        self.assertEqual(txt.count("CHARACTER_RECOGNITION"), 3)          # logged on change only: OK, NOT_FOUND,
        self.assertIn("CHARACTER_RECOGNITION SKIPPED", txt)                # then SKIPPED when the source ended
        self.assertEqual(w.latest().obs.capture, CaptureStatus.SOURCE_ENDED)

    def test_snapshot(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d)
        o = PerceptionEngine(S.profile()).process(Src([S.scene()]).grab())
        out = save_snapshot(d, S.scene(), o, startup_checks(o))
        self.assertTrue((out / "frame.png").exists())
        self.assertEqual(json.loads((out / "observation.json").read_text())["observation"]["player_status"], "OK")


# 0.1.7 Classic compatibility: a 1366x768 fake game window identifies the Classic client (msbot.client keeps it in a
# process global); later test modules start with the identification found before this one (the combat data and the
# session EXP rules follow the identified client)
_CLIENT = []


def setUpModule():
    from msbot import client
    _CLIENT.append((client.measured(), client.manual()))


def tearDownModule():
    from msbot import client
    client.observe(_CLIENT[-1][0]); client.set_manual(_CLIENT[-1][1])


if __name__ == "__main__":
    unittest.main()


class TestFastSearchSafety(unittest.TestCase):
    def test_engine_switches_the_fast_search_off_when_it_misses(self):
        # force the fast (pre-pass) search to miss, as the old half-resolution pass did on sharp live sprites
        from unittest import mock
        import msbot.perception.monsters as PM
        real = PM.find
        eng = PerceptionEngine(S.profile())
        with mock.patch.object(PM, "find", side_effect=lambda *a, gray=None, **k: [] if gray is not None else real(*a, **k)),                 self.assertLogs("msbot.engine", logging.WARNING) as logs:
            o = eng.process(Src([S.scene()]).grab())
        self.assertFalse(eng.coarse_ok); self.assertIn("using the full search", logs.output[0])
        self.assertEqual(len(o.monsters), 1)                 # the exact result was used on that same frame


class TestWindowChoice(unittest.TestCase):
    def test_exact_game_title_beats_a_browser_tab(self):
        api = FakeApi()
        api.windows = [(7, "MapleStory Classic Bowman Guide - Microsoft Edge"), (101, "MapleStory")]
        api.alive = {7, 101}
        src = C.WindowSource("MapleStory", api=api)
        with self.assertLogs("msbot.capture", logging.WARNING) as logs:
            self.assertTrue(src.grab().ok)
        self.assertEqual(src.hwnd, 101); self.assertIn("Bowman Guide", logs.output[0])
