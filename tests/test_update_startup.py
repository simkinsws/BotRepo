"""The launcher's start decision, the "started" record, rollback and the migration backup (msbot.update.startup and
msbot.update.migration; R4 design A5, A6, A7) - OFFLINE: temporary install and data roots only (never the real
%LOCALAPPDATA%), and nothing is ever started: the decision is only returned (one test starts a Python child process
that only holds the state lock). M9: the review's M2 (launches while the application runs, compare-and-swap of
current.json), m3 (pinned, the user's decision) and m4 (a data root that is a junction), and the application's start
hook (on_application_start)."""
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.update import migration as M
from msbot.update import startup as S
from msbot.update import updater as U
from msbot.update.errors import ApplyError, PackageError
from msbot.update.source import LocalFileSource
from tests.test_update_apply import ApplyCase
from tests.update_helpers import make_junction, resolving_into, unreachable

N = S.MAX_START_ATTEMPTS


def not_running(case):
    """The application is not running (its single-instance lock is not held): launches count. create=True lets the
    review-M2 tests also run against the code before the fix (red check)."""
    patcher = mock.patch.object(S, "app_running", return_value=False, create=True)
    patcher.start()
    case.addCleanup(patcher.stop)


class Base(unittest.TestCase):
    """As right after an apply: current = pending = 1.0.1, previous = 1.0.0; a separate data root."""

    def setUp(self):
        not_running(self)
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
                                             "first": 1001.0, "last": 1000.0 + k})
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

    def test_elapsed_time_never_rolls_back_a_pending_version(self):
        """Owner decision (2026-12-09): no wall-clock rule. With 1 and with 2 counted launches, a launch 11 minutes or
        a day after the latest one (a closed, interrupted or hung start) is counted, never rolled back. Only the
        count rolls back: after MAX_START_ATTEMPTS counted launches, soon or a day later."""
        self.assertFalse(hasattr(S, "DEADLINE_ATTEMPTS"))
        for counted in (1, 2):
            for later in (S.START_DEADLINE_S + 60, 86_400.0):
                with self.subTest(counted=counted, later=later):
                    latest = 1000.0 + counted - 1
                    self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": counted,
                                       "first": 1000.0, "last": latest})
                    d = self.choose(now=latest + later)
                    self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, counted + 1))
                    self.assertEqual(self.record(), {"format": S.START_FORMAT, "version": "1.0.1",
                                                     "attempts": counted + 1, "first": 1000.0,
                                                     "last": latest + later})
                    self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
                    self.assertEqual(S.failed_versions(self.data), frozenset())
        for later in (1.0, S.START_DEADLINE_S + 60, 86_400.0):
            with self.subTest(counted=N, later=later):
                self.state("1.0.1", "1.0.0", "1.0.1")
                (self.data / S.RECORDS_DIR / S.FAILED_RECORD).unlink(missing_ok=True)
                self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 1000.0,
                                   "last": 1002.0})
                with self.assertLogs("msbot.update", "ERROR"):
                    d = self.choose(now=1002.0 + later)
                self.assertIn(f"after {N} attempts", d.reason)
                self.assert_rolled_back(d)

    def test_counted_launches_far_apart_still_roll_back_at_the_count(self):
        """Every launch a day after the previous one: attempts 1..N start the new version, the next one rolls back."""
        for k in range(1, N + 1):
            d = self.choose(now=1000.0 + (k - 1) * 86_400.0)
            self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, k))
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=1000.0 + N * 86_400.0)
        self.assertIn(f"after {N} attempts", d.reason)
        self.assert_rolled_back(d)

    def test_a_record_without_last_is_read_and_counted(self):
        """A start record written by an earlier launcher (no "last"): "first" is read as the latest launch; it is
        counted on, never rolled back by time; the count still rolls back."""
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": 2, "first": 1000.0})
        self.assertEqual(S._start_record(self.data), ("1.0.1", 2, 1000.0, 1000.0))
        d = self.choose(now=1000.0 + 86_400.0)
        self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, 3))
        self.assertEqual((self.record()["first"], self.record()["last"]), (1000.0, 1000.0 + 86_400.0))
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=1000.0 + 86_400.0 + 1)
        self.assertIn(f"after {N} attempts", d.reason)
        self.assert_rolled_back(d)

    def test_a_clock_set_back_changes_nothing(self):
        self.assertEqual(self.choose(now=10_000.0).attempt, 1)
        self.assertEqual(self.choose(now=10.0).attempt, 2)                 # attempts still count
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_a_record_of_another_version_starts_a_new_count(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.0", "attempts": N, "first": 1.0})
        d = self.choose(now=5000.0)
        self.assertEqual((d.version, d.attempt), ("1.0.1", 1))
        self.assertEqual((self.record()["first"], self.record()["last"]), (5000.0, 5000.0))

    def test_an_unreadable_start_record_rolls_back(self):
        good = {"format": S.START_FORMAT, "version": "1.0.1", "attempts": 1, "first": 1000.0}
        bad = [b"not json", b"", b"[]", json.dumps({**good, "format": "other"}).encode(),
               json.dumps({**good, "attempts": -1}).encode(), json.dumps({**good, "attempts": True}).encode(),
               json.dumps({**good, "attempts": 1.5}).encode(), json.dumps({**good, "version": "1.0"}).encode(),
               json.dumps({**good, "first": "x"}).encode(), b'{"format": "msbot-start-attempts/1", "first": NaN}',
               json.dumps({**good, "last": "x"}).encode(), json.dumps({**good, "last": None}).encode(),
               b'{"format": "msbot-start-attempts/1", "version": "1.0.1", "attempts": 1, "first": 1, "last": NaN}',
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


class TestReviewM2(Base):
    """Review M2: a launch while the application runs is not counted and rolls nothing back, and current.json is
    changed only under the state lock, on the state read again under it (compare-and-swap between the launcher and
    the application). Probes R2 / R3 of the review, as tests."""

    def setUp(self):
        super().setUp()
        M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        (self.data / "data" / "config.json").write_text("migrated by 1.0.1")

    def config(self):
        return (self.data / "data" / "config.json").read_text()

    def test_launches_while_the_application_runs_are_not_counted(self):
        """Probe R2: the user starts 1.0.1, then clicks the shortcut again while it is still starting."""
        self.assertEqual(self.choose(now=1000.0).attempt, 1)                # the real start
        with mock.patch.object(S, "app_running", return_value=True, create=True), \
                self.assertLogs("msbot.update", "WARNING"):
            for now in [1001.0 + k for k in range(N + 2)] + [1000.0 + S.START_DEADLINE_S + 5]:
                d = self.choose(now=now)
                self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
        self.assertEqual(self.record()["attempts"], 1)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(self.config(), "migrated by 1.0.1")                # no backup restored under it
        self.assertEqual(S.failed_versions(self.data), frozenset())
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))
        self.assertFalse((self.data / M.BACKUP_DIR / "1.0.0-1.0.1").exists())
        self.assertEqual(self.config(), "migrated by 1.0.1")

    def test_a_rollback_cannot_land_inside_mark_started(self):
        """Probe R3: a launcher that does not see the application tries to roll back while mark_started writes."""
        for k in range(N):
            self.choose(now=1000.0 + k)                                    # the next counted launch rolls back
        real_write, inner = L.write_state, []

        def interleaved(root, state):
            if not inner:
                inner.append(None)
                inner[0] = S.choose_version(self.root, self.data, now=2000.0)        # the launcher, mid-write
            return real_write(root, state)

        with mock.patch.object(S, "LOCK_WAIT_S", 0.2, create=True), \
                mock.patch.object(L, "write_state", side_effect=interleaved), \
                self.assertLogs("msbot.update", "WARNING"):
            self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual((inner[0].version, inner[0].rolled_back), ("1.0.1", False))
        self.assertIn("locked", inner[0].reason)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))
        self.assertEqual(S.failed_versions(self.data), frozenset())
        self.assertEqual(self.config(), "migrated by 1.0.1")

    def test_mark_started_writes_only_the_state_it_read(self):
        """A rollback completed between mark_started's first read and its lock: nothing is written over it."""
        for k in range(N):
            self.choose(now=1000.0 + k)
        real_lock, first = getattr(S, "_lock", None), []

        def rollback_first(data, wait_s):
            if not first:
                first.append(None)
                first[0] = S.choose_version(self.root, self.data, now=2000.0)
            return real_lock(data, wait_s)

        with mock.patch.object(S, "_lock", side_effect=rollback_first, create=True), \
                self.assertLogs("msbot.update", "WARNING") as logs:
            self.assertFalse(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertTrue(first[0].rolled_back)
        self.assertEqual(self.read(), ("1.0.0", None, None))
        self.assertEqual(S.failed_versions(self.data), {"1.0.1"})
        self.assertEqual(self.config(), "old")
        self.assertTrue(any("changed meanwhile" in m for m in logs.output), logs.output)

    def test_a_held_state_lock_blocks_every_writer_until_released(self):
        with mock.patch.object(S, "LOCK_WAIT_S", 0.1), S.state_lock(self.data):
            with self.assertLogs("msbot.update", "WARNING"):
                d = self.choose()
            self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
            self.assertIn("locked", d.reason)
            self.assertIsNone(self.record())
            with self.assertLogs("msbot.update", "ERROR"):
                self.assertFalse(S.mark_started(self.root, self.data, "1.0.1"))
            self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(self.choose().attempt, 1)
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))

    def test_the_application_lock_is_checked_again_under_the_state_lock(self):
        """Review M-6b: the application took its single-instance lock between the first check and the state lock. The
        launch that would roll back is not counted and rolls nothing back."""
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with mock.patch.object(S, "app_running", side_effect=[False, True]) as running, \
                self.assertLogs("msbot.update", "WARNING"):
            d = self.choose()
        self.assertEqual(running.call_count, 2)
        self.assertEqual((d.version, d.rolled_back, d.attempt, d.reason), ("1.0.1", False, None, S.RUNNING))
        self.assertEqual(self.record()["attempts"], N)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(S.failed_versions(self.data), frozenset())
        self.assertEqual(self.config(), "migrated by 1.0.1")

    def test_a_usable_records_folder_with_an_unusable_lock_file_decides_as_before_the_lock(self):
        """Review M-6c: the lock file cannot be opened (a folder of its name), the records folder works: each launch
        is counted without the lock, and the launch after N rolls back."""
        (self.data / S.RECORDS_DIR / S.LOCK_FILE).mkdir(parents=True)
        for k in range(1, N + 1):
            with self.assertLogs("msbot.update", "WARNING") as logs:
                d = self.choose(now=1000.0 + k)
            self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, k))
            self.assertTrue(any("state lock is unavailable" in m for m in logs.output), logs.output)
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=1000.0 + N + 1)
        self.assertIn(f"after {N} attempts", d.reason)
        self.assert_rolled_back(d)
        self.assertEqual(self.config(), "old")


class TestStateLock(Base):
    def test_exclusive_between_handles_and_released_on_exit(self):
        with S.state_lock(self.data):
            with self.assertRaises(S.StateBusy):
                with S.state_lock(self.data, wait_s=0.1):
                    pass
        with S.state_lock(self.data, wait_s=0.1):
            pass
        self.assertTrue((self.data / S.RECORDS_DIR / S.LOCK_FILE).is_file())

    def test_windows_releases_it_when_the_holder_process_ends(self):
        code = ("import sys; from msbot.update import startup as S; held = S.state_lock(sys.argv[1]); "
                "held.__enter__(); print('locked', flush=True); sys.stdin.read()")
        child = subprocess.Popen([sys.executable, "-c", code, str(self.data)], cwd=str(Path(S.__file__).parents[2]),
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.stdin.close)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait, 10)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        with self.assertRaises(S.StateBusy):
            with S.state_lock(self.data, wait_s=0.2):
                pass
        child.kill()
        child.wait(10)
        with S.state_lock(self.data, wait_s=5.0):                          # the killed holder never unlocked it
            pass

    def test_never_through_a_link_or_onto_a_folder(self):
        make_junction(self.outside, self.data / S.RECORDS_DIR)
        with self.assertRaises(ApplyError):
            with S.state_lock(self.data, wait_s=0.1):
                pass
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["keep.txt"])
        os.rmdir(self.data / S.RECORDS_DIR)                                # removes the junction only
        (self.data / S.RECORDS_DIR / S.LOCK_FILE).mkdir(parents=True)
        with self.assertRaises((ApplyError, OSError)):
            with S.state_lock(self.data, wait_s=0.1):
                pass

    def test_only_a_lock_held_elsewhere_is_waited_for(self):
        """Review M-1: msvcrt.locking reports a byte locked by another handle as EACCES (EDEADLOCK alike); any other
        error means the lock file is unusable: raised at once (the callers' 'unusable' fallback), never StateBusy."""
        import msvcrt
        for code in (errno.EBADF, errno.EINVAL, errno.EIO):
            with self.subTest(errno=code), \
                    mock.patch.object(msvcrt, "locking", side_effect=OSError(code, os.strerror(code))) as locking:
                with self.assertRaises(OSError) as raised:
                    S._lock(self.data, 30.0)
                self.assertNotIsInstance(raised.exception, S.StateBusy)
                self.assertEqual(raised.exception.errno, code)
                self.assertEqual(locking.call_count, 1)                    # not retried until the deadline
        for code in (errno.EACCES, errno.EDEADLOCK):
            with self.subTest(errno=code), \
                    mock.patch.object(msvcrt, "locking", side_effect=OSError(code, os.strerror(code))) as locking:
                with self.assertRaises(S.StateBusy):
                    S._lock(self.data, 0.2)
                self.assertGreater(locking.call_count, 1)                  # waited for the holder
        with S.state_lock(self.data, wait_s=0.1):                          # every descriptor was closed
            pass

    def test_a_locking_error_sends_the_launcher_to_the_unusable_fallback(self):
        import msvcrt
        with mock.patch.object(S, "LOCK_WAIT_S", 0.3), \
                mock.patch.object(msvcrt, "locking", side_effect=OSError(errno.EINVAL, "Invalid argument")), \
                self.assertLogs("msbot.update", "WARNING") as logs:
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, 1))     # counted, not "locked"
        self.assertTrue(any("state lock is unavailable" in m for m in logs.output), logs.output)


class TestAppRunning(unittest.TestCase):
    def test_true_only_while_the_named_lock_exists_and_never_creates_it(self):
        from msbot import single_instance
        name = f"Local\\MSFarmBot.UpdateTest.{os.getpid()}.{uuid.uuid4().hex}"
        # Never created: a mutex app_running created would give a handle, so this first call would read True (it
        # closes every handle at once, so the acquire below could not show a creation: the mutex would be gone).
        self.assertFalse(S.app_running(name))
        handle = single_instance.acquire(name)                             # this process now holds the named lock
        self.assertTrue(handle and handle is not True)
        try:
            self.assertTrue(S.app_running(name))
            with mock.patch.object(S.single_instance, "NAME", name):
                self.assertTrue(S.app_running())                           # the default: the application's lock
        finally:
            single_instance.release(handle)
        self.assertFalse(S.app_running(name))


class TestReviewM4(Base):
    """Review m4: a data root that is itself a junction (the user moved the folder) works like any data root: launches
    are counted, a rollback is recorded and the failed version is withheld (A5); links below it are still refused."""

    def setUp(self):
        super().setUp()
        self.real = self.t / "moved data"
        self.data.rename(self.real)
        make_junction(self.real, self.data)

    def test_launches_count_and_a_rollback_is_recorded_and_withheld(self):
        M.backup_before_change(self.real, "1.0.0", "1.0.1", "data/config.json")
        (self.data / "data" / "config.json").write_text("migrated by 1.0.1")
        for k in range(1, N + 1):
            d = self.choose(now=1000.0 + k)
            self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, k))
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose(now=2000.0)
        self.assertIn(f"after {N} attempts", d.reason)
        self.assertEqual(self.read(), ("1.0.0", None, None))
        self.assertEqual(S.failed_versions(self.data), {"1.0.1"})        # A5: not offered again
        self.assertEqual(S.failed_versions(self.real), {"1.0.1"})
        self.assertEqual((self.real / "data" / "config.json").read_text(), "old")      # A6: restored
        self.assertFalse((self.real / M.BACKUP_DIR / "1.0.0-1.0.1").exists())
        self.assertTrue(S.mark_started(self.root, self.data, "1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0"])

    def test_the_new_version_can_back_up_through_it(self):
        """The application passes release.data_root(), the junction itself, to the migration backup (A6)."""
        dst = M.backup_before_change(self.data, "1.0.0", "1.0.1", "data/config.json")
        self.assertEqual(dst, self.real / M.BACKUP_DIR / "1.0.0-1.0.1" / "data" / "config.json")
        (self.data / "data" / "config.json").write_text("migrated by 1.0.1")
        self.assertEqual(M.restore_backup(self.data, "1.0.0", "1.0.1"), 1)
        self.assertEqual((self.real / "data" / "config.json").read_text(), "old")
        self.assertTrue(M.discard_backup(self.data, "1.0.0", "1.0.1"))
        self.assertTrue(self.data.is_dir() and (self.real / "data").is_dir())

    def test_a_link_below_the_data_root_is_still_refused(self):
        make_junction(self.outside, self.real / S.RECORDS_DIR)
        with self.assertLogs("msbot.update", "ERROR"):
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back), ("1.0.0", True))
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["keep.txt"])


class TestUnresolvableDataRoot(Base):
    """Review M-3: a data root that cannot be resolved (an unreachable junction target: realpath raises OSError, here
    Windows error 1231 without a real junction) never stops a start and never raises from mark_started."""

    def test_resolved_reports_it_as_an_unusable_data_root(self):
        from msbot.update import cleanup as C
        for winerror in (1231, 59, 64):
            with self.subTest(winerror=winerror), unreachable(self.data, winerror):
                with self.assertRaisesRegex(ApplyError, "cannot be resolved"):
                    C.resolved(self.data)

    def test_a_settled_install_starts_its_current_version(self):
        self.state("1.0.1", "1.0.0")
        with unreachable(self.data), self.assertLogs("msbot.update", "WARNING"):
            d = self.choose()
        self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
        self.assertIn("cannot be resolved", d.reason)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))
        self.assertFalse((self.data / S.RECORDS_DIR).exists())

    def test_a_pending_launch_is_not_counted_and_nothing_is_rolled_back(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with unreachable(self.data), self.assertLogs("msbot.update", "WARNING"):
            for now in (1000.0, 1000.0 + S.START_DEADLINE_S + 5):
                d = self.choose(now=now)
                self.assertEqual((d.version, d.rolled_back, d.attempt), ("1.0.1", False, None))
                self.assertIn("not counted", d.reason)
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(self.record()["attempts"], N)
        self.assertEqual(S.failed_versions(self.data), frozenset())
        with self.assertLogs("msbot.update", "ERROR"):                    # resolvable again: the next launch decides
            self.assertTrue(self.choose().rolled_back)

    def test_without_records_still_refuses_a_broken_install(self):
        self.state("1.0.1", "1.0.0")
        (self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).unlink()
        with self.assertRaises(L.LayoutError):
            S.without_records(self.root, "no data folder")
        self.state("1.0.1", "1.0.0", "1.0.1")                              # pending: the previous version starts
        with self.assertLogs("msbot.update", "WARNING"):
            d = S.without_records(self.root, "no data folder")
        self.assertEqual((d.version, d.rolled_back), ("1.0.0", False))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_mark_started_logs_and_returns_false(self):
        with unreachable(self.data), self.assertLogs("msbot.update", "WARNING"):
            self.assertFalse(S.mark_started(self.root, self.data, "1.0.1"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])


class TestReviewM3(Base):
    def test_a_settled_but_incomplete_current_version_starts_nothing(self):
        """Review m3 is the USER'S policy decision (open): a settled current version whose EXE is missing, with a
        complete previous version, starts nothing (LayoutError: the launcher says reinstall). Pinned until decided."""
        self.state("1.0.1", "1.0.0")
        (self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE).unlink()
        with self.assertRaises(L.LayoutError):
            self.choose()
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))


class TestApplicationStart(Base):
    """The application's start hook: running_install -> mark_started -> Updater(withheld=...).sweep_stale()."""

    def staging(self):
        parent = self.t / "staging"
        stale = parent / (U.STAGING_PREFIX + "crashed")
        stale.mkdir(parents=True)
        (stale / U.MARKER).write_bytes(b"x")
        (stale / "MSFarmBot-1.0.2.zip.part").write_bytes(b"partial")
        unmarked = parent / (U.STAGING_PREFIX + "unmarked")
        unmarked.mkdir()
        (unmarked / "keep.txt").write_text("keep")
        return parent

    def test_a_development_checkout_does_nothing(self):
        """Review M-6a: the hook swallows every Exception (also an AssertionError raised by a mock), so the checks are
        made AFTER it: no call, and no error logged (without the `if not found` guard, unpacking None is logged)."""
        self.assertIsNone(L.running_install())
        with mock.patch.object(S, "mark_started") as mark, mock.patch.object(S, "Updater") as updater, \
                mock.patch.object(S.release, "data_root", return_value=self.data) as data_root, \
                self.assertNoLogs("msbot.update", "WARNING"):
            self.assertIsNone(S.on_application_start())
        mark.assert_not_called()
        updater.assert_not_called()
        data_root.assert_not_called()
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        self.assertFalse((self.data / S.RECORDS_DIR).exists())

    def test_a_data_root_that_cannot_be_determined_is_logged_not_raised(self):
        """Review M-3: release.data_root() raises RuntimeError without LOCALAPPDATA and a profile folder."""
        with mock.patch.object(S.release, "data_root", side_effect=RuntimeError("Could not determine home directory.")), \
                self.assertLogs("msbot.update", "ERROR"):
            self.assertIsNone(S.on_application_start(found=(self.root, "1.0.1"), staging_parent=self.t))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_the_start_hook_sweeps_stale_staging_but_records_no_start(self):
        """The production defaults on a simulated frozen build: its own EXE path and the per-user data root. Since the
        readiness rule (2026-12-09) the start hook proves nothing: the version stays pending, the previous version and
        the start record stay, until the application is ready."""
        parent = self.staging()
        exe = self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE
        self.assertEqual(self.choose().attempt, 1)
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(exe)), \
                mock.patch.object(S.release, "data_root", return_value=self.data), \
                mock.patch.object(S, "mark_started", side_effect=AssertionError("no start record at start-up")), \
                mock.patch.object(U.Updater, "check", side_effect=AssertionError("no update check at start-up")):
            started = S.on_application_start(staging_parent=parent)
        self.assertEqual(started, S.AppStart(self.root, "1.0.1", False, 1))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))              # still pending
        self.assertEqual(self.record()["attempts"], 1)                          # the launch stays counted
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])                   # the previous version is kept
        self.assertEqual(sorted(p.name for p in parent.iterdir()), [U.STAGING_PREFIX + "unmarked"])

    def test_readiness_records_the_start_and_reports_the_update(self):
        exe = self.root / L.VERSIONS_DIR / "1.0.1" / L.APP_EXE
        self.assertEqual(self.choose().attempt, 1)
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(exe)), \
                mock.patch.object(S.release, "data_root", return_value=self.data):
            S.on_application_start(staging_parent=self.t)
            ready = S.on_application_ready()
        self.assertEqual(ready, S.AppReady(self.root, "1.0.1", True, "1.0.0"))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", None))
        self.assertIsNone(self.record())
        again = S.on_application_ready(found=(self.root, "1.0.1"), data=self.data)   # a later start: settled
        self.assertEqual(again, S.AppReady(self.root, "1.0.1", True, None))
        self.assertEqual(self.choose().attempt, None)                              # the next launch: plainly

    def test_a_version_that_never_gets_ready_is_rolled_back(self):
        """The UI start-up gap: every start runs the start hook, none reaches readiness (a crash in Qt, WebEngine or
        the page): the launcher's count rolls it back, exactly as for a version that never started."""
        for k in range(1, N + 1):
            self.assertEqual(self.choose(now=1000.0 + k).attempt, k)
            S.on_application_start(found=(self.root, "1.0.1"), data=self.data, staging_parent=self.t)
            self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))
        with self.assertLogs("msbot.update", "ERROR"):
            self.assert_rolled_back(self.choose(now=1000.0 + N + 1))

    def test_readiness_after_a_rollback_withholds_and_removes_the_failed_version(self):
        self.write_record({"format": S.START_FORMAT, "version": "1.0.1", "attempts": N, "first": 999.0})
        with self.assertLogs("msbot.update", "ERROR"):
            self.assertTrue(self.choose().rolled_back)
        from msbot.update import source as SRC
        with mock.patch.object(S, "Updater", wraps=U.Updater) as made:
            started = S.on_application_start(found=(self.root, "1.0.0"), data=self.data, staging_parent=self.staging())
        self.assertEqual((started.version, started.started), ("1.0.0", False))
        args, kw = made.call_args
        self.assertEqual(args[0], "1.0.0")
        self.assertIsInstance(args[1], SRC.NoUpdateSource)
        self.assertEqual(kw["withheld"], {"1.0.1"})
        self.assertNotIn("verifiers", kw)
        self.assertEqual(self.versions(), ["1.0.0", "1.0.1"])                   # kept until the previous one is ready
        ready = S.on_application_ready(found=(self.root, "1.0.0"), data=self.data)
        self.assertEqual((ready.version, ready.recorded, ready.updated_from), ("1.0.0", True, None))
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertEqual(S.failed_versions(self.data), {"1.0.1"})

    def test_it_never_raises_into_the_application(self):
        from msbot.update.errors import SignatureError
        with mock.patch.object(S, "Updater", side_effect=SignatureError("bad key")), \
                self.assertLogs("msbot.update", "ERROR"):
            self.assertIsNone(S.on_application_start(found=(self.root, "1.0.1"), data=self.data,
                                                     staging_parent=self.t))
        with mock.patch.object(S, "mark_started", side_effect=RuntimeError("boom")), \
                self.assertLogs("msbot.update", "ERROR"):
            self.assertIsNone(S.on_application_ready(found=(self.root, "1.0.1"), data=self.data))
        with mock.patch.object(S.release, "data_root", side_effect=RuntimeError("no profile")), \
                self.assertLogs("msbot.update", "ERROR"):
            self.assertIsNone(S.on_application_ready(found=(self.root, "1.0.1")))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_readiness_from_source_does_nothing(self):
        self.assertIsNone(L.running_install())
        with mock.patch.object(S, "mark_started") as mark, self.assertNoLogs("msbot.update", "WARNING"):
            self.assertIsNone(S.on_application_ready())
        mark.assert_not_called()

    def test_readiness_that_cannot_be_recorded_reports_no_update(self):
        """mark_started refuses (here: another program holds the state lock): nothing is claimed, the version stays
        pending and the launcher decides at the next launch."""
        with mock.patch.object(S, "LOCK_WAIT_S", 0.1), S.state_lock(self.data), \
                self.assertLogs("msbot.update", "ERROR"):
            ready = S.on_application_ready(found=(self.root, "1.0.1"), data=self.data)
        self.assertEqual((ready.recorded, ready.updated_from), (False, None))
        self.assertEqual(self.read(), ("1.0.1", "1.0.0", "1.0.1"))

    def test_its_source_fetches_nothing(self):
        from msbot.update import source as SRC
        from msbot.update.errors import ManifestError
        with self.assertRaises(ManifestError):
            SRC.NoUpdateSource().read_manifest(1024)
        with self.assertRaises(PackageError):
            SRC.NoUpdateSource().open_package("MSFarmBot-1.0.2.zip")


class TestEndToEnd(ApplyCase):
    """apply -> the launcher's decision -> mark_started, and apply -> failed starts -> rollback -> withheld."""

    def setUp(self):
        not_running(self)
        super().setUp()

    def test_apply_flips_the_pointer_only_under_the_state_lock(self):
        """Review M2: apply's pointer flip is a compare-and-swap under the same lock; a lock that stays busy refuses
        the apply and removes the new version folder."""
        staged = self.stage()
        with mock.patch.object(S, "LOCK_WAIT_S", 0.1), S.state_lock(self.data):
            with self.assertRaisesRegex(ApplyError, "locked"):
                self.apply(staged)
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(self.staging_left(), [])

    def test_a_data_root_that_resolves_into_the_install_root_is_refused_by_apply_as_by_the_launcher(self):
        """Review M-4: the data root is a junction into the install folder (here a junction-like resolver; no junction
        is made). The launcher refuses every start of such an install, so apply must refuse too, before anything is
        extracted or the pointer is flipped (it checked the unresolved path before)."""
        staged = self.stage()
        inside = self.root / "user data"
        with resolving_into(self.data, inside):
            with self.assertRaises(L.LayoutError):
                S.choose_version(self.root, self.data, now=1.0)
            with self.assertRaisesRegex(ApplyError, "overlap"):
                self.apply(staged)
        self.assertEqual(L.read_state(self.root), L.InstallState("1.0.0"))
        self.assertEqual(self.versions(), ["1.0.0"])
        self.assertEqual(self.staging_left(), [])
        self.assertFalse(inside.exists())                                  # no record or lock made through it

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
