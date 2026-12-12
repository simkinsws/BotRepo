"""0.1.3 P0 "D-P0 diagnostics" (2026-12-07): measurement only, NO behaviour change. OFFLINE: synthetic frames, fake
clocks, the closed-loop mock and fake keyboards; no game, no input, no network.

Covered (brief C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/p0_installed/diag_brief.md, A2 / A3):
  4. stage_profile thread groups by name ("vision worker", "Qt main thread" only when the loop thread is named; the
     lab tool's groups unchanged) and 5. the read-only child-process CPU probe (None or numbers, never raises).
  3. VisionWorker statistics: VISION_STATS at the MONSTER_STATS period, frames / fps, non-negative grab / process /
     draw ms that match the work done, bounded samples, stats().
  1. / 2. The app's Smart Patrol run: obs_age_ms = decision time - observation time, facing and player_x on every
     rb8_log row and the profile value; calibration facts in summary.json that match the profile; the app's thread
     groups and the WebEngine keys in the summary; the release configuration still writes text only.
  A3. The added work per tick / frame, measured (printed) and bounded (< 0.2 ms median).
  Doubt 3: a run stopped from another thread (the Stop button / stop_farm) joins its run thread before the profile is
     finished; the run thread's thread_exit() keeps its CPU, so both end paths report the loop thread.
Item 6 (POLL_STATS, the Qt main thread) is in tests/test_p0_poll_stats.py."""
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
    """Burn `seconds` of the CALLING thread's own CPU (not wall time: under the GIL, or with other work on the PC, a
    wall-time spin gets an unpredictable share of the CPU)."""
    end = time.thread_time() + seconds
    while time.thread_time() < end:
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
        spun = [threading.Event(), threading.Event()]

        def work(ev):
            go.wait(); spin(0.25); ev.set(); done.wait(5)
        ths = [threading.Thread(target=work, args=(ev,), name=n, daemon=True)
               for n, ev in zip(("p0-test-loop", SP.VISION_THREAD), spun)]
        for t in ths:
            t.start()
        go.set(); spin(0.25)
        for ev in spun:
            ev.wait(10)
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

    def ended_loop(self, p, report, keep=False):
        """a named loop thread spins 0.3 s, calls thread_exit() (report) and ends (keep: waits until finish()); the
        thread entries finish() recorded under its name."""
        done, reported = threading.Event(), threading.Event()

        def work():
            spin(0.3)
            if report:
                p.thread_exit()
            reported.set()
            if keep:
                done.wait(5)
        t = threading.Thread(target=work, name="p0-test-loop", daemon=True)
        t.start()
        if not keep:
            t.join(10)                                                              # ended BEFORE finish (a Stop)
        else:
            reported.wait(10)                                                       # reported, still alive
        p.finish()
        done.set(); t.join(5)
        return [c for name, c in p.end[2].values() if name == "p0-test-loop"]

    def test_a_thread_that_ended_before_finish_keeps_its_cpu(self):
        """Doubt 3: a Stop joins the run thread before finish(); its thread_exit() keeps its CPU for the profile."""
        p = SP.StageProfiler(loop_thread="p0-test-loop")
        cpu = self.ended_loop(p, report=True)
        self.assertEqual(len(cpu), 1); self.assertGreater(cpu[0], 0.2)
        self.assertGreater(p.summary()["threads_cpu_cores"].get("loop thread", 0.0), 0.0)

    def test_without_thread_exit_an_ended_thread_is_lost(self):
        """The gap the fix closes: an ended thread that did not report is not read at finish()."""
        p = SP.StageProfiler(loop_thread="p0-test-loop")
        self.assertEqual(self.ended_loop(p, report=False), [])
        self.assertNotIn("loop thread", p.summary()["threads_cpu_cores"])

    def test_a_thread_still_alive_counts_once(self):
        """thread_exit() and then still alive at finish(): the live reading counts, never both."""
        p = SP.StageProfiler(loop_thread="p0-test-loop")
        cpu = self.ended_loop(p, report=True, keep=True)
        self.assertEqual(len(cpu), 1); self.assertGreater(cpu[0], 0.2)

    def test_thread_exit_after_finish_changes_nothing(self):
        p = SP.StageProfiler(loop_thread="p0-test-loop").finish()
        before = dict(p.end[2])
        p.thread_exit()
        self.assertEqual(p._ended, {}); self.assertEqual(p.end[2], before)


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


# ------------------------------------------------------------------------------------- 3. VisionWorker statistics
class FakeSource:
    """n OK frames (a small black image), then SOURCE_ENDED; grab takes grab_s."""

    def __init__(self, n, grab_s=0.0):
        self.n, self.grab_s, self.i = n, grab_s, 0

    def grab(self):
        import numpy as np
        from msbot.capture import Frame
        from msbot.observation import CaptureStatus
        if self.grab_s:
            time.sleep(self.grab_s)
        self.i += 1
        if self.i > self.n:
            return Frame(None, CaptureStatus.SOURCE_ENDED, "end", time.monotonic(), self.i)
        return Frame(np.zeros((40, 60, 3), np.uint8), CaptureStatus.OK, "", time.monotonic(), self.i, True, "test")

    def close(self):
        pass


class FakeEngine:
    """engine.process takes process_s; the MONSTER_STATS counts are empty."""

    def __init__(self, process_s=0.0):
        self.process_s = process_s

    def process(self, frame):
        from msbot.observation import Observation
        if self.process_s:
            time.sleep(self.process_s)
        return Observation(frame_id=frame.frame_id, t=frame.t, capture=frame.status)

    def take_monster_stats(self):
        from msbot.engine import _new_mon_stats
        return _new_mon_stats()


def run_worker(w, timeout=20):
    w.start(); end = time.monotonic() + timeout
    while w.running and time.monotonic() < end:
        time.sleep(0.01)
    return w


class TestVisionWorkerStats(unittest.TestCase):
    def test_windows_count_frames_and_time_each_part(self):
        import msbot.engine as E
        draws = []
        w = E.VisionWorker(FakeSource(40, grab_s=0.002), FakeEngine(process_s=0.008), max_fps=0,
                           draw=lambda img, o: (draws.append(1), time.sleep(0.003), img)[2])
        self.assertIsNone(w.stats())                                                 # no window yet
        with mock.patch.object(E, "STATS_EVERY_S", 0.1), self.assertLogs("msbot.engine", "INFO") as logs:
            run_worker(w)
        lines = [x for x in logs.output if "VISION_STATS" in x]
        self.assertGreaterEqual(len(lines), 2, logs.output)
        self.assertEqual(len(lines), len([x for x in logs.output if "MONSTER_STATS" in x]))   # the same period
        s = w.stats()
        self.assertGreater(s["frames"], 0); self.assertGreater(s["fps"], 0)
        self.assertAlmostEqual(s["fps"], s["frames"] / s["seconds"], delta=0.02 * s["fps"])
        self.assertGreaterEqual(s["seconds"], 0.1)
        self.assertIn(s["draws"], (s["frames"], s["frames"] - 1))                   # every OK frame (not the end)
        for part, low in (("grab_ms", 1.5), ("process_ms", 7.0), ("draw_ms", 2.5)):
            q = s[part]
            self.assertGreaterEqual(q["median"], low, (part, q))
            self.assertTrue(0 <= q["median"] <= q["p95"] <= q["max"], (part, q))
        self.assertTrue(0.0 < s["busy_share"] <= 1.05, s)
        self.assertIn(f"frames {s['frames']}", lines[-1])

    def test_no_draw_and_the_thread_name(self):
        import msbot.engine as E
        w = E.VisionWorker(FakeSource(30, grab_s=0.002), FakeEngine(process_s=0.002), max_fps=0, draw=None)
        with mock.patch.object(E, "STATS_EVERY_S", 0.03):
            w.start()
            self.assertEqual(w._thread.name, SP.VISION_THREAD)                     # the profile's "vision worker"
            run_worker(w)
        s = w.stats()
        self.assertIsNotNone(s)
        self.assertIsNone(s["draw_ms"]); self.assertEqual(s["draws"], 0)
        self.assertIn("draw - (0 drawn)", E.format_vision_stats(s))

    def test_bounded_samples(self):
        import msbot.engine as E
        with mock.patch.object(E, "VISION_STATS_MAX", 5), mock.patch.object(E, "STATS_EVERY_S", 60.0):
            w = E.VisionWorker(FakeSource(25), FakeEngine(), max_fps=0, draw=None)
            run_worker(w)
            self.assertEqual(len(w._vs["process"]), 5)                              # 26 frames, 5 kept
            self.assertEqual(w._stats_frames, 26)                                   # counted exactly
            w._vision_window(1.0, w._stats_frames)
        s = w.stats()
        self.assertEqual((s["frames"], s["process_ms"] is not None), (26, True))
        self.assertEqual(len(w._vs["process"]), 0)                                  # a new window


# --------------------------------------------------------- 1. / 2. the app run: tick rows, profile, summary.json
def calibrated_profile(mirror=True, name=True, right=True):
    import numpy as np
    from msbot.config import CharacterConfig, Profile
    left = np.random.RandomState(7).randint(0, 255, (8, 10, 3)).astype(np.uint8)
    tpl = {"character_left": left}
    if right:
        tpl["character_right"] = left[:, ::-1].copy() if mirror else np.ascontiguousarray(np.roll(left, 1, axis=1))
    if name:
        tpl["character_name"] = np.zeros((12, 40, 3), np.uint8)
    return Profile(name="p0_profile", character=CharacterConfig(feet_offset=57, name_dx=10, name_dy=66), templates=tpl)


def rows_of(path):
    import json
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines()]


class TestCalibrationFacts(unittest.TestCase):
    def test_facts_match_the_profile(self):
        import json
        from msbot.smart_patrol import app_run as AR
        f = AR.calibration_facts(calibrated_profile())
        self.assertEqual(f, dict(profile="p0_profile", head_left="10x8", head_right="10x8",
                                 right_is_mirror_of_left=True, feet_offset=57, name_dx=10, name_dy=66, name="40x12"))
        self.assertEqual(json.loads(json.dumps(f)), f)                              # plain text values only
        self.assertIs(AR.calibration_facts(calibrated_profile(mirror=False))["right_is_mirror_of_left"], False)
        f = AR.calibration_facts(calibrated_profile(right=False, name=False))
        self.assertEqual((f["head_right"], f["right_is_mirror_of_left"], f["name"]), (None, None, None))
        self.assertIsNone(AR.calibration_facts(None))

    def test_an_error_is_named_never_raised(self):
        from msbot.smart_patrol import app_run as AR

        class Broken:
            name = "x"

            def template(self, key):
                raise KeyError(key)
        self.assertIn("KeyError", AR.calibration_facts(Broken())["error"])


def decided(test, ages, profile=None, hide=(), detailed=None):
    """The input run with a FakeKeyboard behind a real InputEngine and a fake R-B8 (tests/test_smart_patrol_app_run_
    input.py; nothing reaches the OS), prepared without its thread: one decision per age in `ages` on the closed-loop
    mock's observation, delivered that late (the run's clock is a fake); `hide`: decisions without the character.
    (rows of rb8_log.jsonl with a tick, the observations, summary.json, the evidence root)."""
    from dataclasses import replace
    from smart_patrol_sim_vitals import CombatGame
    from test_smart_patrol_stage2 import FakeKeyboard, FastEStop
    from msbot import geometry_catalog as GC
    from msbot.farm.input import InputEngine
    from msbot.smart_patrol import app_run as AR
    from tests import test_smart_patrol_app_run_input as IN
    root = IN.tmpdir(test)
    now = [100.0]
    clock = lambda: now[0]                                                            # noqa: E731
    es = FastEStop()
    eng = InputEngine(FakeKeyboard(), lambda: True, es, clock=clock)
    run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), IN.FSOE, es, clock=clock, log_root=root,
                            profile=profile, detailed=detailed)     # 0.1.6 D-2: None = the rule (development: on)
    rb8 = IN.FakeRb8(); rb8.mid = IN.FSOE
    run.prepare(AR.INPUT_MODE, engine=eng, resolved=IN.resolved(IN.FSOE), rb8=rb8)
    test.addCleanup(run.stop, "test cleanup")
    g = CombatGame(IN.FSOE, 1, contact_dmg=0.0, **CombatGame.MEASURED)
    seen = []
    for k, age in enumerate(ages):
        now[0] = 100.0 + 0.1 * k
        o, off, _ = g.observe()
        o = replace(o, t=now[0] - age, frame_id=k + 1)
        if k in hide:
            o = replace(o, player=None)
        seen.append(o)
        run.decide(o, None, offset=off)
    run.stop("test end")
    rows = [r for r in rows_of(run.log_dir / "rb8_log.jsonl") if "t" in r]
    return rows, seen, IN.summary(run), root


class TestAppRunDiagnostics(unittest.TestCase):
    def test_obs_age_facing_and_player_x_per_row(self):
        from msbot.smart_patrol import app_run as AR
        ages = (0.0, 0.05, 0.3, 0.12, 0.2)
        rows, seen, s, _ = decided(self, ages, hide=(3,))
        self.assertEqual(len(rows), len(ages))                                      # one row per decision
        for r, o, age in zip(rows, seen, ages):
            self.assertAlmostEqual(r["obs_age_ms"], age * 1000.0, delta=0.06)       # t_dec - obs.t
            if o.player is None:
                self.assertEqual((r["facing"], r["player_x"]), (None, None))
            else:
                self.assertEqual((r["facing"], r["player_x"]), (o.player.facing, round(o.player.x, 1)))
        v = s["profile"]["values"][AR.OBS_AGE]
        self.assertEqual(v["n"], len(ages))
        self.assertAlmostEqual(v["median"], 120.0, delta=0.06)
        self.assertAlmostEqual(v["max"], 300.0, delta=0.06)

    def test_summary_calibration_groups_and_webengine(self):
        prof = calibrated_profile()
        from msbot.smart_patrol import app_run as AR
        _, _, s, _ = decided(self, (0.0, 0.1), profile=prof)
        self.assertEqual(s["app"]["calibration"], AR.calibration_facts(prof))
        cores = s["profile"]["threads_cpu_cores"]
        self.assertIn("Qt main thread", cores)                                      # the test's main thread: not the loop
        self.assertNotIn("vision worker", cores)                                    # no vision worker in this test
        proc = s["profile"]["process"]
        self.assertIn("webengine_cores", proc); self.assertIn("webengine_processes", proc)
        if os.name == "nt":
            self.assertEqual((proc["webengine_cores"], proc["webengine_processes"]), (0.0, 0))   # none in a test
        _, _, s, _ = decided(self, (0.0,))
        self.assertEqual(s["app"]["calibration"], {"error": "the caller gave the run no profile"})

    def test_threaded_run_has_the_loop_thread_and_late_observations(self):
        """The THREADED run (the lab harness, lock-step with the mock), every frame delivered 150 ms late: every row
        carries 150 ms, and the run's own thread is the profile's loop thread (the run ended itself at its time cap)."""
        from dataclasses import replace
        from smart_patrol_sim_vitals import CombatGame
        from msbot.smart_patrol import app_config as AC
        from msbot.smart_patrol import app_run as AR
        from tests import test_smart_patrol_app_run_input as IN
        game = CombatGame(IN.FSOE, 1, contact_dmg=0.0, obs_age_s=0.15, **CombatGame.MEASURED)
        lab = IN.Lab(self, IN.FSOE, 1, game=game, request=replace(AC.RunRequest(), seconds=60.0),
                     root=IN.tmpdir(self))
        lab.go(); lab.assert_clean_stop("session time limit 60 s")
        rows = [r for r in rows_of(lab.run.log_dir / "rb8_log.jsonl") if "t" in r]
        s = IN.summary(lab.run)
        self.assertEqual(len(rows), s["app"]["ticks"])
        self.assertTrue(all(abs(r["obs_age_ms"] - 150.0) <= 0.2 for r in rows), {r["obs_age_ms"] for r in rows})
        self.assertTrue(all(r["facing"] in ("left", "right") and r["player_x"] == 400.0 for r in rows))
        self.assertAlmostEqual(s["profile"]["values"][AR.OBS_AGE]["median"], 150.0, delta=0.2)
        self.assertGreater(s["profile"]["threads_cpu_cores"].get("loop thread", 0.0), 0.0, s["profile"])
        self.assertEqual(lab.run.profiler._ended, {})          # self-ended: finished ON the run thread, read live

    def test_a_stop_from_another_thread_keeps_the_loop_thread(self):
        """Doubt 3, the Stop-button / stop_farm path: another thread stops the run, which joins the run thread BEFORE
        the profile is finished; the run thread's own CPU (thread_exit) is still the profile's loop thread."""
        from dataclasses import replace
        from msbot.smart_patrol import app_config as AC
        from msbot.smart_patrol import app_run as AR
        from tests import test_smart_patrol_app_run_input as IN
        lab = IN.Lab(self, IN.FSOE, 1, request=replace(AC.RunRequest(), seconds=60.0), root=IN.tmpdir(self),
                     hook=lambda lab: lab.g.t >= 10.0 and threading.Thread(
                         target=lab.run.stop, args=("test end",)).start())
        lab.go(); lab.assert_clean_stop("test end")
        ended = lab.run.profiler._ended
        self.assertEqual([name for name, _ in ended.values()], [AR.RUN_THREAD])   # it reported before it ended
        s = IN.summary(lab.run)
        self.assertGreater(s["profile"]["threads_cpu_cores"].get("loop thread", 0.0), 0.0, s["profile"])


class TestReleaseWritesNoImage(unittest.TestCase):
    def test_release_run_writes_text_only(self):
        """MSBOT_RELEASE=1 with recording asked for: the run's evidence (with the new fields and the calibration facts
        of a profile WITH templates) is text only; no image call."""
        import cv2
        from contextlib import ExitStack
        from msbot import release
        calls = []
        with ExitStack() as st:
            st.enter_context(mock.patch.dict(os.environ, {"MSBOT_RELEASE": "1", "MSBOT_DIAGNOSTIC_RECORDING": "1",
                                                          "MSBOT_RB8_EVIDENCE": "1"}))
            for name in ("imwrite", "imencode", "VideoWriter"):
                real = getattr(cv2, name)
                st.enter_context(mock.patch.object(cv2, name, (lambda real, name: lambda *a, **k: (
                    calls.append(name), real(*a, **k))[1])(real, name)))
            self.assertFalse(release.may_write_screen_images())
            rows, _, s, root = decided(self, (0.0, 0.1, 0.2), profile=calibrated_profile(),
                                       detailed=True)                 # 0.1.6 D-2: the detailed (administrator) run
        self.assertEqual(calls, [])                                                   # no image call
        self.assertEqual(len(rows), 3); self.assertIn("obs_age_ms", rows[0])
        self.assertEqual(s["app"]["calibration"]["head_left"], "10x8")              # sizes only
        files = [p for p in root.rglob("*") if p.is_file()]
        self.assertTrue(files)
        for f in files:                                                               # only text files
            self.assertIn(f.suffix, (".json", ".jsonl"), f)


# ----------------------------------------------------------------------------------------------------- A3 cost
def median_us(fn, n=5000):
    costs = []
    for _ in range(n):
        a = time.perf_counter(); fn(); costs.append(time.perf_counter() - a)
    costs.sort()
    return costs[len(costs) // 2] * 1e6, costs[int(0.95 * len(costs))] * 1e6


class TestCost(unittest.TestCase):
    """A3: the added work per decision tick (app run) and per frame (VisionWorker) is far below 0.2 ms (median)."""

    def test_per_tick_added_work_of_the_app_run(self):
        import json
        from dataclasses import replace
        from smart_patrol_sim_vitals import CombatGame
        from msbot.smart_patrol import app_run as AR
        o, _, _ = CombatGame("100040000", 1, contact_dmg=0.0, **CombatGame.MEASURED).observe()
        o = replace(o, t=99.9)
        p = SP.StageProfiler()

        def added():
            a = AR._ms_since(getattr(o, "t", None), 100.0); p.value(AR.OBS_AGE, a)
            pl = getattr(o, "player", None)
            return {"obs_age_ms": a, "facing": getattr(pl, "facing", None), "player_x": AR._num(getattr(pl, "x", None))}
        base = {"t": 12.345, "age_ms": 412.3, "status": "ok", "frame": 1234, "det_ms": 201.4, "boxes": 3}
        extra = added()
        med, p95 = median_us(added)
        d_with, _ = median_us(lambda: json.dumps(dict(base, **extra)))
        d_without, _ = median_us(lambda: json.dumps(base))
        total = med + max(0.0, d_with - d_without)
        print(f"\nA3 app run added work per tick: median {med:.1f} us (p95 {p95:.1f}) + the row's 3 extra fields "
              f"{max(0.0, d_with - d_without):.1f} us = {total:.1f} us")
        self.assertLess(total, 200.0)

    def test_per_frame_added_work_of_the_vision_worker(self):
        import msbot.engine as E
        w = E.VisionWorker(FakeSource(0), FakeEngine(), draw=lambda img, o: img)

        def added():                                                                  # the statements _run gained
            p0 = time.perf_counter(); p1 = time.perf_counter(); p2 = time.perf_counter()
            drawn = bool(w.draw and p0 is not None); p3 = time.perf_counter()
            vs = w._vs
            vs["grab"].append((p1 - p0) * 1000.0); vs["process"].append((p2 - p1) * 1000.0)
            if drawn:
                vs["draw"].append((p3 - p2) * 1000.0)
        med, p95 = median_us(added)
        w._vs = w._new_vision_window()
        for _ in range(150):                                                          # one window: 30 fps x 5 s
            added()
        t = time.perf_counter(); w._vision_window(5.0, 150); close_us = (time.perf_counter() - t) * 1e6
        print(f"\nA3 VisionWorker added work per frame: median {med:.1f} us (p95 {p95:.1f}); window close every "
              f"{E.STATS_EVERY_S:.0f} s (150 frames): {close_us:.0f} us = {close_us / 150:.1f} us per frame")
        self.assertLess(med + close_us / 150, 200.0)


if __name__ == "__main__":
    unittest.main()
