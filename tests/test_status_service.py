"""Read-only StatusService: publishes the existing status snapshot. Consistency with status.build / the Dashboard,
change + heartbeat publishing, stale-data states, subscriber isolation, window lifecycle and thread safety.
Offline: synthetic scene, no game, no input."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from dataclasses import asdict
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_modern_ui import HAVE  # noqa: E402
from msbot.ui import status_service as SS  # noqa: E402
from msbot.ui.modern import status as ST  # noqa: E402

if HAVE:
    from msbot.config import ConfigStore
    from msbot.ui.modern.window import ModernWindow
    from tests import synthetic as S
    from tests.test_ui import Loop, pump

rt = lambda x: json.loads(json.dumps(x))  # noqa: E731


class Core(unittest.TestCase):
    """The service logic without Qt (use_timer=False, injected clock)."""

    def setUp(self):
        self.t = [100.0]; self.x = 1; self.cap = True; self.r = object()
        self.v = ST.build(False, None, None, None, None)
        self.svc = SS.StatusService(lambda: self.v, lambda: {"x": self.x}, lambda: (self.cap, self.r),
                                    clock=lambda: self.t[0], wall=lambda: 1e6 + self.t[0], use_timer=False)
        self.got = []

    def test_publishes_on_change_and_as_heartbeat(self):
        self.svc.subscribe(self.got.append)                               # newest snapshot delivered at once
        self.assertEqual([(s.seq, s.changed) for s in self.got], [(1, True)])
        self.assertIsNone(self.svc.tick()); self.t[0] += 0.5; self.assertIsNone(self.svc.tick())
        self.t[0] += 0.5; hb = self.svc.tick()                            # unchanged for 1 s -> heartbeat
        self.assertEqual((hb.seq, hb.changed), (2, False))
        self.x = 2; ch = self.svc.tick()                                  # content change -> at once
        self.assertEqual((ch.seq, ch.changed), (3, True))
        d = json.loads(ch.json)
        self.assertEqual((d["schema"], d["seq"], d["x"], d["changed"]), (1, 3, 2, True))
        self.assertEqual(d["view"], rt(asdict(self.v)))                    # exactly the status.build view
        self.assertTrue(ch.json.isascii())
        self.assertEqual([s.seq for s in self.got], [1, 2, 3])
        self.assertIs(self.svc.latest(), ch)

    def test_freshness_states(self):
        self.cap = False; s = self.svc.tick(); d = json.loads(s.json)
        self.assertEqual((d["freshness"], d["age_ms"]), ("not_connected", None))
        self.cap = True; self.r = None; self.assertEqual(self.svc.tick().freshness, "no_data")
        r = self.r = object(); self.assertEqual(self.svc.tick().freshness, "live")
        self.t[0] += 1.9; self.svc.tick(); self.assertEqual(self.svc.latest().freshness, "live")
        self.t[0] += 0.1; s = self.svc.tick()                             # same result for 2 s -> stale, published at once
        self.assertEqual(s.freshness, "stale"); self.assertEqual(json.loads(s.json)["age_ms"], 2000)
        self.assertIs(self.r, r)
        self.r = object(); self.assertEqual(self.svc.tick().freshness, "live")    # a new engine result -> live again

    def test_failing_subscriber_and_failing_source_are_contained(self):
        def bad(_):
            raise ValueError("consumer bug")
        self.svc.subscribe(bad); self.svc.subscribe(self.got.append)
        self.x = 5; self.svc.tick()
        self.assertEqual(len(self.got), 2); self.assertGreaterEqual(self.svc.errors, 2)
        self.v = None                                                     # asdict(None) fails inside the source
        n = self.svc.errors; self.assertIsNone(self.svc.tick()); self.assertEqual(self.svc.errors, n + 1)

    def test_unsubscribe_and_stop(self):
        tok = self.svc.subscribe(self.got.append); self.svc.unsubscribe(tok)
        self.x = 9; self.svc.tick(); self.assertEqual(len(self.got), 1)
        self.svc.stop(); self.x = 10
        self.assertIsNone(self.svc.tick()); self.assertIsNone(self.svc.subscribe(self.got.append))

    def test_producer_calls_only_from_the_owner_thread(self):
        err = []
        th = threading.Thread(target=self._try, args=(err,))
        th.start(); th.join()
        self.assertEqual(len(err), 2)

    def _try(self, err):
        for f in (self.svc.tick, lambda: self.svc.subscribe(print)):
            try:
                f()
            except RuntimeError:
                err.append(1)

    def test_concurrent_readers_see_whole_ordered_snapshots(self):
        stop, bad, seen = threading.Event(), [], []

        def reader():
            last = 0
            while True:
                done = stop.is_set()                                      # one more read after stop: sees the end
                s = self.svc.latest()
                if s is None:
                    if done:
                        break
                    continue
                try:
                    d = json.loads(s.json)
                    if d["seq"] != s.seq or s.seq < last:
                        bad.append((last, s.seq))
                    last = s.seq
                except ValueError as e:
                    bad.append(str(e))
                if done:
                    break
            seen.append(last)
        ths = [threading.Thread(target=reader) for _ in range(4)]
        for th in ths:
            th.start()
        for i in range(600):
            self.x = i; self.svc.tick()
        stop.set()
        for th in ths:
            th.join()
        self.assertEqual(bad, []); self.assertEqual(self.svc.seq, 600)
        self.assertEqual(seen, [600] * 4)


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class InWindow(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(self.w.close)
        self.c = self.w.classic

    def test_no_service_without_a_consumer(self):
        self.w.refresh(); self.c.start(); pump(lambda: self.c.worker.latest() is not None, 5); self.w.refresh()
        self.assertFalse(hasattr(self.w, "_status_service"))              # the Qt app alone never creates one
        self.c.stop()

    def test_snapshot_matches_the_dashboard_and_follows_the_window(self):
        svc = SS.for_window(self.w); self.assertIs(SS.for_window(self.w), svc)
        self.assertFalse(svc._timer.isActive())                           # no consumer -> no work
        self.c.start(); pump(lambda: self.c.worker.latest() is not None, 5)
        got = []; tok = svc.subscribe(got.append)
        self.assertTrue(svc._timer.isActive())
        d = json.loads(got[-1].json)
        self.assertEqual(d["view"], rt(asdict(self.w.dashboard.view())))
        self.assertEqual(d["freshness"], "live")
        self.assertEqual(d["mode"], self.c.farm.mode.currentData()); self.assertEqual(d["map"], self.w.dashboard.map_label.text())
        # parity fields: the same values the Qt Dashboard shows (area bar, header buttons), the selected map reference
        cfg = self.c.farm.cfg; mk = self.c.worker.latest().obs.marker
        self.assertEqual((d["area"]["left"], d["area"]["right"]), (cfg.left_bound, cfg.right_bound))
        self.assertEqual(d["area"]["x"], mk[0] if mk else None)
        self.assertEqual(d["lab"], getattr(self.c, "geometry_chk", None) is not None)
        self.assertEqual(d["change_map"], not self.w.dashboard.change_map_btn.isHidden())
        self.assertEqual(set(d["map_preview"]), {"id", "label", "basis", "reason"})
        self.assertIs(svc.map_preview.last_id, d["map_preview"]["id"])
        pump(lambda: len(got) >= 3, 5)                                    # timer-driven publishes arrive
        self.assertEqual([s.seq for s in got], sorted({s.seq for s in got}))
        svc.unsubscribe(tok); self.assertFalse(svc._timer.isActive())
        svc.subscribe(got.append); self.c.stop(); pump(lambda: svc.latest().freshness == "not_connected", 3)
        self.w.close()
        self.assertTrue(svc.closed); self.assertFalse(svc._timer.isActive()); self.assertEqual(svc.subscribers, 0)
        n = svc.seq; self.assertIsNone(svc.tick()); self.assertEqual(svc.seq, n)
        self.assertIsNot(SS.for_window(self.w), svc)                       # a closed service is never reused

    def test_reading_never_changes_the_bot(self):
        c, f = self.c, self.c.farm
        c.start(); pump(lambda: c.worker.latest() is not None, 5)

        def boom(*a, **k):
            raise AssertionError("the status service called a command")
        state = lambda: (f.mode.currentIndex(), f.watching.isChecked(), f.estop.latched, f.loop, c.worker.running,  # noqa: E731
                         c.overlay_chk.isChecked(), f.cfg, c.profile.name)
        before = state(); saved = {}
        for obj, names in ((f, ("start_farm", "stop_farm", "reset_estop", "set_bound", "clear_bounds", "save", "push")),
                           (f.estop, ("trigger", "reset", "start_hotkey", "stop_hotkey")),
                           (c, ("start", "stop", "save_profile", "set_overlay", "set_geometry", "calibrate"))):
            for n in names:
                saved[(obj, n)] = getattr(obj, n); setattr(obj, n, boom)
        try:
            svc = SS.StatusService(self.w.dashboard.view, use_timer=False)
            for i in range(30):
                svc.tick(); svc.heartbeat_s = 0                            # force publishes
            full = SS.for_window(self.w); full.subscribe(lambda s: None)
            for i in range(10):
                full.tick()
            self.assertEqual(full.errors, 0)
        finally:
            for (obj, n), v in saved.items():
                setattr(obj, n, v)
        self.assertEqual(state(), before)
        c.stop()


if __name__ == "__main__":
    unittest.main()
