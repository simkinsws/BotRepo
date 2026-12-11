"""tools/lab_batch.py OFFLINE: real child processes of a STUB session (tests/lab_batch_stub.py; no game, no keys) and a
fake key release. The independent supervisor (hard kill, key release after every session and on the runner's own
failure, batch stop rules), authorization (the operator's interactive YES, or a valid lab grant for anything else:
expiry, revocation, map, bounds, input), the hang-start stop request, caps, evidence (report, child log, GIFs) and the
start classification on REAL session logs."""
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


from tools import lab_batch as B
from tools import lab_grant as G

STUB = [sys.executable, str(Path(__file__).resolve().parent / "lab_batch_stub.py")]
OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
SHORT = ["--min-seconds", "0.8", "--max-seconds", "1.0", "--hang-share", "0"]


def tmpdir(tc):
    t = tempfile.TemporaryDirectory(); tc.addCleanup(t.cleanup)
    return Path(t.name)


def batch_of(out):
    return json.loads(next(Path(out).glob("batch_*/batch.json")).read_text())


_TMP = tempfile.TemporaryDirectory()
_PATCHES = [mock.patch.object(G, "OPERATOR_FILE", Path(_TMP.name) / "lab_operator_batch.json"),
            mock.patch.object(G, "GRANT_FILE", Path(_TMP.name) / "lab_authorization.json"),
            mock.patch.object(G, "operator_console", return_value=True)]   # default: the operator's console;
#                                                         granted (agent) batches below patch it to False


def setUpModule():                                  # no test ever touches the real data_lab grant / operator record
    for p in _PATCHES:
        p.start()


def tearDownModule():
    for p in _PATCHES:
        p.stop()
    _TMP.cleanup()


class Run:
    """the OPERATOR path: an interactive terminal, not started by an agent."""

    def __init__(self, tc, mode, argv, confirm=lambda: "YES", **kw):
        out = tmpdir(tc)
        self.released = []
        with mock.patch.dict(os.environ, {"STUB_MODE": mode, "CLAUDECODE": ""}):
            self.rc = B.main(["--map", "100040000", "--out", str(out), "--seed", "1"] + argv, child=STUB,
                             release_fn=lambda: self.released.append(time.monotonic()), confirm=confirm,
                             kill_grace=1.0, poll_s=0.05, **kw)
        self.bdir = next(out.glob("batch_*"))
        self.batch = json.loads((self.bdir / "batch.json").read_text())
        self.report = (self.bdir / "report.md").read_text(encoding="utf-8")


class TestOperatorBatch(unittest.TestCase):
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
        for s in r.batch["sessions"]:                                       # the YES was passed on to every session
            self.assertEqual(json.loads((Path(s["folder"]) / "summary.json").read_text())["stub_stdin"], "YES")
        self.assertEqual(len(r.released), 3)                                # once at the start + after EVERY session
        out, spawned = tmpdir(self), []
        with mock.patch.dict(os.environ, {"CLAUDECODE": ""}):              # not confirmed: nothing starts
            rc = B.main(["--map", "100040000", "--out", str(out), "--input"] + SHORT, confirm=lambda: "yes", child=STUB,
                        spawn_fn=lambda cmd, yes: spawned.append(cmd), release_fn=lambda: None)
        self.assertEqual((rc, spawned, list(out.iterdir())), (3, [], []))

    def test_hard_kill_and_release_when_the_child_hangs(self):
        t = time.monotonic()
        r = Run(self, "hang", ["--sessions", "3", "--input"] + SHORT)
        self.assertLess(time.monotonic() - t, 8.0)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertTrue(r.batch["sessions"][0]["killed"])
        self.assertIn("killed at the hard limit", r.batch["stopped"])
        self.assertEqual(len(r.released), 2)                                # start + after the kill

    def test_crash_stops_the_batch_after_a_release_and_keeps_the_childs_output(self):
        r = Run(self, "crash", ["--sessions", "3", "--input"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("no summary", r.batch["stopped"])
        self.assertEqual(len(r.released), 2)
        self.assertIn("stub crash", (r.bdir / "s01" / "child.log").read_text())

    def test_a_safety_stop_ends_the_batch_but_the_test_climb_cap_does_not(self):
        r = Run(self, "lost", ["--sessions", "3"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("character lost", r.batch["stopped"])
        r = Run(self, "climbcap", ["--sessions", "2"] + SHORT)
        self.assertEqual((len(r.batch["sessions"]), r.batch["stopped"]), (2, None))

    def test_notify_flag_sends_one_path_free_blocker_message_on_a_safety_stop_only(self):
        from tools import lab_notify as N
        calls = []
        push = lambda t, title, msg, priority="urgent", wait=False: calls.append((title, msg)) or (True, "HTTP 200")
        with mock.patch.object(N, "STATE", tmpdir(self) / "s.json"), mock.patch.object(N, "LOG", tmpdir(self) / "n.log"),                 mock.patch.object(N, "topic", return_value="test-channel-0123456789"):
            Run(self, "lost", ["--sessions", "2", "--notify"] + SHORT, notify_push=push)
            Run(self, "normal", ["--sessions", "1", "--notify"] + SHORT, notify_push=push)     # normal end: nothing
            Run(self, "lost", ["--sessions", "1"] + SHORT, notify_push=push)                  # no --notify: nothing
        self.assertEqual(len(calls), 1)
        self.assertIn("safety / unexpected stop", calls[0][1]); self.assertNotIn(":\\", calls[0][1])

    def test_a_refused_input_gate_ends_the_batch(self):
        r = Run(self, "refused", ["--sessions", "3", "--input"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 1); self.assertIn("gate refused", r.batch["stopped"])

    def test_two_sessions_in_a_row_without_calibration_end_the_batch(self):
        r = Run(self, "unlocalized", ["--sessions", "5"] + SHORT)
        self.assertEqual(len(r.batch["sessions"]), 2)
        self.assertEqual(r.batch["stopped"], "two sessions in a row without calibration")

    def test_stop_file_ends_the_running_session_normally_and_the_batch(self):
        out = tmpdir(self)
        def drop():
            for _ in range(200):
                b = list(out.glob("batch_*"))
                if b and list(b[0].glob("s01/session_*")):
                    (b[0] / "STOP").touch(); return
                time.sleep(0.02)
        threading.Thread(target=drop, daemon=True).start()
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
            B.main(["--map", "100040000", "--out", str(out), "--sessions", "3", "--min-seconds", "5", "--max-seconds",
                    "5", "--hang-share", "0"], child=STUB, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05,
                   )
        batch = batch_of(out)
        self.assertEqual(len(batch["sessions"]), 1)
        self.assertEqual(batch["sessions"][0]["end"], "stop request")
        self.assertEqual(batch["stopped"], "operator STOP file")

    def test_hang_share_ends_a_session_while_on_the_rope(self):
        r = Run(self, "climb", ["--sessions", "1", "--min-seconds", "3", "--max-seconds", "3", "--hang-share", "1"])
        s = r.batch["sessions"][0]
        self.assertEqual(s["end"], "stop request"); self.assertTrue(s["hang_requested"])

    def test_a_runner_failure_stops_the_running_session_and_releases_the_keys(self):
        out, procs, released = tmpdir(self), [], []
        def spawn(cmd, yes):
            p = B.spawn(cmd, yes); procs.append(p); return p
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}), \
                mock.patch.object(B.RopeWatch, "__call__", side_effect=RuntimeError("runner bug")):
            with self.assertRaises(RuntimeError):
                B.main(["--map", "100040000", "--out", str(out), "--input", "--sessions", "2", "--min-seconds", "8",
                        "--max-seconds", "8", "--hang-share", "1"], child=STUB, spawn_fn=spawn, confirm=lambda: "YES",
                       release_fn=lambda: released.append(1), kill_grace=1.0, poll_s=0.05)
        self.assertEqual(len(procs), 1); self.assertIsNotNone(procs[0].poll())      # not left running behind
        self.assertEqual(len(released), 2)                                  # start + the failure path
        batch = batch_of(out)
        self.assertIn("runner stopped", batch["stopped"])
        s, = Path(out).glob("batch_*/s01/session_*")
        self.assertEqual(json.loads((s / "summary.json").read_text())["end"], "stop request")   # its NORMAL end first

    def test_caps(self):
        a = B.parse(["--map", "1", "--sessions", "99", "--max-seconds", "999", "--total-minutes", "999"])
        self.assertEqual((a.sessions, a.max_seconds, a.total_minutes), (B.MAX_SESSIONS, B.MAX_SECONDS, B.MAX_TOTAL_MIN))

    def test_rb8_log_is_off_by_default_and_passed_to_every_session(self):
        """--rb8-log (2026-12-02): the log-only R-B8 diagnostic of the session tool; nothing else changes."""
        for argv, want in (([], False), (["--rb8-log"], True)):
            out, cmds = tmpdir(self), []
            def spawn(cmd, yes):
                cmds.append(list(cmd))
                return B.spawn([c for c in cmd if c != "--rb8-log"], yes)      # the stub session has no such option
            with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
                B.main(["--map", "100040000", "--out", str(out), "--sessions", "2"] + SHORT + argv, child=STUB,
                       spawn_fn=spawn, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
            self.assertEqual(len(cmds), 2)
            self.assertEqual([("--rb8-log" in c) for c in cmds], [want, want])
            self.assertNotIn("--input", cmds[0])                                # a dry batch stays dry

    def test_located_walk_is_off_by_default_and_passed_to_every_session(self):
        """--located-walk (P-10 option (b), 2026-12-03): only a pass-through; movement, no new capability."""
        self.assertFalse(B.parse(["--map", "1"]).located_walk)
        for argv, want in (([], False), (["--located-walk"], True)):
            out, cmds = tmpdir(self), []
            def spawn(cmd, yes):
                cmds.append(list(cmd))
                return B.spawn([c for c in cmd if c != "--located-walk"], yes)  # the stub session has no such option
            with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
                B.main(["--map", "100040000", "--out", str(out), "--sessions", "2"] + SHORT + argv, child=STUB,
                       spawn_fn=spawn, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
            self.assertEqual([("--located-walk" in c) for c in cmds], [want, want])
            self.assertNotIn("--input", cmds[0])                                # a dry batch stays dry

    def test_rb8_native_is_off_by_default_needs_the_log_and_is_passed_to_every_session(self):
        """--rb8-native (2026-12-02): only a pass-through; the session tool decides (and refuses it on the real game
        window until the native path is approved there)."""
        self.assertFalse(B.parse(["--map", "1"]).rb8_native); self.assertFalse(B.parse(["--map", "1", "--rb8-log"]).rb8_native)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            B.parse(["--map", "1", "--rb8-native"])                         # never without the log-only diagnostic
        for argv, want in ((["--rb8-log"], False), (["--rb8-log", "--rb8-native"], True)):
            out, cmds = tmpdir(self), []
            def spawn(cmd, yes):
                cmds.append(list(cmd))
                return B.spawn([c for c in cmd if c not in ("--rb8-log", "--rb8-native")], yes)   # the stub has neither
            with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
                B.main(["--map", "100040000", "--out", str(out), "--sessions", "2"] + SHORT + argv, child=STUB,
                       spawn_fn=spawn, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
            self.assertEqual([("--rb8-native" in c, "--rb8-log" in c) for c in cmds], [(want, True), (want, True)])
            self.assertNotIn("--input", cmds[0])

    def test_a_native_fault_stop_ends_the_batch_and_the_keys_are_released(self):
        """An unrecoverable native fault is never followed by another session."""
        r = Run(self, "nativefault", ["--sessions", "3", "--input"] + SHORT)
        self.assertEqual(r.rc, 1); self.assertEqual(len(r.batch["sessions"]), 1)
        self.assertIn("safety / unexpected stop: R-B8 native fault", r.batch["stopped"])
        self.assertEqual(r.batch["sessions"][0]["returncode"], 5)
        self.assertEqual(len(r.released), 2)                                 # at the start and after that session

    def test_total_time_cap(self):
        r = Run(self, "normal", ["--sessions", "5", "--total-minutes", "0.04"] + SHORT)    # 2.4 s
        self.assertEqual(r.batch["stopped"], "total time cap")
        self.assertLess(len(r.batch["sessions"]), 5)

    def test_one_continuous_video_per_batch_with_its_milestone(self):
        from tools import lab_video as LV
        calls = []
        with mock.patch.object(LV, "start", side_effect=lambda bdir, ms, tm, pid: calls.append(("start", ms, pid)) or {"h": 1}), \
                mock.patch.object(LV, "stop", side_effect=lambda h: calls.append(("stop", h))):
            r = Run(self, "normal", ["--sessions", "2", "--video", "--milestone", "m-test"] + SHORT)
        self.assertEqual(r.rc, 0)
        self.assertEqual(calls, [("start", "m-test", os.getpid()), ("stop", {"h": 1})])
        with mock.patch.object(LV, "start", return_value="retention limits"), mock.patch.object(LV, "stop") as stop:
            r = Run(self, "normal", ["--sessions", "1", "--video"] + SHORT)     # no video possible: the batch still runs
        self.assertEqual(r.rc, 0); stop.assert_not_called()

    def test_released_keys_come_from_the_executor_configuration(self):
        from msbot.smart_patrol.executor import ExecConfig
        c = ExecConfig()
        self.assertTrue({c.key_left, c.key_right, c.key_up, c.key_down, c.key_jump, c.key_attack} <= set(B.bot_keys()))
        self.assertEqual(B.bot_keys(["a", "end"]), sorted({c.key_left, c.key_right, c.key_up, c.key_down, c.key_jump,
                                                           c.key_attack, "a", "end"}))   # a given list: never re-read

    def test_the_release_list_is_resolved_once_and_used_unchanged_by_the_supervisor_and_every_session(self):
        """0.1.6 C2, pre-flip item 1: the batch resolves its release list ONCE, before anything else. Every supervisor
        release (start, after each session, the end) and every session (--release-keys, its guard's list) get that
        same list, even when the data folder would give another one later (a combat skill / MP potion key named only
        after the batch started). The REAL default release path, with a recording stand-in for the keyboard."""
        first = ["a", "alt", "ctrl", "delete", "down", "end", "left", "right", "up"]
        later = ["alt", "ctrl", "down", "left", "right", "s", "up"]
        resolved, ups = [], []

        def resolve(*a, **kw):
            resolved.append(a); return list(first if len(resolved) == 1 else later)

        class Keyboard:                                                # no OS key: key-ups recorded per release
            def __init__(self):
                ups.append([])

            def up(self, k):
                ups[-1].append(k)
        out = tmpdir(self)
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}), \
                mock.patch.object(B, "bot_keys", side_effect=resolve), \
                mock.patch("msbot.farm.input.Win32Keyboard", Keyboard):
            rc = B.main(["--map", "100040000", "--out", str(out), "--input", "--sessions", "2"] + SHORT, child=STUB,
                        confirm=lambda: "YES", kill_grace=1.0, poll_s=0.05)    # release_fn: the default one
        self.assertEqual(rc, 0)
        self.assertEqual(resolved, [()])                               # resolved once, and never again
        self.assertEqual(ups, [first, first, first])                   # start + after each of the 2 sessions
        batch = batch_of(out)
        self.assertEqual(batch["release_keys"], first)
        self.assertEqual(batch["release_list_source"], "lab configuration (resolved at the batch start)")
        got = [json.loads((Path(s["folder"]) / "summary.json").read_text())["release_keys"] for s in batch["sessions"]]
        self.assertEqual(got, [",".join(first)] * 2)                   # every session gets the same list

    def test_a_release_list_that_falls_back_to_the_base_keys_is_recorded_as_such(self):
        """review MINOR-2: when the lab's list cannot be read at the batch's start, the batch keeps the executor's keys
        (never fewer, as before) and says so in batch.json AND in the report, with the error - never silently."""
        base = B.bot_keys([])                                          # the executor's keys alone
        with mock.patch("msbot.smart_patrol.session_keys.release_keys_lab", side_effect=OSError("disk")):
            r = Run(self, "normal", ["--sessions", "1"] + SHORT)
        self.assertEqual(r.rc, 0)
        self.assertEqual(r.batch["release_keys"], base)
        self.assertEqual(r.batch["release_list_source"], "fallback: base keys only (OSError: disk)")
        self.assertIn(f"Key-release list (fallback: base keys only (OSError: disk)): {', '.join(base)}", r.report)
        got = json.loads((Path(r.batch["sessions"][0]["folder"]) / "summary.json").read_text())["release_keys"]
        self.assertEqual(got, ",".join(base))                          # the session got the same (base) list


class TestBatchSessionProof(unittest.TestCase):
    """a non-interactive lab batch SESSION sends input only with the user's grant (input) or a live operator-confirmed
    batch whose runner is its parent (re-review 2026-12-01, I-2)."""

    def test_operator_record_lifecycle_and_check(self):
        seen = {}
        def watch():
            for _ in range(400):
                if G.OPERATOR_FILE.exists():
                    seen.update(json.loads(G.OPERATOR_FILE.read_text())); return
                time.sleep(0.01)
        threading.Thread(target=watch, daemon=True).start()
        Run(self, "normal", ["--sessions", "2", "--input"] + SHORT)
        self.assertEqual(seen.get("pid"), os.getpid())                     # the live runner, while it ran ...
        self.assertFalse(G.OPERATOR_FILE.exists())                          # ... and gone afterwards
        alive = lambda pid: pid == os.getpid()                              # noqa: E731
        G.write_operator_batch("100040000", 60.0, 5.0, os.getpid())
        try:
            self.assertIsNone(G.check_batch_session("100040000", 60.0, os.getpid(), alive))
            for m, s, pp, al in (("100040000", 60.0, 4242, alive),          # not its parent
                                 ("100040000", 60.0, os.getpid(), lambda pid: False),   # runner gone
                                 ("105050000", 60.0, os.getpid(), alive),    # another map
                                 ("100040000", 61.0, os.getpid(), alive),    # longer session than the batch allows
                                 ("100040000", 60.0, None, alive)):          # no parent given
                self.assertIsNotNone(G.check_batch_session(m, s, pp, al), (m, s, pp))
            self.assertIsNotNone(G.check_batch_session("100040000", 60.0, os.getpid(), alive, now=time.time() + 9999))
        finally:
            G.clear_operator_batch(os.getpid())
        self.assertIsNotNone(G.check_batch_session("100040000", 60.0, os.getpid(), alive))    # no record, no grant

    def test_a_grant_covering_input_is_proof_too_and_agent_batches_write_no_operator_record(self):
        with mock.patch.object(G, "GRANT_FILE", tmpdir(self) / "g.json"):
            G.main(["--quote", "ok", "--map", "100040000", "--input"])
            self.assertIsNone(G.check_batch_session("100040000", 60.0, None, lambda pid: False))
            out = tmpdir(self)
            with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "STUB_MODE": "normal"}):
                rc = B.main(["--map", "100040000", "--out", str(out), "--input", "--sessions", "1"] + SHORT, child=STUB,
                            release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
            self.assertEqual(rc, 0); self.assertFalse(G.OPERATOR_FILE.exists())


class TestGrantedBatch(unittest.TestCase):
    """anything but the operator's interactive terminal (an agent, a script, piped stdin) needs the user's lab grant."""

    def grant(self, *argv, edit=None):
        p = tmpdir(self) / "lab_authorization.json"
        with mock.patch.object(G, "GRANT_FILE", p):
            G.main(["--quote", "test approval", "--map", "100040000", *argv])
        if edit:
            g = json.loads(p.read_text()); g.update(edit); p.write_text(json.dumps(g))
        return p

    def batch(self, grant_file, argv, mode="normal", claudecode="1", out=None, **kw):
        out, released = out or tmpdir(self), []
        short = kw.pop("short", SHORT)
        with mock.patch.dict(os.environ, {"CLAUDECODE": claudecode, "STUB_MODE": mode}), \
                mock.patch.object(G, "GRANT_FILE", grant_file), mock.patch.object(G, "operator_console", return_value=False):
            rc = B.main(["--map", "100040000", "--out", str(out), *argv] + short, child=STUB,
                        confirm=lambda: self.fail("a granted batch never asks: the grant is the approval"),
                        release_fn=lambda: released.append(1), kill_grace=1.0, poll_s=0.05, **kw)
        return rc, released, out

    def test_refused_without_a_valid_grant_covering_the_request(self):
        missing = tmpdir(self) / "none.json"
        for bad, argv in ((missing, ["--input"]), (self.grant("--input", edit={"expires_at": 0}), ["--input"]),
                          (self.grant("--input", edit={"maps": ["105050000"]}), ["--input"]),
                          (self.grant("--input", edit={"quote": " "}), ["--input"]),
                          (self.grant("--input", edit={"granted_at": time.time() + 3600}), ["--input"]),
                          (self.grant("--input", edit={"max_total_min": float("nan")}), ["--input"]),
                          (self.grant("--input", "--sessions", "1"), ["--input", "--sessions", "2"]),
                          (self.grant(), ["--input"]),                                    # a DRY-only grant
                          (missing, [])):                                                  # DRY needs one too
            rc, released, out = self.batch(bad, argv)
            self.assertEqual((rc, released, list(out.iterdir())), (4, [], []), (bad, argv))

    def test_unsetting_claudecode_or_piping_stdin_does_not_skip_the_grant(self):
        rc, _, out = self.batch(tmpdir(self) / "none.json", ["--input"], claudecode="")   # not interactive
        self.assertEqual((rc, list(out.iterdir())), (4, []))

    def test_a_valid_grant_runs_without_a_question(self):
        rc, released, out = self.batch(self.grant("--input"), ["--input", "--sessions", "2"])
        batch = batch_of(out)
        self.assertEqual((rc, len(batch["sessions"]), len(released)), (0, 2, 3))
        for s in batch["sessions"]:                                         # children know they run under the batch
            self.assertEqual(json.loads((Path(s["folder"]) / "summary.json").read_text())["lab_batch_env"], "1")
        rc, released, out = self.batch(self.grant(), ["--sessions", "1"])  # a DRY grant covers a DRY batch
        self.assertEqual((rc, released), (0, []))

    def test_the_grants_session_budget_counts_across_batches(self):
        """user 2026-12-01: 'one bounded approval covering up to 5 sessions' - max_sessions is a TOTAL, not per batch."""
        grant = self.grant("--input", "--sessions", "2")
        self.assertEqual(self.batch(grant, ["--input", "--sessions", "1"])[0], 0)
        rc, _, out = self.batch(grant, ["--input", "--sessions", "2"])           # only 1 left: refused up front
        self.assertEqual((rc, list(out.iterdir())), (4, []))
        self.assertEqual(self.batch(grant, ["--input", "--sessions", "1"])[0], 0)
        rc, _, out = self.batch(grant, ["--input", "--sessions", "1"])           # 2 of 2 used
        self.assertEqual((rc, list(out.iterdir())), (4, []))
        self.assertEqual(json.loads(grant.read_text())["used_sessions"], 2)
        self.assertIn("SESSION 2 of 2 started", (grant.parent / "lab_grants.log").read_text())

    def test_revocation_stops_the_RUNNING_session(self):
        """user, 2026-12-01: revocation must stop an active session, not just the next one."""
        grant, out = self.grant("--input"), tmpdir(self)
        def revoke():
            for _ in range(300):
                if list(out.glob("batch_*/s01/session_*")):
                    time.sleep(0.3); G.main(["--revoke"])                   # G.GRANT_FILE is patched to `grant` below
                    return
                time.sleep(0.01)
        threading.Thread(target=revoke, daemon=True).start()
        t = time.monotonic()
        rc, released, out = self.batch(grant, ["--input", "--sessions", "3"], out=out,
                                       short=["--min-seconds", "8", "--max-seconds", "8", "--hang-share", "0"])
        batch = batch_of(out)
        self.assertLess(time.monotonic() - t, 6.0)                         # far before the 8 s session limit
        self.assertEqual((rc, len(batch["sessions"])), (1, 1))
        self.assertEqual(batch["sessions"][0]["end"], "stop request")      # its NORMAL end: keys released
        self.assertIn("lab authorization ended during session 1 (no lab grant", batch["stopped"])
        self.assertEqual(len(released), 2)                                  # start + after the session
        self.assertIn("REVOKED", (grant.parent / "lab_grants.log").read_text())

    def test_expiry_mid_batch_stops_the_running_session(self):
        rc, _, out = self.batch(self.grant("--input", edit={"expires_at": time.time() + 1.5}), ["--input", "--sessions", "2"],
                                short=["--min-seconds", "8", "--max-seconds", "8", "--hang-share", "0"])
        batch = batch_of(out)
        self.assertEqual((rc, len(batch["sessions"])), (1, 1))
        self.assertIn("expired", batch["stopped"]); self.assertEqual(batch["sessions"][0]["end"], "stop request")

    def test_revocation_also_stops_an_operator_batch(self):
        out = tmpdir(self)
        def revoke():
            for _ in range(300):
                if list(out.glob("batch_*/s01/session_*")) and G.OPERATOR_FILE.exists():
                    time.sleep(0.3); G.main(["--revoke"]); return
                time.sleep(0.01)
        threading.Thread(target=revoke, daemon=True).start()
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}):
            rc = B.main(["--map", "100040000", "--out", str(out), "--input", "--sessions", "2", "--min-seconds", "8",
                         "--max-seconds", "8", "--hang-share", "0"], child=STUB, confirm=lambda: "YES",
                        release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
        batch = batch_of(out)
        self.assertEqual((rc, len(batch["sessions"]), batch["sessions"][0]["end"]), (1, 1, "stop request"))
        self.assertIn("operator batch record revoked", batch["stopped"])


class TestCapabilities(unittest.TestCase):
    """2026-12-03: combat, potions and the native pre-pass are each authorized ONLY explicitly - by the grant's own flag
    for it, or by the operator's YES to a question that names it. A movement (input) grant never covers them."""
    grant, batch = TestGrantedBatch.grant, TestGrantedBatch.batch        # the same helpers (not its tests)

    def caps_cmds(self, grant_file, argv, mode="normal", out=None, short=SHORT):
        """an agent batch; every session command recorded; the options the stub does not know are filtered out."""
        cmds = []

        def spawn(cmd, yes):
            cmds.append(list(cmd))
            return B.spawn([c for c in cmd if c not in ("--rb8-log", "--rb8-native", "--combat", "--potions")], yes)
        rc, released, out = self.batch(grant_file, argv, mode=mode, out=out, spawn_fn=spawn, short=short)
        return rc, cmds, out

    def test_each_capability_needs_its_own_flag_and_combat_and_potions_need_input(self):
        p = tmpdir(self) / "g.json"
        with mock.patch.object(G, "GRANT_FILE", p):
            G.main(["--quote", "ok", "--map", "100040000", "--input"])          # a movement grant
            g = json.loads(p.read_text())
            self.assertEqual((g["combat"], g["potions"], g["native"], g["mode"]),
                             (False, False, False, "product, movement only"))
            for cap in G.CAPABILITIES:
                self.assertIn(f"does not cover {cap}", G.check_capability("100040000", cap))
            G.main(["--quote", "ok", "--map", "100040000", "--input", "--combat", "--potions"])
            g = json.loads(p.read_text())
            self.assertEqual((g["combat"], g["potions"], g["native"]), (True, True, False))
            self.assertEqual(g["mode"], "product, movement + combat, potions")
            self.assertIsNone(G.check_capability("100040000", "combat"))
            self.assertIsNone(G.check_capability("100040000", "potions"))
            self.assertIn("does not cover native", G.check_capability("100040000", "native"))
            self.assertIn("does not cover map", G.check_capability("105050000", "combat"))
            self.assertIn("unknown capability", G.check_capability("100040000", "warp"))
            before = p.read_text()
            for flags in (["--combat"], ["--potions"]):                         # never without input: nothing written
                self.assertEqual(G.main(["--quote", "ok", "--map", "100040000", *flags]), 2)
                self.assertEqual(p.read_text(), before)
            G.main(["--quote", "ok", "--map", "100040000", "--native"])          # native: no keys, input not needed
            self.assertIsNone(G.check_capability("100040000", "native"))
            g = json.loads(p.read_text()); g["combat"] = True; p.write_text(json.dumps(g))   # an edited DRY grant
            self.assertIn("does not cover game input", G.check_capability("100040000", "combat"))

    def test_the_operator_record_covers_only_what_its_question_named(self):
        alive = lambda pid: True                                                # noqa: E731
        G.write_operator_batch("100040000", 60.0, 5.0, os.getpid(), ["combat", "bogus"])
        try:
            self.assertEqual(json.loads(G.OPERATOR_FILE.read_text())["capabilities"], ["combat"])
            self.assertIsNone(G.check_batch_capability("combat", "100040000", os.getpid(), alive))
            for cap, pid, m in (("potions", os.getpid(), "100040000"), ("native", os.getpid(), "100040000"),
                                ("combat", os.getpid() + 1, "100040000"), ("combat", os.getpid(), "105050000")):
                self.assertIsNotNone(G.check_batch_capability(cap, m, pid, alive), (cap, pid, m))
            G.write_operator_batch("100040000", 60.0, 5.0, os.getpid())         # a movement-only batch
            self.assertIsNotNone(G.check_batch_capability("combat", "100040000", os.getpid(), alive))
        finally:
            G.clear_operator_batch(os.getpid())

    def test_options_need_input_and_the_log(self):
        for argv in (["--combat", "--rb8-log"], ["--combat", "--input"], ["--potions"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                B.parse(["--map", "1", *argv])
        a = B.parse(["--map", "1", "--input", "--rb8-log", "--combat", "--potions", "--rb8-native"])
        self.assertEqual(a.capabilities, ["combat", "potions", "native"])
        self.assertEqual(B.parse(["--map", "1", "--input"]).capabilities, [])

    def test_a_movement_grant_refuses_every_capability_up_front(self):
        movement = self.grant("--input")
        for argv in (["--input", "--rb8-log", "--combat"], ["--input", "--potions"], ["--rb8-log", "--rb8-native"]):
            rc, cmds, out = self.caps_cmds(movement, argv)
            self.assertEqual((rc, cmds, list(out.iterdir())), (4, [], []), argv)

    def test_a_grant_with_the_capability_passes_it_to_every_session(self):
        rc, cmds, out = self.caps_cmds(self.grant("--input", "--combat", "--potions"),
                                       ["--input", "--rb8-log", "--combat", "--potions", "--sessions", "2"])
        self.assertEqual(rc, 0); self.assertEqual(len(cmds), 2)
        self.assertTrue(all("--combat" in c and "--potions" in c and "--input" in c for c in cmds))
        self.assertEqual(batch_of(out)["capabilities"], ["combat", "potions"])
        rc, cmds, out = self.caps_cmds(self.grant("--native"), ["--rb8-log", "--rb8-native", "--sessions", "1"])
        self.assertEqual(rc, 0); self.assertIn("--rb8-native", cmds[0]); self.assertNotIn("--combat", cmds[0])

    def test_jump_attack_is_only_a_pass_through_needing_combat_and_no_capability(self):
        """0.1.6 C3: --jump-attack is checked (known kinds, with --combat) and passed to every session; it is NOT a
        capability of the batch or the grant (the owner's decision): no grant can name it, so every session tool refuses
        it by name (tests/test_smart_patrol_c3.TestLabTool)."""
        self.assertIsNone(B.parse(["--map", "1"]).jump_attack)
        combat = ["--input", "--rb8-log", "--combat"]
        for argv in (["--jump-attack", "in_place"], ["--input", "--rb8-log", "--jump-attack", "in_place"],
                     combat + ["--jump-attack", "backflip"], combat + ["--jump-attack", ","],
                     combat + ["--jump-attack", "advance,advance"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                B.parse(["--map", "1", *argv])
        a = B.parse(["--map", "1", *combat, "--jump-attack", "retreat, in_place"])
        self.assertEqual((a.jump_attack, a.capabilities), ("in_place,retreat", ["combat"]))
        grant = self.grant("--input", "--combat")
        with mock.patch.object(G, "GRANT_FILE", grant):
            self.assertIn("unknown capability", G.check_capability("100040000", "jump_attack"))
        for extra, want in (([], None), (["--jump-attack", "advance"], "advance")):
            cmds = []

            def spawn(cmd, yes):
                cmds.append(list(cmd))
                keep = [c for i, c in enumerate(cmd) if c not in ("--rb8-log", "--combat", "--jump-attack")
                        and (i == 0 or cmd[i - 1] != "--jump-attack")]                   # the stub knows neither
                return B.spawn(keep, yes)
            rc, _, out = self.batch(grant, combat + extra + ["--sessions", "2"], spawn_fn=spawn)
            self.assertEqual((rc, len(cmds)), (0, 2))
            for c in cmds:
                got = c[c.index("--jump-attack") + 1] if "--jump-attack" in c else None
                self.assertEqual(got, want)
            self.assertEqual(batch_of(out)["capabilities"], ["combat"])

    def test_a_grant_replaced_without_the_capability_stops_the_RUNNING_session(self):
        grant, out = self.grant("--input", "--combat"), tmpdir(self)

        def replace():
            for _ in range(300):
                if list(out.glob("batch_*/s01/session_*")):
                    time.sleep(0.3)
                    g = json.loads(grant.read_text()); g["combat"] = False
                    tmp = grant.with_name("swap.json"); tmp.write_text(json.dumps(g)); os.replace(tmp, grant)
                    return
                time.sleep(0.01)
        threading.Thread(target=replace, daemon=True).start()
        t = time.monotonic()
        rc, cmds, out = self.caps_cmds(grant, ["--input", "--rb8-log", "--combat", "--sessions", "3"], out=out,
                                       short=["--min-seconds", "8", "--max-seconds", "8", "--hang-share", "0"])
        batch = batch_of(out)
        self.assertLess(time.monotonic() - t, 6.0)                         # far before the 8 s session limit
        self.assertEqual((rc, len(batch["sessions"]), batch["sessions"][0]["end"]), (1, 1, "stop request"))
        self.assertIn("does not cover combat", batch["stopped"])

    def test_the_operator_question_names_the_capabilities_and_the_record_keeps_them(self):
        out, asked, seen = tmpdir(self), [], []

        def spawn(cmd, yes):
            seen.append(json.loads(G.OPERATOR_FILE.read_text()))              # what the session would verify
            return B.spawn([c for c in cmd if c not in ("--rb8-log", "--combat")], yes)
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}), \
                mock.patch("builtins.input", lambda q: (asked.append(q), "YES")[1]):
            rc = B.main(["--map", "100040000", "--out", str(out), "--input", "--rb8-log", "--combat", "--sessions",
                         "1"] + SHORT, child=STUB, spawn_fn=spawn, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
        self.assertEqual(rc, 0)
        self.assertIn("movement + COMBAT", asked[0])
        self.assertEqual(seen[0]["capabilities"], ["combat"])
        self.assertFalse(G.OPERATOR_FILE.exists())                          # cleared at the end
        with mock.patch.dict(os.environ, {"STUB_MODE": "normal", "CLAUDECODE": ""}), \
                mock.patch("builtins.input", lambda q: (asked.append(q), "YES")[1]):
            B.main(["--map", "100040000", "--out", str(tmpdir(self)), "--input", "--sessions", "1"] + SHORT,
                   child=STUB, release_fn=lambda: None, kill_grace=1.0, poll_s=0.05)
        self.assertIn("movement only", asked[1])


class TestReviewGif(unittest.TestCase):
    """make_gif on SYNTHETIC frames (no recording needed): phone-sized (<= 1.5 MB) and the label on every frame."""

    def session(self, n, noise):
        from PIL import Image, ImageDraw                # here, not at module level: the supervisor tests stay independent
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
        from PIL import Image
        self.assertLessEqual(B.GIF_MAX_BYTES, 1_500_000)
        for n, noise in ((40, False), (30, True)):
            d = self.session(n, noise)
            (d / "frames" / "frame_9999.99.jpg").write_bytes(b"")   # a frame cut by a kill: skipped, no lost report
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
        mk = lambda st, kind, why="", lr="": dict(t=0.1, state=st, loc=[kind, None, None, None, None, lr], reason=why)  # noqa: E731
        cal = mk("PAUSED", "UNCERTAIN", lr="calibrating marker height")
        self.assertEqual(B.start_kind([cal, mk("SEARCH", "PLATFORM")]), "open ground")
        self.assertEqual(B.start_kind([cal, mk("PAUSED", "UNCERTAIN", lr="between surfaces")]), "edge / between surfaces")
        self.assertEqual(B.start_kind([mk("PAUSED", "ROPE"), mk("RECOVER", "ROPE", "start-up descent attempt (1.0 s, "
                                       "bounded; downward response observed)")]), "on a rope (descent attempt answered)")
        self.assertEqual(B.start_kind([]), "not localized")

    @unittest.skipUnless(OUT.exists(), "recorded sessions not available")
    def test_real_session_logs(self):
        """review 2026-12-01: every real start begins with 'calibrating marker height' rows."""
        cases = {"run7_operator_start_session_20261130-215319": "open ground",
                 "run8_haste_session_20261130-222218": "open ground",
                 "run10a_edge_start_session_20261201-063806": "open ground",
                 "run9_startup_session_20261201-062914": "at a rope",
                 "run10b_ladder_hang_start_session_20261201-063926": "at a rope"}
        for name, want in cases.items():
            if (OUT / name).exists():
                self.assertEqual(B.start_kind(B.rows(OUT / name)), want, name)


if __name__ == "__main__":
    unittest.main()
