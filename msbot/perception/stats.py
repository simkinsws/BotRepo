"""Character statistics read from the game's own status bar (F-15 / R5): EXP, EXP percentage and level.

What is read, and from what:
- the 'EXP.' label and the text right of it, 'NNNN[PP.PP%]' (white 5x7 pixel digits, green brackets);
- the 'LV.' label and the orange level tiles right of it (one 11x13 tile per digit).
Both are the client's fixed UI art, drawn 1:1 in the bottom status bar. Nothing character-specific is read (no name,
job, appearance or colour of the character). Mesos are not on the status bar, so they are not read.

How: each label is found by template matching in the bottom fifth of the frame. The text is cut into glyphs at empty
columns, and every glyph must match a reference bitmap EXACTLY (`assets/stats/glyphs.json`, cut from recorded game
frames; its `sources` name them). A glyph without an exact match, a malformed string, or a label that is not found
gives None for that value: a value is either read with certainty or absent, never guessed. CPU-only and in RAM;
nothing is written anywhere.

Level tiles: references exist for every digit 0-9 (`glyphs.json` "tile": 0, 1, 8, 9 from recordings; 2-7 from the
user's lab-client level captures of 2026-12-06), so every level 1-250 can read. The row must also sit where the
client draws it (centred, `TILE_CENTRE2`) with the plain dark-grey box on both sides; see `level_tiles` for which
covers that is shown to reject.

Scale: the label templates and glyphs are the client's art at 1:1. A resized or DPI-scaled capture finds no label or
no exact glyph, so every value reads None (fails closed).

`ExpTracker` turns a sequence of readings into session figures (EXP gained, EXP/hour, levels gained) that survive the
level-up reset of the EXP counter; see its docstring for exactly what it accounts, what it excludes and when the
figures are only partial."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..observation import Status

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "stats"
BAND_FRAC = 0.2          # the status bar lies in the bottom fifth of the client frame
LABEL_MIN = 0.85         # label template score (TM_CCOEFF_NORMED); recorded frames 0.94-1.00
LABEL_SECOND_MAX = 0.75  # the best other position (beyond 3 px) stays below this: the label is unique (recorded <= 0.53)
WHITE_MIN = 160          # glyph pixel: min(B, G, R) >= this (recorded digits 248-255 on a 43-100 background)
GREEN_EXCESS = 20        # bracket pixel: G - max(B, R) >= this and G >= 90
TEXT_SPAN = 120          # px right of the EXP label that may hold the text
TEXT_FIRST_GAP = 4       # the first glyph starts within this many px of the label's right edge: recorded 2, and 3 for
                         # a leading '1' (narrow, drawn 1 px into its cell); a vanished leading glyph leaves >= 8
TEXT_MAX_GAP = 4         # empty columns allowed between two glyphs: recorded 1-4 (4 between two '1's, e.g. the
                         # step1-probe video, frame 3174). A vanished '1' leaves >= 7 and a vanished '.' >= 5, so the
                         # text breaks there; 4 is the only value that admits every recorded gap and still breaks
GLYPH_TOP, GLYPH_ROWS = 4, 7   # glyph rows relative to the EXP label template's top
TILE_SPAN = 42           # px right of the LV label that hold the level tiles (3 tiles = 35 px)
TILE_LIT = 140           # a tile column has >= 8 pixels with V >= this
TILE_BG_V = 140          # outside the tiles no pixel of the span may reach this V (plain box background; recorded <= 86
                         # on 22,394 video frames). The only check on each tile's 1 px shadow column (BOX_* skip it)
TILE_W = (10, 12)        # one level tile: 11 x 13 px in every recording
TILE_H = (12, 14)
TILE_PITCH = (11, 13)    # left edge to left edge of adjacent tiles (recorded 12)
TILE_CENTRE2 = (39, 41)  # the row is centred: first tile's left + last tile's right edge, in px right of the LV label
                         # (twice the row centre). RECORDED: 39 on the lab client for 1 tile at +14, 2 tiles at
                         # +8/+20 and 3 tiles at +2/+14/+26 (3 tiles on the videos, all three on the user's level
                         # captures), and 41 on the other client (1 tile at +15). DERIVED, not recorded: the other
                         # client's 2- and 3-tile rows (+9, +3). No part of a recorded row left by one cover from one
                         # side is centred. For a derived row that holds only if the client really centres it; a cover
                         # is then rejected by the box colour (BOX_GREY, BOX_V) unless it looks like the box itself.
BOX_GREY = 30            # beside the row (except each tile's own 1 px shadow) every pixel is grey: brightest minus
                         # darkest channel <= this. Recorded <= 19 (video), 0 (other client); the recorded tooltip
                         # over the box gives 44
BOX_V = (4, 70)          # ... and its brightest channel lies in this range: recorded 6-48 (video), 27-43 (other client)
LEVEL_MAX = 250
EXP_TEXT = re.compile(r"^(0|[1-9][0-9]{0,9})\[([0-9]{1,2})\.([0-9]{2})%\]$")


@dataclass(frozen=True)
class StatsReading:
    """One frame. A value is present only when it was read with certainty; otherwise None."""
    exp: int | None
    pct_h: int | None         # EXP percentage in hundredths of a percent, as displayed (0.05 % -> 5)
    level: int | None
    status: Status            # OK when exp and the percentage were read (the level is independent)
    detail: str

    @property
    def exp_pct(self):
        return None if self.pct_h is None else self.pct_h / 100.0


def _rows(bitmap):
    return "/".join("".join("#" if v else "." for v in row) for row in bitmap)


def load_glyphs(path=None):
    """({bitmap: char} for the EXP text, {(bitmap, offset): digit} for the level tiles)."""
    data = json.loads(Path(path or ASSETS / "glyphs.json").read_text(encoding="utf-8"))
    small = {"/".join(g["rows"]): ch for ch, g in data["small"].items()}
    tile = {("/".join(g["rows"]), tuple(g["offset"])): ch for ch, g in data["tile"].items()}
    if len(small) != len(data["small"]) or len(tile) != len(data["tile"]):
        raise ValueError("glyphs.json: two characters share one bitmap")
    return small, tile


def _template(name):
    t = cv2.imread(str(ASSETS / name), cv2.IMREAD_GRAYSCALE)
    if t is None:
        raise FileNotFoundError(f"stats label template missing: {ASSETS / name}")
    return t


def find_label(gray, tpl, near=None):
    """(score, second, (x, y) | None) of a label in a grayscale image. With `near` (x, y), a +-2 px window around it
    is tried first; a hit there reports second 0.0 (uniqueness was established by the full search that found it)."""
    th, tw = tpl.shape
    h, w = gray.shape
    if near is not None:
        x, y = near
        x0, y0, x1, y1 = max(0, x - 2), max(0, y - 2), min(w, x + tw + 2), min(h, y + th + 2)
        if x1 - x0 >= tw and y1 - y0 >= th:
            sc = cv2.matchTemplate(gray[y0:y1, x0:x1], tpl, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(sc)
            if mx >= LABEL_MIN:
                return float(mx), 0.0, (x0 + loc[0], y0 + loc[1])
    if h < th or w < tw:
        return 0.0, 0.0, None
    sc = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(sc)
    x, y = loc
    sc[max(0, y - 3):y + 4, max(0, x - 3):x + 4] = -1.0
    return float(mx), float(sc.max()), (x, y)


def exp_glyphs(frame, label_xy, label_shape):
    """The inked column runs right of the EXP label: [(x, width, kind, bitmap)], kind 'white' (bitmap = its 7 glyph
    rows), 'green' (a bracket) or 'bad' (mixed colours, or white ink above / below the glyph rows)."""
    lx, ly = label_xy
    th, tw = label_shape
    x0 = lx + tw
    crop = frame[ly:ly + th, x0:min(frame.shape[1], x0 + TEXT_SPAN), :3]
    if crop.shape[0] < th or crop.shape[1] == 0:
        return []
    c = crop.astype(np.int16)
    white = c.min(axis=2) >= WHITE_MIN
    green = ((c[..., 1] - np.maximum(c[..., 0], c[..., 2])) >= GREEN_EXCESS) & (c[..., 1] >= 90)
    ink = (white | green).any(axis=0)
    runs, i, n = [], 0, len(ink)
    while i < n:
        if not ink[i]:
            i += 1
            continue
        j = i
        while j < n and ink[j]:
            j += 1
        w, g = white[:, i:j], green[:, i:j]
        if w.any() and g.any():
            kind, bm = "bad", None
        elif w.any():
            off = w[:GLYPH_TOP].any() or w[GLYPH_TOP + GLYPH_ROWS:].any()
            kind, bm = ("bad", None) if off else ("white", _rows(w[GLYPH_TOP:GLYPH_TOP + GLYPH_ROWS]))
        else:
            kind, bm = ("green", None) if j - i <= 3 and int(g.any(axis=1).sum()) >= 5 else ("bad", None)
        runs.append((x0 + i, j - i, kind, bm))
        i = j
    return runs


def parse_exp_text(runs, small_glyphs, text_x0):
    """(exp, pct_hundredths, text) or (None, None, reason). The text must start right at the label (text_x0) and
    read exactly 'EXP[PP.PP%]' before its gap; whatever follows a gap is not part of it."""
    if not runs:
        return None, None, "no text right of the EXP label"
    if runs[0][0] - text_x0 > TEXT_FIRST_GAP:
        return None, None, "no text next to the EXP label"
    text, prev_end, brackets = "", None, 0
    for x, w, kind, bm in runs:
        if prev_end is not None and x - prev_end > TEXT_MAX_GAP:
            break
        prev_end = x + w
        if kind == "bad":
            return None, None, f"unreadable mark at x={x}"
        if kind == "green":
            text += "[" if brackets == 0 else "]"
            brackets += 1
            if brackets == 2:
                break
            continue
        ch = small_glyphs.get(bm)
        if ch is None:
            return None, None, f"unknown glyph at x={x}"
        text += ch
    m = EXP_TEXT.match(text)
    if not m:
        return None, None, f"text {text!r} is not 'EXP[PP.PP%]'"
    return int(m.group(1)), int(m.group(2)) * 100 + int(m.group(3)), text


def tile_cells(crop):
    """The runs of lit columns in a BGR crop of the level box, [(i, j, height, bitmap, offset)] (columns i..j-1;
    height = lit rows; bitmap = the run's light strokes cropped to their box; offset = that box's position in the run,
    x from its first column, y from its first lit row), or None when a run holds no lit row or no light stroke.
    `level_tiles` reads frames with it and the reference build (poc_readiness/r5/build_glyphs.py) cuts the tile
    references with it, so a reference is cut exactly as a frame is read."""
    hsv = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_BGR2HSV)
    sat, val = hsv[..., 1].astype(np.int16), hsv[..., 2].astype(np.int16)
    lit = val >= TILE_LIT
    stroke = (sat <= 120) & (val >= 230)
    cols = lit.sum(axis=0) >= 8
    cells, i, n = [], 0, len(cols)
    while i < n:
        if not cols[i]:
            i += 1
            continue
        j = i
        while j < n and cols[j]:
            j += 1
        rows = np.nonzero(lit[:, i:j].sum(axis=1) >= 3)[0]
        ys, xs = np.nonzero(stroke[:, i:j])
        if len(rows) == 0 or len(ys) == 0:
            return None
        bm = _rows(stroke[ys.min():ys.max() + 1, i + xs.min():i + xs.max() + 1])
        cells.append((i, j, int(rows.max() - rows.min() + 1), bm, (int(xs.min()), int(ys.min() - rows.min()))))
        i = j
    return cells


def level_tiles(frame, label_xy, label_shape):
    """[(x, bitmap, offset)] of the level tiles right of the LV label (bitmap = the tile's light strokes cropped to
    their box; offset = that box's position in the tile), or None when the span is not ONE anchored row of tiles:
    every tile 11 x 13, adjacent tiles one pitch apart, the row centred where the client draws it (TILE_CENTRE2), and
    the plain dark-grey box on both sides of it (TILE_BG_V, BOX_GREY, BOX_V). Shown to give None, not a shorter level:
    covers that hide tiles of the recorded rows; coloured (tooltip), black or lighter covers beside any row. Not
    detectable: a cover that itself looks like the dark-grey box, over a row the client does not centre (the lab
    client's 1-, 2- and 3-tile rows are all recorded centred; see TILE_CENTRE2)."""
    lx, ly = label_xy
    th, tw = label_shape
    x0, y0 = lx + tw, max(0, ly - 2)
    crop = frame[y0:ly + th + 2, x0:min(frame.shape[1], x0 + TILE_SPAN), :3]
    if crop.size == 0:
        return None
    cells = tile_cells(crop)
    if cells is None:
        return None
    if any(not (TILE_W[0] <= j - i <= TILE_W[1] and TILE_H[0] <= h <= TILE_H[1]) for i, j, h, _, _ in cells):
        return None
    tiles = [(x0 + i, bm, off) for i, _, _, bm, off in cells]
    spans = [(i, j) for i, j, _, _, _ in cells]
    n = crop.shape[1]
    val = cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_BGR2HSV)[..., 2].astype(np.int16)
    if any(not TILE_PITCH[0] <= b[0] - a[0] <= TILE_PITCH[1] for a, b in zip(tiles, tiles[1:])):
        return None
    if not tiles:
        return tiles
    outside = np.ones(n, bool)
    for i, j in spans:
        outside[i:j] = False
    if (val[:, outside] >= TILE_BG_V).any():
        return None                                   # something light beside the tiles: not the plain box
    box = outside.copy()
    for i, j in spans:
        box[j:j + 1] = False                          # each tile's own 1 px shadow (dark red in the lab client)
    c = crop[:, box].astype(np.int16)
    hi = c.max(axis=-1)
    if ((hi - c.min(axis=-1)) > BOX_GREY).any() or ((hi < BOX_V[0]) | (hi > BOX_V[1])).any():
        return None                                   # coloured, black or grey cover beside the row: not the box
    if not TILE_CENTRE2[0] <= spans[0][0] + spans[-1][1] <= TILE_CENTRE2[1]:
        return None                                   # off-centre: a tile is missing (covered, dimmed) or misplaced
    return tiles


def parse_level(tiles, tile_glyphs):
    """(level, digits) or (None, reason)."""
    if tiles is None:
        return None, "level tiles not well formed"
    if not 1 <= len(tiles) <= 3:
        return None, f"{len(tiles)} level tiles"
    digits = ""
    for x, bm, off in tiles:
        ch = tile_glyphs.get((bm, off))
        if ch is None:
            return None, f"level digit at x={x} has no recorded reference"
        digits += ch
    if digits[0] == "0" or not 1 <= int(digits) <= LEVEL_MAX:
        return None, f"level {digits!r} out of range"
    return int(digits), digits


class StatsReader:
    """Reads one frame at a time. Between frames it keeps only the two label positions, re-checked on every frame."""

    def __init__(self, glyphs_path=None):
        self.small, self.tile = load_glyphs(glyphs_path)
        self.exp_tpl = _template("exp_label.png")
        self.lv_tpl = _template("lv_label.png")
        self._exp_at = self._lv_at = None

    def _locate(self, gray, y0, tpl, prev):
        near = None if prev is None else (prev[0], prev[1] - y0)
        score, second, at = find_label(gray, tpl, near)
        if at is None or score < LABEL_MIN or second >= LABEL_SECOND_MAX:
            return None, f"{score:.2f}, other {second:.2f}"
        return (at[0], at[1] + y0), ""

    def read(self, frame):
        if frame is None or frame.ndim != 3 or frame.shape[0] < 60 or frame.shape[1] < 200:
            return StatsReading(None, None, None, Status.SKIPPED, "no usable frame")
        y0 = int(frame.shape[0] * (1 - BAND_FRAC))
        gray = cv2.cvtColor(np.ascontiguousarray(frame[y0:, :, :3]), cv2.COLOR_BGR2GRAY)
        self._lv_at, why = self._locate(gray, y0, self.lv_tpl, self._lv_at)
        if self._lv_at is None:
            level, ldetail = None, f"LV label not found ({why})"
        else:
            level, ldetail = parse_level(level_tiles(frame, self._lv_at, self.lv_tpl.shape), self.tile)
        self._exp_at, why = self._locate(gray, y0, self.exp_tpl, self._exp_at)
        if self._exp_at is None:
            return StatsReading(None, None, level, Status.NOT_FOUND, f"EXP label not found ({why}); level {ldetail}")
        runs = exp_glyphs(frame, self._exp_at, self.exp_tpl.shape)
        exp, pct_h, edetail = parse_exp_text(runs, self.small, self._exp_at[0] + self.exp_tpl.shape[1])
        if exp is None:
            return StatsReading(None, None, level, Status.NOT_FOUND, f"EXP {edetail}; level {ldetail}")
        return StatsReading(exp, pct_h, level, Status.OK, f"EXP {edetail}; level {ldetail}")


# ------------------------------------------------------------------------------------------------- session figures

LEVELUP_DROP_H = 5000    # without a usable level: an EXP % fall of >= 50.00 points is taken as ONE level-up (inferred)
GAP_MAX_S = 5.0          # without a usable level: a rise or a fall counts only between confirmed readings <= this
                         # far apart (last read of the one -> first read of the next). "Usable": read on both sides,
                         # and not the first step after an excluded stretch (whose level is not used)
ASSUME_SAME_LEVEL = "same level across a rise read without the level"
ASSUME_LEVEL_UP = "one level-up inferred from an EXP % fall read without the level"
ASSUME_GAP_EXCLUDED = "stretches that could not be accounted are excluded (their EXP is unknown)"


def need_bounds(exp, pct_h):
    """(lo, hi) integer bounds of the EXP the current level needs, from one displayed (exp, percentage); hi None =
    unbounded; None when no requirement fits the pair (e.g. 0 [0.05%]). The display rounds to 0.01 (recorded: 77 of
    1,242 shows 6.20, 7 of 92 shows 7.61); truncation is admitted too, so the true value lies in [pct - 0.005,
    pct + 0.01). ASSUMED: the displayed percentage is taken against the same requirement as the level-up threshold
    (consistent with every recording: the bounds of all level-100 readings meet, and the other client's 827 [98.45%]
    and 835 [99.40%] both give 840); no level-up was recorded, so this is not observed directly."""
    lo = max(10000 * exp // (pct_h + 1) + 1, exp + 1)
    hi = None if pct_h == 0 else (20000 * exp) // (2 * pct_h - 1)
    return None if hi is not None and lo > hi else (lo, hi)


def _meet(a, b):
    """The intersection of two need bounds; None when they do not meet or either is None."""
    if a is None or b is None:
        return None
    hi = b[1] if a[1] is None else a[1] if b[1] is None else min(a[1], b[1])
    lo = max(a[0], b[0])
    return None if hi is not None and lo > hi else (lo, hi)


@dataclass(frozen=True)
class ExpSummary:
    elapsed_s: float              # first frame given to the tracker -> latest frame
    frames: int
    frames_read: int              # frames with EXP and percentage read
    frames_level: int             # frames with the level read
    start: tuple | None           # (level | None, exp, pct) of the first confirmed reading
    current: tuple | None         # the latest confirmed (level | None, exp, pct): the current EXP progress. Kept up to
                                  # date on every confirmed reading, also across excluded stretches
    exp_gained: int | None        # net session EXP, only when CERTAIN: exact, every step read, nothing assumed or
                                  # excluded; otherwise None (see exp_gained_range, accounted_range, assumptions)
    exp_gained_range: tuple | None  # (lo, hi) of the SESSION gain under the listed assumptions; lo == hi when exact.
                                  # None before a confirmed reading, and None once the summary is partial: the session
                                  # gain is then unknown, and no figure here bounds it
    accounted_range: tuple | None   # (lo, hi) summed over the ACCOUNTED stretches only, under the listed assumptions;
                                  # given whenever there is a confirmed reading. While partial it is NOT a bound on the
                                  # session gain (an excluded stretch may hold a death or any number of level-ups): show
                                  # it only labelled as the accounted part
    partial: bool                 # True once any stretch was excluded (until reset()): exp_gained_range,
                                  # exp_gained, levels_gained and exp_per_hour are None
    assumptions: tuple            # what exp_gained_range / accounted_range / levels_read + levels_inferred rest on
                                  # (ASSUME_*); () = none
    exp_per_hour: float | None    # exp_gained / elapsed time, only when exp_gained is given
    levels_gained: int | None     # level-ups, only when CERTAIN (all read from the tiles, nothing assumed or excluded)
    levels_read: int              # level-ups read from the tiles, in the ACCOUNTED stretches only (while partial, an
                                  # excluded stretch may hold more)
    levels_inferred: int          # level-ups taken from an EXP % fall without a usable level, in the ACCOUNTED
                                  # stretches only: LABELLED, not read
    unresolved: str | None        # why the last stretch was excluded (None: none was); the accounting went on after it
    excluded: int                 # stretches excluded from the figures


class ExpTracker:
    """Session figures from a sequence of `StatsReading`.

    A value is CONFIRMED when the same (exp, percentage) was read on `confirm` consecutive readings that carry it
    (readings without it are skipped). Its level is the level those readings agree on, or None (none read, or they
    disagree). Accounting runs between consecutive confirmed values P -> N:
    - both levels read, equal: N.exp - P.exp (a loss, e.g. a death, counts negative);
    - both levels read, N = P + 1 AND the EXP percentage fell: a level-up (read): (need - P.exp) + N.exp, with `need`
      bounded by every percentage confirmed at P's level (`need_bounds`). Exact when the bounds meet in one integer,
      otherwise only the range. A +1 level whose percentage did not fall is a contradiction (a level-up resets the
      EXP, so its percentage falls; review MAJOR 1): excluded as below. A real level-up excluded this way (one gain
      of more than the rest of the level, read in one step) only leaves a labelled partial figure;
    - a level not usable on either side (not read; or P's level after an exclusion, see below), only within
      GAP_MAX_S (else excluded), and each an ASSUMPTION:
      - exp and percentage both rose, with consistent need bounds: N.exp - P.exp (ASSUME_SAME_LEVEL);
      - the percentage fell by >= LEVELUP_DROP_H: ONE level-up (ASSUME_LEVEL_UP, counted in levels_inferred);
    - anything else (a level drop, two or more levels, a +1 level without a percentage fall, one value at two read
      levels, also when the value was re-confirmed without a level in between, a small fall without levels,
      inconsistent percentages): that stretch is EXCLUDED (ASSUME_GAP_EXCLUDED, counted in `excluded`, the reason in
      `unresolved`). Nothing of it counts, and the accounting resumes at N (user, 2026-12-06: unreadable stretches are
      acceptable, the figures recover once valid readings come back). N's level is not used for the next step (it
      takes the level-less rules).
    A level in doubt therefore never gives a read level-up: a level that contradicts the one before it is excluded,
    is not used for the next step, and a read +1 needs the percentage fall a real level-up shows. Not detectable: a
    +1 misread confirmed on the first value after a real EXP loss (a death: the percentage falls) reads like a
    level-up; the next correct level then reads as a level drop, so that step is excluded and the summary becomes
    partial, but the level-up already counted stays in levels_read.

    Figures. exp_gained, levels_gained and exp_per_hour only when CERTAIN: nothing assumed, nothing excluded.
    exp_gained_range: the session gain under the assumptions named in `assumptions`, only while nothing was excluded.
    Once a stretch is excluded the summary is PARTIAL (`partial`, until reset()): exp_gained_range is None too,
    because no figure bounds the session gain any more (an excluded stretch may hold a death or any number of
    level-ups); `accounted_range`, `levels_read` and `levels_inferred` then cover the accounted stretches only and
    must be shown as such, never as the session's gain.
    Exception: a level-less stretch of rises needs no assumption when the SAME level is read on the confirmed values
    just before and just after it (levels never fall, so no level-up happened inside it); every step in it is within
    GAP_MAX_S by the rule above. While such a stretch is still open, the assumption counts.

    Host requirements:
    - call reset() at every session start and character change (it clears everything). Not detectable otherwise: a
      change of character with both levels read and the same level (or one level higher) reads like a death (or a
      level-up);
    - feed readings at about 1 Hz or more. A step without a usable level counts only within GAP_MAX_S, so steady
      gaps longer than that between readable EXP texts exclude every such step; after an exclusion that is every
      step until one succeeds (the first step after it has no usable level), so nothing more is accounted meanwhile
      and the figures stay partial. Unknown on unreadable frames is acceptable; the accounting resumes with the
      first step that succeeds."""

    def __init__(self, confirm=2):
        self.confirm = confirm
        self.t0 = self.t_last = None
        self.frames = self.frames_read = self.frames_level = 0
        self._cand, self._cand_n, self._cand_levels, self._cand_t = None, 0, set(), None
        self.start = self.current = None     # (level, exp, pct_h, t)
        self.lo = self.hi = 0
        self.ups_read = self.ups_inferred = 0
        self.assumed = set()
        self._lv = None                      # level read on the last confirmed value that had one (None: unknown)
        self._open = False                   # since then a level-less stretch of rises, not yet verified
        self.need = None                     # need bounds of the current level
        self.unresolved = None               # why the last stretch was excluded
        self.excluded = 0                    # stretches excluded (the accounting resumed after each)
        self._untrusted = False              # the current value starts after an exclusion: its level is not used

    def update(self, t, reading):
        if self.t0 is None:
            self.t0 = t
        self.t_last = t
        self.frames += 1
        if reading.level is not None:
            self.frames_level += 1
        if reading.exp is None or reading.pct_h is None:
            return
        self.frames_read += 1
        key = (reading.exp, reading.pct_h)
        if self.current is not None and key == self.current[1:3]:
            self.current = self.current[:3] + (t,)       # the time the current value was last read
        if key != self._cand:
            self._cand, self._cand_n, self._cand_levels, self._cand_t = key, 0, set(), t
        self._cand_n += 1
        if reading.level is not None:
            self._cand_levels.add(reading.level)
        if self._cand_n == self.confirm:
            level = next(iter(self._cand_levels)) if len(self._cand_levels) == 1 else None
            self._accept((level, key[0], key[1], t))

    def _bound(self, exp, pct_h, fresh=False):
        b = need_bounds(exp, pct_h)
        self.need = b if fresh else _meet(self.need, b)
        return self.need is not None

    def _level_up(self, pexp, exp, inferred):
        if self.need is None:                            # only after an exclusion at an impossible value
            return "level-up after an inconsistent EXP percentage"
        nlo, nhi = self.need
        if nhi is None:
            return "level-up after a 0.00 % reading: the previous level's requirement is unbounded"
        self.lo += nlo - pexp + exp
        self.hi += nhi - pexp + exp
        if inferred:
            self.ups_inferred += 1
            self.assumed.add(ASSUME_LEVEL_UP)
        else:
            self.ups_read += 1
        return None

    def _accept(self, new):
        level, exp, pct_h, t = new
        if self.current is None:
            self.start = self.current = new
            self._lv = level
            if not self._bound(exp, pct_h, fresh=True):
                self._exclude("inconsistent EXP percentage", None, exp, pct_h)
            return
        plevel, pexp, ppct, pt = self.current
        self.current = new                               # the latest confirmed reading, whatever the accounting says
        known = None if self._untrusted else self._lv    # the level known before N (None: unknown or not used)
        if self._untrusted:
            plevel = None                                # the first step after an exclusion: P's level is not used
        if (exp, pct_h) == (pexp, ppct) and (level is None or known is None or level == known):
            if not self._untrusted:
                self._close(level)                       # the same value read again: nothing to account
            return
        saved = (self.lo, self.hi, self.ups_read, self.ups_inferred, set(self.assumed), self._open, self._lv,
                 self.need)
        gap = self._cand_t - pt                          # last read of P -> first read of N
        no_level = ("with the level not used (first step after an excluded stretch)" if self._untrusted
                    else "without a readable level")
        why, fresh = None, False
        if (exp, pct_h) == (pexp, ppct):                 # review minors 1 / 2: one value at two read levels (also with
            # a re-confirmation without a level in between) is no level-up: the level is in doubt
            why = f"EXP {exp} [{pct_h / 100:.2f}%] read at level {known} and at level {level}"
        elif level is not None and plevel is not None:
            if level == plevel:
                self.lo += exp - pexp
                self.hi += exp - pexp
            elif level == plevel + 1 and pct_h < ppct:
                why, fresh = self._level_up(pexp, exp, inferred=False), True
            elif level == plevel + 1:                    # review MAJOR 1: a level-up resets the EXP, so its % falls
                why = f"level {plevel} -> {level} while the EXP % did not fall ({ppct / 100:.2f} -> {pct_h / 100:.2f})"
            else:
                why = f"level {plevel} -> {level}"
        elif gap > GAP_MAX_S:
            why = f"EXP {pexp} [{ppct / 100:.2f}%] -> {exp} [{pct_h / 100:.2f}%] after {gap:.1f} s {no_level}"
        elif exp >= pexp and pct_h >= ppct and _meet(self.need, need_bounds(exp, pct_h)):
            self.lo += exp - pexp
            self.hi += exp - pexp
            if self._lv is None:
                self.assumed.add(ASSUME_SAME_LEVEL)
            else:
                self._open = True                        # verified if the same level is read at the stretch's end
        elif ppct - pct_h >= LEVELUP_DROP_H:
            if self._open:
                self.assumed.add(ASSUME_SAME_LEVEL)
            self._open, self._lv = False, None
            why, fresh = self._level_up(pexp, exp, inferred=True), True
        else:
            why = f"EXP {pexp} [{ppct / 100:.2f}%] -> {exp} [{pct_h / 100:.2f}%] {no_level}"
        if why is None and not self._bound(exp, pct_h, fresh):
            why = "inconsistent EXP percentage"
        if why is not None:
            self._exclude(why, saved, exp, pct_h)
            return
        self._untrusted = False
        self._close(level)

    def _exclude(self, why, saved, exp, pct_h):
        """A step that cannot be accounted (or an impossible first value): that stretch is EXCLUDED and the accounting
        resumes at the new value N (user, 2026-12-06: the figures recover once valid readings come back). Nothing of the
        step counts (its EXP, level-ups and assumptions are rolled back); a level-less stretch cut here stays an
        assumption; N's level is not used for the next step; the summary is partial from now on (until reset())."""
        if saved is not None:
            (self.lo, self.hi, self.ups_read, self.ups_inferred, self.assumed, self._open, self._lv,
             self.need) = saved
        if self._open:
            self.assumed.add(ASSUME_SAME_LEVEL)
        self.assumed.add(ASSUME_GAP_EXCLUDED)
        self.excluded += 1
        self.unresolved = why
        self._open = False
        if saved is not None:                            # a step (not the first value): N's level is not used next
            self._lv, self._untrusted = None, True
        self.need = need_bounds(exp, pct_h)

    def _close(self, level):
        """A confirmed value with a read level ends a level-less stretch: its rises are verified as same-level when
        this is the level read before the stretch; otherwise they stay an assumption."""
        if level is None:
            return
        if self._open and level != self._lv:
            self.assumed.add(ASSUME_SAME_LEVEL)
        self._open, self._lv = False, level

    def reset(self):
        """Session start or character change: clears everything (figures, exclusions, the distrusted level)."""
        self.__init__(self.confirm)

    def summary(self):
        elapsed = 0.0 if self.t0 is None else float(self.t_last - self.t0)
        ok = self.start is not None
        partial = self.excluded > 0
        assumed = self.assumed | ({ASSUME_SAME_LEVEL} if self._open else set())
        certain = ok and not assumed and not partial     # an exclusion is always an assumption as well
        exact = self.lo if certain and self.lo == self.hi else None
        accounted = (self.lo, self.hi) if ok else None

        def show(v):
            return None if v is None else (v[0], v[1], v[2] / 100.0)
        return ExpSummary(
            elapsed_s=elapsed, frames=self.frames, frames_read=self.frames_read, frames_level=self.frames_level,
            start=show(self.start), current=show(self.current), exp_gained=exact,
            exp_gained_range=None if partial else accounted, accounted_range=accounted, partial=partial,
            assumptions=tuple(sorted(assumed)),
            exp_per_hour=exact * 3600.0 / elapsed if exact is not None and elapsed > 0 else None,
            levels_gained=self.ups_read if certain else None, levels_read=self.ups_read,
            levels_inferred=self.ups_inferred, unresolved=self.unresolved if ok else "no confirmed EXP reading yet",
            excluded=self.excluded)
