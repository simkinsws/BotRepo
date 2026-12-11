"""v016 N-a, navigation cycle 2 (2026-12-11): DOWN ENTRY BY FEEDBACK (poc_readiness/CLIMBABLE_ENTRY_SIMPLIFICATION.md
3a). A missed down press is retried only from a DIFFERENT spot, at most 3 presses per visit, each from rest and inside the
platform-end bound (a cell it refuses: the other neighbour first); then the existing abandon. With a screen reading of
the rope now and at every missed press the spot is judged on screen (M1b's retry rule unchanged: nearer the centre than
each miss, or across it); otherwise by map cell (marker - registration offset; the held target's cell, then both
neighbouring cells: with the game's grab window of about +-10 world px, +-0.6 minimap px, source-based, they cover a
position error up to about 1.6 minimap px). Product mode only: strict validation keeps 0.1.5's one retry. Measured case:
0.1.5 session
2026-12-11 14:08, rope 6 down - two presses from the same marker cell 38.5 without a reading, then abandoned.
SIMULATED (tests/m1b_align_harness.py: the real Controller and rope detector on rendered frames); nothing sends a key."""
import dataclasses
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1b_align_harness as H  # noqa: E402
from msbot.smart_patrol.controller import DOWN_PRESSES  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402

FSOE = "100040000"


def down_legs(mid):
    return [(l, s) for l, s in H.legs(mid) if l.direction == "down"]


class TestNextPressCell(unittest.TestCase):
    """the rule in isolation, on an FSoE down leg far from both ends of its platform. Spots: (map cell, screen offset
    of the rope or None); map x = marker x - the registration offset."""

    def setUp(self):
        self.leg, _ = max(down_legs(FSOE), key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))
        self.c = H.Run(FSOE, self.leg, 2.0, 0.0, 0).ctl
        self.t = self.leg.x                                         # the bare prior, map coordinates

    def tick(self, mx, tried, rest=True, hint=None, off=1):
        """mx: the character's map x; the marker reads mx + off (registration offset off, 1)."""
        c = self.c
        c.attempts, c._tried = len(tried), [t if isinstance(t, tuple) else (t, None) for t in tried]
        obs = SimpleNamespace(marker=(mx + off, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                              box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=self.leg.start, x=mx, offset=(off, 1), height=H.HEIGHT)
        with mock.patch.object(c, "_at_rest", return_value=rest):
            return c._travel(obs, loc, 11.0, fine=lambda probe: hint)

    def cell(self, k):
        return int(self.t) + 0.5 + k

    def test_never_again_from_a_missed_cell(self):
        m = self.cell(0)
        it = self.tick(m, [m])
        self.assertEqual(it.state, "TRAVEL")
        self.assertTrue(it.action and it.action.startswith("tap_"), it.reason)
        it = self.tick(m, [self.cell(-1), m])                        # nor from the first missed one
        self.assertNotEqual(it.state, "CLIMB")

    def test_the_other_side_of_the_target_first(self):
        """a miss in the target's own cell: the neighbour on the other side of the target is next (the nearer one)."""
        m = self.cell(0)
        other = m + 1 if self.t > m else m - 1
        self.c._tried = [(m, None)]
        self.assertEqual(self.c._next_cell(self.t, m), other)
        self.assertEqual(self.tick(other, [m]).state, "CLIMB")       # pressed there, from rest
        self.assertEqual(self.c._tried, [(m, None), (other, None)])

    def test_a_minimap_scroll_does_not_repeat_a_spot(self):
        """review m-2: spots are kept in map coordinates - after a scroll of the minimap (offset 1 -> 2) the same map
        cell reads another marker pixel and is still the missed one."""
        m = self.cell(0)
        it = self.tick(m, [m], off=2)
        self.assertNotEqual(it.state, "CLIMB", it.reason)
        self.assertTrue(it.action and it.action.startswith("tap_"), it.reason)

    def test_after_a_press_without_a_reading_the_cell_decides(self):
        m = self.cell(0)
        it = self.tick(m, [m], hint=400.0)                          # a reading now, none at the miss: not this cell
        self.assertNotEqual(it.state, "CLIMB")
        it = self.tick(m, [(m, 2.0)])                               # a reading at the miss, none now: not this cell
        self.assertNotEqual(it.state, "CLIMB")

    def test_presses_only_from_rest(self):
        m = self.cell(0)
        self.c._tried = [(m, None)]
        other = self.c._next_cell(self.t, m)
        it = self.tick(other, [m], rest=False)
        self.assertEqual((it.state, it.action), ("TRAVEL", None))
        self.assertIn("standing still", it.reason)

    def test_the_target_cell_then_both_neighbours(self):
        c = self.c
        for t in (self.t, self.t + 0.3, self.t + 0.7, self.t - 0.2):
            c._tried, seen = [], []
            for _ in range(5):
                x = c._next_cell(t, t)
                if x is None:
                    break
                seen.append(x); c._tried.append((x, None))
            k = int(t // 1) + 0.5                                   # the target's own cell
            self.assertEqual(seen[0], k)
            self.assertEqual(sorted(seen), [k - 1, k, k + 1])       # then both neighbours, never a repeat
            self.assertEqual(seen[1], k + 1 if t > k else k - 1)   # the nearer neighbour first
        c._tried = [(int(self.t) + 2.5, None)]                      # a first press outside the three: still all three
        self.assertEqual(c._next_cell(self.t, self.t), int(self.t) + 0.5)

    def test_at_most_three_presses_per_visit(self):
        c = self.c
        c.attempts, c.mode = 0, "CLIMB"
        out = []
        for k in range(DOWN_PRESSES):
            c.mode = "CLIMB"
            out.append(c._failed(f"did not get onto rope {self.leg.rope}", 12.0 + k))
        self.assertEqual([i.recovered for i in out[:-1]], [None] * (DOWN_PRESSES - 1))
        self.assertEqual(out[-1].recovered, "abandoned")
        self.assertEqual(DOWN_PRESSES, 3)

    def test_strict_validation_keeps_one_retry(self):
        """review m-1: strict validation (validate_transitions) as 0.1.5 - one retry (2 presses), no cell retry."""
        c = self.c
        c.cfg = dataclasses.replace(c.cfg, validate_transitions=True)
        c.leg, c.attempts, c.mode = self.leg, 0, "CLIMB"
        it = c._failed(f"did not get onto rope {self.leg.rope}", 12.0)
        self.assertEqual((it.state, c.attempts), ("TRAVEL", 1))
        self.assertTrue(it.reason.endswith("lining up again, nearer the centre"), it.reason)   # 0.1.5's wording
        c.mode = "CLIMB"
        self.assertNotEqual(c._failed(f"did not get onto rope {self.leg.rope}", 13.0).state, "TRAVEL")
        c.leg, c.mode = self.leg, "TRAVEL"                         # the leg again (the second miss abandoned it)
        m = self.cell(0)
        it = self.tick(m, [m])                                      # no reading at the miss nor now: no cell retry
        self.assertNotIn("map cell", it.reason)


class TestScreenRetry(unittest.TestCase):
    """with a screen reading of the rope at every missed press and now, the spot is judged ON SCREEN by M1b's retry rule,
    unchanged (identity with baseline-0.1.5 for the second press): from a spot nearer the rope's centre than each miss,
    or across it - never the missed spot or farther out on its side; the marker cell may repeat."""

    def setUp(self):
        self.leg, _ = max(down_legs(FSOE), key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))
        self.c = H.Run(FSOE, self.leg, 2.0, 0.0, 0).ctl
        self.m = int(self.leg.x + 1) + 0.5

    def tick(self, d, tried):
        c = self.c
        c.attempts, c._tried = len(tried), [(self.m, f) for f in tried]
        obs = SimpleNamespace(marker=(self.m, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                            box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=self.leg.start, x=self.m - 1, offset=(1, 1), height=H.HEIGHT)
        with mock.patch.object(c, "_at_rest", return_value=True):
            return c._travel(obs, loc, 11.0, fine=lambda probe: 400.0 + d)    # the rope d screen px from the character

    def test_second_press(self):
        self.assertNotEqual(self.tick(2.0, [2.0]).state, "CLIMB")    # the missed spot
        self.assertNotEqual(self.tick(3.0, [2.0]).state, "CLIMB")    # farther out on its side
        self.assertEqual(self.tick(1.0, [2.0]).state, "CLIMB")       # nearer the centre, same marker cell
        self.assertEqual(self.tick(-2.0, [2.0]).state, "CLIMB")      # across it
        self.assertNotEqual(self.tick(0.0, [0.0]).state, "CLIMB")    # a miss at the centre: any other spot
        self.assertEqual(self.tick(-1.0, [0.0]).state, "CLIMB")

    def test_third_press_against_both_misses(self):
        self.assertEqual(self.tick(1.0, [3.0, -2.0]).state, "CLIMB")
        self.assertNotEqual(self.tick(-2.0, [3.0, -2.0]).state, "CLIMB")
        self.assertNotEqual(self.tick(3.0, [3.0, -2.0]).state, "CLIMB")
        self.assertEqual(self.tick(-1.0, [3.0, -2.0]).state, "CLIMB")

    def test_not_ok_taps_toward_the_centre(self):
        it = self.tick(2.0, [2.0])
        self.assertEqual(it.action, "tap_right", it.reason)          # the rope is to the right: toward / across it


class TestEndBound(unittest.TestCase):
    """the retry moves only inside the existing platform-end bound: the next cell lies toward an end of the start
    platform (its span patched to end `room` px beside the rope) - without room for a tap from rest the tap is refused
    (the existing abandon), never sent; with room it is sent."""

    def retry(self, end_px, cal=None):
        leg, _ = max(down_legs(FSOE), key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))
        c = H.Run(FSOE, leg, 0.0, 0.0, 0, v=8.0, cal=cal).ctl
        t = leg.x + 1 + (cal or 0.0)
        m = int(t) + 0.5                                           # the character in the target's own cell, missed
        c.attempts, c._refused = 1, []
        c._tried = [(m - 1 + k, None) for k in (0, 1, 2, 3)]       # (map cells) every cell to the right tried: left
        obs = SimpleNamespace(marker=(m, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                        box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=leg.start, x=m - 1, offset=(1, 1), height=H.HEIGHT)
        at = leg.x - (t - m)                                       # the character, in the rope's geometry frame
        with mock.patch.object(c, "_at_rest", return_value=True), \
                mock.patch.object(c.world, "span_at", return_value=(at - end_px, at + 30.0)):
            return c._travel(obs, loc, 11.0, fine=lambda probe: None)

    def test_no_room_no_tap(self):
        it = self.retry(2.6)                                       # 2.6 - 2.5 (uncertainty) < 8 x 0.15 (tap reach)
        self.assertEqual(it.recovered, "abandoned", it.reason)
        self.assertIn("end of platform", it.reason)

    def test_room_tap(self):
        it = self.retry(5.0)
        self.assertEqual(it.action, "tap_left", it.reason)

    def test_a_refused_cell_turns_to_the_other_neighbour(self):
        """review m-3: the nearer neighbour lies toward an end without room for a tap - the other neighbour next, not
        the abandon; the refused cell is never chosen again in this visit."""
        leg, _ = max(down_legs(FSOE), key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))
        c = H.Run(FSOE, leg, 0.0, 0.0, 0, v=8.0).ctl
        t = leg.x                                                  # the bare prior, map coordinates
        w = int(t) + 0.5                                           # the character in the target's own cell, missed
        c.attempts, c._tried, c._refused = 1, [(w, None)], []
        first = c._next_cell(t, w)
        side, other = ("left", "right") if first < w else ("right", "left")
        obs = SimpleNamespace(marker=(w + 1, 100.5), player=SimpleNamespace(x=400.0, feet_y=450.0,
                                                                            box=(393, 390, 407, 405)), t=11.0)
        loc = Loc("PLATFORM", platform=leg.start, x=w, offset=(1, 1), height=H.HEIGHT)
        at = leg.x - (t - w)
        span = (at - 2.6, at + 30.0) if side == "left" else (at - 30.0, at + 2.6)
        with mock.patch.object(c, "_at_rest", return_value=True), \
                mock.patch.object(c.world, "span_at", return_value=span):
            it = c._travel(obs, loc, 11.0, fine=lambda probe: None)
            self.assertIsNone(it.recovered, it.reason)
            self.assertIn("another cell", it.reason)
            self.assertEqual(c._refused, [first])
            it = c._travel(obs, loc, 11.1, fine=lambda probe: None)
            self.assertEqual(it.action, "tap_" + other, it.reason)


class TestClosedLoopVisits(unittest.TestCase):
    """SIMULATED closed loop with retries (a missed press goes through Controller._failed): every down visit presses at
    most 3 times, never twice from the same spot (the character's TRUE position at the press, harness truth), never
    falls; a look-alike structure (decoy, 35 px from the rope) costs at most one extra press."""

    @staticmethod
    def presses(run):
        rows = run.log
        return [r[1] for p, r in zip(rows, rows[1:]) if r[3] == "CLIMB" and p[3] != "CLIMB"]

    def test_visits(self):
        n = 0
        for mid in (FSOE, "104040001"):
            for leg, span in down_legs(mid):
                for dx in (-3.0, 2.0):
                    for bias in (-1.4, -0.9, 0.0):
                        for s in (0, 1):
                            r = H.Run(mid, leg, dx, bias, s, v=11.5 if s else 8.0, retries=True, timing="measured")
                            out, why = r.run(40.0)
                            p = self.presses(r)
                            self.assertNotEqual(out, "FELL", (mid, leg.rope, dx, bias, s, why))
                            self.assertLessEqual(len(p), DOWN_PRESSES, (mid, leg.rope, dx, bias, s))
                            self.assertFalse([(a, b) for i, a in enumerate(p) for b in p[i + 1:] if abs(a - b) < 0.05],
                                             (mid, leg.rope, dx, bias, s, p))
                            n += 1
        self.assertGreater(n, 30)

    def test_a_false_hint_costs_at_most_one_press(self):
        leg, span = max(down_legs(FSOE), key=lambda ls: min(ls[0].x - ls[1][0], ls[1][1] - ls[0].x))
        for s in range(3):
            for dx in (-3.0, 3.0):
                r = H.Run(FSOE, leg, dx, 0.0, s, decoy_px=35.0, retries=True)
                out, why = r.run(40.0)
                self.assertEqual(out, "GRAB", (s, dx, why))
                self.assertLessEqual(r.misses, 1, (s, dx, why))


if __name__ == "__main__":
    unittest.main()
