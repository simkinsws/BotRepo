"""Windows keyboard input for Phase 2 (the ONLY module that sends input).

Safety properties (all unit-tested with a fake keyboard):
  * every key-down is preceded by a foreground check of the game window; nothing is sent otherwise
  * pulses: key-up is sent in `finally`, even on errors; a pulse holds a lease for its own duration, so the lease
    watchdog never cuts it short (before 2026-11-30 an 80 ms jump pulse was released after ~30 ms while the watchdog ran)
  * held keys (hold / hold_set) are only kept under a short lease renewed by fresh decisions; the watchdog releases a
    key when its lease ends, when the game leaves the foreground or when the emergency stop latches
  * CONCURRENT ACTIONS (D65, 2026-11-30): several NON-conflicting keys may be held together (hold_set: movement + up,
    plus pulses such as jump); conflicting keys (left+right, up+down) are refused fail-closed (everything released);
    a pulse of a key that is held or conflicts with a held key is refused
  * release_all() on stop / error / emergency stop / program exit (atexit)
  * emergency stop is LATCHED (stays on until reset by the user), triggered by the UI or a global hotkey (F12,
    polled with GetAsyncKeyState so it works while the game has focus); it interrupts a running pulse at once
  * sending a key never means the game accepted it - the farm loop verifies movement from later observations
  * S1 (D38, 2026-11-27) ENVIRONMENT GATE, fail closed: automated input is accepted for the authorized Cosmic lab or
    for an approved Classic 1366x768 client. Every accepted target is checked at START and on every key-down. Every
    other or unverifiable process is refused, whatever mode the UI selected. Enforced twice:
    at START (input_blocked_reason) and on EVERY key-down inside Win32Keyboard (authorized_foreground: the foreground
    window's process is re-verified). Anything that cannot be verified counts as NOT authorized. Key-ups are always
    allowed: they only release keys this program pressed (in the lab client).
  * STUCK-KEY P0, PART A ONLY (user-approved 0.1.3-perf1, 2026-12-08; design: poc_out/p0_installed/stuck_key_20261208/
    CORRECTION_PROPOSAL.md revision 2.2, Levels 0 and 1). Part A REPORTS and HARDENS; it does NOT resolve the
    2026-12-08 incident class (a key-up lost while the game was away, then the run ended away): only a post-run option
    (Part B, NOT approved) could clear that automatically. Nothing is ever sent after a run's stop has begun.
    - Level 0: a key-up counts as "sent with the game in front" ONLY if the pinned game window (PinnedGame: hwnd AND
      the game's process id) was the foreground window immediately before AND after the send and nothing raised
      (Win32Keyboard raises when SendInput does not return 1). Any other key-up leaves the key PENDING in ONE
      process-wide KeyRegistry (in memory only). Stop texts name pending keys and the remedy instead of "all keys
      released" (stop_text), the run summary lists them, and each such key-up is logged with the CATEGORY of the
      window in front only (never a process name or title). Never "confirmed": nothing proves the game acted on it.
    - Level 1: during an authorized run ONLY (the engine's `accepting` flag, set by start_watchdog, cleared FIRST by
      every stop), with the game in front, reconfirm() sends one more key-UP per pending key of the run's game window
      - from the watchdog and from hold_set / pulse just before a key-down; never a key-down, never for a held key,
      never from release_all, the E-stop, F12 or atexit (they are unchanged apart from the registry bookkeeping);
      bounded to RESEND_CAP re-sends per key per game-in-front episode, with rate-limited evidence (review MINOR-2).
    - Review fixes (2026-12-08): pending entries are bound to the game window's process id (MINOR-4); the evidence
      tells an unreadable token apart from an elevated one (MINOR-1); every user-facing release claim is worded from
      the registry (stop_text, KeyRegistry.texts / note, push_text; MAJOR-1, MINOR-3).
    - Only an engine on the REAL Win32Keyboard with an injected PinnedGame touches the registry; the no-key run, fake
      keyboards and every other engine behave exactly as before. The release guard (release_guard.py) is unchanged."""
import atexit
import ctypes
import logging
import os
import re
import sys
import threading
import time
from contextlib import nullcontext
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger("msbot.input")
MAX_PULSE_S = 0.5
# S4 fixed F12 (owner decision B1, 2026-12-10; ESTOP_VK_CORRECTION_PROPOSAL.md C1): the emergency stop hotkey is ALWAYS
# F12. Every start_hotkey caller passes this constant; no setting (farm.json's estop_vk included) drives the hotkey.
ESTOP_VK = 0x7B
LAB_GAME_EXE = "heavenms-localhost-window.exe"   # Cosmic lab client process
CLASSIC_GAME_EXE = "maplestory.exe"              # MapleStory Classic client, accepted when app approval and guards pass


class InputRefused(PermissionError):
    """A key-down was refused by the S1 environment gate (nothing was sent)."""


def environment_blocked_reason():
    """The environment gate: Windows, Cosmic lab/release, or a separately approved Classic target."""
    if sys.platform != "win32":
        return "automated input needs Windows: no input is sent"
    from .. import release
    if release.is_release():
        from . import lab_verification
        if lab_verification.blocked_reason() is None:
            return None
        return "automated input is not available in this build. No input is sent."
    from ..maplib import lab_mode
    if lab_mode():
        return None
    return "automated input is disabled: only the Cosmic lab launcher or an approved Classic client may send keys."


def classic_input_authorized(env=None):
    """Whether the reviewed app capability permits a Classic target."""
    from ..smart_patrol.app_config import classic_input_authorized as _authorized
    return bool(_authorized(env))


def target_blocked_reason(process_name):
    """Allow the Cosmic lab client, or an approved Classic process target."""
    name = (process_name or "").lower()
    if not name:
        return "the target window's process cannot be verified: no input is sent"
    if name == CLASSIC_GAME_EXE:
        if classic_input_authorized():
            return None
        return ("the target is MapleStory Classic (maplestory.exe): Classic input requires explicit "
                "authorization in this source session")
    if name != LAB_GAME_EXE:
        return f"the target process {name} is not the authorized Cosmic lab client ({LAB_GAME_EXE}): no input is sent"
    return None


def _foreground_hwnd():
    return ctypes.WinDLL("user32").GetForegroundWindow()


def authorized_foreground(hwnd=None, foreground=None, process_name=None):
    """Per key-down check: foreground, environment and target process are checked fail-closed."""
    try:
        fg = (foreground or _foreground_hwnd)()
        if not fg or (hwnd is not None and fg != hwnd):
            return False
        if process_name is None:
            from ..capture import window_process_name as process_name
        name = (process_name(fg) or "").strip().lower()
        classic = name == CLASSIC_GAME_EXE and classic_input_authorized()
        if classic:
            from .. import release
            if release.is_release():
                from . import lab_verification
                if lab_verification.active_client() != "classic" or lab_verification.blocked_reason() is not None:
                    return False
        elif environment_blocked_reason() is not None:
            return False
        return target_blocked_reason(name) is None
    except Exception:
        log.exception("input authorization check failed - treated as NOT authorized")
        return False

# hardware scan codes (set 1); extended keys need KEYEVENTF_EXTENDEDKEY
SCAN = {"left": (0x4B, True), "right": (0x4D, True), "up": (0x48, True), "down": (0x50, True),
        "ctrl": (0x1D, False), "alt": (0x38, False), "shift": (0x2A, False), "space": (0x39, False),
        "z": (0x2C, False), "x": (0x2D, False), "c": (0x2E, False), "a": (0x1E, False), "s": (0x1F, False),
        "d": (0x20, False),
        # H1 (2026-12-01; reused from the `potions` branch): potion hotkeys (MapleStory quick slots). Scan codes only -
        # every key-down still passes the input owner and the S1 gate (Win32Keyboard.down); no gate is changed.
        "1": (0x02, False), "2": (0x03, False), "3": (0x04, False), "4": (0x05, False), "5": (0x06, False),
        "6": (0x07, False), "7": (0x08, False), "8": (0x09, False), "9": (0x0A, False), "0": (0x0B, False),
        "insert": (0x52, True), "delete": (0x53, True), "home": (0x47, True), "end": (0x4F, True),
        "pageup": (0x49, True), "pagedown": (0x51, True),
        "q": (0x10, False), "w": (0x11, False), "e": (0x12, False), "r": (0x13, False), "f": (0x21, False),
        "g": (0x22, False), "v": (0x2F, False), "b": (0x30, False)}


class InputOwnedElsewhere(InputRefused):
    """I1a (2026-12-01): another controller owns game input."""


class InputOwner:
    """SINGLE INPUT OWNER (I1a, 2026-12-01): at most one controller sends keys to the game at a time - across processes
    (the app's farm loop, a lab session, lab_warp) and within one process. A named Windows mutex in the user's session
    (the msbot/single_instance.py pattern, existence-based: no thread affinity): the owner holds the only handle until it
    releases it or its process ends - the OS then closes the handle, so a crash never leaves input owned. Opening it
    while another handle exists - another process OR another keyboard in this process - is refused, and so is ANY
    failure to verify (fail closed, unlike single_instance's "do not block startup"). Key-ups are never gated."""
    NAME = "Local\\MSFarmBot.InputOwner"
    ERROR_ALREADY_EXISTS = 183

    def __init__(self, name=None):
        self.name = name or self.NAME
        self._h = None

    @property
    def held(self):
        return self._h is not None

    def acquire(self):
        if self._h is not None:
            return True
        if sys.platform != "win32":                              # pragma: no cover - the lab runs on Windows
            return False
        try:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateMutexW.restype = ctypes.c_void_p
            h = k.CreateMutexW(None, False, self.name)
            err = ctypes.get_last_error()
        except Exception:                                        # cannot verify -> not the owner
            return False
        if not h:
            return False
        if err == self.ERROR_ALREADY_EXISTS:
            k.CloseHandle(ctypes.c_void_p(h))
            return False
        self._h = h
        return True

    def release(self):
        h, self._h = self._h, None
        if h is not None and sys.platform == "win32":
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))


class Win32Keyboard:
    """SendInput with scan codes (games reading DirectInput/raw scan codes receive these)."""
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x8

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        # the union must be as large AND as aligned as MOUSEINPUT (32 bytes, 8-byte aligned on x64) -> sizeof(INPUT)
        # is 40 on 64-bit Windows; a wrong size makes SendInput fail with ERROR_INVALID_PARAMETER (found live)
        class _U(ctypes.Union):
            _fields_ = [("pad", ctypes.c_uint64 * 4)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def __init__(self, authorize=None, owner=None):
        """authorize: called before EVERY key-down; default = authorized_foreground (S1 gate, Cosmic lab client
        only). Only tests that send keys into their own test window pass their own check.
        owner (I1a): the InputOwner every key-down must hold first (default: the session-wide one)."""
        if sys.platform != "win32":
            raise RuntimeError("keyboard input needs Windows")
        self.authorize = authorize or authorized_foreground
        self.owner = owner or InputOwner()
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT

    def _send(self, key, up):
        code, ext = SCAN[key]
        ki = self.KEYBDINPUT(0, code, self.KEYEVENTF_SCANCODE | (self.KEYEVENTF_EXTENDEDKEY if ext else 0)
                             | (self.KEYEVENTF_KEYUP if up else 0), 0, 0)
        inp = self.INPUT(); inp.type = 1                         # INPUT_KEYBOARD
        ctypes.memmove(ctypes.addressof(inp.u), ctypes.addressof(ki), ctypes.sizeof(ki))
        n = self.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        if n != 1:
            raise OSError(f"SendInput failed (error {ctypes.get_last_error()}): blocked by UIPI? Run elevated if the "
                          f"game runs as administrator")

    def release_owner(self):
        self.owner.release()

    def down(self, key):
        if not self.owner.acquire():                             # I1a: one input owner at a time, fail closed
            raise InputOwnedElsewhere(f"game input is owned by another controller (another bot loop, session or "
                                      f"tool) - key-down '{key}' refused")
        if not self.authorize():                                 # S1: re-verified on every key-down, fail closed
            raise InputRefused(f"key-down '{key}' refused: the foreground window is not the authorized Cosmic or "
                               f"Classic client")
        self._send(key, False)

    def up(self, key):
        self._send(key, True)


class EmergencyStop:
    """Latched stop. trigger() from anywhere (UI, hotkey poller, safety checks); reset() only by the user."""

    def __init__(self):
        self._ev = threading.Event(); self.reason = ""; self._callbacks = []; self._poller = None
        self._stop_poll = threading.Event()

    @property
    def latched(self):
        return self._ev.is_set()

    def on_trigger(self, fn):
        self._callbacks.append(fn)

    def trigger(self, reason):
        if not self._ev.is_set():
            self.reason = reason; self._ev.set()
            log.warning("EMERGENCY STOP: %s", reason)
        for fn in self._callbacks:
            try:
                fn()
            except Exception:                                    # pragma: no cover
                log.exception("emergency-stop callback failed")

    def reset(self):
        self._ev.clear(); self.reason = ""
        log.info("emergency stop reset by the user")

    def wait(self, seconds):
        """Sleep up to `seconds`; returns True at once if the stop is (or becomes) latched."""
        return self._ev.wait(seconds)

    def start_hotkey(self, vk=ESTOP_VK, is_pressed=None, period=0.02):
        """Poll a global key (F12: every caller passes ESTOP_VK). is_pressed is injectable for tests.
        INV-65 (owner-approved 2026-12-10, review m6): the watch never ends silently. An unexpected exception inside the
        loop (any, SystemExit included: this thread's only job is the stop) is logged (ERROR, with the traceback) and
        LATCHES this stop (trigger: every consumer then stops and releases exactly as for an F12 press); then the thread
        ends - no retry, no other key, nothing sent. A watch that ends in any other way without stop_hotkey() is
        `watch_lost`: the input runs' liveness checks stop on it."""
        if is_pressed is None:
            gaks = ctypes.WinDLL("user32").GetAsyncKeyState
            is_pressed = lambda: bool(gaks(vk) & 0x8000)
        self._stop_poll.clear()

        def run():
            try:
                while not self._stop_poll.wait(period):
                    if is_pressed():
                        self.trigger(f"hotkey (vk 0x{vk:02X}) pressed")
            except BaseException as e:                           # INV-65: latch (first), log, end - never silently
                self.trigger(f"emergency-stop watch failed: {type(e).__name__}")
                log.exception("emergency-stop watch failed: the emergency stop is latched")
        t = threading.Thread(target=run, name="estop-hotkey", daemon=True); t.start()
        self._poller = t                                         # set once started: `watch_lost` never sees it unstarted

    def stop_hotkey(self):
        self._stop_poll.set()

    @property
    def watching(self):
        """INV-65 (read only): True while the hotkey watch thread exists and is alive."""
        p = self._poller
        return p is not None and p.is_alive()

    @property
    def watch_lost(self):
        """INV-65 (read only): True when a watch start_hotkey began - and stop_hotkey() did not end - has a thread that
        is no longer alive: F12 is not watched although it should be. Never after an intentional stop_hotkey(), never
        before the first start_hotkey(). The input runs' liveness checks stop on it (their existing stop paths)."""
        return self._poller is not None and not self._stop_poll.is_set() and not self.watching


@dataclass
class PulseResult:
    sent: bool
    reason: str
    key: str = ""
    t_down: float = None
    t_up: float = None


CONFLICTS = (frozenset({"left", "right"}), frozenset({"up", "down"}))


def conflicting(keys):
    """the first conflicting key pair contained in `keys`, else None."""
    return next((c for c in CONFLICTS if c <= set(keys)), None)


def pending_conflict(keys, pending):
    """Level 1 rule 4: the first pair (a requested key, ANOTHER key still pending) that conflicts, else None. A pending
    key that is itself requested is not a conflict (rule 1: its key-down supersedes the entry). `pending`: key names -
    the engine passes only its own game's (review MINOR-4: KeyRegistry.keys(pid))."""
    return next((c for c in CONFLICTS for k in keys for p in pending if p != k and c == frozenset((k, p))), None)


# ---- stuck-key P0, Part A (module docstring): pinned game window, pending registry, stop texts -------------------
AWAY, CHANGED, RAISED = "away", "foreground changed during the send", "raised"   # why a key became PENDING
NOTE_MARKS = ("Stopped. The release of ", "Stopped. Windows refused the release of ")   # every pending note starts so
_CLAIM = re.compile(r",?\s*all keys released", re.IGNORECASE)
_KEY_TEXT = {"pageup": "Page Up", "pagedown": "Page Down"}
_REMEDY = re.compile(r"press and release (.+?) once\.")
# the addendum audit: any wording that says keys were released ("keys released", "all keys released", "(keys
# released)", "every key released", "key released", "keys are released") - display texts only (claim_free)
_ANY_CLAIM = re.compile(r"\s*\((?:all |every )?keys? (?:are |were )?released\)"
                        r"|(?:,|\s+-)?\s*(?:all |every )?keys? (?:are |were )?released", re.IGNORECASE)
RESEND_CAP = 3            # review MINOR-2: re-sends per key per game-in-front episode (key-ups only)
RESEND_LOG_S = 5.0        # review MINOR-2: at most one re-send evidence line per key per this many seconds
UNREADABLE = "other ELEVATED or token not readable"   # review MINOR-1: OpenProcessToken failed (not proven elevated)


class PinnedGame:
    """'The pinned game window is in front' (Level 0 / 1, review M3d): the run's pinned window handle AND the game's
    process id, recorded when this object is built at the run's start. Side-effect free and never raises (an error
    counts as away); a NULL foreground counts as away. NOT the panel's fg(), which also starts focus pauses.
    authorized() is the Level 1 'authorized': the run's existing authorized_foreground(hwnd) check plus the recorded
    PID. category(fg) is the evidence (proposal Level 0 item 4): ONLY a category - never a process name or title.
    foreground / window_pid / authorized / elevated are injectable for tests."""

    def __init__(self, hwnd, foreground=None, window_pid=None, authorized=None, elevated=None):
        """Never raises: anything unknown makes it not `usable` (the engine then works exactly as before)."""
        try:
            self.hwnd = int(hwnd or 0)
        except (TypeError, ValueError):
            self.hwnd = 0
        if foreground is None or window_pid is None:
            fg_default, pid_default = (lambda: 0), (lambda h: 0)          # no Windows: never in front, never usable
            if sys.platform == "win32":
                try:
                    u = ctypes.WinDLL("user32")                  # one private handle, resolved once (a few µs a check)
                    gfw, gwtp = u.GetForegroundWindow, u.GetWindowThreadProcessId
                    gfw.restype = wintypes.HWND
                    gwtp.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                    gwtp.restype = wintypes.DWORD

                    def fg_default():
                        return gfw() or 0

                    def pid_default(h):
                        pid = wintypes.DWORD(); gwtp(h, ctypes.byref(pid)); return int(pid.value)
                except Exception:
                    log.exception("pinned game window: Win32 functions unavailable (not usable)")
            foreground = foreground or fg_default
            window_pid = window_pid or pid_default
        self._fg, self._pid_of, self._authorized = foreground, window_pid, authorized
        self._elevated = elevated or _token_state        # the evidence only (the S1 / UIPI gate keeps _elevated_pid)
        try:
            self.pid = int(self._pid_of(self.hwnd) or 0) if self.hwnd else 0
        except Exception:
            self.pid = 0

    @property
    def usable(self):
        """False when the window or its process id is unknown: the engine then never touches the registry."""
        return bool(self.hwnd and self.pid)

    def front(self):
        """(the foreground window or 0, True only if it is the pinned window AND belongs to the recorded process)."""
        try:
            fg = int(self._fg() or 0)
        except Exception:
            return 0, False
        try:
            return fg, bool(fg and self.pid and fg == self.hwnd and int(self._pid_of(fg) or 0) == self.pid)
        except Exception:
            return fg, False

    def in_front(self):
        return self.front()[1]

    def authorized(self):
        """the cheap PID-bound check first (a pass with the game away costs two Win32 reads), then the S1 check."""
        try:
            if not self.in_front():
                return False
            return bool(authorized_foreground(self.hwnd) if self._authorized is None else self._authorized())
        except Exception:
            return False

    def category(self, fg):
        """'game' / 'this app' / 'other normal' / 'other ELEVATED' / UNREADABLE / 'unknown' for the window `fg`. A token
        that reads elevated is 'other ELEVATED'; a process whose token cannot be opened is UNREADABLE (review MINOR-1:
        kept apart - _elevated_pid's decision for the gate still counts it as elevated); any other failed inspection
        (None or an exception) is 'unknown'."""
        try:
            if not fg:
                return "unknown"
            pid = int(self._pid_of(fg) or 0)
            if not pid:
                return "unknown"
            if pid == self.pid:
                return "game"
            if pid == os.getpid():
                return "this app"
            e = self._elevated(pid)
            if e is True or e == "elevated":
                return "other ELEVATED"
            if e == "unreadable":
                return UNREADABLE
            return "other normal" if e is False or e == "normal" else "unknown"
        except Exception:
            return "unknown"


@dataclass(frozen=True)
class _Pending:
    since: float
    reason: str


def _key_text(k):
    return _KEY_TEXT.get(k) or (k.upper() if len(k) == 1 else k.capitalize())


def _and(keys):
    names = [_key_text(k) for k in keys]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class KeyRegistry:
    """Level 0 item 1 (review M2): ONE process-wide record (REGISTRY) of
      - PENDING keys: a key whose key-up may not have reached the game, with when it became pending and why (AWAY:
        the pinned window was not in front before the send; CHANGED: it was not in front any more after it; RAISED:
        the send raised), bound to the game window's process id (review MINOR-4: an entry is cleared only by a key-up
        or key-down sent for THAT process; entries of another game window stay and are reported);
      - the keys each live engine holds (Level 1 rule 2: a re-send never cancels a hold).
    It survives the engine that made an entry (a later run in this app session sees it) and lives in memory only (lost
    when the program exits). `lock` is the process-wide KEY-EVENT lock: an engine takes it INSIDE its own _lock around
    every key-down, key-up and re-send (order: engine _lock, then this lock - never the reverse). The registry never
    calls into an engine, and nothing slow runs under its lock. Only engines on the real keyboard with a PinnedGame
    use it; tests inject their own.
    Entries are kept when their game process exits (0.1.3-perf1 safety re-check, m-2 / R-2): whether the stuck state
    ends with that process is NOT established (if Windows dropped the key-up, the system's own key state may still be
    down), so dropping them could restore a release claim for a release that was never confirmed. The warning stays
    until the app exits; its remedy is a harmless press and release."""

    def __init__(self, clock=time.monotonic):
        self.lock = threading.Lock()
        self.clock = clock
        self.pending = {}            # (key, game pid) -> _Pending (the empty check is one unlocked read: rule 7)
        self.holders = {}            # key -> {engine token}

    # -- called by an engine with BOTH its _lock and self.lock held; never raise
    def _pressed(self, key, token, pid):
        """rule 1: a successful key-down in game process `pid` supersedes that process's entry; the key is now held."""
        try:
            self.pending.pop((key, pid), None)
            self.holders.setdefault(key, set()).add(token)
        except Exception:                                        # pragma: no cover - bookkeeping never raises
            pass

    def _released(self, key, token, reason, pid):
        """the key left `token`'s held set; reason None = a key-up sent with game process `pid` in front (that entry is
        no longer pending), else (key, pid) is (still) PENDING (keeping when it first became pending)."""
        try:
            h = self.holders.get(key)
            if h is not None:
                h.discard(token)
                if not h:
                    del self.holders[key]
            if reason is None:
                self.pending.pop((key, pid), None)
            else:
                old = self.pending.get((key, pid))
                self.pending[(key, pid)] = _Pending(old.since if old is not None else self.clock(), reason)
        except Exception:                                        # pragma: no cover - bookkeeping never raises
            pass

    def _held_anywhere(self, key):
        return bool(self.holders.get(key))

    # -- readers (any thread, never with an engine's _lock held)
    def keys(self, pid=None):
        """the pending key names (of game process `pid` only, if given)."""
        return {k for k, p in list(self.pending) if pid is None or p == pid}

    def report(self, pid=None):
        """[{key, reason, pending_s, pid, this_game}] sorted by key: what is pending now (the run summary's
        unconfirmed_at_stop). this_game: the entry belongs to game process `pid` (review MINOR-4: the others are listed
        too)."""
        with self.lock:
            items = sorted(self.pending.items())
        now = self.clock()
        return [dict(key=k, reason=p.reason, pending_s=round(max(0.0, now - p.since), 3), pid=g, this_game=g == pid)
                for (k, g), p in items]

    def texts(self):
        """(reasons, keys) for the pending keys - the two pieces every pending-key message is worded from (the stop
        note; the React status during a focus pause or a later run) - or None. reasons: why each key's release may not
        have reached the game; keys: the key names for the remedy."""
        with self.lock:
            items = sorted(self.pending.items())
        if not items:
            return None
        raised_all = {}
        for (k, _), p in items:                                   # a key named once, also with two game windows
            raised_all[k] = raised_all.get(k, True) and p.reason == RAISED
        away = [k for k, r in raised_all.items() if not r]
        raised = [k for k, r in raised_all.items() if r]
        parts = []
        if away:
            parts.append(f"The release of {_and(away)} may not have reached the game because another window was in "
                         f"front.")
        if raised:
            parts.append(f"Windows refused the release of {_and(raised)}.")
        return " ".join(parts), _and(away + raised)

    def note(self):
        """The user's message for the pending keys, worded by the reason (proposal Level 0 item 2); None if none."""
        return note_text(self.texts())


REGISTRY = KeyRegistry()                                         # the ONE process-wide registry (Level 0 item 1)


def remedy(keys):
    """THE manual recovery sentence of every pending-key text (the stop note, the React status, the phone push) - the
    procedure's steps 1 and 2 (stuck_key_20261208/RESIDUAL_RISK_AFTER_PART_A.md section 3)."""
    return f"Click the game, then press and release {keys} once."


def note_text(live):
    """The stop note for KeyRegistry.texts() output `live` ((reasons, keys) or None)."""
    return None if live is None else f"Stopped. {live[0]} {remedy(live[1])}"


def live_texts(reg=None):
    """KeyRegistry.texts() of `reg` (default: the process-wide REGISTRY, read at call time) - (reasons, keys) of the
    keys that may still be down in the game, or None. One unlocked read when nothing is pending. Never raises (it runs
    in UI refreshes)."""
    try:
        reg = REGISTRY if reg is None else reg
        return reg.texts() if reg.pending else None
    except Exception:                                            # pragma: no cover - a status text never costs a tick
        return None


def claim_free(text, live):
    """Addendum audit (MAJOR-1 class): a DISPLAY text that says keys were released (a per-tick status such as 'game
    window not in front: paused, keys released'), made conditional on the registry: unchanged (byte for byte) when
    `live` is None (nothing pending) or the text claims nothing; otherwise the claim is removed and the pending keys,
    why, and the remedy are named. The texts themselves (session log, farm status) are unchanged (review MINOR-5)."""
    if live is None:
        return text
    t = str(text or "")
    if not _ANY_CLAIM.search(t):
        return text
    base = _ANY_CLAIM.sub("", t).strip().rstrip(":,;- ").strip()
    tail = f"{live[0]} {remedy(live[1])}"
    return f"{base} - {tail}" if base else tail


def release_note(text):
    """The pending-key note inside a stop text (from its first NOTE_MARKS on), or None."""
    t = str(text or "")
    found = [i for i in (t.find(m) for m in NOTE_MARKS) if i >= 0]
    return t[min(found):] if found else None


def _strip_note(text):
    t = str(text or "")
    note = release_note(t)
    return t if note is None else t[:len(t) - len(note)].rstrip(" -")


def push_text(text, limit=140):
    """Review MINOR-3: the phone push of a stop text that carries a pending-key note - the key name(s) and the remedy
    FIRST and never cut, then the stop reason in the room `limit` leaves (cut with '...'; limit None: never cut);
    None without a note."""
    m = _REMEDY.search(release_note(text) or "")
    if m is None:
        return None
    keys = m.group(1)
    head = f"KEY MAY STILL BE DOWN: {keys}. {remedy(keys)}"
    rest = _CLAIM.sub("", _strip_note(text)).strip()
    if not rest:
        return head
    if limit is None:
        return f"{head} - {rest}"
    room = limit - len(head) - 3
    if room >= 12:
        head += " - " + (rest if len(rest) <= room else rest[:room - 3] + "...")
    return head


def _registry_of(engine):
    """the registry `engine` takes part in, or None (any object; _ENGINE is bound once below, so patching the module's
    InputEngine name in a test changes nothing here)."""
    return engine.registry if isinstance(engine, _ENGINE) else None


def stop_text(text, engine):
    """Level 0 item 2: a stop text with its release claim made conditional on the registry. Unchanged (byte for byte)
    when `engine` does not take part (no-key / fake / unpinned engines) or nothing is pending; otherwise the claim 'all
    keys released' is removed and the pending note appended. Idempotent (an earlier note is replaced). Never raises
    (it runs on stop paths)."""
    try:
        reg = _registry_of(engine)
        if reg is None:
            return text
        note = reg.note()
        if note is None:
            return text if release_note(text) is None else _strip_note(text)
        base = _CLAIM.sub("", _strip_note(text)).strip()
        if not base:
            return note
        return f"{base}{' ' if base.endswith('.') else ' - '}{note}"
    except Exception:                                            # pragma: no cover - never costs a stop
        log.exception("stop text: pending keys not read")
        return text


def stop_accepting(engine):
    """Level 1 (re-review B1): clear `engine`'s accepting flag (no-op for any other object). Never raises."""
    try:
        if isinstance(engine, _ENGINE):
            engine.stop_accepting()
    except Exception:                                            # pragma: no cover - a flag write under a lock
        log.exception("stop: the accepting flag was not cleared")


def pending_report(engine):
    """the run summary's unconfirmed_at_stop: the registry's report (every game window's entries, this_game marking
    the engine's own), or None when `engine` does not take part."""
    try:
        reg = _registry_of(engine)
        return None if reg is None else reg.report(engine._gpid())
    except Exception:                                            # pragma: no cover
        return None


class InputEngine:
    def __init__(self, keyboard, is_foreground, estop, clock=time.monotonic, owner=None, game=None, registry=None):
        """owner (I1a): an optional EXTRA InputOwner checked before every key-down (simulation / tests with fake
        keyboards). Real input needs no argument: Win32Keyboard holds the session-wide InputOwner itself. Invariant: ONE
        caller per engine (the engine cannot tell two callers apart; hold_set by one releases the other's keys).
        game (stuck-key Part A): the run's PinnedGame. ONLY with it AND the REAL Win32Keyboard does this engine use the
        process-wide REGISTRY (re-review M-a: the no-key run's RecordingKeyboard engine, fake keyboards and every engine
        without a game never touch it). registry: tests inject their own KeyRegistry (with a game, any keyboard), so a
        test never shares the process-wide one. Without a registry nothing below behaves differently from before."""
        self.kb, self.is_foreground, self.estop, self.clock = keyboard, is_foreground, estop, clock
        self._held = set(); self._lock = threading.Lock(); self._pulsing = set()
        self._lease = {}; self._wd = None; self._wd_stop = threading.Event()
        self.owner = owner
        self.owner_refused = None                                # reason, once a key-down was refused for ownership
        self.game, self._accepting, self._token = game, False, object()
        self._episode, self._resent, self._resend_log = False, {}, {}   # review MINOR-2 (reconfirm), under _lock
        self.registry = None
        if game is not None and (registry is not None or type(keyboard) is Win32Keyboard):   # (never a TypeError,
            #                                                                    also with Win32Keyboard patched in tests)
            if getattr(game, "usable", True):
                self.registry = registry if registry is not None else REGISTRY
            else:
                log.warning("the game window's process could not be identified: the stuck-key report (Part A) is off "
                            "for this engine; key release works as before")
        estop.on_trigger(self.release_all)
        atexit.register(self._at_exit)

    # ---- stuck-key Part A, Level 1: the run's `accepting` flag (re-review B1) -----------------------------------
    @property
    def accepting(self):
        return self._accepting

    def accept(self):
        """The run has started (start_watchdog): re-sends of pending key-ups are possible from now on."""
        with self._lock:
            self._accepting = True

    def stop_accepting(self):
        """The FIRST step of every stop (executor `stopped` setter, FarmLoop _latch / stop, app_run stop / _end,
        stop_watchdog): from now on this engine never re-sends anything. Under _lock, so a re-send in progress has
        finished and none starts later."""
        with self._lock:
            self._accepting = False

    def _at_exit(self):
        """Program exit (atexit): release_all exactly as before. Stuck-key Part A: the exit is a stop, so the accepting
        flag is cleared first - the watchdog (a daemon thread, still alive while atexit runs) never re-sends after it.
        Sends nothing more than before; a failure to clear the flag never skips the release."""
        try:
            self.stop_accepting()
        finally:
            self.release_all()

    def _gpid(self):
        """the pinned game window's recorded process id (review MINOR-4: every registry entry is bound to it)."""
        try:
            return int(getattr(self.game, "pid", 0) or 0)
        except Exception:
            return 0

    def _front(self):
        """(foreground window, the pinned game window is in front). Never raises (rule 12: an error counts as away)."""
        try:
            fg, ok = self.game.front()
            return fg, bool(ok)
        except Exception:
            return 0, False

    def _evidence(self, key, reason, fg0, fg1, err, resend=False, suppressed=0):
        """Level 0 item 4: one log line per key-up that does not meet the rule - the CATEGORY of the window in front
        before and after the send (never a process name or title) and SendInput's result. Re-sends are rate-limited by
        the caller (review MINOR-2); `suppressed` re-send lines since the last one are counted here. Outside every
        lock; never raises."""
        try:
            cat = getattr(self.game, "category", None)
            c0, c1 = (cat(fg0), cat(fg1)) if callable(cat) else ("unknown", "unknown")
            sent = "SendInput returned 1" if err is None else f"the send raised {type(err).__name__}"
            more = f" ({suppressed} earlier re-send(s) of this key not logged.)" if suppressed else ""
            log.warning("key-up of %s %s, %s: window in front before the send: %s, after: %s; %s. The key is PENDING: "
                        "reported at the stop, re-sent only during this run with the game in front.%s", key,
                        "re-sent" if resend else "sent", reason, c0, c1, sent, more)
        except Exception:                                        # pragma: no cover - evidence never costs a release
            pass

    def _resend_line(self, key, now):
        """Review MINOR-2 (caller holds _lock): (log this re-send's evidence line?, lines suppressed since the last
        one) - at most one line per key per RESEND_LOG_S."""
        last, n = self._resend_log.get(key, (None, 0))
        if last is None or now - last >= RESEND_LOG_S:
            self._resend_log[key] = (now, 0)
            return True, n
        self._resend_log[key] = (last, n + 1)
        return False, 0

    def _own(self):
        """Level 1 rule 8 (check F2): a re-send acquires input ownership itself, exactly as a key-down would (the extra
        owner, then the keyboard's). False (refused or unverifiable): the re-send is skipped."""
        try:
            if self.owner is not None and not self.owner.acquire():
                return False
            o = getattr(self.kb, "owner", None)
            return bool(o.acquire()) if o is not None and callable(getattr(o, "acquire", None)) else True
        except Exception:
            return False

    def reconfirm(self, skip=()):
        """Level 1: one more key-UP for each PENDING key of THIS game window (review MINOR-4: entries of another game
        process are never re-sent or cleared here), ONLY while this engine is accepting (its run has started and no stop
        has begun), the E-stop is not latched, its input is authorized (PinnedGame.authorized: the run's
        authorized_foreground check + the recorded PID) and the pinned game window is in front immediately before the
        send. Never a key-down, never for a key held by any engine (rule 2) or in `skip` (rule 3: a key the caller is
        about to press), never for a key this program did not press. Callers (rule 6): check_leases, and hold_set /
        pulse just before a key-down - never release_all, the E-stop, F12 or atexit; never with _lock held.
        BOUNDED (review MINOR-2): at most RESEND_CAP re-sends per key per game-in-front episode (an episode ends when a
        pass finds the game not authorized / not in front, or a key-up finds it away; a key-down of the key restarts
        its count), and at most one evidence line per key per RESEND_LOG_S (the
        others are counted). A key over the cap stays PENDING and reported. Returns the keys whose key-up was sent with
        the game in front (no longer pending)."""
        reg = self.registry
        if reg is None or not reg.pending:                       # rule 7: one attribute read; no Win32 call, no log
            return []
        if not self._accepting or self.estop.latched:
            return []
        pid = self._gpid()
        if not any(g == pid for _, g in list(reg.pending)):      # only another game window's entries: nothing to do
            return []
        try:
            ok = bool(self.game.authorized())                    # outside the locks: it looks up the process
        except Exception:
            ok = False
        if not ok:
            with self._lock:
                self._episode = False                            # the game is away: the next return opens an episode
            return []
        done, events, capped = [], [], []
        with self._lock:
            with reg.lock:
                if not self._accepting or self.estop.latched:   # B1: checked again under both locks
                    return []
                if not self._episode:
                    self._episode, self._resent = True, {}
                keys = [k for k, g in sorted(reg.pending)
                        if g == pid and k not in skip and k not in self._held and not reg._held_anywhere(k)
                        and self._resent.get(k, 0) < RESEND_CAP]
                if not keys or not self._own():
                    return []
                for k in keys:
                    fg0, before = self._front()
                    if not before:                               # never a key-up while the game is not in front
                        self._episode = False
                        break
                    self._resent[k] = self._resent.get(k, 0) + 1
                    since = reg.pending[(k, pid)].since
                    err = None
                    try:
                        self.kb.up(k)
                    except Exception as e:
                        err = e
                    fg1, after = self._front()
                    reason = RAISED if err is not None else (AWAY if not before else (CHANGED if not after else None))
                    reg._released(k, self._token, reason, pid)
                    if reason == CHANGED:
                        self._episode = False                    # the game left the front during the send
                    line, more = (True, 0) if reason is None else self._resend_line(k, reg.clock())
                    events.append((k, reason, fg0, fg1, err, since, line, more))
                    if reason is not None and self._resent[k] >= RESEND_CAP:
                        capped.append(k)
        now = reg.clock()
        for k, reason, fg0, fg1, err, since, line, more in events:   # outside both locks
            if reason is None:
                done.append(k)
                log.info("key-up of %s re-sent with the game in front (it was pending %.1f s)", k, now - since)
            elif line:
                self._evidence(k, reason, fg0, fg1, err, resend=True, suppressed=more)
        for k in capped:
            log.warning("key-up of %s re-sent %d times while the game was in front without being accepted: no more "
                        "re-sends until the game has left the front and returned. The key stays PENDING (reported at "
                        "the stop).", k, RESEND_CAP)
        return done

    def _key_down(self, key):
        """every key-down: ownership first (I1a, fail closed), then the keyboard's own gates (S1 in Win32Keyboard)."""
        try:
            if self.owner is not None and not self.owner.acquire():
                raise InputOwnedElsewhere("game input is owned by another controller (another bot loop, session or "
                                          f"tool) - key-down '{key}' refused")
            self.kb.down(key)
        except InputOwnedElsewhere as e:
            self.owner_refused = str(e)
            raise

    def release_owner(self):
        """give up input ownership (after release_all; also done by stop_watchdog): the extra owner and the real
        keyboard's (also behind wrappers that keep it as `.kb`, e.g. the session tool's TimedKeyboard)."""
        if self.owner is not None:
            self.owner.release()
        k, n = self.kb, 0
        while k is not None and n < 5:
            if callable(getattr(type(k), "release_owner", None)):
                k.release_owner(); break
            k, n = getattr(k, "kb", None), n + 1

    @property
    def held(self):
        with self._lock:
            return set(self._held)

    def pulse(self, key, seconds):
        """Press `key` for `seconds` (clamped to MAX_PULSE_S), then release it. Never leaves a key held."""
        if self.estop.latched:
            return PulseResult(False, f"emergency stop latched ({self.estop.reason})", key)
        if key not in SCAN:
            return PulseResult(False, f"unknown key {key!r}", key)
        if not self.is_foreground():
            return PulseResult(False, "game window is not in front - nothing sent", key)
        seconds = max(0.0, min(float(seconds), MAX_PULSE_S))
        with self._lock:
            if key in self._held:
                return PulseResult(False, f"{key!r} is already held - pulse refused", key)
            if conflicting(self._held | {key}):
                return PulseResult(False, f"{key!r} conflicts with held keys {sorted(self._held)} - pulse refused", key)
        self.reconfirm(skip=(key,))                              # Level 1 rule 3: pending key-ups before the key-down
        t_down = None; pressed = False; pend = None
        try:
            with self._lock:
                reg = self.registry
                with reg.lock if reg is not None else nullcontext():   # the key-event lock (order: _lock, registry)
                    if reg is not None:
                        pend = pending_conflict((key,), reg.keys(self._gpid()))   # rule 4: fails closed
                    if pend is None:
                        self._lease[key] = self.clock() + seconds + 0.05     # the lease watchdog leaves the pulse alone
                        self._pulsing.add(key)
                        self._key_down(key); self._held.add(key); pressed = True
                        if reg is not None:
                            reg._pressed(key, self._token, self._gpid())   # rule 1: the key-down supersedes
                            self._resent.pop(key, None)
            if pend is not None:
                self.release_all()
                return PulseResult(False, f"{key!r} conflicts with {sorted(pend - {key})[0]!r}, whose key-up may not have "
                                          f"reached the game - pulse refused, all keys released", key)
            t_down = self.clock()
            self.estop.wait(seconds)                             # interrupted at once by the emergency stop
        except InputRefused as e:                                # S1 gate: nothing was pressed, nothing to release
            log.warning("%s", e)
            return PulseResult(False, str(e), key)
        finally:
            try:
                if pressed:
                    self._release(key)                           # a raise is recorded as PENDING first (rule 9)
            finally:                                             # rule 9: cleaned even if the key-up raises
                with self._lock:
                    self._pulsing.discard(key); self._lease.pop(key, None)
        t_up = self.clock()
        if self.estop.latched:
            return PulseResult(True, "interrupted by emergency stop", key, t_down, t_up)
        return PulseResult(True, "sent (not yet confirmed by the game)", key, t_down, t_up)

    # ---- held movement with a lease (smooth walking) -------------------------------------------------------
    def hold(self, key, lease_s):
        """Keep `key` pressed for at most `lease_s` more seconds; every call renews the lease. Pressing a key releases
        any OTHER held key first (= hold_set({key})). The watchdog (start_watchdog) releases a key as soon as its lease
        expires, the game leaves the foreground or the emergency stop latches - so a key is only ever held while fresh
        decisions keep asking for it."""
        return self.hold_set({key}, lease_s)

    def hold_set(self, keys, lease_s):
        """The DESIRED set of held keys for this decision (D65 concurrent actions): keys outside the set are released,
        new keys are pressed (foreground + S1 gate on every key-down), every key's lease is renewed. A set with
        conflicting keys is refused fail-closed: everything is released and nothing is pressed."""
        keys = set(keys); name = "+".join(sorted(keys))
        if self.estop.latched:
            self.release_all()
            return PulseResult(False, f"emergency stop latched ({self.estop.reason})", name)
        unknown = sorted(k for k in keys if k not in SCAN)
        if unknown:
            self.release_all()
            return PulseResult(False, f"unknown key {unknown[0]!r}", name)
        with self._lock:
            pulsing = set(self._pulsing)
        c = conflicting(keys | pulsing)
        if c:
            self.release_all()
            return PulseResult(False, f"conflicting keys {sorted(c)} refused - all keys released", name)
        if not self.is_foreground():
            self.release_all()
            return PulseResult(False, "game window is not in front - nothing sent", name)
        lease_s = max(0.05, min(float(lease_s), MAX_PULSE_S * 2))
        for other in self.held - keys - pulsing:
            self.release(other)
        self.reconfirm(skip=keys)                                # Level 1 rule 3: pending key-ups before any key-down
        refused, new, pend = None, [], None
        with self._lock:
            reg = self.registry
            with reg.lock if reg is not None else nullcontext():     # the key-event lock (order: _lock, registry)
                if reg is not None:
                    pend = pending_conflict(keys, reg.keys(self._gpid()))   # rule 4: fails closed
                if pend is None:
                    for k in sorted(keys):
                        if k not in self._held:
                            try:
                                self._key_down(k); self._held.add(k); new.append(k)
                                if reg is not None:
                                    reg._pressed(k, self._token, self._gpid())   # rule 1: the key-down supersedes
                                    self._resent.pop(k, None)
                            except InputRefused as e:            # S1 gate / input owner: nothing pressed
                                refused = e; break
                    if refused is None:
                        for k in keys:
                            self._lease[k] = self.clock() + lease_s
        if pend is not None:
            self.release_all()
            return PulseResult(False, f"conflicting keys {sorted(pend)} refused (the key-up of "
                                      f"{sorted(pend - keys)[0]!r} may not have reached the game) - all keys released",
                               name)
        if refused is not None:
            log.warning("%s", refused)
            self.release_all()
            return PulseResult(False, str(refused), name)
        t = self.clock()
        return PulseResult(True, "holding (key-down sent)" if new else "holding (lease renewed)", name,
                           t if new else None, None)

    def release(self, key):
        if key in self.held:
            self._release(key)
        self._lease.pop(key, None)

    def check_leases(self):
        """One watchdog pass (also called directly by tests). Level 1 rule 5: after the held keys, the pending key-ups
        are re-sent only while the game is in front and the engine is accepting (reconfirm checks both); when the game
        is not in front with keys held, release_all runs exactly as before and nothing more."""
        if self.estop.latched or (self.held and not self.is_foreground()):
            self.release_all(); return
        now = self.clock()
        for key in list(self.held):
            if now >= self._lease.get(key, 0.0):
                self.release(key)
        self.reconfirm()

    def start_watchdog(self, period=0.02):
        """The run starts: the watchdog thread, and (Level 1) the engine accepts re-sends of pending key-ups."""
        self.accept()
        if self._wd is not None and self._wd.is_alive():
            return
        self._wd_stop.clear()

        def run():
            while not self._wd_stop.wait(period):
                try:
                    self.check_leases()
                except Exception:                                # pragma: no cover
                    log.exception("lease watchdog failed")
        self._wd = threading.Thread(target=run, name="input-watchdog", daemon=True); self._wd.start()

    def stop_watchdog(self):
        """The run's stop: first no re-send any more (Level 1), then as before. The thread is not joined: a pass in
        progress re-checks the flag under the locks before it could send anything."""
        self.stop_accepting(); self._wd_stop.set(); self.release_all(); self.release_owner()

    def _release(self, key, late=None):
        """The key-up of a held key. Without a registry exactly as before. With one (Level 0, rule 12 / check F3): the
        pinned game window is sampled before AND after the send (never raises; an error counts as away), the key-up is
        ALWAYS sent whatever the sample said, the key leaves the held set first (as before), then the registry records
        the key as PENDING unless it was in front both times and nothing raised; an exception is re-raised after that
        bookkeeping, and the evidence is logged outside both locks - or, given a `late` list (release_all), appended
        to it so that no log line or window lookup delays the next key-up (rule 11)."""
        reg = self.registry
        if reg is None:
            with self._lock:
                try:
                    self.kb.up(key)
                finally:
                    self._held.discard(key)
            return
        err = ev = None
        with self._lock:
            with reg.lock:
                fg0, before = self._front()
                try:
                    self.kb.up(key)
                except BaseException as e:                       # re-raised below, after the bookkeeping
                    err = e
                finally:
                    self._held.discard(key)
                fg1, after = self._front()
                reason = RAISED if err is not None else (AWAY if not before else (CHANGED if not after else None))
                reg._released(key, self._token, reason, self._gpid())
                if reason in (AWAY, CHANGED):
                    self._episode = False                        # the game left the front (MINOR-2: a new episode)
                if reason is not None:
                    ev = (key, reason, fg0, fg1, err)
        if ev is not None:
            if late is not None:
                late.append(ev)
            else:
                self._evidence(*ev)
        if err is not None:
            raise err

    def release_all(self):
        """Key-up for every key this program is holding (it never sends key-ups for keys it did not press). The keys
        are released as before; Part A's evidence lines (if any) are logged after the last key-up."""
        late = []
        for key in self.held:
            self._lease.pop(key, None)
            try:
                self._release(key, late)
            except Exception:
                log.exception("key-up failed for %s", key)
        for ev in late:
            self._evidence(*ev)


_ENGINE = InputEngine                                            # the stop-path helpers' class (bound once)


def _token_state(pid):
    """'elevated' / 'normal' (the token's TokenElevation), 'unreadable' (OpenProcessToken failed - typically an
    elevated process seen from a normal one, but not proven), or None (the process cannot be opened or the token not
    read). The one Win32 inspection behind _elevated_pid (the gate) and PinnedGame.category (the evidence; review
    MINOR-1)."""
    k, a = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)                       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        tok = wintypes.HANDLE()
        if not a.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
            return "unreadable"
        try:
            val, n = wintypes.DWORD(), wintypes.DWORD()
            if not a.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(n)):   # TokenElevation
                return None
            return "elevated" if val.value else "normal"
        finally:
            k.CloseHandle(tok)
    finally:
        k.CloseHandle(h)


_GATE_DECISION = {"elevated": True, "normal": False, "unreadable": True}


def _elevated_pid(pid):
    """True / False, or None if it cannot be determined. An elevated process can't be inspected from a normal one,
    which is reported as True (that is exactly the case where input would be blocked). The decision is unchanged by
    review MINOR-1 (only the evidence category tells 'unreadable' apart)."""
    return _GATE_DECISION.get(_token_state(pid))


def input_blocked_reason(hwnd, process_name=None):
    """At START of an input mode: None only if keys may go to `hwnd`, otherwise the reason (fail closed).
    S1 (D38): Cosmic lab environment + the Cosmic lab client process only; Classic and every other or unverifiable
    target are refused. Then the UIPI check: Windows silently drops key presses to an elevated game from a normal
    bot (SendInput does not report it; found live). process_name is injectable for tests."""
    reason = environment_blocked_reason()
    if reason:
        return reason
    if not hwnd:
        return "no game window is selected: no input is sent"
    try:
        if process_name is None:
            from ..capture import window_process_name as process_name
        name = (process_name(hwnd) or "").strip().lower()
    except Exception:
        log.exception("process lookup failed")
        name = None
    classic = name == CLASSIC_GAME_EXE and classic_input_authorized()
    if classic:
        from .. import release
        if release.is_release():
            from . import lab_verification
            if lab_verification.active_client() != "classic" or lab_verification.blocked_reason() is not None:
                return lab_verification.blocked_reason() or "Classic input verification is not active"
    else:
        reason = environment_blocked_reason()
        if reason:
            return reason
    reason = target_blocked_reason(name)
    if reason:
        return reason + ". Start an authorized Cosmic or Classic game client, then press STOP and START (capture) so its window is selected."
    pid = wintypes.DWORD(); ctypes.WinDLL("user32").GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    game, me = _elevated_pid(pid.value), _elevated_pid(ctypes.WinDLL("kernel32").GetCurrentProcessId())
    if game and not me:
        return ("The authorized game client runs as administrator but this bot does not: Windows silently blocks its key "
                "presses. Close the bot and start it with administrator rights.")
    return None
