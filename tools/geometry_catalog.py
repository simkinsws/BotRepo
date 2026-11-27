"""Geometry catalog tool (D50, display data only).

  python tools/geometry_catalog.py build              regenerate geometry_catalog/catalog.json from the files
  python tools/geometry_catalog.py check              is the index up to date? summary + problems (exit 1 if stale or
                                                      any map is INVALID)
  python tools/geometry_catalog.py search <text>      maps by name, street or id, with geometry / title status
  python tools/geometry_catalog.py preview <id> [out.png] [scale]
                                                      geometry-only preview: the map's floors and ropes drawn over its
                                                      own minimap image (works without title evidence or map profile)

To add maps: copy the map folders (<map id>.json + <map id>.png) anywhere under geometry_catalog/source/, optional
title evidence to geometry_catalog/titles/<client>/<map id>.png, then `build` (the app also rebuilds a stale index
when the geometry toggle is switched on). No code change, no manual index editing, no offsets."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402


def summary(idx):
    s = idx["summary"]; rep = idx["report"]
    print(f"maps: {s['valid']} valid, {s['invalid']} invalid; title evidence per client: {s['with_title']}")
    for mid, e in sorted(idx["maps"].items()):
        flag = e["status"] if e["status"] != "VALID" else ("titles: " + ",".join(sorted(e["titles"])) if e["titles"]
                                                             else "preview only (no title evidence)")
        nm = e.get("name") or "(name unknown)"
        print(f"  {mid} {nm}: {flag}" + "".join(f"\n      ERROR {x}" for x in e["errors"])
              + "".join(f"\n      warning {x}" for x in e["warnings"]))
    for k, v in rep.items():
        if v:
            print(f"  report {k}: {json.dumps(v)}")


def preview(mid, out=None, scale=3):
    cat = GC.Catalog.open(GC.ROOT); mid = GC.MN.norm_id(mid) or mid
    geo = cat.geometry(mid); e = cat.maps[mid]
    img = cv2.imread(str(cat.root / e["png"]))
    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    for a, b, c, d in geo["floors"]:
        cv2.line(img, (round(a * scale), round(b * scale)), (round(c * scale), round(d * scale)), (255, 255, 0), 2)
    for x, t, b, _ in geo["ropes"]:
        cv2.line(img, (round(x * scale), round(t * scale)), (round(x * scale), round(b * scale)), (90, 90, 255), 2)
    out = out or f"geometry_preview_{mid}.png"
    cv2.imwrite(str(out), img); print(f"preview of {mid} {cat.label(mid)} -> {out}")


def main(argv):
    root = next((a.split("=", 1)[1] for a in argv if a.startswith("--catalog=")), None)
    if root:                                            # another catalog folder (e.g. a copy)
        GC.ROOT = Path(root)
    argv = [a for a in argv if not a.startswith("--catalog=")]
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "build":
        summary(GC.build(GC.ROOT)); return 0
    if cmd == "check":
        stale = GC.is_stale(GC.ROOT)
        print("index:", "OUT OF DATE - run build" if stale else "up to date")
        idx = GC.build(GC.ROOT, write=False) if stale else json.loads((GC.ROOT / "catalog.json").read_text(encoding="utf-8"))
        summary(idx)
        return 1 if stale or idx["summary"]["invalid"] else 0
    if cmd == "search" and len(argv) > 2:
        for r in GC.Catalog.open(GC.ROOT).search(" ".join(argv[2:])):
            print(f"{r['id']}  {r['name'] or '(name unknown)'}  |  {r['street'] or '-'}  geometry {r['geometry']}"
                  f"  titles {','.join(r['titles']) or '-'}")
        return 0
    if cmd == "preview" and len(argv) > 2:
        preview(argv[2], argv[3] if len(argv) > 3 else None, int(argv[4]) if len(argv) > 4 else 3); return 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
