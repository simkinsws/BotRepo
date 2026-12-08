"""Annotated visual examples for the onboarding wizard's calibration steps (release 0.1.3, package W1).

Static pictures bundled with the React interface: crops of the lab's own LOSSLESS client captures (800x600 PNG stills
written by tools/observe_movement.py; never the 400x300 session frames or video frames) with MARKS ONLY: a rectangle or a
click point, a check / cross badge and, on the head steps, an arrow for the way the character faces. No words: the
wizard step says them.

Every mark is the selection the EXISTING calibration code needs, and nothing is written unless the mark does what the
example claims, checked by that code itself on the source frames (verify()):
- a correct example passes the existing check and gives the working result;
- an incorrect example is either refused by an existing check, or accepted and then measurably wrong (each says how).
The code checked: msbot.calibration_flow.CalibrationFlow (head, feet, name tag, marker; the same flow the React
calibration screen runs), msbot.perception.vitals.bar_percent (HP / MP, what 'Test on this frame' reports),
msbot.perception.minimap (the automatic minimap rectangle and the marker) and msbot.title_check.observe with the map's
recognition title (msbot.geometry_catalog.linked_titles).

The lab character appears as an ILLUSTRATION only: nothing reads these pictures for recognition (every customer
calibrates their own character). They are game images: listed for the owner-managed game-images distribution gate in
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/onboarding_013/w1/ASSETS.md; their bundle-manifest entry (the web build's
onboarding/*.png) is added at integration.

Where they go: webui/public/onboarding/<id>.png. Vite copies public/ unchanged into the build (msbot/ui/web/onboarding/),
so the page refers to them as "./onboarding/<id>.png" (base "./"). Not imported from src/: an imported picture is
renamed with a hash or inlined into the script, which would hide game images from the distribution gate.

Usage (development checkout, .venv-ui; reads the source stills, which stay outside the repository):
    python -m tools.onboarding_examples              write the pictures (after every check passed)
    python -m tools.onboarding_examples --check      only compare the committed pictures with a fresh rendering
    python -m tools.onboarding_examples --sheet P    also write a contact sheet (labelled; evidence, not an asset)"""
import argparse
import hashlib
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from msbot.calibration_flow import CalibrationFlow  # noqa: E402
from msbot.config import CharacterConfig, MinimapConfig, Profile, character_key  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import Status  # noqa: E402
from msbot.perception.auto_template import FEET_RANGE  # noqa: E402
from msbot.perception.character import detect_character  # noqa: E402
from msbot.perception.minimap import find_marker, find_minimap_rect  # noqa: E402
from msbot.perception.name_tag import tight_to_text  # noqa: E402
from msbot.perception.vitals import bar_percent  # noqa: E402

OUT = ROOT / "webui" / "public" / "onboarding"
SOURCE_ROOT = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out")
SESSION = "movement_100040000_20261130_210127"     # read-only FSoE (100040000) ground observation, 2026-11-30
MAP_ID = "100040000"                               # The Forest South of Ellinia


@dataclass(frozen=True)
class Source:
    path: str            # relative to SOURCE_ROOT
    sha256: str
    what: str


SOURCES = {
    "left": Source(f"{SESSION}/frame_0171.png", "93b7570fc56ab858d32242aea0b4c3136f372bf149210b9ac7f9724e4c478342",
                   "standing on the ground, facing LEFT, eyes open; HP 689/689, MP 445/445; minimap open with its title"),
    "right": Source(f"{SESSION}/frame_0170.png", "cf967242cdc2d1ee77c81e1acea1cd6643d46a20907db959ad1048d6674a2e4a",
                    "the same spot one still earlier, facing RIGHT"),
    "blink": Source(f"{SESSION}/frame_0193.png", "3096be224b7d7c26c8074860faad52532e3b82e9f576dc52ee7d66daf6ca00ba",
                    "facing LEFT with the eyes closed (a blink); used only to verify the eye-box example, never drawn"),
}

# crops (client pixels, x2 / y2 exclusive) and their integer scale (nearest neighbour: the game's pixels stay sharp)
CHAR_L = (450, 320, 560, 480)        # around the character of 'left' (head centre x 504.5)
CHAR_R = (461, 320, 571, 480)        # around the character of 'right' (head centre x 515.5)
HUD = (200, 558, 450, 600)           # the status bar: HP and MP bars with their labels and numbers
MINIMAP = (0, 0, 230, 200)           # the minimap window: title header and map picture
CHAR_SCALE, HUD_SCALE, MINIMAP_SCALE = 3, 2, 2

HEAD_L = (497, 344, 512, 359)        # 15x15 on the hair above the eyes (the lab's working head template, facing left)
HEAD_R = (508, 344, 523, 359)        # the same part, facing right
FEET = (504, 404)                    # where the shoes touch the grass: 60 px below the head box top (the lab's value)
NAME = (486, 406, 528, 424)          # the user's drag around the name tag; the flow cuts it to the text
HP_BAR = (220, 582, 325, 596)        # exactly the coloured HP bar (the lab's working HP rectangle)
MP_BAR = (328, 582, 433, 596)        # exactly the coloured MP bar
MAP_PICTURE = (5, 71, 223, 185)      # the map picture = what the automatic detection finds (and 'Fix minimap' stores)
MARKER = (172, 168)                  # the yellow player marker's centre


@dataclass(frozen=True)
class Example:
    id: str              # the picture's file name without .png
    step: str            # the wizard step it belongs to
    target: str          # the calibration_flow target key ('map' for the map step: no calibration target)
    ok: bool             # True: the correct selection; False: a real mistake
    source: str          # a key of SOURCES
    crop: tuple
    scale: int
    check: str           # what verify() asserts (CHECKS)
    rect: tuple = None   # the selection, client pixels (x1, y1, x2, y2), x2 / y2 exclusive as CalibrationFlow.select_rect
    point: tuple = None  # the click, client pixels (x, y)
    facing: str = None   # the arrow drawn: the way the character in the picture faces

    @property
    def size(self):
        x1, y1, x2, y2 = self.crop
        return (x2 - x1) * self.scale, (y2 - y1) * self.scale


EXAMPLES = (
    # step "map": automatic identification reads the minimap title (title_check); nothing to select
    Example("map_title_ok", "map", "map", True, "left", MINIMAP, MINIMAP_SCALE, "title_ok", rect=(48, 45, 195, 59)),
    # step "appearance": the head, facing left and facing right
    Example("head_left_ok", "appearance", "char_left", True, "left", CHAR_L, CHAR_SCALE, "head_ok", rect=HEAD_L,
            facing="left"),
    Example("head_right_ok", "appearance", "char_right", True, "right", CHAR_R, CHAR_SCALE, "head_ok", rect=HEAD_R,
            facing="right"),
    Example("head_bad_whole_character", "appearance", "char_left", False, "left", CHAR_L, CHAR_SCALE, "flow_refused",
            rect=(485, 338, 529, 425), facing="left"),
    Example("head_bad_eyes", "appearance", "char_left", False, "left", CHAR_L, CHAR_SCALE, "head_blink",
            rect=(497, 352, 512, 367), facing="left"),
    Example("head_bad_wrong_facing", "appearance", "char_right", False, "left", CHAR_L, CHAR_SCALE, "head_facing",
            rect=HEAD_L, facing="left"),
    # step "feet": one click where the feet touch the ground
    Example("feet_ok", "feet", "char_feet", True, "left", CHAR_L, CHAR_SCALE, "feet_ok", point=FEET),
    Example("feet_bad_head", "feet", "char_feet", False, "left", CHAR_L, CHAR_SCALE, "feet_at_head", point=(504, 345)),
    Example("feet_bad_below", "feet", "char_feet", False, "left", CHAR_L, CHAR_SCALE, "feet_too_low", point=(504, 466)),
    # step "name": a box around the name tag only (the text is cut out automatically)
    Example("name_ok", "name", "char_name", True, "left", CHAR_L, CHAR_SCALE, "name_ok", rect=NAME),
    Example("name_bad_whole_character", "name", "char_name", False, "left", CHAR_L, CHAR_SCALE, "flow_refused",
            rect=(480, 336, 532, 426)),
    Example("name_bad_below_tag", "name", "char_name", False, "left", CHAR_L, CHAR_SCALE, "flow_refused",
            rect=(486, 425, 528, 440)),
    # step "bars": HP and MP, exactly over the coloured bar
    Example("hp_ok", "bars", "hp", True, "left", HUD, HUD_SCALE, "bar_ok", rect=HP_BAR),
    Example("hp_bad_label_and_numbers", "bars", "hp", False, "left", HUD, HUD_SCALE, "bar_refused",
            rect=(214, 566, 330, 598)),
    Example("hp_bad_mp_bar", "bars", "hp", False, "left", HUD, HUD_SCALE, "bar_refused", rect=MP_BAR),
    Example("mp_ok", "bars", "mp", True, "left", HUD, HUD_SCALE, "bar_ok", rect=MP_BAR),
    Example("mp_bad_label_and_numbers", "bars", "mp", False, "left", HUD, HUD_SCALE, "bar_refused",
            rect=(322, 566, 438, 598)),
    # manual fallbacks (shown only when the automatic minimap or marker detection fails)
    Example("minimap_ok", "map", "minimap", True, "left", MINIMAP, MINIMAP_SCALE, "minimap_ok", rect=MAP_PICTURE),
    Example("minimap_bad_part", "map", "minimap", False, "left", MINIMAP, MINIMAP_SCALE, "minimap_no_marker",
            rect=(5, 71, 110, 185)),
    Example("marker_ok", "map", "marker", True, "left", MINIMAP, MINIMAP_SCALE, "marker_ok", point=MARKER),
    Example("marker_bad_map_art", "map", "marker", False, "left", MINIMAP, MINIMAP_SCALE, "flow_refused",
            point=(60, 120)),
)
CHECKS = ("title_ok", "head_ok", "head_blink", "head_facing", "flow_refused", "feet_ok", "feet_at_head", "feet_too_low",
          "name_ok", "bar_ok", "bar_refused", "minimap_ok", "minimap_no_marker", "marker_ok")


def example(eid):
    return next(e for e in EXAMPLES if e.id == eid)


# ------------------------------------------------------------------------------------------------ sources
def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_sources(root=SOURCE_ROOT):
    """{key: BGR frame} after the SHA-256 check; None when a source is missing (another machine). A source that exists
    with another hash raises: the pictures were made from these exact frames."""
    out = {}
    for k, s in SOURCES.items():
        p = Path(root) / s.path
        if not p.is_file():
            return None
        h = sha256(p)
        if h != s.sha256:
            raise ValueError(f"source {s.path}: SHA-256 {h} differs from the recorded {s.sha256}")
        f = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if f is None or f.shape[:2] != (600, 800):
            raise ValueError(f"source {s.path} is not an 800x600 picture")
        out[k] = f
    return out


# ------------------------------------------------------------------------------------------------ verification
def _flow(frame, profile=None):
    fl = CalibrationFlow(profile or Profile(), frame)
    fl.confirm = lambda title, text: True        # 'replace?' / 'wrong object?' questions: yes (no template to replace)
    return fl


def _apply(fl, ex):
    if ex.rect is not None:
        fl.select_rect(*ex.rect)
    else:
        fl.select_point(*ex.point)
    return fl.apply(ex.target)


def _best(frame, template):
    return float(cv2.minMaxLoc(cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED))[1])


def head_profile(frames):
    """The profile after the correct head (left) step, made by the flow itself."""
    fl = _flow(frames["left"])
    said = _apply(fl, example("head_left_ok"))
    assert not said.error, said.text
    return fl.profile


def feet_profile(frames):
    """... and after the correct feet step (the name offset is stored relative to the feet: feet first)."""
    fl = _flow(frames["left"], head_profile(frames))
    said = _apply(fl, example("feet_ok"))
    assert not said.error, said.text
    return fl.profile


def verify(ex, frames):
    """(passed, detail): whether the existing code does with this selection what the example shows."""
    thr = CharacterConfig().threshold
    f = frames[ex.source]
    c = ex.check
    if c == "title_ok":
        from msbot import geometry_catalog as GC
        from msbot import maplib, title_check
        t = GC.linked_titles(GC.ROOT, "cosmic").get(MAP_ID)
        if t is None:
            return False, "no recognition title for the map"
        o = title_check.observe(f, [(MAP_ID, t)])[0]
        x1, y1, x2, y2 = maplib.TITLE_ROI
        _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(f[y1:y2, x1:x2], t, cv2.TM_CCOEFF_NORMED))
        where = (x1 + x, y1 + y, x1 + x + t.shape[1], y1 + y + t.shape[0])
        ok = o.matches and o.bright and o.missing == 0 and not o.continues and tuple(ex.rect) == where
        return ok, f"title score {o.score:.3f} (TITLE_MIN {maplib.TITLE_MIN}), bright {o.bright}, at {where}"
    if c in ("flow_refused", "head_ok", "head_blink", "head_facing"):
        prof = feet_profile(frames) if ex.target == "char_name" else None
        fl = _flow(f, prof)
        said = _apply(fl, ex)
        if c == "flow_refused":
            return said.error, f"refused by the flow: {said.text}"
        if said.error:
            return False, f"the flow refused it: {said.text}"
        t = fl.profile.template(character_key(ex.target.split("_")[1]))
        if c == "head_ok":
            other = frames["blink"] if ex.source == "left" else frames["right"]
            s = _best(other, t)
            return s >= thr, f"{t.shape[1]}x{t.shape[0]} accepted; best score {s:.3f} on another still (threshold {thr})"
        if c == "head_blink":
            s, good = _best(frames["blink"], t), _best(frames["blink"], head_profile(frames).template(character_key("left")))
            return s < thr <= good, (f"accepted, but lost when the eyes blink: {s:.3f} < {thr} on the blink still "
                                     f"(the hair box: {good:.3f})")
        s = _best(frames["right"], t)                    # head_facing: a LEFT-facing head saved as 'facing right'
        return s < thr, f"accepted, but never matches a right-facing head: {s:.3f} < {thr} on the right-facing still"
    if c.startswith("feet"):
        fl = _flow(f, head_profile(frames))
        said = _apply(fl, ex)
        if c == "feet_at_head":          # refused by the flow's feet range (0.1.3 C1), with the character recognised
            pl = detect_character(f, fl.profile)[0]
            off = None if pl is None else int(ex.point[1] - pl.box[1])     # as the flow: click y - head box top
            return (bool(said.error) and off is not None and off < FEET_RANGE[0],
                    f"refused by the flow, offset {off} px < FEET_RANGE {FEET_RANGE}: feet at the head (E1): {said.text}")
        if said.error:
            return False, f"the flow refused it: {said.text}"
        off = fl.profile.character.feet_offset
        if c == "feet_ok":
            return FEET_RANGE[0] <= off <= FEET_RANGE[1], f"feet offset {off} px (FEET_RANGE {FEET_RANGE})"
        good = feet_profile(frames).character.feet_offset          # feet_too_low: against the correct click
        tol = FarmConfig().platform_tol_px
        return (FEET_RANGE[0] <= off <= FEET_RANGE[1] and abs(off - good) > tol,
                f"accepted (inside FEET_RANGE {FEET_RANGE}), but offset {off} px is {off - good} px below the feet "
                f"(platform tolerance {tol} px)")
    if c == "name_ok":
        fl = _flow(f, feet_profile(frames))
        said = _apply(fl, ex)
        if said.error:
            return False, f"the flow refused it: {said.text}"
        t = fl.profile.template(character_key("name"))
        cut = tight_to_text(f[ex.rect[1]:ex.rect[3], ex.rect[0]:ex.rect[2]])[1]
        dy = fl.profile.character.name_dy
        return dy > 0, f"cut to {t.shape[1]}x{t.shape[0]} px at {cut} of the drag; name centre {dy} px below the feet"
    if c.startswith("bar"):
        obs, st, det = bar_percent(f, ex.rect, ex.target)
        if c == "bar_ok":
            return st == Status.OK and obs.percent == 100.0, f"{st.value} {obs.percent if obs else ''} % ({det})"
        return st == Status.EMPTY_OR_MISALIGNED, f"{st.value}: {det}"
    if c.startswith("minimap"):
        auto, _ = find_minimap_rect(f, MinimapConfig())
        pos, st, det = find_marker(f, ex.rect, MinimapConfig(), style="cosmic")
        if c == "minimap_ok":
            same = auto is not None and tuple(ex.rect) == tuple(auto)
            return same and st == Status.OK, f"automatic rectangle {auto} (same: {same}); marker {st.value}"
        return st == Status.NOT_FOUND, f"marker {st.value}: {det}"
    if c == "marker_ok":
        fl = _flow(f)
        said = _apply(fl, ex)
        if said.error:
            return False, f"the flow refused it: {said.text}"
        pos, st, det = find_marker(f, MAP_PICTURE, fl.profile.minimap, style="cosmic")
        at = (MAP_PICTURE[0] + pos[0], MAP_PICTURE[1] + pos[1]) if pos else None
        return st == Status.OK and at is not None and abs(at[0] - ex.point[0] - 0.5) <= 1 and \
            abs(at[1] - ex.point[1] - 0.5) <= 1, f"{said.text}; marker found at {at} with that range"
    return False, f"unknown check {c!r}"


# ------------------------------------------------------------------------------------------------ drawing
GREEN = (94, 197, 34)        # BGR of #22c55e
RED = (68, 68, 239)          # BGR of #ef4444
DARK = (24, 24, 24)
WHITE = (255, 255, 255)
AA = cv2.LINE_AA


def _to(ex, x, y):
    """Client pixel (x, y) -> picture coordinates of its top-left corner."""
    return (x - ex.crop[0]) * ex.scale, (y - ex.crop[1]) * ex.scale


def _rect(img, ex, col):
    """The outline just OUTSIDE the selected pixels (they stay visible), on a dark underlay."""
    a, b = _to(ex, ex.rect[0], ex.rect[1]), _to(ex, ex.rect[2], ex.rect[3])
    p1, p2 = (a[0] - 2, a[1] - 2), (b[0] + 1, b[1] + 1)
    cv2.rectangle(img, (p1[0] - 1, p1[1] - 1), (p2[0] + 1, p2[1] + 1), DARK, 4, AA)
    cv2.rectangle(img, p1, p2, col, 2, AA)


def _point(img, ex, col):
    """A ring around the clicked pixel with four ticks pointing at it."""
    x, y = _to(ex, *ex.point)
    c = (x + ex.scale // 2, y + ex.scale // 2)
    r = 4 * ex.scale
    for colour, w in ((DARK, 5), (col, 2)):
        cv2.circle(img, c, r, colour, w, AA)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            cv2.line(img, (c[0] + dx * (r + 3), c[1] + dy * (r + 3)), (c[0] + dx * (r + 11), c[1] + dy * (r + 11)),
                     colour, w, AA)
    cv2.circle(img, c, 1, col, -1, AA)


def _arrow(img, ex, col):
    """The way the character faces, above its head."""
    x1, _ = _to(ex, ex.rect[0], ex.rect[1])
    x2, _ = _to(ex, ex.rect[2], ex.rect[3])
    cx, y, h = (x1 + x2) // 2, 22, 26
    a, b = ((cx + h, y), (cx - h, y)) if ex.facing == "left" else ((cx - h, y), (cx + h, y))
    cv2.arrowedLine(img, a, b, DARK, 7, AA, tipLength=0.4)
    cv2.arrowedLine(img, a, b, col, 3, AA, tipLength=0.4)


def _badge(img, ok, col):
    """A check (correct) or a cross (incorrect) in the top-right corner."""
    w = img.shape[1]
    c, r = (w - 19, 19), 14
    cv2.circle(img, c, r + 2, DARK, -1, AA)
    cv2.circle(img, c, r, col, -1, AA)
    if ok:
        pts = np.array([(c[0] - 7, c[1]), (c[0] - 2, c[1] + 5), (c[0] + 7, c[1] - 6)], np.int32)
        cv2.polylines(img, [pts], False, WHITE, 3, AA)
    else:
        for s in (1, -1):
            cv2.line(img, (c[0] - 6, c[1] - 6 * s), (c[0] + 6, c[1] + 6 * s), WHITE, 3, AA)


def render(ex, frames):
    """The picture of one example (BGR)."""
    x1, y1, x2, y2 = ex.crop
    img = cv2.resize(frames[ex.source][y1:y2, x1:x2], None, fx=ex.scale, fy=ex.scale, interpolation=cv2.INTER_NEAREST)
    col = GREEN if ex.ok else RED
    if ex.rect is not None:
        _rect(img, ex, col)
    if ex.point is not None:
        _point(img, ex, col)
    if ex.facing is not None:
        _arrow(img, ex, col)
    _badge(img, ex.ok, col)
    return img


def contact_sheet(images, cell_w=340, cols=4):
    """Evidence for the visual check (labelled, scaled to fit; NOT an asset). Each row is as high as its tallest
    picture."""
    label_h, pad = 22, 8
    fitted = []
    for eid, img in images:
        h, w = img.shape[:2]
        k = min(1.0, (cell_w - 10) / w)
        fitted.append((eid, cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA) if k < 1 else img))
    rows = [fitted[i:i + cols] for i in range(0, len(fitted), cols)]
    heights = [max(im.shape[0] for _, im in row) + label_h + pad for row in rows]
    sheet = np.full((sum(heights) + pad, cols * cell_w + pad, 3), 40, np.uint8)
    y = pad
    for row, rh in zip(rows, heights):
        for c, (eid, im) in enumerate(row):
            x = pad + c * cell_w
            sheet[y + label_h:y + label_h + im.shape[0], x:x + im.shape[1]] = im
            cv2.putText(sheet, eid, (x, y + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (230, 230, 230), 1, AA)
        y += rh
    return sheet


# ------------------------------------------------------------------------------------------------ main
def build(frames):
    """[(example, picture, detail)]; raises when any example fails its check (nothing is written then)."""
    out, bad = [], []
    for ex in EXAMPLES:
        passed, detail = verify(ex, frames)
        if not passed:
            bad.append(f"{ex.id}: {detail}")
        out.append((ex, render(ex, frames), detail))
    if bad:
        raise AssertionError("examples that do not show what they claim:\n  " + "\n  ".join(bad))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="compare the committed pictures, write nothing")
    ap.add_argument("--sheet", type=Path, help="also write a labelled contact sheet here (evidence)")
    a = ap.parse_args(argv)
    frames = load_sources()
    if frames is None:
        print(f"source stills not found under {SOURCE_ROOT}: nothing done")
        return 2
    built = build(frames)
    if a.check:
        diff = [ex.id for ex, img, _ in built
                if not (OUT / f"{ex.id}.png").is_file()
                or not np.array_equal(cv2.imread(str(OUT / f"{ex.id}.png"), cv2.IMREAD_COLOR), img)]
        print("all pictures match" if not diff else "differ: " + ", ".join(diff))
        return 1 if diff else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for ex, img, detail in built:
        if not cv2.imwrite(str(OUT / f"{ex.id}.png"), img, [cv2.IMWRITE_PNG_COMPRESSION, 9]):   # lossless; ~1/3 size
            raise OSError(ex.id)
        print(f"{ex.id:28} {img.shape[1]}x{img.shape[0]}  {detail}")
    if a.sheet:
        a.sheet.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(a.sheet), contact_sheet([(ex.id, img) for ex, img, _ in built]))
        print("contact sheet:", a.sheet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
