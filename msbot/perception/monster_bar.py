"""Monster HP bars (Gate C, 2026-11-22). A monster that is being fought is often NOT matched by its template: the
character's attack swing covers it and the monster's hit pose differs from its standing pose (recorded session
20261121-204904, frames 285-305: the stump at +50 px was matched in ~1 of 4 frames). Its HP bar, however, is drawn
above it in every one of those frames. The bar has a distinctive double border (measured, rows top to bottom):

    dark, light, dark, <fill: green / dark / red rows>, dark, light, dark      (10 rows, ~50 px wide)

A bar seen in THIS frame is fresh evidence that a (damaged) monster is alive at that x. Pure NumPy, no templates."""
import numpy as np

DARK = 45                    # max channel below this = border pixel
MIN_W, MAX_W = 30, 90        # bar width in px (measured ~50)
H = 10                       # outer border to outer border


def find_bars(frame, rect=None):
    """[(cx, top_y, width)] of monster HP bars in frame (BGR), optionally limited to rect (x1, y1, x2, y2)."""
    x0, y0 = 0, 0
    img = frame
    if rect is not None:
        x1, y1, x2, y2 = (int(v) for v in rect)
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
        if x2 - x1 < MIN_W or y2 - y1 < H:
            return []
        img, x0, y0 = frame[y1:y2, x1:x2], x1, y1
    d = img.max(axis=2) < DARK                                   # dark mask
    n = d.shape[0] - (H - 1)
    if n <= 0:
        return []
    pat = (d[0:n] & ~d[1:n + 1] & d[2:n + 2] & d[7:n + 7] & ~d[8:n + 8] & d[9:n + 9])   # per column: the borders
    out = []
    for r in np.flatnonzero(pat.any(axis=1)):
        row = pat[r].astype(np.int8)
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
        for a, b in zip(edges[::2], edges[1::2]):
            if MIN_W <= b - a <= MAX_W:
                out.append((x0 + (a + b - 1) / 2.0, y0 + int(r), int(b - a)))
    merged = []                                                  # one bar may match on adjacent rows: keep one
    for cx, ty, w in sorted(out, key=lambda t: (t[1], t[0])):
        if not any(abs(cx - m[0]) < 10 and abs(ty - m[1]) <= 2 for m in merged):
            merged.append((cx, ty, w))
    return merged
