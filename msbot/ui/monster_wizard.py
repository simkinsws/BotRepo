"""Monster Wizard dialog (semi-automatic 'fight to calibrate'), five plain steps for a non-technical user:
  1. box ONE monster near your character, type its name
  2. record ~45 s while YOU fight that monster type (the bot sends no input)
  3. the app analyses the recording (msbot.calib.fight)
  4. the user checks screenshots from the part of the recording that was NOT used to choose: are the boxes on the
     monster? yes / show another; optionally add a second/third pose
  5. result: saved only when the checks pass (quality, feet) - otherwise the reasons and the fallbacks
The steps live in msbot.monster_flow.MonsterWizardFlow (shared with the React screen); this dialog only shows them.
Nothing here touches farming, movement or attack logic."""
import time

import cv2
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..monster_flow import RECORD_S, SAMPLE_S, MonsterWizardFlow, grid as _grid  # noqa: F401
from .widgets import ImageView, to_qimage


def _pix(bgr, max_w=720):
    if bgr is None:
        return QPixmap()
    if bgr.shape[1] > max_w:
        bgr = cv2.resize(bgr, (max_w, int(bgr.shape[0] * max_w / bgr.shape[1])))
    return QPixmap.fromImage(to_qimage(bgr))


def _fwd(name):
    """A dialog attribute that IS the flow's attribute (tests and subclasses keep using the dialog's names)."""
    return property(lambda self: getattr(self.flow, name), lambda self, v: setattr(self.flow, name, v))


class MonsterWizard(QDialog):
    profile, latest, clock, result_profile = _fwd("profile"), _fwd("latest"), _fwd("clock"), _fwd("result_profile")
    box, frame, frame_obs, samples = _fwd("box"), _fwd("frame"), _fwd("frame_obs"), _fwd("samples")
    _rec_t0, _last_fid, _thread, _prog, _error = (_fwd("rec_t0"), _fwd("last_fid"), _fwd("thread"), _fwd("prog"),
                                                  _fwd("error"))
    cal, props, k, chosen, _adding = _fwd("cal"), _fwd("props"), _fwd("k"), _fwd("chosen"), _fwd("adding")
    _current, _ok, confirm = _fwd("current"), _fwd("ok"), _fwd("confirm")

    def __init__(self, profile, latest, parent=None, clock=time.monotonic):
        """latest(): newest capture result with .image (BGR) and .obs (Observation), or None."""
        super().__init__(parent)
        self.flow = MonsterWizardFlow(profile, latest, clock)
        self.setWindowTitle("Monster Wizard - teach the bot a monster")
        self.resize(780, 720)
        self._shown_review = self._shown_result = None
        self.confirm = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes
        self.warn = lambda text: QMessageBox.warning(self, "Monster Wizard", text)

        self.pages = QStackedWidget()
        lay = QVBoxLayout(self); lay.addWidget(self.pages)
        self._page_select(); self._page_record(); self._page_analyse(); self._page_review(); self._page_result()
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick); self.timer.start(int(SAMPLE_S * 1000))

    # ------------------------------------------------------------------ pages
    def _page_select(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(self._title("Step 1 of 4 - Choose the monster"))
        v.addWidget(self._text("Stand next to the monsters you want to farm. Press <b>Take picture</b>, then drag a box "
                               "around <b>one whole monster</b> standing close to your character, and type its name."))
        self.view = ImageView(selectable=True); self.view.rect_selected.connect(self._on_box)
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        b = QPushButton("Take picture"); b.clicked.connect(self.take_picture); row.addWidget(b)
        row.addWidget(QLabel("Monster name:")); self.name = QLineEdit(); self.name.setPlaceholderText("e.g. slime")
        self.name.textChanged.connect(self._update_next); row.addWidget(self.name)
        self.next1 = QPushButton("Next"); self.next1.setEnabled(False); self.next1.clicked.connect(lambda: self._page(1))
        row.addWidget(self.next1)
        v.addLayout(row)
        self.sel_info = self._text(""); v.addWidget(self.sel_info)
        self.pages.addWidget(w)

    def _page_record(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(self._title("Step 2 of 4 - Fight it for 45 seconds"))
        v.addWidget(self._text("Press <b>Start recording</b>, then fight <b>only this kind of monster</b> yourself for "
                               "about 45 seconds. Hit <b>many different</b> monsters, including fresh ones, close to "
                               "your character. The bot does not press any keys now."))
        self.rec_bar = QProgressBar(); self.rec_bar.setRange(0, int(RECORD_S)); v.addWidget(self.rec_bar)
        self.rec_info = self._text(self.flow.rec_info); v.addWidget(self.rec_info)
        row = QHBoxLayout()
        self.rec_btn = QPushButton("Start recording"); self.rec_btn.clicked.connect(self.start_recording); row.addWidget(self.rec_btn)
        self.stop_btn = QPushButton("Stop and analyse"); self.stop_btn.setEnabled(False); self.stop_btn.clicked.connect(self.stop_recording)
        row.addWidget(self.stop_btn)
        v.addLayout(row); v.addStretch(1)
        self.pages.addWidget(w)

    def _page_analyse(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(self._title("Step 3 of 4 - Analysing (about a minute)"))
        self.an_bar = QProgressBar(); self.an_bar.setRange(0, 100); v.addWidget(self.an_bar)
        self.an_info = self._text(""); v.addWidget(self.an_info); v.addStretch(1)
        self.pages.addWidget(w)

    def _page_review(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.rv_title = self._title("Step 4 of 4 - Check the suggestion"); v.addWidget(self.rv_title)
        self.rv_text = self._text(""); v.addWidget(self.rv_text)
        self.rv_img = QLabel(); self.rv_img.setAlignment(Qt.AlignmentFlag.AlignCenter); v.addWidget(self.rv_img, 1)
        self.rv_q = self._text(""); v.addWidget(self.rv_q)
        row = QHBoxLayout()
        self.yes_btn = QPushButton("Yes - the boxes are on the monster"); self.yes_btn.clicked.connect(self.approve)
        self.no_btn = QPushButton("No - show another suggestion"); self.no_btn.clicked.connect(self.reject_proposal)
        row.addWidget(self.yes_btn); row.addWidget(self.no_btn)
        v.addLayout(row)
        self.pages.addWidget(w)

    def _page_result(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(self._title("Result"))
        self.res_text = self._text(""); v.addWidget(self.res_text)
        self.res_img = QLabel(); self.res_img.setAlignment(Qt.AlignmentFlag.AlignCenter); v.addWidget(self.res_img, 1)
        row = QHBoxLayout()
        self.save_btn = QPushButton("Save this monster"); self.save_btn.clicked.connect(self.save); row.addWidget(self.save_btn)
        b = QPushButton("Record again"); b.clicked.connect(self.restart); row.addWidget(b)
        b = QPushButton("Close"); b.clicked.connect(self.reject_dialog); row.addWidget(b)
        v.addLayout(row)
        self.pages.addWidget(w)

    @staticmethod
    def _title(t):
        lab = QLabel(t); lab.setStyleSheet("font-size: 15px; font-weight: bold;"); return lab

    @staticmethod
    def _text(t):
        lab = QLabel(t); lab.setWordWrap(True); return lab

    def _page(self, i):
        self.flow.step = i; self.pages.setCurrentIndex(i)

    def _show(self):
        """The flow's state into the widgets after any step: recording, analysis, suggestion, result, page."""
        f = self.flow
        rec = f.rec_t0 is not None
        self.rec_btn.setEnabled(not rec); self.stop_btn.setEnabled(rec)
        self.rec_bar.setValue(f.rec_value); self.rec_info.setText(f.rec_info)
        self.an_bar.setValue(f.an_value); self.an_info.setText(f.an_info)
        if f.review is not self._shown_review and f.review is not None:
            r = self._shown_review = f.review
            self.rv_img.setPixmap(_pix(r["image"]))
            self.rv_title.setText(r["title"]); self.rv_text.setText(r["text"]); self.rv_q.setText(r["question"])
            self.yes_btn.setText(r["yes"]); self.no_btn.setText(r["no"])
        if f.result is not self._shown_result and f.result is not None:
            r = self._shown_result = f.result
            self.res_text.setText(r["text"]); self.save_btn.setEnabled(r["ok"])
            self.res_img.setPixmap(_pix(r["image"]) if r["image"] is not None else QPixmap())
        self.pages.setCurrentIndex(f.step)

    # ------------------------------------------------------------------ step 1
    def take_picture(self):
        problem = self.flow.take_picture()
        if problem:
            self.warn(problem); return
        self.view.set_image(self.flow.frame); self.view.set_selection(None)
        self.sel_info.setText(self.flow.sel_info); self._update_next()

    def _on_box(self, x1, y1, x2, y2):
        self.flow.set_box(x1, y1, x2, y2)
        self.sel_info.setText(self.flow.sel_info); self._update_next()

    def _update_next(self, *_):
        self.flow.name = self.name.text()
        self.next1.setEnabled(self.flow.can_continue())

    # ------------------------------------------------------------------ step 2
    def start_recording(self):
        self.flow.start_recording()
        self.rec_btn.setEnabled(False); self.stop_btn.setEnabled(True)

    def record_tick(self):
        """One sampling step while recording (also called directly by tests)."""
        if self.flow.rec_t0 is None:
            return
        self.flow.record_tick(); self._show()

    def stop_recording(self):
        self.flow.stop_recording(); self._show()

    # ------------------------------------------------------------------ step 3
    def analyse(self, wait=False):
        self.flow.analyse(wait); self._show()

    def _tick(self):
        if self.flow.tick():
            self._show()

    # ------------------------------------------------------------------ step 4
    def approve(self):
        self.flow.approve(); self._show()

    def reject_proposal(self):
        """'No' on a suggestion (F9: NOT QDialog.reject, which X / Esc / Cancel / Close use to close the wizard)."""
        self.flow.reject_proposal(); self._show()

    # ------------------------------------------------------------------ step 5
    def save(self):
        if self.flow.save():
            self.accept()

    def restart(self):
        self.flow.restart(); self._show()

    def reject_dialog(self):
        self.reject()

    def reject(self):
        """Close without saving (X, Esc, Cancel, Close)."""
        self.timer.stop(); super().reject()

    def closeEvent(self, e):
        self.timer.stop(); super().closeEvent(e)
