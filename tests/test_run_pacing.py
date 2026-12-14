"""C1 (decision D-2, plan lever C4; 0.1.3-perf1): during a RUNNING Smart Patrol input run whose start chain completed,
the vision worker grabs at the decision loop's rate (app_run.TICK_S, 10 fps), a third rate next to D1's idle / full.

- VisionWorker.set_paced: the run rate, never above the full rate, idempotent; unlike idle the map-scale meter keeps
  learning; WorkerResult.grab_t (the grab's start) is spaced by the period.
- MainWindow._paced_run / _sync_rate: ONLY a running input run (SmartPatrolRun.paced, mode smart_patrol, its start gate
  passed, no Start in progress) with no other consumer of every frame. A Start in progress (full_rate_now), an open
  calibration / Monster Wizard, the lab's R-B8 display, the dry run, the FarmLoop modes, the no-key run, a stopping run
  and the switch off keep the full rate; nothing in use keeps D1's idle rate.
- The decision loop (the REAL SmartPatrolRun._run on a FAKE clock): every paced frame is decided, once, as soon as it is
  seen - including a frame that arrives just before TICK_S since the last decision, which the TICK_S rule alone delays
  or skips. Frames grabbed faster, a repeated stale frame, results without grab_t and the switch off keep the TICK_S
  rule.
- The switch MSBOT_RUN_PACED, read when an input run starts (default on; "0" = the full rate as before).
- Map-scale learning at 10 fps: the UNCHANGED MapScaleMeter on a synthetic following-camera walk at dt 0.1 s (normal,
  hasted and fast walking), and the engine feeds it while paced. Recorded evidence (not in this module): the meter's
  recorded Perion runs (tests.test_generic_maps, recorded frame spacing median 0.25 s) give the validated ~16.
- The panel's Lie Detector watch (D2) at the run rate: its documented deadline (LD_WATCH_S: "it was 0.5 s on the UI
  thread, plus up to one poll; the run still acts on a hit within the same deadline") still holds end to end, screen to
  detection, with frames up to one run period old (the real watch's attempt, a deterministic sweep); plus one threaded
  wiring check (the real worker paced, the real watch).
No game window, no input, no recordings."""
import bisect
import os
import random
import threading
import time
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MSBOT_OS_INPUT_TEST", "0")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import msbot.engine as E  # noqa: E402
from msbot.perception.map_learn import MAX_DT, MapScaleMeter  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.ui.main_window import MainWindow  # noqa: E402
from tests.test_p0_diagnostics import FakeEngine, FakeSource  # noqa: E402

RUN_FPS = 1.0 / AR.TICK_S
POLL_S = 0.02                       # SmartPatrolRun._run's wait while no new frame is there (unchanged)


# ------------------------------------------------------------------------------------------------- the worker's rate
class TestWorkerRunRate(unittest.TestCase):
    def test_the_run_rate_is_a_third_mode(self):
        eng = FakeEngine()
        w = E.VisionWorker(FakeSource(0), eng, max_fps=30.0)
        self.assertEqual(w.rate_mode(), "full")
        self.assertTrue(w.set_paced(RUN_FPS)); self.assertFalse(w.set_paced(RUN_FPS))   # idempotent
        self.assertEqual((w._fps, w.rate_mode(), w.idle()), (RUN_FPS, "paced", False))
        self.assertTrue(eng.scale_learning)                            # NOT the idle path: the meter learns
        self.assertTrue(w.set_idle(True)); self.assertFalse(eng.scale_learning); self.assertEqual(w.rate_mode(), "idle")
        self.assertTrue(w.set_paced(RUN_FPS)); self.assertTrue(eng.scale_learning)
        self.assertTrue(w.set_idle(False)); self.assertEqual((w._fps, w.rate_mode()), (30.0, "full"))
        self.assertTrue(eng.scale_learning)

    def test_never_above_the_full_rate(self):
        slow = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=RUN_FPS / 2)
        self.assertFalse(slow.set_paced(RUN_FPS)); self.assertEqual(slow._fps, RUN_FPS / 2)
        free = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=0)       # unthrottled (tests): capped at the run rate
        self.assertTrue(free.set_paced(RUN_FPS)); self.assertEqual(free._fps, RUN_FPS)

    def test_paced_grabs_are_a_period_apart_and_full_wakes_at_once(self):
        w = E.VisionWorker(FakeSource(10 ** 7), FakeEngine(), max_fps=30.0, draw=None)
        w.start(); self.addCleanup(w.stop)
        self.assertIsNotNone(w.wait_newer(None, 2.0))
        w.set_paced(RUN_FPS)
        r = w.wait_newer(w.latest().obs.frame_id, 2.0)                 # the first frame after the change
        seen = {}
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            r = w.wait_newer(r.obs.frame_id, 1.0)
            if r is not None:
                seen[r.obs.frame_id] = r.grab_t
        ids = sorted(seen)
        self.assertLessEqual(len(ids), RUN_FPS + 2)                    # ~10 frames in 1 s (30 at the full rate)
        gaps = [seen[b] - seen[a] for a, b in zip(ids, ids[1:]) if b == a + 1]
        self.assertTrue(gaps)
        self.assertGreaterEqual(min(gaps), AR.TICK_S - AR.PACE_TOL_S)  # what the run's paced rule relies on
        r = w.wait_newer(w.latest().obs.frame_id, 2.0)                 # just published: ~0.1 s wait ahead
        t0 = time.perf_counter(); w.set_idle(False)
        self.assertIsNotNone(w.wait_newer(r.obs.frame_id, 2.0))
        self.assertLess(time.perf_counter() - t0, AR.TICK_S)          # the full rate at once, as D1's restore


# ------------------------------------------------------------------------------------------- what selects the rate
def sp_run(paced=True, running=True, mode=AR.INPUT_MODE, gate=None):
    run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
    run.paced = paced
    run.status = replace(run.status, running=running, mode=mode, gate={"ok": True} if gate is None else gate)
    return run


def host(loop=None, **kw):
    """A MainWindow stand-in (as tests.test_idle_rate.stub) with a running paced input run unless told otherwise."""
    farm = SimpleNamespace(starting=False, _sp={"rb8": None}, loop=sp_run() if loop is None else loop)
    s = SimpleNamespace(farm=farm, rb8=None, sp_dry=None, _frames_wanted=set(), worker=mock.Mock(running=True))
    for k, v in kw.items():
        setattr(farm if k in ("starting", "_sp") else s, k, v)
    s._frames_busy = lambda: MainWindow._frames_busy(s); s._paced_run = lambda: MainWindow._paced_run(s)
    return s


class TestWhatSelectsTheRunRate(unittest.TestCase):
    def rate(self, s):
        s.worker.reset_mock()
        MainWindow._sync_rate(s)
        calls = s.worker.method_calls
        self.assertEqual(len(calls), 1, calls)
        return {("set_paced", (RUN_FPS,)): "paced", ("set_idle", (False,)): "full",
                ("set_idle", (True,)): "idle"}[(calls[0][0], calls[0][1])]

    def test_a_running_input_run_after_its_start_gate(self):
        self.assertTrue(MainWindow._paced_run(host()))
        self.assertEqual(self.rate(host()), "paced")

    def test_everything_else_keeps_the_full_rate(self):
        farm_loop = SimpleNamespace(paced=True, snapshot=lambda: SimpleNamespace(running=True, mode="walk", gate=None))
        cases = {
            "a Start in progress (the start checks: full_rate_now)": host(starting=1),
            "the gate not passed yet": host(loop=sp_run(gate={"ok": False, "reason": "registration"})),
            "no gate result yet": host(loop=sp_run(gate={})),
            "an open calibration": host(_frames_wanted={"calibration"}),
            "the Monster Wizard": host(_frames_wanted={"monster wizard"}),
            "the lab's R-B8 display": host(rb8=SimpleNamespace(running=True)),
            "the dry run": host(sp_dry=SimpleNamespace(running=True)),
            "the FarmLoop (Walk / Walk + attack)": host(loop=farm_loop, _sp=None),
            "a FarmLoop-shaped loop with _sp set": host(loop=farm_loop),
            "the no-key run": host(loop=sp_run(paced=False, mode=AR.NO_KEY_MODE)),
            "the switch off (MSBOT_RUN_PACED=0)": host(loop=sp_run(paced=False)),
            "a stopped run in its stop order": host(loop=sp_run(running=False)),
        }
        for name, s in cases.items():
            with self.subTest(name):
                self.assertFalse(MainWindow._paced_run(s))
                self.assertEqual(self.rate(s), "full")

    def test_nothing_in_use_keeps_the_idle_rate(self):
        s = host(loop=None, _sp=None); s.farm.loop = None
        self.assertEqual(self.rate(s), "idle")

    def test_no_running_worker_nothing(self):
        s = host(); s.worker.running = False
        MainWindow._sync_rate(s); self.assertEqual(s.worker.method_calls, [])


class TestTheSwitch(unittest.TestCase):
    """PACED_ENV is read by start(), once: default on; "0" (also " 0 ") off; never for the no-key run."""

    def started(self, mode, env):
        def prepare(run, mode, engine=None, resolved=None, rb8=None):
            run.mode, run.engine, run.rb8 = mode, mock.Mock(), None
            run.resolved = SimpleNamespace(seconds=1.0, session_keys=())
        run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
        with mock.patch.object(AR.SmartPatrolRun, "prepare", prepare), \
                mock.patch.object(AR.SmartPatrolRun, "_run", lambda run: None), \
                mock.patch.dict(os.environ, {} if env is None else {AR.PACED_ENV: env}, clear=False):
            if env is None:
                os.environ.pop(AR.PACED_ENV, None)
            run.start(mode)
            run._thread.join(2.0)
        return run.paced

    def test_default_on_zero_off_no_key_never(self):
        self.assertEqual(AR.PACED_ENV, "MSBOT_RUN_PACED")
        self.assertTrue(self.started(AR.INPUT_MODE, None))
        self.assertTrue(self.started(AR.INPUT_MODE, "1"))
        self.assertFalse(self.started(AR.INPUT_MODE, "0"))
        self.assertFalse(self.started(AR.INPUT_MODE, " 0 "))
        self.assertFalse(self.started(AR.NO_KEY_MODE, "1"))


# ------------------------------------------------------------------------------- the decision loop on a fake clock
def worker_schedule(n, period, procs, early=None):
    """[(grab_t, publish_t)] of n frames as VisionWorker._run makes them: the next grab starts `period` after this one
    started (less an early wake-up), or at once when this frame took longer than that."""
    out, t0 = [], 0.0
    for k in range(n):
        out.append((t0, t0 + procs[k]))
        t0 += max(procs[k], period - (early[k] if early else 0.0))
    return out


class Clocked:
    """The REAL SmartPatrolRun._run on a fake clock (the no-key branch: the tick rule only). The worker's results appear
    at their publish times; every wait of the loop advances the clock; decide() records (frame id, time) and takes
    busy[frame id] s. grab_t=False: results without grab_t (another latest() provider)."""

    def __init__(self, sched, paced=True, busy=None, stale_s=0.8, end=None, grab_t=True):
        self.sched, self.busy, self.grab_t, self.t = sched, busy or {}, grab_t, 0.0
        self.pub = [p for _, p in sched]
        self.end = sched[-1][1] + 0.25 if end is None else end
        self.decided = []
        run = self.run = AR.SmartPatrolRun(self.latest, None, "100040000", None, clock=self.clock)
        run.session = SimpleNamespace(lim=SimpleNamespace(stale_s=stale_s))
        run.paced, run._stop_ev, run.decide = paced, self, self.decide

    def clock(self):
        return self.t

    def is_set(self):
        return self.t >= self.end

    def wait(self, s):
        self.t += max(s, 1e-9)
        return self.is_set()

    def latest(self):
        k = bisect.bisect_right(self.pub, self.t) - 1
        if k < 0:
            return None
        g, _ = self.sched[k]
        r = SimpleNamespace(obs=SimpleNamespace(frame_id=k + 1, t=g), image=None)
        if self.grab_t:
            r.grab_t = g
        return r

    def decide(self, obs, image=None):
        self.decided.append((obs.frame_id, self.t))
        self.t += self.busy.get(obs.frame_id, 0.0)
        return {}

    def go(self):
        self.run._run()
        return self

    def ids(self):
        return [i for i, _ in self.decided]

    def latency(self):
        """Decision time - publish time, per decided frame (first decision of it)."""
        first = {}
        for i, t in self.decided:
            first.setdefault(i, t)
        return {i: t - self.pub[i - 1] for i, t in first.items()}


def jittered(n=300, seed=11):
    """A paced capture with realistic jitter: processing 10-90 ms per frame, an early wake-up of up to 2 ms, and a
    decision taking 5-60 ms (all below one period: the loop can keep up)."""
    rng = random.Random(seed)
    procs = [rng.uniform(0.01, 0.09) for _ in range(n)]
    early = [rng.uniform(0.0, 0.002) for _ in range(n)]
    busy = {i + 1: rng.uniform(0.005, 0.06) for i in range(n)}
    return worker_schedule(n, AR.TICK_S, procs, early), busy


class TestEveryPacedFrameIsDecided(unittest.TestCase):
    def test_every_frame_once_in_order_and_at_once(self):
        sched, busy = jittered()
        c = Clocked(sched, busy=busy).go()
        self.assertEqual(c.ids(), list(range(1, len(sched) + 1)))      # every frame, once, in order
        self.assertLessEqual(max(c.latency().values()), POLL_S + max(busy.values()) + 1e-9)   # never held for TICK_S
        today = Clocked(sched, paced=False, busy=busy).go()           # the same capture with the TICK_S rule alone
        skipped = len(sched) - len(set(today.ids()))
        self.assertGreater(skipped, 0)                                 # what C1 must not do (the motivation)
        self.assertGreater(max(today.latency().values()), POLL_S + max(busy.values()))

    def test_a_frame_just_before_tick_s_is_decided_at_once(self):
        """Frame 1 is decided when seen (the decision takes 15 ms); frame 2, grabbed one period later and processed
        faster, is first seen 0.095 s after that decision, just before TICK_S: it is decided at once, where the TICK_S
        rule alone holds it until TICK_S (and skips it whenever a newer frame is published meanwhile: the jittered
        test above)."""
        sched = [(0.0, 0.0905), (0.1, 0.185), (0.2, 0.2555), (0.3, 0.3655)]
        c = Clocked(sched, busy={1: 0.015}).go()
        self.assertEqual(c.ids(), [1, 2, 3, 4])
        d = dict(c.decided)
        self.assertAlmostEqual(d[2] - d[1], 0.095, delta=0.001)        # seen 0.095 s after the last decision
        self.assertLess(d[2] - d[1], AR.TICK_S)                        # and decided then, before TICK_S
        self.assertLessEqual(d[2] - sched[1][1], POLL_S)               # within one poll of its publication
        today = dict(Clocked(sched, paced=False, busy={1: 0.015}).go().decided)
        self.assertGreaterEqual(today[2] - today[1], AR.TICK_S - 1e-9)    # held until TICK_S

    def test_frames_grabbed_faster_keep_the_tick_rule(self):
        """The full rate during a run (a calibration opened: the host's _paced_run is then False). Every decision is
        either TICK_S after the previous one (today's rule) or on a frame grabbed at least TICK_S - PACE_TOL_S after
        the previous decided frame (the paced rule): never a decision on a frame grabbed sooner, before TICK_S. The
        decision rate stays bounded by about 1 / TICK_S."""
        rng = random.Random(3)
        n = 300
        sched = worker_schedule(n, 1.0 / 30, [rng.uniform(0.005, 0.03) for _ in range(n)])
        c = Clocked(sched).go()
        for (i, t), (j, u) in zip(c.decided, c.decided[1:]):
            self.assertTrue(u - t >= AR.TICK_S - 1e-9 or sched[j - 1][0] - sched[i - 1][0] >= AR.TICK_S - AR.PACE_TOL_S,
                            (i, t, j, u))
        span = sched[-1][1] + 0.25
        self.assertLessEqual(len(c.ids()), span / (AR.TICK_S - AR.PACE_TOL_S) + 1)
        self.assertGreater(len(c.ids()), span / AR.TICK_S * 0.6)       # and still ~10 decisions per second

    def test_the_switch_off_is_todays_rule(self):
        sched, busy = jittered(seed=5)
        c = Clocked(sched, paced=False, busy=busy).go()
        times = [t for _, t in c.decided]
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), AR.TICK_S - 1e-9)

    def test_results_without_grab_t_are_todays_rule(self):
        sched, busy = jittered(seed=7)
        self.assertEqual(Clocked(sched, busy=busy, grab_t=False).go().decided,
                         Clocked(sched, paced=False, busy=busy).go().decided)

    def test_a_repeated_frame_is_still_ticked_again_once_stale(self):
        """The stale-observation pause and the capture-stall stop depend on it (unchanged)."""
        sched = [(0.0, 0.05), (0.1, 0.15)]
        on = Clocked(sched, end=2.0).go()
        off = Clocked(sched, paced=False, end=2.0).go()
        self.assertEqual(on.decided, off.decided)
        again = [t for i, t in on.decided if i == 2][1:]
        self.assertTrue(again); self.assertGreater(again[0] - 0.1, 0.8)    # only once older than stale_s
        self.assertGreaterEqual(min(b - a for a, b in zip(again, again[1:])), AR.TICK_S - 1e-9)


# ---------------------------------------------------------------------------------- map-scale learning at 10 fps
def following_walk(dt, step_px, frames=120, scale=12.0, seed=1):
    """(t, frame, player_x, feet_y, marker_x) of a synthetic walk with a following camera (tests.test_generic_maps'
    scene): the character stays at screen x 683; true scale `scale` screen px per minimap px."""
    rng = np.random.default_rng(seed)
    world = cv2.GaussianBlur(rng.integers(0, 255, (768, 9000), dtype=np.uint8), (0, 0), 2)
    wx = 1500.0
    for i in range(frames):
        cam = int(wx - 683)
        yield i * dt, world[:, cam:cam + 1366], 683.0, 500.0, 40.0 + wx / scale
        wx += step_px


class TestScaleLearningAtTheRunRate(unittest.TestCase):
    def test_the_unchanged_meter_at_10_fps(self):
        """Walking speeds per 0.1 s frame: 12 px (normal), 18 px (Haste-like 1.5x), 30 px (fast); the meter's own
        limit is MAX_DT, far above the run period."""
        self.assertGreater(MAX_DT, AR.TICK_S + AR.PACE_TOL_S)
        for step in (12.0, 18.0, 30.0):
            with self.subTest(step_px=step):
                m = MapScaleMeter()
                for row in following_walk(AR.TICK_S, step):
                    m.feed(*row)
                est, n = m.estimate
                self.assertIsNotNone(est); self.assertGreaterEqual(n, 3)
                self.assertAlmostEqual(est, 12.0, delta=0.6)          # the existing test's tolerance at 15 fps

    def test_the_engine_feeds_the_meter_while_paced(self):
        from msbot.capture import CaptureStatus
        from tests import synthetic as S
        from tests.test_calibration_checks import _frame
        eng = E.PerceptionEngine(S.profile())
        w = E.VisionWorker(FakeSource(0), eng, max_fps=30.0)
        eng._minimap = lambda img, now, cfg=None: {"marker": (10.0, 10.0)}       # a marker, so only the switch decides
        fed = []
        eng.scale_meter.feed = lambda *a: fed.append(a[1] is not None)
        w.set_paced(RUN_FPS); eng.process(_frame(S.scene(), CaptureStatus.OK, "t"))
        w.set_idle(True); eng.process(_frame(S.scene(), CaptureStatus.OK, "t"))
        w.set_paced(RUN_FPS); eng.process(_frame(S.scene(), CaptureStatus.OK, "t"))
        self.assertEqual(fed, [True, False, True])                     # paced feeds an image; idle breaks the segment


# ------------------------------------------------------------------------- the panel's Lie Detector watch (D2)
FULL_FPS = 30.0                     # MainWindow.start: a game window's full rate
UI_POLL_S = 0.033                   # MainWindow's QTimer: the poll the check ran in before D2
PRE_D2_PERIOD_S = 0.5               # the UI check's former period (tests.test_lie_detector_watch)


def worst_detection(frame_s, attempts, proc_s, events):
    """Worst screen-to-detection time over `events`: a Lie Detector appearing at e is in every frame grabbed from e on
    (grabs every frame_s from 0, published proc_s later); an attempt at a sees the newest published frame."""
    worst = 0.0
    for e in events:
        k_first = int(np.ceil(e / frame_s - 1e-12))                    # the first grab at or after e
        for a in attempts:
            k_new = int(np.floor((a - proc_s) / frame_s + 1e-12))       # the newest frame published by a
            if k_new >= k_first:
                worst = max(worst, a - e); break
        else:
            raise AssertionError("an event was never detected")
    return worst


class TestLieDetectorDeadlineAtTheRunRate(unittest.TestCase):
    PROC_S = 0.06                   # a frame's processing before it is published (cancels: the same in both)

    def attempts_now(self, phase, n=12):
        """The REAL watch's attempts (LieDetectorWatch._run: one every LD_WATCH_S from its start; a fast match)."""
        from msbot.ui.farm_panel import LD_WATCH_S
        return [phase + j * LD_WATCH_S for j in range(n)]

    def attempts_before(self, phase, n=12):
        """Before D2: MainWindow.poll every UI_POLL_S ran the check once PRE_D2_PERIOD_S had passed since the last."""
        out, last, t = [], None, phase
        while len(out) < n:
            if last is None or t - last >= PRE_D2_PERIOD_S - 1e-12:
                out.append(t); last = t
            t += UI_POLL_S
        return out

    def test_the_documented_deadline_holds_at_the_run_rate(self):
        from msbot.ui.farm_panel import LD_WATCH_S
        events = [i * 0.001 for i in range(1, 1000)]
        now = max(worst_detection(AR.TICK_S, self.attempts_now(ph), self.PROC_S, events)
                  for ph in np.arange(0.0, LD_WATCH_S, 0.0125))
        before = max(worst_detection(1.0 / FULL_FPS, self.attempts_before(ph), self.PROC_S, events)
                     for ph in np.arange(0.0, UI_POLL_S, 0.0033))
        bound = AR.TICK_S + LD_WATCH_S + self.PROC_S                   # one run period + one watch period
        self.assertLessEqual(now, bound + 1e-9)
        self.assertLessEqual(bound, 1.0 / FULL_FPS + PRE_D2_PERIOD_S + UI_POLL_S + self.PROC_S)   # 0.55 <= 0.567 s
        self.assertLessEqual(now, before + 1e-9)                       # never later than the UI check was
        self.assertGreater(LD_WATCH_S, AR.TICK_S)                      # coverage: each attempt sees a newer frame

    def test_the_real_attempt_on_a_paced_frame(self):
        """The real watch's _attempt on the newest frame of a paced capture: a hit as soon as a frame shows it."""
        from msbot.ui.farm_panel import LD_MSG, LieDetectorWatch
        shown = {"from": 0.25}
        sched = worker_schedule(12, AR.TICK_S, [self.PROC_S] * 12)
        clock = {"t": 0.0}

        def frame():
            k = bisect.bisect_right([p for _, p in sched], clock["t"]) - 1
            return None if k < 0 else ("LD" if sched[k][0] >= shown["from"] else "game")
        stops = []
        w = LieDetectorWatch("owner", frame, lambda: clock["t"], stop_now=stops.append)
        with mock.patch("msbot.ui.farm_panel.find_lie_detector",
                        side_effect=lambda img: (0.99 if img == "LD" else 0.1, (1, 2))):
            for a in self.attempts_now(0.0):
                clock["t"] = a
                w._attempt()
                if stops:
                    break
        self.assertEqual(stops, [LD_MSG])
        from msbot.ui.farm_panel import LD_WATCH_S
        self.assertLessEqual(clock["t"] - shown["from"], AR.TICK_S + LD_WATCH_S + self.PROC_S)
        self.assertEqual(w.take()[0], "LD")

    def test_threaded_wiring_real_worker_paced_and_real_watch(self):
        """Wiring only (wall clock, so a margin for load): the real worker at the run rate, the real watch reading its
        newest frame as FarmPanel._ld_frame does."""
        from msbot.capture import Frame
        from msbot.observation import CaptureStatus
        from msbot.ui.farm_panel import LD_WATCH_S, LieDetectorWatch
        on = {"t": None}

        class Src:
            i = 0

            def grab(self):
                self.i += 1
                img = np.full((4, 4, 3), 255 if on["t"] is not None and time.monotonic() >= on["t"] else 0, np.uint8)
                return Frame(img, CaptureStatus.OK, "", time.monotonic(), self.i, True, "test")

            def close(self):
                pass
        wk = E.VisionWorker(Src(), FakeEngine(), max_fps=30.0, draw=None)
        wk.start(); self.addCleanup(wk.stop)
        self.assertIsNotNone(wk.wait_newer(None, 2.0)); wk.set_paced(RUN_FPS)
        hit = threading.Event()
        watch = LieDetectorWatch("owner", lambda: wk.latest().image, time.monotonic, stop_now=lambda msg: hit.set())
        with mock.patch("msbot.ui.farm_panel.find_lie_detector",
                        side_effect=lambda img: (0.99 if img[0, 0, 0] == 255 else 0.1, (0, 0))):
            watch.start(); self.addCleanup(watch.stop)
            threading.Event().wait(0.3)
            on["t"] = time.monotonic()
            self.assertTrue(hit.wait(5.0))
            took = time.monotonic() - on["t"]
        self.assertEqual(wk.rate_mode(), "paced")
        self.assertLessEqual(took, AR.TICK_S + LD_WATCH_S + 0.3)       # 0.55 s + a scheduling margin


if __name__ == "__main__":
    unittest.main()
