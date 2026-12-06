"""Signature verification for update manifests: ECDSA over NIST P-256 with SHA-256.

Interface: a `Verifier` holds ONE trusted public key and answers verify(message, signature) -> bool. The manifest code
depends only on that interface, so a crypto library could replace Windows CNG later without touching it.

Encodings (fixed, also for any replacement):
  public key  65 bytes, the SEC1 uncompressed point 0x04 || X || Y (32 bytes each, big-endian);
  signature   64 bytes, r || s (32 bytes each, big-endian; IEEE P1363), the form CNG signs and verifies.
              A library that uses DER converts r || s to DER itself; the manifest format does not change.

Implementation: `CngEcdsaP256Verifier` calls the Windows built-in CNG (bcrypt.dll, loaded from System32 only) through
ctypes: BCryptImportKeyPair with an ECCPUBLICBLOB, then BCryptVerifySignature on the SHA-256 digest (hashlib). No
cryptographic primitive is written here. Fail closed: only a definite STATUS_SUCCESS is True; any other status, a
signature of the wrong length or a CNG that cannot run gives False (or refuses the key at construction)."""
import ctypes
import hashlib
import logging
import struct
import sys
from contextlib import contextmanager

from .errors import SignatureError, VerifierUnavailable

log = logging.getLogger("msbot.update.signature")

COORD_BYTES = 32
PUBLIC_KEY_BYTES = 1 + 2 * COORD_BYTES
SIGNATURE_BYTES = 2 * COORD_BYTES

_ALGORITHM = "ECDSA_P256"                 # BCRYPT_ECDSA_P256_ALGORITHM
_PUBLIC_BLOB = "ECCPUBLICBLOB"            # BCRYPT_ECCPUBLIC_BLOB
_PUBLIC_P256_MAGIC = 0x31534345           # BCRYPT_ECDSA_PUBLIC_P256_MAGIC ('ECS1')
_STATUS_SUCCESS = 0
_STATUS_INVALID_SIGNATURE = 0xC000A000
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800


class Verifier:
    """One trusted public key. verify() returns True only for a valid signature of `message` by that key. Callers
    accept only instances of this class and only a result that `is True` (a truthy non-bool counts as invalid)."""

    def verify(self, message: bytes, signature: bytes) -> bool:
        raise NotImplementedError


_api = None


def _load():
    if sys.platform != "win32":
        raise VerifierUnavailable("Windows CNG (bcrypt.dll) is not available on this platform")
    try:
        dll = ctypes.WinDLL("bcrypt.dll", winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32)
    except OSError as e:
        raise VerifierUnavailable(f"bcrypt.dll could not be loaded: {e}") from e
    handle, ulong, buf, text = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_wchar_p
    for name, args in (("BCryptOpenAlgorithmProvider", (ctypes.POINTER(handle), text, text, ulong)),
                       ("BCryptCloseAlgorithmProvider", (handle, ulong)),
                       ("BCryptImportKeyPair", (handle, handle, text, ctypes.POINTER(handle), buf, ulong, ulong)),
                       ("BCryptDestroyKey", (handle,)),
                       ("BCryptVerifySignature", (handle, ctypes.c_void_p, buf, ulong, buf, ulong, ulong))):
        try:
            fn = getattr(dll, name)
        except AttributeError as e:                       # an export missing: fail closed like a missing DLL
            raise VerifierUnavailable(f"bcrypt.dll lacks {name}") from e
        fn.argtypes, fn.restype = args, ctypes.c_long
    return dll


def cng():
    """The bcrypt.dll prototypes used here (loaded once). Raises VerifierUnavailable where CNG does not exist."""
    global _api
    if _api is None:
        _api = _load()
    return _api


@contextmanager
def _imported(blob):
    """A CNG key handle for one public-key blob, destroyed (with its provider) on exit."""
    api = cng()
    alg = ctypes.c_void_p()
    status = api.BCryptOpenAlgorithmProvider(ctypes.byref(alg), _ALGORITHM, None, 0) & 0xFFFFFFFF
    if status != _STATUS_SUCCESS:
        raise VerifierUnavailable(f"CNG has no {_ALGORITHM} provider (status 0x{status:08X})")
    try:
        key = ctypes.c_void_p()
        status = api.BCryptImportKeyPair(alg, None, _PUBLIC_BLOB, ctypes.byref(key), blob, len(blob), 0) & 0xFFFFFFFF
        if status != _STATUS_SUCCESS:
            raise SignatureError(f"CNG refused the public key (status 0x{status:08X})")
        try:
            yield api, key
        finally:
            api.BCryptDestroyKey(key)
    finally:
        api.BCryptCloseAlgorithmProvider(alg, 0)


class CngEcdsaP256Verifier(Verifier):
    """ECDSA P-256 / SHA-256 through Windows CNG. The key is checked at construction (CNG refuses a point that is not
    on the curve), so a bad built-in key fails when the updater is made, not at the first update. A new key handle is
    imported for every verify(): no handle outlives a call, and instances are safe to share between threads."""

    def __init__(self, public_key: bytes):
        key = bytes(public_key)
        if len(key) != PUBLIC_KEY_BYTES or key[0] != 0x04:
            raise SignatureError("a public key must be a 65-byte uncompressed P-256 point (0x04 || X || Y)")
        self.public_key = key
        self._blob = struct.pack("<II", _PUBLIC_P256_MAGIC, COORD_BYTES) + key[1:]
        with _imported(self._blob):
            pass

    def verify(self, message: bytes, signature: bytes) -> bool:
        if not isinstance(signature, (bytes, bytearray)) or len(signature) != SIGNATURE_BYTES:
            return False
        digest = hashlib.sha256(bytes(message)).digest()
        try:
            with _imported(self._blob) as (api, key):
                status = api.BCryptVerifySignature(key, None, digest, len(digest), bytes(signature),
                                                   SIGNATURE_BYTES, 0) & 0xFFFFFFFF
        except SignatureError as e:
            log.warning("signature not checked, treated as invalid: %s", e)
            return False
        if status == _STATUS_SUCCESS:
            return True
        if status != _STATUS_INVALID_SIGNATURE:
            log.warning("CNG verification error 0x%08X, treated as invalid", status)
        return False
