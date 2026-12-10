"""Keyboard Mapping Import, Level 2 (C-9; spec revision 3.3, 9.2 / 9.3; owner decisions 2026-12-10): automatic
SUGGESTIONS from ONE game-window picture held in RAM. Offline image matching only: no OCR, no training, no dataset, no
game input, nothing written. Nothing here applies a key: the page shows a review and the user confirms every row.

Generic code, per-client reference DATA (never per-client code):
  msbot/assets/keys/scan/<client>/scan.json (schema keyscan.1, `data_problems`) and the pictures it names:
  - window {w, h}: the key settings window's size; anchor {file, sha256, x, y, w, h}: an opaque cut-out of the window
    (its place in the window) that locates it in the picture (TM_CCOEFF_NORMED, unique by a margin, the whole window
    inside the picture);
  - cells [{code, x, y, w, h, empty}]: the key cells in the window (a layout code or F12, each once); `empty` = the
    cell's box in the empty reference shows that key empty;
  - empty {file, sha256}: a window-sized picture whose `empty` cells are the empty-cell references (required: a cell
    without one is never Found);
  - mask {file, sha256} (optional): a window-sized black / white picture; white pixels (the keys' drawn labels) are
    never compared - fixed to the cell while the icon slides;
  - count {y, h, folders, provisional} (optional, PROVISIONAL): the stack-count band, rows y .. y + h - 1 of every cell
    over its full width, never compared for a picture of one of the pack `folders` (consumables carry a count there);
  - sources [{file, sha256}] (optional): the pictures the data was cut from (never evaluated as unseen: km_scan_eval);
  - thresholds: every one PROVISIONAL until the D-4 gate (tools/km_scan_eval.py) measured it on the owner's pictures.
  No data for a client (or data that fails a check) = no suggestions ("unavailable"); Level 1 is unaffected.

GAME IMAGES (owner O-3 / O-4, 2026-12-10): the anchor, the empty reference and the mask are cut from the owner's lab
screenshots of the game (tools/km_cut_scan_data.py). Owner Option A (2026-12-10): release_build/bundle_manifest.py takes
keys/scan/*/scan.json and keys/scan/*/*.png into the INTERNAL portable candidate for testing, so it offers suggestions on
Cosmic; they are listed under the game-asset gate (release_build/decisions.py), which refuses every distributable build
while the owner's INV-46 decision is open. The item pictures are the catalog's icon pack (character_keys, C-6).

Per cell, never guessed (O-2: identical icons are ALWAYS Check):
- each picture is cut to the bounding box of its opaque pixels (alpha >= mask_alpha); pictures whose cut-outs are
  identical form ONE group (several items: never found), whatever their canvas sizes;
- the compared pixels: a group's opaque pixels, less the data mask and (for a counted picture) the count band;
- a shortlist: the `shortlist` groups whose colours best agree with the cell's foreground (its compared pixels that
  differ from the empty reference by more than diff_px; without one, all of them; for a counted picture, less the
  band) - a colour histogram, placement-free; then each shortlisted group is compared with the picture at every
  placement within the cell box +- search_px (similarity = 1 - rms / 255 over the pixels compared there; without a
  mask or band, OpenCV's masked TM_SQDIFF through perception.matching.score_map, else an exact float64 sum). A group
  left off the shortlist is never named: at worst the cell is Check. Groups scoring exactly as the last shortlisted one
  are compared too (up to `shortlist` more). No Found when a shortlisted group could not be compared (larger than the
  searched region; its items are offered) or an equal-scoring group was still left off;
- O-2 under the mask: groups whose compared pixels are identical score exactly alike; groups tied with the best are
  ONE group (all their items offered, never Found);
- found {item}: the best group (alone) scores >= found_score, beats every other group by found_margin, names exactly
  ONE selectable item, compares >= min_pixels pixels, and the cell has an empty reference that it explains (at most
  max_unexplained of the cell's compared pixels differ from the empty cell by more than diff_px outside the icon's
  footprint); then (MAJOR-1, review) EVERY group of the pack - every kind, each on its own compared pixels - is checked
  against the cell (_Pack: FFT, a superset, then the exact comparison): a group that ties the best or comes within
  found_margin of it, or a group too large for the searched region, makes the cell Check (those groups offered).
  Pack coverage (M-2, review): only pictures in the pack compete. An item the pack lacks that looks like a packed one
  can be Found as the packed item (the Cosmic pack holds 484 Use pictures, from selected Use ID blocks - 200, 201, 202,
  203, 205, 221, 237 and 245 x 10,000 - not every consumable); the user's confirmation of every row is what catches it;
- empty: the cell equals its empty reference (rms over the compared pixels <= empty_rms) and no group reaches
  check_score;
- check {candidates}: everything else; candidates = the items of the groups within check_band of the best and
  >= check_score (the best group's items always all listed), [] = no catalog icon matched; the items of a shortlisted
  group that could not be compared are always added after that cut (never cut).
"""
import functools
import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import character_keys as CK
from . import release
from .perception import matching

log = logging.getLogger("msbot.keys.scan")

SCHEMA = "keyscan.1"
CLIENT_RULE = re.compile(r"[a-z][a-z0-9_]{0,23}")
FILE_RULE = re.compile(r"[a-z0-9_]{1,40}\.png")
FOLDER_RULE = re.compile(r"[a-z0-9_]{1,24}")         # an icon pack folder ("consume")
MAX_PICTURE_BYTES = 4 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"
RESERVED = "F12"                    # the emergency stop: a cell may show it, the review never applies it
# name -> (type, low, high); every value is PROVISIONAL (the data file says so in `provisional`)
THRESHOLDS = {
    "anchor_score": (float, 0.0, 1.0), "anchor_margin": (float, 0.0, 1.0),
    "search_px": (int, 0, 8), "mask_alpha": (int, 1, 255), "min_pixels": (int, 1, 4096),
    "found_score": (float, 0.0, 1.0), "found_margin": (float, 0.0, 1.0),
    "check_score": (float, 0.0, 1.0), "check_band": (float, 0.0, 1.0), "max_candidates": (int, 1, 20),
    "shortlist": (int, 2, 200),
    "empty_rms": (float, 0.0, 255.0), "diff_px": (int, 0, 255), "max_unexplained": (float, 0.0, 1.0),
}
LEVELS = 8                          # colour histogram: 8 levels per channel (512 bins)
MARGIN = 8                          # Cell.excl reaches this far around the cell (the largest search_px)


class Cancelled(Exception):
    """The caller's cancel() turned true (a newer picture, the picture dropped, the time limit)."""


class ScanDataError(ValueError):
    """The client's reference data is missing or fails a check: no suggestions."""


@dataclass(frozen=True)
class Cell:
    code: str
    x: int
    y: int
    w: int
    h: int
    empty: object = None            # the empty reference of this cell (h x w x 3 uint8) or None
    excl: object = None             # bool (h + 2 MARGIN) x (w + 2 MARGIN): the data mask around the cell (True = never
                                    # compared: the key's drawn label), or None (no mask)


@dataclass(frozen=True)
class Count:
    """The stack-count band (PROVISIONAL): rows y .. y + h - 1 of every cell, its full width, are never compared for a
    picture from one of `folders` (the pack's consumable pictures: the game draws their count there)."""
    y: int
    h: int
    folders: frozenset


@dataclass(frozen=True)
class ScanData:
    client: str
    version: str
    pack: str
    window: tuple                   # (w, h)
    anchor: object                  # h x w x 3 uint8
    anchor_at: tuple                # (x, y) in the window
    cells: tuple
    thresholds: dict
    provisional: str
    count: object = None            # Count or None


@dataclass(frozen=True)
class Group:
    """Pack pictures with identical opaque pixels (O-2): one or more catalog items (none: a picture no selectable item
    uses, which still competes)."""
    items: tuple
    bgr: object                     # h x w x 3 uint8: the opaque pixels' bounding box, transparent pixels 0
    mask: object                    # h x w uint8 0 / 255 (alpha >= mask_alpha)
    foot: object                    # bool (alpha > 0 in any member): the pixels the icon covers, ...
    pixels: int
    foot_at: tuple = (0, 0)         # ... its top-left (y, x) relative to bgr's (<= 0: soft edges outside the box)
    folders: frozenset = frozenset()    # the pack folders of its pictures ("consume", "skill", ...)


@dataclass(frozen=True)
class Templates:
    groups: tuple
    hist: object                    # (G, 512) float32: each group's opaque-pixel colour histogram
    mass: object                    # (G,) float32: its opaque pixel count


@dataclass(frozen=True)
class ScanResult:
    status: str                     # "done" | "not_found" | "cut_off"
    cells: tuple = ()               # wire dicts: {code, status: found, item} | {code, status: check, candidates} | ...
    window: object = None           # (x, y, w, h) in the picture
    anchor_score: float = 0.0
    ms: int = 0

    def counts(self):
        out = {"found": 0, "check": 0, "empty": 0}
        for c in self.cells:
            out[c["status"]] += 1
        return out


# ------------------------------------------------------------------------------------------ the reference data
def data_problems(doc, codes=None):
    """Every problem of a keyscan.1 document (no files read); [] = usable. `codes`: the allowed cell codes (the layout's
    codes + F12; default: character_keys.layout())."""
    out = []
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if codes is None:
        codes = set(CK.layout().codes) | {RESERVED}
    if doc.get("schema") != SCHEMA:
        out.append(f"schema is not {SCHEMA}")
    for k in ("client", "pack"):
        if not isinstance(doc.get(k), str) or not CLIENT_RULE.fullmatch(doc[k]):
            out.append(f"{k} missing or malformed")
    if not isinstance(doc.get("version"), str) or not doc["version"]:
        out.append("version missing")
    if not isinstance(doc.get("provisional"), str) or not doc["provisional"].strip():
        out.append("provisional missing: every threshold is PROVISIONAL until the D-4 gate measured it")
    if not isinstance(doc.get("game_image"), str) or not doc["game_image"].strip():
        out.append("game_image missing: the anchor and empty pictures are game images (INV-46)")
    win = doc.get("window")
    ok_win = isinstance(win, dict) and all(_int(win.get(k), 32, 2000) for k in ("w", "h"))
    if not ok_win:
        out.append("window {w, h} missing or out of range")
    a = doc.get("anchor")
    if not isinstance(a, dict) or not _file_rec(a) or not all(_int(a.get(k), 0, 2000) for k in ("x", "y")) \
            or not all(_int(a.get(k), 8, 2000) for k in ("w", "h")):
        out.append("anchor {file, sha256, x, y, w, h} missing or malformed")
    elif ok_win and (a["x"] + a["w"] > win["w"] or a["y"] + a["h"] > win["h"]):
        out.append("anchor is not inside the window")
    e = doc.get("empty")
    if not isinstance(e, dict) or not _file_rec(e):
        out.append("empty {file, sha256} missing or malformed: without it nothing is ever Found")
        e = None
    m = doc.get("mask")
    if m is not None and (not isinstance(m, dict) or not _file_rec(m)):
        out.append("mask {file, sha256} malformed")
    c = doc.get("count")
    if c is not None and not (isinstance(c, dict) and _int(c.get("y"), 0, 63) and _int(c.get("h"), 1, 64)
                              and isinstance(c.get("folders"), list) and c["folders"]
                              and all(isinstance(f, str) and FOLDER_RULE.fullmatch(f) for f in c["folders"])
                              and isinstance(c.get("provisional"), str) and c["provisional"].strip()):
        out.append("count {y (0-63), h (1-64), folders, provisional} malformed")
    src = doc.get("sources")
    if src is not None and not (isinstance(src, list) and src
                                and all(isinstance(r, dict) and _file_rec(r) for r in src)):
        out.append("sources [{file, sha256}] malformed")
    cells = doc.get("cells")
    if not isinstance(cells, list) or not cells:
        out.append("cells missing")
        cells = []
    seen = set()
    for i, c in enumerate(cells):
        if not isinstance(c, dict) or not all(_int(c.get(k), 0, 2000) for k in ("x", "y")) \
                or not all(_int(c.get(k), 16, 64) for k in ("w", "h")):
            out.append(f"cell {i}: x, y, w (16-64), h (16-64) missing or out of range")
            continue
        code = c.get("code")
        if not isinstance(code, str) or code not in codes:
            out.append(f"cell {i}: code {code!r} is not a layout code or F12")
        elif code in seen:
            out.append(f"cell {i}: code {code} twice")
        else:
            seen.add(code)
        if ok_win and (c["x"] + c["w"] > win["w"] or c["y"] + c["h"] > win["h"]):
            out.append(f"cell {i}: not inside the window")
        if "empty" in c and not isinstance(c["empty"], bool):
            out.append(f"cell {i}: empty is not true / false")
        if c.get("empty") is True and e is None:
            out.append(f"cell {i}: empty without an empty picture")
    th = doc.get("thresholds")
    if not isinstance(th, dict):
        out.append("thresholds missing")
        th = {}
    for k, (t, lo, hi) in THRESHOLDS.items():
        v = th.get(k)
        good = (_int(v, lo, hi) if t is int else
                isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi)
        if not good:
            out.append(f"threshold {k} missing or outside {lo}..{hi}")
    extra = sorted(set(th) - set(THRESHOLDS))
    if extra:
        out.append(f"unknown thresholds {extra}")
    if not out and th["check_score"] > th["found_score"]:
        out.append("check_score is above found_score")
    return out


def _int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _file_rec(r):
    return (isinstance(r.get("file"), str) and FILE_RULE.fullmatch(r["file"]) is not None
            and isinstance(r.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", r["sha256"]) is not None)


def _picture(folder, rec, size):
    """The opaque BGR picture of a data record: a plain file name, at most MAX_PICTURE_BYTES, its SHA-256, a PNG whose
    size is `size` (w, h) and with no transparent pixel."""
    try:
        with open(Path(folder) / rec["file"], "rb") as f:
            data = f.read(MAX_PICTURE_BYTES + 1)
    except OSError as e:
        raise ScanDataError(f"{rec['file']}: cannot be read ({type(e).__name__})") from None
    if len(data) > MAX_PICTURE_BYTES or hashlib.sha256(data).hexdigest() != rec["sha256"]:
        raise ScanDataError(f"{rec['file']}: too large or not the recorded file (SHA-256)")
    if not data.startswith(_PNG) or data[12:16] != b"IHDR" \
            or (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")) != tuple(size):
        raise ScanDataError(f"{rec['file']}: not a PNG of {size[0]} x {size[1]}")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.shape[1::-1] != tuple(size):
        raise ScanDataError(f"{rec['file']}: could not be decoded")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.shape[2] == 4:
        if (img[:, :, 3] != 255).any():
            raise ScanDataError(f"{rec['file']}: has transparent pixels")
        img = np.ascontiguousarray(img[:, :, :3])
    if img.dtype != np.uint8:
        raise ScanDataError(f"{rec['file']}: not 8 bits per channel")
    return img


def load_from(folder, codes=None):
    """The ScanData of one client folder (scan.json + its pictures). Raises ScanDataError with the first problem."""
    folder = Path(folder)
    try:
        doc = json.loads((folder / "scan.json").read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise ScanDataError("no reference data") from None
    except Exception as e:
        raise ScanDataError(f"scan.json is not readable JSON ({type(e).__name__})") from None
    bad = data_problems(doc, codes)
    if bad:
        raise ScanDataError("; ".join(bad))
    win = (doc["window"]["w"], doc["window"]["h"])
    a = doc["anchor"]
    anchor = _picture(folder, a, (a["w"], a["h"]))
    if float(anchor.std()) < 4.0:
        raise ScanDataError(f"{a['file']}: the anchor has too little detail to locate the window")
    empty = _picture(folder, doc["empty"], win)
    excl = None
    if doc.get("mask") is not None:
        img = _picture(folder, doc["mask"], win)
        if not np.isin(img, (0, 255)).all() or (img.max(2) != img.min(2)).any():
            raise ScanDataError(f"{doc['mask']['file']}: a mask is black (compared) and white (left out) only")
        excl = img[:, :, 0] > 0
    cells = tuple(Cell(c["code"], c["x"], c["y"], c["w"], c["h"],
                       np.ascontiguousarray(empty[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]])
                       if c.get("empty") is True else None, _around(excl, c)) for c in doc["cells"])
    cnt = doc.get("count")
    count = None if cnt is None else Count(cnt["y"], cnt["h"], frozenset(cnt["folders"]))
    return ScanData(doc["client"], doc["version"], doc["pack"], win, anchor, (a["x"], a["y"]), cells,
                    dict(doc["thresholds"]), doc["provisional"], count)


def _around(excl, c):
    """The window mask cut to the cell +- MARGIN (outside the window: compared), or None."""
    if excl is None:
        return None
    out = np.zeros((c["h"] + 2 * MARGIN, c["w"] + 2 * MARGIN), bool)
    y0, x0 = c["y"] - MARGIN, c["x"] - MARGIN
    ya, xa = max(0, y0), max(0, x0)
    yb, xb = min(excl.shape[0], c["y"] + c["h"] + MARGIN), min(excl.shape[1], c["x"] + c["w"] + MARGIN)
    out[ya - y0:yb - y0, xa - x0:xb - x0] = excl[ya:yb, xa:xb]
    return out


def data_folder(client):
    """The bundled reference folder of a client (it may not exist: see GAME IMAGES above)."""
    return release.resource_path("msbot/assets/keys") / "scan" / client     # bundled for internal builds (Option A)


@functools.lru_cache(maxsize=4)
def load(client):
    """(ScanData, None) or (None, reason) for a client name; read once per process. Never raises."""
    if not isinstance(client, str) or not CLIENT_RULE.fullmatch(client):
        return None, "the game client is not known"
    try:
        d = load_from(data_folder(client))
    except ScanDataError as e:
        if str(e) != "no reference data":
            log.warning("key scan: the %s reference data is not usable (%s)", client, e)
        return None, str(e)
    except Exception as e:
        log.warning("key scan: the %s reference data could not be read (%s)", client, type(e).__name__)
        return None, type(e).__name__
    if d.client != client:
        log.warning("key scan: the %s folder holds data for %s", client, d.client)
        return None, "the reference data names another client"
    return d, None


# ------------------------------------------------------------------------------------------ the item pictures
def build_templates(pack, mask_alpha, client=None, catalog=None, icons_root=None, cancel=None):
    """The pack's pictures grouped by identical opaque pixels, with the selectable catalog items of each group (not
    retired, for `client` - default: the pack's name - and whose art is in this pack; an alias's picture counts for its
    canonical entry, catalog cleanup 2026-12-10). Pictures that fail their pack checks (character_keys._icon) are left
    out."""
    client = pack if client is None else client
    catalog = CK.catalog() if catalog is None else catalog
    root = Path(release.resource_path("msbot/assets/keys/icons") if icons_root is None else icons_root) / pack
    try:
        icons = json.loads((root / "pack.json").read_bytes().decode("utf-8"))["icons"]
        if not isinstance(icons, dict):
            raise ValueError("no icon table")
    except Exception as e:
        raise ScanDataError(f"icon pack {pack} is not usable ({type(e).__name__})") from None
    users, by_id = {}, {x.id: x for x in catalog.items}
    for x in catalog.items:
        if not (x.art and client in x.clients and x.art.startswith(pack + "/")):
            continue
        alias = getattr(x, "alias_of", None)
        y = x if not x.retired else by_id.get(alias) if alias else None
        if y is not None and not y.retired and client in y.clients:
            users.setdefault(x.art[len(pack) + 1:], []).append(y.id)
    groups, at = [], {}
    for i, (key, rec) in enumerate(sorted(icons.items())):
        if cancel is not None and i % 64 == 0 and cancel():
            raise Cancelled()
        data = CK._icon(root, rec) if isinstance(key, str) and CK.ICON_KEY_RULE.fullmatch(key) else None
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) if data else None
        if img is None or img.dtype != np.uint8:
            continue
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
        elif img.shape[2] == 3:
            img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        opaque = img[:, :, 3] >= mask_alpha
        if not opaque.any():
            continue
        y0, y1, x0, x1 = _box(opaque)                     # A (review): the CUT-OUT is compared and grouped, never
        sel = opaque[y0:y1, x0:x1]                        # the canvas (a twin on a larger canvas is the same group)
        mask = np.where(sel, 255, 0).astype(np.uint8)
        bgr = (img[y0:y1, x0:x1, :3] * sel[:, :, None]).astype(np.uint8)
        fy0, fy1, fx0, fx1 = _box(img[:, :, 3] > 0)
        foot, foot_at = img[fy0:fy1, fx0:fx1, 3] > 0, (fy0 - y0, fx0 - x0)
        k = (mask.shape, mask.tobytes(), bgr.tobytes())
        if k in at:
            g = groups[at[k]]
            g["items"] += users.get(key, [])
            g["foot"], g["foot_at"] = _union(g["foot"], g["foot_at"], foot, foot_at)
            g["folders"].add(key.split("/")[0])
        else:
            at[k] = len(groups)
            groups.append({"items": list(users.get(key, [])), "bgr": bgr, "mask": mask, "foot": foot,
                           "foot_at": foot_at, "pixels": int(sel.sum()), "folders": {key.split("/")[0]}})
    order = {x.id: i for i, x in enumerate(catalog.items)}
    out = tuple(Group(tuple(sorted(dict.fromkeys(g["items"]), key=order.get)), g["bgr"], g["mask"], g["foot"],
                      g["pixels"], g["foot_at"], frozenset(g["folders"])) for g in groups)
    hist = np.stack([_hist(g.bgr, g.mask > 0) for g in out]) if out else np.zeros((0, LEVELS ** 3), np.float32)
    return Templates(out, hist, hist.sum(1))


def _box(sel):
    """(y0, y1, x0, x1): the bounding box of the true pixels of a non-empty bool array."""
    ys, xs = np.nonzero(sel)
    return int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1


def _union(a, a_at, b, b_at):
    """Two footprints with their top-left places -> their union and its place."""
    y0, x0 = min(a_at[0], b_at[0]), min(a_at[1], b_at[1])
    y1, x1 = max(a_at[0] + a.shape[0], b_at[0] + b.shape[0]), max(a_at[1] + a.shape[1], b_at[1] + b.shape[1])
    out = np.zeros((y1 - y0, x1 - x0), bool)
    for f, (fy, fx) in ((a, a_at), (b, b_at)):
        out[fy - y0:fy - y0 + f.shape[0], fx - x0:fx - x0 + f.shape[1]] |= f
    return out, (y0, x0)


def _agree(own, fg, tp):
    """Each group's colour agreement with the foreground `fg` of the cell picture `own` (_shortlist)."""
    hc = _hist(own, fg)
    common = np.minimum(tp.hist, hc[None, :]).sum(1)
    return common / np.maximum(tp.mass, 1.0) + common / max(float(hc.sum()), 1.0)


def _hist(bgr, sel):
    """The colour histogram (LEVELS per channel) of the selected pixels."""
    q = (bgr[sel] // (256 // LEVELS)).astype(np.int32)
    return np.bincount((q[:, 0] * LEVELS + q[:, 1]) * LEVELS + q[:, 2], minlength=LEVELS ** 3).astype(np.float32)


_LOCK = threading.Lock()


@functools.lru_cache(maxsize=2)
def _templates(pack, mask_alpha, client):
    return build_templates(pack, mask_alpha, client)


def templates(pack, mask_alpha, client):
    """build_templates of the bundled pack and catalog, once per process (built at the first scan, off the UI thread;
    about 0.3 s on the lab desktop, not cancellable)."""
    with _LOCK:
        return _templates(pack, mask_alpha, client)


# ------------------------------------------------------------------------------------------ the scan
def locate(picture, data):
    """(status, (x, y, w, h) or None, score): the key settings window in the picture by the anchor - "done" when the
    best place scores >= anchor_score, every other place (outside the best one's footprint) is anchor_margin lower and
    the whole window is inside the picture; "cut_off" when it is not; else "not_found"."""
    th = data.thresholds
    s = matching.score_map(picture, data.anchor, cv2.TM_CCOEFF_NORMED)
    if s is None:
        return "not_found", None, 0.0
    _, best, _, (bx, by) = cv2.minMaxLoc(s)
    ah, aw = data.anchor.shape[:2]
    rest = s.copy()
    rest[max(0, by - ah + 1):by + ah, max(0, bx - aw + 1):bx + aw] = -1.0
    second = cv2.minMaxLoc(rest)[1] if rest.size else -1.0
    if best < th["anchor_score"] or best - second < th["anchor_margin"]:
        return "not_found", None, float(best)
    x, y = bx - data.anchor_at[0], by - data.anchor_at[1]
    w, h = data.window
    box = (int(x), int(y), int(w), int(h))
    if x < 0 or y < 0 or x + w > picture.shape[1] or y + h > picture.shape[0]:
        return "cut_off", box, float(best)
    return "done", box, float(best)


def _similarity(ssd, pixels):
    return 1.0 - float(np.sqrt(max(float(ssd), 0.0) / (3.0 * pixels))) / 255.0


def _shortlist(own, cell, tp, th, keep=None, band=None, counted=None):
    """(indexes, tied): the `shortlist` groups whose colours best agree with the cell's foreground (the share of the
    group's opaque pixels whose colour the foreground holds plus the share of the foreground the group's colours hold).
    Groups scoring exactly as the last one taken are taken too (equal colours, different pictures: the exact comparison
    decides), up to `shortlist` more; tied = equals still left off beyond that (no Found). keep: the cell's pixels the
    data mask leaves compared (None: all). band / counted: the cell's pixels outside the count band and the groups it
    applies to; those are ranked apart (`shortlist` of them, on the foreground less the band, as they are compared), so
    neither kind can crowd the other out."""
    if cell.empty is not None and own.shape == cell.empty.shape:
        fg = np.abs(own.astype(np.int16) - cell.empty.astype(np.int16)).max(2) > th["diff_px"]
    else:
        fg = np.ones(own.shape[:2], bool)
    if keep is not None:
        fg &= keep
    if band is None or counted is None or not counted.any():
        return _take(_agree(own, fg, tp), np.arange(len(tp.groups)), th["shortlist"])
    a, ta = _take(_agree(own, fg, tp), np.nonzero(~counted)[0], th["shortlist"])
    b, tb = _take(_agree(own, fg & band, tp), np.nonzero(counted)[0], th["shortlist"])
    return np.concatenate([a, b]), ta or tb


def _take(score, among, n):
    """(indexes, tied): the n best of the groups `among` by score, with those scoring exactly as the last one taken (up
    to n more); tied = equals still left off."""
    order = among[np.argsort(-score[among], kind="stable")]
    n = min(n, len(order))
    cap = min(2 * n, len(order))
    while n < cap and score[order[n]] == score[order[n - 1]]:
        n += 1
    return order[:n], bool(n < len(order) and score[order[n]] == score[order[n - 1]])


def _exact(region, g):
    """(similarity, (y, x), pixels) of one group by OpenCV's masked TM_SQDIFF (matching.score_map): no data mask."""
    s = matching.score_map(region, g.bgr, cv2.TM_SQDIFF, mask=None if g.pixels == g.mask.size else g.mask)
    lo, _, (x, y), _ = cv2.minMaxLoc(s)
    return _similarity(lo, g.pixels), (y, x), g.pixels


class _Planes:
    """One searched region under a mask fixed to the CELL (the data mask, the count band), where the icon slides: the
    squared difference over the pixels both the icon's opaque mask and `keep` select, at every placement. Exact on 8-bit
    pictures (float64 sums of integers): equal compared pixels give exactly equal results. Built once per cell and
    keep."""

    def __init__(self, region, keep):
        k = keep.astype(np.float64)
        i = region.astype(np.float64)
        self._p = np.concatenate([(k * (i * i).sum(2))[:, :, None], k[:, :, None] * i, k[:, :, None]], 2)

    def compare(self, g):
        """(similarity, (y, x), pixels) at the best placement (the most similar; the first in row order); pixels = the
        pixels compared there (0: similarity 0)."""
        h, w = g.mask.shape
        v = np.lib.stride_tricks.sliding_window_view(self._p, (h, w), axis=(0, 1))       # P, Q, 5, h, w (a view)
        m = (g.mask > 0).astype(np.float64)
        t = g.bgr.astype(np.float64).transpose(2, 0, 1) * m
        ssd = np.einsum("pqchw,chw->pq", v, np.concatenate([m[None], -2.0 * t, (t * t).sum(0)[None]]))
        n = np.einsum("pqhw,hw->pq", v[:, :, 4], m)
        sim = np.where(n > 0, 1.0 - np.sqrt(np.maximum(ssd, 0.0) / (3.0 * np.maximum(n, 1.0))) / 255.0, 0.0)
        i = int(np.argmax(sim))
        return float(sim.flat[i]), divmod(i, sim.shape[1]), int(n.flat[i])


class _Pack:
    """MAJOR-1 (review): EVERY group of the pack against one searched region at once, so that no Found rests on the
    shortlist. near() names the groups that may reach a similarity floor at some placement on the pixels they are
    compared on (their opaque pixels within `keep`, or within `keep_counted` for a picture of a count folder): a
    SUPERSET - a group is named when ssd - c n <= -q at a placement, c taken SLACK below the floor and q half the gap
    (q >= 5.9 for found_margin >= 0.03, 7.9 at Cosmic's 0.04; the float64 FFT error of these integer sums measured
    < 1e-7 on the Cosmic pack; a placement comparing no pixel gives 0, never named). The exact comparison then decides.
    Correlations by FFT, the inverse only for the rows a group's placements reach. Per scan, built at the first region
    that needs it (the item pictures' spectra, about 37 MB for the Cosmic pack and a 36 x 36 region; freed with the
    scan)."""

    SLACK = 1e-3

    def __init__(self, tp, count=None):
        self.tp = tp
        n = len(tp.groups)
        counted = np.zeros(n, bool) if count is None else \
            np.fromiter((bool(g.folders & count.folders) for g in tp.groups), bool, n)
        rows = np.array([g.mask.shape[0] for g in tp.groups], int).reshape(n)
        self.order = np.lexsort((rows, counted))                  # plain groups first, then counted; each by height
        self.split = int((~counted).sum())
        self._by = {}

    def _spectra(self, shape):
        if shape not in self._by:
            rh, rw = shape
            gs = [self.tp.groups[j] for j in self.order]
            fits = np.array([g.mask.shape[0] <= rh and g.mask.shape[1] <= rw for g in gs], bool).reshape(len(gs))
            spec = np.empty((len(gs), 5, rh * (rw // 2 + 1)), complex)                    # G, 5, M
            outside = np.ones((len(gs), rh, rw), bool)
            spans = []                                            # (rows reached, first, end): consecutive groups
            for a in range(0, len(gs), 64):                       # in blocks: no full-size spatial copy
                k = np.zeros((min(64, len(gs) - a), 5, rh, rw))
                for j in range(a, a + len(k)):
                    if fits[j]:
                        g = gs[j]
                        h, w = g.mask.shape
                        m = (g.mask > 0).astype(np.float64)
                        t = g.bgr.astype(np.float64).transpose(2, 0, 1) * m
                        k[j - a, 0, :h, :w], k[j - a, 1:4, :h, :w], k[j - a, 4, :h, :w] = m, -2.0 * t, (t * t).sum(0)
                        outside[j, :rh - h + 1, :rw - w + 1] = False
                        if spans and spans[-1][0] == rh - h + 1 and spans[-1][2] == j:
                            spans[-1][2] = j + 1
                        else:
                            spans.append([rh - h + 1, j, j + 1])
                spec[a:a + len(k)] = np.conj(np.fft.rfft2(k)).reshape(len(k), 5, -1)
            up = {p: np.exp(2j * np.pi * np.outer(np.arange(p), np.arange(rh)) / rh) / rh for p, _, _ in spans}
            self._by[shape] = (spec, outside, spans, up, bool(fits.all()))
        return self._by[shape]

    def near(self, region, keep, keep_counted, floor):
        """(group indexes, whole): the groups that may reach `floor`; whole = every group of the pack fits the region
        (a larger one is never named: it can be neither compared nor ruled out)."""
        rh, rw = region.shape[:2]
        spec, outside, spans, up, whole = self._spectra((rh, rw))
        lo = 255.0 * (1.0 - floor)
        hi = 255.0 * (1.0 - floor + self.SLACK)
        c, q = 3.0 * hi * hi, 1.5 * (hi * hi - lo * lo)
        i = region.astype(np.float64)
        prod = np.empty((spec.shape[0], spec.shape[2]), complex)
        for a, b, kp in ((0, self.split, keep), (self.split, spec.shape[0], keep_counted)):
            if a < b:
                kk = np.ones((rh, rw)) if kp is None else kp.astype(np.float64)
                planes = np.stack([kk * ((i * i).sum(2) - c), kk * i[:, :, 0], kk * i[:, :, 1], kk * i[:, :, 2], kk])
                prod[a:b] = np.einsum("gcm,cm->gm", spec[a:b], np.fft.rfft2(planes).reshape(5, -1))
        prod = prod.reshape(-1, rh, rw // 2 + 1)
        low = np.full(spec.shape[0], np.inf)
        for p, a, b in spans:
            d = np.fft.irfft(np.matmul(up[p], prod[a:b]), n=rw, axis=2)               # the rows placements reach
            d[outside[a:b, :p]] = np.inf
            low[a:b] = d.min((1, 2))
        return self.order[np.nonzero(low <= -q)[0]], whole


def scan_cell(picture, box, cell, tp, th, cancel=None, count=None, pack=None):
    """The wire dict of one cell (module docstring). `box`: the window's (x, y, w, h) in the picture; count: the data's
    Count or None; pack: a _Pack of tp and count shared by the cells of one scan (None: one for this cell)."""
    sp = th["search_px"]
    cx, cy = box[0] + cell.x, box[1] + cell.y
    x0, y0 = max(0, cx - sp), max(0, cy - sp)
    region = picture[y0:min(picture.shape[0], cy + cell.h + sp), x0:min(picture.shape[1], cx + cell.w + sp)]
    own = picture[cy:cy + cell.h, cx:cx + cell.w]
    rh, rw = region.shape[:2]
    oy, ox = cy - y0, cx - x0                             # the cell in the region
    base = None if cell.excl is None else \
        ~cell.excl[y0 - cy + MARGIN:y0 - cy + MARGIN + rh, x0 - cx + MARGIN:x0 - cx + MARGIN + rw]
    band = None
    if count is not None:
        band = np.ones((rh, rw), bool)
        band[max(0, oy + count.y):max(0, oy + count.y + count.h)] = False
    planes = {}

    def keep_of(t):
        if band is not None and t.folders & count.folders:
            return True, band if base is None else base & band
        return False, base

    def compare(t):
        counted, k = keep_of(t)
        if k is None:
            return _exact(region, t)
        if counted not in planes:
            planes[counted] = _Planes(region, k)
        return planes[counted].compare(t)

    own_keep = None if base is None else base[oy:oy + cell.h, ox:ox + cell.w]
    counted = None if band is None else np.fromiter((bool(t.folders & count.folders) for t in tp.groups), bool,
                                                    len(tp.groups))
    exact, skipped = [], []
    short, tied = _shortlist(own, cell, tp, th, own_keep, None if band is None else band[oy:oy + cell.h, ox:ox + cell.w],
                             counted)
    for i, g in enumerate(short):
        if cancel is not None and i % 8 == 0 and cancel():
            raise Cancelled()
        t = tp.groups[g]
        if t.bgr.shape[0] <= rh and t.bgr.shape[1] <= rw:
            exact.append((*compare(t), int(g)))
        else:
            skipped.append(int(g))                        # not compared: it can be neither ruled out nor named
    exact.sort(key=lambda e: -e[0])
    best = exact[0] if exact else (0.0, (0, 0), 0, None)
    # O-2 under the mask: groups whose compared pixels are identical score exactly alike - ONE group, never Found
    same = [e for e in exact if e[0] == best[0]] if exact else []
    second = exact[len(same)][0] if len(exact) > len(same) else 0.0
    empty_like = cell.empty is not None and own.shape == cell.empty.shape and _rms(own, cell.empty, own_keep) <= \
        th["empty_rms"]
    if empty_like and best[0] < th["check_score"]:
        return {"code": cell.code, "status": "empty"}
    g = tp.groups[best[3]] if best[3] is not None else None
    if (g is not None and not empty_like and not skipped and not tied and len(same) == 1
            and best[0] >= th["found_score"] and best[0] - second >= th["found_margin"] and len(g.items) == 1
            and best[2] >= th["min_pixels"]):
        k = keep_of(g)[1]
        at = (y0 + best[1][0] - cy, x0 + best[1][1] - cx)
        if _explained(own, cell, g, at, th, None if k is None else k[oy:oy + cell.h, ox:ox + cell.w]):
            # MAJOR-1 (review): the whole pack, every kind, on the pixels each group is compared on - Found only if no
            # other group ties the best or comes within found_margin of it; else Check offering those
            if cancel is not None and cancel():
                raise Cancelled()
            near, whole = (_Pack(tp, count) if pack is None else pack).near(
                region, base, None if band is None else band if base is None else base & band,
                best[0] - th["found_margin"])
            done = {e[3] for e in exact}
            close = [e for e in ((*compare(tp.groups[j]), int(j)) for j in near if int(j) not in done)
                     if not best[0] - e[0] >= th["found_margin"]]
            if whole and not close:
                return {"code": cell.code, "status": "found", "item": g.items[0]}
            exact = sorted(exact + close, key=lambda e: -e[0])
            best = exact[0]
            same = [e for e in exact if e[0] == best[0]]
    cands, keep = [], 0
    if g is not None and best[0] >= th["check_score"]:
        for e in same:                                    # identical pictures: every member, never one
            cands += tp.groups[e[3]].items
        keep = len(cands)
        for e in exact[len(same):]:
            if e[0] >= th["check_score"] and e[0] >= best[0] - th["check_band"]:
                cands += tp.groups[e[3]].items
    cands = list(dict.fromkeys(cands))[:max(th["max_candidates"], keep)]
    for j in skipped:                                     # not compared: offered (never cut), never ruled out
        cands += [i for i in tp.groups[j].items if i not in cands]
    return {"code": cell.code, "status": "check", "candidates": cands}


def _rms(a, b, keep=None):
    """The rms difference of two same-sized BGR pictures over the kept pixels (None: all; none kept: infinite)."""
    d = (a.astype(np.float32) - b.astype(np.float32)) ** 2
    if keep is not None:
        if not keep.any():
            return float("inf")
        d = d[keep]
    return float(np.sqrt(np.mean(d)))


def _explained(own, cell, g, at, th, keep=None):
    """False without the cell's empty reference (B (review): Found needs it); else True when at most max_unexplained of
    the cell's compared pixels (`keep`; None: all) differ from the empty cell by more than diff_px outside the footprint
    of the icon placed at `at` (y, x of its cut-out relative to the cell)."""
    if cell.empty is None or own.shape != cell.empty.shape:
        return False
    diff = np.abs(own.astype(np.int16) - cell.empty.astype(np.int16)).max(2) > th["diff_px"]
    total = diff.size
    if keep is not None:
        diff &= keep
        total = int(keep.sum())
    cover = np.zeros(diff.shape, bool)
    y, x = at[0] + g.foot_at[0], at[1] + g.foot_at[1]
    h, w = g.foot.shape
    ya, xa, yb, xb = max(0, y), max(0, x), min(diff.shape[0], y + h), min(diff.shape[1], x + w)
    if ya < yb and xa < xb:
        cover[ya:yb, xa:xb] = g.foot[ya - y:yb - y, xa - x:xb - x]
    return total > 0 and float((diff & ~cover).sum()) <= th["max_unexplained"] * total


def scan(picture, data, tp=None, cancel=None, clock=time.monotonic):
    """The ScanResult of one BGR uint8 picture (never kept, never changed). cancel(): checked between cells and within
    each cell's shortlist (raises Cancelled). tp: the item pictures (default: templates(data.pack, mask_alpha))."""
    t0 = clock()
    if not (isinstance(picture, np.ndarray) and picture.ndim == 3 and picture.shape[2] == 3
            and picture.dtype == np.uint8):
        raise ValueError("a BGR uint8 picture is needed")
    status, box, score = locate(picture, data)
    if status != "done":
        return ScanResult(status, (), box, score, int((clock() - t0) * 1000))
    if tp is None:
        tp = templates(data.pack, data.thresholds["mask_alpha"], data.client)
    cells, pack = [], _Pack(tp, data.count)
    for c in data.cells:
        if cancel is not None and cancel():
            raise Cancelled()
        cells.append(scan_cell(picture, box, c, tp, data.thresholds, cancel, data.count, pack))
    return ScanResult("done", tuple(cells), box, score, int((clock() - t0) * 1000))
