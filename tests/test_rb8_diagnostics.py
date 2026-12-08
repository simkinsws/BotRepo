"""R-B8 diagnostics through the existing overlay (lab, display only): exclusive recognition source, isolation from
the engine observation / farm loop, correct feet positions, Walk-mode pause, React setting. Offline; the user's
R-B8 catalog (outside Git) is only read; the cache goes to a temp folder."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2

from msbot.observation import Status
from tests.test_map_dynamic import MG, TestDynamic as _Dyn, frame, result
from tests.test_map_display import MG_TITLE, WithMG
from tests.test_modern_ui import HAVE

CATALOG = Path(os.environ.get("RB8_CATALOG", r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test"))
MG_FRAME = Path(r"C:\GIT\MapleStoryFarmingBot\research\global_library\v83\l1_r2_mushroom_garden\frame_048.png")


@unittest.skipUnless(CATALOG.is_dir() and MG_FRAME.is_file(), "R-B8 catalog / recording not present")
class TestAdapter(unittest.TestCase):
    def setUp(self):
        from rb8.diagnostics import Diagnostics
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.d = Diagnostics(CATALOG, self.tmp / "cache")

    def test_feet_and_names_land_on_the_monsters(self):
        r = self.d.detect(cv2.imread(str(MG_FRAME)), 7, MG)
        self.assertEqual((r.status, r.refs, r.frame_id), ("ok", 19, 7))
        self.assertTrue(r.monsters)
        for m in r.monsters:
            x1, y1, x2, y2 = m.box
            self.assertGreaterEqual(m.feet_y, y2)                 # feet at / below the reference rectangle ...
            self.assertLessEqual(m.feet_y - y2, 12)               # ... on the sprite's lowest visible row
            self.assertTrue(x1 - 15 <= m.x <= x2 + 15)
            self.assertIn(m.name, ("Orange Mushroom", "Shroom", "Green Mushroom"))
        self.assertEqual(set(r.heights), {"Orange Mushroom", "Shroom", "Green Mushroom"})

    def test_statuses_without_map_or_catalog(self):
        img = cv2.imread(str(MG_FRAME))
        self.assertEqual(self.d.detect(img, 1, None).status, "no map identity")
        self.assertEqual(self.d.detect(img, 1, "999").status, "unknown_map")
        from rb8.diagnostics import Diagnostics
        bad = Diagnostics(self.tmp / "missing", self.tmp / "c2").detect(img, 1, MG)
        self.assertEqual(bad.monsters, ()); self.assertIn("catalog unavailable", bad.status)

    def test_same_boxes_as_the_validated_baseline(self):
        """Offsets only move x / feet; the matched boxes are exactly R-B8's (build_profile + detect_monsters)."""
        from msbot.perception.monsters import detect_monsters
        from rb8 import catalog as RC
        img = cv2.imread(str(MG_FRAME))
        cat = RC.Catalog(CATALOG, self.tmp / "c3").load()
        base = detect_monsters(img, RC.build_profile(cat.references_for_map(MG)[1], 0.85), coarse=True)[0]
        got = self.d.detect(img, 1, MG).monsters
        self.assertEqual(sorted(o.box for o in base), sorted(o.box for o in got))


@unittest.skipUnless(HAVE and CATALOG.is_dir(), "QFluentWidgets / R-B8 catalog not present")
class TestWindow(_Dyn):
    test_saving_a_title_calibration_updates_everything_without_restart = None
    test_idle_transitions_update_the_observed_map_only = None
    test_without_the_lab_layer_nothing_changes = None

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"RB8_CATALOG": str(CATALOG)}); self.env.start()
        self.addCleanup(self.env.stop)

    def window(self, lab=True):
        """Test lifecycle only. Closing the window does not stop the classic window's 33 ms poll timer, and
        connected() gives that window a fake engine, so a surviving window kept polling (and printing tracebacks)
        in later tests that pump events. Its poll timer is stopped first, the window's own close follows, and both
        windows are disposed last."""
        from PySide6.QtCore import QCoreApplication, QEvent
        made = []

        def dispose():                                              # cleanups run last-in first-out: after the close
            for w in made:
                c = w.classic
                w.deleteLater(); c.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.addCleanup(dispose)
        out = super().window(lab)
        made.append(out[0])
        self.addCleanup(out[1].timer.stop)                          # first: no poll after the test
        return out

    def connected(self, c, img):
        from types import SimpleNamespace
        from msbot.observation import CaptureStatus, MinimapObs, Observation
        base = result(img)
        obs = Observation(frame_id=5, t=time.monotonic(), capture=CaptureStatus.OK,
                          minimap=MinimapObs(rect=base.obs.minimap.rect, source="auto"))
        r = SimpleNamespace(image=img, obs=obs)
        c.worker = mock.Mock(running=True); c.worker.latest.return_value = r
        c.engine = mock.Mock(monster_search=True)
        self.addCleanup(lambda: c.rb8 and c.rb8.stop())
        return r

    def test_exclusive_source_and_isolation(self):
        w, c, svc, pd, st = self.window()
        c.geometry.catalog = WithMG(c.geometry.catalog.root)
        img = frame(MG, MG_TITLE)
        r = self.connected(c, img)
        self.see(c, img)                                            # title VERIFIED -> map identity MG
        c._sync_rb8()
        self.assertTrue(c.engine.monster_search)                   # setting off: engine recognition as before
        self.assertIsNone(c.rb8)
        self.assertTrue(c.settings_model.diagnostic_recording)     # development / lab: session measurements as before
        c.settings_model.set("rb8_diagnostics", True)
        c._sync_rb8()
        self.assertFalse(c.engine.monster_search)                  # exclusive: engine monster search off
        self.assertTrue(c.rb8.running)
        for _ in range(800):                                       # cold catalog build ~10 s in a temp cache
            if c.rb8.latest() is not None:
                break
            time.sleep(0.05)
        res = c.rb8.latest(); self.assertIsNotNone(res); self.assertEqual(res.map_id, MG)
        obs, heights = c._overlay_monsters(r)
        self.assertIsNot(obs, r.obs)                                # overlay gets a COPY ...
        self.assertEqual(r.obs.monsters, ()); self.assertEqual(obs.monsters, res.monsters)   # ... r.obs unchanged
        self.assertEqual(obs.monsters_status, Status.OK)
        self.assertTrue(set(res.heights) <= set(heights))
        self.assertEqual(pd.settings()["rb8"]["map"], MG)
        c.settings_model.set("rb8_diagnostics", False)
        c._sync_rb8()
        self.assertTrue(c.engine.monster_search); self.assertFalse(c.rb8.running)
        import json
        sessions = sorted((st.root / "rb8_sessions").glob("*/summary.json"))          # measurements (read-only)
        self.assertTrue(sessions)
        summ = json.loads(sessions[-1].read_text(encoding="utf-8"))
        for k in ("capture_ms", "detection_ms", "picture_age_at_presentation_ms", "result_age_at_presentation_ms",
                  "cpu_cores", "ram_mb", "maps"):
            self.assertIn(k, summ)
        self.assertGreaterEqual(summ["picture_age_at_presentation_ms"]["n"], 1)
        self.assertIs(c._overlay_monsters(r)[0], r.obs)

    def test_without_recording_consent_nothing_is_written(self):
        """As a release build without the user's consent: R-B8 works in RAM. No session folder, no measurements, no
        evidence frame on disk."""
        w, c, svc, pd, st = self.window()
        c.geometry.catalog = WithMG(c.geometry.catalog.root)
        img = frame(MG, MG_TITLE)
        self.connected(c, img); self.see(c, img)
        c.settings_model.set("diagnostic_recording", False)
        with mock.patch.dict(os.environ, {"MSBOT_RB8_EVIDENCE": "1"}):     # even the evidence launcher needs consent
            c.settings_model.set("rb8_diagnostics", True); c._sync_rb8()
        self.assertTrue(c.rb8.running); self.assertIsNone(c.rb8.recorder)
        for _ in range(800):
            if c.rb8.latest() is not None:
                break
            time.sleep(0.05)
        self.assertIsNotNone(c.rb8.latest())                       # recognition itself works as before
        c.settings_model.set("rb8_diagnostics", False); c._sync_rb8()
        self.assertFalse(c.rb8.running); self.assertFalse((st.root / "rb8_sessions").exists())

    def test_paused_while_a_walk_mode_runs(self):
        w, c, svc, pd, st = self.window()
        self.connected(c, frame(MG, MG_TITLE))
        c.settings_model.set("rb8_diagnostics", True)
        self.assertTrue(c.rb8_active())
        c.settings_model.set("mode", "movement_only")
        c.farm.loop = mock.Mock(); c.farm.loop.snapshot.return_value = mock.Mock(running=True)
        self.addCleanup(setattr, c.farm, "loop", None)
        self.assertFalse(c.rb8_active())
        c._sync_rb8(); self.assertTrue(c.engine.monster_search)    # engine recognition back for the Walk mode
        c.settings_model.set("mode", "dry_run")
        self.assertTrue(c.rb8_active())                             # Practice: allowed

    def test_not_available_without_the_lab(self):
        w, c, svc, pd, st = self.window(lab=False)
        self.assertIsNone(c.rb8_chk); self.assertFalse(c.rb8_active()); self.assertIsNone(pd.settings()["rb8"])


class TestEngineSwitch(unittest.TestCase):
    def test_engine_skips_only_the_monster_search(self):
        from msbot.engine import PerceptionEngine
        from tests import synthetic as S
        e = PerceptionEngine(S.profile(name="x"))
        e.monster_search = False
        with mock.patch("msbot.engine.detect_monsters", side_effect=AssertionError("monster search ran")):
            o = e.process(_frame(S))
        self.assertEqual((o.monsters, o.monsters_status), ((), Status.SKIPPED))
        self.assertIn("R-B8", o.monsters_detail)


def _frame(S):
    from msbot import capture as C
    img = S.scene()
    st, det = C.check_image(img)
    return C._frame(img, st, det, True, "test")


class TestCatalogLoadLock(unittest.TestCase):
    """0.1.3-perf1 review m2: one catalog load at a time per process (rb8/catalog.py, frozen, writes its cache through
    fixed temporary names; the S1 preparation, the display R-B8 and a Start's inline load can each load). The frozen
    Catalog is replaced by a fake that counts concurrent loads; nothing is read or written."""

    def setUp(self):
        import threading
        from rb8 import diagnostics as RD
        self.RD, self.lock = RD, threading.Lock()
        self.active = self.most = 0
        self.gate, self.raises = None, set()

        test = self

        class Catalog:
            def __init__(self, catalog_dir, cache_dir):
                self.dir = Path(catalog_dir).name

            def load(self):
                with test.lock:
                    test.active += 1; test.most = max(test.most, test.active)
                try:
                    if test.gate is not None:
                        test.gate.wait(5)
                    time.sleep(0.05)
                    if self.dir in test.raises:
                        raise OSError("catalog folder missing")
                    from types import SimpleNamespace
                    return SimpleNamespace(info={"status": "test", "ms": 0}, monsters=[], refs=[], by_map={},
                                           problems=[])
                finally:
                    with test.lock:
                        test.active -= 1
        p = mock.patch.object(RD.RC, "Catalog", Catalog); p.start(); self.addCleanup(p.stop)

    def diag(self, name="C:/catalog"):
        return self.RD.Diagnostics(name, "C:/cache")

    def test_concurrent_loads_run_one_at_a_time(self):
        import threading
        ds = [self.diag() for _ in range(4)]
        ts = [threading.Thread(target=d.load) for d in ds]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        self.assertEqual(self.most, 1)
        self.assertTrue(all(d.cat is not None for d in ds))

    def test_the_ui_thread_inline_load_waits_for_a_running_load_then_loads(self):
        import threading
        self.gate = threading.Event()
        bg = self.diag(); t = threading.Thread(target=bg.load, name="rb8-prepare"); t.start()
        while self.active == 0:
            time.sleep(0.005)
        threading.Timer(0.3, self.gate.set).start()
        ui = self.diag(); t0 = time.monotonic()
        self.assertIsNotNone(ui.load())                                    # (this thread: the UI thread's case)
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)               # it waited for the running load
        t.join(5); self.assertIsNotNone(bg.cat); self.assertEqual(self.most, 1)

    def test_a_failed_load_releases_the_lock(self):
        self.raises.add("bad")
        bad = self.diag("C:/bad")
        self.assertIsNone(bad.load()); self.assertIn("catalog unavailable", bad.error)
        self.assertFalse(self.RD._CATALOG_LOAD_LOCK.locked())
        self.assertIsNotNone(self.diag().load())

    def test_a_loaded_instance_never_takes_the_lock_again(self):
        d = self.diag(); d.load()
        with self.RD._CATALOG_LOAD_LOCK:                                   # another load running
            self.assertIs(d.load(), d.cat)                                 # returns at once


if __name__ == "__main__":
    unittest.main()
