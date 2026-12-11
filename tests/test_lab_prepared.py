"""Lab tooling prepared for end-to-end validation (2026-12-03) - OFFLINE: recorded lab video or recorded frames in, a
recording keyboard out. No game, no input, no grant.

- Effective key configuration (msbot/smart_patrol/session_keys.py): what a session can press, the release list of the
  key-release guard and the batch supervisor (one function), and the consistency checks between the executor's and
  the farm configuration.
- The prepared interfaces of the lab session tool, --combat and --potions: they work on injected frames only; on the
  real game window they need their *_LIVE_APPROVED switch (approved 2026-12-03) AND the run's own authorization.
- The per-component profile every session writes (msbot/stage_profile.py) and the after-the-fact session checks
  (msbot/smart_patrol/session_checks.py).
The tool's input lifecycle with combat (key-release guard, input ownership, keys released) is tested in
tests/test_input_owner_lifecycle.py with the same mocked keyboard as its movement-only tests."""
import json
import os
import shutil
import tempfile
import threading
import time
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from msbot import capture as C
from msbot.farm.config import FarmConfig
from msbot.observation import MonsterObs
from msbot.smart_patrol import session_checks as SC
from msbot.smart_patrol import session_keys as SK
from msbot.smart_patrol.executor import ExecConfig
from msbot.stage_profile import StageProfiler
from rb8.diagnostics import DEFAULT_CATALOG, Result
from tests import integration_rehearsal as R
from tools import lab_batch as B
from tools import smart_patrol_session as T

HHG2_VIDEO = R.VIDEOS / R.RECORDINGS[R.HHG2][0]
CATALOG = Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG))
HAVE_VIDEO = HHG2_VIDEO.exists() and CATALOG.exists() and (T.ROOT / "data_lab" / "profiles").exists()
POT = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end", mp_potion_pct=20.0)


# ---------------------------------------------------------------------------------------------- effective keys
class TestSessionKeys(unittest.TestCase):
    def test_what_each_configuration_can_press(self):
        x = ExecConfig()
        self.assertEqual(SK.session_keys(x, FarmConfig()), ["alt", "down", "left", "right", "up"])      # movement only
        self.assertEqual(SK.session_keys(x, FarmConfig(), combat=True), ["alt", "ctrl", "down", "left", "right", "up"])
        self.assertEqual(SK.session_keys(x, POT, potions=True),
                         ["alt", "delete", "down", "end", "left", "right", "up"])

    def test_the_default_configurations_are_consistent(self):
        x = ExecConfig()
        self.assertEqual(SK.problems(x, FarmConfig(), combat=True), [])
        self.assertEqual(SK.problems(x, POT, combat=True, potions=True), [])

    def test_inconsistencies_are_named(self):
        x = ExecConfig()
        jump = replace(FarmConfig(), key_attack="alt")              # allowed by the farm settings - but it is the jump key
        self.assertTrue(any("also a movement or jump key" in p for p in SK.problems(x, jump, combat=True)))
        self.assertTrue(any("differs from the executor" in p for p in SK.problems(x, jump, combat=True)))
        turns = replace(FarmConfig(), key_left="a", key_right="d")  # turn taps on other keys than the walks
        self.assertTrue(any("turn-tap keys" in p for p in SK.problems(x, turns, combat=True)))
        self.assertEqual(SK.problems(x, FarmConfig(), potions=True), ["no potion key is set"])
        bad = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=20.0)   # below the 30 % safety stop
        self.assertTrue(any(p.startswith("farm settings:") for p in SK.problems(x, bad, potions=True)))
        self.assertEqual(SK.problems(x, jump), [])                  # movement only: the farm keys are never pressed

    def test_potion_settings_are_taken_and_nothing_else(self):
        other = replace(POT, attack_range_px=333, key_attack="z")
        got = SK.with_potions(FarmConfig(), other)
        self.assertEqual((got.hp_potion_key, got.mp_potion_key, got.hp_potion_pct), ("delete", "end", 50.0))
        self.assertEqual((got.attack_range_px, got.key_attack), (FarmConfig().attack_range_px, FarmConfig().key_attack))

    def test_the_release_list_covers_every_lab_farm_setting(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        for sub, data in (("map_settings/100", {"key_attack": "z", "hp_potion_key": "delete", "mp_potion_key": "end"}),
                          ("profiles/p", {"key_attack": "x", "key_left": "a", "mp_potion_key": "nonsense"})):
            (d / sub).mkdir(parents=True); (d / sub / "farm.json").write_text(json.dumps(data), encoding="utf-8")
        (d / "map_settings" / "broken").mkdir(); (d / "map_settings" / "broken" / "farm.json").write_text("{")
        keys = SK.release_keys_lab(d)
        self.assertTrue({"left", "right", "up", "down", "alt", "ctrl", "z", "delete", "end", "x", "a"} <= set(keys))
        self.assertNotIn("nonsense", keys)                          # a name without a scan code cannot be pressed
        self.assertTrue({"left", "right", "up", "down", "alt", "ctrl"} <= set(SK.release_keys_lab(d / "missing")))

    def test_k6_the_role_keys_join_the_list_and_an_unreadable_keys_file_keeps_the_farm_keys(self):
        """Keyboard Mapping C-5 (spec 4.2 K-6; re-check items 4 and 12)."""
        from msbot import character_keys as CK
        top = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, top, True); d = top / "data_lab"
        (d / "map_settings" / "100").mkdir(parents=True)
        (d / "map_settings" / "100" / "farm.json").write_text(json.dumps({"key_attack": "z", "hp_potion_key": "delete"}))
        p = CK.keys_path(d); p.parent.mkdir(parents=True)
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "x", "hp_potion_key": "home", "hp_potion_pct": 60}')
        self.assertTrue({"x", "home", "z", "delete", "ctrl"} <= set(SK.release_keys_lab(d)))
        with mock.patch.object(B, "ROOT", top):
            self.assertTrue({"x", "home", "z", "delete"} <= set(B.bot_keys()))
        for raw in (b"{", b'{"schema": 1, "rev": 1, "attack_key": "left"}'):
            p.write_bytes(raw)
            keys = set(SK.release_keys_lab(d))
            self.assertTrue({"z", "delete", "left", "right", "up", "down", "alt", "ctrl"} <= keys)
            self.assertFalse({"x", "home"} & keys)
            with mock.patch.object(B, "ROOT", top):
                self.assertTrue({"z", "delete"} <= set(B.bot_keys()))          # not the bare executor fallback

    def test_the_supervisor_and_the_guard_use_the_same_list_and_it_covers_every_configuration(self):
        keys = set(B.bot_keys())
        lab = set(SK.release_keys_lab(T.ROOT / "data_lab"))
        self.assertEqual(keys, lab | {"left", "right", "up", "down", "alt", "ctrl"})
        self.assertTrue(set(SK.session_keys(ExecConfig(), FarmConfig(), combat=True)) <= keys)
        with mock.patch("msbot.smart_patrol.session_keys.release_keys_lab", side_effect=OSError("disk")):
            self.assertTrue({"left", "right", "up", "down", "alt", "ctrl"} <= set(B.bot_keys()))   # never fewer


# ---------------------------------------------------------------------------------------- the live lock
class TestLiveLock(unittest.TestCase):
    def args(self, **kw):
        return types.SimpleNamespace(**dict(dict(combat=True, potions=True), **kw))

    def test_the_switches_are_approved_by_the_user(self):
        """2026-12-03: approved for the private Cosmic lab - still used only with the run's explicit authorization."""
        self.assertIs(T.COMBAT_LIVE_APPROVED, True); self.assertIs(T.POTIONS_LIVE_APPROVED, True)
        self.assertIs(T.NATIVE_LIVE_APPROVED, True)

    def test_while_a_switch_is_off_the_real_window_ignores_and_reports_it(self):
        with mock.patch.object(T, "COMBAT_LIVE_APPROVED", False), mock.patch.object(T, "POTIONS_LIVE_APPROVED", False):
            combat, potions, notes = T.features_allowed(self.args(), source=None)
        self.assertEqual((combat, potions), (False, False))
        self.assertTrue(any("D58" in n for n in notes)); self.assertTrue(any("--potions ignored" in n for n in notes))
        with mock.patch.object(T, "COMBAT_LIVE_APPROVED", False):
            self.assertEqual(T.features_allowed(self.args(), source=None)[:2], (False, True))
        self.assertEqual(T.features_allowed(self.args(), source=None)[:2], (True, True))   # approved: the run decides

    def test_on_injected_frames_they_work_and_they_are_off_unless_asked(self):
        self.assertEqual(T.features_allowed(self.args(), source=object()), (True, True, []))
        self.assertEqual(T.features_allowed(self.args(combat=False, potions=False), source=object()), (False, False, []))
        self.assertFalse(T.parse([]).combat); self.assertFalse(T.parse([]).potions)
        with self.assertRaises(SystemExit):
            T.parse(["--combat"])                                    # combat needs R-B8, its monster source

    def test_effective_configuration(self):
        store = types.SimpleNamespace(root=Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        guard = B.bot_keys()
        cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", False, False, guard)
        self.assertEqual((cfg, combat, potions, notes), (FarmConfig(), False, False, []))   # movement-only: as before
        self.assertEqual(keys, ["alt", "down", "left", "right", "up"])
        cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", True, True, guard)
        self.assertEqual((combat, potions), (True, False))           # no potion key set for this map: potions off
        self.assertTrue(any("no potion key is set" in n for n in notes))
        with mock.patch("msbot.map_settings.load", return_value=(POT, "map settings")):
            cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", True, True,
                                                                   guard + ["delete", "end"])
        self.assertEqual((combat, potions, notes), (True, True, []))
        self.assertEqual(keys, ["alt", "ctrl", "delete", "down", "end", "left", "right", "up"])
        with mock.patch("msbot.map_settings.load", return_value=(POT, "map settings")):
            cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", True, True,
                                                                   [k for k in guard if k not in ("ctrl", "delete", "end")])
        self.assertEqual((combat, potions), (False, False))          # keys the guard would not release: both off
        self.assertTrue(all("key-release guard would not release" in n for n in notes))


class TestCapabilityAuthorization(unittest.TestCase):
    """2026-12-03: on the real game window a capability needs its *_LIVE_APPROVED constant AND the user's explicit
    authorization of THAT capability; a movement permission never implies it."""

    def args(self):
        return types.SimpleNamespace(map="100040000", parent_pid=4242, seconds=300.0, validate=False)

    def test_combat_and_potions_need_live_input(self):
        for cap in ("combat", "potions"):
            ok, note = T.capability_authorized(cap, self.args(), live=False, env={"MSBOT_LAB_BATCH": "1"},
                                               batch_check=lambda *a: None)
            self.assertFalse(ok); self.assertIn("needs game input", note)

    def test_a_batch_session_needs_the_grant_or_the_operator_record_for_that_capability(self):
        seen = []
        ok, note = T.capability_authorized("combat", self.args(), True, env={"MSBOT_LAB_BATCH": "1"},
                                           batch_check=lambda *a: seen.append(a))
        self.assertEqual((ok, note, seen), (True, None, [("combat", "100040000", 4242)]))
        ok, note = T.capability_authorized("potions", self.args(), True, env={"MSBOT_LAB_BATCH": "1"},
                                           batch_check=lambda *a: "the lab grant does not cover potions")
        self.assertFalse(ok); self.assertIn("does not cover potions", note)
        ok, _ = T.capability_authorized("native", self.args(), False, env={"MSBOT_LAB_BATCH": "1"},
                                        batch_check=lambda *a: None)
        self.assertTrue(ok)                                          # native: no keys, a DRY batch may use it

    def test_outside_a_batch_only_the_operators_typed_yes(self):
        """Review S1 / S2 (2026-12-03): outside a batch every capability - native included - needs the operator's YES
        to the question that named it (live); an agent (CLAUDECODE=1) never authorizes one, console or not."""
        for cap in ("combat", "potions", "native"):
            self.assertEqual(T.capability_authorized(cap, self.args(), True, env={}, interactive=True), (True, None))
            ok, note = T.capability_authorized(cap, self.args(), True, env={"CLAUDECODE": "1"}, interactive=True)
            self.assertFalse(ok); self.assertIn("started by an agent", note)
        ok, note = T.capability_authorized("native", self.args(), False, env={}, interactive=True)   # DRY / said NO
        self.assertFalse(ok); self.assertIn("YES to a question naming it", note)
        ok, note = T.capability_authorized("native", self.args(), True, env={}, interactive=False)
        self.assertFalse(ok); self.assertIn("neither a lab batch session nor the operator's console", note)

    def test_a_real_movement_grant_never_authorizes_a_capability(self):
        from tools import lab_grant as G
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(G, "GRANT_FILE", d / "g.json"), mock.patch.object(G, "OPERATOR_FILE", d / "op.json"):
            G.main(["--quote", "ok", "--map", "100040000", "--input"])
            for cap in ("combat", "potions", "native"):
                ok, note = T.capability_authorized(cap, self.args(), True, env={"MSBOT_LAB_BATCH": "1"})
                self.assertFalse(ok, cap); self.assertIn(f"covers {cap}", note)
            G.main(["--quote", "ok", "--map", "100040000", "--input", "--combat"])
            self.assertTrue(T.capability_authorized("combat", self.args(), True, env={"MSBOT_LAB_BATCH": "1"})[0])
            self.assertFalse(T.capability_authorized("potions", self.args(), True, env={"MSBOT_LAB_BATCH": "1"})[0])

    def test_no_lab_grant_names_the_c2_capabilities(self):
        """0.1.6 C2, safety review M1: a grant with --input --combat --potions --native authorizes those, never the
        combat skill or MP potions - the real batch check refuses "skill" / "mp_potions" (the tool's c2_authorized)."""
        from tools import lab_grant as G
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        batch = {"MSBOT_LAB_BATCH": "1"}
        with mock.patch.object(G, "GRANT_FILE", d / "g.json"), mock.patch.object(G, "OPERATOR_FILE", d / "op.json"):
            G.main(["--quote", "ok", "--map", "100040000", "--input", "--combat", "--potions", "--native"])
            for cap in ("combat", "potions", "native"):
                self.assertTrue(T.capability_authorized(cap, self.args(), True, env=batch)[0], cap)
            for cap in ("skill", "mp_potions"):
                ok, note = T.c2_authorized(cap, self.args(), True, env=batch)
                self.assertFalse(ok, cap); self.assertIn(f"no run authorization names {cap!r}", note)

    def test_the_operators_question_names_every_capability(self):
        a = self.args()
        self.assertIn("movement only,", T.operator_question(a, []))
        q = T.operator_question(a, ["combat", "potions"])
        self.assertIn("movement + COMBAT, POTIONS", q); self.assertNotIn("movement only", q)

    def test_without_the_runs_authorization_no_capability_is_granted(self):
        """The switches are True (approved); without the run's own authorization nothing beyond movement happens (the
        wiring in main() is tested in tests/test_input_owner_lifecycle.py)."""
        self.assertEqual((T.COMBAT_LIVE_APPROVED, T.POTIONS_LIVE_APPROVED, T.NATIVE_LIVE_APPROVED), (True, True, True))
        for cap in ("combat", "potions", "native"):
            self.assertFalse(T.capability_authorized(cap, self.args(), True, env={"MSBOT_LAB_BATCH": "1"},
                                                     batch_check=lambda *a: "no lab grant")[0], cap)
            self.assertFalse(T.capability_authorized(cap, self.args(), True, env={}, interactive=False)[0], cap)


class TestConfigurationChecks(unittest.TestCase):
    def test_on_the_real_window_mp_potions_stay_off(self):
        """Review S3: only HP potions are approved - a saved MP key is not used on the real game window."""
        store = types.SimpleNamespace(root=Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        with mock.patch("msbot.map_settings.load", return_value=(POT, "map settings")):
            cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", False, True,
                                                                   B.bot_keys() + ["delete", "end"], hp_only=True)
        self.assertTrue(potions); self.assertEqual((cfg.hp_potion_key, cfg.mp_potion_key), ("delete", ""))
        self.assertNotIn("end", keys); self.assertTrue(any("MP potions off" in n for n in notes))
        with mock.patch("msbot.map_settings.load", return_value=(POT, "map settings")):   # injected frames: as saved
            cfg = T.effective_config(store, "100040000", False, True, B.bot_keys() + ["delete", "end"])[0]
        self.assertEqual(cfg.mp_potion_key, "end")

    def test_a_different_saved_attack_key_refuses_combat(self):
        store = types.SimpleNamespace(root=Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        with mock.patch("msbot.map_settings.load", return_value=(replace(FarmConfig(), key_attack="z"), "map settings")):
            cfg, combat, potions, notes, keys = T.effective_config(store, "100040000", True, False, B.bot_keys() + ["z"])
        self.assertFalse(combat); self.assertTrue(any("saved attack key 'z'" in n for n in notes))
        self.assertNotIn("ctrl", keys)
        with mock.patch("msbot.map_settings.load", return_value=(FarmConfig(), "map settings")):   # same key: fine
            self.assertTrue(T.effective_config(store, "100040000", True, False, B.bot_keys())[1])

    def test_the_configuration_report_never_fills_in_values(self):
        store = types.SimpleNamespace(root=Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        r = SK.configuration_report(store, "100040000")              # nothing saved for this map
        self.assertEqual((r["source"], r["attack_key"], r["hp_potion"], r["mp_potion"]),
                         ("defaults", None, (None, None), (None, None)))
        self.assertTrue(any("HP potion key" in m for m in r["missing"]))
        self.assertTrue(any("attack key 'ctrl' (default" in c for c in r["to_confirm"]))
        with mock.patch("msbot.map_settings.load", return_value=(POT, "map settings")):
            r = SK.configuration_report(store, "100040000")
        self.assertEqual((r["missing"], r["hp_potion"], r["mp_potion"]), ([], ("delete", 50.0), ("end", 20.0)))
        self.assertTrue(any("unvalidated" in c for c in r["to_confirm"]))
        with mock.patch("msbot.map_settings.load", return_value=(replace(FarmConfig(), key_attack="z"), "map settings")):
            self.assertTrue(any("one attack key" in m for m in SK.configuration_report(store, "1")["missing"]))

    def test_k5_the_report_compares_with_the_sessions_key_and_reads_the_role_keys(self):
        """Keyboard Mapping C-5 (spec 4.2 K-5, NIT-e; re-check item 12)."""
        from msbot import character_keys as CK
        store = types.SimpleNamespace(root=Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        z = (replace(FarmConfig(), key_attack="z"), "map settings")
        with mock.patch("msbot.map_settings.load", return_value=z):
            self.assertFalse(any("one attack key" in m for m in SK.configuration_report(store, "1", "z")["missing"]))
            self.assertIn("the map's settings say 'z', the session presses 'x'",
                          " ".join(SK.configuration_report(store, "1", attack_key="x")["missing"]))
            self.assertIn("the session presses 'ctrl'", " ".join(SK.configuration_report(store, "1")["missing"]))
        p = CK.keys_path(store.root); p.parent.mkdir(parents=True)
        p.write_bytes(b'{"schema": 1, "rev": 1, "attack_key": "x", "hp_potion_key": "home", "hp_potion_pct": 60}')
        with mock.patch("msbot.map_settings.load", return_value=z):
            r = SK.configuration_report(store, "1", attack_key="x")
            self.assertEqual((r["source"], r["attack_key"], r["hp_potion"]), ("character keys", "x", ("home", 60.0)))
            self.assertFalse(any("one attack key" in m for m in r["missing"]))
            self.assertIn("the character's keys say 'x', the session presses 'ctrl'",
                          " ".join(SK.configuration_report(store, "1")["missing"]))
            p.write_bytes(b"{")
            r = SK.configuration_report(store, "1", attack_key="x")
        self.assertTrue(r["source"].startswith("character keys unreadable (CharacterKeysError"), r)
        self.assertEqual(r["missing"], ["a readable character keys file (Keyboard Mapping)"])

    def test_what_the_lab_has_configured_today(self):
        """The real lab settings (read-only), printed for the report: the details only the user can give."""
        from msbot.config import ConfigStore
        store = ConfigStore(T.ROOT / "data_lab")
        for mid in (R.FSOE, R.HHG2):
            r = SK.configuration_report(store, mid)
            print("\nLAB CONFIGURATION", json.dumps(r))
            self.assertEqual(r["map"], mid)


# ---------------------------------------------------------------------------------------------- profiler
class TestStageProfiler(unittest.TestCase):
    def test_latency_cpu_frequency_and_threads(self):
        p = StageProfiler()
        for _ in range(12):
            with p.stage("busy"):
                end = time.perf_counter() + 0.03
                while time.perf_counter() < end:
                    pass
            with p.stage("sleep"):
                time.sleep(0.03)
            p.value("period", 100.0)
        p.sample(lambda: 50.0); p.sample(lambda: 99.0)              # at most once a second: the second is dropped
        s = p.finish().summary()
        busy, sleep = s["stages"]["busy"], s["stages"]["sleep"]
        self.assertEqual((busy["calls"], sleep["calls"]), (12, 12))
        self.assertGreater(busy["per_s"], 5)
        self.assertGreaterEqual(busy["wall_ms"]["median"], 29.0)
        self.assertTrue(15.0 <= busy["cpu_ms_per_call"] <= 60.0, busy)   # spinning: CPU about equal to the wall time
        self.assertLess(sleep["cpu_ms_per_call"], 5.0, sleep)              # sleeping: almost no CPU
        self.assertEqual(s["values"]["period"]["median"], 100.0)
        self.assertEqual(s["process"]["ram_mb"]["samples"], 1)
        self.assertIn("loop thread", s["threads_cpu_cores"])
        self.assertGreater(s["threads_cpu_cores"]["loop thread"], 0.2)
        self.assertEqual(s["cpu_attribution"], "thread cycles" if os.name == "nt" else "thread CPU time")

    def test_another_thread_is_attributed_to_its_group(self):
        p = StageProfiler()

        def work():
            for _ in range(6):
                with p.stage("R-B8: detection"):
                    end = time.perf_counter() + 0.03
                    while time.perf_counter() < end:
                        pass
        th = threading.Thread(target=lambda: (work(), time.sleep(0.5)), name="rb8-diagnostics"); th.start()
        time.sleep(0.4)
        s = p.finish().summary(); th.join()
        self.assertEqual(s["stages"]["R-B8: detection"]["calls"], 6)
        self.assertGreater(s["threads_cpu_cores"]["R-B8 thread"], 0.05)

    def test_bounded_and_cheap(self):
        p = StageProfiler()
        import msbot.stage_profile as SPM
        with mock.patch.object(SPM, "MAX_SAMPLES", 50):
            p2 = SPM.StageProfiler()
            for _ in range(500):
                p2.stop("x", p2.start())
            self.assertEqual(len(p2.stages["x"][1]), 50); self.assertEqual(p2.stages["x"][0], 500)
        costs = []
        for _ in range(2000):
            a = time.perf_counter(); p.stop("y", p.start()); costs.append(time.perf_counter() - a)
        costs.sort()
        self.assertLess(costs[len(costs) // 2] * 1e6, 50.0)          # well below 50 microseconds per measured call


class TestEngineHook(unittest.TestCase):
    def test_perception_stages_are_profiled_and_unprofiled_is_unchanged(self):
        from msbot.engine import PerceptionEngine
        from tests import synthetic as S
        img = S.scene(); s0, d0 = C.check_image(img)
        f = C.Frame(img, s0, d0, time.monotonic(), 1, True, "test")
        plain = PerceptionEngine(S.profile()).process(f)
        e = PerceptionEngine(S.profile()); e.profiler = StageProfiler()
        o = e.process(f)
        self.assertEqual((o.player, o.hp, o.mp), (plain.player, plain.hp, plain.mp))
        names = set(e.profiler.stages)
        self.assertTrue({"perception: character", "perception: minimap", "perception: hp", "perception: mp"} <= names)


# --------------------------------------------------------------------------------------- session checks
def row(t, state="ATTACK", sent="-", loc=("PLATFORM", 3), **kw):
    return dict(t=t, state=state, sent=sent, loc=list(loc) + [None, None, None, None], **kw)


class TestSessionChecks(unittest.TestCase):
    def folder(self, ticks, pics, end=None):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        (d / "session.jsonl").write_text("\n".join(json.dumps(r) for r in ticks + [end or {"end": "session ended"}]))
        (d / "rb8_log.jsonl").write_text("\n".join(json.dumps(p) for p in pics))
        return d

    def test_a_clean_session(self):
        b = "attack burst 1 on Pig: sent (not yet confirmed by the game)"
        d = self.folder([row(0.1, sent=b, hp=80.0, mp=50.0, hp_potions=0, mp_potions=0),
                         row(0.2, hp=40.0, mp=50.0, hp_potions=1, mp_potions=0, level_change=[3, 4], verified=True),
                         row(0.3, sent=b, loc=("PLATFORM", 4), hp=60.0, mp=50.0, hp_potions=1, mp_potions=0)],
                        [dict(t=0.1, age_ms=400.0, frame=10, status="ok"), dict(t=0.2, age_ms=300.0, frame=12, status="ok"),
                         dict(t=0.3, age_ms=150.0, frame=13, status="ok")])   # captured 0.15 s, after the 0.1 s burst
        r = SC.check(d)
        self.assertEqual((r["bursts"], r["potions"], r["violations"]), (2, 1, []))
        self.assertEqual(r["coverage"]["platforms_stood_on"], [3, 4]); self.assertEqual(r["coverage"]["level_changes_verified"], 1)
        self.assertTrue(r["pictures_joined"])

    def test_each_rule(self):
        b = "attack burst 1 on Pig: sent (not yet confirmed by the game)"
        d = self.folder([row(0.1, sent=b), row(0.2, sent=b), row(0.3, sent=b, state="CLIMB", loc=("ROPE", None)),
                         row(0.4, sent=b), row(0.5, hp=None, mp=50.0, hp_potions=1, mp_potions=0)],
                        [dict(t=0.1, age_ms=900.0, frame=1, status="ok"), dict(t=0.2, age_ms=100.0, frame=2, status="ok"),
                         dict(t=0.3, age_ms=100.0, frame=3, status="ok"), dict(t=0.4, age_ms=100.0, frame=3, status="ok"),
                         dict(t=0.5, age_ms=100.0, frame=4, status="ok")])
        rules = [(v["rule"], v["t"]) for v in SC.check(d)["violations"]]
        self.assertIn(("K1", 0.1), rules)                            # too old
        self.assertIn(("K2", 0.3), rules)                            # during a climb, not on a platform
        self.assertIn(("K1", 0.4), rules)                            # the same picture as the previous burst
        self.assertIn(("K3", 0.5), rules)                            # a potion without an HP reading


PIG = "attack burst 1 on Pig: sent (not yet confirmed by the game)"
BAR = "attack burst 1 on HP bar: sent (not yet confirmed by the game)"


def pic(t, age, frame, status="ok"):
    return dict(t=t, age_ms=age, frame=frame, status=status)


def bar_row(t, fid, dx=31, reach=70, bars=1, fresh=False, **kw):
    """the planner's cached-list HP-bar decision as the session logs it (V3 HHG II S2, t 206.36 s)"""
    kw.setdefault("funnel", dict(rec=6, fid=fid, age=1004, fresh=fresh, own=5, ends=0, level=1, bars=bars, mons=[]))
    kw.setdefault("player_x", 423.5); kw.setdefault("sent", BAR); kw.setdefault("reason", f"HP bar in range ({dx} <= {reach} px)")
    return row(t, **kw)


class TestK1Alignment(unittest.TestCase):
    """K1 aligned with S6 / S7 and the planner's cached-list rule (2026-12-06, K1_ALIGNMENT_PROPOSAL.md): vectors
    (i)-(viii) and the fail-closed cases. Case B is accepted only when every logged item supports it."""
    folder = TestSessionChecks.folder

    def k1(self, ticks, pics):
        r = SC.check(self.folder(ticks, pics))
        return [v["t"] for v in r["violations"] if v["rule"] == "K1"], r

    def ev(self, r, p, prev=None):
        return SC.burst_evidence(r, p, dict(t=1.0, frame=1) if prev is None else prev)

    def test_i_fresh_picture_after_the_previous_burst(self):
        bad, r = self.k1([row(1.0, sent=PIG), row(2.0, sent=PIG)], [pic(1.0, 300.0, 10), pic(2.0, 400.0, 12)])
        self.assertEqual((bad, r["bursts"], r["bar_bursts"], r["bar_burst_max_age_ms"]), ([], 2, 0, None))

    def test_ii_old_picture_without_a_bar_decision(self):
        bad, _ = self.k1([row(1.0, sent=PIG)], [pic(1.0, 900.0, 10)])
        self.assertEqual(bad, [1.0])

    def test_iii_cached_list_in_reach_bar_is_case_b(self):
        bad, r = self.k1([row(1.0, sent=PIG), bar_row(2.0, 12), bar_row(2.5, 13)],
                         [pic(1.0, 300.0, 10), pic(2.0, 1004.1, 12), pic(2.5, 688.4, 13)])   # S6 / S7 failed
        self.assertEqual((bad, r["bar_bursts"], r["bar_burst_max_age_ms"]), ([], 2, 1004.1))

    def test_iv_bar_decision_evidence_must_hold(self):
        p = pic(2.0, 1004.1, 12)
        for r in (bar_row(2.0, 12, dx=75), bar_row(2.0, 12, bars=0), bar_row(2.0, 12, fresh=True),
                  bar_row(2.0, 13), bar_row(2.0, 12, state="APPROACH"), bar_row(2.0, 12, player_x=None),
                  bar_row(2.0, 12, sent=PIG), bar_row(2.0, 12, reason="HP bar in range (31 <= 70 px) or not"),
                  bar_row(2.0, 12, reason="Pig in range (31 <= 70 px)")):
            self.assertEqual(self.ev(r, p)[0], None, r)
        self.assertEqual(self.ev(bar_row(2.0, 12), p), ("B", None))

    def test_v_picture_captured_before_the_previous_burst(self):
        # newer frame id, so the old frame-order rule passed it: captured 2.0 - 0.7 = 1.3 s, before the 1.5 s burst
        bad, _ = self.k1([row(1.5, sent=PIG), row(2.0, sent=PIG)], [pic(1.5, 300.0, 10), pic(2.0, 700.0, 11)])
        self.assertEqual(bad, [2.0])

    def test_vi_no_funnel_stays_strict(self):
        for f in (None, {"rec": None, "movement_only": True}):
            bad, _ = self.k1([bar_row(2.0, 12, funnel=f)], [pic(2.0, 900.0, 12)])
            self.assertEqual(bad, [2.0], f)
        self.assertEqual(self.ev(bar_row(2.0, 12, funnel="{'fresh': False, 'bars': 1}"), pic(2.0, 900.0, 12))[0], None)

    def test_vii_future_dated_picture(self):
        for r in (row(2.0, sent=PIG), bar_row(2.0, 12)):
            bad, _ = self.k1([r], [pic(2.0, -100.0, 12)])
            self.assertEqual(bad, [2.0], r)
        self.assertEqual(self.ev(row(2.0, sent=PIG), pic(2.0, -40.0, 12))[0], "A")    # within FUTURE_TOL_MS

    def test_viii_no_picture(self):
        for r in (row(2.0, sent=PIG), bar_row(2.0, 12)):
            self.assertEqual(self.ev(r, None)[0], None)
            bad, r2 = self.k1([r], [])                                   # no rb8 log: nothing joined
            self.assertEqual((bad, r2["pictures_joined"]), ([2.0], False))

    def test_unreadable_or_unusable_picture_is_never_accepted(self):
        for p in (pic(2.0, None, 12), pic(None, 300.0, 12), pic(2.0, 300.0, 12, status=None), pic(2.0, float("nan"), 12),
                  pic(2.0, True, 12),
                  pic(2.0, 300.0, 12, status="error"), pic(2.0, 1004.1, 12, status="error")):
            for r in (row(2.0, sent=PIG), bar_row(2.0, 12)):
                self.assertEqual(self.ev(r, p)[0], None, (r, p))
        for bars in (True, 1.0, "1", None):
            self.assertEqual(self.ev(bar_row(2.0, 12, bars=bars), pic(2.0, 1004.1, 12))[0], None, bars)

    def test_s7_cannot_hold_after_a_burst_of_unknown_time_or_frame(self):
        bad, _ = self.k1([row(1.0, sent=PIG), row(2.0, sent=PIG)], [pic("x", 300.0, 10), pic(2.0, 300.0, 12)])
        self.assertEqual(bad, [1.0, 2.0])
        for prev in ({}, dict(t=1.0, frame=None), dict(t=1.0, frame=12), dict(t=1.0, frame=13)):
            self.assertEqual(self.ev(row(2.0, sent=PIG), pic(2.0, 300.0, 12), prev)[0], None, prev)
        self.assertEqual(self.ev(row(2.0, sent=PIG), pic(2.0, 300.0, 12), dict(t=1.0, frame=11))[0], "A")
        self.assertEqual(self.ev(bar_row(2.0, 12), pic(2.0, 300.0, 12), {})[0], "B")   # S7 failed: the bar rule

    def test_case_a_needs_the_rows_own_evidence_to_agree(self):
        fun = lambda fid, fresh: dict(rec=1, fid=fid, age=300, fresh=fresh, bars=0)
        p = pic(2.0, 300.0, 12)
        self.assertEqual(self.ev(row(2.0, sent=PIG, funnel=fun(12, True)), p)[0], "A")
        self.assertEqual(self.ev(row(2.0, sent=PIG, funnel=fun(11, True)), p)[0], None)       # shifted join
        self.assertEqual(self.ev(row(2.0, sent=PIG, funnel=fun(12, False)), p)[0], None)      # planner saw it stale
        self.assertEqual(self.ev(bar_row(2.0, 12), p)[0], "B")      # fresh by K1, not by the planner: the bar rule

    def test_usable_statuses_are_the_runtime_ones(self):
        from msbot.smart_patrol.monster_source import from_rb8
        for st in ("ok", "partial", "error", "skipped", "stale", "", None):
            res = types.SimpleNamespace(status=st, monsters=(), frame_t=1.0, frame_id=1)
            self.assertEqual(from_rb8(res).ok, st in SC.USABLE_STATUS, st)


# -------------------------------------------------------------------------------- the tool on recorded video
class VideoSource:
    """A recorded lab video played in real time as the tool's capture source (injected frames: no window)."""

    def __init__(self, video, start_s=20.0):
        self.cam = R.Camera([video], start_s); self.cam.th.start(); self.hwnd = None
        while self.cam.get() is None and not self.cam.ended:
            time.sleep(0.005)

    def grab(self):
        img, fid, t = self.cam.get()
        s0, d0 = C.check_image(img, expect=R.SIZE)
        return C.Frame(img, s0, d0, t, fid, True, "replay")

    def close(self):
        self.cam.stop.set(); self.cam.th.join(3)


class Keyboards:
    """Every RecordingKeyboard the tool creates (DRY: it records, never sends)."""

    def __init__(self):
        self.made = []
        real, made = T.RecordingKeyboard, self.made

        class K(real):
            def __init__(self):
                super().__init__(); made.append(self)
        self.cls = K

    def downs(self):
        return [k for kb in self.made for ev, k, _ in kb.events if ev == "down"]

    def left_down(self):
        down = set()
        for kb in self.made:
            for ev, k, _ in kb.events:
                (down.add if ev == "down" else down.discard)(k)
        return down


def run_tool_on(test, video, map_id, argv, seconds, source=True, settings=POT, rb8_diag=None, saved=True):
    """The lab session tool's own main() on a recorded lab video, DRY (no --input: a recording keyboard).
    settings: the map's farm settings the tool reads. saved: they are also in the lab's farm files, so the release list
    of the guard and the supervisor covers their keys (as for settings saved by the application).
    source False: no injected source - the tool takes the 'real game window', which is replaced by the recording."""
    tmp = tempfile.TemporaryDirectory(); test.addCleanup(tmp.cleanup)
    farm = Path(tmp.name) / "farm.json"
    farm.write_text(json.dumps({"hp_potion_key": settings.hp_potion_key, "mp_potion_key": settings.mp_potion_key}))
    kbs = Keyboards()
    src = VideoSource(video); test.addCleanup(src.close)
    real_files = SK._farm_files
    with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")), \
            mock.patch.object(T, "RecordingKeyboard", kbs.cls), \
            mock.patch("msbot.map_settings.load", return_value=(settings, "map settings")), \
            mock.patch.object(SK, "_farm_files", lambda root: list(real_files(root)) + ([farm] if saved else [])), \
            mock.patch("msbot.capture.WindowSource", lambda *a, **k: src):
        rc = T.main(["--map", map_id, "--seconds", str(seconds), "--runs-dir", tmp.name] + argv,
                    source=src if source else None, confirm=lambda: test.fail("asked in a dry run"), rb8_diag=rb8_diag)
    d, = Path(tmp.name).glob("session_*")
    return rc, json.loads((d / "summary.json").read_text()), d, kbs


@unittest.skipUnless(HAVE_VIDEO, "lab recording, lab profile or R-B8 catalog not available")
class TestToolOnRecordedVideo(unittest.TestCase):
    def run_tool(self, argv, seconds=14, **kw):
        return run_tool_on(self, HHG2_VIDEO, R.HHG2, argv, seconds, **kw)

    def test_combat_and_potions_offline_end_to_end_and_safe_shutdown(self):
        """Validates combat DECISION-MAKING on a recorded video (open loop) plus key, thread and shutdown hygiene - not
        successful attack execution, which no replay can show (see the comment at the combat assertion)."""
        rc, s, d, kbs = self.run_tool(["--rb8-log", "--combat", "--potions", "--frames"])
        self.assertEqual(rc, 0); self.assertFalse(s["live"])                       # DRY: nothing can be sent
        f = s["features"]
        self.assertEqual((f["combat"], f["potions"], f["notes"]), (True, True, []))
        self.assertEqual(f["session_keys"], ["alt", "ctrl", "delete", "down", "end", "left", "right", "up"])
        self.assertTrue(set(f["session_keys"]) <= set(f["release_keys"]))
        self.assertTrue(set(kbs.downs()) <= set(f["session_keys"]), kbs.downs())   # only the effective keys
        self.assertEqual(kbs.left_down(), set())                                    # every key released at the end
        self.assertFalse([t for t in threading.enumerate() if t.name == "rb8-diagnostics"])   # R-B8 stopped
        self.assertIs(s["rb8_log"]["thread_alive_after_stop"], False)
        chk = SC.check(d)                                                           # what reached the keyboard
        self.assertTrue(chk["pictures_joined"]); self.assertEqual(chk["violations"], [])   # every burst within the rules
        rows = [json.loads(x) for x in (d / "session.jsonl").read_text().splitlines() if '"t"' in x]
        # SCOPE: this replay validates combat DECISION-MAKING (R-B8 monsters reach the controller and produce approach /
        # attack decisions, and every burst that is sent keeps the rules) - NOT successful attack execution. It is open
        # loop: the recorded character never responds to the keys, so whether a burst is sent in this 14 s window depends
        # on timing (2026-12-03: one run approached for 84 ticks without reaching range; the 90 s profile run sent 39),
        # and no hit, kill or damage can be observed here. Attack execution is only verifiable live.
        self.assertTrue(any(r.get("state") in ("APPROACH", "ATTACK") for r in rows), chk)
        self.assertTrue(all("hp_potions" in r for r in rows))                       # the potion step ran on every tick
        farm = [r for r in rows if r.get("funnel")]                                 # F0: the monster funnel is logged
        self.assertTrue(farm and any(r["funnel"]["rec"] for r in farm))             # on FARM ticks, from the R-B8 list
        self.assertTrue(all(r.get("funnel") is None for r in rows if r.get("state") in ("TRAVEL", "CLIMB", "JUMP")))
        self.assertIsNotNone(chk["engagement"]["funnel"])
        p = s["profile"]                                                            # the per-component profile
        for stage in ("capture", "perception: character", "perception: hp", "perception: mp", "perception: minimap",
                      "map: registration", "map: reference marker", "decision: session tick",
                      "safety: Lie Detector check", "recording: session log", "recording: R-B8 log",
                      "recording: frames", "R-B8: detection", "recording: R-B8 metrics"):
            self.assertIn(stage, p["stages"]); self.assertGreater(p["stages"][stage]["calls"], 0, stage)
        self.assertGreater(p["stages"]["capture"]["per_s"], 5)
        self.assertIsNotNone(p["stages"]["perception: character"]["cpu_ms_per_call"])
        self.assertTrue({"loop thread", "R-B8 thread", "R-B8 matching pool"} <= set(p["threads_cpu_cores"]))
        self.assertGreater(p["process"]["ram_mb"]["samples"], 5)
        self.assertGreater(p["values"]["loop: tick period ms"]["n"], 50)

    def test_the_real_window_path_stays_movement_only(self):
        """No injected source = the real game window (replaced by the recording), DRY: with the switches approved, a
        session without game input and without the run's authorization still uses no capability - R-B8 never reaches
        the session, no attack or potion key is pressed. With a switch off, it is ignored as before (D58)."""
        rc, s, d, kbs = self.run_tool(["--rb8-log", "--combat", "--potions"], seconds=8, source=False)
        f = s["features"]
        self.assertEqual((f["combat"], f["potions"]), (False, False))
        self.assertTrue(any("needs game input" in n for n in f["notes"]))
        self.assertEqual(f["session_keys"], ["alt", "down", "left", "right", "up"])
        self.assertFalse(set(kbs.downs()) & {"ctrl", "delete", "end"})
        rows = [json.loads(x) for x in (d / "session.jsonl").read_text().splitlines() if '"t"' in x]
        self.assertFalse([r for r in rows if r.get("state") == "ATTACK"]); self.assertFalse([r for r in rows if "hp_potions" in r])
        with mock.patch.object(T, "COMBAT_LIVE_APPROVED", False), mock.patch.object(T, "POTIONS_LIVE_APPROVED", False):
            rc, s, d, kbs = self.run_tool(["--rb8-log", "--combat", "--potions"], seconds=4, source=False)
        self.assertTrue(any("D58" in n for n in s["features"]["notes"])); self.assertFalse(s["features"]["combat"])

    def test_potion_keys_the_release_list_does_not_cover_turn_potions_off(self):
        """Fail closed: potion keys that are not in the lab's saved farm settings would not be released by the guard or
        the supervisor after a crash - so the session does not use them."""
        rc, s, d, kbs = self.run_tool(["--potions"], seconds=4, saved=False)
        self.assertFalse(s["features"]["potions"])
        self.assertTrue(any("would not release" in n for n in s["features"]["notes"]))
        self.assertFalse(set(kbs.downs()) & {"delete", "end"})

    def test_combat_without_r_b8_is_turned_off(self):
        class Broken:
            def start(self, *a, **k):
                raise RuntimeError("catalog broken")
        rc, s, d, kbs = self.run_tool(["--rb8-log", "--combat"], seconds=4, rb8_diag=Broken())
        self.assertFalse(s["features"]["combat"])
        self.assertTrue(any("R-B8 is not running" in n for n in s["features"]["notes"]))
        self.assertNotIn("ctrl", kbs.downs())

    def test_a_native_fault_in_a_combat_session_stops_it_safely(self):
        class Faulty:
            """R-B8 stand-in that delivers real-looking monsters, then reports a fault inside native code."""
            def __init__(self):
                self.n, self.fatal, self._thread, self.get_frame = 0, None, None, None

            def start(self, get_frame, get_map_id, **k):
                self.get_frame = get_frame

            def latest(self):
                self.n += 1
                if self.n >= 25:
                    self.fatal = "fault inside native code: exception: access violation"; return None
                got = self.get_frame()
                return None if got is None else Result(got[1], time.monotonic(), R.HHG2, "ok", 27,
                                                       (MonsterObs("Pig", 500.0, 450.0, (480, 420, 520, 450), 1.0, "left"),),
                                                       {}, 280.0, frame_t=time.monotonic() - 0.3)

            def presented(self, *a):
                pass

            def native_status(self):
                return {"state": "fault" if self.fatal else "active", "fatal": self.fatal}

            def stop(self):
                pass
        rc, s, d, kbs = self.run_tool(["--rb8-log", "--combat"], seconds=10, rb8_diag=Faulty())
        self.assertEqual(rc, T.NATIVE_FAULT_EXIT); self.assertEqual(s["end"], "R-B8 native fault: session stopped")
        self.assertEqual(kbs.left_down(), set()); self.assertLess(s["seconds"], 9.0)


FSOE_VIDEO = R.VIDEOS / R.RECORDINGS[R.FSOE][0]


@unittest.skipUnless(HAVE_VIDEO and FSOE_VIDEO.exists() and os.environ.get("MSBOT_PROFILE_SECONDS"),
                     "manual measurement only: set MSBOT_PROFILE_SECONDS (and MSBOT_PROFILE_OUT for the results)")
class TestProfileMeasurement(unittest.TestCase):
    """MANUAL, not part of a regression: the per-component profile of the lab session tool on recorded lab video, DRY.
      fsoe_validation_config   the planned live configuration (movement input + --rb8-log + --frames), original path
      hhg2_combat_native       the prepared interfaces (--combat --potions) with the native pre-pass - offline only
    Results (summary.json with its profile, plus the session checks) go to MSBOT_PROFILE_OUT/<name>.json."""

    def test_profiles(self):
        secs = float(os.environ["MSBOT_PROFILE_SECONDS"])
        out = Path(os.environ.get("MSBOT_PROFILE_OUT") or tempfile.mkdtemp()); out.mkdir(parents=True, exist_ok=True)
        for name, video, mid, argv in (
                ("fsoe_validation_config", FSOE_VIDEO, R.FSOE, ["--rb8-log", "--frames"]),
                ("hhg2_combat_native", HHG2_VIDEO, R.HHG2, ["--rb8-log", "--rb8-native", "--combat", "--potions",
                                                            "--frames"])):
            rc, s, d, kbs = run_tool_on(self, video, mid, argv, secs)
            s["session_checks"] = SC.check(d)
            s["frames_written"] = len(list((d / "frames").glob("*.jpg")))
            (out / f"{name}.json").write_text(json.dumps(s, indent=1, default=str), encoding="utf-8")
            self.assertEqual(s["session_checks"]["violations"], [], name)


if __name__ == "__main__":
    unittest.main()
