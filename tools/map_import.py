"""Import map geometry files (<map id>.json + <map id>.png, any folder nesting) into the geometry catalog.

  python tools/map_import.py <folder>            DRY RUN: shows what would be imported (nothing is written)
  python tools/map_import.py <folder> --apply    imports the NEW valid maps, then refreshes the catalog index

Existing maps are never overwritten (IDENTICAL / CONFLICT are skipped); source files are only read.
Imported maps go to geometry_catalog/source/imported/<map id>/ and are available at once for geometry-only previews;
they are shown over the game only after a title calibration (Map Calibration wizard). Exit code 1 if anything was
invalid or conflicting, 2 on an error."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.map_import import import_maps  # noqa: E402

MARK = {"NEW": "+", "IDENTICAL": "=", "CONFLICT": "!", "INVALID": "x"}


def show(rep):
    print(f"{'DRY RUN - nothing written' if rep.dry_run else 'IMPORT'}: {rep.source}")
    print(f"{'':2}{'map id':<10} {'status':<10} {'name':<46} detail")
    for r in rep.rows:
        print(f"{MARK[r.status]:2}{r.map_id:<10} {r.status:<10} {r.name[:46]:<46} {r.detail}")
    n = {s: rep.count(s) for s in MARK}
    verb = "would import" if rep.dry_run else "imported"
    print(f"\n{len(rep.rows)} maps found: {n['NEW'] if rep.dry_run else len(rep.imported)} {verb}, "
          f"{n['IDENTICAL']} already available, {n['CONFLICT']} conflicting (not overwritten), {n['INVALID']} invalid")
    if not rep.dry_run and rep.refreshed:
        print("catalog index refreshed: " + ", ".join(rep.imported) if rep.imported else "catalog unchanged")
    if rep.error:
        print("ERROR:", rep.error)


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__); return 2
    root = Path(next((a.split("=", 1)[1] for a in argv if a.startswith("--catalog=")), GC.ROOT))
    rep = import_maps(args[0], root, apply="--apply" in argv)
    show(rep)
    if rep.error:
        return 2
    return 1 if rep.count("INVALID") or rep.count("CONFLICT") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
