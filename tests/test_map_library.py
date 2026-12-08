"""Map library: the shipped map packs, recognising the map from the minimap title, building the user's profile from
a pack (character from the user's old data, user edges / added monsters / learned values kept) and the chooser."""
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import cv2

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import maplib                                                    # noqa: E402
from msbot.config import PROJECT_DIR, ConfigStore, MonsterConfig, monster_key   # noqa: E402
from msbot.farm.config import FarmConfig, load_farm, save_farm             # noqa: E402
from msbot.perception.monsters import detect_monsters                      # noqa: E402
from PySide6.QtWidgets import QDialog                                      # noqa: E402

PERION_SHOT = PROJECT_DIR / "live_runs" / "live_first.png"
FOREST_SHOT = PROJECT_DIR / "live_runs" / "setup_forest_of_wisdom" / "000.png"
HAVE_SHOTS = PERION_SHOT.exists() and FOREST_SHOT.exists()


def packs():
    return {p.id: p for p in maplib.load_packs()}


class Tmp(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.old = ConfigStore(d / "old"); self.user = ConfigStore(d / "user")
        src, _ = ConfigStore(PROJECT_DIR / "data").load_profile("perion_live") if \
            (PROJECT_DIR / "data/profiles/perion_live").exists() else (None, None)
        if src is None or "character_left" not in src.templates:
            self.skipTest("needs the perion_live profile (character templates)")
        self.char = src
        self.old.save_profile(replace(src, name="mine", monsters=(), templates={
            k: v for k, v in src.templates.items() if k.startswith("character_")}))
        save_farm(self.old.profiles_dir / "mine", replace(FarmConfig(), key_attack="z", min_hp_pct=45.0, left_bound=3.0))
        self.old.save_app({"window_title": "MapleStory", "active_profile": "mine"})


class TestPacks(unittest.TestCase):
    def test_shipped_maps(self):
        p = packs()
        self.assertEqual({k for k, v in p.items() if not v.draft}, {"perion_street_corner", "forest_of_wisdom"})  # tested
        self.assertEqual({k for k, v in p.items() if v.draft},                     # drafts from recordings (map-drafts)
                         {"mushroom_garden", "snail_garden", "a_split_road", "field_west_of_amherst", "dangerous_forest",
                          "henesys_hunting_ground_1", "forest_south_of_ellinia"})
        self.assertEqual([m.name for m in p["perion_street_corner"].monsters], ["snail", "dark_stump", "stump"])
        f = p["forest_of_wisdom"]
        self.assertEqual({m.name: m.group for m in f.monsters}, {"slime": "slime", "slime_open": "slime", "mushroom": None})
        for pk in p.values():
            self.assertIsNotNone(pk.title); self.assertIsNotNone(pk.preview)
            self.assertEqual(len(pk.templates), 2 * len(pk.monsters))
            for k in pk.farm:
                self.assertIn(k, maplib.MAP_FARM_KEYS)                    # no personal settings in a pack
            self.assertFalse(any(k.startswith("character_") for k in pk.templates))
            self.assertEqual(set(pk.photos), {m.name for m in pk.monsters})   # every monster has a photo

    @unittest.skipUnless(HAVE_SHOTS, "screenshots not available")
    def test_map_recognised_from_minimap_title(self):
        p = list(packs().values())
        for shot, want in ((PERION_SHOT, "perion_street_corner"), (FOREST_SHOT, "forest_of_wisdom")):
            img = cv2.imread(str(shot))
            sc = maplib.identify(img, p)
            self.assertEqual(sc[0][1].id, want); self.assertGreater(sc[0][0], 0.98); self.assertLess(sc[1][0], 0.6)
            img[0:200, 0:300] = (120, 160, 190)                             # minimap closed -> not recognised
            self.assertIsNone(maplib.recognised(img, p))


class TestBuildProfile(Tmp):
    def test_first_use_takes_character_and_keys_from_old_data_and_map_values_from_pack(self):
        pk = packs()["forest_of_wisdom"]
        prof = maplib.build_profile(self.user, pk, old_store=self.old)
        self.assertIn("character_left", prof.templates)
        self.assertEqual([m.name for m in prof.monsters], ["slime", "slime_open", "mushroom"])
        loaded, err = self.user.load_profile("forest_of_wisdom"); self.assertIsNone(err)
        self.assertEqual(len(loaded.templates), 2 + 6)
        f = load_farm(self.user.profiles_dir / "forest_of_wisdom")
        self.assertEqual((f.key_attack, f.min_hp_pct), ("z", 45.0))         # user's own settings
        self.assertEqual(f.left_bound, pk.farm["left_bound"])               # map edge from the pack, not the user's 3.0
        self.assertEqual(f.screen_px_per_minimap_px, pk.farm["screen_px_per_minimap_px"])

    def test_old_data_folder_is_not_written(self):
        before = {p: p.stat().st_mtime for p in self.old.root.rglob("*") if p.is_file()}
        maplib.build_profile(self.user, packs()["perion_street_corner"], old_store=self.old)
        after = {p: p.stat().st_mtime for p in self.old.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_rebuild_keeps_user_edges_added_monsters_learned_bars_and_choice(self):
        pk = packs()["perion_street_corner"]
        prof = maplib.build_profile(self.user, pk, old_store=self.old)
        d = self.user.profiles_dir / pk.id
        save_farm(d, replace(load_farm(d), left_bound=60.0, right_bound=100.0, scale_samples=99,
                             screen_px_per_minimap_px=16.5))
        t = prof.template(monster_key("snail", "left"))
        mons = tuple(replace(m, bar_offset=None if m.name == "stump" else m.bar_offset) for m in prof.monsters)
        mons = tuple(replace(m, bar_offset=55) if m.name == "dark_stump" else m for m in mons)
        self.user.save_profile(replace(prof, monsters=mons + (MonsterConfig("axe_stump", threshold=0.9, feet_offset=40),))
                               .with_template(monster_key("axe_stump", "left"), t)
                               .with_template(monster_key("axe_stump", "right"), t[:, ::-1]))
        p2 = maplib.build_profile(self.user, pk, enabled={"stump", "axe_stump"}, old_store=self.old)
        by = {m.name: m for m in p2.monsters}
        self.assertEqual(set(by), {"snail", "dark_stump", "stump", "axe_stump"})
        self.assertEqual({n for n, m in by.items() if m.enabled}, {"stump", "axe_stump"})
        self.assertEqual(by["dark_stump"].bar_offset, 55)                   # learned by the user's bot: kept
        self.assertIn(monster_key("axe_stump", "right"), p2.templates)
        f = load_farm(d)
        self.assertEqual((f.left_bound, f.right_bound, f.screen_px_per_minimap_px), (60.0, 100.0, 16.5))

    @unittest.skipUnless(HAVE_SHOTS, "screenshots not available")
    def test_generated_profile_finds_the_monsters(self):
        prof = maplib.build_profile(self.user, packs()["forest_of_wisdom"], old_store=self.old)
        found = detect_monsters(cv2.imread(str(FOREST_SHOT)), self.user.load_profile(prof.name)[0])[0]
        self.assertGreaterEqual(sum(o.name == "slime" for o in found), 3)  # slime poses merged, reported as 'slime'
        self.assertFalse(any(o.name == "slime_open" for o in found))


class TestChooser(Tmp):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def chooser(self, shot=None, answer=False):
        from msbot.ui.map_chooser import MapChooser
        self.asked = []
        img = cv2.imread(str(shot)) if shot else None
        c = MapChooser(self.user, maplib.load_packs(), grab=lambda: None if img is None else img.copy(),
                       old_store=self.old, confirm=lambda t: self.asked.append(t) or answer,
                       warn=lambda t: self.asked.append(t))
        self.addCleanup(c.deleteLater)
        return c

    @unittest.skipUnless(HAVE_SHOTS, "screenshots not available")
    def test_find_my_map_and_start(self):
        c = self.chooser(FOREST_SHOT)
        c.maps.setCurrentRow([p.id for p in c.packs].index("perion_street_corner"))
        self.assertEqual(c.find_map().id, "forest_of_wisdom")
        self.assertEqual(c.pack.id, "forest_of_wisdom")
        self.assertEqual(c.mons.count(), 3)
        c.start()
        self.assertEqual(c.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.user.load_app()["active_profile"], "forest_of_wisdom")
        self.assertIn("forest_of_wisdom", self.user.list_profiles())

    @unittest.skipUnless(HAVE_SHOTS, "screenshots not available")
    def test_wrong_map_asks_and_can_be_cancelled(self):
        c = self.chooser(FOREST_SHOT, answer=False)
        c.maps.setCurrentRow([p.id for p in c.packs].index("perion_street_corner"))
        c.start()
        self.assertTrue(any("Forest of Wisdom" in a for a in self.asked))
        self.assertNotEqual(c.result(), QDialog.DialogCode.Accepted); self.assertEqual(self.user.list_profiles(), [])

    def test_unticked_monster_is_not_hunted(self):
        from PySide6.QtCore import Qt
        c = self.chooser()
        c.maps.setCurrentRow([p.id for p in c.packs].index("perion_street_corner"))
        for i in range(c.mons.count()):
            if c.mons.item(i).data(Qt.UserRole) == "dark_stump":
                c.mons.item(i).setCheckState(Qt.Unchecked)
        c.start()
        m = {x.name: x.enabled for x in self.user.load_profile("perion_street_corner")[0].monsters}
        self.assertEqual(m, {"snail": True, "dark_stump": False, "stump": True})


class TestChangeMap(Tmp):
    """'Change map...': stop the bot, offer to save, back to the chooser, open the new map (no live game needed)."""
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def session(self, answers=(), ask="discard"):
        from msbot.maps_app import MapSession
        pk = packs(); self.answers = list(answers); self.asked = []
        test = self

        class FakeChooser:                                  # the user picks the next answer's map (None = Quit)
            def __init__(self):
                self.id = test.answers.pop(0)
                self.pack = pk.get(self.id)

            def exec(self):
                if self.id is None:
                    return QDialog.DialogCode.Rejected
                maplib.build_profile(test.user, self.pack, old_store=test.old)
                s = test.user.load_app(); s["active_profile"] = self.pack.id; test.user.save_app(s)
                return QDialog.DialogCode.Accepted

            def deleteLater(self):
                pass
        s = MapSession(self.user, list(pk.values()), old_store=self.old,
                       ask_save=lambda t: self.asked.append(t) or ask)
        s.make_chooser = FakeChooser
        self.addCleanup(lambda: s.window is not None and s.window.deleteLater())
        return s

    def test_change_map_stops_the_bot_and_opens_the_new_map(self):
        s = self.session(["perion_street_corner", "forest_of_wisdom"])
        self.assertTrue(s.choose())
        w1 = s.window
        self.assertEqual(w1.profile.name, "perion_street_corner"); self.assertIn("Perion", w1.windowTitle())
        self.assertEqual(w1.change_map_btn.text(), "Change map...")
        stopped = []; orig = w1.stop
        w1.stop = lambda: (stopped.append(w1.farm._closing), orig())
        self.assertTrue(s.change_map())
        self.assertTrue(stopped)                                             # farming + capture stopped (again on close: harmless)
        # 0.1.3-perf1 safety re-check m-1: the window closes next, so its farm panel is shut down BEFORE the stop (whose
        # stop_farm would otherwise prepare the next run's R-B8 - a catalog load / native self-test - while closing)
        self.assertTrue(stopped[0])
        self.assertIsNot(s.window, w1); self.assertEqual(s.window.profile.name, "forest_of_wisdom")
        self.assertEqual(self.asked, [])                                     # nothing unsaved -> no question
        self.assertTrue(self.app.quitOnLastWindowClosed())

    def test_unsaved_calibration_cancel_keeps_the_window(self):
        s = self.session(["perion_street_corner", "forest_of_wisdom"], ask="cancel")
        s.choose(); w1 = s.window
        w1.profile = replace(w1.profile, monster_interval_s=0.3)              # e.g. a calibration not saved
        self.assertFalse(s.change_map())
        self.assertIs(s.window, w1); self.assertEqual(len(self.asked), 1)
        self.assertFalse(w1.farm._closing)                                   # cancelled: the window stays usable

    def test_unsaved_calibration_save_then_switch(self):
        s = self.session(["perion_street_corner", "forest_of_wisdom"], ask="save")
        s.choose()
        s.window.profile = replace(s.window.profile, monster_interval_s=0.3)
        self.assertTrue(s.change_map())
        self.assertEqual(self.user.load_profile("perion_street_corner")[0].monster_interval_s, 0.3)
        self.assertEqual(s.window.profile.name, "forest_of_wisdom")

    def test_quit_in_the_chooser_ends(self):
        s = self.session(["perion_street_corner", None])
        s.choose()
        self.assertFalse(s.change_map()); self.assertIsNone(s.window)
        self.assertTrue(self.app.quitOnLastWindowClosed())


if __name__ == "__main__":
    unittest.main()


class TestXOffset(unittest.TestCase):
    """A face template sits off-centre: x_offset moves the reported x to the monster centre (mirrored for the right
    template). Default 0 = unchanged for every existing profile."""
    def test_offset_is_applied_and_mirrored(self):
        from msbot.perception.monsters import detect_monsters
        from tests import synthetic as S
        base = S.profile()
        img = S.scene(char=(640, 400, "left"), monsters=(("snail", 300, 430, "left"), ("snail", 800, 430, "right")))
        plain = {o.facing: o.x for o in detect_monsters(img, base)[0]}
        moved = replace(base, monsters=tuple(replace(m, x_offset=12) for m in base.monsters))
        got = {o.facing: o.x for o in detect_monsters(img, moved)[0]}
        self.assertEqual(got["left"], plain["left"] + 12)
        self.assertEqual(got["right"], plain["right"] - 12)

    def test_offset_is_validated_and_in_the_packs(self):
        from msbot.config import Profile, validate
        self.assertEqual({m.name: m.x_offset for m in packs()["perion_street_corner"].monsters},
                         {"snail": 6, "dark_stump": -10, "stump": 10})
        with self.assertRaises(ValueError):
            validate(Profile(monsters=(MonsterConfig("x", x_offset=99),)))
