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
from msbot.observation import CaptureStatus, Status, VitalObs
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
        t = game(SV.build(True, obs(), None, None, None, client=desc, now=NOW))
        self.assertEqual((t.value, t.sub), ("Connected", "800 x 600 · Cosmic (Automatic)"))
        self.assertEqual(game(SV.build(True, obs(), None, None, None, now=NOW)).sub, "800 x 600")   # no client: as before
        for o, value in ((None, "Not connected"), (obs(foreground=False), "Not in front")):   # only when connected
            t = game(SV.build(True, o, None, None, None, client=desc, now=NOW))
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
    BEGIN = (AWAY[0], AWAY[1], "Click the MapleStory window to begin. " + AWAY[2])   # W1 F7: before the run acted
    CHECK = ("Paused — checking MapleStory before resuming", SV.WARN, "No key is sent until the game is checked.")

    def head(self, *a, **k):
        v = SV.build(*a, now=NOW, **k); return (v.headline, v.tone, v.detail)

    def test_not_in_focus(self):
        self.assertEqual(self.head(True, obs(foreground=False), farming(), None, None), self.AWAY)
        for reason in ("game window is not in front", "game window not in front: paused, keys released"):
            self.assertEqual(self.head(True, obs(), farming(state="PAUSED", reason=reason), None, None), self.AWAY)
            self.assertEqual(self.head(True, None, farming(state="PAUSED", reason=reason), None, None), self.AWAY)
        self.assertEqual(self.head(True, obs(foreground=False), farming(), None, None, refocus=True), self.AWAY)
        self.assertEqual(self.head(True, obs(foreground=False), farming(mode="dry_run"), None, None), self.AWAY)

    def test_begin_only_before_the_run_acted(self):
        # W1 fix round item 6: "to begin" while the run has not started acting (SmartPatrolStatus.started False); a
        # focus pause after it acted, or a snapshot without the fact (the farm loop), keeps the earlier text
        for mode in ("smart_patrol", "smart_patrol_dry"):
            reason = "game window not in front: paused, keys released"
            self.assertEqual(self.head(True, obs(foreground=False), farming(mode=mode, started=False), None, None),
                             self.BEGIN)
            self.assertEqual(self.head(True, obs(), farming(mode=mode, state="PAUSED", reason=reason, started=False),
                                       None, None), self.BEGIN)
            self.assertEqual(self.head(True, obs(foreground=False), farming(mode=mode, started=True), None, None),
                             self.AWAY)
            self.assertEqual(self.head(True, obs(), farming(mode=mode, state="PAUSED", reason=reason, started=True),
                                       None, None), self.AWAY)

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


NOW = 500.0


def seen(**kw):
    """An observation captured at NOW with every reading OK (the engine's Observation fields the status model reads)."""
    d = dict(capture=CaptureStatus.OK, foreground=True, player=SimpleNamespace(facing="left"),
             player_status=Status.OK, monsters=(1, 2), monsters_status=Status.OK, monsters_age_s=0.0, t=NOW,
             hp=VitalObs(80.0), hp_status=Status.OK, mp=VitalObs(60.0), mp_status=Status.OK, marker=(50.0, 50.0),
             frame_size=(800, 600))
    d.update(kw); return SimpleNamespace(**d)


def tiles(view):
    return {t.key: t for t in view.tiles}


def patrol_run(**kw):
    d = dict(mode="smart_patrol", running=True, state="TRAVEL", reason="travel", target="-", stopped_reason="",
             attacks=0, pulses=0, turns=0, verified=0, unverified=0, hp_potions=0, native="", rb8_age_ms=None,
             monsters=dict(map="100040000", frame=7, frame_t=NOW - 0.3, status="ok", boxes=("a", "b", "c"), heights={}))
    d.update(kw); return SimpleNamespace(**d)


class TestDisplayHonesty(unittest.TestCase):
    """Dashboard display honesty (WP2, owner-approved 2026-12-09; DASHBOARD_REDESIGN_PREP.md section 3): one test per
    gap. Presentation only - the status model's texts and states, never a decision or a key."""

    def build(self, o=None, snap=None, **k):
        return SV.build(True, seen() if o is None else o, snap, None, None, now=k.pop("now", NOW), **k)

    def test_g1_hp_and_mp_four_states(self):
        """HP and MP show a value only when read (status OK) on a picture at most 0.8 s old with the game in front;
        otherwise "—" with the state (paused / stale / unavailable) and its reason. MP is View.mp, not a tile."""
        v = self.build()
        hp, mp = tiles(v)["hp"], v.mp
        self.assertEqual((hp.value, hp.kind, hp.progress, hp.sub), ("80%", SV.FRESH, 0.8, "Stops below 30%"))
        self.assertEqual((mp.key, mp.value, mp.kind, mp.progress), ("mp", "60%", SV.FRESH, 0.6))
        self.assertNotIn("mp", tiles(v))                                     # the six tiles stay six
        self.assertEqual(len(v.tiles), 6)
        cases = (
            (seen(foreground=False), SV.PAUSED, SV.PAUSED_SUB),
            (seen(t=NOW - 0.81), SV.STALE, SV.STALE_SUB),
            (seen(hp=None, hp_status=Status.NOT_CONFIGURED, mp=None, mp_status=Status.NOT_CONFIGURED), SV.UNAVAILABLE,
             "bar not calibrated"),
            (seen(hp=None, hp_status=Status.EMPTY_OR_MISALIGNED, mp=None, mp_status=Status.EMPTY_OR_MISALIGNED),
             SV.UNAVAILABLE, "bar not readable now"),
            (seen(t=None), SV.UNAVAILABLE, "Reading time unknown"),
            (seen(t=NOW + 1.0), SV.UNAVAILABLE, "Reading time unknown"),        # another clock: never "fresh"
        )
        for o, kind, why in cases:
            v = self.build(o)
            for t in (tiles(v)["hp"], v.mp):
                self.assertEqual((t.value, t.kind, t.progress), (SV.UNKNOWN, kind, None), (t.key, kind))
                self.assertIn(why, t.sub, (t.key, kind))
                self.assertNotIn("%", t.value)
        self.assertEqual(tiles(self.build(seen(hp=None, hp_status=Status.ERROR)))["hp"].tone, SV.WARN)   # unreadable HP
        self.assertEqual(tiles(self.build(seen(t=NOW - 0.79)))["hp"].kind, SV.FRESH)          # the limit is 0.8 s
        not_live = SV.build(False, None, None, None, None, now=NOW)
        self.assertEqual((not_live.mp.value, not_live.mp.kind), ("Waiting", SV.UNAVAILABLE))

    def test_g5_view_kind_beside_the_unchanged_texts(self):
        self.assertEqual(SV.build(False, None, None, None, None, now=NOW).kind, "idle")
        self.assertEqual(SV.build(True, None, None, None, None, now=NOW).kind, "connecting")
        self.assertEqual(self.build(seen(capture=CaptureStatus.WINDOW_NOT_FOUND)).kind, "connecting")
        self.assertEqual(self.build().kind, "ready")
        self.assertEqual(self.build(seen(foreground=False)).kind, "ready")
        self.assertEqual(self.build(snap=farming()).kind, "running")
        self.assertEqual(self.build(seen(foreground=False), farming()).kind, "paused_focus")
        self.assertEqual(self.build(snap=farming(), refocus=True).kind, "checking")
        stopped = farming(running=False, stopped_reason="HP 20% below 30%")
        self.assertEqual((self.build(snap=stopped).kind, self.build(snap=stopped).headline), ("stopped_safety", "Stopped"))
        self.assertEqual(self.build(snap=farming(running=False, stopped_reason="session time limit")).kind, "stopped")
        v = self.build(snap=farming(running=False), estop_reason="F12")
        self.assertEqual((v.kind, v.headline), ("estop", "Emergency stop"))

    def test_g6_character_not_calibrated_is_not_hidden(self):
        c = tiles(self.build(seen(player=None, player_status=Status.NOT_CONFIGURED)))["character"]
        self.assertEqual((c.value, c.tone), ("Not calibrated", SV.WARN)); self.assertIn("Calibrate", c.sub)
        c = tiles(self.build(seen(player=None, player_status=Status.NOT_FOUND)))["character"]
        self.assertEqual(c.value, "Not visible")                               # calibrated but not seen: as before
        c = tiles(self.build(seen(player=None, player_status=Status.NOT_CONFIGURED, foreground=False)))["character"]
        self.assertEqual(c.value, "Not calibrated")                            # a setup fact: shown in every state

    def test_m4_character_and_area_follow_the_reading_rule(self):
        """WP2 review m4: "Found · Facing left" and the farm loop's Inside / Outside are readings of the picture: shown
        only when it is at most 0.8 s old with the game in front, otherwise "—" with the reason."""
        cfg = SimpleNamespace(left_bound=20.0, right_bound=80.0, min_hp_pct=30)
        b = lambda o: tiles(SV.build(True, o, None, cfg, None, now=NOW))      # noqa: E731
        t = b(seen())
        self.assertEqual((t["character"].value, t["character"].kind), ("Found", SV.FRESH))
        self.assertEqual((t["area"].value, t["area"].kind), ("Inside", SV.FRESH))
        for o, state, sub in ((seen(foreground=False), SV.PAUSED, SV.PAUSED_SUB),
                              (seen(t=NOW - 0.81), SV.STALE, SV.STALE_SUB),
                              (seen(t=None), SV.UNAVAILABLE, "Reading time unknown"),
                              (seen(t=NOW + 5.0), SV.UNAVAILABLE, "Reading time unknown")):       # a future time
            t = b(o)
            for k in ("character", "area"):
                self.assertEqual((t[k].value, t[k].kind, t[k].sub), (SV.UNKNOWN, state, sub), (k, state))
        self.assertEqual(b(seen(t=NOW - 0.79))["character"].kind, SV.FRESH)
        self.assertIn("not in focus", SV.PAUSED_SUB)                            # n4: one wording with the headline
        self.assertEqual(SV.PAUSED_SUB, SV.FOCUS_PAUSED)

    def test_g7_monsters_from_the_runs_picture_during_smart_patrol(self):
        """During a Smart Patrol input run the count is the run's R-B8 picture (3 boxes), not the engine's per-frame
        list (2), and only while that picture is usable (monster_source rules at 0.8 s)."""
        from msbot.smart_patrol.monster_source import from_rb8, usable
        m = tiles(self.build(snap=patrol_run()))["monsters"]
        self.assertEqual((m.value, m.kind), ("3 nearby", SV.FRESH))
        self.assertEqual(tiles(self.build())["monsters"].value, "2 nearby")   # not running: the engine's list
        for pic, kind in ((dict(frame_t=NOW - 0.81), SV.STALE), (dict(frame_t=None), SV.UNAVAILABLE),
                          (dict(status="error"), SV.UNAVAILABLE), (dict(frame_t=NOW + 1.0), SV.UNAVAILABLE)):
            run = patrol_run(); run.monsters = dict(run.monsters, **pic)
            m = tiles(self.build(snap=run))["monsters"]
            self.assertEqual((m.value, m.kind), (SV.UNKNOWN, kind), pic)
            r = run.monsters
            mv = from_rb8(SimpleNamespace(frame_t=r["frame_t"], status=r["status"], monsters=r["boxes"], frame_id=7))
            self.assertFalse(usable(mv, NOW, SV.STALE_S), pic)                 # the same verdict as the decision
        self.assertEqual(tiles(self.build(snap=patrol_run(monsters=None)))["monsters"].kind, SV.UNAVAILABLE)
        self.assertEqual(tiles(self.build(seen(foreground=False), patrol_run()))["monsters"].kind, SV.PAUSED)
        self.assertEqual(tiles(self.build(snap=patrol_run(mode="smart_patrol_dry")))["monsters"].value, "2 nearby")
        self.assertEqual(tiles(self.build(seen(monsters_age_s=0.6, t=NOW - 0.3)))["monsters"].kind, SV.STALE)
        self.assertEqual(tiles(self.build(seen(monsters=(), monsters_status=Status.NOT_CONFIGURED)))["monsters"].value,
                         SV.UNKNOWN)                                            # no monsters set up: never "None nearby"

    def test_w1_f1_feet_hint_from_the_runs_off_level_figure(self):
        """W1 C.5 (F1): the run's own figure (SmartPatrolStatus.off_level_s, app_run.off_level_stretch over the
        controller's F0 funnel) >= 20 s on a CURRENT picture with monsters: the Monsters tile says so, as a warning the
        Dashboard lists (tileNotes). Display only; every other case unchanged."""
        m = tiles(self.build(snap=patrol_run(off_level_s=20.0)))["monsters"]
        self.assertEqual((m.value, m.tone, m.kind), (SV.OFF_LEVEL_HINT, SV.WARN, SV.FRESH))
        self.assertEqual(m.value, "Recognised, none on your level for 20 s - check the feet calibration")
        self.assertEqual(m.sub, "3 nearby - seen by the run's monster scan")
        for off in (None, 19.9, "20", float("nan")):
            m = tiles(self.build(snap=patrol_run(off_level_s=off)))["monsters"]
            self.assertEqual((m.value, m.tone), ("3 nearby", SV.INFO), off)
        self.assertEqual(tiles(self.build(snap=patrol_run()))["monsters"].value, "3 nearby")     # no figure at all
        run = patrol_run(off_level_s=60.0); run.monsters = dict(run.monsters, boxes=())
        self.assertEqual(tiles(self.build(snap=run))["monsters"].value, "None nearby")           # nobody seen now
        run = patrol_run(off_level_s=60.0); run.monsters = dict(run.monsters, frame_t=NOW - 0.81)
        self.assertEqual(tiles(self.build(snap=run))["monsters"].kind, SV.STALE)                 # an old picture
        self.assertEqual(tiles(self.build(seen(foreground=False), patrol_run(off_level_s=60.0)))["monsters"].kind,
                         SV.PAUSED)
        self.assertEqual(tiles(self.build(snap=patrol_run(mode="smart_patrol_dry", off_level_s=60.0)))["monsters"].value,
                         "2 nearby")                                            # not the run's picture: no figure

    def test_w1_f1_the_off_level_stretch(self):
        from msbot.smart_patrol.app_run import SmartPatrolStatus, off_level_stretch as ols
        off = dict(rec=3, own=0, ends=0, level=3)
        self.assertEqual(ols(None, off, 10.0), (10.0, 10.0))                   # starts
        self.assertEqual(ols((10.0, 10.0), off, 31.0), (10.0, 31.0))           # extends
        for neutral in (None, "x", dict(rec=0, own=0, ends=0, level=0), dict(rec=2, own=0, ends=0, level=0)):
            self.assertEqual(ols((10.0, 31.0), neutral, 40.0), (10.0, 31.0), neutral)   # nothing seen / no FARM tick
        for ends in (dict(rec=3, own=1, ends=0, level=2), dict(rec=3, own=0, ends=1, level=2), dict(rec=None),
                     dict(rec=None, movement_only=True)):
            self.assertIsNone(ols((10.0, 31.0), ends, 40.0), ends)            # one on the level / no monster source
        self.assertIsNone(ols(None, dict(rec=0, own=0, ends=0, level=0), 5.0))
        self.assertIsNone(SmartPatrolStatus().off_level_s)

    def test_w1_f1_the_runs_status_carries_the_figure(self):
        """SmartPatrolRun._show passes the session row's funnel (executor: rec["funnel"]) through, input mode only."""
        import threading
        from msbot.smart_patrol import app_run as AR
        t = [100.0]
        run = SimpleNamespace(mode=AR.INPUT_MODE, _native_t=0.0, clock=lambda: t[0], _status_lock=threading.Lock(),
                              status=AR.SmartPatrolStatus(), session=SimpleNamespace(attack_gate=None, potion_gate=None),
                              _off_level=None, _native_text=lambda: "",
                              _events=None)                      # 0.1.6 D-3: no standard run log in this stand-in
        show = lambda funnel: AR.SmartPatrolRun._show(run, dict(state="FARM", reason="x", funnel=funnel))   # noqa: E731
        show(dict(rec=2, own=0, ends=0, level=2)); self.assertEqual(run.status.off_level_s, 0.0)
        t[0] = 112.0; show(None); self.assertEqual(run.status.off_level_s, 0.0)            # a tick without a FARM decision
        t[0] = 121.04; show(dict(rec=1, own=0, ends=0, level=1)); self.assertEqual(run.status.off_level_s, 21.0)
        t[0] = 122.0; show(dict(rec=3, own=1, ends=0, level=2)); self.assertIsNone(run.status.off_level_s)
        run.mode, run._off_level = "smart_patrol_dry", (0.0, 50.0)                          # a no-key run: not filled
        AR.SmartPatrolRun._show(run, dict(state="FARM", reason="x", sent="-", funnel=dict(rec=1, own=0, ends=0, level=1)))
        self.assertIsNone(run.status.off_level_s)

    def test_w1_fix_round_item6_the_run_started_fact(self):
        """SmartPatrolStatus.started: False until a session row with an intent (the session's guards passed, so the
        game was in front); a guard's pause (no state: focus, stale, missing) leaves it; it stays True afterwards."""
        import threading
        from msbot.smart_patrol import app_run as AR
        for mode in (AR.INPUT_MODE, "smart_patrol_dry"):
            run = SimpleNamespace(mode=mode, _native_t=0.0, clock=lambda: 100.0, _status_lock=threading.Lock(),
                                  status=AR.SmartPatrolStatus(), session=SimpleNamespace(attack_gate=None, potion_gate=None),
                                  _off_level=None, _native_text=lambda: "",
                                  _events=None)                  # 0.1.6 D-3: no standard run log in this stand-in
            self.assertIs(run.status.started, False)
            pause = dict(state=None, sent="game window not in front: paused, keys released")
            AR.SmartPatrolRun._show(run, pause); self.assertIs(run.status.started, False, mode)
            AR.SmartPatrolRun._show(run, dict(state="SEARCH", reason="x", sent="-")); self.assertIs(run.status.started, True)
            AR.SmartPatrolRun._show(run, pause); self.assertIs(run.status.started, True, mode)
            self.assertEqual(run.status.state, "PAUSED")

    def test_g8_smart_patrol_states_use_the_overlays_words(self):
        from msbot.ui import run_words
        for st, head in (("TRAVEL", "Traveling"), ("JUMP", "Traveling"), ("CLIMB", "Climbing"),
                         ("RECOVER", "Recovering"), ("WAIT", "Waiting"), ("LOCATED", "Hidden")):
            v = self.build(snap=patrol_run(state=st))
            self.assertEqual(v.headline, head, st)
            self.assertEqual(v.headline.upper(), run_words.STATE_WORD[st])
        v = self.build(snap=patrol_run(state="LATCHED", reason="recovery exhausted"))
        self.assertEqual((v.headline, v.tone, v.kind), ("Stopped", SV.BAD, "stopped"))
        self.assertEqual(self.build(snap=patrol_run(state="-")).headline, "Farming")          # before the first decision
        self.assertEqual(self.build(snap=patrol_run(state="NEW_STATE")).headline, "Farming")  # unknown: not another word
        self.assertEqual(self.build(snap=farming()).headline, "Searching for monsters")       # unchanged

    def test_g16_hp_limit_follows_the_run(self):
        from msbot.farm.config import FarmConfig
        from msbot.smart_patrol.executor import SessionLimits
        cfg = FarmConfig(min_hp_pct=55.0)
        hp = lambda **k: tiles(SV.build(True, seen(), now=NOW, cfg=cfg, map_state=None, **k))["hp"]   # noqa: E731
        self.assertEqual(hp(snap=None).sub, "Stops below 55%")                             # a FarmLoop mode
        lim = SessionLimits().min_hp_pct
        self.assertEqual(hp(snap=None, patrol=("100040000", None)).sub, f"Stops below {lim:.0f}%")   # SP chosen
        self.assertEqual(hp(snap=patrol_run()).sub, f"Stops below {lim:.0f}%")                      # SP running
        self.assertEqual(hp(snap=farming(), patrol=("100040000", None)).sub, "Stops below 55%")      # farm loop runs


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
