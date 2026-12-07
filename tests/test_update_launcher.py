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

    def run_launcher(self, argv, waited=True):
        popen = mock.Mock(side_effect=lambda *a, **k: self.events.append("start"))

        def wait(pid, timeout_s):
            self.events.append(("wait", pid, timeout_s))
            return waited
        with mock.patch.object(launcher, "_message") as msg:
            rc = launcher.main(list(argv), root=self.root, popen=popen, data=self.data, wait=wait)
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
        self.assertEqual(self.events, [("wait", 4242, launcher.AFTER_UPDATE_WAIT_S), "choose", "start"])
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
