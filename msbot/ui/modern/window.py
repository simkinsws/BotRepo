"""Modern main window (prototype): slim sidebar + task pages. The classic MainWindow is the controller - it runs
hidden (capture, recognition, farming, markers on the game, alerts, map guard...) and stays reachable as fallback.

Redesigned: Dashboard, Monsters, Diagnostics. Farming and Alerts open the classic window until they are migrated.

V1 React UI (2026-12-07): this window is the LEGACY developer interface, behind msbot.modern_app's developer switch and
never in a release build. The Dashboard's non-visual logic is msbot.ui.shell.facade.AppFacade (self.app), which the
StatusService, PageData and the React shell read too."""
import ctypes
import logging

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QWidget

from ..main_window import MainWindow
from ..shell.facade import AppFacade
from . import theme as T
from .components import Sidebar
from .dashboard import DashboardPage
from .alerts_page import AlertsPage
from .farming_page import FarmingPage
from .logs_page import LogsPage
from .pages import DiagnosticsPage, MonstersPage, PendingPage

log = logging.getLogger("msbot.ui")
NAV = (("dashboard", "layout-dashboard", "Dashboard", "Status, Start and Stop"),
       ("farming", "swords", "Farming", "Farming edges, attack key and range, emergency stop reset"),
       ("monsters", "ghost", "Monsters", "Teach the bot this map's monsters"),
       ("alerts", "bell", "Alerts", "Phone alerts for the Lie Detector and wrong map"),
       ("logs", "scroll-text", "Logs", "What the bot decided and why - search, filter, copy"),
       ("diagnostics", "activity", "Diagnostics", "Game connection, checks and recognition details"))
BOTTOM = ()        # the developer (classic) window: Diagnostics -> Advanced details (no longer in the main navigation)


class ModernWindow(QWidget):
    def __init__(self, store=None, source_factory=None, classic=None):
        super().__init__()
        self.setObjectName("modernRoot")
        self.setWindowTitle("MS Farm Bot")
        self.classic = classic or MainWindow(store, source_factory=source_factory)    # the controller (hidden)
        c = self.classic
        from .dialogs import ModernCalibrationDialog, ModernMonsterWizard
        c.calibration_factory, c.wizard_factory = ModernCalibrationDialog, ModernMonsterWizard   # same logic, new look
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.sidebar = Sidebar(NAV, BOTTOM)
        self.sidebar.navigate.connect(self._nav)
        self.stack = QStackedWidget(); self.stack.setObjectName("modernPage")
        self.rail = QWidget(); self.rail.setFixedWidth(T.SIDEBAR_RAIL_W); self.rail.hide()   # compact: keeps the space
        self.lay = lay
        lay.addWidget(self.sidebar); lay.addWidget(self.rail); lay.addWidget(self.stack, 1)
        self.sidebar.expandedChanged.connect(lambda _: self._place_sidebar())
        self.app = AppFacade(c)                          # the Dashboard's non-visual logic (shared)
        self.dashboard = DashboardPage(c, app=self.app)
        self.pages = {
            "dashboard": self.dashboard,
            "farming": FarmingPage(c),
            "monsters": MonstersPage(c),
            "alerts": AlertsPage(c),
            "logs": LogsPage(c),
            "diagnostics": DiagnosticsPage(c, self.open_classic),
        }
        for p in self.pages.values():
            self.stack.addWidget(p)
        self.compact = None; self._auto_expand = None
        self.show_page("dashboard")
        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(250)
        self.resize(1280, 800)

    # ---------------------------------------------------------------- navigation
    def _nav(self, key):
        if key == "classic":
            self.open_classic(None)
        else:
            self.show_page(key)

    def show_page(self, key):
        self.stack.setCurrentWidget(self.pages[key]); self.sidebar.select(key)
        if self.compact and self.sidebar.expanded:
            self.sidebar.set_expanded(False)             # compact: the floating menu closes after a choice

    def open_classic(self, tab=None):
        c = self.classic
        if tab is not None:
            for i in range(c.tabs.count()):
                if c.tabs.tabText(i) == tab:
                    c.tabs.setCurrentIndex(i)
        c.view.setVisible(c.game_overlay is None)
        c.show(); c.raise_(); c.activateWindow()

    def refresh(self):
        self.dashboard.session_tick()                    # session lifecycle runs whatever page is shown
        page = self.stack.currentWidget()
        if page is self.dashboard:
            self.dashboard.refresh()                     # only the visible page is refreshed
        elif hasattr(page, "refresh"):
            page.refresh()

    # ---------------------------------------------------------------- the controller's API (launchers)
    @property
    def profile(self):
        return self.classic.profile

    def save_profile(self):
        return self.classic.save_profile()

    def stop(self):
        self.classic.stop()

    def set_map(self, text, on_change=None):
        self.dashboard.set_map(text, on_change)

    # ---------------------------------------------------------------- responsive
    def resizeEvent(self, e):
        w = self.width()
        compact = w < T.COMPACT_MAX_W
        if compact != self.compact:
            self.compact = compact
            self._float_sidebar(compact)
            for p in self.pages.values():
                if hasattr(p, "set_compact"):
                    p.set_compact(compact)
        auto = w >= T.SIDEBAR_AUTO_EXPAND_W              # the sidebar follows the width when crossing the limit;
        if auto != self._auto_expand:                    # in between, the user's toggle wins
            self._auto_expand = auto
            self.sidebar.set_expanded(auto)
        self._place_sidebar()
        super().resizeEvent(e)

    def _float_sidebar(self, on):
        """Compact: the sidebar floats over the page (a 60 px rail keeps its place) so opening it never pushes the
        page out of a 550 px window. Full width: it is part of the layout again."""
        if on:
            self.lay.removeWidget(self.sidebar); self.rail.show()
            self.sidebar.setParent(self); self.sidebar.show()
        else:
            self.rail.hide(); self.lay.insertWidget(0, self.sidebar)
        self._place_sidebar()

    def _place_sidebar(self):
        if self.compact:
            self.sidebar.setGeometry(0, 0, self.sidebar.width(), self.height()); self.sidebar.raise_()

    def showEvent(self, e):
        super().showEvent(e)
        dark_title_bar(self)

    def closeEvent(self, e):
        self.timer.stop()
        self.classic.close()                             # stops capture/farming, saves settings
        super().closeEvent(e)


def dark_title_bar(w):
    """Dark Windows title bar (DWMWA_USE_IMMERSIVE_DARK_MODE); harmless where unsupported."""
    try:
        v = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 20, ctypes.byref(v), ctypes.sizeof(v))
    except (AttributeError, OSError):
        pass
