"""0.1.6 "Combat & Job Support", package C2 = M6.2 (standing skill attack) + M6.3 (MP potions), OFFLINE.

msbot/smart_patrol/skill.py; proposal C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md
(revision 3; revision 1 3.3-3.6). LIVE USE IS NOT APPROVED: SKILL_ATTACK_LIVE_APPROVED and MP_POTION_LIVE_APPROVED are
False, and the tests below that exercise the new paths PATCH them (mock.patch.object). Covered:
  - inert live: with both False every entry point (assembly.combat_extras = the lab session tool's and the app's step,
    app_config.resolve, app_run._prepare_input, the guard's release list) gives exactly the C1 keys and configuration;
  - with them True: the skill key and the Keyboard Mapping MP potion key in the session keys AND the guard's list
    exactly when they can be pressed, fail closed (the skill alone / MP potions alone) on any inconsistency;
  - SkillAttack: the data range, the MP rule and its hysteresis, the MP check (S3 diagnostic revision 2: a window, its
    rising reference, a one-step fall = MP use seen, CHECK_USES uses + SETTLE_S without one = a RETRY_S rest, never
    session-long; an MP potion or UNREAD_S without a reading discards it), the close strike's uncounted uses (owner-
    reported, UNMEASURED placeholder distance; a close monster or HP falling), the interval of the last burst's key;
  - the session: the same gate and policy rows; the planner decides with the chosen attack's range; the controller's
    own per-platform planner config (speed-aware turn margin) never overwrites it and it never changes the turn margin;
    with no skill nothing is touched; K6 with a skill; the MP potion row (never in a recovery episode);
  - ONE short closed loop (SIMULATED, 60 s; tests/smart_patrol_sim_vitals.CombatGame + SkillGame below: SIMULATOR
    ASSUMPTIONS): decisions at the skill's data range, a skill the game ignores rests RETRY_S after CHECK_USES uses with
    the basic attack going on, the controller's planner config, K1 / K2 on the rows.
  - safety review of 9b2337d: M1 (a constant flip alone never grants either one on the real game window or in the
    app: a run authorization must NAME "skill" / "mp_potions"; none can yet -> the C1 keys), m1 (superseded by the
    MP check of revision 2: no session-long pause), m3 (an unusable range or cycle: the skill off), m5 (the lab session tool's
    C2 wiring with the constants True), m6 (the executor builds the skill only when live and its key is a session key).
  - pre-flip item 2: the combat_config / readiness / Farming texts follow the constant AND the app's run authorization
    naming each (app_config.skill_live / mp_live), never a constant alone. (Item 1, one release list per lab batch:
    tests/test_lab_batch.py and tests/test_input_owner_lifecycle.py.)
Fake keyboards only: no real key, no game, no grant."""
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import fields, replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from smart_patrol_sim_vitals import CombatGame  # noqa: E402
from test_smart_patrol_potions import UNREAD, Rig, ob, taps  # noqa: E402
from test_smart_patrol_i1_safety import mon  # noqa: E402
from test_smart_patrol_stage2 import rig  # noqa: E402

from msbot import character_keys as CK  # noqa: E402
from msbot import combat_config as CC  # noqa: E402
from msbot import readiness as RD  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import VitalObs  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import assembly  # noqa: E402
from msbot.smart_patrol import jump_attack as _JA  # noqa: E402
from msbot.smart_patrol import session_keys as SK  # noqa: E402
from msbot.smart_patrol import skill as SKILL  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.policy import permit, snapshot  # noqa: E402
from tests.client_isolation import setUpModule, tearDownModule  # noqa: F401,E402  (an unidentified client, as run alone)

# 0.1.6: the tests marked INERT_PIN pin the inert state (the live constants False, no app authorization naming skill /
# mp_potions / jump_attack, their texts). Skipped while the live constants are on: the combat test builds and, since
# the owner's D-a (2026-12-13), the 0.1.6 release (tests/test_v016_test_build.py covers that state).
INERT_PIN = unittest.skipIf(SKILL.SKILL_ATTACK_LIVE_APPROVED or SKILL.MP_POTION_LIVE_APPROVED
                            or _JA.JUMP_ATTACK_LIVE_APPROVED,
                            "0.1.6: the live constants are on (test builds; the release since owner D-a)")

LAY, CAT = CK.layout(), CK.catalog()
LUCKY7, KEEN, BLUE = "skill_4001344", "skill_4000001", "consume_2000003"
MAP = "100040000"
FSOE = "100040000"
SAVED = replace(FarmConfig(), key_attack="z", hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_pct=20.0)
GUARD_ALL = sorted(SK.SCAN)                                           # a guard that releases every pressable key
COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)
SPEC = SKILL.SkillSpec("a", LUCKY7, "Lucky Seven", 290, "about 290 px (estimate)", 0.85, 8)
RANGE_RE = re.compile(r"in range \((\d+) <= (\d+(?:\.\d+)?) px\)")
SES_KEYS = ("a", "alt", "ctrl", "down", "left", "right", "up")         # a combat session's keys with the skill on A


def ALLOW(cap):
    """a run authorization that names every C2 capability (tests only: none exists)."""
    return True, None


@contextmanager
def live(skill=True, mp=True):
    with ExitStack() as st:
        st.enter_context(mock.patch.object(SKILL, "SKILL_ATTACK_LIVE_APPROVED", skill))
        st.enter_context(mock.patch.object(SKILL, "MP_POTION_LIVE_APPROVED", mp))
        yield


@contextmanager
def app_authorized():
    """the app's run authorization naming the C2 capabilities (tests only: AC.c2_authorize always refuses)."""
    with mock.patch.object(AC, "c2_authorize", ALLOW):
        yield


@contextmanager
def approvals(value=True):
    with ExitStack() as st:
        for _, c, _ in AC.CAPABILITIES:
            st.enter_context(mock.patch.object(AC, c, value))
        yield


def keys_doc(items, attack="z", hp="delete"):
    return {"schema": 1, "rev": 1, "saved_at": 0.0, "attack_key": attack, "hp_potion_key": hp, "hp_potion_pct": 50.0,
            "layout": LAY.version, "catalog": CAT.version, "calibration": None, "first_from": None, "items": items}


class _Store(unittest.TestCase):
    """a data folder with the character's Keyboard Mapping keys (Lucky Seven on A, a Blue Potion on End) and the
    combat skill switched on at Keen Eyes 8 (combat.json): what C1 configures. MP_ON: the Farming page's MP potion
    switch saved on as well (0.1.6 settings: the only way a run uses MP potions; the live-path classes set it)."""
    ITEMS = {"KeyA": LUCKY7, "End": BLUE}
    MP_ON = False

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "character").mkdir()
        self.store = types.SimpleNamespace(root=self.root)
        self.write_keys(self.ITEMS)
        self.write_combat({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8,
                           **({"mp_potions": True} if self.MP_ON else {})})

    def write_keys(self, items, **kw):
        p = CK.keys_path(self.root); p.parent.mkdir(parents=True, exist_ok=True)
        before = p.stat().st_mtime_ns if p.exists() else 0
        p.write_text(json.dumps(keys_doc(items, **kw)), encoding="utf-8")
        t = max(p.stat().st_mtime_ns, before + 2_000_000_000); os.utime(p, ns=(t, t))

    def write_combat(self, data):
        p = CC.combat_path(self.root); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding="utf-8")

    def no_combat(self):
        CC.combat_path(self.root).unlink()

    def effective(self, combat=True, potions=True, guard=GUARD_ALL, hp_only=True, attack_key="z", authorize=ALLOW,
                  saved=None):
        """effective_config then combat_extras; authorize: the run's authorization of the C2 capabilities by name
        (default: names both, so the tests of the live paths see them; M1's own tests pass a refusing one / None).
        saved: the map's saved settings (default SAVED; 0.1.6 key scope P2 tests pass another MP potion level)."""
        with mock.patch("msbot.map_settings.load", return_value=(saved or SAVED, "map settings")):
            cfg, c, p, notes, keys = assembly.effective_config(self.store, MAP, combat, potions, guard, hp_only=hp_only,
                                                               attack_key=attack_key)
            return (cfg, c, p, notes, keys), assembly.combat_extras(self.store, cfg, c, p, notes, guard,
                                                                     attack_key=attack_key, authorize=authorize)

    def resolve(self, guard=GUARD_ALL, request=AC.RunRequest()):
        with mock.patch("msbot.map_settings.load", return_value=(SAVED, "map settings")), approvals(True):
            return AC.resolve(self.store, MAP, request, "z", guard)


# ------------------------------------------------------------------------------------------------ the two constants
class TestConstants(unittest.TestCase):
    @INERT_PIN
    def test_both_live_constants_are_false(self):
        """NOT approved (owner): flipping either needs a reviewed commit, the owner's approval, the independent safety
        review, a dedicated grant capability decision (none exists for the skill or MP potions) and the STATIC texts
        that are true only while MP_POTION_LIVE_APPROVED is False brought in line: webui farming-model.ts MP_TEXT (the
        fallback only) and keyboard-mapping itemCatalog.ts ("MP: not used"). (0.1.6 key scope P1: the Keyboard Mapping
        MP potion role - keys_commands._mp_status, characterKeys.whenUsed, realBindings - follows app_config.mp_live.)"""
        self.assertIs(SKILL.SKILL_ATTACK_LIVE_APPROVED, False)
        self.assertIs(SKILL.MP_POTION_LIVE_APPROVED, False)
        self.assertFalse(SKILL.skill_live()); self.assertFalse(SKILL.mp_live())

    def test_the_grant_tool_and_its_capabilities_are_untouched(self):
        """no grant capability names the skill or MP potions (the lead: never reuse or change one)."""
        src = (Path(__file__).resolve().parents[1] / "msbot/smart_patrol/skill.py").read_text(encoding="utf-8")
        for word in ("grant", "lab_authorization", "--potions"):
            self.assertNotIn(word + "(", src)


# ------------------------------------------------------------------------------------------------ inert live (False)
@INERT_PIN
class TestInertLive(_Store):
    """with both constants False the C2 step returns its input: the C1 keys, configuration and notes."""

    def test_combat_extras_is_the_identity(self):
        for hp_only in (True, False):                  # the real game window / injected frames (lab tool)
            (cfg, c, p, notes, keys), (cfg2, spec, notes2, keys2) = self.effective(hp_only=hp_only)
            self.assertIsNone(spec); self.assertIs(cfg2, cfg); self.assertEqual(notes2, notes)
            self.assertEqual(keys2, keys)
            self.assertNotIn("a", keys2)
            self.assertEqual(cfg2.mp_potion_key, "")   # the saved map settings have none; KM's End is not used

    def test_resolve_with_and_without_combat_json_is_identical(self):
        a = self.resolve()
        self.no_combat()
        b = self.resolve()
        self.assertIsNone(a.skill)
        self.assertEqual((a.session_keys, a.notes, a.farm_cfg, a.refusal), (b.session_keys, b.notes, b.farm_cfg,
                                                                           b.refusal))
        self.assertEqual(a.session_keys, ("alt", "delete", "down", "left", "right", "up", "z"))   # the C1 keys
        self.assertIn(AC.MP_NOTE, a.notes)
        f = a.as_features()
        self.assertEqual((f["mp_potions"], f["skill"], f["skill_attack_live_approved"], f["mp_potion_live_approved"]),
                         (False, None, False, False))

    def test_the_guard_release_list_is_the_c1_one(self):
        a = SK.release_keys_lab(self.root)
        self.no_combat(); self.write_keys({})
        self.assertEqual(a, SK.release_keys_lab(self.root))
        self.assertNotIn("a", a); self.assertNotIn("end", a)

    def test_the_app_refuses_a_skill_or_an_mp_key_the_build_does_not_approve(self):
        from msbot.smart_patrol import app_run as AR
        run = AR.SmartPatrolRun.__new__(AR.SmartPatrolRun); run.map_id = MAP
        base = self.resolve()
        for bad, why in ((replace(base, skill=SPEC), "combat skill is not approved"),
                         (replace(base, farm_cfg=replace(base.farm_cfg, mp_potion_key="end")), "MP potions are not")):
            with self.subTest(why=why), self.assertRaisesRegex(ValueError, why):
                run._prepare_input(object(), bad, object())

    def test_texts_say_not_used(self):
        cfg = CC.Config(LUCKY7, True, 8)
        r = CC.skill_lookup(cfg, SKILL._status(self.root)[0], CAT, CC.read_keys(self.root), LAY.codes)
        self.assertTrue(r.text.endswith(CC.NOT_USED_YET), r.text)
        mp = CC.mp_potion_lookup(CAT, CC.read_keys(self.root), LAY.codes)
        self.assertTrue(mp.text.endswith(CC.MP_NOT_USED), mp.text)
        self.assertEqual(RD.combat_skill_unchecked(), RD.COMBAT_SKILL_UNCHECKED)
        self.assertEqual(RD.combat_skill(self.root)["status"], RD.UNAVAILABLE)
        self.assertEqual(AC.mp_text(), "not enabled in this build")


# ------------------------------------------------------------------------------------------------ live (patched True)
class TestLiveConfiguration(_Store):
    MP_ON = True

    def test_skill_and_mp_potion_resolve_into_keys_and_guard_list(self):
        with live():
            (cfg, c, p, notes, keys), (cfg2, spec, notes2, keys2) = self.effective()
            self.assertEqual((spec.key, spec.item, spec.range_px, spec.interval_s), ("a", LUCKY7, 290, 0.85))
            self.assertEqual((cfg2.mp_potion_key, cfg2.mp_potion_pct), ("end", 20.0))
            self.assertEqual(sorted(set(keys2) - set(keys)), ["a", "end"])
            self.assertTrue(any(n.startswith("combat skill: Lucky Seven on key 'a'") for n in notes2), notes2)
            guard = SK.release_keys_lab(self.root)
        self.assertTrue({"a", "end"} <= set(guard))

    def test_the_close_strike_distance_comes_from_the_profile_and_a_bad_value_is_none(self):
        """amendment: Lucky Seven's optional close_strike_px (screen px; owner-reported, UNMEASURED placeholder) becomes
        SkillSpec.close_px; a bad value is None with a logged note and never blocks the skill or the profile."""
        from msbot import combat_profile as CPROF
        spec, why = SKILL.resolve_skill(self.root)
        self.assertIsNone(why); self.assertEqual(spec.close_px, 60.0); self.assertEqual(spec.to_json()["close_px"], 60.0)
        doc = json.loads(Path(CPROF.__file__).parent.joinpath("assets", "combat", "combat.cosmic.1.json")
                         .read_text(encoding="utf-8"))
        good = doc["entries"][LUCKY7]["close_strike_px"]
        for bad in ({**good, "value": -5}, {**good, "value": 0}, {**good, "value": "60"}, {**good, "source": "estimate"},
                    {**good, "colour": "red"}, 60, None):
            with self.subTest(bad=bad):
                d = json.loads(json.dumps(doc))
                d["entries"][LUCKY7]["close_strike_px"] = bad
                prof = CPROF.from_bytes(json.dumps(d).encode("utf-8"))
                self.assertIsNone(prof.note)                                   # the profile stays usable
                with mock.patch.object(CPROF, "profile", return_value=prof), \
                        self.assertLogs("msbot.smart_patrol", "WARNING") if bad is not None else ExitStack():
                    spec, why = SKILL.resolve_skill(self.root)
                self.assertIsNone(why); self.assertEqual((spec.key, spec.range_px), ("a", 290))   # the skill: unchanged
                self.assertIsNone(spec.close_px)
        d = json.loads(json.dumps(doc)); del d["entries"][LUCKY7]["close_strike_px"]                 # without it
        with mock.patch.object(CPROF, "profile", return_value=CPROF.from_bytes(json.dumps(d).encode("utf-8"))):
            self.assertIsNone(SKILL.resolve_skill(self.root)[0].close_px)
        self.assertEqual([i for i, e in doc["entries"].items() if "close_strike_px" in e], [LUCKY7])   # only there

    def test_each_only_with_its_own_constant_and_feature(self):
        with live(skill=True, mp=False):
            _, (cfg, spec, _, keys) = self.effective()
            self.assertIsNotNone(spec); self.assertEqual(cfg.mp_potion_key, ""); self.assertNotIn("end", keys)
        with live(skill=False, mp=True):
            _, (cfg, spec, _, keys) = self.effective()
            self.assertIsNone(spec); self.assertEqual(cfg.mp_potion_key, "end"); self.assertNotIn("a", keys)
        with live():
            _, (cfg, spec, _, keys) = self.effective(combat=False, potions=False)
            self.assertIsNone(spec); self.assertEqual(cfg.mp_potion_key, "")
            self.assertEqual(keys, ["alt", "down", "left", "right", "up"])

    def test_fail_closed_the_skill_alone(self):
        guard = [k for k in GUARD_ALL if k != "a"]
        with live():
            (cfg, c, p, _, _), (_, spec, notes, keys) = self.effective(guard=guard)
        self.assertTrue(c); self.assertIsNone(spec); self.assertNotIn("a", keys)
        self.assertTrue(any("combat skill off" in n and "would not release" in n for n in notes), notes)
        self.write_keys({"KeyA": LUCKY7, "KeyS": LUCKY7, "End": BLUE})         # on two keys: never guessed
        with live():
            _, (_, spec, notes, _) = self.effective()
        self.assertIsNone(spec); self.assertTrue(any("combat skill off" in n for n in notes), notes)

    def test_fail_closed_mp_potions_alone(self):
        guard = [k for k in GUARD_ALL if k != "end"]
        with live():
            (cfg, c, p, _, _), (cfg2, spec, notes, keys) = self.effective(guard=guard)
        self.assertTrue(p); self.assertEqual(cfg2.mp_potion_key, ""); self.assertEqual(cfg2.hp_potion_key, "delete")
        self.assertIsNotNone(spec)
        self.assertTrue(any(n.startswith("MP potions off") and "would not release" in n for n in notes), notes)
        self.write_keys({"KeyA": LUCKY7})                                       # no MP potion on a key: nothing
        with live():
            _, (cfg2, _, notes, keys) = self.effective()
        self.assertEqual(cfg2.mp_potion_key, ""); self.assertNotIn("end", keys)

    def test_skill_problems(self):
        x = ExecConfig(allow_attack=True, skill=SPEC)
        self.assertEqual(SK.skill_problems(x, FarmConfig()), [])
        for k, want in (("alt", "movement or jump"), ("left", "movement or jump"), ("ctrl", "basic attack"),
                        ("delete", "potion"), ("f12", "no scan code")):
            with self.subTest(key=k):
                bad = SK.skill_problems(replace(x, skill=replace(SPEC, key=k)), FarmConfig(hp_potion_key="delete"))
                self.assertTrue(any(want in b for b in bad), bad)
        self.assertEqual(SK.session_keys(x, FarmConfig(), combat=False), ["alt", "down", "left", "right", "up"])
        self.assertIn("a", SK.session_keys(x, FarmConfig(), combat=True))
        self.assertIn("combat skill key 'ctrl' is also the basic attack key",
                      SK.problems(replace(x, skill=replace(SPEC, key="ctrl")), FarmConfig(), combat=True))

    def test_resolve_live(self):
        with live(), app_authorized():
            r = self.resolve()
        self.assertIsNone(r.refusal, r.refusal)
        self.assertEqual(r.skill, replace(SPEC, close_px=60.0))          # the profile's close_strike_px (placeholder)
        self.assertEqual(r.session_keys, ("a", "alt", "delete", "down", "end", "left", "right", "up", "z"))
        self.assertNotIn(AC.MP_NOTE, r.notes)
        f = r.as_features()
        self.assertEqual((f["mp_potions"], f["skill"]["key"]), (True, "a"))
        with live(), app_authorized():                 # combat switched off: no skill, MP potions with HP potions
            r = self.resolve(request=replace(AC.RunRequest(), combat=False))
        self.assertIsNone(r.skill); self.assertNotIn("a", r.session_keys); self.assertIn("end", r.session_keys)
        with live(), app_authorized():                 # HP potions off: no MP potions either (named)
            r = self.resolve(request=replace(AC.RunRequest(), hp_potions=False))
        self.assertNotIn("end", r.session_keys); self.assertIn(AC.MP_UNUSED_NOTE, r.notes)

    def test_an_unusable_range_or_cycle_switches_the_skill_off(self):
        """m3: a data range below 1 px, or a cycle shorter than the basic attack's burst + 0.1 s -> no skill (note)."""
        burst = FarmConfig().attack_burst_s
        self.assertIsNone(SKILL.unusable(SPEC, burst))
        for bad, want in ((replace(SPEC, range_px=0), "below 1 px"), (replace(SPEC, range_px=-5), "below 1 px"),
                          (replace(SPEC, interval_s=burst + 0.05), "shorter than the attack burst"),
                          (replace(SPEC, interval_s=float("nan")), "shorter than the attack burst"),
                          (replace(SPEC, range_px="x"), "not a number")):
            with self.subTest(spec=bad):
                self.assertIn(want, SKILL.unusable(bad, burst))
        self.assertIsNone(SKILL.unusable(replace(SPEC, interval_s=burst + SKILL.MIN_CYCLE_MARGIN_S), burst))
        for bad in (replace(SPEC, range_px=0), replace(SPEC, interval_s=0.15)):
            with self.subTest(spec=bad), live(), mock.patch.object(SKILL, "resolve_skill", return_value=(bad, None)):
                (cfg, c, p, n0, k0), (_, spec, notes, keys) = self.effective()
                self.assertTrue(c); self.assertIsNone(spec); self.assertNotIn("a", keys)
                self.assertTrue(any(n.startswith("combat skill off (the basic attack is used): Lucky Seven:")
                                    for n in notes), notes)

    def test_texts_follow_the_constants_with_the_authorization(self):
        """the "used" texts need the constant AND the app's run authorization naming it (pre-flip item 2; the
        constants alone: TestNamedAuthorization.test_texts_follow_the_authorization_not_the_constants_alone)."""
        cfg = CC.Config(LUCKY7, True, 8)
        with live(), app_authorized():
            r = CC.skill_lookup(cfg, SKILL._status(self.root)[0], CAT, CC.read_keys(self.root), LAY.codes)
            self.assertTrue(r.text.endswith(CC.USED_TEXT), r.text)
            self.assertEqual(RD.combat_skill(self.root)["status"], RD.READY)
            self.assertEqual(RD.combat_skill_unchecked(), RD.COMBAT_SKILL_UNCHECKED_LIVE)
            self.assertTrue(CC.mp_potion_lookup(CAT, CC.read_keys(self.root), LAY.codes).text.endswith(CC.MP_USED))
            self.write_keys({"KeyA": LUCKY7, "KeyS": LUCKY7})                 # a problem never reads as "used"
            r = CC.skill_lookup(cfg, SKILL._status(self.root)[0], CAT, CC.read_keys(self.root), LAY.codes)
            self.assertTrue(r.text.endswith(CC.NOT_USED_NOW), r.text)
            self.assertTrue(CC.mp_potion_lookup(CAT, CC.read_keys(self.root), LAY.codes).text.endswith(
                CC.MP_NOT_USED_NOW))


# ------------------------------------------------------------------------------------------------ 0.1.6 settings: MP switch
class TestMpSwitch(_Store):
    """A2: with MP potions live (constant AND authorization) a run drinks them only when the character's SAVED combat
    setting switches them on (combat.json "mp_potions" true). Fail closed: missing, unreadable or off -> off with
    MP_SWITCHED_OFF, nothing else in the MP path read or asked; HP potions and the skill unchanged."""

    def mp(self, authorize=ALLOW, saved=None):
        asked = []

        def auth(cap):
            asked.append(cap)
            return authorize(cap)
        with live():
            _, (cfg, spec, notes, keys) = self.effective(authorize=auth, saved=saved)
        return cfg, spec, notes, keys, asked

    def test_off_missing_or_unreadable_means_no_mp_potion_and_nothing_else_read(self):
        doc = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8}
        for case, data in (("missing", doc), ("off", dict(doc, mp_potions=False)), ("damaged", dict(doc, mp_potions=1)),
                           ("no file", None)):
            with self.subTest(case=case):
                if data is None:
                    self.no_combat()
                else:
                    self.write_combat(data)
                with mock.patch.object(SKILL, "resolve_mp_potion", side_effect=AssertionError("MP key read")), \
                        self.assertNoLogs("msbot.smart_patrol", "ERROR"):
                    cfg, spec, notes, keys, asked = self.mp()
                self.assertEqual(cfg.mp_potion_key, ""); self.assertNotIn("end", keys)
                self.assertEqual(cfg.hp_potion_key, "delete"); self.assertIn("delete", keys)     # HP potions unchanged
                self.assertIn(assembly.MP_SWITCHED_OFF, notes); self.assertNotIn("mp_potions", asked)
                self.assertEqual([n for n in notes if n.startswith("MP potions")], [assembly.MP_SWITCHED_OFF])
                self.assertEqual(spec is not None, case in ("missing", "off"))    # the skill: its own setting only

    def test_switched_on_the_c2_path_is_unchanged(self):
        self.write_combat({"format": 1, "skill": None, "enabled": False, "passive_level": None, "mp_potions": True})
        cfg, spec, notes, keys, asked = self.mp()
        self.assertEqual((cfg.mp_potion_key, cfg.mp_potion_pct), ("end", 20.0)); self.assertIn("end", keys)
        self.assertIsNone(spec); self.assertEqual(asked, ["mp_potions"])                # independent of the skill
        self.assertIn("MP potions: Keyboard Mapping key 'end' below 20 % MP (this map's level, none saved for your "
                      "character)", notes)
        cfg, spec, notes, keys, asked = self.mp(authorize=lambda cap: (False, "not named"))
        self.assertEqual(cfg.mp_potion_key, ""); self.assertIn("MP potions off: not named", notes)   # still needed

    def test_p2_without_a_character_level_the_map_level_is_used(self):
        """0.1.6 key scope P2 (2): no "mp_potion_pct" in combat.json = none saved for the character: the run uses the
        Smart Patrol map's saved level exactly as before, and its note says so."""
        self.write_combat({"format": 1, "skill": None, "enabled": False, "passive_level": None, "mp_potions": True})
        cfg, spec, notes, keys, asked = self.mp(saved=replace(SAVED, mp_potion_pct=35.0))
        self.assertEqual((cfg.mp_potion_key, cfg.mp_potion_pct), ("end", 35.0))
        self.assertIn(f"MP potions: Keyboard Mapping key 'end' below 35 % MP ({assembly.MP_LEVEL_MAP})", notes)

    def test_p2_the_character_level_wins_over_the_map_level(self):
        """0.1.6 key scope P2 (3): a saved character level replaces the map's (on every map); the note names it; every
        FarmConfig.validate rule still applies (session_keys.problems)."""
        self.write_combat({"format": 1, "skill": None, "enabled": False, "passive_level": None, "mp_potions": True,
                           "mp_potion_pct": 42})
        for map_pct in (20.0, 35.0):
            with self.subTest(map_pct=map_pct):
                cfg, spec, notes, keys, asked = self.mp(saved=replace(SAVED, mp_potion_pct=map_pct))
                self.assertEqual((cfg.mp_potion_key, cfg.mp_potion_pct), ("end", 42.0)); self.assertIn("end", keys)
                self.assertIn(f"MP potions: Keyboard Mapping key 'end' below 42 % MP ({assembly.MP_LEVEL_OWN})", notes)
                cfg.validate()
        with mock.patch.object(SKILL, "mp_level", return_value=0.5):     # a level validate refuses: MP potions off
            cfg, spec, notes, keys, asked = self.mp()
        self.assertEqual(cfg.mp_potion_key, ""); self.assertNotIn("end", keys)
        self.assertTrue(any(n.startswith("MP potions off: farm settings: MP potion level must be between 1 and 95")
                            for n in notes), notes)

    def test_p2_a_damaged_level_turns_mp_potions_off(self):
        """0.1.6 key scope P2 (4): an out-of-range or non-number level in combat.json makes the file unusable: the MP
        switch reads off (fail closed, MP_SWITCHED_OFF) - never the bad level, never a guessed one."""
        for bad in (0, 96, 12.5, 30.0, "30", True, None, 1e309):        # round 4 N-i: whole numbers only
            with self.subTest(bad=bad):
                self.write_combat({"format": 1, "skill": None, "enabled": False, "passive_level": None,
                                   "mp_potions": True, "mp_potion_pct": bad})
                cfg, spec, notes, keys, asked = self.mp()
                self.assertEqual(cfg.mp_potion_key, ""); self.assertIn(assembly.MP_SWITCHED_OFF, notes)
                self.assertIsNone(SKILL.mp_level(self.root))

    @INERT_PIN
    def test_not_live_the_switch_is_never_read(self):
        self.write_combat({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, "mp_potions": True})
        with mock.patch.object(SKILL, "mp_switched_on", side_effect=AssertionError("switch read")):
            (cfg, c, p, notes, keys), (cfg2, spec, notes2, keys2) = self.effective()
            with live(mp=False):
                _, (cfg3, _, _, keys3) = self.effective()
        self.assertEqual((cfg2, notes2, keys2), (cfg, notes, keys)); self.assertEqual(cfg3.mp_potion_key, "")
        self.assertNotIn("end", keys3)
        with live():                                                                    # HP potions off: not read
            with mock.patch.object(SKILL, "mp_switched_on", side_effect=AssertionError("switch read")):
                _, (cfg4, _, _, _) = self.effective(potions=False)
        self.assertEqual(cfg4.mp_potion_key, "")

    @mock.patch.object(SKILL, "MP_POTION_LIVE_APPROVED", False)      # "as shipped" = the release constants, in
    @mock.patch.object(SKILL, "SKILL_ATTACK_LIVE_APPROVED", False)   # either build (a test build sets them True)
    def test_not_live_a_saved_character_level_is_never_read_and_changes_nothing(self):
        """Round 4 MINOR-3 (0.1.6 key scope P2): with MP potions NOT live, a character MP level saved in combat.json is
        never read (skill.mp_level is not called), and the results and notes are identical to a file without one -
        with the MP constant False (today) and with HP potions off."""
        doc = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, "mp_potions": True}
        runs = {}
        for name, data in (("no level", doc), ("level 42", dict(doc, mp_potion_pct=42))):
            self.write_combat(data)
            with mock.patch.object(SKILL, "mp_level", side_effect=AssertionError("level read")), \
                    self.assertNoLogs("msbot.smart_patrol", "ERROR"):
                runs[name] = (self.effective(),                                         # the constants as shipped
                              *(self._not_live(potions) for potions in (True, False)))
        self.assertEqual(runs["level 42"], runs["no level"])
        (_, (cfg, _, notes, keys)), *_ = runs["level 42"]
        self.assertEqual(cfg.mp_potion_key, ""); self.assertNotIn("end", keys)
        self.assertFalse(any("42" in n for n in notes), notes)

    def _not_live(self, potions):
        with live(mp=False):
            return self.effective(potions=potions)

    def test_the_start_confirmation_prints_the_run_notes_level(self):
        """Round 4 MINOR-4: the Start confirmation and the run note print the same MP potion level (the note's :g) -
        a whole character level, and a map level that keeps a decimal, never rounded to another value there."""
        from msbot.ui.farm_panel import FarmPanel
        panel = types.SimpleNamespace(_map_label=lambda mid: mid)
        for own, map_pct, shown in ((42, 20.0, "42"), (None, 20.5, "20.5"), (None, 35.0, "35")):
            with self.subTest(own=own, map_pct=map_pct):
                doc = {"format": 1, "skill": None, "enabled": False, "passive_level": None, "mp_potions": True}
                self.write_combat(doc if own is None else dict(doc, mp_potion_pct=own))
                cfg, spec, notes, keys, asked = self.mp(saved=replace(SAVED, mp_potion_pct=map_pct))
                self.assertTrue(any(n.startswith(f"MP potions: Keyboard Mapping key 'end' below {shown} % MP (")
                                    for n in notes), notes)
                res = types.SimpleNamespace(farm_cfg=cfg, combat=True, hp_potions=True, native=True,
                                            stand_jump_grab=True, located_walk=True, skill=None, notes=(),
                                            seconds=300.0, session_keys=tuple(keys))
                with live():
                    text = FarmPanel.sp_confirm_text(panel, MAP, res)
                self.assertIn(f"MP potions: ON - key 'end' below {shown} % MP.", text)

    def test_the_app_run_names_it(self):
        with live(), app_authorized():
            r = self.resolve()
        self.assertNotIn("end", r.session_keys); self.assertIs(r.as_features()["mp_potions"], False)
        self.assertIn(AC.MP_UNUSED_NOTE, r.notes); self.assertIn(assembly.MP_SWITCHED_OFF, r.notes)
        self.assertIn("MP potion switch on", AC.MP_UNUSED_NOTE)
        self.write_combat({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, "mp_potions": True})
        with live(), app_authorized():
            r = self.resolve()
        self.assertIn("end", r.session_keys); self.assertIs(r.as_features()["mp_potions"], True)
        self.assertFalse(any(n.startswith("MP potions off") for n in r.notes), r.notes)

    def test_review_minor1_a_resolved_mp_key_passes_the_app_runs_key_check(self):
        """0.1.6 settings review MINOR-1: resolve() puts the MP potion key in the run's keys and the guard's list, so
        app_run._prepare_input's key check passes and the session presses it (constants and authorization patched, as
        the other live tests here); the same key outside the lists is refused (test_smart_patrol_app_run_input)."""
        from msbot import geometry_catalog as GC
        from msbot.farm.input import InputEngine
        from msbot.smart_patrol import app_run as AR
        from test_smart_patrol_app_run_input import FakeRb8
        from test_smart_patrol_stage2 import FakeKeyboard, FastEStop
        self.write_combat({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, "mp_potions": True})
        with live(), app_authorized():
            res = self.resolve()
            self.assertEqual(res.farm_cfg.mp_potion_key, "end")
            self.assertIn("end", res.session_keys); self.assertIn("end", res.release_keys)
            run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), MAP, FastEStop())
            run.prepare(AR.INPUT_MODE, engine=InputEngine(FakeKeyboard(), lambda: True, FastEStop()), resolved=res,
                        rb8=FakeRb8())
            self.addCleanup(run.stop, "test end")
        self.assertEqual(run.session.potion_gate.cfg.mp_potion_key, "end")

    def test_the_switch_reader_fails_closed(self):
        self.assertFalse(SKILL.mp_switched_on(self.root))                             # saved without it
        self.write_combat({"format": 1, "skill": None, "enabled": False, "passive_level": None, "mp_potions": True})
        self.assertTrue(SKILL.mp_switched_on(self.root))
        with mock.patch.object(CC, "read", side_effect=RuntimeError("x")), self.assertLogs("msbot", "ERROR"):
            self.assertFalse(SKILL.mp_switched_on(self.root))
        self.assertFalse(SKILL.mp_switched_on(self.root / "nowhere"))


# ------------------------------------------------------------------------------------------------ M1: named authorization
def refuse_new_names(cap, *a):
    """a batch check under which combat / potions / native are authorized and nothing else (today's lab grant)."""
    return None if cap in ("combat", "potions", "native") else f"neither the lab grant nor a batch covers {cap}"


class TestNamedAuthorization(_Store):
    """safety review M1: with BOTH constants True, a run that has combat / potions authorized but no authorization that
    NAMES "skill" / "mp_potions" gets exactly the C1 keys - in combat_extras, the app and the lab session tool."""
    MP_ON = True

    def test_combat_extras_refuses_without_a_naming_authorization(self):
        with live():
            for authorize in (None, assembly.no_authorization, lambda c: (False, "not named"),
                              lambda c: ("yes", None), lambda c: True, lambda c: 1 / 0):
                with self.subTest(authorize=authorize):
                    (cfg, c, p, notes, keys), (cfg2, spec, notes2, keys2) = self.effective(authorize=authorize)
                    self.assertTrue(c and p)                          # combat and HP potions themselves: unchanged
                    self.assertIsNone(spec); self.assertEqual(cfg2, cfg); self.assertEqual(keys2, keys)
                    self.assertEqual(cfg2.mp_potion_key, ""); self.assertFalse({"a", "end"} & set(keys2))
                    added = notes2[len(notes):]
                    self.assertEqual(notes2[:len(notes)], notes)
                    self.assertEqual([n.split(":")[0] for n in added], ["MP potions off", "combat skill off (the basic "
                                                                        "attack is used)"])
            asked = []
            _, (cfg2, spec, _, keys2) = self.effective(authorize=lambda c: (asked.append(c), (c == "skill", None))[1])
        self.assertEqual(asked, ["mp_potions", "skill"])                 # each asked BY ITS OWN NAME
        self.assertIsNotNone(spec); self.assertEqual(cfg2.mp_potion_key, ""); self.assertIn("a", keys2)
        self.assertNotIn("end", keys2)

    @INERT_PIN
    def test_the_app_with_the_constants_true_alone_is_c1(self):
        c1 = self.resolve()
        with live():
            r = self.resolve()
            self.assertFalse(AC.mp_live())
            self.assertEqual(AC.mp_text(), "not enabled in this build")
        self.assertIsNone(r.skill); self.assertIsNone(r.refusal)
        self.assertEqual(r.session_keys, c1.session_keys)
        self.assertEqual(r.session_keys, ("alt", "delete", "down", "left", "right", "up", "z"))
        self.assertEqual(r.farm_cfg, c1.farm_cfg); self.assertIn(AC.MP_NOTE, r.notes)
        self.assertTrue(any("no run authorization names 'skill' in the app" in n for n in r.notes), r.notes)
        self.assertEqual(AC.c2_authorize(SKILL.CAPABILITY_SKILL)[0], False)
        self.assertEqual(AC.c2_authorize(SKILL.CAPABILITY_MP)[0], False)

    def texts(self):
        """every C2-dependent combat_config / readiness / Farming text for this data folder (Lucky Seven on A, a Blue
        Potion on End; the skill switched on)."""
        cfg, keys = CC.Config(LUCKY7, True, 8), CC.read_keys(self.root)
        return dict(skill=CC.skill_lookup(cfg, SKILL._status(self.root)[0], CAT, keys, LAY.codes).text,
                    mp=CC.mp_potion_lookup(CAT, keys, LAY.codes).text, readiness=RD.combat_skill(self.root)["status"],
                    unchecked=RD.combat_skill_unchecked(), mp_bar=RD._mp_use_note(), farming_mp=AC.mp_text())

    @INERT_PIN
    def test_texts_follow_the_authorization_not_the_constants_alone(self):
        """pre-flip item 2: with BOTH constants True but no app run authorization naming "skill" / "mp_potions", every
        text says "not used" (readiness UNAVAILABLE) - exactly the texts of the constants False. With an authorization
        each follows its OWN name; an authorization without its constant changes nothing."""
        c1 = self.texts()
        with live():
            self.assertEqual((AC.skill_live(), AC.mp_live()), (False, False))
            alone = self.texts()
        self.assertEqual(alone, c1)
        self.assertTrue(alone["skill"].endswith(CC.NOT_USED_YET), alone)
        self.assertTrue(alone["mp"].endswith(CC.MP_NOT_USED), alone)
        self.assertEqual((alone["readiness"], alone["unchecked"], alone["mp_bar"], alone["farming_mp"]),
                         (RD.UNAVAILABLE, RD.COMBAT_SKILL_UNCHECKED, RD.MP_BAR_UNUSED,
                          "not enabled in this build"))
        with live(), mock.patch.object(AC, "c2_authorize", lambda cap: (cap == SKILL.CAPABILITY_SKILL, None)):
            t = self.texts()                                         # the skill named, MP potions not
        self.assertTrue(t["skill"].endswith(CC.USED_TEXT), t); self.assertTrue(t["mp"].endswith(CC.MP_NOT_USED), t)
        self.assertEqual((t["readiness"], t["unchecked"], t["mp_bar"], t["farming_mp"]),
                         (RD.READY, RD.COMBAT_SKILL_UNCHECKED_LIVE, RD.MP_BAR_IN_USE,
                          "not enabled in this build"))
        with live(), mock.patch.object(AC, "c2_authorize", lambda cap: (cap == SKILL.CAPABILITY_MP, None)):
            t = self.texts()                                         # MP potions named, the skill not
        self.assertTrue(t["skill"].endswith(CC.NOT_USED_YET), t); self.assertTrue(t["mp"].endswith(CC.MP_USED), t)
        self.assertEqual((t["readiness"], t["unchecked"], t["mp_bar"]),
                         (RD.UNAVAILABLE, RD.COMBAT_SKILL_UNCHECKED, RD.MP_BAR_IN_USE))
        self.assertNotEqual(t["farming_mp"], c1["farming_mp"])
        with app_authorized():                                       # the authorization alone: the constants False
            self.assertEqual(self.texts(), c1)
        for bad in (lambda cap: ("yes", None), lambda cap: (1, None)):   # only an explicit True authorizes
            with self.subTest(authorize=bad), live(), mock.patch.object(AC, "c2_authorize", bad):
                self.assertEqual(self.texts(), c1)

    @INERT_PIN
    def test_the_app_run_refuses_them_with_the_constants_true(self):
        from msbot.smart_patrol import app_run as AR
        run = AR.SmartPatrolRun.__new__(AR.SmartPatrolRun); run.map_id = MAP
        base = self.resolve()
        with live():
            for bad, why in ((replace(base, skill=SPEC), "combat skill is not approved"),
                             (replace(base, farm_cfg=replace(base.farm_cfg, mp_potion_key="end")), "MP potions are not")):
                with self.subTest(why=why), self.assertRaisesRegex(ValueError, why):
                    run._prepare_input(object(), bad, object())

    def test_the_lab_tool_authorizes_them_only_by_name_in_a_lab_batch(self):
        from tools import smart_patrol_session as T
        a = types.SimpleNamespace(map=MAP, parent_pid=4242)
        batch = {"MSBOT_LAB_BATCH": "1"}
        for cap in (SKILL.CAPABILITY_SKILL, SKILL.CAPABILITY_MP):
            with self.subTest(cap=cap):
                self.assertFalse(T.c2_authorized(cap, a, False, env=batch, batch_check=lambda *x: None)[0])
                self.assertFalse(T.c2_authorized(cap, a, True, env={}, batch_check=lambda *x: None)[0])   # console
                ok, why = T.c2_authorized(cap, a, True, env=batch, batch_check=refuse_new_names)
                self.assertFalse(ok); self.assertIn(f"no run authorization names {cap!r}", why)
                self.assertFalse(T.c2_authorized(cap, a, True, env=batch, batch_check=lambda *x: 1 / 0)[0])
                seen = []
                self.assertEqual(T.c2_authorized(cap, a, True, env=batch, batch_check=lambda *x: seen.append(x)),
                                 (True, None))
                self.assertEqual(seen, [(cap, MAP, 4242)])
        for cap in ("combat", "potions"):                            # ... while combat / potions ARE authorized
            self.assertEqual(T.capability_authorized(cap, a, True, env=batch, batch_check=refuse_new_names),
                             (True, None))


class TestLabToolWiring(_Store):
    """m5: the lab session tool's C2 step (c2_extras) with BOTH constants True; the guard list = the lab's release list
    (session_keys.release_keys_lab, what the tool's guard releases) for this data folder."""
    MP_ON = True

    def run_tool(self, source, combat=True, potions=True, batch_check=refuse_new_names, live_input=True):
        from tools import smart_patrol_session as T
        a = types.SimpleNamespace(map=MAP, parent_pid=4242)
        self.write_keys(self.ITEMS, attack="ctrl")    # the tool presses the executor's attack key (ctrl), as C1
        guard = SK.release_keys_lab(self.root)
        with mock.patch("msbot.map_settings.load", return_value=(replace(SAVED, key_attack="ctrl"), "map settings")):
            cfg, c, p, notes, keys = assembly.effective_config(self.store, MAP, combat, potions, guard,
                                                               hp_only=source is None)
        out = T.c2_extras(self.store, cfg, c, p, notes, guard, a, live_input, source,
                          env={"MSBOT_LAB_BATCH": "1"}, batch_check=batch_check)
        return guard, (cfg, c, p, notes, keys), out

    def test_real_window_combat_and_potions_authorized_but_not_named_is_c1(self):
        with live():
            guard, (cfg, c, p, notes, keys), (cfg2, spec, notes2, keys2, in_use) = self.run_tool(None)
        self.assertTrue(c and p, (notes, guard)); self.assertIn("a", guard); self.assertIn("end", guard)   # (released)
        self.assertIsNone(spec); self.assertEqual(cfg2, cfg); self.assertEqual(keys2, keys); self.assertEqual(in_use, ())
        self.assertFalse({"a", "end"} & set(keys2)); self.assertEqual(cfg2.mp_potion_key, "")
        self.assertTrue(set(keys2) <= set(guard), (keys2, guard))

    def test_real_window_with_a_naming_authorization_and_the_guard_subset(self):
        with live():
            guard, _, (cfg2, spec, _, keys2, in_use) = self.run_tool(None, batch_check=lambda *x: None)
            self.assertEqual((spec.key, cfg2.mp_potion_key, in_use), ("a", "end", ("skill", "mp_potions")))
            self.assertTrue(set(keys2) <= set(guard), (keys2, guard))
            _, _, (_, spec, _, keys2, in_use) = self.run_tool(None, batch_check=lambda *x: None, live_input=False)
            self.assertIsNone(spec); self.assertEqual(in_use, ())                         # DRY: no game input

    @INERT_PIN
    def test_injected_frames_the_constants_decide_and_combat_off_means_no_skill(self):
        with live():
            guard, _, (cfg2, spec, _, keys2, in_use) = self.run_tool(object())
            self.assertEqual(spec.key, "a"); self.assertIn("skill", in_use)
            self.assertTrue(set(keys2) <= set(guard), (keys2, guard))
            _, _, (_, spec, _, keys2, in_use) = self.run_tool(object(), combat=False)
            self.assertIsNone(spec); self.assertNotIn("a", keys2); self.assertNotIn("skill", in_use)
            _, _, (_, spec, _, keys2, _) = self.run_tool(None, combat=False, batch_check=lambda *x: None)
            self.assertIsNone(spec); self.assertNotIn("a", keys2)
        _, (cfg, _, _, _, keys), (cfg2, spec, _, keys2, in_use) = self.run_tool(object())   # constants False: C1
        self.assertIsNone(spec); self.assertEqual((cfg2, keys2, in_use), (cfg, keys, ()))


# ------------------------------------------------------------------------------------------------ SkillAttack
def mpo(t, mp):
    return ob(t, mp=mp)


class TestSkillAttack(unittest.TestCase):
    """the MP check (S3 diagnostic revision 2): a window from a use with a fresh MP reading, its reference raised by
    every higher fresh reading, a one-step fall = MP use seen; CHECK_USES uses + SETTLE_S without one = a RETRY_S rest,
    never session-long; an MP potion or UNREAD_S without a reading discards the window (never judged)."""

    def sa(self, spec=SPEC):
        return SKILL.SkillAttack(spec, 70, 0.6, 0.8, band_px=40)

    @staticmethod
    def use(s, t, mp, **kw):
        """one tick that decides the skill and sends it (asserts the skill was chosen)."""
        assert s.choose(mpo(t, mp), t), s.why
        s.sent(mpo(t, mp), t, **kw)

    def flat(self, s, t, mp=80.0, n=SKILL.CHECK_USES, gap=0.9):
        """n uses ``gap`` s apart with MP never falling (a skill the game ignores); returns the time after them."""
        for _ in range(n):
            self.use(s, t, mp); t += gap
        return t

    def test_range_mp_rule_and_hysteresis(self):
        s = self.sa()
        self.assertTrue(s.choose(mpo(1.0, 80), 1.0)); self.assertEqual((s.range_px(), s.key()), (290, ("a", None)))
        self.assertFalse(s.choose(mpo(1.1, 14), 1.1)); self.assertEqual((s.range_px(), s.key()[0]), (70, None))
        self.assertTrue(s.why.startswith(SKILL.SAVING_TEXT), s.why)
        self.assertFalse(s.choose(mpo(1.2, 20), 1.2))                          # hysteresis: not before 25 %
        self.assertTrue(s.choose(mpo(1.3, 25), 1.3))
        self.assertFalse(s.choose(ob(1.4, mp=UNREAD), 1.4))                     # unreadable: that tick only
        self.assertIn("MP not read", s.why)
        self.assertFalse(s.choose(mpo(1.0, 80), 2.0))                          # a stale frame (age 1.0 > 0.8 s)
        self.assertTrue(s.choose(mpo(2.1, 80), 2.1))

    def test_no_mp_use_seen_rests_retry_s_then_the_skill_again_never_for_the_session(self):
        s, t = self.sa(), 1.0
        for k in range(3):                                                     # repeats: bounded each time
            with self.subTest(round=k):
                t = self.flat(s, t)                                            # 10 uses, MP flat at 80 %
                tenth = t - 0.9
                self.assertTrue(s.choose(mpo(tenth + SKILL.SETTLE_S - 0.05, 80), tenth + SKILL.SETTLE_S - 0.05))
                self.assertIsNone(s.rest_until)                                # inside SETTLE_S: still the skill
                t = tenth + SKILL.SETTLE_S
                self.assertFalse(s.choose(mpo(t, 80), t))                      # the judging reading: no fall
                self.assertEqual(s.not_seen, k + 1); self.assertIsNone(s.win)
                self.assertIn("resting 60 s: no MP use seen in 10 uses (80 % -> 80 %)", s.why)
                for dt in (1.0, 30.0, SKILL.RETRY_S - 0.1):                     # the basic attack for RETRY_S ...
                    self.assertFalse(s.choose(mpo(t + dt, 100), t + dt))
                s.sent(mpo(t + 1, 100), t + 1); self.assertEqual(s.key(), (None, 0.6))
                t += SKILL.RETRY_S
                self.assertTrue(s.choose(mpo(t, 80), t), s.why)                # ... then the skill again
                self.assertIn("rest over: Lucky Seven again", s.note())
        self.assertEqual((s.seen, s.not_seen, s.discarded), (0, 3, 0))
        self.assertEqual(s.casts_sent, 3 * SKILL.CHECK_USES)

    def test_a_judging_reading_must_come_settle_s_after_the_tenth_use(self):
        """the uses go on while the window is open and during SETTLE_S (no 'checking' phase); a late fall confirms."""
        s, t = self.sa(), 1.0
        t = self.flat(s, t, n=SKILL.CHECK_USES)
        tenth = t - 0.9
        for dt in (0.0, 0.5, 1.0):                                             # the 11th..13th uses: no verdict yet
            self.use(s, tenth + 0.4 + dt, 80)
        self.assertEqual((s.not_seen, len(s.win.uses)), (0, 13))
        self.assertTrue(s.choose(mpo(tenth + 1.45, 79.1), tenth + 1.45))      # the fall shows 1.45 s late: seen
        self.assertEqual((s.seen, s.not_seen, s.win), (1, 0, None))
        self.assertTrue(s.use); self.assertIn("MP use seen", s.note())

    def test_regeneration_that_masks_a_real_fall_is_still_seen(self):
        """S3 run 2: a use at 90.7 % showed 89.7 % at +0.54 s, then two regeneration steps; the old check read
        92 % -> 92 % and paused for the session. Here the reference is 90.7, so 89.7 is a fall: MP use seen."""
        s = self.sa()
        self.use(s, 22.87, 90.7)
        self.assertTrue(s.choose(mpo(23.41, 89.7), 23.41))
        self.assertEqual((s.seen, s.win), (1, None))
        for t, mp in ((24.04, 90.7), (24.32, 91.6)):                          # the regeneration steps afterwards
            self.assertTrue(s.choose(mpo(t, mp), t))
        self.assertEqual((s.seen, s.not_seen), (1, 0))

    def test_regeneration_raises_the_reference_and_a_one_step_fall_confirms(self):
        s, t = self.sa(), 1.0
        self.use(s, t, 80.0)
        for k, mp in enumerate((80.9, 81.9, 82.8)):                            # regeneration only raises it
            self.assertTrue(s.choose(mpo(t + 0.3 * (k + 1), mp), t + 0.3 * (k + 1)))
        self.assertEqual((s.win.ref, s.win.low), (82.8, 80.0))
        note = s.note()
        self.assertTrue(note.startswith("Lucky Seven (key a, about 290 px (estimate)) | use at MP 80.0 % | MP check: "
                                        "1 uses"), note)                       # M6: the use's own MP reading
        self.assertIn("ref 83 %, low 80 %", note)
        self.assertTrue(s.choose(mpo(t + 1.3, 82.4), t + 1.3)); self.assertIsNotNone(s.win)   # < FALL_PCT: no
        self.assertTrue(s.choose(mpo(t + 1.6, 82.3), t + 1.6)); self.assertEqual(s.seen, 1)   # 0.5 below: seen
        self.assertIn("MP use seen (82.8 % -> 82.3 %)", s.note())             # M6: ref -> reading, every time
        self.use(s, t + 2.0, 82.3)
        self.assertEqual((s.win.first, len(s.win.uses)), (82.3, 1))           # the next use opens a new window

    def test_a_firing_skill_is_never_rested(self):
        s, t, mp = self.sa(), 1.0, 90.0
        for _ in range(40):
            self.use(s, t, mp); mp -= 1.7; t += 0.9
            if mp < 30:
                mp = 95.0                                                      # (a potion would discard; here: none)
        self.assertEqual((s.not_seen, s.rest_until), (0, None)); self.assertGreaterEqual(s.seen, 30)
        self.assertEqual(s.key(), ("a", 0.85))

    def test_an_mp_potion_discards_the_window_without_a_verdict_and_no_basic_hold(self):
        s, t = self.sa(), 1.0
        t = self.flat(s, t, n=SKILL.CHECK_USES - 1)
        s.mp_potion(t)
        self.assertEqual((s.win, s.discarded, s.not_seen), (None, 1, 0))
        self.assertIn("window discarded: MP potion", s.note())
        self.assertTrue(s.choose(mpo(t, 90), t))                               # the skill at once (no hold)
        s.sent(mpo(t, 90), t)
        self.assertEqual((s.win.first, len(s.win.uses)), (90, 1))
        for k in range(1, 5):                                                  # the potion's rise only raises the ref
            self.assertTrue(s.choose(mpo(t + 0.3 * k, 90 + 5 * k), t + 0.3 * k))
        self.assertEqual((s.win.ref, s.seen), (110, 0))
        s.mp_potion(t + 2); s.mp_potion(t + 3)                                 # no window: nothing to discard
        self.assertEqual(s.discarded, 2)

    def test_unreadable_mp_discards_an_open_window_not_judged(self):
        s, t = self.sa(), 1.0
        t = self.flat(s, t, n=SKILL.CHECK_USES)
        last = t - 0.9
        for dt in (1.0, 3.0, SKILL.UNREAD_S - 0.1):                             # no fresh reading: basic, kept open
            self.assertFalse(s.choose(ob(last + dt, mp=UNREAD), last + dt)); self.assertIsNotNone(s.win)
        self.assertFalse(s.choose(ob(last + SKILL.UNREAD_S + 0.1, mp=UNREAD), last + SKILL.UNREAD_S + 0.1))
        self.assertEqual((s.win, s.discarded, s.not_seen), (None, 1, 0))
        self.assertIn("window discarded: MP not readable - not judged", s.note())
        s2, t = self.sa(), 1.0                                                  # a fresh reading after the gap: the
        t = self.flat(s2, t, n=SKILL.CHECK_USES)                               # window is discarded, never judged
        self.assertTrue(s2.choose(mpo(t + SKILL.UNREAD_S + 1, 80), t + SKILL.UNREAD_S + 1))
        self.assertEqual((s2.discarded, s2.not_seen), (1, 0))

    def test_insufficient_mp_is_the_hysteresis_and_never_a_verdict(self):
        s, t = self.sa(), 1.0
        self.use(s, t, 16.0)
        self.assertFalse(s.choose(mpo(t + 0.5, 14.3), t + 0.5))                # the fall: seen, then saving MP
        self.assertEqual((s.seen, s.not_seen), (1, 0)); self.assertTrue(s.why.startswith(SKILL.SAVING_TEXT))
        for k in range(1, 30):
            self.assertFalse(s.choose(mpo(t + k, 14.3), t + k))
        self.assertEqual((s.not_seen, s.rest_until), (0, None))

    def test_close_uses_are_not_counted_and_never_bring_the_verdict(self):
        close = replace(SPEC, close_px=60.0)
        s, t = self.sa(close), 1.0
        for _ in range(SKILL.CHECK_USES):                                      # 10 uses, a monster 30 px away
            self.use(s, t, 80, decision=types.SimpleNamespace(dx=-30.0)); t += 0.9
        self.assertEqual((len(s.win.uses), s.win.close, s.close_uses), (0, 10, 10))
        for k in range(15):                                                    # readings for 30 s: never a verdict
            self.assertTrue(s.choose(mpo(t + 2.0 * k, 80), t + 2.0 * k))
        self.assertEqual((s.not_seen, s.rest_until, s.discarded), (0, None, 0))
        t += 30.0
        s.sent(mpo(t, 80), t, decision=types.SimpleNamespace(dx=45.0))
        self.assertIn("close (45 px), not counted", s.note())
        self.assertIn("(+11 close)", s.note())
        self.assertEqual(s.summary()["close_uses"], 11)

    def test_a_close_use_is_decided_by_the_planner_list_on_either_side_within_the_band(self):
        close = replace(SPEC, close_px=60.0)
        p = mpo(1.0, 80).player                                               # x 400, feet 450

        def seen(*ms, fresh=True):
            return types.SimpleNamespace(monsters=tuple(ms), monsters_fresh=fresh, monster_bars=())
        cases = ((types.SimpleNamespace(dx=200.0), seen(mon(350.0)), True),          # a monster BEHIND, 50 px
                 (types.SimpleNamespace(dx=200.0), seen(mon(350.0, 450.0 + 41)), False),   # outside the band
                 (types.SimpleNamespace(dx=200.0), seen(mon(350.0), fresh=False), False),  # a cached list: unused
                 (types.SimpleNamespace(dx=200.0), seen(mon(470.0)), False),         # 70 px: counted
                 (None, None, False),                                                 # no monster information
                 (types.SimpleNamespace(dx=None), None, False))
        for d, sn, is_close in cases:
            with self.subTest(d=d, seen=sn):
                s = self.sa(close)
                self.use(s, 1.0, 80, decision=d, seen=sn)
                self.assertEqual((s.close_uses, len(s.win.uses)), (1, 0) if is_close else (0, 1))
        self.assertEqual(p.x, 400.0)

    def test_a_skill_without_close_strike_counts_every_use(self):
        s, t = self.sa(), 1.0                                                  # SPEC: no close_px
        for _ in range(SKILL.CHECK_USES):
            self.use(s, t, 80, decision=types.SimpleNamespace(dx=5.0)); t += 0.9
        self.assertEqual((len(s.win.uses), s.close_uses), (10, 0))
        self.assertFalse(s.choose(mpo(t + 1.0, 80), t + 1.0)); self.assertEqual(s.not_seen, 1)

    def test_a_fall_after_a_close_use_still_confirms(self):
        s = self.sa(replace(SPEC, close_px=60.0))
        self.use(s, 1.0, 80, decision=types.SimpleNamespace(dx=10.0))
        self.assertEqual((s.close_uses, len(s.win.uses)), (1, 0))
        self.assertTrue(s.choose(mpo(1.6, 78.3), 1.6))
        self.assertEqual((s.seen, s.win), (1, None))

    def test_being_hit_stops_a_close_skill_use_from_counting(self):
        """amendment 2: the detector misses overlapping monsters - HP below the previous CONTACT_S's highest fresh HP
        reading on the use's tick = a monster touching the character: not counted. 10 such uses: no verdict."""
        s, t, hp = self.sa(replace(SPEC, close_px=60.0)), 1.0, 100.0
        for _ in range(SKILL.CHECK_USES):
            s.choose(ob(t - 0.45, hp=hp, mp=80), t - 0.45)                   # the previous reading ...
            hp -= 2.0                                                          # ... then hit before the use
            self.assertTrue(s.choose(ob(t, hp=hp, mp=80), t), s.why)
            s.sent(ob(t, hp=hp, mp=80), t, decision=types.SimpleNamespace(dx=200.0))   # no detected monster near
            self.assertIn(f"use at MP 80.0 % | contact (HP {hp + 2:.1f} -> {hp:.1f} %), not counted", s.note())   # M6
            t += 0.9
        self.assertEqual((len(s.win.uses), s.win.close, s.close_uses), (0, 10, 10))
        for dt in (SKILL.SETTLE_S, 20.0):
            self.assertTrue(s.choose(ob(t + dt, hp=hp, mp=80), t + dt))
        self.assertEqual((s.not_seen, s.rest_until), (0, None))
        s2, t = self.sa(replace(SPEC, close_px=60.0)), 1.0                    # HP steady (or older than CONTACT_S):
        for k in range(3):                                                     # counted
            s2.choose(ob(t - 1.2, hp=100, mp=80), t - 1.2)
            self.use(s2, t, 80); t += 0.9
        self.assertEqual((len(s2.win.uses), s2.close_uses), (3, 0))
        s3 = self.sa()                                                         # no close_px: HP is never looked at
        for k in range(SKILL.CHECK_USES):
            s3.choose(ob(1.0 + k - 0.45, hp=100 - k, mp=80), 1.0 + k - 0.45)
            self.assertTrue(s3.choose(ob(1.0 + k, hp=99 - k, mp=80), 1.0 + k))
            s3.sent(ob(1.0 + k, hp=99 - k, mp=80), 1.0 + k)
        self.assertEqual((len(s3.win.uses), s3.close_uses, s3.hps), (10, 0, []))

    def test_the_summary_and_the_app_log(self):
        s, t = self.sa(), 1.0
        with self.assertLogs("msbot.smart_patrol", "INFO") as cm:
            self.use(s, t, 80.0); s.choose(mpo(t + 0.5, 78.0), t + 0.5)        # seen (INFO, the first only)
            self.use(s, t + 1, 78.0); s.choose(mpo(t + 1.5, 76.0), t + 1.5)    # seen again: no line
            t = self.flat(s, t + 2, mp=76.0)
            s.choose(mpo(t + 1.0, 76.0), t + 1.0)                              # the verdict: WARNING with numbers
            s.mp_potion(t + 2)                                                 # no window: no line
        warn = [r for r in cm.records if r.levelname == "WARNING"]
        self.assertEqual(len(warn), 1)
        self.assertIn("Lucky Seven: no MP use seen in its last 10 uses - basic attack for 60 s, then Lucky Seven again. "
                      "Check its key in the game, MP and any item it uses.", warn[0].getMessage())
        self.assertIn("MP 76.0 % at the first use, highest 76.0 %, now 76.0 %", warn[0].getMessage())
        self.assertEqual(sum(r.getMessage().startswith("combat skill Lucky Seven: MP use seen") for r in cm.records), 1)
        sm = s.summary()
        self.assertEqual({k: sm[k] for k in ("casts", "basic", "windows_seen", "verdicts_not_seen", "windows_discarded",
                                             "close_uses", "confirmed_windows")},
                         dict(casts=12, basic=0, windows_seen=2, verdicts_not_seen=1, windows_discarded=0, close_uses=0,
                              confirmed_windows=2))
        self.assertIn("no MP use seen in 10 uses", sm["resting"]); self.assertIsNone(sm["skill"]["close_px"])
        self.assertFalse(hasattr(SKILL, "PAUSED_TEXT") or hasattr(SKILL, "CAST_CHECK_N")
                         or hasattr(SKILL, "MP_POTION_HOLD_S"))


# ------------------------------------------------------------------------------------------------ the session
class SkillGame(CombatGame):
    """SIMULATOR ASSUMPTIONS (C2, test-side): the skill key throws at the nearest monster IN FRONT within skill_px
    screen px on the character's platform when the skill fires and MP >= skill_mp (%); each throw costs skill_mp % MP.
    fires=False: a key the game ignores (a wrong key, no stars). Casts are recorded with the target distance (px)."""

    def __init__(self, mid, seed, skill_px=290.0, skill_mp=1.7, fires=True, **kw):
        super().__init__(mid, seed, **kw)
        self.skill_px, self.skill_mp, self.fires = skill_px, skill_mp, fires
        self.casts = []

    def apply(self, act):
        if act == "skill":
            hit = None
            if self.fires and self.v["mp"] >= self.skill_mp and self.s.platform is not None:
                self._set("mp", self.v["mp"] - self.skill_mp)
                from msbot.farm.planner import OVERLAP_PX
                f = 1 if self.facing == "right" else -1
                near = [m for m in self.mons if m[1] == self.s.platform and abs(m[2] - self.s.x) <= self.skill_px / self.scale
                        and (abs(m[2] - self.s.x) * self.scale <= OVERLAP_PX or (m[2] - self.s.x) * f > 0)]
                if near:
                    m = min(near, key=lambda m: abs(m[2] - self.s.x)); m[4] -= 1; hit = abs(m[2] - self.s.x) * self.scale
                    if m[4] <= 0:
                        self.mons.remove(m); self.dead.append((self.t + 5.0, m[0])); self.kills += 1
            self.casts.append((self.t, hit))
            act = None
        CombatGame.apply(self, act)


def skill_run(seconds, spec=SPEC, farm_cfg=FarmConfig(), seed=1, game=None, track=None, **gkw):
    """closed loop: SkillGame -> the REAL controller + session (gate, policy, potion step) -> InputEngine on a fake
    keyboard -> keys -> SkillGame. The skill key's pulse is the 'skill' act, the attack key's 'attack', the potion keys
    a drink. Returns (game, ctl, ses, kb, rows); each row: the session record + downs + the planner's range."""
    from msbot.smart_patrol.world import State as WState  # noqa: F401
    g = game or SkillGame(FSOE, seed, start=(8, 60.0), n_monsters=3, monster_spans=[(8, 50.0, 94.0)],
                          contact_dmg=0.0, **gkw)
    kb, es, clk, eng = rig(True)
    ctl = Controller(g.j, farm_cfg, COMBAT)
    ex = ExecConfig(allow_attack=True, skill=spec)
    ex = replace(ex, session_keys=tuple(SK.session_keys(ex, farm_cfg, combat=True)))    # m6: as the tool / app set it
    tmp = Path(tempfile.mkdtemp())
    with live():                                         # m6: the executor builds the skill only while it is live
        ses = SmartPatrolSession(ctl, eng, es, tmp, ex, SessionLimits(max_seconds=1e9, max_climb_attempts=None),
                                 clock=clk)
    builds, orig = [], ctl._planner_cfg

    def spy(p, gx, off):                  # the controller's own per-platform planner config, as it is built
        c = orig(p, gx, off)
        builds.append(dict(range=c.attack_range_px, margin=c.edge_lookahead_px, turn=ctl._turn_margin(),
                           rule=max(ctl.farm_cfg.edge_lookahead_px, ctl.walk_speed * ctl.cfg.turn_stop_s),
                           farm_range=ctl.farm_cfg.attack_range_px,
                           chosen=None if ses.skill is None else ses.skill.range_px()))
        return c
    ctl._planner_cfg = spy; ctl.c2_builds = builds
    pkeys = {farm_cfg.hp_potion_key: "hp", farm_cfg.mp_potion_key: "mp"}; pkeys.pop("", None)
    rows, n = [], 0
    for _ in range(int(seconds / S.TICK)):
        clk.t = g.t
        o, off, mv = g.observe()
        rec = ses.tick(o, off, mv, image=g.screen())
        eng.check_leases()
        new = kb.events[n:]; n = len(kb.events)
        pulsed = {k for e, k in new if e == "down"}
        for key, kind in pkeys.items():
            if key in pulsed:
                g.drink(kind)
        held = kb.down_keys
        act = (next((a for a in ("left", "right", "up", "down") if a in held), None)
               or next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
               or ("skill" if spec is not None and spec.key in pulsed else None)
               or ("attack" if ex.key_attack in pulsed else None))
        g.apply(act)
        pic = None if mv is None else dict(t=clk.t, age_ms=round((clk.t - mv.picture_t) * 1000.0, 1),
                                           status="ok" if mv.ok else "error", frame=mv.frame_id)   # as rb8_log.jsonl
        rec.update(downs=sorted(pulsed), mp_read=None if o.mp is None else o.mp.percent, obs_age=round(clk.t - o.t, 3),
                   farm_cfg=ctl.farm_cfg, pic=pic)
        if track:
            track(rec, ctl, ses)
        rows.append(rec)
    ses.stop(); shutil.rmtree(tmp, True)
    return g, ctl, ses, kb, rows


def bursts(rows, key):
    return [r for r in rows if str(r.get("sent", "")).startswith("attack burst") and ": sent" in str(r.get("sent"))
            and key in r["downs"]]


def k1_k2(rows):
    """session_checks' K1 (burst_evidence, the lab's rule) and K2 over the closed-loop rows (pictures from the
    run's MonsterView, in rb8_log.jsonl's fields). Returns the violations."""
    from msbot.smart_patrol.session_checks import burst_evidence
    bad, prev = [], None
    for r in rows:
        sent = str(r.get("sent") or "")
        if sent.startswith("attack burst") and ": sent" in sent:
            if (r.get("loc") or [None])[0] != "PLATFORM" or r.get("state") in ("CLIMB", "JUMP"):
                bad.append(("K2", r["t"], sent))
            case, why = burst_evidence(r, r["pic"], prev)
            if case is None:
                bad.append(("K1", r["t"], why))
            prev = {} if r["pic"] is None else r["pic"]
    return bad


def dx_of(r):
    m = RANGE_RE.search(r.get("reason") or "")
    return None if m is None else (int(m.group(1)), float(m.group(2)))


class TestSessionScripted(unittest.TestCase):
    """the real session (gate, policy rows, potion step) with a scripted controller (as tests/test_smart_patrol_c1)."""

    def make(self, intents, spec=SPEC, keys=SES_KEYS, skill_live=True, farm_cfg=FarmConfig()):
        from test_input_owner import engine
        kb, es, clk, eng = engine(None)
        ctl = Controller(S.geojson("104040001"), farm_cfg, COMBAT)
        it, self.ranges, self.cfgs = iter(intents), [], []

        def scripted(*a, **k):                     # what the planner would decide with, at the controller's call
            self.ranges.append(ctl.farm_cfg.attack_range_px); self.cfgs.append(ctl.farm_cfg)
            return next(it)
        ctl.tick = scripted
        with live(skill=skill_live, mp=False):     # m6: the executor checks the constant when it is built
            ses = SmartPatrolSession(ctl, eng, es, None, ExecConfig(allow_attack=True, skill=spec, session_keys=keys),
                                     SessionLimits(max_seconds=1e9), clock=clk)
        return kb, clk, ses

    @staticmethod
    def tick(ses, clk, dt=0.1, mp=80.0):
        from test_smart_patrol_c1 import BLANK, good_mv
        clk.t = round(clk.t + dt, 3)
        return ses.tick(ob(clk.t, hp=100.0, mp=mp), (2, 1, 0.9), good_mv(clk.t), image=BLANK)

    @staticmethod
    def downs(kb):
        return [k for e, k in kb.events if e == "down"]

    def test_the_same_gate_presses_the_skill_key_with_its_range_and_cycle(self):
        from test_smart_patrol_c1 import attack
        kb, clk, ses = self.make([attack(430.0, "right")] * 5)
        r = self.tick(ses, clk)
        self.assertIn("attack burst 1", r["sent"]); self.assertEqual(self.downs(kb), ["a"])
        self.assertEqual(self.ranges, [290])
        r = self.tick(ses, clk, dt=0.7)                                        # the skill's 0.85 s cycle, not 0.6
        self.assertIn("attack interval (0.85s)", r["sent"]); self.assertEqual(self.downs(kb), ["a"])
        r = self.tick(ses, clk, dt=0.2)
        self.assertIn("attack burst 2", r["sent"]); self.assertEqual(self.downs(kb), ["a", "a"])
        self.assertEqual(r["skill"], "Lucky Seven (key a, about 290 px (estimate)) | use at MP 80.0 % | MP check: "
                                     "2 uses, ref 80 %, low 80 %")

    def test_unread_or_low_mp_presses_the_basic_key_with_the_basic_range(self):
        from test_smart_patrol_c1 import attack
        for mp, why in ((UNREAD, "MP not read"), (10.0, SKILL.SAVING_TEXT)):
            with self.subTest(mp=mp):
                kb, clk, ses = self.make([attack(430.0, "right")] * 3)
                r = self.tick(ses, clk, mp=mp)
                self.assertIn("attack burst 1", r["sent"]); self.assertEqual(self.downs(kb), ["ctrl"])
                self.assertEqual(self.ranges, [70]); self.assertIn(why, r["skill"])

    def test_k6_with_a_skill(self):
        """an attack token the gate did not handle is refused: neither the skill key nor the attack key goes out."""
        from test_smart_patrol_c1 import attack
        from msbot.smart_patrol import executor as E
        import msbot.smart_patrol.policy as P

        def refuse_attack(snap, action, act, out=None):
            return False if action == "attack" else P.asked(snap, action, act, out)
        kb, clk, ses = self.make([attack(430.0, "right")] * 5)
        with mock.patch.object(E, "asked", refuse_attack):
            for _ in range(4):
                self.tick(ses, clk, dt=0.5)
        self.assertEqual(self.downs(kb), [])

    def test_no_skill_touches_nothing(self):
        from test_smart_patrol_c1 import attack
        kb, clk, ses = self.make([attack(430.0, "right")] * 5, spec=None)
        rows = [self.tick(ses, clk, dt=0.7) for _ in range(4)]
        self.assertIsNone(ses.skill); self.assertIsNone(ses.skill_refused)
        self.assertTrue(all(c is self.cfgs[0] for c in self.cfgs))             # the same object, never replaced
        self.assertTrue(all("skill" not in r for r in rows))
        self.assertEqual(set(self.downs(kb)), {"ctrl"})

    def test_m5_the_close_strike_reads_this_ticks_planner_list_and_the_potion_step_discards(self):
        """review M5 (session level, close_px spec): a close monster in THIS tick's planner observation -> the use is
        not counted; the same monster only in an OLDER planner_obs -> counted; the session's potion step calls
        skill.mp_potion(), which discards the open window."""
        from test_smart_patrol_c1 import attack
        close = replace(SPEC, close_px=60.0)
        po = types.SimpleNamespace(monsters=(mon(370.0),), monsters_fresh=True, monster_bars=())   # 30 px behind
        target = attack(480.0, "right")                                       # the decided target: 80 px (counted)
        for lag, counted in ((0.0, False), (0.1, True)):
            with self.subTest(planner_obs_lag=lag):
                kb, clk, ses = self.make([target] * 3, spec=close)
                real = ses.ctl.tick

                def tick_with_po(*a, real=real, lag=lag, ctl=ses.ctl, **k):  # what _farm records on that tick
                    ctl.planner_obs = (round(a[3] - lag, 3), po)
                    return real(*a, **k)
                ses.ctl.tick = tick_with_po
                r = self.tick(ses, clk)
                self.assertIn("attack burst 1", r["sent"]); self.assertEqual(self.downs(kb), ["a"])
                w = ses.skill.win
                self.assertEqual((len(w.uses), w.close), (1, 0) if counted else (0, 1))
                self.assertEqual("close (30 px), not counted" in r["skill"], not counted, r["skill"])
        pot = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end", mp_potion_pct=50.0)
        kb, clk, ses = self.make([target] * 3, spec=close, keys=SES_KEYS + ("delete", "end"), farm_cfg=pot)
        from msbot.smart_patrol.localize import Loc
        real = ses.ctl.tick

        def on_platform(*a, real=real, ctl=ses.ctl, **k):                    # the read position, as the potion Rig
            ctl.mode, ctl.last_loc = "FARM", Loc("PLATFORM", platform=3, x=50.0)
            return real(*a, **k)
        ses.ctl.tick = on_platform
        clk.t = round(clk.t + 0.1, 3)                                         # HP and MP below their levels: the HP
        from test_smart_patrol_c1 import BLANK, good_mv                       # potion first (one key per frame) ...
        r = ses.tick(ob(clk.t, hp=40.0, mp=40.0), (2, 1, 0.9), good_mv(clk.t), image=BLANK)
        self.assertEqual(self.downs(kb), ["delete", "a"]); self.assertEqual(len(ses.skill.win.uses), 1)
        clk.t = round(clk.t + 0.1, 3)                                         # ... then the MP potion: discarded
        r = ses.tick(ob(clk.t, hp=40.0, mp=40.0), (2, 1, 0.9), good_mv(clk.t), image=BLANK)
        self.assertEqual(self.downs(kb), ["delete", "a", "end"])
        self.assertIsNone(ses.skill.win); self.assertEqual(ses.skill.discarded, 1)
        self.assertIn("window discarded: MP potion", r["skill"])

    def test_m6_the_executor_builds_the_skill_only_when_live_with_a_session_key_and_usable(self):
        """defence in depth: a skill handed to the executor is NOT used when the live constant is False, its key is not
        in the session's key list (the guard's), or its range / cycle is unusable - the basic attack only."""
        from test_smart_patrol_c1 import attack
        cases = ((dict(skill_live=False), "SKILL_ATTACK_LIVE_APPROVED is False"),
                 (dict(keys=("alt", "ctrl", "down", "left", "right", "up")), "not one of this session's keys"),
                 (dict(keys=()), "not one of this session's keys"),
                 (dict(spec=replace(SPEC, range_px=0)), "below 1 px"),
                 (dict(spec=replace(SPEC, interval_s=0.15)), "shorter than the attack burst"),
                 (dict(spec=replace(SPEC, interval_s=0.35), farm_cfg=replace(FarmConfig(), attack_burst_s=0.3)),
                  "shorter than the attack burst"))                             # the gate's own burst counts
        for kw, why in cases:
            with self.subTest(why=why, kw=kw):
                kb, clk, ses = self.make([attack(430.0, "right")] * 5, **kw)
                self.assertIsNone(ses.skill); self.assertIn(why, ses.skill_refused)
                rows = [self.tick(ses, clk, dt=0.7) for _ in range(3)]
                self.assertEqual(set(self.downs(kb)), {"ctrl"})
                self.assertTrue(all("skill" not in r for r in rows)); self.assertEqual(set(self.ranges), {70})
        kb, clk, ses = self.make([attack(430.0, "right")] * 5)                  # all three hold: the skill
        self.assertIsNotNone(ses.skill); self.assertIsNone(ses.skill_refused)


class TestSessionClosedLoop(unittest.TestCase):
    """ONE short SIMULATED check (60 s; SkillGame / CombatGame assumptions): what needs the real controller and planner
    - the decisions use the skill's data range, a skill the game ignores rests RETRY_S after CHECK_USES uses with the
    basic attack (and its 70 px) going on, the controller's per-platform planner config, K1 / K2."""

    @classmethod
    def setUpClass(cls):
        cls.g, cls.ctl, cls.ses, cls.kb, cls.rows = skill_run(60.0, seed=1, fires=False)

    def test_the_skill_range_then_the_rest_and_the_basic_attack(self):
        rows, sk = self.rows, bursts(self.rows, "a")
        d = [dx_of(r) for r in sk]
        self.assertTrue(sk and all(x is not None and x[1] == 290 and x[0] <= 290 for x in d), d)
        self.assertTrue(any(x[0] > 70 for x in d), d)                          # beyond the basic attack's 70 px
        sm = self.ses.skill.summary()
        self.assertEqual((sm["verdicts_not_seen"], sm["windows_seen"]), (1, 0))   # one rest in 60 s (RETRY_S 60)
        self.assertGreaterEqual(len(sk), SKILL.CHECK_USES); self.assertEqual(len(self.g.casts), len(sk))
        self.assertIsNotNone(self.ses.skill.rest_until)
        basic = [r for r in bursts(rows, "ctrl") if rows.index(r) > rows.index(sk[-1])]
        self.assertGreater(len(basic), 3)
        self.assertTrue(all(dx_of(r)[1] == 70 for r in basic if dx_of(r)))   # the basic range again
        self.assertTrue(any("resting" in (r.get("skill") or "") and "no MP use seen in" in r["skill"] for r in rows))

    def test_k1_k2_and_one_key_per_burst(self):
        self.assertEqual(k1_k2(self.rows), [])
        for r in bursts(self.rows, "a") + bursts(self.rows, "ctrl"):
            self.assertEqual((r["loc"][0], r["state"]), ("PLATFORM", "ATTACK"))
            self.assertFalse({"a", "ctrl"} <= set(r["downs"]))

    def test_the_controllers_planner_config_and_the_skill_range(self):
        """the lead's condition for setting ctl.farm_cfg from the session: the controller's own per-platform planner
        config (bounds, speed-aware turn margin) never overwrites the skill range, and the range never changes the turn
        margin; every other farm value stays the original one."""
        base = FarmConfig()
        for r in self.rows:                            # every farm value but the range is the original one, every tick
            self.assertEqual(replace(r["farm_cfg"], attack_range_px=base.attack_range_px), base)
        b = self.ctl.c2_builds
        self.assertGreater(len(b), 50)
        for x in b:
            self.assertEqual(x["range"], x["farm_range"]); self.assertEqual(x["range"], x["chosen"])
            self.assertEqual(x["margin"], x["turn"]); self.assertEqual(x["turn"], x["rule"])
        self.assertEqual({x["range"] for x in b}, {70, 290})


class TestMpPotions(unittest.TestCase):
    """M6.3 on the existing potion path; the MP potion row never in a recovery episode (HP unchanged)."""
    MP_ONLY = replace(FarmConfig(), mp_potion_key="end", mp_potion_pct=20.0)

    def test_sent_only_fresh_and_below_the_level(self):
        r = Rig(cfg=self.MP_ONLY)
        r.step(3, mp=50); self.assertEqual(taps(r.kb, "end"), 0)
        r.step(2, mp=15, age=0.5); self.assertEqual(taps(r.kb, "end"), 0)    # an old frame (> max_obs_age_s)
        r.step(1, mp=15); self.assertEqual(taps(r.kb, "end"), 1)
        r.step(3, mp=15); self.assertEqual(taps(r.kb, "end"), 1)               # judged first, never a second at once

    def test_never_in_a_recovery_episode_never_on_a_rope_in_the_air_or_unread(self):
        cases = (("PLATFORM", "FARM", Intent("RECOVER", "left", "recovery: walk", 3), "MP potion refused: recover"),
                 ("ROPE", "CLIMB", Intent("CLIMB", "up", "climbing", None), "potion refused: climb"),
                 ("PLATFORM", "JUMP", Intent("JUMP", "jump", "in the air", 3), "potion refused: jump air"))
        for loc, mode, it, why in cases:
            with self.subTest(phase=why):
                r = Rig(cfg=self.MP_ONLY, intents=[it] * 20, loc=loc, mode=mode)
                recs = r.step(5, mp=10)
                self.assertEqual(taps(r.kb, "end"), 0)
                self.assertTrue(any(why in w for rec in recs for w in rec.get("refused", [])), recs[-1])
        r = Rig(cfg=self.MP_ONLY); r.step(3, mp=UNREAD); self.assertEqual(taps(r.kb, "end"), 0)

    def test_hp_potions_in_a_recovery_episode_are_unchanged(self):
        both = replace(self.MP_ONLY, hp_potion_key="delete", hp_potion_pct=50.0)
        r = Rig(cfg=both, intents=[Intent("RECOVER", "left", "recovery: walk", 3)] * 20)
        r.step(2, hp=40, mp=10)
        self.assertEqual((taps(r.kb, "delete"), taps(r.kb, "end")), (1, 0))

    def test_policy_row(self):
        from msbot.smart_patrol.policy import Activity
        snap = snapshot(ob(1.0), False)
        for ph, ok in (("patrol", True), ("travel", True), ("jump approach", True), ("recover", False),
                       ("climb", False), ("jump air", False), ("paused", False)):
            act = Activity(ph, True, True, False, True, False, True)
            self.assertEqual(permit(snap, "mp_potion", act)[0], ok, ph)
            self.assertEqual(permit(snap, "potion", act)[0], ph in ("patrol", "travel", "jump approach", "recover"))


class TestAppConfirmation(unittest.TestCase):
    def test_the_movement_keys_never_list_the_skill_or_mp_key(self):
        from msbot.ui.farm_panel import FarmPanel
        fc = replace(SAVED, mp_potion_key="end")
        res = types.SimpleNamespace(farm_cfg=fc, combat=True, hp_potions=True, native=True, stand_jump_grab=True,
                                    located_walk=True, skill=SPEC, notes=(), seconds=300.0,
                                    session_keys=("a", "alt", "delete", "down", "end", "left", "right", "up", "z"))
        panel = types.SimpleNamespace(_map_label=lambda mid: mid)
        with live():
            text = FarmPanel.sp_confirm_text(panel, MAP, res)
        self.assertIn("Movement keys: alt, down, left, right, up.", text)
        self.assertIn("Combat skill: ON - Lucky Seven on key 'a'", text)
        self.assertIn("MP potions: ON - key 'end' below 20 % MP.", text)
        res2 = types.SimpleNamespace(**{**vars(res), "skill": None, "farm_cfg": SAVED,
                                        "session_keys": ("alt", "delete", "down", "left", "right", "up", "z")})
        with live(False, False):                       # the release constants (either build): MP not authorized
            text = FarmPanel.sp_confirm_text(panel, MAP, res2)
        self.assertIn("MP potions: off (not authorized - outstanding V1 requirement).", text)
        self.assertNotIn("Combat skill", text)


if __name__ == "__main__":
    unittest.main()
