"""Monster Wizard (semi-automatic 'fight to calibrate'). Five plain steps for a non-technical user:
  1. box ONE monster near your character, type its name
  2. record ~45 s while YOU fight that monster type (the bot sends no input)
  3. the app analyses the recording (msbot.calib.fight)
  4. the user checks screenshots from the part of the recording that was NOT used to choose: are the boxes on the
     monster? yes / show another; optionally add a second/third pose
  5. result: saved only when the checks pass (quality, feet) - otherwise the reasons and the fallbacks
Nothing here touches farming, movement or attack logic."""
import threading
import time
from dataclasses import replace

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..calib.fight import Calibrator, make_sample, mirrored_template
from ..config import NAME_RE, MonsterConfig, monster_key
from .widgets import ImageView, to_qimage

RECORD_S = 45.0
SAMPLE_S = 0.2


def _pix(bgr, max_w=720):
    if bgr is None:
        return QPixmap()
    if bgr.shape[1] > max_w:
        bgr = cv2.resize(bgr, (max_w, int(bgr.shape[0] * max_w / bgr.shape[1])))
    return QPixmap.fromImage(to_qimage(bgr))


def _grid(tiles, cols=3):
    if not tiles:
        return None
    rows = [np.hstack(tiles[i:i + cols] + [np.full_like(tiles[0], 40)] * (cols - len(tiles[i:i + cols])))
            for i in range(0, len(tiles), cols)]
    return np.vstack(rows)


class MonsterWizard(QDialog):
    def __init__(self, profile, latest, parent=None, clock=time.monotonic):
        """latest(): newest capture result with .image (BGR) and .obs (Observation), or None."""
        super().__init__(parent)
        self.setWindowTitle("Monster Wizard - teach the bot a monster")
        self.resize(780, 720)
        self.profile, self.latest, self.clock = profile, latest, clock
        self.result_profile = None
        self.box = None; self.frame = None; self.frame_obs = None
        self.samples = []; self._rec_t0 = None; self._last_fid = None
        self.cal = None; self.props = []; self.k = 0; self.chosen = []; self._adding = False
        self._thread = None; self._prog = (0.0, ""); self._error = None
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
        self.next1 = QPushButton("Next"); self.next1.setEnabled(False); self.next1.clicked.connect(lambda: self.pages.setCurrentIndex(1))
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
        self.rec_info = self._text("Not recording."); v.addWidget(self.rec_info)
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

    # ------------------------------------------------------------------ step 1
    def take_picture(self):
        r = self.latest()
        if r is None or r.image is None:
            self.warn("No picture from the game yet - press START in the main window first."); return
        if r.obs is None or r.obs.player is None:
            self.warn("Your character is not recognised right now - stand still in the open and try again."); return
        self.frame, self.frame_obs, self.box = r.image.copy(), r.obs, None
        self.view.set_image(self.frame); self.view.set_selection(None)
        self.sel_info.setText("Now drag a box around one whole monster near your character."); self._update_next()

    def _on_box(self, x1, y1, x2, y2):
        if self.frame_obs is None:
            return
        p = self.frame_obs.player
        if x2 - x1 < 12 or y2 - y1 < 12:
            self.sel_info.setText("That box is too small - drag around the WHOLE monster."); return
        if abs((x1 + x2) / 2 - p.x) > 300:
            self.sel_info.setText("Pick a monster closer to your character."); return
        if p.box[0] - 4 <= (x1 + x2) / 2 <= p.box[2] + 4 and y1 <= p.feet_y and y2 >= p.box[1]:
            self.sel_info.setText("That box is on your character - box a monster."); return
        self.box = (x1, y1, x2, y2)
        self.sel_info.setText(f"Monster box set ({x2 - x1}x{y2 - y1} px)."); self._update_next()

    def _update_next(self):
        name = self.name.text().strip()
        self.next1.setEnabled(self.box is not None and bool(NAME_RE.match(name)))

    # ------------------------------------------------------------------ step 2
    def start_recording(self):
        self.samples = []; self._rec_t0 = self.clock(); self._last_fid = None
        first = make_sample(self.clock(), self.frame, self.frame_obs.player) if self.frame is not None else None
        if first is not None:
            self.samples.append(first)                      # the boxed picture is the first (undamaged) sample
        self.rec_btn.setEnabled(False); self.stop_btn.setEnabled(True)

    def record_tick(self):
        """One sampling step while recording (also called directly by tests)."""
        if self._rec_t0 is None:
            return
        r = self.latest()
        if r is not None and r.obs is not None and r.obs.frame_id != self._last_fid and r.obs.player is not None:
            self._last_fid = r.obs.frame_id
            s = make_sample(r.obs.t, r.image, r.obs.player)
            if s is not None:
                self.samples.append(s)
        el = self.clock() - self._rec_t0
        hits = sum(len(s.bars) for s in self.samples)
        self.rec_bar.setValue(min(int(RECORD_S), int(el)))
        self.rec_info.setText(f"Recording: {el:.0f} / {RECORD_S:.0f} s - {len(self.samples)} pictures, "
                              f"{hits} monster HP bars seen" + ("" if hits else " (hit the monsters!)"))
        if el >= RECORD_S:
            self.stop_recording()

    def stop_recording(self):
        self._rec_t0 = None; self.stop_btn.setEnabled(False); self.rec_btn.setEnabled(True)
        self.analyse()

    # ------------------------------------------------------------------ step 3
    def analyse(self, wait=False):
        self.pages.setCurrentIndex(2)
        self.cal = Calibrator(self.samples, user_box=self.box, progress=lambda f, m: setattr(self, "_prog", (f, m)))
        ok, why = self.cal.enough()
        if not ok:
            self._show_result(False, [why], None); return

        def run():
            try:
                self.props = self.cal.rank()
            except Exception as e:                        # never leave the wizard hanging
                self._error = f"{type(e).__name__}: {e}"
        self._thread = threading.Thread(target=run, daemon=True); self._thread.start()
        if wait:
            self._thread.join(); self._tick()

    def _tick(self):
        if self._rec_t0 is not None:
            self.record_tick()
        if self._thread is not None:
            f, m = self._prog
            self.an_bar.setValue(int(f * 100)); self.an_info.setText(m)
            if not self._thread.is_alive():
                self._thread = None
                if self._error:
                    self._show_result(False, [f"analysis failed: {self._error}"], None)
                elif not self.props:
                    self._show_result(False, ["no usable picture of the monster was found"], None)
                else:
                    self.k = 0; self.chosen = []; self._adding = False; self._show_proposal()

    # ------------------------------------------------------------------ step 4
    def _show_proposal(self):
        if self._adding:
            p = self.cal.next_pose(self.chosen)
            if p is None:
                self._finish(); return
        else:
            if self.k >= len(self.props):
                self._show_result(False, ["you rejected every suggestion"], None); return
            p = self.props[self.k]
        self._current = p
        v = self.cal.validate(self.chosen + [p])
        shots = self.cal.screenshots(self.chosen + [p], v, n=12)
        self.rv_img.setPixmap(_pix(_grid(shots)))
        und = "not enough fresh monsters to tell" if v["undamaged"] is None else f"{v['undamaged']:.0%}"
        self.rv_title.setText("Step 4 of 4 - Check the suggestion" if not self._adding else
                              "Optional - add another pose of the same monster")
        self.rv_text.setText(f"Checked on the last part of your recording (not used for choosing): found "
                             f"<b>{v['damaged']:.0%}</b> of the monsters you hit and <b>{und}</b> of fresh ones; about "
                             f"{v['per_sample']:.1f} boxes per picture.")
        self.rv_q.setText(f"Do the <b>red boxes sit on a {self.name.text().strip()}</b> in the pictures above?")
        self.yes_btn.setText("Yes - add it" if self._adding else "Yes - the boxes are on the monster")
        self.no_btn.setText("No - finish without it" if self._adding else "No - show another suggestion")
        self.pages.setCurrentIndex(3)

    def approve(self):
        self.chosen.append(self._current)
        if len(self.chosen) >= 3:
            self._finish(); return
        self._adding = True; self._show_proposal()

    def reject_proposal(self):
        """'No' on a suggestion (F9: NOT QDialog.reject, which X / Esc / Cancel / Close use to close the wizard)."""
        if self._adding:
            self._finish(); return
        self.k += 1; self._show_proposal()

    def _finish(self):
        v = self.cal.validate(self.chosen)
        ok, problems = self.cal.verdict(self.chosen, v)
        self._show_result(ok, problems, v)

    # ------------------------------------------------------------------ step 5
    def _show_result(self, ok, problems, v):
        self._ok = ok
        name = self.name.text().strip()
        if v is not None:
            und = "-" if v["undamaged"] is None else f"{v['undamaged']:.0%} of {v['undamaged_n']}"
            head = (f"<b>{name}</b>: {len(self.chosen)} picture(s). On the check part of the recording: found "
                    f"{v['damaged']:.0%} of {v['damaged_n']} hit monsters, {und} fresh ones; {v['per_sample']:.1f} "
                    f"boxes per picture; feet within {v['feet_p90'] if v['feet_p90'] is not None else '?'} px.")
        else:
            head = f"<b>{name}</b>: no result."
        if ok:
            self.res_text.setText(head + "<br><br>All checks passed. Press <b>Save this monster</b>.")
        else:
            self.res_text.setText(head + "<br><br><b>Not saved</b> - " + "; ".join(problems) +
                                  ".<br>Try <b>Record again</b> (fight longer, close to your character, hit fresh "
                                  "monsters), or use <b>Calibrate - Monster QUICK SETUP</b> instead.")
        self.save_btn.setEnabled(ok)
        self.res_img.setPixmap(_pix(_grid(self.cal.screenshots(self.chosen, v, n=6))) if (v and self.chosen) else QPixmap())
        self.pages.setCurrentIndex(4)

    def save(self):
        if not getattr(self, "_ok", False) or not self.chosen:
            return
        name = self.name.text().strip(); p = self.profile
        old = [m for m in p.monsters if m.name == name or m.group == name or m.name.startswith(name + "_pose")]
        if old and not self.confirm("Replace monster?", f"'{name}' already exists. Replace it with the new pictures?"):
            return
        for m in old:
            p = p.without_template(monster_key(m.name, "left")).without_template(monster_key(m.name, "right"))
        mons = tuple(m for m in p.monsters if m not in old)
        for k, c in enumerate(self.chosen):
            entry = name if k == 0 else f"{name}_pose{k + 1}"
            mons += (MonsterConfig(entry, threshold=c.threshold, feet_offset=int(c.feet), group=name),)
            p = p.with_template(monster_key(entry, "left"), c.template).with_template(monster_key(entry, "right"),
                                                                                     mirrored_template(c.template))
        self.result_profile = replace(p, monsters=mons)
        self.accept()

    def restart(self):
        self.samples = []; self.chosen = []; self.props = []; self.cal = None
        self.rec_bar.setValue(0); self.rec_info.setText("Not recording."); self.pages.setCurrentIndex(1)

    def reject_dialog(self):
        self.reject()

    def reject(self):
        """Close without saving (X, Esc, Cancel, Close)."""
        self.timer.stop(); super().reject()

    def closeEvent(self, e):
        self.timer.stop(); super().closeEvent(e)
