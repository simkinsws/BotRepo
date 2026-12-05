"""M3.3 "standing evidence" (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_POLICY.md, M3.3; M2_RECOVERY_OWNER.md 0.4, the
OPEN MAJOR), TESTS FIRST, written at 45d1879 (M3.1, behaviour-identical to d04cf2f). Closed loop through the M3.4 runner
(tests/test_smart_patrol_m3_scenarios.run: production profile, real session / executor / InputEngine on a fake keyboard,
delay 1 + 1). Judged by SIMULATOR TRUTH - the mock's own state: standing on a floor (game_platform, no rope) or hanging
(game_rope) - never by the checker, which mirrors the definition. No game input of any kind.

(a) the MAJOR: platform 8 reached by rope 2 (14 -> 8), the patrol walks on it (moves at an unchanged height), then the
    reading lies 2.5 px beyond its right end (a marker x bias, S4b's injection) and no key moves the character (S4c's
    `frozen`): the recovery episode's walks answer 'none'. The character STANDS (truth) - no 'down', no climb back.
    Today the confirming run began while the climb key was still held, so `_upright()` stays False on this platform and
    the probe sends 'down' (observed: probe 1.3 at t 24.8 s, the mock on platform 8, no rope). target M3.3.
(b) hanging low after a DOWN climb (8 -> 14 on rope 2): the rope stops answering where the reading is PLATFORM 14, the
    arrival is confirmed on a run begun under the 'down' key (truth: still on the rope), then a marker y bias (+4 px, an
    injection like S4b's x bias) makes the position unexplained until the floor is reached (truth); the episode's walks answer 'none' (left / right never move a hanging character) -> 'down',
    the floor reached (truth), no functional stop. Today's behaviour; must hold after M3.3 (no walk moved: no new
    standing evidence).
(c) the mock: left / right on a rope never move the character (World.step: 'hold on the rope'), so walk evidence cannot
    come from hanging. Not asserted elsewhere (tests/test_smart_patrol_recovery_owner.py's climb-back tests use rope
    keys only).
Also gate (c) of M3.3, the S9 105050000 seed 1 climb back: tests/test_smart_patrol_recovery_owner.py
TestStandingEvidenceDatesFromTheRunStart.test_climb_back_while_hanging (cited, not duplicated)."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_m2_scenarios as M2  # noqa: E402
import test_smart_patrol_m3_scenarios as M3  # noqa: E402

FSOE, LAG = M2.FSOE, M2.LAG
VERTICAL = {"up", "down"}


def vertical(r):
    """the vertical keys a row pressed or held (the fake keyboard after the tick included)."""
    return VERTICAL & (set(r["downs"]) | set(r["held"]) | set(r["kb"]) | set((r["action"] or "").split("+")))


def standing(r):
    return r["game_rope"] is None and r["game_platform"] is not None


def ybiased(g, st):
    """the mock with st['ybias'] (minimap px) added to the marker y (negative: the reading lies higher)."""
    real = g.observe

    def observe():
        o, off, mv = real()
        if st.get("ybias") and o.marker is not None:
            o = replace(o, marker=(o.marker[0], o.marker[1] + st["ybias"]))
        return o, off, mv
    g.observe = observe
    return g


def stuck(g, st):
    """the mock in which no 'down' moves the character while st['stuck'] (the rope stops answering)."""
    real = g.apply
    g.apply = lambda act: real(None if st.get("stuck") and act and "down" in act.split("+") else act)
    return g


class TestMajorStandingAfterARopeArrival(unittest.TestCase):
    """(a), one run shared by the set-up check and the target check (cost)."""

    @classmethod
    def setUpClass(cls):
        st = cls.st = {}
        end = M2.at_the_end(st, 2.5)

        def hook(k, g, ctl, ses, es, rows, st):
            if rows and rows[-1]["level_change"]:
                st.setdefault("arr", (rows[-1]["t"], tuple(rows[-1]["level_change"])))
            if "arr" in st:
                end(k, g, ctl)                      # walking right near 8's right end: at the end, the bias on
            st["frozen"] = "t" in st and g.t > st["t"] + 0.15
        g = M2.frozen(M2.biased(S.SimGame(FSOE, 1, start=(14, 75.0), n_monsters=0, **LAG), st), st)
        cls.ctl, cls.ses, cls.kb, cls.ex, cls.rows = M3.run(g, 34.0, combat=False, hook=hook, st=st)

    def test_a_setup_reaches_the_case(self):
        """the preconditions, so the target test below fails for the right reason: arrival 14 -> 8 by rope, a patrol
        walk on 8 that moved at an unchanged height (truth), the injection, an episode with two 'none' walks."""
        st, rows = self.st, self.rows
        self.assertEqual(st["arr"][1], (14, 8))
        walk = [r for r in rows if st["arr"][0] < r["t"] < st["t"] and r["game_platform"] == 8 and r["action"] in M2.WALK]
        xs = [r["game_x"] for r in walk]
        self.assertTrue(walk and max(xs) - min(xs) >= 5.0, xs[:5])                 # it walked on 8 (truth)
        self.assertTrue(all(standing(r) for r in rows if r["t"] > st["arr"][0]))   # standing from then on (truth)
        rungs = [r for r in rows if r["t"] > st["t"] and r["recovered"] in ("edge", "probe")]
        self.assertEqual([r["action"] for r in rungs[:2]], ["left", "right"])     # walks A and B of cycle 1
        self.assertTrue(all(r["stance"] == ["stand", 8] for r in rungs))

    @unittest.expectedFailure    # target M3.3: OBSERVED at 45d1879 - 'down' at 24.8 s (probe 1.3), truth: platform 8
    def test_a_no_vertical_key_while_standing(self):
        bad = [(r["t"], (r["reason"] or "")[:20], r["game_platform"]) for r in self.rows
               if r["t"] > self.st["arr"][0] and standing(r) and vertical(r)]
        self.assertEqual(bad, [])


class TestHangingLowAfterADownClimb(unittest.TestCase):
    """(b): today's behaviour, preserved by M3.3."""

    def test_b_down_after_two_none_walks_reaches_the_floor(self):
        st = {}

        def hook(k, g, ctl, ses, es, rows, st):
            r = rows[-1] if rows else None
            if (r and "hung" not in st and r["state"] == "CLIMB" and g.s.rope is not None and r["loc"]
                    and r["loc"][0] == "PLATFORM" and r["loc"][1] == 14):
                st.update(hung=r["t"], stuck=True)                  # hanging low, read as PLATFORM 14: the rope sticks
            if r and "arr" not in st and r["level_change"]:
                st["arr"] = (r["t"], tuple(r["level_change"]), g.s.rope)
            if "arr" in st and "ybias" not in st and g.t >= st["arr"][0] + 0.3 - 1e-9:
                st["ybias"] = 4.0           # the reading 4 px LOWER: unexplained (outside BAND 1.5) all the way down
            if r and st.get("stuck") and r["recovered"] == "probe" and "down" in r["downs"]:
                st.update(stuck=False, down=r["t"])                 # the rope answers the probe's 'down' again
            if "down" in st and "floor" not in st and g.s.rope is None and g.s.platform == 14:
                st.update(floor=g.t, ybias=0.0)                     # on the floor (truth): the bias ends
        g = ybiased(stuck(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st), st)
        ctl, ses, kb, ex, rows = M3.run(g, 34.0, combat=False, hook=hook, st=st)
        self.assertEqual(st["arr"][1:], ((8, 14), 2))                  # the arrival accepted while HANGING (truth)
        before = [r for r in rows if st["arr"][0] < r["t"] < st["down"]]
        self.assertTrue(all(r["game_rope"] == 2 for r in before))      # hanging the whole time (truth)
        walks = [r["action"] for r in before if r["recovered"] == "probe" and r["action"] in M2.WALK]
        self.assertEqual(sorted(walks), ["left", "right"])                 # walks A and B, both 'none' (hanging)
        self.assertFalse([r for r in before if vertical(r)])            # no vertical key before the 'down' rung
        d = next(r for r in rows if r["t"] == st["down"])
        self.assertEqual((d["game_rope"], d["stance"]), (2, ["stand", 14]))     # hanging (truth); stance stale
        self.assertIn("down (neither walk moved the character)", d["reason"])
        self.assertIn("floor", st, "the floor was never reached")
        self.assertLess(st["floor"] - st["down"], 2.0)                    # by that 'down' rung
        after = [r for r in rows if r["t"] > st["floor"]]
        self.assertTrue([r for r in after if r["platform"] == 14 and r["ep"] is None])   # closed on platform 14
        self.assertFalse([r for r in rows if r["state"] == "LATCHED"])  # no functional stop
        self.assertIsNone(ses.early)


class TestMockRopeWalks(unittest.TestCase):
    def test_c_left_right_never_move_a_hanging_character(self):
        """(c) the mock's rule behind (a) / (b): on a rope, left / right change neither the state nor the marker."""
        g = S.SimGame(FSOE, 1, start_rope=(2, None), n_monsters=0, **LAG)
        link = g.w.links[2]
        g.s = replace(g.s, y=(link["top"] + link["bottom"]) / 2.0)
        s0, m0 = g.s, g.observe()[0].marker
        for act in ["left"] * 5 + ["right"] * 5:
            g.apply(act)
        self.assertEqual((g.s, g.observe()[0].marker), (s0, m0))


if __name__ == "__main__":
    unittest.main()
