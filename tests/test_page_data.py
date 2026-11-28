"""Read-only data for the React screens (Maps & Calibration, Settings, Monsters, Logs, Diagnostics) and the
StatusService pages channel. Values come from the same objects the Qt pages read; nothing is changed; the private
alert channel name is never published. Offline: synthetic scene, no game, no input."""
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.ui import status_service as SS  # noqa: E402
from msbot.ui.modern import status as ST  # noqa: E402
from tests.test_modern_ui import HAVE  # noqa: E402

if HAVE:
    from msbot.config import ConfigStore
    from msbot.ui.modern.window import ModernWindow
    from msbot.ui.page_data import PageData
    from msbot.ui.map_preview import MapPreview
    from tests import synthetic as S
    from tests.test_ui import Loop, pump


class PagesChannel(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]; self.data = {"a": 1}; self.calls = 0

        def pages():
            self.calls += 1; return dict(self.data)
        self.svc = SS.StatusService(lambda: ST.build(False, None, None, None, None), clock=lambda: self.t[0], use_timer=False)
        self.svc.pages_fn = pages

    def test_on_change_at_most_once_per_period(self):
        got = []; self.svc.subscribe(lambda s: None)
        self.svc.tick(); self.assertEqual(self.calls, 0)                 # status subscribers only: no page work
        tok = self.svc.subscribe_pages(got.append); self.assertEqual(len(got), 1)       # delivered at once
        self.svc.tick(); self.t[0] += 0.5; self.svc.tick(); self.assertEqual(self.calls, 1)   # rate limited
        self.t[0] += 0.6; self.svc.tick(); self.assertEqual((self.calls, len(got)), (2, 1))    # unchanged: not sent
        self.data["a"] = 2; self.t[0] += 1.0; self.svc.tick()
        self.assertEqual(len(got), 2); self.assertEqual(json.loads(got[-1]), {"a": 2})
        self.svc.unsubscribe(tok); self.t[0] += 5; self.svc.tick()
        self.assertEqual(self.calls, 3)                                   # no page subscriber: no page work

    def test_failing_pages_source_is_contained(self):
        self.svc.pages_fn = lambda: 1 / 0; got = []
        self.assertIsNotNone(self.svc.subscribe_pages(got.append))
        self.assertEqual(got, []); self.assertGreaterEqual(self.svc.errors, 1)


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class Sections(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(self.w.close)
        self.c = self.w.classic; self.pd = PageData(self.w, MapPreview())

    def test_sections_mirror_their_sources(self):
        c = self.c; c.start(); pump(lambda: c.worker.latest() is not None, 5); c.poll()
        c.farm.alert_topic.setText("my-private-channel-123")
        d = self.pd.build(); text = json.dumps(d)
        self.assertEqual(set(d), {"maps", "settings", "monsters", "logs", "diagnostics", "farming", "alerts"})
        self.assertEqual(d["alerts"], {"channel": "set", "valid": True, "last_test": None})
        self.assertNotIn("my-private-channel-123", text)                         # private: only "set"
        self.assertEqual(d["settings"]["bot"]["alert_channel"], "set")
        sv = c.settings_model.values()
        self.assertEqual({k: d["settings"]["bot"][k] for k in ("mode", "watching", "attack_range_px")},
                         {k: sv[k] for k in ("mode", "watching", "attack_range_px")})
        self.assertEqual(d["settings"]["farm"]["min_hp_pct"], c.farm.cfg.min_hp_pct)
        self.assertEqual([m["name"] for m in d["monsters"]["list"]], [m.name for m in c.profile.monsters])
        self.assertTrue(all(m["picture"] is None or m["picture"].startswith("data:image/png;base64,") for m in d["monsters"]["list"]))
        self.assertIs(self.pd.monsters()["list"], d["monsters"]["list"])          # pictures encoded once
        self.assertEqual([r["name"] for r in d["diagnostics"]["recognition"]],
                         [c.table.verticalHeaderItem(i).text() for i in range(c.table.rowCount())])
        self.assertTrue(d["diagnostics"]["connected"]); self.assertEqual(d["diagnostics"]["estop"]["latched"], False)
        last = c.log_view.document().lastBlock().text()
        if last.strip():
            self.assertTrue(d["logs"] and last.endswith(d["logs"][-1][3]))
        self.assertEqual(len(d["maps"]["catalog"]), len(self.pd.mp.catalog.maps))
        if getattr(c, "geometry", None) is None:                      # environment-agnostic: no client assumed
            self.assertFalse(d["maps"]["lab"]); self.assertTrue(all(r["user_title"] is None for r in d["maps"]["catalog"]))
        c.stop()

    def test_farming_texts_equal_the_qt_farming_page(self):
        """Same rules, same words as the Qt Farming page, in each edge state."""
        from msbot.farm.config import FarmConfig
        c, f, qt = self.c, self.c.farm, self.w.pages["farming"]
        c.start(); pump(lambda: c.worker.latest() is not None, 5)
        for cfg, saved in ((FarmConfig(), True), (FarmConfig(left_bound=20.0, right_bound=80.0), True),
                           (FarmConfig(left_bound=20.0, right_bound=80.0), False), (FarmConfig(), False)):
            f.cfg = cfg; f._saved_bounds = f._bounds_key(cfg) if saved else ("changed",)
            qt.refresh(); d = self.pd.farming()
            self.assertEqual(d["where"], qt.where.text())
            self.assertEqual(d["saved_msg"] is None, qt.saved.isHidden())
            if d["saved_msg"] is not None:
                self.assertEqual(d["saved_msg"], qt.saved.text())
            self.assertEqual(d["estop"]["latched"], f.estop.latched)
            self.assertEqual(d["combat"]["attack_range_px"], f.range.value())
        f.alert_topic.setText("bad name!"); self.assertEqual(self.pd.alerts(), {"channel": "set", "valid": False, "last_test": None})
        self.assertNotIn("bad name", json.dumps(self.pd.alerts()))
        c.stop()

    def test_broken_section_is_contained_and_reading_changes_nothing(self):
        c, f = self.c, self.c.farm
        self.pd.maps = lambda: 1 / 0
        before = (f.mode.currentIndex(), f.watching.isChecked(), f.estop.latched, f.loop, c.profile.name, asdict(f.cfg))
        d = self.pd.build()
        self.assertIn("error", d["maps"]); self.assertIn("list", d["monsters"])
        self.assertEqual((f.mode.currentIndex(), f.watching.isChecked(), f.estop.latched, f.loop, c.profile.name, asdict(f.cfg)), before)

    def test_window_service_publishes_pages(self):
        svc = SS.for_window(self.w); got = []
        self.assertIsNotNone(svc.pages_fn)
        svc.subscribe_pages(got.append); self.assertEqual(len(got), 1)
        self.assertEqual(set(json.loads(got[0])), {"maps", "settings", "monsters", "logs", "diagnostics", "farming", "alerts"})
        self.w.close(); self.assertTrue(svc.closed); self.assertIsNone(svc.tick_pages())


if __name__ == "__main__":
    unittest.main()
