"""Dashboard: what the bot is doing, whether everything is OK, and Start / Stop.

All actions go to the classic MainWindow (the controller) - the same methods with the same safety checks:
Start = connect to the game if needed (classic START), then START FARM in the chosen mode; Stop = STOP FARM.
Technical details live in the collapsed 'Advanced diagnostics' card."""
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from . import status as S
from .icons import icon
from . import theme as T
from .components import (TONE, ActionButton, AreaBar, Card, Collapsible, CompactTile, Dot, KeyValue, Notice, StatChip,
                         SwitchRow, TileGrid, button, danger_button, label, q)

MODES = (("Practice", "Practice (dry run): the bot shows what it WOULD do. No keys are pressed."),
         ("Walk only", "Walks between your farming edges towards monsters. No attacks."),
         ("Walk + attack", "Full farming: walks and attacks with your attack key."))
TILES = (("game", "monitor", "Game", "Is the MapleStory window found and in front?"),
         ("character", "user-round", "Character", "Is your character recognised on screen?"),
         ("monsters", "crosshair", "Monsters", "Monsters recognised around your character right now"),
         ("hp", "heart-pulse", "HP", "Your HP; the bot stops below the HP limit (no potions yet)"),
         ("map", "map-pin", "Map check", "Is the game on the map this setup belongs to? (read from the minimap title)"),
         ("area", "move-horizontal", "Farming area", "Your position between the LEFT and RIGHT farming edges"))


log = logging.getLogger("msbot.ui")
CONN_TIP = "Watch the game without farming - no keys are pressed. Needed for the calibrations; Start also connects."


class DashboardPage(q.ScrollArea):
    def __init__(self, classic, parent=None):
        super().__init__(parent)
        self.c = classic
        self.setWidgetResizable(True); self.enableTransparentBackground()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root = QWidget(); root.setObjectName("modernPage"); self.setWidget(root)
        self.lay = lay = QVBoxLayout(root); lay.setContentsMargins(T.PAGE_PAD, T.PAGE_PAD, T.PAGE_PAD, T.PAGE_PAD)
        lay.setSpacing(T.PAGE_GAP)

        # ---------------- header: page title + map | map calibration (lab), change map
        self.head_grid = QGridLayout(); self.head_grid.setHorizontalSpacing(T.SPACE_M); self.head_grid.setVerticalSpacing(T.SPACE_S)
        col = QVBoxLayout(); col.setSpacing(0)
        col.addWidget(label("Dashboard", "page"))
        self.map_label = label("", "muted"); col.addWidget(self.map_label)
        self.head_grid.addLayout(col, 0, 0); self.head_grid.setColumnStretch(0, 1)
        self.head_btns = QWidget(); head = QHBoxLayout(self.head_btns); head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(T.SPACE_S)
        self.map_title_btn = None
        if getattr(classic, "geometry_chk", None) is not None:              # Cosmic lab only (display only)
            self.map_title_btn = button("Calibrate map title...", "scan-search",
                                        "Lab, display only: teach the app a map's minimap title so its geometry can be shown")
            self.map_title_btn.clicked.connect(classic.calibrate_map_title)
            head.addWidget(self.map_title_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.change_map_btn = button("Change map", "map", "Stop the bot and choose another map"); self.change_map_btn.hide()
        head.addWidget(self.change_map_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.head_grid.addWidget(self.head_btns, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        lay.addLayout(self.head_grid)

        # ---------------- hero: status headline | mode + watching; Start / Stop / Emergency stop; F12 note
        hero = Card(pad=T.SPACE_L)
        hero.body.setSpacing(T.SPACE_M)
        self.hero_top = QGridLayout(); self.hero_top.setHorizontalSpacing(T.SPACE_L); self.hero_top.setVerticalSpacing(T.SPACE_S)
        st = QHBoxLayout(); st.setSpacing(T.SPACE_M)
        self.hero_dot = Dot(T.NEUTRAL, 12); st.addWidget(self.hero_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        tcol = QVBoxLayout(); tcol.setSpacing(0)
        self.headline = label("Ready", "headline"); tcol.addWidget(self.headline)
        self.detail = label("", "muted", wrap=True); tcol.addWidget(self.detail)
        st.addLayout(tcol, 1)
        self.status_box = QWidget(); self.status_box.setLayout(st)
        self.mode = q.ComboBox()
        for name, tip in MODES:
            self.mode.addItem(name)
        self.mode.setToolTip("How the bot plays:\n" + "\n".join(f"- {n}: {t}" for n, t in MODES))
        self.mode.setMinimumHeight(T.CONTROL_H); self.mode.setFixedWidth(170)
        self.watching = q.CheckBox("I'm watching the game")
        self.watching.setToolTip("Required for Walk only / Walk + attack: confirms you can stop the bot (F12) if "
                                 "something goes wrong.")
        opts = QHBoxLayout(); opts.setSpacing(T.SPACE_S)
        opts.addWidget(label("Mode", "caption")); opts.addWidget(self.mode); opts.addSpacing(T.SPACE_M); opts.addWidget(self.watching)
        self.opts_box = QWidget(); self.opts_box.setLayout(opts)
        self.hero_top.addWidget(self.status_box, 0, 0); self.hero_top.addWidget(self.opts_box, 0, 1, Qt.AlignmentFlag.AlignRight)
        self.hero_top.setColumnStretch(0, 1)
        hero.body.addLayout(self.hero_top)
        self.chips = {k: StatChip(ic, k, tip) for k, ic, tip in (
            ("Attacks", "zap", "Attack bursts sent this session"),
            ("Walks", "footprints", "Walk pulses started this session"),
            ("Turns", "repeat", "Turn taps this session"))}
        self.chip_row = QWidget(); cr = QHBoxLayout(self.chip_row); cr.setContentsMargins(0, 0, 0, 0); cr.setSpacing(T.SPACE_S)
        for ch in self.chips.values():
            cr.addWidget(ch)
        cr.addStretch(1); hero.body.addWidget(self.chip_row); self.chip_row.hide()
        self.acts = acts = QGridLayout(); acts.setHorizontalSpacing(T.SPACE_M); acts.setVerticalSpacing(T.SPACE_S)
        self.start_btn = ActionButton("Start", "play", T.SUCCESS, T.SUCCESS_HOVER,
                                      "Connect to the game (if needed) and start farming in the chosen mode")
        self.stop_btn = ActionButton("Stop", "square", T.DANGER, T.DANGER_HOVER, "Stop farming and release all keys")
        self.estop_btn = danger_button("Emergency stop (F12)", "octagon-x",
                                       "Stop everything now and release every key (same as F12 and the Farming page)")
        self.estop_btn.setMinimumHeight(T.ACTION_H)
        self.reset_estop_btn = button("Reset emergency stop", "rotate-ccw", "Allow the bot to start again")
        self.reset_estop_btn.setMinimumHeight(T.ACTION_H); self.reset_estop_btn.hide()
        # placed by _layout_for (one row, or two rows on a narrow page); Reset takes the emergency-stop place when latched
        hero.body.addLayout(acts)
        self.f12 = Notice("octagon-x", "Press F12 at any time to stop everything (emergency stop)", "warn")
        self.f12.setToolTip("F12 works even while the game is in front: all keys are released at once")
        hero.body.addWidget(self.f12)
        lay.addWidget(hero)
        self.hero = hero

        # ---------------- status tiles (compact)
        self.tiles = {k: CompactTile(ic, title, tip) for k, ic, title, tip in TILES}
        self.grid = TileGrid([self.tiles[k] for k, *_ in TILES]); lay.addWidget(self.grid)
        at = self.tiles["area"]; self.area_bar = AreaBar(); at.extra = self.area_bar   # same visual as Farming page
        at.body.insertWidget(3, self.area_bar)
        # the game connection on its own (watch only, no keys) - the same controller methods as Diagnostics' Connect
        self.conn_btn = button("Connect", "plug", CONN_TIP); self.conn_btn.setMinimumHeight(T.CONTROL_H - 4)
        self.conn_btn.clicked.connect(self._toggle_connection)

        # ---------------- display options (passive visualization)
        self.markers = q.SwitchButton(); self.markers.setOnText(""); self.markers.setOffText("")
        self.markers.setToolTip(classic.overlay_chk.toolTip())
        self.markers.indicator.setToolTip(classic.overlay_chk.toolTip())     # the knob itself explains too
        self.disp_box = QWidget(); self.disp = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.disp_box)
        self.disp.setContentsMargins(0, 0, 0, 0); self.disp.setSpacing(T.PAGE_GAP)
        self.disp.addWidget(SwitchRow("eye", "Detection overlay", "Boxes on monsters, your target and the farming edges, "
                                      "drawn on top of MapleStory", self.markers), 1)
        self.geometry = None                                                 # D49: Cosmic lab only, off by default
        if getattr(classic, "geometry_chk", None) is not None:
            self.geometry = q.SwitchButton(); self.geometry.setOnText(""); self.geometry.setOffText("")
            self.geometry.setToolTip(classic.geometry_chk.toolTip())
            self.geometry.setChecked(classic.geometry_chk.isChecked())
            self.geometry.checkedChanged.connect(classic.geometry_chk.setChecked)
            self.disp.addWidget(SwitchRow("map", "Show map geometry (lab)", "Static floors and ropes on the minimap - "
                                          "display only, shown only when the map is confirmed and the alignment is "
                                          "verified", self.geometry), 1)
        lay.addWidget(self.disp_box)
        self.advanced = Collapsible("Advanced diagnostics", "activity",
                                    "Technical details of the decision, input and recognition (for troubleshooting)")
        self.adv_rows = {}
        lay.addWidget(self.advanced)
        lay.addStretch(1)
        self._lay_key = None; self._layout_for(1200)
        # ---------------- wiring (all to the classic controller)
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.reset_estop_btn.clicked.connect(classic.farm.reset_estop)
        self.estop_btn.clicked.connect(lambda: classic.farm.estop.trigger("UI button"))    # = Farming page / F12
        self.mode.setCurrentIndex(classic.farm.mode.currentIndex())
        self.mode.currentIndexChanged.connect(classic.farm.mode.setCurrentIndex)
        self.watching.setChecked(classic.farm.watching.isChecked())
        self.watching.stateChanged.connect(lambda _: classic.farm.watching.setChecked(self.watching.isChecked()))
        self.markers.setChecked(classic.overlay_chk.isChecked())
        self.markers.checkedChanged.connect(self._markers_changed)
        self._map_state, self._map_t = None, -1e9
        self._waiting_start = 0
        self._owns_capture = False                                 # capture opened by this Dashboard session
        self._session_farmed = False                               # the farm loop has run in this session
        self.refresh()

    # ---------------------------------------------------------------- actions
    def start(self):
        """Classic START (capture) if not connected yet, then classic START FARM - same checks and dialogs."""
        c = self.c
        c.farm.mode.setCurrentIndex(self.mode.currentIndex()); c.farm.watching.setChecked(self.watching.isChecked())
        if c.worker is None or not c.worker.running:
            c.start()
            if c.worker is None or not c.worker.running:
                return False
            self._owns_capture = True                              # this session opened the capture: Stop closes it
            self._session_farmed = False
            self._waiting_start = 50                               # up to 5 s for the first picture
            QTimer.singleShot(100, self._start_farm_when_ready)
            return True
        c.farm.start_farm()
        return True

    def stop(self):
        """End the session: STOP FARM (keys released) and, if this Dashboard session opened the capture, stop it too -
        which hides the detection overlay and ends diagnostic recording. A capture started explicitly elsewhere (classic
        START, diagnostics) keeps running."""
        c = self.c
        c.farm.stop_farm("stopped by user (STOP FARM)")
        if self._owns_capture and c.worker is not None and c.worker.running:
            c.stop()
        self._owns_capture = False; self._waiting_start = 0; self._session_farmed = False
        self.refresh()

    def session_tick(self):
        """Every UI tick (any page): when the farm loop of this session stopped BY ITSELF (HP guard, emergency stop,
        map guard, Lie Detector ...), the session ends too - the capture this Dashboard opened stops, which hides the
        overlay and ends diagnostic recording. The stop reason stays visible. A capture started elsewhere keeps running."""
        c = self.c
        capturing = c.worker is not None and c.worker.running
        farming = c.farm.loop is not None and c.farm.loop.snapshot().running
        if farming:
            self._session_farmed = True
        elif self._session_farmed and self._owns_capture and capturing and not self._waiting_start:
            snap = c.farm.loop.snapshot() if c.farm.loop is not None else None
            log.info("session ended after an automatic stop (%s): stopping the capture this session opened",
                     snap.stopped_reason if snap is not None else "?")
            c.stop()
            self._owns_capture = False; self._session_farmed = False
        elif not capturing:
            self._owns_capture = self._owns_capture and self._waiting_start > 0

    def _start_farm_when_ready(self):
        c = self.c
        if c.worker is not None and c.worker.running and c.worker.latest() is not None:
            self._waiting_start = 0; c.farm.start_farm(); self.refresh(); return
        self._waiting_start -= 1
        if self._waiting_start > 0:
            QTimer.singleShot(100, self._start_farm_when_ready)

    def _toggle_connection(self):
        """Connect / Disconnect = classic START / STOP of the capture (as on Diagnostics); never while farming."""
        c = self.c
        if c.farm.loop is not None and c.farm.loop.snapshot().running:
            return
        if c.worker is not None and c.worker.running:
            c.stop(); self._owns_capture = False
        else:
            c.start()
        self.refresh()

    def _markers_changed(self, on):
        self.c.overlay_chk.setChecked(on)
        if self.c.overlay_chk.isChecked() != on:
            self.markers.setChecked(self.c.overlay_chk.isChecked())

    def set_map(self, text, on_change=None):
        self.map_label.setText(text)
        if on_change is not None:
            self.change_map_btn.show(); self.change_map_btn.clicked.connect(on_change)

    # ---------------------------------------------------------------- refresh (UI thread)
    def _map(self, image):
        f = self.c.farm
        exp = f.expected_map()
        if image is None:
            return ("off", exp.name if exp else None, None)
        if f.clock() - self._map_t >= 2.0 or self._map_state is None:
            st, shown = f.map_status(image)
            self._map_state = (st, exp.name if exp else None, shown.name if shown else None)
            self._map_t = f.clock()
        return self._map_state

    def view(self):
        c = self.c; f = c.farm
        w = c.worker; r = w.latest() if w is not None else None
        capturing = w is not None and w.running
        snap = f.loop.snapshot() if f.loop is not None else None
        table = []
        t = c.table
        for i in range(t.rowCount()):
            cells = [t.item(i, j).text() if t.item(i, j) else "" for j in range(3)]
            if any(cells):
                table.append((t.verticalHeaderItem(i).text(), *cells))
        labels = {k: v.text() for k, v in f.labels.items()}
        return S.build(capturing, r.obs if r is not None else None, snap, f.cfg,
                       self._map(r.image if capturing and r is not None else None),
                       f.estop.reason if f.estop.latched else "", labels, table)

    def refresh(self):
        v = self.view()
        col = TONE.get(v.tone, T.NEUTRAL)
        self.hero_dot.set_color(col)
        if self.headline.text() != v.headline:
            self.headline.setText(v.headline)
        self.headline.setStyleSheet(f"color: {col if v.tone in ('ok', 'warn', 'bad') else T.TEXT};")
        if self.detail.text() != v.detail:
            self.detail.setText(v.detail)
        self.start_btn.setEnabled(not v.farming and not v.estop)
        capturing = self.c.worker is not None and self.c.worker.running
        self.stop_btn.setEnabled(v.farming or (self._owns_capture and capturing))   # the session can always be ended
        self.mode.setEnabled(not v.farming)
        txt = "  Disconnect" if capturing else "  Connect"
        if self.conn_btn.text().strip() != txt.strip():
            self.conn_btn.setText(txt.strip())
            self.conn_btn.setIcon(icon("unplug" if capturing else "plug", T.TEXT, T.ICON_S, disabled=T.TEXT_FAINT))
        self.conn_btn.setEnabled(not v.farming)
        self.conn_btn.setToolTip("Stop farming first" if v.farming else
                                 "Stop watching the game" if capturing else CONN_TIP)
        self.reset_estop_btn.setVisible(bool(v.estop)); self.estop_btn.setVisible(not v.estop)   # latched: Reset in its place
        self.chip_row.setVisible(bool(v.stats))
        for k, val in v.stats:
            self.chips[k].set(val)
        for tile in v.tiles:
            self.tiles[tile.key].set(tile)
        cfg = self.c.farm.cfg; r = self.c.worker.latest() if self.c.worker is not None else None
        mk = r.obs.marker if r is not None and self.c.worker.running else None
        self.area_bar.set(cfg.left_bound, cfg.right_bound, mk[0] if mk else None)
        if self.markers.isChecked() != self.c.overlay_chk.isChecked():
            self.markers.blockSignals(True); self.markers.setChecked(self.c.overlay_chk.isChecked()); self.markers.blockSignals(False)
        if self.mode.currentIndex() != self.c.farm.mode.currentIndex() and not v.farming:
            self.mode.blockSignals(True); self.mode.setCurrentIndex(self.c.farm.mode.currentIndex()); self.mode.blockSignals(False)
        if self.advanced.content.isVisible():
            for name, text in v.advanced:
                row = self.adv_rows.get(name)
                if row is None:
                    row = self.adv_rows[name] = KeyValue(name); self.advanced.body.addWidget(row)
                if row.value.text() != text:
                    row.value.setText(text)
        if not self.map_label.text():
            self.map_label.setText(f"Setup: {self.c.profile.name}")
        return v

    # ---------------------------------------------------------------- responsive
    def set_compact(self, compact):
        """Window-level compact (sidebar rail); the Dashboard itself follows its own width (_layout_for)."""
        self._lay_key = None; self._layout_for(self.viewport().width() if not compact else min(self.viewport().width(), 620))

    def resizeEvent(self, e):
        super().resizeEvent(e); self._layout_for(self.viewport().width())

    def _layout_for(self, w):
        """Responsive layout by the page width: < 900 px two tile columns; < 640 px options, header buttons and the
        emergency stop on their own rows, display options stacked. Only placement changes - never the controls."""
        narrow, tight = w < 900, w < 640
        if (narrow, tight) == self._lay_key:
            return
        self._lay_key = (narrow, tight)
        self.grid.set_columns(2 if narrow else 3)
        m = T.SPACE_M + 2 if narrow else T.PAGE_PAD
        self.lay.setContentsMargins(m, m, m, m)
        self.mode.setFixedWidth(150 if tight else 170)
        self.hero_top.removeWidget(self.opts_box)
        if tight:
            self.hero_top.addWidget(self.opts_box, 1, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self.hero_top.addWidget(self.opts_box, 0, 1, Qt.AlignmentFlag.AlignRight)
        self.head_grid.removeWidget(self.head_btns)
        if tight:
            self.head_grid.addWidget(self.head_btns, 1, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self.head_grid.addWidget(self.head_btns, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        for b in (self.start_btn, self.stop_btn, self.estop_btn, self.reset_estop_btn):
            self.acts.removeWidget(b)
        self.acts.addWidget(self.start_btn, 0, 0); self.acts.addWidget(self.stop_btn, 0, 1)
        if tight:
            self.acts.addWidget(self.estop_btn, 1, 0, 1, 2); self.acts.addWidget(self.reset_estop_btn, 1, 0, 1, 2)
        else:
            self.acts.addWidget(self.estop_btn, 0, 2); self.acts.addWidget(self.reset_estop_btn, 0, 2)
        for i in range(3):
            self.acts.setColumnStretch(i, 1 if (i < 2 or not tight) else 0)
        self.disp.setDirection(QBoxLayout.Direction.TopToBottom if tight else QBoxLayout.Direction.LeftToRight)
        gt = self.tiles["game"]; gt.side.removeWidget(self.conn_btn); gt.body.removeWidget(self.conn_btn)
        if tight:                                                  # narrow: under the text, not beside it
            gt.body.insertWidget(3, self.conn_btn, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            gt.side.addWidget(self.conn_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)