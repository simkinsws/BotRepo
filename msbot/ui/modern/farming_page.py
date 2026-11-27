"""Farming page: farming area (edges), combat settings and the emergency stop.

Same widgets / methods as the classic farming panel: setting an edge saves at once; clearing edges or changing the
combat values needs 'Save farm settings' (exactly as before)."""
from PySide6.QtWidgets import QHBoxLayout

from . import theme as T
from .components import ActionButton, AreaBar, Card, FlowButtons, button, danger_button, label, q, spin_box
from .pages import Page, field_row


class FarmingPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Farming", "Where the bot farms and how it fights. Mode and 'I'm watching' are on the "
                         "Dashboard, next to Start.", parent)
        self.c = c = classic; f = c.farm
        # ---------------- farming area
        area = Card("Farming area", "move-horizontal")
        self.edges = label("", "title", wrap=True); area.body.addWidget(self.edges)
        self.bar = AreaBar(); self.bar.setToolTip("Your farming platform between the LEFT and RIGHT edges; the dot is you")
        area.body.addWidget(self.bar)
        self.where = label("", "caption", wrap=True); area.body.addWidget(self.where)
        self.saved = label("", "caption"); area.body.addWidget(self.saved)
        self.left_btn = button("Set left edge here", "arrow-left-to-line",
                               "Stand at the LEFT end of your farming platform in the game, then press (saved at once)")
        self.right_btn = button("Set right edge here", "arrow-right-to-line",
                                "Stand at the RIGHT end of your farming platform in the game, then press (saved at once)")
        self.clear_btn = danger_button("Clear edges", "eraser",
                                       "Remove both edges. Not saved until you press Save farm settings.")
        area.body.addWidget(FlowButtons([self.left_btn, self.right_btn, self.clear_btn]))
        self.lay.addWidget(area)
        # ---------------- combat
        combat = Card("Combat", "swords")
        self.key = q.ComboBox()
        for i in range(f.attack_key.count()):
            self.key.addItem(f.attack_key.itemText(i))
        self.range = spin_box(f.range.minimum(), f.range.maximum())
        self.tol = spin_box(f.tol.minimum(), f.tol.maximum())
        combat.body.addWidget(field_row("Attack key", self.key, "Your attack key in MapleStory - the bot presses it",
                                        help="Must be the key you attack with in the game."))
        combat.body.addWidget(field_row("Attack range (px)", self.range,
                                        "How close (screen pixels) a monster must be before the bot attacks",
                                        help="How close a monster must be before the bot swings. Larger = attacks from "
                                             "farther away (and may miss)."))
        combat.body.addWidget(field_row("Platform tolerance (px)", self.tol,
                                        "How much higher or lower a monster may stand and still count as on your platform",
                                        help="How much higher or lower a monster may stand and still count as on your "
                                             "platform. Larger = also targets monsters on slopes."))
        r = QHBoxLayout(); r.addStretch(1)
        self.save_note = label("", "caption"); r.addWidget(self.save_note)
        self.save_btn = button("Save farm settings", "save", "Save edges, attack key, range and tolerance for this map",
                               primary=True)
        r.addWidget(self.save_btn); combat.body.addLayout(r)
        self.lay.addWidget(combat)
        # ---------------- emergency stop
        es = Card("Emergency stop", "octagon-x")
        self.estop_state = label("", "title"); es.body.addWidget(self.estop_state)
        es.body.addWidget(label("Stops farming and releases every key at once. F12 does the same from anywhere.",
                                "caption", wrap=True))
        r = QHBoxLayout(); r.setSpacing(T.SPACE_S)
        self.estop_btn = ActionButton("Emergency stop", "octagon-x", T.DANGER, T.DANGER_HOVER,
                                      "Stop everything now (same as F12)")
        self.estop_btn.setMinimumHeight(T.CONTROL_H + 6)
        self.reset_btn = button("Reset", "rotate-ccw", "Allow the bot to start again after an emergency stop")
        r.addWidget(self.estop_btn, 1); r.addWidget(self.reset_btn); es.body.addLayout(r)
        self.lay.addWidget(es)
        self.finish()
        # ---------------- wiring (classic widgets / methods)
        self.left_btn.clicked.connect(lambda: f.set_bound("left"))
        self.right_btn.clicked.connect(lambda: f.set_bound("right"))
        self.clear_btn.clicked.connect(f.clear_bounds)
        self.key.currentIndexChanged.connect(f.attack_key.setCurrentIndex)
        self.range.valueChanged.connect(f.range.setValue)
        self.tol.valueChanged.connect(f.tol.setValue)
        self.save_btn.clicked.connect(self._save)
        self.estop_btn.clicked.connect(lambda: f.estop.trigger("UI button"))
        self.reset_btn.clicked.connect(f.reset_estop)
        self.refresh()

    def _save(self):
        ok = self.c.farm.save()
        self.save_note.setText("Saved" if ok else "Not saved")
        return ok

    def refresh(self):
        f = self.c.farm; cfg = f.cfg
        for mine, theirs in ((self.key, f.attack_key), (self.range, f.range), (self.tol, f.tol)):
            if mine.hasFocus():
                continue
            mine.blockSignals(True)
            if mine is self.key:
                mine.setCurrentIndex(theirs.currentIndex())
            else:
                mine.setValue(theirs.value())
            mine.blockSignals(False)
        fmt = lambda v: "not set" if v is None else f"{v:.1f}"
        self.edges.setText(f"Left edge {fmt(cfg.left_bound)}   ·   Right edge {fmt(cfg.right_bound)}")
        o = f._obs() if self.c.worker is not None else None
        x = o.marker[0] if o is not None and o.marker is not None else None
        self.bar.set(cfg.left_bound, cfg.right_bound, x)
        if cfg.left_bound is None or cfg.right_bound is None:
            self.where.setText("Stand at each end of your platform in the game and set the LEFT and RIGHT edges.")
        elif x is None:
            self.where.setText("Your position (the dot) shows while the bot is connected to the game.")
        else:
            self.where.setText("You are inside the farming area." if self.bar.inside() else
                               "You are OUTSIDE the farming area - the bot walks back in first.")
            self.where.setStyleSheet(f"color: {T.SUCCESS if self.bar.inside() else T.WARNING};")
        saved = f._bounds_key(cfg) == f._saved_bounds
        none = cfg.left_bound is None and cfg.right_bound is None
        # one message that matches the edges shown above: nothing to confirm when no edge is set and nothing changed
        self.saved.setVisible(not (saved and none))
        self.saved.setText(("Edges saved" if saved else "Edges changed - press Save farm settings to keep them") if not none
                           else "Edges cleared - press Save farm settings to keep this")
        self.saved.setStyleSheet(f"color: {T.SUCCESS if saved else T.WARNING};")
        latched = f.estop.latched
        self.estop_state.setText(f"ACTIVE - {f.estop.reason}" if latched else "Not active")
        self.estop_state.setStyleSheet(f"color: {T.DANGER if latched else T.TEXT};")
        self.reset_btn.setEnabled(latched)
