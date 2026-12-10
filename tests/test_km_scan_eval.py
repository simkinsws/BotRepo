"""The INTERNAL offline D-4 harness (tools/km_scan_eval.py) on SYNTHETIC labelled pictures (tests/test_key_scan's
window, pack and catalog): G1-G4 as pre-registered, INSUFFICIENT below 4 E / 2 N, T never gated, client-area pictures
only, no picture or path in the report. Nothing here measures the game: the owner's pictures do."""
import io
import json
from contextlib import redirect_stderr

import cv2
import numpy as np

from tests import test_key_scan as TS
from tools import km_scan_eval as EV


class TestHarness(TS._Scan):
    def setUp(self):
        super().setUp()
        self.d = self.t / "eval"
        self.d.mkdir()
        self.codes = TS.CODES

    def shot(self, name, draws, notes=None, ext=".png", at=(300, 200), pic=None):
        img = self.picture(draws, at) if pic is None else pic
        cv2.imwrite(str(self.d / f"{name}{ext}"), img)
        if notes is not None:
            (self.d / f"{name}.txt").write_text(notes, encoding="utf-8")
        return {"id": name, "file": f"{name}{ext}", **({"notes": f"{name}.txt"} if notes is not None else {})}

    def run_eval(self, shots, **kw):
        (self.d / "m.json").write_text(json.dumps({"schema": EV.SCHEMA, "shots": shots}), encoding="utf-8")
        kw.setdefault("folder", self.t / "data")
        return EV.evaluate(self.d / "m.json", self.data, self.codes, self.catalog, self.tp, client="testc", **kw)

    def good(self, i):
        return dict(self.shot(f"e{i}", {"KeyA": self.icons["skill/a"], "KeyS": self.icons["skill/b"]},
                              "A: a\nS:  B \nG: empty\nH: empty  # two empty keys\nDigit1: ?\n"), set="E")

    def negatives(self):
        noise = np.random.default_rng(5).integers(0, 255, (600, 800, 3)).astype(np.uint8)
        return [dict(self.shot("n1", {}, pic=noise), set="N"),
                dict(self.shot("n2", {}, pic=np.zeros((600, 800, 3), np.uint8)), set="N")]

    def test_a_passing_set(self):
        t = dict(self.shot("t1", {"KeyA": self.icons["skill/a"]}, "A: a"), set="T")
        r = self.run_eval([t] + [self.good(i) for i in range(4)] + self.negatives())
        g = r["gates"]
        self.assertEqual(g["verdict"], "PASS", EV.summary(r))
        self.assertEqual((g["G1"]["FW"], g["G2"]["pooled"], g["G3"]["rate"]), (0, 1.0, 1.0))
        self.assertEqual((g["G4"]["E_located"], g["G4"]["N_located"]), (4, 0))
        self.assertEqual(r["not_gated"], {"T": ["t1"]})
        e0 = r["shots"][1]["score"]
        self.assertEqual((e0["C"], e0["FC"], e0["empty"], e0["empty_ok"], e0["unsure_not_check"]), (2, 2, 2, 2, 1))
        self.assertEqual(r["by_kind"], {"skill": {"C": 8, "FC": 8, "coverage": 1.0}})
        self.assertTrue(r["representative"])
        text = json.dumps(r)
        self.assertNotIn(str(self.d), text)                                 # no path
        self.assertNotIn("data:image", text)
        self.assertEqual(set(r["hashes"]), {"harness", "key_scan", "manifest", "data", "T", "catalog", "pack", "notes"})
        self.assertEqual(set(r["hashes"]["data"]), {"scan.json", "anchor.png", "empty.png"})
        self.assertEqual(r["hashes"]["T"], {"t1": r["shots"][0]["sha256"]})
        self.assertEqual(r["hashes"]["notes"], {x["id"]: EV.sha256(self.d / f"{x['id']}.txt") for x in r["shots"]
                                                if x["set"] != "N"})                     # M-4 (review)
        self.assertEqual(r["hashes"]["catalog"], EV.sha256(TS.ROOT / "msbot/assets/keys/catalog.json"))
        self.assertIsNone(r["hashes"]["pack"])                             # the test pack is not bundled
        mine = self.run_eval([t] + [self.good(i) for i in range(4)] + self.negatives(),
                             inputs={"catalog": None, "pack": self.t / "icons/testpack/pack.json"})
        self.assertEqual((mine["hashes"]["catalog"], mine["hashes"]["pack"]),
                         (None, EV.sha256(self.t / "icons/testpack/pack.json")))

    def test_identical_icons_cost_coverage_and_a_wrong_found_fails_g1(self):
        twins = [dict(self.shot(f"w{i}", {"KeyA": self.icons["skill/a"], "KeyD": self.icons["skill/twin1"]},
                                "A: a\nD: twin_one\nG: empty"), set="E") for i in range(4)]
        g = self.run_eval(twins + self.negatives())["gates"]
        self.assertEqual((g["G1"]["pass"], g["G2"]["pooled"], g["G2"]["pass"], g["verdict"]), (True, 0.5, False, "FAIL"))
        wrong = [dict(self.shot(f"x{i}", {"KeyA": self.icons["skill/a"]}, "A: b\nG: empty"), set="E") for i in range(4)]
        r = self.run_eval(wrong + self.negatives())
        self.assertEqual((r["gates"]["G1"]["FW"], r["gates"]["verdict"]), (4, "FAIL"))
        self.assertEqual(r["shots"][0]["score"]["wrong"], [{"code": "KeyA", "found": "a", "truth": "b"}])
        # a Found on an empty or uncatalogued cell is wrong too
        odd = [dict(self.shot(f"o{i}", {"KeyA": self.icons["skill/a"]}, "A: Mystery Skill\nS: empty"), set="E")
               for i in range(4)]
        sc = self.run_eval(odd + self.negatives())["shots"][0]["score"]
        self.assertEqual((sc["FW"], sc["uncatalogued"], sc["unsure_not_check"]), (1, 1, 1))

    def test_insufficient_and_not_representative(self):
        r = self.run_eval([self.good(0)] + self.negatives())
        self.assertEqual(r["gates"]["verdict"], "INSUFFICIENT")
        small = dict(self.shot("s1", {}, "A: empty", pic=np.zeros((480, 640, 3), np.uint8)), set="E")
        with self.assertRaisesRegex(EV.EvalError, "not a client-area picture"):
            EV.evaluate(self._manifest([small]), self.data, self.codes, self.catalog, self.tp, client="cosmic")
        r = EV.evaluate(self._manifest([small]), self.data, self.codes, self.catalog, self.tp, client="cosmic",
                        any_size=True)
        self.assertFalse(r["representative"])
        self.assertTrue(r["gates"]["verdict"].startswith("NOT REPRESENTATIVE"))

    def test_a_jpeg_is_reported_lossy(self):
        r = self.run_eval([dict(self.shot("j1", {"KeyA": self.icons["skill/a"]}, "A: a", ext=".jpg"), set="E")])
        self.assertEqual(r["shots"][0]["format"], "jpeg (lossy)")

    def _manifest(self, shots):
        (self.d / "m.json").write_text(json.dumps({"schema": EV.SCHEMA, "shots": shots}), encoding="utf-8")
        return self.d / "m.json"

    def test_bad_input_stops_the_run(self):
        e = self.good(0)
        cases = [([dict(e, set="X")], "set"), ([e, e], "twice"), ([dict(e, set="N")], "notes"),
                 ([dict(e, file="missing.png")], "could not be read|cannot")]
        for shots, word in cases:
            with self.assertRaisesRegex(EV.EvalError, word):
                self.run_eval(shots)
        (self.d / "e0.txt").write_text("Foo: a", encoding="utf-8")
        with self.assertRaisesRegex(EV.EvalError, "unknown key name"):
            self.run_eval([e])
        (self.d / "e0.txt").write_text("A: a\nKeyA: b", encoding="utf-8")
        with self.assertRaisesRegex(EV.EvalError, "twice"):
            self.run_eval([e])
        (self.d / "m.json").write_text("{", encoding="utf-8")
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(EV.main([str(self.d / "m.json"), "--data", str(self.t / "data")]), 2)
        self.assertIn("not readable JSON", err.getvalue())

    def test_a_key_without_a_cell_is_never_covered(self):
        """B (review): named in the notes, missing from the data: counted in C / empty, never covered."""
        self.codes = TS.CODES | {"KeyQ", "KeyW"}                            # layout codes the data has no cell for
        e = [dict(self.shot(f"m{i}", {"KeyA": self.icons["skill/a"]}, "A: a\nQ: b\nW: empty"), set="E")
             for i in range(4)]
        r = self.run_eval(e + self.negatives())
        sc = r["shots"][0]["score"]
        self.assertEqual((sc["C"], sc["FC"], sc["not_in_data"], sc["empty"], sc["empty_ok"]), (2, 1, 2, 1, 0))
        self.assertEqual((r["gates"]["G2"]["pooled"], r["gates"]["verdict"]), (0.5, "FAIL"))

    def test_a_t_picture_is_never_evaluated(self):
        t = dict(self.shot("t1", {"KeyA": self.icons["skill/a"]}, "A: a"), set="T")
        same = {"id": "e9", "set": "E", "file": "t1.png", "notes": "t1.txt"}
        with self.assertRaisesRegex(EV.EvalError, "same file as a T picture"):
            self.run_eval([t, same])
        # a picture the data was cut from (scan.json `sources`), even when the manifest does not list it
        d = TS.doc(sources=[{"file": "shot9.png", "sha256": "0" * 64},
                            {"file": "shot1.png", "sha256": EV.sha256(self.d / "t1.png")}])
        self.write_data(self.t / "data2", d)
        with self.assertRaisesRegex(EV.EvalError, "same file as a T picture"):
            self.run_eval([same], folder=self.t / "data2")

    def test_the_name_rule(self):
        self.assertEqual(EV.norm("  Haste\t  Skill "), "haste skill")
        idx = EV.names_index(self.catalog, "testc")
        self.assertEqual(idx["a"], {"a"})
        self.assertNotIn("old", idx)                                       # retired: not a catalogued name
        self.assertEqual(EV.key_code("ctrl", {"ControlLeft"}), "ControlLeft")
        self.assertEqual(EV.key_code("F12", {"F12"}), "F12")
