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
TestStandingEvidenceDatesFromTheRunStart.test_climb_back_while_hanging (cited, not duplicated).
(d) Controller._walk_proof unit rules (M3.3 review MAJOR-1 / MINOR-2): one frame of marker flicker is no evidence; the
    displacement must hold on response.SETTLE_N consecutive frames of one run; dated after the last cause, cleared by
    a cause / after_occlusion; a horizontal offset change restarts the run; a LOCATED tick resets it."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_m2_scenarios as M2  # noqa: E402
import test_smart_patrol_m3_scenarios as M3  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.response import SETTLE_N  # noqa: E402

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


class TestWalkProof(unittest.TestCase):
    """(d) the evidence rule alone: a plain walk 'right' on valid RECOGNIZED ticks, map x readings one per frame."""

    def setUp(self):
        self.c = Controller(S.geojson("104040001"), FarmConfig(), SmartPatrolConfig(enabled=True))
        self.c.snap = P.Snapshot(P.RECOGNIZED, True, True, sensing=True)
        self.t = 10.0

    def feed(self, xs, side="right", off=(2, 1)):
        """one frame per x (map y fixed) under the walk key `side`; returns _walked_t after each frame."""
        out = []
        for x in xs:
            self.t = round(self.t + 0.1, 3)
            self.c._prev_walk = side
            self.c._walk_proof(SimpleNamespace(marker=(x + off[0], 50.0 + off[1])), SimpleNamespace(offset=off), self.t)
            out.append(self.c._walked_t)
        return out

    def test_one_frame_of_flicker_is_no_evidence(self):
        """fail-first: on 4b8ced2 the single +0.5 px frame set the evidence (review MAJOR-1)."""
        self.assertEqual(self.feed([50.0, 50.5, 50.0, 50.0, 50.0, 50.0]), [None] * 6)
        self.assertEqual(self.feed([50.5, 50.0, 50.5, 50.0, 50.5, 50.0]), [None] * 6)     # alternating flicker
        self.assertFalse(self.c._upright())

    def test_one_bad_anchor_frame_is_no_evidence(self):
        """re-check of 2e57620 (fail-first there): the run's FIRST reading jittered 0.5 px against the walk, then the
        true, unchanged position - no movement, so no evidence (the reference is the more forward of two readings)."""
        self.assertEqual(self.feed([49.5, 50.0, 50.0, 50.0, 50.0, 50.0]), [None] * 6)
        self.assertEqual(self.feed([50.5, 50.0, 50.0, 50.0, 50.0, 50.0], side="left"), [None] * 6)
        self.assertFalse(self.c._upright())

    def test_a_held_walk_gives_evidence_after_settle_n_frames(self):
        t0 = round(self.t + 0.1, 3)
        out = self.feed([50.0, 50.5, 51.0, 51.5, 52.0, 52.5])
        self.assertEqual(out[:SETTLE_N + 1], [None] * (SETTLE_N + 1))  # 2 reference readings + held, not enough yet
        self.assertEqual(out[SETTLE_N + 1], t0)                          # dated by the run's FIRST frame
        self.assertTrue(self.c._upright())

    def test_a_flicker_back_restarts_the_count(self):
        out = self.feed([50.0, 50.5, 51.0, 50.5, 51.0, 51.0, 51.5])
        self.assertEqual(out[:6], [None] * 6)                            # 50.5 after 51.0: back -> count from 0
        self.assertIsNotNone(out[6])                                     # 51.0, 51.0, 51.5: equal or further, held

    def test_dated_after_the_last_cause_and_cleared_by_after_occlusion(self):
        self.c._cause_t = round(self.t + 0.25, 3)                        # a cause inside the run: before its 3rd frame
        self.feed([50.0, 50.5, 51.0, 51.5])                              # run began BEFORE the cause
        self.assertFalse(self.c._upright())
        self.feed([51.5, 52.0, 52.5, 53.0], side="left")                 # the key's way: none (moves right)
        self.assertFalse(self.c._upright())
        self.feed([53.0, 53.5, 54.0, 54.5, 55.0])                        # a new run after the cause
        self.assertTrue(self.c._upright())
        self.c.after_occlusion(self.t)                                   # (rung C's 'down' sets no _cause_t)
        self.assertIsNone(self.c._walked_t); self.assertFalse(self.c._upright())

    def test_a_cause_clears_the_evidence_in_tick(self):
        """tick's post-processing: an Intent with 'down' (here the controller's own tick, scripted) clears it."""
        from msbot.smart_patrol.controller import Intent
        self.feed([50.0, 50.5, 51.0, 51.5, 52.0]); self.assertIsNotNone(self.c._walked_t)
        self.c._tick = lambda *a, **k: Intent("RECOVER", "down", "probe")
        self.c.tick(SimpleNamespace(player=object(), marker=(52.0, 51.0), foreground=True, hp=None), (2, 1, 0.9), None,
                    round(self.t + 0.1, 3))
        self.assertIsNone(self.c._walked_t); self.assertFalse(self.c._upright())

    def test_a_horizontal_offset_change_restarts_the_run(self):
        self.feed([50.0, 50.5]); self.feed([51.0, 51.5], off=(3, 1))     # re-registration mid-walk: new reference
        self.assertIsNone(self.c._walked_t)
        self.feed([52.0, 52.5], off=(3, 1)); self.assertIsNone(self.c._walked_t)  # 2 held frames of the new run
        self.feed([53.0], off=(3, 1)); self.assertIsNotNone(self.c._walked_t)     # 3 = SETTLE_N

    def test_a_located_tick_resets_the_run(self):
        """review MINOR-2 (fail-first: on 4b8ced2 the run and the recorded walk survived a LOCATED tick)."""
        self.feed([50.0, 50.5, 51.0])
        self.assertIsNotNone(self.c._wrun)
        snap = P.Snapshot(P.LOCATED, True, True)
        self.c.tick(SimpleNamespace(player=None, marker=(53.5, 51.0), foreground=True, hp=None), (2, 1, 0.9), None,
                    round(self.t + 0.1, 3), located=SimpleNamespace(down=False, ladder=False), snap=snap)
        self.assertEqual((self.c._wrun, self.c._prev_walk), (None, None))
        self.c.snap = P.Snapshot(P.RECOGNIZED, True, True, sensing=True)
        self.feed([51.5, 52.0]); self.assertIsNone(self.c._walked_t)    # the old run never continues


if __name__ == "__main__":
    unittest.main()
