"""Draft map polish (offline): play each draft map's footage through the real recognition engine with the profile the
map chooser would build (your character from data/), and report per map: character / monsters / minimap marker found,
HP-bar heights learned, and which way the new monster templates face compared with how the monsters walk.
usage: python tools/draft_polish.py OUTJSON"""
import glob
import json
import shutil
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from msbot import maplib  # noqa: E402
from msbot.capture import CaptureStatus, Frame  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.engine import PerceptionEngine  # noqa: E402

V = r"C:\Users\Nir\Videos\Captures\MapleStory 2026-11-19 "
S = r"C:\GIT\MapleAI\review_data\auto_collect\samples"
FOOTAGE = {   # map id: ("video", [files]) or ("snaps", glob)
    "mushroom_garden": ("video", [V + "15-37-54.mp4"]),
    "snail_garden": ("video", [V + "15-39-11.mp4"]),
    "a_split_road": ("video", [V + "15-08-10.mp4", V + "15-08-49.mp4", V + "15-55-54.mp4"]),
    "field_west_of_amherst": ("video", [V + "16-06-11.mp4", V + "16-07-15.mp4"]),
    "dangerous_forest": ("snaps", r"C:\GIT\MapleAI\test_maps\dangerous_forest\frames\*.png"),
    "henesys_hunting_ground_1": ("snaps", S + r"\20261120-10[45]*.png"),
    "forest_south_of_ellinia": ("snaps", S + r"\20261120-113[01]*.png"),
}
NEW = {"orange_mushroom", "snail", "blue_snail", "red_snail"}
STEP = 8                                   # video frames per sample (~3.75 per second, like the live engine)


def video_frames(files):
    for f in files:
        v = cv2.VideoCapture(f); i = 0; fps = v.get(cv2.CAP_PROP_FPS) or 30
        while True:
            ok, im = v.read()
            if not ok:
                break
            if i % STEP == 0:
                yield i / fps, cv2.resize(im, (1366, 768), interpolation=cv2.INTER_AREA), f
            i += 1


def snap_frames(pattern):
    for k, f in enumerate(sorted(glob.glob(pattern))):
        yield k * 10.0, cv2.imread(f), f


def run(mid, packs, old):
    tmp = Path(tempfile.mkdtemp()); store = ConfigStore(tmp)
    try:
        pack = packs[mid]; maplib.build_profile(store, pack, old_store=old); prof, _ = store.load_profile(mid)
        eng = PerceptionEngine(prof); kind, src = FOOTAGE[mid]
        frames = video_frames(src) if kind == "video" else snap_frames(src)
        n = pl = mk = 0; mons = Counter(); mm = Counter(); tracks = defaultdict(list); last_src = None; base = 0.0
        for k, (t, im, f) in enumerate(frames):
            if f != last_src:                                    # a new video: new time base, fresh tracking
                base += 1000.0; last_src = f; eng = PerceptionEngine(prof) if kind == "video" and k else eng
            o = eng.process(Frame(im, CaptureStatus.OK, "", base + t, k + 1, None, "file"))
            n += 1; pl += o.player is not None; mk += o.marker is not None; mm[str(o.minimap_status.value)] += 1
            for m in (o.monsters or ()) if o.monsters_fresh else ():
                mons[m.name] += 1
                if m.name in NEW and kind == "video":
                    tracks[m.name].append((base + t, m.x, m.feet_y, m.facing))
            bl = eng.bar_learner.learned()
        facing = {}
        for name, pts in tracks.items():                          # walking direction vs the facing reported
            agree = against = 0
            pts.sort()
            for (t1, x1, y1, f1), (t2, x2, y2, f2) in zip(pts, pts[1:]):
                if 0 < t2 - t1 <= 0.4 and abs(y2 - y1) <= 4 and 3 <= abs(x2 - x1) <= 30 and f1 == f2:
                    walk = "right" if x2 > x1 else "left"
                    agree += walk == f1; against += walk != f1
            facing[name] = {"agrees": agree, "opposite": against}
        return {"frames": n, "character_found": f"{pl}/{n}", "marker_found": f"{mk}/{n}",
                "minimap_status": dict(mm.most_common(3)), "monster_detections": dict(mons),
                "hp_bar_heights_learned": {k: {"offset": v[0], "pairs": v[1]} for k, v in bl.items()},
                "bar_samples": {k: len(v) for k, v in eng.bar_learner.samples.items()}, "facing_vs_walking": facing}
    finally:
        shutil.rmtree(tmp, True)


if __name__ == "__main__":
    packs = {p.id: p for p in maplib.load_packs()}; old = ConfigStore(ROOT / "data"); res = {}
    import os
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    for mid in (only or FOOTAGE):
        res[mid] = run(mid, packs, old); print(mid, json.dumps(res[mid]), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(res, indent=1))
