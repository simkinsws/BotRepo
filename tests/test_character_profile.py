"""Map architecture step 4: one character profile per data folder, independent of maps (msbot.character_profile).
Offline: temp data folders, synthetic profiles with character templates (head left/right, name tag), feet, HP/MP."""
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np

from msbot import character_profile as CP
from msbot import maplib
from msbot.config import ConfigStore, VitalsConfig, character_fingerprint
from tests import synthetic as S


def char(p, seed, feet=60):
    """p with a distinct character (templates + feet + HP/MP bars)."""
    rng = np.random.default_rng(seed)
    t = dict(p.templates)
    for k in CP.REFS:
        t[k] = rng.integers(0, 255, (15, 15, 3), dtype=np.uint8)
    return replace(p, templates=t, character=replace(p.character, feet_offset=feet),
                   vitals=VitalsConfig(hp_rect=(10, 700, 110, 710), mp_rect=(10, 712, 110, 722)))


def tree(d):
    return {str(f.relative_to(d)): f.read_bytes() for f in sorted(Path(d).rglob("*")) if f.is_file()}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.st = ConfigStore(self.d / "data_lab")
        self.unknown = maplib.unknown_pack()
        self.hhg = next(p for p in maplib.load_packs() if p.id == "henesys_hunting_ground_1")

    def put(self, name, seed, t):
        p = char(S.profile(name=name, monsters=()), seed)
        self.st.save_profile(p, character_time=t)
        return p


class TestMigration(Base):
    def test_created_from_the_newest_character_and_map_setups_untouched(self):
        a = self.put("map_a", 1, 100.0); self.put("map_b", 1, 50.0)
        before = tree(self.st.profiles_dir)
        rep = CP.migrate(self.st)
        self.assertEqual((rep["source"]["profile"], rep["conflicts"]), ("map_a", []))
        p = CP.load(self.st)
        self.assertEqual(character_fingerprint(p), character_fingerprint(a))
        self.assertEqual(sorted(k for k in p.templates), sorted(CP.REFS))           # left / right / name, no monsters
        self.assertEqual((p.character.feet_offset, p.vitals.hp_rect is not None, p.vitals.mp_rect is not None), (60, True, True))
        self.assertEqual(CP.store(self.st).character_time(CP.NAME), 100.0)         # its calibration time is kept
        self.assertEqual(tree(self.st.profiles_dir), before)                       # no map setup changed
        self.assertTrue((CP.root(self.st) / "migration.json").is_file())

    def test_conflicting_characters_are_reported_and_kept(self):
        self.put("old_char", 1, 50.0); new = self.put("new_char", 2, 100.0)
        before = tree(self.st.profiles_dir)
        with self.assertLogs("msbot.character", "WARNING"):
            rep = CP.migrate(self.st)
        self.assertEqual(rep["source"]["profile"], "new_char")
        self.assertEqual([c["profile"] for c in rep["conflicts"]], ["old_char"])
        self.assertEqual(character_fingerprint(CP.load(self.st)), character_fingerprint(new))
        self.assertEqual(tree(self.st.profiles_dir), before)                       # the other one is NOT overwritten
        self.assertEqual(CP.status(self.st)["conflicts"], ["old_char"])

    def test_idempotent_and_nothing_to_migrate(self):
        self.put("map_a", 1, 100.0); CP.migrate(self.st); snap = tree(CP.root(self.st))
        CP.migrate(self.st); self.assertEqual(tree(CP.root(self.st)), snap)
        empty = ConfigStore(self.d / "empty")
        rep = CP.migrate(empty); self.assertIsNone(rep["source"]); self.assertIsNone(CP.load(empty))
        self.assertTrue(CP.enabled(empty)); self.assertFalse(CP.status(empty)["calibrated"])


class TestPersistenceAndMaps(Base):
    def test_recalibration_is_backed_up_and_restored_after_restart(self):
        a = self.put("map_a", 1, 100.0); CP.migrate(self.st)
        self.assertFalse(CP.save(self.st, a))                                     # unchanged: nothing written
        self.assertFalse((CP.root(self.st) / "backups").exists())
        b = char(a, 7, feet=58)
        self.assertTrue(CP.save(self.st, b))
        baks = list((CP.root(self.st) / "backups").iterdir()); self.assertEqual(len(baks), 1)
        old = ConfigStore(baks[0].parent.parent / "_bak"); shutil.copytree(baks[0], old.profiles_dir / CP.NAME)
        self.assertEqual(character_fingerprint(old.load_profile(CP.NAME)[0]), character_fingerprint(a))   # backup = a
        fresh = ConfigStore(self.d / "data_lab")                                   # "restart": a new store object
        p = CP.load(fresh)
        self.assertEqual((character_fingerprint(p), p.character.feet_offset), (character_fingerprint(b), 58))

    def test_every_map_uses_the_profile_and_user_farm_keys_are_kept(self):
        a = self.put("map_a", 1, 100.0)
        from msbot.farm.config import load_farm, save_farm
        f = load_farm(self.st.profiles_dir / "map_a"); save_farm(self.st.profiles_dir / "map_a", replace(f, key_attack="shift"))
        CP.migrate(self.st)
        b = char(a, 9); CP.save(self.st, b)                                       # recalibrated (e.g. new hair)
        for pack in (self.hhg, self.unknown):                                      # a map with and without a pack link
            p = maplib.build_profile(self.st, pack)
            self.assertEqual(character_fingerprint(p), character_fingerprint(b), pack.id)
        self.assertEqual(load_farm(self.st.profiles_dir / self.hhg.id).key_attack, "shift")   # as before step 4
        old = self.put("map_old", 3, 500.0)                                        # a map set-up with another character
        p = maplib.build_profile(self.st, replace(self.hhg, id="map_old"))
        self.assertEqual(character_fingerprint(p), character_fingerprint(b))      # the profile is authoritative
        self.assertNotEqual(character_fingerprint(p), character_fingerprint(old))

    def test_classic_folder_and_client_isolation(self):
        """run.cmd's data/ is never set up (no character/ folder): everything as before. data_lab / data_maps are
        separate folders, so Cosmic and Classic characters never mix."""
        classic = ConfigStore(self.d / "data"); classic.save_profile(char(S.profile(name="x", monsters=()), 4))
        self.assertFalse(CP.enabled(classic)); self.assertFalse(CP.save_from_window(classic, classic.load_profile("x")[0]))
        self.assertFalse(CP.root(classic).exists())
        self.assertEqual(maplib.find_character_source(classic)[1].name, "x")       # the old rule
        lab, maps = ConfigStore(self.d / "data_lab"), ConfigStore(self.d / "data_maps")
        lab.save_profile(char(S.profile(name="m", monsters=()), 5), character_time=1.0)
        maps.save_profile(char(S.profile(name="m", monsters=()), 6), character_time=1.0)
        CP.migrate(lab); CP.migrate(maps)
        self.assertNotEqual(character_fingerprint(CP.load(lab)), character_fingerprint(CP.load(maps)))

    def test_status_for_react(self):
        a = self.put("map_a", 1, 100.0); CP.migrate(self.st)
        s = CP.status(self.st, a)
        self.assertTrue(s["calibrated"] and s["in_use"] and s["hp_bar"] and s["mp_bar"])
        self.assertTrue(all(s["refs"][k].startswith("data:image/png;base64,") for k in ("left", "right", "name")))
        self.assertFalse(CP.status(self.st, char(a, 8))["in_use"])
        json.dumps(s)


class TestSavedFromTheApp(Base):
    def test_calibrate_save_updates_the_profile_without_restart(self):
        from tests.test_modern_ui import HAVE
        if not HAVE:
            self.skipTest("QFluentWidgets not installed")
        from msbot.ui.modern.window import ModernWindow
        from msbot.ui.page_data import PageData
        from msbot.ui import status_service as SS
        self.put("map_a", 1, 100.0); CP.migrate(self.st)
        maplib.build_profile(self.st, self.unknown)
        self.st.save_app({"window_title": "MapleStory", "active_profile": maplib.UNKNOWN_MAP_ID, "overlay": False})
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            w = ModernWindow(self.st); self.addCleanup(w.close)
        c = w.classic
        pd = PageData(w, SS.for_window(w).map_preview)
        self.assertTrue(pd.settings()["character"]["in_use"])
        c.profile = char(c.profile, 11, feet=55)                                   # what the Calibrate dialog returns
        self.assertFalse(pd.settings()["character"]["in_use"])                    # not saved yet - shown
        self.assertTrue(c.save_profile())                                         # Calibrate -> save / Save setup
        s = pd.settings()["character"]
        self.assertTrue(s["in_use"]); self.assertEqual((s["feet_offset"], s["backups"]), (55, 1))


if __name__ == "__main__":
    unittest.main()
