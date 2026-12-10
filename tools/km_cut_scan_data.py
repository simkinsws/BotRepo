"""INTERNAL offline tool (development checkout only; release_build excludes `tools`): cuts the Cosmic key-scan reference
data (msbot/assets/keys/scan/cosmic/, schema keyscan.1, read by msbot.key_scan) from the owner's two T pictures, so the
data is reproducible from them. No game, no window, no input, no capture: it reads two PNG files and writes the folder.

    .venv-ui\\Scripts\\python.exe -m tools.km_cut_scan_data <shot1.png> <shot9.png> [--out <folder>]

- shot1.png (T, owner 2026-12-10): the key settings window with the owner's keys. The window is at WINDOW_AT (measured
  on it: the window outline). It gives the ANCHOR (the title bar "KEYBOARD SETTING") and the stack-count band (its
  Delete cell holds a White Potion with a count; COUNT_FROM: compared with shot 9's empty Delete cell with the pack
  picture drawn on it, only the count's rows differ).
- shot9.png (T, owner: CLEAR ALL in the key window, captured, then CANCEL): every slot empty. It gives the EMPTY
  reference of every cell and the LABEL MASK (the drawn key labels: red, blue on the F-keys, +- LABEL_GROW px). Its
  window is located by the anchor (KS.locate with THRESHOLDS: unique, wholly inside).
- CELLS: the 71 key slots (32 x 32) in window coordinates, measured on shot 1 (a slot = a key whose label is red or
  blue; its top-left = the label's top-left - (6, 6), except Space, whose label starts 2 px further in, and both Shifts,
  measured on the Haste icons of the owner's earlier screenshot 01.png, used for nothing else). Grey-labelled keys
  (Esc MENU, Tab MOVE MENU, ScrollLock SCREEN SHOT, CapsLock, Backspace, Enter, ...) have no slot.
- THRESHOLDS: fixed on the T pictures only (shot 1 + shot 9), before any E / N picture was opened; PROVISIONAL until the
  D-4 gate (tools/km_scan_eval.py) measured them.
Everything here is data for one client; msbot.key_scan stays generic.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from msbot import key_scan as KS  # noqa: E402

OUT = ROOT / "msbot" / "assets" / "keys" / "scan" / "cosmic"
WINDOW_AT = (72, 118)                       # shot 1: the window's top-left (its outline)
WINDOW = (629, 373)                         # w, h (outline x 72-700, y 118-490 on shot 1)
ANCHOR = (4, 4, 126, 20)                    # x, y, w, h in the window: the title bar with "KEYBOARD SETTING"
SLOT = 32
F_ROW = [("F%d" % (i + 1), x, 27) for i, x in enumerate((82, 116, 150, 184, 226, 260, 294, 328, 370, 404, 438, 472))]
CELLS = (F_ROW
         + [("Backquote", 14, 66)] + [("Digit%d" % ((i + 1) % 10), 48 + 34 * i, 66) for i in range(10)]
         + [("Minus", 388, 66), ("Equal", 422, 66), ("Insert", 514, 66), ("Home", 548, 66), ("PageUp", 582, 66)]
         + [("Key" + c, 64 + 34 * i, 99) for i, c in enumerate("QWERTYUIOP")]
         + [("BracketLeft", 404, 99), ("BracketRight", 438, 99), ("Backslash", 472, 99), ("Delete", 514, 99),
            ("End", 548, 99), ("PageDown", 582, 99)]
         + [("Key" + c, 81 + 34 * i, 132) for i, c in enumerate("ASDFGHJKL")]
         + [("Semicolon", 387, 132), ("Quote", 421, 132)]
         + [("ShiftLeft", 38, 165)] + [("Key" + c, 98 + 34 * i, 165) for i, c in enumerate("ZXCVBNM")]
         + [("Comma", 336, 165), ("Period", 370, 165), ("ShiftRight", 457, 165)]
         + [("ControlLeft", 22, 198), ("AltLeft", 122, 198), ("Space", 233, 198), ("AltRight", 348, 198),
            ("ControlRight", 461, 198)])
LABEL_GROW = 2                              # the label colour +- 2 px covers its white outline (measured on shot 1)
COUNT_FROM = ("Delete", "consume/2000002")  # shot 1's cell with a counted item, and that item's pack picture
COUNT_TOL = 2                               # a pixel differs from the pack picture by more than this: the count
COUNT_GROW = 1                              # rows around the count's rows
# Fixed on T only (shot 1: 46 key cells with an item, 25 empty; shot 9: 71 empty), measured with this data, every
# catalog picture compared in every cell (2026-12-10):
# - anchor: 1.000 on both, every other place <= 0.487;
# - the true picture scores exactly 1.0000 on all 46 cells (the drawing is pixel-exact outside the labels and the
#   count); the best OTHER picture <= 0.9156 (Chat to Guild in Guild's cell); smallest margin 0.0844 (Digit4);
# - compared pixels of a true picture >= 107 (Delete: a White Potion with its count under a wide label), else >= 683;
# - unexplained pixels of a true Found 0.0; rms of an occupied cell to its empty reference >= 83.4;
# - all 96 empty cells equal their reference exactly (rms 0.0); the best picture in an empty cell <= 0.8463;
# - the true picture's shortlist rank within its kind (counted / other) <= 5.
THRESHOLDS = {
    "anchor_score": 0.9, "anchor_margin": 0.2,          # T 1.0 / gap 0.513
    "search_px": 2, "mask_alpha": 255,                  # opaque pixels only (soft edges blend with the key cap)
    "min_pixels": 100,                                  # below T's smallest true count (107; its margin there 0.21)
    "found_score": 0.98,                                # T true 1.0; rms <= 5.1 of noise; T's best wrong 0.9156
    "found_margin": 0.04,                               # about half T's smallest margin (0.0844)
    "check_score": 0.88,                                # above T's best picture in an empty cell (0.8463)
    "check_band": 0.1, "max_candidates": 6,             # the offered candidates only (never a Found)
    "shortlist": 16,                                    # per kind; T's worst true rank 5 (cost: an empty cell
                                                        # compares up to 2 x 16 equal-scoring pictures of each kind)
    "empty_rms": 4.0,                                   # T empty 0.0, occupied >= 83.4
    "diff_px": 24, "max_unexplained": 0.02,             # T unexplained 0.0
}
GAME_IMAGE = ("GAME IMAGES: anchor.png, empty.png (and the label mask derived from it) are cut from the owner's lab "
              "screenshots of the authorized Cosmic client (owner O-3 / O-4, 2026-12-10). Internal only: not in the "
              "release bundle until the owner's INV-46 distribution decision.")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    """BGR uint8 of a PNG (an alpha channel must be fully opaque) and its file's SHA-256."""
    data = Path(path).read_bytes()
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.dtype != np.uint8 or img.ndim != 3:
        raise SystemExit(f"{path}: not an 8-bit colour picture")
    if img.shape[2] == 4:
        if (img[:, :, 3] != 255).any():
            raise SystemExit(f"{path}: has transparent pixels")
        img = img[:, :, :3]
    return np.ascontiguousarray(img), sha256(data)


def label_mask(window, cells=CELLS, grow=LABEL_GROW):
    """uint8 0 / 255 (window size): the drawn key labels (red fill; blue on the F-keys) +- `grow` px, only within the
    cells +- KS.MARGIN (where the scanner looks)."""
    b, g, r = (window[:, :, i].astype(np.int16) for i in range(3))
    colour = ((r >= 200) & (g <= 90) & (b <= 90)) | ((b >= 200) & (r <= 120) & (g >= 100) & (g <= 220))
    near = np.zeros(colour.shape, bool)
    for _, x, y in cells:
        near[max(0, y - KS.MARGIN):y + SLOT + KS.MARGIN, max(0, x - KS.MARGIN):x + SLOT + KS.MARGIN] = True
    m = cv2.dilate((colour & near).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=grow) > 0
    return np.where(m & near, 255, 0).astype(np.uint8)


def count_band(cell, empty, keep, icon_bgra, tol=COUNT_TOL, grow=COUNT_GROW):
    """(y, h, pixels): the rows (+- grow) where `cell` (a slot showing the item with its count) differs by more than
    `tol` from its empty reference with the item's pack picture drawn on it (alpha-blended, at the placement that
    explains most of the cell), over the pixels the label mask leaves (`keep`); pixels = the differing pixels there."""
    ih, iw = icon_bgra.shape[:2]
    al = icon_bgra[:, :, 3:4].astype(np.float64) / 255.0
    best = None
    for oy in range(cell.shape[0] - ih + 1):
        for ox in range(cell.shape[1] - iw + 1):
            exp = empty.astype(np.float64)
            reg = exp[oy:oy + ih, ox:ox + iw]
            exp[oy:oy + ih, ox:ox + iw] = np.floor(icon_bgra[:, :, :3] * al + reg * (1 - al) + 0.5)
            d = (np.abs(cell.astype(np.float64) - exp).max(2) > tol) & keep
            if best is None or int(d.sum()) < best[0]:
                best = (int(d.sum()), d)
    rows = np.nonzero(best[1].any(1))[0]
    if not len(rows):
        raise SystemExit("count: the cell does not differ from the item's picture on its empty reference")
    top, bottom = max(0, int(rows.min()) - grow), min(cell.shape[0] - 1, int(rows.max()) + grow)
    return top, bottom - top + 1, best[0]


def cut(shot1, shot9, out=OUT):
    """Writes anchor.png, empty.png, mask.png and scan.json into `out`; returns the scan.json document."""
    pic1, sha1 = read(shot1)
    pic9, sha9 = read(shot9)
    wx, wy = WINDOW_AT
    win1 = pic1[wy:wy + WINDOW[1], wx:wx + WINDOW[0]]
    ax, ay, aw, ah = ANCHOR
    anchor = np.ascontiguousarray(win1[ay:ay + ah, ax:ax + aw])
    probe = KS.ScanData("cosmic", "probe", "cosmic", WINDOW, anchor, (ax, ay), (), dict(THRESHOLDS), "probe")
    for name, pic in (("shot 1", pic1), ("shot 9", pic9)):
        st, box, score = KS.locate(pic, probe)
        if st != "done":
            raise SystemExit(f"{name}: the window is not located ({st}, {score:.3f})")
        if name == "shot 1" and box[:2] != WINDOW_AT:
            raise SystemExit(f"shot 1: the anchor locates the window at {box[:2]}, not {WINDOW_AT}")
        if name == "shot 9":
            win9 = np.ascontiguousarray(pic9[box[1]:box[1] + WINDOW[1], box[0]:box[0] + WINDOW[0]])
    mask = label_mask(win9)
    excl = mask > 0
    code, art = COUNT_FROM
    cx, cy = next((x, y) for c, x, y in CELLS if c == code)
    icon = cv2.imdecode(np.frombuffer((ROOT / "msbot" / "assets" / "keys" / "icons" / "cosmic" / f"{art}.png")
                                      .read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    keep = ~excl[cy:cy + SLOT, cx:cx + SLOT]
    band_y, band_h, npx = count_band(win1[cy:cy + SLOT, cx:cx + SLOT], win9[cy:cy + SLOT, cx:cx + SLOT], keep, icon)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    recs = {}
    for name, img in (("anchor.png", anchor), ("empty.png", win9), ("mask.png", mask)):
        ok, enc = cv2.imencode(".png", img)
        if not ok:
            raise SystemExit(f"{name}: not encoded")
        data = enc.tobytes()
        (out / name).write_bytes(data)
        recs[name] = sha256(data)
    doc = {
        "schema": KS.SCHEMA, "client": "cosmic", "pack": "cosmic", "version": "cosmic.1",
        "provisional": "PROVISIONAL: every threshold and the count band were fixed on the T pictures only (shot 1 + "
                       "shot 9) before any E / N picture was opened; the D-4 gate (tools/km_scan_eval.py) measures "
                       "them.",
        "game_image": GAME_IMAGE,
        "sources": [{"file": Path(shot1).name.lower(), "sha256": sha1}, {"file": Path(shot9).name.lower(), "sha256": sha9}],
        "window": {"w": WINDOW[0], "h": WINDOW[1]},
        "anchor": {"file": "anchor.png", "sha256": recs["anchor.png"], "x": ax, "y": ay, "w": aw, "h": ah},
        "empty": {"file": "empty.png", "sha256": recs["empty.png"]},
        "mask": {"file": "mask.png", "sha256": recs["mask.png"]},
        "count": {"y": band_y, "h": band_h, "folders": ["consume"],
                  "provisional": f"PROVISIONAL, one sample: shot 1's {code} cell ({art}, a 3-digit count) differs "
                                 f"from shot 9's empty {code} cell with the pack picture drawn on it only on rows "
                                 f"{band_y + COUNT_GROW}-{band_y + band_h - 1 - COUNT_GROW} (+- {COUNT_GROW}); the band "
                                 f"is the cell's full width (one sample: the count's alignment and its rows for "
                                 f"other items are not established)"},
        "cells": [{"code": c, "x": x, "y": y, "w": SLOT, "h": SLOT, "empty": True} for c, x, y in CELLS],
        "thresholds": dict(THRESHOLDS),
    }
    bad = KS.data_problems(doc)
    if bad:
        raise SystemExit("; ".join(bad))
    (out / "scan.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8",
                                   newline="\r\n")              # the committed bytes, on every system
    print(f"cut {len(CELLS)} cells; anchor {aw}x{ah}; label mask {int(excl.sum())} px; count band rows "
          f"{band_y}-{band_y + band_h - 1} ({npx} count pixels)")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("shot1")
    ap.add_argument("shot9")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    cut(a.shot1, a.shot9, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
