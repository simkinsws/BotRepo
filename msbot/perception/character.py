"""Own-character recognition: left/right head templates. Method per profile: colour TM_CCOEFF_NORMED (default,
measured more discriminative on real frames) or grayscale TM_CCORR_NORMED (the researched commercial approach).

Returns exactly one player or None:
  NOT_CONFIGURED  no character template
  NOT_FOUND       best score below threshold (detail gives the best score per facing)
  AMBIGUOUS       two different places pass with nearly equal scores (another identical character, or a
                  template too generic): we refuse to choose."""
import math
from dataclasses import replace

import cv2
import numpy as np

from ..config import character_key
from ..observation import PlayerObs, Status
from .matching import best_score, merge_close, peaks, score_map, split_mask

TRACK_R = 40                         # px: continuity radius around the last fresh head position
TRACK_THRESHOLD = 0.75               # accepted ONLY inside TRACK_R (hit flash measured live ~0.78-0.82)
PARTIAL_THRESHOLD = 0.98             # L1 (2026-12-02): one HALF of the head template, ONLY inside the tracking radius.
                                     # Measured on the 14 lab videos (2,214 frames with an unambiguous head): a clean
                                     # half scores median 0.9986 at the true head; the best half score anywhere else
                                     # within +-100 px never exceeded 0.965. Live T2 (FSoE platform 14): a ladder rail
                                     # drawn IN FRONT of the head dropped the full template to ~0.6 while the uncovered
                                     # half still scored 0.994-0.999.
LOCAL_W, LOCAL_H = 220, 170           # half-size of the local search window around the last detection
METHODS = {"ccoeff_color": (cv2.TM_CCOEFF_NORMED, False), "ccorr_gray": (cv2.TM_CCORR_NORMED, True)}


def detect_character(frame, profile, near=None, allow_full=True, track_r=None, partial=False):
    """near: head centre (x, y) of the last FRESH detection (<= 0.5 s old). The search first runs in a window around
    it (the camera follows the player); if nothing passes there, the whole frame (or search_rect) is searched on this
    same frame. Continuity (live defects, Perion 21:31): with a recent position, (a) an AMBIGUOUS result is resolved
    when exactly one candidate lies within TRACK_R of it and all others are far away (an identical-looking player
    walking past), and (b) a NOT_FOUND result accepts a match >= TRACK_THRESHOLD inside that small radius (the
    character flashes when hit: ~0.78). Both are labelled in the detail; nothing is accepted far from the last
    position. partial=True (the engine allows it for a bounded time since the last DIRECT head match) adds (c): a head
    partly covered by a map object drawn in front of it (a ladder rail, live T2) is accepted when ONE half of a head
    template matches >= PARTIAL_THRESHOLD inside the same tracking radius - labelled 'tracked' as well."""
    if near is not None:
        x, y = near
        h, w = frame.shape[:2]
        win = (max(0, int(x - LOCAL_W)), max(0, int(y - LOCAL_H)), min(w, int(x + LOCAL_W)), min(h, int(y + LOCAL_H)))
        p, st, det, c = _detect(frame, profile, win, with_cands=True)
        if st == Status.OK:
            return p, st, det + " (local search)"
        if st == Status.AMBIGUOUS:
            return _by_continuity(c, near, det)
        t = _track_low(frame, profile, near, TRACK_R if track_r is None else track_r)
        if t is not None:
            return t
        if partial:
            t = _track_partial(frame, profile, near, TRACK_R if track_r is None else track_r)
            if t is not None:
                return t
        if not allow_full:
            return None, Status.NOT_FOUND, f"{det} (local search + tracking only; full-frame search throttled)"
    p, st, det, c = _detect(frame, profile, profile.character.search_rect, with_cands=True)
    if st == Status.AMBIGUOUS and near is not None:
        return _by_continuity(c, near, det)
    return p, st, det


def _centre(pl):
    return (pl.box[0] + pl.box[2]) / 2, (pl.box[1] + pl.box[3]) / 2


def _by_continuity(cands, near, det):
    close = [pl for pl in cands if math.dist(_centre(pl), near) <= TRACK_R]
    far_ok = all(math.dist(_centre(pl), near) >= 2 * TRACK_R for pl in cands if pl not in close)
    if len(close) == 1 and far_ok:
        pl = close[0]
        others = ", ".join(f"{_centre(o)[0]:.0f},{_centre(o)[1]:.0f}" for o in cands if o is not pl)
        return pl, Status.OK, f"{pl.facing} {pl.confidence:.4f} by continuity (identical character at {others})"
    return None, Status.AMBIGUOUS, det + " - continuity cannot decide"


def _track_low(frame, profile, near, track_r=TRACK_R):
    x, y = near
    h, w = frame.shape[:2]
    pad = int(track_r) + 15
    win = (max(0, int(x - pad)), max(0, int(y - pad)), min(w, int(x + pad)), min(h, int(y + pad)))
    lowered = replace(profile, character=replace(profile.character, threshold=TRACK_THRESHOLD))
    p, st, det, c = _detect(frame, lowered, win, with_cands=True)
    if st == Status.OK and math.dist(_centre(p), near) <= track_r:
        return p, Status.OK, f"{p.facing} {p.confidence:.4f} tracked near the last position (hit flash / effect?)"
    return None


def _halves(h, w):
    """(name, rows, cols) of the four overlapping template halves (15 px: 0-7 / 7-14)."""
    a, b = (w + 1) // 2, w // 2
    c, d = (h + 1) // 2, h // 2
    return (("left", slice(0, h), slice(0, a)), ("right", slice(0, h), slice(b, w)),
            ("top", slice(0, c), slice(0, w)), ("bottom", slice(d, h), slice(0, w)))


def _track_partial(frame, profile, near, track_r=TRACK_R):
    """L1: the best single template HALF >= PARTIAL_THRESHOLD inside the tracking radius -> the full head box it
    implies, or None. Same method as the full template (colour CCOEFF by default; masks sliced alike)."""
    x, y = near
    h, w = frame.shape[:2]
    pad = int(track_r) + 15
    x1, y1 = max(0, int(x - pad)), max(0, int(y - pad))
    img = frame[y1:min(h, int(y + pad)), x1:min(w, int(x + pad))]
    cfg = profile.character
    method, gray = METHODS[cfg.method]
    best = None
    for facing in ("left", "right"):
        t = profile.template(character_key(facing))
        if t is None:
            continue
        bgr, mask = split_mask(t)
        th, tw = bgr.shape[:2]
        for name, ys, xs in _halves(th, tw):
            part = np.ascontiguousarray(bgr[ys, xs])
            s = score_map(img, part, method, gray=gray, mask=None if mask is None else np.ascontiguousarray(mask[ys, xs]))
            if s is None or s.size == 0:
                continue
            _, mx, _, (px, py) = cv2.minMaxLoc(s)
            if mx >= PARTIAL_THRESHOLD and (best is None or mx > best[0]):
                best = (mx, facing, name, x1 + px - xs.start, y1 + py - ys.start, tw, th)
    if best is None:
        return None
    mx, facing, name, hx, hy, tw, th = best
    if math.dist((hx + tw / 2, hy + th / 2), near) > track_r:
        return None
    p = PlayerObs(x=hx + tw / 2.0, feet_y=float(hy + cfg.feet_offset), box=(hx, hy, hx + tw, hy + th),
                  confidence=round(float(mx), 4), facing=facing)
    return p, Status.OK, f"{facing} {mx:.4f} ({name} half): partly covered head tracked near the last position"


def _detect(frame, profile, rect, with_cands=False):
    cfg = profile.character
    res = _detect_all(frame, profile, rect)
    return res if with_cands else res[:3]


def _detect_all(frame, profile, rect):
    cfg = profile.character
    tpls = {f: profile.template(character_key(f)) for f in ("left", "right")}
    tpls = {f: t for f, t in tpls.items() if t is not None}
    if not tpls:
        return None, Status.NOT_CONFIGURED, "no character template (calibrate left and right)", []
    ox, oy, img = 0, 0, frame
    if rect:
        x1, y1, x2, y2 = (int(v) for v in rect)
        ox, oy, img = max(0, x1), max(0, y1), frame[max(0, y1):y2, max(0, x1):x2]
    method, gray = METHODS[cfg.method]
    cands, bests, size = [], {}, {}
    for facing, t in tpls.items():
        bgr, mask = split_mask(t)
        s = score_map(img, bgr, method, gray=gray, mask=mask)
        bests[facing] = best_score(s)
        size[facing] = bgr.shape[:2]
        cands += peaks(s, cfg.threshold, facing)
    best_txt = ", ".join(f"{f} {v:.4f}" for f, v in bests.items())
    missing = "" if len(tpls) == 2 else f" (only {next(iter(tpls))}-facing template set)"
    if not cands:
        return None, Status.NOT_FOUND, f"best score {best_txt} < threshold {cfg.threshold:.4f}{missing}", []
    h, w = size[cands[0].facing]
    distinct = merge_close(cands, max(w, h) // 2)          # same head seen by both templates = one place
    top = distinct[0]

    def obs(c):
        hh, ww = size[c.facing]
        x1, y1 = c.x + ox, c.y + oy
        return PlayerObs(x=x1 + ww / 2.0, feet_y=float(y1 + cfg.feet_offset), box=(x1, y1, x1 + ww, y1 + hh),
                         confidence=round(c.score, 4), facing=c.facing)
    alike = [c for c in distinct if top.score - c.score < cfg.ambiguity_margin]
    if len(alike) > 1:
        o = alike[1]
        return None, Status.AMBIGUOUS, (f"{len(distinct)} places score alike ({top.score:.4f} at "
                                        f"{top.x + ox},{top.y + oy} vs {o.score:.4f} at {o.x + ox},{o.y + oy})"), \
            [obs(c) for c in alike]
    return obs(top), Status.OK, f"{top.facing} {top.score:.4f}{missing}", [obs(top)]
