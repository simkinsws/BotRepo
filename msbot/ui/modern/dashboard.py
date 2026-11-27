"""Dashboard: what the bot is doing, whether everything is OK, and Start / Stop.

All actions go to the classic MainWindow (the controller) - the same methods with the same safety checks:
Start = connect to the game if needed (classic START), then START FARM in the chosen mode; Stop = STOP FARM.
Technical details live in the collapsed 'Advanced diagnostics' card."""
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from . import status as S
from .icons import icon
from . import theme as T
from .components import (TONE, ActionButton, AreaBar, Card, Collapsible, Dot, KeyValue, Notice, StatChip,
                         StatusTile, TileGrid, button, icon_label, label, q)

MODES = (("Practice", "Practice (dry run): the bot shows what it WOULD do. No keys are pressed."),
         ("Walk only", "Walks between your farming edges towards monsters. No attacks."),
         ("Walk + attack", "Full farming: walks and attacks with your attack key."))
TILES = (("game", "monitor", "Game", "Is the MapleStory window found and in front?"),
         ("character", "user-round", "Character", "Is your character recognised on screen?"),
         ("monsters", "crosshair", "Monsters", "Monsters recognised around your character right now"),
         ("hp", "heart-pulse", "HP", "Your HP; the bot stops below the HP limit (no potions yet)"),
         ("map", "map-pin", "Map", "Is the game on the map this setup belongs to? (read from the minimap title)"),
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
        self.lay = lay = QVBoxLayout(root); lay.setContentsMargins(T.SPACE_XL, T.SPACE_XL, T.SPACE_XL, T.SPACE_XL)
        lay.setSpacing(T.SPACE_L)

        # ---------------- header: page title, map, change map
        head = QHBoxLayout(); head.setSpacing(T.SPACE_M)
        col = QVBoxLayout(); col.setSpacing(2)
        col.addWidget(label("Dashboard", "page"))
        self.map_label = label("", "muted"); col.addWidget(self.map_label)
        head.addLayout(col, 1)
        self.change_map_btn = button("Change map", "map", "Stop the bot and choose another map"); self.change_map_btn.hide()
        head.addWidget(self.change_map_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        # ---------------- hero: status headline + primary controls
        hero = Card(pad=T.SPACE_L + 2)
        top = QHBoxLayout(); top.setSpacing(T.SPACE_M)
        self.hero_dot = Dot(T.NEUTRAL, 12); top.addWidget(self.hero_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        tcol = QVBoxLayout(); tcol.setSpacing(2)
        self.headline = label("Ready", "headline"); tcol.addWidget(self.headline)
        self.detail = label("", "muted", wrap=True); tcol.addWidget(self.detail)
        top.addLayout(tcol, 1)
        hero.body.addLayout(top)
        self.chips = {k: StatChip(ic, k, tip) for k, ic, tip in (
            ("Attacks", "zap", "Attack bursts sent this session"),
            ("Walks", "footprints", "Walk pulses started this session"),
            ("Turns", "repeat", "Turn taps this session"))}
        self.chip_row = QWidget(); cr = QHBoxLayout(self.chip_row); cr.setContentsMargins(0, 0, 0, 0); cr.setSpacing(T.SPACE_S)
        for ch in self.chips.values():
            cr.addWidget(ch)
        cr.addStretch(1); hero.body.addWidget(self.chip_row); self.chip_row.hide()
        opts = QHBoxLayout(); opts.setSpacing(T.SPACE_M)
        self.mode = q.ComboBox()
        for name, tip in MODES:
            self.mode.addItem(name)
        self.mode.setToolTip("How the bot plays:\n" + "\n".join(f"- {n}: {t}" for n, t in MODES))
        self.mode.setMinimumHeight(T.CONTROL_H); self.mode.setFixedWidth(220)
        mcol = QHBoxLayout(); mcol.setSpacing(T.SPACE_S)
        mcol.addWidget(label("Mode", "caption")); mcol.addWidget(self.mode, 1); mcol.addStretch(0)
        opts.addLayout(mcol); opts.addStretch(1)
        self.watching = q.CheckBox("I'm watching the game")
        self.watching.setToolTip("Required for Walk only / Walk + attack: confirms you can stop the bot (F12) if "
                                 "something goes wrong.")
        opts.addWidget(self.watching)
        hero.body.addLayout(opts)
        acts = QHBoxLayout(); acts.setSpacing(T.SPACE_M)
        self.start_btn = ActionButton("Start", "play", T.SUCCESS, T.SUCCESS_HOVER,
                                      "Connect to the game (if needed) and start farming in the chosen mode")
        self.stop_btn = ActionButton("Stop", "square", T.DANGER, T.DANGER_HOVER, "Stop farming and release all keys")
        acts.addWidget(self.start_btn, 1); acts.addWidget(self.stop_btn, 1)
        hero.body.addLayout(acts)
        foot = QHBoxLayout(); foot.setSpacing(T.SPACE_S)
        self.f12 = Notice("octagon-x", "Press F12 at any time to stop everything (emergency stop)", "warn")
        self.f12.setToolTip("F12 works even while the game is in front: all keys are released at once")
        foot.addWidget(self.f12, 1)
        self.reset_estop_btn = button("Reset emergency stop", "rotate-ccw", "Allow the bot to start again")
        self.reset_estop_btn.hide(); foot.addWidget(self.reset_estop_btn)
        hero.body.addLayout(foot)
        lay.addWidget(hero)
        self.hero = hero

        # ---------------- status tiles
        lay.addWidget(label("STATUS", "overline"))
        self.tiles = {k: StatusTile(ic, title, tip) for k, ic, title, tip in TILES}
        self.grid = TileGrid([self.tiles[k] for k, *_ in TILES]); lay.addWidget(self.grid)
        at = self.tiles["area"]; self.area_bar = AreaBar(); at.extra = self.area_bar   # same visual as Farming page
        at.layout().insertWidget(3, self.area_bar)
        # the game connection on its own (watch only, no keys) - the same controller methods as Diagnostics' Connect
        self.conn_btn = button("Connect", "plug", CONN_TIP)
        self.conn_btn.clicked.connect(self._toggle_connection)
        self.tiles["game"].layout().insertWidget(3, self.conn_btn, 0, Qt.AlignmentFlag.AlignLeft)

        # ---------------- display + advanced
        disp = Card()
        row = QHBoxLayout(); row.setSpacing(T.SPACE_M)
        row.addWidget(icon_label("eye", T.TEXT_MUTED, T.ICON_M))
        dcol = QVBoxLayout(); dcol.setSpacing(0)
        dcol.addWidget(label("Show detection overlay", "title"))
        dcol.addWidget(label("Boxes on monsters, your target and the farming edges, drawn on top of MapleStory",
                             "caption", wrap=True))
        row.addLayout(dcol, 1)
        self.markers = q.SwitchButton(); self.markers.setOnText(""); self.markers.setOffText("")
        self.markers.setToolTip(classic.overlay_chk.toolTip())
        self.markers.indicator.setToolTip(classic.overlay_chk.toolTip())     # the knob itself explains too
        row.addWidget(self.markers)
        disp.body.addLayout(row)
        self.geometry = None                                                 # D49: Cosmic lab only, off by default
        if getattr(classic, "geometry_chk", None) is not None:
            grow = QHBoxLayout(); grow.setSpacing(T.SPACE_M)
            grow.addWidget(icon_label("map", T.TEXT_MUTED, T.ICON_M))
            gcol = QVBoxLayout(); gcol.setSpacing(0)
            gcol.addWidget(label("Show map geometry (lab)", "title"))
            gcol.addWidget(label("Static floors and ropes on the minimap - display only, shown only when the map is "
                                 "confirmed and the alignment is verified", "caption", wrap=True))
            grow.addLayout(gcol, 1)
            self.geometry = q.SwitchButton(); self.geometry.setOnText(""); self.geometry.setOffText("")
            self.geometry.setToolTip(classic.geometry_chk.toolTip())
            self.geometry.setChecked(classic.geometry_chk.isChecked())
            self.geometry.checkedChanged.connect(classic.geometry_chk.setChecked)
            grow.addWidget(self.geometry); disp.body.addLayout(grow)
            self.map_title_btn = button("Calibrate map title...", "scan-search",
                                        "Lab, display only: teach the app a map's minimap title so its geometry can be shown")
            self.map_title_btn.clicked.connect(classic.calibrate_map_title)
            trow = QHBoxLayout(); trow.addStretch(1); trow.addWidget(self.map_title_btn); disp.body.addLayout(trow)
        lay.addWidget(disp)
        self.advanced = Collapsible("Advanced diagnostics", "activity",
                                    "Technical details of the decision, input and recognition (for troubleshooting)")
        self.adv_rows = {}
        lay.addWidget(self.advanced)
        lay.addStretch(1)

        # ---------------- wiring (all to the classic controller)
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.reset_estop_btn.clicked.connect(classic.farm.reset_estop)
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
        self.reset_estop_btn.setVisible(bool(v.estop))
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
        self.grid.set_columns(2 if compact else 3)
        self.mode.setFixedWidth(160 if compact else 220)          # 550 px: mode + "I'm watching" fit on one line
        m = T.SPACE_L if compact else T.SPACE_XL
        self.lay.setContentsMargins(m, m, m, m)
