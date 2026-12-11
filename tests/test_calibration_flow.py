"""The calibration flow without UI (V1 React UI, 2026-12-07): the logic moved out of the Calibrate dialog must behave
EXACTLY as the dialog did. GOLDEN holds, per scenario, the hash of the dialog's step log (messages, selection and
feet texts, selected monster, monster threshold, Undo, a profile digest after every step, every question and warning)
and the digest of its final profile - recorded on the PRE-REFACTOR CalibrationDialog (87c45aa) with the same driver.
The flow, the refactored dialog and the React commands (tests/test_calibration_commands.py) must reproduce them."""
import hashlib
import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.calibration_flow import (TARGET_HOW, TARGET_KEYS, TARGET_SHORT, CalibrationFlow, Question,  # noqa: E402
                                    spin_value)
from msbot.config import PROVENANCE, Profile, character_key, profile_to_dict  # noqa: E402
from tests import synthetic as S                                               # noqa: E402

# scenario -> (step-log hash, final-profile digest); from the pre-refactor dialog (scratchpad golden run, 2026-12-07)
GOLDEN = {
    "scratch": ("b16375f697bab57e281e005cf52ef367a75eb210a15350124941cdfa54916980",
                "e4475f5fd007a63cef730043fdbaff4fce739a0c3e7af6ea90987707c6b9b951"),
    "safety": ("3bc3bd331cc9313e1fe3765e04ef234f282a16fee5034469defa2c676877b7ca",
               "826ab7eb84dc92080198989dcbec2de9494a5bbadf1d4d96d768213b7d86f239"),
    "quick6": ("d3942adc53b4e8992691e4a5bb7193d2876d91b7cfa7497e325783847046cdc5",
               "0c4eb5d402cb275b9df994f2e42ee5eb0a5ecf32eace51a1ce3c70ab2c3e21f9"),
    "quick0": ("f77a0c8c64cb5a528c39dab602e80366f6fc69adc43852ad4dfde733d337bf9a",
               "0c4eb5d402cb275b9df994f2e42ee5eb0a5ecf32eace51a1ce3c70ab2c3e21f9"),
    "quick_no": ("ab49a631c13d12ca559842cedf90d2eda2b6a1d4dccd11b46d1e8a95f29e216c",
                 "0c4eb5d402cb275b9df994f2e42ee5eb0a5ecf32eace51a1ce3c70ab2c3e21f9"),
    "name": ("391f3ad0188c3d2cad8c868800c5485b986e64ea26bba86a3a4d854393692fd2",
             "d67894bb878e9a1b93df15511a466180dbffe7a6bb6d2ba488ec5614ee928faa"),
    # the Monster Wizard: picture, 3 boxes, name, Next, record, Stop and analyse, decline, approve, decline the
    # extra poses, save (pre-refactor dialog loaded from 87c45aa; tests/test_calibration_commands.py drives it)
    "wizard": ("6332bbe15882e7b2a3ce93797cb1d3bf231409595a392b1dc2007d8daaf34f15",
               "52622846599e8529a4080bbd31996ae0ccb6bf173d105705e56e7e60d7acc305"),
}
# the settings changed at the end of 'scratch' before taking the result (the dialog's widgets / the React settings)
FINAL_SETTINGS = {"char_threshold": 0.93, "method": "ccorr_gray", "interval": 0.5, "monster_threshold": 0.8,
                  "minimap_mode": "auto"}


def digest(p):
    """INV-78 (2026-12-11): the provenance fields (config.PROVENANCE: which head picture the feet point and the name tag
    were measured against) did not exist in the pre-refactor dialog; they are left out here and tested on their own
    (tests/test_inv78_head_consistency.py), so every field the dialog had still has to match exactly."""
    h = hashlib.sha256()
    d = profile_to_dict(p)
    d["character"] = {k: v for k, v in d["character"].items() if k not in PROVENANCE}
    h.update(json.dumps(d, sort_keys=True).encode())
    for k in sorted(p.templates):
        t = np.ascontiguousarray(p.templates[k])
        h.update(k.encode()); h.update(str(t.shape).encode()); h.update(str(t.dtype).encode()); h.update(t.tobytes())
    return h.hexdigest()


def log_hash(log):
    return hashlib.sha256(json.dumps(json.loads(json.dumps(log, default=str)), sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------------------------------ the scenarios
def scenario(name):
    """(profile, frame, steps, answers, typed name, live frames). A step: (kind, target or None, argument)."""
    hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
    if name == "scratch":
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 900, 430, "left"),), hp=70, mp=40)
        mx, my = 900 + S.MON_PART[0], 430 + S.MON_PART[1]
        steps = [("apply", "char_left"), ("rect", "char_left", (hx, hy, hx + 15, hy + 15)), ("apply", None),
                 ("mirror", "char_left"), ("point", "char_feet", (hx + 7, 464)), ("apply", None),
                 ("add", None, "snail"), ("add", None, "snail"), ("add", None, "bad!name"),
                 ("rect", "mon_left", (mx, my, mx + 10, my + 10)), ("apply", None),
                 ("point", "mon_feet", (mx + 5, 430 + S.MONSTERS["snail"].shape[0])), ("apply", None),
                 ("mirror", "mon_left"), ("rect", "hp", S.HP_RECT), ("apply", None), ("rect", "mp", S.MP_RECT),
                 ("apply", None), ("point", "marker", (S.MAP_RECT[0] + 60, S.MAP_RECT[1] + 90)), ("apply", None),
                 ("point", "marker", (700, 700)), ("apply", None), ("fix", None), ("undo", None), ("fix", None),
                 ("rect", "minimap", S.MAP_RECT), ("apply", None), ("test", None), ("grab", None),
                 ("rect", "char_right", (10, 10, 200, 200)), ("apply", None)]
        return Profile(name="fresh"), frame, steps, [], "pig", 0
    if name == "safety":
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 900, 430, "left"),))
        mx, my = 900 + S.MON_PART[0], 430 + S.MON_PART[1]
        steps = [("rect", "char_left", (mx, my, mx + 10, my + 10)), ("apply", None),
                 ("rect", "char_left", (hx + 1, hy + 1, hx + 16, hy + 16)), ("apply", None),
                 ("monster", None, "snail"), ("rect", "mon_left", (hx, hy, hx + 10, hy + 10)), ("apply", None),
                 ("rect", "mon_right", (mx, my, mx + 10, my + 10)), ("apply", None),
                 ("mirror", "mon_left"), ("undo", None), ("undo", None), ("monster", None, "mushroom"),
                 ("remove", None), ("monster", None, "snail"), ("rect", "mon_left", (mx, my, mx + 10, my + 10)),
                 ("apply", None), ("point", "mon_feet", (mx + 4, 460)), ("apply", None),
                 ("point", "mon_feet", (mx + 4, 900)), ("apply", None), ("point", "char_feet", (hx, 2000)),
                 ("apply", None), ("rect", "hp", (1, 2, 30, 9)), ("apply", None), ("test", None)]
        return S.profile(), frame, steps, [False, True, True, False, True, True, True], "pig", 0
    if name.startswith("quick"):
        prof = S.profile()
        prof = replace(prof, monsters=(), templates={k: v for k, v in prof.templates.items()
                                                     if k.startswith("character_")})
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 760, 434, "left"),))
        x, y = 760 + S.MON_PART[0], 434 + S.MON_PART[1]
        steps = [("apply", "mon_quick"), ("rect", "mon_quick", (100, 100, 300, 300)), ("apply", None),
                 ("rect", "mon_quick", (x, y, x + 10, y + 10)), ("apply", None),
                 ("rect", "mon_quick", (x, y, x + 10, y + 10)), ("apply", None),
                 ("point", "mon_feet", (x + 3, 460)), ("apply", None)]
        return prof, frame, steps, [False] if name == "quick_no" else [], "pig", 6 if name == "quick6" else 0
    if name == "name":
        from tests.test_name_tag import scene as name_scene
        steps = [("rect", "char_name", (100, 100, 140, 120)), ("apply", None),
                 ("rect", "char_name", (612, 462, 690, 490)), ("apply", None)]
        return S.profile(), name_scene((640, 400, "left")), steps, [], "pig", 0
    raise KeyError(name)


def run_flow(name):
    """The scenario on the flow alone; the log is built exactly as the golden driver built it on the dialog."""
    prof, frame, steps, answers, typed, live = scenario(name)
    fl = CalibrationFlow(prof, frame)
    log, ans = [], list(answers)
    fl.confirm = lambda title, text: (log.append(("ask", title, text)), ans.pop(0) if ans else True)[1]
    fl.ask_name = lambda default: (log.append(("name", default)), typed)[1]
    fl.live_frames = lambda: [frame] * live
    for kind, target, *arg in steps:
        arg = arg[0] if arg else None
        if target is not None:
            fl.target = target
        said = {"rect": lambda: fl.select_rect(*arg), "point": lambda: fl.select_point(*arg), "apply": fl.apply,
                "mirror": fl.mirror_left, "add": lambda: fl.add_monster(arg), "remove": fl.remove_monster,
                "monster": lambda: fl.select_monster(arg), "undo": fl.undo, "fix": fl.fix_minimap, "test": fl.test,
                "grab": fl.grab_new}[kind]()
        if said is not None and said.error:
            log.append(("warn", said.text))
        log.append(("result", fl.message.text if fl.message else "", fl.sel_text, fl.feet_text(), fl.monster or "",
                    round(fl.settings["monster_threshold"], 6), bool(fl.undo_stack), digest(fl.profile)))
    if name == "scratch":
        fl.set_settings(**FINAL_SETTINGS)
    return fl, log


class TestFlowGolden(unittest.TestCase):
    """Every step and the final profile are those of the pre-refactor dialog."""

    def test_scenarios_reproduce_the_dialog(self):
        for name in ("scratch", "safety", "quick6", "quick0", "quick_no", "name"):
            with self.subTest(name):
                fl, log = run_flow(name)
                self.assertEqual(log_hash(log), GOLDEN[name][0])
                self.assertEqual(digest(fl.result_profile()), GOLDEN[name][1])


class TestFlowBasics(unittest.TestCase):
    def test_no_ui_toolkit_is_imported(self):
        code = ("import sys; import msbot.calibration_flow, msbot.monster_flow; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in ('PySide6', 'shiboken6', 'qfluentwidgets')"
                " or m.startswith('msbot.ui')))")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                             cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")

    def test_without_an_answer_nothing_changes(self):
        """The default callbacks cannot ask: they raise Question before anything changes (fail closed)."""
        frame = S.scene(char=(640, 400, "left"), monsters=(("snail", 900, 430, "left"),))
        fl = CalibrationFlow(S.profile(), frame)
        before = fl.profile
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        fl.target = "char_left"; fl.select_rect(hx + 1, hy + 1, hx + 16, hy + 16)
        with self.assertRaises(Question) as q:
            fl.apply()                                                    # replace the existing head template?
        self.assertEqual((q.exception.kind, q.exception.title), ("confirm", "Replace template?"))
        self.assertIs(fl.profile, before); self.assertEqual(fl.undo_stack, [])
        self.assertIsNotNone(fl.sel)                                      # the selection is kept for the retry
        fl.confirm = lambda title, text: True
        self.assertFalse(fl.apply().error)
        self.assertIsNot(fl.profile.template(character_key("left")), before.template(character_key("left")))
        x, y = 900 + S.MON_PART[0], 430 + S.MON_PART[1]
        fl2 = CalibrationFlow(replace(S.profile(), monsters=()), frame)
        fl2.target = "mon_quick"; fl2.select_rect(x, y, x + 10, y + 10)
        fl2.live_frames = lambda: []
        with self.assertRaises(Question) as q:
            fl2.apply()                                                   # the monster's name
        self.assertEqual((q.exception.kind, q.exception.default), ("name", "monster1"))
        self.assertEqual(fl2.profile.monsters, ())

    def test_settings_are_held_as_the_spin_boxes_hold_them(self):
        self.assertEqual(spin_value("char_threshold", 0.123), 0.5)
        self.assertEqual(spin_value("char_threshold", 0.93456), 0.9346)
        self.assertEqual(spin_value("monster_threshold", 1.7), 1.0)
        self.assertEqual(spin_value("interval", 0.234), 0.23)
        fl = CalibrationFlow(S.profile(), S.scene())
        self.assertEqual(fl.monster, "snail")                             # the first monster, as the combo box
        fl.set_settings(monster_threshold=0.7)
        fl.select_monster("mushroom")                                     # another monster: its own threshold
        self.assertEqual(fl.settings["monster_threshold"], 0.88)
        with self.assertRaises(ValueError):
            fl.set_settings(colour=1)

    def test_texts_for_every_target(self):
        self.assertEqual(set(TARGET_SHORT), set(TARGET_KEYS)); self.assertEqual(set(TARGET_HOW), set(TARGET_KEYS))


class TestDialogGolden(unittest.TestCase):
    """The refactored dialog (developer window) still produces the golden steps and profiles."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def run_dialog(self, name):
        from msbot.ui.calibration import CalibrationDialog
        prof, frame, steps, answers, typed, live = scenario(name)
        d = CalibrationDialog(prof, frame); self.addCleanup(d.deleteLater)
        log, ans = [], list(answers)
        d.confirm = lambda title, text: (log.append(("ask", title, text)), ans.pop(0) if ans else True)[1]
        d.warn = lambda text: log.append(("warn", text))
        d.ask_name = lambda default: (log.append(("name", default)), typed)[1]
        d.live_frames = lambda: [frame] * live
        for kind, target, *arg in steps:
            arg = arg[0] if arg else None
            if target is not None:
                d.target.setCurrentIndex(d.target.findData(target))
            {"rect": lambda: d._on_rect(*arg), "point": lambda: d._on_point(*arg), "apply": d.apply,
             "mirror": d.mirror_left, "add": lambda: d.add_monster(arg), "remove": d.remove_monster,
             "monster": lambda: d.monster_box.setCurrentText(arg), "undo": d.undo, "fix": d.fix_minimap,
             "test": d.test, "grab": d.grab_new}[kind]()
            log.append(("result", d.result.toPlainText(), d.sel_label.text(), d.feet_info.text(),
                        d.monster_box.currentText(), round(d.mon_thr.value(), 6), d.undo_btn.isEnabled(),
                        digest(d.profile)))
        if name == "scratch":
            d.char_thr.setValue(0.93); d.method.setCurrentIndex(1); d.interval.setValue(0.5); d.mon_thr.setValue(0.8)
            d.mm_mode.setCurrentIndex(0)
        return d, log

    def test_scenarios_reproduce_the_pre_refactor_dialog(self):
        for name in ("scratch", "safety", "quick0", "name"):
            with self.subTest(name):
                d, log = self.run_dialog(name)
                self.assertEqual(log_hash(log), GOLDEN[name][0])
                self.assertEqual(digest(d.result_profile()), GOLDEN[name][1])
                self.assertIs(d.profile, d.flow.profile)                  # one state: the flow's


if __name__ == "__main__":
    unittest.main()
