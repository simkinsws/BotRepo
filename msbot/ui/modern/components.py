"""Reusable building blocks of the modern UI. All look values come from theme.py."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import theme as T

q = T.quiet_import()


def label(text="", role=None, wrap=False):
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    return lab


def button(text, icon=None, primary=False, tip=None):
    cls = q.PrimaryPushButton if primary else q.PushButton
    b = cls(icon, text) if icon is not None else cls(text)
    b.setMinimumHeight(T.CONTROL_H)
    if tip:
        b.setToolTip(tip)
    return b


def divider():
    d = QFrame(); d.setObjectName("divider"); return d


class Card(QFrame):
    """Rounded charcoal card with an optional icon + title header; add content to .body (a QVBoxLayout)."""

    def __init__(self, title=None, icon=None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self); lay.setContentsMargins(T.SPACE_L, T.SPACE_L, T.SPACE_L, T.SPACE_L)
        lay.setSpacing(T.SPACE_M)
        if title:
            head = QHBoxLayout(); head.setSpacing(T.SPACE_S)
            if icon is not None:
                iw = q.IconWidget(icon); iw.setFixedSize(18, 18); head.addWidget(iw)
            self.title = label(title, "cardTitle"); head.addWidget(self.title); head.addStretch(1)
            self.header = head
            lay.addLayout(head)
        self.body = lay


class Field(QWidget):
    """'Label: control' pair that keeps together when a row wraps."""

    def __init__(self, text, control, min_w=None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(T.SPACE_S)
        self.label = label(text, "muted"); lay.addWidget(self.label)
        lay.addWidget(control, 1)
        if min_w:
            control.setMinimumWidth(min_w)
        control.setMinimumHeight(T.CONTROL_H)
        self.control = control


class FlowRow(QWidget):
    """A row of controls that wraps onto the next line when the window is narrow (compact mode)."""

    def __init__(self, widgets=(), parent=None):
        super().__init__(parent)
        self.flow = q.FlowLayout(self, needAni=False)
        self.flow.setContentsMargins(0, 0, 0, 0)
        self.flow.setHorizontalSpacing(T.SPACE_S); self.flow.setVerticalSpacing(T.SPACE_S)
        for w in widgets:
            self.flow.addWidget(w)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def add(self, w):
        self.flow.addWidget(w); return w


class Dot(QWidget):
    """Small status dot (colour from theme)."""

    def __init__(self, color=T.TEXT_FAINT, parent=None):
        super().__init__(parent); self.color = color; self.setFixedSize(10, 10)

    def set_color(self, c):
        if c != self.color:
            self.color = c; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(self.color)); p.drawEllipse(1, 1, 8, 8)

    def sizeHint(self):
        return QSize(10, 10)


class InfoRow(QWidget):
    """'Name   value' line of a status card; the value wraps."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(T.SPACE_M)
        self.dot = Dot(); lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        self.name = label(name, "muted"); self.name.setFixedWidth(96); lay.addWidget(self.name, 0, Qt.AlignmentFlag.AlignTop)
        self.value = label("-", wrap=True); lay.addWidget(self.value, 1)

    def set(self, text, color=None):
        if self.value.text() != text:
            self.value.setText(text)
        self.dot.set_color(color or T.TEXT_FAINT)
