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
from msbot.client import CLASSIC  # noqa: E402
from msbot.config import ConfigStore, from_client  # noqa: E402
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
        # the fake game window is 1366x768: the Classic client, which reads its OWN calibration (0.1.7 C1) - the
        # synthetic scene's bars, the same as the profile's Cosmic ones
        self.store = ConfigStore(self.d); p = S.profile()
        self.store.save_profile(from_client(p, p, CLASSIC))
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


# 0.1.7 Classic compatibility: a 1366x768 fake game window identifies the Classic client (msbot.client keeps it in a
# process global); later test modules start with the identification found before this one (the combat data and the
# session EXP rules follow the identified client)
_CLIENT = []


def setUpModule():
    from msbot import client
    _CLIENT.append((client.measured(), client.manual()))


def tearDownModule():
    from msbot import client
    client.observe(_CLIENT[-1][0]); client.set_manual(_CLIENT[-1][1])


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
        with mock.patch("msbot.ui.qt_requests.QInputDialog.getText", return_value=("ellinia", True)):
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


class TestForegroundSafety(_Base):
    """V1 foreground safety (user, 2026-12-07), Walk only in the real MainWindow; fake window API, keyboard patched, a
    fake key-release guard - no key is ever sent. F1 the started window is pinned (a window of the same title found
    later gets no key-down); F2 closing it stops the input mode; F3 a changed client size gets no key, and after a focus
    pause no key until a map check on a later frame confirms; F4 frames with the game not in front give the map guard
    no verdict (paused, not stopped), while a visible unconfirmed map still stops after the unchanged 6 s."""
    KEYBOARD = "msbot.ui.farm_panel.Win32Keyboard"

    def ready(self, mode=1):
        from tests.test_foundation import FakeApi as Api
        self.api = Api()
        w = self.window(lambda: WindowSource("MapleStory", api=self.api))
        w.farm.input_authorized = lambda hwnd: True           # the S1 per-check gate passes (the real one: lab only)
        w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(mode); w.farm.watching.setChecked(True)
        return w

    def started(self, w):
        p = mock.patch(self.KEYBOARD); self.kb = p.start(); self.addCleanup(p.stop)
        w.farm.start_farm(); self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5))
        return w.farm.loop.engine

    def frozen(self, w):
        """the map guard's clock under test control (the 2 s cadence never comes due by itself); the farm loop's
        separate UI heartbeat is held fresh (tested on its own in tests/test_safety_isolation)."""
        w.farm.loop.safety_age = lambda: 0.0
        t = [w.farm.clock()]; w.farm.clock = lambda: t[0]
        from types import SimpleNamespace
        w.farm.expected_map = lambda: SimpleNamespace(id="test_map", name="Test map", title="t")
        return t

    def no_key(self, eng):
        n = self.kb.return_value.down.call_count
        self.assertFalse(eng.is_foreground()); self.assertFalse(eng.hold("right", 0.3).sent)
        self.assertEqual(self.kb.return_value.down.call_count, n)

    def test_f1_a_window_of_the_same_title_found_later_gets_no_key_down(self):
        from msbot.farm import input as inp
        from tests.test_input_safety import lab, win
        w = self.ready(); eng = self.started(w)
        self.assertTrue(eng.is_foreground())                                      # the started window: in front
        auth = self.kb.call_args.kwargs["authorize"]                              # the keyboard's per-key-down gate
        for fg, ok in ((101, True), (202, False)):
            with lab(True), win, mock.patch.object(inp, "_foreground_hwnd", return_value=fg), \
                    mock.patch("msbot.capture.window_process_name", return_value=inp.LAB_GAME_EXE):
                self.assertEqual(auth(), ok, fg)                                  # pinned to the started window
        self.api.alive, self.api.windows = {202}, [(202, "MapleStory")]          # closed; another one, same title
        self.assertTrue(pump(lambda: w.worker.source.hwnd == 202, 5))           # the capture found it ...
        self.no_key(eng)                                                          # ... but no key goes to it
        self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 5))    # and the input mode stopped (F2)
        self.assertIn("game window closed", w.farm.loop.snapshot().stopped_reason)

    def test_f1_a_window_changed_during_the_confirmation_refuses_the_start(self):
        """Review m1: the gate checked one window; another one (same title) found while the question was open is
        refused before any keyboard exists, and the guard is sent away."""
        w = self.ready()

        def confirm(*a):
            self.api.alive, self.api.windows = {202}, [(202, "MapleStory")]   # closed; another one, same title
            return pump(lambda: w.worker.source.hwnd == 202, 5)
        w.farm.confirm = mock.Mock(side_effect=confirm)
        with mock.patch(self.KEYBOARD) as kb:
            w.farm.start_farm()
            kb.assert_not_called()
        self.assertTrue(w.farm.confirm.called); self.assertEqual(w.worker.source.hwnd, 202)
        self.assertIn("game window changed", self.warned.call_args[0][0])
        self.assertIsNone(w.farm.loop); self.assertIsNone(w.farm._pin); self.assertIsNone(w.farm.guard)
        self.assertEqual(self.guards[-1].events, ["start", "disarm"])

    def test_f2_closing_the_game_window_stops_the_input_mode(self):
        w = self.ready(); eng = self.started(w)
        self.api.alive, self.api.windows = set(), []
        self.assertTrue(pump(lambda: not w.farm.loop.snapshot().running, 5))
        self.assertTrue(w.farm.loop.snapshot().stopped_reason.startswith("game window closed"))
        self.assertEqual(eng.held, set()); self.assertIsNone(w.farm.guard)    # the normal stop: guard sent away
        self.assertTrue(pump(lambda: "game window closed" in w.farm.labels["Stopped"].text(), 3))

    def test_f2_practice_is_unchanged(self):
        w = self.ready(mode=0); w.farm.start_farm()
        self.assertTrue(pump(lambda: w.farm.loop.snapshot().running, 5)); self.assertIsNone(w.farm._pin)
        w.farm._focus_pause(w.farm.clock()); self.assertFalse(w.farm.focus_check_pending())   # Practice: never
        self.api.alive, self.api.windows = set(), []
        pump(lambda: False, 0.5)
        self.assertTrue(w.farm.loop.snapshot().running)

    def test_f3_a_changed_client_size_gets_no_key(self):
        from msbot import client as game_client
        w = self.ready(); eng = self.started(w)
        self.assertTrue(eng.is_foreground())
        self.api.size = (800, 600)                                               # the same window, another client size
        self.assertTrue(pump(lambda: game_client.measured() == (800, 600), 5))
        self.no_key(eng)
        self.assertTrue(w.farm.loop.snapshot().running)

    def test_f3_after_a_focus_pause_no_key_until_a_fresh_map_check_confirms(self):
        w = self.ready(); eng = self.started(w); t = self.frozen(w)
        status = ["unseen"]; w.farm.map_status = lambda image: (status[0], None)
        self.assertTrue(eng.is_foreground())
        self.api.fg = False                                                      # focus lost: a pause
        self.assertTrue(pump(lambda: w.farm._refocus is not None, 5)); p = w.farm._refocus
        self.assertFalse(eng.is_foreground())
        self.api.fg = True                                                       # focus back: checked at once, on a
        self.assertTrue(pump(lambda: (w.farm._map_frame_t or 0) > p, 5))        # frame taken after the pause
        self.assertIsNotNone(w.farm._map_unseen_since)                           # not confirmed: no key yet
        self.no_key(eng); pump(lambda: False, 0.3); self.no_key(eng)
        self.assertTrue(w.farm.focus_check_pending())                            # the React status reads this
        att = w.farm.labels["Attempted input"]                                   # shown as such, not 'not in front'
        self.assertTrue(pump(lambda: "waiting for the map check after a focus pause" in att.text(), 3), att.text())
        self.assertTrue(w.farm.loop.snapshot().running)
        status[0] = "ok"; t[0] += w.farm.MAP_CHECK_S + 0.5                      # the next check confirms
        self.assertTrue(pump(lambda: w.farm._refocus is None, 5))
        self.assertTrue(eng.is_foreground())                                     # keys resume automatically
        self.assertFalse(w.farm.focus_check_pending())

    def test_f3_the_first_frame_stamped_after_a_pause_does_not_confirm(self):
        """Review m2: WindowSource.grab tests the foreground BEFORE the grab and stamps the frame AFTER it, so the
        first frame stamped after a focus pause can read 'in front' from before the pause. It never confirms; the
        next frame (a greater id) does, and a confirmation clears only the pause it was checked against."""
        import time
        from dataclasses import replace
        w = self.ready(); eng = self.started(w); self.frozen(w)
        w.farm.map_status = lambda image: ("ok", None)
        r0 = w.worker.latest(); cur = [r0]; w.worker.latest = lambda: cur[0]          # the frames under test control
        p = time.monotonic(); w.farm._focus_pause(p)

        def frame(dt, n):
            return replace(r0, obs=replace(r0.obs, t=p + dt, frame_id=r0.obs.frame_id + n, foreground=True))
        self.assertFalse(eng.is_foreground())
        cur[0] = frame(0.01, 1000)                           # stamped after the pause; its foreground test was before
        self.assertIsNone(w.farm.check_map()); self.assertEqual(w.farm._refocus, p)
        self.assertFalse(eng.is_foreground())
        cur[0] = frame(0.02, 1000); self.assertIsNone(w.farm.check_map())              # the same frame again: no
        cur[0] = frame(0.1, 1001)                            # grabbed after that frame was stamped: confirms
        self.assertEqual(w.farm.check_map(), "ok"); self.assertIsNone(w.farm._refocus)
        self.assertTrue(eng.is_foreground())
        w.farm._focus_pause(p + 1.0); w.farm._focus_confirmed(p)                     # an older pause's confirmation
        self.assertEqual(w.farm._refocus, p + 1.0)                                    # leaves a newer pause waiting

    def test_f4_a_covered_game_pauses_the_map_guard_and_a_visible_unconfirmed_map_still_stops(self):
        w = self.ready(); self.started(w); t = self.frozen(w)
        w.farm.map_status = lambda image: ("unseen", None)
        self.api.fg = False
        self.assertTrue(pump(lambda: w.worker.latest().obs.foreground is False, 5))
        for _ in range(5):                                                       # 10 s covered: no verdict
            t[0] += 2.0; self.assertIsNone(w.farm.check_map())
        self.assertTrue(w.farm.loop.snapshot().running); self.assertIsNone(w.farm._map_unseen_since)
        self.api.fg = True                                                       # in front: unseen counts from here
        self.assertTrue(pump(lambda: w.farm._map_unseen_since is not None, 5))
        t[0] += 3.0; w.farm.check_map(); self.assertTrue(w.farm.loop.snapshot().running)
        t[0] += 3.5; w.farm.check_map()                                          # > 6 s unseen in front: unchanged stop
        s = w.farm.loop.snapshot()
        self.assertFalse(s.running); self.assertIn("MAP NOT CONFIRMED", s.stopped_reason)


class TestCharacterKeys(_Base):
    """Keyboard Mapping C-5 (spec 4.2 K-4, MINOR-A, NIT-4; re-check item 1): an unreadable character keys file refuses
    the Start in EVERY mode (the development Walk, Walk + attack and Practice included) before any guard, question or
    keyboard, with the user text only; the window save falls back to this window's values, so an edge save never fails
    on it. A readable file's role keys are what the window save writes (W-6). A fake guard only; no key is ever sent."""

    def keys(self, raw):
        from msbot import character_keys as CK
        p = CK.keys_path(self.d); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(raw)
        return CK

    def ready(self):
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
        w.farm.input_authorized = lambda hwnd: True
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.watching.setChecked(True)
        return w

    def test_an_unreadable_file_refuses_every_start_and_the_window_save_falls_back(self):
        from msbot.settings_model import MODES
        w = self.ready()
        for raw in (b'{"schema": 1, "rev": 0}', bytes([255, 254]), b'{"schema": 1, "rev": 1, "attack_key": "left"}'):
            CK = self.keys(raw)
            for mode in MODES:
                w.farm.mode.setCurrentIndex(w.farm.mode.findData(mode)); self.assertEqual(w.settings_model.mode, mode)
                with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb, self.assertLogs("msbot.ui", "ERROR"):
                    w.farm.start_farm()
                kb.assert_not_called(); w.farm.confirm.assert_not_called()
                self.assertEqual(self.warned.call_args[0][0], CK.USER_TEXT, (raw, mode))
                self.assertIsNone(w.farm.loop); self.assertEqual(self.guards, [])
            with self.assertLogs("msbot.ui", "WARNING"):
                self.assertTrue(w.farm.save())                          # an edge save never fails on the keys file
            self.assertEqual(w.farm.cfg.key_attack, w.settings_model.attack_key)

    def test_the_window_save_writes_the_role_keys(self):
        from msbot.farm.config import load_farm
        self.keys(b'{"schema": 1, "rev": 3, "attack_key": "z", "hp_potion_key": "x", "hp_potion_pct": 55}')
        w = self.ready()
        self.assertTrue(w.farm.save())
        saved = load_farm(self.store.profiles_dir / "test")
        self.assertEqual((saved.key_attack, saved.hp_potion_key, saved.hp_potion_pct), ("z", "x", 55.0))
        self.assertEqual(w.settings_model.attack_key, "ctrl")           # the combo is not changed


class TestCosmicPackWithoutTitle(unittest.TestCase):
    """The map guard (FarmPanel.map_status): a map pack without a title for the identified client is never confirmed
    ('unseen') in the lab AND for an identified Cosmic client (msbot.client); Classic / not identified: unchanged."""

    def test_a_pack_without_a_title_reads_unseen_for_cosmic(self):
        from types import SimpleNamespace as NS
        from msbot import client
        from msbot.ui.farm_panel import FarmPanel
        self.addCleanup(lambda: (client.set_manual(client.AUTO), client.observe(None)))
        me = NS(expected_map=lambda: NS(id="some_map", title=None),
                _sp_guarded=lambda: False)                  # F-13 completion: not the Smart Patrol input mode

        cases = ((client.COSMIC, None, "unseen"), (client.AUTO, (800, 600), "unseen"),     # Cosmic: manual / measured
                 (client.CLASSIC, (800, 600), "off"), (client.AUTO, (1366, 768), "off"),   # Classic: unchanged
                 (client.AUTO, None, "off"))                                               # not identified: unchanged
        with mock.patch("msbot.release.lab_mode", return_value=False):
            for manual, size, want in cases:
                client.set_manual(manual); client.observe(size)
                self.assertEqual(FarmPanel.map_status(me, None), (want, None), (manual, size))
        with mock.patch("msbot.release.lab_mode", return_value=True):                    # the lab: as before
            client.set_manual(client.AUTO); client.observe(None)
            self.assertEqual(FarmPanel.map_status(me, None), ("unseen", None))


class TestCosmicPracticeWithoutTitle(_Base):
    """Review M2 (2026-12-07): outside the lab, an identified Cosmic client with a title-less pack ('unseen') gets the
    lab's read-only rule: Practice warns and starts (and keeps running past the 6 s unseen stop); Movement / attacks
    are still refused at the start. Review MINOR 2: the customer note has no "LAB" (the lab keeps its text), and it
    is shown - beep and log - once per session, not on every 2 s map check."""

    def setUp(self):
        super().setUp()
        from msbot import client
        self.addCleanup(lambda: (client.set_manual(client.AUTO), client.observe(None)))
        p = mock.patch("msbot.release.lab_mode", return_value=False); p.start(); self.addCleanup(p.stop)

    def panel(self, mode):
        from types import SimpleNamespace
        from msbot import client
        w = self.window(lambda: Loop(S.scene()))
        client.set_manual(client.COSMIC)                  # identified Cosmic (after the window loaded the saved choice)
        w.farm.expected_map = lambda: SimpleNamespace(id="test_map", name="Test map", title=None)
        w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        w.start()
        self.assertTrue(pump(lambda: w.worker.latest() is not None and w.worker.latest().image is not None, 10))
        w.farm.mode.setCurrentIndex(mode)
        return w

    def test_practice_warns_and_starts(self):
        from msbot.ui import farm_panel as FP
        w = self.panel(0)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb, mock.patch.object(FP.QApplication, "beep") as beep:
            w.farm.start_farm()
            kb.assert_not_called()
            self.warned.assert_not_called()                                       # not refused
            self.assertEqual(w.farm._note, w.farm.COSMIC_NOTE)                    # the warning, customer text
            self.assertNotIn("LAB", w.farm.COSMIC_NOTE)
            self.assertTrue(w.farm.loop.snapshot().running); self.assertIsNone(w.farm.loop.engine)
            w.farm.refresh()
            self.assertEqual(w.farm.labels["Stopped"].text(), w.farm.COSMIC_NOTE); self.assertEqual(beep.call_count, 1)
            t = [w.farm.clock()]; w.farm.clock = lambda: t[0]
            for _ in range(4):                                                    # 10 s > MAP_UNSEEN_STOP_S
                t[0] += 2.5; self.assertEqual(w.farm.check_map(), "unseen"); w.farm.refresh()
            self.assertEqual(beep.call_count, 1)                                  # once per session, not every 2 s
            self.assertTrue(w.farm.loop.snapshot().running)
            w.farm.alarm.assert_not_called(); w.farm.push.assert_not_called()
            w.farm.stop_farm(); w.farm.clock = FP.time.monotonic
            w.farm.start_farm(); self.assertEqual(w.farm._note, w.farm.COSMIC_NOTE)    # a new session: once again

    def test_the_lab_keeps_its_note(self):
        with mock.patch("msbot.release.lab_mode", return_value=True):
            w = self.panel(0)
            with mock.patch("msbot.ui.farm_panel.Win32Keyboard"):
                w.farm.start_farm()
            self.assertEqual(w.farm._note, w.farm.LAB_NOTE); self.assertTrue(w.farm.loop.snapshot().running)

    def test_an_input_mode_is_still_refused(self):
        w = self.panel(1)
        with mock.patch("msbot.ui.farm_panel.Win32Keyboard") as kb:
            w.farm.start_farm()
            kb.assert_not_called()
        self.assertIn("cannot confirm the map", self.warned.call_args[0][0])
        self.assertIsNone(w.farm.loop); self.assertEqual(self.guards, [])
