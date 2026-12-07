"""The game client rule (msbot.client, user 2026-12-07): automatic identification by the game window's client size
(800x600 Cosmic, 1366x768 Classic), a manual fallback, the lab launcher's forcing - and nothing of it touches game
input or its authorization. Offline: fake windows, synthetic frames, temp data folders; no game, no input."""
import ast
import json
import os
import shutil
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2

from msbot import capture as C
from msbot import client, maplib, release
from msbot.config import UNKNOWN_MAP_ID, ConfigStore, game_sizes
from msbot.engine import PerceptionEngine
from msbot.observation import CaptureStatus
from msbot.settings_model import SPEC, SettingsModel
from tests import synthetic as S

ROOT = Path(__file__).resolve().parents[1]
LAB_IDS = {"zombie_rec_a", "zombie_rec_b", "pig_face_0", "pig_face_1"}     # the Cosmic-validated library entries


def reset():
    client.observe(None); client.set_manual(client.AUTO)


class Base(unittest.TestCase):
    """No lab launcher, no window measured, Automatic - restored after every test (the state is per process)."""

    def setUp(self):
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        os.environ.pop("MSBOT_LAB", None); os.environ.pop(release.RELEASE_ENV, None)
        reset(); self.addCleanup(reset)


class TestResolution(Base):
    def test_automatic_by_window_size(self):
        self.assertIsNone(client.client()); self.assertIsNone(client.source())
        self.assertEqual(client.variant(), "classic")                       # unknown: today's Classic behaviour
        client.observe((800, 600))
        self.assertEqual((client.client(), client.source(), client.variant()), ("cosmic", "automatic", "cosmic"))
        client.observe((1366, 768))
        self.assertEqual((client.client(), client.source(), client.variant()), ("classic", "automatic", "classic"))
        for other in ((1024, 768), (1280, 720), (801, 600), None):
            client.observe(other)
            self.assertIsNone(client.client(), other); self.assertIsNone(client.source(), other)
            self.assertEqual(client.variant(), "classic", other); self.assertFalse(client.is_cosmic(), other)

    def test_manual_beats_automatic(self):
        client.observe((1366, 768)); client.set_manual("cosmic")
        self.assertEqual((client.client(), client.source()), ("cosmic", "manual"))
        client.observe((800, 600)); client.set_manual("classic")
        self.assertEqual((client.client(), client.source()), ("classic", "manual"))
        client.observe(None)
        self.assertEqual(client.client(), "classic")                         # manual holds without a window
        client.set_manual("auto"); self.assertIsNone(client.client())
        client.observe((800, 600)); self.assertEqual(client.client(), "cosmic")
        with self.assertRaises(ValueError):
            client.set_manual("Cosmic")
        self.assertEqual(client.manual(), "auto")

    def test_lab_launcher_forces_cosmic_through_one_function(self):
        client.observe((1366, 768)); client.set_manual("classic")
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            self.assertEqual((client.client(), client.source(), client.variant()), ("cosmic", "lab", "cosmic"))
        self.assertEqual(client.client(), "classic")
        with mock.patch.object(release, "lab_mode", return_value=True) as lab:  # the forcing reads release.lab_mode only
            self.assertEqual(client.client(), "cosmic"); lab.assert_called()
        with mock.patch.object(release, "lab_mode", return_value=False), mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            self.assertEqual(client.client(), "classic")

    def test_an_installed_build_is_never_forced_by_the_lab_variable(self):
        client.observe((1366, 768))
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1", release.RELEASE_ENV: "1"}):
            self.assertEqual((client.client(), client.source()), ("classic", "automatic"))
            client.observe((800, 600)); self.assertEqual((client.client(), client.source()), ("cosmic", "automatic"))

    def test_describe(self):
        client.observe((800, 600))
        self.assertEqual(client.describe(), {"client": "cosmic", "source": "automatic", "choice": "auto",
                                             "size": [800, 600], "variant": "cosmic", "label": "Cosmic"})
        client.observe(None)
        self.assertEqual(client.describe(), {"client": None, "source": None, "choice": "auto", "size": None,
                                             "variant": "classic", "label": "Not identified yet"})

    def test_cheap_enough_per_frame(self):
        client.observe((800, 600)); t = time.perf_counter()
        for _ in range(2000):
            client.variant()
        self.assertLess((time.perf_counter() - t) / 2000, 0.0005)            # far below a frame (~30 ms)


class FakeApi:
    def __init__(self, size):
        self.size, self.minimized, self.windows = size, False, [(101, "MapleStory")]

    def find(self, t): return list(self.windows)
    def exists(self, h): return bool(self.windows)
    def is_minimized(self, h): return self.minimized
    def is_foreground(self, h): return True
    def client_rect(self, h): return (0, 0) + tuple(self.size)
    def grab(self, bbox): return cv2.resize(S.scene(), (bbox[2] - bbox[0], bbox[3] - bbox[1]))


class TestCaptureMeasures(Base):
    def test_the_capture_layer_reports_the_client_size(self):
        api = FakeApi((800, 600)); src = C.WindowSource("MapleStory", api=api)
        self.assertTrue(src.grab().ok); self.assertEqual(client.measured(), (800, 600))
        self.assertEqual(client.client(), "cosmic")
        api.minimized = True; src.grab(); self.assertEqual(client.client(), "cosmic")     # same window, minimized
        api.minimized = False; api.size = (1366, 768)
        self.assertTrue(src.grab().ok); self.assertEqual(client.client(), "classic")
        api.size = (1280, 720)
        self.assertEqual(src.grab().status, CaptureStatus.WRONG_RESOLUTION); self.assertIsNone(client.client())
        api.size = (1366, 768); src.grab(); api.windows = []
        self.assertEqual(src.grab().status, CaptureStatus.WINDOW_NOT_FOUND); self.assertIsNone(client.client())

    def test_both_sizes_are_accepted_everywhere(self):
        self.assertEqual(game_sizes(), [(1366, 768), (800, 600)])
        for size in ((800, 600), (1366, 768)):
            self.assertEqual(C.check_image(cv2.resize(S.scene(), size))[0], CaptureStatus.OK, size)

    def test_a_file_source_never_identifies_a_client(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        cv2.imwrite(str(d / "a.png"), cv2.resize(S.scene(), (800, 600)))
        self.assertTrue(C.FileSource(d).grab().ok); self.assertIsNone(client.client())


class TestReaders(Base):
    """The VARIANT readers follow client(): the marker style and the minimap titles. The lab library entries and the
    species merge stay with the lab rule."""

    def frame(self, img):
        st, det = C.check_image(img)
        return C.Frame(img, st, det, time.monotonic(), 1, True, "test")

    def style(self):
        eng = PerceptionEngine(S.profile())
        for _ in range(3):                                                    # the minimap lock needs a few frames
            o = eng.process(self.frame(S.scene()))
        return o.minimap.marker_style

    def test_marker_style(self):
        for manual, style in (("auto", "classic"), ("cosmic", "cosmic"), ("classic", "classic")):
            client.set_manual(manual)
            self.assertEqual(self.style(), style, manual)
        client.set_manual("auto"); client.observe((800, 600))                 # an 800x600 window was measured
        self.assertEqual(self.style(), "cosmic")

    def test_species_merge_stays_a_lab_rule(self):
        """Left as LAB (lead, 2026-12-07: the lab rule keeps selecting the lab library); listed in the report."""
        def names():
            eng = PerceptionEngine(replace(S.profile(), name=UNKNOWN_MAP_ID))
            return {m.name for m in eng.process(self.frame(S.scene())).monsters}
        client.set_manual("cosmic"); client.observe((800, 600))
        self.assertEqual(names(), {"snail"})                                  # Cosmic identified, no lab: unchanged
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            self.assertEqual(names(), {"monster"})                            # the lab launcher: as before

    def test_titles_follow_the_client_after_loading(self):
        packs = {p.id: p for p in maplib.load_packs()}                       # loaded before any window
        hhg = packs["henesys_hunting_ground_1"]; fow = packs["forest_of_wisdom"]
        classic = cv2.imread(str(maplib.MAPS_DIR / "henesys_hunting_ground_1" / "title.png"))
        cosmic = cv2.imread(str(maplib.LAB_TITLES / "henesys_hunting_ground_1.png"))
        self.assertTrue((hhg.title == classic).all()); self.assertIsNotNone(fow.title)
        client.observe((800, 600))
        self.assertTrue((hhg.title == cosmic).all()); self.assertIsNone(fow.title)    # no Cosmic title: not confirmed
        client.observe((1366, 768)); self.assertTrue((hhg.title == classic).all())
        client.set_manual("cosmic"); self.assertTrue((hhg.title == cosmic).all())

    def test_a_pack_loaded_by_the_lab_launcher_keeps_the_cosmic_title(self):
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            hhg = {p.id: p for p in maplib.load_packs()}["henesys_hunting_ground_1"]
        cosmic = cv2.imread(str(maplib.LAB_TITLES / "henesys_hunting_ground_1.png"))
        client.observe((1366, 768)); self.assertTrue((hhg.title == cosmic).all())

    def test_lab_library_entries_stay_a_lab_rule(self):
        """The lab-only library entries follow the lab rule, not the client (lead, 2026-12-07)."""
        for setup in (lambda: None, lambda: client.observe((1366, 768)), lambda: client.observe((800, 600)),
                      lambda: client.set_manual("cosmic")):
            reset(); setup()
            names = {m.name for m in maplib.unknown_pack().monsters}
            self.assertFalse(names & LAB_IDS); self.assertEqual(len(names), 15)
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            self.assertTrue(LAB_IDS <= {m.name for m in maplib.unknown_pack().monsters})


class TestSetting(Base):
    def setUp(self):
        super().setUp()
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)

    def saved(self):
        return json.loads((self.store.root / "config.json").read_text(encoding="utf-8"))

    def test_saved_with_the_other_settings_and_restored(self):
        self.store.save_app({"window_title": "MapleStory", "active_profile": "x", "ntfy_topic": "t"})
        client.save(self.store, "cosmic")
        self.assertEqual(self.saved(), {"window_title": "MapleStory", "active_profile": "x", "ntfy_topic": "t",
                                        "game_client": "cosmic"})
        reset(); self.assertEqual(client.load(self.store), "cosmic"); self.assertEqual(client.client(), "cosmic")
        client.save(self.store, "auto"); reset(); self.assertEqual(client.load(self.store), "auto")
        with self.assertRaises(ValueError):
            client.save(self.store, "cosmic 800x600")

    def test_an_older_copy_of_the_settings_never_undoes_the_choice(self):
        stale = self.store.load_app()                                        # e.g. the controller's copy from its start
        client.save(self.store, "classic")
        self.store.save_app(dict(stale, window_title="Other"))
        self.assertEqual(self.saved()["game_client"], "classic"); self.assertEqual(self.saved()["window_title"], "Other")
        self.store.save_app(dict(stale, game_client="cosmic"))
        self.assertEqual(self.saved()["game_client"], "classic")
        with self.assertRaises(KeyError):
            self.store.set_app_value("window_title", "x")

    def test_a_broken_value_falls_back_to_automatic(self):
        (self.store.root / "config.json").write_text(json.dumps({"game_client": "800x600"}), encoding="utf-8")
        with self.assertLogs("msbot.client", "WARNING"):
            self.assertEqual(client.load(self.store), "auto")
        self.assertEqual(self.store.load_app()["window_title"], "MapleStory")    # missing keys: defaults, as before

    def test_settings_model_binding(self):
        self.assertEqual({v for v in ("auto", "cosmic", "classic", "x", None, "") if SPEC["game_client"][0](v)},
                         set(client.CHOICES))
        self.assertEqual(SPEC["game_client"][1], client.AUTO)
        client.save(self.store, "classic"); reset()
        m = SettingsModel(); client.bind(m, self.store)
        self.assertEqual(m.game_client, "classic"); self.assertEqual(client.manual(), "classic")
        self.assertTrue(m.set("game_client", "cosmic"))                          # a page command / widget change
        self.assertEqual(self.saved()["game_client"], "cosmic"); self.assertEqual(client.client(), "cosmic")
        with self.assertRaises(ValueError):
            m.set("game_client", "Cosmic")
        self.assertEqual(self.saved()["game_client"], "cosmic")


class TestInputUntouched(Base):
    """The client rule decides how the game looks, never whether keys may be sent."""

    def test_no_input_module_reads_the_client(self):
        for f in ("msbot/farm/input.py", "msbot/farm/release_guard.py"):
            s = (ROOT / f).read_text(encoding="utf-8")
            self.assertNotIn("client as game_client", s, f); self.assertNotIn("msbot.client", s, f)
            self.assertNotIn("from .. import client", s, f)
        tree = ast.parse((ROOT / "msbot/client.py").read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):                                 # "from .config import" / "from . import x"
                imported |= {n.module} if n.module else {a.name for a in n.names}
        self.assertEqual(imported, {"logging", "release", "config"})          # nothing of input, gates or the UI

    def test_cosmic_identified_without_the_lab_still_refuses_input(self):
        from msbot.farm import input as inp
        client.observe((800, 600)); client.set_manual("cosmic")
        self.assertEqual(client.client(), "cosmic")
        with mock.patch.object(inp.sys, "platform", "win32"):
            self.assertIn("Classic is strictly read-only", inp.environment_blocked_reason())
            self.assertFalse(inp.authorized_foreground(foreground=1, process_name=inp.LAB_GAME_EXE))


if __name__ == "__main__":
    unittest.main()
