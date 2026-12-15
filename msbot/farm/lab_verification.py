"""Lab verification: may the application's Smart Patrol run send game input to this window now? (F-13 completion,
requirement 7; user, 2026-12-07: "Treat the installed application as the target for functional acceptance exclusively
within the verified, authorized Cosmic lab. Admin entitlement and window resolution alone are not sufficient proof of
authorization.")

verify(hwnd, running) -> None only when ALL of these hold, else a short reason. Checked in this order; anything that
cannot be verified, and any exception, is a refusal (fail closed):
  V0  Windows.
  V1  Not an agent session: the agent-session variable equal to "1" refuses (the lab session tool's agent refusal,
      mirrored; the application is never a lab batch, so there is no batch exception here).
  V2  The account (set_account): signed in, and ENTITLED by the account gate's own rule,
      msbot.account.entitlement.entitled(), with the new-access rule (running=False: a successful server check at most
      entitlement.FRESH_S old) or the running-session rule (running=True: at most entitlement.GRACE_S since the last
      successful check). Owner decision 2026-12-14 (business requirement): ordinary product use needs the existing
      entitlement, not the administrator role - an active trial (the one-time server-time trial, entitlement.TRIAL_S)
      is allowed; an expired or missing trial, and an unverified email (non-administrator), are refused - exactly as
      entitled() decides, in its order. The
      administrator role stays one of entitled()'s own allowed cases (its data is read from the server); V2 adds no
      role rule of its own. There is no paid licence in the entitlement module yet; when entitled() gains one, V2
      follows it unchanged.
  V3  The target: the window's process is the Cosmic lab client (msbot.farm.input.target_blocked_reason, the existing
      S1 target check: Classic and every other or unknown process are refused with its text), and the window's client
      area is exactly config.COSMIC_SIZE (800x600), measured here from the window itself (never msbot.client: client
      identification is not authorization).
  V4  The private lab server: the window's process owns at least one ESTABLISHED TCP connection, and EVERY TCP row it
      owns that has a remote endpoint (every state except LISTEN; IPv4 and IPv6) has a loopback remote address
      (127.0.0.0/8, ::1, or an IPv4-mapped ::ffff:127.x.x.x). An official game server is never on loopback. Read with
      iphlpapi GetExtendedTcpTable (AF_INET and AF_INET6, TCP_TABLE_OWNER_PID_ALL); any API error refuses.
      MEASURED 2026-12-07 (netstat, read-only): the lab client's only TCP connection was 127.0.0.1:49757 ->
      127.0.0.2:7577; the private Cosmic server listens on 127.0.0.2 ports 7575-7577 and 8484 inside Docker on the
      same PC.
Every check is required: an entitled account and the window alone never pass (V4, the private server, is always
checked). The operator's Start confirmation (V5, the plan's "always required" second item) is the caller's.

begin(hwnd, on_lost) verifies (new access) and, on success, keeps the verification ACTIVE for that window and its
process id: a daemon thread re-verifies (running session, the same window AND the same process id) every RECHECK_S.
The first failure deactivates at once, then calls on_lost(reason) once, from that thread. end() deactivates.

A MINIMIZED game window PAUSES a running verification instead of ending it (lead decision 2026-12-07, after the user's
V1 foreground rule: focus loss pauses and resumes automatically; only closing the window stops). In the running
re-check only: when user32 IsIconic(hwnd) is true, or the client area is exactly 0x0, the size check is skipped, the
re-check does NOT refresh the last passed time (so blocked_reason() goes stale after FRESH_S and the S1 gate closes)
and on_lost is NOT called. Everything else - V0, V1, V2 (running rule), the process name, the same process id and V4 -
is still checked while minimized, and any failure is a loss as before. A restored window that measures 800x600
refreshes it again; any other size while not minimized is a loss. New access (verify(), begin()) never accepts a
minimized window. A window that no longer exists is a loss: its process name and id cannot be read.

blocked_reason() is what the S1 environment gate asks in the release configuration (msbot.farm.input): None ONLY
while active AND the last PASSED verification is at most FRESH_S old (monotonic clock). A stalled verifier therefore
closes the gate by itself. It is cheap (a lock and a clock read): it runs on every key-down and watchdog pass.

The module never sends input and never changes any other gate."""
import ctypes
import dataclasses
import ipaddress
import logging
import os
import sys
import threading
import time
from ctypes import wintypes

from .input import target_blocked_reason

log = logging.getLogger("msbot.lab_verification")

RECHECK_S = 1.0               # a running verification is re-checked this often
FRESH_S = 2.0                 # the S1 gate opens only while the last passed check is at most this old
JOIN_S = 2.0                  # end() waits at most this long for the verifier thread
AGENT_ENV = "CLAUDECODE"      # the agent-session variable (tools/smart_patrol_session.py gate_input, mirrored)

AF_INET, AF_INET6 = 2, 23
TCP_TABLE_OWNER_PID_ALL = 5
NO_ERROR, ERROR_INSUFFICIENT_BUFFER = 0, 122
TCP_LISTEN, TCP_ESTABLISHED = 2, 5          # MIB_TCP_STATE_LISTEN, MIB_TCP_STATE_ESTAB
_TABLE_TRIES = 4
_FIRST_BUFFER = 1 << 14

NOT_ACTIVE = "the lab verification is not active"
# V2-E (owner, 2026-12-14): the heads of V2's own refusal texts (_account_reason). Display only: readiness shows such a
# refusal as the account's own reason (FarmPanel.sp_game_input -> readiness.GAME_INPUT_ACCOUNT), never as "not
# available in this version". No decision reads them.
ACCOUNT_REFUSALS = ("no account is connected:", "not signed in:", "the account state cannot be verified",
                    "the account is not entitled to game input (")


def is_account_refusal(text):
    """True when `text` carries one of V2's refusal texts (ACCOUNT_REFUSALS). Display only."""
    return isinstance(text, str) and any(h in text for h in ACCOUNT_REFUSALS)

_lock = threading.Lock()      # guards _account and _session
_begin_lock = threading.Lock()  # one begin() at a time
_account = None               # provider() -> entitlement.Facts of the signed-in account
_session = None               # the active _Session, or None


# ------------------------------------------------------------------ the account
def set_account(provider):
    """provider() -> msbot.account.entitlement.Facts of the signed-in account (the app wires its AccountService);
    None clears it (every verification is then refused)."""
    global _account
    with _lock:
        _account = provider


def _account_reason(provider, running):
    from ..account import entitlement as E
    if provider is None:
        return "no account is connected: game input needs a signed-in, entitled account"
    facts = provider()
    if not isinstance(facts, E.Facts):
        return "the account state cannot be verified"
    facts = dataclasses.replace(facts, running=bool(running))     # the rule is the caller's, never the provider's
    if facts.signed_in is not True:
        return "not signed in: game input needs a signed-in, entitled account"
    ok, why = E.entitled(facts)                     # the account gate's own rule: freshness, server data, the trial
    if ok is not True:
        return f"the account is not entitled to game input ({why})"
    return None


# ------------------------------------------------------------------ the target window (Windows API)
def _process_name(hwnd):
    from ..capture import window_process_name
    return window_process_name(hwnd)


def _client_size(hwnd):
    """(w, h) of the window's client area, or None."""
    from ..capture import Win32Api
    rect = Win32Api().client_rect(hwnd)
    return None if rect is None else (rect[2], rect[3])


def _minimized(hwnd):
    """True while the window is minimized (user32 IsIconic)."""
    return bool(ctypes.WinDLL("user32").IsIconic(wintypes.HWND(hwnd)))


def _window_pid(hwnd):
    """The process id owning `hwnd`, or None (no window)."""
    pid = wintypes.DWORD()
    ctypes.WinDLL("user32").GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value or None


# ------------------------------------------------------------------ the TCP table (iphlpapi)
class _Row4(ctypes.Structure):                 # MIB_TCPROW_OWNER_PID (addresses in network byte order)
    _fields_ = [("state", wintypes.DWORD), ("local_addr", ctypes.c_ubyte * 4), ("local_port", wintypes.DWORD),
                ("remote_addr", ctypes.c_ubyte * 4), ("remote_port", wintypes.DWORD), ("pid", wintypes.DWORD)]


class _Row6(ctypes.Structure):                 # MIB_TCP6ROW_OWNER_PID
    _fields_ = [("local_addr", ctypes.c_ubyte * 16), ("local_scope", wintypes.DWORD), ("local_port", wintypes.DWORD),
                ("remote_addr", ctypes.c_ubyte * 16), ("remote_scope", wintypes.DWORD),
                ("remote_port", wintypes.DWORD), ("state", wintypes.DWORD), ("pid", wintypes.DWORD)]


def _table_api():
    f = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    f.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG, ctypes.c_int,
                  wintypes.ULONG]
    f.restype = wintypes.DWORD
    return f


def _read_table(api, af, row_type):
    size = wintypes.DWORD(_FIRST_BUFFER)
    for _ in range(_TABLE_TRIES):
        buf = ctypes.create_string_buffer(size.value)
        err = api(buf, ctypes.pointer(size), False, af, TCP_TABLE_OWNER_PID_ALL, 0)
        if err == NO_ERROR:
            break
        if err != ERROR_INSUFFICIENT_BUFFER:
            raise OSError(f"GetExtendedTcpTable failed (error {err})")
    else:
        raise OSError("GetExtendedTcpTable: the table kept growing")
    raw = buf.raw
    n = int.from_bytes(raw[:4], "little")                 # dwNumEntries; the rows follow (4-byte aligned)
    if 4 + n * ctypes.sizeof(row_type) > len(raw):
        raise OSError("GetExtendedTcpTable: inconsistent table size")
    rows = (row_type * n).from_buffer_copy(raw, 4)
    return [(int(r.pid), int(r.state), ipaddress.ip_address(bytes(r.remote_addr))) for r in rows]


def read_tcp_rows(api=None):
    """[(owning pid, MIB_TCP_STATE, remote address)] of every IPv4 and IPv6 TCP row. Raises on any API error.
    api: the GetExtendedTcpTable function (injectable for tests)."""
    api = api or _table_api()
    return _read_table(api, AF_INET, _Row4) + _read_table(api, AF_INET6, _Row6)


def _loopback(addr):
    if isinstance(addr, (str, bytes)):
        addr = ipaddress.ip_address(addr)
    if not isinstance(addr, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        raise TypeError(f"not an address: {addr!r}")
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_loopback


def _server_reason(pid, rows):
    own = [(state, addr) for p, state, addr in rows if p == pid]
    if not any(state == TCP_ESTABLISHED for state, _ in own):
        return "the game client has no established server connection: the private lab server cannot be verified"
    for state, addr in own:
        if state != TCP_LISTEN and not _loopback(addr):
            log.debug("lab verification: game client connection to %s (state %s)", addr, state)
            return "the game client is connected to a server that is not the private lab server on this PC"
    return None


# ------------------------------------------------------------------ the verification
def _check(hwnd, running, expect_pid, env=None, platform=None, account=None, process_name=None, client_size=None,
           window_pid=None, tcp_rows=None, minimized=None):
    """(reason, pid, paused): reason None when V0-V4 pass; pid = the verified process id; paused = running and the
    window is minimized (the size check was skipped: the caller must not count it as a passed check)."""
    if (sys.platform if platform is None else platform) != "win32":                              # V0
        return "the lab verification needs Windows: no input is sent", None, False
    env = os.environ if env is None else env
    if env.get(AGENT_ENV) == "1":                                                                # V1
        return "started by an agent session: the application never sends game input there", None, False
    if account is None:
        with _lock:
            account = _account
    why = _account_reason(account, running)                                                      # V2
    if why is not None:
        return why, None, False

    # Explicit, development-only Classic authorization. It retains V2 account entitlement and process/window checks,
    # but it does not require Cosmic private-server TCP evidence or an 800x600 resolution.
    from .input import CLASSIC_GAME_EXE, classic_input_authorized
    try:
        classic_name = (process_name or _process_name)(hwnd) if hwnd else None
    except Exception:
        classic_name = None
    if classic_input_authorized(env) and (classic_name or "").strip().lower() == CLASSIC_GAME_EXE:
        if not hwnd:
            return "no game window is selected: no input is sent", None, False
        iconic = (minimized or _minimized)(hwnd) is True
        if iconic and not running:
            return "the game window is minimized: restore it, then start again", None, False
        size = None if (iconic and running) else (client_size or _client_size)(hwnd)
        paused = running and (iconic or (size is not None and tuple(size) == (0, 0)))
        if not paused and (size is None or tuple(size) != (1366, 768)):
            shown = "unknown" if size is None else "%sx%s" % tuple(size)
            return f"the game window's client area is {shown}, not the authorized Classic 1366x768 client", None, False
        pid = (window_pid or _window_pid)(hwnd)
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return "the Classic game client's process cannot be verified", None, False
        if expect_pid is not None and pid != expect_pid:
            return "the game window belongs to another process now", None, False
        return None, pid, paused

    if account is None:
        with _lock:
            account = _account
    why = _account_reason(account, running)                                                      # V2
    if why is not None:
        return why, None, False

    if not hwnd:                                                                                 # V3
        return "no game window is selected: no input is sent", None, False
    why = target_blocked_reason((process_name or _process_name)(hwnd))
    if why is not None:
        return why, None, False
    from ..config import COSMIC_SIZE
    iconic = (minimized or _minimized)(hwnd) is True
    if iconic and not running:
        return "the game window is minimized: restore it, then start again", None, False
    size = None if iconic else (client_size or _client_size)(hwnd)
    paused = running and (iconic or (size is not None and tuple(size) == (0, 0)))
    if not paused and (size is None or tuple(size) != tuple(COSMIC_SIZE)):
        return (f"the game window's client area is {'unknown' if size is None else '%sx%s' % tuple(size)}, not the "
                f"Cosmic lab client's {COSMIC_SIZE[0]}x{COSMIC_SIZE[1]}"), None, False
    pid = (window_pid or _window_pid)(hwnd)                                                      # V4
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "the game client's process cannot be verified", None, False
    if expect_pid is not None and pid != expect_pid:
        return "the game window belongs to another process now", None, False
    why = _server_reason(pid, list((tcp_rows or read_tcp_rows)()))
    return (why, None, False) if why is not None else (None, pid, paused)


def _safe_check(hwnd, running, expect_pid, inj):
    try:
        return _check(hwnd, running, expect_pid, **inj)
    except Exception as e:                                       # fail closed: never a pass by accident
        log.warning("lab verification failed (%s: %s) - treated as NOT verified", type(e).__name__, e)
        return f"the lab verification failed ({type(e).__name__})", None, False


def verify(hwnd, running=False, **injectables):
    """None when V0-V4 all pass for `hwnd`, else a short human-readable reason (fail closed).
    running=False: new access (the account's FRESH_S rule; a minimized window is refused); True: a running session
    (GRACE_S; a minimized window passes as PAUSED - the running re-check then keeps the gate closed).
    injectables (tests): env, platform, account (a provider), process_name, client_size, window_pid, tcp_rows,
    minimized."""
    return _safe_check(hwnd, running, None, injectables)[0]


class _Session:
    def __init__(self, hwnd, pid, on_lost, inj, clock, recheck_s, last_ok, client=None):
        self.hwnd, self.pid, self.on_lost, self.inj = hwnd, pid, on_lost, inj
        self.client = client
        self.clock, self.recheck_s, self.last_ok = clock, recheck_s, last_ok
        self.stop = threading.Event()
        self.thread = None
        self.paused = False                  # the window is minimized: re-checks pass but do not refresh last_ok


def begin(hwnd, on_lost=None, clock=time.monotonic, recheck_s=RECHECK_S, **injectables):
    """Verify (new access) and, on success, keep the verification active for `hwnd` and its process id. Returns None,
    or the refusal reason (nothing is active then). Any earlier verification is ended first. on_lost(reason) is called
    once, from the verifier thread, after the first failed re-check (the verification is already inactive then)."""
    global _session
    with _begin_lock:
        end()
        t0 = clock()
        why, pid, _ = _safe_check(hwnd, False, None, injectables)
        if why is not None:
            log.warning("lab verification refused: %s", why)
            return why
        try:
            pname = (injectables.get("process_name") or _process_name)(hwnd)
        except Exception:
            pname = None
        active_client = "classic" if (pname or "").strip().lower() == "maplestory.exe" else "cosmic"
        s = _Session(hwnd, pid, on_lost, injectables, clock, recheck_s, t0, active_client)
        s.thread = threading.Thread(target=_run, args=(s,), name="lab-verification", daemon=True)
        with _lock:
            _session = s
        s.thread.start()
        log.info("lab verification active (window 0x%X, process %d)", int(hwnd), pid)
        return None


def _run(s):
    global _session
    while not s.stop.wait(s.recheck_s):
        t0 = s.clock()
        why, _, paused = _safe_check(s.hwnd, True, s.pid, s.inj)
        with _lock:
            if _session is not s or s.stop.is_set():
                return                                           # ended (end() / another begin): no on_lost
            if why is None:
                if not paused:
                    s.last_ok = t0                               # minimized: not refreshed, the gate goes stale
                changed, s.paused = s.paused != paused, paused
            else:
                _session = None                                  # deactivate at once
                s.stop.set()
        if why is None:
            if changed:                                          # once per episode
                log.info("lab verification %s", "paused: the game window is minimized" if paused else
                         "resumed: the game window is restored")
            continue
        log.warning("lab verification lost: %s", why)
        if s.on_lost is not None:
            try:
                s.on_lost(why)
            except Exception:
                log.exception("lab verification: on_lost failed")
        return


def end():
    """Deactivate and stop the verifier thread. Idempotent; any thread (the verifier's own included)."""
    global _session
    with _lock:
        s, _session = _session, None
        if s is not None:
            s.stop.set()
    if s is not None and s.thread is not None and s.thread is not threading.current_thread():
        s.thread.join(JOIN_S)                                    # outside the lock
        if s.thread.is_alive():
            log.warning("lab verification: the verifier thread did not stop within %.1f s (inactive anyway)", JOIN_S)


def active():
    with _lock:
        return _session is not None


def active_client():
    """The client of the active verification ("classic" / "cosmic"), or None."""
    try:
        with _lock:
            return None if _session is None else _session.client
    except Exception:
        return None


def blocked_reason():
    """None ONLY while active and the last passed verification is at most FRESH_S old; else the reason."""
    try:
        with _lock:
            s = _session
            if s is None:
                return NOT_ACTIVE
            age = s.clock() - s.last_ok
        if not 0.0 <= age <= FRESH_S:
            return f"the lab verification is stale ({age:.1f} s since the last passed check)"
        return None
    except Exception:                                            # fail closed
        return "the lab verification state cannot be read"
