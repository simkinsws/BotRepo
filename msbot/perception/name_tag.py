"""Optional character NAME TAG reference (Phase 3, approved 2026-11-26) - complementary to the head templates.

The name under the character stays visible when the face is not (climbing, back view, hit flash). It is matched in
grayscale (the tag box is translucent; the white text is what is stable - measured on 9 Cosmic + 3 Classic
recordings: 95-98 % of frames >= 0.80, 0 false matches). The bottom HUD rows are excluded: the HUD shows the same
name. The head result always wins when the head is matched directly; see engine._name_step."""
import cv2
import numpy as np

HUD_ROWS = 70          # bottom rows never searched: the status bar prints the character name too
TEXT_MIN = 170         # grey level of the name text (white) - used only to cut the template tight to the text


def find_name(frame, template, hud_rows=HUD_ROWS, rect=None):
    """Best match of the name template above the HUD: (score, (x1, y1, x2, y2)) or (0.0, None).
    rect=(x1, y1, x2, y2): search only there (e.g. under a directly matched head - much cheaper)."""
    if template is None:
        return 0.0, None
    t = template if template.ndim == 2 else cv2.cvtColor(template[..., :3], cv2.COLOR_BGR2GRAY)
    H, W = frame.shape[:2]
    x0, y0, x1, y1 = (0, 0, W, H) if rect is None else (max(0, int(rect[0])), max(0, int(rect[1])),
                                                         min(W, int(rect[2])), min(H, int(rect[3])))
    y1 = min(y1, max(t.shape[0], H - hud_rows))
    if y1 - y0 < t.shape[0] or x1 - x0 < t.shape[1]:
        return 0.0, None
    area = frame[y0:y1, x0:x1]
    g = area if area.ndim == 2 else cv2.cvtColor(area[..., :3], cv2.COLOR_BGR2GRAY)
    _, s, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED))
    return float(s), (x0 + x, y0 + y, x0 + x + t.shape[1], y0 + y + t.shape[0])


def tight_to_text(crop):
    """The user's selection cut down to the bounding box of the white text (less background in the template).
    Returns (crop, (dx1, dy1, dx2, dy2) inside the selection) or (None, None) when no text is found."""
    g = cv2.cvtColor(crop[..., :3], cv2.COLOR_BGR2GRAY)
    ys, xs = np.nonzero(g > TEXT_MIN)
    if len(xs) < 10:
        return None, None
    x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    return np.ascontiguousarray(crop[y1:y2, x1:x2, :3]), (x1, y1, x2, y2)


def centre(box):
    return (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
