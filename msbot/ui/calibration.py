"""Calibration dialog. Works on a FROZEN frame (grabbed from the running capture or opened from a file), so the
user can select precisely. Every action edits a copy of the profile; OK returns it, Cancel discards it."""
from dataclasses import replace

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ..config import NAME_RE, MonsterConfig, character_key, crop, monster_key, validate
from ..engine import PerceptionEngine
from ..observation import CaptureStatus
from ..perception.character import detect_character
from ..perception.matching import split_mask
from ..perception.monsters import detect_monsters
from .widgets import ImageView, to_qimage

TARGETS = [
    ("mon_quick", "Monster - QUICK SETUP: drag a ~10x10 box on its most distinctive part (e.g. the eye), near your "
                  "character - facing, feet and checks are automatic"),
    ("char_left", "Character head - facing LEFT (drag ~15x15 on the HAIR, above the eyes - eyes blink)"),
    ("char_right", "Character head - facing RIGHT (same body region)"),
    ("char_feet", "Character feet (click the point where the feet touch the ground)"),
    ("char_name", "Character NAME TAG (optional): drag a box around YOUR name under the character - the text is "
                  "cut out automatically; helps when the face is hidden (rope, back view)"),
    ("mon_left", "Monster - facing LEFT (drag ~10x10 on a stable part)"),
    ("mon_right", "Monster - facing RIGHT"),
    ("mon_feet", "Monster feet (click under the monster whose template you just took)"),
    ("hp", "HP bar (drag exactly over the coloured bar)"),
    ("mp", "MP bar (drag exactly over the coloured bar)"),
    ("minimap", "Minimap content area (manual mode; drag over the map picture)"),
    ("marker", "Player marker colour (click the yellow dot on the minimap)"),
]


class CalibrationDialog(QDialog):
    def __init__(self, profile, frame, grab_frame=None, parent=None):
        """frame: BGR ndarray to calibrate on; grab_frame: optional callable returning a newer frame (or None)."""
        super().__init__(parent)
        self.setWindowTitle(f"Calibration - profile '{profile.name}'")
        self.resize(1300, 860)
        self.profile, self.frame, self.grab_frame = profile, frame, grab_frame
        self._sel = None; self._point = None; self._last_monster_top = {}
        self._undo = []                                  # previous profiles (Undo button)
        self.confirm = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes
        self.warn = lambda text: QMessageBox.warning(self, "Calibration", text)      # replaceable in tests
        self.ask_name = self._ask_name                                                 # replaceable in tests
        self.live_frames = self._live_frames                                           # replaceable in tests

        self.view = ImageView(selectable=True)
        self.view.set_image(frame)
        self.view.rect_selected.connect(self._on_rect)
        self.view.point_clicked.connect(self._on_point)

        side = QVBoxLayout()
        top = QHBoxLayout()
        self.grab_btn = QPushButton("Grab new frame"); self.grab_btn.clicked.connect(self.grab_new)
        self.grab_btn.setEnabled(grab_frame is not None)
        top.addWidget(self.grab_btn)
        tip = QLabel("The frame is frozen. To capture the other facing, turn your character in game, then grab a "
                     "new frame."); tip.setWordWrap(True)
        top.addWidget(tip, 1)
        side.addLayout(top)

        g = QGroupBox("1. Choose what to set, 2. drag/click on the frame, 3. Apply")
        gl = QVBoxLayout(g)
        self.target = QComboBox(); [self.target.addItem(t, k) for k, t in TARGETS]
        gl.addWidget(self.target)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("Monster:"))
        self.monster_box = QComboBox(); mrow.addWidget(self.monster_box, 1)
        b = QPushButton("Add..."); b.clicked.connect(self.add_monster); mrow.addWidget(b)
        b = QPushButton("Remove"); b.clicked.connect(self.remove_monster); mrow.addWidget(b)
        gl.addLayout(mrow)
        self.sel_label = QLabel("Selection: none"); self.sel_label.setWordWrap(True); gl.addWidget(self.sel_label)
        brow = QHBoxLayout()
        self.apply_btn = QPushButton("Apply selection"); self.apply_btn.clicked.connect(self.apply)
        brow.addWidget(self.apply_btn)
        b = QPushButton("RIGHT = mirror of LEFT"); b.setToolTip("Create the right-facing template by mirroring the "
                                                                "left one (character or selected monster)")
        b.clicked.connect(self.mirror_left); brow.addWidget(b)
        self.undo_btn = QPushButton("Undo"); self.undo_btn.clicked.connect(self.undo); self.undo_btn.setEnabled(False)
        brow.addWidget(self.undo_btn)
        gl.addLayout(brow)
        side.addWidget(g)

        self.previews = QGroupBox("Templates in this profile"); self.prev_grid = QGridLayout(self.previews)
        side.addWidget(self.previews)

        s = QGroupBox("Thresholds and options (scores are NOT probabilities)")
        f = QFormLayout(s)
        self.method = QComboBox(); self.method.addItem("colour CCOEFF (default)", "ccoeff_color")
        self.method.addItem("grayscale CCORR (researched)", "ccorr_gray")
        f.addRow("Character method", self.method)
        self.char_thr = _dspin(0.5, 1.0, 0.005, 4); f.addRow("Character threshold", self.char_thr)
        self.mon_thr = _dspin(0.5, 1.0, 0.01, 3); f.addRow("Selected monster threshold", self.mon_thr)
        self.interval = _dspin(0.0, 5.0, 0.05, 2); f.addRow("Monster matching interval (s)", self.interval)
        self.mm_mode = QComboBox(); self.mm_mode.addItem("auto (detect each frame)", "auto")
        self.mm_mode.addItem("manual (calibrated rectangle)", "manual"); f.addRow("Minimap mode", self.mm_mode)
        self.feet_info = QLabel(); self.feet_info.setWordWrap(True); f.addRow("Feet offsets", self.feet_info)
        side.addWidget(s)

        mm_btn = QPushButton("Minimap: use the detected rectangle as MANUAL (fixed)")
        mm_btn.setToolTip("Detects the minimap rectangle on this frame and stores it as the manual rectangle, so it "
                          "can never change between frames.")
        mm_btn.clicked.connect(self.fix_minimap); side.addWidget(mm_btn)
        tb = QPushButton("Test on this frame"); tb.clicked.connect(self.test); side.addWidget(tb)
        self.result = QPlainTextEdit(); self.result.setReadOnly(True); self.result.setMaximumHeight(170)
        side.addWidget(self.result)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); side.addWidget(bb)

        sw = QWidget(); sw.setLayout(side); sw.setFixedWidth(480)
        lay = QHBoxLayout(self); lay.addWidget(self.view, 1); lay.addWidget(sw)
        self._load_settings()
        self.monster_box.currentIndexChanged.connect(self._load_monster_thr)

    # ------------------------------------------------------------------ helpers
    def _load_settings(self):
        p = self.profile
        self.method.setCurrentIndex(self.method.findData(p.character.method))
        self.char_thr.setValue(p.character.threshold)
        self.interval.setValue(p.monster_interval_s)
        self.mm_mode.setCurrentIndex(self.mm_mode.findData(p.minimap.mode))
        cur = self.monster_box.currentText()
        self.monster_box.blockSignals(True); self.monster_box.clear()
        self.monster_box.addItems([m.name for m in p.monsters])
        if cur:
            self.monster_box.setCurrentText(cur)
        self.monster_box.blockSignals(False)
        self._load_monster_thr(); self._refresh_previews()

    def _load_monster_thr(self, *_):
        m = self._monster()
        self.mon_thr.setEnabled(m is not None)
        if m:
            self.mon_thr.setValue(m.threshold)
        mons = ", ".join(f"{m.name} {m.feet_offset}px" for m in self.profile.monsters)
        self.feet_info.setText(f"character {self.profile.character.feet_offset}px | monsters: {mons or '-'}")

    def _monster(self):
        name = self.monster_box.currentText()
        return next((m for m in self.profile.monsters if m.name == name), None)

    def _replace_monster(self, m):
        self.profile = replace(self.profile, monsters=tuple(m if x.name == m.name else x for x in self.profile.monsters))

    def _refresh_previews(self):
        while self.prev_grid.count():
            w = self.prev_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (k, img) in enumerate(sorted(self.profile.templates.items())):
            lab = QLabel(); bgr = img[:, :, :3]
            lab.setPixmap(_pixmap(cv2.resize(bgr, (bgr.shape[1] * 3, bgr.shape[0] * 3), interpolation=cv2.INTER_NEAREST)))
            name = QLabel(f"{_short(k)}\n{img.shape[1]}x{img.shape[0]}"); name.setWordWrap(True); name.setToolTip(k)
            lab.setToolTip(k)
            self.prev_grid.addWidget(lab, i // 2, (i % 2) * 2); self.prev_grid.addWidget(name, i // 2, (i % 2) * 2 + 1)

    def _say(self, text, error=False):
        self.result.setPlainText(text)
        if error:
            self.warn(text)

    # ------------------------------------------------------------------ events
    def _on_rect(self, x1, y1, x2, y2):
        self._sel, self._point = (x1, y1, x2, y2), None
        self.sel_label.setText(f"Selection: rectangle ({x1},{y1})-({x2},{y2}), {x2 - x1}x{y2 - y1} px")

    def _on_point(self, x, y):
        self._point, self._sel = (x, y), None
        self.view.set_selection(None)
        self.sel_label.setText(f"Selection: point ({x},{y})")

    def grab_new(self):
        f = self.grab_frame() if self.grab_frame else None
        if f is None:
            self._say("No new frame available (is the capture running and valid?)", error=True); return
        self.frame = f; self.view.set_image(f)

    def add_monster(self, name=None):
        if not name:
            name, ok = QInputDialog.getText(self, "Add monster", "Monster name (letters, digits, space, - or _):")
            if not ok:
                return
        name = name.strip()
        if not NAME_RE.match(name) or any(m.name == name for m in self.profile.monsters):
            self._say(f"Invalid or duplicate monster name: {name!r}", error=True); return
        self.profile = replace(self.profile, monsters=self.profile.monsters + (MonsterConfig(name),))
        self._load_settings(); self.monster_box.setCurrentText(name)

    def remove_monster(self):
        m = self._monster()
        if m is None:
            return
        p = replace(self.profile, monsters=tuple(x for x in self.profile.monsters if x.name != m.name))
        for f in ("left", "right"):
            p = p.without_template(monster_key(m.name, f))
        self.profile = p; self._load_settings()

    def apply(self):
        key = self.target.currentData()
        before = self.profile
        try:
            msg = self._apply(key)
        except ValueError as e:
            self._say(str(e), error=True); return
        if msg is None:                                   # cancelled by the user in a confirmation
            self._say("Cancelled - nothing changed."); return
        if self.profile is not before:
            self._undo.append(before); self.undo_btn.setEnabled(True)
        self._clear_selection()                           # one selection is never applied to two targets
        self._load_settings(); self._say(msg)

    def undo(self):
        if self._undo:
            self.profile = self._undo.pop(); self.undo_btn.setEnabled(bool(self._undo))
            self._load_settings(); self._say("Last change undone.")

    def _clear_selection(self):
        self._sel = self._point = None
        self.view.set_selection(None); self.sel_label.setText("Selection: none (select again for the next item)")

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

    def _ask_name(self, default):
        name, ok = QInputDialog.getText(self, "Monster name", "Name of this monster type (letters, digits, space, "
                                                               "- or _):", text=default)
        return name.strip() if ok else None

    def _live_frames(self, n=10, dt=0.15):
        """Newer frames from the running capture (the monster walks and animates), or [] without one."""
        import time
        out = []
        if self.grab_frame is None:
            return out
        for _ in range(n):
            time.sleep(dt)
            fr = self.grab_frame()
            if fr is not None:
                out.append(fr)
        return out

    def _quick_monster(self):
        """One drag -> both facings (mirror), feet (median over live frames, from the character's ground), checks."""
        from statistics import median
        from ..perception.auto_template import check_patch, feet_from_character, found_rate, hits, mirrored
        p, f = self.profile, self.frame
        if self._sel is None:
            raise ValueError("Drag a small box (~10x10) on the monster's most distinctive part first, e.g. its eye.")
        t, why = check_patch(f, self._sel)
        if why:
            raise ValueError(why)
        bad = self._wrong_object("monster", self._sel, t)
        if bad and not self.confirm("Check the selection", f"This selection may be the wrong object: {bad}.\n\n"
                                                          f"Use it as a monster template anyway?"):
            return None
        cur = self._monster()
        default = cur.name if cur is not None and p.template(monster_key(cur.name, "left")) is None else             next(f"monster{i}" for i in range(1, 99) if all(m.name != f"monster{i}" for m in p.monsters))
        name = self.ask_name(default)
        if not name:
            return None
        if not NAME_RE.match(name):
            raise ValueError(f"Invalid monster name: {name!r}")
        existing = next((m for m in p.monsters if m.name == name), None)
        if existing is not None and p.template(monster_key(name, "left")) is not None and not self.confirm(
                "Replace monster?", f"Monster '{name}' already has templates. Replace them with this selection?"):
            return None
        x1, y1, x2, y2 = self._sel
        pl = detect_character(f, p)[0]
        off0, why0 = feet_from_character(self._sel, pl.feet_y if pl else None, pl.x if pl else 0, (x1 + x2) / 2)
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
        self.profile = replace(p, monsters=mons).with_template(monster_key(name, "left"), t)             .with_template(monster_key(name, "right"), mirrored(t))
        self._last_monster_top[name] = y1
        self.monster_box.blockSignals(True); self.monster_box.clear()
        self.monster_box.addItems([m.name for m in self.profile.monsters]); self.monster_box.setCurrentText(name)
        self.monster_box.blockSignals(False)
        seen, n = found_rate(frames, t) if frames else (None, 0)
        live = (f"found on {seen} of {n} newer frames" if n else "no live capture - press 'Test on this frame' to check")
        warn = "  (LOW - pick a more distinctive part?)" if n and seen < n / 2 else ""
        return (f"Monster '{name}' set up: {t.shape[1]}x{t.shape[0]} patch, other facing mirrored, {feet_note}; "
                f"matches {len(hits(f, t))} place(s) on this frame; {live}{warn}.")

    def _apply(self, key):
        p, f = self.profile, self.frame
        if key == "mon_quick":
            return self._quick_monster()
        if key in ("char_feet", "mon_feet", "marker"):
            if self._point is None:
                raise ValueError("Click a point on the frame first.")
        elif self._sel is None:
            raise ValueError("Drag a rectangle on the frame first.")
        if key in ("char_left", "char_right", "mon_left", "mon_right"):
            t = crop(f, self._sel)
            if t is None or not (4 <= t.shape[0] <= 80 and 4 <= t.shape[1] <= 80):
                raise ValueError("Template must be between 4x4 and 80x80 px (recommended: 15x15 head, 10x10 monster).")
            facing = key.split("_")[1]
            if key.startswith("char"):
                tk, label = character_key(facing), f"CHARACTER {facing}"
                bad = self._wrong_object("character", self._sel, t)
            else:
                m = self._monster()
                if m is None:
                    raise ValueError("Add a monster first (Monster: Add...).")
                tk, label = monster_key(m.name, facing), f"MONSTER '{m.name}' {facing}"
                bad = self._wrong_object("monster", self._sel, t)
            if bad and not self.confirm("Check the selection", f"This selection may be the wrong object: {bad}.\n\n"
                                                              f"Use it as the {label} template anyway?"):
                return None
            if p.template(tk) is not None and not self.confirm("Replace template?", f"Replace the existing {label} "
                                                                                    f"template with this selection?"):
                return None
            if key.startswith("char"):
                self.profile = p.with_template(tk, t)
                return f"Character {facing} template set ({t.shape[1]}x{t.shape[0]}). Now set the feet point."
            self.profile = p.with_template(tk, t)
            self._last_monster_top[m.name] = self._sel[1]
            return f"Monster '{m.name}' {facing} template set ({t.shape[1]}x{t.shape[0]})."
        if key == "char_name":
            from ..perception.name_tag import tight_to_text
            sel = crop(f, self._sel)
            t, off = tight_to_text(sel) if sel is not None else (None, None)
            if t is None:
                raise ValueError("No white name text in the selection - drag around the name under your character.")
            dx1, dy1, _, _ = off
            if not (5 <= t.shape[0] <= 20 and 10 <= t.shape[1] <= 160):
                raise ValueError(f"Name selection {t.shape[1]}x{t.shape[0]} px does not look like a name tag.")
            pl, st, det = detect_character(f, p)
            if pl is None:
                raise ValueError(f"The character must be recognised on this frame first ({st.value}: {det}).")
            x1, y1 = self._sel[0] + dx1, self._sel[1] + dy1
            ncx, ncy = x1 + t.shape[1] / 2, y1 + t.shape[0] / 2
            self.profile = replace(p.with_template(character_key("name"), t), character=replace(
                p.character, name_dx=int(round(ncx - pl.x)), name_dy=int(round(ncy - pl.feet_y))))
            return (f"Name tag set ({t.shape[1]}x{t.shape[0]} px, text only); it is used only when the head is not "
                    f"found or tracking disagrees.")
        if key == "char_feet":
            pl, st, det = detect_character(f, p)
            if pl is None:
                raise ValueError(f"The character must be recognised on this frame first ({st.value}: {det}).")
            off = int(self._point[1] - pl.box[1])
            if not 0 <= off <= 200:
                raise ValueError(f"Feet offset {off}px is implausible: click just under the character.")
            self.profile = replace(p, character=replace(p.character, feet_offset=off))
            return f"Character feet offset = {off}px below the head template."
        if key == "mon_feet":
            m = self._monster()
            if m is None or m.name not in self._last_monster_top:
                raise ValueError("Take this monster's template on this frame first, then click its feet.")
            off = int(self._point[1] - self._last_monster_top[m.name])
            if not 0 <= off <= 200:
                raise ValueError(f"Feet offset {off}px is implausible.")
            self._replace_monster(replace(m, feet_offset=off))
            return f"Monster '{m.name}' feet offset = {off}px."
        if key in ("hp", "mp"):
            self.profile = replace(p, vitals=replace(p.vitals, **{f"{key}_rect": tuple(self._sel)}))
            return f"{key.upper()} bar region set to {self._sel}."
        if key == "minimap":
            self.profile = replace(p, minimap=replace(p.minimap, manual_rect=tuple(self._sel), mode="manual"))
            return f"Manual minimap rectangle {self._sel}; minimap mode switched to manual."
        if key == "marker":
            x, y = self._point
            patch = f[max(0, y - 1):y + 2, max(0, x - 1):x + 2].reshape(-1, 1, 3)
            hh, ss, vv = (int(v) for v in np.median(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0))
            if ss < 60 or vv < 80:
                raise ValueError(f"That pixel is not a saturated colour (HSV {hh},{ss},{vv}); click the marker centre.")
            lo, hi = (max(0, hh - 8), max(50, ss - 70), max(70, vv - 70)), (min(179, hh + 8), 255, 255)
            self.profile = replace(p, minimap=replace(p.minimap, marker_hsv_lower=lo, marker_hsv_upper=hi))
            return f"Marker colour HSV {hh},{ss},{vv} -> range {lo}..{hi}"
        raise ValueError(key)

    def fix_minimap(self):
        from ..perception.minimap import find_minimap_rect
        rect, det = find_minimap_rect(self.frame, self.profile.minimap)
        if rect is None:
            self._say(f"No minimap rectangle found on this frame ({det}). Drag it by hand (target 'Minimap').", error=True)
            return
        self._undo.append(self.profile); self.undo_btn.setEnabled(True)
        p = self.profile
        self.profile = replace(p, minimap=replace(p.minimap, manual_rect=tuple(rect), mode="manual"))
        self.view.set_selection(rect); self._load_settings()
        self._say(f"Minimap fixed to {rect} (manual mode). Check the dashed box covers exactly the map picture.")

    def mirror_left(self):
        if self.target.currentData().startswith("mon"):
            m = self._monster()
            keys = (monster_key(m.name, "left"), monster_key(m.name, "right")) if m else (None, None)
        else:
            keys = (character_key("left"), character_key("right"))
        t = self.profile.template(keys[0]) if keys[0] else None
        if t is None:
            self._say("Set the LEFT template first.", error=True); return
        if self.profile.template(keys[1]) is not None and not self.confirm(
                "Replace template?", f"Replace the existing {keys[1]} template with the mirrored LEFT one?"):
            return
        self._undo.append(self.profile); self.undo_btn.setEnabled(True)
        self.profile = self.profile.with_template(keys[1], np.ascontiguousarray(t[:, ::-1]))
        self._load_settings(); self._say(f"{keys[1]} = mirrored {keys[0]}. Verify it in game if the sprite is not symmetric.")

    def _collect_settings(self):
        p = self.profile
        p = replace(p, character=replace(p.character, method=self.method.currentData(), threshold=self.char_thr.value()),
                    monster_interval_s=self.interval.value(),
                    minimap=replace(p.minimap, mode=self.mm_mode.currentData()))
        m = next((x for x in p.monsters if x.name == self.monster_box.currentText()), None)
        if m is not None:
            p = replace(p, monsters=tuple(replace(x, threshold=self.mon_thr.value()) if x.name == m.name else x
                                          for x in p.monsters))
        validate(p)
        return p

    def test(self):
        from ..capture import _frame, check_image
        try:
            p = self._collect_settings()
        except ValueError as e:
            self._say(str(e), error=True); return
        st, det = check_image(self.frame)
        eng = PerceptionEngine(p)
        for _ in range(3):           # a frozen frame = a still screen; the minimap lock needs 3 identical detections
            o = eng.process(_frame(self.frame, st, det, None, "calibration frame"))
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
        self.result.setPlainText("\n".join(lines))
        from ..overlay import draw_observation
        self.view.set_image(draw_observation(self.frame, o))   # display only; templates are always cut from the raw frame

    def result_profile(self):
        return self._collect_settings()


def _short(key):
    if key.startswith("character_"):
        return "character " + key.split("_")[1]
    if key.startswith("monster_"):
        name, facing = key[len("monster_"):].rsplit("_", 1)
        return f"{name} {facing}"
    return key


def _dspin(lo, hi, step, dec):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec)
    return s


def _pixmap(bgr):
    from PySide6.QtGui import QPixmap
    return QPixmap.fromImage(to_qimage(bgr))
