"""INV-78 (owner, 2026-12-11; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/INV78_CALIBRATION_ROBUSTNESS.md): rope entries
use the character's PHYSICAL x (PlayerObs.body_x, the axis the game mirrors the character around, measured from the
name tag), not the head-template centre, which moves with the head crop. Plus the calibration consistency rule: the
feet point and the name tag are measured from the head box, so a changed head picture makes them action_required.

SIMULATED / synthetic only: the synthetic character's name tag is drawn exactly on its mirror axis; the closed-loop
harness (tests/m1b_align_harness.py) is not a game model."""
import os
import unittest
from collections import deque
from dataclasses import replace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot import readiness as RD                                           # noqa: E402
from msbot.config import (CharacterConfig, PROVENANCE, character_fingerprint, character_key,  # noqa: E402
                          head_print, profile_from_dict, profile_to_dict)
from msbot.engine import POS_DX_N, PerceptionEngine                         # noqa: E402
from msbot.observation import PlayerObs                                     # noqa: E402
from msbot.smart_patrol.rope_screen import screen_x                         # noqa: E402
from tests import synthetic as S                                            # noqa: E402
from tests.test_name_tag import frame, name_template, scene                 # noqa: E402

HEAD2 = (4, 2, 19, 17)            # an off-centre 15x15 crop (the synthetic HEAD is cols 12..27, the sprite 40 wide)


def head2(facing):
    s = S.CHAR if facing == "left" else S.CHAR[:, ::-1]
    x1, y1, x2, y2 = HEAD2
    if facing == "right":
        x1, x2 = S.CHAR.shape[1] - x2, S.CHAR.shape[1] - x1
    return s[y1:y2, x1:x2].copy()


def with_name(p):
    return p.with_template(character_key("name"), name_template())


def crop2(p):
    for f in ("left", "right"):
        p = p.with_template(character_key(f), head2(f))
    return p


class TestBodyFormula(unittest.TestCase):
    """engine.Engine._body on given learned offsets (dx = name centre - head x)."""

    def eng(self, left=None, right=None):
        e = PerceptionEngine(S.profile())
        e._pos_dx = {"left": deque([left] * 3 if left is not None else [], maxlen=POS_DX_N),
                     "right": deque([right] * 3 if right is not None else [], maxlen=POS_DX_N)}
        return e

    def out(self, facing, x=100.0, src="head", name_box=None):
        return {"player": PlayerObs(x, 200.0, (int(x) - 5, 150, int(x) + 5, 160), 1.0, facing),
                "player_source": src, "name_box": name_box}

    def test_both_facings_give_the_mirror_axis_for_any_crop(self):
        # the owner's 10x8 crop (MEASURED: head - name -9 L / +13 R) and the lab 15x15 crop (-2.5 / +6.5): the body is
        # the name centre + 2.0 for both, on both facings
        for dl, dr in ((9.0, -13.0), (2.5, -6.5)):
            e = self.eng(dl, dr)
            for f, d in (("left", dl), ("right", dr)):
                bx, src = e._body(self.out(f))
                self.assertEqual(src, "mirror")
                self.assertAlmostEqual(bx, 100.0 + d + 2.0)

    def test_one_facing_gives_the_name_centre(self):
        e = self.eng(left=9.0)
        self.assertEqual(e._body(self.out("left")), (109.0, "name"))
        self.assertEqual(e._body(self.out("right")), (None, ""))      # that facing is not learned: head x is used

    def test_nothing_learned_gives_none(self):
        self.assertEqual(self.eng()._body(self.out("left")), (None, ""))

    def test_head_lost_uses_the_name_centre(self):
        box = (90, 210, 130, 222)                                     # centre 110
        self.assertEqual(self.eng(9.0, -13.0)._body(self.out("left", src="name", name_box=box)), (112.0, "mirror"))
        self.assertEqual(self.eng()._body(self.out("left", src="name", name_box=box)), (110.0, "name"))

    def test_screen_x_falls_back_to_the_head(self):
        p = PlayerObs(100.0, 200.0, (95, 150, 105, 160), 1.0, "left")
        self.assertEqual(screen_x(p), 100.0)
        self.assertEqual(screen_x(replace(p, body_x=111.0)), 111.0)


class TestEngineCropIndependence(unittest.TestCase):
    """Two different head crops on the same synthetic frames: the head x differs, the body x does not."""

    def run_frames(self, profile):
        e = PerceptionEngine(profile)
        out, t = [], 1.0
        for i in range(8):
            for f in ("left", "right"):
                x = 600 + 7 * i
                o = e.process(frame(scene((x, 400, f)), t)); t += 0.1
                out.append((x, f, o))
        return e, out

    def test_two_crops_agree_on_the_body(self):
        _, a = self.run_frames(with_name(S.profile()))
        _, b = self.run_frames(with_name(crop2(S.profile())))
        compared = 0
        for (x, f, oa), (_, _, ob) in zip(a, b):
            self.assertEqual(oa.player_source, "head"); self.assertEqual(ob.player_source, "head")
            if oa.player.body_x is None or ob.player.body_x is None:
                continue
            if oa.body_source == ob.body_source == "mirror":
                compared += 1
                self.assertGreaterEqual(abs(oa.player.x - ob.player.x), 6.0)          # the crops differ
                self.assertLessEqual(abs(oa.player.body_x - ob.player.body_x), 0.5)   # the position does not
                self.assertLessEqual(abs(oa.player.body_x - (x + 20)), 1.0)           # = the mirror axis
        self.assertGreaterEqual(compared, 8)

    def test_identity_fields_are_unchanged(self):
        img = scene((640, 400, "left"))
        base = PerceptionEngine(S.profile()).process(frame(img, 1.0))
        o = PerceptionEngine(with_name(S.profile())).process(frame(img, 1.0))
        self.assertEqual((o.player.x, o.player.feet_y, o.player.box, o.player.facing),
                         (base.player.x, base.player.feet_y, base.player.box, base.player.facing))

    def test_without_a_name_tag_there_is_no_body(self):
        _, a = self.run_frames(S.profile())
        self.assertTrue(all(o.player.body_x is None and o.body_source == "" for _, _, o in a))

    def test_a_new_profile_forgets_the_learned_offsets(self):
        e, _ = self.run_frames(with_name(S.profile()))
        self.assertGreaterEqual(len(e._pos_dx["left"]), 3)
        e.set_profile(with_name(S.profile()))
        o = e.process(frame(scene((640, 400, "left")), 9.0))
        self.assertLessEqual(len(e._pos_dx["left"]), 1)
        self.assertNotEqual(o.body_source, "mirror")


class TestRopeAlignmentUsesTheBody(unittest.TestCase):
    """SIMULATED (m1b harness): a head crop 6.5 px off the axis (the owner's crop vs the lab crop, MEASURED) with the
    body supplied decides exactly as the centred crop; without it, the presses land beside the rope."""

    def test_offset_head_with_body_decides_identically(self):
        from tests import m1b_align_harness as H
        fsoe = "100040000"
        legs = H.legs(fsoe)
        picked = [next(lg for lg, _ in legs if lg.direction == "down"),
                  next(lg for lg, _ in legs if lg.entry == "jump_up")]
        grabs = {"base": 0, "body": 0, "head": 0}
        for leg in picked:
            for seed in (0, 1):
                for dx in (-3.0, 3.0):
                    runs = {"base": H.Run(fsoe, leg, dx, -1.0, seed),
                            "body": H.Run(fsoe, leg, dx, -1.0, seed, head_off=6.5, body=True),
                            "head": H.Run(fsoe, leg, dx, -1.0, seed, head_off=6.5)}
                    res = {k: r.run() for k, r in runs.items()}
                    with self.subTest(leg=leg.rope, direction=leg.direction, seed=seed, dx=dx):
                        self.assertEqual(res["body"], res["base"])
                        self.assertEqual(runs["body"].log, runs["base"].log)
                    for k, (o, _) in res.items():
                        grabs[k] += o == "GRAB"
        self.assertGreater(grabs["base"], 0)
        self.assertLess(grabs["head"], grabs["base"])            # the INV-78 failure, reproduced in simulation


class TestHeadConsistency(unittest.TestCase):
    """A changed head picture makes the feet point and the name tag action_required until they are set again."""

    def stamped(self):
        p = with_name(S.profile())
        hp = head_print(p)
        return replace(p, character=replace(p.character, feet_head=hp, name_head=hp))

    def items(self, p):
        rep = RD.evaluate(p)
        return {i["id"]: i for i in rep["items"]}, rep

    def test_current_head_is_ready(self):
        it, _ = self.items(self.stamped())
        self.assertEqual(it["character_feet"]["status"], RD.READY)
        self.assertEqual(it["character_name"]["status"], RD.READY)
        self.assertIn("current head pictures", it["character_feet"]["evidence"])

    def test_changed_head_makes_feet_and_name_action_required(self):
        p = crop2(self.stamped())                          # a new head picture; feet and name values untouched
        it, rep = self.items(p)
        self.assertEqual((it["character_feet"]["status"], it["character_feet"]["fix"]), (RD.ACTION, "feet"))
        self.assertEqual((it["character_name"]["status"], it["character_name"]["fix"]), (RD.ACTION, "name"))
        self.assertIn("character_feet", rep["blocking"]); self.assertIn("character_name", rep["blocking"])
        self.assertFalse(rep["start_ok"])

    def test_one_facing_changed_is_a_change(self):
        p = self.stamped().with_template(character_key("right"), head2("right"))
        it, _ = self.items(p)
        self.assertEqual(it["character_feet"]["status"], RD.ACTION)

    def test_legacy_profile_without_a_recorded_head_is_judged_as_before(self):
        it, _ = self.items(with_name(S.profile()))
        for k in ("character_feet", "character_name"):
            self.assertEqual(it[k]["status"], RD.READY)
            self.assertIn("not recorded", it[k]["evidence"])

    def test_name_tag_is_mandatory(self):
        it, rep = self.items(S.profile())
        self.assertEqual((it["character_name"]["level"], it["character_name"]["status"]), (RD.MANDATORY, RD.ACTION))
        self.assertIn("character_name", rep["blocking"])
        from msbot.ui.onboarding_commands import steps_of
        self.assertEqual(next(s for s in steps_of(rep, []) if s["id"] == "name")["level"], "required")

    def test_calibration_records_the_head_and_a_redo_clears_the_action(self):
        from msbot.calibration_flow import CalibrationFlow
        char = (640, 400, "left"); img = scene(char)
        fl = CalibrationFlow(with_name(S.profile()), img)
        fl.confirm = lambda title, text: True
        px, feet = S.expected_player(char)

        def feet_click():
            fl.target = "char_feet"; fl.select_point(int(px), int(feet)); fl.apply()

        def name_box():
            fl.target = "char_name"; fl.select_rect(612, 462, 690, 490); fl.apply()
        feet_click(); name_box()
        c = fl.profile.character
        self.assertEqual((c.feet_head, c.name_head), (head_print(fl.profile),) * 2)
        self.assertTrue(all(i["status"] == RD.READY for k, i in self.items(fl.profile)[0].items()
                            if k in ("character_feet", "character_name")))
        x, y = char[0], char[1]                             # a new head box (the off-centre crop, facing left)
        fl.target = "char_left"; fl.select_rect(x + HEAD2[0], y + HEAD2[1], x + HEAD2[2], y + HEAD2[3]); fl.apply()
        it, _ = self.items(fl.profile)
        self.assertEqual((it["character_feet"]["status"], it["character_name"]["status"]), (RD.ACTION, RD.ACTION))
        feet_click()
        it, _ = self.items(fl.profile)
        self.assertEqual((it["character_feet"]["status"], it["character_name"]["status"]), (RD.READY, RD.ACTION))
        name_box()
        it, _ = self.items(fl.profile)
        self.assertEqual((it["character_feet"]["status"], it["character_name"]["status"]), (RD.READY, RD.READY))


class TestCompatibility(unittest.TestCase):
    def test_fingerprint_ignores_the_provenance(self):
        p = with_name(S.profile())
        q = replace(p, character=replace(p.character, feet_head="abc", name_head="def"))
        self.assertEqual(character_fingerprint(p), character_fingerprint(q))
        self.assertEqual(set(PROVENANCE), {"feet_head", "name_head"})

    def test_fingerprint_equals_the_formula_before_inv78(self):
        """the stored character.json / key-mapping stamps of 0.1.4 must still match (D-6 (a) advisory)."""
        import hashlib
        import json
        p = with_name(S.profile())
        h = hashlib.sha1()
        for k in sorted(k for k in p.templates if k.startswith("character_")):
            h.update(k.encode()); h.update(p.templates[k].tobytes()); h.update(str(p.templates[k].shape).encode())
        d = profile_to_dict(p)
        old = {k: v for k, v in d["character"].items() if k not in ("feet_head", "name_head")}
        h.update(json.dumps({"character": old, "vitals": d.get("vitals")}, sort_keys=True).encode())
        self.assertEqual(character_fingerprint(p), h.hexdigest())

    def test_head_print_is_unchanged_and_shared(self):
        import hashlib
        from msbot.ui import onboarding_commands as OC
        p = S.profile()
        h = hashlib.sha256()
        for k in ("character_left", "character_right"):
            a = np.ascontiguousarray(p.template(k))
            h.update(k.encode()); h.update(f"{a.shape}{a.dtype}".encode()); h.update(a.tobytes())
        self.assertEqual(head_print(p), h.hexdigest()[:16])
        self.assertIs(OC.head_print, head_print)

    def test_profiles_without_the_fields_load(self):
        d = profile_to_dict(S.profile())
        for k in PROVENANCE:
            d["character"].pop(k)
        p = profile_from_dict(d)
        self.assertEqual((p.character.feet_head, p.character.name_head), ("", ""))
        self.assertEqual(CharacterConfig().feet_head, "")


if __name__ == "__main__":
    unittest.main()
