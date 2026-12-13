"""v0.1.7 phone notifications (msbot/run_notices.py, msbot/notify.py, the farm panel's hooks): the run's started /
finished / periodic status pushes, the user's preferences (defaults, compatibility, rollback to 0.1.6), the honest
delivery status, the plain-words failure reasons, no duplicates and no completion + stop push for one end. Offline: the
transport is always a mock (self.push) or a fake opener - nothing ever reaches ntfy.sh."""
import importlib
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from msbot import notify
from msbot import run_notices as RN

ROOT = Path(__file__).resolve().parents[1]
TOPIC = "msbot-abcdef123456"


def snap(exact=None, rng=None, level=None, state="running"):
    return SimpleNamespace(exp_gained=exact, exp_gained_range=rng, level=level, state=state)


class TestPrefs(unittest.TestCase):
    def test_defaults_when_nothing_is_saved_and_for_values_not_understood(self):
        d = {"started": True, "finished": True, "stops": True, "status": False, "status_min": 15}
        self.assertEqual(RN.prefs({}), d); self.assertEqual(RN.prefs(None), d); self.assertEqual(RN.prefs([1]), d)
        self.assertEqual(RN.prefs({"window_title": "MapleStory", "ntfy_topic": TOPIC}), d)       # a 0.1.6 file
        bad = {"notify_started": "no", "notify_finished": 0, "notify_stops": None, "notify_status": 1,
               "notify_status_min": 20}
        self.assertEqual(RN.prefs(bad), d)
        self.assertEqual(RN.prefs({"notify_status_min": True}), d)                               # bool is not 15
        self.assertEqual(RN.prefs({"notify_started": False, "notify_status": True, "notify_status_min": 60}),
                         {**d, "started": False, "status": True, "status_min": 60})

    def test_wanted_follows_the_preference_and_the_alarms_are_always_on(self):
        off = {"notify_started": False, "notify_finished": False, "notify_stops": False, "notify_status": False}
        for kind in (RN.STARTED, RN.FINISHED, RN.STOPPED, RN.STATUS):
            self.assertFalse(RN.wanted(off, kind), kind)
        for kind in (RN.KEY, RN.LIE_DETECTOR, RN.WRONG_MAP, RN.TEST):
            self.assertTrue(RN.wanted(off, kind), kind)
        self.assertTrue(RN.wanted({}, RN.STARTED)); self.assertFalse(RN.wanted({}, RN.STATUS))

    def test_setting_changes_are_checked_strictly(self):
        self.assertEqual(RN.setting_changes({"status": True, "status_min": 30}),
                         {"notify_status": True, "notify_status_min": 30})
        for bad in (None, {}, [], {"x": True}, {"started": 1}, {"status_min": 45}, {"status_min": "15"},
                    {"status_min": False}, {"started": True, "other": 1}):
            with self.assertRaises(ValueError, msg=bad):
                RN.setting_changes(bad)


class TestTexts(unittest.TestCase):
    def test_duration_as_the_dashboard(self):
        for s, want in ((0, "0 s"), (45.9, "45 s"), (60, "1 min"), (750, "12 min"), (3599, "59 min"),
                        (3600, "1 h 00 min"), (3930, "1 h 05 min"), (36000, "10 h 00 min")):
            self.assertEqual(RN.duration_text(s), want, s)
        for s in (None, -1, float("nan"), float("inf"), True, "5"):
            self.assertIsNone(RN.duration_text(s), s)

    def test_exp_is_never_more_certain_than_the_dashboard(self):
        self.assertIsNone(RN.exp_text(None))                                         # no statistics: not mentioned
        self.assertEqual(RN.exp_text(snap(exact=12345)), "12,345")
        self.assertEqual(RN.exp_text(snap(exact=0)), "0")
        self.assertEqual(RN.exp_text(snap(rng=(12000.4, 12499.2))), "12,000-12,500")
        self.assertEqual(RN.exp_text(snap(rng=(500, 500))), "500")
        self.assertEqual(RN.exp_text(snap(rng=(12000, None))), "at least 12,000")
        self.assertEqual(RN.exp_text(snap()), "not read yet")
        self.assertEqual(RN.exp_text(snap(rng=(None, None))), "not read yet")
        self.assertEqual(RN.exp_text(snap(rng="bad")), "not read yet")

    def test_the_texts(self):
        self.assertEqual(RN.started_text(1800), "Smart Patrol started. It stops by itself after 30 min.")
        self.assertEqual(RN.started_text(None), "Smart Patrol started.")
        self.assertEqual(RN.finished_text(1805, snap(exact=12345, level=87)),
                         "Session time is over: Smart Patrol stopped after 30 min. EXP gained: 12,345. Level 87.")
        self.assertEqual(RN.finished_text(None, None), "Session time is over: Smart Patrol stopped.")
        self.assertEqual(RN.status_text(2700, False, snap(rng=(12000, None), level=87)),
                         "Running for 45 min. EXP gained: at least 12,000. Level 87.")
        self.assertEqual(RN.status_text(2700, True, None),
                         "Paused - MapleStory is not in focus (45 min since the start).")
        self.assertEqual(RN.status_text(2700, False, snap()), "Running for 45 min. EXP gained: not read yet.")

    def test_status_timing(self):
        self.assertFalse(RN.status_due(100 + 899, 100, None, 15)); self.assertTrue(RN.status_due(100 + 900, 100, None, 15))
        self.assertFalse(RN.status_due(5000, 100, 4000, 30)); self.assertTrue(RN.status_due(5800, 100, 4000, 30))

    def test_dashboard_figures_only_for_this_session(self):
        mine, other = object(), object()
        s = snap(exact=5, state="running")
        dash = SimpleNamespace(controller=mine, clock=lambda: 1.0, stats=SimpleNamespace(snapshot=lambda now: s))
        self.assertIs(RN.dashboard_figures(dash, mine), s)
        self.assertIsNone(RN.dashboard_figures(dash, other))
        self.assertIsNone(RN.dashboard_figures(None, mine))
        idle = SimpleNamespace(controller=mine, clock=lambda: 1.0, stats=SimpleNamespace(snapshot=lambda now: snap(state="idle")))
        self.assertIsNone(RN.dashboard_figures(idle, mine))
        broken = SimpleNamespace(controller=mine, clock=lambda: 1 / 0, stats=SimpleNamespace(snapshot=lambda now: s))
        self.assertIsNone(RN.dashboard_figures(broken, mine))                       # never raises


class TestDelivery(unittest.TestCase):
    def test_the_last_notification_and_its_result(self):
        d = RN.Delivery(clock=lambda: 0.0)
        self.assertIsNone(d.last())
        t1 = d.begin(RN.STARTED)
        self.assertEqual((d.last()["kind"], d.last()["label"], d.last()["state"]), ("started", "Session started", "sending"))
        d.done(t1, True, "HTTP 200")
        self.assertEqual((d.last()["state"], d.last()["detail"]), ("sent", ""))
        t2 = d.begin(RN.STATUS); t3 = d.begin(RN.FINISHED)
        d.done(t2, False, "late")                                                    # an older result: not shown
        self.assertEqual((d.last()["kind"], d.last()["state"]), ("finished", "sending"))
        d.done(t3, False, "timed out after 8 s (no answer from ntfy.sh)")
        self.assertEqual((d.last()["state"], d.last()["detail"]), ("failed", "timed out after 8 s (no answer from ntfy.sh)"))
        d.failed(RN.STOPPED, RN.NO_CHANNEL)
        self.assertEqual((d.last()["kind"], d.last()["state"], d.last()["detail"]), ("stopped", "failed", "channel not set"))
        self.assertRegex(d.last()["at"], r"^\d\d:\d\d:\d\d$")
        last = d.last(); last["state"] = "x"; self.assertEqual(d.last()["state"], "failed")   # a copy


class Response:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestTransport(unittest.TestCase):
    """notify.push with a fake opener: nothing leaves the process."""

    def send(self, effect, **kw):
        calls, done = [], []

        def opener(req, timeout):
            calls.append((req, timeout))
            if isinstance(effect, BaseException):
                raise effect
            return Response(effect)
        r = notify.push(TOPIC, "t", "m", opener=opener, wait=True, on_done=lambda ok, d: done.append((ok, d)), **kw)
        return r, calls, done

    def test_sent_means_accepted_by_ntfy(self):
        r, calls, done = self.send(200, tags="checkered_flag", priority="default")
        self.assertEqual(r, (True, "HTTP 200")); self.assertEqual(done, [(True, "HTTP 200")])
        req, timeout = calls[0]
        self.assertEqual(timeout, 8); self.assertEqual(req.get_header("Tags"), "checkered_flag")
        self.assertEqual(req.get_header("Priority"), "default")
        r, calls, _ = self.send(200)
        self.assertEqual((calls[0][0].get_header("Tags"), calls[0][0].get_header("Priority")), ("rotating_light", "urgent"))

    def test_failure_reasons_in_plain_words(self):
        cases = (
            (urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None),
             "ntfy.sh answered HTTP 429 (too many messages - try again later)"),
            (urllib.error.HTTPError("u", 500, "Internal Server Error", {}, None),
             "ntfy.sh answered HTTP 500 (Internal Server Error)"),
            (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")),
             "no internet connection (ntfy.sh could not be found)"),
            (TimeoutError("timed out"), "timed out after 8 s (no answer from ntfy.sh)"),
            (urllib.error.URLError(TimeoutError("timed out")), "timed out after 8 s (no answer from ntfy.sh)"),
            (urllib.error.URLError(ConnectionRefusedError(10061, "refused")), "ntfy.sh refused the connection"),
            (ConnectionResetError(10054, "reset"), "the connection to ntfy.sh was interrupted"),
            (ValueError("bad"), "ValueError: bad"),
        )
        for exc, want in cases:
            with self.subTest(want):
                r, _, done = self.send(exc)
                self.assertEqual(r, (False, want)); self.assertEqual(done, [(False, want)])
        r, _, _ = self.send(503)
        self.assertEqual(r, (False, "ntfy.sh answered HTTP 503"))

    def test_no_channel_sends_nothing(self):
        opener = mock.Mock()
        self.assertEqual(notify.push("", "t", "m", opener=opener, wait=True), (False, "no valid channel name set"))
        self.assertIsNone(notify.push("bad name!", "t", "m", opener=opener))
        opener.assert_not_called()

    def test_a_failing_result_recorder_never_breaks_the_push(self):
        def opener(req, timeout):
            return Response(200)
        with self.assertLogs("msbot.notify", "ERROR"):
            self.assertEqual(notify.push(TOPIC, "t", "m", opener=opener, wait=True, on_done=lambda ok, d: 1 / 0),
                             (True, "HTTP 200"))

    def test_never_blocks_the_caller(self):
        gate = threading.Event(); self.addCleanup(gate.set)

        def opener(req, timeout):
            gate.wait(5); return Response(200)
        t0 = time.monotonic()
        th = notify.push(TOPIC, "t", "m", opener=opener)
        self.assertLess(time.monotonic() - t0, 0.5); self.assertTrue(th.daemon)
        gate.set(); th.join(2)


class TestRollback(unittest.TestCase):
    """A config.json saved by this version still loads with the RELEASED 0.1.6 ConfigStore (tag release-0.1.6), and a
    0.1.6 save keeps the new preferences (it writes the whole settings dict back)."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)

    def old_config(self):
        pkg = self.d / "msbot016"; pkg.mkdir()
        for name in ("config", "release"):
            try:
                src = subprocess.run(["git", "show", f"release-0.1.6:msbot/{name}.py"], cwd=ROOT, capture_output=True,
                                     check=True).stdout
            except (OSError, subprocess.CalledProcessError) as e:
                self.skipTest(f"tag release-0.1.6 not available ({e})")
            (pkg / f"{name}.py").write_bytes(src)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        sys.path.insert(0, str(self.d))
        self.addCleanup(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.split(".")[0] == "msbot016"])
        self.addCleanup(sys.path.remove, str(self.d))
        return importlib.import_module("msbot016.config")

    def test_the_released_0_1_6_reads_and_keeps_a_new_config(self):
        from msbot.config import ConfigStore
        old = self.old_config()
        data = self.d / "data"
        new_prefs = {"notify_started": False, "notify_finished": True, "notify_stops": False, "notify_status": True,
                     "notify_status_min": 30}
        ConfigStore(data).save_app({"window_title": "MapleStory", "active_profile": "default", "ntfy_topic": TOPIC,
                                    **new_prefs})
        s = old.ConfigStore(data).load_app()
        self.assertEqual(s["ntfy_topic"], TOPIC)                                     # the channel works as before
        self.assertEqual({k: s[k] for k in new_prefs}, new_prefs)
        self.assertEqual([p.name for p in data.iterdir() if p.name != "profiles"], ["config.json"])   # no quarantine
        old.ConfigStore(data).save_app(dict(s, window_title="MapleStory"))           # 0.1.6 MainWindow's save
        back = ConfigStore(data).load_app()
        self.assertEqual(RN.prefs(back), {"started": False, "finished": True, "stops": False, "status": True,
                                          "status_min": 30})
        self.assertEqual(back["ntfy_topic"], TOPIC)
        # and a 0.1.6 file (no preferences) gives the defaults here
        (data / "config.json").write_text(json.dumps({"window_title": "MapleStory", "ntfy_topic": TOPIC}), encoding="utf-8")
        self.assertEqual(RN.prefs(ConfigStore(data).load_app()), RN.prefs({}))


# ------------------------------------------------------------------------------------------- the farm panel's hooks
try:
    from tests.test_f13_app_wiring import _Panel, pump
    HAVE_PANEL = True
except Exception:                                                   # pragma: no cover - PySide6 missing
    HAVE_PANEL = False
    _Panel = unittest.TestCase

STARTED, FINISHED, STATUS, STOPPED = ("MapleStory: Smart Patrol started", "MapleStory: Smart Patrol finished",
                                      "MapleStory: Smart Patrol status", "MapleStory: Smart Patrol stopped")


@unittest.skipUnless(HAVE_PANEL, "PySide6 not installed")
class TestPanelNotices(_Panel):
    def panel(self, channel="chan", **prefs):
        w = self.make(); f = w.farm
        f.settings_model.set("alert_topic", channel)
        w.settings.update({RN.SETTING[k]: v for k, v in prefs.items()})
        f.push = mock.Mock(side_effect=lambda *a, **k: self.calls.append(f"push {a[1]}"))
        return w, f

    def titles(self, f):
        return [c[0][1] for c in f.push.call_args_list]

    def test_started_once_after_the_whole_start_chain(self):
        w, f = self.panel()
        run = self.started(); pump(lambda: False, 0.3)                   # more refreshes: still one
        self.assertEqual(self.titles(f), [STARTED])
        self.assertGreater(self.calls.index(f"push {STARTED}"), self.calls.index("run.start"))
        self.assertGreater(self.calls.index(f"push {STARTED}"), self.calls.index("F12.start"))
        a, kw = f.push.call_args
        self.assertEqual(a[0], "chan"); self.assertTrue(a[2].startswith("Smart Patrol started. It stops by itself after"))
        self.assertEqual((kw["priority"], kw["tags"]), ("default", "arrow_forward"))
        self.assertEqual(f.delivery.last()["state"], "sending")
        kw["on_done"](True, "HTTP 200")                                  # the push thread's result
        self.assertEqual((f.delivery.last()["kind"], f.delivery.last()["state"]), ("started", "sent"))
        f.stop_farm("stopped by user (STOP FARM)")                       # the user's Stop: nothing more
        self.assertTrue(pump(lambda: f._sp is None, 3)); pump(lambda: False, 0.2)
        self.assertEqual(self.titles(f), [STARTED]); self.assertFalse(run.snapshot().running)

    def test_a_refused_start_sends_nothing(self):
        w, f = self.panel()
        self.run_start_error = RuntimeError("boom")
        f.start_farm(); pump(lambda: False, 0.2)
        self.assertIsNone(f._sp); f.push.assert_not_called()

    def test_started_off(self):
        w, f = self.panel(started=False)
        self.started(); f.push.assert_not_called(); self.assertIsNone(f.delivery.last())
        f.stop_farm("stopped by user (STOP FARM)")

    def test_no_channel_sends_nothing_and_says_so(self):
        w, f = self.panel(channel="")
        self.started(); f.push.assert_not_called()
        self.assertEqual((f.delivery.last()["kind"], f.delivery.last()["state"], f.delivery.last()["detail"]),
                         ("started", "failed", "channel not set"))
        f.stop_farm("stopped by user (STOP FARM)")

    def test_the_time_limit_sends_one_completion_and_no_stop_push(self):
        w, f = self.panel()
        f.session_stats = lambda: snap(rng=(12000, None), level=87, state="stopped")
        run = self.started(); f.push.reset_mock()
        f._sp["t0"] -= 1805                                              # it ran 30 min
        run.own_stop("session time limit 1800 s")
        self.assertTrue(pump(lambda: f._sp is None, 5), self.calls); pump(lambda: False, 0.3)
        self.assertEqual(self.titles(f), [FINISHED])
        a, kw = f.push.call_args
        self.assertEqual(a[2], "Session time is over: Smart Patrol stopped after 30 min. EXP gained: at least 12,000. "
                               "Level 87.")
        self.assertEqual(kw["tags"], "checkered_flag")

    def test_the_start_time_is_taken_before_the_run_starts(self):
        """So a run ended by its time limit (the session counts from inside run.start) never reads shorter than it."""
        w, f = self.panel()
        made, seen = f.sp_run_factory, {}

        def factory(*a, **kw):
            run = made(*a, **kw); start = run.start

            def timed(*a2, **kw2):
                seen["t"] = time.monotonic(); return start(*a2, **kw2)
            run.start = timed
            return run
        f.sp_run_factory = factory
        self.started()
        self.assertLessEqual(f._sp["t0"], seen["t"])
        f.stop_farm("stopped by user (STOP FARM)")

    def test_completion_off_sends_nothing_at_the_time_limit(self):
        w, f = self.panel(finished=False)
        run = self.started(); f.push.reset_mock()
        run.own_stop("session time limit 300 s")
        self.assertTrue(pump(lambda: f._sp is None, 5)); pump(lambda: False, 0.3)
        f.push.assert_not_called()

    def test_one_push_per_end_in_either_order(self):
        """A completion and a stop push never both fire for one end: the run's ONE push (sp["pushed"])."""
        w, f = self.panel()
        for first, second, want in (("session time limit 300 s", "character lost", FINISHED),
                                    ("character lost", "session time limit 300 s", STOPPED)):
            with self.subTest(first):
                sp = {"pushed": False, "t0": f.clock() - 300}
                f.push.reset_mock()
                f._sp_push(first, sp); f._sp_push(second, sp); f._sp_push(first, sp)
                self.assertEqual(self.titles(f), [want])
        f.push.reset_mock()
        f._sp_push("session time limit 300 s")                          # no run: no completion
        f.push.assert_not_called()

    def test_unexpected_stops_can_be_switched_off(self):
        w, f = self.panel(stops=False)
        run = self.started(); f.push.reset_mock()
        run.own_stop("character lost (no character for 3.0 s) - stopped")
        self.assertTrue(pump(lambda: f._sp is None, 5)); pump(lambda: False, 0.3)
        f.push.assert_not_called()

    def test_unexpected_stops_by_default_as_before(self):
        w, f = self.panel()                                              # default: on, unchanged text and title
        run = self.started(); f.push.reset_mock()
        run.own_stop("character lost (no character for 3.0 s) - stopped")
        self.assertTrue(pump(lambda: f._sp is None, 5)); pump(lambda: False, 0.3)
        self.assertEqual([c[0][1:] for c in f.push.call_args_list],
                         [(STOPPED, "character lost (no character for 3.0 s) - stopped")])
        self.assertEqual(f.push.call_args.kwargs.keys(), {"on_done"})      # priority / tags as before (defaults)
        self.assertEqual(f.delivery.last()["kind"], "stopped")

    def test_a_pending_key_note_is_pushed_even_with_stops_off(self):
        from msbot.farm.input import stop_text
        from tests.test_stuck_key_part_a import away_release
        w, f = self.panel(stops=False)
        run = self.started(); f.push.reset_mock()
        text = stop_text("character lost", away_release("A")[4])
        f._sp_push(text)
        self.assertEqual(len(f.push.call_args_list), 1)
        self.assertTrue(f.push.call_args[0][2].startswith("KEY MAY STILL BE DOWN"))
        self.assertEqual(f.delivery.last()["kind"], "key")
        f.stop_farm("stopped by user (STOP FARM)")

    def test_periodic_status(self):
        w, f = self.panel(status=True, status_min=15)
        run = self.started(); f.push.reset_mock(); sp = f._sp
        pump(lambda: False, 0.3); f.push.assert_not_called()              # not due yet
        sp["t0"] -= 15 * 60 + 1                                          # 15 min after the start
        self.assertTrue(pump(lambda: f.push.call_count >= 1, 3))
        pump(lambda: False, 0.3)
        self.assertEqual(self.titles(f), [STATUS])                       # once per interval
        a, kw = f.push.call_args
        self.assertTrue(a[2].startswith("Running for 15 min."), a[2]); self.assertEqual(kw["priority"], "low")
        sp["status_at"] -= 15 * 60; sp["t0"] -= 15 * 60                  # 30 min after the start
        with run._status_lock:
            run.status.reason = "game window is not in front - all keys released"
        self.assertTrue(pump(lambda: f.push.call_count >= 2, 3))
        self.assertTrue(f.push.call_args[0][2].startswith("Paused - MapleStory is not in focus (30 min"),
                        f.push.call_args[0][2])
        f.stop_farm("stopped by user (STOP FARM)")
        self.assertTrue(pump(lambda: f._sp is None, 3))
        sp["status_at"] -= 3600
        f._status_push(sp); pump(lambda: False, 0.3)                    # the run ended: never again
        self.assertEqual(self.titles(f), [STATUS, STATUS])

    def test_no_status_during_the_start_or_after_a_stop_push(self):
        w, f = self.panel(status=True)
        f._sp = sp = {"run": None, "t0": f.clock() - 7200}               # the start chain is still going
        f._status_push(sp); f._sp = None
        run = self.started(); f.push.reset_mock(); sp = f._sp
        sp["t0"] -= 7200; sp["pushed"] = True                            # a stop push claimed the run
        f._status_push(sp); pump(lambda: False, 0.2)
        f.push.assert_not_called()
        sp["pushed"] = False
        self.assertTrue(pump(lambda: f.push.call_count >= 1, 3))         # the control: due and allowed
        f.stop_farm("stopped by user (STOP FARM)")

    def test_status_off_by_default(self):
        w, f = self.panel()
        run = self.started(); f.push.reset_mock()
        f._sp["t0"] -= 7200
        pump(lambda: False, 0.4); f.push.assert_not_called()
        f.stop_farm("stopped by user (STOP FARM)")

    def test_preferences_are_saved_next_to_the_channel(self):
        w, f = self.panel()
        self.assertEqual(f.notify_prefs(), RN.prefs({}))
        f.save_notify_prefs({"status": True, "status_min": 60})
        app = self.store.load_app()
        self.assertEqual((app["notify_status"], app["notify_status_min"]), (True, 60))
        with self.assertRaises(ValueError):
            f.save_notify_prefs({"status_min": 5})
        self.assertEqual(self.store.load_app()["notify_status_min"], 60)


if __name__ == "__main__":
    unittest.main()
