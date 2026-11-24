"""Generic maps (2026-11-22): values that were measured by hand on Perion are now measured per map/profile."""
import glob
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from msbot.config import ConfigStore, MonsterConfig, Profile, copy_base_profile
from msbot.farm.config import FarmConfig, load_farm, save_farm
from msbot.observation import MonsterObs
from msbot.perception.map_learn import BarHeightLearner, MapScaleMeter


def mon(name, x, feet):
    return MonsterObs(name=name, x=float(x), feet_y=float(feet), box=(0, 0, 1, 1), confidence=1.0, facing="left")


class TestMapScaleMeter(unittest.TestCase):
    def test_synthetic_walk_with_a_following_camera(self):
        # world texture; camera keeps the character at screen x 683; true scale 12 screen px per minimap px
        rng = np.random.default_rng(1)
        world = rng.integers(0, 255, (768, 6000), dtype=np.uint8)
        world = cv2.GaussianBlur(world, (0, 0), 2)
        m = MapScaleMeter(); wx = 1500.0
        for i in range(120):
            cam = int(wx - 683)
            frame = world[:, cam:cam + 1366]
            m.feed(i * 0.066, frame, 683.0, 500.0, 40.0 + wx / 12.0)
            wx += 8.0                                                         # walking right
        est, n = m.estimate
        self.assertIsNotNone(est); self.assertAlmostEqual(est, 12.0, delta=0.6)

    def test_missing_data_or_slow_frames_never_produce_a_sample(self):
        m = MapScaleMeter(); img = np.zeros((768, 1366), np.uint8)
        for i in range(50):
            m.feed(i * 0.5, img, 683.0, 500.0, float(i))                     # frames 0.5 s apart
        self.assertEqual(m.estimate, (None, 0))

    def test_recorded_perion_runs_give_about_16(self):
        runs = [r for r in sorted(glob.glob("data/farm_runs/farm_20261122-11*"))       # the Perion runs (scale ~16)
                if os.path.exists(os.path.join(r, "trace.jsonl"))]
        if not runs:
            self.skipTest("no recorded farm runs")
        samples = []
        for run in runs:
            with open(os.path.join(run, "trace.jsonl"), encoding="utf-8") as fh:
                rows = [json.loads(l) for l in fh]
            m = MapScaleMeter(); prev = None
            for r in rows:
                p, canvas, cols = r["player"], None, None
                if p is not None:
                    crop = cv2.imread(os.path.join(run, "frames", r["frame"]))
                    if crop is None:
                        continue
                    canvas = np.zeros((768, 1366, 3), np.uint8); ox, oy = r["origin"]
                    canvas[oy:oy + crop.shape[0], ox:ox + crop.shape[1]] = crop
                    if prev is not None:
                        cols = (max(ox, prev[0]) + 5, min(ox + crop.shape[1], prev[0] + prev[1]) - 5)
                        if cols[1] - cols[0] < 300:
                            canvas, cols = None, None
                    prev = (ox, crop.shape[1])
                m.feed(r["t"], canvas, p and p["x"], p and p["feet_y"], r["marker"][0] if r["marker"] else None, cols=cols)
            samples += m.samples
        if len(samples) < 5:
            self.skipTest("not enough walking in the recordings")
        self.assertAlmostEqual(float(np.median(samples)), 16.0, delta=1.0)


class TestBarHeightLearner(unittest.TestCase):
    def test_learns_per_monster_type_and_needs_consistent_pairs(self):
        bl = BarHeightLearner()
        for i in range(10):
            bl.feed([(600 + i, 500), (900, 470)], [mon("stump", 600 + i, 580), mon("tall", 902, 600)])
        got = bl.learned()
        self.assertEqual(got["stump"][0], 80); self.assertEqual(got["tall"][0], 130)

    def test_ambiguous_or_inconsistent_pairs_are_not_learned(self):
        bl = BarHeightLearner()
        for i in range(10):                                                    # two monsters under one bar
            bl.feed([(600, 500)], [mon("a", 598, 580), mon("b", 605, 580)])
        self.assertEqual(bl.learned(), {})
        for i in range(10):                                                    # wildly scattered
            bl.feed([(600, 500)], [mon("c", 600, 540 + 15 * i)])
        self.assertNotIn("c", bl.learned())


class TestEngineUsesPerMonsterValues(unittest.TestCase):
    def test_bar_offset_choice_and_band(self):
        from msbot.engine import PerceptionEngine
        from tests import synthetic as S
        p = S.profile()
        tall = replace(p, monsters=tuple(replace(m, bar_offset=130, feet_offset=150) for m in p.monsters))
        eng = PerceptionEngine(tall)
        self.assertEqual(eng.bar_offsets(), [130])
        self.assertGreaterEqual(eng._band_up(tall), 150 + 100)               # tall monster: wider search band
        self.assertEqual(PerceptionEngine(p).bar_offsets(), [80])             # nothing known: Perion stump value


class TestCopyProfileForANewMap(unittest.TestCase):
    def test_character_and_attack_settings_copied_map_values_not(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d)
        img = np.zeros((15, 15, 3), np.uint8)
        src = Profile(name="perion", monsters=(MonsterConfig("stump", feet_offset=44, bar_offset=80),),
                      templates={"character_left": img, "character_right": img, "monster_stump_left": img})
        st.save_profile(src)
        save_farm(st.profiles_dir / "perion", replace(FarmConfig(), key_attack="z", attack_range_px=90,
                                                       left_bound=10.0, right_bound=50.0, screen_px_per_minimap_px=16.0,
                                                       scale_samples=17))
        copy_base_profile(st, src, "ellinia")
        p, err = st.load_profile("ellinia")
        self.assertIsNone(err)
        self.assertEqual(sorted(p.templates), ["character_left", "character_right"])
        self.assertEqual(p.monsters, ())
        f = load_farm(st.profiles_dir / "ellinia")
        self.assertEqual((f.key_attack, f.attack_range_px), ("z", 90))
        self.assertIsNone(f.left_bound); self.assertEqual(f.scale_samples, 0)


if __name__ == "__main__":
    unittest.main()


class TestQuickMonsterSetup(unittest.TestCase):
    """One drag on a monster: both facings (mirror), feet from the character's ground (median of live frames)."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, frames_live):
        from msbot.ui.calibration import CalibrationDialog
        from tests import synthetic as S
        prof = S.profile()
        prof = replace(prof, monsters=(), templates={k: v for k, v in prof.templates.items() if k.startswith("character_")})
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 760, 434, "left"),))
        d = CalibrationDialog(prof, frame)
        d.confirm = lambda t, x: True; d.warned = []; d.warn = d.warned.append
        d.ask_name = lambda default: "pig"
        d.live_frames = lambda: [frame] * frames_live
        self.addCleanup(d.deleteLater)
        return d, S

    def test_one_drag_gives_both_facings_and_the_feet(self):
        d, S = self.dialog(6)
        x, y = 760 + S.MON_PART[0], 434 + S.MON_PART[1]
        d.target.setCurrentIndex(d.target.findData("mon_quick")); d._on_rect(x, y, x + 10, y + 10)
        d.apply()
        p = d.profile
        self.assertEqual([m.name for m in p.monsters], ["pig"])
        self.assertEqual(p.monsters[0].feet_offset, S.MON_FEET["snail"])                   # 26 px, from the ground
        left, right = p.template("monster_pig_left"), p.template("monster_pig_right")
        self.assertTrue((right == left[:, ::-1]).all())
        self.assertIn("median of", d.result.toPlainText()); self.assertIn("found on 6 of 6", d.result.toPlainText())

    def test_flat_or_huge_selection_is_refused_with_a_reason(self):
        d, S = self.dialog(0)
        d.target.setCurrentIndex(d.target.findData("mon_quick")); d._on_rect(100, 100, 300, 300)   # 200x200
        d.apply()
        self.assertEqual(d.profile.monsters, ()); self.assertIn("SMALL box", d.warned[-1])

    def test_without_live_frames_the_feet_come_from_one_frame_and_say_so(self):
        d, S = self.dialog(0)
        x, y = 760 + S.MON_PART[0], 434 + S.MON_PART[1]
        d.target.setCurrentIndex(d.target.findData("mon_quick")); d._on_rect(x, y, x + 10, y + 10)
        d.apply()
        self.assertEqual(d.profile.monsters[0].feet_offset, S.MON_FEET["snail"])
        self.assertIn("ONE frame", d.result.toPlainText())


class TestForestOfWisdomRun(unittest.TestCase):
    """Live 2026-11-22 13:01-13:02 (Forest of Wisdom): 49% of the time PAUSED 'no minimap position' (yellow-green
    minimap art = 2nd marker-coloured blob), and turn taps right after a burst were ignored by the game."""

    def test_second_yellow_blob_is_resolved_by_continuity(self):
        from msbot.config import MinimapConfig
        from msbot.perception.minimap import find_marker
        from msbot.observation import Status
        img = np.zeros((200, 200, 3), np.uint8)
        cv2.circle(img, (60, 50), 3, (0, 230, 255), -1)             # own marker (BGR yellow)
        cv2.circle(img, (30, 120), 3, (0, 230, 255), -1)            # yellow bit of the minimap art
        rect, cfg = (0, 0, 200, 200), MinimapConfig()
        pos, st, det = find_marker(img, rect, cfg)
        self.assertEqual(st, Status.AMBIGUOUS)                      # no history: still refused
        pos, st, det = find_marker(img, rect, cfg, near=(59.0, 50.0))
        self.assertEqual(st, Status.OK); self.assertAlmostEqual(pos[0], 60, delta=1); self.assertIn("continuity", det)
        img = np.zeros((200, 200, 3), np.uint8)                     # two separate small blobs 8 px apart:
        cv2.circle(img, (60, 50), 2, (0, 230, 255), -1); cv2.circle(img, (68, 50), 2, (0, 230, 255), -1)
        self.assertEqual(len(__import__("msbot.perception.minimap", fromlist=["x"]).marker_components(img, cfg)), 2)
        self.assertEqual(find_marker(img, rect, cfg, near=(59.0, 50.0))[1], Status.AMBIGUOUS)

    def test_no_turn_tap_during_the_attack_swing(self):
        from tests.test_farm_input import CFG, ME, at, ev, loop, mon
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))                       # burst right
        fl.tick(at(clk, dict(monsters=[mon(550)], player=replace(ME, facing="right")), dt=0.4))   # target behind
        self.assertEqual(fl.status.turns, 0); self.assertIn("swing", fl.status.attempted)
        fl.tick(at(clk, dict(monsters=[mon(550)], player=replace(ME, facing="right")), dt=0.6))   # swing over
        self.assertEqual(fl.status.turns, 1); self.assertTrue(fl.status.running)


class TestSlimesOnBothSides(unittest.TestCase):
    """Live forest 13:11-13:12: walk right/left/right/left within 1 s; turn taps right/left/right; a false
    'did not turn' stop although the taps had turned the character."""

    def setUp(self):
        from tests.test_farm_input import ME, at, ev, loop, mon
        self.ME, self.at, self.ev, self.loop, self.mon = ME, at, ev, loop, mon

    def test_walk_does_not_flip_between_two_similar_slimes(self):
        fl, kb, es, clk, _ = self.loop("attack")
        for i in range(10):                                       # slimes at -150 / +170, hopping +-30 px
            jig = 30 if i % 2 else -30
            fl.tick(self.at(clk, dict(monsters=[self.mon(600 - 150 + jig), self.mon(600 + 170 - jig)],
                                      marker=(50.0 + 0.3 * i, 60.0)), dt=0.1))
        downs = [k for e, k in self.ev(kb) if e == "down"]
        self.assertEqual(len(set(downs)), 1, downs)                # one direction, not left/right/left

    def test_switches_side_when_the_other_is_clearly_nearer(self):
        fl, kb, es, clk, _ = self.loop("attack")
        fl.tick(self.at(clk, dict(monsters=[self.mon(450), self.mon(800)], marker=(50.0, 60.0)), dt=0.1))   # left
        fl.tick(self.at(clk, dict(monsters=[self.mon(450), self.mon(680)], marker=(50.3, 60.0)), dt=0.1))   # +80 vs -150
        self.assertEqual(self.ev(kb)[-1], ("down", "right"))

    def test_no_turning_straight_back_and_no_false_stop(self):
        fl, kb, es, clk, notes = self.loop("attack")
        right, left = replace(self.ME, facing="right"), replace(self.ME, facing="left")
        fl.tick(self.at(clk, dict(monsters=[self.mon(560)], player=right), dt=1.0))         # behind: turn left
        self.assertEqual(fl.status.turns, 1)
        fl.tick(self.at(clk, dict(monsters=[self.mon(640)], player=left), dt=0.3))          # slime now right: no
        self.assertEqual(fl.status.turns, 1); self.assertIn("not turning straight back", fl.status.attempted)
        for _ in range(4):                                                                  # later: taps that WORK
            fl.tick(self.at(clk, dict(monsters=[self.mon(640)], player=left), dt=1.3))
            fl.tick(self.at(clk, dict(monsters=[self.mon(560)], player=right), dt=1.3))
        self.assertTrue(fl.status.running, notes)                                           # never 'did not turn'
