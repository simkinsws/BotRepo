"""Update recovery, end to end (Auto Update completion, 2026-12-09) - OFFLINE, in temporary folders only.

A fake one-folder build is packaged and signed with an EPHEMERAL CNG test key (tests.update_helpers; never the owner's
key, never the built-in key), verified, staged and applied to a scratch install (0.1.4 -> 0.1.5, the owner's version
decision). Then the REAL launcher (release_build/launcher.main, its watch of a pending version included) starts the
versions. Its process starter is replaced by short-lived child Python processes this test starts itself
(CHILD below): each stands in for one start of an installed version and runs the real start hook
(startup.on_application_start) and, when it gets that far, the real readiness hook (startup.on_application_ready),
then exits with a chosen code. No application, no window, no game, no input; the single-instance check is a fake and
the launcher's message box is recorded, never shown. The user's data folder is a temporary folder with settings,
profile and calibration files whose SHA-256 is compared before and after.

Scenarios (the owner's offline validation list): a successful update (through the after-update relaunch); a tampered
package refused; a download interruption; an installation failure; an early start-up failure; a late UI start-up
failure; a successful rollback (with the migration backup restored); settings, profiles and calibration preserved;
restart and rollback loops prevented."""
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot.update import apply as A
from msbot.update import migration as M
from msbot.update import startup as S
from msbot.update import updater as U
from msbot.update.errors import ApplyError, PackageError
from msbot.update.signature import CngEcdsaP256Verifier
from msbot.update.source import LocalFileSource
from release_build import launcher
from release_build import licenses as LIC
from release_build import package_update as P
from tests.update_helpers import distributable_build, record_every_gate

REPO = Path(__file__).resolve().parents[1]
OLD, NEW = "0.1.4", "0.1.5"
EXE = b"MZ 0.1.5 build"
BIG = bytes(range(256)) * 4_000

CHILD = textwrap.dedent('''
    """TEST CHILD of tests/test_update_recovery.py: one start of an installed version (no window, no input)."""
    import json, sys, time
    from pathlib import Path
    mode, root, data, version, staging, out = sys.argv[1:7]
    root, data = Path(root), Path(data)

    def done(code, **kw):
        Path(out).write_text(json.dumps({"mode": mode, "version": version, **kw}))
        sys.exit(code)

    if mode == "early":                  # fails before the start hook (a broken bundle, a failed start-up check)
        done(3)
    from msbot import install_layout as L
    from msbot.update import migration as M
    from msbot.update import startup as S
    S.on_application_start(found=(root, version), data=data, staging_parent=Path(staging))
    pending = L.read_state(root).pending
    if mode == "migrate-then-crash":     # changes a settings file the A6 way, then fails in its UI start-up
        M.backup_before_change(data, L.read_state(root).previous, version, "settings/config.json")
        (data / "settings" / "config.json").write_text('{"format": "changed by ' + version + '"}')
        done(1, pending=pending)
    if mode == "late":                   # Qt / WebEngine / the page failed: the start hook ran, readiness never came
        done(1, pending=pending)
    if mode == "close":                  # the user closed the window before it was ready
        done(0, pending=pending)
    if mode == "slow":                   # still starting when the launcher stops watching; then the user closes it
        time.sleep(1.5)
        done(0, pending=pending)
    if mode == "ready":                  # the page loaded, got the app state and its update.ready came back
        r = S.on_application_ready(found=(root, version), data=data)
        done(0, pending=pending, recorded=r.recorded, updated_from=r.updated_from)
    done(99)
''')
USER_FILES = {                                   # the user's data, as the app keeps it (names are examples)
    "settings/config.json": b'{"format": "settings v1", "hotkeys": {"stop": "F12"}}',
    "profiles/100040000.json": b'{"map": 100040000, "attack": "ctrl", "potion": "delete"}',
    "calibration/character_head.png": bytes(range(256)) * 3,
    "calibration/name_tag.png": b"\x89PNG name tag",
}


@unittest.skipUnless(sys.platform == "win32", "Windows CNG, the launcher and its message box are Windows only")
class RecoveryCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer = CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        for owner in (S, launcher):                     # never the real single-instance lock (the installed app may run)
            patcher = mock.patch.object(owner, "app_running", return_value=False)
            patcher.start(); self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name).resolve()
        # the new version's build, packaged and signed below
        self.build = self.t / "dist" / "MSFarmBot-app"
        (self.build / L.BUNDLE_DIR).mkdir(parents=True)
        (self.build / L.APP_EXE).write_bytes(EXE)
        (self.build / L.BUNDLE_DIR / "base_library.zip").write_bytes(BIG)
        (self.build / "THIRD_PARTY_NOTICES.txt").write_text("notices")
        notices = self.t / "notices"
        notices.mkdir()
        (notices / "LGPL-3.0.txt").write_bytes(b"lgpl text\n")
        LIC.copy_licences(self.build, notices)
        record_every_gate(self)                      # INV-46: the packager needs every decision and a distributable
        self.notices = notices                       # build (tests.update_helpers; the decisions file is not written)
        self.out = self.t / "update-out"
        # the installed 0.1.4 and the user's data
        self.root = self.t / "Programs" / "MS Farm Bot"
        (self.root / L.VERSIONS_DIR / OLD / L.BUNDLE_DIR).mkdir(parents=True)
        (self.root / L.VERSIONS_DIR / OLD / L.APP_EXE).write_bytes(b"MZ 0.1.4 build")
        L.write_state(self.root, L.InstallState(OLD))
        self.data = self.t / "LocalAppData" / "MS Farm Bot"
        for rel, content in USER_FILES.items():
            (self.data / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.data / rel).write_bytes(content)
        self.user_files = self.hashes()
        self.parent = self.t / "staging"
        self.parent.mkdir()
        self.child = self.t / "child_app.py"
        self.child.write_text(CHILD, encoding="utf-8")
        self.env = dict(os.environ, PYTHONPATH=str(REPO), MSBOT_OS_INPUT_TEST="0")
        self.started, self.procs, self.results = [], [], []
        self.addCleanup(self.reap)

    def reap(self):
        for p in self.procs:                     # every child ends by itself (no kill): wait for it
            p.wait(timeout=60)

    # ------------------------------------------------------------------------------------------------ helpers
    def hashes(self):
        """SHA-256 of every user file (the update's own folders in the data root excluded)."""
        out = {}
        for p in sorted(self.data.rglob("*")):
            rel = p.relative_to(self.data)
            if p.is_file() and rel.parts[0] not in M.RESERVED:
                out[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        return out

    def package(self, **kw):
        args = {"sign": self.signer.sign, "version": NEW, "min_version": OLD, "notices_dir": self.notices,
                "notes": "Release date: 2026-12-20\nImprovements\n- FIXTURE notes."}
        args.update(kw)
        distributable_build(self.build, args["version"])
        return P.build_update(self.build, self.out, **args)

    def updater(self, source=None, withheld=None):
        return U.Updater(OLD, source or LocalFileSource(self.out), self.trusted, self.parent,
                         withheld=S.failed_versions(self.data) if withheld is None else withheld)

    def quiet(self):
        return A.Quiesced(loop_stopped=True, keys_released=True, guard_ended=True)

    def install_update(self):
        """The running 0.1.4 installs 0.1.5 (the user confirmed): verify, stage, apply."""
        self.package()
        result = self.updater().run(lambda manifest: manifest.version == NEW)
        self.assertEqual(result.status, U.STAGED)
        with result.staged as staged:
            state = A.apply_update(staged, self.root, self.data, quiesced=self.quiet())
        self.assertEqual(state, L.InstallState(NEW, OLD, NEW))                 # pending its first start

    def launch(self, modes, argv=(), deadline_s=None):
        """launcher.main with the real watch; each start of a version runs CHILD in the next mode of modes[version].
        Waits for every child, returns (exit code, the recorded message box calls)."""
        queue = {v: list(m) for v, m in modes.items()}

        def popen(cmd, **kw):
            version = Path(cmd[0]).parent.name
            self.assertEqual(Path(cmd[0]), L.app_exe(self.root, version))
            mode = queue[version].pop(0)
            out = self.t / f"child-{len(self.started)}.json"
            self.started.append((version, mode))
            self.results.append(out)
            p = subprocess.Popen([sys.executable, str(self.child), mode, str(self.root), str(self.data), version,
                                  str(self.parent), str(out)], cwd=str(REPO), env=self.env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.procs.append(p)
            return p

        def watch(root, data, proc, decision, start):
            kw = {} if deadline_s is None else {"deadline_s": deadline_s}
            return launcher.watch_pending(root, data, proc, decision, start, **kw)
        with mock.patch.object(launcher, "_message") as msg, mock.patch.object(launcher, "WATCH_POLL_S", 0.05):
            rc = launcher.main(list(argv), root=self.root, popen=popen, data=self.data, watch=watch)
        self.reap()
        for k, (version, mode) in enumerate(self.started):
            if k < len(self.results) and mode != "slow":
                self.assertTrue(self.results[k].exists(), f"child {k} ({version}, {mode}) ran to its end")
        return rc, msg

    def result(self, k):
        return json.loads(self.results[k].read_text())

    def age_latest_launch(self, s):
        """As if the latest counted launch was `s` seconds ago (the start record uses the wall clock)."""
        _v, attempts, first, last = S._start_record(self.data)
        S._write(self.data, S.START_RECORD, {"format": S.START_FORMAT, "version": NEW, "attempts": attempts,
                                             "first": first - s, "last": last - s})

    def versions(self):
        return sorted(p.name for p in (self.root / L.VERSIONS_DIR).iterdir())

    def assert_data_kept(self):
        self.assertEqual(self.hashes(), self.user_files)
        self.assertFalse((self.data / M.BACKUP_DIR).exists() and any((self.data / M.BACKUP_DIR).iterdir()))

    def assert_rolled_back(self, msg):
        self.assertEqual(L.read_state(self.root), L.InstallState(OLD))
        self.assertEqual(S.failed_versions(self.data), {NEW})
        self.assertIsNone(S._start_record(self.data))
        msg.assert_called_once()
        text, icon = msg.call_args[0]
        self.assertIn(f"The update to version {NEW} did not finish starting", text)
        self.assertIn(f"went back to version {OLD}", text)
        self.assertIn("settings, profiles and calibration are kept", text)
        self.assertEqual(icon, launcher._MB_ICONWARNING)


class TestSuccess(RecoveryCase):
    def test_an_update_is_kept_once_the_new_version_is_ready(self):
        """The real relaunch path: the old app's process (a short child) ends, the launcher starts 0.1.5 and watches
        it until its readiness is recorded."""
        self.install_update()
        old = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"], cwd=str(self.t),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(old)
        rc, msg = self.launch({NEW: ["ready"]}, argv=[launcher.AFTER_UPDATE, str(old.pid)])
        self.assertEqual(rc, 0)
        self.assertIsNotNone(old.poll())                                     # it waited for the old app to end
        self.assertEqual(self.started, [(NEW, "ready")])
        r = self.result(0)
        self.assertEqual((r["pending"], r["recorded"], r["updated_from"]), (NEW, True, OLD))
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD))    # proven; 0.1.4 kept as previous
        self.assertEqual(self.versions(), [OLD, NEW])
        self.assertIsNone(S._start_record(self.data))
        self.assertEqual(S.failed_versions(self.data), set())
        msg.assert_not_called()
        self.assert_data_kept()
        # the next start is a plain one: no count, no watch
        rc, msg = self.launch({NEW: ["close"]})
        self.assertEqual((rc, self.started[-1], L.read_state(self.root)), (0, (NEW, "close"), L.InstallState(NEW, OLD)))
        self.assertIsNone(S._start_record(self.data))

    def test_a_transient_start_failure_then_readiness_keeps_the_update(self):
        self.install_update()
        rc, msg = self.launch({NEW: ["late", "ready"]})
        self.assertEqual((rc, self.started), (0, [(NEW, "late"), (NEW, "ready")]))
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD))
        msg.assert_not_called()
        self.assert_data_kept()

    def test_a_window_closed_before_readiness_is_not_restarted_and_the_update_survives(self):
        self.install_update()
        rc, msg = self.launch({NEW: ["close"]})
        self.assertEqual((rc, self.started), (0, [(NEW, "close")]))
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD, NEW))   # still pending: not proven
        self.assertEqual(S._start_record(self.data)[:2], (NEW, 1))
        msg.assert_not_called()
        rc, msg = self.launch({NEW: ["ready"]})                               # the user starts it again
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD))
        msg.assert_not_called()

    def test_interrupted_starts_reopened_11_minutes_and_a_day_later_are_kept(self):
        """Owner decision (2026-12-09): elapsed time never rolls back. The first start is closed before it is ready,
        MS Farm Bot is opened again 11 minutes later and closed early again (2 counted launches), then opened a day
        later: counted, not rolled back, and the version gets ready."""
        self.install_update()
        rc, msg = self.launch({NEW: ["close"]})
        self.assertEqual(S._start_record(self.data)[:2], (NEW, 1))
        self.age_latest_launch(S.START_DEADLINE_S + 60)
        rc, msg = self.launch({NEW: ["close"]})
        self.assertEqual(S._start_record(self.data)[:2], (NEW, 2))
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD, NEW))
        msg.assert_not_called()
        self.age_latest_launch(86_400.0)
        rc, msg = self.launch({NEW: ["ready"]})
        self.assertEqual((rc, self.started[-1]), (0, (NEW, "ready")))
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD))
        self.assertEqual(S.failed_versions(self.data), set())
        msg.assert_not_called()
        self.assert_data_kept()


class TestRollback(RecoveryCase):
    def test_an_early_start_failure_is_retried_then_rolled_back(self):
        self.install_update()
        rc, msg = self.launch({NEW: ["early"] * S.MAX_START_ATTEMPTS, OLD: ["ready"]})
        self.assertEqual(rc, 0)
        self.assertEqual(self.started, [(NEW, "early")] * S.MAX_START_ATTEMPTS + [(OLD, "ready")])
        self.assert_rolled_back(msg)
        self.assertEqual(self.versions(), [OLD])                          # 0.1.4's readiness removed the failed folder
        self.assert_data_kept()

    def test_a_late_ui_start_failure_is_rolled_back(self):
        """THE gap this change closes: each start ran the start hook (Python started, the version looked "started")
        but never reached readiness. Before 0.1.4 the first such start was recorded as proven: no rollback."""
        self.install_update()
        rc, msg = self.launch({NEW: ["late"] * S.MAX_START_ATTEMPTS, OLD: ["ready"]})
        self.assertEqual(rc, 0)
        self.assertEqual(self.started, [(NEW, "late")] * S.MAX_START_ATTEMPTS + [(OLD, "ready")])
        for k in range(S.MAX_START_ATTEMPTS):
            self.assertEqual(self.result(k)["pending"], NEW)                   # the start hook proved nothing
        self.assert_rolled_back(msg)
        self.assertEqual(self.versions(), [OLD])
        self.assert_data_kept()

    def test_the_rollback_restores_a_changed_settings_file(self):
        self.install_update()
        rc, msg = self.launch({NEW: ["migrate-then-crash", "late", "late"], OLD: ["ready"]})
        self.assertEqual(rc, 0)
        self.assert_rolled_back(msg)
        self.assertEqual((self.data / "settings" / "config.json").read_bytes(), USER_FILES["settings/config.json"])
        self.assert_data_kept()

    def test_a_hang_is_left_to_the_next_launch(self):
        """Still starting at the watch's deadline: the launcher stops watching, ends nothing, starts nothing and rolls
        nothing back. The next launch, a day later, counts again (owner decision 2026-12-09: elapsed time never rolls
        back); only the count rolls back."""
        self.install_update()
        rc, msg = self.launch({NEW: ["slow"]}, deadline_s=0.3)
        self.assertEqual((rc, self.started), (0, [(NEW, "slow")]))
        msg.assert_not_called()
        self.assertEqual(L.read_state(self.root), L.InstallState(NEW, OLD, NEW))
        self.assertEqual(S._start_record(self.data)[:2], (NEW, 1))
        self.age_latest_launch(86_400.0)
        rc, msg = self.launch({NEW: ["late", "late"], OLD: ["close"]})
        self.assertEqual(self.started[1:], [(NEW, "late"), (NEW, "late"), (OLD, "close")])
        self.assert_rolled_back(msg)
        self.assert_data_kept()


class TestNoLoops(RecoveryCase):
    def roll_back(self):
        self.install_update()
        _rc, msg = self.launch({NEW: ["late"] * S.MAX_START_ATTEMPTS, OLD: ["ready"]})
        self.assert_rolled_back(msg)

    def test_after_a_rollback_every_launch_is_plain_and_the_failed_version_is_withheld(self):
        self.roll_back()
        n = len(self.started)
        for _ in range(3):
            rc, msg = self.launch({OLD: ["close"]})
            self.assertEqual(rc, 0)
            msg.assert_not_called()                                           # the notice is not repeated
        self.assertEqual(self.started[n:], [(OLD, "close")] * 3)                # one start each: no watch, no retry
        self.assertIsNone(S._start_record(self.data))
        self.assertEqual(L.read_state(self.root), L.InstallState(OLD))
        self.assertEqual(self.updater().check().status, U.UP_TO_DATE)         # not offered again
        staged = self.updater(withheld=set()).run(lambda m: True).staged      # even when staged by another path
        with staged:
            with self.assertRaisesRegex(ApplyError, "rolled back"):
                A.apply_update(staged, self.root, self.data, quiesced=self.quiet())
        self.assertEqual(L.read_state(self.root), L.InstallState(OLD))
        self.assert_data_kept()

    def test_a_newer_version_is_offered_again_after_a_rollback(self):
        self.roll_back()
        for p in self.out.iterdir():
            p.unlink()
        self.package(version="0.1.6")
        self.assertEqual(self.updater().check().status, U.AVAILABLE)

    def test_an_unwritable_start_record_rolls_back_at_once_and_never_starts_the_new_version(self):
        """Review m-3 (renamed: it never reaches the watch's bound). When the start attempt cannot be recorded, an
        unbounded number of uncounted starts is never risked: the launch rolls back before the new version starts.
        (The watch's own bound, MAX_START_ATTEMPTS + 1 starts per launcher, is tested in
        tests/test_update_launcher.TestWatchPending.)"""
        self.install_update()
        with mock.patch.object(S, "_write", side_effect=OSError(13, "denied")):
            with self.assertLogs("msbot.update", "ERROR"):
                rc, msg = self.launch({NEW: ["late"] * 5, OLD: ["close"] * 5})
        self.assertEqual(rc, 0)
        self.assertEqual(self.started, [(OLD, "close")])
        self.assertEqual(L.read_state(self.root), L.InstallState(OLD))
        msg.assert_called_once()
        self.assert_data_kept()


class TestRefusedBeforeInstall(RecoveryCase):
    """Nothing is installed, the launcher keeps starting 0.1.4 plainly, the user's data is untouched."""

    def assert_nothing_installed(self):
        self.assertEqual(L.read_state(self.root), L.InstallState(OLD))
        self.assertEqual(self.versions(), [OLD])
        self.assertEqual(list(self.parent.iterdir()), [])                  # no staging left
        rc, msg = self.launch({OLD: ["close"]})
        self.assertEqual((rc, self.started[-1]), (0, (OLD, "close")))
        msg.assert_not_called()
        self.assert_data_kept()

    def test_a_tampered_package_is_refused(self):
        files = self.package()
        raw = bytearray(files.package.read_bytes())
        raw[len(raw) // 2] ^= 0x01                                         # same size, one bit changed
        files.package.write_bytes(bytes(raw))
        with self.assertRaises(PackageError):
            self.updater().run(lambda m: True)
        self.assert_nothing_installed()

    def test_an_interrupted_download_is_removed(self):
        files = self.package()
        body = files.package.read_bytes()

        class Cut(io.BytesIO):
            def read(self, n=-1):
                if self.tell() >= len(body) // 2:
                    raise OSError("connection lost")
                return super().read(n)

        class Source(LocalFileSource):
            def open_package(self, name):
                return Cut(body)

        with self.assertRaises(PackageError):
            self.updater(source=Source(self.out)).run(lambda m: True)
        self.assert_nothing_installed()

    def test_an_installation_failure_leaves_the_installed_version(self):
        self.package()
        real, calls = A._copy_entry, []

        def failing(*a):
            calls.append(1)
            if len(calls) == 2:
                raise OSError(28, "disk full")
            return real(*a)
        result = self.updater().run(lambda m: True)
        with result.staged as staged, mock.patch.object(A, "_copy_entry", failing):
            with self.assertRaises(ApplyError):
                A.apply_update(staged, self.root, self.data, quiesced=self.quiet())
        self.assert_nothing_installed()


if __name__ == "__main__":
    unittest.main()
