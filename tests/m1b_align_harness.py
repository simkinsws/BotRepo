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
of tests/test_smart_patrol_anchor.py. Outcomes: GRAB, MISS, FELL, ABANDON (reason), TIMEOUT."""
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
                 marker_lag=1, grab_px=0.5, off=(1, 1), validate=False, cfg_kw=None):
        self.mid, self.leg, self.bias, self.off = mid, leg, bias, off
        self.rng = random.Random(seed)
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
    def _marker(self):
        gy = self.w.surface_y(self.leg.start, self.x)
        mx = math.floor(self.x + self.bias + self.off[0]) + 0.5
        my = math.floor(gy - HEIGHT + self.off[1]) + 0.5
        self.lag.append((mx, my))
        return self.lag[0]

    def _image(self):
        img = np.zeros((600, 800, 3), np.uint8)
        gy = self.w.surface_y(self.leg.start, self.x)
        cols = [(r, round(SX + (r["x"] - self.x) * SCALE)) for r in self.w.g["ropes"]]
        if self.decoy is not None:
            cols.append((self.rope, round(SX + (self.rope["x"] - self.x) * SCALE + self.decoy)))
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
    def run(self, seconds=25.0):
        c, off = self.ctl, self.off
        for _ in range(int(seconds / TICK)):
            mk = self._marker()
            loc = Loc("PLATFORM", platform=self.leg.start, x=mk[0] - off[0], offset=off, height=HEIGHT)
            c.loc.locate = lambda *a, _l=loc, **k: _l
            img = self._image()
            o = Observation(frame_id=int(self.t * 100), t=self.t, capture=CaptureStatus.OK, foreground=True,
                            player=PlayerObs(SX, SFEET, (393, 390, 407, 405), 1.0, "left"), player_status=Status.OK,
                            marker=mk, marker_status=Status.OK, hp=VitalObs(100.0), hp_status=Status.OK)

            def fine(leg, _o=o, _img=img):
                h = entry_hit(_img, _o, off, leg, SCALE)
                return h.x if h else None
            it = c.tick(o, (off[0], off[1], 0.9), None, self.t, fine)
            self.log.append((round(self.t, 2), round(self.x, 2), mk[0], it.state, it.action, it.reason,
                             bool(c._anchor_bs) or c.anchor is not None))     # (last: a screen-learned target held)
            if it.recovered == "abandoned" or c.mode not in ("TRAVEL", "CLIMB"):
                return "ABANDON", it.reason
            if it.state == "CLIMB":
                hit = abs(self.x - self.rope["x"]) <= self.grab_px
                return ("GRAB" if hit else "MISS"), f"{self.x - self.rope['x']:+.2f} px from the rope"
            out = self._move(it.action)
            if out:
                return out, f"x {self.x:.2f}, span {self.span}"
            self.t = round(self.t + TICK, 3)
        return "TIMEOUT", ""
