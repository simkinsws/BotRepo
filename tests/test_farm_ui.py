"""Phase 2 farming panel in the real MainWindow (offscreen). No real input is ever created here."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from msbot.capture import WindowSource  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402
from tests.test_ui import Loop, pump  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeGuard:
    """Stands in for the key-release guard (msbot.farm.release_guard.ReleaseGuard): no process, nothing is ever sent.
    The real guard is a separate process that sends REAL key-ups when its host dies - no UI test may arm one."""

    def __init__(self, keys, log=None, ok=True):
        self.keys, self.log, self.ok, self.running, self.events = list(keys), log, ok, False, []

    def start(self, timeout=8.0):
        self.events.append("start"); self.running = self.ok
        return self.ok

    def alive(self):
        return self.running

    def disarm(self, timeout=5.0):
        self.events.append("disarm"); self.running = False
        return True

    def status(self):
        return dict(state="armed" if self.running else "not running", guard_pid=None, keys=len(self.keys))


class _Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.store = ConfigStore(self.d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test"})

    def window(self, factory):
        w = MainWindow(self.store, source_factory=factory)
        w.farm.warn = self.warned = mock.Mock(); w.farm.confirm = mock.Mock(return_value=True)
        w.farm.input_blocked = lambda hwnd: None
        guards = self.guards = []                            # every guard this window's farm panel asked for
        w.farm.release_guard = lambda keys, log: (guards.append(FakeGuard(keys, log)), guards[-1])[1]
        self.addCleanup(lambda: (w.close(), w.deleteLater(), app.processEvents()))
        return w


class TestFarmPanel(_Base):
    def test_dry_run_shows_decisions_and_never_creates_input(self):
        w = self.window(lambda: Loop(S.scene(char=(640, 400, "left"), monsters=(("snail", 640 + 300, 400 + 64 - 30, "left"),))))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None and w.worker.latest().obs.player is not None))
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            w.farm.mode.setCurrentIndex(0); w.farm.start_farm()
            self.assertTrue(pump(lambda: w.farm.labels["State"].text().startswith(("APPROACH", "WAIT")), 10))
            kb.assert_not_called()
        self.assertIsNone(w.farm.loop.engine)
        self.assertTrue(pump(lambda: "would walk right" in w.farm.labels["Attempted input"].text(), 10),
                        w.farm.labels["Attempted input"].text())
        w.farm.stop_farm(); self.assertFalse(w.farm.loop.snapshot().running)

    def test_movement_only_needs_game_window_watching_box_and_confirmation(self):
        w = self.window(lambda: Loop(S.scene()))
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        w.farm.mode.setCurrentIndex(1)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            w.farm.start_farm()                                              # screenshot-like source: refused
            self.assertIn("live game window", self.warned.call_args[0][0]); kb.assert_not_called()
        api = FakeApi()
        w2 = self.window(lambda: WindowSource("MapleStory", api=api))
        w2.start(); pump(lambda: w2.worker.latest() is not None, 10)
        w2.farm.mode.setCurrentIndex(1)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            w2.farm.start_farm()                                             # box not ticked: refused
            self.assertIn("watching", w2.farm.warn.call_args[0][0]); kb.assert_not_called()
            w2.farm.watching.setChecked(True); w2.farm.confirm.return_value = False
            w2.farm.start_farm()                                             # user said no: nothing created
            kb.assert_not_called(); self.assertIsNone(w2.farm.loop)
            w2.farm.confirm.return_value = True
            w2.farm.start_farm()                                             # all conditions met
            kb.assert_called_once()
            self.assertTrue(w2.farm.loop.snapshot().running)
            w2.stop()                                                        # capture STOP also stops the farm
            self.assertFalse(w2.farm.loop.snapshot().running)



class TestFarmPanelRegressions(_Base):
    def test_second_start_stops_the_first_loop(self):
        # regression (live 21:26): START FARM twice ran two loops in parallel, both sending pulses
        w = self.window(lambda: Loop(S.scene()))
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        w.farm.start_farm(); first = w.farm.loop
        w.farm.start_farm(); second = w.farm.loop
        self.assertIsNot(first, second)
        self.assertFalse(first.snapshot().running); self.assertTrue(second.snapshot().running)
        import threading
        self.assertEqual(sum(t.name == "farm-loop" and t.is_alive() for t in threading.enumerate()), 1)

    def test_movement_refused_when_windows_would_block_the_keys(self):
        # regression (live 21:29): the game runs as administrator, the bot did not -> keys silently dropped
        api = FakeApi()
        w = self.window(lambda: WindowSource("MapleStory", api=api))
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        w.farm.mode.setCurrentIndex(1); w.farm.watching.setChecked(True)
        w.farm.input_blocked = lambda hwnd: "MapleStory runs as administrator but this bot does not"
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            w.farm.start_farm()
            kb.assert_not_called()
        self.assertIn("administrator", w.farm.warn.call_args[0][0])


if __name__ == "__main__":
    unittest.main()


class TestBoundaryIndication(_Base):
    """User request: show that LEFT/RIGHT edges are really set, and where they are relative to the character."""

    def _obs(self, marker_x, player_x=600.0):
        from msbot.observation import CaptureStatus, MinimapObs, Observation, PlayerObs, Status
        me = PlayerObs(x=player_x, feet_y=544.0, box=(593, 484, 608, 499), confidence=1.0, facing="right")
        mm = MinimapObs(rect=(10, 20, 230, 120), source="auto", age_s=0.0)
        return Observation(frame_id=1, t=1.0, capture=CaptureStatus.OK, frame_size=(1366, 768), foreground=True,
                           player=me, player_status=Status.OK, minimap=mm, marker=(marker_x, 60.0),
                           marker_status=Status.OK)

    def test_overlay_draws_edges_on_the_minimap_and_the_game_view(self):
        import numpy as np
        from dataclasses import replace
        from msbot.farm.config import FarmConfig
        from msbot.overlay import MAGENTA, draw_observation
        img = np.zeros((768, 1366, 3), np.uint8)
        cfg = replace(FarmConfig(), left_bound=10.0, right_bound=120.0)
        out = draw_observation(img, self._obs(100.0), cfg)
        is_mag = lambda x, y: tuple(int(v) for v in out[y, x]) == MAGENTA
        self.assertTrue(is_mag(10 + 10, 70) and is_mag(10 + 120, 70))       # lines on the minimap
        rx = int(round(600 + 20 * cfg.screen_px_per_minimap_px))             # right edge 20 map px -> screen 790
        self.assertTrue(any(is_mag(rx, y) for y in range(150, 700)))
        self.assertTrue(is_mag(20, 544 - 70))           # left edge 90 map px away (off-screen): arrow at the left side

    def test_no_edges_nothing_drawn(self):
        import numpy as np
        from msbot.farm.config import FarmConfig
        from msbot.overlay import draw_observation
        img = np.zeros((768, 1366, 3), np.uint8)
        a = draw_observation(img, self._obs(100.0)); b = draw_observation(img, self._obs(100.0), FarmConfig())
        self.assertTrue((a == b).all())

    def test_panel_shows_edges_saved_state_and_distances(self):
        from dataclasses import replace
        w = self.window(lambda: Loop(S.scene()))
        f = w.farm
        self.assertIn("none set", f.bounds_text())
        f.cfg = replace(f.cfg, left_bound=50.0, right_bound=120.0)
        t = f.bounds_text(100.0)
        self.assertIn("LEFT 50.0 .. RIGHT 120.0", t); self.assertIn("NOT saved", t)
        self.assertIn("+50.0 from LEFT", t); self.assertIn("+20.0 to RIGHT", t); self.assertIn("inside the area", t)
        self.assertIn("OUTSIDE", f.bounds_text(130.0))
        self.assertTrue(f.save()); self.assertIn("(minimap x, saved)", f.bounds_text())


class TestStopButtonReason(_Base):
    def test_stop_button_logs_a_real_reason(self):
        # live 11:40:43: "farm loop stopped: False" - the button's checked flag was passed as the reason
        w = self.window(lambda: Loop(S.scene()))
        w.start(); pump(lambda: w.worker.latest() is not None, 10)
        w.farm.mode.setCurrentIndex(0); w.farm.start_farm()
        w.farm.stop_btn.click()
        self.assertEqual(w.farm.loop.snapshot().stopped_reason, "stopped by user (STOP FARM)")


class TestNewMapSetup(_Base):
    def test_new_profile_copies_the_character_and_shows_the_map_checklist(self):
        import numpy as np
        w = self.window(lambda: Loop(S.scene()))
        self.assertIn("NOT measured", w.farm.setup_text())                         # fresh profile: scale unknown
        self.assertIn("edges NOT set", w.farm.setup_text())
        w.ask_copy = lambda src: True
        with mock.patch("msbot.ui.main_window.QInputDialog.getText", return_value=("ellinia", True)):
            w.new_profile()
        self.assertEqual(w.profile.name, "ellinia")
        self.assertTrue(any(k.startswith("character_") for k in w.profile.templates))
        self.assertEqual(w.profile.monsters, ())
        self.assertIn("NONE - calibrate", w.farm.setup_text())


class TestMapScaleMerge(_Base):
    def test_new_walks_are_combined_with_the_saved_value_not_replacing_it(self):
        from dataclasses import replace
        w = self.window(lambda: Loop(S.scene()))
        w.farm.cfg = replace(w.farm.cfg, screen_px_per_minimap_px=16.0, scale_samples=17)
        eng = mock.Mock(); eng.scale_meter.estimate = (16.92, 5); eng.bar_learner.learned.return_value = {}
        eng.profile.name = w.profile.name
        w.engine = eng
        w.farm.learn_map_values()
        self.assertAlmostEqual(w.farm.cfg.screen_px_per_minimap_px, (16.0 * 17 + 16.92 * 5) / 22, places=2)
        self.assertEqual(w.farm.cfg.scale_samples, 22)
        w.farm.learn_map_values()                                   # same estimate again: not counted twice
        self.assertEqual(w.farm.cfg.scale_samples, 22)
