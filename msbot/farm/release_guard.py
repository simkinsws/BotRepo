"""Out-of-process key release for an input host that dies abruptly (a dead man's switch).

The gap it closes: every in-process stop path (leases + watchdog, F12 emergency stop, release_all on stop / error /
atexit) needs the process to be alive. A native crash, a fail-fast exit or a kill leaves the keys it held DOWN at OS
level. The lab batch supervisor already releases keys from a separate process after every session; this module gives
the same protection to any input host, also when no supervisor runs or when it dies together with its session.

How: the host starts ONE small guard process before it may send keys. The guard holds a handle to the host process
and waits. Nothing else: it never sends a key-down, reads no screen and takes no decision.
  - host ends its input normally: it releases its own keys, then tells the guard CLEAN -> the guard exits, sends nothing
  - host process ends WITHOUT having said CLEAN (crash, kill, fail-fast): the guard sends key-UP for the host's keys
    - the same ungated key-up primitive the batch supervisor uses (msbot.farm.input.Win32Keyboard.up) - and exits
Key-ups are harmless when nothing is held and are never gated anywhere in this project.

Fail closed on both sides: a host that cannot start the guard must not send keys (the session tool refuses input);
a guard that cannot watch its host treats it as gone and releases.

Limits (not solved here): if the guard process itself is killed together with the host (a job object that kills the
whole process tree, a machine shutdown), nothing is released. The guard is started outside the host's console and,
where the job allows it, outside its job to make that unlikely.

Frozen single-EXE builds have no `python -m`: the EXE's entry point must call `dispatch()` first (see command())."""
import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

CLEAN, READY = "CLEAN", "READY"
EXIT_CLEAN, EXIT_RELEASED = 0, 3
FROZEN_FLAG = "--msbot-release-guard"
ROOT = Path(__file__).resolve().parents[2]
_SYNCHRONIZE, _WAIT_OBJECT_0 = 0x00100000, 0x0
_NO_WINDOW, _NEW_GROUP, _BREAKAWAY = 0x08000000, 0x00000200, 0x01000000


# ---------------------------------------------------------------------------------------------- guard process
def _open_process(pid):
    """A SYNCHRONIZE handle to the host, or None (then the host counts as gone)."""
    if sys.platform != "win32":
        return None
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    return k.OpenProcess(_SYNCHRONIZE, False, int(pid)) or None


def _ended(handle, wait_ms):
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]; k.WaitForSingleObject.restype = ctypes.c_uint32
    return k.WaitForSingleObject(ctypes.c_void_p(handle), int(wait_ms)) == _WAIT_OBJECT_0


def release(keys, record=None):
    """Key-UP for every key; returns the keys whose release failed. record (TESTS ONLY): write what would be released
    to this file and send nothing."""
    if record:
        with open(record, "a", encoding="utf-8") as f:
            f.write(json.dumps({"released": list(keys), "t": time.time()}) + "\n")
        return []
    from msbot.farm.input import Win32Keyboard
    kb, failed = Win32Keyboard(), []
    for k in keys:
        try:
            kb.up(k)
        except Exception:                                            # keep releasing the others
            failed.append(k)
    return failed


def main(argv=None):
    ap = argparse.ArgumentParser(description="key release guard (started by an input host; not for manual use)")
    ap.add_argument("--pid", type=int, required=True); ap.add_argument("--keys", required=True)
    ap.add_argument("--log", default=None); ap.add_argument("--record", default=None)
    a = ap.parse_args(argv)
    keys = [k for k in a.keys.split(",") if k]

    def note(event, **kw):
        if a.log:
            try:
                with open(a.log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(t=round(time.time(), 3), event=event, host=a.pid, **kw)) + "\n")
            except OSError:
                pass

    if not a.record:
        import msbot.farm.input  # noqa: F401  (fail now, not at release time, if the key-up primitive cannot load)
    clean = threading.Event()

    def listen():
        for line in sys.stdin:                                       # ends at EOF: the host closed the pipe or is gone
            if line.strip() == CLEAN:
                clean.set(); return

    reader = threading.Thread(target=listen, name="guard-stdin", daemon=True); reader.start()
    handle = _open_process(a.pid)
    note("armed", keys=keys, watching=handle is not None)
    print(READY, flush=True)
    while handle is not None and not clean.is_set():
        if _ended(handle, 50):
            break
    reader.join(timeout=0.5)                                         # a CLEAN written just before a normal exit counts
    if clean.is_set():
        note("disarmed"); return EXIT_CLEAN
    failed = release(keys, a.record)
    note("released", keys=keys, failed=failed, reason="host process ended without a clean stop" if handle is not None
         else "host process could not be watched")
    return EXIT_RELEASED


def dispatch(argv=None):
    """For the entry point of a frozen single-EXE build: runs the guard and exits when the EXE was started as one."""
    argv = sys.argv if argv is None else argv
    if len(argv) > 1 and argv[1] == FROZEN_FLAG:
        sys.exit(main(argv[2:]))


# ---------------------------------------------------------------------------------------------- host side
def command(pid, keys, log=None, record=None):
    base = [sys.executable, FROZEN_FLAG] if getattr(sys, "frozen", False) else [sys.executable, "-m", "msbot.farm.release_guard"]
    cmd = base + ["--pid", str(pid), "--keys", ",".join(keys)]
    return cmd + (["--log", str(log)] if log else []) + (["--record", str(record)] if record else [])


class ReleaseGuard:
    """Host side. start() before any key may be sent; disarm() after the host released its own keys."""

    def __init__(self, keys, log=None, record=None, pid=None):
        import os
        self.keys, self.log, self.record = list(keys), log, record
        self.pid = os.getpid() if pid is None else pid
        self.proc, self.state = None, "not started"

    def start(self, timeout=8.0):
        """True once the guard process holds the host's handle and said READY. False: no guard - do not send keys."""
        cmd = command(self.pid, self.keys, self.log, self.record)
        kw = dict(cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        flags = [_NO_WINDOW | _NEW_GROUP | _BREAKAWAY, _NO_WINDOW | _NEW_GROUP] if sys.platform == "win32" else [0]
        for f in flags:                                              # outside the host's job where the job allows it
            try:
                self.proc = subprocess.Popen(cmd, creationflags=f, **kw); break
            except OSError:
                self.proc = None
        if self.proc is None:
            self.state = "could not be started"; return False
        got = []
        t = threading.Thread(target=lambda: got.append(self.proc.stdout.readline()), daemon=True); t.start()
        t.join(timeout)
        if not got or got[0].strip() != READY:
            self.state = "did not become ready"
            try:
                self.proc.kill()
            except OSError:
                pass
            self._close(self.proc.stdin, self.proc.stdout)
            return False
        self._close(self.proc.stdout)                                # the guard says nothing after READY
        self.state = "armed"
        return True

    @staticmethod
    def _close(*pipes):
        for p in pipes:
            try:
                p.close()
            except (OSError, ValueError):
                pass

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def disarm(self, timeout=5.0):
        """The host's keys are released and its input has ended: the guard exits without sending anything.
        True if it confirmed (exit code 0)."""
        if self.proc is None:
            return False
        try:
            self.proc.stdin.write(CLEAN + "\n"); self.proc.stdin.flush(); self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            rc = self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.state = "did not confirm the clean stop"; return False
        self.state = "disarmed" if rc == EXIT_CLEAN else f"ended with code {rc}"
        return rc == EXIT_CLEAN

    def status(self):
        return dict(state=self.state, guard_pid=None if self.proc is None else self.proc.pid, keys=len(self.keys))


if __name__ == "__main__":
    sys.exit(main())
