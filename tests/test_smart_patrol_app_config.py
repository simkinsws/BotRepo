"""F-13 completion, package A2 (2026-12-07): the app run's configuration (msbot/smart_patrol/app_config.py) - the
validated lab configuration by default (B19), capabilities off only by the user's setting or a False approval constant
(both named), refusals for what was requested and approved but cannot run (B4), MP potions never. OFFLINE: the map's
saved settings are patched; nothing is sent, nothing is read from the screen."""
import math
import shutil
import tempfile
import types
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import fields, replace
from pathlib import Path
from unittest import mock

from msbot.farm.config import FarmConfig
from msbot.smart_patrol import app_config as AC
from msbot.smart_patrol import assembly
from msbot.smart_patrol import jump_attack as JA
from msbot.smart_patrol import skill as SKILL
from msbot.smart_patrol.executor import ExecConfig

# 0.1.6: the tests marked INERT_PIN pin the inert state (the live constants False, no app authorization naming skill /
# mp_potions / jump_attack, their texts). Skipped while the live constants are on: the combat test builds and, since
# the owner's D-a (2026-12-13), the 0.1.6 release (tests/test_v016_test_build.py covers that state).
INERT_PIN = unittest.skipIf(SKILL.SKILL_ATTACK_LIVE_APPROVED or SKILL.MP_POTION_LIVE_APPROVED
                            or JA.JUMP_ATTACK_LIVE_APPROVED,
                            "0.1.6: the live constants are on (test builds; the release since owner D-a)")

MAP = "100040000"
CONSTS = [c for _, c, _ in AC.CAPABILITIES]
SAVED = replace(FarmConfig(), key_attack="z", hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end",
                mp_potion_pct=20.0)                                       # complete map settings (+ an MP key)
GUARD = ["alt", "ctrl", "delete", "down", "end", "left", "right", "up", "z"]   # session keys + the farm keys


@contextmanager
def approvals(value=True, **over):
    """every app approval constant set to `value` (a test never depends on the committed values), some overridden."""
    with ExitStack() as st:
        for c in CONSTS:
            st.enter_context(mock.patch.object(AC, c, over.get(c, value)))
        yield


class _Store(unittest.TestCase):
    def setUp(self):
        self.store = types.SimpleNamespace(root=Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.store.root, True)

    def resolve(self, saved=SAVED, src="map settings", request=AC.RunRequest(), attack_key="z", guard=GUARD):
        with mock.patch("msbot.map_settings.load", return_value=(saved, src)):
            return AC.resolve(self.store, MAP, request, attack_key, guard)


class TestValidatedConfiguration(_Store):
    """B19: with complete settings the default request IS the validated configuration; a weaker default fails here."""

    @INERT_PIN
    def test_the_default_request_is_the_validated_configuration(self):
        self.assertEqual({f.name: f.default for f in fields(AC.RunRequest)},
                         dict(combat=True, hp_potions=True, native=True, stand_jump_grab=True, located_walk=True,
                              seconds=300.0))
        self.assertEqual((AC.DEFAULT_SECONDS, AC.MAX_SECONDS, AC.MIN_SECONDS), (300.0, 18000.0, 60.0))   # 0.1.6 D-1
        with approvals(True):
            r = self.resolve()
        self.assertIsNone(r.refusal, r.notes)
        self.assertEqual((r.combat, r.hp_potions, r.native, r.stand_jump_grab, r.located_walk), (True,) * 5)
        self.assertEqual((r.seconds, r.climb_cap), (300.0, None))      # product behaviour: no climb test cap
        self.assertEqual((r.farm_cfg.key_attack, r.farm_cfg.hp_potion_key, r.farm_cfg.hp_potion_pct,
                          r.farm_cfg.mp_potion_key), ("z", "delete", 50.0, ""))
        self.assertEqual(r.session_keys, ("alt", "delete", "down", "left", "right", "up", "z"))
        self.assertEqual(r.notes[0], AC.MP_NOTE)                         # nothing else is off ...
        self.assertTrue(all(n.startswith("MP potions off") for n in r.notes), r.notes)   # ... except MP potions
        f = r.as_features()
        want = dict(combat_requested=True, potions_requested=True, native_requested=True, combat=True, potions=True,
                    native=True, combat_live_approved=True, potions_live_approved=True, native_live_approved=True,
                    stand_jump_grab_requested=True, stand_jump_grab=True, located_walk_requested=True,
                    located_walk=True, hp_potions=True, mp_potions=False, attack_key="z", seconds=300.0, climb_cap=None,
                    refusal=None, session_keys=list(r.session_keys), release_keys=GUARD,
                    approvals={c: True for c in CONSTS})
        self.assertEqual({k: f[k] for k in want}, want)
        self.assertEqual(f["configuration"]["map"], MAP)                 # the read-only configuration report
        self.assertIn(AC.MP_NOTE, f["notes"])

    def test_each_weaker_request_is_visible_and_named(self):
        for cap, const, label in AC.CAPABILITIES:
            with self.subTest(cap=cap), approvals(True):
                r = self.resolve(request=replace(AC.RunRequest(), **{cap: False}))
            self.assertFalse(getattr(r, cap)); self.assertIsNone(r.refusal)
            self.assertIn(f"{label}: off (your setting)", r.notes)


class TestApprovals(_Store):
    """P3: a False approval constant turns its capability off WITH a named note - never a refusal."""

    @INERT_PIN
    def test_all_false_runs_movement_only_and_names_everything(self):
        with approvals(False):
            r = self.resolve()
        self.assertIsNone(r.refusal)
        self.assertEqual((r.combat, r.hp_potions, r.native, r.stand_jump_grab, r.located_walk), (False,) * 5)
        for _, const, label in AC.CAPABILITIES:
            self.assertIn(f"{label}: off (not approved for the app: {const} is False)", r.notes)
        self.assertIn(AC.COMBAT_FOLLOWERS, r.notes); self.assertIn(AC.MP_NOTE, r.notes)
        self.assertEqual(r.session_keys, ("alt", "down", "left", "right", "up"))   # movement keys only
        self.assertEqual(r.farm_cfg.hp_potion_key, "")
        self.assertEqual(dict(r.approvals), {c: False for c in CONSTS})

    def test_each_constant_alone(self):
        for cap, const, label in AC.CAPABILITIES:
            with self.subTest(const=const), approvals(True, **{const: False}):
                r = self.resolve()
            self.assertFalse(getattr(r, cap)); self.assertIsNone(r.refusal)
            self.assertIn(f"{label}: off (not approved for the app: {const} is False)", r.notes)
            others = [c for c, _, _ in AC.CAPABILITIES if c != cap]
            self.assertTrue(all(getattr(r, c) for c in others), (cap, r))

    def test_the_constants_are_read_at_resolve_time(self):
        for value in (True, False):
            with approvals(value):
                self.assertEqual(self.resolve().combat, value)


class TestRefusals(_Store):
    """B4: a capability requested AND approved that cannot run refuses the Start with its reason."""

    def refused(self, *texts, **kw):
        with approvals(True):
            r = self.resolve(**kw)
        self.assertIsNotNone(r.refusal, r)
        for t in texts:
            self.assertIn(t, r.refusal)
        return r

    def test_attack_key_is_the_jump_key(self):
        self.refused("combat cannot run", "attack key 'alt' is also a movement or jump key",
                     saved=replace(SAVED, key_attack="alt"), attack_key="alt")

    def test_potion_key_is_the_attack_key(self):
        self.refused("HP potions cannot run", "HP potion key 'z' is also a movement, jump or attack key",
                     saved=replace(SAVED, hp_potion_key="z"))

    def test_potion_level_at_or_below_the_hp_stop(self):
        for pct in (30.0, 25.0):
            self.refused("HP potions cannot run", "must be above the safety stop", saved=replace(SAVED, hp_potion_pct=pct))

    def test_the_react_attack_key_differs_from_the_saved_one(self):
        self.refused("combat cannot run", "the map's saved attack key 'ctrl' differs from the key the session would "
                     "press ('z')", saved=replace(SAVED, key_attack="ctrl"))

    def test_no_hp_potion_key_saved(self):
        for saved in (replace(SAVED, hp_potion_key=""), replace(SAVED, hp_potion_key="", mp_potion_key="")):
            self.refused("HP potions cannot run", "no potion key is set", saved=saved)

    def test_keys_the_guard_would_not_release(self):
        self.refused("keys the key-release guard would not release", guard=[k for k in GUARD if k != "delete"])
        self.refused("keys the key-release guard would not release: ['alt']", guard=[k for k in GUARD if k != "alt"])
        with approvals(False):                                           # movement only: the walk / jump keys too
            r = self.resolve(guard=[k for k in GUARD if k != "alt"])
        self.assertEqual(r.refusal, "keys the key-release guard would not release: ['alt']")

    def test_unreadable_map_settings(self):
        with approvals(True), mock.patch("msbot.map_settings.load", side_effect=OSError("disk")):
            r = AC.resolve(self.store, MAP, AC.RunRequest(), "z", GUARD)
        self.assertIn("combat and HP potions cannot run", r.refusal)

    def test_the_session_hp_stop_backstop(self):
        """the farm setting's own stop is checked by FarmConfig.validate; the session's stop (SessionLimits) too."""
        from msbot.smart_patrol.executor import SessionLimits
        with approvals(True), mock.patch("msbot.smart_patrol.executor.SessionLimits",
                                         lambda **kw: SessionLimits(**{"min_hp_pct": 60.0, **kw})):
            r = self.resolve()
        self.assertIn("HP potion level (50 %) is at or below the HP safety stop (60 %)", r.refusal)

    def test_a_movement_only_request_is_never_refused_for_combat_or_potions(self):
        with approvals(True):
            r = self.resolve(saved=replace(SAVED, key_attack="ctrl", hp_potion_key=""),
                             request=AC.RunRequest(combat=False, hp_potions=False))
        self.assertIsNone(r.refusal); self.assertEqual((r.combat, r.hp_potions), (False, False))


class TestMpPotionsAndLength(_Store):
    @INERT_PIN
    def test_mp_potions_are_never_in_the_configuration(self):
        for value in (True, False):
            with approvals(value):
                r = self.resolve()
            self.assertEqual(r.farm_cfg.mp_potion_key, "")
            self.assertNotIn("end", r.session_keys); self.assertIn(AC.MP_NOTE, r.notes)
            self.assertFalse(r.as_features()["mp_potions"])
            self.assertEqual(any("the map's MP key 'end' is not used" in n for n in r.notes), value)   # HP potions on

    def test_length_clamped_and_no_climb_cap_at_any_length(self):
        """owner decision 2026-12-10 (option A): an app run has no session-wide climb TEST cap at any length (it ended a
        long run that was not stuck); the lab tool keeps its own (the executor.SessionLimits default)"""
        self.assertIsNone(AC.APP_CLIMB_CAP)
        for asked, want in ((10, 60.0), (300, 300.0), (1830, 1830.0), (2400, 2400.0), (5000, 5000.0),   # 0.1.6 D-1:
                            (18000, 18000.0), (20000, 18000.0), (float("nan"), 300.0),           # up to 300 min
                            (float("inf"), 18000.0)):
            with self.subTest(asked=asked), approvals(True):
                r = self.resolve(request=AC.RunRequest(seconds=asked))
            self.assertEqual((r.seconds, r.climb_cap), (want, None))
            self.assertIsNone(r.as_features()["climb_cap"])
            if not (isinstance(asked, float) and math.isnan(asked)) and asked != want:
                self.assertTrue(any(n.startswith("session length") for n in r.notes), r.notes)


class TestCharacterKeys(_Store):
    """Keyboard Mapping C-5 (spec 4.2 K-2, K-5; re-check items 1 and 3): while the character's keys file is in force its
    role keys replace the map's saved ones in the app run, on maps with and without their own farm.json; the
    saved-attack-key check applies to them (app and lab tool); an unreadable file refuses the Start with a note that
    names the keys file; the configuration report compares with the key the run presses."""
    ROLES = b'{"schema": 1, "rev": 1, "attack_key": "x", "hp_potion_key": "home", "hp_potion_pct": 60}'
    MAPS = ((SAVED, "map settings"), (FarmConfig(), "defaults"))

    def keys(self, raw):
        from msbot import character_keys as CK
        p = CK.keys_path(self.store.root); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(raw)

    def test_the_roles_replace_the_maps_saved_keys(self):
        self.keys(self.ROLES)
        for saved, src in self.MAPS:
            with approvals(True):
                r = self.resolve(saved=saved, src=src, attack_key="x", guard=GUARD + ["x", "home"])
            self.assertIsNone(r.refusal, r.notes)
            self.assertEqual((r.farm_cfg.key_attack, r.farm_cfg.hp_potion_key, r.farm_cfg.hp_potion_pct),
                             ("x", "home", 60.0))
            self.assertTrue({"x", "home"} <= set(r.session_keys)); self.assertFalse({"z", "delete"} & set(r.session_keys))
            c = r.configuration
            self.assertEqual((c["source"], c["attack_key"], c["hp_potion"]), ("character keys", "x", ("home", 60.0)))
            self.assertFalse(any("one attack key" in m for m in c["missing"]), c)

    def test_the_saved_attack_key_check_applies_to_the_roles(self):
        self.keys(self.ROLES)
        for saved, src in self.MAPS:
            with approvals(True):
                r = self.resolve(saved=saved, src=src, attack_key="z", guard=GUARD + ["x", "home"])
            self.assertIn("the character's attack key 'x' (Keyboard Mapping) differs from the key the session would "
                          "press ('z')", r.refusal)
            self.assertIn("the character's keys say 'x', the session presses 'z'", " ".join(r.configuration["missing"]))
            with mock.patch("msbot.map_settings.load", return_value=(saved, src)):     # the lab tool's call
                cfg, combat, potions, notes, keys = assembly.effective_config(self.store, MAP, True, False, GUARD)
            self.assertFalse(combat); self.assertNotIn("x", keys)
            self.assertTrue(any("the character's attack key 'x' (Keyboard Mapping)" in n for n in notes), notes)

    def test_an_unreadable_keys_file_refuses_with_a_note_naming_it(self):
        for raw in (b"{", b'{"schema": 1, "rev": 1, "attack_key": "left", "hp_potion_key": "", "hp_potion_pct": 50}',
                    b'{"schema": 1, "rev": 0, "attack_key": "x", "hp_potion_key": "", "hp_potion_pct": 50}'):
            self.keys(raw)
            with approvals(True):
                r = self.resolve()
            self.assertIn("combat and HP potions cannot run: the character keys file could not be read "
                          "(CharacterKeysError", r.refusal)
            self.assertNotIn("the map's settings could not be read", r.refusal)
            self.assertTrue(r.configuration["source"].startswith("character keys unreadable"), r.configuration)


class TestEffectiveConfigAttackKey(unittest.TestCase):
    """A2 reuses the tool's effective_config with the React attack key; without it the tool's result is unchanged."""

    def setUp(self):
        self.store = types.SimpleNamespace(root=Path(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.store.root, True)

    def test_the_key_reaches_the_farm_settings_and_the_checks(self):
        with mock.patch("msbot.map_settings.load", return_value=(SAVED, "map settings")):
            cfg, combat, potions, notes, keys = assembly.effective_config(self.store, MAP, True, True, GUARD,
                                                                          hp_only=True, attack_key="z")
        self.assertEqual((cfg.key_attack, combat, potions), ("z", True, True)); self.assertNotIn("ctrl", keys)
        with mock.patch("msbot.map_settings.load", return_value=(replace(SAVED, hp_potion_key=""), "map settings")):
            cfg, combat, potions, notes, keys = assembly.effective_config(self.store, MAP, True, True, GUARD,
                                                                          hp_only=True, attack_key="z")
        self.assertEqual((cfg.key_attack, combat, potions), ("z", True, False))   # potions refused: the key stays
        self.assertEqual(cfg, FarmConfig(key_attack="z"))

    def test_without_the_key_the_result_is_the_tools(self):
        for combat, potions in ((False, False), (True, False), (True, True), (False, True)):
            with mock.patch("msbot.map_settings.load", return_value=(replace(SAVED, key_attack="ctrl"), "map settings")):
                a = assembly.effective_config(self.store, MAP, combat, potions, GUARD, hp_only=True)
                b = assembly.effective_config(self.store, MAP, combat, potions, GUARD, hp_only=True, attack_key=None)
            self.assertEqual(a, b)
            self.assertEqual(a[0].key_attack, ExecConfig().key_attack)


if __name__ == "__main__":
    unittest.main()
