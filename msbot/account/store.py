"""The persistent login: ONLY the refresh token, the uid and the email, encrypted with Windows DPAPI (CryptProtectData,
current-user scope, no UI) in <data_root()>/account/session.dat. Never a password, never an ID token.

- load(): the stored login, or None = signed out. A missing, unreadable, corrupt, tampered or undecryptable file
  (another Windows user, another PC, another program's entropy) is "signed out" - never an error.
- save(): written atomically (a temporary file in the same folder, then replaced), so a crash leaves the old file or
  the new one, never half of one.
- clear(): logout removes the file (if it cannot be removed, it is overwritten with nothing = signed out).
Without DPAPI (not Windows) nothing is stored: the login lasts for this run only."""
import ctypes
import json
import logging
import os
import sys
from pathlib import Path

from .firebase import UID

log = logging.getLogger("msbot.account.store")

FILE = "session.dat"
MAGIC = b"MSBA1\n"
ENTROPY = b"msbot.account.session.v1"      # not a secret: keeps other programs' DPAPI blobs from being taken as ours
MAX_FILE = 64 * 1024
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data):
    buf = ctypes.create_string_buffer(bytes(data), len(data) or 1)
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf      # keep buf alive


def _dpapi(protect, data, entropy):
    if sys.platform != "win32":
        raise OSError("DPAPI is not available")
    from ctypes import wintypes
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                   wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL
    src, keep1 = _blob(data)
    ent, keep2 = _blob(entropy)
    out = _Blob()
    if not fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise OSError(f"DPAPI failed ({ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(data, entropy=ENTROPY):
    return _dpapi(True, data, entropy)


def unprotect(data, entropy=ENTROPY):
    return _dpapi(False, data, entropy)


class TokenStore:
    def __init__(self, folder, protect_fn=protect, unprotect_fn=unprotect):
        self.path = Path(folder) / FILE
        self._protect, self._unprotect = protect_fn, unprotect_fn

    def load(self):
        """{"uid", "email", "refresh_token"} or None (signed out)."""
        try:
            with open(self.path, "rb") as f:
                raw = f.read(MAX_FILE + 1)
        except FileNotFoundError:
            return None
        except OSError as e:
            log.warning("account: the stored login could not be read (%s) - signed out", type(e).__name__)
            return None
        try:
            if len(raw) > MAX_FILE or not raw.startswith(MAGIC):
                raise ValueError("not a stored login")
            d = json.loads(self._unprotect(raw[len(MAGIC):]).decode("utf-8"))
            uid, email, token = d.get("uid"), d.get("email"), d.get("refresh_token")
            if d.get("v") != 1 or not isinstance(uid, str) or not UID.match(uid) \
                    or not isinstance(token, str) or not 0 < len(token) <= 4096 \
                    or not (email is None or (isinstance(email, str) and len(email) <= 254)):
                raise ValueError("not a stored login")
            return {"uid": uid, "email": email, "refresh_token": token}
        except Exception as e:                    # corrupt / tampered / another user's: signed out
            log.warning("account: the stored login is not usable (%s) - signed out", type(e).__name__)
            return None

    def save(self, uid, email, refresh_token):
        """True when stored. A failure only means the next start asks for the login again."""
        tmp = self.path.with_name(f"{FILE}.{os.getpid()}.tmp")
        try:
            blob = self._protect(json.dumps({"v": 1, "uid": uid, "email": email, "refresh_token": refresh_token},
                                            separators=(",", ":")).encode("utf-8"))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(MAGIC + blob); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, self.path)
            return True
        except Exception as e:
            log.warning("account: the login could not be stored (%s) - it lasts for this run only", type(e).__name__)
            try:
                os.remove(tmp)
            except OSError:
                pass
            return False

    def clear(self):
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning("account: the stored login could not be removed (%s) - emptied instead", type(e).__name__)
            try:
                with open(self.path, "wb"):
                    pass
            except OSError:
                log.warning("account: the stored login could not be emptied either")
