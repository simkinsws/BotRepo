"""C2 (decision D-2, 0.1.3-perf1): the Smart Patrol run's R-B8 analyses the NEWEST raw capture.

- VisionWorker publishes each raw capture (the Frame: image, its true capture time t, its frame id) right after the
  grab, BEFORE engine.process (latest_capture); the WorkerResult of that frame later carries the same id and the same
  image object.
- SmartPatrolRun._rb8_source (R-B8's get_frame): the newest raw capture ONLY while the run's latest decision tick passed
  today's hand-off gate (decide(): no input stop, an image) AND that capture is OK and in the foreground AND not older
  than the run's own frame; otherwise exactly today's tuple (_rb8_frame). The start gate, a stopped run, no attached
  source, a failing source and the switch MSBOT_RB8_NEWEST=0 all give today's tuple. Exercised on the real threaded run
  (tests.test_smart_patrol_app_run_input's lock-step Lab, closed-loop mock, fake keyboard).
- Consumers of the R-B8 result's frame id / time with a picture NEWER than the decided frame: monster_source (picture
  age from the true capture time; S6 usable, S7 after the last attack) and the game overlay (age >= 0, not greyed).
  The run's snapshot and rb8 log take frame / frame_t from the result unchanged; session_checks' K1 compares R-B8 frame
  ids with each other (monotonic: one capture counter) and the picture time with the burst time.
- Immutability: the raw image is shared by the R-B8 thread and the worker (process, draw) and the Lie Detector watch.
  engine.process, draw_observation, the R-B8 detection (original OpenCV path and, where available, the native
  pre-pass) and find_lie_detector run on a frame whose numpy writeable flag is False, with results identical to a
  writable copy: none of them writes into the frame.
No game window, no input, no recordings."""
import os
import shutil
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MSBOT_OS_INPUT_TEST", "0")

import numpy as np  # noqa: E402

import msbot.engine as E  # noqa: E402
from msbot.capture import Frame  # noqa: E402
from msbot.observation import CaptureStatus, MonsterObs, Observation  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from tests.test_p0_diagnostics import FakeEngine, FakeSource  # noqa: E402


# ----------------------------------------------------------------------------------- the worker's raw capture
class BlockingEngine(FakeEngine):
    """process() waits until released, one frame at a time: what the worker published before processing is seen."""

    def __init__(self):
        super().__init__()
        self.entered, self.go, self.frames = threading.Semaphore(0), threading.Semaphore(0), []

    def process(self, frame):
        self.frames.append(frame); self.entered.release()
        self.go.acquire(timeout=5.0)
        return super().process(frame)


class TestRawCapture(unittest.TestCase):
    def test_published_after_the_grab_before_processing(self):
        eng = BlockingEngine()
        w = E.VisionWorker(FakeSource(1), eng, max_fps=0, draw=None)
        self.assertIsNone(w.latest_capture())                          # nothing grabbed yet
        w.start(); self.addCleanup(w.stop)
        self.assertTrue(eng.entered.acquire(timeout=5.0))
        c = w.latest_capture()
        self.assertIs(c, eng.frames[0])                                # the frame engine.process is working on
        self.assertIsNone(w.latest())                                  # ... not yet published as a result
        self.assertTrue(c.ok); self.assertIsNotNone(c.image); self.assertLessEqual(c.t, time.monotonic())
        eng.go.release()
        self.assertTrue(eng.entered.acquire(timeout=5.0))              # the next grab (the source's end) is processing
        r = w.latest()
        self.assertEqual((r.obs.frame_id, r.obs.t), (c.frame_id, c.t))   # one frame id, one capture time
        self.assertIs(r.image, c.image)                                # the same image object (no copy)
        self.assertIs(w.latest_capture(), eng.frames[1])
        self.assertFalse(w.latest_capture().ok)                        # the source's end is a capture too
        eng.go.release(); w._thread.join(5.0)


# ------------------------------------------------------------------------------------ the run's get_frame
def capture(fid, t=100.0, ok=True, fg=True, image="newest"):
    st = CaptureStatus.OK if ok else CaptureStatus.CAPTURE_FAILED
    return Frame(np.zeros((2, 2, 3), np.uint8) if image == "newest" else image, st, "", t, fid, fg, "test")


class TestRb8Source(unittest.TestCase):
    def run_with(self, newest=True, tick_ok=True, source=None, frame=("own", 10, 99.0, None)):
        run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
        run._rb8_newest, run._rb8_tick_ok, run._rb8_frame = newest, tick_ok, frame
        run.newest_capture = source
        return run

    def test_the_newest_capture_when_everything_holds(self):
        c = capture(12, t=99.06)
        got = self.run_with(source=lambda: c)._rb8_source()
        self.assertEqual(got[1:], (12, 99.06, None)); self.assertIs(got[0], c.image)   # the true capture time
        same = capture(10)
        self.assertEqual(self.run_with(source=lambda: same)._rb8_source()[1], 10)      # the run's own frame itself

    def test_otherwise_exactly_todays_tuple(self):
        def boom():
            raise RuntimeError("capture gone")
        ended = self.run_with(source=lambda: capture(12)); ended._ended = True
        cases = {
            "the switch off (MSBOT_RB8_NEWEST=0)": self.run_with(newest=False, source=lambda: capture(12)),
            "no source attached": self.run_with(source=None),
            "the last tick did not pass the gate": self.run_with(tick_ok=False, source=lambda: capture(12)),
            "the run ended": ended,
            "no capture yet": self.run_with(source=lambda: None),
            "a failed capture": self.run_with(source=lambda: capture(12, ok=False)),
            "not in the foreground": self.run_with(source=lambda: capture(12, fg=False)),
            "foreground unknown": self.run_with(source=lambda: capture(12, fg=None)),
            "no image": self.run_with(source=lambda: capture(12, image=None)),
            "older than the run's own frame": self.run_with(source=lambda: capture(9)),
            "the source fails": self.run_with(source=boom),
            "no own frame yet": self.run_with(source=lambda: capture(12), frame=None),
        }
        for name, run in cases.items():
            with self.subTest(name):
                self.assertIs(run._rb8_source(), run._rb8_frame)


    def test_never_a_step_back_in_time(self):
        """Review m1: the newest capture 12 was handed; then the capture is refused (focus lost) while the run's own frame
        is still 10: withheld (None, R-B8 analyses nothing), never 10. Once the run's frame passes 12: handed again."""
        state = {"c": capture(12)}
        run = self.run_with(source=lambda: state["c"])
        self.assertEqual(run._rb8_source()[1], 12)
        state["c"] = capture(13, fg=False)                              # focus lost: the fallback is the own frame 10
        self.assertIsNone(run._rb8_source())
        self.assertIsNone(run._rb8_source())
        run._rb8_frame = ("own", 12, 99.2, None)                        # the same id: allowed (R-B8 skips a repeat)
        self.assertIs(run._rb8_source(), run._rb8_frame)
        run._rb8_frame = ("own", 14, 99.3, None)
        self.assertIs(run._rb8_source(), run._rb8_frame)
        off = self.run_with(newest=False, source=lambda: capture(12))   # the switch off: exactly today's tuple
        off._rb8_handed = 20
        self.assertIs(off._rb8_source(), off._rb8_frame)


class TestOnTheThreadedRun(unittest.TestCase):
    """The real input run (lock-step Lab of tests.test_smart_patrol_app_run_input): R-B8's get_frame is _rb8_source;
    during the start gate it gives the gate's own frame (no decision tick yet), from the first tick the newest raw
    capture (here: the next mock frame, grabbed before it is processed), after the run's stop today's tuple."""

    def lab(self, env):
        from dataclasses import replace as rp
        from msbot.smart_patrol import app_config as AC
        from tests.test_smart_patrol_app_run_input import FSOE, Lab, tmpdir
        seen = []

        def hook(lab):
            if lab.g.t >= 5.0:
                lab.g._set("hp", 20.0)                                 # ends the run (HP stop) after ~5 s
            run = lab.run
            if run.newest_capture is None:
                return
            phase = "gate" if run.gate_check is None else "run"
            seen.append((phase, run._rb8_source(), run._rb8_frame, lab.cur.obs.frame_id))

        req = rp(AC.RunRequest(), seconds=60.0)
        lab = Lab(self, FSOE, 1, request=req, root=tmpdir(self), hook=hook)
        nxt = {}

        def newest():                                                  # the next frame: grabbed, not yet processed
            cur = lab.cur
            k = cur.obs.frame_id + 1
            if k not in nxt:
                nxt[k] = Frame(lab.g.screen(), CaptureStatus.OK, "", lab.g.t, k, True, "mock")
            return nxt[k]
        lab.run.newest_capture = newest
        with mock.patch.dict(os.environ, {AR.NEWEST_ENV: env}):
            lab.go(30.0)
        return lab, seen

    def test_gate_then_newest_then_todays_after_the_stop(self):
        lab, seen = self.lab("1")
        self.assertEqual(lab.rb8.get_frame, lab.run._rb8_source)       # the run's R-B8 reads through it
        lab.assert_clean_stop("HP 20% below 30%")
        gate = [s for s in seen if s[0] == "gate"]; run = [s for s in seen if s[0] == "run"]
        self.assertTrue(gate); self.assertGreater(len(run), 10)
        for _, got, own, _ in gate:
            self.assertIs(got, own)                                    # today's tuple during the start gate
        newest = [(got, cur) for _, got, own, cur in run if got is not own]
        self.assertGreater(len(newest), len(run) - 3)                  # every tick that passed (the last may stop)
        for got, cur in newest:
            self.assertEqual(got[1], cur + 1); self.assertIsNone(got[3])
        self.assertIs(lab.run._rb8_source(), lab.run._rb8_frame)       # stopped: today's tuple

    def test_the_switch_off_is_todays_path(self):
        lab, seen = self.lab("0")
        lab.assert_clean_stop("HP 20% below 30%")
        self.assertTrue(seen)
        for _, got, own, _ in seen:
            self.assertIs(got, own)


class TestTheSwitchIsReadAtStart(unittest.TestCase):
    def test_default_on_zero_off(self):
        self.assertEqual(AR.NEWEST_ENV, "MSBOT_RB8_NEWEST")
        got = {}
        for env in (None, "1", "0", " 0 "):
            def prepare(run, mode, engine=None, resolved=None, rb8=None):
                run.mode, run.engine, run.rb8 = mode, mock.Mock(), mock.Mock()
                run.resolved = SimpleNamespace(seconds=1.0, session_keys=(), combat=False)
            run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
            with mock.patch.object(AR.SmartPatrolRun, "prepare", prepare), \
                    mock.patch.object(AR.SmartPatrolRun, "_run", lambda run: None), \
                    mock.patch.object(AR.SmartPatrolRun, "_native_status", lambda run: {}), \
                    mock.patch.dict(os.environ, {} if env is None else {AR.NEWEST_ENV: env}):
                if env is None:
                    os.environ.pop(AR.NEWEST_ENV, None)
                run.start(AR.INPUT_MODE)
                run._thread.join(2.0)
            got[env] = run._rb8_newest
            self.assertEqual(run.rb8.start.call_args[0][0], run._rb8_source)
        self.assertEqual(got, {None: True, "1": True, "0": False, " 0 ": False})


class TestHostAttachesTheCapture(unittest.TestCase):
    def test_a_smart_patrol_run_gets_the_workers_newest_capture(self):
        from msbot.ui.main_window import MainWindow
        w = E.VisionWorker(FakeSource(0), FakeEngine(), max_fps=30.0)
        w._thread = mock.Mock(is_alive=lambda: True)                   # "running" without a thread
        run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
        farm = SimpleNamespace(starting=False, _sp={"rb8": None}, loop=run)
        s = SimpleNamespace(farm=farm, rb8=None, sp_dry=None, _frames_wanted=set(), worker=w)
        s._frames_busy = lambda: MainWindow._frames_busy(s); s._paced_run = lambda: MainWindow._paced_run(s)
        self.assertTrue(w.running)
        MainWindow._sync_rate(s)
        self.assertEqual(run.newest_capture, w.latest_capture)
        other = SimpleNamespace(snapshot=lambda: SimpleNamespace(running=True))   # a FarmLoop: nothing attached
        farm.loop = other; MainWindow._sync_rate(s)
        self.assertFalse(hasattr(other, "newest_capture"))


# ----------------------------------------------------------------------------- consumers of a newer picture
class TestNewerPictureConsumers(unittest.TestCase):
    def test_monster_source_uses_the_true_capture_time(self):
        import rb8.diagnostics as RD
        from msbot.smart_patrol.monster_source import FUTURE_TOL_S, from_rb8, usable
        decided_t, newest_t, now = 50.00, 50.07, 50.30               # R-B8 analysed a capture newer than the decision
        r = RD.Result(11, now - 0.01, "100040000", "ok", 3, (), {}, 40.0, newest_t)
        mv = from_rb8(r)
        self.assertEqual((mv.picture_t, mv.frame_id), (newest_t, 11))
        self.assertAlmostEqual(mv.age(now), now - newest_t)            # younger than the decided frame's age
        self.assertLess(mv.age(now), now - decided_t)
        self.assertTrue(usable(mv, now, 0.8))
        self.assertTrue(usable(mv, newest_t + 1e-6, 0.8))              # never dated in the future: a real capture
        self.assertGreaterEqual(mv.age(newest_t), -FUTURE_TOL_S)
        last_attack_t = 50.05                                          # S7: captured after the last attack (true time)
        self.assertGreater(mv.picture_t, last_attack_t)

    def test_the_overlay_age_and_colour(self):
        from msbot.ui.game_overlay import GameOverlay  # noqa: F401  (the module whose 'stale' rule is quoted below)
        from msbot.ui.main_window import MainWindow
        from tests import synthetic as S
        now = time.monotonic()
        run = AR.SmartPatrolRun(lambda: None, None, "100040000", None)
        box = MonsterObs("m", 10.0, 20.0, (0, 0, 4, 4), 0.9, "left")
        snap = SimpleNamespace(running=True, mode=AR.INPUT_MODE, monsters=dict(
            map="100040000", frame=11, frame_t=now - 0.05, status="ok", boxes=(box,), heights={}))
        r = SimpleNamespace(obs=Observation(frame_id=10, t=now - 0.12, capture=CaptureStatus.OK))
        obs, _ = MainWindow._overlay_monsters(SimpleNamespace(profile=S.profile()), r, run, snap)
        self.assertEqual((obs.monsters_frame_id, obs.monsters), (11, (box,)))
        self.assertGreaterEqual(obs.monsters_age_s, 0.0); self.assertLess(obs.monsters_age_s, 0.5)
        stale = not obs.monsters_fresh and obs.monsters_age_s > 0.5   # game_overlay's rule: not greyed
        self.assertFalse(stale)


# -------------------------------------------------------------------------------------------- immutability
def read_only(img):
    ro = img.copy(); ro.flags.writeable = False
    return ro


class TestReadOnlyFrame(unittest.TestCase):
    """Every reader of the shared raw image on a frame that cannot be written: an in-place write raises."""

    def test_engine_process_and_draw(self):
        from msbot.overlay import draw_observation
        from tests import synthetic as S
        img = S.scene(char=(640, 400, "left"), hp=55)
        out = []
        for im in (img.copy(), read_only(img)):
            eng = E.PerceptionEngine(S.profile())
            o = eng.process(Frame(im, CaptureStatus.OK, "", 10.0, 7, True, "test"))
            out.append((replace(o, timings_ms={}), draw_observation(im, o)))
        (o_rw, d_rw), (o_ro, d_ro) = out
        self.assertIsNotNone(o_ro.player); self.assertIsNotNone(o_ro.hp)
        self.assertEqual(o_ro, o_rw)
        self.assertTrue(np.array_equal(d_ro, d_rw))

    def test_lie_detector_check(self):
        from msbot.perception.verification import find_lie_detector
        from tests import synthetic as S
        img = S.scene()
        self.assertEqual(find_lie_detector(read_only(img)), find_lie_detector(img.copy()))

    def test_rb8_detection_original_and_native(self):
        from msbot.perception import native_match as NM
        from rb8.diagnostics import Diagnostics
        from tests.test_native_match import make_catalog
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        scene = make_catalog(tmp / "catalog")

        def boxes(native):
            d = Diagnostics(tmp / "catalog", tmp / "cache", native=native)
            res = [d.detect(im, 1, "999000001") for im in (scene.copy(), read_only(scene))]
            return [[(o.name, o.box, o.confidence, o.facing) for o in r.monsters] for r in res], res
        (rw, ro), res = boxes(False)
        self.assertEqual(res[1].status, "ok"); self.assertEqual(len(ro), 4); self.assertEqual(ro, rw)
        have = os.name == "nt" and NM.DLL.is_file()
        if not have:
            self.skipTest("native pre-pass binary not available (original path checked)")
        nn = NM.NativeNorm()
        with mock.patch.object(NM, "_instance", nn):
            (rw_n, ro_n), res_n = boxes(True)
        self.assertEqual(nn.state, NM.ACTIVE)
        self.assertEqual(ro_n, rw_n); self.assertEqual(ro_n, rw)


if __name__ == "__main__":
    unittest.main()
