"""The owner's update-signing key (V1 Auto Update, F-14 / M9). Developer tool, never bundled (release_build is excluded
from every build). ECDSA P-256 with Windows CNG (bcrypt.dll from System32, through ctypes): the curve and encodings the
application's verifier expects (msbot.update.signature: a 65-byte uncompressed public key, 64-byte r || s signatures).

THE OWNER RUNS IT HIMSELF. No agent, build step or test makes the production key (the tests use throwaway keys in
temporary folders), and no key is ever committed, uploaded or printed by this tool:

    python -m release_build.release_key generate --out <a NEW file OUTSIDE any Git checkout, e.g. on an encrypted drive>
        Makes a new key pair. The PRIVATE key goes ONLY into that new file (CNG's ECCPRIVATEBLOB, 104 bytes; created
        exclusively, an existing file is never replaced) and is never printed. The PUBLIC key is printed with the line
        to paste into msbot/update/keys.py (a reviewed release commit), after a sign-and-verify self-check.
    python -m release_build.release_key public --key <private key file>
        Prints the public key of an existing key file again (to compare with keys.py). Never the private key.

Signing: Signer(path) (release_build/package_update.py --key): sign(message) -> the 64-byte r || s of SHA-256(message).
The key file is only read; nothing is copied or cached on disk.

Refused (nothing written): an output path inside any Git working tree (a folder with .git on the way up: this checkout
included), an existing file, a key file that is not a P-256 private blob. The key file is NOT encrypted: its custody
(an offline or encrypted drive, a backup copy, who holds it) is the owner's; release_build/PUBLISHING.md."""
import argparse
import ctypes
import hashlib
import os
import struct
import sys
from pathlib import Path

ALGORITHM = "ECDSA_P256"
PRIVATE_BLOB, PUBLIC_BLOB = "ECCPRIVATEBLOB", "ECCPUBLICBLOB"
PRIVATE_MAGIC, PUBLIC_MAGIC = 0x32534345, 0x31534345          # BCRYPT_ECDSA_PRIVATE_P256_MAGIC ('ECS2') / PUBLIC ('ECS1')
COORD = 32
PRIVATE_BYTES = 8 + 3 * COORD                                  # header, X, Y, d
PUBLIC_BYTES = 8 + 2 * COORD
SIGNATURE_BYTES = 2 * COORD
_SYSTEM32 = 0x00000800


class ReleaseKeyError(Exception):
    """The key could not be made, written or read (nothing secret in the message)."""


def _api():
    if sys.platform != "win32":
        raise ReleaseKeyError("Windows CNG (bcrypt.dll) is needed")
    dll = ctypes.WinDLL("bcrypt.dll", winmode=_SYSTEM32)
    h, u, p, w = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_wchar_p
    pu = ctypes.POINTER(u)
    for name, args in (("BCryptOpenAlgorithmProvider", (ctypes.POINTER(h), w, w, u)),
                       ("BCryptCloseAlgorithmProvider", (h, u)),
                       ("BCryptGenerateKeyPair", (h, ctypes.POINTER(h), u, u)),
                       ("BCryptFinalizeKeyPair", (h, u)),
                       ("BCryptExportKey", (h, h, w, p, u, pu, u)),
                       ("BCryptImportKeyPair", (h, h, w, ctypes.POINTER(h), p, u, u)),
                       ("BCryptSignHash", (h, p, p, u, p, u, pu, u)),
                       ("BCryptDestroyKey", (h,))):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, ctypes.c_long
    return dll


def _ok(status, what):
    if status & 0xFFFFFFFF:
        raise ReleaseKeyError(f"{what} failed (CNG status 0x{status & 0xFFFFFFFF:08X})")


class _Key:
    """One CNG key handle with its provider; destroyed by close()."""

    def __init__(self, blob=None):
        self._dll, self._alg, self._key = _api(), ctypes.c_void_p(), ctypes.c_void_p()
        try:
            _ok(self._dll.BCryptOpenAlgorithmProvider(ctypes.byref(self._alg), ALGORITHM, None, 0), "opening CNG")
            if blob is None:
                _ok(self._dll.BCryptGenerateKeyPair(self._alg, ctypes.byref(self._key), 256, 0), "key generation")
                _ok(self._dll.BCryptFinalizeKeyPair(self._key, 0), "key generation")
            else:
                buf = ctypes.create_string_buffer(bytes(blob), len(blob))
                try:
                    _ok(self._dll.BCryptImportKeyPair(self._alg, None, PRIVATE_BLOB, ctypes.byref(self._key), buf,
                                                      len(blob), 0), "reading the key")
                finally:
                    ctypes.memset(buf, 0, len(blob))
        except BaseException:
            self.close()
            raise

    def export(self, kind, size):
        """The key's blob of `kind` in a ctypes buffer (the caller clears a private one)."""
        buf, n = ctypes.create_string_buffer(size), ctypes.c_ulong()
        _ok(self._dll.BCryptExportKey(self._key, None, kind, buf, size, ctypes.byref(n), 0), "exporting the key")
        if n.value != size:
            raise ReleaseKeyError("the key blob has an unexpected size")
        return buf

    def public_key(self):
        """The 65-byte uncompressed public key 0x04 || X || Y."""
        buf = self.export(PUBLIC_BLOB, PUBLIC_BYTES)
        magic, n = struct.unpack_from("<II", buf.raw)
        if (magic, n) != (PUBLIC_MAGIC, COORD):
            raise ReleaseKeyError("not a P-256 public key")
        return b"\x04" + buf.raw[8:PUBLIC_BYTES]

    def sign(self, message):
        digest = hashlib.sha256(bytes(message)).digest()
        out, n = ctypes.create_string_buffer(SIGNATURE_BYTES), ctypes.c_ulong()
        _ok(self._dll.BCryptSignHash(self._key, None, digest, len(digest), out, SIGNATURE_BYTES, ctypes.byref(n), 0),
            "signing")
        if n.value != SIGNATURE_BYTES:
            raise ReleaseKeyError("the signature has an unexpected size")
        return out.raw[:SIGNATURE_BYTES]

    def close(self):
        if self._key:
            self._dll.BCryptDestroyKey(self._key)
            self._key = ctypes.c_void_p()
        if self._alg:
            self._dll.BCryptCloseAlgorithmProvider(self._alg, 0)
            self._alg = ctypes.c_void_p()


def in_git_tree(path):
    """True when `path` lies inside a Git working tree (a .git file or folder in one of its parent folders), as written
    OR as resolved (os.path.realpath: a junction or a symbolic link outside the tree that leads into it counts as
    inside). The file need not exist; its existing folders are resolved."""
    for p in (Path(os.path.abspath(path)), Path(os.path.realpath(path))):
        if any((d / ".git").exists() for d in p.parents):
            return True
    return False


def _self_check(key, public):
    """Sign and verify with the application's own verifier: the pair works and the public key is the right one."""
    from msbot.update.signature import CngEcdsaP256Verifier
    message = b"msbot-update-key-self-check\n" + os.urandom(16)
    if CngEcdsaP256Verifier(public).verify(message, key.sign(message)) is not True:
        raise ReleaseKeyError("the new key failed its sign-and-verify self-check")


def generate(out):
    """Make a key pair; write the private blob to the NEW file `out` (outside any Git tree). Returns the public key
    (65 bytes). The private key is never returned, printed or logged."""
    out = Path(os.path.abspath(out))
    if in_git_tree(out):
        raise ReleaseKeyError(f"{out} is inside a Git checkout: keep the private key outside every repository")
    if not out.parent.is_dir():
        raise ReleaseKeyError(f"the folder {out.parent} does not exist")
    key = _Key()
    try:
        public = key.public_key()
        _self_check(key, public)
        blob = key.export(PRIVATE_BLOB, PRIVATE_BYTES)
        try:
            magic, n = struct.unpack_from("<II", blob.raw)
            if (magic, n) != (PRIVATE_MAGIC, COORD):
                raise ReleaseKeyError("CNG returned an unexpected private key format")
            try:
                fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            except FileExistsError:
                raise ReleaseKeyError(f"{out} already exists: an existing file is never replaced") from None
            except OSError as e:
                raise ReleaseKeyError(f"{out} could not be created ({e.strerror or e})") from None
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(blob.raw[:PRIVATE_BYTES])
            except BaseException:
                try:
                    os.remove(out)                          # only the file this call created
                except OSError:
                    pass
                raise
        finally:
            ctypes.memset(blob, 0, PRIVATE_BYTES)
    finally:
        key.close()
    with Signer(out) as again:                              # the written file holds the same key
        if again.public_key != public:
            raise ReleaseKeyError("the written key file does not hold the new key")
    return public


def read_private(path):
    """The private blob of a key file (size and format checked)."""
    try:
        with open(path, "rb") as f:
            blob = f.read(PRIVATE_BYTES + 1)
    except OSError as e:
        raise ReleaseKeyError(f"the key file could not be read ({e.strerror or e})") from None
    if len(blob) != PRIVATE_BYTES or struct.unpack_from("<II", blob) != (PRIVATE_MAGIC, COORD):
        raise ReleaseKeyError("this is not an MS Farm Bot update-signing key file (a P-256 ECCPRIVATEBLOB)")
    return blob


class Signer:
    """The key of a key file, for signing: sign(message) -> 64 bytes r || s; public_key (65 bytes); close()."""

    def __init__(self, path):
        self._key = _Key(read_private(path))
        try:
            self.public_key = self._key.public_key()
        except BaseException:
            self._key.close()
            raise

    def sign(self, message):
        return self._key.sign(message)

    def close(self):
        self._key.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def built_in(public):
    """True when the 65-byte `public` key is one of the keys built into the application
    (msbot.update.keys.TRUSTED_PUBLIC_KEYS): only then would an installed build accept what it signs."""
    from msbot.update import keys
    return public.hex() in {k.lower() for k in keys.TRUSTED_PUBLIC_KEYS}


def keys_line(public):
    return f'TRUSTED_PUBLIC_KEYS = ("{public.hex()}",)'


def main(argv=None, out=print):
    ap = argparse.ArgumentParser(prog="python -m release_build.release_key",
                                 description="The owner's update-signing key (see release_build/PUBLISHING.md).")
    sub = ap.add_subparsers(dest="command", required=True)
    g = sub.add_parser("generate", help="make a new key pair; the private key goes only into --out")
    g.add_argument("--out", required=True, help="a NEW file outside any Git checkout")
    p = sub.add_parser("public", help="print the public key of a key file")
    p.add_argument("--key", required=True)
    a = ap.parse_args(argv)
    try:
        if a.command == "generate":
            public = generate(a.out)
            out(f"Private key written to {os.path.abspath(a.out)} (never printed). Keep it secret, offline and "
                "backed up; never commit or upload it.")
        else:
            with Signer(a.key) as s:
                public = s.public_key
    except ReleaseKeyError as e:
        out(f"REFUSED: {e}")
        return 2
    out("Public key:")
    out(public.hex())
    out("For msbot/update/keys.py (a reviewed release commit):")
    out(keys_line(public))
    return 0


if __name__ == "__main__":
    sys.exit(main())
