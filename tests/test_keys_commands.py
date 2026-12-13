"""Keyboard Mapping C-3 (2026-12-09; spec revision 3.3 sections 5.2-5.4, D-2, D-6 (a), D-7 (c)): msbot.ui.keys_commands
- keys.catalog / keys.state / keys.save through the REAL CommandBridge and the shell's ExtensionContext, with a fake
controller (no window, no capture, no game, no input, no guard). The outcomes travel as JSON: verified as the normal
reply (ok true), refused / not_saved / unverified as Rejected(<json>) (ok false, the command's id kept)."""
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from msbot import character_keys as CK
from msbot import character_profile as CP
from msbot import map_settings as MS
from msbot.farm.config import FarmConfig
from msbot.ui import command_bridge as CB
from msbot.ui import keys_commands as KC
from msbot.ui.shell import host as H

LAY, CAT = CK.layout(), CK.catalog()
N = {x.id: x.n for x in CAT.items}
LUCKY7, HASTE, DEX = "skill_4001344", "skill_4101004", "consume_2002000"    # C-6: Lucky Seven, Haste, an "other" item


def items(**cells):
    out = [0] * len(LAY.codes)
    for code, i in cells.items():
        out[LAY.index[code]] = N[i]
    return out


def args(**kw):
    a = {"target": "character", "layout": LAY.version, "catalog": CAT.version, "base_rev": 0, "attack_key": "ctrl",
         "hp_potion_key": "delete", "hp_potion_pct": 50, "items": [0] * len(LAY.codes)}
    a.update(kw)
    return a


class FakeFarm:
    def __init__(self):
        self.cfg, self.loop, self.sp_map = FarmConfig(), None, (None, "no Smart Patrol map")
        self.game_input = (True, None)                  # FarmPanel.sp_game_input: available (the lab, connected)

    def sp_game_input(self):
        if isinstance(self.game_input, Exception):
            raise self.game_input
        return self.game_input

    def window_cfg(self):
        return self.cfg

    def smart_patrol_map(self):
        return self.sp_map


class _Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "character").mkdir()                       # a data folder with a character profile (CP.enabled)
        self.store = NS(root=self.root)
        self.model = NS(sp_combat=True, sp_hp_potions=True, attack_key="ctrl")
        self.c = NS(store=self.store, farm=FakeFarm(), settings_model=self.model, map_id=None)
        self.pushed, self.replies, self.t = [], [], [0.0]
        shell = NS(map=NS(classic=self.c), push=lambda ch, p: self.pushed.append((ch, p)), later=lambda ms, fn: fn())
        self.ctx = H.ExtensionContext(shell)
        self.b = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])
        self.b.extend("keys", KC.handlers(self.ctx), any_phase=KC.ANY_PHASE)
        self.b.attach(NS(app=NS(), classic=self.c), None)

    def cmd(self, name, a=None, rid=1):
        self.t[0] += 0.2
        self.b.handle(json.dumps({"id": rid, "cmd": name, "args": {} if a is None else a}))
        return self.replies[-1]

    def save(self, rid=7, **kw):
        r = self.cmd("keys.save", args(**kw), rid)
        self.assertEqual(r["id"], rid)
        return r["ok"], json.loads(r["detail"])

    def last(self, channel):
        return [p for ch, p in self.pushed if ch == channel][-1]

    def state(self):
        self.assertTrue(self.cmd("keys.state")["ok"])
        return self.last(KC.STATE_CHANNEL)

    def map_file(self, mid, **kw):
        MS.save(self.store, mid, replace(FarmConfig(), **kw), source="test")


class TestRegistration(_Base):
    def test_the_commands_and_the_phase_rule(self):
        self.assertEqual(set(KC.handlers(self.ctx)), {"keys.catalog", "keys.state", "keys.save", "keys.capture",
                                                      "keys.scan", "keys.import_drop"})   # C-7 / C-9; INV-67: no file
        self.assertIs(KC.ANY_PHASE, False)
        self.assertIn(("msbot.ui.keys_commands", False), H.EXTENSIONS)
        self.b.detach()
        for name in ("keys.catalog", "keys.state", "keys.save", "keys.capture", "keys.scan"):
            self.assertIn("open a map first", self.cmd(name)["detail"], name)
        self.assertEqual(self.pushed, [])
        self.assertTrue(self.cmd("keys.import_drop")["ok"])        # C-7: the one exemption (bridge DROP_ANY_STATE)
        self.assertIn("not allowed", self.cmd("keys.import_file")["detail"])         # INV-67: the file source is gone

    def test_catalog_and_state_take_no_arguments(self):
        for name in ("keys.catalog", "keys.state"):
            r = self.cmd(name, {"x": 1}); self.assertFalse(r["ok"]); self.assertIn("no arguments", r["detail"])


class TestCatalog(_Base):
    def test_the_single_source_the_page_encodes_with(self):
        r = self.cmd("keys.catalog"); self.assertTrue(r["ok"], r)
        self.assertEqual(r["detail"], "catalog sent (ansi104.1, items.5, 871 icons)")  # pushed, never in the reply
        p = self.last(KC.CATALOG_CHANNEL)
        self.assertEqual(p["layout"], {"version": "ansi104.1", "codes": list(LAY.codes)})
        self.assertEqual(len(p["layout"]["codes"]), 103); self.assertNotIn("F12", p["layout"]["codes"])
        self.assertEqual(p["catalog"]["version"], "items.5")
        self.assertEqual([x["id"] for x in p["catalog"]["items"]], [x.id for x in CAT.items])
        self.assertEqual(p["codes"], CK.BACKEND_CODE); self.assertEqual(p["reserved"], ["F12"])
        self.assertEqual(p["attack_label"]["functions"], ["attack"]); self.assertEqual(p["attack_label"]["kinds"], ["skill"])
        self.assertFalse(p["provisional"])
        json.dumps(p)

    def test_each_item_carries_its_verified_original_icon(self):
        """C-6: `art` is the item's PNG from the verified pack as a data URL, or null (a generic or retired entry: the
        page's generic icon). The whole catalog is ONE push, measured here against the picture limit."""
        self.cmd("keys.catalog")
        items = self.last(KC.CATALOG_CHANNEL)["catalog"]["items"]
        art = CK.icon_art()
        for x, y in zip(items, CAT.items):
            self.assertEqual(x["art"], art[y.art] if y.art else None, y.id)
            self.assertEqual({k: v for k, v in x.items() if k != "art"}, y.to_json())
        self.assertEqual(sum(1 for x in items if x["art"]), 871)
        self.assertTrue(all(x["art"].startswith("data:image/png;base64,") for x in items if x["art"]))
        self.assertEqual([x["id"] for x in items if not x["art"] and not x["retired"]],
                         ["other_skill", "other_buff", "other_potion"])
        size = len(H.push_js(KC.CATALOG_CHANNEL, self.last(KC.CATALOG_CHANNEL)))
        self.assertLess(size, KC.B64_MAX)                       # measured 2026-12-09: 1,197,853 characters

    def test_without_the_pack_every_item_has_no_art_and_nothing_fails(self):
        """A missing pack (or file, or hash): the same catalog, `art` null everywhere it is missing, no error."""
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(CK, "icon_art", lambda: CK.load_icon_art(d / "no_icons")):
            r = self.cmd("keys.catalog")
        self.assertEqual((r["ok"], r["detail"]), (True, "catalog sent (ansi104.1, items.5, 0 icons)"))
        items = self.last(KC.CATALOG_CHANNEL)["catalog"]["items"]
        self.assertEqual(([x["id"] for x in items], {x["art"] for x in items}), ([x.id for x in CAT.items], {None}))


class TestState(_Base):
    def test_no_file_reports_the_keys_in_use_today(self):
        s = self.state()
        self.assertEqual((s["rev"], s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"], s["first_from"]),
                         (0, "ctrl", "", 50.0, "defaults"))
        self.assertEqual((s["profile"], s["error"], s["running"], s["items"], s["marks"]), (True, None, False, {}, {}))
        self.assertEqual(s["allowed"]["attack"], ["ctrl", "shift", "space", "z", "x", "c", "a", "s", "d"])
        self.assertIs(s["suggestions"], False)              # C-9: no game client identified in this test
        self.assertEqual(s["fixed"], {"left": "left", "right": "right", "up": "up", "down": "down", "jump": "alt"})
        self.assertEqual((s["reserved"], len(s["pressable"]), s["max_hp_pct"], s["min_hp_pct"]), (["F12"], 38, 95, 30.0))
        self.assertEqual(s["defaults"], {"attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": 50.0})
        self.assertNotIn("detail", s)
        self.map_file("100040000", key_attack="z", hp_potion_key="end", hp_potion_pct=45.0)
        self.c.map_id = "100040000"
        s = self.state()                                                  # the window map's saved keys
        self.assertEqual((s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"], s["first_from"]),
                         ("z", "end", 45.0, "map settings 100040000"))
        self.map_file("104040000", key_attack="x", hp_potion_key="home", hp_potion_pct=60.0)
        self.c.farm.sp_map = ("104040000", None)
        s = self.state()                                                  # the Smart Patrol map's saved keys first
        self.assertEqual((s["attack_key"], s["first_from"]), ("x", "map settings 104040000"))
        self.assertEqual(sorted(m["map"] for m in s["maps"]), ["100040000", "104040000"])
        self.assertEqual(s["differs"], ["100040000"])
        self.assertEqual(s["seq"], 3)

    def test_the_banner_names_the_map_and_the_file_keeps_its_label(self):
        """0.1.6 key scope P1 (display only): before the first save the page names the map the keys come from by its
        name (first_from_text, the Farming page's label); first_from (the file's value) keeps "map settings <id>"."""
        s = self.state()
        self.assertEqual((s["first_from"], s["first_from_text"]), ("defaults", "the default keys"))   # round 4 N-k
        self.map_file("100040000", key_attack="z", hp_potion_key="end", hp_potion_pct=45.0)
        self.c.map_id = "100040000"
        s = self.state()
        self.assertEqual((s["first_from"], s["first_from_text"]), ("map settings 100040000",
                                                                    "the settings of 100040000"))   # no name: the id
        self.c.farm._map_label = lambda mid: {"100040000": "The Forest South of Ellinia (100040000)"}[mid]
        s = self.state()
        self.assertEqual(s["first_from_text"], "the settings of The Forest South of Ellinia (100040000)")
        self.assertNotIn("map settings", s["first_from_text"])
        # round 4 R3-m5: the list of maps whose keys differ names them the same way (each map's "label"); a map the
        # panel cannot name keeps its id
        self.map_file("104040000", key_attack="x", hp_potion_key="home", hp_potion_pct=60.0)
        with self.assertLogs("msbot", "ERROR"):
            s = self.state()
        self.assertEqual(s["differs"], ["104040000"])
        self.assertEqual({m["map"]: (m["kind"], m["label"]) for m in s["maps"]},
                         {"100040000": ("map", "The Forest South of Ellinia (100040000)"),
                          "104040000": ("map", "104040000")})
        self.c.farm._map_label = lambda mid: {"100040000": "The Forest South of Ellinia (100040000)",
                                              "104040000": "Another Map (104040000)"}[mid]
        self.assertEqual([m["label"] for m in self.state()["maps"] if m["map"] in s["differs"]],
                         ["Another Map (104040000)"])
        self.assertEqual(self.save(attack_key="z", hp_potion_key="end", hp_potion_pct=45)[1]["outcome"], "verified")
        self.assertEqual(json.loads(CK.keys_path(self.root).read_text("utf-8"))["first_from"], "map settings 100040000")
        s = self.state()                                          # saved: the stored set, no before-first-save text
        self.assertEqual((s["rev"], s["first_from"]), (1, "map settings 100040000"))
        self.assertNotIn("first_from_text", s)

    @mock.patch("msbot.smart_patrol.app_config.APP_C2_CAPABILITIES", ())   # no app authorization names MP potions
    def test_role_statuses(self):
        s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"], s["mp_potion"]["status"]),
                         ("on", "on", "not_enabled"))
        self.assertEqual(s["mp_potion"]["when"], "not enabled in this build")    # the Farming page's words
        self.model.sp_combat = False; self.model.sp_hp_potions = False
        s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("off", "off"))
        self.model.sp_combat = True; self.model.sp_hp_potions = True
        with mock.patch("msbot.smart_patrol.app_config.APP_COMBAT_APPROVED", False), \
                mock.patch("msbot.smart_patrol.app_config.APP_POTIONS_APPROVED", False):
            s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("not_approved", "not_approved"))
        for r in s.values():
            self.assertNotIn("never uses skills", r["when"])

    @mock.patch("msbot.smart_patrol.app_config.APP_C2_CAPABILITIES", ())   # no app authorization names MP potions
    def test_the_mp_role_follows_the_farming_capability_state(self):
        """0.1.6 key scope P1 (display only): the MP potion role follows app_config.mp_live() (the live constant AND
        the run authorization), never a fixed text: not enabled in this build without it; with it, the saved MP switch
        (combat.json, read through skill.mp_switched_on) and then the HP potion's own state."""
        mp = lambda: self.state()["roles"]["mp_potion"]
        with mock.patch("msbot.smart_patrol.skill.mp_switched_on", side_effect=AssertionError("not asked")):
            self.assertEqual(mp(), {"status": "not_enabled", "when": "not enabled in this build"})
        with mock.patch("msbot.smart_patrol.app_config.mp_live", return_value=True):
            self.assertEqual(mp()["status"], "off")                     # no combat.json: the switch is off (fail closed)
            with mock.patch("msbot.smart_patrol.skill.mp_switched_on", return_value=True):
                # round 4 MINOR-2: "on" only as a run uses it - an HP potion key in force and exactly ONE MP potion key
                # in Keyboard Mapping (skill.resolve_mp_potion, the run's lookup)
                with mock.patch("msbot.smart_patrol.skill.resolve_mp_potion", return_value=("end", None)):
                    self.assertEqual(mp(), {"status": "no_hp_key", "when": "not used now: no HP potion key"})  # defaults
                    self.map_file("100040000", key_attack="z", hp_potion_key="delete", hp_potion_pct=45.0)
                    self.c.map_id = "100040000"                         # the keys in force: HP potion key Delete
                    self.assertEqual(mp()["status"], "on")
                    self.assertNotIn("not enabled", mp()["when"])
                self.assertEqual(mp(), {"status": "no_mp_key", "when": "not used now: put your MP potion on one key"})
                with mock.patch("msbot.smart_patrol.skill.resolve_mp_potion",
                                return_value=(None, "the MP potion is on more than one key")):
                    self.assertEqual(mp()["status"], "no_mp_key")
                self.model.sp_hp_potions = False
                self.assertEqual(mp(), {"status": "hp_off", "when": "not used now: HP potions are Off (Farming)"})
                self.model.sp_hp_potions = True
                with mock.patch("msbot.smart_patrol.app_config.APP_POTIONS_APPROVED", False):
                    self.assertEqual(mp()["status"], "not_approved")
                self.c.farm.game_input = (False, "game input is refused in this version")
                self.assertEqual(mp()["status"], "no_input")

    @mock.patch("msbot.smart_patrol.app_config.APP_C2_CAPABILITIES", ())   # no app authorization names MP potions
    def test_no_game_input_in_this_version_is_never_claimed_as_pressed(self):
        """Review INV-55 m-2: where this version sends no game input (sp_game_input refuses WITHOUT the window, the
        Dashboard's "On - not available in this version"), a switched-on, approved role is not "pressed"."""
        from msbot import readiness as RD
        self.c.farm.game_input = (False, "game input is refused in this version")
        s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("no_input", "no_input"))
        for role in ("attack", "hp_potion"):
            self.assertIn("not available in this version", s[role]["when"])
            self.assertNotIn("pressed", s[role]["when"])
        self.assertEqual(s["mp_potion"]["status"], "not_enabled")
        # off by choice / not approved keep their own reason
        self.model.sp_combat = False
        with mock.patch("msbot.smart_patrol.app_config.APP_POTIONS_APPROVED", False):
            s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("off", "not_approved"))
        self.model.sp_combat = True
        # transient window states and "no window yet" change nothing, exactly as in readiness (review R-m1)
        for state in ((RD.GAME_INPUT_WINDOW, "the game window is minimized"), (None, "no game window is selected"),
                      (True, None)):
            self.c.farm.game_input = state
            s = self.state()["roles"]
            self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("on", "on"), state)
        # a failed check never lets the page claim a key is pressed
        self.c.farm.game_input = RuntimeError("boom")
        with self.assertLogs("msbot.ui.keys", "ERROR"):
            s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("no_input", "no_input"))
        # nothing to check while both roles are off: the check is not asked
        self.model.sp_combat = False; self.model.sp_hp_potions = False
        self.c.farm.game_input = AssertionError("not asked")
        s = self.state()["roles"]
        self.assertEqual((s["attack"]["status"], s["hp_potion"]["status"]), ("off", "off"))

    def test_a_stored_file(self):
        self.assertEqual(self.save(attack_key="z", items=items(KeyZ=LUCKY7))[1]["outcome"], "verified")
        s = self.state()
        self.assertEqual((s["rev"], s["attack_key"], s["items"], s["first_from"]), (1, "z", {"KeyZ": LUCKY7},
                                                                                    "defaults"))
        self.assertEqual(s["differs"], [])

    def test_an_unknown_or_retired_label_reaches_the_page_unchanged(self):
        """Owner requirement (C-6): an id this catalog does not know (another client's or a newer catalog) or a retired
        one is pushed as stored, marked, and the file is not rewritten by keys.state."""
        p = CK.keys_path(self.root); p.parent.mkdir(parents=True)
        stored = {"KeyA": "classic_skill_1001", "KeyS": "dark_sight", "KeyD": LUCKY7, "KeyF": "lucky_seven"}
        p.write_text(json.dumps({"schema": 1, "rev": 2, "attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": 50,
                                 "layout": "ansi104.1", "catalog": "items.99", "items": stored}), "utf-8")
        raw = p.read_bytes()
        s = self.state()
        # catalog cleanup (2026-12-10): an alias ("lucky_seven") reaches the page as its entry, unmarked
        self.assertEqual((s["rev"], s["items"]), (2, dict(stored, KeyF=LUCKY7)))
        self.assertEqual(s["marks"], {"KeyA": "no_longer_available", "KeyS": "no_longer_available"})
        self.assertEqual(p.read_bytes(), raw)

    def test_unreadable_is_rev_minus_one_with_the_page_text(self):
        p = CK.keys_path(self.root); p.parent.mkdir(parents=True); p.write_bytes(b'{"schema": 1, "rev": 0}')
        with self.assertLogs("msbot.ui.keys", "WARNING"):
            s = self.state()
        self.assertEqual((s["rev"], s["attack_key"], s["error"], s["differs"]), (-1, None, CK.UNREADABLE_TEXT, []))
        self.assertNotIn("whole number", json.dumps(s))                   # the parser's detail is never pushed

    def test_calibration_changed_and_malformed_items(self):
        fp = self.root / "character" / "profiles" / "character" / "character.json"
        fp.parent.mkdir(parents=True); fp.write_text(json.dumps({"fingerprint": "a", "calibrated": 1.0}), "utf-8")
        self.save()
        self.assertFalse(self.state()["calibration_changed"])
        fp.write_text(json.dumps({"fingerprint": "b", "calibrated": 2.0}), "utf-8")
        s = self.state()
        self.assertEqual((s["calibration_changed"], s["calibrated_at"], s["rev"]), (True, 2.0, 1))
        d = json.loads(CK.keys_path(self.root).read_text("utf-8")); d["items"] = "x"
        CK.keys_path(self.root).write_text(json.dumps(d), "utf-8")
        s = self.state()                                                  # review NIT 4: other page fields keep it
        self.assertEqual((s["rev"], s["items_unreadable"], s["calibration_changed"]), (1, True, True))
        d["calibration"] = 7                                              # a malformed stamp: no advisory
        CK.keys_path(self.root).write_text(json.dumps(d), "utf-8")
        s = self.state()
        self.assertEqual((s["rev"], s["items_unreadable"], s["calibration_changed"]), (1, True, False))

    def test_a_file_the_checks_cannot_handle_is_rev_minus_one_and_the_page_can_repair_it(self):
        """Review M1: an integer too large for a float (OverflowError) or deeply nested JSON (RecursionError) is an
        unreadable file like any other - keys.state answers rev -1 (never a failed command), and keys.save with
        base_rev -1 keeps a copy and writes rev 1."""
        huge = (b'{"schema": 1, "rev": 3, "attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": ' + b"9" * 400
                + b"}")
        deep = b'{"schema": 1, "rev": 3, "items": ' + b"[" * 100000 + b"]" * 100000 + b"}"
        p = CK.keys_path(self.root); p.parent.mkdir(parents=True)
        for n, raw in enumerate((huge, deep), 1):
            with self.subTest(case=n):
                p.write_bytes(raw)
                with self.assertLogs("msbot.ui.keys", "WARNING"):
                    s = self.state()
                self.assertEqual((s["rev"], s["attack_key"], s["error"]), (-1, None, CK.UNREADABLE_TEXT))
                self.assertEqual(self.save(rid=50 + n, base_rev=0)[1]["stored_rev"], -1)
                ok, d = self.save(rid=60 + n, base_rev=-1)
                self.assertEqual((ok, d["outcome"], d["rev"]), (True, "verified", 1))
                self.assertEqual(self.state()["rev"], 1)
                self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "delete", 50.0, 1))
                self.assertIn(raw, [q.read_bytes() for q in p.parent.glob("keys.json.corrupt-*")])


class TestSave(_Base):
    def test_verified_is_the_normal_reply_and_the_state_follows(self):
        ok, d = self.save(attack_key="z", hp_potion_key="end", items=items(KeyZ="attack", End="red_potion"))
        self.assertTrue(ok)
        self.assertEqual({k: d[k] for k in ("outcome", "rev", "attack_key", "hp_potion_key", "hp_potion_pct")},
                         {"outcome": "verified", "rev": 1, "attack_key": "z", "hp_potion_key": "end",
                          "hp_potion_pct": 50.0})
        self.assertEqual(d["items"], items(KeyZ="attack", End="red_potion"))
        self.assertEqual(self.pushed[-1][0], KC.STATE_CHANNEL); self.assertEqual(self.pushed[-1][1]["rev"], 1)
        self.assertEqual(CK.roles_in(self.root), CK.Roles("z", "end", 50.0, 1))

    def test_every_other_outcome_is_ok_false_with_the_json_and_the_id(self):
        ok, d = self.save(rid=41, base_rev=3)
        self.assertEqual((ok, d["outcome"], d["code"], d["stored_rev"]), (False, "refused", "revision", 0))
        with mock.patch("msbot.character_keys._atomic_write", side_effect=PermissionError("denied")):
            ok, d = self.save(rid=42)
        self.assertEqual((ok, d["outcome"]), (False, "not_saved"))
        self.assertFalse(CK.keys_path(self.root).exists())
        with mock.patch("msbot.character_keys._raw", side_effect=[None, PermissionError("x")]):
            ok, d = self.save(rid=43)
        self.assertEqual((ok, d["outcome"]), (False, "unverified"))            # P1's own read failed: never not_saved
        self.assertIsNotNone(CK.roles_in(self.root))                          # it did land
        self.assertEqual([r["id"] for r in self.replies[-3:]], [41, 42, 43])

    def test_p0_refusals_write_nothing(self):
        cases = [({"items": [0] * 102}, "items"), ({"layout": "ansi104.0"}, "version"), ({"attack_key": "left"}, "keys"),
                 ({"items": items(ControlLeft="red_potion")}, "attack_label_potion"),
                 ({"items": items(ControlLeft=HASTE)}, "attack_label_buff"),
                 ({"items": items(ControlLeft="pick_up")}, "attack_label_function"),
                 ({"items": items(ControlLeft="function_14")}, "attack_label_function"),     # an owner-named label
                 ({"items": items(ControlLeft=DEX)}, "attack_label_other"),
                 ({"items": items(ControlLeft="haste")}, "items"),              # retired: never on the wire
                 ({"attack_key": "alt", "items": items(AltLeft="attack")}, "configuration")]
        for kw, code in cases:
            ok, d = self.save(**kw)
            self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", code), kw)
        a = args(); a["extra"] = 1
        d = json.loads(self.cmd("keys.save", a)["detail"]); self.assertEqual(d["code"], "arguments")
        self.assertFalse(CK.keys_path(self.root).parent.exists())
        for kw in ({"items": items(ControlLeft=LUCKY7)}, ):                     # D-7 (c): a skill label is accepted
            self.assertTrue(self.save(**kw)[0])

    def test_no_character_profile_and_a_running_farm(self):
        shutil.rmtree(self.root / "character")
        ok, d = self.save()
        self.assertEqual((ok, d["code"], d["reason"]), (False, "no_profile", "This data folder has no character profile"))
        self.assertFalse((self.root / "character").exists())               # never creates a profile by itself
        self.assertFalse(CP.enabled(self.store))
        (self.root / "character").mkdir()
        self.c.farm.loop = NS(snapshot=lambda: NS(running=True))
        ok, d = self.save()
        self.assertEqual((ok, d["code"]), (False, "running"))
        self.c.farm.loop = None
        self.assertTrue(self.save()[0])

    def test_the_open_maps_configuration_decides_as_at_start(self):
        """P0 runs the backend's own rules on the window configuration with the new keys (K-4)."""
        self.c.farm.cfg = FarmConfig(min_hp_pct=60.0)
        ok, d = self.save(hp_potion_pct=50)
        self.assertEqual((ok, d["code"]), (False, "configuration")); self.assertIn("safety stop", d["reason"])
        self.c.farm.cfg = FarmConfig(mp_potion_key="delete")                  # a lab MP key on the HP key
        ok, d = self.save()
        self.assertEqual((ok, d["code"]), (False, "configuration")); self.assertIn("different keys", d["reason"])
        self.c.farm.cfg = FarmConfig(min_hp_pct=20.0)                         # above the farm stop, at the session's
        ok, d = self.save(hp_potion_pct=30)
        self.assertEqual((ok, d["code"]), (False, "configuration")); self.assertIn("HP safety stop", d["reason"])
        self.assertTrue(self.save(hp_potion_key="", hp_potion_pct=30)[0])     # potions off: the level is not used
        self.assertFalse(CK.keys_path(self.root).with_suffix(".json.tmp").exists())

    def test_an_internal_error_and_a_failed_push(self):
        def broken():
            raise RuntimeError("bug")
        self.c.farm.window_cfg = broken
        ok, d = self.save()
        self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", "internal"))
        self.assertIn("nothing was written", d["reason"])
        self.c.farm.window_cfg = lambda: FarmConfig()

        def push(ch, p):
            raise ValueError("page gone")
        self.ctx._shell.push = push
        with self.assertLogs("msbot.ui.keys", "ERROR"):
            ok, d = self.save()
        self.assertEqual((ok, d["outcome"]), (True, "verified"))             # the reply carries the read-back

    def test_first_from_and_quarantine_through_the_command(self):
        self.map_file("100040000", key_attack="x")
        self.c.map_id = "100040000"
        self.assertTrue(self.save(attack_key="x")[0])
        self.assertEqual(json.loads(CK.keys_path(self.root).read_text("utf-8"))["first_from"], "map settings 100040000")
        CK.keys_path(self.root).write_bytes(b"not json")
        self.assertEqual(self.save(base_rev=1)[1]["stored_rev"], -1)
        ok, d = self.save(base_rev=-1)
        self.assertEqual((ok, d["rev"]), (True, 1))
        self.assertEqual(len(list(CK.keys_path(self.root).parent.glob("keys.json.corrupt-*"))), 1)

    def test_w1_m1_saving_the_unchanged_shown_keys_confirms_them(self):
        """W1 fix round item 10 (M-1, owner clarification): a new customer can confirm UNCHANGED keys. keys.state shows
        the keys in use (rev 0: nothing saved for the character); a Save of exactly those values writes the character
        keys file, which confirms them (configuration_report: source 'character keys', keys_confirmed). Map settings
        written by Save farm settings (map_settings.save: keys_confirmed false) never did; the Save leaves that file as
        it is. The page offers Save without a change at rev 0 (keysPageStore saveUnchanged; keyboard-mapping-wiring)."""
        from msbot.smart_patrol import session_keys as SK
        mid = "100040000"
        self.model.sp_hp_potions = False                                  # the pure defaults: attack ctrl, no potion key
        self.c.map_id = mid
        s = self.state()
        self.assertEqual((s["rev"], s["attack_key"], s["hp_potion_key"], s["first_from"]), (0, "ctrl", "", "defaults"))
        self.assertNotEqual(SK.configuration_report(self.store, mid)["source"], CK.SOURCE)
        ok, d = self.save(attack_key=s["attack_key"], hp_potion_key=s["hp_potion_key"], hp_potion_pct=s["hp_potion_pct"])
        self.assertEqual((ok, d["outcome"]), (True, "verified"))
        rep = SK.configuration_report(self.store, mid)
        self.assertEqual((rep["source"], rep["keys_confirmed"]), (CK.SOURCE, True))
        CK.keys_path(self.root).unlink()                                  # again, over map settings that Save farm
        self.map_file(mid, key_attack="ctrl", hp_potion_key="delete", hp_potion_pct=50.0)   # settings wrote (false)
        self.model.sp_hp_potions = True
        self.assertEqual(SK.configuration_report(self.store, mid)["keys_confirmed"], False)
        s = self.state()
        self.assertEqual((s["rev"], s["attack_key"], s["hp_potion_key"], s["first_from"]),
                         (0, "ctrl", "delete", f"map settings {mid}"))
        ok, d = self.save(attack_key=s["attack_key"], hp_potion_key=s["hp_potion_key"], hp_potion_pct=s["hp_potion_pct"])
        self.assertEqual((ok, d["outcome"]), (True, "verified"))
        rep = SK.configuration_report(self.store, mid)
        self.assertEqual((rep["source"], rep["keys_confirmed"]), (CK.SOURCE, True))
        self.assertFalse(MS.keys_confirmed(self.store, mid))              # the map's own file is not touched


if __name__ == "__main__":
    unittest.main()
