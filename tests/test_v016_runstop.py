"""0.1.6 run-stop fix (owner, 2026-12-13): SmartPatrolRun._end (msbot/smart_patrol/app_run.py) runs EVERY step of the
run's stop even when an earlier one raised - OFFLINE ONLY (a FakeKeyboard behind a real InputEngine; nothing reaches the
OS; the game is the closed-loop mock of tests/test_smart_patrol_app_run_input.py).

Injected failures: the session log's end-row write in the session's stop (a full disk), the key release inside the
session's stop, stop_watchdog (injected, and the realistic one: release_owner after its release_all), the session log's
final mark, stop_text, pending_report, the guard pause note, both release steps (then the one extra release_all), and
every release. Each time: the watchdog's stop is still called after the session's stop, the status ends not running
with a reason that names the failure and claims no release, events.log is detached, the teardown event is set, the
FIRST exception reaches the caller, and nothing is sent after the stop (no key-down at all). Without a failure: the same
calls in the same order as before (one release in the session's stop, one in stop_watchdog, no extra).

REACHABILITY (review M-3). Realistic with the real objects: the end-row write (a full disk) and stop_watchdog raising in
release_owner AFTER its release_all. NOT possible with the real InputEngine / _CappedText / input helpers - injected for
PATH COVERAGE ONLY, never evidence of a reachable stuck-key state: release_all raising (each key-up's error is caught
and the key leaves the held set), stop_watchdog raising BEFORE its release_all, the final mark raising (a flag), and
stop_text / pending_report raising (both catch their own errors). The pause note can raise only through the clock.

At the panel (TestPanelAfterARaisingStop, a fake run and the existing FakeGuard, never a real guard): a stop_farm whose
run.stop raises leaves the run set and the guard armed; the next refresh finishes the stop order exactly once."""
import errno
import json
import logging
import os
import unittest
from contextlib import ExitStack
from dataclasses import replace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import msbot.farm.input as IN  # noqa: E402
import tests.test_f13_app_wiring as F  # noqa: E402
import tests.test_smart_patrol_app_run_input as T  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from tests.test_ui import pump  # noqa: E402

LOST = "LAB VERIFICATION LOST (test) - bot STOPPED, all keys released. Press Start to continue."   # a claiming reason
HELD = {"right", "up"}
NORMAL = ["session stop", "release_all", "stop_watchdog", "release_all", "stop_text", "pending_report"]


class EndRowFails:
    """the session log's file object on a full disk: every tick row is accepted, the end row's write raises."""

    def __init__(self):
        self.closed, self.rows = False, 0

    def write(self, s):
        if s.startswith('{"end"'):
            raise OSError(errno.ENOSPC, "No space left on device")
        self.rows += 1
        return len(s)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class Capture(logging.Handler):
    """ERROR records of the run's logger (propagation unchanged, so events.log still gets them)."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def stop_failures(self):
        return [r.getMessage() for r in self.records if r.getMessage().startswith("smart patrol run stop:")]


def events_handlers():
    return [h for h in logging.getLogger("msbot").handlers if isinstance(h, AR._EventsLog)]


class TestRunStopSteps(unittest.TestCase):

    def setUp(self):
        self.cap = Capture()
        lg = logging.getLogger("msbot.smart_patrol")
        lg.addHandler(self.cap); self.addCleanup(lg.removeHandler, self.cap)
        self.addCleanup(lambda: [logging.getLogger("msbot").removeHandler(h) for h in events_handlers()])

    def prepared(self, detailed=False):
        """a prepared input run (standard: events.log attached; detailed: session.jsonl behind _slog) with HELD down."""
        lab = T.Lab(self, T.FSOE, 1, root=T.tmpdir(self), detailed=detailed,
                    request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        run = lab.run
        self.addCleanup(run.stop, "test cleanup")
        run.prepare(AR.INPUT_MODE, engine=lab.eng, resolved=lab.res, rb8=lab.rb8)
        run._open_events()
        self.assertEqual(events_handlers(), [] if detailed else [run._events])
        lab.eng.accept()
        self.assertTrue(lab.eng.hold_set(HELD, 5.0).sent)
        self.assertEqual(lab.kb.down_keys, HELD)
        return lab

    def spies(self, st, lab, order, fail=None):
        """record the stop's calls in `order`; fail: {name: exception} raised INSTEAD of that call, or {name: [exception
        or None per call]} (None or an exhausted list: the real call)."""
        fail = {k: (list(v) if isinstance(v, list) else v) for k, v in (fail or {}).items()}
        run, eng = lab.run, lab.eng

        def spy(name, real):
            def f(*a, **k):
                order.append(name)
                plan = fail.get(name)
                e = (plan.pop(0) if plan else None) if isinstance(plan, list) else plan
                if e is not None:
                    raise e
                return real(*a, **k)
            return f
        st.enter_context(mock.patch.object(run.session, "stop", spy("session stop", run.session.stop)))
        st.enter_context(mock.patch.object(eng, "stop_watchdog", spy("stop_watchdog", eng.stop_watchdog)))
        st.enter_context(mock.patch.object(eng, "release_all", spy("release_all", eng.release_all)))
        st.enter_context(mock.patch.object(IN, "stop_text", spy("stop_text", IN.stop_text)))
        st.enter_context(mock.patch.object(IN, "pending_report", spy("pending_report", IN.pending_report)))
        if run._slog is not None:
            st.enter_context(mock.patch.object(run._slog, "final", spy("final", run._slog.final)))

    def end(self, lab, fail=None, why=LOST):
        """run._end(why) under the spies -> (the exception that reached the caller or None, the recorded order)."""
        order = []
        with ExitStack() as st:
            self.spies(st, lab, order, fail)
            try:
                lab.run._end(why)
            except Exception as e:                      # the caller's contract: the FIRST failure reaches it
                return e, order
        return None, order

    def check_failed_stop(self, lab, raised, first, order, expected_order, failures, held=frozenset()):
        run, kb, eng = lab.run, lab.kb, lab.eng
        self.assertIs(raised, first)                                    # the FIRST failure, re-raised after every step
        self.assertEqual(order, expected_order)                         # every step, the watchdog after the session
        snap = run.snapshot()
        self.assertFalse(snap.running)
        why = snap.stopped_reason
        self.assertTrue(why.startswith("LAB VERIFICATION LOST (test) - bot STOPPED. Press Start to continue."), why)
        self.assertIn("stop step failed: " + ", ".join(dict.fromkeys(type(e).__name__ for e in failures)), why)
        self.assertNotIn("released", why.lower())                      # never a release claim it did not evidence
        self.assertIsNone(IN._ANY_CLAIM.search(why), why)
        self.assertEqual(len(self.cap.stop_failures()), len(failures), self.cap.stop_failures())   # each logged once
        self.assertEqual(events_handlers(), [])                         # events.log detached
        self.assertTrue(run._done.is_set())
        self.assertEqual(json.loads((run.log_dir / "summary.json").read_text(encoding="utf-8"))["end"], why)  # teardown
        self.assertEqual(sorted(k for e, k in kb.events if e == "down"), sorted(HELD))   # no key-down in the stop
        self.assertEqual(kb.down_keys, set(held)); self.assertEqual(eng.held, set(held))
        n = len(kb.events)                                              # nothing is sent after the stop
        run.stop("again"); self.assertIsNone(lab._decide(lab.cur.obs, lab.cur.image)); eng.check_leases()
        self.assertEqual(kb.events[n:], [])
        self.assertEqual(lab.bad_downs, [])
        return why

    # ------------------------------------------------------------------------------------------- the normal path
    def test_without_a_failure_the_same_calls_in_the_same_order(self):
        lab = self.prepared(detailed=True)
        raised, order = self.end(lab)
        self.assertIsNone(raised)
        self.assertEqual(order, ["final"] + NORMAL)                     # one release each, no extra release_all
        snap = lab.run.snapshot()
        self.assertFalse(snap.running); self.assertEqual(snap.stopped_reason, LOST)   # unchanged (nothing pending)
        self.assertTrue(lab.run._done.is_set()); self.assertEqual(self.cap.stop_failures(), [])
        self.assertEqual(lab.kb.down_keys, set()); self.assertEqual(lab.eng.held, set())
        rows = (lab.run.log_dir / "session.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(rows[-1])["end"], LOST)

    # ------------------------------------------------------------------------------------ one failing step each
    def test_the_end_row_write_in_the_sessions_stop_fails(self):
        lab = self.prepared()
        lab.run.session.log = EndRowFails()                             # a full disk at the session log's end row
        raised, order = self.end(lab)
        self.assertIsInstance(raised, OSError)
        self.check_failed_stop(lab, raised, raised, order, NORMAL, [raised])   # released by both steps anyway
        ev = (lab.run.log_dir / AR.EVENTS_LOG).read_text(encoding="utf-8")
        self.assertIn("smart patrol run stop: the session's stop failed", ev)
        last = ev.strip().splitlines()[-1]
        self.assertIn(" STOP ", last); self.assertTrue(last.endswith(f"run: stopped: {lab.run.snapshot().stopped_reason}"))

    def test_the_release_inside_the_sessions_stop_fails(self):
        """PATH COVERAGE ONLY: the real release_all cannot raise (module docstring, REACHABILITY)."""
        lab = self.prepared()
        e = RuntimeError("key-up refused")
        raised, order = self.end(lab, {"release_all": [e]})            # the session's release; stop_watchdog's works
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])

    def test_stop_watchdog_fails(self):
        """PATH COVERAGE ONLY: injected BEFORE stop_watchdog's own release_all, which the real one cannot do."""
        lab = self.prepared()
        e = RuntimeError("watchdog")
        raised, order = self.end(lab, {"stop_watchdog": e})
        self.check_failed_stop(lab, raised, e, order, ["session stop", "release_all", "stop_watchdog", "stop_text",
                                                        "pending_report"], [e])   # the session released: no extra

    def test_the_realistic_stop_watchdog_failure_release_owner_after_its_release(self):
        """review M-2 (a): the ONE way the real stop_watchdog raises - release_owner (the input ownership), AFTER
        stop_accepting, the watchdog thread's stop flag and its release_all. The watchdog thread ends, nothing is held,
        no extra release (the session's stop returned normally), and the reason claims no release."""
        lab = self.prepared()
        eng = lab.eng
        self.addCleanup(eng._wd_stop.set)
        eng.start_watchdog()
        wd = eng._wd
        self.assertTrue(wd.is_alive())
        e = RuntimeError("input owner not released")
        with mock.patch.object(eng, "release_owner", side_effect=e):
            raised, order = self.end(lab)
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])
        wd.join(1.0)
        self.assertFalse(wd.is_alive()); self.assertTrue(eng._wd_stop.is_set()); self.assertFalse(eng.accepting)

    def test_the_session_logs_final_mark_fails(self):
        """PATH COVERAGE ONLY: _CappedText.final sets a flag and cannot raise."""
        lab = self.prepared(detailed=True)
        e = ValueError("final")
        raised, order = self.end(lab, {"final": e})
        self.check_failed_stop(lab, raised, e, order, ["final"] + NORMAL, [e])
        rows = (lab.run.log_dir / "session.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(rows[-1])["end"], LOST)            # the session still wrote its end row

    def test_stop_text_fails(self):
        """PATH COVERAGE ONLY: input.stop_text catches its own errors."""
        lab = self.prepared()
        e = RuntimeError("stop text")
        raised, order = self.end(lab, {"stop_text": e})
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])

    def test_the_pause_note_fails(self):
        """review N-1, PATH COVERAGE (it can raise only through the clock): a guard pause open at the stop whose note
        raises - alone, and after another failed step. Its failure joins the ONE note; no release claim is left."""
        for first in (None, RuntimeError("stop text")):
            with self.subTest(first=first):
                self.cap.records.clear()
                lab = self.prepared()
                lab.run._pause = ("game window not in front: paused, keys released", 0.0)
                e = ValueError("pause note")
                with mock.patch.object(lab.run, "_pause_note", side_effect=e):
                    raised, order = self.end(lab, None if first is None else {"stop_text": first})
                failures = [e] if first is None else [first, e]
                why = self.check_failed_stop(lab, raised, failures[0], order, NORMAL, failures)
                self.assertEqual(why.count("stop step failed"), 1, why)

    def test_pending_report_fails(self):
        """PATH COVERAGE ONLY: input.pending_report catches its own errors."""
        lab = self.prepared()
        lab.run._unconfirmed = ["a stale report"]                       # must be replaced, never kept
        e = RuntimeError("pending report")
        raised, order = self.end(lab, {"pending_report": e})
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])
        self.assertIsNone(lab.run._unconfirmed)                         # not tracked (never an empty list)

    # ------------------------------------------------------------------------- both release steps fail (item 4)
    def test_both_release_steps_fail_then_one_extra_release_all(self):
        """PATH COVERAGE ONLY: with the real InputEngine neither failure is possible before its release_all."""
        lab = self.prepared()
        e1, e2 = RuntimeError("session release"), OSError("watchdog")
        raised, order = self.end(lab, {"release_all": [e1], "stop_watchdog": e2})
        self.check_failed_stop(lab, raised, e1, order, ["session stop", "release_all", "stop_watchdog", "release_all",
                                                         "stop_text", "pending_report"], [e1, e2])
        self.assertEqual(order.count("release_all"), 2)                # exactly ONE extra, and it released HELD

    def test_every_release_fails_no_claim_keys_reported_as_held(self):
        """PATH COVERAGE ONLY: the real release_all cannot raise, so this held-key end state is not reachable with the
        real InputEngine; it shows only that the reason then claims nothing."""
        lab = self.prepared()
        e1, e2, e3 = RuntimeError("session release"), OSError("watchdog"), RuntimeError("extra release")
        raised, order = self.end(lab, {"release_all": [e1, e3], "stop_watchdog": e2})
        why = self.check_failed_stop(lab, raised, e1, order, ["session stop", "release_all", "stop_watchdog",
                                                               "release_all", "stop_text", "pending_report"],
                                     [e1, e2, e3], held=HELD)          # nothing released, and nothing claims it
        self.assertIn("stop step failed: RuntimeError, OSError", why)
        lab.eng.release_all()                                           # test hygiene (fake keyboard)

    # ----------------------------------------------------------------- the run's own stop on its thread (own=True)
    def test_the_runs_own_stop_on_its_thread_with_a_failing_end_row(self):
        """SIMULATOR SCENARIO: HP falls below the stop at 10 s while the disk is full. The run's own stop (decide ->
        _end on the run thread) still releases every key, ends not running with a reason that claims no release (so the
        panel's refresh finishes the stop order), notifies once, writes its summary, ends R-B8 and its thread."""
        def hook(lab):
            if lab.g.t >= 10.0:
                ses = lab.run.session
                if not isinstance(ses.log, EndRowFails):
                    ses.log = EndRowFails()
                lab.g._set("hp", 20.0)
        lab = T.Lab(self, T.FSOE, 1, root=T.tmpdir(self), detailed=False, hook=hook,
                    request=replace(AC.RunRequest(), seconds=60.0))
        snap = lab.go()
        lab.assert_clean_stop("HP 20% below 30%")
        why = snap.stopped_reason
        self.assertIn("stop step failed: OSError", why); self.assertNotIn("released", why.lower())
        self.assertEqual(lab.notes, [why])                              # the panel's notice, once
        self.assertEqual(T.summary(lab.run)["end"], why)
        last = (lab.run.log_dir / AR.EVENTS_LOG).read_text(encoding="utf-8").strip().splitlines()[-1]
        self.assertTrue(last.endswith(f"run: stopped: {why}"), last)
        self.assertEqual(events_handlers(), [])
        self.assertEqual(self.cap.stop_failures(), ["smart patrol run stop: the session's stop failed"])


class RaisingStopRun(F.FakeRun):
    """The panel tests' FakeRun whose FIRST stop behaves as the real run's _end after a failed step: every key released,
    then the status not running with a reason that claims no release, then the failure raised. A later stop returns
    (the run has ended), as SmartPatrolRun.stop then does."""

    def stop(self, reason="stopped by user"):
        self.test.calls.append("run.stop")
        with self._status_lock:
            if not self.status.running:
                return
        if self.engine is not None:
            self.engine.release_all()
        with self._status_lock:
            self.status.running = False; self.status.stopped_reason = AR._unclaimed(reason, [OSError()])
        raise OSError(errno.ENOSPC, "No space left on device")


class TestPanelAfterARaisingStop(F._Panel):
    """review M-2 (b), test only (farm_panel.py unchanged; the existing FakeGuard, never a real guard)."""

    def test_the_next_refresh_finishes_the_stop_order_exactly_once(self):
        w = self.make(); f = w.farm
        f.settings_model.set("alert_topic", "chan")                     # a push would be sent (f.push is a mock)
        f.sp_run_factory = lambda *a, **kw: (self.calls.append("run.new"), RaisingStopRun(self, *a, **kw))[1]
        run = self.started()
        guard = self.guards[-1]
        f.push.reset_mock()
        n = len(self.calls)
        with self.assertRaises(OSError):
            f.stop_farm("stopped by user (STOP FARM)")                  # the user's Stop: run.stop raises
        self.assertIs(f.loop, run); self.assertIsNotNone(f._sp)         # the run stays set ...
        self.assertIs(f.guard, guard); self.assertTrue(guard.running)   # ... the guard armed, F12 on, nothing ended
        self.assertTrue(self.f12_on())
        self.assertEqual(self.calls[n:], ["run.stop", "up right"])      # keys released, nothing else of the order
        self.assertTrue(pump(lambda: f._sp is None, 5), self.calls[n:])  # the next refresh finishes it
        pump(lambda: False, 0.3)                                        # more refreshes: nothing more
        tail = self.calls[n:]
        for step in ("guard.disarm", "lab.end", "F12.stop", "rb8.stop"):
            self.assertEqual(tail.count(step), 1, (step, tail))
        order = [tail.index(x) for x in ("up right", "guard.disarm", "lab.end", "F12.stop", "rb8.stop")]
        self.assertEqual(order, sorted(order), tail)                    # the spec's order, after the last key-up
        self.assertEqual(sorted(self.downs()), sorted(self.ups()))
        self.assertIsNone(f.guard); self.assertFalse(guard.running); self.assertFalse(self.f12_on())
        self.assertTrue(w.engine.monster_search)
        self.assertLessEqual(f.push.call_count, 1, f.push.call_args_list)
        why = run.snapshot().stopped_reason
        self.assertIn("stop step failed: OSError", why); self.assertNotIn("released", why.lower())
        self.assertTrue(pump(lambda: why in f.labels["Stopped"].text(), 3), f.labels["Stopped"].text())
        f.sp_run_factory = lambda *a, **kw: (self.calls.append("run.new"), F.FakeRun(self, *a, **kw))[1]
        self.restart()                                                  # Start possible again


class TestUnclaimed(unittest.TestCase):
    """_unclaimed: no release claim, a plain note of the failed steps' types, Part A's pending-key note kept last."""

    def test_texts(self):
        self.assertEqual(AR._unclaimed("stopped by user", [OSError()]), "stopped by user - stop step failed: OSError")
        self.assertEqual(AR._unclaimed(LOST, [OSError(), OSError(), ValueError()]),
                         "LAB VERIFICATION LOST (test) - bot STOPPED. Press Start to continue. - stop step failed: "
                         "OSError, ValueError")
        safety = ("SAFETY CHECKS DELAYED - the Lie Detector / map checks have not run yet - stopped (latched), all keys "
                  "released. Press Start to continue.")
        self.assertNotIn("released", AR._unclaimed(safety, [RuntimeError()]))
        self.assertEqual(AR._unclaimed("", [RuntimeError()]), "stop step failed: RuntimeError")
        self.assertEqual(AR._unclaimed("paused, keys released", [RuntimeError()]),
                         "paused - stop step failed: RuntimeError")

    def test_part_a_note_stays_last(self):
        note = IN.note_text(("The release of Right may not have reached the game because another window was in front.",
                             "Right"))
        text = f"stopped by user - {note}"
        out = AR._unclaimed(text, [OSError()])
        self.assertEqual(out, f"stopped by user - stop step failed: OSError - {note}")
        self.assertEqual(IN.release_note(out), note)
        self.assertTrue(IN.push_text(out).startswith("KEY MAY STILL BE DOWN: Right. Click the game"), IN.push_text(out))


if __name__ == "__main__":
    unittest.main()
