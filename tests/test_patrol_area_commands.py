"""Restricted Patrol Area step 3: the editor's bridge commands (msbot/ui/patrol_area_commands.py).
Through the REAL CommandBridge and the shell's ExtensionContext with a fake controller and a synthetic catalog map in a
temporary folder (no window, no capture, no game, no input): each command's reply, refusal of bad input, the foundation's
outcomes passed through honestly (verified only from the file read back), the read states mapped, and no internal detail
(coordinates, codes, pins, paths, exception names) in any customer text. Offline; nothing presses a key."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from msbot import patrol_area as PA
from msbot.ui import command_bridge as CB
from msbot.ui import patrol_area_commands as CMD
from msbot.ui.shell import host as H
from tests.test_patrol_area import GEO_J

MID = "100000001"
OTHER = "100000002"
NAMES = {f"patrol_area.{n}" for n in ("get", "check", "pick", "save", "clear")}


class FakeLoop:
    def __init__(self, running):
        self.running = running

    def snapshot(self):
        return NS(running=self.running)


class FakeCatalog:
    """The parts of msbot.geometry_catalog.Catalog that patrol_area.geometry_for and this module read."""

    def __init__(self, root, maps):
        self.root, self.maps = root, maps

    def has(self, mid):
        return mid in self.maps


def customer_texts(reply):
    """Every text of a reply the page may show (note, reason, findings' texts)."""
    out = [reply.get("note"), reply.get("reason")]
    for v in (reply.get("validation"),):
        if v:
            out += [f["text"] for f in v["findings"]]
    return [t for t in out if t]


INTERNAL = re.compile(r"g1:|[0-9a-f]{16}|\.json|[/\\]|map_settings|patrol_area|schema \d|Error\b|\[|\d+\.\d+|"
                      r"\b(no_geometry|wrong_map|outside_map|too_small|no_platform|platforms_inside|platform_sliver|"
                      r"pin_changed|other_schema|not_saved|unverified|bad_area)\b")


class TestPatrolAreaCommands(unittest.TestCase):
    def setUp(self):
        PA.log.disabled = CMD.log.disabled = CB.log.disabled = True        # every refusal is logged: expected here
        self.tmp = Path(tempfile.mkdtemp())
        self.data = self.tmp / "data"
        (self.tmp / "cat").mkdir()
        (self.tmp / "cat" / "g.json").write_text(json.dumps(GEO_J), encoding="utf-8")
        self.cat = FakeCatalog(self.tmp / "cat", {MID: {"json": "g.json"}, OTHER: {"json": "missing.json"}})
        self.held = {"id": MID, "label": "Synthetic map"}
        self.c = NS(store=NS(root=self.data), farm=NS(loop=None), geometry=NS(catalog=self.cat),
                    settings_map=lambda: self.held)
        self.replies, self.t = [], [0.0]
        shell = NS(map=NS(classic=self.c), push=lambda ch, p: None, later=lambda ms, fn: fn())
        self.ctx = H.ExtensionContext(shell)
        self.b = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])
        self.b.extend("patrol_area", CMD.handlers(self.ctx), any_phase=CMD.ANY_PHASE)
        self.b.attach(NS(app=NS(), classic=self.c), None)
        self.path = PA.area_path(self.data, MID)

    def tearDown(self):
        PA.log.disabled = CMD.log.disabled = CB.log.disabled = False
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cmd(self, name, a, rid=7):
        self.t[0] += 0.2                                          # never the bridge's rate limit
        self.b.handle(json.dumps({"id": rid, "cmd": f"patrol_area.{name}", "args": a}))
        r = self.replies[-1]
        self.assertEqual(r["id"], rid)
        d = json.loads(r["detail"]) if r["detail"].startswith("{") else r["detail"]
        if isinstance(d, dict):
            for t in customer_texts(d):
                self.assertNotRegex(t, INTERNAL, f"{name}: internal detail in a customer text")
        return r["ok"], d

    # ------------------------------------------------------------------ registration
    def test_registration_and_the_phase_rule(self):
        self.assertEqual(set(CMD.handlers(self.ctx)), NAMES)
        self.assertIs(CMD.ANY_PHASE, False)
        self.assertIn(("msbot.ui.patrol_area_commands", False), H.EXTENSIONS)
        self.b.detach()
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertFalse(ok); self.assertIn("open a map first", d)

    # ------------------------------------------------------------------ get: the read states
    def test_get_no_area(self):
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertTrue(ok)
        self.assertEqual((d["state"], d["note"], d["rect"], d["validation"], d["review"], d["running"], d["used"]),
                         ("none", None, None, None, False, False, True))    # used: the committed constant (True
                                                                            # since the 0.1.7 release, owner 2026-12-14)
        g = d["geometry"]
        self.assertEqual(g["extent"], [0.0, 0.0, 100.0, 60.0])
        self.assertEqual(g["min"], [PA.MIN_W, PA.MIN_H])
        self.assertEqual(g["floor_platform"], [0, 1, 2, 3])          # one id per floor, in the file's order

    def test_get_saved_area_and_pin_changed(self):
        area, _ = PA.make_area(MID, (15, 25, 60, 55), PA.prepare(MID, GEO_J))
        self.assertEqual(PA.save(self.data, area)["outcome"], "verified")
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertTrue(ok)
        self.assertEqual((d["state"], d["rect"], d["review"]), ("ok", [15.0, 25.0, 60.0, 55.0], False))
        self.assertEqual(d["validation"]["status"], "ok")
        self.assertEqual(d["validation"]["platforms"], [{"id": 0, "state": "partial"}, {"id": 1, "state": "full"}])
        doc = json.loads(self.path.read_text(encoding="utf-8")); doc["geometry_pin"] = "g1:" + "0" * 64
        self.path.write_text(json.dumps(doc), encoding="utf-8")          # the map data changed since the save
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertTrue(ok)
        self.assertEqual((d["state"], d["review"], d["validation"]["status"]), ("ok", True, "warning"))
        self.assertIn("pin_changed", [f["code"] for f in d["validation"]["findings"]])

    def test_get_cleared_unreadable_and_newer_schema(self):
        """The texts while the area is NOT used (APP_PATROL_AREA_APPROVED injected False; committed True since 0.1.7)."""
        from msbot.smart_patrol import app_config as AC
        p = mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", False)
        p.start()
        self.addCleanup(p.stop)
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"schema": 1, "map_id": MID, "rect": None}), encoding="utf-8")
        self.assertEqual(self.cmd("get", {"map_id": MID})[1]["state"], "cleared")
        self.path.write_text("{ not json", encoding="utf-8")
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertEqual((ok, d["state"], d["note"], d["rect"]), (True, "unreadable", CMD.UNREADABLE, None))
        self.path.write_text(json.dumps({"schema": 2, "map_id": MID, "rects": [[1, 2, 3, 4]]}), encoding="utf-8")
        ok, d = self.cmd("get", {"map_id": MID})
        self.assertEqual((ok, d["state"], d["note"], d["rect"]), (True, "other_schema", PA.OTHER_SCHEMA_NOTE, None))
        self.assertIsNotNone(d["geometry"])                                  # shown, read only (the page's rule)

    def test_get_once_smart_patrol_uses_the_area(self):
        """owner OD-3 / OD-9: with app_config.APP_PATROL_AREA_APPROVED the page is told ("used") and an unreadable file
        says the Start is refused, never "the whole map is used"."""
        from msbot.smart_patrol import app_config as AC
        with mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", True):
            self.assertIs(self.cmd("get", {"map_id": MID})[1]["used"], True)
            self.path.parent.mkdir(parents=True)
            self.path.write_text("{ not json", encoding="utf-8")
            ok, d = self.cmd("get", {"map_id": MID})
        self.assertEqual((ok, d["state"], d["note"], d["used"]), (True, "unreadable", CMD.UNREADABLE_USED, True))
        self.assertNotIn("whole map", CMD.UNREADABLE_USED)
        self.path.write_text(json.dumps({"schema": 2, "map_id": MID, "rects": [[1, 2, 3, 4]]}), encoding="utf-8")
        with mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", True):
            ok, d = self.cmd("get", {"map_id": MID})
        self.assertEqual((ok, d["state"], d["note"]), (True, "other_schema", CMD.OTHER_SCHEMA_USED))   # (review M4)
        self.assertNotIn("ignores", CMD.OTHER_SCHEMA_USED)
        with mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", False):
            self.assertIs(self.cmd("get", {"map_id": MID})[1]["used"], False)

    def test_get_no_geometry(self):
        self.held = {"id": OTHER, "label": "No geometry"}
        ok, d = self.cmd("get", {"map_id": OTHER})
        self.assertTrue(ok)
        self.assertEqual((d["state"], d["geometry"]), ("no_geometry", None))
        self.assertIn("no map geometry", d["note"])
        for name, a in (("check", {"map_id": OTHER, "rect": [1, 1, 20, 20]}), ("pick", {"map_id": OTHER, "platform": 0}),
                        ("save", {"map_id": OTHER, "rect": [1, 1, 20, 20]})):
            ok, d = self.cmd(name, a)
            self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", "no_geometry"), name)
        self.assertFalse(PA.area_path(self.data, OTHER).exists())

    # ------------------------------------------------------------------ the map and the arguments
    def test_only_the_open_windows_map(self):
        ok, d = self.cmd("get", {"map_id": OTHER})
        self.assertEqual((ok, d["code"], d["reason"]), (False, "other_map", CMD.OTHER_MAP))
        self.held = None
        ok, d = self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})
        self.assertEqual((ok, d["code"], d["reason"]), (False, "no_map", CMD.NO_MAP))
        self.assertFalse(self.path.exists())

    def test_bad_input_is_refused_and_nothing_is_written(self):
        bad = [("get", {}), ("get", {"map_id": MID, "x": 1}), ("get", {"map_id": 100000001}), ("get", {"map_id": "1234"}),
               ("get", {"map_id": "../../x/y"}),
               ("check", {"map_id": MID}), ("check", {"map_id": MID, "rect": [1, 2, 3]}),
               ("check", {"map_id": MID, "rect": "1,2,3,4"}), ("check", {"map_id": MID, "rect": [1, 2, 3, True]}),
               ("check", {"map_id": MID, "rect": [1, 2, 3, 1e9]}), ("check", {"map_id": MID, "rect": [1, 2, None, 4]}),
               ("pick", {"map_id": MID, "platform": "0"}), ("pick", {"map_id": MID, "platform": True}),
               ("pick", {"map_id": MID, "platform": -1}), ("pick", {"map_id": MID, "platform": 1.0}),
               ("save", {"map_id": MID, "rect": [1, 2, 3, float("nan")]}), ("save", {"map_id": MID}),
               ("clear", {"map_id": MID, "rect": [1, 2, 3, 4]})]
        for name, a in bad:
            self.t[0] += 0.2
            self.b.handle(json.dumps({"id": 3, "cmd": f"patrol_area.{name}", "args": a}).replace("NaN", "1e999"))
            r = self.replies[-1]
            self.assertFalse(r["ok"], (name, a))
            d = json.loads(r["detail"])
            self.assertEqual((d["outcome"], d["code"], d["reason"]), ("refused", "args", CMD.BAD_ARGS), (name, a))
        self.assertFalse(self.path.parent.exists())

    # ------------------------------------------------------------------ check / pick
    def test_check(self):
        ok, d = self.cmd("check", {"map_id": MID, "rect": [15, 25, 60, 55]})
        self.assertTrue(ok)
        v = d["validation"]
        self.assertEqual((v["status"], v["rect"]), ("ok", [15.0, 25.0, 60.0, 55.0]))
        self.assertEqual(v["findings"][0], {"level": "ok", "code": "platforms_inside",
                                            "text": "2 platforms are inside (1 of them only partly)."})
        ok, d = self.cmd("check", {"map_id": MID, "rect": [1, 1, 2, 2]})           # validation errors are data, ok
        self.assertTrue(ok); self.assertEqual(d["validation"]["status"], "error")
        ok, d = self.cmd("check", {"map_id": MID, "rect": [-20, 25, 60, 55]})
        self.assertEqual(d["validation"]["rect"], [0.0, 25.0, 60.0, 55.0])        # clipped to the picture
        self.assertFalse(self.path.parent.exists())

    def test_pick(self):
        ok, d = self.cmd("pick", {"map_id": MID, "platform": 1})
        self.assertTrue(ok)
        self.assertEqual(d["validation"]["platforms"], [{"id": 1, "state": "full"}])
        self.assertEqual(d["rect"], list(PA.area_for_platform(PA.prepare(MID, GEO_J), 1)))
        ok, d = self.cmd("pick", {"map_id": MID, "platform": 99})
        self.assertEqual((ok, d["code"], d["reason"]), (False, "not_a_platform", CMD.NOT_A_PLATFORM))
        self.assertFalse(self.path.parent.exists())

    # ------------------------------------------------------------------ save / clear: outcomes
    def test_save_verified_from_the_file_read_back(self):
        ok, d = self.cmd("save", {"map_id": MID, "rect": [-20, 25, 60, 55]})
        self.assertTrue(ok)
        self.assertEqual((d["outcome"], d["state"], d["rect"]), ("verified", "ok", [0.0, 25.0, 60.0, 55.0]))
        r = PA.read(self.data, MID)
        self.assertEqual((r.status, list(r.area.rect)), ("ok", [0.0, 25.0, 60.0, 55.0]))
        self.assertEqual(r.area.geometry_pin, PA.geometry_pin(GEO_J))
        self.assertEqual(self.cmd("get", {"map_id": MID})[1]["rect"], [0.0, 25.0, 60.0, 55.0])

    def test_save_refuses_an_invalid_area_with_the_validations_words(self):
        ok, d = self.cmd("save", {"map_id": MID, "rect": [1, 1, 2, 2]})
        self.assertFalse(ok)
        self.assertEqual((d["outcome"], d["code"]), ("refused", "invalid"))
        self.assertEqual(d["reason"], next(f["text"] for f in d["validation"]["findings"] if f["level"] == "error"))
        self.assertFalse(self.path.exists())

    def test_save_and_clear_refused_while_running(self):
        self.c.farm.loop = FakeLoop(True)
        for name, a in (("save", {"map_id": MID, "rect": [15, 25, 60, 55]}), ("clear", {"map_id": MID})):
            ok, d = self.cmd(name, a)
            self.assertEqual((ok, d["outcome"], d["code"], d["reason"]), (False, "refused", "running", CMD.RUNNING))
        self.assertTrue(self.cmd("get", {"map_id": MID})[1]["running"])
        self.assertTrue(self.cmd("check", {"map_id": MID, "rect": [15, 25, 60, 55]})[0])     # reading stays possible
        self.assertFalse(self.path.parent.exists())

    def test_failed_writes_are_never_reported_saved(self):
        for out, kind, text in (({"outcome": "not_saved", "reason": "the patrol area could not be written (OSError)"},
                                 "not_saved", CMD.NOT_SAVED),
                                ({"outcome": "unverified", "reason": "the saved patrol area differs (x)"}, "unverified",
                                 CMD.UNVERIFIED)):
            with mock.patch.object(PA, "save", return_value=out):
                ok, d = self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})
            self.assertEqual((ok, d), (False, {"outcome": kind, "reason": text}))
            with mock.patch.object(PA, "clear", return_value=out):
                ok, d = self.cmd("clear", {"map_id": MID})
            self.assertEqual((ok, d), (False, {"outcome": kind, "reason": text}))
        with mock.patch.object(PA, "save", side_effect=RuntimeError("boom at C:/x/patrol_area.json")):
            ok, d = self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})
        self.assertEqual((ok, d["outcome"], d["reason"]), (False, "unverified", CMD.INTERNAL))

    def test_real_failed_write_is_not_saved(self):
        with mock.patch.object(PA.os, "replace", side_effect=OSError("disk full")):
            ok, d = self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})
        self.assertEqual((ok, d), (False, {"outcome": "not_saved", "reason": CMD.NOT_SAVED}))
        self.assertFalse(self.path.exists())

    def test_newer_schema_is_never_overwritten(self):
        self.path.parent.mkdir(parents=True)
        raw = json.dumps({"schema": 2, "map_id": MID, "rects": []})
        self.path.write_text(raw, encoding="utf-8")
        for name, a in (("save", {"map_id": MID, "rect": [15, 25, 60, 55]}), ("clear", {"map_id": MID})):
            ok, d = self.cmd(name, a)
            self.assertEqual((ok, d["outcome"], d["code"]), (False, "refused", "other_schema"), name)
            self.assertIn("newer version", d["reason"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), raw)

    def test_unreadable_file_is_replaced_by_save(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("garbage", encoding="utf-8")
        ok, d = self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})
        self.assertEqual((ok, d["outcome"]), (True, "verified"))
        self.assertEqual(PA.read(self.data, MID).status, "ok")

    def test_clear(self):
        ok, d = self.cmd("clear", {"map_id": MID})
        self.assertEqual((ok, d), (True, {"outcome": "verified", "state": "none"}))       # no file: nothing written
        self.assertFalse(self.path.exists())
        self.assertTrue(self.cmd("save", {"map_id": MID, "rect": [15, 25, 60, 55]})[0])
        ok, d = self.cmd("clear", {"map_id": MID})
        self.assertEqual((ok, d), (True, {"outcome": "verified", "state": "cleared"}))
        self.assertEqual(PA.read(self.data, MID).status, "cleared")
        self.assertEqual(self.cmd("get", {"map_id": MID})[1]["state"], "cleared")

    def test_geometry_is_cached_per_catalog_and_dropped_on_map_close(self):
        k = next(iter(CMD.handlers(self.ctx).values())).__self__
        with mock.patch.object(PA, "geometry_for", wraps=PA.geometry_for) as g:
            k.patrol_area_get({"map_id": MID}); k.patrol_area_check({"map_id": MID, "rect": [15, 25, 60, 55]})
            self.assertEqual(g.call_count, 1)
            self.c.geometry = NS(catalog=FakeCatalog(self.cat.root, self.cat.maps))     # the lab layer's new catalog
            k.patrol_area_get({"map_id": MID})
            self.assertEqual(g.call_count, 2)
            k.map_closed(); k.patrol_area_get({"map_id": MID})
            self.assertEqual(g.call_count, 3)


if __name__ == "__main__":
    unittest.main()
