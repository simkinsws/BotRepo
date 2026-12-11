"""M1b (2026-12-04) closed-loop harness for the STATIONARY rope lining-up (down legs, J2 jump-grab legs) - SIMULATED,
not a game model. The production Controller runs tick by tick; the production rope_screen detector reads frames
rendered from the TRUE position; nothing sends a key.

What is modelled (and where the numbers come from, C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md):
  - one start platform; the character falls when its true x passes an end of the platform's frozen-geometry span;
  - the minimap marker reads true x + bias (the coarse bias; = the climb offset, MEASURED -0.7..-1.4 on 5 maps) +
    registration offset, quantized to whole pixels (+0.5) and lagging `marker_lag` ticks (MEASURED 1-2 ticks);
  - a walk moves walk speed x tick; releasing a walk glides walk speed x U(0.04, 0.125) s further (runs 6 / 7: 0-1 px
    at 7-9 px/s);
  - a tap from rest moves walk speed x U(0.03, 0.124) s (MEASURED: 49 from-rest taps, max 0.124 s); a tap the same way
    within 0.35 s of a move moves walk speed x U(0.06, 0.23) s (MEASURED: 109 taps after a move, 1.8 px max at ~8 px/s);
  - a press (J2 up + jump, or down) GRABS when |true x - rope x| <= grab_px (ASSUMPTION; the physical grab tolerance is
    unmeasured for J2; O4 down grabs: rope yes at -1.7 screen px, no at +7);
  - optional DECOY: a second vertical structure decoy_px screen px from the rope (AT4: 35 px), same look as a rope.
The localizer is replaced by its result (PLATFORM on the start platform at marker - offset), as in the recorded replays
of tests/test_smart_patrol_anchor.py. Outcomes: GRAB, MISS, FELL, ABANDON (reason), TIMEOUT.

M1b completion (2026-12-04, F-A / F-B; poc_readiness/M1B_ROPE_ALIGNMENT_REPORT.md section 0.9):
  - retries=True: a MISS goes through the controller's own failure path (Controller._failed) and the run continues, so
    a leg's whole visit is seen (the closer retry, a second press, or the abandon). A press never moves the character
    (a down press on the floor, a standing jump straight up).
  - timing (the LIVE timing, MEASURED; the default None keeps the fixed TICK and `marker_lag` model above):
      "measured": each decision interval drawn from the recorded TRAVEL intervals (MEASURED_PERIODS); the session loop
        is synchronous (grab, process, decide), so the frame decided on is as old as its processing: an interval over
        0.11 s is a frame that old (minus 0.01 s of decision and recording), a normal one 0.04-0.09 s (V1 profile);
      a number s: every frame s old and every interval s long (0.24 = the two-tick case on EVERY tick).
    The sprite is read at the frame's capture time, the minimap marker MARKER_LAG_S earlier (MEASURED: the marker trails
    the sprite in the same frame by 0.02-0.04 s, poc_out/m1b/fb_marker_lag.log); Observation.t is the capture time, as
    live. A held walk moves the character continuously between decisions; a tap / glide acts at the decision."""
import math
import random
from collections import deque

import numpy as np

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph as GG
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Loc
from msbot.smart_patrol.navigator import Leg
from msbot.smart_patrol.rope_screen import entry_hit

TICK = 0.12                      # s (live ticks 0.1-0.15 s)
SX, SFEET, SCALE = 400.0, 450.0, 16.0
HEIGHT = 4.5                     # marker above the feet (minimap px)
STOP_S = 0.35                    # = SmartPatrolConfig.turn_stop_s: a move this recent still carries momentum
# MEASURED (poc_out/m1b/fb_tick_quantiles.log, 2026-12-04): decision intervals of 2,953 TRAVEL ticks in 82 recorded
# sessions, as (quantile, seconds); >= 0.24 s 1.4 %, >= 0.36 s 0.2 %
MEASURED_PERIODS = ((0.0, 0.035), (0.05, 0.078), (0.1, 0.089), (0.15, 0.095), (0.2, 0.097), (0.25, 0.098),
                    (0.3, 0.099), (0.35, 0.1), (0.4, 0.1), (0.45, 0.101), (0.5, 0.101), (0.55, 0.102), (0.6, 0.103),
                    (0.65, 0.106), (0.7, 0.111), (0.75, 0.117), (0.8, 0.122), (0.85, 0.131), (0.9, 0.145),
                    (0.95, 0.171), (0.975, 0.203), (0.99, 0.257), (0.995, 0.303), (0.999, 0.384), (1.0, 0.648))
MARKER_LAG_S = 0.04              # MEASURED: the marker trails the sprite of the same frame (poc_out/m1b/fb_marker_lag.log)
_CAT = None
_GEO = {}


def geo(mid):
    global _CAT
    if _CAT is None:
        _CAT = GC.Catalog(GC.ROOT)
    if mid not in _GEO:
        _GEO[mid] = GG.load(GC.ROOT / _CAT.maps[mid]["json"])
    return _GEO[mid]


def legs(mid, stand_jump_grab=True):
    """every stationary leg of a map: (Leg, start span) for down legs and J2 jump-grab legs."""
    c = Controller(geo(mid), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                              stand_jump_grab=stand_jump_grab))
    out = []
    for r in sorted(c.world.links.values(), key=lambda r: r["i"]):
        for d in ("down", "up"):
            start = r["top_platform"] if d == "down" else r["bottom_platform"]
            if start not in c.world.spans or c.world.span_at(start, r["x"]) is None:
                continue
            entry = c.nav.entry(r["i"], d)
            if d == "up" and entry != "jump_up":
                continue
            out.append((Leg(r["i"], r["x"], d, start, r["bottom_platform"] if d == "down" else r["top_platform"], entry),
                        c.world.span_at(start, r["x"])))
    return out


class Run:
    def __init__(self, mid, leg, start_dx, bias, seed, cal=None, decoy_px=None, v=8.0, v_seen=None, steady_seen=None,
                 marker_lag=1, grab_px=0.5, off=(1, 1), validate=False, cfg_kw=None, timing=None, retries=False,
                 head_off=0.0, body=False):
        self.mid, self.leg, self.bias, self.off = mid, leg, bias, off
        # INV-78: the head-template centre reads head_off screen px beside the character's true position (a crop off
        # the mirror axis); body=True also supplies the engine's physical position (PlayerObs.body_x = the true x)
        self.head_off, self.body = head_off, body
        self.rng = random.Random(seed)
        self.trng = random.Random(seed * 7919 + 1)        # the timing draws (the physics draws keep their own sequence)
        self.timing, self.retries, self.misses = timing, retries, 0
        g = geo(mid)
        self.ctl = Controller(g, FarmConfig(), SmartPatrolConfig(**{
            "enabled": True, "movement_only": True, "jump_grab": True, "stand_jump_grab": leg.entry == "jump_up",
            "validate_transitions": validate, **(cfg_kw or {})}))
        w = self.ctl.world
        self.w, self.rope = w, w.links[leg.rope]
        self.span = w.span_at(leg.start, leg.x)
        a, b = self.span
        self.x = min(b - 0.3, max(a + 0.3, leg.x + start_dx))
        self.v, self.decoy, self.grab_px = v, decoy_px, grab_px
        self.lag = deque(maxlen=marker_lag + 1)
        self.last_move = None                    # (side, t) of the last walk / tap
        self.walking = None                      # side of a walk held during the previous tick
        self.t = 10.0
        c = self.ctl
        c.platform, c.cand = leg.start, (leg.start, leg.start)
        c.nav.arrive(leg.start)
        c.loc.gaps.extend([HEIGHT] * 30)
        c.mode, c.mode_t, c.attempts, c.leg = "TRAVEL", self.t, 0, leg
        if cal is not None:
            c.climb_offsets = [cal]
        c.walk_speed = v if v_seen is None else v_seen
        c.walk_speed_steady = v if steady_seen is None else steady_seen
        self.log = []

    # -- observation ---------------------------------------------------------------------------------------------
    def _marker_at(self, x):
        gy = self.w.surface_y(self.leg.start, x)
        return math.floor(x + self.bias + self.off[0]) + 0.5, math.floor(gy - HEIGHT + self.off[1]) + 0.5

    def _marker(self):
        self.lag.append(self._marker_at(self.x))
        return self.lag[0]

    def _image(self, x=None):
        x = self.x if x is None else x
        img = np.zeros((600, 800, 3), np.uint8)
        gy = self.w.surface_y(self.leg.start, x)
        cols = [(r, round(SX + (r["x"] - x) * SCALE)) for r in self.w.g["ropes"]]
        if self.decoy is not None:
            cols.append((self.rope, round(SX + (self.rope["x"] - x) * SCALE + self.decoy)))
        for r, xs in cols:
            top = max(0, round(SFEET + (r["top"] - gy) * SCALE))
            bot = min(600, round(SFEET + (r["bottom"] - gy) * SCALE) + 1)
            if 2 <= xs < 798 and top < bot:
                img[top:bot, xs - 2:xs + 3] = 180
        return img

    # -- physics -------------------------------------------------------------------------------------------------
    def _move(self, act):
        """apply one decision to the true x (see the module docstring). Returns None or an outcome."""
        side = "left" if "left" in (act or "") else "right" if "right" in (act or "") else None
        s = -1.0 if side == "left" else 1.0
        if self.walking is not None and act != self.walking and side != self.walking:   # a walk released: glide (a
            # tap the same way carries the momentum itself: the measured after-a-move taps include the glide)
            gs = -1.0 if self.walking == "left" else 1.0
            self.x += gs * self.v * self.rng.uniform(0.04, 0.125)
            self.walking = None
            if not self._on():
                return "FELL"
        if act in ("left", "right"):
            self.x += s * self.v * TICK
            self.walking, self.last_move = act, (act, self.t)
        elif act in ("tap_left", "tap_right"):
            momentum = self.last_move is not None and self.last_move[0] == side and self.t - self.last_move[1] < STOP_S
            self.x += s * self.v * (self.rng.uniform(0.06, 0.23) if momentum else self.rng.uniform(0.03, 0.124))
            self.last_move = (side, self.t)
            self.walking = None
        return None if self._on() else "FELL"

    def _on(self):
        return self.span[0] <= self.x <= self.span[1]

    # -- loop ----------------------------------------------------------------------------------------------------
    def _decide(self, mk, img, cap, now):
        """one controller decision on a frame captured at `cap`, decided at `now`; None or (outcome, why)."""
        c, off = self.ctl, self.off
        loc = Loc("PLATFORM", platform=self.leg.start, x=mk[0] - off[0], offset=off, height=HEIGHT)
        c.loc.locate = lambda *a, _l=loc, **k: _l
        o = Observation(frame_id=int(now * 1000), t=cap, capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(SX + self.head_off, SFEET, (393, 390, 407, 405), 1.0, "left",
                                         body_x=SX if self.body else None), player_status=Status.OK,
                        marker=mk, marker_status=Status.OK, hp=VitalObs(100.0), hp_status=Status.OK)

        def fine(leg, _o=o, _img=img):
            h = entry_hit(_img, _o, off, leg, SCALE)
            return h.x if h else None
        it = c.tick(o, (off[0], off[1], 0.9), None, now, fine)
        self.log.append((round(now, 3), round(self.x, 2), mk[0], it.state, it.action, it.reason,
                         bool(c._anchor_bs) or c.anchor is not None))         # (last: a screen-learned target held)
        if it.recovered == "abandoned" or c.mode not in ("TRAVEL", "CLIMB"):
            return ("ABANDON", it.reason + (f" (after {self.misses} missed press(es))" if self.misses else "")), it
        if it.state == "CLIMB":
            hit = abs(self.x - self.rope["x"]) <= self.grab_px
            where = f"{self.x - self.rope['x']:+.2f} px from the rope"
            if hit or not self.retries:
                return (("GRAB" if hit else "MISS"), where + (f" after {self.misses} miss(es)" if self.misses else "")), it
            self.misses += 1                       # the game did not take the press: the controller's failure path
            it2 = c._failed(f"did not get onto rope {self.leg.rope} ({where})", now)
            self.log.append((round(now, 3), round(self.x, 2), mk[0], it2.state, it2.action, it2.reason, None))
            if it2.recovered == "abandoned" or c.mode not in ("TRAVEL", "CLIMB"):
                return ("ABANDON", it2.reason + f" (after {self.misses} missed press(es))"), it2
            return None, None                      # the press left the character where it stood
        return None, it

    def run(self, seconds=25.0):
        if self.timing is not None:
            return self._run_timed(seconds)
        for _ in range(int(seconds / TICK)):
            mk = self._marker()
            out, it = self._decide(mk, self._image(), self.t, self.t)
            if out:
                return out
            if it is not None:
                moved = self._move(it.action)
                if moved:
                    return moved, f"x {self.x:.2f}, span {self.span}"
            self.t = round(self.t + TICK, 3)
        return "TIMEOUT", ""

    # -- measured live timing (M1b completion, F-B) ----------------------------------------------------------------
    def _period(self):
        u = self.trng.random()
        for (q0, p0), (q1, p1) in zip(MEASURED_PERIODS, MEASURED_PERIODS[1:]):
            if u <= q1:
                return p0 + (p1 - p0) * (u - q0) / (q1 - q0)
        return MEASURED_PERIODS[-1][1]

    def _x_at(self, q):
        for t0, x0, vel in reversed(self.segs):
            if t0 <= q:
                return x0 + vel * (q - t0)
        return self.segs[0][1]

    def _act(self, act, now):
        """a decision taking effect at `now`: a release glides, a tap moves at once, a walk moves from now on."""
        side = "left" if "left" in (act or "") else "right" if "right" in (act or "") else None
        s = -1.0 if side == "left" else 1.0
        if self.walking is not None and act != self.walking and side != self.walking:
            gs = -1.0 if self.walking == "left" else 1.0
            self.x += gs * self.v * self.rng.uniform(0.04, 0.125)
            self.walking = None
            if not self._on():
                return "FELL"
        vel = 0.0
        if act in ("left", "right"):
            self.walking, self.last_move, vel = act, (act, now), s * self.v
        elif act in ("tap_left", "tap_right"):
            momentum = self.last_move is not None and self.last_move[0] == side and now - self.last_move[1] < STOP_S
            self.x += s * self.v * (self.rng.uniform(0.06, 0.23) if momentum else self.rng.uniform(0.03, 0.124))
            self.last_move, self.walking = (side, now), None
        self.segs.append((now, self.x, vel))
        return None if self._on() else "FELL"

    def _run_timed(self, seconds):
        d = self.t
        self.segs = [(d, self.x, 0.0)]
        while d < self.t + seconds:
            if isinstance(self.timing, (int, float)):
                p = age = float(self.timing)
            else:
                p = self._period()
                age = p - 0.01 if p > 0.11 else self.trng.uniform(0.04, 0.09)
            nd = round(d + p, 4)
            self.x = self._x_at(nd)                              # the held walk until this decision
            if not self._on():
                return "FELL", f"x {self.x:.2f}, span {self.span} (walking)"
            cap = nd - age
            out, it = self._decide(self._marker_at(self._x_at(cap - MARKER_LAG_S)), self._image(self._x_at(cap)),
                                   cap, nd)
            if out:
                return out
            moved = self._act(it.action if it is not None else None, nd)
            if moved:
                return moved, f"x {self.x:.2f}, span {self.span}"
            d = nd
        return "TIMEOUT", ""
