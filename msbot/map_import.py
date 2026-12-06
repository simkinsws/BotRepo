"""Generic MAP-DATA IMPORTER for the geometry catalog (display data only; no app logic is touched).

import_maps(src) scans an external folder (any nesting) for <map id>.json + <map id>.png, pairs them by the normalized
9-digit map id, validates them with the catalog's own validator, looks up the Cosmic map name, and classifies every map:
  NEW        valid and not in the catalog          -> copied to geometry_catalog/source/imported/<id>/ (apply only)
  IDENTICAL  same files already in the catalog     -> skipped
  CONFLICT   the catalog has DIFFERENT data for it -> skipped (never overwritten)
  INVALID    malformed / unreadable / not a map id / JSON or PNG missing / duplicate id in the source
With cosmic_root (the lab server's Cosmic folder, its WZ XML export; map coverage 2026-12-06) every valid map is ALSO
cross-checked against the game's own data (msbot.wz_map.cross_check) before anything else:
  NO_WZ              no WZ map file for the id                            -> not imported
  REJECTED_MISMATCH  the dataset and the WZ data disagree (size, a floor or a rope beyond msbot.wz_map.TOL)
                                                                          -> not imported (also for a map already in
                                                                             the catalog: reported, never removed)
and a NEW or IDENTICAL map that passes gets its GENERATED enrichment sidecar geometry_catalog/enrichment/<id>.json
(apply only; msbot.wz_map.enrichment). The source files are still copied byte-identical; nothing is converted.
Dry run by default: nothing is written. Source and WZ files are only read (copied, never moved). After an applied import
the catalog index is regenerated and every imported map must come back VALID (and with its "wz" joined when enriched),
otherwise this run's copies and sidecars are undone. No map-specific code, no manual catalog edits, no offsets; maps
without title evidence are imported geometry-only."""
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import cv2

from . import geometry_catalog as GC
from . import map_names as MN
from . import wz_map as WZ

IMPORT_DIR = "imported"            # geometry_catalog/source/imported/<id>/<id>.json|png


@dataclass
class Row:
    map_id: str
    name: str
    status: str                    # NEW | IDENTICAL | CONFLICT | INVALID | NO_WZ | REJECTED_MISMATCH
    detail: str = ""
    json: str = None
    png: str = None
    wz: str = None                 # the WZ file, relative to the Cosmic root (cross-checked maps)
    check: dict = None             # msbot.wz_map.cross_check stats (cross-checked maps)
    sidecar: dict = None           # the enrichment to write (NEW / IDENTICAL maps that passed the cross-check)


@dataclass
class Report:
    source: str
    dry_run: bool
    rows: list = field(default_factory=list)
    imported: list = field(default_factory=list)
    enriched: list = field(default_factory=list)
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


def _wz_check(row, mid, js, ps, cosmic_root):
    """cross-check one valid map against the WZ data; sets the row's status on failure. True if it passed."""
    p = WZ.wz_file(cosmic_root, mid); row.wz = WZ.rel_path(mid).as_posix()
    if not p.is_file():
        row.status = "NO_WZ"; row.detail = f"no WZ map file {row.wz}"; return False
    try:
        wz = WZ.read(p)
        geo = json.loads(Path(js).read_text(encoding="utf-8-sig"))
        im = cv2.imread(str(ps))
        chk = WZ.cross_check(geo, None if im is None else (im.shape[1], im.shape[0]), wz)
    except Exception as e:                                      # noqa: BLE001 - an unreadable WZ file is a rejection
        row.status = "REJECTED_MISMATCH"; row.detail = f"WZ data unreadable: {type(e).__name__}: {e}"; return False
    row.check = chk["stats"]
    if not chk["ok"]:
        row.status = "REJECTED_MISMATCH"; row.detail = "; ".join(chk["problems"]); return False
    row.sidecar = WZ.enrichment(mid, wz, chk, row.wz, WZ.sha256(p), _sha(js), _sha(ps))
    return True


def import_maps(src, root=GC.ROOT, apply=False, cosmic_root=None):
    src, root = Path(src), Path(root)
    rep = Report(str(src), not apply)
    if not src.is_dir():
        rep.error = f"source folder not found: {src}"; return rep
    if cosmic_root is not None and not Path(cosmic_root).is_dir():
        rep.error = f"Cosmic folder not found: {cosmic_root}"; return rep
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
        if cosmic_root is not None and not _wz_check(row, mid, js[0], ps[0], cosmic_root):
            continue
        have = index.get(mid)
        if have is not None:
            same = (have.get("json") and have.get("png") and _sha(js[0]) == _sha(root / have["json"])
                    and _sha(ps[0]) == _sha(root / have["png"]))
            row.status = "IDENTICAL" if same else "CONFLICT"
            row.detail = ("already in the catalog" if same else
                          f"the catalog already has different data for this map ({have.get('json')}) - not overwritten")
            if not same:
                row.sidecar = None                                   # never enrich other bytes than the catalog's
            continue
        row.status = "NEW"; row.detail = "; ".join(warn) if warn else "valid"
    if apply and (rep.count("NEW") or any(r.sidecar for r in rep.rows)):
        _apply(rep, root)
    return rep


def _apply(rep, root):
    made, written = [], []                                           # new folders; (sidecar path, previous bytes)
    try:
        for r in rep.rows:
            if r.status != "NEW":
                continue
            d = root / "source" / IMPORT_DIR / r.map_id
            if d.exists():
                r.status = "CONFLICT"; r.detail = f"{d} already exists - not overwritten"; r.sidecar = None; continue
            d.mkdir(parents=True); made.append(d)
            for kind in ("json", "png"):
                tmp = d / f"{r.map_id}.{kind}.part"
                shutil.copyfile(getattr(r, kind), tmp); tmp.replace(d / f"{r.map_id}.{kind}")
            rep.imported.append(r.map_id)
        for r in rep.rows:                                           # GENERATED sidecars (NEW and IDENTICAL maps)
            if r.sidecar is None or r.status not in ("NEW", "IDENTICAL"):
                continue
            p = root / GC.ENRICH_DIR / f"{r.map_id}.json"; p.parent.mkdir(exist_ok=True)
            written.append((p, p.read_bytes() if p.exists() else None))
            tmp = p.with_suffix(".json.part")
            tmp.write_text(json.dumps(r.sidecar, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(p); rep.enriched.append(r.map_id)
        idx = GC.build(root)                                             # refresh the catalog index
        bad = [m for m in rep.imported if idx["maps"].get(m, {}).get("status") != "VALID"]
        bad += [m for m in rep.enriched if "wz" not in idx["maps"].get(m, {})]
        if bad:
            raise RuntimeError(f"maps not VALID / not enriched after the catalog refresh: {bad}")
        rep.refreshed = True
    except Exception as e:                                               # undo this run's copies and sidecars only
        for d in made:
            shutil.rmtree(d, ignore_errors=True)
        for p, old in reversed(written):
            if old is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(old)
        rep.imported = []; rep.enriched = []; rep.error = f"import rolled back: {e}"
        GC.build(root)
