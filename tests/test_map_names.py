"""Cosmic map-name catalog (msbot.map_names) and its join with the geometry catalog. Names are descriptive metadata
only - never map identity. Temp copies; the stored source XML and generated files are only read."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot import map_names as MN
from msbot.map_import import IMPORT_DIR

REPO = GC.ROOT
SRC = REPO / "names_source"
XML = """<?xml version="1.0" encoding="UTF-8"?>
<imgdir name="Map.img">
  <imgdir name="maple">
    <imgdir name="10000"><string name="streetName" value="Maple Road"/><string name="mapName" value="Mushroom Town"/></imgdir>
    <imgdir name="20000"><string name="streetName" value="Maple Road"/><string name="mapName" value="Same Name"/></imgdir>
    <imgdir name="abc"><string name="mapName" value="Bad id"/></imgdir>
  </imgdir>
  <imgdir name="victoria">
    <imgdir name="104040000"><string name="streetName" value="Victoria Road"/><string name="mapName" value="Henesys Hunting Ground I"/>
      <imgdir name="999"><string name="mapName" value="Nested"/></imgdir></imgdir>
    <imgdir name="104040001"><string name="mapName" value="Same Name"/></imgdir>
    <imgdir name="10000"><string name="streetName" value="X"/><string name="mapName" value="Duplicate"/></imgdir>
  </imgdir>
</imgdir>"""


class TestImport(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "Map.img.xml").write_bytes(XML.encode("utf-8"))

    def test_ids_are_nine_digits_with_category_and_anomalies_reported(self):
        data = MN.import_xml(self.d / "Map.img.xml", source={"url": "u", "revision": "r"}, out=self.d / "n.json")
        m = data["maps"]
        self.assertEqual(sorted(m), ["000010000", "000020000", "104040000", "104040001"])
        self.assertEqual(m["000010000"], dict(name="Mushroom Town", street="Maple Road", category="maple"))
        r = data["report"]
        self.assertEqual(r["duplicate_ids"], [["000010000", "maple", "victoria"]])          # first one kept
        self.assertEqual(r["nested_entries_ignored"], [["victoria", "104040000", "999"]])
        self.assertEqual(r["non_numeric_ids"], [["maple", "abc"]])
        self.assertEqual(r["missing_street_name"], ["104040001"])
        self.assertEqual((data["source"]["url"], data["source"]["revision"]), ("u", "r"))
        self.assertEqual(data["source"]["sha256"], hashlib.sha256(XML.encode()).hexdigest())

    def test_a_source_that_does_not_match_its_recorded_hash_is_refused(self):
        with self.assertRaises(ValueError):
            MN.import_xml(self.d / "Map.img.xml", source={"sha256": "0" * 64}, out=self.d / "n.json")

    def test_duplicate_names_label_and_search_by_name_street_and_id(self):
        names = MN.import_xml(self.d / "Map.img.xml", source={}, out=self.d / "n.json")["maps"]
        self.assertEqual([h[0] for h in MN.search("same name", names)], ["000020000", "104040001"])   # 2 ids, 1 name
        self.assertEqual([h[0] for h in MN.search("victoria road", names)], ["104040000"])
        self.assertEqual(MN.search("10000", names)[0][0], "000010000")                              # exact id first
        self.assertEqual(MN.label("104040000", names), "Henesys Hunting Ground I (Victoria Road)")
        self.assertEqual(MN.label("123", names), "Unknown map 123")
        self.assertEqual(MN.norm_id("10000"), "000010000"); self.assertIsNone(MN.norm_id("12a"))


class TestRealSource(unittest.TestCase):
    def test_stored_source_matches_its_record_and_regenerates_the_committed_file(self):
        rec = json.loads((SRC / "SOURCE.json").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256((SRC / "Map.img.xml").read_bytes()).hexdigest(), rec["sha256"])
        self.assertTrue(rec["revision"] and rec["url"])
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        data = MN.import_xml(SRC / "Map.img.xml", out=d / "map_names.json")
        self.assertEqual(data["summary"]["unique_ids"], 4416); self.assertEqual(data["report"]["duplicate_ids"], [])
        self.assertTrue(all(len(k) == 9 and k.isdigit() for k in data["maps"]))
        self.assertEqual(json.loads((d / "map_names.json").read_text(encoding="utf-8")),
                         json.loads((REPO / "map_names.json").read_text(encoding="utf-8")))   # committed file current

    def test_every_geometry_sample_has_a_name(self):
        cat = GC.Catalog(REPO)
        self.assertEqual({m: cat.maps[m]["name_status"] for m in cat.valid()}, {m: "known" for m in cat.valid()})
        self.assertEqual(cat.label("104040001"), "Henesys Hunting Ground II (Victoria Road)")


class TestJoin(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copytree(REPO / "source", self.root / "source", ignore=shutil.ignore_patterns(IMPORT_DIR))
        shutil.copy(REPO / "map_names.json", self.root)

    def add_map(self, stem, like="104030001"):
        src = next((self.root / "source").rglob(f"{like}.json")); d = self.root / "source" / "new"; d.mkdir(exist_ok=True)
        shutil.copy(src, d / f"{stem}.json"); shutil.copy(src.with_suffix(".png"), d / f"{stem}.png")

    def test_names_join_automatically_and_missing_names_do_not_block_geometry(self):
        self.add_map("123456789")                                             # valid geometry, no name anywhere
        idx = GC.build(self.root)
        self.assertEqual(idx["maps"]["104040000"]["name"], "Henesys Hunting Ground I")
        e = idx["maps"]["123456789"]
        self.assertEqual((e["status"], e["name_status"], e["name"]), ("VALID", "unknown", None))
        cat = GC.Catalog(self.root)
        self.assertEqual(cat.label("123456789"), "Unknown map 123456789")
        self.assertGreater(len(cat.geometry("123456789")["floors"]), 10)      # still previewable

    def test_ids_without_leading_zeros_are_normalized_and_collide_as_duplicates(self):
        self.add_map("10000"); self.add_map("000010000", like="104040000")
        idx = GC.build(self.root)
        self.assertEqual(idx["report"]["duplicate_ids"][0][0], "000010000")
        self.assertEqual(idx["maps"]["000010000"]["status"], "INVALID")

    def test_name_only_maps_are_searchable_and_distinguished_from_geometry(self):
        GC.build(self.root); cat = GC.Catalog(self.root)
        rows = {r["id"]: r for r in cat.search("henesys hunting ground")}
        self.assertEqual(rows["104040000"]["geometry"], "VALID"); self.assertEqual(rows["104040002"]["geometry"], "NONE")
        self.assertEqual(cat.search("104040001")[0]["id"], "104040001")

    def test_names_file_is_independent_and_its_change_makes_the_index_stale(self):
        GC.build(self.root); self.assertFalse(GC.is_stale(self.root))
        before = (self.root / "map_names.json").read_bytes()
        GC.build(self.root); self.assertEqual((self.root / "map_names.json").read_bytes(), before)   # never written by build
        (self.root / "map_names.json").unlink(); self.assertTrue(GC.is_stale(self.root))
        idx = GC.build(self.root)
        self.assertEqual(idx["summary"]["valid"], 9)                          # no names file: geometry still valid
        #  (9 since Monkey Swamp I was added, 2026-12-03)
        self.assertEqual({e["name_status"] for e in idx["maps"].values()}, {"unknown"})


if __name__ == "__main__":
    unittest.main()
