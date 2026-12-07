"""Cosmic lab only: cut a map's minimap TITLE line from a Cosmic (v83) frame into lab_titles/<pack_id>.png.
The Classic packs (maps/) are never touched: the lab launcher uses these titles instead (D11, D31).
  python tools/lab_title.py PACK_ID FRAME.png [MORE_FRAMES_OF_THE_SAME_MAP ...]
  python tools/lab_title.py PACK_ID --live          (one read-only capture of the 800x600 test window)
The title line is found where the Classic title of the same map matches best (same header layout, slightly different
font), cut to the end of its white text, then checked: >= TITLE_MIN on every given frame of this map."""
import os
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from msbot import maplib                                      # noqa: E402

LAB_TITLES = ROOT / "lab_titles"


def cut_title(frame, classic_title):
    x1, y1, x2, y2 = maplib.TITLE_ROI
    area = frame[y1:y2, x1:x2, :3]
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, classic_title, cv2.TM_CCOEFF_NORMED))
    h = classic_title.shape[0]
    line = area[y:y + h, :]
    cols = np.flatnonzero((line.min(axis=2) > 200).any(axis=0))  # columns with white pixels
    if len(cols) == 0:
        raise SystemExit("no title text found - is the minimap window open?")
    runs, s, p = [], cols[0], cols[0]
    for c in cols[1:]:
        if c - p > 1:
            runs.append((s, p)); s = c
        p = c
    runs.append((s, p))
    icon = max(range(len(runs)), key=lambda i: runs[i][1] - runs[i][0])   # the map icon: the widest white block
    text = runs[icon + 1:]
    if not text:
        raise SystemExit("no title text after the map icon")
    start, end = text[0][0], text[0][1]
    for a, b in text[1:]:                                        # letters/words: small gaps; the window border is
        if a - end > 8:                                          # further away
            break
        end = b
    return line[:, start - 1:end + 2].copy()


def score(frame, title):
    x1, y1, x2, y2 = maplib.TITLE_ROI
    return float(cv2.matchTemplate(frame[y1:y2, x1:x2, :3], title, cv2.TM_CCOEFF_NORMED).max())


if __name__ == "__main__":
    pid = sys.argv[1]
    pack = {p.id: p for p in maplib.load_packs()}[pid]
    if sys.argv[2] == "--live":
        os.environ["MSBOT_TEST_800X600"] = "1"
        from msbot.capture import WindowSource
        src = WindowSource("MapleStory"); f = src.grab(); src.close()
        if not f.ok:
            raise SystemExit(f"capture failed: {f.status} {f.detail}")
        frames = [f.image]
    else:
        frames = [cv2.imread(p) for p in sys.argv[2:]]
    title = cut_title(frames[0], pack.titles["classic"])   # the Classic title is the size reference (a new pack has no Cosmic one)
    scores = [round(score(f, title), 3) for f in frames]
    if min(scores) < maplib.TITLE_MIN:
        raise SystemExit(f"title not reliable on all frames: {scores} - nothing saved")
    LAB_TITLES.mkdir(exist_ok=True)
    cv2.imwrite(str(LAB_TITLES / f"{pid}.png"), title)
    others = {p.id: round(score(frames[0], p.titles["classic"]), 2) for p in maplib.load_packs() if p.id != pid}
    print(f"saved lab_titles/{pid}.png {title.shape[1]}x{title.shape[0]}; own frames {scores}; "
          f"Classic titles on this frame (must stay < {maplib.TITLE_MIN}): max {max(others.values())}")
