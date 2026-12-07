"""The owner's key tool (release_build/release_key.py; V1 Auto Update, F-14 / M9) - OFFLINE, Windows CNG.

Every key here is a THROWAWAY TEST KEY in a temporary folder outside the checkout, removed after the test; it is never
the production key and never built in (msbot.update.keys.TRUSTED_PUBLIC_KEYS holds only the owner's public key, pinned
as tests.update_helpers.RELEASE_PUBLIC_KEY). No network, no game."""
import io
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot.update import keys as K
from msbot.update.manifest import Manifest, encode_manifest, parse_manifest
from msbot.update.signature import CngEcdsaP256Verifier
from release_build import release_key as R

REPO = Path(R.__file__).resolve().parent.parent


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class TestReleaseKey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.assertFalse(R.in_git_tree(self.t / "k.key"), "the temporary folder must be outside every checkout")

    def run_main(self, argv):
        lines = []
        rc = R.main(argv, out=lines.append)
        return rc, "\n".join(lines)

    def test_generate_writes_the_private_key_only_to_the_file_and_prints_the_public_key(self):
        path = self.t / "owner.key"
        rc, text = self.run_main(["generate", "--out", str(path)])
        self.assertEqual(rc, 0, text)
        blob = path.read_bytes()
        self.assertEqual(len(blob), R.PRIVATE_BYTES)
        self.assertEqual(struct.unpack_from("<II", blob), (R.PRIVATE_MAGIC, R.COORD))
        public = bytes.fromhex(text.splitlines()[2])
        self.assertEqual((len(public), public[0]), (65, 4))
        self.assertEqual(public[1:], blob[8:72])                          # X || Y of the same key
        self.assertIn(R.keys_line(public), text)
        d = blob[72:]
        for form in (d.hex(), d.hex().upper(), blob.hex()):
            self.assertNotIn(form, text)                                  # the private key is never printed
        rc, again = self.run_main(["public", "--key", str(path)])
        self.assertEqual((rc, again.splitlines()[1]), (0, public.hex()))
        self.assertNotIn(d.hex(), again)

    def test_a_key_file_signs_manifests_the_application_verifies(self):
        path = self.t / "owner.key"
        public = R.generate(path)
        m = Manifest(version="1.0.1", min_version="1.0.0", package="MSFarmBot-1.0.1.zip", size=1, sha256="0" * 64,
                     notes="")
        with R.Signer(path) as s:
            self.assertEqual(s.public_key, public)
            data = encode_manifest(m, s.sign)
            self.assertEqual(len(s.sign(b"x")), 64)
        self.assertEqual(parse_manifest(data, (CngEcdsaP256Verifier(public),)).version, "1.0.1")
        self.assertFalse(R.built_in(public))                              # a test key is never built in
        with mock.patch.object(K, "TRUSTED_PUBLIC_KEYS", (public.hex().upper(),)):
            self.assertTrue(R.built_in(public))

    def test_an_existing_file_is_never_replaced(self):
        path = self.t / "owner.key"
        path.write_bytes(b"keep me")
        rc, text = self.run_main(["generate", "--out", str(path)])
        self.assertEqual(rc, 2)
        self.assertIn("already exists", text)
        self.assertEqual(path.read_bytes(), b"keep me")

    def test_never_inside_a_git_checkout(self):
        inside = REPO / "release_build" / "never-written.key"
        rc, text = self.run_main(["generate", "--out", str(inside)])
        self.assertEqual(rc, 2)
        self.assertIn("inside a Git checkout", text)
        self.assertFalse(inside.exists())
        other = self.t / "another-repo"
        (other / ".git").mkdir(parents=True)
        (other / "sub").mkdir()
        with self.assertRaisesRegex(R.ReleaseKeyError, "Git checkout"):
            R.generate(other / "sub" / "k.key")
        self.assertEqual(sorted(p.name for p in (other / "sub").iterdir()), [])
        with self.assertRaisesRegex(R.ReleaseKeyError, "does not exist"):
            R.generate(self.t / "missing" / "k.key")

    def test_a_junction_into_a_git_checkout_is_inside_it(self):
        """M9 review m-2: a folder outside every checkout that is a junction into one leads the key into the tree."""
        from tests.update_helpers import make_junction
        other = self.t / "another-repo"
        (other / ".git").mkdir(parents=True)
        (other / "sub").mkdir()
        link = self.t / "outside"
        make_junction(other / "sub", link)
        self.assertFalse(any((d / ".git").exists() for d in (link / "k.key").parents))   # not inside as written
        self.assertTrue(R.in_git_tree(link / "k.key"))
        with self.assertRaisesRegex(R.ReleaseKeyError, "Git checkout"):
            R.generate(link / "k.key")
        self.assertEqual(sorted(p.name for p in (other / "sub").iterdir()), [])

    def test_a_file_that_is_not_a_key_is_refused(self):
        for name, data in (("empty", b""), ("short", b"x" * 50), ("long", b"x" * 200),
                           ("public", struct.pack("<II", R.PUBLIC_MAGIC, 32) + b"\x01" * 96)):
            with self.subTest(name=name):
                (self.t / name).write_bytes(data)
                with self.assertRaisesRegex(R.ReleaseKeyError, "not an MS Farm Bot update-signing key"):
                    R.Signer(self.t / name)
        rc, text = self.run_main(["public", "--key", str(self.t / "nothing")])
        self.assertEqual(rc, 2)
        self.assertIn("could not be read", text)

    def test_two_keys_differ_and_neither_is_built_in(self):
        from tests.update_helpers import RELEASE_PUBLIC_KEY
        a, b = R.generate(self.t / "a.key"), R.generate(self.t / "b.key")
        self.assertNotEqual(a, b)
        self.assertEqual(K.TRUSTED_PUBLIC_KEYS, (RELEASE_PUBLIC_KEY,))      # the owner's public key only
        self.assertFalse(R.built_in(a) or R.built_in(b))


if __name__ == "__main__":
    unittest.main()
