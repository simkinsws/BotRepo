"""Map architecture step 2: the start-up map check identifies the CLIENT-SCOPED CATALOG map id (no map pack needed).
Offline: recorded lossless Cosmic frames (tests/fixtures/map_titles: HHG I, HHG II, a fade) + the Mushroom Garden title
band saved by the user's live calibration (mg_band.png / mg_title.png). The wrong-map guard is NOT changed; its pack
recogniser is only compared here."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot import geometry_catalog as GC
from msbot import maplib
from msbot import title_check as TC
from msbot.config import ConfigStore
from tests import synthetic as S

FIX = Path(__file__).resolve().parent / "fixtures" / "map_titles"
HHG1, HHG2, MG, PSC = "104040000", "104040001", "104030001", "101040000"


def img(name):
    return cv2.imread(str(FIX / f"{name}.png"))


def covered(frame):
    f = frame.copy(); f[0:120, 0:430] = (40, 40, 40); return f      # a window over the top-left (minimap title)


class CalibratedCatalog(GC.Catalog):
    """The real catalog (identity, labels, pack links) + the user's Mushroom Garden calibration (as data_lab does)."""
    extra = ()

    def titles(self, client):
        got = dict(super().titles(client))
        if client == "cosmic":
            got.update(self.extra)
        return sorted(got.items())


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old = os.environ.get("MSBOT_LAB"); os.environ["MSBOT_LAB"] = "1"
        try:
            cls.packs = maplib.load_packs() + [maplib.unknown_pack()]      # Cosmic lab titles of the 3 linked packs
        finally:
            os.environ.pop("MSBOT_LAB", None) if old is None else os.environ.__setitem__("MSBOT_LAB", old)

    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        self.cat = CalibratedCatalog(GC.ROOT); self.cat.extra = ((MG, img("mg_title")),)

    def session(self, frames, client="cosmic", catalog="default"):
        from msbot.maps_app import MapSession
        frames = list(frames)
        s = MapSession(self.store, self.packs, grab=lambda: frames.pop(0) if len(frames) > 1 else frames[0],
                       catalog=self.cat if catalog == "default" else catalog, client=client)
        s.sleep = mock.Mock(); s.choose = mock.Mock(return_value=True); s.open_window = mock.Mock()
        return s

    def opened(self, s):
        self.assertTrue(s.start())
        if s.open_window.called:
            return s.open_window.call_args[0][0]
        return None


class TestStartupIdentity(Base):
    def test_calibrated_map_without_a_pack_is_recognised(self):
        """Acceptance case: Mushroom Garden 104030001 (calibrated, no linked pack) is recognised by its catalog id;
        the Unknown map setup opens (Practice only rules unchanged) - no chooser, no guessed pack."""
        s = self.session([img("mg_band")])
        p = self.opened(s)
        self.assertTrue(maplib.is_unknown(p)); s.choose.assert_not_called()
        self.assertEqual(s.identity, ("cosmic", MG, "Mushroom Garden (Hidden Street)", None))
        self.assertEqual(s.sleep.call_count, 1)                                  # 2 agreeing pictures

    def test_linked_pack_opens_as_before(self):
        p = self.opened(self.session([img("hhg1_a"), img("hhg1_b")]))
        self.assertEqual(p.id, "henesys_hunting_ground_1")
        self.assertEqual(p.id, maplib.recognised(img("hhg1_a"), self.packs).id)   # same result as the pack recogniser

    def test_builtin_title_without_pack(self):
        s = self.session([img("hhg2_a"), img("hhg2_b")])
        self.assertTrue(maplib.is_unknown(self.opened(s)))
        self.assertEqual(s.identity[:2], ("cosmic", HHG2)); self.assertIsNone(s.identity[3])

    def test_geometry_is_not_required(self):
        """Perion Street Corner: linked pack title, catalog id 101040000 WITHOUT geometry - still recognised. Map
        coverage imported its geometry, so the catalog here leaves it out (as before the import)."""
        self.cat._valid = self.cat._valid - {PSC}
        t = next(p.title for p in self.packs if p.id == "perion_street_corner")
        f = np.zeros((215, 430, 3), np.uint8); f[40:40 + t.shape[0], 60:60 + t.shape[1]] = t
        s = self.session([f])
        self.assertEqual(self.opened(s).id, "perion_street_corner")
        self.assertEqual(s.identity[1], PSC); self.assertFalse(self.cat.has(PSC))

    def test_unknown_obscured_and_ambiguous_titles_ask_the_user(self):
        cases = {"unknown": [np.zeros((215, 430, 3), np.uint8)],
                 "obscured": [covered(img("hhg1_a"))],
                 "not calibrated": [img("mg_band")]}
        for why, frames in cases.items():
            if why == "not calibrated":
                self.cat = CalibratedCatalog(GC.ROOT)                             # no MG calibration
            s = self.session(frames)
            self.assertIsNone(self.opened(s), why); self.assertIsNotNone(s.choose.call_args.kwargs["note"], why)
            self.assertIsNone(s.identity, why)
        cat = CalibratedCatalog(GC.ROOT); cat.extra = (("999999999", img("mg_title")), (MG, img("mg_title")))
        s = self.session([img("mg_band")], catalog=cat)                           # two ids, same title: AMBIGUOUS
        self.assertIsNone(self.opened(s)); self.assertIsNone(s.identity)
        self.assertEqual(TC.decide(TC.observe(img("mg_band"), cat.titles("cosmic")))[0], "AMBIGUOUS")

    def test_transitions_need_two_agreeing_pictures(self):
        fade = TC.decide(TC.observe(img("hhg2_fade"), self.cat.titles("cosmic")))[0]
        self.assertEqual(fade, "UNRELIABLE")                                      # dimmed title is never identified
        s = self.session([img("hhg2_fade"), img("hhg2_a"), img("hhg2_b")])
        self.opened(s); self.assertEqual(s.identity[1], HHG2); self.assertEqual(s.sleep.call_count, 2)
        s = self.session([img("hhg1_a"), img("hhg2_a"), img("hhg2_b")])           # map change between pictures
        self.opened(s); self.assertEqual(s.identity[1], HHG2)                     # one HHG I picture never confirms
        s = self.session([img("hhg1_a"), img("hhg2_a"), img("hhg1_b"), img("hhg2_b"), img("hhg1_a"), img("hhg2_a")])
        self.assertIsNone(self.opened(s)); s.choose.assert_called_once()          # never two agreeing: ask

    def test_client_isolation(self):
        """Classic: only its own catalog titles (0.1.7 C3: the offline-verified maps, titles/classic = the packs'
        Classic titles), never a Cosmic lab title -> Cosmic evidence is never used for Classic, and the Classic titles
        do not identify the recorded Cosmic pictures."""
        classic = self.cat.titles("classic")
        self.assertEqual([m for m, _ in classic], ["100040000", "104040000"])
        for mid, t in classic:
            self.assertEqual((GC.ROOT / "titles" / "classic" / f"{mid}.png").read_bytes(),
                             (Path(GC.ROOT).parent / "maps" / {"100040000": "forest_south_of_ellinia",
                                                               "104040000": "henesys_hunting_ground_1"}[mid]
                              / "title.png").read_bytes())
        s = self.session([img("hhg1_a"), img("hhg1_b")], client="classic")
        self.assertEqual([m for m, _ in s.recognition_titles()], ["100040000", "104040000"])   # no linked lab title
        self.assertIsNone(self.opened(s)); self.assertIsNone(s.identity)

    def test_without_catalog_the_pack_path_is_unchanged(self):
        s = self.session([img("hhg1_a")], client=None, catalog=None)
        self.assertEqual(self.opened(s).id, "henesys_hunting_ground_1"); self.assertIsNone(s.identity)


class TestComparedWithThePackGuardRecogniser(Base):
    """Offline comparison with the recogniser the wrong-map guard uses (maplib.recognised over the pack titles):
    the catalog recogniser never contradicts it; it only adds ids that have no pack, and refuses dimmed titles."""

    def test_no_contradiction_on_recorded_frames(self):
        from msbot.maps_app import MapSession
        s = MapSession(self.store, self.packs, catalog=self.cat, client="cosmic")
        titles = s.recognition_titles()
        links = {v["cosmic"]: p for p, v in GC.pack_links().items()}
        table = {}
        for name in ("hhg1_a", "hhg1_b", "hhg2_a", "hhg2_b", "hhg2_fade", "mg_band"):
            f = img(name)
            old = maplib.recognised(f, self.packs)
            status, mid, _ = TC.decide(TC.observe(f, titles))
            table[name] = (old.id if old else None, status, mid)
            if status == "MATCH" and old is not None:
                self.assertEqual(links.get(mid), old.id, name)                    # same map when both decide
            if old is not None and status != "MATCH":                             # only the documented F1 case
                self.assertEqual((name, status), ("hhg2_fade", "UNRELIABLE"))
        # hhg2_fade (screen fading INTO HHG II): the pack recogniser - used by the unchanged wrong-map guard - reads
        # HHG I on the dimmed title (known F1 / "map guard fade limitation"); the catalog recogniser refuses it.
        self.assertEqual(table, {
            "hhg1_a": ("henesys_hunting_ground_1", "MATCH", HHG1), "hhg1_b": ("henesys_hunting_ground_1", "MATCH", HHG1),
            "hhg2_a": (None, "MATCH", HHG2), "hhg2_b": (None, "MATCH", HHG2),
            "hhg2_fade": ("henesys_hunting_ground_1", "UNRELIABLE", None), "mg_band": (None, "MATCH", MG)})


if __name__ == "__main__":
    unittest.main()
