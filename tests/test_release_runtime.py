"""R1 release runtime foundation (2026-12-06) - OFFLINE: temporary folders, a simulated frozen build, mocked UI start.
No game, no input, no window, no capture. Never touches the real per-user folder (LOCALAPPDATA always points into a
temporary folder here) nor the checkout's data folders.

- DEVELOPMENT / LAB (a checkout run from source): every data and resource path is byte-identical to before R1.
- RELEASE (a frozen build, or MSBOT_RELEASE=1): settings, profiles, calibration, logs and consented recordings live in
  the per-user folder, never beside the program; the first start copies the user's set-up there (copy only; the
  user's data wins; once; nothing is ever deleted); the recording bounds apply there, unchanged.
- FROZEN BUILD: read-only files come from the bundle through msbot.release.resource_path; the native binary there
  still has to match its pinned SHA-256."""
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import rb8.diagnostics as RD  # noqa: E402
from msbot import app as classic_app  # noqa: E402
from msbot import capture, config, diagnostics, library, maplib, maps_app, modern_app, release  # noqa: E402,F401
from msbot import single_instance  # noqa: E402,F401
from msbot.ui import main_window, react_preview  # noqa: E402,F401  (imported before any patch replaces Qt names)
from msbot.ui.modern import theme  # noqa: E402,F401

qapp = QApplication.instance() or QApplication([])
BEFORE_R1 = Path(config.__file__).resolve().parent.parent       # the pre-R1 PROJECT_DIR expression, recomputed
SCRUB = ("MSBOT_RELEASE", "MSBOT_DATA_DIR", "MSBOT_LAB", "LOCALAPPDATA", "MSBOT_DIAGNOSTIC_RECORDING")


def environment(**extra):
    """os.environ without the variables that choose a configuration or a folder, plus `extra`."""
    clean = {k: v for k, v in os.environ.items() if k not in SCRUB}
    return mock.patch.dict(os.environ, {**clean, **extra}, clear=True)


@contextlib.contextmanager
def frozen_build(bundle):
    """What a PyInstaller build looks like to the program: sys.frozen and sys._MEIPASS (the bundle folder)."""
    with mock.patch.object(sys, "frozen", True, create=True), \
            mock.patch.object(sys, "_MEIPASS", str(bundle), create=True):
        yield


def put(root, rel, data=b"x"):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data if isinstance(data, bytes) else data.encode())
    return f


LINK = ("link",)


def tree(root):
    """{relative file: (bytes, mtime_ns)} of every file below root; a link or junction is LINK and is not entered."""
    root, out = Path(root), {}

    def walk(d):
        for p in sorted(d.iterdir()):
            if release._is_link(p):
                out[p.relative_to(root).as_posix()] = LINK
            elif p.is_dir():
                walk(p)
            elif p.is_file():
                out[p.relative_to(root).as_posix()] = (p.read_bytes(), p.stat().st_mtime_ns)
    if root.is_dir():
        walk(root)
    return out


def data_files(root):
    """tree() of the per-user folder without the copy's own bookkeeping (the marker and the staging folder)."""
    return {rel: v for rel, v in tree(root).items()
            if rel != release.MIGRATION_MARKER and not rel.startswith(release.MIGRATION_STAGING + "/")}


class Stop(Exception):
    """Ends a mocked entry-point start at the point under test."""


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.local = self.t / "local"                          # stands in for %LOCALAPPDATA%
        self.user = self.local / release.APP_DIR_NAME


# ---------------------------------------------------------------------------------------- development / lab
class TestDevelopmentPathsUnchanged(_Tmp):
    def test_the_program_folder_is_the_same(self):
        self.assertEqual(str(config.PROJECT_DIR), str(BEFORE_R1))
        self.assertEqual(str(release.SOURCE_ROOT), str(BEFORE_R1))
        self.assertEqual(release.legacy_root(), release.SOURCE_ROOT)

    def test_data_folders_stay_beside_the_program_byte_for_byte(self):
        for extra in ({}, {"MSBOT_RELEASE": "0"}, {"MSBOT_RELEASE": ""}):
            with environment(**extra):
                self.assertFalse(release.is_release())
                self.assertEqual(str(release.data_root()), str(BEFORE_R1))
                self.assertEqual(str(config.data_dir()), str(BEFORE_R1 / "data"))
                self.assertEqual(str(maplib.user_data_dir()), str(BEFORE_R1 / "data_maps"))
                self.assertEqual(str(release.resource_root()), str(BEFORE_R1))
        with environment(MSBOT_LAB="1"):
            self.assertEqual(str(maplib.user_data_dir()), str(BEFORE_R1 / "data_lab"))
        with environment(MSBOT_DATA_DIR=str(self.t / "chosen")):                    # the override, as before
            self.assertEqual(config.data_dir(), self.t / "chosen")

    def test_the_old_store_is_found_where_it_was(self):
        put(self.t, "data/profiles/p/profile.json", "{}"); put(self.t, "data_test800/profiles/p/profile.json", "{}")
        with environment(), mock.patch.object(release, "SOURCE_ROOT", self.t):       # data_root() = the checkout
            self.assertEqual(maplib.old_store().root, self.t / "data")
            with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
                self.assertEqual(maplib.old_store().root, self.t / "data_test800")

    def test_the_map_launchers_choose_the_same_data_folder_as_before(self):
        for mod in (maps_app, modern_app):
            for lab, name in (("", "data_maps"), ("1", "data_lab")):
                with environment(MSBOT_LAB=lab), mock.patch.object(sys, "argv", ["msbot"]), \
                        mock.patch("msbot.capture.enable_dpi_awareness", side_effect=Stop):
                    with self.assertRaises(Stop):
                        mod.main()
                    self.assertEqual(os.environ["MSBOT_DATA_DIR"], str(BEFORE_R1 / name), (mod.__name__, lab))

    def test_development_never_migrates(self):
        put(self.t, "old/data_maps/config.json", "{}")
        self.assertIsNone(release.migrate_user_data(self.t / "old", self.t / "new", env={}, frozen=False))
        self.assertIsNone(release.migrate_user_data(self.t / "old", self.t / "new", env={"MSBOT_RELEASE": "0"},
                                                    frozen=False))
        self.assertFalse((self.t / "new").exists())

    def test_bundled_files_are_where_the_modules_find_them(self):
        """Each module finds its read-only files at resource_path(rel) - so a build that bundles BUNDLED_RESOURCES at
        the same relative places, with the package layout kept, serves every one of them."""
        from msbot import geometry_catalog as GC
        from msbot import map_names as MN
        from msbot.perception import native_match, verification
        from msbot.ui.modern import icons
        cases = ((maplib.MAPS_DIR, "maps"), (maplib.LAB_TITLES, "lab_titles"), (library.LIBRARY_DIR, "library"),
                 (GC.ROOT, "geometry_catalog"), (MN.ROOT, "geometry_catalog"),
                 (verification.TEMPLATE, "msbot/assets/lie_detector_header.png"),
                 (icons.DIR, "msbot/assets/icons/lucide"), (native_match.DLL, "msbot/native/rb8_norm2.dll"))
        for path, rel in cases:
            self.assertEqual(str(path), str(release.resource_path(rel, frozen=False)), rel)
            self.assertEqual(str(path), str(BEFORE_R1 / rel), rel)
            self.assertTrue(path.exists(), rel)
            self.assertTrue(any(rel == b or rel.startswith(b + "/") for b in release.BUNDLED_RESOURCES), rel)
        self.assertEqual(str(RD.DEFAULT_CATALOG), r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test")
        with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)):    # release from source: the checkout's files
            self.assertEqual(release.resource_root(), release.SOURCE_ROOT)
            self.assertEqual(RD.default_catalog(), RD.DEV_CATALOG)


# ---------------------------------------------------------------------------------------- frozen build
class TestFrozenBuild(_Tmp):
    def test_read_only_files_come_from_the_bundle(self):
        bundle = self.t / "bundle"
        with frozen_build(bundle):
            self.assertTrue(release.is_frozen())
            self.assertEqual(release.resource_root(), bundle)
            for rel in release.BUNDLED_RESOURCES:
                self.assertEqual(release.resource_path(rel), bundle / rel)
            self.assertEqual(RD.default_catalog(), bundle / release.RB8_CATALOG)     # not the developer's folder
            for bad in ("C:/x", "C:x", "/x", "\\x", "../x", "maps/../../x"):
                with self.assertRaises(ValueError, msg=bad):
                    release.resource_path(bad)
        self.assertFalse(hasattr(sys, "_MEIPASS"))
        self.assertEqual(release.resource_root(frozen=True), Path(sys.executable).resolve().parent)   # other freezers

    def test_the_bundled_native_binary_keeps_its_pinned_hash(self):
        from msbot.perception import native_match as NM
        rel = "msbot/native/rb8_norm2.dll"
        self.assertEqual(NM.DLL.relative_to(release.SOURCE_ROOT).as_posix(), rel)   # where the module looks for it
        bundle = self.t / "bundle"
        shutil.copy2(NM.DLL, put(bundle, rel))
        with frozen_build(bundle):
            p = release.resource_path(rel)
        self.assertEqual(p, bundle / rel)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), NM.TESTED_SHA256)
        other = put(self.t / "other", rel, p.read_bytes() + b"\0")                 # not the tested binary
        n = NM.NativeNorm(dll=other, self_test=False)                               # refused before it is loaded
        self.assertEqual(n.state, NM.UNAVAILABLE); self.assertIn("not the tested one", n.reason)

    def test_the_users_data_lives_in_the_per_user_folder(self):
        bundle = self.t / "bundle"
        exe_dir = Path(sys.executable).resolve().parent
        for extra in ({}, {"MSBOT_RELEASE": "0"}):                # a frozen build cannot be talked out of it
            with environment(LOCALAPPDATA=str(self.local), **extra), frozen_build(bundle):
                self.assertTrue(release.is_release())
                paths = {"root": release.data_root(), "classic": config.data_dir(), "maps": maplib.user_data_dir()}
                self.assertEqual(paths, {"root": self.user, "classic": self.user / "data",
                                         "maps": self.user / "data_maps"})
                with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):          # user, 2026-12-06: ignored in an
                    self.assertEqual(maplib.user_data_dir(), self.user / "data_maps")   # installed (customer) build
                for p in paths.values():
                    for beside in (bundle, release.SOURCE_ROOT, exe_dir):
                        self.assertFalse(p.is_relative_to(beside), (p, beside))

    def test_release_from_source_uses_the_per_user_folder_too(self):
        with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)):
            self.assertEqual(release.data_root(), self.user)
            self.assertEqual(config.data_dir(), self.user / "data")
            self.assertEqual(maplib.user_data_dir(), self.user / "data_maps")
            put(self.user, "data/profiles/p/profile.json", "{}")
            self.assertEqual(maplib.old_store().root, self.user / "data")

    def test_the_per_user_folder(self):
        self.assertEqual(release.user_folder({"LOCALAPPDATA": str(self.local)}), self.user)
        fallback = Path.home() / "AppData" / "Local" / release.APP_DIR_NAME
        self.assertEqual(release.user_folder({}), fallback)                         # no variable
        self.assertEqual(release.user_folder({"LOCALAPPDATA": "relative"}), fallback)   # never a relative folder


# ---------------------------------------------------------------------------------------- migration
OLD = {
    "data_maps/config.json": '{"window_title": "MapleStory", "active_profile": "100040000"}',
    "data_maps/profiles/100040000/profile.json": '{"name": "100040000"}',
    "data_maps/profiles/100040000/character.json": '{"calibrated": 1}',
    "data_maps/profiles/100040000/farm.json": "{}",
    "data_maps/profiles/100040000/templates/character_left.png": b"\x89PNG left",
    "data_maps/profiles/100040000/profile.json.tmp": "half-written",
    "data_maps/profiles/unknown_map/profile.json": '{"name": "unknown_map"}',
    "data_maps/character/profiles/character/profile.json": '{"name": "character"}',
    "data_maps/character/backups/20261201-120000/profile.json": "{}",
    "data_maps/map_settings/100040000/farm.json": "{}",
    "data_maps/map_titles/cosmic/100040000/record.json": "{}",
    "data_maps/migrations.json": "{}",
    "data_maps/logs/msbot.log": "log",
    "data_maps/logs/release_guard.jsonl": "{}",
    "data_maps/farm_runs/farm_1/frames/000001.jpg": b"jpg",
    "data_maps/alerts/lie_detector.png": b"png",
    "data_maps/diagnostics/d1/frame.png": b"png",
    "data_maps/rb8_sessions/s1/metrics.jsonl": "{}",
    "data_maps/rb8_cache/c.bin": b"cache",
    "data_maps/smart_patrol_runs/r1/decisions.jsonl": "{}",
    "data/config.json": '{"ntfy_topic": "topic"}',
    "data/profiles/default/profile.json": '{"name": "default"}',
    "data/farm_runs/farm_2/trace.jsonl": "{}",
    "data_lab/profiles/100040000/profile.json": '{"name": "100040000"}',
    "data_test800/profiles/test/profile.json": '{"name": "test"}',
    "data_other/config.json": "{}",                          # not one of the program's data folders
    "config.json": "{}",                                     # not inside a data folder
}
UNITS = ["data/config.json", "data/profiles/default",
         "data_maps/config.json", "data_maps/character", "data_maps/profiles/100040000",
         "data_maps/profiles/unknown_map", "data_maps/map_settings/100040000", "data_maps/map_titles/cosmic",
         "data_lab/profiles/100040000", "data_test800/profiles/test"]
NOT_COPIED = ("logs", "farm_runs", "alerts", "diagnostics", "rb8_sessions", "rb8_cache", "smart_patrol_runs",
              "migrations.json", ".tmp", "data_other")


class TestMigration(_Tmp):
    def setUp(self):
        super().setUp()
        self.old = self.t / "program"                            # beside the program
        for rel, data in OLD.items():
            put(self.old, rel, data)
        self.before = tree(self.old)
        self.staging = self.user / release.MIGRATION_STAGING

    def migrate(self, **kw):
        return release.migrate_user_data(self.old, self.user, env={"MSBOT_RELEASE": "1"}, frozen=False, **kw)

    def copied_files(self):
        return {rel: data for rel, data in self.before.items() if any(rel == u or rel.startswith(u + "/") for u in UNITS)
                and not rel.endswith(".tmp") and data != LINK}

    def fail_copying(self, unit, error):
        """shutil.copytree that gets far with `unit` (data_maps/profiles/<name>), then raises `error`."""
        real = shutil.copytree

        def copytree(src, dst, *a, **k):
            real(src, dst, *a, **k)                                   # the copy got far ...
            if Path(src).parent.as_posix().endswith("data_maps/profiles") and Path(src).name == unit:
                raise error                                           # ... then failed
            return dst
        return mock.patch.object(release.shutil, "copytree", side_effect=copytree)

    def tearDown(self):
        self.assertEqual(tree(self.old), self.before)                # never moved, deleted or changed: bytes and times

    def test_the_first_start_copies_settings_profiles_and_calibration_only(self):
        out = self.migrate()
        self.assertEqual((out["status"], out["copied"], out["kept"], out["settled"], out["failed"]),
                         ("migrated", UNITS, [], [], []))
        got = data_files(self.user); marker = json.loads((self.user / release.MIGRATION_MARKER).read_bytes())
        self.assertEqual(got, self.copied_files())                   # identical bytes and modification times
        self.assertFalse([rel for rel in got if any(x in rel for x in NOT_COPIED)])   # no recording, log or cache
        self.assertEqual((marker["status"], marker["copied"], marker["from"]), ("migrated", UNITS, str(self.old)))
        self.assertEqual(sorted(p.name for p in self.staging.iterdir()), ["lock"])    # no staging copy is left

    def test_the_users_data_always_wins_and_nothing_is_merged_into_it(self):
        put(self.user, "data_maps/config.json", "mine")
        put(self.user, "data_maps/profiles/100040000/profile.json", "mine")      # saved since: no templates
        mine = tree(self.user)
        out = self.migrate()
        self.assertEqual(out["kept"], ["data_maps/config.json", "data_maps/profiles/100040000"])
        self.assertEqual(out["copied"], [u for u in UNITS if u not in out["kept"]])
        got = tree(self.user)
        for rel, v in mine.items():
            self.assertEqual(got[rel], v, rel)                       # never overwritten
        self.assertEqual(sorted(p.name for p in (self.user / "data_maps/profiles/100040000").iterdir()),
                         ["profile.json"])                           # nothing of the old profile merged in

    def test_it_runs_once_and_is_idempotent(self):
        self.migrate()
        after = tree(self.user)
        put(self.old, "data_maps/profiles/later/profile.json", "{}"); self.before = tree(self.old)
        self.assertEqual(self.migrate()["status"], "done before")
        self.assertEqual(tree(self.user), after)                     # the first start only
        marker = self.user / release.MIGRATION_MARKER
        os.replace(marker, self.t / "marker.json")                   # without the record: nothing copied twice
        out = self.migrate()
        self.assertEqual((out["copied"], out["kept"]), (["data_maps/profiles/later"], UNITS))
        got = tree(self.user)
        for rel, v in data_files(self.user).items():
            if rel in after:
                self.assertEqual(got[rel], after[rel], rel)

    def test_a_failed_unit_is_left_out_whole_and_tried_again(self):
        with self.fail_copying("100040000", OSError("disk full")), self.assertLogs("msbot.release", "ERROR"):
            out = self.migrate()
        self.assertEqual((out["status"], out["failed"]), ("incomplete", ["data_maps/profiles/100040000"]))
        profiles = self.user / "data_maps/profiles"
        self.assertEqual(sorted(p.name for p in profiles.iterdir()), ["unknown_map"])   # no partial unit
        self.assertEqual(sorted(p.name for p in self.staging.iterdir()), ["lock", release.MIGRATION_PROGRESS])
        self.assertFalse((self.user / release.MIGRATION_MARKER).exists())               # so the next start tries again
        out = self.migrate()
        self.assertEqual((out["status"], out["copied"]), ("migrated", ["data_maps/profiles/100040000"]))
        self.assertEqual(out["settled"], [u for u in UNITS if u != "data_maps/profiles/100040000"])
        self.assertEqual(data_files(self.user), self.copied_files())

    # ---- review fix cycle 1 (2026-12-06)
    def test_m2_a_unit_the_user_removed_after_an_incomplete_start_is_not_copied_again(self):
        put(self.user, "data/config.json", "mine")                                # kept: the user's own
        with self.fail_copying("100040000", OSError("disk full")), self.assertLogs("msbot.release", "ERROR"):
            self.assertEqual(self.migrate()["status"], "incomplete")
        shutil.rmtree(self.user / "data_maps/profiles/unknown_map")               # the user removes a copied unit
        (self.user / "data/config.json").unlink()                                 # ... and their own one
        out = self.migrate()
        self.assertEqual((out["status"], out["copied"], out["kept"], out["failed"]),
                         ("migrated", ["data_maps/profiles/100040000"], [], []))  # only the failed unit is retried
        self.assertEqual(out["settled"], [u for u in UNITS if u != "data_maps/profiles/100040000"])
        self.assertFalse((self.user / "data_maps/profiles/unknown_map").exists())
        self.assertFalse((self.user / "data/config.json").exists())
        self.assertEqual(self.migrate()["status"], "done before")

    def test_m1_a_folder_that_cannot_be_listed_never_stops_the_start(self):
        real, denied = Path.iterdir, self.old / "data_maps/profiles"

        def iterdir(p):
            if p == denied:
                raise PermissionError(13, "Access is denied", str(p))
            return real(p)
        with mock.patch.object(Path, "iterdir", iterdir), self.assertLogs("msbot.release", "ERROR") as logs:
            out = self.migrate()
        self.assertEqual((out["status"], out["failed"]), ("incomplete", ["data_maps"]))
        self.assertIn("could not be listed", logs.output[0])
        self.assertEqual(out["copied"], ["data/config.json", "data/profiles/default", "data_maps/config.json",
                                         "data_maps/character", "data_lab/profiles/100040000",
                                         "data_test800/profiles/test"])          # every other folder is copied
        self.assertFalse((self.user / release.MIGRATION_MARKER).exists())
        out = self.migrate()                                                      # readable again: completed
        self.assertEqual((out["status"], out["copied"]), ("migrated", [
            "data_maps/profiles/100040000", "data_maps/profiles/unknown_map", "data_maps/map_settings/100040000",
            "data_maps/map_titles/cosmic"]))
        self.assertEqual(data_files(self.user), self.copied_files())

    def test_m1_any_copy_error_leaves_the_unit_for_the_next_start(self):
        with self.fail_copying("100040000", RecursionError("maximum recursion depth exceeded")), \
                self.assertLogs("msbot.release", "ERROR") as logs:
            out = self.migrate()                                                  # not an OSError: still no crash
        self.assertEqual((out["status"], out["failed"]), ("incomplete", ["data_maps/profiles/100040000"]))
        self.assertIn("RecursionError", logs.output[0])
        self.assertEqual(out["copied"], [u for u in UNITS if u != "data_maps/profiles/100040000"])
        self.assertFalse((self.user / "data_maps/profiles/100040000").exists())   # no partial unit
        self.assertEqual(sorted(p.name for p in self.staging.iterdir()), ["lock", release.MIGRATION_PROGRESS])

    def test_m1_an_unusable_per_user_folder_never_stops_the_start(self):
        put(self.local, release.APP_DIR_NAME, "a file where the folder should be")
        with self.assertLogs("msbot.release", "ERROR") as logs:
            out = self.migrate()
        self.assertEqual((out["status"], out["copied"]), ("incomplete", []))
        self.assertIn("the next start tries again", logs.output[0])
        self.assertTrue(self.user.is_file())                                      # nothing written, nothing removed

    def junction(self, link, target):
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, AttributeError, OSError) as e:
            self.skipTest(f"no directory junction here ({e})")
        self.addCleanup(os.rmdir, link)                              # the junction only, before the folder's removal

    def test_m2_links_and_junctions_are_never_followed(self):
        outside = self.t / "outside"
        put(outside, "secret/profile.json", '{"name": "outside"}'); put(outside, "config.json", "outside")
        unit = self.old / "data_maps/profiles/100040000"
        self.junction(unit / "loop", unit)                                        # a loop inside a unit
        self.junction(self.old / "data_maps/profiles/unknown_map/out", outside)  # inside a unit, to outside
        self.junction(self.old / "data_maps/profiles/linked", outside)           # a unit that is a junction
        self.junction(self.old / "data_lab/map_settings", outside)               # a 'name/*' folder that is one
        self.junction(self.old / "data_test800/character", outside)              # a single unit that is one
        self.before, outside_before = tree(self.old), tree(outside)
        with self.assertLogs("msbot.release", "WARNING") as logs:
            out = self.migrate()
        self.assertEqual((out["status"], out["copied"], out["failed"]), ("migrated", UNITS, []))
        self.assertEqual(len([m for m in logs.output if "is a link and is not followed" in m]), 5)
        self.assertEqual(data_files(self.user), self.copied_files())             # nothing from outside, no loop
        self.assertFalse([p for p in self.user.rglob("*") if release._is_link(p)])
        self.assertEqual(tree(outside), outside_before)

    def test_m2_symbolic_links_are_never_followed(self):
        secret = put(self.t / "outside", "secret.json", "outside")
        link = self.old / "data_maps/profiles/unknown_map/linked.json"
        try:
            os.symlink(secret, link)
        except OSError as e:
            self.skipTest(f"no symbolic links without the privilege ({e})")
        self.addCleanup(link.unlink)                                              # the test's own link
        self.before = tree(self.old)
        with self.assertLogs("msbot.release", "WARNING"):
            out = self.migrate()
        self.assertEqual((out["status"], out["copied"]), ("migrated", UNITS))
        self.assertEqual(data_files(self.user), self.copied_files())

    def test_n1_a_staging_folder_that_is_a_junction_is_never_used_or_cleared(self):
        outside = self.t / "outside"
        theirs = put(outside, "1234-deadbeef/keep.txt", "not this program's")   # named like a run folder
        self.user.mkdir(parents=True, exist_ok=True)
        self.junction(self.staging, outside)
        outside_before = tree(outside)
        with self.assertLogs("msbot.release", "ERROR") as logs:
            out = self.migrate()
        self.assertEqual((out["status"], out["copied"]), ("incomplete", []))
        self.assertIn("is a link or not a folder", logs.output[0])
        self.assertTrue(theirs.exists())                                          # nothing removed outside
        self.assertEqual(tree(outside), outside_before)                           # no lock, run folder or progress
        self.assertFalse((self.user / release.MIGRATION_MARKER).exists())

    def test_n2_a_dangling_junction_where_a_unit_goes_is_kept_not_retried(self):
        gone = self.t / "gone"; gone.mkdir()
        (self.user / "data_maps/profiles").mkdir(parents=True)
        self.junction(self.user / "data_maps/profiles/100040000", gone)
        gone.rmdir()                                                              # now dangling
        out = self.migrate()
        self.assertEqual((out["status"], out["failed"]), ("migrated", []))
        self.assertIn("data_maps/profiles/100040000", out["kept"])                # the user's entry wins, no error

    def test_m1_a_staging_copy_left_by_a_killed_start_is_never_listed_or_used(self):
        left = self.staging / "4242-0badf00d"                                    # a start killed while copying
        put(left, "data_maps/profiles/100040000/profile.json", '{"name": "half"}')
        put(left, "data_maps/profiles/halfway/profile.json", '{"name": "halfway"}')
        note = put(self.staging, "notes/keep.txt", "not a staging copy")
        stores = [config.ConfigStore(self.user / name) for name in release.STORE_FOLDERS]
        self.assertEqual([s.list_profiles() for s in stores], [[], [], [], []])  # never listed as a profile
        out = self.migrate()
        self.assertEqual((out["status"], out["copied"]), ("migrated", UNITS))    # never treated as complete
        self.assertEqual(data_files(self.user), self.copied_files())             # the old data, not the remnant
        self.assertFalse(left.exists())                                           # cleared by the next start
        self.assertTrue(note.exists())                                            # nothing else is removed
        self.assertEqual(stores[1].list_profiles(), ["100040000", "unknown_map"])

    def test_m3_one_start_copies_at_a_time_and_removes_only_its_own_staging(self):
        theirs = put(self.staging, "4242-0badf00d/data_maps/config.json", "being copied by another start")
        with release._locked(self.staging / "lock") as held:                   # another Windows session copies
            self.assertTrue(held)
            out = self.migrate()
            self.assertEqual((out["status"], out["copied"]), ("busy", []))
            self.assertEqual(theirs.read_text(), "being copied by another start")   # its staging is left alone
        self.assertFalse((self.user / release.MIGRATION_MARKER).exists())
        self.assertFalse((self.user / "data_maps").exists())
        stages, real = set(), shutil.copy2

        def copy2(src, dst, *a, **k):
            stages.add(Path(dst).relative_to(self.staging).parts[0])
            return real(src, dst, *a, **k)
        with mock.patch.object(release.shutil, "copy2", side_effect=copy2):
            self.assertEqual(self.migrate()["status"], "migrated")               # that start has ended (no lock)
        self.assertEqual(len(stages), 1)
        self.assertRegex(stages.pop(), rf"^{os.getpid()}-[0-9a-f]{{8}}$")       # process id + random part
        self.assertEqual(sorted(p.name for p in self.staging.iterdir()), ["lock"])

    def test_the_default_folders(self):
        with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)), \
                mock.patch.object(release, "legacy_root", return_value=self.old):
            self.assertEqual(release.migrate_user_data()["copied"], UNITS)
        self.assertTrue((self.user / release.MIGRATION_MARKER).is_file())

    def test_a_missing_old_folder_is_a_completed_first_start(self):
        out = release.migrate_user_data(self.t / "nothing", self.user, env={"MSBOT_RELEASE": "1"}, frozen=False)
        self.assertEqual((out["status"], out["copied"]), ("migrated", []))
        self.assertTrue((self.user / release.MIGRATION_MARKER).is_file())


STARTS = ((maps_app, "msbot.maps_app.prepare_data"), (modern_app, "msbot.maps_app.prepare_data"),
          (classic_app, "msbot.ui.main_window.MainWindow"))


class TestEntryPointsInRelease(_Tmp):
    """The three application entry points in the release configuration: the data folder is the per-user one, and the
    first-start copy is done before the program first uses its settings."""

    def setUp(self):
        super().setUp()
        self.old = self.t / "program"
        put(self.old, "data_maps/config.json", '{"active_profile": "mine"}')
        put(self.old, "data/config.json", '{"active_profile": "classic"}')
        self.before = tree(self.old)
        self.seen = {}

    def start(self, mod, stop_at):
        self.local = self.t / mod.__name__; self.user = self.local / release.APP_DIR_NAME   # a fresh user per start

        def stop(*a, **k):
            self.seen.update(data_dir=os.environ.get("MSBOT_DATA_DIR"), args=a,
                             migrated=(self.user / release.MIGRATION_MARKER).is_file())
            raise Stop
        with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)), \
                mock.patch.object(sys, "argv", ["msbot"]), \
                mock.patch.object(release, "legacy_root", return_value=self.old), \
                mock.patch("msbot.capture.enable_dpi_awareness"), mock.patch("msbot.diagnostics.setup_logging"), \
                mock.patch("msbot.app.enable_dpi_awareness"), mock.patch("msbot.app.setup_logging"), \
                mock.patch("PySide6.QtWidgets.QApplication"), \
                mock.patch("msbot.single_instance.acquire", return_value=True), \
                mock.patch("msbot.ui.modern.theme.apply"), mock.patch("msbot.ui.react_preview.prepare"), \
                mock.patch(stop_at, side_effect=stop):
            with self.assertRaises(Stop):
                mod.main()
        self.assertEqual(tree(self.old), self.before)              # the old location is never changed

    def test_map_launchers(self):
        for mod in (maps_app, modern_app):
            self.start(mod, "msbot.maps_app.prepare_data")
            self.assertEqual(self.seen["data_dir"], str(self.user / "data_maps"), mod.__name__)
            self.assertEqual(self.seen["args"][0].root, self.user / "data_maps")
            self.assertTrue(self.seen["migrated"], mod.__name__)        # before the data folder's first use
            self.assertEqual((self.user / "data_maps/config.json").read_text(), '{"active_profile": "mine"}')

    def test_classic_launcher(self):
        self.start(classic_app, "msbot.ui.main_window.MainWindow")
        self.assertEqual(self.seen["args"][0].root, self.user / "data")
        self.assertTrue(self.seen["migrated"])
        self.assertEqual((self.user / "data/config.json").read_text(), '{"active_profile": "classic"}')

    def test_m1_a_failing_copy_never_stops_the_start(self):
        for mod, stop_at in STARTS:
            with mock.patch.object(release, "_migrate", side_effect=RecursionError("a junction loop")), \
                    self.assertLogs("msbot.release", "ERROR") as logs:
                self.start(mod, stop_at)                             # it goes on to its window / data check
            self.assertIn("the next start tries again", logs.output[0], mod.__name__)
            self.assertFalse(self.seen["migrated"], mod.__name__)

    def test_m4_the_guard_is_dispatched_before_the_copy(self):
        from msbot.farm import release_guard as RG
        for mod, stop_at in STARTS:
            calls = []
            with mock.patch.object(RG, "dispatch", side_effect=lambda *a, **k: calls.append("guard")), \
                    mock.patch.object(release, "migrate_user_data", side_effect=lambda *a, **k: calls.append("copy")):
                self.start(mod, stop_at)
            self.assertEqual(calls, ["guard", "copy"], mod.__name__)
        argv = ["MSFarmBot.exe", RG.FROZEN_FLAG, "--pid", "4242", "--keys", "left,right"]
        for mod, _ in STARTS:                                         # the EXE started as the guard never copies
            with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)), mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(RG, "main", return_value=7), \
                    mock.patch.object(release, "migrate_user_data", side_effect=AssertionError("copied")):
                with self.assertRaises(SystemExit) as stop:
                    mod.main()
            self.assertEqual(stop.exception.code, 7, mod.__name__)


# ---------------------------------------------------------------------------------------- F-05
class TestRecordingBoundsInThePerUserFolder(_Tmp):
    def test_the_values_are_unchanged(self):
        self.assertEqual(release.RECORDING_BUDGET_BYTES, 1024 ** 3)
        self.assertEqual(release.RECORDING_LIMITS, {"series": 100_000, "lines": 500_000, "evidence": 3_000})
        self.assertEqual(release.RECORDING_FOLDERS, ("farm_runs", "alerts", "diagnostics", "rb8_sessions"))

    def test_the_bounds_apply_to_the_data_folders_in_the_per_user_folder(self):
        with environment(MSBOT_RELEASE="1", LOCALAPPDATA=str(self.local)):
            for store, name in ((maplib.user_store(), "data_maps"), (config.ConfigStore(), "data")):
                self.assertEqual(store.root, self.user / name)
                self.assertEqual(release.recording_limits(), release.RECORDING_LIMITS)
                rec = put(store.root, "farm_runs/farm_1/frames/000001.jpg", b"x" * 5000)
                self.assertEqual(release.recording_room(store.root), (True, ""))
                with mock.patch.object(release, "RECORDING_BUDGET_BYTES", 4000), \
                        self.assertLogs("msbot.release", "WARNING"):
                    room, why = release.recording_room(store.root)
                self.assertFalse(room, name); self.assertIn("remove old recordings", why)
                self.assertEqual(rec.read_bytes(), b"x" * 5000)            # never deleted


if __name__ == "__main__":
    unittest.main()
