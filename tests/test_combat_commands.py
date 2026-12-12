"""0.1.6 Combat & Job Support, package C1 (M6.1): the combat.save command (msbot/ui/combat_commands.py) and the
Farming page's "Combat skill" data (msbot/ui/page_data.py PageData.combat_skill).
combat.save runs through the REAL CommandBridge and the shell's ExtensionContext with a fake controller (no window, no
capture, no game, no input, no guard): refused before any write while farming runs, without a character profile or for
arguments the setting cannot hold; "verified" only from the file read back. The page's data is read once per change of
combat.json or the keys file. Offline; nothing presses a key."""
import json
import shutil
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from msbot import character_keys as CK
from msbot import combat_config as CC
from msbot import combat_profile as P
from msbot.ui import command_bridge as CB
from msbot.ui import combat_commands as CMD
from msbot.ui.page_data import PageData
from msbot.ui.shell import host as H
from tests.test_combat_config import BLUE, HASTE, LUCKY7, _Root, on


# ------------------------------------------------------------------------------------------ combat.save
class FakeLoop:
    def __init__(self, running):
        self.running = running

    def snapshot(self):
        return NS(running=self.running)


class TestCommand(_Root):
    def setUp(self):
        super().setUp()
        self.c = NS(store=NS(root=self.root), farm=NS(loop=None), settings_model=NS(), map_id=None)
        self.replies, self.t = [], [0.0]
        shell = NS(map=NS(classic=self.c), push=lambda ch, p: None, later=lambda ms, fn: fn())
        self.ctx = H.ExtensionContext(shell)
        self.b = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])
        self.b.extend("combat", CMD.handlers(self.ctx), any_phase=CMD.ANY_PHASE)
        self.b.attach(NS(app=NS(), classic=self.c), None)

    def cmd(self, a, rid=5, name="combat.save"):
        self.t[0] += 0.2
        self.b.handle(json.dumps({"id": rid, "cmd": name, "args": a}))
        r = self.replies[-1]
        self.assertEqual(r["id"], rid)
        return r["ok"], json.loads(r["detail"]) if r["detail"].startswith("{") else r["detail"]

    def test_registration_and_the_phase_rule(self):
        self.assertEqual(set(CMD.handlers(self.ctx)), {"combat.save"})
        self.assertIs(CMD.ANY_PHASE, False)
        self.assertIn(("msbot.ui.combat_commands", False), H.EXTENSIONS)
        self.b.detach()
        ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertFalse(ok); self.assertIn("open a map first", d)
        self.assertFalse(self.path.exists())

    def test_verified_from_the_file_read_back(self):
        ok, d = self.cmd({"skill": "lucky_seven", "enabled": True, "passive_level": 8})
        self.assertTrue(ok)
        self.assertEqual(d, {"outcome": "verified", "format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual(CC.read(self.root), (on(), None))
        ok, d = self.cmd({"skill": LUCKY7, "enabled": False, "passive_level": 3})
        self.assertEqual((ok, d["enabled"], d["passive_level"]), (True, False, 3))

    def test_the_farming_pages_one_save_with_jump_attacks_and_the_mp_switch(self):
        """0.1.6 settings: the Combat section's ONE save carries all five fields; refused while a run is active."""
        full = {"skill": LUCKY7, "enabled": True, "passive_level": 8, "jump_attack": ["retreat", "in_place"],
                "mp_potions": True}
        ok, d = self.cmd(full)
        self.assertTrue(ok, d)
        self.assertEqual(d, {"outcome": "verified", "format": 1, "skill": LUCKY7, "enabled": True, "passive_level": 8,
                             "jump_attack": ["in_place", "retreat"], "mp_potions": True})
        ok, d = self.cmd(dict(full, jump_attack=[], mp_potions=False))       # jump attacks off: [] (missing = on)
        self.assertEqual((ok, d), (True, {"outcome": "verified", "format": 1, "skill": LUCKY7, "enabled": True,
                                          "passive_level": 8, "jump_attack": []}))
        for bad in (dict(full, mp_potions="yes"), dict(full, mp_potions=None)):
            ok, d = self.cmd(bad)
            self.assertEqual((ok, d["code"]), (False, "args"), bad)
        self.c.farm.loop = FakeLoop(True)
        ok, d = self.cmd(full)
        self.assertEqual((ok, d["code"]), (False, "running"))
        self.assertIsNone(CC.read(self.root)[0].mp_potions)                    # nothing written

    def test_refusals_write_nothing(self):
        cases = [({"skill": LUCKY7}, "args"), ({"skill": HASTE, "enabled": True, "passive_level": None}, "not_attack_skill"),
                 ({"skill": None, "enabled": True, "passive_level": None}, "no_skill"),
                 ({"skill": "skill_9999999", "enabled": True, "passive_level": None}, "unknown"),
                 ({"skill": LUCKY7, "enabled": True, "passive_level": 12}, "args")]
        for a, code in cases:
            ok, d = self.cmd(a)
            self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", code), a)
        self.c.farm.loop = FakeLoop(True)
        ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual((ok, d["code"], d["reason"]), (False, "running", "stop farming first"))
        self.c.farm.loop = FakeLoop(False)
        shutil.rmtree(self.root / "character")
        ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual((ok, d["code"]), (False, "no_profile"))
        self.assertFalse(self.path.exists())

    def test_another_versions_file_is_never_overwritten(self):
        data = b'{"format": 2, "skill": "skill_4001344"}'
        self.combat(data)
        with self.assertLogs("msbot.combat", "WARNING"):
            ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", "other_format"))
        self.assertIn("does not overwrite it", d["reason"])
        self.assertEqual(self.path.read_bytes(), data)

    def test_a_failed_write_is_reported(self):
        with mock.patch.object(CC, "_atomic_write", side_effect=OSError("x")), self.assertLogs("msbot.combat", "WARNING"):
            ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual((ok, d["outcome"]), (False, "not_saved"))
        with mock.patch.object(P, "profile", side_effect=RuntimeError("x")), self.assertLogs("msbot.ui.combat", "ERROR"):
            ok, d = self.cmd({"skill": LUCKY7, "enabled": True, "passive_level": 8})
        self.assertEqual((ok, d["code"]), (False, "internal"))


class TestPageData(_Root):
    def test_page_data_reads_once_per_change_of_either_file(self):
        pd = PageData(NS(classic=NS(store=NS(root=self.root))), None)
        self.keys({"KeyA": LUCKY7})
        first = pd.combat_skill()
        self.assertEqual(first["choices"][0]["label"], "Lucky Seven - key A")
        with mock.patch.object(CC, "page", side_effect=AssertionError("read again")):
            self.assertIs(pd.combat_skill(), first)                                    # cached by the stamps
        CC.save(self.root, on())
        self.assertEqual(pd.combat_skill()["skill"], LUCKY7)
        before = CK.stamp(self.root)
        self.keys({"KeyA": LUCKY7})                                                     # the same bytes again
        self.assertNotEqual(CK.stamp(self.root), before)
        self.assertEqual(pd.combat_skill()["skill"], LUCKY7)
        with mock.patch.object(CC, "page", side_effect=RuntimeError("x")):
            # m9: a rewrite of a distinct size, and (_Root.keys) a later modification time: a new stamp in any case
            self.keys({"KeyS": LUCKY7, "Digit1": BLUE})
            with self.assertLogs("msbot.ui.page_data", "WARNING"):
                self.assertIsNone(pd.combat_skill())
            self.assertIsNone(pd.combat_skill())                                       # logged once per change
        shutil.rmtree(self.root / "character")
        self.assertIsNone(PageData(NS(classic=NS(store=NS(root=self.root))), None).combat_skill())


class TestBasicRange(unittest.TestCase):
    """INV-79: the Settings page's "Range: automatic" shows the basic attack's built-in range from the combat profile
    (page_data.settings bot "basic_range_px"); None when it cannot be read."""
    def test_the_profiles_basic_attack(self):
        from msbot.farm.config import FarmConfig
        from msbot.ui import page_data as PD
        self.assertEqual(PD.basic_range_px(), 70)
        self.assertEqual(PD.basic_range_px(), FarmConfig().attack_range_px)
        with mock.patch.object(P, "profile", side_effect=RuntimeError("x")), self.assertLogs("msbot.ui.page_data", "WARNING"):
            self.assertIsNone(PD.basic_range_px())


if __name__ == "__main__":
    unittest.main()
