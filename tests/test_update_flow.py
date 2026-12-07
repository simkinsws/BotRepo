"""The update flow (msbot.update.updater / source): check, user confirmation, download from a LOCAL file source into
staging, size and SHA-256 checks, downgrade refusal and cleanup on success and failure. Temporary folders only; the
keys are ephemeral CNG test keys (tests.update_helpers)."""
import ast
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from dataclasses import astuple
from pathlib import Path
from unittest import mock

import msbot.update as update_pkg
from msbot.update import updater as U
from msbot.update.errors import ManifestError, PackageError, SignatureError
from msbot.update.manifest import Manifest, encode_manifest, is_verified, parse_manifest
from msbot.update.signature import CngEcdsaP256Verifier, Verifier
from msbot.update.source import MANIFEST_NAME, LocalFileSource
from tests.update_helpers import make_junction, make_symlink

PACKAGE = bytes(range(256)) * 9000 + b"end"          # ~2.2 MB: several copy chunks
NAME = "MapleBot-1.0.1-update.zip"


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer, cls.other = CngTestSigner(), CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.addClassCleanup(cls.other.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.src, self.parent, self.outside = self.tmp / "source", self.tmp / "staging", self.tmp / "outside"
        for folder in (self.src, self.parent, self.outside):
            folder.mkdir()

    def publish(self, version="1.0.1", min_version="1.0.0", data=PACKAGE, name=NAME, signer=None, **kw):
        m = Manifest(version=version, min_version=min_version, package=name, size=kw.get("size", len(data)),
                     sha256=kw.get("sha256", hashlib.sha256(data).hexdigest()), notes="Release notes.")
        (self.src / MANIFEST_NAME).write_bytes(encode_manifest(m, (signer or self.signer).sign))
        (self.src / name).write_bytes(data)
        return m

    def updater(self, current="1.0.0", verifiers=None, source=None):
        return U.Updater(current, source or LocalFileSource(self.src),
                         self.trusted if verifiers is None else verifiers, self.parent)

    def staging_left(self):
        return sorted(p.name for p in self.parent.iterdir())

    def asker(self, answer):
        calls = []

        def confirm(manifest):
            calls.append(manifest)
            return answer
        return confirm, calls

    def verified(self):
        """The published manifest as parse_manifest returns it (a VerifiedManifest)."""
        return parse_manifest((self.src / MANIFEST_NAME).read_bytes(), self.trusted)

    def staged_package(self):
        return self.updater().run(lambda m: True).staged

    # -- check and confirm ------------------------------------------------------------------------------------
    def test_check_reports_an_available_update_without_downloading(self):
        m = self.publish()
        result = self.updater().check()
        self.assertEqual((result.status, astuple(result.manifest), result.staged), (U.AVAILABLE, astuple(m), None))
        self.assertTrue(is_verified(result.manifest))
        self.assertEqual(self.staging_left(), [])

    def test_confirmed_update_is_staged_and_verified(self):
        m = self.publish()
        confirm, calls = self.asker(True)
        result = self.updater().run(confirm)
        self.assertEqual(result.status, U.STAGED)
        self.assertEqual([astuple(c) for c in calls], [astuple(m)])
        self.assertIs(calls[0], result.manifest)
        staged = result.staged
        self.assertEqual(staged.path.read_bytes(), PACKAGE)
        self.assertEqual(staged.path.name, NAME)
        self.assertEqual(staged.folder.parent, self.parent)
        self.assertTrue(staged.folder.name.startswith(U.STAGING_PREFIX))
        self.assertEqual(sorted(p.name for p in staged.folder.iterdir()), sorted([NAME, U.MARKER]))
        self.assertTrue(staged.verify())
        self.assertTrue(staged.cleanup())
        self.assertEqual(self.staging_left(), [])
        self.assertTrue(staged.cleanup())                                  # idempotent

    def test_with_block_removes_the_staging(self):
        self.publish()
        with self.updater().run(lambda m: True).staged as staged:
            self.assertTrue(staged.path.is_file())
        self.assertEqual(self.staging_left(), [])

    def test_only_an_explicit_true_confirms(self):
        self.publish()
        for answer in (False, None, "yes", 1, [True]):
            confirm, calls = self.asker(answer)
            result = self.updater().run(confirm)
            self.assertEqual((result.status, result.staged, len(calls)), (U.DECLINED, None, 1), repr(answer))
        self.assertEqual(self.staging_left(), [])

    def test_confirm_failure_propagates_and_stages_nothing(self):
        self.publish()

        def broken(manifest):
            raise RuntimeError("UI gone")
        with self.assertRaises(RuntimeError):
            self.updater().run(broken)
        self.assertEqual(self.staging_left(), [])

    # -- versions ---------------------------------------------------------------------------------------------
    def test_same_or_older_version_is_never_offered_or_staged(self):
        """A downgrade, or a replayed older manifest with a valid signature. The staging step re-checks the versions
        itself, also for a VERIFIED manifest (so the refusal below is the version rule, not the trust rule)."""
        for offered in ("1.0.0", "1.0.1", "0.9.9"):
            self.publish(version=offered, min_version="0.0.1")
            confirm, calls = self.asker(True)
            result = self.updater(current="1.0.1").run(confirm)
            self.assertEqual((result.status, calls), (U.UP_TO_DATE, []), offered)
            with self.assertRaisesRegex(PackageError, "not newer"):
                self.updater(current="1.0.1")._stage(self.verified())
        self.assertEqual(self.staging_left(), [])

    def test_installed_version_below_min_version_needs_the_installer(self):
        self.publish(version="2.0.0", min_version="1.5.0")
        confirm, calls = self.asker(True)
        result = self.updater(current="1.0.0").run(confirm)
        self.assertEqual((result.status, calls), (U.MANUAL_REQUIRED, []))
        with self.assertRaisesRegex(PackageError, "min_version"):
            self.updater(current="1.0.0")._stage(self.verified())
        self.assertEqual(self.updater(current="1.5.0").check().status, U.AVAILABLE)
        self.assertEqual(self.staging_left(), [])

    # -- M1: trust and confirmation cannot be bypassed --------------------------------------------------------
    def test_there_is_no_public_download(self):
        self.assertFalse(hasattr(U.Updater, "download"))
        self.assertEqual([n for n in vars(U.Updater) if "stage" in n or "download" in n], ["_stage"])

    def test_staging_refuses_a_hand_built_manifest(self):
        """Fields that match the published package exactly, but never signature-checked."""
        m = self.publish()
        with self.assertRaisesRegex(PackageError, "verified"):
            self.updater()._stage(m)
        self.assertEqual(self.staging_left(), [])

    def test_hand_built_staged_package_refused(self):
        hand = self.publish()                                            # the same fields, never signature-checked
        folder = self.parent / (U.STAGING_PREFIX + "hand")
        folder.mkdir()
        (folder / U.MARKER).write_text("")
        (folder / NAME).write_bytes(PACKAGE)
        for manifest in (self.verified(), hand):
            with self.assertRaises(PackageError, msg=type(manifest).__name__):
                U.StagedPackage(folder / NAME, manifest, folder, self.parent)
        with self.assertRaises(PackageError):                            # a hand-built manifest, even with the token
            U.StagedPackage(folder / NAME, hand, folder, self.parent, _token=U._STAGED)
        self.assertTrue((folder / NAME).is_file())

    def test_staged_package_with_a_swapped_manifest_does_not_verify(self):
        hand = self.publish()
        with self.staged_package() as staged:
            self.assertTrue(staged.verify())
            staged.manifest = hand                                       # same fields, but not signature-checked
            self.assertFalse(staged.verify())
        self.assertEqual(self.staging_left(), [])

    # -- m2: verifier objects ---------------------------------------------------------------------------------
    def test_non_verifier_objects_refused_at_construction(self):
        class Duck:
            def verify(self, message, signature):
                return True

        for bad in ((Duck(),), (self.trusted[0], Duck()), (mock.MagicMock(),), (None,)):
            with self.assertRaises(SignatureError, msg=repr(bad)):
                self.updater(verifiers=bad)

    def test_truthy_non_bool_verifier_result_refused(self):
        class Truthy(Verifier):
            def verify(self, message, signature):
                return 1

        self.publish()
        confirm, calls = self.asker(True)
        with self.assertRaises(SignatureError):
            self.updater(verifiers=(Truthy(),)).run(confirm)
        self.assertEqual((calls, self.staging_left()), ([], []))

    def test_malformed_installed_version_refused(self):
        with self.assertRaises(ValueError):
            self.updater(current="1.0")

    # -- manifest refusals: nothing is asked or downloaded ----------------------------------------------------
    def test_tampered_manifest_refused_before_asking(self):
        self.publish()
        path = self.src / MANIFEST_NAME
        envelope = json.loads(path.read_bytes())
        payload = base64.b64decode(envelope["payload"]).replace(b'"1.0.1"', b'"1.0.2"', 1)
        envelope["payload"] = base64.b64encode(payload).decode()
        path.write_text(json.dumps(envelope))
        confirm, calls = self.asker(True)
        with self.assertRaises(SignatureError):
            self.updater().run(confirm)
        self.assertEqual((calls, self.staging_left()), ([], []))

    def test_wrong_key_refused_before_asking(self):
        self.publish(signer=self.other)
        confirm, calls = self.asker(True)
        with self.assertRaises(SignatureError):
            self.updater().run(confirm)
        self.assertEqual((calls, self.staging_left()), ([], []))

    def test_built_in_key_refuses_a_test_signed_update(self):
        """The default verifiers are the built-in key (the owner's, since 0.1.2); a test key's manifest is refused."""
        from tests.update_helpers import RELEASE_PUBLIC_KEY
        self.publish()
        u = U.Updater("1.0.0", LocalFileSource(self.src), staging_parent=self.parent)
        self.assertEqual([v.public_key for v in u.verifiers], [bytes.fromhex(RELEASE_PUBLIC_KEY)])
        with self.assertRaises(SignatureError):
            u.run(lambda m: True)
        self.assertEqual(self.staging_left(), [])

    def test_no_built_in_key_refuses_every_update(self):
        """A build without a key (0.1.0, 0.1.1) refuses every manifest, end to end through Updater.run."""
        self.publish()
        with mock.patch.object(update_pkg.keys, "TRUSTED_PUBLIC_KEYS", ()):
            u = U.Updater("1.0.0", LocalFileSource(self.src), staging_parent=self.parent)
        self.assertEqual(u.verifiers, ())
        confirm, calls = self.asker(True)
        with self.assertRaises(SignatureError):
            u.run(confirm)
        self.assertEqual((calls, self.staging_left()), ([], []))

    def test_missing_or_oversized_manifest_refused(self):
        with self.assertRaises(ManifestError):
            self.updater().check()
        (self.src / MANIFEST_NAME).write_bytes(b" " * (300 * 1024))
        with self.assertRaises(ManifestError):
            self.updater().check()

    # -- package refusals: the staging folder is removed ------------------------------------------------------
    def assert_refused(self, exc=PackageError):
        confirm, calls = self.asker(True)
        with self.assertRaises(exc):
            self.updater().run(confirm)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.staging_left(), [])

    def test_tampered_package_refused(self):
        self.publish()
        bad = bytearray(PACKAGE)
        bad[len(bad) // 2] ^= 0x01
        (self.src / NAME).write_bytes(bytes(bad))                          # same size, one bit changed
        self.assert_refused()

    def test_longer_package_refused(self):
        self.publish()
        (self.src / NAME).write_bytes(PACKAGE + b"x")
        self.assert_refused()

    def test_shorter_package_refused(self):
        self.publish()
        (self.src / NAME).write_bytes(PACKAGE[:-1])
        self.assert_refused()

    def test_missing_package_refused(self):
        self.publish()
        (self.src / NAME).unlink()
        self.assert_refused()

    def test_source_failure_during_the_copy_cleans_up(self):
        self.publish()

        class Failing(io.BytesIO):
            def read(self, n=-1):
                if self.tell() >= 1024 * 1024:
                    raise OSError("connection lost")
                return super().read(n)

        class Source(LocalFileSource):
            def open_package(self, name):
                return Failing(PACKAGE)

        confirm, _ = self.asker(True)
        with self.assertRaises(PackageError):
            self.updater(source=Source(self.src)).run(confirm)
        self.assertEqual(self.staging_left(), [])

    def test_interrupt_during_the_copy_cleans_up(self):
        self.publish()
        with mock.patch.object(U, "_hash_stream", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.updater().run(lambda m: True)
        self.assertEqual(self.staging_left(), [])

    def test_not_enough_disk_space_refused_before_staging(self):
        self.publish()
        with mock.patch.object(U, "_free_bytes", return_value=len(PACKAGE) + U.FREE_MARGIN_BYTES - 1):
            self.assert_refused()

    def test_unusable_staging_parent_is_a_package_error(self):
        """m4: after confirmation, a missing staging parent or a failing mkdtemp is a PackageError (not raw OSError)."""
        self.publish()
        missing = self.tmp / "missing"
        confirm, calls = self.asker(True)
        with self.assertRaisesRegex(PackageError, "not usable"):
            U.Updater("1.0.0", LocalFileSource(self.src), self.trusted, missing).run(confirm)
        self.assertEqual(len(calls), 1)
        self.assertFalse(missing.exists())
        with mock.patch.object(U.tempfile, "mkdtemp", side_effect=PermissionError(13, "Access is denied")):
            self.assert_refused()

    # -- after staging ----------------------------------------------------------------------------------------
    def test_staged_file_changed_later_fails_verify(self):
        self.publish()
        with self.updater().run(lambda m: True).staged as staged:
            self.assertTrue(staged.verify())
            data = bytearray(staged.path.read_bytes())
            data[0] ^= 0xFF
            staged.path.write_bytes(bytes(data))
            self.assertFalse(staged.verify())
            staged.path.write_bytes(PACKAGE + b"x")
            self.assertFalse(staged.verify())
            staged.path.unlink()
            self.assertFalse(staged.verify())
        self.assertEqual(self.staging_left(), [])

    def test_sweep_removes_only_marked_staging_folders(self):
        self.publish()
        crashed = self.updater().run(lambda m: True).staged.folder          # never cleaned up: a crashed run
        unmarked = self.parent / (U.STAGING_PREFIX + "unmarked")
        unmarked.mkdir()
        (unmarked / "keep.txt").write_text("not ours")
        other = self.parent / "other-folder"
        other.mkdir()
        (other / U.MARKER).write_text("")
        loose = self.parent / (U.STAGING_PREFIX + "file")
        loose.write_text("a file, not a folder")
        self.assertEqual(self.updater().sweep_stale(), 1)
        self.assertFalse(crashed.exists())
        self.assertEqual(self.staging_left(), sorted([unmarked.name, other.name, loose.name]))

    def test_cleanup_spares_an_unmarked_staging_folder(self):
        """m1: a prefixed folder in the right place whose marker is gone, or is not a regular file, is not removed."""
        self.publish()
        staged = self.staged_package()
        (staged.folder / U.MARKER).unlink()
        with self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(staged.cleanup())
        self.assertEqual(staged.path.read_bytes(), PACKAGE)
        (staged.folder / U.MARKER).mkdir()                                 # a folder named like the marker
        with self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(staged.cleanup())
        self.assertEqual(self.updater().sweep_stale(), 0)
        self.assertEqual(staged.path.read_bytes(), PACKAGE)

    def test_removal_needs_the_prefix_and_the_staging_parent(self):
        keep = self.parent / "precious"                                    # not prefixed
        elsewhere = self.outside / (U.STAGING_PREFIX + "elsewhere")       # prefixed and marked, wrong parent
        for folder in (keep, elsewhere):
            folder.mkdir()
            (folder / U.MARKER).write_text("")
            (folder / "data.txt").write_text("x")
            with self.assertLogs("msbot.update", "ERROR"):
                self.assertFalse(U._remove_staging(folder, self.parent))
            self.assertTrue((folder / "data.txt").is_file())

    def test_empty_unmarked_staging_folder_is_removed(self):
        """The rmdir fallback: what a failed marker write leaves behind holds nothing."""
        empty = self.parent / (U.STAGING_PREFIX + "empty")
        empty.mkdir()
        self.assertTrue(U._remove_staging(empty, self.parent))
        self.assertEqual(self.staging_left(), [])

    def test_a_partly_removed_staging_folder_keeps_its_marker(self):
        """A file held open elsewhere stops the removal half-way; the marker is put back, so cleanup() (or the next
        sweep) can finish once the file is free."""
        self.publish()
        staged = self.staged_package()
        with open(staged.path, "rb"), self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(staged.cleanup())
            self.assertTrue(U._marked(staged.folder))
        self.assertTrue(staged.cleanup())
        self.assertEqual(self.staging_left(), [])

    def test_marker_write_failure_leaves_no_folder(self):
        self.publish()
        with mock.patch.object(U, "_write_marker", side_effect=PermissionError(13, "Access is denied")):
            self.assert_refused()

    def test_the_marker_is_created_exclusively(self):
        """Review m7: an existing name under MARKER (or a link planted there) is refused, never written through."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / U.MARKER).write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            U._write_marker(folder)
        self.assertEqual((folder / U.MARKER).read_bytes(), b"other")

    # -- m3: links are never followed -------------------------------------------------------------------------
    def make_target(self, name):
        target = self.outside / name
        target.mkdir()
        (target / U.MARKER).write_text("")
        (target / "keep.txt").write_text("not ours")
        return target

    def assert_intact(self, folder, names):
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(names))

    def test_sweep_and_cleanup_never_follow_a_junction(self):
        target = self.make_target("target")
        make_junction(target, self.parent / (U.STAGING_PREFIX + "junction"))
        self.publish()
        staged = self.staged_package()
        moved = self.outside / "moved"
        os.rename(staged.folder, moved)
        make_junction(moved, staged.folder)                                # the staging folder is now a junction
        with self.assertLogs("msbot.update", "ERROR"):
            self.assertFalse(staged.cleanup())
        self.assertEqual(self.updater().sweep_stale(), 0)
        self.assert_intact(target, [U.MARKER, "keep.txt"])
        self.assert_intact(moved, [U.MARKER, NAME])
        self.assertEqual(len(self.staging_left()), 2)                     # both junctions left alone

    def test_a_junction_inside_a_staging_folder_is_not_followed(self):
        target = self.make_target("target")
        self.publish()
        crashed = self.staged_package().folder
        make_junction(target, crashed / "inner")
        self.assertEqual(self.updater().sweep_stale(), 1)
        self.assertFalse(os.path.lexists(crashed))
        self.assert_intact(target, [U.MARKER, "keep.txt"])

    def test_a_junction_as_the_staging_parent(self):
        """The updater resolves its staging parent once; removal through a parent that is a link is refused."""
        link = self.tmp / "parent-link"
        make_junction(self.parent, link)
        self.publish()
        u = U.Updater("1.0.0", LocalFileSource(self.src), self.trusted, link)
        self.assertEqual(u.staging_parent, self.parent)
        staged = u.run(lambda m: True).staged
        self.assertEqual(staged.folder.parent, self.parent)
        with self.assertLogs("msbot.update", "ERROR"):
            self.assertFalse(U._remove_staging(link / staged.folder.name, link))
        self.assertTrue(staged.verify())
        self.assertTrue(staged.cleanup())
        self.assertEqual(self.staging_left(), [])

    def test_symlinks_are_never_followed(self):
        target = self.make_target("target")
        make_symlink(target, self.parent / (U.STAGING_PREFIX + "symlink"), directory=True)
        marker_file = self.outside / "marker-file"
        marker_file.write_text("")
        linked_marker = self.parent / (U.STAGING_PREFIX + "linked-marker")
        linked_marker.mkdir()
        (linked_marker / "keep.txt").write_text("not ours")
        make_symlink(marker_file, linked_marker / U.MARKER, directory=False)
        self.publish()
        staged = self.staged_package()
        moved = self.outside / "moved"
        os.rename(staged.folder, moved)
        make_symlink(moved, staged.folder, directory=True)                # the staging folder is now a symlink
        with self.assertLogs("msbot.update", "ERROR"):
            self.assertFalse(staged.cleanup())
        self.assertEqual(self.updater().sweep_stale(), 0)
        with self.assertLogs("msbot.update", "WARNING"):                   # a linked marker is no marker
            self.assertFalse(U._remove_staging(linked_marker, self.parent))
        self.assert_intact(target, [U.MARKER, "keep.txt"])
        self.assert_intact(moved, [U.MARKER, NAME])
        self.assert_intact(linked_marker, [U.MARKER, "keep.txt"])
        self.assertTrue(marker_file.is_file())

    def test_local_source_refuses_unsafe_names(self):
        (self.parent / "secret.bin").write_bytes(b"x")
        source = LocalFileSource(self.src)
        for name in ("../staging/secret.bin", "..\\staging\\secret.bin", str(self.parent / "secret.bin"), "C:x"):
            with self.assertRaises(PackageError, msg=name):
                source.open_package(name)


class ProductionVerifiers(unittest.TestCase):
    """R4 section 6 item 10: the production Updater uses the built-in keys only (verifiers=None), and an Updater's
    verifiers cannot be replaced after construction."""
    ROOT = Path(update_pkg.__file__).resolve().parent.parent.parent       # the checkout
    SCANNED = ("msbot", "tools", "release_build")                          # every non-test code folder

    def non_test_modules(self):
        files = sorted(self.ROOT.glob("*.py"))
        for folder in self.SCANNED:
            files += sorted((self.ROOT / folder).rglob("*.py"))
        return [f for f in files if "tests" not in f.relative_to(self.ROOT).parts]

    def test_no_non_test_module_passes_verifiers(self):
        files = self.non_test_modules()
        self.assertIn(Path(U.__file__).resolve(), [f.resolve() for f in files])
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                where = f"{path.relative_to(self.ROOT)}:{node.lineno}"
                self.assertNotIn("verifiers", [k.arg for k in node.keywords], f"{where} passes verifiers=")
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if name == "Updater":
                    self.assertLessEqual(len(node.args), 2, f"{where} passes verifiers positionally")
                    self.assertFalse(any(isinstance(a, ast.Starred) for a in node.args), f"{where} uses *args")
                    self.assertNotIn(None, [k.arg for k in node.keywords], f"{where} uses **kwargs")

    def test_verifiers_are_read_only(self):
        from tests.update_helpers import RELEASE_PUBLIC_KEY
        owner = [bytes.fromhex(RELEASE_PUBLIC_KEY)]                    # the built-in key only (0.1.2)
        u = U.Updater("1.0.0", LocalFileSource("."), staging_parent=tempfile.gettempdir())
        self.assertEqual([v.public_key for v in u.verifiers], owner)
        self.assertIsInstance(u.verifiers, tuple)
        with self.assertRaises(AttributeError):
            u.verifiers = (object(),)
        with self.assertRaises(AttributeError):
            del u.verifiers
        self.assertEqual([v.public_key for v in u.verifiers], owner)


class NoNetworkCode(unittest.TestCase):
    """R4 had a local file source only. M9 (2026-12-07) adds ONE network module, msbot/update/github.py: the installed
    build's GitHub Releases source (https to GitHub's hosts only, TLS verified, bounded; trust stays with the core's
    signature check, tests.test_update_github). It alone may import the standard library's urllib, http and ssl, and no
    other module of msbot.update imports it, so the core, the start hook and the launcher (which imports
    msbot.update.startup) carry no network code."""
    NETWORK = {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "ftplib", "smtplib", "asyncio",
               "aiohttp", "websocket", "websockets", "xmlrpc", "selectors"}
    NETWORK_MODULE = "github.py"                     # the GitHub Releases source (docstring above)
    NETWORK_ALLOWED = {"urllib", "http", "ssl"}      # its standard-library HTTPS: nothing else, not even socket

    def imports(self, path):
        """[(module name, level, imported names)] of every import in a file."""
        out = []
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                out += [(a.name, 0, ()) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                out.append((node.module or "", node.level, tuple(a.name for a in node.names)))
        return out

    def test_no_network_imports(self):
        folder = Path(update_pkg.__file__).parent
        files = sorted(folder.glob("*.py"))
        self.assertGreaterEqual(len(files), 6)
        self.assertIn(self.NETWORK_MODULE, [p.name for p in files])
        for path in files:
            allowed = self.NETWORK_ALLOWED if path.name == self.NETWORK_MODULE else set()
            for name, level, _names in self.imports(path):
                if level:
                    continue
                top = name.split(".")[0]
                if top not in allowed:
                    self.assertNotIn(top, self.NETWORK, f"{path.name} imports {name}")

    def test_no_other_update_module_imports_the_network_source(self):
        folder = Path(update_pkg.__file__).parent
        for path in sorted(folder.glob("*.py")):
            if path.name == self.NETWORK_MODULE:
                continue
            for name, level, names in self.imports(path):
                full = ("." * level) + name
                self.assertNotIn("github", full.split("."), f"{path.name} imports {full}")
                if level == 1 and not name:
                    self.assertNotIn("github", names, f"{path.name} imports .github")
        self.assertNotIn("github", update_pkg.__all__)


if __name__ == "__main__":
    unittest.main()
