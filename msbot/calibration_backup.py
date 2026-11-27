"""BACKUP and RESTORE of confirmed user map-title calibrations (msbot.map_titles; display data only).

Package = one .zip:  manifest.json, manifest.sha256, calibrations/<client>/<map id>/title.png + band.png
manifest: format, version, created, entries [{client, map_id, version, record (the confirmed version's metadata),
files {title.png, band.png: sha256}, geometry {json_sha256, png_sha256}}].

check(): validates EVERYTHING before anything is written - format/version, manifest checksum, safe member names (no
absolute paths, '..', drive letters, unexpected files), file hashes, decodable images, normalized ids, known clients,
local geometry present.
restore(): never overwrites a confirmed calibration (same title = already present; different = CONFLICT, skipped).
A map is restored ACTIVE only if its local geometry is byte-identical to the backed-up one AND the title is still
unique among the local titles of that client (both directions, the same title_check rules as a calibration);
otherwise it is restored PENDING (inactive) and must be re-calibrated / re-verified locally (Map Calibration wizard).
All writes of a run are rolled back if any of them fails; existing calibrations are never touched."""
import hashlib
import json
import re
import shutil
import time
import zipfile
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

from . import title_check as TC
from .map_names import norm_id
from .map_titles import MapTitleStore, _sha, _write_atomic, _write_png

FORMAT, VERSION = "msbot-map-title-calibrations", 1
CLIENTS = ("cosmic", "classic")
MAX_FILES, MAX_BYTES = 4000, 200 * 1024 * 1024
MEMBER = re.compile(r"^calibrations/(cosmic|classic)/(\d{9})/(title|band)\.png$")


def _fsha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def export(store, catalog, out, clients=CLIENTS):
    """Write the CONFIRMED (active) calibrations of the store into a backup .zip. Returns the manifest."""
    entries = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for client in clients:
            for mid, (title, band) in sorted(store.active(client).items()):
                rec = store.record(client, mid); ver = store._active_version(rec)
                files = {}
                for name, img in (("title.png", title), ("band.png", band)):
                    ok, buf = cv2.imencode(".png", img)
                    z.writestr(f"calibrations/{client}/{mid}/{name}", buf.tobytes())
                    files[name] = hashlib.sha256(buf.tobytes()).hexdigest()
                e = catalog.maps.get(mid) or {}
                geo = ({"json_sha256": _fsha(catalog.root / e["json"]), "png_sha256": _fsha(catalog.root / e["png"])}
                       if catalog.has(mid) else None)
                entries.append(dict(client=client, map_id=mid, name=catalog.label(mid), version=ver["v"], record=ver,
                                    files=files, geometry=geo))
        man = dict(format=FORMAT, version=VERSION, created=time.strftime("%Y-%m-%d %H:%M:%S"), entries=entries)
        raw = json.dumps(man, indent=1).encode()
        z.writestr("manifest.json", raw); z.writestr("manifest.sha256", hashlib.sha256(raw).hexdigest())
    return man


class Check:
    def __init__(self):
        self.errors = []; self.entries = []          # entries: dicts with "plan" ACTIVE / PENDING / SKIP + "why"

    @property
    def ok(self):
        return not self.errors


def check(path, store, catalog):
    """Validate a backup and plan the restore (nothing is written)."""
    c = Check()
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        c.errors.append(f"not a readable backup archive: {e}"); return c, None
    with z:
        names = z.namelist(); infos = z.infolist()
        if len(names) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
            c.errors.append("archive too large"); return c, None
        unsafe = [n for n in names if n not in ("manifest.json", "manifest.sha256") and not MEMBER.match(n)]
        unsafe += [n for n in names if n.startswith(("/", "\\")) or ".." in PurePosixPath(n).parts or ":" in n or "\\" in n]
        if unsafe:
            c.errors.append(f"unsafe or unexpected paths in the archive: {sorted(set(unsafe))[:5]}"); return c, None
        try:
            raw = z.read("manifest.json"); sig = z.read("manifest.sha256").decode().strip()
            if hashlib.sha256(raw).hexdigest() != sig:
                c.errors.append("manifest checksum mismatch (backup corrupted or edited)"); return c, None
            man = json.loads(raw)
        except (KeyError, ValueError, UnicodeDecodeError, zipfile.BadZipFile) as e:
            c.errors.append(f"manifest missing or unreadable: {e}"); return c, None
        if man.get("format") != FORMAT or man.get("version") != VERSION:
            c.errors.append(f"incompatible backup format {man.get('format')!r} version {man.get('version')!r}"); return c, None
        blobs = {}
        for e in man.get("entries", []):
            client, mid = e.get("client"), norm_id(e.get("map_id"))
            if client not in CLIENTS or mid is None or mid != e.get("map_id"):
                c.errors.append(f"incompatible entry: client {client!r}, map id {e.get('map_id')!r}"); continue
            for fname in ("title.png", "band.png"):
                member = f"calibrations/{client}/{mid}/{fname}"
                try:
                    data = z.read(member)
                except (KeyError, zipfile.BadZipFile, OSError) as ex:
                    c.errors.append(f"{client}/{mid}: {fname} missing or damaged ({ex})"); continue
                if hashlib.sha256(data).hexdigest() != (e.get("files") or {}).get(fname):
                    c.errors.append(f"{client}/{mid}: {fname} checksum mismatch (corrupted)"); continue
                img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    c.errors.append(f"{client}/{mid}: {fname} is not a readable image"); continue
                blobs[(client, mid, fname)] = img
    if not c.ok:
        return c, None
    for e in man["entries"]:
        client, mid = e["client"], e["map_id"]
        title, band = blobs[(client, mid, "title.png")], blobs[(client, mid, "band.png")]
        p = dict(client=client, map_id=mid, name=catalog.label(mid), title=title, band=band, entry=e)
        c.entries.append(p)
        act = store.active(client).get(mid)
        if act is not None:
            same = _sha(act[0]) == _sha(title)
            p.update(plan="SKIP", why="already present" if same else
                     "CONFLICT: a different confirmed calibration exists locally - not overwritten"); continue
        if not catalog.has(mid):
            p.update(plan="SKIP", why="no local geometry for this map - import its JSON + PNG first"); continue
        le = catalog.maps[mid]
        same_geo = bool(e.get("geometry")) and e["geometry"].get("json_sha256") == _fsha(catalog.root / le["json"]) \
            and e["geometry"].get("png_sha256") == _fsha(catalog.root / le["png"])
        unique, why = _unique(store, catalog, client, mid, title, band)
        if same_geo and unique:
            p.update(plan="ACTIVE", why="geometry identical, title unique among local titles")
        else:
            p.update(plan="PENDING", why="needs local re-verification: " + ("; ".join(
                ([] if same_geo else ["local geometry differs from the backed-up one"]) + ([] if unique else [why]))))
    return c, man


def _unique(store, catalog, client, mid, title, band):
    """The calibration's identity rules on the backed-up evidence: unique on its own band against every other local
    title of the client, and not accepted on any other titled map's reference band."""
    refs = store.references(catalog, client, exclude=mid)
    st, got, why = TC.decide(TC.observe(band, [(mid, title)] + [(m, t) for m, (t, _) in refs.items()],
                                        (0, 0, band.shape[1], band.shape[0])))
    if (st, got) != ("MATCH", mid):
        return False, f"on its own title band title_check says {st} {got or ''} ({why})"
    for m, (_, b) in refs.items():
        if b is None:
            return False, f"no reference band for local titled map {m}"
        if TC.decide(TC.observe(b, [(mid, title)], (0, 0, b.shape[1], b.shape[0])))[0] == "MATCH":
            return False, f"also accepted on the title band of {catalog.label(m)} ({m})"
    return True, ""


def restore(path, store, catalog):
    """check() then write. Returns (Check, written [(client, id, state)]). Rolls back on any failure."""
    c, _ = check(path, store, catalog)
    written = []
    if not c.ok:
        return c, written
    saved = {}                                                   # record.json before this run (for the rollback)
    try:
        for p in c.entries:
            if p["plan"] == "SKIP":
                continue
            client, mid = p["client"], p["map_id"]
            d = store._dir(client, mid); rp = d / "record.json"
            if (client, mid) not in saved:
                saved[(client, mid)] = (rp.read_bytes() if rp.exists() else None, d.exists())
            rec = store.record(client, mid) or {"map_id": mid, "client": client, "versions": []}
            n = max([v["v"] for v in rec["versions"]], default=0) + 1
            vd = d / f"v{n}"; vd.mkdir(parents=True, exist_ok=False)
            _write_png(vd / "title.png", p["title"]); _write_png(vd / "band.png", p["band"])
            meta = {k: v for k, v in (p["entry"].get("record") or {}).items()
                    if k in ("created", "source", "title_rect", "minimap_rect", "checks")}
            now = store.clock()
            rec["versions"].append(dict(meta, v=n, state="confirmed" if p["plan"] == "ACTIVE" else "pending",
                                        updated=now, restored=dict(at=now, file=str(path), why=p["why"]),
                                        title_sha=_sha(p["title"]), band_sha=_sha(p["band"]), reasons=[]))
            store._save(client, mid, rec); written.append((client, mid, rec["versions"][-1]["state"]))
    except Exception as e:
        for (client, mid), (raw, existed) in saved.items():
            d = store._dir(client, mid)
            if not existed:
                shutil.rmtree(d, ignore_errors=True)
            else:
                if raw is not None:
                    _write_atomic(d / "record.json", raw)
                for vd in d.glob("v*"):
                    if not any(v.get("v") == int(vd.name[1:]) for v in json.loads(raw or b'{"versions": []}')["versions"]):
                        shutil.rmtree(vd, ignore_errors=True)
        c.errors.append(f"restore failed and was rolled back: {e}"); written = []
    return c, written
