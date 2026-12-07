"""Calibration dialog (developer window). Works on a FROZEN frame (grabbed from the running capture or opened from a
file), so the user can select precisely. Every action edits a copy of the profile; OK returns it, Cancel discards it.

The logic lives in msbot.calibration_flow.CalibrationFlow (shared with the React screen); this dialog only shows it:
the frame and selection (ImageView), the target and monster boxes, the settings widgets, the templates and the
result box."""
import cv2
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..calibration_flow import (ADD_PROMPT, METHODS, MINIMAP_MODES, NAME_PROMPT, SPINS, TARGETS, TIP,  # noqa: F401
                                CalibrationFlow, short_name)
from .widgets import ImageView, to_qimage

_short = short_name


def _fwd(name):
    """A dialog attribute that IS the flow's attribute (tests and subclasses keep using the dialog's names)."""
    return property(lambda self: getattr(self.flow, name), lambda self, v: setattr(self.flow, name, v))


class CalibrationDialog(QDialog):
    profile, frame, grab_frame = _fwd("profile"), _fwd("frame"), _fwd("grab_frame")
    _sel, _point, _last_monster_top, _undo = _fwd("sel"), _fwd("point"), _fwd("last_monster_top"), _fwd("undo_stack")
    confirm, ask_name, live_frames = _fwd("confirm"), _fwd("ask_name"), _fwd("live_frames")   # replaceable in tests

    def __init__(self, profile, frame, grab_frame=None, parent=None):
        """frame: BGR ndarray to calibrate on; grab_frame: optional callable returning a newer frame (or None)."""
        super().__init__(parent)
        self.flow = CalibrationFlow(profile, frame, grab_frame)
        self.setWindowTitle(f"Calibration - profile '{profile.name}'")
        self.resize(1300, 860)
        self.confirm = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes
        self.warn = lambda text: QMessageBox.warning(self, "Calibration", text)      # replaceable in tests
        self.ask_name = self._ask_name                                                 # replaceable in tests

        self.view = ImageView(selectable=True)
        self.view.set_image(frame)
        self.view.rect_selected.connect(self._on_rect)
        self.view.point_clicked.connect(self._on_point)

        side = QVBoxLayout()
        top = QHBoxLayout()
        self.grab_btn = QPushButton("Grab new frame"); self.grab_btn.clicked.connect(self.grab_new)
        self.grab_btn.setEnabled(grab_frame is not None)
        top.addWidget(self.grab_btn)
        tip = QLabel(TIP); tip.setWordWrap(True)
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
        self.sel_label = QLabel(self.flow.sel_text); self.sel_label.setWordWrap(True); gl.addWidget(self.sel_label)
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
        self.method = QComboBox(); [self.method.addItem(t, k) for k, t in METHODS]
        f.addRow("Character method", self.method)
        self.char_thr = _dspin(*SPINS["char_threshold"]); f.addRow("Character threshold", self.char_thr)
        self.mon_thr = _dspin(*SPINS["monster_threshold"]); f.addRow("Selected monster threshold", self.mon_thr)
        self.interval = _dspin(*SPINS["interval"]); f.addRow("Monster matching interval (s)", self.interval)
        self.mm_mode = QComboBox(); [self.mm_mode.addItem(t, k) for k, t in MINIMAP_MODES]
        f.addRow("Minimap mode", self.mm_mode)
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
        self._show_settings()
        self.monster_box.currentIndexChanged.connect(self._load_monster_thr)

    # ------------------------------------------------------------------ flow <-> widgets
    def _to_flow(self):
        """The widgets' choices into the flow (before any action)."""
        fl = self.flow
        fl.target = self.target.currentData()
        fl.monster = self.monster_box.currentText() or None
        fl.settings.update(method=self.method.currentData(), char_threshold=self.char_thr.value(),
                           monster_threshold=self.mon_thr.value(), interval=self.interval.value(),
                           minimap_mode=self.mm_mode.currentData())

    def _show_settings(self):
        """The flow's settings, monsters and templates into the widgets (where the flow reloaded them)."""
        fl, s = self.flow, self.flow.settings
        self.method.setCurrentIndex(self.method.findData(s["method"]))
        self.char_thr.setValue(s["char_threshold"])
        self.interval.setValue(s["interval"])
        self.mm_mode.setCurrentIndex(self.mm_mode.findData(s["minimap_mode"]))
        self.monster_box.blockSignals(True); self.monster_box.clear()
        self.monster_box.addItems([m.name for m in fl.profile.monsters])
        if fl.monster:
            self.monster_box.setCurrentText(fl.monster)
        self.monster_box.blockSignals(False)
        self._show_monster_thr(); self._refresh_previews()

    def _show_monster_thr(self):
        m = self.flow.selected_monster()
        self.mon_thr.setEnabled(m is not None)
        if m:
            self.mon_thr.setValue(self.flow.settings["monster_threshold"])
        self.feet_info.setText(self.flow.feet_text())

    def _done(self, said):
        """After a flow action: the reloaded widgets, the selection label, Undo, and the message (if any)."""
        if self.flow.reloaded:
            self._show_settings()
        self.sel_label.setText(self.flow.sel_text)
        self.undo_btn.setEnabled(bool(self.flow.undo_stack))
        if said is not None:
            self._say(said.text, said.error)

    def _load_settings(self):
        self.flow.reload(); self._show_settings()

    def _load_monster_thr(self, *_):
        self.flow.select_monster(self.monster_box.currentText()); self._show_monster_thr()

    def _refresh_previews(self):
        while self.prev_grid.count():
            w = self.prev_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (k, img) in enumerate(self.flow.templates()):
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
        self.flow.select_rect(x1, y1, x2, y2)
        self.sel_label.setText(self.flow.sel_text)

    def _on_point(self, x, y):
        self.flow.select_point(x, y)
        self.view.set_selection(None)
        self.sel_label.setText(self.flow.sel_text)

    def grab_new(self):
        said = self.flow.grab_new()
        if said is None:
            self.view.set_image(self.flow.view)
        self._done(said)

    def add_monster(self, name=None):
        if not name:
            name, ok = QInputDialog.getText(self, "Add monster", ADD_PROMPT)
            if not ok:
                return
        self._to_flow(); self._done(self.flow.add_monster(name))

    def remove_monster(self):
        self._to_flow(); self._done(self.flow.remove_monster())

    def apply(self):
        self._to_flow()
        said = self.flow.apply(self.target.currentData())
        if self.flow.reloaded:                            # applied: the selection is cleared (one selection is
            self.view.set_selection(None)                 # never applied to two targets)
        self._done(said)

    def undo(self):
        self._to_flow(); self._done(self.flow.undo())

    def _clear_selection(self):
        self.flow.clear_selection()
        self.view.set_selection(None); self.sel_label.setText(self.flow.sel_text)

    def _ask_name(self, default):
        name, ok = QInputDialog.getText(self, "Monster name", NAME_PROMPT, text=default)
        return name.strip() if ok else None

    def _apply(self, key):
        self._to_flow()
        return self.flow._apply(key)

    def fix_minimap(self):
        self._to_flow()
        said = self.flow.fix_minimap()
        if not said.error:
            self.view.set_selection(self.flow.marked)
        self._done(said)

    def mirror_left(self):
        self._to_flow(); self._done(self.flow.mirror_left())

    def _collect_settings(self):
        self._to_flow()
        return self.flow.collect()

    def test(self):
        self._to_flow()
        said = self.flow.test()
        if not said.error:
            self.view.set_image(self.flow.view)       # display only; templates are always cut from the raw frame
        self._done(said)

    def result_profile(self):
        return self._collect_settings()


def _dspin(lo, hi, step, dec):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec)
    return s


def _pixmap(bgr):
    from PySide6.QtGui import QPixmap
    return QPixmap.fromImage(to_qimage(bgr))
