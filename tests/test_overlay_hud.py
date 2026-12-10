"""Overlay V2 HUD (msbot.ui.overlay_hud + GameOverlay's normal / diagnostic views): the focused checks of
OVERLAY_V2_PLAN.md section 6. Offscreen; the Windows calls are faked (tests.test_game_overlay.FakeU32)."""
import inspect
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, QRectF                                    # noqa: E402
from PySide6.QtGui import QFontMetricsF, QImage, QPainter, QRegion          # noqa: E402
from PySide6.QtWidgets import QApplication                                  # noqa: E402

from msbot.observation import MonsterObs, PlayerObs                         # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView                   # noqa: E402
from msbot.ui import game_overlay as GO                                     # noqa: E402
from msbot.ui import overlay_hud as V                                       # noqa: E402
from tests.test_game_overlay import FakeU32                                 # noqa: E402

app = QApplication.instance() or QApplication([])

SIZES = [(560, 420), (640, 480), (800, 600), (1000, 750), (1200, 900), (1366, 768), (1708, 960), (2049, 1152)]
COSMIC_MM = (0, 0, 205, 248)          # [M] the lab client's minimap on the recorded 800x600 Cosmic frames
QUEST_HELPER_BOTTOM = 40              # [M] the Quest Helper bar spans y 23-40 there
ROOT = Path(__file__).resolve().parents[1]
HHG2_FRAME = ROOT / "tests/fixtures/real/marker_reference/hhg2_stall_frame_45.00.png"   # REAL 800x600 Cosmic, HHG II
HHG2_WINDOW_RIGHT = 205               # [M] its minimap WINDOW ends at x 204 (border + shadow); the content at 161 (INV-68)
SEGOE = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "segoeui.ttf")


def snap(state="ATTACK", running=True, reason="Pig in range (54 <= 70 px)", stopped="", mode="smart_patrol"):
    return SimpleNamespace(mode=mode, running=running, state=state, reason=reason, stopped_reason=stopped, target="-")


def obs(hp=74.0, mp=None, mm=COSMIC_MM, t=None):
    ok, no = SimpleNamespace(value="OK"), SimpleNamespace(value="NOT_FOUND")
    return SimpleNamespace(t=t, player=PlayerObs(x=430.0, feet_y=316.0, box=(422, 256, 438, 272), confidence=1.0,
                                                 facing="left"),
                           minimap=SimpleNamespace(rect=mm) if mm is not None else None,
                           hp=SimpleNamespace(percent=hp) if hp is not None else None, hp_status=ok if hp is not None else no,
                           mp=SimpleNamespace(percent=mp) if mp is not None else None, mp_status=ok if mp is not None else no)


def picture(age, ok=True, n=2, now=None):
    now = time.monotonic() if now is None else now
    mons = tuple(MonsterObs("Pig", 300.0 + 60 * i, 330.0, (290 + 60 * i, 310, 310 + 60 * i, 330), 0.9, "left")
                 for i in range(n))
    return MonsterView("rb8", ok, mons, now - age, 7)


def overlay(w=800, h=600):
    ov = GO.GameOverlay(win32=FakeU32()); ov.prepare(); ov.resize(w, h)
    return ov


def keyed_pixels(img):
    """(x, y) of every pixel that is NOT the colour key (what the window would show over the game)."""
    out = []
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            if img.pixel(x, y) & 0xFFFFFF != 0x010101:
                out.append((x, y))
    return out


def render(ov):
    img = QImage(ov.width(), ov.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(GO.KEY)
    p = QPainter(img); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    drawn = ov.paint_markers(p)
    p.end()
    return img, drawn


class TestAge(unittest.TestCase):
    """1. The age shown: freshness thresholds and hysteresis; the age = now - the capture time; it keeps counting when
    frames stall (the UI poll's tick)."""

    def test_thresholds_and_hysteresis(self):
        f = V.freshness
        self.assertEqual(f(0.30, True), "fresh"); self.assertEqual(f(0.60, True), "fresh")
        self.assertEqual(f(0.61, True), "delayed"); self.assertEqual(f(0.80, True), "delayed")
        self.assertEqual(f(0.81, True), "stale")                               # the decision's exact rule
        self.assertEqual(f(0.57, True, prev="delayed"), "delayed")            # hysteresis: back only below 0.55
        self.assertEqual(f(0.54, True, prev="delayed"), "fresh")
        self.assertEqual(f(0.30, False), "unavailable"); self.assertEqual(f(None, True), "unavailable")
        self.assertEqual(f(-0.2, True), "unavailable")                         # dated in the future: another clock

    def test_stale_is_the_decisions_own_limit(self):
        from msbot.smart_patrol.controller import SmartPatrolConfig
        from msbot.smart_patrol import monster_source as MS
        self.assertEqual(V.STALE_S, SmartPatrolConfig().max_monster_age_s)
        self.assertEqual((V.FUTURE_TOL_S, V.NO_PICTURE_T), (MS.FUTURE_TOL_S, MS.NO_PICTURE_T))

    def test_no_green_for_the_age(self):                                        # D3 revised (owner)
        self.assertEqual(V.FRESH_COL["fresh"], "text2")
        cols = {V.T.get(v, v).upper() for v in V.FRESH_COL.values()}
        self.assertFalse(cols & {V.T["success"].upper(), V.T["success_bright"].upper()})

    def test_age_at_paint_time(self):
        now = 1000.0
        pic = MonsterView("rb8", True, (), now - 0.42, 1)
        self.assertAlmostEqual(V.picture_age(pic, now), 0.42)
        self.assertAlmostEqual(V.picture_age(pic, now + 0.5), 0.92)            # later paint: larger, never hidden
        self.assertIsNone(V.picture_age(MonsterView("rb8", True, (), V.NO_PICTURE_T), now))
        self.assertIsNone(V.picture_age(None, now))
        drawn = []
        ov = overlay(); self.addCleanup(ov.deleteLater)
        ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=pic)
        orig = V.Hud._age
        with mock.patch.object(GO.time, "monotonic", return_value=now + 0.3), \
                mock.patch.object(V.Hud, "_age", autospec=True,
                                  side_effect=lambda h, p, L, slot, age, fresh, ic: (drawn.append((round(age, 2), fresh)),
                                                                                   orig(h, p, L, slot, age, fresh, ic))):
            render(ov)
        self.assertEqual(drawn, [(0.72, "delayed")])

    def test_a_stall_asks_for_a_refresh_only_while_a_run_is_running(self):
        ov = overlay(); self.addCleanup(ov.deleteLater); ov.show()
        ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=picture(0.3))
        ov._asked_t = 100.0
        self.assertFalse(ov.stall_due(now=100.1))                               # asked recently: nothing
        self.assertTrue(ov.stall_due(now=100.0 + GO.STALL_REPAINT_S))            # a stall: refresh (fresh snapshot)
        st = snap(running=False, stopped="stopped by the user")
        ov.set_data(obs(), None, st, hud=V.hud_data(st, obs())); ov._asked_t = 100.0
        self.assertFalse(ov.stall_due(now=200.0))                               # stopped: no idle refreshes
        ov.set_data(obs(), None, None); ov._asked_t = 100.0                     # no run: no HUD, no refresh
        self.assertFalse(ov.stall_due(now=200.0))
        ov.hide()

    def test_a_refresh_at_once_when_the_observation_turns_too_old_running_or_stopped(self):   # re-check (a) / (b)
        ov = overlay(); self.addCleanup(ov.deleteLater); ov.show()
        for st in (snap(), snap(running=False, stopped="stopped by the user")):
            o = obs(t=100.0)
            ov.set_data(o, None, st, hud=V.hud_data(st, o)); ov._asked_t = 100.7          # last paint: still current
            self.assertFalse(ov.stall_due(now=100.0 + V.STALE_S))                        # not yet too old
            self.assertTrue(ov.stall_due(now=100.0 + V.STALE_S + 0.01), st.running)     # at once, not 0.25 s later
            ov._asked_t = 100.0 + V.STALE_S + 0.01                                       # that refresh showed "—"
            self.assertEqual(ov.stall_due(now=105.0), st.running)                       # stopped: nothing more
        ov.hide()

    def test_an_old_observation_shows_target_hp_and_mp_as_unknown(self):      # review MAJOR-2, re-check (c)
        o = obs(hp=74.0, mp=50.0, t=100.0)
        d = V.hud_data(snap(), o)
        self.assertEqual((d.target, d.hp, d.mp, d.obs_t), (("Pig", 54), 74.0, 50.0, 100.0))
        self.assertIs(V.aged(d, 100.0 + V.STALE_S), d)                                   # up to the decision's limit
        old = V.aged(d, 100.0 + V.STALE_S + 0.01)
        self.assertEqual((old.state, old.target, old.hp, old.mp, old.old), ("ATTACK", None, None, None, True))
        nt = V.hud_data(snap(), obs())
        self.assertIs(V.aged(nt, 1e9), nt)                                               # no capture time: as given
        ov = overlay(); self.addCleanup(ov.deleteLater)
        o = obs(hp=74.0, mp=50.0, t=100.0, mm=None)                      # no minimap: the layout has a target slot
        ov.set_data(o, None, snap(), hud=d)
        self.assertIn("target", [s[0] for s in ov._layout().slots])
        texts, bars = [], []
        with mock.patch.object(GO.time, "monotonic", lambda: 100.0 + V.STALE_S + 0.01), \
                mock.patch.object(V.Hud, "_text", autospec=True,
                                  side_effect=lambda h, p_, r, text, *a, **k: texts.append(text)), \
                mock.patch.object(V.Hud, "_bar", autospec=True,
                                  side_effect=lambda h, p_, L, r, pct, kind: bars.append((kind, pct))):
            render(ov)
        self.assertEqual(texts, ["ATTACKING", "—", "—", "—"])       # the run's own state; target, seen, age unknown
        self.assertEqual(bars, [("hp", None), ("mp", None)])        # the bars' own "—"


class TestSnapshotAndPolicy(unittest.TestCase):
    """2-5. One snapshot; the markers come only from the HUD's picture and only in the lab's diagnostic view; nothing
    is fabricated; no timer, prediction or smoothing."""

    def test_hud_data_from_one_snapshot(self):
        o = obs(hp=74.0, mp=None)
        self.assertEqual(V.hud_data(snap(), o), V.HudData("ATTACK", ("Pig", 54), 74.0, None))
        self.assertEqual(V.hud_data(snap("APPROACH", reason="Pig 120 px to the left"), o).target, ("Pig", 120))
        self.assertEqual(V.hud_data(snap("ATTACK", reason="HP bar in range (12 <= 70 px)"), o).target, ("HP bar", 12))
        self.assertIsNone(V.hud_data(snap("WAIT", reason="Pig is in reach horizontally but 40 px higher/lower"),
                                     o).target)
        self.assertIsNone(V.hud_data(snap("TRAVEL", reason="Pig in range (54 <= 70 px)"), o).target)   # state rules
        stopped = V.hud_data(snap(running=False, stopped="stopped by the user"), o)
        self.assertEqual((stopped.state, stopped.target), ("STOPPED", None))
        self.assertIsNone(V.hud_data(None, o)); self.assertIsNone(V.hud_data(snap(mode="off"), o))

    def test_unreadable_values_are_a_dash_never_a_guess(self):
        d = V.hud_data(snap(), obs(hp=None, mp=None))
        self.assertEqual((d.hp, d.mp), (None, None))
        self.assertEqual(V.state_word("SOMETHING_NEW"), V.OTHER_STATE)          # never shown as another state
        texts = []
        L = V.layout(800, 600, COSMIC_MM)
        img = QImage(800, 600, QImage.Format.Format_ARGB32_Premultiplied); img.fill(GO.KEY)
        p = QPainter(img)
        with mock.patch.object(V.Hud, "_text", autospec=True,
                               side_effect=lambda h, p_, r, text, *a, **k: texts.append(text)):
            V.Hud().paint(p, L, d, None, None, None, None, "unavailable")
        p.end()
        self.assertEqual(texts.count("—"), 2)                                    # monsters seen, age
        src = inspect.getsource(V).lower()
        for banned in ("tracking: live", "real time", "real-time", "confidence:"):
            self.assertNotIn(banned, src.replace("never real time", "").replace("not a real-time", ""))

    def test_no_timer_prediction_or_smoothing(self):
        for mod in (V, GO):
            src = inspect.getsource(mod)
            for banned in ("QTimer", "QPropertyAnimation", "interpolat", "predict", "lerp", "ema("):
                self.assertNotIn(banned, src.replace("No prediction", "").replace("no prediction", ""), mod.__name__)

    def test_set_data_schedules_the_paint_at_once(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        with mock.patch.object(ov, "update") as upd:
            ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=picture(0.3))
            ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=picture(0.3))
        self.assertEqual(upd.call_count, 2)                                     # the same poll, no deferral

    def test_the_normal_view_draws_only_the_hud_and_its_strip(self):
        for st, warn in ((snap(), False), (snap("PAUSED", reason="game window not in front: paused, keys released"),
                                            True)):
            ov = overlay(); self.addCleanup(ov.deleteLater)
            ov.set_data(obs(), None, st, hud=V.hud_data(st, obs()), picture=picture(0.3))
            img, drawn = render(ov)
            r = drawn.adjusted(-1, -1, 1, 1)
            outside = [xy for xy in keyed_pixels(img) if not r.contains(*xy)]
            self.assertEqual(outside, [], st.state)                             # no marker anywhere in the game
            self.assertTrue(ov._region_of(ov._painted).subtracted(ov._region).isEmpty())   # the region covers it
            self.assertEqual(len(ov._painted), 2 if warn else 1)                # HUD body (+ strip), drawn separately
            if warn:
                self.assertGreater(drawn.height(), V.layout(800, 600, COSMIC_MM).h + 2 * V.RIM)

    def test_the_update_covers_the_previous_region_and_only_the_drawn_rects(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        paused = snap("PAUSED", reason="game window not in front: paused, keys released")
        ov.set_data(obs(), None, paused, hud=V.hud_data(paused, obs()))
        before = QRegion(ov._region)                                             # HUD + its strip
        with mock.patch.object(ov, "update") as upd:
            ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()))    # the strip goes away
        asked = upd.call_args.args[0]
        self.assertTrue(before.subtracted(asked).isEmpty())                     # the old strip is repainted (cleared)
        patrol = {"draw": dict(floors=[], ropes=[], clip=COSMIC_MM), "text": None}
        ov.set_data(obs(), None, snap(), patrol=patrol, hud=V.hud_data(snap(), obs()))
        gap = QRect(400, 150, 20, 20)                  # below the HUD, right of the minimap: inside their bounding box
        self.assertTrue(QRegion(gap).subtracted(ov._region) == QRegion(gap))     # a region, not a bounding box

    def test_no_run_draws_nothing(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        ov.set_data(obs(), None, None, picture=picture(0.3))
        img, drawn = render(ov)
        self.assertIsNone(drawn); self.assertEqual(keyed_pixels(img), [])

    def test_the_diagnostic_view_is_lab_only_and_off_by_default(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        self.assertFalse(ov.diagnostic)
        with mock.patch.object(GO.release, "lab_mode", return_value=False):
            self.assertFalse(ov.set_diagnostic(True)); self.assertFalse(ov.diagnostic)
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1", "MSBOT_RELEASE": "1"}):
            self.assertFalse(ov.set_diagnostic(True))                            # a release configuration: never
        with mock.patch.object(GO.release, "lab_mode", return_value=True):
            self.assertTrue(ov.set_diagnostic(True)); self.assertTrue(ov.set_diagnostic(True))
            self.assertFalse(ov.set_diagnostic(False))

    def test_diagnostic_rings_only_for_a_usable_picture_and_only_its_monsters(self):
        cases = ((picture(0.40), 2), (picture(0.70), 2), (picture(0.85), 0), (picture(0.30, ok=False), 0),
                 (None, 0), (MonsterView("rb8", True, picture(0.3).monsters, V.NO_PICTURE_T), 0))
        for pic, rings in cases:
            ov = overlay(); self.addCleanup(ov.deleteLater); ov.diagnostic = True
            ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=pic)
            got, captions = [], []
            orig = V.Hud.strip
            with mock.patch.object(V, "paint_rings", side_effect=lambda p, m, s: got.extend(m)), \
                    mock.patch.object(V.Hud, "strip", autospec=True,
                                      side_effect=lambda h, p, L, t, k, *a: (captions.append(t), orig(h, p, L, t, k, *a))[1]):
                render(ov)
            self.assertEqual(len(got), rings, pic and pic.picture_t)
            if rings:
                self.assertEqual(tuple(got), pic.monsters)                        # the HUD's own picture
                self.assertIn("where monsters were, not where they are", captions[0])
            else:
                self.assertIn("monster rings hidden", captions[0])

    def test_diagnostic_rings_never_without_their_age_caption(self):           # review MAJOR-1: D4 labels
        paused = snap("PAUSED", reason="game window not in front: paused, keys released")
        for st, rings in ((snap(), 2), (paused, 0), (snap(running=False, stopped="stopped by the user"), 0)):
            ov = overlay(); self.addCleanup(ov.deleteLater); ov.diagnostic = True
            ov.set_data(obs(), None, st, hud=V.hud_data(st, obs()), picture=picture(0.3))
            got, kinds = [], []
            orig = V.Hud.strip
            with mock.patch.object(V, "paint_rings", side_effect=lambda p, m, s: got.extend(m)), \
                    mock.patch.object(V.Hud, "strip", autospec=True,
                                      side_effect=lambda h, p, L, t, k, *a: (kinds.append(k), orig(h, p, L, t, k, *a))[1]):
                render(ov)
            self.assertEqual(len(got), rings, st.state)
            self.assertEqual("diag" in kinds, bool(rings), st.state)              # rings exactly when captioned

    def test_no_target_bracket_from_a_shifted_dx(self):
        src = inspect.getsource(GO)
        self.assertNotIn("def target_x", src)                                   # the multiple-TARGET defect class
        self.assertNotIn("TARGET", inspect.getsource(V.paint_rings))


class TestLayout(unittest.TestCase):
    """6 and 8. The layout does not depend on the data; every worst-case text fits its slot; the HUD never covers the
    minimap or the Quest Helper band (Cosmic)."""

    def test_layout_is_data_independent_and_every_text_fits(self):
        params = inspect.signature(V.layout).parameters
        self.assertEqual(list(params), ["W", "H", "minimap"])                   # no data: nothing jumps
        for W, H in SIZES:
            for mm in (COSMIC_MM, None, (0, 0, int(205 * W / 800), int(248 * H / 600))):
                L = V.layout(W, H, mm)
                s = L.s
                ic, ic2 = round(16 * s), round(14 * s)
                slots = {n: x1 - x0 for n, x0, x1 in L.slots}
                adv = lambda px, w, t: QFontMetricsF(V.font(px, w)).horizontalAdvance(t)   # noqa: E731
                self.assertGreaterEqual(slots["state"], ic + 6 * s + max(adv(L.f_primary, 700, w)
                                                                         for w in set(V.STATE_WORD.values())))
                self.assertGreaterEqual(slots["age"], ic2 + 5 * s + adv(L.f_secondary, 700, "9.99 s"))
                self.assertGreaterEqual(slots["mon"], ic2 + 5 * s + adv(L.f_secondary, 600, "99" if L.compact
                                                                       else "99 seen"))
                if "target" in slots:
                    self.assertGreaterEqual(slots["target"], ic2 + 5 * s + adv(L.f_secondary, 600, "No target"))
                self.assertGreaterEqual(min(L.f_primary, L.f_secondary, L.f_small), V.FLOOR["small"])
                self.assertLessEqual(L.x + L.w, W); self.assertGreaterEqual(L.x, 0)
                if mm is not None:
                    hud = QRectF(L.x - V.RIM, L.y - V.RIM, L.w + 2 * V.RIM, L.h + 2 * V.RIM)
                    self.assertFalse(hud.intersects(QRectF(mm[0], mm[1], mm[2] - mm[0], mm[3] - mm[1])), (W, H, mm))

    def test_cosmic_800_keeps_the_approved_place(self):
        L = V.layout(800, 600, COSMIC_MM)
        self.assertEqual(L.y, 48); self.assertGreater(L.y - V.RIM, QUEST_HELPER_BOTTOM)
        self.assertGreaterEqual(L.x - V.RIM, COSMIC_MM[2])

    @unittest.skipUnless(sys.platform == "win32" and os.path.exists(SEGOE), "Segoe UI (Windows)")
    def test_the_hud_clears_the_minimap_window_not_only_its_content(self):
        """INV-68: on a REAL 800x600 Cosmic frame (HHG II) the engine's minimap rect is the map CONTENT (right edge 161);
        the minimap WINDOW reaches x 205 [M]. The HUD's rim must clear the window with the font the product draws
        (Segoe UI), at 100 % and on the frame stretched to 125 / 150 % (a DPI-unaware client). The offscreen test
        platform has no system fonts (its wider fallback makes the HUD compact, which would hide the defect), so the
        layout is computed in a child process whose offscreen platform reads C:\\Windows\\Fonts."""
        import cv2
        from msbot.config import MinimapConfig
        from msbot.perception.minimap import find_minimap_rect
        frame = cv2.imread(str(HHG2_FRAME))
        cases = []
        for k in (1.0, 1.25, 1.5):
            f = frame if k == 1.0 else cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_LINEAR)
            rect, _ = find_minimap_rect(f, MinimapConfig())
            cases.append((f.shape[1], f.shape[0], list(rect), HHG2_WINDOW_RIGHT * k))
        self.assertEqual(cases[0][2][2], 161)                          # the content, not the window
        code = ("import json, sys\nfrom PySide6.QtGui import QFontInfo, QGuiApplication\napp = QGuiApplication([])\n"
                "from msbot.ui import overlay_hud as V\nout = []\n"
                "for W, H, mm, _ in json.loads(sys.argv[1]):\n"
                "    L = V.layout(W, H, tuple(mm))\n"
                "    out.append(dict(x=L.x, w=L.w, compact=L.compact, slots=[s[0] for s in L.slots]))\n"
                "print(json.dumps(dict(family=QFontInfo(V.font(13, 700)).family(), layouts=out)))\n")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=os.path.dirname(SEGOE))
        r = subprocess.run([sys.executable, "-c", code, json.dumps(cases)], env=env, cwd=str(ROOT), capture_output=True,
                           text=True, timeout=120)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["family"], "Segoe UI")
        for (W, H, mm, window_right), L in zip(cases, got["layouts"]):
            self.assertFalse(L["compact"], (W, H))                    # the full HUD, every slot
            self.assertIn("target", L["slots"])
            self.assertGreaterEqual(L["x"] - V.RIM, window_right + 4, (W, H, mm, L))   # a visible gap, never over it
            self.assertLessEqual(L["x"] + L["w"] + V.RIM, W)
        self.assertLessEqual(got["layouts"][0]["w"], 540)             # "slightly" narrower: 576 -> 537 at 800x600

    def test_a_missed_minimap_does_not_move_the_hud(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        ov.set_data(obs(mm=COSMIC_MM), None, snap(), hud=V.hud_data(snap(), obs()))
        before = ov._layout()
        ov.set_data(obs(mm=None), None, snap(), hud=V.hud_data(snap(), obs()))
        self.assertEqual(ov._layout(), before)


class TestSafetyPriority(unittest.TestCase):
    """7. The longest product stop / pending-key / pause texts are shown complete at every size."""
    STOP = ("SAFETY CHECKS DELAYED - the Lie Detector / map checks have not run for 2.3s (window not responding) - "
            "stopped (latched), all keys released. Press Start to continue.")

    def test_long_texts_are_complete_at_every_size(self):
        from msbot.farm.input import remedy
        texts = [("stop", self.STOP), ("stop", f"KEY MAY STILL BE DOWN: Left, Right, Up. {remedy('Left, Right, Up')}"),
                 ("pause", "game window not in front: paused, keys released")]
        hud = V.Hud()
        for W, H in SIZES:
            L = V.layout(W, H, COSMIC_MM)
            for kind, text in texts:
                f, fm, pad, ic, th, r = hud._strip_geometry(L, text, kind)
                inner = r.right() - (r.left() + pad - 8 * L.s + ic + 6 * L.s) - pad + 8 * L.s
                need = fm.boundingRect(QRectF(0, 0, inner, 4000), int(V.Qt.TextFlag.TextWordWrap), text)
                self.assertLessEqual(need.height(), th + 0.5, (W, H, text[:30]))   # every line fits: nothing cut
                self.assertLessEqual(r.bottom(), H, (W, H))

    def test_a_pending_key_outranks_and_stops_the_variant(self):
        sev, text = V.safety_text(snap("PAUSED", reason="game window not in front: paused, keys released"),
                                  ("why", "Right"))
        self.assertEqual(sev, "stop"); self.assertNotIn("released", text)


class TestAssets(unittest.TestCase):
    def test_every_hud_icon_is_bundled_and_ships(self):
        from release_build import bundle_manifest as BM
        assets = next(e for e in BM.ENTRIES if e.dest == "msbot/assets")     # the release bundle's own manifest
        shipped = {os.path.basename(d)[:-4] for d in BM.entry_files(assets, None, None) if d.endswith(".svg")}
        for name in V.ICONS:
            self.assertTrue((V.LUCIDE / f"{name}.svg").exists(), name)
            self.assertIn(name, shipped, name)
            self.assertFalse(V.icon(name, "#FFFFFF", 16).isNull(), name)


class TestPaintCost(unittest.TestCase):
    """9. Measurement, not a CPU claim: the HUD paint stays sub-millisecond-class (the prototype measured 0.49-0.55 ms on
    the lab desktop). A generous bound only catches a gross regression (offscreen, unoptimised fonts)."""

    def test_hud_paint_is_cheap_and_cached(self):
        ov = overlay(); self.addCleanup(ov.deleteLater)
        ov.set_data(obs(), None, snap(), hud=V.hud_data(snap(), obs()), picture=picture(0.4))
        render(ov)                                                              # warm the caches
        n0 = len(ov._hud._body)
        ts = []
        for _ in range(60):
            t0 = time.perf_counter(); render(ov); ts.append(time.perf_counter() - t0)
        self.assertEqual(len(ov._hud._body), n0)                                # no new body per frame
        ts.sort()
        self.assertLess(ts[len(ts) // 2], 0.02)


if __name__ == "__main__":
    unittest.main()
