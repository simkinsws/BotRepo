"""0.1.3 P0 "D-P0 diagnostics" (2026-12-07): measurement only, NO behaviour change. OFFLINE: synthetic frames, fake
clocks, the closed-loop mock and fake keyboards; no game, no input, no network.

Covered (brief C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/p0_installed/diag_brief.md, A2 / A3):
  4. stage_profile thread groups by name ("vision worker", "Qt main thread" only when the loop thread is named; the
     lab tool's groups unchanged) and 5. the read-only child-process CPU probe (None or numbers, never raises)."""
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

from msbot import stage_profile as SP  # noqa: E402


def spin(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


# ------------------------------------------------------------------------------------------- 4. thread groups
class TestThreadGroups(unittest.TestCase):
    def test_lab_tool_groups_are_unchanged(self):
        """No loop thread name (the lab session tool, whose loop is the main thread): the groups as before."""
        g = lambda name: SP._group(name, "MainThread")                               # noqa: E731
        self.assertEqual(g("MainThread"), "loop thread")
        self.assertEqual(g("rb8-diagnostics"), "R-B8 thread")
        self.assertEqual(g("msbot-monsters_0"), "R-B8 matching pool")
        self.assertEqual(g(SP.VISION_THREAD), "other Python threads")                 # no split without a loop name
        self.assertEqual(g("anything else"), "other Python threads")

    def test_the_apps_groups_by_name(self):
        g = lambda name: SP._group(name, "MainThread", "smart-patrol-app")           # noqa: E731
        self.assertEqual(g("smart-patrol-app"), "loop thread")
        self.assertEqual(g("MainThread"), "Qt main thread")
        self.assertEqual(g("vision-worker"), "vision worker")
        self.assertEqual(g("rb8-diagnostics"), "R-B8 thread")
        self.assertEqual(g("msbot-monsters_3"), "R-B8 matching pool")
        self.assertEqual(g("guard-reader"), "other Python threads")

    def busy_threads(self, p):
        """a named loop thread and a vision-worker thread spin while the main thread spins too; summary before they
        end."""
        go, done = threading.Event(), threading.Event()

        def work():
            go.wait(); spin(0.25); done.wait(5)
        ths = [threading.Thread(target=work, name=n, daemon=True) for n in ("p0-test-loop", SP.VISION_THREAD)]
        for t in ths:
            t.start()
        go.set(); spin(0.25); time.sleep(0.1)
        s = p.finish().summary()
        done.set()
        for t in ths:
            t.join(5)
        return s["threads_cpu_cores"]

    def test_summary_splits_the_vision_worker_and_the_qt_main_thread(self):
        cores = self.busy_threads(SP.StageProfiler(loop_thread="p0-test-loop"))
        for k in ("loop thread", "vision worker", "Qt main thread"):
            self.assertIn(k, cores); self.assertGreater(cores[k], 0.05, cores)
        self.assertIn("native threads and rest of the process", cores)

    def test_without_a_loop_name_nothing_is_split(self):
        cores = self.busy_threads(SP.StageProfiler())
        self.assertNotIn("vision worker", cores); self.assertNotIn("Qt main thread", cores)
        self.assertGreater(cores["loop thread"], 0.05, cores)                       # the main thread, as before
        self.assertGreater(cores["other Python threads"], 0.05, cores)


# ------------------------------------------------------------------------------------- 5. child-process CPU
class TestChildProcessCpu(unittest.TestCase):
    def test_returns_none_or_numbers_and_never_raises(self):
        r = SP.child_processes_cpu_s(SP.WEBENGINE_EXE)
        if os.name == "nt":
            self.assertIsInstance(r, dict)                                          # a test process has no WebEngine
            for (pid, created), cpu in r.items():
                self.assertIsInstance(pid, int); self.assertGreaterEqual(cpu, 0.0)
        else:
            self.assertIsNone(r)
        with mock.patch.object(SP, "_process_api", side_effect=OSError("no kernel32")):
            self.assertIsNone(SP.child_processes_cpu_s(SP.WEBENGINE_EXE))
        with mock.patch.object(SP, "_process_api", return_value=None):
            self.assertIsNone(SP.child_processes_cpu_s(SP.WEBENGINE_EXE))
        self.assertEqual(SP.child_processes_cpu_s(SP.WEBENGINE_EXE, pid=0) or {}, {})   # nobody's child: nothing

    @unittest.skipUnless(os.name == "nt", "Windows only (Toolhelp32)")
    def test_structure_size(self):
        import ctypes
        self.assertEqual(ctypes.sizeof(SP._ProcessEntry), 568 if ctypes.sizeof(ctypes.c_void_p) == 8 else 556)

    @unittest.skipUnless(os.name == "nt", "Windows only (Toolhelp32)")
    def test_a_real_direct_child_is_read(self):
        """A plain Python child that spins, then sleeps: found by its executable name, with its CPU; never touched."""
        exe = getattr(sys, "_base_executable", None) or sys.executable
        p = subprocess.Popen([exe, "-c", "import time\ne = time.perf_counter() + 0.3\nwhile time.perf_counter() < e: "
                                         "pass\ntime.sleep(1.5)"])
        self.addCleanup(p.wait, 10)
        time.sleep(0.6)
        r = SP.child_processes_cpu_s(os.path.basename(exe).upper())               # case-insensitive
        self.assertIsNone(p.poll())                                                 # still running: not killed
        self.assertIn(p.pid, [pid for pid, _ in r])
        self.assertTrue(all(cpu >= 0.0 for cpu in r.values()))

    def test_summary_reports_the_childrens_cores_and_count(self):
        seq = iter([{(1, 10): 1.0, (2, 20): 5.0},          # start: 1 and 2 alive
                    {(1, 10): 1.5, (3, 30): 0.25}])        # finish: 1 used 0.5, 2 ended (unreadable), 3 is new
        with mock.patch.object(SP, "child_processes_cpu_s", side_effect=lambda exe: next(seq)):
            p = SP.StageProfiler(loop_thread="x", children={"webengine": SP.WEBENGINE_EXE})
            s = p.finish().summary()
        wall = max(p.end[0], 1e-6)
        self.assertEqual(s["process"]["webengine_processes"], 2)
        self.assertEqual(s["process"]["webengine_cores"], round(0.75 / wall, 3))

    def test_summary_is_none_when_unreadable_and_absent_for_the_lab_tool(self):
        with mock.patch.object(SP, "child_processes_cpu_s", return_value=None):
            s = SP.StageProfiler(children={"webengine": SP.WEBENGINE_EXE}).finish().summary()
        self.assertEqual((s["process"]["webengine_cores"], s["process"]["webengine_processes"]), (None, None))
        s = SP.StageProfiler().finish().summary()                                   # the lab tool: no new keys
        self.assertEqual(sorted(s["process"]), ["cpu_cores", "ram_mb"])


if __name__ == "__main__":
    unittest.main()
