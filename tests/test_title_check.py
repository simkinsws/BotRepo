"""Display-only map-title confirmation for the lab geometry layer (msbot.title_check; F1/F2 2026-11-27)."""
import ast
import unittest
from pathlib import Path

import cv2
import numpy as np

from msbot import maplib as M
from msbot import title_check as TC

ROOT = Path(__file__).resolve().parent.parent
T1 = cv2.imread(str(ROOT / "maps" / "henesys_hunting_ground_1" / "title.png"))      # "Henesys Hunting Ground I"
T2 = np.concatenate([T1, T1[:, -12:]], axis=1)                                          # "... I" + one more letter
AT = (60, 40)


def screen(title=T1, scale=1.0, clip=None):
    """A game frame whose minimap header (filled with the title's own background colour) shows `title`."""
    f = np.full((600, 800, 3), 40, np.uint8)
    bg = T1[0, 0]
    f[AT[1] - 6:AT[1] + T1.shape[0] + 6, AT[0] - 10:AT[0] + T2.shape[1] + 40] = bg
    if title is not None:
        t = title.astype(np.float32) * scale
        if clip is not None:
            t = np.minimum(t, clip)
        h, w = title.shape[:2]; f[AT[1]:AT[1] + h, AT[0]:AT[0] + w] = np.clip(t, 0, 255).astype(np.uint8)
    return f


TITLES = [("hhg1", T1), ("hhg2", T2)]


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class TestObservation(unittest.TestCase):
    def test_hhg1_screen_is_hhg1_and_the_longer_hhg2_title_is_rejected_by_missing_letters(self):
        o = {x.id: x for x in TC.observe(screen(T1), TITLES)}
        self.assertGreaterEqual(o["hhg2"].score, M.TITLE_MIN)               # the old matcher alone would accept it
        self.assertGreater(o["hhg2"].missing, 0)
        self.assertEqual(TC.decide(o.values())[:2], ("MATCH", "hhg1"))

    def test_hhg2_screen_is_hhg2_and_the_shorter_hhg1_title_continues(self):
        o = {x.id: x for x in TC.observe(screen(T2), TITLES)}
        self.assertTrue(o["hhg1"].continues)
        self.assertEqual(TC.decide(o.values())[:2], ("MATCH", "hhg2"))

    def test_brightness_boundary_uses_the_existing_white_level(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1, clip=M.TITLE_WHITE), TITLES))[0], "MATCH")       # 250
        st, mid, why = TC.decide(TC.observe(screen(T1, clip=M.TITLE_WHITE - 1), TITLES))                   # 249
        self.assertEqual((st, mid), ("UNRELIABLE", None)); self.assertIn("transition", why)

    def test_fading_and_loading_frames_are_never_identified(self):
        for scale in (0.97, 0.8, 0.5, 0.2):                                 # fade out / loading dark frames
            o = TC.observe(screen(T2, scale=scale), TITLES)
            self.assertTrue(any(x.matches for x in o), scale)               # the matcher still "sees" a title ...
            self.assertEqual(TC.decide(o)[0], "UNRELIABLE", scale)          # ... but it is not trusted
        self.assertEqual(TC.decide(TC.observe(np.zeros((600, 800, 3), np.uint8), TITLES))[0], "NONE")
        self.assertEqual(TC.decide(TC.observe(screen(None), TITLES))[0], "NONE")

    def test_two_identical_titles_are_ambiguous(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1), [("a", T1), ("b", T1.copy())]))[:2], ("AMBIGUOUS", None))

    def test_title_band_stays_inside_the_title_roi_and_finds_the_same_title(self):
        f = screen(T1); band = TC.title_roi((40, 80, 190, 200), f.shape)
        X1, Y1, X2, Y2 = M.TITLE_ROI
        self.assertTrue(X1 <= band[0] < band[2] <= X2 and Y1 <= band[1] < band[3] <= Y2)
        self.assertEqual(TC.decide(TC.observe(f, TITLES, band))[:2], TC.decide(TC.observe(f, TITLES))[:2])
        self.assertEqual(TC.decide(TC.observe(f, TITLES, TC.title_roi((40, 300, 190, 420), f.shape)))[0], "NONE")

    def test_missing_template_or_tiny_frame(self):
        self.assertEqual(TC.decide(TC.observe(screen(T1), [("x", None)]))[0], "NONE")
        self.assertEqual(TC.decide(TC.observe(np.zeros((5, 5, 3), np.uint8), TITLES))[0], "NONE")


class TestConfirmation(unittest.TestCase):
    def setUp(self):
        self.clk = Clock(); self.c = TC.TitleConfirmer(clock=self.clk)

    def step(self, frame, dt=TC.CHECK_S):
        self.clk.t += dt
        return self.c.update(frame, TITLES)

    def test_needs_two_agreeing_checks(self):
        self.assertEqual(self.step(screen(T1)).status, "PENDING")
        self.assertFalse(self.c.state.verified)
        self.assertEqual(self.step(screen(T1), 0.1).status, "PENDING")       # < CHECK_S: no second check yet
        st = self.step(screen(T1), TC.CHECK_S)
        self.assertEqual((st.status, st.map_id), ("VERIFIED", "hhg1"))

    def test_stale_identity_dropped_on_the_first_failing_check_after_at_most_check_s(self):
        self.step(screen(T1)); self.step(screen(T1)); self.assertTrue(self.c.state.verified)
        self.assertTrue(self.step(screen(T1, scale=0.6), 0.2).verified)     # detection delay: not checked yet
        st = self.step(screen(T1, scale=0.6), TC.CHECK_S - 0.2)             # the check: dropped immediately
        self.assertEqual((st.status, st.map_id), ("UNRELIABLE", None))
        self.assertEqual(self.step(screen(T1)).status, "PENDING")           # back: needs 2 checks again
        self.assertTrue(self.step(screen(T1)).verified)

    def test_map_change_hhg1_to_hhg2_never_verifies_the_old_map_on_the_new_screen(self):
        self.step(screen(T1)); self.step(screen(T1))
        st = self.step(screen(T2))
        self.assertEqual((st.status, st.map_id), ("PENDING", "hhg2"))
        self.assertEqual((self.step(screen(T2)).status, self.c.state.map_id), ("VERIFIED", "hhg2"))

    def test_no_frame_resets_at_once(self):
        self.step(screen(T1)); self.step(screen(T1))
        self.assertEqual(self.c.update(None, TITLES).status, "NONE")


def _imports(path):
    """Every module name an import statement in `path` names (parsed, not text: docstrings and comments do not
    count). `from .. import title_check` gives 'title_check'; `from ..title_check import X` gives '..title_check'."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = "." * node.level + (node.module or "")
            out += [mod] + [a.name for a in node.names]
    return out


def _readers(src, attr):
    """{(file relative to src, enclosing function)} of every place in msbot that READS `attr`: an attribute access
    `x.attr` or the name as a string (getattr(x, "attr")). Function definitions named `attr` are not reads."""
    out = set()

    def visit(node, rel, owner):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name                                   # the innermost enclosing function
        if (isinstance(node, ast.Attribute) and node.attr == attr) or \
                (isinstance(node, ast.Constant) and node.value == attr):
            out.add((rel, owner))
        for child in ast.iter_child_nodes(node):
            visit(child, rel, owner)
    for f in src.rglob("*.py"):
        visit(ast.parse(f.read_text(encoding="utf-8")), f.relative_to(src).as_posix(), "<module>")
    return out


class TestDisplayOnly(unittest.TestCase):
    def test_no_decision_or_safety_module_uses_title_check(self):
        """The farm loop and its modules (farm/: input, the lab verification, the release guard, ...), the engine,
        maplib, capture, EVERY Smart Patrol module (the executor, the controller, app_run, app_config, assembly and the
        rest; review nit, 2026-12-07) and the farm panel (the FarmLoop map guard) never import title_check (an import
        check: the farm panel's docstrings may name it). Map architecture step 2 (approved 2026-11-28): maps_app
        imports it ONLY for the start-up identity (which map to open)."""
        src = ROOT / "msbot"
        sp = sorted((src / "smart_patrol").rglob("*.py"))
        files = list((src / "farm").glob("*.py")) + [src / "engine.py", src / "maplib.py", src / "capture.py",
                                                     src / "ui" / "farm_panel.py"] + sp
        self.assertIn(src / "farm" / "input.py", files)
        for name in ("executor", "controller", "app_run", "app_config", "assembly"):
            self.assertIn(src / "smart_patrol" / f"{name}.py", sp)
        for f in files:
            names = _imports(f)
            self.assertFalse([n for n in names if "title_check" in n or n == "TitleConfirmer"], f.name)
        uses = [n for n in _imports(src / "maps_app.py") if "title_check" in n]
        self.assertEqual(uses, ["title_check"])                                    # one import, in _catalog_pack

    def test_the_smart_patrol_identity_is_the_only_decision_reader_of_the_live_title(self):
        """F-13 completion (2026-12-07): the live title identity reaches a decision through ONE function,
        FarmPanel.sp_identity (Smart Patrol's map identity), via MainWindow.live_map. The other readers of the title
        state are display only (map_observed / map_identity: the pages, the status, the map preview). That identity
        never bypasses the run's registration start gate: tests/test_f13_app_wiring.TestEndToEnd.test_b19_b22_real_run
        starts through start_farm with the REAL SmartPatrolRun and shows the gate refusing before any key-down, and
        TestIdentity.test_b12_a_geometry_map_without_a_title_starts_only_through_the_gate shows an unconfirmed
        identity left to the gate."""
        src = ROOT / "msbot"
        self.assertEqual(_readers(src, "live_map"), {("ui/farm_panel.py", "sp_identity")})
        title_state = {r for r in _readers(src, "geo_title") if r[0] != "ui/main_window.py"}
        self.assertEqual({f for f, _ in title_state}, {"ui/page_data.py"})          # the lab page's display row
        for f, _ in _readers(src, "map_observed") | _readers(src, "map_identity"):
            self.assertIn(f, ("ui/main_window.py", "ui/page_data.py", "ui/status_service.py", "ui/map_preview.py",
                              "ui/shell/status_view.py"), f)


if __name__ == "__main__":
    unittest.main()
