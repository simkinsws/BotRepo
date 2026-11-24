"""Regression tests for the problems found during Phase 1 stabilization (one test per identified problem)."""
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from msbot.config import Profile, character_key  # noqa: E402
from msbot.engine import MAX_CACHE_S, PerceptionEngine  # noqa: E402
from msbot.observation import Status  # noqa: E402
from msbot.perception.minimap import MinimapLock, rect_verified  # noqa: E402
from msbot.perception.vitals import bar_percent  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_foundation import Src  # noqa: E402

LIVE = Path(__file__).parent / "fixtures" / "live" / "perion_hp0.png"     # lossless live capture, HP 0/162, MP 89/89
HP_LIVE, MP_LIVE = (503, 751, 608, 765), (611, 751, 716, 765)              # measured on the live frame


@unittest.skipUnless(LIVE.exists(), "live fixture missing")
class TestLiveFrame(unittest.TestCase):
    def test_empty_hp_bar_reads_zero_not_misaligned(self):
        im = cv2.imread(str(LIVE))
        v, st, det = bar_percent(im, HP_LIVE, "hp")
        self.assertEqual((st, v.percent), (Status.OK, 0.0), det)
        v, st, det = bar_percent(im, MP_LIVE, "mp")
        self.assertEqual(st, Status.OK); self.assertGreaterEqual(v.percent, 99.0)
        for wrong in ((440, 751, 495, 765), (300, 708, 700, 725)):            # dark HUD / chat bar: never "0 %"
            self.assertEqual(bar_percent(im, wrong, "hp")[1], Status.EMPTY_OR_MISALIGNED)

    def test_live_minimap_locks_and_marker_is_the_yellow_dot(self):
        from msbot.config import MinimapConfig
        from msbot.perception.minimap import find_marker
        im = cv2.imread(str(LIVE)); lock = MinimapLock()
        for i in range(3):
            r, src, _, det = lock.update(im, MinimapConfig(), i * 0.03)
        self.assertEqual((r, src), ((5, 72, 250, 158), "auto"))
        pos, st, _ = find_marker(im, r, MinimapConfig())                     # red dots (other players) ignored
        self.assertEqual(st, Status.OK); self.assertEqual(pos, (69.5, 65.5))


class TestMinimapLock(unittest.TestCase):
    def test_alternating_detections_never_lock_and_say_so(self):
        from msbot.perception import minimap as M
        lock = MinimapLock(); seq = [(5, 72, 217, 211), (3, 69, 219, 216)] * 3
        with mock.patch.object(M, "find_minimap_rect", side_effect=[(r, "") for r in seq]):
            outs = [lock.update(S.scene(), None, i) for i in range(6)]
        self.assertTrue(all(o[0] is None for o in outs))
        self.assertIn("alternating", outs[-1][3]); self.assertIn("manual", outs[-1][3])

    def test_verification_rejects_a_rectangle_without_frame_lines(self):
        self.assertTrue(rect_verified(S.scene(), S.MAP_RECT))
        self.assertFalse(rect_verified(S.scene(), (300, 300, 500, 450)))
        self.assertFalse(rect_verified(S.scene(), (1300, 700, 1400, 800)))


class TestCacheSafety(unittest.TestCase):
    def test_cached_monsters_never_outlive_the_hard_limit(self):
        eng = PerceptionEngine(replace(S.profile(), monster_interval_s=10.0))   # misconfigured: 10 s interval
        f = Src([S.scene()]).grab(); f.t = 0.0; eng.process(f)
        g = Src([S.scene()]).grab(); g.t = 0.1
        o = eng.process(g)
        self.assertFalse(o.monsters_fresh); self.assertAlmostEqual(o.monsters_age_s, 0.1)
        h = Src([S.scene()]).grab(); h.t = 20.5                              # > max(MAX_CACHE_S, 2 x interval)
        o = eng.process(h)
        self.assertTrue(o.monsters_fresh); self.assertEqual(o.monsters_frame_id, h.frame_id)

    def test_cached_age_is_bounded_on_every_frame(self):
        eng = PerceptionEngine(S.profile())
        src = Src([S.scene()] * 40); worst = 0.0
        for i in range(40):
            f = src.grab(); f.t = i * 0.033; o = eng.process(f)
            if not o.monsters_fresh:
                worst = max(worst, o.monsters_age_s)
                self.assertNotEqual(o.monsters_frame_id, f.frame_id)
        self.assertLessEqual(worst, eng.profile.monster_interval_s + 1e-9)
        self.assertLessEqual(worst, MAX_CACHE_S)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TestGdiCapture(unittest.TestCase):
    def test_gdi_grab_matches_pillow_on_the_desktop(self):
        from PIL import ImageGrab
        from msbot.capture import _gdi_grab, enable_dpi_awareness
        enable_dpi_awareness()
        box = (0, 0, 64, 48)
        for _ in range(3):                                                   # the screen may change between grabs
            a = _gdi_grab(*box)
            b = cv2.cvtColor(np.asarray(ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")), cv2.COLOR_RGB2BGR)
            if np.array_equal(a, b):
                break
        self.assertEqual(a.shape, (48, 64, 3)); self.assertTrue(np.array_equal(a, b))


class TestCalibrationSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, profile, frame):
        from msbot.ui.calibration import CalibrationDialog
        d = CalibrationDialog(profile, frame)
        d.asked = []
        d.answer = True
        d.confirm = lambda title, text: (d.asked.append(text), d.answer)[1]
        d.warned = []; d.warn = d.warned.append
        self.addCleanup(d.deleteLater)
        return d

    def select(self, d, target, rect):
        d.target.setCurrentIndex(d.target.findData(target)); d._on_rect(*rect)

    def test_monster_region_as_character_template_needs_confirmation(self):
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 900, 430, "left"),))
        d = self.dialog(S.profile(), frame)
        mx, my = 900 + S.MON_PART[0], 430 + S.MON_PART[1]
        before = d.profile.template(character_key("left"))
        d.answer = False                                                     # user says "no"
        self.select(d, "char_left", (mx, my, mx + 10, my + 10)); d.apply()
        self.assertIn("monster 'snail'", d.asked[0])
        self.assertTrue(np.array_equal(d.profile.template(character_key("left")), before))   # NOT overwritten

    def test_character_region_as_monster_template_needs_confirmation(self):
        frame = S.scene(char=(640, 400, "left"))
        d = self.dialog(S.profile(), frame)
        d.monster_box.setCurrentText("snail")
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        d.answer = False
        self.select(d, "mon_left", (hx, hy, hx + 10, hy + 10)); d.apply()
        self.assertIn("your detected character", d.asked[0])

    def test_overwrite_asks_selection_is_cleared_and_undo_restores(self):
        frame = S.scene(char=(640, 400, "left"))
        d = self.dialog(S.profile(), frame)
        old = d.profile.template(character_key("left"))
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        self.select(d, "char_left", (hx + 1, hy + 1, hx + 16, hy + 16)); d.apply()
        self.assertTrue(any("Replace the existing CHARACTER left" in a for a in d.asked))
        self.assertIsNone(d._sel)                                            # selection cleared after Apply
        d.target.setCurrentIndex(d.target.findData("char_right")); d.apply()   # nothing selected -> refused
        self.assertIn("Drag a rectangle", d.result.toPlainText())
        d.undo()
        self.assertTrue(np.array_equal(d.profile.template(character_key("left")), old))

    def test_fixed_minimap_button_stores_a_manual_rectangle(self):
        d = self.dialog(Profile(name="x"), S.scene())
        d.fix_minimap()
        self.assertEqual(d.profile.minimap.mode, "manual")
        self.assertLessEqual(max(abs(a - b) for a, b in zip(d.profile.minimap.manual_rect, S.MAP_RECT)), 1)

    def test_preview_labels_are_short_and_full_key_is_a_tooltip(self):
        from msbot.ui.calibration import _short
        self.assertEqual(_short("monster_orange_mushroom_left"), "orange_mushroom left")
        self.assertEqual(_short("character_right"), "character right")


if __name__ == "__main__":
    unittest.main()


L = Path(__file__).parent / "fixtures" / "live"


def live(name):
    return cv2.imread(str(L / f"perion_{name}.png"))


def perion_profile(head_rect=(711, 484, 726, 499)):
    """Templates cut from the live template-source frame exactly as in the calibrated 'perion_live' profile."""
    from msbot.config import MonsterConfig, VitalsConfig, crop, monster_key
    src = live("template_source")
    head = crop(src, head_rect); snail = crop(src, (531, 133, 541, 143)); stump = crop(src, (99, 680, 109, 690))
    p = Profile(name="perion", monsters=(MonsterConfig("blue_snail"), MonsterConfig("dark_stump")),
                vitals=VitalsConfig(hp_rect=HP_LIVE, mp_rect=MP_LIVE))
    p = p.with_template(character_key("right"), head).with_template(character_key("left"), head[:, ::-1].copy())
    for n, t in (("blue_snail", snail), ("dark_stump", stump)):
        p = p.with_template(monster_key(n, "left"), t).with_template(monster_key(n, "right"), t[:, ::-1].copy())
    return p


@unittest.skipUnless((L / "perion_blink.png").exists(), "live fixtures missing")
class TestFinalLiveSession(unittest.TestCase):
    """Defects confirmed in the final live recording (live_runs/20261121-204904)."""

    def test_blinking_character_is_found_with_a_hair_template(self):
        from msbot.perception.character import detect_character
        old = detect_character(live("blink"), perion_profile((712, 495, 727, 510)))     # template incl. the eyes
        new = detect_character(live("blink"), perion_profile())                         # hair, above the eyes
        self.assertEqual(old[1], Status.NOT_FOUND)
        self.assertEqual(new[1], Status.OK, new[2]); self.assertGreaterEqual(new[0].confidence, 0.99)

    def test_hp_low_warning_dark_flash_is_read_and_drain_animation_is_refused(self):
        v, st, det = bar_percent(live("hp_dark_flash"), HP_LIVE, "hp")                  # game: 46/162 = 28.4 %
        self.assertEqual(st, Status.OK, det); self.assertAlmostEqual(v.percent, 28.4, delta=2.5)
        v, st, det = bar_percent(live("hp_drain_anim"), HP_LIVE, "hp")                  # game 61/178, bar shows old
        self.assertIsNone(v); self.assertEqual(st, Status.EMPTY_OR_MISALIGNED); self.assertIn("animating", det)

    def test_fast_monster_search_equals_exact_on_live_pixels(self):
        from msbot.perception.monsters import detect_monsters
        p = perion_profile()
        for name in ("many_monsters", "template_source"):
            fast, exact = detect_monsters(live(name), p, coarse=True), detect_monsters(live(name), p)
            self.assertEqual({m.box for m in fast[0]}, {m.box for m in exact[0]}, name)
        self.assertGreaterEqual(len(exact[0]), 3)


class TestLostCharacterThrottle(unittest.TestCase):
    def test_full_frame_search_runs_at_most_once_per_interval_while_lost(self):
        from unittest import mock
        import msbot.engine as E
        calls = []
        real = E.detect_character
        eng = PerceptionEngine(S.profile())
        with mock.patch.object(E, "detect_character", side_effect=lambda *a, **k: (calls.append(a[2]), real(*a, **k))[1]):
            outs = []
            for i in range(10):                                  # character absent, 50 ms apart
                f = Src([S.scene(char=None)]).grab(); f.t = 100 + i * 0.05; outs.append(eng.process(f))
            self.assertEqual(len(calls), 1)                      # 0.5 s throttle (and never on monster frames):
            # t = 0 only within these 0.45 s -> 1 full search, not 10
            self.assertTrue(all(o.player is None and o.player_status == Status.NOT_FOUND for o in outs))
            self.assertIn("throttled", outs[1].player_detail)
            f = Src([S.scene()]).grab(); f.t = 101.05             # character back: found within CHAR_FULL_MAX_S
            self.assertEqual(eng.process(f).player_status, Status.OK)
            f = Src([S.scene()]).grab(); f.t = 101.1              # tracked: searched every frame (local window)
            self.assertEqual(eng.process(f).player_status, Status.OK); self.assertIsNotNone(calls[-1])


class TestThrottleOnlyWhenLost(unittest.TestCase):
    def test_slow_frames_do_not_throttle_a_character_that_was_found(self):
        # regression: frames > 0.5 s apart expired the search hint and throttled a FOUND character to NOT_FOUND
        eng = PerceptionEngine(S.profile())
        for i in range(4):
            f = Src([S.scene()]).grab(); f.t = 100 + i * 0.7
            self.assertEqual(eng.process(f).player_status, Status.OK, i)


def _flash(img, x, y, amp=80, seed=0):
    """Uneven red tint + noise on the character (the live hit flash dropped the score to ~0.78-0.84)."""
    rng = np.random.default_rng(seed)
    g = img.copy(); reg = g[y:y + 64, x:x + 40].astype(np.int32)
    reg[..., 2] += 70; reg += rng.integers(-amp, amp, reg.shape)
    g[y:y + 64, x:x + 40] = np.clip(reg, 0, 255).astype(np.uint8)
    return g


class TestCharacterContinuity(unittest.TestCase):
    """Live defects (Perion 21:31): an identical-looking player made every frame AMBIGUOUS, and the hit flash
    dropped the score below the threshold - both stopped the farm loop."""

    def setUp(self):
        self.eng = PerceptionEngine(S.profile())
        f = Src([S.scene(char=(640, 400, "left"))]).grab(); f.t = 50.0
        self.assertEqual(self.eng.process(f).player_status, Status.OK)       # a fresh position to continue from

    def at(self, img, t):
        f = Src([img]).grab(); f.t = t
        return self.eng.process(f)

    def test_identical_player_far_away_is_resolved_by_continuity(self):
        img = S.scene(char=(645, 400, "left")); S.paste(img, S.CHAR, 950, 400)   # look-alike 300 px away
        o = self.at(img, 50.1)                                                    # (outside the local window)
        self.assertEqual(o.player_status, Status.OK, o.player_detail)
        self.assertAlmostEqual(o.player.x, 645 + S.HEAD[0] + 7.5, delta=1)
        img = S.scene(char=(648, 400, "left")); S.paste(img, S.CHAR, 790, 400)   # 140 px: inside the window
        o = self.at(img, 50.2)
        self.assertEqual(o.player_status, Status.OK, o.player_detail); self.assertIn("continuity", o.player_detail)
        self.assertAlmostEqual(o.player.x, 648 + S.HEAD[0] + 7.5, delta=1)

    def test_identical_player_overlapping_stays_ambiguous(self):
        img = S.scene(char=(645, 400, "left")); S.paste(img, S.CHAR, 690, 400)   # 45 px away: cannot decide
        o = self.at(img, 50.1)
        self.assertIsNone(o.player); self.assertEqual(o.player_status, Status.AMBIGUOUS)

    def test_hit_flash_is_tracked_only_near_the_last_position(self):
        o = self.at(_flash(S.scene(char=(642, 400, "left")), 642, 400), 50.1)
        self.assertEqual(o.player_status, Status.OK, o.player_detail); self.assertIn("tracked", o.player_detail)
        self.assertLess(o.player.confidence, 0.9)
        fresh = PerceptionEngine(S.profile())                                  # no recent position: not accepted
        f = Src([_flash(S.scene(char=(642, 400, "left")), 642, 400)]).grab()
        self.assertEqual(fresh.process(f).player_status, Status.NOT_FOUND)


class TestBlinkAfterHit(unittest.TestCase):
    """Live 10:07 (Gate C): after a hit the character blinks for 0.3-2 s (recorded); one frame below the tracking
    threshold used to drop the hint, the strict full-frame search then failed for the whole blink -> attacks paused."""

    def test_one_invisible_frame_does_not_lose_the_character_for_the_blink(self):
        eng = PerceptionEngine(S.profile())
        def at(img, t):
            f = Src([img]).grab(); f.t = t; return eng.process(f)
        self.assertEqual(at(S.scene(char=(640, 400, "left")), 50.0).player_status, Status.OK)
        o = at(S.scene(char=None), 50.05)                                       # blink: not visible at all
        self.assertIsNone(o.player)
        for k, t in enumerate((50.1, 50.15, 50.2, 50.4, 50.8)):               # flashing + knocked back 50 px
            o = at(_flash(S.scene(char=(640 + 10 * k, 400, "left")), 640 + 10 * k, 400, seed=k), t)
            self.assertEqual(o.player_status, Status.OK, (t, o.player_detail))
            self.assertAlmostEqual(o.player.x, 640 + 10 * k + S.HEAD[0] + 7.5, delta=2)

    def test_hint_expires_and_far_matches_are_never_tracked(self):
        eng = PerceptionEngine(S.profile())
        def at(img, t):
            f = Src([img]).grab(); f.t = t; return eng.process(f)
        at(S.scene(char=(640, 400, "left")), 50.0)
        at(S.scene(char=None), 50.05)
        o = at(_flash(S.scene(char=(900, 400, "left")), 900, 400), 50.1)       # flash 260 px away: not "us"
        self.assertIsNone(o.player)
        o = at(_flash(S.scene(char=(640, 400, "left")), 640, 400), 52.0)       # hint older than 1.5 s
        self.assertIsNone(o.player)
