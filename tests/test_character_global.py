"""The character (+ HP/MP bars) is set up ONCE for every map: a re-calibration on one map (e.g. new hair) reaches
every other map the next time it is opened, and opening maps never brings an old look back."""
import json
import time
import unittest
from dataclasses import replace

import numpy as np

from msbot import maplib
from msbot.farm.config import FarmConfig, load_farm, save_farm
from tests.test_map_library import Tmp, packs


def char_tpl(p):
    return {k: v for k, v in p.templates.items() if k.startswith("character_")}


def recalibrate(store, name, shade):
    """What the calibration wizard does: new character pictures saved into the current map's profile."""
    p, _ = store.load_profile(name)
    tpl = dict(p.templates)
    for k in char_tpl(p):
        tpl[k] = np.full_like(tpl[k], shade)
    time.sleep(0.02)                                       # distinct clock reading from the previous save
    store.save_profile(replace(p, templates=tpl))
    return store.load_profile(name)[0]


def same_char(a, b):
    ca, cb = char_tpl(a), char_tpl(b)
    return ca.keys() == cb.keys() and all(np.array_equal(ca[k], cb[k]) for k in ca)


class TestCharacterIsGlobal(Tmp):
    def setUp(self):
        super().setUp()
        self.p = packs()
        self.a = maplib.build_profile(self.user, self.p["perion_street_corner"], old_store=self.old)
        self.b = maplib.build_profile(self.user, self.p["forest_of_wisdom"], old_store=self.old)

    def open(self, mid):
        time.sleep(0.02)
        return maplib.build_profile(self.user, self.p[mid], old_store=self.old)

    def test_first_maps_share_the_original_character(self):
        self.assertTrue(same_char(self.a, self.b))
        self.assertTrue(same_char(self.a, self.char))

    def test_recalibration_on_one_map_reaches_every_map(self):
        new = recalibrate(self.user, "perion_street_corner", 77)
        self.assertFalse(same_char(new, self.b))
        b = self.open("forest_of_wisdom")
        self.assertTrue(same_char(b, new), "forest of wisdom did not get the new character")
        c = self.open("snail_garden")                                         # a map never opened before
        self.assertTrue(same_char(c, new))

    def test_reopening_maps_never_brings_the_old_look_back(self):
        new = recalibrate(self.user, "forest_of_wisdom", 33)
        for _ in range(3):
            for mid in ("perion_street_corner", "forest_of_wisdom", "a_split_road"):
                self.assertTrue(same_char(self.open(mid), new), mid)

    def test_second_recalibration_on_another_map_wins(self):
        recalibrate(self.user, "perion_street_corner", 77)
        self.open("forest_of_wisdom")
        newest = recalibrate(self.user, "forest_of_wisdom", 150)
        for mid in ("perion_street_corner", "forest_of_wisdom"):
            self.assertTrue(same_char(self.open(mid), newest), mid)

    def test_a_copy_keeps_the_calibration_time(self):
        recalibrate(self.user, "perion_street_corner", 77)
        t = self.user.character_time("perion_street_corner")
        self.open("forest_of_wisdom")
        self.assertEqual(self.user.character_time("forest_of_wisdom"), t)    # a copy is not a new calibration
        self.open("perion_street_corner")
        self.assertEqual(self.user.character_time("perion_street_corner"), t)  # re-saving unchanged: same time

    def test_hp_mp_bar_setup_is_global_too(self):
        p, _ = self.user.load_profile("perion_street_corner")
        vit = replace(p.vitals, hp_rect=(700, 740, 800, 748), mp_rect=(810, 740, 910, 748))   # HP/MP bars re-marked
        time.sleep(0.02)
        self.user.save_profile(replace(p, vitals=vit))
        b = self.open("forest_of_wisdom")
        self.assertEqual((b.vitals.hp_rect, b.vitals.mp_rect), ((700, 740, 800, 748), (810, 740, 910, 748)))

    def test_monsters_edges_and_choices_stay_per_map(self):
        save_farm(self.user.profiles_dir / "forest_of_wisdom", replace(load_farm(self.user.profiles_dir / "forest_of_wisdom"),
                                                                       left_bound=11.0, right_bound=55.0))
        recalibrate(self.user, "perion_street_corner", 77)
        b = self.open("forest_of_wisdom")
        self.assertEqual({m.name for m in b.monsters}, {"slime", "slime_open", "mushroom"})
        f = load_farm(self.user.profiles_dir / "forest_of_wisdom")
        self.assertEqual((f.left_bound, f.right_bound), (11.0, 55.0))
        a = self.open("perion_street_corner")
        self.assertEqual({m.name for m in a.monsters}, {"snail", "dark_stump", "stump"})

    def test_older_profiles_without_a_calibration_record(self):
        for mid in ("perion_street_corner", "forest_of_wisdom"):
            (self.user.profiles_dir / mid / "character.json").unlink()
        self.assertIsNone(self.user.character_time("forest_of_wisdom"))
        b = self.open("forest_of_wisdom")                                     # still opens, keeps the character
        self.assertTrue(same_char(b, self.char))
        self.assertIsNotNone(self.user.character_time("forest_of_wisdom"))
        new = recalibrate(self.user, "perion_street_corner", 77)
        self.assertTrue(same_char(self.open("forest_of_wisdom"), new))

    def test_record_file_is_small_and_readable(self):
        j = json.loads((self.user.profiles_dir / "perion_street_corner" / "character.json").read_text())
        self.assertEqual(set(j), {"fingerprint", "calibrated"})


if __name__ == "__main__":
    unittest.main()
