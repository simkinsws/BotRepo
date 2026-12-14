"""Map-architecture step 1: legacy map packs -> client-scoped catalog identity (geometry_catalog/pack_links.json).
Offline: repository data + recorded frames only. No behaviour change: packs, titles and recognition are untouched."""
import json
import sys
import unittest
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import link_packs as LP  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot import maplib  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "map_titles"


class TestPackLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((GC.ROOT / "pack_links.json").read_text(encoding="utf-8"))
        cls.names = json.loads((GC.ROOT / "map_names.json").read_text(encoding="utf-8"))
        cls.names = cls.names.get("maps", cls.names)
        cls.cat = GC.Catalog(GC.ROOT)
        cls.packs = sorted(p.name for p in (ROOT / "maps").iterdir() if (p / "map.json").is_file())

    def test_stored_file_is_the_generated_one(self):
        self.assertEqual(LP.compute(), self.data)

    def test_every_pack_exactly_once_and_no_id_linked_twice(self):
        links, unres = self.data["links"], self.data["unresolved"]
        self.assertEqual(sorted(list(links) + list(unres)), self.packs)
        self.assertFalse(set(links) & set(unres))
        for client in ("cosmic", "classic"):
            ids = [l[client]["map_id"] for l in links.values() if l.get(client)]
            self.assertEqual(len(ids), len(set(ids)), client)

    def test_links_are_exact_unambiguous_and_client_scoped(self):
        for pack, l in self.data["links"].items():
            j = json.loads((ROOT / "maps" / pack / "map.json").read_text(encoding="utf-8"))
            c = l["cosmic"]; mid = c["map_id"]
            self.assertEqual((self.names[mid]["name"], self.names[mid]["street"]), (j["name"], j["region"]), pack)
            same = [i for i, v in self.names.items() if (v.get("name"), v.get("street")) == (j["name"], j["region"])]
            self.assertEqual(same, [mid], pack)                                    # exactly one id: not ambiguous
            self.assertTrue((ROOT / "lab_titles" / f"{pack}.png").is_file())       # Cosmic evidence required
            k = l["classic"]                                                       # 0.1.7 C3: only offline-verified
            if k is None:
                self.assertIn(pack, self.data["classic_unlinked"])                 # ... with the reason
                continue
            self.assertEqual((k["map_id"], k["level"]), (LP.CLASSIC_VERIFIED[pack][0], "verified"), pack)
            self.assertEqual(k["map_id"], mid, pack)                               # the same map as the Cosmic link
            self.assertEqual((GC.ROOT / "titles" / "classic" / f"{mid}.png").read_bytes(),
                             (ROOT / "maps" / pack / "title.png").read_bytes(), pack)   # the pack's own Classic title
            self.assertNotIn(pack, self.data["classic_unlinked"])
        self.assertEqual(GC.pack_links(), {p: {c: l[c]["map_id"] for c in ("cosmic", "classic") if l[c]}
                                           for p, l in self.data["links"].items()})
        self.assertEqual(sorted(self.data["classic_unlinked"]),
                         sorted(p for p in self.packs if p not in LP.CLASSIC_VERIFIED))

    def test_geometry_is_reported_never_implied(self):
        for l in self.data["links"].values():
            mid, geo = l["cosmic"]["map_id"], l["cosmic"]["geometry"]
            self.assertEqual(geo == "VALID", self.cat.has(mid), mid)
        for u in self.data["unresolved"].values():                                  # candidates too, incl. "none"
            for c in u.get("cosmic_candidates", []):
                self.assertEqual(c["geometry"] == "VALID", self.cat.has(c["map_id"]), c["map_id"])
        psc = self.data["links"]["perion_street_corner"]["cosmic"]
        self.assertEqual((psc["map_id"], psc["geometry"]), ("101040000", "VALID"))  # geometry from map coverage
        self.assertTrue(self.cat.has("101040000"))
        snow = [c for c in self.data["unresolved"]["dangerous_forest"]["cosmic_candidates"] if c["map_id"] == "140010000"]
        self.assertEqual([c["geometry"] for c in snow], ["none"])                   # a candidate without geometry

    def test_unresolved_packs_keep_their_candidates_and_reason(self):
        u = self.data["unresolved"]
        mg = u["mushroom_garden"]                                                  # same name, other street
        self.assertEqual([c["map_id"] for c in mg["cosmic_candidates"]], ["104030001"])
        self.assertIn("street differs", mg["reason"])
        for p in ("a_split_road", "field_west_of_amherst"):
            self.assertEqual(u[p]["cosmic_candidates"], []); self.assertIn("no Cosmic map", u[p]["reason"])
        for p in ("forest_of_wisdom", "snail_garden"):
            self.assertIn("no Cosmic title evidence", u[p]["reason"])

    def test_verified_link_matches_recorded_frames(self):
        """HHG I: the lab title equals the built-in catalog title and matches recorded HHG I frames (title ROI)."""
        l = self.data["links"]["henesys_hunting_ground_1"]["cosmic"]
        self.assertEqual((l["map_id"], l["level"]), ("104040000", "verified"))
        lab = cv2.imread(str(ROOT / "lab_titles" / "henesys_hunting_ground_1.png"))
        x1, y1, x2, y2 = maplib.TITLE_ROI
        for f in ("hhg1_a.png", "hhg1_b.png"):
            area = cv2.imread(str(FIX / f))[y1:y2, x1:x2]
            self.assertGreaterEqual(cv2.minMaxLoc(cv2.matchTemplate(area, lab, cv2.TM_CCOEFF_NORMED))[1], maplib.TITLE_MIN)
        for p in ("forest_south_of_ellinia", "perion_street_corner"):            # no recorded Cosmic frames: "strong"
            self.assertEqual(self.data["links"][p]["cosmic"]["level"], "strong")

    def test_packs_and_recognition_inputs_unchanged(self):
        """Step 1 is additive: the packs load exactly as before (ids, Cosmic lab titles of the same 3 packs)."""
        import os
        os.environ["MSBOT_LAB"] = "1"
        try:
            got = {p.id: p.title is not None for p in maplib.load_packs()}
        finally:
            os.environ.pop("MSBOT_LAB", None)
        self.assertEqual(sorted(got), self.packs)
        self.assertEqual(sorted(p for p, t in got.items() if t),
                         ["forest_south_of_ellinia", "henesys_hunting_ground_1", "perion_street_corner"])


if __name__ == "__main__":
    unittest.main()
