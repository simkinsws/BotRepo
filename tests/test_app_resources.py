"""The Dashboard's System Resources reading (msbot.ui.app_resources) and its wiring (msbot.ui.dashboard_commands:
dash.resources, channel "resources"), plus the "Remaining session time" fields of the dash payload (run_time).

- ResourceMeter: CPU % = increase of CPU time / wall time / logical processors x 100; a process first seen counts from
  the next sample; an ended process stops counting; a reused pid (other creation time) is a new process; RAM = the sum
  of the private working sets (INV-66), not available when any process's is not reported; an unreadable tree reads
  "not available", never 0.
- app_processes (Windows): this process is found, read-only, with a real CPU time and private working set.
- ResourceSampler: one thread only while switched on, never more often than every 5 s, stopped at once by stop().
- Dashboard: dash.resources takes exactly {"on": bool} (else Rejected, nothing done); the UI-thread timer never samples,
  it pushes the cached reading only when it changed; off, a map change (map_closed) and close() stop the sampler, and
  {on: false} is pushed once.
- run_time: only a Smart Patrol input run's own enforced limit (SessionLimits.max_seconds from session.t0); the no-key
  run, a FarmLoop and anything unreadable give null. No game, no input, no process is changed."""
import ctypes
import os
import re
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.ui import app_resources as AR                                      # noqa: E402
from msbot.ui import dashboard_commands as DC                                 # noqa: E402
from msbot.ui.command_bridge import Rejected                                  # noqa: E402
from tests.test_dashboard_commands import Clock, Ctx, Controller, FakeTicker  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MB = 2 ** 20


class Rows:
    """A scripted app_processes(): each call returns the next list of (pid, created, cpu_s, private working set)."""

    def __init__(self, *readings):
        self.readings = list(readings)

    def __call__(self):
        return self.readings.pop(0)


class TestMeter(unittest.TestCase):
    def test_cpu_is_normalised_to_every_logical_processor(self):
        clock = Clock(0.0)
        m = AR.ResourceMeter(Rows([(1, 10, 2.0, 100 * MB)], [(1, 10, 4.0, 120 * MB)]), clock, cpus=4)
        first = m.sample()
        self.assertEqual((first["available"], first["cpu_pct"], first["ram_mb"]), (True, None, 100))   # no CPU yet
        clock.t = 5.0
        second = m.sample()
        self.assertEqual(second["cpu_pct"], 10.0)            # 2 CPU s / 5 s / 4 processors = 10 %
        self.assertEqual((second["ram_mb"], second["processes"], second["cpus"]), (120, 1, 4))

    def test_a_new_process_counts_from_its_next_sample_and_an_ended_one_stops(self):
        clock = Clock(0.0)
        m = AR.ResourceMeter(Rows([(1, 10, 1.0, 50 * MB)],
                                  [(1, 10, 2.0, 50 * MB), (7, 20, 30.0, 200 * MB)],     # 7 appears with 30 s used
                                  [(1, 10, 3.0, 50 * MB), (7, 20, 31.0, 200 * MB)],
                                  [(7, 20, 32.0, 200 * MB)]), clock, cpus=1)            # 1 ended
        m.sample()
        clock.t = 10.0
        self.assertEqual(m.sample()["cpu_pct"], 10.0)        # only pid 1's 1 s: pid 7's 30 s are not this interval's
        clock.t = 20.0
        r = m.sample()
        self.assertEqual((r["cpu_pct"], r["ram_mb"], r["processes"]), (20.0, 250, 2))
        clock.t = 30.0
        r = m.sample()
        self.assertEqual((r["cpu_pct"], r["ram_mb"], r["processes"]), (10.0, 200, 1))

    def test_a_reused_pid_is_a_new_process(self):
        clock = Clock(0.0)
        m = AR.ResourceMeter(Rows([(1, 10, 5.0, MB)], [(1, 99, 0.5, MB)], [(1, 99, 1.5, MB)]), clock, cpus=1)
        m.sample(); clock.t = 10.0
        self.assertEqual(m.sample()["cpu_pct"], 0.0)         # another process with that pid: counted from now on
        clock.t = 20.0
        self.assertEqual(m.sample()["cpu_pct"], 10.0)

    def test_an_unreported_private_working_set_reads_not_available_never_a_partial_sum(self):
        clock = Clock(0.0)                                   # INV-66: one process without the figure -> no RAM figure
        m = AR.ResourceMeter(Rows([(1, 10, 1.0, 100 * MB), (2, 11, 1.0, None)],
                                  [(1, 10, 2.0, 100 * MB), (2, 11, 2.0, None)]), clock, cpus=1)
        first = m.sample()
        self.assertEqual((first["available"], first["ram_mb"], first["processes"]), (True, None, 2))
        clock.t = 10.0
        second = m.sample()
        self.assertEqual((second["cpu_pct"], second["ram_mb"]), (20.0, None))   # the CPU figure is unaffected

    def test_unreadable_reads_not_available_never_zero(self):
        clock = Clock(0.0)
        m = AR.ResourceMeter(Rows([(1, 10, 1.0, MB)], None, [], [(1, 10, 9.0, MB)]), clock, cpus=1)
        m.sample()
        for _ in range(2):
            clock.t += 5.0
            r = m.sample()
            self.assertEqual((r["available"], r["cpu_pct"], r["ram_mb"]), (False, None, None))
            self.assertTrue(r["reason"])
        clock.t += 5.0
        self.assertIsNone(m.sample()["cpu_pct"])             # a gap restarts the CPU baseline: no invented figure


@unittest.skipUnless(sys.platform == "win32", "Windows process API")
class TestRealProcess(unittest.TestCase):
    def test_this_process_is_read(self):
        rows = AR.app_processes()
        self.assertTrue(rows)
        pid, created, cpu, private = rows[0]
        self.assertEqual(pid, os.getpid())
        self.assertGreater(created, 0)
        self.assertGreaterEqual(cpu, 0.0)
        self.assertGreater(private, MB)
        self.assertTrue(all(r[0] != pid for r in rows[1:]))  # this process once; the rest are its WebEngine processes

    def test_a_real_two_sample_reading(self):
        m = AR.ResourceMeter()
        m.sample()
        sum(i * i for i in range(200000))                    # some CPU between the two readings
        r = m.sample()
        self.assertTrue(r["available"])
        self.assertIsNotNone(r["cpu_pct"])
        self.assertGreaterEqual(r["cpu_pct"], 0.0)
        self.assertGreater(r["ram_mb"], 1)

    def test_the_figure_is_the_private_working_set(self):
        """INV-66: PROCESS_MEMORY_COUNTERS_EX2 (96 bytes on x64), PrivateWorkingSetSize filled in by Windows and within
        the working set; a call that leaves it unfilled (an older Windows) gives None, never another counter."""
        self.assertEqual([f[0] for f in AR._MemoryCounters._fields_][-3:],
                         ["PrivateUsage", "PrivateWorkingSetSize", "SharedCommitUsage"])
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(AR._MemoryCounters), 96)
        k = AR._api()
        h = k.OpenProcess(AR._PROCESS_QUERY_LIMITED_INFORMATION, 0, os.getpid())
        try:
            m = AR._MemoryCounters(); m.cb = ctypes.sizeof(AR._MemoryCounters)
            self.assertTrue(k.K32GetProcessMemoryInfo(h, ctypes.byref(m), m.cb))
            ws = AR._private_ws(k, h)
            self.assertIsNotNone(ws)
            self.assertGreater(ws, MB)
            self.assertLessEqual(ws, m.WorkingSetSize)
        finally:
            k.CloseHandle(ctypes.c_void_p(h))

        class Unfilled:                                      # Windows accepted the call but did not fill the field
            def K32GetProcessMemoryInfo(self, h, ref, cb):
                return 1

        class Refused:
            def K32GetProcessMemoryInfo(self, h, ref, cb):
                return 0
        self.assertIsNone(AR._private_ws(Unfilled(), None))
        self.assertIsNone(AR._private_ws(Refused(), None))
        self.assertNotIn("m.PrivateUsage", (ROOT / "msbot/ui/app_resources.py").read_text(encoding="utf-8"))

    def test_a_live_unreadable_child_makes_ram_not_available_an_ended_one_is_left_out(self):
        """Review fix (INV-66): a LIVE WebEngine child that cannot be opened (access refused) is listed without figures,
        so the RAM figure is "not available", never the partial sum of the others; a child that ended after the
        snapshot (no such process / exit code set) is left out and the figure stays."""
        class FakeK:                                         # the kernel32 calls app_processes makes, scripted
            def __init__(self, procs, denied=(), gone=(), ended=()):
                self.procs, self.denied, self.gone, self.ended, self.i = procs, denied, gone, ended, 0

            def CreateToolhelp32Snapshot(self, flags, pid):
                return 4242

            def _fill(self, ref):
                if self.i >= len(self.procs):
                    return 0
                e = ref._obj
                e.th32ProcessID, e.th32ParentProcessID, e.szExeFile = self.procs[self.i]
                return 1

            def Process32FirstW(self, snap, ref):
                self.i = 0
                return self._fill(ref)

            def Process32NextW(self, snap, ref):
                self.i += 1
                return self._fill(ref)

            def CloseHandle(self, h):
                return 1

            def OpenProcess(self, access, inherit, pid):
                if pid in self.denied or pid in self.gone:
                    ctypes.set_last_error(5 if pid in self.denied else 87)
                    return 0
                return 100000 + pid

            def GetExitCodeProcess(self, h, ref):
                ref._obj.value = 0 if h - 100000 in self.ended else 259
                return 1

            def GetProcessTimes(self, h, c, x, kt, ut):
                c._obj.value, ut._obj.value = 1000 + h - 100000, 10_000_000
                return 1

            def K32GetProcessMemoryInfo(self, h, ref, cb):
                m = ref._obj
                m.WorkingSetSize, m.PrivateWorkingSetSize = 200 * MB, 100 * MB
                return 1

        tree = [(10, 1, "app.exe"), (11, 10, "QtWebEngineProcess.exe"), (12, 10, "QtWebEngineProcess.exe")]
        cases = {"all readable": (FakeK(tree), 300, 3), "one ended (gone)": (FakeK(tree, gone=(12,)), 200, 2),
                 "one ended (exit code)": (FakeK(tree, ended=(12,)), 200, 2),
                 "one live, access refused": (FakeK(tree, denied=(12,)), None, 3)}
        for name, (k, ram, n) in cases.items():
            with mock.patch.object(AR, "_api", lambda k=k: k):
                rows = AR.app_processes(root=10)
                r = AR.ResourceMeter(reader=lambda: rows, cpus=1).sample()
            self.assertEqual((r["available"], r["ram_mb"], r["processes"]), (True, ram, n), name)

    def test_only_the_limited_query_right_is_asked_for(self):
        src = (ROOT / "msbot/ui/app_resources.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"OpenProcess\(([^,]+),", src), ["_PROCESS_QUERY_LIMITED_INFORMATION"])
        self.assertNotIn("TerminateProcess", src)
        self.assertNotIn("import psutil", src)


class FakeMeter:
    def __init__(self):
        self.n = 0

    def sample(self):
        self.n += 1
        return {"available": True, "cpu_pct": float(self.n), "ram_mb": 100 + self.n, "processes": 2, "cpus": 8,
                "reason": None}


class TestSampler(unittest.TestCase):
    def test_runs_only_while_on_and_never_faster_than_5_s(self):
        self.assertGreaterEqual(AR.INTERVAL_S, 5.0)
        s = AR.ResourceSampler(meter_factory=FakeMeter, interval_s=0.01)
        self.assertEqual(s.interval_s, AR.INTERVAL_S)        # a shorter interval is refused
        self.assertFalse(s.running)
        self.assertEqual(s.latest(), (0, None))
        self.assertTrue(s.start())
        self.assertFalse(s.start())                          # one thread at most
        for _ in range(200):
            if s.latest()[1] is not None:
                break
            threading.Event().wait(0.01)
        v, r = s.latest()
        self.assertEqual((r["cpu_pct"], r["ram_mb"]), (1.0, 101))    # sampled at once, then waits 5 s
        threads = [t for t in threading.enumerate() if t.name == AR.THREAD_NAME]
        self.assertEqual(len(threads), 1)
        self.assertTrue(s.stop())
        threads[0].join(2.0)
        self.assertFalse(threads[0].is_alive())               # stop() ends the wait at once
        self.assertFalse(s.running)
        self.assertEqual(s.samples, 1)
        self.assertFalse(s.stop())

    def test_a_new_start_clears_the_old_reading(self):
        s = AR.ResourceSampler(meter_factory=FakeMeter, thread_factory=lambda **k: SimpleNamespace(start=lambda: None))
        s._latest = {"cpu_pct": 1.0}
        s.start()
        self.assertIsNone(s.latest()[1])

    def test_the_5_s_hold_survives_switching_off_and_on(self):
        """Review m4: a start within 5 s of the last sample waits for the rest of the interval (no thread here: the
        session's body runs in the test with a stop event that ends it at its first wait)."""
        now = [100.0]
        s = AR.ResourceSampler(meter_factory=FakeMeter, clock=lambda: now[0],
                               thread_factory=lambda **k: SimpleNamespace(start=lambda: None))

        class OneWait:
            def __init__(self):
                self.waits, self.ended = [], False

            def is_set(self):
                return self.ended

            def wait(self, t):
                self.waits.append(t)
                self.ended = True
                return True

        self.assertEqual(s.first_wait(), 0.0)                # never sampled: the first session samples at once
        s.start()
        first = OneWait()
        s._run(first, FakeMeter())
        self.assertEqual((s.samples, first.waits), (1, [AR.INTERVAL_S]))
        s.stop()
        now[0] = 101.5                                       # off and on again 1.5 s later
        self.assertAlmostEqual(s.first_wait(), AR.INTERVAL_S - 1.5)
        s.start()
        second = OneWait()
        s._run(second, FakeMeter())                          # switched off during the hold: no sample at all
        self.assertEqual(len(second.waits), 1)
        self.assertAlmostEqual(second.waits[0], AR.INTERVAL_S - 1.5)
        self.assertEqual(s.samples, 1)
        s.stop()
        now[0] = 105.0                                       # the interval has passed: at once again
        self.assertEqual(s.first_wait(), 0.0)


class FakeSampler:
    """A ResourceSampler stand-in driven by the test (no thread)."""

    def __init__(self):
        self.running, self.version, self.reading, self.starts, self.stops = False, 0, None, 0, 0

    def start(self):
        if not self.running:
            self.running, self.reading = True, None
            self.version += 1; self.starts += 1

    def stop(self):
        if self.running:
            self.running = False; self.stops += 1

    def latest(self):
        return self.version, self.reading

    def give(self, **r):
        self.reading = {"available": True, "cpu_pct": None, "ram_mb": None, "processes": 1, "cpus": 8, "reason": None,
                        **r}
        self.version += 1


class Rig:
    def __init__(self, controller="new"):
        self.clock = Clock()
        self.c = Controller() if controller == "new" else controller
        self.ctx = Ctx(self.c)
        self.sampler = FakeSampler()
        self.h = DC.handlers(self.ctx, ticker=FakeTicker, clock=self.clock, sampler=self.sampler)
        self.d = self.h["dash.state"].__self__

    def tick(self, dt=0.25):
        self.clock.t += dt
        self.d.tick()

    def res(self):
        return [p for ch, p in self.ctx.pushes if ch == DC.RESOURCES]


class TestDashboardWiring(unittest.TestCase):
    def test_strict_arguments(self):
        r = Rig()
        for bad in (None, {}, [], {"on": 1}, {"on": "true"}, {"on": None}, {"on": True, "x": 1}, {"off": True}):
            with self.assertRaises(Rejected, msg=repr(bad)):
                r.h["dash.resources"](bad)
        self.assertEqual((r.sampler.starts, r.sampler.stops), (0, 0))

    def test_no_map_open_is_refused(self):
        r = Rig(controller=None)
        with self.assertRaisesRegex(Rejected, "open a map first"):
            r.h["dash.resources"]({"on": True})
        self.assertFalse(r.sampler.running)

    def test_pushed_only_when_the_cached_reading_changes(self):
        r = Rig()
        for _ in range(8):
            r.tick()
        self.assertEqual(r.res(), [])                        # never asked: nothing sent, the sampler off
        self.assertEqual(r.h["dash.resources"]({"on": True}), "on")
        r.tick()
        self.assertEqual(r.res()[-1], {"schema": 1, "on": True, "available": None, "cpu_pct": None, "ram_mb": None,
                                       "processes": None, "cpus": None, "interval_s": AR.INTERVAL_S, "reason": None})
        for _ in range(8):
            r.tick()
        self.assertEqual(len(r.res()), 1)
        r.sampler.give(ram_mb=812)
        r.tick(); r.tick()
        self.assertEqual(len(r.res()), 2)
        self.assertEqual((r.res()[-1]["available"], r.res()[-1]["cpu_pct"], r.res()[-1]["ram_mb"]), (True, None, 812))
        r.sampler.give(ram_mb=812)                           # a new reading with the same figures: not sent again
        r.tick()
        self.assertEqual(len(r.res()), 2)
        r.sampler.give(cpu_pct=3.4, ram_mb=815)
        r.tick()
        self.assertEqual((r.res()[-1]["cpu_pct"], r.res()[-1]["ram_mb"]), (3.4, 815))

    def test_off_stops_the_sampler_and_says_so_once(self):
        r = Rig()
        r.h["dash.resources"]({"on": True}); r.sampler.give(ram_mb=500); r.tick()
        self.assertEqual(r.h["dash.resources"]({"on": False}), "off")
        self.assertFalse(r.sampler.running)
        for _ in range(4):
            r.tick()
        offs = [p for p in r.res() if not p["on"]]
        self.assertEqual(len(offs), 1)
        self.assertEqual((offs[0]["available"], offs[0]["cpu_pct"], offs[0]["ram_mb"]), (None, None, None))

    def test_unavailable_is_said(self):
        r = Rig()
        r.h["dash.resources"]({"on": True})
        r.sampler.give(available=False, reason="the app's processes could not be read")
        r.tick()
        p = r.res()[-1]
        self.assertEqual((p["available"], p["ram_mb"], p["reason"]), (False, None, "the app's processes could not be read"))

    def test_map_change_and_close_stop_the_sampler(self):
        r = Rig()
        r.h["dash.resources"]({"on": True})
        r.d.map_closed()
        self.assertFalse(r.sampler.running)
        r.h["dash.resources"]({"on": True})
        r.d.close()
        self.assertFalse(r.sampler.running)
        self.assertEqual(r.sampler.stops, 2)

    def test_the_timer_never_samples(self):
        r = Rig()
        r.h["dash.resources"]({"on": True})
        calls = []
        r.sampler.latest = lambda: (calls.append(1), (r.sampler.version, r.sampler.reading))[1]
        r.sampler.start = lambda: self.fail("sampled on the timer")
        for _ in range(4):
            r.tick()
        self.assertEqual(len(calls), 4)                      # only the cached reading is read
        self.assertEqual(r.c.touched, [])

    def test_registered_through_the_bridge(self):
        from msbot.ui.command_bridge import CommandBridge
        r = Rig()
        bridge = CommandBridge(None, None, reply=lambda d: None)
        self.assertIn("dash.resources", bridge.extend("dash", r.h))
        r.d.close()


class Session:
    def __init__(self, limit, t0, now):
        self.lim, self.t0, self.clock = SimpleNamespace(max_seconds=limit), t0, (lambda: now)


class TestRunTime(unittest.TestCase):
    def test_the_input_mode_name_is_the_runs(self):
        src = (ROOT / "msbot/smart_patrol/app_run.py").read_text(encoding="utf-8")
        self.assertIn(f'INPUT_MODE = "{DC.INPUT_MODE}"', src)

    def test_only_an_input_runs_own_limit(self):
        run = SimpleNamespace(mode=DC.INPUT_MODE, session=Session(1800.0, 100.0, 400.0))
        self.assertEqual(DC.run_time(run), (1800.0, 1500.0))
        run.session = Session(1800.0, 100.0, 5000.0)
        self.assertEqual(DC.run_time(run), (1800.0, 0.0))    # never negative
        for bad in (SimpleNamespace(mode="smart_patrol_dry", session=Session(1e9, 0.0, 1.0)),   # the no-key run
                    SimpleNamespace(mode=DC.INPUT_MODE, session=Session(1e9, 0.0, 1.0)),       # no limit
                    SimpleNamespace(mode=DC.INPUT_MODE, session=None),                         # not built yet
                    SimpleNamespace(mode=DC.INPUT_MODE, session=Session(float("nan"), 0.0, 1.0)),
                    SimpleNamespace(mode=DC.INPUT_MODE, session=Session(0, 0.0, 1.0)),
                    SimpleNamespace(cfg=None),                                                  # a FarmLoop
                    None):
            self.assertEqual(DC.run_time(bad), (None, None), repr(bad))

    def test_never_raises(self):
        class Broken:
            mode = DC.INPUT_MODE

            @property
            def session(self):
                raise RuntimeError("gone")
        self.assertEqual(DC.run_time(Broken()), (None, None))

    def test_in_the_payload_only_while_the_run_runs(self):
        r = Rig()
        loop = r.c.farm.loop
        loop.mode, loop.session = DC.INPUT_MODE, Session(600.0, r.clock.t, r.clock.t + 120.0)
        r.tick(1.0)
        dash = [p for ch, p in r.ctx.pushes if ch == DC.CHANNEL]
        self.assertEqual((dash[-1]["run_limit_s"], dash[-1]["run_left_s"]), (None, None))   # not running
        loop.running = True
        r.tick(1.0)
        dash = [p for ch, p in r.ctx.pushes if ch == DC.CHANNEL]
        self.assertEqual((dash[-1]["run_limit_s"], dash[-1]["run_left_s"]), (600.0, 480.0))
        self.assertEqual(r.c.touched, [])


if __name__ == "__main__":
    unittest.main()
