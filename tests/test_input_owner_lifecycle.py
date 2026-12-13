"""I2 (2026-12-01): input-ownership LIFECYCLE through the real input path of the session tool and the farm loop.
Every OS effect is mocked - nothing is ever sent: the real Win32Keyboard class with SendInput replaced by a recorder and
an input-owner name of its own (never the session-wide one); the tool's gates mocked open (S1, typed confirmation, F12
hotkey); a replayed real frame as the source. Checked: the tool holds input ownership from its gate on, and releases it
- and every key - after a normal end, an E-stop, an exception inside the session and an exception in the tool's loop;
the farm loop releases it on stop (a latched loop keeps it until Stop - the accepted fail-closed behaviour)."""
import contextlib
import json
import os
import sys
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

import cv2

sys.path.insert(0, str(Path(__file__).parent))

from msbot import capture as C  # noqa: E402
from msbot.farm import input as I  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import EmergencyStop, InputEngine, InputOwner, Win32Keyboard  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "real" / "marker_reference"


def owner_free(name):
    """True when nobody holds the owner `name` (probe: acquire and release at once)."""
    p = InputOwner(name)
    if p.acquire():
        p.release(); return True
    return False


class Recorder:
    def __init__(self):
        self.events = []

    def __call__(self, key, up):
        self.events.append(("up" if up else "down", key))

    def left_down(self):
        down = set()
        for ev, k in self.events:
            (down.add if ev == "down" else down.discard)(k)
        return down


class Monsters:
    """R-B8 stand-in for combat on the mocked input path: one monster on the character's level, 0.3 s old pictures."""
    fatal, _thread = None, None

    def start(self, get_frame, get_map_id, **k):
        self.get_frame = get_frame

    def latest(self):
        from msbot.observation import MonsterObs
        from rb8.diagnostics import Result
        got = self.get_frame()
        return None if got is None else Result(got[1], time.monotonic(), "104040001", "ok", 27,
                                               (MonsterObs("Pig", 420.0, 420.0, (400, 390, 440, 420), 1.0, "left"),),
                                               {}, 280.0, frame_t=time.monotonic() - 0.3)

    def presented(self, *a):
        pass

    def native_status(self):
        return {"state": "not requested"}

    def stop(self):
        pass


@unittest.skipUnless(sys.platform == "win32" and (FIX / "labels.json").exists(), "Win32 + fixture")
class TestToolOwnershipLifecycle(unittest.TestCase):
    def run_tool(self, seconds=8.0, event=None, guard_starts=True, guard_dies=False, real_guard=None, argv=(),
                 rb8_diag=None, real_window=False, env_extra=None, patches=(), keyboards=None):
        """event: None | 'estop' | 'tick_error' | 'loop_error' - fired at the first moment a key is HELD (so the stop
        path really has a key to release); fired = whether that moment came.
        guard_starts / guard_dies: the recorded key-release guard refuses to start / disappears while a key is held.
        real_guard: a factory (keys, log) used instead of the recorded stand-in.
        argv / rb8_diag: more tool options and an R-B8 stand-in (the prepared --combat interface).
        real_window: no injected source - the tool takes the 'real game window' path (the window is replaced by the
        same recorded frame); env_extra / patches: e.g. a lab batch session and its authorization checks.
        keyboards: the real keyboards expected (default: 1 when the guard starts, else 0)."""
        from tools import smart_patrol_session as T
        name = "Local\\MSFarmBot.I2Lifecycle." + uuid.uuid4().hex
        rec = Recorder(); made = []; stops = []; guards = []
        img = cv2.imread(str(FIX / json.loads((FIX / "labels.json").read_text())["stall_frame"]["file"]))
        n = [0]; during = []; fired = []

        class Guard:                                             # the key-release guard, recorded: no process is started
            def __init__(self, keys, log):
                self.keys, self.calls, self.gone = list(keys), [], guard_dies; guards.append(self)

            def start(self):                                     # (event, key events so far, keys down, owner held)
                self.calls.append(("start", len(rec.events), sorted(rec.left_down()), not owner_free(name)))
                return guard_starts

            def alive(self):
                return not (self.gone and rec.left_down())       # 'dies' at the first moment a key is held

            def disarm(self):
                self.calls.append(("disarm", len(rec.events), sorted(rec.left_down()), not owner_free(name)))
                return True

            def status(self):
                return {"state": "disarmed" if self.calls and self.calls[-1][0] == "disarm" else "armed"}

        def keyboard(*a, **k):                                   # the REAL class; SendInput replaced; own owner name
            kb = Win32Keyboard(authorize=lambda: True, owner=InputOwner(name)); kb._send = rec; made.append(kb)
            return kb

        class Stop(EmergencyStop):
            def __init__(self):
                super().__init__(); stops.append(self)

            def start_hotkey(self, *a, **k):                     # no OS hotkey in a test
                pass

            def stop_hotkey(self, *a, **k):
                pass

        def grab():
            n[0] += 1
            if n[0] > 8:                                         # after the tool's 8 registration frames (its gate)
                during.append(not owner_free(name))
            if event in ("loop_error", "estop") and not fired and rec.left_down():
                fired.append(sorted(rec.left_down()))
                if event == "loop_error":
                    raise RuntimeError("capture failed (test)")
                stops[-1].trigger("I2 test E-stop")
            s0, d0 = C.check_image(img)
            return C.Frame(img, s0, d0, time.monotonic(), n[0], True, "replay")
        src = types.SimpleNamespace(grab=grab, hwnd=1, api=types.SimpleNamespace(is_foreground=lambda h: True))
        from msbot.smart_patrol import controller as CTL
        real_tick, calls = CTL.Controller.tick, [0]

        def tick(self_, *a, **k):
            calls[0] += 1
            if event == "tick_error" and (fired or rec.left_down()):
                fired.append(sorted(rec.left_down())) if not fired else None
                raise ValueError("controller failure (test)")
            return real_tick(self_, *a, **k)
        env = {k: v for k, v in os.environ.items() if k != "MSBOT_LAB_BATCH"}
        env.update(env_extra or {})
        err = None
        with contextlib.ExitStack() as stack:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            for p in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(I, "Win32Keyboard", keyboard),
                      mock.patch.object(I, "EmergencyStop", Stop),
                      mock.patch.object(I, "authorized_foreground", lambda h: True),
                      mock.patch.object(T, "gate_input", lambda *a, **k: None),
                      mock.patch.object(T, "release_guard", real_guard or Guard),
                      mock.patch.object(CTL.Controller, "tick", tick),
                      mock.patch("msbot.capture.WindowSource", lambda *a, **k: src)) + tuple(patches):
                stack.enter_context(p)
            try:
                T.main(["--map", "104040001", "--seconds", str(seconds), "--runs-dir", tmp] + list(argv),
                       source=None if real_window else src, confirm=lambda: self.fail("the gate is mocked"),
                       rb8_diag=rb8_diag)
            except Exception as e:                               # the loop's own exception propagates after finally
                err = e
            summ = [json.loads(p.read_text()) for p in Path(tmp).glob("session_*/summary.json")]
        self.assertEqual(len(made), (1 if guard_starts else 0) if keyboards is None else keyboards)   # one real
        #                                                          keyboard, created at the gate
        return dict(name=name, rec=rec, during=during, err=err, summary=summ[0] if summ else None, fired=fired,
                    guards=guards)

    def check_released(self, r):
        self.assertTrue(r["during"], "no ownership probe during the run")
        self.assertTrue(all(r["during"]), "input ownership was not held during the run")   # owned from the gate on
        self.assertTrue(owner_free(r["name"]), "input ownership still held after the tool ended")
        self.assertEqual(r["rec"].left_down(), set(), "a key was left down")
        self.check_guard(r)

    def check_guard(self, r):
        """ONE guard per input session: armed before any key event and before input ownership is taken; told the stop
        was clean only after every key is up - on every way the session can end inside the process."""
        from tools.lab_batch import bot_keys
        self.assertEqual(len(r["guards"]), 1)
        g = r["guards"][0]
        self.assertEqual(g.keys, r.get("release") or bot_keys())  # the same key list the batch supervisor releases
        self.assertEqual([c[0] for c in g.calls], ["start", "disarm"])
        self.assertEqual(g.calls[0][1:], (0, [], False))         # started: no key event yet, nothing held, not yet owner
        self.assertEqual(g.calls[1][2], [])                      # disarmed: nothing is down any more
        self.assertGreater(g.calls[1][1], 0)                     # ... after keys really were pressed and released

    def test_normal_end_releases_ownership_and_keys(self):
        r = self.run_tool(seconds=4.0)
        self.assertIsNone(r["err"]); self.check_released(r)
        self.assertTrue(r["summary"]["live"])                    # the input path really ran (mocked OS)

    def test_estop_with_a_key_held_releases_ownership_and_keys(self):
        r = self.run_tool(event="estop")
        self.assertTrue(r["fired"], "no key was ever held"); self.assertIsNone(r["err"]); self.check_released(r)
        self.assertIn("emergency stop", r["summary"]["end"])

    def test_exception_inside_the_session_with_a_key_held_releases_ownership_and_keys(self):
        r = self.run_tool(event="tick_error")
        self.assertTrue(r["fired"], "no key was ever held"); self.assertIsNone(r["err"]); self.check_released(r)
        self.assertIn("error: ValueError", r["summary"]["end"])

    def test_exception_in_the_tool_loop_with_a_key_held_releases_ownership_and_keys(self):
        r = self.run_tool(event="loop_error")
        self.assertTrue(r["fired"], "no key was ever held"); self.assertIsInstance(r["err"], RuntimeError)
        self.check_released(r)

    def test_no_input_without_a_running_key_release_guard(self):
        """Fail closed: a guard that does not start means a DRY run - no keyboard is created, no key event exists."""
        r = self.run_tool(seconds=2.0, guard_starts=False)
        self.assertIsNone(r["err"]); self.assertFalse(r["summary"]["live"])
        self.assertIn("key-release guard is not running", r["summary"]["gate"])
        self.assertEqual(r["rec"].events, []); self.assertTrue(owner_free(r["name"]))
        self.assertEqual([c[0] for c in r["guards"][0].calls], ["start", "disarm"])

    def test_the_real_guard_process_is_armed_and_disarmed_by_a_session(self):
        """The REAL guard process (record-only: it can send nothing) around the mocked-live session: it is started by
        the tool, watches this process, and leaves on the clean stop without releasing anything."""
        from msbot.farm import release_guard as RG
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        rec, made = Path(tmp.name) / "released.jsonl", []

        def factory(keys, log):
            g = RG.ReleaseGuard(keys, log=Path(tmp.name) / "guard.jsonl", record=str(rec)); made.append(g)
            return g

        r = self.run_tool(seconds=3.0, real_guard=factory)
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"])
        self.assertEqual(r["rec"].left_down(), set()); self.assertTrue(owner_free(r["name"]))
        g, = made
        self.assertEqual((g.state, g.pid, g.alive()), ("disarmed", os.getpid(), False))
        self.assertEqual(r["summary"]["release_guard"]["state"], "disarmed")
        self.assertIsNotNone(r["summary"]["release_guard"]["guard_pid"])
        self.assertFalse(rec.exists())                           # a clean stop: the guard released nothing
        events = [json.loads(x)["event"] for x in (Path(tmp.name) / "guard.jsonl").read_text().splitlines()]
        self.assertEqual(events, ["armed", "disarmed"])

    def test_a_combat_session_on_the_input_path_has_the_same_lifecycle(self):
        """The --combat interface on injected frames on the mocked input path: the guard releases every key the session
        can press, and input ownership and every key are released at the end, exactly as in a movement-only session."""
        r = self.run_tool(seconds=4.0, argv=["--rb8-log", "--combat"], rb8_diag=Monsters())
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertTrue(f["combat"]); self.assertIn("ctrl", f["session_keys"])
        self.assertTrue(set(f["session_keys"]) <= set(r["guards"][0].keys))   # the guard covers every key it may press

    # ---- the REAL-window path of a lab batch session (2026-12-03): constants AND the capability's own authorization
    BATCH_LIST = ["alt", "ctrl", "delete", "down", "left", "right", "up"]   # the runner's list: it covers 'delete'

    def batch_session(self, approved=False, capability=lambda *a: None, seconds=4.0, argv=("--rb8-log", "--combat")):
        """as the batch starts it: with the runner's --release-keys (review MAJOR-1: a batch session needs it)."""
        from dataclasses import replace
        from msbot.farm.config import FarmConfig
        from tools import smart_patrol_session as T
        hp_only = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0)   # as saved for the lab (HP only)
        patches = [mock.patch.object(T, "batch_authorization", lambda *a: None),     # the input grant: valid
                   mock.patch.object(T, "batch_capability", capability),
                   mock.patch.object(T, "COMBAT_LIVE_APPROVED", approved),           # the switches, set explicitly
                   mock.patch.object(T, "POTIONS_LIVE_APPROVED", approved),
                   mock.patch.object(T, "NATIVE_LIVE_APPROVED", approved),
                   mock.patch("msbot.map_settings.load", return_value=(hp_only, "map settings"))]
        r = self.run_tool(seconds=seconds, argv=list(argv) + ["--release-keys", ",".join(self.BATCH_LIST)],
                          rb8_diag=Monsters(), real_window=True, env_extra={"MSBOT_LAB_BATCH": "1"}, patches=patches)
        r["release"] = list(self.BATCH_LIST)                     # what the guard must get (check_guard)
        return r

    def attack_keys_sent(self, r):
        return [k for e, k in r["rec"].events if e == "down" and k == "ctrl"]

    def test_on_the_real_window_combat_stays_off_while_not_approved_even_with_the_grant(self):
        r = self.batch_session(approved=False)                    # the grant covers combat; the constant is False
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertFalse(f["combat"]); self.assertTrue(any("D58" in n for n in f["notes"]))
        self.assertNotIn("ctrl", f["session_keys"]); self.assertEqual(self.attack_keys_sent(r), [])

    def test_an_input_grant_without_the_capability_never_brings_combat(self):
        r = self.batch_session(approved=True, capability=lambda *a: "the lab grant does not cover combat")
        self.assertIsNone(r["err"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertFalse(f["combat"]); self.assertTrue(any("does not cover combat" in n for n in f["notes"]))
        self.assertEqual(self.attack_keys_sent(r), [])

    def test_with_both_approvals_the_capability_runs_with_the_same_lifecycle(self):
        seen = []
        r = self.batch_session(approved=True, capability=lambda *a: seen.append(a))
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertTrue(f["combat"]); self.assertTrue(set(f["session_keys"]) <= set(r["guards"][0].keys))
        self.assertGreaterEqual(len(seen), 2)                    # at the start AND re-checked while it ran
        self.assertTrue(all(a[0] == "combat" for a in seen))

    def test_each_capability_needs_its_own_authorization_in_main(self):
        """Review S4: the wiring in main() for potions and native too - each is turned on or off by ITS OWN
        authorization, independently of the others (all three switches approved)."""
        every = ("--rb8-log", "--rb8-native", "--combat", "--potions")
        r = self.batch_session(approved=True, argv=every)
        self.assertIsNone(r["err"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertEqual((f["combat"], f["potions"], f["native"]), (True, True, True))
        self.assertIn("delete", f["session_keys"]); self.assertTrue(set(f["session_keys"]) <= set(r["guards"][0].keys))
        only_combat = lambda cap, *a: None if cap == "combat" else f"the lab grant does not cover {cap}"   # noqa: E731
        r = self.batch_session(approved=True, argv=every, capability=only_combat)
        self.assertIsNone(r["err"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertEqual((f["combat"], f["potions"], f["native"]), (True, False, False))
        self.assertTrue(any("does not cover potions" in n for n in f["notes"]))
        self.assertTrue(any("does not cover native" in n for n in f["notes"]))
        self.assertNotIn("delete", f["session_keys"])
        self.assertFalse([k for e, k in r["rec"].events if e == "down" and k == "delete"])

    def test_jump_attacks_on_the_real_window_need_the_constant_and_an_authorization_naming_them(self):
        """0.1.6 C3: --jump-attack in a lab batch session with combat approved and authorized: off while
        JUMP_ATTACK_LIVE_APPROVED is False, AND with it True while no authorization names 'jump_attack' (no lab grant
        can); the session is the combat session. With a (test-only) naming authorization they are set up, re-checked
        every second like every capability in use, and the guard covers every key they press."""
        from msbot.smart_patrol import jump_attack as JA
        argv = ("--rb8-log", "--combat", "--jump-attack", "in_place,advance,retreat")
        def today(cap, *a):                                      # what today's lab grants can answer
            return None if cap in ("combat", "potions", "native") else f"the lab grant does not cover {cap}"
        for value, why in ((False, "JUMP_ATTACK_LIVE_APPROVED is False"),
                           (True, "no run authorization names 'jump_attack': the lab grant does not cover jump_attack")):
            with self.subTest(live=value), mock.patch.object(JA, "JUMP_ATTACK_LIVE_APPROVED", value):
                r = self.batch_session(approved=True, capability=today, argv=argv)
                self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"]); self.check_released(r)
                f = r["summary"]["features"]
                self.assertTrue(f["combat"]); self.assertEqual(f["jump_attack"], [])
                self.assertEqual(f["jump_attack_requested"], ["in_place", "advance", "retreat"])
                self.assertIs(f["jump_attack_live_approved"], value)
                self.assertTrue(any(n.startswith("jump attacks off") and why in n for n in f["notes"]), f["notes"])
        seen = []
        with mock.patch.object(JA, "JUMP_ATTACK_LIVE_APPROVED", True):
            r = self.batch_session(approved=True, capability=lambda *a: seen.append(a), argv=argv)
        self.assertIsNone(r["err"]); self.check_released(r)
        f = r["summary"]["features"]
        self.assertEqual(f["jump_attack"], ["in_place", "advance", "retreat"])
        self.assertTrue({"alt", "ctrl", "left", "right"} <= set(f["session_keys"]) <= set(r["guards"][0].keys))
        self.assertGreaterEqual(sum(1 for a in seen if a[0] == "jump_attack"), 2)   # at the start AND re-checked

    def test_a_capability_withdrawn_while_running_stops_the_session(self):
        calls = [0]

        def capability(*a):
            calls[0] += 1
            return None if calls[0] <= 2 else "the lab grant does not cover combat"
        r = self.batch_session(approved=True, capability=capability, seconds=8.0)
        self.assertIsNone(r["err"])
        self.assertEqual(r["summary"]["end"], "lab authorization ended (combat: the lab grant does not cover combat)")
        self.assertLess(r["summary"]["seconds"], 7.0)
        self.assertEqual(r["rec"].left_down(), set()); self.assertTrue(owner_free(r["name"]))   # (it may end before
        self.assertEqual([c[0] for c in r["guards"][0].calls], ["start", "disarm"])              # any key was pressed)

    def test_a_lost_guard_ends_the_session_with_every_key_released(self):
        r = self.run_tool(guard_dies=True)
        self.assertIsNone(r["err"]); self.assertEqual(r["summary"]["end"], "key-release guard lost")
        self.assertTrue(any(e == "down" for e, _ in r["rec"].events), "no key was ever held")
        self.assertEqual(r["rec"].left_down(), set()); self.assertTrue(owner_free(r["name"]))
        self.assertEqual(r["summary"]["release_guard"], {"state": "disarmed"})

    # ---- 0.1.6 C2, pre-flip item 1: a lab batch session's release list. The two C2 constants are PATCHED True here
    # only, with a run authorization that names "skill" / "mp_potions" (tests only: none exists); the character's
    # skill (Lucky Seven on 'a') and MP potion ('end') come from stand-ins. Nothing real is pressed (mocked OS).
    MOVE = ["alt", "ctrl", "down", "left", "right", "up"]                 # the executor's keys (always released)

    def c2_batch_session(self, release=None, lab_list=(), seconds=3.0, batch=True, real_gate=False, keyboards=None):
        """release: the batch's --release-keys (None: not given - a lab batch session is then refused input at the
        gate, review MAJOR-1; a console session resolves its own list through session_keys.release_keys_lab, which
        returns lab_list here). batch: a lab batch session on the real game window; False: the operator's console
        session on injected frames (no supervisor; there the C2 constants alone decide, c2_extras). real_gate: the
        session's REAL input gate (self.real_gate) instead of run_tool's open one. -> (run result, release_keys_lab
        mock)."""
        from dataclasses import replace
        from msbot.farm.config import FarmConfig
        from msbot.smart_patrol import skill as SKILL
        from tools import smart_patrol_session as T
        spec = SKILL.SkillSpec("a", "skill_4001344", "Lucky Seven", 290, "about 290 px (estimate)", 0.85, 8)
        hp_only = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0)   # as saved for the lab (HP only)
        lab = mock.MagicMock(return_value=list(lab_list))
        patches = [mock.patch.object(T, "batch_authorization", lambda *a: None),      # the input grant: valid
                   mock.patch.object(T, "batch_capability", lambda *a: None),         # names every capability (test)
                   mock.patch.object(T, "COMBAT_LIVE_APPROVED", True),
                   mock.patch.object(T, "POTIONS_LIVE_APPROVED", True),
                   mock.patch.object(SKILL, "SKILL_ATTACK_LIVE_APPROVED", True),
                   mock.patch.object(SKILL, "MP_POTION_LIVE_APPROVED", True),
                   mock.patch.object(SKILL, "resolve_skill", lambda root: (spec, None)),
                   mock.patch.object(SKILL, "resolve_mp_potion", lambda root: ("end", None)),
                   mock.patch.object(SKILL, "mp_switched_on", lambda root: True),     # 0.1.6: the MP switch on
                   mock.patch.object(SKILL, "mp_level", lambda root: None),           # P2: no character level (never
                   #                                                                     a real data_lab file)
                   mock.patch("msbot.map_settings.load", return_value=(hp_only, "map settings")),
                   mock.patch("msbot.smart_patrol.session_keys.release_keys_lab", lab)]
        argv = ["--rb8-log", "--combat", "--potions"] + ([] if release is None else ["--release-keys", ",".join(release)])
        if real_gate:                                            # the REAL gate, entered last; it needs --input
            argv.append("--input"); patches.append(self.real_gate())
        return self.run_tool(seconds=seconds, argv=argv, rb8_diag=Monsters(), real_window=batch,
                             env_extra={"MSBOT_LAB_BATCH": "1"} if batch else None, patches=patches,
                             keyboards=keyboards), lab

    def check_c2(self, r, guard, skill_on, mp_on):
        """the guard got exactly `guard`; the skill / MP potion are on exactly as asked, and when off they are named
        and their key is neither a session key nor ever pressed; every session key is in the guard's list."""
        self.assertIsNone(r["err"]); self.assertTrue(r["summary"]["live"])
        self.assertEqual(r["rec"].left_down(), set()); self.assertTrue(owner_free(r["name"]))
        g, = r["guards"]
        self.assertEqual(g.keys, guard); self.assertEqual([c[0] for c in g.calls], ["start", "disarm"])
        f = r["summary"]["features"]
        self.assertTrue(f["combat"] and f["potions"], f["notes"])          # combat / HP potions themselves stay on
        self.assertEqual(f["release_keys"], guard)
        self.assertTrue(set(f["session_keys"]) <= set(guard), (f["session_keys"], guard))
        downs = {k for e, k in r["rec"].events if e == "down"}
        self.assertTrue(downs <= set(guard), (downs, guard))               # nothing pressed outside the guard's list
        for key, on, cap, off in (("a", skill_on, "skill", "combat skill off"), ("end", mp_on, "mp_potions",
                                                                                 "MP potions off")):
            with self.subTest(key=key):
                self.assertEqual(key in f["session_keys"], on); self.assertEqual(cap in f["c2_in_use"], on)
                if not on:
                    self.assertNotIn(key, downs)
                    self.assertTrue(any(n.startswith(off) and "would not release" in n for n in f["notes"]), f["notes"])
        self.assertEqual(f["skill"] is not None, skill_on)

    def test_c2_the_batch_list_is_used_unchanged_and_never_re_read(self):
        given = self.MOVE + ["a", "delete", "end"]
        r, lab = self.c2_batch_session(release=given)
        self.check_c2(r, sorted(given), skill_on=True, mp_on=True)
        lab.assert_not_called()                                            # the data folder is never read for it

    def test_c2_a_key_missing_from_the_batch_list_switches_that_feature_off(self):
        r, lab = self.c2_batch_session(release=self.MOVE + ["delete"])     # resolved before 'a' / 'end' existed
        self.check_c2(r, sorted(self.MOVE + ["delete"]), skill_on=False, mp_on=False)
        lab.assert_not_called()
        r, _ = self.c2_batch_session(release=self.MOVE + ["delete", "end"])   # one by one: the skill alone off
        self.check_c2(r, sorted(self.MOVE + ["delete", "end"]), skill_on=False, mp_on=True)

    def real_gate(self):
        """the REAL input gate (smart_patrol_session.gate_input) instead of run_tool's open one: the environment is the
        session's own; only the batch's proof, the S1 window check, the registration and the typed YES are given as
        passed."""
        from tools import smart_patrol_session as T
        gate = T.gate_input
        return mock.patch.object(T, "gate_input", lambda args, hwnd, offset_ok, confirm: gate(
            args, hwnd, True, lambda: "YES", lambda h: None, None, lambda *a: None, False))

    def test_c2_a_lab_batch_session_without_the_batch_list_gets_no_game_input(self):
        """review MAJOR-1, fail closed: a lab batch session without --release-keys is refused at the REAL gate (its
        supervisor releases only the batch's list, so a list of the session's own could hold a key nobody releases at
        the end): no keyboard, no key event, no key-release guard, input ownership free. With the list, the same gate
        passes (the control)."""
        r, _ = self.c2_batch_session(lab_list=["a", "delete", "end"], real_gate=True, keyboards=0)
        self.assertIsNone(r["err"]); self.assertFalse(r["summary"]["live"])
        self.assertIn("no batch release list", r["summary"]["gate"])
        self.assertEqual(r["rec"].events, []); self.assertEqual(r["guards"], []); self.assertTrue(owner_free(r["name"]))
        given = self.MOVE + ["a", "delete", "end"]
        r, lab = self.c2_batch_session(release=given, real_gate=True)
        self.check_c2(r, sorted(given), skill_on=True, mp_on=True)
        lab.assert_not_called()

    def test_c2_a_console_session_without_the_list_resolves_its_own_once_as_before(self):
        """FALLBACK, console sessions only (no batch supervisor): no list given - the session resolves its own full list
        exactly as at 04b1828 (tools.lab_batch.bot_keys(): the executor's keys + session_keys.release_keys_lab on the
        data folder), ONCE, and the C2 keys stay fail closed against it."""
        from msbot.smart_patrol.executor import ExecConfig
        from tools import smart_patrol_session as T
        r, lab = self.c2_batch_session(lab_list=["a", "delete", "end"], batch=False)
        self.check_c2(r, sorted(set(self.MOVE) | {"a", "delete", "end"}), skill_on=True, mp_on=True)
        self.assertEqual(lab.call_count, 1)
        (root, x), _ = lab.call_args
        self.assertEqual((root, x), (T.ROOT / "data_lab", ExecConfig()))
        r, lab = self.c2_batch_session(lab_list=["delete"], batch=False)  # the files give neither C2 key
        self.check_c2(r, sorted(set(self.MOVE) | {"delete"}), skill_on=False, mp_on=False)
        self.assertEqual(lab.call_count, 1)

    def test_c2_the_release_keys_option_is_checked_whole(self):
        """every key releasable, and (review MINOR-1) every executor key in it: the guard's list = the supervisor's."""
        import io
        from tools import smart_patrol_session as T
        self.assertIsNone(T.parse([]).release_keys)
        full = ",".join(self.MOVE + ["a", "end"])
        self.assertEqual(T.parse(["--release-keys", full]).release_keys, self.MOVE + ["a", "end"])
        for bad in ("alt,nonsense", "", ",", full + ",nonsense"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                T.parse(["--release-keys", bad])
        for missing in ("ctrl", "up", "alt"):
            short = ",".join(k for k in self.MOVE + ["a", "end"] if k != missing)
            err = io.StringIO()
            with self.subTest(missing=missing), self.assertRaises(SystemExit), mock.patch("sys.stderr", err):
                T.parse(["--release-keys", short])
            self.assertIn(f"the executor's keys are missing ({missing})", err.getvalue())
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            T.parse(["--release-keys", "a,end"])                       # no executor key at all


@unittest.skipUnless(sys.platform == "win32", "Win32 mutex")
class TestFarmLoopOwnershipLifecycle(unittest.TestCase):
    def loop(self):
        from msbot.farm.loop import FarmLoop
        name = "Local\\MSFarmBot.I2Farm." + uuid.uuid4().hex; rec = Recorder()
        kb = Win32Keyboard(authorize=lambda: True, owner=InputOwner(name)); kb._send = rec
        es = EmergencyStop(); eng = InputEngine(kb, lambda: True, es)
        return name, rec, eng, FarmLoop(lambda: None, FarmConfig(), engine=eng, estop=es)

    def test_stop_releases_ownership(self):
        name, rec, eng, loop = self.loop()
        self.assertTrue(eng.pulse("left", 0.01).sent); self.assertFalse(owner_free(name))
        loop.stop("test"); self.assertTrue(owner_free(name)); self.assertEqual(rec.left_down(), set())

    def test_a_latched_loop_keeps_ownership_until_stop(self):
        name, rec, eng, loop = self.loop()
        self.assertTrue(eng.hold("right", 0.5).sent)
        loop._latch("test latch")                                  # keys released, ownership kept (fail closed)
        self.assertEqual(rec.left_down(), set()); self.assertFalse(owner_free(name))
        loop.stop("test"); self.assertTrue(owner_free(name))


if __name__ == "__main__":
    unittest.main()
