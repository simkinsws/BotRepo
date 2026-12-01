"""tools/lab_warp.py: ONE fixed GM command line, only with a grant that covers relocation. Fake keyboard and temporary
grant files only - nothing is typed into any window."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools import lab_grant as G
from tools import lab_warp as W


class Kb:
    def __init__(self):
        self.ev = []

    def down(self, k):
        self.ev.append(("down", k))

    def up(self, k):
        self.ev.append(("up", k))


class TestStrokes(unittest.TestCase):
    def test_exactly_one_command_line_between_two_enters(self):
        kb = Kb()
        W.type_command(kb, "104040001", sleep=lambda s: None)
        downs = [k for e, k in kb.ev if e == "down"]
        self.assertEqual(downs[0], "enter"); self.assertEqual(downs[-1], "enter"); self.assertEqual(downs.count("enter"), 2)
        text = "".join("!" if (k == "1" and downs[i - 1] == "shift") else " " if k == "space" else k
                       for i, k in enumerate(downs) if k not in ("enter", "shift"))
        self.assertEqual(text, "!warp 104040001")
        self.assertEqual([e for e, _ in kb.ev].count("down"), [e for e, _ in kb.ev].count("up"))   # all released
        self.assertTrue(all(k in W.KEYS for _, k in kb.ev))

    def test_every_key_has_a_scan_code_and_existing_codes_are_not_replaced(self):
        from msbot.farm import input as I
        before = dict(I.SCAN)
        for k in ("enter", "w", "r", "p", "0", "9"):
            self.assertIn(k, W.KEYS)
        self.assertEqual(W.KEYS["1"][0], 0x02); self.assertEqual(W.KEYS["0"][0], 0x0B)
        with mock.patch.object(I, "Win32Keyboard", lambda: "kb"):
            W.make_keyboard()
        self.assertTrue(all(I.SCAN[k] == v for k, v in before.items()))


class TestGates(unittest.TestCase):
    def setUp(self):
        # W.main() sets the lab environment for its S1 start gate (as the session tool does); restore the whole
        # process environment after every test, also when it fails, so later test modules never run in lab mode.
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        self.tmp = tempfile.TemporaryDirectory(); d = Path(self.tmp.name)
        self.p = [mock.patch.object(G, "GRANT_FILE", d / "g.json"), mock.patch.object(W, "LOG", d / "w.log")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()

    def grant(self, **kw):
        now = time.time()
        g = dict(quote="test", granted_at=now, expires_at=now + 600, maps=["104040001"], input=True,
                 max_sessions=1, max_session_s=60, max_total_min=3)
        g.update(kw); G.GRANT_FILE.write_text(json.dumps(g))

    def test_refused_without_a_grant_without_warp_or_for_another_map(self):
        typed = []
        with mock.patch.object(W, "type_command", lambda *a, **k: typed.append(a)):
            self.assertEqual(W.main(["104040001"]), 1)                   # no grant
            self.grant()
            self.assertEqual(W.main(["104040001"]), 1)                   # input grant without warp
            self.grant(warp=True)
            self.assertEqual(W.main(["105050000"]), 1)                   # another map
            self.grant(warp=True, input=False)
            self.assertEqual(W.main(["104040001"]), 1)                   # no input
        self.assertEqual(typed, [])
        self.assertIn("REFUSED", W.LOG.read_text())

    def test_a_warp_grant_types_once_releases_and_verifies(self):
        self.grant(warp=True)
        calls = []
        with mock.patch.object(W, "english_layout", return_value=True), \
                mock.patch("msbot.farm.input.input_blocked_reason", return_value=None), \
                mock.patch.object(W, "make_keyboard", return_value="kb"), \
                mock.patch.object(W, "type_command", lambda kb, m: calls.append(("type", m))), \
                mock.patch("tools.lab_batch.release_keys", lambda: calls.append(("release",))), \
                mock.patch.object(W, "verify", return_value=(True, 8)), mock.patch.object(W.time, "sleep"):
            self.assertEqual(W.main(["104040001"]), 0)
        self.assertEqual(calls, [("release",), ("type", "104040001"), ("release",)])

    def test_refused_when_the_s1_start_gate_refuses(self):
        self.grant(warp=True); typed = []
        with mock.patch.object(W, "english_layout", return_value=True), \
                mock.patch("msbot.farm.input.input_blocked_reason", return_value="not the Cosmic lab client"), \
                mock.patch.object(W, "type_command", lambda *a, **k: typed.append(a)):
            self.assertEqual(W.main(["104040001"]), 1)
        self.assertEqual(typed, [])

    def test_grant_cli_sets_warp_only_with_input(self):
        G.main(["--quote", "q", "--map", "104040001", "--warp"])
        self.assertFalse(json.loads(G.GRANT_FILE.read_text())["warp"])
        G.main(["--quote", "q", "--map", "104040001", "--warp", "--input"])
        self.assertTrue(json.loads(G.GRANT_FILE.read_text())["warp"])
        self.assertIsNone(G.check_warp("104040001"))


if __name__ == "__main__":
    unittest.main()
