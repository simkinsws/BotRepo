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
import math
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
    drop: float = 0.0         # T2 drop / off: height fallen onto q (minimap px)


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


# --- T2 planned drops (roadmap 7; 2026-12-02) ---------------------------------------------------------------------
# Two kinds, both one-way DOWN onto the first floor below (one-way platforms are landed on while descending):
#   drop  drop-through: standing still over the take-off interval, 'down' held + one jump pulse (the game's down-jump)
#         falls through p onto q directly below (no horizontal motion assumed)
#   off   walk-off: walking off p's open end; the landing range covers the drift of the fastest assumed walk
# ASSUMPTIONS (not measured live): the down-jump drops through any floor that has a floor below it; a fall starts at
# rest and accelerates with the gravity implied by the measured jump (2 x rise / apex^2); the horizontal speed keeps at
# most the walking speed. Real walk-off falls ARE recorded (run 7: 2 -> 5 -> 21 -> 38 -> ground, all recovered).
DROP_MIN = MIN_RISE       # minimap px: a smaller drop is not distinguishable by the localizer
EDGE_CLEAR = 1.0          # minimap px: a landing stays this far inside q's ends
ROPE_CLEAR = 2.0          # minimap px: no drop-through take-off this close to a rope top on p ('down' grabs the rope)
OFF_SPEED = 12.0          # minimap px/s: fastest walk a walk-off landing range covers (measured 11.1-11.7 with Haste)


def fall_s(h, jump, apex=APEX_S):
    """free-fall time from rest over h minimap px with the gravity of the measured jump (2 x rise / apex^2)."""
    return (2 * max(h, 0.0) / (2 * jump / apex ** 2)) ** 0.5


def _first_below(world, p, x, y):
    """(gap, q) of the first floor of ANOTHER platform under height y at x, or None; also None when another floor lies
    within DROP_MIN below or slightly above (a step the character would walk onto / an indistinguishable landing)."""
    near, below = False, []
    for q, segs in world.segs.items():
        if q == p:
            continue
        yq = _surface(world, q, x)
        if yq is None:
            continue
        if y - 2.0 <= yq < y + DROP_MIN:
            near = True
        elif yq >= y + DROP_MIN:
            below.append((yq - y, q))
    return None if near or not below else min(below)


def _inside(world, q, x, m):
    s = world.span_at(q, x)
    return s is not None and s[0] + m <= x <= s[1] - m


def drop_edges(world, jump):
    """{p: [JumpEdge kind 'drop' | 'off', ...]} - planned drops onto the first floor below (geometry + physics only)."""
    out = {}
    tops = [r for r in world.g["ropes"]]
    for p, spans in world.spans.items():
        for a, b in spans:                                                 # drop-through: one interval per target
            runs, x = [], a + INSIDE
            while x <= b - INSIDE:
                y = _surface(world, p, x)
                # map coverage (2026-12-06): never a drop-through take-off over a floor whose WZ foothold forbids the
                # down-jump (forbidFallDown; World.no_fall_at is False everywhere on maps without WZ semantics)
                f = _first_below(world, p, x, y) if y is not None and not world.no_fall_at(p, x) else None
                # y None (x in a joined gap of p's span): no take-off there anyway (f is None). Guarded so a rope top
                # beside such a gap no longer raises (8 of the imported maps crashed the controller's construction)
                near_top = y is not None and any(abs(r["x"] - x) <= ROPE_CLEAR and abs(r["top"] - y) <= 2.0 for r in tops)
                q = f[1] if f is not None and not near_top and _inside(world, f[1], x, EDGE_CLEAR) else None
                if q is not None and runs and runs[-1][0] == q and abs(runs[-1][2] - (x - 0.5)) < 1e-6:
                    runs[-1][2] = x; runs[-1][3] = max(runs[-1][3], f[0])
                elif q is not None:
                    runs.append([q, x, x, f[0]])
                x += 0.5
            best = {}
            for q, lo, hi, h in runs:
                if hi - lo >= 1.0 and (q not in best or hi - lo > best[q][1] - best[q][0]):
                    best[q] = (lo, hi, h)
            for q, (lo, hi, h) in sorted(best.items()):
                out.setdefault(p, []).append(JumpEdge(p, q, "drop", round((lo + hi) / 2, 2), None, 0.0, 0.0,
                                                      lo=round(lo, 2), hi=round(hi, 2), drop=round(h, 2)))
            for end, d, s in ((b, "right", 1), (a, "left", -1)):           # walk-off at an open end
                y = _surface(world, p, end)
                f = _first_below(world, p, end + s * 0.1, y) if y is not None else None
                if f is None or world.span_at(p, end + s * 0.6) is not None:      # p continues: not an end
                    continue
                gap, q = f
                reach = OFF_SPEED * fall_s(gap, jump) + 0.5
                xs = [end + s * k * 0.25 for k in range(1, int(reach / 0.25) + 2)]
                if all((g := _first_below(world, p, x, y)) is not None and g[1] == q for x in xs) and \
                        _inside(world, q, end + s * (reach + 0.25), EDGE_CLEAR - 0.5):
                    out.setdefault(p, []).append(JumpEdge(p, q, "off", end, d, 0.0, 0.0,
                                                          lo=round(min(end, end + s * reach), 2),
                                                          hi=round(max(end, end + s * reach), 2), drop=round(gap, 2)))
    return out


def scc(nodes, edges):
    """{node: component id} - strongly connected components of the directed graph {u: [v, ...]} (iterative Tarjan)."""
    index, low, on, st, comp, n, c = {}, {}, set(), [], {}, [0], [0]
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(edges.get(root, ())))]
        index[root] = low[root] = n[0]; n[0] += 1; st.append(root); on.add(root)
        while work:
            v, it = work[-1]
            w = next(it, None)
            if w is not None:
                if w not in index:
                    index[w] = low[w] = n[0]; n[0] += 1; st.append(w); on.add(w)
                    work.append((w, iter(edges.get(w, ()))))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                while True:
                    w = st.pop(); on.discard(w); comp[w] = c[0]
                    if w == v:
                        break
                c[0] += 1
    return comp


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


# --- J1 (2026-12-03): side jumps from a STANDSTILL -------------------------------------------------------------------
# P-7's cause (log + video): a running side jump is pressed while walking; with the frame-to-key lag (up to ~0.3 s) the
# character walked off the start platform's end before the jump (9 -> 13 6/36, 8 -> 2 6/9 live). Standing jumps never
# failed live (53/53). Measured live (J1 probe, FSoE, 4 jumps): with the direction pressed together with the jump from
# rest, the character moves sideways from the jump's start at ~0.88 x the walking speed (94-103 vs 114 screen px/s, the
# same session). A still character also makes the lag harmless: it does not move before the jump starts.
STAND_SIDE_K = (0.75, 0.95)   # horizontal speed of a standing directional jump / walking speed: band around 0.88
LAND_IN = 0.5                 # minimap px: the character comes down at least this far inside q's near edge
STOP_S = 0.45                 # s: frame-to-key lag (up to ~0.3 s live) + glide (2-3 px at 11.5 px/s): the approach to a
                              # standing side interval taps (never a held walk) within walking speed x this of it
HOLD_S = 2 * APEX_S + 0.05    # s: the jump leg holds the direction this long after the press ('fly' phase)


def stand_side_window(edge, speed, jump, span):
    """side jump from a standstill: (lo, hi) of the take-off x on the start platform such that, for EVERY horizontal
    speed in STAND_SIDE_K x speed, the feet cross q's near edge inside the CLEAR window (as takeoff()) and come down
    >= LAND_IN inside q but never past its far end (incl. the walk while the direction is still held, review); within
    span's ends by 0.3; and containing a point of the marker's x grid (k + 0.5 - the position is observed in 1 px
    steps, so a narrower interval could never be confirmed). None if there is none."""
    need = edge.rise + CLEAR
    if speed <= 0 or need >= jump or span is None:
        return None
    h = (1 - need / jump) ** 0.5
    t1, t2 = APEX_S * (1 - h), APEX_S * (1 + h)
    td = APEX_S * (1 + (1 - edge.rise / jump) ** 0.5)                 # descending through q's surface height
    vl, vh = STAND_SIDE_K[0] * speed, STAND_SIDE_K[1] * speed
    dmin, dmax = vh * t1, min(vl * t2, vl * td - LAND_IN)             # distance from the take-off to q's near edge
    dmin = max(dmin, vh * td + speed * max(HOLD_S - td, 0.0) - (edge.room - 0.5))   # no overshoot of q's far end
    if dmax < dmin:
        return None
    s = 1 if edge.direction == "right" else -1
    lo, hi = sorted((edge.x - s * dmax, edge.x - s * dmin))
    lo, hi = max(lo, span[0] + 0.3), min(hi, span[1] - 0.3)
    g = math.floor(lo) + 0.5
    g = g if g >= lo else g + 1.0
    return (round(lo, 2), round(hi, 2)) if g <= hi else None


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
