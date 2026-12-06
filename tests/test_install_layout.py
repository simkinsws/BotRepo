"""The install layout contract (msbot.install_layout, R3, 2026-12-06) - OFFLINE: temporary folders and a simulated
frozen build only. Nothing is installed, started or written outside the temporary folders.

Pinned here because R4's apply / rollback (M9) builds on it: the names, the per-user install root, side-by-side
version folders, the active-version record (format, exact keys, atomic replacement), and the rule that the user's
data root never overlaps the install root."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot import release


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.root = self.t / "Programs" / release.APP_DIR_NAME
        self.root.mkdir(parents=True)

    def version(self, v, exe=True):
        d = self.root / L.VERSIONS_DIR / v
        (d / L.BUNDLE_DIR).mkdir(parents=True, exist_ok=True)
        if exe:
            (d / L.APP_EXE).write_bytes(b"MZ")
        return d


class TestContractNames(unittest.TestCase):
    def test_the_names_are_the_contract(self):
        self.assertEqual((L.PROGRAMS, L.LAUNCHER_EXE, L.APP_EXE, L.BUNDLE_DIR, L.VERSIONS_DIR, L.PARTIAL_SUFFIX,
                          L.STATE_FILE, L.STATE_FORMAT, L.STATE_KEYS),
                         ("Programs", "MSFarmBot.exe", "MSFarmBot.exe", "_internal", "versions", ".partial",
                          "current.json", "msbot-install/1", ("format", "current", "previous", "pending")))

    def test_the_install_root_is_per_user_and_apart_from_the_users_data(self):
        local = r"C:\Users\someone\AppData\Local"
        env = {"LOCALAPPDATA": local}
        root = L.install_root(env)
        self.assertEqual(root, Path(local) / "Programs" / release.APP_DIR_NAME)
        data = release.data_root(env, frozen=True)                         # the release configuration's data root
        self.assertEqual(data, Path(local) / release.APP_DIR_NAME)
        self.assertTrue(L.separate(root, data))
        self.assertTrue(L.separate(root, release.user_folder(env)))
        for bad in ("", "relative"):                                       # the same fallback rule as the data folder
            self.assertEqual(L.install_root({"LOCALAPPDATA": bad}),
                             Path.home() / "AppData" / "Local" / "Programs" / release.APP_DIR_NAME)

    def test_overlapping_roots_are_refused_both_ways(self):
        a = Path(r"C:\X\Programs\MS Farm Bot")
        for data in (a, a / "data_maps", Path(r"c:\x\programs\ms farm bot\versions"), a.parent, Path("C:/X/Programs/")):
            with self.assertRaises(L.LayoutError, msg=str(data)):
                L.separate(a, data)
        self.assertTrue(L.separate(a, Path(r"C:\X\Programs\MS Farm Bot 2")))     # a prefix of the name is not nesting


class TestVersionFolders(_Tmp):
    def test_version_folders_sit_side_by_side(self):
        self.assertEqual(L.version_dir(self.root, "1.0.0"), self.root / "versions" / "1.0.0")
        self.assertEqual(L.partial_dir(self.root, "1.0.1"), self.root / "versions" / "1.0.1.partial")
        self.assertEqual(L.app_exe(self.root, "1.0.0"), self.root / "versions" / "1.0.0" / "MSFarmBot.exe")

    def test_no_path_can_be_built_from_a_version(self):
        for bad in ("1.0", "01.0.0", "1.0.0.partial", "../1.0.0", "1.0.0/..", "1.0.0\\x", "C:1.0.0", " 1.0.0", "",
                    None, 1, "1.0.0 "):
            for f in (L.version_dir, L.partial_dir, L.app_exe):
                with self.assertRaises(L.LayoutError, msg=repr(bad)):
                    f(self.root, bad)

    def test_only_complete_version_folders_count(self):
        self.version("1.0.0"); self.version("1.0.10"); self.version("1.0.2")
        self.version("1.1.0", exe=False)                                   # incomplete: no application EXE
        (self.root / "versions" / "1.2.0.partial").mkdir()                 # an extraction in progress
        (self.root / "versions" / "notes").mkdir()
        (self.root / "versions" / "2.0.0").write_bytes(b"a file")
        self.assertEqual(L.installed_versions(self.root), ("1.0.0", "1.0.2", "1.0.10"))     # numeric order
        self.assertTrue(L.startable(self.root, "1.0.0"))
        for v in ("1.1.0", "1.2.0", "2.0.0", "9.9.9", "bad"):
            self.assertFalse(L.startable(self.root, v), v)
        self.assertEqual(L.installed_versions(self.t / "nothing"), ())

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows only")
    def test_a_junction_is_never_a_version(self):
        import _winapi
        outside = self.t / "outside"; (outside).mkdir(); (outside / L.APP_EXE).write_bytes(b"MZ")
        (self.root / "versions").mkdir()
        _winapi.CreateJunction(str(outside), str(self.root / "versions" / "3.0.0"))
        self.assertFalse(L.startable(self.root, "3.0.0"))
        self.assertEqual(L.installed_versions(self.root), ())


class TestState(_Tmp):
    def test_round_trip_and_atomic_replacement(self):
        L.write_state(self.root, L.InstallState("1.0.0"))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0", None, None))
        doc = json.loads((self.root / "current.json").read_text(encoding="utf-8"))
        self.assertEqual(doc, {"format": "msbot-install/1", "current": "1.0.0", "previous": None, "pending": None})
        L.write_state(self.root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["current.json"])     # no temporary file left

    def test_a_failed_replacement_keeps_the_old_record_and_leaves_no_temporary_file(self):
        L.write_state(self.root, L.InstallState("1.0.0"))
        with mock.patch.object(L.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                L.write_state(self.root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["current.json"])

    def test_invalid_states_are_refused(self):
        for args in (("1.0",), ("1.0.0", "1.0.0"), ("1.0.0", None, "1.0.1"), ("1.0.0", "0.9", None), (None,)):
            with self.assertRaises(L.LayoutError, msg=repr(args)):
                L.InstallState(*args)
        with self.assertRaises(L.LayoutError):
            L.write_state(self.root, {"current": "1.0.0"})
        self.assertFalse((self.root / "current.json").exists())

    def test_only_the_exact_format_is_read(self):
        good = {"format": "msbot-install/1", "current": "1.0.0", "previous": None, "pending": None}
        self.assertEqual(L.parse_state(json.dumps(good).encode()), L.InstallState("1.0.0"))
        bad = [json.dumps({**good, "format": "msbot-install/2"}), json.dumps({**good, "extra": 1}),
               json.dumps({k: v for k, v in good.items() if k != "pending"}), json.dumps({**good, "current": None}),
               json.dumps({**good, "current": 100}), json.dumps({**good, "previous": "1.0.0"}),
               json.dumps({**good, "pending": "2.0.0"}), json.dumps([good]),
               '{"format": "msbot-install/1", "current": "1.0.0", "current": "2.0.0", "previous": null, "pending": null}',
               '{"format": "msbot-install/1", "current": "1.0.0", "previous": NaN, "pending": null}', "not json", ""]
        for text in bad:
            with self.assertRaises(L.LayoutError, msg=text):
                L.parse_state(text.encode())
        for raw in (b"\xef\xbb\xbf" + json.dumps(good).encode(), b"\xff\xfe", b" " * (L.MAX_STATE_BYTES + 1)):
            with self.assertRaises(L.LayoutError):
                L.parse_state(raw)

    def test_a_missing_or_unreadable_record_fails_closed(self):
        with self.assertRaises(L.LayoutError):
            L.read_state(self.root)
        (self.root / "current.json").mkdir()
        with self.assertRaises(L.LayoutError):
            L.read_state(self.root)


class TestRunningInstall(_Tmp):
    def test_a_frozen_build_finds_its_install_root_from_its_own_exe(self):
        exe = self.version("1.2.3") / L.APP_EXE
        self.assertEqual(L.running_install(exe, frozen=True), (self.root, "1.2.3"))
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(exe)):
            self.assertEqual(L.running_install(), (self.root, "1.2.3"))

    def test_anything_else_is_not_an_installed_build(self):
        self.assertIsNone(L.running_install(self.version("1.2.3") / L.APP_EXE, frozen=False))   # from source
        self.assertIsNone(L.running_install(frozen=False))
        for exe in (self.root / L.LAUNCHER_EXE, self.root / "versions" / "1.2.3.partial" / L.APP_EXE,
                    self.root / "versions" / "1.2" / L.APP_EXE, self.root / "other" / "1.2.3" / L.APP_EXE,
                    self.root / "versions" / "1.2.3" / "python.exe"):
            self.assertIsNone(L.running_install(exe, frozen=True), str(exe))


if __name__ == "__main__":
    unittest.main()
