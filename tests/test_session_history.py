"""Local session history (msbot.session_history, 2026-12-13). Its hook: tests/test_session_history_hook.py.

Synthetic fixtures only: a temporary folder, stand-in DashboardSnapshot / FarmStatus objects. No game, no input, no
frame. Start / end, every status (the runs' own stop texts), interrupted runs (reader and next start), the bound and the
atomic compaction, corrupt and partial lines, unknown fields kept, incomplete figures (range / at least / unknown: None
plus a reason, never 0), a failed write or read never raising, totals."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from msbot import dashboard_stats as ds
from msbot import session_history as SH
from tests.test_dashboard_stats import FakeReader

ROOT = Path(__file__).resolve().parent.parent
T0 = 1_797_148_800.0          # 2026-12-13T08:00:00Z


def dash(exact=None, lo=None, hi=None, unknown=False, per_hour=None, ph=(None, None), levels=None, levels_min=0,
         level=None, note=None):
    """A stand-in DashboardSnapshot: only the fields the history reads."""
    rng = None if lo is None else (lo, hi)
    return NS(exp_gained=exact, exp_gained_range=rng, unknown=unknown, exp_per_hour=per_hour,
              exp_per_hour_range=None if lo is None else ph, levels_gained=levels, levels_gained_min=levels_min,
              level=level, unresolved=note)


def run(attacks=7, hp=2, mp=0, running=False, reason=None):
    return NS(attacks=attacks, hp_potions=hp, mp_potions=mp, running=running, stopped_reason=reason)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = SH.path_for(self.tmp.name)

    def hist(self, **kw):
        return SH.SessionHistory(self.path, version="9.9.9", **kw)

    def lines(self):
        return [json.loads(ln) for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]


# ------------------------------------------------------------------------------------------ the record
class TestStartAndEnd(Base):
    def test_a_run_is_one_record_from_its_start_line_to_its_end_line(self):
        h = self.hist()
        rid = h.begin(now=100.0, wall=T0, mode="smart_patrol", map_id="100040000", log_mode="standard",
                      run_folder=Path(self.tmp.name) / "smart_patrol_runs" / "run_20261213-1", name="The Forest")
        self.assertEqual(h.open_id, rid)
        start, = self.lines()
        self.assertEqual((start["status"], start["id"], start["schema"]), (SH.RUNNING, rid, SH.SCHEMA))
        self.assertIsNone(start["ended_at"]); self.assertIsNone(start["duration_s"]); self.assertIsNone(start["stats"])
        self.assertIn("ended_at", start["unknown"]); self.assertIn("stats", start["unknown"])
        self.assertTrue(h.end("session time limit 300 s", dash(exact=1200, lo=1200, hi=1200, per_hour=14400.0,
                                                                ph=(14400.0, 14400.0), levels=1, levels_min=1, level=31),
                              run(attacks=40, hp=3, mp=1), now=400.5, wall=T0 + 300.5))
        self.assertIsNone(h.open_id)
        self.assertFalse(h.end("again", now=500.0))                          # idempotent: no run open
        rec, = h.load()[0]
        self.assertEqual(len(self.lines()), 2)
        self.assertEqual(rec["id"], rid)
        self.assertEqual(rec["status"], SH.COMPLETED)
        self.assertEqual(rec["end_reason"], "session time limit 300 s")
        self.assertEqual((rec["app_version"], rec["mode"], rec["map_id"], rec["map_name"]),
                         ("9.9.9", "smart_patrol", "100040000", "The Forest"))
        self.assertEqual((rec["log_mode"], rec["run_folder"]), ("standard", "run_20261213-1"))   # the name, no path
        self.assertEqual((rec["duration_s"], rec["duration_min_s"]), (300.5, 300.5))              # the monotonic clock
        self.assertEqual(rec["started_at"], "2026-12-13T08:00:00+00:00")
        self.assertTrue(rec["started_local"].startswith("2026-12-13T"))
        self.assertRegex(rec["started_local"], r"[+-]\d\d:\d\d$")                                  # the local offset
        self.assertEqual(rec["ended_at"], "2026-12-13T08:05:00+00:00")
        self.assertEqual(rec["last_seen_at"], rec["ended_at"])
        s = rec["stats"]
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["exp_gained_min"], s["exp_gained_max"]),
                         ("exact", 1200, 1200, 1200))
        self.assertEqual((s["exp_per_hour"], s["levels_gained"], s["levels_gained_min"], s["level"]),
                         (14400.0, 1, 1, 31))
        self.assertEqual((s["attack_bursts"], s["hp_potions"], s["mp_potions"]), (40, 3, 1))
        self.assertEqual((s["scope"], s["final"]), ("run", True))
        self.assertEqual(rec["unknown"], {})                                 # every figure known: no reason needed

    def test_progress_lines_carry_the_figures_so_far_and_the_reader_takes_the_last_line(self):
        h = self.hist()
        h.begin(now=0.0, wall=T0)
        self.assertTrue(h.progress(dash(exact=100, lo=100, hi=100, per_hour=6000.0, ph=(6000.0, 6000.0)), run(),
                                   now=60.0, wall=T0 + 60))
        rec, = h.load()[0]
        self.assertEqual((rec["status"], rec["duration_min_s"], rec["stats"]["final"]), (SH.RUNNING, 60.0, False))
        self.assertEqual(rec["last_seen_at"], "2026-12-13T08:01:00+00:00")
        h.end("stopped by user (STOP FARM)", dash(exact=150, lo=150, hi=150), run(), now=90.0, wall=T0 + 90)
        rec, = h.load()[0]
        self.assertEqual((rec["status"], rec["stats"]["exp_gained"]), (SH.STOPPED_BY_USER, 150))
        self.assertFalse(h.progress(now=100.0))                              # no run open: nothing written
        self.assertEqual(len(self.lines()), 3)

    def test_the_map_name_comes_from_the_catalog_or_stays_unknown(self):
        h = self.hist()
        h.begin(now=0.0, wall=T0, map_id="123456789")                       # no such map in the name catalog
        h.end("character lost", now=1.0, wall=T0 + 1)
        rec, = h.load()[0]
        self.assertIsNone(rec["map_name"]); self.assertIn("map_name", rec["unknown"])
        if (ROOT / "geometry_catalog" / "map_names.json").is_file():
            self.assertIn("Ellinia", SH.map_name("100040000"))
        h.begin(now=2.0, wall=T0 + 2)                                        # a run that names no map
        h.end("character lost", now=3.0, wall=T0 + 3)
        rec = h.load()[0][-1]
        self.assertIsNone(rec["map_id"]); self.assertIn("map_id", rec["unknown"])

    def test_a_dashboard_reset_during_the_run_marks_the_figures_since_it(self):
        h = self.hist()
        h.begin(now=0.0, wall=T0)
        self.assertTrue(h.mark_reset(T0 + 30))
        h.end("session time limit 60 s", dash(exact=10, lo=10, hi=10), run(), now=60.0, wall=T0 + 60)
        s = h.load()[0][0]["stats"]
        self.assertEqual((s["scope"], s["reset_at"]), ("since_reset", "2026-12-13T08:00:30+00:00"))
        self.assertFalse(self.hist().mark_reset(T0))                         # no run open


class TestStatus(Base):
    """classify() reads the runs' own stop texts (pinned below against their sources)."""
    CASES = {
        "session time limit 300 s": SH.COMPLETED,
        "session time limit 300 s - Down may still be held: press it once in the game": SH.COMPLETED,
        "stopped by user (STOP FARM)": SH.STOPPED_BY_USER,
        "stopped by user": SH.STOPPED_BY_USER,
        "emergency stop: hotkey (vk 0x7B) pressed": SH.EMERGENCY_STOP,          # owner H-2: not an ordinary Stop
        "emergency stop: React UI button": SH.EMERGENCY_STOP,
        "emergency stop: UI button - all keys released": SH.EMERGENCY_STOP,
        "emergency stop: emergency-stop watch failed: OSError": SH.STOPPED,      # not the user: a safety stop
        "LIE DETECTOR on screen - stopped; pass it by hand in the game": SH.STOPPED,
        "character lost": SH.STOPPED,
        "HP 20% below 30%": SH.STOPPED,
        "no progress for 120 s": SH.STOPPED,
        "SAFETY CHECKS DELAYED - the Lie Detector / map checks have not run yet": SH.STOPPED,
        "R-B8 native fault: session stopped": SH.STOPPED,
        "game window closed - bot STOPPED, all keys released.": SH.STOPPED,
        "restarted": SH.RESTARTED,                                             # owner H-3: kept explicit
        "error: RuntimeError: boom": SH.ERROR,
        "not started: ValueError: x": SH.ERROR,
        "session time limit 300 s - stop step failed: OSError": SH.ERROR,      # the stop itself failed
        "": SH.STOPPED, None: SH.STOPPED,
    }

    def test_each_status(self):
        for reason, want in self.CASES.items():
            self.assertEqual(SH.classify(reason), want, reason)

    def test_the_stop_texts_classify_reads_are_the_runs_own(self):
        src = {p: (ROOT / p).read_text(encoding="utf-8") for p in
               ("msbot/smart_patrol/executor.py", "msbot/farm/input.py", "msbot/farm/loop.py",
                "msbot/ui/farm_panel.py", "msbot/ui/command_bridge.py", "msbot/smart_patrol/app_run.py")}
        self.assertIn('f"session time limit {', src["msbot/smart_patrol/executor.py"])
        self.assertIn('f"emergency stop: {self.estop.reason}"', src["msbot/smart_patrol/executor.py"])
        self.assertIn('f"emergency stop: {self.estop.reason}"', src["msbot/farm/loop.py"])
        self.assertIn('f"error: {type(e).__name__}: {e}"', src["msbot/farm/loop.py"])
        self.assertIn('f"error: {type(e).__name__}: {e}"', src["msbot/smart_patrol/app_run.py"])
        self.assertIn('"stop step failed: "', src["msbot/smart_patrol/app_run.py"])
        self.assertIn('f"hotkey (vk 0x{vk:02X}) pressed"', src["msbot/farm/input.py"])
        self.assertIn('estop.trigger("UI button")', src["msbot/ui/farm_panel.py"])
        self.assertIn('estop.trigger("React UI button")', src["msbot/ui/command_bridge.py"])
        self.assertIn('stopped by user (STOP FARM)', src["msbot/ui/farm_panel.py"])
        self.assertIn('self.stop_farm("restarted")', src["msbot/ui/farm_panel.py"])           # H-3's stop text

    def test_end_takes_the_status_and_keeps_the_text(self):
        for reason, want in (("HP 20% below 30%", SH.STOPPED), ("error: OSError: x", SH.ERROR),
                             ("stopped by user", SH.STOPPED_BY_USER)):
            h = self.hist()
            h.begin(now=0.0, wall=T0)
            h.end(reason, now=1.0, wall=T0 + 1)
            rec = h.load()[0][-1]
            self.assertEqual((rec["status"], rec["end_reason"]), (want, reason))
        h = self.hist()
        h.begin(now=0.0, wall=T0)
        h.end(SH.APP_CLOSED, now=1.0, wall=T0 + 1, status=SH.APP_CLOSED_STATUS)    # the host's own verdict (H-1)
        self.assertEqual(h.load()[0][-1]["status"], SH.APP_CLOSED_STATUS)
        h.begin(now=2.0, wall=T0 + 2)
        h.end(None, now=3.0, wall=T0 + 3)                                     # the reason could not be read
        rec = h.load()[0][-1]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.STOPPED, None))
        self.assertEqual(rec["unknown"]["end_reason"], SH.NO_REASON)

    def test_a_long_reason_is_clipped(self):
        h = self.hist()
        h.begin(now=0.0, wall=T0)
        h.end("character lost " + "x" * 5000, now=1.0, wall=T0 + 1)
        self.assertEqual(len(h.load()[0][0]["end_reason"]), SH.TEXT_MAX)


# ------------------------------------------------------------------------------------------ incomplete runs
class TestInterrupted(Base):
    def test_a_start_without_an_end_reads_interrupted_bounded_by_the_last_known_time(self):
        old = self.hist()
        rid = old.begin(now=0.0, wall=T0, map_id="100040000", name="m")
        old.progress(dash(exact=800, lo=800, hi=800, per_hour=24000.0, ph=(24000.0, 24000.0), levels=1,
                          levels_min=1), run(attacks=20), now=120.0, wall=T0 + 120)
        self.assertEqual(old.load()[0][0]["status"], SH.RUNNING)            # its own open run: running
        # ... the process dies here (no end). The next process reads it:
        new = self.hist()
        rec, = new.load()[0]
        self.assertEqual((rec["id"], rec["status"], rec["end_reason"], rec["ended_at"], rec["duration_s"]),
                         (rid, SH.INTERRUPTED, None, None, None))
        self.assertEqual(rec["duration_min_s"], 120.0)                       # bounded by the last known time
        self.assertEqual(rec["last_seen_at"], "2026-12-13T08:02:00+00:00")
        for k in ("end_reason", "ended_at", "duration_s"):
            self.assertIn("no end was recorded", rec["unknown"][k])
        s = rec["stats"]
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["exp_gained_min"], s["exp_gained_max"]),
                         ("at_least", None, 800, None))                      # EXP after the last line is unknown
        self.assertEqual((s["exp_per_hour"], s["levels_gained"], s["levels_gained_min"], s["final"]),
                         (None, None, 1, False))
        self.assertIn("stats.exp", rec["unknown"]); self.assertIn("stats.levels_gained", rec["unknown"])

    def test_the_next_start_writes_the_conversion_once(self):
        old = self.hist()
        rid = old.begin(now=0.0, wall=T0)                                    # never ended, no figures
        new = self.hist()
        new.begin(now=0.0, wall=T0 + 600)
        statuses = [(ln["id"] == rid, ln["status"]) for ln in self.lines()]
        self.assertEqual(statuses, [(True, SH.RUNNING), (True, SH.INTERRUPTED), (False, SH.RUNNING)])
        new.end("character lost", now=10.0, wall=T0 + 610)
        new.begin(now=20.0, wall=T0 + 620)                                    # once per process: no second conversion
        self.assertEqual(sum(ln["status"] == SH.INTERRUPTED for ln in self.lines()), 1)
        first = SH.load(self.path)[0][0]
        self.assertEqual((first["status"], first["stats"], first["duration_min_s"]), (SH.INTERRUPTED, None, 0.0))
        self.assertIn("stats", first["unknown"])                            # no figures: unknown with its reason

    def test_a_begin_without_the_previous_end_closes_it(self):
        h = self.hist()
        first = h.begin(now=0.0, wall=T0)
        h.begin(now=5.0, wall=T0 + 5)
        rec = {r["id"]: r for r in h.load()[0]}[first]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.STOPPED, None))
        self.assertIn("a new run began", rec["unknown"]["end_reason"])


# ------------------------------------------------------------------------------------------ the bound
class TestBound(Base):
    def test_the_default_bound(self):
        self.assertEqual((SH.MAX_RECORDS, SH.COMPACT_LINES, SH.COMPACT_BYTES), (1000, 2000, 4 * 2**20))
        self.assertEqual(self.hist().compact_lines, SH.COMPACT_LINES)

    def test_compaction_keeps_the_newest_runs_one_line_each_atomically(self):
        h = self.hist(max_records=5)                                         # compacts above 10 lines
        ids = []
        for i in range(12):
            ids.append(h.begin(now=i * 10.0, wall=T0 + i * 10))
            h.progress(dash(exact=i, lo=i, hi=i), run(), now=i * 10.0 + 5, wall=T0 + i * 10 + 5)
            h.end("session time limit 5 s", dash(exact=i, lo=i, hi=i), run(), now=i * 10.0 + 9,
                  wall=T0 + i * 10 + 9)
            self.assertLessEqual(len(self.lines()), 10 + 3)                 # the bound + the current run's lines
        records, info = h.load()
        self.assertLessEqual(len(records), 5 + 1)
        self.assertEqual([r["id"] for r in records], ids[-len(records):])   # the newest, in order
        self.assertEqual(records[-1]["stats"]["exp_gained"], 11)
        self.assertEqual(info["corrupt"], 0)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), [SH.FILE_NAME])   # no .tmp left

    def test_compaction_drops_corrupt_lines_and_keeps_unknown_fields(self):
        later = {"schema": 2, "id": "later-1", "status": "completed", "new_field": {"x": [1, 2]}, "stats": None}
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(json.dumps(later) + "\n")
            for i in range(30):
                f.write("not json\n")
        h = self.hist(max_records=5)
        h.begin(now=0.0, wall=T0)
        records, info = h.load()
        self.assertEqual(info["corrupt"], 0)                                 # dropped by the compaction
        self.assertEqual(records[0], later)                                  # kept, byte for byte equal
        self.assertEqual(len(self.lines()), 2)

    def test_a_file_that_cannot_be_read_is_never_compacted(self):
        h = self.hist(max_records=2)
        for i in range(5):
            h.begin(now=float(i), wall=T0 + i); h.end("character lost", now=i + 0.5, wall=T0 + i)
        before = self.path.read_bytes()
        h2 = self.hist(max_records=2)
        with mock.patch.object(SH, "read", return_value=([], {"lines": 0, "corrupt": 0, "bytes": 0,
                                                               "error": "PermissionError: locked"})), \
                self.assertLogs(SH.log, "WARNING"):
            h2.begin(now=10.0, wall=T0 + 10)
        self.assertTrue(self.path.read_bytes().startswith(before))           # nothing lost: only the new line added


# ------------------------------------------------------------------------------------------ a tolerant reader
class TestReader(Base):
    def test_corrupt_and_partial_lines_are_skipped_and_counted(self):
        good = {"schema": 1, "id": "a", "status": "completed"}
        self.path.write_bytes(b"\n".join([
            json.dumps(good).encode(), b"{not json", b"[1, 2]", b'{"status": "completed"}', b'{"id": 5}',
            b"\xff\xfe", b"", json.dumps({**good, "id": "b"}).encode(), b'{"schema": 1, "id": "c", "sta']))  # cut off
        records, info = SH.read(self.path)
        self.assertEqual([r["id"] for r in records], ["a", "b"])
        self.assertEqual((info["lines"], info["corrupt"], info["error"]), (8, 6, None))

    def test_a_new_line_never_joins_a_cut_off_one(self):
        self.path.write_bytes(b'{"schema": 1, "id": "x", "status": "runn')    # a crash mid-write
        h = self.hist()
        rid = h.begin(now=0.0, wall=T0)
        records, info = SH.read(self.path)
        self.assertEqual([r["id"] for r in records], [rid])
        self.assertEqual(info["corrupt"], 1)

    def test_unknown_fields_and_later_versions_survive(self):
        later = {"schema": 7, "id": "future", "status": SH.RUNNING, "duration_min_s": 30.0, "mystery": [1],
                 "stats": {"exp_exactness": "exact", "exp_gained": 5, "exp_gained_min": 5, "exp_gained_max": 5,
                           "new_stat": 3}, "unknown": {"other": "why"}}
        self.path.write_text(json.dumps(later) + "\n", encoding="utf-8")
        rec, = SH.load(self.path)[0]
        self.assertEqual((rec["status"], rec["mystery"], rec["schema"]), (SH.INTERRUPTED, [1], 7))
        self.assertEqual((rec["stats"]["new_stat"], rec["unknown"]["other"]), (3, "why"))
        h = self.hist()
        h.begin(now=0.0, wall=T0)                                            # its conversion is written as well
        conv = [ln for ln in self.lines() if ln["id"] == "future"][-1]
        self.assertEqual((conv["status"], conv["mystery"], conv["stats"]["new_stat"]), (SH.INTERRUPTED, [1], 3))

    def test_a_missing_file_is_an_empty_history(self):
        self.assertEqual(SH.read(self.path), ([], {"lines": 0, "corrupt": 0, "bytes": 0, "error": None}))
        self.assertEqual(self.hist().recent(), [])

    def test_recent_is_newest_first(self):
        h = self.hist()
        ids = []
        for i in range(3):
            ids.append(h.begin(now=float(i), wall=T0 + i))
            h.end("character lost", now=i + 0.5, wall=T0 + i)
        self.assertEqual([r["id"] for r in h.load()[0]], ids)
        self.assertEqual([r["id"] for r in h.recent()], ids[::-1])
        self.assertEqual(len(h.recent(2)), 2)


# ------------------------------------------------------------------------------------------ incomplete figures
class TestFigures(unittest.TestCase):
    def test_exact_range_at_least_unknown(self):
        s, unk = SH.stats_from(dash(exact=900, lo=900, hi=900, per_hour=3600.0, ph=(3600.0, 3600.0), levels=1,
                                    levels_min=1, level=31), run())
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["exp_gained_min"], s["exp_gained_max"]),
                         ("exact", 900, 900, 900))
        self.assertEqual(unk, {})
        s, unk = SH.stats_from(dash(lo=900, hi=1400, ph=(3600.0, 5600.0), note="a level-up the readings do not pin"),
                               run())
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["exp_gained_min"], s["exp_gained_max"]),
                         ("range", None, 900, 1400))
        self.assertEqual((s["exp_per_hour"], s["exp_per_hour_min"], s["exp_per_hour_max"]), (None, 3600.0, 5600.0))
        self.assertIn("a level-up the readings do not pin", unk["stats.exp"])
        s, unk = SH.stats_from(dash(lo=900, hi=None, ph=(3600.0, None), note="EXP bar unread for 9.0 s"), run())
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["exp_gained_min"], s["exp_gained_max"]),
                         ("at_least", None, 900, None))
        self.assertEqual((s["exp_per_hour_min"], s["exp_per_hour_max"]), (3600.0, None))
        self.assertIn("lower bound", unk["stats.exp"])
        self.assertIn("EXP bar unread", unk["stats.levels_gained"])
        s, unk = SH.stats_from(dash(unknown=True, levels_min=None), run(attacks=None, hp=None, mp=None))
        self.assertEqual(s["exp_exactness"], "unknown")
        for k in ("exp_gained", "exp_gained_min", "exp_gained_max", "exp_per_hour", "levels_gained",
                  "levels_gained_min", "level", "attack_bursts", "hp_potions", "mp_potions"):
            self.assertIsNone(s[k], k)                                       # None, never 0
        for k in ("stats.exp", "stats.levels_gained", "stats.levels_gained_min", "stats.level",
                  "stats.attack_bursts", "stats.hp_potions", "stats.mp_potions"):
            self.assertTrue(unk[k], k)                                       # each with its reason

    def test_unreadable_sources_are_unknown(self):
        s, unk = SH.stats_from(None, None)
        self.assertEqual(s["exp_exactness"], "unknown")
        self.assertEqual(unk["stats.exp"], SH.NO_FIGURES)
        self.assertEqual(unk["stats.attack_bursts"], "the run's status could not be read")
        s, _ = SH.stats_from(dash(exact=float("nan"), lo=True, hi=float("inf")), run(attacks=-1, hp=True, mp=2.0))
        self.assertEqual((s["exp_exactness"], s["attack_bursts"], s["hp_potions"], s["mp_potions"]),
                         ("unknown", None, None, None))                     # nothing invented from odd values

    def test_a_dashboard_snapshot_passes_unchanged(self):
        st = ds.DashboardStats(reader=FakeReader())
        st.start(0.0)
        snap = st.snapshot(10.0)                                             # no EXP read yet: unknown
        s, unk = SH.stats_from(snap, run())
        self.assertEqual((s["exp_exactness"], s["exp_gained"], s["levels_gained_min"]), ("unknown", None, None))
        self.assertIn("stats.exp", unk)


class TestTotals(Base):
    def test_totals(self):
        h = self.hist()
        h.begin(now=0.0, wall=T0); h.end("session time limit 60 s", dash(exact=100, lo=100, hi=100), run(),
                                         now=60.0, wall=T0 + 60)
        h.begin(now=100.0, wall=T0 + 100); h.end("character lost", dash(lo=50, hi=80), run(), now=130.0,
                                                 wall=T0 + 130)
        t = h.totals()
        self.assertEqual((t["sessions"], t["play_time_s"], t["play_time_unknown"]), (2, 90.0, 0))
        self.assertEqual((t["exp_gained"], t["exp_gained_min"], t["exp_gained_max"], t["exp_unknown"]),
                         (None, 150, 180, 0))                                # a range: no exact total
        h.begin(now=200.0, wall=T0 + 200)
        h.progress(dash(lo=10, hi=None), run(), now=230.0, wall=T0 + 230)    # still running: at least 10
        h.begin(now=300.0, wall=T0 + 300); h.end("x", None, None, now=310.0, wall=T0 + 310)   # EXP unknown
        t = h.totals()
        self.assertEqual(t["by_status"], {SH.COMPLETED: 1, SH.STOPPED: 3})   # the open run was closed by the begin
        self.assertEqual((t["exp_gained_min"], t["exp_gained_max"], t["exp_unknown"]), (160, None, 1))
        self.assertEqual(SH.totals([])["exp_gained"], None)


# ------------------------------------------------------------------------------------------ never raises
class TestFailures(Base):
    def test_a_failed_write_never_raises_and_is_logged_once(self):
        blocker = Path(self.tmp.name) / "afile"
        blocker.write_text("x")
        h = SH.SessionHistory(blocker / "sub" / SH.FILE_NAME)                 # its folder cannot be made
        with self.assertLogs(SH.log, "WARNING") as cm:
            rid = h.begin(now=0.0, wall=T0)                                  # each returns normally
            self.assertFalse(h.progress(dash(), run(), now=1.0))            # (False: not written)
            h.mark_reset(T0)
            self.assertFalse(h.end("character lost", dash(), run(), now=2.0))    # not recorded, closed all the same
        self.assertEqual(len(cm.records), 1)                                 # once; every failure counted
        self.assertGreaterEqual(h.errors, 3)
        self.assertIsNotNone(rid)
        self.assertIsNone(h.open_id)                                         # the run is never left open
        self.assertEqual(h.recent(), [])

    def test_a_raising_open_is_contained(self):
        h = self.hist()
        with mock.patch("builtins.open", side_effect=PermissionError("denied")), \
                self.assertLogs(SH.log, "WARNING"):
            h.begin(now=0.0, wall=T0)
            h.end("character lost", now=1.0, wall=T0 + 1)
        self.assertGreaterEqual(h.errors, 2)


if __name__ == "__main__":
    unittest.main()
