"""M1 "Start-up readiness" (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_DECISION_2026-12-04.md, section 8;
contract decisions: M1_STARTUP_READINESS_REPORT.md section 1). Closed loop, SIMULATED: the existing mock
(tests/smart_patrol_sim.SimGame, with the marker / key delay options) -> SmartPatrolSession -> real InputEngine on a
fake keyboard (tests/test_smart_patrol_stage2.run_keys), in the session tool's production configuration.

The historical failure (batch_20261204-074140, Monkey Swamp I): a RECOGNIZED character standing on platform 13 between
rope 10 (ending above it) and rope 11 (going down from it). The localizer read ROPE on 165 of 174 ticks, the start-up
calibration never took its 20 samples, the start-up steps and the Step 1 probe walked back and forth, and a probe 'down'
on a false "neither walk moved" grabbed rope 11 into the swamp grass (the 3 s 'character lost' stop, correct). The mock
without delay hides it; with one tick of marker or key delay today's code reproduces it (E3 of the decision report)."""
import dataclasses
import itertools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.smart_patrol import profile as PROFILE  # noqa: E402
from msbot.smart_patrol.controller import SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits  # noqa: E402
from msbot.smart_patrol.localize import Localizer  # noqa: E402
from msbot.smart_patrol.response import Response  # noqa: E402

MS1, FSOE = "107000401", "100040000"
MS1_MARKER_H = 3.66            # minimap px: the marker height the unchanged calibration establishes at the MS1 spawn
STARTS = [104.0 + 0.5 * k for k in range(12)]          # platform 13 between rope 10 (x 103.6) and rope 11 (x 109.9)
DELAYS = ((0, 0), (1, 0), (1, 1))                      # (marker_lag, key_lag) in ticks
ACTIVE_S = 15.0                                         # a valid standing start establishes its platform within this


def production(combat=True, located_walk=True, jump_grab=True, stand_jump_grab=True, validate=False, seconds=1e9):
    """the ONE production profile (msbot/smart_patrol/profile.py, which the session tool calls) with the switches of
    batch_20261204-074140: combat, located walk, J2. (The farm configuration's potion keys come from the map's saved
    settings, not from the profile.)"""
    return PROFILE.product(combat=combat, validate=validate, jump_grab=jump_grab, stand_jump_grab=stand_jump_grab,
                           located_walk=located_walk, seconds=seconds)


def run(mid, game, seconds, **prof):
    cfg, ex, lim = production(**prof)
    g, ctl, ses, kb, eng, recs = T.run_keys(mid, 1, seconds, cfg=cfg, exec_cfg=ex, limits=lim, game=game)
    return g, ctl, ses, recs


def before_platform(recs):
    """(rows before the first established platform, that row) - the row is None if none was established."""
    k = next((i for i, r in enumerate(recs) if r.get("platform") is not None), len(recs))
    return recs[:k], (recs[k] if k < len(recs) else None)


def vertical(r):
    toks = set((r.get("action") or "").split("+"))
    return bool({"up", "down"} & set(r.get("held") or ())) or bool({"up", "down", "jump", "jump_up"} & toks)


def rung_starts(rows):
    return [r for r in rows if r.get("recovered") in ("startup step", "probe")]


class TestRecognizedStandingBesideRopes(unittest.TestCase):
    """S1 / T1: the MS1 spawn. Fails on the base commit (checkpoint-pre-m1-startup) with one tick of delay."""

    def test_ms1_spawn_between_ropes_10_and_11(self):
        for ml, kl in DELAYS:
            for x0 in STARTS:
                with self.subTest(lag=(ml, kl), x=x0):
                    g = S.SimGame(MS1, 1, start=(13, x0), quantize=True, marker_h=MS1_MARKER_H, n_monsters=0,
                                  marker_lag=ml, key_lag=kl)
                    g, ctl, ses, recs = run(MS1, g, 20.0)
                    pre, first = before_platform(recs)
                    self.assertIsNotNone(first, "no platform established")
                    self.assertEqual(first["platform"], 13)
                    self.assertLessEqual(first["t"], ACTIVE_S)
                    self.assertFalse([r["t"] for r in pre if vertical(r)], "a vertical key before the platform")
                    self.assertFalse([r["t"] for r in pre if r["game_rope"] is not None or r["game_platform"] != 13],
                                     "the character left platform 13 before activation")


class TestHangingAndStandingAtShortRopes(unittest.TestCase):
    """S2 / T2 (contract 1.1): FSoE ladder 2 / rope 3 (11.5 px, platform 14 -> 8)."""

    def test_hanging_low_two_none_walks_then_one_down_then_calibrated(self):
        for ml, kl in ((0, 0), (1, 1)):
            for rope in (2, 3):
                r = S.SimGame(FSOE, 1).w.links[rope]
                for d in (2.0, 5.0, 8.0):                     # a floor within H_MIN..H_MAX below: R-walk
                    with self.subTest(lag=(ml, kl), rope=rope, d=d):
                        g = S.SimGame(FSOE, 1, quantize=True, grab_px=0.15, start_rope=(rope, r["bottom"] - d),
                                      n_monsters=0, marker_lag=ml, key_lag=kl)
                        g, ctl, ses, recs = run(FSOE, g, 25.0)
                        pre, first = before_platform(recs)
                        self.assertIsNotNone(first, "no platform established")
                        st = rung_starts(pre)
                        downs = [k for k, x in enumerate(st) if x["action"] == "down"]
                        self.assertEqual(len(downs), 1, [(x["t"], x["action"]) for x in st])
                        self.assertGreaterEqual(downs[0], 2, [(x["t"], x["action"]) for x in st])
                        self.assertTrue(all(x["action"] in ("left", "right") for x in st[:downs[0]]))
                        self.assertIn("descent attempt", st[downs[0]]["reason"])
                        self.assertTrue([x for x in pre if "downward response observed" in (x.get("reason") or "")])
                        self.assertFalse(g.violations)

    def test_hanging_high_two_none_walks_then_one_down_then_calibrated(self):
        """(formerly test_hanging_high_nothing_to_stand_on_climbs_down_first, the R-geo rung: 'down' first because no
        floor lay within H_MAX below. M1 completion, contract change: no floor below the marker is not proof of hanging -
        a STANDING marker shows none at a platform end (S10, 07a21ff) - so a hanging-high start also needs the R-walk's
        behavioural evidence first: two 'none' walks at the same spot, then ONE 'down' (I3).)"""
        for ml, kl in ((0, 0), (1, 1)):
            for rope in (2, 3):
                r = S.SimGame(FSOE, 1).w.links[rope]
                with self.subTest(lag=(ml, kl), rope=rope):       # no floor within H_MAX below the marker
                    g = S.SimGame(FSOE, 1, quantize=True, grab_px=0.15, start_rope=(rope, r["bottom"] - 11.0),
                                  n_monsters=0, marker_lag=ml, key_lag=kl)
                    g, ctl, ses, recs = run(FSOE, g, 25.0)
                    pre, first = before_platform(recs)
                    self.assertIsNotNone(first, "no platform established")
                    st = rung_starts(pre)
                    downs = [k for k, x in enumerate(st) if x["action"] == "down"]
                    self.assertEqual(len(downs), 1, [(x["t"], x["action"]) for x in st])
                    self.assertGreaterEqual(downs[0], 2, [(x["t"], x["action"]) for x in st])
                    self.assertTrue(all(x["action"] in ("left", "right") for x in st[:downs[0]]))
                    self.assertIn("descent attempt", st[downs[0]]["reason"])
                    self.assertTrue([x for x in pre if "downward response observed" in (x.get("reason") or "")])
                    self.assertFalse(g.violations)

    def test_standing_beside_a_rope_bottom_or_top_never_a_vertical_key(self):
        w = S.SimGame(FSOE, 1).w
        for ml, kl in ((0, 0), (1, 1)):
            for rope in (2, 3):
                r = w.links[rope]
                for p, dx in ((r["bottom_platform"], -2.0), (r["bottom_platform"], 2.0), (r["top_platform"], -1.0),
                              (r["top_platform"], 1.0)):
                    with self.subTest(lag=(ml, kl), rope=rope, platform=p, dx=dx):
                        g = S.SimGame(FSOE, 1, quantize=True, grab_px=0.15, start=(p, r["x"] + dx), n_monsters=0,
                                      marker_lag=ml, key_lag=kl)
                        g, ctl, ses, recs = run(FSOE, g, 20.0)
                        pre, first = before_platform(recs)
                        self.assertIsNotNone(first, "no platform established")
                        self.assertEqual(first["platform"], p)
                        self.assertLessEqual(first["t"], ACTIVE_S)
                        self.assertFalse([x["t"] for x in pre if vertical(x)], "a vertical key before the platform")
                        self.assertFalse([x["t"] for x in pre if x["game_rope"] is not None])


class TestExhaustion(unittest.TestCase):
    """T4: no sample possible anywhere (the marker 7 px above its floor: outside the calibration band), both walks
    blocked, no rope reading: bounded cycles, then the FUNCTIONAL stop - never a vertical key."""

    @staticmethod
    def blocked_start(mid, h):
        """the first open-ground spot of the mock region where NO floor lies in the calibration band below a marker h px
        above its floor (a floor piece in the band would calibrate) and no rope is near."""
        g = S.SimGame(mid, 1)
        L = Localizer(g.j)
        for p in sorted(g.region):
            for a, b in g.w.spans[p]:
                for k in range(int((b - a - 2.0) / 0.5) + 1):
                    x = a + 1.0 + 0.5 * k
                    gy = g.w.surface_y(p, x) - h
                    if L.calibration_floor(x, gy) is None and not L.near_rope(x, gy) and L.floor_below(x, gy)[0] <= 10:
                        return p, x
        raise AssertionError("no blocked start")

    def test_functional_stop_without_a_vertical_key(self):
        p, x = self.blocked_start(FSOE, 7.0)
        for ml, kl in ((0, 0), (1, 1)):
            with self.subTest(lag=(ml, kl)):
                g = S.SimGame(FSOE, 1, start=(p, x), quantize=True, marker_h=7.0, n_monsters=0, marker_lag=ml,
                              key_lag=kl)
                g.walls = {(p, "left"): x, (p, "right"): x}
                g, ctl, ses, recs = run(FSOE, g, 40.0)
                self.assertTrue((ctl.latched or "").startswith("recovery exhausted (functional stop"), ctl.latched)
                self.assertFalse([r["t"] for r in recs if vertical(r)])
                stop = next(r["t"] for r in recs if r["state"] == "LATCHED")
                self.assertFalse([r["t"] for r in recs if r["t"] > stop and r["held"]])
                self.assertIsNone(next((r for r in recs if r["platform"] is not None), None))


def hanging_check_game(mid, rope, d, ml=0, kl=0):
    """the hanging-start check's mock settings (poc_readiness/hanging_start_mock_check.py): marker quantized, grab
    tolerance 0.15, registration bias +1 px, hanging d px above the bottom of `rope`."""
    r = S.SimGame(mid, 1).w.links[rope]
    g = S.SimGame(mid, 1, quantize=True, grab_px=0.15, start_rope=(rope, r["bottom"] - d),
                  **({"marker_lag": ml, "key_lag": kl} if (ml, kl) != (0, 0) else {}))
    o0 = g.observe
    g.observe = lambda o0=o0: (lambda o, off, mv: (o, (off[0] + 1, off[1], off[2]), mv))(*o0())
    return g


HANGING_CFG = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True)     # the hanging check's configuration


def run_hanging(mid, g, seconds=30.0):
    _, ctl, ses, _, _, recs = T.run_keys(mid, 1, seconds, HANGING_CFG, game=g,
                                         limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None))
    return ctl, recs


class TestStandingAtAPlatformEndBesideARope(unittest.TestCase):
    """M1 completion, defect 1 (S10, measured on 07a21ff): a STANDING start at a platform's stored end beside a rope.
    The quantized / biased marker lies just past the stored end, so no floor lies within H_MIN..H_MAX below it and the
    localizer reads ROPE: missing floor evidence is NOT proof of hanging. 07a21ff pressed 'down' at rung A of every cycle
    (R-geo; the base too, rescued only by the separate Step 1 probe's walks) and ended in the functional stop. Contract
    S2(b) / I3: a standing start gets no vertical key; it walks and calibrates."""

    STARTS = (("105050000", 7, 93.6), ("101040001", 9, 28.7), ("105050300", 11, 104.8), ("107000401", 10, 85.6),
              ("107000401", 14, 113.7))                    # S10 starts at a stored end (s10_final.json, 07a21ff)

    def test_no_vertical_key_and_active_on_the_start_platform(self):
        for ml, kl in ((0, 0), (1, 1)):
            for mid, p, x in self.STARTS:
                with self.subTest(lag=(ml, kl), map=mid, p=p, x=x):
                    g = S.SimGame(mid, 1, start=(p, x), quantize=True, n_monsters=0, marker_lag=ml, key_lag=kl)
                    g, ctl, ses, recs = run(mid, g, 16.0)
                    pre, first = before_platform(recs)
                    self.assertFalse([r["t"] for r in pre if vertical(r)], "a vertical key before the platform")
                    self.assertIsNotNone(first, f"no platform established ({ctl.latched})")
                    self.assertEqual(first["platform"], p)
                    self.assertLessEqual(first["t"], ACTIVE_S)
                    self.assertFalse([r["t"] for r in pre if r["game_rope"] is not None or r["game_platform"] != p])


class TestHangingStartLandingAtAPlatformEnd(unittest.TestCase):
    """M1 completion, defect 1 after a successful descent (hanging check, 07a21ff): MS1 rope 7 ends 0.5 px from platform
    10's stored end. The first 'down' landed the character there; 07a21ff then pressed 'down' twice more on the STANDING
    character (R-geo at every cycle) and ended in the functional stop, where the base walked and calibrated."""

    def test_one_down_then_calibrated(self):
        for d in (2.0, 5.0, 8.0):
            with self.subTest(d=d):
                g = hanging_check_game(MS1, 7, d)
                ctl, recs = run_hanging(MS1, g)
                pre, first = before_platform(recs)
                downs = [x for x in rung_starts(pre) if x["action"] == "down"]
                self.assertIsNotNone(first, f"no platform established ({ctl.latched})")
                self.assertEqual(len(downs), 1, [(x["t"], x["reason"][:60]) for x in downs])
                self.assertFalse(g.violations)


class TestCalibrationProgressThroughoutTheEpisode(unittest.TestCase):
    """M1 completion, defect 2 (hanging check at one tick of delay, 07a21ff): after the R-walk descent a walk moved onto
    a sloped floor; the quantized height above the floor changed by 1.1 px, so the stance was not set, and 07a21ff started
    the next walk while the calibration was taking samples (11 of 20) - the 'moved' walks used the budget and the
    functional stop came at 8.0 s. The base never stepped while samples arrived. Rule: no start-up rung starts while the
    calibration owner (Localizer.sample_t) took a sample within startup_wait_s - at the opening AND before every rung.
    (The spy checks that invariant, not the cause; the decisive part is the behaviour - calibrated - which fails on
    07a21ff. The tick on which a walk sets the stance: TestTheTickTheStanceIsSet, review F1/F4.)"""

    CASES = (("105050300", 13), ("107000401", 5))

    def test_calibrates_and_no_rung_starts_while_samples_arrive(self):
        from unittest import mock
        from msbot.smart_patrol.controller import Controller
        orig = Controller._start_rung
        for mid, rope in self.CASES:
            for d in (2.0, 5.0, 8.0):
                with self.subTest(map=mid, rope=rope, d=d):
                    seen = []

                    def spy(ctl, ep, cause, kind, *a, **k):      # (rope, rope_x, limit, gx, gy, now, why)
                        now = a[5]
                        st = ctl.loc.sample_t
                        if cause == "startup" and st is not None and now - st < ctl.cfg.startup_wait_s:
                            seen.append((round(now, 2), kind, round(now - st, 2)))
                        return orig(ctl, ep, cause, kind, *a, **k)
                    with mock.patch.object(Controller, "_start_rung", spy):
                        ctl, recs = run_hanging(mid, hanging_check_game(mid, rope, d, 1, 1))
                    self.assertFalse(seen, "a start-up rung while the calibration took samples")
                    self.assertIsNotNone(ctl.platform, ctl.latched)


class TestTheTickTheStanceIsSet(unittest.TestCase):
    """M1 completion, review F1 (0be6f2e): on the tick a walk's result sets ('stand', None), locate has already run
    without that stance, so in a rope zone no sample is taken; a wait that read only sample_t let the next rung - or the
    functional stop - come on that very tick, where the calibration samples from the next tick on (the removed rung 1
    had held there). The wait asks the calibration's own rule, Localizer.samples_here, with the current stance.
    Behaviour only (review F4): calibrated, the start platform, no extra vertical key."""

    def test_hanging_starts_landing_at_a_platform_end_calibrate(self):
        for d in (2.0, 5.0, 8.0, 12.0, 16.0):        # MS1 rope 4: C3 (2 / 5 / 8) and hanging-high (12 / 16), delay (0, 0)
            with self.subTest(d=d):
                g = hanging_check_game(MS1, 4, d)
                ctl, recs = run_hanging(MS1, g)
                pre, first = before_platform(recs)
                self.assertIsNotNone(first, f"no platform established ({ctl.latched})")
                self.assertEqual(len([x for x in rung_starts(pre) if x["action"] == "down"]), 1)
                self.assertFalse(g.violations)

    def test_standing_starts_where_the_first_walk_sets_the_stance(self):
        for x in (154.3, 154.8):                     # S10 105050000 p15 at delay (1, 1): active on 07a21ff, not 0be6f2e
            with self.subTest(x=x):
                g = S.SimGame("105050000", 1, start=(15, x), quantize=True, n_monsters=0, marker_lag=1, key_lag=1)
                g, ctl, ses, recs = run("105050000", g, 16.0)
                pre, first = before_platform(recs)
                self.assertFalse([r["t"] for r in pre if vertical(r)], "a vertical key before the platform")
                self.assertIsNotNone(first, f"no platform established ({ctl.latched})")
                self.assertEqual(first["platform"], 15)
                self.assertLessEqual(first["t"], ACTIVE_S)


class TestAWalkFromAQuantizedPlatformEnd(unittest.TestCase):
    """M1 completion (S10 on 84330cc, delay (1, 1); the base and 07a21ff fail them too): a short platform inside a rope
    zone. The delayed first walk reaches the platform's stored end, where the QUANTIZED marker (drawn on whole
    minimap pixels) lies just past that end: no floor under the pixel's centre. The stance judge required one platform
    below both ends of a walk at the centre only, so the walk back from that end never set ('stand', None) - or
    cleared it where the first walk had set it; no sample is possible in the rope zone without it, and three 'moved'
    cycles ended in the functional stop at 4.0 s (in the mock, which stops a walk at a stored end). Missing
    floor evidence at a platform end is NOT evidence of not standing either: the judge reads the floors over the
    marker pixel's extent (Localizer.floors_in_pixel, the floors_at_height rule). Contract S2(b): no vertical key;
    active on the start platform."""

    STARTS = (("105050000", 15, 156.3), ("105050000", 15, 157.8), ("105050000", 15, 158.3), ("105050000", 5, 98.2),
              ("105050000", 5, 100.7), ("105050300", 5, 55.1))    # s10_completion.json: not active at (1, 1)

    def test_active_on_the_start_platform_without_a_vertical_key(self):
        for mid, p, x in self.STARTS:
            with self.subTest(map=mid, p=p, x=x):
                g = S.SimGame(mid, 1, start=(p, x), quantize=True, n_monsters=0, marker_lag=1, key_lag=1)
                g, ctl, ses, recs = run(mid, g, 16.0)
                pre, first = before_platform(recs)
                self.assertFalse([r["t"] for r in pre if vertical(r)], "a vertical key before the platform")
                self.assertIsNotNone(first, f"no platform established ({ctl.latched})")
                self.assertEqual(first["platform"], p)
                self.assertLessEqual(first["t"], ACTIVE_S)
                self.assertFalse([r["t"] for r in pre if r["game_rope"] is not None or r["game_platform"] != p])
                self.assertFalse(g.violations)


class TestTheStanceJudgeOverTheMarkerPixel(unittest.TestCase):
    """Review 3 of the pixel rule: the stance judge alone, on scripted Responses (no mock). 105050000 platform 15: its
    stored floor ends at x 158.4 (floor y 93.6, nearly level; 93.12 at x 155.5). The readings of the S10 trace (x 156.3
    at (1, 1)): a settled walk left from (158.5, 89.5), 0.1 px past the end, to (155.5, 88.5) sets ('stand', None) -
    the pixel [158.0, 159.0] covers the platform (the centre does not: on 84330cc nothing was set). Negative cases: a
    floor-relative height change of 2 px, and a walk that did not move (a hanging character cannot walk). Not pinned
    here (pre-existing, review 3): the floor test has no depth limit - a platform far below both ends also matches -
    so the evidence against hanging is the walk that moved and settled, not the floor test."""

    def judge(self, x0, y0, x1, y1, key="left"):
        from msbot.farm.config import FarmConfig
        from msbot.smart_patrol.controller import Controller, Episode
        c = Controller(S.geojson("105050000"), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
        r = Response(key, x0, y0, 0.0)
        r.feed(x1, y1, True, 0.1)
        r.release(0.1)
        for k in range(1, 4):
            r.feed(x1, y1, True, 0.1 + 0.1 * k)
        ep = Episode(0.0)
        ep.act, ep.resp = ["startup", "walk", key, 0.0, 1.0, (x1, y1), 0.1, None, None], r
        self.assertEqual(r.phase, "done")
        c._judge_rung(ep)
        return r.result, c.stance

    def test_a_walk_from_just_past_the_stored_end_sets_the_stance(self):
        self.assertEqual(self.judge(158.5, 89.5, 155.5, 88.5), ("moved", ("stand", None)))

    def test_a_floor_relative_height_change_of_two_px_sets_nothing(self):
        self.assertEqual(self.judge(158.5, 89.5, 155.5, 91.5)[1], None)

    def test_a_walk_that_did_not_move_sets_nothing(self):
        self.assertEqual(self.judge(158.5, 89.5, 158.5, 89.5), ("none", None))


class TestResponse(unittest.TestCase):
    """S3 / T3: the action-result tracker on scripted marker sequences (map coordinates, one reading per 0.1 s tick).
    A walk 'right' from x 50; the key is released at t 0.4."""

    def walk(self, xs, valid=None, release_at=4, key="right"):
        r = Response(key, 50.0, 30.0, 0.0)
        for k, x in enumerate(xs, start=1):
            r.feed(x, 30.0, True if valid is None else valid[k - 1], 0.1 * k)
            if k == release_at:
                r.release(0.1 * k)
        return r

    def test_i_first_change_on_the_rungs_last_tick_is_moved(self):
        r = self.walk([50, 50, 50, 51, 51, 51, 51])
        self.assertEqual((r.phase, r.result, r.settled), ("done", "moved", True))

    def test_ii_first_change_one_or_two_ticks_after_the_release_is_moved(self):
        for xs in ([50, 50, 50, 50, 51, 51, 51, 51], [50, 50, 50, 50, 50, 51, 51, 51, 51]):
            with self.subTest(xs=xs):
                r = self.walk(xs)
                self.assertEqual((r.phase, r.result, r.settled), ("done", "moved", True))

    def test_iii_a_one_pixel_flicker_that_returns_is_none(self):
        r = self.walk([50, 51, 50, 50, 50, 50, 50])
        self.assertEqual((r.phase, r.result, r.settled), ("done", "none", True))

    def test_iv_a_sensing_gap_inside_the_rung_is_unknown_never_none(self):
        r = self.walk([50, 50, 50, 50, 50, 50, 50], valid=[True, False, True, True, True, True, True])
        self.assertEqual((r.phase, r.result), ("done", "unknown"))

    def test_deadline_without_settling_is_unknown_and_against_the_key_is_unknown(self):
        r = self.walk([50, 50, 50, 50] + [50 + 0.5 * k for k in range(1, 16)], key="left")   # drifts right: no settle
        self.assertEqual((r.phase, r.result, r.settled), ("done", "unknown", False))

    def test_a_walk_that_changes_the_height_fell_and_down_moves_down(self):
        r = Response("right", 50.0, 30.0, 0.0)
        for k, y in enumerate([30, 31, 32, 32, 32, 32], start=1):
            r.feed(50.0, y, True, 0.1 * k)
            if k == 2:
                r.release(0.2)
        self.assertEqual(r.result, "fell")
        d = Response("down", 50.0, 30.0, 0.0)
        for k, y in enumerate([30, 31, 31, 31, 31], start=1):
            d.feed(50.0, y, True, 0.1 * k)
            if k == 1:
                d.release(0.1)
        self.assertEqual(d.result, "moved")

    def test_an_interruption_while_acting_releases_and_is_unknown(self):
        r = Response("left", 50.0, 30.0, 0.0)
        r.feed(49.0, 30.0, True, 0.1)
        r.invalidate(0.15)
        for k in range(2, 6):
            r.feed(49.0, 30.0, True, 0.1 * k)
        self.assertEqual((r.phase, r.result), ("done", "unknown"))


class TestProductionProfile(unittest.TestCase):
    """T5: msbot/smart_patrol/profile.product equals the session tool's former inline construction (its lines 530-536
    and the summary's jump_grab), field by field, for every flag combination."""

    def test_field_by_field_every_flag_combination(self):
        for combat, validate, jg, sjg, lw in itertools.product((False, True), repeat=5):
            for seconds in (60.0, 300.0):
                with self.subTest(combat=combat, validate=validate, jump_grab=jg, stand_jump_grab=sjg, located=lw,
                                  seconds=seconds):
                    want = (SmartPatrolConfig(enabled=True, movement_only=not combat, jump_grab=jg or sjg,
                                              stand_jump_grab=sjg, validate_transitions=validate, located_walk=lw),
                            ExecConfig(allow_attack=combat), SessionLimits(max_seconds=seconds))
                    got = PROFILE.product(combat=combat, validate=validate, jump_grab=jg, stand_jump_grab=sjg,
                                          located_walk=lw, seconds=seconds)
                    for w, g in zip(want, got):
                        self.assertIs(type(g), type(w))
                        for f in dataclasses.fields(w):
                            self.assertEqual(getattr(g, f.name), getattr(w, f.name), f.name)
        self.assertEqual(PROFILE.product(combat=False)[2], SessionLimits())


LAB = Path(__file__).resolve().parents[1] / "data_lab/lab_batches"
MS1_S2_LOG = LAB / "batch_20261203-194315/s01/session_20261203-194316/session.jsonl"   # beside vine 10, stepped
FAILED_LOG = LAB / "batch_20261204-074140/s01/session_20261204-074141/session.jsonl"   # the failed MS1 start
DIRECT_LOG = LAB / "batch_20261204-070255/s01/session_20261204-070256/session.jsonl"   # MS1 upper platform 7


class TestStartupCheck(unittest.TestCase):
    """Step 7: session_checks.startup - L1 class and L2 from a session log (measurement only)."""

    @unittest.skipUnless(MS1_S2_LOG.exists() and FAILED_LOG.exists() and DIRECT_LOG.exists(), "lab logs not available")
    def test_recorded_starts(self):
        from msbot.smart_patrol import session_checks as SC
        s = SC.startup(SC._rows(MS1_S2_LOG))
        self.assertEqual((s["l1"], s["active_after_s"], s["platform"], s["l2"]), ("needs movement", 5.326, 13, "pass"))
        self.assertEqual(s["l1_rope_rows"], s["l1_valid_rows"])           # every valid start row read 'at a rope'
        s = SC.startup(SC._rows(FAILED_LOG))                               # the probe pressed 'down' while standing
        self.assertEqual((s["l1"], s["active_after_s"], s["l2"]), ("needs movement", None, "fail"))
        self.assertGreater(s["vertical_key_ticks_before_activation"], 0)
        self.assertEqual(s["descent_ticks_before_activation"], 0)
        self.assertGreater(s["descent_px_before_activation"], 10.0)       # the vine descent into the grass (review:
        #                                                                   no accepted transition marks it a level change)
        s = SC.startup(SC._rows(DIRECT_LOG))
        self.assertEqual((s["l1"], s["platform"], s["l2"]), ("direct", 7, "pass"))
        self.assertLess(s["descent_px_before_activation"], 1.0)

    def test_descent_rungs_are_listed_apart(self):
        from msbot.smart_patrol import session_checks as SC
        row = lambda t, **k: dict(dict(t=t, state="PAUSED", loc=["ROPE", None, None, 2, None, ""], held=[],  # noqa: E731
                                       action=None, reason="calibrating marker height: the character is at a rope",
                                       platform=None, level_change=None), **k)
        rows = [row(0.1), row(2.1, state="RECOVER", action="down", held=["down"],
                              reason="start-up: on rope 2 (nothing to stand on ...): climbing down to platform 0"),
                row(2.2, state="RECOVER", action="down", held=["down"], reason="start-up descent attempt down (0.1 s)"),
                row(4.0, state="WAIT", loc=["PLATFORM", 0, None, None, None, ""], platform=0, reason="no monster")]
        s = SC.startup(rows)
        self.assertEqual((s["l1"], s["descent_ticks_before_activation"], s["vertical_key_ticks_before_activation"],
                          s["active_after_s"], s["l2"]), ("needs movement", 2, 0, 4.0, "pass"))
        rows[2]["reason"] = "probe 1.3: position rope for 2.0 s: down (neither walk moved the character)"
        self.assertEqual(SC.startup(rows)["l2"], "fail")                   # any other vertical key before activation
        rows[2].update(reason="walking", action="right+jump", held=["right"])
        self.assertEqual(SC.startup(rows)["l2"], "fail")                   # a jump too (review MINOR-4)


if __name__ == "__main__":
    unittest.main()
