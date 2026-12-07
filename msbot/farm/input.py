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
  * S1 (D38, 2026-11-27) ENVIRONMENT GATE, fail closed: automated input exists ONLY in the authorized Cosmic lab
    (lab launcher, MSBOT_LAB=1) and ONLY to the Cosmic client process (LAB_GAME_EXE). MapleStory Classic
    (maplestory.exe) and every other process never receive a key-down, whatever mode the UI selected. Enforced twice:
    at START (input_blocked_reason) and on EVERY key-down inside Win32Keyboard (authorized_foreground: the foreground
    window's process is re-verified). Anything that cannot be verified counts as NOT authorized. Key-ups are always
    allowed: they only release keys this program pressed (in the lab client)."""
import atexit
import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger("msbot.input")
MAX_PULSE_S = 0.5
LAB_GAME_EXE = "heavenms-localhost-window.exe"   # D38: the ONLY process that may ever receive automated input
CLASSIC_GAME_EXE = "maplestory.exe"              # MapleStory Classic: strictly read-only, never any input (D20/D21/D38)


class InputRefused(PermissionError):
    """A key-down was refused by the S1 environment gate (nothing was sent)."""


def environment_blocked_reason():
    """None only inside the authorized Cosmic lab environment (lab launcher on Windows); otherwise why not.
    Release configuration (F-13 completion, user 2026-12-07): None ONLY while the lab verification
    (msbot.farm.lab_verification: V0-V4, re-checked every second) is active and fresh; otherwise the same text as
    before. The development path below is unchanged."""
    if sys.platform != "win32":
        return "automated input needs Windows: no input is sent"
    from .. import release
    if release.is_release():
        from . import lab_verification
        if lab_verification.blocked_reason() is None:
            return None
        return "automated input is not available in this build. No input is sent."
    from ..maplib import lab_mode
    if not lab_mode():
        return ("automated input is disabled: only the Cosmic lab launcher (run_modern_lab.cmd) may send keys. "
                "MapleStory Classic is strictly read-only (D38) - use Practice.")
    return None


def target_blocked_reason(process_name):
    """None only for the authorized Cosmic lab client; fail closed for everything else (unknown included)."""
    name = (process_name or "").strip().lower()
    if not name:
        return "the target window's process cannot be verified: no input is sent"
    if name == CLASSIC_GAME_EXE:
        return ("the target is MapleStory Classic (maplestory.exe): Classic is strictly read-only - "
                "automated input is never sent to it (D38)")
    if name != LAB_GAME_EXE:
        return f"the target process {name} is not the authorized Cosmic lab client ({LAB_GAME_EXE}): no input is sent"
    return None


def _foreground_hwnd():
    return ctypes.WinDLL("user32").GetForegroundWindow()


def authorized_foreground(hwnd=None, foreground=None, process_name=None):
    """Per key-down check: True only if the environment is the Cosmic lab, the foreground window exists (and is `hwnd`
    when given) and it belongs to the Cosmic lab client. Any error or unverifiable value -> False (fail closed).
    foreground / process_name are injectable for tests."""
    try:
        if environment_blocked_reason() is not None:
            return False
        fg = (foreground or _foreground_hwnd)()
        if not fg or (hwnd is not None and fg != hwnd):
            return False
        if process_name is None:
            from ..capture import window_process_name as process_name
        return target_blocked_reason(process_name(fg)) is None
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
            raise InputRefused(f"key-down '{key}' refused: the foreground window is not the authorized Cosmic lab "
                               f"client (or the environment is not the Cosmic lab)")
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

    def start_hotkey(self, vk=0x7B, is_pressed=None, period=0.02):
        """Poll a global key (default F12). is_pressed is injectable for tests."""
        if is_pressed is None:
            gaks = ctypes.WinDLL("user32").GetAsyncKeyState
            is_pressed = lambda: bool(gaks(vk) & 0x8000)
        self._stop_poll.clear()

        def run():
            while not self._stop_poll.wait(period):
                if is_pressed():
                    self.trigger(f"hotkey (vk 0x{vk:02X}) pressed")
        self._poller = threading.Thread(target=run, name="estop-hotkey", daemon=True); self._poller.start()

    def stop_hotkey(self):
        self._stop_poll.set()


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


class InputEngine:
    def __init__(self, keyboard, is_foreground, estop, clock=time.monotonic, owner=None):
        """owner (I1a): an optional EXTRA InputOwner checked before every key-down (simulation / tests with fake
        keyboards). Real input needs no argument: Win32Keyboard holds the session-wide InputOwner itself. Invariant: ONE
        caller per engine (the engine cannot tell two callers apart; hold_set by one releases the other's keys)."""
        self.kb, self.is_foreground, self.estop, self.clock = keyboard, is_foreground, estop, clock
        self._held = set(); self._lock = threading.Lock(); self._pulsing = set()
        self._lease = {}; self._wd = None; self._wd_stop = threading.Event()
        self.owner = owner
        self.owner_refused = None                                # reason, once a key-down was refused for ownership
        estop.on_trigger(self.release_all)
        atexit.register(self.release_all)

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
        t_down = None; pressed = False
        try:
            with self._lock:
                self._lease[key] = self.clock() + seconds + 0.05     # the lease watchdog leaves the pulse alone
                self._pulsing.add(key)
                self._key_down(key); self._held.add(key); pressed = True
            t_down = self.clock()
            self.estop.wait(seconds)                             # interrupted at once by the emergency stop
        except InputRefused as e:                                # S1 gate: nothing was pressed, nothing to release
            log.warning("%s", e)
            return PulseResult(False, str(e), key)
        finally:
            if pressed:
                self._release(key)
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
        refused, new = None, []
        with self._lock:
            for k in sorted(keys):
                if k not in self._held:
                    try:
                        self._key_down(k); self._held.add(k); new.append(k)
                    except InputRefused as e:                    # S1 gate / input owner: nothing pressed
                        refused = e; break
            if refused is None:
                for k in keys:
                    self._lease[k] = self.clock() + lease_s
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
        """One watchdog pass (also called directly by tests)."""
        if self.estop.latched or (self.held and not self.is_foreground()):
            self.release_all(); return
        now = self.clock()
        for key in list(self.held):
            if now >= self._lease.get(key, 0.0):
                self.release(key)

    def start_watchdog(self, period=0.02):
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
        self._wd_stop.set(); self.release_all(); self.release_owner()

    def _release(self, key):
        with self._lock:
            try:
                self.kb.up(key)
            finally:
                self._held.discard(key)

    def release_all(self):
        """Key-up for every key this program is holding (it never sends key-ups for keys it did not press)."""
        for key in self.held:
            self._lease.pop(key, None)
            try:
                self._release(key)
            except Exception:
                log.exception("key-up failed for %s", key)


def _elevated_pid(pid):
    """True / False, or None if it cannot be determined. An elevated process can't be inspected from a normal one,
    which is reported as True (that is exactly the case where input would be blocked)."""
    k, a = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)                       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        tok = wintypes.HANDLE()
        if not a.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
            return True
        val, n = wintypes.DWORD(), wintypes.DWORD()
        if not a.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(n)):   # TokenElevation
            return None
        k.CloseHandle(tok)
        return bool(val.value)
    finally:
        k.CloseHandle(h)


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
        name = process_name(hwnd)
    except Exception:
        log.exception("process lookup failed")
        name = None
    reason = target_blocked_reason(name)
    if reason:
        return reason + ". Start the Cosmic lab client, then press STOP and START (capture) so its window is selected."
    pid = wintypes.DWORD(); ctypes.WinDLL("user32").GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    game, me = _elevated_pid(pid.value), _elevated_pid(ctypes.WinDLL("kernel32").GetCurrentProcessId())
    if game and not me:
        return ("The Cosmic lab client runs as administrator but this bot does not: Windows silently blocks its key "
                "presses. Close the bot and start it with administrator rights.")
    return None
