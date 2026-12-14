"""D50 generic geometry catalog + catalog-based passive display (Cosmic lab, display only). Temp copies of the repo's
catalog data; synthetic frames built from the real geometry images and the real Cosmic title templates."""
import hashlib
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

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import geometry as G  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.map_import import IMPORT_DIR  # noqa: E402

REPO = GC.ROOT
ALL8 = ["100040000", "101010102", "101040001", "104030001", "104040000", "104040001", "105050000", "105050300",
        "107000401"]                                 # + Monkey Swamp I (user-approved 2026-12-03; name kept)
HHG1, HHG2, MG = "104040000", "104040001", "104030001"
DEV_ONLY = shutil.ignore_patterns(IMPORT_DIR)       # temp catalogs: without the bulk-imported maps (map coverage)


def tree():
    return {p.relative_to(REPO).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest()
            for p in REPO.rglob("*") if p.is_file() and ("source" in p.parts or p.parent.parent.name == "titles")}


class TempCatalog(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copytree(REPO / "source", self.root / "source", ignore=DEV_ONLY)   # the hand-placed development maps
        shutil.copytree(REPO / "titles", self.root / "titles")

    def src(self, mid):
        return next((self.root / "source").rglob(f"{mid}.json"))


class TestBuild(TempCatalog):
    def test_discovers_and_pairs_by_map_id_without_any_configuration(self):
        before = tree()
        idx = GC.build(self.root)
        self.assertEqual(sorted(idx["maps"]), ALL8)
        self.assertTrue(all(e["status"] == "VALID" for e in idx["maps"].values()))
        self.assertEqual(len(idx["report"]["folder_name_differs"]), 4)                  # folder names are ignored
        self.assertEqual(idx["maps"][HHG1]["titles"], {"cosmic": "titles/cosmic/104040000.png",       # 0.1.7 C3:
                                                       "classic": "titles/classic/104040000.png"})  # + Classic
        self.assertEqual(idx["maps"][MG]["title_pending"], ["classic", "cosmic"])       # no title != invalid
        self.assertEqual(before, tree())                                                # repo data untouched

    def test_a_new_map_folder_needs_no_code_or_index_edit(self):
        GC.build(self.root); self.assertFalse(GC.is_stale(self.root))
        new = self.root / "source" / "any folder name" / "deeper"; new.mkdir(parents=True)
        j = json.loads(self.src(MG).read_text(encoding="utf-8-sig"))
        (new / "123456789.json").write_text(json.dumps(j)); shutil.copy(self.src(MG).with_suffix(".png"), new / "123456789.png")
        self.assertTrue(GC.is_stale(self.root))                                         # detected as out of date
        cat = GC.Catalog.open(self.root)                                                # refresh on demand
        self.assertTrue(cat.has("123456789")); self.assertFalse(GC.is_stale(self.root))
        self.assertGreater(len(cat.geometry("123456789")["floors"]), 10)                # geometry-only preview data
        self.assertEqual(cat.title_ids("cosmic"), [HHG1, HHG2])                         # ...but not identifiable

    def test_missing_files_duplicates_and_invalid_data_are_reported_and_never_loadable(self):
        s = self.root / "source"
        dup = s / "dup"; dup.mkdir(); shutil.copy(self.src("105050000"), dup); shutil.copy(self.src("105050000").with_suffix(".png"), dup)
        self.src("101010102").with_suffix(".png").unlink()                              # JSON without PNG
        self.src("100040000").unlink()                                                  # PNG without JSON
        j = json.loads(self.src("105050300").read_text()); j["floors"][0] = [1, 2, "x"]; j["ropes"][0][2] = -5
        self.src("105050300").write_text(json.dumps(j))                                  # malformed + bad rope
        j = json.loads(self.src(MG).read_text(encoding="utf-8-sig")); j["w"] = 300; self.src(MG).write_text(json.dumps(j))
        self.src("101040001").write_text("{not json")                                    # unreadable
        idx = GC.build(self.root); rep = idx["report"]
        self.assertEqual([d[0] for d in rep["duplicate_ids"]], ["105050000"])
        self.assertEqual(rep["missing_png"], ["source/101010102/101010102.json"])
        self.assertEqual(len(rep["missing_json"]), 1); self.assertNotIn("100040000", idx["maps"])
        bad = sorted(m for m, e in idx["maps"].items() if e["status"] != "VALID")
        self.assertEqual(bad, ["101010102", "101040001", "104030001", "105050000", "105050300"])
        cat = GC.Catalog(self.root)
        for m in bad:
            self.assertFalse(cat.has(m))
            with self.assertRaises(KeyError):
                cat.geometry(m)

    def test_title_for_a_map_without_valid_geometry_is_reported(self):
        shutil.copy(self.root / "titles" / "cosmic" / "104040000.png", self.root / "titles" / "cosmic" / "555.png")
        self.assertEqual(GC.build(self.root)["report"]["titles_without_valid_geometry"], ["titles/cosmic/555.png"])

    def test_start_reads_only_the_index_and_loading_is_lazy_and_bounded(self):
        GC.build(self.root); G.load_files.cache_clear()
        cat = GC.Catalog(self.root)
        self.assertEqual(G.load_files.cache_info().currsize, 0)
        cat.geometry(HHG2); self.assertEqual(G.load_files.cache_info().currsize, 1)
        self.assertEqual(G.load_files.cache_info().maxsize, 32)

    def test_index_missing_or_edited_source_is_stale(self):
        self.assertTrue(GC.is_stale(self.root))
        GC.build(self.root); self.assertFalse(GC.is_stale(self.root))
        p = self.src(HHG1); p.write_bytes(p.read_bytes() + b" ")
        self.assertTrue(GC.is_stale(self.root))

    def test_repo_index_is_up_to_date(self):
        self.assertFalse(GC.is_stale(REPO), "run: python tools/geometry_catalog.py build")


# ---- catalog-based display in the lab window -------------------------------------------------------------------
TITLE = {m: cv2.imread(str(REPO / "titles" / "cosmic" / f"{m}.png")) for m in (HHG1, HHG2)}
RECT = (40, 90, 200, 220)


def game_frame(mid, title=None, scale=1.0, off=(1, 1)):
    """Minimap window at RECT showing map `mid`, its header showing `title` (map id of a title image, or None)."""
    cat = GC.Catalog(REPO)
    f = np.full((600, 800, 3), 40, np.uint8)
    x1, y1, x2, y2 = RECT
    t = TITLE[title] if title else None
    f[y1 - 40:y1, x1 - 10:x1 + 300] = TITLE[HHG1][0, 0]
    if t is not None:
        h, w = t.shape[:2]; f[y1 - 30:y1 - 30 + h, x1 + 20:x1 + 20 + w] = t
    png = cv2.imread(str(cat.root / cat.maps[mid]["png"])); win = np.full((y2 - y1, x2 - x1, 3), 25, np.uint8)
    h, w = png.shape[:2]; ox, oy = off
    win[oy:oy + h, ox:ox + w] = png[:y2 - y1 - oy, :x2 - x1 - ox]
    f[y1:y2, x1:x2] = win
    return np.clip(f.astype(np.float32) * scale, 0, 255).astype(np.uint8)


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class TestLabWindowDisplay(unittest.TestCase):
    def window(self):
        from msbot.config import ConfigStore
        from tests.test_farm_ui import _Base  # noqa: F401  (QApplication)
        from tests import synthetic as S
        from msbot.ui.main_window import MainWindow
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            w = MainWindow(st); self.addCleanup(w.close)
        w.geometry_chk.setChecked(True)                             # opens / refreshes the catalog (not per frame)
        self.clk = Clock(); w.geo_title.clock = self.clk; w.geometry.clock = self.clk; w.geometry.run_async = False
        # the map profile is NOT used for the display: any call would fail the test
        w.farm.expected_map = mock.Mock(side_effect=AssertionError("display must not use the map pack"))
        return w

    def show(self, w, frame, rect=RECT, dt=0.6):
        self.clk.t += dt
        r = SimpleNamespace(image=frame, obs=SimpleNamespace(minimap=SimpleNamespace(rect=rect) if rect else None))
        w._observe_map(r)                                           # step 3: poll() observes, then the overlay draws
        return w._geometry_for(r)

    def test_hhg1_and_hhg2_are_drawn_automatically_without_a_map_profile(self):
        w = self.window()
        for mid in (HHG1, HHG2):
            for _ in range(2):
                d, text = self.show(w, game_frame(mid, mid))
            self.assertIsNotNone(d, text); self.assertIn(f"OK - {GC.Catalog(REPO).label(mid)} - {mid}", text)
            f0 = GC.Catalog(REPO).geometry(mid)["floors"][0]
            self.assertAlmostEqual(d["floors"][0][0], RECT[0] + 1 + f0[0], places=3)

    def test_the_other_map_is_never_drawn_and_identity_changes_need_two_checks(self):
        w = self.window()
        self.show(w, game_frame(HHG1, HHG1)); self.assertIsNotNone(self.show(w, game_frame(HHG1, HHG1))[0])
        d, text = self.show(w, game_frame(HHG2, HHG2))                  # map change: first check -> hidden at once
        self.assertIsNone(d); self.assertIn("PENDING", text)
        d, text = self.show(w, game_frame(HHG2, HHG2)); self.assertIn(f"OK - Henesys Hunting Ground II (Victoria Road) - {HHG2}", text)

    def test_uncertain_identity_hides_the_geometry(self):
        w = self.window()
        self.show(w, game_frame(HHG1, HHG1)); self.show(w, game_frame(HHG1, HHG1))
        for frame, rect, why in ((game_frame(HHG1, HHG1, scale=0.6), RECT, "UNRELIABLE"),       # fade
                                 (game_frame(HHG1, None), RECT, "NONE"),                       # no title
                                 (game_frame(HHG1, HHG1), None, "minimap not found")):          # no minimap
            d, text = self.show(w, frame, rect)
            self.assertIsNone(d, why); self.assertIn(why, text)
            self.show(w, game_frame(HHG1, HHG1)); self.show(w, game_frame(HHG1, HHG1))          # recover

    def test_a_map_without_title_evidence_is_never_drawn_over_the_game(self):
        w = self.window()
        for _ in range(3):
            d, text = self.show(w, game_frame(MG, None))
        self.assertIsNone(d); self.assertIn("not identified", text)

    def test_no_directory_scan_per_frame(self):
        w = self.window()
        with mock.patch.object(Path, "rglob", side_effect=AssertionError("scan")), \
                mock.patch.object(Path, "glob", side_effect=AssertionError("scan")):
            for _ in range(3):
                self.show(w, game_frame(HHG1, HHG1))

    def test_switching_on_refreshes_a_stale_index_outside_the_frame_path(self):
        w = self.window()
        with mock.patch.object(GC, "is_stale", return_value=True), mock.patch.object(GC, "build") as b:
            w.geometry_chk.setChecked(False); w.geometry_chk.setChecked(True)
        b.assert_called_once()


class TestIsolation(unittest.TestCase):
    # F-13 slice 1 (4621ed9, 2026-12-07; owner-mandated: the customer Start runs Smart Patrol, which navigates on the
    # catalog's geometry): the farm panel hosts Smart Patrol's start chain, whose catalog and map identity come from
    # the catalog. That use is allowed ONLY inside these Smart Patrol methods; the rest of the panel (the FarmLoop
    # path) stays as isolated from the catalog as the modules below.
    FARM_PANEL_SMART_PATROL = {"_sp_catalog", "_sp_chosen", "sp_identity"}

    def test_no_decision_recognition_or_safety_module_uses_the_catalog(self):
        import ast
        src = Path(GC.__file__).resolve().parent
        for f in list((src / "farm").glob("*.py")) + list((src / "perception").glob("*.py")) + [
                src / "engine.py", src / "maplib.py", src / "capture.py"]:
            self.assertNotIn("geometry_catalog", f.read_text(encoding="utf-8"), f.name)
        text = (src / "ui" / "farm_panel.py").read_text(encoding="utf-8")
        defs = [d for d in ast.walk(ast.parse(text)) if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for n, line in enumerate(text.splitlines(), 1):
            if "geometry_catalog" in line:
                inner = max((d for d in defs if d.lineno <= n <= d.end_lineno), key=lambda d: d.lineno, default=None)
                self.assertIn(getattr(inner, "name", None), self.FARM_PANEL_SMART_PATROL, f"farm_panel.py:{n}")


if __name__ == "__main__":
    unittest.main()
