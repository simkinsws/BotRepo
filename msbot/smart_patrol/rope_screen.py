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


# TOP ENTRY (standing above a rope, about to climb down) - criteria kept separate from the general detect():
# 1) the coarse centre (marker + registration offset, x scale) is uncertain by the marker quantization (0.5 minimap
#    px) plus the registration x ambiguity (observed up to 2 minimap px; offsets 0 and 2 both occur), so the search
#    must cover that whole range instead of the general +-24 px (live runs 2026-11-29: the real rope lay ~30 px from
#    the coarse centre and a scenery edge inside the narrow window was returned);
# 2) seen from its top, a rope hangs through the band below the floor as ONE continuous line; scenery / cliff
#    texture edges are short. The edge pair must therefore be continuous over at least TOP_RUN_FRACTION of the band.
# Both are physical / measurement arguments, not map-specific values. Bottom entries keep the general criteria.
TOP_COARSE_UNCERTAINTY_MINIMAP_PX = 2.5
TOP_RUN_FRACTION = 0.5
TOP_ROWS = (32, 130)                       # band below the character's feet (client px), as before


def screen_x(player):
    """INV-78: the character's screen x for rope geometry - its physical position (PlayerObs.body_x, from the engine)
    when known, else the head-template centre (the behaviour before INV-78: profiles without a name tag, the first
    frames of a run, recorded observations without the field)."""
    b = getattr(player, "body_x", None)
    return player.x if b is None else b


def top_entry_hit(image, obs, offset, leg, scale):
    """Top entry with the frozen rope criteria. The search half-width is the coarse uncertainty, or the leg's own narrower
    window when the controller has a self-calibrated estimate (Leg.window, minimap px). 2026-11-30: the ladder rule of
    d93ffcc was removed - it relied on one ladder sprite and paired tree-bark texture on a second map (O5)."""
    player = obs.player
    center = screen_x(player) + (leg.x + offset[0] - obs.marker[0]) * scale
    a, b = player.feet_y + TOP_ROWS[0], player.feet_y + TOP_ROWS[1]
    rows = int(min(image.shape[0], b) - max(0, a))
    half = (getattr(leg, "window", None) or TOP_COARSE_UNCERTAINTY_MINIMAP_PX) * scale
    return detect(image, center, [(a, b)], half_window=half, min_run=max(MIN_RUN, int(TOP_RUN_FRACTION * rows)))


def entry_hit(image, obs, offset, leg, scale):
    """Inspect the current frame at the planned rope entrance. Coordinates are client pixels."""
    if leg.direction == "down":
        return top_entry_hit(image, obs, offset, leg, scale)
    player = obs.player
    center = screen_x(player) + (leg.x + offset[0] - obs.marker[0]) * scale
    rows = [(player.box[1] - 150, player.box[1] - 4)]
    return detect(image, center, rows)
