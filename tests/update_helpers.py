"""TEST-ONLY helpers for the msbot.update tests.

CngTestSigner makes an EPHEMERAL ECDSA P-256 key pair with Windows CNG for one test run. The private key exists only
inside this process (it is never exported or written to disk). It is NOT a release key and is never built into the
application: tests.test_update_manifest pins msbot.update.keys.TRUSTED_PUBLIC_KEYS.

make_junction / make_symlink create links inside a test's temporary folder (skipping where the system forbids it)."""
import ctypes
import hashlib
import os
import struct
import unittest

_SYSTEM32 = 0x00000800
_MAGIC_PUBLIC_P256 = 0x31534345


def make_junction(target, link):
    """A directory junction `link` -> `target` (no admin rights needed). SkipTest where junctions cannot be made."""
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, AttributeError, OSError) as e:
        raise unittest.SkipTest(f"no directory junction here: {e}")


def make_symlink(target, link, directory):
    """A symbolic link `link` -> `target`. SkipTest where this account may not create symbolic links."""
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as e:
        raise unittest.SkipTest(f"no symbolic link here: {e}")


class CngTestSigner:
    def __init__(self):
        dll = ctypes.WinDLL("bcrypt.dll", winmode=_SYSTEM32)
        h, u, p, w = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_wchar_p
        pu = ctypes.POINTER(u)
        for name, args in (("BCryptOpenAlgorithmProvider", (ctypes.POINTER(h), w, w, u)),
                           ("BCryptCloseAlgorithmProvider", (h, u)),
                           ("BCryptGenerateKeyPair", (h, ctypes.POINTER(h), u, u)),
                           ("BCryptFinalizeKeyPair", (h, u)),
                           ("BCryptExportKey", (h, h, w, p, u, pu, u)),
                           ("BCryptSignHash", (h, p, p, u, p, u, pu, u)),
                           ("BCryptDestroyKey", (h,))):
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, ctypes.c_long
        self._dll, self._alg, self._key = dll, h(), h()
        self._ok(dll.BCryptOpenAlgorithmProvider(ctypes.byref(self._alg), "ECDSA_P256", None, 0))
        self._ok(dll.BCryptGenerateKeyPair(self._alg, ctypes.byref(self._key), 256, 0))
        self._ok(dll.BCryptFinalizeKeyPair(self._key, 0))
        blob, size = ctypes.create_string_buffer(72), u()
        self._ok(dll.BCryptExportKey(self._key, None, "ECCPUBLICBLOB", blob, 72, ctypes.byref(size), 0))
        magic, n = struct.unpack_from("<II", blob.raw)
        assert (magic, n, size.value) == (_MAGIC_PUBLIC_P256, 32, 72)
        self.public_key = b"\x04" + blob.raw[8:72]

    @staticmethod
    def _ok(status):
        if status & 0xFFFFFFFF:
            raise OSError(f"CNG status 0x{status & 0xFFFFFFFF:08X}")

    def sign(self, message):
        """The 64-byte r || s ECDSA signature of SHA-256(message)."""
        digest = hashlib.sha256(bytes(message)).digest()
        out, size = ctypes.create_string_buffer(64), ctypes.c_ulong()
        self._ok(self._dll.BCryptSignHash(self._key, None, digest, 32, out, 64, ctypes.byref(size), 0))
        return out.raw[:size.value]

    def close(self):
        if self._key:
            self._dll.BCryptDestroyKey(self._key)
            self._key = ctypes.c_void_p()
        if self._alg:
            self._dll.BCryptCloseAlgorithmProvider(self._alg, 0)
            self._alg = ctypes.c_void_p()
