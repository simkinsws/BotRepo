"""0.1.6 combat: written for the TEST BUILD (owner decision 2026-12-12, ms/v1-016-testbuild). Since the owner's D-a
(2026-12-13) the 0.1.6 RELEASE carries the same capabilities: the three live constants True and the app's run
authorization naming exactly the three, with TEST_BUILD None - so there is no TEST BUILD note, feature text or Start
line, and release_build builds an installer again (TestReleaseState pins that state). The rest of this module is
unchanged in meaning: what the test builds validated is what the release does.

The owner validates the combat skill, MP potions and jump attacks through the app's NORMAL flow (Farming settings ->
Connect -> Start) in an isolated test build. The test build switches the three live constants on and lets the APP's run
authorization (app_config.c2_authorize) name exactly "skill", "mp_potions" and "jump_attack"; the user's own Farming page
switches are then the only enable, fail closed:
  - the combat skill: switched on (combat.json "enabled"), on exactly one key that passes every check;
  - MP potions: the MP potion switch on (combat.json "mp_potions"), HP potions on, exactly one MP potion on a key;
  - jump attacks: the kinds saved (combat.json "jump_attack"), combat on, every key in the session and guard lists.
Every safety mechanism is unchanged, and the lab session tool's authorization is untouched: it still refuses all
three (no lab grant names them). In a test build only, TEST_BUILD is the FIRST line of the Start confirmation
(FarmPanel.sp_confirm_text, in capitals, above the "Combat skill: ON", "MP potions: ON" and "Jump attacks: ON" lines of
what the run will use), the FIRST note of every Resolved (logged at the run's start) and its own field in as_features
(summary.json), and release_build refuses every installer and distributable build of that checkout
(tests/test_release_build.TestTestBuild).
Fake keyboards only: no real key, no game, no grant."""
import re
import sys
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_smart_patrol_c2 import (BLUE, GUARD_ALL, LUCKY7, MAP, SAVED, SPEC, _Store,  # noqa: E402
                                  refuse_new_names)

from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import assembly  # noqa: E402
from msbot.smart_patrol import jump_attack as JA  # noqa: E402
from msbot.smart_patrol import skill as SKILL  # noqa: E402

TB = "0.1.6 combat test build - not for distribution"
DOC = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8}       # _Store's combat.json (skill on)
ALL_ON = dict(DOC, jump_attack=list(JA.KINDS), mp_potions=True)
CAPS = ("skill", "mp_potions", "jump_attack")


# the shipped catalog's Lucky Seven (0.1.6 C2 fixes): its close_strike_px placeholder (60, unmeasured) is
# part of the spec resolve() gives
SHIPPED = replace(SPEC, close_px=60.0)

class TestReleaseState(unittest.TestCase):
    """0.1.6 release (owner D-a, 2026-12-13): the REAL state of this checkout, nothing patched."""

    def test_the_release_state(self):
        from msbot import version
        self.assertIsNone(AC.TEST_BUILD)                                # a release checkout: no TEST BUILD
        self.assertIs(SKILL.SKILL_ATTACK_LIVE_APPROVED, True)
        self.assertIs(SKILL.MP_POTION_LIVE_APPROVED, True)
        self.assertIs(JA.JUMP_ATTACK_LIVE_APPROVED, True)
        self.assertEqual(AC.APP_C2_CAPABILITIES, CAPS)
        self.assertIs(AC.TEST_BUILD_CAPABILITIES, AC.APP_C2_CAPABILITIES)
        for cap in CAPS:                                                # the app grants exactly the three ...
            self.assertEqual(AC.c2_authorize(cap), (True, f"0.1.6: {cap} as set on the Farming page"))
        for cap in ("combat", "potions", "native", "Skill", "MP_POTIONS", "mp", "jump_attacks", " skill", "", None, 3,
                    ("skill",)):                                        # ... and refuses every other name
            with self.subTest(cap=cap):
                ok, why = AC.c2_authorize(cap)
                self.assertIs(ok, False); self.assertIn("no run authorization names", why)
        self.assertEqual((AC.skill_live(), AC.mp_live(), AC.jump_live()), (True, True, True))
        self.assertIs(AC.APP_EXPLORE_UNSEEN_APPROVED, True)
        self.assertEqual(AC.EXPLORE_NOTE, "exploration of platforms out of view (INV-80): on")
        self.assertEqual(version.VERSION, "0.1.7")                       # the 0.1.7 release line (was 0.1.6)

    def test_this_checkout_is_not_a_test_build_and_the_test_build_rule_stays(self):
        """release_build: this checkout is no TEST BUILD (an installer may be built; tests/test_release_build covers the
        build itself); with TEST_BUILD set, every installer, distributable or --check of one is still refused before
        anything runs (tests/test_release_build.TestTestBuild: the portable marker)."""
        from release_build import build as B

        def run(*a, **kw):
            raise AssertionError("nothing may run")
        self.assertIsNone(B.marked_test_build())
        with mock.patch.object(AC, "TEST_BUILD", TB):
            self.assertEqual(B.marked_test_build(), TB)
            for argv in ([], ["--check"], ["--distributable"]):
                with self.subTest(argv=argv):
                    lines = []
                    self.assertEqual(B.main(argv, out=lines.append, run=run), 11)
                    self.assertIn(B.TEST_BUILD_REFUSAL.format(what=TB), lines)


class TestResolve(_Store):
    """app_config.resolve: each capability only when its own Farming switch is on AND every check passes."""

    def test_everything_on_with_every_switch(self):
        self.write_combat(ALL_ON)
        r = self.resolve()
        self.assertIsNone(r.refusal, r.refusal)
        self.assertEqual(r.skill, SHIPPED)
        self.assertEqual((r.farm_cfg.mp_potion_key, r.jump_attack), ("end", JA.KINDS))
        self.assertTrue({"a", "end"} <= set(r.session_keys) <= set(r.release_keys), r.session_keys)
        self.assertNotIn(TB, r.notes)                                   # the release: no TEST BUILD note
        self.assertFalse(any(n.startswith(("MP potions off", "combat skill off", "jump attacks off")) for n in r.notes),
                         r.notes)
        f = r.as_features()
        self.assertIsNone(f["test_build"]); self.assertFalse([n for n in f["notes"] if "test build" in n.lower()])
        self.assertEqual((f["mp_potions"], f["skill"]["key"], f["jump_attack"]), (True, "a", list(JA.KINDS)))
        self.assertEqual((f["skill_attack_live_approved"], f["mp_potion_live_approved"], f["jump_attack_live_approved"]),
                         (True, True, True))

    def test_each_switch_alone_decides_its_capability(self):
        no_jump = {k: v for k, v in ALL_ON.items() if k != "jump_attack"}
        no_mp = {k: v for k, v in ALL_ON.items() if k != "mp_potions"}
        for name, doc, skill, mp, jump in (("skill switched off", dict(ALL_ON, enabled=False), False, True, True),
                                           ("no skill chosen", dict(ALL_ON, skill=None, enabled=False,
                                                                    passive_level=None), False, True, True),
                                           ("no jump field saved: on by default", no_jump, True, True, True),
                                           ("jump attacks switched off", dict(ALL_ON, jump_attack=[]), True, True,
                                            False),
                                           ("MP switch off", no_mp, True, False, True),
                                           ("MP switch saved off", dict(ALL_ON, mp_potions=False), True, False, True),
                                           ("only the skill (C1 / C2 file)", DOC, True, False, True),
                                           ("no combat.json", None, False, False, True)):
            with self.subTest(name):
                if doc is None:
                    self.no_combat()
                else:
                    self.write_combat(doc)
                r = self.resolve()
                self.assertIsNone(r.refusal, r.refusal); self.assertNotIn(TB, r.notes)
                self.assertEqual(r.skill is not None, skill, r.notes)
                self.assertEqual("a" in r.session_keys, skill)
                self.assertEqual(r.farm_cfg.mp_potion_key == "end" and "end" in r.session_keys, mp, r.notes)
                self.assertEqual(r.jump_attack, JA.KINDS if jump else ())
                if not mp:
                    self.assertIn(AC.MP_UNUSED_NOTE, r.notes); self.assertIn(assembly.MP_SWITCHED_OFF, r.notes)

    def test_mp_potions_need_hp_potions_and_one_mp_potion_on_a_key(self):
        self.write_combat(ALL_ON)
        r = self.resolve(request=replace(AC.RunRequest(), hp_potions=False))
        self.assertNotIn("end", r.session_keys); self.assertEqual(r.farm_cfg.mp_potion_key, "")
        self.assertIn(AC.MP_UNUSED_NOTE, r.notes); self.assertIsNotNone(r.skill)
        for items in ({"KeyA": LUCKY7}, {"KeyA": LUCKY7, "End": BLUE, "Home": BLUE}):
            with self.subTest(items=items):
                self.write_keys(items)
                r = self.resolve()
                self.assertEqual(r.farm_cfg.mp_potion_key, ""); self.assertNotIn("end", r.session_keys)
                self.assertNotIn("home", r.session_keys); self.assertIsNotNone(r.skill)

    def test_the_skill_is_off_when_its_key_fails_a_check(self):
        self.write_combat(ALL_ON)
        for name, items, guard in (("on two keys", {"KeyA": LUCKY7, "KeyS": LUCKY7, "End": BLUE}, GUARD_ALL),
                                   ("on the HP potion key", {"Delete": LUCKY7, "End": BLUE}, GUARD_ALL),
                                   ("not on a key", {"End": BLUE}, GUARD_ALL),
                                   ("a key the guard would not release", self.ITEMS,
                                    [k for k in GUARD_ALL if k != "a"])):
            with self.subTest(name):
                self.write_keys(items)
                r = self.resolve(guard=guard)
                self.assertIsNone(r.skill); self.assertNotIn("a", r.session_keys)
                self.assertTrue(any(n.startswith("combat skill off") for n in r.notes), r.notes)
                self.assertEqual(r.farm_cfg.mp_potion_key, "end"); self.assertEqual(r.jump_attack, JA.KINDS)

    def test_combat_off_means_no_skill_and_no_jump_attack(self):
        self.write_combat(ALL_ON)
        r = self.resolve(request=replace(AC.RunRequest(), combat=False))
        self.assertIsNone(r.skill); self.assertEqual(r.jump_attack, ()); self.assertNotIn("a", r.session_keys)
        self.assertIn("end", r.session_keys)                                            # MP potions: HP potions on
        self.assertNotIn(TB, r.notes)


class TestStartConfirmation(_Store):
    """the Start confirmation of a REAL resolve() (a throwaway data folder: Lucky Seven on A, a Blue Potion on End, the
    skill, the MP potion switch and all three jump attack kinds saved; the map's attack Z and HP potion Delete)."""

    def test_every_on_line_and_no_test_build_line(self):
        """0.1.6 release (owner D-a): TEST_BUILD None, so no TEST BUILD line - the first line is the run's own; the
        exploration line (INV-80, combat on) is exactly the release's."""
        from msbot.ui.farm_panel import FarmPanel
        self.write_combat(ALL_ON)
        res = self.resolve()
        self.assertIsNone(res.refusal, res.refusal)
        self.assertIsNone(AC.TEST_BUILD)
        text = FarmPanel.sp_confirm_text(types.SimpleNamespace(_map_label=lambda mid: mid), MAP, res)
        lines = text.split("\n")
        self.assertNotIn("TEST BUILD", text.upper())
        self.assertEqual(lines[0], f"Smart Patrol WITH GAME INPUT on {MAP} for 5 minutes.")
        self.assertIn("Exploration of platforms out of view (INV-80): ON.", lines)
        self.assertFalse([ln for ln in lines if ln.startswith("Exploration") and
                          ln != "Exploration of platforms out of view (INV-80): ON."], lines)
        self.assertIn("Combat: ON - attack key 'z', monsters from R-B8 (with monster goals, rope jumps and progress "
                      "goals).", lines)
        self.assertIn("HP potions: ON - key 'delete' below 50 % HP.", lines)
        self.assertIn(f"Combat skill: ON - Lucky Seven on key 'a', range {SPEC.range_text}; the attack key when MP is "
                      f"low or unread.", lines)
        self.assertIn("MP potions: ON - key 'end' below 20 % MP.", lines)
        self.assertIn("Jump attacks: ON (jump key Alt).", lines)                       # one switch: no kind names
        off = [ln for ln in lines if ": off" in ln or re.match(r"[A-Z][^:]* off \(", ln)]
        self.assertEqual(off, [], lines)                                                    # no capability is off
        move = next(ln for ln in lines if ln.startswith("Movement keys: "))[len("Movement keys: "):-1].split(", ")
        self.assertEqual(move, ["alt", "down", "left", "right", "up"])
        for key in ("a", "end", "z", "delete"):                                            # skill, MP, attack, HP
            self.assertNotIn(key, move)
        self.assertEqual(lines[-1], "Start?")


class TestAppRun(_Store):
    def test_the_start_recheck_passes_and_the_session_is_built_with_them(self):
        from msbot import geometry_catalog as GC
        from msbot.farm.input import InputEngine
        from msbot.smart_patrol import app_run as AR
        from test_smart_patrol_app_run_input import FakeRb8
        from test_smart_patrol_stage2 import FakeKeyboard, FastEStop
        self.write_combat(ALL_ON)
        res = self.resolve()
        run = AR.SmartPatrolRun(lambda: None, GC.Catalog(GC.ROOT), MAP, FastEStop())
        run.prepare(AR.INPUT_MODE, engine=InputEngine(FakeKeyboard(), lambda: True, FastEStop()), resolved=res,
                    rb8=FakeRb8())
        self.addCleanup(run.stop, "test end")
        cfg = run.session.ex.cfg
        self.assertEqual((cfg.skill, cfg.jump_attack), (SHIPPED, JA.KINDS))
        self.assertIs(cfg.authorize, AR._app_authorize)
        self.assertEqual(cfg.session_keys, res.session_keys)
        self.assertEqual(AR._app_authorize(JA.CAPABILITY)[0], True)                     # asked at execution: granted


class TestLabPathStillRefuses(_Store):
    """The lab session tool keeps its own authorization (no lab grant names the three): unchanged by the test build
    and by the 0.1.6 release (owner D-a; tests/test_smart_patrol_tool.TestGates pins the rule itself)."""
    A = types.SimpleNamespace(map=MAP, parent_pid=4242)
    BATCH = {"MSBOT_LAB_BATCH": "1"}

    def test_c2_and_jump_attacks_are_refused_on_the_real_window(self):
        from tools import smart_patrol_session as T
        self.write_combat(ALL_ON)
        for cap in ("skill", "mp_potions"):
            with self.subTest(cap=cap):
                ok, why = T.c2_authorized(cap, self.A, True, env=self.BATCH, batch_check=refuse_new_names)
                self.assertFalse(ok); self.assertIn(f"no run authorization names {cap!r}", why)
                self.assertFalse(T.c2_authorized(cap, self.A, True, env={}, batch_check=lambda *x: None)[0])
        with mock.patch("msbot.map_settings.load", return_value=(SAVED, "map settings")):
            cfg, c, p, notes, keys = assembly.effective_config(self.store, MAP, True, True, GUARD_ALL, hp_only=True,
                                                               attack_key="z")
            out = T.c2_extras(self.store, cfg, c, p, notes, GUARD_ALL, self.A, True, None, env=self.BATCH,
                              batch_check=refuse_new_names)
        self.assertIsNone(out[1]); self.assertEqual(out[4], ())                         # no skill, no MP potion
        kinds, note, auth = T.jump_attack_setup(JA.KINDS, True, keys, GUARD_ALL, self.A, True, None, env=self.BATCH,
                                                batch_check=refuse_new_names)
        self.assertEqual((kinds, auth), ((), None)); self.assertIn("no run authorization names 'jump_attack'", note)


if __name__ == "__main__":
    unittest.main()
