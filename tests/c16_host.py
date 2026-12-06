"""C-16 key-release test HOST: a child process of tests/test_release_guard_os.py. Never the game; not for manual use.

Started as `python -m tests.c16_host ...` with cwd = the repository root. It plays an input host that dies abruptly
while holding a key, so the test can check that the UNMODIFIED out-of-process guard (msbot/farm/release_guard.py)
releases it through the real key-up primitive (Win32Keyboard.up).

Real run (the test's TestRealKeyRelease, opt-in MSBOT_OS_INPUT_TEST=1 only):
  0. print "HOST <pid>" (this interpreter's pid: the one the guard watches; a venv python.exe launcher may sit above it)
  1. refuse unless real OS input tests are enabled and no game client window exists (Cosmic lab client or Classic by
     readable process name, a visible window titled exactly "MapleStory", or an unreadable process whose window title
     contains "MapleStory": fail closed; see game_windows)
  2. open OUR OWN Qt test window and bring it to the front (the tests/test_os_input.py loop, ~3 s; the parent has
     called AllowSetForegroundWindow for this pid); else refuse, naming the process whose window is in front
  3. --guard: start ReleaseGuard([KEY]) and wait until it is armed; no guard -> refuse (nothing sent)
  4. press KEY down ONLY through Win32Keyboard(authorize=<our own window is the foreground window>): the session-wide
     input owner and that foreground check are verified at the key-down, so the key-down can only reach this window
  5. print HELD and idle until the parent kills us, or until a STOP line / the end of stdin / --max-hold-s:
     then release KEY ourselves, disarm the guard, print CLEAN and exit 0 (a clean stop)
Any refusal or error: FIRST send key-up for KEY (harmless when nothing is held), then print
"REFUSED <code>: <reason> (<what was sent>)" (a broken stdout cannot skip the key-up) and exit with <code>. The guard
is disarmed only after our own key-up succeeded; otherwise it stays armed and releases the key when we exit.
The parent starts this host in its own process group (console Ctrl+C does not reach it); if the parent dies, the end of
stdin is a clean stop (our own key-up).

Offline run (--offline-fake, the test's offline class only): no window, no SendInput, no window enumeration; the key
events go to a file and the guard must run in its existing --record mode (it then writes what it WOULD release)."""
import argparse
import ctypes
import json
import os
import sys
import threading
import time

from msbot.farm.input import CLASSIC_GAME_EXE, LAB_GAME_EXE, InputOwnedElsewhere, InputRefused

KEY = "pagedown"     # the C-16 test key: a navigation key (scan 0x51 extended = VK_NEXT); no text, no game binding
VK = 0x22            # VK_NEXT: the virtual key GetAsyncKeyState reads for KEY
TITLE = "msbot C-16 key-release test (not the game)"
GAMES = (LAB_GAME_EXE, CLASSIC_GAME_EXE)                     # "no game active": neither client may have a window
GAME_TITLE = "maplestory"     # by title too (game_windows): the exact game title, or contained when the name is unreadable
FRONT_TRIES = 150             # the tests/test_os_input.py loop (50 x 20 ms there), here about 3 s
EXIT_OK, EXIT_ARGS, EXIT_NO_FOREGROUND, EXIT_OWNED, EXIT_GAME, EXIT_NOT_ENABLED, EXIT_NO_GUARD, EXIT_ERROR = \
    0, 2, 4, 5, 6, 7, 8, 9
SKIP_CODES = {EXIT_NO_FOREGROUND, EXIT_OWNED, EXIT_GAME, EXIT_NOT_ENABLED}    # a precondition, not a guard failure
HELD, CLEAN, REFUSED, STOP = "HELD", "CLEAN", "REFUSED", "STOP"


# ---------------------------------------------------------------------------------------------- preconditions
def top_level_windows():
    """[(hwnd, visible, title)] for every top-level window (EnumWindows; reads only)."""
    from ctypes import wintypes
    u, out = ctypes.WinDLL("user32"), []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(max(n, 0) + 1)
        if n > 0:
            u.GetWindowTextW(hwnd, buf, n + 1)
        out.append((int(hwnd or 0), bool(u.IsWindowVisible(hwnd)), buf.value)); return True
    if not u.EnumWindows(proto(cb), 0):
        raise OSError("EnumWindows failed")
    return out


def game_windows(enum=None, process_name=None):
    """Descriptions of top-level windows that may belong to a game client (fail closed). A window matches when:
      - its readable process name is either client; OR
      - it is visible and its title, stripped and case-insensitive, EQUALS GAME_TITLE (the game's own window title, as
        msbot/capture.py WindowSource prefers it: browser tabs, folders and consoles only CONTAIN the word); OR
      - its process name is UNREADABLE (None or an error) and its title CONTAINS GAME_TITLE.
    enum / process_name are injectable for tests."""
    enum = enum or top_level_windows
    if process_name is None:
        from msbot.capture import window_process_name as process_name
    found = []
    for hwnd, visible, title in enum():
        try:
            name = (process_name(hwnd) or "").strip().lower()
        except Exception:
            name = ""
        t = (title or "").strip().lower()
        if name in GAMES or (visible and t == GAME_TITLE) or (not name and GAME_TITLE in t):
            found.append(f"{name or 'process name unreadable'} {title!r}")
    return found


def owner_free(owner_factory=None):
    """True if the session-wide input owner can be acquired (it is released again at once)."""
    if owner_factory is None:
        from msbot.farm.input import InputOwner as owner_factory
    o = owner_factory()
    if not o.acquire():
        return False
    o.release()
    return True


def precondition_failure(games=game_windows, free=owner_free):
    """None if the test may start; otherwise why not. Checked BEFORE anything is sent."""
    try:
        found = games()
    except Exception as e:                                       # cannot verify -> do not start
        return f"cannot verify that no game client window exists ({e!r})"
    if found:
        return (f"a game client window may be open ({len(found)}: {'; '.join(found[:3])}): close both game clients "
                f"first")
    try:
        ok = free()
    except Exception as e:
        return f"cannot verify the input owner ({e!r})"
    if not ok:
        return "game input is owned by another controller (a bot loop, session or tool)"
    return None


# ---------------------------------------------------------------------------------------------- windows and keyboards
def foreground_process(user32=None, process_name=None):
    """The foreground window's process name, for a refusal message (reads only), or 'unknown'."""
    try:
        u = user32 or ctypes.WinDLL("user32")
        if process_name is None:
            from msbot.capture import window_process_name as process_name
        return process_name(u.GetForegroundWindow()) or "unknown"
    except Exception:
        return "unknown"


class NoFront(Exception):
    """The test window did not reach the front; .owner = the process name of the window that is in front."""

    def __init__(self, owner):
        super().__init__(owner); self.owner = owner


class OwnWindow:
    """OUR OWN Qt test window, brought to the front with the tests/test_os_input.py loop (FRONT_TRIES times)."""

    def __init__(self):
        from PySide6.QtWidgets import QApplication, QWidget
        self.app = QApplication.instance() or QApplication([])
        self.w = QWidget(); self.w.setWindowTitle(TITLE); self.w.resize(420, 120); self.w.show()
        self.hwnd = int(self.w.winId())
        self.u = ctypes.WinDLL("user32")
        for _ in range(FRONT_TRIES):
            self.w.raise_(); self.w.activateWindow(); self.u.SetForegroundWindow(self.hwnd); self.app.processEvents()
            time.sleep(0.02)
            if self.u.GetForegroundWindow() == self.hwnd:
                break

    def is_foreground(self):
        return self.u.GetForegroundWindow() == self.hwnd

    def pump(self):
        self.app.processEvents()

    def close(self):
        self.w.close(); self.app.processEvents()


def own_window():
    """The test window if it reached the foreground; else it is closed again and NoFront is raised.
    (No AttachThreadInput fallback: attaching to another process's input thread shares its key state.)"""
    w = OwnWindow()
    if w.is_foreground():
        return w
    owner = foreground_process()
    w.close()
    raise NoFront(owner)


class FakeWindow:
    """OFFLINE ONLY (--offline-fake): no window at all."""
    hwnd = 0

    def is_foreground(self):
        return True

    def pump(self):
        pass

    def close(self):
        pass


class FileKeyboard:
    """OFFLINE ONLY (--offline-fake): writes key events to a file, never calls SendInput. Gated like Win32Keyboard."""

    def __init__(self, path, authorize):
        self.path, self.authorize = path, authorize

    def _note(self, what, key):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({what: key, "t": time.time()}) + "\n")

    def down(self, key):
        if not self.authorize():
            raise InputRefused(f"key-down '{key}' refused: not the foreground test window")
        self._note("down", key)

    def up(self, key):
        self._note("up", key)

    def release_owner(self):
        pass


def real_keyboard(authorize):
    """The real keyboard: every key-down needs the input owner AND our own window in front (the test_os_input rule)."""
    from msbot.farm.input import Win32Keyboard
    return Win32Keyboard(authorize=authorize)


def guard_factory(keys, log=None, record=None):
    from msbot.farm.release_guard import ReleaseGuard
    return ReleaseGuard(keys, log=log, record=record)


# ---------------------------------------------------------------------------------------------- the host
def parser():
    ap = argparse.ArgumentParser(prog="python -m tests.c16_host",
                                 description="C-16 key-release test host (started by tests.test_release_guard_os)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--guard", action="store_true", help="start the release guard before the key-down")
    mode.add_argument("--no-guard-control", action="store_true", help="control: hold the key WITHOUT a guard")
    ap.add_argument("--log", default=None, help="the guard's event log (required with --guard)")
    ap.add_argument("--max-hold-s", type=float, default=30.0, help="release cleanly after this long (default 30)")
    ap.add_argument("--offline-fake", default=None, metavar="KEYS_FILE",
                    help="OFFLINE TESTS ONLY: no window, no SendInput; key events are written to KEYS_FILE")
    ap.add_argument("--record", default=None, help="OFFLINE TESTS ONLY (with --offline-fake): the guard's record file")
    return ap


def parse(argv):
    """Parsed arguments; SystemExit(EXIT_ARGS) on an invalid combination (argparse's own exit code is 2 as well)."""
    ap = parser()
    a = ap.parse_args(argv)
    if a.guard and not a.log:
        ap.error("--guard needs --log")
    if a.record and not a.offline_fake:
        ap.error("--record is for offline tests only (with --offline-fake): a real run must really release")
    if a.offline_fake and a.guard and not a.record:
        ap.error("--offline-fake with --guard needs --record (the guard must not send real key-ups offline)")
    if not a.max_hold_s > 0:
        ap.error("--max-hold-s must be > 0")
    return a


def stop_signal(lines):
    """An Event set (with .cause) on a STOP line or at the end of `lines` (the parent closed the pipe or is gone)."""
    ev = threading.Event(); ev.cause = None

    def read():
        try:
            for line in lines:
                if line.strip() == STOP:
                    ev.cause = "stop"; ev.set(); return
        except (OSError, ValueError):
            pass
        ev.cause = "end of input"; ev.set()
    threading.Thread(target=read, name="c16-stdin", daemon=True).start()
    return ev


class _Refused(Exception):
    def __init__(self, code, why):
        super().__init__(why); self.code, self.why = code, why


class _State:
    kb = guard = win = None
    pressed = False


def _refuse(st, code, why, say):
    """Key-up FIRST (a broken stdout must never skip it), then the guard, then the report, then the window."""
    sent, released = "nothing was sent", st.kb is None               # no keyboard: nothing can have been sent
    if st.kb is not None:
        try:
            st.kb.up(KEY); released = True                           # harmless when nothing is held
            sent = ("the key was pressed, then released by our own key-up" if st.pressed
                    else "no key-down; only a harmless key-up was sent")
        except Exception as e:
            sent = f"our key-up failed ({e!r}); an armed guard releases the key when this process ends"
    if st.guard is not None and st.guard.state == "armed" and released:
        st.guard.disarm()                                            # our key is up: a clean stop
    # own key-up failed: the guard stays armed and releases the key when this process ends
    try:
        say(f"{REFUSED} {code}: {why} ({sent})")
    except Exception:
        pass
    if st.win is not None:
        try:
            st.win.close()
        except Exception:
            pass
    return code


def _start_guard(g, win):
    """g.start() while the test window keeps processing its messages (no 'not responding' ghost window)."""
    res = []
    t = threading.Thread(target=lambda: res.append(g.start()), name="c16-guard-start", daemon=True); t.start()
    while t.is_alive():
        win.pump(); time.sleep(0.01)
    return bool(res and res[0])


def _host(a, st, say, lines, env, games, window, keyboard, guard, clock, front_owner):
    fake = a.offline_fake is not None
    say(f"HOST {os.getpid()}")
    if not fake:
        if env.get("MSBOT_OS_INPUT_TEST") != "1":
            raise _Refused(EXIT_NOT_ENABLED, "real OS input tests are not enabled")
        try:
            found = (games or game_windows)()
        except Exception as e:
            raise _Refused(EXIT_GAME, f"cannot verify that no game client window exists ({e!r})")
        if found:
            raise _Refused(EXIT_GAME, f"a game client window may be open ({'; '.join(found[:3])})")
    authorize = lambda: st.win is not None and st.win.is_foreground()               # noqa: E731
    st.kb = (keyboard or (lambda auth: FileKeyboard(a.offline_fake, auth) if fake else real_keyboard(auth)))(authorize)
    try:
        st.win = (window or (FakeWindow if fake else own_window))()
    except NoFront as e:
        raise _Refused(EXIT_NO_FOREGROUND, f"Windows did not bring the test window to the front (the foreground "
                                           f"window belongs to {e.owner})")
    if st.win is None:
        raise _Refused(EXIT_NO_FOREGROUND, "Windows did not bring the test window to the front")
    say(f"FOREGROUND {st.win.hwnd}")
    if a.guard:
        st.guard = (guard or guard_factory)([KEY], log=a.log, record=a.record)
        if not _start_guard(st.guard, st.win):
            raise _Refused(EXIT_NO_GUARD, f"the release guard is not armed ({st.guard.state})")
        say(f"ARMED {getattr(getattr(st.guard, 'proc', None), 'pid', '')}".rstrip())
    try:
        st.kb.down(KEY)
    except InputOwnedElsewhere as e:
        raise _Refused(EXIT_OWNED, str(e))
    except InputRefused as e:
        raise _Refused(EXIT_NO_FOREGROUND, f"{e} (the test window lost the front to {front_owner()})")
    st.pressed = True
    try:
        say(HELD)
    except Exception as e:                                           # -> _refuse: our key-up comes first
        raise _Refused(EXIT_ERROR, f"could not report {HELD} ({e!r})")
    stop, end = stop_signal(lines), clock() + a.max_hold_s
    while not stop.is_set() and clock() < end:
        st.win.pump(); time.sleep(0.01)
    cause = stop.cause if stop.is_set() else "max hold time"
    st.kb.up(KEY)                                                    # a failure -> _refuse: the guard stays armed
    disarmed = st.guard.disarm() if st.guard is not None else None
    st.kb.release_owner(); st.win.close()
    say(f"{CLEAN} {cause} disarmed={disarmed}")
    return EXIT_OK if disarmed in (True, None) else EXIT_NO_GUARD


def run(a, out=print, lines=None, env=None, games=None, window=None, keyboard=None, guard=None, clock=time.monotonic,
        front_owner=foreground_process):
    """The host. Returns its exit code. Everything outside is injectable so the offline class can drive it with fakes."""
    say = (lambda s: out(s, flush=True)) if out is print else out
    st = _State()
    try:
        return _host(a, st, say, sys.stdin if lines is None else lines, os.environ if env is None else env,
                     games, window, keyboard, guard, clock, front_owner)
    except _Refused as r:
        return _refuse(st, r.code, r.why, say)
    except Exception as e:
        return _refuse(st, EXIT_ERROR, f"unexpected error ({e!r})", say)


def main(argv=None):
    return run(parse(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    sys.exit(main())
