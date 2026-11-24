"""Modern main window (prototype): collapsible sidebar + pages. The classic MainWindow is the controller - it runs
hidden (capture, recognition, farming, markers on the game, alerts...) and stays reachable as the fallback.

Only the Dashboard is redesigned so far; the other sidebar entries open the classic window on the matching tab."""
import ctypes
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ..main_window import MainWindow
from . import theme as T
from .components import Card, button, label, q
from .dashboard import DashboardPage

log = logging.getLogger("msbot.ui")
# sidebar: (key, icon, text, classic tab to open or None for a redesigned page)
PAGES = (("dashboard", "HOME", "Dashboard", None), ("farming", "GAME", "Farming", "Farming"),
         ("monsters", "ROBOT", "Monsters", "Recognition"), ("alerts", "RINGER", "Alerts", "Farming"),
         ("logs", "DOCUMENT", "Logs", "Log"))


class PendingPage(QWidget):
    """A screen that is not redesigned yet: it opens the classic window on the same screen."""

    def __init__(self, title, open_classic, parent=None):
        super().__init__(parent)
        self.setObjectName("modernPage")
        lay = QVBoxLayout(self); lay.setContentsMargins(T.SPACE_XL, T.SPACE_L, T.SPACE_XL, T.SPACE_XL)
        lay.setSpacing(T.SPACE_L)
        lay.addWidget(label(title, "pageTitle"))
        c = Card()
        c.body.addWidget(label("This screen is not redesigned yet (prototype: Dashboard only). It works as before in "
                               "the classic window.", "muted", wrap=True))
        self.open_btn = button("Open in classic window", q.FluentIcon.LINK); self.open_btn.clicked.connect(open_classic)
        row = QHBoxLayout(); row.addWidget(self.open_btn); row.addStretch(1); c.body.addLayout(row)
        lay.addWidget(c); lay.addStretch(1)


class ModernWindow(QWidget):
    def __init__(self, store=None, source_factory=None, classic=None):
        super().__init__()
        self.setObjectName("modernRoot")
        self.setWindowTitle("MS Farm Bot")
        self.classic = classic or MainWindow(store, source_factory=source_factory)    # the controller (hidden)
        self.compact = None
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.nav = q.NavigationInterface(self, showMenuButton=True, showReturnButton=False, collapsible=True)
        self.nav.setAcrylicEnabled(False)                              # no glass effects
        self.nav.setIndicatorAnimationEnabled(False)                   # no decorative animation
        self.nav.panel.expandAni.setDuration(0)                        # sidebar opens/closes instantly
        self.nav.setMinimumExpandWidth(T.SIDEBAR_EXPANDED_MIN_W)
        menu_qss = (f"NavigationPanel[menu=true] {{ background-color: {T.SIDEBAR}; border: 1px solid {T.CARD_BORDER}; "
                    f"border-top-right-radius: {T.RADIUS}px; border-bottom-right-radius: {T.RADIUS}px; }}")
        q.setCustomStyleSheet(self.nav.panel, menu_qss, menu_qss)       # slide-over menu in compact mode
        self.nav.setStyleSheet(f"NavigationInterface {{ background: {T.SIDEBAR}; }}")
        self.stack = QStackedWidget(); self.stack.setObjectName("modernPage")
        lay.addWidget(self.nav); lay.addWidget(self.stack, 1)
        self.pages = {}
        for key, icon, text, tab in PAGES:
            page = DashboardPage(self.classic) if tab is None else PendingPage(text, lambda _=False, t=tab: self.open_classic(t))
            self.stack.addWidget(page); self.pages[key] = page
            self.nav.addItem(key, getattr(q.FluentIcon, icon), text, onClick=lambda _=False, k=key: self.show_page(k))
        self.nav.addItem("classic", q.FluentIcon.LAYOUT, "Classic window", onClick=lambda: self.open_classic(None),
                         position=q.NavigationItemPosition.BOTTOM)
        self.dashboard = self.pages["dashboard"]
        self.show_page("dashboard")
        self.timer = QTimer(self); self.timer.timeout.connect(self.dashboard.refresh); self.timer.start(150)
        self.resize(1280, 760)

    # ---------------------------------------------------------------- navigation
    def show_page(self, key):
        self.stack.setCurrentWidget(self.pages[key]); self.nav.setCurrentItem(key)

    def open_classic(self, tab=None):
        c = self.classic
        if tab is not None:
            for i in range(c.tabs.count()):
                if c.tabs.tabText(i) == tab:
                    c.tabs.setCurrentIndex(i)
        c.view.setVisible(c.game_overlay is None)
        c.show(); c.raise_(); c.activateWindow()

    # ---------------------------------------------------------------- the controller's API (used by the launchers)
    @property
    def profile(self):
        return self.classic.profile

    def save_profile(self):
        return self.classic.save_profile()

    def stop(self):
        self.classic.stop()

    def set_map(self, text, on_change=None):
        self.dashboard.set_map(text, on_change)

    # ---------------------------------------------------------------- window
    def resizeEvent(self, e):
        compact = self.width() < T.COMPACT_MAX_W
        if compact != self.compact:
            self.compact = compact
            self.dashboard.set_compact(compact)
        super().resizeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        dark_title_bar(self)
        if self.width() >= T.SIDEBAR_EXPANDED_MIN_W:
            self.nav.expand(useAni=False)

    def closeEvent(self, e):
        self.timer.stop()
        self.classic.close()                                           # stops capture/farming, saves settings
        super().closeEvent(e)


def dark_title_bar(w):
    """Dark Windows title bar (DWMWA_USE_IMMERSIVE_DARK_MODE); harmless where unsupported."""
    try:
        v = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 20, ctypes.byref(v), ctypes.sizeof(v))
    except (AttributeError, OSError):
        pass
