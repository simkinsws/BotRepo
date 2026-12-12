"""Copy of MAPLE_BOT_CONTEXT/sim_proto/world.py (accepted simulation step 1): movement rules + invariants on the
frozen geometry. Used by the navigator (spans, verified links, regions) and by the offline simulation tests."""
"""Synthetic character world on the frozen static geometry (geo_proto/geograph.py). Offline, deterministic.

State: on a platform (platform id, x) or on a rope (rope id, y) - geometry px (minimap pixels).
Actions: WALK_L, WALK_R, CLIMB_UP, CLIMB_DOWN, IDLE. Movement only along walkable platform surfaces and along ropes
whose BOTH ends are attached (geograph "links"); unverified ropes are never used. At a platform end or a wall the
character stops (no falls, no jumps, no physics). Speeds are global assumptions (not measured per map)."""
import bisect
from dataclasses import dataclass

from . import geograph as G  # frozen static geometry baseline

WALK = 1.0           # px per tick (tick = 0.1 s) - assumption
CLIMB = 0.5          # px per tick - assumption
AT_ROPE = 0.5        # px: the character is "at" a rope when this close to its x
GAP = G.JOIN         # gaps up to the platform join rule (0.6 px) inside one platform are walkable
ACTIONS = ("WALK_L", "WALK_R", "CLIMB_UP", "CLIMB_DOWN", "IDLE")


@dataclass(frozen=True)
class State:
    platform: int = None     # set when on a platform
    x: float = 0.0
    rope: int = None         # set when on a rope
    y: float = 0.0


class World:
    def __init__(self, j):
        self.g = G.build(j); self.w, self.h = float(j["w"]), float(j["h"])
        xs = [v for f in j["floors"] for v in (f[0], f[2])] + [r[0] for r in j["ropes"]]
        ys = [v for f in j["floors"] for v in (f[1], f[3])] + [v for r in j["ropes"] for v in r[1:3]]
        # bounds = the declared w x h, widened to the geometry's own extent (some catalog maps have floors outside
        # w x h - a data property, reported by run_checks, not a simulation error)
        self.bounds = (min([0.0] + xs), min([0.0] + ys), max([self.w] + xs), max([self.h] + ys))
        self.geometry_outside_wh = bool(xs) and (min(xs) < 0 or min(ys) < 0 or max(xs) > self.w or max(ys) > self.h)
        self.segs = {}; self.walls = {}
        # map coverage (2026-12-06): floors whose WZ foothold forbids a down-jump (smart_patrol.map_data); without the
        # key (no WZ semantics) nothing is forbidden, as before
        nf = frozenset(j.get("no_fall_down") or ()); self.no_fall = {}
        # 0.1.6 R1 (jump attacks): (platform, segment) -> (left end walled, right end walled) from map_data's
        # "wall_ends" (dataset order, turned to the segment's left / right here); without the key nothing is walled
        we = {int(k): v for k, v in (j.get("wall_ends") or {}).items()}; self.walled = {}
        for i, (x1, y1, x2, y2) in enumerate(j["floors"]):
            p = self.g["platform_of"][i]
            if x1 == x2:
                if y1 != y2:                       # zero-length segments (a point) are neither wall nor floor
                    self.walls.setdefault(p, []).append((x1, min(y1, y2), max(y1, y2)))
            else:
                seg = (x1, y1, x2, y2) if x1 < x2 else (x2, y2, x1, y1)
                self.segs.setdefault(p, []).append(seg)
                if i in nf:
                    self.no_fall.setdefault(p, []).append((min(x1, x2), max(x1, x2)))
                if "wall_ends" in j:               # (a segment stored twice is walled only where both copies are)
                    f = [bool(v) for v in we.get(i, (False, False))]
                    lr = (f[0], f[1]) if x1 < x2 else (f[1], f[0])
                    old = self.walled.get((p, seg), lr)
                    self.walled[(p, seg)] = (old[0] and lr[0], old[1] and lr[1])
        for p in self.segs:
            self.segs[p].sort()
        self.spans = {p: self._spans(s) for p, s in self.segs.items()}
        # verified links only: rope -> (bottom platform, top platform)
        self.links = {r["i"]: r for r in self.g["ropes"]
                      if r["top_state"] == r["bottom_state"] == "attached" and r["top_platform"] != r["bottom_platform"]}
        self.adj = {}
        for r in self.links.values():
            self.adj.setdefault(r["bottom_platform"], []).append((r["top_platform"], r["i"]))
            self.adj.setdefault(r["top_platform"], []).append((r["bottom_platform"], r["i"]))
        self.region = self.g["region_of"]

    @staticmethod
    def _spans(segs):
        out = []
        for a, _, b, _ in segs:
            if out and a <= out[-1][1] + GAP:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return [tuple(s) for s in out]

    # ------------------------------------------------------------------ geometry queries
    def no_fall_at(self, p, x):
        """True if a floor of platform p under x forbids a down-jump (WZ forbidFallDown). Conservative: any flagged
        segment touching x counts."""
        return any(a - 1e-9 <= x <= b + 1e-9 for a, b in self.no_fall.get(p, ()))

    def wall_end(self, p, x, side):
        """0.1.6 R1 (jump attacks): the end point (x, y) on `side` ('left' | 'right') of platform p's walkable span
        containing x when EVERY floor segment forming that end continues into a WZ wall there ("wall_ends", map_data:
        only for a map whose foothold chain passed msbot.wz_map.wall_ends' check), else None - always None without wall
        data. y: the highest of those segments' end points."""
        s = self.span_at(p, x) if self.walled else None
        if s is None:
            return None
        k, e = (0, s[0]) if side == "left" else (2, s[1])
        ends = [g for g in self.segs[p] if abs(g[k] - e) <= 1e-9]
        if not ends or not all(self.walled.get((p, g), (False, False))[k // 2] for g in ends):
            return None
        return e, min(g[k + 1] for g in ends)

    def span_at(self, p, x):
        """the walkable interval of platform p containing x, or None."""
        for a, b in self.spans.get(p, ()):
            if a - 1e-9 <= x <= b + 1e-9:
                return a, b
        return None

    def surface_y(self, p, x, near=None):
        """y of platform p at x (segment spanning x; the one closest to `near` if several; nearest end in a gap)."""
        segs = self.segs[p]; k = bisect.bisect_right(segs, (x, float("inf")))
        cand = [(a, ya, b, yb) for a, ya, b, yb in segs[max(0, k - 40):k] if a <= x <= b]
        if not cand:
            best = min(segs, key=lambda s: min(abs(s[0] - x), abs(s[2] - x)))
            return best[1] if abs(best[0] - x) < abs(best[2] - x) else best[3]
        ys = [ya + (yb - ya) * ((x - a) / (b - a) if b > a else 0) for a, ya, b, yb in cand]
        return min(ys, key=lambda y: abs(y - near)) if near is not None else min(ys)

    def pos(self, s, near=None):
        if s.rope is not None:
            return self.links[s.rope]["x"], s.y
        return s.x, self.surface_y(s.platform, s.x, near)

    def rope_here(self, s, up):
        """a verified rope the character can enter from its platform position (up: from its bottom)."""
        if s.platform is None:
            return None
        for r in self.links.values():
            if abs(r["x"] - s.x) <= AT_ROPE and r["bottom_platform" if up else "top_platform"] == s.platform:
                return r
        return None

    # ------------------------------------------------------------------ dynamics
    def step(self, s, action):
        if s.rope is not None:
            r = self.links[s.rope]
            if action == "CLIMB_UP":
                y = s.y - CLIMB
                return State(platform=r["top_platform"], x=r["x"]) if y <= r["top"] else State(rope=s.rope, y=y)
            if action == "CLIMB_DOWN":
                y = s.y + CLIMB
                return State(platform=r["bottom_platform"], x=r["x"]) if y >= r["bottom"] else State(rope=s.rope, y=y)
            return s                                                    # hold on the rope
        if action in ("WALK_L", "WALK_R"):
            a, b = self.span_at(s.platform, s.x)
            x = min(b, max(a, s.x + (WALK if action == "WALK_R" else -WALK)))  # platform end: stop (no fall)
            for wx, _, _ in self.walls.get(s.platform, ()):              # walls block (never reached or crossed)
                if s.x < wx <= x:
                    x = wx - 1e-6
                elif x <= wx < s.x:
                    x = wx + 1e-6
            return State(platform=s.platform, x=x)
        if action in ("CLIMB_UP", "CLIMB_DOWN"):
            r = self.rope_here(s, action == "CLIMB_UP")
            if r is not None:
                return State(rope=r["i"], y=r["bottom"] if action == "CLIMB_UP" else r["top"])
        return s                                                        # IDLE / no rope here

    # ------------------------------------------------------------------ invariants
    def violations(self, prev, s, action):
        """[] when the transition prev -> s is legal."""
        v = []
        if action not in ACTIONS:
            v.append(f"unknown action {action}")
        if (s.platform is None) == (s.rope is None):
            v.append("state must be on exactly one platform or one rope")
            return v
        if s.rope is not None:
            r = self.links.get(s.rope)
            if r is None:
                v.append(f"rope {s.rope} is not a verified link")
            elif not r["top"] - 1e-6 <= s.y <= r["bottom"] + 1e-6:
                v.append(f"off rope {s.rope}: y {s.y}")
        else:
            if s.platform not in self.spans:
                v.append(f"platform {s.platform} has no walkable surface")
            elif self.span_at(s.platform, s.x) is None:
                v.append(f"off platform {s.platform}: x {s.x}")
        x, y = self.pos(s) if not v else (0, 0)
        bx1, by1, bx2, by2 = self.bounds
        if not v and not (bx1 - 1 <= x <= bx2 + 1 and by1 - 1 <= y <= by2 + 1):
            v.append(f"outside the map ({x:.1f}, {y:.1f})")
        if prev is not None and not v:
            if prev.platform is not None and s.platform is not None:
                if prev.platform != s.platform:
                    v.append(f"platform change {prev.platform} -> {s.platform} without a rope")
                elif abs(s.x - prev.x) > WALK + 1e-6:
                    v.append(f"walk too far {abs(s.x - prev.x):.2f}")
                elif self.span_at(prev.platform, prev.x) != self.span_at(s.platform, s.x):
                    v.append("crossed a gap inside a platform")
            elif prev.rope is not None and s.rope is not None:
                if prev.rope != s.rope or abs(s.y - prev.y) > CLIMB + 1e-6:
                    v.append("rope jump")
            elif prev.platform is not None:                               # platform -> rope
                r = self.links.get(s.rope)
                if r is None or abs(r["x"] - prev.x) > AT_ROPE or prev.platform not in (r["top_platform"], r["bottom_platform"]):
                    v.append("entered a rope away from its attachment")
            else:                                                         # rope -> platform
                r = self.links[prev.rope]
                if s.platform not in (r["top_platform"], r["bottom_platform"]):
                    v.append("left a rope onto an unattached platform")
        return v
