"""Per-map values learned while the bot runs, so a new map needs no hand-measured constants (2026-11-22).

MapScaleMeter  screen px per minimap px. The camera follows the character, so the ground slides on screen; the
               character's movement in the world = its screen movement - the ground's screen movement (phase
               correlation of a strip of ground below the feet). Divided by the minimap marker's movement over a
               walk of >= MIN_MARKER px. Validated on recorded Perion runs: ~16 (two independent methods: ground
               correlation 16.0, landmark tracking 16.4) - the earlier hand value 9.5 was wrong.
BarHeightLearner  HP-bar top -> monster feet, PER MONSTER TYPE (a taller monster has its bar higher): learned from
               frames where a bar and the monster's template match coincide (Perion stumps: 80 px, 93 pairs)."""
import statistics

import cv2
import numpy as np

STRIP_TOP, STRIP_BOTTOM = 22, 62        # ground rows below the feet (the name tag sits at feet+2..+17)
UI_BOTTOM = 80                          # never use the bottom UI bar
MAX_DT = 0.35                           # consecutive frames further apart than this break a walk segment
MIN_RESPONSE = 0.15                     # weaker phase correlation = unreliable (flat/featureless ground)
MIN_MARKER, MIN_WORLD = 12.0, 60.0      # a segment is used once the marker moved this far (and the world this far)
SCALE_RANGE = (4.0, 40.0)               # anything outside is not a plausible minimap scale
MIN_SAMPLES = 3


class MapScaleMeter:
    def __init__(self):
        self.samples = []; self._prev = None; self._world = 0.0; self._mk = 0.0

    def reset(self):
        self.samples = []; self._break()

    def _break(self):
        self._prev = None; self._world = 0.0; self._mk = 0.0

    @property
    def estimate(self):
        """(screen px per minimap px, number of walk segments) or (None, n)."""
        n = len(self.samples)
        return (round(statistics.median(self.samples), 2), n) if n >= MIN_SAMPLES else (None, n)

    def feed(self, t, img, player_x, feet_y, marker_x, cols=None):
        """One frame (BGR or grayscale). Any missing input breaks the current walk segment. The same screen rows
        (below the previous feet) are compared in both frames. cols=(x0, x1) limits the columns (tests on crops)."""
        if img is None or player_x is None or marker_x is None:
            self._break(); return
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        cur = (t, gray, player_x, feet_y, marker_x)
        prev, self._prev = self._prev, cur
        if prev is None:
            return
        pt, pgray, px, pfeet, pm = prev
        h = gray.shape[0]
        y0, y1 = int(pfeet + STRIP_TOP), min(int(pfeet + STRIP_BOTTOM), h - UI_BOTTOM)
        if t - pt > MAX_DT or abs(feet_y - pfeet) > 3 or y1 - y0 < 20 or pgray.shape != gray.shape:
            self._world = self._mk = 0.0; return
        x0, x1 = cols if cols is not None else (0, gray.shape[1])
        a, b = np.float32(pgray[y0:y1, x0:x1]), np.float32(gray[y0:y1, x0:x1])
        win = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
        (sx, _), resp = cv2.phaseCorrelate(a, b, win)
        if resp < MIN_RESPONSE:
            self._world = self._mk = 0.0; return
        self._world += (player_x - px) - sx          # character's world movement (screen move - ground move)
        self._mk += marker_x - pm
        if abs(self._mk) >= MIN_MARKER:
            s = self._world / self._mk
            if abs(self._world) >= MIN_WORLD and SCALE_RANGE[0] <= s <= SCALE_RANGE[1]:
                self.samples.append(s)
                del self.samples[:-50]
            self._world = self._mk = 0.0


PAIR_DX = 15                            # bar centre within this of a template match = that monster's bar
OFFSET_RANGE = (30, 220)
MIN_PAIRS, MAX_MAD = 8, 6.0


class BarHeightLearner:
    def __init__(self):
        self.samples = {}                # monster name -> [bar top -> feet]

    def feed(self, bars, monsters):
        """bars: [(cx, top)], monsters: fresh MonsterObs of the same frame."""
        for cx, top in bars:
            near = [m for m in monsters if abs(m.x - cx) <= PAIR_DX]
            if len(near) == 1:                       # unambiguous pair only
                off = near[0].feet_y - top
                if OFFSET_RANGE[0] <= off <= OFFSET_RANGE[1]:
                    lst = self.samples.setdefault(near[0].name, []); lst.append(off); del lst[:-200]

    def learned(self):
        """{name: (offset, n)} for monster types with enough consistent pairs."""
        out = {}
        for name, s in self.samples.items():
            if len(s) >= MIN_PAIRS:
                med = statistics.median(s)
                if statistics.median(abs(v - med) for v in s) <= MAX_MAD:
                    out[name] = (int(round(med)), len(s))
        return out
