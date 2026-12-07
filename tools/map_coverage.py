"""Generic map-coverage import (2026-12-06): every map of a source dataset through the catalog's validator AND the
cross-check against the lab server's own WZ data, then (with --apply) the byte-identical import plus the GENERATED
enrichment sidecars (msbot.map_import with cosmic_root; msbot.wz_map). One rule for every map; no per-map setting.

  python -m tools.map_coverage --source <dataset folder> --cosmic <Cosmic folder> [--apply] [--out report.json]

Dry run by default (nothing written). The dataset and the Cosmic folder are only read. Classes in the report:
  IMPORTED           NEW and copied (apply) - geometry + enrichment
  ALREADY            IDENTICAL to a catalog map - enrichment (re)generated on apply
  REJECTED_INVALID   the catalog validator refused it (INVALID)
  REJECTED_MISMATCH  the dataset disagrees with the WZ data
  NO_WZ              no WZ map file
  CONFLICT           the catalog has other bytes for the id (never overwritten)
Exit code 0 when the run completed (rejections are results, not errors), 1 on an error / rollback."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.map_import import import_maps  # noqa: E402

CLASS = {"NEW": "IMPORTED", "IDENTICAL": "ALREADY", "INVALID": "REJECTED_INVALID"}


def classify(row, dry_run):
    c = CLASS.get(row.status, row.status)
    return "WOULD_IMPORT" if dry_run and c == "IMPORTED" else c


def report_dict(rep):
    rows = []
    for r in rep.rows:
        sc = r.sidecar or {}
        rows.append(dict(map_id=r.map_id, name=r.name, cls=classify(r, rep.dry_run), detail=r.detail, wz=r.wz,
                         check=r.check, scale=sc.get("scale"), mag=(sc.get("minimap") or {}).get("mag"),
                         ropes=len(sc.get("ropes", ())), ladders=sum(1 for x in sc.get("ropes", ()) if x["ladder"]),
                         flagged_floors=len(sc.get("floor_flags", {})),
                         flags=sorted({k for f in sc.get("floor_flags", {}).values() for k in f})))
    return dict(source=rep.source, dry_run=rep.dry_run, error=rep.error, refreshed=rep.refreshed,
                imported=rep.imported, enriched=rep.enriched, counts=dict(Counter(x["cls"] for x in rows)), rows=rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", required=True, help="dataset folder (<id>.json + <id>.png, any nesting)")
    ap.add_argument("--cosmic", required=True, help="Cosmic folder holding wz/Map.wz/Map/Map<d>/<id>.img.xml")
    ap.add_argument("--apply", action="store_true", help="copy + write sidecars + rebuild the catalog (default: dry run)")
    ap.add_argument("--catalog", default=None, help="another catalog folder (default: the repository's)")
    ap.add_argument("--out", default=None, help="write the full report as JSON")
    a = ap.parse_args(argv)
    rep = import_maps(Path(a.source), Path(a.catalog) if a.catalog else GC.ROOT, apply=a.apply, cosmic_root=Path(a.cosmic))
    d = report_dict(rep)
    print(("DRY RUN" if rep.dry_run else "APPLIED") + f": {d['counts']}" + (f"  ERROR: {rep.error}" if rep.error else ""))
    for x in d["rows"]:
        if x["cls"] not in ("IMPORTED", "ALREADY", "WOULD_IMPORT"):
            print(f"  {x['map_id']} {x['name']}: {x['cls']} - {x['detail']}")
    if a.out:
        Path(a.out).write_text(json.dumps(d, indent=1), encoding="utf-8")
    return 1 if rep.error else 0


if __name__ == "__main__":
    sys.exit(main())
