"""0.1.7 Classic registration confirmation (owner-approved 2026-12-14). The constants CLASSIC_ART_MARGIN_OK and
CLASSIC_RULE_CLIENTS in msbot/smart_patrol/localize.py are PROVISIONAL. Evidence:
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/README.md section 13 and REGISTRATION_ROOT_CAUSE.md.

- client None / "cosmic": exactly today's provider. The Classic rule never runs (floor_on_edge is never computed).
- client "classic": a peak confirms (confidence FLOOR_OK) when its art margin >= CLASSIC_ART_MARGIN_OK AND
  floor_on_edge >= FLOOR_OK. Either criterion alone never confirms; a margin >= ART_MARGIN_OK confirms as before.
- On the stored Classic recordings (skipped when they are not present), a sample of the C0-located minimaps:
  - under "classic", the verified map confirms on every sampled crop, at the art correlation's global peak over the
    whole search range (the Classic minimap window scrolls vertically with the character: FSoE dy -3 .. -58 in this
    recording; x does not move: HHG I dx -2, FSoE dx -4);
  - under None and "cosmic", nothing confirms (today);
  - the closest wrong maps never confirm: 105040305 (a higher art margin, floors do not fit) and 101010103 (the
    floors fit, no art peak)."""
import glob
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from msbot import geometry as G
from msbot import geometry_catalog as GC
from msbot.smart_patrol import localize as L

RECORDINGS = Path("C:/GIT/MapleStoryFarmingBot/research/l1_coverage/classic")
C0 = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/c0_before_46d0873.json")
SETS = [("dev_hhg1_omw_stump", "henesys_hunting_ground_1", "104040000", -2),
        ("val_hhg1", "henesys_hunting_ground_1", "104040000", -2),
        ("val_ellinia_south", "forest_south_of_ellinia", "100040000", -4)]
CAT = GC.Catalog(GC.ROOT)


def provider(mid, client=None):
    e = CAT.maps[mid]
    if client is None:
        return L.RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])
    return L.RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"], client=client)


class TestRule(unittest.TestCase):
    """Controlled art / floor values: the peak at (0, 0) with art `peak`, every other offset 0.5."""

    def peak(self, client, peak, fe):
        r = provider("104040000", client)
        r._art = lambda crop, geo, dx, dy: peak if (dx, dy) == (0, 0) else 0.5
        calls = []
        r._fe = lambda crop, geo, dx, dy: calls.append((dx, dy)) or fe
        return r._peak(np.zeros((10, 10, 3), np.uint8), 0, 0), calls

    def test_constants_are_the_approved_provisional_values(self):
        self.assertEqual((L.CLASSIC_ART_MARGIN_OK, L.CLASSIC_RULE_CLIENTS, L.ART_MARGIN_OK, L.FLOOR_OK),
                         (0.068, ("classic",), 0.15, 0.80))

    def test_cosmic_and_unidentified_are_todays_rule(self):
        for client in (None, "cosmic"):
            (dx, dy, conf), calls = self.peak(client, 0.6, 0.95)                    # margin 0.1, floors fit
            self.assertEqual((dx, dy, conf), (0, 0, round(L.FLOOR_OK * 0.1 / L.ART_MARGIN_OK, 6)), client)
            self.assertLess(conf, L.FLOOR_OK); self.assertEqual(calls, [], client)   # no floor check at all
            self.assertEqual(self.peak(client, 0.7, 0.95)[0][2], 1.0)               # margin 0.2: confirmed as before
        self.assertIsNone(provider("104040000").client)

    def test_classic_needs_both_criteria(self):
        (dx, dy, conf), calls = self.peak("classic", 0.6, 0.85)                      # margin 0.1 + floors 0.85
        self.assertEqual((dx, dy, conf, calls), (0, 0, L.FLOOR_OK, [(0, 0)]))
        self.assertEqual(self.peak("classic", 0.569, 0.80)[0][2], L.FLOOR_OK)       # margin 0.069, floors at the limit
        for below in (0.567, 0.56):                                                  # margin 0.067 / the former 0.06
            self.assertLess(self.peak("classic", below, 0.95)[0][2], L.FLOOR_OK)
        conf = self.peak("classic", 0.6, 0.79)[0][2]                                 # margin only
        self.assertEqual(conf, round(L.FLOOR_OK * 0.1 / L.ART_MARGIN_OK, 6))
        (_, _, conf), calls = self.peak("classic", 0.55, 0.99)                       # floors only (margin 0.05)
        self.assertEqual((conf, calls), (round(L.FLOOR_OK * 0.05 / L.ART_MARGIN_OK, 6), []))
        (_, _, conf), calls = self.peak("classic", 0.7, 0.10)                        # margin >= ART_MARGIN_OK: as before
        self.assertEqual((conf, calls), (1.0, []))


@unittest.skipUnless(RECORDINGS.is_dir() and C0.is_file(), "the stored Classic recordings are not present")
class TestOnTheStoredClassicRecordings(unittest.TestCase):
    """5 C0-located minimaps per recording, evenly spaced; each call on a FRESH provider (a full search). The full set
    (90 crops x 299 maps) is the evidence script c3r_validate.py."""

    @classmethod
    def setUpClass(cls):
        rows = json.loads(C0.read_text(encoding="utf-8"))
        cls.crops = {}
        for rec, pack, _, _ in SETS:
            files = sorted(glob.glob(str(RECORDINGS / rec / "frame_*.png")))[::2]
            got = [(f, r["minimap"]) for f, r in zip(files, rows[f"{rec} as {pack}"]) if r["minimap"]]
            cls.crops[rec] = [cv2.imread(f)[y1:y2, x1:x2] for f, (x1, y1, x2, y2) in got[::max(1, len(got) // 5)][:5]]

    def fresh(self, mid, client, crop):
        return provider(mid, client)(crop)

    def test_the_verified_map_confirms_only_under_classic(self):
        for rec, _, mid, x in SETS:
            geo = provider(mid).geo
            for crop in self.crops[rec]:
                dx, dy, conf = self.fresh(mid, "classic", crop)
                dxs, dys = G.search_range(crop.shape, geo)
                m = G.art_corr_map(crop, geo, dxs, dys); iy, ix = np.unravel_index(np.nanargmax(m), m.shape)
                self.assertEqual((conf, dx, dy), (L.FLOOR_OK, x, dys[iy]), rec); self.assertEqual(dxs[ix], x, rec)
                for client in (None, "cosmic"):
                    self.assertLess(self.fresh(mid, client, crop)[2], L.FLOOR_OK, (rec, client))

    def test_the_closest_wrong_maps_never_confirm(self):
        for wrong in ("105040305", "101010103"):
            for crop in self.crops["val_ellinia_south"]:
                self.assertLess(self.fresh(wrong, "classic", crop)[2], L.FLOOR_OK, wrong)

    def test_a_confirmed_classic_provider_tracks_and_votes(self):
        reg = provider("104040000", "classic")
        out = [reg(c) for c in self.crops["dev_hhg1_omw_stump"] * 2]
        self.assertTrue(all(o[2] >= L.FLOOR_OK and o[:2] == (-2, 12) for o in out))   # HHG I: a static window
        self.assertEqual(reg.registrations, 1)                     # one full search, then tracking / the vote


class TestWiring(unittest.TestCase):
    """0.1.7 integration: the app's registration gets the identified client; the default stays today's provider."""

    def test_assembly_passes_the_client(self):
        from msbot.smart_patrol import assembly
        self.assertIsNone(assembly.registration(CAT, "104040000")[1].client)
        self.assertEqual(assembly.registration(CAT, "104040000", client="classic")[1].client, "classic")
        self.assertEqual(assembly.registration(CAT, "104040000", client="cosmic")[1].client, "cosmic")


if __name__ == "__main__":
    unittest.main()
