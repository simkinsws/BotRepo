"""R-B8: one offline module for the monster catalog, its map index and the automatic references (+ cache).

    cat = Catalog(Path("Monster_test"), Path("rb_cache/catalog")).load()
    status, refs = cat.references_for_map("104030001")

Source layout: <src>/<numeric monster id>/meta.json ({"name", "frames": [...], "maps": [...], ...}) + <frame>.png (RGBA).
Reference rules (unchanged from R-B3 / R-B6):
  opaque        largest rectangle of FULLY opaque pixels, both sides >= MIN_SIDE
  mostly_opaque only if no opaque one: largest rectangle with alpha >= ALPHA_CUT, both sides >= MIN_SIDE
  unsupported   neither
Identity: every (monster id, frame) keeps its own entry; pixel-identical sprites share ONE reference (key = SHA-1 of the
decoded pixels + shape), so they are searched once while all monster -> map associations are kept.
Cache (cache_dir): refs.npz (bgr_<key>, gray_<key>) + manifest.json (rules, per-file stats + SHA-1, index, sprites,
problems, npz SHA-1). Written atomically (temp file + os.replace, npz before manifest). Loaded only if the rules, the
source file set and every file's size+mtime (or SHA-1 when only touched) match and the npz SHA-1 matches; anything
unreadable, partial or inconsistent -> rebuild (reason recorded). A rebuild reuses references of unchanged sprites.
Bad assets never stop the build: they are listed in `problems` and skipped."""
import hashlib
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np

RULES = {"version": 2, "min_side": 12, "alpha_cut": 179}


def largest_rect(mask):
    """(x, y, w, h) of the largest axis-aligned rectangle of True pixels (histogram method, O(h*w))."""
    h, w = mask.shape; hist = np.zeros(w, int); best = (0, 0, 0, 0, 0)
    for y in range(h):
        hist = np.where(mask[y], hist + 1, 0); st = []
        for x in range(w + 1):
            cur = hist[x] if x < w else 0
            while st and hist[st[-1]] >= cur:
                hh = hist[st.pop()]; x0 = st[-1] + 1 if st else 0; a = hh * (x - x0)
                if a > best[0]:
                    best = (a, x0, y - hh + 1, x - x0, hh)
            st.append(x)
    return best[1:]


def make_reference(rgba, rules=RULES):
    """(kind, bgr patch or None) - the R-B3 opaque rule, else R-B6 approach A, else unsupported."""
    a = rgba[..., 3]; m = rules["min_side"]
    for kind, mask in (("opaque", a == 255), ("mostly_opaque", a >= rules["alpha_cut"])):
        x, y, w, h = largest_rect(mask)
        if min(w, h) >= m:
            return kind, np.ascontiguousarray(rgba[y:y + h, x:x + w, :3])
    return "unsupported", None


def map_key(m):
    s = str(m).strip()
    return s.zfill(9) if s.isdigit() else None


def _sha1(b):
    return hashlib.sha1(b).hexdigest()


def _manifest_error(man):
    """None if the manifest has every field with the expected type, else a short reason."""
    if not isinstance(man, dict):
        return "not an object"
    types = {"rules": dict, "files": dict, "monsters": dict, "by_map": dict, "sprites": dict, "problems": list,
             "refs": dict, "npz_sha1": str}
    for k, t in types.items():
        if not isinstance(man.get(k), t):
            return f"field {k!r} missing or not {t.__name__}"
    for f, v in man["files"].items():
        if not (isinstance(v, list) and len(v) == 3 and all(isinstance(x, int) for x in v[:2])
                and (v[2] is None or isinstance(v[2], str))):
            return f"bad file entry {f!r}"
    if not all(isinstance(v, str) for v in man["refs"].values()):
        return "bad refs"
    for n, v in man["sprites"].items():
        if not (isinstance(v, dict) and isinstance(v.get("kind"), str) and (v.get("ref") is None or v.get("ref") in man["refs"])):
            return f"bad sprite entry {n!r}"
    for m, v in man["monsters"].items():
        if not (isinstance(v, dict) and isinstance(v.get("maps"), list) and isinstance(v.get("frames"), list)):
            return f"bad monster entry {m!r}"
    if not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in man["by_map"].values()):
        return "bad by_map"
    return None


def _atomic_write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


class Catalog:
    def __init__(self, src_root, cache_dir, rules=None):
        self.src, self.cache = Path(src_root), Path(cache_dir)
        self.rules = dict(rules or RULES)
        self.monsters, self.by_map, self.sprites, self.refs, self.problems = {}, {}, {}, {}, []
        self.info = {}

    # ------------------------------------------------------------------ public
    def load(self):
        t0 = time.perf_counter(); self.cache.mkdir(parents=True, exist_ok=True)
        files = self._scan()
        old, reason = self._read_cache(files)
        if reason is None:
            self.info = {"status": "reused"}
        else:
            self._build(files, old)
            self._write_cache(files)
            self.info = {"status": "built", "reason": reason}
        self.info["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return self

    def references_for_map(self, map_id):
        """(status, [ {key, kind, bgr, gray, monsters} ]). status: ok | partial (some listed monsters have no usable
        reference) | no_usable_references | unknown_map (no monster lists it) | invalid_map_id."""
        k = map_key(map_id)
        if k is None:
            return "invalid_map_id", []
        mons = self.by_map.get(k)
        if not mons:
            return "unknown_map", []
        out, usable = {}, set()
        for name, s in self.sprites.items():
            mid = name.split("/")[0]
            if mid in mons and s["ref"] is not None:
                usable.add(mid); r = out.setdefault(s["ref"], {"key": s["ref"], **self.refs[s["ref"]], "monsters": set()})
                r["monsters"].add(mid)
        if not out:
            return "no_usable_references", []
        return ("ok" if usable == set(mons) else "partial"), list(out.values())

    def unsupported_monsters(self):
        return sorted(m for m in self.monsters
                      if not any(s["ref"] for n, s in self.sprites.items() if n.split("/")[0] == m))

    # ------------------------------------------------------------------ scan / build
    def _scan(self):
        """{relative path: [size, mtime_ns]} of every meta.json and PNG under the source root."""
        out = {}
        for p in sorted(self.src.rglob("*")):
            try:
                if p.is_file() and (p.name == "meta.json" or p.suffix.lower() == ".png"):
                    st = p.stat(); out[p.relative_to(self.src).as_posix()] = [st.st_size, st.st_mtime_ns]
            except OSError:                                   # unreadable now: the build reports it if it is used
                continue
        return out

    def _problem(self, where, issue):
        self.problems.append({"where": where, "issue": issue})

    def _build(self, files, old):
        """old: {sprite sha1 -> (ref key, kind)} + arrays from a previous cache (reused for unchanged sprites)."""
        old_map, old_arrays = old if old else ({}, {})
        self.monsters, self.by_map, self.sprites, self.refs, self.problems = {}, {}, {}, {}, []
        self.hashes = {}
        for d in sorted(p for p in self.src.iterdir() if p.is_dir()):
            mid = d.name
            if not mid.isdigit():
                self._problem(mid, "folder name is not a numeric monster id"); continue
            try:
                raw = (d / "meta.json").read_bytes(); meta = json.loads(raw.decode("utf-8-sig"))
                self.hashes[f"{mid}/meta.json"] = _sha1(raw)
            except FileNotFoundError:
                self._problem(mid, "meta.json missing"); continue
            except (OSError, ValueError) as e:
                self._problem(mid, f"meta.json unreadable: {e}"); continue
            if not isinstance(meta, dict) or not isinstance(meta.get("frames"), list) or not isinstance(meta.get("maps"), list):
                self._problem(mid, "meta.json must be an object with 'frames' and 'maps' lists"); continue
            maps = []
            for m in meta["maps"]:
                k = map_key(m)
                if k is None:
                    self._problem(mid, f"invalid map id {m!r}")
                elif k not in maps:
                    maps.append(k)
            self.monsters[mid] = {"name": meta.get("name"), "maps": maps, "frames": []}
            for m in maps:
                self.by_map.setdefault(m, [])
                if mid not in self.by_map[m]:
                    self.by_map[m].append(mid)
            for f in meta["frames"]:
                name = f"{mid}/{f}"; p = d / f"{f}.png"
                try:
                    raw = p.read_bytes()
                except OSError:
                    self._problem(name, "sprite missing or unreadable"); continue
                fh = _sha1(raw); self.hashes[f"{mid}/{f}.png"] = fh
                if fh in old_map and old_map[fh][0] in old_arrays:
                    key, kind = old_map[fh]
                else:
                    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
                    if img is None or img.ndim != 3 or img.shape[2] != 4:
                        self._problem(name, "not a readable RGBA PNG"); continue
                    kind, patch = make_reference(img, self.rules)
                    key = _sha1(img.tobytes() + str(img.shape).encode()) if patch is not None else None
                    if patch is not None and key not in old_arrays:
                        old_arrays[key] = (patch, cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY))
                self.monsters[mid]["frames"].append(f)
                self.sprites[name] = {"sha1": fh, "kind": kind, "ref": key}
                if key is not None:
                    b, g = old_arrays[key]
                    self.refs.setdefault(key, {"kind": kind, "bgr": b, "gray": g})
        for m in self.by_map:
            self.by_map[m].sort()

    # ------------------------------------------------------------------ persistence
    def _paths(self):
        return self.cache / "manifest.json", self.cache / "refs.npz"

    def _read_cache(self, files):
        """(old data for incremental reuse or None, reason to rebuild or None = cache valid and loaded)."""
        man_p, npz_p = self._paths()
        try:
            man = json.loads(man_p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, "no cache"
        except (OSError, ValueError) as e:
            return None, f"manifest unreadable: {type(e).__name__}"
        bad = _manifest_error(man)
        if bad:
            return None, f"manifest invalid: {bad}"
        try:
            raw = npz_p.read_bytes()
            if _sha1(raw) != man.get("npz_sha1"):
                return None, "refs.npz does not match the manifest"
            z = np.load(npz_p)
            arrays = {k: (z[f"bgr_{k}"], z[f"gray_{k}"]) for k in man["refs"]}
        except Exception as e:                                # truncated / missing / foreign file
            return None, f"refs.npz unreadable: {type(e).__name__}"
        old = ({s["sha1"]: (s["ref"], s["kind"]) for s in man["sprites"].values() if s.get("ref")}, arrays)
        if man.get("rules") != self.rules:
            return ({}, {}), "reference rules changed"        # rules changed: nothing reusable
        if set(man["files"]) != set(files):
            return old, "source files added or removed"
        changed = [f for f, st in files.items() if man["files"][f][:2] != st or man["files"][f][2] is None]
        for f in changed:
            try:
                h = _sha1((self.src / f).read_bytes())
            except OSError:
                return old, f"source unreadable: {f}"
            if h != man["files"][f][2]:
                return old, f"source changed: {f}"
        self.monsters, self.by_map, self.sprites, self.problems = man["monsters"], man["by_map"], man["sprites"], man["problems"]
        self.refs = {k: {"kind": v, "bgr": arrays[k][0], "gray": arrays[k][1]} for k, v in man["refs"].items()}
        self.hashes = {f: man["files"][f][2] for f in man["files"]}
        if changed:                                            # touched only: refresh stats so the next start is cheap
            self._write_manifest(files, man["npz_sha1"])
        return None, None

    def _write_cache(self, files):
        man_p, npz_p = self._paths()
        tmp = npz_p.with_name("refs.tmp.npz")
        np.savez(tmp, **{f"bgr_{k}": r["bgr"] for k, r in self.refs.items()},
                 **{f"gray_{k}": r["gray"] for k, r in self.refs.items()})
        raw = tmp.read_bytes(); os.replace(tmp, npz_p)
        self._write_manifest(files, _sha1(raw))

    def _write_manifest(self, files, npz_sha1):
        man_p, _ = self._paths()
        fs = {}
        for f, st in files.items():
            h = self.hashes.get(f)
            if h is None:
                try:
                    h = _sha1((self.src / f).read_bytes())
                except OSError:
                    h = None                                  # unknown -> re-checked on the next load
            fs[f] = st + [h]
        man = {"rules": self.rules, "files": fs, "monsters": self.monsters, "by_map": self.by_map,
               "sprites": self.sprites, "problems": self.problems, "refs": {k: r["kind"] for k, r in self.refs.items()},
               "npz_sha1": npz_sha1}
        _atomic_write(man_p, json.dumps(man).encode("utf-8"))


def build_profile(refs, threshold):
    """msbot Profile for references_for_map() output: one entry per unique reference, both facings, grouped per
    reference (class-agnostic). Imports the production config lazily (read only)."""
    from msbot.config import MonsterConfig, Profile, monster_key
    mons, tpl = [], {}
    for r in refs:
        n = "r_" + r["key"][:12]
        mons.append(MonsterConfig(name=n, threshold=threshold, max_matches=10_000, group="m_" + "+".join(sorted(r["monsters"])),
                                  min_distance=25))
        tpl[monster_key(n, "left")], tpl[monster_key(n, "right")] = r["bgr"], cv2.flip(r["bgr"], 1)
    return Profile(name="rbcatalog", monsters=tuple(mons), templates=tpl)
