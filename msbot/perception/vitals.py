"""HP/MP fill percentage from the calibrated bar regions (colour column votes, researched approach).

A column is 'filled' when at least max(2, min_column_fraction * rows) of its pixels have the bar colour:
  HP: red dominant   (R >= 130, R >= 1.5 G, R >= 1.5 B)
  MP: blue dominant  (B >= 110, B >= 1.25 R, B >= 1.15 G)
percent = 100 * (rightmost filled column + 1) / width. It measures the bar, it does not read the numbers.
A result is refused (EMPTY_OR_MISALIGNED) when no column is filled or the filled columns are not a contiguous bar
from the left edge (stray coloured pixels, wrong region)."""
import cv2
import numpy as np

from ..observation import Status, VitalObs

CONTIGUOUS_MIN = 0.9


def colour_mask(bar, kind):
    b, g, r = (bar[:, :, i].astype(np.int32) for i in range(3))
    if kind == "hp":
        bright = (r >= 130) & (r * 10 >= g * 15) & (r * 10 >= b * 15)
        dark_flash = (r >= 40) & (g * 4 <= r) & (b * 4 <= r)       # low-HP warning flash (live: BGR ~ 0, 2, 58)
        return bright | dark_flash
    return (b >= 110) & (b * 100 >= r * 125) & (b * 100 >= g * 115)


def is_drain_animation(bar):
    """After damage the game draws the lost HP as a pale pink trail (live: S ~83, V ~193, red hue) for a moment, with no
    solid red fill. Its length is the OLD value, so it must never be read as the current HP."""
    hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    pale = ((h <= 8) | (h >= 172)) & (s >= 50) & (s <= 130) & (v >= 140)
    return float(pale.mean()) >= 0.15


def looks_like_empty_bar(bar):
    """The game draws an empty bar as a light, unsaturated grey (live Perion frame at HP 0/162: S=0, median V 185).
    Darker HUD background (V ~63), the chat bar (coloured text) and game scenery all fail this test."""
    hsv = cv2.cvtColor(bar, cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1], hsv[..., 2]
    return float((s < 30).mean()) >= 0.95 and float(np.median(v)) >= 140 and float(np.percentile(v, 10)) >= 90


def bar_percent(frame, rect, kind, min_fraction=0.2):
    """(VitalObs | None, status, detail)."""
    if rect is None:
        return None, Status.NOT_CONFIGURED, f"{kind.upper()} bar region not calibrated"
    x1, y1, x2, y2 = (int(round(v)) for v in rect)
    h, w = frame.shape[:2]
    if x1 < 0 or y1 < 0 or x2 > w or y2 > h or x2 - x1 < 4 or y2 - y1 < 2:
        return None, Status.OUT_OF_FRAME, f"{kind.upper()} region {rect} does not fit the {w}x{h} frame"
    bar = frame[y1:y2, x1:x2]
    votes = colour_mask(bar, kind).sum(axis=0)
    need = max(2, int(bar.shape[0] * min_fraction))
    cols = np.nonzero(votes >= need)[0]
    if len(cols) == 0:
        if looks_like_empty_bar(bar):
            return VitalObs(0.0), Status.OK, "empty bar (grey, no fill)"
        if kind == "hp" and is_drain_animation(bar):
            return None, Status.EMPTY_OR_MISALIGNED, "HP bar is animating (pale damage trail, no solid fill): not read"
        return None, Status.EMPTY_OR_MISALIGNED, f"no {kind.upper()}-coloured column and not a grey empty bar (wrong region?)"
    last = int(cols[-1])
    contiguous = len(cols) / (last + 1)
    if contiguous < CONTIGUOUS_MIN or cols[0] > max(2, 0.05 * bar.shape[1]):
        return None, Status.EMPTY_OR_MISALIGNED, (f"coloured columns are not a bar from the left edge "
                                                  f"({len(cols)} of {last + 1}, first at {cols[0]})")
    pct = round(100.0 * (last + 1) / bar.shape[1], 1)
    return VitalObs(min(100.0, pct)), Status.OK, f"{last + 1}/{bar.shape[1]} columns"
