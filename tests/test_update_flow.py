"""The update flow (msbot.update.updater / source): check, user confirmation, download from a LOCAL file source into
staging, size and SHA-256 checks, downgrade refusal and cleanup on success and failure. Temporary folders only; the
keys are ephemeral CNG test keys (tests.update_helpers)."""
import ast
import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import msbot.update as update_pkg
from msbot.update import updater as U
from msbot.update.errors import ManifestError, PackageError, SignatureError
from msbot.update.manifest import Manifest, encode_manifest
from msbot.update.signature import CngEcdsaP256Verifier
from msbot.update.source import MANIFEST_NAME, LocalFileSource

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
        self.src, self.parent = Path(tmp.name, "source"), Path(tmp.name, "staging")
        self.src.mkdir()
        self.parent.mkdir()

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

    # -- check and confirm ------------------------------------------------------------------------------------
    def test_check_reports_an_available_update_without_downloading(self):
        m = self.publish()
        result = self.updater().check()
        self.assertEqual((result.status, result.manifest, result.staged), (U.AVAILABLE, m, None))
        self.assertEqual(self.staging_left(), [])

    def test_confirmed_update_is_staged_and_verified(self):
        m = self.publish()
        confirm, calls = self.asker(True)
        result = self.updater().run(confirm)
        self.assertEqual(result.status, U.STAGED)
        self.assertEqual(calls, [m])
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
        """A downgrade, or a replayed older manifest with a valid signature."""
        for offered in ("1.0.0", "1.0.1", "0.9.9"):
            m = self.publish(version=offered, min_version="0.0.1")
            confirm, calls = self.asker(True)
            result = self.updater(current="1.0.1").run(confirm)
            self.assertEqual((result.status, calls), (U.UP_TO_DATE, []), offered)
            with self.assertRaises(PackageError):
                self.updater(current="1.0.1").download(m)
        self.assertEqual(self.staging_left(), [])

    def test_installed_version_below_min_version_needs_the_installer(self):
        m = self.publish(version="2.0.0", min_version="1.5.0")
        confirm, calls = self.asker(True)
        result = self.updater(current="1.0.0").run(confirm)
        self.assertEqual((result.status, calls), (U.MANUAL_REQUIRED, []))
        with self.assertRaises(PackageError):
            self.updater(current="1.0.0").download(m)
        self.assertEqual(self.updater(current="1.5.0").check().status, U.AVAILABLE)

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

    def test_built_in_keys_refuse_every_update_before_m9(self):
        self.publish()
        u = U.Updater("1.0.0", LocalFileSource(self.src), staging_parent=self.parent)
        self.assertEqual(u.verifiers, ())
        with self.assertRaises(SignatureError):
            u.run(lambda m: True)
        self.assertEqual(self.staging_left(), [])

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

    def test_cleanup_refuses_a_folder_that_is_not_staging(self):
        keep = self.parent / "precious"
        keep.mkdir()
        (keep / "data.txt").write_text("x")
        staged = U.StagedPackage(keep / "data.txt", None, keep)
        with self.assertLogs("msbot.update", "ERROR"):
            self.assertFalse(staged.cleanup())
        self.assertTrue((keep / "data.txt").is_file())

    def test_local_source_refuses_unsafe_names(self):
        (self.parent / "secret.bin").write_bytes(b"x")
        source = LocalFileSource(self.src)
        for name in ("../staging/secret.bin", "..\\staging\\secret.bin", str(self.parent / "secret.bin"), "C:x"):
            with self.assertRaises(PackageError, msg=name):
                source.open_package(name)


class NoNetworkCode(unittest.TestCase):
    """R4 has a local file source only: no module of msbot.update imports networking."""
    NETWORK = {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "ftplib", "smtplib", "asyncio",
               "aiohttp", "websocket", "websockets", "xmlrpc", "selectors"}

    def test_no_network_imports(self):
        folder = Path(update_pkg.__file__).parent
        files = sorted(folder.glob("*.py"))
        self.assertGreaterEqual(len(files), 6)
        for path in files:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module]
                for name in names:
                    self.assertNotIn(name.split(".")[0], self.NETWORK, f"{path.name} imports {name}")


if __name__ == "__main__":
    unittest.main()
