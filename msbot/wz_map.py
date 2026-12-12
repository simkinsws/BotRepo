"""Generic WZ map reader, dataset cross-check and ENRICHMENT for the geometry catalog (map coverage, 2026-12-06).

The catalog's map data (`{w, h, floors, ropes}` in minimap px) is a third-party conversion that lost some of the game's
semantics: the minimap scale (mag), the ladder flag `l` of every rope, the foothold flags (e.g. forbidFallDown) and the
foothold chains (prev / next). The lab server's own WZ data (Cosmic `wz/Map.wz/Map/Map<d>/<id>.img.xml`, XML export)
still has them. This module, the same code for every map (no map-specific value anywhere):
  read(path)              the WZ map: miniMap, footholds (with every extra property as a flag), ladderRope
  cross_check(geo, ...)   does the dataset geometry equal the WZ geometry after px = (world + center) / 2^mag?
                          minimap size (rounded, as the dataset stores it), the PNG = the WZ minimap canvas, every floor
                          = one non-wall WZ foothold and every rope = one WZ ladderRope within TOL minimap px (both
                          ways, counts equal). Walls (vertical footholds) are not in the dataset: counted, not compared.
  enrichment(...)         the GENERATED per-map sidecar: scale, minimap / world frame, per-rope ladder flag and WZ id,
                          per-floor WZ foothold (layer, group, id, prev, next) and flags, the map's fieldLimit bits
                          (info; e.g. CANNOTJUMPDOWN), the x extent of ALL its footholds (walls included), with
                          provenance (the WZ file's path relative to the Cosmic root and its SHA-256, the dataset files'
                          SHA-256, GENERATOR).
Nothing here reads the game, sends input or writes anything; the WZ files are only read. A map whose data disagree is
reported, never forced through (msbot.map_import)."""
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

GENERATOR = "msbot.wz_map 3"
SCHEMA = 3                # 2: + field_limit; 3: + x_extent
TOL = 0.1                 # minimap px: the dataset stores 0.1 px (FSoE check: max error 0.05); a little float slack
WZ_MAP_DIR = PurePosixPath("wz/Map.wz/Map")
GEOMETRY_KEYS = ("x1", "y1", "x2", "y2", "prev", "next")


def rel_path(mid):
    """the WZ file of 9-digit map id `mid`, relative to the Cosmic root (wz/Map.wz/Map/Map<first digit>/<id>.img.xml)."""
    return WZ_MAP_DIR / f"Map{mid[0]}" / f"{mid}.img.xml"


def wz_file(cosmic_root, mid):
    return Path(cosmic_root) / rel_path(mid)


def _value(node):
    v = node.get("value")
    if node.tag in ("int", "short", "long"):
        return int(v)
    if node.tag in ("float", "double"):
        return float(v)
    return v


def _props(node):
    """{name: value} of the simple (valued) children of an imgdir."""
    return {c.get("name"): _value(c) for c in node if c.get("value") is not None}


def read(path):
    """The WZ map at `path` (XML export): dict(minimap, footholds, ropes, info). minimap None when the map has none."""
    top = {c.get("name"): c for c in ET.parse(path).getroot()}
    mm = None
    if top.get("miniMap") is not None:
        p = _props(top["miniMap"])
        canvas = next((c for c in top["miniMap"] if c.tag == "canvas"), None)
        mm = dict(width=p.get("width"), height=p.get("height"), centerX=p.get("centerX"), centerY=p.get("centerY"),
                  mag=p.get("mag"), canvas=[int(canvas.get("width")), int(canvas.get("height"))]
                  if canvas is not None and canvas.get("width") else None)
    fh = []
    if top.get("foothold") is not None:
        for layer in top["foothold"]:
            for group in layer:
                for f in group:
                    p = _props(f)
                    fh.append(dict(layer=int(layer.get("name")), group=int(group.get("name")), id=int(f.get("name")),
                                   x1=p["x1"], y1=p["y1"], x2=p["x2"], y2=p["y2"], prev=p.get("prev", 0),
                                   next=p.get("next", 0), flags={k: v for k, v in p.items() if k not in GEOMETRY_KEYS}))
    ropes = []
    if top.get("ladderRope") is not None:
        for r in top["ladderRope"]:
            p = _props(r)
            ropes.append(dict(id=int(r.get("name")), x=p["x"], y1=p["y1"], y2=p["y2"], l=p.get("l"), uf=p.get("uf"),
                              page=p.get("page")))
    info = _props(top["info"]) if top.get("info") is not None else {}
    return dict(minimap=mm, footholds=fh, ropes=ropes, info=info)


def _err(o, t, segment):
    """max abs coordinate difference; a floor segment may be stored in either direction ((x1, y1) <-> (x2, y2))."""
    e = max(abs(a - b) for a, b in zip(o, t))
    if segment:
        e = min(e, max(abs(o[0] - t[2]), abs(o[1] - t[3]), abs(o[2] - t[0]), abs(o[3] - t[1])))
    return e


def _assign(cands, n):
    """maximum one-to-one assignment ours -> theirs (Kuhn's augmenting paths, iterative). cands[i]: candidate indexes of
    ours item i in preference order (smallest error first). Returns [theirs index or None per ours item]. A greedy pass
    is not enough: tiny footholds that round to the same 0.1 px values tie (Monkey Swamp I)."""
    owner, mine = [None] * n, [None] * len(cands)
    for u in range(len(cands)):
        seen, stack = set(), [[u, 0, None]]
        while stack:
            fr = stack[-1]
            if fr[1] >= len(cands[fr[0]]):
                stack.pop(); continue
            k = cands[fr[0]][fr[1]]; fr[1] += 1
            if k in seen:
                continue
            seen.add(k)
            if owner[k] is None:                      # augment: each level takes the item its child gave up
                while stack:
                    v, _, k_in = stack.pop()
                    owner[k] = v; mine[v] = k; k = k_in
                break
            stack.append([owner[k], 0, k])
    return mine


def _match(ours, theirs, tol, segment=False):
    """one-to-one match of coordinate tuples within tol (max abs difference; segments in either direction), grid-
    bucketed on both end points. Returns ([index into theirs or None per ours item], [error per matched ours item])."""
    grid = {}
    for k, t in enumerate(theirs):
        keys = {(round(t[0]), round(t[1]))} | ({(round(t[2]), round(t[3]))} if segment else set())
        for g in keys:
            grid.setdefault(g, []).append(k)
    cands = []
    for o in ours:
        found = {}
        for gx, gy in {(round(o[0]), round(o[1]))}:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for k in grid.get((gx + dx, gy + dy), ()):
                        e = _err(o, theirs[k], segment)
                        if e <= tol + 1e-9:
                            found[k] = e
        cands.append(sorted(found, key=lambda k: (found[k], k)))
    out = _assign(cands, len(theirs))
    return out, [_err(o, theirs[k], segment) for o, k in zip(ours, out) if k is not None]


def cross_check(geo, png_size, wz, tol=TOL):
    """dict(ok, problems, floor_fh, rope_wz, stats). geo: the dataset map {w, h, floors, ropes}; png_size: (w, h) of
    its PNG or None; wz: read(). floor_fh[i] / rope_wz[k]: index into wz["footholds"] / wz["ropes"] (None = unmatched).
    ok only if nothing disagrees: a map with one unexplained floor or rope is a MISMATCH (reported, not imported)."""
    problems, mm = [], wz["minimap"]
    res = dict(ok=False, problems=problems, floor_fh=[], rope_wz=[], stats={})
    if mm is None or any(mm.get(k) is None for k in ("width", "height", "centerX", "centerY", "mag")):
        problems.append("the WZ map has no complete miniMap (width, height, centerX, centerY, mag)")
        return res
    s = 2 ** mm["mag"]; cx, cy = mm["centerX"], mm["centerY"]
    for name, have, world in (("w", geo["w"], mm["width"]), ("h", geo["h"], mm["height"])):
        if abs(have - world / s) > 0.5 + 1e-9:
            problems.append(f"minimap {name} {have} != WZ {world} / {s} = {world / s:.2f} (beyond rounding)")
    if png_size is not None and mm.get("canvas") is not None and list(png_size) != list(mm["canvas"]):
        problems.append(f"PNG {png_size[0]}x{png_size[1]} != WZ minimap canvas {mm['canvas'][0]}x{mm['canvas'][1]}")
    walls = [k for k, f in enumerate(wz["footholds"]) if f["x1"] == f["x2"]]
    cand = [k for k, f in enumerate(wz["footholds"]) if f["x1"] != f["x2"]]
    conv = [((wz["footholds"][k]["x1"] + cx) / s, (wz["footholds"][k]["y1"] + cy) / s,
             (wz["footholds"][k]["x2"] + cx) / s, (wz["footholds"][k]["y2"] + cy) / s) for k in cand]
    m, ferr = _match([tuple(f) for f in geo["floors"]], conv, tol, segment=True)
    res["floor_fh"] = [None if k is None else cand[k] for k in m]
    lost_ours = sum(1 for k in m if k is None)
    lost_wz = len(cand) - (len(m) - lost_ours)
    if lost_ours:
        problems.append(f"{lost_ours} of {len(geo['floors'])} floors have no WZ foothold within {tol} px")
    if lost_wz:
        problems.append(f"{lost_wz} of {len(cand)} WZ footholds (walls excluded) have no floor within {tol} px")
    rconv = [((r["x"] + cx) / s, (min(r["y1"], r["y2"]) + cy) / s, (max(r["y1"], r["y2"]) + cy) / s) for r in wz["ropes"]]
    rm, rerr = _match([(r[0], min(r[1], r[2]), max(r[1], r[2])) for r in geo["ropes"]], rconv, tol)
    res["rope_wz"] = rm
    lost_r = sum(1 for k in rm if k is None)
    if lost_r:
        problems.append(f"{lost_r} of {len(geo['ropes'])} ropes have no WZ ladderRope within {tol} px")
    if len(wz["ropes"]) - (len(rm) - lost_r):
        problems.append(f"{len(wz['ropes']) - (len(rm) - lost_r)} of {len(wz['ropes'])} WZ ladderRopes have no rope "
                        f"within {tol} px")
    res["stats"] = dict(floors=len(geo["floors"]), wz_footholds=len(wz["footholds"]), wz_walls=len(walls),
                        ropes=len(geo["ropes"]), wz_ropes=len(wz["ropes"]), max_floor_err=round(max(ferr, default=0), 4),
                        max_rope_err=round(max(rerr, default=0), 4), scale=s)
    res["ok"] = not problems
    return res


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def enrichment(mid, wz, check, wz_rel, wz_sha, json_sha, png_sha):
    """The GENERATED sidecar of one cross-checked map (check["ok"] must be True). Indexes follow the dataset's own
    floor / rope order, so a consumer joins it to the unchanged source file by position."""
    if not check["ok"]:
        raise ValueError(f"{mid}: the WZ cross-check failed - no enrichment for a mismatching map")
    mm = wz["minimap"]; fh = wz["footholds"]
    floors = [[fh[k]["layer"], fh[k]["group"], fh[k]["id"], fh[k]["prev"], fh[k]["next"]] for k in check["floor_fh"]]
    flags = {str(i): fh[k]["flags"] for i, k in enumerate(check["floor_fh"]) if fh[k]["flags"]}
    ropes = [dict(wz=wz["ropes"][k]["id"], ladder=None if wz["ropes"][k]["l"] is None else bool(wz["ropes"][k]["l"]),
                  uf=wz["ropes"][k]["uf"], page=wz["ropes"][k]["page"]) for k in check["rope_wz"]]
    return dict(
        schema=SCHEMA, generator=GENERATOR, map_id=mid,
        provenance=dict(wz=dict(path=str(wz_rel), sha256=wz_sha), dataset=dict(json_sha256=json_sha, png_sha256=png_sha)),
        minimap=dict(width=mm["width"], height=mm["height"], centerX=mm["centerX"], centerY=mm["centerY"], mag=mm["mag"],
                     canvas=mm["canvas"]),
        scale=float(2 ** mm["mag"]),                   # screen (= world) px per minimap px
        world=dict(left=-mm["centerX"], top=-mm["centerY"], width=mm["width"], height=mm["height"]),
        ropes=ropes, floors=floors, floor_flags=flags, walls=check["stats"]["wz_walls"], check=check["stats"],
        field_limit=int(wz["info"].get("fieldLimit") or 0),    # the map's fieldLimit bits (0 when the WZ has none)
        x_extent=x_extent(wz))


def x_extent(wz):
    """[min, max] x (minimap px, rounded to 0.01) over ALL of the map's WZ footholds - floors and walls alike - in the
    dataset's frame px = (world + centerX) / 2 ** mag; None for a map without footholds. The game keeps the character
    within its footholds' extent [H]: an end of a walkable span at it has no ground beyond it."""
    mm, fh = wz["minimap"], wz["footholds"]
    xs = [(f[k] + mm["centerX"]) / 2 ** mm["mag"] for f in fh for k in ("x1", "x2")]
    return [round(min(xs), 2), round(max(xs), 2)] if xs else None


def wall_ends(floors, chain, tol=TOL):
    """(walls, problem) of a cross-checked map (0.1.6 R1, jump attacks): walls = {floor index: [x1 end, x2 end]} for
    the floors whose WZ foothold chain continues into a WALL at that end point (True), in the dataset's own (x1, y1) /
    (x2, y2) order; problem None - or walls None and problem why the map gets no wall data (every end then stays
    uncertain, as before).
    floors: the dataset's [x1, y1, x2, y2]; chain: the sidecar's [layer, group, id, prev, next] per floor, in the same
    order (enrichment). cross_check matched EVERY non-wall WZ foothold to a dataset floor, so a non-zero prev / next
    that is no floor's WZ id is a wall (a vertical foothold; walls are not in the dataset). prev belongs to the WZ
    foothold's (x1, y1) end and next to its (x2, y2) end - but cross_check accepts a floor stored in either direction,
    so the dataset's order is checked first, for the whole map: every prev / next link between two floors must join
    them end to start ((x2, y2) of the earlier floor = (x1, y1) of the later one, within tol). Any mismatch, a missing
    or malformed chain, or a WZ id used twice: no wall data for the map."""
    def ints(c):
        return isinstance(c, list) and len(c) == 5 and all(isinstance(v, int) and not isinstance(v, bool) for v in c)
    if not isinstance(chain, list) or len(chain) != len(floors) or not all(ints(c) for c in chain):
        return None, "no usable WZ foothold chain in the sidecar"
    ids = {c[2]: i for i, c in enumerate(chain)}
    if len(ids) != len(chain):
        return None, "a WZ foothold id is used by two floors"

    def joins(a, b):                                          # floor a's (x2, y2) is floor b's (x1, y1)
        return max(abs(a[2] - b[0]), abs(a[3] - b[1])) <= tol + 1e-9
    bad = sum(1 for i, (_, _, _, prv, nxt) in enumerate(chain)
              for k, ok in ((ids.get(nxt), lambda k: joins(floors[i], floors[k])),
                            (ids.get(prv), lambda k: joins(floors[k], floors[i])))
              if k is not None and k != i and not ok(k))
    if bad:
        return None, f"{bad} WZ foothold links do not join their floors end to start (floor orientation unknown)"
    walls = {i: [bool(prv) and prv not in ids, bool(nxt) and nxt not in ids]
             for i, (_, _, _, prv, nxt) in enumerate(chain)}
    return {i: w for i, w in walls.items() if any(w)}, None


def summary(sidecar):
    """the compact per-map join for catalog.json: scale, mag, ladder rope indexes, flagged floors, fieldLimit bits
    (None for a schema-1 sidecar, which did not carry them: unknown, not 0), the footholds' x extent (None before
    schema 3: unknown)."""
    return dict(scale=sidecar["scale"], mag=sidecar["minimap"]["mag"],
                ladders=[i for i, r in enumerate(sidecar["ropes"]) if r["ladder"]],
                floor_flags=sidecar["floor_flags"], walls=sidecar["walls"], generator=sidecar["generator"],
                field_limit=sidecar.get("field_limit"), x_extent=sidecar.get("x_extent"))
