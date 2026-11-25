"""Draft map packs: check existing (live-tested) monster templates on another map's snapshots - every detection as a
crop on a sheet, to be judged by eye. usage: python tools/draft_reuse_check.py OUTDIR NAME "GLOB" pack:monster [...]"""
import glob
import sys
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from msbot import maplib  # noqa: E402
from msbot.config import Profile  # noqa: E402
from msbot.perception.monsters import detect_monsters  # noqa: E402

out, name, pattern, wanted = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4:]
out.mkdir(parents=True, exist_ok=True)
packs = {p.id: p for p in maplib.load_packs()}
mons, tpl = [], {}
for w in wanted:
    pid, mname = w.split(":"); p = packs[pid]; m = next(x for x in p.monsters if x.name == mname)
    mons.append(replace(m, enabled=True, group=None))
    for f in ("left", "right"):
        tpl[maplib.monster_key(m.name, f)] = p.templates[maplib.monster_key(m.name, f)]
prof = Profile(name="x", monsters=tuple(mons), templates=tpl)
files = sorted(glob.glob(pattern)); per = {m.name: 0 for m in mons}; tiles = []
for f in files:
    im = cv2.imread(f)
    for ob in detect_monsters(im, prof)[0]:
        per[ob.name] += 1
        x, y = int(ob.x), int(ob.feet_y)
        c = im[max(0, y - 60):y + 8, max(0, x - 34):x + 34]
        c = cv2.resize(c, (68 * 2, 68 * 2), interpolation=cv2.INTER_NEAREST)
        c = cv2.copyMakeBorder(c, 12, 2, 2, 2, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        cv2.putText(c, f"{len(tiles)} {ob.name[:10]} {ob.confidence:.2f}", (2, 9), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (0, 0, 200), 1)
        tiles.append(c)
print(name, len(files), "frames | detections:", per)
for s in range(0, len(tiles), 40):
    t = tiles[s:s + 40]
    while len(t) % 8:
        t.append(np.full_like(tiles[0], 255))
    cv2.imwrite(str(out / f"{name}_{s // 40}.png"), np.vstack([np.hstack(t[i:i + 8]) for i in range(0, len(t), 8)]))
