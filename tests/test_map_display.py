"""Map architecture step 3: the DISPLAYED map (React subtitle, Current map preview, Maps screen) follows the OBSERVED
client-scoped catalog map id - no map pack needed (Mushroom Garden 104030001). The selected legacy setup is shown
separately; operational checks are unchanged. Offline: catalog geometry + the user's MG calibration title fixture."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

from msbot import geometry_catalog as GC
from msbot import maplib
from msbot.ui.map_preview import MapPreview
from tests.test_modern_ui import HAVE

REPO = GC.ROOT
FIX = Path(__file__).resolve().parent / "fixtures" / "map_titles"
MG, HHG1 = "104030001", "104040000"
NO_GEO = "001000001"            # Amherst Weapon Store: no valid geometry (map coverage gave Perion Street Corner one)
MG_TITLE = cv2.imread(str(FIX / "mg_title.png"))
RECT = (40, 90, 200, 220)


class WithMG(GC.Catalog):
    """The real catalog + the user's confirmed Mushroom Garden calibration (as data_lab supplies it)."""

    def titles(self, client):
        got = dict(super().titles(client))
        if client == "cosmic":
            got[MG] = MG_TITLE
        return sorted(got.items())


def frame(mid, title, scale=1.0):
    """Minimap window at RECT showing map `mid` with the title image `title` above it (or no title)."""
    cat = GC.Catalog(REPO)
    f = np.full((600, 800, 3), 40, np.uint8)
    x1, y1, x2, y2 = RECT
    f[y1 - 40:y1, x1 - 10:x1 + 300] = (161, 196, 222)
    if title is not None:
        h, w = title.shape[:2]; f[y1 - 30:y1 - 30 + h, x1 + 20:x1 + 20 + w] = title
    png = cv2.imread(str(cat.root / cat.maps[mid]["png"])); win = np.full((y2 - y1, x2 - x1, 3), 25, np.uint8)
    h, w = png.shape[:2]; win[1:1 + h, 1:1 + w] = png[:y2 - y1 - 1, :x2 - x1 - 1]; f[y1:y2, x1:x2] = win
    return np.clip(f.astype(np.float32) * scale, 0, 255).astype(np.uint8)


def result(img, rect=RECT):
    return SimpleNamespace(image=img, obs=SimpleNamespace(minimap=SimpleNamespace(rect=rect) if rect else None))


class TestResolveMap(unittest.TestCase):
    def setUp(self):
        self.mp = MapPreview(GC.Catalog(REPO)); self.unknown = maplib.unknown_pack()

    def test_observed_id_wins_without_a_pack(self):
        out = self.mp.resolve_map({"id": MG, "label": "Mushroom Garden (Hidden Street)", "status": "VERIFIED"}, self.unknown)
        self.assertEqual((out["id"], out["basis"], out["label"]), (MG, "title", "Mushroom Garden (Hidden Street)"))
        self.assertEqual(self.mp.last_id, MG)                                   # the picture React fetches
        self.assertEqual(self.mp.payload(MG)["id"], MG)

    def test_observed_without_geometry_is_said_not_drawn(self):
        self.assertFalse(self.mp.catalog.has(NO_GEO))
        out = self.mp.resolve_map({"id": NO_GEO, "label": "Amherst Weapon Store (Rainbow Street)"}, None)
        self.assertIsNone(out["id"]); self.assertIn("no geometry", out["reason"]); self.assertIsNone(self.mp.last_id)

    def test_not_recognised_now_is_never_a_stale_map(self):
        self.mp.resolve_map({"id": MG, "label": "x"}, self.unknown)
        out = self.mp.resolve_map({"id": None, "status": "UNRELIABLE", "reason": "title dimmed"}, self.unknown)
        self.assertIsNone(out["id"]); self.assertIsNone(self.mp.last_id)
        self.assertIn("not recognised right now (UNRELIABLE", out["reason"])

    def test_no_observation_keeps_the_previous_behaviour(self):
        """Classic / no lab layer (observed None): exactly the old pack-based resolve."""
        hhg = next(p for p in maplib.load_packs() if p.id == "henesys_hunting_ground_1")
        self.assertEqual(self.mp.resolve_map(None, hhg), MapPreview(GC.Catalog(REPO)).resolve(hhg))
        self.assertEqual(self.mp.resolve_map(None, self.unknown)["reason"], "No catalog picture for this map")


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestObservedInTheApp(unittest.TestCase):
    def window(self):
        from msbot.config import ConfigStore
        from msbot.ui.modern.window import ModernWindow
        from tests import synthetic as S
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        maplib.build_profile(st, maplib.unknown_pack())
        st.save_app({"window_title": "MapleStory", "active_profile": maplib.UNKNOWN_MAP_ID, "overlay": False})
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            w = ModernWindow(st); self.addCleanup(w.close)
        c = w.classic
        c.geometry.catalog = WithMG(REPO)
        self.clk = Clock(); c.geo_title.clock = self.clk
        return w, c

    def see(self, c, img, rect=RECT, n=2):
        for _ in range(n):
            self.clk.t += 0.6; c._observe_map(result(img, rect))

    def test_mushroom_garden_without_a_pack_reaches_react(self):
        from msbot.ui import status_service as SS
        from msbot.ui.page_data import PageData
        w, c = self.window()
        self.assertTrue(maplib.is_unknown(c.farm.expected_map()))               # the selected setup: Unknown map
        self.see(c, frame(MG, MG_TITLE))
        o = c.map_observed()
        self.assertEqual((o["client"], o["id"], o["label"], o["geometry"]),
                         ("cosmic", MG, "Mushroom Garden (Hidden Street)", "VALID"))
        svc = SS.for_window(w); x = svc.extra_fn()
        self.assertEqual(x["map_observed"]["id"], MG)
        self.assertEqual((x["map_preview"]["id"], x["map_preview"]["basis"]), (MG, "title"))
        self.assertEqual(x["setup"]["unknown"], True)                            # observed and selected kept apart
        json.dumps(x)
        mp = PageData(w, svc.map_preview).maps()
        self.assertEqual((mp["observed"]["id"], mp["preview"]["id"], mp["selected"]["unknown"]), (MG, MG, True))

    def test_transitions_unknown_and_no_minimap_are_reported_not_stale(self):
        from msbot.ui import status_service as SS
        w, c = self.window(); svc = SS.for_window(w)
        self.see(c, frame(MG, MG_TITLE)); self.assertEqual(svc.extra_fn()["map_preview"]["id"], MG)
        self.see(c, frame(MG, MG_TITLE, scale=0.6), n=1)                         # fade: dimmed title
        x = svc.extra_fn(); self.assertIsNone(x["map_observed"]["id"]); self.assertIsNone(x["map_preview"]["id"])
        self.assertEqual(x["map_observed"]["status"], "UNRELIABLE")
        self.see(c, frame(MG, None), n=1)                                        # no known title
        self.assertEqual(svc.extra_fn()["map_observed"]["status"], "NONE")
        self.see(c, frame(MG, MG_TITLE), rect=None, n=1)                         # minimap closed
        self.assertIn("minimap not found", svc.extra_fn()["map_observed"]["reason"])
        self.see(c, frame(HHG1, cv2.imread(str(REPO / "titles/cosmic/104040000.png"))))   # another map
        self.assertEqual(svc.extra_fn()["map_preview"]["id"], HHG1)

    def test_operational_checks_still_use_the_setup(self):
        """The wrong-map guard and Practice-only rule still read the selected setup, not the observed map."""
        w, c = self.window()
        self.see(c, frame(MG, MG_TITLE))
        self.assertTrue(maplib.is_unknown(c.farm.expected_map()))
        self.assertEqual(c.farm.start_check_map.__func__.__qualname__, "FarmPanel.start_check_map")


if __name__ == "__main__":
    unittest.main()
