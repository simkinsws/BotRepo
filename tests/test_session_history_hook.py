"""The session history's one hook: msbot.ui.dashboard_commands records the farm session it follows (msbot.session_history).

The Dashboard's fake shell (tests.test_dashboard_commands) with a controller whose store is a temporary folder, the
real DashboardStats with its stand-in status-bar reader. No game, no input, no frame.
- a run is one record from its start to its OWN stop reason; a progress line with the running-statistics log line;
- a new run replacing the followed one, the map or the app closing during a run, a run that stopped by itself before
  the close, a Dashboard Reset during a run;
- a broken history never affects the Dashboard (logged once, not counted, the stop followed); no store, no history;
- the history is never written on a run's stop path (the run, the farm loop, the panel's stop order)."""
import os
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import dashboard_stats as ds                                       # noqa: E402
from msbot import session_history as SH                                       # noqa: E402
from msbot.ui import dashboard_commands as DC                                 # noqa: E402
from tests.test_dashboard_commands import Clock, Controller, Ctx, FakeTicker, Loop      # noqa: E402
from tests.test_dashboard_stats import FakeReader                            # noqa: E402
from tests.test_session_history import ROOT, T0, Base                       # noqa: E402

TICKS_PER_LOG = int(DC.LOG_S / 0.25) + 1


class RunLoop(Loop):
    """A farm run with its own stop reason, mode and map (SmartPatrolRun's names)."""

    def __init__(self, running=False, mode="smart_patrol", map_id="100040000"):
        super().__init__(running)
        self.reason, self.mode, self.map_id, self.detailed = "", mode, map_id, False
        self.log_dir = Path("C:/somewhere/smart_patrol_runs/run_20261213-120000")
        self.hp_potions = 4

    def snapshot(self):
        self.snapshots += 1
        if self.fail:
            raise RuntimeError("farm state unreadable")
        return NS(running=self.running, attacks=self.attacks, stopped_reason=self.reason, mode=self.mode,
                  map_id=self.map_id, hp_potions=self.hp_potions, mp_potions=0)


class DashRig(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.c = Controller(store=NS(root=self.tmp.name))
        self.c.farm.loop = self.loop = RunLoop()
        self.ctx = Ctx(self.c)
        self.h = DC.handlers(self.ctx, ticker=FakeTicker, clock=self.clock,
                             factory=lambda v: ds.DashboardStats(vitals=v, reader=FakeReader()),
                             wall=lambda: T0 + self.clock.t)
        self.d = self.h["dash.state"].__self__

    def tick(self, dt=0.25):
        self.clock.t += dt
        self.d.tick()


class TestDashboardHook(DashRig):
    def test_a_farm_run_is_recorded_from_its_start_to_its_own_stop(self):
        self.tick()
        self.assertFalse(self.path.exists())                                 # not farming: nothing written
        self.loop.running = True
        self.tick()
        start, = self.lines()
        self.assertEqual((start["status"], start["mode"], start["map_id"]), (SH.RUNNING, "smart_patrol", "100040000"))
        self.assertEqual((start["log_mode"], start["run_folder"]), ("standard", "run_20261213-120000"))
        for _ in range(TICKS_PER_LOG):                                       # one progress line with the log line
            self.tick()
        self.assertEqual([ln["status"] for ln in self.lines()], [SH.RUNNING, SH.RUNNING])
        self.loop.running, self.loop.reason, self.loop.attacks = False, "session time limit 60 s", 12
        self.tick()
        rec, = SH.load(self.path)[0]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.COMPLETED, "session time limit 60 s"))
        self.assertEqual((rec["stats"]["attack_bursts"], rec["stats"]["hp_potions"]), (12, 4))
        self.assertEqual(rec["stats"]["exp_exactness"], "unknown")           # no EXP read: unknown, never 0
        self.assertAlmostEqual(rec["duration_s"], 60.5, places=3)           # 100.5 (seen running) -> 161.0 (seen ended)
        self.assertEqual(self.d.errors, 0)
        self.assertEqual(self.c.touched, [])                                 # the controller only read (its store)

    def test_a_new_run_replacing_the_followed_one_ends_it_with_its_reason(self):
        self.loop.running = True
        self.tick()
        self.loop.running, self.loop.reason = False, "restarted"
        self.c.farm.loop = new = RunLoop(running=True)
        self.tick()
        new.running, new.reason = False, "stopped by user (STOP FARM)"
        self.tick()
        self.assertEqual([(r["status"], r["end_reason"]) for r in SH.load(self.path)[0]],
                         [(SH.RESTARTED, "restarted"), (SH.STOPPED_BY_USER, "stopped by user (STOP FARM)")])

    def test_closing_the_map_or_the_app_during_a_run_ends_it(self):
        self.loop.running = True
        self.tick()
        self.d.map_closed()                                                  # the host, before it stops the farm
        rec, = SH.load(self.path)[0]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.APP_CLOSED_STATUS, SH.APP_CLOSED))
        self.ctx.controller = None                                           # Change map: nothing written twice
        self.tick()
        self.d.close()
        self.assertEqual(len(self.lines()), 2)

    def test_a_run_that_stopped_by_itself_keeps_its_own_reason_at_the_close(self):
        self.loop.running = True
        self.tick()
        self.loop.running, self.loop.reason = False, "character lost"        # not seen by a tick yet
        self.d.close()
        rec, = SH.load(self.path)[0]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.STOPPED, "character lost"))

    def test_an_unreadable_run_state_at_the_end_leaves_the_reason_unknown(self):
        self.loop.running = True
        self.tick()
        self.loop.fail = True                                                # the farm state cannot be read
        self.ctx.controller = None                                           # ... and the map closes
        self.tick()
        rec, = SH.load(self.path)[0]
        self.assertEqual((rec["status"], rec["end_reason"]), (SH.APP_CLOSED_STATUS, SH.APP_CLOSED))
        self.assertIn("stats.attack_bursts", rec["unknown"])                 # the counts: unknown, never 0

    def test_dash_reset_during_a_run_marks_the_figures(self):
        self.loop.running = True
        self.tick()
        self.h["dash.reset"]({})
        self.loop.running, self.loop.reason = False, "character lost"
        self.tick()
        self.assertEqual(SH.load(self.path)[0][0]["stats"]["scope"], "since_reset")

    def test_a_broken_history_never_affects_the_dashboard(self):
        class Broken:
            path, open_id = None, "x"

            def __getattr__(self, name):
                raise RuntimeError("history broken")
        self.d._history_given = Broken()
        self.loop.running = True
        with self.assertLogs(DC.log, "ERROR") as cm:
            self.tick()
            for _ in range(TICKS_PER_LOG):
                self.tick()
            self.h["dash.reset"]({})
            self.loop.running, self.loop.reason = False, "character lost"
            self.tick()
        self.assertEqual(len([r for r in cm.records if "session history" in r.getMessage()]), 1)   # once
        self.assertEqual(self.d.errors, 0)                                   # the figures are untouched
        self.assertFalse(self.d.farming)                                     # the stop was followed
        self.assertTrue(any(p[0] == DC.CHANNEL for p in self.ctx.pushes))

    def test_no_store_no_history(self):
        self.c.store = None
        self.loop.running = True
        self.tick()
        self.loop.running = False
        self.tick()
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.d.history)

    def test_the_hook_is_never_on_a_run_stop_path(self):
        """Only the Dashboard writes the history: never the run, the farm loop, the executor or the panel's stop
        order."""
        for p in ("msbot/smart_patrol/app_run.py", "msbot/farm/loop.py", "msbot/ui/farm_panel.py",
                  "msbot/smart_patrol/executor.py"):
            self.assertNotIn("session_history", (ROOT / p).read_text(encoding="utf-8"), p)


if __name__ == "__main__":
    unittest.main()
