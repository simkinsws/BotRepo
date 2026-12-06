"""Apply a staged update (msbot.update.apply; R4 design A1, A2, A4, A7 and section 6 item 9) - OFFLINE: temporary
install and data roots, ephemeral CNG test keys (tests.update_helpers), a local file source. Nothing is started and
the real %LOCALAPPDATA% is never used."""
import hashlib
import os
import stat
import sys
import tempfile
import time
import unittest
import warnings
import zipfile
from io import BytesIO
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.update import apply as A
from msbot.update import updater as U
from msbot.update.errors import ApplyError, PackageError
from msbot.update.manifest import Manifest, encode_manifest
from msbot.update.signature import CngEcdsaP256Verifier
from msbot.update.source import MANIFEST_NAME, LocalFileSource
from tests.update_helpers import make_junction

NAME = "MSFarmBot-1.0.1.zip"
BIG = bytes(range(256)) * 10_000                       # ~2.5 MB: several extraction chunks
GOOD = [(L.APP_EXE, b"MZ new"), (L.BUNDLE_DIR + "/", b""), (L.BUNDLE_DIR + "/base_library.zip", BIG),
        (L.BUNDLE_DIR + "/sub/data.txt", b"PAYLOAD-0123456789")]


def zip_bytes(entries, method=zipfile.ZIP_DEFLATED):
    """A ZIP archive of `entries`: (name, data) or (name, data, external_attr, flag_bits, compress_type). Names are
    written exactly as given (also backslashes and absolute paths), as a malformed package would carry them."""
    buf = BytesIO()
    flags = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")                  # duplicate names are written on purpose
        with zipfile.ZipFile(buf, "w") as z:
            for e in entries:
                name, data = e[0], e[1]
                info = zipfile.ZipInfo("placeholder", date_time=(2026, 12, 6, 0, 0, 0))
                info.orig_filename = info.filename = name
                info.compress_type = e[4] if len(e) > 4 else method
                info.external_attr = e[2] if len(e) > 2 else ((0o40755 << 16) | 0x10 if name.endswith("/")
                                                                else 0o100644 << 16)
                if len(e) > 3 and e[3]:
                    flags[name.encode("utf-8")] = e[3]
                z.writestr(info, data)
    raw = bytearray(buf.getvalue())
    at = raw.find(b"PK\x01\x02")                         # writestr resets flag_bits: set them in the central directory
    while flags and at >= 0:
        n = int.from_bytes(raw[at + 28:at + 30], "little")
        bits = flags.get(bytes(raw[at + 46:at + 46 + n]), 0)
        raw[at + 8:at + 10] = (int.from_bytes(raw[at + 8:at + 10], "little") | bits).to_bytes(2, "little")
        at = raw.find(b"PK\x01\x02", at + 46 + n)
    return bytes(raw)


@unittest.skipUnless(sys.platform == "win32", "Windows CNG and CreateFile")
class ApplyCase(unittest.TestCase):
    """Base (no tests): an install root at 1.0.0, a separate data root, an update source and a staging parent."""

    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer = CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.root = self.t / "Programs" / "MS Farm Bot"
        self.data = self.t / "MS Farm Bot"
        self.src, self.parent, self.outside = self.t / "source", self.t / "staging", self.t / "outside"
        for d in (self.root / L.VERSIONS_DIR, self.data, self.src, self.parent, self.outside):
            d.mkdir(parents=True)
        (self.data / "config.json").write_text('{"user": 1}')
        (self.outside / "keep.txt").write_text("keep")
        self.version("1.0.0")
        L.write_state(self.root, L.InstallState("1.0.0"))

    def version(self, v, exe=b"MZ old"):
        d = self.root / L.VERSIONS_DIR / v
        (d / L.BUNDLE_DIR).mkdir(parents=True, exist_ok=True)
        if exe is not None:
            (d / L.APP_EXE).write_bytes(exe)
        return d

    def stage(self, data=None, version="1.0.1", min_version="1.0.0", current="1.0.0"):
        """A StagedPackage made the only way there is: a signed manifest, Updater.run() and the user's True."""
        data = zip_bytes(GOOD) if data is None else data
        m = Manifest(version=version, min_version=min_version, package=NAME, size=len(data),
                     sha256=hashlib.sha256(data).hexdigest(), notes="notes")
        (self.src / MANIFEST_NAME).write_bytes(encode_manifest(m, self.signer.sign))
        (self.src / NAME).write_bytes(data)
        result = U.Updater(current, LocalFileSource(self.src), self.trusted, self.parent).run(lambda _m: True)
        self.assertEqual(result.status, U.STAGED)
        return result.staged

    def quiet(self, **kw):
        return A.Quiesced(**{"loop_stopped": True, "keys_released": True, "guard_ended": True, **kw})

    def apply(self, staged, **kw):
        return A.apply_update(staged, self.root, self.data, quiesced=kw.pop("quiesced", None) or self.quiet(), **kw)

    def versions(self):
        return sorted(p.name for p in (self.root / L.VERSIONS_DIR).iterdir())

    def staging_left(self):
        return sorted(p.name for p in self.parent.iterdir())

    def assert_unchanged(self, state=("1.0.0", None, None), versions=("1.0.0",)):
        s = L.read_state(self.root)
        self.assertEqual((s.current, s.previous, s.pending), state)
        self.assertEqual(self.versions(), list(versions))
        self.assertEqual((self.data / "config.json").read_text(), '{"user": 1}')
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.endswith(".tmp")], [])


class TestApply(ApplyCase):
    def test_the_package_becomes_the_pending_current_version(self):
        staged = self.stage()
        new = self.apply(staged)
        self.assertEqual((new.current, new.previous, new.pending), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(L.read_state(self.root), new)
        d = self.root / L.VERSIONS_DIR / "1.0.1"
        self.assertEqual((d / L.APP_EXE).read_bytes(), b"MZ new")
        self.assertEqual((d / L.BUNDLE_DIR / "base_library.zip").read_bytes(), BIG)
        self.assertEqual((d / L.BUNDLE_DIR / "sub" / "data.txt").read_bytes(), GOOD[-1][1])
        self.assertTrue(L.startable(self.root, "1.0.1") and L.startable(self.root, "1.0.0"))
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).read_bytes(), b"MZ old")
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])               # no .partial left
        self.assertEqual(self.staging_left(), [])                          # the staging folder is gone (A7)
        self.assert_unchanged(("1.0.1", "1.0.0", "1.0.1"), ("1.0.0", "1.0.1"))

    def test_a_stored_package_extracts_too(self):
        self.apply(self.stage(zip_bytes(GOOD, zipfile.ZIP_STORED)))
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.1" / L.BUNDLE_DIR / "base_library.zip").read_bytes(), BIG)

    # -- A2: never while a session runs ------------------------------------------------------------------------
    def test_apply_refuses_without_a_quiescence_statement(self):
        staged = self.stage()
        with self.assertRaises(TypeError):
            A.apply_update(staged, self.root, self.data)                   # the statement is a required argument

        class Duck:
            loop_stopped = keys_released = guard_ended = True
            at = time.monotonic()

        bad = [None, True, Duck(), (True, True, True), self.quiet(loop_stopped=False), self.quiet(keys_released=None),
               self.quiet(guard_ended=1), self.quiet(loop_stopped="yes"), self.quiet(at=time.monotonic() - 3600),
               self.quiet(at=time.monotonic() + 3600), self.quiet(at="now")]
        for proof in bad:
            with self.assertRaises(ApplyError, msg=repr(proof)):
                A.apply_update(staged, self.root, self.data, quiesced=proof)
        self.assertTrue(staged.path.is_file())                             # refused before anything: not consumed
        self.assert_unchanged()
        self.apply(staged)                                                 # a real statement
        self.assertEqual(L.read_state(self.root).current, "1.0.1")

    def test_the_quiescence_statement_expires(self):
        staged = self.stage()
        proof = self.quiet(at=time.monotonic() - 0.5)
        with mock.patch.object(A, "QUIESCE_MAX_AGE_S", 0.25):
            with self.assertRaisesRegex(ApplyError, "stale"):
                A.apply_update(staged, self.root, self.data, quiesced=proof)
        self.assert_unchanged()
        self.assertTrue(staged.path.is_file())

    # -- A1: only a staged, verified package ------------------------------------------------------------------
    def test_only_a_staged_package_with_a_verified_manifest(self):
        staged = self.stage()
        hand = Manifest(**{k: getattr(staged.manifest, k) for k in ("version", "min_version", "package", "size",
                                                                     "sha256", "notes")})
        for bad in (None, str(staged.path), staged.path, staged.manifest):
            with self.assertRaises(ApplyError, msg=repr(bad)):
                self.apply(bad)
        staged.manifest = hand                                             # the same fields, never signature-checked
        with self.assertRaisesRegex(ApplyError, "verified"):
            self.apply(staged)
        self.assert_unchanged()

    def test_a_staged_file_changed_after_staging_is_refused(self):
        staged = self.stage()
        raw = bytearray(staged.path.read_bytes())
        raw[-30] ^= 1                                                      # same size, one bit
        staged.path.write_bytes(bytes(raw))
        with self.assertRaisesRegex(PackageError, "signed manifest"):
            self.apply(staged)
        self.assert_unchanged()
        self.assertEqual(self.staging_left(), [])

    # -- section 6 item 9: one handle, write sharing denied ----------------------------------------------------
    def test_the_open_package_cannot_be_written_deleted_or_replaced(self):
        staged = self.stage()
        other = self.t / "other.bin"
        other.write_bytes(b"swap")
        with A.open_exclusive_read(staged.path) as f:
            self.assertEqual(f.read(2), b"PK")
            with self.assertRaises(PermissionError):
                open(staged.path, "r+b")
            with self.assertRaises(PermissionError):
                open(staged.path, "ab")
            with self.assertRaises(PermissionError):
                os.remove(staged.path)
            with self.assertRaises(PermissionError):
                os.replace(other, staged.path)
            with open(staged.path, "rb") as reader:                        # reading stays allowed
                self.assertEqual(reader.read(2), b"PK")
        os.replace(other, staged.path)                                     # closed: free again
        staged.cleanup()

    def test_a_package_open_for_writing_elsewhere_is_refused(self):
        staged = self.stage()
        with open(staged.path, "r+b"), self.assertLogs("msbot.update", "WARNING"):
            with self.assertRaisesRegex(PackageError, "opened"):
                self.apply(staged)                                         # its staging cannot be removed yet
        self.assert_unchanged()
        self.assertTrue(staged.cleanup())

    def test_hash_and_extraction_use_the_same_single_handle(self):
        staged = self.stage()
        seen = {"opened": 0, "checked": [], "zipped": []}
        real_open, real_check, real_zip = A.open_exclusive_read, A._check_handle, zipfile.ZipFile

        def opener(path):
            seen["opened"] += 1
            return real_open(path)

        def check(f, manifest):
            seen["checked"].append(f)
            return real_check(f, manifest)

        class Zip(real_zip):
            def __init__(self, file, *a, **kw):
                seen["zipped"].append(file)
                super().__init__(file, *a, **kw)

        with mock.patch.object(A, "open_exclusive_read", opener), mock.patch.object(A, "_check_handle", check), \
                mock.patch.object(A.zipfile, "ZipFile", Zip), \
                mock.patch.object(U.StagedPackage, "verify", side_effect=AssertionError("reopened by path")):
            self.apply(staged)
        self.assertEqual(seen["opened"], 1)
        self.assertEqual(len(seen["checked"]), 1)
        self.assertEqual(len(seen["zipped"]), 1)
        self.assertIs(seen["checked"][0], seen["zipped"][0])

    # -- the install state -------------------------------------------------------------------------------------
    def test_an_unproven_current_version_refuses(self):
        staged = self.stage()
        self.version("0.9.0")
        L.write_state(self.root, L.InstallState("1.0.0", "0.9.0", "1.0.0"))
        with self.assertRaisesRegex(ApplyError, "pending"):
            self.apply(staged)
        self.assert_unchanged(("1.0.0", "0.9.0", "1.0.0"), ("0.9.0", "1.0.0"))
        self.assertEqual(self.staging_left(), [])

    def test_no_downgrade_and_min_version_against_the_installed_state(self):
        staged = self.stage()
        self.version("1.0.1")
        L.write_state(self.root, L.InstallState("1.0.1"))
        with self.assertRaisesRegex(ApplyError, "not newer"):
            self.apply(staged)
        staged = self.stage(version="1.0.2", min_version="1.0.0")
        self.version("0.9.0")
        L.write_state(self.root, L.InstallState("0.9.0"))
        with self.assertRaisesRegex(ApplyError, "min_version"):
            self.apply(staged)
        self.assertEqual(self.versions(), ["0.9.0", "1.0.0", "1.0.1"])

    def test_an_incomplete_current_version_refuses(self):
        staged = self.stage()
        (self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).unlink()
        with self.assertRaisesRegex(ApplyError, "incomplete"):
            self.apply(staged)
        self.assertEqual(self.versions(), ["1.0.0"])

    def test_a_missing_state_or_overlapping_data_root_refuses(self):
        staged = self.stage()
        with self.assertRaisesRegex(ApplyError, "overlap"):
            A.apply_update(staged, self.root, self.root / "data", quiesced=self.quiet())
        self.assert_unchanged()
        staged = self.stage()
        with self.assertRaisesRegex(ApplyError, "data root"):
            A.apply_update(staged, self.root, None, quiesced=self.quiet())
        self.assert_unchanged()
        staged = self.stage()
        (self.root / L.STATE_FILE).unlink()
        with self.assertRaises(ApplyError):
            self.apply(staged)
        self.assertEqual(self.versions(), ["1.0.0"])

    def test_leftovers_of_a_crashed_apply_are_replaced(self):
        junk = self.root / L.VERSIONS_DIR / "1.0.1.partial" / "half"
        junk.mkdir(parents=True)
        self.version("1.0.1", exe=b"stale")                                # unreferenced: current.json never named it
        self.apply(self.stage())
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])
        self.assertEqual((self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).read_bytes(), b"MZ new")

    def test_a_leftover_partial_junction_is_refused_and_not_followed(self):
        make_junction(self.outside, self.root / L.VERSIONS_DIR / "1.0.1.partial")
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            self.apply(self.stage())
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")
        self.assertEqual(L.read_state(self.root).current, "1.0.0")

    def test_a_junction_as_the_versions_folder_is_refused(self):
        real = self.t / "real_versions"
        (self.root / L.VERSIONS_DIR).rename(real)
        make_junction(real, self.root / L.VERSIONS_DIR)
        with self.assertRaises(ApplyError):
            self.apply(self.stage())
        self.assertEqual(sorted(p.name for p in real.iterdir()), ["1.0.0"])

    # -- failures during and after the extraction leave nothing -----------------------------------------------
    def test_an_interrupt_during_extraction_leaves_nothing(self):
        staged = self.stage()
        real = A._copy_entry
        calls = []

        def interrupted(*a):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(*a)

        with mock.patch.object(A, "_copy_entry", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.apply(staged)
        self.assert_unchanged()
        self.assertEqual(self.staging_left(), [])

    def test_a_failed_state_write_removes_the_new_folder(self):
        with mock.patch.object(L, "write_state", side_effect=OSError(28, "disk full")):
            with self.assertRaisesRegex(ApplyError, "disk full"):
                self.apply(self.stage())
        self.assert_unchanged()
        self.assertEqual(self.staging_left(), [])

    def test_a_state_changed_meanwhile_refuses(self):
        staged = self.stage()
        real = A._extract

        def meanwhile(*a):
            real(*a)
            self.version("0.9.0")
            L.write_state(self.root, L.InstallState("1.0.0", "0.9.0"))

        with mock.patch.object(A, "_extract", meanwhile):
            with self.assertRaisesRegex(ApplyError, "changed"):
                self.apply(staged)
        self.assert_unchanged(("1.0.0", "0.9.0", None), ("0.9.0", "1.0.0"))

    def test_not_enough_free_space_refuses_before_extraction(self):
        staged = self.stage()
        with mock.patch.object(A, "_free_bytes", return_value=len(BIG) + U.FREE_MARGIN_BYTES - 1):
            with self.assertRaisesRegex(PackageError, "free disk space"):
                self.apply(staged)
        self.assert_unchanged()


class TestPackageContent(ApplyCase):
    def assert_refused(self, entries, pattern="", exc=PackageError, **kw):
        staged = self.stage(zip_bytes(entries, **kw))
        with self.assertRaisesRegex(exc, pattern, msg=repr([e[0] for e in entries])):
            self.apply(staged)
        self.assert_unchanged()
        self.assertEqual(self.staging_left(), [])

    def test_unsafe_names_are_refused(self):
        for name in ("/abs.txt", "\\abs.txt", "a\\b.txt", "C:/x.txt", "C:x.txt", "../evil.txt",
                     "_internal/../../evil.txt", "a/./b", "a//b", "./a", "file.txt:stream", "CON", "con.txt",
                     "sub/NUL.dll", "Com1.log", "COM¹", "lpt³.txt", "conin$", "trail.", "trail ", "dir./x",
                     "bad<name", "bad?name",
                     "ctl\x01", "", "x" * 256):
            with self.subTest(name=name):
                self.assert_refused([(L.APP_EXE, b"MZ"), (name, b"x")], "unsafe")

    def test_links_special_files_and_reparse_points_are_refused(self):
        cases = [("link", b"target", (stat.S_IFLNK | 0o777) << 16),
                 ("fifo", b"", (stat.S_IFIFO | 0o644) << 16),
                 ("device", b"", (stat.S_IFCHR | 0o644) << 16),
                 ("reparse", b"x", 0x400 | 0x20),
                 ("dirmode", b"x", (stat.S_IFDIR | 0o755) << 16)]
        for name, data, attr in cases:
            with self.subTest(name=name):
                self.assert_refused([(L.APP_EXE, b"MZ"), (name, data, attr)])

    def test_encrypted_and_unsupported_methods_are_refused(self):
        self.assert_refused([(L.APP_EXE, b"MZ"), ("enc.bin", b"x", 0o100644 << 16, 0x1)], "encrypted")
        self.assert_refused([(L.APP_EXE, b"MZ"), ("bz.bin", b"x" * 100, 0o100644 << 16, 0, zipfile.ZIP_BZIP2)],
                            "compression")

    def test_duplicates_and_a_file_that_is_also_a_folder_are_refused(self):
        self.assert_refused([(L.APP_EXE, b"MZ"), ("a.txt", b"1"), ("a.txt", b"2")], "duplicate")
        self.assert_refused([(L.APP_EXE, b"MZ"), ("a.txt", b"1"), ("A.TXT", b"2")], "duplicate")
        self.assert_refused([(L.APP_EXE, b"MZ"), (L.APP_EXE.lower(), b"MZ2")], "duplicate")
        self.assert_refused([(L.APP_EXE, b"MZ"), ("x", b"1"), ("x/y", b"2")], "same name")
        self.assert_refused([(L.APP_EXE, b"MZ"), ("d/", b"data")], "folder with data")

    def test_the_application_exe_must_be_at_the_root(self):
        self.assert_refused([("_internal/x.bin", b"x")], "no MSFarmBot.exe")
        self.assert_refused([("sub/" + L.APP_EXE, b"MZ")], "no MSFarmBot.exe")
        self.assert_refused([(L.APP_EXE + "/", b"")], "no MSFarmBot.exe")

    def test_bounds_on_entries_and_extracted_size(self):
        with mock.patch.object(A, "MAX_ENTRIES", 3):
            self.assert_refused(GOOD, "entries")
        with mock.patch.object(A, "MAX_EXTRACT_BYTES", len(BIG)):
            self.assert_refused(GOOD, "more than")

    def test_a_signed_package_that_is_not_a_zip_or_is_corrupt_is_refused(self):
        self.assert_refused_raw(b"not a zip archive at all", "ZIP")
        raw = bytearray(zip_bytes(GOOD, zipfile.ZIP_STORED))
        at = bytes(raw).find(b"PAYLOAD-")                                  # inside the stored data of data.txt
        raw[at] ^= 0xFF
        self.assert_refused_raw(bytes(raw), "ZIP")

    def assert_refused_raw(self, data, pattern):
        staged = self.stage(data)
        with self.assertRaisesRegex(PackageError, pattern):
            self.apply(staged)
        self.assert_unchanged()
        self.assertEqual(self.staging_left(), [])

    def test_entry_name_rules_directly(self):
        self.assertEqual(A.entry_parts("_internal/a b/c.d"), (("_internal", "a b", "c.d"), False))
        self.assertEqual(A.entry_parts("_internal/"), (("_internal",), True))
        for bad in (None, 1, "", "/", "a//", "a/../b", "C:/a"):
            with self.assertRaises(PackageError, msg=repr(bad)):
                A.entry_parts(bad)


if __name__ == "__main__":
    unittest.main()
