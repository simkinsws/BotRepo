"""Modern UI prototype: (1) the plain-language status model, (2) REAL clicks on the new Dashboard and pages reach
the same classic controller logic (capture, farm start/stop, markers, dialogs), (3) compact and full layouts,
(4) every control explains itself with a tooltip. Skipped without QFluentWidgets (the normal .venv)."""
import importlib.util
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HAVE = importlib.util.find_spec("qfluentwidgets") is not None

if HAVE:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from msbot.config import ConfigStore
    from msbot.farm.config import FarmConfig
    from msbot.observation import CaptureStatus, VitalObs
    from tests import synthetic as S
    from tests.test_game_overlay import FakeU32
    from tests.test_ui import Loop, pump

    app = QApplication.instance() or QApplication([])
    from msbot.ui.modern import status as ST
    from msbot.ui.modern import theme
    theme.apply(app)
    from msbot.ui.game_overlay import GameOverlay
    from msbot.ui.modern.window import ModernWindow


def click(w):
    QTest.mouseClick(w, Qt.MouseButton.LeftButton); app.processEvents()


def snap(**kw):
    d = dict(mode="attack", running=True, state="ATTACK", reason="slime in range (30 <= 70 px)",
             target="slime dx +30 px (right)", attempted="-", stopped_reason="", pulses=3, confirmed=3,
             unconfirmed_streak=0, latency_ms=[], attacks=7, turns=1, target_bursts=2)
    d.update(kw); return SimpleNamespace(**d)


NOW = 100.0                     # the clock the tile tests judge the readings' age at (status_view.build(now=...))


def obs(**kw):
    d = dict(capture=CaptureStatus.OK, foreground=True, player=SimpleNamespace(facing="left"),
             monsters=(1, 2, 3), hp=VitalObs(80.0), marker=(50.0, 50.0),
             t=NOW, hp_status="OK", monsters_status="OK", monsters_age_s=0.0)   # a reading captured "now"
    d.update(kw); return SimpleNamespace(**d)


CFG = FarmConfig(left_bound=20.0, right_bound=80.0) if HAVE else None


@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestStatusModel(unittest.TestCase):
    def tiles(self, v):
        return {t.key: t for t in v.tiles}

    def test_idle_and_ready(self):
        v = ST.build(False, None, None, CFG, None, now=NOW)
        self.assertEqual((v.headline, v.tone), ("Ready", ST.IDLE)); self.assertIn("Press Start", v.detail)
        self.assertEqual(self.tiles(v)["game"].value, "Not connected")
        self.assertEqual(self.tiles(v)["hp"].value, "Waiting")
        v = ST.build(True, obs(), None, CFG, ("ok", "Forest", None), now=NOW)
        self.assertEqual((v.headline, v.tone), ("Ready", ST.INFO))

    def test_farming_headlines_are_plain_language(self):
        v = ST.build(True, obs(), snap(), CFG, ("ok", "Forest", None), now=NOW)
        self.assertEqual((v.headline, v.tone), ("Attacking slime", ST.OK))
        self.assertEqual(v.detail, "Slime 30 px to the right")
        v = ST.build(True, obs(), snap(state="APPROACH", target="slime open dx -140 px (left)"), CFG, None, now=NOW)
        self.assertEqual(v.headline, "Moving to slime"); self.assertIn("140 px to the left", v.detail)
        v = ST.build(True, obs(), snap(state="PAUSED", reason="game window is not in front", target="-"), CFG, None,
                     now=NOW)
        self.assertEqual((v.headline, v.tone), ("Paused — MapleStory is not in focus", ST.WARN))   # user, 2026-12-07
        self.assertIn("resumes by itself", v.detail)
        v = ST.build(True, obs(), snap(state="WAIT", reason="monster list is cached (120 ms old) - waiting", target="-",
                                       mode="dry_run"), CFG, None, now=NOW)
        self.assertIn("Scanning for monsters", v.detail); self.assertIn("no keys are pressed", v.detail)
        self.assertEqual(v.stats, [("Attacks", "7"), ("Walks", "3"), ("Turns", "1")])

    def test_stops_and_safety(self):
        v = ST.build(True, obs(), snap(running=False, stopped_reason="WRONG MAP - the game shows Perion ..."), CFG, None,
                     now=NOW)
        self.assertEqual((v.headline, v.tone, v.detail), ("Stopped", ST.BAD, "Wrong map - use Change map"))
        v = ST.build(True, obs(), snap(running=False, stopped_reason="LIE DETECTOR on screen - bot STOPPED."), CFG, None,
                     now=NOW)
        self.assertIn("Lie Detector", v.detail); self.assertEqual(v.tone, ST.BAD)
        v = ST.build(True, obs(), snap(running=False, stopped_reason="stopped by user (STOP FARM)"), CFG, None, now=NOW)
        self.assertEqual(v.headline, "Ready")                                   # a normal Stop is not a problem
        v = ST.build(True, obs(), snap(running=False), CFG, None, estop_reason="F12", now=NOW)
        self.assertEqual((v.headline, v.tone, v.estop), ("Emergency stop", ST.BAD, "F12"))

    def test_tiles(self):
        # DELIBERATE CHANGE (Dashboard display honesty G1, owner-approved 2026-12-09): with the game NOT in front the
        # HP and Monsters readings are no longer shown (this test pinned "40%" and "None nearby" there): their pixels
        # are another window's, so they read "—" with the reason "Paused — MapleStory is not in focus", no HP bar.
        # DELIBERATE CHANGE (WP2 review m4): the same for the Character tile (pinned "Not visible" WARN there) and the
        # Farming area tile (pinned "Inside" OK there): both are readings of that picture.
        t = self.tiles(ST.build(True, obs(hp=VitalObs(40.0), foreground=False, player=None, monsters=()), None, CFG,
                                ("wrong", "Forest", "Perion"), now=NOW))
        self.assertEqual((t["game"].value, t["game"].tone), ("Not in front", ST.WARN))
        self.assertEqual((t["character"].value, t["character"].kind, t["character"].sub), ("—", ST.PAUSED, ST.PAUSED_SUB))
        self.assertEqual((t["monsters"].value, t["monsters"].kind), ("—", ST.PAUSED))
        self.assertEqual((t["hp"].value, t["hp"].tone, t["hp"].progress, t["hp"].kind, t["hp"].sub),
                         ("—", ST.IDLE, None, ST.PAUSED, ST.PAUSED_SUB))
        self.assertEqual((t["map"].value, t["map"].tone), ("Wrong map", ST.BAD)); self.assertIn("Perion", t["map"].sub)
        self.assertEqual((t["area"].value, t["area"].kind, t["area"].sub), ("—", ST.PAUSED, ST.PAUSED_SUB))
        t = self.tiles(ST.build(True, obs(hp=VitalObs(40.0), monsters=()), None, CFG, None, now=NOW))   # in front
        self.assertEqual(t["monsters"].value, "None nearby")
        self.assertEqual((t["hp"].value, t["hp"].tone, t["hp"].progress), ("40%", ST.WARN, 0.4))
        self.assertEqual((t["character"].value, t["character"].kind), ("Found", ST.FRESH))
        self.assertEqual((t["area"].value, t["area"].tone, t["area"].kind), ("Inside", ST.OK, ST.FRESH))
        t = self.tiles(ST.build(True, obs(hp=VitalObs(20.0), marker=(95.0, 50.0)), None, FarmConfig(), ("unseen", "F", None),
                                now=NOW))
        self.assertEqual(t["hp"].tone, ST.BAD); self.assertEqual(t["area"].value, "Edges not set")
        self.assertEqual(t["map"].value, "Not confirmed")
        t = self.tiles(ST.build(True, obs(marker=(95.0, 50.0)), None, CFG, None, now=NOW))
        self.assertEqual((t["area"].value, t["area"].tone), ("Outside", ST.WARN))
        t = self.tiles(ST.build(True, obs(marker=(95.0, 50.0)), None, CFG, None, now=NOW + 0.81))   # an old picture
        self.assertEqual((t["area"].value, t["area"].kind, t["character"].value, t["character"].kind),
                         ("—", ST.STALE, "—", ST.STALE))
        t = self.tiles(ST.build(True, obs(capture=CaptureStatus.WINDOW_NOT_FOUND), None, CFG, None, now=NOW))
        self.assertEqual((t["game"].value, t["game"].tone), ("Not found", ST.BAD))


@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestModernWindow(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.store.save_profile(S.profile()); self.store.save_profile(replace(S.profile(), name="second"))
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
        self.c = self.w.classic; self.d = self.w.dashboard
        self.w.resize(1300, 820); self.w.show(); app.processEvents()
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))

    def test_start_connects_then_farms_and_stop_stops(self):
        self.assertTrue(self.d.start_btn.isEnabled()); self.assertFalse(self.d.stop_btn.isEnabled())
        self.d.mode.setCurrentIndex(0)                                          # Practice = dry run
        click(self.d.start_btn)
        self.assertTrue(pump(lambda: self.c.farm.loop is not None and self.c.farm.loop.snapshot().running, 10))
        self.assertTrue(self.c.worker.running); self.assertEqual(self.c.farm.loop.snapshot().mode, "dry_run")
        self.assertIsNone(self.c.farm.loop.engine)                              # practice: no keyboard at all
        self.d.refresh(); self.assertFalse(self.d.start_btn.isEnabled()); self.assertTrue(self.d.stop_btn.isEnabled())
        click(self.d.stop_btn)
        self.assertFalse(self.c.farm.loop.snapshot().running)
        self.assertFalse(self.c.worker.running)                                # session ended: capture (overlay, recording) too
        self.d.refresh(); self.assertTrue(self.d.start_btn.isEnabled())

    def test_automatic_stop_ends_the_session_and_start_stop_still_work(self):
        """B1 (live 2026-11-27): after an automatic latched stop (HP guard) the session's capture kept running and Stop
        was disabled. Now: START -> automatic stop -> session ended (capture off, reason kept) -> START -> manual STOP."""
        self.d.mode.setCurrentIndex(0); click(self.d.start_btn)
        self.assertTrue(pump(lambda: self.c.farm.loop is not None and self.c.farm.loop.snapshot().running, 10))
        self.w.refresh()
        self.c.farm.loop._latch("HP 0% is below 30% - stopped (potions come later)")      # what the HP guard does
        self.assertTrue(pump(lambda: (self.w.refresh(), not self.c.worker.running)[1], 5))
        self.assertIn("HP 0%", self.c.farm.loop.snapshot().stopped_reason)               # the reason stays visible
        self.d.refresh(); self.assertTrue(self.d.start_btn.isEnabled()); self.assertFalse(self.d.stop_btn.isEnabled())
        click(self.d.start_btn)                                                           # START again
        self.assertTrue(pump(lambda: self.c.farm.loop is not None and self.c.farm.loop.snapshot().running, 10))
        self.w.refresh(); self.d.refresh(); self.assertTrue(self.d.stop_btn.isEnabled())
        click(self.d.stop_btn)                                                            # manual STOP
        self.assertFalse(self.c.farm.loop.snapshot().running); self.assertFalse(self.c.worker.running)

    def test_stop_is_usable_while_the_session_capture_waits_for_the_farm_loop(self):
        self.d.mode.setCurrentIndex(0)
        with mock.patch.object(self.d.app, "_start_farm_when_ready"):                      # farm loop never starts
            click(self.d.start_btn)
            self.assertTrue(self.c.worker.running); self.d.refresh()
            self.assertTrue(self.d.stop_btn.isEnabled())
            click(self.d.stop_btn); self.assertFalse(self.c.worker.running)

    def test_automatic_stop_keeps_a_capture_that_was_started_explicitly(self):
        self.c.start()
        self.assertTrue(pump(lambda: self.c.worker is not None and self.c.worker.latest() is not None, 10))
        self.d.mode.setCurrentIndex(0); click(self.d.start_btn)
        self.assertTrue(pump(lambda: self.c.farm.loop is not None and self.c.farm.loop.snapshot().running, 10))
        self.w.refresh(); self.c.farm.loop._latch("HP 0% is below 30%")
        for _ in range(5):
            self.w.refresh(); app.processEvents()
        self.assertTrue(self.c.worker.running)                                            # not ours: keeps running

    def test_stop_keeps_a_capture_that_was_started_explicitly(self):
        self.c.start()                                                          # diagnostics: capture opened on its own
        self.assertTrue(pump(lambda: self.c.worker is not None and self.c.worker.latest() is not None, 10))
        self.d.mode.setCurrentIndex(0); click(self.d.start_btn)
        self.assertTrue(pump(lambda: self.c.farm.loop is not None and self.c.farm.loop.snapshot().running, 10))
        self.d.refresh(); click(self.d.stop_btn)
        self.assertFalse(self.c.farm.loop.snapshot().running)
        self.assertTrue(self.c.worker.running)                                 # not ours: keeps running for diagnostics

    def test_live_mode_keeps_the_classic_safety_checks(self):
        self.d.mode.setCurrentIndex(1)                                          # Walk only
        self.assertEqual(self.c.farm.mode.currentIndex(), 1)
        self.c.farm.warn = warned = mock.Mock()
        click(self.d.start_btn)
        pump(lambda: warned.called, 5)
        self.assertIn("live game window", warned.call_args[0][0])               # test source != game window: refused
        self.assertTrue(self.c.farm.loop is None or not self.c.farm.loop.snapshot().running)
        click(self.d.watching); self.assertTrue(self.c.farm.watching.isChecked())

    def test_markers_switch(self):
        self.c.overlay_factory = lambda: GameOverlay(win32=FakeU32(True))
        click(self.d.markers); self.assertTrue(self.c.overlay_chk.isChecked())
        click(self.d.markers); self.assertFalse(self.c.overlay_chk.isChecked())

    def test_advanced_diagnostics_is_collapsed_and_opens(self):
        self.assertFalse(self.d.advanced.content.isVisible())
        click(self.d.start_btn); pump(lambda: self.c.worker.latest() is not None, 10)
        click(self.d.advanced.head)
        self.assertTrue(self.d.advanced.content.isVisible())
        self.assertTrue(pump(lambda: (self.d.refresh(), any(k.startswith("Recognition") for k in self.d.adv_rows))[1], 5))

    def test_navigation_and_pages_call_the_same_methods(self):
        click(self.w.sidebar.buttons["monsters"]); self.assertIs(self.w.stack.currentWidget(), self.w.pages["monsters"])
        m = self.w.pages["monsters"]
        for btn, meth in ((m.wizard_btn, "monster_wizard"), (m.calib_btn, "calibrate"), (m.save_btn, "save_profile")):
            with mock.patch.object(self.c, meth) as f:
                btn.clicked.disconnect(); btn.clicked.connect(getattr(self.c, meth))   # bind to the patched method
                click(btn); f.assert_called_once()
        self.assertFalse(hasattr(m, "profile") or hasattr(m, "new_btn"))       # Phase 2: no profile switch here
        self.c.switch_profile("second"); m.refresh()                            # the controller still can (classic)
        self.assertEqual(self.c.profile.name, "second")
        click(self.w.sidebar.buttons["diagnostics"]); dg = self.w.pages["diagnostics"]
        click(dg.connect_btn); self.assertTrue(self.c.worker.running)
        dg.refresh(); click(dg.disconnect_btn); self.assertFalse(self.c.worker.running)
        click(dg.log_btn); self.assertIs(self.w.stack.currentWidget(), self.w.pages["logs"])
        self.assertNotIn("classic", self.w.sidebar.extra)                     # not in the main navigation any more
        dg.advanced.set_open(True); click(dg.classic_btn)                       # Diagnostics -> Advanced details
        self.assertTrue(self.c.isVisible())
        self.c.hide()

    def test_compact_550_and_full_width(self):
        self.w.resize(550, 980); app.processEvents()
        self.assertEqual(self.w.width(), 550); self.assertTrue(self.w.compact)
        self.assertEqual(self.d.grid.cols, 2); self.assertFalse(self.w.sidebar.expanded)
        self.assertEqual(self.w.sidebar.width(), theme.SIDEBAR_RAIL_W)
        click(self.w.sidebar.toggle); self.assertTrue(self.w.sidebar.expanded)          # user can open it:
        self.assertEqual(self.w.stack.geometry().x(), theme.SIDEBAR_RAIL_W)               # it floats over the page,
        self.assertEqual(self.w.width(), 550)                                              # nothing is pushed out
        click(self.w.sidebar.buttons["monsters"]); self.assertFalse(self.w.sidebar.expanded)   # closes after a choice
        self.w.show_page("dashboard")
        self.w.resize(1300, 820); app.processEvents()
        self.assertFalse(self.w.compact); self.assertEqual(self.d.grid.cols, 3); self.assertTrue(self.w.sidebar.expanded)

    def test_map_mode(self):
        called = []
        self.w.set_map("Map: Test (Region)", lambda: called.append(1))
        self.assertFalse(self.d.change_map_btn.isHidden()); self.assertFalse(hasattr(self.w.pages["monsters"], "setup"))
        click(self.d.change_map_btn); self.assertEqual(called, [1])

    def test_every_control_has_a_tooltip(self):
        from PySide6.QtWidgets import QAbstractButton, QComboBox
        missing = []
        for page in [self.w.sidebar] + list(self.w.pages.values()):
            for w in page.findChildren(QAbstractButton) + page.findChildren(QComboBox):
                if w.isVisibleTo(self.w) and not w.toolTip() and w is not self.d.advanced.head.parent():
                    missing.append(f"{type(w).__name__} {getattr(w, 'text', lambda: '')()}")
        for t in self.d.tiles.values():
            if not t.toolTip():
                missing.append("tile")
        self.assertEqual(missing, [])

    def test_emergency_stop_shows_reset(self):
        self.c.farm.estop.trigger("test")
        v = self.d.refresh()
        self.assertEqual(v.headline, "Emergency stop"); self.assertFalse(self.d.reset_estop_btn.isHidden())
        self.assertFalse(self.d.start_btn.isEnabled())
        click(self.d.reset_estop_btn); self.d.refresh()
        self.assertTrue(self.d.reset_estop_btn.isHidden())

    def test_closing_stops_capture(self):
        click(self.d.start_btn); pump(lambda: self.c.worker is not None and self.c.worker.latest() is not None, 10)
        self.w.close(); app.processEvents()
        self.assertFalse(self.c.worker.running)



@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestFarmingPage(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
        self.c = self.w.classic; self.f = self.c.farm; self.p = self.w.pages["farming"]
        self.w.resize(1300, 820); self.w.show(); self.w.show_page("farming"); app.processEvents()
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))

    def test_edge_buttons_call_the_classic_methods(self):
        with mock.patch.object(self.f, "set_bound") as sb:
            self.p.left_btn.clicked.disconnect(); self.p.left_btn.clicked.connect(lambda: self.f.set_bound("left"))
            click(self.p.left_btn); sb.assert_called_once_with("left")
        self.f.cfg = replace(self.f.cfg, left_bound=20.0, right_bound=80.0); self.f.save(); self.p.refresh()
        self.assertIn("Left edge 20.0", self.p.edges.text()); self.assertEqual(self.p.saved.text(), "Edges saved")
        click(self.p.clear_btn); self.p.refresh()
        self.assertIsNone(self.f.cfg.left_bound); self.assertIn("press Save", self.p.saved.text())   # as before

    def test_combat_values_are_saved_to_the_real_settings(self):
        from msbot.farm.config import load_farm
        self.p.range.setValue(85); self.p.tol.setValue(25); self.p.key.setCurrentIndex(self.p.key.findText("z"))
        self.assertEqual((self.f.range.value(), self.f.tol.value(), self.f.attack_key.currentData()), (85, 25, "z"))
        click(self.p.save_btn)
        cfg = load_farm(self.store.profiles_dir / "test")
        self.assertEqual((cfg.attack_range_px, cfg.platform_tol_px, cfg.key_attack), (85, 25, "z"))
        self.assertEqual(self.p.save_note.text(), "Saved")

    def test_number_fields_show_their_value(self):
        self.p.refresh()
        self.assertEqual(self.p.range.text(), str(self.f.range.value()))
        self.assertGreater(self.p.range.lineEdit().width(), 20)               # the library bug: 1 px wide

    def test_area_bar_and_distinct_clear(self):
        self.f.cfg = replace(self.f.cfg, left_bound=20.0, right_bound=80.0)
        self.p.refresh(); self.assertEqual((self.p.bar.left, self.p.bar.right), (20.0, 80.0))
        self.p.bar.set(20.0, 80.0, 50.0); self.assertTrue(self.p.bar.inside())
        self.p.bar.set(20.0, 80.0, 95.0); self.assertFalse(self.p.bar.inside())
        self.assertIn("Clear edges", self.p.clear_btn.text())
        self.assertIn(theme.DANGER.lower(), self.p.clear_btn.styleSheet().lower())   # red outline, not a normal button
        self.assertIs(self.w.dashboard.tiles["area"].extra, self.w.dashboard.area_bar)

    def test_emergency_stop_and_reset(self):
        self.p.refresh(); self.assertFalse(self.p.reset_btn.isEnabled())
        click(self.p.estop_btn); self.p.refresh()
        self.assertTrue(self.f.estop.latched); self.assertIn("ACTIVE", self.p.estop_state.text())
        click(self.p.reset_btn); self.p.refresh()
        self.assertFalse(self.f.estop.latched); self.assertEqual(self.p.estop_state.text(), "Not active")

    def test_compact_stacks_labels(self):
        from PySide6.QtWidgets import QBoxLayout
        self.w.resize(550, 980); app.processEvents()
        from msbot.ui.modern.pages import FieldRow
        rows = self.p.findChildren(FieldRow)
        self.assertTrue(rows and all(r.compact for r in rows))
        r = rows[0]; g = r.grid                                                  # label above the control
        self.assertLess(g.getItemPosition(g.indexOf(r.label))[0], g.getItemPosition(g.indexOf(r.widget))[0])
        self.assertLessEqual(self.p.widget().minimumSizeHint().width(), 550 - theme.SIDEBAR_RAIL_W)



@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestAlertsPage(unittest.TestCase):
    """The push is a mock here: nothing is ever sent to ntfy by the tests."""
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene()))
        self.c = self.w.classic; self.f = self.c.farm; self.p = self.w.pages["alerts"]
        self.f.push = mock.Mock(return_value=(True, "HTTP 200")); self.f.warn = mock.Mock()
        self.w.resize(1300, 820); self.w.show(); self.w.show_page("alerts"); app.processEvents()
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))

    def type_channel(self, text):
        self.p.channel.clear(); QTest.keyClicks(self.p.channel, text)
        self.p.channel.editingFinished.emit(); app.processEvents()

    def test_off_by_default_and_saved_when_typed(self):
        self.p.refresh(); self.assertIn("Off", self.p.state.text()); self.assertFalse(self.p.test_btn.isEnabled())
        self.type_channel("msbot-abcdef123456")
        self.assertEqual(self.f.alert_topic.text(), "msbot-abcdef123456")
        self.assertEqual(self.store.load_app()["ntfy_topic"], "msbot-abcdef123456")      # saved like before
        self.p.refresh(); self.assertIn("On", self.p.state.text()); self.assertTrue(self.p.test_btn.isEnabled())

    def test_invalid_channel_is_refused_by_the_classic_check(self):
        self.type_channel("bad name!")
        self.f.warn.assert_called_once(); self.assertNotIn("ntfy_topic", self.store.load_app())

    def test_send_test_uses_the_classic_push_and_shows_the_result_inline(self):
        self.type_channel("msbot-abcdef123456"); self.p.refresh()
        click(self.p.test_btn)
        self.assertTrue(pump(lambda: "Test sent" in self.p.feedback.text.text(), 5))
        self.assertEqual(self.f.push.call_args[0][:3], ("msbot-abcdef123456", "MS Farm Bot test", "Test alert - phone alerts work."))
        self.f.push.return_value = (False, "URLError: offline")
        click(self.p.test_btn)
        self.assertTrue(pump(lambda: "Sending failed" in self.p.feedback.text.text(), 5))

    def test_masked_and_copy(self):
        self.type_channel("msbot-abcdef123456")
        self.assertFalse(self.p.channel.isPasswordVisible())                    # hidden by default
        self.p.refresh(); self.assertTrue(self.p.copy_btn.isEnabled())
        with mock.patch("msbot.ui.modern.alerts_page.QGuiApplication") as g:   # offscreen tests: no real clipboard
            click(self.p.copy_btn)
        g.clipboard.return_value.setText.assert_called_once_with("msbot-abcdef123456")
        self.assertIn("copied", self.p.feedback.text.text())
        self.assertFalse(self.p.steps.content.isVisible())                       # setup steps collapsed

    def test_generate_private_channel(self):
        with mock.patch("msbot.ui.qt_requests.QMessageBox"):
            click(self.p.new_btn)
        self.p.refresh()
        self.assertTrue(self.p.channel.text().startswith("msbot-")); self.assertEqual(self.p.channel.text(), self.f.alert_topic.text())



@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestLogsPage(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene()))
        self.c = self.w.classic; self.p = self.w.pages["logs"]
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))
        for ln in ("10:00:01 INFO    msbot.farm: farm loop started in dry_run mode",
                   "10:00:02 WARNING msbot.ui: map guard: WRONG MAP - the game shows Perion",
                   "10:00:03 ERROR   msbot.engine: capture failed",
                   "10:00:04 INFO    msbot.engine: CHARACTER_RECOGNITION OK"):
            self.c.log_view.appendPlainText(ln)                         # exactly how the classic window gets lines

    def test_lines_are_mirrored_and_the_classic_log_keeps_them(self):
        self.assertEqual(len(self.p.lines), 4)
        self.assertIn("capture failed", self.c.log_view.toPlainText())    # classic Log tab unchanged
        self.assertEqual(self.p.lines[1][:3], ("10:00:02", "WARNING", "msbot.ui"))
        self.assertIn("1 warnings", self.p.counts.text()); self.assertIn("1 errors", self.p.counts.text())

    def test_filter_search_and_copy(self):
        self.p.level.setCurrentIndex(2)                                       # warnings and errors
        self.assertEqual(len(self.p.shown_text().splitlines()), 2)
        self.p.level.setCurrentIndex(0); self.p.search.setText("engine")
        self.assertEqual([l.split()[1] for l in self.p.shown_text().splitlines()], ["ERROR", "INFO"])
        with mock.patch("msbot.ui.modern.logs_page.QGuiApplication") as g:
            click(self.p.copy_btn)
        self.assertIn("capture failed", g.clipboard.return_value.setText.call_args[0][0])
        self.assertIn("WRONG MAP", self.p.html_line(self.p.lines[1]))
        self.assertIn(theme.WARNING, self.p.html_line(self.p.lines[1]))          # warnings in amber

    def test_unknown_format_is_kept(self):
        from msbot.ui.modern.logs_page import parse
        self.assertEqual(parse("Traceback (most recent call last):"), ("", "INFO", "", "Traceback (most recent call last):"))



@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestDiagnosticsPage(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test", "overlay": False})
        self.w = ModernWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
        self.c = self.w.classic; self.p = self.w.pages["diagnostics"]
        self.w.resize(1300, 820); self.w.show(); self.w.show_page("diagnostics"); app.processEvents()
        self.addCleanup(lambda: (self.w.close(), self.w.deleteLater(), app.processEvents()))

    def test_screenshot_options_only_for_files(self):
        self.p.refresh(); self.assertTrue(self.p.file_row.isHidden())
        self.c.file_path = "shots"; self.p.source.setCurrentIndex(1); self.p.refresh()
        self.assertFalse(self.p.file_row.isHidden()); self.assertEqual(self.p.file_label.text(), "shots")
        click(self.p.scale); self.assertTrue(self.c.scale_chk.isChecked())
        with mock.patch.object(self.c, "choose_file") as cf:
            self.p.file_btn.clicked.disconnect(); self.p.file_btn.clicked.connect(self.c.choose_file)
            click(self.p.file_btn); cf.assert_called_once()

    def test_recognition_details_follow_the_capture(self):
        click(self.p.connect_btn); pump(lambda: self.c.worker.latest() is not None, 10)
        self.assertTrue(pump(lambda: (self.c.poll(), self.p.refresh(), "OK" in self.p.rec_rows["Character"][1].text())[2], 5))
        self.assertEqual(self.p.rec_rows["Character"][0].color, theme.SUCCESS)



@unittest.skipUnless(HAVE, "QFluentWidgets not installed (prototype test environment .venv-ui)")
class TestDialogsTheme(unittest.TestCase):
    def test_plain_dialogs_get_the_dark_tokens(self):
        qss = app.styleSheet()
        for scope in ("MapChooser", "CalibrationDialog", "MonsterWizard", "QMessageBox", "MainWindow"):
            self.assertIn(f"{scope} QPushButton", qss)
        self.assertIn(theme.BG, qss); self.assertIn(theme.FIELD, qss)

    def test_map_chooser_main_action_is_the_default(self):
        from msbot import maplib
        from msbot.ui.map_chooser import MapChooser
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        ch = MapChooser(ConfigStore(d), maplib.load_packs(), grab=None); self.addCleanup(ch.deleteLater)
        self.assertTrue(ch.start_btn.isDefault())


if __name__ == "__main__":
    unittest.main()
