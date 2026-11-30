"""Provisional start height (2026-11-30, user-approved, D70): a start calibrated at one standing spot is confirmed by
other positions before the height protection (032c069) locks it.

Real evidence (The Forest South of Ellinia, same start spot at the sloped top end of the rope bridge):
  - runs 1 and 2: start marker y 86.5 -> height 4.65; the bridge walks fine;
  - runs 3, 3b, 3c: start marker y 85.5 (one whole marker pixel) -> height 5.65, then protected; on the lower bridge
    the floor gaps (3.6-4.2) fall outside BAND -> 'between surfaces'; 3b and 3c paused for good at x 75.5 until F12.
Rule (Localizer.locate): one spot sampled MIN_N times is ONE measurement. Until CONFIRM_POSITIONS other positions on a
floor within BAND have been seen, the median of the start and those positions decides; if it differs from the start by
more than the estimator's 0.5 px, the height is re-established there. Afterwards the protection applies unchanged."""
import unittest

from msbot import geometry_catalog as GC
from msbot.smart_patrol import geograph
from msbot.smart_patrol.localize import CONFIRM_POSITIONS, MIN_N, Localizer
from tests.test_smart_patrol_edge_recovery import OUT, fresh, replay

RUNS_BAD = [OUT / "m3g_run3b_operator_session_20261130-165109", OUT / "m3g_run3c_operator_session_20261130-165138"]
RUNS_GOOD = [OUT / "m3g_run1_session_20261130-161148", OUT / "m3g_run2_session_20261130-162159"]
STALL_T = 4.36                                             # 3b and 3c: 'between surfaces' at the bridge, live until F12
DXY = (1, -53, 0.9)


def localizer():
    return Localizer(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["100040000"]["json"]))


def stand(L, marker, n=MIN_N + 5):
    for _ in range(n):
        L.locate(marker, DXY)


@unittest.skipUnless(all(d.exists() for d in RUNS_BAD + RUNS_GOOD), "M3-G session logs not available")
class TestRecorded(unittest.TestCase):
    def test_the_bridge_stall_is_gone(self):
        for d in RUNS_BAD:
            ctl, out = replay(d, validate=False)
            for r, it, _ in out:
                if r["t"] < STALL_T and fresh(r):              # the walk down the bridge, as live
                    self.assertEqual((it.state, it.action), (r["state"], r["action"]), (d.name, r["t"]))
            at = [(r, it, l) for r, it, l in out if r["t"] >= STALL_T]
            self.assertTrue(at)
            r, it, l = at[0]                                  # live: PAUSED 'between surfaces' from here to F12
            self.assertEqual((l.status, l.platform), ("PLATFORM", 14), d.name)
            self.assertEqual((it.state, it.action), ("SEARCH", "left"), d.name)
            self.assertAlmostEqual(ctl.loc.height(), 4.68, delta=0.1)            # 5.65 re-established
            self.assertIsNone(ctl.loc._start)                                     # confirmed: protection applies

    def test_good_starts_are_unchanged(self):
        for d in RUNS_GOOD:
            ctl, out = replay(d, validate=False)
            self.assertEqual({l.height for _, _, l in out if l is not None and l.height is not None}, {4.65}, d.name)


class TestRule(unittest.TestCase):
    def test_a_start_one_marker_pixel_off_is_re_established_by_other_positions(self):
        L = localizer()
        stand(L, (83.5, 85.5))                               # the run-3 start: 5.65
        self.assertAlmostEqual(L.height(), 5.65, places=2)
        for mk in ((83.5, 86.5), (82.5, 87.5), (80.5, 88.5)):  # walking down the bridge (gaps 4.65, 4.49, 4.70)
            L.locate(mk, DXY)
        self.assertAlmostEqual(L.height(), 4.68, delta=0.05)
        self.assertIsNone(L._start)

    def test_a_good_start_is_confirmed_and_kept(self):
        L = localizer()
        stand(L, (83.5, 86.5))                               # the run-1/2 start: 4.65
        before = list(L.gaps)
        for mk in ((82.5, 87.5), (80.5, 88.5), (78.5, 89.5)):
            L.locate(mk, DXY)
        self.assertAlmostEqual(L.height(), 4.65, delta=0.02)
        self.assertEqual(list(L.gaps)[:len(before)], before)  # nothing replaced
        self.assertIsNone(L._start)

    def test_the_start_spot_alone_never_confirms_and_far_floors_do_not_count(self):
        L = localizer()
        stand(L, (83.5, 85.5))
        stand(L, (83.5, 85.5), 50)                           # standing longer at the same spot
        self.assertIsNotNone(L._start)
        L.locate((83.5, 88.5), DXY)                          # 2.65: more than BAND below the start height
        self.assertEqual(L._start[1], {})
        self.assertAlmostEqual(L.height(), 5.65, places=2)

    def test_after_confirmation_the_protection_applies(self):
        L = localizer()
        stand(L, (83.5, 85.5))
        for mk in ((83.5, 86.5), (82.5, 87.5), (80.5, 88.5)):
            L.locate(mk, DXY)
        h = L.height()
        stand(L, (83.5, 85.5), 200)                          # long standing where the floor reads 1 px off
        self.assertAlmostEqual(L.height(), h, places=6)

    def test_seeded_heights_have_no_provisional_state(self):
        L = localizer(); L.gaps.extend([4.65] * 30)          # how the unit tests establish a height
        L.locate((83.5, 85.5), DXY)
        self.assertIsNone(L._start)
        self.assertEqual(CONFIRM_POSITIONS, 3)


if __name__ == "__main__":
    unittest.main()
