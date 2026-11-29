"""Map Calibration wizard (modern UI; Cosmic lab only; display only).

A presentation over the validated backend msbot.map_titles (store, checks, live confirmation) - no logic of its own
beyond navigation and wording. Three steps: 1 Select Map -> 2 Capture Title -> 3 Validate & Save.
Passing automated checks never counts as proof of the map's identity: the user confirms it explicitly, and the
calibration is used only after the backend's live verification succeeded."""
import time

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ... import title_check as TC
from ...map_titles import tighten_title_rect
from ..widgets import ImageView, to_qimage
from . import theme as T
from .components import Collapsible, Notice, icon_label, label, q, tint

FlowLayout = lambda w: _flow(w)                      # wrapping toolbar (narrow windows)
from .dialogs import _btn, _calm_defaults, _icon_tile
from .icons import icon, pixmap

STEPS = ("Select Map", "Capture Title", "Validate & Save")
STEPS_SHORT = ("1. Map", "2. Title", "3. Save")
COMPACT_W, COMPACT_H = 1000, 700                     # below: compact layout (the Cosmic launcher runs the desktop at 800x600)
FILTERS = (("geometry", "With Geometry"), ("all", "All Maps"), ("todo", "Not Calibrated"), ("done", "Calibrated"))
LIST_LIMIT = 200                                     # rows shown at once (4,416 names exist): refine the search
LIVE_FRAMES, LIVE_DT = 5, 0.3                        # live verification: 5 frames over ~1.2 s (backend needs >= 0.5 s)
IDENTITY_NOTE = ("Automated checks can show that the title is clear, unique and that the geometry fits - they cannot "
                 "prove which map the game shows. Compare the name in the game with the selected map before saving.")
STATUS = {  # key -> (text, tone)
    "builtin": ("Built-in", "info"), "none": ("Not calibrated", "idle"), "pending": ("Pending verification", "warn"),
    "calibrated": ("Calibrated", "ok"), "rejected": ("Rejected", "bad"), "damaged": ("Damaged - recalibrate", "bad"),
    "nogeo": ("-", "idle")}
ZOOMS = ("Wide", "Minimap", "Title")
GROUPS = (  # summary group -> backend checks it covers, plain-language fix when it fails
    ("Title quality", ("lossless source", "minimap", "location", "brightness"),
     "Show the minimap in full mode at the top-left, wait until the map is fully visible (no fade), grab a new frame "
     "and select the map-name line just above the minimap."),
    ("Title completeness", ("completeness",),
     "Part of the name is cut off or too little text is selected - drag a slightly larger box around the whole "
     "map-name line."),
    ("Conflicting titles", ("self-match and screen ambiguity", "reference bands", "reverse ambiguity"),
     "This title is also recognised as another map, or cannot be told apart from one. Check that you selected the map "
     "the game shows; if so, select the full map name."),
    ("Geometry alignment", ("geometry alignment",),
     "The map's geometry does not line up with this minimap - make sure the selected map is the one on screen."))


def _flow(w):
    f = q.FlowLayout(w, needAni=False); f.setContentsMargins(0, 0, 0, 0); f.setHorizontalSpacing(T.SPACE_S)
    f.setVerticalSpacing(T.SPACE_S); return f


def badge(text, tone):
    c = {"ok": T.SUCCESS, "info": T.ACCENT, "warn": T.WARNING, "bad": T.DANGER, "idle": T.NEUTRAL}[tone]
    lab = QLabel(text); lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setStyleSheet(f"background: {tint(c, 0.16)}; color: {c if tone != 'idle' else T.TEXT_MUTED}; "
                      f"border: 1px solid {tint(c, 0.45)}; border-radius: 10px; padding: 2px 10px; font-weight: 600;")
    return lab


def restyle(lab, text, tone):
    """Update a badge() in place (no new widgets per refresh)."""
    c = {"ok": T.SUCCESS, "info": T.ACCENT, "warn": T.WARNING, "bad": T.DANGER, "idle": T.NEUTRAL}[tone]
    lab.setText(text)
    lab.setStyleSheet(f"background: {tint(c, 0.16)}; color: {c if tone != 'idle' else T.TEXT_MUTED}; "
                      f"border: 1px solid {tint(c, 0.45)}; border-radius: 10px; padding: 2px 10px; font-weight: 600;")


def trailing_icon(b):
    b.setLayoutDirection(Qt.LayoutDirection.RightToLeft)                 # "Next  >" : icon after the text
    return b


class ClickLabel(QLabel):
    """Wrapping label that toggles its checkbox (QCheckBox text cannot wrap)."""

    def __init__(self, box):
        super().__init__(); self.box = box; self.setWordWrap(True); self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e):
        if self.box.isEnabled():
            self.box.toggle()


def card(object_name="card"):
    f = QFrame(); f.setObjectName(object_name)
    v = QVBoxLayout(f); v.setContentsMargins(T.SPACE_L, T.SPACE_L, T.SPACE_L, T.SPACE_L); v.setSpacing(T.SPACE_M)
    return f, v


def success_button(text, icon_name="check"):
    b = QPushButton("  " + text); b.setIcon(icon(icon_name, T.ON_COLOR, T.ICON_S, disabled=T.TEXT_FAINT))
    b.setMinimumHeight(T.CONTROL_H + 6); b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(f"""QPushButton {{ background: {T.SUCCESS}; color: {T.ON_COLOR}; border: none; font-weight: 600;
        border-radius: {T.RADIUS_CONTROL}px; padding: 0 18px; }} QPushButton:hover {{ background: {T.SUCCESS_HOVER}; }}
        QPushButton:disabled {{ background: {T.FIELD}; color: {T.TEXT_FAINT}; }}""")
    return b


def summarize(result):
    """Plain-language summary of a backend Result: [(group, passed, message)] (message = fix when failed)."""
    if result is None:
        return [(g, None, "Not checked yet") for g, _, _ in GROUPS]
    out = []
    for g, names, fix in GROUPS:
        got = [result.checks[n][0] for n in names if n in result.checks]
        if not got:
            out.append((g, False if not result.ok else None, "Not checked (an earlier check failed)"))
        else:
            out.append((g, all(got), "Passed" if all(got) else fix))
    return out


def thumb(bgr, w=56, h=38):
    if bgr is None:
        pm = QPixmap(w, h); pm.fill(QColor(T.FIELD)); return pm
    s = min(w / bgr.shape[1], h / bgr.shape[0])
    im = cv2.resize(bgr, (max(1, int(bgr.shape[1] * s)), max(1, int(bgr.shape[0] * s))), interpolation=cv2.INTER_AREA)
    return QPixmap.fromImage(to_qimage(im))


class Steps(QWidget):
    """1 Select Map -> 2 Capture Title -> 3 Validate & Save: done = green check, current = blue, next = outlined."""

    def __init__(self, parent=None):
        super().__init__(parent); self.current = 0; self.setFixedHeight(58); self.setMinimumWidth(300)

    def set_current(self, i):
        self.current = i; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n, r, w = len(STEPS), 13, self.width(); cy = 16
        xs = [w * (2 * i + 1) / (2 * n) for i in range(n)]
        for i in range(n - 1):
            p.setPen(QPen(QColor(T.SUCCESS if i < self.current else T.CARD_BORDER), 2))
            p.drawLine(QPointF(xs[i] + r + 4, cy), QPointF(xs[i + 1] - r - 4, cy))
        f = QFont(self.font()); f.setBold(True)
        for i, x in enumerate(xs):
            done, cur = i < self.current, i == self.current
            col = T.SUCCESS if done else T.ACCENT if cur else T.TEXT_FAINT
            p.setPen(QPen(QColor(col), 2)); p.setBrush(QColor(col if (done or cur) else T.CARD))
            p.drawEllipse(QPointF(x, cy), r, r)
            if done:
                p.drawPixmap(QRectF(x - 8, cy - 8, 16, 16).toRect(), pixmap("check", T.ON_COLOR, 16))
            else:
                p.setFont(f); p.setPen(QColor(T.ON_COLOR if cur else T.TEXT_MUTED))
                p.drawText(QRectF(x - r, cy - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, str(i + 1))
            f2 = QFont(self.font()); f2.setBold(cur); p.setFont(f2)
            p.setPen(QColor(T.TEXT if (done or cur) else T.TEXT_MUTED))
            name = f"{i + 1}. {STEPS[i]}" if w / n >= 150 else STEPS_SHORT[i]       # narrow: short labels
            p.drawText(QRectF(x - w / (2 * n), cy + r + 4, w / n, 20), Qt.AlignmentFlag.AlignCenter, name)


class TitleView(ImageView):
    """ImageView (same frame-pixel selection) with an accent selection border, corner handles and an empty state."""

    def paintEvent(self, _):
        qp = QPainter(self); qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.fillRect(self.rect(), QColor("#0B0D10"))
        if self._img is None:
            qp.setPen(QColor(T.TEXT_FAINT))
            qp.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No frame yet\nShow the map in the game, then press Grab Frame")
            return
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        qp.drawImage(self._target(), self._img)
        sel = self._drag_rect() or self._sel
        if sel:
            r = QRect(self.to_view(sel[0], sel[1]), self.to_view(sel[2], sel[3]))
            qp.setPen(QPen(QColor(T.ACCENT), 2, Qt.PenStyle.DashLine)); qp.setBrush(Qt.BrushStyle.NoBrush); qp.drawRect(r)
            qp.setPen(Qt.PenStyle.NoPen); qp.setBrush(QColor(T.ACCENT))
            for x, y in ((r.left(), r.top()), (r.right(), r.top()), (r.left(), r.bottom()), (r.right(), r.bottom())):
                qp.drawRect(x - 4, y - 4, 8, 8)


class GeoPreview(QLabel):
    """Minimap with the registered geometry (cyan platforms, red ropes); framed red + labelled when rejected."""

    def __init__(self):
        super().__init__(); self.setMinimumSize(300, 240); self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._img = None; self._ok = None; self.set(None, None)

    def set(self, bgr, ok):
        self._img, self._ok = bgr, ok
        c = T.CARD_BORDER if ok is None else (T.SUCCESS if ok else T.DANGER)
        self.setStyleSheet(f"background: #0B0D10; border: 2px solid {c}; border-radius: {T.RADIUS_CONTROL}px; color: {T.TEXT_FAINT};")
        if bgr is None:
            self.setPixmap(QPixmap()); self.setText("Geometry preview appears after Check Selection")
        self._render()

    def resizeEvent(self, e):
        super().resizeEvent(e); self._render()

    # C2: a QLabel's size hint follows its pixmap; the pixmap is rendered to the label's size, so the hint grew with
    # every resize and pushed the footer (Verify & Save) out of the window. The preview only takes the space it gets.
    def minimumSizeHint(self):
        return self.minimumSize()

    def sizeHint(self):
        return self.minimumSize()

    def _render(self):
        if self._img is None:
            return
        w, h = max(1, self.width() - 12), max(1, self.height() - 12)
        s = min(w / self._img.shape[1], h / self._img.shape[0])
        im = cv2.resize(self._img, (max(1, int(self._img.shape[1] * s)), max(1, int(self._img.shape[0] * s))),
                        interpolation=cv2.INTER_NEAREST)
        self.setPixmap(QPixmap.fromImage(to_qimage(im)))


class MapTitleWizard(QDialog):
    def __init__(self, catalog, store, grab, client="cosmic", on_change=None, parent=None, connect=None, connected=None):
        """grab(): (frame, minimap rect, capture time) from the running capture, or None. on_change(): titles changed.
        connect() / connected(): the controller's existing game connection (Connect = watch only, no keys), optional."""
        super().__init__(parent)
        self.setObjectName("MapTitleWizard"); self.setWindowTitle("Map Calibration")
        self.resize(1240, 780); self.setMinimumSize(760, 520); self._fitted = False; self.compact = None
        self.cat, self.store, self.capture, self.client, self.on_change = catalog, store, grab, client, on_change
        self.connect_game, self.is_connected = connect, connected
        self.sleep = time.sleep                                                  # replaceable in tests
        self.ask = self._ask
        self.mid = None; self.frame = None; self.rect = None; self.sel = None; self.result = None
        self.pending = None; self.zoom = 1; self.view_off = (0, 0); self.saved = False; self._thumbs = {}
        self.filter = "geometry"

        root = QVBoxLayout(self); root.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_L); root.setSpacing(T.SPACE_L)
        head = QHBoxLayout(); head.setSpacing(T.SPACE_M); head.addWidget(_icon_tile("map-pin"))
        col = QVBoxLayout(); col.setSpacing(2); col.addWidget(label("Map Calibration", "page"))
        self.subtitle = label("Add or update a map title for geometry visualization  ·  lab, display only", "muted")
        col.addWidget(self.subtitle)
        head.addLayout(col); head.addSpacing(T.SPACE_XL)
        self.steps = Steps(); head.addWidget(self.steps, 1); root.addLayout(head)
        self.pages = QStackedWidget(); root.addWidget(self.pages, 1)
        self.pages.addWidget(self._page_select()); self.pages.addWidget(self._page_capture()); self.pages.addWidget(self._page_save())
        _calm_defaults(self)
        self._set_verdict("idle", "Not checked yet", "Grab a frame and select the map-name line.")
        self.refresh_list(); self.go(0)

    # ================================================================ step 1: select map
    def _page_select(self):
        page = QWidget(); v = QVBoxLayout(page); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(T.SPACE_M)
        f, c = card(); v.addWidget(f, 1)
        top = QHBoxLayout(); top.setSpacing(T.SPACE_M)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search by map name, street or ID")
        self.search.setClearButtonEnabled(True); self.search.setMinimumHeight(T.CONTROL_H + 2)
        self.search.addAction(icon("scan-search", T.TEXT_MUTED, T.ICON_S), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self.refresh_list); top.addWidget(self.search, 1)
        self.filter_group = QButtonGroup(self); self.filter_group.setExclusive(True); self.filter_btns = {}
        for key, text in FILTERS:
            b = QPushButton(text); b.setCheckable(True); b.setCursor(Qt.CursorShape.PointingHandCursor); b.setFixedHeight(30)
            b.setStyleSheet(f"""QPushButton {{ background: {T.FIELD}; color: {T.TEXT_MUTED}; border: 1px solid {T.CARD_BORDER};
                border-radius: 14px; padding: 0 14px; min-height: 0px; }} QPushButton:hover {{ color: {T.TEXT}; }}
                QPushButton:checked {{ background: {tint(T.SUCCESS, 0.16)}; color: {T.SUCCESS}; border-color: {tint(T.SUCCESS, 0.6)};
                font-weight: 600; }}""")
            bf = QFont(b.font()); bf.setWeight(QFont.Weight.DemiBold)         # the checked chip is bold: room for it
            b.setMinimumWidth(QFontMetrics(bf).horizontalAdvance(text) + 36)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.filter_group.addButton(b); self.filter_btns[key] = b; top.addWidget(b)
        self.filter_btns["geometry"].setChecked(True)
        c.addLayout(top)
        self.count = label("", "caption"); c.addWidget(self.count)
        self.table = QTableWidget(0, 5); self.table.setHorizontalHeaderLabels(["Map", "Street", "ID", "Geometry", "Title status"])
        self.table.verticalHeader().hide(); self.table.setShowGrid(False); self.table.setIconSize(QSize(56, 38))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.verticalHeader().setDefaultSectionSize(48)
        hh = self.table.horizontalHeader(); hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, w in ((1, 150), (2, 100), (3, 110), (4, 200)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed); self.table.setColumnWidth(i, w)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setStyleSheet(f"""QTableWidget {{ background: {T.CARD}; border: none; }}
            QTableWidget::item {{ padding: 4px 8px; border-bottom: 1px solid {T.DIVIDER}; color: {T.TEXT}; }}
            QTableWidget::item:selected {{ background: {T.ACCENT_SOFT}; color: {T.TEXT}; }}
            QHeaderView::section {{ background: {T.CARD}; color: {T.TEXT_MUTED}; border: none;
                border-bottom: 1px solid {T.DIVIDER}; padding: 8px; font-weight: 600; }}""")
        self.table.itemSelectionChanged.connect(self._row_selected); self.table.cellDoubleClicked.connect(lambda *_: self.next_step())
        c.addWidget(self.table, 1)
        self.select_note = label("", wrap=True); self.select_note.setMinimumHeight(20); c.addWidget(self.select_note)
        foot = QHBoxLayout(); foot.setSpacing(T.SPACE_M)
        self.delete_btn = _btn("Delete calibration...", "eraser", "Stop using your title calibration of the selected map")
        self.delete_btn.clicked.connect(self.delete_calibration); foot.addWidget(self.delete_btn); foot.addStretch(1)
        self.next1 = _btn("Next: Capture Title", "chevron-right", primary=True); trailing_icon(self.next1); self.next1.clicked.connect(self.next_step)
        foot.addWidget(self.next1); v.addLayout(foot)
        return page

    def _known(self, mid):
        """A map that can be calibrated: catalog geometry, or a known map id (title only, no alignment check)."""
        return bool(mid) and (self.cat.has(mid) or mid in self.cat.names())

    def status_key(self, mid):
        if not self._known(mid):
            return "nogeo"
        st = self.store.status(self.client, mid)
        if st["state"] == "corrupt":
            return "damaged"
        if st["active"]:
            return "calibrated"
        if st["state"] == "pending":
            return "pending"
        if self.client in (self.cat.maps.get(mid) or {}).get("titles", {}):
            return "builtin"
        return "rejected" if st["state"] == "rejected" else "none"

    def _rows(self):
        q = self.search.text().strip()
        if self.filter == "all":
            if q:
                rows = self.cat.search(q, limit=10 ** 6)
            else:
                rows = [dict(id=m, name=e.get("name"), street=e.get("street"), geometry="NONE", titles=[])
                        for m, e in sorted(self.cat.names().items())]
                for r in rows:
                    if self.cat.has(r["id"]):
                        r["geometry"] = "VALID"
        else:
            rows = (self.cat.search(q, limit=10 ** 6) if q else
                    [dict(id=m, name=self.cat.maps[m].get("name"), street=self.cat.maps[m].get("street"), geometry="VALID")
                     for m in self.cat.valid()])
            rows = [r for r in rows if r["geometry"] == "VALID"]
            if self.filter == "todo":
                rows = [r for r in rows if self.status_key(r["id"]) in ("none", "rejected", "pending", "damaged")]
            elif self.filter == "done":
                rows = [r for r in rows if self.status_key(r["id"]) in ("calibrated", "builtin")]
        rows.sort(key=lambda r: (r["geometry"] != "VALID", (r["name"] or "~").lower(), r["id"]))
        return rows

    def set_filter(self, key):
        self.filter = key; self.filter_btns[key].setChecked(True); self.refresh_list()

    def _thumb(self, mid):
        if mid not in self._thumbs:
            e = self.cat.maps.get(mid) or {}
            img = cv2.imread(str(self.cat.root / e["png"])) if self.cat.has(mid) else None
            self._thumbs[mid] = thumb(img)
        return self._thumbs[mid]

    def refresh_list(self, *_):
        rows = self._rows(); shown = rows[:LIST_LIMIT]
        self.table.blockSignals(True); self.table.clearContents(); self.table.setRowCount(0); self.table.setRowCount(len(shown))
        for i, r in enumerate(shown):
            ok = self._known(r["id"])
            it = QTableWidgetItem(QIcon(self._thumb(r["id"])), "  " + (r["name"] or f"Unknown map {r['id']}"))
            it.setData(Qt.ItemDataRole.UserRole, r["id"]); f = it.font(); f.setBold(ok); it.setFont(f)
            items = [it, QTableWidgetItem(r["street"] or ""), QTableWidgetItem(r["id"])]
            for j, x in enumerate(items):
                if not ok:
                    x.setForeground(QColor(T.TEXT_FAINT)); x.setToolTip("Unknown map id - this map cannot be calibrated")
                self.table.setItem(i, j, x)
            geo = r["geometry"] == "VALID"
            self.table.setCellWidget(i, 3, self._cell(badge("VALID" if geo else "NONE", "ok" if geo else "idle")))
            sk = self.status_key(r["id"]); txt, tone = STATUS[sk]
            self.table.setCellWidget(i, 4, self._cell(badge(txt, tone) if sk != "nogeo" else label("-", "muted")))
        self.table.blockSignals(False)
        more = f" - showing the first {LIST_LIMIT}, refine the search" if len(rows) > LIST_LIMIT else ""
        self.count.setText(f"{len(rows)} map{'s' if len(rows) != 1 else ''}{more}")
        if not self.select_row(self.mid):
            self.table.clearSelection()
        self._update()

    @staticmethod
    def _cell(w):
        box = QWidget(); h = QHBoxLayout(box); h.setContentsMargins(6, 0, 6, 0); h.addWidget(w); h.addStretch(1)
        return box

    def select_row(self, mid):
        if not mid:
            return False
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).data(Qt.ItemDataRole.UserRole) == mid:
                self.table.blockSignals(True); self.table.selectRow(i); self.table.blockSignals(False); return True
        return False

    def select_map(self, mid):
        """Select a map (also used by tests). A different map invalidates the capture and the checks."""
        if mid != self.mid:
            self.mid = mid; self._reset_capture()
        self.select_row(mid); self._update()

    def _row_selected(self):
        items = self.table.selectedItems()
        if items:
            self.select_map(self.table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole))

    # ================================================================ step 2: capture title
    def _page_capture(self):
        page = QWidget(); h = QHBoxLayout(page); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(T.SPACE_L)
        left = QVBoxLayout(); left.setSpacing(T.SPACE_L)
        f, c = card(); f.setMinimumWidth(240); f.setMaximumWidth(300)
        r = QHBoxLayout(); r.setSpacing(T.SPACE_M); self.info_thumb = QLabel(); self.info_thumb.setFixedSize(96, 66)
        self.info_thumb.setStyleSheet(f"border: 1px solid {T.CARD_BORDER}; border-radius: 6px;"); r.addWidget(self.info_thumb)
        col = QVBoxLayout(); col.setSpacing(2)
        self.info_name = label("", "title", wrap=True); self.info_street = label("", "muted"); self.info_id = label("", "caption")
        for w in (self.info_name, self.info_street, self.info_id):
            col.addWidget(w)
        r.addLayout(col, 1); c.addLayout(r)
        self.info_geo = badge("Geometry: Available", "ok"); self.info_title = badge("Title: -", "idle")
        bl = QVBoxLayout(); bl.setSpacing(T.SPACE_S)
        bl.addWidget(self.info_geo, 0, Qt.AlignmentFlag.AlignLeft); bl.addWidget(self.info_title, 0, Qt.AlignmentFlag.AlignLeft)
        c.addLayout(bl)
        left.addWidget(f); self.left_cards = (f,)
        f2, c2 = card(); f2.setMinimumWidth(240); f2.setMaximumWidth(300)
        hr = QHBoxLayout(); hr.addWidget(icon_label("list", T.ACCENT, T.ICON_M)); hr.addWidget(label("How to capture the title", "title")); hr.addStretch(1)
        c2.addLayout(hr)
        for i, t in enumerate(("Grab a frame from the game (minimap in full mode, top-left).",
                               "Drag a rectangle around the map-name line (the second line).",
                               "The app tightens the selection to the text automatically."), 1):
            rr = QHBoxLayout(); rr.setSpacing(T.SPACE_M)
            n = QLabel(str(i)); n.setFixedSize(24, 24); n.setAlignment(Qt.AlignmentFlag.AlignCenter)
            n.setStyleSheet(f"background: {T.FIELD}; color: {T.TEXT}; border-radius: 12px; font-weight: 600;")
            rr.addWidget(n, 0, Qt.AlignmentFlag.AlignTop); rr.addWidget(label(t, wrap=True), 1); c2.addLayout(rr)
        c2.addStretch(1); left.addWidget(f2, 1); h.addLayout(left); self.left_cards = (f, f2)

        mid = QVBoxLayout(); mid.setSpacing(T.SPACE_M)
        f3, c3 = card(); c3.setContentsMargins(T.SPACE_M, T.SPACE_M, T.SPACE_M, T.SPACE_M)
        self.view = TitleView(selectable=True); self.view.setMinimumSize(340, 260); self.view.rect_selected.connect(self._on_drag)
        self.conn_row = QFrame(); self.conn_row.setObjectName("connrow")
        self.conn_row.setStyleSheet(f"QFrame#connrow {{ background: {tint(T.WARNING, 0.10)}; border: 1px solid "
                                    f"{tint(T.WARNING, 0.45)}; border-radius: {T.RADIUS_CONTROL}px; }}")
        crl = QHBoxLayout(self.conn_row); crl.setContentsMargins(T.SPACE_M, T.SPACE_S, T.SPACE_S, T.SPACE_S)
        crl.addWidget(icon_label("plug", T.WARNING, T.ICON_M))
        crl.addWidget(label("Not connected to the game. Connect to grab a frame - no keys are pressed.", wrap=True), 1)
        self.conn_btn = _btn("Connect", "plug", "Watch the game (no keys are pressed)"); self.conn_btn.clicked.connect(self._connect)
        crl.addWidget(self.conn_btn); self.conn_row.hide(); c3.addWidget(self.conn_row)
        self.info_compact = label("", wrap=True); self.info_compact.hide(); c3.addWidget(self.info_compact)
        c3.addWidget(self.view, 1)
        tbw = QWidget(); tb = FlowLayout(tbw)
        self.grab_btn = _btn("Grab Frame", "camera", "Take the latest frame of the game (lossless)"); self.grab_btn.clicked.connect(self.grab_frame)
        self.reset_btn = _btn("Reset Selection", "rotate-ccw"); self.reset_btn.clicked.connect(self.reset_selection)
        tb.addWidget(self.grab_btn); tb.addWidget(self.reset_btn)
        self.zoom_out = _btn("-", tip="Show more of the screen"); self.zoom_out.setFixedWidth(40); self.zoom_out.clicked.connect(lambda: self.set_zoom(self.zoom - 1))
        self.zoom_lab = label(ZOOMS[1], "muted"); self.zoom_lab.setMinimumWidth(64); self.zoom_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_in = _btn("+", tip="Zoom in on the title"); self.zoom_in.setFixedWidth(40); self.zoom_in.clicked.connect(lambda: self.set_zoom(self.zoom + 1))
        zw = QWidget(); zl = QHBoxLayout(zw); zl.setContentsMargins(0, 0, 0, 0); zl.setSpacing(T.SPACE_XS)
        for w in (self.zoom_out, self.zoom_lab, self.zoom_in):
            zl.addWidget(w)
        tb.addWidget(zw); c3.addWidget(tbw); mid.addWidget(f3, 1); h.addLayout(mid, 1)

        right = QVBoxLayout(); right.setSpacing(T.SPACE_M)
        f4, c4 = card(); f4.setMinimumWidth(300); f4.setMaximumWidth(380)
        hr = QHBoxLayout(); hr.addWidget(icon_label("shield-alert", T.ACCENT, T.ICON_M)); hr.addWidget(label("Validation", "title")); hr.addStretch(1)
        c4.addLayout(hr)
        self.check_btn = _btn("Check Selection", "scan-search", "Run the title and geometry checks", primary=True)
        self.check_btn.clicked.connect(self.check); c4.addWidget(self.check_btn)
        self.summary_rows = []
        for g, _, _ in GROUPS:
            row = QHBoxLayout(); row.setSpacing(T.SPACE_S)
            ic = QLabel(); ic.setFixedSize(T.ICON_M, T.ICON_M); row.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
            colw = QVBoxLayout(); colw.setSpacing(0); t = label(g); t.setStyleSheet("font-weight: 600;")
            m = label("", "caption", wrap=True); colw.addWidget(t); colw.addWidget(m); row.addLayout(colw, 1)
            c4.addLayout(row); self.summary_rows.append((ic, m))
        self.verdict = QFrame(); self.verdict.setObjectName("verdict"); vl = QHBoxLayout(self.verdict)
        vl.setContentsMargins(T.SPACE_M, T.SPACE_M, T.SPACE_M, T.SPACE_M); vl.setSpacing(T.SPACE_M)
        self.verdict_icon = QLabel(); self.verdict_icon.setFixedSize(26, 26); vl.addWidget(self.verdict_icon, 0, Qt.AlignmentFlag.AlignTop)
        vc = QVBoxLayout(); vc.setSpacing(2); self.verdict_title = label("", "title", wrap=True); self.verdict_text = label("", "caption", wrap=True)
        vc.addWidget(self.verdict_title); vc.addWidget(self.verdict_text); vl.addLayout(vc, 1)
        c4.addWidget(self.verdict); c4.addStretch(1)
        self.details = Collapsible("Advanced details", "scroll-text", "Technical check results (for troubleshooting)")
        self.details_text = QPlainTextEdit(); self.details_text.setReadOnly(True); self.details_text.setMinimumHeight(140)
        self.details.body.addWidget(self.details_text); c4.addWidget(self.details)
        self.check_card = f4
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.Shape.NoFrame); sa.setWidget(f4)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)          # scrolls only if too short
        self.check_scroll = sa; self._fit_check_scroll()   # C1: room for the card AND the vertical scroll bar
        right.addWidget(sa, 1)
        foot = QHBoxLayout(); foot.setSpacing(T.SPACE_M)
        b = _btn("Back"); b.clicked.connect(lambda: self.go(0)); foot.addWidget(b); foot.addStretch(1)
        self.next2 = _btn("Next: Validate && Save", "chevron-right", primary=True); self.next2.clicked.connect(self.next_step)
        trailing_icon(self.next2); foot.addWidget(self.next2); right.addLayout(foot); h.addLayout(right)
        return page

    def _fit_check_scroll(self):
        sa = self.check_scroll
        sa.setMinimumWidth(self.check_card.minimumWidth() + sa.verticalScrollBar().sizeHint().width() + 2)

    def _connect(self):
        if self.connect_game:
            self.connect_game()
        self._update()

    def grab_frame(self):
        got = self.capture() if self.capture else None
        if not got or got[0] is None or got[1] is None:
            self._set_verdict("bad", "No game frame", ("Not connected - press Connect above, then try again."
                              if self.is_connected and not self.is_connected() else
                              "No frame with a visible minimap. Show the minimap in full mode at the top-left, then try again."))
            return False
        self.frame, self.rect = got[0].copy(), tuple(int(v) for v in got[1])
        self.sel = None; self._invalidate_checks(); self.set_zoom(self.zoom)
        self._set_verdict("info", "Frame captured", "Drag a rectangle around the map-name line.")
        return True

    def set_zoom(self, z):
        self.zoom = max(0, min(len(ZOOMS) - 1, z)); self.zoom_lab.setText(ZOOMS[self.zoom])
        if self.frame is None:
            self._update(); return
        H, W = self.frame.shape[:2]; bx1, by1, bx2, by2 = TC.title_roi(self.rect, self.frame.shape)
        x1, y1, x2, y2 = self.rect
        region = [(0, 0, min(W, bx2 + 40), min(H, y2 + 40)),
                  (bx1, by1, min(W, max(x2, bx1 + 200) + 12), min(H, y2 + 4)),
                  (bx1, by1, min(W, bx1 + 300), by2)][self.zoom]
        self.view_off = region[:2]
        self.view.set_image(self.frame[region[1]:region[3], region[0]:region[2]]); self._show_sel(); self._update()

    def _on_drag(self, x1, y1, x2, y2):
        ox, oy = self.view_off; self.set_selection((x1 + ox, y1 + oy, x2 + ox, y2 + oy))

    def set_selection(self, rough):
        """Rough rectangle in FRAME pixels -> tightened to the title text (as in the existing calibration)."""
        if self.frame is None:
            return
        t = tighten_title_rect(self.frame, rough)
        self.sel = t or tuple(int(v) for v in rough); self._invalidate_checks(); self._show_sel()
        self._set_verdict("info", "Selection ready", "Press Check Selection.")
        self._update()

    def reset_selection(self):
        self.sel = None; self._invalidate_checks(); self._show_sel(); self._update()

    def _show_sel(self):
        ox, oy = self.view_off
        self.view.set_selection(None if self.sel is None else (self.sel[0] - ox, self.sel[1] - oy, self.sel[2] - ox, self.sel[3] - oy))

    def check(self):
        if not (self.mid and self.frame is not None and self.sel):
            return None
        r, v = self.store.submit(self.cat, self.client, self.mid, self.frame, self.rect, self.sel, source="live")
        self.result = r; self.pending = v if r.ok else None
        self.details_text.setPlainText("\n".join(("PASS  " if ok else "FAIL  ") + f"{n}: {d}" for n, (ok, d) in r.checks.items()))
        if r.ok:
            self._set_verdict("info", "Checks passed - ready for live verification",
                              "The title is clear and unique and the geometry fits. Continue to verify and save.")
        else:
            keep = " Your existing calibration of this map stays in use." if self.store.status(self.client, self.mid)["active"] else ""
            self._set_verdict("bad", "Not ready", "Fix the items marked above, then check again." + keep)
        self._update_preview(); self._update()
        return r

    def _update_preview(self):
        if self.frame is None or self.result is None or not self.cat.has(self.mid):
            self.preview.set(None, None); return
        x1, y1, x2, y2 = self.rect; crop = self.frame[y1:y2, x1:x2].copy(); S = 3
        img = cv2.resize(crop, None, fx=S, fy=S, interpolation=cv2.INTER_NEAREST)
        ok, _, (dx, dy) = self.store.alignment(self.cat, self.mid, self.frame, self.rect)
        geo = self.cat.geometry(self.mid)
        for a, b, c, d in geo["floors"]:                                  # cyan platforms, red ropes (as the overlay)
            cv2.line(img, (int((a + dx) * S), int((b + dy) * S)), (int((c + dx) * S), int((d + dy) * S)), (255, 255, 0), 2)
        for x, t, b, _ in geo["ropes"]:
            cv2.line(img, (int((x + dx) * S), int((t + dy) * S)), (int((x + dx) * S), int((b + dy) * S)), (90, 90, 255), 2)
        self.preview.set(img, ok); self.align_ok = ok

    # ================================================================ step 3: validate & save
    def _page_save(self):
        page = QWidget(); h = QHBoxLayout(page); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(T.SPACE_L)
        f, c = card(); hr = QHBoxLayout(); hr.addWidget(icon_label("map", T.TEXT_MUTED, T.ICON_S))
        hr.addWidget(label("GEOMETRY ON THE CAPTURED MINIMAP", "overline")); hr.addStretch(1); c.addLayout(hr)
        self.preview = GeoPreview(); c.addWidget(self.preview, 1)
        self.preview_note = label("Cyan = platforms, red = ropes. They must sit on the minimap's platforms.", "caption", wrap=True)
        c.addWidget(self.preview_note); h.addWidget(f, 3)

        right = QVBoxLayout(); right.setSpacing(T.SPACE_M)
        self.state_card, sc = card("statecard"); right.addWidget(self.state_card)
        r = QHBoxLayout(); r.setSpacing(T.SPACE_M); self.state_icon = QLabel(); self.state_icon.setFixedSize(30, 30)
        r.addWidget(self.state_icon, 0, Qt.AlignmentFlag.AlignTop); cc = QVBoxLayout(); cc.setSpacing(2)
        self.state_title = label("", "headline", wrap=True); self.state_text = label("", "muted", wrap=True)
        cc.addWidget(self.state_title); cc.addWidget(self.state_text); r.addLayout(cc, 1); sc.addLayout(r)
        self.facts = {}
        for key, name, ic in (("map", "Map", "map-pin"), ("geo", "Geometry", "map"), ("title", "Title checks", "scan-search"),
                              ("cal", "Calibration", "save")):
            row = QHBoxLayout(); row.setSpacing(T.SPACE_S); row.addWidget(icon_label(ic, T.TEXT_MUTED, T.ICON_S))
            n = label(name + ":", "muted"); n.setFixedWidth(96); row.addWidget(n); v = label("", wrap=True); row.addWidget(v, 1)
            sc.addLayout(row); self.facts[key] = v
        self.note = Notice("triangle-alert", IDENTITY_NOTE, "warn"); right.addWidget(self.note)
        cr = QHBoxLayout(); cr.setSpacing(T.SPACE_S)
        self.confirm = QCheckBox(); self.confirm.toggled.connect(self._update); cr.addWidget(self.confirm, 0, Qt.AlignmentFlag.AlignTop)
        self.confirm_text = ClickLabel(self.confirm); cr.addWidget(self.confirm_text, 1)
        self.confirm_row = QWidget(); self.confirm_row.setLayout(cr); right.addWidget(self.confirm_row)
        self.progress = QProgressBar(); self.progress.setRange(0, LIVE_FRAMES); self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8); self.progress.hide(); right.addWidget(self.progress)
        self.progress_text = label("", "caption"); self.progress_text.hide(); right.addWidget(self.progress_text)
        right.addStretch(1)
        foot = QHBoxLayout(); foot.setSpacing(T.SPACE_M)
        self.back3 = _btn("Back"); self.back3.clicked.connect(lambda: self.go(1)); foot.addWidget(self.back3)
        self.another = _btn("Calibrate another map", "refresh-cw"); self.another.clicked.connect(self.restart); foot.addWidget(self.another)
        foot.addStretch(1)
        self.close_btn = _btn("Close"); self.close_btn.clicked.connect(self.accept); foot.addWidget(self.close_btn)
        self.save_btn = success_button("Verify && Save Calibration"); self.save_btn.clicked.connect(self.verify_and_save)
        foot.addWidget(self.save_btn); right.addLayout(foot)
        foot_w = right.takeAt(right.count() - 1).layout()                 # footer stays visible, the rest may scroll
        w = QWidget(); w.setLayout(right)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.Shape.NoFrame); sa.setWidget(w)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col = QVBoxLayout(); col.setSpacing(T.SPACE_M); col.addWidget(sa, 1); col.addLayout(foot_w)
        holder = QWidget(); holder.setLayout(col); holder.setMinimumWidth(400); h.addWidget(holder, 2)
        self.save_right = holder; self.save_split = h
        return page

    def verify_and_save(self):
        if self.pending is None or not self.confirm.isChecked() or self.saved:
            return None
        self.save_btn.setEnabled(False); self.back3.setEnabled(False); self.progress.setValue(0)
        self.progress.show(); self.progress_text.show()
        live = []
        for i in range(LIVE_FRAMES):
            self.progress_text.setText(f"Verifying live - keep the game still ({i + 1}/{LIVE_FRAMES})")
            QApplication.processEvents()
            got = self.capture() if self.capture else None
            if got and got[0] is not None and got[1] is not None:
                live.append((got[2], got[0].copy(), tuple(int(v) for v in got[1])))
            self.progress.setValue(i + 1); self.sleep(LIVE_DT)
        r = self.store.confirm(self.cat, self.client, self.mid, self.pending, live, user_confirmed=True)
        self.progress.hide(); self.progress_text.hide(); self.pending = None
        if r.ok:
            self.saved = True
            if self.on_change:
                self.on_change()
        self.live_result = r; self.refresh_list(); self._update()
        return r

    def restart(self):
        self.mid = None; self._reset_capture(); self.table.clearSelection(); self.refresh_list(); self.go(0)

    # ================================================================ window size (compact for an 800x600 desktop)
    def showEvent(self, e):
        if not self._fitted:                          # never larger than the screen (the Cosmic launcher: 800x600)
            self._fitted = True
            scr = (self.parent().screen() if self.parent() is not None else None) or QApplication.primaryScreen()
            if scr is not None:
                a = scr.availableGeometry()
                self.resize(max(self.minimumWidth(), min(self.width(), a.width() - 16)),
                            max(self.minimumHeight(), min(self.height(), a.height() - 40)))
        super().showEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e); self.set_compact(self.width() < COMPACT_W or self.height() < COMPACT_H)

    def set_compact(self, on):
        if on == self.compact:
            return
        self.compact = on
        m = T.SPACE_M if on else T.SPACE_XL
        self.layout().setContentsMargins(m, T.SPACE_S if on else T.SPACE_L, m, T.SPACE_S if on else T.SPACE_L)
        self.layout().setSpacing(T.SPACE_S if on else T.SPACE_L)
        self.subtitle.setVisible(not on)
        for f in self.left_cards:                     # step 2: the map card + instructions become one line
            f.setVisible(not on)
        self.info_compact.setVisible(on)
        self.check_card.setMinimumWidth(250 if on else 300); self._fit_check_scroll()
        self.save_right.setMinimumWidth(330 if on else 400)
        self.save_split.setStretch(0, 1 if on else 3); self.save_split.setStretch(1, 1 if on else 2)
        self.save_btn.setText("  Verify && Save" if on else "  Verify && Save Calibration")
        self.another.setText("Another map" if on else "Calibrate another map")
        for i, (wide, narrow) in zip((1, 2, 3, 4), ((150, 110), (100, 90), (110, 90), (200, 160))):
            self.table.setColumnWidth(i, narrow if on else wide)
        self._update()

    # ================================================================ navigation, state, management
    def go(self, i):
        if i == 1 and not self._known(self.mid):
            return
        if i == 2 and (self.result is None or not self.result.ok):
            return
        self.pages.setCurrentIndex(i); self.steps.set_current(i); self._update()

    def next_step(self):
        self.go(min(2, self.pages.currentIndex() + 1))

    def _reset_capture(self):
        self.frame = self.rect = self.sel = None; self.view.set_image(None); self.view.set_selection(None)
        self._invalidate_checks(); self.saved = False
        self._set_verdict("idle", "Not checked yet", "Grab a frame and select the map-name line.")

    def _invalidate_checks(self):
        """Any change of map, frame or selection makes earlier check results stale."""
        self.result = None; self.pending = None; self.live_result = None; self.align_ok = None
        self.details_text.clear(); self.preview.set(None, None)
        if self.confirm.isChecked():
            self.confirm.setChecked(False)

    def delete_calibration(self):
        if not self.mid or self.status_key(self.mid) not in ("calibrated", "pending"):
            return False
        name = self.cat.label(self.mid)
        if not self.ask("Delete calibration", f"Stop using your title calibration of {name}?\n\n"
                        "The map's geometry will no longer be shown until it is calibrated again."):
            return False
        ok = self.store.delete(self.client, self.mid)
        if ok and self.on_change:
            self.on_change()
        self._invalidate_checks(); self.refresh_list()
        return ok

    def _ask(self, title, text):
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def _set_verdict(self, tone, title, text):
        c = {"ok": T.SUCCESS, "info": T.ACCENT, "warn": T.WARNING, "bad": T.DANGER, "idle": T.NEUTRAL}[tone]
        ic = {"ok": "circle-check", "info": "info", "warn": "triangle-alert", "bad": "octagon-x", "idle": "circle-dashed"}[tone]
        self.verdict.setStyleSheet(f"QFrame#verdict {{ background: {tint(c, 0.10)}; border: 1px solid {tint(c, 0.5)}; "
                                   f"border-radius: {T.RADIUS_CONTROL}px; }}")
        self.verdict_icon.setPixmap(pixmap(ic, c, 26)); self.verdict_title.setText(title)
        self.verdict_title.setStyleSheet(f"color: {c};"); self.verdict_text.setText(text); self.verdict_tone = tone

    def _update(self, *_):
        page = self.pages.currentIndex(); mid = self.mid; valid = self._known(mid); has_geo = bool(mid) and self.cat.has(mid)
        # step 1
        self.next1.setEnabled(valid)
        sk = self.status_key(mid) if mid else None
        self.delete_btn.setEnabled(sk in ("calibrated", "pending"))
        if not mid:
            self.select_note.setText("Select a map to calibrate.")
            self.select_note.setStyleSheet(f"color: {T.TEXT_MUTED};")
        elif not valid:
            self.select_note.setText(f"{mid} is not a known map id, so it cannot be calibrated.")
            self.select_note.setStyleSheet(f"color: {T.WARNING};")
        else:
            extra = {"builtin": " It already has a built-in title; a calibration of yours would replace it.",
                     "calibrated": " It is already calibrated; a new calibration replaces it only after it is verified."}.get(sk, "")
            nogeo = "" if has_geo else (" No geometry for this map: its title is calibrated for recognition only "
                                        "(no alignment check, no geometry lines).")
            self.select_note.setText(f"Selected: {self.cat.label(mid)}.{extra}{nogeo}")
            self.select_note.setStyleSheet(f"color: {T.TEXT_MUTED};")
        # step 2
        self.conn_row.setVisible(bool(self.is_connected) and not self.is_connected())
        self.grab_btn.setEnabled(valid)
        self.reset_btn.setEnabled(self.sel is not None)
        self.zoom_out.setEnabled(self.frame is not None and self.zoom > 0)
        self.zoom_in.setEnabled(self.frame is not None and self.zoom < len(ZOOMS) - 1)
        self.check_btn.setEnabled(valid and self.frame is not None and self.sel is not None)
        self.check_btn.setToolTip("" if self.check_btn.isEnabled() else "Grab a frame and select the map-name line first")
        passed = self.result is not None and self.result.ok
        self.next2.setEnabled(passed)
        self.next2.setToolTip("" if passed else "Check the selection first" if self.result is None else
                              "The checks did not pass - fix the items marked in red and check again")
        for (ic, msg), (_, ok, text) in zip(self.summary_rows, summarize(self.result)):
            ic.setPixmap(pixmap("circle-dashed" if ok is None else "circle-check" if ok else "octagon-x",
                                T.TEXT_FAINT if ok is None else T.SUCCESS if ok else T.DANGER, T.ICON_M))
            msg.setText(text); msg.setStyleSheet(f"color: {T.TEXT_MUTED if ok is not False else T.WARNING};")
        if valid:
            self.info_thumb.setPixmap(thumb(cv2.imread(str(self.cat.root / self.cat.maps[mid]['png'])) if has_geo else None,
                                            96, 66))
            e = self.cat.maps.get(mid) or self.cat.names().get(mid) or {}
            self.info_name.setText(e.get("name") or f"Unknown map {mid}"); self.info_street.setText(e.get("street") or "")
            self.info_id.setText(f"ID {mid}")
            txt, tone = STATUS[sk]
            restyle(self.info_title, f"Title: {txt}", tone)
            restyle(self.info_geo, "Geometry: Available" if has_geo else "Geometry: None (title only)",
                    "ok" if has_geo else "idle")
            self.info_compact.setText(f"<b>{e.get('name') or mid}</b> &nbsp;·&nbsp; {e.get('street') or ''} &nbsp;·&nbsp; ID {mid}"
                                      f" &nbsp;·&nbsp; Title: {txt}<br><span style='color:{T.TEXT_MUTED}'>Grab a frame, drag a "
                                      f"box around the map-name line (second line) - it is tightened to the text.</span>")
        # step 3
        self._update_step3()

    def _update_step3(self):
        mid = self.mid; r = self.result; live = getattr(self, "live_result", None)
        name = self.cat.label(mid) if mid else ""
        geo = bool(mid) and self.cat.has(mid)
        self.confirm_text.setText(f'I confirm the game shows <b>{name}</b> and the cyan lines sit on its platforms.' if geo
                                  else f'I confirm the game shows <b>{name}</b> (no geometry for this map - title only).')
        self.facts["map"].setText(f"{name} ({mid})" if mid else "-")
        self.facts["geo"].setText("Valid" if geo else "None - title only" if mid else "-")
        self.facts["title"].setText("-" if r is None else "Passed" if r.ok else "Failed - go back to Capture Title")
        active = self.store.status(self.client, mid)["active"] if mid else None
        if self.saved:
            self.facts["cal"].setText("Calibrated - in use")
        elif r is not None and r.ok:
            self.facts["cal"].setText("Pending verification" + (" (your current calibration stays in use until this one is "
                                                                 "verified)" if active else ""))
        else:
            self.facts["cal"].setText(STATUS[self.status_key(mid)][0] if mid else "-")
        if self.saved:
            tone, ic, title, text = "ok", "circle-check", "Calibration saved", (
                f"{name} is now recognised by its title" + (" and its geometry is shown automatically (display only)."
                                                             if geo else " (display only; no geometry for this map)."))
        elif live is not None and not live.ok:
            tone, ic, title, text = "bad", "octagon-x", "Live verification failed", (
                "Not saved. " + self._live_reason(live) + (" Your existing calibration is unchanged." if active else "")
                + " Go back, grab a new frame and try again.")
        elif r is not None and r.ok:
            tone, ic, title, text = "info", "shield-alert", "Ready for live verification", (
                "The checks passed. Confirm below, keep the map on screen and press Verify & Save - about 1 second.")
        elif r is not None:
            tone, ic, title, text = "bad", "octagon-x", "Not ready", next((m for _, ok, m in summarize(r) if ok is False), "")
        else:
            tone, ic, title, text = "idle", "circle-dashed", "Not checked yet", "Capture and check the title first."
        c = {"ok": T.SUCCESS, "info": T.ACCENT, "bad": T.DANGER, "idle": T.NEUTRAL}[tone]
        self.state_card.setStyleSheet(f"QFrame#statecard {{ background: {tint(c, 0.08)}; border: 1px solid {tint(c, 0.5)}; "
                                      f"border-radius: {T.RADIUS}px; }}")
        self.state_icon.setPixmap(pixmap(ic, c, 30)); self.state_title.setText(title)
        self.state_title.setStyleSheet(f"color: {c};"); self.state_text.setText(text)
        ready = self.pending is not None and r is not None and r.ok and not self.saved
        self.confirm_row.setVisible(not self.saved and not (r is not None and not r.ok)); self.confirm.setEnabled(ready); self.confirm_text.setEnabled(ready); self.note.setVisible(not self.saved and not (r is not None and not r.ok))
        self.save_btn.setVisible(not self.saved); self.save_btn.setEnabled(ready and self.confirm.isChecked())
        self.save_btn.setToolTip("" if self.save_btn.isEnabled() else
                                 "Confirm what the game shows first" if ready else "Only a selection that passed the checks can be saved")
        self.back3.setEnabled(not self.saved); self.another.setVisible(self.saved); self.close_btn.setVisible(True)
        self.preview_note.setText("Cyan = platforms, red = ropes. They must sit on the minimap's platforms."
                                  if getattr(self, "align_ok", None) is not False else
                                  "Alignment rejected: the geometry does not fit this minimap (shown where it would be).")
        self.preview_note.setStyleSheet(f"color: {T.DANGER if getattr(self, 'align_ok', None) is False else T.TEXT_MUTED};")

    @staticmethod
    def _live_reason(r):
        bad = [n for n, (ok, _) in r.checks.items() if not ok]
        if "live frames" in bad:
            return "Not enough live frames were received (is the game still connected?)."
        if "live identity and alignment" in bad:
            return "During the live check the title or the geometry was not recognised steadily (screen change or fade?)."
        if "user confirmation" in bad:
            return "Your confirmation is required."
        return "The calibration could not be verified."
