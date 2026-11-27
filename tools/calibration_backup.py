"""Backup and restore of your CONFIRMED map-title calibrations (Map Calibration wizard data, data_lab/map_titles).

  python tools/calibration_backup.py export [backup.zip]   write a portable backup (default: map_titles_backup_<date>.zip)
  python tools/calibration_backup.py check <backup.zip>    validate the backup and show what a restore would do
  python tools/calibration_backup.py restore <backup.zip>  validate, then restore (never overwrites a confirmed one)
Options: --store=<folder> (default data_lab/map_titles), --catalog=<folder> (default geometry_catalog).
Restore results per map: ACTIVE (used at once: identical local geometry + title still unique), PENDING (inactive -
re-calibrate it in the Map Calibration wizard), SKIP (already present / conflict / no local geometry).
Exit code 0 = ok, 1 = rejected backup."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import calibration_backup as CB  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.map_titles import MapTitleStore  # noqa: E402


def opt(argv, name, default):
    return next((a.split("=", 1)[1] for a in argv if a.startswith(f"--{name}=")), default)


def show_plan(c):
    if not c.ok:
        print("BACKUP REJECTED - nothing restored:")
        for e in c.errors:
            print("  x", e)
        return
    print(f"backup valid: {len(c.entries)} calibration(s)")
    for p in c.entries:
        print(f"  {p['plan']:<7} {p['client']:<7} {p['map_id']}  {p['name'][:46]:<46} {p['why']}")


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__); return 2
    store = MapTitleStore(opt(argv, "store", None)); cat = GC.Catalog.open(Path(opt(argv, "catalog", GC.ROOT)))
    cmd = args[0]
    if cmd == "export":
        out = args[1] if len(args) > 1 else f"map_titles_backup_{time.strftime('%Y%m%d-%H%M%S')}.zip"
        man = CB.export(store, cat, out)
        print(f"backup written: {out}  (format {man['format']} v{man['version']}, {len(man['entries'])} calibration(s))")
        for e in man["entries"]:
            print(f"  {e['client']:<7} {e['map_id']}  {e['name']}  (calibration v{e['version']})")
        return 0
    if cmd in ("check", "restore") and len(args) > 1:
        if cmd == "check":
            c, _ = CB.check(args[1], store, cat); show_plan(c); return 0 if c.ok else 1
        c, written = CB.restore(args[1], store, cat); show_plan(c)
        if c.ok:
            print(f"restored: {len(written)}" + "".join(f"\n  {s.upper():<9} {cl} {m}  {cat.label(m)}" for cl, m, s in written))
        return 0 if c.ok else 1
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
