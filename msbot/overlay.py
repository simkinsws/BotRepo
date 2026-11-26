"""Draw an Observation onto a copy of the frame (for the preview only; never fed back into perception)."""
import cv2

GREEN, RED, CYAN, YELLOW, ORANGE, GREY = (60, 220, 60), (60, 60, 255), (255, 255, 0), (0, 230, 255), (0, 140, 255), (150, 150, 150)
MAGENTA = (255, 0, 255)


def _label(img, text, x, y, col):
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)
    y = max(th + 4, y)
    cv2.rectangle(img, (x, y - th - 4), (x + tw + 4, y + 2), col, -1)
    cv2.putText(img, text, (x + 2, y - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)


def _dashed_vline(img, x, y1, y2, col, dash=10, width=2):
    for y in range(int(y1), int(y2), dash * 2):
        cv2.line(img, (x, y), (x, min(int(y2), y + dash)), col, width)


def _draw_bounds(out, o, farm):
    """Farming-area edges (display only): on the minimap as lines, on the game view at the ESTIMATED screen x
    (character x + minimap distance * map scale), or as an arrow at the screen side when the edge is off-screen."""
    lb, rb = farm.left_bound, farm.right_bound
    if (lb is None and rb is None) or o.minimap is None:
        return
    x1, y1, x2, y2 = (int(v) for v in o.minimap.rect)
    for b, by in ((lb, farm.left_bound_y), (rb, farm.right_bound_y)):
        if b is None:
            continue
        bx = int(round(x1 + b))
        if by is None:                                        # edges saved before heights existed: x only
            cv2.line(out, (bx, y1), (bx, y2), MAGENTA, 2)
        else:                                                 # a short post at the platform height
            cy = int(round(y1 + by))
            cv2.line(out, (bx, cy - 8), (bx, cy + 3), MAGENTA, 2)
    if lb is not None and rb is not None and farm.left_bound_y is not None and farm.right_bound_y is not None:
        cv2.line(out, (int(round(x1 + lb)), int(round(y1 + farm.left_bound_y))),
                 (int(round(x1 + rb)), int(round(y1 + farm.right_bound_y))), MAGENTA, 1)   # the farming platform
    if lb is not None:
        _label(out, "L", int(round(x1 + lb)) - 12, y2 + 14, MAGENTA)
    if rb is not None:
        _label(out, "R", int(round(x1 + rb)) + 2, y2 + 14, MAGENTA)
    p, m = o.player, o.marker
    if p is None or m is None:
        return
    h, w = out.shape[:2]
    for side, b in (("LEFT", lb), ("RIGHT", rb)):
        if b is None:
            continue
        dist = b - m[0]                                       # minimap px from the character to the edge
        sx = int(round(p.x + dist * farm.screen_px_per_minimap_px))
        text = f"{side} EDGE ({abs(dist):.0f} map px)"
        if 0 <= sx < w:
            _dashed_vline(out, sx, y2 + 20, h - 40, MAGENTA)
            _label(out, text, max(0, min(sx - 60, w - 170)), h - 46, MAGENTA)
        else:
            y = int(p.feet_y) - 70
            if sx < 0:
                cv2.arrowedLine(out, (40, y), (6, y), MAGENTA, 3, tipLength=0.5)
                _label(out, "<- " + text, 6, y - 8, MAGENTA)
            else:
                cv2.arrowedLine(out, (w - 40, y), (w - 6, y), MAGENTA, 3, tipLength=0.5)
                _label(out, text + " ->", w - 180, y - 8, MAGENTA)
    inside = (lb is None or m[0] >= lb - 1) and (rb is None or m[0] <= rb + 1)
    _label(out, "inside farming area" if inside else "OUTSIDE farming area", x1, y2 + 34, GREEN if inside else ORANGE)


def draw_observation(image, o, farm=None):
    out = image.copy()
    p = o.player
    if p is not None:
        x1, y1, x2, y2 = (int(v) for v in p.box)
        src = getattr(o, "player_source", "") or "head"
        col = GREEN if src == "head" else YELLOW                 # yellow: position from tracking or the name tag
        cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
        cv2.drawMarker(out, (int(p.x), int(p.feet_y)), col, cv2.MARKER_TILTED_CROSS, 12, 2)
        _label(out, f"ME [{src}] {p.facing} {p.confidence:.3f}", x1, y1 - 4, col)
    nb = getattr(o, "name_box", None)
    if nb is not None:                                           # optional name-tag reference (its own box)
        x1, y1, x2, y2 = (int(v) for v in nb)
        ok = o.name_score >= 0.80
        cv2.rectangle(out, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), CYAN if ok else GREY, 1)
        _label(out, f"NAME {o.name_score:.2f}", x1, y2 + 14, CYAN if ok else GREY)
    col = RED if o.monsters_fresh else GREY                 # grey = cached result from an earlier frame
    for m in o.monsters:
        x1, y1, x2, y2 = (int(v) for v in m.box)
        cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
        _label(out, f"{m.name} {m.confidence:.2f}", x1, y1 - 4, col)
    for b in getattr(o, "monster_bars", ()):                 # monster HP bars (Gate C evidence)
        x1, y1, x2, y2 = (int(v) for v in b.box)
        cv2.rectangle(out, (x1 - 2, y1 - 2), (x2 + 2, y2 + 2), ORANGE, 2)
    if o.minimap is not None:
        x1, y1, x2, y2 = (int(v) for v in o.minimap.rect)
        cv2.rectangle(out, (x1, y1), (x2, y2), CYAN if o.minimap.source != "previous" else GREY, 1)
        if o.marker is not None:
            cv2.circle(out, (int(x1 + o.marker[0]), int(y1 + o.marker[1])), 6, YELLOW, 2)
    if farm is not None:
        _draw_bounds(out, o, farm)
    if o.capture.value != "OK":
        _label(out, f"CAPTURE {o.capture.value}: {o.capture_detail}", 8, 24, ORANGE)
    return out
