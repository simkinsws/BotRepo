"""tools/lab_batch.py OFFLINE: real child processes of a STUB session (tests/lab_batch_stub.py; no game, no keys) and a
fake key release. Checks the independent supervisor: hard kill, key release after every session (crash and kill
included), the batch stop rules, the one typed YES, the hang-start stop request, caps, report and GIFs."""
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from tools import lab_batch as B
from tools import lab_grant as G

STUB = [sys.executable, str(Path(__file__).resolve().parent / "lab_batch_stub.py")]


class Run:
    def __init__(self, tc, mode, argv, confirm=lambda: "YES", **kw):
        tmp = tempfile.TemporaryDirectory(); tc.addCleanup(tmp.cleanup)
        self.released = []
        with mock.patch.dict(os.environ, {"STUB_MODE": mode, "CLAUDECODE": ""}):     # the operator's own terminal
            self.rc = B.main(["--map", "100040000", "--out", tmp.name, "--seed", "1"] + argv, child=STUB,
                             release_fn=lambda: self.released.append(time.monotonic()), confirm=confirm,
                             kill_grace=1.0, poll_s=0.05, **kw)
        self.bdir = next(Path(tmp.name).glob("batch_*"))
        self.batch = json.loads((self.bdir / "batch.json").read_text())
        self.report = (self.bdir / "report.md").read_text(encoding="utf-8")


SHORT = ["--min-seconds", "0.8", "--max-seconds", "1.0", "--hang-share", "0"]


class TestBatch(unittest.TestCase):
    def test_dry_batch_runs_all_sessions_and_never_releases_or_asks(self):
        r = Run(self, "normal", ["--sessions", "3"] + SHORT, confirm=lambda: self.fail("asked in a dry batch"))
        self.assertEqual(r.rc, 0)
        self.assertEqual(len(r.batch["sessions"]), 3); self.assertIsNone(r.batch["stopped"])
        self.assertEqual(r.released, [])                                  # DRY: no keys -> nothing to release
        self.assertTrue(all(s["end"].startswith("session time limit") for s in r.batch["sessions"]))
        self.assertTrue(all(s["gif"] and Path(s["gif"]).exists() for s in r.batch["sessions"]))   # REAL-frame GIFs
        self.assertIn("| 1 | open ground |", r.report)

    def test_input_needs_one_typed_yes_for_the_whole_batch(self):
        r = Run(self, "normal", ["--sessions", "2", "--input"] + SHORT)
        sessions = r.batch["sessions"]
        self.assertEqual(len(sessions), 2)
        for s in sessions:                                                  # the YES was passed on to every session
            self.assertEqual(json.loads((Path(s["folder"]) / "summary.json").read_text())["stub_stdin"], "YES")
        self.assertEqual(len(r.released), 2)                                # a release after EVERY session
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)  # not confirmed: nothing starts
        spawned = []
        with mock.patch.dict(os.environ, {"CLAUDECODE": ""}):              # the operator's terminal
            rc = B.main(["--map", "100040000", "--out", tmp.name, "--input"] + SHORT, confirm=lambda: "yes", child=STUB,
                        spawn_fn=lambda cmd, yes: spawned.append(cmd), release_fn=lambda: None)
        self.assertEqual((rc, spawned, list(Path(tmp.name).iterdir())), (3, [], []))

    def test_hard_kill_and_release_when_the_child_hangs(self):
        t = time.monotonic()
        r = Run(self, "hang", ["--sessions", "3", "--input"] + SHORT)
        self.assertLess(time.monotonic() - t, 8.0)
        self.assertEqual(len(r.batch["sessions"]), 1)
        self.assertTrue(r.batch["sessions"][0]["killed"])
        self.assertIn("killed at the hard limit", r.batch["stopped"])
        self.assertEqual(len(r.released), 1)

    def test_crash_stops_the_batch_after_a_release(self):
        r = Run(self, "crash", ["--sessions", "3", "--input"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("no summary", r.batch["stopped"])
        self.assertEqual(len(r.released), 1)

    def test_a_safety_stop_ends_the_batch(self):
        r = Run(self, "lost", ["--sessions", "3"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("character lost", r.batch["stopped"])

    def test_a_refused_input_gate_ends_the_batch(self):
        r = Run(self, "refused", ["--sessions", "3", "--input"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("gate refused", r.batch["stopped"])

    def test_two_sessions_in_a_row_without_localization_end_the_batch(self):
        r = Run(self, "unlocalized", ["--sessions", "5"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 2)
        self.assertEqual(r.batch["stopped"], "two sessions in a row without localization")

    def test_stop_file_ends_the_running_session_normally_and_the_batch(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        def drop():
            for _ in range(100):
                b = list(Path(tmp.name).glob("batch_*"))
                if b and list(b[0].glob("s01")):
                    (b[0] / "STOP").touch(); return
                time.sleep(0.02)
        threading.Thread(target=drop, daemon=True).start()
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
            B.main(["--map", "100040000", "--out", tmp.name, "--sessions", "3", "--min-seconds", "5", "--max-seconds",
                    "5", "--hang-share", "0"], child=STUB, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
        batch = json.loads(next(Path(tmp.name).glob("batch_*/batch.json")).read_text())
        self.assertEqual(len(batch["sessions"]), 1)
        self.assertEqual(batch["sessions"][0]["end"], "stop request")
        self.assertEqual(batch["stopped"], "operator STOP file")

    def test_hang_share_ends_a_session_while_on_the_rope(self):
        r = Run(self, "climb", ["--sessions", "1", "--min-seconds", "3", "--max-seconds", "3", "--hang-share", "1"])
        s = r.batch["sessions"][0]
        self.assertEqual(s["end"], "stop request"); self.assertTrue(s["hang_requested"])

    def grant(self, **kw):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "grant.json"
        with mock.patch.dict(os.environ, {"MSBOT_LAB_GRANT_FILE": str(p)}):
            G.main(["--quote", "test approval", "--map", "100040000"] + kw.get("argv", []))
        if "edit" in kw:
            g = json.loads(p.read_text()); g.update(kw["edit"]); p.write_text(json.dumps(g))
        return p

    def agent_batch(self, grant_file, argv=("--sessions", "2")):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        spawned = []
        env = {"CLAUDECODE": "1", "STUB_MODE": "normal", "MSBOT_LAB_GRANT_FILE": str(grant_file)}
        with mock.patch.dict(os.environ, env):
            rc = B.main(["--map", "100040000", "--out", tmp.name, "--input", *argv] + SHORT, child=STUB,
                        confirm=lambda: self.fail("an agent batch never asks: the grant is the approval"),
                        release_fn=lambda: spawned.append("release"), kill_grace=1.0, poll_s=0.05)
        return rc, spawned, tmp.name

    def test_agent_started_input_needs_a_valid_lab_grant(self):
        missing = Path(tempfile.gettempdir()) / "no_such_grant_xyz.json"
        for bad in (missing, self.grant(edit={"expires_at": 0}), self.grant(edit={"maps": ["105050000"]}),
                    self.grant(edit={"quote": ""}), self.grant(argv=["--sessions", "1"])):     # 2 sessions > 1 granted
            rc, spawned, out = self.agent_batch(bad)
            self.assertEqual((rc, spawned, list(Path(out).iterdir())), (4, [], []), bad)
        rc, released, out = self.agent_batch(self.grant())                 # a valid grant: runs, no question asked
        batch = json.loads(next(Path(out).glob("batch_*/batch.json")).read_text())
        self.assertEqual((rc, len(batch["sessions"]), released), (0, 2, ["release", "release"]))
        for s in batch["sessions"]:                                         # children know they run under the batch
            self.assertEqual(json.loads((Path(s["folder"]) / "summary.json").read_text())["lab_batch_env"], "1")

    def test_caps(self):
        a = B.parse(["--map", "1", "--sessions", "99", "--max-seconds", "999", "--total-minutes", "999"])
        self.assertEqual((a.sessions, a.max_seconds, a.total_minutes), (B.MAX_SESSIONS, B.MAX_SECONDS, B.MAX_TOTAL_MIN))

    def test_total_time_cap(self):
        r = Run(self, "normal", ["--sessions", "5", "--total-minutes", "0.04"] + SHORT)    # 2.4 s
        self.assertEqual(r.batch["stopped"], "total time cap")
        self.assertLess(len(r.batch["sessions"]), 5)


class TestReviewGif(unittest.TestCase):
    """make_gif on SYNTHETIC frames (no recording needed): phone-sized (<= 1.5 MB) and the label on every frame."""

    def session(self, n, noise):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        d = Path(tmp.name); (d / "frames").mkdir()
        rng = random.Random(7)
        for i in range(n):
            if noise:                                   # worst case: every pixel changes in every frame
                im = Image.frombytes("RGB", (400, 300), rng.randbytes(400 * 300 * 3))
            else:                                       # a still scene with one moving 'character'
                im = Image.linear_gradient("L").resize((400, 300)).convert("RGB")
                ImageDraw.Draw(im).rectangle([10 + 8 * i, 150, 40 + 8 * i, 200], fill=(200, 40, 40))
            im.save(d / "frames" / f"frame_{0.11 + 0.55 * i:07.2f}.jpg", quality=90)
        return d

    def test_size_bound_and_label_on_every_frame(self):
        self.assertLessEqual(B.GIF_MAX_BYTES, 1_500_000)
        for n, noise in ((40, False), (30, True)):
            d = self.session(n, noise)
            out = B.make_gif(d, d / "review.gif", "s01 test")
            self.assertLessEqual(out.stat().st_size, 1_500_000, (n, noise))
            with Image.open(out) as g:
                if noise:                               # thinned until it fits, never empty
                    self.assertTrue(1 <= g.n_frames < n)
                else:                                   # only the changes are stored: every frame kept
                    self.assertEqual(g.n_frames, n)
                bands = []
                for i in range(g.n_frames):
                    g.seek(i); band = g.convert("RGB").crop((0, 0, g.width, 15))
                    self.assertIn(B.LABEL_FG, {c for _, c in band.getcolors(g.width * 15)}, (noise, i))
                    bands.append(band.tobytes())
            if len(bands) > 1:
                self.assertNotEqual(bands[0], bands[-1])     # each frame's own session time
        self.assertIsNone(B.make_gif(Path(tempfile.gettempdir()) / "no_such_session_xyz", None, "x"))


class TestStartKind(unittest.TestCase):
    def test_classification_from_the_first_decisions(self):
        mk = lambda st, kind, why="": dict(t=0.1, state=st, loc=[kind, None, None, None, None, ""], reason=why)   # noqa: E731
        self.assertEqual(B.start_kind([mk("SEARCH", "PLATFORM")]), "open ground")
        self.assertEqual(B.start_kind([mk("PAUSED", "UNCERTAIN"), mk("SEARCH", "PLATFORM")]), "edge / between surfaces")
        self.assertEqual(B.start_kind([mk("PAUSED", "ROPE"), mk("RECOVER", "ROPE", "start-up descent attempt (1.0 s, "
                                       "bounded; downward response observed)")]), "on a rope (descent attempt answered)")
        self.assertEqual(B.start_kind([]), "not localized")


if __name__ == "__main__":
    unittest.main()
