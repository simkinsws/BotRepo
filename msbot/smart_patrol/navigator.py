"""Multi-platform patrol inside the character's VERIFIED region of the frozen geometry - with PHYSICAL rope access.

A platform is farmed until both of its ends have been reached without monster activity ("scanned"); then the
navigator picks the next platform reachable over ACCESSIBLE rope legs (fewest legs, then lowest id, not visited in
this round). Monster activity resets the scan - staying on a productive platform is intended (no residence limit).

Rope access per direction (static connectivity != physical accessibility, user observation on Mushroom Garden):
  down    : always (both rope ends are attached; the top is entered from the platform above)
  up      : by "up" only if the rope's bottom is <= grab_reach_px above the floor
  jump_up : otherwise, only with jump-grab enabled and a bottom gap <= jump_reach_px (one jump + up, nothing more)
Ropes that are not verified links are never used. Thresholds are ASSUMPTIONS (minimap px), to be measured live."""
from collections import deque
from dataclasses import dataclass

SCAN_EDGE_PX = 4.0        # geometry px from a platform end that counts as "reached" (edge look-ahead 3 px + 1)


@dataclass(frozen=True)
class Leg:
    rope: int
    x: float                 # rope x (geometry px)
    direction: str           # "up" | "down"
    start: int               # platform the climb starts on
    to: int                  # platform it must end on
    entry: str = None        # "down" | "up" | "jump_up" - how the rope is entered
    window: float = None     # screen search half-width (minimap px) around x; None = the detector's own default
    via: int = None          # M4.2: the planned rope, once the leg continued on an equivalent one (kept for the leg)


class Navigator:
    targets = None           # Restricted Patrol Area (area.py, set by the controller): the platforms the round may target;
    #                          None = every platform. Routes (plan) still cross any platform: the others are transit
    aim = None               # ... with targets: the target of the round's last leg (the controller keeps going there
    #                          when a leg ends on a platform outside the area; never set without targets)

    def __init__(self, world, grab_reach_px=1.0, jump_reach_px=7.0, jump_grab=False):
        self.w = world; self.platform = None; self.reached = set(); self.visited = set()
        self.blocked = {}; self.now = 0.0                       # rope -> until (abandoned legs, recovery)
        self.grab_reach, self.jump_reach, self.jump_grab = grab_reach_px, jump_reach_px, jump_grab

    def entry(self, rope, direction):
        """how a verified rope can be entered for `direction`, or None (physically not accessible)."""
        if direction == "down":
            return "down"
        gap = self.w.links[rope].get("bottom_gap") or 0.0
        if gap <= self.grab_reach:
            return "up"
        if self.jump_grab and gap <= self.jump_reach:
            return "jump_up"
        return None

    def block(self, rope, until):
        self.blocked[rope] = until

    def _edges(self, p):
        for r in sorted(self.w.links.values(), key=lambda r: r["i"]):
            if self.blocked.get(r["i"], -1e9) > self.now:
                continue
            if r["bottom_platform"] == p and self.entry(r["i"], "up"):
                yield r["top_platform"], r["i"], "up"
            if r["top_platform"] == p:
                yield r["bottom_platform"], r["i"], "down"

    def plan(self, start, goal):
        """[(rope, direction, next platform), ...] over accessible legs, or None."""
        prev = {start: None}; q = deque([start])
        while q:
            p = q.popleft()
            if p == goal:
                break
            for nxt, rope, d in self._edges(p):
                if nxt not in prev:
                    prev[nxt] = (p, rope, d); q.append(nxt)
        if goal not in prev:
            return None
        out, p = [], goal
        while prev[p] is not None:
            a, rope, d = prev[p]; out.append((rope, d, p)); p = a
        return out[::-1]

    def region_platforms(self, p):
        return sorted(q for q in self.w.spans if self.w.region[q] == self.w.region[p]
                      and (self.targets is None or q in self.targets))

    def arrive(self, p):
        self.platform = p; self.reached = set(); self.visited.add(p)

    def observe(self, p, x, engaged, span=None):
        """call on every confirmed platform frame; engaged = the local planner is busy with a monster; span = the
        walkable span (narrowed to physical edges found while walking), default the geometry span."""
        if p != self.platform:
            self.arrive(p)
        if engaged:
            self.reached = set(); return
        a, b = span or self.w.span_at(p, x) or (x, x)
        if x <= a + SCAN_EDGE_PX:
            self.reached.add("left")
        if x >= b - SCAN_EDGE_PX:
            self.reached.add("right")

    def has_unvisited(self, p):
        """T2: does the rope round still have an unvisited platform reachable over accessible legs from p?"""
        return any(q not in self.visited and self.plan(p, q) for q in self.region_platforms(p) if q != p)

    @property
    def scanned(self):
        return self.reached == {"left", "right"}

    def next_leg(self, p, now=None):
        """the first accessible leg toward the next reachable platform of the region, or None (stay)."""
        if now is not None:
            self.now = now
        plans = [(q, self.plan(p, q)) for q in self.region_platforms(p) if q != p]
        plans = [(q, legs) for q, legs in plans if legs]
        if not plans:
            return None
        todo = [(q, legs) for q, legs in plans if q not in self.visited]
        if not todo:
            self.visited = {p}; todo = plans
        q, legs = min(todo, key=lambda t: (len(t[1]), t[0]))
        if self.targets is not None:
            self.aim = q
        rope, d, nxt = legs[0]; r = self.w.links[rope]
        return Leg(rope, r["x"], d, p, nxt, self.entry(rope, d))
