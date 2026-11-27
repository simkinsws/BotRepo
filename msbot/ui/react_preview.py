"""Read-only React Dashboard preview - PROOF OF CONCEPT (opt-in, lab evaluation only).

Opt-in: set MSBOT_REACT_PREVIEW to the folder of the React build (index.html; built with `npm run build:qt` in the
separate msbot_react_proto repository). Without it nothing here runs and Qt WebEngine is never imported - the Qt
application is unchanged and stays the working UI.

Strictly one-way, Python -> page:
- Every PERIOD_MS the preview serializes the Dashboard's existing status model (DashboardPage.view(), which is
  status.build(...)) to JSON and calls window.__msbotSnapshot(json) with runJavaScript.
- There is no QWebChannel and no object, slot or URL through which the page could reach Python.
- Navigation away from the build folder, new windows, remote URLs and the context menu are blocked. An
  off-the-record profile is used (nothing is stored).
- The page shows every control disabled and says it is read-only.

Reads only:
- DashboardPage.view(): latest observation, farm loop snapshot, farm settings, emergency stop state, and the map
  title result from the Dashboard's own 2 s cache - so the preview adds no recognition work.
- The current values of the mode / watching / overlay / geometry widgets.
- The last lines of the log view.
It never calls a method that changes the bot. A failure in the preview is logged and never reaches the bot."""
import json
import logging
import os
import re
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path

log = logging.getLogger("msbot.ui.react_preview")

ENV = "MSBOT_REACT_PREVIEW"
PERIOD_MS = 250
LOG_LINES = 6
TITLE = "MS Farm Bot - Dashboard preview (READ-ONLY, proof of concept)"
_LINE = re.compile(r"^(\d\d:\d\d:\d\d)\s+([A-Z]+)\s+(?:[\w.]+:\s)?(.*)$")


def build_dir():
    """The React build folder when the preview is opted in, else None."""
    v = os.environ.get(ENV, "").strip()
    return Path(v) if v else None


def prepare():
    """Call BEFORE the QApplication is created (Qt WebEngine must be imported first). No-op unless opted in."""
    if build_dir() is None:
        return False
    import PySide6.QtWebEngineWidgets  # noqa: F401
    return True


def parse_log(line):
    """'18:38:27 WARNING msbot.farm: text' -> ['18:38:27', 'WARNING', 'text']."""
    m = _LINE.match(line)
    return [m.group(1), m.group(2), m.group(3)] if m else ["", "INFO", line]


def log_tail(log_view, n=LOG_LINES):
    """The last n lines of a QPlainTextEdit without copying the whole text."""
    out, b = [], log_view.document().lastBlock()
    while b.isValid() and len(out) < n:
        if b.text().strip():
            out.append(parse_log(b.text()))
        b = b.previous()
    return out[::-1]


def snapshot(window, seq=0):
    """JSON-ready dict: the existing status.build() view plus what the Dashboard header shows. Reads only."""
    d, c = window.dashboard, window.classic
    f = c.farm
    geo = getattr(c, "geometry_chk", None)
    view = asdict(d.view())
    return {"v": 1, "seq": seq, "sent_ms": round(time.time() * 1000, 1), "view": view,
            "map": d.map_label.text(), "mode": f.mode.currentData(), "watching": f.watching.isChecked(),
            "overlay": c.overlay_chk.isChecked(), "geometry": bool(geo is not None and geo.isChecked()),
            "log": log_tail(c.log_view)}


def to_js(snap):
    """One JS call carrying the snapshot as a literal (ASCII-only JSON is a valid JS expression)."""
    return "window.__msbotSnapshot&&window.__msbotSnapshot(%s)" % json.dumps(snap, ensure_ascii=True, separators=(",", ":"))


def open_preview(window):
    """Open the preview next to the given ModernWindow. Never raises: on any problem the bot simply has no preview."""
    folder = build_dir()
    if folder is None:
        return None
    try:
        if not (folder / "index.html").is_file():
            log.warning("React preview: %s has no index.html - preview not opened", folder)
            return None
        p = __getattr__("ReactPreview")(window, folder)
        p.show()
        return p
    except Exception:                                              # the preview must never disturb the bot
        log.exception("React preview could not be opened")
        return None


def _qt():
    from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    return locals()


def _classes():
    q = _qt()
    QWebEnginePage, QWidget = q["QWebEnginePage"], q["QWidget"]

    class ReadOnlyPage(QWebEnginePage):
        """Only the build folder may be shown; no new windows."""

        def __init__(self, profile, root, parent=None):
            super().__init__(profile, parent)
            self.root = os.path.normcase(os.path.abspath(root))
            self.refused = []

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            ok = url.isLocalFile() and os.path.normcase(os.path.abspath(url.toLocalFile())).startswith(self.root)
            if not ok:
                self.refused.append(url.toString()); log.warning("React preview: navigation refused (%s)", url.toString())
            return ok

        def createWindow(self, _type):
            return None

        def javaScriptConsoleMessage(self, level, message, line, source):
            log.debug("React preview console: %s (%s:%s)", message, source, line)

    class ReactPreview(QWidget):
        def __init__(self, window, folder, period_ms=PERIOD_MS):
            super().__init__(window, q["Qt"].WindowType.Window)       # closes with the bot window, never keeps it alive
            self.setAttribute(q["Qt"].WidgetAttribute.WA_QuitOnClose, False)
            self.setWindowTitle(TITLE)
            self.window_, self.seq, self.loaded = window, 0, False
            self.tick_ms = deque(maxlen=5000)                         # main-thread cost of each push (ms)
            self.profile = q["QWebEngineProfile"](self)                # off-the-record: nothing stored on disk
            self.page = ReadOnlyPage(self.profile, folder, self)
            s, A = self.page.settings(), q["QWebEngineSettings"].WebAttribute
            for attr, on in ((A.LocalContentCanAccessRemoteUrls, False), (A.JavascriptCanOpenWindows, False),
                             (A.JavascriptCanAccessClipboard, False), (A.PluginsEnabled, False),
                             (A.LocalStorageEnabled, False), (A.PdfViewerEnabled, False)):
                s.setAttribute(attr, on)
            self.view = q["QWebEngineView"](self)
            self.view.setPage(self.page)
            self.view.setContextMenuPolicy(q["Qt"].ContextMenuPolicy.NoContextMenu)
            lay = q["QVBoxLayout"](self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(self.view)
            url = q["QUrl"].fromLocalFile(str((Path(folder) / "index.html").resolve())); url.setQuery("bridge=qt")
            self.page.loadFinished.connect(self._loaded)
            self.page.load(url)
            window.installEventFilter(self)
            self.timer = q["QTimer"](self); self.timer.timeout.connect(self.push); self.timer.start(period_ms)
            self.resize(800, 600)

        def _loaded(self, ok):
            self.loaded = bool(ok)
            if ok:
                self.push()

        def push(self):
            if not self.loaded:
                return
            t = time.perf_counter()
            try:
                self.seq += 1
                js = to_js(snapshot(self.window_, self.seq))
            except Exception:
                log.exception("React preview: snapshot failed (the bot is not affected)")
                return
            self.page.runJavaScript(js)                                # fire and forget: no result comes back
            self.tick_ms.append((time.perf_counter() - t) * 1000.0)

        def eventFilter(self, obj, ev):
            if obj is self.window_ and ev.type() == q["QEvent"].Type.Close:
                q["QTimer"].singleShot(0, self.close)
            return False

        def closeEvent(self, e):
            self.timer.stop()
            super().closeEvent(e)

    return ReadOnlyPage, ReactPreview


def __getattr__(name):                                                # Qt WebEngine classes only on first use
    if name in ("ReadOnlyPage", "ReactPreview"):
        if "ReactPreview" not in globals():
            page, preview = _classes()
            globals().update(ReadOnlyPage=page, ReactPreview=preview)
        return globals()[name]
    raise AttributeError(name)
