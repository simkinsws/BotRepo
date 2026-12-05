"""Mock game for Smart Patrol stage 0 (offline; NOT a game model): frozen geometry + sim World movement rules, engine-like
Observations, R-B8-like delayed MonsterViews, and intents applied only to this mock (never to any input)."""
import hashlib
import random
from collections import deque

import numpy as np

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, MinimapObs, MonsterObs, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph as GG
from msbot.smart_patrol.actions import MockActionSink
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.monster_source import MonsterView
from msbot.smart_patrol.rope_screen import entry_hit
from msbot.smart_patrol.world import State, World

TICK = 0.1
SCREEN_X, SCREEN_FEET = 400.0, 450.0


def geojson(mid):
    c = GC.Catalog(GC.ROOT)
    return GG.load(GC.ROOT / c.maps[mid]["json"])


class SimGame:
    def __init__(self, mid, seed, n_monsters=6, offset=(2, 1), marker_h=4.5, scale=16.0, delay_ticks=5,
                 refuse_climb=False, start=None, grab_truth=1.0, jump_truth=6.0, monster_spans=None, walls=None,
                 quantize=False, grab_px=None, rope_visible=1.0, start_rope=None, marker_lag=0, key_lag=0, hidden=None):
        """marker_lag / key_lag (M1, ARCHITECTURE_DECISION_2026-12-04.md section 6.2; SIMULATOR ASSUMPTION, default 0 =
        the mock as before): the minimap marker shows the position of marker_lag ticks ago, and a key change takes
        effect key_lag ticks later. Measured live (batch_20261204-074140): the marker trails the recognized character by
        about 1-2 ticks, and the character keeps moving after the release. Subclasses inherit both through
        SimGame.observe / SimGame.apply (PhysGame's own air handling reads its keys directly: no key lag there).
        hidden (M2, same section; SIMULATOR ASSUMPTION, default None = the mock as before): where the character is NOT
        recognized - P-10's foreground cover (the Monkey Swamp I grass). Either world regions [(x0, x1, y0, y1)] in
        geometry px, or a callable(gx, gy) -> bool, both of the TRUE game position (geo_pos: the feet on a platform, the
        rope y on a rope; never the lagged marker - the cover hides the sprite where it is). There observe() reports no
        character (player None, Status.NOT_FOUND, as the engine does) while the minimap marker, the registration, HP
        and the monster picture stay exactly as elsewhere. Assumed, not measured: the cover is all-or-nothing per tick
        (no partial head / name-tag reading) and has no other effect on the frame."""
        self.j = geojson(mid); self.w = World(self.j); self.rng = random.Random(seed)
        self.marker_lag, self.key_lag = marker_lag, key_lag
        self.hidden = hidden
        self._markers = deque(maxlen=marker_lag + 1); self._keys = deque()
        self.off, self.h, self.scale, self.delay = offset, marker_h, scale, delay_ticks
        regs = {}
        for p in self.w.spans:
            regs.setdefault(self.w.region[p], []).append(p)
        self.region = max(regs.values(), key=lambda v: (len(v), -min(v)))
        free = [(q, x / 4) for q in sorted(self.region) for a, b in self.w.spans[q] for x in range(int(a * 4) + 8, int(b * 4) - 8)
                if all(abs(x / 4 - r["x"]) >= 3 for r in self.w.g["ropes"])]          # start on open ground (calibration)
        p, x0 = self.rng.choice(free) if start is None else start
        self.s = State(platform=p, x=x0)
        if start_rope is not None:                                     # (rope, y): start HANGING on that link
            self.s = State(rope=start_rope[0], y=start_rope[1])
        self.t, self.fid, self.facing = 0.0, 0, "right"
        spans = [(q, a, b) for q in sorted(self.region) for a, b in self.w.spans[q] if b - a >= 4]
        self.spans = spans; self.mons = [self._spawn(k) for k in range(n_monsters)]; self.dead = []
        self.hist = []; self.violations = []; self.kills = 0; self.refuse_climb = refuse_climb
        self.grab_truth, self.jump_truth = grab_truth, jump_truth      # MOCK physics: what really grabs a rope
        self.jumps = 0; self.grabs = {"up": 0, "jump_up": 0, "down": 0}
        self.rope_visible = rope_visible                       # share of frames the rope is visible on screen
        self.visibility_rng = random.Random(seed)
        self.walls = walls or {}; self.quantize = quantize; self.grab_px = grab_px
        if monster_spans is not None:                                  # e.g. a monster-heavy platform
            self.spans = monster_spans; self.mons = [self._spawn(k) for k in range(n_monsters)]

    def _spawn(self, k):
        q, a, b = self.rng.choice(self.spans)
        return [k, q, self.rng.uniform(a, b), self.rng.choice((-1, 1)), 3]

    def geo_pos(self):
        if self.s.rope is not None:
            return self.w.links[self.s.rope]["x"], self.s.y
        return self.s.x, self.w.surface_y(self.s.platform, self.s.x)

    def screen(self):
        """Render world ropes from game position. The renderer receives no intended leg or observed marker."""
        image = np.zeros((600, 800, 3), np.uint8)
        gx, gy = self.geo_pos()
        for rope in self.w.g["ropes"]:
            x = round(SCREEN_X + (rope["x"] - gx) * self.scale)
            top = max(0, round(SCREEN_FEET + (rope["top"] - gy) * self.scale))
            bottom = min(600, round(SCREEN_FEET + (rope["bottom"] - gy) * self.scale) + 1)
            if 2 <= x < 798 and top < bottom and self.visibility_rng.random() < self.rope_visible:
                image[top:bottom, x - 2:x + 3] = 180
        return image

    def observe(self):
        gx, gy = self.geo_pos()
        my = gy - (self.h if self.s.rope is None else 0.0)
        marker = (round(gx + self.off[0], 2), round(my + self.off[1], 2))
        if self.quantize:
            import math
            marker = (math.floor(marker[0]) + 0.5, math.floor(marker[1]) + 0.5)
        if self.marker_lag:
            self._markers.append(marker); marker = self._markers[0]
        snap = self.hist[0] if len(self.hist) > self.delay else None
        mons = []
        for k, q, x, _, _ in (snap or []):
            sx = SCREEN_X + (x - gx) * self.scale
            feet = SCREEN_FEET + (self.w.surface_y(q, x) - gy) * self.scale
            if 0 <= sx <= 800 and 0 <= feet <= 600:
                mons.append(MonsterObs("mock", sx, feet, (int(sx) - 20, int(feet) - 40, int(sx) + 20, int(feet)), 0.95, "left"))
        hid = self.hidden is not None and self.is_hidden(gx, gy)
        o = Observation(frame_id=self.fid, t=self.t, capture=CaptureStatus.OK, foreground=True,
                        player=None if hid else PlayerObs(SCREEN_X, SCREEN_FEET, (393, 390, 407, 405), 1.0, self.facing),
                        player_status=Status.NOT_FOUND if hid else Status.OK, minimap=MinimapObs((5, 72, 5 + int(self.j["w"]), 72 + int(self.j["h"])), "auto"),
                        minimap_status=Status.OK, marker=marker, marker_status=Status.OK, monsters_status=Status.SKIPPED,
                        hp=VitalObs(100.0), hp_status=Status.OK)
        mv = MonsterView("rb8", True, tuple(mons), self.t - self.delay * TICK, self.fid - self.delay) if snap is not None else None
        return o, (self.off[0], self.off[1], 0.9), mv

    def is_hidden(self, gx, gy):
        """the `hidden` option at the true game position (gx, gy)."""
        if callable(self.hidden):
            return bool(self.hidden(gx, gy))
        return any(x0 <= gx <= x1 and y0 <= gy <= y1 for x0, x1, y0, y1 in self.hidden)

    def apply(self, act):
        if self.key_lag:
            self._keys.append(act); act = self._keys.popleft() if len(self._keys) > self.key_lag else None
        prev = self.s
        if act and "+" in act:                                         # concurrent keys (D65)
            act = self._compound(act)                                  # None: handled here; else the single action
            prev = self.s if act is None else prev
        if act in ("left", "right"):
            self.s = self.w.step(self.s, "WALK_L" if act == "left" else "WALK_R"); self.facing = act
            wx = self.walls.get((self.s.platform, act))
            if wx is not None and ((act == "right" and self.s.x > wx) or (act == "left" and self.s.x < wx)):
                self.s = State(platform=self.s.platform, x=wx)       # an invisible game wall before the geometry end
        elif act in ("tap_left", "tap_right") and self.s.platform is not None:
            a, b = self.w.span_at(self.s.platform, self.s.x)
            x = min(b, max(a, self.s.x + (0.25 if act == "tap_right" else -0.25)))
            self.s = State(platform=self.s.platform, x=x); self.facing = act[4:]
        elif (act in ("up", "down", "jump_up") and self.grab_px is not None and self.s.rope is None
              and ((r := self.w.rope_here(self.s, act != "down")) is None or abs(r["x"] - self.s.x) > self.grab_px)):
            pass                                                          # not exactly over a rope: no grab
        elif act in ("up", "down", "jump_up") and not (self.refuse_climb and self.s.rope is None):
            if act == "jump_up":
                self.jumps += 1
            if self.s.rope is None and act in ("up", "jump_up"):      # entering from below: physical reach
                r = self.w.rope_here(self.s, True)
                gap = (r.get("bottom_gap") or 0.0) if r else None
                reach = self.grab_truth if act == "up" else self.jump_truth
                if r is not None and gap <= reach:
                    self.s = self.w.step(self.s, "CLIMB_UP"); self.grabs[act] += 1
            else:
                was = self.s.rope
                self.s = self.w.step(self.s, "CLIMB_UP" if act in ("up", "jump_up") else "CLIMB_DOWN")
                if was is None and self.s.rope is not None:
                    self.grabs["down"] += 1
        elif act == "attack" and self.s.platform is not None:
            near = [m for m in self.mons if m[1] == self.s.platform and abs(m[2] - self.s.x) <= 70 / self.scale]
            if near:
                m = min(near, key=lambda m: abs(m[2] - self.s.x)); m[4] -= 1
                if m[4] <= 0:
                    self.mons.remove(m); self.dead.append((self.t + 5.0, m[0])); self.kills += 1
        wact = {"left": "WALK_L", "right": "WALK_R", "up": "CLIMB_UP", "jump_up": "CLIMB_UP", "down": "CLIMB_DOWN"}.get(act, "IDLE")
        v = self.w.violations(prev, self.s, wact) if not (act or "").startswith("tap") else []
        if v:
            self.violations.append((self.t, act, v))
        for m in self.mons:
            a, b = self.w.span_at(m[1], m[2]) or (m[2], m[2])
            x = m[2] + m[3] * 0.3
            if not a <= x <= b:
                m[3] = -m[3]; x = min(b, max(a, x))
            m[2] = x
        for d in [d for d in self.dead if d[0] <= self.t]:
            self.dead.remove(d); self.mons.append(self._spawn(d[1]))
        self.hist.append([list(m) for m in self.mons]); self.hist = self.hist[-(self.delay + 1):]
        self.t = round(self.t + TICK, 3); self.fid += 1

    def _compound(self, act):
        """CONCURRENT keys (D65): 'right+up', 'left+up+jump', ... Walking with up held grabs a reachable rope if the path
        walked DURING this tick passes it (the game is continuous; this loop samples at 10 Hz). Same grab tolerance and
        reach rules as the single actions; no new constant. Every other combination is the equivalent single action."""
        toks = set(act.split("+")); side = "right" if "right" in toks else "left" if "left" in toks else None
        if self.s.rope is not None:
            return "up" if "up" in toks else "down" if "down" in toks else None
        if side is None:
            return "jump_up" if {"up", "jump"} <= toks else "up" if "up" in toks else "down" if "down" in toks else None
        if "up" not in toks or self.s.platform is None or self.refuse_climb:
            return side
        x0 = self.s.x; walked = self.w.step(self.s, "WALK_R" if side == "right" else "WALK_L")
        jump = "jump" in toks; reach = self.jump_truth if jump else self.grab_truth
        tol = self.grab_px if self.grab_px is not None else 0.5                  # 0.5 = AT_ROPE of the single 'up'
        lo, hi = min(x0, walked.x) - tol, max(x0, walked.x) + tol
        if jump:
            self.jumps += 1
        for r in self.w.links.values():
            if r["bottom_platform"] == self.s.platform and lo <= r["x"] <= hi and (r.get("bottom_gap") or 0.0) <= reach:
                at = State(platform=self.s.platform, x=r["x"])
                self.s = self.w.step(at, "CLIMB_UP"); self.grabs["jump_up" if jump else "up"] += 1
                v = self.w.violations(at, self.s, "CLIMB_UP")
                if v:
                    self.violations.append((self.t, act, v))
                return None
        prev = self.s; self.s = walked; self.facing = side
        v = self.w.violations(prev, self.s, "WALK_R" if side == "right" else "WALK_L")
        if v:
            self.violations.append((self.t, act, v))
        return None


def run(mid, seed, seconds, cfg=None, game=None, hook=None):
    g = game or SimGame(mid, seed)
    ctl = Controller(g.j, FarmConfig(), cfg or SmartPatrolConfig(enabled=True, jump_grab=True)); sink = MockActionSink()
    h = hashlib.sha1(); out = []
    for k in range(int(seconds / TICK)):
        if hook:
            hook(k, g)
        o, off, mv = g.observe()
        def fine(leg):
            hit = entry_hit(g.screen(), o, off, leg, ctl.farm_cfg.screen_px_per_minimap_px)
            return hit.x if hit else None
        it = ctl.tick(o, off, mv, g.t, fine)
        sent = sink.apply(it)
        g.apply(sent)
        out.append(it); h.update(repr((it.state, it.action, g.s)).encode())
    return g, ctl, sink, out, h.hexdigest()
