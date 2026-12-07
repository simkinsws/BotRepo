"""'Choose your map' window of the map-library launcher: the built-in maps, their monsters (tick which to hunt),
'Find my map' (reads the minimap title from the game window) and a warning when the game shows another map."""
import logging

import cv2
import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout)

from .. import maplib
from . import prompts as P
from ..config import monster_key
from .widgets import to_qimage

log = logging.getLogger("msbot.ui")


def _pix(bgr, max_w=None, max_h=None):
    if bgr is None:
        return QPixmap()
    bgr = np.ascontiguousarray(bgr[..., :3])
    s = min((max_w or 1e9) / bgr.shape[1], (max_h or 1e9) / bgr.shape[0], 1e9)
    if s != 1:
        bgr = cv2.resize(bgr, (max(1, int(bgr.shape[1] * s)), max(1, int(bgr.shape[0] * s))),
                         interpolation=cv2.INTER_NEAREST if s > 1 else cv2.INTER_AREA)
    return QPixmap.fromImage(to_qimage(bgr))


def pretty(name):
    return name.replace("_", " ").capitalize()


def user_profile(store, pack):
    """The user's saved profile for this map, or None."""
    if pack.id in store.list_profiles():
        return store.load_profile(pack.id)[0]
    return None


def monster_rows(store, pack):
    """The chooser's monster list of one map: [(name, label, picture BGR or None, ticked)] - the pack's monsters, then
    the ones the user added; ticked = the user's previous choice, else the pack default. Shared by this dialog and
    the React shell's chooser (msbot/ui/shell/session.py)."""
    mine = user_profile(store, pack)
    prev = {m.name: m for m in (mine.monsters if mine else ())}
    rows = [(m, pack.photos.get(m.name, pack.templates.get(monster_key(m.name, "left"))), False) for m in pack.monsters]
    rows += [(m, mine.templates.get(monster_key(m.name, "left")), True)
             for m in (mine.monsters if mine else ()) if m.name not in maplib.pack_monster_names(pack)]
    out = []
    for m, pic, added in rows:
        label = pretty(m.name) + (f"  (pose of {pretty(m.group)})" if m.group and m.group != m.name else "")
        label += "  - added by you" if added else ""
        out.append((m.name, label, pic, prev.get(m.name, m).enabled))
    return out


class MapChooser(QDialog):
    """grab: callable -> BGR frame of the game window or None (tests inject one).
    After exec() == Accepted: self.profile is the user's profile for the chosen map (already saved)."""

    def __init__(self, store, packs, grab=None, old_store=None, parent=None, confirm=None, warn=None):
        super().__init__(parent)
        self.store, self.packs, self.grab_game, self.old_store = store, packs, grab, old_store
        self.confirm = confirm or (lambda t: P.confirm("MS Farm Bot", t, self))
        self.warn = warn or (lambda t: P.info("MS Farm Bot", t, self))
        self.profile = None
        self.setWindowTitle("MS Farm Bot - choose your map")
        self.resize(760, 560)

        self.maps = QListWidget(); self.maps.setIconSize(QSize(120, 80)); self.maps.setMinimumWidth(300)
        for p in packs:
            it = QListWidgetItem(QIcon(_pix(p.preview, 120, 80)), f"{p.shown_name}\n{p.region}")
            it.setData(Qt.UserRole, p.id); self.maps.addItem(it)
        self.maps.currentRowChanged.connect(self._show)
        self.find_btn = QPushButton("Find my map in the game"); self.find_btn.clicked.connect(self.find_map)
        self.find_btn.setEnabled(grab is not None)
        left = QVBoxLayout(); left.addWidget(QLabel("<b>1. Choose the map you are standing on</b>"))
        left.addWidget(self.maps, 1); left.addWidget(self.find_btn)

        self.title = QLabel(); self.title.setStyleSheet("font-size: 16px; font-weight: bold")
        self.preview = QLabel(); self.preview.setAlignment(Qt.AlignLeft)
        self.notes = QLabel(); self.notes.setWordWrap(True)
        self.mons = QListWidget(); self.mons.setIconSize(QSize(56, 56))
        self.hint = QLabel("A monster missing from the list? Start the bot and use <b>Monster Wizard...</b> or "
                           "<b>Calibrate</b> - it is added for you only and kept here next time.")
        self.hint.setWordWrap(True); self.hint.setStyleSheet("color: #8C95A2")   # readable on dark and light
        right = QVBoxLayout()
        for w in (self.title, self.preview, self.notes):
            right.addWidget(w)
        right.addWidget(QLabel("<b>2. Tick the monsters to hunt</b>")); right.addWidget(self.mons, 1)
        right.addWidget(self.hint)

        self.start_btn = QPushButton("3. Open the bot with this map"); self.start_btn.clicked.connect(self.start)
        self.start_btn.setStyleSheet("font-weight: bold; padding: 6px"); self.start_btn.setDefault(True)   # main action
        quit_btn = QPushButton("Quit"); quit_btn.clicked.connect(self.reject)
        bottom = QHBoxLayout(); bottom.addStretch(1); bottom.addWidget(quit_btn); bottom.addWidget(self.start_btn)

        top = QHBoxLayout(); top.addLayout(left); top.addLayout(right, 1)
        lay = QVBoxLayout(self); lay.addLayout(top, 1); lay.addLayout(bottom)

        last = store.load_app().get("active_profile")
        ids = [p.id for p in packs]
        self.maps.setCurrentRow(ids.index(last) if last in ids else 0)
        if not packs:
            self.start_btn.setEnabled(False); self.title.setText("No maps installed (maps folder is empty)")

    # ------------------------------------------------------------------
    @property
    def pack(self):
        r = self.maps.currentRow()
        return self.packs[r] if 0 <= r < len(self.packs) else None

    def _user_profile(self, pack):
        return user_profile(self.store, pack)

    def _show(self, _row=None):
        p = self.pack
        if p is None:
            return
        self.title.setText(p.label + (" (Draft)" if p.draft else "")); self.preview.setPixmap(_pix(p.preview, 360, 200))
        self.notes.setText(("DRAFT - built from recordings, not tested in the game yet. Start in Practice mode.\n\n"
                            if p.draft else "") + p.notes)
        self.mons.clear()
        for name, label, pic, ticked in monster_rows(self.store, p):
            it = QListWidgetItem(QIcon(_pix(pic, 56, 56)), label)
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if ticked else Qt.Unchecked)
            self.mons.addItem(it)

    def enabled_names(self):
        return {self.mons.item(i).data(Qt.UserRole) for i in range(self.mons.count())
                if self.mons.item(i).checkState() == Qt.Checked}

    def find_map(self):
        frame = self.grab_game() if self.grab_game else None
        if frame is None:
            self.warn("The game window was not found. Start MapleStory (windowed 1366x768) and try again.")
            return None
        found = maplib.recognised(frame, self.packs)
        if found is None:
            self.warn("This map is not in the list, or the minimap is closed/covered.\n\n"
                      "Open the minimap in the game (M) and try again. If the map is really new, choose a similar "
                      "map is NOT enough - each map needs its own setup.")
            return None
        self.maps.setCurrentRow(self.packs.index(found))
        log.info("map recognised from the minimap title: %s", found.label)
        return found

    def start(self):
        p = self.pack
        if p is None:
            return
        names = self.enabled_names()
        if not names:
            self.warn("Tick at least one monster to hunt."); return
        frame = self.grab_game() if self.grab_game else None
        if frame is not None:
            shown = maplib.recognised(frame, self.packs)
            if shown is not None and shown.id != p.id:
                if not self.confirm(f"The game shows <b>{shown.name}</b>, but you chose <b>{p.name}</b>.<br><br>"
                                    f"Open the bot with {p.name} anyway?"):
                    return
        self.profile = maplib.build_profile(self.store, p, enabled=names, old_store=self.old_store)
        s = self.store.load_app(); s["active_profile"] = p.id; self.store.save_app(s)
        if "character_left" not in self.profile.templates:
            self.warn("Your character is not set up yet.\n\nIn the bot window: Calibrate -> character (both "
                      "facings), then Save profile. This is needed once; other maps reuse it.")
        self.accept()
