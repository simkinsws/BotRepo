"""The launcher's restart after an update (release_build/launcher.py, `--after-update <pid>`; V1 Auto Update F-14) -
OFFLINE. A fake install tree and a temporary data root; the process starter is injected, so the application is never
started. The real wait (wait_for_exit) runs only against short-lived child Python processes this test starts itself
(`time.sleep`, no window, no input); the application's single-instance lock is a fake."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot import release
from msbot.update import startup as US
from release_build import launcher


class LauncherCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.data = self.t / "data root"
        patcher = mock.patch.object(US, "app_running", return_value=False)
        patcher.start(); self.addCleanup(patcher.stop)
        self.events = []

    def install(self, version="1.0.0"):
        self.root = self.t / "Programs" / release.APP_DIR_NAME
        (self.root / "versions" / version / "_internal").mkdir(parents=True)
        (self.root / "versions" / version / L.APP_EXE).write_bytes(b"MZ")
        return self.root

    def run_launcher(self, argv, waited=True, watch=None):
        popen = mock.Mock(side_effect=lambda *a, **k: self.events.append("start"))

        def wait(pid, timeout_s):
            self.events.append(("wait", pid, timeout_s))
            return waited

        def watched(root, data, proc, decision, start):
            self.events.append(("watch", decision.version, decision.attempt))
            return 0
        with mock.patch.object(launcher, "_message") as msg:
            rc = launcher.main(list(argv), root=self.root, popen=popen, data=self.data, wait=wait,
                               watch=watch or watched)
        return rc, popen, msg


@unittest.skipUnless(sys.platform == "win32", "the launcher is Windows only")
class TestAfterUpdate(LauncherCase):
    def test_it_waits_for_the_old_process_then_starts_the_pending_version_normally(self):
        root = self.install("1.0.0")
        self.install("1.0.1")
        L.write_state(root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))          # just applied, pending its start
        with mock.patch.object(launcher, "choose_version",
                               side_effect=lambda *a, **k: (self.events.append("choose"),
                                                            US.choose_version(*a, **k))[1]):
            rc, popen, msg = self.run_launcher([launcher.AFTER_UPDATE, "4242"])
        self.assertEqual(rc, 0)
        msg.assert_not_called()
        self.assertEqual(self.events, [("wait", 4242, launcher.AFTER_UPDATE_WAIT_S), "choose", "start",
                                       ("watch", "1.0.1", 1)])                 # then it watches the pending version
        cmd = popen.call_args[0][0]
        self.assertEqual(Path(cmd[0]), root / "versions" / "1.0.1" / L.APP_EXE)
        self.assertEqual(cmd[1:], [])                                          # the flag is not passed on
        self.assertEqual(US._start_record(self.data)[:2], ("1.0.1", 1))          # this launch is counted (A5)
        self.assertEqual(L.read_state(root).pending, "1.0.1")                   # not yet proven to start

    def test_a_timeout_starts_nothing_and_asks_the_user(self):
        root = self.install()
        L.write_state(root, L.InstallState("1.0.0"))
        rc, popen, msg = self.run_launcher([launcher.AFTER_UPDATE, "4242"], waited=False)
        self.assertEqual(rc, 3)
        popen.assert_not_called()
        self.assertIn("start MS Farm Bot again", msg.call_args[0][0])
        self.assertEqual(L.read_state(root), L.InstallState("1.0.0"))
        self.assertFalse(self.data.exists())                                    # nothing counted or recorded

    def test_invalid_arguments_start_nothing(self):
        self.install()
        L.write_state(self.root, L.InstallState("1.0.0"))
        for argv in ([launcher.AFTER_UPDATE], [launcher.AFTER_UPDATE, ""], [launcher.AFTER_UPDATE, "abc"],
                     [launcher.AFTER_UPDATE, "0"], [launcher.AFTER_UPDATE, "-5"], [launcher.AFTER_UPDATE, "+5"],
                     [launcher.AFTER_UPDATE, " 5"], [launcher.AFTER_UPDATE, "٥"], [launcher.AFTER_UPDATE, "1", "x"],
                     [launcher.AFTER_UPDATE, "99999999999"], [launcher.AFTER_UPDATE, str(0x100000000)],
                     [launcher.AFTER_UPDATE, str(os.getpid())]):
            with self.subTest(argv=argv):
                self.events.clear()
                rc, popen, msg = self.run_launcher(argv)
                self.assertEqual(rc, 2)
                popen.assert_not_called()
                self.assertEqual(self.events, [])                               # not even a wait
                self.assertIn("start MS Farm Bot again", msg.call_args[0][0])

    def test_without_the_flag_nothing_waits(self):
        self.install()
        L.write_state(self.root, L.InstallState("1.0.0"))
        rc, popen, _msg = self.run_launcher(["--x"])
        self.assertEqual((rc, self.events), (0, ["start"]))
        self.assertEqual(popen.call_args[0][0][1:], ["--x"])

    def test_the_flag_matches_the_application(self):
        from msbot.ui import update_commands
        self.assertEqual(launcher.AFTER_UPDATE, update_commands.AFTER_UPDATE)


class FakeProc:
    """A started application as the watch sees it: poll() -> None while it 'runs', then its exit code. `on_poll` lets a
    test act as the application (record readiness) at a given poll."""

    def __init__(self, codes, on_poll=None):
        self.codes, self.on_poll, self.polls = list(codes), on_poll, 0

    def poll(self):
        self.polls += 1
        if self.on_poll is not None:
            self.on_poll(self.polls)
        return self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]


@unittest.skipUnless(sys.platform == "win32", "the launcher is Windows only")
class TestWatchPending(LauncherCase):
    """watch_pending (2026-12-09): a pending version is watched until it is ready; a failed start is retried as a
    counted attempt; after MAX_START_ATTEMPTS the launcher rolls back, starts the previous version and says so. Fake
    processes and a fake clock: nothing is started, nothing sleeps."""

    def setUp(self):
        super().setUp()
        self.install("1.0.0")
        self.install("1.0.1")
        L.write_state(self.root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))       # just applied, pending its start
        self.t_now = 0.0
        self.started = []

    def clock(self):
        return self.t_now

    def sleep(self, s):
        self.t_now += s

    def launch(self, procs):
        """main() as the after-update relaunch / a plain launch, with the real watch on fake processes."""
        procs = iter(procs)

        def popen(cmd, **kw):
            self.started.append(Path(cmd[0]).parent.name)
            return next(procs)

        def watch(root, data, proc, decision, start):
            return launcher.watch_pending(root, data, proc, decision, start, sleep=self.sleep, clock=self.clock)
        with mock.patch.object(launcher, "_message") as msg:
            rc = launcher.main([], root=self.root, popen=popen, data=self.data, watch=watch)
        return rc, msg

    def ready_at(self, poll_no):
        """Act as the application: record readiness (mark_started) at that poll."""
        def on_poll(n):
            if n == poll_no:
                self.assertTrue(US.mark_started(self.root, self.data, "1.0.1"))
        return on_poll

    def test_a_version_that_gets_ready_is_kept_and_started_once(self):
        rc, msg = self.launch([FakeProc([None, None, None], self.ready_at(3))])
        self.assertEqual((rc, self.started), (0, ["1.0.1"]))
        msg.assert_not_called()
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))
        self.assertLess(self.t_now, 5)                                       # it stops watching once ready

    def test_a_start_that_crashes_before_readiness_is_retried_then_rolled_back(self):
        crash = [FakeProc([None, 3]) for _ in range(US.MAX_START_ATTEMPTS)]
        previous = FakeProc([None])
        with self.assertLogs("msbot.update", "ERROR"):
            rc, msg = self.launch(crash + [previous])
        self.assertEqual(rc, 0)
        self.assertEqual(self.started, ["1.0.1"] * US.MAX_START_ATTEMPTS + ["1.0.0"])
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(US.failed_versions(self.data), {"1.0.1"})
        text, icon = msg.call_args[0]
        self.assertIn("did not finish starting", text)
        self.assertIn("1.0.1", text); self.assertIn("1.0.0", text)
        self.assertIn("settings, profiles and calibration are kept", text)
        self.assertEqual(icon, launcher._MB_ICONWARNING)
        self.assertEqual(previous.polls, 0)                                  # the previous version is not watched

    def test_a_transient_crash_then_readiness_keeps_the_update(self):
        rc, msg = self.launch([FakeProc([None, 3]), FakeProc([None, None], self.ready_at(2))])
        self.assertEqual((rc, self.started), (0, ["1.0.1", "1.0.1"]))
        msg.assert_not_called()
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))

    def test_a_clean_close_before_readiness_is_not_restarted(self):
        rc, msg = self.launch([FakeProc([None, 0])])
        self.assertEqual((rc, self.started), (0, ["1.0.1"]))
        msg.assert_not_called()
        self.assertEqual(L.read_state(self.root).pending, "1.0.1")           # still pending: counted, not proven
        self.assertEqual(US._start_record(self.data)[:2], ("1.0.1", 1))

    def test_a_version_ready_then_closed_with_an_error_is_kept(self):
        """Readiness is the proof: an exit code after it is not an update failure."""
        rc, msg = self.launch([FakeProc([None, 3], self.ready_at(2))])
        self.assertEqual((rc, self.started), (0, ["1.0.1"]))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))

    def age_latest_launch(self, s):
        """As if the latest counted launch was `s` seconds ago (the records use the wall clock)."""
        _v, attempts, first, last = US._start_record(self.data)
        US._write(self.data, US.START_RECORD, {"format": US.START_FORMAT, "version": "1.0.1", "attempts": attempts,
                                               "first": first - s, "last": last - s})

    def test_a_hung_version_is_counted_at_the_next_launch_never_rolled_back_by_time(self):
        """Owner decision (2026-12-09): the watch stops at its deadline and changes nothing. Each hung launch, reopened
        11 minutes or a day later, is one more counted attempt; only the count rolls back (the launch after
        MAX_START_ATTEMPTS hung ones), never elapsed time."""
        for k, later in enumerate((None, US.START_DEADLINE_S + 60, 86_400.0), 1):
            if later is not None:
                self.age_latest_launch(later)                                 # reopened 11 minutes / a day later
            begin = self.t_now
            rc, msg = self.launch([FakeProc([None])])                         # it hangs: the watch reaches its deadline
            self.assertEqual((rc, self.started), (0, ["1.0.1"] * k))
            self.assertGreaterEqual(self.t_now - begin, US.START_DEADLINE_S)
            self.assertLess(self.t_now - begin, US.START_DEADLINE_S + 5)
            msg.assert_not_called()
            self.assertEqual(L.read_state(self.root).pending, "1.0.1")       # nothing changed by the watch
            self.assertEqual(US._start_record(self.data)[:2], ("1.0.1", k))
            self.assertEqual(US.failed_versions(self.data), frozenset())
        self.age_latest_launch(86_400.0)
        with self.assertLogs("msbot.update", "ERROR"):
            rc, msg = self.launch([FakeProc([None])])                         # the count: the previous version
        self.assertEqual((rc, self.started), (0, ["1.0.1"] * US.MAX_START_ATTEMPTS + ["1.0.0"]))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(US.failed_versions(self.data), {"1.0.1"})
        text, _icon = msg.call_args[0]
        self.assertIn("did not finish starting", text)

    def test_one_interrupted_start_reopened_later_keeps_the_update(self):
        """The owner-facing case (owner decision 2026-12-09): the first start was closed before it was ready (here:
        exit code 0), the user opens MS Farm Bot again 11 minutes later and it gets ready: kept, no rollback, no
        message."""
        rc, msg = self.launch([FakeProc([None, 0])])
        self.assertEqual((rc, self.started), (0, ["1.0.1"]))
        self.age_latest_launch(US.START_DEADLINE_S + 60)
        rc, msg = self.launch([FakeProc([None, None], self.ready_at(2))])
        self.assertEqual((rc, self.started), (0, ["1.0.1", "1.0.1"]))
        msg.assert_not_called()
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))

    def test_a_retry_that_is_not_counted_starts_nothing(self):
        """The application runs (another instance took the lock) when the watched start fails: no automatic start."""
        def running_after_crash(n):
            if n == 2:
                US.app_running.return_value = True
        rc, msg = self.launch([FakeProc([None, 3], running_after_crash)])
        self.assertEqual((rc, self.started), (0, ["1.0.1"]))
        msg.assert_not_called()

    def test_the_number_of_automatic_starts_is_bounded_even_without_records(self):
        """Belt and braces: whatever the records say, at most MAX_START_ATTEMPTS + 1 starts by one launcher."""
        with mock.patch.object(launcher, "target", side_effect=lambda r, d: (
                L.app_exe(r, "1.0.1"), US.StartDecision("1.0.1", reason="pending", attempt=1))):
            rc, msg = self.launch([FakeProc([None, 3]) for _ in range(20)])
        self.assertEqual(rc, 0)
        self.assertLessEqual(len(self.started), US.MAX_START_ATTEMPTS + 1)

    def test_a_plain_launch_that_rolls_back_tells_the_user(self):
        US._write(self.data, US.START_RECORD, {"format": US.START_FORMAT, "version": "1.0.1",
                                               "attempts": US.MAX_START_ATTEMPTS, "first": time.time()})
        with self.assertLogs("msbot.update", "ERROR"):
            rc, msg = self.launch([FakeProc([None])])
        self.assertEqual((rc, self.started), (0, ["1.0.0"]))
        self.assertIn("1.0.1", msg.call_args[0][0])
        self.assertEqual(msg.call_args[0][1], launcher._MB_ICONWARNING)

    def test_a_settled_install_is_started_and_not_watched(self):
        L.write_state(self.root, L.InstallState("1.0.1", "1.0.0"))
        proc = FakeProc([None])
        rc, msg = self.launch([proc])
        self.assertEqual((rc, self.started, proc.polls), (0, ["1.0.1"], 0))
        msg.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "Win32 process wait")
class TestWaitForExit(unittest.TestCase):
    """The real Win32 wait, on child Python processes started here (sleep only)."""

    def child(self, seconds):
        p = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def test_it_returns_once_the_process_has_exited(self):
        p = self.child(0.4)
        t0 = time.monotonic()
        self.assertTrue(launcher.wait_for_exit(p.pid, 20, running=lambda: False))
        self.assertIsNotNone(p.poll())                                          # it had exited when the wait returned
        self.assertLess(time.monotonic() - t0, 15)

    def test_it_gives_up_at_the_timeout(self):
        p = self.child(30)
        t0 = time.monotonic()
        self.assertFalse(launcher.wait_for_exit(p.pid, 0.5, running=lambda: False))
        self.assertLess(time.monotonic() - t0, 5)
        self.assertIsNone(p.poll())                                             # the wait never ends a process

    def test_the_single_instance_lock_must_be_free_too(self):
        p = self.child(0)
        p.wait(10)
        t0 = time.monotonic()
        self.assertFalse(launcher.wait_for_exit(p.pid, 0.6, running=lambda: True))   # another instance holds it
        self.assertGreaterEqual(time.monotonic() - t0, 0.5)
        calls = iter([True, True, False])
        self.assertTrue(launcher.wait_for_exit(p.pid, 10, running=lambda: next(calls)))

    def test_the_default_lock_check_is_the_update_cores(self):
        with mock.patch.object(launcher, "app_running", return_value=False) as running:
            self.assertTrue(launcher.wait_for_exit(0xFFFFFFF0, 1))             # no such process: only the lock
        running.assert_called()


if __name__ == "__main__":
    unittest.main()
