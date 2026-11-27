"""Generic MAP-DATA IMPORTER for the geometry catalog (display data only; no app logic is touched).

import_maps(src) scans an external folder (any nesting) for <map id>.json + <map id>.png, pairs them by the normalized
9-digit map id, validates them with the catalog's own validator, looks up the Cosmic map name, and classifies every map:
  NEW        valid and not in the catalog          -> copied to geometry_catalog/source/imported/<id>/ (apply only)
  IDENTICAL  same files already in the catalog     -> skipped
  CONFLICT   the catalog has DIFFERENT data for it -> skipped (never overwritten)
  INVALID    malformed / unreadable / not a map id / JSON or PNG missing / duplicate id in the source
Dry run by default: nothing is written. Source files are only read (copied, never moved). After an applied import the
catalog index is regenerated and every imported map must come back VALID, otherwise the copies of this run are removed.
No map-specific code, no manual catalog edits, no offsets; maps without title evidence are imported geometry-only."""
import hashlib
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import geometry_catalog as GC
from . import map_names as MN

IMPORT_DIR = "imported"            # geometry_catalog/source/imported/<id>/<id>.json|png


@dataclass
class Row:
    map_id: str
    name: str
    status: str                    # NEW | IDENTICAL | CONFLICT | INVALID
    detail: str = ""
    json: str = None
    png: str = None


@dataclass
class Report:
    source: str
    dry_run: bool
    rows: list = field(default_factory=list)
    imported: list = field(default_factory=list)
    refreshed: bool = False
    error: str = None

    def count(self, status):
        return sum(r.status == status for r in self.rows)


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def scan(src):
    """{map id or raw stem: {"json": [paths], "png": [paths]}} for every .json / .png below src."""
    found = {}
    for p in sorted(Path(src).rglob("*")):
        ext = p.suffix.lower()
        if p.is_file() and ext in (".json", ".png"):
            key = MN.norm_id(p.stem) or p.stem
            found.setdefault(key, {"json": [], "png": []})[ext[1:]].append(p)
    return found


def import_maps(src, root=GC.ROOT, apply=False):
    src, root = Path(src), Path(root)
    rep = Report(str(src), not apply)
    if not src.is_dir():
        rep.error = f"source folder not found: {src}"; return rep
    try:
        src.resolve().relative_to((root / "source").resolve())
        rep.error = "the source folder is inside the catalog itself"; return rep
    except ValueError:
        pass
    index = GC.build(root, write=False)["maps"]                      # current catalog state (files, not a stale index)
    names = MN.load(root / "map_names.json")
    for key, files in sorted(scan(src).items()):
        mid = MN.norm_id(key)
        js, ps = files["json"], files["png"]
        name = MN.label(mid, names) if mid else key
        row = Row(mid or key, name, "INVALID", json=str(js[0]) if js else None, png=str(ps[0]) if ps else None)
        rep.rows.append(row)
        if mid is None:
            row.detail = "file name is not a numeric map id"; continue
        if len(js) > 1 or len(ps) > 1:
            row.detail = "duplicate map id in the source: " + ", ".join(str(p.relative_to(src)) for p in js + ps); continue
        if not js or not ps:
            row.detail = f"{'JSON' if not js else 'PNG'} file missing"; continue
        err, warn, _ = GC.validate_geometry(js[0], ps[0])
        if err:
            row.detail = "; ".join(err); continue
        have = index.get(mid)
        if have is not None:
            same = (have.get("json") and have.get("png") and _sha(js[0]) == _sha(root / have["json"])
                    and _sha(ps[0]) == _sha(root / have["png"]))
            row.status = "IDENTICAL" if same else "CONFLICT"
            row.detail = ("already in the catalog" if same else
                          f"the catalog already has different data for this map ({have.get('json')}) - not overwritten")
            continue
        row.status = "NEW"; row.detail = "; ".join(warn) if warn else "valid"
    if apply and rep.count("NEW"):
        _apply(rep, root)
    return rep


def _apply(rep, root):
    made = []
    try:
        for r in rep.rows:
            if r.status != "NEW":
                continue
            d = root / "source" / IMPORT_DIR / r.map_id
            if d.exists():
                r.status = "CONFLICT"; r.detail = f"{d} already exists - not overwritten"; continue
            d.mkdir(parents=True); made.append(d)
            for kind in ("json", "png"):
                tmp = d / f"{r.map_id}.{kind}.part"
                shutil.copyfile(getattr(r, kind), tmp); tmp.replace(d / f"{r.map_id}.{kind}")
            rep.imported.append(r.map_id)
        idx = GC.build(root)                                             # refresh the catalog index
        bad = [m for m in rep.imported if idx["maps"].get(m, {}).get("status") != "VALID"]
        if bad:
            raise RuntimeError(f"imported maps not VALID after the catalog refresh: {bad}")
        rep.refreshed = True
    except Exception as e:                                               # undo this run's copies only
        for d in made:
            shutil.rmtree(d, ignore_errors=True)
        rep.imported = []; rep.error = f"import rolled back: {e}"
        GC.build(root)
