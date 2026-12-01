"""Minimap rectangle + yellow player marker.

Rectangle (mode "auto"): Canny edges + contours inside a top-left search ROI; candidate rectangles must contain a
marker-coloured component; the smallest such rectangle (the map content area, not the outer window) wins.
MinimapLock (used by the engine) makes the rectangle STABLE: it is locked only after the same rectangle was found on
ACQUIRE_FRAMES consecutive frames, then re-verified every frame from its own four frame lines. It is never swapped
silently: a lock is released only after verification failed for longer than the grace time, and every lock/release
is logged.
Mode "manual" uses the calibrated rectangle. The marker position is returned only when EXACTLY ONE component of the
marker colour and size lies inside the rectangle (zero = not visible, several = ambiguous): never guessed.
Marker-coloured static map art learned in the session (StaticArt) is never returned as, or merged into, the marker
position (find_marker)."""
import cv2
import numpy as np

from ..observation import Status

MIN_W, MIN_H = 60, 40
SIDE_MIN, MEAN_MIN = 0.7, 0.85      # edge support per side / on average for a box to count as a frame rectangle


def marker_components(image, cfg, exclude=None):
    """[(cx, cy, w, h, area)] of marker-coloured blobs with plausible size, in `image` coordinates. exclude: a boolean
    mask of pixels to leave out first (learned static map art, see StaticArt)."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(cfg.marker_hsv_lower, np.uint8), np.array(cfg.marker_hsv_upper, np.uint8))
    if exclude is not None and exclude.shape == mask.shape:
        mask[exclude] = 0
    n, _, st, cen = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if (cfg.marker_min_size <= w <= cfg.marker_max_size and cfg.marker_min_size <= h <= cfg.marker_max_size
                and a >= cfg.marker_min_area):
            out.append((float(cen[i][0]), float(cen[i][1]), int(w), int(h), int(a)))
    return out


def find_minimap_rect(frame, cfg, prefer=None):
    """(rect, detail) - rect in frame pixels or None. `prefer` (the last chosen rect) is kept while it is still a
    valid candidate, so marker coordinates never jump between two nested frame lines."""
    x1, y1, x2, y2 = (int(v) for v in cfg.search_roi)
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    roi = frame[y1:y2, x1:x2]
    if roi.size == 0:
        return None, "search ROI is outside the frame"
    markers = marker_components(roi, cfg)
    if not markers:
        return None, "no marker-coloured component in the search area (minimap hidden or marker colour not calibrated)"
    edges = cv2.Canny(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 45, 135)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    near = cv2.dilate(edges, np.ones((3, 3), np.uint8)) > 0          # edge within 1 px
    rects = set()
    for c in contours:
        rx, ry, rw, rh = cv2.boundingRect(c)
        if rw < MIN_W or rh < MIN_H or rw >= roi.shape[1] - 2 or rh >= roi.shape[0] - 2:
            continue
        if _supported(near, (rx, ry, rx + rw, ry + rh)):
            rects.add((rx, ry, rx + rw, ry + rh))
    holding = [r for r in rects if any(r[0] + 1 < m[0] < r[2] - 1 and r[1] + 1 < m[1] < r[3] - 1 for m in markers)]
    if not holding:
        return None, f"{len(rects)} rectangle(s) found, none contains the marker"
    # The map content lies INSIDE the minimap window's frame rectangle. A box in the game scene (dirt texture with a
    # yellow fleck; Cosmic 800x600, where the search ROI covers much of the scene) is nested in nothing -> prefer nested.
    nested = [r for r in holding if any(o != r and o[0] <= r[0] and o[1] <= r[1] and o[2] >= r[2] and o[3] >= r[3]
                                        for o in rects)]
    holding = nested or holding
    if prefer is not None:
        pr = (prefer[0] - x1, prefer[1] - y1, prefer[2] - x1, prefer[3] - y1)
        same = [r for r in holding if max(abs(a - b) for a, b in zip(r, pr)) <= 2]
        if same:
            r = same[0]
            return (r[0] + x1, r[1] + y1, r[2] + x1, r[3] + y1), f"{len(rects)} rectangle candidates (kept previous)"
    r = min(holding, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    return (r[0] + x1, r[1] + y1, r[2] + x1, r[3] + y1), f"{len(rects)} rectangle candidates"


def _supported(near, r):
    """A real frame line runs along ALL FOUR sides of the box (map art inside may touch it; that is fine)."""
    x1, y1, x2, y2 = r
    sides = (near[y1, x1:x2], near[y2 - 1, x1:x2], near[y1:y2, x1], near[y1:y2, x2 - 1])
    support = [float(s.mean()) for s in sides]
    return min(support) >= SIDE_MIN and sum(support) / 4 >= MEAN_MIN


def rect_verified(frame, rect):
    """True if the four sides of `rect` (frame pixels) are still frame lines in this frame."""
    x1, y1, x2, y2 = (int(v) for v in rect)
    h, w = frame.shape[:2]
    if x1 < 0 or y1 < 0 or x2 > w or y2 > h or x2 - x1 < MIN_W or y2 - y1 < MIN_H:
        return False
    pad = 3
    X1, Y1, X2, Y2 = max(0, x1 - pad), max(0, y1 - pad), min(w, x2 + pad), min(h, y2 + pad)
    edges = cv2.Canny(cv2.cvtColor(frame[Y1:Y2, X1:X2], cv2.COLOR_BGR2GRAY), 45, 135)
    near = cv2.dilate(edges, np.ones((3, 3), np.uint8)) > 0
    return _supported(near, (x1 - X1, y1 - Y1, x2 - X1, y2 - Y1))


ACQUIRE_FRAMES = 3       # the same auto rectangle on this many consecutive frames before it is locked


class MinimapLock:
    """Stable auto minimap rectangle. update() returns (rect | None, source, age_s, detail):
      locked + verified this frame          -> (rect, "auto", 0, ...)
      locked, not verified (covered, menu)  -> (rect, "previous", seconds since last verification, ...) up to the
                                               grace time cfg.previous_max_age_s, then released (logged)
      acquiring / unstable / not found      -> (None, "", 0, reason)"""

    def __init__(self, log=None):
        self.log = log
        self.reset()

    def reset(self):
        self.rect = None; self.verified_t = None; self._cand = None; self._count = 0; self._last_cands = []

    def update(self, frame, cfg, now):
        if self.rect is not None:
            if rect_verified(frame, self.rect):
                self.verified_t = now
                return self.rect, "auto", 0.0, "locked rectangle verified"
            age = now - self.verified_t
            if age <= cfg.previous_max_age_s:
                return self.rect, "previous", round(age, 2), f"locked rectangle not verified for {age:.1f}s (covered?)"
            if self.log:
                self.log.warning("minimap rectangle %s released: not verified for %.1fs (minimap closed, moved or "
                                 "map changed); searching again", self.rect, age)
            self.reset()
        rect, detail = find_minimap_rect(frame, cfg)
        if rect is None:
            self._cand, self._count = None, 0
            return None, "", 0.0, detail
        if self._cand is not None and max(abs(a - b) for a, b in zip(rect, self._cand)) <= 1:
            self._count += 1
        else:
            if self._cand is not None:
                self._last_cands = (self._last_cands + [self._cand])[-4:]
            self._cand, self._count = rect, 1
        if self._count >= ACQUIRE_FRAMES:
            self.rect, self.verified_t = rect, now
            if self.log:
                self.log.info("minimap rectangle locked at %s", rect)
            return rect, "auto", 0.0, f"locked after {ACQUIRE_FRAMES} identical detections"
        alt = (f"; alternating with {self._last_cands[-1]} - use manual mode if this persists"
               if self._last_cands else "")
        return None, "", 0.0, f"acquiring rectangle {rect} ({self._count}/{ACQUIRE_FRAMES}){alt}"


MARKER_NEAR_R = 5.0          # continuity: the own marker moves at most ~1-2 minimap px per frame


def dot_like(c):
    """The player's minimap dot: ~6x6, nearly square, filled like a disc (2026-11-25: 239 of 245 single-blob frames
    on 7 maps were exactly 6x6 / 24 px; hay bales on Henesys Hunting Ground I are flatter, e.g. 5x3, 5x4, 4x4)."""
    w, h, a = c[2], c[3], c[4]
    return 5 <= w <= 7 and 5 <= h <= 7 and abs(w - h) <= 1 and 0.60 <= a / float(w * h) <= 0.75


COSMIC_PALE_S, COSMIC_PALE_V, COSMIC_RIM_S = 140, 230, 200


def cosmic_dot_like(c, hsv, mask):
    """The Cosmic (v83 lab) player marker, measured 2026-11-26 on raw 800x600 captures: a 6x6 saturated yellow
    diamond outline (S ~255) around a pale, near-white 2x2 centre (S ~119, V 255) that the marker colour range leaves
    out -> a ring of ~20 px. (The Classic marker is a filled paler disc, see dot_like.) `hsv`/`mask` cover the minimap
    rect, in the same coordinates as the component."""
    w, h = c[2], c[3]
    if not (5 <= w <= 7 and 5 <= h <= 7 and abs(w - h) <= 1):
        return False
    cx, cy = int(c[0] + 0.5), int(c[1] + 0.5)                           # the 2x2 centre around the blob centre
    core_hsv = hsv[cy - 1:cy + 1, cx - 1:cx + 1].reshape(-1, 3); core_mask = mask[cy - 1:cy + 1, cx - 1:cx + 1].reshape(-1)
    if core_hsv.shape[0] != 4:
        return False
    hole = core_mask == 0
    pale = hole & (core_hsv[:, 1] < COSMIC_PALE_S) & (core_hsv[:, 2] >= COSMIC_PALE_V)
    x1, y1 = int(c[0] - w / 2 + 0.5), int(c[1] - h / 2 + 0.5)
    rim = hsv[y1:y1 + h, x1:x1 + w][mask[y1:y1 + h, x1:x1 + w] > 0]
    return int(pale.sum()) >= 2 and rim.size > 0 and float(rim[:, 1].mean()) >= COSMIC_RIM_S


ART_S, ART_MOVE_PX, ART_TOL, ART_KEEP, ART_MISS_S, ART_MIN_AREA = 3.0, 3.0, 0.75, 0.7, 0.5, 3


class StaticArt:
    """Marker-coloured MAP ART (live HHG II session 2, 2026-12-01: hay bales on the minimap) learned per minimap rect.
    The player marker merged with a bale; neither a 6x6 dot nor 10 px from the other bale blobs -> AMBIGUOUS for good.
    A marker-coloured blob (also one too small to be a marker) is learned as art ONLY if it stays at one spot
    (ART_TOL) for ART_S while the ACCEPTED marker is >= 2 x MARKER_NEAR_R away from it the whole time AND that marker
    moves >= ART_MOVE_PX meanwhile along a continuous path (a jump of the accepted marker > MARKER_NEAR_R restarts all
    candidates: its identity is not established). The moving blob is the player, the fixed one is not - so a
    stationary player marker is never learned (nothing is learned while the marker stands still, and the accepted
    marker itself is never a candidate). Its pixels are the union over its observations. Art that is not at its spot
    for ART_MISS_S (minimap scrolled or changed) is dropped. Used only by find_marker."""

    def __init__(self):
        self.reset()

    def reset(self, rect=None):
        self.rect, self.cands, self.art, self.prev = rect, [], [], None

    def mask(self, shape):
        if not self.art or self.art[0]["pix"].shape != shape:
            return None
        m = np.zeros(shape, bool)
        for a in self.art:
            m |= a["pix"]
        return m

    def update(self, frame, rect, cfg, marker, now):
        if rect != self.rect:
            self.reset(rect)
        x1, y1, x2, y2 = (int(v) for v in rect)
        hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array(cfg.marker_hsv_lower, np.uint8), np.array(cfg.marker_hsv_upper, np.uint8)) > 0
        keep = []
        for a in self.art:                                   # still there? (also when the marker overlaps it)
            if (mask & a["pix"]).sum() >= ART_KEEP * a["pix"].sum():
                a["seen"] = now
            if now - a["seen"] <= ART_MISS_S:
                keep.append(a)
        self.art = keep
        if marker is None:                                   # learn only next to an ACCEPTED marker
            self.cands = [c for c in self.cands if now - c["seen"] <= ART_MISS_S]
            return
        if self.prev is not None and ((marker[0] - self.prev[0]) ** 2 + (marker[1] - self.prev[1]) ** 2) ** 0.5 > MARKER_NEAR_R:
            self.cands = []                                  # the accepted marker jumped: no continuous player path
        self.prev = marker
        n, lab, st, cen = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        far = 2 * MARKER_NEAR_R
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if not (w <= cfg.marker_max_size and h <= cfg.marker_max_size and area >= ART_MIN_AREA):
                continue
            cx, cy = float(cen[i][0]), float(cen[i][1])
            if ((cx - marker[0]) ** 2 + (cy - marker[1]) ** 2) ** 0.5 < far:
                continue                                     # the marker itself, or too close to tell apart
            if any(abs(cx - a["c"][0]) <= ART_TOL and abs(cy - a["c"][1]) <= ART_TOL for a in self.art):
                continue
            c = next((c for c in self.cands if abs(cx - c["c"][0]) <= ART_TOL and abs(cy - c["c"][1]) <= ART_TOL), None)
            if c is None:
                self.cands.append(dict(c=(cx, cy), t0=now, seen=now, lo=list(marker), hi=list(marker), pix=lab == i))
                continue
            c["seen"], c["pix"] = now, c["pix"] | (lab == i)    # the union over its observations
            c["lo"] = [min(c["lo"][0], marker[0]), min(c["lo"][1], marker[1])]
            c["hi"] = [max(c["hi"][0], marker[0]), max(c["hi"][1], marker[1])]
        moved = lambda c: max(c["hi"][0] - c["lo"][0], c["hi"][1] - c["lo"][1]) >= ART_MOVE_PX   # noqa: E731
        for c in [c for c in self.cands if now - c["seen"] <= 0.0 and now - c["t0"] >= ART_S and moved(c)]:
            self.art.append(dict(c=c["c"], pix=c["pix"], seen=now)); self.cands.remove(c)
        self.cands = [c for c in self.cands if now - c["seen"] <= ART_MISS_S]
        # a candidate that came within 2 x MARKER_NEAR_R of the marker restarts (it is not clearly separate)
        self.cands = [c for c in self.cands
                      if ((c["c"][0] - marker[0]) ** 2 + (c["c"][1] - marker[1]) ** 2) ** 0.5 >= far]


def _whole_dot(c):
    """a marker-sized, nearly square blob: the marker is complete, so its centroid is not pulled by missing pixels."""
    return 5 <= c[2] <= 7 and 5 <= c[3] <= 7 and abs(c[2] - c[3]) <= 1


def _blob_on_art(local, cfg, pos, ex):
    """(w, h) of the marker-coloured blob at `pos` if any of ITS pixels is learned static art (merged with art, or the
    art itself), else None."""
    hsv = cv2.cvtColor(local, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, np.array(cfg.marker_hsv_lower, np.uint8), np.array(cfg.marker_hsv_upper, np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n <= 1:
        return None
    i = 1 + int(np.argmin(((cen[1:, 0] - pos[0]) ** 2 + (cen[1:, 1] - pos[1]) ** 2)))
    return (int(st[i][2]), int(st[i][3])) if bool(((lab == i) & ex).any()) else None


def _art_remnant(local, cfg, ex, ref):
    """the continuity rule on the marker mask WITHOUT learned static art: exactly one blob within MARKER_NEAR_R of
    `ref`, every other blob >= 2 x MARKER_NEAR_R away, and that blob still a whole dot (_whole_dot) - a marker partly
    hidden under art, or with unlearned art attached, is not (its centroid would be biased): None, never a guess.
    (Placing a partly hidden marker from its free edge was measured and rejected: in recordings the free tip is often
    washed out, 0.9-1.0 px errors.)"""
    comps = marker_components(local, cfg, exclude=ex)
    d = [((c[0] - ref[0]) ** 2 + (c[1] - ref[1]) ** 2) ** 0.5 for c in comps]
    close = [i for i, v in enumerate(d) if v <= MARKER_NEAR_R]
    if len(close) != 1 or any(v < 2 * MARKER_NEAR_R for i, v in enumerate(d) if i != close[0]):
        return None
    c = comps[close[0]]
    if not _whole_dot(c):
        return None
    return (round(c[0], 1), round(c[1], 1)), c


def find_marker(frame, rect, cfg, near=None, style="classic", art=None):
    """((x, y) local to rect | None, status, detail). The unchanged rules (_find_marker) decide, EXCEPT where `art`
    (StaticArt) has learned marker-coloured map art (live HHG II session 2, 2026-12-01: a hay bale):
      - a result whose blob touches that art (merged with it, or the art itself) is never returned at that blob's
        centroid: the position comes from the art-free remnant if that is a whole dot (_art_remnant), else
        AMBIGUOUS;
      - with no result and a recent `near`, the same remnant rule is tried around `near`.
    Correct identity and position over detection rate: nothing is returned that the remnant does not support."""
    pos, st, det = _find_marker(frame, rect, cfg, near, style)
    if art is None or not art.art or st not in (Status.OK, Status.AMBIGUOUS, Status.NOT_FOUND):
        return pos, st, det
    x1, y1, x2, y2 = (int(v) for v in rect)
    ex = art.mask((y2 - y1, x2 - x1))
    if ex is None:
        return pos, st, det
    local = frame[y1:y2, x1:x2]
    if pos is not None:
        wh = _blob_on_art(local, cfg, pos, ex)
        if wh is None:
            return pos, st, det                                          # unchanged
        r = _art_remnant(local, cfg, ex, near if near is not None else pos)
        if r is None:
            return None, Status.AMBIGUOUS, f"marker blob {wh[0]}x{wh[1]} overlaps static map art: no reliable position"
        p, c2 = r
        return p, Status.OK, f"blob {c2[2]}x{c2[3]} with {len(art.art)} static map-art blob(s) left out"
    if near is not None:
        r = _art_remnant(local, cfg, ex, near)
        if r is not None:
            p, c = r
            return p, Status.OK, f"blob {c[2]}x{c[3]} by continuity, {len(art.art)} static map-art blob(s) left out"
    return pos, st, det


def _find_marker(frame, rect, cfg, near=None, style="classic"):
    """((x, y) local to rect | None, status, detail). near: the last accepted marker position (recent) - with several
    yellow blobs (live 2026-11-22, Forest of Wisdom: yellow-green bits of the minimap art) the one within
    MARKER_NEAR_R of it is taken when every other blob is far away; otherwise AMBIGUOUS as before."""
    x1, y1, x2, y2 = (int(v) for v in rect)
    h, w = frame.shape[:2]
    if x1 < 0 or y1 < 0 or x2 > w or y2 > h or x2 <= x1 or y2 <= y1:
        return None, Status.OUT_OF_FRAME, f"minimap rect {rect} outside the {w}x{h} frame"
    comps = marker_components(frame[y1:y2, x1:x2], cfg)
    if not comps:
        return None, Status.NOT_FOUND, "no player marker inside the minimap"
    if len(comps) > 1:
        where = ", ".join(f"({c[0]:.0f},{c[1]:.0f})" for c in comps[:5])
        if near is not None:
            d = [((c[0] - near[0]) ** 2 + (c[1] - near[1]) ** 2) ** 0.5 for c in comps]
            close = [i for i, v in enumerate(d) if v <= MARKER_NEAR_R]
            if len(close) == 1 and all(v >= 2 * MARKER_NEAR_R for i, v in enumerate(d) if i != close[0]):
                c = comps[close[0]]
                return (round(c[0], 1), round(c[1], 1)), Status.OK, f"blob {c[2]}x{c[3]} by continuity ({where})"
        if style == "cosmic":                                   # tie-breaker: exactly one blob shaped like the dot
            hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, np.array(cfg.marker_hsv_lower, np.uint8), np.array(cfg.marker_hsv_upper, np.uint8))
            dots = [c for c in comps if cosmic_dot_like(c, hsv, mask)]
        else:
            dots = [c for c in comps if dot_like(c)]
        if len(dots) == 1:
            c = dots[0]
            return (round(c[0], 1), round(c[1], 1)), Status.OK, f"round dot {c[2]}x{c[3]} among {len(comps)} blobs ({where})"
        return None, Status.AMBIGUOUS, f"{len(comps)} marker-coloured blobs: {where}"
    cx, cy = comps[0][:2]
    return (round(cx, 1), round(cy, 1)), Status.OK, f"blob {comps[0][2]}x{comps[0][3]}"
