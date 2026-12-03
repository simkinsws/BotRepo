"""RegistrationOffset's full search when the edge correlation ties between two map positions (2026-12-04,
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md).

At the Monkey Swamp I spawn the edge correlation scores the true position 0.1769 and a competing one (-27, -8) 0.1766
(gap 0.000-0.002 over 306 frames). The live start gate got the competing side on every tick: (-28, -10), score 0.0, so it
refused input. The art-peak confirmation separates the two (1.0 vs 0.0) but only ran around the edge winner. Now, when
that winner scores below the carry-over level, the other DISTINCT coarse regions get the SAME art steps and confirmation
(thresholds unchanged); an alternative is used only if all confirmed alternatives name one offset.

Fixture: one decoded frame of that session's own recording, minimap crop (5, 71, 154, 204), saved losslessly as
poc_out/p10_live/ms1_spawn_minimap.png. The live state is reproduced WITHOUT reordering anything: the same picture with
small Gaussian noise (sigma 1, seed 17; sigma 2, seed 7) makes the real, unchanged edge search pick the competing side,
exactly the live gate's (-28, -10) / 0.0 (17 of 60 noisy variants did, poc_out/registration_tie)."""
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from msbot import geometry as G
from msbot import geometry_catalog as GC
from msbot.smart_patrol.localize import CARRY_MIN_FE, FLOOR_OK, RegistrationOffset

SPAWN = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\p10_live\ms1_spawn_minimap.png")
MS1 = "107000401"


def provider(mid):
    e = GC.Catalog(GC.ROOT).maps[mid]
    return RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])


def noisy(crop, sigma, seed):
    n = np.random.default_rng(seed).normal(0, sigma, crop.shape)
    return np.clip(crop.astype(np.float32) + n, 0, 255).astype(np.uint8)


def old_register(crop, geo, step=2, art_x=3):
    """the full search as it was before 2026-12-04 (frozen copy, sized=True): the reference for the default output."""
    A, T = G._edges(crop), geo["edges"]; dxs, dys = G.search_range(crop.shape, geo)
    coarse = [(c, dx, dy) for dy in dys[::step] for dx in dxs[::step] if (c := G._corr(A, T, dx, dy)) is not None]
    cand = {(dx + i, dy + j) for _, dx, dy in sorted(coarse, reverse=True)[:3]
            for i in range(-step, step + 1) for j in range(-step, step + 1)}
    grid = sorted(((dx, dy) for dx, dy in cand if dx in dxs and dy in dys), key=lambda o: (o[1], o[0]))
    best = (-2.0, 0, 0)
    for dx, dy in grid:
        c = G._corr(A, T, dx, dy)
        if c is not None and c > best[0]:
            best = (c, dx, dy)
    if art_x and best[0] > -2.0:
        _, dx0, dy = best
        scores = {dx: s for dx in range(dx0 - art_x, dx0 + art_x + 1) if (s := G.art_corr(crop, geo, dx, dy)) is not None}
        if scores:
            dx = max(scores, key=scores.get); c = G._corr(A, T, dx, dy)
            best = (c if c is not None else best[0], dx, dy)
    return best


def old_result(reg, crop):
    """what RegistrationOffset returned for a full search before 2026-12-04."""
    return reg._peak(crop, *old_register(crop, reg.geo)[1:])


@unittest.skipUnless(SPAWN.exists(), "MS1 spawn minimap fixture not available")
class TestSpawnTie(unittest.TestCase):
    def setUp(self):
        self.crop = cv2.imread(str(SPAWN))

    def test_the_edge_correlation_ties_between_two_map_positions(self):
        reg = provider(MS1); A, T = G._edges(self.crop), reg.geo["edges"]
        true = max(G._corr(A, T, dx, dy) for dx in range(-3, 2) for dy in range(0, 5))
        wrong = max(G._corr(A, T, dx, dy) for dx in range(-29, -24) for dy in range(-10, -5))
        self.assertLess(abs(true - wrong), 0.005, (true, wrong))

    def test_default_output_equals_the_old_full_search(self):
        reg = provider(MS1)
        for crop in (self.crop, cv2.flip(self.crop, 1), noisy(self.crop, 1.0, 17), noisy(self.crop, 3.0, 5)):
            new = G.register(crop, reg.geo, sized=True, step=2, art_x=3)
            self.assertEqual(new, old_register(crop, reg.geo))
            self.assertEqual(G.register(crop, reg.geo, sized=True, step=2, art_x=3, regions=True)[0], new)

    def test_regions_are_distinct_and_include_both_positions(self):
        reg = provider(MS1)
        for crop in (self.crop, noisy(self.crop, 1.0, 17)):
            cands = G.register(crop, reg.geo, sized=True, step=2, art_x=3, regions=True)
            self.assertEqual(len({c[1:] for c in cands}), len(cands))
            self.assertLessEqual(len(cands), 1 + G.REGIONS)
            pos = cands
            self.assertTrue(any(abs(dx - 0) <= 3 and abs(dy - 1) <= 2 for _, dx, dy in pos), cands)      # true
            self.assertTrue(any(abs(dx + 27) <= 2 and abs(dy + 8) <= 2 for _, dx, dy in pos), cands)     # competing

    def test_live_state_from_the_real_search_is_now_confirmed(self):
        """noise flips the unchanged edge search to the competing side: the old code returned the live gate's reading,
        the new one the true offset - and the start gate's 6 frames confirm."""
        for sigma, seed in ((1.0, 17), (2.0, 7)):
            crop = noisy(self.crop, sigma, seed); reg = provider(MS1)
            self.assertEqual(old_result(reg, crop), (-28, -10, 0.0), (sigma, seed))
            dx, dy, conf = reg(crop)
            self.assertEqual((dx, dy), (1, 1), (sigma, seed)); self.assertGreaterEqual(conf, FLOOR_OK)
            self.assertEqual((reg.votes[(1, 1)], reg.last, reg.registrations), (1, (1, 1), 1))
            gate = [provider(MS1)(crop) for _ in range(6)]                # a fresh full search per gate frame
            self.assertEqual(sum(o[2] >= FLOOR_OK for o in gate), 6)

    def test_confirmed_edge_winner_is_kept_and_no_art_is_spent_on_other_regions(self):
        reg = provider(MS1); peaks = []; orig = reg._peak
        reg._peak = lambda *a, **k: peaks.append(a[1:]) or orig(*a, **k)
        reg._art_x = mock.Mock(side_effect=AssertionError("art_x_peak must not run"))
        out = reg(self.crop)
        self.assertEqual(out, old_result(provider(MS1), self.crop))
        self.assertEqual(len(peaks), 1)                                           # only today's winner was evaluated
        self.assertEqual((dict(reg.votes), reg.last), ({out[:2]: 1}, out[:2]))

    def test_unconfirmed_result_is_unchanged_when_no_region_confirms(self):
        """wrong maps: nothing confirms, and the returned (dx, dy, score) is exactly the old single-winner result (the
        registration continuity carry-over and the logs see the same values as before)."""
        for other in GC.Catalog(GC.ROOT).maps:
            if other == MS1:
                continue
            for crop in (self.crop, noisy(self.crop, 1.0, 17)):
                reg = provider(other); new = reg(crop)
                self.assertLess(new[2], FLOOR_OK, other)
                self.assertEqual(new, old_result(provider(other), crop), other)
                self.assertEqual((dict(reg.votes), reg.last), ({}, None), other)


class TestFailClosed(unittest.TestCase):
    """the fallback's two fail-closed rules, with the search and the art stubbed (no recordings needed)."""

    def make(self, winner_conf, alt_peaks):
        with mock.patch("msbot.geometry.load_files"):
            reg = RegistrationOffset("geometry", "minimap")
        cands = [(0.2, 0, 0)] + [(0.2, 10 * (i + 1), 0) for i in range(len(alt_peaks))]
        reg._reg = lambda *a, regions=False, **k: cands if regions else cands[0]
        reg._art_x = lambda crop, geo, dx, dy, r: dx
        table = {(0, 0): (0, 0, winner_conf)} | {(10 * (i + 1), 0): p for i, p in enumerate(alt_peaks)}
        reg._peak = lambda crop, dx, dy, rx=1, ry=2: table[(dx, dy)]
        return reg

    def test_one_confirmed_alternative_is_used(self):
        self.assertEqual(self.make(0.0, [(10, 1, 1.0), (20, 0, 0.1)])(np.zeros((4, 4, 3), np.uint8)), (10, 1, 1.0))

    def test_two_different_confirmed_offsets_keep_the_old_result(self):
        reg = self.make(0.0, [(10, 1, 1.0), (20, 0, 0.9)])
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (0, 0, 0.0))
        self.assertEqual((dict(reg.votes), reg.last), ({}, None))

    def test_two_regions_confirming_the_same_offset_count_as_one(self):
        self.assertEqual(self.make(0.0, [(10, 1, 0.9), (10, 1, 1.0)])(np.zeros((4, 4, 3), np.uint8)), (10, 1, 1.0))

    def test_a_winner_at_the_carry_over_level_is_returned_unchanged(self):
        """a 0.70-0.80 winner (a dip at the last offset, carried over by the localizer) is never replaced."""
        for w in (CARRY_MIN_FE, 0.79):
            reg = self.make(w, [(10, 1, 1.0)])
            self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (0, 0, w))
            self.assertEqual((dict(reg.votes), reg.last), ({}, None))


if __name__ == "__main__":
    unittest.main()
