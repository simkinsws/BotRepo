"""React shell host: THE customer window (V1 React UI, 2026-12-07). Replaces the React preview (react_preview.py is a
thin compatibility shim now) and, for the customer, the QFluentWidgets window.

A plain PySide6 window (no QFluentWidgets, no msbot.ui.modern import) with the React build in a QWebEngineView:
- hardened as the preview was: an off-the-record profile (nothing stored on disk), navigation locked to the build
  folder, every page request checked by the profile's interceptor (M5, C-7 security review: only the build folder's own
  files - links resolved - and data: URLs; any other local file, http(s), ws(s), ... blocked; a UNC / device path or
  another drive is refused before any filesystem call, review S-m1; the page itself still
  needs LocalContentCanAccessFileUrls for its module script and stylesheet, so that setting stays at Qt's default),
  no new windows, no context menu, no remote URLs, no plugins / local storage / clipboard access from scripts,
  a V8 heap cap (prepare()), and NO QWebChannel; no file chooser or picker gives the page a file: chooseFiles returns
  none in every mode and the File System Access requests are rejected (Keyboard Mapping C-7, spec 9.4);
- page -> Python: ONE console line "MSBOT_CMD {json}" from the local page, checked by msbot/ui/command_bridge.py;
- Python -> page: runJavaScript of window.__msbotPush(channel, payload) (bridge contract v1, msbot/ui/shell/__init__.py)
  and the existing globals (__msbotSnapshot, __msbotMap, __msbotPages, __msbotReply, __msbotCatalogMap,
  __msbotLogHistory);
- prompts (msbot.ui.prompts) are answered in the page: the shell registers its ReactPresenter at start;
- phases: "account" (the account screens: sign in, verify, free trial), "choose_map" (the map chooser: rows with
  picture, game detection and the monsters to hunt; Find my map) and "main" (one map open: the hidden classic
  controller MainWindow, the AppFacade, the StatusService);
- the account (msbot/ui/shell/account_gate.py; every configuration, development included): the shell starts in
  "account" and leaves it only when the account allows a new session (the map session starts then: when_entitled);
  signing out stops the farm (the normal stop) and returns to "account"; a running farm the account no longer allows
  is stopped once (the normal stop, never the emergency stop) and the reason shown; a terminal account state (trial
  expired, no trial, email not verified) returns to "account" once no farm runs. While "account" shows, the open map's
  commands are refused (the bridge is detached; only while its farm still runs do stop / e-stop keep reaching it).
  Without the account extension the shell stays in "account" and every farm start is refused (fail closed);
- closing the shell closes the app as the Qt window did: the open prompt ends "closed", then classic.close() (capture
  and farming stopped, keys released, settings saved).

Extension commands: every module of EXTENSIONS that exists gets handlers(ctx) called ONCE at start (calibration and
Monster Wizard, account, update, dashboard); it returns {"<prefix>.<name>": handler(args) -> detail str} and the names
are registered with CommandBridge.extend (grouped by prefix). A module that fails is logged and left out; the others
still load. Its commands need an open map unless the module runs in any phase (EXTENSIONS' flag, or the module's own
ANY_PHASE). ctx is an ExtensionContext:
- ctx.controller: the classic MainWindow of the open map, or None while the chooser shows (the controller changes on
  Change map, so read it on every call);
- ctx.push(channel, payload): one message to the page (window.__msbotPush(channel, payload)); payload JSON-safe; the
  bridge's own channels (app, prompt, prompt_closed) are refused;
- ctx.later(fn) / ctx.later(ms, fn): fn on the UI thread after ms (default 0: after the command's reply); an exception
  in fn is logged, never raised into Qt. Extensions may also run their own QTimer on the UI thread (periodic pushes);
- ctx.prompts: the msbot.ui.prompts module (info / warning / error / confirm / choice / text_input / notify), answered
  by the page; a question blocks in a nested event loop until it is answered (ask from ctx.later, not in a handler);
- ctx.window: the React shell window, the owner of a dialog an extension opens (no extension opens one now: Keyboard
  Mapping's file dialog, C-7 / D-3 (b), was removed with the From PC source, INV-67, owner 2026-12-10);
- a handler object's optional map_closed() is called when the open map closes (Change map) and when the shell closes
  (e.g. the keys import drops the picture it holds in RAM).
The farm start is refused while the account does not allow it, or an extension's screen is open (farm_blocked(): the
account gate first, then any handler object's farm_start_blocked() - the account's among them - or the calibration /
Monster Wizard screens of msbot.ui.calibration_commands). M3 (C-7 security review): the bridge's farm.start, the facade
and the farm panel's own start chain all ask it - the panel at the top of the chain (the deferred S1 start after the
R-B8 wait enters there too) and again after each confirmation.

Release (customer) configuration: the classic controller is created hidden AND marked never to show on screen
(ShellSession); its developer dialogs refuse to open (MainWindow._developer_only).
Qt WebEngine is imported on first use only."""
import json
import logging
import os
import time
from collections import deque
from pathlib import Path

from ... import release
from ...branding import PRODUCT_NAME
from .. import prompts as P

log = logging.getLogger("msbot.ui.shell")

ENV = "MSBOT_REACT_PREVIEW"          # development only: another React build folder (ignored in a release build)
JS_HEAP_MB = 128                     # V8 old-space cap (measured 2026-11-27: ~10 MB retained, lazy GC up to ~550 MB)
TITLE = PRODUCT_NAME                 # the window title (display only: msbot.branding)
TICK_MS = 250                        # the session tick (AppFacade.session_tick), as the Qt window's timer
RESERVED = ("app", "prompt", "prompt_closed")      # the bridge's own channels: not for extensions
# (module, any phase): the extension modules, loaded when present. any phase: its commands also work while the chooser
# shows (no map; ctx.controller None) - a module's own ANY_PHASE (bool) overrides it.
EXTENSIONS = (("msbot.ui.calibration_commands", False), ("msbot.account.commands", True),
              ("msbot.ui.update_commands", True), ("msbot.ui.dashboard_commands", False),
              ("msbot.ui.onboarding_commands", True), ("msbot.ui.keys_commands", False),
              ("msbot.ui.combat_commands", False), ("msbot.ui.patrol_area_commands", False))


def build_dir(env=None):
    """The React build folder: release -> the bundled msbot/ui/web (MSBOT_REACT_PREVIEW ignored); development ->
    MSBOT_REACT_PREVIEW when set, else the checkout's msbot/ui/web (webui: npm run build)."""
    env = os.environ if env is None else env
    if release.customer_ui(env):
        return release.resource_path(release.WEB_UI)
    if not release.is_release(env):
        v = env.get(ENV, "").strip()
        if v:
            return Path(v)
    return release.resource_path(release.WEB_UI)


def available(folder):
    return folder is not None and (Path(folder) / "index.html").is_file()


def prepare():
    """Call BEFORE the QApplication is created (Qt WebEngine must be imported first)."""
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "max-old-space-size" not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + f" --js-flags=--max-old-space-size={JS_HEAP_MB}").strip()
    import PySide6.QtWebEngineWidgets  # noqa: F401
    return True


def _remote(s):
    """S-m1: a UNC path (\\\\host\\share, //host/share) or a device / namespace path (\\\\.\\, \\\\?\\, //./, //?/; any
    mix of / and \\). Lexical only."""
    return s.replace("/", "\\").startswith("\\\\")


def _drive(s):
    """The normcased drive of abspath(s). Lexical: abspath is GetFullPathName, which never touches the filesystem."""
    return os.path.normcase(os.path.splitdrive(os.path.abspath(s))[0])


class BuildRoot:
    """The build folder as allowed() compares it, resolved ONCE (S-n1: when the shell's interceptor and page are
    created, not on every request): .drive, its lexical drive (the drive the page's own file: URLs carry) and .path, its
    resolved path (realpath, normcase). A root that is itself a UNC / device path or cannot be resolved has .path None:
    nothing is allowed (fails closed)."""
    __slots__ = ("drive", "path")

    def __init__(self, root):
        self.drive = self.path = None
        try:
            s = os.fspath(root)
            if isinstance(s, str) and not _remote(s) and not _remote(os.path.abspath(s)):
                self.drive, self.path = _drive(s), os.path.normcase(os.path.realpath(s))
        except (OSError, ValueError, TypeError):
            self.drive = self.path = None


def allowed(path, root):
    """True when the local file `path` is inside the build folder `root` (a BuildRoot, or a folder resolved on this
    call; None path: not a local file). S-m1: refused LEXICALLY, before any filesystem call on the page-supplied path,
    when it is a UNC or device / namespace path (also after abspath) or lies on another drive than the root - so a
    request never opens an SMB connection or a pipe. Only then both resolved: ".." and symbolic links / junctions (M5:
    a link inside the folder never reaches outside it). Fails closed; never raises."""
    if not path:
        return False
    try:
        s = os.fspath(path)
        if not isinstance(s, str) or _remote(s):
            return False
        a = os.path.abspath(s)
        r = root if isinstance(root, BuildRoot) else None
        if _remote(a) or _drive(a) != (r.drive if r is not None else _drive(root)):
            return False
        r = r if r is not None else BuildRoot(root)
        if r.path is None:
            return False
        p = os.path.normcase(os.path.realpath(a))
    except (OSError, ValueError, TypeError):
        return False
    return p == r.path or p.startswith(r.path.rstrip(os.sep) + os.sep)


def may_load(scheme, path, root):
    """M5 (C-7 security review, release hardening): what a request of the shell's page may load - a local file inside
    the build folder (allowed(): its HTML, scripts, styles and the Setup examples) or a data: URL (every picture the
    bridge pushes: map previews, Keyboard Mapping icons, calibration frames; Qt WebEngine 6.12 never shows these to the
    interceptor, kept for clarity). Every other local file and every other scheme (http(s), ws(s), blob, qrc, ...) is
    blocked. path: the local file of a file: URL, else None; root: the build folder or its BuildRoot (allowed())."""
    s = str(scheme or "").lower()
    return allowed(path, root) if s == "file" else s == "data"


def _json(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":"))


def js_call(fn, obj):
    """One call of an existing page global (ASCII-only JSON is a valid JS expression)."""
    return "window.%s&&window.%s(%s)" % (fn, fn, _json(obj))


def push_js(channel, payload):
    return "window.__msbotPush&&window.__msbotPush(%s,%s)" % (_json(channel), _json(payload))


def deliver_js(channel, payload):
    """As push_js, but the script's value is true only when the page's __msbotPush took the message."""
    return ("(function(){try{if(typeof window.__msbotPush!=='function')return false;"
            "window.__msbotPush(%s,%s);return true}catch(e){return false}})()" % (_json(channel), _json(payload)))


def to_js(snapshot_json):
    """One JS call carrying a published status snapshot (ASCII-only JSON text)."""
    return "window.__msbotSnapshot&&window.__msbotSnapshot(%s)" % snapshot_json


class ExtensionContext:
    """What msbot.ui.calibration_commands.handlers(ctx) receives (see the module text)."""

    def __init__(self, shell):
        self._shell = shell
        self.prompts = P

    @property
    def controller(self):
        m = self._shell.map
        return m.classic if m is not None else None

    @property
    def window(self):
        """The React shell window (the visible customer window): the owner of a dialog an extension opens. No extension
        opens one now (Keyboard Mapping's C-7 file dialog, D-3 (b), was removed with the From PC source: INV-67, owner
        2026-12-10)."""
        return self._shell

    def push(self, channel, payload):
        if not isinstance(channel, str) or not channel or channel in RESERVED:
            raise ValueError(f"channel not allowed: {channel!r}")
        self._shell.push(channel, payload)

    def later(self, a, b=None):
        """later(fn) or later(ms, fn): fn on the UI thread after ms milliseconds (default 0)."""
        ms, fn = (0, a) if b is None else (a, b)
        if not callable(fn) or not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms < 0:
            raise ValueError("later(fn) or later(ms, fn)")

        def run():
            try:
                fn()
            except Exception:
                log.exception("React shell: an extension's deferred call failed")
        self._shell.later(int(ms), run)


def farm_block_reason(objects, controller):
    """Why a farm start is refused (an extension's screen is open for this controller), or None. Each extension
    object counts by its own farm_start_blocked() if it has one, else by a calibration / Monster Wizard session
    (attributes calib / wizard, as msbot.ui.calibration_commands.Screens) that belongs to the controller. Fails
    closed: a check that raises refuses."""
    for obj in objects:
        try:
            check = getattr(obj, "farm_start_blocked", None)
            if callable(check):
                why = check()
                if why:
                    return str(why)
                continue
            for attr, what in (("calib", "calibration"), ("wizard", "the Monster Wizard")):
                s = getattr(obj, attr, None)
                if s is not None and getattr(s, "controller", None) is controller:
                    return f"close {what} first"
        except Exception:
            log.exception("React shell: farm start check failed")
            return "the start check failed"
    return None


def _qt():
    from PySide6.QtCore import QObject, Qt, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
                                         QWebEngineUrlRequestInterceptor)
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    return locals()


def _classes():
    q = _qt()
    QWebEnginePage, QWidget, QObject = q["QWebEnginePage"], q["QWidget"], q["QObject"]

    class RequestGuard(q["QWebEngineUrlRequestInterceptor"]):
        """M5 (C-7 security review): the interceptor of the shell's profile - EVERY request of its page (the main
        frame, scripts, styles, images, fetch / XHR) is checked by may_load() and blocked otherwise. Fails closed: a
        check that raises blocks (an exception escaping here would let the request through). The blocked URLs are kept
        in memory only (bounded); the log names the scheme, never a path."""

        def __init__(self, root, parent=None):
            super().__init__(parent)
            self.root = os.path.abspath(root)
            self.build = BuildRoot(self.root)                 # S-n1: resolved once, not on every request
            self.blocked = deque(maxlen=50)

        def interceptRequest(self, info):
            scheme = "?"
            try:
                u = info.requestUrl()
                scheme = u.scheme()
                if may_load(scheme, u.toLocalFile() if u.isLocalFile() else None, self.build):
                    return
                self.blocked.append(u.toString()[:300])
            except Exception:
                pass
            info.block(True)
            log.warning("React shell: a page request was blocked (%s)", scheme)

    class HardenedPage(QWebEnginePage):
        """Only the build folder may be shown; no new windows; console lines may carry commands; no file chooser or
        picker gives the page a file (chooseFiles, the File System Access requests)."""

        def __init__(self, profile, root, parent=None):
            super().__init__(profile, parent)
            self.root = os.path.abspath(root)
            self.build = BuildRoot(self.root)                 # S-n1: resolved once, not on every request
            self.refused = []
            self.file_requests = deque(maxlen=50)              # the refused file choosers' modes (never a path)
            self.on_command = None
            if hasattr(self, "fileSystemAccessRequested"):     # Qt 6.4+: the File System Access API's requests
                self.fileSystemAccessRequested.connect(self._refuse_file_access)

        def chooseFiles(self, mode, old_files, accepted_mime_types):
            """Keyboard Mapping C-7 (spec 9.4, MINOR-9): a page file input and the File System Access pickers
            (showOpenFilePicker / showSaveFilePicker / showDirectoryPicker come here too) get NO file in every mode
            (open, open multiple, upload folder, save) and nothing opens. old_files may hold a path: never logged."""
            name = getattr(mode, "name", str(mode))
            self.file_requests.append(name)
            log.warning("React shell: a page file chooser was refused (%s)", name)
            return []

        def _refuse_file_access(self, request):
            self.file_requests.append("file_system_access")
            log.warning("React shell: a page file system access request was refused")
            request.reject()

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            ok = url.isLocalFile() and allowed(url.toLocalFile(), self.build)
            if not ok:
                self.refused.append(url.toString()); log.warning("React shell: navigation refused (%s)", url.toString())
            return ok

        def createWindow(self, _type):
            return None

        def javaScriptConsoleMessage(self, level, message, line, source):
            u = q["QUrl"](source)
            local = u.isLocalFile() and allowed(u.toLocalFile(), self.build)
            if self.on_command is not None and self.on_command(message, local):
                return
            log.debug("React console: %s (%s:%s)", message, source, line)

    class MapContext(QObject):
        """The open map: .classic (the controller), .app (AppFacade). What the StatusService, PageData and the
        CommandBridge read (as they read the developer ModernWindow)."""

        def __init__(self, classic, app, parent=None):
            super().__init__(parent)
            self.classic, self.app = classic, app

    class ReactShell(QWidget):
        def __init__(self, folder, lab=False, version=None):
            super().__init__(None)
            from ...version import VERSION
            from ..command_bridge import CommandBridge
            from .presenter import ReactPresenter
            self.setAttribute(q["Qt"].WidgetAttribute.WA_QuitOnClose, True)
            self.root, self.lab, self.version = Path(folder), bool(lab), version or VERSION
            self.loaded, self.phase, self.note, self.current, self.title = False, "account", None, None, TITLE
            self.place = None                    # "choose_map" / "main" behind the account phase (None: not started)
            self._pending_start = None           # when_entitled(fn): the map session's start, after the account
            self.rows, self.session, self.map, self.service = [], None, None, None
            self.tokens, self._map_sent, self._closed = [], "-", False
            self.tick_ms = deque(maxlen=20000)                       # main-thread cost of each status push (ms)
            self.profile = q["QWebEngineProfile"](self)               # off-the-record: nothing stored on disk
            # M5: every request of the page - only the build folder's own files and data: URLs (may_load). A child of
            # the profile, so it outlives the profile's own teardown (the profile does not take ownership)
            self.interceptor = RequestGuard(folder, self.profile)
            self.profile.setUrlRequestInterceptor(self.interceptor)
            self.page = HardenedPage(self.profile, folder, self)
            s, A = self.page.settings(), q["QWebEngineSettings"].WebAttribute
            for name in ("LocalContentCanAccessRemoteUrls", "JavascriptCanOpenWindows", "JavascriptCanAccessClipboard",
                         "PluginsEnabled", "LocalStorageEnabled", "PdfViewerEnabled", "NavigateOnDropEnabled",
                         "ScreenCaptureEnabled", "JavascriptCanPaste"):
                if hasattr(A, name):
                    s.setAttribute(getattr(A, name), False)
            self.view = q["QWebEngineView"](self)
            self.view.setPage(self.page)
            self.view.setContextMenuPolicy(q["Qt"].ContextMenuPolicy.NoContextMenu)
            self.view.setAcceptDrops(False)
            lay = q["QVBoxLayout"](self); lay.setContentsMargins(0, 0, 0, 0); lay.addWidget(self.view)
            self.presenter = ReactPresenter(self.push, self._deliver, lambda: self.loaded and not self._closed)
            self.bridge = CommandBridge(None, None, reply=lambda d: self._js("__msbotReply", d),
                                        send_map=lambda p: self._js("__msbotCatalogMap", p),
                                        clipboard=q["QGuiApplication"].clipboard(),
                                        send_history=lambda lines: self._js("__msbotLogHistory", lines),
                                        prompts=self.presenter, shell=self)
            self.page.on_command = self.bridge.handle_console
            self.ctx = ExtensionContext(self)
            self.extensions = self._register_extensions()
            from .account_gate import AccountGate
            self.account = self._account_object()
            self._wire_lab_account()
            self.gate = AccountGate(self.account, self._gate_changed, self._account_stop)
            self.gate.update()
            P.register(self.presenter)
            self.timer = q["QTimer"](self); self.timer.setInterval(TICK_MS); self.timer.timeout.connect(self._tick)
            url = q["QUrl"].fromLocalFile(str((Path(folder) / "index.html").resolve()))
            url.setQuery("bridge=qt&shell=1")
            self.page.loadFinished.connect(self._loaded)
            self.page.load(url)
            self.setWindowTitle(TITLE)
            self.resize(1280, 800)

        # ------------------------------------------------------------ extensions
        def _register_extensions(self, modules=None):
            """handlers(ctx) of every EXTENSIONS module that exists, once. -> the registered command names."""
            import importlib
            import importlib.util
            names, self.extension_objects, self.extension_by_prefix = [], [], {}
            for mod_name, any_phase in (EXTENSIONS if modules is None else modules):
                try:
                    present = importlib.util.find_spec(mod_name) is not None
                except (ImportError, ValueError):
                    present = False
                if not present:
                    log.info("React shell: no extension module %s", mod_name)
                    continue
                try:
                    mod = importlib.import_module(mod_name)
                    phase = getattr(mod, "ANY_PHASE", any_phase) is True
                    groups = {}
                    for name, fn in dict(mod.handlers(self.ctx)).items():
                        groups.setdefault(str(name).split(".", 1)[0], {})[name] = fn
                    for prefix, g in sorted(groups.items()):
                        names += self.bridge.extend(prefix, g, any_phase=phase)
                        for fn in g.values():
                            obj = getattr(fn, "__self__", None)
                            if obj is not None and all(o is not obj for o in self.extension_objects):
                                self.extension_objects.append(obj)
                            if obj is not None:
                                self.extension_by_prefix.setdefault(prefix, obj)
                except Exception:
                    log.exception("React shell: the extension %s could not be registered", mod_name)
            return tuple(names)

        def _wire_lab_account(self):
            """F-13 completion: the lab verification's V2 (msbot.farm.lab_verification.set_account) reads the signed-in
            account through THIS app's AccountService (its facts). Without one every Smart Patrol input start is
            refused (fail closed)."""
            from ...farm import lab_verification
            facts = getattr(getattr(self.account, "service", None), "facts", None)
            lab_verification.set_account(facts if callable(facts) else None)

        def _account_object(self):
            """The AccountCommands behind the "account.*" handlers, or None (then the shell stays in "account")."""
            a = self.extension_by_prefix.get("account")
            if a is None or not callable(getattr(a, "entitled", None)) or not isinstance(getattr(a, "listeners", None),
                                                                                           list):
                return None
            return a

        def farm_blocked(self):
            """Why a farm start is refused now (the account; an extension's screen is open), or None. Fails closed."""
            why = self.gate.farm_blocked()
            if why:
                return why
            return farm_block_reason(self.extension_objects, self.map.classic if self.map is not None else None)

        def later(self, ms, fn):
            q["QTimer"].singleShot(int(ms), fn)

        # ------------------------------------------------------------ the account phase
        def when_entitled(self, fn):
            """fn() (the map session's start) once the account allows a new session: at once if it does already."""
            self._pending_start = fn
            if self.gate.open:
                self._gate_changed()

        def _gate_changed(self):
            if self._closed:
                return
            if self.gate.open:
                fn, self._pending_start = self._pending_start, None
                if fn is not None:
                    self.later(0, fn)                  # from the event loop: never inside the account's listener
                self.phase = self.place or "account"   # not started yet: the session start sets it
            else:
                self.phase = "account"
            self._sync_bridge()
            self.push_app()

        def _sync_bridge(self, farming=None):
            """The open map's commands reach it only while the account gate allows (gate.commands_allowed): with the
            gate closed the bridge is detached ("open a map first"), except while that map's farm still runs - stop
            and the emergency stop keep working until it has stopped (the start stays refused by farm_blocked)."""
            if self.map is None:
                return
            if farming is None:
                try:
                    farming = self.map.app.farming()
                except Exception:
                    log.exception("farm state unreadable"); farming = True     # stop / e-stop stay reachable
            if self.gate.commands_allowed(farming):
                if self.bridge.w is None:
                    self.bridge.attach(self.map, self.service)
            elif self.bridge.w is not None:
                self.bridge.detach()
                log.info("React shell: the open map's commands are refused until the account allows it")

        def _account_stop(self, why):
            """The account no longer allows the run (or signed out): the normal stop of the open map, if any."""
            if self.map is None:
                return
            try:
                farming = self.map.app.farming()
            except Exception:
                farming = True
            self.map.app.stop(reason=f"account: {why}")
            if farming:
                P.notify("warning", "Farming stopped", f"Farming stopped: {why}.")

        # ------------------------------------------------------------ to the page
        def _js(self, fn, obj):
            if self.loaded:
                self.page.runJavaScript(js_call(fn, obj))

        def push(self, channel, payload):
            """One message on a channel (fire and forget). Nothing before the page has loaded."""
            if self.loaded and not self._closed:
                self.page.runJavaScript(push_js(channel, payload))

        def _deliver(self, channel, payload, done):
            if not self.loaded or self._closed:
                done(False); return
            self.page.runJavaScript(deliver_js(channel, payload), 0, lambda v: done(v is True))

        def app_state(self):
            chooser = self.phase == "choose_map"
            fn = getattr(self.session, "chooser_summary", None) if chooser else None
            ng = getattr(self.session, "chooser_no_game", None) if chooser else None
            return {"phase": self.phase, "title": self.title, "version": self.version, "lab": self.lab,
                    "release": release.is_release(),
                    "customerPresentation": release.customer_presentation(),
                    "maps": list(self.rows) if chooser else [],
                    "current_map": self.current,
                    "note": self.note if chooser else
                    (self.gate.note() if self.phase == "account" else None),
                    "summary": fn() if callable(fn) else None,     # 0.1.3: the catalog chooser's summary line
                    "no_game": bool(ng()) if callable(ng) else False}   # 0.1.7: opened without a game picture

        def push_app(self):
            self.push("app", self.app_state())

        def _loaded(self, ok):
            # a REFUSED navigation also ends in loadFinished(False) while the page stays: only the first success counts
            if not ok:
                if not self.loaded:
                    log.warning("React shell: the page did not load")
                return
            first = not self.loaded
            self.loaded = True
            if first:
                self.push_app()
                self._subscribe()

        # ------------------------------------------------------------ phases
        def chooser_ids(self):
            return [r["id"] for r in self.rows] if self.phase == "choose_map" else []

        def _row(self, pack_id):
            return next((r for r in self.rows if r["id"] == pack_id), None) if self.phase == "choose_map" else None

        def monster_ids(self, pack_id):
            r = self._row(pack_id)
            return [m["id"] for m in r["monsters"]] if r is not None else []

        def set_monsters(self, pack_id, names):
            """map.monsters: the ticks of one row (no push: the page already shows them; later pushes carry them)."""
            if self._row(pack_id) is None or self.session is None:
                return
            self.session.set_ticks(pack_id, names)
            on = set(names)
            self.rows = [dict(r, monsters=[dict(m, checked=m["id"] in on) for m in r["monsters"]])
                         if r["id"] == pack_id else r for r in self.rows]

        def detect_map(self):
            if self.phase == "choose_map" and self.session is not None:
                self.session.detect_map()

        def set_detected(self, pack_id):
            """Find my map's result: the rows' detection; the recognised map becomes the selected one."""
            if self.phase != "choose_map":
                return
            self.rows = [dict(r, detected=r["id"] == pack_id) for r in self.rows]
            r = self._row(pack_id)
            if r is not None:
                self.current = r["id"]
            self.push_app()

        def show_chooser(self, note=None):
            """Phase "choose_map" (shown once the account allows it): the rows (picture, detection, monsters)."""
            self.place, self.note, self.current = "choose_map", note, None
            self.phase = "choose_map" if self.gate.open else "account"
            self.rows = self.session.chooser_rows() if self.session is not None else []
            last = self.session.last_choice() if self.session is not None else None
            self.current = next((r["id"] for r in self.rows if r["id"] == last), None)
            self.title = TITLE + " - choose your map"
            self.setWindowTitle(self.title)
            self.push_app()

        def choose_map(self, pack_id):
            if self.phase == "choose_map" and self.session is not None:
                self.session.open_choice(pack_id)

        def attach(self, classic, map_text, current, title):
            """Phase "main": the map's controller (hidden), its AppFacade and StatusService. current: the open map's id
            (the "app" channel's current_map)."""
            from .. import status_service
            from .facade import AppFacade
            app = AppFacade(classic)
            app.set_map(map_text, self.session.change_map if self.session is not None else None)
            app.start_blocked = self.farm_blocked             # no farm start while a calibration screen is open
            classic.farm.start_blocked = self.farm_blocked    # M3: the panel asks it too (the deferred S1 start, and
            #                                                   after each confirmation)
            from ... import run_notices                       # v0.1.7: the run notifications' EXP, as the Dashboard
            classic.farm.session_stats = lambda c=classic: run_notices.dashboard_figures(
                getattr(self, "extension_by_prefix", {}).get("dash"), c)
            self.map = MapContext(classic, app, self)
            self.service = status_service.for_window(self.map)
            self.bridge.attach(self.map, self.service, export_dir=Path(classic.store.root) / "exports")
            self.place, self.current, self.rows, self.note, self.title = "main", current, [], None, title
            self.phase = "main" if self.gate.open else "account"
            self._sync_bridge()
            self._map_sent = "-"
            self.setWindowTitle(title)
            self.timer.start()
            self.push_app()
            self._subscribe()

        def _map_closed(self):
            """Every extension object's optional map_closed() (the open map closes, or the shell closes): e.g. the
            keys import drops the picture it holds in RAM (C-7). One that raises is logged; the others still run."""
            for obj in self.extension_objects:
                fn = getattr(obj, "map_closed", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception as e:
                        log.error("React shell: an extension's map_closed failed (%s)", type(e).__name__)

        def detach(self):
            """The map closes (Change map): status off, no command reaches its controller."""
            self._map_closed()
            self.timer.stop()
            self._unsubscribe()
            if self.service is not None and not self.service.closed:
                self.service.stop()
            self.bridge.detach()
            if self.map is not None:
                self.map.deleteLater()
            self.map = self.service = None
            self._map_sent = "-"

        def quit(self):
            self.close()

        # ------------------------------------------------------------ status
        def _subscribe(self):
            svc = self.service
            if not self.loaded or svc is None or svc.closed or self.tokens:
                return
            self.tokens = [t for t in (svc.subscribe(self._push_status, owner=self),
                                       svc.subscribe_pages(self._push_pages, owner=self)) if t is not None]

        def _unsubscribe(self):
            svc = self.service
            if svc is not None and not svc.closed:
                for t in self.tokens:
                    svc.unsubscribe(t)
            self.tokens = []

        def _push_status(self, snap):
            if not self.loaded or self._closed:
                return
            t = time.perf_counter()
            mp = getattr(self.service, "map_preview", None)
            mid = mp.last_id if mp is not None else None
            if mid != self._map_sent:                                  # the static map picture: once per map
                self._map_sent = mid
                self._js("__msbotMap", mp.payload(mid) if mp is not None else None)
            self.page.runJavaScript(to_js(snap.json))                  # fire and forget
            self.tick_ms.append((time.perf_counter() - t) * 1000.0)

        def _push_pages(self, text):
            if self.loaded and not self._closed:
                self.page.runJavaScript("window.__msbotPages&&window.__msbotPages(%s)" % text)

        def _tick(self):
            self._ticks = getattr(self, "_ticks", 0) + 1
            if self._ticks % 20 == 0:                                 # every 5 s: the crash log's size bound, also
                from ...diagnostics import crash_log_guard            # before the bot window exists (review m4)
                crash_log_guard()
            if self.map is not None:
                try:
                    self.map.app.session_tick()                       # session lifecycle, as the Qt window's timer
                except Exception:
                    log.exception("session tick failed")
                try:
                    farming = self.map.app.farming()
                except Exception:
                    log.exception("farm state unreadable"); farming = True    # fail closed: the account check runs
                self.gate.tick(farming)                               # a running farm the account no longer allows
                self._sync_bridge(farming)

        # ------------------------------------------------------------ closing = closing the application
        def closeEvent(self, e):
            if not self._closed:
                self._closed = True
                self._map_closed()                                     # e.g. the keys import's picture leaves RAM
                from ...diagnostics import stall_watch_stop
                stall_watch_stop()                                     # closing may block the UI: no stall dump for it
                self.presenter.close()                                 # an open prompt ends "closed" (no answer)
                P.unregister(self.presenter)
                self.gate.close()
                self.timer.stop()
                classic = self.map.classic if self.map is not None else None
                self._unsubscribe()
                if self.service is not None and not self.service.closed:
                    self.service.stop()
                if classic is not None:
                    classic.close()               # stops capture / farming, releases keys, saves settings (as before)
            super().closeEvent(e)

    return HardenedPage, MapContext, ReactShell


def __getattr__(name):                                                # Qt WebEngine classes only on first use
    if name in ("HardenedPage", "MapContext", "ReactShell"):
        if "ReactShell" not in globals():
            page, ctx, shell = _classes()
            globals().update(HardenedPage=page, MapContext=ctx, ReactShell=shell)
        return globals()[name]
    raise AttributeError(name)
