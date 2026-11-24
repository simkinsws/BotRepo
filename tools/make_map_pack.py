"""Turn a tested profile into a built-in map pack (maps/<id>/). Used by the developer once per map.

  python tools/make_map_pack.py --profile forest_of_wisdom --id forest_of_wisdom --name "The Forest of Wisdom"
      --region "Victoria Road" --screenshot live_runs/setup_forest_of_wisdom/000.png
      --title 50 42 180 56 --preview 0 0 183 197 --group slime_open=slime

The title rectangle is the map-name line of the minimap window in the screenshot (recognises the map later).
Character templates, keys and other personal settings are NOT exported.
"""
import argparse
import glob
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot.config import ConfigStore, Profile, monster_key              # noqa: E402
from msbot.farm.config import load_farm                                 # noqa: E402
from msbot.maplib import MAP_FARM_KEYS, MAPS_DIR, load_pack             # noqa: E402
from msbot.perception.monsters import detect_monsters                   # noqa: E402


def photos(pack, out, files, step=7):
    """A photo of each monster for the map list: its best-matching detection that has no other monster nearby."""
    (out / "photos").mkdir(exist_ok=True)
    for m in pack.monsters:
        if (out / "photos" / f"{m.name}.png").exists() and m.group and m.group != m.name:
            continue                                            # extra pose of a monster that already has a photo
        prof = Profile(name="x", monsters=(replace(m, enabled=True, group=None),), templates=pack.templates)
        best = (0.0, None)
        for f in files[::step]:
            im = cv2.imread(f)
            found = detect_monsters(im, prof)[0]
            for ob in found:
                if any(abs(ob.x - q.x) < 60 for q in found if q is not ob):
                    continue
                h = (m.bar_offset - 6) if m.bar_offset else 60
                x1, x2, y1, y2 = int(ob.x - 34), int(ob.x + 34), int(ob.feet_y - h), int(ob.feet_y + 4)
                if x1 >= 0 and y1 >= 0 and x2 <= im.shape[1] and y2 <= im.shape[0] and ob.confidence > best[0]:
                    best = (ob.confidence, im[y1:y2, x1:x2].copy())
        if best[1] is not None:
            cv2.imwrite(str(out / "photos" / f"{m.name}.png"), best[1])
        print(f"  photo {m.name}: " + (f"score {best[0]:.3f}" if best[1] is not None else "none found"))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--profile", required=True); a.add_argument("--data", default="data")
    a.add_argument("--id", required=True); a.add_argument("--name", required=True); a.add_argument("--region", default="")
    a.add_argument("--version", type=int, default=1); a.add_argument("--notes", default="")
    a.add_argument("--screenshot", required=True)
    a.add_argument("--title", type=int, nargs=4, required=True); a.add_argument("--preview", type=int, nargs=4, required=True)
    a.add_argument("--group", action="append", default=[], help="monster=group (poses of one monster)")
    a.add_argument("--only", nargs="*", help="export only these monsters")
    a.add_argument("--rename", action="append", default=[], help="old=new monster name in the pack")
    a.add_argument("--x-offset", action="append", default=[], help="monster=px sideways correction (see botview pack-check)")
    a.add_argument("--extra-pose", nargs=5, action="append", default=[],
                   metavar=("NAME", "TEMPLATE_PNG", "THRESHOLD", "FEET", "GROUP"),
                   help="add a pose that is not in the profile (left template; the right one is mirrored)")
    a.add_argument("--photos-from", help="glob of recorded frames to cut a photo of each monster from (for the list)")
    o = a.parse_args()

    store = ConfigStore(o.data)
    prof, err = store.load_profile(o.profile)
    if err or not prof.monsters:
        sys.exit(f"profile {o.profile!r}: {err or 'no monsters'}")
    groups = dict(g.split("=", 1) for g in o.group)
    ren = dict(r.split("=", 1) for r in o.rename)
    xoff = {k: int(v) for k, v in (x.split("=", 1) for x in o.x_offset)}
    shot = cv2.imread(o.screenshot)
    out = MAPS_DIR / o.id; (out / "templates").mkdir(parents=True, exist_ok=True)
    mons = []
    for m in prof.monsters:
        if o.only and m.name not in o.only:
            continue
        d = {k: v for k, v in asdict(m).items() if v is not None}
        d["enabled"] = True; d["name"] = ren.get(m.name, m.name)
        if m.name in groups:
            d["group"] = ren.get(groups[m.name], groups[m.name])
        if d["name"] in xoff:
            d["x_offset"] = xoff[d["name"]]
        mons.append(d)
        for f in ("left", "right"):
            cv2.imwrite(str(out / "templates" / f"{monster_key(d['name'], f)}.png"), prof.template(monster_key(m.name, f)))
    for name, png, thr, feet, group in o.extra_pose:
        t = cv2.imread(png)
        if t is None:
            sys.exit(f"cannot read {png}")
        g = next((m for m in mons if m["name"] == group or m.get("group") == group), {})
        mons.append(dict(name=name, enabled=True, threshold=float(thr), feet_offset=int(feet), group=group,
                         min_distance=15, max_matches=25, x_offset=xoff.get(name, 0),
                         **({"bar_offset": g["bar_offset"]} if g.get("bar_offset") else {})))
        cv2.imwrite(str(out / "templates" / f"{monster_key(name, 'left')}.png"), t)
        cv2.imwrite(str(out / "templates" / f"{monster_key(name, 'right')}.png"), t[:, ::-1])
    farm = load_farm(store.profiles_dir / o.profile)
    x1, y1, x2, y2 = o.title; cv2.imwrite(str(out / "title.png"), shot[y1:y2, x1:x2])
    x1, y1, x2, y2 = o.preview; cv2.imwrite(str(out / "preview.png"), shot[y1:y2, x1:x2])
    j = dict(name=o.name, region=o.region, version=o.version, notes=o.notes, monsters=mons,
             farm={k: getattr(farm, k) for k in MAP_FARM_KEYS if getattr(farm, k) is not None})
    (out / "map.json").write_text(json.dumps(j, indent=2), encoding="utf-8")
    if o.photos_from:
        photos(load_pack(out), out, sorted(glob.glob(o.photos_from)))
    p = load_pack(out)
    print(f"{p.label}: {len(p.monsters)} monsters ({', '.join(m.name for m in p.monsters)}), farm {p.farm}")


if __name__ == "__main__":
    main()
