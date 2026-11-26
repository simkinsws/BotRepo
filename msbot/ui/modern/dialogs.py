"""Modern versions of the legacy dialogs (run_modern.cmd only). Each is a SUBCLASS of the classic dialog: the
screenshot canvas, selection logic, coordinates, callbacks, validation and saving are inherited unchanged - only the
presentation is rebuilt around the same widgets (moved into new layouts, never re-implemented)."""
import time

import cv2
import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from ..calibration import CalibrationDialog
from ...config import monster_key
from ..map_chooser import MapChooser, pretty
from ..monster_wizard import MonsterWizard
from ..widgets import to_qimage
from . import theme as T
from .components import Collapsible, Notice, StepIndicator, icon_label, label, tint
from .icons import icon, pixmap


def _pix(bgr, w, h, smooth=True):
    if bgr is None:
        return QPixmap()
    bgr = np.ascontiguousarray(bgr[..., :3])
    s = min(w / bgr.shape[1], h / bgr.shape[0])
    im = cv2.resize(bgr, (max(1, int(bgr.shape[1] * s)), max(1, int(bgr.shape[0] * s))),
                    interpolation=cv2.INTER_AREA if (smooth and s < 1) else cv2.INTER_NEAREST)
    return QPixmap.fromImage(to_qimage(im))


def _primary(b):
    b.setProperty("primary", True); b.setMinimumHeight(T.CONTROL_H); return b


def _btn(text, icon_name=None, tip=None, primary=False):
    b = QPushButton(("  " + text) if icon_name else text)
    if icon_name:
        b.setIcon(icon(icon_name, "#0E1013" if primary else T.TEXT, T.ICON_S)); b.setIconSize(QSize(T.ICON_S, T.ICON_S))
    if tip:
        b.setToolTip(tip)
    b.setMinimumHeight(T.CONTROL_H)
    return _primary(b) if primary else b


def _calm_defaults(dlg):
    """Only real primary actions are blue: Qt's automatic default button (the first one) is switched off."""
    for b in dlg.findChildren(QPushButton):
        b.setAutoDefault(False); b.setDefault(False)


def _icon_tile(name, size=44):
    lab = QLabel(); lab.setFixedSize(size, size); lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setStyleSheet(f"background: {T.ACCENT}; border-radius: 10px;"); lab.setPixmap(pixmap(name, T.ON_COLOR, size // 2))
    return lab


def _header(icon_name, title, subtitle):
    h = QHBoxLayout(); h.setSpacing(T.SPACE_M)
    h.addWidget(_icon_tile(icon_name))
    col = QVBoxLayout(); col.setSpacing(2)
    col.addWidget(label(title, "page"))
    if subtitle:
        col.addWidget(label(subtitle, "muted", wrap=True))
    h.addLayout(col, 1)
    return h


def _card(title=None, icon_name=None):
    f = QFrame(); f.setObjectName("card")
    v = QVBoxLayout(f); v.setContentsMargins(T.SPACE_L, T.SPACE_L, T.SPACE_L, T.SPACE_L); v.setSpacing(T.SPACE_M)
    if title:
        r = QHBoxLayout(); r.setSpacing(T.SPACE_S)
        if icon_name:
            r.addWidget(icon_label(icon_name, T.TEXT_MUTED, T.ICON_S))
        r.addWidget(label(title.upper(), "overline")); r.addStretch(1); v.addLayout(r)
    return f, v


def _feedback(lab, text):
    """Colour a classic feedback label by what it says: confirmations green, problems amber."""
    low = text.lower()
    bad = any(k in low for k in ("too small", "closer", "on your character", "not ", "no ", "error", "failed", "wrong"))
    ok = any(k in low for k in ("set (", "saved", "applied", "ok"))
    col = T.WARNING if bad else T.SUCCESS if ok else T.TEXT_MUTED
    lab.setStyleSheet(f"color: {col}; font-weight: {600 if (bad or ok) else 400};")


# ====================================================================== Monster Wizard
class ModernMonsterWizard(MonsterWizard):
    """Header with a 4-step indicator, an empty state for the screenshot canvas, Cancel / Back / Continue footer."""
    TITLES = ("Choose your monster", "Fight it for about 45 seconds", "Analysing what you fought",
              "Check the suggestion", "Result")
    STEP = (0, 1, 2, 3, 3)

    def __init__(self, profile, latest, parent=None, clock=time.monotonic):
        super().__init__(profile, latest, parent, clock)
        self.setWindowTitle("Monster Wizard"); self.resize(920, 780)
        lay = self.layout(); lay.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_L); lay.setSpacing(T.SPACE_M)
        lay.insertLayout(0, _header("wand-sparkles", "Monster Wizard",
                                    "Teach the bot a monster: box it, fight it for 45 seconds, confirm."))
        sr = QHBoxLayout(); self.step_text = label("", "muted"); sr.addWidget(self.step_text)
        self.steps = StepIndicator(4); sr.addWidget(self.steps, 1); lay.insertLayout(1, sr)
        for i, t in enumerate(self.TITLES):                       # page titles: plain headline, no 'Step x of 4 -'
            title = self.pages.widget(i).layout().itemAt(0).widget()
            title.setText(t); title.setStyleSheet(""); title.setProperty("role", "title")
            title.setStyleSheet(f"font-size: {T.SIZE_HEADLINE}pt; font-weight: 600;")
        # ---- step 1: empty state instead of a blank canvas
        v0 = self.pages.widget(0).layout(); idx = v0.indexOf(self.view); v0.removeWidget(self.view)
        self.canvas = QStackedWidget(); self.empty = self._empty_state()
        self.canvas.addWidget(self.empty); self.canvas.addWidget(self.view); v0.insertWidget(idx, self.canvas, 1)
        take = next(b for b in self.pages.widget(0).findChildren(QPushButton) if b.text() == "Take picture")
        take.setText("Retake picture"); take.setToolTip("Take a new picture from the game"); take.hide()
        self.retake = take
        self.name.setPlaceholderText("e.g. Green Mushroom (letters, digits, - or _)")
        self.name.setToolTip("The name the bot uses for this monster")
        self.sel_info.setProperty("role", "caption")
        # ---- footer: Cancel | Back  Continue
        foot = QHBoxLayout(); foot.setSpacing(T.SPACE_S)
        self.cancel_btn = _btn("Cancel", tip="Close the wizard without saving"); self.cancel_btn.clicked.connect(self.reject_dialog)
        self.back_btn = _btn("Back", None, "Go back to choosing the monster")
        self.back_btn.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        self.next1.setText("Continue"); _primary(self.next1)
        self.next1.setToolTip("Needs a monster box and a name")
        foot.addWidget(self.cancel_btn); foot.addStretch(1); foot.addWidget(self.back_btn); foot.addWidget(self.next1)
        lay.addLayout(foot)
        for b in (self.rec_btn, self.yes_btn, self.save_btn):
            _primary(b)
        self.rec_btn.setToolTip("Start the 45-second recording - fight only this kind of monster")
        self.stop_btn.setToolTip("Stop early and analyse what was recorded")
        self.no_btn.setToolTip("These boxes are not on the monster - show the next suggestion")
        self.yes_btn.setToolTip("The boxes are on the monster - use this suggestion")
        self.save_btn.setToolTip("Save this monster to the current map setup")
        self.pages.currentChanged.connect(self._sync); self._sync(0)
        _calm_defaults(self)

    def _empty_state(self):
        w = QFrame(); w.setObjectName("empty")
        w.setStyleSheet(f"QFrame#empty {{ border: 2px dashed {T.ACCENT}; border-radius: {T.RADIUS}px; background: {T.CARD}; }}")
        v = QVBoxLayout(w); v.setAlignment(Qt.AlignmentFlag.AlignCenter); v.setSpacing(T.SPACE_M)
        ic = icon_label("camera", T.ACCENT, 56); v.addWidget(ic, 0, Qt.AlignmentFlag.AlignHCenter)
        t = label("Ready to capture"); t.setStyleSheet(f"font-size: {T.SIZE_HEADLINE}pt; font-weight: 700;")
        v.addWidget(t, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(label("Stand next to the monsters you want to farm, then take a picture of the game.", "muted"),
                    0, Qt.AlignmentFlag.AlignHCenter)
        self.capture_btn = _btn("Take picture", "camera", "Take a picture of the game (the bot must be connected)",
                                primary=True)
        self.capture_btn.clicked.connect(self.take_picture); v.addWidget(self.capture_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        return w

    def take_picture(self):
        super().take_picture()
        if self.frame is not None:
            self.canvas.setCurrentWidget(self.view); self.retake.show()
        _feedback(self.sel_info, self.sel_info.text())

    def _on_box(self, *a):
        super()._on_box(*a)
        _feedback(self.sel_info, self.sel_info.text())

    def _sync(self, page):
        step = self.STEP[page]
        self.steps.set_current(step if page < 4 else 4)
        self.step_text.setText(f"Step {step + 1} of 4" if page < 4 else "Done")
        self.next1.setVisible(page == 0)
        self.back_btn.setVisible(page == 1)
        self.back_btn.setEnabled(self._rec_t0 is None)


# ====================================================================== Map chooser
DRAFT_NOTE = "Draft - built from recordings, not tested in the game yet. Start in Practice mode."


def _draft_pill():
    p = QLabel("Draft")
    p.setStyleSheet(f"background: {tint(T.WARNING, 0.18)}; color: {T.WARNING}; border-radius: 9px; padding: 2px 8px;"
                    f" font-weight: 600;")
    return p


class MapCard(QFrame):
    def __init__(self, pack, on_click, parent=None):
        super().__init__(parent)
        self.setObjectName("tile"); self.setCursor(Qt.CursorShape.PointingHandCursor); self.on_click = on_click
        self.setToolTip(f"{pack.name} - {pack.region}")
        v = QVBoxLayout(self); v.setContentsMargins(10, 10, 10, 12); v.setSpacing(6)
        img = QLabel(); img.setPixmap(_pix(pack.preview, 240, 120)); img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setMinimumHeight(110); v.addWidget(img)
        top = QHBoxLayout(); top.addWidget(label(pack.name, "title"), 1)
        self.draft = None
        if getattr(pack, "draft", False):                          # not tested in the game yet
            self.draft = _draft_pill(); self.draft.setToolTip(DRAFT_NOTE); top.addWidget(self.draft)
        self.check = icon_label("circle-check", T.ACCENT, T.ICON_M); self.check.hide(); top.addWidget(self.check)
        v.addLayout(top)
        v.addWidget(label(pack.region, "caption"))
        names = sorted({pretty(m.group or m.name) for m in pack.monsters})
        v.addWidget(label(", ".join(names), "caption", wrap=True))
        self.setFixedWidth(270)

    def set_selected(self, on):
        self.setProperty("selected", on); self.style().unpolish(self); self.style().polish(self); self.check.setVisible(on)

    def mousePressEvent(self, e):
        self.on_click()


class MonsterCard(QFrame):
    def __init__(self, name, sub, pic, checked, on_toggle, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        h = QHBoxLayout(self); h.setContentsMargins(8, 8, 10, 8); h.setSpacing(T.SPACE_M)
        img = QLabel(); img.setPixmap(_pix(pic, 64, 64, smooth=False)); img.setFixedSize(64, 64)
        img.setAlignment(Qt.AlignmentFlag.AlignCenter); h.addWidget(img)
        col = QVBoxLayout(); col.setSpacing(1); col.addWidget(label(name, "title"))
        if sub:
            col.addWidget(label(sub, "caption"))
        h.addLayout(col, 1)
        self.box = QCheckBox("Hunt"); self.box.setChecked(checked); self.box.setToolTip("Tick to farm this monster")
        self.box.toggled.connect(on_toggle); h.addWidget(self.box)


class ModernMapChooser(MapChooser):
    """Map cards + large preview + monster cards. The classic list widgets stay (hidden) as the source of truth, so
    the map check, profile building and Start behave exactly as before."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setWindowTitle("MS Farm Bot - choose map"); self.resize(1120, 720)
        old = self.layout()
        while old.count():                                         # detach the classic layout (widgets survive)
            it = old.takeAt(0)
            if it.layout() is not None:
                it.layout().setParent(None)
        for w in (self.maps, self.mons):
            w.hide()
        root = QVBoxLayout(); old.addLayout(root)
        old.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_L)
        root.setSpacing(T.SPACE_L)
        root.addLayout(_header("map", "Choose map", "Pick the map you are standing on in the game, tick the "
                                                       "monsters to hunt, then open the bot."))
        body = QHBoxLayout(); body.setSpacing(T.SPACE_L)
        # ---- left: map cards
        left = QVBoxLayout(); left.setSpacing(T.SPACE_S)
        left.addWidget(label("MAPS", "overline"))
        self.cards = []
        grid_w = QWidget(); self.card_grid = QGridLayout(grid_w); self.card_grid.setSpacing(T.SPACE_M)
        self.card_grid.setContentsMargins(0, 0, 0, 0)
        for i, p in enumerate(self.packs):
            c = MapCard(p, lambda i=i: self.maps.setCurrentRow(i)); self.cards.append(c)
            self.card_grid.addWidget(c, i // 2, i % 2)
        self.card_grid.setRowStretch(len(self.packs) // 2 + 1, 1)
        sc = QScrollArea(); sc.setWidget(grid_w); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setMinimumWidth(570); left.addWidget(sc, 1)
        self.find_btn.setText("  Find my map in the game"); self.find_btn.setIcon(icon("scan-search", T.TEXT, T.ICON_S))
        self.find_btn.setToolTip("Reads the map name from the open minimap in the game"); self.find_btn.setMinimumHeight(T.CONTROL_H)
        left.addWidget(self.find_btn, 0, Qt.AlignmentFlag.AlignLeft)
        body.addLayout(left, 3)
        # ---- right: selected map details
        det, dv = _card()
        tr = QHBoxLayout(); tc = QVBoxLayout(); tc.setSpacing(2)
        self.title.setStyleSheet(""); self.title.setProperty("role", "page"); tc.addWidget(self.title)
        self.region = label("", "muted"); tc.addWidget(self.region); tr.addLayout(tc, 1)
        self.sel_pill = QLabel("  Selected  "); self.sel_pill.setStyleSheet(
            f"background: rgba(63,178,127,0.18); color: {T.SUCCESS}; border-radius: 10px; padding: 3px 8px; font-weight: 600;")
        tr.addWidget(self.sel_pill, 0, Qt.AlignmentFlag.AlignTop); dv.addLayout(tr)
        self.draft_note = Notice("triangle-alert", DRAFT_NOTE, "warn"); self.draft_note.hide(); dv.addWidget(self.draft_note)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); self.preview.setMinimumHeight(210)
        self.preview.setStyleSheet(f"background: {T.BG}; border: 1px solid {T.CARD_BORDER}; border-radius: 8px;")
        dv.addWidget(self.preview)
        self.notes.setProperty("role", "caption"); dv.addWidget(self.notes)
        dv.addWidget(label("MONSTERS ON THIS MAP", "overline"))
        self.mon_box = QVBoxLayout(); self.mon_box.setSpacing(T.SPACE_S); dv.addLayout(self.mon_box)
        self.hint.setProperty("role", "caption"); self.hint.setStyleSheet(""); dv.addWidget(self.hint)
        dv.addStretch(1)
        det.setMinimumWidth(380)
        self.details = dsc = QScrollArea(); dsc.setWidget(det); dsc.setWidgetResizable(True)   # many monsters: scroll,
        dsc.setFrameShape(QFrame.Shape.NoFrame); dsc.setMinimumWidth(400); body.addWidget(dsc, 2)  # never squeeze
        root.addLayout(body, 1)
        # ---- footer
        foot = QHBoxLayout()
        quit_btn = next(b for b in self.findChildren(QPushButton) if b.text() == "Quit")
        quit_btn.setText("Cancel"); quit_btn.setToolTip("Close without opening the bot"); quit_btn.setMinimumHeight(T.CONTROL_H)
        foot.addWidget(quit_btn); foot.addStretch(1)
        self.start_btn.setText("  Open the bot with this map"); self.start_btn.setIcon(icon("play", "#0E1013", T.ICON_M))
        self.start_btn.setStyleSheet(""); _primary(self.start_btn); self.start_btn.setMinimumHeight(T.ACTION_H)
        self.start_btn.setToolTip("Checks the game shows this map, then opens the bot with its monsters and settings")
        foot.addWidget(self.start_btn); root.addLayout(foot)
        self.maps.currentRowChanged.connect(lambda _: self._modern_show())
        self._modern_show()
        _calm_defaults(self); self.find_btn.setMinimumWidth(240)

    def _modern_show(self):
        r = self.maps.currentRow(); p = self.pack
        for i, c in enumerate(self.cards):
            c.set_selected(i == r)
        if p is None:
            return
        self.title.setText(p.name); self.region.setText(p.region)
        self.draft_note.setVisible(bool(getattr(p, "draft", False)))
        self.notes.setText(p.notes)                                  # the notice above says "draft" (not twice)
        self.preview.setPixmap(_pix(p.preview, 460, 260))
        while self.mon_box.count():
            w = self.mon_box.takeAt(0).widget()
            if w:
                w.setParent(None); w.deleteLater()        # detach now: old cards must not stay on screen until deleted
        for i in range(self.mons.count()):                          # one card per classic list item (same order)
            it = self.mons.item(i); name = it.data(Qt.ItemDataRole.UserRole)
            m = next((x for x in p.monsters if x.name == name), None)
            sub = (f"pose of {pretty(m.group)}" if m is not None and m.group and m.group != m.name else
                   "added by you" if m is None else "")
            pic = p.photos.get(name) if m is not None else None
            if pic is None:
                pic = p.templates.get(monster_key(name, "left"))
            card = MonsterCard(pretty(name), sub, pic, it.checkState() == Qt.CheckState.Checked,
                               lambda on, it=it: it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked))
            self.mon_box.addWidget(card)


# ====================================================================== Calibration
SHORT = {"mon_quick": "Monster - quick setup (recommended)", "char_left": "Character - facing left",
         "char_right": "Character - facing right", "char_feet": "Character feet", "char_name": "Character name tag (optional)", "mon_left": "Monster - facing left",
         "mon_right": "Monster - facing right", "mon_feet": "Monster feet", "hp": "HP bar", "mp": "MP bar",
         "minimap": "Minimap area (manual)", "marker": "Minimap marker colour"}
HOW = {"mon_quick": "Drag a small box (about 10x10) on the monster's most distinctive part, e.g. its eye, close to "
                    "your character. Facing, feet and checks are automatic.",
       "char_left": "Turn your character LEFT, then drag about 15x15 on the hair, above the eyes (the eyes blink).",
       "char_right": "Turn your character RIGHT, then drag the same part of the head.",
       "char_feet": "Click the point where your character's feet touch the ground.",
       "char_name": "Optional: drag a box around YOUR name under the character. Only the text is kept. It helps "
                    "when the face is hidden (rope, back view); the head stays the main reference.",
       "mon_left": "Drag about 10x10 on a stable part of a monster facing LEFT.",
       "mon_right": "Drag the same part of a monster facing RIGHT.",
       "mon_feet": "Click under the monster whose template you just took.",
       "hp": "Drag exactly over the coloured HP bar.", "mp": "Drag exactly over the coloured MP bar.",
       "minimap": "Drag over the minimap picture (switches the minimap to manual mode).",
       "marker": "Click the yellow dot (you) on the minimap."}
class ModernCalibrationDialog(CalibrationDialog):
    """Big screenshot canvas with a toolbar; Essential calibration (what to set, monster, selection, Apply);
    a template gallery; Advanced recognition folded away; Cancel / Save calibration footer."""

    def __init__(self, profile, frame, grab_frame=None, parent=None):
        super().__init__(profile, frame, grab_frame, parent)
        self.setWindowTitle("Calibration"); self.resize(1360, 880)
        lay = self.layout()                                        # classic: [view | side panel]
        side = lay.itemAt(1).widget()
        lay.removeWidget(self.view); lay.removeWidget(side)
        find = lambda cls, text: next(w for w in side.findChildren(cls) if w.text().startswith(text))
        tip = find(QLabel, "The frame is frozen")
        mirror = find(QPushButton, "RIGHT = mirror"); mm_btn = find(QPushButton, "Minimap: use")
        test_btn = find(QPushButton, "Test on this frame")
        add_b = find(QPushButton, "Add..."); rem_b = find(QPushButton, "Remove")
        bb = side.findChildren(QDialogButtonBox)[0]
        from PySide6.QtWidgets import QGroupBox
        groups = side.findChildren(QGroupBox)
        root = QVBoxLayout(); root.setSpacing(T.SPACE_M); lay.addLayout(root)
        lay.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_L)
        root.addLayout(_header("crosshair", "Calibration",
                               "Set where to find your character, monsters, HP / MP bars and minimap in the game."))
        body = QHBoxLayout(); body.setSpacing(T.SPACE_L)
        # ---- left: toolbar + canvas + hints
        left, lv = _card()
        tb = QHBoxLayout(); tb.setSpacing(T.SPACE_S)
        self.grab_btn.setText("  Grab new frame"); self.grab_btn.setIcon(icon("camera", "#0E1013", T.ICON_S)); _primary(self.grab_btn)
        self.grab_btn.setToolTip("Take a fresh picture from the game (turn your character first for the other facing)")
        self.undo_btn.setText("  Undo"); self.undo_btn.setIcon(icon("rotate-ccw", T.TEXT, T.ICON_S))
        self.undo_btn.setToolTip("Undo the last applied change"); self.undo_btn.setMinimumHeight(T.CONTROL_H)
        tb.addWidget(self.grab_btn); tb.addWidget(self.undo_btn); tb.addStretch(1)
        lv.addLayout(tb)
        lv.addWidget(self.view, 1)
        hints = QHBoxLayout(); hints.setSpacing(T.SPACE_L)
        for ic, t, s in (("scan-search", "Drag to select", "Draw a box around the item"),
                         ("crosshair", "Click a point", "For feet / point targets"),
                         ("circle-check", "Apply", "Store the selection")):
            h = QHBoxLayout(); h.setSpacing(T.SPACE_S); h.addWidget(icon_label(ic, T.TEXT_MUTED, T.ICON_M))
            c = QVBoxLayout(); c.setSpacing(0); c.addWidget(label(t, "title")); c.addWidget(label(s, "caption"))
            h.addLayout(c); hints.addLayout(h)
        hints.addStretch(1); lv.addLayout(hints)
        tip.setProperty("role", "caption"); lv.addWidget(tip)
        body.addWidget(left, 1)
        # ---- right: essential, gallery, advanced
        rp = QWidget(); rv = QVBoxLayout(rp); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(T.SPACE_M)
        ess, ev = _card("Essential calibration", "crosshair")
        from PySide6.QtWidgets import QComboBox
        for i in range(self.target.count()):                     # display text only - the item keys stay the same
            k = self.target.itemData(i); full = self.target.itemText(i)
            self.target.setItemText(i, SHORT.get(k, full)); self.target.setItemData(i, full, Qt.ItemDataRole.ToolTipRole)
        ev.addWidget(label("What to set", "caption")); self.target.setMinimumHeight(T.CONTROL_H)
        for cb in (self.target, self.monster_box):                # long item texts must not widen the panel
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(12)
        self.target.setToolTip("Pick what you are setting, then drag or click on the picture"); ev.addWidget(self.target)
        self.how = label("", "caption", wrap=True); ev.addWidget(self.how)
        self.target.currentIndexChanged.connect(self._show_how); self._show_how()
        mr = QHBoxLayout(); mr.setSpacing(T.SPACE_S)
        self.monster_box.setMinimumHeight(T.CONTROL_H); self.monster_box.setToolTip("The monster the selection is for")
        add_b.setToolTip("Add a new monster to this setup"); rem_b.setToolTip("Remove the selected monster from this setup")
        mr.addWidget(label("Monster", "caption")); mr.addWidget(self.monster_box, 1); mr.addWidget(add_b); mr.addWidget(rem_b)
        ev.addLayout(mr)
        self.sel_label.setProperty("role", "caption"); ev.addWidget(self.sel_label)
        ar = QHBoxLayout(); ar.setSpacing(T.SPACE_S)
        self.apply_btn.setText("  Apply selection"); self.apply_btn.setIcon(icon("circle-check", "#0E1013", T.ICON_S))
        _primary(self.apply_btn); self.apply_btn.setToolTip("Store the box / point you selected for the chosen item")
        mirror.setText("Mirror right from left"); mirror.setMinimumHeight(T.CONTROL_H)
        ar.addWidget(self.apply_btn, 1); ev.addLayout(ar); ev.addWidget(mirror)
        mirror.setToolTip("Create the right-facing template by mirroring the left one")
        rv.addWidget(ess)
        gal, gv = _card("Templates in this setup", "layout-dashboard")
        self.gallery = QWidget(); self.prev_grid = QGridLayout(self.gallery)       # same attribute the logic refills
        self.prev_grid.setContentsMargins(0, 0, 0, 0); self.prev_grid.setSpacing(T.SPACE_S)
        gv.addWidget(self.gallery)
        rv.addWidget(gal)
        self.advanced = Collapsible("Advanced (recognition)", "settings",
                                    "Methods, thresholds and the minimap mode - only for fine-tuning")
        for g in groups:
            if g.title().startswith("Thresholds"):
                g.setTitle(""); self.advanced.body.addWidget(g)
        mm_btn.setMinimumHeight(T.CONTROL_H); test_btn.setMinimumHeight(T.CONTROL_H)
        test_btn.setToolTip("Run the recognition once on this picture and show what it finds")
        self.advanced.body.addWidget(mm_btn); self.advanced.body.addWidget(test_btn); self.advanced.body.addWidget(self.result)
        rv.addWidget(self.advanced); rv.addStretch(1)
        sc = QScrollArea(); sc.setWidget(rp); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setFixedWidth(440); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rp.setMaximumWidth(424); body.addWidget(sc)
        root.addLayout(body, 1)
        # ---- footer
        foot, fv = _card()
        fr = QHBoxLayout(); fv.addLayout(fr)
        self.status = label("", "title"); fr.addWidget(self.status, 1)
        cancel = bb.button(QDialogButtonBox.StandardButton.Cancel); save = bb.button(QDialogButtonBox.StandardButton.Ok)
        save.setText("  Save calibration"); save.setIcon(icon("save", "#0E1013", T.ICON_S)); _primary(save)
        save.setToolTip("Keep these settings (saved to the setup)"); cancel.setToolTip("Close without keeping changes")
        fr.addWidget(bb); root.addWidget(foot)
        side.setParent(None); side.deleteLater()
        self._refresh_previews(); _calm_defaults(self); save.setDefault(True)

    def _show_how(self, *_):
        k = self.target.currentData()
        self.how.setText(HOW.get(k, self.target.itemData(self.target.currentIndex(), Qt.ItemDataRole.ToolTipRole) or ""))

    def _refresh_previews(self):
        """Templates as a gallery (same data as the classic grid)."""
        while self.prev_grid.count():
            w = self.prev_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (k, img) in enumerate(sorted(self.profile.templates.items())):
            t = QFrame(); t.setObjectName("tile"); t.setToolTip(k)
            v = QVBoxLayout(t); v.setContentsMargins(6, 6, 6, 6); v.setSpacing(2)
            im = QLabel(); im.setPixmap(_pix(img, 112, 44, smooth=False)); im.setAlignment(Qt.AlignmentFlag.AlignCenter)
            im.setMinimumHeight(46); v.addWidget(im)
            nm = k.replace("character_", "character ").replace("monster_", "").replace("_", " ")
            v.addWidget(label(nm, "caption", wrap=True)); v.addWidget(label(f"{img.shape[1]}x{img.shape[0]}", "caption"))
            self.prev_grid.addWidget(t, i // 2, i % 2)
        n = sum(1 for k in self.profile.templates if k in ("character_left", "character_right"))
        if hasattr(self, "status"):
            self.status.setText(f"{len(self.profile.monsters)} monsters, {len(self.profile.templates)} templates"
                                + ("" if n == 2 else "  -  character needs both facings"))

    def _on_rect(self, *a):
        super()._on_rect(*a); _feedback(self.sel_label, self.sel_label.text())

    def _on_point(self, *a):
        super()._on_point(*a); _feedback(self.sel_label, self.sel_label.text())
