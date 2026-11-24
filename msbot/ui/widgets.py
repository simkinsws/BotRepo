"""ImageView: shows a BGR frame scaled to fit (aspect kept) and, when selectable, reports drag-rectangles and clicks in
FRAME pixel coordinates (so templates and regions are cut from the full-resolution frame, never the scaled view)."""
import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget


def to_qimage(bgr):
    bgr = np.ascontiguousarray(bgr)
    h, w = bgr.shape[:2]
    return QImage(bgr.data, w, h, bgr.strides[0], QImage.Format.Format_BGR888).copy()


class ImageView(QWidget):
    rect_selected = Signal(int, int, int, int)      # x1, y1, x2, y2 in frame pixels
    point_clicked = Signal(int, int)

    def __init__(self, selectable=False, parent=None):
        super().__init__(parent)
        self.selectable = selectable
        self._img = None; self._size = (0, 0); self._drag = None; self._sel = None
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if selectable:
            self.setCursor(Qt.CursorShape.CrossCursor)

    def set_image(self, bgr):
        if bgr is None:
            self._img = None
        else:
            self._img = to_qimage(bgr); self._size = (bgr.shape[1], bgr.shape[0])
        self.update()

    def set_selection(self, rect):
        self._sel = rect; self.update()

    # geometry
    def _target(self):
        w, h = self._size
        if not w:
            return QRectF()
        s = min(self.width() / w, self.height() / h)
        return QRectF((self.width() - w * s) / 2, (self.height() - h * s) / 2, w * s, h * s)

    def to_frame(self, p):
        t = self._target()
        if t.isEmpty():
            return None
        s = t.width() / self._size[0]
        x, y = (p.x() - t.x()) / s, (p.y() - t.y()) / s
        return int(min(max(x, 0), self._size[0])), int(min(max(y, 0), self._size[1]))

    def to_view(self, x, y):
        t = self._target(); s = t.width() / self._size[0]
        return QPoint(int(t.x() + x * s), int(t.y() + y * s))

    # painting / mouse
    def paintEvent(self, _):
        qp = QPainter(self)
        qp.fillRect(self.rect(), QColor(32, 32, 32))
        if self._img is None:
            qp.setPen(QColor(200, 200, 200)); qp.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "no frame")
            return
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        qp.drawImage(self._target(), self._img)
        sel = self._drag_rect() or self._sel
        if sel:
            qp.setPen(QPen(QColor(255, 255, 255), 1, Qt.PenStyle.DashLine))
            qp.drawRect(QRect(self.to_view(sel[0], sel[1]), self.to_view(sel[2], sel[3])))

    def _drag_rect(self):
        if not self._drag or not self._drag[1]:
            return None
        (x1, y1), (x2, y2) = self._drag
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)

    def mousePressEvent(self, e):
        if self.selectable and self._img is not None and e.button() == Qt.MouseButton.LeftButton:
            p = self.to_frame(e.position())
            if p:
                self._drag = [p, None]

    def mouseMoveEvent(self, e):
        if self._drag:
            self._drag[1] = self.to_frame(e.position()); self.update()

    def mouseReleaseEvent(self, e):
        if not self._drag:
            return
        r = self._drag_rect(); start = self._drag[0]; self._drag = None
        if r and (r[2] - r[0] >= 2 and r[3] - r[1] >= 2):
            self._sel = r; self.rect_selected.emit(*r)
        else:
            self.point_clicked.emit(*start)
        self.update()
