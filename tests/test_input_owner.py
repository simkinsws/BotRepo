"""I1a (2026-12-01): SINGLE INPUT OWNER (msbot.farm.input.InputOwner). Fake keyboards only - no real key is ever sent.
One owner per mutex (also across processes), released by stop_watchdog and by process death; a second sender is refused
fail-closed and cannot disturb the owner's keys; the real keyboard checks ownership before its S1 gate."""
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from test_smart_patrol_stage2 import Clock, FakeKeyboard, FastEStop  # noqa: E402

from msbot.farm.input import InputEngine, InputOwnedElsewhere, InputOwner, InputRefused, Win32Keyboard  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def owner_name():
    """a mutex name of its own per test: never the session-wide input owner (a running bot must not affect tests)."""
    return "Local\\MSFarmBot.I1Test." + uuid.uuid4().hex


def engine(owner=None, clk=None, es=None):
    kb, es, clk = FakeKeyboard(), es or FastEStop(), clk or Clock()
    return kb, es, clk, InputEngine(kb, lambda: True, es, clock=clk, owner=owner)


class TestInputOwner(unittest.TestCase):
    def setUp(self):
        self.name = owner_name()

    def test_one_owner_and_a_second_sender_cannot_disturb_it(self):
        kbA, _, _, A = engine(InputOwner(self.name)); kbB, _, _, B = engine(InputOwner(self.name))
        self.addCleanup(B.release_owner); self.addCleanup(A.release_owner)
        self.assertTrue(A.hold_set({"left", "up"}, 0.5).sent)
        r = B.hold("ctrl", 0.5)                                   # the I0 failure: this silently released A's keys
        self.assertFalse(r.sent); self.assertIn("owned by another controller", r.reason)
        self.assertEqual(kbB.events, []); self.assertIsNotNone(B.owner_refused)
        self.assertEqual(A.held, {"left", "up"}); self.assertEqual(kbA.down_keys, {"left", "up"})
        p = B.pulse("ctrl", 0.1)
        self.assertFalse(p.sent); self.assertEqual(kbB.events, [])
        A.stop_watchdog()                                         # releases every key AND the ownership
        self.assertEqual(kbA.down_keys, set()); self.assertFalse(A.owner.held)
        self.assertTrue(B.hold("right", 0.5).sent)

    def test_another_process_owns_input_until_it_ends_even_by_a_crash(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from msbot.farm.input import InputOwner; "
                "o = InputOwner(sys.argv[2]); print(o.acquire(), flush=True); sys.stdin.readline(); "
                "import os; os._exit(3)")                         # dies without releasing (a crash)
        p = subprocess.Popen([sys.executable, "-c", code, str(REPO), self.name], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "True")
        kb, _, _, me = engine(InputOwner(self.name)); self.addCleanup(me.release_owner)
        self.assertFalse(me.hold("left", 0.5).sent); self.assertEqual(kb.events, [])
        p.stdin.write("\n"); p.stdin.flush(); p.wait(10)
        self.assertTrue(me.hold("left", 0.5).sent)                # the OS closed the dead owner's handle

    def test_the_real_keyboard_checks_ownership_before_the_s1_gate_and_never_sends(self):
        other = InputOwner(self.name); self.assertTrue(other.acquire()); self.addCleanup(other.release)
        kb = Win32Keyboard(authorize=lambda: False, owner=InputOwner(self.name))   # S1 always refuses: nothing sent
        with mock.patch.object(kb, "_send", side_effect=AssertionError("a key was sent")):
            with self.assertRaises(InputOwnedElsewhere):
                kb.down("left")                                   # ownership first (also covers lab_warp's raw use)
            other.release()
            with self.assertRaises(InputRefused) as cm:
                kb.down("left")                                   # owner now, then the unchanged S1 gate refuses
            self.assertNotIsInstance(cm.exception, InputOwnedElsewhere)
        kb.release_owner()

    def test_fake_and_mock_keyboards_never_touch_the_os_owner(self):
        self.assertIsNone(InputEngine(FakeKeyboard(), lambda: True, FastEStop()).owner)
        self.assertIsNone(InputEngine(mock.MagicMock(), lambda: True, FastEStop()).owner)


if __name__ == "__main__":
    unittest.main()
