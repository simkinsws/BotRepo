"""React Dashboard / Mini Dashboard session statistics (msbot.ui.dashboard_commands; F-15, V1 React UI, 2026-12-07).

- The session follows the farm session (start on farm start, stop on stop, a new loop = a new session, a map change =
  a new session object); each vision-worker frame is given to the REAL provider (msbot.dashboard_stats) once; a frame
  taken with the game not in front reads unknown; the HP / MP regions follow the profile.
- Channel "dash": the provider's figures unchanged and JSON-safe (unknown = null, never 0; ranges as lists), at most
  once per second, only while a map is open; a snapshot that cannot be taken or sent is skipped, never raised.
- dash.state / dash.reset: strict arguments (Rejected, nothing done), reset by the provider's rule.
- dash.readiness (WP2 review M1 / m1 / m3): the readiness line in the reply only, never pushed; an unknown verdict reads
  "could not be checked".
- Privacy and input: no frame kept, no disk write (the session history is its only one: a controller without a store
  writes none; tests/test_session_history.py covers it), the controller is only read (worker, farm loop state, profile,
  store).
No game, no input: a fake controller and worker, the provider's own test fixtures (painted HP / MP bars) and its
stand-in status-bar reader."""
import builtins
import dataclasses
import gc
import json
import os
import unittest
import weakref
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import dashboard_stats as ds                                       # noqa: E402
from msbot.config import VitalsConfig                                         # noqa: E402
from msbot.ui import dashboard_commands as DC                                 # noqa: E402
from msbot.ui.command_bridge import CommandBridge, Rejected                   # noqa: E402
from tests.test_dashboard_stats import LAB_VITALS, FakeReader, lab_bars      # noqa: E402

FIGURES = ("session_s", "hp_pct", "mp_pct", "hp_status", "mp_status", "level", "exp", "exp_pct", "exp_gained",
           "exp_gained_range", "exp_per_hour", "exp_per_hour_range", "levels_gained", "levels_gained_min")
KEYS = {"schema", "state", "unknown", "partial", "excluded", "unresolved", "exp_reads", "exp_reads_ok", "read_errors",
        "mesos", "seq", "wall_ms", "run_limit_s", "run_left_s"} | set(FIGURES)
# seq / wall_ms: DELIBERATE addition (display honesty G9, 2026-12-09); run_limit_s / run_left_s: DELIBERATE addition
# (Dashboard package 2026-12-09, "Remaining session time"; tests/test_app_resources.py)


# ------------------------------------------------------------------------------------------ fakes
class FakeTicker:
    def __init__(self, callback):
        self.callback, self.ms = callback, None

    def start(self, ms):
        self.ms = ms

    def stop(self):
        self.ms = None


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class Loop:
    def __init__(self, running=False):
        self.running, self.fail = running, False
        self.attacks, self.snapshots = None, 0          # attacks None: the provider's conservative (unknown) case

    def snapshot(self):
        self.snapshots += 1
        if self.fail:
            raise RuntimeError("farm state unreadable")
        return SimpleNamespace(running=self.running, attacks=self.attacks)


class Worker:
    def __init__(self):
        self.result = None

    def latest(self):
        return self.result


class Controller:
    """Only what the module may read. Any other attribute (an input engine, a key method, ...) is recorded and fails."""

    def __init__(self, vitals=LAB_VITALS, store=None):
        self.profile = SimpleNamespace(vitals=vitals)
        self.farm = SimpleNamespace(loop=Loop())
        self.worker = Worker()
        self.store = store          # the data folder (store.root) of the session history; None: no history written
        self.touched = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self.__dict__.setdefault("touched", []).append(name)
        raise AttributeError(name)


class Ctx:
    def __init__(self, controller=None):
        self.controller, self.pushes, self.fail = controller, [], False

    def push(self, channel, payload):
        if self.fail:
            raise RuntimeError("page gone")
        json.dumps(payload, ensure_ascii=True, allow_nan=False)   # as the shell sends it; NaN / Infinity refused
        self.pushes.append((channel, payload))

    def last(self):
        return self.pushes[-1][1]


def frame_result(fid, t, image=None, foreground=True):
    return SimpleNamespace(obs=SimpleNamespace(frame_id=fid, t=t, foreground=foreground),
                           image=lab_bars("lab_4160") if image is None else image)


class Rig:
    """One Dashboard on a fake shell, with the real provider and the provider's stand-in status-bar reader."""

    def __init__(self, controller="new", farming=False):
        self.clock = Clock()
        self.c = Controller() if controller == "new" else controller
        if self.c is not None:
            self.c.farm.loop.running = farming
        self.ctx = Ctx(self.c)
        self.reader = FakeReader()
        self.made = []

        def factory(vitals):
            d = ds.DashboardStats(vitals=vitals, reader=self.reader)
            self.made.append(d)
            return d
        self.h = DC.handlers(self.ctx, ticker=FakeTicker, clock=self.clock, factory=factory)
        self.d = self.h["dash.state"].__self__
        self.fid = 0

    def step(self, dt=0.5, frame=True, value="keep", **kw):
        """Advance the clock, optionally give the worker a new frame (captured now), run one timer tick."""
        self.clock.t += dt
        if value != "keep":
            self.reader.value = value
        if frame:
            self.fid += 1
            self.c.worker.result = frame_result(self.fid, self.clock.t, **kw)
        self.d.tick()

    def snap(self):
        return self.d.stats.snapshot(self.clock.t)


# ------------------------------------------------------------------------------------------ tests
class TestHandlers(unittest.TestCase):
    def test_names_one_dashboard_and_the_timer(self):
        r = Rig()
        # dash.readiness: DELIBERATE addition (WP2 review M1 / m3, 2026-12-09); dash.resources: DELIBERATE addition
        # (Dashboard package 2026-12-09, System Resources card; tests/test_app_resources.py); dash.history: DELIBERATE
        # addition (0.1.7 session history read path; tests/test_session_history_view.py)
        self.assertEqual(set(r.h), {"dash.state", "dash.reset", "dash.readiness", "dash.resources", "dash.history"})
        self.assertIs(r.h["dash.reset"].__self__, r.d)
        self.assertIs(r.h["dash.readiness"].__self__, r.d)
        self.assertEqual(r.d.ticker.ms, DC.FEED_MS)
        self.assertLessEqual(DC.FEED_MS, 1000 * ds.EXP_READ_INTERVAL_S)    # the provider's read rate is reachable
        bridge = CommandBridge(None, None, reply=lambda d: None)
        self.assertEqual(bridge.extend("dash", r.h),
                         ("dash.history", "dash.readiness", "dash.reset", "dash.resources", "dash.state"))
        r.d.close()
        self.assertIsNone(r.d.ticker)

    def test_strict_arguments_do_nothing(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step()
        before, pushes = r.snap(), len(r.ctx.pushes)
        for name in ("dash.state", "dash.reset", "dash.readiness"):
            for bad in (None, [], "x", 1, {"a": 1}, {"x": None}, {"": ""}):
                with self.assertRaises(Rejected, msg=f"{name} {bad!r}"):
                    r.h[name](bad)
        self.assertEqual(len(r.ctx.pushes), pushes)
        self.assertEqual(r.snap(), before)

    def test_no_map_open_nothing_is_sent(self):
        r = Rig(controller=None)
        for _ in range(8):
            r.clock.t += 0.5; r.d.tick()
        self.assertEqual(r.ctx.pushes, [])
        self.assertEqual(r.made, [])
        for name in ("dash.state", "dash.reset", "dash.readiness"):
            with self.assertRaisesRegex(Rejected, "open a map first"):
                r.h[name]({})


REPORT = {"items": [{"id": "connection", "label": "Game connection", "reason": "Not connected to the game"},
                    {"id": "character_feet", "label": "Character feet", "reason": ""},
                    {"id": "keys", "label": "Keys", "reason": "Keys set"}],
          "start_ok": False, "blocking": ["connection", "character_feet"]}


class TestReadiness(unittest.TestCase):
    """G10 with the WP2 review's M1 / m1 / m3 (2026-12-09): the Dashboard's readiness line comes in the reply of
    dash.readiness, read-only, from the same report as the Start refusal and the setup wizard; nothing is pushed."""

    def test_the_line_of_a_report(self):
        self.assertEqual(DC.readiness_line(REPORT),
                         "Not ready to start: Game connection — Not connected to the game; Character feet")
        self.assertEqual(DC.readiness_line({**REPORT, "start_ok": True, "blocking": []}), "")
        self.assertEqual(DC.readiness_line({**REPORT, "blocking": ["gone"]}), "Not ready to start: gone")

    def test_an_unknown_verdict_is_never_shown_as_a_known_one(self):
        """m1: the onboarding error report (start_ok None, blocking []), a missing or non-bool start_ok, a "not ready"
        without a blocker, or no report at all read "could not be checked" - never "see Setup"."""
        for rep in ({"items": [], "start_ok": None, "blocking": [], "scope": "error", "error": "x"},
                    {"items": [], "blocking": []}, {**REPORT, "start_ok": 0}, {**REPORT, "start_ok": "false"},
                    {**REPORT, "blocking": []}, None, [], "report"):
            line = DC.readiness_line(rep)
            self.assertEqual(line, DC.NOT_CHECKED, rep); self.assertNotIn("see Setup", line)

    def test_dash_readiness_replies_and_pushes_nothing(self):
        """m3: the reply carries the line; no push on any channel (the wizard's "onboarding" state and its first-run
        opening are untouched), no statistics session started or changed, the controller only read."""
        r = Rig()
        r.step(frame=False)                                              # the map's session object exists
        asked = []
        r.c.farm.sp_readiness = lambda **kw: (asked.append(kw), REPORT)[1]
        before, pushes = r.snap(), list(r.ctx.pushes)
        self.assertEqual(r.h["dash.readiness"]({}), DC.readiness_reply(REPORT))
        self.assertEqual(json.loads(r.h["dash.readiness"]({}))["line"], DC.readiness_line(REPORT))
        r.c.farm.sp_readiness = lambda **kw: {**REPORT, "start_ok": True, "blocking": []}
        self.assertEqual(json.loads(r.h["dash.readiness"]({})), {"line": "", "fix": None, "caps": {}})
        self.assertEqual(asked, [{"check_input": True}] * 2)              # review M-3: always with game input
        self.assertEqual(r.ctx.pushes, pushes)
        self.assertEqual(r.snap(), before)
        self.assertEqual(r.c.touched, [])

    def test_refused_while_a_farm_run_is_active(self):
        """Re-check N1: the line answers a Start, so it is refused while a run is active, and fail-closed when the farm
        state cannot be read. The readiness check is not run, nothing is pushed."""
        r = Rig(farming=True)
        asked = []
        r.c.farm.sp_readiness = lambda **kw: asked.append(1) or REPORT
        with self.assertRaisesRegex(Rejected, "farm run is active"):
            r.h["dash.readiness"]({})
        r.c.farm.loop.fail = True
        with self.assertRaisesRegex(Rejected, "farm state could not be read"):
            r.h["dash.readiness"]({})
        r.c.farm.loop.fail = False; r.c.farm.loop.running = False             # the run ended: answered again
        self.assertEqual(r.h["dash.readiness"]({}), DC.readiness_reply(REPORT))
        self.assertEqual((asked, r.ctx.pushes), ([1], []))

    def test_w1_the_fix_step_is_the_start_refusals_step(self):
        """R-8: the reply names the Setup step of the FIRST blocker, the step readiness.refusal names for the Start
        refusal; nothing for a ready or unknown verdict, or a blocker no step fixes."""
        from msbot import readiness as RD
        rep = {"items": [{"id": "connection", "label": "Game connection", "reason": "Not connected", "fix": "connection"},
                         {"id": "character_feet", "label": "Character feet", "reason": "x", "fix": "feet"}],
               "start_ok": False, "blocking": ["character_feet", "connection"]}
        self.assertEqual(DC.readiness_fix(rep), "feet")
        self.assertEqual(DC.readiness_fix(rep), RD.refusal(rep)[1])
        self.assertIsNone(DC.readiness_fix({**rep, "start_ok": True, "blocking": []}))
        for bad in ({**rep, "start_ok": None}, {**rep, "blocking": []}, None, "report",
                    {**rep, "items": [{"id": "character_feet", "fix": "nowhere"}]},
                    {**rep, "items": [{"id": "character_feet", "fix": None}]}):
            self.assertIsNone(DC.readiness_fix(bad), bad)

    def test_w1_the_reply_of_a_real_report(self):
        """R-8 / C.4 on a REAL readiness.evaluate report (tests.test_readiness_013's fixtures): the line, the fix and
        each capability's row exactly as the report has them; nothing composed."""
        from msbot import readiness as RD
        from tests import test_readiness_013 as T
        case = T._Store("run")
        case.setUp()
        try:
            rep = case.report(T.installed())                          # the feet item blocks
        finally:
            case.doCleanups()
        got = json.loads(DC.readiness_reply(rep))
        self.assertEqual(got["line"], DC.readiness_line(rep))
        self.assertEqual(got["fix"], RD.refusal(rep)[1])
        self.assertEqual(got["fix"], "feet")
        self.assertEqual(set(got["caps"]), set(RD.CAP_IDS))
        for cap, iid in RD.CAP_IDS.items():
            it = next(i for i in rep["items"] if i["id"] == iid)
            self.assertEqual(got["caps"][cap], {"status": it["status"], "reason": it["reason"]})
        self.assertEqual(got["caps"]["combat"], {"status": RD.ACTION, "reason": "On - NOT READY: Character feet not calibrated"})
        self.assertEqual(json.loads(DC.readiness_reply({"items": [], "start_ok": None, "blocking": []})),
                         {"line": DC.NOT_CHECKED, "fix": None, "caps": {}})

    def test_m3_game_input_not_available(self):
        """Review M-3 (2026-12-10) on a REAL report: where this build sends no game input, the line names it (never
        "Ready to start"), no Fix this, and no capability reads ready."""
        from msbot import readiness as RD
        from tests import test_readiness_013 as T
        case = T._Store("run")
        case.setUp()
        try:
            rep = case.report(T.development(), rb8=T.LOADED, game_input=(False, T.CUSTOMER))
        finally:
            case.doCleanups()
        got = json.loads(DC.readiness_reply(rep))
        self.assertEqual((got["line"], got["fix"]), (f"Not ready to start: Game input — {RD.GAME_INPUT_OFF}", None))
        self.assertTrue(all(v == {"status": RD.UNAVAILABLE, "reason": RD.CAP_NO_INPUT} for v in got["caps"].values()))

    def test_r_m2_fix_this_names_the_first_blocker_that_has_a_step(self):
        """Review R-m2 on a REAL report: game input unavailable (no step fixes it) AND the feet not calibrated - the
        Dashboard still offers "Fix this: Character feet"; the line names both blockers in order."""
        from msbot import readiness as RD
        from tests import test_readiness_013 as T
        case = T._Store("run")
        case.setUp()
        try:
            rep = case.report(T.installed(), rb8=T.LOADED, game_input=(False, T.CUSTOMER))
        finally:
            case.doCleanups()
        self.assertEqual(rep["blocking"], ["game_input", "character_feet"])
        got = json.loads(DC.readiness_reply(rep))
        self.assertEqual(got["fix"], "feet")
        self.assertEqual(f"Fix this: {RD.STEP_TITLES[got['fix']]}", "Fix this: Character feet")
        self.assertTrue(got["line"].startswith(f"Not ready to start: Game input — {RD.GAME_INPUT_OFF}; Character feet — "),
                        got["line"])
        # synthetic: the steps of later blockers in order; none at all -> None
        rep = {"items": [{"id": "game_input", "label": "Game input", "reason": "x", "fix": None},
                         {"id": "connection", "label": "Game connection", "reason": "y", "fix": "connection"},
                         {"id": "character_feet", "label": "Character feet", "reason": "z", "fix": "feet"}],
               "start_ok": False, "blocking": ["game_input", "connection", "character_feet"]}
        self.assertEqual(DC.readiness_fix(rep), "connection")
        self.assertIsNone(DC.readiness_fix({**rep, "blocking": ["game_input"]}))

    def test_a_failed_check_reads_could_not_be_checked(self):
        r = Rig()

        def boom(**kw):
            raise RuntimeError("catalog unreadable")
        r.c.farm.sp_readiness = boom
        with self.assertLogs("msbot.ui.dashboard_commands", "ERROR"):
            self.assertEqual(r.h["dash.readiness"]({}), DC.NOT_CHECKED)
        self.assertEqual(r.ctx.pushes, [])


class TestPayload(unittest.TestCase):
    def test_idle_payload_is_unknown_not_zero(self):
        r = Rig()
        r.d.tick()
        ch, p = r.ctx.pushes[-1]
        self.assertEqual(ch, "dash")
        self.assertEqual(set(p), KEYS)
        self.assertEqual((p["schema"], p["state"], p["unknown"], p["partial"], p["mesos"]), (1, "idle", True, False, None))
        for k in FIGURES:
            self.assertIsNone(p[k], k)
        self.assertEqual((p["exp_reads"], p["exp_reads_ok"], p["read_errors"], p["excluded"]), (0, 0, 0, 0))

    def test_figures_unchanged_and_json_safe(self):
        s = ds.DashboardStats().snapshot()
        s = dataclasses.replace(s, state="running", session_s=1800.0, hp_pct=np.float64(60.0), mp_pct=float("nan"),
                                hp_status=ds.Status.OK, mp_status=ds.Status.EMPTY_OR_MISALIGNED, level=9, exp=77,
                                exp_pct=6.2, exp_gained=None, exp_gained_range=(1150, 1300), exp_per_hour=None,
                                exp_per_hour_range=(2300.0, float("inf")), levels_gained=None, levels_gained_min=1,
                                unknown=False, partial=False, unresolved="x", exp_reads=3, exp_reads_ok=2)
        p = DC.payload(s)
        json.dumps(p, allow_nan=False)
        self.assertEqual((p["hp_pct"], p["mp_pct"], p["hp_status"], p["mp_status"]),
                         (60.0, None, "OK", "EMPTY_OR_MISALIGNED"))
        self.assertIs(type(p["hp_pct"]), float)
        self.assertEqual((p["level"], p["exp"], p["exp_pct"], p["exp_gained"]), (9, 77, 6.2, None))
        self.assertEqual(p["exp_gained_range"], [1150, 1300])
        self.assertEqual(p["exp_per_hour_range"], [2300.0, None])           # no finite upper bound: a lower bound
        self.assertEqual((p["levels_gained"], p["levels_gained_min"], p["unresolved"]), (None, 1, "x"))


class TestSession(unittest.TestCase):
    def test_follows_the_farm_session(self):
        r = Rig()
        r.step(value=(1000, 1000, 50)); r.step()
        self.assertEqual(r.snap().state, "idle")                        # not farming: nothing is fed
        self.assertEqual(r.reader.calls, 0)
        r.c.farm.loop.running = True
        r.step(); r.step()                                               # farm start: a new session, frames fed
        s = r.snap()
        self.assertEqual((s.state, s.exp, s.level, s.exp_gained), ("running", 1000, 50, 0))
        r.step(value=(1500, 1500, 50)); r.step()
        s = r.snap()
        self.assertEqual((s.exp_gained, s.exp_gained_range, s.levels_gained), (500, (500, 500), 0))
        self.assertEqual((s.hp_pct, s.mp_pct), (60.0, 100.0))           # real bars, the customer's regions
        r.c.farm.loop.running = False
        r.step()
        s1 = r.snap()
        self.assertEqual((s1.state, s1.exp_gained), ("stopped", 500))   # the figures stay, the duration is frozen
        calls = r.reader.calls
        r.step(value=(9999, 9999, 51)); r.step()
        self.assertEqual(r.reader.calls, calls)                          # stopped: nothing more is fed
        self.assertEqual(r.snap(), s1)
        r.c.farm.loop.running = True
        r.step()                                                         # the next Start: a new session
        s = r.snap()
        self.assertEqual((s.state, s.unknown, s.exp_gained), ("running", True, None))
        self.assertEqual(len(r.made), 1)

    def test_each_frame_once(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50))
        for _ in range(6):
            r.step(frame=False)                                          # the worker has no newer frame
        self.assertEqual(r.reader.calls, 1)
        self.assertEqual(r.snap().exp_reads, 1)

    def test_frame_from_before_the_start_is_not_counted(self):
        r = Rig()
        r.c.worker.result = frame_result(1, r.clock.t - 0.2)            # captured before the farm started
        r.c.farm.loop.running = True
        r.clock.t += 0.25; r.d.tick()
        self.assertEqual(r.snap().exp_reads, 0)

    def test_game_not_in_front_reads_unknown(self):
        r = Rig(farming=True)
        r.step()
        s = r.snap()
        self.assertEqual((s.hp_pct, s.hp_status), (60.0, ds.Status.OK))
        r.step(foreground=False)                                         # another window's pixels are not read
        s = r.snap()
        self.assertEqual((s.hp_pct, s.mp_pct, s.hp_status, s.mp_status), (None, None, ds.Status.SKIPPED, ds.Status.SKIPPED))
        r.step(foreground=None)                                          # unknown foreground: read (as the farm loop)
        self.assertEqual(r.snap().hp_pct, 60.0)

    def test_capture_failed_frame_reads_unknown(self):
        r = Rig(farming=True)
        r.clock.t += 0.5
        r.c.worker.result = SimpleNamespace(obs=SimpleNamespace(frame_id=7, t=r.clock.t, foreground=True), image=None)
        r.d.tick()
        self.assertEqual((r.snap().hp_pct, r.snap().hp_status), (None, ds.Status.SKIPPED))

    def test_hp_mp_regions_follow_the_profile(self):
        r = Rig(controller=Controller(vitals=VitalsConfig()), farming=True)
        r.step()
        self.assertEqual((r.snap().hp_pct, r.snap().hp_status), (None, ds.Status.NOT_CONFIGURED))
        r.c.profile = SimpleNamespace(vitals=LAB_VITALS)                 # saved after a recalibration
        r.step()
        self.assertEqual((r.snap().hp_pct, r.snap().mp_pct), (60.0, 100.0))
        self.assertEqual(len(r.made), 1)                                 # the session's figures are kept

    def test_a_new_farm_loop_is_a_new_session(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step(); r.step(value=(1200, 1200, 50)); r.step()
        self.assertEqual(r.snap().exp_gained, 200)
        r.c.farm.loop = Loop(running=True)                               # FarmPanel replaced the loop (a restart)
        r.step()
        s = r.snap()
        self.assertEqual((s.state, s.exp_reads, s.exp_gained), ("running", 1, None))

    def test_unreadable_farm_state_changes_nothing(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step()
        r.c.farm.loop.fail = True
        r.step(); r.step()
        self.assertEqual(r.snap().state, "running")
        self.assertEqual(r.reader.calls, 4)                              # still fed
        self.assertEqual(r.d.errors, 0)

    def test_the_runs_attack_count_goes_with_each_frame(self):
        # owner, 2026-12-13: each frame is given with the run's count of sent attack bursts (the session's farm loop,
        # FarmStatus.attacks), from at most one loop snapshot per frame fed; unreadable -> None (unknown)
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50))                                   # the session started: its provider exists
        loop = r.c.farm.loop
        with mock.patch.object(r.d.stats, "update", wraps=r.d.stats.update) as up:
            loop.attacks, n = 3, loop.snapshots
            r.step()
            self.assertEqual((up.call_count, up.call_args.args[2]), (1, 3))
            self.assertEqual(loop.snapshots - n, 2)                      # the session check (_sync) + this frame's
            n = loop.snapshots
            r.step(frame=False)                                          # no newer frame: nothing fed, no snapshot
            self.assertEqual((up.call_count, loop.snapshots - n), (1, 1))
            loop.fail = True                                             # the loop's state cannot be read
            r.step()
            self.assertEqual((up.call_count, up.call_args.args[2]), (2, None))
            loop.fail = False
            loop.snapshot = lambda: SimpleNamespace(running=True)        # no attack count in the snapshot
            r.step()
            self.assertEqual((up.call_count, up.call_args.args[2]), (3, None))
        self.assertEqual(r.d.errors, 0)

    def test_switching_to_the_game_before_the_first_attack_is_exact(self):
        # through the host: 20 s with frames and the EXP bar unread before the first reading. No attack burst (count
        # 0): exact. An attack burst right after the start, or an unknown count (the earlier rule): a lower bound
        for attacks, partial in ((0, False), (1, True), (None, True)):
            with self.subTest(attacks=attacks):
                r = Rig(farming=True)
                r.c.farm.loop.attacks = None if attacks is None else 0
                r.step(value=None)                                       # the session starts at the run's count
                r.c.farm.loop.attacks = attacks
                for _ in range(39):
                    r.step(value=None)
                r.step(value=(1000, 1000, 50)); r.step(); r.step(value=(1200, 1200, 50)); r.step()
                s = r.snap()
                self.assertEqual((s.state, s.partial, s.exp_gained), ("running", partial, None if partial else 200))
                self.assertEqual(s.exp_gained_range, (200, None) if partial else (200, 200))

    def test_a_reset_during_a_run_counts_bursts_from_the_reset(self):
        # review MAJOR-1: dash.reset while farming, the run's count at 50; the bar then unread 7 s in front. No burst
        # after the reset -> exact; one burst after it -> a bound
        for later, partial in ((50, False), (51, True)):
            with self.subTest(later=later):
                r = Rig(farming=True)
                loop = r.c.farm.loop
                loop.attacks = 40
                r.step(value=(1000, 1000, 50)); r.step()
                loop.attacks = 50                                        # the bot fought before the reset
                r.step()
                n = loop.snapshots
                self.assertEqual(r.h["dash.reset"]({}), "new session started")
                self.assertEqual(loop.snapshots - n, 2)                  # the session check + the reset's count
                loop.attacks = later
                for _ in range(14):
                    r.step(value=None)
                r.step(value=(1200, 1200, 50)); r.step(); r.step(value=(1300, 1300, 50)); r.step()
                s = r.snap()
                self.assertEqual((s.state, s.partial, s.exp_gained), ("running", partial, None if partial else 100))

    def test_a_new_run_starts_the_session_with_its_own_count(self):
        # review MAJOR-1: a new run replacing the one the session followed: start() gets the count of the snapshot the
        # session check took of the new run (no extra snapshot); no burst since -> exact after 7 s unread
        r = Rig(farming=True)
        r.c.farm.loop.attacks = 50
        r.step(value=(1000, 1000, 50)); r.step()
        new = r.c.farm.loop = Loop(running=True)
        new.attacks = 7
        with mock.patch.object(r.d.stats, "start", wraps=r.d.stats.start) as start:
            r.step(value=None)
            self.assertEqual((start.call_count, start.call_args.args[1:]), (1, (7,)))
        self.assertEqual(new.snapshots, 2)                               # the session check + the frame's count
        for _ in range(13):
            r.step()
        r.step(value=(1200, 1200, 50)); r.step(); r.step(value=(1300, 1300, 50)); r.step()
        s = r.snap()
        self.assertEqual((s.partial, s.exp_gained), (False, 100))

    def test_the_stop_gets_the_runs_final_count(self):
        # review MINOR-1: the value stale for 7.5 s, no burst while unread, then the run stops. The stop gets the
        # count of the snapshot the session check took (no extra one): unchanged -> exact; a burst right before the
        # stop -> a bound; the loop replaced by another (its snapshot is not the run's) -> unknown -> a bound
        for case, partial in (("same", False), ("burst", True), ("replaced", True)):
            with self.subTest(case=case):
                r = Rig(farming=True)
                loop = r.c.farm.loop
                loop.attacks = 3
                r.step(value=(1000, 1000, 50)); r.step(); r.step(value=(1200, 1200, 50)); r.step()
                for _ in range(14):
                    r.step(value=None)
                n = loop.snapshots
                if case == "replaced":
                    r.c.farm.loop = Loop()
                    r.c.farm.loop.attacks = 3
                else:
                    loop.attacks = 4 if case == "burst" else 3
                    loop.running = False
                r.step()
                self.assertEqual(loop.snapshots - n, 0 if case == "replaced" else 1)
                s = r.snap()
                self.assertEqual((s.state, s.partial, s.exp_gained), ("stopped", partial, None if partial else 200))

    def test_map_change_is_a_new_session_object_sent_at_once(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step()
        old = r.d.stats
        r.c = r.ctx.controller = Controller()                            # Change map: another controller
        r.clock.t += 0.25; r.d.tick()
        self.assertEqual(old.snapshot().state, "stopped")
        self.assertIsNot(r.d.stats, old)
        self.assertEqual(r.ctx.last()["state"], "idle")                  # pushed at once, not after a second
        r.ctx.controller = None                                          # back to the map chooser
        n = len(r.ctx.pushes)
        for _ in range(8):
            r.clock.t += 0.5; r.d.tick()
        self.assertEqual(len(r.ctx.pushes), n)

    def test_push_at_most_once_per_second(self):
        r = Rig(farming=True)
        start, times = r.clock.t + 0.25, []
        for i in range(40):
            r.step(dt=0.25, value=(1000 + 10 * (i // 2), 1000 + 10 * (i // 2), 50))
            if len(r.ctx.pushes) > len(times):
                times.append(r.clock.t)
        self.assertGreaterEqual(len(times), 9)
        self.assertTrue(all(b - a >= DC.PUSH_S - 1e-9 for a, b in zip(times, times[1:])), times)
        p = r.ctx.last()
        self.assertEqual(p["state"], "running")
        self.assertAlmostEqual(p["session_s"], times[-1] - start, places=6)   # the duration at that push

    def test_each_push_is_numbered_and_time_stamped(self):
        """G9 (display honesty, 2026-12-09): seq 1, 2, ... per Dashboard, counted only for a push that was sent, and
        the wall-clock time of the push, so that the page can tell a silent channel from a quiet session."""
        wall = [1.7e9]
        r = Rig(farming=True)
        r.d.wall = lambda: wall[0]
        seqs = []
        for i in range(6):
            wall[0] += 1.0
            r.step(dt=1.0, value=(1000, 1000, 50))
            seqs.append((r.ctx.last()["seq"], r.ctx.last()["wall_ms"]))
        self.assertEqual([s for s, _ in seqs], list(range(seqs[0][0], seqs[0][0] + 6)))
        self.assertEqual(seqs[0][0], 1 + (len(r.ctx.pushes) - 6))
        self.assertEqual(seqs[-1][1], wall[0] * 1000)
        n = r.d.seq
        r.ctx.fail = True
        with self.assertLogs("msbot.ui.dashboard_commands", "ERROR"):
            r.step(dt=1.0)
        self.assertEqual(r.d.seq, n)                                     # not sent: not counted
        r.ctx.fail = False
        r.step(dt=1.0)
        self.assertEqual(r.ctx.last()["seq"], n + 1)
        p = DC.payload(ds.DashboardStats().snapshot())                  # the payload alone: no push number or time
        self.assertEqual((p["seq"], p["wall_ms"]), (0, None))

    def test_snapshot_or_send_failure_is_skipped_never_raised(self):
        class Broken:
            vitals = VitalsConfig()

            def snapshot(self, now=None):
                raise RuntimeError("no snapshot")

            def __getattr__(self, name):
                return lambda *a, **k: True
        r = Rig()
        r.d.factory = lambda vitals: Broken()
        r.d.controller = None                                            # re-attach with the broken provider
        with self.assertLogs("msbot.ui.dashboard_commands", "ERROR") as logs:
            for _ in range(4):
                r.clock.t += 1.0; r.d.tick()
        self.assertEqual(len(logs.records), 1)                            # logged once, counted every time
        self.assertEqual((r.ctx.pushes, r.d.errors), ([], 4))
        with self.assertRaisesRegex(Rejected, "not available"):
            r.h["dash.state"]({})
        r2 = Rig()
        r2.ctx.fail = True
        with self.assertLogs("msbot.ui.dashboard_commands", "ERROR"):
            r2.d.tick()
        self.assertEqual(r2.d.errors, 1)


class TestCommands(unittest.TestCase):
    def test_state_pushes_now(self):
        r = Rig()
        r.d.tick()
        n = len(r.ctx.pushes)
        r.clock.t += 0.1
        self.assertEqual(r.h["dash.state"]({}), "sent")
        self.assertEqual(len(r.ctx.pushes), n + 1)
        self.assertEqual(r.ctx.last()["state"], "idle")

    def test_reset_while_farming_starts_a_new_session(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step(); r.step(value=(1300, 1300, 50)); r.step()
        self.assertEqual(r.snap().exp_gained, 300)
        r.clock.t += 0.1
        self.assertEqual(r.h["dash.reset"]({}), "new session started")
        p = r.ctx.last()
        self.assertEqual((p["state"], p["unknown"], p["exp_gained"], p["exp_reads"], p["session_s"]),
                         ("running", True, None, 0, 0.0))
        r.step(); r.step()                                               # counting goes on from now
        self.assertEqual((r.snap().exp, r.snap().exp_gained), (1300, 0))

    def test_reset_when_not_farming_goes_back_to_unknown(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50)); r.step()
        r.c.farm.loop.running = False
        r.clock.t += 0.1                                                 # the farm stopped since the last tick
        self.assertEqual(r.h["dash.reset"]({}), "session statistics cleared")
        p = r.ctx.last()
        self.assertEqual((p["state"], p["unknown"], p["session_s"], p["exp"]), ("idle", True, None, None))


class TestSessionLog(unittest.TestCase):
    """0.1.6 settings (A4): the session's figures in the app's existing log (logger msbot.ui.dashboard_commands, under
    "msbot": msbot.diagnostics.setup_logging's size-bounded RotatingFileHandler) - one INFO line when the session's
    statistics stop and one every LOG_S while it runs, the snapshot's own figures unchanged."""

    def lines(self, cm):
        return [r.getMessage() for r in cm.records if r.name == DC.log.name and r.levelname == "INFO"]

    def test_one_line_a_minute_while_running_and_one_at_the_stop_with_the_snapshots_figures(self):
        r = Rig(farming=True)
        with self.assertLogs(DC.log, "INFO") as cm:
            r.step(value=(1000, 1000, 50))
            for _ in range(int(DC.LOG_S / 0.5) - 2):                       # just under a minute: nothing yet
                r.step(frame=False)
            DC.log.info("marker")                                           # (assertLogs needs one record)
            self.assertEqual(self.lines(cm), ["marker"])
            r.step(frame=False); r.step(value=(1500, 1500, 50))             # a minute after the start
            running = self.lines(cm)[1:]
            self.assertEqual(len(running), 1)
            self.assertEqual(running[0], DC.stats_line(r.d.stats.snapshot(r.d._log_at - DC.LOG_S), "running"))
            for _ in range(10):
                r.step(frame=False)
            self.assertEqual(len(self.lines(cm)), 2)                       # not again within the minute
            r.c.farm.loop.running = False
            r.step(frame=False)
            stopped = self.lines(cm)[2:]
        s = r.snap()
        self.assertEqual(stopped, [DC.stats_line(s, "stopped")])
        self.assertTrue(stopped[0].startswith("session statistics (stopped): session_s="), stopped)
        for k in DC.LOG_FIGURES:
            self.assertIn(f"{k}={getattr(s, k)!r}", stopped[0])
        self.assertEqual(r.d.errors, 0)

    def test_unknown_figures_stay_none(self):
        r = Rig(farming=True)
        r.step(frame=False)
        with self.assertLogs(DC.log, "INFO") as cm:
            r.c.farm.loop.running = False
            r.step(frame=False)
        line, = self.lines(cm)
        for k in ("exp_gained", "exp_gained_range", "levels_gained", "exp_per_hour", "level", "exp_pct"):
            self.assertIn(f"{k}=None", line)

    def test_every_end_of_a_session_logs_once_and_nothing_while_not_farming(self):
        r = Rig()
        with self.assertNoLogs(DC.log, "INFO"):
            for _ in range(300):
                r.step(frame=False)                                         # not farming: no line, ever
        r.c.farm.loop.running = True
        r.step(value=(1000, 1000, 50))
        with self.assertLogs(DC.log, "INFO") as cm:
            r.c.farm.loop = Loop(running=True)                              # a new run replaced it
            r.step(frame=False)
            r.c = r.ctx.controller = Controller(); r.c.farm.loop.running = True   # Change map while farming
            r.clock.t += 0.25; r.d.tick()
            r.d.close()                                                     # the shell closes while farming
        self.assertEqual([ln.split(":")[0] for ln in self.lines(cm)],
                         ["session statistics (ended, a new run started)", "session statistics (stopped)",
                          "session statistics (stopped)"])

    def test_a_snapshot_that_cannot_be_taken_is_counted_never_raised(self):
        r = Rig(farming=True)
        r.step(value=(1000, 1000, 50))
        r.c.farm.loop.running = False
        with mock.patch.object(r.d.stats, "snapshot", side_effect=RuntimeError("x")), \
                self.assertLogs(DC.log, "ERROR"):
            r.step(frame=False)
        self.assertGreaterEqual(r.d.errors, 1); self.assertFalse(r.d.farming)       # counted, the stop done


class TestPrivacyAndInput(unittest.TestCase):
    def test_no_frame_is_kept(self):
        r = Rig(farming=True)
        frame = lab_bars("lab_4160")
        ref = weakref.ref(frame)
        r.step(value=(1000, 1000, 50), image=frame)
        r.step(frame=False)
        r.h["dash.state"]({})
        r.c.worker.result = None                                         # the worker moved on
        del frame
        gc.collect()
        self.assertIsNone(ref())

    def test_no_disk_write_and_the_controller_is_only_read(self):
        r = Rig(farming=True)
        calls = []

        def spy(name):
            return lambda *a, **k: calls.append(name)
        patches = [mock.patch.object(builtins, "open", spy("open")), mock.patch.object(cv2, "imwrite", spy("imwrite")),
                   mock.patch.object(np, "save", spy("np.save")), mock.patch.object(os, "replace", spy("os.replace")),
                   mock.patch.object(os, "remove", spy("os.remove")), mock.patch.object(os, "makedirs", spy("makedirs"))]
        frames = [lab_bars("lab_4160") for _ in range(2)]
        for p in patches:
            p.start()
        try:
            for i in range(12):
                r.step(value=(1000 + 100 * (i // 2), 1000 + 100 * (i // 2), 50), image=frames[i % 2])
            r.h["dash.state"]({}); r.h["dash.reset"]({})
            r.c.farm.loop.running = False
            r.step()
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(calls, [])
        self.assertEqual(r.c.touched, [])                         # profile, farm.loop, worker, store only: no key path
        self.assertEqual(r.d.errors, 0)


if __name__ == "__main__":
    unittest.main()
