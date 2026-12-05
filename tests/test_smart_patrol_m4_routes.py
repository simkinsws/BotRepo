"""M4 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M4_PLAN.md), offline: a temporary traversal failure never removes a
reachable route for the session.

M4.1 jump edges: after `jump_tries` misses an edge is HELD BACK for rope_cooldown_s, doubled by each later miss since
its last verified jump (the rope rule of M1b F-A). Live failing case: V2 FSoE A1 / A2 (batch_20261205-224049) - the side
jump 9 -> 13 missed twice, the edge was avoided for the session and the bot searched the ground for 190-230 s.

Closed loop on the existing FSoE jump harness (tests/test_smart_patrol_jumps.py: the real session, executor and
InputEngine on a fake keyboard, a small physical model). Nothing here sends a real key."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_smart_patrol_jumps as J  # noqa: E402


class MissFirst(J.Body):
    """the side jump 9 -> 13 passes through platform 13 on its first `misses` attempts and lands on later ones (a P-7
    miss that does not repeat for ever; the harness's own physics otherwise)."""

    def __init__(self, *a, misses=2, **k):
        super().__init__(*a, **k)
        self.misses, self.from9 = misses, 0

    def step(self, keys, jumped):
        if jumped and self.air is None and self.plat == 9:
            self.from9 += 1
        self.unlandable = {13} if self.from9 <= self.misses else set()
        super().step(keys, jumped)


def jumps_from(recs, start, to):
    return [r["t"] for r in recs if (r["reason"] or "").startswith(f"jump: side jump {start} -> {to}")
            or (r["reason"] or "").startswith(f"jump: standing jump {start} -> {to}")]


class TestJumpEdgeIsHeldNotRemoved(unittest.TestCase):
    def test_a_side_jump_that_missed_twice_is_tried_again_and_reaches_14(self):
        """the V2 FSoE case: two misses of 9 -> 13, then the jump lands. Base: the edge is avoided for the session and
        the bot stays on the ground; M4.1: tried again after the hold, verified 9 -> 13 -> 14."""
        b = MissFirst(0, 40.0, misses=2)
        c, recs, kb = J.run(b, 300.0, until=lambda b, c: c.platform == 14)
        ch = [tuple(x) for x, ok in J.changes(recs) if ok]
        self.assertEqual(c.platform, 14, (ch, c.jump_fail, c.jump_blocked))
        self.assertIn((9, 13), ch)
        self.assertTrue(all(ok for _, ok in J.changes(recs)))             # nothing unverified counted
        self.assertNotIn((9, 13), c.jump_fail)                            # a verified jump clears its misses
        held = [r["reason"] for r in recs if "held back for 60 s" in (r["reason"] or "")]
        self.assertTrue(held, [r["reason"] for r in recs if "jump leg" in (r["reason"] or "")][-4:])

    def test_an_unreachable_target_is_held_longer_each_time(self):
        """9 -> 13 never lands: held 60 s after two misses, then 120 s after the next miss - bounded retries, never a
        jump while held, never a level change counted."""
        b = J.Body(0, 40.0, unlandable={13})
        c, recs, kb = J.run(b, 400.0)
        holds = [int(r["reason"].split("held back for ")[1].split(" s")[0]) for r in recs
                 if "held back for" in (r["reason"] or "")]
        self.assertEqual(holds[:2], [60, 120], holds)
        side = jumps_from(recs, 9, 13)
        self.assertLessEqual(len(side), 2 + len(holds), (side, holds))    # 2 before the first hold, then 1 per expiry
        self.assertGreaterEqual(len(side), 3, (side, holds))              # tried again after the first hold
        for t0, t1 in zip(side[1:], side[2:]):
            self.assertGreaterEqual(t1 - t0, 60.0, side)                  # never jumped while held
        self.assertFalse([x for x, ok in J.changes(recs) if tuple(x) == (9, 13)])

    def test_a_too_low_jump_is_bounded_by_the_hold(self):
        """the harness's 'too low a jump' case under the rope rule: no level change, at most jump_tries jumps before
        the first hold and one more per expired hold, and the patrol keeps walking meanwhile."""
        b = J.Body(0, 40.0, J=1.5)
        c, recs, kb = J.run(b, 200.0)                                     # first jump ~56 s, held to ~118 s
        self.assertFalse(J.changes(recs))
        holds = [r["reason"].split("held back for ")[1].split(" s")[0] for r in recs
                 if "held back for" in (r["reason"] or "")]
        self.assertEqual(holds, ["60", "120"], holds)
        self.assertEqual(b.jumps, c.cfg.jump_tries + 1)                   # 2, then 1 after the expired hold
        self.assertIn((0, 9), c.jump_blocked)                             # held again (120 s) at the end
        tail = recs[-50:]
        self.assertTrue(any(r["held"] for r in tail), [r["reason"] for r in tail[-3:]])


if __name__ == "__main__":
    unittest.main()
