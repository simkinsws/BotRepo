"""Dashboard page: the classic window's session controls and status, in the modern look.

Every control here drives the SAME widget or method of the classic MainWindow (the controller): no logic is
duplicated, so signals, slots, threads and settings behave exactly as before. Nothing new is offered."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QVBoxLayout, QWidget

from . import theme as T
from .components import Card, Dot, Field, FlowRow, InfoRow, button, label, q

GOOD_BG, BAD_BG = (205, 240, 205), (250, 215, 205)              # classic status-table colours -> dot colours


class DashboardPage(q.ScrollArea):
    def __init__(self, classic, parent=None):
        super().__init__(parent)
        self.enableTransparentBackground()                            # dark, thin scrollbar of the library
        self.c = classic
        self.setObjectName("modernPage"); self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root = QWidget(); root.setObjectName("modernPage"); self.setWidget(root)
        lay = QVBoxLayout(root); lay.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_XL)
        lay.setSpacing(T.SPACE_L)
        lay.addWidget(label("Dashboard", "pageTitle"))

        # ---------------- session card (mirrors the classic top rows)
        s = Card("Session", q.FluentIcon.GAME)
        self.change_map_btn = button("Change map...", q.FluentIcon.GLOBE); self.change_map_btn.hide()
        s.header.addWidget(self.change_map_btn)
        self.map_label = label("", "muted"); s.body.addWidget(self.map_label)
        self.source = q.ComboBox(); self.source.addItems(["Game window", "Screenshot file/folder"])
        self.title_edit = q.LineEdit(); self.title_edit.setPlaceholderText("window title")
        self.start_btn = button("Start", q.FluentIcon.PLAY, primary=True, tip="Start capturing the game window")
        self.stop_btn = button("Stop", q.FluentIcon.PAUSE, tip="Stop capture (also stops farming)")
        self.markers = q.SwitchButton(); self.markers.setOnText("Markers on game"); self.markers.setOffText("Markers on game")
        self.markers.setToolTip(classic.overlay_chk.toolTip())
        s.body.addWidget(FlowRow([Field("Game window", self.source, 170), Field("Title", self.title_edit, 150),
                                  self.start_btn, self.stop_btn, self.markers]))
        self.profile = q.ComboBox()
        self.new_btn = button("New...", q.FluentIcon.ADD)
        self.save_btn = button("Save profile", q.FluentIcon.SAVE)
        self.calib_btn = button("Calibrate...", q.FluentIcon.ZOOM)
        self.wizard_btn = button("Monster Wizard...", q.FluentIcon.ROBOT, tip=classic.wizard_btn.toolTip())
        self.diag_btn = button("Diagnostics", q.FluentIcon.DEVELOPER_TOOLS)
        self.profile_field = Field("Profile", self.profile, 170)
        self.profile_row = FlowRow([self.profile_field, self.new_btn, self.save_btn, self.calib_btn,
                                    self.wizard_btn, self.diag_btn])
        s.body.addWidget(self.profile_row)
        st = QHBoxLayout(); st.setSpacing(T.SPACE_S)
        self.status_dot = Dot(); st.addWidget(self.status_dot)
        self.status = label("Stopped.", "muted", wrap=True); st.addWidget(self.status, 1)
        s.body.addLayout(st)
        lay.addWidget(s)

        # ---------------- status cards (read-only mirrors of the classic farming panel and status table)
        self.farm_card = Card("Farming", q.FluentIcon.SPEED_HIGH)
        self.farm_rows = {k: InfoRow(n) for k, n in (("State", "State"), ("Reason / pause", "Reason"),
                                                     ("Target", "Target"), ("Boundaries", "Edges"),
                                                     ("Stopped", "Last stop"))}
        for r in self.farm_rows.values():
            self.farm_card.body.addWidget(r)
        self.rec_card = Card("Recognition", q.FluentIcon.VIEW)
        self.rec_rows = {k: InfoRow(k) for k in ("Capture", "Foreground", "Character", "Monsters", "Minimap", "HP")}
        for r in self.rec_rows.values():
            self.rec_card.body.addWidget(r)
        self.cards = QBoxLayout(QBoxLayout.Direction.LeftToRight); self.cards.setSpacing(T.SPACE_L)
        self.cards.addWidget(self.farm_card, 1); self.cards.addWidget(self.rec_card, 1)
        lay.addLayout(self.cards)
        lay.addStretch(1)

        # ---------------- wiring: every action goes to the classic controller
        c = classic
        self.start_btn.clicked.connect(c.start); self.stop_btn.clicked.connect(c.stop)
        self.new_btn.clicked.connect(c.new_profile); self.save_btn.clicked.connect(c.save_profile)
        self.calib_btn.clicked.connect(c.calibrate); self.wizard_btn.clicked.connect(c.monster_wizard)
        self.diag_btn.clicked.connect(c.diagnostics)
        self.title_edit.setText(c.title_edit.text())
        self.title_edit.textEdited.connect(c.title_edit.setText)
        self.source.setCurrentIndex(c.source_box.currentIndex())
        self.source.currentIndexChanged.connect(self._source_changed)
        self.markers.setChecked(c.overlay_chk.isChecked())
        self.markers.checkedChanged.connect(self._markers_changed)
        self.profile.currentTextChanged.connect(self._profile_changed)
        self._profiles = None
        self.refresh()

    # ---------------------------------------------------------------- actions
    def _source_changed(self, i):
        self.c.source_box.setCurrentIndex(i)
        if i == 1 and not self.c.file_path:
            self.c.choose_file()                                       # same dialog as the classic window
            if not self.c.file_path:
                self.source.setCurrentIndex(0)

    def _markers_changed(self, on):
        self.c.overlay_chk.setChecked(on)                              # classic toggles the overlay (or refuses)
        if self.c.overlay_chk.isChecked() != on:
            self.markers.setChecked(self.c.overlay_chk.isChecked())

    def _profile_changed(self, name):
        if name and self._profiles is not None and name != self.c.profile.name:
            self.c.switch_profile(name)

    def set_map(self, text, on_change=None):
        self.map_label.setText(text)
        if on_change is not None:
            self.change_map_btn.show()
            self.change_map_btn.clicked.connect(on_change)
            for x in (self.profile_field, self.new_btn):          # the map IS the profile: only Change map switches
                self.profile_row.flow.removeWidget(x); x.hide()      # removed, not just hidden: no gap in the row

    # ---------------------------------------------------------------- refresh from the controller (UI thread)
    def refresh(self):
        c = self.c
        self.start_btn.setEnabled(c.start_btn.isEnabled()); self.stop_btn.setEnabled(c.stop_btn.isEnabled())
        self.calib_btn.setEnabled(c.calib_btn.isEnabled())
        names = [c.profile_box.itemText(i) for i in range(c.profile_box.count())]
        if names != self._profiles:
            self._profiles = None
            self.profile.clear(); self.profile.addItems(names); self._profiles = names
        if self.profile.currentText() != c.profile.name:
            self._profiles, keep = None, self._profiles
            self.profile.setCurrentText(c.profile.name); self._profiles = keep
        self.profile.setEnabled(c.profile_box.isEnabled())
        if self.markers.isChecked() != c.overlay_chk.isChecked():
            self.markers.blockSignals(True); self.markers.setChecked(c.overlay_chk.isChecked()); self.markers.blockSignals(False)
        running = c.worker is not None and c.worker.running
        self.status.setText(c.state_label.text())
        self.status_dot.set_color(T.SUCCESS if running else T.TEXT_FAINT)
        if not self.map_label.text():
            self.map_label.setText(f"Profile: {c.profile.name}")
        f = c.farm.labels
        for k, row in self.farm_rows.items():
            text = f[k].text()
            col = None
            if k == "State":
                col = T.STATE.get(text.split(" ")[0], T.TEXT_FAINT) if text != "-" else None
            elif k == "Stopped" and text not in ("-", ""):
                col = T.WARNING
            row.set(text.replace("\n", "  "), col)
        t = c.table
        rows = {t.verticalHeaderItem(i).text(): i for i in range(t.rowCount())}
        for k, row in self.rec_rows.items():
            i = rows.get(k)
            if i is None:
                continue
            val, stat, det = (t.item(i, j).text() if t.item(i, j) else "" for j in range(3))
            bg = t.item(i, 1).background().color().getRgb()[:3] if t.item(i, 1) else None
            col = T.SUCCESS if bg == GOOD_BG else T.DANGER if bg == BAD_BG else None
            row.set(" - ".join(x for x in (val, stat, det) if x) or "-", col)

    # ---------------------------------------------------------------- responsive layout
    def set_compact(self, compact):
        self.cards.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        m = T.SPACE_L if compact else T.SPACE_XL
        self.widget().layout().setContentsMargins(m, T.SPACE_L, m, m)
