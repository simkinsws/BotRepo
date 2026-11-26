"""ONE-TIME Phase 2 build (kept for provenance; refuses to run twice):
 1. snapshot every map pack as it was (tests/fixtures/phase2_packs_before.json) - the equivalence tests use it;
 2. build library/ from the accepted research evidence (git tag l1-final): the 10 frozen Phase 1 templates (= the
    pack templates, byte-identical) + the accepted L1 changes (D30, FINAL_EVALUATION.md);
 3. convert maps/*/map.json to library references and remove the per-pack template copies.
Rules approved by the user (2026-11-26):
 - live-tested packs keep every setting exactly (thresholds pinned as map-level overrides);
 - draft packs take the L1-accepted thresholds of shroom / dark_stump / snail_green; everything else unchanged;
 - Henesys Hunting Ground I gains the white-face Orange Mushroom, Shroom, Stump and Blue Snail; Forest South of
   Ellinia gains the Green Snail (looks seen there in the L1 Classic recordings).
  python tools/phase2_build_library.py [--frame PATH_TO_dev_hhg1_omw_stump/frame_080.png]"""
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from msbot import library, maplib                                  # noqa: E402
from msbot.config import monster_key                               # noqa: E402

LIB = ROOT / "library"
SNAP = ROOT / "tests" / "fixtures" / "phase2_packs_before.json"
TAG = "l1-final"
FROZEN = "research/global_library/library"
L1 = "research/l1_coverage/library_l1"
L1_THRESHOLDS = {"shroom": 0.80, "dark_stump": 0.80, "snail_green": 0.80}      # accepted in L1 (l1-final)
OMW = {"orange_mushroom_calm": "omw_calm", "orange_mushroom_hit": "omw_hit", "orange_mushroom_pose1": "omw_h1",
       "orange_mushroom_pose2": "omw_h2", "orange_mushroom_smile": "omw_smile"}
# library id -> (frozen species, label, game names, photo source, limitations)
FROM_FROZEN = {
    "blue_snail": ("blue_snail", "Blue Snail", ["Blue Snail"], "a_split_road/blue_snail", []),
    "red_snail": ("red_snail", "Red Snail", ["Red Snail"], "a_split_road/red_snail",
                  ["Red snails are also boxed by snail_perion (two boxes on one snail)."]),
    "snail_perion": ("snail_perion", "Snail (Perion look)", ["Red Snail"], "perion_street_corner/snail",
                     ["Also boxes red snails that red_snail boxes (double box); once boxed a blue snail as this "
                      "look (wrong species)."]),
    "snail_green": ("snail_green", "Green Snail", ["Snail", "Green Snail"], "snail_garden/snail",
                    ["Persistent miss when a rope-bridge railing covers the snail (Forest South of Ellinia).",
                     "Independently validated on one Classic map only."]),
    "slime": ("slime", "Slime", ["Slime"], "forest_of_wisdom/slime", []),
    "slime_open": ("slime_open", "Slime", ["Slime"], "forest_of_wisdom/slime_open", []),
    "green_mushroom": ("mushroom", "Green Mushroom", ["Green Mushroom"], "forest_of_wisdom/mushroom", []),
    "stump": ("stump", "Stump", ["Stump"], "perion_street_corner/stump", []),
    "dark_stump": ("dark_stump", "Stump / Dark Stump", ["Stump", "Dark Stump"], "forest_south_of_ellinia/dark_stump",
                   ["Brief misses while a stump is hit or covered (temporary, D30)."]),
    "shroom": ("orange_mushroom", "Shroom", ["Shroom"], "a_split_road/orange_mushroom",
               ["Independently validated on one Classic map only."]),
}


def git_bytes(path):
    return subprocess.run(["git", "show", f"{TAG}:{path}"], cwd=ROOT, capture_output=True, check=True).stdout


def arr_sha(im):
    return hashlib.sha256(np.ascontiguousarray(im).tobytes()).hexdigest() + f":{im.shape}"


def snapshot():
    out = {}
    for p in maplib.load_packs():
        out[p.id] = {"status": p.status, "version": p.version,
                     "monsters": [asdict(m) for m in p.monsters],
                     "templates": {k: arr_sha(v) for k, v in sorted(p.templates.items())}}
    SNAP.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def write_template(tid, left, right, meta, photo=None):
    d = LIB / tid; d.mkdir(parents=True)
    (d / "left.png").write_bytes(left); (d / "right.png").write_bytes(right)
    (d / "template.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    if photo is not None:
        cv2.imwrite(str(d / "photo.png"), photo)


def build_library(frame):
    man = json.loads(git_bytes(f"{FROZEN}/manifest.json"))["species"]
    for tid, (sp, label, names, photo, lim) in FROM_FROZEN.items():
        cfg = dict(man[sp]["config"]); cfg.pop("name"); cfg.pop("enabled"); cfg["bar_offset"] = None  # learned per map
        if tid in L1_THRESHOLDS:
            cfg["threshold"] = L1_THRESHOLDS[tid]
        status = "accepted (L1, l1-final)" if tid in L1_THRESHOLDS else "frozen Phase 1 library"
        left, right = git_bytes(f"{FROZEN}/{sp}/left.png"), git_bytes(f"{FROZEN}/{sp}/right.png")
        write_template(tid, left, right, {
            "label": label, "game_names": names, "settings": cfg, "status": status, "limitations": lim,
            "provenance": {"source": f"{TAG}:{FROZEN}/{sp}", "made_from": man[sp].get("made_from"),
                           "first_pack": man[sp].get("from_pack")}},
            cv2.imread(str(ROOT / "maps" / (photo.replace("/", "/photos/") + ".png"))))
    fr = cv2.imread(str(frame)) if frame else None
    photo = fr[484:552, 582:648].copy() if fr is not None else None          # the mushroom of the omw_smile frame
    for tid, src in OMW.items():
        c = json.loads(git_bytes(f"{L1}/{src}/config.json"))
        cfg = {"threshold": 0.85, "feet_offset": 32, "min_distance": 15, "max_matches": 25, "bar_offset": None,
               "group": "orange_mushroom", "x_offset": 0}
        write_template(tid, git_bytes(f"{L1}/{src}/left.png"), git_bytes(f"{L1}/{src}/right.png"), {
            "label": "Orange Mushroom", "game_names": ["Orange Mushroom"], "settings": cfg,
            "status": "accepted (L1, l1-final)",
            "limitations": ["Independently validated on one Classic map only (Henesys Hunting Ground I)."],
            "provenance": {"source": f"{TAG}:{L1}/{src}", "cut_from": c["source"],
                           "feet_offset": "measured on the Classic dev clip (face top 514 -> feet 546)"}}, photo)
    manifest = {}
    for d in sorted(p for p in LIB.iterdir() if p.is_dir()):
        manifest[d.name] = {f.name: library.sha256(f) for f in sorted(d.iterdir())}
    (LIB / "manifest.json").write_text(json.dumps({"version": 1, "built_from": TAG, "templates": manifest}, indent=1),
                                       encoding="utf-8")


ADD = {"henesys_hunting_ground_1": [*[(t, t) for t in OMW], ("shroom", "shroom"), ("stump", "dark_stump"),
                                    ("blue_snail", "blue_snail")],
       "forest_south_of_ellinia": [("snail", "snail_green")]}


def convert(snap):
    lib = library.load_library()
    by_sha = {}
    for tid in lib:
        by_sha[(library.sha256(LIB / tid / "left.png"))] = tid
    for pid, s in snap.items():
        d = ROOT / "maps" / pid; j = json.loads((d / "map.json").read_text(encoding="utf-8"))
        old = {m["name"]: m for m in s["monsters"]}
        entries = []
        for e in j["monsters"]:
            m = old[e["name"]]
            left = d / "templates" / f"{monster_key(m['name'], 'left')}.png"
            right = d / "templates" / f"{monster_key(m['name'], 'right')}.png"
            tid = by_sha[library.sha256(left)]
            assert library.sha256(right) == library.sha256(LIB / tid / "right.png"), (pid, m["name"])
            from msbot.config import MonsterConfig
            ov = library.overrides(MonsterConfig(**m), lib[tid])
            if s["status"] == "draft" and tid in L1_THRESHOLDS:
                ov.pop("threshold", None)                       # drafts take the L1-accepted threshold
            entries.append({"name": m["name"], "template": tid, "enabled": m["enabled"], **ov})
        for name, tid in ADD.get(pid, []):
            entries.append({"name": name, "template": tid, "enabled": True})
        changed = s["status"] == "draft"
        j["monsters"] = entries
        if changed:
            j["version"] = int(j.get("version", 1)) + 1
        if pid in ADD:
            j["notes"] = j.get("notes", "") + " Phase 2: monsters from the global library (L1 looks added)."
        (d / "map.json").write_text(json.dumps(j, indent=2) + "\n", encoding="utf-8")
        for f in (d / "templates").glob("*.png"):
            f.unlink()
        (d / "templates").rmdir()
        print(pid, s["status"], [(e["name"], e["template"], {k: v for k, v in e.items()
                                                              if k not in ("name", "template", "enabled")}) for e in entries])


if __name__ == "__main__":
    if LIB.exists():
        sys.exit("library/ already exists - this one-time build has been done")
    frame = sys.argv[sys.argv.index("--frame") + 1] if "--frame" in sys.argv else None
    snap = snapshot()
    build_library(frame)
    convert(snap)
    print("library:", len(library.load_library()), "templates")
