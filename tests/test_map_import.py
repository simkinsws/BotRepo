"""Generic map-data importer (msbot.map_import). Temp catalog + temp source folders built from the repo's own
geometry samples; the repo catalog is never written."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.map_import import import_maps

REPO = GC.ROOT
KEEP = ("104040000", "104040001", "104030001", "100040000")         # already in the temp catalog
NEW = ("101010102", "101040001", "105050000", "105050300")          # come from the external folder


def tree(d):
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(d).rglob("*") if p.is_file()}


def sample(mid):
    j = next((REPO / "source").rglob(f"{mid}.json")); return j, j.with_suffix(".png")


class TestImporter(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.root = self.d / "catalog"; (self.root / "source" / "base").mkdir(parents=True)
        shutil.copy(REPO / "map_names.json", self.root)
        for m in KEEP:
            for f in sample(m):
                shutil.copy(f, self.root / "source" / "base")
        GC.build(self.root)
        self.src = self.d / "download"                                  # external folder, nested like the dataset
        for i, m in enumerate(KEEP + NEW):
            sub = self.src / f"pack{i % 2}" / f"folder_{m}" / "deep"; sub.mkdir(parents=True)
            for f in sample(m):
                shutil.copy(f, sub)

    def rows(self, rep):
        return {r.map_id: r for r in rep.rows}

    def test_dry_run_previews_everything_and_writes_nothing(self):
        before_cat, before_src = tree(self.root), tree(self.src)
        rep = import_maps(self.src, self.root)
        r = self.rows(rep)
        self.assertTrue(rep.dry_run); self.assertEqual(sorted(m for m in r if r[m].status == "NEW"), sorted(NEW))
        self.assertEqual(sorted(m for m in r if r[m].status == "IDENTICAL"), sorted(KEEP))
        self.assertEqual(r["105050000"].name, "Ant Tunnel I (Dungeon)")                       # names looked up
        self.assertEqual((tree(self.root), tree(self.src)), (before_cat, before_src))

    def test_apply_imports_new_maps_refreshes_the_catalog_and_keeps_the_sources(self):
        before_src = tree(self.src)
        rep = import_maps(self.src, self.root, apply=True)
        self.assertIsNone(rep.error); self.assertEqual(sorted(rep.imported), sorted(NEW)); self.assertTrue(rep.refreshed)
        cat = GC.Catalog(self.root)
        self.assertFalse(GC.is_stale(self.root))
        for m in NEW:
            self.assertTrue(cat.has(m)); self.assertEqual(cat.maps[m]["name_status"], "known")
            self.assertEqual(cat.maps[m]["json"], f"source/imported/{m}/{m}.json")
            self.assertEqual(cat.maps[m]["title_pending"], [])                                  # geometry-only is fine
            self.assertGreater(len(cat.geometry(m)["floors"]), 10)
        self.assertEqual(tree(self.src), before_src)                                         # copied, never moved
        again = import_maps(self.src, self.root, apply=True)                                  # idempotent
        self.assertEqual(again.imported, []); self.assertEqual(again.count("IDENTICAL"), 8)

    def test_existing_data_is_never_overwritten(self):
        j, _ = sample("104030001"); data = json.loads(j.read_text(encoding="utf-8-sig")); data["floors"].append([1, 1, 5, 1])
        tgt = next(self.src.rglob("104030001.json")); tgt.write_text(json.dumps(data))      # different data, same id
        before = tree(self.root)
        rep = import_maps(self.src, self.root, apply=True)
        self.assertEqual(self.rows(rep)["104030001"].status, "CONFLICT")
        self.assertEqual({k: v for k, v in tree(self.root).items() if k.startswith("source/base")},
                         {k: v for k, v in before.items() if k.startswith("source/base")})

    def test_invalid_duplicate_and_missing_files_are_rejected(self):
        dup = self.src / "other"; dup.mkdir(); [shutil.copy(f, dup) for f in sample("105050000")]   # same id twice
        next(self.src.rglob("101040001.png")).unlink()                                      # JSON without PNG
        next(self.src.rglob("101010102.json")).unlink()                                     # PNG without JSON
        bad = next(self.src.rglob("105050300.json")); bad.write_text("{not json")             # malformed
        (self.src / "notes.json").write_text("{}")                                         # not a map id
        rep = import_maps(self.src, self.root, apply=True); r = self.rows(rep)
        self.assertIn("duplicate map id", r["105050000"].detail)
        self.assertEqual(r["101040001"].detail, "PNG file missing"); self.assertEqual(r["101010102"].detail, "JSON file missing")
        self.assertIn("json unreadable", r["105050300"].detail); self.assertIn("not a numeric map id", r["notes"].detail)
        self.assertEqual(rep.imported, []); self.assertFalse((self.root / "source" / "imported").exists())

    def test_ids_are_normalized_and_bad_sources_refused(self):
        sub = self.d / "short"; sub.mkdir(); j, p = sample("105050000")
        shutil.copy(j, sub / "10000.json"); shutil.copy(p, sub / "10000.png")             # no leading zeros
        rep = import_maps(sub, self.root, apply=True)
        self.assertEqual(rep.imported, ["000010000"])
        self.assertTrue((self.root / "source/imported/000010000/000010000.json").exists())
        self.assertIn("not found", import_maps(self.d / "nope", self.root).error)
        self.assertIn("inside the catalog", import_maps(self.root / "source", self.root).error)


if __name__ == "__main__":
    unittest.main()
