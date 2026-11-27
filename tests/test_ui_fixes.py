"""UI audit fixes H1-H5 (presentation only): consistent status headline, edge messages, filter chip size, connection
access from the Dashboard / Monsters / Map Calibration wizard, developer window under Diagnostics -> Advanced."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_modern_ui import HAVE, CFG, click, obs  # noqa: E402

if HAVE:
    from PySide6.QtGui import QFont, QFontMetrics
    from msbot.config import ConfigStore
    from msbot.farm.config import FarmConfig
    from msbot.observation import CaptureStatus
    from msbot.ui.modern import status as ST
    from msbot.ui.modern.window import ModernWindow
    from tests import synthetic as S
    from tests.test_ui import Loop, pump


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestHeadline(unittest.TestCase):
    def test_headline_follows_the_capture_state_like_the_game_tile(self):
        for cap, head, tone in ((CaptureStatus.WINDOW_NOT_FOUND, "Game not found", ST.BAD),
                                (CaptureStatus.WINDOW_MINIMIZED, "Game is minimized", ST.WARN),
                                (CaptureStatus.CAPTURE_FAILED, "No picture from the game", ST.BAD)):
            v = ST.build(True, obs(capture=cap), None, CFG, None)
            self.assertEqual((v.headline, v.tone), (head, tone), cap)
            self.assertNotIn("Connected", v.detail)
            self.assertEqual(next(t for t in v.tiles if t.key == "game").tone, ST.BAD)
        v = ST.build(True, obs(foreground=False), None, CFG, None)
        self.assertEqual(v.tone, ST.WARN); self.assertIn("not in front", v.detail)
        self.assertEqual(ST.build(True, None, None, CFG, None).headline, "Connecting")
        v = ST.build(True, obs(), None, CFG, None)
        self.assertEqual((v.headline, v.detail), ("Ready", "Connected to the game. Press Start to farm."))
        self.assertEqual(ST.build(False, None, None, CFG, None).detail, "Press Start to connect to the game and farm.")


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestPages(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        st = ConfigStore(d); st.save_profile(S.profile())
        self.w = ModernWindow(st, source_factory=lambda: Loop(S.scene(char=(640, 400, "left")))); self.addCleanup(self.w.close)
        self.c = self.w.classic; self.d = self.w.dashboard

    def test_dashboard_connect_and_disconnect_use_the_existing_controller(self):
        self.d.refresh(); self.assertEqual(self.d.conn_btn.text(), "Connect")
        click(self.d.conn_btn); self.assertTrue(self.c.worker.running)
        pump(lambda: self.c.worker.latest() is not None, 5); self.d.refresh()
        self.assertEqual(self.d.conn_btn.text(), "Disconnect")
        click(self.d.conn_btn); self.assertFalse(self.c.worker.running)

    def test_monsters_page_offers_connect_only_when_needed(self):
        m = self.w.pages["monsters"]; m.refresh(); self.assertFalse(m.conn.isHidden())
        click(m.connect_btn); self.assertTrue(self.c.worker.running); m.refresh(); self.assertTrue(m.conn.isHidden())
        self.c.stop()

    def test_edge_messages_never_contradict(self):
        p = self.w.pages["farming"]; f = self.c.farm
        f.cfg = FarmConfig(); f._saved_bounds = f._bounds_key(f.cfg); p.refresh()
        self.assertTrue(p.saved.isHidden()); self.assertIn("not set", p.edges.text())       # nothing set, nothing saved
        f.cfg = FarmConfig(left_bound=20.0, right_bound=80.0); f._saved_bounds = f._bounds_key(f.cfg); p.refresh()
        self.assertEqual(p.saved.text(), "Edges saved")
        f.cfg = FarmConfig(); p.refresh()                                                    # cleared, not saved yet
        self.assertIn("cleared", p.saved.text()); self.assertIn("Clear edges", p.clear_btn.text())

    def test_dashboard_emergency_stop_button_and_responsive_layout(self):
        d = self.d; d.refresh(); self.assertFalse(d.estop_btn.isHidden()); self.assertTrue(d.reset_estop_btn.isHidden())
        click(d.estop_btn); self.assertTrue(self.c.farm.estop.latched)              # same latch as F12 / Farming page
        d.refresh(); self.assertTrue(d.estop_btn.isHidden()); self.assertFalse(d.reset_estop_btn.isHidden())
        self.assertFalse(d.start_btn.isEnabled())
        click(d.reset_estop_btn); d.refresh(); self.assertFalse(self.c.farm.estop.latched)
        d._lay_key = None; d._layout_for(1100); self.assertEqual(d.grid.cols, 3)
        self.assertEqual(d.acts.getItemPosition(d.acts.indexOf(d.estop_btn))[:2], (0, 2))
        d._layout_for(700); self.assertEqual(d.grid.cols, 2)
        d._layout_for(560); self.assertEqual(d.acts.getItemPosition(d.acts.indexOf(d.estop_btn))[:2], (1, 0))
    def test_developer_window_only_under_diagnostics_advanced(self):
        self.assertNotIn("classic", self.w.sidebar.extra)
        dg = self.w.pages["diagnostics"]; self.assertFalse(dg.advanced.content.isVisible())   # collapsed by default
        self.assertIn("Character", dg.rec_rows)
        dg.advanced.set_open(True); click(dg.classic_btn); self.assertTrue(self.c.isVisible()); self.c.hide()


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestWizard(unittest.TestCase):
    def test_chip_fits_its_bold_text_and_connect_prompt(self):
        from msbot import geometry_catalog as GC
        from msbot.map_titles import MapTitleStore
        from msbot.ui.modern.map_title_wizard import MapTitleWizard
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        state = {"on": False, "calls": 0}

        def connect():
            state["on"] = True; state["calls"] += 1
        st = MapTitleStore(d); w = MapTitleWizard(GC.Catalog(GC.ROOT, user_titles=st), st, lambda: None,
                                                  connect=connect, connected=lambda: state["on"])
        self.addCleanup(w.close)
        b = w.filter_btns["geometry"]; f = QFont(b.font()); f.setWeight(QFont.Weight.DemiBold)
        self.assertGreaterEqual(b.minimumWidth(), QFontMetrics(f).horizontalAdvance("With Geometry") + 28)
        w.select_map("104030001"); w.next_step(); w._update()
        self.assertFalse(w.conn_row.isHidden())
        self.assertFalse(w.grab_frame()); self.assertIn("press Connect", w.verdict_text.text())
        click(w.conn_btn); self.assertEqual(state["calls"], 1); self.assertTrue(w.conn_row.isHidden())


if __name__ == "__main__":
    unittest.main()
