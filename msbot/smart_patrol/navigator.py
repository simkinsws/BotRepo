"""Multi-platform patrol inside the character's VERIFIED region of the frozen geometry.

A platform is farmed until both of its ends have been reached without monster activity ("scanned"); then the
navigator picks the next platform of the region (fewest verified ropes, then lowest id, not visited in this round) and
returns the first leg: the rope to climb and the platform it leads to. Monster activity on the platform resets the
scan. Only verified links (both rope ends attached) are ever used; unverified ropes and jumps / falls never are."""
from dataclasses import dataclass

from . import route as R

SCAN_EDGE_PX = 4.0        # geometry px from a platform end that counts as "reached" (edge look-ahead 3 px + 1)


@dataclass(frozen=True)
class Leg:
    rope: int
    x: float                 # rope x (geometry px)
    direction: str           # "up" | "down"
    start: int               # platform the climb starts on
    to: int                  # platform it must end on


class Navigator:
    def __init__(self, world):
        self.w = world; self.platform = None; self.reached = set(); self.visited = set()

    def region_platforms(self, p):
        return sorted(q for q in self.w.spans if self.w.region[q] == self.w.region[p])

    def arrive(self, p):
        self.platform = p; self.reached = set(); self.visited.add(p)

    def observe(self, p, x, engaged):
        """call on every confirmed platform frame; engaged = the local planner is busy with a monster."""
        if p != self.platform:
            self.arrive(p)
        if engaged:
            self.reached = set(); return
        a, b = self.w.span_at(p, x) or (x, x)
        if x <= a + SCAN_EDGE_PX:
            self.reached.add("left")
        if x >= b - SCAN_EDGE_PX:
            self.reached.add("right")

    @property
    def scanned(self):
        return self.reached == {"left", "right"}

    def next_leg(self, p):
        """the first leg toward the next platform of the region, or None (single-platform region)."""
        options = [q for q in self.region_platforms(p) if q != p]
        if not options:
            return None
        todo = [q for q in options if q not in self.visited] or options
        if not [q for q in options if q not in self.visited]:
            self.visited = {p}
        plans = [(len(legs), q, legs) for q in todo for legs in [R.plan(self.w, p, q)] if legs]
        if not plans:
            return None
        _, q, legs = min(plans, key=lambda t: (t[0], t[1]))
        rope, nxt = legs[0]; r = self.w.links[rope]
        return Leg(rope, r["x"], "up" if nxt == r["top_platform"] else "down", p, nxt)
