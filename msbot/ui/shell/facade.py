"""AppFacade: the Dashboard's NON-VISUAL logic, once, for every interface (V1 React UI, 2026-12-07).

Plain Python, no widgets. It reads and calls the classic controller (msbot.ui.main_window.MainWindow) exactly as the
Dashboard did:
- view(): status_view.build(...) from the controller's state, with the 2 s map-check cache;
- start(): connect to the game if needed (the controller's start), then the farm start (FarmPanel.start_farm - every
  gate and its confirmation unchanged) once the first picture is there (at most 5 s);
- stop(): the farm stop (keys released) and, when this session opened the capture, the capture stop;
- session_tick(): when the farm loop stopped BY ITSELF (HP guard, emergency stop, map guard, Lie Detector ...), the
  capture this session opened stops too (overlay hidden, diagnostic recording ended); the stop reason stays visible;
- toggle_connection(): Connect / Disconnect (watch only), never while farming;
- the map text and the Change map callback.
The developer window's DashboardPage (msbot/ui/modern/dashboard.py) and the React shell both use it; the StatusService,
PageData and CommandBridge read it. No gameplay decision and no safety check is made here."""
import logging

from . import status_view as S

log = logging.getLogger("msbot.ui")


def _qt_later(ms, fn):
    from PySide6.QtCore import QTimer
    QTimer.singleShot(ms, fn)


class AppFacade:
    def __init__(self, classic, later=_qt_later):
        """classic: the controller (MainWindow). later(ms, fn): run fn after ms on the UI thread (tests: inject)."""
        self.c, self.later = classic, later
        self.owns_capture = False               # the capture was opened by this session (Start): Stop closes it
        self._session_farmed = False            # the farm loop has run in this session
        self._waiting_start = 0                 # ticks of 100 ms left to wait for the first picture
        self._map_state, self._map_t = None, -1e9
        self._patrol_cache = None               # (time, FarmPanel.smart_patrol_map()) - the Smart Patrol tile, 2 s
        self._map_text, self._on_change_map = None, None
        self.on_change = None                   # callback after a deferred farm start (the Dashboard refreshes)
        self.start_blocked = None               # () -> reason or None: the React shell refuses a farm start while a
                                                # calibration / Monster Wizard screen is open (None: no extra check)

    # ---------------------------------------------------------------- actions
    def blocked(self):
        """Why a farm start is refused before the farm's own gates (start_blocked), or None. Fails closed."""
        if self.start_blocked is None:
            return None
        try:
            return self.start_blocked()
        except Exception:
            log.exception("start check failed - farm start refused")
            return "the start check failed"

    def start(self):
        """Connect (the controller's start) if not connected yet, then the farm start - same checks and questions.
        Nothing happens (False) while blocked()."""
        c = self.c
        why = self.blocked()
        if why:
            log.warning("farm start refused: %s", why)
            return False
        if c.worker is None or not c.worker.running:
            c.start()
            if c.worker is None or not c.worker.running:
                return False
            self.owns_capture = True
            self._session_farmed = False
            self._waiting_start = 50                               # up to 5 s for the first picture
            self.later(100, self._start_farm_when_ready)
            return True
        c.farm.start_farm()
        return True

    def stop(self, reason="stopped by user (STOP FARM)"):
        """End the session: the farm stop (keys released) and, if this session opened the capture, the capture stop -
        which hides the detection overlay and ends diagnostic recording. A capture started explicitly elsewhere
        (Connect, diagnostics) keeps running. reason: the farm log's stop reason (the React shell's account stop)."""
        c = self.c
        c.farm.stop_farm(reason)
        if self.owns_capture and c.worker is not None and c.worker.running:
            c.stop()
        self.owns_capture = False; self._waiting_start = 0; self._session_farmed = False

    def session_tick(self):
        """Every UI tick: the session ends with an automatic farm stop (see the module text)."""
        c = self.c
        capturing = c.worker is not None and c.worker.running
        farming = c.farm.loop is not None and c.farm.loop.snapshot().running
        if farming:
            self._session_farmed = True
        elif self._session_farmed and self.owns_capture and capturing and not self._waiting_start:
            snap = c.farm.loop.snapshot() if c.farm.loop is not None else None
            log.info("session ended after an automatic stop (%s): stopping the capture this session opened",
                     snap.stopped_reason if snap is not None else "?")
            c.stop()
            self.owns_capture = False; self._session_farmed = False
        elif not capturing:
            self.owns_capture = self.owns_capture and self._waiting_start > 0

    def _start_farm_when_ready(self):
        c = self.c
        if c.worker is not None and c.worker.running and c.worker.latest() is not None:
            self._waiting_start = 0
            why = self.blocked()                                   # e.g. a calibration screen opened meanwhile
            if why:
                log.warning("farm start refused: %s", why)
                return
            c.farm.start_farm()
            if self.on_change is not None:
                self.on_change()
            return
        self._waiting_start -= 1
        if self._waiting_start > 0:
            self.later(100, self._start_farm_when_ready)

    def toggle_connection(self):
        """Connect / Disconnect = the controller's start / stop of the capture; never while farming."""
        c = self.c
        if self.farming():
            return False
        if self.capturing():
            c.stop(); self.owns_capture = False
        else:
            c.start()
        return True

    # ---------------------------------------------------------------- state
    def capturing(self):
        w = self.c.worker
        return w is not None and w.running

    def farming(self):
        f = self.c.farm
        return f.loop is not None and f.loop.snapshot().running

    def _map(self, image):
        f = self.c.farm
        exp = f.expected_map()
        name = exp.name if exp else None
        sp = getattr(f, "_sp_guarded", None)
        from ... import map_facts as MF
        if callable(sp) and sp() and MF.cosmic_view(self.c):   # 0.1.3, the lab or an identified Cosmic client: the
            try:                                     # Smart Patrol map (its guard) instead of the legacy setup's name.
                _, mid, _ = f._sp_map_status()       # Without one, the setup's own name stays ("Setup: Unknown map").
                if mid:                              # Classic / not identified: the setup's name, as before (M-4).
                    name = f._map_label(mid)         # Display only.
            except Exception:
                log.exception("Smart Patrol map name unreadable (display only)")
        if image is None:
            return ("off", name, None)
        if f.clock() - self._map_t >= 2.0 or self._map_state is None:
            st, shown = f.map_status(image)
            self._map_state = (st, name, shown.name if shown else None)
            self._map_t = f.clock()
        return self._map_state

    def view(self):
        """The status model (status_view.View) of what the bot does now."""
        c = self.c; f = c.farm
        w = c.worker; r = w.latest() if w is not None else None
        capturing = w is not None and w.running
        snap = f.loop.snapshot() if f.loop is not None else None
        table = []
        t = c.table
        for i in range(t.rowCount()):
            cells = [t.item(i, j).text() if t.item(i, j) else "" for j in range(3)]
            if any(cells):
                table.append((t.verticalHeaderItem(i).text(), *cells))
        labels = {k: v.text() for k, v in f.labels.items()}
        from ... import client as game_client
        refocus = snap is not None and snap.running and f.focus_check_pending()     # F3: keys withheld until checked
        return S.build(capturing, r.obs if r is not None else None, snap, f.cfg,
                       self._map(r.image if capturing and r is not None else None),
                       f.estop.reason if f.estop.latched else "", labels, table, client=game_client.describe(),
                       refocus=refocus, patrol=self._patrol(snap))

    def _patrol(self, snap):
        """F-13: the Smart Patrol map check (FarmPanel.smart_patrol_map, cached 2 s) while a Smart Patrol mode is
        chosen or running; None for the FarmLoop modes (the farming-edges tile as before)."""
        from ...settings_model import SMART_PATROL_MODES
        f = self.c.farm
        sm = getattr(self.c, "settings_model", None)
        mode = snap.mode if snap is not None and snap.running else getattr(sm, "mode", None)
        if mode not in SMART_PATROL_MODES or not hasattr(f, "smart_patrol_map"):
            return None
        now = f.clock()
        cached = getattr(self, "_patrol_cache", None)
        if cached is None or now - cached[0] >= 2.0:
            cached = self._patrol_cache = (now, f.smart_patrol_map() + (self._patrol_note(),))
        return cached[1]

    def _patrol_note(self):
        """0.1.3: the Smart Patrol tile's line - the map and how it is known (map_facts.sp_status: recognised, chosen by
        hand and not verified, wrong map, no map data), or None (also Classic / a client not identified: the F-13 line
        as before). Display only."""
        try:
            from ... import map_facts as MF
            st = MF.sp_status(self.c)
            return st["tile"] if st else None
        except Exception:
            log.exception("Smart Patrol map status unreadable (display only)")
            return None

    # ---------------------------------------------------------------- the map
    def set_map(self, text, on_change=None):
        """The header text ("Map: ...") and the Change map flow (None: not offered)."""
        self._map_text = text
        if on_change is not None:
            self._on_change_map = on_change

    def map_text(self):
        return self._map_text or f"Setup: {self.c.profile.name}"

    @property
    def can_change_map(self):
        return self._on_change_map is not None

    def change_map(self):
        """The launcher's Change map flow (it stops the bot and offers to save first). False when not offered."""
        if self._on_change_map is None:
            return False
        return self._on_change_map()
