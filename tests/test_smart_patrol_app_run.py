"""F-13 slice 1 (2026-12-07): the application's internal no-key Smart Patrol run (msbot/smart_patrol/app_run.py,
mode "smart_patrol_dry", development / lab only). Plan: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md
(A3, A4). OFFLINE: the closed-loop mock (tests/smart_patrol_sim.py), offscreen Qt with synthetic frames, every real key
path patched to raise - no key can be sent."""
import ast
import os
import sys
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as SIM  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm import input as INP  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.smart_patrol.assembly import RecordingKeyboard  # noqa: E402
from msbot.ui.shell import status_view as SV  # noqa: E402
from tests.test_smart_patrol_stage2 import Clock, FastEStop  # noqa: E402

MAP = "104030001"                  # Mushroom Garden: catalog geometry, the mock's standard map
FSOE = "100040000"                 # The Forest South of Ellinia


def closed_loop(mid, seed, seconds, game=None):
    """mock game -> SmartPatrolRun.decide (the app path: assembly + production profile + no-key limits) -> the run's
    InputEngine on its RecordingKeyboard -> keys -> mock game (the action mapping of test_smart_patrol_stage2.run_keys)."""
    g = game or SIM.SimGame(mid, seed)
    es, clk = FastEStop(), Clock()
    run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), mid, es, clock=clk)
    run.prepare("smart_patrol_dry")
    kb, downs = run.engine.kb, []
    down = kb.down
    kb.down = lambda key: (downs.append(key), down(key))[1]
    ex = run.session.ex.cfg
    recs = []
    for _ in range(int(seconds / SIM.TICK)):
        clk.t = g.t
        o, off, _mv = g.observe()
        rec = run.decide(o, image=g.screen(), offset=off)
        if rec is None:
            break
        rec.update(game_platform=g.s.platform, game_rope=g.s.rope)
        recs.append(rec)
        run.engine.check_leases()                                      # the watchdog pass
        pulsed, held = set(downs), run.engine.held
        downs.clear()
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if ex.key_jump in pulsed else [])
        act = ("+".join(toks) if len(toks) > 1 and toks != ["up", "jump"] else
               "jump_up" if toks == ["up", "jump"] else
               next((a for a in ("left", "right", "up", "down") if a in held), None)
               or next((("tap_" + k) for k in ("left", "right") if k in pulsed), None)
               or ("attack" if ex.key_attack in pulsed else None))
        g.apply(act)
    return g, run, recs


class TestClosedLoop(unittest.TestCase):
    """A4: the app path patrols the mock with verified level changes and never an unverified one."""

    def test_verified_level_changes_and_no_unverified_one(self):
        # The Forest South of Ellinia from a random start (seed 1), and Mushroom Garden from its upper platform: the
        # product profile has no jump-grab, so on the Mushroom Garden ground no leg exists (the mock stays there).
        for args, kw in (((FSOE, 1, 240), {}), ((MAP, 1, 150), {"game": SIM.SimGame(MAP, 1, start=(1, 60.0))})):
            with self.subTest(map=args[0]):
                self.check(*closed_loop(*args, **kw))

    def check(self, g, run, recs):
        snap = run.snapshot()
        accepted = [r for r in recs if r["level_change"]]
        self.assertGreaterEqual(snap.verified, 1, snap)
        self.assertEqual(snap.unverified, 0, [r for r in accepted if not r["verified"]])
        self.assertEqual(len(accepted), snap.verified + snap.unverified)
        for r in accepted:                                             # the mock's truth: it really arrived there
            self.assertEqual(r["game_platform"], r["level_change"][1], r)
        self.assertTrue(snap.running, snap.stopped_reason)              # no stop (the open-loop watchdogs are off)
        self.assertEqual(snap.mode, "smart_patrol_dry"); self.assertEqual(snap.navigation, "smart_patrol")
        self.assertIsInstance(run.engine.kb, RecordingKeyboard); self.assertLessEqual(len(run.engine.kb.events), AR.EVENTS_MAX)
        run.stop("test end")
        self.assertFalse(run.snapshot().running); self.assertEqual(run.engine.held, set())


class TestNoKeyPath(unittest.TestCase):
    """A3: the module can never reach a real key path."""

    FORBIDDEN = {"Win32Keyboard", "ReleaseGuard", "release_guard", "start_hotkey", "InputOwner", "SendInput",
                 "keybd_event", "ctypes", "win32api", "pydirectinput", "pyautogui"}

    def test_static_imports_and_names(self):
        src = Path(AR.__file__).read_text(encoding="utf-8")
        names = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Name):
                names.add(node.id)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
            elif isinstance(node, ast.Import):
                names.update(p for a in node.names for p in a.name.split("."))
            elif isinstance(node, ast.ImportFrom):
                names.update((node.module or "").split(".")); names.update(a.name for a in node.names)
        self.assertEqual(names & self.FORBIDDEN, set())
        self.assertIn("RecordingKeyboard", names)

    def test_only_the_no_key_mode_exists_here(self):
        for mode in ("smart_patrol", "dry_run", "movement_only", "attack"):
            run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), MAP, FastEStop())
            with self.assertRaises(ValueError):
                run.start(mode)
            self.assertIsNone(run.session); self.assertIsNone(run.engine); self.assertIsNone(run._thread)


class TestRunGuards(unittest.TestCase):
    """The session's own guards stay in the no-key run (D3): focus pause, emergency stop; stop is idempotent."""

    def setUp(self):
        self.g = SIM.SimGame(MAP, 1)
        self.es, self.clk = FastEStop(), Clock()
        self.run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), MAP, self.es, clock=self.clk)
        self.run.prepare("smart_patrol_dry")
        self.addCleanup(self.run.stop, "test end")

    def tick(self, **over):
        self.clk.t = self.g.t
        o, off, _ = self.g.observe()
        rec = self.run.decide(replace(o, **over), image=self.g.screen(), offset=off)
        self.g.apply(None)
        return rec

    def test_a_background_frame_pauses_and_shows_the_focus_text(self):
        for _ in range(5):
            self.tick()
        rec = self.tick(foreground=False)
        self.assertEqual(rec["sent"], "game window not in front: paused, keys released"); self.assertEqual(rec["held"], [])
        snap = self.run.snapshot()
        self.assertTrue(snap.running); self.assertEqual(snap.state, "PAUSED")
        o, _, _ = self.g.observe()
        fg = replace(o, foreground=True)
        for obs in (fg, replace(fg, foreground=False)):                 # by the run's reason, and by the frame itself
            v = SV.build(True, obs, snap, None, ("off", None, None), patrol=(MAP, None))
            self.assertEqual(v.headline, SV.FOCUS_PAUSED, obs.foreground)
        rec = self.tick()                                              # in front again: the run goes on by itself
        self.assertNotEqual(rec["sent"], "game window not in front: paused, keys released")
        self.assertTrue(self.run.snapshot().running)

    def test_the_emergency_stop_ends_the_run_with_every_key_released(self):
        self.tick()
        self.es.trigger("React UI button")
        rec = self.tick()
        self.assertIn("emergency stop: React UI button", rec["sent"])
        snap = self.run.snapshot()
        self.assertFalse(snap.running); self.assertEqual(snap.stopped_reason, "emergency stop: React UI button")
        self.assertEqual(self.run.engine.held, set()); self.assertIsNone(self.tick())   # ended: no more decisions

    def test_stop_is_idempotent_and_keeps_the_first_reason(self):
        self.tick()
        self.run.stop("stopped by user (STOP FARM)"); self.run.stop("capture stopped")
        snap = self.run.snapshot()
        self.assertFalse(snap.running); self.assertEqual(snap.stopped_reason, "stopped by user (STOP FARM)")
        self.assertEqual(self.run.session.stopped, "stopped by user (STOP FARM)")


class TestRunThread(unittest.TestCase):
    """The decision thread: new frames only (at most every TICK_S); a repeated frame only once older than stale_s."""

    def test_new_frames_are_decided_and_a_repeated_stale_frame_still_reaches_the_session(self):
        import time
        g = SIM.SimGame(MAP, 1)
        o, off, _ = g.observe()
        box = {"r": SimpleNamespace(obs=replace(o, t=time.monotonic(), frame_id=1), image=g.screen())}
        es = INP.EmergencyStop()
        run = AR.SmartPatrolRun(lambda: box["r"], GC.Catalog(GC.ROOT), MAP, es)
        seen = []
        with mock.patch("msbot.smart_patrol.assembly.register", lambda obs, image, reg, cfg=None, timed=None:
                        (seen.append(obs.frame_id), (obs, off))[1]):
            run.start("smart_patrol_dry")
            self.addCleanup(run.stop, "test end")
            end = time.monotonic() + 3.0
            while time.monotonic() < end and "stale" not in run.snapshot().reason:
                time.sleep(0.05)
            self.assertIn("stale observation", run.snapshot().reason)     # the same old frame: the stale pause
            self.assertEqual(seen[0], 1); self.assertGreater(len(seen), 1)  # re-ticked, so the stall timer runs
            n = len(seen)
            box["r"] = SimpleNamespace(obs=replace(o, t=time.monotonic(), frame_id=2), image=g.screen())
            end = time.monotonic() + 2.0
            while time.monotonic() < end and 2 not in seen:
                time.sleep(0.02)
            self.assertIn(2, seen[n:])
        run.stop("test end")
        self.assertFalse(any(t.name == "smart-patrol-app" and t.is_alive() for t in threading.enumerate()))
        self.assertEqual(run.engine.held, set()); self.assertFalse(run.snapshot().running)


try:                                              # the application path (offscreen Qt)
    from msbot.ui.shell.facade import AppFacade
    from tests import synthetic as SY
    from tests.test_farm_ui import _Base
    from tests.test_ui import Loop, pump
    HAVE_QT = True
except ImportError:                               # pragma: no cover
    HAVE_QT, _Base = False, unittest.TestCase


def _register_confirmed(obs, image, reg, cfg=None, timed=None):
    return obs, (0, 0, 0.99)                      # the synthetic frames carry no catalog minimap: a confirmed offset


@unittest.skipUnless(HAVE_QT, "Qt not available")
class TestAppPath(_Base):
    """A3 through the farm panel: Start builds ONLY the no-key run, with every real key path patched to raise; Stop,
    the React emergency stop, the capture stop, the window close, the account stop and the Lie Detector end it."""

    def setUp(self):
        super().setUp()
        boom = AssertionError("a real key path was reached")
        for target in ("msbot.ui.farm_panel.Win32Keyboard", "msbot.farm.input.Win32Keyboard",
                       "msbot.ui.farm_panel.ReleaseGuard", "msbot.farm.release_guard.ReleaseGuard"):
            p = mock.patch(target, side_effect=boom); p.start(); self.addCleanup(p.stop)
        for cls, name in ((INP.EmergencyStop, "start_hotkey"), (INP.InputOwner, "acquire")):
            p = mock.patch.object(cls, name, side_effect=boom); p.start(); self.addCleanup(p.stop)
        p = mock.patch("msbot.smart_patrol.assembly.register", _register_confirmed); p.start(); self.addCleanup(p.stop)

    def started(self):
        w = self.window(lambda: Loop(SY.scene(char=(640, 400, "left"))))
        w.map_id = MAP
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("smart_patrol_dry"))
        self.assertEqual(w.settings_model.mode, "smart_patrol_dry")
        w.farm.start_farm()
        run = w.farm.loop
        self.assertIsInstance(run, AR.SmartPatrolRun); self.warned.assert_not_called()
        self.assertTrue(run.snapshot().running); self.assertEqual(self.guards, [])
        self.assertIsInstance(run.engine.kb, RecordingKeyboard); self.assertIsNone(w.farm.estop._poller)
        self.assertTrue(pump(lambda: run.snapshot().state != "-", 10), run.snapshot())    # it decides
        self.assertIn("no-key run", SV.build(True, w.worker.latest().obs, run.snapshot(), None, ("off", None, None)).detail)
        return w, run

    def ended(self, run, reason):
        self.assertTrue(pump(lambda: not run.snapshot().running, 5), run.snapshot())
        self.assertIn(reason, run.snapshot().stopped_reason)
        self.assertTrue(run._thread is None or not run._thread.is_alive()); self.assertEqual(run.engine.held, set())
        self.assertFalse(any(t.name == "smart-patrol-app" and t.is_alive() for t in threading.enumerate()))
        self.assertEqual(self.guards, [])

    def test_stop(self):
        w, run = self.started()
        w.farm.stop_farm("stopped by user (STOP FARM)"); self.ended(run, "stopped by user (STOP FARM)")
        w.stop()

    def test_react_emergency_stop(self):
        w, run = self.started()
        w.farm.estop.trigger("React UI button")                      # = the bridge's estop.trigger command
        self.ended(run, "emergency stop: React UI button")
        w.stop()

    def test_capture_stop(self):
        w, run = self.started()
        w.stop(); self.ended(run, "capture stopped")

    def test_window_close(self):
        w, run = self.started()
        w.close(); self.ended(run, "capture stopped")

    def test_account_stop(self):
        w, run = self.started()
        AppFacade(w, later=lambda ms, fn: None).stop("signed out (account)")
        self.ended(run, "signed out (account)")
        w.stop()

    def test_lie_detector(self):
        w, run = self.started()
        w.farm.alarm = mock.Mock(); w.farm.push = mock.Mock()
        with mock.patch("msbot.ui.farm_panel.find_lie_detector", return_value=(0.99, (10, 10))):
            self.ended(run, "LIE DETECTOR")
        w.farm.alarm.assert_called_once()
        w.stop()


if __name__ == "__main__":
    unittest.main()
