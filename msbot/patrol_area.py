"""Restricted Patrol Area, step 2: the data and geometry-validation foundation (OFFLINE; nothing reads it at run time).

Design: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RESTRICTED_PATROL_AREA_FEASIBILITY.md, section 9. Owner decisions: ONE
rectangle per map; a single-platform selection is a valid area; visual selection only (the numbers live here, never in
the UI). No Qt, no UI, no navigation hook, no key: Smart Patrol does not use the area in this step.

Coordinates: catalog GEOMETRY px - the pixels of the map's full minimap picture, the space of the catalog's floors
[x1, y1, x2, y2] and ropes (geometry_catalog/source/.../<id>.json) and of the React MapPreviewCard's SVG (picture and
lines in one pixel space, no scale or offset: msbot.ui.map_preview.payload). Origin top-left, y grows downward; 1 px =
the map's WZ scale in game px (16 on every catalog map). Independent of scrolling, registration and the window size.

The file: <data>/map_settings/<map id>/patrol_area.json (the map's settings folder, msbot.map_settings.folder; NOT
farm.json, which save_farm rewrites with its known fields only):
  {"schema": 1, "map_id": "<9 digits>", "rect": [x0, y0, x1, y1] | null, "geometry_pin": "g1:<sha256>" | null,
   "created": <unix time> | null, "updated": <unix time> | null, "saved_by": "<version>" | null, ...unknown fields}
  - rect null = no area (clear() writes it; the map_titles "deactivate, keep the record" pattern - no file deletion);
  - unknown top-level fields are kept on every save and clear (forward compatibility);
  - written atomically (temporary file + os.replace; the temporary file is removed on a failure) and confirmed by
    reading it back (the combat_config / character_keys outcomes: verified / not_saved / unverified / refused);
  - read tolerantly: no file = no area; a damaged file = no area with a note, never a partial area, never an exception;
    another (newer) schema = no area with a note, and it is NEVER overwritten (save / clear refuse it).

Map identity: the catalog map id (9 digits) plus geometry_pin = "g1:" + SHA-256 of the canonical JSON of the map's
[w, h, floors]: exactly what decides which platforms (and their ids, geograph.build) a rectangle contains. Ropes, the
picture and the WZ sidecars (enrichment/, regenerated for x_extent in schema 3) are outside it, so regenerating them
never invalidates an area; a changed floor or map size does (validation code pin_changed)."""
import hashlib
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from .smart_patrol import geograph as GG
from .smart_patrol.world import World

log = logging.getLogger("msbot.patrol_area")

SCHEMA = 1
FILE = "patrol_area.json"
READ_MAX = 64 * 1024                # bytes; a real file is a few hundred bytes
PIN_PREFIX = "g1:"                  # the pin's own version: g1 = sha256 of canonical JSON [w, h, floors]
MAP_ID = re.compile(r"^\d{9}$")     # the catalog's ids (command_bridge._MAP_ID); also keeps the path inside map_settings

# Sizes in geometry px (1 px = 16 game px on every catalog map). PROVISIONAL, documented in the design (section 9):
MIN_W = 4.0       # 64 game px: refuses an accidental click / micro drag; a platform narrower than this still gets an
                  # area (area_for_platform centres a MIN_W wide rectangle on it)
MIN_H = 1.0       # 16 game px: a flat platform needs only height > 0; kept small so floors stacked ~1.2 px apart (FSoE
                  # floor pieces) can still be separated into single-platform areas
PART_MIN = 2.0    # a platform only PARTLY inside counts when at least this much of its walkable length is inside;
                  # less is a sliver touched by an edge (reported, not counted). A platform fully inside always counts.
PICK_ABOVE = 4.0  # area_for_platform: the band above the platform's highest surface point (~ the character's height)
PICK_BELOW = 1.0  # ... and below its lowest surface point
ROUND = 2         # decimals kept in a stored rectangle

OK, WARNING, ERROR = "ok", "warning", "error"
_RANK = {OK: 0, WARNING: 1, ERROR: 2}

# read() statuses
NONE, CLEARED, LOADED, UNREADABLE, OTHER_SCHEMA = "none", "cleared", "ok", "unreadable", "other_schema"
_KNOWN = ("schema", "map_id", "rect", "geometry_pin", "created", "updated", "saved_by")


# ------------------------------------------------------------------------------------------ rectangles
class Rect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def normalize(rect):
    """Rect with x0 <= x1 and y0 <= y1 (corners in any order), rounded to ROUND decimals; None unless `rect` is four
    finite numbers. A zero-size result is returned (validate reports it as empty)."""
    try:
        vals = list(rect)
    except TypeError:
        return None
    if len(vals) != 4 or not all(_num(v) for v in vals):
        return None
    x0, y0, x1, y1 = (round(float(v), ROUND) for v in vals)
    return Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _norm_id(map_id):
    s = str(map_id).strip() if map_id is not None else ""
    return s if MAP_ID.match(s) else None


# ------------------------------------------------------------------------------------------ geometry
def geometry_pin(j):
    """The map-data pin of a catalog geometry dict: PIN_PREFIX + sha256 of the canonical JSON of [w, h, floors]
    (floats as Python prints them, so whitespace, key order or a BOM in the file never change it)."""
    data = json.dumps([float(j["w"]), float(j["h"]), [[float(v) for v in f] for f in j["floors"]]],
                      separators=(",", ":"))
    return PIN_PREFIX + hashlib.sha256(data.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Geometry:
    """What the area functions need of one catalog map, built once (prepare). segs / spans are smart_patrol.world's
    (walkable, non-vertical segments with x1 < x2 per platform id; merged walkable intervals), so a platform here is the
    same platform, with the same id, that Smart Patrol localises on."""
    map_id: str
    w: float
    h: float
    extent: Rect          # the picture (0, 0, w, h), widened to the geometry's own extent (World.bounds)
    pin: str
    segs: dict
    spans: dict

    def platform_ids(self):
        return sorted(self.spans)

    def length(self, pid):
        return sum(b - a for a, b in self.spans.get(pid, ()))


def prepare(map_id, j):
    """Geometry of catalog map `map_id` from its source geometry dict (w, h, floors, ropes). Raises
    geograph.GeometryError for a malformed dict (like Smart Patrol itself)."""
    world = World(j)
    return Geometry(str(map_id), float(j["w"]), float(j["h"]), Rect(*world.bounds), geometry_pin(j),
                    {p: tuple(s) for p, s in world.segs.items()}, {p: tuple(s) for p, s in world.spans.items()})


def geometry_for(catalog, map_id):
    """Geometry of a VALID catalog map (msbot.geometry_catalog.Catalog: the file Smart Patrol loads, map_data.load), or
    None for an unknown / invalid map or a file that cannot be loaded. Never raises."""
    mid = _norm_id(map_id)
    try:
        if mid is None or not catalog.has(mid):
            return None
        return prepare(mid, GG.load(Path(catalog.root) / catalog.maps[mid]["json"]))
    except Exception as e:                                        # noqa: BLE001 - no geometry, explained by the caller
        log.warning("patrol area: geometry of %s not loaded (%s: %s)", map_id, type(e).__name__, e)
        return None


# ------------------------------------------------------------------------------------------ platforms in a rectangle
@dataclass(frozen=True)
class PlatformHit:
    id: int
    state: str            # "full" (the whole walkable platform is inside) | "partial"
    inside: float         # walkable length inside the rectangle, geometry px
    length: float         # the platform's walkable length
    x_range: tuple        # (min x, max x) of the part inside

    @property
    def counted(self):
        return self.state == "full" or self.inside >= PART_MIN - 1e-9

    def to_json(self):
        return {"id": self.id, "state": self.state, "inside": round(self.inside, 2), "length": round(self.length, 2),
                "x_range": [round(v, 2) for v in self.x_range]}


def _inside_x(seg, r):
    """The x interval of one walkable segment whose surface lies inside rectangle r (closed bounds), or None."""
    a, ya, b, yb = seg
    lo, hi = max(a, r.x0), min(b, r.x1)
    if lo > hi:
        return None
    if ya == yb:
        return (lo, hi) if r.y0 <= ya <= r.y1 else None
    k = (yb - ya) / (b - a)                                   # y(x) = ya + k (x - a), monotonic on the segment
    xa, xb = a + (r.y0 - ya) / k, a + (r.y1 - ya) / k         # where y(x) meets y0 and y1
    lo, hi = max(lo, min(xa, xb)), min(hi, max(xa, xb))
    return (lo, max(lo, hi)) if lo <= hi + 1e-9 else None


def _merge(iv):
    """Merged intervals (the World._spans rule: a gap up to geograph's JOIN is walkable)."""
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + GG.JOIN:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _hits(rect, geo):
    """Every platform the rectangle touches (inside length > 0 or a fully inside point-like platform)."""
    out = []
    for pid in geo.platform_ids():
        iv = [i for i in (_inside_x(s, rect) for s in geo.segs.get(pid, ())) if i is not None]
        if not iv:
            continue
        m = _merge(iv); inside = sum(b - a for a, b in m); length = geo.length(pid)
        full = inside >= length - 1e-6
        out.append(PlatformHit(pid, "full" if full else "partial", inside, length, (m[0][0], m[-1][1])))
    return out


def platforms_in(rect, geometry):
    """The platforms that COUNT as inside `rect` (geometry px): fully inside, or partly inside by >= PART_MIN of
    walkable length. A platform counts by its walkable SURFACE: the surface must lie within [y0, y1] (closed) - what the
    editor highlights is exactly what counts (no hidden tolerance). Sorted by platform id."""
    r = normalize(rect)
    if r is None or geometry is None:
        return []
    return [h for h in _hits(r, geometry) if h.counted]


# ------------------------------------------------------------------------------------------ editor helpers
def clamp_to_map(rect, geometry, keep_size=False, min_w=MIN_W, min_h=MIN_H):
    """The rectangle kept on the map picture (geometry.extent) with at least min_w x min_h, for the editor's drag.
    keep_size False (draw, resize): clipped to the picture, then grown around its centre to the minimum size;
    keep_size True (move): shifted back onto the picture with its size unchanged (capped at the picture's size).
    None for an unusable input or no geometry."""
    r = normalize(rect)
    if r is None or geometry is None:
        return None
    e = geometry.extent
    if keep_size:
        w, h = min(r.w, e.w), min(r.h, e.h)
        x0 = min(max(r.x0, e.x0), e.x1 - w); y0 = min(max(r.y0, e.y0), e.y1 - h)
        return normalize((x0, y0, x0 + w, y0 + h))
    x0, y0, x1, y1 = max(r.x0, e.x0), max(r.y0, e.y0), min(r.x1, e.x1), min(r.y1, e.y1)
    if x0 > x1 or y0 > y1:                                     # entirely off the picture: nearest corner area
        x0 = x1 = min(max(r.x0, e.x0), e.x1); y0 = y1 = min(max(r.y0, e.y0), e.y1)
    x0, x1 = _grow(x0, x1, min(min_w, e.w), e.x0, e.x1)
    y0, y1 = _grow(y0, y1, min(min_h, e.h), e.y0, e.y1)
    return normalize((x0, y0, x1, y1))


def _grow(a, b, size, lo, hi):
    """[a, b] grown symmetrically to at least `size`, then shifted into [lo, hi]."""
    if b - a < size:
        c = (a + b) / 2.0; a, b = c - size / 2.0, c + size / 2.0
    if a < lo:
        a, b = lo, lo + (b - a)
    if b > hi:
        a, b = hi - (b - a), hi
    return a, b


def _surface_ys(geo, pid, x0=-math.inf, x1=math.inf):
    """(min y, max y) of platform pid's walkable surface over [x0, x1], or None."""
    ys = []
    for a, ya, b, yb in geo.segs.get(pid, ()):
        lo, hi = max(a, x0), min(b, x1)
        if lo > hi:
            continue
        for x in (lo, hi):
            ys.append(ya + (yb - ya) * ((x - a) / (b - a) if b > a else 0.0))
    return (min(ys), max(ys)) if ys else None


def _ids(r, geo):
    return [h.id for h in platforms_in(r, geo)]


def _widest(ok, good, far):
    """The value farthest from `good` toward `far` (both in geometry px, 0.01 px steps) for which ok(value) holds,
    given ok(good). ok must be monotone (true up to a point, then false): the platforms counted only grow as a band
    grows, so 'no other platform than the tight band's' is."""
    g, f = round(good * 100), round(far * 100)
    if ok(f / 100.0):
        return f / 100.0
    while abs(f - g) > 1:
        m = (g + f) // 2
        g, f = (m, f) if ok(m / 100.0) else (g, m)
    return g / 100.0


def area_for_platform(geometry, platform_id):
    """The rectangle that selects platform `platform_id` (the editor's click-a-platform pick), or None for an unknown
    platform. x: the platform's walkable extent, widened around its centre to MIN_W when narrower; y: PICK_ABOVE above
    its highest surface point to PICK_BELOW below its lowest, kept on the picture (clamp_to_map). When another platform
    would count too, each side of the band is narrowed only as far as needed, never inside the TIGHT band (the
    platform's own surface, grown to MIN_H), so the rectangle holds no other platform than the tight band does: only the
    chosen one, normally. A floor inside the platform's own bounding box, or floors stacked closer than MIN_H, cannot be
    excluded by any rectangle that holds the whole platform; they stay in, and platforms_in / validate show them."""
    geo = geometry
    if geo is None or platform_id not in geo.spans:
        return None
    sp = geo.spans[platform_id]; a, b = sp[0][0], sp[-1][1]
    lo, hi = _surface_ys(geo, platform_id)
    # clamp grows a narrow platform's x range to MIN_W around its centre; the grown range still covers the platform
    r = clamp_to_map((a, lo - PICK_ABOVE, b, hi + PICK_BELOW), geo, min_h=0.0)
    t = clamp_to_map((r.x0, lo, r.x1, hi), geo)               # the tight band (grown to MIN_H around the surface)
    want = _ids(t, geo)
    if _ids(r, geo) == want:
        return r
    y0 = _widest(lambda y: _ids(Rect(t.x0, y, t.x1, t.y1), geo) == want, t.y0, r.y0)
    y1 = _widest(lambda y: _ids(Rect(t.x0, y0, t.x1, y), geo) == want, t.y1, r.y1)
    return normalize((t.x0, y0, t.x1, y1))


# ------------------------------------------------------------------------------------------ validation
@dataclass(frozen=True)
class Finding:
    level: str            # ok | warning | error
    code: str
    text: str

    def to_json(self):
        return {"level": self.level, "code": self.code, "text": self.text}


@dataclass(frozen=True)
class Validation:
    status: str           # the worst finding's level
    findings: tuple
    rect: Rect = None     # the rectangle as it would be used: normalized and clipped to the picture (None: unusable)
    platforms: tuple = () # the platforms that count (PlatformHit), when the rectangle is usable

    @property
    def codes(self):
        return [f.code for f in self.findings]

    def to_json(self):
        return {"status": self.status, "findings": [f.to_json() for f in self.findings],
                "rect": None if self.rect is None else list(self.rect),
                "platforms": [h.to_json() for h in self.platforms]}


# codes (text = what the user reads; no coordinates: the UI is visual only)
NO_GEOMETRY = "no_geometry"
WRONG_MAP = "wrong_map"
EMPTY = "empty"
OUTSIDE_MAP = "outside_map"
CLIPPED = "clipped"
TOO_SMALL = "too_small"
NO_PLATFORM = "no_platform"
PLATFORMS_INSIDE = "platforms_inside"
PLATFORM_SLIVER = "platform_sliver"
PIN_CHANGED = "pin_changed"


def _done(findings, rect=None, platforms=()):
    status = max((f.level for f in findings), key=_RANK.get, default=OK)
    return Validation(status, tuple(findings), rect, tuple(platforms))


def validate(area, geometry):
    """Validation of `area` (a PatrolArea, or a bare rectangle for the editor's live check) on `geometry` (Geometry of
    the map, or None). Never raises. Findings, in order:
      error   no_geometry  no geometry for the map (unknown map, or a map without catalog geometry)
      error   wrong_map    the area belongs to another map than the geometry
      error   empty        no rectangle, a non-finite value, or zero width / height
      error   outside_map  the rectangle does not overlap the map picture
      warning clipped      partly outside the picture: CLIPPED to it (rect = the clipped rectangle)
      error   too_small    narrower than MIN_W or lower than MIN_H geometry px (after clipping)
      error   no_platform  no platform counts as inside (platforms_in)
      ok      platforms_inside  the platforms that count: their ids, fully / partly; exactly one platform is valid
      warning platform_sliver   platforms only touched by an edge (< PART_MIN inside): not included
      warning pin_changed  the map data (geometry pin) differs from the data the area was saved on, or the area has no
                           pin: "review the area" (whether that blocks a run is the owner's decision; not used yet)"""
    try:
        return _validate(area, geometry)
    except Exception as e:                                     # noqa: BLE001 - a bug here must never reach the caller
        log.exception("patrol area: validation failed")
        return _done([Finding(ERROR, EMPTY, f"The area could not be checked ({type(e).__name__}).")])


def _validate(area, geo):
    f = []
    if geo is None:
        return _done([Finding(ERROR, NO_GEOMETRY, "This map has no map geometry, so a patrol area cannot be used "
                                                  "on it.")])
    is_area = isinstance(area, PatrolArea)
    if is_area and str(area.map_id) != geo.map_id:
        return _done([Finding(ERROR, WRONG_MAP, "This patrol area was saved for another map.")])
    r = normalize(area.rect if is_area else area) if area is not None else None
    if r is None or r.w <= 0 or r.h <= 0:
        return _done([Finding(ERROR, EMPTY, "Draw a rectangle on the map.")])
    e = geo.extent
    c = Rect(max(r.x0, e.x0), max(r.y0, e.y0), min(r.x1, e.x1), min(r.y1, e.y1))
    if c.x0 >= c.x1 or c.y0 >= c.y1:
        return _done([Finding(ERROR, OUTSIDE_MAP, "The rectangle is outside the map picture.")])
    if c != r:
        f.append(Finding(WARNING, CLIPPED, "The rectangle reached past the map picture; only the part on the picture "
                                           "is used."))
    if c.w < MIN_W - 1e-9 or c.h < MIN_H - 1e-9:
        f.append(Finding(ERROR, TOO_SMALL, "The rectangle is too small. Draw a larger one, or click a platform to "
                                           "select just that platform."))
        return _done(f, c)
    touched = _hits(c, geo); counted = [h for h in touched if h.counted]
    slivers = [h for h in touched if not h.counted]
    if not counted:
        f.append(Finding(ERROR, NO_PLATFORM, "No platform is inside the rectangle. Include at least one platform."))
    else:
        part = sum(1 for h in counted if h.state == "partial")
        n = len(counted)
        text = (("1 platform is inside" if n == 1 else f"{n} platforms are inside")
                + ("" if not part else " (only partly)" if n == 1 else f" ({part} of them only partly)") + ".")
        f.append(Finding(OK, PLATFORMS_INSIDE, text))
    if slivers:
        f.append(Finding(WARNING, PLATFORM_SLIVER,
                         "1 platform only touches the rectangle's edge and is not included." if len(slivers) == 1 else
                         f"{len(slivers)} platforms only touch the rectangle's edge and are not included."))
    if is_area and area.geometry_pin != geo.pin:
        f.append(Finding(WARNING, PIN_CHANGED, "The map data has changed since this area was saved. Check the area "
                                               "and save it again."))
    return _done(f, c, counted)


# ------------------------------------------------------------------------------------------ the saved area
@dataclass(frozen=True)
class PatrolArea:
    """One map's patrol area in catalog geometry px (normalized: x0 < x1, y0 < y1). extra: the file's unknown top-level
    fields, written back unchanged."""
    map_id: str
    x0: float
    y0: float
    x1: float
    y1: float
    geometry_pin: str = None
    schema: int = SCHEMA
    created: float = None
    updated: float = None
    saved_by: str = None
    extra: dict = field(default_factory=dict, hash=False)

    @property
    def rect(self):
        return Rect(self.x0, self.y0, self.x1, self.y1)

    def to_json(self):
        return {"schema": self.schema, "map_id": self.map_id, "rect": list(self.rect),
                "geometry_pin": self.geometry_pin, "created": self.created, "updated": self.updated,
                "saved_by": self.saved_by, **self.extra}


def make_area(map_id, rect, geometry, now=None):
    """(PatrolArea or None, Validation) for a rectangle the editor produced: validated on the map's geometry; the area
    holds the CLIPPED rectangle and the geometry's pin. None when the validation has an error."""
    mid = _norm_id(map_id)
    if mid is None:
        return None, _done([Finding(ERROR, WRONG_MAP, "Not a map id.")])
    r = normalize(rect)
    probe = PatrolArea(mid, *(r or (0.0, 0.0, 0.0, 0.0)), geometry_pin=getattr(geometry, "pin", None))
    v = validate(probe if r is not None else None, geometry)
    if v.status == ERROR:
        return None, v
    t = time.time() if now is None else now
    return replace(probe, x0=v.rect.x0, y0=v.rect.y0, x1=v.rect.x1, y1=v.rect.y1, created=t, updated=t), v


def area_path(data_root, map_id):
    """<data_root>/map_settings/<map id>/patrol_area.json (= msbot.map_settings.folder(store, map_id) / FILE for a store
    whose root is data_root). ValueError for anything but a 9-digit map id (never a path outside the folder)."""
    mid = _norm_id(map_id)
    if mid is None:
        raise ValueError("not a 9-digit catalog map id")
    return Path(data_root) / "map_settings" / mid / FILE


@dataclass(frozen=True)
class ReadResult:
    status: str           # none | cleared | ok | unreadable | other_schema
    area: PatrolArea = None
    note: str = None      # for the user: why a saved file is not used

    def to_json(self):
        return {"status": self.status, "area": None if self.area is None else self.area.to_json(), "note": self.note}


UNREADABLE_NOTE = "The saved patrol area for this map cannot be used ({why}), so it is ignored."
OTHER_SCHEMA_NOTE = ("The patrol area for this map was saved by a newer version of the bot. This version ignores it "
                     "and does not change it.")


class _Damaged(ValueError):
    pass


class _OtherSchema(ValueError):
    pass


def _parse(raw, mid):
    """(status, area) of the file's bytes; _OtherSchema / _Damaged otherwise. Exactly what save writes, nothing
    partial."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise _Damaged("the file is damaged")
    if not isinstance(doc, dict):
        raise _Damaged("the file is damaged")
    sch = doc.get("schema")
    if type(sch) is not int:
        raise _Damaged("the file has no schema")
    if sch > SCHEMA:
        raise _OtherSchema(f"schema {sch}")
    if sch != SCHEMA:
        raise _Damaged(f"unknown schema {sch}")
    if doc.get("map_id") != mid:
        raise _Damaged("it belongs to another map")
    for k in ("created", "updated"):
        if doc.get(k) is not None and not _num(doc[k]):
            raise _Damaged("the file is damaged")
    pin, by = doc.get("geometry_pin"), doc.get("saved_by")
    if (pin is not None and not isinstance(pin, str)) or (by is not None and not isinstance(by, str)):
        raise _Damaged("the file is damaged")
    extra = {k: v for k, v in doc.items() if k not in _KNOWN}
    rect = doc.get("rect")
    if rect is None:
        if "rect" not in doc:
            raise _Damaged("the file has no rectangle")
        return CLEARED, PatrolArea(mid, 0.0, 0.0, 0.0, 0.0, pin, sch, doc.get("created"), doc.get("updated"), by, extra)
    if not isinstance(rect, list) or len(rect) != 4 or not all(_num(v) for v in rect):
        raise _Damaged("the rectangle is damaged")
    x0, y0, x1, y1 = (float(v) for v in rect)
    if not (x0 < x1 and y0 < y1):
        raise _Damaged("the rectangle is damaged")
    return LOADED, PatrolArea(mid, x0, y0, x1, y1, pin, sch, doc.get("created"), doc.get("updated"), by, extra)


def _raw(path):
    with open(path, "rb") as f:
        raw = f.read(READ_MAX + 1)
    return None if len(raw) > READ_MAX else raw


def read(data_root, map_id):
    """ReadResult of the map's saved area. none: no file (no area, today's behaviour); cleared: the file says no area;
    ok: the area; unreadable / other_schema: no area, with a note. Never raises; never a partial area."""
    try:
        mid = _norm_id(map_id)
        if mid is None:
            return ReadResult(UNREADABLE, note=UNREADABLE_NOTE.format(why="not a map id"))
        try:
            raw = _raw(area_path(data_root, mid))
        except FileNotFoundError:
            return ReadResult(NONE)
        if raw is None:
            return ReadResult(UNREADABLE, note=UNREADABLE_NOTE.format(why="the file is too large"))
        st, area = _parse(raw, mid)
        return ReadResult(st, area if st == LOADED else None)
    except _OtherSchema as e:
        log.warning("patrol area %s: another version's file (%s)", map_id, e)
        return ReadResult(OTHER_SCHEMA, note=OTHER_SCHEMA_NOTE)
    except _Damaged as e:
        log.warning("patrol area %s: unusable (%s)", map_id, e)
        return ReadResult(UNREADABLE, note=UNREADABLE_NOTE.format(why=str(e)))
    except Exception as e:                                     # noqa: BLE001 - OSError and anything else
        log.warning("patrol area %s: unreadable (%s: %s)", map_id, type(e).__name__, e)
        return ReadResult(UNREADABLE, note=UNREADABLE_NOTE.format(why="the file cannot be read"))


# outcomes: the shapes of character_keys.refused / not_saved / unverified (one vocabulary for the bridge)
def _refused(code, reason):
    return {"outcome": "refused", "code": code, "reason": reason}


def _not_saved(reason):
    return {"outcome": "not_saved", "reason": reason}


def _unverified(reason):
    return {"outcome": "unverified", "reason": reason}


def _atomic_write(path, data):
    """config._atomic_write's temporary file + os.replace, plus: the temporary file is removed when the write or the
    replace fails, so a failure leaves the target unchanged and no partial file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _version():
    try:
        from .version import VERSION
        return VERSION
    except Exception:                                          # noqa: BLE001
        return None


def _write(data_root, mid, rect, pin, now, what):
    """One writer for save and clear: keeps the old file's unknown fields and created time; refuses another schema's
    file and a file it cannot read; confirms by reading back. Never raises."""
    path = area_path(data_root, mid)
    try:
        before = _raw(path)
        if before is None:
            return _refused("unreadable", "The saved patrol area cannot be read, so this version does not overwrite "
                                          "it.")
    except FileNotFoundError:
        before = None
    except OSError as e:
        log.warning("patrol area %s: not overwritten, the file cannot be read (%s)", mid, e)
        return _refused("unreadable", "The saved patrol area cannot be read, so this version does not overwrite it.")
    old = None
    if before is not None:
        try:
            old = _parse(before, mid)[1]
        except _OtherSchema:
            return _refused("other_schema", "The patrol area was saved by a newer version of the bot; this version "
                                            "does not overwrite it.")
        except _Damaged:
            old = None                                          # a damaged file is replaced
    t = time.time() if now is None else now
    doc = {"schema": SCHEMA, "map_id": mid, "rect": None if rect is None else list(rect), "geometry_pin": pin,
           "created": (old.created if old is not None and old.created is not None else t), "updated": t,
           "saved_by": _version()}
    extra = dict(old.extra) if old is not None else {}
    extra.update(what)
    doc.update({k: v for k, v in extra.items() if k not in _KNOWN})
    data = (json.dumps(doc, indent=1) + "\n").encode("utf-8")
    why = None
    try:
        _atomic_write(path, data)
    except Exception as e:                                     # noqa: BLE001
        log.warning("patrol area %s: the write failed (%s: %s)", mid, type(e).__name__, e)
        why = f"the patrol area could not be written ({type(e).__name__})"
    try:
        got = path.read_bytes()
    except FileNotFoundError:
        got = None
    except Exception as e:                                     # noqa: BLE001
        return _unverified(f"the patrol area could not be read back ({type(e).__name__})")
    if why is not None and got == before:
        return _not_saved(why)
    if got is None:
        return _unverified("the patrol area is not on disk after the write")
    try:
        st, back = _parse(got, mid)
    except ValueError as e:
        return _unverified(f"the saved patrol area is not usable ({e})")
    have = back.to_json() if st == LOADED else dict(back.to_json(), rect=None)
    if have != json.loads(data.decode("utf-8")):
        return _unverified("the saved patrol area differs from the intended one")
    return {"outcome": "verified", "status": st, "area": have}


def save(data_root, area, now=None):
    """Write `area` (a PatrolArea, normally from make_area) as the map's patrol area: atomic, confirmed by reading back.
    {"outcome": "verified", "status": "ok", "area": {...}} only when the file holds exactly the intended area;
    not_saved (the file is unchanged after a failed write); unverified; refused (code bad_area, other_schema,
    unreadable). The old file's unknown fields and created time are kept. Validation is the caller's (make_area): save
    only refuses a rectangle that is not one. Never raises."""
    try:
        mid = _norm_id(getattr(area, "map_id", None))
        r = normalize(area.rect) if mid is not None else None
        if r is None or r.w <= 0 or r.h <= 0:
            return _refused("bad_area", "There is no rectangle to save.")
        return _write(data_root, mid, r, area.geometry_pin, now, area.extra)
    except Exception as e:                                     # noqa: BLE001
        log.exception("patrol area: save failed")
        return _unverified(f"internal error {type(e).__name__}")


def clear(data_root, map_id, now=None):
    """Remove the map's patrol area: writes the "no area" state (rect null) through the same writer as save - no file
    deletion (the map_titles.delete pattern: deactivate, keep the record), unknown fields kept. Outcome as save, status
    "cleared"; without a file there is nothing to clear: {"outcome": "verified", "status": "none"} and nothing is
    written. Never raises."""
    try:
        mid = _norm_id(map_id)
        if mid is None:
            return _refused("bad_area", "Not a map id.")
        if not area_path(data_root, mid).exists():
            return {"outcome": "verified", "status": NONE, "area": None}
        return _write(data_root, mid, None, None, now, {})
    except Exception as e:                                     # noqa: BLE001
        log.exception("patrol area: clear failed")
        return _unverified(f"internal error {type(e).__name__}")
