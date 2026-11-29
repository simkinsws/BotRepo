"""Self-service MAP-TITLE CALIBRATION store + validation (display only; Cosmic lab now, any client by data).

A user calibration adds minimap-title evidence for one map id and one client, so the passive geometry layer can
identify that map (through the unchanged msbot.title_check) - no map-specific code, no map profile, no offsets, no
catalog editing. Nothing here is read by recognition, the farm loop, movement, the map guard or any safety check.

Store (local, separate from the built-in evidence geometry_catalog/titles/, gitignored data folder):
  <root>/<client>/<map id>/record.json          versions: state, checks, reasons, file hashes, times
  <root>/<client>/<map id>/v<N>/title.png|band.png   lossless title crop + the title band it was cut from
Version states: pending (static checks passed, not active) -> confirmed (ACTIVE) | rejected; confirmed -> recalibrated
(replaced by a newer confirmed version) | deleted. Exactly one version can be active: the newest confirmed one. A
failed replacement never touches the active version. A corrupt record or a file whose hash does not match makes that
calibration inactive (reported), never an error in the app.

Validation (existing thresholds only: TITLE_MIN, TITLE_WHITE, TITLE_MIN_PX, FLOOR_OK, CORR_OK):
  static (validate): valid catalog geometry; lossless source; minimap located; title crop inside the title band;
  complete crop (letters, no text cut at an edge); full brightness; self-match through title_check; ambiguity in
  BOTH directions against every other titled map of the client (their titles on this band, this title on their
  reference bands); geometry alignment (registration + floor-on-edge).
  live (confirm): >= 2 lossless frames over >= CHECK_S, every frame identified as this map (unique, title_check) with
  the geometry aligned, AND the user's explicit confirmation. Self-match or alignment alone is never enough."""
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np


from . import geometry as G
from . import maplib as M
from . import title_check as TC
from .map_names import norm_id

MIN_LETTER_COLS = 8          # a title crop needs at least this many letter columns (a few characters)
LOSSLESS = ("live", "png", "bmp")
STATES = ("pending", "confirmed", "rejected", "recalibrated", "deleted")


def default_root():
    return M.user_data_dir() / "map_titles"


def band_image(frame, rect):
    x1, y1, x2, y2 = TC.title_roi(rect, frame.shape)
    return frame[y1:y2, x1:x2].copy()


def tighten_title_rect(frame, rough):
    """Tighten a ROUGH user rectangle around the map-name line to the white text inside it (+1 px), like the name-tag
    cut-out of the calibration dialog. Window-border columns (white over the whole height) are left out. None if there
    is no text. The user's choice is still checked by validate() (completeness, location, ...)."""
    x1, y1, x2, y2 = (int(v) for v in rough)
    x1, y1 = max(0, x1), max(0, y1); x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    white = frame[y1:y2, x1:x2].min(axis=2) >= M.TITLE_WHITE
    h = white.shape[0]
    cols = white.sum(axis=0); border = cols >= h - 1
    white[:, border] = False
    ys, xs = np.flatnonzero(white.any(axis=1)), np.flatnonzero(white.any(axis=0))
    if len(xs) < MIN_LETTER_COLS or not len(ys):
        return None
    return (x1 + int(xs[0]) - 1, y1 + int(ys[0]) - 1, x1 + int(xs[-1]) + 2, y1 + int(ys[-1]) + 2)

def _sha(img):
    ok, buf = cv2.imencode(".png", img)
    return hashlib.sha256(buf.tobytes()).hexdigest() if ok else None


def _write_atomic(path, data):
    path = Path(path); tmp = path.with_suffix(path.suffix + ".tmp")
    if isinstance(data, (bytes, bytearray)):
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def _write_png(path, img):
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise OSError(f"cannot encode {path}")
    _write_atomic(path, buf.tobytes())


@dataclass
class Result:
    ok: bool
    checks: dict = field(default_factory=dict)      # name -> (passed, detail)
    reasons: list = field(default_factory=list)

    def add(self, name, passed, detail="", ok_detail=None):
        """detail: why it FAILED; ok_detail: what was found when it passed (default: detail)."""
        self.checks[name] = (bool(passed), detail if not passed or ok_detail is None else ok_detail)
        if not passed:
            self.reasons.append(f"{name}: {detail}"); self.ok = False
        return passed


class MapTitleStore:
    def __init__(self, root=None, clock=time.time):
        self.root = Path(root) if root else default_root(); self.clock = clock
        self.problems = []                          # corrupt records / files found while reading (reported, ignored)

    # ---- persistence -----------------------------------------------------------------------------------------
    def _dir(self, client, mid):
        return self.root / client / mid

    def record(self, client, mid):
        p = self._dir(client, mid) / "record.json"
        if not p.exists():
            return {"map_id": mid, "client": client, "versions": []}
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(r.get("versions"), list):
                raise ValueError("no version list")
            return r
        except (OSError, ValueError) as e:
            self.problems.append(f"{client}/{mid}: record unreadable ({e}) - calibration inactive")
            return None

    def _save(self, client, mid, rec):
        d = self._dir(client, mid); d.mkdir(parents=True, exist_ok=True)
        _write_atomic(d / "record.json", json.dumps(rec, indent=1))

    def map_ids(self, client):
        d = self.root / client
        return sorted(p.name for p in d.iterdir() if p.is_dir() and norm_id(p.name) == p.name) if d.exists() else []

    def status(self, client, mid):
        """'none' | 'corrupt' | state of the newest version, plus whether a confirmed version is active."""
        rec = self.record(client, mid)
        if rec is None:
            return dict(state="corrupt", active=None)
        if not rec["versions"]:
            return dict(state="none", active=None)
        act = self._active_version(rec)
        return dict(state=rec["versions"][-1]["state"], active=act["v"] if act else None)

    @staticmethod
    def _active_version(rec):
        conf = [v for v in rec["versions"] if v["state"] == "confirmed"]
        return conf[-1] if conf else None

    def _load_version(self, client, mid, ver):
        d = self._dir(client, mid) / f"v{ver['v']}"
        t, b = cv2.imread(str(d / "title.png")), cv2.imread(str(d / "band.png"))
        if t is None or b is None or _sha(t) != ver.get("title_sha") or _sha(b) != ver.get("band_sha"):
            self.problems.append(f"{d}: image missing, unreadable or changed - calibration inactive")
            return None
        return t, b

    def active(self, client):
        """{map id: (title, band)} of every CONFIRMED (active) calibration of the client whose files are intact."""
        out = {}
        for mid in self.map_ids(client):
            rec = self.record(client, mid)
            ver = self._active_version(rec) if rec else None
            if ver:
                got = self._load_version(client, mid, ver)
                if got:
                    out[mid] = got
        return out

    # ---- validation ------------------------------------------------------------------------------------------
    def references(self, catalog, client, exclude=None):
        """Every OTHER titled map of the client: {id: (title, band or None)} - built-in evidence (+ its reference
        band) overridden by an active user calibration of the same id."""
        refs = {}
        for mid in catalog.title_ids(client):
            refs[mid] = (catalog.builtin_title(client, mid), catalog.title_band(client, mid))
        refs.update(self.active(client))
        refs.pop(exclude, None)
        return refs

    def validate(self, catalog, client, map_id, frame, minimap_rect, title_rect, source="live"):
        """Static checks of one calibration attempt. Result.ok only if every check passed."""
        r = Result(True); mid = norm_id(map_id)
        if not r.add("map id", mid is not None, f"{map_id!r} is not a map id", f"{mid}"):
            return r
        has_geo = catalog.has(mid)                 # maps WITHOUT geometry: title only, the alignment check is skipped
        if not r.add("geometry", has_geo or mid in catalog.names(), f"unknown map {mid}",
                     f"valid JSON + PNG for {catalog.label(mid)}" if has_geo else
                     f"{catalog.label(mid)}: no geometry - title only (alignment not checked)"):
            return r
        r.add("lossless source", str(source).lower() in LOSSLESS, f"source {source!r} is not lossless (JPEG not allowed)",
              f"{source}")
        if not r.add("minimap", minimap_rect is not None and frame is not None, "minimap not located",
                     f"located at {minimap_rect}"):
            return r
        band = TC.title_roi(minimap_rect, frame.shape)
        x1, y1, x2, y2 = (int(v) for v in title_rect)
        inside = band[0] <= x1 < x2 <= band[2] and band[1] <= y1 < y2 <= band[3]
        if not r.add("location", inside, f"title rect {title_rect} not inside the title band {band} above the minimap",
                     f"title rect {tuple(int(v) for v in title_rect)} inside the title band"):
            return r
        crop = frame[y1:y2, x1:x2].copy()
        r.add("completeness", *self._complete(crop))
        obs = TC.observe(frame, [(mid, crop)], band)[0]
        r.add("brightness", obs.bright, f"letters peak {obs.peak} < {M.TITLE_WHITE} (fade / dimmed / not text)",
              f"letters peak {obs.peak} (full brightness)")
        refs = self.references(catalog, client, exclude=mid)
        st, got, why = TC.decide(TC.observe(frame, [(mid, crop)] + [(m, t) for m, (t, _) in refs.items()], band))
        r.add("self-match and screen ambiguity", (st, got) == ("MATCH", mid),
              f"on this screen title_check says {st} {got or ''} ({why})",
              f"unique MATCH among {len(refs) + 1} titles of {client} ({why})")
        missing = [m for m, (_, b) in refs.items() if b is None]
        r.add("reference bands", not missing, f"no reference band for titled map(s) {missing}",
              f"{len(refs)} other titled map(s) of {client}")
        clash = []
        for m, (t, b) in refs.items():
            if b is None:
                continue
            o = TC.observe(b, [(mid, crop)], (0, 0, b.shape[1], b.shape[0]))
            if TC.decide(o)[0] == "MATCH":
                clash.append(f"{catalog.label(m)} ({m})")
        r.add("reverse ambiguity", not clash, f"this title is also accepted on the screen of {clash}",
              f"not accepted on the screen of any of the {len(refs)} other titled map(s)")
        if has_geo:
            r.add("geometry alignment", *self._aligned(catalog, mid, frame, minimap_rect)[:2])
        r.crop, r.band, r.map_id = crop, band_image(frame, minimap_rect), mid
        return r

    @staticmethod
    def _complete(crop):
        h, w = crop.shape[:2]
        if h < 6 or w < 2 * MIN_LETTER_COLS:
            return False, f"crop {w}x{h} too small"
        white = crop.min(axis=2) >= M.TITLE_WHITE; cols = white.sum(axis=0)
        border = cols >= h - 1                                         # window border column, not text
        letters = int(((cols >= M.TITLE_MIN_PX) & ~border).sum())
        if letters < MIN_LETTER_COLS:
            return False, f"only {letters} letter columns (needs {MIN_LETTER_COLS}): no / too little title text"
        inner = white[:, ~border]
        cut = [n for n, v in (("left", cols[0] and not border[0]), ("right", cols[-1] and not border[-1]),
                               ("top", inner[0].any()), ("bottom", inner[-1].any())) if v]
        return (not cut), (f"text cut at the {', '.join(cut)} edge" if cut else f"{letters} letter columns")

    @staticmethod
    def alignment(catalog, mid, frame, rect, offset=None):
        """(ok, detail, (dx, dy)) of the map's geometry on the minimap rect (registration + floor-on-edge)."""
        return MapTitleStore._aligned(catalog, mid, frame, rect, offset)

    @staticmethod
    def _aligned(catalog, mid, frame, rect, offset=None):
        x1, y1, x2, y2 = (int(v) for v in rect)
        crop = frame[y1:y2, x1:x2]; geo = catalog.geometry(mid)
        if offset is None:
            c, dx, dy = G.register(crop, geo)
        else:
            c, (dx, dy) = 1.0, offset
        fe = G.floor_on_edge(crop, geo, dx, dy)
        ok = fe >= G.FLOOR_OK and c >= G.CORR_OK
        return ok, f"offset {dx:+d},{dy:+d} floor-on-edge {fe:.2f} corr {c:.2f}", (dx, dy)

    # ---- state changes ---------------------------------------------------------------------------------------
    def submit(self, catalog, client, map_id, frame, minimap_rect, title_rect, source="live"):
        """Validate and record an attempt: PENDING (not active) if every check passed, else REJECTED. The active
        calibration (if any) is never touched here. Returns (Result, version number or None)."""
        r = self.validate(catalog, client, map_id, frame, minimap_rect, title_rect, source)
        mid = norm_id(map_id)
        if mid is None:
            return r, None
        rec = self.record(client, mid)
        if rec is None:                                     # corrupt record: start a fresh one, keep the broken file
            d = self._dir(client, mid); bad = d / "record.json"
            os.replace(bad, d / f"record.corrupt.{int(self.clock())}.json")
            rec = {"map_id": mid, "client": client, "versions": []}
        n = max([v["v"] for v in rec["versions"]], default=0) + 1
        ver = dict(v=n, state="pending" if r.ok else "rejected", created=self.clock(), updated=self.clock(),
                   source=source, title_rect=[int(v) for v in title_rect], minimap_rect=[int(v) for v in minimap_rect or (0, 0, 0, 0)],
                   checks={k: [p, d] for k, (p, d) in r.checks.items()}, reasons=list(r.reasons))
        for v in rec["versions"]:                           # an older unconfirmed attempt is superseded
            if v["state"] == "pending":
                v["state"] = "rejected"; v["reasons"] = v.get("reasons", []) + ["superseded by a newer attempt"]
        if r.ok:
            vd = self._dir(client, mid) / f"v{n}"; vd.mkdir(parents=True, exist_ok=True)
            _write_png(vd / "title.png", r.crop); _write_png(vd / "band.png", r.band)
            ver.update(title_sha=_sha(r.crop), band_sha=_sha(r.band))
        rec["versions"].append(ver); self._save(client, mid, rec)
        return r, n

    def confirm(self, catalog, client, map_id, version, live, user_confirmed):
        """Live confirmation of a PENDING version. live: [(t, frame, minimap rect)] lossless frames. Activates the
        version only if every frame identifies this map uniquely with aligned geometry, the frames span >= CHECK_S,
        and the user confirmed the lines. On failure the version is REJECTED and the active one stays."""
        mid = norm_id(map_id); rec = self.record(client, mid)
        ver = next((v for v in rec["versions"] if v["v"] == version), None) if rec else None
        r = Result(True)
        if not r.add("pending", ver is not None and ver["state"] == "pending", "no pending calibration with this version"):
            return r
        got = self._load_version(client, mid, ver)
        if r.add("files", got is not None, "calibration files missing or changed"):
            title = got[0]
            refs = self.references(catalog, client, exclude=mid)
            titles = [(mid, title)] + [(m, t) for m, (t, _) in refs.items()]
            frames = [f for f in live if f[1] is not None and f[2] is not None]
            span = (frames[-1][0] - frames[0][0]) if len(frames) >= 2 else 0.0
            r.add("live frames", len(frames) >= 2 and span >= TC.CHECK_S,
                  f"{len(frames)} usable frames over {span:.2f} s (needs >= 2 over >= {TC.CHECK_S} s)")
            offset = None; bad = []
            for t, frame, rect in frames:
                st, m, why = TC.decide(TC.observe(frame, titles, TC.title_roi(rect, frame.shape)))
                ok, detail, off = (self._aligned(catalog, mid, frame, rect, offset) if catalog.has(mid)
                                   else (True, "no geometry (title only)", None))
                offset = offset or (off if ok else None)
                if (st, m) != ("MATCH", mid) or not ok:
                    bad.append(f"t={t:.2f}: title {st} {m or ''} / {detail}")
            r.add("live identity and alignment", not bad and bool(frames), "; ".join(bad[:3]) or "no frames")
            r.add("user confirmation", bool(user_confirmed), "the user did not confirm that the lines sit on the platforms")
        now = self.clock()
        if r.ok:
            for v in rec["versions"]:
                if v["state"] == "confirmed":
                    v["state"] = "recalibrated"; v["updated"] = now
            ver["state"] = "confirmed"
        else:
            ver["state"] = "rejected"; ver["reasons"] = ver.get("reasons", []) + r.reasons
        ver["updated"] = now; ver["live_checks"] = {k: [p, d] for k, (p, d) in r.checks.items()}
        self._save(client, mid, rec)
        return r

    def delete(self, client, map_id):
        """Deactivate every pending / confirmed version of the map (files kept for the record)."""
        mid = norm_id(map_id); rec = self.record(client, mid)
        if not rec or not rec["versions"]:
            return False
        for v in rec["versions"]:
            if v["state"] in ("pending", "confirmed"):
                v["state"] = "deleted"; v["updated"] = self.clock()
        self._save(client, mid, rec)
        return True
