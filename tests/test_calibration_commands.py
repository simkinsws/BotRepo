"""React calibration / Monster Wizard bridge commands (msbot.ui.calibration_commands; V1 React UI, 2026-12-07).

- The golden scenarios of tests/test_calibration_flow.py driven through the COMMANDS reproduce the pre-refactor dialog
  step by step (read from the state the page receives), and Save stores exactly the dialog's profile.
- Bad arguments are rejected and change nothing; nothing is saved by a rejected command.
- Save goes through the controller's own save path; its failures are reported to the page, never raised.
No game, no input: a fake controller, fake prompts, the synthetic scenes."""
import json
import os
import unittest
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from msbot.config import MonsterConfig, Profile, monster_key                  # noqa: E402
from msbot.ui import calibration_commands as CC                               # noqa: E402
from msbot.ui.command_bridge import Rejected                                  # noqa: E402
from tests import synthetic as S                                              # noqa: E402
from tests.test_calibration_flow import FINAL_SETTINGS, GOLDEN, digest, log_hash, scenario  # noqa: E402


# ------------------------------------------------------------------------------------------ fakes
class FakeTicker:
    def __init__(self, callback):
        self.callback, self.ms = callback, None

    def start(self, ms):
        self.ms = ms

    def stop(self):
        self.ms = None


class FakeController:
    def __init__(self, profile, frames=None, worker=None, farming=False):
        self.profile = profile
        self.frames = list(frames or [])                  # what _current_frame returns, one per call, then None
        self.worker = worker
        self.file_path = None
        self.engine = SimpleNamespace(profiles=[], set_profile=lambda p: self.engine.profiles.append(p))
        self.farm = SimpleNamespace(loop=SimpleNamespace(snapshot=lambda: SimpleNamespace(running=self.farming)),
                                    stopped=[], stop_farm=lambda reason: self.farm.stopped.append(reason))
        self.farming = farming
        self.calib_btn = SimpleNamespace(isEnabled=lambda: True)
        self.saved, self.save_result = [], True

    def _current_frame(self):
        return self.frames.pop(0) if self.frames else None

    def save_profile(self):
        if isinstance(self.save_result, Exception):
            raise self.save_result
        self.saved.append(self.profile)
        return self.save_result


class FakePrompts:
    def __init__(self, log, answers=(), typed="pig"):
        self.log, self.answers, self.typed = log, list(answers), typed

    def confirm(self, title, text):
        self.log.append(("ask", title, text))
        return self.answers.pop(0) if self.answers else True

    def text_input(self, title, label, value="", max_len=200):
        self.log.append(("name", value))
        return self.typed


class Ctx:
    def __init__(self, controller, prompts):
        self.controller, self.prompts, self.pushes = controller, prompts, []

    def push(self, channel, payload):
        json.dumps(payload, ensure_ascii=True)       # as the shell (msbot.ui.shell.host._json): JSON or nothing arrives
        self.pushes.append((channel, payload))

    def state(self, channel):
        """The page's view: the pushes of `channel` since it last opened, merged key by key."""
        st = {}
        for ch, p in self.pushes:
            if ch == channel:
                st = dict(p) if p.get("full") or "targets" in p or "steps" in p or not p.get("open") else {**st, **p}
        return st


def make(profile, frames=(), worker=None, answers=(), typed="pig", clock=None, farming=False):
    log = []
    c = FakeController(profile, frames, worker, farming)
    ctx = Ctx(c, FakePrompts(log, answers, typed))
    kw = {"clock": clock} if clock else {}
    h = CC.handlers(ctx, later=lambda fn: fn(), ticker=FakeTicker, **kw)
    return h, h["calib.open"].__self__, c, ctx, log


# ------------------------------------------------------------------------------------------ calibration
STEP_CMD = {"rect": "calib.rect", "point": "calib.point", "apply": "calib.apply", "mirror": "calib.mirror",
            "add": "calib.add_monster", "remove": "calib.remove_monster", "monster": "calib.monster",
            "undo": "calib.undo", "fix": "calib.fix_minimap", "test": "calib.test", "grab": "calib.grab"}


def run_commands(name):
    prof, frame, steps, answers, typed, live = scenario(name)
    assert live == 0
    h, sc, c, ctx, log = make(prof, frames=[frame], answers=answers, typed=typed)
    h["calib.open"]({})
    sc.calib.flow.sleep = lambda dt: None              # no live capture: the 10 grabs give nothing, without waiting
    seen = None
    for kind, target, *arg in steps:
        arg = arg[0] if arg else None
        if target is not None:
            h["calib.target"]({"key": target})
        a = {"rect": lambda: dict(zip(("x1", "y1", "x2", "y2"), arg)), "point": lambda: dict(zip(("x", "y"), arg)),
             "add": lambda: {"name": arg}, "monster": lambda: {"name": arg}}.get(kind, lambda: {})()
        h[STEP_CMD[kind]](a)
        st = ctx.state("calib")
        m = st["message"]
        if m is not None and m["id"] != seen:
            seen = m["id"]
            if m["error"]:
                log.append(("warn", m["text"]))
        log.append(("result", m["text"] if m else "", st["selection_text"], st["feet"], st["monster"] or "",
                    round(st["settings"]["monster_threshold"], 6), st["undo"], digest(sc.calib.flow.profile)))
    return h, sc, c, ctx, log


class TestCalibrationGolden(unittest.TestCase):
    def test_commands_reproduce_the_dialog_and_save_its_profile(self):
        for name in ("scratch", "quick0", "quick_no", "name"):
            with self.subTest(name):
                h, sc, c, ctx, log = run_commands(name)
                self.assertEqual(log_hash(log), GOLDEN[name][0])
                if name == "scratch":
                    h["calib.settings"](dict(FINAL_SETTINGS))
                h["calib.save"]({})
                self.assertEqual(len(c.saved), 1)
                self.assertEqual(digest(c.saved[0]), GOLDEN[name][1])          # exactly what the dialog's OK gave
                self.assertIs(c.engine.profiles[-1], c.saved[0])
                self.assertIsNone(sc.calib)                                    # closed after the save
                last = ctx.pushes[-1]
                self.assertEqual((last[0], last[1]["open"], last[1]["saved"]), ("calib", False, True))

    def test_state_carries_the_frame_templates_and_texts(self):
        h, sc, c, ctx, _ = make(S.profile(), frames=[S.scene()])
        h["calib.open"]({})
        st = ctx.pushes[-1][1]
        self.assertTrue(st["open"]); self.assertEqual(st["profile"], "test")
        self.assertEqual((st["frame"]["width"], st["frame"]["height"], st["frame"]["scale"]), (1366, 768, 1.0))
        self.assertTrue(st["frame"]["src"].startswith("data:image/png;base64,"))
        self.assertEqual(len(st["templates"]), len(S.profile().templates))
        self.assertEqual([t["key"] for t in st["targets"]][:2], ["mon_quick", "char_left"])
        self.assertEqual({t["kind"] for t in st["targets"] if t["key"] in ("char_feet", "mon_feet", "marker")},
                         {"point"})
        h["calib.rect"]({"x1": 1, "y1": 2, "x2": 30, "y2": 9})
        st = ctx.pushes[-1][1]
        self.assertNotIn("frame", st); self.assertNotIn("templates", st)    # unchanged pictures are not resent
        self.assertEqual(st["selection"], [1, 2, 30, 9])
        h["calib.test"]({})
        self.assertFalse(ctx.pushes[-1][1]["frame"]["raw"])                 # the Test drawing (display only)
        m = ctx.pushes[-1][1]["message"]                                    # 0.1.3 W2a: its text, and its data
        self.assertTrue(m["text"].startswith("Capture: OK")); self.assertFalse(m["error"])
        self.assertEqual(set(m["result"]), {"status", "player", "name", "hp", "mp", "frame_size"})
        self.assertEqual(m["result"]["player"]["facing"], "left")

    def test_frame_wider_than_the_limit_is_scaled_for_the_page(self):
        uri, scale = CC.png_uri(np.zeros((10, 4000, 3), np.uint8), CC.MAX_FRAME_W)
        self.assertAlmostEqual(scale, CC.MAX_FRAME_W / 4000)
        self.assertTrue(uri.startswith("data:image/png;base64,"))


class TestCalibrationValidation(unittest.TestCase):
    BAD_RECTS = [{"x1": 0, "y1": 0, "x2": 1367, "y2": 10}, {"x1": -1, "y1": 0, "x2": 10, "y2": 10},
                 {"x1": 0, "y1": 0, "x2": 10, "y2": 769}, {"x1": 5, "y1": 5, "x2": 6, "y2": 20},
                 {"x1": 0.5, "y1": 0, "x2": 10, "y2": 10}, {"x1": True, "y1": 0, "x2": 10, "y2": 10},
                 {"x1": "0", "y1": 0, "x2": 10, "y2": 10}, {"x1": 0, "y1": 0, "x2": 10},
                 {"x1": 0, "y1": 0, "x2": 10, "y2": 10, "z": 1}, {"x1": 9, "y1": 0, "x2": 3, "y2": 10}]
    BAD = [("calib.point", {"x": 1366, "y": 0}), ("calib.point", {"x": 0, "y": 768}), ("calib.point", {"x": -1, "y": 0}),
           ("calib.point", {"x": 1.0, "y": 0}), ("calib.point", {"x": 1}),
           ("calib.target", {"key": "nope"}), ("calib.target", {"key": None}), ("calib.target", {}),
           ("calib.monster", {"name": "nobody"}), ("calib.monster", {"name": 5}), ("calib.monster", {"name": "x" * 41}),
           ("calib.add_monster", {"name": "x" * 41}), ("calib.add_monster", {"name": "a\nb"}),
           ("calib.add_monster", {"name": None}),
           ("calib.settings", {}), ("calib.settings", {"colour": 1}), ("calib.settings", {"char_threshold": 1.5}),
           ("calib.settings", {"char_threshold": 0.4}), ("calib.settings", {"char_threshold": float("nan")}),
           ("calib.settings", {"interval": float("inf")}), ("calib.settings", {"interval": True}),
           ("calib.settings", {"interval": "1"}), ("calib.settings", {"method": "ccoeff"}),
           ("calib.settings", {"minimap_mode": "fixed"}), ("calib.apply", {"x": 1}), ("calib.save", {"now": True}),
           ("calib.open", {"frame": 1}), ("calib.undo", {"n": 1}), ("calib.close", {"x": 1})]

    def test_bad_arguments_are_rejected_and_change_nothing(self):
        prof = S.profile()
        h, sc, c, ctx, log = make(prof, frames=[S.scene()])
        h["calib.open"]({})
        fl = sc.calib.flow
        before = (fl.sel, fl.point, fl.target, fl.monster, dict(fl.settings), fl.profile)
        n = len(ctx.pushes)
        for a in self.BAD_RECTS:
            with self.subTest(a=a), self.assertRaises(Rejected):
                h["calib.rect"](a)
        for cmd, a in self.BAD:
            with self.subTest(cmd=cmd, a=a), self.assertRaises(Rejected):
                h[cmd](a)
        self.assertEqual((fl.sel, fl.point, fl.target, fl.monster, fl.settings), before[:5])
        self.assertIs(fl.profile, before[5]); self.assertEqual(fl.undo_stack, [])
        self.assertEqual(c.saved, []); self.assertEqual(len(ctx.pushes), n)    # nothing done, nothing sent
        self.assertEqual(log, [])                                             # and nothing asked

    def test_commands_need_an_open_calibration_and_a_frame(self):
        h, sc, c, ctx, _ = make(S.profile())                                  # not connected: no frame
        with self.assertRaises(Rejected):
            h["calib.apply"]({})
        with self.assertRaises(Rejected) as r:
            h["calib.open"]({})
        self.assertIn("Connect to the game first", str(r.exception))
        h, sc, c, ctx, _ = make(S.profile(), frames=[S.scene()], farming=True)
        with self.assertRaises(Rejected) as r:
            h["calib.open"]({})
        self.assertIn("stop farming", str(r.exception))
        h, sc, c, ctx, _ = make(S.profile(), frames=[S.scene()])
        c.calib_btn = SimpleNamespace(isEnabled=lambda: False)                # the developer window's own gate
        with self.assertRaises(Rejected):
            h["calib.open"]({})

    def test_a_question_answered_no_changes_nothing(self):
        prof, frame, *_ = scenario("safety")
        h, sc, c, ctx, log = make(prof, frames=[frame], answers=[False])
        h["calib.open"]({})
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        h["calib.target"]({"key": "char_left"}); h["calib.rect"]({"x1": hx, "y1": hy, "x2": hx + 15, "y2": hy + 15})
        h["calib.apply"]({})
        self.assertEqual(log[0][:2], ("ask", "Replace template?"))
        self.assertEqual(ctx.pushes[-1][1]["message"]["text"], "Cancelled - nothing changed.")
        self.assertIs(sc.calib.flow.profile, prof)

    def test_save_failures_are_reported_not_raised(self):
        prof, frame, *_ = scenario("scratch")
        # the setup's own save refuses (it shows its message): reported, the session stays open to retry
        h, sc, c, ctx, _ = make(prof, frames=[frame])
        h["calib.open"]({}); c.save_result = False
        self.assertEqual(h["calib.save"]({}), "save requested")
        self.assertTrue(ctx.pushes[-1][1]["message"]["error"]); self.assertIsNotNone(sc.calib)
        # an unexpected error inside the save: contained, reported, the handler returned normally
        h, sc, c, ctx, _ = make(prof, frames=[frame])
        h["calib.open"]({}); c.save_result = RuntimeError("disk")
        h["calib.save"]({})
        self.assertIn("save failed (RuntimeError)", ctx.pushes[-1][1]["message"]["text"])
        self.assertFalse(sc.calib.busy)
        # an impossible profile: the reason, nothing saved
        h, sc, c, ctx, _ = make(Profile(name="bad!name"), frames=[frame])
        h["calib.open"]({}); h["calib.save"]({})
        self.assertIn("profile name", ctx.pushes[-1][1]["message"]["text"]); self.assertEqual(c.saved, [])
        # farming started while calibrating: nothing saved
        h, sc, c, ctx, _ = make(prof, frames=[frame])
        h["calib.open"]({}); c.farming = True; h["calib.save"]({})
        self.assertIn("Stop farming", ctx.pushes[-1][1]["message"]["text"]); self.assertEqual(c.saved, [])

    def test_a_session_of_another_map_is_dropped(self):
        prof, frame, *_ = scenario("scratch")
        h, sc, c, ctx, _ = make(prof, frames=[frame])
        h["calib.open"]({})
        ctx.controller = FakeController(prof)                                 # Change map
        with self.assertRaises(Rejected) as r:
            h["calib.save"]({})
        self.assertIn("map changed", str(r.exception))
        self.assertIsNone(sc.calib); self.assertEqual(ctx.pushes[-1], ("calib", {"open": False}))
        self.assertEqual(c.saved, []); self.assertEqual(ctx.controller.saved, [])

    def test_close_discards_and_state_reports_closed(self):
        h, sc, c, ctx, _ = make(S.profile(), frames=[S.scene()])
        h["calib.open"]({}); h["calib.close"]({})
        self.assertIsNone(sc.calib); self.assertEqual(c.saved, [])
        h["calib.state"]({})
        self.assertEqual(ctx.pushes[-1], ("calib", {"open": False}))

    def test_a_refused_head_box_reaches_the_page_with_its_count(self):
        """0.1.3 W2a: the head check's refusal: its text and its numbers in the message, nothing asked or changed."""
        from tests.test_calibration_checks import tiled
        frame = tiled(S.sprite(7, 15, 15), 12)
        h, sc, c, ctx, log = make(Profile(name="fresh"), frames=[frame])
        h["calib.open"]({})
        h["calib.target"]({"key": "char_left"}); h["calib.rect"]({"x1": 100, "y1": 100, "x2": 115, "y2": 115})
        h["calib.apply"]({})
        m = ctx.state("calib")["message"]
        self.assertTrue(m["error"]); self.assertIn("looks like 11 other place(s)", m["text"])
        self.assertEqual(m["check"], {"kind": "head_alike", "places": 12, "max_places": 8})
        self.assertEqual(log, []); self.assertEqual(sc.calib.flow.profile.templates, {})


# ------------------------------------------------------------------------------------------ live check (0.1.3 W2a)
class LiveWorker:
    """The VisionWorker's surface calib.live reads (running, latest(), engine), on a REAL PerceptionEngine."""

    def __init__(self, engine):
        self.engine, self.running, self.result = engine, True, None

    def latest(self):
        return self.result

    def feed(self, img):
        from msbot.capture import _frame
        from msbot.observation import CaptureStatus
        o = self.engine.process(_frame(img, CaptureStatus.OK, "test"))
        self.result = SimpleNamespace(obs=o, image=img, annotated=None, fps=0.0)
        return o


LIVE_PAYLOAD = {"connected", "frame_id", "age_ms", "status", "player", "name", "name_dx_learned",
                "templates_current", "check"}


def live_setup():
    """A connected controller whose engine IS the worker's engine (as MainWindow.start wires them)."""
    from msbot.config import character_key
    from msbot.engine import PerceptionEngine
    from tests.test_name_tag import name_template
    prof = S.profile().with_template(character_key("name"), name_template())
    eng = PerceptionEngine(prof)
    w = LiveWorker(eng)
    h, sc, c, ctx, log = make(prof, worker=w)
    c.engine = eng
    return h, sc, c, ctx, w


def live_scene(facing):
    from tests.test_name_tag import scene as name_scene
    return name_scene((640, 400, facing))


class TestLiveCheck(unittest.TestCase):
    def test_refused_when_not_connected_and_nothing_sent(self):
        class Broken:                                                         # its state cannot even be read
            @property
            def running(self):
                raise RuntimeError("gone")
        h, sc, c, ctx, _ = make(S.profile())                                   # no worker
        for worker in (None, SimpleNamespace(running=False, latest=lambda: None), Broken()):
            c.worker = worker
            with self.subTest(worker=worker), self.assertRaises(Rejected) as r:
                h["calib.live"]({})
            self.assertIn("Connect to the game first", str(r.exception))
        with self.assertRaises(Rejected):
            h["calib.live_done"]({})
        self.assertEqual(ctx.pushes, [])
        ctx.controller = None                                                 # no map open
        with self.assertRaises(Rejected):
            h["calib.live"]({})

    def test_bad_arguments_are_refused(self):
        h, sc, c, ctx, w = live_setup()
        for a in ({"x": 1}, {"reset": "yes"}, {"reset": 1}):
            with self.subTest(a=a), self.assertRaises(Rejected):
                h["calib.live"](a)
        with self.assertRaises(Rejected):
            h["calib.live_done"]({"summary": "text"})                        # the page sends no text to the log
        self.assertEqual(ctx.pushes, [])

    def test_payload_counts_per_facing_and_learned_offsets(self):
        h, sc, c, ctx, w = live_setup()
        h["calib.live"]({})                                                   # connected, nothing computed yet
        p = ctx.pushes[-1]
        self.assertEqual((p[0], set(p[1])), ("calib_live", LIVE_PAYLOAD))
        self.assertIsNone(p[1]["player"]); self.assertIsNone(p[1]["frame_id"])
        for facing in ("left",) * 4 + ("right",) * 3:
            w.feed(live_scene(facing))
            h["calib.live"]({})
            h["calib.live"]({})                                               # the same frame twice: counted once
        out = ctx.pushes[-1][1]
        self.assertEqual(set(out), LIVE_PAYLOAD)
        self.assertTrue(out["connected"]); self.assertTrue(out["templates_current"])
        self.assertEqual(out["status"], "OK")
        self.assertEqual(set(out["player"]), {"facing", "x", "top", "feet_y", "confidence", "status"})
        self.assertEqual(out["player"]["facing"], "right")
        self.assertEqual(set(out["name"]), {"x", "y", "dx"})
        self.assertGreaterEqual(out["age_ms"], 0)
        # the first frame seen with these templates is not counted (it may come from before a hand-over)
        self.assertEqual(out["check"], {"frames": 6, "found_left": 3, "found_right": 3, "other": 0, "ambiguous": 0,
                                        "name_left": 3, "name_right": 3})
        self.assertEqual(out["name_dx_learned"], {"left": 0.5, "right": -0.5, "n_left": 4, "n_right": 3})
        h["calib.live"]({"reset": True})                                      # begin again
        self.assertEqual(ctx.pushes[-1][1]["check"]["frames"], 0)

    def test_learned_offsets_need_the_engines_three_values(self):
        h, sc, c, ctx, w = live_setup()
        for facing in ("left", "left", "right"):
            w.feed(live_scene(facing))
        h["calib.live"]({})
        self.assertEqual(ctx.pushes[-1][1]["name_dx_learned"], {"left": None, "right": None, "n_left": 2,
                                                                "n_right": 1})

    def test_done_writes_one_text_line(self):
        h, sc, c, ctx, w = live_setup()
        for facing in ("left",) * 4 + ("right",) * 3:
            w.feed(live_scene(facing)); h["calib.live"]({})
        with self.assertLogs("msbot.ui.calibration_commands", "INFO") as cm:
            self.assertEqual(h["calib.live_done"]({}), "live check recorded in the log")
        self.assertEqual(len(cm.records), 1)
        line = cm.records[0].getMessage()
        self.assertEqual(line, "CALIBRATION_LIVE_CHECK profile='test' frames=6 head_found_left=3 head_found_right=3 "
                               "other=0 ambiguous=0 name_found_left=3 name_found_right=3 name_dx_left=+0.5 (n=4) "
                               "name_dx_right=-0.5 (n=3) name_dx_asymmetry_l_minus_r=1.0")
        self.assertEqual(ctx.pushes[-1][0], "calib_live"); self.assertTrue(ctx.pushes[-1][1]["recorded"])
        with self.assertRaises(Rejected):
            h["calib.live_done"]({})                                          # recorded once; the counts began again

    def test_never_raises_on_odd_engine_state(self):
        h, sc, c, ctx, w = live_setup()
        w.feed(live_scene("left"))
        odd = [SimpleNamespace(running=True, engine=None, latest=lambda: 1 / 0),
               SimpleNamespace(running=True, engine=SimpleNamespace(), latest=lambda: object()),
               SimpleNamespace(running=True, engine=SimpleNamespace(_name_dx={"left": ["x"], "right": None},
                                                                    profile=None, _pending=None),
                               latest=lambda: w.result)]
        for worker in odd:
            c.worker = worker
            with self.subTest(worker=worker):
                self.assertEqual(h["calib.live"]({}), "live result sent")
                out = ctx.pushes[-1][1]
                self.assertEqual(set(out), LIVE_PAYLOAD)
                self.assertFalse(out["templates_current"])
                self.assertEqual(out["check"]["frames"], 0)

    def test_save_hands_the_new_templates_to_the_running_engine(self):
        """calib.save -> the controller's profile and engine.set_profile on the engine the worker runs: the next frame
        is processed with the saved templates. Frames from before the hand-over are never counted."""
        h, sc, c, ctx, w = live_setup()
        w.feed(live_scene("left")); h["calib.live"]({}); w.feed(live_scene("left")); h["calib.live"]({})
        self.assertEqual(ctx.pushes[-1][1]["check"]["frames"], 1)
        c.frames = [live_scene("left")]
        h["calib.open"]({})
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        h["calib.target"]({"key": "char_left"}); h["calib.rect"]({"x1": hx + 1, "y1": hy + 1, "x2": hx + 16,
                                                                    "y2": hy + 16})
        h["calib.apply"]({}); h["calib.save"]({})
        saved = c.saved[0]
        self.assertIs(c.engine, w.engine)
        self.assertIs(w.engine._pending, saved)                               # handed over at the next frame
        h["calib.live"]({})
        out = ctx.pushes[-1][1]
        self.assertFalse(out["templates_current"]); self.assertEqual(out["check"]["frames"], 0)   # a new check
        w.feed(live_scene("left"))
        self.assertIs(w.engine.profile, saved)
        h["calib.live"]({})
        out = ctx.pushes[-1][1]
        self.assertTrue(out["templates_current"]); self.assertEqual(out["check"]["frames"], 0)
        self.assertEqual(out["name_dx_learned"]["n_left"], 1)                 # learned again from the new head
        w.feed(live_scene("left")); h["calib.live"]({})
        self.assertEqual(ctx.pushes[-1][1]["check"], {"frames": 1, "found_left": 1, "found_right": 0, "other": 0,
                                                      "ambiguous": 0, "name_left": 1, "name_right": 0})

    def test_handlers_registered(self):
        h, *_ = make(S.profile())
        self.assertIn("calib.live", h); self.assertIn("calib.live_done", h)


class TestLiveCheckOnTheRealWindow(unittest.TestCase):
    """The save path on the REAL MainWindow (offscreen Qt, a looping synthetic source, its own VisionWorker thread;
    no game, no input): after calib.save the running worker's engine works with the saved templates."""

    def test_after_save_the_running_worker_uses_the_saved_templates(self):
        import shutil
        import tempfile
        import time
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from msbot.config import ConfigStore, character_key
        from msbot.ui.main_window import MainWindow
        from tests.test_foundation import Src
        from tests.test_name_tag import name_template

        class Loop(Src):                                                      # the same frame, again and again
            def __init__(self, image):
                super().__init__([]); self.image = image

            def grab(self):
                self.images = [self.image]
                return super().grab()
        app = QApplication.instance() or QApplication([])
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        store = ConfigStore(d)
        store.save_profile(S.profile().with_template(character_key("name"), name_template()))
        store.save_app({"window_title": "MapleStory", "active_profile": "test"})
        w = MainWindow(store, source_factory=lambda: Loop(live_scene("left")))

        def close():
            w.stop(); w.close(); w.deleteLater(); app.processEvents()
        self.addCleanup(close)

        def pump(cond, timeout=10):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                app.processEvents(); time.sleep(0.01)
                if cond():
                    return True
            return False
        w.start()
        self.assertTrue(pump(lambda: w.worker.latest() is not None))
        self.assertIs(w.worker.engine, w.engine)                              # MainWindow.start: one engine
        log = []
        ctx = Ctx(w, FakePrompts(log))
        h = CC.handlers(ctx, later=lambda fn: fn(), ticker=FakeTicker)
        h["calib.open"]({})
        hx, hy = 640 + S.HEAD[0], 400 + S.HEAD[1]
        h["calib.target"]({"key": "char_left"})
        h["calib.rect"]({"x1": hx + 1, "y1": hy + 1, "x2": hx + 16, "y2": hy + 16})
        h["calib.apply"]({}); h["calib.save"]({})
        self.assertEqual(ctx.state("calib").get("saved"), True, ctx.pushes[-1])
        new = w.profile.template(character_key("left"))
        self.assertEqual(new.shape, (15, 15, 3))

        def live():
            h["calib.live"]({})
            return ctx.pushes[-1][1]
        self.assertTrue(pump(lambda: live()["check"]["frames"] >= 3))
        out = live()
        self.assertTrue(out["templates_current"])
        self.assertIs(w.worker.engine.profile.template(character_key("left")), new)   # the saved template runs
        self.assertGreaterEqual(out["check"]["found_left"], 3)
        self.assertEqual(out["player"]["facing"], "left")
        self.assertTrue((store.load_profile("test")[0].template(character_key("left")) == new).all())   # and saved


# ------------------------------------------------------------------------------------------ Monster Wizard
def wizard_setup(answers=(), profile=None):
    from tests import test_monster_wizard as TMW
    rec = TMW.fight()
    state = {"k": 0, "t": 0.0}

    def latest():
        t, img, p = rec[min(state["k"], len(rec) - 1)]
        return SimpleNamespace(image=img, obs=SimpleNamespace(player=p, frame_id=state["k"], t=t))
    prof = S.profile()
    prof = profile or replace(prof, monsters=(), templates={k: v for k, v in prof.templates.items()
                                                            if k.startswith("character_")})
    worker = SimpleNamespace(running=True, latest=latest)
    h, sc, c, ctx, log = make(prof, worker=worker, answers=answers, clock=lambda: state["t"])
    return h, sc, c, ctx, log, rec, state, TMW


class TestWizardGolden(unittest.TestCase):
    def test_commands_reproduce_the_dialog_and_save_its_profile(self):
        """The pre-refactor wizard's scenario (box, record, analyse, decline / approve, save) through the commands:
        the same texts at every step and exactly the same saved profile. One real analysis (about a minute)."""
        h, sc, c, ctx, _, rec, state, TMW = wizard_setup()
        log = []
        h["monster.open"]({})
        self.assertEqual(c.farm.stopped, ["Monster Wizard opened"])          # the bot is idle while the user fights
        self.assertEqual(sc.ticker.ms, 200)
        st = lambda: ctx.state("monster")                                     # noqa: E731
        h["monster.picture"]({})
        log.append(("sel", st()["sel_info"], st()["can_continue"]))
        x, y = 470 - 25, 464 - TMW.SNAIL_H
        for b in ((x, y, x + 5, y + 5), (0, y - 2, 20, 466), (x - 2, y - 2, x + 40, 466)):
            h["monster.box"](dict(zip(("x1", "y1", "x2", "y2"), b)))
            log.append(("sel", st()["sel_info"], st()["can_continue"]))
        h["monster.name"]({"name": "pig"})
        log.append(("sel", st()["sel_info"], st()["can_continue"]))
        h["monster.next"]({}); h["monster.record"]({})
        for k in range(1, len(rec)):
            state["k"], state["t"] = k, k * 0.3
            if sc.wizard.flow.rec_t0 is None:
                break
            sc.wizard_tick()
            log.append(("rec", st()["rec_info"], st()["rec_value"], st()["step"]))
        h["monster.stop"]({})
        sc.wizard.flow.thread.join(); sc.wizard_tick()
        r = st()["review"]
        log.append(("page", st()["step"], r["title"], r["text"], r["question"], r["yes"], r["no"]))
        self.assertTrue(r["image"].startswith("data:image/png;base64,"))
        h["monster.reject"]({})
        r = st()["review"]
        log.append(("page", st()["step"], r["title"], r["text"], r["question"]))
        h["monster.approve"]({})
        while st()["step"] == 3:
            r = st()["review"]
            log.append(("page", st()["step"], r["title"], r["text"], r["question"], r["yes"], r["no"]))
            h["monster.reject"]({})
        log.append(("result", st()["step"], st()["result"]["text"], st()["result"]["ok"]))
        self.assertEqual(log_hash(log), GOLDEN["wizard"][0])
        h["monster.save"]({})
        self.assertEqual(len(c.saved), 1)
        self.assertEqual(digest(c.saved[0]), GOLDEN["wizard"][1])
        self.assertIsNone(sc.wizard); self.assertIsNone(sc.ticker)
        self.assertEqual(ctx.pushes[-1][1]["saved"], True)


def stub_result(flow, name="pig"):
    """A finished analysis without running one: two approved poses."""
    t = np.arange(10 * 10 * 3, dtype=np.uint8).reshape(10, 10, 3)
    flow.chosen = [SimpleNamespace(threshold=0.9, feet=21.6, template=t),
                   SimpleNamespace(threshold=0.85, feet=19.2, template=t[::-1].copy())]
    flow.ok, flow.name, flow.step = True, name, 4


class TestWizardCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_open_needs_the_running_capture_and_no_calibration(self):
        h, sc, c, ctx, _ = make(S.profile())
        with self.assertRaises(Rejected) as r:
            h["monster.open"]({})
        self.assertIn("Connect to the game first", str(r.exception)); self.assertEqual(c.farm.stopped, [])
        c.worker = SimpleNamespace(running=False, latest=lambda: None)
        with self.assertRaises(Rejected):
            h["monster.open"]({})
        h, sc, c, ctx, _ = make(S.profile(), frames=[S.scene()])
        c.worker = SimpleNamespace(running=True, latest=lambda: None)
        h["calib.open"]({})
        with self.assertRaises(Rejected):
            h["monster.open"]({})                                            # one screen at a time
        h["calib.close"]({}); h["monster.open"]({})
        with self.assertRaises(Rejected):
            h["calib.open"]({})

    def test_steps_are_checked(self):
        h, sc, c, ctx, log, *_ = wizard_setup()
        h["monster.open"]({})
        for cmd, a in (("monster.record", {}), ("monster.stop", {}), ("monster.approve", {}), ("monster.reject", {}),
                       ("monster.restart", {}), ("monster.save", {}), ("monster.back", {}), ("monster.next", {}),
                       ("monster.box", {"x1": 1, "y1": 1, "x2": 40, "y2": 40}), ("monster.picture", {"x": 1}),
                       ("monster.name", {"name": 3}), ("monster.name", {"name": "x" * 41})):
            with self.subTest(cmd=cmd), self.assertRaises(Rejected):
                h[cmd](a)                                                     # no picture, no box: step 1 only
        h["monster.picture"]({})
        for a in ({"x1": 0, "y1": 0, "x2": 1367, "y2": 40}, {"x1": 0, "y1": 0, "x2": 40}, {"x1": 0.0, "y1": 0,
                                                                                          "x2": 40, "y2": 40}):
            with self.subTest(a=a), self.assertRaises(Rejected):
                h["monster.box"](a)
        x, y = 470 - 25, 464 - 30
        h["monster.box"]({"x1": x - 2, "y1": y - 2, "x2": x + 40, "y2": 466})
        h["monster.name"]({"name": "bad!"})
        with self.assertRaises(Rejected):
            h["monster.next"]({})                                             # an invalid name: not yet
        h["monster.name"]({"name": "pig"}); h["monster.next"]({})
        with self.assertRaises(Rejected):
            h["monster.name"]({"name": "other"})                              # the name is fixed after step 1
        h["monster.record"]({})
        with self.assertRaises(Rejected):
            h["monster.back"]({})                                             # not while recording
        self.assertEqual(c.saved, [])

    def test_save_uses_the_dialogs_save_and_asks_before_replacing(self):
        from msbot.ui.monster_wizard import MonsterWizard
        prof = replace(S.profile(), monsters=S.profile().monsters + (MonsterConfig("pig", group="pig"),))
        # the dialog's save on the same inputs
        w = MonsterWizard(prof, lambda: None); self.addCleanup(w.deleteLater); w.timer.stop()
        stub_result(w.flow); w.confirm = lambda t, x: True; w.save()
        expected = digest(w.result_profile)
        # declined: nothing saved, the wizard stays open
        h, sc, c, ctx, log, *_ = wizard_setup(answers=[False], profile=prof)
        h["monster.open"]({}); stub_result(sc.wizard.flow)
        h["monster.save"]({})
        self.assertEqual(log, [("ask", "Replace monster?", "'pig' already exists. Replace it with the new pictures?")])
        self.assertEqual(c.saved, []); self.assertIsNotNone(sc.wizard)
        self.assertEqual(ctx.pushes[-1][1]["message"]["text"], "Not saved.")
        # accepted: exactly the dialog's profile
        sc.wizard.flow.confirm = lambda t, x: True
        h["monster.save"]({})
        self.assertEqual(digest(c.saved[0]), expected)
        p = c.saved[0]
        self.assertEqual([m.name for m in p.monsters if m.group == "pig"], ["pig", "pig_pose2"])
        self.assertTrue((p.template(monster_key("pig", "right")) == p.template(monster_key("pig", "left"))[:, ::-1]).all())

    def test_save_failure_is_reported_and_nothing_without_a_result(self):
        h, sc, c, ctx, *_ = wizard_setup()
        h["monster.open"]({}); sc.wizard.flow.step = 4
        with self.assertRaises(Rejected):
            h["monster.save"]({})                                             # the checks did not pass
        stub_result(sc.wizard.flow); c.save_result = OSError("disk full")
        h["monster.save"]({})
        self.assertIn("save failed (OSError)", ctx.pushes[-1][1]["message"]["text"])
        self.assertIsNotNone(sc.wizard)

    def test_close_and_map_change_stop_the_ticks(self):
        h, sc, c, ctx, *_ = wizard_setup()
        h["monster.open"]({}); t = sc.ticker
        h["monster.close"]({})
        self.assertIsNone(t.ms); self.assertIsNone(sc.wizard); self.assertEqual(c.saved, [])
        h["monster.open"]({}); t = sc.ticker
        ctx.controller = FakeController(c.profile)
        sc.wizard_tick()                                                      # the next tick notices it
        self.assertIsNone(t.ms); self.assertIsNone(sc.wizard)
        self.assertEqual(ctx.pushes[-1], ("monster", {"open": False}))

    def test_a_failing_tick_is_contained(self):
        h, sc, c, ctx, *_ = wizard_setup()
        h["monster.open"]({}); h["monster.picture"]({})
        sc.wizard.flow.tick = lambda: 1 / 0
        sc.wizard_tick()
        self.assertIn("ZeroDivisionError", ctx.pushes[-1][1]["message"]["text"])


if __name__ == "__main__":
    unittest.main()
