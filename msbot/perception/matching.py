"""Template matching helpers shared by character and monster recognition."""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Candidate:
    x: int              # top-left of the template in the searched image
    y: int
    score: float
    facing: str = ""


def split_mask(template):
    """(BGR template, mask or None). A 4-channel PNG's alpha becomes the mask (transparent pixels ignored)."""
    if template.ndim == 3 and template.shape[2] == 4:
        bgr = np.ascontiguousarray(template[:, :, :3])
        alpha = template[:, :, 3]
        return bgr, (alpha > 0).astype(np.uint8) * 255 if (alpha < 255).any() else None
    return template, None


def score_map(image, template, method, gray=False, mask=None):
    """Score map; non-finite values (flat areas under masked/normalised methods) become 0. Returns None if the
    template does not fit in the image."""
    if image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
        return None
    if gray:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    elif mask is not None:
        mask = cv2.merge([mask] * 3)
    s = cv2.matchTemplate(image, template, method, mask=mask)
    if not cv2.checkRange(s, quiet=True, minVal=-2.0, maxVal=2.0)[0]:   # NaN/inf only on flat or masked areas
        s = np.nan_to_num(s, nan=0.0, posinf=0.0, neginf=0.0)
    return s


def peaks(scores, threshold, facing="", limit=500):
    """Local maxima >= threshold, best first (at most `limit`, so a flat 'everything matches' map stays cheap)."""
    if scores is None or scores.size == 0 or cv2.minMaxLoc(scores)[1] < threshold:
        return []                                       # fast path: nothing passes (the usual case)
    ys, xs = np.nonzero(scores >= threshold)
    vals = scores[ys, xs]
    h, w = scores.shape
    neigh = np.full(len(vals), -np.inf, np.float32)     # 3x3 local-maximum test only at the passing points
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                neigh = np.maximum(neigh, scores[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)])
    keep = vals >= neigh
    ys, xs, vals = ys[keep], xs[keep], vals[keep]
    order = np.argsort(-vals)[:limit]
    return [Candidate(int(xs[i]), int(ys[i]), float(vals[i]), facing) for i in order]


def merge_close(cands, min_distance):
    """Keep the best candidate; drop any later one within min_distance in BOTH x and y of a kept one
    (same object matched at neighbouring positions or by both facing templates)."""
    kept = []
    for c in sorted(cands, key=lambda c: -c.score):
        if all(abs(c.x - k.x) > min_distance or abs(c.y - k.y) > min_distance for k in kept):
            kept.append(c)
    return kept


def best_score(scores):
    return float(scores.max()) if scores is not None and scores.size else 0.0


COARSE_MARGIN = 0.05      # gray pre-pass threshold = threshold - margin. Measured live (Perion, 145 lossless frames,
                          # 239 true colour hits): the gray score was never more than 0.005 below the colour score.
COARSE_MAX = 400          # more pre-pass candidates than this -> plain full colour search instead


def find(image, template, method, threshold, mask=None, gray=None, facing="", native=None, prepared=None):
    """Candidates >= threshold of the COLOUR template. With `gray` (the image in grayscale, full resolution) a
    grayscale pre-pass (~2x cheaper) proposes spots; each is then re-scored in colour at the real threshold, so every
    reported score is the colour score. (A half-resolution pre-pass was tried first and missed sharp live sprites.)
    Falls back to the full colour search with a mask or when the pre-pass is not selective.
    native / prepared (optional, both or neither): a native_match.NativeNorm and its Frame of `gray` for this
    detection. The pre-pass score map then comes from the native path INSTEAD of OpenCV's normalised match - never
    from both: OpenCV's match runs only for a template the native path returns None for (declined or not in use)."""
    th, tw = template.shape[:2]
    if gray is None or mask is not None:
        return peaks(score_map(image, template, method, mask=mask), threshold, facing)
    tg = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    s = native.score_map(prepared, tg) if (prepared is not None and method == cv2.TM_CCOEFF_NORMED) else None
    if s is None:
        s = score_map(gray, tg, method)
    pre = peaks(s, threshold - COARSE_MARGIN, limit=COARSE_MAX + 1)
    if len(pre) > COARSE_MAX:
        return peaks(score_map(image, template, method, mask=mask), threshold, facing)
    H, W = image.shape[:2]
    out, seen = [], set()
    for c in pre:
        x1, y1 = max(0, c.x - 2), max(0, c.y - 2)
        x2, y2 = min(W, c.x + tw + 2), min(H, c.y + th + 2)
        s = cv2.matchTemplate(image[y1:y2, x1:x2], template, method)
        _, v, _, (lx, ly) = cv2.minMaxLoc(s)
        pos = (x1 + lx, y1 + ly)
        if v >= threshold and pos not in seen:
            seen.add(pos); out.append(Candidate(pos[0], pos[1], float(v), facing))
    return sorted(out, key=lambda k: -k.score)
