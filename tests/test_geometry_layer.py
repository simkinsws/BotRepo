"""D49 passive map-geometry layer (Cosmic lab, display only). Synthetic frames built from the geometry images
themselves (the minimap pasted into a frame at a known place) - no recordings needed, nothing is ever sent."""
import os
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import geometry as G  # noqa: E402
from msbot.geometry_catalog import Catalog  # noqa: E402

CAT = Catalog()                                     # the repo's generated geometry_catalog/catalog.json (read-only)
HHG1, MG = "104040000", "104030001"
ALL8 = ("100040000", "101010102", "101040001", "104030001", "104040000", "104040001", "105050000", "105050300")


def frame_with(gid, rect=(30, 70, 175, 184), off=(0, 0), H=600, W=800, noise=0):
    """A frame whose minimap rect holds the geometry image `gid` with its origin at rect + off (may be clipped)."""
    png = cv2.imread(str(CAT.root / CAT.maps[gid]["png"])); img = np.full((H, W, 3), 40, np.uint8)
    x1, y1, x2, y2 = rect; ox, oy = x1 + off[0], y1 + off[1]
    win = np.full((y2 - y1, x2 - x1, 3), 25, np.uint8)
    h, w = png.shape[:2]
    for yy in range(h):
        ty = oy + yy - y1
        if 0 <= ty < y2 - y1:
            xs, xe = max(0, ox - x1), min(x2 - x1, ox - x1 + w)
            if xe > xs:
                win[ty, xs:xe] = png[yy, xs - (ox - x1):xe - (ox - x1)]
    img[y1:y2, x1:x2] = win
    if noise:
        img = np.clip(img.astype(int) + np.random.default_rng(1).integers(-noise, noise + 1, img.shape), 0, 255).astype(np.uint8)
    return img


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def layer(clock=None):
    g = G.GeometryLayer(CAT, clock=clock or Clock(), run_async=False); g.set_enabled(True)
    return g


class TestData(unittest.TestCase):
    def test_every_catalog_map_loads_and_the_eight_samples_have_platforms_and_ropes(self):
        """generic (map coverage, 2026-12-06): every catalog map is VALID and loads; the eight original samples keep
        their stricter content checks (the catalog no longer equals them: 9 development maps + the bulk import)."""
        self.assertEqual(CAT.index["summary"]["invalid"], 0)
        self.assertTrue(set(ALL8) <= set(CAT.valid()))
        for gid in CAT.valid():
            geo = CAT.geometry(gid)
            self.assertGreater(len(geo["floors"]), 0, gid)
            if gid in ALL8:
                self.assertGreater(len(geo["floors"]), 10, gid); self.assertGreater(len(geo["ropes"]), 0, gid)
                self.assertGreater(len(geo["platforms"]), 1, gid); self.assertGreater(len(geo["points"]), 50, gid)

    def test_the_catalog_stores_no_offsets_and_no_pack_association(self):
        raw = (CAT.root / "catalog.json").read_text(encoding="utf-8")
        self.assertNotIn("offset", raw); self.assertNotIn("henesys_hunting_ground", raw)


class TestLayer(unittest.TestCase):
    def test_off_by_default_draws_nothing(self):
        g = G.GeometryLayer(CAT, run_async=False)
        self.assertFalse(g.enabled)
        self.assertIsNone(g.update(HHG1, True, frame_with("104040000"), (30, 70, 175, 184)))
        self.assertEqual(g.status, "OFF"); self.assertIsNone(g.drawable())

    def test_registers_a_known_offset_and_draws_in_frame_coordinates(self):
        g = layer(); rect = (30, 70, 175, 184)
        d = g.update(HHG1, True, frame_with("104040000", rect, off=(1, 1)), rect)
        self.assertEqual(g.status, "OK", g.reason); self.assertIsNotNone(d)
        self.assertEqual(g._offset, (1, 1))
        a, b, _, _ = d["floors"][0]; f0 = CAT.geometry(HHG1)["floors"][0]
        self.assertAlmostEqual(a, rect[0] + 1 + f0[0], places=4); self.assertAlmostEqual(b, rect[1] + 1 + f0[1], places=4)
        self.assertEqual(d["clip"], rect)

    def test_clipped_and_wider_minimap_windows_register_without_fixed_offsets(self):
        for rect, off in (((47, 72, 159, 171), (-2, -23)), ((5, 72, 200, 189), (25, 12))):
            g = layer()
            g.update(HHG1, True, frame_with("104040000", rect, off=off, noise=6), rect)
            self.assertEqual(g.status, "OK", (rect, g.reason)); self.assertEqual(g._offset, off)

    def test_wrong_map_is_rejected_and_nothing_is_drawn(self):
        g = layer(); rect = (30, 70, 175, 184)
        d = g.update(MG, True, frame_with("104040000", rect), rect)                     # HHG I picture, MG geometry
        self.assertIsNone(d); self.assertEqual(g.status, "UNCERTAIN"); self.assertIsNone(g.drawable())

    def test_unavailable_cases_draw_nothing(self):
        g = layer(); img = frame_with("104040000")
        self.assertIsNone(g.update(HHG1, False, img, (30, 70, 175, 184)))
        self.assertEqual(g.status, "UNAVAILABLE"); self.assertIn("not confirmed", g.reason)
        self.assertIsNone(g.update(HHG1, True, img, None)); self.assertIn("minimap", g.reason)
        self.assertIsNone(g.update("999999999", True, img, (30, 70, 175, 184))); self.assertIn("no geometry", g.reason)
        self.assertIsNone(g.update(None, True, img, (30, 70, 175, 184))); self.assertIn("not identified", g.reason)

    def test_registration_is_cached_and_invalidated_on_map_or_layout_change(self):
        g = layer(); clk = g.clock; rect = (30, 70, 175, 184); img = frame_with("104040000", rect, off=(1, 1))
        with mock.patch.object(G, "register", wraps=G.register) as reg:
            for _ in range(5):
                clk.t += 0.1; self.assertIsNotNone(g.update(HHG1, True, img, rect))
            self.assertEqual(reg.call_count, 1)                                   # cached: one registration
            rect2 = (30, 70, 160, 184); img2 = frame_with("104040000", rect2, off=(-5, 1))
            clk.t += 0.1; g.update(HHG1, True, img2, rect2)
            self.assertEqual(reg.call_count, 2); self.assertEqual(g._offset, (-5, 1))   # layout change -> re-registered
            rect3 = (5, 72, 162, 148); img3 = frame_with(MG, rect3, off=(-2, 9))
            clk.t += 0.1; g.update(MG, True, img3, rect3)
            self.assertEqual(reg.call_count, 3); self.assertEqual(g.status, "OK", g.reason)          # another map
            with mock.patch.object(G, "floor_on_edge", wraps=G.floor_on_edge) as fe:
                clk.t += 0.1; self.assertIsNotNone(g.update(HHG1, True, img2, rect2))               # back: known layout
                self.assertEqual(reg.call_count, 3); self.assertEqual(fe.call_count, 1)             # re-verified, not
            self.assertEqual(g._offset, (-5, 1))                                                    # re-registered

    def test_a_known_offset_that_no_longer_fits_is_not_drawn_after_a_map_change(self):
        g = layer(); clk = g.clock; rect = (30, 70, 175, 184)
        g.update(HHG1, True, frame_with(HHG1, rect, off=(1, 1)), rect)
        clk.t += 0.1; g.update(MG, True, frame_with(MG, rect, off=(-2, 9)), rect)
        clk.t += 0.1                                                         # back to HHG I, same layout, but moved
        self.assertIsNone(g.update(HHG1, True, frame_with(HHG1, rect, off=(1, 21)), rect))
        self.assertEqual(g.status, "UNCERTAIN"); self.assertIsNone(g.drawable())

    def test_the_offset_cache_is_bounded(self):
        g = layer()
        for k in range(G.KNOWN_MAX + 10):
            g._remember((HHG1, 100 + k, 100), (0, 0))
        self.assertEqual(len(g._known), G.KNOWN_MAX); self.assertNotIn((HHG1, 100, 100), g._known)

    def test_lost_alignment_hides_geometry_immediately(self):
        g = layer(); clk = g.clock; rect = (30, 70, 175, 184)
        self.assertIsNotNone(g.update(HHG1, True, frame_with("104040000", rect, off=(1, 1)), rect))
        clk.t += 0.6                                                              # > VERIFY_S (0.5 s): next check
        moved = frame_with("104040000", rect, off=(1, 20))                        # same size, content moved
        self.assertIsNone(g.update(HHG1, True, moved, rect))
        self.assertEqual(g.status, "UNCERTAIN"); self.assertIsNone(g.drawable())
        clk.t += G.RETRY_S                                                        # re-registered later
        self.assertIsNotNone(g.update(HHG1, True, moved, rect)); self.assertEqual(g._offset, (1, 20))

    def test_turning_off_drops_the_drawing(self):
        g = layer(); rect = (30, 70, 175, 184)
        g.update(HHG1, True, frame_with("104040000", rect, off=(1, 1)), rect)
        g.set_enabled(False); self.assertIsNone(g.drawable()); self.assertEqual(g.status, "OFF")


class TestIsolation(unittest.TestCase):
    def test_no_decision_or_safety_module_uses_the_geometry_layer(self):
        """An import or use of msbot.geometry (the word in prose, e.g. engine.py's INV-78 "rope geometry" docstring
        since 0.1.5, is not a use; the earlier word match failed on it)."""
        import re
        use = re.compile(r"\bimport\s+[\w.]*\bgeometry\b|\bfrom\s+[\w.]*\bgeometry\s+import\b|"
                         r"\bfrom\s+[\w.]+\s+import\s+[^\n]*\bgeometry\b|\bgeometry\s*\.\w")
        src = Path(G.__file__).resolve().parent
        for f in list((src / "farm").glob("*.py")) + [src / "engine.py", src / "maplib.py", src / "capture.py"]:
            text = f.read_text(encoding="utf-8").lower().replace("geometry_", "x")
            self.assertIsNone(use.search(text), f.name)
        self.assertIsNotNone(use.search("from msbot import geometry"))       # the rule still catches a real use
        self.assertIsNotNone(use.search("x = geometry.register(a)"))
        self.assertIsNotNone(use.search("import msbot.geometry as g"))

    def test_classic_window_has_no_geometry_layer(self):
        """A Classic client gets no map geometry and no title identity. F-13 completion (2026-12-07): the layer and the
        title confirmer OBJECTS exist in every configuration (the client is identified only once connected, by window
        size), so the invariant is checked on behaviour while frames flow: outside the lab, with the Classic client, no
        geometry toggle, the layer never enabled and never updated (nothing drawn), no title check ever run (state
        NONE), titles_on() False, live_map() / map_observed() / map_identity() None. The positive cases exist
        elsewhere: the lab toggle below, the identified Cosmic client in
        tests/test_f13_app_wiring.TestIdentity.test_b12_the_title_identity_runs_for_an_identified_cosmic_client."""
        import shutil, tempfile
        from msbot import client
        from msbot import title_check as TC
        from msbot.config import ConfigStore
        from tests.test_farm_ui import _Base  # noqa: F401  (QApplication)
        from tests.test_ui import Loop, pump
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.addCleanup(lambda: (client.set_manual(client.AUTO), client.observe(None)))
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(G.GeometryLayer, "update", autospec=True, side_effect=G.GeometryLayer.update) as gu, \
                mock.patch.object(TC.TitleConfirmer, "update", autospec=True,
                                  side_effect=TC.TitleConfirmer.update) as tu:
            os.environ.pop("MSBOT_LAB", None)
            w = MainWindow(st, source_factory=lambda: Loop(S.scene())); self.addCleanup(w.close)
            client.set_manual(client.CLASSIC)                 # the Classic client (after the window loaded the choice)
            w.start(); self.addCleanup(w.stop)
            self.assertTrue(pump(lambda: w._shown_id is not None and w._shown_id >= 5, 10))   # frames went through poll
            from dataclasses import replace
            from types import SimpleNamespace
            r = w.worker.latest()                            # the same picture WITH a located minimap (the synthetic
            r = SimpleNamespace(obs=replace(r.obs, minimap=SimpleNamespace(rect=(30, 70, 175, 184))), image=r.image)
            w._observe_map(r)                                # scene has none): still no title check for Classic
            self.assertIsNone(w.geometry_chk)                                    # no toggle outside the lab
            self.assertFalse(w.geometry.enabled)                                 # never enabled ...
            self.assertIsNone(w._geometry_for(r))
            self.assertEqual(gu.call_count, 0)                                   # ... never updated: nothing drawn
            self.assertEqual(tu.call_count, 0)                                   # no title check ever ran
            self.assertEqual(w.geo_title.state.status, "NONE")
            self.assertFalse(w.titles_on())
            self.assertIsNone(w.live_map()); self.assertIsNone(w.map_observed()); self.assertIsNone(w.map_identity())

    def test_lab_window_offers_the_toggle_off_by_default(self):
        import shutil, tempfile
        from msbot.config import ConfigStore
        from tests.test_farm_ui import _Base  # noqa: F401
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            w = MainWindow(st); self.addCleanup(w.close)
            self.assertIsNotNone(w.geometry_chk); self.assertFalse(w.geometry_chk.isChecked())
            self.assertFalse(w.geometry.enabled)
            w.geometry_chk.setChecked(True); self.assertTrue(w.geometry.enabled)


class TestOverlayPainting(unittest.TestCase):
    def test_overlay_paints_geometry_or_a_status_line_and_old_calls_still_work(self):
        from PySide6.QtGui import QImage, QPainter
        from tests.test_farm_ui import _Base  # noqa: F401
        from msbot.ui.game_overlay import GameOverlay
        from tests.test_farm_planner import obs
        ov = GameOverlay(win32=None)
        img = QImage(800, 600, QImage.Format.Format_RGB32); img.fill(0)
        ov.set_data(obs())                                                       # old signature: no geometry
        p = QPainter(img); ov.paint_markers(p); p.end()
        d = dict(floors=[(40, 100, 120, 100)], ropes=[(60, 80, 60, 100)], clip=(30, 70, 175, 184))
        ov.set_data(obs(), geometry=(d, "map geometry: OK"))
        img.fill(0); p = QPainter(img); ov.paint_markers(p); p.end()
        self.assertEqual(img.pixelColor(80, 100).getRgb()[:3], (0, 255, 255))      # floor drawn on the minimap
        ov.set_data(obs(), geometry=(None, "map geometry: UNCERTAIN - alignment lost"))
        img.fill(0); p = QPainter(img); ov.paint_markers(p); p.end()
        self.assertNotEqual(img.pixelColor(80, 100).getRgb()[:3], (0, 255, 255))   # nothing misleading drawn
        ov.deleteLater()


if __name__ == "__main__":
    unittest.main()
