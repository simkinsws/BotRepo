"""F1 monster-directed patrol - the pure parts (PRODUCT_EFFECTIVENESS_PROPOSAL.md revision 3, section 6.2; approved by
the user 2026-12-03). No input, no I/O, no pixels: map positions, a small memory and graph searches.

Sightings: a recognised monster gets a map position from the bot's own map position at the PICTURE's capture time (the
controller keeps a short position history); it is placed on the ONE platform whose surface fits its feet within the
level tolerance - two fits or none: ignored. A platform counts as having monsters only when MIN_PICTURES distinct
recognition pictures placed one there within SIGHTING_TTL_S. Sightings of the bot's own platform are cleared once their
positions were on screen while the bot stood there for CLEAR_S without anything recognised on it.

Goals: today's EXECUTABLE transitions only - verified rope legs (not cooling down), T1 jump edges from platforms without
a usable rope (the T1 rule is kept) whose rise is at least GOAL_JUMP_MARGIN under the usable rise, and the kept T2 drops;
nothing blocked this session. Way-back guard: every platform on the path, the goal included, must lead back to the
bot's platform over today's FALLBACK machinery (rope legs, the T1 escape, kept drops), recomputed with the current
blocked edges at every decision. Choice: more monsters, then fewer transitions, at most MAX_TRANSITIONS. A platform
is not a goal again for TRIP_WINDOW_S after MAX_TRIPS trips there without an attack decision.
M5 (M5_PLAN.md): after STALL_S without session progress (an attack decision, or standing on a platform not stood on for
NEW_W s) an idle bot with no plannable monster goal takes a PROGRESS goal - a platform not stood on for NEW_W s - over
the same transitions, guard, feasibility check and trips rule.
Every number here is an initial, generic value - never tuned to make a map pass."""
from collections import deque

from . import jumps as JM

SIGHTING_TTL_S = 60.0
MIN_PICTURES = 2
CLEAR_S = 3.0
LEAVE_AFTER_S = 3.0
GOAL_JUMP_MARGIN = 0.3        # minimap px under the usable rise (goal jumps are optional: an extra safety margin)
MAX_TRANSITIONS = 4
MAX_TRIPS = 2
TRIP_WINDOW_S = 120.0
SCREEN_HALF_W = 400.0         # client px: half the 800 px lab client window (what "on screen" means for clearing)
STALL_S = 60.0                # M5, PROVISIONAL: above every healthy recorded stretch without progress (max 44.5 s)
NEW_W = 120.0                 # M5, PROVISIONAL: a platform not stood on for this long counts as new (= TRIP_WINDOW_S)


def place(world, gx, gy, tol):
    """the ONE platform whose surface at gx lies within tol of gy (geometry px), else None (none or ambiguous)."""
    fits = [q for q in world.spans if world.span_at(q, gx) is not None and abs(world.surface_y(q, gx, near=gy) - gy) <= tol]
    return fits[0] if len(fits) == 1 else None


class Memory:
    """recent sightings per platform: [(picture time, frame id, map x)], and goal trips per platform."""

    def __init__(self, ttl=SIGHTING_TTL_S):
        self.ttl, self.seen, self.trips = ttl, {}, {}

    def add(self, p, t, fid, gx):
        ss = self.seen.setdefault(p, [])
        ss[:] = [s for s in ss if t - s[0] <= self.ttl]                 # bounded during long fights too
        ss.append((t, fid, gx))

    def _fresh(self, now):
        for p in list(self.seen):
            self.seen[p] = [s for s in self.seen[p] if now - s[0] <= self.ttl]
            if not self.seen[p]:
                del self.seen[p]

    def live(self, now):
        """{platform: monsters in its best picture} for platforms seen in >= MIN_PICTURES distinct pictures."""
        self._fresh(now)
        out = {}
        for p, ss in self.seen.items():
            per = {}
            for _, fid, _ in ss:
                per[fid] = per.get(fid, 0) + 1
            if len(per) >= MIN_PICTURES:
                out[p] = max(per.values())
        return out

    def clear(self, p, lo, hi):
        """forget p's sightings whose map x lies in [lo, hi] (they were on screen and nothing is there now)."""
        if p in self.seen:
            self.seen[p] = [s for s in self.seen[p] if not lo <= s[2] <= hi]
            if not self.seen[p]:
                del self.seen[p]

    def trip(self, p, now):
        self.trips.setdefault(p, []).append(now)

    def attacked(self, p):
        self.trips.pop(p, None)

    def suppressed(self, p, now):
        return len([t for t in self.trips.get(p, ()) if now - t <= TRIP_WINDOW_S]) >= MAX_TRIPS


def edges(ctl, now, n1=None):
    """(fwd, back): {platform: [(to, kind, edge)]} of today's executable transitions at `now` and {platform: {to}} of
    today's fallback machinery. kind: 'rope' (edge = (rope, direction)), 'jump' or 'drop' (edge = jumps.JumpEdge).
    N1: goal jumps also from rope platforms (ctl.rope_jumps); the fallback (back) keeps only the T1 escape for jumps.
    n1: whether the drops N1 adds count (the patrol takes them only on an N1 excursion: a route from ctl.n1_home begins
    one, see Controller); None = an excursion is in progress. Without them, exactly today's drop set.
    Reads the controller's state (blocked ropes and jump edges, rope platforms, edge sets); changes nothing."""
    P = list(ctl.world.spans)
    nav = ctl.nav
    fwd, back = {p: [] for p in P}, {p: set() for p in P}
    for r in sorted(ctl.world.links.values(), key=lambda r: r["i"]):
        if nav.blocked.get(r["i"], -1e9) > now:
            continue
        if nav.entry(r["i"], "up"):
            fwd[r["bottom_platform"]].append((r["top_platform"], "rope", (r["i"], "up")))
            back[r["bottom_platform"]].add(r["top_platform"])
        fwd[r["top_platform"]].append((r["bottom_platform"], "rope", (r["i"], "down")))
        back[r["top_platform"]].add(r["bottom_platform"])
    blocked = frozenset(ctl.jump_blocked)
    usable = ctl.jump_px - JM.MARGIN - GOAL_JUMP_MARGIN
    for p, es in ctl.jump_edges.items():
        if p in ctl.rope_platforms:                                     # the T1 rule: no T1 jumps from rope platforms;
            for e in ctl.rope_jumps.get(p, ()):                         # N1: goal jumps (within the goal margin)
                if ctl._ekey(e) not in blocked:
                    fwd[p].append((e.to, "jump", e))
            continue
        for e in es:
            if e.rise <= usable and ctl._ekey(e) not in blocked:
                fwd[p].append((e.to, "jump", e))
        x = JM.escape(p, ctl.jump_edges, ctl.rope_platforms, blocked)
        if x is not None:
            back[p].add(x.to)
    drops = ctl.drop_edges if (ctl.n1_trip if n1 is None else n1) else ctl.drop_edges_base
    for p, es in drops.items():
        for e in es:
            if ctl._ekey(e) not in blocked:
                fwd[p].append((e.to, "drop", e)); back[p].add(e.to)
    return fwd, back


def reach(g, s):
    """platforms reachable from s in g ({p: iterable of q} or {p: [(q, ...)]})."""
    seen, q = {s}, deque([s])
    while q:
        u = q.popleft()
        for v in g.get(u, ()):
            v = v[0] if isinstance(v, tuple) else v
            if v not in seen:
                seen.add(v); q.append(v)
    return seen


def plan(start, live, fwd, back, feasible=None, max_n=MAX_TRANSITIONS):
    """the goal and its first transition, or None. live: {platform: monsters}; feasible(kind, edge) -> bool checks the
    FIRST transition only (later ones are checked when the bot gets there). Breadth-first: the fewest transitions."""
    prev, dq = {start: None}, deque([start])
    while dq:
        u = dq.popleft()
        depth, v = 0, u
        while prev[v] is not None:
            depth += 1; v = prev[v][0]
        if depth >= max_n:
            continue
        for q, kind, e in fwd.get(u, ()):
            if q in prev or (u == start and feasible is not None and not feasible(kind, e)):
                continue
            prev[q] = (u, kind, e); dq.append(q)
    backs = {}

    def returns(x):
        if x not in backs:
            backs[x] = start in reach(back, x)
        return backs[x]
    best = None
    for g, n in live.items():
        if g == start or g not in prev:
            continue
        path, v = [], g
        while prev[v] is not None:
            path.append(v); v = prev[v][0]
        if not all(returns(x) for x in path):                           # the way-back guard, every platform on the path
            continue
        key = (-n, len(path), g)
        if best is None or key < best[0]:
            first = path[-1]
            best = (key, dict(goal=g, monsters=n, transitions=len(path), first=(first,) + prev[first][1:]))
    return None if best is None else best[1]


def goal_reach(ctl, now=0.0):
    """{platform: OTHER platforms the F1 goal transitions reach from it and that lead back to it} (no path-length
    limit, no first-edge check). NOT the reachable-idle measure: session_checks.goal_reach keeps the F0 baseline's own
    definition, frozen with B0. N1's drops count from the platforms where a goal would count them (Controller)."""
    g = {f: edges(ctl, now, n1=f) for f in (False, True)}
    out = {}
    for p in g[False][0]:
        fwd, back = g[bool(ctl.n1_trip or p in ctl.n1_home)]
        out[p] = {q for q in reach(fwd, p) if q != p and p in reach(back, q)}
    return out
