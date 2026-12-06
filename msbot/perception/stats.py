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

`ExpTracker` turns a sequence of readings into session figures (GROSS EXP gained: a death's EXP loss is never
deducted; EXP/hour; levels gained; current level and EXP %) that survive the level-up reset of the EXP counter; see
its docstring for exactly what it accounts, what it does not, and when the figures are only partial (lower bounds)."""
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

LEVELUP_DROP_H = 5000    # an EXP % fall of >= 50.00 points is what a level-up shows (the EXP restarts near 0); a death
                         # costs a few points. A read +1 level counts only with this fall, or when the new value cannot
                         # lie at the previous level; a fall this large without a read +1 level is not determinable
GAP_MAX_S = 5.0          # a step whose EXP text went unread longer than this (last read of P -> first read of N) may
                         # hide a death and the gains before it: its visible gain counts only as a lower bound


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


def _per_hour(v, elapsed):
    return None if v is None or elapsed <= 0 else v * 3600.0 / elapsed


@dataclass(frozen=True)
class ExpSummary:
    """Session figures. GROSS EXP (user, 2026-12-06): the EXP earned, never reduced by a death's EXP loss.
    Show None as unknown, never as 0. While `partial`, every EXP and level figure is a lower bound ("at least")."""
    elapsed_s: float              # session duration: first reading given to the tracker -> `now` (default: the latest)
    frames: int
    frames_read: int              # frames with EXP and percentage read
    frames_level: int             # frames with the level read
    start: tuple | None           # (level | None, exp, pct) of the first confirmed reading
    current: tuple | None         # the latest confirmed (level | None, exp, pct): the current level and EXP %
    exp_gained: int | None        # gross session EXP, only when EXACT and COMPLETE (not partial, no range)
    exp_gained_range: tuple | None  # (lo, hi): lo <= gross EXP <= hi; a range only across a level-up whose requirement
                                  # the readings do not pin. hi None while partial: the stretches not accounted add an
                                  # unknown, non-negative amount. None before the first confirmed reading
    exp_per_hour: float | None    # exp_gained per hour of elapsed_s, only when exp_gained is given
    exp_per_hour_range: tuple | None  # exp_gained_range per hour of elapsed_s (hi None while partial)
    levels_gained: int | None     # verified level-ups, only when not partial
    levels_gained_min: int        # verified level-ups: the exact count unless partial, then a lower bound
    partial: bool                 # a stretch could not be accounted (until reset())
    excluded: int                 # stretches not (fully) accounted
    unresolved: str | None        # why the last such stretch was not accounted; None: none was


class ExpTracker:
    """Session figures from a sequence of `StatsReading`: GROSS EXP gained (the sum of verified positive increments;
    a loss, e.g. a death's EXP penalty, is never deducted and never counted), EXP/hour over the elapsed session time,
    levels gained, the current level and EXP %.

    A value is CONFIRMED when `confirm` consecutive readings that carry it give the same (exp, percentage) and agree on
    the level (readings without the EXP are skipped; a reading without the level agrees with any). Its level is the
    level read, or None. A level tile redrawn later than the EXP text by less than one reading therefore confirms the
    value at its new level. The tracker keeps the level L the next step is checked against and the need bounds of L
    (`need_bounds`, intersected over every value seen at L). Each step between consecutive confirmed values P -> N:
    - a value equal to P (re-confirmed after a transient, or with another level read on it): nothing changes, since
      a level-up resets the EXP; its level is used only when L is unknown;
    - N's read level is L + 1: a level-up, counted only when the EXP agrees (the percentage fell by >= LEVELUP_DROP_H,
      or N cannot lie at L: its need bounds do not meet L's). Gain (need - P.exp) + N.exp: exact when L's bounds meet
      in one integer, otherwise a range;
    - N's read level is L, or a level is not known on either side: the EXP decides. N must fit the same requirement
      (need bounds meet). A rise counts N.exp - P.exp; a fall of less than LEVELUP_DROP_H is a loss (a death): it
      counts 0 and the next step starts from N;
    - anything else is not determinable and is EXCLUDED: another level change (a drop, +2, a +1 the EXP contradicts:
      e.g. a level misread on the value after a death), a fall of >= LEVELUP_DROP_H without a read +1 (e.g. the level
      tile not yet redrawn at a level-up, or a level-up with the level unread), a value that does not fit one
      requirement, an impossible value. Nothing of it counts; L becomes N's read level, the need bounds N's own.
    A step longer than GAP_MAX_S counts its gain as above, but only as a lower bound (a death and the gains before it
    may hide in the gap); so does a loss with any reading between P and N (not confirmed, or without the EXP): the
    gain of a kill made just before the death may hide there.
    Gross EXP never decreases, so a stretch that is not accounted holds an unknown NON-NEGATIVE amount: the figures
    are then PARTIAL (until reset()): exp_gained, exp_per_hour and levels_gained are None and exp_gained_range has no
    upper end; its lower end and levels_gained_min stay valid lower bounds.

    ASSUMED (not observable): a step whose EXP rose, or that read a level-up, holds no loss (a death between kills
    read as one rise, or right after a level-up, would hide EXP); no single step <= GAP_MAX_S gains a whole level while
    both EXP and its percentage rise. Level-ups are verified on real values only in an assumed order (no recording
    holds one).

    Host requirements: call reset() at every session start and character change (not detectable: a change to a
    character of the same level, or one level higher, reads like a death or a level-up); feed readings at about 1 Hz
    or more (a value needs `confirm` readings, and a step over GAP_MAX_S counts only as a lower bound)."""

    def __init__(self, confirm=2):
        self.confirm = confirm
        self.t0 = self.t_last = None
        self.frames = self.frames_read = self.frames_level = 0
        self._cand, self._cand_n, self._cand_level, self._cand_t = None, 0, None, None
        self._since = 0                      # readings since the current value was last read
        self._cand_after = 0                 # readings between the current value's last read and the candidate's first
        self.start = self.current = None     # (level, exp, pct_h, t): t = when the value was last read
        self.lo, self.hi = 0, 0              # gross EXP of the accounted steps; hi None once partial
        self.ups = 0                         # verified level-ups
        self.lv = None                       # the level the next step is checked against (None: unknown)
        self.need = None                     # need bounds of that level
        self.excluded = 0
        self.unresolved = None

    def update(self, t, reading):
        if self.t0 is None:
            self.t0 = t
        self.t_last = t
        self.frames += 1
        self._since += 1
        if reading.level is not None:
            self.frames_level += 1
        if reading.exp is None or reading.pct_h is None:
            return
        self.frames_read += 1
        key = (reading.exp, reading.pct_h)
        if self.current is not None and key == self.current[1:3]:
            self.current = self.current[:3] + (t,)       # the time the current value was last read
            self._since = 0
        if key != self._cand:
            self._cand, self._cand_n, self._cand_level, self._cand_t = key, 0, None, t
            self._cand_after = self._since - 1
        elif reading.level is not None and self._cand_level not in (None, reading.level):
            self._cand_n, self._cand_level = 0, None     # the level changed on this value: confirm it again
        self._cand_n += 1
        if reading.level is not None:
            self._cand_level = reading.level
        if self._cand_n == self.confirm:
            self._accept(self._cand_level, key[0], key[1], t)
            self._since = 0                              # this reading is the new current value's last read

    def _accept(self, level, exp, pct_h, t):
        bounds = need_bounds(exp, pct_h)
        if self.current is None:
            self.start = self.current = (level, exp, pct_h, t)
            self.lv, self.need = level, bounds
            if bounds is None:
                self._exclude(f"EXP {exp} [{pct_h / 100:.2f}%] is impossible", level, bounds)
            return
        _, pexp, ppct, pt = self.current
        self.current = (level, exp, pct_h, t)
        if (exp, pct_h) == (pexp, ppct):
            if self.lv is None:
                self.lv = level
            return
        step = f"EXP {pexp} [{ppct / 100:.2f}%] -> {exp} [{pct_h / 100:.2f}%]"
        hidden = None                                    # why this step's gain is only a lower bound
        fell = ppct - pct_h
        same = _meet(self.need, bounds)
        if bounds is None:
            return self._exclude(f"{step}: an impossible value", level, bounds)
        if level is not None and self.lv is not None and level != self.lv:
            if level != self.lv + 1:
                return self._exclude(f"{step}: level {self.lv} -> {level}", level, bounds)
            if fell < LEVELUP_DROP_H and same is not None:
                return self._exclude(f"{step}: level {self.lv} -> {level}, but the EXP fits level {self.lv}", level,
                                     bounds)
            if self.need is None or self.need[1] is None:
                return self._exclude(f"{step}: level-up from a level whose requirement is not bounded", level, bounds)
            lo, hi = self.need[0] - pexp + exp, self.need[1] - pexp + exp
            ups, self.need = 1, bounds
        else:
            if same is None:
                return self._exclude(f"{step}: not one level's requirement", level, bounds)
            if exp >= pexp:
                lo = hi = exp - pexp
            elif fell < LEVELUP_DROP_H:
                lo = hi = 0                              # a loss (a death): never deducted, never counted
                if self._cand_after > 0:                 # readings between P and N: a kill just before the death
                    hidden = f"{step}: a loss after {self._cand_after} reading(s) not confirmed or not read"
            else:
                return self._exclude(f"{step}: the % fell {fell / 100:.2f} points without a read level-up", level,
                                     bounds)
            ups, self.need = 0, same
        self.lo += lo
        self.ups += ups
        if level is not None:
            self.lv = level
        gap = self._cand_t - pt                          # last read of P -> first read of N
        if gap > GAP_MAX_S:
            hidden = f"{step} after {gap:.1f} s without a reading"
        if hidden is not None:
            self._partial(f"{hidden}: counted as a lower bound")
        elif self.hi is not None:
            self.hi += hi

    def _partial(self, why):
        self.excluded += 1
        self.unresolved = why
        self.hi = None

    def _exclude(self, why, level, bounds):
        """Nothing of the step counts; the next step starts from N, checked against N's read level and bounds."""
        self._partial(why)
        self.lv, self.need = level, bounds

    def reset(self):
        """Session start or character change: clears everything."""
        self.__init__(self.confirm)

    def summary(self, now=None):
        """The session figures; `now` (same clock as update) extends the session duration past the latest reading."""
        end = self.t_last if now is None else now
        elapsed = 0.0 if self.t0 is None else max(0.0, float(end - self.t0))
        ok = self.start is not None
        partial = self.hi is None
        rng = (self.lo, self.hi) if ok else None
        exact = self.lo if ok and not partial and self.lo == self.hi else None

        def show(v):
            return None if v is None else (v[0], v[1], v[2] / 100.0)
        return ExpSummary(
            elapsed_s=elapsed, frames=self.frames, frames_read=self.frames_read, frames_level=self.frames_level,
            start=show(self.start), current=show(self.current), exp_gained=exact, exp_gained_range=rng,
            exp_per_hour=_per_hour(exact, elapsed),
            exp_per_hour_range=None if rng is None or elapsed <= 0 else (_per_hour(rng[0], elapsed),
                                                                         _per_hour(rng[1], elapsed)),
            levels_gained=self.ups if ok and not partial else None, levels_gained_min=self.ups, partial=partial,
            excluded=self.excluded, unresolved=self.unresolved if ok else "no confirmed EXP reading yet")
