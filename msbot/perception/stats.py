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
deducted; EXP/hour; levels gained; current level and EXP %) that survive the level-up reset of the EXP counter. It
accounts from the EXP text alone (the level tile is display only); see its docstring for exactly what it accounts,
under which stated assumptions, and when the figures are a range or only partial (lower bounds)."""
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

LEVELUP_DROP_H = 5000    # a fall of the EXP % by >= 50.00 points is a level-up: a death costs at most 10 % of the
                         # level's requirement (MEASURED in Cosmic's source, Character.java: need / 10, need / 20 with
                         # LUK >= 50, need / 100 in towns, or all the EXP when it is less)
REQ_GROWTH_PCT = 2       # ASSUMED: every level needs at least 2 % more EXP than the one before. MEASURED in Cosmic's
                         # ExpTable.java: >= 5.4 % at every level except 162 -> 163, whose requirements are equal
REQ_SHARED = (223_471_711,)   # server data, MEASURED in Cosmic's ExpTable.java: the requirement levels 162 AND 163
                              # share (REQ_GROWTH_PCT's only exception). A break whose chains can both hold it cannot
                              # rule out 162 -> 163, so its level change is unknown (ExpTracker._decide)
SERVER_DATA_CLIENTS = (None, "cosmic")   # 0.1.7: the clients whose server data S4, S6 and REQ_SHARED are MEASURED for
                                          # (Cosmic); None = a host that does not name its client (every host before
                                          # 0.1.7): Cosmic, as before. Any other client (Classic): ExpTracker(client)
UNVERIFIED_FALL = ("a fall: telling a death from a level-up needs the game's EXP rules, which are Cosmic data, not "
                   "verified for this game client")
GAP_MAX_S = 5.0         # a step whose EXP text went unread longer than this (last read of P -> first read of N) may
                         # hide a death and the gains before it: only its visible rise counts, as a lower bound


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


def _can_follow(prev, nxt):
    """True when a requirement in `nxt` can be the next level's after one in `prev` (REQ_GROWTH_PCT)."""
    return nxt[1] is None or 100 * nxt[1] >= (100 + REQ_GROWTH_PCT) * prev[0]


def _holds_shared(bounds):
    """True when need bounds can hold a requirement two consecutive levels share (REQ_SHARED)."""
    return any(bounds[0] <= v and (bounds[1] is None or v <= bounds[1]) for v in REQ_SHARED)


def _per_hour(v, elapsed):
    return None if v is None or elapsed <= 0 else v * 3600.0 / elapsed


@dataclass(frozen=True)
class ExpSummary:
    """Session figures. GROSS EXP (user, 2026-12-06): the EXP earned, never reduced by a death's EXP loss.
    Show None as unknown, never as 0. A range is an honest interval: the true figure lies inside it."""
    elapsed_s: float              # session duration: first reading given to the tracker -> `now` (default: the latest)
    frames: int
    frames_read: int              # frames with EXP and percentage read
    frames_level: int             # frames with the level read
    start: tuple | None           # (level | None, exp, pct) of the first confirmed reading (level: display only)
    current: tuple | None         # the latest confirmed (level | None, exp, pct): the current level (the latest level
                                  # read on that value; display only) and EXP %
    exp_gained: int | None        # gross session EXP, only when EXACT (the range is one number)
    exp_gained_range: tuple | None  # (lo, hi): lo <= gross EXP <= hi. A range across a level-up whose requirement the
                                  # readings do not pin, or a fall not yet known to be a death or a level-up; hi None
                                  # while partial (a stretch was not accounted: it adds an unknown, non-negative
                                  # amount). None before the first confirmed reading
    exp_per_hour: float | None    # exp_gained per hour of elapsed_s, only when exp_gained is given
    exp_per_hour_range: tuple | None  # exp_gained_range per hour of elapsed_s (hi None while partial)
    levels_gained: int | None     # level-ups, only when every step's level change is determined (no open fall; a
                                  # break whose EXP shows no level change keeps it: ExpTracker)
    levels_gained_min: int        # level-ups the EXP establishes: a lower bound, the exact count when levels_gained is
    partial: bool                 # no upper bound now: a stretch was not accounted. Not latched: it can clear when a
                                  # later reading decides an open fall (a host must not latch it either)
    excluded: int                 # steps not (fully) accounted
    unresolved: str | None        # the open fall, or why the last step not accounted was not; None: none


class ExpTracker:
    """Session figures from a sequence of `StatsReading`: GROSS EXP gained (the sum of positive increments; a loss,
    e.g. a death's EXP penalty, is never deducted and never counted), EXP/hour over the elapsed session time, levels
    gained, the current level and EXP %.

    The accounting reads the EXP text only. The level tile is DISPLAY ONLY (`current` / `start`): it never decides a
    step, so a tile that lags the EXP text or is misread cannot change a figure.

    A value is CONFIRMED when `confirm` consecutive readings that carry the EXP give the same (exp, percentage).
    Values linked by rises share one level, so their need bounds (`need_bounds`) are intersected (a CHAIN). Each step
    between consecutive confirmed values P -> N is either accounted or a BREAK:
    - a BREAK: N first read more than GAP_MAX_S after P's last read; a fall with any reading between P and N (not
      confirmed, or without the EXP: a kill just before a death may hide there); a rise whose value does not fit the
      chain's requirement; a step across an impossible value; a fall the EXP contradicts as both a death and a
      level-up. Only max(0, N.exp - P.exp) counts, a valid LOWER BOUND (gross >= net >= N - P, levels never
      decrease); the EXP figures are then PARTIAL (no upper bound) until reset(): no reading can show what a death
      inside the step took back, so the bound never becomes exact again. N starts a new chain. The step's LEVEL change
      (after a gap or a fall after hidden readings; the other breaks contradict an assumption: unknown) is decided
      from the EXP as an open fall's is (`_decide`): NONE once N's chain shares P's requirement and lies below what the
      next level would need (the two chains are then one, and levels_gained stays given), unless that shared
      requirement can be REQ_SHARED (Cosmic's 162 -> 163: unknown); a level-up (their count unknown: levels_gained
      None) once N's chain cannot share P's requirement; still undecided at the next fall or break: unknown
      (levels_gained None);
    - a rise: N.exp - P.exp, exact (S3: the same level);
    - a fall of >= LEVELUP_DROP_H points: one level-up (S4). Gain need(L) - P.exp + N.exp, with need(L) inside the
      chain's bounds: exact when they pin one integer, otherwise a range. N starts a new chain;
    - a smaller fall: a death (gain 0) or a level-up (a single step that gained over half a level). It stays OPEN,
      counted as the range [0, need_hi - P.exp + N.exp], while N's chain gathers bounds. It is a level-up as soon as
      N's chain cannot share P's requirement; a death as soon as N's chain is below what the next level would need
      (REQ_GROWTH_PCT); still open when the next fall or break comes: it then stays a range (levels_gained None).

    ASSUMED, stated: S1 confirmed values are the displayed values (a confirmed misread is kept: 5000 -> 4900 confirmed
    -> 5000 counts 100, exactly); S2 levels never decrease, and the percentage is taken against the level's
    requirement (`need_bounds`); S3 one accounted step holds either gains or one loss, never both (no EXP for over
    GAP_MAX_S after a death: the respawn), and less than one whole level; S6 REQ_GROWTH_PCT. MEASURED: S4 (see
    LEVELUP_DROP_H). Exact figures and ranges hold under these; a break's lower bound needs S1 and S2 only. Known
    exception to S6: Cosmic's 162 -> 163 (REQ_SHARED), where a level-up in ONE accounted step with a fall under 50
    points (one step gaining over 111 M EXP) would read as a death: an exact UNDER-count with a level missing (a break
    is guarded against it: below). S4 is server data (the v83 / Cosmic death
    penalty): a server whose death costs 50 % or more of a level could read a death as a level-up, so the supported
    servers are a packaging assumption. Level-up steps are verified on composed values; the app's log of one live
    session (S7, 2026-12-12) shows one level-up accounted (28 -> 29: levels gained 1, a range 3 EXP wide), with no
    frame kept to check it against the game's counter.

    A break's "no level change" needs S2 and S6 only, nothing about what happened inside the step: were N at a higher
    level L', then need(L') >= need(L + 1) >= (1 + REQ_GROWTH_PCT / 100) * need(L) (S6 for each level in between)
    >= (1 + REQ_GROWTH_PCT / 100) * lo(P's chain) > hi(N's chain) >= need(L'), a contradiction; levels never decrease
    (S2), so N is at P's level whatever the step held (a death changes no level). It is the rule that decides an open
    fall to be a death. Its one known exception, Cosmic's 162 -> 163 (equal requirements: REQ_SHARED), is excluded
    for a break: where the merged chain can hold that requirement, the level change is unknown (levels_gained None).
    It never makes an EXP figure exact.

    CLIENT (0.1.7): the host names the client the readings come from (`client`; the Dashboard: DashboardStats.start).
    S4, S6 (and with it "no level change across a break") and REQ_SHARED are MEASURED for Cosmic (Character.java,
    ExpTable.java). Cosmic, and a host that names no client (as before 0.1.7), get them as described above. The other
    client (Classic, 1366x768) gets NONE of them: its death penalty and requirements are unmeasured (beyond level 8,
    840), so every fall is a break whose level change stays unknown (UNVERIFIED_FALL): the EXP is a lower bound from
    the first fall on and levels_gained None; rises are counted exactly (they read the display only, S1 - S3).

    RESIDUAL, not a break: an unread stretch of any length that ends on the value it began with has no step, so it
    counts nothing. Gains followed by a death that takes back exactly them would hide there: from EXP 0 (a death takes
    all the EXP when it is less than the penalty) any gain below the penalty, then a death; above 0 only a gain equal
    to the penalty. An exact UNDER-count by those gains. Treating every such stretch as a break would make any focus
    pause over GAP_MAX_S (the bot sends nothing then) a lower bound for the rest of the session. A LEVEL can hide
    there too: on 0 [0.00%], unread, a whole level gained, then a death back to 0 (the EXP is less than the penalty
    just after a level-up) shows 0 [0.00%] again. So an unread stretch longer than GAP_MAX_S that starts and ends on
    0 [0.00%] makes the levels unknown (levels_gained None); the EXP is not affected (no step, nothing counted).
    Above 0 a hidden level-up needs the death to land on exactly the same displayed value at the next level's
    requirement: taken as accounted (an UNDER-count by one level, with the gains).

    Host requirements: call reset() at every session start and character change (not detectable: another character
    reads like a death or a level-up); feed readings at about 1 Hz or more (a value needs `confirm` readings, and a
    step over GAP_MAX_S counts only as a lower bound).

    `client` (0.1.7): the game client the readings come from (msbot.client; CLIENT above)."""

    def __init__(self, confirm=2, client=None):
        self.confirm, self.client = confirm, client
        self.server_data = client in SERVER_DATA_CLIENTS     # 0.1.7: S4 / S6 / REQ_SHARED hold (Cosmic, as before)
        self.t0 = self.t_last = None
        self.frames = self.frames_read = self.frames_level = 0
        self._cand, self._cand_n, self._cand_level, self._cand_t = None, 0, None, None
        self._since = 0                      # readings since the current value was last read
        self._cand_after = 0                 # readings between the current value's last read and the candidate's first
        self.start = self.current = None     # (level, exp, pct_h, t): t = when the value was last read
        self.lo, self.hi = 0, 0              # gross EXP of the settled steps; hi None once partial
        self.ups = 0                         # level-ups the EXP established
        self.levels_open = False             # a step may hold a level-up that is not counted
        self.need = None                     # need bounds of the current value's chain
        self.open = None                     # (P.exp, N.exp, P's chain bounds, why): the fall still open
        self.level_q = None                  # P's chain bounds: a break whose level change is not decided yet
        self.broken = None                   # why the next step is a break (an impossible value was shown)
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
            unread = t - self.current[3]
            if key == (0, 0) and unread > GAP_MAX_S:     # a whole level, then a death back to 0, may hide there
                self.levels_open = True
                self.unresolved = f"EXP 0 [0.00%] not read for {unread:.1f} s: a level-up may hide there"
            level = self.current[0] if reading.level is None else reading.level
            self.current = (level,) + key + (t,)         # the time the current value was last read
            if self.start[0] is None and self.start[1:3] == key:
                self.start = (level,) + self.start[1:]
            self._since = 0
        if key != self._cand:
            self._cand, self._cand_n, self._cand_level, self._cand_t = key, 0, None, t
            self._cand_after = self._since - 1
        self._cand_n += 1
        if reading.level is not None:
            self._cand_level = reading.level
        if self._cand_n == self.confirm:
            self._accept(self._cand_level, key[0], key[1], t)
            self._since = 0                              # this reading is the new current value's last read

    def _accept(self, level, exp, pct_h, t):
        if self.current is not None and (exp, pct_h) == self.current[1:3]:
            return                                       # re-confirmed after a transient (level kept by update)
        bounds = need_bounds(exp, pct_h)
        if bounds is None:                               # S1 fails on it: never a value, the step across it a break
            self.excluded += 1
            self.unresolved = self.broken = f"EXP {exp} [{pct_h / 100:.2f}%] is impossible"
            return
        if self.current is None:
            self.start = self.current = (level, exp, pct_h, t)
            self.need, self.broken = bounds, None
            return
        _, pexp, ppct, pt = self.current
        self.current = (level, exp, pct_h, t)
        step = f"EXP {pexp} [{ppct / 100:.2f}%] -> {exp} [{pct_h / 100:.2f}%]"
        why, self.broken = self.broken, None
        fits = why is None                               # no reading contradicts S1-S6: the level change is decidable
        gap = self._cand_t - pt                          # last read of P -> first read of N
        if why is None and gap > GAP_MAX_S:
            why = f"{gap:.1f} s without a reading"
        if why is None and exp < pexp and self._cand_after > 0:
            why = f"a fall after {self._cand_after} reading(s) not confirmed or not read"
        if why is None and exp >= pexp and _meet(self.need, bounds) is None:
            why, fits = "a rise that does not fit one requirement", False
        if not self.server_data:                         # 0.1.7: S4 / S6 / REQ_SHARED not verified for this client
            fits = False                                 # no break's level change is decided from them
            if why is None and exp < pexp:
                why = UNVERIFIED_FALL                    # a death or a level-up: not decided, a lower bound
        if why is None and ppct - pct_h >= LEVELUP_DROP_H and not _can_follow(self.need, bounds):
            why, fits = "a level-up fall onto a smaller requirement", False
        if why is not None:
            return self._break(f"{step}: {why}", max(0, exp - pexp), bounds, fits)
        if exp >= pexp:                                  # S3: the same level
            self._add(exp - pexp, exp - pexp)
            self.need = _meet(self.need, bounds)
            return self._decide()
        prev = self.need
        self._settle()                                   # an earlier open fall stays a range
        self.need = bounds
        if ppct - pct_h >= LEVELUP_DROP_H:               # S4: one level-up
            return self._level_up(prev, pexp, exp)
        self.open = (pexp, exp, prev, f"{step}: a death or a level-up, not yet determined")
        self._decide()

    def _add(self, lo, hi):
        self.lo += lo
        if self.hi is not None:
            self.hi = None if hi is None else self.hi + hi

    def _level_up(self, prev, pexp, exp):
        self.ups += 1
        self._add(prev[0] - pexp + exp, None if prev[1] is None else prev[1] - pexp + exp)

    def _decide(self):
        """Decide the open fall from the EXP: a level-up once N's chain cannot share P's requirement (S2, S3); a death
        once N's chain lies below the next level's (S6); a break when it can be neither. A break's level change
        (level_q) by the same two tests: none (one chain) / a level-up, count unknown / neither (unknown); and unknown
        where the shared requirement can be REQ_SHARED (162 -> 163 there would pass as none)."""
        if self.level_q is not None:
            prev = self.level_q
            both, up = _meet(prev, self.need), _can_follow(prev, self.need)
            same = both is not None
            if same and not up:
                self.level_q = None
                self.need = both                         # one requirement: one chain (also 162 -> 163, which share it)
                if _holds_shared(both):
                    self.levels_open = True              # it may be 162 -> 163: the level change is unknown
            elif not same:
                self.level_q = None
                self.levels_open = True                  # a level-up (their count unknown), or neither fits
        if self.open is None:
            return
        pexp, exp, prev, why = self.open
        death, up = _meet(prev, self.need) is not None, _can_follow(prev, self.need)
        if death and up:
            return
        self.open = None
        if up:
            self._level_up(prev, pexp, exp)
        elif death:
            self.need = _meet(prev, self.need)           # the same level: one chain
        else:
            self._partial(f"{why.split(':')[0]}: neither a death nor a level-up fits the EXP")

    def _settle(self):
        """The open fall is still open at the next fall or break: it stays the range [0, need_hi - P + N]. A break's
        level change still undecided then stays unknown."""
        if self.level_q is not None:
            self.level_q = None
            self.levels_open = True
        if self.open is not None:
            pexp, exp, prev, why = self.open
            self.open = None
            self.excluded += 1
            self.unresolved = why
            self.levels_open = True
            self._add(0, None if prev[1] is None else prev[1] - pexp + exp)

    def _partial(self, why, levels=True):
        self.excluded += 1
        self.unresolved = why
        self.hi = None
        if levels:
            self.levels_open = True

    def _break(self, why, lo, bounds, fits):
        """Only the visible rise counts, as a lower bound; N starts a new chain. Its level change is decided from the
        EXP (_decide), now or as N's chain gathers bounds, when the readings fit the assumptions (`fits`: a gap or a
        fall after hidden readings). A step that contradicts them (an impossible value, a rise onto another
        requirement, a level-up fall onto a smaller one: a misread, or a character change without reset) leaves the
        level change unknown."""
        prev = self.need
        self._settle()
        self._partial(why, levels=not fits)
        self.lo += lo
        self.need = bounds
        if fits:
            self.level_q = prev
            self._decide()

    def reset(self, client=None, keep=True):
        """Session start or character change: clears everything. The client stays unless one is given (keep=False:
        client None = a host that does not name it, Cosmic's rules as before)."""
        self.__init__(self.confirm, self.client if keep and client is None else client)

    def summary(self, now=None):
        """The session figures; `now` (same clock as update) extends the session duration past the latest reading."""
        end = self.t_last if now is None else now
        elapsed = 0.0 if self.t0 is None else max(0.0, float(end - self.t0))
        ok = self.start is not None
        hi = self.hi
        if self.open is not None and hi is not None:
            pexp, exp, prev, _ = self.open
            hi = None if prev[1] is None else hi + prev[1] - pexp + exp
        rng = (self.lo, hi) if ok else None
        exact = self.lo if ok and hi == self.lo else None
        settled = ok and not self.levels_open and self.open is None and self.level_q is None
        unresolved = self.open[3] if self.open is not None else self.unresolved
        if not ok:
            unresolved = unresolved or "no confirmed EXP reading yet"

        def show(v):
            return None if v is None else (v[0], v[1], v[2] / 100.0)
        return ExpSummary(
            elapsed_s=elapsed, frames=self.frames, frames_read=self.frames_read, frames_level=self.frames_level,
            start=show(self.start), current=show(self.current), exp_gained=exact, exp_gained_range=rng,
            exp_per_hour=_per_hour(exact, elapsed),
            exp_per_hour_range=None if rng is None or elapsed <= 0 else (_per_hour(rng[0], elapsed),
                                                                         _per_hour(rng[1], elapsed)),
            levels_gained=self.ups if settled else None, levels_gained_min=self.ups, partial=ok and hi is None,
            excluded=self.excluded, unresolved=unresolved)
