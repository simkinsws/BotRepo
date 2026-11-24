"""Quick monster setup (2026-11-22): ONE small drag on the monster's most distinctive part; the rest is automatic.

Why not a single click (tried and measured, recorded Perion frames, 10 simulated clicks on stumps): choosing the patch
automatically around a click found only ~22% of the stumps the hand-made template finds, with hundreds of false
detections - walking/hit poses change most parts of a monster, and the parts that do not change are usually
background at the monster's edge. The user's choice (e.g. the stump's eye) is what makes a template good.

Automatic parts (measured on the Perion profile):
  other facing  every hand-made right template is the exact mirror of the left one (match 1.000 for character, dark
                stump, stump, blue snail) -> mirrored
  feet          the monster stands on the character's ground (it must be near the character):
                feet_offset = character feet - patch top, checked for plausibility
  checks        the patch must not match many places on the frame (background-like); on newer live frames the
                patch is looked for again and the result reported (how often it is found)"""
import cv2
import numpy as np

from .matching import merge_close, peaks

THRESHOLD = 0.88            # the default monster threshold (MonsterConfig)
MAX_HITS = 8                # more matches on one frame than this = background-like patch
SIZE_RANGE = (4, 40)
NEAR_CHAR_X = 260           # the monster must be this close to the character for the feet to be taken from it
FEET_RANGE = (4, 150)


def hits(frame, t, threshold=THRESHOLD):
    """Places the patch matches on the frame (colour TM_CCOEFF_NORMED, merged like the monster detector)."""
    s = cv2.matchTemplate(frame, t, cv2.TM_CCOEFF_NORMED)
    return merge_close(peaks(s, threshold, "left"), 15)


def check_patch(frame, rect):
    """(template, reason): reason is None when usable."""
    x1, y1, x2, y2 = (int(v) for v in rect)
    w, h = x2 - x1, y2 - y1
    if not (SIZE_RANGE[0] <= w <= SIZE_RANGE[1] and SIZE_RANGE[0] <= h <= SIZE_RANGE[1]):
        return None, f"drag a SMALL box ({SIZE_RANGE[0]}-{SIZE_RANGE[1]} px; ~10x10 is best) on the monster's most " \
                     f"distinctive part, e.g. its eye (this one is {w}x{h})"
    t = frame[y1:y2, x1:x2].copy()
    if float(cv2.cvtColor(t, cv2.COLOR_BGR2GRAY).std()) < 12:
        return None, "that part is almost one flat colour - pick a detailed part (eye, face, pattern)"
    n = len(hits(frame, t))
    if n > MAX_HITS:
        return None, f"that patch matches {n} places on this frame (background-like) - pick a part only the monster has"
    return t, None


def feet_from_character(rect, char_feet_y, char_x, click_x):
    """Feet offset from the character's ground, or (None, reason)."""
    if char_feet_y is None:
        return None, "your character is not recognised on this frame (needed for the feet)"
    if abs(click_x - char_x) > NEAR_CHAR_X:
        return None, f"the monster is {abs(click_x - char_x):.0f} px from your character - pick one standing near you"
    off = int(round(char_feet_y - rect[1]))
    if not FEET_RANGE[0] <= off <= FEET_RANGE[1]:
        return None, f"feet offset {off} px is implausible - the monster may be on another level; pick one on your ground"
    return off, None


def found_rate(frames, t):
    """On how many of the (newer) frames the patch or its mirror is found at least once."""
    m = mirrored(t)
    return sum(1 for f in frames if hits(f, t) or hits(f, m)), len(frames)


def mirrored(t):
    return np.ascontiguousarray(t[:, ::-1])
