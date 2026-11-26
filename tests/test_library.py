"""Phase 2: the global monster library and map packs that refer to it.
The snapshot tests/fixtures/phase2_packs_before.json was written from the packs as they were before Phase 2."""
import hashlib
import json
import shutil
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

import numpy as np

from msbot import library, maplib
from msbot.config import monster_key

ROOT = Path(__file__).resolve().parents[1]
SNAP = json.loads((ROOT / "tests" / "fixtures" / "phase2_packs_before.json").read_text(encoding="utf-8"))
L1_LOOKS = {"shroom", "dark_stump", "snail_green"}                 # thresholds accepted in L1 (drafts only)
ADDED = {"henesys_hunting_ground_1": {"orange_mushroom_calm", "orange_mushroom_hit", "orange_mushroom_pose1",
                                      "orange_mushroom_pose2", "orange_mushroom_smile", "shroom", "stump",
                                      "blue_snail"},
         "forest_south_of_ellinia": {"snail"}}


def arr_sha(im):
    return hashlib.sha256(np.ascontiguousarray(im).tobytes()).hexdigest() + f":{im.shape}"


class TestLibrary(unittest.TestCase):
    def test_library_loads_and_matches_its_manifest(self):
        lib = library.load_library()
        self.assertEqual(len(lib), 19)            # 15 + 4 Cosmic-lab-only entries (2026-11-26)
        omw = [t for t in lib.values() if t.settings.get("group") == "orange_mushroom"]
        self.assertEqual(len(omw), 5)
        self.assertEqual(lib["dark_stump"].settings["threshold"], 0.80)
        self.assertTrue(all(t.photo is not None for t in lib.values()))
        self.assertTrue(lib["snail_green"].limitations)            # known limitations travel with the template

    def test_a_changed_template_file_is_refused_and_its_packs_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib_dir = Path(tmp) / "library"; shutil.copytree(library.LIBRARY_DIR, lib_dir)
            (lib_dir / "slime" / "left.png").write_bytes(b"not the template")
            with self.assertLogs("msbot.library", "ERROR"):
                lib = library.load_library(lib_dir)
            self.assertNotIn("slime", lib); self.assertIn("slime_open", lib)
            with self.assertRaises(ValueError):
                maplib.load_pack(maplib.MAPS_DIR / "forest_of_wisdom", lib)

    def test_map_level_override_wins_over_the_library_default(self):
        lib = library.load_library()
        m, *_ = library.resolve({"name": "x", "template": "dark_stump", "threshold": 0.88}, lib)
        self.assertEqual((m.name, m.threshold, m.feet_offset), ("x", 0.88, 44))
        m, *_ = library.resolve({"name": "x", "template": "dark_stump"}, lib)
        self.assertEqual(m.threshold, 0.80)

    def test_unknown_template_is_a_clear_error(self):
        with self.assertRaises(ValueError):
            library.resolve({"name": "x", "template": "nope"}, library.load_library())

    def test_old_style_pack_with_its_own_templates_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "old_map"; (d / "templates").mkdir(parents=True)
            t = library.load_library()["slime"]
            import cv2
            cv2.imwrite(str(d / "templates" / "monster_blob_left.png"), t.left)
            cv2.imwrite(str(d / "templates" / "monster_blob_right.png"), t.right)
            (d / "map.json").write_text(json.dumps({"name": "Old", "monsters": [{"name": "blob", "threshold": 0.9}]}))
            p = maplib.load_pack(d, {})
            self.assertEqual([m.name for m in p.monsters], ["blob"])
            self.assertIn(monster_key("blob", "left"), p.templates)


class TestPacksAfterMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packs = {p.id: p for p in maplib.load_packs()}

    def test_every_pack_loads_from_the_library(self):
        self.assertEqual(set(self.packs), set(SNAP))
        for pid in SNAP:
            self.assertFalse((maplib.MAPS_DIR / pid / "templates").exists(), pid)   # templates live once now

    def test_live_tested_packs_are_exactly_as_before(self):
        for pid, s in SNAP.items():
            if s["status"] != "tested":
                continue
            p = self.packs[pid]
            self.assertEqual([asdict(m) for m in p.monsters], s["monsters"], pid)
            self.assertEqual({k: arr_sha(v) for k, v in p.templates.items()}, s["templates"], pid)
            self.assertEqual(p.version, s["version"], pid)

    def test_draft_packs_change_only_as_approved(self):
        lib = library.load_library()
        for pid, s in SNAP.items():
            if s["status"] != "draft":
                continue
            p = self.packs[pid]
            before = {m["name"]: m for m in s["monsters"]}
            now = {m.name: asdict(m) for m in p.monsters}
            self.assertEqual(set(now) - set(before), ADDED.get(pid, set()), pid)
            self.assertTrue(set(before) <= set(now), pid)
            for name, old in before.items():
                tid = next(e["template"] for e in json.loads((maplib.MAPS_DIR / pid / "map.json").read_text())
                           ["monsters"] if e["name"] == name)
                new = dict(now[name])
                if tid in L1_LOOKS:
                    self.assertEqual(new.pop("threshold"), lib[tid].settings["threshold"], (pid, name))
                    old = {k: v for k, v in old.items() if k != "threshold"}
                self.assertEqual(new, old, (pid, name))
                for f in ("left", "right"):                          # same pixels as before
                    k = monster_key(name, f)
                    self.assertEqual(arr_sha(p.templates[k]), s["templates"][k], (pid, k))
            self.assertEqual(p.version, s["version"] + 1, pid)

    def test_added_orange_mushroom_poses_form_one_monster(self):
        p = self.packs["henesys_hunting_ground_1"]
        groups = {m.name: m.group for m in p.monsters if m.name.startswith("orange_mushroom")}
        self.assertEqual(set(groups.values()), {"orange_mushroom"})
        self.assertIn("orange_mushroom_smile", p.photos)            # library photo used where the pack has none


if __name__ == "__main__":
    unittest.main()
