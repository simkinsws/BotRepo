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
exactly the live gate's (-28, -10) / 0.0 (17 of 60 noisy variants did, poc_out/registration_tie).

Second stage (TestEdgeNotDiscriminative): when no edge region confirms, the distinct peaks of the art correlation itself
(geometry.art_candidates, one FFT map of the existing art_corr) are confirmed the same way - 15 recorded MS1 frames on
which the true region was outside every edge region (poc_out/registration_tie/fixtures)."""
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


def development_maps():
    """the catalog maps placed by hand for development (not bulk-imported by msbot.map_import, 2026-12-06): the
    wrong-map evidence below was established on them; the imported maps' wrong-map rejection is not measured here."""
    from msbot.map_import import IMPORT_DIR
    return [m for m, e in GC.Catalog(GC.ROOT).maps.items() if not e["json"].startswith(f"source/{IMPORT_DIR}/")]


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
        reg._art_cands = mock.Mock(side_effect=AssertionError("the art stage must not run"))
        out = reg(self.crop)
        self.assertEqual(out, old_result(provider(MS1), self.crop))
        self.assertEqual(len(peaks), 1)                                           # only today's winner was evaluated
        self.assertEqual((dict(reg.votes), reg.last), ({out[:2]: 1}, out[:2]))

    def test_unconfirmed_result_is_unchanged_when_no_region_confirms(self):
        """wrong maps: nothing confirms, and the returned (dx, dy, score) is exactly the old single-winner result (the
        registration continuity carry-over and the logs see the same values as before)."""
        for other in development_maps():
            if other == MS1:
                continue
            for crop in (self.crop, noisy(self.crop, 1.0, 17)):
                reg = provider(other); new = reg(crop)
                self.assertLess(new[2], FLOOR_OK, other)
                self.assertEqual(new, old_result(provider(other), crop), other)
                self.assertEqual((dict(reg.votes), reg.last), ({}, None), other)


FIX = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\registration_tie\fixtures")


def fixtures():
    import json
    return [(m["file"], cv2.imread(str(FIX / m["file"]))) for m in json.loads((FIX / "fixtures.json").read_text())]


@unittest.skipUnless((FIX / "fixtures.json").exists(), "MS1 edge-failure fixtures not available")
class TestEdgeNotDiscriminative(unittest.TestCase):
    """the 15 recorded MS1 frames (lab videos of batches 20261203-194315 and 224103; their live sessions held (1, 1))
    on which a fresh full search failed before AND after the tie fix: the true region ranked 13th-34th on the edge
    coarse grid, outside every region. The art-correlation stage finds it; the same confirmation confirms it."""

    @classmethod
    def setUpClass(cls):
        cls.frames = fixtures()

    def test_fifteen_frames_failed_before_and_are_confirmed_now(self):
        import json
        self.assertEqual(len(self.frames), 15)
        current = {m["file"]: tuple(m["current"]) for m in json.loads((FIX / "fixtures.json").read_text())}
        for name, crop in self.frames:
            old = old_result(provider(MS1), crop)
            self.assertLess(old[2], FLOOR_OK, name)                                # the old full search failed
            tie_only = provider(MS1); tie_only._art_cands = lambda *a, **k: []     # = checkpoint 2961a56 (tie fix)
            self.assertEqual(tie_only(crop), current[name], name)                   # ... failed too, as recorded
            reg = provider(MS1); dx, dy, conf = reg(crop)
            self.assertEqual((dx, dy), (1, 1), name); self.assertGreaterEqual(conf, FLOOR_OK, name)
            self.assertEqual((reg.votes[(1, 1)], reg.last), (1, (1, 1)), name)

    def test_the_art_map_is_art_corr_at_every_offset(self):
        reg = provider(MS1); rng = np.random.default_rng(0)
        for name, crop in self.frames[:2] + [(None, cv2.imread(str(SPAWN)))]:
            dxs, dys = G.search_range(crop.shape, reg.geo); A = G.art_corr_map(crop, reg.geo, dxs, dys)
            self.assertEqual(A.shape, (len(dys), len(dxs)))
            for _ in range(150):
                dx, dy = int(rng.choice(list(dxs))), int(rng.choice(list(dys)))
                ref, v = G.art_corr(crop, reg.geo, dx, dy), A[dys.index(dy), dxs.index(dx)]
                if ref is None:
                    self.assertTrue(np.isnan(v), (name, dx, dy))
                else:
                    self.assertAlmostEqual(ref, v, places=5, msg=(name, dx, dy))

    def test_art_candidates_are_distinct_and_led_by_the_true_offset(self):
        reg = provider(MS1)
        for name, crop in self.frames:
            c = G.art_candidates(crop, reg.geo)
            self.assertEqual(c[0][1:], (1, 1), name)
            self.assertLessEqual(len(c), G.REGIONS)
            for i, a in enumerate(c):
                for b in c[i + 1:]:
                    self.assertTrue(abs(a[1] - b[1]) > 4 or abs(a[2] - b[2]) > 4, (name, a, b))

    def test_wrong_maps_are_not_confirmed_and_unchanged_on_these_frames(self):
        for name, crop in self.frames[::5]:
            for other in development_maps():
                if other != MS1:
                    new = provider(other)(crop)
                    self.assertLess(new[2], FLOOR_OK, (name, other))
                    self.assertEqual(new, old_result(provider(other), crop), (name, other))


class TestArtMapRules(unittest.TestCase):
    """art_corr_map's None rules, on synthetic pictures (no recordings): fewer than 50 art pixels, no variance, and
    offsets without any overlap are NaN exactly where art_corr returns None; elsewhere the same value."""

    def geo(self, art):
        return dict(art=art, edges=np.zeros(art.shape[:2], np.float32))

    def check(self, crop, geo, dxs, dys):
        A = G.art_corr_map(crop, geo, dxs, dys)
        for i, dy in enumerate(dys):
            for j, dx in enumerate(dxs):
                ref = G.art_corr(crop, geo, dx, dy)
                if ref is None:
                    self.assertTrue(np.isnan(A[i, j]), (dx, dy, A[i, j]))
                else:
                    self.assertAlmostEqual(A[i, j], ref, places=5, msg=(dx, dy))

    def test_small_art_uniform_crop_and_no_overlap(self):
        rng = np.random.default_rng(1)
        crop = rng.integers(0, 255, (30, 40, 3)).astype(np.uint8)
        small = np.zeros((20, 20, 3), np.uint8); small[5:11, 5:12] = rng.integers(1, 255, (6, 7, 3))   # 42 art px
        big = np.zeros((20, 20, 3), np.uint8); big[2:18, 2:18] = rng.integers(1, 255, (16, 16, 3))
        rng_x, rng_y = range(-45, 50, 7), range(-40, 40, 7)                     # includes offsets with no overlap
        self.check(crop, self.geo(small), rng_x, rng_y)
        self.check(crop, self.geo(big), rng_x, rng_y)
        self.check(np.full((30, 40, 3), 90, np.uint8), self.geo(big), rng_x, rng_y)    # no variance
        A = G.art_corr_map(crop, self.geo(small), rng_x, rng_y)
        self.assertTrue(np.isnan(A).all())                                     # never 50 art pixels
        self.assertTrue(np.isfinite(G.art_corr_map(crop, self.geo(big), range(0, 5), range(0, 5))).all())

    def test_cache_keeps_only_the_latest_crop_shape(self):
        rng = np.random.default_rng(2); geo = self.geo(rng.integers(1, 255, (20, 20, 3)).astype(np.uint8))
        for shape in ((30, 40, 3), (31, 40, 3), (30, 40, 3)):
            crop = rng.integers(0, 255, shape).astype(np.uint8)
            self.check(crop, geo, range(-5, 6), range(-5, 6))
            self.assertEqual(geo["_art_map"][0], shape[:2])


class TestFailClosed(unittest.TestCase):
    """the fallback's fail-closed rules, with the search and the art stubbed (no recordings needed)."""

    def make(self, winner_conf, alt_peaks, art_peaks=()):
        with mock.patch("msbot.geometry.load_files"):
            reg = RegistrationOffset("geometry", "minimap")
        cands = [(0.2, 0, 0)] + [(0.2, 10 * (i + 1), 0) for i in range(len(alt_peaks))]
        reg._reg = lambda *a, regions=False, **k: cands if regions else cands[0]
        reg._art_x = lambda crop, geo, dx, dy, r: dx
        arts = [(0.5, 100 + 10 * i, 5) for i in range(len(art_peaks))]
        self.art_calls = []
        reg._art_cands = lambda *a, **k: self.art_calls.append(1) or arts
        table = ({(0, 0): (0, 0, winner_conf)} | {(10 * (i + 1), 0): p for i, p in enumerate(alt_peaks)}
                 | {(100 + 10 * i, 5): p for i, p in enumerate(art_peaks)})
        reg._peak = lambda crop, dx, dy, rx=1, ry=2: table[(dx, dy)]
        return reg

    def test_one_confirmed_art_candidate_is_used_when_no_edge_region_confirms(self):
        reg = self.make(0.0, [(10, 1, 0.2)], [(101, 6, 1.0), (110, 5, 0.1)])
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (101, 6, 1.0))
        self.assertEqual((dict(reg.votes), reg.last), ({(101, 6): 1}, (101, 6)))

    def test_two_different_confirmed_art_candidates_keep_the_old_result(self):
        reg = self.make(0.0, [], [(101, 6, 1.0), (110, 5, 0.9)])
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (0, 0, 0.0))
        self.assertEqual((dict(reg.votes), reg.last), ({}, None))

    def test_the_art_stage_runs_only_when_no_edge_region_confirms(self):
        reg = self.make(0.0, [(10, 1, 1.0)], [(101, 6, 1.0)])
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (10, 1, 1.0)); self.assertEqual(self.art_calls, [])
        reg = self.make(0.0, [(10, 1, 1.0), (20, 0, 0.9)], [(101, 6, 1.0)])          # ambiguous edge regions
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (0, 0, 0.0)); self.assertEqual(self.art_calls, [])
        reg = self.make(0.9, [], [(101, 6, 1.0)])                                      # winner confirmed
        self.assertEqual(reg(np.zeros((4, 4, 3), np.uint8)), (0, 0, 0.9)); self.assertEqual(self.art_calls, [])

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
