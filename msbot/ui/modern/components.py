"""Reusable building blocks of the modern UI. All look values come from theme.py, all icons from icons.py (Lucide)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from . import theme as T
from .icons import icon, pixmap

q = T.quiet_import()
TONE = {"ok": T.SUCCESS, "info": T.ACCENT, "warn": T.WARNING, "bad": T.DANGER, "idle": T.NEUTRAL}


def label(text="", role=None, wrap=False):
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    return lab


def icon_label(name, color=T.TEXT_MUTED, size=T.ICON_M):
    lab = QLabel(); lab.setPixmap(pixmap(name, color, size)); lab.setFixedSize(size, size)
    return lab


def button(text, icon_name=None, tip=None, primary=False):
    """Secondary (default) or accent button, Lucide icon, tooltip."""
    b = (q.PrimaryPushButton if primary else q.PushButton)(text)
    if icon_name:
        b.setIcon(icon(icon_name, T.BG if primary else T.TEXT, T.ICON_S, disabled=T.TEXT_FAINT))   # primary: dark text
    b.setMinimumHeight(T.CONTROL_H)
    if tip:
        b.setToolTip(tip)
    return b


def spin_box(lo, hi):
    """Number field. QFluentWidgets' SpinBox lays out its text field 1 px wide on PySide6 6.12 (value invisible,
    found 24 Nov 2026), so this is a standard Qt spin box styled with the theme tokens."""
    from PySide6.QtWidgets import QSpinBox
    s = QSpinBox(); s.setRange(lo, hi); s.setMinimumHeight(T.CONTROL_H)
    s.setStyleSheet(f"""
        QSpinBox {{ background: {T.FIELD}; color: {T.TEXT}; border: 1px solid {T.CARD_BORDER};
                    border-radius: {T.RADIUS_CONTROL}px; padding: 0 10px; selection-background-color: {T.ACCENT}; }}
        QSpinBox:hover {{ border-color: {T.TEXT_FAINT}; }}
        QSpinBox:focus {{ border: 1px solid {T.ACCENT}; }}
        QSpinBox::up-button, QSpinBox::down-button {{ width: 22px; border: none; background: transparent; }}""")
    return s


class FlowButtons(QWidget):
    """Buttons that wrap onto the next line when the page is narrow (compact)."""

    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.flow = q.FlowLayout(self, needAni=False); self.flow.setContentsMargins(0, 0, 0, 0)
        self.flow.setHorizontalSpacing(T.SPACE_S); self.flow.setVerticalSpacing(T.SPACE_S)
        for b in buttons:
            self.flow.addWidget(b)


class AreaBar(QWidget):
    """Visual farming area: the LEFT..RIGHT edges as a band on a track, your position as a dot (green inside,
    amber outside). Replaces raw minimap distances; used on the Dashboard and the Farming page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.left = self.right = self.x = None
        self.setMinimumHeight(30); self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, left, right, x):
        if (left, right, x) != (self.left, self.right, self.x):
            self.left, self.right, self.x = left, right, x; self.update()

    def inside(self):
        return None if None in (self.left, self.right, self.x) else self.left - 1 <= self.x <= self.right + 1

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QFont, QPen
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height(); ty = 11
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(T.FIELD)); p.drawRoundedRect(QRectF(0, ty - 3, w, 6), 3, 3)
        if self.left is None or self.right is None:
            p.setPen(QColor(T.TEXT_FAINT)); f = QFont(p.font()); f.setPointSize(T.SIZE_CAPTION); p.setFont(f)
            p.drawText(QRectF(0, ty + 6, w, h - ty - 6), Qt.AlignmentFlag.AlignLeft, "Edges not set")
            return
        xs = [self.left, self.right] + ([self.x] if self.x is not None else [])
        lo, hi = min(xs), max(xs); pad = max(4.0, (hi - lo) * 0.12); lo, hi = lo - pad, hi + pad
        px = lambda v: 6 + (v - lo) / (hi - lo) * (w - 12)
        a, b = px(self.left), px(self.right)
        band = QColor(T.ACCENT); band.setAlphaF(0.55)
        p.setBrush(band); p.drawRoundedRect(QRectF(a, ty - 3, b - a, 6), 3, 3)
        p.setPen(QPen(QColor(T.ACCENT), 2))
        for e in (a, b):
            p.drawLine(int(e), ty - 7, int(e), ty + 7)
        f = QFont(p.font()); f.setPointSize(T.SIZE_CAPTION); p.setFont(f); p.setPen(QColor(T.TEXT_MUTED))
        p.drawText(QRectF(a - 30, ty + 8, 60, 14), Qt.AlignmentFlag.AlignHCenter, "L")
        p.drawText(QRectF(b - 30, ty + 8, 60, 14), Qt.AlignmentFlag.AlignHCenter, "R")
        if self.x is not None:
            c = QColor(T.SUCCESS if self.inside() else T.WARNING)
            p.setPen(QPen(QColor(T.CARD), 2)); p.setBrush(c); p.drawEllipse(QRectF(px(self.x) - 6, ty - 6, 12, 12))


def danger_button(text, icon_name, tip=None):
    """Destructive action (Clear ...): red outline, visually apart from normal configuration buttons."""
    b = QPushButton("  " + text); b.setCursor(Qt.CursorShape.PointingHandCursor); b.setMinimumHeight(T.CONTROL_H)
    b.setIcon(icon(icon_name, T.DANGER, T.ICON_S, disabled=T.TEXT_FAINT))
    b.setStyleSheet(f"""QPushButton {{ background: transparent; color: {T.DANGER}; border: 1px solid {tint(T.DANGER, 0.6)};
        border-radius: {T.RADIUS_CONTROL}px; padding: 0 12px; }}
        QPushButton:hover {{ background: {tint(T.DANGER, 0.12)}; }}
        QPushButton:pressed {{ background: {tint(T.DANGER, 0.2)}; }}
        QPushButton:disabled {{ color: {T.TEXT_FAINT}; border-color: {T.CARD_BORDER}; }}""")
    if tip:
        b.setToolTip(tip)
    return b


class StepIndicator(QWidget):
    """Numbered steps joined by a line: done = filled blue with a check, current = filled blue, next = outlined."""

    def __init__(self, n, parent=None):
        super().__init__(parent)
        self.n, self.current = n, 0; self.setFixedHeight(40); self.setMinimumWidth(48 * n)

    def set_current(self, i):
        if i != self.current:
            self.current = i; self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QFont, QPen
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r, w = 15, self.width(); cy = self.height() / 2
        xs = [r + 2 + i * (w - 2 * r - 4) / max(1, self.n - 1) for i in range(self.n)]
        for i in range(self.n - 1):
            p.setPen(QPen(QColor(T.ACCENT if i < self.current else T.CARD_BORDER), 2))
            p.drawLine(QPointF(xs[i] + r, cy), QPointF(xs[i + 1] - r, cy))
        f = QFont(self.font()); f.setBold(True); p.setFont(f)
        for i, x in enumerate(xs):
            done, cur = i < self.current, i == self.current
            p.setPen(QPen(QColor(T.ACCENT if (done or cur) else T.TEXT_FAINT), 2))
            p.setBrush(QColor(T.ACCENT if (done or cur) else T.CARD))
            p.drawEllipse(QPointF(x, cy), r, r)
            p.setPen(QColor(T.ON_COLOR if (done or cur) else T.TEXT_MUTED))
            p.drawText(QRectF(x - r, cy - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "✓" if done else str(i + 1))


class ActionButton(QPushButton):
    """Large semantic action (Start = green, Stop = red): solid colour, white label + icon, hover/pressed/disabled."""

    def __init__(self, text, icon_name, color, hover, tip=None, parent=None):
        super().__init__("  " + text, parent)                     # breathing room between icon and label
        self.setIcon(icon(icon_name, T.ON_COLOR, T.ICON_M, disabled=T.TEXT_FAINT)); self.setIconSize(QSize(T.ICON_M, T.ICON_M))
        self.setMinimumHeight(T.ACTION_H); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if tip:
            self.setToolTip(tip)
        self.setStyleSheet(f"""
            QPushButton {{ background: {color}; color: {T.ON_COLOR}; border: none; border-radius: {T.RADIUS_CONTROL}px;
                           font-size: {T.SIZE_TITLE}pt; font-weight: 600; padding: 0 12px; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed {{ background: {color}; padding-top: 2px; }}
            QPushButton:disabled {{ background: {T.FIELD}; color: {T.TEXT_FAINT}; }}""")


def divider():
    d = QFrame(); d.setObjectName("divider"); return d


class Card(QFrame):
    """Rounded charcoal card; optional overline title. Content goes into .body (QVBoxLayout)."""

    def __init__(self, title=None, icon_name=None, parent=None, pad=T.SPACE_L):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self); lay.setContentsMargins(pad, pad, pad, pad); lay.setSpacing(T.SPACE_M)
        self.header = None
        if title:
            head = QHBoxLayout(); head.setSpacing(T.SPACE_S)
            if icon_name:
                head.addWidget(icon_label(icon_name, T.TEXT_MUTED, T.ICON_S))
            head.addWidget(label(title.upper(), "overline")); head.addStretch(1)
            self.header = head; lay.addLayout(head)
        self.body = lay


class Dot(QWidget):
    def __init__(self, color=T.NEUTRAL, size=10, parent=None):
        super().__init__(parent); self.color, self.d = color, size; self.setFixedSize(size, size)

    def set_color(self, c):
        if c != self.color:
            self.color = c; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(self.color)); p.drawEllipse(0, 0, self.d, self.d)


class Bar(QWidget):
    """Thin progress bar (HP)."""

    def __init__(self, parent=None):
        super().__init__(parent); self.v, self.color = 0.0, T.SUCCESS; self.setFixedHeight(4)

    def set(self, v, color):
        self.v, self.color = v, color; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.FIELD)); p.drawRoundedRect(self.rect(), 2, 2)
        r = self.rect(); r.setWidth(int(r.width() * self.v))
        p.setBrush(QColor(self.color)); p.drawRoundedRect(r, 2, 2)


class StatusTile(QFrame):
    """One simple status: icon, title, big value with a semantic dot, short hint; optional bar."""

    def __init__(self, icon_name, title, tip, parent=None):
        super().__init__(parent)
        self.setObjectName("tile"); self.setToolTip(tip); self.icon_name = icon_name
        lay = QVBoxLayout(self); lay.setContentsMargins(T.SPACE_M + 2, T.SPACE_M, T.SPACE_M + 2, T.SPACE_M)
        lay.setSpacing(T.SPACE_XS + 2)
        top = QHBoxLayout(); top.setSpacing(T.SPACE_S)
        self.ic = icon_label(icon_name, T.TEXT_MUTED, T.ICON_TILE); top.addWidget(self.ic)
        top.addWidget(label(title.upper(), "overline")); top.addStretch(1)
        self.dot = Dot(); top.addWidget(self.dot)
        lay.addLayout(top)
        self.value = label("-", "value"); lay.addWidget(self.value)
        self.sub = label("", "caption", wrap=True); lay.addWidget(self.sub)
        self.bar = Bar(); self.bar.hide(); lay.addWidget(self.bar)
        self.extra = None
        lay.addStretch(1)
        self.setMinimumHeight(104)

    def set(self, t):
        c = TONE.get(t.tone, T.NEUTRAL)
        if self.value.text() != t.value:
            self.value.setText(t.value)
        if self.sub.text() != t.sub:
            self.sub.setText(t.sub)
        self.dot.set_color(c)
        if self.extra is not None:
            self.sub.setVisible(False)
        if t.progress is None:
            self.bar.hide()
        else:
            self.bar.show(); self.bar.set(t.progress, c)


def icon_well(name, color=T.TEXT_MUTED, size=T.ICON_WELL):
    """Icon on a rounded raised square (compact tiles and switch rows)."""
    lab = QLabel(); lab.setFixedSize(size, size); lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setStyleSheet(f"background: {T.SURFACE_2}; border-radius: {T.RADIUS_CONTROL}px;")
    lab.setPixmap(pixmap(name, color, T.ICON_M)); return lab


class CompactTile(StatusTile):
    """Compact status tile: icon well | title, value, hint (+ optional extras in .body) | dot (+ optional .side widget).
    Same API as StatusTile (value, sub, dot, bar, extra, set())."""

    def __init__(self, icon_name, title, tip, parent=None):
        QFrame.__init__(self, parent)
        self.setObjectName("tile"); self.setToolTip(tip); self.icon_name = icon_name
        lay = QHBoxLayout(self); lay.setContentsMargins(T.SPACE_M, T.SPACE_M - 2, T.SPACE_M, T.SPACE_M - 2)
        lay.setSpacing(T.SPACE_M)
        self.ic = icon_well(icon_name); lay.addWidget(self.ic, 0, Qt.AlignmentFlag.AlignTop)
        self.body = QVBoxLayout(); self.body.setSpacing(1)
        self.body.addWidget(label(title, "caption"))
        self.value = label("-", "value", wrap=True); self.body.addWidget(self.value)
        self.sub = label("", "caption", wrap=True); self.body.addWidget(self.sub)
        self.bar = Bar(); self.bar.hide(); self.body.addWidget(self.bar)
        self.body.addStretch(1); lay.addLayout(self.body, 1)
        self.side = QVBoxLayout(); self.side.setSpacing(T.SPACE_S)
        self.dot = Dot(); self.side.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignRight); self.side.addStretch(1)
        lay.addLayout(self.side)
        self.extra = None
        self.setMinimumHeight(T.TILE_MIN_H)


class SwitchRow(QFrame):
    """Card row: icon well | title + caption | switch (display options)."""

    def __init__(self, icon_name, title, caption, switch, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QHBoxLayout(self); lay.setContentsMargins(T.SPACE_M, T.SPACE_S + 2, T.SPACE_M, T.SPACE_S + 2)
        lay.setSpacing(T.SPACE_M)
        lay.addWidget(icon_well(icon_name), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout(); col.setSpacing(0)
        col.addWidget(label(title, "title")); self.caption = label(caption, "caption", wrap=True); col.addWidget(self.caption)
        lay.addLayout(col, 1); lay.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)


class TileGrid(QWidget):
    """Status tiles in N columns (2 in compact, 3 in full width)."""

    def __init__(self, tiles, parent=None):
        super().__init__(parent)
        self.tiles = tiles; self.grid = QGridLayout(self); self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(T.SPACE_M); self.cols = None; self.set_columns(3)

    def set_columns(self, n):
        if n == self.cols:
            return
        self.cols = n
        for t in self.tiles:
            self.grid.removeWidget(t)
        for i, t in enumerate(self.tiles):
            self.grid.addWidget(t, i // n, i % n)
        for c in range(4):
            self.grid.setColumnStretch(c, 1 if c < n else 0)


def tint(hex_color, alpha):
    c = QColor(hex_color); return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


class StatChip(QFrame):
    """Session counter: icon, bold number, small label in a rounded pill."""

    def __init__(self, icon_name, name, tip, parent=None):
        super().__init__(parent)
        self.setObjectName("chip"); self.setToolTip(tip)
        self.setStyleSheet(f"QFrame#chip {{ background: {T.FIELD}; border-radius: {T.RADIUS_CONTROL}px; }}")
        lay = QHBoxLayout(self); lay.setContentsMargins(10, 5, 12, 5); lay.setSpacing(6)
        lay.addWidget(icon_label(icon_name, T.ACCENT, T.ICON_S))
        self.value = label("0", "chipValue"); lay.addWidget(self.value)
        lay.addWidget(label(name, "caption"))

    def set(self, v):
        if self.value.text() != v:
            self.value.setText(v)


class Notice(QFrame):
    """Tinted one-line notice with an icon (tone: warn / bad / info / ok)."""

    def __init__(self, icon_name, text, tone="warn", parent=None):
        super().__init__(parent)
        c = TONE[tone]
        self.setObjectName("notice")
        self.setStyleSheet(f"QFrame#notice {{ background: {tint(c, 0.12)}; border: 1px solid {tint(c, 0.45)}; "
                           f"border-radius: {T.RADIUS_CONTROL}px; }}")
        lay = QHBoxLayout(self); lay.setContentsMargins(T.SPACE_M, T.SPACE_S, T.SPACE_M, T.SPACE_S); lay.setSpacing(T.SPACE_S)
        lay.addWidget(icon_label(icon_name, c, T.ICON_M))
        self.text = label(text, wrap=True); self.text.setStyleSheet(f"color: {c}; font-weight: 600;")
        lay.addWidget(self.text, 1)


class Collapsible(QFrame):
    """Card whose body opens/closes from its header (used for Advanced diagnostics)."""
    toggled = Signal(bool)

    def __init__(self, title, icon_name, tip=None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self); lay.setContentsMargins(T.SPACE_L, T.SPACE_M, T.SPACE_L, T.SPACE_M); lay.setSpacing(T.SPACE_M)
        self.head = QToolButton(); self.head.setCheckable(True); self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setText("  " + title); self.head.setIconSize(QSize(T.ICON_S, T.ICON_S))
        self.head.setStyleSheet(f"QToolButton {{ color: {T.TEXT_MUTED}; border: none; font-weight: 600; "
                                f"background: transparent; text-align: left; }} QToolButton:hover {{ color: {T.TEXT}; }}")
        if tip:
            self.head.setToolTip(tip)
        self.head.toggled.connect(self.set_open)
        lay.addWidget(self.head)
        self.content = QWidget(); self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0); self.body.setSpacing(T.SPACE_S)
        lay.addWidget(self.content)
        self.set_open(False)

    def set_open(self, on):
        self.content.setVisible(on)
        self.head.setIcon(icon("chevron-down" if on else "chevron-right", T.TEXT_MUTED, T.ICON_S))
        if self.head.isChecked() != on:
            self.head.setChecked(on)
        self.toggled.emit(on)


class KeyValue(QWidget):
    """'Name  value' line (technical details)."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(T.SPACE_M)
        self.name = label(name, "caption"); self.name.setFixedWidth(130); self.name.setWordWrap(True)
        lay.addWidget(self.name, 0, Qt.AlignmentFlag.AlignTop)
        self.value = label("-", wrap=True); self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.value, 1)


# ---------------------------------------------------------------- navigation
class NavButton(QToolButton):
    def __init__(self, key, icon_name, text, tip, parent=None):
        super().__init__(parent)
        self.key, self.icon_name, self.full = key, icon_name, text
        self.setCheckable(True); self.setAutoExclusive(False); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip); self.setIconSize(QSize(T.ICON_M, T.ICON_M)); self.setFixedHeight(40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda _: self._restyle())
        self.set_expanded(True)

    def set_expanded(self, on):
        self.setText(("  " + self.full) if on else "")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if on else Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._restyle()

    def _restyle(self):
        sel = self.isChecked()
        self.setIcon(icon(self.icon_name, T.ACCENT if sel else T.TEXT_MUTED, T.ICON_M))
        self.setStyleSheet(f"""QToolButton {{ border: none; border-radius: {T.RADIUS_CONTROL}px; text-align: left;
            padding: 0 10px; color: {T.TEXT if sel else T.TEXT_MUTED}; font-weight: {600 if sel else 400};
            background: {T.ACCENT_SOFT if sel else 'transparent'}; }}
            QToolButton:hover {{ background: {T.ACCENT_SOFT if sel else T.CARD}; color: {T.TEXT}; }}""")


class Brand(QWidget):
    """App mark + name at the top of the sidebar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(6, 0, 0, 0); lay.setSpacing(T.SPACE_S + 2)
        self.mark = QLabel(); self.mark.setFixedSize(30, 30)
        self.mark.setStyleSheet(f"background: {T.ACCENT}; border-radius: 8px;")
        self.mark.setPixmap(pixmap("swords", T.ON_COLOR, 18)); self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.mark)
        col = QVBoxLayout(); col.setSpacing(0)
        self.name = label("MS Farm Bot", "brand"); col.addWidget(self.name)
        self.tag = label("MapleStory farming", "faint"); col.addWidget(self.tag)
        self.text = QWidget(); self.text.setLayout(col); lay.addWidget(self.text, 1)

    def set_expanded(self, on):
        self.text.setVisible(on)


class Sidebar(QFrame):
    """Slim rail (60 px, icons + tooltips) or expanded (200 px, icons + names); brand on top, toggle at the bottom."""
    navigate = Signal(str)
    expandedChanged = Signal(bool)

    def __init__(self, items, bottom=(), parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        lay = QVBoxLayout(self); lay.setContentsMargins(T.SPACE_S + 2, T.SPACE_L, T.SPACE_S + 2, T.SPACE_M)
        lay.setSpacing(T.SPACE_XS)
        self.brand = Brand(); lay.addWidget(self.brand); lay.addSpacing(T.SPACE_L)
        self.buttons = {}
        for key, ic, text, tip in items:
            b = NavButton(key, ic, text, tip); b.clicked.connect(lambda _=False, k=key: self.select(k, emit=True))
            self.buttons[key] = b; lay.addWidget(b)
        lay.addStretch(1)
        self.extra = {}
        for key, ic, text, tip in bottom:
            b = NavButton(key, ic, text, tip); b.setCheckable(False)
            b.clicked.connect(lambda _=False, k=key: self.navigate.emit(k))
            self.extra[key] = b; lay.addWidget(b)
        self.toggle = NavButton("toggle", "panel-left-close", "Collapse", "Show or hide the page names")
        self.toggle.setCheckable(False); self.toggle.clicked.connect(lambda: self.set_expanded(not self.expanded))
        lay.addWidget(self.toggle)
        self.expanded = None; self.set_expanded(True)

    def set_expanded(self, on):
        if on == self.expanded:
            return
        self.expanded = on
        self.setFixedWidth(T.SIDEBAR_W if on else T.SIDEBAR_RAIL_W)
        self.brand.set_expanded(on)
        for b in list(self.buttons.values()) + list(self.extra.values()) + [self.toggle]:
            b.set_expanded(on)
        self.toggle.icon_name = "panel-left-close" if on else "panel-left-open"
        self.toggle.full = "Collapse" if on else "Expand"; self.toggle.set_expanded(on)
        self.expandedChanged.emit(on)

    def select(self, key, emit=False):
        for k, b in self.buttons.items():
            b.setChecked(k == key)
        if emit:
            self.navigate.emit(key)
