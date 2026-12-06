"""FROZEN copy of MAPLE_BOT_CONTEXT/geo_proto/geograph.py (static geometry baseline, accepted 2026-11-29).
Do not tune: tolerances are part of the frozen baseline. Map coverage (2026-12-06), pass-through only: when the input
carries "ladder" (per rope index, from the WZ flag l; smart_patrol.map_data), each rope object gets "ladder" (True /
False / None); without it the rope objects are exactly as before. Original docstring follows."""
"""Isolated offline map-geometry prototype (static geometry only; no engine, no game, no inputs).

Builds, from one map JSON of the existing catalog (w, h, floors [x1,y1,x2,y2], ropes [x, y_top, y_bottom, v4]):
  platforms  - floor segments chained at their end points (same rule as msbot.geometry.load_files: end points
               within 0.6 px join); vertical segments are walls (kept in the chain, never a walking surface)
  rope ends  - top / bottom attached to a platform surface at the rope's x, or UNVERIFIED (a surface exists nearby
               but outside the tolerance), or NONE. Nothing is forced.
  regions    - platforms connected by ropes whose BOTH ends are attached (walking along a platform + climbing).
Excluded by scope: jumps, falls, portals, physics; ropes crossing a platform mid-way are reported, not linked.
v4 (4th rope value) is ignored: 0 for all 2,434 catalog ropes, meaning unknown. Rope vs ladder: not distinguishable.

Global tolerances (minimap px), set ONCE from the catalog-wide distribution of rope end gaps (2,434 ropes, see
GEO_PROTOTYPE_REPORT.md), never per map:
  TOP_OK 1.0     91 % of rope tops lie within 0.5 px of a floor; next values start at ~4 px (natural break)
  BOTTOM_OK 6.0  ropes end above the floor below them: 88 % within 6 px, sparse tail beyond (natural break)
  NEAR 15.0      a surface within this distance but outside the tolerance -> UNVERIFIED (reported, not linked)
  SIDE 2.0       a surface ending <= 2 px beside the rope (within the tolerance) -> UNVERIFIED
  JOIN_NEAR 1.5  two chains whose end points are 0.6-1.5 px apart -> possible join, UNVERIFIED (not merged)
"""
import json
import math
from pathlib import Path

JOIN = 0.6
JOIN_NEAR = 1.5
TOP_OK = 1.0
BOTTOM_OK = 6.0
NEAR = 15.0
SIDE = 2.0           # a surface ending within this many px beside the rope -> candidate (unverified)
STEEP = 1.0          # |dy/dx| above this: steep slope, walkability unverified (reported only)


class GeometryError(ValueError):
    pass


def _check(j):
    for k in ("w", "h", "floors", "ropes"):
        if k not in j:
            raise GeometryError(f"missing '{k}'")
    for s in j["floors"]:
        if len(s) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in s):
            raise GeometryError(f"malformed floor {s}")
    for r in j["ropes"]:
        if len(r) < 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in r[:3]):
            raise GeometryError(f"malformed rope {r}")


def _groups(segs, tol):
    """union-find of segments whose end points are within tol (|dx| <= tol and |dy| <= tol), grid-bucketed."""
    parent = list(range(len(segs)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    grid = {}
    for i, s in enumerate(segs):
        for p in ((s[0], s[1]), (s[2], s[3])):
            gx, gy = math.floor(p[0] / max(tol, 1e-9)), math.floor(p[1] / max(tol, 1e-9))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j, q in grid.get((gx + dx, gy + dy), ()):
                        if j != i and abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol:
                            parent[find(i)] = find(j)
            grid.setdefault((gx, gy), []).append((i, p))
    return [find(i) for i in range(len(segs))]


def build(j):
    """Graph of one map (dict). Raises GeometryError for malformed input."""
    _check(j)
    segs = [tuple(map(float, s)) for s in j["floors"]]
    root = _groups(segs, JOIN)
    ids = {r: k for k, r in enumerate(dict.fromkeys(root))}
    pid = [ids[r] for r in root]
    n = len(ids)
    length = [0.0] * n; steep = 0; walls = 0
    for i, (x1, y1, x2, y2) in enumerate(segs):
        length[pid[i]] += math.hypot(x2 - x1, y2 - y1)
        if x1 == x2:
            walls += 1
        elif abs((y2 - y1) / (x2 - x1)) > STEEP:
            steep += 1

    def surfaces(x, tol=0.0):
        """[(y, platform)] of walkable (non-vertical) segments spanning x (or ending within tol px of x)."""
        out = []
        for i, (x1, y1, x2, y2) in enumerate(segs):
            if x1 == x2:
                continue
            a, b = (x1, x2) if x1 < x2 else (x2, x1)
            if a - tol <= x <= b + tol:
                u = min(max(x, a), b)
                out.append((y1 + (y2 - y1) * (u - x1) / (x2 - x1), pid[i]))
        return out

    ropes = []
    lad = j.get("ladder")
    for k, r in enumerate(j["ropes"]):
        x, top, bot = float(r[0]), float(min(r[1], r[2])), float(max(r[1], r[2]))
        s = surfaces(x)
        t = min(((abs(y - top), p) for y, p in s), default=(None, None))
        b = min(((y - bot, p) for y, p in s if y >= bot - 0.5), default=(None, None))
        cross = sorted({p for y, p in s if top + TOP_OK < y < bot - 0.5})
        rope = dict(i=k, x=x, top=top, bottom=bot, top_gap=t[0], bottom_gap=b[0], crossings=cross)
        n_ = surfaces(x, SIDE)                      # surfaces ending just beside the rope: candidates only
        tn = min(((abs(y - top), p) for y, p in n_), default=(None, None))
        bn = min(((y - bot, p) for y, p in n_ if y >= bot - 0.5), default=(None, None))
        rope["top_state"], rope["top_platform"] = _state(t, TOP_OK, tn)
        rope["bottom_state"], rope["bottom_platform"] = _state(b, BOTTOM_OK, bn)
        if lad is not None:
            rope["ladder"] = None if k >= len(lad) or lad[k] is None else bool(lad[k])
        ropes.append(rope)

    # regions: platforms joined by ropes attached at both ends (walk along a platform, climb a rope)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    links = []
    for r in ropes:
        if r["top_state"] == r["bottom_state"] == "attached" and r["top_platform"] != r["bottom_platform"]:
            parent[find(r["top_platform"])] = find(r["bottom_platform"])
            links.append((r["bottom_platform"], r["top_platform"], r["i"]))
    region = [find(p) for p in range(n)]
    rid = {r: k for k, r in enumerate(sorted(set(region), key=lambda q: -sum(length[p] for p in range(n) if region[p] == q)))}
    region = [rid[r] for r in region]
    reg_len = {}
    for p in range(n):
        reg_len[region[p]] = reg_len.get(region[p], 0.0) + length[p]

    near = _groups(segs, JOIN_NEAR)       # possible joins not taken (0.6-1.5 px): unverified, not merged
    near_joins = n - len(set(near))      # merges the 1.5 px rule would add: possible joins, NOT taken

    total = sum(length) or 1.0
    return dict(
        w=j["w"], h=j["h"], segments=len(segs), walls=walls, steep=steep, platforms=n, platform_of=pid,
        platform_len=[round(v, 1) for v in length], ropes=ropes, links=links, region_of=region,
        regions=len(reg_len), largest_region_share=round(max(reg_len.values(), default=0) / total, 3),
        multi_platform_regions=sum(1 for q in reg_len if sum(1 for p in range(n) if region[p] == q) > 1),
        near_joins=near_joins)


def _state(gap_platform, ok, beside):
    """attached: a surface spans the rope's x within the tolerance; unverified: a surface within NEAR px, or one ending
    within SIDE px beside the rope within the tolerance; none otherwise."""
    g, p = gap_platform
    if g is not None and g <= ok:
        return "attached", p
    if g is not None and g <= NEAR:
        return "unverified", p
    if beside[0] is not None and beside[0] <= ok:
        return "unverified", beside[1]
    return "none", None


def summary(g):
    rs = g["ropes"]
    both = sum(1 for r in rs if r["top_state"] == r["bottom_state"] == "attached")
    unver = sum(1 for r in rs for e in ("top_state", "bottom_state") if r[e] == "unverified")
    none = sum(1 for r in rs for e in ("top_state", "bottom_state") if r[e] == "none")
    return dict(segments=g["segments"], walls=g["walls"], steep=g["steep"], platforms=g["platforms"],
                ropes=len(rs), ropes_both_attached=both, rope_ends_unverified=unver, rope_ends_none=none,
                rope_mid_crossings=sum(len(r["crossings"]) for r in rs), rope_links=len(g["links"]),
                regions=g["regions"], multi_platform_regions=g["multi_platform_regions"],
                largest_region_share=g["largest_region_share"], near_joins=g["near_joins"])


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


if __name__ == "__main__":
    import sys
    print(json.dumps(summary(build(load(Path(sys.argv[1])))), indent=1))
