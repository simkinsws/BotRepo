"""PASSIVE static map geometry layer (D49, Cosmic lab only, DISPLAY ONLY).

Draws the authorized static geometry (floors = foothold segments, ropes) of a CONFIRMED map on the debug overlay's
minimap. Nothing here is read by perception, the planner, the farm loop, the walking edges or any safety check.

Validated D45/D49 components (sprite_check/map_geometry_research): JSON parsing, platform grouping, edge-map
registration over the OVERLAP only (a minimap window that clips the map still registers) and the geometric check
"share of floor points on a platform top edge". There are NO per-map offsets: the offset of the geometry inside the
locked minimap rectangle is always measured.

D50: the geometry comes from the generic catalog (msbot.geometry_catalog; key = map id from the file name) and the
map identity from msbot.title_check - no map pack is involved.

Life cycle (GeometryLayer.update, called by the UI thread for each new frame while the toggle is on):
  * map not identified / no geometry for the map / minimap not found -> UNAVAILABLE, nothing drawn
  * map or minimap rectangle size changed                              -> REGISTERING (background thread, once per
    map + layout), nothing drawn until registration is confirmed; a (map, layout) measured before reuses its offset
    only after the floor-on-edge re-check passed
  * confirmed registration                                             -> OK, geometry drawn
  * periodic cheap re-check (VERIFY_S) fails, or registration fails     -> UNCERTAIN, hidden at once, re-registered
    after RETRY_S."""
import functools
import json
import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("msbot.geometry")
KNOWN_MAX = 32           # bounded cache of measured offsets per (map, minimap layout); always re-verified before use
FLOOR_OK = 0.80          # floor points on a platform top edge (validated correct registrations: 0.86-0.96; wrong map 0.21)
CORR_OK = 0.30           # edge correlation of the registration (second criterion)
VERIFY_S = 0.5           # cheap re-check period while OK
RETRY_S = 3.0            # re-registration back-off after a failure
DX, DY, MIN_OVERLAP = range(-45, 50), range(-50, 40), 0.55
REGIONS = 3              # register(regions=True): distinct coarse regions listed (= the coarse candidates refined)


def _read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


@functools.lru_cache(maxsize=32)
def load_files(json_path, png_path, gid=None):
    """Cached (LRU, 32 maps) static geometry of one map: json, png, edge map of the png, platforms (chained segments).
    Paths come from the geometry catalog (msbot.geometry_catalog) - no map-specific code."""
    gid = gid or Path(json_path).stem
    j = _read_json(json_path); png = cv2.imread(str(png_path))
    if png is None or "floors" not in j or "ropes" not in j:
        raise ValueError(f"geometry {gid}: missing image or floors/ropes")
    segs = [tuple(map(float, s)) for s in j["floors"]]
    parent = list(range(len(segs)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    ends = [((s[0], s[1]), (s[2], s[3])) for s in segs]
    for a in range(len(segs)):
        for b in range(a + 1, len(segs)):
            if any(abs(p[0] - q[0]) <= 0.6 and abs(p[1] - q[1]) <= 0.6 for p in ends[a] for q in ends[b]):
                parent[find(a)] = find(b)
    groups = {}
    for i in range(len(segs)):
        groups.setdefault(find(i), []).append(i)
    pts = []
    for x1, y1, x2, y2 in segs:                                     # sample points for the floor check (1 px apart)
        for u in np.linspace(0, 1, max(2, int(abs(x2 - x1)) + 1)):
            pts.append((x1 + u * (x2 - x1), y1 + u * (y2 - y1)))
    return dict(id=gid, w=j.get("w"), h=j.get("h"), floors=segs, ropes=[tuple(map(float, r)) for r in j["ropes"]],
                platforms=list(groups.values()), edges=_edges(png), points=np.array(pts, np.float32), art=png)


def _edges(img):
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32), (3, 3), 0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))


def _corr(A, T, dx, dy):
    """edge correlation of one offset over the overlap, or None when the overlap is too small."""
    H, W = A.shape; h, w = T.shape
    ay1, ay2 = max(0, dy), min(H, dy + h)
    ax1, ax2 = max(0, dx), min(W, dx + w)
    if ay2 - ay1 < MIN_OVERLAP * h or ax2 - ax1 < MIN_OVERLAP * w:
        return None
    a = A[ay1:ay2, ax1:ax2]; t = T[ay1 - dy:ay2 - dy, ax1 - dx:ax2 - dx]
    a = a - a.mean(); t = t - t.mean(); d = np.sqrt((a * a).sum() * (t * t).sum())
    return float((a * t).sum() / d) if d > 0 else -1.0


def search_range(crop_shape, geo, pad=8):
    """offsets to search: the fixed DX / DY ranges, widened when the minimap shows only part of a larger map (scrolled
    or clipped window) - derived from the two sizes, never narrower than before, no map-specific value."""
    H, W = crop_shape[:2]; h, w = geo["edges"].shape
    lo_x, hi_x = min(0, W - w) - pad, max(0, W - w) + pad
    lo_y, hi_y = min(0, H - h) - pad, max(0, H - h) + pad
    return range(min(DX.start, lo_x), max(DX.stop, hi_x + 1)), range(min(DY.start, lo_y), max(DY.stop, hi_y + 1))


def art_corr(crop, geo, dx, dy):
    """colour correlation only where the map image has art (its background is black, the live minimap has a
    background and window texture). Sensitive to x, unlike the floor check. None when too little overlaps."""
    A = crop.astype(np.float32); T = geo["art"].astype(np.float32); H, W = A.shape[:2]; h, w = T.shape[:2]
    ay1, ay2 = max(0, dy), min(H, dy + h); ax1, ax2 = max(0, dx), min(W, dx + w)
    if ay2 <= ay1 or ax2 <= ax1:
        return None
    a = A[ay1:ay2, ax1:ax2].reshape(-1, 3); t = T[ay1 - dy:ay2 - dy, ax1 - dx:ax2 - dx].reshape(-1, 3)
    m = t.sum(axis=1) > 0
    if m.sum() < 50:
        return None
    a = a[m] - a[m].mean(0); t = t[m] - t[m].mean(0); d = np.sqrt((a * a).sum() * (t * t).sum())
    return float((a * t).sum() / d) if d > 0 else None


def register(crop, geo, dxs=None, dys=None, step=1, art_x=0, sized=False, regions=False):
    """(corr, dx, dy): geometry origin relative to the minimap crop. Correlation over the overlap only.
    Defaults = the original exhaustive search over DX x DY. Options (Smart Patrol RegistrationOffset):
      dxs / dys  offsets to search (e.g. search_range(), or a small window around the last offset while scrolling);
      step > 1   coarse grid first, then every offset within +-step of the 3 best coarse candidates;
      art_x > 0  choose x within +-art_x of the edge result by art_corr (the edge correlation is nearly flat in x);
      sized      search search_range(crop, geo) instead of DX x DY (scrolled / clipped minimap windows);
      regions    (step > 1 only) return a LIST: first the unchanged result above, then, as (corr, dx, dy) BEFORE any
                 art_x step, the best fine offset of each of the REGIONS best coarse regions. A region is a coarse
                 candidate whose +-step neighbourhood does not overlap a better one's (several neighbouring grid points of
                 one position fill one slot only); the unchanged result's own point and repeated offsets are left out.
                 The edge correlation alone can tie between two map positions (MS1 spawn: 0.1769 vs 0.1766,
                 REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md); the caller can then confirm each region by the map art
                 (art_x_peak, then its own confirmation) - only when it needs to, as the art costs ~1.3 ms per offset.
    Without `regions` the result is exactly the single (corr, dx, dy) above (display overlay, map titles unchanged)."""
    A, T = _edges(crop), geo["edges"]
    if sized:
        dxs, dys = search_range(crop.shape, geo)
    dxs = DX if dxs is None else dxs; dys = DY if dys is None else dys
    coarse = []
    if step > 1:
        coarse = [(c, dx, dy) for dy in dys[::step] for dx in dxs[::step] if (c := _corr(A, T, dx, dy)) is not None]
        top = sorted(coarse, reverse=True)[:3]
        cand = {(dx + i, dy + j) for _, dx, dy in top for i in range(-step, step + 1) for j in range(-step, step + 1)}
        grid = sorted(((dx, dy) for dx, dy in cand if dx in dxs and dy in dys), key=lambda o: (o[1], o[0]))
    else:
        grid = [(dx, dy) for dy in dys for dx in dxs]
    scored = [(dx, dy, c) for dx, dy in grid if (c := _corr(A, T, dx, dy)) is not None]   # (dy, dx) order

    def first_max(pts):
        best = (-2.0, 0, 0)
        for dx, dy, c in pts:
            if c > best[0]:                                            # first maximum in (dy, dx) order wins
                best = (c, dx, dy)
        return best

    def refine_x(best):
        if art_x and best[0] > -2.0:
            _, dx0, dy = best
            scores = {dx: s for dx in range(dx0 - art_x, dx0 + art_x + 1)
                      if (s := art_corr(crop, geo, dx, dy)) is not None}
            if scores:
                dx = max(scores, key=scores.get)
                c = _corr(A, T, dx, dy)
                best = (c if c is not None else best[0], dx, dy)
        return best

    raw = first_max(scored)
    best = refine_x(raw)
    if not regions:
        return best
    out, picked = [best], []
    for c0 in sorted(coarse, reverse=True):
        if len(picked) == REGIONS:
            break
        if all(abs(c0[1] - p[1]) > 2 * step or abs(c0[2] - p[2]) > 2 * step for p in picked):
            picked.append(c0)
    seen = {raw[1:], best[1:]}
    for _, cx, cy in picked:
        pts = [(dx, dy) for dy in range(cy - step, cy + step + 1) for dx in range(cx - step, cx + step + 1)
               if dx in dxs and dy in dys]
        rb = first_max([(dx, dy, c) for dx, dy in pts if (c := _corr(A, T, dx, dy)) is not None])
        if rb[0] > -2.0 and rb[1:] not in seen:
            seen.add(rb[1:]); out.append(rb)
    return out


def art_corr_map(crop, geo, dxs, dys):
    """art_corr for EVERY (dx, dy) in dys x dxs at once -> float64 array [len(dys), len(dxs)], NaN where art_corr
    returns None (fewer than 50 art pixels overlap, or no variance). The same masked per-channel Pearson formula,
    computed from FFT cross-correlations of the crop (and its square) with the art mask and the art (verified against
    art_corr to ~1e-7). Offsets without any overlap are NaN, as art_corr's None. The crop-independent terms are cached
    in geo for the LATEST crop shape only (bounded; the minimap rectangle lock keeps one shape per map)."""
    H, W = crop.shape[:2]; h, w = geo["art"].shape[:2]; Ny, Nx = H + h - 1, W + w - 1
    F = lambda x: np.fft.rfft2(x, (Ny, Nx))
    I = lambda x: np.fft.irfft2(x, (Ny, Nx))
    cached = geo.get("_art_map")
    if cached is None or cached[0] != (H, W):
        M = (geo["art"].astype(np.int32).sum(axis=2) > 0).astype(np.float64)
        t = geo["art"].astype(np.float64); t = (t - t[M > 0].mean(0)) * M[..., None]   # Pearson is shift-invariant
        fV = F(np.ones((H, W))); fM = np.conj(F(M)); ft = [np.conj(F(t[..., c])) for c in range(3)]
        n = I(fV * fM); St = [I(fV * f) for f in ft]
        with np.errstate(divide="ignore", invalid="ignore"):
            vt = I(fV * np.conj(F((t ** 2).sum(axis=2)))) - sum(s ** 2 for s in St) / n
        cached = geo["_art_map"] = ((H, W), (fM, ft, n, St, vt))
    fM, ft, n, St, vt = cached[1]
    a = crop.astype(np.float64); a = a - a.reshape(-1, 3).mean(0)
    fa = [F(a[..., c]) for c in range(3)]
    Sa = [I(f * fM) for f in fa]
    Sat = I(sum(f * g for f, g in zip(fa, ft)))
    Saa = I(F((a ** 2).sum(axis=2)) * fM)
    with np.errstate(divide="ignore", invalid="ignore"):
        num = Sat - sum(x * y for x, y in zip(Sa, St)) / n
        va = Saa - sum(x ** 2 for x in Sa) / n
        r = num / np.sqrt(va * vt)
    r[(n < 49.5) | ~(va * vt > 0)] = np.nan
    out = r[np.ix_([d % Ny for d in dys], [d % Nx for d in dxs])]
    oy = np.array([-(h - 1) <= d <= H - 1 for d in dys]); ox = np.array([-(w - 1) <= d <= W - 1 for d in dxs])
    out[~(oy[:, None] & ox[None, :])] = np.nan                       # no overlap at all (the FFT index would wrap)
    return out


def art_candidates(crop, geo, n=REGIONS, step=2):
    """[(art_corr, dx, dy), ...]: the n best DISTINCT art-correlation peaks over search_range(crop, geo), with the edge
    search's overlap rule (MIN_OVERLAP of the map in both axes; no new value). Distinct as in register(regions=True):
    a peak within +-2*step of a better one in both axes is left out. A coarse stage that does not depend on the edge
    correlation, which is not discriminative on some translucent minimaps (MS1: the true region ranked 13th-34th on the
    edge grid while the art peaked there at 0.83-0.89; REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md)."""
    dxs, dys = search_range(crop.shape, geo); H, W = crop.shape[:2]; h, w = geo["edges"].shape
    R = art_corr_map(crop, geo, dxs, dys)
    oy = np.array([min(H, dy + h) - max(0, dy) >= MIN_OVERLAP * h for dy in dys])
    ox = np.array([min(W, dx + w) - max(0, dx) >= MIN_OVERLAP * w for dx in dxs])
    R = np.where(oy[:, None] & ox[None, :], R, np.nan)
    out = []
    for i in np.argsort(np.nan_to_num(R, nan=-np.inf).ravel(), kind="stable")[::-1]:
        v = R.flat[i]
        if len(out) == n or not np.isfinite(v):
            break
        dx, dy = dxs[i % len(dxs)], dys[i // len(dxs)]
        if all(abs(dx - o[1]) > 2 * step or abs(dy - o[2]) > 2 * step for o in out):
            out.append((float(v), dx, dy))
    return out


def art_x_peak(crop, geo, dx0, dy, r):
    """the x within +-r of dx0 with the highest art_corr at dy (register's art_x step for one offset); dx0 when no
    offset overlaps enough art."""
    scores = {dx: s for dx in range(dx0 - r, dx0 + r + 1) if (s := art_corr(crop, geo, dx, dy)) is not None}
    return max(scores, key=scores.get) if scores else dx0


def floor_on_edge(crop, geo, dx, dy):
    """Share of the geometry's floor points (inside the crop) that lie on a platform top edge (vectorised)."""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32); gy = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))
    thr = np.percentile(gy, 85); H, W = g.shape
    P = np.rint(geo["points"] + (dx, dy)).astype(int)
    P = P[(P[:, 0] >= 1) & (P[:, 0] < W - 1) & (P[:, 1] >= 1) & (P[:, 1] < H - 2)]
    if len(P) == 0:
        return 0.0
    near = np.maximum(np.maximum(gy[P[:, 1] - 1, P[:, 0]], gy[P[:, 1], P[:, 0]]), gy[P[:, 1] + 1, P[:, 0]])
    return float((near >= thr).mean())


def draw_geometry(floors, ropes, rect, dx, dy):
    """The minimap drawing of map geometry at the registration offset (dx, dy) inside the minimap rect (x1, y1, x2, y2)
    in frame pixels: dict(floors=[(x1, y1, x2, y2)], ropes=[(x, top, x, bottom)], clip=rect). floors: geometry floor
    segments; ropes: (x, top, bottom, ...) per rope. Display only. GeometryLayer and the Smart Patrol overlay layer
    (F-13 completion) draw through this one function."""
    x1, y1, x2, y2 = (int(v) for v in rect)
    ox, oy = x1 + dx, y1 + dy
    return dict(floors=[(a + ox, b + oy, c + ox, d + oy) for a, b, c, d in floors],
                ropes=[(r[0] + ox, r[1] + oy, r[0] + ox, r[2] + oy) for r in ropes], clip=(x1, y1, x2, y2))


TIMINGS_MAX = 600     # timings kept per kind (measurement only; F-13 completion: the layer runs all session)


def _trim(xs):
    if len(xs) > TIMINGS_MAX:
        del xs[:-TIMINGS_MAX]


class GeometryLayer:
    """See the module doc. `run_async=False` registers synchronously (tests)."""

    def __init__(self, catalog, clock=time.monotonic, run_async=True):
        """catalog: has(map id) -> bool (index lookup, no file access) and geometry(map id) -> loaded geometry."""
        self.catalog, self.clock, self.run_async = catalog, clock, run_async
        self.enabled = False
        self.status, self.reason = "OFF", "geometry layer off"
        self._key = None; self._offset = None; self._score = None; self._known = {}   # confirmed offset per layout
        self._busy = False; self._lock = threading.Lock(); self._result = None
        self._verified_t = -1e9; self._failed_t = -1e9; self._draw = None
        self.timings_ms = {"register": [], "verify": []}

    def set_enabled(self, on):
        self.enabled = bool(on)
        if not self.enabled:
            self._set("OFF", "geometry layer off"); self._key = None; self._offset = None; self._known = {}

    def _set(self, status, reason):
        if (status, reason) != (self.status, self.reason):
            log.info("map geometry: %s - %s", status, reason)
        self.status, self.reason = status, reason
        if status != "OK":
            self._draw = None

    def update(self, map_key, confirmed, image, rect):
        """map_key: the catalog map id (or None: no identity); confirmed: the map identity is VERIFIED on screen;
        image: the frame; rect: the locked minimap rect (x1, y1, x2, y2) in frame pixels or None. Returns the drawable
        or None."""
        if not self.enabled:
            return None
        if map_key is None:
            self._set("UNAVAILABLE", "map not identified"); return None
        gid = map_key
        if not self.catalog.has(gid):
            self._invalidate(); self._set("UNAVAILABLE", f"no geometry for map {map_key!r}"); return None
        if not confirmed:
            self._set("UNAVAILABLE", "map not confirmed on screen"); return None
        if rect is None or image is None:
            self._set("UNAVAILABLE", "minimap not found"); return None
        x1, y1, x2, y2 = (int(v) for v in rect)
        key = (gid, x2 - x1, y2 - y1)
        if key != self._key:                                         # map or minimap layout changed
            self._invalidate(); self._key = key
            if key in self._known:                                   # this map + layout was confirmed before:
                self._offset = self._known[key]; self._score = None  # reuse the offset, but RE-VERIFY it (below)
                self._verified_t = -1e9                              # before anything is drawn
        crop = image[y1:y2, x1:x2]
        if crop.size == 0:
            self._set("UNAVAILABLE", "minimap outside the frame"); return None
        self._collect(key)
        now = self.clock()
        if self._offset is None:
            if not self._busy and now - self._failed_t >= RETRY_S:
                self._start(key, crop.copy(), gid)
                self._collect(key)
            if self._offset is None:
                if self.status != "UNCERTAIN":
                    self._set("REGISTERING", f"registering {gid} in a {key[1]}x{key[2]} minimap")
                return None
        if now - self._verified_t >= VERIFY_S:
            t0 = time.perf_counter(); fe = floor_on_edge(crop, self.catalog.geometry(gid), *self._offset)
            self.timings_ms["verify"].append((time.perf_counter() - t0) * 1000); self._verified_t = now
            _trim(self.timings_ms["verify"])
            if fe < FLOOR_OK:
                self._known.pop(self._key, None)
                self._offset = None; self._failed_t = now - RETRY_S + 0.5      # hide now, re-register shortly
                self._set("UNCERTAIN", f"alignment lost (floor-on-edge {fe:.2f})"); return None
            self._score = fe
        dx, dy = self._offset
        if self._draw is None or self._draw[0] != (x1, y1, dx, dy):
            geo = self.catalog.geometry(gid)
            self._draw = ((x1, y1, dx, dy), draw_geometry(geo["floors"], geo["ropes"], (x1, y1, x2, y2), dx, dy))
        self._set("OK", f"{gid} offset {dx:+d},{dy:+d} floor-on-edge {self._score:.2f}")
        return self._draw[1]

    def drawable(self):
        return self._draw[1] if self.enabled and self.status == "OK" and self._draw else None

    def _invalidate(self):
        self._key = None; self._offset = None; self._score = None; self._draw = None
        self._verified_t = -1e9; self._failed_t = -1e9
        with self._lock:
            self._result = None

    def _start(self, key, crop, gid):
        self._busy = True
        if self.run_async:
            threading.Thread(target=self._work, args=(key, crop, gid), name="geometry-register", daemon=True).start()
        else:
            self._work(key, crop, gid)

    def _work(self, key, crop, gid):
        try:
            geo = self.catalog.geometry(gid); t0 = time.perf_counter()
            c, dx, dy = register(crop, geo); fe = floor_on_edge(crop, geo, dx, dy)
            ms = (time.perf_counter() - t0) * 1000
            res = (key, c, dx, dy, fe, ms)
        except Exception as e:                                       # display only: never propagate
            log.exception("geometry registration failed"); res = (key, -1.0, 0, 0, 0.0, 0.0)
            _ = e
        with self._lock:
            self._result = res
        self._busy = False

    def _collect(self, key):
        with self._lock:
            res, self._result = self._result, None
        if res is None or res[0] != key:                             # stale result (layout changed meanwhile)
            return
        _, c, dx, dy, fe, ms = res
        self.timings_ms["register"].append(ms)
        _trim(self.timings_ms["register"])
        if fe >= FLOOR_OK and c >= CORR_OK:
            self._offset = (dx, dy); self._score = fe; self._verified_t = self.clock(); self._remember(key, (dx, dy))
        else:
            self._failed_t = self.clock()
            self._set("UNCERTAIN", f"registration not confirmed (floor-on-edge {fe:.2f}, corr {c:.2f})")

    def _remember(self, key, offset):
        """Measured offset per (map, layout), bounded (oldest dropped). Kept across map changes; always re-verified."""
        self._known.pop(key, None); self._known[key] = offset
        while len(self._known) > KNOWN_MAX:
            self._known.pop(next(iter(self._known)))
