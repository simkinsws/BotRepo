"""Build DRAFT map packs (maps/<id>/, status "draft") from recordings: minimap title + preview from a frame of that map,
monster templates either new (tools/draft_monsters.py, chosen on hand-labelled video frames and tested on other maps)
or reused from a live-tested pack. Farming edges and monster HP-bar heights are left for the live test.
usage: python tools/build_draft_packs.py MONSTERS_DIR"""
import json
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from msbot import maplib  # noqa: E402

AI = Path(r"C:\GIT\MapleAI"); S = AI / "review_data" / "auto_collect" / "samples"
MON = Path(sys.argv[1]); REPORT = json.loads((MON / "report.json").read_text())
MAPS = {   # id: (name, region, title/preview frame, preview width, preview height, monsters)
    "mushroom_garden": ("Mushroom Garden", "Rainbow Street", AI / "phase1b/frames/MG/MG_00000.png", 162, 173,
                        ["new:orange_mushroom", "new:snail"]),
    "snail_garden": ("Snail Garden", "Rainbow Street", sorted(S.glob("20261120-0147*.png"))[0], 146, 180,
                     ["new:snail", "new:blue_snail", "new:red_snail"]),
    "a_split_road": ("A Split Road", "Maple Road", sorted(S.glob("20261120-0043*.png"))[0], 250, 153,
                     ["new:orange_mushroom", "new:blue_snail", "new:red_snail"]),
    "field_west_of_amherst": ("The Field West of Amherst", "Rainbow Street", sorted(S.glob("20261120-0049*.png"))[0], 257, 213,
                              ["new:red_snail", "new:blue_snail", "new:orange_mushroom", "new:snail"]),
    "dangerous_forest": ("Dangerous Forest", "Rainbow Street", sorted((AI / "test_maps/dangerous_forest/frames").glob("*.png"))[0],
                         159, 191, ["new:orange_mushroom", "new:blue_snail", "new:red_snail", "new:snail"]),
    "henesys_hunting_ground_1": ("Henesys Hunting Ground I", "Victoria Road", sorted(S.glob("20261120-1051*.png"))[0], 204, 201,
                                 ["forest_of_wisdom:mushroom", "forest_of_wisdom:slime", "forest_of_wisdom:slime_open",
                                  "perion_street_corner:snail"]),
    "forest_south_of_ellinia": ("The Forest South of Ellinia", "Victoria Road", sorted(S.glob("20261120-1130*.png"))[0], 218, 197,
                                ["forest_of_wisdom:slime", "forest_of_wisdom:slime_open", "forest_of_wisdom:mushroom",
                                 "perion_street_corner:dark_stump"]),
}
PHOTO_SRC = {"orange_mushroom": ("phase1b/labels_MG.json", "phase1b/frames/MG"), "snail": ("phase1b/labels_MG.json", "phase1b/frames/MG"),
             "blue_snail": ("phase1b/labels_SG.json", "phase1b/frames/SG"), "red_snail": ("phase1b/labels_SG.json", "phase1b/frames/SG")}
KNOWN = {   # found by tools/draft_polish.py - shown in the map list so the live test knows what to watch
    "dangerous_forest": " Known issue: the bot may not find your position on this minimap yet (fix proposed).",
    "henesys_hunting_ground_1": " Known issue: hay bales on this minimap have the same yellow as your position dot - "
                                "the bot may not find your position yet (fix proposed).",
}
NEW_NAMES = {"orange_mushroom": "Orange mushroom", "snail": "Snail", "blue_snail": "Blue snail", "red_snail": "Red snail"}


def frame(path):
    im = cv2.imread(str(path))
    return im if im.shape[:2] == (768, 1366) else cv2.resize(im, (1366, 768), interpolation=cv2.INTER_AREA)


def title_rect(im, right):
    """The map-name line of the minimap window (rows 42-56, from x 50 to the last text column)."""
    hsv = cv2.cvtColor(im[44:55, 50:right], cv2.COLOR_BGR2HSV)
    text = ((hsv[..., 2] >= 200) & (hsv[..., 1] <= 60)).sum(axis=0)
    cols = np.nonzero(text >= 2)[0]
    return 50, 42, 50 + int(cols[-1]) + 3, 56


def photo(sp):
    lab, folder = PHOTO_SRC[sp]; d = json.load(open(AI / lab, encoding="utf-8")); best = None
    for k, boxes in d.items():
        if k.startswith("_"):
            continue
        for b in boxes:
            if b[0] == "monster" and b[6] == sp and not b[5] and (len(b) < 8 or "occluded" not in str(b[7])):
                area = (b[3] - b[1]) * (b[4] - b[2])
                if best is None or area > best[0]:
                    best = (area, k, b)
    _, k, b = best; im = cv2.imread(str(AI / folder / f"{k}.png")); p = 6
    return im[max(0, b[2] - p):b[4] + p, max(0, b[1] - p):b[3] + p]


packs = {p.id: p for p in maplib.load_packs()}
for mid, (name, region, src, pw, ph, mons) in MAPS.items():
    d = ROOT / "maps" / mid
    if d.exists():
        shutil.rmtree(d)
    (d / "templates").mkdir(parents=True); (d / "photos").mkdir()
    im = frame(src)
    tx1, ty1, tx2, ty2 = title_rect(im, pw - 6)
    cv2.imwrite(str(d / "title.png"), im[ty1:ty2, tx1:tx2]); cv2.imwrite(str(d / "preview.png"), im[0:ph, 0:pw])
    out, notes = [], []
    for spec in mons:
        src_pack, mname = spec.split(":")
        if src_pack == "new":
            r = REPORT[mname]; t = cv2.imread(str(MON / f"{mname}.png"))
            cv2.imwrite(str(d / "templates" / f"monster_{mname}_left.png"), t)
            cv2.imwrite(str(d / "templates" / f"monster_{mname}_right.png"), np.ascontiguousarray(t[:, ::-1]))
            cv2.imwrite(str(d / "photos" / f"{mname}.png"), photo(mname))
            out.append({"name": mname, "enabled": True, "threshold": 0.85, "feet_offset": int(r["feet_offset"]),
                        "min_distance": 15, "max_matches": 25, "x_offset": int(r["x_offset"])})
        else:
            p = packs[src_pack]; m = next(x for x in p.monsters if x.name == mname)
            for f in ("left", "right"):
                cv2.imwrite(str(d / "templates" / f"{maplib.monster_key(mname, f)}.png"), p.templates[maplib.monster_key(mname, f)])
            if mname in p.photos:
                cv2.imwrite(str(d / "photos" / f"{mname}.png"), p.photos[mname])
            e = {"name": m.name, "enabled": True, "threshold": m.threshold, "feet_offset": m.feet_offset,
                 "min_distance": m.min_distance, "max_matches": m.max_matches, "x_offset": m.x_offset}
            if m.group:
                e["group"] = m.group
            out.append(e)
    j = {"name": name, "region": region, "version": 1, "status": "draft",
         "notes": f"Monsters: {', '.join(n.replace('_', ' ') for n in sorted({e.get('group') or e['name'] for e in out}))}. "
                  "Built from recordings - set your farming edges in the game." + KNOWN.get(mid, ""),
         "monsters": out, "farm": {}}
    (d / "map.json").write_text(json.dumps(j, indent=2), encoding="utf-8")
    print(f"{mid}: title {tx2 - tx1}x{ty2 - ty1}, preview {pw}x{ph}, monsters {[e['name'] for e in out]}")
