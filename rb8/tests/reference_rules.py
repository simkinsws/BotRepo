"""R-B3 persistent visual cache (prototype, isolated). One npz + one manifest per cache folder.

load_or_build(src_root, cache_dir, version) -> (patches {name: {"bgr", "gray"}}, info)
- manifest.json: version, per-source {size, mtime_ns, sha1}, fingerprint, patch names
- reuse: version equal AND every source's size + mtime unchanged (cheap stat check; no hashing) -> load npz
- otherwise: re-hash changed files; if bytes + version equal -> reuse (touch only); else rebuild (reason recorded)
Patches = largest fully opaque rectangle of each sprite (no mask), grayscale copy precomputed and stored."""
import hashlib
import json
import time
from pathlib import Path

import cv2
import numpy as np

MIN_SIDE = 12


def largest_opaque_rect(alpha):
    m = alpha == 255; h, w = m.shape; hist = np.zeros(w, int); best = (0, 0, 0, 0, 0)
    for y in range(h):
        hist = np.where(m[y], hist + 1, 0); st = []
        for x in range(w + 1):
            cur = hist[x] if x < w else 0
            while st and hist[st[-1]] >= cur:
                hh = hist[st.pop()]; x0 = st[-1] + 1 if st else 0; a = hh * (x - x0)
                if a > best[0]:
                    best = (a, x0, y - hh + 1, x - x0, hh)
            st.append(x)
    return best[1:]


def sources(src_root):
    out = []
    for d in sorted(p for p in Path(src_root).iterdir() if p.is_dir()):
        for f in json.loads((d / "meta.json").read_text(encoding="utf-8"))["frames"]:
            out.append((f"{d.name}/{f}", d / f"{f}.png"))
    return out


def _stat(p):
    s = p.stat(); return [s.st_size, s.st_mtime_ns]


def load_or_build(src_root, cache_dir, version):
    t0 = time.perf_counter(); cache_dir = Path(cache_dir); cache_dir.mkdir(parents=True, exist_ok=True)
    man_p, npz_p = cache_dir / "manifest.json", cache_dir / "visual.npz"
    srcs = sources(src_root)
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else None
    reason = None
    if man is None or not npz_p.is_file():
        reason = "no cache"
    elif man["version"] != version:
        reason = f"preprocessing version {man['version']} -> {version}"
    elif sorted(man["files"]) != sorted(n for n, _ in srcs):
        reason = "source list changed"
    else:
        changed = [n for n, p in srcs if _stat(p) != man["files"][n][:2]]
        bad = [n for n in changed if hashlib.sha1(dict(srcs)[n].read_bytes()).hexdigest() != man["files"][n][2]]
        if bad:
            reason = f"source content changed: {bad}"
        elif changed:                                    # touched but identical bytes: refresh stats, reuse
            for n in changed:
                man["files"][n][:2] = _stat(dict(srcs)[n])
            man_p.write_text(json.dumps(man), encoding="utf-8")
    check_ms = (time.perf_counter() - t0) * 1000
    if reason is None:
        t = time.perf_counter(); z = np.load(npz_p)
        patches = {n: {"bgr": z[f"b{i}"], "gray": z[f"g{i}"]} for i, n in enumerate(man["names"])}
        return patches, {"status": "reused", "check_ms": round(check_ms, 2), "load_ms": round((time.perf_counter() - t) * 1000, 2)}
    t = time.perf_counter(); patches, files, seen = {}, {}, set()
    for n, p in srcs:
        raw = p.read_bytes(); h = hashlib.sha1(raw).hexdigest(); files[n] = _stat(p) + [h]
        if h in seen:
            continue
        seen.add(h)
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
        x, y, w, hh = largest_opaque_rect(img[..., 3])
        if min(w, hh) >= MIN_SIDE:
            bgr = np.ascontiguousarray(img[y:y + hh, x:x + w, :3])
            patches[n] = {"bgr": bgr, "gray": cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)}
    names = list(patches)
    np.savez(npz_p, **{f"b{i}": patches[n]["bgr"] for i, n in enumerate(names)},
             **{f"g{i}": patches[n]["gray"] for i, n in enumerate(names)})
    man_p.write_text(json.dumps({"version": version, "files": files, "names": names}), encoding="utf-8")
    return patches, {"status": "built", "reason": reason, "check_ms": round(check_ms, 2),
                     "build_ms": round((time.perf_counter() - t) * 1000, 2), "disk_bytes": npz_p.stat().st_size}


if __name__ == "__main__":                              # one separate execution = one call; prints JSON
    import sys
    src, cdir, ver = sys.argv[1], sys.argv[2], int(sys.argv[3])
    pt, info = load_or_build(src, cdir, ver)
    digest = hashlib.sha1(b"".join(pt[n]["bgr"].tobytes() + pt[n]["gray"].tobytes() for n in sorted(pt))).hexdigest()
    print(json.dumps(dict(info, patches=len(pt), content_sha1=digest)))
