"""Restricted Patrol Area at run time (0.1.7; design C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
RESTRICTED_PATROL_AREA_RUNTIME_DESIGN.md, owner decisions OD-1..OD-10 of 2026-12-14 in its section 6).

ONE policy object per run, built by Controller.__init__ from the controller's own World and the saved rectangle
(SmartPatrolConfig.patrol_area, catalog geometry px). OFF (patrol_area None) = no object: every controller hook is
skipped and navigation is today's. The policy answers:
  - allowed(p): the platform is a patrol TARGET - exactly the platforms the editor highlights (patrol_area.platforms_in:
    fully inside, or >= PART_MIN of walkable length inside). Every other platform is TRANSIT only (OD-2);
  - span(p, a, b, margin): the patrol span on an allowed platform, clipped to its inside part, kept one extra turn
    margin from an open end whose fall lands outside the area (C1, PA2 follow-up), and widened to at least WIDEN_K x
    the turn margin + 1 px (OD-8, PROVISIONAL), never beyond (a, b); unchanged elsewhere;
  - plan_return(start, fwd, feasible, prefer): the fewest-transitions route over the controller's own goal transitions
    (sightings.edges' shape) to an allowed platform (OD-1, OD-4).
No key, no timer of the executor, no threshold of perception or safety. Reads msbot.patrol_area (unchanged)."""
from collections import deque

from .. import patrol_area as PA
from . import jumps as JM

OUTSIDE_MAX_S = 120.0     # OD-4 (PROVISIONAL): outside the area this long without reaching it -> a FUNCTIONAL stop
                          # (Controller._latch, the Step 1 class), never a safety stop
WIDEN_K = 2.0             # OD-8 (PROVISIONAL): a clip narrower than WIDEN_K x turn margin + 1 px is widened (turn jitter)
WHOLE_MAP = (-1e9, -1e9, 1e9, 1e9)   # a rectangle around every platform (tests and the OFF-identity check: ON == OFF)
STEP_UP = 2.0             # a floor this much ABOVE an end is walked onto, not fallen past (jumps._first_below's step)


def _landing(world, p, x, y):
    """the platform a walk or glide off p's end lands on, probed at x just beyond the end (jumps.drop_edges' walk-off
    probe, end +- 0.1): the highest floor of ANOTHER platform at most STEP_UP above the end's height y (a neighbour walked
    onto) or below it. jumps._first_below finds the same floor but answers None for a neighbour. None: no floor there."""
    best = None
    for q in world.segs:
        yq = JM._surface(world, q, x) if q != p else None
        if yq is not None and yq >= y - STEP_UP and (best is None or yq < best[0]):
            best = (yq, q)
    return None if best is None else best[1]


class AreaPolicy:
    """allowed platforms and their clips of one rectangle on one World. ValueError when no platform counts (the run's
    geometry is not the one the area was saved on: never silently the whole map, OD-3)."""

    def __init__(self, world, rect):
        r = PA.normalize(rect)
        if r is None:
            raise ValueError(f"patrol area: not a rectangle ({rect!r})")
        geo = PA.Geometry("", 0.0, 0.0, PA.Rect(*world.bounds), "", {p: tuple(s) for p, s in world.segs.items()},
                          {p: tuple(s) for p, s in world.spans.items()})
        hits = PA.platforms_in(r, geo)
        if not hits:
            raise ValueError("patrol area: no platform of this map's geometry is inside the saved rectangle")
        self.rect = r
        self.hits = tuple(hits)
        self.allowed_set = frozenset(h.id for h in hits)
        self.clip = {h.id: tuple(h.x_range) for h in hits}
        # C1 (PA2 follow-up): (p, side, end) of every walkable-piece end of an allowed platform where walking or gliding
        # off lands OUTSIDE the area: on a platform that is not allowed, on a piece the clip misses (inside(), as the
        # controller reads it after the landing), or on no known floor. An area holding every platform completely (the
        # whole map) has none: span() is then exactly as before, every landing being inside.
        whole = all(p in self.clip and self.clip[p][0] <= s[0][0] + 1e-9 and self.clip[p][1] >= s[-1][1] - 1e-9
                    for p, s in world.spans.items() if s)
        self.out_ends = set()
        for p in (() if whole else self.allowed_set):
            for a, b in world.spans.get(p, ()):
                for end, side, k in ((a, "left", -1), (b, "right", 1)):
                    x = end + k * 0.1
                    q = _landing(world, p, x, world.surface_y(p, end))
                    piece = world.span_at(q, x) if q is not None else None
                    if piece is None or not self.inside(q, *piece):
                        self.out_ends.add((p, side, end))

    def allowed(self, p):
        return p in self.allowed_set

    def inside(self, p, a, b):
        """the walkable piece (a, b) of platform p is inside the area: p is allowed and its clip meets this piece (a
        platform whose separate pieces are only partly inside: the other pieces are outside - review M1)."""
        c = self.clip.get(p)
        return c is not None and max(a, c[0]) <= min(b, c[1])

    def span(self, p, a, b, margin):
        """the patrol span on platform p whose walkable span here is (a, b): its inside part, kept at least one more
        margin (the controller's speed-aware turn margin) from an end of (a, b) that is the piece's own open end with a
        landing outside the area (out_ends; C1: the planner already turns one margin before the span's end, and PA2's
        glide past that turn reached the end - an end a physical edge narrowed, or a rectangle edge further inside, is
        unchanged), then at least WIDEN_K x margin + 1 px wide (symmetric, shifted into the kept margins when they leave
        room for it - a narrow rectangle at an open end - else into (a, b)), never beyond (a, b).
        Not allowed, or no inside part on THIS span (a platform whose walkable pieces are separate and only another
        piece counts; the controller then treats this piece as outside, inside()): (a, b) unchanged."""
        c = self.clip.get(p)
        if c is None:
            return a, b
        lo, hi = max(a, c[0]), min(b, c[1])
        if lo > hi:
            return a, b
        lim_a = a + margin if (p, "left", a) in self.out_ends else a        # C1: the open ends kept one margin away
        lim_b = b - margin if (p, "right", b) in self.out_ends else b
        lo, hi = max(lo, lim_a), min(hi, lim_b)
        need = WIDEN_K * margin + 1.0
        if hi - lo < need:
            if lim_b - lim_a < need:          # C1 narrow fix: widen within the kept margins when they leave room for
                lim_a, lim_b = a, b           # OD-8's minimum (a narrow rectangle at an open end); else as before C1
            m = (lo + hi) / 2.0
            lo, hi = m - need / 2.0, m + need / 2.0
            if lo < lim_a:
                lo, hi = lim_a, hi + (lim_a - lo)
            if hi > lim_b:
                lo, hi = lo - (hi - lim_b), lim_b
            lo, hi = max(lo, lim_a), min(hi, lim_b)
        return lo, hi

    def plan_return(self, start, fwd, feasible=None, prefer=None, avoid=None):
        """the way back into the area: dict(goal, first=(to, kind, edge), transitions) or None. Breadth-first over fwd
        ({p: [(to, kind, edge)]}: the goal transitions of sightings.edges plus the dead-end exits) from start to an
        allowed platform: `prefer` (the target of a goal route or of the rope round in progress) when reachable, else
        the nearest (fewest transitions, then the lowest id) - never `avoid` (the platform just left) while another one
        is reachable (review F1: no ping-pong through an outside platform). Outside platforms are crossed (transit,
        OD-2). feasible(kind, edge) checks the FIRST transition only - the others are checked where they start, as for
        every goal route."""
        prev, dq = {start: None}, deque([start])
        while dq:
            u = dq.popleft()
            for q, kind, e in fwd.get(u, ()):
                if q in prev or (u == start and feasible is not None and not feasible(kind, e)):
                    continue
                prev[q] = (u, kind, e); dq.append(q)

        def path(q):
            out = []
            while prev[q] is not None:
                out.append(q); q = prev[q][0]
            return out
        found = {q: len(path(q)) for q in prev if q != start and q in self.allowed_set}
        if not found:
            return None
        pool = [q for q in found if q != avoid] or list(found)
        goal = prefer if prefer in found else min(pool, key=lambda q: (found[q], q))
        first = path(goal)[-1]
        return dict(goal=goal, first=(first,) + prev[first][1:], transitions=found[goal])

    def to_json(self):
        return {"rect": [round(v, 2) for v in self.rect], "platforms": [h.to_json() for h in self.hits]}
