"""Draft map packs from recordings: choose each monster's template patch from HAND-LABELLED frames (the old MapleAI
project's checked boxes), the same kind of patch the Monster Wizard makes (small, distinctive, mirrored for the other
facing), and test it on OTHER maps' labelled frames.

Frames are the capture videos' native 1376x776, resized to the bot's 1366x768 (boxes scaled the same way).
usage: python tools/draft_monsters.py OUTDIR"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from msbot.perception.matching import merge_close, peaks  # noqa: E402

AI = Path(r"C:\GIT\MapleAI")
SETS = {   # map: (labels file, frames folder, frame-file prefix)
    "mushroom_garden": (AI / "phase1b/labels_MG.json", AI / "phase1b/frames/MG"),
    "snail_garden": (AI / "phase1b/labels_SG.json", AI / "phase1b/frames/SG"),
    "split_road": (AI / "phase0/labels_video.json", AI / "phase0/video_frames"),
    "field_west_of_amherst": (AI / "phase1c/labels_FWA.json", AI / "phase1c/frames"),
}
TRAIN, TEST = ("mushroom_garden", "snail_garden"), ("split_road", "field_west_of_amherst")
SPECIES = ("orange_mushroom", "snail", "blue_snail", "red_snail")
import os
ONLY = [x for x in os.environ.get("ONLY", "").split(",") if x]          # e.g. ONLY=blue_snail,red_snail
SX, SY = 1366 / 1376, 768 / 776
SIZES = ((10, 10), (14, 12))
THR = 0.85
STEP = int(__import__("os").environ.get("STEP", "2"))


def load(name):
    lab, folder = SETS[name]; d = json.load(open(lab, encoding="utf-8")); out = []
    for key, boxes in d.items():
        if key.startswith("_"):
            continue
        f = next(folder.rglob(f"{key}.png"), None)
        if f is None:
            continue
        im = cv2.resize(cv2.imread(str(f)), (1366, 768), interpolation=cv2.INTER_AREA)
        mons = [(b[6], int(b[1] * SX), int(b[2] * SY), int(b[3] * SX), int(b[4] * SY), bool(b[5]))
                for b in boxes if b[0] == "monster"]
        out.append((key, im, mons))
    return out


def find(im, t, thr=THR):
    s = cv2.matchTemplate(im, t, cv2.TM_CCOEFF_NORMED)
    return [(c.x, c.y) for c in merge_close(peaks(s, thr, "left"), 15)]


def score(t, frames, species):
    """Full-frame test: (boxes of this species hit, of total; matches outside every monster box)."""
    hit = tot = false = 0; m = np.ascontiguousarray(t[:, ::-1]); h, w = t.shape[:2]
    for _, im, mons in frames:
        pts = find(im, t) + find(im, m)
        for sp, x1, y1, x2, y2, diff in mons:
            if sp == species and not diff:
                tot += 1; hit += any(x1 - 3 <= x <= x2 + 3 - w and y1 - 3 <= y <= y2 + 3 - h for x, y in pts)
        false += sum(1 for x, y in pts if not any(x1 - 6 <= x <= x2 and y1 - 6 <= y <= y2 for _, x1, y1, x2, y2, _ in mons))
    return hit, tot, false


def crops(frames, species, rng):
    """Fast search set: each labelled box of the species (+4 px), and background windows away from any monster."""
    pos, neg = [], []
    for _, im, mons in frames:
        for sp, x1, y1, x2, y2, diff in mons:
            c = im[max(0, y1 - 4):y2 + 4, max(0, x1 - 4):x2 + 4]
            (pos if sp == species and not diff else neg).append(c)
        for _ in range(12):
            x, y = rng.randint(0, 1366 - 80), rng.randint(150, 700 - 80)
            if not any(x < x2 and x + 80 > x1 and y < y2 and y + 80 > y1 for _, x1, y1, x2, y2, _ in mons):
                neg.append(im[y:y + 80, x:x + 80])
    return pos, neg


def fast(t, pos, neg):
    m = np.ascontiguousarray(t[:, ::-1]); h, w = t.shape[:2]
    def best(c):
        if c.shape[0] < h or c.shape[1] < w:
            return -1
        return max(cv2.matchTemplate(c, t, cv2.TM_CCOEFF_NORMED).max(), cv2.matchTemplate(c, m, cv2.TM_CCOEFF_NORMED).max())
    return sum(best(c) >= THR for c in pos) / max(1, len(pos)) - 3.0 * sum(best(c) >= THR for c in neg) / max(1, len(neg))


if __name__ == "__main__":
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    data = {n: load(n) for n in SETS}
    print({n: (len(v), sum(len(f[2]) for f in v)) for n, v in data.items()}, "(frames, monster boxes)")
    train = [f for n in TRAIN for f in data[n]]
    report = {}
    for sp in (ONLY or SPECIES):
        boxes = [(im, b) for _, im, mons in train for b in mons if b[0] == sp and not b[5]]
        cands = []
        for im, (_, x1, y1, x2, y2, _) in boxes[::max(1, len(boxes) // 6)][:6]:       # 6 example monsters
            for w, h in SIZES:
                for y in range(y1, y2 - h + 1, STEP):
                    for x in range(x1, x2 - w + 1, STEP):
                        t = im[y:y + h, x:x + w]
                        if float(cv2.cvtColor(t, cv2.COLOR_BGR2GRAY).std()) >= 15:
                            cands.append((t.copy(), (x - x1, y - y1, x2 - x1, y2 - y1)))
        import random
        pos, neg = crops(train, sp, random.Random(5))
        best = max(cands, key=lambda c: fast(c[0], pos, neg))
        t, (px, py, bw, bh) = best
        tr = score(t, train, sp); te = {n: score(t, data[n], sp) for n in TEST}
        cv2.imwrite(str(out / f"{sp}.png"), t)
        report[sp] = {"patch": f"{t.shape[1]}x{t.shape[0]}", "patch_in_box": [px, py], "box": [bw, bh],
                      "feet_offset": bh - py, "x_offset": int(round(bw / 2 - (px + t.shape[1] / 2))),
                      "train": f"{tr[0]}/{tr[1]} boxes, {tr[2]} outside", **{n: f"{v[0]}/{v[1]} boxes, {v[2]} outside" for n, v in te.items()}}
        print(sp, report[sp])
    prev = json.load(open(out / "report.json")) if (out / "report.json").exists() else {}
    prev.update(report); json.dump(prev, open(out / "report.json", "w"), indent=1)
