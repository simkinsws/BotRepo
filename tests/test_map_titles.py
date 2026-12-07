"""Self-service map-title calibration store + validation (msbot.map_titles). Display only. Lossless fixtures cut from
existing Cosmic lab frames (tests/fixtures/map_titles: top-left 430x215 px, original coordinates). Temp catalogs and
temp stores only - the repo catalog and data folders are never written."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import cv2

from msbot import geometry_catalog as GC
from msbot import title_check as TC
from msbot.map_import import IMPORT_DIR
from msbot.map_titles import MapTitleStore

FIX = Path(__file__).resolve().parent / "fixtures" / "map_titles"
META = json.loads((FIX / "fixtures.json").read_text(encoding="utf-8"))
REPO = GC.ROOT
HHG1, HHG2, HHG3, MG = "104040000", "104040001", "104040002", "104030001"
T = {HHG1: cv2.imread(str(REPO / "titles/cosmic/104040000.png")), HHG2: cv2.imread(str(REPO / "titles/cosmic/104040001.png"))}


def fx(name):
    return cv2.imread(str(FIX / f"{name}.png")), tuple(META[name]["rect"]), META[name]["t"]


def title_rect(frame, rect, template):
    """Where `template` sits in the title band (the user's selection in the future dialog)."""
    x1, y1, x2, y2 = TC.title_roi(rect, frame.shape)
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(frame[y1:y2, x1:x2], template, cv2.TM_CCOEFF_NORMED))
    h, w = template.shape[:2]
    return (x1 + x, y1 + y, x1 + x + w, y1 + y + h)


class Clock:
    t = 1000.0

    def __call__(self):
        self.t += 1; return self.t


class Base(unittest.TestCase):
    builtin = (HHG1, HHG2)                                   # built-in Cosmic titles kept in the temp catalog

    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        root = self.d / "catalog"
        shutil.copytree(REPO / "source", root / "source", ignore=shutil.ignore_patterns(IMPORT_DIR))   # development maps
        shutil.copy(REPO / "map_names.json", root)
        for m in self.builtin:
            for sub in ("titles", "title_bands"):
                (root / sub / "cosmic").mkdir(parents=True, exist_ok=True)
                shutil.copy(REPO / sub / "cosmic" / f"{m}.png", root / sub / "cosmic" / f"{m}.png")
        GC.build(root)
        self.store = MapTitleStore(self.d / "user", clock=Clock())
        self.cat = GC.Catalog(root, user_titles=self.store)

    def submit(self, mid, name, template, rect_override=None, source="live"):
        frame, rect, _ = fx(name)
        return self.store.submit(self.cat, "cosmic", mid, frame, rect, rect_override or title_rect(frame, rect, template), source)

    def live(self, *names):
        return [(META[n]["t"], fx(n)[0], tuple(META[n]["rect"])) for n in names]


class TestCorrectCalibration(Base):
    builtin = (HHG1,)                                        # HHG II is NOT built in: the user calibrates it

    def test_hhg2_calibrated_while_hhg1_exists_becomes_active_only_after_live_confirmation(self):
        r, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.assertTrue(r.ok, r.reasons); self.assertEqual(self.store.status("cosmic", HHG2), dict(state="pending", active=None))
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1])                  # pending is never active
        c = self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), user_confirmed=True)
        self.assertTrue(c.ok, c.reasons); self.cat.reload_titles()
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1, HHG2])
        for name, mid in (("hhg2_a", HHG2), ("hhg1_a", HHG1)):                                # both maps identified
            frame, rect, _ = fx(name)
            self.assertEqual(TC.decide(TC.observe(frame, self.cat.titles("cosmic"), TC.title_roi(rect, frame.shape)))[:2],
                             ("MATCH", mid))

    def test_map_without_geometry_title_only_lifecycle(self):
        """R-B8: a map WITHOUT catalog geometry can be calibrated by title only (no alignment check) and is then
        identified. Stand-in data: the HHG II title / frames are submitted as HHG III (no geometry in the catalog); the
        user's live confirmation is what vouches for the map identity on a real title-only calibration."""
        self.assertFalse(self.cat.has(HHG3))
        r, v = self.submit(HHG3, "hhg2_a", T[HHG2])
        self.assertTrue(r.ok, r.reasons); self.assertNotIn("geometry alignment", r.checks)
        c = self.store.confirm(self.cat, "cosmic", HHG3, v, self.live("hhg2_a", "hhg2_b"), user_confirmed=True)
        self.assertTrue(c.ok, c.reasons); self.cat.reload_titles()
        self.assertIn(HHG3, [m for m, _ in self.cat.titles("cosmic")])
        frame, rect, _ = fx("hhg2_b")
        self.assertEqual(TC.decide(TC.observe(frame, self.cat.titles("cosmic"), TC.title_roi(rect, frame.shape)))[:2],
                         ("MATCH", HHG3))

    def test_persistence_across_restarts(self):
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), True)
        fresh = MapTitleStore(self.store.root)                                                # new process
        self.assertEqual(list(fresh.active("cosmic")), [HHG2])
        self.assertEqual(self.store.root.parts[-1], "user")                                  # never in the catalog
        self.assertFalse((self.cat.root / "titles" / "cosmic" / f"{HHG2}.png").exists())

    def test_live_confirmation_needs_user_consent_two_frames_and_bright_titles(self):
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.assertFalse(self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), False).ok)
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        c = self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a"), True)          # one frame only
        self.assertFalse(c.ok); self.assertIn("live frames", " ".join(c.reasons))
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        c = self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_fade"), True)
        self.assertFalse(c.ok); self.assertIn("UNRELIABLE", " ".join(c.reasons))              # fade frame
        self.assertEqual(self.store.status("cosmic", HHG2), dict(state="rejected", active=None))


class TestRejections(Base):
    def test_duplicate_title_for_another_map_is_rejected(self):
        r, _ = self.submit(MG, "hhg1_a", T[HHG1])               # HHG I title submitted as Mushroom Garden
        self.assertFalse(r.ok)
        self.assertFalse(r.checks["self-match and screen ambiguity"][0])
        self.assertFalse(r.checks["reverse ambiguity"][0])     # also accepted on HHG I's reference band
        self.assertFalse(r.checks["geometry alignment"][0])
        self.assertEqual(self.store.status("cosmic", MG), dict(state="rejected", active=None))

    def test_incorrect_map_selection_is_rejected(self):
        r, _ = self.submit(MG, "hhg2_a", T[HHG2])               # HHG II on screen, Mushroom Garden selected
        self.assertFalse(r.ok); self.assertFalse(r.checks["geometry alignment"][0])
        self.assertFalse(r.checks["self-match and screen ambiguity"][0])

    def test_maps_without_geometry_are_title_only_and_bad_ids_are_rejected(self):
        r, _ = self.submit(HHG3, "hhg1_a", T[HHG1])             # named map without geometry: title only ...
        self.assertTrue(r.checks["geometry"][0]); self.assertIn("title only", r.checks["geometry"][1])
        self.assertNotIn("geometry alignment", r.checks)         # ... no alignment check ...
        self.assertFalse(r.ok)                                   # ... but HHG I's title on screen is still ambiguous
        self.assertFalse(r.checks["self-match and screen ambiguity"][0])
        r, v = self.submit("999999999", "hhg1_a", T[HHG1])      # numeric id without a name: unknown map
        self.assertFalse(r.ok); self.assertIn("unknown map", r.reasons[0])
        r, v = self.submit("12ab", "hhg1_a", T[HHG1])
        self.assertFalse(r.ok); self.assertIsNone(v)

    def test_evidence_quality(self):
        frame, rect, _ = fx("hhg1_a"); tr = title_rect(frame, rect, T[HHG1])
        r, _ = self.submit(HHG1, "hhg1_a", T[HHG1], source="jpg")
        self.assertFalse(r.checks["lossless source"][0])
        r, _ = self.submit(HHG1, "hhg1_a", T[HHG1], rect_override=(tr[0], tr[1] + 60, tr[2], tr[3] + 60))
        self.assertFalse(r.checks["location"][0])                                              # not in the band
        r, _ = self.submit(HHG1, "hhg1_a", T[HHG1], rect_override=(tr[0] + 20, tr[1], tr[2] - 30, tr[3]))
        self.assertFalse(r.checks["completeness"][0]); self.assertIn("cut", r.checks["completeness"][1])
        r, _ = self.submit(HHG2, "hhg2_fade", T[HHG2])
        self.assertFalse(r.checks["brightness"][0])                                            # fade frame

    def test_reference_band_missing_for_a_titled_map_is_rejected(self):
        (self.cat.root / "title_bands" / "cosmic" / f"{HHG2}.png").unlink()
        r, _ = self.submit(HHG1, "hhg1_a", T[HHG1])
        self.assertFalse(r.ok); self.assertFalse(r.checks["reference bands"][0])


class TestSimilarNames(Base):
    builtin = (HHG2,)                                        # HHG II built in; the user calibrates HHG I

    def test_hhg1_is_accepted_next_to_hhg2_but_a_shortened_title_is_not(self):
        r, _ = self.submit(HHG1, "hhg1_a", T[HHG1])
        self.assertTrue(r.ok, r.reasons)                       # both directions distinguish I and II
        short = T[HHG1][:, :120]                               # "Henesys Hunting Gro..." - no final letter
        frame, rect, _ = fx("hhg1_a"); tr = title_rect(frame, rect, T[HHG1])
        r, _ = self.submit(HHG1, "hhg1_a", short, rect_override=(tr[0], tr[1], tr[0] + 120, tr[3]))
        self.assertFalse(r.ok)


class TestStates(Base):
    builtin = (HHG1,)

    def confirmed(self):
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.assertTrue(self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), True).ok)
        return v

    def test_failed_replacements_keep_the_active_calibration_and_a_good_one_replaces_it(self):
        v1 = self.confirmed()
        r, v2 = self.submit(HHG2, "hhg2_fade", T[HHG2]); self.assertFalse(r.ok)                 # bad attempt
        self.assertEqual(self.store.status("cosmic", HHG2), dict(state="rejected", active=v1))
        _, v3 = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.store.confirm(self.cat, "cosmic", HHG2, v3, self.live("hhg2_a", "hhg2_b"), user_confirmed=False)
        self.assertEqual(self.store.status("cosmic", HHG2)["active"], v1)                       # still the old one
        _, v4 = self.submit(HHG2, "hhg2_b", T[HHG2])
        self.assertTrue(self.store.confirm(self.cat, "cosmic", HHG2, v4, self.live("hhg2_a", "hhg2_b"), True).ok)
        rec = self.store.record("cosmic", HHG2)
        self.assertEqual([x["state"] for x in rec["versions"]], ["recalibrated", "rejected", "rejected", "confirmed"])
        self.assertEqual(self.store.status("cosmic", HHG2)["active"], v4)

    def test_delete_deactivates(self):
        self.confirmed(); self.assertTrue(self.store.delete("cosmic", HHG2))
        self.assertEqual(self.store.active("cosmic"), {}); self.cat.reload_titles()
        self.assertEqual([m for m, _ in self.cat.titles("cosmic")], [HHG1])

    def test_corrupted_files_make_the_calibration_inactive_and_can_be_redone(self):
        self.confirmed(); d = self.store.root / "cosmic" / HHG2
        png = next(d.glob("v*/title.png")); png.write_bytes(png.read_bytes()[:-20])           # damaged image
        self.assertEqual(self.store.active("cosmic"), {}); self.assertTrue(self.store.problems)
        (d / "record.json").write_text("{broken")                                              # damaged record
        self.assertEqual(self.store.status("cosmic", HHG2)["state"], "corrupt")
        self.assertEqual(self.store.active("cosmic"), {})
        r, v = self.submit(HHG2, "hhg2_a", T[HHG2])                                            # recalibrate
        self.assertTrue(r.ok); self.assertTrue(list(d.glob("record.corrupt.*.json")))         # broken file kept aside
        self.assertTrue(self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), True).ok)

class TestIsolation(unittest.TestCase):
    def test_no_recognition_decision_or_safety_module_uses_the_calibration_store(self):
        src = REPO.parent / "msbot"
        for f in list((src / "farm").glob("*.py")) + list((src / "perception").glob("*.py")) + [
                src / "engine.py", src / "maplib.py", src / "capture.py", src / "ui" / "farm_panel.py"]:
            self.assertNotIn("map_titles", f.read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
