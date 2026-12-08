"""F-13 slice 1 (2026-12-07; plan C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md): Smart
Patrol is the ONE customer mode.
- A2: the release configuration (MSBOT_RELEASE=1 from source, or a frozen build) accepts only "smart_patrol" - the
  settings validator, the page's settings command, the Qt combo.
- F-13 completion: "smart_patrol" runs WITH game input through the full start chain (tests/test_f13_app_wiring.py).
  Its first gate, in every configuration, is the lab verification's new-access pre-check (msbot.farm.lab_verification):
  without the signed-in administrator account (and the rest of V0-V4) the Start is refused with its reason and nothing
  - no guard, keyboard, F12 poller or loop - is built; then the existing gates (S1, "I'm watching", the E-stop latch).
- A5 / D1: a map without Smart Patrol geometry is refused with its message - never a FarmLoop fallback.
- D2: the map identity is main.map_id, else the Cosmic pack link; Classic has none (D8).
- The status tile: Smart Patrol shows the map's geometry instead of the farming edges.
OFFLINE: offscreen Qt, a fake window API, the keyboard patched, a fake key-release guard - no input is possible."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import client as game_client  # noqa: E402
from msbot import release  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from msbot.farm import lab_verification as LV  # noqa: E402
from msbot.farm.input import input_blocked_reason  # noqa: E402
from msbot.settings_model import CUSTOMER_MODES, MODES, NO_KEY_MODES, SPEC, SettingsModel  # noqa: E402
from msbot.ui.farm_panel import FarmPanel  # noqa: E402
from msbot.ui.shell import status_view as SV  # noqa: E402
from tests.test_farm_ui import _Base  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402
from tests.test_recording_consent import configuration  # noqa: E402
from tests.test_ui import pump  # noqa: E402

R = release.RELEASE_ENV
MAP = "104030001"
DEV_COMBO = ["dry_run", "movement_only", "attack", "smart_patrol", "smart_patrol_dry"]


class TestModeRules(unittest.TestCase):
    def test_development_offers_every_mode_and_starts_in_practice(self):
        with configuration():
            m = SettingsModel(); self.assertEqual(m.mode, "dry_run")
            for mode in MODES:
                self.assertTrue(SPEC["mode"][0](mode), mode); m.set("mode", mode); self.assertEqual(m.mode, mode)
            self.assertFalse(SPEC["mode"][0]("fly"))

    def check_release(self):
        self.assertEqual(CUSTOMER_MODES, ("smart_patrol",))
        m = SettingsModel(); self.assertEqual(m.mode, "smart_patrol")              # the start value
        for mode in MODES:
            self.assertIs(SPEC["mode"][0](mode), mode in CUSTOMER_MODES, mode)
            if mode not in CUSTOMER_MODES:
                with self.assertRaises(ValueError):
                    m.set("mode", mode)
                with self.assertRaises(ValueError):
                    SettingsModel(mode=mode)
        self.assertEqual(m.mode, "smart_patrol")

    def test_release_switch_accepts_only_smart_patrol(self):
        with configuration(**{R: "1"}):
            self.check_release()

    def test_a_frozen_build_accepts_only_smart_patrol_whatever_the_environment_says(self):
        with configuration(**{R: "0"}), mock.patch.object(release, "is_frozen", return_value=True):
            self.check_release()

    def test_the_pages_settings_command_follows_the_same_rule(self):
        from msbot.ui.command_bridge import CommandBridge, Rejected
        for env, ok in (({}, set(MODES)), ({R: "1"}, set(CUSTOMER_MODES))):
            with configuration(**env):
                c = SimpleNamespace(farm=SimpleNamespace(loop=None), settings_model=SettingsModel(),
                                    geometry_chk=None, rb8_chk=None)
                b = CommandBridge(SimpleNamespace(classic=c), None, lambda r: None)
                b._later = lambda fn, *a: fn(*a)
                got = set()
                for mode in MODES:
                    try:
                        b.settings_set({"name": "mode", "value": mode}); got.add(mode)
                    except Rejected:
                        pass
                self.assertEqual(got, ok, env)


def not_identified(test):
    """The game client not identified (Automatic, no window measured) for this test, restored after it. msbot.client is
    process-wide and only a capture of a game window sets it, so a test whose window does not capture one says which
    client it means (0.1.3 finding 6: a client identified as Classic has no Smart Patrol map)."""
    manual, size = game_client.manual(), game_client.measured()
    test.addCleanup(game_client.observe, size); test.addCleanup(game_client.set_manual, manual)
    game_client.set_manual(game_client.AUTO); game_client.observe(None)


class TestCustomerStart(_Base):
    def window_on_game(self):
        """A started window on an 800x600 fake game window: an identified Cosmic client, Smart Patrol's client."""
        w = self.window(lambda: WindowSource("MapleStory", api=FakeApi(size=(800, 600))))
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        p = mock.patch("msbot.ui.farm_panel.Win32Keyboard"); self.kb = p.start(); self.addCleanup(p.stop)
        return w

    def nothing_built(self, w):
        self.assertIsNone(w.farm.loop); self.assertEqual(self.guards, []); self.kb.assert_not_called()
        self.assertIsNone(w.farm.estop._poller); w.farm.confirm.assert_not_called()

    NO_ACCOUNT = ("Smart Patrol cannot send game input here: no account is connected: lab input needs the signed-in "
                  "administrator account. No input is sent.")

    def no_agent_no_account(self):
        """The lab verification as the app's user sees it without a signed-in account: the agent-session variable of
        this test run removed (tests/test_f13_app_wiring covers its own refusal), no account connected."""
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        os.environ.pop(LV.AGENT_ENV, None)
        LV.end(); LV.set_account(None); self.addCleanup(LV.end)

    def test_release_offers_only_smart_patrol_and_the_lab_verification_refuses_it_first(self):
        c = configuration(**{R: "1"}); c.start(); self.addCleanup(c.stop)
        self.no_agent_no_account()
        w = self.window_on_game()
        w.farm.input_blocked = input_blocked_reason                   # the REAL gate (the base class stubs it)
        self.assertEqual([w.farm.mode.itemData(i) for i in range(w.farm.mode.count())], ["smart_patrol"])
        self.assertEqual(w.settings_model.mode, "smart_patrol")
        w.map_id = MAP; w.farm.watching.setChecked(True)               # even with map data and "I'm watching"
        w.farm.start_farm()
        self.assertEqual(self.warned.call_args[0][0], self.NO_ACCOUNT)
        self.nothing_built(w)
        w.settings_model._v["mode"] = "movement_only"                  # a mode that bypassed the validator: refused
        w.farm.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "This mode is not available in this version.")
        self.nothing_built(w)
        w.stop()

    def test_development_smart_patrol_needs_the_lab_verification_then_every_existing_gate(self):
        with configuration():
            self.no_agent_no_account()
            w = self.window_on_game()
            self.assertEqual([w.farm.mode.itemData(i) for i in range(w.farm.mode.count())], DEV_COMBO)
            w.farm.mode.setCurrentIndex(DEV_COMBO.index("smart_patrol")); w.map_id = MAP
            w.farm.watching.setChecked(True)
            w.farm.start_farm()                                        # the lab verification first (every config)
            self.assertEqual(self.warned.call_args[0][0], self.NO_ACCOUNT); self.nothing_built(w)
            w.farm.lab = SimpleNamespace(verify=lambda hwnd, running=False: None)   # (passing; the rest: F-13 tests)
            w.farm.watching.setChecked(False)
            w.farm.start_farm()                                        # then the existing gates
            self.assertIn("watching", self.warned.call_args[0][0]); self.nothing_built(w)
            w.farm.watching.setChecked(True); w.farm.estop.trigger("test")
            w.farm.start_farm()
            self.assertIn("Emergency stop is latched", self.warned.call_args[0][0]); self.nothing_built(w)
            w.farm.estop.reset()
            w.map_id = None
            w.farm.start_farm()                                        # A5: no map data -> that message
            self.assertEqual(self.warned.call_args[0][0], FarmPanel.SP_NO_MAP); self.nothing_built(w)
            w.stop()

    def test_the_no_key_run_without_map_data_is_refused_never_a_farm_loop(self):
        with configuration():
            w = self.window_on_game()
            w.farm.mode.setCurrentIndex(DEV_COMBO.index("smart_patrol_dry"))
            for mid in (None, "999999999"):                            # no map id / an id without catalog geometry
                w.map_id = mid
                w.farm.start_farm()
                self.assertEqual(self.warned.call_args[0][0], FarmPanel.SP_NO_MAP); self.nothing_built(w)
            w.stop()

    def test_the_map_identity(self):
        not_identified(self)                                                         # not connected: not identified
        with configuration():
            w = self.window(lambda: WindowSource("MapleStory", api=FakeApi()))
            f = w.farm
            w.map_id = MAP
            self.assertEqual(f.smart_patrol_map(), (MAP, None))                         # D2: main.map_id first
            w.map_id = None
            pack = SimpleNamespace(id="forest_south_of_ellinia", name="The Forest South of Ellinia", title=None)
            f.expected_map = lambda: pack
            with mock.patch("msbot.maplib.lab_mode", return_value=True):
                self.assertEqual(f.smart_patrol_map(), ("100040000", None))          # the reviewed Cosmic link
            with mock.patch("msbot.maplib.lab_mode", return_value=False), \
                 mock.patch("msbot.ui.farm_panel.game_client.is_cosmic", return_value=False):
                self.assertEqual(f.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))   # Classic: no link (D8)
            f.expected_map = lambda: None
            self.assertEqual(f.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))
            f.expected_map = lambda: 1 / 0                                            # any error: refused
            self.assertEqual(f.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))


class TestStatusTile(unittest.TestCase):
    def area(self, patrol):
        v = SV.build(False, None, None, None, ("off", None, None), patrol=patrol)
        return next(t for t in v.tiles if t.key == "area")

    def test_smart_patrol_shows_the_map_geometry_instead_of_the_edges(self):
        t = self.area((MAP, None))
        self.assertEqual((t.title, t.value, t.tone), ("Smart Patrol", "Map geometry: ready", SV.OK))
        t = self.area((None, FarmPanel.SP_NO_MAP))
        self.assertEqual((t.title, t.value, t.tone, t.sub), ("Smart Patrol", "No map geometry", SV.BAD,
                                                              "Smart Patrol cannot run here"))
        t = self.area(None)                                                          # FarmLoop modes: as before
        self.assertEqual((t.title, t.value), ("Farming area", "Edges not set"))

    def test_a_client_identified_as_classic_has_its_own_true_line(self):
        """0.1.3 finding 6: refused because the client is Classic, not because the map has no geometry - the tile says
        so, with the refusal as its sub-line. Every other refusal keeps the F-13 line."""
        self.assertEqual(FarmPanel.SP_CLASSIC, SV.SP_CLASSIC)                       # one copy of the text
        t = self.area((None, FarmPanel.SP_CLASSIC))
        self.assertEqual((t.title, t.value, t.tone, t.sub), ("Smart Patrol", "Cosmic client only", SV.BAD,
                                                              FarmPanel.SP_CLASSIC))
        for why in (FarmPanel.SP_NO_MAP, "The saved settings of this map could not be read", None):
            t = self.area((None, why))
            self.assertEqual((t.value, t.sub), ("No map geometry", "Smart Patrol cannot run here"), why)
        t = self.area(("104040001", None, "a note"))                                 # a map: unchanged
        self.assertEqual((t.value, t.sub), ("Map geometry: ready", "a note"))

    def test_the_no_key_suffix_and_the_stop_tones(self):
        from msbot.farm.loop import FarmStatus
        snap = FarmStatus(running=True, mode="smart_patrol_dry", reason="patrolling", state="FARM")
        obs = SimpleNamespace(foreground=True, capture=SimpleNamespace(value="OK"), frame_size=(800, 600), player=None,
                              monsters=(), hp=None, marker=None)
        self.assertTrue(SV.build(True, obs, snap, None, ("off", None, None)).detail.endswith(
            "(no-key run - no keys are pressed)"))
        self.assertIn("smart_patrol_dry", NO_KEY_MODES)
        for why in ("character lost", "map not confirmed for 6 s (minimap hidden or covered, or another map) - stopped",
                    "no fresh observation for 30 s (capture stalled) - stopped"):
            stopped = FarmStatus(running=False, mode="smart_patrol_dry", stopped_reason=why)
            self.assertEqual(SV.build(True, obs, stopped, None, ("off", None, None)).tone, SV.BAD, why)


class TestFacadeTile(_Base):
    def test_the_dashboard_view_follows_the_chosen_mode(self):
        from msbot.ui.shell.facade import AppFacade
        from tests import synthetic as SY
        from tests.test_ui import Loop
        not_identified(self)                                    # a picture source, no game window: not identified
        with configuration():
            w = self.window(lambda: Loop(SY.scene()))
            a = AppFacade(w, later=lambda ms, fn: None)
            area = lambda: next(t for t in a.view().tiles if t.key == "area")       # noqa: E731
            self.assertEqual(area().title, "Farming area")                         # Practice: the edges, as before
            w.farm.mode.setCurrentIndex(DEV_COMBO.index("smart_patrol_dry")); w.map_id = MAP
            self.assertEqual((area().title, area().value), ("Smart Patrol", "Map geometry: ready"))


if __name__ == "__main__":
    unittest.main()
