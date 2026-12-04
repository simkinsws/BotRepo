"""M1 "Start-up readiness" (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_DECISION_2026-12-04.md, section 8;
contract decisions: M1_STARTUP_READINESS_REPORT.md section 1). Closed loop, SIMULATED: the existing mock
(tests/smart_patrol_sim.SimGame, with the marker / key delay options) -> SmartPatrolSession -> real InputEngine on a
fake keyboard (tests/test_smart_patrol_stage2.run_keys), in the session tool's production configuration.

The historical failure (batch_20261204-074140, Monkey Swamp I): a RECOGNIZED character standing on platform 13 between
rope 10 (ending above it) and rope 11 (going down from it). The localizer read ROPE on 165 of 174 ticks, the start-up
calibration never took its 20 samples, the start-up steps and the Step 1 probe walked back and forth, and a probe 'down'
on a false "neither walk moved" grabbed rope 11 into the swamp grass (the 3 s 'character lost' stop, correct). The mock
without delay hides it; with one tick of marker or key delay today's code reproduces it (E3 of the decision report)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.smart_patrol.controller import SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits  # noqa: E402

MS1, FSOE = "107000401", "100040000"
MS1_MARKER_H = 3.66            # minimap px: the marker height the unchanged calibration establishes at the MS1 spawn
STARTS = [104.0 + 0.5 * k for k in range(12)]          # platform 13 between rope 10 (x 103.6) and rope 11 (x 109.9)
DELAYS = ((0, 0), (1, 0), (1, 1))                      # (marker_lag, key_lag) in ticks
ACTIVE_S = 15.0                                         # a valid standing start establishes its platform within this


def production(combat=True, located_walk=True, jump_grab=True, stand_jump_grab=True, validate=False, seconds=1e9):
    """the session tool's configuration (tools/smart_patrol_session.py) as batch_20261204-074140 ran it: combat,
    located walk, J2. (The farm configuration's potion keys come from the map's saved settings, not from this.)"""
    return (SmartPatrolConfig(enabled=True, movement_only=not combat, jump_grab=jump_grab or stand_jump_grab,
                              stand_jump_grab=stand_jump_grab, validate_transitions=validate,
                              located_walk=located_walk),
            ExecConfig(allow_attack=combat), SessionLimits(max_seconds=seconds))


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

    def test_hanging_high_nothing_to_stand_on_climbs_down_first(self):
        for ml, kl in ((0, 0), (1, 1)):
            for rope in (2, 3):
                r = S.SimGame(FSOE, 1).w.links[rope]
                with self.subTest(lag=(ml, kl), rope=rope):       # no floor within H_MAX below: R-geo, no walk first
                    g = S.SimGame(FSOE, 1, quantize=True, grab_px=0.15, start_rope=(rope, r["bottom"] - 11.0),
                                  n_monsters=0, marker_lag=ml, key_lag=kl)
                    g, ctl, ses, recs = run(FSOE, g, 25.0)
                    pre, first = before_platform(recs)
                    self.assertIsNotNone(first, "no platform established")
                    st = rung_starts(pre)
                    self.assertTrue(st and st[0]["action"] == "down", [(x["t"], x["action"]) for x in st])
                    self.assertIn("nothing to stand on", st[0]["reason"])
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

    def test_functional_stop_without_a_vertical_key(self):
        for ml, kl in ((0, 0), (1, 1)):
            with self.subTest(lag=(ml, kl)):
                g = S.SimGame(FSOE, 1, quantize=True, marker_h=7.0, n_monsters=0, marker_lag=ml, key_lag=kl)
                p, x = g.s.platform, g.s.x
                g.walls = {(p, "left"): x, (p, "right"): x}
                g, ctl, ses, recs = run(FSOE, g, 40.0)
                self.assertTrue((ctl.latched or "").startswith("recovery exhausted (functional stop"), ctl.latched)
                self.assertFalse([r["t"] for r in recs if vertical(r)])
                stop = next(r["t"] for r in recs if r["state"] == "LATCHED")
                self.assertFalse([r["t"] for r in recs if r["t"] > stop and r["held"]])
                self.assertIsNone(next((r for r in recs if r["platform"] is not None), None))


if __name__ == "__main__":
    unittest.main()
