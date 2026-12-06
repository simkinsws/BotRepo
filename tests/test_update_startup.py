"""The launcher's start decision, the "started" record, rollback and the migration backup (msbot.update.startup and
msbot.update.migration; R4 design A5, A6, A7) - OFFLINE: temporary install and data roots only (never the real
%LOCALAPPDATA%), and nothing is ever started: the decision is only returned."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.update import migration as M
from msbot.update import startup as S
from msbot.update import updater as U
from msbot.update.errors import ApplyError, PackageError
from msbot.update.source import LocalFileSource
from tests.test_update_apply import ApplyCase
from tests.update_helpers import make_junction

N = S.MAX_START_ATTEMPTS


class Base(unittest.TestCase):
    """As right after an apply: current = pending = 1.0.1, previous = 1.0.0; a separate data root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        self.root = self.t / "Programs" / "MS Farm Bot"
        self.data = self.t / "MS Farm Bot"
        self.outside = self.t / "outside"
        for d in (self.root / L.VERSIONS_DIR, self.data / "data", self.outside):
            d.mkdir(parents=True)
        (self.outside / "keep.txt").write_text("keep")
        (self.data / "data" / "config.json").write_text("old")
        for v in ("1.0.0", "1.0.1"):
            self.version(v)
        self.state("1.0.1", "1.0.0", "1.0.1")

    def version(self, v):
        d = self.root / L.VERSIONS_DIR / v
        (d / L.BUNDLE_DIR).mkdir(parents=True, exist_ok=True)
        (d / L.APP_EXE).write_bytes(b"MZ")

    def state(self, current, previous=None, pending=None):
        L.write_state(self.root, L.InstallState(current, previous, pending))

    def read(self):
        s = L.read_state(self.root)
        return s.current, s.previous, s.pending

    def choose(self, now=1000.0):
        return S.choose_version(self.root, self.data, now=now)

    def record(self):
        p = self.data / S.RECORDS_DIR / S.START_RECORD
        return json.loads(p.read_text()) if p.exists() else None

    def write_record(self, raw):
        d = self.data / S.RECORDS_DIR
        d.mkdir(exist_ok=True)
        (d / S.START_RECORD).write_bytes(raw if isinstance(raw, bytes) else json.dumps(raw).encode())

    def versions(self):
        return sorted(p.name for p in (self.root / L.VERSIONS_DIR).iterdir())

    def assert_rolled_back(self, decision):
        self.assertEqual((decision.version, decision.rolled_back), ("1.0.0", True))
        self.assertEqual(self.read(), ("1.0.0", None, None))
        self.assertEqual(S.failed_versions(self.data), {"1.0.1"})
        self.assertIsNone(self.record())
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")
        nxt = self.choose()                                                # the next launch: the old version, plainly
        self.assertEqual((nxt.version, nxt.rolled_back), ("1.0.0", False))


class TestChooseVersion(Base):
    def test_a_settled_install_starts_current_and_records_nothing(self):
        self.state("1.0.1", "1.0.0")
        d = self.choose()
        self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
        self.assertFalse((self.data / S.RECORDS_DIR).exists())

    def test_the_pending_version_gets_n_attempts_then_rolls_back(self):
        for k in range(1, N + 1):
            d = self.choose(now=1000.0 + k)
            self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, k))
            self.assertEqual(self.record(), {"format": S.START_FORMAT, "version": "1.0.1", "attempts": k,
                                             "first": 1001.0})
            self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=1000.0 + N + 1)
        self.assertIn(f"after {N} attempts", d.reason)
        self.assert_rolled_back(d)
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])             # removed once 1.0.0 runs (mark_started)

    def test_a_pending_version_recorded_as_failed_rolls_back(self):
        """Review m2: when an earlier rollback recorded the version as failed but could not move the pointer, the next
        launch rolls back instead of starting it again (A5)."""
        S._record_failed(self.data, "1.0.1")
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertIn("recorded as a failed version", d.reason)
        self.assert_rolled_back(d)

    def test_the_deadline_rolls_back(self):
        self.assertEqual(self.choose(now=1000.0).attempt, 1)
        self.assertEqual(self.choose(now=1000.0 + S.START_DEADLINE_S).attempt, 2)
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=1000.0 + S.START_DEADLINE_S + 1)
        self.assertIn("within", d.reason)
        self.assert_rolled_back(d)

    def test_a_clock_set_back_does_not_trigger_the_deadline(self):
        self.assertEqual(self.choose(now=10_000.0).attempt, 1)
        self.assertEqual(self.choose(now=10.0).attempt, 2)                 # attempts still count
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_a_record_of_another_version_starts_a_new_count(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.0", "attempts": N, "first": 1.0})
        d = self.choose(now=5000.0)
        self.assertEqual((d.version, d.attempt), ("1.0.1", 1))
        self.assertEqual(self.record()["first"], 5000.0)

    def test_an_unreadable_start_record_rolls_back(self):
        good = {"format": S.START_FORMAT, "version": "1.0.1", "attempts": 1, "first": 1000.0}
        bad = [b"not json", b"", b"[]", json.dumps({**good, "format": "other"}).encode(),
               json.dumps({**good, "attempts": -1}).encode(), json.dumps({**good, "attempts": True}).encode(),
               json.dumps({**good, "attempts": 1.5}).encode(), json.dumps({**good, "version": "1.0"}).encode(),
               json.dumps({**good, "first": "x"}).encode(), b'{"format": "msbot-start-attempts/1", "first": NaN}',
               b'{"format": "a", "format": "msbot-start-attempts/1"}', b" " * (S.MAX_RECORD_BYTES + 1),
               b"\xff\xfe"]
        for raw in bad:
            with self.subTest(raw=raw[:40]):
                self.state("1.0.1", "1.0.0", "1.0.1")
                (self.data / S.RECORDS_DIR / S.FAILED_RECORD).unlink(missing_ok=True)
                self.write_record(raw)
                with self.assertLogs("msbot.update", "ERROR"):
                    d = self.choose()
                self.assertIn("unreadable", d.reason)
                self.assert_rolled_back(d)

    def test_an_attempt_that_cannot_be_recorded_rolls_back(self):
        real = S._write

        def failing(data, name, obj):
            if name == S.START_RECORD:
                raise OSError(28, "disk full")
            return real(data, name, obj)

        with mock.patch.object(S, "_write", failing), self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertIn("cannot be recorded", d.reason)
        self.assert_rolled_back(d)

    def test_a_junction_as_the_records_folder_is_not_followed(self):
        make_junction(self.outside, self.data / S.RECORDS_DIR)
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back), ("1.0.0", True))
        self.assertEqual(self.read(), ("1.0.0", None, None))
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["keep.txt"])

    def test_an_incomplete_new_version_rolls_back_at_once(self):
        (self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).unlink()
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertIn("incomplete", d.reason)
        self.assert_rolled_back(d)

    def test_without_a_startable_previous_version_the_pending_one_starts(self):
        self.state("1.0.1", None, "1.0.1")
        with self.assertLogs("msbot.update", "WARNING"):
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back), ("1.0.1", False))
        self.state("1.0.1", "1.0.0", "1.0.1")
        (self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).unlink()
        with self.assertLogs("msbot.update", "WARNING"):
            d = self.choose(now=1e9)
        self.assertEqual((d.version, d.rolled_back), ("1.0.1", False))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_nothing_startable_or_an_invalid_layout_raises(self):
        (self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).unlink()
        (self.root / L.VERSIONS_DIR / "1.0.0" / L.APP_EXE).unlink()
        with self.assertRaises(L.LayoutError):
            self.choose()
        self.state("1.0.1", "1.0.0")
        with self.assertRaises(L.LayoutError):
            self.choose()
        (self.root / L.STATE_FILE).write_text("{}")
        with self.assertRaises(L.LayoutError):
            self.choose()
        self.state("1.0.1", "1.0.0", "1.0.1")
        for data in (self.root / "data", None):
            with self.assertRaises(L.LayoutError):
                S.choose_version(self.root, data)
        with self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(S.mark_started(self.root, None, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_an_unwritable_state_still_starts_the_previous_version(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with mock.patch.object(L, "write_state", side_effect=OSError(5, "Access is denied")), \
                self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back), ("1.0.0", True))
        self.assertIn("not yet rolled back", d.reason)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()                                              # the next launch rolls back again
        self.assert_rolled_back(d)

    def test_rollback_restores_the_migration_backup(self):
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        (self.data / "data" / "config.json").write_text("new")             # the new version's change
        (self.data / "data" / "added.json").write_text("added")            # additive: not backed up, not removed
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assert_rolled_back(d)
        self.assertEqual((self.data / "data" / "config.json").read_text(), "old")
        self.assertEqual((self.data / "data" / "added.json").read_text(), "added")
        self.assertFalse((self.data / M.BACKUP_DIR / "1.0.0-1.0.1").exists())

    def test_a_failed_restore_keeps_the_backup_and_still_rolls_back(self):
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        (self.data / "data" / "config.json").unlink()
        (self.data / "data" / "config.json").mkdir()                       # cannot be restored over
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assert_rolled_back(d)
        self.assertTrue((self.data / M.BACKUP_DIR / "1.0.0-1.0.1" / "data" / "config.json").is_file())


class TestMarkStarted(Base):
    def test_the_new_version_clears_pending_and_keeps_one_previous_version(self):
        self.version("0.9.0")
        (self.root / L.VERSIONS_DIR / "1.0.2.partial").mkdir()
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        self.assertEqual(self.choose().attempt, 1)
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])
        self.assertIsNone(self.record())
        self.assertFalse((self.data / M.BACKUP_DIR / "1.0.0-1.0.1").exists())
        self.assertEqual((self.data / "data" / "config.json").read_text(), "old")
        d = self.choose()
        self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))     # every start: nothing more changes
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))

    def test_a_version_that_is_not_current_records_nothing(self):
        with self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(S.mark_started(self.root, self.data, "1.0.0"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])

    def test_after_a_rollback_the_previous_version_removes_the_failed_one(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with self.assertLogs("msbot.update", "ERROR"):
            self.choose()
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertEqual(self.read(), ("1.0.0", None, None))

    def test_problems_are_logged_never_raised(self):
        with mock.patch.object(L, "write_state", side_effect=OSError(5, "Access is denied")), \
                self.assertLogs("msbot.update", "ERROR"):
            self.assertFalse(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        with self.assertLogs("msbot.update", "WARNING"):                   # overlapping install and data roots
            self.assertFalse(S.mark_started(self.root, self.root / "data", "1.0.1"))
        (self.root / L.STATE_FILE).unlink()
        with self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])


class TestFailedRecord(Base):
    def test_unreadable_record_reads_as_empty(self):
        d = self.data / S.RECORDS_DIR
        d.mkdir()
        for raw in (b"x", b'{"format": "msbot-failed-versions/1", "failed": ["1.0"]}',
                    b'{"format": "msbot-failed-versions/1", "failed": "1.0.1"}'):
            (d / S.FAILED_RECORD).write_bytes(raw)
            with self.assertLogs("msbot.update", "WARNING"):
                self.assertEqual(S.failed_versions(self.data), frozenset())

    def test_the_record_keeps_the_newest_versions(self):
        for i in range(S.MAX_FAILED + 5):
            S._record_failed(self.data, f"1.0.{i}")
        failed = S.failed_versions(self.data)
        self.assertEqual(len(failed), S.MAX_FAILED)
        self.assertIn(f"1.0.{S.MAX_FAILED + 4}", failed)
        self.assertNotIn("1.0.0", failed)


class TestMigrationBackup(Base):
    def test_the_first_copy_is_kept(self):
        dst = M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        self.assertEqual(dst, self.data / M.BACKUP_DIR / "1.0.0-1.0.1" / "data" / "config.json")
        (self.data / "data" / "config.json").write_text("migrated")
        self.assertEqual(M.backup_before_change(self.data, "1.0.0", "1.0.1", Path("data") / "config.json"), dst)
        self.assertEqual(dst.read_text(), "old")
        self.assertEqual(M.restore_backup(self.data, "1.0.0", "1.0.1"), 1)
        self.assertEqual((self.data / "data" / "config.json").read_text(), "old")
        self.assertTrue(M.discard_backup(self.data, "1.0.0", "1.0.1"))
        self.assertEqual(M.restore_backup(self.data, "1.0.0", "1.0.1"), 0)
        self.assertEqual([p.name for p in (self.data / "data").iterdir()], ["config.json"])   # no temporary file

    def test_a_missing_file_is_not_backed_up_and_a_folder_is_refused(self):
        self.assertIsNone(M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/none.json"))
        with self.assertRaisesRegex(ApplyError, "regular file"):
            M.backup_before_change(self.data, "1.0.0", "1.0.1", "data")

    def test_unsafe_paths_and_versions_are_refused(self):
        for rel in ("..\\x", "../x", "/abs", "\\abs", "C:\\x", "C:x", "data/../../x", "data/./config.json", "",
                    ".", "data/config.json:stream", "update-backup/1.0.0-1.0.1/x", "UPDATE/start-attempts.json",
                    None, 3):
            with self.assertRaises(ApplyError, msg=repr(rel)):
                M.backup_before_change(self.data, "1.0.0", "1.0.1", rel)
        for a, b in (("1.0", "1.0.1"), ("1.0.0", "../x"), ("1.0.0-1", "1.0.1")):
            with self.assertRaises(ApplyError):
                M.backup_before_change(self.data, a, b, "data/config.json")
        self.assertFalse((self.data / M.BACKUP_DIR).exists())

    def test_links_are_never_followed(self):
        (self.outside / "f.txt").write_text("outside")
        make_junction(self.outside, self.data / "linked")
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            M.backup_before_change(self.data, "1.0.0", "1.0.1", "linked/f.txt")
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        top = self.data / M.BACKUP_DIR / "1.0.0-1.0.1"
        (top / "linked").mkdir()
        (top / "linked" / "f.txt").write_text("would overwrite")
        with self.assertRaisesRegex(ApplyError, "not restored"):
            M.restore_backup(self.data, "1.0.0", "1.0.1")              # the other file is still restored
        self.assertEqual((self.outside / "f.txt").read_text(), "outside")
        make_junction(self.outside, top / "junction")
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            M.restore_backup(self.data, "1.0.0", "1.0.1")
        self.assertTrue(M.discard_backup(self.data, "1.0.0", "1.0.1"))  # the junction is removed, not followed
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["f.txt", "keep.txt"])

    def test_discard_is_confined_to_its_pair(self):
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        M.backup_before_change(self.data, "0.9.0", "1.0.0", "data/config.json")
        make_junction(self.outside, self.data / M.BACKUP_DIR / "1.0.1-1.0.2")
        self.assertTrue(M.discard_backup(self.data, "1.0.0", "1.0.1"))
        self.assertEqual(sorted(p.name for p in (self.data / M.BACKUP_DIR).iterdir()), ["0.9.0-1.0.0", "1.0.1-1.0.2"])
        with self.assertRaisesRegex(ApplyError, "link or junction"):
            M.discard_backup(self.data, "1.0.1", "1.0.2")
        self.assertEqual((self.outside / "keep.txt").read_text(), "keep")


class TestEndToEnd(ApplyCase):
    """apply -> the launcher's decision -> mark_started, and apply -> failed starts -> rollback -> withheld."""

    def test_a_good_update_is_kept(self):
        self.apply(self.stage())
        self.assertEqual(S.choose_version(self.root, self.data, now=1.0).version, "1.0.1")
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.1", "1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])

    def test_a_failing_update_is_rolled_back_and_withheld(self):
        self.apply(self.stage())
        for k in range(N):
            self.assertEqual(S.choose_version(self.root, self.data, now=1.0 + k).version, "1.0.1")
        with self.assertLogs("msbot.update", "ERROR"):
            d = S.choose_version(self.root, self.data, now=10.0)
        self.assertEqual((d.version, d.rolled_back), ("1.0.0", True))
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0"])
        withheld = S.failed_versions(self.data)
        source = LocalFileSource(self.src)
        self.assertEqual(U.Updater("1.0.0", source, self.trusted, self.parent, withheld=withheld).check().status,
                         U.UP_TO_DATE)
        staged = self.stage()                                              # an updater without the record still stages
        with self.assertRaisesRegex(ApplyError, "failed to start before"):
            self.apply(staged)
        self.assertEqual(self.versions(), ["1.0.0"])
        self.stage(version="1.0.2")                                        # a newer version is offered again
        self.assertEqual(U.Updater("1.0.0", source, self.trusted, self.parent, withheld=withheld).check().status,
                         U.AVAILABLE)
        with self.assertRaisesRegex(PackageError, "withheld"):
            U.Updater("1.0.0", source, self.trusted, self.parent, withheld={"1.0.2"})._stage(
                U.Updater("1.0.0", source, self.trusted, self.parent).check().manifest)

    def test_withheld_must_be_versions(self):
        source = LocalFileSource(self.src)
        with self.assertRaises(TypeError):
            U.Updater("1.0.0", source, self.trusted, self.parent, withheld="1.0.1")
        with self.assertRaises(ValueError):
            U.Updater("1.0.0", source, self.trusted, self.parent, withheld={"1.0"})


if __name__ == "__main__":
    unittest.main()
