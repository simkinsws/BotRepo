"""Keyboard Mapping C-7, the import picture sources (contract C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KM_IMPORT_C7_CONTRACT.md;
spec revision 3.3 sections 9.1, 9.2, 9.4; owner Option A, D-3 (b)): keys.capture / keys.import_file / keys.import_drop
through the REAL CommandBridge and the shell's ExtensionContext, with fakes for the frame source, the controller, the
prompt presenter and the dialog runner (no window, no game, no input). The real Qt dialog's kind and owner are checked in
an offscreen subprocess that ends WITHOUT destroying it (Qt's widget dialog writes its own settings to the user's
QtProject settings when destroyed). The page side (webui) is tested on its own branch."""
import base64
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import cv2
import numpy as np

from msbot import release
from msbot.ui import command_bridge as CB
from msbot.ui import keys_commands as KC
from msbot.ui import prompts as P
from msbot.ui.shell import host as H

ROOT = Path(__file__).resolve().parents[1]
SECRET = "geheimTOKEN"                                     # a file-name part that must never reach a log


def enc(ext, img, *params):
    ok, buf = cv2.imencode(ext, img, list(params))
    assert ok
    return buf.tobytes()


def noise(h, w, seed=1):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


def flat(h, w, v=90):
    return np.full((h, w, 3), v, np.uint8)


def png_header(w, h, tail=b"\0" * 64):
    """A PNG signature and IHDR claiming w x h, then junk (enough to parse the header, never a valid picture)."""
    return KC.PNG_MAGIC + (13).to_bytes(4, "big") + b"IHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") \
        + b"\x08\x02\x00\x00\x00" + b"\0" * 4 + tail


def segment(marker, payload):
    return b"\xff" + bytes([marker]) + (len(payload) + 2).to_bytes(2, "big") + payload


def sof_payload(w, h):
    return b"\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"


def after_soi(jpg, *segments):
    return jpg[:2] + b"".join(segments) + jpg[2:]


def top_down(bmp):
    """A bottom-up 24-bit BMP rewritten top-down: the height negated and the rows reversed."""
    off = int.from_bytes(bmp[10:14], "little")
    w, h = int.from_bytes(bmp[18:22], "little", signed=True), int.from_bytes(bmp[22:26], "little", signed=True)
    stride = (w * 3 + 3) // 4 * 4
    rows = [bmp[off + i * stride:off + (i + 1) * stride] for i in range(h)]
    return bmp[:22] + (-h).to_bytes(4, "little", signed=True) + bmp[26:off] + b"".join(reversed(rows))


def uri_image(uri):
    head, data = uri.split(",", 1)
    return head, cv2.imdecode(np.frombuffer(base64.b64decode(data), np.uint8), cv2.IMREAD_COLOR)


class Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@contextmanager
def every_log_record():
    """Every record of every logger (root at DEBUG) while the block runs."""
    h, root, ms = Records(), logging.getLogger(), logging.getLogger("msbot")
    old = root.level, ms.level
    root.addHandler(h); root.setLevel(logging.DEBUG); ms.setLevel(logging.DEBUG)
    try:
        yield h.records
    finally:
        root.removeHandler(h); root.setLevel(old[0]); ms.setLevel(old[1])


def record_text(r):
    exc = logging.Formatter().formatException(r.exc_info) if r.exc_info else ""
    return " ".join([r.getMessage(), exc, r.exc_text or "", r.stack_info or ""])


class FakeWorker:
    def __init__(self):
        self.r = None

    def latest(self):
        return self.r


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="msbot_c7_")); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "data"; (self.root / "character").mkdir(parents=True)
        self.pics = self.tmp / "Bilder \u00fc \u753b\u50cf"; self.pics.mkdir()            # a non-ASCII folder
        self.now, self.worker = [1000.0], FakeWorker()
        self.c = NS(store=NS(root=self.root), farm=NS(loop=None, estop=NS(latched=False)),
                    settings_model=NS(mode="practice"), worker=self.worker, map_id=None)
        self.pushed, self.replies, self.later = [], [], []
        self.shell = NS(map=NS(classic=self.c), push=lambda ch, p: self.pushed.append((ch, p)),
                        later=lambda ms, fn: self.later.append((ms, fn)))
        self.ctx = H.ExtensionContext(self.shell)
        self.presenter = NS(pending=None)
        p = mock.patch.object(P, "_active", self.presenter); p.start(); self.addCleanup(p.stop)
        hs = KC.handlers(self.ctx)
        self.k = hs["keys.capture"].__self__
        self.k.clock = lambda: self.now[0]
        self.k.run_dialog = self.fake_dialog
        self.dialog_calls, self.answer, self.during = [], None, None
        self.t = [0.0]
        self.b = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0], prompts=self.presenter,
                                  shell=NS(farm_blocked=lambda: H.farm_block_reason([self.k], self.c)))
        self.b.extend("keys", hs, any_phase=KC.ANY_PHASE)
        self.b.attach(NS(app=NS(), classic=self.c), None)

    # ------------------------------------------------------------------ helpers
    def fake_dialog(self, parent):
        self.dialog_calls.append(parent)
        if self.during is not None:
            self.during()
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def cmd(self, name, a=None, rid=1):
        self.t[0] += 0.2                                   # the bridge allows 10 commands per second
        self.b.handle(json.dumps({"id": rid, "cmd": name, "args": {} if a is None else a}))
        return self.replies[-1]

    def run_later(self):
        """Run what ctx.later queued for "after the reply" (0 ms); the 10-minute timers stay queued."""
        now = [fn for ms, fn in self.later if ms == 0]
        self.later = [(ms, fn) for ms, fn in self.later if ms != 0]
        for fn in now:
            fn()

    def imports(self):
        return [p for ch, p in self.pushed if ch == KC.IMPORT_CHANNEL]

    def frame(self, age=0.1, img=None):
        img = noise(600, 800) if img is None else img
        self.worker.r = NS(image=img, obs=NS(t=self.now[0] - age))
        return img

    def file(self, data, name=f"key settings {SECRET} \u00e4.png"):
        p = self.pics / name
        p.write_bytes(data)
        return str(p)

    def import_file(self, path, rid=5):
        """keys.import_file through the bridge, the fake dialog returning `path`; -> (reply, the last push)."""
        self.answer = path
        r = self.cmd("keys.import_file", rid=rid)
        self.run_later()
        return r, (self.imports()[-1] if self.imports() else None)

    def running(self, on=True):
        self.c.farm.loop = NS(snapshot=lambda: NS(running=True)) if on else None


# ------------------------------------------------------------------------------------------------ the commands
class TestCommands(_Base):
    def test_arguments_exactly_none(self):
        for name in ("keys.capture", "keys.import_file", "keys.import_drop"):
            r = self.cmd(name, {"x": 1})
            self.assertEqual((r["ok"], r["detail"]), (False, "expected no arguments"), name)
        self.assertEqual((self.pushed, self.later, self.dialog_calls), ([], [], []))
        self.assertIsNone(self.k.dialog); self.assertIsNone(self.k.farm_start_blocked())

    def test_an_open_map_is_needed(self):
        self.b.detach()
        for name in ("keys.capture", "keys.import_file"):
            self.assertEqual(self.cmd(name)["detail"], "open a map first", name)
        self.assertEqual(self.pushed, [])


class TestDropInAnyState(_Base):
    """Lead decision (C-7): keys.import_drop {} - and ONLY it - is accepted with no map open and while a prompt is open
    (command_bridge.DROP_ANY_STATE); it only drops the held picture and pushes "cleared" (reason "dropped")."""
    OTHERS = ("keys.catalog", "keys.state", "keys.save", "keys.capture", "keys.import_file")

    def hold(self):
        self.frame()
        self.assertTrue(self.cmd("keys.capture")["ok"])
        self.assertIsNotNone(self.k.picture)

    def test_the_exemption_is_one_named_command(self):
        self.assertEqual(CB.DROP_ANY_STATE, ("keys.import_drop",))
        self.assertNotIn("keys.import_drop", CB.MODAL_OK); self.assertNotIn("keys.import_drop", CB.PHASELESS)
        self.assertNotIn("keys.import_drop", self.b.phaseless)

    def test_accepted_with_no_map_open(self):
        self.hold()
        self.b.detach()                                                        # e.g. the account screen shows
        r = self.cmd("keys.import_drop", rid=21)
        self.assertEqual((r["id"], r["ok"], r["detail"]), (21, True, "picture dropped"))
        self.assertIsNone(self.k.picture)
        self.assertEqual(self.imports()[-1], {"kind": "cleared", "seq": 2, "reason": "dropped"})
        self.assertEqual(self.b.audit[-1], ("keys.import_drop", True, "picture dropped"))   # audited as before
        for name in self.OTHERS:
            self.assertEqual(self.cmd(name)["detail"], "open a map first", name)
        for bad in ({"x": 1}, {"reason": "dropped"}):                          # any argument: the normal rules
            self.assertEqual(self.cmd("keys.import_drop", bad)["detail"], "open a map first")
        self.assertEqual(len(self.imports()), 2)

    def test_accepted_while_a_prompt_is_open(self):
        self.hold()
        self.presenter.pending = object()
        r = self.cmd("keys.import_drop", rid=22)
        self.assertEqual((r["ok"], r["detail"]), (True, "picture dropped"))
        self.assertIsNone(self.k.picture)
        self.assertEqual(self.imports()[-1]["reason"], "dropped")
        for name in self.OTHERS:
            self.assertEqual(self.cmd(name)["detail"], "a question is open - answer it first", name)
        for bad in ({"x": 1}, {"": None}):
            self.assertEqual(self.cmd("keys.import_drop", bad)["detail"], "a question is open - answer it first")
        self.b.detach()                                                        # both at once
        self.assertTrue(self.cmd("keys.import_drop")["ok"])

    def test_any_argument_is_refused_with_a_map_open(self):
        self.hold()
        for bad in ({"x": 1}, {"reason": "map"}, {"all": True}):
            r = self.cmd("keys.import_drop", bad)
            self.assertEqual((r["ok"], r["detail"]), (False, "expected no arguments"))
        self.assertIsNotNone(self.k.picture)                                   # nothing dropped
        self.assertEqual(len(self.imports()), 1)

    def test_the_other_bridge_checks_still_apply(self):
        self.b.detach()
        self.b.handle(json.dumps({"id": 1, "cmd": "keys.import_drop", "args": {}, "x": "y" * 2001}))
        self.assertEqual(self.replies[-1]["detail"], "too long")
        bare = CB.CommandBridge(None, None, self.replies.append, clock=lambda: self.t[0])   # no keys extension
        bare.handle(json.dumps({"id": 2, "cmd": "keys.import_drop", "args": {}}))
        self.assertEqual(self.replies[-1]["detail"], "command not allowed: keys.import_drop")
        self.assertEqual(self.imports(), [])


class TestCapture(_Base):
    def test_a_copy_of_the_current_picture_is_held_and_its_display_copy_pushed(self):
        img = self.frame(age=0.5)
        r = self.cmd("keys.capture")
        self.assertEqual((r["ok"], r["detail"]), (True, "picture taken"))
        (p,) = self.imports()
        self.assertEqual({k: p[k] for k in ("kind", "seq", "source", "width", "height", "notice")},
                         {"kind": "picture", "seq": 1, "source": "game", "width": 800, "height": 600,
                          "notice": KC.NOTICE})
        self.assertRegex(p["label"], r"^Game window, \d\d:\d\d:\d\d$")
        head, shown = uri_image(p["image"])
        self.assertEqual(head, "data:image/png;base64"); self.assertEqual(shown.shape, (600, 800, 3))
        self.assertTrue(np.array_equal(shown, img))
        self.assertIsNot(self.k.picture, img); self.assertFalse(np.shares_memory(self.k.picture, img))   # a COPY
        img[:] = 0
        self.assertTrue(np.array_equal(self.k.picture, shown))                 # the bot's frame changing does nothing
        self.assertEqual([ms for ms, _ in self.later], [KC.HOLD_MS])            # the 10-minute clear
        self.assertNotIn("base64", r["detail"])

    def test_refusals(self):
        cases = [("no worker", lambda: setattr(self.c, "worker", None), KC.NO_PICTURE),
                 ("no frame yet", lambda: None, KC.NO_PICTURE),
                 ("capture failed", lambda: setattr(self.worker, "r", NS(image=None, obs=NS(t=self.now[0]))),
                  KC.NO_PICTURE),
                 ("too old", lambda: self.frame(age=1.01), KC.NO_PICTURE),
                 ("not a colour frame", lambda: self.frame(img=np.zeros((600, 800), np.uint8)), KC.NO_PICTURE),
                 ("no time", lambda: setattr(self.worker, "r", NS(image=noise(600, 800), obs=NS(t=None))),
                  KC.NO_PICTURE),
                 ("a run is active", lambda: (self.frame(), self.running()), KC.RUNNING)]
        for what, prepare, why in cases:
            with self.subTest(what):
                self.c.worker, self.worker.r = self.worker, None
                self.running(False)
                prepare()
                r = self.cmd("keys.capture")
                self.assertEqual((r["ok"], r["detail"]), (False, why))
        self.assertEqual((self.imports(), self.k.picture), ([], None))
        self.running(False)
        self.presenter.pending = object()                                     # the bridge's open-prompt rule
        self.frame()
        self.assertEqual(self.cmd("keys.capture")["detail"], "a question is open - answer it first")
        self.presenter.pending = None
        self.frame(age=1.0)                                                    # at most 1.0 s old
        self.assertTrue(self.cmd("keys.capture")["ok"])

    def test_a_failed_push_holds_nothing(self):
        self.frame()

        def push(ch, p):
            raise ValueError("page gone")
        self.shell.push = push
        r = self.cmd("keys.capture")
        self.assertEqual((r["ok"], r["detail"]), (False, KC.UNREADABLE))
        self.assertIsNone(self.k.picture); self.assertEqual(self.later, [])


# ------------------------------------------------------------------------------------------------ the file dialog
class TestImportFile(_Base):
    def test_the_dialog_opens_after_the_reply_and_the_file_is_held(self):
        img = noise(480, 640)
        path = self.file(enc(".png", img))
        self.answer = path
        r = self.cmd("keys.import_file")
        self.assertEqual((r["ok"], r["detail"]), (True, "the file dialog will open"))
        self.assertEqual(self.dialog_calls, [])                                 # not before the reply
        self.assertEqual(self.k.farm_start_blocked(), KC.DIALOG_BLOCK)          # asked for: a farm start is refused
        self.run_later()
        self.assertEqual(self.dialog_calls, [self.shell])                       # owned by the shell window
        (p,) = self.imports()
        self.assertEqual({k: p[k] for k in ("kind", "source", "label", "width", "height", "notice")},
                         {"kind": "picture", "source": "file", "label": "Screenshot file, 640 x 480", "width": 640,
                          "height": 480, "notice": KC.NOTICE})
        self.assertTrue(np.array_equal(uri_image(p["image"])[1], img))
        self.assertTrue(np.array_equal(self.k.picture, img))                     # the non-ASCII path was read
        self.assertIsNone(self.k.farm_start_blocked())
        self.assertNotIn(SECRET, json.dumps(p))

    def test_closed_without_a_file(self):
        r, p = self.import_file(None)
        self.assertTrue(r["ok"])
        self.assertEqual(p, {"kind": "cancelled", "seq": 1})
        self.assertIsNone(self.k.picture); self.assertIsNone(self.k.farm_start_blocked())

    def test_refused_at_the_request(self):
        self.running()
        self.assertEqual(self.cmd("keys.import_file")["detail"], KC.RUNNING)
        self.running(False)
        self.presenter.pending = object()
        self.assertEqual(self.cmd("keys.import_file")["detail"], "a question is open - answer it first")  # the bridge
        with self.assertRaises(CB.Rejected) as e:                               # the handler's own check
            self.k.keys_import_file({})
        self.assertEqual(str(e.exception), KC.PROMPT_OPEN)
        self.presenter.pending = None
        self.assertTrue(self.cmd("keys.import_file")["ok"])
        self.assertEqual(self.cmd("keys.import_file")["detail"], KC.DIALOG_OPEN)   # asked for, not open yet
        self.assertEqual((self.dialog_calls, self.imports()), ([], []))
        self.assertEqual(len([ms for ms, _ in self.later if ms == 0]), 1)       # one dialog only

    def test_a_second_request_while_the_dialog_is_open(self):
        seen = []
        self.during = lambda: seen.append(self.cmd("keys.import_file", rid=9))
        self.import_file(None)
        self.assertEqual([(r["id"], r["ok"], r["detail"]) for r in seen], [(9, False, KC.DIALOG_OPEN)])
        self.assertEqual(len(self.dialog_calls), 1)

    def test_refused_when_the_dialog_opens(self):
        for prepare, why in ((lambda: self.running(), KC.RUNNING),
                             (lambda: setattr(self.presenter, "pending", object()), KC.PROMPT_OPEN)):
            self.running(False); self.presenter.pending = None
            self.answer = self.file(enc(".png", noise(480, 640)))
            self.assertTrue(self.cmd("keys.import_file")["ok"])
            prepare()                                                           # between the reply and the dialog
            self.run_later()
            self.assertEqual(self.imports()[-1], {"kind": "refused", "seq": self.k.import_seq, "source": "file",
                                                  "error": why})
            self.assertEqual(self.dialog_calls, [])                              # it never opened
            self.assertIsNone(self.k.farm_start_blocked())
        self.assertIsNone(self.k.picture)

    def test_refused_when_the_dialog_returns_and_the_file_is_never_read(self):
        missing = str(self.pics / "missing.png")                               # read -> "could not be read"
        for prepare, why in ((lambda: self.running(), KC.RUNNING),
                             (lambda: setattr(self.presenter, "pending", object()), KC.PROMPT_OPEN)):
            self.running(False); self.presenter.pending = None
            self.during = prepare                                              # while the dialog is open
            r, p = self.import_file(missing)
            self.assertTrue(r["ok"])
            self.assertEqual((p["kind"], p["error"]), ("refused", why))
        self.assertIsNone(self.k.picture)

    def test_the_farm_start_is_refused_while_the_dialog_is_asked_for_or_open(self):
        seen = []

        def during():
            seen.append(self.k.farm_start_blocked())
            seen.append(H.farm_block_reason([self.k], self.c))
            seen.append(self.cmd("farm.start", rid=30)["detail"])                # the bridge, through shell.farm_blocked
        self.during = during
        self.answer = None
        self.assertTrue(self.cmd("keys.import_file")["ok"])
        self.assertEqual(self.cmd("farm.start", rid=29)["detail"], KC.DIALOG_BLOCK)   # asked for, before it opens
        self.run_later()
        self.assertEqual(seen, [KC.DIALOG_BLOCK] * 3)
        self.assertIsNone(self.k.farm_start_blocked()); self.assertIsNone(H.farm_block_reason([self.k], self.c))

    def test_a_failing_dialog_releases_the_block_and_logs_no_path(self):
        path = self.file(enc(".png", noise(480, 640)))
        self.answer = RuntimeError(f"cannot open {path}")                     # the runner itself fails
        with every_log_record() as records:
            r = self.cmd("keys.import_file")
            self.run_later()
        p = self.imports()[-1]
        self.assertTrue(r["ok"])
        self.assertEqual((p["kind"], p["error"]), ("refused", KC.UNREADABLE))
        self.assertIsNone(self.k.farm_start_blocked())
        text = " ".join(record_text(x) for x in records)
        self.assertIn("RuntimeError", text); self.assertNotIn(SECRET, text); self.assertNotIn(str(self.tmp), text)

    def test_a_drop_or_a_map_change_while_the_dialog_is_open_abandons_it(self):
        path = self.file(enc(".png", noise(480, 640)))
        for what, act in (("drop", lambda: self.assertTrue(self.cmd("keys.import_drop", rid=12)["ok"])),
                          ("map", self.k.map_closed)):
            with self.subTest(what):
                self.during = act
                self.pushed.clear()
                self.import_file(path)                                         # the user chose a file anyway
                kinds = [p["kind"] for p in self.imports()]
                self.assertEqual(kinds, ["cleared", "cancelled"] if what == "drop" else ["cancelled"])
                self.assertIsNone(self.k.picture)
                self.assertIsNone(self.k.farm_start_blocked())

    def test_the_reading_limits_through_the_command(self):
        too_big = self.pics / "big.png"
        with open(too_big, "wb") as f:                                         # 20 MB + 1 byte
            f.write(KC.PNG_MAGIC); f.seek(KC.MAX_FILE_BYTES); f.write(b"\0")
        exact = self.pics / "exact.png"
        with open(exact, "wb") as f:                                           # exactly 20 MB: read, then refused
            f.write(png_header(640, 480)); f.seek(KC.MAX_FILE_BYTES - 1); f.write(b"\0")
        cases = [(str(too_big), KC.TOO_LARGE), (str(exact), KC.UNREADABLE),
                 (self.file(b"GIF89a" + b"\0" * 100, "x.gif"), KC.NOT_PICTURE),
                 (self.file(b"", "empty.png"), KC.NOT_PICTURE),
                 (self.file(enc(".png", noise(300, 399)), "narrow.png"), KC.BAD_SIZE),
                 (self.file(enc(".png", noise(299, 400)), "low.png"), KC.BAD_SIZE),
                 (self.file(png_header(4097, 300), "wide.png"), KC.BAD_SIZE),
                 (self.file(png_header(640, 480), "junk.png"), KC.UNREADABLE),
                 (str(self.pics), KC.UNREADABLE), (str(self.pics / "missing.png"), KC.UNREADABLE)]
        for path, why in cases:
            with self.subTest(Path(path).name):
                p = self.import_file(path)[1]
                self.assertEqual((p["kind"], p.get("error")), ("refused", why))
        self.assertIsNone(self.k.picture)
        p = self.import_file(self.file(enc(".png", noise(300, 400)), "smallest.png"))[1]
        self.assertEqual((p["kind"], p["width"], p["height"]), ("picture", 400, 300))


# ------------------------------------------------------------------------------------------------ reading
class TestReading(unittest.TestCase):
    def test_magic_bytes(self):
        for data in (b"", b"GIF89a" + b"\0" * 40, b"hello world" * 10, b"\x89PNG\r\n\x1a", b"\xff\xd8", b"B"):
            with self.assertRaises(KC.PictureRefused) as e:
                KC.decode_picture(data)
            self.assertEqual(str(e.exception), KC.NOT_PICTURE, data[:8])
        for data in (KC.PNG_MAGIC + b"\0" * 30, KC.PNG_MAGIC + (13).to_bytes(4, "big") + b"IDAT" + b"\0" * 20,
                     b"\xff\xd8\xff\xd9", b"BM" + b"\0" * 10):
            with self.assertRaises(KC.PictureRefused) as e:                    # a header that cannot be parsed
                KC.decode_picture(data)
            self.assertEqual(str(e.exception), KC.UNREADABLE, data[:12])

    def test_the_dimension_limits_come_before_decoding(self):
        with mock.patch.object(cv2, "imdecode", side_effect=AssertionError("decoded")) as dec:
            for w, h in ((399, 300), (400, 299), (4097, 300), (400, 4097), (0, 0), (2 ** 31, 480)):
                with self.assertRaises(KC.PictureRefused) as e:
                    KC.decode_picture(png_header(w, h))
                self.assertEqual(str(e.exception), KC.BAD_SIZE, (w, h))
            with self.assertRaises(KC.PictureRefused) as e:
                KC.decode_picture(b"\0" * (KC.MAX_FILE_BYTES + 1))
            self.assertEqual(str(e.exception), KC.TOO_LARGE)
        self.assertFalse(dec.called)
        for w, h in ((400, 300), (4096, 4096)):                                 # the bounds themselves are allowed
            self.assertEqual(KC.decode_picture(enc(".png", flat(h, w))).shape, (h, w, 3))

    def test_png_jpeg_and_bmp(self):
        img = noise(480, 640)
        for ext in (".png", ".jpg", ".bmp"):
            data = enc(ext, img)
            self.assertEqual(KC.header_size(data)[1:], (640, 480), ext)
            self.assertEqual(KC.decode_picture(data).shape, (480, 640, 3), ext)

    def test_a_jpeg_with_misleading_frame_headers(self):
        """The segments are walked: bytes that look like a SOF inside an APP1, a COM or a DHT segment are skipped."""
        jpg = enc(".jpg", noise(480, 640))
        fake_small = segment(0xE1, b"Exif\0\0" + segment(0xC0, sof_payload(16, 16)))
        fake_huge = segment(0xFE, segment(0xC2, sof_payload(9000, 9000)))
        for data in (after_soi(jpg, fake_small), after_soi(jpg, fake_huge), after_soi(jpg, fake_small, fake_huge)):
            self.assertEqual(KC.header_size(data), ("jpeg", 640, 480))
            self.assertEqual(KC.decode_picture(data).shape, (480, 640, 3))      # decodes at the header's size
        sos = segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
        for marker in (0xC4, 0xC8, 0xCC):                                       # DHT, JPG, DAC are not frame headers
            data = b"\xff\xd8" + segment(marker, sof_payload(16, 16)) + b"\xff\xff" + segment(0xC0, sof_payload(
                640, 480)) + sos
            self.assertEqual(KC.header_size(data), ("jpeg", 640, 480), hex(marker))
        for data in (b"\xff\xd8" + sos + segment(0xC0, sof_payload(640, 480)),    # SOS before any frame header
                     b"\xff\xd8\xff\xe0\x10\x00abc",                             # a length past the end
                     b"\xff\xd8\xff\xc0\x00\x05\x08\x01\xe0",                    # a SOF too short
                     b"\xff\xd8\xff\x00\xff\xc0" + sof_payload(640, 480)):       # not a marker
            with self.assertRaises(KC.PictureRefused) as e:
                KC.header_size(data)
            self.assertEqual(str(e.exception), KC.UNREADABLE, data[:12])

    def test_a_top_down_bmp(self):
        img = noise(480, 640)
        bmp = enc(".bmp", img)
        down = top_down(bmp)
        self.assertLess(int.from_bytes(down[22:26], "little", signed=True), 0)
        self.assertEqual(KC.header_size(down), ("bmp", 640, 480))              # abs(height)
        self.assertTrue(np.array_equal(KC.decode_picture(down), img))
        self.assertTrue(np.array_equal(KC.decode_picture(bmp), img))
        core = b"BM" + b"\0" * 12 + (12).to_bytes(4, "little") + (640).to_bytes(2, "little") \
            + (480).to_bytes(2, "little") + b"\0" * 8
        self.assertEqual(KC.header_size(core), ("bmp", 640, 480))               # the OS/2 core header
        for bad in (bmp[:18] + (-640).to_bytes(4, "little", signed=True) + bmp[22:],     # a negative width
                    bmp[:14] + (200).to_bytes(4, "little") + bmp[18:]):                 # an unknown header size
            with self.assertRaises(KC.PictureRefused) as e:
                KC.header_size(bad)
            self.assertEqual(str(e.exception), KC.UNREADABLE)

    def test_the_decoded_size_must_equal_the_header(self):
        data = enc(".png", noise(480, 640))
        for decoded in (np.zeros((480, 641, 3), np.uint8), np.zeros((481, 640, 3), np.uint8),
                        np.zeros((480, 640), np.uint8), None):
            with mock.patch.object(cv2, "imdecode", return_value=decoded):
                with self.assertRaises(KC.PictureRefused) as e:
                    KC.decode_picture(data)
            self.assertEqual(str(e.exception), KC.UNREADABLE)
        with mock.patch.object(cv2, "imdecode", side_effect=cv2.error("bad")):
            with self.assertRaises(KC.PictureRefused) as e:
                KC.decode_picture(data)
        self.assertEqual((str(e.exception), e.exception.cause), (KC.UNREADABLE, "cv2.error"))
        self.assertIsNone(e.exception.__context__)                              # nothing chained

    def test_only_a_regular_file_is_read(self):
        """Review M2: the open handle's fstat decides before any read - a device, a pipe or a directory is refused, and
        a file larger than the limit is refused by its size without reading it."""
        f = Path(tempfile.mkdtemp(prefix="msbot_c7_read_")) / f"{SECRET}.png"
        self.addCleanup(shutil.rmtree, f.parent, True)
        f.write_bytes(enc(".png", noise(480, 640)))
        real, reads, opened = os.fstat, [], open

        class Handle:                                                             # counts the reads of the handle
            def __init__(self, h):
                self.h = h

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.h.close()

            def fileno(self):
                return self.h.fileno()

            def read(self, *a):
                reads.append(a)
                return self.h.read(*a)

        counting_open = lambda *a, **k: Handle(opened(*a, **k))                  # noqa: E731

        for mode, size, want in ((0o020000, 0, KC.UNREADABLE), (0o010000, 0, KC.UNREADABLE),       # char device, pipe
                                 (0o040000, 0, KC.UNREADABLE), (0o100644, KC.MAX_FILE_BYTES + 1, KC.TOO_LARGE)):
            reads.clear()
            fake = lambda fd, m=mode, n=size: os.stat_result((m,) + tuple(real(fd))[1:6] + (n,) + tuple(real(fd))[7:])
            with mock.patch.object(KC.os, "fstat", side_effect=fake), mock.patch("builtins.open", counting_open):
                with self.assertRaises(KC.PictureRefused) as e:
                    KC.read_file(str(f))
            self.assertEqual(str(e.exception), want, oct(mode))
            self.assertEqual(reads, [], oct(mode))                                # nothing was read
            self.assertIsNone(e.exception.__context__)
            self.assertNotIn(SECRET, e.exception.log_text())
        self.assertEqual(e.exception.size, KC.MAX_FILE_BYTES + 1)
        self.assertEqual(KC.read_file(str(f))[0].shape, (480, 640, 3))            # a regular file within the limit
        big = f.with_name("big.png")
        big.write_bytes(enc(".png", noise(480, 640)) + b"\0" * (KC.MAX_FILE_BYTES + 1))
        with self.assertRaises(KC.PictureRefused) as e:                           # by the real size, early
            KC.read_file(str(big))
        self.assertEqual((str(e.exception), e.exception.size), (KC.TOO_LARGE, big.stat().st_size))

    def test_an_os_error_keeps_only_its_type(self):
        with self.assertRaises(KC.PictureRefused) as e:
            KC.read_file(str(Path(tempfile.gettempdir()) / f"no_such_{SECRET}.png"))
        self.assertEqual((str(e.exception), e.exception.cause), (KC.UNREADABLE, "FileNotFoundError"))
        self.assertIsNone(e.exception.__context__); self.assertIsNone(e.exception.__cause__)
        self.assertNotIn(SECRET, e.exception.log_text())


class TestDisplayCopy(unittest.TestCase):
    def test_fit_within_1280_x_960_never_upscaled(self):
        for (w, h), want in (((4096, 3072), (1280, 960)), ((3000, 1000), (1280, 427)), ((800, 2000), (384, 960)),
                             ((4096, 300), (1280, 94)), ((1280, 960), (1280, 960)), ((640, 480), (640, 480)),
                             ((400, 300), (400, 300)), ((1366, 768), (1280, 720))):
            head, img = uri_image(KC.display_copy(flat(h, w)))
            self.assertEqual((img.shape[1], img.shape[0]), want, (w, h))
            self.assertEqual(head, "data:image/png;base64")

    def test_jpeg_90_when_the_png_text_is_too_long(self):
        uri = KC.display_copy(noise(960, 1280))                                 # PNG of noise: > 3,000,000 chars
        self.assertGreater(len(base64.b64encode(enc(".png", noise(960, 1280)))), KC.B64_MAX)
        head, img = uri_image(uri)
        self.assertEqual((head, img.shape), ("data:image/jpeg;base64", (960, 1280, 3)))
        self.assertEqual(KC.JPEG_QUALITY, 90)


# ------------------------------------------------------------------------------------------------ the clears
class TestClears(_Base):
    def test_ten_minutes_after_it_was_taken(self):
        self.frame()
        self.assertTrue(self.cmd("keys.capture")["ok"])
        ((ms, fn),) = self.later
        self.assertEqual(ms, 10 * 60 * 1000)
        fn()
        self.assertEqual(self.imports()[-1], {"kind": "cleared", "seq": 2, "reason": "timeout"})
        self.assertIsNone(self.k.picture)

    def test_an_older_pictures_timer_does_nothing(self):
        self.frame(); self.cmd("keys.capture")
        self.frame(); self.cmd("keys.capture")                                  # replaces the first
        (_, first), (_, second) = self.later
        first()
        self.assertEqual([p["kind"] for p in self.imports()], ["picture", "picture"])
        self.assertIsNotNone(self.k.picture)
        second()
        self.assertEqual(self.imports()[-1]["reason"], "timeout")
        self.assertEqual([p["seq"] for p in self.imports()], [1, 2, 3])        # increasing

    def test_drop_always_answers_and_pushes_cleared(self):
        for _ in range(2):                                                     # idempotent, nothing held
            r = self.cmd("keys.import_drop")
            self.assertEqual((r["ok"], r["detail"]), (True, "picture dropped"))
        self.frame(); self.cmd("keys.capture")
        ((_, timer),) = self.later
        self.assertTrue(self.cmd("keys.import_drop")["ok"])
        self.assertIsNone(self.k.picture)
        timer()                                                                # its timer does nothing now
        self.assertEqual([(p["kind"], p.get("reason")) for p in self.imports()],
                         [("cleared", "dropped"), ("cleared", "dropped"), ("picture", None), ("cleared", "dropped")])

    def test_a_map_change_or_closing_the_shell(self):
        self.k.map_closed()                                                    # nothing held: nothing to say
        self.assertEqual(self.imports(), [])
        self.frame(); self.cmd("keys.capture")
        self.k.map_closed()
        self.assertEqual(self.imports()[-1], {"kind": "cleared", "seq": 2, "reason": "map"})
        self.assertIsNone(self.k.picture)


# ------------------------------------------------------------------------------------------------ no trace
class TestNoTrace(_Base):
    def snapshot(self, *roots):
        out = {}
        for r in roots:
            for p in sorted(Path(r).rglob("*")):
                st = p.stat()
                out[str(p)] = (p.is_dir(), st.st_size, st.st_mtime_ns)
        return out

    def flows(self):
        good = self.file(enc(".png", noise(480, 640)))
        self.frame(); self.assertTrue(self.cmd("keys.capture")["ok"])
        self.assertEqual(self.import_file(good)[1]["kind"], "picture")
        for bad in (self.file(b"GIF89a" + b"\0" * 64, f"{SECRET}.gif"), str(self.pics),
                    str(self.pics / f"{SECRET}_missing.png"), self.file(png_header(640, 480), f"{SECRET}_junk.png"),
                    self.file(png_header(5000, 480), f"{SECRET}_wide.png")):
            self.assertEqual(self.import_file(bad)[1]["kind"], "refused")
        self.answer = OSError(f"[Errno 13] Permission denied: '{good}'")
        self.cmd("keys.import_file"); self.run_later()
        self.assertEqual(self.import_file(None)[1]["kind"], "cancelled")
        self.cmd("keys.import_drop")
        self.frame(); self.cmd("keys.capture")
        for ms, fn in self.later:
            fn()                                                               # the 10-minute clears
        self.frame(); self.cmd("keys.capture"); self.k.map_closed()

    def test_nothing_is_written_and_no_log_holds_a_path_a_name_or_pixels(self):
        for mode in ("development", "release"):
            with self.subTest(mode):
                temp = self.tmp / f"temp_{mode}"; temp.mkdir()
                env = {"TMP": str(temp), "TEMP": str(temp)}
                if mode == "release":
                    env[release.RELEASE_ENV] = "1"
                self.pushed.clear(); self.replies.clear(); self.later.clear()
                before = self.snapshot(self.root, self.pics)
                with mock.patch.dict(os.environ, env), mock.patch.object(tempfile, "tempdir", str(temp)), \
                        mock.patch.object(release, "may_write_screen_images", side_effect=AssertionError) as may, \
                        every_log_record() as records:
                    self.assertEqual(release.is_release(), mode == "release")
                    self.flows()
                self.assertFalse(may.called)
                self.assertEqual(list(temp.iterdir()), [])                     # nothing in the temp folder
                after = self.snapshot(self.root, self.pics)
                added = set(after) - set(before)                               # the test's own input files only
                self.assertTrue(all(Path(p).parent == self.pics for p in added), added)
                self.assertEqual({p: before[p] for p in before}, {p: after[p] for p in before})   # unchanged
                self.assertEqual(sorted(p.name for p in self.root.rglob("*")), ["character"])
                texts = [record_text(r) for r in records] + [str(a) for a in self.b.audit] \
                    + [json.dumps(r) for r in self.replies]
                self.assertTrue(any(re.search(r"keys import: file, \d+ bytes, 640 x 480, held", t) for t in texts))
                self.assertTrue(any("keys import: file, refused" in t for t in texts))
                for t in texts:
                    for bad in (SECRET, self.pics.name, str(self.tmp), "base64", "data:image", "\u753b\u50cf"):
                        self.assertNotIn(bad, t)
                for f in list(self.pics.iterdir()):                            # the next mode starts clean
                    if f.is_file():
                        f.unlink()


# ------------------------------------------------------------------------------------------------ the real dialog
DIALOG_SCRIPT = r'''
import json, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import threading
from PySide6.QtCore import QDir, QFileInfo, QStandardPaths, QTimer, QUrl
from PySide6.QtGui import QAbstractFileIconProvider
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QWidget
from msbot.ui import keys_commands as KC
def _watchdog():
    print("DIALOG_TIMEOUT", flush=True); os._exit(3)    # never destroyed: no Qt settings written
_dog = threading.Timer(30.0, _watchdog); _dog.daemon = True; _dog.start()
app = QApplication([])
folder, pic = sys.argv[1], sys.argv[2]
same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation) or QDir.homePath()
out = {"pictures_folder": KC.pictures_folder() == pictures}
KC.pictures_folder = lambda: folder           # this test's folder, not the user's Pictures
win = QWidget(); win.setWindowTitle("shell"); win.resize(400, 300); win.show()
seen = {}
def choose():
    d = app.activeModalWidget()
    seen.update(kind=type(d).__name__, owner=d.parentWidget() is win, visible=d.isVisible(), modal=d.isModal(),
                modality=d.windowModality().name, native=not d.testOption(QFileDialog.Option.DontUseNativeDialog),
                read_only=d.testOption(QFileDialog.Option.ReadOnly), title=d.windowTitle(), filters=d.nameFilters(),
                file_mode=d.fileMode().name, accept_mode=d.acceptMode().name, start=same(d.directory().absolutePath(),
                folder), history=all(same(h, folder) for h in d.history()),   # none restored from earlier dialogs
                icons_ours=d.iconProvider() is KC.icon_provider() is KC.icon_provider(),       # review M1: one, kept
                no_icons=all(d.iconProvider().icon(x).isNull() for x in (QFileInfo(sys.executable), QFileInfo(pic),
                             QFileInfo(folder), QAbstractFileIconProvider.IconType.File,
                             QAbstractFileIconProvider.IconType.Folder, QAbstractFileIconProvider.IconType.Drive)),
                no_symlinks=d.testOption(QFileDialog.Option.DontResolveSymlinks))
    seen["sidebar0"], seen["dialog"] = d.sidebarUrls(), d
    other = os.path.dirname(pic)                                                         # the user goes elsewhere,
    d.setSidebarUrls(d.sidebarUrls() + [QUrl.fromLocalFile(other)])                      # adds a place
    d.setDirectory(other)
    d.findChild(QLineEdit, "fileNameEdit").setText(os.path.basename(pic))                # and types the name
    seen["went_there"] = any(same(h, other) for h in d.history())
    d.accept()
QTimer.singleShot(300, choose)
path = KC.run_dialog(win)
d = seen.pop("dialog")
other = os.path.dirname(pic)
# what Qt would write when the dialog is destroyed: history() (always + the current folder), the folder, the sidebar
out.update({k: v for k, v in seen.items() if k != "sidebar0"},
           chosen=path is not None and same(path, pic),
           after_history=bool(d.history()) and all(same(h, folder) for h in d.history()),
           after_start=same(d.directory().absolutePath(), folder), after_sidebar=d.sidebarUrls() == seen["sidebar0"])
print("DIALOG " + json.dumps(out)); sys.stdout.flush()
os._exit(0)   # no event loop runs again: the dialog is never destroyed, so Qt writes no settings in this test
'''


class TestTheRealDialog(unittest.TestCase):
    """The ONE dialog (D-3 (b)): Qt's widget dialog (never native), read-only, modal, owned by the shell window, the
    contract's title / filter / start folder, one existing file, no history; a non-ASCII path comes back whole; before
    it goes nothing the user chose is left for Qt's own settings."""

    def test_kind_owner_and_what_it_leaves(self):
        tmp = Path(tempfile.mkdtemp(prefix="msbot_c7_dialog_")); self.addCleanup(shutil.rmtree, tmp, True)
        folder = tmp / "Bilder \u00fc \u753b\u50cf"; folder.mkdir()                  # the start folder
        other = tmp / "anderswo \u00e4"; other.mkdir()                                 # where the user goes
        pic = other / "schl\u00fcssel \u753b\u50cf.png"; pic.write_bytes(enc(".png", noise(300, 400)))
        env = dict(os.environ, MSBOT_OS_INPUT_TEST="0", QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, "-c", DIALOG_SCRIPT, str(folder), str(pic)], cwd=ROOT, env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=90)
        line = [x for x in r.stdout.splitlines() if x.startswith("DIALOG ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-3000:])
        d = json.loads(line[-1][7:])
        self.assertEqual({k: d[k] for k in ("kind", "owner", "visible", "modal", "modality", "native", "read_only",
                                            "title", "filters", "file_mode", "accept_mode", "start", "history",
                                            "icons_ours", "no_icons", "no_symlinks")},
                         {"kind": "QFileDialog", "owner": True, "visible": True, "modal": True,
                          "modality": "ApplicationModal", "native": False, "read_only": True,
                          "title": "Choose a screenshot of the game's key settings",
                          "filters": ["Pictures (*.png *.jpg *.jpeg *.bmp)"], "file_mode": "ExistingFile",
                          "accept_mode": "AcceptOpen", "start": True, "history": True,
                          "icons_ours": True, "no_icons": True, "no_symlinks": True})
        self.assertTrue(d["pictures_folder"]); self.assertTrue(d["chosen"]); self.assertTrue(d["went_there"])
        self.assertEqual((d["after_history"], d["after_start"], d["after_sidebar"]), (True, True, True))


if __name__ == "__main__":
    unittest.main()
