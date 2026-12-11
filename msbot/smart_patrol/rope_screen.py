"""READ-ONLY fine localisation of a rope / ladder on the GAME SCREEN, next to the character.

Coarse -> fine: the minimap + frozen geometry say WHICH rope and roughly WHERE (one minimap px ~ 16 screen px, the
marker moves in whole pixels); the screen says exactly where. A rope is a thin vertical structure: two vertical edges
2-10 px apart that stay present over many rows. In a narrow column window around the coarse estimate, each column's
vertical consistency V = share of rows with a strong horizontal intensity change; the rope = the best edge pair whose
both columns are consistent. Measured relative to the character in the SAME frame, so camera movement cancels out.
No training, no templates, no map-specific values. A hit is a visual candidate and can be a scenery edge."""
from dataclasses import dataclass

import cv2
import numpy as np

EDGE_T = 24.0          # |Sobel x| (grayscale) that counts as a strong vertical edge in a row
MIN_V = 0.55           # both edge columns must be strong in at least this share of the rows
MIN_ROWS = 20          # rows needed for a decision
MIN_RUN = 24           # the edge pair must be present in this many CONSECUTIVE rows (a rope is a long straight
                       # line; foliage / scenery edges are short) - generic, not map-specific
WIDTHS = range(2, 11)  # edge-pair distance (px): rope / ladder side lines


@dataclass(frozen=True)
class RopeHit:
    x: float           # screen x of the rope centre
    score: float       # min(V_left, V_right)
    width: int
    rows: int


def _longest_run(mask):
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def detect(image, center_x, rows, half_window=24, min_run=MIN_RUN):
    """image: BGR frame; center_x: coarse screen x; rows: iterable of (y0, y1) row ranges to use (e.g. above the
    head / below the feet, avoiding the character and its name tag). RopeHit or None."""
    h, w = image.shape[:2]
    x0, x1 = int(max(0, center_x - half_window)), int(min(w, center_x + half_window))
    if x1 - x0 < 12:
        return None
    bands = [(max(0, int(a)), min(h, int(b))) for a, b in rows]
    bands = [(a, b) for a, b in bands if b - a >= 4]
    if not bands or sum(b - a for a, b in bands) < MIN_ROWS:
        return None
    g = cv2.cvtColor(np.vstack([image[a:b, x0:x1] for a, b in bands]), cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    strong = gx > EDGE_T
    v = strong.mean(axis=0)                                          # vertical consistency per column
    best = None
    for d in WIDTHS:
        pair = np.minimum(v[:-d], v[d:])
        for i in np.flatnonzero(pair >= MIN_V):
            run = _longest_run(strong[:, i] & strong[:, i + d])
            if run < min_run:
                continue
            cx = x0 + i + d / 2.0
            key = (run, round(float(pair[i]), 2), -abs(cx - center_x))
            if best is None or key > best[0]:
                best = (key, RopeHit(cx, float(pair[i]), d, g.shape[0]))
    return None if best is None else best[1]


# ONE CLIMBABLE RULE (v016 N-b, 2026-12-11; poc_readiness/CLIMBABLE_ENTRY_SIMPLIFICATION.md 2.1 / 2.2): up and down
# entries use the same frozen edge-pair test (detect(): EDGE_T, MIN_V, MIN_RUN, WIDTHS unchanged); the direction only
# chooses the rows - above the head, or TOP_ROWS below the feet. The down-only special case is removed (a pair
# continuous over half of the band and its own fixed window: it never saw a ladder top, a leafy vine or a top under a
# platform). A reading is a HINT only: searched inside the controller's held-target uncertainty (Leg.window), it may
# choose where the first press is made; it never gates an entry and never counts as a traversal.
TOP_COARSE_UNCERTAINTY_MINIMAP_PX = 2.5    # the bare coarse prior's uncertainty: marker quantization (0.5) + the
#                                            registration x ambiguity (observed up to 2 minimap px)
TOP_ROWS = (32, 130)                       # band below the character's feet (client px), as before


def screen_x(player):
    """INV-78: the character's screen x for rope geometry - its physical position (PlayerObs.body_x, from the engine)
    when known, else the head-template centre (the behaviour before INV-78: profiles without a name tag, the first
    frames of a run, recorded observations without the field)."""
    b = getattr(player, "body_x", None)
    return player.x if b is None else b


def entry_hit(image, obs, offset, leg, scale):
    """Inspect the current frame at the planned rope entrance (client pixels): ONE rule, rows by direction. The search
    half-width is the leg's window (minimap px: the controller's held-target uncertainty); without one, a down entry
    searches the coarse prior's uncertainty and an up entry detect()'s own +-24 px (both as before)."""
    player = obs.player
    center = screen_x(player) + (leg.x + offset[0] - obs.marker[0]) * scale
    w = getattr(leg, "window", None)
    if leg.direction == "down":
        rows, w = [(player.feet_y + TOP_ROWS[0], player.feet_y + TOP_ROWS[1])], w or TOP_COARSE_UNCERTAINTY_MINIMAP_PX
    else:
        rows = [(player.box[1] - 150, player.box[1] - 4)]
    return detect(image, center, rows) if w is None else detect(image, center, rows, half_window=w * scale)
