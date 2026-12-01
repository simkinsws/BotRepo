"""T1 jump-up transitions (roadmap steps 5/7; user-approved minimal offline implementation 2026-12-01).

Leaving a platform that NO verified rope reaches (e.g. The Forest South of Ellinia ground: run 7 and the agent lab
sessions ended there for good) by jumping UP onto a nearby higher floor - one-way platforms are passed while rising and
landed on while descending. Planned only from rope-less platforms, toward the nearest platform with a rope link, so
rope navigation is unchanged everywhere else (no upward ratchet out of rope regions).

Physics (Step 0, measured live on FSoE, poc_readiness/STEP0_JUMP_MEASUREMENT_REPORT.md): a jump rises JUMP_WORLD_PX
world px (79 measured; v83 constants predict 77), apex after APEX_S (0.27-0.30 measured), and keeps the walking speed
horizontally. In minimap px the rise is JUMP_WORLD_PX / the map scale (screen = world px; FarmConfig's
screen_px_per_minimap_px) - no per-session calibration. Usable rise = rise - MARGIN (0.2 measurement + 0.5 landing
clearance). Rises below MIN_RISE are not planned: the localizer could not tell the two floors apart.

Edges p -> q (q higher by MIN_RISE..usable rise):
  stand  q overlaps p: a standing jump from >= INSIDE px inside q's span (and inside p's span);
  side   q's near end lies within GAP beyond p's end (or overlaps it by < INSIDE): a walking jump from p, timed so the feet are above q's surface
         (+ clearance) when crossing q's edge, landing before q's far end. The take-off point depends on the walking
         speed, so it is computed when the leg starts (takeoff()).
Generic: geometry and physics only - no map values or routes."""
from collections import deque
from dataclasses import dataclass

JUMP_WORLD_PX = 79.0      # measured live (Step 0, FSoE): sprite rise of every jump
APEX_S = 0.28             # measured 0.27-0.30 s (v83: 555 / 2000 = 0.2775)
MARGIN = 0.7              # minimap px: 0.2 measurement + 0.5 landing clearance (Step 0 report, correction 1)
CLEAR = 0.5               # minimap px the feet must be above q's surface when crossing its edge
MIN_RISE = 2.0            # minimap px: smaller rises are not distinguishable by the localizer (BAND 1.5)
GAP = 2.0                 # minimap px: largest horizontal gap a side jump is planned across
INSIDE = 1.5              # minimap px inside q's span for a standing jump


@dataclass(frozen=True)
class JumpEdge:
    start: int
    to: int
    kind: str                 # "stand" | "side"
    x: float                  # stand: take-off x (centre of [lo, hi]); side: q's near edge x
    direction: str = None     # side: "left" | "right" (toward q); stand: None
    rise: float = 0.0         # minimap px (surface of q above p's at the take-off / edge)
    room: float = 0.0         # side: q's walkable length beyond its edge in the jump direction
    lo: float = None          # stand: every take-off x in [lo, hi] lands on q (review: aim at the centre, accept the
    hi: float = None          #        interval - a 1 px target oscillated with key latency and the coarse x bias)


def rise_px(scale):
    return JUMP_WORLD_PX / scale


def _surface(world, p, x):
    for a, ya, b, yb in world.segs.get(p, ()):
        if a <= x <= b:
            return ya + (yb - ya) * (x - a) / (b - a) if b > a else ya
    return None


def edges(world, usable):
    """{p: [JumpEdge, ...]} for every platform pair the measured jump can climb (geometry only)."""
    out = {}
    spans = {p: (min(a for a, _ in s), max(b for _, b in s)) for p, s in world.spans.items() if s}
    for p, (lo, hi) in spans.items():
        for q, (qlo, qhi) in spans.items():
            if q == p:
                continue
            best = None
            a, b = max(lo, qlo + INSIDE), min(hi, qhi - INSIDE)           # standing: under q, inside both
            ok, x = [], a
            while x <= b:
                yp, yq = _surface(world, p, x), _surface(world, q, x)
                if yp is not None and yq is not None and MIN_RISE <= yp - yq <= usable:
                    ok.append((x, yp - yq))
                x += 0.5
            if ok and ok[-1][0] - ok[0][0] >= 1.0:                       # a usable window (review: zero width oscillated)
                xa, xb = ok[0][0], ok[-1][0]
                best = JumpEdge(p, q, "stand", round((xa + xb) / 2, 2), None, round(max(r for _, r in ok), 2),
                                lo=round(xa, 2), hi=round(xb, 2))
            if best is None:
                for d, pe, qe in (("right", hi, qlo), ("left", lo, qhi)):     # side: q's near edge beyond p's end
                    if -INSIDE <= (qe - pe if d == "right" else pe - qe) <= GAP:   # a small overlap: the same move
                        yp, yq = _surface(world, p, pe), _surface(world, q, qe)
                        if yp is not None and yq is not None and MIN_RISE <= yp - yq <= usable:
                            best = JumpEdge(p, q, "side", qe, d, round(yp - yq, 2), round(qhi - qlo, 2))
                            break
            if best is not None:
                out.setdefault(p, []).append(best)
    return out


GAP_S = 0.15              # s: a late frame may come this much after the take-off decision (live: 0.1-0.38 s gaps)


def takeoff(edge, speed, jump, span=None):
    """side jump: the take-off x on the start platform for walking speed `speed` (minimap px/s) and jump rise `jump`
    (minimap px), or None if no take-off lands on q. The feet must be >= rise + CLEAR above p's surface when crossing
    q's edge: y(t) = jump * (1 - (1 - t / APEX_S) ** 2) >= need for t in [t1, t2]; take off in the middle of that window
    and land (2 * APEX_S after take-off) before q's far end. span = p's walkable (lo, hi): the take-off must stay
    >= 0.3 + speed * GAP_S inside p's end in the jump direction (live HHG II: a take-off 0.3 px from the end was walked
    past in one late frame) - farther back within the window if needed, otherwise None (not at this speed)."""
    need = edge.rise + CLEAR
    if speed <= 0 or need >= jump:
        return None
    h = (1 - need / jump) ** 0.5
    t1, t2 = APEX_S * (1 - h), APEX_S * (1 + h)
    d = speed * (t1 + t2) / 2
    if span is not None:
        m = 0.3 + speed * GAP_S
        d = max(d, (edge.x - span[1] + m) if edge.direction == "right" else (span[0] + m - edge.x))
        if d > speed * t2:
            return None
    if speed * 2 * APEX_S - d > edge.room - 0.5:                       # would overshoot q's far end
        return None
    return edge.x - d if edge.direction == "right" else edge.x + d


def escape(p, jump_edges, targets, blocked=frozenset(), feasible=None):
    """first JumpEdge of the fewest-jumps path from rope-less p to any target platform (a platform with a verified
    rope link), or None. Only rope-less platforms are crossed on the way; `feasible(edge)` (e.g. a side jump's take-off
    at the current walking speed) excludes edges the character cannot do now."""
    if p in targets:
        return None
    prev, dq, seen = {}, deque([p]), {p}
    while dq:
        u = dq.popleft()
        for e in sorted(jump_edges.get(u, ()), key=lambda e: (e.rise, e.to)):
            if (e.start, e.to) in blocked or e.to in seen or (feasible is not None and not feasible(e)):
                continue
            prev[e.to] = e; seen.add(e.to)
            if e.to in targets:
                v = e.to
                while prev[v].start != p:
                    v = prev[v].start
                return prev[v]
            dq.append(e.to)
    return None
