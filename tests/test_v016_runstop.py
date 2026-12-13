"""0.1.6 run-stop fix (owner, 2026-12-13): SmartPatrolRun._end (msbot/smart_patrol/app_run.py) runs EVERY step of the
run's stop even when an earlier one raised - OFFLINE ONLY (a FakeKeyboard behind a real InputEngine; nothing reaches the
OS; the game is the closed-loop mock of tests/test_smart_patrol_app_run_input.py).

Injected failures: the session log's end-row write in the session's stop (a full disk), the key release inside the
session's stop, stop_watchdog, the session log's final mark, stop_text, pending_report, both release steps (then the one
extra release_all), and every release. Each time: the watchdog's stop is still called after the session's stop, the
status ends not running with a reason that names the failure and claims no release, events.log is detached, the
teardown event is set, the FIRST exception reaches the caller, and nothing is sent after the stop (no key-down at all).
Without a failure: the same calls in the same order as before (one release in the session's stop, one in
stop_watchdog, no extra)."""
import errno
import json
import logging
import sys
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_smart_patrol_app_run_input as T  # noqa: E402

import msbot.farm.input as IN  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402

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
        lab = self.prepared()
        e = RuntimeError("key-up refused")
        raised, order = self.end(lab, {"release_all": [e]})            # the session's release; stop_watchdog's works
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])

    def test_stop_watchdog_fails(self):
        lab = self.prepared()
        e = RuntimeError("watchdog")
        raised, order = self.end(lab, {"stop_watchdog": e})
        self.check_failed_stop(lab, raised, e, order, ["session stop", "release_all", "stop_watchdog", "stop_text",
                                                        "pending_report"], [e])   # the session released: no extra

    def test_the_session_logs_final_mark_fails(self):
        lab = self.prepared(detailed=True)
        e = ValueError("final")
        raised, order = self.end(lab, {"final": e})
        self.check_failed_stop(lab, raised, e, order, ["final"] + NORMAL, [e])
        rows = (lab.run.log_dir / "session.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(rows[-1])["end"], LOST)            # the session still wrote its end row

    def test_stop_text_fails(self):
        lab = self.prepared()
        e = RuntimeError("stop text")
        raised, order = self.end(lab, {"stop_text": e})
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])

    def test_pending_report_fails(self):
        lab = self.prepared()
        lab.run._unconfirmed = ["a stale report"]                       # must be replaced, never kept
        e = RuntimeError("pending report")
        raised, order = self.end(lab, {"pending_report": e})
        self.check_failed_stop(lab, raised, e, order, NORMAL, [e])
        self.assertIsNone(lab.run._unconfirmed)                         # not tracked (never an empty list)

    # ------------------------------------------------------------------------- both release steps fail (item 4)
    def test_both_release_steps_fail_then_one_extra_release_all(self):
        lab = self.prepared()
        e1, e2 = RuntimeError("session release"), OSError("watchdog")
        raised, order = self.end(lab, {"release_all": [e1], "stop_watchdog": e2})
        self.check_failed_stop(lab, raised, e1, order, ["session stop", "release_all", "stop_watchdog", "release_all",
                                                         "stop_text", "pending_report"], [e1, e2])
        self.assertEqual(order.count("release_all"), 2)                # exactly ONE extra, and it released HELD

    def test_every_release_fails_no_claim_keys_reported_as_held(self):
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
