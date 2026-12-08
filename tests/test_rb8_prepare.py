"""0.1.3-perf1 S1 (user decision D-4, 2026-12-08): the Smart Patrol run's R-B8 prepared off the UI thread
(msbot.ui.rb8_prepare.Preparation; FarmPanel.prepare_rb8 / _run_rb8 / the Start's wait).

OFFLINE ONLY: the fakes of tests/test_f13_app_wiring (fake window API, recording keyboard mock, fake guard, fake lab
verification) and a fake R-B8 factory whose load() is idempotent like Diagnostics.load and records the thread that
really loaded. Nothing can reach the OS; no real catalog is loaded.

Covered: the preparation unit (handed over once, still preparing, mismatch, failure, native fault, one at a time); at
the panel: a prepared instance is used with no factory call or load on the UI thread and the chain unchanged; a Start
while preparing waits without blocking (nothing checked or built), F12 is watched, then the whole chain runs; failed
and mismatching preparations fall back to the inline load; Stop and F12 end the wait; a native fault while preparing
latches and refuses; a fault latched after the preparation is never ignored; a fresh instance after a run ends; the
production switch; readiness reads the prepared catalog."""
import threading
import time
import unittest
from unittest import mock

from msbot.perception.native_match import NativeFault
from msbot.smart_patrol import app_config as AC
from msbot.smart_patrol import app_run as AR
from msbot.ui import farm_panel as FP
from msbot.ui.rb8_prepare import Preparation
from tests.test_f13_app_wiring import FSOE, Rb8, _Panel
from tests.test_ui import pump

DIRS = ("C:/catalog", "C:/cache")


def wait_idle(prep, timeout=5.0):
    end = time.monotonic() + timeout
    while prep.busy() and time.monotonic() < end:
        time.sleep(0.005)
    return not prep.busy()


class PRb8(Rb8):
    """Rb8 whose load() is idempotent like Diagnostics.load: the first call loads (its thread recorded in `loads`);
    later calls return the same result without loading. gate: the load waits for it (a preparation still running)."""

    def __init__(self, calls, native, gate=None, load_ok=True, fatal=None, raises=None):
        super().__init__(calls, native, load_ok)
        self.gate, self.fatal_on_load, self.raises = gate, fatal, raises
        self.loads, self.result, self.done = [], None, False

    def load(self):
        if not self.done:
            self.done = True
            self.loads.append(threading.current_thread().name)
            if self.gate is not None:
                self.gate.wait(10)
            if self.raises is not None:
                raise self.raises
            if self.fatal_on_load:
                self.fatal = self.fatal_on_load
                return None
            self.result = object() if self.load_ok else None
        return self.result


class TestPreparation(unittest.TestCase):
    def setUp(self):
        self.made, self.faults = [], []
        self.prep = Preparation(on_fault=self.faults.append)

    def factory(self, **kw):
        def make(native):
            self.made.append((native, threading.current_thread().name))
            d = PRb8([], native, **kw)
            self.made.append(d)
            return d
        return make

    def test_a_prepared_instance_is_handed_over_once_off_the_calling_thread(self):
        self.prep.ensure(self.factory(), DIRS, True)
        self.assertTrue(wait_idle(self.prep))
        d = self.prep.ready(DIRS, True)
        self.assertIsNotNone(d)
        self.assertEqual(d.loads, ["rb8-prepare"])                        # loaded in the preparation thread
        self.assertEqual(self.made[0], (True, "rb8-prepare"))
        self.assertIs(self.prep.take(DIRS, True), d)
        self.assertIsNone(self.prep.take(DIRS, True))                      # once: the run owns it now
        self.assertEqual(self.faults, [])

    def test_still_preparing_is_not_handed_over_and_never_doubled(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        f = self.factory(gate=gate)
        self.prep.ensure(f, DIRS, True)
        self.assertTrue(self.prep.busy())
        self.prep.ensure(f, DIRS, True); self.prep.ensure(f, DIRS, False)  # one preparation at a time
        self.assertIsNone(self.prep.take(DIRS, True))                      # still preparing: the caller loads inline
        gate.set(); self.assertTrue(wait_idle(self.prep))
        self.assertEqual(len([m for m in self.made if isinstance(m, tuple)]), 1)
        self.assertIsNotNone(self.prep.take(DIRS, True))                   # (the take while busy did not drop it)

    def test_another_setting_is_never_handed_over_and_is_dropped(self):
        self.prep.ensure(self.factory(), DIRS, True); wait_idle(self.prep)
        self.assertIsNone(self.prep.take(DIRS, False))                     # native changed
        self.assertIsNone(self.prep.take(DIRS, True))                      # dropped
        self.prep.ensure(self.factory(), DIRS, True); wait_idle(self.prep)
        self.assertIsNone(self.prep.take(("C:/other", DIRS[1]), True))     # another catalog folder
        self.prep.ensure(self.factory(), DIRS, True); wait_idle(self.prep)
        self.prep.ensure(self.factory(), DIRS, False); wait_idle(self.prep)  # ensure: the old setting is replaced
        self.assertIsNone(self.prep.ready(DIRS, True))
        self.assertIsNotNone(self.prep.take(DIRS, False))

    def test_failures_are_not_handed_over_and_are_not_faults(self):
        for kw in ({"load_ok": False}, {"raises": OSError("catalog folder missing")}):
            with self.subTest(kw):
                self.prep.ensure(self.factory(**kw), DIRS, True); self.assertTrue(wait_idle(self.prep))
                self.assertIsNone(self.prep.take(DIRS, True))
                self.assertTrue(self.prep.failed)
        prep = Preparation(on_fault=self.faults.append)

        def refused(native):
            raise RuntimeError("refused")                                  # e.g. the factory after a native fault
        prep.ensure(refused, DIRS, True); self.assertTrue(wait_idle(prep))
        self.assertIsNone(prep.take(DIRS, True)); self.assertIn("refused", prep.failed)
        self.assertEqual(self.faults, [])

    def test_a_native_fault_while_preparing_is_reported_and_never_handed_over(self):
        self.prep.ensure(self.factory(fatal="native self-test failed: access violation"), DIRS, True)
        self.assertTrue(wait_idle(self.prep))
        self.assertIsNone(self.prep.take(DIRS, True))
        self.prep.ensure(self.factory(raises=NativeFault("fault inside native code")), DIRS, True)
        self.assertTrue(wait_idle(self.prep))
        self.assertIsNone(self.prep.take(DIRS, True))
        self.assertEqual(self.faults, ["native self-test failed: access violation", "fault inside native code"])


class _Prep(_Panel):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(FP, "_rb8_prep", None); p.start(); self.addCleanup(p.stop)   # per test only
        self.gate = threading.Event(); self.addCleanup(self.gate.set)
        self.made = []                                 # (native, thread) of every factory call

    def prepared(self, gate=None, **kw):
        """make() with a preparation (the panel's own latch) and the recording factory; prepare_rb8 started."""
        w = self.make(); f = w.farm
        f.rb8_prep = Preparation(on_fault=FP.latch_native_fault)
        f.rb8_factory = self.factory(gate=gate, **kw)
        f.prepare_rb8()
        return w, f

    def factory(self, **kw):
        def make(native):
            self.made.append((native, threading.current_thread().name))
            d = PRb8(self.calls, native, **kw)
            self.rb8s.append(d)
            return d
        return make

    def chain(self):
        """The start chain's steps, recorded as in test_f13_app_wiring.test_b3_the_call_order."""
        f = self.w.farm
        resolve0, room0, map0 = AC.resolve, AR.evidence_room, f.smart_patrol_map
        f.smart_patrol_map = lambda: (self.calls.append("map"), map0())[1]
        for p in (mock.patch.object(AC, "resolve", lambda *a, **k: (self.calls.append("resolve"), resolve0(*a, **k))[1]),
                  mock.patch.object(AR, "evidence_room", lambda root: (self.calls.append("evidence_room"),
                                                                       room0(root))[1])):
            p.start(); self.addCleanup(p.stop)

    WANT = ["lab.verify", "S1", "map", "resolve", "resolve", "evidence_room", "guard.start", "confirm", "map",
            "lab.begin", "S1", "keyboard", "F12.start", f"rb8.map_profile {FSOE}", "run.new", "run.start",
            "down right"]                              # = test_b3_the_call_order without the inline "rb8 native=True"


class TestPanelPreparation(_Prep):
    def test_a_prepared_instance_is_used_with_no_load_on_the_ui_thread(self):
        w, f = self.prepared()
        self.assertTrue(wait_idle(f.rb8_prep))
        self.chain(); self.calls.clear()
        run = self.started()
        self.assertEqual(self.calls, self.WANT)                         # every gate, unchanged and in the same order
        self.assertEqual(self.made, [(True, "rb8-prepare")])            # no factory call on the UI thread
        self.assertIs(run.rb8, self.rb8s[0]); self.assertEqual(self.rb8s[0].loads, ["rb8-prepare"])
        self.assertIs(f._sp["rb8"], run.rb8)
        f.stop_farm()

    def test_a_start_while_preparing_waits_without_blocking_then_runs_the_whole_chain(self):
        w, f = self.prepared(gate=self.gate)
        self.assertTrue(f.rb8_prep.busy())
        self.chain(); self.calls.clear()
        t = time.monotonic(); f.start_farm()
        self.assertLess(time.monotonic() - t, 1.0)                     # the UI thread is not blocked
        self.assertEqual(self.calls, ["F12.start"])                     # nothing checked or built; F12 watched
        self.assertIsNotNone(f._rb8_wait); self.assertTrue(self.f12_on())
        self.assertIsNone(f.loop); self.assertIsNone(f._sp); self.assertEqual(self.guards, [])
        f.start_farm()                                                  # a second Start while waiting: nothing else
        self.assertEqual(self.calls, ["F12.start"])
        self.assertFalse(pump(lambda: self.runs, 0.3))                  # still preparing: no run
        self.gate.set()
        self.assertTrue(pump(lambda: self.runs and self.runs[-1].snapshot().running, 5), self.calls)
        self.assertEqual(self.calls, ["F12.start", "F12.stop"] + self.WANT)   # the wait's F12 watch ends first
        self.assertIsNone(f._rb8_wait)
        self.assertEqual(self.made, [(True, "rb8-prepare")])
        self.assertIs(self.runs[-1].rb8, self.rb8s[0])
        f.stop_farm()

    def test_a_failed_preparation_falls_back_to_the_inline_load(self):
        w, f = self.prepared(load_ok=False)
        self.assertTrue(wait_idle(f.rb8_prep))
        f.rb8_factory = self.factory()                                  # the inline one loads (as before)
        run = self.started()
        self.assertEqual(self.made, [(True, "rb8-prepare"), (True, "MainThread")])
        self.assertIs(run.rb8, self.rb8s[1]); self.assertEqual(self.rb8s[1].loads, ["MainThread"])
        f.stop_farm()

    def test_a_failed_inline_load_after_a_failed_preparation_still_refuses(self):
        w, f = self.prepared(load_ok=False)
        self.assertTrue(wait_idle(f.rb8_prep))
        f.start_farm()                                                  # fail-closed: no run without a catalog
        self.assertIn("R-B8 monster recognition could not be loaded", self.warned.call_args[0][0])
        self.nothing_built(guard=True, begun=True, keyboard=True)

    def test_a_changed_native_setting_falls_back_to_the_inline_load(self):
        w, f = self.prepared()
        self.assertTrue(wait_idle(f.rb8_prep))
        f.settings_model.set("sp_native", False)
        run = self.started()
        self.assertEqual(self.made, [(True, "rb8-prepare"), (False, "MainThread")])
        self.assertIs(run.rb8, self.rb8s[1]); self.assertFalse(run.resolved.native)
        self.assertIsNone(f.rb8_prep.ready(f._rb8_dirs(), True))        # the mismatching one was dropped
        f.stop_farm()                                                   # the next one: the new setting
        self.assertTrue(wait_idle(f.rb8_prep))
        self.assertIsNotNone(f.rb8_prep.ready(f._rb8_dirs(), False))

    def test_stop_ends_the_wait(self):
        w, f = self.prepared(gate=self.gate)
        f.start_farm(); self.assertIsNotNone(f._rb8_wait)
        f.stop_farm("stopped by user (STOP FARM)")
        self.assertIsNone(f._rb8_wait); self.assertFalse(self.f12_on())
        self.gate.set(); self.assertTrue(wait_idle(f.rb8_prep))
        self.assertFalse(pump(lambda: self.runs, 0.5))                  # not started
        self.assertNotIn("lab.verify", self.calls); self.assertEqual(self.guards, [])
        self.restart()                                                  # Start works again (prepared now)
        self.assertNotIn("MainThread", [t for _, t in self.made])       # never loaded on the UI thread

    def test_f12_ends_the_wait(self):
        w, f = self.prepared(gate=self.gate)
        f.start_farm(); self.assertTrue(self.f12_on())
        f.estop.trigger("hotkey (vk 0x7B) pressed")                     # what the F12 poller does
        self.assertTrue(pump(lambda: f._rb8_wait is None, 3))
        self.assertFalse(self.f12_on())
        self.gate.set(); self.assertTrue(wait_idle(f.rb8_prep))
        self.assertFalse(pump(lambda: self.runs, 0.5))
        self.assertNotIn("lab.verify", self.calls)
        f.start_farm()                                                  # latched: the chain's own refusal, as before
        self.assertIn("Emergency stop is latched", self.warned.call_args[0][0])
        self.assertEqual(self.runs, [])

    def faulted_while_preparing(self, why, **kw):
        w, f = self.prepared(gate=self.gate, **kw)
        f.start_farm(); self.assertIsNotNone(f._rb8_wait)                # waiting for it
        self.gate.set()
        self.assertTrue(pump(lambda: f._rb8_wait is None, 5))
        self.assertEqual(FP.native_fault(), why)                         # latched (the preparation's thread)
        self.assertEqual(self.warned.call_args[0][0], FP.native_fault_refusal(why))   # the chain's own refusal
        self.nothing_built()
        self.assertEqual(self.runs, [])
        self.assertIsNone(f.rb8_prep.take(f._rb8_dirs(), True))          # never handed over
        f.prepare_rb8(); self.assertFalse(f.rb8_prep.busy())            # nothing prepared after a fault

    def test_a_native_fault_while_preparing_latches_and_refuses(self):
        self.faulted_while_preparing("native self-test failed: access violation",
                                     fatal="native self-test failed: access violation")

    def test_a_native_fault_exception_while_preparing_latches_and_refuses(self):
        self.faulted_while_preparing("fault inside native code", raises=NativeFault("fault inside native code"))

    def test_a_fault_latched_after_the_preparation_is_never_ignored(self):
        w, f = self.prepared()
        self.assertTrue(wait_idle(f.rb8_prep))
        f.confirm = lambda title, text: (FP.latch_native_fault("NativeFault: from the display R-B8"), True)[1]
        f.start_farm()
        self.assertIn(FP.native_fault_refusal("NativeFault: from the display R-B8"), self.warned.call_args[0][0])
        self.nothing_built(guard=True, begun=True, keyboard=True)
        self.assertEqual(self.runs, [])

    def test_after_a_run_ends_a_fresh_instance_is_prepared(self):
        w, f = self.prepared()
        self.assertTrue(wait_idle(f.rb8_prep))
        run = self.started()
        self.assertIsNone(f.rb8_prep.ready(f._rb8_dirs(), True))        # handed to the run
        f.stop_farm()
        self.assertTrue(wait_idle(f.rb8_prep))
        fresh = f.rb8_prep.ready(f._rb8_dirs(), True)
        self.assertIsNotNone(fresh); self.assertIsNot(fresh, run.rb8)
        self.assertEqual(self.made, [(True, "rb8-prepare"), (True, "rb8-prepare")])
        run2 = self.started()
        self.assertIs(run2.rb8, fresh)
        f.stop_farm()

    def test_readiness_reads_the_prepared_catalog(self):
        from msbot import readiness as RD
        w, f = self.prepared()
        self.assertTrue(wait_idle(f.rb8_prep))
        d = f.rb8_prep.ready(f._rb8_dirs(), True); d.cat = object()
        with mock.patch.object(RD, "evaluate", return_value="report") as ev:
            self.assertEqual(f.sp_readiness(), "report")
        self.assertIs(ev.call_args.kwargs["rb8"], d)
        self.assertIs(f.rb8_prep.ready(f._rb8_dirs(), True), d)          # read only: not handed over


class TestProductionSwitch(_Prep):
    def test_off_by_default_the_inline_load_as_before(self):
        self.assertFalse(FP.PREPARE_RB8)
        w = self.make()
        self.assertIsNone(w.farm.rb8_prep)

    def test_on_the_panel_prepares_after_its_set_up(self):
        made = []

        def fake(panel, native):
            made.append((native, threading.current_thread().name))
            return PRb8([], native)
        with mock.patch.object(FP, "PREPARE_RB8", True), mock.patch.object(FP.FarmPanel, "_new_rb8", fake):
            w = self.window(lambda: None)                               # (no capture: nothing is needed for it)
        f = w.farm
        self.assertEqual(made, [])                                      # not during the window's own set-up
        self.assertIs(f.rb8_prep, FP.rb8_preparation())                  # one per process
        self.assertTrue(pump(lambda: made and wait_idle(f.rb8_prep, 0.01), 5))
        self.assertEqual(made, [(True, "rb8-prepare")])
        self.assertIsNotNone(f.rb8_prep.ready(f._rb8_dirs(), True))


if __name__ == "__main__":
    unittest.main()
