"""Keyboard Mapping C-3 (2026-12-09; spec KEYBOARD_MAPPING_FUNCTIONAL_SPEC.md revision 3.3, D-2, D-6 (a), D-7 (c)):
msbot.character_keys - the K-1 loader, the item catalog (C-6: the owner's catalog with its icon pack) and the provisional
layout table, the D-7 label rule, the wire check and the save in phases P0-P2 with every 5.4 outcome. OFFLINE: temporary
data folders only; no window, no game, no input."""
import json
import math
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from msbot import character_keys as CK
from msbot.farm.config import KEY_NAMES, POTION_KEY_NAMES, FarmConfig
from msbot.farm.input import SCAN

LAY, CAT = CK.layout(), CK.catalog()
N = {x.id: x.n for x in CAT.items}
CELL = LAY.index
# C-6 examples from the owner's catalog (ids "<source>_<number>"); the provisional ids lucky_seven, haste, white_potion,
# elixir, ... are retired there (kept for their index and name), so the offered entries stand in for them
LUCKY7, HASTE, WHITE = "skill_4001344", "skill_4101004", "consume_2000002"      # Lucky Seven (skill), Haste (buff)
DEX = "consume_2002000"                                                          # Dexterity Potion: kind "other"


def doc(**kw):
    d = {"schema": 1, "rev": 3, "saved_at": 1.0, "attack_key": "ctrl", "hp_potion_key": "delete", "hp_potion_pct": 50.0,
         "layout": "ansi104.1", "catalog": "items.3", "calibration": None, "first_from": "defaults", "items": {}}
    d.update(kw)
    return d


def args(**kw):
    a = {"target": "character", "layout": LAY.version, "catalog": CAT.version, "base_rev": 0, "attack_key": "ctrl",
         "hp_potion_key": "delete", "hp_potion_pct": 50, "items": [0] * len(LAY.codes)}
    a.update(kw)
    return a


# review M1: files whose check raised something other than CharacterKeysError before the fix
HUGE = (b'{"schema": 1, "rev": 3, "attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": ' + b"9" * 400
        + b"}")                                                       # math.isfinite: OverflowError (> 309 digits)
DEEP = b'{"schema": 1, "rev": 3, "items": ' + b"[" * 100000 + b"]" * 100000 + b"}"     # json.loads: RecursionError


def items(**cells):
    """103 item indexes with {code: catalog id} set."""
    out = [0] * len(LAY.codes)
    for code, i in cells.items():
        out[CELL[code]] = N[i]
    return out


class _Root(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "character").mkdir()
        self.path = CK.keys_path(self.root)

    def put(self, d):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(d if isinstance(d, bytes) else json.dumps(d).encode("utf-8"))
        return self.path.read_bytes()

    def fingerprint(self, fp, t=100.0):
        p = self.root / "character" / "profiles" / "character" / "character.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"fingerprint": fp, "calibrated": t}), encoding="utf-8")

    def save(self, a=None, check=None, first_from="defaults", t=1000.0):
        return CK.save(self.root, CK.check_args(a or args(), LAY, CAT), LAY, CAT, check=check, first_from=first_from,
                       clock=lambda: t)


# ------------------------------------------------------------------------------------------ K-1
class TestLoader(_Root):
    def test_no_file_and_no_character_folder_mean_none(self):
        self.assertIsNone(CK.roles_in(self.root))
        self.assertIsNone(CK.roles_in(self.root / "nowhere"))
        self.assertFalse(CK.exists(self.root)); self.assertIsNone(CK.stamp(self.root))
        self.assertIsNone(CK.read_bytes(self.root))

    def test_a_valid_file(self):
        self.put(doc())
        self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "delete", 50.0, 3))
        self.assertTrue(CK.exists(self.root)); self.assertIsNotNone(CK.stamp(self.root))
        from types import SimpleNamespace
        self.assertEqual(CK.roles(SimpleNamespace(root=self.root)), CK.Roles("ctrl", "delete", 50.0, 3))
        self.put(doc(hp_potion_key="", hp_potion_pct=95))
        self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "", 95.0, 3))

    def test_every_bad_file_raises_a_value_error(self):
        self.assertTrue(issubclass(CK.CharacterKeysError, ValueError))
        bad = [b"{nope", b"\xff\xfe\x00", b"[1, 2]", b'"text"', "﻿{}".encode("utf-8"),
               doc(schema=2), doc(schema=True), doc(schema="1"), {k: v for k, v in doc().items() if k != "schema"},
               doc(rev="3"), doc(rev=True), doc(rev=0), doc(rev=-1), doc(rev=1.0), doc(rev=None),
               {k: v for k, v in doc().items() if k != "rev"},
               doc(attack_key="left"), doc(attack_key="right"), doc(attack_key="f1"), doc(attack_key=1),
               {k: v for k, v in doc().items() if k != "attack_key"},
               doc(hp_potion_key="f1"), doc(hp_potion_key=None), doc(attack_key="shift", hp_potion_key="shift"),
               doc(hp_potion_pct=True), doc(hp_potion_pct=0.5), doc(hp_potion_pct=96), doc(hp_potion_pct="50"),
               doc(hp_potion_pct=None), b'{"schema":1,"rev":3,"attack_key":"ctrl","hp_potion_key":"","hp_potion_pct":NaN}',
               b'{"schema":1,"rev":3,"attack_key":"ctrl","hp_potion_key":"","hp_potion_pct":Infinity}']
        for d in bad:
            raw = self.put(d)
            with self.assertRaises(CK.CharacterKeysError, msg=raw[:80]):
                CK.roles_in(self.root)
            with self.assertRaises(ValueError, msg=raw[:80]):
                CK.parse(raw)

    def test_a_directory_or_an_unreadable_file_raises(self):
        self.path.mkdir(parents=True)                                  # a directory in the file's place
        with self.assertRaises(CK.CharacterKeysError):
            CK.roles_in(self.root)
        self.assertTrue(CK.exists(self.root))
        self.path.rmdir(); self.put(doc())
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            with self.assertRaises(CK.CharacterKeysError):
                CK.roles_in(self.root)
        with mock.patch.object(Path, "read_bytes", side_effect=RuntimeError("anything else")):     # review M1
            with self.assertRaises(CK.CharacterKeysError):
                CK.roles_in(self.root)
        with mock.patch("msbot.character_keys.os.stat", side_effect=PermissionError("denied")):
            self.assertTrue(CK.exists(self.root))                     # fail closed: counts as present
            self.assertEqual(CK.stamp(self.root), ("error", "PermissionError"))

    def test_the_runtime_reads_only_the_role_fields(self):
        """Page-only fields never matter to a run (MAJOR-4): malformed, retired, unknown or foreign values."""
        for extra in ({"items": [1, 2]}, {"items": {"KeyA": 5}}, {"items": {"F12": "attack", "KeyQ": "gone"}},
                      {"items": {"ControlLeft": "double_stab"}}, {"layout": 3}, {"layout": "iso105.9"},
                      {"catalog": "items.999"}, {"calibration": 5}, {"first_from": 7}, {"saved_at": "x"},
                      {"items": {"ControlLeft": "red_potion"}}):                   # D-7: a stored label never blocks
            self.put(doc(**extra))
            self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "delete", 50.0, 3), extra)
        for k in ("items", "layout", "catalog", "calibration"):
            d = doc(); d.pop(k)
            self.put(d); self.assertEqual(CK.roles_in(self.root).rev, 3, k)

    def test_alt_passes_the_loader_and_is_refused_by_the_combat_rules(self):
        """K-1 uses FarmConfig.validate's own attack rule (KEY_NAMES minus left / right); 'alt' is the jump key, which
        the combat check (session_keys.problems) refuses - the run never presses it as the attack key."""
        self.assertEqual(CK.ATTACK_KEYS, tuple(k for k in KEY_NAMES if k not in ("left", "right")))
        self.put(doc(attack_key="alt")); self.assertEqual(CK.roles_in(self.root).attack_key, "alt")

    def test_apply_and_next_rev(self):
        r = CK.Roles("z", "end", 60.0, 4)
        base = FarmConfig(left_bound=1.0, right_bound=9.0, min_hp_pct=20.0, mp_potion_key="home")
        got = CK.apply(base, r)
        self.assertEqual((got.key_attack, got.hp_potion_key, got.hp_potion_pct), ("z", "end", 60.0))
        self.assertEqual(replace(got, key_attack="ctrl", hp_potion_key="", hp_potion_pct=50.0), base)
        self.assertEqual([CK.next_rev(b) for b in (-1, 0, 1, 7)], [1, 1, 2, 8])

    def test_page_fields(self):
        self.assertEqual(CK.page_fields(doc(items={"KeyA": "haste"}, calibration="ab")),
                         ({"KeyA": "haste"}, "ansi104.1", "items.3", "ab", True))
        for bad in (doc(items=[]), doc(items={"KeyA": 3}), doc(layout=None), doc(catalog=1), doc(calibration=[])):
            self.assertFalse(CK.page_fields(bad)[4], bad)


# ------------------------------------------------------------------------------------------ catalog and layout
class TestCatalogAndLayout(unittest.TestCase):
    def test_the_layout_table(self):
        self.assertEqual((LAY.version, len(LAY.codes), len(set(LAY.codes))), ("ansi104.1", 103, 103))
        self.assertNotIn("F12", LAY.codes)
        self.assertEqual(LAY.codes[:12], ("Escape",) + tuple(f"F{i}" for i in range(1, 12)))
        main = LAY.codes[:LAY.codes.index("PrintScreen")]
        nav = LAY.codes[len(main):LAY.codes.index("NumLock")]
        pad = LAY.codes[len(main) + len(nav):]
        self.assertEqual((len(main), len(nav), len(pad)), (73, 13, 17))   # the board's 74 / 13 / 17 without F12
        self.assertEqual(pad[-2:], ("Numpad0", "NumpadDecimal"))
        self.assertIn("PROVISIONAL", LAY.provisional)

    def test_the_c6_catalog_keeps_every_provisional_entry(self):
        """C-6 (tools/km_catalog_export.py): the 20 provisional entries keep their n, id, name and kind - mapped to the
        ONE offered entry with exactly their name and kind, else retired (kept for their index and name); the generic
        entries stay offered without art. New entries follow from n 21, ids "<source>_<number>", append-only."""
        self.assertEqual(CAT.version, "items.5")
        self.assertEqual(CAT.provisional, "")
        self.assertEqual([(x.n, x.id, x.kind, x.suggests, x.retired, x.source) for x in CAT.items[:20]], [
            (1, "attack", "function", "attack", False, "function/52"), (2, "jump", "function", None, False, "function/53"),
            (3, "pick_up", "function", None, False, "function/50"), (4, "npc_chat", "function", None, True, None),
            (5, "item_inventory", "function", None, False, "function/1"),
            (6, "skill_window", "function", None, False, "function/3"),
            (7, "red_potion", "potion", "hp_potion", False, "consume/2000000"),
            (8, "orange_potion", "potion", "hp_potion", False, "consume/2000001"),
            (9, "white_potion", "potion", "hp_potion", True, None), (10, "blue_potion", "potion", "mp_potion", True, None),
            (11, "mana_elixir", "potion", "mp_potion", True, None), (12, "lucky_seven", "skill", None, True, None),
            (13, "double_stab", "skill", None, False, "skill/4001334"), (14, "dark_sight", "skill", None, True, None),
            (15, "haste", "buff", None, True, None), (16, "claw_booster", "buff", None, True, None),
            (17, "other_skill", "skill", None, False, None), (18, "other_buff", "buff", None, False, None),
            (19, "other_potion", "potion", None, False, None), (20, "elixir", "other", None, True, None)])
        self.assertEqual([x.n for x in CAT.items], list(range(1, len(CAT.items) + 1)))          # append-only, no gap
        offered = [x for x in CAT.items if not x.retired]
        # 871 named source entries + 3 generic = 874 before the catalog cleanup (2026-12-10): 132 duplicates (122 with an
        # identical picture, 10 Cygnus / Explorer counterparts) are aliases now, so 739 + 3 generic are offered
        self.assertEqual((len(CAT.items), len(offered)), (883, 742))
        self.assertTrue(all(x.clients == ("cosmic",) for x in CAT.items))   # built from Cosmic data: Cosmic only
        self.assertTrue(all(x.art == f"cosmic/{x.source}" for x in CAT.items if x.source and (not x.retired or x.alias_of)))
        self.assertTrue(all(x.art is None for x in CAT.items if (x.retired and not x.alias_of) or x.source is None))
        self.assertTrue(all(x.id == x.source.replace("/", "_") for x in CAT.items if x.n > 20))
        functions = [x for x in offered if x.kind == "function"]
        self.assertEqual(len(functions), 40)                                # 11 + the 29 the owner named
        self.assertEqual([x.id for x in functions if x.suggests is not None], ["attack"])   # reference labels only
        self.assertEqual((CAT.by_id["function_14"].name, CAT.by_id["function_100"].name),
                         ("Shortcut", "Face Expression 1 (F1)"))
        self.assertEqual(CAT.by_id["red_potion"].name, "Red Potion"); self.assertEqual(CAT.by_n[12].name, "Lucky Seven")
        self.assertEqual((CAT.by_id[LUCKY7].job, CAT.by_id[LUCKY7].confirmed), ("Thief Skills", True))
        self.assertEqual(sum(1 for x in offered if not x.confirmed), 62)    # uncertain classifications, flagged
        self.assertEqual(json.loads(json.dumps(CAT.items[0].to_json())),
                         {"n": 1, "id": "attack", "name": "Attack", "kind": "function", "icon": "sword",
                          "suggests": "attack", "clients": ["cosmic"], "retired": False, "source": "function/52",
                          "job": None, "confirmed": True, "alias_of": None})

    def test_the_cleanup_keeps_one_entry_per_label_and_every_id(self):
        """Catalog cleanup (owner, 2026-12-10): one offered entry per customer-facing label (name, kind, suggestion,
        certainty) where the items are the same (an identical picture, or a Cygnus / Explorer counterpart); every other
        id is kept as a retired alias with its source, art and job, and resolves to it. Same-named items without that
        evidence stay separate entries, told apart by job (review MAJOR-1)."""
        offered = [x for x in CAT.items if not x.retired]
        by_label = {}
        for x in offered:
            by_label.setdefault((CK.name_key(x.name), x.kind, x.suggests, x.confirmed), []).append(x)
        apart = {g[0].name: sorted(x.id for x in g) for g in by_label.values() if len(g) > 1}
        self.assertEqual(apart, {"Fried Chicken": ["consume_2020001", "consume_2022096"],
                                 "Element Composition": ["skill_2111006", "skill_2211006"],
                                 "Blizzard": ["skill_2221007", "skill_3211003"],
                                 "Double Shot": ["skill_3001005", "skill_5001003"],
                                 "Final Attack": ["skill_11101002", "skill_13101002"]})
        for n, ids in apart.items():                                   # the page tells the skills apart by job
            if n != "Fried Chicken":
                self.assertEqual(len({CAT.by_id[i].job for i in ids}), len(ids), n)
        aliases = [x for x in CAT.items if x.alias_of]
        self.assertEqual((len(aliases), sum(1 for x in aliases if x.source)), (138, 132))
        for x in aliases:
            c = CAT.by_id[x.alias_of]
            self.assertTrue(x.retired and not c.retired and c.alias_of is None, x.id)
            self.assertEqual((CK.name_key(x.name), x.kind, x.suggests, x.clients, x.confirmed),
                             (CK.name_key(c.name), c.kind, c.suggests, c.clients, c.confirmed), x.id)
            self.assertIs(CAT.canonical(x.id), c)
        for name, canon, others in (("Haste", HASTE, ["skill_4201003", "skill_14101003", "haste"]),
                                    ("Lucky Seven", LUCKY7, ["skill_14001004", "lucky_seven"]),
                                    ("Claw Booster", "skill_4101003", ["skill_14101002", "claw_booster"]),
                                    ("White Potion", WHITE, ["consume_2000016", "white_potion"])):
            self.assertEqual([x.id for x in offered if x.name == name], [canon])
            self.assertEqual(sorted(x.id for x in aliases if x.alias_of == canon), sorted(others))
        self.assertEqual((CAT.by_id["skill_14101003"].job, CAT.by_id["skill_14101003"].art),
                         ("Night Walker Guide", "cosmic/skill/14101003"))           # the source data is kept
        self.assertEqual((CAT.by_id["skill_14111005"].name, CAT.by_id["skill_14111005"].alias_of),
                         ("Triple throw", "skill_4121007"))           # only letter case differs: one name, own text kept
        shared = {n for n in (x.name for x in offered) if sum(1 for y in offered if y.name == n) > 1}
        self.assertEqual(shared, {"Song Pyun", "Han Gwa", "Cookie", "Russellon's Potion", "Sweet Rice Cake",
                                  "Energy Drain", "Speed Infusion"}   # another kind / suggestion or certainty: kept
                         | set(apart))                                 # no evidence that they are the same: kept
        self.assertEqual(CAT.canonical("gone"), None)
        self.assertIs(CAT.canonical("npc_chat"), CAT.by_id["npc_chat"])              # a plain retired id: itself

    def test_the_checks_catch_a_broken_catalog_or_layout(self):
        good = json.loads((Path(CK.release.resource_path("msbot/assets/keys/catalog.json"))).read_text("utf-8"))
        self.assertEqual(CK.catalog_problems(good), [])
        for change in (lambda d: d.update(version="cosmic.3"), lambda d: d["items"][1].update(n=1),
                       lambda d: d["items"][1].update(n=0), lambda d: d["items"][1].update(n=10000),
                       lambda d: d["items"][1].update(n=True), lambda d: d["items"][1].update(id="attack"),
                       lambda d: d["items"][1].update(id="Bad id"), lambda d: d["items"][1].update(kind="spell"),
                       lambda d: d["items"][1].update(suggests="attack"), lambda d: d["items"][1].update(clients=[]),
                       lambda d: d["items"][1].update(clients=["web"]), lambda d: d["items"][1].pop("retired"),
                       lambda d: d["items"][1].update(name=""),
                       lambda d: d["items"][1].update(source=d["items"][0]["source"]),          # C-6 fields
                       lambda d: d["items"][1].update(source="Skill/1"), lambda d: d["items"][1].update(source=5),
                       lambda d: d["items"][1].update(art="../cosmic/x"), lambda d: d["items"][1].update(art="skill/1"),
                       lambda d: d["items"][1].update(job=""), lambda d: d["items"][1].update(job=3),
                       lambda d: d["items"][1].update(confirmed="no")):
            d = json.loads(json.dumps(good)); change(d)
            self.assertTrue(CK.catalog_problems(d), d)
        for change in (lambda d: [d["items"][1].pop(k) for k in ("source", "art")],      # optional: absent is fine
                       lambda d: d["items"][1].update(job=None, confirmed=False)):
            d = json.loads(json.dumps(good)); change(d)
            self.assertEqual(CK.catalog_problems(d), [], d)
        at = {x["id"]: i for i, x in enumerate(good["items"])}
        a, c = at["skill_4201003"], at[HASTE]                       # catalog cleanup: an alias and its canonical entry
        for change in (lambda d: d["items"][a].update(alias_of="nothing"), lambda d: d["items"][a].update(alias_of=5),
                       lambda d: d["items"][a].update(alias_of="skill_4201003"),               # itself
                       lambda d: d["items"][a].update(retired=False),                          # an alias is not offered
                       lambda d: d["items"][c].update(retired=True),                           # its entry is offered
                       lambda d: d["items"][a].update(alias_of="npc_chat"),                    # a retired one is not
                       lambda d: d["items"][a].update(alias_of=LUCKY7),                        # another label
                       lambda d: d["items"][a].update(alias_of="skill_14101003"),              # an alias of an alias
                       lambda d: d["items"][a].update(suggests="hp_potion"), lambda d: d["items"][a].update(name="Haste II"), lambda d: d["items"][a].update(confirmed=False),
                       lambda d: d["items"][a].update(clients=["classic"])):                  # never across clients
            d = json.loads(json.dumps(good)); change(d)
            self.assertTrue(CK.catalog_problems(d), d)
        d = json.loads(json.dumps(good)); d["items"][a].update(name="  HASTE ")      # case and spaces: the same name
        self.assertEqual(CK.catalog_problems(d), [])
        lay = {"version": "x", "codes": list(LAY.codes)}
        self.assertEqual(CK.layout_problems(lay), [])
        self.assertTrue(CK.layout_problems({"version": "x", "codes": list(LAY.codes) + ["F12"]}))
        self.assertTrue(CK.layout_problems({"version": "x", "codes": ["KeyA", "KeyA"]}))
        self.assertTrue(CK.layout_problems({"version": "", "codes": []}))

    def test_backend_names_and_layout_codes(self):
        self.assertEqual(set(CK.BACKEND_CODE), set(SCAN))                  # every key the input layer can press
        self.assertEqual(len(set(CK.BACKEND_CODE.values())), len(CK.BACKEND_CODE))
        self.assertTrue(all(c in CELL for c in CK.BACKEND_CODE.values()))
        self.assertTrue(all(CK.BACKEND_CODE[k] in CELL for k in CK.ATTACK_KEYS + POTION_KEY_NAMES))
        self.assertEqual((CK.BACKEND_CODE["ctrl"], CK.BACKEND_CODE["alt"], CK.BACKEND_CODE["shift"]),
                         ("ControlLeft", "AltLeft", "ShiftLeft"))


# ------------------------------------------------------------------------------------------ D-7 (c)
class TestAttackLabelRule(unittest.TestCase):
    """Owner decision D-7 (c): the attack key may be unlabelled, labelled Attack or labelled a skill (retired and
    generic included); a potion, a buff, another function or an 'other' item is refused at Save. The run never reads
    items."""

    def test_allowed_labels(self):
        for i in ("attack", "lucky_seven", "dark_sight", "other_skill", "double_stab", LUCKY7):
            self.assertIsNone(CK.attack_label_refusal(CAT.by_id[i]), i)
        self.assertTrue(CAT.by_id["lucky_seven"].retired and CAT.by_id["dark_sight"].retired)      # retired skills
        self.assertIsNone(CK.attack_label_refusal(None))                   # unlabelled: never refused

    def test_refused_labels_name_the_label_and_the_kind(self):
        want = {"red_potion": "attack_label_potion", "blue_potion": "attack_label_potion",
                "orange_potion": "attack_label_potion", "white_potion": "attack_label_potion",
                "mana_elixir": "attack_label_potion",
                "other_potion": "attack_label_potion", "haste": "attack_label_buff", "other_buff": "attack_label_buff",
                "claw_booster": "attack_label_buff", "jump": "attack_label_function",
                "pick_up": "attack_label_function", "npc_chat": "attack_label_function",
                "item_inventory": "attack_label_function", "skill_window": "attack_label_function",
                "elixir": "attack_label_other"}
        self.assertEqual({x.id for x in CAT.items if x.n <= 20 and CK.attack_label_refusal(x)}, set(want))
        for i, code in want.items():
            got, text = CK.attack_label_refusal(CAT.by_id[i])
            self.assertEqual(got, code, i)
            self.assertIn(f"labelled {CAT.by_id[i].name} (", text)
            self.assertIn("Label it Attack or a skill, or clear the label", text)
        self.assertIn("would drink one", CK.attack_label_refusal(CAT.by_id["red_potion"])[1])
        self.assertIn("would cast it", CK.attack_label_refusal(CAT.by_id["haste"])[1])
        self.assertIn("would use it", CK.attack_label_refusal(CAT.by_id["pick_up"])[1])

    def test_the_wording_speaks_of_the_label_never_of_the_game(self):
        texts = [CK.attack_label_refusal(x)[1] for x in CAT.items if CK.attack_label_refusal(x)]
        texts += [CK.ATTACK_SKILL_ADVISORY, CK.USER_TEXT, CK.UNREADABLE_TEXT]
        for t in texts:
            low = t.lower()
            self.assertNotIn("your game has", low); self.assertNotIn("in your game", low)
            self.assertNotIn("never uses skills", low)
        self.assertIn("labelled", CK.ATTACK_SKILL_ADVISORY)
        self.assertIn("does not manage skill cooldowns, MP, buffs", CK.ATTACK_SKILL_ADVISORY)

    def test_at_save_the_rule_binds_only_the_attack_keys_label(self):
        for attack, cell, i in (("ctrl", "ControlLeft", "red_potion"), ("z", "KeyZ", HASTE),
                                ("shift", "ShiftLeft", "jump"), ("space", "Space", DEX),
                                ("ctrl", "ControlLeft", "function_14"), ("ctrl", "ControlLeft", "function_100")):
            with self.assertRaises(CK.Refusal) as e:
                CK.check_args(args(attack_key=attack, items=items(**{cell: i})), LAY, CAT)
            self.assertTrue(e.exception.code.startswith("attack_label_"), (attack, i))
            self.assertEqual(e.exception.reply()["outcome"], "refused")
        for attack, cell, i in (("ctrl", "ControlLeft", "attack"), ("ctrl", "ControlLeft", LUCKY7),
                                ("z", "KeyZ", "other_skill"), ("ctrl", "KeyZ", "red_potion"),
                                ("ctrl", "ControlLeft", "double_stab")):
            CK.check_args(args(attack_key=attack, items=items(**{cell: i})), LAY, CAT)
        CK.check_args(args(items=items(Delete="red_potion", AltLeft=HASTE, ShiftLeft="other_buff", KeyT="function_14")),
                      LAY, CAT)
        CK.check_args(args(), LAY, CAT)                                          # unlabelled attack key

    def test_a_retired_skill_on_the_attack_key(self):
        """The rule allows it; the wire never carries a retired item (the page encodes it as 0, spec 5.3 / A15), so
        the stored label is dropped by the next Save, which then has an unlabelled attack key."""
        self.assertIsNone(CK.attack_label_refusal(CAT.by_id["lucky_seven"]))
        with self.assertRaises(CK.Refusal) as e:
            CK.check_args(args(items=items(ControlLeft="lucky_seven")), LAY, CAT)
        self.assertEqual(e.exception.code, "items")
        CK.check_args(args(items=CK.encode({"ControlLeft": "lucky_seven"}, LAY, CAT)), LAY, CAT)

    def test_the_four_classes_on_the_c6_catalog(self):
        """Owner clarification (2026-12-09): C-6 changes the data, never the approved D-7 (c) contract. Real entries of
        the new catalog, each class: (1) no label, (2) the function Attack, (3) any skill-kind label (the generic and
        retired ones included) - allowed, the advisory only; (4) anything else (every other function, the 29
        owner-named reference labels among them, buffs, potions, other items) - refused with today's text. Then the
        whole catalog against today's rule written out here."""
        table = [(None, None), ("attack", None),
                 (LUCKY7, None), ("skill_14001004", None), ("other_skill", None), ("double_stab", None),
                 ("lucky_seven", None), ("dark_sight", None),
                 (HASTE, "attack_label_buff"), ("skill_4001003", "attack_label_buff"), ("other_buff", "attack_label_buff"),
                 ("haste", "attack_label_buff"),
                 (WHITE, "attack_label_potion"), ("red_potion", "attack_label_potion"),
                 ("function_14", "attack_label_function"), ("function_100", "attack_label_function"),
                 ("function_54", "attack_label_function"), ("jump", "attack_label_function"),
                 (DEX, "attack_label_other"), ("elixir", "attack_label_other")]
        for i, want in table:
            x = CAT.by_id[i] if i else None
            got = CK.attack_label_refusal(x)
            self.assertEqual(got[0] if got else None, want, i)
            if got:
                self.assertIn(f"labelled {x.name} (", got[1]); self.assertIn("Label it Attack or a skill", got[1])
        self.assertEqual((CAT.by_id["function_14"].name, CAT.by_id["function_100"].name),
                         ("Shortcut", "Face Expression 1 (F1)"))
        for x in CAT.items:
            today = x.kind == "skill" or (x.kind == "function" and x.id == "attack")
            self.assertEqual(CK.attack_label_refusal(x) is None, today, x.id)
        self.assertEqual([x.id for x in CAT.items if x.kind == "function" and CK.attack_label_refusal(x) is None],
                         ["attack"])

    def test_the_seam(self):
        self.assertEqual((CK.ATTACK_LABEL_FUNCTIONS, CK.ATTACK_LABEL_KINDS), (frozenset({"attack"}), frozenset({"skill"})))


# ------------------------------------------------------------------------------------------ the wire (5.3)
class TestWire(unittest.TestCase):
    def refused(self, a, code=None):
        with self.assertRaises(CK.Refusal, msg=a) as e:
            CK.check_args(a, LAY, CAT)
        if code:
            self.assertEqual(e.exception.code, code, a)
        return e.exception

    def test_a_valid_request(self):
        r = CK.check_args(args(base_rev=-1, hp_potion_pct=40.5, items=items(KeyZ="pick_up")), LAY, CAT)
        self.assertEqual((r.base_rev, r.attack_key, r.hp_potion_key, r.hp_potion_pct), (-1, "ctrl", "delete", 40.5))
        self.assertEqual(len(r.items), 103); self.assertEqual(r.items[CELL["KeyZ"]], N["pick_up"])
        self.assertEqual(CK.item_map(r.items, LAY, CAT), {"KeyZ": "pick_up"})
        self.assertEqual(CK.check_args(args(hp_potion_key=""), LAY, CAT).hp_potion_key, "")

    def test_exact_arguments_and_versions(self):
        a = args(); a["x"] = 1; self.refused(a, "arguments")
        a = args(); a.pop("items"); self.refused(a, "arguments")
        self.refused([], "arguments"); self.refused(args(target="map"), "arguments")
        self.refused(args(layout="ansi104.0"), "version"); self.refused(args(catalog="cosmic.3"), "version")
        for b in (True, -2, 1.0, "1", None):
            self.refused(args(base_rev=b), "arguments")

    def test_keys_and_level(self):
        for k in ("left", "right", "up", "f12", "F12", "", 1, None):
            self.refused(args(attack_key=k), "keys")
        for k in ("f1", "left", None, 3):
            self.refused(args(hp_potion_key=k), "keys")
        self.refused(args(attack_key="shift", hp_potion_key="shift"), "keys")
        for p in (True, 0, 0.99, 95.01, 96, float("nan"), float("inf"), "50", None):
            self.refused(args(hp_potion_pct=p), "keys")
        for p in (1, 95, 30.5):
            self.assertEqual(CK.check_args(args(hp_potion_pct=p), LAY, CAT).hp_potion_pct, float(p))

    def test_items(self):
        for bad in ([0] * 102, [0] * 104, "0" * 103, None, {}):
            self.refused(args(items=bad), "items")
        for v in (True, 1.0, -1, 10000, "1", None, CAT.items[-1].n + 1, N["lucky_seven"], N["elixir"]):
            it = [0] * 103; it[5] = v
            self.refused(args(items=it), "items")
        for v in (N["skill_4201003"], N["skill_14001004"]):           # catalog cleanup: an alias is never sent
            it = [0] * 103; it[5] = v
            self.refused(args(items=it), "items")
        it = [0] * 103; it[0], it[102] = max(x.n for x in CAT.items if not x.retired), 1
        CK.check_args(args(items=it), LAY, CAT)

    def test_worst_case_size_is_far_below_the_bridge_limit(self):
        """Review NIT 5: spec 5.3's worst case with real worst-case values - the largest command id, base_rev
        999999999, all 103 cells at the largest item index (9999), the longest pressable key name on BOTH keys (an upper
        bound: Save refuses equal keys), the longest level a double prints as, catalog items.9999. The bridge measures
        the command after its prefix (command_bridge.handle). Measured 2026-12-09: 869 characters with Python's spaced
        separators (counted here, an upper bound), 747 compact as the page's JSON.stringify sends it; limit 2,000."""
        from msbot.ui import command_bridge as CB
        longest = max(SCAN, key=len)
        self.assertEqual(len(longest), len("pagedown"))
        a = args(base_rev=999999999, attack_key=longest, hp_potion_key=longest, hp_potion_pct=1.0000000000000002,
                 catalog="items.9999", items=[CK.MAX_N] * len(LAY.codes))
        self.assertEqual(len(repr(a["hp_potion_pct"])), 18)
        raw = json.dumps({"id": 9007199254740991, "cmd": "keys.save", "args": a})
        self.assertLess(len(raw), CB.MAX_LEN)
        self.assertLess(len(raw), 1000)                                       # far below: about 43 % of the limit


# ------------------------------------------------------------------------------------------ the save (5.4)
class TestSave(_Root):
    def test_the_first_save_is_verified_from_the_file(self):
        a = args(attack_key="z", hp_potion_key="end", hp_potion_pct=45,
                 items=items(KeyZ=LUCKY7, End="red_potion", AltLeft="jump", KeyH=HASTE))
        out = self.save(a, first_from="map settings 100040000")
        self.assertEqual(out, {"outcome": "verified", "rev": 1, "layout": "ansi104.1", "catalog": "items.5",
                               "attack_key": "z", "hp_potion_key": "end", "hp_potion_pct": 45.0, "items": a["items"],
                               "calibration_changed": False})
        self.assertEqual(json.loads(self.path.read_text("utf-8")), {
            "schema": 1, "rev": 1, "saved_at": 1000.0, "attack_key": "z", "hp_potion_key": "end", "hp_potion_pct": 45.0,
            "layout": "ansi104.1", "catalog": "items.5", "calibration": None, "first_from": "map settings 100040000",
            "items": {"KeyZ": LUCKY7, "End": "red_potion", "AltLeft": "jump", "KeyH": HASTE}})
        self.assertEqual(CK.roles_in(self.root), CK.Roles("z", "end", 45.0, 1))
        self.assertLess(len(json.dumps(out)), 800)

    def test_restart_persistence(self):
        """A fresh load from disk (new caches, a new process view) returns exactly what was saved."""
        a = args(attack_key="x", hp_potion_key="", hp_potion_pct=70, items=items(KeyX="attack", Digit1=WHITE,
                                                                                     Numpad0=DEX))
        self.assertEqual(self.save(a)["outcome"], "verified")
        CK.layout.cache_clear(); CK.catalog.cache_clear()
        lay, cat = CK.layout(), CK.catalog()
        s = CK.stored_set(Path(str(self.root)), lay, cat)
        self.assertEqual((s["rev"], s["attack_key"], s["hp_potion_key"], s["hp_potion_pct"]), (1, "x", "", 70.0))
        self.assertEqual(CK.encode(s["items"], lay, cat), a["items"])
        self.assertEqual((s["layout"], s["catalog"], s["marks"], s["items_unreadable"]), ("ansi104.1", "items.5", {}, False))

    def test_every_value_is_read_back_never_a_count(self):
        """A file whose values differ from the intended set - one role, one item, a stamp, the revision - is
        unverified even though the write 'succeeded'."""
        for change in (lambda d: d.update(attack_key="x"), lambda d: d.update(hp_potion_pct=49.0),
                       lambda d: d.update(rev=2), lambda d: d["items"].update(KeyZ="pick_up"),
                       lambda d: d["items"].update(KeyQ="lucky_seven"), lambda d: d.update(catalog="items.2"),
                       lambda d: d.update(calibration="other"), lambda d: d.update(first_from="x"),
                       lambda d: d.update(items={"KeyZ": LUCKY7}),
                       lambda d: d["items"].update(KeyZ="haste")):
            shutil.rmtree(self.root / "character" / "profiles", True)

            def tamper(path, data, change=change):
                d = json.loads(data); change(d)
                Path(path).parent.mkdir(parents=True, exist_ok=True); Path(path).write_bytes(json.dumps(d).encode())
            with mock.patch("msbot.character_keys._atomic_write", side_effect=tamper):
                out = self.save(args(items=items(KeyZ=LUCKY7, KeyX="attack")))
            self.assertEqual(out["outcome"], "unverified", out)
            self.assertIn("differ", out["reason"])

    def test_a_revision_mismatch_is_refused_and_nothing_is_written(self):
        self.assertEqual(self.save()["outcome"], "verified")
        before = self.path.read_bytes()
        out = self.save(args(base_rev=0))                                    # the same save again: no double write
        self.assertEqual(out, {"outcome": "refused", "code": "revision",
                               "reason": "the keys were changed in another place", "stored_rev": 1})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.save(args(base_rev=1, attack_key="z"))["rev"], 2)

    def test_the_backend_check_refuses_before_any_write(self):
        seen = []

        def check(r):
            seen.append(r); return ("configuration", "the HP potion level must be above the safety stop")
        out = self.save(args(hp_potion_pct=20), check=check)
        self.assertEqual(out, {"outcome": "refused", "code": "configuration",
                               "reason": "the HP potion level must be above the safety stop"})
        self.assertEqual(seen, [CK.Roles("ctrl", "delete", 20.0, 1)])
        self.assertFalse(self.path.exists()); self.assertFalse(self.path.parent.exists())

    def test_not_saved_when_the_write_fails_or_changes_nothing(self):
        self.save(); before = self.path.read_bytes()
        with mock.patch("msbot.character_keys._atomic_write", side_effect=PermissionError("denied")):
            out = self.save(args(base_rev=1, attack_key="z"))
        self.assertEqual(out, {"outcome": "not_saved", "reason": "the keys file could not be written (PermissionError)"})
        with mock.patch("msbot.character_keys._atomic_write"):
            out = self.save(args(base_rev=1, attack_key="z"))
        self.assertEqual(out, {"outcome": "not_saved", "reason": "the keys file did not change"})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_after_the_commit_the_file_decides_never_the_exception(self):
        real = CK._atomic_write

        def write_then_fail(path, data):
            real(path, data); raise OSError("late failure")
        with mock.patch("msbot.character_keys._atomic_write", side_effect=write_then_fail):
            out = self.save()
        self.assertEqual(out["outcome"], "verified")                         # the file holds exactly the new set
        reads = []

        def raw(path):
            reads.append(path)
            raise PermissionError("no read")
        with mock.patch("msbot.character_keys._raw", side_effect=raw):       # P1's own read fails: unverified
            with mock.patch("msbot.character_keys.read_bytes", return_value=self.path.read_bytes()):
                out = self.save(args(base_rev=1, attack_key="z"))
        self.assertEqual(out, {"outcome": "unverified", "reason": "the keys file could not be read back (PermissionError)"})
        self.assertEqual(CK.roles_in(self.root).attack_key, "z")              # it did land: never "not saved"

        def garbage(path, data):
            Path(path).write_bytes(b"{broken")
        with mock.patch("msbot.character_keys._atomic_write", side_effect=garbage):
            out = self.save(args(base_rev=2, attack_key="x"))
        self.assertEqual(out["outcome"], "unverified"); self.assertIn("not JSON", out["reason"])

    def test_an_internal_error_before_the_commit_writes_nothing(self):
        out = self.save(check=lambda r: 1 / 0)
        self.assertEqual(out, {"outcome": "refused", "code": "internal",
                               "reason": "internal error ZeroDivisionError; nothing was written"})
        self.assertFalse(self.path.exists())

    def test_an_internal_error_after_the_commit_started_is_decided_by_reading(self):
        raw = self.put(b"\x00broken")
        with mock.patch("msbot.character_keys._quarantine", side_effect=RuntimeError("bug")):
            out = self.save(args(base_rev=-1))
        self.assertEqual(out, {"outcome": "not_saved", "reason": "internal error RuntimeError"})
        self.assertEqual(self.path.read_bytes(), raw)

    def test_an_unreadable_file_is_quarantined_then_replaced_by_rev_1(self):
        raw = self.put(b'{"schema": 1, "rev": true}')
        self.assertEqual(CK.stored_set(self.root, LAY, CAT)["rev"], -1)
        self.assertEqual(self.save(args(base_rev=0))["stored_rev"], -1)         # the page must send -1
        out = self.save(args(base_rev=-1), t=1765300000.0)
        self.assertEqual((out["outcome"], out["rev"]), ("verified", 1))
        kept = sorted(self.path.parent.glob("keys.json.corrupt-*"))
        self.assertEqual(len(kept), 1); self.assertEqual(kept[0].read_bytes(), raw)
        self.assertIsNone(json.loads(self.path.read_text("utf-8"))["first_from"])
        self.put(raw)                                                         # a second one in the same second
        self.assertEqual(self.save(args(base_rev=-1), t=1765300000.0)["outcome"], "verified")
        names = sorted(p.name for p in self.path.parent.glob("keys.json.corrupt-*"))
        self.assertEqual(len(names), 2); self.assertTrue(names[1].endswith("_1"), names)

    def test_a_failed_quarantine_is_not_saved(self):
        raw = self.put(b"[]")
        with mock.patch("msbot.character_keys.open", side_effect=PermissionError("denied"), create=True):
            out = self.save(args(base_rev=-1))
        self.assertEqual(out, {"outcome": "not_saved",
                               "reason": "the unreadable keys file could not be kept aside (PermissionError)"})
        self.assertEqual(self.path.read_bytes(), raw)
        self.path.unlink(); self.path.mkdir()                                  # a directory: its bytes cannot be kept
        self.assertEqual(CK.stored_set(self.root, LAY, CAT)["rev"], -1)
        out = self.save(args(base_rev=-1))
        self.assertEqual(out["outcome"], "not_saved"); self.assertIn("remove or rename it", out["reason"])
        self.assertTrue(self.path.is_dir())

    def test_a_malformed_page_only_field_keeps_the_stored_revision(self):
        self.put(doc(rev=4, items=["broken"], first_from="map settings 1"))
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertEqual((s["rev"], s["items_unreadable"], s["items"], s["attack_key"]), (4, True, {}, "ctrl"))
        out = self.save(args(base_rev=4, items=items(KeyA="attack")))
        self.assertEqual((out["outcome"], out["rev"]), ("verified", 5))
        d = json.loads(self.path.read_text("utf-8"))
        self.assertEqual((d["items"], d["first_from"]), ({"KeyA": "attack"}, "map settings 1"))   # first_from kept

    def test_unreadable_is_exactly_when_the_loader_raises(self):
        """MINOR-B: keys.state's -1 and P0's stored revision are K-1 over the same bytes."""
        cases = [doc(), doc(rev=True), doc(rev=2, items=5), b"{", doc(hp_potion_pct=0), doc(layout=7),
                 doc(attack_key="right"), doc(calibration=1), HUGE, DEEP]
        for d in cases:
            raw = self.put(d)
            try:
                CK.parse(raw); raises = False
            except CK.CharacterKeysError:
                raises = True
            s = CK.stored_set(self.root, LAY, CAT)
            self.assertEqual(s["rev"] == -1, raises, d)
            out = CK.save(self.root, CK.check_args(args(base_rev=99), LAY, CAT), LAY, CAT)
            self.assertEqual(out["stored_rev"], s["rev"], d)
        for d in (HUGE, DEEP):                       # review M1: the check's own exceptions read as unreadable (-1)
            raw = self.put(d)
            with self.assertRaises(CK.CharacterKeysError):
                CK.parse(raw)
            with self.assertRaises(CK.CharacterKeysError):
                CK.roles_in(self.root)
            self.assertEqual(CK.stored_set(self.root, LAY, CAT)["rev"], -1)
            out = self.save(args(base_rev=-1))       # and a Save replaces it (quarantined first)
            self.assertEqual((out["outcome"], out["rev"]), ("verified", 1))
            self.assertIn(raw, [q.read_bytes() for q in self.path.parent.glob("keys.json.corrupt-*")])

    def test_marks_for_items_the_page_shows_as_notices(self):
        self.put(doc(items={"KeyA": HASTE, "KeyS": "elixir", "KeyD": "gone", "F12": "attack", "Numpad9": "jump"}))
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertEqual(s["marks"], {"KeyS": "no_longer_available", "KeyD": "no_longer_available",
                                      "F12": "not_on_this_keyboard"})
        enc = CK.encode(s["items"], LAY, CAT)
        self.assertEqual(sum(1 for n in enc if n), 2)                          # the notices are dropped by the next Save
        CK.check_args(args(base_rev=3, items=enc), LAY, CAT)

    def test_an_alias_label_resolves_to_its_entry(self):
        """Catalog cleanup (owner, 2026-12-10): a stored duplicate id (another job's Haste, the second White Potion,
        the provisional 'haste') is its canonical entry on the page - no notice, kept by the next Save as that entry;
        loading never rewrites the file."""
        stored = {"KeyA": "skill_14101003", "KeyS": "haste", "KeyD": "consume_2000016", "KeyF": "skill_14001004"}
        raw = self.put(doc(items=stored))
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertEqual((s["items"], s["marks"]), ({"KeyA": HASTE, "KeyS": HASTE, "KeyD": WHITE, "KeyF": LUCKY7}, {}))
        self.assertEqual(self.path.read_bytes(), raw)
        enc = CK.encode(stored, LAY, CAT)
        self.assertEqual(enc, CK.encode(s["items"], LAY, CAT))
        self.assertEqual({LAY.codes[i]: CAT.by_n[n].id for i, n in enumerate(enc) if n}, s["items"])
        self.assertEqual(CK.marks(stored, LAY, CAT), {})
        CK.check_args(args(base_rev=3, items=enc), LAY, CAT)

    def test_an_unknown_or_retired_label_is_kept_on_load(self):
        """Owner requirement (C-6, 2026-12-09): every saved label still resolves. An id the loaded catalog does not
        know (another client's catalog, a newer catalog) or a retired one is marked unavailable and KEPT: loading never
        rewrites the file and the item map carries the id unchanged to the page; a retired label keeps its name. Only
        the user's next Save drops it, which the page announces (spec 7.4)."""
        stored = {"KeyA": "classic_skill_1001", "KeyS": "dark_sight", "KeyD": LUCKY7, "KeyF": "skill_99999999",
                  "KeyG": "npc_chat"}               # (an alias resolves instead: test_an_alias_label_resolves_to_its_entry)
        raw = self.put(doc(items=stored, catalog="items.99"))
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertEqual((s["items"], s["catalog"], s["items_unreadable"]), (stored, "items.99", False))
        self.assertEqual(s["marks"], {c: "no_longer_available" for c in ("KeyA", "KeyS", "KeyF", "KeyG")})
        self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "delete", 50.0, 3))   # the run is unaffected
        self.assertEqual(self.path.read_bytes(), raw)                                     # nothing rewritten on load
        self.assertEqual((CAT.by_id["dark_sight"].name, CAT.by_id["npc_chat"].name), ("Dark Sight", "NPC / Chat"))
        enc = CK.encode(stored, LAY, CAT)
        self.assertEqual({LAY.codes[i]: CAT.by_n[n].id for i, n in enumerate(enc) if n}, {"KeyD": LUCKY7})


class TestCalibrationStamp(_Root):
    """4.3 / D-6 (a): the stamp is the fingerprint at save time; the advisory needs both stamps, different; the keys
    stay in force; a Save with no other change re-stamps."""

    def test_stamp_advisory_and_restamp(self):
        self.save()                                                           # before any calibration: null stamp
        self.assertIsNone(json.loads(self.path.read_text("utf-8"))["calibration"])
        self.fingerprint("aaa", 200.0)
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertEqual((s["calibration_changed"], s["calibrated_at"]), (False, 200.0))   # null stored: no advisory
        self.assertEqual(self.save(args(base_rev=1))["calibration_changed"], False)
        self.assertEqual(json.loads(self.path.read_text("utf-8"))["calibration"], "aaa")
        self.fingerprint("bbb", 300.0)                                         # a recalibration
        s = CK.stored_set(self.root, LAY, CAT)
        self.assertTrue(s["calibration_changed"])
        self.assertEqual(CK.roles_in(self.root), CK.Roles("ctrl", "delete", 50.0, 2))      # still in force
        out = self.save(args(base_rev=2))                                     # Save with no other change
        self.assertEqual((out["outcome"], out["calibration_changed"]), ("verified", False))
        self.assertFalse(CK.stored_set(self.root, LAY, CAT)["calibration_changed"])
        (self.root / "character" / "profiles" / "character" / "character.json").unlink()
        self.assertFalse(CK.stored_set(self.root, LAY, CAT)["calibration_changed"])         # null current: none
        self.assertEqual(CK.calibration(self.root), (None, None))

    def test_a_character_json_the_checks_cannot_handle_has_no_stamp(self):
        """Review M1 (calibration): deep nesting and an integer too large for a float never raise; the readable
        fingerprint is kept; keys.state and the Save keep working."""
        p = self.root / "character" / "profiles" / "character" / "character.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'{"fingerprint": "aaa", "calibrated": ' + b"9" * 400 + b"}")
        self.assertEqual(CK.calibration(self.root), ("aaa", None))
        p.write_bytes(b'{"fingerprint": "aaa", "x": ' + b"[" * 100000 + b"]" * 100000 + b"}")
        self.assertEqual(CK.calibration(self.root), (None, None))
        self.assertEqual(self.save()["outcome"], "verified")
        self.assertEqual(CK.stored_set(self.root, LAY, CAT)["rev"], 1)

    def test_only_a_malformed_calibration_stamp_suppresses_the_advisory(self):
        """Review NIT 4 (spec 4.1): another malformed page-only field keeps the advisory; a bad `calibration` drops
        it."""
        self.fingerprint("bbb")
        cases = [({}, False, True),                                            # (fields, items unreadable, advisory)
                 ({"items": ["broken"]}, True, True), ({"layout": 7}, True, True), ({"catalog": None}, True, True),
                 ({"calibration": 5}, True, False), ({"calibration": 5, "items": 5}, True, False),
                 ({"calibration": None}, False, False), ({"calibration": "bbb", "items": 5}, True, False)]
        for extra, unreadable, advised in cases:
            self.put(doc(**{"calibration": "aaa", **extra}))
            s = CK.stored_set(self.root, LAY, CAT)
            self.assertEqual((s["rev"], s["items_unreadable"], s["calibration_changed"]), (3, unreadable, advised),
                             extra)

    def test_the_helpers(self):
        self.assertFalse(CK.calibration_changed(None, "a")); self.assertFalse(CK.calibration_changed("a", None))
        self.assertFalse(CK.calibration_changed("a", "a")); self.assertTrue(CK.calibration_changed("a", "b"))
        self.fingerprint(5, True)
        self.assertEqual(CK.calibration(self.root), (None, None))
        self.assertFalse(math.isnan(CK.DEFAULTS["hp_potion_pct"]))
        self.assertEqual(CK.DEFAULTS, {"attack_key": "ctrl", "hp_potion_key": "", "hp_potion_pct": 50.0})


if __name__ == "__main__":
    unittest.main()
