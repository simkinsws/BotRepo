"""F-13 slice 1 (2026-12-07): the ONE Smart Patrol session assembly (msbot/smart_patrol/assembly.py), shared by the lab
session tool and the application's no-key run. Offline: no game, no input; the recording keyboard only records."""
import os
import shutil
import tempfile
import unittest
from collections import deque
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.farm.input import EmergencyStop, InputEngine
from msbot.smart_patrol import assembly, controller as CTL, executor as EX, profile as PROFILE
from msbot.smart_patrol.localize import RegistrationOffset

MAP = "104030001"                  # Mushroom Garden (catalog geometry)


class TestRecordingKeyboard(unittest.TestCase):
    def test_records_three_tuples_and_never_sends(self):
        kb = assembly.RecordingKeyboard()
        kb.down("left"); kb.up("left")
        self.assertIsInstance(kb.events, list)                      # the lab tool's summary counts every event
        self.assertEqual([(e, k) for e, k, _ in kb.events], [("down", "left"), ("up", "left")])
        self.assertFalse(hasattr(kb, "release_owner"))              # no input owner, nothing to release

    def test_a_bounded_keyboard_keeps_only_the_newest_events(self):
        kb = assembly.RecordingKeyboard(maxlen=3)
        for i in range(10):
            kb.down(f"k{i}")
        self.assertIsInstance(kb.events, deque); self.assertEqual([k for _, k, _ in kb.events], ["k7", "k8", "k9"])

    def test_the_lab_tool_keeps_its_module_level_keyboard(self):
        import tools.smart_patrol_session as T
        self.assertIs(T.RecordingKeyboard, assembly.RecordingKeyboard)      # re-exported (plan correction 4)


class TestRegistration(unittest.TestCase):
    def test_a_catalog_map_and_an_unknown_one(self):
        cat = GC.Catalog(GC.ROOT)
        e, reg = assembly.registration(cat, MAP)
        self.assertEqual(e, cat.maps[MAP]); self.assertIsInstance(reg, RegistrationOffset)
        with self.assertRaises(assembly.NoGeometry) as cm:
            assembly.registration(cat, "999999999")
        self.assertIsInstance(cm.exception, LookupError)
        self.assertEqual(str(cm.exception), "map 999999999 has no catalog geometry")   # the tool's message, unchanged

    def test_the_tool_answers_only_missing_geometry_with_its_one_line(self):
        """Review minor 4: exactly as before the move - a map without geometry prints one line and exits 2; an error
        while reading a listed map's files (a KeyError / IndexError of a malformed file) is NOT caught."""
        import io
        from contextlib import redirect_stdout
        import tools.smart_patrol_session as T
        with mock.patch.dict(os.environ):                       # the tool sets its lab defaults: restored after
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(T.main(["--map", "999999999"]), 2)
            self.assertEqual(out.getvalue().strip(), "map 999999999 has no catalog geometry")
            for err in (KeyError("floors"), IndexError("list index out of range")):
                with mock.patch("msbot.smart_patrol.localize.RegistrationOffset", side_effect=err), \
                     self.assertRaises(type(err)):
                    T.main(["--map", MAP])

    def test_one_frame_without_a_minimap_is_unchanged(self):
        obs = SimpleNamespace(minimap=None)
        reg = mock.Mock()
        self.assertEqual(assembly.register(obs, np.zeros((4, 4, 3), np.uint8), reg), (obs, None))
        reg.assert_not_called()

    def test_one_frame_registers_its_minimap_crop_and_the_reference_marker(self):
        img = np.arange(40 * 50 * 3, dtype=np.uint8).reshape(40, 50, 3)
        obs = SimpleNamespace(minimap=SimpleNamespace(rect=(5, 6, 25, 30)))
        crops, timed = [], []
        reg = lambda crop: (crops.append(crop), (1, 2, 0.9))[1]                     # noqa: E731
        out = object()
        with mock.patch("msbot.smart_patrol.localize.reference_marker", return_value=out) as rm:
            got = assembly.register(obs, img, reg, "cfg", lambda name, fn: (timed.append(name), fn())[1])
        self.assertEqual(got, (out, (1, 2, 0.9)))
        np.testing.assert_array_equal(crops[0], img[6:30, 5:25])
        rm.assert_called_once_with(obs, img, reg, (1, 2, 0.9), "cfg")
        self.assertEqual(timed, ["map: registration", "map: reference marker"])    # the tool's profile labels


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.cat = GC.Catalog(GC.ROOT)
        self.es = EmergencyStop()
        self.eng = InputEngine(assembly.RecordingKeyboard(), lambda: True, self.es)

    def test_the_session_on_the_callers_engine_and_controller_class(self):
        sp, ex, lim = PROFILE.product(combat=False)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        clock = lambda: 5.0                                                       # noqa: E731
        notify = [].append
        ses, ctl, fc, info = assembly.build(self.cat, MAP, FarmConfig(), self.eng, self.es, d, sp, ex, lim,
                                            notify=notify, clock=clock)
        self.addCleanup(ses.stop)
        self.assertIsInstance(ses, EX.SmartPatrolSession); self.assertIsInstance(ctl, CTL.Controller)
        self.assertIs(ses.ctl, ctl); self.assertIs(ses.engine, self.eng); self.assertIs(ses.estop, self.es)
        self.assertIs(ses.clock, clock); self.assertIs(ses.notify, notify); self.assertIs(ses.lim, lim)
        self.assertEqual(fc.screen_px_per_minimap_px, self.cat.scale(MAP)); self.assertIn("notes", info)
        self.assertTrue((d / "session.jsonl").exists())

    def test_patched_collaborators_are_reached_at_call_time(self):
        """The tool's tests patch controller.Controller / executor.SmartPatrolSession: resolved when build() runs."""
        sp, ex, lim = PROFILE.product(combat=False)
        with mock.patch("msbot.smart_patrol.controller.Controller") as C, \
             mock.patch("msbot.smart_patrol.executor.SmartPatrolSession") as S:
            ses, ctl, _, _ = assembly.build(self.cat, MAP, FarmConfig(), self.eng, self.es, None, sp, ex, lim)
        self.assertIs(ctl, C.return_value); self.assertIs(ses, S.return_value)
        self.assertEqual(S.call_args[0][3], None)                                 # no log folder: no session log

    def test_no_key_limits_turn_off_only_the_open_loop_watchdogs(self):
        lim = EX.SessionLimits()
        nk = assembly.no_key_limits(lim)
        changed = {f.name for f in fields(lim) if getattr(lim, f.name) != getattr(nk, f.name)}
        self.assertEqual(changed, {"max_seconds", "max_climb_attempts", "no_move_s", "no_progress_s"})
        self.assertIsNone(nk.max_climb_attempts)
        for name in ("lost_stop_s", "min_hp_pct", "hp_unreadable_s", "stale_s", "perception_stall_s"):
            self.assertEqual(getattr(nk, name), getattr(lim, name), name)       # every other guard unchanged


if __name__ == "__main__":
    unittest.main()
