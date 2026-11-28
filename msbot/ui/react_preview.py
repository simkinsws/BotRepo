"""Read-only React Dashboard preview - PROOF OF CONCEPT (opt-in, lab evaluation only).

Opt-in: set MSBOT_REACT_PREVIEW to the folder of the React build (index.html; built with `npm run build:qt` in the
separate msbot_react_proto repository). Without it nothing here runs and Qt WebEngine is never imported - the Qt
application is unchanged and stays the working UI.

Python -> page (status, pages, replies), plus ONE narrow path back (phase 5):
- The preview subscribes to the window's read-only StatusService (msbot/ui/status_service.py). Each published
  snapshot of the existing status model (DashboardPage.view(), which is status.build(...)) is passed as JSON text to
  window.__msbotSnapshot(json) with runJavaScript.
- Page -> Python: only allowlisted NON-GAMEPLAY UI commands, one prefixed console line each, checked by
  msbot/ui/command_bridge.py. There is no QWebChannel and no object, slot or URL through which the page could reach Python.
- Navigation away from the build folder, new windows, remote URLs and the context menu are blocked. An
  off-the-record profile is used (nothing is stored).
- The page shows every control disabled and says it is read-only.

What the StatusService reads is documented there; it never calls a method that changes the bot. A failure in the
preview is logged and never reaches the bot."""
import json
import logging
import os
import time
from collections import deque
from pathlib import Path

from . import status_service
from .status_service import log_tail, parse_log  # noqa: F401  (re-exported)

log = logging.getLogger("msbot.ui.react_preview")

ENV = "MSBOT_REACT_PREVIEW"
PRIMARY_ENV = "MSBOT_REACT_PRIMARY"       # "1": the React window is the main window, the Qt window the hidden fallback
JS_HEAP_MB = 128                     # V8 old-space cap for the preview page (retained heap measured ~10 MB)
TITLE = "MS Farm Bot - Dashboard preview (READ-ONLY: no bot controls, proof of concept)"
TITLE_PRIMARY = "MS Farm Bot (React - Practice controls; Walk modes: developer window only)"


def build_dir():
    """The React build folder when the preview is opted in, else None."""
    v = os.environ.get(ENV, "").strip()
    return Path(v) if v else None


def prepare():
    """Call BEFORE the QApplication is created (Qt WebEngine must be imported first). No-op unless opted in."""
    if build_dir() is None:
        return False
    # Bounded page memory: measured 2026-11-27, the page re-renders ~7x/s and V8 collected that garbage lazily (heap up
    # to ~550 MB after 10 min) although only ~10 MB stay reachable after a collection. A heap cap makes V8 collect
    # earlier. Only the preview uses Qt WebEngine, and only when opted in.
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "max-old-space-size" not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + f" --js-flags=--max-old-space-size={JS_HEAP_MB}").strip()
    import PySide6.QtWebEngineWidgets  # noqa: F401
    return True


def to_js(snapshot_json):
    """One JS call carrying a published snapshot (ASCII-only JSON text is a valid JS expression)."""
    return "window.__msbotSnapshot&&window.__msbotSnapshot(%s)" % snapshot_json


def primary():
    """R1 (opt-in): React is the primary window. Only together with the preview itself."""
    return build_dir() is not None and os.environ.get(PRIMARY_ENV, "").strip() == "1"


def open_preview(window, as_primary=None):
    """Open the React window for the given ModernWindow. Never raises: on any problem the bot simply has no preview
    (and the launcher shows the Qt window instead).
    as_primary: the React window is the main window. Closing it closes the app. Closing the Qt window only hides it
    again ("Open in main window" shows it)."""
    folder = build_dir()
    if folder is None:
        return None
    try:
        if not (folder / "index.html").is_file():
            log.warning("React preview: %s has no index.html - preview not opened", folder)
            return None
        p = __getattr__("ReactPreview")(window, folder, primary() if as_primary is None else as_primary)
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
            self.on_command = None

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            ok = url.isLocalFile() and os.path.normcase(os.path.abspath(url.toLocalFile())).startswith(self.root)
            if not ok:
                self.refused.append(url.toString()); log.warning("React preview: navigation refused (%s)", url.toString())
            return ok

        def createWindow(self, _type):
            return None

        def javaScriptConsoleMessage(self, level, message, line, source):
            # phase 5: the ONLY path page -> Python is one prefixed console line, checked by the allowlisted bridge
            u = q["QUrl"](source)
            local = u.isLocalFile() and os.path.normcase(os.path.abspath(u.toLocalFile())).startswith(self.root)
            if self.on_command is not None and self.on_command(message, local):
                return
            log.debug("React preview console: %s (%s:%s)", message, source, line)

    class ReactPreview(QWidget):
        def __init__(self, window, folder, primary=False):
            super().__init__(window, q["Qt"].WindowType.Window)       # closes with the bot window, never keeps it alive
            self.primary, self._closing = bool(primary), False
            self.setAttribute(q["Qt"].WidgetAttribute.WA_QuitOnClose, self.primary)
            self.setWindowTitle(TITLE_PRIMARY if self.primary else TITLE)
            self.window_, self.seq, self.loaded = window, 0, False
            self.tick_ms = deque(maxlen=20000)                        # main-thread cost of each push (ms)
            self.service = status_service.for_window(window)
            self.token = None; self._map_sent = "-"                    # "-" = nothing sent yet
            self.profile = q["QWebEngineProfile"](self)                # off-the-record: nothing stored on disk
            self.page = ReadOnlyPage(self.profile, folder, self)
            from PySide6.QtGui import QGuiApplication
            from .command_bridge import CommandBridge
            js_call = lambda fn, obj: self.page.runJavaScript(                                 # noqa: E731
                "window.%s&&window.%s(%s)" % (fn, fn, json.dumps(obj, ensure_ascii=True, separators=(",", ":"))))
            self.commands = CommandBridge(window, self.service, reply=lambda d: js_call("__msbotReply", d),
                                          send_map=lambda p: js_call("__msbotCatalogMap", p),
                                          clipboard=QGuiApplication.clipboard(),
                                          export_dir=Path(window.classic.store.root) / "exports",
                                          send_history=lambda lines: js_call("__msbotLogHistory", lines))
            self.page.on_command = self.commands.handle_console
            s, A = self.page.settings(), q["QWebEngineSettings"].WebAttribute
            for attr, on in ((A.LocalContentCanAccessRemoteUrls, False), (A.JavascriptCanOpenWindows, False),
                             (A.JavascriptCanAccessClipboard, False), (A.PluginsEnabled, False),
                             (A.LocalStorageEnabled, False), (A.PdfViewerEnabled, False)):
                s.setAttribute(attr, on)
            self.view = q["QWebEngineView"](self)
            self.view.setPage(self.page)
            self.view.setContextMenuPolicy(q["Qt"].ContextMenuPolicy.NoContextMenu)
            lay = q["QVBoxLayout"](self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(self.view)
            url = q["QUrl"].fromLocalFile(str((Path(folder) / "index.html").resolve()))
            url.setQuery("bridge=qt" + ("&primary=1" if self.primary else ""))
            self.page.loadFinished.connect(self._loaded)
            self.page.load(url)
            window.installEventFilter(self)
            self.resize(1280, 800) if self.primary else self.resize(800, 600)

        def _loaded(self, ok):
            # a REFUSED navigation also ends in loadFinished(False) while the page stays as it was: only the first
            # successful load counts, so a refused link can never silence the status updates
            if not ok:
                if not self.loaded:
                    log.warning("React preview: the page did not load")
                return
            self.loaded = True
            if self.token is None and not self.service.closed:
                self.token = self.service.subscribe(self.push, owner=self)   # delivers the newest snapshot at once
                self.page_token = self.service.subscribe_pages(self.push_pages, owner=self)

        def push(self, snap):
            if not self.loaded:
                return
            t = time.perf_counter()
            self.seq = snap.seq
            mp = getattr(self.service, "map_preview", None)
            mid = mp.last_id if mp is not None else None
            if mid != self._map_sent:                                  # the static map picture: once per map
                self._map_sent = mid
                payload = mp.payload(mid) if mp is not None else None
                self.page.runJavaScript("window.__msbotMap&&window.__msbotMap(%s)"
                                        % json.dumps(payload, ensure_ascii=True, separators=(",", ":")))
            self.page.runJavaScript(to_js(snap.json))                  # fire and forget: no result comes back
            self.tick_ms.append((time.perf_counter() - t) * 1000.0)

        def push_pages(self, text):                                    # other screens' data, on change, <= 1/s
            if self.loaded:
                self.page.runJavaScript("window.__msbotPages&&window.__msbotPages(%s)" % text)

        def eventFilter(self, obj, ev):
            if obj is self.window_ and ev.type() == q["QEvent"].Type.Close:
                # primary: the USER closing the Qt window only hides it again. A programmatic close (Change map
                # replaces the window, app exit) goes through as before, and this window closes with it.
                if self.primary and not self._closing and self.isVisible() and ev.spontaneous():
                    ev.ignore(); self.window_.hide()
                    return True
                q["QTimer"].singleShot(0, self.close)
            return False

        def closeEvent(self, e):
            if not self.service.closed:
                for tok in (self.token, getattr(self, "page_token", None)):
                    if tok is not None:
                        self.service.unsubscribe(tok)
            self.token = self.page_token = None
            super().closeEvent(e)
            if self.primary and not self._closing:                     # primary: closing React closes the app (the Qt
                self._closing = True                                    # window stops capture / farming, as today)
                self.window_.close()

    return ReadOnlyPage, ReactPreview


def __getattr__(name):                                                # Qt WebEngine classes only on first use
    if name in ("ReadOnlyPage", "ReactPreview"):
        if "ReactPreview" not in globals():
            page, preview = _classes()
            globals().update(ReadOnlyPage=page, ReactPreview=preview)
        return globals()[name]
    raise AttributeError(name)
