"""The update package builder (release_build/package_update.py; M9, F-14) - OFFLINE, end to end in temporary folders:
a fake one-folder build -> package + signed manifest -> verify -> stage -> apply -> the launcher's choice -> the
application's start hook. Signed with an EPHEMERAL CNG test key (tests.update_helpers; the command line's tests use a
throwaway key file in the temporary folder); the built-in key list holds only the owner's public key (pinned as
tests.update_helpers.RELEASE_PUBLIC_KEY), which no test key matches. The licence texts come from a test
notices folder. Nothing is started, nothing is downloaded, the real %LOCALAPPDATA% is never used."""
import contextlib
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
from release_build import licenses as LIC
from release_build import package_update as P
from release_build import decisions as D
from tests.update_helpers import distributable_build, make_junction, make_symlink, record_every_gate

REAL_DECISIONS = {name: getattr(D, name) for name, _what in D.GATES}     # as recorded in the file (before any patch)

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
        self.notices = self.t / "notices"                                  # the licence texts a package must carry
        (self.notices / "qt").mkdir(parents=True)
        (self.notices / "LGPL-3.0.txt").write_bytes(b"lgpl text\n")
        (self.notices / "qt" / "Qt-notices.txt").write_bytes(b"qt text\n")
        LIC.copy_licences(self.build, self.notices)                         # as release_build/build.py does
        record_every_gate(self)                                             # INV-46: read as recorded, this test only
        distributable_build(self.build, "1.0.1")                            # as build.py --distributable marks it
        self.out = self.t / "update-out"
        self.root = self.t / "Programs" / "MS Farm Bot"
        self.data = self.t / "MS Farm Bot"
        self.parent = self.t / "staging"
        for d in (self.root / L.VERSIONS_DIR / "1.0.0" / L.BUNDLE_DIR, self.data, self.parent):
            d.mkdir(parents=True)
        (self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).write_bytes(b"MZ old")
        L.write_state(self.root, L.InstallState("1.0.0"))

    def package(self, **kw):
        args = {"sign": self.signer.sign, "version": "1.0.1", "min_version": "1.0.0", "notes": "Fixes.",
                "notices_dir": self.notices}
        args.update(kw)
        distributable_build(self.build, args["version"])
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
        self.assertIn("licenses/LGPL-3.0.txt", names)                       # and the licence texts
        self.assertIn("licenses/qt/Qt-notices.txt", names)
        self.assertIn(LIC.DISTRIBUTABLE_RECORD, names)                     # the build's distributable record ships
        self.assertIn(L.BUNDLE_DIR + "/empty/", names)                     # an empty folder survives
        self.assertIn(L.BUNDLE_DIR + "/PySide6/plugins/qwindows.dll", names)
        self.assertFalse([n for n in names if "\\" in n or n.startswith("/") or ":" in n])
        self.assertEqual({i.compress_type for i in infos if not i.is_dir()}, {zipfile.ZIP_DEFLATED})
        self.assertEqual(total, len(EXE) + len(BIG) + len(b"plugin") + len(b"notices") + len(b"lgpl text\n") +
                         len(b"qt text\n") + len(LIC.distributable_record("1.0.1").encode("utf-8")))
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
        from tests.update_helpers import RELEASE_PUBLIC_KEY                 # built in: the owner's key, not this test's
        self.assertEqual(K.TRUSTED_PUBLIC_KEYS, (RELEASE_PUBLIC_KEY,))
        self.assertNotIn(self.signer.public_key, [bytes.fromhex(k) for k in K.TRUSTED_PUBLIC_KEYS])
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
        self.assertEqual((started.version, started.started), ("1.0.1", False))      # proven only at readiness
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        ready = S.on_application_ready(found=(self.root, "1.0.1"), data=self.data)
        self.assertEqual((ready.version, ready.recorded, ready.updated_from), ("1.0.1", True, "1.0.0"))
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
        with self.assertRaises(SignatureError):                            # the built-in (owner's) key: not this one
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
                           min_version="1.0.0", notes="", notices_dir=self.notices)
        self.assertFalse((self.build / L.BUNDLE_DIR / "out").exists())


class TestLicences(PackageCase):
    """Every update carries THIRD_PARTY_NOTICES.txt and the licenses folder equal to the notices folder
    (release_build.licenses.package_problems, used as it is); otherwise no package is built and nothing is signed."""

    def refused(self, why):
        sign = mock.Mock(side_effect=self.signer.sign)
        with self.assertRaisesRegex(PackageError, "lacks its licence texts") as cm:
            self.package(sign=sign)
        self.assertIn(why, str(cm.exception))
        sign.assert_not_called()                                           # refused before signing
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [])  # the part file is removed too

    def test_missing_notices_file(self):
        (self.build / LIC.NOTICES_FILE).unlink()
        self.refused(f"{LIC.NOTICES_FILE} is missing")

    def test_missing_licences_folder(self):
        shutil.rmtree(self.build / LIC.LICENCES_FOLDER)
        self.refused(f"{LIC.LICENCES_FOLDER}/LGPL-3.0.txt is missing")

    def test_a_changed_missing_or_extra_licence_text(self):
        (self.build / LIC.LICENCES_FOLDER / "LGPL-3.0.txt").write_text("edited\n")
        self.refused("differs")
        LIC.copy_licences(self.build, self.notices)
        (self.build / LIC.LICENCES_FOLDER / "qt" / "Qt-notices.txt").unlink()
        self.refused("qt/Qt-notices.txt is missing")
        LIC.copy_licences(self.build, self.notices)
        (self.build / LIC.LICENCES_FOLDER / "extra.txt").write_text("?")
        self.refused("not in release_build/notices")

    def test_crlf_texts_are_the_same_texts(self):
        (self.build / LIC.LICENCES_FOLDER / "LGPL-3.0.txt").write_bytes(b"lgpl text\r\n")
        self.assertTrue(self.package().package.is_file())

    def test_the_default_is_the_release_notices_folder(self):
        with mock.patch.object(LIC, "package_problems", return_value=[]) as check:
            files = P.build_update(self.build, self.out, sign=self.signer.sign, version="1.0.1",
                                   min_version="1.0.0", notes="")
        self.assertEqual(check.call_args[0][1], None)                      # licenses.py's own default: NOTICES_DIR
        self.assertEqual(check.call_args[0][0].name, "MSFarmBot-1.0.1.zip.part")
        self.assertTrue(files.package.is_file())

    def test_a_failing_check_removes_the_part_file(self):
        with mock.patch.object(LIC, "package_problems", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.package()
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [])


class TestCommandLine(PackageCase):
    """`python -m release_build.package_update` with a throwaway key file (release_build.release_key) in the temporary
    folder: the owner's command, never with the production key here."""

    def setUp(self):
        super().setUp()
        from release_build import release_key
        self.key = self.t / "owner.key"
        self.public = release_key.generate(self.key)
        self.notes = self.t / "notes.txt"
        self.notes.write_bytes(b"\xef\xbb\xbfWhat's new:\r\n- faster\r\n")

    def cli(self, *extra, trusted=True):
        lines = []
        keys = (self.public.hex(),) if trusted else ()
        argv = ["--app-dir", str(self.build), "--out", str(self.out), "--key", str(self.key), "--min-version", "1.0.0",
                "--notes-file", str(self.notes), "--version", "1.0.1", *extra]
        with mock.patch.object(K, "TRUSTED_PUBLIC_KEYS", keys), \
                mock.patch.object(LIC, "NOTICES_DIR", self.notices):          # the test texts as the default
            rc = P.main(argv, out=lines.append)
        return rc, "\n".join(lines)

    def test_it_packages_and_signs_with_the_owners_key(self):
        rc, text = self.cli()
        self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["MSFarmBot-1.0.1.zip", MANIFEST_NAME])
        self.assertIn("tagged v1.0.1", text)
        m = parse_manifest((self.out / MANIFEST_NAME).read_bytes(), (CngEcdsaP256Verifier(self.public),))
        self.assertEqual((m.version, m.min_version, m.package, m.notes),
                         ("1.0.1", "1.0.0", "MSFarmBot-1.0.1.zip", "What's new:\n- faster"))
        self.assertNotIn(self.key.read_bytes()[72:].hex(), text)          # never the private key

    def test_a_key_that_is_not_built_in_is_refused(self):
        rc, text = self.cli(trusted=False)
        self.assertEqual(rc, 3)
        self.assertIn("not in msbot/update/keys.py", text)
        self.assertFalse(self.out.exists())

    def test_bad_inputs_are_refused_and_leave_nothing(self):
        for name, change, code, why in (
                ("no key file", lambda: self.key.unlink(), 2, "could not be read"),
                ("no notes", lambda: self.notes.unlink(), 2, "notes file"),
                ("bad version", lambda: distributable_build(self.build, "1.0"), 4, "version"),   # an UpdateError
                ("not distributable as 1.0", None, 5, "distributable build of version 1.0")):    # INV-46, first
            with self.subTest(name=name):
                self.setUp()
                if change:
                    change()
                rc, text = self.cli(*(["--version", "1.0"] if "1.0" in name or name == "bad version" else []))
                self.assertEqual(rc, code, text)
                self.assertIn(why, text)
                left = sorted(p.name for p in self.out.iterdir()) if self.out.exists() else []
                self.assertEqual(left, [])


class TestDistributionGate(PackageCase):
    """INV-46 / final candidate review MINOR-2 (2026-12-10): an update package is a public distribution. It is prepared
    only when every decision in release_build/decisions.py is recorded AND the build folder is a --distributable build
    of the package's version (release_build.licenses' distribution checks, reused as they are); otherwise nothing is
    written, nothing is signed and the build folder is untouched."""

    def make(self, version="1.0.1"):
        """build_update WITHOUT package()'s record: what the build folder holds is what is tested."""
        self.sign = mock.Mock(side_effect=self.signer.sign)
        return P.build_update(self.build, self.out, sign=self.sign, version=version, min_version="1.0.0",
                              notes="Fixes.", notices_dir=self.notices)

    def snapshot(self):
        return {p.relative_to(self.build).as_posix(): p.read_bytes() for p in self.build.rglob("*") if p.is_file()}

    def refused(self, *why, version="1.0.1"):
        before = self.snapshot()
        with self.assertRaisesRegex(PackageError, "would be a public distribution") as cm:
            self.make(version)
        for w in why:
            self.assertIn(w, str(cm.exception))
        self.sign.assert_not_called()                                      # nothing signed
        left = sorted(p.name for p in self.out.iterdir()) if self.out.exists() else []
        self.assertEqual(left, [])                                          # no package, manifest or part file
        self.assertEqual(self.snapshot(), before)                           # the build folder is untouched
        return str(cm.exception)

    def test_approved_a_distributable_build_with_every_decision_recorded_is_packaged(self):
        files = self.make()
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["MSFarmBot-1.0.1.zip", MANIFEST_NAME])
        self.sign.assert_called_once()
        self.assertEqual(LIC.package_distribution_problems(files.package, "1.0.1"), [])
        self.assertEqual(parse_manifest(files.manifest_file.read_bytes(), self.trusted).version, "1.0.1")

    def test_each_open_decision_refuses(self):
        for name, _what in D.GATES:
            with self.subTest(gate=name), mock.patch.object(D, name, None):
                self.refused(f"release_build/decisions.py {name} is None", "unrecorded user decision")

    def test_the_decisions_as_recorded_in_the_file(self):
        """With the real decisions file: while any gate is open even a distributable build is refused and every open
        gate is named; once all are recorded (owner, 2026-12-10: release preparation) the package is made."""
        with contextlib.ExitStack() as st:
            for name, value in REAL_DECISIONS.items():
                st.enter_context(mock.patch.object(D, name, value))
            still_open = [name for name, _what in D.open_gates()]
            if not still_open:                                              # the owner recorded them all since
                self.assertTrue(self.make().package.is_file())
                return
            text = self.refused()
            for name in still_open:
                self.assertIn(f"decisions.py {name} is None", text)

    def test_an_internal_build_is_refused_even_with_every_decision_recorded(self):
        (self.build / LIC.DISTRIBUTABLE_RECORD).unlink()                    # build.py without --distributable
        self.refused(f"{LIC.DISTRIBUTABLE_RECORD} is missing", "not a distributable build")

    def test_a_record_of_another_version_or_an_edited_record_is_refused(self):
        distributable_build(self.build, "1.0.0")
        self.refused("not the record of a distributable build of version 1.0.1")
        (self.build / LIC.DISTRIBUTABLE_RECORD).write_text("DISTRIBUTABLE\n", encoding="utf-8")
        self.refused("not the record of a distributable build of version 1.0.1")

    def test_a_linked_record_is_not_followed(self):
        real = self.t / "elsewhere.txt"
        real.write_text(LIC.distributable_record("1.0.1"), encoding="utf-8")
        (self.build / LIC.DISTRIBUTABLE_RECORD).unlink()
        make_symlink(real, self.build / LIC.DISTRIBUTABLE_RECORD, directory=False)
        self.refused(f"{LIC.DISTRIBUTABLE_RECORD} is missing")

    def test_notices_marked_not_for_distribution_are_refused(self):
        (self.build / LIC.NOTICES_FILE).write_text("THIRD-PARTY NOTICES\n\n" + LIC.NOT_DISTRIBUTABLE_HEAD +
                                                   "\n  - unrecorded user decision: x\n", encoding="utf-8")
        self.refused(f"{LIC.NOTICES_FILE} says NOT FOR DISTRIBUTION")

    def test_the_package_itself_is_checked_before_it_is_signed(self):
        with mock.patch.object(LIC, "package_distribution_problems", return_value=["the package lost its record"]) as c:
            self.refused("the package lost its record")
        self.assertEqual((c.call_args[0][0].name, c.call_args[0][1]), ("MSFarmBot-1.0.1.zip.part", "1.0.1"))
        from release_build import release_key                              # the command line: exit 5 there too
        key, notes = self.t / "owner.key", self.t / "notes.txt"
        public = release_key.generate(key)
        notes.write_text("Fixes.", encoding="utf-8")
        lines = []
        with mock.patch.object(LIC, "package_distribution_problems", return_value=["the package lost its record"]), \
                mock.patch.object(K, "TRUSTED_PUBLIC_KEYS", (public.hex(),)), \
                mock.patch.object(LIC, "NOTICES_DIR", self.notices):
            rc = P.main(["--app-dir", str(self.build), "--out", str(self.out), "--key", str(key), "--min-version",
                         "1.0.0", "--notes-file", str(notes), "--version", "1.0.1"], out=lines.append)
        self.assertEqual(rc, 5, lines); self.assertIn("the package lost its record", lines[0])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [])

    def test_the_command_line_refuses_before_the_notes_or_the_key_are_read(self):
        from release_build import release_key
        cases = (("an open decision", lambda: mock.patch.object(D, "GAME_ASSET_DISTRIBUTION_DECISION", None),
                  "GAME_ASSET_DISTRIBUTION_DECISION is None"),
                 ("an internal build", lambda: mock.patch.object(LIC, "DISTRIBUTABLE_RECORD", "NO_SUCH_RECORD.txt"),
                  "NO_SUCH_RECORD.txt is missing"))
        for name, patch, why in cases:
            with self.subTest(case=name), patch(), mock.patch.object(release_key, "Signer") as signer, \
                    mock.patch.object(Path, "read_text", side_effect=AssertionError("the notes were read")):
                lines = []
                rc = P.main(["--app-dir", str(self.build), "--out", str(self.out), "--key", str(self.t / "no.key"),
                             "--min-version", "1.0.0", "--notes-file", str(self.t / "no-notes.txt"),
                             "--version", "1.0.1"], out=lines.append)
                self.assertEqual(rc, 5, lines)
                self.assertTrue(lines[0].startswith("REFUSED: "), lines)
                self.assertIn(why, lines[0])
                signer.assert_not_called()                                  # the key file is never opened
                self.assertFalse(self.out.exists())


class TestNoKeyMaterial(unittest.TestCase):
    def test_the_builder_holds_no_key(self):
        """The signer is the caller's: the builder neither makes nor lists a key, and holds no key code. Its command
        line opens the owner's key file through release_build.release_key only."""
        import ast
        text = Path(P.__file__).read_text(encoding="utf-8")
        tree = ast.parse(text)
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
            {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(mods & {"msbot.update.keys", "msbot.update.signature", "ctypes"}, mods)
        for word in ("TRUSTED_PUBLIC_KEYS =", "BCrypt"):
            self.assertNotIn(word, text)
        from tests.update_helpers import RELEASE_PUBLIC_KEY
        self.assertEqual(K.TRUSTED_PUBLIC_KEYS, (RELEASE_PUBLIC_KEY,))      # only the owner's public key is built in
        self.assertNotIn(RELEASE_PUBLIC_KEY, text)                           # and the builder never names it


if __name__ == "__main__":
    unittest.main()
