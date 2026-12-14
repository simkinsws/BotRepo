"""Character / monster calibration on a FROZEN frame, without any UI toolkit (V1 React migration, 2026-12-07).

This is the logic of the Calibrate dialog, moved out of it unchanged:
- what can be set (TARGETS), the current selection (a rectangle or a point), the target and the monster;
- the checks (sizes, wrong object, replace), the profile edits and Undo;
- the settings (methods, thresholds, minimap mode), 'Test on this frame' and the final profile.

Two views use this ONE flow: the Qt dialog (msbot.ui.calibration.CalibrationDialog, also the base of the modern one)
and the React screen (msbot.ui.calibration_commands). Neither re-implements it. Every edit works on a copy of the
profile; nothing is saved here (the caller saves the final profile through the existing save path).

Questions to the user go through three replaceable callbacks:
- confirm(title, text) -> bool;
- ask_name(default) -> str, or None when cancelled;
- live_frames() -> newer frames (default: up to 10 from grab_frame, 0.15 s apart; [] without a capture).
Every question is asked BEFORE anything changes. A view that cannot answer at once raises Question from the callback
(nothing has changed), asks the user, and runs the same action again with the answer (the React screen does).

Selection checks of release 0.1.3 (W2 part 2a; no recognition-engine change, no run-time cost):
- a head box (char_left / char_right) must pass the EXISTING background-like patch check of the monster quick setup
  (auto_template: almost one flat colour, or more than MAX_HITS places at its THRESHOLD on this frame), in
  head-specific words; one template match per selection (head_problem);
- the name tag's text must lie inside the engine's OWN name search window under the recognised head (name_window:
  engine.NAME_WIN_*, built as engine._name_step builds it), else the engine could never find it there.
A refusal carries its numbers in Say.extra["check"] (the page can show them); 'Test on this frame' carries what the
engine found as data in Say.extra["result"] (observation_result), next to its unchanged text."""
import time
from collections import namedtuple
from dataclasses import replace

import cv2
import numpy as np

from .config import (LEGACY_CLIENT, NAME_RE, MonsterConfig, character_key, crop, for_client, from_client, head_print,
                     monster_key, validate)
from .engine import NAME_WIN_DOWN, NAME_WIN_UP, NAME_WIN_X
from .observation import Status
from .perception.auto_template import FEET_RANGE, MAX_HITS, hits
from .perception.character import detect_character
from .perception.matching import split_mask
from .perception.monsters import detect_monsters
from .perception.name_tag import centre as name_centre

TARGETS = [
    ("mon_quick", "Monster - QUICK SETUP: drag a ~10x10 box on its most distinctive part (e.g. the eye), near your "
                  "character - facing, feet and checks are automatic"),
    ("char_left", "Character head - facing LEFT (drag ~15x15 on the HAIR, above the eyes - eyes blink)"),
    ("char_right", "Character head - facing RIGHT (same body region)"),
    ("char_feet", "Character feet (click the point where the feet touch the ground)"),
    ("char_name", "Character NAME TAG (required for ropes): drag a box around YOUR name under the character - the "
                  "text is cut out automatically; lines the character up with ropes, and helps when the face is "
                  "hidden (rope, back view)"),
    ("mon_left", "Monster - facing LEFT (drag ~10x10 on a stable part)"),
    ("mon_right", "Monster - facing RIGHT"),
    ("mon_feet", "Monster feet (click under the monster whose template you just took)"),
    ("hp", "HP bar (drag exactly over the coloured bar)"),
    ("mp", "MP bar (drag exactly over the coloured bar)"),
    ("minimap", "Minimap content area (manual mode; drag over the map picture)"),
    ("marker", "Player marker colour (click the yellow dot on the minimap)"),
]
# short labels and how-to texts of the targets (the modern dialog and the React screen show these)
TARGET_SHORT = {"mon_quick": "Monster - quick setup (recommended)", "char_left": "Character - facing left",
                "char_right": "Character - facing right", "char_feet": "Character feet",
                "char_name": "Character name tag (required for ropes)", "mon_left": "Monster - facing left",
                "mon_right": "Monster - facing right", "mon_feet": "Monster feet", "hp": "HP bar", "mp": "MP bar",
                "minimap": "Minimap area (manual)", "marker": "Minimap marker colour"}
TARGET_HOW = {"mon_quick": "Drag a small box (about 10x10) on the monster's most distinctive part, e.g. its eye, close "
                           "to your character. Facing, feet and checks are automatic.",
              "char_left": "Turn your character LEFT, then drag a box on the head: about 15x15 is recommended, centred "
                           "between the hair's edges, from the top of the hair to just above the eyebrows (the eyes "
                           "blink).",
              "char_right": "Press RIGHT = mirror of LEFT, or drag the same part of the head while facing right.",
              "char_feet": "Click the point where your character's feet touch the ground.",
              "char_name": "Required for ropes: drag a box around YOUR name under the character. Only the text is "
                           "kept. The bot lines your character up with ropes from it and uses it when the face is "
                           "hidden (rope, back view); the head still identifies the character.",
              "mon_left": "Drag about 10x10 on a stable part of a monster facing LEFT.",
              "mon_right": "Drag the same part of a monster facing RIGHT.",
              "mon_feet": "Click under the monster whose template you just took.",
              "hp": "Drag exactly over the coloured HP bar.", "mp": "Drag exactly over the coloured MP bar.",
              "minimap": "Drag over the minimap picture (switches the minimap to manual mode).",
              "marker": "Click the yellow dot (you) on the minimap."}
TARGET_KEYS = tuple(k for k, _ in TARGETS)
POINT_TARGETS = ("char_feet", "mon_feet", "marker")      # a click; every other target is a dragged rectangle
METHODS = (("ccoeff_color", "colour CCOEFF (default)"), ("ccorr_gray", "grayscale CCORR (researched)"))
MINIMAP_MODES = (("auto", "auto (detect each frame)"), ("manual", "manual (calibrated rectangle)"))
# the number settings: (lowest, highest, step, decimals) - the dialog's spin boxes are built from these, and a value
# from any view is held exactly as such a spin box holds it (rounded to its decimals, then kept inside its range)
SPINS = {"char_threshold": (0.5, 1.0, 0.005, 4), "monster_threshold": (0.5, 1.0, 0.01, 3),
         "interval": (0.0, 5.0, 0.05, 2)}
NAME_PROMPT = "Name of this monster type (letters, digits, space, - or _):"
ADD_PROMPT = "Monster name (letters, digits, space, - or _):"
TIP = "The frame is frozen. To capture the other facing, turn your character in game, then grab a new frame."
# auto_template.check_patch's flat-colour limit (grey standard deviation), the same value: check_patch keeps it as a
# literal and its 4-40 px size range and monster words do not fit a head, so the head check cannot call it
# (tests/test_calibration_checks.py pins that both refuse and accept the same patches)
FLAT_STD = 12
HEAD_WHERE = ("Put the box on the top of the hair, centred between the hair's edges (about 15x15 is recommended), "
              "see the example.")
HEAD_FLAT = "This box is almost one flat colour, so the bot cannot tell it apart from other places. " + HEAD_WHERE
HEAD_ALIKE = ("This box looks like {others} other place(s) in the picture, so the bot would confuse it. "
              + HEAD_WHERE)
NAME_WHERE = ("The bot would never find this name tag: the name tag is the dark label with your name UNDER your "
              "character's feet. The text cut from your box is {where}; the bot looks for the name only up to "
              f"{NAME_WIN_X} px to either side of the head and from {NAME_WIN_UP} px above to {NAME_WIN_DOWN} px "
              "below the feet. Drag a box around your name only.")
NAME_FEET_FIRST = ("Set the feet point first: the bot looks for the name tag relative to the feet, and with the feet "
                   "not set it would never find this one ({where}).")

Say = namedtuple("Say", "text error extra", defaults=(None,))   # one message for the result box (error: also a
#                                                                 warning); extra: data for the page, or None


class Question(Exception):
    """Raised by a view's callback that cannot answer now. Nothing has changed: ask, then run the action again."""

    def __init__(self, kind, title, text, default=None):
        super().__init__(text)
        self.kind, self.title, self.text, self.default = kind, title, text, default


class Refused(ValueError):
    """A selection check's refusal: the text for the user, and its numbers for the page (Say.extra["check"])."""

    def __init__(self, text, **check):
        super().__init__(text)
        self.check = check


def head_problem(frame, t):
    """The monster quick setup's background-like patch check (auto_template), applied to a head box: a Refused when
    the box is almost one flat colour or matches more than MAX_HITS places on the frame (its own place included, as
    check_patch counts), else None. One template match on the frame."""
    std = float(cv2.cvtColor(np.ascontiguousarray(t[..., :3]), cv2.COLOR_BGR2GRAY).std())
    if std < FLAT_STD:
        return Refused(HEAD_FLAT, kind="head_flat", std=round(std, 1))
    n = len(hits(frame, t))
    if n > MAX_HITS:
        return Refused(HEAD_ALIKE.format(others=n - 1), kind="head_alike", places=n, max_places=MAX_HITS)
    return None


def name_window(player):
    """The engine's name search window under a directly matched head, exactly as engine._name_step builds it."""
    return (player.x - NAME_WIN_X, player.feet_y - NAME_WIN_UP, player.x + NAME_WIN_X, player.feet_y + NAME_WIN_DOWN)


def record_heads(p):
    """INV-78 (review MAJOR 2), called just BEFORE a head picture changes: a feet point or a name tag that carries no
    head record (set before 0.1.5) was measured with the head pictures the profile has NOW, so that head is recorded.
    The change then makes it stale (readiness: action required) instead of letting it pass silently. Values that already
    carry a record, and items that are not set, are left as they are."""
    hp = head_print(p)
    if hp is None:
        return p
    c, ch = p.character, {}
    if not c.feet_head and FEET_RANGE[0] <= c.feet_offset <= FEET_RANGE[1]:
        ch["feet_head"] = hp
    if not c.name_head and p.template(character_key("name")) is not None:
        ch["name_head"] = hp
    return replace(p, character=replace(c, **ch)) if ch else p


# ---------------------------------------------------------------------------------------------- structured results
def _value(status):
    return getattr(status, "value", status)


def player_summary(o):
    """The recognised character of an Observation as page data (None when it was not found)."""
    pl = o.player
    if pl is None:
        return None
    return {"facing": pl.facing, "x": round(float(pl.x), 1), "top": round(float(pl.box[1]), 1),
            "feet_y": round(float(pl.feet_y), 1), "confidence": round(float(pl.confidence), 4),
            "status": _value(o.player_status)}


def name_summary(o, threshold):
    """The name tag the engine found on this Observation (its best match at or above the profile's name threshold,
    the engine's own test), or None. dx = name centre - character x (None without a character)."""
    if o.name_box is None or threshold is None or o.name_score < threshold:
        return None
    x, y = name_centre(o.name_box)
    return {"x": round(float(x), 1), "y": round(float(y), 1),
            "dx": None if o.player is None else round(float(x - o.player.x), 1)}


def vital_summary(v, status):
    """An HP / MP reading as page data; None when no reading was attempted (not calibrated, perception skipped)."""
    if _value(status) in (Status.NOT_CONFIGURED.value, Status.SKIPPED.value):
        return None
    return {"percent": None if v is None else round(float(v.percent), 1), "status": _value(status)}


def observation_result(o, profile):
    """'Test on this frame' as data (additive to its text): what the engine found on the frozen frame. "status" is
    the character status (also when no character was found)."""
    return {"status": _value(o.player_status), "player": player_summary(o),
            "name": name_summary(o, profile.character.name_threshold),
            "hp": vital_summary(o.hp, o.hp_status), "mp": vital_summary(o.mp, o.mp_status),
            "frame_size": [int(v) for v in o.frame_size]}


def _unanswered_confirm(title, text):
    raise Question("confirm", title, text)


def _unanswered_name(default):
    raise Question("name", "Monster name", NAME_PROMPT, default)


def spin_value(name, value):
    lo, hi, _, dec = SPINS[name]
    return min(max(round(float(value), dec), lo), hi)


def short_name(key):
    """Short label of a template key ('monster_orange_mushroom_left' -> 'orange_mushroom left')."""
    if key.startswith("character_"):
        return "character " + key.split("_")[1]
    if key.startswith("monster_"):
        name, facing = key[len("monster_"):].rsplit("_", 1)
        return f"{name} {facing}"
    return key


class CalibrationFlow:
    def __init__(self, profile, frame, grab_frame=None, client=None):
        """frame: BGR ndarray to calibrate on; grab_frame: optional callable returning a newer frame (or None).
        client (0.1.7 C1): the game client the frame's window was identified as (msbot.client.calibration_client(), the
        React screen passes it); None = not known: the profile's own values, exactly as before. For another client than
        Cosmic the flow edits the profile as that client sees it (config.for_client): the HP / MP bars, the minimap area
        and the character search area are its own; collect() puts them back in place (config.from_client), so
        calibrating Classic never changes the Cosmic values. Cosmic works exactly as before (the profile itself)."""
        self.client = client or LEGACY_CLIENT
        self.base = profile
        self.profile, self.frame, self.grab_frame = for_client(profile, self.client), frame, grab_frame
        self.view = frame                    # what to show: the frame, or the drawing of the last Test (display only)
        self.marked = None                   # a rectangle outlined on the view (the fixed minimap), display only
        self.sel = None; self.point = None
        self.sel_text = "Selection: none"
        self.last_monster_top = {}
        self.undo_stack = []                 # previous profiles (Undo)
        self.target = TARGETS[0][0]
        self.monster = None                  # the selected monster's name
        self.settings = {"method": None, "char_threshold": SPINS["char_threshold"][0],
                         "monster_threshold": SPINS["monster_threshold"][0], "interval": SPINS["interval"][0],
                         "minimap_mode": None}
        self.message = None                  # the last Say
        self.reloaded = False                # True when the last action reloaded the settings from the profile
        self.confirm = _unanswered_confirm
        self.ask_name = _unanswered_name
        self.live_frames = self._live_frames
        self.sleep = time.sleep
        self.reload()

    # ------------------------------------------------------------------ state
    def reload(self):
        """The settings from the profile (unsaved setting edits are dropped, as the dialog always did)."""
        p = self.profile
        names = [m.name for m in p.monsters]
        if self.monster not in names:
            self.monster = names[0] if names else None
        s = self.settings
        s["method"] = p.character.method if p.character.method in dict(METHODS) else None
        s["char_threshold"] = spin_value("char_threshold", p.character.threshold)
        s["interval"] = spin_value("interval", p.monster_interval_s)
        s["minimap_mode"] = p.minimap.mode if p.minimap.mode in dict(MINIMAP_MODES) else None
        self._load_monster_threshold()
        self.reloaded = True

    def _load_monster_threshold(self):
        m = self._monster()
        if m is not None:
            self.settings["monster_threshold"] = spin_value("monster_threshold", m.threshold)

    def select_monster(self, name):
        """Another monster chosen: its threshold is loaded (an unsaved edit of the previous one is dropped)."""
        self.monster = name or None
        self._load_monster_threshold()

    def set_settings(self, **values):
        for k, v in values.items():
            if k not in self.settings:
                raise ValueError(f"unknown setting {k}")
            self.settings[k] = spin_value(k, v) if k in SPINS else v

    def feet_text(self):
        mons = ", ".join(f"{m.name} {m.feet_offset}px" for m in self.profile.monsters)
        return f"character {self.profile.character.feet_offset}px | monsters: {mons or '-'}"

    def templates(self):
        return sorted(self.profile.templates.items())

    def selected_monster(self):
        """The MonsterConfig of the selected monster, or None."""
        return next((m for m in self.profile.monsters if m.name == self.monster), None)

    _monster = selected_monster

    def _replace_monster(self, m):
        self.profile = replace(self.profile, monsters=tuple(m if x.name == m.name else x for x in self.profile.monsters))

    def _say(self, text, error=False, extra=None):
        self.message = Say(text, error, extra)
        return self.message

    def _begin(self):
        self.reloaded = False

    # ------------------------------------------------------------------ selection and frame
    def select_rect(self, x1, y1, x2, y2):
        self.sel, self.point, self.marked = (x1, y1, x2, y2), None, None
        self.sel_text = f"Selection: rectangle ({x1},{y1})-({x2},{y2}), {x2 - x1}x{y2 - y1} px"

    def select_point(self, x, y):
        self.point, self.sel, self.marked = (x, y), None, None
        self.sel_text = f"Selection: point ({x},{y})"

    def clear_selection(self):
        self.sel = self.point = self.marked = None
        self.sel_text = "Selection: none (select again for the next item)"

    def grab_new(self):
        self._begin()
        f = self.grab_frame() if self.grab_frame else None
        if f is None:
            return self._say("No new frame available (is the capture running and valid?)", True)
        self.frame = self.view = f
        return None

    def _live_frames(self, n=10, dt=0.15):
        """Newer frames from the running capture (the monster walks and animates), or [] without one."""
        out = []
        if self.grab_frame is None:
            return out
        for _ in range(n):
            self.sleep(dt)
            fr = self.grab_frame()
            if fr is not None:
                out.append(fr)
        return out

    # ------------------------------------------------------------------ monsters
    def add_monster(self, name):
        self._begin()
        name = (name or "").strip()
        if not NAME_RE.match(name) or any(m.name == name for m in self.profile.monsters):
            return self._say(f"Invalid or duplicate monster name: {name!r}", True)
        self.profile = replace(self.profile, monsters=self.profile.monsters + (MonsterConfig(name),))
        self.monster = name
        self.reload()
        return None

    def remove_monster(self):
        self._begin()
        m = self._monster()
        if m is None:
            return None
        p = replace(self.profile, monsters=tuple(x for x in self.profile.monsters if x.name != m.name))
        for f in ("left", "right"):
            p = p.without_template(monster_key(m.name, f))
        self.profile = p
        self.reload()
        return None

    # ------------------------------------------------------------------ apply / undo
    def apply(self, key=None):
        """Apply the selection to `key` (default: the current target). Returns the Say for the result box."""
        self._begin()
        key = self.target if key is None else key
        before = self.profile
        try:
            msg = self._apply(key)
        except ValueError as e:
            return self._say(str(e), True, {"check": dict(e.check)} if isinstance(e, Refused) else None)
        if msg is None:                                   # cancelled by the user in a confirmation
            return self._say("Cancelled - nothing changed.")
        if self.profile is not before:
            self.undo_stack.append(before)
        self.clear_selection()                            # one selection is never applied to two targets
        self.reload()
        return self._say(msg)

    def undo(self):
        self._begin()
        if not self.undo_stack:
            return None
        self.profile = self.undo_stack.pop()
        self.reload()
        return self._say("Last change undone.")

    def _wrong_object(self, kind, rect, t):
        """Reason text if the selection looks like the OTHER kind of object (monster vs character), else None."""
        f, p = self.frame, self.profile
        x1, y1, x2, y2 = rect
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        if kind == "character":
            for m in detect_monsters(f, p)[0]:
                b = m.box
                if b[0] - 2 <= cx <= b[2] + 2 and b[1] - 2 <= cy <= b[3] + 2:
                    return f"it overlaps a detected monster '{m.name}' (score {m.confidence:.2f})"
            others = [(m.name, p.template(monster_key(m.name, fc)), m.threshold) for m in p.monsters for fc in ("left", "right")]
        else:
            pl = detect_character(f, p)[0]
            if pl is not None and pl.box[0] - 2 <= cx <= pl.box[2] + 2 and pl.box[1] - 2 <= cy <= pl.box[3] + 2:
                return f"it overlaps your detected character (score {pl.confidence:.2f})"
            others = [("your character", p.template(character_key(fc)), p.character.threshold) for fc in ("left", "right")]
        for name, ot, thr in others:                     # does an existing template of the other kind match here?
            if ot is None:
                continue
            ob, _ = split_mask(ot)
            pad = 4
            area = f[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]
            if area.shape[0] >= ob.shape[0] and area.shape[1] >= ob.shape[1]:
                sc = float(cv2.matchTemplate(area, ob, cv2.TM_CCOEFF_NORMED).max())
                if sc >= thr:
                    return f"the template of {name!r} matches here (score {sc:.2f})"
        return None

    def _quick_monster(self):
        """One drag -> both facings (mirror), feet (median over live frames, from the character's ground), checks."""
        from statistics import median
        from .perception.auto_template import check_patch, feet_from_character, found_rate, hits, mirrored
        p, f = self.profile, self.frame
        if self.sel is None:
            raise ValueError("Drag a small box (~10x10) on the monster's most distinctive part first, e.g. its eye.")
        t, why = check_patch(f, self.sel)
        if why:
            raise ValueError(why)
        bad = self._wrong_object("monster", self.sel, t)
        if bad and not self.confirm("Check the selection", f"This selection may be the wrong object: {bad}.\n\n"
                                                          f"Use it as a monster template anyway?"):
            return None
        cur = self._monster()
        default = cur.name if cur is not None and p.template(monster_key(cur.name, "left")) is None else \
            next(f"monster{i}" for i in range(1, 99) if all(m.name != f"monster{i}" for m in p.monsters))
        name = self.ask_name(default)
        if not name:
            return None
        if not NAME_RE.match(name):
            raise ValueError(f"Invalid monster name: {name!r}")
        existing = next((m for m in p.monsters if m.name == name), None)
        if existing is not None and p.template(monster_key(name, "left")) is not None and not self.confirm(
                "Replace monster?", f"Monster '{name}' already has templates. Replace them with this selection?"):
            return None
        x1, y1, x2, y2 = self.sel
        pl = detect_character(f, p)[0]
        off0, why0 = feet_from_character(self.sel, pl.feet_y if pl else None, pl.x if pl else 0, (x1 + x2) / 2)
        frames = self.live_frames()
        ests = [] if off0 is None else [off0]
        for fr in frames:                          # live: the same monster type, near the character, ~10 frames
            q = detect_character(fr, p)[0]
            if q is None:
                continue
            for c in hits(fr, t) + hits(fr, mirrored(t)):
                if abs(c.x + (x2 - x1) / 2 - q.x) <= 150:
                    o = int(round(q.feet_y - c.y))
                    if 4 <= o <= 150:
                        ests.append(o)
        if len(ests) >= 5:
            feet, feet_note = int(round(median(ests))), f"feet {int(round(median(ests)))} px (median of {len(ests)} estimates)"
        elif off0 is not None:
            feet, feet_note = off0, (f"feet {off0} px from ONE frame (may be off on slopes) - check with 'Test on this "
                                     f"frame', or set it with 'Monster feet'")
        else:
            feet, feet_note = 0, f"feet NOT set ({why0}) - choose 'Monster feet' and click under the monster"
        mons = tuple(replace(m, feet_offset=feet) if m.name == name else m for m in p.monsters)
        if existing is None:
            mons = mons + (MonsterConfig(name, feet_offset=feet),)
        self.profile = replace(p, monsters=mons).with_template(monster_key(name, "left"), t) \
            .with_template(monster_key(name, "right"), mirrored(t))
        self.last_monster_top[name] = y1
        self.monster = name
        seen, n = found_rate(frames, t) if frames else (None, 0)
        live = (f"found on {seen} of {n} newer frames" if n else "no live capture - press 'Test on this frame' to check")
        warn = "  (LOW - pick a more distinctive part?)" if n and seen < n / 2 else ""
        return (f"Monster '{name}' set up: {t.shape[1]}x{t.shape[0]} patch, other facing mirrored, {feet_note}; "
                f"matches {len(hits(f, t))} place(s) on this frame; {live}{warn}.")

    def _apply(self, key):
        """The edit for one target; raises ValueError with the reason, returns None when the user cancelled."""
        p, f = self.profile, self.frame
        if key == "mon_quick":
            return self._quick_monster()
        if key in POINT_TARGETS:
            if self.point is None:
                raise ValueError("Click a point on the frame first.")
        elif self.sel is None:
            raise ValueError("Drag a rectangle on the frame first.")
        if key in ("char_left", "char_right", "mon_left", "mon_right"):
            t = crop(f, self.sel)
            if t is None or not (4 <= t.shape[0] <= 80 and 4 <= t.shape[1] <= 80):
                raise ValueError("Template must be between 4x4 and 80x80 px (recommended: 15x15 head, 10x10 monster).")
            facing = key.split("_")[1]
            if key.startswith("char"):
                bad_head = head_problem(f, t)              # 0.1.3 W2a: refuse a background-like head box
                if bad_head is not None:
                    raise bad_head
                tk, label = character_key(facing), f"CHARACTER {facing}"
                bad = self._wrong_object("character", self.sel, t)
            else:
                m = self._monster()
                if m is None:
                    raise ValueError("Add a monster first (Monster: Add...).")
                tk, label = monster_key(m.name, facing), f"MONSTER '{m.name}' {facing}"
                bad = self._wrong_object("monster", self.sel, t)
            if bad and not self.confirm("Check the selection", f"This selection may be the wrong object: {bad}.\n\n"
                                                              f"Use it as the {label} template anyway?"):
                return None
            if p.template(tk) is not None and not self.confirm("Replace template?", f"Replace the existing {label} "
                                                                                    f"template with this selection?"):
                return None
            if key.startswith("char"):
                # A new head crop moves the reference the feet offset (head top) and the name offsets (head centre,
                # feet) were measured from: both are stale until redone (msbot.readiness.redo_after('appearance')).
                # Nothing is moved here.
                self.profile = record_heads(p).with_template(tk, t)
                return f"Character {facing} template set ({t.shape[1]}x{t.shape[0]}). Now set the feet point."
            self.profile = p.with_template(tk, t)
            self.last_monster_top[m.name] = self.sel[1]
            return f"Monster '{m.name}' {facing} template set ({t.shape[1]}x{t.shape[0]})."
        if key == "char_name":
            from .perception.name_tag import tight_to_text
            sel = crop(f, self.sel)
            t, off = tight_to_text(sel) if sel is not None else (None, None)
            if t is None:
                raise ValueError("No white name text in the selection - drag around the name under your character.")
            dx1, dy1, _, _ = off
            if not (5 <= t.shape[0] <= 20 and 10 <= t.shape[1] <= 160):
                raise ValueError(f"Name selection {t.shape[1]}x{t.shape[0]} px does not look like a name tag.")
            pl, st, det = detect_character(f, p)
            if pl is None:
                raise ValueError(f"The character must be recognised on this frame first ({st.value}: {det}).")
            x1, y1 = self.sel[0] + dx1, self.sel[1] + dy1
            ncx, ncy = x1 + t.shape[1] / 2, y1 + t.shape[0] / 2
            win = name_window(pl)                           # 0.1.3 W2a: where the engine looks for it
            if not (win[0] <= ncx <= win[2] and win[1] <= ncy <= win[3]):
                dx, dy = float(ncx - pl.x), float(ncy - pl.feet_y)
                where = (f"{abs(dy):.0f} px {'above' if dy < 0 else 'below'} the feet and {abs(dx):.0f} px to the "
                         f"{'left' if dx < 0 else 'right'} of the head")
                feet_set = FEET_RANGE[0] <= p.character.feet_offset <= FEET_RANGE[1]
                raise Refused((NAME_WHERE if feet_set else NAME_FEET_FIRST).format(where=where),
                              kind="name_window", name_dx=round(dx, 1), name_dy=round(dy, 1),
                              window=[round(float(v), 1) for v in win], feet_set=feet_set)
            self.profile = replace(p.with_template(character_key("name"), t), character=replace(
                p.character, name_dx=int(round(ncx - pl.x)), name_dy=int(round(ncy - pl.feet_y)),
                name_head=head_print(p) or ""))       # INV-78: the head this was measured against (readiness)
            return (f"Name tag set ({t.shape[1]}x{t.shape[0]} px, text only); it is used only when the head is not "
                    f"found or tracking disagrees.")
        if key == "char_feet":
            pl, st, det = detect_character(f, p)
            if pl is None:
                raise ValueError(f"The character must be recognised on this frame first ({st.value}: {det}).")
            off = int(self.point[1] - pl.box[1])
            if not FEET_RANGE[0] <= off <= FEET_RANGE[1]:        # 0.1.3 C1: the one range readiness also checks
                raise ValueError(f"Feet offset {off}px is implausible: click just under the character.")
            c, note = replace(p.character, feet_offset=off, feet_head=head_print(p) or ""), ""   # INV-78 (readiness)
            if p.template(character_key("name")) is not None and off != p.character.feet_offset:
                # 0.1.3 C1: the name offset is stored relative to the feet (char_name above). The feet moved, so it
                # moves by the same amount: the name tag keeps its calibrated place under the head, in any order.
                # Not after a head re-crop: then the head top moved, the stored name is that far off and the name
                # step must be redone (msbot.readiness.redo_after('appearance')).
                c = replace(c, name_dy=p.character.name_dy - (off - p.character.feet_offset))
                note = f" The name tag keeps its place ({c.name_dy:+d} px from the new feet)."
            self.profile = replace(p, character=c)
            return f"Character feet offset = {off}px below the head template." + note
        if key == "mon_feet":
            m = self._monster()
            if m is None or m.name not in self.last_monster_top:
                raise ValueError("Take this monster's template on this frame first, then click its feet.")
            off = int(self.point[1] - self.last_monster_top[m.name])
            if not 0 <= off <= 200:
                raise ValueError(f"Feet offset {off}px is implausible.")
            self._replace_monster(replace(m, feet_offset=off))
            return f"Monster '{m.name}' feet offset = {off}px."
        if key in ("hp", "mp"):
            self.profile = replace(p, vitals=replace(p.vitals, **{f"{key}_rect": tuple(self.sel)}))
            return f"{key.upper()} bar region set to {self.sel}{self._for_text()}."
        if key == "minimap":
            self.profile = replace(p, minimap=replace(p.minimap, manual_rect=tuple(self.sel), mode="manual"))
            return f"Manual minimap rectangle {self.sel}{self._for_text()}; minimap mode switched to manual."
        if key == "marker":
            x, y = self.point
            patch = f[max(0, y - 1):y + 2, max(0, x - 1):x + 2].reshape(-1, 1, 3)
            hh, ss, vv = (int(v) for v in np.median(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0))
            if ss < 60 or vv < 80:
                raise ValueError(f"That pixel is not a saturated colour (HSV {hh},{ss},{vv}); click the marker centre.")
            lo, hi = (max(0, hh - 8), max(50, ss - 70), max(70, vv - 70)), (min(179, hh + 8), 255, 255)
            self.profile = replace(p, minimap=replace(p.minimap, marker_hsv_lower=lo, marker_hsv_upper=hi))
            return f"Marker colour HSV {hh},{ss},{vv} -> range {lo}..{hi}"
        raise ValueError(key)

    # ------------------------------------------------------------------ other actions
    def fix_minimap(self):
        self._begin()
        from .perception.minimap import find_minimap_rect
        rect, det = find_minimap_rect(self.frame, self.profile.minimap)
        if rect is None:
            return self._say(f"No minimap rectangle found on this frame ({det}). Drag it by hand (target 'Minimap').",
                             True)
        self.undo_stack.append(self.profile)
        p = self.profile
        self.profile = replace(p, minimap=replace(p.minimap, manual_rect=tuple(rect), mode="manual"))
        self.marked = rect
        self.reload()
        return self._say(f"Minimap fixed to {rect} (manual mode). Check the dashed box covers exactly the map picture.")

    def mirror_left(self):
        """The right-facing template = the mirrored left one (character, or the selected monster for a monster
        target). None when the user declined the replacement (nothing changed, nothing said)."""
        self._begin()
        if self.target.startswith("mon"):
            m = self._monster()
            keys = (monster_key(m.name, "left"), monster_key(m.name, "right")) if m else (None, None)
        else:
            keys = (character_key("left"), character_key("right"))
        t = self.profile.template(keys[0]) if keys[0] else None
        if t is None:
            return self._say("Set the LEFT template first.", True)
        if self.profile.template(keys[1]) is not None and not self.confirm(
                "Replace template?", f"Replace the existing {keys[1]} template with the mirrored LEFT one?"):
            return None
        self.undo_stack.append(self.profile)
        p = record_heads(self.profile) if keys[1] == character_key("right") else self.profile     # INV-78 (as _apply)
        self.profile = p.with_template(keys[1], np.ascontiguousarray(t[:, ::-1]))
        self.reload()
        return self._say(f"{keys[1]} = mirrored {keys[0]}. Verify it in game if the sprite is not symmetric.")

    def collect(self):
        """The profile with the settings applied (the selected monster gets the monster threshold); ValueError if
        impossible."""
        p, s = self.profile, self.settings
        p = replace(p, character=replace(p.character, method=s["method"], threshold=s["char_threshold"]),
                    monster_interval_s=s["interval"], minimap=replace(p.minimap, mode=s["minimap_mode"]))
        m = next((x for x in p.monsters if x.name == self.monster), None)
        if m is not None:
            p = replace(p, monsters=tuple(replace(x, threshold=s["monster_threshold"]) if x.name == m.name else x
                                          for x in p.monsters))
        p = from_client(self.base, p, self.client)      # 0.1.7 C1: this client's values back in their place
        validate(p)
        return p

    def _for_text(self):
        """0.1.7 C1: ' for the Classic client' when the values are another client's than Cosmic; '' for Cosmic."""
        from .client import NAMES
        return "" if self.client == LEGACY_CLIENT else f" for the {NAMES.get(self.client, self.client)} client"

    result_profile = collect

    def test(self):
        """Run the recognition once on the frame: the report lines; the view shows what was found (display only -
        templates are always cut from the raw frame)."""
        self._begin()
        from .capture import _frame, check_image
        from .engine import PerceptionEngine
        from .observation import CaptureStatus
        try:
            p = self.collect()
        except ValueError as e:
            return self._say(str(e), True)
        st, det = check_image(self.frame)
        eng = PerceptionEngine(p)
        for _ in range(3):           # a frozen frame = a still screen; the minimap lock needs 3 identical detections
            o = eng.process(_frame(self.frame, st, det, None, "calibration frame", self.client))   # C1: client
        lines = [f"Capture: {o.capture.value} {o.capture_detail}",
                 f"Character: {o.player_status.value} {o.player_detail}" +
                 (f" -> x={o.player.x:.0f} feet_y={o.player.feet_y:.0f}" if o.player else ""),
                 f"Monsters: {o.monsters_status.value} {o.monsters_detail}"]
        lines += [f"   {m.name} {m.facing} {m.confidence:.3f} at x={m.x:.0f} feet_y={m.feet_y:.0f}" for m in o.monsters[:12]]
        lines += [f"Minimap: {o.minimap_status.value} {(o.minimap.source + ' ' + str(o.minimap.rect)) if o.minimap else ''} {o.minimap_detail}",
                  f"Marker: {o.marker_status.value} {o.marker} {o.marker_detail}",
                  f"HP: {o.hp_status.value} {o.hp.percent if o.hp else ''} {o.hp_detail}",
                  f"MP: {o.mp_status.value} {o.mp.percent if o.mp else ''} {o.mp_detail}"]
        if o.capture != CaptureStatus.OK:
            lines.insert(1, "Perception is skipped for this frame (see capture status).")
        from .overlay import draw_observation
        self.view = draw_observation(self.frame, o)
        # 0.1.3 W2a: the same observation as data for the page (additive; the text above is unchanged)
        return self._say("\n".join(lines), extra={"result": observation_result(o, p)})
