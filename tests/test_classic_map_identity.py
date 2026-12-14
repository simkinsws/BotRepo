"""0.1.7 Classic compatibility C3: Classic map identity from the repository's own data (offline).

Only maps whose identity was verified OFFLINE on stored Classic recordings (tools/link_packs.py CLASSIC_VERIFIED;
evidence C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/README.md, C3) have Classic catalog
titles (titles/classic/<id>.png = the pack's own Classic title) and a lossless reference band (title_bands/classic,
cut from a recorded Classic frame). Checked here:
- the client-scoped catalog identification (geometry_catalog.recognition_titles(catalog, "classic")) is exactly those
  maps, with the Classic pictures - never a Cosmic lab title (linked_titles: Cosmic only);
- each Classic title identifies its map on its recorded Classic band and on no other Classic band; Cosmic titles do not
  match a Classic band and Classic titles do not match the Cosmic bands / recorded Cosmic frames (no cross-client
  identity);
- Cosmic is unchanged: the same ids and the same pictures as before;
- on the stored Classic recordings (skipped when they are not present): the catalog's Classic titles MATCH the
  verified map on the frames the C0 run located a minimap on."""
import glob
import json
import sys
import unittest
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import link_packs as LP  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot import title_check as TC  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "map_titles"
RECORDINGS = Path("C:/GIT/MapleStoryFarmingBot/research/l1_coverage/classic")
C0 = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/c0_before_46d0873.json")
VERIFIED = {pack: mid for pack, (mid, _) in LP.CLASSIC_VERIFIED.items()}


def on_band(band, titles):
    return TC.decide(TC.observe(band, titles, (0, 0, band.shape[1], band.shape[0])))


class TestClassicCatalogTitles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        GC.reload_linked_titles()
        cls.cat = GC.Catalog(GC.ROOT)
        cls.classic = dict(GC.recognition_titles(cls.cat, "classic"))
        cls.cosmic = dict(GC.recognition_titles(cls.cat, "cosmic"))

    def test_exactly_the_verified_maps(self):
        self.assertEqual(sorted(self.classic), sorted(VERIFIED.values()))
        self.assertEqual(sorted(self.cat.title_ids("classic")), sorted(VERIFIED.values()))
        self.assertEqual(GC.linked_titles(GC.ROOT, "classic"), {})               # never a Cosmic lab title
        for pack, mid in VERIFIED.items():
            self.assertTrue(self.cat.has(mid), mid)                               # with geometry
            self.assertEqual((GC.ROOT / "titles" / "classic" / f"{mid}.png").read_bytes(),
                             (ROOT / "maps" / pack / "title.png").read_bytes(), mid)
            self.assertIsNotNone(self.cat.title_band("classic", mid), mid)       # the calibration's reference band

    def test_cosmic_unchanged(self):
        self.assertEqual(sorted(self.cosmic), ["100040000", "101040000", "104040000", "104040001"])
        self.assertEqual(sorted(self.cat.title_ids("cosmic")), ["104040000", "104040001"])
        for mid, pack in (("100040000", "forest_south_of_ellinia"), ("101040000", "perion_street_corner")):
            self.assertTrue((self.cosmic[mid] == cv2.imread(str(ROOT / "lab_titles" / f"{pack}.png"))).all(), mid)
        for mid in ("104040000", "104040001"):
            self.assertTrue((self.cosmic[mid] == self.cat.builtin_title("cosmic", mid)).all(), mid)

    def test_each_title_on_its_own_recorded_band_only(self):
        titles = sorted(self.classic.items())
        for mid in self.classic:
            band = self.cat.title_band("classic", mid)
            st, got, why = on_band(band, titles)
            self.assertEqual((st, got), ("MATCH", mid), why)
            self.assertEqual(on_band(band, sorted(self.cosmic.items()))[0], "NONE", mid)     # no Cosmic title on it
            for other, t in titles:
                if other != mid:
                    self.assertNotEqual(on_band(band, [(other, t)])[0], "MATCH", (mid, other))

    def test_classic_titles_never_match_cosmic_pictures(self):
        titles = sorted(self.classic.items())
        bands = [self.cat.title_band("cosmic", m) for m in self.cat.title_ids("cosmic")]
        for band in bands:
            self.assertEqual(on_band(band, titles)[0], "NONE")
        fx = json.loads((FIX / "fixtures.json").read_text(encoding="utf-8"))
        for name in ("hhg1_a", "hhg1_b", "hhg2_a", "hhg2_b"):                    # recorded Cosmic frames
            img = cv2.imread(str(FIX / f"{name}.png"))
            self.assertEqual(TC.decide(TC.observe(img, titles, TC.title_roi(tuple(fx[name]["rect"]), img.shape)))[0],
                             "NONE", name)


@unittest.skipUnless(RECORDINGS.is_dir() and C0.is_file(), "the stored Classic recordings are not present")
class TestOnTheStoredClassicRecordings(unittest.TestCase):
    """The C0 run's located minimaps (every 2nd frame), as in the C3 evidence script."""

    def test_the_catalog_identifies_the_verified_map(self):
        cat = GC.Catalog(GC.ROOT)
        titles = GC.recognition_titles(cat, "classic")
        rows = json.loads(C0.read_text(encoding="utf-8"))
        for rec, pack in (("dev_hhg1_omw_stump", "henesys_hunting_ground_1"), ("val_hhg1", "henesys_hunting_ground_1"),
                          ("val_ellinia_south", "forest_south_of_ellinia")):
            files = sorted(glob.glob(str(RECORDINGS / rec / "frame_*.png")))[::2]
            got = {}
            for f, r in list(zip(files, rows[f"{rec} as {pack}"]))[::5]:
                if r["minimap"]:
                    img = cv2.imread(f)
                    st, mid, _ = TC.decide(TC.observe(img, titles, TC.title_roi(tuple(r["minimap"]), img.shape)))
                    got[(st, mid)] = got.get((st, mid), 0) + 1
            want = VERIFIED.get(pack)
            self.assertEqual(list(got), [("MATCH", want)] if want else [("NONE", None)], (rec, got))


if __name__ == "__main__":
    unittest.main()
