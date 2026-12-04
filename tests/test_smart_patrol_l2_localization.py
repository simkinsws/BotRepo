"""L2 (2026-12-02): localization reliability - recorded positions only (marker + registration offset as logged live).

  calibration band  a standing calibration sample measures the nearest floor whose gap lies in the measured marker-
                    height band (CAL_MIN..CAL_MAX), so a small floor piece just under the marker is not taken for the
                    floor the character stands on (FSoE ground under piece 9: lab cycle sessions 2-3)
  marker pixel      the floor-at-height test spans the marker pixel's x extent, so a standing character on a steep
                    slope is not 'between surfaces' for a frame (FSoE platform 14 beside ladder rope 2: T2 / L1 live)
Negatives: a marker clearly off the floor stays UNCERTAIN; level floors are unchanged; a hanging start keeps its
start-up step (the walk-target search keeps the broad range)."""
import sys
import unittest
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.localize import CAL_MAX, CAL_MIN, Localizer  # noqa: E402

CAT = GC.Catalog(GC.ROOT)
GEO = {m: geograph.load(GC.ROOT / CAT.maps[m]["json"]) for m in ("100040000", "105050000")}
FSOE_OFF = (1, -53, 0.9)


def calibrated(h=4.1, mid="100040000"):
    L = Localizer(GEO[mid]); L.gaps = deque([h] * 20, maxlen=300)
    return L


def start(mid, marker, off, seconds=4.0):
    """a fresh controller fed one recorded frame (as poc_readiness/start_sweep.py): CAL / WALK / CLIMB / NONE."""
    c = Controller(GEO[mid], FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
    for k in range(int(seconds * 10)):
        o = Observation(frame_id=k, t=0.1 * k, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))
        it = c.tick(o, (off[0], off[1], 0.9), None, 0.1 * k)
        if it.recovered == "startup step":
            return ("CLIMB" if it.action == "down" else "WALK"), c
        if c.platform is not None:
            return "CAL", c
    return "NONE", c


def start_rungs(mid, marker, off, seconds=12.0):
    """the start-up rungs (their keys) a fresh controller starts on one recorded frame, up to the first 'down', a latch
    or a platform (open loop: the frame never moves)."""
    c = Controller(GEO[mid], FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
    seq = []
    for k in range(int(seconds * 10)):
        t = round(0.1 * k, 3)
        o = Observation(frame_id=k, t=t, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))
        it = c.tick(o, (off[0], off[1], 0.9), None, t)
        ep = c.episode
        if ep is not None and ep.act is not None and ep.act[3] == t:           # a rung started on this tick
            seq.append(ep.act[2])
        if seq[-1:] == ["down"] or it.state == "LATCHED" or c.platform is not None:
            break
    return seq


class TestMarkerPixelOnSlopes(unittest.TestCase):
    def test_standing_on_the_steep_slope_beside_the_ladder_reads_the_platform(self):
        L = calibrated(4.1)
        for mk in ((84.5, 84.5), (83.5, 85.5)):                          # 'between surfaces' live in T2 and L1
            loc = L.locate(mk, FSOE_OFF)
            self.assertEqual((loc.status, loc.platform), ("PLATFORM", 14), mk)
        for mk in ((73.5, 70.5), (71.5, 68.5)):                          # platform 8's slope (L1 live, paused)
            self.assertEqual(L.locate(mk, FSOE_OFF).platform, 8, mk)

    def test_a_marker_clearly_off_the_floor_stays_uncertain(self):
        L = calibrated(4.1)
        loc = L.locate((120.5, 99.5), FSOE_OFF)                          # level ground, 1.6 px off the height
        self.assertEqual(loc.status, "UNCERTAIN"); self.assertIn("between surfaces", loc.reason)
        self.assertEqual(L.locate((120.5, 97.5), FSOE_OFF).platform, 0)  # at the height: the ground

    def test_the_marker_pixel_widens_only_by_the_slope_across_it(self):
        L = calibrated(4.1)
        for gx, gy in ((119.5, 150.5), (83.5, 137.5), (72.5, 123.5)):        # nearly level ground, two steep slopes
            gap = lambda x, p: next(g for g, q in L.floors_below(x, gy) if q == p)            # noqa: E731
            for p, d in L.floors_at_height(gx, gy, 4.1).items():
                c = abs(gap(gx, p) - 4.1)
                half = max(abs(gap(gx - 0.5, p) - gap(gx, p)), abs(gap(gx + 0.5, p) - gap(gx, p)))
                self.assertLessEqual(d, c + 1e-9)                                # never worse than the centre
                self.assertGreaterEqual(d, c - half - 1e-9)                      # better by at most half a pixel of slope


class TestCalibrationBand(unittest.TestCase):
    def test_the_band_skips_a_floor_piece_just_under_the_marker(self):
        L = Localizer(GEO["100040000"])
        gx, gy = 55.5 - 1, 99.5 + 53                                     # lab cycle session 2: under piece 9
        self.assertEqual(L.floor_below(gx, gy)[1], 9)                    # the nearest floor: the piece
        g, p = L.calibration_floor(gx, gy)
        self.assertEqual(p, 0); self.assertTrue(CAL_MIN <= g <= CAL_MAX)

    def test_a_start_under_the_piece_calibrates_on_the_ground_with_a_real_height(self):
        for mk, off in (((55.5, 99.5), (1, -53)), ((52.5, 99.5), (1, -54)), ((55.5, 99.5), (1, -54))):
            out, c = start("100040000", mk, off)
            self.assertEqual(out, "CAL", mk)
            self.assertEqual(c.platform, 0, mk)                           # not piece 9 (the live sessions' 1.2 px)
            self.assertTrue(3.5 <= c.loc.height() <= 5.5, (mk, c.loc.height()))

    def test_hanging_starts_walk_twice_then_descend(self):
        """recorded ON a ladder (M2-V runs, Ant Tunnel I). Formerly test_hanging_starts_keep_their_start_up_outcome:
        WALK at (1,-8) (2,-5) (2,-18), a direct CLIMB down (the R-geo rung: no floor within H_MIN..H_MAX below) at (1,-9)
        (1,-12) (2,-11), as on the pre-L2 code (9875f4b). M1 completion, contract change: no floor below the marker is not
        evidence of hanging (a standing marker shows none at a platform end), so every start walks first; on the ladder
        neither walk moves (the recorded frame), and the bounded descent attempt follows - the hanging start still
        descends, after both walks (I3)."""
        for off in ((1, -8), (2, -5), (2, -18), (1, -9), (1, -12), (2, -11)):
            seq = start_rungs("105050000", (100.5, 52.5), off)
            self.assertEqual(len(seq), 3, (off, seq))
            self.assertEqual({seq[0], seq[1]}, {"left", "right"}, (off, seq))     # walk A, then walk B the other way
            self.assertEqual(seq[2], "down", (off, seq))


if __name__ == "__main__":
    unittest.main()
