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

ROOT = G.ROOT
ALL8 = ("100040000", "101010102", "101040001", "104030001", "104040000", "104040001", "105050000", "105050300")


def frame_with(gid, rect=(30, 70, 175, 184), off=(0, 0), H=600, W=800, noise=0):
    """A frame whose minimap rect holds the geometry image `gid` with its origin at rect + off (may be clipped)."""
    png = cv2.imread(str(ROOT / f"{gid}.png")); img = np.full((H, W, 3), 40, np.uint8)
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
    g = G.GeometryLayer(clock=clock or Clock(), run_async=False); g.set_enabled(True)
    return g


class TestData(unittest.TestCase):
    def test_all_eight_samples_load_with_platforms_and_ropes(self):
        self.assertEqual(sorted(G.available()), sorted(ALL8))
        for gid in ALL8:
            geo = G.load(gid)
            self.assertGreater(len(geo["floors"]), 10, gid); self.assertGreater(len(geo["ropes"]), 0, gid)
            self.assertGreater(len(geo["platforms"]), 1, gid); self.assertGreater(len(geo["points"]), 50, gid)

    def test_map_association_points_only_to_existing_files_and_has_no_offsets(self):
        ids = G.map_ids()
        self.assertEqual(ids.get("henesys_hunting_ground_1"), "104040000")
        for k, v in ids.items():
            self.assertIn(v, ALL8, k); self.assertIsInstance(v, str)
        raw = (ROOT / "maps.json").read_text(encoding="utf-8-sig")
        self.assertNotIn("offset", raw.replace("NO offsets", "").replace("offsets are always measured", ""))


class TestLayer(unittest.TestCase):
    def test_off_by_default_draws_nothing(self):
        g = G.GeometryLayer(run_async=False)
        self.assertFalse(g.enabled)
        self.assertIsNone(g.update("henesys_hunting_ground_1", True, frame_with("104040000"), (30, 70, 175, 184)))
        self.assertEqual(g.status, "OFF"); self.assertIsNone(g.drawable())

    def test_registers_a_known_offset_and_draws_in_frame_coordinates(self):
        g = layer(); rect = (30, 70, 175, 184)
        d = g.update("henesys_hunting_ground_1", True, frame_with("104040000", rect, off=(1, 1)), rect)
        self.assertEqual(g.status, "OK", g.reason); self.assertIsNotNone(d)
        self.assertEqual(g._offset, (1, 1))
        a, b, _, _ = d["floors"][0]; f0 = G.load("104040000")["floors"][0]
        self.assertAlmostEqual(a, rect[0] + 1 + f0[0], places=4); self.assertAlmostEqual(b, rect[1] + 1 + f0[1], places=4)
        self.assertEqual(d["clip"], rect)

    def test_clipped_and_wider_minimap_windows_register_without_fixed_offsets(self):
        for rect, off in (((47, 72, 159, 171), (-2, -23)), ((5, 72, 200, 189), (25, 12))):
            g = layer()
            g.update("henesys_hunting_ground_1", True, frame_with("104040000", rect, off=off, noise=6), rect)
            self.assertEqual(g.status, "OK", (rect, g.reason)); self.assertEqual(g._offset, off)

    def test_wrong_map_is_rejected_and_nothing_is_drawn(self):
        g = layer(); rect = (30, 70, 175, 184)
        with mock.patch.dict(G.map_ids(G.ROOT), {"test_wrong": "104030001"}):
            d = g.update("test_wrong", True, frame_with("104040000", rect), rect)      # HHG I picture, MG geometry
        self.assertIsNone(d); self.assertEqual(g.status, "UNCERTAIN"); self.assertIsNone(g.drawable())

    def test_unavailable_cases_draw_nothing(self):
        g = layer(); img = frame_with("104040000")
        self.assertIsNone(g.update("henesys_hunting_ground_1", False, img, (30, 70, 175, 184)))
        self.assertEqual(g.status, "UNAVAILABLE"); self.assertIn("not confirmed", g.reason)
        self.assertIsNone(g.update("henesys_hunting_ground_1", True, img, None)); self.assertIn("minimap", g.reason)
        self.assertIsNone(g.update("perion_street_corner", True, img, (30, 70, 175, 184))); self.assertIn("no geometry", g.reason)
        self.assertIsNone(g.update(None, True, img, (30, 70, 175, 184)))

    def test_registration_is_cached_and_invalidated_on_map_or_layout_change(self):
        g = layer(); clk = g.clock; rect = (30, 70, 175, 184); img = frame_with("104040000", rect, off=(1, 1))
        with mock.patch.object(G, "register", wraps=G.register) as reg:
            for _ in range(5):
                clk.t += 0.1; self.assertIsNotNone(g.update("henesys_hunting_ground_1", True, img, rect))
            self.assertEqual(reg.call_count, 1)                                   # cached: one registration
            rect2 = (30, 70, 160, 184); img2 = frame_with("104040000", rect2, off=(-5, 1))
            clk.t += 0.1; g.update("henesys_hunting_ground_1", True, img2, rect2)
            self.assertEqual(reg.call_count, 2); self.assertEqual(g._offset, (-5, 1))   # layout change -> re-registered
            with mock.patch.dict(G.map_ids(G.ROOT), {"mushroom_garden": "104030001"}):
                rect3 = (5, 72, 162, 148); img3 = frame_with("104030001", rect3, off=(-2, 9))
                clk.t += 0.1; g.update("mushroom_garden", True, img3, rect3)
            self.assertEqual(reg.call_count, 3); self.assertEqual(g.status, "OK", g.reason)

    def test_lost_alignment_hides_geometry_immediately(self):
        g = layer(); clk = g.clock; rect = (30, 70, 175, 184)
        self.assertIsNotNone(g.update("henesys_hunting_ground_1", True, frame_with("104040000", rect, off=(1, 1)), rect))
        clk.t += 0.6                                                              # > VERIFY_S (0.5 s): next check
        moved = frame_with("104040000", rect, off=(1, 20))                        # same size, content moved
        self.assertIsNone(g.update("henesys_hunting_ground_1", True, moved, rect))
        self.assertEqual(g.status, "UNCERTAIN"); self.assertIsNone(g.drawable())
        clk.t += G.RETRY_S                                                        # re-registered later
        self.assertIsNotNone(g.update("henesys_hunting_ground_1", True, moved, rect)); self.assertEqual(g._offset, (1, 20))

    def test_turning_off_drops_the_drawing(self):
        g = layer(); rect = (30, 70, 175, 184)
        g.update("henesys_hunting_ground_1", True, frame_with("104040000", rect, off=(1, 1)), rect)
        g.set_enabled(False); self.assertIsNone(g.drawable()); self.assertEqual(g.status, "OFF")


class TestIsolation(unittest.TestCase):
    def test_no_decision_or_safety_module_uses_the_geometry_layer(self):
        src = Path(G.__file__).resolve().parent
        for f in list((src / "farm").glob("*.py")) + [src / "engine.py", src / "maplib.py", src / "capture.py"]:
            self.assertNotIn("geometry", f.read_text(encoding="utf-8").lower().replace("geometry_", "x"), f.name)

    def test_classic_window_has_no_geometry_layer(self):
        import shutil, tempfile
        from msbot.config import ConfigStore
        from tests.test_farm_ui import _Base  # noqa: F401  (QApplication)
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MSBOT_LAB", None)
            w = MainWindow(st); self.addCleanup(w.close)
            self.assertIsNone(w.geometry); self.assertIsNone(w.geometry_chk)
            self.assertIsNone(w._geometry_for(None))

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
