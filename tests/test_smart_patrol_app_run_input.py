"""F-13 completion, packages A3 / A4 (2026-12-07): the application's Smart Patrol run WITH GAME INPUT
(msbot/smart_patrol/app_run.py, mode "smart_patrol") - OFFLINE ONLY. Keys go to a FakeKeyboard behind a real InputEngine
(nothing reaches the OS); the game is the closed-loop mock (tests/smart_patrol_sim.py, smart_patrol_sim_vitals.py:
SIMULATOR ASSUMPTIONS, labelled there); R-B8 is a fake with the Diagnostics interface the run uses (its pictures are
the mock's asynchronous MonsterViews), except the release scan, which runs the real rb8.diagnostics.Diagnostics without
a catalog.

The Lab harness drives the THREADED run (start: the registration start gate on the run thread, R-B8 started and
stopped by the run, the decision loop, the teardown and summary.json) in LOCK-STEP with the mock: during the start gate
every frame request is a new mock frame; afterwards each decision is followed by exactly one mock step that applies the
keys the decision left on the keyboard (the action mapping of tests/smart_patrol_sim_vitals.run_vitals). The run's
clock is the mock's time, so a 60 s session takes about 600 decisions. Test-side only: the minimap registration is the
mock's own offset (assembly.register patched, as tests/test_smart_patrol_app_run.TestRunThread does), and TICK_S is set
just below the mock's 0.1 s step (the mock's times are rounded to 1 ms; nothing else changes).

Covered (plan section B of the F-13 completion): B1 (no key path without the caller's engine and configuration), B6
at run level (every stop: keys released, every key-down matched by a key-up, no key-down after the stop, the R-B8
thread ended), B10 (closed loop on FSoE and HHG I: movement / + combat / + HP potions), B19 at the session level, B20
(native active / DEGRADED / fault), B22 (text-only bounded evidence, evidence_room, release scan)."""
import ast
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import ExitStack
from dataclasses import fields, replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as SIM  # noqa: E402
from smart_patrol_sim_vitals import CombatGame  # noqa: E402
from test_smart_patrol_stage2 import FakeKeyboard, FastEStop  # noqa: E402

import rb8.diagnostics as RD  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import InputEngine  # noqa: E402
from msbot.observation import Status  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402

FSOE = "100040000"                 # The Forest South of Ellinia
HHG1 = "104040000"                 # Henesys Hunting Ground I
SAVED = replace(FarmConfig(), key_attack="z", hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end",
                mp_potion_pct=20.0)                                       # complete map settings, an MP key included
GUARD = ["alt", "ctrl", "delete", "down", "end", "left", "right", "up", "z"]
CONSTS = [c for _, c, _ in AC.CAPABILITIES]
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".mp4", ".avi", ".npy")


def resolved(mid, request=None, saved=SAVED, approve=True, attack_key="z", guard=GUARD):
    """app_config.resolve with the map's saved settings patched and every approval constant set to `approve` (a test
    never depends on the committed values)."""
    store = types.SimpleNamespace(root=Path(tempfile.gettempdir()) / "msbot-app-run-input-store")
    with ExitStack() as st:
        for c in CONSTS:
            st.enter_context(mock.patch.object(AC, c, approve))
        st.enter_context(mock.patch("msbot.map_settings.load", return_value=(saved, "map settings")))
        return AC.resolve(store, mid, request or AC.RunRequest(), attack_key, guard)


class FakeRb8:
    """The rb8.diagnostics.Diagnostics interface the run uses (map_profile, start, stop, latest, presented, fatal,
    native_status, _thread, recorder, profiler). Its result is the mock's current monster picture (`view`, a
    MonsterView: CombatGame's asynchronous R-B8-like pictures) as an rb8 Result; its thread only waits for stop()."""

    def __init__(self, state="active", reason="native pre-pass in use", start_error=None, profile_error=None):
        self.state, self.reason, self.start_error, self.profile_error = state, reason, start_error, profile_error
        self.fatal = self.recorder = self.profiler = self._thread = self.thread = None
        self.view, self.mid, self.started, self.stops, self.shown, self.profiles = None, None, [], 0, 0, []
        self._ev = threading.Event()

    def map_profile(self, mid):
        if self.profile_error is not None:
            raise self.profile_error
        self.profiles.append(mid)

    def native_status(self):
        return dict(state=self.state, reason=self.reason, self_test_ms=1.5, fatal=self.fatal)

    def start(self, get_frame, get_map_id, **kw):
        if self.start_error is not None:
            raise self.start_error
        self.started.append(kw); self.get_frame, self.get_map_id = get_frame, get_map_id
        self.thread = self._thread = threading.Thread(target=self._ev.wait, name="fake-rb8", daemon=True)
        self._thread.start()

    def stop(self):
        self.stops += 1
        if self._thread is not None:
            self._ev.set(); self._thread.join(2.0); self._thread = None

    def latest(self):
        v = self.view
        if v is None:
            return None
        return RD.Result(v.frame_id, v.picture_t, self.mid, "ok" if v.ok else "R-B8 unavailable", 3, tuple(v.monsters),
                         {}, 40.0, v.picture_t)

    def presented(self, result, now=None):
        self.shown += 1


class NoCatalogDiagnostics(RD.Diagnostics):
    """The REAL R-B8 Diagnostics (thread, recorder, latest, presented, stop) without a catalog: its detections report
    the missing catalog, and the map profile is answered as 'no references' (the real one needs the catalog)."""

    def map_profile(self, map_id):
        return "R-B8 catalog unavailable", 0, None, {}, {}


class Lab:
    """The threaded input run in lock-step with the mock (module docstring). hook(lab) runs after every mock step,
    before the new frame is published (scenario injection: HP, a hidden character, a native fault ...); obs_filter(o)
    changes the published observation; score: the registration score the patched register returns."""

    def __init__(self, test, mid, seed=1, game=None, request=None, saved=SAVED, rb8=None, root=None, hook=None,
                 obs_filter=None, score=None, safety_age=None, res=None, detailed=None):
        self.test, self.mid = test, mid
        self.g = game or CombatGame(mid, seed, contact_dmg=0.0, **CombatGame.MEASURED)
        self.kb, self.es, self.lock = FakeKeyboard(), FastEStop(), threading.RLock()
        self.eng = InputEngine(self.kb, lambda: True, self.es, clock=self.clock)
        self.rb8 = FakeRb8() if rb8 is None else rb8
        if self.rb8 is not False:
            self.rb8.mid = mid
        self.res = res or resolved(mid, request, saved)
        self.notes, self.recs, self.offs, self.bad_downs = [], [], {}, []
        self.hook, self.obs_filter, self.score, self.steps, self.n_ev = hook, obs_filter, score, 0, 0
        self.cur = None
        self.run = AR.SmartPatrolRun(self.latest, GC.Catalog(GC.ROOT), mid, self.es, notify=self.notes.append,
                                     clock=self.clock, log_root=root, safety_age=safety_age, detailed=detailed)
        self._decide = self.run.decide
        self.run.decide = self.decide                                  # the run thread calls the instance attribute
        down = self.kb.down

        def guarded(key):                                              # B6: no key-down once stopped
            ses = self.run.session
            if self.run._ended or (ses is not None and ses.stopped):
                self.bad_downs.append((round(self.g.t, 3), key))
            down(key)
        self.kb.down = guarded
        self.publish(*self.g.observe())

    def clock(self):
        return self.g.t

    def publish(self, o, off, mv):
        if self.obs_filter is not None:
            o = self.obs_filter(self, o)
        self.offs[o.frame_id] = off if self.score is None else (off[0], off[1], self.score)
        self.cur = types.SimpleNamespace(obs=o, image=self.g.screen())
        if self.rb8 is not False:
            self.rb8.view = mv

    def register(self, obs, image, reg, cfg=None, timed=None):
        return obs, self.offs.get(obs.frame_id)

    def latest(self):
        with self.lock:
            if self.run.gate_check is None and self.run.mode == AR.INPUT_MODE:   # the start gate: a new frame per ask
                self.step(None)
            return self.cur

    def step(self, act):
        self.g.apply(act); self.steps += 1
        if self.hook is not None:
            self.hook(self)
        self.publish(*self.g.observe())

    def decide(self, obs, image=None, offset=AR._REGISTER):
        rec = self._decide(obs, image, offset)
        with self.lock:
            if rec is not None:
                g = self.g
                self.recs.append(dict(rec, game_platform=g.s.platform, game_rope=g.s.rope, game_hp=round(g.v["hp"], 1)))
            self.eng.check_leases()                                    # the watchdog pass (its thread also runs)
            new = self.kb.events[self.n_ev:]; self.n_ev = len(self.kb.events)
            pulsed = {k for e, k in new if e == "down"}
            fc, ex = self.res.farm_cfg, self.run.session.ex.cfg
            if fc.hp_potion_key and fc.hp_potion_key in pulsed:
                self.g.drink("hp")
            held = self.kb.down_keys
            toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if ex.key_jump in pulsed else [])
            act = ("+".join(toks) if len(toks) > 1 and toks != ["up", "jump"] else
                   "jump_up" if toks == ["up", "jump"] else
                   next((a for a in ("left", "right", "up", "down") if a in held), None)
                   or next((("tap_" + k) for k in ("left", "right") if k in pulsed), None)
                   or ("attack" if ex.key_attack in pulsed else None))
            self.step(act)
        return rec

    def go(self, timeout=60.0):
        """start, wait for the run's own end (or the timeout), then stop (idempotent): the final snapshot."""
        with ExitStack() as st:
            st.enter_context(mock.patch.object(AR, "TICK_S", 0.095))
            st.enter_context(mock.patch("msbot.smart_patrol.assembly.register", self.register))
            self.run.start(AR.INPUT_MODE, engine=self.eng, resolved=self.res, rb8=self.rb8 or None)
            self.test.addCleanup(self.run.stop, "test cleanup")
            self.run._done.wait(timeout)
            self.run.stop("test end")
        return self.run.snapshot()

    # ------------------------------------------------------------------ B6 evidence
    def assert_clean_stop(self, reason_start):
        t = self.test
        snap = self.run.snapshot()
        t.assertFalse(snap.running, snap)
        t.assertTrue(str(snap.stopped_reason).startswith(reason_start), (snap.stopped_reason, reason_start))
        t.assertEqual(self.bad_downs, [], "a key-down after the stop")
        state = {}
        for e, k in self.kb.events:                                     # every key-down matched by a key-up
            if e == "down":
                state[k] = state.get(k, 0) + 1
            else:
                t.assertGreater(state.get(k, 0), 0, f"key-up of {k} without its key-down")
                state[k] -= 1
        t.assertEqual({k: n for k, n in state.items() if n}, {}, "keys left down")
        t.assertEqual(self.kb.down_keys, set()); t.assertEqual(self.eng.held, set())
        th = self.run._thread
        t.assertFalse(any(x.name == "smart-patrol-app" and x.is_alive() for x in threading.enumerate()), th)
        if isinstance(self.rb8, FakeRb8):
            t.assertEqual(self.rb8.stops, 1 if self.rb8.started else 0)
            t.assertTrue(self.rb8.thread is None or not self.rb8.thread.is_alive(), "the R-B8 thread still runs")
        return snap

    def downs(self):
        return [k for e, k in self.kb.events if e == "down"]


def tmpdir(test):
    d = Path(tempfile.mkdtemp()); test.addCleanup(shutil.rmtree, d, True)
    return d


def summary(run):
    return json.loads((run.log_dir / "summary.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------------------------------- B1
class TestNoKeyPathWithoutTheCallersEngine(unittest.TestCase):
    """B1: the module never names a real key path; input mode builds NOTHING without the caller's engine and a resolved
    configuration (and refuses a refused / MP / mismatched configuration, combat without R-B8, a faulted R-B8)."""

    FORBIDDEN = {"Win32Keyboard", "ReleaseGuard", "release_guard", "start_hotkey", "InputOwner", "SendInput",
                 "keybd_event", "ctypes", "win32api", "pydirectinput", "pyautogui"}

    def test_static_names(self):
        src = Path(AR.__file__).read_text(encoding="utf-8")
        names = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Name):
                names.add(node.id)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
            elif isinstance(node, ast.Import):
                names.update(p for a in node.names for p in a.name.split("."))
            elif isinstance(node, ast.ImportFrom):
                names.update((node.module or "").split(".")); names.update(a.name for a in node.names)
        self.assertEqual(names & self.FORBIDDEN, set())
        self.assertEqual((AR.INPUT_MODE, AR.NO_KEY_MODE), ("smart_patrol", "smart_patrol_dry"))

    def nothing_built(self, run, root):
        self.assertIsNone(run.session); self.assertIsNone(run.engine); self.assertIsNone(run._thread)
        self.assertIsNone(run.resolved); self.assertIsNone(run.rb8)
        self.assertEqual(list(root.iterdir()), [])                     # not even a log folder

    def test_input_mode_without_an_engine_or_a_configuration_raises_and_builds_nothing(self):
        root = tmpdir(self); res = resolved(FSOE)
        eng = InputEngine(FakeKeyboard(), lambda: True, FastEStop())
        for kw in ({}, {"engine": eng}, {"resolved": res}, {"resolved": res, "rb8": FakeRb8()}):
            for call in ("prepare", "start"):
                with self.subTest(kw=sorted(kw), call=call):
                    run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop(), log_root=root)
                    with self.assertRaises(ValueError):
                        getattr(run, call)(AR.INPUT_MODE, **kw)
                    self.nothing_built(run, root)

    def test_configurations_that_cannot_run_raise_and_build_nothing(self):
        root = tmpdir(self)
        eng = InputEngine(FakeKeyboard(), lambda: True, FastEStop())
        ok = resolved(FSOE)
        faulted = FakeRb8(); faulted.fatal = "native fault: access violation"
        cases = {"refused": (replace(ok, refusal="combat cannot run: x"), FakeRb8()),
                 "another map": (replace(ok, map_id=HHG1), FakeRb8()),
                 # an MP key: not authorized in the release; in the 0.1.6 combat test build, not one of the run's
                 # keys (MINOR-1) - refused in both
                 "an MP key": (replace(ok, farm_cfg=replace(ok.farm_cfg, mp_potion_key="end")), FakeRb8()),
                 "combat without R-B8": (ok, None),
                 "a faulted R-B8": (ok, faulted)}
        for name, (res, rb8) in cases.items():
            with self.subTest(name):
                run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop(), log_root=root)
                with self.assertRaises(ValueError):
                    run.start(AR.INPUT_MODE, engine=eng, resolved=res, rb8=rb8)
                self.nothing_built(run, root)
        self.assertEqual(eng.kb.events, [])

    def test_minor1_an_mp_key_outside_the_runs_keys_is_refused(self):
        """0.1.6 settings review MINOR-1: an MP potion key that is not in the run's keys AND the key-release guard's
        list is refused before anything is built (like the skill's key, m6). The release refuses any MP key earlier
        (not authorized; the "an MP key" case above), so the MP authorization is patched here to reach the check; a
        consistent configuration (the key in both lists, as resolve() gives it) is built."""
        from msbot.smart_patrol import skill as SKILL
        root = tmpdir(self)
        eng = InputEngine(FakeKeyboard(), lambda: True, FastEStop())
        ok = replace(resolved(FSOE), jump_attack=())                    # (the test build: jump attacks are on by
        fc = replace(ok.farm_cfg, mp_potion_key="end")                  #  default; this test is about the MP key)
        keys = tuple(sorted({*ok.session_keys, "end"}))                  # resolve() put no MP key in the run's keys
        guard, no_end = tuple(ok.release_keys), tuple(k for k in ok.release_keys if k != "end")
        self.assertNotIn("end", ok.session_keys); self.assertIn("end", guard)
        with mock.patch.object(SKILL, "MP_POTION_LIVE_APPROVED", True), \
                mock.patch.object(AC, "c2_authorize", lambda cap: (cap == SKILL.CAPABILITY_MP, "test")):
            for name, res in (("not a session key", replace(ok, farm_cfg=fc)),
                              ("not a guard key", replace(ok, farm_cfg=fc, session_keys=keys, release_keys=no_end)),
                              ("neither", replace(ok, farm_cfg=fc, release_keys=no_end))):
                with self.subTest(name):
                    run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop(), log_root=root)
                    with self.assertRaisesRegex(ValueError, "the MP potion key is not one of this session's keys"):
                        run.prepare(AR.INPUT_MODE, engine=eng, resolved=res, rb8=FakeRb8())
                    self.nothing_built(run, root)
            run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop())
            run.prepare(AR.INPUT_MODE, engine=eng, resolved=replace(ok, farm_cfg=fc, session_keys=keys,
                                                                     release_keys=guard), rb8=FakeRb8())
            self.addCleanup(run.stop, "test end")
            self.assertEqual(run.session.potion_gate.cfg.mp_potion_key, "end")
        self.assertEqual(eng.kb.events, [])

    def test_the_no_key_mode_takes_no_engine_configuration_or_r_b8(self):
        eng = InputEngine(FakeKeyboard(), lambda: True, FastEStop())
        for kw in ({"engine": eng}, {"resolved": resolved(FSOE)}, {"rb8": FakeRb8()}):
            run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop())
            with self.assertRaises(ValueError):
                run.prepare(AR.NO_KEY_MODE, **kw)
            self.assertIsNone(run.session)


# ------------------------------------------------------------------------------------------------------------ B19
class TestTheValidatedConfiguration(unittest.TestCase):
    """B19 at the session level: the default request with complete settings builds the validated lab configuration -
    the production profile with combat, J2, the located walk, monster goals; the React attack key; HP potions only; the
    REAL limits (time cap = the length, NO climb test cap, no-movement and no-progress watchdogs on)."""

    def prepared(self, request=None, rb8=True):
        res = resolved(FSOE, request)
        eng = InputEngine(FakeKeyboard(), lambda: True, FastEStop())
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop())
        run.prepare(AR.INPUT_MODE, engine=eng, resolved=res, rb8=FakeRb8() if rb8 else None)
        self.addCleanup(run.stop, "test end")
        return run, res, eng

    def test_the_default_request(self):
        run, res, eng = self.prepared()
        cfg, ses = run.ctl.cfg, run.session
        self.assertEqual((cfg.enabled, cfg.movement_only, cfg.validate_transitions, cfg.recovery), (True, False, False, True))
        self.assertEqual((cfg.jump_grab, cfg.stand_jump_grab, cfg.located_walk), (True, True, True))
        self.assertTrue(run.ctl._goals_on())                           # monster goals (and N1 rope jumps, M5 progress)
        self.assertEqual((cfg.monster_goals, cfg.rope_jumps), (True, True))
        self.assertTrue(ses.ex.cfg.allow_attack); self.assertEqual(ses.ex.cfg.key_attack, "z")
        self.assertIs(ses.engine, eng); self.assertIs(run.engine, eng)  # the caller's engine, nothing else
        fc = run.ctl.farm_cfg
        self.assertEqual((fc.key_attack, fc.hp_potion_key, fc.hp_potion_pct, fc.mp_potion_key), ("z", "delete", 50.0, ""))
        self.assertIsNotNone(ses.potion_gate); self.assertIsNotNone(ses.attack_gate)
        self.assertEqual(ses.lim, SessionLimits(max_seconds=300.0, max_climb_attempts=None))   # every other guard at its default
        self.assertEqual((ses.lim.max_climb_attempts, ses.lim.no_move_s, ses.lim.no_progress_s), (None, 3.0, 120.0))
        self.assertEqual((ses.lim.lost_stop_s, ses.lim.min_hp_pct, ses.lim.hp_unreadable_s, ses.lim.stale_s,
                          ses.lim.perception_stall_s), (3.0, 30.0, 1.0, 0.8, 30.0))   # the safety stops, unchanged
        snap = run.snapshot()
        self.assertEqual((snap.mode, snap.native, snap.features["combat"], snap.features["mp_potions"]),
                         (AR.INPUT_MODE, "active", True, False))

    def test_a_long_session_has_its_time_limit_and_no_climb_cap_and_movement_only_has_no_combat(self):
        run, res, _ = self.prepared(replace(AC.RunRequest(), seconds=2400.0))
        self.assertEqual(run.session.lim, SessionLimits(max_seconds=2400.0, max_climb_attempts=None))
        run2, _, _ = self.prepared(replace(AC.RunRequest(), combat=False, hp_potions=False), rb8=False)
        self.assertTrue(run2.ctl.cfg.movement_only); self.assertFalse(run2.session.ex.cfg.allow_attack)
        self.assertFalse(run2.ctl._goals_on()); self.assertIsNone(run2.session.potion_gate)
        self.assertEqual(run2.snapshot().native, "DEGRADED: R-B8 is not running")   # native requested, no R-B8 given

    def test_the_limits_must_be_the_resolved_ones(self):
        res = resolved(FSOE)
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop())
        with self.assertRaises(ValueError):
            run.prepare(AR.INPUT_MODE, engine=InputEngine(FakeKeyboard(), lambda: True, FastEStop()),
                        resolved=replace(res, climb_cap=11), rb8=FakeRb8())
        self.assertIsNone(run.session)


# ------------------------------------------------------------------------------------------------------------ B10
class TestClosedLoop(unittest.TestCase):
    """B10: the input run patrols the mock through its own start gate: >= 1 verified level change, never an unverified
    one, the end 'session time limit', session_checks K1-K3 without a violation (the session log and the R-B8 log
    joined tick by tick), a potion within 1 s of the HP threshold crossing, the saved MP key never pressed."""

    SECONDS = 60.0

    def lab(self, mid, seed, combat, potions, **kw):
        req = replace(AC.RunRequest(), combat=combat, hp_potions=potions, seconds=self.SECONDS)
        return Lab(self, mid, seed, request=req, root=tmpdir(self), **kw)

    def hit_once(self, at):
        """SIMULATOR SCENARIO: one hit to 45 % HP (below the 50 % potion level, above the 30 % stop), the first mock
        step at or after `at` s with the character standing on a platform."""
        done = {}

        def hook(lab):
            if not done and lab.g.t >= at and lab.g.s.platform is not None and lab.g.s.rope is None:
                lab.g._set("hp", 45.0); done["t"] = lab.g.t
        return hook, done

    def check(self, lab, snap, potions=False, hit=None):
        self.assertTrue(str(snap.stopped_reason).startswith("session time limit"), snap.stopped_reason)
        lab.assert_clean_stop("session time limit")
        self.assertGreaterEqual(snap.verified, 1, snap); self.assertEqual(snap.unverified, 0, snap)
        for r in lab.recs:
            if r.get("level_change"):                                   # the mock's truth: it really arrived there
                self.assertTrue(r["verified"], r); self.assertEqual(r["game_platform"], r["level_change"][1], r)
        self.assertEqual(snap.gate["ok"], True, snap.gate)
        self.assertEqual(lab.rb8.profiles, [lab.mid])                   # the map's R-B8 profile, once, at the start
        self.assertNotIn("end", lab.downs())                            # the saved MP key: never pressed
        res = SC.check(lab.run.log_dir)
        self.assertTrue(res["pictures_joined"], res["ticks"])
        self.assertEqual(res["violations"], [])
        self.assertEqual(res["coverage"]["level_changes_unverified"], 0)
        self.assertEqual(res["end"], snap.stopped_reason)
        s = summary(lab.run)
        self.assertEqual((s["end"], s["gate"], s["native_state"], s["rb8_log"]["thread_alive_after_stop"]),
                         (snap.stopped_reason, None, "active", False))
        self.assertEqual(s["app"]["verified"], snap.verified); self.assertEqual(s["app"]["unverified"], 0)
        if potions:
            self.assertIn("t", hit, "the scenario's hit never happened")
            crossing = next(r["t"] for r in lab.recs if r["t"] >= hit["t"] and r.get("hp") is not None and r["hp"] < 50)
            drinks = [t for t, kind, _, _ in lab.g.drinks if kind == "hp" and t >= crossing]
            self.assertTrue(drinks and drinks[0] - crossing <= 1.0, (crossing, lab.g.drinks))
            self.assertEqual(lab.g.drinks[0][3], True)                  # on a platform (K3 also checks it)
            self.assertGreaterEqual(snap.hp_potions, 1); self.assertEqual(s["app"]["hp_potions"], snap.hp_potions)
        return res

    def variants(self, mid, seed):
        for combat, potions in ((False, False), (True, False), (True, True)):
            with self.subTest(map=mid, combat=combat, potions=potions):
                hook, hit = self.hit_once(20.0) if potions else (None, None)
                lab = self.lab(mid, seed, combat, potions, hook=hook)
                snap = lab.go()
                res = self.check(lab, snap, potions, hit)
                if combat:
                    self.assertGreater(res["bursts"], 0, res)
                    self.assertEqual(lab.rb8.started[0]["record_text_only"], True)
                else:
                    self.assertEqual(res["bursts"], 0); self.assertNotIn("z", lab.downs())

    def test_the_forest_south_of_ellinia(self):
        self.variants(FSOE, 1)

    def test_henesys_hunting_ground_one(self):
        self.variants(HHG1, 1)


# ------------------------------------------------------------------------------------------------------------- B6
class TestStops(unittest.TestCase):
    """B6 at run level: every stop of the input run releases every key (each key-down matched by a key-up, nothing
    held), sends no key-down after the stop, and ends the R-B8 thread the run started."""

    def lab(self, seconds=60.0, **kw):
        req = kw.pop("request", None) or replace(AC.RunRequest(), seconds=seconds)
        return Lab(self, FSOE, 1, request=req, root=tmpdir(self), **kw)

    def after(self, t, fn):
        def hook(lab):
            if lab.g.t >= t:
                fn(lab)
        return hook

    def test_time_limit(self):
        lab = self.lab()
        lab.go(); lab.assert_clean_stop("session time limit 60 s")
        self.assertGreater(len(lab.downs()), 0)

    def test_character_lost(self):
        hidden = lambda lab, o: replace(o, player=None, player_status=Status.NOT_FOUND) if lab.g.t >= 15.0 else o  # noqa
        lab = self.lab(obs_filter=hidden)
        lab.go(); lab.assert_clean_stop("character lost")

    def test_hp_below_the_stop(self):
        lab = self.lab(hook=self.after(15.0, lambda lab: lab.g._set("hp", 20.0)))
        lab.go(); lab.assert_clean_stop("HP 20% below 30%")

    def test_no_movement_while_walking(self):
        lab = self.lab(request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        real = lab.g.apply

        def frozen(act):                                                # SIMULATOR SCENARIO: the character is stuck
            real(None if lab.g.t >= 15.0 else act)
        lab.g.apply = frozen
        lab.go(); lab.assert_clean_stop("no movement for 3 s while walking")

    def test_no_climb_cap(self):
        """owner decision 2026-12-10 (option A): the app run has NO session-wide climb test cap. SIMULATOR SCENARIO: the
        executor's climb counter is set far beyond any cap early in the run; the run keeps climbing and ends by its own
        time limit with every key released (never 'climb attempt limit')."""
        start = 10 ** 6

        def hook(lab):
            ses = lab.run.session
            if ses is not None and lab.g.t >= 1.0 and not getattr(lab, "_set", False):
                ses.attempts = start; lab._set = True
        lab = self.lab(hook=hook)
        snap = lab.go()
        lab.assert_clean_stop("session time limit 60 s")
        self.assertEqual(snap.stopped_reason, "session time limit 60 s")
        self.assertIsNone(lab.run.session.lim.max_climb_attempts)
        self.assertGreater(lab.run.session.attempts, start)            # climbs were counted after it: not vacuous

    def test_native_fault_during_the_run(self):
        def fault(lab):
            lab.rb8.fatal = "NativeFault: access violation in the pre-pass"
        lab = self.lab(hook=self.after(10.0, fault))
        snap = lab.go(); lab.assert_clean_stop(AR.NATIVE_FAULT_STOP)
        self.assertEqual(lab.notes, [AR.NATIVE_FAULT_STOP])            # the run's own stop: the panel's notice
        s = summary(lab.run)
        self.assertEqual((s["end"], s["native_fault"]), (AR.NATIVE_FAULT_STOP, lab.rb8.fatal))
        self.assertTrue(s["native_state"].startswith("FAULT: "), s["native_state"])
        self.assertTrue(snap.native.startswith("FAULT: ") or snap.native == "active", snap.native)

    def test_r_b8_that_cannot_start(self):
        """combat: no monster source, no run (RuntimeError, no key, nothing held); movement only: the run goes on."""
        for rb8 in (FakeRb8(start_error=OSError("no catalog")), FakeRb8(profile_error=AttributeError("no catalog"))):
            lab = self.lab(rb8=rb8)
            with mock.patch("msbot.smart_patrol.assembly.register", lab.register), \
                    self.assertRaises(RuntimeError) as cm:
                lab.run.start(AR.INPUT_MODE, engine=lab.eng, resolved=lab.res, rb8=lab.rb8)
            self.assertIn("R-B8 could not start", str(cm.exception)); self.assertIn("no key sent", str(cm.exception))
            self.assertEqual(lab.kb.events, []); self.assertEqual(lab.eng.held, set())
            self.assertFalse(lab.run.snapshot().running); self.assertIsNone(lab.run._thread)
            self.assertEqual(summary(lab.run)["rb8_log"]["started"], False)
            self.assertEqual((rb8.started, rb8.stops), ([], 0))
        lab2 = self.lab(rb8=FakeRb8(start_error=OSError("no catalog")),
                        request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        lab2.go(); lab2.assert_clean_stop("session time limit 60 s")
        s = summary(lab2.run)
        self.assertEqual(s["rb8_log"]["started"], False); self.assertIn("no catalog", s["rb8_log"]["error"])

    def test_start_gate_refused(self):
        lab = self.lab(score=0.5)                                       # the geometry does not register
        snap = lab.go(); lab.assert_clean_stop("start gate: the geometry of map 100040000 does not match")
        self.assertEqual(lab.kb.events, [])                             # no key at all
        self.assertTrue(snap.stopped_reason.endswith("- no key sent"))
        self.assertEqual((snap.gate["ok"], snap.gate["confirmed"]), (False, 0))
        s = summary(lab.run)
        self.assertTrue(s["gate"].startswith("start gate refused: "), s["gate"]); self.assertFalse(s["gate_check"]["ok"])
        self.assertEqual(lab.notes, [snap.stopped_reason])

    def test_an_exception_on_the_run_thread(self):
        def boom(lab):
            lab.run.session.tick = mock.Mock(side_effect=RuntimeError("boom"))
        lab = self.lab(hook=self.after(10.0, boom))
        lab.go(); lab.assert_clean_stop("error: RuntimeError: boom")

    def test_the_panels_safety_heartbeat(self):
        ages = {"v": 0.1}
        lab = self.lab(safety_age=lambda: ages["v"], hook=self.after(10.0, lambda lab: ages.update(v=2.0)))
        lab.go(); lab.assert_clean_stop("SAFETY CHECKS DELAYED")

    def test_the_users_stop(self):
        lab = self.lab(hook=self.after(10.0, lambda lab: threading.Thread(target=lab.run.stop,
                                                                          args=("stopped by user",)).start()))
        snap = lab.go()
        lab.assert_clean_stop("stopped by user"); self.assertEqual(lab.notes, [])   # not the run's own stop: no notice
        self.assertEqual(summary(lab.run)["end"], snap.stopped_reason)


# ------------------------------------------------------------------------------------------------------------ B20
class TestNativePath(unittest.TestCase):
    """B20: the native pre-pass in the status and the summary - active; a fallback is DEGRADED, never silent; a fault
    stops the run (TestStops); not requested: off with the user's reason."""

    def short(self, rb8=None, request=None):
        req = request or replace(AC.RunRequest(), seconds=60.0)
        lab = Lab(self, FSOE, 1, request=req, root=tmpdir(self), rb8=rb8,
                  hook=lambda lab: lab.g.t >= 3.0 and threading.Thread(target=lab.run.stop, args=("test end",)).start())
        return lab, lab.go()

    def test_active(self):
        lab, snap = self.short()
        self.assertEqual(snap.native, "active"); self.assertEqual(summary(lab.run)["native_state"], "active")
        self.assertEqual(summary(lab.run)["rb8_log"]["native"]["state"], "active")

    def test_a_fallback_is_degraded(self):
        lab, snap = self.short(FakeRb8(state="disabled", reason="self-test failed: mismatch"))
        want = "DEGRADED: disabled: self-test failed: mismatch"
        self.assertEqual(snap.native, want); self.assertEqual(summary(lab.run)["native_state"], want)

    def test_a_fallback_during_the_run_shows_within_a_second(self):
        def fall(lab):
            if lab.g.t >= 5.0:
                lab.rb8.state, lab.rb8.reason = "disabled", "recoverable native failure"
        lab = Lab(self, FSOE, 1, request=replace(AC.RunRequest(), seconds=60.0), root=tmpdir(self), hook=fall)
        seen = []
        real = lab.decide

        def watch(obs, image=None, offset=AR._REGISTER):
            rec = real(obs, image, offset)
            seen.append((lab.g.t, lab.run.snapshot().native))
            if lab.g.t >= 8.0:
                threading.Thread(target=lab.run.stop, args=("test end",)).start()
            return rec
        lab.run.decide = watch
        lab.go()
        first = next(t for t, n in seen if n.startswith("DEGRADED"))
        self.assertLessEqual(first - 5.0, AR.NATIVE_CHECK_S + 0.25, seen[-5:])
        self.assertTrue(all(n == "active" for t, n in seen if t < 5.0))

    def test_not_requested(self):
        lab, snap = self.short(request=replace(AC.RunRequest(), native=False, seconds=60.0))
        self.assertEqual(snap.native, "off (your setting)")


# ------------------------------------------------------------------------------------------------------------ B22
class TestEvidence(unittest.TestCase):
    """B22: text-only, bounded evidence in session_<ts>/ (the lab tool's summary field names), evidence_room, and the
    release scan (the real R-B8 Diagnostics through the run: text only, no image call)."""

    TOOL_FIELDS = ("live", "gate", "gate_check", "map", "map_data", "mode", "jump_grab", "stand_jump_grab",
                   "located_walk", "seconds", "end", "counts", "events", "cpu_cores", "ram_mb", "estop_release_ms",
                   "keys_down", "release_guard", "native_fault", "native_state", "features", "blocker", "profile",
                   "rb8_log")

    def test_the_session_folder_and_its_summary(self):
        root = tmpdir(self)
        lab = Lab(self, FSOE, 1, request=replace(AC.RunRequest(), seconds=60.0), root=root)
        snap = lab.go()
        d = lab.run.log_dir
        self.assertEqual(d.parent, root); self.assertTrue(d.name.startswith("session_"), d.name)
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["rb8_log.jsonl", "session.jsonl", "summary.json"])
        s = summary(lab.run)
        for k in self.TOOL_FIELDS:
            self.assertIn(k, s)
        self.assertEqual((s["live"], s["map"], s["mode"], s["end"]), (True, FSOE, "product", snap.stopped_reason))
        self.assertEqual(s["features"]["combat"], True); self.assertEqual(s["features"]["mp_potions"], False)
        self.assertEqual(s["app"]["evidence"]["text_only"], True)
        self.assertEqual(s["app"]["evidence"]["caps"], dict(session_log=AR.SESSION_LOG_CAP, rb8_log=AR.RB8_LOG_CAP,
                                                            rb8_metrics=AR.RB8_METRICS_CAP))
        self.assertEqual(s["app"]["evidence"]["truncated"], {"session.jsonl": None, "rb8_log.jsonl": None,
                                                             "rb8 metrics": None})
        self.assertEqual(s["rb8_log"]["ticks"], s["app"]["ticks"])
        self.assertIn("stages", s["profile"])
        rows = [json.loads(x) for x in (d / "session.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[-1]["end"], snap.stopped_reason)
        self.assertEqual(lab.rb8.started[0]["record_dir"], d / "rb8")
        self.assertEqual(lab.rb8.started[0]["record_limits"], {"series": AR.RB8_SERIES, "bytes": AR.RB8_METRICS_CAP})
        self.assertEqual(snap.features, lab.res.as_features())
        for f in d.rglob("*"):
            self.assertNotIn(f.suffix.lower(), IMAGE_SUFFIXES, f)

    def test_the_caps_stop_both_logs_together_and_the_end_row_is_written(self):
        root = tmpdir(self)
        with mock.patch.object(AR, "SESSION_LOG_CAP", 400_000), mock.patch.object(AR, "ROW_MARGIN", 8_192), \
                mock.patch.object(AR, "SESSION_LOG_PER_MIN", 0):        # 0.1.6: the minimum cap alone decides here
            lab = Lab(self, FSOE, 1, request=replace(AC.RunRequest(), seconds=60.0), root=root)
            snap = lab.go()
        d = lab.run.log_dir
        srows = [json.loads(x) for x in (d / "session.jsonl").read_text(encoding="utf-8").splitlines()]
        rrows = [json.loads(x) for x in (d / "rb8_log.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(srows[-1]["end"], snap.stopped_reason)         # the end row is always written
        self.assertEqual([r for r in srows if "truncated" in r][0]["file"], "session.jsonl")
        self.assertEqual([r for r in rrows if "truncated" in r][0]["file"], "rb8_log.jsonl")
        self.assertEqual(len([r for r in srows if "t" in r]), len([r for r in rrows if "t" in r]))   # same ticks
        self.assertLessEqual((d / "session.jsonl").stat().st_size, 400_000 + 2_000)  # + the truncation and end rows
        s = summary(lab.run)
        self.assertTrue(s["app"]["evidence"]["truncated"]["session.jsonl"].startswith("byte cap reached"))
        self.assertTrue(SC.check(d)["pictures_joined"])
        self.assertGreater(s["app"]["ticks"], len([r for r in srows if "t" in r]))   # the run went on, unrecorded

    def test_evidence_room(self):
        root = tmpdir(self)
        ok, why = AR.evidence_room(root / "not yet made")
        self.assertEqual((ok, why), (True, ""))
        (root / "old").mkdir(); (root / "old" / "session.jsonl").write_bytes(b"x" * 1000)
        with mock.patch.object(AR, "RUNS_TOTAL_CAP", AR.SESSION_MAX_BYTES + 500):
            ok, why = AR.evidence_room(root)
        self.assertFalse(ok); self.assertIn("never deletes evidence", why)
        self.assertTrue((root / "old" / "session.jsonl").exists())     # nothing deleted
        with mock.patch.object(AR.shutil, "disk_usage", return_value=types.SimpleNamespace(free=10)):
            ok, why = AR.evidence_room(root)
        self.assertFalse(ok); self.assertIn("free disk space", why)
        with mock.patch.object(AR.shutil, "disk_usage", side_effect=OSError("device not ready")):
            ok, why = AR.evidence_room(root)
        self.assertFalse(ok); self.assertIn("could not be checked", why)   # fail closed

    def test_release_writes_text_only_with_the_real_r_b8(self):
        import cv2
        for env in ({"MSBOT_RELEASE": "1"}, {"MSBOT_RELEASE": "0", "frozen": True}):
            with self.subTest(env=env):
                root = tmpdir(self)
                cat = tmpdir(self)
                diag = NoCatalogDiagnostics(cat / "no_catalog", cat / "cache")
                calls = []
                with ExitStack() as st:
                    st.enter_context(mock.patch.dict(os.environ, {"MSBOT_RELEASE": env["MSBOT_RELEASE"],
                                                                  "MSBOT_DIAGNOSTIC_RECORDING": "1",
                                                                  "MSBOT_RB8_EVIDENCE": "1"}))
                    if env.get("frozen"):
                        st.enter_context(mock.patch.object(sys, "frozen", True, create=True))
                    for name in ("imwrite", "imencode", "VideoWriter"):
                        real = getattr(cv2, name)
                        st.enter_context(mock.patch.object(cv2, name, (lambda real, name: lambda *a, **k: (
                            calls.append(name), real(*a, **k))[1])(real, name)))
                    from msbot import release
                    self.assertFalse(release.may_write_screen_images())
                    self.assertEqual(list(root.iterdir()), [])          # before
                    lab = Lab(self, FSOE, 1, rb8=diag, root=root, detailed=True,    # 0.1.6 D-2: detailed (switched on)
                              request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0),
                              hook=lambda lab: lab.g.t >= 6.0 and threading.Thread(
                                  target=lab.run.stop, args=("test end",)).start())
                    lab.go()
                files = sorted(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file())
                self.assertEqual(calls, [])                             # after: no image call ...
                self.assertTrue(files, files)
                for f in files:                                         # ... and only text files
                    self.assertTrue(f.endswith((".jsonl", ".json")), files)
                self.assertTrue(any(f.endswith("rb8_log.jsonl") for f in files), files)
                self.assertTrue(any("/rb8/" in f and f.endswith("metrics.jsonl") for f in files), files)
                self.assertEqual([p for p in root.rglob("evidence")], [])
                self.assertIsNone(diag._thread)

    def test_v016_a_standard_run_writes_only_its_summary_and_events_log(self):
        """0.1.6 D-3: a STANDARD input run (the customer default) writes only its marked run_<ts>/ folder - the marker,
        summary.json and events.log: the run's start, a guard pause with its length, every level change, warnings
        (never the periodic recognition lines), potion lines and its stop. No session.jsonl, rb8_log.jsonl or R-B8
        metrics; the summary keeps the R-B8 statistics (from RAM) and names the mode, the cap and the retention, which
        ran first: 30 marked standard folders before -> the oldest deleted, nothing else touched."""
        root = tmpdir(self)
        for i in range(30):                                             # the app's older standard runs
            old = root / f"run_20260101-0000{i:02d}"; old.mkdir()
            (old / AR.STANDARD_MARK).write_text(AR.STANDARD_MARK_TEXT, encoding="utf-8")
            (old / "summary.json").write_text("{}", encoding="utf-8")
        (root / "session_20250101-000000").mkdir()                     # a detailed run: never deleted
        (root / "run_20250101-000000").mkdir()                         # no marker: never deleted
        msbot_log = logging.getLogger("msbot")
        self.addCleanup(msbot_log.setLevel, msbot_log.level); msbot_log.setLevel(logging.INFO)
        said = {}

        def hook(lab):
            if lab.g.t >= 5.0 and not said:
                said["t"] = lab.g.t
                logging.getLogger("msbot.smart_patrol").warning("v016 test warning")
                logging.getLogger("msbot.engine").warning("MONSTERS_RECOGNITION NOT_FOUND ")   # periodic: not written
                logging.getLogger("msbot.engine").info("HP_RECOGNITION OK 80 ")                # periodic: not written
                logging.getLogger("msbot.engine").warning("HP_RECOGNITION NOT_FOUND ")    # n-5: a lost reading: kept
                logging.getLogger("msbot.farm").info("HP potion worked (v016 test)")
                logging.getLogger("msbot.farm").info("attack burst (v016 test)")        # routine INFO: not written
        background = lambda lab, o: replace(o, foreground=False) if 20.0 <= lab.g.t < 21.0 else o  # noqa: E731
        lab = Lab(self, FSOE, 1, root=root, detailed=False, hook=hook, obs_filter=background,
                  request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        snap = lab.go()
        lab.assert_clean_stop("session time limit")
        d = lab.run.log_dir
        self.assertEqual(d.parent, root); self.assertTrue(d.name.startswith("run_2"), d.name)
        self.assertEqual(sorted(p.name for p in d.iterdir()), sorted([AR.STANDARD_MARK, AR.EVENTS_LOG, "summary.json"]))
        self.assertEqual(AR.standard_run_size(d), sum(p.stat().st_size for p in d.iterdir()))
        self.assertFalse((root / "run_20260101-000000").exists())      # retention: the oldest marked one only
        self.assertTrue((root / "run_20260101-000001").exists())
        self.assertTrue((root / "session_20250101-000000").is_dir()); self.assertTrue((root / "run_20250101-000000").is_dir())
        self.assertEqual(len([p for p in root.iterdir() if AR.standard_run_size(p) is not None]), 30)
        self.assertIsNone(lab.rb8.started[0]["record_dir"])
        self.assertEqual([p for p in root.rglob("*.jsonl")], [])
        ev = (d / AR.EVENTS_LOG).read_text(encoding="utf-8")
        self.assertIn("run: retention: 1 old standard run folder(s) deleted", ev)
        self.assertIn("run: started WITH GAME INPUT", ev); self.assertIn("run logs standard", ev)
        self.assertIn("v016 test warning", ev); self.assertIn("HP potion worked (v016 test)", ev)
        self.assertIn("WARNING msbot.engine: HP_RECOGNITION NOT_FOUND", ev)
        self.assertNotIn("MONSTERS_RECOGNITION", ev); self.assertNotIn("HP_RECOGNITION OK", ev)
        self.assertNotIn("attack burst", ev)
        self.assertRegex(ev, r"guard pause \d+\.\d s: game window not in front: paused, keys released")
        self.assertGreaterEqual(snap.verified, 1)
        self.assertEqual(ev.count("run: level change "), snap.verified + snap.unverified)
        last = ev.strip().splitlines()[-1]
        self.assertIn(" STOP ", last); self.assertTrue(last.endswith(f"run: stopped: {snap.stopped_reason}"), last)
        s = summary(lab.run)
        e = s["app"]["evidence"]
        self.assertEqual((e["text_only"], e["diagnostics"], e["caps"], e["truncated"]),
                         (True, "standard", {"events_log": AR.EVENTS_LOG_CAP}, {AR.EVENTS_LOG: None}))
        self.assertEqual(e["retention"], {"keep": 30, "total_bytes": 64 * 2**20,
                                          "deleted_at_start": ["run_20260101-000000"]})
        self.assertEqual(s["rb8_log"]["ticks"], s["app"]["ticks"])
        self.assertFalse(any(isinstance(h, AR._EventsLog) for h in logging.getLogger("msbot").handlers))

    def test_v016_a_detailed_run_scales_its_caps_with_the_length(self):
        """0.1.6 D-2: a detailed run of N minutes gets caps = the per-minute rates x N, never below today's caps; the
        R-B8 recorder gets its scaled byte cap and the summary names the caps the run used."""
        lab = Lab(self, FSOE, 1, root=tmpdir(self), detailed=True,
                  request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        with mock.patch.object(AR, "RB8_METRICS_PER_MIN", 64 * 2**20):  # one minute already above the minimum
            lab.go()
        self.assertEqual(lab.rb8.started[0]["record_limits"], {"series": AR.RB8_SERIES, "bytes": 64 * 2**20})
        s = summary(lab.run)
        self.assertEqual(s["app"]["evidence"]["diagnostics"], "detailed")
        self.assertEqual(s["app"]["evidence"]["caps"], dict(session_log=AR.SESSION_LOG_CAP, rb8_log=AR.RB8_LOG_CAP,
                                                            rb8_metrics=64 * 2**20))
        self.assertTrue(lab.run.log_dir.name.startswith("session_"))
        self.assertFalse((lab.run.log_dir / AR.EVENTS_LOG).exists())

    @staticmethod
    def stop_at(t):
        """a Lab hook that stops the run (from another thread, as the panel does) once the game time reaches t."""
        once = []

        def hook(lab):
            if lab.g.t >= t and not once:
                once.append(1); threading.Thread(target=lab.run.stop, args=("test end",)).start()
        return hook

    def test_v016_detailed_and_no_key_runs_never_delete_standard_folders(self):
        """review m-3: only a STANDARD input run prunes. With 35 marked standard folders present, a DETAILED input run
        and the no-key run delete nothing."""
        root = tmpdir(self)
        names = [f"run_20260101-0000{i:02d}" for i in range(35)]
        for n in names:
            d = root / n; d.mkdir()
            (d / AR.STANDARD_MARK).write_text(AR.STANDARD_MARK_TEXT, encoding="utf-8")
            (d / "summary.json").write_text("{}", encoding="utf-8")

        def marked():
            return sorted(p.name for p in root.iterdir() if AR.standard_run_size(p) is not None)
        self.assertEqual(marked(), names)
        lab = Lab(self, FSOE, 1, root=root, detailed=True, hook=self.stop_at(3.0),
                  request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        lab.go()
        lab.assert_clean_stop("test end")
        self.assertTrue(lab.run.log_dir.name.startswith("session_")); self.assertTrue((lab.run.log_dir / "summary.json").is_file())
        self.assertEqual(marked(), names)                               # the detailed input run: nothing deleted
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), FSOE, FastEStop(), log_root=root, detailed=False)
        self.addCleanup(run.stop, "test cleanup")
        run.start(AR.NO_KEY_MODE)
        run.stop("test end")
        self.assertTrue(list(root.glob("app_session_*")))               # the no-key run wrote its own evidence
        self.assertEqual(marked(), names)                               # ... and deleted nothing
        self.assertFalse(any(isinstance(h, AR._EventsLog) for h in logging.getLogger("msbot").handlers))

    def test_v016_the_stop_line_survives_a_full_events_log(self):
        """review m-1 / m-3: a standard run whose events.log fills up (warnings) still ends it with its own stop line,
        from the reserve; the file stays within its cap and the summary names the truncation."""
        root = tmpdir(self)
        cap = AR.EVENTS_STOP_RESERVE + 400
        msbot_log = logging.getLogger("msbot")
        self.addCleanup(msbot_log.setLevel, msbot_log.level); msbot_log.setLevel(logging.INFO)
        stop = self.stop_at(4.0)

        def hook(lab):
            if 2.0 <= lab.g.t < 2.2:
                for i in range(20):
                    logging.getLogger("msbot.smart_patrol").warning("v016 filler warning %d %s", i, "z" * 40)
            stop(lab)
        lab = Lab(self, FSOE, 1, root=root, detailed=False, hook=hook,
                  request=replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0))
        with mock.patch.object(AR, "EVENTS_LOG_CAP", cap):
            snap = lab.go()
        lab.assert_clean_stop("test end")
        p = lab.run.log_dir / AR.EVENTS_LOG
        self.assertLessEqual(p.stat().st_size, cap)
        ev = p.read_text(encoding="utf-8")
        self.assertNotIn("v016 filler warning 19", ev)                  # full: the later lines were dropped
        self.assertEqual(ev.count('"truncated"'), 1)
        last = ev.strip().splitlines()[-1]
        self.assertIn(" STOP ", last); self.assertTrue(last.endswith(f"run: stopped: {snap.stopped_reason}"), last)
        self.assertTrue(summary(lab.run)["app"]["evidence"]["truncated"][AR.EVENTS_LOG].startswith("byte cap"))

    def test_v016_the_events_log_is_detached_whatever_the_end_raises(self):
        """review m-2: the call that ends a standard run detaches events.log even when its locked section raises; and a
        new standard run first detaches (and closes) any events.log handler an earlier run left attached."""
        msbot_log = logging.getLogger("msbot")
        mine = lambda: [h for h in msbot_log.handlers if isinstance(h, AR._EventsLog)]   # noqa: E731
        self.addCleanup(lambda: [msbot_log.removeHandler(h) for h in mine()])
        request = replace(AC.RunRequest(), combat=False, hp_potions=False, seconds=60.0)
        lab = Lab(self, FSOE, 1, root=tmpdir(self), detailed=False, request=request)
        run = lab.run
        self.addCleanup(run.stop, "test cleanup")
        run.prepare(AR.INPUT_MODE, engine=lab.eng, resolved=lab.res, rb8=lab.rb8)
        run._open_events()
        self.assertEqual(mine(), [run._events])
        with mock.patch.object(run.engine, "stop_watchdog", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                run._end("test end")
        self.assertEqual(mine(), []); self.assertTrue(run._done.is_set())
        stale = AR._EventsLog(tmpdir(self) / AR.EVENTS_LOG)                # an earlier run's handler left attached
        msbot_log.addHandler(stale)
        lab2 = Lab(self, FSOE, 1, root=tmpdir(self), detailed=False, request=request)
        self.addCleanup(lab2.run.stop, "test cleanup")
        lab2.run.prepare(AR.INPUT_MODE, engine=lab2.eng, resolved=lab2.res, rb8=lab2.rb8)
        with self.assertLogs("msbot.smart_patrol", "WARNING") as cm:
            lab2.run._open_events()
        self.assertIn("still attached", cm.output[0])
        self.assertEqual(mine(), [lab2.run._events]); self.assertTrue(stale.out.closed)
        lab2.run.stop("test end")
        self.assertEqual(mine(), [])


if __name__ == "__main__":
    unittest.main()
