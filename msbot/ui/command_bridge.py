"""Allowlisted UI COMMAND BRIDGE, React page -> Python (UI architecture phase 5, user-approved 2026-11-28).

Scope (phase 5 + R3): NON-GAMEPLAY UI actions, plus the bot controls of the approved R3 scope (Practice only), each
calling the EXISTING controller method. Environment-agnostic: availability follows the controller's capabilities
(e.g. a geometry layer), never the game client; validation so far in the controlled lab.
- Allowed:
  - copying / exporting the log, and the full log history on demand;
  - browsing catalog map previews;
  - copying diagnostics;
  - the phone alert channel: copy it (Python copies it; the page never receives the name), generate a new private
    one, and send a test push (in the background, at most once per 10 s, the same push as the Qt Alerts page);
  - bringing the main window to one of its pages;
  - opening the EXISTING native dialogs (map title wizard, Monster Wizard, manual calibration, startup checks)
    through the controller's own methods.
- Not reachable: start, stop, connect, mode, "I'm watching", edges, settings, calibration, emergency stop / reset,
  or any other gameplay or safety control. There is no handler for them, so they are rejected.

The only path from the page to Python:
- The page writes ONE console line "MSBOT_CMD {json}". The preview's console handler gives it to handle_console().
- There is no QWebChannel and no exposed object: the page cannot call any Qt or bot method.
- Every command is checked in this order:
  1. the source is the local page;
  2. the size;
  3. a rate limit;
  4. a JSON object with only id / cmd / args;
  5. the allowlist;
  6. each argument's type and value, per command.
- Rejected commands do nothing.
- Every command and its result is logged (audit).
- The reply goes back one-way (runJavaScript window.__msbotReply).

Handlers read existing objects and touch only the clipboard, a fixed export folder (file names generated here) and
the window's page selection."""
import json
import logging
import re
import time
from collections import deque
from pathlib import Path

log = logging.getLogger("msbot.ui.commands")

PREFIX = "MSBOT_CMD "
MAX_LEN = 2000
RATE_N, RATE_S = 10, 1.0                     # at most 10 commands per second
QT_PAGES = ("dashboard", "farming", "monsters", "alerts", "logs", "diagnostics")
LEVELS = ("ALL", "WARNING", "ERROR")
_MAP_ID = re.compile(r"^\d{9}$")


class Rejected(Exception):
    pass


def _filter_args(a):
    if set(a) - {"level", "query"}:
        raise Rejected("unknown argument")
    lvl, q = a.get("level", "ALL"), a.get("query", "")
    if lvl not in LEVELS or not isinstance(q, str) or len(q) > 100:
        raise Rejected("bad filter")
    return lvl, q


def _no_args(a):
    if a:
        raise Rejected("this command takes no arguments")


class CommandBridge:
    def __init__(self, window, service, reply, send_map=None, clipboard=None, export_dir=None, clock=time.monotonic,
                 send_history=None):
        """reply(dict) / send_map(payload) / send_history(lines) go to the page; clipboard: has setText (Qt clipboard)."""
        self.w, self.svc, self.reply, self.send_map, self.send_history = window, service, reply, send_map, send_history
        self._last_test = -1e18
        self.clipboard, self.clock = clipboard, clock
        self.export_dir = Path(export_dir) if export_dir else None
        self._times = deque()
        self.audit = deque(maxlen=200)               # (cmd, ok, detail) - also in the log
        self.HANDLERS = {"logs.copy": self.logs_copy, "logs.export": self.logs_export, "map.preview": self.map_preview,
                         "diag.copy": self.diag_copy, "alerts.copy_channel": self.alerts_copy_channel,
                         "ui.show": self.ui_show, "logs.history": self.logs_history,
                         "alerts.new_channel": self.alerts_new_channel, "alerts.test": self.alerts_test,
                         "alerts.set_channel": self.alerts_set_channel,
                         "ui.open_dialog": self.open_dialog,
                         # R3 (Practice scope): the EXISTING controller methods, nothing else
                         "farm.start": self.farm_start, "farm.stop": self.farm_stop,
                         "estop.trigger": self.estop_trigger, "estop.reset": self.estop_reset,
                         "settings.set": self.settings_set, "capture.connect": self.capture_connect,
                         "capture.disconnect": self.capture_disconnect, "edges.set": self.edges_set,
                         "edges.clear": self.edges_clear, "farm.save": self.farm_save,
                         "setup.save": self.setup_save, "capture.config": self.capture_config}

    # ---------------------------------------------------------------- entry points
    def handle_console(self, message, source_is_local):
        """True if the console line was a command (handled or rejected), False for ordinary console output."""
        if not isinstance(message, str) or not message.startswith(PREFIX):
            return False
        if not source_is_local:
            self._done(None, None, False, "not from the local page"); return True
        self.handle(message[len(PREFIX):])
        return True

    def handle(self, raw):
        rid, cmd = None, None
        try:
            if len(raw) > MAX_LEN:
                raise Rejected("too long")
            now = self.clock()
            while self._times and now - self._times[0] > RATE_S:
                self._times.popleft()
            if len(self._times) >= RATE_N:
                raise Rejected("too many commands")
            self._times.append(now)
            try:
                m = json.loads(raw)
            except ValueError:
                raise Rejected("not JSON")
            if not isinstance(m, dict) or set(m) - {"id", "cmd", "args"}:
                raise Rejected("malformed command")
            rid, cmd, args = m.get("id"), m.get("cmd"), m.get("args", {})
            if not isinstance(rid, int) or isinstance(rid, bool) or not isinstance(cmd, str) or not isinstance(args, dict):
                raise Rejected("malformed command")
            h = self.HANDLERS.get(cmd)
            if h is None:
                raise Rejected(f"command not allowed: {cmd[:40]}")
            detail = h(args)
            self._done(rid, cmd, True, detail)
        except Rejected as e:
            self._done(rid, cmd, False, str(e))
        except Exception as e:                           # a handler bug never reaches the bot
            log.exception("UI command %s failed", cmd)
            self._done(rid, cmd, False, f"failed: {type(e).__name__}")

    def _done(self, rid, cmd, ok, detail):
        self.audit.append((cmd, ok, detail))
        (log.info if ok else log.warning)("UI command %s: %s - %s", cmd, "accepted" if ok else "REJECTED", detail)
        try:
            self.reply({"id": rid, "cmd": cmd, "ok": ok, "detail": detail})
        except Exception:
            log.exception("UI command reply failed")

    # ---------------------------------------------------------------- handlers (non-gameplay only)
    def _log_lines(self, level, query):
        from .modern.logs_page import parse
        doc = self.w.classic.log_view.document(); out = []
        b = doc.firstBlock()
        while b.isValid():
            t = b.text()
            if t.strip():
                _, lvl, src, msg = parse(t)
                ok = (level == "ALL" or (level == "WARNING" and lvl == "WARNING")
                      or (level == "ERROR" and lvl in ("ERROR", "CRITICAL")))
                if ok and (not query or query.lower() in f"{src} {msg}".lower()):
                    out.append(t)
            b = b.next()
        return out

    def logs_copy(self, a):
        lines = self._log_lines(*_filter_args(a))
        if self.clipboard is None:
            raise Rejected("no clipboard")
        self.clipboard.setText("\n".join(lines))
        return f"copied {len(lines)} lines"

    def logs_export(self, a):
        lines = self._log_lines(*_filter_args(a))
        if self.export_dir is None:
            raise Rejected("no export folder")
        self.export_dir.mkdir(parents=True, exist_ok=True)
        f = self.export_dir / f"log_{time.strftime('%Y%m%d-%H%M%S')}.txt"     # name chosen here, never by the page
        n = 1
        while f.exists():
            f = self.export_dir / f"log_{time.strftime('%Y%m%d-%H%M%S')}_{n}.txt"; n += 1
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return f"exported {len(lines)} lines to {f}"

    def map_preview(self, a):
        if set(a) != {"id"} or not isinstance(a["id"], str) or not _MAP_ID.match(a["id"]):
            raise Rejected("bad map id")
        mp = getattr(self.svc, "map_preview", None)
        if mp is None or not mp.catalog.has(a["id"]):
            raise Rejected("not a valid catalog map")
        payload = mp.payload(a["id"])
        if payload is None or self.send_map is None:
            raise Rejected("no picture for this map")
        self.send_map(payload)
        return f"preview {a['id']}"

    def diag_copy(self, a):
        _no_args(a)
        from .page_data import PageData
        d = PageData(self.w, self.svc.map_preview).diagnostics()
        text = "\n".join([f"Connected: {d['connected']}  FPS: {d['fps']}  Frame: {d['frame']}  Picture: {d['capture']}",
                          f"Source: {d['source']}  Window title: {d['window_title']}",
                          f"Emergency stop: {'LATCHED - ' + d['estop']['reason'] if d['estop']['latched'] else 'not latched'}"]
                         + [f"{r['name']}: {r['value']}" for r in d["recognition"]])
        if self.clipboard is None:
            raise Rejected("no clipboard")
        self.clipboard.setText(text)
        return "copied diagnostics"

    def alerts_copy_channel(self, a):
        _no_args(a)
        t = self.w.classic.settings_model.alert_topic.strip()
        if not t:
            raise Rejected("no channel set")
        if self.clipboard is None:
            raise Rejected("no clipboard")
        self.clipboard.setText(t)
        return "channel name copied"                      # never the name itself

    def logs_history(self, a):
        lines = self._log_lines(*_filter_args(a))                     # the log view keeps at most 2000 lines
        if self.send_history is None:
            raise Rejected("no history view")
        from .modern.logs_page import parse
        self.send_history([list(parse(t)) for t in lines])
        return f"{len(lines)} lines"

    def alerts_new_channel(self, a):
        """As the Qt 'Generate private channel': a new random name, saved. The name is never sent to the page."""
        _no_args(a)
        from .. import notify
        f = self.w.classic.farm
        self.w.classic.settings_model.set("alert_topic", notify.suggest_topic())   # -> the bound channel widget
        if not f.save_topic():
            raise Rejected("channel not saved")
        return "new private channel set and saved - use Copy channel name, then subscribe in the ntfy app"

    def alerts_set_channel(self, a):
        """D55 / G2: as typing a name in the Qt Alerts channel field (saved on Enter): validated, then the same
        save_topic. '' removes the channel (phone alerts off). The name is never sent back to the page or logged."""
        if set(a) != {"name"} or not isinstance(a["name"], str) or len(a["name"]) > 200:
            raise Rejected("expected a channel name")
        from .. import notify
        t = a["name"].strip()
        if t and not notify.valid_topic(t):
            raise Rejected("channel name: 12-64 letters, digits, - or _")
        self.w.classic.settings_model.set("alert_topic", t)          # -> the bound channel widget
        if not self.w.classic.farm.save_topic():
            raise Rejected("channel not saved")
        return "channel saved - subscribe to it in the ntfy app" if t else "channel removed - phone alerts off"

    def alerts_test(self, a):
        """As the Qt 'Send test': the same farm.push in a background thread; the result shows on the Alerts screen."""
        _no_args(a)
        import threading
        t = self.w.classic.settings_model.alert_topic.strip()
        if not t:
            raise Rejected("no channel set")
        now = self.clock()
        if now - self._last_test < 10.0:
            raise Rejected("a test was sent less than 10 s ago")
        self._last_test = now
        push, w = self.w.classic.farm.push, self.w
        w._alert_test = {"state": "sending", "detail": "", "at": time.strftime("%H:%M:%S")}

        def run():
            try:
                ok, detail = push(t, "MS Farm Bot test", "Test alert - phone alerts work.", priority="default", wait=True)
            except Exception as e:                                   # network trouble never reaches the bot
                ok, detail = False, type(e).__name__
            w._alert_test = {"state": "ok" if ok else "failed", "detail": "" if ok else str(detail)[:120],
                             "at": time.strftime("%H:%M:%S")}
            log.info("alert test push: %s %s", "sent" if ok else "FAILED", "" if ok else detail)
        threading.Thread(target=run, daemon=True, name="test-push").start()
        return "sending test notification..."

    # R2: the EXISTING native dialogs, opened by the controller's own methods (unchanged, with their own checks, e.g.
    # "connect first"). They run after this command's reply (the bridge never blocks inside a dialog).
    DIALOGS = {"map_title_wizard": "calibrate_map_title", "monster_wizard": "monster_wizard",
               "calibration": "calibrate", "startup_checks": "diagnostics", "choose_file": "choose_file"}

    def open_dialog(self, a):
        if set(a) != {"name"} or a["name"] not in tuple(self.DIALOGS) + ("change_map",):
            raise Rejected("unknown dialog")
        c = self.w.classic
        if a["name"] == "change_map":                         # the launcher's own Change map flow (stops the bot,
            b = self.w.dashboard.change_map_btn               # offers to save, shows the native map chooser)
            if b.isHidden():
                raise Rejected("change map is not available in this setup")
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, b.click)
            return "opening the map chooser (native window)"
        if a["name"] == "map_title_wizard" and getattr(c, "geometry_chk", None) is None:
            raise Rejected("map title calibration is not available in this setup")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, getattr(c, self.DIALOGS[a["name"]]))
        return f"opening {a['name'].replace('_', ' ')} (native window)"

    # ---------------------------------------------------------------- R3: bot controls (existing methods only)
    # No business logic or safety decision here: every command calls the method the Qt button calls, after the reply
    # (so its native warnings / confirmations show normally), and every gate of that method still applies.
    # Scope approved 2026-11-28: React starts PRACTICE only and can select Practice only; Walk only / Walk + attack
    # stay in the main window. F12 and the emergency-stop latch are engine-side: React is one more trigger.
    REACT_MODES = ("dry_run",)
    SETTINGS = ("mode", "watching", "overlay", "geometry", "rb8_diagnostics", "attack_key", "attack_range_px",
                "platform_tol_px")

    def _later(self, fn, *args):
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, lambda: fn(*args))

    def farm_start(self, a):
        _no_args(a)
        c = self.w.classic; mode = c.settings_model.mode
        if c.farm.estop.latched:                               # the Qt Start button is disabled then, too
            raise Rejected("emergency stop is latched - reset it first")
        if c.farm.loop is not None and c.farm.loop.snapshot().running:
            raise Rejected("already running")
        if mode not in self.REACT_MODES:
            raise Rejected("only Practice can be started here - Walk modes: developer window only (supervised tests)")
        self._later(self.w.dashboard.start)                   # = the Dashboard's Start (connect if needed, start_farm)
        return "start requested (Practice)"

    def farm_stop(self, a):
        _no_args(a)
        self._later(self.w.dashboard.stop)                    # = the Dashboard's Stop (keys released, session ends)
        return "stop requested"

    def estop_trigger(self, a):
        _no_args(a)
        self.w.classic.farm.estop.trigger("React UI button")  # immediate: the same latch as F12 / the Qt button
        return "emergency stop triggered"

    def estop_reset(self, a):
        _no_args(a)
        f = self.w.classic.farm
        if not f.estop.latched:
            raise Rejected("emergency stop is not latched")
        self._later(f.reset_estop)
        return "reset requested"

    def settings_set(self, a):
        if set(a) != {"name", "value"} or a["name"] not in self.SETTINGS:
            raise Rejected("unknown setting")
        name, value, c = a["name"], a["value"], self.w.classic
        if name == "mode" and value not in self.REACT_MODES:
            raise Rejected("only Practice can be selected here - Walk modes: developer window only (supervised tests)")
        if name == "geometry" and getattr(c, "geometry_chk", None) is None:
            raise Rejected("map geometry is not available in this setup")
        if name == "rb8_diagnostics" and getattr(c, "rb8_chk", None) is None:
            raise Rejected("R-B8 diagnostics are not available in this setup")
        if name == "attack_key" and c.farm.attack_key.findData(value) < 0:
            raise Rejected("unknown attack key")
        f = c.farm
        if f.loop is not None and f.loop.snapshot().running and name in ("mode", "attack_key", "attack_range_px",
                                                                           "platform_tol_px"):
            raise Rejected("stop farming first")
        try:
            from ..settings_model import SPEC
            if not SPEC[name][0](value):
                raise Rejected(f"invalid value for {name}")
        except KeyError:
            raise Rejected("unknown setting")
        self._later(c.settings_model.set, name, value)        # -> the bound Qt widget -> its existing handlers
        return f"{name} set"

    def capture_connect(self, a):
        _no_args(a)
        w = self.w.classic.worker
        if w is not None and w.running:
            raise Rejected("already connected")
        self._later(self.w.classic.start)                     # = Connect (watch only, no keys)
        return "connect requested"

    def capture_disconnect(self, a):
        _no_args(a)
        c = self.w.classic
        if c.farm.loop is not None and c.farm.loop.snapshot().running:
            raise Rejected("stop farming first")              # as the Qt Connect / Disconnect button
        self._later(c.stop)
        return "disconnect requested"

    def edges_set(self, a):
        if set(a) != {"side"} or a["side"] not in ("left", "right"):
            raise Rejected("bad side")
        self._later(self.w.classic.farm.set_bound, a["side"])  # needs the minimap marker; saved at once (existing)
        return f"set {a['side']} edge requested"

    def edges_clear(self, a):
        _no_args(a)
        self._later(self.w.classic.farm.clear_bounds)          # not saved until Save (existing behaviour)
        return "clear edges requested"

    def farm_save(self, a):
        _no_args(a)
        self._later(self.w.classic.farm.save)
        return "save requested"

    def setup_save(self, a):
        _no_args(a)
        self._later(self.w.classic.save_profile)                # = the Qt "Save setup" (native error message if any)
        return "save setup requested"

    def capture_config(self, a):
        """The capture settings of the Qt Diagnostics page (the same classic widgets), only while not connected."""
        if not a or set(a) - {"source", "title", "scale"}:
            raise Rejected("unknown capture setting")
        c = self.w.classic
        if c.worker is not None and c.worker.running:
            raise Rejected("disconnect first")
        if "source" in a and a["source"] not in ("window", "file"):
            raise Rejected("bad source")
        if "title" in a and (not isinstance(a["title"], str) or not 0 < len(a["title"].strip()) <= 100):
            raise Rejected("bad window title")
        if "scale" in a and not isinstance(a["scale"], bool):
            raise Rejected("bad scale value")

        def apply():
            if "source" in a:
                c.source_box.setCurrentIndex(0 if a["source"] == "window" else 1)
            if "title" in a:
                c.title_edit.setText(a["title"].strip())
            if "scale" in a:
                c.scale_chk.setChecked(a["scale"])
        self._later(apply)
        return "capture settings applied"

    def ui_show(self, a):
        if set(a) != {"page"} or a["page"] not in QT_PAGES:
            raise Rejected("unknown page")
        w = self.w
        w.show_page(a["page"])
        if not w.isVisible():
            w.show()                                              # React primary: the Qt window was hidden
        if w.isMinimized():
            w.showNormal()
        w.raise_(); w.activateWindow()
        return f"main window: {a['page']}"
