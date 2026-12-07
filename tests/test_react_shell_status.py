"""The game client in the React shell (V1, 2026-12-07; msbot.client is developer V's rule): the Game tile names the
client ("800 x 600 · Cosmic (Automatic)"), AppFacade.view passes msbot.client.describe(), the Settings page data carry
it (the React "Game client" card reads d.client) and the classic controller binds the saved choice to its settings
model. Offline: fakes, synthetic frames and temp data folders; no game, no input."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from msbot import client, release
from msbot.observation import CaptureStatus, VitalObs
from msbot.ui.shell import status_view as SV
from msbot.ui.shell.facade import AppFacade

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def reset():
    client.observe(None); client.set_manual(client.AUTO)


class Base(unittest.TestCase):
    """Not the lab launcher, no window measured, Automatic - restored after every test (the state is per process)."""

    def setUp(self):
        p = mock.patch.object(release, "lab_mode", return_value=False); p.start(); self.addCleanup(p.stop)
        reset(); self.addCleanup(reset)


def obs(**kw):
    d = dict(capture=CaptureStatus.OK, foreground=True, player=SimpleNamespace(facing="left"), monsters=(),
             hp=VitalObs(80.0), marker=(50.0, 50.0), frame_size=(800, 600))
    d.update(kw); return SimpleNamespace(**d)


def game(view):
    return next(t for t in view.tiles if t.key == "game")


class TestClientText(unittest.TestCase):
    def test_each_source(self):
        d = lambda c, s: {"client": c, "source": s, "label": client.NAMES.get(c, "Not identified yet")}   # noqa: E731
        self.assertEqual(SV.client_text(d("cosmic", "automatic")), "Cosmic (Automatic)")
        self.assertEqual(SV.client_text(d("classic", "manual")), "Classic (Manual)")
        self.assertEqual(SV.client_text(d("cosmic", "lab")), "Cosmic (Lab)")
        self.assertEqual(SV.client_text(d(None, None)), "Not identified yet")
        self.assertEqual(SV.client_text(None), "")                           # no client given: nothing added

    def test_the_game_tile(self):
        desc = {"client": "cosmic", "source": "automatic", "label": "Cosmic"}
        t = game(SV.build(True, obs(), None, None, None, client=desc))
        self.assertEqual((t.value, t.sub), ("Connected", "800 x 600 · Cosmic (Automatic)"))
        self.assertEqual(game(SV.build(True, obs(), None, None, None)).sub, "800 x 600")   # without a client: as before
        for o, value in ((None, "Not connected"), (obs(foreground=False), "Not in front")):   # only when connected
            t = game(SV.build(True, o, None, None, None, client=desc))
            self.assertEqual(t.value, value); self.assertNotIn("Cosmic", t.sub)


def farming(**kw):
    d = dict(mode="movement_only", running=True, state="SEARCH", reason="searching", target="-", stopped_reason="",
             attacks=0, pulses=3, turns=0)
    d.update(kw); return SimpleNamespace(**d)


class TestFocusStatus(unittest.TestCase):
    """V1 foreground safety, React status (user, 2026-12-07): while a farm session runs and MapleStory is not in
    front - the latest frame, or the farm loop's / Smart Patrol's pause reason - the headline is exactly "Paused —
    MapleStory is not in focus"; while the input mode still withholds keys after the window is back in front (F3) it is
    "Paused — checking MapleStory before resuming". Everything else is unchanged."""
    AWAY = ("Paused — MapleStory is not in focus", SV.WARN,
            "All keys are released. The bot resumes by itself when MapleStory is in front again.")
    CHECK = ("Paused — checking MapleStory before resuming", SV.WARN, "No key is sent until the game is checked.")

    def head(self, *a, **k):
        v = SV.build(*a, **k); return (v.headline, v.tone, v.detail)

    def test_not_in_focus(self):
        self.assertEqual(self.head(True, obs(foreground=False), farming(), None, None), self.AWAY)
        for reason in ("game window is not in front", "game window not in front: paused, keys released"):
            self.assertEqual(self.head(True, obs(), farming(state="PAUSED", reason=reason), None, None), self.AWAY)
            self.assertEqual(self.head(True, None, farming(state="PAUSED", reason=reason), None, None), self.AWAY)
        self.assertEqual(self.head(True, obs(foreground=False), farming(), None, None, refocus=True), self.AWAY)
        self.assertEqual(self.head(True, obs(foreground=False), farming(mode="dry_run"), None, None), self.AWAY)

    def test_checking_before_resuming(self):
        self.assertEqual(self.head(True, obs(), farming(), None, None, refocus=True), self.CHECK)
        self.assertEqual(self.head(True, obs(), farming(state="PAUSED", reason="game window is not in front"), None,
                                   None, refocus=True), self.CHECK)          # the loop's reason one tick behind

    def test_everything_else_is_unchanged(self):
        self.assertEqual(self.head(True, obs(), farming(), None, None)[:2], ("Searching for monsters", SV.INFO))
        self.assertEqual(self.head(True, obs(foreground=False), None, None, None)[:2], ("Ready", SV.WARN))
        self.assertEqual(self.head(True, obs(foreground=False), farming(running=False), None, None)[:2],
                         ("Ready", SV.WARN))
        self.assertEqual(self.head(True, obs(foreground=False), farming(), None, None, "F12")[:2],
                         ("Emergency stop", SV.BAD))                          # the E-stop stays first


class FakeTable:
    def rowCount(self):
        return 0


def classic(o):
    r = SimpleNamespace(obs=o, image=np.zeros((4, 4, 3), np.uint8))
    farm = SimpleNamespace(loop=None, labels={}, cfg=None, estop=SimpleNamespace(latched=False, reason=""),
                           expected_map=lambda: None, map_status=lambda image: ("unseen", None), clock=lambda: 0.0)
    return SimpleNamespace(worker=SimpleNamespace(running=True, latest=lambda: r), farm=farm, table=FakeTable(),
                           profile=SimpleNamespace(name="p"))


class TestFacadeView(Base):
    def test_the_view_passes_the_focus_check_while_farming(self):
        c = classic(obs()); pending = [True]
        c.farm.focus_check_pending = lambda: pending[0]
        f = AppFacade(c, later=lambda ms, fn: None)
        self.assertEqual(f.view().headline, "Ready")                                  # not farming: not asked
        c.farm.loop = SimpleNamespace(snapshot=lambda: farming())
        self.assertEqual(f.view().headline, TestFocusStatus.CHECK[0])
        pending[0] = False
        self.assertEqual(f.view().headline, "Searching for monsters")

    def test_the_view_names_the_identified_client(self):
        f = AppFacade(classic(obs()), later=lambda ms, fn: None)
        self.assertEqual(game(f.view()).sub, "800 x 600 · Not identified yet")      # no window measured yet
        client.observe((800, 600))
        self.assertEqual(game(f.view()).sub, "800 x 600 · Cosmic (Automatic)")
        client.set_manual(client.CLASSIC)
        self.assertEqual(game(f.view()).sub, "800 x 600 · Classic (Manual)")
        with mock.patch.object(release, "lab_mode", return_value=True):
            self.assertEqual(game(f.view()).sub, "800 x 600 · Cosmic (Lab)")


try:
    from tests.test_ui import app  # noqa: F401  (the offscreen QApplication)
    HAVE_QT = True
except ImportError:                                           # pragma: no cover - PySide6 missing
    HAVE_QT = False


def tearDownModule():
    """Destroy every Qt window before Python shuts down (otherwise PySide may crash in interpreter teardown)."""
    if HAVE_QT:
        import gc
        for w in app.topLevelWidgets():
            w.close(); w.deleteLater()
        app.processEvents(); gc.collect(); app.processEvents()


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestControllerBinding(Base):
    def setUp(self):
        super().setUp()
        from msbot.config import ConfigStore
        from msbot.ui.main_window import MainWindow
        from tests import synthetic as S
        from tests.test_ui import Loop
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile())
        self.store.save_app({"window_title": "MapleStory", "active_profile": "test"})
        client.save(self.store, client.COSMIC); reset()                    # saved earlier; this process starts on Automatic
        self.w = MainWindow(self.store, source_factory=lambda: Loop(S.scene(char=(640, 400, "left"))))
        self.addCleanup(self.w.deleteLater); self.addCleanup(self.w.close)

    def test_saved_choice_in_changes_saved(self):
        m = self.w.settings_model
        self.assertEqual((m.values()["game_client"], client.manual()), ("cosmic", "cosmic"))
        m.set("game_client", "classic")                                      # e.g. the React Settings card
        self.assertEqual(client.manual(), "classic")
        self.assertEqual(self.store.load_app()["game_client"], "classic")

    def test_the_settings_page_data_carry_the_client(self):
        from msbot.ui.page_data import PageData
        d = PageData(SimpleNamespace(classic=self.w), None).settings()
        self.assertEqual(d["client"], client.describe())
        self.assertEqual((d["client"]["client"], d["client"]["source"], d["bot"]["game_client"]),
                         ("cosmic", "manual", "cosmic"))
        self.assertEqual(set(d["client"]), {"client", "source", "choice", "size", "variant", "label"})


if __name__ == "__main__":
    unittest.main()
