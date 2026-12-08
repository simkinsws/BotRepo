"""StatusService - READ-ONLY publisher of the bot's existing status snapshot to UI consumers (UI architecture, phase 1).

Scope (user-approved 2026-11-27):
- It publishes the EXISTING status model. Its source is a callable returning a status.View; in the app this is
  the Dashboard's own unchanged view() (status.build plus the Dashboard's 2 s map-title cache). Nothing is
  computed that the bot does not already compute.
- It runs on the Qt main thread, exactly where the Dashboard already reads this status. No map check, safety
  check or engine work moves between threads.
- for_window(window) reads window.app (msbot.ui.shell.facade.AppFacade: the Dashboard's non-visual logic) and
  window.classic (the controller). The window is the React shell's per-map context or the developer ModernWindow.
- It is started only while it has subscribers (the React shell). Without
  subscribers it does nothing, so the Qt application is unchanged.
- It is read-only. It only reads; consumers receive immutable snapshots (JSON text) and get no reference to the
  bot.

Snapshot JSON:
    {"schema": 1, "seq": n, "wall_ms": t, "changed": bool, "age_ms": int|null,
     "freshness": "not_connected" | "no_data" | "live" | "stale",
     "view": asdict(status.View), ...extra (map, mode, watching, overlay, geometry, lab, change_map,
     area {left, right, x}, map_observed {client, id, label, status, reason, geometry} | null (lab),
     map_identity {.., basis live|startup|null, live} | null (the displayed map, A1),
     setup {id, name, unknown} | null (the selected legacy setup; in a Smart Patrol mode the map whose settings the
     window holds, 0.1.3), map_preview {id, label, basis, reason}, log)}

Freshness states:
- "not_connected": the capture is not running.
- "no_data": the capture runs but has produced no result yet.
- "stale": the newest engine result has not changed for STALE_AFTER_S while the capture runs.
- "live": otherwise.

When it publishes: as soon as the content changes (checked every PERIOD_MS), and at least every HEARTBEAT_S even
without a change (changed=false). The heartbeat lets a consumer tell a quiet bot from a hung one.

Threads:
- tick(), subscribe(), unsubscribe() and stop() must run on the thread that created the service (the Qt main
  thread). They raise otherwise.
- latest() may be called from any thread. It returns an immutable Snapshot taken under a lock.
- A failing subscriber is logged and skipped; it never reaches the bot or the other subscribers."""
import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import asdict
from typing import NamedTuple

log = logging.getLogger("msbot.ui.status")

SCHEMA = 1
PERIOD_MS = 100            # how often the content is checked for a change (main thread, ~0.5 ms per check)
HEARTBEAT_S = 1.0          # republish unchanged content at least this often
STALE_AFTER_S = 2.0        # capture running but no new engine result for this long -> "stale"
LOG_LINES = 6
_LINE = re.compile(r"^(\d\d:\d\d:\d\d)\s+([A-Z]+)\s+(?:[\w.]+:\s)?(.*)$")


class Snapshot(NamedTuple):
    seq: int
    mono: float                # time.monotonic() when it was built
    wall_ms: float
    changed: bool
    freshness: str
    json: str                  # the full snapshot, ASCII-only JSON text (immutable; safe to hand to any thread)


def parse_log(line):
    """'18:38:27 WARNING msbot.farm: text' -> ['18:38:27', 'WARNING', 'text']."""
    m = _LINE.match(line)
    return [m.group(1), m.group(2), m.group(3)] if m else ["", "INFO", line]


from .log_parse import parse as parse_line  # noqa: E402,F401  (time, level, source, message): msbot/ui/log_parse.py


def log_tail(log_view, n=LOG_LINES):
    """The last n lines of a QPlainTextEdit without copying the whole text."""
    out, b = [], log_view.document().lastBlock()
    while b.isValid() and len(out) < n:
        if b.text().strip():
            out.append(parse_log(b.text()))
        b = b.previous()
    return out[::-1]


class StatusService:
    def __init__(self, view_fn, extra_fn=None, result_fn=None, period_ms=PERIOD_MS, heartbeat_s=HEARTBEAT_S,
                 stale_after_s=STALE_AFTER_S, clock=time.monotonic, wall=time.time, use_timer=True):
        """view_fn() -> status.View; extra_fn() -> dict of JSON-safe extras; result_fn() -> (capturing, latest
        engine result or None). use_timer=False: tests drive tick() themselves."""
        self.view_fn, self.extra_fn, self.result_fn = view_fn, extra_fn or dict, result_fn or (lambda: (False, None))
        self.period_ms, self.heartbeat_s, self.stale_after_s = period_ms, heartbeat_s, stale_after_s
        self.clock, self.wall = clock, wall
        self._thread = threading.get_ident()
        self._lock = threading.Lock()
        self._latest = None
        self._subs = {}                                  # token -> callback
        self._next_token = 0
        self._content = None                             # last published content (without seq / times)
        self._last_pub = -1e18
        self._last_r, self._r_seen = None, 0.0
        self.seq = 0
        self.closed = False
        self.tick_ms = deque(maxlen=20000)               # main-thread cost of each check (ms)
        self.errors = 0
        self._timer = None
        # pages channel (screens other than the Dashboard): slower, separate subscribers, only while subscribed
        self.pages_fn, self.pages_period_s = None, 1.0
        self._page_subs, self._pages_text, self._pages_t, self._pages_latest = {}, None, -1e18, None
        self.pages_tick_ms = deque(maxlen=20000)
        if use_timer:
            from PySide6.QtCore import QTimer
            self._timer = QTimer(); self._timer.setInterval(period_ms); self._timer.timeout.connect(self.tick)

    # ---------------------------------------------------------------- consumers
    def _owner_only(self, what):
        if threading.get_ident() != self._thread:
            raise RuntimeError(f"StatusService.{what} must be called on the thread that created it (Qt main thread)")

    def subscribe(self, callback, owner=None):
        """callback(Snapshot) on every publish (main thread). owner: a QObject - unsubscribed when it is destroyed.
        The newest snapshot is delivered at once. Returns a token for unsubscribe()."""
        self._owner_only("subscribe")
        if self.closed:
            return None
        self._next_token += 1; token = self._next_token
        self._subs[token] = callback
        if owner is not None:
            owner.destroyed.connect(lambda *_: self.unsubscribe(token))
        if self._timer is not None and not self._timer.isActive():
            self._timer.start()
        if self._latest is None:
            self.tick()
        else:
            self._deliver(token, callback, self._latest)
        return token

    def unsubscribe(self, token):
        self._owner_only("unsubscribe")
        self._subs.pop(token, None); self._page_subs.pop(token, None)
        if not self._subs and not self._page_subs:
            self._stop_timer()                           # nobody listens: no work at all

    def subscribe_pages(self, callback, owner=None):
        """callback(json_text) when the page data changed (checked at most every pages_period_s). Main thread."""
        self._owner_only("subscribe_pages")
        if self.closed or self.pages_fn is None:
            return None
        self._next_token += 1; token = self._next_token
        self._page_subs[token] = callback
        if owner is not None:
            owner.destroyed.connect(lambda *_: self.unsubscribe(token))
        if self._timer is not None and not self._timer.isActive():
            self._timer.start()
        if self._pages_latest is None:
            self._pages_t = -1e18; self.tick_pages()
        else:
            self._deliver(token, callback, self._pages_latest)
        return token

    def tick_pages(self):
        """Publish the page data if it changed (at most every pages_period_s). Returns the JSON text or None."""
        self._owner_only("tick_pages")
        if self.closed or self.pages_fn is None or not self._page_subs:
            return None
        now = self.clock()
        if now - self._pages_t < self.pages_period_s:
            return None
        self._pages_t = now; t = time.perf_counter()
        try:
            text = json.dumps(self.pages_fn(), ensure_ascii=True, separators=(",", ":"))
        except Exception:
            self.errors += 1; log.exception("page data failed (the bot is not affected)"); return None
        out = None
        if text != self._pages_text:
            self._pages_text = self._pages_latest = out = text
            for token, cb in list(self._page_subs.items()):
                self._deliver(token, cb, text)
        self.pages_tick_ms.append((time.perf_counter() - t) * 1000.0)
        return out

    @property
    def subscribers(self):
        return len(self._subs)

    def latest(self):
        """The newest Snapshot or None. Any thread."""
        with self._lock:
            return self._latest

    def stop(self):
        """Window closing: no publish after this, subscribers dropped."""
        self._owner_only("stop")
        self.closed = True; self._subs.clear(); self._page_subs.clear()
        self._stop_timer()

    def _stop_timer(self):
        try:
            if self._timer is not None:
                self._timer.stop()
        except RuntimeError:                             # Qt already deleted it (interpreter shutdown)
            pass

    # ---------------------------------------------------------------- producer (main thread)
    def _freshness(self, now):
        capturing, r = self.result_fn()
        if not capturing:
            self._last_r = None
            return "not_connected", None
        if r is None:
            return "no_data", None
        if r is not self._last_r:
            self._last_r, self._r_seen = r, now
        age = now - self._r_seen
        return ("stale" if age >= self.stale_after_s else "live"), int(age * 1000)

    def tick(self):
        """Check the status; publish if it changed or the heartbeat is due. Returns the Snapshot published or None."""
        self._owner_only("tick")
        if self.closed:
            return None
        if self._page_subs:
            self.tick_pages()
        t = time.perf_counter()
        try:
            now = self.clock()
            fresh, age = self._freshness(now)
            content = {"freshness": fresh, "view": asdict(self.view_fn())}
            content.update(self.extra_fn())
            text = json.dumps(content, ensure_ascii=True, separators=(",", ":"))
        except Exception:
            self.errors += 1
            log.exception("status snapshot failed (the bot is not affected)")
            return None
        changed = text != self._content
        if not changed and now - self._last_pub < self.heartbeat_s:
            self.tick_ms.append((time.perf_counter() - t) * 1000.0)
            return None
        self.seq += 1
        wall_ms = round(self.wall() * 1000, 1)
        head = '{"schema":%d,"seq":%d,"wall_ms":%.1f,"changed":%s,"age_ms":%s,' % (
            SCHEMA, self.seq, wall_ms, "true" if changed else "false", "null" if age is None else age)
        snap = Snapshot(self.seq, now, wall_ms, changed, fresh, head + text[1:])
        with self._lock:
            self._latest = snap
        self._content, self._last_pub = text, now
        for token, cb in list(self._subs.items()):
            self._deliver(token, cb, snap)
        self.tick_ms.append((time.perf_counter() - t) * 1000.0)
        return snap

    def _deliver(self, token, cb, snap):
        try:
            cb(snap)
        except Exception:
            self.errors += 1
            log.exception("status subscriber %s failed (skipped; the bot is not affected)", token)


def _setup(pack):
    """The SELECTED setup (legacy map pack the bot was opened with) - distinct from the observed map."""
    if pack is None:
        return None
    from .. import maplib
    return {"id": pack.id, "name": pack.name, "unknown": maplib.is_unknown(pack)}


def _setup_for(c, mode, pack):
    """The snapshot's "setup". 0.1.3: in a Smart Patrol mode the legacy setup is not the user's map status (no "No
    farming setup ... Practice only" for a Smart Patrol map): the map whose settings the window holds (main.map_id) as
    {id, name, unknown False}, or None (no setup line). Other modes: the selected legacy setup, unchanged."""
    from ..settings_model import SMART_PATROL_MODES
    if mode not in SMART_PATROL_MODES:
        return _setup(pack)
    sm = c.settings_map() if callable(getattr(c, "settings_map", None)) else None
    return {"id": sm["id"], "name": sm["label"], "unknown": False} if sm else None


def for_window(window):
    """The window's StatusService (created on first use; one per window; stopped when the window closes).
    Sources are the window's existing objects, read only: AppFacade.view() (status_view.build), the map text, the
    mode / watching / overlay / geometry values, the log view and the worker's latest result."""
    svc = getattr(window, "_status_service", None)
    if svc is not None and not svc.closed:
        return svc
    a, c = window.app, window.classic
    f = c.farm
    from .map_preview import MapPreview
    preview = MapPreview(lambda: getattr(getattr(c, "geometry", None), "catalog", None))   # the CURRENT lab catalog

    def extra():
        geo = getattr(c, "geometry_chk", None)
        obs_fn = getattr(c, "map_observed", None)
        observed = obs_fn() if callable(obs_fn) else None      # lab: the map the title check sees (display only)
        id_fn = getattr(c, "map_identity", None)
        identity = id_fn() if callable(id_fn) else None        # A1/A2: what every screen shows (live or start-up)
        sv = c.settings_model.values()                  # phase 3: settings from the model, not from widgets
        r = c.worker.latest() if c.worker is not None and c.worker.running else None
        mk = r.obs.marker if r is not None else None
        cfg = f.cfg                                     # the same values the Dashboard's area bar shows
        return {"map": a.map_text(), "mode": sv["mode"], "watching": sv["watching"],
                "overlay": sv["overlay"], "geometry": bool(geo is not None and sv["geometry"]),
                "lab": geo is not None, "change_map": a.can_change_map,
                "area": {"left": cfg.left_bound, "right": cfg.right_bound, "x": mk[0] if mk else None},
                "map_observed": observed,
                "map_identity": identity,
                "setup": _setup_for(c, sv["mode"], f.expected_map()),
                "settings_map": c.settings_map() if callable(getattr(c, "settings_map", None)) else None,
                "map_preview": preview.resolve_map(identity, f.expected_map()),
                "log": log_tail(c.log_view)}

    def result():
        w = c.worker
        return (w is not None and w.running), (w.latest() if w is not None else None)
    svc = StatusService(a.view, extra, result)
    svc.map_preview = preview                           # consumers fetch the (static) picture once per map
    from .page_data import PageData
    svc.pages_fn = PageData(window, preview).build       # the other screens' data (pages channel)
    window._status_service = svc
    from PySide6.QtCore import QEvent, QObject

    class _CloseWatch(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Close and not svc.closed:
                svc.stop()
            return False
    svc._watch = _CloseWatch(window)
    window.installEventFilter(svc._watch)
    window.destroyed.connect(lambda *_: svc.closed or svc.stop())
    return svc
