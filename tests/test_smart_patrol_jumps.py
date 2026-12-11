"""T1 jump-up transitions (msbot/smart_patrol/jumps.py + Controller JUMP legs), offline.

Closed loop: the real SmartPatrolSession + executor + InputEngine (fake keyboard) and a small physical model of The
Forest South of Ellinia with the Step 0 jump (rise 4.94 minimap px, apex 0.28 s, one-way platforms landed on while
descending, walk-off falls). The FSoE ground - a dead end for rope navigation (run 7, agent lab sessions 2-3) - must be
left by jumps 0 -> 9 -> 13 -> 14, each counted only when verified. Nothing here sends a real key."""
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph, jumps as JM  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.localize import CAL_MIN, H_MAX, H_MIN, Localizer  # noqa: E402

FSOE = "100040000"
GEO = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[FSOE]["json"])
OFF = (1, -53)
H = 3.9
TICK = 0.1
CFG = SmartPatrolConfig(enabled=True, movement_only=True)


def ctl(cfg=CFG):
    return Controller(GEO, FarmConfig(), cfg)


PLAT = ctl().loc.g["platform_of"]


def floors_at(x):
    return [(b + (d - b) * (x - a) / (c - a), PLAT[i]) for i, (a, b, c, d) in enumerate(GEO["floors"])
            if a != c and min(a, c) <= x <= max(a, c)]


class Body:
    """feet on a platform; walking `speed` px / tick; a jump keeps the horizontal motion of the held key, rises J on a
    parabola (apex ta) and lands on a floor crossed while DESCENDING (one-way platforms); off an end -> falls.
    Harsher options (review): `glide` - without a key the speed halves each tick (2-3 px at Haste speed, measured);
    `bias` - the marker reads this many px right of the truth (coarse registration bias, measured 1-1.35);
    `unlandable` - platforms the character passes through (an unreachable target)."""

    def __init__(self, plat, x, J=JM.rise_px(16.0), ta=JM.APEX_S, speed=0.8, glide=False, bias=0.0, unlandable=()):
        self.plat, self.x, self.J, self.ta, self.v = plat, x, J, ta, speed
        self.glide, self.bias, self.unlandable, self.vc = glide, bias, set(unlandable), 0.0
        self.y = min(fy for fy, p in floors_at(x) if p == plat); self.air = None; self.jumps = 0

    def step(self, keys, jumped):
        vx = (-self.v if "left" in keys else self.v if "right" in keys else
              -0.6 * self.v if "tap_left" in keys else 0.6 * self.v if "tap_right" in keys else 0.0)
        if self.glide and vx == 0.0:
            vx = self.vc * 0.5 if abs(self.vc) > 0.1 else 0.0
        self.vc = vx
        if jumped and self.air is None:
            self.air = (0.0, self.y); self.jumps += 1
        self.x += vx
        if self.air is not None:
            t, y0 = self.air[0] + TICK, self.air[1]
            y = y0 - self.J * (1 - ((t - self.ta) / self.ta) ** 2)
            if t > self.ta:
                below = [(fy, p) for fy, p in floors_at(self.x) if min(self.y, y) - 0.01 <= fy <= y + 0.01
                         and p not in self.unlandable]
                if below:
                    self.y, self.plat = min(below); self.air = None; return
            self.y, self.air = y, (t, y0)
            return
        on = [fy for fy, p in floors_at(self.x) if p == self.plat and abs(fy - self.y) < 2.0]
        if on:
            self.y = on[0]
        else:                                                         # walked off the end: fall
            self.y, self.plat = min((fy, p) for fy, p in floors_at(self.x) if fy > self.y)

    def marker(self):
        return (math.floor(self.x + self.bias + OFF[0]) + 0.5, math.floor(self.y - H + OFF[1]) + 0.5)


def run(body, seconds, cfg=CFG, until=None, latency=False):
    kb, es, clk, eng = T.rig(True)
    c = ctl(cfg)
    ses = SmartPatrolSession(c, eng, es, tempfile.mkdtemp(), ExecConfig(allow_attack=False),
                             SessionLimits(max_seconds=1e9, max_climb_attempts=None), clock=clk)
    recs, n, pending = [], 0, (set(), False)
    for k in range(int(seconds / TICK)):
        clk.t = k * TICK
        o = Observation(frame_id=k, t=clk.t, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                        marker=body.marker(), marker_status=Status.OK, hp=VitalObs(100.0))
        rec = ses.tick(o, (OFF[0], OFF[1], 0.9), None); rec["body"] = body.plat; recs.append(rec)
        eng.check_leases()
        new = kb.events[n:]; n = len(kb.events)
        pressed = {key for e, key in new if e == "down"}
        taps = {k for k in ("left", "right") if k in pressed and k not in kb.down_keys}   # a 60 ms tap inside the tick
        now_keys = (set(kb.down_keys) | {"tap_" + k for k in taps}, "alt" in pressed)
        keys, pending = (pending, now_keys) if latency else (now_keys, now_keys)    # one tick of input latency
        body.step(*keys)
        if ses.stopped or (until and until(body, c)):
            break
    ses.stop("test end")
    return c, recs, kb


def changes(recs):
    return [(r["level_change"], r["verified"]) for r in recs if r["level_change"]]


class TestEdges(unittest.TestCase):
    def test_fsoe_ground_escape_path_and_gating(self):
        c = ctl()
        e0 = JM.escape(0, c.jump_edges, c.rope_platforms)
        self.assertEqual((e0.start, e0.to, e0.kind), (0, 9, "stand"))
        p, path = 0, []
        while p not in c.rope_platforms:
            e = JM.escape(p, c.jump_edges, c.rope_platforms); path.append(e.to); p = e.to
        self.assertEqual(path, [9, 13, 14])
        self.assertIsNone(JM.escape(14, c.jump_edges, c.rope_platforms))      # rope platforms: ropes only
        self.assertTrue(all(e.rise >= JM.MIN_RISE for es in c.jump_edges.values() for e in es))
        self.assertTrue(all(e.rise <= c.jump_px - JM.MARGIN for es in c.jump_edges.values() for e in es))

    def test_side_take_off_depends_on_the_walking_speed_and_refuses_an_overshoot(self):
        c = ctl()
        e = next(e for e in c.jump_edges[9] if e.to == 13)
        slow, fast = JM.takeoff(e, 6.0, c.jump_px), JM.takeoff(e, 11.7, c.jump_px)
        self.assertGreater(slow, fast)                            # faster -> take off farther from the edge
        self.assertIsNone(JM.takeoff(e, 40.0, c.jump_px))        # would fly past the target's far end


class TestClosedLoop(unittest.TestCase):
    def test_the_fsoe_ground_is_left_by_verified_jumps(self):
        b = Body(0, 40.0)
        c, recs, kb = run(b, 150.0, until=lambda b, c: c.platform == 14)
        ch = changes(recs)
        self.assertEqual(c.platform, 14, ([r["reason"] for r in recs if (r["reason"] or "").startswith("jump")][-6:], ch))
        self.assertEqual([tuple(x) for x, _ in ch], [(0, 9), (9, 13), (13, 14)], ch)
        self.assertTrue(all(v for _, v in ch))

    def test_too_low_a_jump_is_abandoned_and_never_counted(self):
        b = Body(0, 40.0, J=1.5)                                  # physically cannot reach piece 9 (2.8 px)
        c, recs, kb = run(b, 120.0)
        self.assertFalse(changes(recs))
        self.assertIn((0, 9), c.jump_until)                       # M4.1: held back (60 s at ~58 s), never removed
        self.assertTrue([r for r in recs if "(edge held back for 60 s)" in (r["reason"] or "")])   # (review: logged)
        self.assertLessEqual(b.jumps, c.cfg.jump_tries)
        tail = recs[-50:]                                          # still patrolling afterwards, not paused
        self.assertTrue(any(r["held"] for r in tail), [r["reason"] for r in tail[-3:]])

    def test_no_jump_leg_without_a_trusted_height(self):
        """the T1 gate: a height calibrated on floor piece 9 (the live lab-cycle sessions 2-3: 1.2 px) is never trusted,
        so no jump leg. L2 no longer calibrates there (test below), so that wrong calibration is injected here: the
        pre-L2 rule (the nearest floor in H_MIN..H_MAX) - as any future mis-calibration would present itself."""
        def nearest_floor(L, gx, gy):
            b = L.floor_below(gx, gy)
            return b if b is not None and H_MIN <= b[0] <= H_MAX else None
        b = Body(0, 53.5)                                         # under piece 9
        with mock.patch.object(Localizer, "calibration_floor", nearest_floor):
            c, recs, kb = run(b, 60.0)
        self.assertLess(c.loc.height(), CAL_MIN)                   # the scenario: calibrated on the piece
        self.assertFalse(c.height_trusted)
        self.assertEqual(b.jumps, 0)
        self.assertFalse([r for r in recs if r["state"] == "JUMP"])

    def test_a_start_under_piece_9_calibrates_on_the_ground_and_jumps(self):
        """L2 (2026-12-02): the same start calibrates on the ground (the marker-height band skips the piece), earns a
        trusted height at a single-floor spot and leaves the ground by the verified jumps of the T1 live route."""
        b = Body(0, 53.5)
        c, recs, kb = run(b, 150.0, until=lambda b, c: c.platform == 14)
        self.assertAlmostEqual(c.loc.height(), H, delta=0.5)      # the true marker height, not the piece's
        self.assertTrue(c.height_trusted)
        ch = changes(recs)
        self.assertEqual([tuple(x) for x, _ in ch], [(0, 9), (9, 13), (13, 14)], ch)
        self.assertTrue(all(v for _, v in ch))

    def test_strict_validation_never_jumps(self):
        b = Body(0, 40.0)
        c, recs, kb = run(b, 60.0, cfg=SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))
        self.assertEqual(b.jumps, 0)


class TestHarsherPhysics(unittest.TestCase):
    """the review's conditions: input latency, glide after release, coarse x bias, Haste speed, an unreachable target."""

    def test_escape_with_latency_glide_bias_and_haste(self):
        for v, bias in ((0.8, 1.0), (1.15, 0.0), (1.15, 1.0)):
            b = Body(0, 40.0, speed=v, glide=True, bias=bias)
            c, recs, kb = run(b, 200.0, until=lambda b, c: c.platform == 14, latency=True)
            self.assertEqual(c.platform, 14, (v, bias, changes(recs), c.jump_fail, c.jump_blocked))
            self.assertTrue(all(ok for _, ok in changes(recs)))

    def test_an_unreachable_target_never_loops(self):
        b = Body(0, 40.0, glide=True, unlandable={13})           # 9 -> 13 always falls back to the ground
        c, recs, kb = run(b, 400.0, latency=True)
        self.assertIn((9, 13), c.jump_blocked, (c.jump_fail, changes(recs)))
        holds = [r["reason"].split("held back for ")[1].split(" s")[0] for r in recs if "held back for" in (r["reason"] or "")]
        # M4.1 doubled each hold; 9 -> 13 is the only way off the FSoE ground, so v016 N-c keeps the plain 60 s
        self.assertIn((9, 13), c.sole_links)
        self.assertEqual(holds, ["60"] * len(holds), holds)
        # bounded, no endless jump-and-fall: 2 jumps (0 -> 9, 9 -> 13) per round; jump_tries rounds, then one per
        # expired hold (M4.1 replaced the session-long avoidance, which allowed jump_tries + 1 rounds)
        self.assertLessEqual(b.jumps, 2 * (c.cfg.jump_tries + len(holds) - 1), (b.jumps, holds))
        self.assertFalse([x for x, ok in changes(recs) if tuple(x) == (9, 13)])


class TestVerification(unittest.TestCase):
    def test_a_mid_air_reading_of_the_target_is_never_accepted(self):
        b = Body(0, 40.0)
        c, recs, kb = run(b, 150.0, until=lambda b, c: c.platform == 14)
        for r in recs:
            if r["level_change"]:
                i = recs.index(r)
                jump_t = max(x["t"] for x in recs[:i] if x["action"] in ("jump", "left+jump", "right+jump"))
                self.assertGreaterEqual(r["t"] - jump_t, 2 * JM.APEX_S, r["reason"])


class TestJ1StandingSideJumps(unittest.TestCase):
    """J1 (2026-12-03): side jumps from a STANDSTILL (jumps.stand_side_window), the cause of P-7 being the running
    take-off walking off the start platform's end. Live side jumps: FSoE 9 -> 13, 13 -> 14, 24 -> 26; HHG II 8 -> 2,
    1 -> 7, at the walking speeds seen live."""
    LIVE = (("100040000", 9, 13, (6.6, 8.2, 8.8)), ("100040000", 13, 14, (6.6, 8.2, 8.8)),
            ("100040000", 24, 26, (6.6, 8.2, 8.8)), ("104040001", 8, 2, (8.2, 8.8)), ("104040001", 1, 7, (8.2, 8.8)))

    @staticmethod
    def map_ctl(mid, **kw):
        return Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"]), FarmConfig(),
                          SmartPatrolConfig(**{"enabled": True, "movement_only": True, "stand_side_jumps": True, **kw}))

    def test_the_live_side_jumps_get_an_interval_that_holds_over_the_speed_band(self):
        for mid, p, q, speeds in self.LIVE:
            c = self.map_ctl(mid)
            e = next(x for x in c.jump_edges[p] if x.to == q)
            span = c._span(p, (c.world.spans[p][0][0] + c.world.spans[p][-1][1]) / 2)
            h = (1 - (e.rise + JM.CLEAR) / c.jump_px) ** 0.5
            t1, t2 = JM.APEX_S * (1 - h), JM.APEX_S * (1 + h)
            td = JM.APEX_S * (1 + (1 - e.rise / c.jump_px) ** 0.5)
            for v in speeds:
                w = JM.stand_side_window(e, v, c.jump_px, span)
                self.assertIsNotNone(w, (mid, p, q, v))
                self.assertTrue(span[0] + 0.3 <= w[0] <= w[1] <= span[1] - 0.3, w)
                self.assertTrue(any(w[0] <= k + 0.5 <= w[1] for k in range(int(w[0]) - 1, int(w[1]) + 1)), w)
                for x0 in w:                                       # both ends, both speed bounds
                    for k in JM.STAND_SIDE_K:
                        d = abs(e.x - x0)
                        self.assertTrue(t1 - 0.002 <= d / (k * v) <= t2 + 0.002, (mid, p, q, v, x0, k))
                        self.assertGreaterEqual(k * v * td - d, JM.LAND_IN - 0.01, (mid, p, q, v, x0, k))   # rounding

    def test_no_interval_that_would_overshoot_the_target_far_end(self):
        c = self.map_ctl("100040000")
        e = next(x for x in c.jump_edges[9] if x.to == 13)
        span = c._span(9, (c.world.spans[9][0][0] + c.world.spans[9][-1][1]) / 2)
        self.assertIsNone(JM.stand_side_window(e, 40.0, c.jump_px, span))   # as takeoff(): would fly past 13
        short = JM.JumpEdge(e.start, e.to, "side", e.x, e.direction, e.rise, 2.0)
        self.assertIsNone(JM.stand_side_window(short, 8.2, c.jump_px, span))  # a 2 px target: no standing plan
        w = JM.stand_side_window(e, 11.7, c.jump_px, span)
        vh = JM.STAND_SIDE_K[1] * 11.7
        td = JM.APEX_S * (1 + (1 - e.rise / c.jump_px) ** 0.5)
        for x0 in w:                                               # fastest landing + the held walk stays on 13
            self.assertLessEqual(vh * td - abs(e.x - x0) + 11.7 * (JM.HOLD_S - td), e.room - 0.5 + 0.01)

    def test_no_interval_falls_back_to_the_running_side_jump_and_the_switch(self):
        c = self.map_ctl("104040001"); c.walk_speed_steady = 6.6
        e = next(x for x in c.jump_edges[8] if x.to == 2)
        tx, win = c._side_plan(e)                                  # 8 -> 2 has no standing interval at 6.6 px/s
        self.assertIsNone(win)
        span = c._span(8, (c.world.spans[8][0][0] + c.world.spans[8][-1][1]) / 2)
        self.assertEqual(tx, JM.takeoff(e, 6.6, c.jump_px, span))
        off = self.map_ctl("100040000", stand_side_jumps=False); off.walk_speed_steady = 8.2
        e = next(x for x in off.jump_edges[9] if x.to == 13)
        self.assertIsNone(off._side_plan(e)[1])
        slow = self.map_ctl("100040000"); slow.walk_speed_steady = 2.0
        self.assertIsNone(slow._side_plan(e))                      # no measured walking speed: no side jump

    def test_the_leg_taps_into_the_interval_waits_until_still_then_direction_plus_jump(self):
        from msbot.smart_patrol.localize import Loc
        c = self.map_ctl("100040000"); c.platform, c.height_trusted, c.walk_speed_steady = 9, True, 8.2
        e = next(x for x in c.jump_edges[9] if x.to == 13)
        tx, win = c._side_plan(e)
        it = c._begin_jump(e, 9, Loc("PLATFORM", platform=9, x=52.5), 0.0, tx, win=win)
        self.assertIn("standing side jump", it.reason)
        it = c._jump(None, Loc("PLATFORM", platform=9, x=50.0), None, 0.5)
        self.assertEqual(it.action, "right")                       # far (> tap_px + v x STOP_S): walk toward it
        it = c._jump(None, Loc("PLATFORM", platform=9, x=57.5), None, 0.6)
        self.assertIsNone(it.action); self.assertIn("settling", it.reason)   # v016 N-d: a tap only from rest
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._jump(None, Loc("PLATFORM", platform=9, x=57.5), None, 0.9)
            self.assertEqual(it.action, "tap_left")                # past it, close, at rest: tap back
            it = c._jump(None, Loc("PLATFORM", platform=9, x=win[0] - 4.0), None, 1.25)
            self.assertEqual(it.action, "tap_right")               # 4 px short: taps already (lag + glide, review)
        x = next(k + 0.5 for k in range(int(win[0]) - 1, int(win[1]) + 1) if win[0] <= k + 0.5 <= win[1])
        with mock.patch.object(c, "_marker_still", return_value=False):
            it = c._jump(None, Loc("PLATFORM", platform=9, x=x), None, 1.6)
        self.assertIsNone(it.action)                               # inside but moving: wait, never a moving jump
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._jump(None, Loc("PLATFORM", platform=9, x=x), None, 1.7)
        self.assertEqual(it.action, "right+jump"); self.assertIn("standing side jump 9 -> 13", it.reason)
        it = c._jump(None, Loc("PLATFORM", platform=9, x=x + 0.5), None, 1.8)
        self.assertEqual(it.action, "right")                       # the direction is held through the air

    def test_closed_loop_fsoe_ground_escape_with_standing_side_jumps(self):
        b = Body(0, 40.0, speed=0.82)
        on = SmartPatrolConfig(enabled=True, movement_only=True, stand_side_jumps=True)   # J1 is OFF by default
        c, recs, kb = run(b, 240.0, cfg=on, until=lambda b, c: c.platform == 14)
        self.assertEqual(c.platform, 14, (changes(recs), c.jump_fail, c.jump_blocked))
        self.assertTrue(all(ok for _, ok in changes(recs)))
        sj = [i for i, r in enumerate(recs) if (r["reason"] or "").startswith("jump: standing side jump")]
        self.assertTrue(sj)                                        # 9 -> 13 and 13 -> 14 from a standstill
        for i in sj:
            self.assertIsNone(recs[i - 1]["action"], [x["action"] for x in recs[max(0, i - 3):i + 1]])


class TestJ1bFrameAge(unittest.TestCase):
    """J1b (2026-12-03) REJECTED live (HHG II 8 -> 2 0/2; frame age at the press 27-32 ms): the frame-age projection is
    removed; the running side jump decides on the raw position as before J1; the frame age stays in the log line.
    J1's standing side jump is OFF by default (live HHG II 1 -> 7 0/3)."""

    def test_default_is_the_running_side_jump(self):
        c = ctl(); c.walk_speed_steady = 8.0
        e = next(x for x in c.jump_edges[9] if x.to == 13)
        self.assertIsNone(c._side_plan(e)[1])

    def test_the_press_ignores_the_frame_age_and_logs_it(self):
        from types import SimpleNamespace
        from msbot.smart_patrol.localize import Loc
        c = ctl(); c.platform, c.height_trusted, c.walk_speed_steady = 9, True, 8.0
        e = next(x for x in c.jump_edges[9] if x.to == 13)
        tx, _ = c._side_plan(e)
        x = tx - 1.2                                               # beyond the v x 0.1 s firing reach
        c._begin_jump(e, 9, Loc("PLATFORM", platform=9, x=x), 0.0, tx)
        c.jphase, c.jrun = "run", x - 2.0
        for t in (10.0, 9.8):                                      # fresh or old frame: the same decision
            it = c._jump(SimpleNamespace(t=t), Loc("PLATFORM", platform=9, x=x), None, 10.0)
            self.assertEqual(it.action, "right")
        it = c._jump(SimpleNamespace(t=9.97), Loc("PLATFORM", platform=9, x=tx - 0.5), None, 10.0)
        self.assertEqual(it.action, "right+jump"); self.assertIn("(frame 30 ms old)", it.reason)


if __name__ == "__main__":
    unittest.main()


class TestCrossMapFixes(unittest.TestCase):
    """live Henesys Hunting Ground II session 1 (2026-12-01): a 1 px standing window oscillated with held walks; a side
    take-off computed with a low speed estimate (4.6 vs 10.3 px/s) sat 0.3 px from the platform's end."""

    def test_side_take_off_keeps_a_speed_margin_from_the_platform_end_or_is_infeasible(self):
        c = ctl()
        e = next(e for e in c.jump_edges[9] if e.to == 13)
        span = c._span(9, 53.0)
        for v in (7.0, 10.3, 11.7):
            tx = JM.takeoff(e, v, c.jump_px, span)
            self.assertLessEqual(tx, span[1] - (0.3 + v * JM.GAP_S) + 1e-9, v)
        self.assertIsNone(JM.takeoff(e, 10.3, c.jump_px, (span[0], e.x - 5.0)))   # no room at this speed

    def test_close_to_a_narrow_standing_window_it_taps(self):
        c = ctl(); c.platform = 0; c.height_trusted = True
        e = JM.JumpEdge(0, 9, "stand", 52.0, None, 2.8, lo=51.0, hi=53.0)
        c.mode, c.jleg, c.jphase, c.jt0, c.jx = "JUMP", e, "approach", 0.0, 52.0
        from msbot.smart_patrol.localize import Loc
        it = c._jump(None, Loc("PLATFORM", platform=0, x=53.3), None, 1.0)
        self.assertIsNone(it.action)                               # v016 N-d: no tap before the marker shows rest
        with mock.patch.object(c, "_marker_still", return_value=True):
            it = c._jump(None, Loc("PLATFORM", platform=0, x=53.3), None, 1.0)
        self.assertEqual(it.action, "tap_left")
        it = c._jump(None, Loc("PLATFORM", platform=0, x=56.0), None, 1.0)
        self.assertEqual(it.action, "left")

    def test_regression_side_jump_never_fires_before_the_run_is_under_way(self):
        # the model-sweep regression of fix 5 (10.3 px/s, +1 px marker bias, latency, glide): 13 -> 14 fired while the
        # character still walked back to the run-up start, took off 2 px early and fell to the ground (twice -> blocked)
        b = Body(0, 40.0, speed=1.03, glide=True, bias=1.0)
        run_cfg = SmartPatrolConfig(enabled=True, movement_only=True, stand_side_jumps=False)   # the RUNNING side jump
        c, recs, kb = run(b, 240.0, cfg=run_cfg, until=lambda b, c: c.platform == 14, latency=True)
        self.assertEqual(c.platform, 14, (changes(recs), c.jump_fail, c.jump_blocked))
        self.assertTrue(all(ok for _, ok in changes(recs)))
        for i, r in enumerate(recs):                     # every side jump directly follows a walk the same way
            if r["action"] in ("left+jump", "right+jump"):
                self.assertEqual(recs[i - 1]["action"], r["action"].split("+")[0],
                                 [x["action"] for x in recs[max(0, i - 3):i + 1]])
