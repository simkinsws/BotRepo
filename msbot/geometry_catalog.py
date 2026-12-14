"""Generic, data-driven map GEOMETRY CATALOG (D50; Cosmic lab display only - nothing here is read by perception, the
planner, the farm loop, the walking edges, the map guard or any safety check).

Folder (no code change, no manual index editing, no map profile, no offsets needed to add a map):
  geometry_catalog/source/<any folders>/<map id>.json + <map id>.png   map data, as received (folder names are ignored;
                                                                        the FILE name is the map id)
  geometry_catalog/titles/<client>/<map id>.png                         optional minimap title evidence per client
  geometry_catalog/map_names.json                                       optional Cosmic map names (msbot.map_names;
                                                                        descriptive metadata only, NOT identity)
  geometry_catalog/enrichment/<map id>.json                             optional GENERATED WZ semantics of a map
                                                                        (msbot.wz_map: scale, ladder flags, foothold
                                                                        flags and chains; msbot.map_import writes it)
  geometry_catalog/catalog.json                                         GENERATED index (build / refresh)
An enrichment sidecar is joined (index key "wz") only when it was generated from the map's CURRENT source bytes (its
recorded SHA-256 of the JSON and PNG); otherwise it is reported as stale and ignored. Maps without one have no "wz".
Map ids are normalized to 9 digits (10000.json and 000010000.json are the same map). Names are joined by id when
known; a map without a known name is still imported and previewable (name_status "unknown").

Every map is validated; INVALID maps are listed with their errors and can never be loaded. A VALID map without title
evidence for a client is available for geometry-only previews but is never identified (so never drawn over the game).
The index stores a content fingerprint of all source + title files: `is_stale()` compares it (file sizes + hashes;
called on demand, never per frame) and `refresh()` regenerates it. Geometry is loaded lazily (msbot.geometry LRU, 32
maps); title images once per client."""
import hashlib
import json
import logging
import math
import time
from pathlib import Path

import cv2

from . import map_names as MN
from . import wz_map as WZ

log = logging.getLogger("msbot.geometry_catalog")
ROOT = Path(__file__).resolve().parent.parent / "geometry_catalog"
SCHEMA = 5                       # 3: optional per-map "wz" (enrichment sidecars, 2026-12-06); 4: + wz.field_limit;
#                                  5: + wz.x_extent
WZ_CLIENTS = ("cosmic",)         # 0.1.7: the clients whose WZ data the enrichment sidecars ARE (msbot.wz_map reads
                                 # the Cosmic client's data). Another client (Classic): the WZ getters below give None
                                 # (unknown) when it is named - its ladders, foothold flags, scale and extent are not
                                 # verified to be the same
ENRICH_DIR = "enrichment"        # geometry_catalog/enrichment/<map id>.json (GENERATED, msbot.wz_map)


def _files(root):
    root = Path(root)
    src = sorted(p for p in (root / "source").rglob("*") if p.is_file() and p.suffix.lower() in (".json", ".png"))
    tit = sorted(p for p in (root / "titles").glob("*/*.png") if p.is_file())
    names = [p for p in (root / "map_names.json",) if p.is_file()]
    enr = sorted(p for p in (root / ENRICH_DIR).glob("*.json") if p.is_file())
    return src, tit, names, enr


def fingerprint(root=ROOT):
    """Content fingerprint of every source and title file (paths + bytes). Directory walk: call on demand only."""
    h = hashlib.sha1()
    root = Path(root)
    for group in _files(root):
        for p in group:
            h.update(p.relative_to(root).as_posix().encode()); h.update(hashlib.sha1(p.read_bytes()).digest())
    return h.hexdigest()


def validate_geometry(json_path, png_path):
    """(errors, warnings, info) for one map. Errors make the map INVALID."""
    err, warn, info = [], [], {}
    try:
        j = json.loads(Path(json_path).read_text(encoding="utf-8-sig"))
    except Exception as e:
        return [f"json unreadable: {e}"], warn, info
    if not isinstance(j, dict):
        return ["json is not an object"], warn, info
    for k in ("w", "h", "floors", "ropes"):
        if k not in j:
            err.append(f"missing key {k!r}")
    if err:
        return err, warn, info
    w, h = j["w"], j["h"]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (w, h)):
        return [f"bad size w={w!r} h={h!r}"], warn, info
    png = cv2.imread(str(png_path)) if png_path is not None and Path(png_path).exists() else None
    if png is None:
        err.append("minimap image (PNG) missing or unreadable")
    else:
        ph, pw = png.shape[:2]
        if abs(pw - w) > 1 or abs(ph - h) > 1:
            err.append(f"image {pw}x{ph} does not match w x h {w}x{h} (> 1 px)")
        elif (pw, ph) != (w, h):
            warn.append(f"image {pw}x{ph} vs {w}x{h} (1 px rounding)")

    def nums(s):
        return isinstance(s, list) and len(s) == 4 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in s)
    floors, ropes = j["floors"], j["ropes"]
    if not isinstance(floors, list) or not isinstance(ropes, list):
        return err + ["floors / ropes must be lists"], warn, info
    bad = sum(1 for s in floors if not nums(s))
    zero = sum(1 for s in floors if nums(s) and s[0] == s[2] and s[1] == s[3])
    outside = sum(1 for s in floors if nums(s) and (min(s) < -2 or max(s[0], s[2]) > w + 2 or max(s[1], s[3]) > h + 2))
    if bad:
        err.append(f"{bad} malformed floor segments")
    if not floors:
        err.append("no floor segments")
    if outside:
        err.append(f"{outside} floor segments outside the minimap")
    if zero:
        warn.append(f"{zero} zero-length floor segments (ignored when drawn)")
    rbad = sum(1 for r in ropes if not nums(r))
    rorder = sum(1 for r in ropes if nums(r) and r[2] <= r[1])
    if rbad:
        err.append(f"{rbad} malformed ropes")
    if rorder:
        err.append(f"{rorder} ropes with top >= bottom")
    if ropes and {r[3] for r in ropes if nums(r)} == {0}:
        warn.append("rope kind is 0 for every rope (rope / ladder not distinguishable)")
    info.update(w=w, h=h, floors=len(floors), ropes=len(ropes))
    return err, warn, info


def build(root=ROOT, write=True):
    """Scan, validate and (re)generate catalog.json. Returns the index dict. Source files are only read."""
    root = Path(root); t0 = time.perf_counter()
    src, tit, _, enr = _files(root)
    jsons, pngs = {}, {}
    for p in src:
        (jsons if p.suffix.lower() == ".json" else pngs).setdefault(MN.norm_id(p.stem) or p.stem, []).append(p)
    rel = lambda p: p.relative_to(root).as_posix()                       # noqa: E731
    maps, report = {}, {"duplicate_ids": [], "missing_png": [], "missing_json": [], "folder_name_differs": [],
                        "titles_without_valid_geometry": [], "unreadable_titles": []}
    for mid in sorted(set(jsons) | set(pngs)):
        js, ps = jsons.get(mid, []), pngs.get(mid, [])
        if not js:
            report["missing_json"].append([rel(p) for p in ps]); continue      # a PNG alone is not a map
        e = dict(status="INVALID", json=rel(js[0]), png=rel(ps[0]) if ps else None, errors=[], warnings=[], titles={})
        if len(js) > 1 or len(ps) > 1:
            report["duplicate_ids"].append([mid] + [rel(p) for p in js + ps])
            e["errors"].append("duplicate map id: " + ", ".join(rel(p) for p in js + ps))
        if MN.norm_id(mid) is None:
            e["errors"].append("map id (file name) is not a numeric map id")
        if not ps:
            report["missing_png"].append(rel(js[0]))
        if MN.norm_id(js[0].parent.name) != mid:
            report["folder_name_differs"].append([js[0].parent.name, mid])
        err, warn, info = validate_geometry(js[0], ps[0] if ps else None)
        e["errors"] += err; e["warnings"] += warn; e.update(info)
        if not e["errors"]:
            e["status"] = "VALID"
        maps[mid] = e
    for p in tit:
        client, mid = p.parent.name, MN.norm_id(p.stem) or p.stem
        if maps.get(mid, {}).get("status") != "VALID":
            report["titles_without_valid_geometry"].append(rel(p)); continue
        if cv2.imread(str(p)) is None:
            report["unreadable_titles"].append(rel(p)); continue
        maps[mid]["titles"][client] = rel(p)
    clients = sorted({p.parent.name for p in tit})
    names = MN.load(root / "map_names.json")
    for mid, e in maps.items():
        n = names.get(mid) or {}
        e.update(name=n.get("name"), street=n.get("street"), category=n.get("category"),
                 name_status="known" if n.get("name") else "unknown")
        e["title_pending"] = [c for c in clients if c not in e["titles"]] if e["status"] == "VALID" else []
    _join_enrichment(root, enr, maps, report, rel)
    index = dict(schema=SCHEMA, fingerprint=fingerprint(root), clients=clients, maps=maps, report=report,
                 summary=dict(valid=sum(e["status"] == "VALID" for e in maps.values()),
                              invalid=sum(e["status"] != "VALID" for e in maps.values()),
                              with_title={c: sum(c in e["titles"] for e in maps.values()) for c in clients},
                              with_wz=sum("wz" in e for e in maps.values())))
    if write:
        (root / "catalog.json").write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    log.info("geometry catalog built in %.0f ms: %s", (time.perf_counter() - t0) * 1000, index["summary"])
    return index


def _summary_problems(w, e):
    """why a sidecar's catalog summary (msbot.wz_map.summary) cannot be served for map entry e ([] = usable): the
    types and ranges the Catalog API relies on, so a sidecar that parses but is wrong degrades to "no WZ data"."""
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def idx(v, n):
        return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < n
    out = []
    if not (num(w["scale"]) and w["scale"] > 0):
        out.append(f"scale {w['scale']!r}")
    if not idx(w["mag"], 64):
        out.append(f"mag {w['mag']!r}")
    elif num(w["scale"]) and w["scale"] != 2.0 ** w["mag"]:
        out.append(f"scale {w['scale']!r} != 2 ** mag {w['mag']!r}")
    if not (isinstance(w["ladders"], list) and all(idx(i, e.get("ropes", 0)) for i in w["ladders"])):
        out.append("ladders")
    ff = w["floor_flags"]
    if not (isinstance(ff, dict) and all(isinstance(k, str) and k.isdigit() and int(k) < e.get("floors", 0)
                                         and isinstance(v, dict) for k, v in ff.items())):
        out.append("floor_flags")
    if not (w["field_limit"] is None or idx(w["field_limit"], 2 ** 63)):
        out.append(f"field_limit {w['field_limit']!r}")
    xe = w["x_extent"]
    if not (xe is None or (isinstance(xe, list) and len(xe) == 2 and all(num(v) and math.isfinite(v) for v in xe)
                           and xe[0] <= xe[1])):
        out.append(f"x_extent {xe!r}")
    return out


def _join_enrichment(root, enr, maps, report, rel):
    """index key "wz" (msbot.wz_map.summary) for every VALID map whose sidecar was generated from its CURRENT source
    bytes. A sidecar without a valid map, unreadable, or generated from other bytes is reported and ignored."""
    for k in ("enrichment_without_valid_map", "enrichment_unreadable", "enrichment_stale"):
        report[k] = []
    for p in enr:
        mid = MN.norm_id(p.stem) or p.stem; e = maps.get(mid)
        if e is None or e["status"] != "VALID":
            report["enrichment_without_valid_map"].append(rel(p)); continue
        try:
            sc = json.loads(p.read_text(encoding="utf-8"))
            ds, summ = sc["provenance"]["dataset"], WZ.summary(sc)
            bad = _summary_problems(summ, e)
            if bad:
                raise ValueError("wrong types or values: " + ", ".join(bad))
        except Exception as err:                                     # noqa: BLE001 - reported, never loaded
            report["enrichment_unreadable"].append([rel(p), f"{type(err).__name__}: {err}"])
            e["warnings"].append(f"WZ enrichment ignored: unreadable ({type(err).__name__})"); continue
        if (sc.get("map_id") != mid or ds.get("json_sha256") != WZ.sha256(root / e["json"])
                or ds.get("png_sha256") != WZ.sha256(root / e["png"])):
            report["enrichment_stale"].append(rel(p))
            e["warnings"].append("WZ enrichment ignored: generated from other source bytes (stale)"); continue
        e["wz"] = summ; e["enrichment"] = rel(p)


class Catalog:
    """Read-only view of the generated index. Loads catalog.json only; geometry and titles on demand."""

    def __init__(self, root=ROOT, user_titles=None):
        """user_titles: optional msbot.map_titles.MapTitleStore - CONFIRMED user calibrations join the built-in
        title evidence (a user calibration of the same map + client replaces the built-in one)."""
        self.root = Path(root); self.user_titles = user_titles
        p = self.root / "catalog.json"
        self.index = json.loads(p.read_text(encoding="utf-8")) if p.exists() else dict(schema=SCHEMA, maps={})
        self.maps = self.index.get("maps", {})
        self._valid = frozenset(m for m, e in self.maps.items() if e.get("status") == "VALID")
        self._titles = {}

    @classmethod
    def open(cls, root=ROOT, refresh=True, user_titles=None):
        """The catalog; with refresh=True the index is regenerated first if it is missing or out of date (on demand,
        e.g. when the geometry toggle is switched on - never per frame)."""
        root = Path(root)
        if refresh and is_stale(root):
            log.info("geometry catalog index missing or out of date: regenerating")
            build(root)
        return cls(root, user_titles)

    def has(self, mid):
        return mid in self._valid                                   # set lookup, no file access

    def valid(self):
        return sorted(self._valid)

    def geometry(self, mid):
        if mid not in self._valid:
            raise KeyError(f"{mid}: not a valid catalog map")
        from . import geometry as G
        e = self.maps[mid]
        return G.load_files(str(self.root / e["json"]), str(self.root / e["png"]), mid)

    # --- WZ semantics (enrichment sidecars, msbot.wz_map). None = unknown for this map: a consumer keeps its default.
    # `client` (0.1.7): the game client the consumer plays; None = not named (every consumer before 0.1.7: the data as
    # stored, Cosmic's). A client outside WZ_CLIENTS gets None (unknown) from every getter: never Cosmic's WZ values
    def _wz(self, mid, client=None):
        if client is not None and client not in WZ_CLIENTS:
            return None
        return (self.maps.get(mid) or {}).get("wz")

    def scale(self, mid, client=None):
        """screen (= world) px per minimap px of the map (2 ** WZ mag), or None if unknown."""
        w = self._wz(mid, client)
        return None if w is None else float(w["scale"])

    def ladders(self, mid, client=None):
        """[True = ladder, False = rope] per rope index of the map's geometry (WZ flag l), or None if unknown."""
        w = self._wz(mid, client)
        if w is None:
            return None
        lad = set(w["ladders"])
        return [i in lad for i in range(self.maps[mid].get("ropes", 0))]

    def floor_flags(self, mid, client=None):
        """{floor index: {WZ foothold flag: value}} of the flagged floors (e.g. forbidFallDown), or None if unknown."""
        w = self._wz(mid, client)
        return None if w is None else {int(i): dict(f) for i, f in w["floor_flags"].items()}

    def field_limit(self, mid, client=None):
        """the map's WZ fieldLimit bits (info; e.g. 0x20000 CANNOTJUMPDOWN), or None if unknown."""
        w = self._wz(mid, client)
        return None if w is None or w.get("field_limit") is None else int(w["field_limit"])

    def x_extent(self, mid, client=None):
        """(min, max) x (minimap px) over ALL of the map's WZ footholds, walls included (msbot.wz_map.x_extent), or None
        if unknown (no joined sidecar, a sidecar before schema 3, or an unusable value)."""
        w = self._wz(mid, client)
        try:
            lo, hi = (float(v) for v in w["x_extent"])
        except (TypeError, ValueError, KeyError, AttributeError):
            return None
        return (lo, hi) if lo <= hi else None

    def enrichment(self, mid, client=None):
        """the map's full enrichment sidecar (msbot.wz_map.enrichment) or None; read on demand."""
        e = self.maps.get(mid) or {}
        if "enrichment" not in e or (client is not None and client not in WZ_CLIENTS):
            return None
        return json.loads((self.root / e["enrichment"]).read_text(encoding="utf-8"))

    def label(self, mid):
        """Human-readable label ("Henesys Hunting Ground I (Victoria Road)") or "Unknown map <id>" - not identity."""
        e = self.maps.get(mid) or {}
        if e.get("name"):
            return f"{e['name']} ({e['street']})" if e.get("street") else e["name"]
        return MN.label(mid, self.names())

    def names(self):
        """All known map names (independent of geometry; loaded on demand)."""
        return MN.load(self.root / "map_names.json")

    def search(self, query, limit=50):
        """Rows for a map picker: every map known by NAME or by GEOMETRY that matches the query (name, street, id).
        geometry: VALID | INVALID | NONE; name_status: known | unknown; titles: clients with title evidence."""
        names = self.names(); q = str(query).strip().lower()
        if not q:
            return []
        hits = {m for m, _ in MN.search(q, names, limit=10 ** 6)}
        hits |= {m for m in self.maps if q in m or (MN.norm_id(q) and m == MN.norm_id(q))}
        rows = []
        for m in hits:
            e, n = self.maps.get(m) or {}, names.get(m) or {}
            rows.append(dict(id=m, name=n.get("name"), street=n.get("street"), category=n.get("category"),
                             name_status="known" if n.get("name") else "unknown",
                             geometry=e.get("status", "NONE"), titles=sorted(e.get("titles", {}))))
        exact = MN.norm_id(q)
        rows.sort(key=lambda r: (r["id"] != exact, r["geometry"] != "VALID", (r["name"] or "~").lower(), r["id"]))
        return rows[:limit]

    def title_ids(self, client):
        return [m for m in sorted(self._valid) if client in self.maps[m]["titles"]]

    def builtin_title(self, client, mid):
        e = self.maps.get(mid) or {}
        return cv2.imread(str(self.root / e["titles"][client])) if client in e.get("titles", {}) else None

    def title_band(self, client, mid):
        """Reference title band (lossless) of a built-in title: title_bands/<client>/<id>.png, or None."""
        p = self.root / "title_bands" / client / f"{mid}.png"
        return cv2.imread(str(p)) if p.is_file() else None

    def titles(self, client):
        """[(map id, title image)] for a client, loaded once (the identity candidates): built-in evidence plus the
        CONFIRMED user calibrations of VALID maps (one title per map; the user one wins)."""
        if client not in self._titles:
            got = {m: self.builtin_title(client, m) for m in self.title_ids(client)}
            if self.user_titles is not None:
                names = None
                for m, (t, _) in self.user_titles.active(client).items():
                    if not self.has(m):                  # a known map without geometry: title only (R-B8 / identity)
                        names = self.names() if names is None else names
                        if m not in names:
                            continue
                    got[m] = t
            self._titles[client] = sorted(got.items())
        return self._titles[client]

    def reload_titles(self):
        """Call after a calibration changed (outside the per-frame path)."""
        self._titles = {}


def pack_links(root=ROOT):
    """{pack id: {client: map id}} - the reviewed links of the legacy map packs to their client-scoped identity
    (pack_links.json, tools/link_packs.py). Only linked clients appear; {} if the file is missing or unreadable.
    A link says nothing about geometry, configuration or operational support. F-13 (D2): the application's Smart
    Patrol reads the Cosmic link of the open pack as its map identity when the window was not opened for a catalog
    map (FarmPanel.smart_patrol_map); the catalog's own has() still decides whether there is geometry."""
    try:
        d = json.loads((Path(root) / "pack_links.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {p: {c: v["map_id"] for c, v in l.items() if v} for p, l in d.get("links", {}).items()}


_LINKED = {}
LAB_TITLES_CLIENT = "cosmic"      # <project>/lab_titles/<pack>.png: cut from the Cosmic lab client


def linked_titles(root, client):
    """{map id: title image} - the legacy Cosmic lab titles (<project>/lab_titles/<pack id>.png) of the packs LINKED
    to a `client` id (pack_links.json). Read directly as title files - no map pack, map.json or monster library is
    loaded. Loaded once per (root, client); call reload_linked_titles() if the files change. Documented legacy
    dependency (D56): kept until those maps have catalog titles (Perion Street Corner has no geometry).
    0.1.7 C3: the lab titles are COSMIC pictures - another client (Classic) gets none ({}), whatever it is linked to:
    its titles are the catalog's own (titles/classic)."""
    import cv2
    if client != LAB_TITLES_CLIENT:
        return {}
    key = (str(Path(root).resolve()), client)
    if key not in _LINKED:
        d = Path(root).resolve().parent / "lab_titles"
        got = {}
        for p, l in pack_links(root).items():
            f = d / f"{p}.png"
            if l.get(client) and f.is_file():
                t = cv2.imread(str(f))
                if t is not None:
                    got[l[client]] = t
        _LINKED[key] = got
    return _LINKED[key]


def reload_linked_titles():
    _LINKED.clear()


def recognition_titles(catalog, client):
    """[(map id, title image)] that identify a map of `client`: the catalog titles (built-in + confirmed user
    calibrations) plus the legacy lab titles of ids LINKED to a pack that have no catalog title (linked_titles).
    Geometry is not required for a linked title. One title per id (the catalog one wins)."""
    got = dict(catalog.titles(client))
    for mid, t in linked_titles(catalog.root, client).items():
        got.setdefault(mid, t)
    return sorted(got.items())


def is_stale(root=ROOT):
    """True if catalog.json is missing, unreadable, of another schema or does not match the current files."""
    p = Path(root) / "catalog.json"
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return idx.get("schema") != SCHEMA or idx.get("fingerprint") != fingerprint(root)
