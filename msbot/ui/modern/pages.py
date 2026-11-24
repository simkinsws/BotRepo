"""Smaller pages of the modern UI: related actions grouped by task. Every button calls the classic controller."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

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


class MonstersPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Monsters", "Teach the bot the monsters of this map. Both need the bot connected to the "
                         "game (Start, or Connect on the Diagnostics page).", parent)
        c = classic
        self.wizard_btn = button("Open Monster Wizard", "wand-sparkles", c.wizard_btn.toolTip(), primary=True)
        self.wizard_btn.clicked.connect(c.monster_wizard)
        self.action_card("wand-sparkles", "Monster Wizard (recommended)",
                         "Draw a box around one monster, fight it for about 45 seconds, then confirm what the bot "
                         "learned. Easiest way to add a monster.", self.wizard_btn)
        self.calib_btn = button("Open calibration", "scan-search", "Manual calibration: character, monsters, "
                                "HP / MP bars and minimap, step by step")
        self.calib_btn.clicked.connect(c.calibrate)
        self.action_card("scan-search", "Manual calibration",
                         "Set up the character, monsters, HP / MP bars and minimap by hand (Quick Setup included).",
                         self.calib_btn)
        self.setup = Card("Setup", "settings")                   # classic profiles only (map mode: Change map)
        r = QHBoxLayout(); r.setSpacing(T.SPACE_S)
        self.profile = q.ComboBox(); self.profile.setMinimumHeight(T.CONTROL_H)
        self.profile.setToolTip("Which saved setup (profile) the bot uses")
        self.new_btn = button("New setup", "settings", "Create a setup for another map (copies your character)")
        self.new_btn.clicked.connect(c.new_profile)
        r.addWidget(self.profile, 1); r.addWidget(self.new_btn)
        self.setup.body.addLayout(r); self.lay.addWidget(self.setup)
        self.profile.currentTextChanged.connect(lambda n: n and self._ready and n != c.profile.name and c.switch_profile(n))
        self._ready, self._names, self.c = False, None, c
        self.save_btn = button("Save setup", "save", "Save the monster and calibration changes of this map")
        self.save_btn.clicked.connect(c.save_profile)
        self.action_card("save", "Save setup", "Keeps your calibration changes for next time.", self.save_btn)
        self.finish(); self.refresh()

    def refresh(self):
        c = self.c
        names = [c.profile_box.itemText(i) for i in range(c.profile_box.count())]
        self._ready = False
        if names != self._names:
            self.profile.clear(); self.profile.addItems(names); self._names = names
        if self.profile.currentText() != c.profile.name:
            self.profile.setCurrentText(c.profile.name)
        self.profile.setEnabled(c.profile_box.isEnabled())
        self._ready = True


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
        self.rec = Card("Recognition details", "scan-search")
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
        self.lay.addWidget(self.rec)
        self.diag_btn = button("Run checks", "activity", "Check every recognition step once and save a snapshot")
        self.diag_btn.clicked.connect(c.diagnostics)
        self.action_card("activity", "Startup checks", "Checks capture, character, monsters, minimap and HP once and "
                         "saves a snapshot you can send for help.", self.diag_btn)
        self.log_btn = button("Open log", "scroll-text", "The detailed log, with search and filters")
        self.log_btn.clicked.connect(lambda: self.window().show_page("logs") if hasattr(self.window(), "show_page")
                                     else open_classic("Log"))
        self.action_card("scroll-text", "Log", "Everything the bot decided and why, line by line.", self.log_btn)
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
