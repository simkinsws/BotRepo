"""Map architecture step 6: the OBSERVED map, its preview and the React data follow the game while idle - without a
restart, without stale pictures, and WITHOUT switching the operational set-up / farm values automatically."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2

from msbot import geometry_catalog as GC
from msbot import maplib
from tests.test_map_display import MG, HHG1, MG_TITLE, REPO, Clock, WithMG, frame, result
from tests.test_modern_ui import HAVE
from tests.client_isolation import setUpModule, tearDownModule  # noqa: F401  (an unidentified client, as run alone)

HHG1_TITLE = cv2.imread(str(REPO / "titles/cosmic/104040000.png"))


def tree(d):
    d = Path(d)
    return {str(f.relative_to(d)): f.read_bytes() for f in sorted(d.rglob("*")) if f.is_file()} if d.exists() else {}


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestDynamic(unittest.TestCase):
    def window(self, lab=True):
        from msbot.config import ConfigStore
        from msbot.ui.modern.window import ModernWindow
        from msbot.ui import status_service as SS
        from msbot.ui.page_data import PageData
        from tests import synthetic as S
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        maplib.build_profile(st, maplib.unknown_pack())
        st.save_app({"window_title": "MapleStory", "active_profile": maplib.UNKNOWN_MAP_ID, "overlay": False})
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"} if lab else {}, clear=False):
            if not lab:
                os.environ.pop("MSBOT_LAB", None)
            w = ModernWindow(st); self.addCleanup(w.close)
        c = w.classic; self.clk = Clock()
        if c.geo_title is not None:
            c.geo_title.clock = self.clk; c.geometry.catalog = GC.Catalog(REPO)     # no MG calibration yet
        svc = SS.for_window(w)
        return w, c, svc, PageData(w, svc.map_preview), st

    def see(self, c, img, n=2):
        for _ in range(n):
            self.clk.t += 0.6; c._observe_map(result(img))

    def test_saving_a_title_calibration_updates_everything_without_restart(self):
        w, c, svc, pd, _ = self.window()
        self.see(c, frame(MG, MG_TITLE))
        self.assertIsNone(svc.extra_fn()["map_observed"]["id"])                 # not calibrated: not recognised
        self.assertIsNone(svc.extra_fn()["map_preview"]["id"])
        c.geometry.catalog = WithMG(REPO)                                      # what calibrate_map_title does on save:
        c.geo_title.reset("map titles changed")                                # a new catalog object + reset
        self.see(c, frame(MG, MG_TITLE))
        x = svc.extra_fn()
        self.assertEqual((x["map_observed"]["id"], x["map_preview"]["id"]), (MG, MG))
        self.assertIs(svc.map_preview.catalog, c.geometry.catalog)            # the preview follows the CURRENT catalog
        self.assertEqual(svc.map_preview.payload(MG)["id"], MG)
        self.assertEqual(pd.maps()["observed"]["id"], MG)

    def test_idle_transitions_update_the_observed_map_only(self):
        w, c, svc, pd, st = self.window()
        c.geometry.catalog = WithMG(REPO)
        c.use_map_settings(MG, linked=False)                                   # the bot was opened for MG
        cfg, setup = c.farm.cfg, c.farm.expected_map()
        before = tree(st.root / "map_settings"), tree(st.root / "character"), tree(st.profiles_dir)
        self.see(c, frame(MG, MG_TITLE)); x = svc.extra_fn()
        self.assertEqual((x["map_observed"]["id"], x["settings_map"]["id"]), (MG, MG))
        self.see(c, frame(MG, MG_TITLE, scale=0.6), n=1)                       # teleport: fade
        x = svc.extra_fn()
        self.assertIsNone(x["map_observed"]["id"]); self.assertIsNone(x["map_preview"]["id"])   # never a stale map
        self.see(c, frame(HHG1, HHG1_TITLE))                                   # another map, idle
        x = svc.extra_fn(); fm = pd.farming()
        self.assertEqual((x["map_observed"]["id"], x["map_preview"]["id"]), (HHG1, HHG1))
        self.assertEqual(x["settings_map"]["id"], MG)                          # values still MG's: flagged, not switched
        self.assertEqual((fm["values_for"]["id"], fm["observed"]["id"]), (MG, HHG1))
        self.assertIs(c.farm.cfg, cfg); self.assertIs(c.farm.expected_map(), setup)
        self.assertIsNone(c.farm.loop)                                         # nothing started
        self.see(c, frame(MG, None))                                           # unknown title
        x = svc.extra_fn(); self.assertEqual(x["map_observed"]["status"], "NONE")
        self.assertIn("not recognised right now", x["map_preview"]["reason"])
        self.assertEqual((tree(st.root / "map_settings"), tree(st.root / "character"), tree(st.profiles_dir)), before)

    def test_without_the_lab_layer_nothing_changes(self):
        w, c, svc, pd, _ = self.window(lab=False)
        self.assertIsNone(c.map_observed()); self.assertIsNone(c.settings_map())
        x = svc.extra_fn()
        self.assertIsNone(x["map_observed"]); self.assertIsNone(x["settings_map"])
        self.assertEqual(x["map_preview"]["reason"], "No catalog picture for this map")   # as before step 3


if __name__ == "__main__":
    unittest.main()
