"""TEST-ONLY helpers for the msbot.update tests.

CngTestSigner makes an EPHEMERAL ECDSA P-256 key pair with Windows CNG for one test run. The private key exists only
inside this process (it is never exported or written to disk). It is NOT a release key and is never built into the
application: tests.test_update_manifest pins msbot.update.keys.TRUSTED_PUBLIC_KEYS to RELEASE_PUBLIC_KEY.

RELEASE_PUBLIC_KEY is the owner's update-signing PUBLIC key, built in since 0.1.2. It is repeated here on purpose: a
change of the built-in key list fails the tests until this pin is changed in the same reviewed commit.

distributable_build / record_every_gate (INV-46, 2026-12-10): the update packager packages only a --distributable build
while every decision gate is recorded. The package tests mark their FAKE build folder as such a build and read every
gate as recorded for one test only (mock.patch, undone at the test's cleanup): release_build/decisions.py itself is
never written, and no real decision is implied.

make_junction / make_symlink create links inside a test's temporary folder (skipping where the system forbids it).
resolving_into / unreachable change only how os.path.realpath resolves one path (a junction-like resolver, M9
review M-3 / M-4): no link or junction is made."""
import ctypes
import hashlib
import os
import struct
import unittest
from contextlib import contextmanager
from unittest import mock

_SYSTEM32 = 0x00000800
_MAGIC_PUBLIC_P256 = 0x31534345

RELEASE_PUBLIC_KEY = ("040632a7c5ba6895971c670d44b4b9d210e5668d80a3bb06c52a45aacc11938dbed463791eece4f908e5f19856716e8446c96e49"
                      "b75f30d2b3c7256c034319e3c2")


def distributable_build(build_dir, version):
    """TEST-ONLY: write into a FAKE one-folder build the record release_build/build.py --distributable writes once every
    distribution gate passed (release_build.licenses.DISTRIBUTABLE_RECORD), for `version`."""
    from release_build import licenses as LIC
    with open(os.path.join(build_dir, LIC.DISTRIBUTABLE_RECORD), "w", encoding="utf-8", newline="\n") as f:
        f.write(LIC.distributable_record(version))


def record_every_gate(case):
    """TEST-ONLY: every decision gate of release_build/decisions.py reads as recorded during the test `case` (undone at
    its cleanup). Not a decision: the module file is never written."""
    from release_build import decisions as D
    for name, _what in D.GATES:
        patcher = mock.patch.object(D, name, f"TEST ONLY, not a decision: {name} read as recorded by {case.id()}")
        patcher.start()
        case.addCleanup(patcher.stop)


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


def _below(path, base):
    """The part of `path` below `base` ('' for `base` itself), or None when `path` is not `base` or below it."""
    a = os.path.abspath(os.fspath(path))
    b = os.path.normcase(os.path.abspath(os.fspath(base))).rstrip(r"\/")
    na = os.path.normcase(a)
    if na == b or na.startswith(b + os.sep):
        return a[len(b):].lstrip(r"\/")
    return None


@contextmanager
def resolving_into(link, target):
    """os.path.realpath resolves `link` and every path below it into `target`, as a directory junction link -> target
    would. No junction is made; every other path resolves as usual."""
    real = os.path.realpath

    def realpath(path, *args, **kwargs):
        rest = _below(path, link)
        if rest is None:
            return real(path, *args, **kwargs)
        return real(os.path.join(os.fspath(target), rest) if rest else os.fspath(target), *args, **kwargs)

    with mock.patch.object(os.path, "realpath", realpath):
        yield


@contextmanager
def unreachable(link, winerror=1231):
    """os.path.realpath raises OSError for `link` and every path below it, as for a junction whose target cannot be
    reached (Windows error 1231: the network location cannot be reached; 59 / 64 alike). Nothing is made."""
    real = os.path.realpath

    def realpath(path, *args, **kwargs):
        if _below(path, link) is None:
            return real(path, *args, **kwargs)
        raise OSError(0, "The network location cannot be reached", os.fspath(path), winerror)

    with mock.patch.object(os.path, "realpath", realpath):
        yield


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
