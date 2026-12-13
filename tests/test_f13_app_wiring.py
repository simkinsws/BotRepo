"""F-13 completion, package C (app wiring; plan C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md,
section "F-13 completion"): the application's Smart Patrol run WITH GAME INPUT started from FarmPanel.start_farm in
the real MainWindow (offscreen).

OFFLINE ONLY: a fake window API, the keyboard (Win32Keyboard) patched with a recording mock, a fake key-release guard
(never a real one), a fake R-B8, fake or injected lab verification (every Windows value, the account and the TCP rows
injected; the real TCP table is never read). Nothing can reach the OS.

Covered here (the spec's criteria at the panel level):
- B3   the start chain's call order, and each refusal shows its reason and builds nothing after it;
- B5   the Start confirmation names the map, the keys, every capability (on / off with why), MP potions, the length, F12;
- B6   every stop path (user Stop, the run's own stop, guard lost, window closed, verification lost, account gate, map
       guard, Lie Detector, E-stop / F12): keys matched, guard disarmed after the last key-up, verification ended, F12
       stopped, R-B8 stopped, the engine's monster search restored, the FIRST reason shown, Start possible again;
- B12  the generic map identity (FSoE, HHG I, HHG II; a geometry map without a title; a verified other map; no geometry;
       Classic);
- B13  the overlay: no farming edges in Smart Patrol, the patrol layer only at a confirmed registration, the run's own
       monster boxes (presented() never called);
- B17  the run gets the panel's safety heartbeat;
- B19  end to end through start_farm with the REAL SmartPatrolRun: summary.json's features = the validated configuration;
- B21  the lab verification at the panel: each of V0-V5 failing alone refuses and builds nothing; the agent-session
       refusal shown; release: the panel's keyboard gate passes a key-down only while the verification is active and
       fresh; losing it while running stops the run;
- the start-chain order (correction 2, user-approved 2026-12-07): S1 runs again right after lab_verification.begin in
       every configuration, before any keyboard; in release that is its only call (S1 opens there only while the
       verification is active): a release start with every check passing starts, each V0-V4 failure refuses at the
       pre-check, an S1 refusal after begin ends the verification and disarms the guard;
- B22  text-only evidence (no image file anywhere; also a release run at the panel), a full evidence folder refuses
       the Start;
- the phone push on the run's own abnormal stops only, the Farming page's Smart Patrol settings and their refusal while
  running, the React shell's account wiring, the status chips.
B10 (the closed loop) is covered at run level by tests/test_smart_patrol_app_run_input.TestClosedLoop: the panel hands
the run exactly the engine / configuration / R-B8 checked here (B3), and the run's clock is not the panel's."""
import json
import os
import threading
import time
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import client as game_client  # noqa: E402
from msbot import map_settings as MS  # noqa: E402
from msbot import maplib  # noqa: E402
from msbot import release  # noqa: E402
from msbot.capture import WindowSource  # noqa: E402
from msbot.farm import input as inp  # noqa: E402
from msbot.farm import lab_verification as LV  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.ui import farm_panel as FP  # noqa: E402
from msbot.ui.farm_panel import FarmPanel, guard_keys  # noqa: E402
from msbot.ui.shell import status_view as SV  # noqa: E402
from tests.test_farm_ui import FakeGuard, _Base  # noqa: E402
from tests.test_foundation import FakeApi  # noqa: E402
from tests.test_lab_verification import SINGLE_FAILURES, good  # noqa: E402
from tests.test_recording_consent import R, configuration  # noqa: E402
from tests.test_smart_patrol_app_run_input import FakeRb8  # noqa: E402
from tests.test_ui import pump  # noqa: E402
from tests import synthetic as S  # noqa: E402

# 0.1.6 combat test build (owner 2026-12-12): its marker, or None in a release (the 0.1.6 release since the owner's D-a,
# 2026-12-13). Only the TEST BUILD line depends on it; texts that depend on the MP potions follow AC.mp_live() (the live
# constant AND the app's authorization); inert_state() gives a test the inert values.
TEST_BUILD = getattr(AC, "TEST_BUILD", None)


@contextmanager
def inert_state():
    """The inert values of the 0.1.6 combat switches whichever build runs the test (the release before the owner's
    D-a, 2026-12-13): no TEST_BUILD, the three live constants False, INV-80's exploration approval False, the app's run
    authorization refusing every name."""
    from msbot.smart_patrol import jump_attack as JA
    from msbot.smart_patrol import skill as SKILL
    with ExitStack() as st:
        st.enter_context(mock.patch.object(AC, "TEST_BUILD", None, create=True))
        st.enter_context(mock.patch.object(AC, "APP_EXPLORE_UNSEEN_APPROVED", False))   # INV-80: off
        for mod, name in ((SKILL, "SKILL_ATTACK_LIVE_APPROVED"), (SKILL, "MP_POTION_LIVE_APPROVED"),
                          (JA, "JUMP_ATTACK_LIVE_APPROVED")):
            st.enter_context(mock.patch.object(mod, name, False))
        refuse = lambda cap: (False, f"no run authorization names {cap!r} in the app (not available yet)")  # noqa: E731
        st.enter_context(mock.patch.object(AC, "c2_authorize", refuse))
        yield

COSMIC_SIZE = (800, 600)


def cosmic_scene():
    """An 800x600 Cosmic picture and the profile that fits it (0.1.3 integration, C1 x finding 6): the synthetic scene's
    top-left 800x600 (character, minimap) with its HP / MP bars copied up into the picture, and the profile's bar
    regions there. The 1366x768 scene squeezed into 800x600 put the profile's bars out of frame, so C1's Start gate
    (readiness: the HP / MP region does not fit the game picture) correctly refused every Start."""
    full = S.scene()
    (x1, y1, x2, y2), (mx1, my1, mx2, my2) = S.HP_RECT, S.MP_RECT
    dy = 580 - y1                                            # the bars' rows inside the 600 px picture
    img = full[:COSMIC_SIZE[1], :COSMIC_SIZE[0]].copy()
    img[y1 + dy:y2 + dy, x1:mx2] = full[y1:y2, x1:mx2]
    # INV-78 (owner D-2, 2026-12-11): a fully calibrated Smart Patrol profile has a name tag (readiness: mandatory)
    from msbot.config import character_key
    from tests.test_name_tag import name_template
    p = S.profile().with_template(character_key("name"), name_template())
    vitals = replace(p.vitals, hp_rect=(x1, y1 + dy, x2, y2 + dy), mp_rect=(mx1, my1 + dy, mx2, my2 + dy))
    return img, replace(p, vitals=vitals)


FSOE, HHG1, HHG2, MG ="100040000", "104040000", "104040001", "104030001"   # MG: geometry, no recognition title
TITLED = frozenset({FSOE, HHG1, HHG2})                     # the maps with a recognition title in these tests
KB = "msbot.ui.farm_panel.Win32Keyboard"
HWND = 101                                                   # FakeApi's window
IMAGES = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".mp4", ".avi", ".npy")
CONSTS = [c for _, c, _ in AC.CAPABILITIES]


class Guard(FakeGuard):
    """FakeGuard that records into the shared call list (never a process, never a key)."""

    def __init__(self, keys, log, calls, ok=True):
        super().__init__(keys, log, ok); self.calls = calls

    def start(self, timeout=8.0):
        self.calls.append("guard.start"); return super().start(timeout)

    def disarm(self, timeout=5.0):
        self.calls.append("guard.disarm"); return super().disarm(timeout)


class FakeLab:
    """The lab verification's interface used by the panel (verify / begin / end), recording; nothing is checked."""

    def __init__(self, calls, verify=None, begin=None):
        self.calls, self.verify_why, self.begin_why, self.on_lost, self.is_active = calls, verify, begin, None, False

    def verify(self, hwnd, running=False):
        self.calls.append("lab.verify"); return self.verify_why

    def begin(self, hwnd, on_lost=None):
        self.calls.append("lab.begin")
        if self.begin_why:
            return self.begin_why
        self.on_lost, self.is_active = on_lost, True
        return None

    def end(self):
        self.calls.append("lab.end"); self.is_active = False


class InjectedLab:
    """The REAL msbot.farm.lab_verification with every Windows value, the account and the TCP rows injected."""

    def __init__(self, calls=None, **inj):
        self.calls, self.inj = calls if calls is not None else [], inj

    def verify(self, hwnd, running=False):
        self.calls.append("lab.verify"); return LV.verify(hwnd, running, **self.inj)

    def begin(self, hwnd, on_lost=None):
        self.calls.append("lab.begin"); return LV.begin(hwnd, on_lost=on_lost, recheck_s=0.05, **self.inj)

    def end(self):
        self.calls.append("lab.end"); LV.end()


class Rb8(FakeRb8):
    """FakeRb8 (tests/test_smart_patrol_app_run_input) plus load(), recording into the call list."""

    def __init__(self, calls, native, load_ok=True):
        super().__init__(); self.calls, self.native_req, self.load_ok = calls, native, load_ok
        self.error = None if load_ok else "catalog unavailable: test"

    def load(self):
        self.calls.append("rb8.load"); return object() if self.load_ok else None

    def map_profile(self, mid):
        self.calls.append(f"rb8.map_profile {mid}"); super().map_profile(mid)

    def stop(self):
        self.calls.append("rb8.stop"); super().stop()


class FakeRun(AR.SmartPatrolRun):
    """A SmartPatrolRun whose start() holds ONE key through the panel's engine and whose stop() releases every key
    (the real run's teardown is tested at run level). The run's OWN stops call notify, as the real run does."""

    def __init__(self, test, *a, **kw):
        super().__init__(*a, **kw); self.test, self.kw, self.held_result = test, kw, None
        test.runs.append(self)

    def start(self, mode, engine=None, resolved=None, rb8=None):
        t = self.test
        t.calls.append("run.start"); t.search_at_start = t.w.engine.monster_search
        if t.run_start_error is not None:
            raise t.run_start_error
        self.mode, self.engine, self.resolved, self.rb8 = mode, engine, resolved, rb8
        with self._status_lock:
            self.status = AR.SmartPatrolStatus(mode=mode, running=True, state="FARM", map_id=self.map_id,
                                               features=resolved.as_features())
        self.held_result = engine.hold("right", 60.0)          # one real key-down through the panel's keyboard

    def stop(self, reason="stopped by user"):
        self.test.calls.append("run.stop")
        with self._status_lock:
            if not self.status.running:
                return
            self.status.running = False; self.status.stopped_reason = reason
        if self.engine is not None:
            self.engine.release_all()

    def own_stop(self, why):
        self.stop(why); self.notify(why)

    def snapshot(self):
        es = self.estop
        if es.latched and self.status.running:                 # the session latches on the E-stop by itself
            self.own_stop(f"emergency stop: {es.reason}")
        return super().snapshot()


class _Panel(_Base):
    """A started capture on a fake game window; Smart Patrol chosen, "I'm watching" on, map FSoE with complete map
    settings; fakes for every input-side object (see the module docstring)."""

    def setUp(self):
        super().setUp()
        env = configuration(); env.start(); self.addCleanup(env.stop)              # development: no release
        LV.end(); LV.set_account(None); self.addCleanup(LV.end); self.addCleanup(LV.set_account, None)
        p = mock.patch.object(FP, "_native_fault", None); p.start(); self.addCleanup(p.stop)   # M-1: per test only
        # The process-wide client identity (msbot.client: the last measured game window, the manual choice) is per test
        # only: these windows are 800x600 (Cosmic), and a later module's non-lab window must not inherit it
        # (test_map_dynamic test_without_the_lab_layer_nothing_changes failed after this module, bc7ec4f included).
        for name in ("_size", "_manual"):
            p = mock.patch.object(game_client, name, getattr(game_client, name)); p.start(); self.addCleanup(p.stop)
        self.calls, self.runs, self.run_start_error, self.search_at_start = [], [], None, None
        self.rb8s = []

    def make(self, mid=FSOE, lab=None, size=(800, 600)):
        """The window on a fake game window of `size`. The default is a realistic Smart Patrol state (0.1.3 finding 6:
        Smart Patrol runs only on the Cosmic client): an 800x600 window, which msbot.client identifies as Cosmic, and,
        for a map with a recognition title, that title VERIFIED - the game shows the window's map (w.live_map injected,
        as the live title check reports it; a test that needs another title state sets its own). A test that needs
        Classic passes size=(1366, 768) explicitly (then nothing is injected: the title check does not run there)."""
        if tuple(size) == COSMIC_SIZE:                               # a real 800x600 picture, its profile saved first
            img, prof = cosmic_scene()
            self.store.save_profile(prof)
            self.api = FakeApi(image=img, size=size)
        else:
            self.api = FakeApi(size=size)
        w = self.w = self.window(lambda: WindowSource("MapleStory", api=self.api))
        f = w.farm
        f.input_authorized = lambda hwnd: True                       # the per-check S1 (the real one: lab only)
        f.input_blocked = lambda hwnd: (self.calls.append("S1"), None)[1]
        f.alarm = mock.Mock(); f.push = mock.Mock()
        f.lab = lab if lab is not None else FakeLab(self.calls)
        f.release_guard = lambda keys, log: (self.guards.append(Guard(keys, log, self.calls)), self.guards[-1])[1]
        f.rb8_factory = lambda native: (self.calls.append(f"rb8 native={native}"),
                                        self.rb8s.append(Rb8(self.calls, native)), self.rb8s[-1])[2]
        f.sp_run_factory = lambda *a, **kw: (self.calls.append("run.new"), FakeRun(self, *a, **kw))[1]
        self.texts = []
        f.confirm = lambda title, text: (self.calls.append("confirm"), self.texts.append(text), True)[2]
        w.start(); self.assertTrue(pump(lambda: w.worker.latest() is not None, 10))
        f.mode.setCurrentIndex(f.mode.findData("smart_patrol")); f.watching.setChecked(True)
        w.map_id = mid
        if mid in TITLED and tuple(size) == (800, 600):              # Cosmic: the game shows the window's map
            w.live_map = lambda: ("VERIFIED", w.map_id, TITLED) if w.map_id in TITLED else ("NONE", None, TITLED)
        self.save_map(mid)
        self.kbm = mock.MagicMock()
        self.kbm.down.side_effect = lambda k: self.calls.append(f"down {k}")
        self.kbm.up.side_effect = lambda k: self.calls.append(f"up {k}")
        p = mock.patch(KB, side_effect=lambda **kw: (self.calls.append("keyboard"), self.kbm)[1])
        self.kb = p.start(); self.addCleanup(p.stop)
        es = f.estop
        start0, stop0 = es.start_hotkey, es.stop_hotkey
        es.start_hotkey = lambda vk: (self.calls.append("F12.start"), start0(vk))[1]
        es.stop_hotkey = lambda: (self.calls.append("F12.stop") if self.f12_on() else None, stop0())[1]
        self.addCleanup(lambda: (es.stop_hotkey(), es.reset()))
        return w

    def f12_on(self):
        """The F12 poller runs (EmergencyStop.stop_hotkey ends it; the thread object stays)."""
        es = self.w.farm.estop
        return es._poller is not None and not es._stop_poll.is_set()

    def save_map(self, mid, **over):
        """Complete map settings (the validated configuration's keys): attack = the React key, HP potion delete at 50 %.
        Written as a configured user's (W1 fix round item 10, M-1: a file without keys_confirmed stays valid)."""
        from tests.test_map_settings import saved_before_m1
        cfg = replace(FarmConfig(), key_attack=self.w.settings_model.attack_key, hp_potion_key="delete",
                      hp_potion_pct=50.0)
        saved_before_m1(self.store, mid, replace(cfg, **over))

    def downs(self):
        return [c[5:] for c in self.calls if c.startswith("down ")]

    def ups(self):
        return [c[3:] for c in self.calls if c.startswith("up ")]

    def nothing_built(self, *, guard=False, begun=False, keyboard=False):
        """No run, no keyboard (unless built before the failure), no key-down; the guard (if one was armed) disarmed;
        the verification ended (if begun); F12 not running; the engine's monster search on."""
        f = self.w.farm
        self.assertIsNone(f.loop); self.assertIsNone(f._sp); self.assertIsNone(f._pin)
        if not keyboard:
            self.assertNotIn("run.start", self.calls); self.assertNotIn("keyboard", self.calls)
        self.assertEqual(self.downs(), [])
        self.assertIsNone(f.guard)
        if guard:
            self.assertTrue(self.guards and not any(g.running for g in self.guards))   # every guard sent away
        else:
            self.assertNotIn("guard.start", self.calls)
        if begun:                                   # every refusal from begin on ends the verification (idempotent)
            self.assertEqual(self.calls.count("lab.begin"), 1)
            self.assertEqual(self.calls.count("lab.end"), 1)
        self.assertFalse(self.f12_on())
        self.assertTrue(self.w.engine.monster_search)

    def started(self):
        self.w.farm.start_farm()
        self.assertTrue(self.runs, (self.calls, self.warned.call_args))
        run = self.runs[-1]
        self.assertTrue(run.snapshot().running)
        self.assertTrue(run.held_result.sent, run.held_result)
        return run

    def assert_stopped(self, run, first, guard_lost=False):
        """B6: the stop order and its effects, with the FIRST reason shown. guard_lost: the guard died by itself (the
        panel sends a dead guard nothing)."""
        f = self.w.farm
        self.assertTrue(pump(lambda: f._sp is None, 5), self.calls)
        self.assertFalse(run.snapshot().running)
        self.assertTrue(run.snapshot().stopped_reason.startswith(first), run.snapshot().stopped_reason)
        self.assertEqual(sorted(self.downs()), sorted(self.ups()))                       # every key-down matched
        tail = self.calls[len(self.calls) - 1 - self.calls[::-1].index("run.start"):]     # the last run
        last_up = max(i for i, c in enumerate(tail) if c.startswith("up "))
        steps = ("lab.end", "F12.stop", "rb8.stop") if guard_lost else ("guard.disarm", "lab.end", "F12.stop",
                                                                         "rb8.stop")
        order = [tail.index(x) for x in steps]
        self.assertEqual(order, sorted(order), tail); self.assertLess(last_up, order[0], tail)   # the spec's order
        self.assertTrue(all(not g.running for g in self.guards))
        self.assertIsNone(f.guard); self.assertFalse(self.f12_on())     # (the pin stays until the next start, as Walk)
        self.assertTrue(self.w.engine.monster_search)                                    # restored
        self.assertTrue(pump(lambda: first in f.labels["Stopped"].text(), 3), f.labels["Stopped"].text())

    def restart(self):
        """Start is possible again after the stop."""
        n = len(self.runs)
        self.w.farm.start_farm()
        self.assertEqual(len(self.runs), n + 1, self.warned.call_args)
        self.assertTrue(self.runs[-1].snapshot().running)
        self.w.farm.stop_farm()


class TestStartChain(_Panel):
    def test_b3_the_call_order(self):
        w = self.make()
        self.calls.clear()
        resolve0, room0, map0 = AC.resolve, AR.evidence_room, w.farm.smart_patrol_map
        w.farm.smart_patrol_map = lambda: (self.calls.append("map"), map0())[1]
        with mock.patch.object(AC, "resolve", lambda *a, **k: (self.calls.append("resolve"), resolve0(*a, **k))[1]), \
                mock.patch.object(AR, "evidence_room", lambda root, **kw: (self.calls.append("evidence_room"),
                                                                           room0(root, **kw))[1]):
            run = self.started()
        # development: the early S1 stays, S1 again after begin; the map is checked again after the confirmation
        # (0.1.3 finding 6 re-check: the client setting can change while the question is open)
        want = ["lab.verify", "S1", "map", "resolve", "resolve", "evidence_room", "guard.start", "confirm", "map",
                "lab.begin", "S1", "keyboard", "F12.start", "rb8 native=True", "rb8.load", f"rb8.map_profile {FSOE}",
                "run.new", "run.start", "down right"]
        self.assertEqual(self.calls, want)
        self.assertIs(self.search_at_start, False)                     # the engine's own search is off for the run
        f = w.farm
        self.assertIs(f.loop, run); self.assertIs(run.rb8, self.rb8s[-1]); self.assertEqual(run.mode, AR.INPUT_MODE)
        self.assertEqual(run.map_id, FSOE); self.assertEqual(run.resolved.map_id, FSOE)
        self.assertIs(run.engine.kb, self.kbm)                         # the panel's InputEngine on the Win32Keyboard
        self.assertEqual(run.kw["log_root"], self.store.root / "smart_patrol_runs")
        self.assertIs(run.kw["detailed"], True)                       # 0.1.6 D-2: a development checkout, no setting
        self.assertEqual(f._pin, (w.worker.source, HWND))
        guard = self.guards[-1]                                        # session keys UNION the farm keys
        self.assertEqual(set(guard.keys), set(run.resolved.session_keys) | set(guard_keys(f.cfg)))
        self.assertTrue({"up", "down", "delete", w.settings_model.attack_key} <= set(guard.keys), guard.keys)
        self.assertEqual(run.resolved.seconds, 300.0)
        self.assertEqual(self.kb.call_count, 1)
        auth = self.kb.call_args.kwargs["authorize"]                   # pinned to the started window (F1)
        with mock.patch.object(inp, "_foreground_hwnd", return_value=202), \
                mock.patch.object(inp, "environment_blocked_reason", return_value=None):
            self.assertFalse(auth())
        f.stop_farm()

    def test_v016_the_run_logs_mode_is_decided_once_per_start(self):
        """0.1.6 D-2 (owner option 1): each Start reads THE rule once (release.detailed_at_start) and logs ONE line with
        the mode and its reason; a development checkout is always detailed, a saved Off included (review m-4); the run,
        the evidence check and msbot.log's mode get that one answer. (Release: TestReleaseStart.)"""
        from msbot import diagnostics, release
        self.addCleanup(diagnostics.set_detailed_log, diagnostics.detailed_log())
        w = self.make()
        room0, seen = AR.evidence_room, []
        for saved in (None, False, True):
            if saved is not None:
                release.save_detailed(self.store, saved)
            with self.subTest(saved=saved), self.assertLogs("msbot.ui", "INFO") as cm, \
                    mock.patch.object(AR, "evidence_room", lambda root, **kw: (seen.append(kw), room0(root, **kw))[1]):
                run = self.started()
                self.assertIs(run.kw["detailed"], True)
                self.assertEqual(seen[-1], dict(detailed=True, seconds=300.0))
                self.assertIs(diagnostics.detailed_log(), True)
                lines = [r.getMessage() for r in cm.records if "run logs" in r.getMessage()]
                self.assertEqual(lines, ["Smart Patrol run: detailed run logs: on (development checkout)"])
                w.farm.stop_farm()

    def test_v016_a_failed_mode_read_gives_standard(self):
        """review m-3: _sp_detailed's exception path - the mode cannot be read -> standard, logged; the Start goes on."""
        from msbot import diagnostics, release
        self.addCleanup(diagnostics.set_detailed_log, diagnostics.detailed_log())
        w = self.make()
        with mock.patch.object(release, "detailed_at_start", side_effect=RuntimeError("config broken")), \
                self.assertLogs("msbot.ui", "INFO") as cm:
            self.assertIs(w.farm._sp_detailed(), False)
            run = self.started()
        self.assertIs(run.kw["detailed"], False); self.assertIs(diagnostics.detailed_log(), False)
        self.assertIn("Smart Patrol run: standard run logs (the mode could not be read: RuntimeError)",
                      [r.getMessage() for r in cm.records])
        w.farm.stop_farm()

    def refused(self, text, **nb):
        self.assertEqual(self.warned.call_args[0][0], text)
        self.nothing_built(**nb)

    def test_b3_each_refusal_before_the_guard_builds_nothing(self):
        w = self.make(); f = w.farm
        f.lab.verify_why = "the game client is connected to a server that is not the private lab server on this PC"
        f.start_farm()
        self.refused("Smart Patrol cannot send game input here: the game client is connected to a server that is not "
                     "the private lab server on this PC. No input is sent.")
        self.assertEqual(self.calls, ["lab.verify"])                   # before S1: nothing else was even asked
        f.lab.verify_why = None; self.calls.clear()
        f.input_blocked = lambda hwnd: (self.calls.append("S1"), "S1 says no")[1]
        f.start_farm(); self.refused("S1 says no"); self.assertEqual(self.calls, ["lab.verify", "S1"])
        f.input_blocked = lambda hwnd: None
        f.watching.setChecked(False); f.start_farm()
        self.assertIn("watching", self.warned.call_args[0][0]); self.nothing_built()
        f.watching.setChecked(True); f.estop.trigger("test"); f.start_farm()
        self.assertIn("Emergency stop is latched", self.warned.call_args[0][0]); self.nothing_built()
        f.estop.reset()
        w.map_id = "999999999"; f.start_farm(); self.refused(FarmPanel.SP_NO_MAP)    # no geometry
        w.map_id = FSOE
        self.save_map(FSOE, key_attack="x")                            # the React key differs from the saved one
        f.start_farm()
        self.assertTrue(self.warned.call_args[0][0].startswith("Smart Patrol cannot start: "), self.warned.call_args)
        self.assertIn("No input is sent.", self.warned.call_args[0][0]); self.nothing_built()
        self.save_map(FSOE)
        with mock.patch.object(AR, "RUNS_TOTAL_CAP", AR.SESSION_MAX_BYTES):  # B22: a full evidence folder refuses
            d = self.store.root / "smart_patrol_runs" / "session_old"; d.mkdir(parents=True)
            (d / "session.jsonl").write_text("x", encoding="utf-8")
            f.start_farm()
            self.assertIn("evidence folder is full", self.warned.call_args[0][0]); self.nothing_built()

    def test_b3_each_refusal_after_the_guard_undoes_everything_built(self):
        w = self.make(); f = w.farm
        f.release_guard = lambda keys, log: (self.guards.append(Guard(keys, log, self.calls, ok=False)),
                                             self.guards[-1])[1]
        f.start_farm(); self.assertIn("key-release guard could not be started", self.warned.call_args[0][0])
        self.nothing_built(guard=True); self.assertNotIn("confirm", self.calls)
        f.release_guard = lambda keys, log: (self.guards.append(Guard(keys, log, self.calls)), self.guards[-1])[1]
        f.confirm = lambda title, text: (self.calls.append("confirm"), False)[1]          # V5: the operator's No
        f.start_farm(); self.nothing_built(guard=True); self.assertNotIn("lab.begin", self.calls)

        def lose_guard(title, text):
            self.guards[-1].running = False; return True
        f.confirm = lose_guard
        f.start_farm(); self.assertIn("guard stopped", self.warned.call_args[0][0]); self.nothing_built(guard=True)

        def other_window(title, text):
            self.api.alive, self.api.windows = {202}, [(202, "MapleStory")]
            return pump(lambda: w.worker.source.hwnd == 202, 5)
        f.confirm = other_window
        f.start_farm(); self.assertIn("game window changed", self.warned.call_args[0][0])
        self.nothing_built(guard=True); self.assertNotIn("lab.begin", self.calls)
        self.api.alive, self.api.windows = {HWND}, [(HWND, "MapleStory")]
        self.assertTrue(pump(lambda: w.worker.source.hwnd == HWND, 5))
        f.confirm = lambda title, text: True
        f.lab.begin_why = "the account is not allowed as an administrator"
        self.calls.clear(); f.start_farm()
        self.refused("Smart Patrol cannot send game input here: the account is not allowed as an administrator. No "
                     "input is sent.", guard=True, begun=True)
        self.assertEqual(self.calls[-3:], ["lab.begin", "guard.disarm", "lab.end"])   # begin refused: the stop path
        f.lab.begin_why = None                                          # S1 refusing right AFTER begin (development)
        n_s1 = [0]

        def s1(hwnd):
            self.calls.append("S1"); n_s1[0] += 1
            return None if n_s1[0] == 1 else "S1 says no after begin"
        f.input_blocked = s1
        self.calls.clear(); f.start_farm()
        self.refused("S1 says no after begin", guard=True, begun=True)
        self.assertEqual(self.calls[-4:], ["lab.begin", "S1", "guard.disarm", "lab.end"])
        self.assertFalse(f.lab.is_active)
        f.input_blocked = lambda hwnd: None
        self.calls.clear()
        self.restart()                                                  # Start possible again

    def aborted(self, text_part):
        """A failure after lab_verification.begin: everything built so far goes in the stop order, no key-down."""
        self.assertIn(text_part, self.warned.call_args[0][0])
        self.nothing_built(guard=True, begun=True, keyboard=True)   # the verification that began has ended (once)
        self.assertEqual(self.calls.count("F12.start"), self.calls.count("F12.stop"))
        self.assertLess(self.calls.index("guard.disarm"), self.calls.index("lab.end"))

    def test_b3_failures_after_the_verification_began(self):
        w = self.make(); f = w.farm
        f.rb8_factory = lambda native: Rb8(self.calls, native, load_ok=False)
        f.start_farm(); self.aborted("R-B8 monster recognition could not be loaded")
        self.assertNotIn("run.new", self.calls)
        self.calls.clear()
        f.rb8_factory = lambda native: (self.rb8s.append(Rb8(self.calls, native)), self.rb8s[-1])[1]
        self.run_start_error = RuntimeError("R-B8 could not start (OSError: test) - no key sent")
        f.start_farm(); self.aborted("Smart Patrol could not start: R-B8 could not start")
        self.assertIn("run.stop", self.calls); self.assertIn("rb8.stop", self.calls)
        self.calls.clear(); self.run_start_error = None
        self.kb.side_effect = RuntimeError("the keyboard cannot be built")
        f.start_farm(); self.aborted("the keyboard cannot be built")
        self.assertNotIn("rb8.load", self.calls)
        self.kb.side_effect = lambda **kw: (self.calls.append("keyboard"), self.kbm)[1]
        self.calls.clear()
        self.restart()

    def test_minor6_an_exception_at_each_step_after_the_guard_runs_the_full_stop_path(self):
        """Review minor 6: an exception at any step after the guard is armed (the confirmation, begin, the S1 after it,
        the keyboard, F12, the R-B8 build / load / map profile, the run constructor, run.start) goes through the one
        stop path: no run, no key, guard disarmed, verification ended, F12 stopped, R-B8 stopped, monster search
        restored, the reason shown; Start is possible again."""
        w = self.make(); f = w.farm; es = f.estop
        saved = dict(confirm=f.confirm, begin=f.lab.begin, s1=f.input_blocked, hotkey=es.start_hotkey,
                     rb8=f.rb8_factory, run=f.sp_run_factory, engine=f._input_engine)

        def boom(*a, **k):
            raise RuntimeError("injected")

        def begin(hwnd, on_lost=None):
            self.calls.append("lab.begin"); boom()
        n_s1 = [0]

        def s1(hwnd):                                   # the early S1 passes, the S1 after begin raises
            n_s1[0] += 1; self.calls.append("S1")
            return boom() if n_s1[0] % 2 == 0 else None

        class LoadRaises(Rb8):
            def load(self):
                self.calls.append("rb8.load"); boom()

        class ProfileRaises(Rb8):
            def map_profile(self, mid):
                boom()

        def rb8_of(cls):
            return lambda native: (self.rb8s.append(cls(self.calls, native)), self.rb8s[-1])[1]
        cases = (("the confirmation", False, False, lambda: setattr(f, "confirm", boom)),
                 ("begin", True, False, lambda: setattr(f.lab, "begin", begin)),
                 ("the S1 after begin", True, False, lambda: setattr(f, "input_blocked", s1)),
                 ("the keyboard", True, False, lambda: setattr(f, "_input_engine", boom)),
                 ("F12", True, True, lambda: setattr(es, "start_hotkey", boom)),
                 ("the R-B8 build", True, True, lambda: setattr(f, "rb8_factory", boom)),
                 ("the R-B8 load", True, True, lambda: setattr(f, "rb8_factory", rb8_of(LoadRaises))),
                 ("the R-B8 map profile", True, True, lambda: setattr(f, "rb8_factory", rb8_of(ProfileRaises))),
                 ("the run constructor", True, True, lambda: setattr(f, "sp_run_factory", boom)),
                 ("run.start", True, True, lambda: setattr(self, "run_start_error", RuntimeError("injected"))))
        for name, begun, keyboard, inject in cases:
            with self.subTest(name):
                self.calls.clear(); self.warned.reset_mock(); n_s1[0] = 0
                inject()
                f.start_farm()
                text = self.warned.call_args[0][0]
                self.assertTrue("injected" in text or "RuntimeError" in text, text)       # the reason is shown
                self.nothing_built(guard=True, begun=begun, keyboard=keyboard)
                self.assertFalse(f.lab.is_active)
                self.assertEqual(self.calls.count("F12.start"), self.calls.count("F12.stop"))
                self.assertEqual(self.calls.count("rb8.stop"), int("rb8.load" in self.calls), self.calls)   # built:
                f.confirm, f.lab.begin, f.input_blocked = saved["confirm"], saved["begin"], saved["s1"]  # stopped
                es.start_hotkey, f.rb8_factory, f.sp_run_factory = saved["hotkey"], saved["rb8"], saved["run"]
                f._input_engine = saved["engine"]; self.run_start_error = None
        self.calls.clear()
        self.restart()                                                  # Start possible again

    def test_b3_unknown_pack_and_restart_do_not_bypass_anything(self):
        """HHG II has no map pack (the Unknown pack + main.map_id): Smart Patrol uses its own identity, never the
        pack's Practice-only refusal; a second Start stops the first run through the full stop order."""
        w = self.make(mid=HHG2)
        with mock.patch.object(w.farm, "expected_map", return_value=maplib.unknown_pack()):
            run = self.started()
            self.assertEqual(run.map_id, HHG2)
            w.farm.start_farm()                                         # restart: the first run's stop order first
            self.assertFalse(run.snapshot().running); self.assertEqual(run.snapshot().stopped_reason, "restarted")
            self.assertTrue(self.runs[-1].snapshot().running)
            self.assertEqual(self.calls.count("lab.end"), 1); self.assertEqual(self.calls.count("rb8.stop"), 1)
            w.farm.stop_farm()


class TestConfirmation(_Panel):
    MP_OFF = ("MP potions: off (not authorized - outstanding V1 requirement)." if not AC.mp_live() else  # MP live?
              "MP potions: off (they need the MP potion switch on (the Farming page), HP potions on and exactly one MP "
              "potion on a key in Keyboard Mapping).")                  # (this data folder saves no MP switch)

    def test_b5_the_confirmation_names_everything(self):
        w = self.make()
        self.started(); w.farm.stop_farm()
        text = self.texts[-1]
        key = w.settings_model.attack_key
        if TEST_BUILD:                                                  # the test build names itself first
            self.assertEqual(text.split("\n")[0], TEST_BUILD.upper() + ".")
        else:
            self.assertNotIn("TEST BUILD", text)
        for part in ("Smart Patrol WITH GAME INPUT on The Forest South of Ellinia (Victoria Road) (100040000) for 5 "
                     "minutes.", "Movement keys: ", f"Combat: ON - attack key '{key}'",
                     "HP potions: ON - key 'delete' below 50 % HP.", "Native R-B8 pre-pass: ON (approved for the lab).",
                     "Standing jump-grab (J2): ON (approved for the lab).",
                     "Located walk (occlusion recovery): ON (approved for the lab).", self.MP_OFF,
                     "It stops by itself after 5 minutes. F12 or the red button stops it at once and sends a release "
                     "for every held key.", "Start?"):
            self.assertIn(part, text)
        move = text.split("Movement keys: ", 1)[1].split(".", 1)[0].split(", ")
        self.assertTrue({"left", "right", "up", "down"} <= set(move), move)
        self.assertNotIn(key, move); self.assertNotIn("delete", move)

    def test_b5_off_by_choice_and_not_approved_are_named(self):
        w = self.make()
        m = w.settings_model
        m.set("sp_native", False); m.set("sp_minutes", 12)
        with mock.patch.object(AC, "APP_LOCATED_WALK_APPROVED", False):
            self.started(); w.farm.stop_farm()
        text = self.texts[-1]
        self.assertIn("for 12 minutes.", text)
        self.assertIn("Native R-B8 pre-pass: off (your setting).", text)
        self.assertIn("Located walk (occlusion recovery): off (not approved for the app: APP_LOCATED_WALK_APPROVED is "
                      "False).", text)
        self.assertEqual(self.rb8s[-1].native_req, False)              # R-B8 built as resolved
        self.assertEqual((self.runs[-1].resolved.native, self.runs[-1].resolved.located_walk), (False, False))
        m.set("sp_combat", False); m.set("sp_hp_potions", False)
        self.started(); w.farm.stop_farm()
        text = self.texts[-1]
        self.assertIn("Combat: off (your setting).", text); self.assertIn("HP potions: off (your setting).", text)

    # 0.1.6 settings review MAJOR-1: the TEST BUILD line, the jump attack line and the combat skill / jump attack off
    # notes. In the inert state (inert_state(): the release before the owner's D-a) none of them exists, so the
    # confirmation is byte-identical (RELEASE_TEXT: the text of the code before MAJOR-1, with every combat setting the
    # Farming page can save written to the data folder).
    RELEASE_TEXT = (
        "Smart Patrol WITH GAME INPUT on The Forest South of Ellinia (Victoria Road) (100040000) for 5 minutes.\n"
        "Movement keys: alt, down, left, right, up.\n"
        "Combat: ON - attack key 'ctrl', monsters from R-B8 (with monster goals, rope jumps and progress goals).\n"
        "HP potions: ON - key 'delete' below 50 % HP.\n"
        "Native R-B8 pre-pass: ON (approved for the lab).\n"
        "Standing jump-grab (J2): ON (approved for the lab).\n"
        "Located walk (occlusion recovery): ON (approved for the lab).\n"
        "MP potions: off (not authorized - outstanding V1 requirement).\n"
        "It stops by itself after 5 minutes. F12 or the red button stops it at once and sends a release for every held "
        "key.\n"
        "\n"
        "Start?")

    def write_all_combat_settings(self):
        from msbot import combat_config as CC
        p = CC.combat_path(self.store.root); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"format": 1, "skill": "skill_4001344", "enabled": True, "passive_level": 8,
                                 "jump_attack": ["in_place", "advance", "retreat"], "mp_potions": True}),
                     encoding="utf-8")

    def test_major1_the_release_confirmation_is_byte_identical(self):
        self.maxDiff = None
        w = self.make()
        with inert_state():                                             # the inert values, in either build
            self.started(); w.farm.stop_farm()
            self.assertEqual(self.texts[-1], self.RELEASE_TEXT)
            self.write_all_combat_settings()                            # saved, but nothing of it is live in release
            self.started(); w.farm.stop_farm()
            self.assertEqual(self.texts[-1], self.RELEASE_TEXT)
            self.assertEqual((AC.skill_live(), AC.mp_live(), AC.jump_live()), (False, False, False))
        res = self.runs[-1].resolved
        self.assertEqual((res.skill, res.jump_attack, res.farm_cfg.mp_potion_key), (None, (), ""))
        self.assertFalse([n for n in res.notes if n.startswith(("combat skill off", "jump attacks off"))], res.notes)

    def test_major1_the_test_build_line_and_the_jump_attack_line(self):
        w = self.make()
        with inert_state():                                             # the inert values, in either build
            self.started(); w.farm.stop_farm()
            self.check_test_build_and_jump_lines(w)

    def check_test_build_and_jump_lines(self, w):
        res = replace(self.runs[-1].resolved, jump_attack=("in_place", "advance", "retreat"))   # hand-made
        with mock.patch.object(AC, "TEST_BUILD", "0.1.6 combat test build - not for distribution", create=True):
            text = w.farm.sp_confirm_text(w.map_id, res)
        lines = text.split("\n")
        self.assertEqual(lines[0], "0.1.6 COMBAT TEST BUILD - NOT FOR DISTRIBUTION.")
        self.assertIn("Jump attacks: ON (jump key Alt).", lines)       # 0.1.6 settings: one switch, no kind names
        self.assertEqual(text.replace(lines[0] + "\n", "", 1).replace(
            "Jump attacks: ON (jump key Alt).\n", "", 1),
            self.RELEASE_TEXT)                                         # nothing else changed
        for kinds, want in ((("retreat",), "Jump attacks: ON (jump key Alt)."),
                            ((), None)):
            text = w.farm.sp_confirm_text(w.map_id, replace(res, jump_attack=kinds))
            self.assertNotIn("TEST BUILD", text)                       # release: no line
            if want:
                self.assertIn(want, text)
            else:
                self.assertEqual(text, self.RELEASE_TEXT)
        text = w.farm.sp_confirm_text(w.map_id, replace(res, combat=False))   # never ON without combat
        self.assertNotIn("Jump attacks", text)

    def test_major1_the_off_notes_are_named(self):
        w = self.make()
        with inert_state():                                             # only the hand-made notes below, either build
            self.started(); w.farm.stop_farm()
            self.check_off_notes(w)

    def check_off_notes(self, w):
        skill_off = "combat skill off (the basic attack is used): Lucky Seven is on two keys"
        jump_off = "jump attacks off (standing attacks are used): no run authorization names 'jump_attack'"
        res = replace(self.runs[-1].resolved, notes=self.runs[-1].resolved.notes + (skill_off, jump_off))
        text = w.farm.sp_confirm_text(w.map_id, res)
        self.assertIn("Combat skill off (the basic attack is used): Lucky Seven is on two keys.", text.split("\n"))
        self.assertIn("Jump attacks off (standing attacks are used): no run authorization names 'jump_attack'.",
                      text.split("\n"))
        self.assertNotIn("Combat skill: ON", text); self.assertNotIn("Jump attacks: ON", text)
        on = replace(res, jump_attack=("in_place",))                    # set up: the ON line, not the note
        text = w.farm.sp_confirm_text(w.map_id, on)
        self.assertIn("Jump attacks: ON (jump key Alt).", text)
        self.assertNotIn("Jump attacks off", text)


class TestStopPaths(_Panel):
    def test_b6_user_stop_and_restart(self):
        w = self.make(); run = self.started()
        w.farm.stop_farm("stopped by user (STOP FARM)")
        self.assert_stopped(run, "stopped by user (STOP FARM)"); self.restart()

    def test_b6_the_runs_own_stop(self):
        w = self.make(); run = self.started()
        run.own_stop("character lost (no character for 3.0 s) - stopped")
        self.assert_stopped(run, "character lost"); self.restart()

    def test_b6_guard_lost(self):
        w = self.make(); run = self.started()
        self.guards[-1].running = False
        self.assert_stopped(run, "KEY-RELEASE GUARD LOST", guard_lost=True); self.restart()

    def test_b6_window_closed(self):
        w = self.make(); run = self.started()
        self.api.alive, self.api.windows = set(), []
        self.assert_stopped(run, "game window closed")
        self.api.alive, self.api.windows = {HWND}, [(HWND, "MapleStory")]
        self.assertTrue(pump(lambda: w.worker.latest() is not None and w.worker.source.hwnd == HWND, 5))

    def test_b6_verification_lost_from_its_own_thread(self):
        w = self.make(); run = self.started()
        lab = w.farm.lab
        th = threading.Thread(target=lab.on_lost, args=("the game window belongs to another process now",))
        th.start(); th.join(2)
        self.assertFalse(run.snapshot().running)                        # stopped AT ONCE, on the verifier thread
        self.assert_stopped(run, "LAB VERIFICATION LOST (the game window belongs to another process now)")
        self.restart()

    def test_b6_account_gate(self):
        from msbot.ui.shell.facade import AppFacade
        w = self.make(); run = self.started()
        AppFacade(w, later=lambda ms, fn: None).stop("account: signed out - farming stopped")
        self.assert_stopped(run, "account: signed out"); self.restart()

    def test_b6_map_guard(self):
        w = self.make(); run = self.started()
        w.live_map = lambda: ("VERIFIED", HHG1, frozenset({FSOE, HHG1, HHG2}))
        w.farm._map_checked = -1e9
        self.assert_stopped(run, "WRONG MAP - the game shows Henesys Hunting Ground I")
        w.farm.alarm.assert_called()

    def test_b6_lie_detector(self):
        w = self.make(); run = self.started()
        with mock.patch("msbot.ui.farm_panel.find_lie_detector", return_value=(0.99, (1, 2))):
            self.assert_stopped(run, "LIE DETECTOR")
        w.farm.alarm.assert_called()                    # D2 review M1: in the same refresh as the stop order

    def test_b6_emergency_stop_and_f12(self):
        self.make()
        for why in ("UI button", "F12"):                               # F12's poller triggers the same latch
            with self.subTest(why):
                run = self.started()
                try:
                    self.w.farm.estop.trigger(why)
                    self.assertEqual(run.engine.held, set())             # released at once by the latch
                    self.assert_stopped(run, f"emergency stop: {why}")
                finally:
                    self.w.farm.estop.reset()


class TestNativeFaultLatch(_Panel):
    """Review M-1 (2026-12-07): ONE process-wide latch of an unrecoverable native fault (farm_panel.latch_native_fault).
    Once set, every later input Start (all input modes, native off too) is refused before anything is built, and no
    R-B8 is (re)started. Nothing clears it within the process (the tests restore it: _Panel.setUp)."""

    def refused_before_anything(self, fault):
        """Every input mode refused with the latch's text; no lab check, guard, keyboard, F12 or run."""
        f = self.w.farm
        n_guards, n_kb = len(self.guards), self.kb.call_count
        for mode in ("smart_patrol", "movement_only", "attack"):
            with self.subTest(mode):
                f.mode.setCurrentIndex(f.mode.findData(mode)); self.calls.clear()
                f.start_farm()
                self.assertEqual(self.warned.call_args[0][0], FP.native_fault_refusal(fault))
                # nothing asked, nothing built (a previous, already stopped run is told to stop again: the existing
                # restart rule at the top of start_farm, idempotent)
                self.assertIn(self.calls, ([], ["run.stop"]))
                self.assertEqual((len(self.guards), self.kb.call_count), (n_guards, n_kb))
                self.assertIsNone(f.loop); self.assertIsNone(f._sp); self.assertIsNone(f.guard)
                self.assertFalse(self.f12_on())
        f.mode.setCurrentIndex(f.mode.findData("smart_patrol"))

    def test_m1_the_runs_native_fault_stop_refuses_every_later_input_start(self):
        w = self.make(); f = w.farm
        self.assertIsNone(FP.native_fault())                           # no fault: no latch, Start works
        run = self.started()
        self.rb8s[-1].fatal = "NativeFault: access violation in the pre-pass"
        run.own_stop(AR.NATIVE_FAULT_STOP)                             # the run's own stop (notify -> the panel)
        self.assertEqual(FP.native_fault(), "NativeFault: access violation in the pre-pass")   # latched at once
        self.assert_stopped(run, AR.NATIVE_FAULT_STOP)
        f.settings_model.set("sp_native", False)                       # native switched off: still refused
        self.refused_before_anything(FP.native_fault())
        self.assertEqual(FP.native_fault(), "NativeFault: access violation in the pre-pass")   # never cleared

    def test_m1_a_fault_while_r_b8_loads_refuses_and_latches(self):
        w = self.make(); f = w.farm

        class Faulted(Rb8):
            def load(self):
                self.calls.append("rb8.load"); self.fatal = "native self-test failed: access violation"
                return None
        f.rb8_factory = lambda native: (self.rb8s.append(Faulted(self.calls, native)), self.rb8s[-1])[1]
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0],
                         FP.native_fault_refusal("native self-test failed: access violation"))
        self.nothing_built(guard=True, begun=True, keyboard=True)       # aborted in the stop order, no key
        self.assertNotIn("run.new", self.calls)
        self.refused_before_anything("native self-test failed: access violation")

    def test_m1_a_native_fault_exception_while_loading_latches(self):
        from msbot.perception.native_match import NativeFault
        w = self.make(); f = w.farm

        class Raising(Rb8):
            def load(self):
                raise NativeFault("fault inside native code")
        f.rb8_factory = lambda native: Raising(self.calls, native)
        f.start_farm()
        self.assertEqual(FP.native_fault(), "fault inside native code")
        self.nothing_built(guard=True, begun=True, keyboard=True)
        self.refused_before_anything("fault inside native code")

    def test_m1_r_b8_reports_its_fault_the_panel_stops_the_run_and_builds_no_r_b8(self):
        w = self.make(); f = w.farm
        real = f._new_rb8(True)                                        # the real Diagnostics (not loaded)
        self.assertIs(real.on_fatal, FP.latch_native_fault)            # its own fault latches at once
        run = self.started()
        real.on_fatal("NativeFault: from the R-B8 thread")             # (the run has not seen it yet)
        self.assert_stopped(run, AR.NATIVE_FAULT_STOP)                 # the panel stops it on its next refresh
        with self.assertRaises(RuntimeError):
            f._new_rb8(False)                                           # no R-B8 is built any more
        self.refused_before_anything("NativeFault: from the R-B8 thread")

    def test_m1_the_display_r_b8_is_never_started_after_the_fault(self):
        from msbot.ui.main_window import MainWindow

        def fake(rb8):
            m = mock.Mock(); m.rb8_active.return_value = True; m.map_identity.return_value = None
            m.engine = None; m.worker = None; m.rb8 = rb8; m.settings_model.diagnostic_recording = False
            m.profile.monster_interval_s = 0.2; m.store.root = self.store.root
            return m
        ok = fake(mock.Mock(running=False, fatal=None))
        MainWindow._sync_rb8(ok); ok.rb8.start.assert_called_once()     # no fault: started as before
        own = fake(mock.Mock(running=True, fatal="NativeFault: display R-B8"))
        MainWindow._sync_rb8(own)                                       # its own fault: latched, stopped
        self.assertEqual(FP.native_fault(), "NativeFault: display R-B8")
        own.rb8.stop.assert_called_once(); own.rb8.start.assert_not_called()
        for rb8 in (None, mock.Mock(running=False, fatal=None)):        # after the fault: nothing built or started
            m = fake(rb8)
            with mock.patch("rb8.diagnostics.Diagnostics") as built:
                MainWindow._sync_rb8(m)
            built.assert_not_called(); self.assertIs(m.rb8, rb8)
            if rb8 is not None:
                rb8.start.assert_not_called()


class TestNotifications(_Panel):
    def test_push_once_on_the_runs_own_abnormal_stops_only(self):
        w = self.make(); f = w.farm
        f.settings_model.set("alert_topic", "chan")
        for why, pushed in (("character lost (no character for 3.0 s) - stopped", True),
                            ("start gate: the geometry of map 100040000 does not match the live minimap (registration "
                             "confirmed on 0 of 6) - no key sent", True),
                            ("session time limit 300 s", False), ("LIE DETECTOR on screen", False),
                            ("emergency stop: F12", False)):
            f.push.reset_mock()
            f._sp_notify(why)
            self.assertEqual(f.push.call_count, int(pushed), why)
            self.assertEqual(f._note, why)
        f.push.reset_mock()
        f._sp_notify("R-B8 failed: C:\\Users\\someone\\data\\x.json missing")
        title, text = f.push.call_args[0][1:]
        self.assertEqual(title, "MapleStory: Smart Patrol stopped"); self.assertNotIn("Users", text)
        self.assertIn("<path>", text); self.assertLessEqual(len(text), 140)
        run = self.started(); f.push.reset_mock()
        f.stop_farm("stopped by user (STOP FARM)")                     # the user's Stop: never pushed
        f.push.assert_not_called()
        self.assertTrue(pump(lambda: f._sp is None, 3)); f.push.assert_not_called()
        self.assertFalse(run.snapshot().running)

    def test_minor4_the_panels_own_abnormal_stops_push_once(self):
        """Review minor 4: the panel's own abnormal stops of a Smart Patrol input run push ONCE, like the run's own:
        lab verification lost, guard lost, window closed, the native-fault latch (the Smart Patrol push), the map guard
        and the Lie Detector (their own, unchanged alerts). Not the user's Stop; the time limit sends the completion push
        instead (v0.1.7). The Smart Patrol push is short, with no path."""
        w = self.make(); f = w.farm
        f.settings_model.set("alert_topic", "chan")
        live0 = w.live_map

        def pushes(run, first, title):
            self.assert_stopped(run, first, guard_lost=first.startswith("KEY-RELEASE GUARD LOST"))
            pump(lambda: False, 0.3)                                   # more refreshes: still one push
            self.assertEqual(f.push.call_count, 1, f.push.call_args_list)
            _, got_title, text = f.push.call_args[0]
            self.assertEqual(got_title, title)
            if title == sp_title:                                      # the map guard / Lie Detector keep their alerts
                self.assertLessEqual(len(text), 140); self.assertNotIn("\\", text)

        def guard_lost():
            self.guards[-1].running = False

        def window_closed():
            self.api.alive, self.api.windows = set(), []

        def lab_lost():
            f.lab.on_lost("the game client is connected to a server that is not the private lab server on this PC")

        def map_guard():
            w.live_map = lambda: ("VERIFIED", HHG1, frozenset({FSOE, HHG1, HHG2})); f._map_checked = -1e9
        sp_title = "MapleStory: Smart Patrol stopped"
        for name, trigger, first, title in (
                ("guard lost", guard_lost, "KEY-RELEASE GUARD LOST", sp_title),
                ("window closed", window_closed, "game window closed", sp_title),
                ("lab verification lost", lab_lost, "LAB VERIFICATION LOST", sp_title),
                ("map guard", map_guard, "WRONG MAP", "MapleStory: wrong map")):
            with self.subTest(name):
                run = self.started(); f.push.reset_mock()
                try:
                    trigger(); pushes(run, first, title)
                finally:
                    self.api.alive, self.api.windows = {HWND}, [(HWND, "MapleStory")]; w.live_map = live0
                    self.assertTrue(pump(lambda: w.worker.source.hwnd == HWND, 5))
        with self.subTest("Lie Detector"):
            run = self.started(); f.push.reset_mock()
            with mock.patch("msbot.ui.farm_panel.find_lie_detector", return_value=(0.99, (1, 2))):
                pushes(run, "LIE DETECTOR", "MapleStory: Lie Detector!")
        with self.subTest("the run's own abnormal stop and its refresh"):
            run = self.started(); f.push.reset_mock()
            run.own_stop("character lost (no character for 3.0 s) - stopped")
            pushes(run, "character lost", sp_title)
        with self.subTest("the time limit"):                           # v0.1.7: its ONE completion push instead
            run = self.started(); f.push.reset_mock()
            run.own_stop("session time limit 300 s")
            self.assert_stopped(run, "session time limit"); pump(lambda: False, 0.3)
            self.assertEqual(f.push.call_count, 1, f.push.call_args_list)
            self.assertEqual(f.push.call_args[0][1], "MapleStory: Smart Patrol finished")
        with self.subTest("the native-fault latch"):                   # last: no input Start after it
            run = self.started(); f.push.reset_mock()
            FP.latch_native_fault("NativeFault: from the R-B8 thread")
            pushes(run, AR.NATIVE_FAULT_STOP, sp_title)


class TestIdentity(_Panel):
    """B12: the generic map identity (sp_identity / smart_patrol_map / start_check_map)."""

    def live(self, mid):
        return lambda: ("VERIFIED" if mid else "NONE", mid, frozenset({FSOE, HHG1, HHG2}))

    def test_b12_titled_maps_are_identified_and_start(self):
        w = self.make(mid=None)
        for mid in (FSOE, HHG1, HHG2):
            with self.subTest(mid):
                self.save_map(mid)
                w.live_map = self.live(mid)
                self.assertEqual(w.farm.smart_patrol_map(), (mid, None))
                run = self.started()
                self.assertEqual((run.map_id, run.resolved.map_id), (mid, mid))
                self.assertEqual(self.rb8s[-1].profiles, [mid])          # the R-B8 map id is the same identity
                w.farm.stop_farm()

    def test_b12_a_geometry_map_without_a_title_starts_only_through_the_gate(self):
        w = self.make(mid=MG)
        w.live_map = self.live(None)                                    # the title check sees nothing it knows
        self.assertEqual(w.farm.sp_identity(), ("off", MG, None))
        run = self.started()                                            # Start allowed: the run's start gate decides
        self.assertEqual(run.map_id, MG); w.farm.stop_farm()
        w.map_id = FSOE                                                 # a TITLED map whose title is not seen: refused
        self.assertEqual(w.farm.sp_identity(), ("unseen", FSOE, None))
        w.farm.start_farm()
        self.assertIn("cannot confirm the map", self.warned.call_args[0][0])

    def test_b12_a_verified_other_map_refuses_the_start(self):
        w = self.make(mid=FSOE)
        w.live_map = self.live(HHG1)
        n = len(self.runs)
        w.farm.start_farm()
        self.assertIn("The game shows Henesys Hunting Ground I", self.warned.call_args[0][0])
        self.assertEqual(len(self.runs), n); self.assertNotIn("guard.start", self.calls)
        w.map_id = None                                                 # nothing else chosen: the verified map is used
        self.assertEqual(w.farm.smart_patrol_map(), (HHG1, None))

    def test_b12_no_geometry_and_classic(self):
        w = self.make(mid=None)
        w.live_map = self.live(None)
        self.assertEqual(w.farm.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))
        w.map_id = "999999999"
        self.assertEqual(w.farm.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))
        del w.live_map                                                  # the real one; the client patched not Cosmic
        with mock.patch("msbot.maplib.lab_mode", return_value=False), \
                mock.patch("msbot.client.is_cosmic", return_value=False):
            self.assertFalse(w.titles_on()); self.assertIsNone(w.live_map()); self.assertIsNone(w.map_observed())
            w.map_id = None
            w.farm.expected_map = lambda: SimpleNamespace(id="forest_south_of_ellinia", name="FSoE", title=None)
            self.assertEqual(w.farm.smart_patrol_map(), (None, FarmPanel.SP_NO_MAP))   # Classic: no pack link (D8)
        self.assertIn("Classic", LV.verify(HWND, **good(process_name=lambda h: inp.CLASSIC_GAME_EXE)))

    def test_b12_the_title_identity_runs_for_an_identified_cosmic_client(self):
        w = self.make(mid=None)
        with mock.patch("msbot.maplib.lab_mode", return_value=False), \
                mock.patch("msbot.client.is_cosmic", return_value=True):
            self.assertTrue(w.titles_on())
            st = w.live_map()
            self.assertEqual(st[1], None)                               # nothing verified on the synthetic scene
            self.assertTrue({FSOE, HHG1, HHG2} <= st[2])
            w.geo_title.state = SimpleNamespace(status="VERIFIED", map_id=HHG2, verified=True, reason="test")
            self.assertEqual(w.live_map()[:2], ("VERIFIED", HHG2))
            self.assertEqual(w.farm.smart_patrol_map(), (HHG2, None))


class TestLabVerificationAtThePanel(_Panel):
    """B21 with the REAL lab verification (every Windows value injected)."""

    def test_b21_each_check_failing_alone_refuses_and_builds_nothing(self):
        w = self.make(lab=InjectedLab(self.calls, **good()))
        for name, over in SINGLE_FAILURES.items():
            with self.subTest(name):
                self.calls.clear()
                w.farm.lab = InjectedLab(self.calls, **good(**over))
                w.farm.start_farm()
                text = self.warned.call_args[0][0]
                self.assertTrue(text.startswith("Smart Patrol cannot send game input here: "), text)
                self.assertTrue(text.endswith(". No input is sent."), text)
                self.assertEqual(self.calls, ["lab.verify"]); self.nothing_built(); self.assertFalse(LV.active())
        self.calls.clear()                                               # V5: the operator's No
        w.farm.lab = InjectedLab(self.calls, **good())
        w.farm.confirm = lambda title, text: (self.calls.append("confirm"), False)[1]
        w.farm.start_farm()
        self.nothing_built(guard=True); self.assertNotIn("lab.begin", self.calls); self.assertFalse(LV.active())
        w.farm.confirm = lambda title, text: True                        # all pass: it starts
        run = self.started()
        self.assertTrue(LV.active()); self.assertIsNone(LV.blocked_reason())
        w.farm.stop_farm(); self.assertFalse(LV.active())
        self.assertFalse(run.snapshot().running)

    def test_b21_the_agent_session_refusal_is_shown(self):
        w = self.make(lab=LV)                                            # the real module, nothing injected
        with mock.patch.dict(os.environ, {LV.AGENT_ENV: "1"}):
            w.farm.start_farm()
        self.assertEqual(self.warned.call_args[0][0], "Smart Patrol cannot send game input here: started by an agent "
                                                      "session: the application never sends game input there. No input "
                                                      "is sent.")
        self.nothing_built()

    def test_b21_losing_the_verification_while_running_stops_the_run(self):
        rows = {"addr": "127.0.0.2"}
        from tests.test_lab_verification import PID, ip
        lab = InjectedLab(self.calls, **good(window_pid=lambda h: PID,
                                             tcp_rows=lambda: [(PID, LV.TCP_ESTABLISHED, ip(rows["addr"]))]))
        w = self.make(lab=lab)
        run = self.started()
        self.assertTrue(LV.active())
        rows["addr"] = "203.0.113.7"                                    # an official-looking server: lost
        self.assertTrue(pump(lambda: not run.snapshot().running, 3))
        self.assert_stopped(run, "LAB VERIFICATION LOST (the game client is connected to a server that is not the "
                                 "private lab server on this PC)")
        self.assertFalse(LV.active())

    def test_b21_release_the_panels_keyboard_gate_needs_an_active_fresh_verification(self):
        """In the release configuration the panel's keyboard (Win32Keyboard authorize=pinned, F1) passes a key-down only
        while the lab verification is active and fresh (package B's S1 line, through the panel's own pinned gate)."""
        w = self.make()
        with mock.patch.object(release, "is_release", return_value=True):
            w.farm._input_engine(w.worker.source, HWND)
            auth = self.kb.call_args.kwargs["authorize"]
            with mock.patch.object(inp, "_foreground_hwnd", return_value=HWND), \
                    mock.patch.object(inp.sys, "platform", "win32"), \
                    mock.patch("msbot.capture.window_process_name", return_value=inp.LAB_GAME_EXE):
                self.assertFalse(auth())                                 # not active: no key-down
                self.assertIsNone(LV.begin(HWND, recheck_s=0.05, **good()))
                self.assertTrue(auth())                                  # active and fresh
                LV.end()
                self.assertFalse(auth())                                 # ended: no key-down



class TestReleaseStart(_Panel):
    """Correction 2 (user-approved 2026-12-07): in release S1 opens only while the lab verification is active, so the
    Smart Patrol start calls S1 (unchanged) right after lab_verification.begin and before the keyboard; the early S1 is
    not called there, the pre-check (V0-V4) is the early environment check. The release configuration is the real one
    (the release switch from source), the lab verification the REAL module with its Windows values injected, S1 the
    REAL gate with the window's process name injected (its test hook)."""

    def setUp(self):
        super().setUp()
        c = configuration(**{R: "1"}); c.start(); self.addCleanup(c.stop)
        self.assertTrue(release.is_release())

    def s1(self, process):
        return lambda hwnd: (self.calls.append("S1"), inp.input_blocked_reason(hwnd, process_name=lambda h: process))[1]

    def test_release_with_every_check_passing_starts_s1_after_begin(self):
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        f.input_blocked = self.s1(inp.LAB_GAME_EXE)
        eng0 = FP.InputEngine
        with mock.patch.object(FP, "InputEngine", side_effect=lambda *a, **kw: (self.calls.append("engine"),
                                                                                eng0(*a, **kw))[1]):
            run = self.started()
        c = self.calls
        self.assertEqual(c[:4], ["lab.verify", "guard.start", "confirm", "lab.begin"])   # no early S1 in release
        self.assertEqual(c.count("S1"), 1)
        order = [c.index(x) for x in ("lab.begin", "S1", "keyboard", "engine", "run.new", "run.start", "down right")]
        self.assertEqual(order, sorted(order), c)                     # begin < S1 < keyboard < engine < run < key
        self.assertTrue(LV.active()); self.assertIsNone(LV.blocked_reason())
        self.assertIsInstance(run.engine, eng0)
        f.stop_farm("stopped by user (STOP FARM)")
        self.assert_stopped(run, "stopped by user (STOP FARM)")
        self.assertFalse(LV.active())

    def test_release_each_check_failing_alone_refuses_at_the_pre_check(self):
        w = self.make(lab=InjectedLab(self.calls, **good()))
        w.farm.input_blocked = self.s1(inp.LAB_GAME_EXE)
        for name, over in SINGLE_FAILURES.items():
            with self.subTest(name):
                self.calls.clear()
                w.farm.lab = InjectedLab(self.calls, **good(**over))
                w.farm.start_farm()
                text = self.warned.call_args[0][0]
                self.assertTrue(text.startswith("Smart Patrol cannot send game input here: "), text)
                self.assertEqual(self.calls, ["lab.verify"]); self.nothing_built(); self.assertFalse(LV.active())

    def test_release_s1_refusing_after_begin_ends_the_verification_and_disarms_the_guard(self):
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        f.input_blocked = self.s1("notepad.exe")                      # S1's own process check refuses
        f.start_farm()
        text = self.warned.call_args[0][0]
        self.assertTrue(text.startswith("the target process notepad.exe is not the authorized Cosmic lab client"), text)
        self.assertEqual(self.calls, ["lab.verify", "guard.start", "confirm", "lab.begin", "S1", "guard.disarm",
                                      "lab.end"])                     # the one stop path's order (review minor 6)
        self.nothing_built(guard=True, begun=True); self.assertFalse(LV.active())
        self.kb.assert_not_called()
        f.input_blocked = self.s1(inp.LAB_GAME_EXE)                   # Start possible again
        self.calls.clear()
        run = self.started(); f.stop_farm("stopped by user (STOP FARM)")
        self.assert_stopped(run, "stopped by user (STOP FARM)")

    def test_release_the_hp_potion_setting_is_configuration_data_only(self):
        """Correction 3 (user-approved 2026-12-07): in release the HP potion key and level are saved through the
        existing map-settings path (farm.potion -> FarmPanel.save_sp_potion -> msbot.map_settings), refused while a run
        is active; MP potions are never settable (no command, no argument, no setting). The runtime is unchanged: the
        saved key is used only as app_config.resolve allows (APP_POTIONS_APPROVED; the lab verification at Start)."""
        from msbot.settings_model import SPEC
        from msbot.ui.command_bridge import CommandBridge, Rejected
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        f.input_blocked = self.s1(inp.LAB_GAME_EXE)
        b = CommandBridge(SimpleNamespace(classic=w), None, lambda r: None)
        b._later = lambda fn, *a: fn(*a)
        self.assertEqual(b.farm_potion({"key": "insert", "pct": 40}), "potion setting requested")   # release: saved
        cfg, _ = MS.load(self.store, FSOE)
        self.assertEqual((cfg.hp_potion_key, cfg.hp_potion_pct, cfg.mp_potion_key), ("insert", 40.0, ""))
        for bad in ({"key": "insert", "pct": 40, "mp": "end"}, {"key": "insert", "pct": 40, "mp_key": "end"},
                    {"mp_key": "end", "mp_pct": 30}):                  # MP potions: refused, nothing saved
            with self.assertRaises(Rejected, msg=bad):
                b.farm_potion(bad)
        for name in ("sp_mp_potions", "mp_potion_key", "mp_potion_pct"):
            with self.assertRaises(Rejected, msg=name):
                b.settings_set({"name": name, "value": "end"})
        self.assertEqual([n for n in SPEC if "mp" in n.split("_")], [])   # no MP setting exists (the bridge's command
        self.assertEqual(MS.load(self.store, FSOE)[0].mp_potion_key, "")  # list is pinned by test_command_bridge)
        keys = sorted(inp.SCAN)                                        # runtime unchanged: resolve decides
        res = AC.resolve(self.store, FSOE, AC.RunRequest(), w.settings_model.attack_key, keys)
        self.assertTrue(res.hp_potions); self.assertEqual(res.farm_cfg.hp_potion_key, "insert")
        with mock.patch.object(AC, "APP_POTIONS_APPROVED", False):
            res = AC.resolve(self.store, FSOE, AC.RunRequest(), w.settings_model.attack_key, keys)
            self.assertFalse(res.hp_potions)
        self.assertIs(res.as_features()["mp_potions"], False); self.assertEqual(res.farm_cfg.mp_potion_key, "")
        run = self.started()                                           # while a run is active: refused, unchanged
        with self.assertRaises(Rejected):
            b.farm_potion({"key": "delete", "pct": 50})
        self.assertFalse(f.save_sp_potion("delete", 50))
        cfg, _ = MS.load(self.store, FSOE)
        self.assertEqual((cfg.hp_potion_key, cfg.hp_potion_pct), ("insert", 40.0))
        f.stop_farm("stopped by user (STOP FARM)"); self.assert_stopped(run, "stopped by user (STOP FARM)")

    def test_v016_m1_the_administrator_account_never_turns_detailed_logs_on(self):
        """0.1.6 D-2 option 1 (review M-1 regression): the account wired AS PRODUCTION DOES (the shell's LV.set_account
        with the administrator's facts - every input Start needs them) leaves a release Start STANDARD by default; the
        user's saved On (Settings, with its consent) makes the next Start detailed and its log line names the consent."""
        from msbot import diagnostics
        from msbot.ui.page_data import PageData
        from tests.test_lab_verification import admin
        self.addCleanup(diagnostics.set_detailed_log, diagnostics.detailed_log())
        LV.set_account(lambda: admin())                                # host.py's wiring (setUp's cleanup clears it)
        self.assertIsNone(LV.verify(HWND, **{k: v for k, v in good().items() if k != "account"}))   # V2 passes with it
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        f.input_blocked = self.s1(inp.LAB_GAME_EXE)
        pd = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        self.assertEqual({k: pd.run_logs()[k] for k in ("on", "why", "setting")},
                         {"on": False, "why": "standard (default)", "setting": None})
        with self.assertLogs("msbot.ui", "INFO") as cm:
            run = self.started()
        self.assertIs(run.kw["detailed"], False); self.assertIs(diagnostics.detailed_log(), False)
        self.assertIn("Smart Patrol run: standard run logs (default)", [r.getMessage() for r in cm.records])
        f.stop_farm("stopped by user (STOP FARM)"); self.assert_stopped(run, "stopped by user (STOP FARM)")
        release.save_detailed(self.store, True)                        # the user's On, with the consent text
        when = json.loads((self.store.root / "config.json").read_text(encoding="utf-8"))[release.DETAILED_KEY]["time"]
        self.assertEqual({k: pd.run_logs()[k] for k in ("on", "why", "setting")},
                         {"on": True, "why": "your setting", "setting": True})
        with self.assertLogs("msbot.ui", "INFO") as cm:
            run = self.started()
        self.assertIs(run.kw["detailed"], True); self.assertIs(diagnostics.detailed_log(), True)
        self.assertIn(f"Smart Patrol run: detailed run logs: on (your setting, consented {when})",
                      [r.getMessage() for r in cm.records])
        f.stop_farm("stopped by user (STOP FARM)"); self.assert_stopped(run, "stopped by user (STOP FARM)")

    def test_b22_a_release_run_at_the_panel_writes_no_image(self):
        """B22 in release, through start_farm with the REAL SmartPatrolRun (its start gate refuses on the synthetic
        scene, no key): the data folder's image files before the Start are only the profile's calibration templates
        (saved by this test's setup: allowed local settings), and after the run they are exactly those; its evidence
        is text."""
        w = self.make(lab=InjectedLab(self.calls, **good())); f = w.farm
        f.input_blocked = self.s1(inp.LAB_GAME_EXE); f.sp_run_factory = None

        def images():
            return sorted(p for p in self.store.root.rglob("*") if p.is_file() and p.suffix.lower() in IMAGES)
        before = images()
        profiles = self.store.profiles_dir
        self.assertTrue(before and all(profiles in p.parents for p in before), [str(p) for p in before])
        f.start_farm()
        run = f.loop
        self.assertIsInstance(run, AR.SmartPatrolRun); self.assertNotIsInstance(run, FakeRun)
        self.assertTrue(pump(lambda: not run.snapshot().running, 20))
        self.assertTrue(pump(lambda: f._sp is None, 5))
        self.assertTrue(run.snapshot().stopped_reason.startswith("start gate: "), run.snapshot().stopped_reason)
        self.assertEqual(self.downs(), [])
        self.assertEqual(images(), before)                            # no image file written by the start or the run
        root = self.store.root / "smart_patrol_runs"
        self.assertIs(run.detailed, False)                             # 0.1.6 D-2: release, no saved choice
        self.assertTrue(list(root.glob("run_*/summary.json")))        # 0.1.6 D-3: the standard run folder
        self.assertTrue(list(root.glob("run_*/events.log")))
        self.assertEqual(list(root.rglob("*.jsonl")), [])
        self.assertTrue(all(p.suffix in (".json", ".jsonl", ".log", ".txt", "") for p in root.rglob("*")
                            if p.is_file()), [p.name for p in root.rglob("*") if p.is_file()])
        self.assertFalse(LV.active())


class TestEndToEnd(_Panel):
    """B19 / B22 through start_farm with the REAL SmartPatrolRun (fake keyboard, guard, R-B8 and lab verification): on
    the synthetic scene the run's registration start gate refuses, the run ends by itself with no key sent, and its
    text-only evidence carries the validated configuration."""

    def test_b19_b22_real_run(self):
        w = self.make(); f = w.farm
        f.sp_run_factory = None
        before = {p for p in self.store.root.rglob("*") if p.is_file()}
        f.start_farm()
        run = f.loop
        self.assertIsInstance(run, AR.SmartPatrolRun); self.assertNotIsInstance(run, FakeRun)
        self.assertTrue(pump(lambda: not run.snapshot().running, 20))
        self.assertTrue(pump(lambda: f._sp is None, 5))
        snap = run.snapshot()
        self.assertTrue(snap.stopped_reason.startswith("start gate: "), snap.stopped_reason)
        self.assertEqual(self.downs(), [])                              # the gate refused: no key-down at all
        self.assertEqual(snap.gate["ok"], False)
        self.assertTrue(pump(lambda: "start gate" in f.labels["Stopped"].text(), 3))
        self.assertIsNone(f.guard); self.assertFalse(self.f12_on()); self.assertTrue(w.engine.monster_search)
        self.assertIn("lab.end", self.calls)
        root = self.store.root / "smart_patrol_runs"
        s = json.loads(next(root.glob("session_*/summary.json")).read_text(encoding="utf-8"))
        want = AC.resolve(self.store, FSOE, AC.RunRequest(), w.settings_model.attack_key,
                          self.guards[-1].keys).as_features()
        self.assertEqual(s["features"], json.loads(json.dumps(want, default=str)))
        for k in ("combat", "potions", "native", "stand_jump_grab", "located_walk"):
            self.assertIs(s["features"][k], True, k)                    # the validated configuration, complete
        self.assertEqual(s["map"], FSOE); self.assertTrue(s["end"].startswith("start gate"))
        new = [p for p in self.store.root.rglob("*") if p.is_file() and p not in before]
        self.assertTrue(new)
        self.assertEqual([p for p in new if p.suffix.lower() in IMAGES], [])       # B22: no image file written
        self.assertTrue(all(p.suffix in (".json", ".jsonl", ".log", ".txt", "") for p in root.rglob("*")
                            if p.is_file()), [p.name for p in root.rglob("*") if p.is_file()])

    def test_b17_the_run_gets_the_panels_safety_heartbeat(self):
        w = self.make(); run = self.started()
        age = run.kw["safety_age"]
        self.assertTrue(pump(lambda: age() is not None and age() < 1.0, 3))
        w.farm.stop_farm()


class TestOverlay(_Panel):
    """B13 at the window: the overlay data of a running Smart Patrol input run, and the overlay's painting."""

    def overlay(self, run, r):
        snap = run.snapshot()
        return self.w._patrol_overlay(r, run, snap), self.w._overlay_picture(r, run, snap)

    def test_b13_patrol_layer_only_at_a_confirmed_registration_and_the_runs_monsters(self):
        from msbot.observation import MonsterObs
        from msbot.smart_patrol.localize import CARRY_MIN_FE
        w = self.make(); run = self.started()
        r = w.worker.latest()
        rect = (12, 72, 214, 212)                                       # a locked minimap rectangle
        r = SimpleNamespace(obs=replace(r.obs, minimap=SimpleNamespace(rect=rect)), image=r.image)
        run.ctl = SimpleNamespace(world=SimpleNamespace(               # the run's world: platforms 0 / 3, rope 2
            segs={0: [(0, 50, 40, 50)], 3: [(20, 30, 60, 30)]}, g={"ropes": [{"i": 2, "x": 30, "top": 30, "bottom": 50},
                                                                             {"i": 5, "x": 70, "top": 0, "bottom": 9}]}))
        box = MonsterObs("Stump", 500.0, 400.0, (490, 380, 510, 400), 0.9, "left")
        with run._status_lock:
            run.status.plan = dict(state="TRAVEL", platform=0, rope=2, direction="up", rope_x=30, goal=3,
                                   marker=(10.0, 20.0), offset=(1, -53), loc="PLATFORM")
            run.status.reg_score = CARRY_MIN_FE - 0.01
            run.status.monsters = dict(map=FSOE, frame=r.obs.frame_id, frame_t=time.monotonic(), status="ok",
                                       boxes=(box,), heights={"Stump": 30})
        patrol, pic = self.overlay(run, r)
        self.assertIsNone(patrol["draw"]); self.assertIn("alignment not confirmed", patrol["text"])
        self.assertEqual(pic.monsters, (box,)); self.assertEqual(pic.source, "rb8")   # the RUN's R-B8 picture
        self.assertTrue(pic.ok); self.assertEqual(pic.frame_id, r.obs.frame_id)
        with run._status_lock:
            run.status.reg_score = CARRY_MIN_FE
        patrol, _ = self.overlay(run, r)
        d = patrol["draw"]
        self.assertTrue(d["floors"] and d["ropes"], d.keys())
        ox, oy = rect[0] + 1, rect[1] - 53                               # the RUN's offset, the geometry layer's rule
        self.assertEqual(d["here"], [(0 + ox, 50 + oy, 40 + ox, 50 + oy)])
        self.assertEqual(d["goal"], [(20 + ox, 30 + oy, 60 + ox, 30 + oy)])
        self.assertEqual(d["rope"], [(30 + ox, 30 + oy, 30 + ox, 50 + oy)])   # only the leg's rope
        self.assertEqual(d["clip"], rect); self.assertEqual(patrol["text"], "Smart Patrol: TRAVEL on platform 0, rope 2, goal 3")
        self.assertEqual(self.rb8s[-1].shown, 0)                        # the overlay never calls presented()
        w.farm.stop_farm()
        self.assertEqual(w._patrol_overlay(r, run, run.snapshot()), {"draw": None, "text": None})   # stopped
        w.farm.mode.setCurrentIndex(w.farm.mode.findData("movement_only"))
        self.assertIsNone(w._patrol_overlay(r, None, None))             # a FarmLoop mode: the edges, as before

    def test_b13_no_farming_edges_with_a_patrol_layer_edges_only_in_the_diagnostic_view(self):
        from msbot.ui.game_overlay import GameOverlay
        from tests.test_game_overlay import FakeU32, obs
        ov = GameOverlay(win32=FakeU32()); self.addCleanup(ov.deleteLater); ov.prepare(); ov.resize(1366, 768)
        edges = []
        ov._paint_edges = lambda p, o: edges.append(1)
        farm = SimpleNamespace(attack_range_px=70, left_bound=20.0, right_bound=90.0, left_bound_y=50.0,
                               right_bound_y=50.0, screen_px_per_minimap_px=15.5)
        st = SimpleNamespace(mode="smart_patrol", running=True, state="FARM", reason="patrol", target="-",
                             stopped_reason="")
        draw = dict(floors=[(10, 80, 60, 80)], ropes=[(30, 80, 30, 120)], here=[(10, 80, 60, 80)], goal=[],
                    rope=[], clip=(5, 70, 160, 185))
        ov.diagnostic = True                                            # the lab's diagnostic view draws edges
        ov.set_data(obs(), farm, st, patrol={"draw": draw, "text": "Smart Patrol: FARM on platform 0"})
        self.assertFalse(ov.grab().toImage().isNull()); self.assertEqual(edges, [])
        ov.set_data(obs(), farm, st, patrol={"draw": None, "text": "Smart Patrol: map alignment not confirmed"})
        ov.grab(); self.assertEqual(edges, [])
        ov.set_data(obs(), farm, SimpleNamespace(**{**st.__dict__, "mode": "movement_only"}))   # FarmLoop
        ov.grab(); self.assertEqual(edges, [1])
        ov.diagnostic = False                                           # the normal view: the HUD only, no edges
        ov.grab(); self.assertEqual(edges, [1])


class TestPageAndBridge(_Panel):
    def test_the_farming_page_settings_and_their_refusal_while_running(self):
        from msbot.ui.command_bridge import CommandBridge, Rejected
        from msbot.ui.page_data import PageData
        w = self.make()
        pd = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        sp = pd.smart_patrol()
        self.assertEqual(sp["minutes"], 5); self.assertEqual(sp["max_minutes"], 300)      # 0.1.6 D-1
        self.assertEqual((sp["min_minutes"], sp["presets"]), (1, [15, 30, 60, 120, 180, 240, 300]))
        self.assertEqual([c["name"] for c in sp["capabilities"]],
                         ["sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk"])
        self.assertTrue(all(c["on"] and c["approved"] for c in sp["capabilities"]))
        self.assertEqual((sp["potion"]["key"], sp["potion"]["pct"], sp["potion"]["map"]), ("delete", 50.0, FSOE))
        self.assertEqual(sp["mp_potions"], "not enabled in this build" if not AC.mp_live() else
                         "Keyboard Mapping's MP potion key, while switched on under Potions and HP potions are on")
        self.assertFalse(sp["running"])
        b = CommandBridge(SimpleNamespace(classic=w), None, lambda r: None)
        b._later = lambda fn, *a: fn(*a)
        b.settings_set({"name": "sp_minutes", "value": 20}); self.assertEqual(w.settings_model.sp_minutes, 20)
        b.settings_set({"name": "sp_minutes", "value": 300}); self.assertEqual(w.settings_model.sp_minutes, 300)
        b.settings_set({"name": "sp_native", "value": False}); self.assertFalse(w.settings_model.sp_native)
        for bad in ({"name": "sp_minutes", "value": 301}, {"name": "sp_minutes", "value": 0},
                    {"name": "sp_minutes", "value": 12.5}, {"name": "sp_minutes", "value": True},
                    {"name": "sp_combat", "value": 1}, {"name": "sp_mp_potions", "value": True}):
            with self.assertRaises(Rejected, msg=bad):
                b.settings_set(bad)
        b.farm_potion({"key": "insert", "pct": 40})
        cfg, _ = MS.load(self.store, FSOE)
        self.assertEqual((cfg.hp_potion_key, cfg.hp_potion_pct, cfg.mp_potion_key), ("insert", 40.0, ""))
        self.assertEqual(pd.smart_patrol()["potion"]["key"], "insert")
        for bad in ({"key": "insert", "pct": 0}, {"key": "insert", "pct": 96}, {"key": "insert", "pct": True},
                    {"key": "nokey", "pct": 40}, {"key": "insert"}, {"key": "insert", "pct": 40, "mp": "end"}):
            with self.assertRaises(Rejected, msg=bad):
                b.farm_potion(bad)
        run = self.started()                                            # while running: every change refused
        self.assertTrue(pd.smart_patrol()["running"])
        for name, v in (("sp_minutes", 10), ("sp_combat", False), ("sp_located_walk", False), ("attack_key", "x")):
            with self.assertRaises(Rejected):
                b.settings_set({"name": name, "value": v})
        with self.assertRaises(Rejected):
            b.farm_potion({"key": "delete", "pct": 50})
        self.assertFalse(w.farm.save_sp_potion("delete", 50))
        from msbot import release                                       # 0.1.6 D-2: the switch is refused too
        for args in ({"on": False}, {"on": True, "consent": release.DETAILED_CONSENT}):
            with self.assertRaises(Rejected) as cm:
                b.settings_diagnostics(args)
            self.assertIn("stop farming first", str(cm.exception))
        self.assertIsNone(release.load_detailed(self.store))            # nothing was saved
        self.assertTrue(pd.run_logs()["running"])
        w.farm.stop_farm(); self.assertFalse(run.snapshot().running)
        self.assertEqual(b.settings_diagnostics({"on": False}), "detailed run logs off saved")
        self.assertIs(release.load_detailed(self.store), False)
        d = pd.run_logs()
        self.assertEqual((d["on"], d["why"], d["setting"], d["running"]),
                         (True, "development checkout", False, False))       # m-4: development ignores a saved Off
        self.assertIs(pd.settings()["run_logs"]["setting"], False)

    def test_k5_the_character_keys_in_the_smart_patrol_section(self):
        """Keyboard Mapping C-5 (spec 4.2 K-5): the Smart Patrol section shows the character's role keys while its
        keys file exists (source "character keys"), refreshed by the file's stamp; an unreadable file names the keys
        file, not the map's settings."""
        from msbot import character_keys as CK
        from msbot.ui.page_data import PageData
        w = self.make()
        pd = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        sp = pd.smart_patrol()["potion"]
        self.assertEqual((sp["key"], sp["attack_key"], sp["source"]), ("delete", "ctrl", "map settings"))
        p = CK.keys_path(self.store.root); p.parent.mkdir(parents=True)
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "z", "hp_potion_key": "x", "hp_potion_pct": 60}')
        sp = pd.smart_patrol()["potion"]
        self.assertEqual((sp["key"], sp["pct"], sp["attack_key"], sp["source"]), ("x", 60.0, "z", "character keys"))
        p.write_bytes(b"{")
        with self.assertLogs("msbot.ui.page_data", "WARNING"):
            sp = pd.smart_patrol()
        self.assertIsNone(sp["potion"])
        self.assertIn("Your character's keys could not be read (CharacterKeysError)", sp["map_refusal"])
        self.assertIn("refuses to start until they can be read", sp["map_refusal"])
        p.unlink()
        self.assertEqual(pd.smart_patrol()["potion"]["source"], "map settings")

    def test_nit1_an_unreadable_keys_file_is_read_once_per_change(self):
        """Review NIT 1: the section keeps its cache key on an unreadable keys file, so the 1 s page tick neither
        re-reads nor re-logs it; a change of the keys file (its stamp) or of the map's settings reads again."""
        from msbot import character_keys as CK
        from msbot.ui.page_data import PageData
        w = self.make()
        pd = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        p = CK.keys_path(self.store.root); p.parent.mkdir(parents=True)
        p.write_bytes(b"{")
        with self.assertLogs("msbot.ui.page_data", "WARNING") as logs:
            first = pd.smart_patrol()
        self.assertEqual(len(logs.records), 1)
        self.assertIsNone(first["potion"])
        self.assertIn("Your character's keys could not be read (CharacterKeysError)", first["map_refusal"])
        no_read = AssertionError("read again")
        with mock.patch.object(CK, "roles_in", side_effect=no_read), \
                mock.patch.object(MS, "load", side_effect=no_read), self.assertNoLogs("msbot.ui.page_data", "WARNING"):
            for _ in range(3):                                          # cached: the same answer, no read, no log
                again = pd.smart_patrol()
                self.assertEqual((again["potion"], again["map_refusal"]), (None, first["map_refusal"]))
        p.write_bytes(b"{{")                                            # still unreadable, but changed: read again
        with mock.patch.object(CK, "roles_in", wraps=CK.roles_in) as read, \
                self.assertLogs("msbot.ui.page_data", "WARNING"):
            self.assertEqual(pd.smart_patrol()["map_refusal"], first["map_refusal"])
        self.assertEqual(read.call_count, 1)
        MS.save(self.store, FSOE, replace(FarmConfig(), hp_potion_key="end"), source="test")   # the map's settings
        with mock.patch.object(CK, "roles_in", wraps=CK.roles_in) as read, \
                self.assertLogs("msbot.ui.page_data", "WARNING"):
            self.assertIsNone(pd.smart_patrol()["potion"])
        self.assertEqual(read.call_count, 1)
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "z", "hp_potion_key": "x", "hp_potion_pct": 60}')
        sp = pd.smart_patrol()                                          # repaired: shown at once
        self.assertEqual((sp["potion"]["key"], sp["potion"]["source"], sp["map_refusal"]),
                         ("x", "character keys", None))

    def test_minor6_unreadable_map_settings_show_a_fallback_state(self):
        from msbot.ui.page_data import PageData
        w = self.make()
        pd = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        with mock.patch.object(MS, "load", side_effect=ValueError("broken farm.json")):
            sp = pd.smart_patrol()                                      # no exception: a fallback state
        self.assertIsNone(sp["potion"]); self.assertIn("could not be read (ValueError)", sp["map_refusal"])
        self.assertEqual(sp["minutes"], 5); self.assertFalse(sp["running"])
        self.assertEqual(pd.smart_patrol()["potion"]["key"], "delete")  # readable again: shown (nothing stale)

    def test_the_status_chips(self):
        from msbot.farm.loop import FarmStatus
        snap = AR.SmartPatrolStatus(mode="smart_patrol", running=True, state="FARM", verified=3, unverified=1,
                                    attacks=7, hp_potions=2, native="DEGRADED: unavailable: no dll", rb8_age_ms=212.4)
        stats = dict(SV.build(False, None, snap, None, ("off", None, None)).stats)
        self.assertEqual(stats, {"Verified level changes": "3", "Unverified": "1", "Attacks": "7", "HP potions": "2",
                                 "Native": "DEGRADED: unavailable: no dll", "R-B8 picture": "212 ms"})
        walk = FarmStatus(mode="movement_only", running=True, attacks=1, pulses=2, turns=3)
        self.assertEqual(dict(SV.build(False, None, walk, None, ("off", None, None)).stats),
                         {"Attacks": "1", "Walks": "2", "Turns": "3"})
        lost = AR.SmartPatrolStatus(mode="smart_patrol", running=False, stopped_reason="LAB VERIFICATION LOST (x)")
        self.assertEqual(SV.build(False, None, lost, None, ("off", None, None)).tone, SV.BAD)


class TestCharacterKeysAtStart(_Panel):
    """Keyboard Mapping C-5 (spec 4.2 K-2..K-4; re-check items 1, 3, 4, 5): the Smart Patrol Start resolves the
    character's keys file at use. A save then an immediate Start (no reopen) runs on the new keys and its guard releases
    them, a swap of the attack and HP keys included; an unreadable keys file refuses the Start before anything is built,
    with the user text only (the parser's detail goes to the log)."""

    def save_keys(self, attack, hp, pct=50, base=0):
        from pathlib import Path
        from msbot import character_keys as CK
        from msbot.ui import keys_commands as KC
        (Path(self.store.root) / "character").mkdir(exist_ok=True)              # a character profile (CP.enabled)
        lay, cat = CK.layout(), CK.catalog()
        a = dict(target="character", layout=lay.version, catalog=cat.version, base_rev=base, attack_key=attack,
                 hp_potion_key=hp, hp_potion_pct=pct, items=[0] * len(lay.codes))
        out = json.loads(KC.KeysCommands(SimpleNamespace(controller=self.w, push=lambda ch, p: None)).keys_save(a))
        self.assertEqual(out["outcome"], "verified", out)

    def test_a_save_then_an_immediate_start_runs_on_the_new_keys(self):
        w = self.make()                                                         # FSoE saved: attack ctrl, HP delete
        for base, (attack, hp) in enumerate((("z", "x"), ("x", "z"))):          # then the two keys swapped
            self.save_keys(attack, hp, base=base)
            run = self.started()
            r, g = run.resolved, self.guards[-1]
            self.assertEqual((r.attack_key, r.farm_cfg.key_attack, r.farm_cfg.hp_potion_key), (attack, attack, hp))
            self.assertTrue(r.combat and r.hp_potions, r.notes)
            self.assertTrue({attack, hp} | set(r.session_keys) <= set(g.keys), (g.keys, r.session_keys))
            self.assertEqual(w.farm.cfg.key_attack, attack)                      # K-4: the values the Start validated
            self.assertEqual(w.settings_model.attack_key, "ctrl")               # the combo is not the source
            self.assertEqual(MS.load(self.store, FSOE)[0].key_attack, "ctrl")   # the map's own file: inactive, kept
            w.farm.stop_farm(); self.assertFalse(run.snapshot().running)

    def test_an_unreadable_keys_file_refuses_the_start_before_anything_is_built(self):
        from msbot import character_keys as CK
        w = self.make()
        p = CK.keys_path(self.store.root); p.parent.mkdir(parents=True)
        for raw in (b'{"schema": 1, "rev": "two", "attack_key": "z"}', b"not json", b'{"schema": 2, "rev": 1}'):
            p.write_bytes(raw); self.calls.clear()
            with self.assertLogs("msbot.ui", "ERROR") as logs:
                w.farm.start_farm()                                             # K-4: every Start refuses at once
            self.nothing_built()
            self.assertEqual(self.warned.call_args[0][0], CK.USER_TEXT)
            self.assertNotIn("lab.begin", self.calls); self.assertNotIn("confirm", self.calls)
            self.assertIn("character keys unreadable", " ".join(logs.output))
        with mock.patch.object(w.farm, "_current_cfg", lambda fallback=False: w.farm.window_cfg().validate()):
            self.calls.clear()
            with self.assertLogs("msbot.ui", "ERROR"):
                w.farm.start_farm()                                             # K-3: _sp_resolve's own handler
        self.nothing_built()
        self.assertIn(f"{CK.USER_TEXT}. No input is sent.", self.warned.call_args[0][0])
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "ctrl", "hp_potion_key": "delete", "hp_potion_pct": 50}')
        self.restart()                                                          # readable again: it starts


class TestShellAccountWiring(unittest.TestCase):
    def tearDown(self):
        LV.set_account(None)

    def test_the_shell_passes_its_account_facts_to_the_lab_verification(self):
        from msbot.ui.shell import host as H
        facts = mock.Mock(return_value="facts")
        H.ReactShell._wire_lab_account(SimpleNamespace(account=SimpleNamespace(service=SimpleNamespace(facts=facts))))
        self.assertIs(LV._account, facts)
        H.ReactShell._wire_lab_account(SimpleNamespace(account=None))  # no account: every start refused
        self.assertIsNone(LV._account)
        self.assertIn("no account", LV.verify(HWND, **{k: v for k, v in good().items() if k != "account"}))


if __name__ == "__main__":
    unittest.main()
