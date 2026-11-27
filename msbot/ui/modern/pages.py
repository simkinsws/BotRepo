"""Smaller pages of the modern UI: related actions grouped by task. Every button calls the classic controller."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme as T
from .components import Card, button, icon_label, label, q


class Page(q.ScrollArea):
    def __init__(self, title, subtitle, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True); self.enableTransparentBackground()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root = QWidget(); root.setObjectName("modernPage"); self.setWidget(root)
        self.lay = QVBoxLayout(root); self.lay.setContentsMargins(T.SPACE_XL, T.SPACE_XL, T.SPACE_XL, T.SPACE_XL)
        self.lay.setSpacing(T.SPACE_L)
        self.lay.addWidget(label(title, "page"))
        if subtitle:
            self.lay.addWidget(label(subtitle, "muted", wrap=True))

    def action_card(self, icon_name, title, text, btn):
        c = Card()
        row = QHBoxLayout(); row.setSpacing(T.SPACE_M)
        row.addWidget(icon_label(icon_name, T.ACCENT, T.ICON_L), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(label(title, "title")); col.addWidget(label(text, "caption", wrap=True))
        row.addLayout(col, 1)
        c.body.addLayout(row)
        b = QHBoxLayout(); b.addStretch(1); b.addWidget(btn); c.body.addLayout(b)
        self.lay.addWidget(c)
        return c

    def finish(self):
        self.lay.addStretch(1)

    def set_compact(self, compact):
        m = T.SPACE_L if compact else T.SPACE_XL
        self.lay.setContentsMargins(m, m, m, m)
        for f in self.findChildren(FieldRow):
            f.set_compact(compact)


class FieldRow(QWidget):
    """'Label  control' with optional help text under the control. Full width: a 2-column grid (label | control
    capped at FIELD_MAX_W, help below it). Compact: one column (label, control, help). A grid keeps wrapped help
    text at its real height (nested rows do not)."""

    def __init__(self, text, widget, tip=None, parent=None, help=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.grid = QGridLayout(self); self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(T.SPACE_M); self.grid.setVerticalSpacing(3)
        self.label = label(text, "muted")
        widget.setMinimumHeight(T.CONTROL_H); widget.setMaximumWidth(T.FIELD_MAX_W)
        self.widget = widget
        self.help = label(help, "caption", wrap=True) if help else None
        if self.help is not None:
            self.help.setMaximumWidth(T.FIELD_MAX_W)
        if tip:
            widget.setToolTip(tip); self.label.setToolTip(tip)
        self.compact = None; self.set_compact(False)

    def set_compact(self, compact):
        if compact == self.compact:
            return
        self.compact = compact
        g = self.grid
        for w in (self.label, self.widget, self.help):
            if w is not None:
                g.removeWidget(w)
        if compact:
            g.addWidget(self.label, 0, 0); g.addWidget(self.widget, 1, 0)
            self.widget.setMinimumWidth(0); self.widget.setMaximumWidth(16777215)        # compact: full card width
            if self.help is not None:
                self.help.setMaximumWidth(16777215)
            if self.help is not None:
                g.addWidget(self.help, 2, 0)
            self.label.setMinimumWidth(0); self.label.setMaximumWidth(16777215)
            g.setColumnStretch(0, 1); g.setColumnStretch(1, 0); g.setColumnStretch(2, 0)
        else:
            self.label.setFixedWidth(T.FIELD_LABEL_W)
            g.addWidget(self.label, 0, 0, Qt.AlignmentFlag.AlignVCenter); g.addWidget(self.widget, 0, 1)
            self.widget.setMinimumWidth(T.FIELD_MAX_W); self.widget.setMaximumWidth(T.FIELD_MAX_W)
            if self.help is not None:
                self.help.setMaximumWidth(T.FIELD_MAX_W)
            if self.help is not None:
                g.addWidget(self.help, 1, 1)
            g.setColumnStretch(0, 0); g.setColumnStretch(1, 0); g.setColumnStretch(2, 1)   # spare width: right


def field_row(text, widget, tip=None, help=None):
    return FieldRow(text, widget, tip, help=help)


class MonsterTile(QFrame):
    """One configured monster: picture, name, hunting state, pose, template size / threshold / feet."""

    def __init__(self, m, pic, size, parent=None):
        super().__init__(parent)
        from .components import Dot
        self.setObjectName("tile"); self.setMinimumWidth(180)
        self.setToolTip(f"{m.name}\ntemplate {size}\nthreshold {m.threshold:.2f}\nfeet {m.feet_offset} px"
                        + (f"\npose of {m.group}" if m.group and m.group != m.name else ""))
        v = QVBoxLayout(self); v.setContentsMargins(10, 10, 10, 10); v.setSpacing(4)
        img = QLabel(); img.setFixedHeight(96); img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setStyleSheet(f"background: {T.BG}; border-radius: 8px;")
        if pic is not None:
            import cv2
            import numpy as np
            from PySide6.QtGui import QPixmap
            from ..widgets import to_qimage
            bgr = np.ascontiguousarray(pic[..., :3]); k = min(200 / bgr.shape[1], 90 / bgr.shape[0])
            im = cv2.resize(bgr, (max(1, int(bgr.shape[1] * k)), max(1, int(bgr.shape[0] * k))),
                            interpolation=cv2.INTER_NEAREST if k > 1 else cv2.INTER_AREA)
            img.setPixmap(QPixmap.fromImage(to_qimage(im)))
        v.addWidget(img)
        v.addWidget(label(m.name.replace("_", " ").capitalize(), "title"))
        st = QHBoxLayout(); st.setSpacing(6)
        st.addWidget(Dot(T.SUCCESS if m.enabled else T.NEUTRAL, 8))
        st.addWidget(label("Hunting" if m.enabled else "Off", "caption"))
        if m.group and m.group != m.name:
            st.addWidget(label(f"  ·  pose of {m.group.replace('_', ' ')}", "caption"))
        st.addStretch(1); v.addLayout(st)                      # technical values: in the tooltip


class MonstersPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Monsters", "Manage the monsters of this map. The Wizard and calibration need the game "
                         "connected (Connect watches the game - no keys are pressed).", parent)
        from .components import FlowButtons
        c = classic
        self.wizard_btn = button("Open Monster Wizard", "wand-sparkles", c.wizard_btn.toolTip(), primary=True)
        self.wizard_btn.clicked.connect(c.monster_wizard)
        self.calib_btn = button("Open calibration", "scan-search", "Manual calibration: character, monsters, "
                                "HP / MP bars and minimap, step by step")
        self.calib_btn.clicked.connect(c.calibrate)
        self.save_btn = button("Save setup", "save", "Save the monster and calibration changes of this map")
        self.save_btn.clicked.connect(c.save_profile)
        tiles = []
        for ic, title, text, b in (("wand-sparkles", "Monster Wizard", "Add a monster with a guided flow (recommended)",
                                    self.wizard_btn),
                                   ("scan-search", "Manual calibration", "Character, monsters, HP / MP and minimap",
                                    self.calib_btn),
                                   ("save", "Save setup", "Keep your changes for next time", self.save_btn)):
            t = QFrame(); t.setObjectName("card")
            tv = QVBoxLayout(t); tv.setContentsMargins(T.SPACE_L, T.SPACE_M, T.SPACE_L, T.SPACE_M); tv.setSpacing(4)
            hr = QHBoxLayout(); hr.setSpacing(T.SPACE_S); hr.addWidget(icon_label(ic, T.ACCENT, T.ICON_L))
            hr.addWidget(label(title, "title"), 1); tv.addLayout(hr)
            tv.addWidget(label(text, "caption", wrap=True))
            br = QHBoxLayout(); br.addStretch(1); br.addWidget(b); tv.addLayout(br)
            tiles.append(t)
        from PySide6.QtWidgets import QBoxLayout
        self.actions = QWidget(); self.actions_box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.actions)
        self.actions_box.setContentsMargins(0, 0, 0, 0); self.actions_box.setSpacing(T.SPACE_M)
        for t in tiles:
            self.actions_box.addWidget(t, 1)                     # cards share the width (stacked in compact)
        # the existing game connection, reachable where it is needed (same controller method as Diagnostics)
        from .components import Notice
        self.conn = QWidget(); cl = QHBoxLayout(self.conn); cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(T.SPACE_S)
        cl.addWidget(Notice("plug", "Not connected to the game - the Wizard and calibration need a picture of it.",
                            "warn"), 1)
        self.connect_btn = button("Connect", "plug", "Watch the game (no keys are pressed)")
        self.connect_btn.clicked.connect(c.start); cl.addWidget(self.connect_btn)
        self.lay.addWidget(self.conn)
        self.lay.addWidget(self.actions)
        # no profile switch here: the map IS the setup ('Change map' checks the minimap title); the classic window
        # (run.cmd) keeps its profile dropdown
        self.c = c
        self.gallery_card = Card("Configured monsters", "ghost")
        self.gallery_count = label("", "caption"); self.gallery_card.header.addWidget(self.gallery_count)
        from PySide6.QtWidgets import QGridLayout
        self.gallery = QWidget(); self.gallery_grid = QGridLayout(self.gallery)
        self.gallery_grid.setContentsMargins(0, 0, 0, 0); self.gallery_grid.setSpacing(T.SPACE_M)
        self.gallery_cols = 4; self.gallery_card.body.addWidget(self.gallery)
        self.gallery_card.body.addWidget(label("To change or remove a monster, use Manual calibration. Which monsters "
                                               "are hunted is chosen when you pick the map.", "caption", wrap=True))
        self.lay.addWidget(self.gallery_card)
        self._sig = None
        self.finish(); self.refresh()

    def set_compact(self, compact):
        from PySide6.QtWidgets import QBoxLayout
        super().set_compact(compact)
        self.actions_box.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        cols = 2 if compact else 4                               # two gallery columns where space permits
        if cols != self.gallery_cols:
            self.gallery_cols = cols; self._sig = None; self.refresh()

    def _signature(self):
        p = self.c.profile
        return (p.name, tuple((m.name, m.enabled, m.threshold, m.feet_offset, m.group) for m in p.monsters),
                tuple(sorted(p.templates)))

    def _rebuild_gallery(self):
        from ...config import monster_key
        g = self.gallery_grid
        while g.count():                                         # remove the old tiles
            w = g.takeAt(0).widget()
            if w:
                w.setParent(None); w.deleteLater()
        p = self.c.profile
        pack = self.c.farm.expected_map()
        for m in p.monsters:
            t = p.template(monster_key(m.name, "left")) if p.template(monster_key(m.name, "left")) is not None                 else p.template(monster_key(m.name, "right"))
            pic = pack.photos.get(m.name) if pack is not None else None
            size = f"{t.shape[1]}x{t.shape[0]}" if t is not None else "no template"
            i = g.count(); g.addWidget(MonsterTile(m, pic if pic is not None else t, size), i // self.gallery_cols,
                                       i % self.gallery_cols)
        for c in range(4):
            g.setColumnStretch(c, 1 if c < self.gallery_cols else 0)
        hunted = sum(m.enabled for m in p.monsters)
        self.gallery_count.setText(f"{len(p.monsters)} configured  ·  {hunted} hunted")

    def refresh(self):
        self.conn.setVisible(not (self.c.worker is not None and self.c.worker.running))
        sig = self._signature()
        if sig != self._sig:
            self._sig = sig; self._rebuild_gallery()


class DiagnosticsPage(Page):
    def __init__(self, classic, open_classic, parent=None):
        super().__init__("Diagnostics", "Game connection, what the bot recognises, checks and the log - for "
                         "troubleshooting.", parent)
        c = classic
        conn = Card("Game connection", "monitor")
        self.source = q.ComboBox(); self.source.addItems(["Game window", "Screenshot file or folder"])
        self.source.setToolTip("Where the bot looks: the live game window, or saved screenshots (testing only)")
        self.title_edit = q.LineEdit(); self.title_edit.setText(c.title_edit.text())
        self.title_edit.setToolTip("Part of the game window's title the bot searches for (normally 'MapleStory')")
        for lab, w in (("Source", self.source), ("Window title", self.title_edit)):
            conn.body.addWidget(FieldRow(lab, w))
        r = QHBoxLayout(); r.setSpacing(T.SPACE_S); r.addStretch(1)
        self.file_row = QWidget(); fr = QHBoxLayout(self.file_row); fr.setContentsMargins(0, 0, 0, 0); fr.setSpacing(T.SPACE_S)
        self.file_btn = button("Choose file...", "file-image", "Pick a screenshot or a folder of screenshots (testing)")
        self.file_label = label("", "caption", wrap=True)
        self.scale = q.SwitchButton(); self.scale.setOnText("Scale to 1366 x 768"); self.scale.setOffText("Scale to 1366 x 768")
        self.scale.setToolTip("Resize screenshots of another size (e.g. Game Bar recordings) to the game size")
        self.scale.indicator.setToolTip(self.scale.toolTip())
        fr.addWidget(self.file_btn); fr.addWidget(self.file_label, 1); fr.addWidget(self.scale)
        conn.body.addWidget(self.file_row)
        self.connect_btn = button("Connect", "plug", "Start watching the game (no keys are pressed)")
        self.disconnect_btn = button("Disconnect", "unplug", "Stop watching the game (also stops farming)")
        r.addWidget(self.connect_btn); r.addWidget(self.disconnect_btn)
        conn.body.addLayout(r)
        self.lay.addWidget(conn)
        # developer-level details: collapsed under Advanced details (opened on request), with the developer window
        from .components import Collapsible
        self.advanced = Collapsible("Advanced details", "scroll-text",
                                    "Technical recognition values and the developer window - for troubleshooting")
        self.rec = self.advanced
        self.rec.body.addWidget(label("RECOGNITION (TECHNICAL)", "overline"))
        self.rec.body.addWidget(label("What the bot recognises on the latest picture (updates while connected).",
                                      "caption", wrap=True))
        self.rec_rows = {}
        from .components import Dot
        for name in ("Capture", "Foreground", "Character", "Monsters", "Minimap", "Marker", "HP", "MP", "Performance"):
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(T.SPACE_M)
            dot = Dot(); rl.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            nm = label(name, "muted"); nm.setFixedWidth(96); rl.addWidget(nm, 0, Qt.AlignmentFlag.AlignTop)
            val = label("-", wrap=True); rl.addWidget(val, 1)
            self.rec.body.addWidget(row); self.rec_rows[name] = (dot, val)
        self.rec.body.addSpacing(T.SPACE_M)
        self.rec.body.addWidget(label("DEVELOPER WINDOW", "overline"))
        dr = QHBoxLayout(); dr.setSpacing(T.SPACE_M)
        dr.addWidget(label("The original developer window with every control (expert use).", "caption", wrap=True), 1)
        self.classic_btn = button("Open developer window", "external-link", "Opens the classic window (every feature, "
                                  "original layout)")
        self.classic_btn.clicked.connect(lambda: open_classic(None)); dr.addWidget(self.classic_btn)
        self.rec.body.addLayout(dr)
        self.diag_btn = button("Run checks", "activity", "Check every recognition step once and save a snapshot")
        self.diag_btn.clicked.connect(c.diagnostics)
        self.action_card("activity", "Startup checks", "Checks capture, character, monsters, minimap and HP once and "
                         "saves a snapshot you can send for help.", self.diag_btn)
        self.log_btn = button("Open log", "scroll-text", "The detailed log, with search and filters")
        self.log_btn.clicked.connect(lambda: self.window().show_page("logs") if hasattr(self.window(), "show_page")
                                     else open_classic("Log"))
        self.action_card("scroll-text", "Log", "Everything the bot decided and why, line by line.", self.log_btn)
        self.lay.addWidget(self.advanced)
        self.finish()
        self.c = c
        self.source.setCurrentIndex(c.source_box.currentIndex())
        self.source.currentIndexChanged.connect(self._source)
        self.title_edit.textEdited.connect(c.title_edit.setText)
        self.connect_btn.clicked.connect(c.start); self.disconnect_btn.clicked.connect(c.stop)
        self.file_btn.clicked.connect(c.choose_file)
        self.scale.setChecked(c.scale_chk.isChecked()); self.scale.checkedChanged.connect(c.scale_chk.setChecked)
        self.refresh()

    def _source(self, i):
        self.c.source_box.setCurrentIndex(i)
        if i == 1 and not self.c.file_path:
            self.c.choose_file()
            if not self.c.file_path:
                self.source.setCurrentIndex(0)

    def refresh(self):
        c = self.c
        running = c.worker is not None and c.worker.running
        self.connect_btn.setEnabled(not running); self.disconnect_btn.setEnabled(running)
        files = c.source_box.currentIndex() == 1
        self.file_row.setVisible(files)
        if self.source.currentIndex() != c.source_box.currentIndex():
            self.source.blockSignals(True); self.source.setCurrentIndex(c.source_box.currentIndex()); self.source.blockSignals(False)
        self.file_label.setText(c.file_path or "No file chosen")
        good, bad = (205, 240, 205), (250, 215, 205)          # classic status-table colours -> theme dots
        t = c.table
        for i in range(t.rowCount()):
            name = t.verticalHeaderItem(i).text()
            if name not in self.rec_rows:
                continue
            cells = [t.item(i, j).text() if t.item(i, j) else "" for j in range(3)]
            bg = t.item(i, 1).background().color().getRgb()[:3] if t.item(i, 1) else None
            dot, val = self.rec_rows[name]
            val.setText(" - ".join(x for x in cells if x) or "-")
            dot.set_color(T.SUCCESS if bg == good else T.DANGER if bg == bad else T.NEUTRAL)


class PendingPage(Page):
    """A screen not redesigned yet: everything works as before in the classic window."""

    def __init__(self, title, text, open_classic, parent=None):
        super().__init__(title, None, parent)
        self.open_btn = button("Open in classic window", "external-link", "Opens the classic window on this screen")
        self.open_btn.clicked.connect(open_classic)
        self.action_card("external-link", "Not redesigned yet", text, self.open_btn)
        self.finish()
