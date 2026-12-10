"""Keyboard Mapping C-9, the keys.scan command (msbot/ui/keys_commands.py) through the REAL CommandBridge and the
shell's ExtensionContext, with the fakes of test_keys_import (no window, no game, no input). The scan itself is a fake
here except in TestRealThread (the real msbot.key_scan on SYNTHETIC data, in a real thread). Nothing is ever applied:
the result is ONE push on "keys_import"."""
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

from msbot import key_scan as KS
from msbot.ui import keys_commands as KC
from msbot.ui.shell import host as H
from tests import test_key_scan as TS
from tests.test_keys_import import _Base, every_log_record, record_text

DATA = NS(client="testc", version="test.1", pack="testpack")


class _Scan(_Base):
    def setUp(self):
        super().setUp()
        self.threads = []
        self.k.start_thread = self.threads.append            # the test runs each scan thread's work itself
        self.loaded = (DATA, None)
        self.patches = [mock.patch.object(KS, "load", lambda client: self.loaded)]
        self.result = KS.ScanResult("done", ({"code": "KeyA", "status": "found", "item": "haste"},
                                             {"code": "KeyS", "status": "check", "candidates": ["a", "b"]},
                                             {"code": "KeyD", "status": "empty"}), (10, 20, 200, 100), 0.97, 42)
        self.calls = []

        def fake_scan(picture, data, cancel=None):
            self.calls.append((picture, data, cancel))
            if isinstance(self.result, Exception):
                raise self.result
            return self.result
        self.patches.append(mock.patch.object(KS, "scan", fake_scan))
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def take(self):
        img = self.frame()
        self.assertTrue(self.cmd("keys.capture")["ok"])
        return img

    def polls(self):
        return [(ms, fn) for ms, fn in self.later if ms == KC.SCAN_POLL_MS]

    def poll(self):
        """Run the queued polls once (each may queue the next)."""
        now, self.later = self.polls(), [(ms, fn) for ms, fn in self.later if ms != KC.SCAN_POLL_MS]
        for _, fn in now:
            fn()

    def scans(self):
        return [p for p in self.imports() if p["kind"] == "scan"]


class TestRefusals(_Scan):
    def test_arguments_running_no_picture_no_data(self):
        self.assertEqual(self.cmd("keys.scan", {"x": 1})["detail"], "expected no arguments")
        self.assertEqual(self.cmd("keys.scan")["detail"], KC.NO_HELD)
        self.take()
        self.running()
        self.assertEqual(self.cmd("keys.scan")["detail"], KC.RUNNING)
        self.running(False)
        self.loaded = (None, "no reference data")
        self.assertEqual(self.cmd("keys.scan")["detail"], KC.NO_SUGGESTIONS)
        self.assertEqual((self.threads, self.polls(), self.scans()), ([], [], []))

    def test_without_the_patch_cosmic_has_no_data_and_the_page_is_told(self):
        self.patches[0].stop()                                  # the real loader, the real (absent) Cosmic data
        KS.load.cache_clear(); self.addCleanup(KS.load.cache_clear)
        self.take()
        (p,) = self.imports()
        self.assertEqual((p["suggestions"], p["notice"]), (False, KC.NOTICE))
        self.assertEqual(self.cmd("keys.scan")["detail"], KC.NO_SUGGESTIONS)


class TestFlow(_Scan):
    def test_the_held_picture_is_scanned_off_the_qt_thread_and_the_result_pushed_once(self):
        img = self.take()
        (pic,) = self.imports()
        self.assertEqual((pic["suggestions"], pic["notice"]), (True, None))
        r = self.cmd("keys.scan")
        self.assertEqual((r["ok"], r["detail"]), (True, "scan started"))
        self.assertEqual(len(self.threads), 1)
        self.assertEqual(H.farm_block_reason([self.k], self.c), KC.SCANNING)     # a Start waits for the scan
        self.poll()                                                               # not done yet: polls again
        self.assertEqual((len(self.polls()), self.scans()), (1, []))
        self.threads[0]()                                                          # the scan thread's work
        picture, data, cancel = self.calls[0]
        self.assertIs(picture, self.k.picture)                                    # the held picture, not a copy
        self.assertTrue(np.array_equal(picture, img))
        self.assertIs(data, DATA)
        self.assertFalse(cancel())
        self.poll()
        (s,) = self.scans()
        self.assertEqual({k: s[k] for k in ("kind", "picture", "status", "notice", "ms")},
                         {"kind": "scan", "picture": pic["seq"], "status": "done", "notice": None, "ms": 42})
        self.assertEqual(s["cells"], [dict(c) for c in self.result.cells])
        self.assertGreater(s["seq"], pic["seq"])
        self.assertIsNone(H.farm_block_reason([self.k], self.c))
        self.assertIsNotNone(self.k.picture)                                      # still held (the review shows it)
        self.poll()
        self.assertEqual(len(self.scans()), 1)                                    # ONE result

    def test_window_not_found_or_cut_off_is_level_1_with_its_notice(self):
        for status in ("not_found", "cut_off"):
            self.pushed.clear()
            self.result = KS.ScanResult(status, (), None, 0.4, 7)
            self.take()
            self.cmd("keys.scan"); self.threads[-1](); self.poll()
            (s,) = self.scans()
            self.assertEqual((s["status"], s["cells"], s["notice"]), (status, None, KC.SCAN_NOTICES[status]))

    def test_a_failing_scan_is_level_1_and_the_picture_stays(self):
        self.result = KS.ScanDataError("icon pack cosmic is not usable")
        self.take()
        self.cmd("keys.scan"); self.threads[0](); self.poll()
        (s,) = self.scans()
        self.assertEqual((s["status"], s["notice"]), ("failed", KC.SCAN_NOTICES["failed"]))
        self.assertIsNotNone(self.k.picture)

    def test_a_thread_that_cannot_start_is_refused(self):
        self.take()
        self.k.start_thread = lambda target: (_ for _ in ()).throw(RuntimeError("no threads"))
        self.assertEqual(self.cmd("keys.scan")["detail"], "the scan could not start")
        self.assertIsNone(self.k.job)
        self.assertIsNone(H.farm_block_reason([self.k], self.c))
        self.poll()                                                   # the poll queued first finds no job: nothing
        self.assertEqual((self.scans(), self.polls()), ([], []))

    def test_a_poll_that_cannot_be_queued_starts_no_thread(self):
        """B (review): the poll is queued BEFORE the thread starts, so a job never runs without the poll that ends it
        (and releases the Start veto)."""
        self.take()
        self.shell.later = lambda ms, fn: (_ for _ in ()).throw(RuntimeError("no timer"))
        self.assertEqual(self.cmd("keys.scan")["detail"], "the scan could not start")
        self.assertEqual((self.threads, self.k.job), ([], None))
        self.assertIsNone(H.farm_block_reason([self.k], self.c))


class TestCancel(_Scan):
    def test_drop_cancels_and_a_late_result_is_never_pushed(self):
        self.take()
        self.cmd("keys.scan")
        job = self.k.job
        self.cmd("keys.import_drop")
        self.assertTrue(job.stop.is_set())
        self.assertEqual([(p["kind"], p.get("status")) for p in self.imports()][1:],
                         [("scan", "cancelled"), ("cleared", None)])
        self.assertEqual(self.imports()[1]["notice"], KC.SCAN_NOTICES["cancelled"])
        self.threads[0](); self.poll()
        self.assertEqual(len(self.scans()), 1)
        self.assertIsNone(H.farm_block_reason([self.k], self.c))

    def test_a_newer_picture_or_scan_supersedes_and_map_close_cancels(self):
        self.take()
        self.cmd("keys.scan")
        first = self.k.job
        self.take()                                                                  # a newer picture
        self.assertTrue(first.stop.is_set())
        self.assertEqual([p["kind"] for p in self.imports()], ["picture", "scan", "picture"])
        self.threads[0](); self.poll()
        self.assertEqual(len(self.scans()), 1)                                       # the old result: never
        self.cmd("keys.scan")
        second = self.k.job
        self.cmd("keys.scan")                                                        # again: the second is cancelled
        self.assertTrue(second.stop.is_set())
        self.threads[2](); self.poll()
        s = self.scans()
        self.assertEqual([x["status"] for x in s], ["cancelled", "cancelled", "done"])
        self.assertEqual(s[-1]["picture"], self.imports()[2]["seq"])
        self.cmd("keys.scan")
        job = self.k.job
        self.k.map_closed()
        self.assertTrue(job.stop.is_set())
        self.assertEqual([p["kind"] for p in self.imports()][-2:], ["scan", "cleared"])

    def test_the_time_limit_gives_up_and_releases_the_start(self):
        self.take()
        self.cmd("keys.scan")
        job = self.k.job
        self.assertEqual(job.deadline, self.now[0] + KC.SCAN_MAX_S)
        self.now[0] += KC.SCAN_MAX_S + KC.SCAN_GRACE_S + 0.1
        self.poll()
        self.assertTrue(job.stop.is_set())
        (s,) = self.scans()
        self.assertEqual((s["status"], s["notice"]), ("failed", KC.SCAN_NOTICES["failed"]))
        self.assertIsNone(H.farm_block_reason([self.k], self.c))
        self.threads[0](); self.poll()
        self.assertEqual(len(self.scans()), 1)

    def test_the_cancel_callable_sees_stop_and_the_deadline(self):
        self.take()
        self.cmd("keys.scan")
        job = self.k.job
        self.threads[0]()
        cancel = self.calls[0][2]
        self.assertFalse(cancel())
        self.now[0] += KC.SCAN_MAX_S + 1
        self.assertTrue(cancel())
        self.now[0] -= KC.SCAN_MAX_S + 1
        job.stop.set()
        self.assertTrue(cancel())

    def test_a_run_started_during_the_scan_stops_it_at_once(self):
        """B (review): the next poll stops a scan still running once a run is active."""
        self.take()
        self.cmd("keys.scan")
        job = self.k.job
        self.running()
        self.poll()
        self.assertTrue(job.stop.is_set())
        self.assertEqual((self.k.job, self.polls()), (None, []))
        (s,) = self.scans()
        self.assertEqual((s["status"], s["notice"]), ("cancelled", KC.SCAN_NOTICES["cancelled"]))
        self.threads[0](); self.poll()                                # the thread's late end: never pushed
        self.assertEqual(len(self.scans()), 1)

    def test_a_run_started_meanwhile_gets_no_result(self):
        self.take()
        self.cmd("keys.scan"); self.threads[0]()
        self.running()
        self.poll()
        (s,) = self.scans()
        self.assertEqual((s["status"], s["cells"]), ("cancelled", None))


class TestRealThread(TS._Scan):
    """The real msbot.key_scan on synthetic data in a real thread, polled as the Qt thread would."""

    def test_a_real_scan(self):
        base = _Base("run")
        base.setUp()
        self.addCleanup(base.doCleanups)
        k = base.k
        pic = self.picture({"KeyA": self.icons["skill/a"], "KeyD": self.icons["skill/twin1"]})
        with mock.patch.object(KS, "load", lambda client: (self.data, None)), \
                mock.patch.object(KS, "templates", lambda pack, alpha, client: self.tp), every_log_record() as recs:
            base.frame(img=pic)
            self.assertTrue(base.cmd("keys.capture")["ok"])
            self.assertTrue(base.cmd("keys.scan")["ok"])
            t0 = time.monotonic()
            while k.job is not None and time.monotonic() - t0 < 10:
                due = [fn for ms, fn in base.later if ms == KC.SCAN_POLL_MS]
                base.later = [(ms, fn) for ms, fn in base.later if ms != KC.SCAN_POLL_MS]
                for fn in due:
                    fn()
                time.sleep(0.01)
        s = [p for p in base.imports() if p["kind"] == "scan"]
        self.assertEqual([x["status"] for x in s], ["done"])
        cells = {c["code"]: c for c in s[0]["cells"]}
        self.assertEqual(cells["KeyA"], {"code": "KeyA", "status": "found", "item": "a"})
        self.assertEqual(cells["KeyD"], {"code": "KeyD", "status": "check", "candidates": ["twin_one", "twin_two"]})
        self.assertEqual(cells["KeyG"]["status"], "empty")
        for t in [t for t in threading.enumerate() if t.name == "keys-scan"]:
            t.join(5)                                                 # done is set in the thread's last statement
        self.assertFalse([t for t in threading.enumerate() if t.name == "keys-scan" and t.is_alive()])
        texts = [record_text(r) for r in recs]
        self.assertTrue(any("keys scan: done, 1 found, 1 to check, 6 empty" in t for t in texts), texts)
        self.assertFalse([t for t in texts if "data:image" in t or "\\" in t or "base64" in t])


if __name__ == "__main__":
    unittest.main()
