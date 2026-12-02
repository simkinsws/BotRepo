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
COVER_TAU = 24                       # L1b (2026-12-02): colour tolerance per channel for a 'still visible' head pixel
COVER_HEAD = 0.60                    # L1b: share of the head template's pixels still visible (inlier fraction) ...
COVER_NAME = 0.60                    # ... AND the character's own name tag at that facing's LEARNED offset under it,
COVER_WX, COVER_WY = 3, 4            # within +-3 / +-4 px. Measured (poc_readiness/l1b, 2,612 lab frames with a clear
                                     # head, 16 videos, 3 maps): a head-like candidate elsewhere reached 0.76 alone (the
                                     # minimap overlay), but never had the name tag beside it above 0.30; the covered
                                     # heads (a ladder rung across the face, L1 live; a rail, T2) scored 0.68-0.86 with
                                     # the name tag at 0.75-0.77. Only inside the tracking radius (no start-up use).
LOCAL_W, LOCAL_H = 220, 170           # half-size of the local search window around the last detection
METHODS = {"ccoeff_color": (cv2.TM_CCOEFF_NORMED, False), "ccorr_gray": (cv2.TM_CCORR_NORMED, True)}


def detect_character(frame, profile, near=None, allow_full=True, track_r=None, partial=False, name_off=None):
    """near: head centre (x, y) of the last FRESH detection (<= 0.5 s old). The search first runs in a window around
    it (the camera follows the player); if nothing passes there, the whole frame (or search_rect) is searched on this
    same frame. Continuity (live defects, Perion 21:31): with a recent position, (a) an AMBIGUOUS result is resolved
    when exactly one candidate lies within TRACK_R of it and all others are far away (an identical-looking player
    walking past), and (b) a NOT_FOUND result accepts a match >= TRACK_THRESHOLD inside that small radius (the
    character flashes when hit: ~0.78). Both are labelled in the detail; nothing is accepted far from the last
    position. partial=True (the engine allows it for a bounded time since the last DIRECT head match) adds (c): a head
    partly covered by a map object drawn in front of it (a ladder rail, live T2) is accepted when ONE half of a head
    template matches >= PARTIAL_THRESHOLD inside the same tracking radius - labelled 'tracked' as well. With partial
    and name_off ({facing: (dx, dy)} name-tag offsets LEARNED this session from direct head matches) it adds (d): a
    head covered across the face (L1b) is accepted when enough of it is still visible AND the character's own name tag
    lies at that facing's learned offset under it, inside the same tracking radius - also labelled 'tracked'."""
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
            if name_off:
                t = _track_covered(frame, profile, near, TRACK_R if track_r is None else track_r, name_off)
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


def _inliers(img, t, tau=COVER_TAU):
    """share of the template's pixels within tau of the image pixel on every channel, at every top-left position
    (a pixel hidden by an object drawn in front of the head simply does not count)."""
    th, tw = t.shape[:2]
    H, W = img.shape[0] - th + 1, img.shape[1] - tw + 1
    acc = np.zeros((H, W), np.uint16)
    for dy in range(th):
        for dx in range(tw):
            c = t[dy, dx].astype(int)
            m = cv2.inRange(img, np.clip(c - tau, 0, 255).astype(np.uint8), np.clip(c + tau, 0, 255).astype(np.uint8))
            acc += m[dy:dy + H, dx:dx + W] > 0
    return acc / float(th * tw)


def _track_covered(frame, profile, near, track_r, name_off):
    """L1b: a head covered ACROSS the face (both template halves hit, live L1 at the FSoE ladder): accepted only when
    >= COVER_HEAD of a head template's pixels are visible at a spot within track_r of the last position AND the name
    tag scores >= COVER_NAME within +-COVER_WX / +-COVER_WY of that facing's learned offset under it. The name tag is
    the character's own name - the identity evidence; the visible head part gives the position. Returns the full head
    box, or None. A facing without a learned offset is never tried."""
    nt = profile.template(character_key("name"))
    if nt is None:
        return None
    ng = nt if nt.ndim == 2 else cv2.cvtColor(np.ascontiguousarray(nt[..., :3]), cv2.COLOR_BGR2GRAY)
    nh, nw = ng.shape[:2]
    cfg = profile.character
    x, y = near
    h, w = frame.shape[:2]
    pad = int(track_r) + 15
    x1, y1, x2, y2 = max(0, int(x - pad)), max(0, int(y - pad)), min(w, int(x + pad)), min(h, int(y + pad))
    best = None
    for facing, (dx, dy) in name_off.items():
        t = profile.template(character_key(facing))
        if t is None:
            continue
        bgr = np.ascontiguousarray(split_mask(t)[0][..., :3])
        th, tw = bgr.shape[:2]
        if y2 - y1 < th or x2 - x1 < tw:
            continue
        inl = _inliers(np.ascontiguousarray(frame[y1:y2, x1:x2, :3]), bgr)
        # where the name tag's top-left must be for a head top-left at (x1 + i, y1 + j)
        ox = int(round(tw / 2 + dx - nw / 2)); oy = int(round(cfg.feet_offset + dy - nh / 2))
        r = (max(0, x1 + ox - COVER_WX), max(0, y1 + oy - COVER_WY),
             min(w, x2 + ox + COVER_WX + nw), min(h, y2 + oy + COVER_WY + nh))
        if r[2] - r[0] < nw or r[3] - r[1] < nh:
            continue
        area = frame[r[1]:r[3], r[0]:r[2]]
        g = area if area.ndim == 2 else cv2.cvtColor(np.ascontiguousarray(area[..., :3]), cv2.COLOR_BGR2GRAY)
        s = cv2.dilate(cv2.matchTemplate(g, ng, cv2.TM_CCOEFF_NORMED),
                       np.ones((2 * COVER_WY + 1, 2 * COVER_WX + 1), np.uint8))
        for j, i in zip(*np.nonzero(inl >= COVER_HEAD)):
            hx, hy = x1 + int(i), y1 + int(j)
            if math.dist((hx + tw / 2, hy + th / 2), near) > track_r:
                continue
            sy, sx = hy + oy - r[1], hx + ox - r[0]
            if not (0 <= sy < s.shape[0] and 0 <= sx < s.shape[1]) or s[sy, sx] < COVER_NAME:
                continue
            cand = (float(inl[j, i]), float(s[sy, sx]), facing, hx, hy, tw, th)
            if best is None or cand[:2] > best[:2]:
                best = cand
    if best is None:
        return None
    hv, ns, facing, hx, hy, tw, th = best
    p = PlayerObs(x=hx + tw / 2.0, feet_y=float(hy + cfg.feet_offset), box=(hx, hy, hx + tw, hy + th),
                  confidence=round(hv, 4), facing=facing)
    return p, Status.OK, (f"{facing} {hv:.2f} of the head visible, name tag {ns:.2f} at its offset: covered head "
                          f"tracked near the last position")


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
