"""Self-service MAP-TITLE CALIBRATION dialog (Cosmic lab only, display only). Drives msbot.map_titles - no other
logic. Reuses the calibration dialog's building blocks: a frozen frame from the running capture, ImageView rectangle
selection in frame pixels, "Grab new frame", and short live frame sequences.

Flow: search a map (name / street / id) -> grab a frame -> drag a rough box around the MAP NAME line (tightened to the
text automatically) -> Check (static checks; saved as PENDING or REJECTED) -> look at the game and the preview, tick the
confirmation -> Live check and use (>= 2 live frames + your confirmation -> CONFIRMED, used at once). Delete and
recalibrate per map. Passing checks are NOT proof that the screen shows the selected map; only the user confirms that."""
import time

import cv2
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import title_check as TC
from ..map_titles import tighten_title_rect
from .widgets import ImageView

CAUTION = ("Passing checks mean: the title is clear, it is not confused with any other titled map of this client, and "
           "the map's geometry fits this minimap. They do NOT prove that the game shows the map you selected - compare "
           "the map name in the game with the selected name yourself before confirming.")
LIVE_FRAMES, LIVE_DT = 5, 0.3                       # live confirmation: 5 frames over ~1.2 s


class MapTitleDialog(QDialog):
    def __init__(self, catalog, store, grab, client="cosmic", on_change=None, parent=None):
        """grab(): (frame, minimap rect, time) from the running capture, or None. on_change(): calibrations changed."""
        super().__init__(parent)
        self.setWindowTitle("Calibrate map title (lab, display only)"); self.resize(1200, 760)
        self.cat, self.store, self.capture, self.client, self.on_change = catalog, store, grab, client, on_change
        self.sleep = time.sleep                                                   # replaceable in tests
        self.ask = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes
        self.mid = None; self.frame = None; self.rect = None; self.sel = None; self.view_off = (0, 0)
        self.pending = None

        left = QVBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Search map name, street or id")
        self.search.textChanged.connect(self.refresh_list); left.addWidget(self.search)
        self.table = QTableWidget(0, 5); self.table.setHorizontalHeaderLabels(["Map", "Street", "Id", "Geometry", "Title"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._select); left.addWidget(self.table, 1)
        self.map_status = QLabel("Select a map."); self.map_status.setWordWrap(True); left.addWidget(self.map_status)
        self.delete_btn = QPushButton("Delete my calibration of this map"); self.delete_btn.clicked.connect(self.delete)
        left.addWidget(self.delete_btn)

        right = QVBoxLayout()
        row = QHBoxLayout()
        self.grab_btn = QPushButton("Grab frame"); self.grab_btn.clicked.connect(self.grab_frame); row.addWidget(self.grab_btn)
        self.hint = QLabel("Show the map in the game (minimap in full mode, top-left), then grab a frame. Drag a rough box "
                           "around the MAP NAME line (second line) - it is tightened to the text.")
        self.hint.setWordWrap(True); row.addWidget(self.hint, 1); right.addLayout(row)
        self.view = ImageView(selectable=True); self.view.rect_selected.connect(self._on_rect); right.addWidget(self.view, 3)
        self.check_btn = QPushButton("Check selection"); self.check_btn.clicked.connect(self.check); right.addWidget(self.check_btn)
        res = QHBoxLayout()
        self.results = QPlainTextEdit(); self.results.setReadOnly(True); res.addWidget(self.results, 2)
        self.preview = ImageView(); res.addWidget(self.preview, 1); right.addLayout(res, 2)
        self.caution = QLabel(CAUTION); self.caution.setWordWrap(True); self.caution.setStyleSheet("color: #d08000")
        right.addWidget(self.caution)
        self.confirm_chk = QCheckBox(); self.confirm_chk.toggled.connect(self._update_buttons); right.addWidget(self.confirm_chk)
        self.use_btn = QPushButton("Live check and use"); self.use_btn.clicked.connect(self.live_confirm); right.addWidget(self.use_btn)

        lay = QHBoxLayout(self); lay.addLayout(left, 2); lay.addLayout(right, 3)
        self.refresh_list(); self._update_buttons()

    # ---- map list ------------------------------------------------------------------------------------------
    def rows(self, query):
        if query.strip():
            return self.cat.search(query, limit=200)
        return [dict(id=m, name=self.cat.maps[m].get("name"), street=self.cat.maps[m].get("street"), geometry="VALID",
                     titles=sorted(self.cat.maps[m].get("titles", {}))) for m in self.cat.valid()]      # maps with geometry

    def title_state(self, mid, builtin):
        st = self.store.status(self.client, mid)
        if st["active"]:
            return f"calibrated (v{st['active']})" + (f", last attempt {st['state']}" if st["state"] != "confirmed" else "")
        if st["state"] == "corrupt":
            return "calibration damaged"
        if builtin:
            return "built-in"
        return {"none": "-", "pending": "pending (not used)", "rejected": "rejected", "deleted": "deleted"}.get(st["state"], st["state"])

    def refresh_list(self, *_):
        sel = self.mid; rows = self.rows(self.search.text())
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["name"] or f"Unknown map {r['id']}", r["street"] or "", r["id"], r["geometry"],
                    self.title_state(r["id"], self.client in r.get("titles", []))]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if r["geometry"] != "VALID":
                    it.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(i, j, it)
        self.table.resizeColumnsToContents()
        if sel and self.select(sel):
            self._select(force=True)

    def select(self, mid):
        for i in range(self.table.rowCount()):
            if self.table.item(i, 2).text() == mid:
                self.table.selectRow(i); return True
        return False

    def _select(self, force=False):
        items = self.table.selectedItems()
        if not items:
            return
        i = items[0].row(); mid = self.table.item(i, 2).text()
        if mid != self.mid:
            self.pending = None; self.results.clear(); self.preview.set_image(None); self.confirm_chk.setChecked(False)
        self.mid = mid; label = self.cat.label(mid)
        geo = self.table.item(i, 3).text()
        self.map_status.setText(f"{label} - {mid}\nGeometry: {geo}"
                                + ("" if geo == "VALID" else " - cannot be calibrated (no valid JSON + PNG geometry).")
                                + f"\nTitle ({self.client}): {self.table.item(i, 4).text()}")
        self.confirm_chk.setText(f"I checked: the game shows \"{label}\" and the cyan lines sit on its platforms")
        self._update_buttons()

    # ---- frame + selection ---------------------------------------------------------------------------------
    def grab_frame(self):
        got = self.capture() if self.capture else None
        if not got or got[0] is None or got[1] is None:
            self._say("No frame with a located minimap. Connect to the game and show the minimap (full mode, top-left)."); return False
        self.frame, self.rect = got[0].copy(), tuple(int(v) for v in got[1]); self.sel = None; self.pending = None
        bx1, by1, bx2, _ = TC.title_roi(self.rect, self.frame.shape)
        y2 = min(self.frame.shape[0], self.rect[3] + 4)
        self.view_off = (bx1, by1)
        self.view.set_image(self.frame[by1:y2, bx1:bx2]); self.view.set_selection(None)
        self._say("Frame grabbed. Drag a rough box around the map-name line."); self._update_buttons()
        return True

    def _on_rect(self, x1, y1, x2, y2):
        ox, oy = self.view_off
        self.set_selection((x1 + ox, y1 + oy, x2 + ox, y2 + oy))

    def set_selection(self, rough):
        """Rough rectangle in FRAME pixels -> tightened to the text (also used by tests)."""
        t = tighten_title_rect(self.frame, rough) if self.frame is not None else None
        self.sel = t or tuple(int(v) for v in rough)
        ox, oy = self.view_off
        self.view.set_selection((self.sel[0] - ox, self.sel[1] - oy, self.sel[2] - ox, self.sel[3] - oy))
        self.pending = None; self.confirm_chk.setChecked(False); self._update_buttons()

    # ---- checks ----------------------------------------------------------------------------------------------
    def check(self):
        if not (self.mid and self.frame is not None and self.sel):
            return None
        r, v = self.store.submit(self.cat, self.client, self.mid, self.frame, self.rect, self.sel, source="live")
        lines = [("PASS " if ok else "FAIL ") + f"{name}: {detail}" for name, (ok, detail) in r.checks.items()]
        if r.ok:
            lines.append("\nAll checks passed - saved as PENDING (not used yet). Compare the game with the preview, tick "
                         "the confirmation and run the live check.")
            self.pending = v
        else:
            lines.append("\nNot saved for use (recorded as rejected). An existing calibration of this map is unchanged.")
            self.pending = None
        self.results.setPlainText("\n".join(lines)); self._show_preview(); self.refresh_list(); self._update_buttons()
        return r

    def _show_preview(self):
        x1, y1, x2, y2 = self.rect
        crop = self.frame[y1:y2, x1:x2].copy(); S = 3
        img = cv2.resize(crop, None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST)
        if self.cat.has(self.mid):
            ok, _, (dx, dy) = self.store.alignment(self.cat, self.mid, self.frame, self.rect)
            geo = self.cat.geometry(self.mid); col = (255, 255, 0) if ok else (60, 60, 255)
            for a, b, c, d in geo["floors"]:
                cv2.line(img, (int((a + dx) * S), int((b + dy) * S)), (int((c + dx) * S), int((d + dy) * S)), col, 2)
            for x, t, b, _ in geo["ropes"]:
                cv2.line(img, (int((x + dx) * S), int((t + dy) * S)), (int((x + dx) * S), int((b + dy) * S)), (90, 90, 255), 2)
        self.preview.set_image(img)

    def live_confirm(self):
        if self.pending is None or not self.confirm_chk.isChecked():
            return None
        live = []
        for _ in range(LIVE_FRAMES):
            got = self.capture() if self.capture else None
            if got and got[0] is not None and got[1] is not None:
                live.append((got[2], got[0].copy(), tuple(int(v) for v in got[1])))
            self.sleep(LIVE_DT)
        r = self.store.confirm(self.cat, self.client, self.mid, self.pending, live, user_confirmed=True)
        if r.ok:
            self._say(f"Confirmed: {self.cat.label(self.mid)} is now identified by this title (display only).")
            if self.on_change:
                self.on_change()
        else:
            self._say("Live check failed - not used:\n" + "\n".join(r.reasons) + "\nAn existing calibration is unchanged.")
        self.pending = None; self.confirm_chk.setChecked(False); self.refresh_list(); self._update_buttons()
        return r

    def delete(self):
        if not self.mid or not self.ask("Delete calibration", f"Stop using your title calibration of {self.cat.label(self.mid)}?"):
            return False
        ok = self.store.delete(self.client, self.mid)
        if ok and self.on_change:
            self.on_change()
        self._say("Calibration deleted (not used any more)." if ok else "This map has no calibration of yours.")
        self.refresh_list(); return ok

    # ---- helpers ---------------------------------------------------------------------------------------------
    def _say(self, text):
        self.results.appendPlainText(text) if self.results.toPlainText() else self.results.setPlainText(text)

    def _update_buttons(self, *_):
        valid = bool(self.mid) and self.cat.has(self.mid)
        self.grab_btn.setEnabled(valid)
        self.check_btn.setEnabled(valid and self.frame is not None and self.sel is not None)
        self.confirm_chk.setEnabled(self.pending is not None)
        self.use_btn.setEnabled(self.pending is not None and self.confirm_chk.isChecked())
        st = self.store.status(self.client, self.mid) if self.mid else {"state": "none", "active": None}
        self.delete_btn.setEnabled(st["state"] in ("pending", "confirmed") or bool(st["active"]))
