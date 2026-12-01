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
        self.assertIn("outside a lab batch", self.gate(no, ok, {"CLAUDECODE": "1"}, True))         # B1
        self.assertIn("not an interactive console", self.gate(no, ok, {}, False))
        for child in ({"MSBOT_LAB_BATCH": "1"}, {"MSBOT_LAB_BATCH": "1", "CLAUDECODE": "1"}):
            self.assertIn("no proof", self.gate(no, ok, child, False, lambda *a: "no proof"))       # I-2
            seen = []
            self.assertIsNone(self.gate(lambda: "YES", ok, child, False, lambda *a: seen.append(a), parent_pid=4242))
            self.assertEqual(seen[0], ("104030001", 60.0, 4242))          # map, session seconds, its parent (runner)
            self.assertEqual(self.gate(lambda: "YES", lambda h: "not the lab", child, False, lambda *a: None),
                             "not the lab")                            # a proven batch never skips a gate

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
