"""The session history's READ path for the future history screen (0.1.7): msbot.session_history.view() and the bridge
command dash.history (msbot.ui.dashboard_commands). No UI.

Synthetic fixtures only (a temporary data folder, the history's own writer, stand-in snapshots). No game, no input, no
frame. Covered: a missing / empty file, newest first, the run being recorded shown as running and any other unfinished
run as interrupted, corrupt lines skipped and counted, the page bound, totals of every run, values of the wrong type
read as unknown, lab and normal data folders kept apart (H-4), the file unchanged byte for byte, the command registered
with the bridge, its argument checks and that it never raises past them."""
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import session_history as SH                                       # noqa: E402
from msbot.ui import dashboard_commands as DC                                 # noqa: E402
from msbot.ui.command_bridge import CommandBridge, Rejected                   # noqa: E402
from tests.test_session_history import T0, Base, dash, run                   # noqa: E402
from msbot import dashboard_stats as ds                                       # noqa: E402
from tests.test_dashboard_commands import FakeTicker                         # noqa: E402
from tests.test_dashboard_stats import FakeReader                            # noqa: E402
from tests.test_session_history_hook import DashRig, RunLoop                 # noqa: E402

ROW = set(SH.VIEW_TEXT) | set(SH.VIEW_NUM) | {"stats", "unknown"}


def ended(h, i, reason="session time limit 60 s", **kw):
    """One ended run i (start T0 + 100 i, 60 s long), written by the history's own writer."""
    h.begin(now=1000.0 * i, wall=T0 + 100 * i, mode="smart_patrol", map_id="100040000", name=f"Map {i}")
    h.end(reason, kw.pop("d", dash(exact=100 * i, lo=100 * i, hi=100 * i, per_hour=6000.0, ph=(6000.0, 6000.0),
                                   levels=0, level=30)), run(), now=1000.0 * i + 60, wall=T0 + 100 * i + 60, **kw)


class TestView(Base):
    def test_a_missing_or_empty_file_is_an_empty_history(self):
        for content in (None, b"", b"\n\n"):
            if content is not None:
                self.path.write_bytes(content)
            v = SH.view(self.path)
            self.assertEqual((v["readable"], v["count"], v["sessions"], v["more"], v["corrupt_lines"]),
                             (True, 0, [], False, 0))
            self.assertEqual(v["totals"], SH.totals([]))
            json.dumps(v, allow_nan=False)
        self.assertEqual(SH.view(Path(self.tmp.name) / "nowhere" / SH.FILE_NAME)["readable"], True)

    def test_runs_newest_first_with_the_list_fields(self):
        h = self.hist()
        for i in (1, 2, 3):
            ended(h, i)
        v = SH.view(self.path)
        self.assertEqual([s["map_name"] for s in v["sessions"]], ["Map 3", "Map 2", "Map 1"])
        s = v["sessions"][0]
        self.assertEqual(set(s), ROW)
        self.assertEqual((s["status"], s["mode"], s["map_id"], s["duration_s"]), (SH.COMPLETED, "smart_patrol",
                                                                                 "100040000", 60.0))
        self.assertEqual((s["stats"]["exp_exactness"], s["stats"]["exp_gained"], s["stats"]["attack_bursts"]),
                         (SH.EXACT, 300, 7))
        self.assertEqual(s["started_local"], SH.iso(T0 + 300)[1])
        self.assertNotIn("run_folder", s)                                   # only the list's fields

    def test_the_recorded_run_reads_running_any_other_unfinished_run_interrupted(self):
        old = self.hist()
        old.begin(now=1.0, wall=T0, mode="smart_patrol", map_id="100040000")
        old.progress(dash(exact=50, lo=50, hi=50, per_hour=3000.0, ph=(3000.0, 3000.0), levels=0), run(),
                     now=61.0, wall=T0 + 60)                                  # an earlier process: never ended
        h = self.hist()                                                      # this process
        rid = h.begin(now=500.0, wall=T0 + 500, mode="smart_patrol", map_id="100040000")
        before = self.path.read_bytes()
        cur, prev = SH.view(self.path, open_id=rid)["sessions"]
        self.assertEqual((cur["id"], cur["status"], cur["ended_at"], cur["duration_s"]), (rid, SH.RUNNING, None, None))
        self.assertIn("duration_s", cur["unknown"])                          # never shown as finished
        self.assertEqual((prev["status"], prev["ended_at"], prev["duration_s"], prev["duration_min_s"]),
                         (SH.INTERRUPTED, None, None, 60.0))
        self.assertEqual(prev["stats"]["exp_exactness"], SH.AT_LEAST)       # only a lower bound, never exact
        self.assertIsNone(prev["stats"]["exp_gained"])
        self.assertEqual(prev["stats"]["exp_gained_min"], 50)
        self.assertIn("end_reason", prev["unknown"])
        self.assertEqual(h.view()["sessions"][0]["status"], SH.RUNNING)      # the writer's own view: its run running
        self.assertEqual(SH.view(self.path)["sessions"][0]["status"], SH.INTERRUPTED)   # no open run: interrupted
        self.assertEqual(self.path.read_bytes(), before)                     # the reader converts nothing on disk

    def test_a_corrupt_line_is_skipped_and_counted(self):
        h = self.hist()
        ended(h, 1)
        with open(self.path, "ab") as f:
            f.write(b'{"not": "a record"}\n[1, 2]\n{broken\n\xff\xfe\n')
        ended(h, 2)
        v = SH.view(self.path)
        self.assertEqual((v["readable"], v["count"], v["corrupt_lines"]), (True, 2, 4))
        self.assertEqual([s["map_name"] for s in v["sessions"]], ["Map 2", "Map 1"])

    def test_a_stored_value_of_the_wrong_type_is_unknown_never_guessed(self):
        bad = {"id": "r1", "status": 5, "map_name": ["x"], "duration_s": "60", "duration_min_s": float("nan"),
               "stats": {"exp_gained": "100", "level": True, "exp_gained_min": 7, "deep": {"x": 1}},
               "unknown": {"map_id": "no map", "bad": 3}, "future_field": "kept on disk"}
        self.path.write_text(json.dumps(bad) + "\n", encoding="utf-8")
        s, = SH.view(self.path)["sessions"]
        self.assertEqual((s["status"], s["map_name"], s["duration_s"], s["duration_min_s"]), (None, None, None, None))
        self.assertEqual(s["stats"], {"exp_gained": "100", "level": True, "exp_gained_min": 7, "deep": None})
        self.assertEqual(s["unknown"], {"map_id": "no map"})
        json.dumps(SH.view(self.path), allow_nan=False)

    def test_the_page_bound_and_totals_of_every_run(self):
        h = self.hist()
        for i in range(1, 8):
            ended(h, i)
        v = SH.view(self.path, limit=3)
        self.assertEqual((v["count"], v["limit"], v["offset"], v["more"], len(v["sessions"])), (7, 3, 0, True, 3))
        self.assertEqual(v["sessions"][0]["map_name"], "Map 7")
        last = SH.view(self.path, limit=3, offset=6)
        self.assertEqual(([s["map_name"] for s in last["sessions"]], last["more"]), (["Map 1"], False))
        self.assertEqual(SH.view(self.path, offset=50)["sessions"], [])
        self.assertEqual(SH.view(self.path, limit=10_000)["limit"], SH.PAGE_MAX)      # never above the bound
        self.assertEqual(SH.view(self.path, limit=0)["limit"], 1)
        t = v["totals"]
        self.assertEqual(t, SH.totals(SH.load(self.path)[0]))                       # every run, not the page
        self.assertEqual((t["sessions"], t["by_status"], t["exp_gained"], t["play_time_s"]),
                         (7, {SH.COMPLETED: 7}, 100 * sum(range(1, 8)), 420.0))

    def test_uncertain_totals_stay_uncertain(self):
        h = self.hist()
        ended(h, 1)
        ended(h, 2, d=dash(lo=40, hi=None, note="a stretch was not accounted"))   # at least 40
        ended(h, 3, d=None)                                                        # no figures
        t = SH.view(self.path)["totals"]
        self.assertEqual((t["exp_gained"], t["exp_gained_min"], t["exp_gained_max"], t["exp_unknown"]),
                         (None, 140, None, 1))

    def test_an_unreadable_file_is_an_unreadable_view_without_its_error_text(self):
        ended(self.hist(), 1)
        with mock.patch.object(SH, "open", create=True, side_effect=PermissionError(13, "denied", str(self.path))):
            with self.assertLogs("msbot.session_history", "WARNING"):
                v = SH.view(self.path)
        self.assertEqual((v["readable"], v["count"], v["sessions"]), (False, 0, []))
        self.assertNotIn(self.tmp.name, json.dumps(v))                         # never a path to the page
        with mock.patch.object(SH, "load", side_effect=RuntimeError("bug")), self.assertLogs("msbot.session_history"):
            self.assertEqual(SH.view(self.path)["readable"], False)           # never raises

    def test_filters_hold_across_pages_with_their_choices(self):
        """Screen filters (0.1.7): since / map / statuses filter the runs, the count, the page and the totals; maps
        (every run) and status_counts (date + map, the status filter ignored) are the filters' choices."""
        h = self.hist()
        for i in range(1, 7):                                                # runs at T0 + 100 i, two maps
            h.begin(now=1000.0 * i, wall=T0 + 100 * i, mode="smart_patrol", map_id="100040000" if i % 2 else "104040001",
                    name="Map A" if i % 2 else "Map B")
            h.end("session time limit 60 s" if i != 4 else "stopped by user (STOP FARM)",
                  dash(exact=10 * i, lo=10 * i, hi=10 * i, per_hour=600.0, ph=(600.0, 600.0), levels=0),
                  run(), now=1000.0 * i + 60, wall=T0 + 100 * i + 60)
        h.begin(now=9000.0, wall=T0 + 900, mode="smart_patrol", map_id=None)  # no map id: never in the map list
        v = SH.view(self.path)
        self.assertEqual((v["count"], v["count_all"]), (7, 7))
        self.assertEqual(v["maps"], [{"id": "100040000", "name": "Map A", "count": 3},
                                     {"id": "104040001", "name": "Map B", "count": 3}])
        b = SH.view(self.path, map_id="104040001")
        self.assertEqual([s["started_at"] for s in b["sessions"]], [SH.iso(T0 + 100 * i)[0] for i in (6, 4, 2)])
        self.assertEqual((b["count"], b["count_all"], b["totals"]["sessions"], b["totals"]["exp_gained"]), (3, 7, 3, 120))
        self.assertEqual(b["status_counts"], {SH.COMPLETED: 2, SH.STOPPED_BY_USER: 1})
        self.assertEqual(b["maps"], v["maps"])                               # the choices: every run
        s = SH.view(self.path, map_id="104040001", statuses=(SH.STOPPED_BY_USER,))
        self.assertEqual((s["count"], s["sessions"][0]["status"]), (1, SH.STOPPED_BY_USER))
        self.assertEqual(s["status_counts"], b["status_counts"])            # the status filter ignored for its chips
        late = SH.view(self.path, since=T0 + 450)
        self.assertEqual(late["count"], 3)                                   # runs 5, 6 and the unfinished one
        self.assertEqual(late["status_counts"], {SH.COMPLETED: 2, SH.INTERRUPTED: 1})
        paged = SH.view(self.path, since=T0 + 150, limit=2, offset=2)
        self.assertEqual(([x["started_at"] for x in paged["sessions"]], paged["more"], paged["count"]),
                         ([SH.iso(T0 + 500)[0], SH.iso(T0 + 400)[0]], True, 6))   # 900, 600 skipped
        self.assertEqual(SH.view(self.path, statuses=())["count"], 0)       # an empty status list: nothing
        bad = dict(SH.read(self.path)[0][0], started_at="not a time", id="x-bad-start")
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(bad) + "\n")
        self.assertEqual(SH.view(self.path, since=0)["count"], 7)            # a start that cannot be read: left out
        self.assertEqual(SH.view(self.path)["count"], 8)

    def test_a_read_never_writes(self):
        h = self.hist()
        ended(h, 1)
        h.begin(now=9000.0, wall=T0 + 9000, mode="smart_patrol", map_id="100040000")      # left running
        with open(self.path, "ab") as f:
            f.write(b"{cut")                                                   # a line cut off by a crash
        before, names = self.path.read_bytes(), sorted(os.listdir(self.tmp.name))
        mtime = self.path.stat().st_mtime_ns
        for _ in range(3):
            SH.view(self.path)
            SH.view(self.path, open_id=h.open_id, limit=1, offset=1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.path.stat().st_mtime_ns, mtime)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), names)              # no temporary or new file


class CommandRig(DashRig):
    """The Dashboard with a manual background runner: start(fn) only queues fn; parse_jobs() runs the queued parses (as the
    thread would), tick() runs the timer."""

    def setUp(self):
        super().setUp()
        self.started = []
        self.h = DC.handlers(self.ctx, ticker=FakeTicker, clock=self.clock,
                             factory=lambda v: ds.DashboardStats(vitals=v, reader=FakeReader()),
                             wall=lambda: T0 + self.clock.t, start=self.started.append)
        self.d = self.h["dash.state"].__self__
        self.request = 0

    def parse_jobs(self):
        jobs, self.started[:] = list(self.started), []
        for fn in jobs:
            fn()

    def ask(self, a=None):
        """dash.history: its reply (the request number echoed at once)."""
        self.request += 1
        a = {"request": self.request} if a is None else a
        self.assertEqual(json.loads(self.h["dash.history"](a)), {"request": a.get("request", 0)})
        return a.get("request", 0)

    def pushed(self, channel):
        return [p for ch, p in self.ctx.pushes if ch == channel]

    def call(self, a=None):
        """dash.history, its parse, one timer tick: the view sent for that request."""
        r = self.ask(a)
        self.parse_jobs()
        self.tick()
        got = [p for p in self.pushed(DC.HISTORY) if p["request"] == r]
        self.assertTrue(got)
        self.assertEqual(got[-1]["schema"], 1)
        json.dumps(got[-1], allow_nan=False)                          # as the shell sends it
        return got[-1]["view"]


class TestCommand(CommandRig):
    def test_registered_with_the_bridge(self):
        self.assertIs(self.h["dash.history"].__self__, self.d)
        bridge = CommandBridge(None, None, reply=lambda d: None)
        self.assertIn("dash.history", bridge.extend("dash", self.h))
        self.assertIn("dash.history", bridge.HANDLERS)

    def test_the_reply_comes_at_once_and_the_parse_off_the_ui_thread(self):
        ended(SH.SessionHistory(self.path, version="9.9.9"), 1)
        r = self.ask()
        self.assertEqual(len(self.started), 1)                       # the parse handed to the background runner
        self.tick()
        self.assertEqual(self.pushed(DC.HISTORY), [])                # not parsed yet: nothing sent
        with mock.patch.object(SH, "open", create=True, side_effect=AssertionError("file opened off the UI thread")), \
                mock.patch.object(SH, "read_raw", side_effect=AssertionError("file read off the UI thread")):
            self.parse_jobs()                                               # the parse opens no file: bytes read before
        self.tick()
        (got,) = self.pushed(DC.HISTORY)
        self.assertEqual((got["request"], got["view"]["count"]), (r, 1))
        self.tick()
        self.assertEqual(len(self.pushed(DC.HISTORY)), 1)            # sent once

    def test_a_real_background_thread(self):
        h = DC.handlers(self.ctx, ticker=FakeTicker, clock=self.clock,
                        factory=lambda v: ds.DashboardStats(vitals=v, reader=FakeReader()))
        d = h["dash.state"].__self__
        ended(SH.SessionHistory(self.path, version="9.9.9"), 1)
        h["dash.history"]({"request": 7})
        self.assertTrue(d._hist_job.done.wait(5))
        d.tick()
        got, = [p for ch, p in self.ctx.pushes if ch == DC.HISTORY]
        self.assertEqual((got["request"], got["view"]["sessions"][0]["map_name"]), (7, "Map 1"))

    def test_the_followed_run_reads_running_then_its_end(self):
        self.assertEqual(self.call()["sessions"], [])                # no file yet: empty, not an error
        self.assertFalse(self.path.exists())                         # ... and nothing created
        self.loop.running = True
        self.tick()
        before = self.path.read_bytes()
        v = self.call()
        self.assertEqual((v["count"], v["sessions"][0]["status"]), (1, SH.RUNNING))
        self.assertEqual(self.path.read_bytes(), before)            # the command wrote nothing
        self.loop.running, self.loop.reason = False, "stopped by user (STOP FARM)"
        self.tick()
        s = self.call()["sessions"][0]
        self.assertEqual((s["status"], s["end_reason"]), (SH.STOPPED_BY_USER, "stopped by user (STOP FARM)"))

    def test_the_command_neither_syncs_nor_writes(self):
        self.loop.running = True                                     # a run the timer has NOT seen yet
        self.ask()
        self.assertFalse(self.path.exists())                         # no start written by the request
        self.assertIsNone(self.d.history)
        self.assertEqual(self.ctx.pushes, [])                        # the reply only
        self.parse_jobs()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.c.touched, [])

    def test_an_unfinished_run_of_another_process_reads_interrupted(self):
        other = SH.SessionHistory(self.path, version="9.9.9")
        other.begin(now=1.0, wall=T0, mode="smart_patrol", map_id="100040000")
        self.assertEqual(self.call()["sessions"][0]["status"], SH.INTERRUPTED)

    def test_lab_and_normal_data_folders_stay_apart(self):
        """H-4: the view reads the open map's data folder only (the file its runs are recorded in)."""
        lab = Path(self.tmp.name) / "data_lab"
        normal = Path(self.tmp.name) / "data_maps"
        ended(SH.SessionHistory(SH.path_for(lab), version="9.9.9"), 1)
        ended(SH.SessionHistory(SH.path_for(normal), version="9.9.9"), 2)
        ended(SH.SessionHistory(SH.path_for(normal), version="9.9.9"), 3)
        self.c.store = NS(root=str(lab))
        self.assertEqual([s["map_name"] for s in self.call()["sessions"]], ["Map 1"])
        self.c.store = NS(root=str(normal))
        self.assertEqual([s["map_name"] for s in self.call()["sessions"]], ["Map 3", "Map 2"])
        self.assertEqual(self.call()["totals"]["sessions"], 2)

    def test_no_store_is_an_empty_history(self):
        self.c.store = None
        v = self.call()
        self.assertEqual((v["readable"], v["count"], v["sessions"]), (True, 0, []))
        self.assertEqual(self.started, [])                           # nothing to parse

    def test_arguments_and_phase(self):
        for i in range(1, 4):
            ended(SH.SessionHistory(self.path, version="9.9.9"), i)
        v = self.call({"limit": 2, "offset": 1, "request": 41})
        self.assertEqual(([s["map_name"] for s in v["sessions"]], v["more"]), (["Map 2", "Map 1"], False))
        self.assertEqual(self.call({})["count"], 3)                  # {}: request 0
        f = self.call({"map_id": "100040000", "statuses": [SH.COMPLETED], "since": 0, "request": 5})
        self.assertEqual((f["count"], f["count_all"]), (3, 3))
        self.assertEqual(self.call({"map_id": "999999999", "since": None, "statuses": None})["count"], 0)
        for bad in ([], {"limit": 0}, {"limit": SH.PAGE_MAX + 1}, {"limit": True}, {"limit": 2.0}, {"offset": -1},
                    {"offset": "1"}, {"page": 1}, {"request": -1}, {"request": DC.REQUEST_MAX + 1},
                    {"request": "1"}, {"since": -1}, {"since": True}, {"since": "0"}, {"since": float("inf")},
                    {"map_id": ""}, {"map_id": 100040000}, {"map_id": "x" * 41}, {"statuses": "completed"},
                    {"statuses": ["finished"]}, {"statuses": [1]}, None):
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                self.h["dash.history"](bad)
        self.ctx.controller = None
        with self.assertRaises(Rejected):
            self.h["dash.history"]({"request": 1})
        self.assertEqual(self.started, [])

    def test_one_parse_at_a_time_a_newer_waiting_request_replaces_an_older_one(self):
        ended(SH.SessionHistory(self.path, version="9.9.9"), 1)
        first, second, third = self.ask(), self.ask(), self.ask()
        self.assertEqual(len(self.started), 1)                       # only the first parses
        self.parse_jobs()
        self.tick()                                                  # the first sent, the third started
        self.assertEqual([p["request"] for p in self.pushed(DC.HISTORY)], [first])
        self.parse_jobs()
        self.tick()
        self.assertEqual([p["request"] for p in self.pushed(DC.HISTORY)], [first, third])
        self.assertNotIn(second, [p["request"] for p in self.pushed(DC.HISTORY)])

    def test_a_parse_that_fails_or_never_ends_sends_an_unreadable_view(self):
        r = self.ask()
        with mock.patch.object(SH, "view", side_effect=RuntimeError("bug")), \
                self.assertLogs("msbot.ui.dashboard_commands"):
            self.parse_jobs()
        self.tick()
        got, = self.pushed(DC.HISTORY)
        self.assertEqual((got["request"], got["view"]["readable"], got["view"]["sessions"]), (r, False, []))
        r2 = self.ask()                                              # never run: given up after HISTORY_JOB_MAX_S
        self.tick()
        self.assertEqual(len(self.pushed(DC.HISTORY)), 1)
        self.clock.t += DC.HISTORY_JOB_MAX_S + 1
        self.tick()
        late = self.pushed(DC.HISTORY)[-1]
        self.assertEqual((late["request"], late["view"]["readable"]), (r2, False))
        self.assertEqual(len(self.started), 1)
        self.ask()                                                   # the next request starts at once
        self.assertEqual(len(self.started), 2)

    def test_a_map_change_drops_the_parse(self):
        self.ask()
        self.ctx.controller = None
        self.parse_jobs()
        self.tick()
        self.assertEqual(self.pushed(DC.HISTORY), [])


class TestChanged(CommandRig):
    """history_changed: a run's start, progress and end lines are announced by the timer, at most once per second."""

    def test_start_progress_and_end_are_announced(self):
        self.tick()
        self.assertEqual(self.pushed(DC.HISTORY_CHANGED), [])        # nothing written: nothing announced
        self.loop.running = True
        self.tick()                                                  # the start line, announced in the same tick
        self.assertEqual(self.pushed(DC.HISTORY_CHANGED), [{"schema": 1, "seq": 1}])
        for _ in range(int(DC.LOG_S / 0.25) + 1):                    # the progress line, once a minute
            self.tick()
        self.assertEqual([p["seq"] for p in self.pushed(DC.HISTORY_CHANGED)], [1, 2])
        self.loop.running, self.loop.reason = False, "session time limit 60 s"
        self.tick()                                                  # the end line, 0.25 s after the progress one
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 2)    # ... held back (at most once per second)
        self.tick(1.0)
        self.assertEqual([p["seq"] for p in self.pushed(DC.HISTORY_CHANGED)], [1, 2, 3])
        for _ in range(10):
            self.tick()
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 3)    # no change: no announcement

    def test_at_most_once_per_second(self):
        self.loop.running = True
        self.tick()                                                  # start: announced
        self.loop.running, self.loop.reason = False, "restarted"
        self.c.farm.loop = self.loop = new = RunLoop(running=True)
        self.tick(0.25)                                              # end + a new start 0.25 s later: held back
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 1)
        self.tick(0.5)
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 1)
        self.tick(0.25)                                              # 1 s after the first: one for both
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 2)
        self.assertTrue(new.running)

    def test_never_on_the_stop_path(self):
        """The map or the app closing during a run ends its record (APP_CLOSED) in map_closed / close, which run
        before the host stops the farm: nothing is pushed there, and nothing is announced for the closing map."""
        self.loop.running = True
        self.tick()
        n = len(self.ctx.pushes)
        self.d.map_closed()
        self.assertEqual(len(self.ctx.pushes), n)                    # map_closed pushes nothing
        self.assertEqual(SH.load(self.path)[0][0]["status"], SH.APP_CLOSED_STATUS)
        self.ctx.controller = None
        self.tick(2.0)
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 1)    # only the start's
        self.d.close()
        self.assertEqual(len(self.pushed(DC.HISTORY_CHANGED)), 1)

    def test_a_push_that_fails_never_breaks_the_timer(self):
        self.loop.running = True
        self.ctx.fail = True
        with self.assertLogs("msbot.ui.dashboard_commands"):
            self.tick()
        self.ctx.fail = False
        self.assertEqual(self.d.history.open_id is not None, True)   # the run is still recorded


if __name__ == "__main__":
    unittest.main()
