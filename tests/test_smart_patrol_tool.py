"""tools/smart_patrol_session.py: input gates fail closed; a DRY session on recorded frames never creates a real
keyboard and never sends anything."""
import json
import shutil
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import cv2

from tools import smart_patrol_session as T

REC = Path(r"C:\GIT\sprite_check\d46\live_session")


class TestGates(unittest.TestCase):
    def args(self, **kw):
        return types.SimpleNamespace(**dict(dict(input=True, map="104030001"), **kw))

    def test_fail_closed(self):
        ok = lambda h: None                                            # noqa: E731
        self.assertIn("dry run", T.gate_input(self.args(input=False), 1, True, lambda: "YES", ok))
        self.assertEqual(T.gate_input(self.args(), 1, True, lambda: "YES", lambda h: "not the lab"), "not the lab")
        self.assertIn("does not match", T.gate_input(self.args(), 1, False, lambda: "YES", ok))
        self.assertIn("not confirmed", T.gate_input(self.args(), 1, True, lambda: "yes please", ok))
        self.assertIsNone(T.gate_input(self.args(), 1, True, lambda: "YES", ok))

    def test_seconds_are_capped(self):
        self.assertEqual(T.parse(["--seconds", "9999"]).seconds, T.MAX_SECONDS)


class Replay:
    """recorded HHG II frames as a capture source (no window, no hwnd)."""

    def __init__(self):
        from msbot import capture as C
        rows = [json.loads(l) for l in (REC / "session.jsonl").read_text(encoding="utf-8").splitlines() if '"frame"' in l]
        cut = next(i for i, r in enumerate(rows) if r["t"] > 8.0 and r.get("mon_status") != "OK")   # HHG II starts
        self.C, self.rows, self.i, self.hwnd = C, rows[cut + 1:], 0, None

    def grab(self):
        r = self.rows[self.i % len(self.rows)]; self.i += 1
        img = cv2.imread(str(REC / "frames" / r["frame"])); s0, d0 = self.C.check_image(img)
        return self.C.Frame(img, s0, d0, time.monotonic(), self.i, True, "replay")


@unittest.skipUnless(REC.exists(), "HHG II recording not available")
class TestDrySession(unittest.TestCase):
    def test_dry_session_never_creates_a_real_keyboard(self):
        before = set((T.ROOT / "data_lab" / "smart_patrol_runs").glob("session_*"))
        with mock.patch("msbot.farm.input.Win32Keyboard", side_effect=AssertionError("real keyboard created")):
            rc = T.main(["--map", "104040001", "--seconds", "10", "--jump-grab"], source=Replay(),
                        confirm=lambda: self.fail("asked for confirmation in a dry run"))
        self.assertEqual(rc, 0)
        new = set((T.ROOT / "data_lab" / "smart_patrol_runs").glob("session_*")) - before
        self.assertEqual(len(new), 1); d = new.pop()
        s = json.loads((d / "summary.json").read_text())
        self.assertFalse(s["live"]); self.assertIn("dry run", s["gate"])
        self.assertGreater(sum(s["counts"].values()), 5)
        decided = sum(v for k, v in s["counts"].items() if k not in ("PAUSED", "LATCHED", "None", None))
        self.assertGreater(decided, 0)                                  # the controller got past calibration
        shutil.rmtree(d, True)


if __name__ == "__main__":
    unittest.main()
