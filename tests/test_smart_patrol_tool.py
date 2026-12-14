"""tools/smart_patrol_session.py: input gates fail closed; a DRY session on recorded frames never creates a real
keyboard and never sends anything."""
import json
import os
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2

from tools import smart_patrol_session as T

REC = Path(r"C:\GIT\sprite_check\d46\live_session")
MG = T.ROOT / "data_lab" / "rb8_sessions" / "20261129-150013" / "evidence"


class TestGates(unittest.TestCase):
    def args(self, **kw):
        return types.SimpleNamespace(**dict(dict(input=True, map="104030001"), **kw))

    def gate(self, confirm, blocked, env, interactive, batch_check=None, **kw):
        return T.gate_input(self.args(seconds=60.0, **kw), 1, True, confirm, blocked, env, batch_check, interactive)

    def test_fail_closed(self):
        ok = lambda h: None                                            # noqa: E731
        env = {}                                                       # the operator's own interactive terminal
        self.assertIn("dry run", T.gate_input(self.args(input=False), 1, True, lambda: "YES", ok, env, None, True))
        self.assertEqual(self.gate(lambda: "YES", lambda h: "not the lab", env, True), "not the lab")
        self.assertIn("does not match", T.gate_input(self.args(), 1, False, lambda: "YES", ok, env, None, True))
        self.assertIn("not confirmed", self.gate(lambda: "yes please", ok, env, True))
        self.assertIsNone(self.gate(lambda: "YES", ok, env, True))

    def test_input_only_from_a_console_or_as_a_lab_batch_session_that_proves_its_batch(self):
        """reviews 2026-12-01: an agent never has a console (and isatty lies for NUL); CLAUDECODE=1 outside a batch is
        refused even when 'interactive'; a batch session ALWAYS proves its batch (the user's grant or a live operator-
        confirmed runner = its parent), whatever CLAUDECODE says; every other gate still applies afterwards."""
        ok = lambda h: None                                            # noqa: E731
        no = lambda *a: self.fail("asked")                              # noqa: E731
        lst = dict(release_keys=["alt", "ctrl", "down", "left", "right", "up"])   # the runner's --release-keys
        self.assertIn("outside a lab batch", self.gate(no, ok, {"CLAUDECODE": "1"}, True))         # B1
        self.assertIn("not an interactive console", self.gate(no, ok, {}, False))
        for child in ({"MSBOT_LAB_BATCH": "1"}, {"MSBOT_LAB_BATCH": "1", "CLAUDECODE": "1"}):
            self.assertIn("no proof", self.gate(no, ok, child, False, lambda *a: "no proof", **lst))       # I-2
            seen = []
            self.assertIsNone(self.gate(lambda: "YES", ok, child, False, lambda *a: seen.append(a), parent_pid=4242,
                                        **lst))
            self.assertEqual(seen[0], ("104030001", 60.0, 4242))          # map, session seconds, its parent (runner)
            self.assertEqual(self.gate(lambda: "YES", lambda h: "not the lab", child, False, lambda *a: None, **lst),
                             "not the lab")                            # a proven batch never skips a gate

    def test_a_lab_batch_session_without_the_batch_release_list_gets_no_input(self):
        """0.1.6 C2 review MAJOR-1: the batch supervisor releases only ITS list, so a batch session without it
        (--release-keys) is refused input - before its proof is even asked. A console session (no supervisor) keeps
        resolving its own list: unchanged."""
        ok = lambda h: None                                            # noqa: E731
        no = lambda *a: self.fail("asked")                              # noqa: E731
        lst = dict(release_keys=["alt", "ctrl", "down", "left", "right", "up"])
        for child in ({"MSBOT_LAB_BATCH": "1"}, {"MSBOT_LAB_BATCH": "1", "CLAUDECODE": "1"}):
            for kw in ({}, dict(release_keys=None)):
                with self.subTest(child=child, kw=kw):
                    self.assertIn("no batch release list", self.gate(no, ok, child, False, no, **kw))
            self.assertIsNone(self.gate(lambda: "YES", ok, child, False, lambda *a: None, **lst))
        self.assertIsNone(self.gate(lambda: "YES", ok, {}, True))       # the operator's console: no list needed
        self.assertIsNone(self.gate(lambda: "YES", ok, {}, True, release_keys=None))

    def test_the_016_release_leaves_the_lab_authorization_of_the_c2_c3_capabilities_unchanged(self):
        """0.1.6 release (owner D-a, 2026-12-13; safety review): the APP's run authorization grants "skill",
        "mp_potions" and "jump_attack" (app_config.c2_authorize), but the lab session tool's own (c2_authorized) is
        unchanged: game input, a lab batch session (MSBOT_LAB_BATCH=1) AND a batch authorization that NAMES the
        capability. A console, CLAUDECODE, an authorization of combat / potions / native alone or a failing check
        never covers it. Injected batch checks only."""
        from msbot.smart_patrol import app_config as AC
        args = self.args(parent_pid=4242)
        batch = {"MSBOT_LAB_BATCH": "1"}
        no = lambda *a: self.fail("asked")                              # noqa: E731
        today = lambda cap, *a: None if cap in ("combat", "potions", "native") else f"nothing names {cap}"  # noqa: E731

        def boom(*a):
            raise RuntimeError("x")
        self.assertEqual(AC.APP_C2_CAPABILITIES, ("skill", "mp_potions", "jump_attack"))
        for cap in AC.APP_C2_CAPABILITIES:
            with self.subTest(cap=cap):
                self.assertIs(AC.c2_authorize(cap)[0], True)            # the app grants it in the release ...
                self.assertEqual(T.c2_authorized(cap, args, False, env=batch, batch_check=no),
                                 (False, f"no game input for {cap!r}"))  # ... the lab tool: game input first
                for env in ({}, {"CLAUDECODE": "1"}, {"MSBOT_LAB_BATCH": "0"}):
                    ok, why = T.c2_authorized(cap, args, True, env=env, batch_check=no)
                    self.assertIs(ok, False); self.assertIn(f"only a lab batch run authorization naming {cap!r}", why)
                ok, why = T.c2_authorized(cap, args, True, env=batch, batch_check=today)
                self.assertIs(ok, False); self.assertIn(f"no run authorization names {cap!r}", why)
                ok, why = T.c2_authorized(cap, args, True, env=batch, batch_check=boom)
                self.assertIs(ok, False); self.assertIn("could not be checked (RuntimeError)", why)
                seen = []
                self.assertEqual(T.c2_authorized(cap, args, True, env=batch, batch_check=lambda *a: seen.append(a)),
                                 (True, None))                          # only a batch check that names it
                self.assertEqual(seen, [(cap, "104030001", 4242)])

    def test_a_running_batch_sessions_authorization_ends_with_revocation(self):
        """the session re-checks batch_authorization every second while it runs (input): --revoke ends it."""
        from tools import lab_grant as G
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        with mock.patch.object(G, "OPERATOR_FILE", Path(tmp.name) / "op.json"), \
                mock.patch.object(G, "GRANT_FILE", Path(tmp.name) / "grant.json"):
            G.write_operator_batch("104030001", 60.0, 5.0, os.getpid())
            self.assertIsNone(T.batch_authorization("104030001", 60.0, os.getpid()))
            G.main(["--revoke"])
            self.assertIsNotNone(T.batch_authorization("104030001", 60.0, os.getpid()))
            G.main(["--quote", "ok", "--map", "104030001", "--input"])
            self.assertIsNone(T.batch_authorization("104030001", 60.0, None))
            G.main(["--revoke"])
            self.assertIsNotNone(T.batch_authorization("104030001", 60.0, None))

    def test_operator_console_is_false_for_nul_and_pipes(self):
        """isatty() is True for NUL on Windows (measured); the console check is not."""
        import subprocess
        import sys
        code = "from tools.lab_grant import operator_console; print(operator_console())"
        for kw in (dict(stdin=subprocess.DEVNULL), dict(input="YES\n")):          # NUL, a pipe
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(T.ROOT), **kw)
            self.assertEqual(r.stdout.strip(), "False", (kw, r.stderr))

    def test_process_alive(self):
        import subprocess
        import sys
        self.assertTrue(T.process_alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()
        self.assertFalse(T.process_alive(p.pid))

    def test_seconds_are_capped(self):
        self.assertEqual(T.parse(["--seconds", "9999"]).seconds, T.MAX_SECONDS)


class Replay:
    """recorded HHG II frames as a capture source (no window, no hwnd)."""

    def __init__(self):
        from msbot import capture as C
        rows = [json.loads(l) for l in (REC / "session.jsonl").read_text(encoding="utf-8").splitlines() if '"frame"' in l]
        cut = next(i for i, r in enumerate(rows) if r["t"] > 8.0 and r.get("mon_status") != "OK")   # HHG II starts
        self.C, self.rows, self.i, self.hwnd = C, rows[cut + 1:], 0, None

    def grab(self):
        r = self.rows[self.i % len(self.rows)]; self.i += 1
        img = cv2.imread(str(REC / "frames" / r["frame"])); s0, d0 = self.C.check_image(img)
        return self.C.Frame(img, s0, d0, time.monotonic(), self.i, True, "replay")


@unittest.skipUnless(REC.exists(), "HHG II recording not available")
class TestDrySession(unittest.TestCase):
    def test_dry_session_never_creates_a_real_keyboard(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        runs = Path(tmp.name)
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            rc = T.main(["--map", "104040001", "--seconds", "10", "--jump-grab"], source=Replay(),
                        runs_dir=runs,
                        confirm=lambda: self.fail("asked for confirmation in a dry run"))
        self.assertEqual(rc, 0)
        d, = runs.glob("session_*")
        s = json.loads((d / "summary.json").read_text())
        self.assertFalse(s["live"]); self.assertIn("dry run", s["gate"])
        m = s["map_data"]                                               # the map's WZ semantics (map coverage)
        self.assertEqual((m["scale"], m["scale_source"], m["ladders"], m["no_fall_down"]), (16.0, "wz", 3, 0))
        g = s["gate_check"]                                             # the start gate's own frames are in the log
        self.assertEqual(g["ok"], g["lock_frame"] is not None and g["confirmed"] >= g["need"])
        self.assertEqual((g["need"], g["of"], g["floor_ok"]), (5, 6, 0.8))
        self.assertTrue(g["reason"]); self.assertGreaterEqual(len(g["frames"]), 1)
        self.assertEqual(set(g["frames"][0]), {"t", "rect", "detail", "offset", "score", "confirmed"})
        self.assertGreater(sum(s["counts"].values()), 5)
        decided = sum(v for k, v in s["counts"].items() if k not in ("PAUSED", "LATCHED", "None", None))
        self.assertGreater(decided, 0)                                  # the controller got past calibration

    def test_batch_options_stop_file_runs_dir_and_frames(self):
        """lab batch runner hooks: --runs-dir, --frames (review JPEGs only) and --stop-file (a NORMAL end)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        runs, stop = Path(tmp.name) / "runs", Path(tmp.name) / "stop_request"
        threading.Timer(3.0, stop.touch).start()
        t = time.monotonic()
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            rc = T.main(["--map", "104040001", "--seconds", "20", "--runs-dir", str(runs), "--stop-file", str(stop),
                         "--frames"], source=Replay(), confirm=lambda: self.fail("asked in a dry run"))
        self.assertEqual(rc, 0)
        self.assertLess(time.monotonic() - t, 15.0)                     # ended by the request, not the 20 s limit
        d, = runs.glob("session_*")
        s = json.loads((d / "summary.json").read_text())
        self.assertEqual(s["end"], "stop request"); self.assertFalse(s["live"])
        jpgs = sorted((d / "frames").glob("*.jpg"))
        self.assertGreaterEqual(len(jpgs), 2)
        self.assertEqual(cv2.imread(str(jpgs[0])).shape[1], 400)         # half of the 800 px client

    def test_a_batch_session_ends_itself_when_the_runner_is_gone(self):
        import subprocess
        import sys
        p = subprocess.Popen([sys.executable, "-c", "pass"]); p.wait()          # a runner that no longer exists
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = time.monotonic()
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            T.main(["--map", "104040001", "--seconds", "20", "--runs-dir", tmp.name, "--parent-pid", str(p.pid)],
                   source=Replay(), confirm=lambda: self.fail("asked in a dry run"))
        self.assertLess(time.monotonic() - t, 15.0)
        d, = Path(tmp.name).glob("session_*")
        self.assertEqual(json.loads((d / "summary.json").read_text())["end"], "batch runner gone")

    def test_frames_only_while_the_game_window_is_in_front(self):
        """a covered client captures whatever lies on top (first DRY batch: a file manager): no frame is kept then."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = Replay(); src.hwnd = 1234
        src.api = types.SimpleNamespace(is_foreground=lambda h: False)
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            T.main(["--map", "104040001", "--seconds", "3", "--runs-dir", tmp.name, "--frames"], source=src,
                   confirm=lambda: self.fail("asked in a dry run"))
        d, = Path(tmp.name).glob("session_*")
        self.assertEqual(list((d / "frames").glob("*.jpg")), [])


def gate_frames(seq, dt=0.1):
    """frame() and a clock for registration_gate from [(minimap locked?, registration score or None), ...]; the last
    entry repeats. Each frame advances the clock by dt."""
    st = {"i": 0, "t": 0.0}

    def frame():
        mm, score = seq[min(st["i"], len(seq) - 1)]
        st["i"] += 1; st["t"] += dt
        o = types.SimpleNamespace(minimap=types.SimpleNamespace(rect=(43, 72, 161, 196)) if mm else None,
                                  minimap_detail="" if mm else "acquiring rectangle (43, 72, 161, 196) (1/3)")
        return None, o, None if score is None else (1, 0, score)
    return frame, (lambda: st["t"]), st


def old_rule(rec):
    """the gate before 2026-12-02 on the same frames: the first 8, >= 5 confirmed."""
    return sum(r["confirmed"] for r in rec["frames"][:8]) >= 5


NO, YES = (False, None), (True, 1.0)


class TestRegistrationGate(unittest.TestCase):
    """START GATE sampling (2026-12-02): frames taken while the minimap rectangle is still being acquired no longer
    count as 'the map does not match'; the evidence, the count, the threshold and fail-closed are unchanged."""

    def gate(self, seq, dt=0.1):
        frame, clock, st = gate_frames(seq, dt)
        ok, rec = T.registration_gate(frame, 0.80, clock)
        self.assertEqual(ok, rec["ok"]); self.assertEqual(st["i"], len(rec["frames"]))   # every sampled frame is logged
        return ok, rec

    def test_the_usual_start_is_unchanged(self):
        ok, rec = self.gate([NO, NO] + [YES] * 6)                         # the lock's own 2 frames, then 6 confirmed
        self.assertTrue(ok); self.assertTrue(old_rule(rec))
        self.assertEqual((rec["lock_frame"], rec["confirmed"], len(rec["frames"])), (2, 6, 8))

    def test_a_late_minimap_lock_no_longer_refuses_the_correct_map(self):
        ok, rec = self.gate([NO] * 7 + [YES] * 6)                         # HHG II: the rectangle alternated for 7 frames
        self.assertFalse(old_rule(rec))                                   # before: 1 of the first 8 -> refused
        self.assertTrue(ok); self.assertEqual((rec["lock_frame"], rec["confirmed"]), (7, 6))

    def test_the_count_is_still_five_of_six(self):
        low = (True, 0.30)
        ok, rec = self.gate([NO, NO] + [YES] * 4 + [low] * 2)
        self.assertFalse(ok); self.assertIn("confirmed on 4 of the 6", rec["reason"])
        self.assertTrue(self.gate([NO, NO] + [YES] * 5 + [low])[0])

    def test_the_threshold_is_exact(self):
        self.assertFalse(self.gate([NO, NO] + [(True, 0.7996)] * 6)[0])   # logged rounded, judged exactly
        self.assertTrue(self.gate([NO, NO] + [(True, 0.80)] * 5 + [(True, 0.10)])[0])

    def test_another_map_is_refused(self):
        ok, rec = self.gate([NO, NO] + [(True, 0.14)] * 6)                # the highest wrong-map score recorded
        self.assertFalse(ok); self.assertEqual(rec["confirmed"], 0)
        self.assertEqual([r["score"] for r in rec["frames"][2:]], [0.14] * 6)

    def test_a_locked_rectangle_that_never_registers_is_refused(self):
        ok, rec = self.gate([NO] * 3 + [(True, None)] * 6)                # e.g. a scene box locked as the minimap
        self.assertFalse(ok); self.assertEqual((rec["lock_frame"], rec["confirmed"]), (3, 0))

    def test_a_missing_minimap_is_refused_at_the_time_bound(self):
        ok, rec = self.gate([NO])                                         # never a rectangle; 0.1 s per frame
        self.assertFalse(ok); self.assertIsNone(rec["lock_frame"])
        self.assertIn(f"no minimap rectangle locked within {T.GATE_LOCK_WAIT_S:.1f} s", rec["reason"])
        self.assertEqual(len(rec["frames"]), 20)                          # ended at 2.0 s, not later
        self.assertTrue(all(r["detail"].startswith("acquiring rectangle") and r["rect"] is None for r in rec["frames"]))

    def test_a_lock_after_the_time_bound_does_not_count(self):
        self.assertTrue(self.gate([NO] * 19 + [YES] * 6)[0])              # locked on the frame at 2.0 s
        ok, rec = self.gate([NO] * 20 + [YES] * 6)                        # would lock one frame later: never sampled
        self.assertFalse(ok); self.assertEqual(len(rec["frames"]), 20)

    def test_the_sampling_always_ends(self):
        ok, rec = self.gate([NO], dt=0.0)                                 # a clock that does not advance
        self.assertFalse(ok); self.assertEqual(len(rec["frames"]), T.GATE_MAX_FRAMES)
        self.assertIn(f"within {T.GATE_MAX_FRAMES} frames", rec["reason"])

    def test_a_lock_lost_inside_the_window_counts_against_it(self):
        ok, rec = self.gate([NO, NO, YES, YES, NO, NO, YES, YES])
        self.assertFalse(ok); self.assertEqual(rec["confirmed"], 4)

    def test_one_window_no_retry(self):
        ok, rec = self.gate([NO, NO] + [(True, 0.10)] * 6 + [YES] * 30)   # perfect frames AFTER the failed window
        self.assertFalse(ok); self.assertEqual(len(rec["frames"]), 2 + T.GATE_FRAMES)

    def test_whatever_passed_before_still_passes(self):
        """the earlier rule (>= 5 of the first 8 frames) implies the new one for every lock position the engine can
        produce: its automatic rectangle lock needs ACQUIRE_FRAMES identical detections, so the first locked frame is
        never before the third. (With a calibrated 'manual' rectangle the lock is immediate and the new rule - 5 of the
        FIRST 6 - is stricter than the old 5 of 8, never weaker.)"""
        import itertools
        from msbot.perception.minimap import ACQUIRE_FRAMES
        self.assertEqual(ACQUIRE_FRAMES, 3)
        for lock in range(ACQUIRE_FRAMES - 1, 6):
            for tail in itertools.product((YES, (True, 0.1)), repeat=8 - lock):
                seq = [NO] * lock + list(tail) + [(True, 0.1)] * 6
                frame, clock, _ = gate_frames(seq)
                ok, rec = T.registration_gate(frame, 0.80, clock)
                first8 = sum(1 for mm, s in seq[:8] if mm and s is not None and s >= 0.80) >= 5
                if first8:
                    self.assertTrue(ok, (lock, tail))


LAB_V = T.ROOT / "data_lab" / "lab_videos"
HHG2_REFUSED = LAB_V / "batch_20261202-164520_rb8-log-diagnostic.mp4"       # HHG II, the start gate refused live (16:45)
FSOE_PASSED = LAB_V / "batch_20261202-170349_rb8-log-diagnostic.mp4"        # FSoE, the gate passed live (17:03)


def recorded_gate(video, map_id, k0, hide=False):
    """registration_gate with the REAL perception engine and registration on recorded frames (every 2nd video frame
    from k0, 66 ms apart on the gate's clock; a fresh engine and registration, as a session start)."""
    from msbot import capture as C
    from msbot import geometry_catalog as GC
    from msbot.config import ConfigStore
    from msbot.engine import PerceptionEngine
    from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset
    store = ConfigStore(T.ROOT / "data_lab"); prof = store.load_profile(store.load_app()["active_profile"])[0]
    e = GC.Catalog(GC.ROOT).maps[map_id]
    eng = PerceptionEngine(prof); eng.monster_search = False
    reg = RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])
    cap = cv2.VideoCapture(str(video)); cap.set(cv2.CAP_PROP_POS_FRAMES, k0)
    st = {"i": k0, "t": 0.0}

    def frame():
        ok, img = cap.read(); cap.read()                                   # every 2nd frame
        if hide:
            img = img.copy(); img[55:215, 0:240] = 0                       # the minimap window blacked out
        f = C.Frame(img, *C.check_image(img, expect=(800, 600)), st["i"] / 30.0, st["i"], True, "replay")
        st["i"] += 2; st["t"] += 0.066
        o = eng.process(f); off = None
        if o.minimap is not None:
            x1, y1, x2, y2 = (int(v) for v in o.minimap.rect); off = reg(img[y1:y2, x1:x2])
        return f, o, off
    return T.registration_gate(frame, FLOOR_OK, lambda: st["t"])


@unittest.skipUnless(HHG2_REFUSED.exists() and FSOE_PASSED.exists(), "lab videos of 2026-12-02 not available")
class TestRegistrationGateOnRecordedStarts(unittest.TestCase):
    """the real components on the recorded start frames (HHG2_START_GATE_INVESTIGATION.md)."""
    STARTS = range(0, 121, 12)                                              # a start every 0.4 s over the first 4 s

    def test_hhg2_starts_that_were_refused_now_pass_and_nothing_is_lost(self):
        res = [recorded_gate(HHG2_REFUSED, "104040001", k) for k in self.STARTS]
        new, old = sum(ok for ok, _ in res), sum(old_rule(rec) for _, rec in res)
        self.assertTrue(all(ok for ok, rec in res if old_rule(rec)))        # whatever passed before still passes
        self.assertGreaterEqual(new - old, 3, (new, old))                   # the late-lock starts are no longer refused
        self.assertGreaterEqual(new, len(res) - 2, (new, old))
        for ok, rec in res:                                                 # a refusal is explained by its record
            if not ok:
                self.assertTrue(rec["lock_frame"] is None or rec["confirmed"] < T.GATE_NEED, rec["reason"])

    def test_fsoe_starts_are_unchanged(self):
        for k in (0, 45, 90):
            ok, rec = recorded_gate(FSOE_PASSED, "100040000", k)
            self.assertTrue(ok); self.assertTrue(old_rule(rec)); self.assertEqual(rec["lock_frame"], 2)

    def test_another_maps_geometry_is_refused_on_real_frames(self):
        for video, wrong in ((HHG2_REFUSED, "100040000"), (HHG2_REFUSED, "105050000"), (FSOE_PASSED, "104040001")):
            for k in (15, 60, 105):
                ok, rec = recorded_gate(video, wrong, k)
                self.assertFalse(ok, (video.name, wrong, k)); self.assertEqual(rec["confirmed"], 0)
                self.assertLess(max([r["score"] or 0.0 for r in rec["frames"]]), 0.5)

    def test_a_hidden_minimap_is_refused_on_real_frames(self):
        for video, mid in ((HHG2_REFUSED, "104040001"), (FSOE_PASSED, "100040000")):
            for k in (15, 75):
                ok, rec = recorded_gate(video, mid, k, hide=True)
                self.assertFalse(ok, (video.name, k))
                self.assertTrue(rec["lock_frame"] is None or rec["confirmed"] == 0, rec["reason"])


class FakeRb8:
    """an R-B8 Diagnostics stand-in that always 'sees' two monsters (0.3 s old pictures)."""

    def __init__(self, fail=None):
        self.fail, self.calls, self.shown, self.get_frame, self._thread = fail, [], 0, None, None

    def start(self, get_frame, get_map_id, interval_s=0.2, record_dir=None, evidence_every_s=None):
        if self.fail == "start":
            raise RuntimeError("catalog broken")
        self.calls.append("start"); self.get_frame, self.map_id = get_frame, get_map_id()

    def latest(self):
        from rb8.diagnostics import Result
        got = self.get_frame()
        if got is None:
            return None
        return Result(got[1], time.monotonic(), self.map_id, "ok", 27, ("slime", "pig"), {}, 280.0,
                      frame_t=time.monotonic() - 0.3)

    def presented(self, result, now=None):
        self.shown += 1

    def stop(self):
        self.calls.append("stop")
        if self.fail == "stop":
            raise RuntimeError("thread would not stop")


@unittest.skipUnless(REC.exists(), "HHG II recording not available")
class TestRb8LogOnly(unittest.TestCase):
    """--rb8-log (2026-12-02): R-B8 runs beside the session and is LOGGED; its results never reach the session."""

    def run_tool(self, argv, fake):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        seen = []
        real_tick = T_session().SmartPatrolSession.tick

        def tick(ses, obs, offset, monsters, fine=None, *, image=None):
            seen.append((monsters, ses.ctl.cfg.movement_only, ses.ex.cfg.allow_attack))
            return real_tick(ses, obs, offset, monsters, fine, image=image)
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")), \
                mock.patch.object(T_session().SmartPatrolSession, "tick", tick):
            rc = T.main(["--map", "104040001", "--seconds", "3", "--runs-dir", tmp.name] + argv, source=Replay(),
                        confirm=lambda: self.fail("asked in a dry run"), rb8_diag=fake)
        d, = Path(tmp.name).glob("session_*")
        return rc, json.loads((d / "summary.json").read_text()), d, seen

    def test_results_are_logged_and_never_passed_to_the_session(self):
        fake = FakeRb8()
        rc, s, d, seen = self.run_tool(["--rb8-log"], fake)
        self.assertEqual(rc, 0)
        self.assertGreater(len(seen), 5)
        self.assertEqual({m for m, _, _ in seen}, {None})                # the monster source stays None on every tick
        self.assertEqual({(mo, atk) for _, mo, atk in seen}, {(True, False)})   # movement only, attacks off (D58)
        self.assertEqual(fake.calls, ["start", "stop"]); self.assertEqual(fake.map_id, "104040001")
        r = s["rb8_log"]
        self.assertTrue(r["started"]); self.assertIsNone(r["error"]); self.assertFalse(r["thread_alive_after_stop"])
        self.assertEqual(r["logged"], r["ticks"]); self.assertEqual(r["logged"], len(seen))
        self.assertEqual(fake.shown, r["with_picture"])
        self.assertTrue(250 <= r["picture_age_ms"]["median"] <= 400)      # the fake's 0.3 s
        self.assertEqual((r["over_limit_share"], r["unusable_share"], r["limit_ms"]), (0.0, 0.0, 800))
        rows = [json.loads(x) for x in (d / "rb8_log.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), r["logged"]); self.assertEqual({x["boxes"] for x in rows}, {2})

    def test_off_by_default(self):
        fake = FakeRb8()
        rc, s, d, seen = self.run_tool([], fake)
        self.assertEqual(fake.calls, []); self.assertNotIn("rb8_log", s)
        self.assertFalse((d / "rb8_log.jsonl").exists())

    def test_a_failing_diagnostic_never_changes_or_stops_the_session(self):
        for fail in ("start", "stop"):
            fake = FakeRb8(fail)
            rc, s, d, seen = self.run_tool(["--rb8-log"], fake)
            self.assertEqual(rc, 0, fail)
            self.assertGreater(len(seen), 5, fail)                           # the session ran to its normal end
            # (its 3 s end: the loop's end, or the session's own time limit - timing only, see the native variant)
            self.assertIn(s["end"], ("session ended", "session time limit 3 s"), fail)
            self.assertIn(fail if fail == "stop" else "not started", s["rb8_log"]["error"], fail)
            self.assertEqual(s["rb8_log"]["started"], fail == "stop", fail)

    def test_statistics(self):
        rows = [(0.3, "ok", 200.0)] * 90 + [(0.9, "ok", 300.0)] * 6 + [(None, None, None)] * 2 + [(0.2, "no map", 0.0)] * 2
        r = T.rb8_stats(rows, 0.8, 100)
        self.assertEqual((r["logged"], r["with_picture"]), (100, 98))
        self.assertEqual(r["over_limit_share"], 0.06)                        # older than the S6 limit
        self.assertEqual(r["unusable_share"], 0.10)                          # too old, no result, or not an ok status
        self.assertEqual(r["picture_age_ms"]["median"], 300.0)

    def test_the_real_thread_starts_logs_and_stops(self):
        from rb8.diagnostics import DEFAULT_CATALOG
        if not Path(DEFAULT_CATALOG).exists():
            self.skipTest("R-B8 catalog not available")
        rc, s, d, seen = self.run_tool(["--rb8-log"], None)                  # the real rb8.diagnostics.Diagnostics
        r = s["rb8_log"]
        self.assertTrue(r["started"], r); self.assertIsNone(r["error"]); self.assertFalse(r["thread_alive_after_stop"])
        self.assertEqual({m for m, _, _ in seen}, {None})
        self.assertGreater(r["with_picture"], 0)
        self.assertFalse([t for t in threading.enumerate() if t.name == "rb8-diagnostics"])   # really gone
        m, = (d / "rb8").glob("*/metrics.jsonl")
        self.assertTrue(any('"k": "det"' in x for x in m.read_text().splitlines()))
        self.assertTrue((m.parent / "summary.json").exists())               # the Recorder was closed


class NativeRb8(FakeRb8):
    """FakeRb8 with the native-path reporting of the real Diagnostics; `fault_at`: the n-th result brings a fault."""

    def __init__(self, state, reason="", fault_at=None):
        super().__init__(); self.state, self.reason, self.fault_at, self.n, self.fatal = state, reason, fault_at, 0, None

    def latest(self):
        self.n += 1
        if self.fault_at is not None and self.n >= self.fault_at:
            self.fatal = "fault inside native code: exception: access violation reading 0x0000000000001000"
            self.state = "fault"
            return None                                                      # the real detector reports nothing any more
        return super().latest()

    def native_status(self):
        return {"state": self.state, "reason": self.reason, "fatal": self.fatal}


class TestLocatedWalkSwitch(unittest.TestCase):
    """--located-walk (P-10 option (b), 2026-12-03): off by default, product mode only."""

    def test_off_by_default_and_never_with_validate(self):
        self.assertFalse(T.parse([]).located_walk)
        self.assertTrue(T.parse(["--located-walk"]).located_walk)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            T.parse(["--located-walk", "--validate"])


class TestRb8NativeSwitch(unittest.TestCase):
    """--rb8-native: off by default, needs --rb8-log, and has NO effect on the real game window until approved."""

    def test_off_by_default_and_only_with_the_log(self):
        self.assertFalse(T.parse([]).rb8_native); self.assertFalse(T.parse(["--rb8-log"]).rb8_native)
        self.assertTrue(T.parse(["--rb8-log", "--rb8-native"]).rb8_native)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            T.parse(["--rb8-native"])

    def test_the_real_game_window_never_gets_the_native_path_before_approval(self):
        """The ONE switch, changed only by a reviewed commit: approved by the user 2026-12-03 (True). The lock itself is
        pinned with the switch set explicitly; the run's own native authorization is a second, separate condition
        (tests/test_lab_prepared.TestCapabilityAuthorization)."""
        self.assertIs(T.NATIVE_LIVE_APPROVED, True)
        asked, plain, injected = T.parse(["--rb8-log", "--rb8-native"]), T.parse(["--rb8-log"]), object()
        with mock.patch.object(T, "NATIVE_LIVE_APPROVED", False):
            use, note = T.native_allowed(asked, None)                        # source None = the real game window
            self.assertFalse(use); self.assertIn("not approved for sessions on the real game window", note)
            self.assertEqual(T.native_allowed(asked, injected), (True, None))   # injected frames: offline tests / replays
        self.assertEqual(T.native_allowed(plain, None), (False, None)); self.assertEqual(T.native_allowed(plain, injected), (False, None))
        self.assertEqual(T.native_allowed(asked, None), (True, None))


@unittest.skipUnless(REC.exists(), "HHG II recording not available")
class TestRb8NativeLifecycle(TestRb8LogOnly):
    """The session tool around the native path, OFFLINE on recorded frames with isolated stand-ins: which detector it
    builds, a recoverable failure (the session goes on), an unrecoverable fault (the session stops safely)."""

    test_results_are_logged_and_never_passed_to_the_session = test_off_by_default = None       # not repeated here
    test_a_failing_diagnostic_never_changes_or_stops_the_session = test_statistics = None
    test_the_real_thread_starts_logs_and_stops = None

    def run_dry(self, argv, fake):
        """as run_tool; a DRY session must never even build a key-release guard."""
        with mock.patch.object(T, "release_guard", side_effect=AssertionError("guard built in a dry session")):
            return self.run_tool(argv, fake)

    def test_the_detector_is_built_with_native_only_when_asked(self):
        for argv, want in ((["--rb8-log"], False), (["--rb8-log", "--rb8-native"], True)):
            made = []

            class Detector(NativeRb8):
                def __init__(self, catalog, cache, native=False):
                    super().__init__("active" if native else "not requested"); made.append(native); self.error = None

                def load(self):
                    return object()

                def map_profile(self, map_id):
                    return None

            with mock.patch("rb8.diagnostics.Diagnostics", Detector):
                rc, s, d, seen = self.run_dry(argv, None)
            self.assertEqual((rc, made), (0, [want]))
            r = s["rb8_log"]
            self.assertEqual((r["native_requested"], r["native_note"], r["native"]["state"]),
                             (want, None, "active" if want else "not requested"))
            self.assertIsNone(s["native_fault"]); self.assertIsNone(s["release_guard"])

    def test_a_recoverable_native_failure_never_stops_the_session(self):
        fake = NativeRb8("disabled", "native routine refused a call (apply: buffer too small)")
        rc, s, d, seen = self.run_dry(["--rb8-log", "--rb8-native"], fake)
        # the session runs to its 3 s end: the tool's loop end ("session ended") or, when the tick near 3 s lands after
        # the session's own clock (started before the loop's, at the session's construction) passed 3 s, the
        # session's time limit. Which of the two comes first is timing only (more often the second under load).
        self.assertEqual(rc, 0); self.assertIn(s["end"], ("session ended", "session time limit 3 s"))
        self.assertGreater(len(seen), 5)
        self.assertIsNone(s["native_fault"])
        self.assertEqual(s["rb8_log"]["native"]["state"], "disabled")        # ... and the record says why
        self.assertIn("refused a call", s["rb8_log"]["native"]["reason"])
        self.assertEqual(s["rb8_log"]["unusable_share"], 0.0)                # results kept coming (original path)

    def test_an_unrecoverable_native_fault_stops_the_session_safely(self):
        from tools import lab_batch as B
        fake = NativeRb8("active", fault_at=5)
        rc, s, d, seen = self.run_dry(["--rb8-log", "--rb8-native"], fake)
        self.assertEqual(rc, T.NATIVE_FAULT_EXIT)                             # not a normal exit
        self.assertEqual(s["end"], "R-B8 native fault: session stopped")
        self.assertIn("access violation", s["native_fault"]); self.assertEqual(s["rb8_log"]["native"]["state"], "fault")
        self.assertEqual(len(seen), 5)                                        # no decision tick after the fault was known
        self.assertLess(s["seconds"], 2.5)                                    # it did not run on to its 3 s limit
        self.assertEqual(fake.calls, ["start", "stop"])                       # the detector was shut down
        res = dict(session=1, killed=False, end=s["end"], live=False, gate=s["gate"], returncode=rc)
        self.assertIn("safety / unexpected stop", B.stop_reason(res, False, 0))   # a batch would stop here, not go on

    def test_real_detector_real_matcher_offline(self):
        """End to end on recorded frames with the REAL Diagnostics and native matcher (no stand-in): the native path
        runs; an injected recoverable failure keeps the session; an injected fault stops it."""
        from rb8.diagnostics import DEFAULT_CATALOG
        from msbot.perception import native_match as NM
        from tests.test_native_match import HAVE, Lib, access_violation
        if not (Path(DEFAULT_CATALOG).exists() and HAVE):
            self.skipTest("R-B8 catalog / native binary not available")
        from tools import lab_batch as B
        good = NM.NativeNorm()
        refusing = NM.NativeNorm(self_test=False); refusing.lib = Lib(refusing.lib, rb8n2_apply=lambda *a: 3)
        faulty = NM.NativeNorm(self_test=False); faulty.lib = Lib(faulty.lib, rb8n2_apply=access_violation)
        for matcher, rc_want, state in ((good, 0, "active"), (refusing, 0, "disabled"), (faulty, T.NATIVE_FAULT_EXIT, "fault")):
            with self.subTest(state=state), mock.patch.object(NM, "_instance", matcher):
                rc, s, d, seen = self.run_dry(["--rb8-log", "--rb8-native"], None)
                r = s["rb8_log"]
                self.assertEqual((rc, r["native"]["state"]), (rc_want, state))
                if state == "fault":
                    self.assertEqual(s["end"], "R-B8 native fault: session stopped")
                else:                                                         # its time limit or the loop's end: a normal end
                    self.assertTrue(s["end"].startswith(B.NORMAL_ENDS), s["end"])
                self.assertTrue(r["started"]); self.assertFalse(r["thread_alive_after_stop"])
                self.assertFalse([t for t in threading.enumerate() if t.name == "rb8-diagnostics"])
                if state == "active":
                    self.assertGreater(r["native"]["native_maps"], 0); self.assertGreater(r["with_picture"], 0)
                if state == "disabled":
                    self.assertGreater(r["with_picture"], 0)                  # the original path kept producing results
                if state == "fault":
                    self.assertIn("fault inside native code", s["native_fault"])
                rec, = (d / "rb8").glob("*/summary.json")
                self.assertEqual(json.loads(rec.read_text())["native"]["state"], state)


def T_session():
    from msbot.smart_patrol import executor
    return executor


@unittest.skipUnless((MG / "ev_00049.jpg").exists(), "Mushroom Garden recording unavailable")
class TestRecordedRopeApproach(unittest.TestCase):
    def test_visible_rope_matches_its_column_in_the_recorded_image(self):
        from msbot import geometry_catalog as GC
        from msbot.capture import Frame
        from msbot.config import ConfigStore
        from msbot.engine import PerceptionEngine
        from msbot.farm.config import FarmConfig
        from msbot.observation import CaptureStatus
        from msbot.smart_patrol import geograph
        from msbot.smart_patrol.localize import FLOOR_OK, RegistrationOffset
        from msbot.smart_patrol.navigator import Leg
        from msbot.smart_patrol.rope_screen import entry_hit

        store = ConfigStore(T.ROOT / "data_lab")
        entry = GC.Catalog(GC.ROOT).maps["104030001"]
        path = GC.ROOT / entry["json"]
        rope = geograph.build(geograph.load(path))["ropes"][4]
        leg = Leg(4, rope["x"], "up", rope["bottom_platform"], rope["top_platform"], "jump_up")
        img = cv2.imread(str(MG / "ev_00663.jpg"))
        with mock.patch.dict("os.environ", MSBOT_LAB="1", MSBOT_TEST_800X600="1"):
            engine = PerceptionEngine(store.load_profile(store.load_app()["active_profile"])[0])
            engine.monster_search = False
            for i in range(8):  # same minimap acquisition warm-up as the session tool
                obs = engine.process(Frame(img, CaptureStatus.OK, "", time.monotonic(), i, True, "recording"))
        self.assertIsNotNone(obs.minimap)
        x1, y1, x2, y2 = obs.minimap.rect
        offset = RegistrationOffset(path, GC.ROOT / entry["png"])(img[y1:y2, x1:x2])
        self.assertGreaterEqual(offset[2], FLOOR_OK)
        hit = entry_hit(img, obs, offset, leg, FarmConfig().screen_px_per_minimap_px)
        self.assertIsNotNone(hit)
        # Manually read at the exposed shaft above the foliage in the 800x600 frame.
        self.assertAlmostEqual(hit.x, 291, delta=2)

    def test_same_frame_screen_measurement_through_the_dry_tool(self):
        from msbot.capture import Frame
        from msbot.observation import CaptureStatus
        from msbot.smart_patrol.controller import Controller
        from msbot.smart_patrol.navigator import Leg

        # Recorded bottom entrance. Seed the preceding scan and approach, since
        # recorded human play cannot react to the dry keyboard's decisions.
        def approach(*args):
            ctl = Controller(*args)
            self.assertTrue(ctl.cfg.validate_transitions)
            r = ctl.world.links[4]
            ctl.platform = r["bottom_platform"]
            ctl.nav.arrive(ctl.platform)
            ctl.loc.gaps.extend([5.1] * 30)
            ctl.mode = "TRAVEL"
            ctl.mode_t = time.monotonic()
            ctl.leg = Leg(4, r["x"], "up", ctl.platform, r["top_platform"], "jump_up")
            return ctl

        # Eight registration frames, two platform confirmations and one decision.
        img = cv2.imread(str(MG / "ev_00049.jpg"))
        seq = iter(range(11))
        def grab():
            i = next(seq, None)
            if i is None:
                raise KeyboardInterrupt
            return Frame(img, CaptureStatus.OK, "", time.monotonic(), i, True, "recording")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("msbot.smart_patrol.controller.Controller", side_effect=approach), \
                mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            rc = T.main(["--jump-grab", "--validate"], source=types.SimpleNamespace(grab=grab), runs_dir=Path(tmp))
            self.assertEqual(rc, 0)
            run, = Path(tmp).glob("session_*")
            self.assertFalse(json.loads((run / "summary.json").read_text())["live"])
            self.assertEqual(json.loads((run / "summary.json").read_text())["mode"], "validate")
            rows = [json.loads(line) for line in (run / "session.jsonl").read_text().splitlines()]
            checked = [r for r in rows if r.get("screen_rope")]
            # rope 4 hangs visibly at screen x ~406 in this frame (inspected: registration_visual/MG_ev00049_rope4_zoom.png).
            # Before the registration x correction (2026-11-30) the coarse centre was 32 px off (dx 2 instead of ~0)
            # and this measurement was None (leg abandoned); the abandon-on-miss path is covered by the Stage 2
            # hidden-rope tests.
            self.assertEqual([r["screen_rope"]["rope"] for r in checked], [4])
            self.assertAlmostEqual(checked[0]["screen_rope"]["x"], 406, delta=2)
            self.assertEqual(checked[0]["loc"][:2], ["PLATFORM", 0])
            self.assertNotEqual(checked[0]["recovered"], "abandoned")
            self.assertIsNone(checked[0]["level_change"])

    def test_product_mode_is_the_default_and_strict_validation_is_optional(self):
        """D70: supervised product testing runs in recovery (product) mode; --validate is an optional technical test."""
        from msbot.capture import Frame
        from msbot.observation import CaptureStatus
        from msbot.smart_patrol.controller import Controller

        img = cv2.imread(str(MG / "ev_00049.jpg"))
        for argv, strict in (([], False), (["--validate"], True)):
            made = []
            def build(*args):
                made.append(Controller(*args)); return made[-1]
            seq = iter(range(10))
            def grab():
                i = next(seq, None)
                if i is None:
                    raise KeyboardInterrupt
                return Frame(img, CaptureStatus.OK, "", time.monotonic(), i, True, "recording")
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch("msbot.smart_patrol.controller.Controller", side_effect=build), \
                    mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
                self.assertEqual(T.main(argv, source=types.SimpleNamespace(grab=grab), runs_dir=Path(tmp)), 0)
                run, = Path(tmp).glob("session_*")
                summary = json.loads((run / "summary.json").read_text())
            self.assertEqual(made[0].cfg.validate_transitions, strict)
            self.assertTrue(made[0].cfg.recovery)
            self.assertEqual(summary["mode"], "validate" if strict else "product")
            self.assertFalse(summary["live"])                                 # DRY: no --input, no key sent
            self.assertIn("events", summary)


if __name__ == "__main__":
    unittest.main()
