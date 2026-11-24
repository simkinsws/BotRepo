"""Logs page: the bot's log, readable - time, coloured severity, source, message - with search, level filter,
'follow newest' and copy. Reads the SAME lines the classic Log tab shows (its appendPlainText is mirrored);
logging itself is unchanged."""
import html
import re

from PySide6.QtGui import QFont, QGuiApplication, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QTextEdit

from . import theme as T
from .components import Card, FlowButtons, button, label, q
from .pages import Page

LINE = re.compile(r"^(\d\d:\d\d:\d\d)\s+(DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([\w.]+):\s?(.*)$")
LEVEL_COL = {"DEBUG": T.TEXT_FAINT, "INFO": T.ACCENT, "WARNING": T.WARNING, "ERROR": T.DANGER, "CRITICAL": T.DANGER}
RANK = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 3}
FILTERS = (("All levels", 0), ("Info and above", 1), ("Warnings and errors", 2), ("Errors only", 3))
MAX_LINES = 2000


def parse(line):
    """(time, level, source, message) - unknown formats keep the whole text as the message."""
    m = LINE.match(line.rstrip())
    return m.groups() if m else ("", "INFO", "", line.rstrip())


class LogsPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Logs", "Everything the bot decided and why. Warnings and errors are highlighted.", parent)
        self.c = classic
        card = Card(pad=T.SPACE_M)
        self.search = q.SearchLineEdit(); self.search.setPlaceholderText("Search the log")
        self.search.setToolTip("Show only lines containing this text (not case-sensitive)")
        self.search.setMinimumHeight(T.CONTROL_H)
        self.level = q.ComboBox()
        for name, _ in FILTERS:
            self.level.addItem(name)
        self.level.setToolTip("Hide less important lines"); self.level.setMinimumHeight(T.CONTROL_H)
        self.follow = q.CheckBox("Follow newest"); self.follow.setChecked(True)
        self.follow.setToolTip("Keep scrolling to the newest line as it arrives")
        self.copy_btn = button("Copy", "copy", "Copy the lines shown (with the current search and filter)")
        top = QHBoxLayout(); top.setSpacing(T.SPACE_S); top.addWidget(self.search, 1)
        card.body.addLayout(top)
        card.body.addWidget(FlowButtons([self.level, self.follow, self.copy_btn]))
        self.counts = label("", "caption"); card.body.addWidget(self.counts)
        self.view = QTextEdit(); self.view.setReadOnly(True); self.view.setMinimumHeight(360)
        self.view.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        mono = QFont("Cascadia Mono"); mono.setStyleHint(QFont.StyleHint.Monospace); mono.setPointSize(T.SIZE_CAPTION)
        self.view.setFont(mono)
        self.view.setStyleSheet(f"QTextEdit {{ background: {T.BG}; color: {T.TEXT}; border: 1px solid {T.CARD_BORDER}; "
                                f"border-radius: {T.RADIUS_CONTROL}px; padding: 6px; }}")
        card.body.addWidget(self.view, 1)
        self.lay.addWidget(card, 1)
        self.lines = []
        existing = classic.log_view.toPlainText()
        for ln in existing.splitlines() if existing else []:
            self.lines.append(parse(ln))
        orig = classic.log_view.appendPlainText                  # mirror every new line (classic keeps its copy)

        def mirrored(text, _orig=orig):
            _orig(text); self.add(text)
        classic.log_view.appendPlainText = mirrored
        self.search.textChanged.connect(lambda _: self.render())
        self.level.currentIndexChanged.connect(lambda _: self.render())
        self.copy_btn.clicked.connect(self.copy)
        self.render()

    # ---------------------------------------------------------------- model
    def visible(self, rec):
        t, lvl, src, msg = rec
        if RANK.get(lvl, 1) < FILTERS[self.level.currentIndex()][1]:
            return False
        s = self.search.text().strip().lower()
        return not s or s in f"{t} {lvl} {src} {msg}".lower()

    @staticmethod
    def html_line(rec):
        t, lvl, src, msg = rec
        col = LEVEL_COL.get(lvl, T.TEXT_MUTED)
        msg_col = T.TEXT if RANK.get(lvl, 1) < 2 else col
        return (f'<span style="color:{T.TEXT_FAINT}">{html.escape(t)}</span>&nbsp;&nbsp;'
                f'<span style="color:{col}; font-weight:600">{html.escape(lvl[:4]):<4}</span>&nbsp;&nbsp;'
                f'<span style="color:{T.TEXT_MUTED}">{html.escape(src.replace("msbot.", "").ljust(7)).replace(" ", "&nbsp;")}</span>&nbsp;&nbsp;'
                f'<span style="color:{msg_col}">{html.escape(msg)}</span>')

    def add(self, text):
        for ln in str(text).splitlines() or [""]:
            rec = parse(ln); self.lines.append(rec)
            if self.visible(rec):
                cur = self.view.textCursor(); cur.movePosition(QTextCursor.MoveOperation.End)
                if not self.view.document().isEmpty():
                    cur.insertBlock()
                cur.insertHtml(self.html_line(rec))
        if len(self.lines) > MAX_LINES:
            del self.lines[:len(self.lines) - MAX_LINES]
        if self.follow.isChecked():
            self.view.moveCursor(QTextCursor.MoveOperation.End); self.view.ensureCursorVisible()
        self._count()

    def render(self):
        shown = [r for r in self.lines if self.visible(r)]
        self.view.setHtml("<br>".join(self.html_line(r) for r in shown))
        if self.follow.isChecked():
            self.view.moveCursor(QTextCursor.MoveOperation.End)
        self._count()

    def _count(self):
        w = sum(1 for r in self.lines if r[1] == "WARNING"); e = sum(1 for r in self.lines if RANK.get(r[1], 1) == 3)
        self.counts.setText(f"{len(self.lines)} lines   ·   {w} warnings   ·   {e} errors")

    def shown_text(self):
        return "\n".join(f"{t} {lvl:<7} {src}: {msg}".strip() for t, lvl, src, msg in self.lines if self.visible((t, lvl, src, msg)))

    def copy(self):
        QGuiApplication.clipboard().setText(self.shown_text())
        self.counts.setText(self.counts.text() + "   ·   copied")
