"""C-16 (V1 inventory C-16 / E-06): the release guard's REAL key-up after an input host dies abruptly.

What it proves: when an input host is KILLED while holding a key, the UNMODIFIED guard process
(msbot/farm/release_guard.py) sends the real key-up through the real Win32Keyboard.up primitive, and the key reads up at
OS level (user32.GetAsyncKeyState). tests/test_release_guard.py covers the guard's logic in record mode (nothing sent);
this module adds the one thing record mode cannot show: the real key-up reaching the OS.

TestRealKeyRelease - opt-in ONLY (MSBOT_OS_INPUT_TEST=1, Windows), like tests/test_os_input.py; a normal run skips it
and sends nothing. The test key is PageDown (KEY), a navigation key: no text, no game binding, harmless if left down.
Before anything is sent the test checks (else it SKIPS, nothing sent): no game client window exists (Cosmic lab client
or Classic), the session-wide input owner is free, PageDown does not already read down. The host (tests/c16_host.py, a
child process) then refuses unless its OWN test window reached the foreground; its only key-down goes through
Win32Keyboard(authorize=<own window in front>). Every test registers a key-up for PageDown and the host's kill as
cleanups before any key-down, so no path leaves the key down.
  A kill:    host + guard hold PageDown; the host is killed -> PageDown reads UP within 3 s; guard log 'released'
  B clean:   host + guard hold PageDown; the host releases it itself and disarms -> guard log 'disarmed', no 'released'
  C control: host WITHOUT a guard holds PageDown and is killed -> PageDown still reads DOWN after 1 s (the OS does not
             release it: the test can fail); the parent then releases it

TestHarnessOffline - always runs and sends NOTHING: the preconditions with fakes, the host's argument rules and refusal
paths with a fake keyboard, and host + guard end to end in the guard's existing record mode with the host's keyboard
faked (no window, no SendInput)."""
import contextlib
import ctypes
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from msbot.farm import release_guard as RG
from msbot.farm.input import SCAN, InputOwnedElsewhere, InputRefused
from tests import c16_host as H

ROOT = Path(__file__).resolve().parents[1]
REAL = sys.platform == "win32" and os.environ.get("MSBOT_OS_INPUT_TEST") == "1"
HELD_WAIT_S = 30.0        # host start: Python + Qt + the guard's own start (ReleaseGuard.start waits up to 8 s)
RELEASE_WAIT_S = 3.0      # scenario A: the key must read UP within this long after the kill
CONTROL_WAIT_S = 1.0      # scenario C: the key must still read DOWN this long after the kill
REASON = "host process ended without a clean stop"


# ---------------------------------------------------------------------------------------------- harness helpers
class HostProcess:
    """One tests.c16_host child process (cwd = the repository root) and a reader of its status lines."""

    def __init__(self, args, tmp, env=None):
        self.err_path = Path(tmp) / f"host_{time.monotonic_ns()}.stderr.txt"
        self._err = open(self.err_path, "w", encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, "-m", "tests.c16_host", *args], cwd=str(ROOT), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self._err, text=True, env=env)
        self.lines, self._q = [], queue.Queue()
        threading.Thread(target=self._read, name="c16-host-out", daemon=True).start()

    def _read(self):
        try:
            for line in self.p.stdout:
                self._q.put(line.rstrip("\n"))
        except (OSError, ValueError):
            pass
        self._q.put(None)

    def stderr(self):
        try:
            self._err.flush()
            return self.err_path.read_text(encoding="utf-8").strip()[-600:]
        except OSError:
            return ""

    def wait_for(self, word, timeout):
        """(line, None) once a line starting with `word` arrives; (None, why) on a refusal, an early end or a timeout."""
        end = time.monotonic() + timeout
        while True:
            try:
                line = self._q.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                return None, f"no {word} line within {timeout:.0f} s"
            if line is None:
                try:
                    rc = self.p.wait(5)
                except subprocess.TimeoutExpired:
                    rc = "?"
                return None, f"the host ended (exit code {rc}) before {word}; stderr: {self.stderr()}"
            self.lines.append(line)
            if line.split(" ", 1)[0] == word:
                return line, None
            if line.startswith(H.REFUSED + " "):
                return None, line

    def value(self, prefix):
        """The integer after `prefix` on the first line that starts with it (HOST / ARMED), else None."""
        for line in self.lines:
            parts = line.split()
            if parts[:1] == [prefix] and len(parts) > 1 and parts[1].isdigit():
                return int(parts[1])
        return None

    def stop(self):
        self.p.stdin.write(H.STOP + "\n"); self.p.stdin.flush()

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
        return self.p.wait(20)

    def close(self):
        try:
            self.kill()
        finally:
            for f in (self.p.stdin, self.p.stdout, self._err):
                with contextlib.suppress(OSError, ValueError):
                    f.close()


def refusal_code(why):
    """The exit code in a 'REFUSED <code>: ...' line, else None."""
    if why and why.startswith(H.REFUSED + " "):
        with contextlib.suppress(ValueError):
            return int(why.split(" ", 2)[1].rstrip(":"))
    return None


def read_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def wait_until(fn, timeout, step=0.01):
    """fn()'s first truthy value within timeout, else its last value."""
    end = time.monotonic() + timeout
    while True:
        v = fn()
        if v or time.monotonic() >= end:
            return v
        time.sleep(step)


def process_gone(pid, timeout):
    """True once process `pid` no longer runs (the guard module's own handle helpers)."""
    h = RG._open_process(pid)
    return h is None or wait_until(lambda: RG._ended(h, 20), timeout, 0)


class KeyState:
    """PageDown's OS-level state: user32.GetAsyncKeyState(VK_NEXT) & 0x8000. Reads only."""

    def __init__(self):
        self.u = ctypes.WinDLL("user32")
        self.u.GetAsyncKeyState.argtypes = [ctypes.c_int]; self.u.GetAsyncKeyState.restype = ctypes.c_short

    def is_down(self):
        return bool(self.u.GetAsyncKeyState(H.VK) & 0x8000)

    def wait(self, down, timeout):
        """Seconds until the key reads `down`, or None if it did not within timeout."""
        t0 = time.monotonic(); end = t0 + timeout
        while True:
            if self.is_down() == down:
                return time.monotonic() - t0
            if time.monotonic() >= end:
                return None
            time.sleep(0.001)


# ---------------------------------------------------------------------------------------------- real OS input (opt-in)
@unittest.skipUnless(REAL, "set MSBOT_OS_INPUT_TEST=1 to run the C-16 real key-release test (a real PageDown into the "
                           "test's own window)")
class TestRealKeyRelease(unittest.TestCase):
    def setUp(self):
        why = H.precondition_failure()                                   # no game window, the input owner is free
        if why:
            self.skipTest(f"precondition: {why}; nothing was sent")
        self.keys = KeyState()
        if self.keys.is_down():
            self.skipTest("precondition: PageDown already reads down; nothing was sent")
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        from msbot.farm.input import Win32Keyboard
        self.kb = Win32Keyboard()             # used for key-UP only (never gated); constructing it sends nothing
        self.addCleanup(self.kb.up, H.KEY)    # BEFORE any key-down: whatever happens, PageDown ends up released

    def host(self, *args):
        h = HostProcess(list(args), self.tmp)
        self.addCleanup(h.close)              # runs before the key-up above (cleanups run last-in first-out)
        return h

    def held(self, h):
        """Wait until the host holds PageDown; a host-side precondition refusal skips, anything else fails."""
        line, why = h.wait_for(H.HELD, HELD_WAIT_S)
        if line is None:
            if refusal_code(why) in H.SKIP_CODES:
                self.skipTest(f"precondition (host): {why}")
            self.fail(f"the host did not hold the key: {why}")
        self.assertIsNotNone(self.keys.wait(True, 0.5), "the host said HELD but PageDown does not read DOWN at OS level")
        return h.value("ARMED")

    def test_a_kill_the_guard_releases_the_key(self):
        log = self.tmp / "guard_a.jsonl"
        h = self.host("--guard", "--log", str(log))
        guard_pid, host_pid = self.held(h), h.value("HOST")
        self.assertTrue(guard_pid and host_pid, h.lines)
        h.p.kill()                   # Popen.kill = TerminateProcess (a venv launcher takes its interpreter with it)
        latency = self.keys.wait(False, RELEASE_WAIT_S)                      # measured from the kill call
        self.assertNotEqual(h.p.wait(20), H.EXIT_OK)
        ev = wait_until(lambda: [e for e in read_jsonl(log) if e["event"] == "released"] and read_jsonl(log),
                        RELEASE_WAIT_S) or read_jsonl(log)
        names = [e["event"] for e in ev]
        print(f"\nC-16 A kill: PageDown DOWN while held; "
              f"{'UP %.0f ms after the kill' % (latency * 1000) if latency is not None else 'NOT UP within 3 s'}; "
              f"guard events {names}; failed {ev[-1].get('failed') if ev else None}; host exit {h.p.returncode}",
              flush=True)
        self.assertIsNotNone(latency, f"PageDown still reads DOWN {RELEASE_WAIT_S:.0f} s after the kill "
                                      f"(guard events {names})")
        self.assertEqual(names, ["armed", "released"])
        self.assertEqual((ev[1]["keys"], ev[1]["failed"], ev[1]["reason"], ev[1]["host"]), ([H.KEY], [], REASON, host_pid))
        self.assertTrue(process_gone(host_pid, 5), "the host interpreter still runs after the kill")
        self.assertTrue(process_gone(guard_pid, 5), "the guard did not end after releasing")

    def test_b_clean_stop_the_host_releases_and_the_guard_sends_nothing(self):
        log = self.tmp / "guard_b.jsonl"
        h = self.host("--guard", "--log", str(log))
        guard_pid = self.held(h)
        self.assertTrue(guard_pid, h.lines)
        h.stop()
        line, why = h.wait_for(H.CLEAN, 15)
        latency = self.keys.wait(False, 1.0)
        names = [e["event"] for e in read_jsonl(log)]
        print(f"\nC-16 B clean: PageDown DOWN while held; "
              f"{'UP %.0f ms after the host reported CLEAN' % (latency * 1000) if latency is not None else 'NOT UP'}; "
              f"host line {line!r}; guard events {names}", flush=True)
        self.assertIsNotNone(line, why)
        self.assertEqual(line, f"{H.CLEAN} stop disarmed=True")
        self.assertEqual(h.p.wait(20), H.EXIT_OK)
        self.assertIsNotNone(latency, "PageDown still reads DOWN after the host's own clean stop")
        self.assertTrue(process_gone(guard_pid, 5), "the guard did not end after the clean stop")
        self.assertEqual([e["event"] for e in read_jsonl(log)], ["armed", "disarmed"])     # no 'released'

    def test_c_control_without_a_guard_the_key_stays_down(self):
        h = self.host("--no-guard-control")
        self.assertIsNone(self.held(h))                                          # no guard was started
        host_pid = h.value("HOST"); self.assertTrue(host_pid, h.lines)
        h.p.kill(); h.p.wait(20)
        gone = process_gone(host_pid, 5)
        time.sleep(CONTROL_WAIT_S)
        still_down = self.keys.is_down()
        self.kb.up(H.KEY)                                                        # the parent releases it (key-up only)
        latency = self.keys.wait(False, 1.0)
        print(f"\nC-16 C control: no guard, host killed (gone {gone}); PageDown "
              f"{'still DOWN' if still_down else 'UP'} after {CONTROL_WAIT_S:.1f} s; "
              f"{'UP %.0f ms after the parent key-up' % (latency * 1000) if latency is not None else 'NOT UP'}",
              flush=True)
        self.assertTrue(gone, "the host interpreter still runs after the kill")
        self.assertTrue(still_down, "PageDown read UP after the kill without a guard: something other than the guard "
                                    "released it, so scenario A cannot show the guard's effect")
        self.assertIsNotNone(latency, "PageDown still reads DOWN after the parent's key-up")


# ---------------------------------------------------------------------------------------------- offline (sends nothing)
class FakeKeyboard:
    def __init__(self, down_error=None, up_error=None):
        self.events, self.down_error, self.up_error = [], down_error, up_error

    def __call__(self, authorize):                                               # the host's keyboard factory
        self.authorize = authorize
        return self

    def down(self, key):
        if self.down_error:
            raise self.down_error
        if not self.authorize():
            raise InputRefused("not the foreground test window")
        self.events.append(("down", key))

    def up(self, key):
        self.events.append(("up", key))
        if self.up_error:
            raise self.up_error

    def release_owner(self):
        self.events.append(("release_owner",))


class FakeGuard:
    def __init__(self, arms=True):
        self.arms, self.calls, self.state = arms, [], "not started"

    def __call__(self, keys, log=None, record=None):                             # the host's guard factory
        self.calls.append(("new", list(keys), log, record))
        return self

    def start(self):
        self.calls.append(("start",)); self.state = "armed" if self.arms else "did not become ready"
        return self.arms

    def disarm(self):
        self.calls.append(("disarm",)); self.state = "disarmed"
        return True


class FakeWin:
    hwnd = 4242

    def __init__(self, front=True):
        self.front, self.closed = front, False

    def is_foreground(self):
        return self.front

    def pump(self):
        pass

    def close(self):
        self.closed = True


class Blocking:
    """stdin that stays open until released (the parent neither stops nor ends it)."""

    def __init__(self):
        self.ev = threading.Event()

    def __iter__(self):
        self.ev.wait(10)
        return iter(())


def never(*_a, **_k):
    raise AssertionError("must not be called offline")


class TestHarnessOffline(unittest.TestCase):
    """The harness code itself. Sends nothing: no SendInput, no window, no window enumeration, no real Win32Keyboard."""

    def setUp(self):
        p = mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created offline"))
        p.start(); self.addCleanup(p.stop)
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)

    # ------------------------------------------------------------------ the test key and the opt-in
    def test_the_test_key_is_pagedown_through_the_existing_scan_table(self):
        self.assertEqual(H.KEY, "pagedown")
        self.assertEqual(SCAN[H.KEY], (0x51, True))                              # extended scan 0x51 = VK_NEXT
        self.assertEqual(H.VK, 0x22)
        if sys.platform == "win32":                                              # a lookup only: sends nothing
            u = ctypes.WinDLL("user32")
            u.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]; u.MapVirtualKeyW.restype = ctypes.c_uint
            self.assertEqual(u.MapVirtualKeyW(0xE000 | SCAN[H.KEY][0], 3), H.VK)    # MAPVK_VSC_TO_VK_EX

    def test_a_normal_run_skips_the_real_class(self):
        if REAL:
            self.skipTest("real OS input tests are enabled in this run")
        self.assertTrue(getattr(TestRealKeyRelease, "__unittest_skip__", False))

    def test_the_only_key_down_is_the_hosts_gated_one(self):
        down = ".down" + "("
        host = Path(H.__file__).read_text(encoding="utf-8")
        self.assertEqual(host.count(down), 1)                    # one key-down, through the owner + own-window gate
        self.assertIn("st.kb" + down + "KEY)", host)
        self.assertEqual(Path(__file__).read_text(encoding="utf-8").count(down), 0)   # the parent only releases

    # ------------------------------------------------------------------ preconditions
    def test_preconditions(self):
        self.assertIsNone(H.precondition_failure(games=lambda: [], free=lambda: True))
        why = H.precondition_failure(games=lambda: [77], free=never)
        self.assertIn("a game client window is open", why)
        self.assertIn("cannot verify that no game client window exists",
                      H.precondition_failure(games=lambda: never(), free=never))
        self.assertIn("owned by another controller", H.precondition_failure(games=lambda: [], free=lambda: False))
        self.assertIn("cannot verify the input owner", H.precondition_failure(games=lambda: [], free=never))

    def test_game_windows_by_process_name(self):
        names = {1: "explorer.exe", 2: "HeavenMS-Localhost-Window.exe", 3: "maplestory.exe", 4: None, 5: "python.exe"}
        self.assertEqual(H.game_windows(enum=lambda: [1, 2, 3, 4, 5], process_name=names.get), [2, 3])
        self.assertEqual(H.game_windows(enum=lambda: [1, 4, 5], process_name=names.get), [])

    def test_owner_free_acquires_and_releases(self):
        calls = []

        class Owner:
            def __init__(self, ok):
                self.ok = ok

            def acquire(self):
                calls.append("acquire"); return self.ok

            def release(self):
                calls.append("release")
        self.assertTrue(H.owner_free(lambda: Owner(True))); self.assertEqual(calls, ["acquire", "release"])
        calls.clear()
        self.assertFalse(H.owner_free(lambda: Owner(False))); self.assertEqual(calls, ["acquire"])

    # ------------------------------------------------------------------ the host's arguments
    def test_argument_rules(self):
        a = H.parse(["--guard", "--log", "g.jsonl"])
        self.assertEqual((a.guard, a.no_guard_control, a.log, a.record, a.offline_fake, a.max_hold_s),
                         (True, False, "g.jsonl", None, None, 30.0))
        self.assertTrue(H.parse(["--no-guard-control"]).no_guard_control)
        self.assertEqual(H.parse(["--guard", "--log", "g", "--offline-fake", "k", "--record", "r"]).record, "r")
        bad = [[], ["--guard", "--no-guard-control", "--log", "g"], ["--guard"],
               ["--guard", "--log", "g", "--record", "r"],                       # record mode only offline
               ["--guard", "--log", "g", "--offline-fake", "k"],                 # offline guard must record
               ["--no-guard-control", "--max-hold-s", "0"]]
        for argv in bad:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as e:
                    H.parse(argv)
                self.assertEqual(e.exception.code, H.EXIT_ARGS)

    # ------------------------------------------------------------------ the host's refusal paths (fakes, in-process)
    REAL_ARGS = ["--guard", "--log", "g.jsonl", "--max-hold-s", "5"]
    OPTED_IN = {"MSBOT_OS_INPUT_TEST": "1"}            # an injected mapping for run(); os.environ is not touched

    def run_host(self, argv=None, **kw):
        out = []
        kw.setdefault("env", self.OPTED_IN); kw.setdefault("games", lambda: [])
        code = H.run(H.parse(argv or self.REAL_ARGS), out=out.append, **kw)
        return code, out

    def test_refused_without_the_opt_in_before_anything_exists(self):
        code, out = self.run_host(env={}, games=never, keyboard=never, window=never, guard=never)
        self.assertEqual(code, H.EXIT_NOT_ENABLED); self.assertIn(H.EXIT_NOT_ENABLED, H.SKIP_CODES)
        self.assertTrue(out[-1].startswith(f"{H.REFUSED} {H.EXIT_NOT_ENABLED}: "), out)

    def test_refused_when_a_game_window_exists(self):
        code, out = self.run_host(games=lambda: [5], keyboard=never, window=never, guard=never)
        self.assertEqual(code, H.EXIT_GAME); self.assertIn("game client window", out[-1])
        code, _ = self.run_host(games=lambda: never(), keyboard=never, window=never, guard=never)
        self.assertEqual(code, H.EXIT_GAME)                                      # cannot verify -> refused

    def test_refused_when_the_window_is_not_in_front(self):
        kb = FakeKeyboard()
        code, out = self.run_host(keyboard=kb, window=lambda: None, guard=never)
        self.assertEqual(code, H.EXIT_NO_FOREGROUND); self.assertIn("front", out[-1])
        self.assertEqual(kb.events, [("up", H.KEY)])                             # a harmless key-up only

    def test_refused_when_the_guard_does_not_arm(self):
        kb, g, w = FakeKeyboard(), FakeGuard(arms=False), FakeWin()
        code, out = self.run_host(keyboard=kb, window=lambda: w, guard=g)
        self.assertEqual(code, H.EXIT_NO_GUARD); self.assertNotIn(code, H.SKIP_CODES)
        self.assertEqual(kb.events, [("up", H.KEY)]); self.assertNotIn(("disarm",), g.calls); self.assertTrue(w.closed)
        self.assertNotIn(H.HELD, out)

    def test_refused_when_input_is_owned_or_the_window_lost_the_front(self):
        for err, want in ((InputOwnedElsewhere("owned elsewhere"), H.EXIT_OWNED), (None, H.EXIT_NO_FOREGROUND)):
            with self.subTest(want=want):
                kb, g, w = FakeKeyboard(down_error=err), FakeGuard(), FakeWin(front=err is not None)
                code, out = self.run_host(keyboard=kb, window=lambda: w, guard=g)
                self.assertEqual(code, want)
                self.assertEqual(kb.events, [("up", H.KEY)])                     # no key-down, a key-up
                self.assertEqual(g.calls[-1], ("disarm",))                       # our key is up: clean stop
                self.assertEqual(g.calls[0], ("new", [H.KEY], "g.jsonl", None))

    def test_a_failed_own_key_up_leaves_the_guard_armed(self):
        kb, g = FakeKeyboard(down_error=OSError("SendInput failed"), up_error=OSError("SendInput failed")), FakeGuard()
        code, out = self.run_host(keyboard=kb, window=FakeWin, guard=g)
        self.assertEqual(code, H.EXIT_ERROR)
        self.assertNotIn(("disarm",), g.calls); self.assertEqual(g.state, "armed")   # it releases when we exit

    def test_a_clean_stop_releases_then_disarms(self):
        for lines, cause in ((["noise\n", "STOP\n"], "stop"), ([], "end of input")):
            with self.subTest(cause=cause):
                kb, g = FakeKeyboard(), FakeGuard()
                code, out = self.run_host(keyboard=kb, window=FakeWin, guard=g, lines=lines)
                self.assertEqual(code, H.EXIT_OK)
                self.assertEqual(out, [f"HOST {os.getpid()}", f"FOREGROUND {FakeWin.hwnd}", "ARMED", H.HELD,
                                       f"{H.CLEAN} {cause} disarmed=True"])
                self.assertEqual(kb.events, [("down", H.KEY), ("up", H.KEY), ("release_owner",)])
                self.assertEqual([c[0] for c in g.calls], ["new", "start", "disarm"])

    def test_the_hold_is_bounded(self):
        kb, stdin = FakeKeyboard(), Blocking()
        self.addCleanup(stdin.ev.set)
        code, out = self.run_host(["--no-guard-control", "--max-hold-s", "0.1"], keyboard=kb, window=FakeWin,
                                  guard=never, lines=stdin)
        self.assertEqual((code, out[-1]), (H.EXIT_OK, f"{H.CLEAN} max hold time disarmed=None"))
        self.assertEqual(kb.events[:2], [("down", H.KEY), ("up", H.KEY)])

    # ------------------------------------------------------------------ the real class's handling of the host (fakes)
    def test_the_real_class_skips_on_host_preconditions_and_fails_otherwise(self):
        t = TestRealKeyRelease("test_a_kill_the_guard_releases_the_key")        # constructed only; setUp never runs

        class Host:
            def __init__(self, line, why, lines=()):
                self.r, self.lines = (line, why), list(lines)
                self.value = lambda prefix: HostProcess.value(self, prefix)

            def wait_for(self, word, timeout):
                return self.r

        class Keys:
            def __init__(self, waited):
                self.waited = waited

            def wait(self, down, timeout):
                return self.waited
        t.keys = Keys(0.0)
        for code in sorted(H.SKIP_CODES):
            with self.subTest(code=code), self.assertRaises(unittest.SkipTest):
                t.held(Host(None, f"{H.REFUSED} {code}: why"))
        for why in (f"{H.REFUSED} {H.EXIT_NO_GUARD}: not armed", f"{H.REFUSED} {H.EXIT_ERROR}: boom",
                    "the host ended (exit code 1) before HELD", "no HELD line within 30 s"):
            with self.subTest(why=why), self.assertRaises(AssertionError):
                t.held(Host(None, why))
        self.assertEqual(t.held(Host(H.HELD, None, ["HOST 11", "FOREGROUND 5", "ARMED 4321", H.HELD])), 4321)
        self.assertIsNone(t.held(Host(H.HELD, None, ["HOST 11", "FOREGROUND 5", H.HELD])))
        t.keys = Keys(None)                                                      # HELD but the OS does not read it down
        with self.assertRaises(AssertionError):
            t.held(Host(H.HELD, None, ["ARMED 4321", H.HELD]))

    def test_refusal_codes_and_key_state_polling(self):
        self.assertEqual(refusal_code(f"{H.REFUSED} {H.EXIT_OWNED}: owned"), H.EXIT_OWNED)
        self.assertIsNone(refusal_code("the host ended")); self.assertIsNone(refusal_code(None))
        ks = KeyState.__new__(KeyState)                                         # no user32: a scripted state
        states = iter([True, True, False])
        ks.is_down = lambda: next(states, False)
        self.assertIsNotNone(ks.wait(False, 1.0))
        ks.is_down = lambda: True
        self.assertIsNone(ks.wait(False, 0.05))

    # ------------------------------------------------------------------ host + guard end to end, guard in record mode
    NO_OPT_IN = {k: v for k, v in os.environ.items() if k != "MSBOT_OS_INPUT_TEST"}   # for the CHILD only

    def test_the_real_host_refuses_without_the_opt_in(self):
        log = self.tmp / "guard.jsonl"
        h = HostProcess(["--guard", "--log", str(log)], self.tmp, env=self.NO_OPT_IN); self.addCleanup(h.close)
        line, why = h.wait_for(H.HELD, HELD_WAIT_S)
        self.assertIsNone(line); self.assertEqual(refusal_code(why), H.EXIT_NOT_ENABLED, why)
        self.assertEqual(h.p.wait(20), H.EXIT_NOT_ENABLED)
        self.assertEqual(h.lines[1:], [why]); self.assertFalse(log.exists())    # no window, no guard, no keyboard

    def e2e(self, *mode):
        keys, rec, log = self.tmp / "keys.jsonl", self.tmp / "released.jsonl", self.tmp / "guard.jsonl"
        args = list(mode) + ["--offline-fake", str(keys)]
        if "--guard" in mode:
            args += ["--log", str(log), "--record", str(rec)]
        h = HostProcess(args, self.tmp, env=self.NO_OPT_IN); self.addCleanup(h.close)
        line, why = h.wait_for(H.HELD, HELD_WAIT_S)
        self.assertIsNotNone(line, why)
        return h, keys, rec, log

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_e2e_kill_the_guard_records_pagedown(self):
        h, keys, rec, log = self.e2e("--guard")
        time.sleep(0.3)
        self.assertEqual(read_jsonl(rec), [])                                    # nothing while the host lives
        h.kill()
        r = wait_until(lambda: read_jsonl(rec), 10)
        self.assertEqual([x["released"] for x in r], [[H.KEY]])
        ev = wait_until(lambda: [e for e in read_jsonl(log) if e["event"] == "released"] and read_jsonl(log), 5)
        self.assertEqual([e["event"] for e in ev], ["armed", "released"])
        self.assertEqual((ev[1]["keys"], ev[1]["failed"], ev[1]["reason"], ev[1]["host"]),
                         ([H.KEY], [], REASON, h.value("HOST")))
        self.assertTrue(process_gone(h.value("ARMED"), 5), "the guard did not end after releasing")
        self.assertEqual([list(k)[0] for k in read_jsonl(keys)], ["down"])      # the host never released it itself

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles")
    def test_e2e_clean_the_guard_records_nothing(self):
        h, keys, rec, log = self.e2e("--guard")
        h.stop()
        line, why = h.wait_for(H.CLEAN, 15)
        self.assertEqual(line, f"{H.CLEAN} stop disarmed=True", why)
        self.assertEqual(h.p.wait(20), H.EXIT_OK)
        self.assertEqual([e["event"] for e in read_jsonl(log)], ["armed", "disarmed"])
        self.assertEqual(read_jsonl(rec), [])
        self.assertEqual([list(k)[0] for k in read_jsonl(keys)], ["down", "up"])

    def test_e2e_control_without_a_guard(self):
        h, keys, rec, log = self.e2e("--no-guard-control")
        self.assertFalse([x for x in h.lines if x.startswith("ARMED")])
        h.kill()
        self.assertEqual([list(k)[0] for k in read_jsonl(keys)], ["down"])      # nobody released it
        self.assertFalse(log.exists() or rec.exists())


if __name__ == "__main__":
    unittest.main()
