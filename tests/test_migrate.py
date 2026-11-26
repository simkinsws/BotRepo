"""Phase 2 data safety: the data folder is backed up once before the library storage is used, and a user's existing
map profile survives the switch from a pack with its own templates to the library pack."""
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import cv2

from msbot import maplib, migrate
from msbot.config import ConfigStore, MonsterConfig, monster_key
from msbot.farm.config import FarmConfig, load_farm, save_farm
from tests import synthetic as S

ROOT = Path(__file__).resolve().parents[1]
SNAP = json.loads((ROOT / "tests" / "fixtures" / "phase2_packs_before.json").read_text(encoding="utf-8"))


def tmpdir(test):
    d = Path(tempfile.mkdtemp()); test.addCleanup(shutil.rmtree, d, True)
    return d


class TestBackup(unittest.TestCase):
    def test_backup_is_made_once_complete_and_the_original_is_untouched(self):
        d = tmpdir(self); root = d / "data_maps"
        (root / "profiles" / "x").mkdir(parents=True)
        (root / "profiles" / "x" / "profile.json").write_text("{}"); (root / "app.json").write_text('{"a": 1}')
        bak = migrate.backup_once(root, now=0)
        self.assertTrue(bak.name.startswith("data_maps.bak-phase2-library-"))
        self.assertEqual((bak / "profiles" / "x" / "profile.json").read_text(), "{}")
        self.assertEqual((root / "app.json").read_text(), '{"a": 1}')
        self.assertIn("phase2-library", migrate.done(root))
        self.assertIsNone(migrate.backup_once(root))                 # repeatable: second start does nothing
        self.assertEqual(len([p for p in d.iterdir() if ".bak-" in p.name]), 1)

    def test_empty_or_missing_folder_needs_no_backup(self):
        d = tmpdir(self)
        self.assertIsNone(migrate.backup_once(d / "data_maps"))
        self.assertIn("phase2-library", migrate.done(d / "data_maps"))

    def test_failed_backup_records_nothing_and_raises(self):
        d = tmpdir(self); root = d / "data_maps"; root.mkdir(); (root / "app.json").write_text("{}")
        with mock.patch("shutil.copytree", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                migrate.backup_once(root)
        self.assertEqual(migrate.done(root), {})
        self.assertEqual((root / "app.json").read_text(), "{}")

    def test_prepare_data_refuses_to_continue_when_the_backup_fails(self):
        from msbot import maps_app
        store = ConfigStore(tmpdir(self) / "data_maps")
        with mock.patch.object(migrate, "backup_once", side_effect=OSError("disk full")), \
                mock.patch("PySide6.QtWidgets.QMessageBox.critical") as box:
            self.assertFalse(maps_app.prepare_data(store))
        box.assert_called_once()


class TestUpgradeKeepsUserSettings(unittest.TestCase):
    def test_profile_from_the_old_pack_keeps_everything_with_the_library_pack(self):
        d = tmpdir(self)
        new = {p.id: p for p in maplib.load_packs()}["henesys_hunting_ground_1"]
        old_pack = self.old_style_pack(d, "henesys_hunting_ground_1", new)
        user = ConfigStore(d / "user")
        src = replace(S.profile(), name="mine", monsters=())                    # the user's calibrated character
        user.save_profile(src, character_time=100.0)
        prof = maplib.build_profile(user, old_pack, enabled={"mushroom", "snail"})
        pdir = user.profiles_dir / old_pack.id
        save_farm(pdir, replace(load_farm(pdir), left_bound=12.0, right_bound=80.0, key_attack="x", min_hp_pct=40.0))
        t = prof.template(monster_key("snail", "left"))
        mons = tuple(replace(m, bar_offset=61) if m.name == "snail" else m for m in prof.monsters)
        user.save_profile(replace(prof, monsters=mons + (MonsterConfig("my_mob", threshold=0.9),))
                          .with_template(monster_key("my_mob", "left"), t).with_template(monster_key("my_mob", "right"), t))
        before = user.load_profile(old_pack.id)[0]

        after = maplib.build_profile(user, new)                                 # the first start after Phase 2
        by = {m.name: m for m in after.monsters}
        self.assertEqual(after.character, before.character)
        self.assertEqual({k: v.shape for k, v in after.templates.items() if k.startswith("character_")},
                         {k: v.shape for k, v in before.templates.items() if k.startswith("character_")})
        self.assertEqual(by["snail"].bar_offset, 61)                             # learned value kept
        self.assertTrue(by["mushroom"].enabled and by["snail"].enabled)
        self.assertFalse(by["slime"].enabled)                                    # the user's choice kept
        self.assertIn("my_mob", by)                                              # added by the user: kept
        self.assertTrue(by["orange_mushroom_smile"].enabled)                     # new look offered
        f = load_farm(pdir)
        self.assertEqual((f.left_bound, f.right_bound, f.key_attack, f.min_hp_pct), (12.0, 80.0, "x", 40.0))
        for name in ("mushroom", "slime", "slime_open", "snail"):                # same pixels as before
            k = monster_key(name, "left")
            self.assertTrue((after.templates[k] == before.templates[k]).all(), name)

    @staticmethod
    def old_style_pack(d, pid, new):
        """The pack as it was before Phase 2 (from the snapshot), in the old form with its own templates."""
        s = SNAP[pid]; pd = d / "maps" / pid; (pd / "templates").mkdir(parents=True)
        for m in s["monsters"]:
            for f in ("left", "right"):
                k = monster_key(m["name"], f)
                cv2.imwrite(str(pd / "templates" / f"{k}.png"), new.templates[k])
        (pd / "map.json").write_text(json.dumps({"name": new.name, "region": new.region, "version": s["version"],
                                                 "status": s["status"], "monsters": s["monsters"]}))
        return maplib.load_pack(pd, {})


if __name__ == "__main__":
    unittest.main()
