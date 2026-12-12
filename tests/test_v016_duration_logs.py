"""0.1.6 D-1 / D-2 / D-3 (owner decisions, 2026-12-12): the Smart Patrol session length (1-300 whole minutes, the
presets), THE detailed-diagnostics rule and its saved choice, the standard run folders and their retention, the
detailed caps scaled by the length, the events log and msbot.log's periodic-line filter. Offline: no game, no input,
no window. The closed-loop runs (standard / detailed) are in test_smart_patrol_app_run_input; the panel's Start and the
bridge's refusal while running in test_f13_app_wiring; the bridge's arguments in test_command_bridge."""
import json
import logging
import logging.handlers
import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from msbot import diagnostics as D
from msbot import release as R
from msbot.account import entitlement as E
from msbot.config import OWN_APP_KEYS, ConfigStore
from msbot.farm import lab_verification as LV
from msbot.settings_model import SPEC
from msbot.smart_patrol import app_config as AC
from msbot.smart_patrol import app_run as AR

MIB = 2**20
REL, DEV = {"MSBOT_RELEASE": "1"}, {"MSBOT_RELEASE": "0"}


def tmpdir(test):
    d = Path(tempfile.mkdtemp()); test.addCleanup(shutil.rmtree, d, True)
    return d


def record(msg, level=logging.INFO, name="msbot.test", args=()):
    return logging.LogRecord(name, level, __file__, 1, msg, args, None)


# ------------------------------------------------------------------------------------------------------------ D-1
class TestDuration(unittest.TestCase):
    def test_bounds_presets_and_no_unlimited_mode(self):
        self.assertEqual((AC.MIN_SECONDS, AC.DEFAULT_SECONDS, AC.MAX_SECONDS), (60.0, 300.0, 18000.0))
        self.assertEqual(AC.PRESET_MINUTES, (15, 30, 60, 120, 180, 240, 300))
        ok, default = SPEC["sp_minutes"]
        self.assertEqual(default, 5)                                        # the 5-minute default is kept
        for v in (1, 5, 15, 255, 300):
            self.assertTrue(ok(v), v)
        for v in (0, -1, 301, 100000, 2.5, 15.0, True, None, "15", float("inf")):   # no unlimited / 0 / decimals
            self.assertFalse(ok(v), v)
        self.assertTrue(all(ok(m) for m in AC.PRESET_MINUTES))

    def test_the_confirmation_reads_long_lengths_in_hours(self):
        for s, want in ((60, "1 minute"), (300, "5 minutes"), (3540, "59 minutes"), (3600, "1 h"), (7200, "2 h"),
                        (15300, "4 h 15 min"), (18000, "5 h"), (90, "1.5 minutes")):
            self.assertEqual(AC.duration_text(s), want, s)


# ------------------------------------------------------------------------------------------------------------ D-2
class TestDetailedRule(unittest.TestCase):
    """THE rule, in its order: the saved choice, a development checkout, an administrator account, otherwise off."""

    def test_the_order(self):
        rule = R.detailed_diagnostics
        self.assertEqual(rule(False, True, env=DEV, frozen=False), (False, "your setting"))   # 1. the choice wins
        self.assertEqual(rule(True, False, env=REL, frozen=True), (True, "your setting"))
        self.assertEqual(rule(None, None, env=DEV, frozen=False), (True, "development checkout"))   # 2.
        self.assertEqual(rule(None, False, env=DEV, frozen=False), (True, "development checkout"))
        self.assertEqual(rule(None, True, env=REL, frozen=False), (True, "administrator account"))  # 3.
        self.assertEqual(rule(None, True, env=DEV, frozen=True), (True, "administrator account"))   # frozen = release
        for admin in (None, False, "admin", 1):                                                     # 4. unknown = off
            self.assertEqual(rule(None, admin, env=REL, frozen=False), (False, "standard (default)"), admin)

    def test_the_saved_choice_needs_its_consent_and_survives_the_controllers_save(self):
        self.assertIn(R.DETAILED_KEY, OWN_APP_KEYS)
        st = ConfigStore(tmpdir(self))
        self.assertIsNone(R.load_detailed(st))                              # never chosen
        R.save_detailed(st, True)
        saved = json.loads((st.root / "config.json").read_text(encoding="utf-8"))[R.DETAILED_KEY]
        self.assertEqual((saved["on"], saved["consent"]), (True, R.DETAILED_CONSENT))
        self.assertIs(R.load_detailed(st), True)
        st.save_app({"window_title": "MapleStory", R.DETAILED_KEY: {"on": False}})   # a stale controller copy
        self.assertIs(R.load_detailed(st), True)                            # ... never undoes it
        R.save_detailed(st, False)
        self.assertIs(R.load_detailed(st), False)
        for bad in ({"on": True}, {"on": True, "consent": " "}, {"on": "maybe"}, True, "on", [1]):
            st.set_app_value(R.DETAILED_KEY, bad)
            with self.assertLogs("msbot.release", "WARNING"):
                self.assertIsNone(R.load_detailed(st), bad)                 # on without consent: the default applies
        for bad in (None, 1, "on"):
            with self.assertRaises(ValueError):
                R.save_detailed(st, bad)
        broken = types.SimpleNamespace(load_app=mock.Mock(side_effect=OSError("locked")))
        with self.assertLogs("msbot.release", "WARNING"):
            self.assertIsNone(R.load_detailed(broken))                      # never raises

    def test_the_administrator_is_the_lab_verifications_own_account_rule(self):
        self.addCleanup(LV.set_account, None)
        facts = dict(signed_in=True, verified=True, role="admin", trial_started=None, server_now=None, check_age=1.0,
                     check_failed=False, running=True)
        cases = ((None, False), (lambda: E.Facts(**facts), True),
                 (lambda: E.Facts(**{**facts, "role": "user"}), False),
                 (lambda: E.Facts(**{**facts, "signed_in": False}), False),
                 (lambda: E.Facts(**{**facts, "check_failed": True}), False),      # new access: a fresh check needed
                 (lambda: E.Facts(**{**facts, "check_age": E.FRESH_S + 1}), False),
                 (lambda: "not facts", False), (mock.Mock(side_effect=RuntimeError("down")), False))
        for provider, want in cases:
            LV.set_account(provider)
            self.assertIs(LV.admin_account(), want, provider)

    def test_a_run_without_a_decision_uses_the_rule(self):
        args = (lambda: None, None, "100040000", None)
        with mock.patch.dict(os.environ, REL):
            self.assertIs(AR.SmartPatrolRun(*args).detailed, False)         # release, no admin given: standard
            self.assertIs(AR.SmartPatrolRun(*args, detailed=True).detailed, True)
        with mock.patch.dict(os.environ, DEV):
            self.assertIs(AR.SmartPatrolRun(*args).detailed, True)
            self.assertIs(AR.SmartPatrolRun(*args, detailed=False).detailed, False)


# ------------------------------------------------------------------------------------------------------------ D-3
def standard(root, name, extra=b"x" * 10):
    d = root / name; d.mkdir()
    (d / AR.STANDARD_MARK).write_text(AR.STANDARD_MARK_TEXT, encoding="utf-8")
    (d / "summary.json").write_bytes(extra)
    return d


class TestStandardRuns(unittest.TestCase):
    def test_a_new_standard_folder_is_marked_first(self):
        root = tmpdir(self)
        d = AR._new_standard_dir(root)
        self.assertTrue(d.name.startswith("run_")); self.assertIsNotNone(AR._standard_stamp(d.name))
        self.assertEqual([p.name for p in d.iterdir()], [AR.STANDARD_MARK])
        self.assertEqual(AR.standard_run_size(d), (d / AR.STANDARD_MARK).stat().st_size)
        self.assertEqual((d / AR.STANDARD_MARK).read_text(encoding="utf-8"), AR.STANDARD_MARK_TEXT)
        self.assertNotEqual(AR._new_standard_dir(root), d)                 # the same second: another folder

    def test_retention_keeps_the_newest_30_including_the_new_one(self):
        root = tmpdir(self)
        names = [f"run_20261201-1200{i:02d}" for i in range(35)]
        for n in names:
            standard(root, n)
        standard(root, "run_20261201-120034_2")                             # same second, a later one
        gone = AR.prune_standard_runs(root)
        left = sorted(p.name for p in root.iterdir())
        self.assertEqual(len(left), AR.STANDARD_KEEP - 1)                   # room for the new run
        self.assertEqual(set(gone), set(names[:7]))                         # the oldest
        self.assertIn("run_20261201-120034_2", left); self.assertIn("run_20261201-120034", left)
        self.assertEqual(AR.prune_standard_runs(root), [])                  # nothing more to do

    def test_retention_keeps_the_total_within_its_byte_bound(self):
        root = tmpdir(self)
        for i in range(10):
            standard(root, f"run_20261201-1200{i:02d}", b"x" * MIB)         # ~1 MiB each
        total = AR.STANDARD_MAX_BYTES + 4 * (MIB + 200)
        gone = AR.prune_standard_runs(root, total=total)
        left = sorted(p.name for p in root.iterdir())
        self.assertEqual(left, [f"run_20261201-1200{i:02d}" for i in range(6, 10)])   # the newest that fit
        self.assertEqual(len(gone), 6)
        used = sum(AR.standard_run_size(root / n) for n in left) + AR.STANDARD_MAX_BYTES
        self.assertLessEqual(used, total)
        self.assertEqual((AR.STANDARD_KEEP, AR.STANDARD_TOTAL_CAP), (30, 64 * MIB))
        self.assertLessEqual(AR.STANDARD_MAX_BYTES, 3 * MIB + 4096)

    def test_retention_never_touches_anything_else(self):
        """Only real folders named run_<ts>[_n] holding the exact marker and nothing but the standard files: never a
        detailed session_ folder, a folder without (or with another) marker, extra or foreign files, a subfolder, a
        wrongly named folder, a plain file, a link or a junction (nor what it points to)."""
        root = tmpdir(self); outside = tmpdir(self)
        keep = {}
        keep["detailed"] = standard(root, "session_20200101-000000")
        keep["unmarked"] = root / "run_20200101-000001"; keep["unmarked"].mkdir()
        (keep["unmarked"] / "summary.json").write_text("{}", encoding="utf-8")
        d = keep["other_text"] = standard(root, "run_20200101-000002")
        (d / AR.STANDARD_MARK).write_text("changed by the user\n", encoding="utf-8")
        d = keep["foreign_file"] = standard(root, "run_20200101-000003"); (d / "notes.txt").write_text("mine")
        d = keep["subfolder"] = standard(root, "run_20200101-000004"); (d / "rb8").mkdir()
        d = keep["mark_is_a_folder"] = root / "run_20200101-000005"; d.mkdir(); (d / AR.STANDARD_MARK).mkdir()
        keep["wrong_name"] = standard(root, "run_2020-01-01")
        keep["prefix_only"] = standard(root, "run_20200101-000006_extra")
        keep["plain_file"] = root / "run_20200101-000007"; keep["plain_file"].write_text("x")
        target = standard(outside, "run_20200101-000008")                  # a real standard folder elsewhere
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(root / "run_20200101-000009"))
            keep["junction"] = root / "run_20200101-000009"
        except (ImportError, AttributeError, OSError):
            pass
        try:
            os.symlink(target, root / "run_20200101-000010", target_is_directory=True)
            keep["symlink"] = root / "run_20200101-000010"
        except (OSError, NotImplementedError):
            pass
        for p in keep.values():
            self.assertIsNone(AR.standard_run_size(p), p)
        before = sorted(str(p) for p in root.rglob("*")) + sorted(str(p) for p in outside.rglob("*"))
        self.assertEqual(AR.prune_standard_runs(root, keep=1, total=0), [])  # keep nothing - still nothing deleted
        after = sorted(str(p) for p in root.rglob("*")) + sorted(str(p) for p in outside.rglob("*"))
        self.assertEqual(after, before)
        self.assertTrue((target / AR.STANDARD_MARK).is_file())
        if os.name == "nt":
            self.assertIn("junction", keep)                                 # the junction case really ran
        self.assertEqual(AR.prune_standard_runs(root / "missing"), [])

    def test_a_standard_run_never_refuses_for_the_folders_size(self):
        root = tmpdir(self)
        (root / "session_old").mkdir(); (root / "session_old" / "session.jsonl").write_bytes(b"x" * 1000)
        with mock.patch.object(AR, "RUNS_TOTAL_CAP", 10):
            self.assertFalse(AR.evidence_room(root, detailed=True, seconds=60)[0])
            self.assertEqual(AR.evidence_room(root, detailed=False, seconds=60), (True, ""))
        free = AR.MIN_FREE_BYTES + AR.STANDARD_MAX_BYTES
        with mock.patch.object(AR.shutil, "disk_usage", return_value=types.SimpleNamespace(free=free)):
            self.assertEqual(AR.evidence_room(root, detailed=False), (True, ""))
            ok, why = AR.evidence_room(root, detailed=True, seconds=18000)  # the free-disk floor applies to both
        self.assertFalse(ok); self.assertIn("free disk space", why)
        with mock.patch.object(AR.shutil, "disk_usage", return_value=types.SimpleNamespace(free=free - 1)):
            ok, why = AR.evidence_room(root, detailed=False)
        self.assertFalse(ok); self.assertIn("free disk space", why)
        with mock.patch.object(AR.shutil, "disk_usage", side_effect=OSError("device not ready")):
            self.assertFalse(AR.evidence_room(root, detailed=False)[0])     # fail closed


class TestDetailedCaps(unittest.TestCase):
    def test_the_caps_scale_with_the_length_up_to_300_minutes(self):
        low = dict(session_log=AR.SESSION_LOG_CAP, rb8_log=AR.RB8_LOG_CAP, rb8_metrics=AR.RB8_METRICS_CAP)
        for s in (None, 0, 60, 300, 2400, -5):
            self.assertEqual(AR.detailed_caps(s), low, s)                   # today's caps are the minimums
        self.assertEqual(AR.detailed_max_bytes(None), AR.SESSION_MAX_BYTES)
        top = dict(session_log=300 * MIB, rb8_log=int(300 * 160 * 2**10), rb8_metrics=75 * MIB)
        self.assertEqual(AR.detailed_caps(18000), top)
        for s in (18001, 36000, 1e12, float("inf"), float("nan"), "x"):
            self.assertEqual(AR.detailed_caps(s), top, s)                   # bounded at 300 minutes
        two_h = AR.detailed_caps(7200)
        self.assertEqual(two_h["session_log"], 120 * MIB); self.assertEqual(two_h["rb8_metrics"], 32 * MIB)
        worst = AR.detailed_max_bytes(18000)
        self.assertEqual(worst, 300 * MIB + int(300 * 160 * 2**10) + 75 * MIB + AR.SUMMARY_RESERVE)   # ~423 MiB
        self.assertLess(worst, AR.RUNS_TOTAL_CAP)


class TestEventsLog(unittest.TestCase):
    def test_what_goes_to_events_log(self):
        yes = (record("a warning", logging.WARNING), record("boom", logging.ERROR, "msbot.ui"),
               record("HP potion worked", name="msbot.farm"), record("%s potion: key %s sent at", args=("HP", "delete"),
                                                                     name="msbot.farm"),
               record("session statistics (60 s): EXP +10", name="msbot.ui.dashboard_commands"),
               record("CAPTURE_RECOGNITION FAILED window gone", logging.WARNING, "msbot.engine"),
               record("HP_RECOGNITION FAILED x", logging.ERROR, "msbot.engine"))   # an ERROR is never periodic
        no = (record("an info line"), record("attack burst", name="msbot.farm"), record("debug", logging.DEBUG),
              record("POLL_STATS last 5.0s: polls 150"), record("HP_RECOGNITION NOT_FOUND ", logging.WARNING),
              record("MONSTERS_RECOGNITION OK 3"), record("VISION_STATS last 5.0s", logging.WARNING),
              record("potion worked", logging.DEBUG, "msbot.farm"))
        for r in yes:
            self.assertTrue(AR.events_line(r), r.msg)
        for r in no:
            self.assertFalse(AR.events_line(r), r.msg)

    def test_one_byte_cap_and_the_runs_own_notes(self):
        p = tmpdir(self) / AR.EVENTS_LOG
        h = AR._EventsLog(p, cap=600)
        lg = logging.getLogger("msbot.test_v016_events"); lg.setLevel(logging.INFO); lg.propagate = False
        lg.addHandler(h); self.addCleanup(lg.removeHandler, h)
        h.note("started")
        lg.info("routine")                                                  # filtered
        lg.warning("first warning")
        for i in range(50):
            lg.warning("filler %d %s", i, "x" * 20)
        h.note("stopped: never past the cap")
        self.assertTrue(h.truncated.startswith("byte cap 600"))
        h.close(); h.close()                                                # idempotent
        text = p.read_text(encoding="utf-8")
        self.assertIn("run: started", text); self.assertIn("first warning", text); self.assertNotIn("routine", text)
        self.assertEqual(text.count('"truncated"'), 1)
        self.assertLessEqual(len(text.encode("utf-8")), 600 + 200)          # + the one truncation line


class TestMsbotLogFilter(unittest.TestCase):
    def setUp(self):
        self.addCleanup(D.set_detailed_log, D.detailed_log())

    def test_standard_mode_drops_only_the_periodic_lines(self):
        f = D.PeriodicFilter()
        periodic = (record("POLL_STATS last 5.0s"), record("VISION_STATS last 5.0s"), record("MONSTER_STATS last 5.0s"),
                    record("CHARACTER_RECOGNITION OK "), record("HP_RECOGNITION NOT_FOUND ", logging.WARNING),
                    record("MP_RECOGNITION OK "), record("MARKER_RECOGNITION FAILED x", logging.WARNING),
                    record("MINIMAP_RECOGNITION OK "), record("MONSTERS_RECOGNITION OK 2"))
        kept = (record("CAPTURE_RECOGNITION FAILED window gone", logging.WARNING),     # the capture's own state
                record("HP_RECOGNITION FAILED", logging.ERROR), record("POLL_STATS broke", logging.ERROR),
                record("POLL_STATS boom", logging.CRITICAL), record("smart patrol run stopped: HP 20% below 30%"),
                record("SAFETY CHECKS DELAYED", logging.WARNING), record("LIE DETECTOR on screen", logging.ERROR),
                record("an ordinary line"), record("x POLL_STATS not at the start"))
        D.set_detailed_log(False)
        for r in periodic:
            self.assertFalse(f.filter(r), r.msg)
        for r in kept:
            self.assertTrue(f.filter(r), r.msg)
        D.set_detailed_log(True)
        for r in periodic + kept:
            self.assertTrue(f.filter(r), r.msg)                             # detailed: every line, as before

    def test_setup_logging_filters_the_file_only_and_starts_from_the_configuration(self):
        for env, want in ((DEV, True), (REL, False)):
            with self.subTest(env=env):
                d = tmpdir(self)
                lg = logging.Logger("msbot-v016-test")
                with mock.patch.dict(os.environ, env), mock.patch.object(D.logging, "getLogger", return_value=lg):
                    D.set_detailed_log(not want)
                    D.setup_logging(d)
                for h in lg.handlers:
                    self.addCleanup(h.close)
                self.assertIs(D.detailed_log(), want)
                files = [h for h in lg.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
                others = [h for h in lg.handlers if h not in files]
                self.assertEqual(len(files), 1); self.assertEqual((files[0].maxBytes, files[0].backupCount), (2_000_000, 3))
                self.assertTrue(any(isinstance(x, D.PeriodicFilter) for x in files[0].filters))
                self.assertTrue(others and not any(o.filters for o in others))   # the UI log panel: unfiltered


if __name__ == "__main__":
    unittest.main()
