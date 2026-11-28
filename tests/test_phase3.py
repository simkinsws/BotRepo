"""Phase 3 core: automatic map identification at start-up, the Unknown map (whole library, Practice only) and the
recognition scheduler (unknown map only; known maps unchanged)."""
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                                  # noqa: E402

from msbot import maplib                                                     # noqa: E402
from msbot.config import UNKNOWN_MAP_ID, ConfigStore, MonsterConfig, Profile  # noqa: E402
from msbot.engine import PerceptionEngine                                    # noqa: E402
from msbot.observation import MonsterObs                                     # noqa: E402
from msbot.scheduler import LookScheduler                                    # noqa: E402
from tests import synthetic as S                                             # noqa: E402
from tests.test_ui import Loop, pump                                        # noqa: E402

app = QApplication.instance() or QApplication([])


def frame_with_title(pack=None):
    f = np.full((768, 1366, 3), 90, np.uint8)
    if pack is not None:
        t = pack.title; f[60:60 + t.shape[0], 40:40 + t.shape[1]] = t
    return f


class TestScheduler(unittest.TestCase):
    def prof(self):
        mons = [MonsterConfig(f"m{i}") for i in range(7)] + [MonsterConfig("p1", group="g"), MonsterConfig("p2", group="g")]
        return Profile(name=UNKNOWN_MAP_ID, monsters=tuple(mons))

    def test_rotation_covers_every_look_k_at_a_time(self):
        s, p, seen = LookScheduler(k=3), self.prof(), set()
        for i in range(3):                                            # 8 looks / K=3 -> all within 3 searches
            sub = s.select(p, now=float(i))
            looks = {m.group or m.name for m in sub.monsters}
            self.assertEqual(len(looks), 3); seen |= looks
        self.assertEqual(seen, {f"m{i}" for i in range(7)} | {"g"})
        self.assertEqual({m.name for m in s.select(p, 0).monsters if m.group == "g"} & {"p1", "p2"},
                         {m.name for m in s.select(p, 0).monsters if m.group == "g"})   # poses stay together

    def test_active_looks_are_always_searched_until_they_expire(self):
        s, p = LookScheduler(k=1, active_s=3.0), self.prof()
        s.seen([MonsterObs(name="g", x=0, feet_y=0, box=(0, 0, 1, 1), confidence=1.0, facing="left")], now=10.0)
        for t in (10.2, 11.0, 12.9):
            self.assertIn("g", {m.group or m.name for m in s.select(p, t).monsters})
        names = [{m.group or m.name for m in s.select(p, 20.0 + i).monsters} for i in range(3)]
        self.assertTrue(all(len(n) == 1 for n in names))            # expired: only the K=1 rotation

    def test_engine_schedules_only_the_unknown_map(self):
        for name, scheduled in (("perion_street_corner", False), (UNKNOWN_MAP_ID, True)):
            p = replace(self.prof(), name=name)
            e = PerceptionEngine(p); used = []
            e._monsters = lambda img, prof, band=None: (used.append(len(prof.monsters)), ((), None, ""))[1]
            e.process(S.frame(S.scene()) if hasattr(S, "frame") else _frame(S.scene()))
            self.assertEqual(used[0] < len(p.monsters), scheduled, name)


def _frame(image):
    from msbot.observation import CaptureStatus
    from msbot.capture import _frame as mk
    return mk(image, CaptureStatus.OK, "test")


class TestUnknownPack(unittest.TestCase):
    def test_unknown_pack_is_the_whole_library_and_never_recognised(self):
        u = maplib.unknown_pack()
        self.assertEqual((u.id, len(u.monsters), u.title), (UNKNOWN_MAP_ID, 15, None))
        self.assertNotIn(UNKNOWN_MAP_ID, {p.id for p in maplib.load_packs()})
        self.assertIsNone(maplib.recognised(frame_with_title(), [u]))


class TestAutoStart(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.store.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        self.packs = maplib.load_packs() + [maplib.unknown_pack()]

    def session(self, frame):
        from msbot.maps_app import MapSession
        frames = frame if isinstance(frame, list) else None
        s = MapSession(self.store, self.packs, grab=(lambda: frames.pop(0) if len(frames) > 1 else frames[0])
                       if frames else lambda: frame)
        s.sleep = self.slept = mock.Mock()
        s.choose = mock.Mock(return_value=True)
        s.open_window = mock.Mock()
        return s

    def test_known_title_opens_its_pack_without_the_chooser(self):
        pack = next(p for p in self.packs if p.id == "forest_of_wisdom")
        s = self.session(frame_with_title(pack))
        self.assertTrue(s.start())
        s.choose.assert_not_called(); self.assertEqual(s.open_window.call_args[0][0].id, "forest_of_wisdom")
        self.assertEqual(self.store.load_app()["active_profile"], "forest_of_wisdom")
        p, _ = self.store.load_profile("forest_of_wisdom")
        self.assertIn("character_left", p.templates)                 # the global character was carried over

    def test_no_known_title_asks_with_the_reason_after_bounded_retries(self):
        """F2: game visible but no known title on any of the START_TRIES pictures -> the chooser (Unknown map is
        selectable there) with the reason; every score is logged; no profile is built behind the user's back."""
        s = self.session(frame_with_title())
        with self.assertLogs("msbot.ui", "INFO") as lg:
            self.assertTrue(s.start())
        s.open_window.assert_not_called()
        note = s.choose.call_args.kwargs["note"]
        self.assertIn("not recognised", note); self.assertIn("covers", note); self.assertIn("no farming setup", note)
        checks = [x for x in lg.output if "startup map check" in x and "best" in x]
        self.assertEqual(len(checks), s.START_TRIES + 1)                         # each try + the summary
        self.assertEqual(self.slept.call_count, s.START_TRIES - 1)               # bounded: ~3 s at most
        self.assertNotIn(UNKNOWN_MAP_ID, self.store.list_profiles())

    def test_title_found_on_a_later_try_opens_its_pack(self):
        pack = next(p for p in self.packs if p.id == "forest_of_wisdom")
        s = self.session([frame_with_title(), frame_with_title(), frame_with_title(pack)])
        self.assertTrue(s.start())
        s.choose.assert_not_called(); self.assertEqual(s.open_window.call_args[0][0].id, "forest_of_wisdom")
        self.assertEqual(self.slept.call_count, 2)

    def test_note_is_shown_in_the_real_choosers(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from msbot.maps_app import MapSession
        from msbot.ui.map_chooser import MapChooser
        from msbot.ui.modern.dialogs import ModernMapChooser
        for cls in (MapChooser, ModernMapChooser):
            ch = cls(self.store, self.packs)
            MapSession._show_note(ch, "the reason")
            self.assertEqual(ch.start_note_label.text(), "the reason")
            self.assertIs(ch.start_note_label.parent(), ch)
            ch.deleteLater()

    def test_no_game_picture_shows_the_chooser(self):
        s = self.session(None)
        self.assertTrue(s.start()); s.choose.assert_called_once(); s.open_window.assert_not_called()
        self.assertIsNone(s.choose.call_args.kwargs["note"])                    # as before: no picture, no reason


class TestUnknownMapIsPracticeOnly(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.store.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        maplib.build_profile(self.store, maplib.unknown_pack())
        self.store.save_app({"window_title": "MapleStory", "active_profile": UNKNOWN_MAP_ID, "overlay": False})

    def window(self, image):
        from msbot.ui.main_window import MainWindow
        self.src = Loop(image)
        w = MainWindow(self.store, source_factory=lambda: self.src)
        w.farm.warn = self.warned = mock.Mock(); w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        self.t = [1000.0]; w.farm.clock = lambda: self.t[0]
        self.addCleanup(lambda: (w.farm.loop and w.farm.loop.stop("test"), w.close(), w.deleteLater(),
                                 app.processEvents()))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        return w

    def test_movement_and_attack_are_refused(self):
        w = self.window(S.scene())
        self.assertTrue(maplib.is_unknown(w.farm.expected_map()))
        for mode in ("movement_only", "attack"):
            w.farm.mode.setCurrentIndex(w.farm.mode.findData(mode)); w.farm.start_farm()
            self.assertIn("Practice only", self.warned.call_args[0][0]); self.assertIsNone(w.farm.loop)

    def test_practice_runs_and_a_known_map_title_stops_it(self):
        w = self.window(S.scene())
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("dry_run")); w.farm.start_farm()
        self.warned.assert_not_called(); self.assertTrue(w.farm.loop.snapshot().running)
        self.assertIsNone(w.farm.loop.engine)                         # no input engine exists
        self.t[0] += 3; self.assertEqual(w.farm.check_map(), "ok")
        known = next(p for p in maplib.load_packs() if p.id == "forest_of_wisdom")
        img = S.scene(); img[60:60 + known.title.shape[0], 40:40 + known.title.shape[1]] = known.title
        self.src.image = img
        self.assertTrue(pump(lambda: np.array_equal(w.worker.latest().image, img), 5))
        self.t[0] += 3; self.assertEqual(w.farm.check_map(), "wrong")
        self.assertFalse(w.farm.loop.snapshot().running)

    def test_a_non_practice_loop_is_stopped_defensively(self):
        w = self.window(S.scene())
        loop = mock.Mock(); loop.snapshot.return_value = mock.Mock(running=True, mode="attack")
        w.farm.loop = loop; w.farm.stop_farm = mock.Mock()
        self.t[0] += 3; self.assertEqual(w.farm.check_map(), "wrong")
        w.farm.stop_farm.assert_called_once(); w.farm.loop = None


if __name__ == "__main__":
    unittest.main()


class TestLabLibraryFallback(unittest.TestCase):
    """D46 option B (Cosmic lab, read-only Practice): known map = pack looks every search + K rotating library looks."""

    def setUp(self):
        from msbot.config import monster_key
        pack = S.profile(name="henesys_hunting_ground_1")                          # pack: snail + mushroom
        snail_px = pack.template(monster_key("snail", "left"))
        import numpy as np
        lib_mons = (MonsterConfig("snail_perion"), MonsterConfig("pig"), MonsterConfig("mushroom", group="shroomy"))
        tpl = {}
        for m, t in (("snail_perion", snail_px), ("pig", np.full((10, 10, 3), 77, np.uint8)),
                     ("mushroom", np.full((10, 10, 3), 33, np.uint8))):
            tpl[monster_key(m, "left")] = t; tpl[monster_key(m, "right")] = t[:, ::-1]
        self.pack = pack; self.lib = Profile(name="lab_library", monsters=lib_mons, templates=tpl)

    def test_scheduler_always_set_is_searched_every_time_and_not_rotated(self):
        s = LookScheduler(k=1)
        p = Profile(name="x", monsters=tuple(MonsterConfig(n) for n in ("a", "b", "c", "d")))
        for i in range(4):
            names = {m.name for m in s.select(p, float(i), always={"a", "b"}).monsters}
            self.assertTrue({"a", "b"} <= names); self.assertEqual(len(names), 3)

    def test_fallback_adds_only_new_library_looks_and_keeps_pack_settings(self):
        e = PerceptionEngine(self.pack); e.set_lab_fallback(self.lib)
        cp, always = e._with_fallback(self.pack)
        names = [m.name for m in cp.monsters]
        self.assertNotIn("snail_perion", names)                                 # pixel-identical to the pack's snail
        self.assertIn("pig", names); self.assertIn("lib_mushroom", names)         # name clash -> prefixed
        self.assertEqual({m.name: m for m in cp.monsters}["lib_mushroom"].group, "shroomy")
        self.assertEqual(always, {"snail", "mushroom"})
        self.assertEqual(cp.monsters[:2], self.pack.monsters)                     # pack entries + thresholds unchanged

    def test_engine_searches_pack_every_time_plus_rotating_library(self):
        e = PerceptionEngine(self.pack); e.set_lab_fallback(self.lib); used = []
        e._monsters = lambda img, prof, band=None: (used.append({m.name for m in prof.monsters}), ((), None, ""))[1]
        for i in range(3):
            e._mon = None; e.process(replace(_frame(S.scene()), t=1.0 + i, frame_id=i) if hasattr(_frame(S.scene()), "t") else _frame(S.scene()))
        self.assertTrue(all({"snail", "mushroom"} <= u for u in used))
        self.assertTrue(any("pig" in u for u in used) and any("lib_mushroom" in u for u in used))

    def test_no_fallback_without_lab_setup_or_outside_practice(self):
        for setup, enabled in ((False, True), (True, False)):
            e = PerceptionEngine(self.pack); used = []
            if setup:
                e.set_lab_fallback(self.lib)
            e.fallback_enabled = enabled
            e._monsters = lambda img, prof, band=None: (used.append([m.name for m in prof.monsters]), ((), None, ""))[1]
            e.process(_frame(S.scene()))
            self.assertEqual(used[0], ["snail", "mushroom"])                      # Classic / live modes: pack only
