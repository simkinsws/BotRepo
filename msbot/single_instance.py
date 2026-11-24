"""Only one bot may run (and send input) at a time: a named Windows mutex held for the life of the process.
Live 2026-11-22: two bot consoles were open at once; relying on the user to close old windows is not enough."""
import ctypes
import sys

NAME = "Local\\MSFarmBot.SingleInstance"
ERROR_ALREADY_EXISTS, ERROR_ACCESS_DENIED = 183, 5
_handle = None


def acquire(name=NAME):
    """True if this process now owns the instance lock (or the platform has none); False if another bot runs.
    ACCESS_DENIED also means another instance: an elevated bot's mutex cannot be opened by a normal one."""
    global _handle
    if sys.platform != "win32":
        return True
    if _handle is not None and name == NAME:
        return True
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    h = k.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not h:
        return False if err == ERROR_ACCESS_DENIED else True       # unknown failure: do not block startup
    if err == ERROR_ALREADY_EXISTS:
        k.CloseHandle(ctypes.c_void_p(h))
        return False
    if name == NAME:
        _handle = h                                                # kept open until the process exits
    return h


def release(h):
    """Tests only: close a handle returned by acquire() for a non-default name."""
    if sys.platform == "win32" and h and h is not True:
        ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))
