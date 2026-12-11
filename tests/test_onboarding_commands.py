"""Release 0.1.3, package W2: the onboarding wizard's bridge commands (msbot/ui/onboarding_commands.py).

OFFLINE ONLY: a temporary data folder, synthetic profiles shaped like the real ones (tests/test_readiness_013: the
installed 0.1.2 one with feet offset 0 and the development one with feet 60), the REAL readiness core
(msbot.readiness.evaluate) and a fake controller whose FarmPanel.sp_readiness returns that report. No capture, no key,
no window."""
import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from msbot import character_profile as CP  # noqa: E402
from msbot import config as CFG  # noqa: E402
from msbot import map_settings as MS  # noqa: E402
from msbot import readiness as RD  # noqa: E402
from msbot.config import ConfigStore, character_key  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import SCAN  # noqa: E402
from msbot.observation import Status  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.ui import onboarding_commands as OB  # noqa: E402
from msbot.ui.command_bridge import Rejected  # noqa: E402
from tests.test_f13_app_wiring import FSOE  # noqa: E402
from tests.test_map_settings import saved_before_m1  # noqa: E402
from tests.test_readiness_013 import NOW, development, installed, obs  # noqa: E402

LOADED = SimpleNamespace(cat=SimpleNamespace(references_for_map=lambda mid: ("ok", [{}] * 3)), error=None)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class _Base(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d)
        self.pushes = []
        self.clock = Clock()
        self.ctx = SimpleNamespace(controller=None, push=lambda ch, p: self.pushes.append((ch, p)))
        self.h = OB.handlers(self.ctx, store=self.store, clock=self.clock)

    def resolved(self, **req):
        saved_before_m1(self.store, FSOE, replace(FarmConfig(), key_attack="ctrl", hp_potion_key="delete",
                                                  hp_potion_pct=50.0))                   # a configured user's (M-1)
        return AC.resolve(self.store, FSOE, AC.RunRequest(**req), "ctrl", sorted(SCAN))

    def report(self, profile, **kw):
        args = dict(obs=obs(), connected=True, now=NOW, client={"label": "Cosmic"}, map_id=FSOE, map_geometry=True,
                    map_status="ok", map_label="The Forest South of Ellinia (100040000)", rb8=LOADED)
        if "resolved" not in kw:
            args["resolved"] = self.resolved()
        args.update(kw)
        return RD.evaluate(profile, **args)

    def open_map(self, profile, game_input=(True, None), **kw):
        """Phase "main": a controller with this profile; its FarmPanel.sp_readiness returns the real report. Asked with
        check_input=True (review M-3), it carries game_input - FarmPanel.sp_game_input's answer: (True, None), game
        input available (the lab: no item, the report as before), by default; c.asked records each call's arguments."""
        c = SimpleNamespace(store=self.store, profile=profile, game_input=game_input, asked=[])

        def sp_readiness(**a):
            c.asked.append(a)
            return self.report(c.profile, **kw, **({"game_input": c.game_input} if a.get("check_input") else {}))
        c.farm = SimpleNamespace(sp_readiness=sp_readiness)
        self.ctx.controller = c
        return c

    def cmd(self, name, **a):
        return self.h[f"onboarding.{name}"](a)

    def state(self):
        self.cmd("state")
        ch, s = self.pushes[-1]
        self.assertEqual(ch, "onboarding")
        return s

    def saved(self):
        f = Path(self.store.root) / "config.json"
        return json.loads(f.read_text(encoding="utf-8")).get("onboarding") if f.is_file() else None


class TestRegistration(unittest.TestCase):
    def test_commands_and_phase(self):
        h = OB.handlers(SimpleNamespace(controller=None, push=lambda *a: None))
        self.assertEqual(sorted(h), ["onboarding.complete", "onboarding.open", "onboarding.progress",
                                     "onboarding.state"])
        self.assertIs(OB.ANY_PHASE, True)
        obj = h["onboarding.state"].__self__
        for attr in ("farm_start_blocked", "calib", "wizard"):          # host.farm_block_reason: never blocks a start
            self.assertFalse(hasattr(obj, attr), attr)

    def test_step_tables_follow_readiness(self):
        self.assertEqual(tuple(OB.STEP_ITEMS), RD.STEPS)
        self.assertEqual(OB.PRE_STEPS + OB.NEEDS_MAIN, RD.STEPS)
        ids = {i["id"] for i in RD.evaluate(installed(), obs=obs(), connected=True, now=NOW)["items"]}
        named = {i for v in OB.STEP_ITEMS.values() for i in v}
        self.assertLessEqual(named | set(OB.PROFILE_ITEMS) | set(OB.AUTO_ITEMS), ids)
        # every item a wizard step can fix is shown by that step (character_name may point at the feet first)
        for p in (installed(), development(), CFG.Profile()):
            for i in RD.evaluate(p, obs=None, connected=False, now=NOW)["items"]:
                if i["fix"] and i["id"] in named and i["id"] != "character_name":
                    self.assertIn(i["id"], OB.STEP_ITEMS[i["fix"]], i)


class TestPersistence(_Base):
    def test_progress_is_saved_in_config_json_with_its_own_writer(self):
        self.assertIn(OB.KEY, CFG.OWN_APP_KEYS)
        self.assertEqual(self.cmd("progress", step="welcome", done=True), "welcome done")
        self.assertEqual(self.saved()["done"], ["welcome"])
        self.cmd("progress", step="connection", done=True)
        self.cmd("progress", step="welcome", done=False)
        self.assertEqual(self.saved()["done"], ["connection"])
        self.assertEqual(OB.read_record(ConfigStore(self.store.root))["done"], ["connection"])   # a new reader

    def test_a_stale_copy_of_the_app_settings_never_undoes_it(self):
        stale = self.store.load_app()                       # MainWindow.__init__ keeps this copy for its whole life
        self.cmd("progress", step="welcome", done=True)
        self.cmd("progress", step="map", done=True)
        self.store.save_app(dict(stale, window_title="MapleStory", active_profile=FSOE))   # save_profile / closeEvent
        self.assertEqual(self.saved()["done"], ["welcome", "map"])
        self.assertEqual(self.store.load_app()["active_profile"], FSOE)                   # the other values were saved

    def test_an_unreadable_record_counts_as_not_saved(self):
        for raw in ("x", 5, [], {"done": "welcome"}, {"done": ["nope", 3, "feet"], "completed": "yes", "head": 7}):
            self.store.set_app_value(OB.KEY, raw)
            rec = OB.read_record(self.store)
            self.assertFalse(rec["completed"]); self.assertIsNone(rec["head"])
            self.assertTrue(set(rec["done"]) <= {"feet"}, raw)


class TestArguments(_Base):
    def test_step_ids_and_values_are_checked(self):
        for a in ({}, {"step": "welcome"}, {"done": True}, {"step": "welcome", "done": True, "x": 1},
                  {"step": "Welcome", "done": True}, {"step": 3, "done": True}, {"step": "welcome", "done": 1},
                  {"step": "welcome", "done": "true"}, {"step": "final", "done": True}):
            with self.assertRaises(Rejected, msg=a):
                self.h["onboarding.progress"](a)
        for a in ({"step": "nope"}, {"step": None}, {"x": 1}):
            with self.assertRaises(Rejected, msg=a):
                self.h["onboarding.open"](a)
        for name in ("state", "complete"):
            with self.assertRaises(Rejected):
                self.h[f"onboarding.{name}"]({"x": 1})
        self.assertIsNone(self.saved())                    # nothing was written

    def test_map_steps_are_refused_while_the_chooser_shows(self):
        for step in OB.NEEDS_MAIN:
            if step == "final":
                continue
            with self.assertRaises(Rejected, msg=step):
                self.cmd("progress", step=step, done=True)
        self.open_map(development())
        self.assertEqual(self.cmd("progress", step="feet", done=True), "feet done")


class TestFirstRun(_Base):
    def test_a_new_user_before_the_map_starts_at_welcome(self):
        s = self.state()
        self.assertEqual((s["phase"], s["auto_open"], s["start"]), ("pre_main", True, "welcome"))
        self.assertIn("Character head needs your map open", s["start_note"])
        self.assertEqual(s["report"]["scope"], "profile")
        self.assertEqual([i["id"] for i in s["report"]["items"]], list(OB.PROFILE_ITEMS))
        self.assertTrue(all(i["scope"] == "profile" for i in s["report"]["items"]))
        self.assertIsNone(s["report"]["start_ok"])
        self.assertFalse(s["can_finish"]); self.assertTrue(s["finish_note"])
        self.assertEqual([x["id"] for x in s["steps"]], list(RD.STEPS))
        self.assertEqual(next(x for x in s["steps"] if x["id"] == "appearance")["state"], "failing")
        self.assertEqual(next(x for x in s["steps"] if x["id"] == "name")["level"], "required")   # INV-78 D-2
        self.cmd("progress", step="welcome", done=True); self.cmd("progress", step="connection", done=True)
        self.assertEqual(self.state()["start"], "map")

    def test_a_saved_valid_character_before_the_map_is_not_forced(self):
        CP.store(self.store).save_profile(CP.character_only(development()))
        s = self.state()
        self.assertFalse(s["auto_open"], s["report"])
        self.assertEqual(next(i for i in s["report"]["items"] if i["id"] == "hp_bar")["status"], RD.NOT_VERIFIED)

    def test_the_installed_feet_0_profile_opens_at_the_feet(self):
        self.open_map(installed())
        s = self.state()
        self.assertEqual((s["phase"], s["auto_open"], s["start"], s["start_note"]), ("main", True, "feet", None))
        feet = next(x for x in s["steps"] if x["id"] == "feet")
        self.assertEqual((feet["state"], feet["items"]), ("failing", ["character_feet"]))
        self.assertEqual(next(x for x in s["steps"] if x["id"] == "appearance")["state"], "done")   # valid: shown done
        self.assertEqual(s["steps"][-1]["state"], "failing")
        self.assertIn("character_feet", s["finish_blocking"]); self.assertFalse(s["can_finish"])

    def test_a_valid_development_setup_is_never_forced(self):
        self.open_map(development())
        s = self.state()
        self.assertFalse(s["auto_open"]); self.assertFalse(s["completed"])
        self.assertTrue(s["can_finish"], s["finish_blocking"])
        self.assertEqual(s["start"], "final")
        # not connected: a state of the moment, never a reason to force the wizard (K-3); it starts at the connection
        self.open_map(development(), obs=None, connected=False)
        s = self.state()
        self.assertFalse(s["auto_open"]); self.assertEqual(s["start"], "connection")
        self.assertFalse(s["can_finish"])

    def test_a_recorded_completion_does_not_hide_a_broken_setup(self):
        self.open_map(development())
        self.cmd("complete")
        self.open_map(installed())
        self.assertTrue(self.state()["auto_open"])

    def test_the_name_tag_is_required(self):
        """INV-78 (owner D-2, 2026-12-11; was 'recommended and can be skipped'): Smart Patrol's rope position is
        measured from the name tag, so the step is required and keeps Finish closed until it is set."""
        p = development()
        p = replace(p, templates={k: v for k, v in p.templates.items() if k != character_key("name")})
        self.open_map(p)
        s = self.state()
        name = next(x for x in s["steps"] if x["id"] == "name")
        self.assertEqual((name["state"], name["level"]), ("failing", "required"))
        self.assertFalse(s["can_finish"]); self.assertIn("character_name", s["finish_blocking"])
        self.cmd("progress", step="name", done=True)                       # marking it done never skips it
        self.assertEqual(next(x for x in self.state()["steps"] if x["id"] == "name")["state"], "failing")
        # no completion recorded and the profile is not valid: the first-run rule opens the wizard AT the name step
        self.assertEqual((s["auto_open"], s["start"]), (True, "name"))


class TestOpen(_Base):
    def test_open_at_a_step_in_each_phase(self):
        self.assertEqual(self.cmd("open", step="feet"),
                         "setup opens at welcome (Character feet needs your map open: choose your map in the Map step "
                         "first.)")
        s = self.pushes[-1][1]
        self.assertEqual((s["request"]["id"], s["request"]["step"]), (1, "welcome"))
        self.assertEqual(self.cmd("open", step="connection"), "setup opens at connection")
        self.open_map(installed())
        self.assertEqual(self.cmd("open", step="keys"), "setup opens at keys")
        self.assertEqual(self.cmd("open"), "setup opens at feet")             # no step: the start step
        self.assertEqual(self.pushes[-1][1]["request"], {"id": 4, "step": "feet", "note": None})

    def test_a_request_is_shown_for_a_short_time_only(self):
        self.cmd("open", step="map")
        self.assertIsNotNone(self.state()["request"])
        self.clock.t += OB.REQUEST_S + 0.1
        self.assertIsNone(self.state()["request"])                         # a reloaded page does not reopen it


class TestComplete(_Base):
    def test_refused_while_the_chooser_shows(self):
        with self.assertRaises(Rejected):
            self.cmd("complete")
        self.assertIsNone(self.saved())

    def refused(self, first):
        """complete is refused naming `first` (an item label) first; nothing is recorded; Finish is shown closed."""
        with self.assertRaises(Rejected) as e:
            self.cmd("complete")
        self.assertTrue(str(e.exception).startswith(f"setup not complete - {first}: "), str(e.exception))
        self.assertIsNone(self.saved())
        s = self.pushes[-1][1]
        self.assertFalse(s["completed"]); self.assertFalse(s["can_finish"])
        return str(e.exception), s

    def test_refused_while_a_mandatory_item_is_not_ready(self):
        self.open_map(installed())
        why, s = self.refused("Character feet")
        self.assertEqual(s["finish_blocking"], ["character_feet"])
        self.assertNotIn("more item", why)

    def test_refused_with_an_action_required_item(self):
        """(a): a mandatory item action_required (here the connection) means start_ok is False: refused, even though
        every calibration item is ready."""
        self.open_map(development(), connected=False)
        rep = self.ctx.controller.farm.sp_readiness()
        self.assertFalse(rep["start_ok"]); self.assertEqual(rep["blocking"], ["connection"])
        self.assertTrue(all(i["status"] == RD.READY for i in rep["items"] if i["id"] in OB.FINISH_ITEMS))
        _, s = self.refused("Game connection")
        self.assertEqual(s["finish_blocking"], ["connection"])

    def test_refused_with_a_calibration_item_not_ready(self):
        """(b): head, feet, HP bar and MP bar must each be READY; action_required or not_verified both refuse."""
        p = development()
        no_right = replace(p, templates={k: v for k, v in p.templates.items() if k != character_key("right")})
        cases = [("character_head", "Character head (left and right)", no_right, {}),
                 ("character_feet", "Character feet", installed(), {}),
                 ("hp_bar", "HP bar", replace(p, vitals=replace(p.vitals, hp_rect=None)), {}),
                 ("mp_bar", "MP bar", replace(p, vitals=replace(p.vitals, mp_rect=None)), {}),
                 ("hp_bar", "HP bar", p, {"obs": obs(hp=None, hp_status=Status.NOT_FOUND)}),
                 ("mp_bar", "MP bar", p, {"obs": obs(mp=None, mp_status=Status.EMPTY_OR_MISALIGNED)})]
        for iid, label, profile, kw in cases:
            with self.subTest(iid, **{k: "set" for k in kw}):
                self.open_map(profile, **kw)
                st = next(i for i in self.ctx.controller.farm.sp_readiness()["items"] if i["id"] == iid)["status"]
                self.assertNotEqual(st, RD.READY)
                _, s = self.refused(label)
                self.assertEqual(s["finish_blocking"][0], iid)

    def test_a_bar_not_read_yet_blocks_but_not_verified_elsewhere_does_not(self):
        """Capture running, no picture yet: start_ok holds (nothing action_required); the connection and minimap are
        not_verified (never blocking), the HP and MP bars are not READY, so (b) refuses, naming the HP bar first."""
        self.open_map(development(), obs=None, connected=True)
        rep = self.ctx.controller.farm.sp_readiness()
        self.assertTrue(rep["start_ok"])
        self.assertEqual(next(i for i in rep["items"] if i["id"] == "connection")["status"], RD.NOT_VERIFIED)
        why, s = self.refused("HP bar")
        self.assertEqual(s["finish_blocking"], ["hp_bar", "mp_bar"])
        self.assertIn("(1 more item to fix)", why)
        self.assertNotIn("Game connection", why)

    def test_accepted_with_a_not_verified_item_and_everything_else_ready(self):
        """A mandatory item not_verified (the map confirmed only at Start) never blocks: start_ok and the calibration
        items ready, so Finish is open and completion is recorded."""
        self.open_map(development(), map_status="off")
        rep = self.ctx.controller.farm.sp_readiness()
        self.assertEqual(next(i for i in rep["items"] if i["id"] == "map")["status"], RD.NOT_VERIFIED)
        self.assertTrue(rep["start_ok"])
        s = self.state()
        self.assertTrue(s["can_finish"], s["finish_blocking"]); self.assertEqual(s["finish_blocking"], [])
        self.assertEqual(self.cmd("complete"), "setup complete")
        self.assertTrue(self.saved()["completed"])

    def test_the_rule_on_a_report(self):
        """finish_open / finish_ok on a report alone: start_ok False never finishes, a missing calibration item counts as
        not ready."""
        rep = self.report(development())
        self.assertTrue(OB.finish_ok(rep)); self.assertIsNone(OB.finish_refusal(rep))
        self.assertFalse(OB.finish_ok(dict(rep, start_ok=False)))
        self.assertEqual(OB.finish_refusal(dict(rep, start_ok=False)), "setup not complete - Smart Patrol cannot start yet")
        self.assertFalse(OB.finish_ok(dict(rep, start_ok=None)))
        short = dict(rep, items=[i for i in rep["items"] if i["id"] != "mp_bar"])
        self.assertEqual([i["id"] for i in OB.finish_open(short)], ["mp_bar"]); self.assertFalse(OB.finish_ok(short))

    def test_recorded_when_every_mandatory_item_is_ready(self):
        self.open_map(development())
        self.assertEqual(self.cmd("complete"), "setup complete")
        rec = self.saved()
        self.assertTrue(rec["completed"]); self.assertIn("final", rec["done"]); self.assertIsNotNone(rec["head"])
        s = self.pushes[-1][1]
        self.assertTrue(s["completed"]); self.assertEqual(s["steps"][-1]["state"], "done")

    def test_a_failing_report_never_completes(self):
        c = self.open_map(development())
        c.farm.sp_readiness = lambda **a: 1 / 0
        with self.assertLogs("msbot.ui.onboarding", "ERROR"), self.assertRaises(Rejected):
            self.cmd("complete")
        self.assertIsNone(self.saved())
        with self.assertLogs("msbot.ui.onboarding", "ERROR"):
            s = self.state()
        self.assertFalse(s["can_finish"]); self.assertIn("readiness check failed", s["error"])


class TestGameInput(_Base):
    """Review M-3 (2026-12-10): the wizard's report asks with game input (sp_readiness(check_input=True)); where the
    Start would be refused because the build sends no game input, the Final check never says "Setup complete" and
    Finish is refused naming it; the first-run opening and the steps are unchanged (game input is no setup step)."""
    OFF = (False, "Smart Patrol cannot send game input here: the signed-in account is not an administrator: lab input "
                  "needs the administrator account. No input is sent.")

    def test_the_lab_finishes_as_before(self):
        c = self.open_map(development())
        s = self.state()
        self.assertTrue(s["can_finish"]); self.assertNotIn("game_input", [i["id"] for i in s["report"]["items"]])
        self.assertEqual(c.asked[-1], {"check_input": True})
        self.assertEqual(self.cmd("complete"), "setup complete")

    def test_not_available_never_reads_setup_complete(self):
        c = self.open_map(development())
        lab = self.state()                                               # the same setup in the lab
        c.game_input, c.asked = self.OFF, []
        s = self.state()
        self.assertEqual(c.asked, [{"check_input": True}])
        self.assertFalse(s["can_finish"]); self.assertEqual(s["finish_blocking"], ["game_input"])
        self.assertEqual((s["auto_open"], s["start"], s["steps"][:-1]), (lab["auto_open"], lab["start"],
                                                                         lab["steps"][:-1]))
        self.assertNotEqual(s["steps"][-1]["state"], "done")
        with self.assertRaisesRegex(Rejected, "setup not complete - Game input: Not available in this version"):
            self.cmd("complete")
        self.assertIsNone(self.saved())
        c.game_input = (None, "no game window is selected")             # before Connect: only the window checks left
        s = self.state()
        self.assertTrue(s["can_finish"], s["finish_blocking"])
        self.assertEqual(next(i for i in s["report"]["items"] if i["id"] == "game_input")["status"], RD.NOT_VERIFIED)


class TestHeadChange(_Base):
    def test_feet_and_name_are_redone_after_a_head_change(self):
        c = self.open_map(development())
        for step in ("appearance", "feet", "name"):
            self.cmd("progress", step=step, done=True)
        self.cmd("complete")
        before = self.saved()
        self.assertEqual(before["done"], ["appearance", "feet", "name", "final"])
        other = np.full_like(c.profile.template(character_key("left")), 77)
        c.profile = c.profile.with_template(character_key("left"), other)     # a new head crop (calib.save)
        s = self.state()
        self.assertEqual(s["redo"], list(RD.redo_after("appearance")))
        self.assertEqual(s["done"], ["appearance"])
        self.assertFalse(s["completed"])
        self.assertEqual(self.saved(), before)                              # state stays read-only
        self.cmd("progress", step="appearance", done=True)                  # the next write corrects the record
        rec = self.saved()
        self.assertEqual((rec["done"], rec["completed"]), (["appearance"], False))
        self.assertEqual(rec["head"], OB.head_print(c.profile))
        self.assertEqual(self.state()["redo"], [])
        self.cmd("progress", step="feet", done=True)
        self.assertEqual(self.saved()["done"], ["appearance", "feet"])

    def test_the_same_head_keeps_everything(self):
        c = self.open_map(development())
        self.cmd("progress", step="feet", done=True)
        c.profile = replace(c.profile, character=replace(c.profile.character, feet_offset=61))   # feet only
        s = self.state()
        self.assertEqual((s["redo"], s["done"]), ([], ["feet"]))

    def test_fingerprint(self):
        p = development()
        self.assertIsNone(OB.head_print(CFG.Profile()))
        self.assertEqual(OB.head_print(p), OB.head_print(development()))
        left_only = replace(p, templates={k: v for k, v in p.templates.items() if k != character_key("right")})
        self.assertNotEqual(OB.head_print(p), OB.head_print(left_only))


if __name__ == "__main__":
    unittest.main()
