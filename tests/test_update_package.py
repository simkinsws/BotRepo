"""The update package builder (release_build/package_update.py; M9, F-14) - OFFLINE, end to end in temporary folders:
a fake one-folder build -> package + signed manifest -> verify -> stage -> apply -> the launcher's choice -> the
application's start hook. Signed with an EPHEMERAL CNG test key (tests.update_helpers); the built-in key list stays
empty. Nothing is started, nothing is downloaded, the real %LOCALAPPDATA% is never used."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.update import apply as A
from msbot.update import keys as K
from msbot.update import startup as S
from msbot.update import updater as U
from msbot.update.errors import ManifestError, PackageError, SignatureError
from msbot.update.manifest import parse_manifest
from msbot.update.signature import CngEcdsaP256Verifier
from msbot.update.source import MANIFEST_NAME, LocalFileSource
from release_build import package_update as P
from tests.update_helpers import make_junction

EXE = b"MZ new build"
BIG = bytes(range(256)) * 8_000


@unittest.skipUnless(sys.platform == "win32", "Windows CNG and CreateFile")
class PackageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer = CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        patcher = mock.patch.object(S, "app_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.build = self.t / "dist" / "MSFarmBot-app"
        internal = self.build / L.BUNDLE_DIR
        (internal / "PySide6" / "plugins").mkdir(parents=True)
        (internal / "empty").mkdir()
        (self.build / L.APP_EXE).write_bytes(EXE)
        (self.build / "THIRD_PARTY_NOTICES.txt").write_text("notices")
        (internal / "base_library.zip").write_bytes(BIG)
        (internal / "PySide6" / "plugins" / "qwindows.dll").write_bytes(b"plugin")
        self.out = self.t / "update-out"
        self.root = self.t / "Programs" / "MS Farm Bot"
        self.data = self.t / "MS Farm Bot"
        self.parent = self.t / "staging"
        for d in (self.root / L.VERSIONS_DIR / "1.0.0" / L.BUNDLE_DIR, self.data, self.parent):
            d.mkdir(parents=True)
        (self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).write_bytes(b"MZ old")
        L.write_state(self.root, L.InstallState("1.0.0"))

    def package(self, **kw):
        args = {"sign": self.signer.sign, "version": "1.0.1", "min_version": "1.0.0", "notes": "Fixes."}
        args.update(kw)
        return P.build_update(self.build, self.out, **args)

    def updater(self, current="1.0.0", source=None):
        return U.Updater(current, source or LocalFileSource(self.out), self.trusted, self.parent)

    def quiet(self):
        return A.Quiesced(loop_stopped=True, keys_released=True, guard_ended=True)

    def versions(self):
        return sorted(p.name for p in (self.root / L.VERSIONS_DIR).iterdir())


class TestPackageContract(PackageCase):
    def test_the_archive_follows_the_package_contract(self):
        files = self.package()
        self.assertEqual(files.package, self.out / "MSFarmBot-1.0.1.zip")
        self.assertEqual(files.manifest_file, self.out / MANIFEST_NAME)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["MSFarmBot-1.0.1.zip", MANIFEST_NAME])
        with zipfile.ZipFile(files.package) as z:
            names = z.namelist()
            infos = z.infolist()
            plan, total = A.plan_entries(z)                                 # exactly what apply checks
        self.assertIn(L.APP_EXE, names)
        self.assertIn(L.BUNDLE_DIR + "/", names)
        self.assertIn("THIRD_PARTY_NOTICES.txt", names)                    # other root files ship too
        self.assertIn(L.BUNDLE_DIR + "/empty/", names)                     # an empty folder survives
        self.assertIn(L.BUNDLE_DIR + "/PySide6/plugins/qwindows.dll", names)
        self.assertFalse([n for n in names if "\\" in n or n.startswith("/") or ":" in n])
        self.assertEqual({i.compress_type for i in infos if not i.is_dir()}, {zipfile.ZIP_DEFLATED})
        self.assertEqual(total, len(EXE) + len(BIG) + len(b"plugin") + len(b"notices"))
        raw = files.package.read_bytes()
        self.assertEqual((files.manifest.size, files.manifest.sha256), (len(raw), hashlib.sha256(raw).hexdigest()))
        verified = parse_manifest(files.manifest_file.read_bytes(), self.trusted)
        self.assertEqual((verified.version, verified.min_version, verified.package, verified.notes),
                         ("1.0.1", "1.0.0", "MSFarmBot-1.0.1.zip", "Fixes."))

    def test_the_same_build_gives_the_same_package(self):
        a = self.package().package.read_bytes()
        shutil.rmtree(self.out)
        os.utime(self.build / L.APP_EXE, (1, 1))                           # file times do not matter
        self.assertEqual(self.package().package.read_bytes(), a)

    def test_a_stored_package_is_built_and_applies(self):
        files = self.package(method=zipfile.ZIP_STORED)
        with zipfile.ZipFile(files.package) as z:
            self.assertEqual({i.compress_type for i in z.infolist()}, {zipfile.ZIP_STORED})
        with self.updater().run(lambda _m: True).staged as staged:
            A.apply_update(staged, self.root, self.data, quiesced=self.quiet())
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).read_bytes(), EXE)
        with self.assertRaises(PackageError):
            P.build_zip(self.build, self.t / "x.zip", method=zipfile.ZIP_BZIP2)


class TestEndToEnd(PackageCase):
    def test_build_verify_stage_apply_start(self):
        self.assertEqual(K.TRUSTED_PUBLIC_KEYS, ())                        # no build accepts a package signed today
        files = self.package()
        result = self.updater().run(lambda manifest: manifest.version == "1.0.1")
        self.assertEqual(result.status, U.STAGED)
        with result.staged as staged:
            self.assertTrue(staged.verify())
            new = A.apply_update(staged, self.root, self.data, quiesced=self.quiet())
        self.assertEqual((new.current, new.previous, new.pending), ("1.0.1", "1.0.0", "1.0.1"))
        d = self.root / L.VERSIONS_DIR / "1.0.1"
        self.assertEqual((d / L.APP_EXE).read_bytes(), EXE)
        self.assertEqual((d / L.BUNDLE_DIR / "base_library.zip").read_bytes(), BIG)
        self.assertTrue((d / L.BUNDLE_DIR / "empty").is_dir())
        self.assertEqual((d / "THIRD_PARTY_NOTICES.txt").read_text(), "notices")
        decision = S.choose_version(self.root, self.data, now=1.0)        # the launcher picks the new version
        self.assertEqual((decision.version, decision.rolled_back, decision.attempt), ("1.0.1", False, 1))
        self.assertEqual(L.app_exe(self.root, decision.version).read_bytes(), EXE)
        started = S.on_application_start(found=(self.root, "1.0.1"), data=self.data, staging_parent=self.parent)
        self.assertEqual((started.version, started.started), ("1.0.1", True))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])
        self.assertEqual(files.manifest.version, "1.0.1")

    def test_a_tampered_package_is_refused(self):
        files = self.package()
        raw = bytearray(files.package.read_bytes())
        raw[len(raw) // 2] ^= 0x01                                         # one bit, same size
        files.package.write_bytes(bytes(raw))
        with self.assertRaisesRegex(PackageError, "SHA-256"):
            self.updater().run(lambda _m: True)
        self.assertEqual(list(self.parent.iterdir()), [])                  # nothing left staged
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0"])

    def test_a_tampered_manifest_or_another_key_is_refused(self):
        files = self.package()
        envelope = json.loads(files.manifest_file.read_text())
        import base64
        payload = json.loads(base64.b64decode(envelope["payload"]))
        payload["size"] += 1
        envelope["payload"] = base64.b64encode(json.dumps(payload).encode()).decode()
        files.manifest_file.write_text(json.dumps(envelope))
        with self.assertRaises(SignatureError):
            self.updater().check()
        from tests.update_helpers import CngTestSigner
        other = CngTestSigner()
        self.addCleanup(other.close)
        shutil.rmtree(self.out)
        self.package(sign=other.sign)
        with self.assertRaises(SignatureError):
            self.updater().check()
        with self.assertRaises(SignatureError):                            # the built-in keys: none
            U.Updater("1.0.0", LocalFileSource(self.out), staging_parent=self.parent).check()
        self.assertEqual(self.versions(), ["1.0.0"])


class TestRefusals(PackageCase):
    def assert_nothing_written(self):
        left = sorted(p.name for p in self.out.iterdir()) if self.out.exists() else []
        self.assertEqual(left, [])

    def test_a_build_folder_without_the_contract_is_refused(self):
        (self.build / L.APP_EXE).unlink()
        with self.assertRaisesRegex(PackageError, L.APP_EXE):
            self.package()
        (self.build / L.APP_EXE).write_bytes(EXE)
        shutil.rmtree(self.build / L.BUNDLE_DIR)
        with self.assertRaisesRegex(PackageError, L.BUNDLE_DIR):
            self.package()
        self.assert_nothing_written()

    def test_a_link_in_the_build_folder_is_refused(self):
        outside = self.t / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("not shipped")
        make_junction(outside, self.build / L.BUNDLE_DIR / "linked")
        with self.assertRaisesRegex(PackageError, "link or junction"):
            self.package()
        self.assert_nothing_written()

    def test_a_name_apply_would_refuse_is_refused(self):
        odd = "\\\\?\\" + str(self.build / L.BUNDLE_DIR / "trailing.")    # only an extended path can make it
        with open(odd, "wb") as f:
            f.write(b"x")
        self.addCleanup(os.remove, odd)
        with self.assertRaisesRegex(PackageError, "does not keep as written"):
            self.package()
        self.assert_nothing_written()

    def test_existing_output_is_never_replaced(self):
        self.package()
        before = {p.name: p.read_bytes() for p in self.out.iterdir()}
        with self.assertRaisesRegex(PackageError, "already exists"):
            self.package()
        (self.out / MANIFEST_NAME).unlink()
        with self.assertRaisesRegex(PackageError, "already exists"):      # the package itself
            self.package(notes="other")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["MSFarmBot-1.0.1.zip"])
        self.assertEqual((self.out / "MSFarmBot-1.0.1.zip").read_bytes(), before["MSFarmBot-1.0.1.zip"])

    def test_a_leftover_part_file_is_reported_and_kept(self):
        """A crashed build left <package>.part: the message says what it is and what to do; the file is not touched
        (the builder removes only a file it made in the same call)."""
        self.out.mkdir(parents=True)
        part = self.out / (P.package_name("1.0.1") + ".part")
        part.write_bytes(b"half a package")
        with self.assertRaisesRegex(PackageError, r"interrupted package build.*not a package.*Delete it by hand"):
            self.package()
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [part.name])
        self.assertEqual(part.read_bytes(), b"half a package")
        part.unlink()                                                      # the user's step
        self.assertTrue(self.package().package.is_file())

    def test_a_bad_signer_or_bad_fields_leave_nothing(self):
        with self.assertRaises(SignatureError):
            self.package(sign=lambda message: b"short")
        self.assert_nothing_written()
        with self.assertRaises(ManifestError):
            self.package(version="1.0")
        with self.assertRaises(ManifestError):
            self.package(min_version="2.0.0")
        self.assert_nothing_written()

    def test_the_output_folder_is_never_inside_the_build(self):
        with self.assertRaisesRegex(PackageError, "inside the build folder"):
            P.build_update(self.build, self.build / L.BUNDLE_DIR / "out", sign=self.signer.sign, version="1.0.1",
                           min_version="1.0.0", notes="")
        self.assertFalse((self.build / L.BUNDLE_DIR / "out").exists())


class TestNoKeyMaterial(unittest.TestCase):
    def test_the_builder_holds_no_key(self):
        """The signer is the caller's: the builder neither makes, reads nor lists a key."""
        import ast
        text = Path(P.__file__).read_text(encoding="utf-8")
        tree = ast.parse(text)
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
            {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(mods & {"msbot.update.keys", "msbot.update.signature", "ctypes"}, mods)
        for word in ("TRUSTED_PUBLIC_KEYS =", "BCrypt"):
            self.assertNotIn(word, text)
        self.assertEqual(K.TRUSTED_PUBLIC_KEYS, ())


if __name__ == "__main__":
    unittest.main()
