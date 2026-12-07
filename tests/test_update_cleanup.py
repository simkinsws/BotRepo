"""Confined removal for apply and rollback (msbot.update.cleanup; R4 design A7) - OFFLINE: temporary folders only,
never the real install or data folder. Every refusal leaves the folder (and any link's target) intact."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from msbot import install_layout as L
from msbot.update import cleanup as C
from msbot.update.errors import ApplyError
from tests.update_helpers import make_junction, make_symlink, resolving_into


class Layout(unittest.TestCase):
    """An install root with current.json and complete version folders, and a separate data root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.root = self.t / "Programs" / "MS Farm Bot"
        self.data = self.t / "MS Farm Bot"
        self.outside = self.t / "outside"
        for d in (self.root / L.VERSIONS_DIR, self.data, self.outside):
            d.mkdir(parents=True)
        (self.data / "config.json").write_text("{}")
        (self.outside / "keep.txt").write_text("keep")

    def version(self, v, exe=True):
        d = self.root / L.VERSIONS_DIR / v
        (d / L.BUNDLE_DIR).mkdir(parents=True, exist_ok=True)
        (d / L.BUNDLE_DIR / "lib.bin").write_bytes(b"lib")
        if exe:
            (d / L.APP_EXE).write_bytes(b"MZ")
        return d

    def state(self, current, previous=None, pending=None):
        L.write_state(self.root, L.InstallState(current, previous, pending))

    def names(self):
        return sorted(p.name for p in (self.root / L.VERSIONS_DIR).iterdir())

    def assert_outside_intact(self):
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")
        self.assertEqual((self.data / "config.json").read_text(), "{}")


class TestRemoveVersionFolder(Layout):
    def setUp(self):
        super().setUp()
        for v in ("1.0.0", "1.0.1", "1.0.2"):
            self.version(v)
        self.state("1.0.1", "1.0.0")

    def test_an_unreferenced_version_and_a_partial_are_removed(self):
        (self.root / L.VERSIONS_DIR / "1.0.3.partial" / "x").mkdir(parents=True)
        self.assertTrue(C.remove_version_folder(self.root, "1.0.2", self.data))
        self.assertTrue(C.remove_version_folder(self.root, "1.0.3.partial", self.data))
        self.assertEqual(self.names(), ["1.0.0", "1.0.1"])
        self.assertTrue(C.remove_version_folder(self.root, "1.0.9", self.data))      # absent: nothing to do
        self.assert_outside_intact()

    def test_never_the_current_or_the_previous_version(self):
        for v in ("1.0.1", "1.0.0"):
            with self.assertRaisesRegex(ApplyError, "current or previous", msg=v):
                C.remove_version_folder(self.root, v, self.data)
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.2"])

    def test_only_version_shaped_names(self):
        (self.root / L.VERSIONS_DIR / "notes").mkdir()
        for bad in ("notes", "..", ".", "", "1.0", "01.0.0", "1.0.2.tmp", "1.0.2/..", "..\\1.0.2", "1.0.2\\x",
                    str(self.root / L.VERSIONS_DIR / "1.0.2"), None):
            with self.assertRaises(ApplyError, msg=repr(bad)):
                C.remove_version_folder(self.root, bad, self.data)
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.2", "notes"])

    def test_a_file_named_like_a_version_is_not_removed(self):
        (self.root / L.VERSIONS_DIR / "1.0.4").write_bytes(b"file")
        with self.assertRaisesRegex(ApplyError, "not a folder"):
            C.remove_version_folder(self.root, "1.0.4", self.data)
        self.assertTrue((self.root / L.VERSIONS_DIR / "1.0.4").is_file())

    def test_a_junction_named_like_a_version_is_never_followed(self):
        make_junction(self.outside, self.root / L.VERSIONS_DIR / "1.0.5")
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            C.remove_version_folder(self.root, "1.0.5", self.data)
        self.assert_outside_intact()
        self.assertTrue(os.path.lexists(self.root / L.VERSIONS_DIR / "1.0.5"))

    def test_a_symlink_named_like_a_version_is_never_followed(self):
        make_symlink(self.outside, self.root / L.VERSIONS_DIR / "1.0.5", directory=True)
        with self.assertRaises(ApplyError):
            C.remove_version_folder(self.root, "1.0.5", self.data)
        self.assert_outside_intact()

    def test_a_junction_as_the_versions_folder_is_refused(self):
        real = self.t / "elsewhere"
        shutil.move(str(self.root / L.VERSIONS_DIR), str(real))
        make_junction(real, self.root / L.VERSIONS_DIR)
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            C.remove_version_folder(self.root, "1.0.2", self.data)
        self.assertTrue((real / "1.0.2" / L.APP_EXE).is_file())

    def test_a_junction_inside_a_removed_version_is_not_followed(self):
        make_junction(self.outside, self.root / L.VERSIONS_DIR / "1.0.2" / "link")
        self.assertTrue(C.remove_version_folder(self.root, "1.0.2", self.data))
        self.assertEqual(self.names(), ["1.0.0", "1.0.1"])
        self.assert_outside_intact()

    def test_never_the_data_root(self):
        """A data root inside the install root (or the reverse) refuses every removal."""
        inside = self.root / L.VERSIONS_DIR / "1.0.2"
        for data in (inside, self.root, self.root / L.VERSIONS_DIR, self.root.parent):
            with self.assertRaisesRegex(ApplyError, "overlap", msg=str(data)):
                C.remove_version_folder(self.root, "1.0.2", data)
        with self.assertRaises(ApplyError):
            C.remove_version_folder(self.root, "1.0.2", None)
        self.assertTrue((inside / L.APP_EXE).is_file())

    def test_a_data_root_that_resolves_into_the_install_root_refuses_every_removal(self):
        """Review M-4: the overlap rule sees the data root as it resolves (a junction into the install folder; here a
        junction-like resolver, no junction is made), as the launcher and the update records see it."""
        with resolving_into(self.data, self.root / "user data"):
            with self.assertRaisesRegex(ApplyError, "overlap"):
                C.remove_version_folder(self.root, "1.0.2", self.data)
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.2"])
        self.assertTrue(C.remove_version_folder(self.root, "1.0.2", self.data))    # resolved as itself: removed

    def test_an_extended_length_path_form_does_not_defeat_the_data_root_protection(self):
        """Review M1: realpath keeps a \\\\?\\ prefix, so both path forms must compare as one folder."""
        inside = self.root / L.VERSIONS_DIR / "1.0.2" / "userdata"
        inside.mkdir()
        (inside / "settings.json").write_text("{}")
        for root, data in ((self.root, "\\\\?\\" + str(inside)), (Path("\\\\?\\" + str(self.root)), inside)):
            with self.subTest(root=str(root), data=str(data)):
                with self.assertRaises(ApplyError):
                    C.remove_version_folder(root, "1.0.2", data)
        self.assertEqual((inside / "settings.json").read_text(), "{}")
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.2"])

    def test_an_unreadable_state_refuses_every_removal(self):
        (self.root / L.STATE_FILE).write_text("not json")
        with self.assertRaises(ApplyError):
            C.remove_version_folder(self.root, "1.0.2", self.data)
        (self.root / L.STATE_FILE).unlink()
        with self.assertRaises(ApplyError):
            C.remove_version_folder(self.root, "1.0.2", self.data)
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.2"])


class TestRemoveConfined(Layout):
    def test_a_child_that_resolves_elsewhere_or_overlaps_a_protected_folder_is_refused(self):
        parent = self.t / "parent"
        (parent / "a").mkdir(parents=True)
        with self.assertRaisesRegex(ApplyError, "protected"):
            C.remove_confined(parent, "a", lambda n: True, protected=(parent / "a" / "deeper",))
        with self.assertRaisesRegex(ApplyError, "protected"):
            C.remove_confined(parent, "a", lambda n: True, protected=(parent,))
        with self.assertRaisesRegex(ApplyError, "owns"):
            C.remove_confined(parent, "a", lambda n: False)
        for bad in (None, 1, "", ".", "..", "a/b", "a\\b"):
            with self.assertRaisesRegex(ApplyError, "owns", msg=repr(bad)):
                C.remove_confined(parent, bad, lambda n: True)
        self.assertTrue((parent / "a").is_dir())
        self.assertTrue(C.remove_confined(parent, "a", lambda n: True, protected=(self.data,)))
        self.assertFalse((parent / "a").exists())

    def test_a_junction_as_the_parent_is_refused(self):
        (self.outside / "a").mkdir()
        make_junction(self.outside, self.t / "parent")
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            C.remove_confined(self.t / "parent", "a", lambda n: True)
        self.assertTrue((self.outside / "a").is_dir())


class TestPrune(Layout):
    def test_keeps_exactly_current_and_one_previous(self):
        for v in ("0.9.0", "1.0.0", "1.0.1", "1.0.2"):
            self.version(v)
        (self.root / L.VERSIONS_DIR / "1.0.3.partial").mkdir()
        (self.root / L.VERSIONS_DIR / "1.0.1.partial").mkdir()
        (self.root / L.VERSIONS_DIR / "notes").mkdir()                       # not the updater's: left alone
        make_junction(self.outside, self.root / L.VERSIONS_DIR / "1.0.9")   # refused and logged, never followed
        self.state("1.0.1", "1.0.0")
        with self.assertLogs("msbot.update", "WARNING"):
            removed, kept = C.prune_versions(self.root, self.data)
        self.assertEqual(removed, ["0.9.0", "1.0.1.partial", "1.0.2", "1.0.3.partial"])
        self.assertEqual(kept, ["1.0.9"])
        self.assertEqual(self.names(), ["1.0.0", "1.0.1", "1.0.9", "notes"])
        self.assert_outside_intact()

    def test_without_a_previous_version_only_current_is_kept(self):
        for v in ("1.0.0", "1.0.1"):
            self.version(v)
        self.state("1.0.0")
        self.assertEqual(C.prune_versions(self.root, self.data), (["1.0.1"], []))
        self.assertEqual(self.names(), ["1.0.0"])


if __name__ == "__main__":
    unittest.main()
