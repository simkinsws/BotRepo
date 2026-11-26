"""ONE-TIME (2026-11-26, approved): add the live-validated Cosmic-lab templates to library/ as LAB-ONLY entries.

  zombie_rec_a / zombie_rec_b  (group zombie_rec) - frozen generic MVP (sprite_check/generic, E-GEN / E-MVP60 / E-E2E-LIVE)
  pig_face_0 / pig_face_1      (group pig)        - E-PIG (sprite_check/pig_ext, E-PIG-LIVE / E-E2E-PIGS)
Template PNGs are copied byte-for-byte from the validated sources (checked against their manifests). "lab_only": true
-> maplib.unknown_pack() uses them only when MSBOT_LAB=1 (Cosmic lab launcher); Classic and known map packs are
unchanged. Refuses to overwrite an existing entry. Existing manifest entries are not touched.
  python tools/add_cosmic_lab_templates.py"""
import hashlib, json, shutil, sys
from pathlib import Path
import cv2, numpy as np

ROOT = Path(__file__).resolve().parents[1]; LIB = ROOT / "library"; SC = Path("C:/GIT/sprite_check")
E = {
    "zombie_rec_a": (SC / "generic/zombie_rec_a.png", 42, "zombie_rec", "Zombie Mushroom", "zombie_mushroom/stand_0.png",
                     "recording cut, Cosmic Ant Tunnel I frame 80 (frozen MVP)"),
    "zombie_rec_b": (SC / "generic/zombie_rec_b.png", 58, "zombie_rec", "Zombie Mushroom", "zombie_mushroom/stand_1.png",
                     "recording cut, Cosmic Ant Tunnel I frame 110 (frozen MVP)"),
    "pig_face_0": (SC / "pig_ext/pig_face_0.png", None, "pig", "Pig / Ribbon Pig", "pig/hit1_0.png",
                   "authorized sprite crop (E-PIG rule, tools: sprite_check/tools/new_look_templates.py)"),
    "pig_face_1": (SC / "pig_ext/pig_face_1.png", None, "pig", "Pig / Ribbon Pig", "pig/move_0.png",
                   "authorized sprite crop (E-PIG rule, tools: sprite_check/tools/new_look_templates.py)"),
}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    mvp = json.loads((SC / "generic/MVP_MANIFEST.json").read_text())
    for f in ("zombie_rec_a.png", "zombie_rec_b.png"):
        assert sha(SC / "generic" / f) == mvp[f], f"{f} differs from the frozen MVP"
    sel = {s["file"]: s for s in json.loads((SC / "pig_ext/selection.json").read_text())["pair"]}
    man_path = LIB / "manifest.json"; man = json.loads(man_path.read_text(encoding="utf-8"))
    for tid, (src, feet, group, label, photo, made_from) in E.items():
        d = LIB / tid
        if d.exists() or tid in man["templates"]:
            sys.exit(f"library/{tid} already exists - refusing to overwrite")
        feet = feet if feet is not None else sel[src.name]["feet_offset"]
        d.mkdir()
        shutil.copyfile(src, d / "left.png")
        t = cv2.imread(str(src)); cv2.imwrite(str(d / "right.png"), np.ascontiguousarray(t[:, ::-1]))
        a = cv2.imread(str(SC / "samples" / photo), cv2.IMREAD_UNCHANGED); al = a[:, :, 3:] / 255.0
        cv2.imwrite(str(d / "photo.png"), (a[:, :, :3] * al + 240 * (1 - al)).astype(np.uint8))
        meta = {"label": label, "game_names": [label],
                "settings": {"threshold": 0.85, "feet_offset": int(feet), "min_distance": 15, "max_matches": 25,
                             "bar_offset": None, "group": group, "x_offset": 0},
                "status": "Cosmic lab - live-validated (read-only + supervised e2e)", "lab_only": True,
                "limitations": ["Cosmic lab only (MSBOT_LAB=1); not validated on Classic (D25).",
                                "Some poses not covered (temporary misses)."],
                "provenance": {"made_from": made_from, "source_sha256": sha(src), "added_by": "tools/add_cosmic_lab_templates.py"}}
        (d / "template.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        man["templates"][tid] = {f: sha(d / f) for f in ("left.png", "photo.png", "right.png", "template.json")}
        print("added", tid, "feet", feet, "group", group)
    man["templates"] = dict(sorted(man["templates"].items()))
    man_path.write_text(json.dumps(man, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
