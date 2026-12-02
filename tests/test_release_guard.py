"""Out-of-process key-release guard (msbot/farm/release_guard.py) - OFFLINE, isolated child processes, NO OS input.

Every guard process in this file runs with --record: it writes what it WOULD release to a file and sends nothing.
A stand-in "host" process starts the guard exactly as an input host does and then ends in one of the ways under test:
a clean stop, an abrupt exit, an end like a native crash, a kill from outside. Checked: nothing is released after a
clean stop; the host's keys are released after every unclean end; the guard waits for the PROCESS, not for the pipe;
a host that cannot be watched is released at once; a guard that does not start is reported (the host then sends no
key); the release itself uses the existing key-up primitive, keeps going after a failure and never presses a key."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from msbot.farm import release_guard as RG

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["left", "right", "up", "down", "alt"]
CRASH_CODE = 0xC0000005

HOST = r"""
import ctypes, json, os, sys, time
from msbot.farm.release_guard import ReleaseGuard
mode, rec, log = sys.argv[1], sys.argv[2], sys.argv[3]
g = ReleaseGuard(%r, log=log, record=rec)
ok = g.start()
print(json.dumps({"ready": ok, "host": os.getpid(), "guard": g.proc.pid if g.proc else None, "state": g.state}), flush=True)
if mode == "clean":                       # the host released its own keys and says so
    d = g.disarm()
    print(json.dumps({"disarmed": d, "state": g.state, "alive": g.alive()}), flush=True)
elif mode == "exit":                      # abrupt exit: no atexit handler, no cleanup, nothing said
    os._exit(7)
elif mode == "crash":                     # ends like a native crash: the process is gone at once with a fault code
    k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
    k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    k.TerminateProcess(k.GetCurrentProcess(), 0xC0000005)
elif mode == "wait":                      # killed from outside by the test
    time.sleep(60)
elif mode == "pipe":                      # the pipe closes but the host lives on for a while
    g.proc.stdin.close(); print(json.dumps({"pipe": "closed"}), flush=True); time.sleep(1.5); os._exit(9)
""" % (KEYS,)


def gone(pid, timeout):
    """True once process `pid` no longer runs."""
    h = RG._open_process(pid)
    if h is None:
        return True
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if RG._ended(h, 100):
            return True
    return False


@unittest.skipUnless(sys.platform == "win32", "Windows process handles")
class TestGuardProcess(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.rec, self.log = Path(t.name) / "released.jsonl", Path(t.name) / "guard.jsonl"

    def host(self, mode):
        p = subprocess.Popen([sys.executable, "-c", HOST, mode, str(self.rec), str(self.log)], cwd=str(ROOT),
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close); self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(20)))
        info = json.loads(p.stdout.readline())
        self.assertTrue(info["ready"], info); self.assertEqual(info["state"], "armed")
        return p, info

    def released(self):
        return [json.loads(x) for x in self.rec.read_text(encoding="utf-8").splitlines()] if self.rec.exists() else []

    def events(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def check_released(self, info):
        self.assertTrue(gone(info["guard"], 10), "the guard did not end")
        r = self.released()
        self.assertEqual(len(r), 1, r); self.assertEqual(r[0]["released"], KEYS)         # once, the host's keys, all of them
        ev = self.events()
        self.assertEqual([e["event"] for e in ev], ["armed", "released"])
        self.assertEqual((ev[1]["host"], ev[1]["keys"], ev[1]["failed"]), (info["host"], KEYS, []))
        self.assertEqual(ev[1]["reason"], "host process ended without a clean stop")
        return r[0]["t"]

    def test_normal_shutdown_releases_nothing(self):
        p, info = self.host("clean")
        after = json.loads(p.stdout.readline())
        self.assertEqual((after["disarmed"], after["state"], after["alive"]), (True, "disarmed", False))
        self.assertEqual(p.wait(20), 0); self.assertTrue(gone(info["guard"], 10))
        self.assertEqual(self.released(), [])                                            # the guard sent nothing
        self.assertEqual([e["event"] for e in self.events()], ["armed", "disarmed"])

    def test_an_abrupt_exit_releases_the_keys(self):
        p, info = self.host("exit")
        self.assertEqual(p.wait(20), 7)
        self.check_released(info)

    def test_an_end_like_a_native_crash_releases_the_keys(self):
        p, info = self.host("crash")
        self.assertEqual(p.wait(20) & 0xFFFFFFFF, CRASH_CODE)
        self.check_released(info)

    def test_a_kill_from_outside_releases_the_keys_quickly(self):
        p, info = self.host("wait")
        time.sleep(0.3); self.assertEqual(self.released(), [])                           # nothing while the host lives
        killed = time.time(); p.kill(); p.wait(20)
        t = self.check_released(info)
        self.assertLess(t - killed, 2.0)                                                 # released within moments

    def test_a_closed_pipe_alone_is_not_treated_as_death(self):
        p, info = self.host("pipe")
        self.assertEqual(json.loads(p.stdout.readline()), {"pipe": "closed"})
        time.sleep(0.6)
        self.assertEqual(self.released(), []); self.assertFalse(gone(info["guard"], 0.1))   # still watching the process
        self.assertEqual(p.wait(20), 9)
        self.check_released(info)                                                        # the process ended: released

    def test_a_host_that_cannot_be_watched_is_released_at_once(self):
        p = subprocess.Popen(RG.command(0, KEYS, self.log, self.rec), cwd=str(ROOT), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close); self.addCleanup(p.stdin.close)
        self.assertEqual(p.stdout.readline().strip(), RG.READY)
        self.assertEqual(p.wait(20), RG.EXIT_RELEASED)
        self.assertEqual([r["released"] for r in self.released()], [KEYS])
        self.assertEqual(self.events()[-1]["reason"], "host process could not be watched")


class TestHostSide(unittest.TestCase):
    def test_start_fails_closed_when_the_guard_does_not_become_ready(self):
        silent = [sys.executable, "-c", "import time; time.sleep(30)"]
        with mock.patch.object(RG, "command", lambda *a, **k: silent):
            g = RG.ReleaseGuard(KEYS)
            self.assertFalse(g.start(timeout=0.5))
        self.assertEqual(g.state, "did not become ready")
        self.assertIsNotNone(g.proc.wait(10))                                            # it was not left running
        with mock.patch.object(subprocess, "Popen", side_effect=OSError("cannot start")):
            g = RG.ReleaseGuard(KEYS)
            self.assertFalse(g.start()); self.assertEqual(g.state, "could not be started")
        self.assertFalse(g.alive()); self.assertFalse(g.disarm())

    def test_the_command_for_source_and_for_a_frozen_single_exe(self):
        cmd = RG.command(1234, KEYS, "g.log")
        self.assertEqual(cmd[:3], [sys.executable, "-m", "msbot.farm.release_guard"])
        self.assertEqual(cmd[3:], ["--pid", "1234", "--keys", ",".join(KEYS), "--log", "g.log"])
        self.assertNotIn("--record", cmd)                                                # a host never asks for record mode
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(RG.command(1, KEYS)[:2], [sys.executable, RG.FROZEN_FLAG])
        with mock.patch.object(RG, "main", return_value=0) as main:
            RG.dispatch(["app.exe", "--something-else"]); main.assert_not_called()       # a normal start: nothing happens
            with self.assertRaises(SystemExit) as e:
                RG.dispatch(["app.exe", RG.FROZEN_FLAG, "--pid", "1", "--keys", "left"])
            self.assertEqual(e.exception.code, 0); main.assert_called_once_with(["--pid", "1", "--keys", "left"])


class TestRelease(unittest.TestCase):
    def test_the_existing_key_up_primitive_is_used_and_a_failure_does_not_stop_the_rest(self):
        ups = []

        class Keyboard:                                                                  # stands in for Win32Keyboard
            def up(self, key):
                if key == "up":
                    raise OSError("SendInput failed")
                ups.append(key)

            def down(self, key):
                raise AssertionError("the guard pressed a key")

        with mock.patch("msbot.farm.input.Win32Keyboard", Keyboard):
            failed = RG.release(KEYS)
        self.assertEqual((ups, failed), (["left", "right", "down", "alt"], ["up"]))

    def test_the_guard_can_never_press_a_key(self):
        src = Path(RG.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".down(", src); self.assertNotIn("SendInput", src)              # key-ups only, via Win32Keyboard.up

    def test_record_mode_sends_nothing(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); rec = Path(t.name) / "r.jsonl"
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("keyboard created in record mode")):
            self.assertEqual(RG.release(KEYS, str(rec)), [])
        self.assertEqual(json.loads(rec.read_text(encoding="utf-8"))["released"], KEYS)


if __name__ == "__main__":
    unittest.main()
