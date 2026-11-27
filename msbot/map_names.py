"""Cosmic v83 MAP-NAME catalog (descriptive metadata only - NEVER map identity; identity stays title evidence).

Source: Cosmic `wz/String.wz/Map.img.xml` (stored unchanged in geometry_catalog/names_source/, with its URL, pinned
revision and SHA-256 in SOURCE.json). `import_xml()` generates geometry_catalog/map_names.json:
  {schema, source: {...}, report: {...}, maps: {"000010000": {"name", "street", "category"}}}
- ids normalized to 9 digits (leading zeros kept); category = the region imgdir (maple, victoria, ...).
- only DIRECT map entries of a category count; nested entries (one in the source) are reported and ignored.
- independent of geometry availability; the same name may belong to several ids (always shown with the id).
Cosmic names may not exist or differ in Classic: a missing name is shown as unknown, nothing is assumed."""
import functools
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "geometry_catalog"
NAMES = ROOT / "map_names.json"
SOURCE_DIR = ROOT / "names_source"
SCHEMA = 1


def norm_id(x):
    """9-digit map id with leading zeros, or None if x is not a non-negative integer id."""
    s = str(x).strip()
    return s.zfill(9) if s.isdigit() and len(s.lstrip("0") or "0") <= 9 else None


def parse_xml(path):
    """(maps, report) from a Map.img.xml. maps: {9-digit id: {name, street, category}}."""
    root = ET.parse(path).getroot()
    maps, report = {}, {"duplicate_ids": [], "nested_entries_ignored": [], "non_numeric_ids": [],
                        "missing_map_name": [], "missing_street_name": []}
    for cat in root:
        if cat.tag != "imgdir":
            continue
        category = cat.get("name")
        for m in cat:
            if m.tag != "imgdir":
                continue
            mid = norm_id(m.get("name"))
            if mid is None:
                report["non_numeric_ids"].append([category, m.get("name")]); continue
            vals = {s.get("name"): s.get("value") for s in m if s.tag == "string"}
            for sub in m:
                if sub.tag == "imgdir":
                    report["nested_entries_ignored"].append([category, mid, sub.get("name")])
            entry = dict(name=(vals.get("mapName") or "").strip() or None,
                         street=(vals.get("streetName") or "").strip() or None, category=category)
            if entry["name"] is None:
                report["missing_map_name"].append(mid)
            if entry["street"] is None:
                report["missing_street_name"].append(mid)
            if mid in maps:
                report["duplicate_ids"].append([mid, maps[mid]["category"], category]); continue   # first one kept
            maps[mid] = entry
    return maps, report


def import_xml(xml_path=SOURCE_DIR / "Map.img.xml", source=None, out=NAMES):
    """Generate map_names.json from the XML. source: dict (url, revision, ...) - default SOURCE.json next to the XML."""
    xml_path = Path(xml_path)
    if source is None:
        sp = xml_path.parent / "SOURCE.json"
        source = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
    maps, report = parse_xml(xml_path)
    src = dict(source, file=xml_path.name, sha256=hashlib.sha256(xml_path.read_bytes()).hexdigest())
    if source.get("sha256") and source["sha256"].lower() != src["sha256"]:
        raise ValueError(f"{xml_path} does not match the recorded SHA-256 of the source")
    data = dict(schema=SCHEMA, note="Cosmic v83 map names - descriptive metadata only, not map identity",
                source=src, report=report, summary=dict(unique_ids=len(maps), categories=sorted({e["category"] for e in maps.values()})),
                maps=dict(sorted(maps.items())))
    Path(out).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def load(path=NAMES):
    """{9-digit id: {name, street, category}} - empty if the file does not exist (names are optional). Cached per file
    version (size + modification time), so a replaced or deleted file is never served from the cache."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return {}
    return _load(str(p), st.st_size, st.st_mtime_ns)


@functools.lru_cache(maxsize=4)
def _load(path, size, mtime_ns):
    return json.loads(Path(path).read_text(encoding="utf-8")).get("maps", {})


def label(mid, names=None):
    """Human-readable label for a map id; unknown names stay explicitly unknown."""
    names = load() if names is None else names
    e = names.get(norm_id(mid) or str(mid))
    if not e or not e.get("name"):
        return f"Unknown map {mid}"
    return f"{e['name']} ({e['street']})" if e.get("street") else e["name"]


def search(query, names=None, limit=50):
    """[(id, entry)] whose id, map name or street name contains the query (case-insensitive); exact id first."""
    names = load() if names is None else names
    q = str(query).strip().lower()
    if not q:
        return []
    exact = norm_id(q)
    hits = [(m, e) for m, e in names.items()
            if q in m or (exact and m == exact) or q in (e.get("name") or "").lower() or q in (e.get("street") or "").lower()]
    hits.sort(key=lambda h: (h[0] != exact, (h[1].get("name") or "").lower(), h[0]))
    return hits[:limit]
