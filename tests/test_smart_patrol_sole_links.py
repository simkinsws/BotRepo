"""v016 navigation package N-c (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/CLIMBABLE_ENTRY_SIMPLIFICATION.md 3c), offline:
a route that is the ONLY link out of the group of platforms it starts from keeps the plain rope_cooldown_s after every
failure and never escalates to multi-minute holds; every other route keeps the doubling (M1b F-A, M4.1).

INV-77 (HHG II 104040001, 0.1.5 RC2; TRAVERSAL_ROOT_CAUSE.md): rope 3 is the only way up from 14 to the top group
(16 / 17 / 18); its entry failures doubled the hold to 480 s and the bot spent 83 % of the time up there. Offline only:
INV-77 is NOT declared resolved by these tests. Nothing here sends a real key."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1b_align_harness as H  # noqa: E402
import test_smart_patrol_jumps as J  # noqa: E402
import test_smart_patrol_m4_routes as M4  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol import profile  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402

HHG2, FSOE = "104040001", "100040000"


def ctl(mid, validate=False):
    """the app's product configuration with the standing jump-grab (J2) on, as in the 0.1.5 HHG II sessions."""
    cfg, _, _ = profile.product(combat=True, validate=validate, stand_jump_grab=True)
    return Controller(H.geo(mid), FarmConfig(), cfg)


def rope_holds(c, rope, n=5):
    """the hold after each of n abandons of a down leg on that rope (no verified climb in between)."""
    out, r = [], c.world.links[rope]
    for k in range(n):
        c.mode, c.leg = "CLIMB", Leg(rope, r["x"], "down", r["top_platform"], r["bottom_platform"], "down")
        now = 1000.0 * (k + 1)
        c._abandon("test", now)
        out.append(round(c.nav.blocked[rope] - now))
    return out


def edge_holds(c, e, n=6):
    """the hold after each of n misses of jump edge e (None: not held yet - jump_tries misses first)."""
    out, k = [], c._ekey(e)
    for i in range(n):
        now = 1000.0 * (i + 1)
        c._missed(e, now)
        out.append(round(c.jump_until[k] - now) if c.jump_until.get(k, 0.0) > now else None)
    return out


class TestSoleLinks(unittest.TestCase):
    def test_hhg2_rope_3_is_the_only_link_up_to_the_top_group(self):
        c = ctl(HHG2)
        self.assertIn(("rope", 3), c.sole_links)
        self.assertNotIn(("rope", 5), c.sole_links)        # 16 <-> 18 also: the drop 16 -> 18, 18 -> 17 -> (jump) 18
        self.assertNotIn(("rope", 6), c.sole_links)        # 14 <-> 20 also: the drop 14 -> 20, 20 -> 19 -> (jump) 20

    def test_equivalent_ropes_are_never_sole(self):
        """FSoE ladder 2 and rope 3 both link 14 and 8 (M4.2): neither is the only link."""
        c = ctl(FSOE)
        self.assertNotIn(("rope", 2), c.sole_links)
        self.assertNotIn(("rope", 3), c.sole_links)

    def test_n1_goal_jumps_are_no_alternative_exit(self):
        """N1's rope-platform jumps start only from goals; 14 -> 17 must not make rope 3 a non-sole link."""
        c = ctl(HHG2)
        self.assertTrue(c.rope_jumps)
        self.assertTrue(all(c._ekey(e) not in c.sole_links for es in c.rope_jumps.values() for e in es))
        self.assertIn(("rope", 3), c.sole_links)


class TestHolds(unittest.TestCase):
    def test_a_sole_rope_keeps_the_plain_cooldown(self):
        self.assertEqual(rope_holds(ctl(HHG2), 3), [60] * 5)

    def test_another_rope_keeps_the_doubling(self):
        self.assertEqual(rope_holds(ctl(HHG2), 5), [60, 120, 240, 480, 480])

    def test_strict_validation_keeps_the_plain_cooldown_everywhere(self):
        c = ctl(HHG2, validate=True)
        self.assertTrue(c.cfg.recovery)                                    # abandons, not latches, at the climb
        self.assertEqual(rope_holds(c, 5), [60] * 5)

    def test_a_sole_jump_edge_keeps_the_plain_cooldown(self):
        c = ctl(HHG2)
        e = next(e for e in c.jump_edges[11] if e.to == 10)
        self.assertIn(c._ekey(e), c.sole_links)
        self.assertEqual(edge_holds(c, e), [None, 60, 60, 60, 60, 60])

    def test_another_jump_edge_keeps_the_doubling(self):
        c = ctl(HHG2)
        e = next(e for e in c.jump_edges[1] if e.to == 7)
        self.assertNotIn(c._ekey(e), c.sole_links)
        self.assertEqual(edge_holds(c, e), [None, 60, 120, 240, 480, 480])


class TestStrandedGroupIsLeft(unittest.TestCase):
    """SIMULATED closed loop (the FSoE jump harness, tests/test_smart_patrol_jumps.py): on the FSoE ground the side jump
    9 -> 13 is the only way out of the ground group (run 7 L2). It misses 4 times, then lands."""

    def test_the_only_exit_is_retried_every_60_s_and_leaves_the_ground(self):
        b = M4.MissFirst(0, 40.0, misses=4)
        c, recs, kb = J.run(b, 400.0, until=lambda b, c: c.platform == 14)
        self.assertIn((9, 13), c.sole_links)
        holds = [int(r["reason"].split("held back for ")[1].split(" s")[0]) for r in recs
                 if "held back for" in (r["reason"] or "")]
        self.assertTrue(holds and set(holds) == {60}, holds)               # base: 60, 120, 240 (> 400 s)
        ch = [tuple(x) for x, ok in J.changes(recs) if ok]
        self.assertEqual(c.platform, 14, (ch, holds))
        self.assertIn((9, 13), ch)
        self.assertTrue(all(ok for _, ok in J.changes(recs)))             # nothing unverified counted


if __name__ == "__main__":
    unittest.main()
