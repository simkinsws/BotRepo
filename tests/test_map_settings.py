"""Map architecture step 5: OPTIONAL per-map settings keyed by the catalog map id (msbot.map_settings). Offline: temp
data folders; the legacy set-up files are only read. Recognition / display never need these settings."""
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from msbot import map_settings as MS
from msbot import maplib
from msbot.config import ConfigStore
from msbot.farm.config import FarmConfig, load_farm, save_farm
from tests import synthetic as S

MG, HHG1, HHG2 = "104030001", "104040000", "104040001"
EDGES = dict(left_bound=90.5, right_bound=110.5, left_bound_y=78.5, right_bound_y=78.5)


def saved_before_m1(store, mid, cfg):
    """W1 fix round item 10 (M-1): a map's settings as a version before keys_confirmed wrote them (no field) - a
    configured user's saved keys, which stay valid. Fixtures that stand for such a user write them with this."""
    save_farm(MS.folder(store, mid), cfg)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.st = ConfigStore(self.d / "data_lab")
        self.st.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        self.unknown = maplib.unknown_pack()
        self.hhg = next(p for p in maplib.load_packs() if p.id == "henesys_hunting_ground_1")
        for pack, edges in ((self.unknown, dict(left_bound=1.0, right_bound=2.0, left_bound_y=3.0, right_bound_y=3.0)),
                            (self.hhg, EDGES)):
            maplib.build_profile(self.st, pack)
            d = self.st.profiles_dir / pack.id
            save_farm(d, replace(load_farm(d), key_attack="shift", screen_px_per_minimap_px=15.5, scale_samples=9, **edges))

    def legacy(self, pack):
        return (self.st.profiles_dir / pack.id / "farm.json").read_bytes()


class TestModule(Base):
    def test_sources_and_nothing_written_until_saved(self):
        u = self.st.profiles_dir / self.unknown.id
        cfg, src = MS.load(self.st, MG, u, legacy_is_shared=True)
        self.assertEqual(src, "shared set-up without map values")
        d = FarmConfig()                                                          # map values back to the defaults
        self.assertEqual((cfg.left_bound, cfg.screen_px_per_minimap_px, cfg.scale_samples, cfg.key_attack),
                         (None, d.screen_px_per_minimap_px, d.scale_samples, "shift"))
        cfg, src = MS.load(self.st, HHG1, self.st.profiles_dir / self.hhg.id)
        self.assertEqual((src, cfg.left_bound, cfg.scale_samples), ("linked set-up (read only)", 90.5, 9))
        self.assertEqual(MS.load(self.st, HHG2)[1], "defaults")
        self.assertFalse(MS.root(self.st).exists())                               # optional: nothing written
        MS.save(self.st, MG, replace(FarmConfig(), **EDGES), source="test")
        self.assertEqual(MS.load(self.st, MG)[0].left_bound, 90.5)
        self.assertEqual(json.loads((MS.folder(self.st, MG) / "source.json").read_text())["from"], "test")


class TestKeysConfirmed(Base):
    """W1 fix round item 10 (review M-1, owner option A): map_settings.save, the one writer of map settings, never
    confirms keys: a file it CREATES says keys_confirmed false; a rewrite keeps the field exactly, or keeps it absent
    (an earlier version's file stays valid); an unreadable file fails closed. load_farm ignores the field."""

    def raw(self, mid=MG):
        return json.loads((MS.folder(self.st, mid) / "farm.json").read_text(encoding="utf-8"))

    def test_created_false_and_every_rewrite_keeps_it(self):
        cfg = replace(FarmConfig(), key_attack="x", **EDGES)
        MS.save(self.st, MG, cfg, source="test")
        self.assertIs(self.raw()[MS.KEYS_CONFIRMED], False); self.assertFalse(MS.keys_confirmed(self.st, MG))
        self.assertEqual(MS.load(self.st, MG), (cfg, "map settings"))                # the values: the field ignored
        for n in range(2):                                                          # saved again: still false
            MS.save(self.st, MG, replace(cfg, scale_samples=n + 3))
            self.assertIs(self.raw()[MS.KEYS_CONFIRMED], False); self.assertFalse(MS.keys_confirmed(self.st, MG))
        p = MS.folder(self.st, MG) / "farm.json"
        p.write_text(json.dumps(dict(self.raw(), keys_confirmed=True)), encoding="utf-8")   # a confirmed file
        MS.save(self.st, MG, cfg)
        self.assertIs(self.raw()[MS.KEYS_CONFIRMED], True); self.assertTrue(MS.keys_confirmed(self.st, MG))
        p.write_text(json.dumps(dict(self.raw(), keys_confirmed="yes")), encoding="utf-8")  # kept exactly; not true
        MS.save(self.st, MG, cfg)
        self.assertEqual(self.raw()[MS.KEYS_CONFIRMED], "yes"); self.assertFalse(MS.keys_confirmed(self.st, MG))

    def test_an_earlier_versions_file_stays_valid_and_keeps_no_field(self):
        cfg = replace(FarmConfig(), key_attack="x", hp_potion_key="delete", hp_potion_pct=50.0)
        saved_before_m1(self.st, MG, cfg)
        self.assertNotIn(MS.KEYS_CONFIRMED, self.raw()); self.assertTrue(MS.keys_confirmed(self.st, MG))
        MS.save(self.st, MG, replace(cfg, scale_samples=4))                         # e.g. the map-scale save
        self.assertNotIn(MS.KEYS_CONFIRMED, self.raw()); self.assertTrue(MS.keys_confirmed(self.st, MG))
        self.assertEqual(MS.load(self.st, MG)[0].scale_samples, 4)

    def test_unreadable_fails_closed(self):
        d = MS.folder(self.st, MG); d.mkdir(parents=True)
        for bad in (b"not json", b"[1, 2]"):
            (d / "farm.json").write_bytes(bad)
            self.assertFalse(MS.keys_confirmed(self.st, MG))
            MS.save(self.st, MG, FarmConfig())
            self.assertIs(self.raw()[MS.KEYS_CONFIRMED], False)
        self.assertFalse(MS.keys_confirmed(self.st, HHG2))                          # no file at all


class TestWindow(Base):
    def window(self, profile_id):
        from tests.test_farm_ui import _Base  # noqa: F401  (QApplication)
        from msbot.ui.main_window import MainWindow
        self.st.save_app({"window_title": "MapleStory", "active_profile": profile_id, "overlay": False})
        w = MainWindow(self.st); self.addCleanup(w.close); w.farm.warn = mock.Mock()
        return w

    def test_calibrated_map_without_pack_gets_its_own_settings(self):
        before = self.legacy(self.unknown); char_before = sorted((self.st.profiles_dir / "mine").rglob("*"))
        w = self.window(self.unknown.id)
        self.assertEqual(w.farm.cfg.left_bound, 1.0)                              # the shared set-up's values ...
        w.use_map_settings(MG, linked=False)
        self.assertIsNone(w.farm.cfg.left_bound)                                  # ... never used for this map
        self.assertEqual(w.farm.cfg.key_attack, "shift")                          # the user's own values are kept
        w.farm.cfg = replace(w.farm.cfg, **EDGES); self.assertTrue(w.farm.save())
        self.assertEqual(load_farm(MS.folder(self.st, MG)).left_bound, 90.5)
        self.assertEqual(self.legacy(self.unknown), before)                       # legacy set-up untouched
        self.assertEqual(sorted((self.st.profiles_dir / "mine").rglob("*")), char_before)
        w2 = self.window(self.unknown.id); w2.use_map_settings(MG, linked=False)   # reopen / restart
        self.assertEqual((w2.farm.cfg.left_bound, w2.map_settings_source.split(" '")[0]), (90.5, "map settings"))

    def test_linked_map_keeps_its_values_and_maps_stay_separate(self):
        before = self.legacy(self.hhg)
        w = self.window(self.hhg.id); w.use_map_settings(HHG1, linked=True)
        self.assertEqual((w.farm.cfg.left_bound, w.farm.cfg.scale_samples), (90.5, 9))   # existing values preserved
        w.farm.cfg = replace(w.farm.cfg, left_bound=95.5); self.assertTrue(w.farm.save())
        self.assertEqual(load_farm(MS.folder(self.st, HHG1)).left_bound, 95.5)
        self.assertEqual(self.legacy(self.hhg), before)
        w2 = self.window(self.unknown.id); w2.use_map_settings(HHG2, linked=False)
        self.assertIsNone(w2.farm.cfg.left_bound)                                 # another map: not HHG I's edges

    def test_without_identity_everything_is_as_before(self):
        w = self.window(self.hhg.id)
        w.farm.cfg = replace(w.farm.cfg, left_bound=92.5); self.assertTrue(w.farm.save())
        self.assertEqual(load_farm(self.st.profiles_dir / self.hhg.id).left_bound, 92.5)
        self.assertFalse(MS.root(self.st).exists())


class TestSession(Base):
    def test_identity_is_applied_only_when_recognised(self):
        from msbot.maps_app import MapSession
        s = MapSession(self.st, [self.unknown, self.hhg])
        win = mock.Mock()
        s.apply_identity(win); win.use_map_settings.assert_not_called()          # no identity (Classic / chooser)
        s.identity = ("cosmic", MG, "Mushroom Garden (Hidden Street)", None)
        s.apply_identity(win); win.use_map_settings.assert_called_once_with(MG, linked=False)
        s.identity = ("cosmic", HHG1, "Henesys Hunting Ground I (Victoria Road)", self.hhg.id)
        win.reset_mock(); s.apply_identity(win); win.use_map_settings.assert_called_once_with(HHG1, linked=True)
        s.choose = mock.Mock(return_value=True)

    def test_chooser_clears_the_identity(self):
        from msbot.maps_app import MapSession
        s = MapSession(self.st, [self.unknown, self.hhg]); s.identity = ("cosmic", MG, "x", None)
        ch = mock.Mock(); ch.exec.return_value = 0
        s.make_chooser = mock.Mock(return_value=ch)
        s.choose(); self.assertIsNone(s.identity)


if __name__ == "__main__":
    unittest.main()
