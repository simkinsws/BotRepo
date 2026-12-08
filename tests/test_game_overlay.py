"""The overlay on the game window: switched off when Windows cannot hide it from the bot's capture, follows the game's
client area, draws without errors; the normal view is the HUD only (Overlay V2), the diagnostic view is lab only. The
real capture exclusion is measured on the desktop (README); here the Windows calls are faked (offscreen tests). The
HUD itself: tests/test_overlay_hud.py."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication                                  # noqa: E402

from msbot.config import ConfigStore, MonsterConfig, Profile               # noqa: E402
from msbot.observation import MonsterObs, PlayerObs                       # noqa: E402
from msbot.ui.game_overlay import GameOverlay                              # noqa: E402
from tests import synthetic as S                                            # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeU32:
    def __init__(self, affinity_ok=True):
        self.affinity_ok, self.calls = affinity_ok, []

    def GetWindowLongW(self, h, i): return 0
    def SetWindowLongW(self, h, i, v): self.calls.append(("style", v)); return 1
    def SetLayeredWindowAttributes(self, h, key, a, f): self.calls.append(("key", key, f)); return 1
    def SetWindowDisplayAffinity(self, h, v): self.calls.append(("affinity", v)); return 1 if self.affinity_ok else 0
    def SetWindowLongPtrW(self, h, i, v): self.calls.append(("owner", v.value or 0)); self.owner = v.value or 0; return 1
    def GetWindow(self, h, cmd):
        if cmd == 4: return getattr(self, "owner", 0)
        if cmd == 3: return getattr(self, "above_game", 0)
        return 0
    def GetForegroundWindow(self): return getattr(self, "fg", 0)
    def SetWindowPos(self, h, after, x, y, w, hh, f):
        a = None if after is None else (after.value if hasattr(after, "value") else after)
        if a is not None and a >= 2 ** 63: a -= 2 ** 64                         # (HWND)-1 / -2 as signed
        if f & 0x3 == 0x3:
            self.calls.append(("z", a))
            if a != -1: self.above_game = h.value                               # Windows: the overlay is now above the game
        else: self.calls.append(("pos", x, y, w, hh))
        return 1


def obs(fresh=True, age=0.0):
    p = PlayerObs(x=640.0, feet_y=464.0, box=(633, 404, 648, 419), confidence=1.0, facing="left")
    mons = (MonsterObs("slime", 560.0, 464.0, (550, 430, 560, 440), 0.9, "left"),
            MonsterObs("slime", 900.0, 464.0, (890, 430, 900, 440), 0.9, "right"))
    bars = (MonsterObs("HP bar", 700.0, 464.0, (676, 392, 724, 402), 1.0, "left"),)
    return SimpleNamespace(player=p, monsters=mons, monster_bars=bars, monsters_fresh=fresh, monsters_age_s=age,
                           minimap=SimpleNamespace(rect=(5, 70, 160, 185)), marker=(50.0, 50.0))


class TestOverlay(unittest.TestCase):
    def overlay(self, ok=True):
        ov = GameOverlay(win32=FakeU32(ok)); self.addCleanup(ov.deleteLater)
        return ov

    def test_capture_exclusion_is_required(self):
        ov = self.overlay(True)
        self.assertTrue(ov.prepare()); self.assertTrue(ov.capture_hidden)
        kinds = [c[0] for c in ov.win32.calls]
        self.assertIn("key", kinds); self.assertIn(("affinity", 0x11), ov.win32.calls)
        style = [c[1] for c in ov.win32.calls if c[0] == "style"][0]
        self.assertTrue(style & 0x20 and style & 0x80000 and style & 0x08000000)    # click-through, layered, no focus
        bad = self.overlay(False)
        self.assertFalse(bad.prepare()); self.assertFalse(bad.capture_hidden)
        self.assertFalse(bad.follow(0x1234, (10, 20, 1366, 768)))                  # never shown unprotected
        self.assertFalse(bad.isVisible())

    def test_follows_the_game_client_area_and_is_never_owned_by_it(self):
        ov = GameOverlay(win32=FakeU32()); self.addCleanup(ov.deleteLater); ov.prepare()
        self.assertTrue(ov.follow(0x1234, (40, 71, 1366, 768)))
        self.assertNotIn(("owner", 0x1234), ov.win32.calls)                      # no cross-process owner (cursor bug)
        self.assertIn(("pos", 40, 71, 1366, 768), ov.win32.calls)
        n = len(ov.win32.calls); ov.follow(0x1234, (40, 71, 1366, 768))
        self.assertEqual(len(ov.win32.calls), n)                                  # nothing redone when unchanged

    def test_an_existing_owner_is_removed(self):
        ov = GameOverlay(win32=FakeU32()); self.addCleanup(ov.deleteLater); ov.prepare()
        ov.win32.owner = 0x1234                                                  # e.g. set by an older build
        ov.follow(0x1234, (40, 71, 800, 600))
        self.assertEqual(ov.win32.owner, 0); self.assertIn(("owner", 0), ov.win32.calls)

    def test_topmost_only_while_the_game_has_focus_else_just_above_the_game(self):
        ov = GameOverlay(win32=FakeU32()); self.addCleanup(ov.deleteLater); ov.prepare()
        ov.win32.fg = 0x1234                                                     # game focused
        ov.follow(0x1234, (40, 71, 800, 600))
        self.assertIn(("z", -1), ov.win32.calls)                                 # HWND_TOPMOST
        ov.win32.calls.clear(); ov.follow(0x1234, (40, 71, 800, 600))
        self.assertEqual(ov.win32.calls, [])                                     # unchanged: no repeated calls
        ov.win32.fg = 0x9999; ov.win32.above_game = 0x5555                       # another program in front
        ov.follow(0x1234, (40, 71, 800, 600))
        self.assertIn(("z", 0x5555), ov.win32.calls)                             # inserted right above the game
        ov.win32.calls.clear(); ov.follow(0x1234, (40, 71, 800, 600))
        self.assertEqual(ov.win32.calls, [])                                     # already right above the game
        ov.win32.above_game = 0                                                  # game became the top normal window
        ov.follow(0x1234, (40, 71, 800, 600))
        self.assertIn(("z", -2), ov.win32.calls)                                 # HWND_NOTOPMOST

    def test_draws_without_errors_in_both_views(self):
        ov = self.overlay(); ov.prepare(); ov.resize(1366, 768)
        st = SimpleNamespace(mode="dry_run", running=True, state="ATTACK", reason="slime in range (60 <= 70 px)",
                             target="slime dx -80 px (left)", stopped_reason="")
        farm = SimpleNamespace(attack_range_px=70, left_bound=20.0, right_bound=90.0, left_bound_y=50.0,
                               right_bound_y=50.0, screen_px_per_minimap_px=15.5)
        from msbot.smart_patrol.monster_source import from_engine
        from msbot.ui.overlay_hud import hud_data
        o = obs()
        o.t, o.monsters_status, o.monsters_frame_id = __import__("time").monotonic(), SimpleNamespace(value="OK"), 1
        ov.set_data(o, farm, st, hud=hud_data(st, o), picture=from_engine(o))
        self.assertFalse(ov.grab().toImage().isNull())                           # normal view: the HUD
        ov.diagnostic = True                                                     # (set_diagnostic is lab only)
        self.assertFalse(ov.grab().toImage().isNull())                           # diagnostic view: + the markers
        ov.set_data(obs(fresh=False, age=0.9), None, None); ov.grab()              # no run, no picture: still fine


class TestSafetyText(unittest.TestCase):
    """0.1.3-perf1 safety re-check M-1 (the stuck-key MAJOR-1 class), now in the HUD's strip: the overlay never says the
    keys were released while a key's release may not have reached the game; it names the key first and is never cut.
    Nothing pending: the stop / pause reason in full (the old status line cut it at 70 characters)."""
    RIGHT = ("The release of Right may not have reached the game because another window was in front.", "Right")
    AWAY = "game window not in front: paused, keys released"
    CLOSED = ("game window closed - bot STOPPED, all keys released. Open the game, then press Start to continue. "
              "More words so the reason is longer than seventy characters.")

    def st(self, running, reason="", stopped="", state="PAUSED"):
        return SimpleNamespace(mode="smart_patrol", running=running, state=state, reason=reason,
                               stopped_reason=stopped, target="")

    def test_nothing_pending_is_the_reason_in_full(self):
        from msbot.ui.overlay_hud import safety_text
        self.assertEqual(safety_text(self.st(True, self.AWAY), None), ("pause", self.AWAY))
        self.assertEqual(safety_text(self.st(False, stopped=self.CLOSED), None), ("stop", self.CLOSED))   # not cut
        self.assertEqual(safety_text(self.st(True, "x" * 90), None), ("pause", "x" * 90))
        self.assertEqual(safety_text(self.st(True, "patrol", state="TRAVEL"), None), (None, None))
        self.assertEqual(safety_text(self.st(False, stopped=None), None)[0], "stop")
        self.assertEqual(safety_text(None, self.RIGHT), (None, None))                 # no run: no HUD (as before)
        self.assertEqual(safety_text(SimpleNamespace(mode="off"), self.RIGHT), (None, None))

    def test_a_latched_run_is_a_stop_with_its_reason_in_full(self):
        from msbot.ui.overlay_hud import safety_text
        reason = "climb timeout on rope 3: latched for review " + "y" * 60
        self.assertEqual(safety_text(self.st(True, reason, state="LATCHED"), None), ("stop", reason))

    def test_a_pending_key_is_named_and_nothing_claims_a_release(self):
        from msbot.ui.overlay_hud import safety_text
        run = safety_text(self.st(True, self.AWAY), self.RIGHT)
        self.assertEqual(run, ("stop", "KEY MAY STILL BE DOWN: Right"))
        stop = safety_text(self.st(False, stopped=self.CLOSED), self.RIGHT)
        self.assertEqual(stop, ("stop", "KEY MAY STILL BE DOWN: Right. Click the game, then press and release Right "
                                        "once."))
        for _, t in (run, stop):
            self.assertNotIn("released", t.lower().replace("press and release", ""))
        run2 = safety_text(self.st(True, "patrol", state="TRAVEL"), self.RIGHT)          # also while running normally
        self.assertEqual(run2, ("stop", "KEY MAY STILL BE DOWN: Right"))

    def test_the_paint_reads_the_registry(self):
        from msbot.ui.overlay_hud import Hud, hud_data
        ov = GameOverlay(win32=FakeU32()); self.addCleanup(ov.deleteLater); ov.prepare(); ov.resize(1366, 768)
        s = self.st(True, self.AWAY)
        ov.set_data(obs(), None, s, hud=hud_data(s, obs()))
        for live, want in ((None, self.AWAY), (self.RIGHT, "KEY MAY STILL BE DOWN: Right")):
            drawn = []
            orig = Hud.strip
            with mock.patch.object(Hud, "strip", autospec=True,
                                   side_effect=lambda hud, p, L, text, kind, *a: (drawn.append(text),
                                                                                  orig(hud, p, L, text, kind, *a))[1]),                     mock.patch("msbot.ui.game_overlay.live_texts", return_value=live):
                ov.grab()
            self.assertEqual(drawn, [want])


class TestMainWindowToggle(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})

    def window(self):
        from msbot.ui.main_window import MainWindow
        w = MainWindow(self.store); self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        return w

    def test_on_hides_the_preview_off_shows_it(self):
        w = self.window()
        w.overlay_factory = lambda: GameOverlay(win32=FakeU32(True))
        self.assertTrue(w.set_overlay(True)); self.assertTrue(w.view.isHidden())
        self.assertTrue(w.settings["overlay"])
        w.set_overlay(False); self.assertIsNone(w.game_overlay); self.assertFalse(w.view.isHidden())

    def test_refused_protection_keeps_the_preview(self):
        w = self.window()
        w.overlay_factory = lambda: GameOverlay(win32=FakeU32(False))
        with mock.patch("msbot.ui.qt_requests.QMessageBox") as box:
            self.assertFalse(w.set_overlay(True))
            box.information.assert_called_once()
        self.assertIsNone(w.game_overlay); self.assertFalse(w.overlay_chk.isChecked())
        self.assertFalse(w.view.isHidden()); self.assertFalse(w.settings["overlay"])

    def test_the_diagnostic_view_is_a_lab_only_toggle_off_at_start(self):
        w = self.window()                                                        # not the lab: no toggle at all
        self.assertIsNone(w.overlay_diag_chk)
        w.overlay_factory = lambda: GameOverlay(win32=FakeU32(True)); w.set_overlay(True)
        self.assertFalse(w.set_overlay_diagnostic(True)); self.assertFalse(w.game_overlay.diagnostic)
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            lab = self.window()
            self.assertIsNotNone(lab.overlay_diag_chk); self.assertFalse(lab.overlay_diag_chk.isChecked())
            lab.overlay_factory = lambda: GameOverlay(win32=FakeU32(True)); lab.set_overlay(True)
            self.assertFalse(lab.game_overlay.diagnostic)                        # off by default
            lab.overlay_diag_chk.setChecked(True); self.assertTrue(lab.game_overlay.diagnostic)
            lab.set_overlay(False); lab.set_overlay(True)                         # a new overlay keeps the choice
            self.assertTrue(lab.game_overlay.diagnostic)
            lab.overlay_diag_chk.setChecked(False); self.assertFalse(lab.game_overlay.diagnostic)


if __name__ == "__main__":
    unittest.main()
