"""0.1.6 Combat & Job Support, package C1 (M6.1): the character's combat skill setting (combat.json,
msbot.combat_config), its Keyboard Mapping lookup, the range for display and the readiness line.

Acceptance (proposal revision 3; the lead's C1 brief):
- A2: every lookup case of the skill AND of the MP potion (none, one, several, a key the bot cannot press, a role-key
  conflict, an unknown / retired id, not an attack skill, unreadable keys), aliases resolved; never a guess (D-7);
- the range for display: base + passive bonus, WITH its source label (an estimate stays an estimate; a level the data
  lacks: the base only, with a note);
- combat.json: format 1 exactly, atomic write confirmed by reading it back (never a delay); a missing, damaged or
  unknown-format file reads as off (+ a note) and never raises;
- readiness: informational only - optional, never in "blocking", never changes start_ok or any other item, the wizard's
  Finish rule or the Dashboard's readiness line / capability rows; present only when a skill is switched on or its
  setting cannot be read;
- A3: nothing adds a key - the run's configuration (app_config.resolve: its session keys, the release guard's list) is
  identical with and without combat.json, and no runtime / input module reads the new files;
- A4 (0.1.6 side): the character profile and keys writers leave combat.json byte-identical.
The combat.save command and the Farming page's data: tests/test_combat_commands.py. Offline; nothing presses a key."""
import json
import os
import re
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from msbot import character_keys as CK
from msbot import combat_config as CC
from msbot.smart_patrol import app_config as AC
from msbot.smart_patrol import jump_attack as JA
from msbot.smart_patrol import skill as SKILL
from msbot import combat_profile as P
from msbot import readiness as RD
from msbot.farm.config import FarmConfig
from msbot.ui import dashboard_commands as DC
from msbot.ui import onboarding_commands as OC
from tests import synthetic as S

# 0.1.6: the tests marked INERT_PIN pin the inert state (the live constants False, no app authorization naming skill /
# mp_potions / jump_attack, their texts). Skipped while the live constants are on: the combat test builds and, since
# the owner's D-a (2026-12-13), the 0.1.6 release (tests/test_v016_test_build.py covers that state).
INERT_PIN = unittest.skipIf(SKILL.SKILL_ATTACK_LIVE_APPROVED or SKILL.MP_POTION_LIVE_APPROVED
                            or JA.JUMP_ATTACK_LIVE_APPROVED,
                            "0.1.6: the live constants are on (test builds; the release since owner D-a)")

ROOT = Path(__file__).resolve().parents[1]
LAY, CAT = CK.layout(), CK.catalog()
PROF = P.profile()
LUCKY7, KEEN, HASTE, BLUE, ELIXIR = "skill_4001344", "skill_4000001", "skill_4101004", "consume_2000003", "consume_2000006"
NOT_USED = "This version does not use the combat skill yet. When the bot attacks, it uses your Attack key."
OK_TEXT = "Lucky Seven on key A is saved. " + NOT_USED
# a text that says the bot attacks, or uses / presses the skill (NOT_USED_YET's own conditional "When the bot attacks"
# is removed before the check)
CLAIMS = r"(?i)\bthe bot (attacks|presses|uses (lucky|the skill|it))\b|attacks with|press(es|ed)? lucky|\bthrows\b"


def keys_doc(items, attack="ctrl", hp="delete"):
    return {"schema": 1, "rev": 1, "saved_at": 0.0, "attack_key": attack, "hp_potion_key": hp, "hp_potion_pct": 50.0,
            "layout": LAY.version, "catalog": CAT.version, "calibration": None, "first_from": None, "items": items}


def view(items, attack="ctrl", hp="delete"):
    return CC.KeysView(items, CK.Roles(attack, hp, 50.0, 1))


def on(skill=LUCKY7, level=8):
    return CC.Config(skill, True, level)


class _Root(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "character").mkdir()                       # a data folder with a character profile (CP.enabled)
        self.path = CC.combat_path(self.root)

    def keys(self, items, **kw):
        """Write keys.json; every rewrite gets a later modification time than the one before (the page data caches by
        the file's stamp, and two writes can fall within the file system's clock resolution)."""
        p = CK.keys_path(self.root); p.parent.mkdir(parents=True, exist_ok=True)
        before = p.stat().st_mtime_ns if p.exists() else 0
        p.write_text(json.dumps(keys_doc(items, **kw)), encoding="utf-8")
        t = max(p.stat().st_mtime_ns, before + 2_000_000_000)
        os.utime(p, ns=(t, t))

    def combat(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())


# ------------------------------------------------------------------------------------------ the file
class TestFile(_Root):
    def test_beside_the_character_profile(self):
        self.assertEqual(self.path, self.root / "character" / "profiles" / "character" / "combat.json")
        self.assertEqual(self.path.parent, CK.keys_path(self.root).parent)

    def test_no_file_is_no_skill(self):
        self.assertEqual(CC.read(self.root), (CC.NONE, None))
        self.assertEqual(CC.NONE, CC.Config(None, False, None))
        self.assertIsNone(CC.stamp(self.root))

    def test_save_writes_format_1_and_confirms_it_by_reading_it_back(self):
        out = CC.save(self.root, on())
        self.assertEqual(out, {"outcome": "verified", "format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual(json.loads(self.path.read_bytes()), {"format": 1, "skill": LUCKY7, "enabled": True,
                                                             "passive_level": 8})
        self.assertEqual(CC.read(self.root), (on(), None))
        self.assertIsNotNone(CC.stamp(self.root))
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["combat.json"])     # no .tmp left
        self.assertEqual(CC.save(self.root, CC.NONE)["skill"], None)
        self.assertEqual(CC.read(self.root), (CC.NONE, None))

    def test_a_failed_write_is_not_saved_and_a_different_file_is_unverified(self):
        CC.save(self.root, on())
        before = self.path.read_bytes()
        with mock.patch.object(CC, "_atomic_write", side_effect=OSError("disk full")), \
                self.assertLogs("msbot.combat", "WARNING"):
            out = CC.save(self.root, on(level=1))
        self.assertEqual(out, {"outcome": "not_saved", "reason": "the combat skill setting could not be written (OSError)"})
        self.assertEqual(self.path.read_bytes(), before)

        def other(path, data):                                   # something else lands in the file
            Path(path).write_bytes(json.dumps({"format": 1, "skill": None, "enabled": False, "passive_level": None}).encode())
        with mock.patch.object(CC, "_atomic_write", side_effect=other):
            self.assertEqual(CC.save(self.root, on(level=1))["outcome"], "unverified")
        with mock.patch.object(CC, "_atomic_write", side_effect=lambda p, d: Path(p).write_bytes(b"{")):
            out = CC.save(self.root, on(level=1))
        self.assertEqual(out["outcome"], "unverified"); self.assertIn("not usable", out["reason"])
        with mock.patch.object(CC, "_atomic_write", side_effect=OSError("x")), mock.patch.object(
                Path, "read_bytes", side_effect=PermissionError("locked")), self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(CC.save(self.root, on())["outcome"], "unverified")      # cannot tell: never "not saved"

    def test_a_damaged_or_unknown_file_reads_as_off_with_a_note_and_never_raises(self):
        cases = {b"\xff": "the file is damaged", b"{not json": "the file is damaged", b"[1]": "the file is damaged",
                 b"[" * 3000: "the file is damaged", b" " * 5000: "the file is too large",
                 json.dumps({"format": True}).encode(): "the file is damaged",
                 json.dumps({"format": "1", "skill": LUCKY7}).encode(): "the file is damaged",
                 json.dumps({"skill": LUCKY7}).encode(): "the file is damaged",
                 json.dumps({"format": 1, "skill": LUCKY7, "enabled": True}).encode(): "the file has unexpected fields",
                 json.dumps({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, "x": 1}).encode():
                     "the file has unexpected fields",
                 json.dumps({"format": 1, "skill": "Lucky Seven", "enabled": True, "passive_level": 8}).encode():
                     "the skill is not an item id",
                 json.dumps({"format": 1, "skill": LUCKY7, "enabled": 1, "passive_level": 8}).encode(): "the file is damaged",
                 json.dumps({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": True}).encode():
                     "the file is damaged",
                 json.dumps({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": -1}).encode():
                     "the file is damaged"}
        for data, why in cases.items():
            with self.subTest(data[:40]), self.assertLogs("msbot.combat", "WARNING"):
                self.combat(data)
                self.assertEqual(CC.read(self.root), (CC.NONE, CC.UNREADABLE_NOTE.format(why=why)))
        self.path.unlink(); self.path.mkdir()                                     # a folder in its place
        with self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(CC.read(self.root), (CC.NONE, CC.LOCKED_NOTE.format(why="the file cannot be read")))
        for t in (CC.UNREADABLE_NOTE, CC.LOCKED_NOTE, CC.OTHER_FORMAT_NOTE):      # customer words
            self.assertNotIn("json", t.lower())
        self.assertNotIn("Choose it again", CC.LOCKED_NOTE)                       # save refuses such a file (N1)
        self.path.rmdir()
        with mock.patch.object(CC, "READ_MAX", 6000), self.assertLogs("msbot.combat", "WARNING"):
            self.combat(b" " * 6001)                                              # beyond what is read at all
            self.assertEqual(CC.read(self.root), (CC.NONE, CC.LOCKED_NOTE.format(why="the file is too large")))
        for fmt, pad in ((2, 0), (0, 0), (17, 0), (2, 9000)):                    # another (a newer) version's format,
            with self.subTest(fmt=fmt, pad=pad), self.assertLogs("msbot.combat", "WARNING"):   # whatever its size (N1)
                self.combat(json.dumps({"format": fmt, "skill": LUCKY7, "x": [1] * pad}).encode())
                self.assertEqual(CC.read(self.root), (CC.NONE, CC.OTHER_FORMAT_NOTE.format(
                    why=f"its format {fmt} is not known to this version")))

    def test_another_formats_file_is_never_overwritten_a_damaged_one_is_replaced(self):
        """m8: a newer version's combat.json (kept for a rollback) is refused by save, byte for byte unchanged."""
        data = json.dumps({"format": 2, "skill": LUCKY7, "rotation": ["a", "s"]}).encode()
        self.combat(data)
        with self.assertLogs("msbot.combat", "WARNING"):
            out = CC.save(self.root, on())
        self.assertEqual((out["outcome"], out["code"]), ("refused", "other_format"))
        self.assertEqual(out["reason"], "Your combat skill setting was saved by another version of the bot (its format 2 "
                                        "is not known to this version); this version does not overwrite it")
        self.assertEqual(self.path.read_bytes(), data)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["combat.json"])
        big = json.dumps({"format": 2, "skill": LUCKY7, "rotation": ["a"] * 3000}).encode()   # N1: beyond the 4 KB cap
        self.assertGreater(len(big), CC.MAX_BYTES)
        self.combat(big)
        with self.assertLogs("msbot.combat", "WARNING"):
            out = CC.save(self.root, on())
        self.assertEqual((out["outcome"], out["code"]), ("refused", "other_format"))
        self.assertEqual(self.path.read_bytes(), big)
        for damaged in (b"{", b"\xff", json.dumps({"format": "2"}).encode(), json.dumps({"format": 1}).encode(),
                        b"{" + b" " * 5000, json.dumps({"format": 1, "skill": LUCKY7, "x": [1] * 3000}).encode()):
            with self.subTest(damaged[:20]):
                self.combat(damaged)
                self.assertEqual(CC.save(self.root, on())["outcome"], "verified")
                self.assertEqual(CC.read(self.root), (on(), None))

    def test_a_file_that_cannot_be_read_is_never_overwritten(self):
        """N1: when the existing combat.json cannot be read (its format cannot be checked), save refuses and writes
        nothing; so does a file beyond what is read at all."""
        data = json.dumps({"format": 2, "skill": LUCKY7}).encode()
        self.combat(data)
        real = open
        def locked(path, *a, **k):
            if Path(path) == self.path:
                raise PermissionError("locked")
            return real(path, *a, **k)
        with mock.patch("builtins.open", side_effect=locked), mock.patch.object(CC, "_atomic_write") as write, \
                self.assertLogs("msbot.combat", "WARNING"):
            out = CC.save(self.root, on())
        write.assert_not_called()
        self.assertEqual((out["outcome"], out["code"]), ("refused", "unreadable"))
        self.assertEqual(out["reason"], "Your saved combat skill setting cannot be read, so this version does not "
                                        "overwrite it")
        self.assertEqual(self.path.read_bytes(), data)
        self.path.unlink(); self.path.mkdir()                                     # a folder in its place
        with mock.patch.object(CC, "_atomic_write") as write, self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(CC.save(self.root, on())["code"], "unreadable")
        write.assert_not_called(); self.assertTrue(self.path.is_dir())
        self.path.rmdir()
        self.combat(b" " * 6001)
        with mock.patch.object(CC, "READ_MAX", 6000), mock.patch.object(CC, "_atomic_write") as write, \
                self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(CC.save(self.root, on())["code"], "unreadable")
        write.assert_not_called(); self.assertEqual(self.path.read_bytes(), b" " * 6001)

    def test_0_1_6_writers_of_the_profile_and_the_keys_leave_combat_json_byte_identical(self):
        """A4, the current side: the character profile (character_profile.save -> ConfigStore.save_profile) and the
        keys (character_keys.save) are written with their known fields only and never touch combat.json. The 0.1.5
        code's own run (tag release-0.1.5) is checked separately (the C1 report)."""
        from msbot import character_profile as CPF
        from msbot.config import ConfigStore
        data = b'{\n "format": 1,\n "skill": "skill_4001344",\n "enabled": true,\n "passive_level": 8\n}\n'
        self.combat(data)
        store = ConfigStore(self.root)
        self.assertTrue(CPF.save(store, S.profile()))
        self.assertIsNotNone(CPF.load(store))
        req = CK.check_args({"target": "character", "layout": LAY.version, "catalog": CAT.version, "base_rev": 0,
                             "attack_key": "ctrl", "hp_potion_key": "delete", "hp_potion_pct": 50,
                             "items": [CAT.by_id[LUCKY7].n if c == "KeyA" else 0 for c in LAY.codes]}, LAY, CAT)
        self.assertEqual(CK.save(self.root, req, LAY, CAT)["outcome"], "verified")
        self.assertEqual(self.path.read_bytes(), data)


# ------------------------------------------------------------------------------------------ A2: the lookups
class TestSkillLookup(unittest.TestCase):
    def look(self, items, cfg=None, prof=PROF, **kw):
        return CC.skill_lookup(cfg or on(), prof, CAT, view(items, **kw), LAY.codes)

    def test_off(self):
        for cfg in (CC.NONE, CC.Config(LUCKY7, False, 8), CC.Config(None, True, None)):
            self.assertEqual(CC.skill_lookup(cfg, PROF, CAT, view({"KeyA": LUCKY7})), CC.Lookup(CC.OFF))

    @INERT_PIN
    def test_exactly_one_key(self):
        r = self.look({"KeyA": LUCKY7, "Digit1": BLUE})
        self.assertEqual((r.state, r.item, r.name, r.key, r.codes, r.text), (CC.OK, LUCKY7, "Lucky Seven", "a", ("KeyA",), OK_TEXT))
        self.assertEqual(r.to_json()["keys"], ["A"])
        self.assertNotRegex(r.text, r"(?i)\bpress(es|ed)? lucky|uses? lucky|throws")     # never claims the skill is pressed

    def test_aliases_resolve_on_both_sides(self):
        self.assertEqual(self.look({"KeyA": "lucky_seven"}).state, CC.OK)                 # the key's stored alias
        r = self.look({"KeyA": LUCKY7}, cfg=on("lucky_seven"))                             # the setting's alias
        self.assertEqual((r.state, r.item), (CC.OK, LUCKY7))

    @INERT_PIN
    def test_on_no_key(self):
        for items in ({}, {"KeyA": HASTE}, {"KeyA": "dark_sight"}):
            r = self.look(items)
            self.assertEqual((r.state, r.codes, r.key), (CC.NOT_MAPPED, (), None))
            self.assertEqual(r.text, "Lucky Seven is not on a key yet - put it on a key in Keyboard Mapping. " + NOT_USED)

    @INERT_PIN
    def test_several_keys_are_listed_never_guessed(self):
        r = self.look({"KeyS": LUCKY7, "KeyA": "lucky_seven", "Digit2": LUCKY7})
        self.assertEqual((r.state, r.key, r.codes), (CC.SEVERAL, None, ("Digit2", "KeyA", "KeyS")))   # layout order
        self.assertEqual(r.text, "Lucky Seven is on several keys (2, A, S). The bot does not guess which one is meant: "
                                 "leave it on one key in Keyboard Mapping. " + NOT_USED)

    @INERT_PIN
    def test_a_key_the_bot_cannot_press(self):
        for code, shown in (("F5", "F5"), ("KeyT", "T"), ("ControlRight", "R Ctrl"), ("Numpad1", "Num 1")):
            r = self.look({code: LUCKY7})
            self.assertEqual((r.state, r.key, r.codes), (CC.UNPRESSABLE, None, (code,)), code)
            self.assertTrue(r.text.startswith(f"Lucky Seven is on {shown}, a key the bot cannot press."), r.text)
        self.assertIn("Q R S V W X Z", CC.PRESSABLE_TEXT)
        self.assertTrue(r.text.endswith(NOT_USED))

    def test_l_ctrl_and_delete_the_text_and_the_rule_agree(self):
        """m5: L Ctrl (and Delete) can carry the skill only when it is not the Attack key (the HP potion key); the key
        list the customer reads says exactly that."""
        self.assertIn("L Ctrl, L Shift", CC.PRESSABLE_TEXT)
        self.assertTrue(CC.PRESSABLE_TEXT.endswith("- but not your Attack key or your HP potion key"))
        self.assertEqual(self.look({"ControlLeft": LUCKY7}, attack="z").state, CC.OK)
        self.assertEqual(self.look({"ControlLeft": LUCKY7}).role, "your Attack key")          # attack ctrl
        self.assertEqual(self.look({"Delete": LUCKY7}, hp="insert").state, CC.OK)
        self.assertEqual(self.look({"Delete": LUCKY7}).role, "your HP potion key")
        for code in ("AltLeft", "ArrowUp"):                                                  # never: a job of the bot's
            self.assertEqual(self.look({code: LUCKY7}, attack="z", hp="insert").state, CC.ROLE_CONFLICT)
            self.assertNotIn(CC.key_text(code), CC.PRESSABLE_TEXT.replace("Page Up", ""))

    def test_a_key_with_another_job(self):
        cases = {"ControlLeft": "your Attack key", "Delete": "your HP potion key", "AltLeft": "the jump key",
                 "ArrowLeft": "a movement key", "ArrowRight": "a movement key", "ArrowUp": "a movement key",
                 "ArrowDown": "a movement key", "F12": "the emergency stop (F12)"}
        for code, role in cases.items():
            r = self.look({code: LUCKY7})
            self.assertEqual((r.state, r.role, r.key), (CC.ROLE_CONFLICT, role, None), code)
            self.assertIn(f"which is {role}. Give it a key of its own in Keyboard Mapping.", r.text)
        r = self.look({"KeyZ": LUCKY7}, attack="z")                                       # the character's own roles
        self.assertEqual((r.state, r.role), (CC.ROLE_CONFLICT, "your Attack key"))
        r = self.look({"Digit3": LUCKY7}, hp="3")
        self.assertEqual((r.state, r.role), (CC.ROLE_CONFLICT, "your HP potion key"))
        self.assertEqual(self.look({"Delete": LUCKY7}, hp="").state, CC.OK)              # no HP potion key: Delete is free

    def test_an_unknown_or_retired_id(self):
        for sid in ("skill_9999999", "dark_sight", "nonsense"):
            r = self.look({"KeyA": LUCKY7}, cfg=on(sid))
            self.assertEqual((r.state, r.item, r.name), (CC.UNKNOWN, sid, None), sid)
            self.assertIn("no longer in the item list", r.text)

    def test_not_an_attack_skill_of_the_profile(self):
        for sid in (HASTE, "attack", "double_stab", "skill_2001005"):    # a buff, the basic attack, two attack skills
            r = self.look({"KeyA": sid}, cfg=on(sid))
            self.assertEqual(r.state, CC.NOT_ATTACK_SKILL, sid)
            self.assertIn("is not a combat skill the bot knows", r.text)
        r = self.look({"KeyA": LUCKY7}, prof=P.generic(P.NOTE.format(why="the file is missing")))
        self.assertEqual(r.state, CC.NOT_ATTACK_SKILL)
        self.assertIn("could not be used (the file is missing)", r.text)                  # the generic profile's note

    @INERT_PIN
    def test_unreadable_keys(self):
        r = CC.skill_lookup(on(), PROF, CAT, CC.KeysView({}, None, True))
        self.assertEqual((r.state, r.text), (CC.KEYS_UNREADABLE, CK.USER_TEXT + ". " + NOT_USED))

    @INERT_PIN
    def test_no_text_claims_the_skill_is_used_or_that_the_bot_attacks(self):
        """M1 / m1: every skill text but off ends with the "not used yet" sentence; none says the bot attacks."""
        looks = [self.look(i, cfg=c, **kw) for i, c, kw in (
            ({"KeyA": LUCKY7}, None, {}), ({}, None, {}), ({"KeyA": LUCKY7, "KeyS": LUCKY7}, None, {}),
            ({"F5": LUCKY7}, None, {}), ({"ControlLeft": LUCKY7}, None, {}), ({"KeyA": LUCKY7}, on("dark_sight"), {}),
            ({"KeyA": HASTE}, on(HASTE), {}))]
        looks.append(CC.skill_lookup(on(), PROF, CAT, CC.KeysView({}, None, True)))
        self.assertEqual(len({r.state for r in looks}), 8)
        for r in looks:
            self.assertTrue(r.text.endswith(" " + NOT_USED), r.text)
            self.assertNotRegex(r.text.replace(NOT_USED, ""), CLAIMS)
        self.assertNotRegex(NOT_USED.replace("When the bot attacks, it uses your Attack key.", ""), CLAIMS)
        from msbot import readiness as RD2
        self.assertTrue(RD2.COMBAT_SKILL_UNCHECKED.endswith(NOT_USED))
        for t in (CC.UNREADABLE_NOTE, CC.OTHER_FORMAT_NOTE):
            self.assertNotRegex(t, CLAIMS)


class TestMpPotionLookup(unittest.TestCase):
    def look(self, items, **kw):
        return CC.mp_potion_lookup(CAT, view(items, **kw), LAY.codes)

    @INERT_PIN
    def test_the_same_cases(self):
        self.assertEqual((self.look({}).state, self.look({}).text),
                         (CC.NOT_MAPPED, "No MP potion is on a key. MP potions are not used in this version."))
        self.assertEqual(self.look({"KeyA": LUCKY7, "Delete": "consume_2000002"}).state, CC.NOT_MAPPED)  # an HP potion
        r = self.look({"Digit1": BLUE})
        self.assertEqual((r.state, r.item, r.name, r.key, r.text),
                         (CC.OK, BLUE, "Blue Potion", "1", "Blue Potion on key 1. MP potions are not used in this version."))
        self.assertEqual((self.look({"Digit1": "blue_potion"}).state, self.look({"Digit1": "blue_potion"}).item),
                         (CC.OK, BLUE))                                                     # the retired alias resolves
        r = self.look({"Digit2": ELIXIR, "Digit1": BLUE})
        self.assertEqual((r.state, r.item, r.name, r.codes), (CC.SEVERAL, None, "MP potions", ("Digit1", "Digit2")))
        self.assertEqual(r.text, "MP potions are on several keys (1, 2). The bot does not guess which one is meant: "
                                 "leave it on one key in Keyboard Mapping. MP potions are not used in this version.")
        r = self.look({"Digit1": BLUE, "Digit2": "blue_potion"})
        self.assertEqual((r.state, r.name), (CC.SEVERAL, "Blue Potion"))
        r = self.look({"Delete": BLUE})
        self.assertEqual((r.state, r.role), (CC.ROLE_CONFLICT, "your HP potion key"))
        self.assertEqual(self.look({"F1": BLUE}).state, CC.UNPRESSABLE)
        self.assertEqual(self.look({"Digit1": "mana_elixir"}).item, ELIXIR)
        self.assertEqual(CC.mp_potion_lookup(CAT, CC.KeysView({}, None, True)).state, CC.KEYS_UNREADABLE)


class TestReadKeys(_Root):
    def test_the_keys_file_through_its_own_parser(self):
        self.assertEqual(CC.read_keys(self.root), CC.KeysView({}))
        self.keys({"KeyA": LUCKY7})
        k = CC.read_keys(self.root)
        self.assertEqual((k.items, k.roles.attack_key, k.unreadable), ({"KeyA": LUCKY7}, "ctrl", False))
        p = CK.keys_path(self.root)
        p.write_text(json.dumps(dict(keys_doc({}), items=[1])), encoding="utf-8")         # an unreadable item list
        self.assertTrue(CC.read_keys(self.root).unreadable)
        p.write_text('{"schema": 9}', encoding="utf-8")                                    # the run refuses it
        with self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(CC.read_keys(self.root), CC.KeysView({}, None, True))


# ------------------------------------------------------------------------------------------ the range
class TestRange(unittest.TestCase):
    def test_base_plus_the_passive_bonus_with_its_label(self):
        R = lambda lv: CC.skill_range(PROF, LUCKY7, lv)                                       # noqa: E731
        self.assertEqual((R(8).value, R(8).source, R(8).text, R(8).note), (290, "estimate", "about 290 px (estimate)", ""))
        L, K = PROF.entry(LUCKY7), PROF.entry(KEEN)                                          # where each part comes from
        self.assertEqual(R(8).basis, ("base: " + L["range_px"]["source"],
                                      "Keen Eyes 8: " + K["range_bonus_px"]["per_level"]["8"]["source"]))
        self.assertEqual(R(None).basis, ("base: " + L["range_px"]["source"],))
        self.assertEqual(R(4).basis, R(None).basis)                                          # a gap adds nothing
        self.assertEqual((R(1).value, R(1).text), (115, "about 115 px (estimate)"))
        self.assertEqual((R(0).value, R(0).text, R(0).note), (90, "about 90 px (estimate)", ""))
        self.assertEqual((R(None).value, R(None).note), (90, "Keen Eyes level not set: the base range only."))
        for lv in range(2, 8):                                                               # the gap: never interpolated
            self.assertEqual((R(lv).value, R(lv).source), (90, "estimate"), lv)
            self.assertIn(f"Keen Eyes level {lv}: its range bonus is not in the bot's data yet", R(lv).note)
        self.assertNotIn("measured", "".join(R(lv).text for lv in [None, *range(9)]))
        self.assertIsNone(CC.skill_range(PROF, HASTE, 8))
        self.assertEqual(CC.skill_range(PROF, "attack", None).text, "70 px (built-in)")

    def test_labels_of_a_sum(self):
        d = json.loads((ROOT / P.RESOURCE).read_text(encoding="utf-8"))
        d["entries"][LUCKY7]["range_px"] = {"value": 100, "source": "data: a test value"}
        prof = P.from_bytes(json.dumps(d).encode())
        self.assertIsNone(prof.note)
        self.assertEqual(CC.skill_range(prof, LUCKY7, 8).text, "300 px (data)")              # data + data stays data
        self.assertEqual(CC.skill_range(prof, LUCKY7, 8).basis[0], "base: data: a test value")
        d["entries"][LUCKY7]["range_px"] = {"value": 100, "source": "measured: a test recording"}
        prof = P.from_bytes(json.dumps(d).encode())
        self.assertEqual(CC.skill_range(prof, LUCKY7, 8).text, "about 300 px (estimate)")   # mixed: derived
        self.assertEqual(CC.skill_range(prof, LUCKY7, 0).text, "100 px (measured)")          # one part keeps its kind
        bonus = d["entries"][KEEN]["range_bonus_px"]["per_level"]
        for kind, kept in (("measured", False), ("estimate", False), ("built-in", True), ("data", True)):
            d["entries"][LUCKY7]["range_px"] = {"value": 100, "source": f"{kind}: a test value"}
            bonus["8"] = {"value": 200, "source": f"{kind}: another test value"}
            prof = P.from_bytes(json.dumps(d).encode())
            self.assertIsNone(prof.note)
            self.assertEqual(CC.skill_range(prof, LUCKY7, 8).source, kind if kept else "estimate", kind)   # m6

    def test_the_table_of_the_level_selector(self):
        t = CC.range_table(PROF, LUCKY7)
        self.assertEqual([r["level"] for r in t], [None, *range(9)])
        self.assertEqual([r["value"] for r in t], [90, 90, 115, 90, 90, 90, 90, 90, 90, 290])
        self.assertEqual(t[0]["note"], "Keen Eyes level not set: the base range only.")
        self.assertEqual(CC.range_table(PROF, "attack"), [{"level": None, "value": 70, "source": "built-in", "note": "",
                                                          "text": "70 px (built-in)",
                                                          "basis": ["base: built-in: the bot's built-in basic attack"]}])
        self.assertEqual({r["source"] for r in t}, {"estimate"})


# ------------------------------------------------------------------------------------------ the save request
class TestCheckArgs(unittest.TestCase):
    def check(self, **kw):
        a = {"skill": LUCKY7, "enabled": True, "passive_level": 8}; a.update(kw)
        return CC.check_args(a, PROF, CAT)

    def refused(self, code, a):
        with self.assertRaises(CK.Refusal) as e:
            CC.check_args(a, PROF, CAT)
        self.assertEqual(e.exception.code, code, a)
        return e.exception.reason

    def test_accepted_and_stored_by_the_canonical_id(self):
        self.assertEqual(self.check(), on())
        self.assertEqual(self.check(skill="lucky_seven"), on())
        self.assertEqual(self.check(enabled=False, passive_level=None), CC.Config(LUCKY7, False, None))
        for lv in range(9):
            self.assertEqual(self.check(passive_level=lv).passive_level, lv)
        self.assertEqual(self.check(skill=None, enabled=False, passive_level=None), CC.NONE)

    def test_refused(self):
        base = {"skill": LUCKY7, "enabled": True, "passive_level": 8}
        self.refused("args", {"skill": LUCKY7, "enabled": True})
        self.refused("args", dict(base, x=1))
        self.refused("args", [])
        self.refused("args", dict(base, enabled=1))
        self.refused("args", dict(base, passive_level=True))
        self.refused("args", dict(base, passive_level="8"))
        self.refused("args", dict(base, passive_level=-1))
        self.assertEqual(self.refused("args", dict(base, passive_level=9)), "Keen Eyes goes from 0 to 8")
        self.refused("no_skill", dict(base, skill=None, passive_level=None))
        self.refused("args", dict(base, skill=None, enabled=False))
        self.refused("unknown", dict(base, skill="skill_9999999"))
        self.refused("unknown", dict(base, skill="dark_sight"))
        self.refused("unknown", dict(base, skill=3))
        self.refused("not_attack_skill", dict(base, skill=HASTE, passive_level=None))
        self.refused("not_attack_skill", dict(base, skill="attack", passive_level=None))
        d = json.loads((ROOT / P.RESOURCE).read_text(encoding="utf-8"))
        del d["entries"][LUCKY7]["passive"]
        prof = P.from_bytes(json.dumps(d).encode())
        with self.assertRaises(CK.Refusal) as e:
            CC.check_args(base, prof, CAT)
        self.assertEqual(e.exception.reason, "Lucky Seven has no passive level")
        self.assertEqual(CC.check_args(dict(base, passive_level=None), prof, CAT), CC.Config(LUCKY7, True, None))


# ------------------------------------------------------------------------------------------ readiness
class TestReadiness(_Root):
    def setUp(self):
        super().setUp()
        if AC.jump_live():                          # jump attacks run (constant + app authorization), so its
            p = mock.patch.object(AC, "jump_live", return_value=False)   # jump item would join every report;
            p.start(); self.addCleanup(p.stop)        # these tests are not about it (c3 covers it)

    def report(self, root="same"):
        return RD.evaluate(S.profile(), connected=False, now=1.0, keys_root=self.root if root == "same" else root)

    def item(self, rep):
        return next((i for i in rep["items"] if i["id"] == RD.COMBAT_SKILL), None)

    def test_absent_unless_a_skill_is_on_or_its_setting_cannot_be_read(self):
        base = self.report(None)
        self.assertIsNone(self.item(base))
        self.assertEqual(self.report(), base)                                          # no combat.json
        CC.save(self.root, CC.Config(LUCKY7, False, 8))
        self.assertEqual(self.report(), base)                                          # chosen but switched off
        CC.save(self.root, CC.NONE)
        self.assertEqual(self.report(), base)

    @INERT_PIN
    def test_ok_is_informational_never_blocking_and_never_claims_the_skill_is_pressed(self):
        self.keys({"KeyA": LUCKY7, "Digit1": BLUE})
        base = self.report()                                                           # the keys, no combat.json
        CC.save(self.root, on())
        rep = self.report()
        it = rep["items"][-1]                                                          # last: every other item in place
        self.assertEqual({k: it[k] for k in ("id", "label", "level", "status", "reason", "fix")},
                         {"id": "combat_skill", "label": "Combat skill", "level": "optional", "status": "unavailable",
                          "reason": OK_TEXT, "fix": None})
        self.assertIn("about 290 px (estimate) [base: estimate: ", it["evidence"])
        self.assertIn("Keen Eyes 8: data: game skill data]", it["evidence"])
        self.assertIn("Blue Potion on key 1", it["evidence"])
        self.assertEqual(rep["items"][:-1], base["items"])
        self.assertEqual((rep["start_ok"], rep["blocking"]), (base["start_ok"], base["blocking"]))
        self.assertNotIn(RD.COMBAT_SKILL, rep["blocking"])
        rest = dict(rep, items=rep["items"][:-1])
        self.assertEqual(OC.finish_open(rep), OC.finish_open(rest))                    # the wizard's Finish rule
        self.assertEqual(DC.readiness_line(rep), DC.readiness_line(rest))              # the Dashboard
        self.assertEqual(DC.readiness_caps(rep), DC.readiness_caps(rest))
        self.assertEqual(OC.steps_of(rep, set()), OC.steps_of(rest, set()))

    def test_problems_ask_for_action_and_still_never_block(self):
        cases = ((({"KeyA": LUCKY7, "KeyS": LUCKY7}, {}), CC.SEVERAL, "keys"), (({}, {}), CC.NOT_MAPPED, "keys"),
                 (({"F5": LUCKY7}, {}), CC.UNPRESSABLE, "keys"), (({"ControlLeft": LUCKY7}, {}), CC.ROLE_CONFLICT, "keys"),
                 (({"KeyA": HASTE}, {"skill": HASTE}), CC.NOT_ATTACK_SKILL, None),
                 (({"KeyA": LUCKY7}, {"skill": "dark_sight"}), CC.UNKNOWN, None))
        for (items, over), state, fix in cases:
            with self.subTest(state):
                self.keys(items)
                self.combat({"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8, **over})
                rep = self.report()
                it = self.item(rep)
                self.assertEqual((it["level"], it["status"], it["fix"]), ("optional", "action_required", fix))
                look = CC.status(self.root, PROF, CAT, LAY.codes)[2]
                self.assertEqual((look.state, it["reason"]), (state, look.text))
                self.assertNotIn(RD.COMBAT_SKILL, rep["blocking"])
                self.assertEqual(rep["start_ok"], self.report(None)["start_ok"])

    @INERT_PIN
    def test_an_unreadable_setting_or_keys_file(self):
        self.combat(b"{")
        with self.assertLogs("msbot.combat", "WARNING"):
            it = self.item(self.report())
        self.assertEqual((it["status"], it["fix"], it["reason"]),
                         ("action_required", None, CC.UNREADABLE_NOTE.format(why="the file is damaged")))
        CC.save(self.root, on())
        CK.keys_path(self.root).write_text('{"schema": 9}', encoding="utf-8")
        with self.assertLogs("msbot.combat", "WARNING"):
            it = self.item(self.report())
        self.assertEqual((it["status"], it["fix"], it["reason"]), ("action_required", "keys", CK.USER_TEXT + ". " + NOT_USED))

    def test_another_versions_setting_is_informational_and_changes_nothing_else(self):
        """N2: a combat.json this version leaves unchanged (another version's format, or one it cannot read) is
        nothing the user can act on here: unavailable, never blocking, start_ok and blocking as without combat.json."""
        self.keys({"KeyA": LUCKY7, "Digit1": BLUE})
        base = self.report()                                                           # the keys, no combat.json
        for fmt, pad in ((2, 0), (2, 9000)):
            with self.subTest(pad=pad):
                self.combat(json.dumps({"format": fmt, "skill": LUCKY7, "x": [1] * pad}).encode())
                with self.assertLogs("msbot.combat", "WARNING"):
                    rep = self.report()
                it = self.item(rep)
                self.assertEqual((it["level"], it["status"], it["fix"], it["reason"]),
                                 ("optional", "unavailable", None, CC.OTHER_FORMAT_NOTE.format(
                                     why=f"its format {fmt} is not known to this version")))
                self.assertEqual((rep["start_ok"], rep["blocking"]), (base["start_ok"], base["blocking"]))
                self.assertEqual(rep["items"][:-1], base["items"])
        self.path.unlink(); self.path.mkdir()                                          # a folder in its place
        with self.assertLogs("msbot.combat", "WARNING"):
            rep = self.report()
        self.assertEqual((self.item(rep)["status"], self.item(rep)["reason"]),
                         ("unavailable", CC.LOCKED_NOTE.format(why="the file cannot be read")))
        self.assertEqual((rep["start_ok"], rep["blocking"]), (base["start_ok"], base["blocking"]))
        self.path.rmdir()

    @INERT_PIN
    def test_a_failing_check_never_raises(self):
        CC.save(self.root, on())
        with mock.patch.object(CC, "status", side_effect=RuntimeError("x")), self.assertLogs("msbot.readiness", "ERROR"):
            it = self.item(self.report())
        self.assertEqual((it["status"], it["reason"]), ("not_verified", RD.COMBAT_SKILL_UNCHECKED))
        with mock.patch.object(CC, "read", side_effect=RuntimeError("x")), self.assertLogs("msbot.readiness", "ERROR"):
            rep = self.report()
        self.assertIsNone(self.item(rep)); self.assertEqual(rep, self.report(None))


# ------------------------------------------------------------------------------------------ the Farming page's data
class TestPage(_Root):
    def test_the_payload(self):
        self.keys({"KeyA": LUCKY7, "Digit1": BLUE})
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual((p["skill"], p["enabled"], p["passive_level"], p["note"], p["profile_note"], p["range"]),
                         (None, False, None, None, None, None))
        self.assertEqual(p["status"]["state"], CC.OFF)
        self.assertEqual([(c["id"], c["label"], c["passive"]) for c in p["choices"]],
                         [(LUCKY7, "Lucky Seven - key A", {"id": KEEN, "name": "Keen Eyes", "max": 8})])
        self.assertEqual(p["choices"][0]["ranges"], CC.range_table(PROF, LUCKY7))
        self.assertEqual(p["basic"], {"value": 70, "source": "built-in", "label": "built-in: the bot's built-in basic attack"})
        self.assertEqual(p["mp_potion"]["state"], CC.OK)
        json.dumps(p)
        CC.save(self.root, CC.Config(LUCKY7, False, 8))                                # chosen, switched off
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual((p["skill"], p["enabled"], p["status"]["state"], p["range"]["text"]),
                         (LUCKY7, False, CC.OK, "about 290 px (estimate)"))

    @mock.patch("msbot.smart_patrol.app_config.APP_C2_CAPABILITIES", ())   # no app authorization names the skill
    def test_the_skill_use_text_with_and_without_a_saved_skill(self):
        """0.1.6 Farming UI (re-check R2-M1): the page gets what an app run does with the combat skill now
        ("skill_use_text", skill_use_text) also with no saved skill, whose status is "off" with no text - so a skill
        picked but not yet saved is never shown as usable while an app run may not press it. Read only."""
        from msbot.smart_patrol import app_config as AC
        self.keys({"KeyA": LUCKY7})
        p = CC.page(self.root, PROF, CAT, LAY.codes)                                   # nothing saved (not authorized)
        self.assertEqual((p["skill"], p["status"]["state"], p["status"]["text"], p["skill_use_text"]),
                         (None, CC.OFF, "", CC.NOT_USED_YET))
        CC.save(self.root, on())
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertTrue(p["status"]["text"].endswith(p["skill_use_text"]), p["status"])  # the saved skill's line agrees
        with mock.patch.object(AC, "skill_live", return_value=True):
            self.assertEqual(CC.page(self.root, PROF, CAT, LAY.codes)["skill_use_text"], CC.USED_TEXT)
            self.path.unlink()                                                          # nothing saved again
            p = CC.page(self.root, PROF, CAT, LAY.codes)
            self.assertEqual((p["status"]["state"], p["skill_use_text"]), (CC.OFF, CC.USED_TEXT))
        json.dumps(p)

    def test_choices_only_mapped_skills_plus_the_saved_one(self):
        self.keys({"KeyA": HASTE})
        self.assertEqual(CC.page(self.root, PROF, CAT, LAY.codes)["choices"], [])
        CC.save(self.root, on())
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual([c["label"] for c in p["choices"]], ["Lucky Seven - not on a key"])
        self.assertEqual(p["status"]["state"], CC.NOT_MAPPED)
        self.keys({"KeyA": LUCKY7, "KeyS": LUCKY7})
        self.assertEqual([c["label"] for c in CC.page(self.root, PROF, CAT, LAY.codes)["choices"]],
                         ["Lucky Seven - keys A, S"])

    def test_a_saved_alias_shows_as_its_skill_and_a_save_keeps_it(self):
        """m2: combat.json holding an alias ("lucky_seven") reaches the page as the canonical id the choices carry, so
        the select shows it; saving the page's values stores the same skill (canonical), never "no skill"."""
        self.keys({"KeyA": "lucky_seven"})
        self.combat({"format": 1, "skill": "lucky_seven", "enabled": True, "passive_level": 8})
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual(p["skill"], LUCKY7)
        self.assertIn(p["skill"], [c["id"] for c in p["choices"]])
        self.assertEqual([c["label"] for c in p["choices"]], ["Lucky Seven - key A"])
        self.assertEqual((p["status"]["state"], p["status"]["item"]), (CC.OK, LUCKY7))
        again = CC.check_args({"skill": p["skill"], "enabled": p["enabled"], "passive_level": p["passive_level"]}, PROF, CAT)
        self.assertEqual(again, on())
        self.assertEqual(CC.save(self.root, again)["skill"], LUCKY7)
        self.combat({"format": 1, "skill": "dark_sight", "enabled": True, "passive_level": None})
        self.assertEqual(CC.page(self.root, PROF, CAT, LAY.codes)["skill"], "dark_sight")    # retired: kept as stored

    def test_the_page_payload_names_no_internal_source(self):
        """m7: the page's data carries the generic labels only."""
        self.keys({"KeyA": LUCKY7, "Digit1": BLUE})
        CC.save(self.root, on())
        text = json.dumps(CC.page(self.root, PROF, CAT, LAY.codes))
        for bad in (".md", ".img", "Skill.wz", "poc_out", "COMBAT_", "owner", "FarmConfig", "ExecConfig", "msbot", "E1"):
            self.assertNotIn(bad, text, bad)
        self.assertIn("estimate: derived from a measured lower bound and game data", text)


# ------------------------------------------------------------------------------------------ 0.1.6 settings: MP switch
class TestMpSwitch(_Root):
    """combat.json's optional "mp_potions" boolean (off by default, unlike 0.1.6 settings' "jump_attack"): missing =
    off and written only when on (a file without it stays byte-identical), kept by a save that does not carry it,
    strictly a bool."""
    DOC = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8}

    def saved_bytes(self):
        return self.path.read_bytes()

    def test_missing_is_off_and_a_file_without_it_stays_byte_identical(self):
        CC.save(self.root, on())
        before = self.saved_bytes()
        self.assertEqual(json.loads(before), self.DOC)
        cfg, note = CC.read(self.root)
        self.assertIsNone(note); self.assertIsNone(cfg.mp_potions)
        for args in (dict(self.DOC), dict(self.DOC, mp_potions=False)):            # without it, or switched off
            args.pop("format")
            with self.subTest(args=args):
                self.assertEqual(CC.save(self.root, CC.check_args(args, PROF, CAT))["outcome"], "verified")
                self.assertEqual(self.saved_bytes(), before)
        self.assertEqual(set(on().to_json()), set(CC.FIELDS))
        self.assertEqual(CC.Config(LUCKY7, True, 8, None, False).to_json(), self.DOC)

    def test_switched_on_is_written_kept_by_a_save_without_it_and_switched_off(self):
        args = {"skill": LUCKY7, "enabled": True, "passive_level": 8}
        r = CC.save(self.root, CC.check_args(dict(args, mp_potions=True), PROF, CAT))
        self.assertEqual(r, {"outcome": "verified", **self.DOC, "mp_potions": True})
        self.assertEqual(json.loads(self.saved_bytes()), dict(self.DOC, mp_potions=True))
        self.assertIs(CC.read(self.root)[0].mp_potions, True)
        CC.save(self.root, CC.check_args(dict(args, enabled=False), PROF, CAT))         # a skill save: kept
        self.assertEqual(json.loads(self.saved_bytes()), dict(self.DOC, enabled=False, mp_potions=True))
        CC.save(self.root, CC.check_args(dict(args, jump_attack=["in_place"]), PROF, CAT))   # a jump save: kept
        self.assertEqual(json.loads(self.saved_bytes()), dict(self.DOC, jump_attack=["in_place"], mp_potions=True))
        r = CC.save(self.root, CC.check_args(dict(args, mp_potions=False), PROF, CAT))
        self.assertEqual(r, {"outcome": "verified", **self.DOC, "jump_attack": ["in_place"]})
        self.assertIsNone(CC.read(self.root)[0].mp_potions)
        r = CC.save(self.root, CC.check_args({"skill": None, "enabled": False, "passive_level": None,
                                              "mp_potions": True}, PROF, CAT))    # independent of the skill
        self.assertEqual(r["outcome"], "verified"); self.assertIs(CC.read(self.root)[0].mp_potions, True)

    def test_a_damaged_value_is_a_damaged_file_and_a_bad_request_is_refused(self):
        for bad in (1, 0, "true", None, [], {"on": True}):
            with self.subTest(bad=bad):
                self.combat(dict(self.DOC, mp_potions=bad))
                with self.assertLogs("msbot.combat", "WARNING"):
                    cfg, note = CC.read(self.root)
                self.assertEqual(cfg, CC.NONE)
                self.assertEqual(note, CC.UNREADABLE_NOTE.format(why="the MP potion setting is damaged"))
        base = {"skill": LUCKY7, "enabled": True, "passive_level": 8}
        for bad in (1, 0, "true", None, []):
            with self.subTest(arg=bad), self.assertRaises(CK.Refusal) as e:
                CC.check_args(dict(base, mp_potions=bad), PROF, CAT)
            self.assertEqual((e.exception.code, e.exception.reason), ("args", "MP potions must be true or false"))
        with self.assertRaises(CK.Refusal):
            CC.check_args(dict(base, mp=True), PROF, CAT)                               # any other field: refused

    @INERT_PIN
    def test_the_page_and_its_texts(self):
        """The page carries the MP switch, the one jump attack switch (on by default) and the live texts; with no MP
        capability live (the release state) every text is the C2 one, whatever the switch."""
        from msbot.smart_patrol import app_config as AC
        self.keys({"KeyA": LUCKY7, "End": BLUE})
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual((p["mp_potions"], p["jump_attacks"], p["jump_text"], p["jump_use_text"], p["mp_use_text"]),
                         (False, True, CC.JUMP_NOT_USED, CC.JUMP_NOT_USED, CC.MP_NOT_USED))   # jump: on by default
        self.combat(dict(self.DOC, mp_potions=True, jump_attack=["retreat", "in_place"]))
        p = CC.page(self.root, PROF, CAT, LAY.codes)
        self.assertEqual((p["mp_potions"], p["jump_attacks"], p["mp_use_text"]), (True, True, CC.MP_NOT_USED))
        self.assertNotIn("jump_kinds", p); self.assertNotIn(CC.JUMP_FIELD, p)       # no kind on the page
        self.assertTrue(p["mp_potion"]["text"].endswith(CC.MP_NOT_USED), p["mp_potion"])
        json.dumps(p)
        with mock.patch.object(AC, "mp_live", return_value=True), mock.patch.object(AC, "jump_live", return_value=True):
            p = CC.page(self.root, PROF, CAT, LAY.codes)
            self.assertEqual((p["mp_use_text"], p["jump_use_text"]), (CC.MP_USED, CC.JUMP_USED))
            self.assertTrue(p["mp_potion"]["text"].endswith(CC.MP_USED), p["mp_potion"])
            self.assertEqual(p["jump_text"], CC.JUMP_USED)                              # on (the saved list)
            self.combat(dict(self.DOC))                                                 # MP off; jump: no field = on
            p = CC.page(self.root, PROF, CAT, LAY.codes)
            self.assertEqual((p["mp_potions"], p["mp_use_text"], p["jump_attacks"], p["jump_text"]),
                             (False, CC.MP_SWITCHED_OFF, True, CC.JUMP_USED))
            self.combat(dict(self.DOC, jump_attack=[]))                                 # jump switched off
            p = CC.page(self.root, PROF, CAT, LAY.codes)
            self.assertEqual((p["jump_attacks"], p["jump_text"]), (False, CC.JUMP_OFF))
            self.assertTrue(p["mp_potion"]["text"].endswith(CC.MP_SWITCHED_OFF), p["mp_potion"])
            self.assertNotIn(CC.MP_USED, json.dumps(p)); self.assertNotIn(CC.JUMP_USED, p["jump_text"])
            self.assertNotIn(CC.MP_USED, RD.combat_skill(self.root)["evidence"])    # readiness: the same switch


# ------------------------------------------------------------------------------ 0.1.6 key scope P2: the MP potion level
class TestMpLevel(_Root):
    """combat.json's optional "mp_potion_pct" (the character's MP potion level, 1 to 95), exactly the "mp_potions"
    pattern: missing = none saved (a run uses the map's level), written only when saved (a file without it stays
    byte-identical), kept by a save that does not carry it, strictly a whole number in range."""
    DOC = {"format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8}
    ARGS = {"skill": LUCKY7, "enabled": True, "passive_level": 8}

    def test_a_file_without_it_is_byte_identical_after_load_and_save(self):
        """P2 test (1): a combat.json without the field reads as none saved and is byte-identical after a save that
        does not carry it - also one written by the earlier code (the jump list and the MP switch in it, in the order
        the earlier code writes them)."""
        for doc in (self.DOC, dict(self.DOC, jump_attack=["in_place"], mp_potions=True)):
            with self.subTest(doc=doc):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_bytes((json.dumps(doc, indent=1) + "\n").encode("utf-8"))
                before = self.path.read_bytes()
                cfg, note = CC.read(self.root)
                self.assertIsNone(note); self.assertIsNone(cfg.mp_potion_pct)
                r = CC.save(self.root, CC.check_args(dict(self.ARGS), PROF, CAT))
                self.assertEqual(r["outcome"], "verified"); self.assertNotIn(CC.MP_PCT_FIELD, r)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(CC.save(self.root, cfg)["outcome"], "verified")       # the loaded Config saved back
                self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn(CC.MP_PCT_FIELD, on().to_json())
        self.assertIsNone(CC.page(self.root, PROF, CAT, LAY.codes)["mp_potion_pct"])

    def test_saved_written_kept_by_a_save_without_it_and_changed(self):
        r = CC.save(self.root, CC.check_args(dict(self.ARGS, mp_potion_pct=30), PROF, CAT))
        self.assertEqual(r, {"outcome": "verified", **self.DOC, "mp_potion_pct": 30})
        self.assertEqual(json.loads(self.path.read_bytes()), dict(self.DOC, mp_potion_pct=30))
        self.assertEqual(CC.read(self.root)[0].mp_potion_pct, 30)
        CC.save(self.root, CC.check_args(dict(self.ARGS, enabled=False, mp_potions=True), PROF, CAT))   # kept
        self.assertEqual(json.loads(self.path.read_bytes()), dict(self.DOC, enabled=False, mp_potions=True,
                                                                  mp_potion_pct=30))
        r = CC.save(self.root, CC.check_args(dict(self.ARGS, mp_potion_pct=12), PROF, CAT))
        self.assertEqual((r["outcome"], r["mp_potion_pct"], r["mp_potions"]), ("verified", 12, True))
        self.assertEqual(CC.page(self.root, PROF, CAT, LAY.codes)["mp_potion_pct"], 12)
        for edge in (1, 95):
            with self.subTest(edge=edge):
                self.assertEqual(CC.check_args(dict(self.ARGS, mp_potion_pct=edge), PROF, CAT).mp_potion_pct, edge)

    def test_out_of_range_values_are_refused(self):
        """P2 test (4): out of range, not a number or not a whole number (round 4 N-i: whole numbers only, like
        Keyboard Mapping's HP level) - a damaged file (off, with its note; the run then uses neither it nor the switch:
        test_smart_patrol_c2) and a refused request; another unknown field still refused."""
        for bad in (0, 0.5, 12.5, 30.0, 1.0, 95.0, 95.5, 96, -1, 1e309, float("nan"), "30", True, None, [],
                    {"pct": 30}):
            with self.subTest(file=bad):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(dict(self.DOC, mp_potion_pct=bad)), encoding="utf-8")
                with self.assertLogs("msbot.combat", "WARNING"):
                    cfg, note = CC.read(self.root)
                self.assertEqual(cfg, CC.NONE)
                self.assertEqual(note, CC.UNREADABLE_NOTE.format(why="the MP potion level is damaged"))
            with self.subTest(arg=bad), self.assertRaises(CK.Refusal) as e:
                CC.check_args(dict(self.ARGS, mp_potion_pct=bad), PROF, CAT)
            self.assertEqual((e.exception.code, e.exception.reason),
                             ("args", "the MP potion level must be a whole number from 1 to 95 %"))
        self.assertEqual(json.loads(json.dumps(CC.check_args(dict(self.ARGS, mp_potion_pct=20), PROF, CAT)
                                               .to_json()))["mp_potion_pct"], 20)
        with self.assertRaises(CK.Refusal):
            CC.check_args(dict(self.ARGS, mp_pct=30), PROF, CAT)


# ------------------------------------------------------------------------------------------ A3: nothing adds a key
class TestNoKeyAdded(_Root):
    RUNTIME = ("msbot/smart_patrol", "msbot/farm", "tools/lab_batch.py", "tools/smart_patrol_session.py",
               "msbot/ui/farm_panel.py")

    def test_no_runtime_or_input_module_reads_the_new_files(self):
        """C1: no runtime module read them. 0.1.6 C2 (M6.2 / M6.3): exactly ONE does - msbot/smart_patrol/skill.py,
        whose resolve_skill / resolve_mp_potion are called only while its own live constant is True (both False:
        tests/test_smart_patrol_c2.TestInertLive; the second test below still holds). 0.1.6 C3: and ONE more -
        msbot/smart_patrol/jump_attack.py (configured: the saved jump attack kinds), called only while
        JUMP_ATTACK_LIVE_APPROVED is True (False: tests/test_smart_patrol_c3.TestAppPath, nothing read). 0.1.6
        settings: skill.py's mp_switched_on (the saved MP potion switch) is called only inside the MP branch that
        needs MP potions live (tests/test_smart_patrol_c2.TestMpSwitch.test_not_live_the_switch_is_never_read).
        0.1.6 settings review MAJOR-1: msbot/ui/farm_panel.py imported combat_config for the jump attack kind names of
        the Start confirmation; since the one jump attack switch (no kind names) it imports nothing from it."""
        hits = []
        for rel in self.RUNTIME:
            p = ROOT / rel
            self.assertTrue(p.exists(), rel)
            for f in ([p] if p.is_file() else sorted(p.rglob("*.py"))):
                if re.search(r"combat_config|combat_profile|combat\.json|assets/combat", f.read_text(encoding="utf-8")):
                    hits.append(f.relative_to(ROOT).as_posix())
        self.assertEqual(hits, ["msbot/smart_patrol/jump_attack.py", "msbot/smart_patrol/skill.py"])
        panel = (ROOT / "msbot/ui/farm_panel.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\bCC\.\w+", panel), [])

    @INERT_PIN
    def test_the_runs_configuration_and_key_list_are_the_same_with_and_without_combat_json(self):
        from msbot.config import ConfigStore
        from msbot.smart_patrol import app_config as AC
        from msbot.smart_patrol import session_keys as SK
        from msbot.smart_patrol.executor import ExecConfig
        store = ConfigStore(self.root)
        self.keys({"KeyA": LUCKY7, "Digit1": BLUE})
        guard = ("alt", "ctrl", "delete", "down", "left", "right", "up")

        def run():
            r = AC.resolve(store, "100040000", AC.RunRequest(), "ctrl", guard)
            return r, SK.session_keys(ExecConfig(), r.farm_cfg, combat=r.combat, potions=r.hp_potions)
        without = run()
        CC.save(self.root, on())
        with_skill = run()
        self.assertEqual(with_skill, without)
        self.assertIsNone(without[0].refusal)
        self.assertNotIn("a", without[0].session_keys); self.assertNotIn("1", without[1])
        self.assertEqual(replace(FarmConfig(), key_attack="ctrl").key_attack, without[0].farm_cfg.key_attack)


if __name__ == "__main__":
    unittest.main()
