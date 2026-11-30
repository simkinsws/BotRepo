"""Unified recovery (D68/D70, user-approved plan 2026-11-30; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RECOVERY_UNIFIED_PLAN.md).

Real evidence: M3-G run 4 (first supervised product-mode run, The Forest South of Ellinia): a fall was recovered live
('displaced'), then the session froze for good on 'registration not confirmed' while standing still (23 s until F12).
Before this change three ordinary climb failures also ended a product-mode session by a latch.

Change 1: climb timeout, no progress on the rope and a wrong rope abandon the leg in product mode through the existing
mechanism (rope avoided, re-plan); a rope abandoned twice is avoided for the rest of the session (no endless retry cycle).
Strict validation (--validate) still latches. Replay checks decisions; physical recovery needs supervised validation."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol.actions import MockActionSink  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402
from test_smart_patrol_m1prep import CLIMBS, O1, replay_climb  # noqa: E402

MAP, SEED = "105050000", 2
PRODUCT = SmartPatrolConfig(enabled=True, jump_grab=True)
STRICT = SmartPatrolConfig(enabled=True, jump_grab=True, validate_transitions=True)


def run(cfg, game, seconds, hook=None):
    """tests/smart_patrol_sim.run with the controller visible to the hook (closed loop, mock game, no input)."""
    ctl = Controller(game.j, FarmConfig(), cfg); sink = MockActionSink(); out = []
    for k in range(int(seconds / S.TICK)):
        if hook:
            hook(k, game, ctl)
        o, off, mv = game.observe()

        def fine(leg, o=o, off=off):
            hit = S.entry_hit(game.screen(), o, off, leg, ctl.farm_cfg.screen_px_per_minimap_px)
            return hit.x if hit else None
        it = ctl.tick(o, off, mv, game.t, fine)
        game.apply(sink.apply(it))
        out.append((game.t, it, game.s))
    return ctl, out


def blocked_rope(game, both=True):
    """the first rope the character climbs stops moving it (both ways, or only in the leg's own direction)."""
    real, st = game.apply, {"rope": None, "dir": None}

    def apply(act):
        toks = set((act or "").split("+"))
        if game.s.rope is not None and st["rope"] in (None, game.s.rope) and toks & {"up", "down"}:
            st["rope"] = game.s.rope
            st["dir"] = st["dir"] or ("up" if "up" in toks else "down")
            if both or st["dir"] in toks:
                act = None
        real(act)
    game.apply = apply
    return st


class TestClimbFailuresAbandonInProductMode(unittest.TestCase):
    def test_stuck_on_rope(self):
        g = S.SimGame(MAP, SEED); blocked_rope(g)
        ctl, out = run(PRODUCT, g, 60)
        ab = [it for _, it, _ in out if it.recovered == "abandoned"]
        self.assertTrue(ab and "no progress while climbing - leg abandoned" in ab[0].reason, [it.reason for it in ab])
        self.assertFalse([it for _, it, _ in out if it.state == "LATCHED"])
        self.assertIsNone(ctl.latched)

        g = S.SimGame(MAP, SEED); blocked_rope(g)
        ctl, out = run(STRICT, g, 60)                          # strict validation: unchanged latch
        self.assertIn("no progress while climbing", ctl.latched or "")

    def test_climb_timeout(self):
        def overdue(k, g, ctl):
            if ctl.mode == "CLIMB" and not getattr(ctl, "_t_done", False):
                ctl.mode_t -= 1000.0; ctl._t_done = True
        for cfg, latched in ((PRODUCT, False), (STRICT, True)):
            ctl, out = run(cfg, S.SimGame(MAP, SEED), 40, hook=overdue)
            hit = [it for _, it, _ in out if "did not finish within" in it.reason]
            self.assertTrue(hit)
            self.assertEqual(hit[0].state, "LATCHED" if latched else "WAIT", hit[0].reason)
            if not latched:
                self.assertEqual(hit[0].recovered, "abandoned")
                self.assertFalse([it for _, it, _ in out if it.state == "LATCHED"])

    @unittest.skipUnless((O1 / "observations.jsonl").exists(), "O1 recording not available")
    def test_wrong_rope_on_real_climbs(self):
        for a, b in CLIMBS:
            out = replay_climb(a, b, False, rope_override=1)
            ab = [it for _, _, it in out if it.recovered == "abandoned"]
            self.assertTrue(ab, a)
            self.assertIn("on rope 1 instead of rope 5 - leg abandoned", ab[0].reason)
            self.assertFalse([it for _, _, it in out if it.state == "LATCHED" or it.accepted_level_change])
            # strict validation unchanged: tests/test_smart_patrol_m1prep 'an unrelated rope still latches'


class TestNoEndlessRetry(unittest.TestCase):
    def ctl(self, cfg):
        g = S.SimGame(MAP, SEED); c = Controller(g.j, FarmConfig(), cfg); c.platform = 0
        return c

    def test_a_rope_abandoned_twice_is_avoided_for_the_session(self):
        c = self.ctl(PRODUCT)
        for k, final in ((1, False), (2, True)):
            c.mode, c.leg = "CLIMB", Leg(3, 10.0, "up", 0, 1, None)
            it = c._climb_failed("stuck on rope 3: no progress while climbing", 100.0 * k)
            self.assertEqual(it.recovered, "abandoned")
            self.assertEqual(c.nav.blocked[3], float("inf") if final else 100.0 * k + PRODUCT.rope_cooldown_s)
            self.assertIn("rest of the session" if final else "avoided for 60 s", it.reason)

    def test_strict_validation_keeps_the_cooldown(self):
        c = self.ctl(STRICT)
        for k in (1, 2, 3):
            c.mode, c.leg = "TRAVEL", Leg(3, 10.0, "up", 0, 1, None)
            c._abandon("could not reach rope 3", 100.0 * k)
            self.assertEqual(c.nav.blocked[3], 100.0 * k + STRICT.rope_cooldown_s)


if __name__ == "__main__":
    unittest.main()
