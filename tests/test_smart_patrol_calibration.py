"""Self-calibrated descents (2026-11-30): this session's coarse x offset is learned from its own climbs; down legs aim at
the corrected estimate and search the screen only within CAL_WINDOW_MINIMAP_PX of it. Up legs and the uncalibrated
phase are unchanged. Evaluation: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/climb_offset_eval.py (2 maps).

Measured basis: while climbing, the game holds the character at the rope's x; marker x - (rope x + dx) is consistent
within a map (Ant Tunnel I: ropes 0, 2, 3 at different x, heights and camera dy) but differs between maps (about -0.65
vs -1.35 minimap px) - so it is learned per session, never assumed. Derivation and validation use DIFFERENT recordings:
Ant Tunnel I offsets from the bot sessions, validated on the manual recordings; The Forest South of Ellinia offsets
from the climbs BEFORE the validated frames of the same recording."""
import json
import statistics
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import cv2

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol import rope_screen as RS
from msbot.smart_patrol.controller import CAL_WINDOW_MINIMAP_PX, Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Localizer
from msbot.smart_patrol.navigator import Leg

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
AT1, FSOE = "105050000", "100040000"
RUN_C = OUT / "o3_runC_session_20261130-131632"            # bot: ladder 3 climbed 4 -> 7 (hang rule), rope 2 climbs
DESCENT = OUT / "o3_descent_session_20261130-140801"       # bot: ladder-3 descent from platform 7 (failed live)
R2 = OUT / "movement_105050000_20261130_083611"            # manual recording, labelled stills
O4 = OUT / "movement_105050000_20261130_134117"            # manual down presses (ladder 3 / rope 5 tops)
O5 = OUT / "movement_100040000_20261130_142419"            # second map, manual, labelled stills
HAVE = all(p.exists() for p in (RUN_C, DESCENT, R2, O4, O5))


def ropes(mid):
    return {r["i"]: r for r in Localizer(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"])).g["ropes"]}


def rows(d):
    return {r["frame"]: r for r in map(json.loads, (d / "observations.jsonl").read_text(encoding="utf8").splitlines())}


def session(d):
    return [r for r in map(json.loads, (d / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]


def controller(validate=True):
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[AT1]["json"])
    return Controller(geo, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                          validate_transitions=validate))


def step(ctl, r, k, fine):
    mk, off, px = tuple(r["marker"]), tuple(r["offset"]), r["player_x"]
    o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                    player=PlayerObs(px, 450.0, (int(px) - 7, 390, int(px) + 8, 405), 1.0, "left"),
                    player_status=Status.OK, marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
    return ctl.tick(o, (off[0], off[1], 0.9), None, r["t"], fine)


def learned_from_run_c():
    """replay run C's ladder-3 approach and climb (12.25-17.2 s) through the REAL localizer; return the controller."""
    ctl = controller(); r3 = ctl.world.links[3]
    ctl.platform, ctl.cand = 4, (4, 3); ctl.nav.arrive(4); ctl.loc.gaps.extend([4.14] * 30)
    ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 12.25, 0, Leg(3, r3["x"], "up", 4, 7, "up")
    for k, r in enumerate(session(RUN_C)):
        if 12.25 <= r["t"] <= 17.2:
            sr = r["screen_rope"]
            it = step(ctl, r, k, lambda leg, _sr=sr: _sr["x"] if _sr and _sr.get("x") is not None else None)
            if it.accepted_level_change:
                break
    return ctl, it


def climb_offsets_before(d, mid, t_end):
    """marker-only climbs (>= 4 samples, same marker x, y monotonic over >= 2 px, at a rope) before t_end."""
    rp = ropes(mid); seq = [r for r in map(json.loads, (d / "observations.jsonl").read_text(encoding="utf8").splitlines())
                            if r.get("marker") and r.get("registration") and r["elapsed"] < t_end]
    out, run = [], []
    for r in seq + [None]:
        if r is not None and run and r["marker"][0] == run[-1]["marker"][0]:
            run.append(r); continue
        if len(run) >= 4:
            ys = [x["marker"][1] for x in run]
            if (ys == sorted(ys) or ys == sorted(ys, reverse=True)) and max(ys) - min(ys) >= 2:
                m, dx, dy = run[0]["marker"], run[0]["registration"][0], run[0]["registration"][1]
                near = [q for q in rp.values() if abs(q["x"] + dx - m[0]) <= 1.5 and q["top"] - 2 <= m[1] - dy <= q["bottom"] + 2]
                if near:
                    q = min(near, key=lambda q: abs(q["x"] + dx - m[0])); out.append(m[0] - (q["x"] + dx))
        run = [r] if r is not None else []
    return out


def calibrated_target(img, r, rope_x, c):
    """exactly what the controller asks for a calibrated down leg (the leg x corrected by c, the narrow window): the
    screen HINT (None without a reading) and the calibrated estimate. v016 N-b (one climbable rule): a hint only chooses
    the first press; the estimate is the target of every later press (and of the first one without a hint)."""
    obs = NS(player=NS(x=r["player_x"], feet_y=r["feet_y"]), marker=tuple(r["marker"]))
    leg = NS(x=rope_x + c, direction="down", window=CAL_WINDOW_MINIMAP_PX)
    est = r["player_x"] + (rope_x + c + r["registration"][0] - r["marker"][0]) * 16.0
    h = RS.entry_hit(img, obs, tuple(r["registration"][:2]), leg, 16.0)
    return (None if h is None else float(h.x)), est


@unittest.skipUnless(HAVE, "recordings not available")
class TestClimbOffsetIsLearnedFromClimbs(unittest.TestCase):
    def test_a_real_ladder_climb_gives_the_offset(self):
        ctl, it = learned_from_run_c()
        self.assertEqual(it.accepted_level_change, (4, 7))
        self.assertTrue(ctl.climb_offsets)
        self.assertAlmostEqual(ctl.climb_offset(), -0.9, delta=0.01)      # marker 98.5 - (98.4 + dx 1)

    def test_no_climb_no_offset_and_up_legs_ignore_it(self):
        self.assertIsNone(controller().climb_offset())
        # O2 run 3's real ladder-3 climb (direct), replayed WITH a learned offset: every decision equals the log
        o2 = OUT / "o2_run3_session_20261130-120036"
        ctl = controller(); r3 = ctl.world.links[3]
        ctl.platform, ctl.cand = 4, (4, 3); ctl.nav.arrive(4); ctl.loc.gaps.extend([4.14] * 30)
        ctl.climb_offsets = [-0.9] * 10
        ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 18.39, 0, Leg(3, r3["x"], "up", 4, 7, "up")
        n = 0
        for k, r in enumerate(session(o2)):
            if r["t"] < 18.39:
                continue
            sr = r["screen_rope"]
            it = step(ctl, r, k, lambda leg, _sr=sr: _sr["x"] if _sr and _sr.get("x") is not None else None)
            self.assertEqual((it.state, it.action), (r["state"], r["action"]), r["t"]); n += 1
            if it.accepted_level_change:
                break
        self.assertEqual(it.accepted_level_change, (4, 7)); self.assertGreater(n, 20)


@unittest.skipUnless(HAVE, "recordings not available")
class TestCalibratedTopEntryOnHeldOutStills(unittest.TestCase):
    """Derived on some recordings, validated on others. Success = inside the measured down-grab windows (rope <= 5 px,
    ladder centre <= 10 px; ASSUMED midpoints of the measured yes / no distances)."""

    def at1_cases(self):
        rr, r4 = rows(R2), rows(O4)
        out = [(R2, rr[f], rope, kind, t) for f, rope, kind, t in
               ((116, 0, "ladder", 370.5), (327, 0, "ladder", 372.5), (325, 0, "ladder", 372.5), (420, 1, "ladder", 372.0),
                (439, 5, "rope", 428.0), (440, 5, "rope", 428.0), (468, 5, "rope", 421.0))]
        out += [(O4, r4[f], rope, kind, r4[f]["player_x"] + off) for f, rope, kind, off in
                ((27, 3, "ladder", -7.5), (48, 3, "ladder", -14.5), (61, 3, "ladder", -35.5),
                 (117, 5, "rope", 1.7), (133, 5, "rope", -7.0), (141, 5, "rope", -24.0))]
        return out

    def fsoe_cases(self):
        r5 = rows(O5)
        out = []
        for f, lad, rope in ((187, 430.0, 482.5), (203, 407.5, 455.5), (231, 386.0, 436.5), (248, None, 424.5),
                             (307, 355.0, 405.5), (311, 356.0, 404.5)):
            if lad is not None:
                out.append((O5, r5[f], 2, "ladder", lad))
            out.append((O5, r5[f], 3, "rope", rope))
        return out

    def check(self, cases, mid, c):
        rp = ropes(mid); res = []
        for d, r, rope, kind, truth in cases:
            img = cv2.imread(str(d / r["still"]))
            hint, est = calibrated_target(img, r, rp[rope]["x"], c)
            res.append((kind, None if hint is None else hint - truth, est - truth, r["frame"]))
        for kind, hint, err, f in res:
            if kind == "rope":
                self.assertIsNotNone(hint, f); self.assertLessEqual(abs(hint), 5, f)   # the rope itself, unchanged
            else:
                self.assertLessEqual(abs(err), 12.5, f)                      # measured worst case (marker quantization)
                # v016 N-b: a ladder top may now give a hint - at most one of the ladder's own rails (MEASURED 14.5-22.5
                # px off its centre on these stills; poc_out/v016_nav/detector_stills.json); never another structure
                self.assertTrue(hint is None or abs(hint) <= 25, (f, hint))
        return [(k, e, f) for k, h, e, f in res]

    def test_ant_tunnel_i_offset_from_the_bot_sessions_applied_to_the_manual_recordings(self):
        ctl, _ = learned_from_run_c()                                        # derivation: bot session
        res = self.check(self.at1_cases(), AT1, ctl.climb_offset())         # validation: manual recordings
        self.assertGreaterEqual(sum(1 for k, e, f in res if k == "ladder" and abs(e) <= 10), 7)

    def test_second_map_offset_from_earlier_climbs_applied_to_later_frames(self):
        first = min(r["elapsed"] for d, r, *_ in self.fsoe_cases())
        cs = climb_offsets_before(O5, FSOE, first)                           # derivation: climbs BEFORE the frames
        self.assertGreaterEqual(len(cs), 3)
        res = self.check(self.fsoe_cases(), FSOE, statistics.median(cs))
        self.assertGreaterEqual(sum(1 for k, e, f in res if k == "ladder" and abs(e) <= 10), 3)

    def test_the_narrow_window_excludes_the_neighbouring_rope(self):
        """uncalibrated, the ladder leg's top entry returned the rope 48 px away (O5 f187 / f203 / f231)."""
        r5 = rows(O5); rp = ropes(FSOE)
        first = min(r["elapsed"] for d, r, *_ in self.fsoe_cases())
        c = statistics.median(climb_offsets_before(O5, FSOE, first))
        for f, truth_ladder in ((187, 430.0), (203, 407.5), (231, 386.0)):
            r = r5[f]; img = cv2.imread(str(O5 / r["still"]))
            obs = NS(player=NS(x=r["player_x"], feet_y=r["feet_y"]), marker=tuple(r["marker"]))
            wide = RS.entry_hit(img, obs, tuple(r["registration"][:2]), NS(x=rp[2]["x"], direction="down"), 16.0)
            self.assertGreater(abs(wide.x - truth_ladder), 40, f)               # the neighbouring rope
            hint, est = calibrated_target(img, r, rp[2]["x"], c)
            self.assertLessEqual(abs(est - truth_ladder), 10, f)
            self.assertTrue(hint is None or abs(hint - truth_ladder) <= 25, (f, hint))   # never the neighbouring rope


@unittest.skipUnless(HAVE, "recordings not available")
class TestCalibratedDescentDecisions(unittest.TestCase):
    """the real descent run (ladder 3 from platform 7): with this map's learned offset and NO screen hit (a ladder top),
    validation mode no longer abandons 'no screen measurement'; uncalibrated it still does."""

    def run_descent(self, offsets):
        ctl = controller(validate=True); r3 = ctl.world.links[3]
        ctl.platform, ctl.cand = 7, (7, 3); ctl.nav.arrive(7); ctl.loc.gaps.extend([4.14] * 30)
        ctl.climb_offsets = list(offsets)
        ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 3.7, 0, Leg(3, r3["x"], "down", 7, 4, "down")
        out = []
        for k, r in enumerate(session(DESCENT)):
            if 3.7 <= r["t"] <= 4.4:
                it = step(ctl, r, k, lambda leg: None)                       # the ladder top: no screen hit
                out.append(it)
                if it.state != "TRAVEL" or (it.action is None and "standing still" in it.reason):
                    break
        if out and out[-1].state == "TRAVEL" and out[-1].action is None:
            # M1b: the press waits until the character stands still. The recording kept tapping (open loop); here the
            # character rests where the bot stopped it (no key sent): the same frame on the next ticks
            for j in range(1, 11):
                it = step(ctl, dict(r, t=round(r["t"] + 0.1 * j, 3)), k + j, lambda leg: None)
                out.append(it)
                if it.state != "TRAVEL":
                    break
        return out

    def test_uncalibrated_still_abandons(self):
        out = self.run_descent([])
        self.assertEqual(out[-1].recovered, "abandoned"); self.assertIn("no screen measurement", out[-1].reason)

    def test_calibrated_descends_from_the_estimate(self):
        ctl, _ = learned_from_run_c()
        out = self.run_descent(ctl.climb_offsets)
        self.assertFalse([i for i in out if i.recovered])
        self.assertEqual((out[-1].state, out[-1].action), ("CLIMB", "down"))
        self.assertIn("climb-calibrated estimate", out[-1].reason)
        self.assertIn("down: standing still under rope 3", out[-2].reason)        # M1b: pressed from rest


if __name__ == "__main__":
    unittest.main()
