"""Allowlisted UI COMMAND BRIDGE, React page -> Python (phase 5, R3; V1 React UI 2026-12-07: bridge contract v1).

The React shell (msbot/ui/shell/host.py) is the customer interface: the page offers the controls the Qt window offered,
and every command calls the EXISTING controller method. No business logic and no safety decision here or in the page:
every gate of the called method stays as it is (the input gate, FarmPanel.start_farm's checks and its movement /
attack confirmation - now answered in a React modal, still fail closed -, the key-release guard, F12 and the
emergency-stop latch engine-side).
- Allowed:
  - the log: copy, export (file name chosen here), the full history on demand;
  - catalog map previews; copying diagnostics;
  - the phone alert channel: copy it (Python copies it; the page never receives the name), set it, generate a new
    private one, send a test push (in the background, at most once per 10 s); v0.1.7: `alerts.prefs`, the phone
    notification preferences (msbot.run_notices; nothing is sent by it);
  - the bot controls of the Qt window: start / stop (any mode the controller offers), connect / disconnect, the
    emergency stop and its reset, settings (mode, watching, overlay, geometry, R-B8, attack key / range, platform
    tolerance; F-13 completion: the Smart Patrol minutes and five capabilities, and `farm.potion` - the HP potion key
    and level of the map Smart Patrol runs on; refused while a run is active), farming edges, saving, the capture
    settings;
  - `settings.diagnostics` (0.1.6 D-2): the user's "Detailed run logs" choice (msbot.release.save_detailed); switching
    it on needs the consent text the page showed; refused while a run is active;
  - prompts: `prompt.answer` (the ONE open prompt; msbot/ui/shell/presenter.py);
  - the map chooser: `map.monsters` (the monsters to hunt, as the Qt chooser's ticks), `map.detect` (its "Find my map")
    and `map.choose` (its "Open the bot"); `map.change` (the Change map flow, which asks Save / Discard / Cancel);
  - `app.quit`;
  - `ui.open_dialog`: the start-up checks (an "info" prompt). Development only, never in a release build (no native
    dialog on the customer path): the screenshot file (an OS file dialog) and the lab's map title wizard (Qt);
  - extension commands registered with extend() (msbot/ui/shell/host.py EXTENSIONS: calibration / Monster Wizard,
    account, update, dashboard); an extension registered with any_phase=True also works while no map is open.
- The farm start (`farm.start`) is refused while the shell reports a calibration or Monster Wizard screen open
  (shell.farm_blocked(); AppFacade.start_blocked checks it again when the deferred start runs).
- Not reachable: anything without a handler (rejected).

The only path from the page to Python:
- The page writes ONE console line "MSBOT_CMD {json}". The shell's console handler gives it to handle_console().
- There is no QWebChannel and no exposed object: the page cannot call any Qt or bot method.
- Every command is checked in this order:
  1. the source is the local page;
  2. the size;
  3. a rate limit;
  4. a JSON object with only id / cmd / args;
  5. the allowlist (core handlers + extensions);
  6. the phase: a map must be open (except prompt.answer, the chooser's map.monsters / map.detect / map.choose and
     app.quit, which are refused while a map is open); while a prompt is open only MODAL_OK commands (answer,
     emergency stop, stop, quit, read-only log / map / diagnostics); keys.import_drop {} (DROP_ANY_STATE: it only
     drops the Keyboard Mapping import picture) is exempt from both;
  7. each argument's type and value, per command.
- Rejected commands do nothing.
- Every command and its result is logged (audit).
- The reply goes back one-way (runJavaScript window.__msbotReply).

Actions that open a question, a window or change the bot run AFTER the reply (the bridge never blocks in a prompt)."""
import json
import logging
import re
import time
from collections import deque
from pathlib import Path

from ..branding import PRODUCT_NAME

log = logging.getLogger("msbot.ui.commands")

PREFIX = "MSBOT_CMD "
MAX_LEN = 2000
RATE_N, RATE_S = 10, 1.0                     # at most 10 commands per second
LEVELS = ("ALL", "WARNING", "ERROR")
_MAP_ID = re.compile(r"^\d{9}$")
_PREFIX = re.compile(r"^[a-z][a-z0-9_]{1,23}$")              # an extension prefix (e.g. "calib", "monster")
_SUFFIX = re.compile(r"^[a-z][a-z0-9_.]{0,47}$")             # the rest of an extension command name
PHASELESS = ("prompt.answer", "map.choose", "map.monsters", "map.detect", "app.quit")    # no open map needed
CHECKED_MAX = 200                                                # map.monsters: at most this many ticked monsters
MODAL_OK = ("prompt.answer", "estop.trigger", "farm.stop", "app.quit", "logs.copy", "logs.export", "logs.history",
            "map.preview", "diag.copy")                          # allowed while a prompt is open
# V1 foreground safety F5 (user, 2026-12-07): stopping is always possible - these never count toward or meet the rate
# limit. They still pass every other check (local page, size, JSON form, allow-list, phase) and can only stop.
RATE_EXEMPT = ("farm.stop", "estop.trigger")
# Keyboard Mapping C-7 (lead decision, 2026-12-09): the page drops the held import picture when its dialog closes or
# unmounts and never retries, so THIS command, with args exactly {}, is exempt from the open-map and open-prompt rules
# (step 6). It can only drop the picture held in RAM and push "cleared". Every other check (local page, size, rate,
# JSON form, allow-list: only once the keys extension registered it) and the audit stay; with any argument the normal
# rules apply.
DROP_ANY_STATE = ("keys.import_drop",)
TEXT_MAX = 200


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


def _keys_refusal(controller):
    """K-7 (Keyboard Mapping, D-2): ONE writer of the role keys. The refusal text while the character's keys file is in
    force in the controller's data folder (character_keys.exists: present, readable or not), else None. No store: None
    (there is nothing to read from)."""
    store = getattr(controller, "store", None)
    if store is None:
        return None
    from .. import character_keys as CK
    return CK.KEYS_PAGE if CK.exists(store.root) else None


class CommandBridge:
    def __init__(self, window, service, reply, send_map=None, clipboard=None, export_dir=None, clock=time.monotonic,
                 send_history=None, prompts=None, shell=None):
        """window: the open map's context (.app = AppFacade, .classic = the controller) or None while no map is open.
        reply(dict) / send_map(payload) / send_history(lines) go to the page; clipboard: has setText (Qt clipboard).
        prompts: the React presenter (prompt.answer, the open-prompt rule). shell: the React shell - chooser_ids(),
        monster_ids(id), set_monsters(id, names), detect_map(), choose_map(id), quit() (None: those commands are
        refused)."""
        self.w, self.svc, self.reply, self.send_map, self.send_history = window, service, reply, send_map, send_history
        self.prompts, self.shell = prompts, shell
        self._last_test = -1e18
        self.clipboard, self.clock = clipboard, clock
        self.export_dir = Path(export_dir) if export_dir else None
        self._times = deque()
        self.audit = deque(maxlen=200)               # (cmd, ok, detail) - also in the log
        self.extensions = {}                         # prefix -> command names (extend)
        self.phaseless = set(PHASELESS)              # + extension commands registered with any_phase=True
        self.HANDLERS = {"logs.copy": self.logs_copy, "logs.export": self.logs_export, "map.preview": self.map_preview,
                         "diag.copy": self.diag_copy, "alerts.copy_channel": self.alerts_copy_channel,
                         "logs.history": self.logs_history,
                         "alerts.new_channel": self.alerts_new_channel, "alerts.test": self.alerts_test,
                         "alerts.set_channel": self.alerts_set_channel, "alerts.prefs": self.alerts_prefs,
                         "ui.open_dialog": self.open_dialog,
                         "prompt.answer": self.prompt_answer, "map.choose": self.map_choose,
                         "map.monsters": self.map_monsters, "map.detect": self.map_detect,
                         "map.change": self.map_change, "app.quit": self.app_quit,
                         # the Qt window's bot controls: the EXISTING controller methods, nothing else
                         "farm.start": self.farm_start, "farm.stop": self.farm_stop,
                         "estop.trigger": self.estop_trigger, "estop.reset": self.estop_reset,
                         "settings.set": self.settings_set, "capture.connect": self.capture_connect,
                         "capture.disconnect": self.capture_disconnect, "edges.set": self.edges_set,
                         "edges.clear": self.edges_clear, "farm.save": self.farm_save,
                         "setup.save": self.setup_save, "capture.config": self.capture_config,
                         "farm.potion": self.farm_potion, "settings.diagnostics": self.settings_diagnostics}

    CORE_PREFIXES = ("logs", "map", "diag", "alerts", "ui", "prompt", "app", "farm", "estop", "settings", "capture",
                     "edges", "setup")

    # ---------------------------------------------------------------- the open map; extensions
    def attach(self, window, service, export_dir=None):
        """A map was opened (React shell): commands now reach this window's controller."""
        self.w, self.svc = window, service
        if export_dir is not None:
            self.export_dir = Path(export_dir)

    def detach(self):
        """The map was closed (Change map): no command reaches a controller until the next attach."""
        self.w = self.svc = None

    def extend(self, prefix, handlers, any_phase=False):
        """Register extension commands (msbot/ui/shell/host.py EXTENSIONS). Every name must start with prefix + ".";
        the prefix is not a core one and not taken; each handler is handler(args: dict) -> detail str and raises
        Rejected for bad input. They pass the same checks in the same order (a map must be open unless any_phase; not
        while a prompt is open) and the same audit; an unexpected exception is contained and reported as failed."""
        if not isinstance(prefix, str) or not _PREFIX.match(prefix) or prefix in self.CORE_PREFIXES \
                or prefix in self.extensions:
            raise ValueError(f"extension prefix not allowed: {prefix!r}")
        names = dict(handlers)
        for name, fn in names.items():
            if not isinstance(name, str) or not name.startswith(prefix + ".") \
                    or not _SUFFIX.match(name[len(prefix) + 1:]) or name in self.HANDLERS:
                raise ValueError(f"extension command not allowed: {name!r}")
            if not callable(fn):
                raise ValueError(f"extension handler is not callable: {name!r}")
        self.HANDLERS.update(names)
        self.extensions[prefix] = tuple(sorted(names))
        if any_phase:
            self.phaseless |= set(names)
        log.info("UI commands: %d extension command(s) registered for %r", len(names), prefix)
        return tuple(sorted(names))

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
            try:
                m = json.loads(raw)
            except ValueError:
                m = None
            if not (isinstance(m, dict) and m.get("cmd") in RATE_EXEMPT):     # F5: Stop / E-stop are never limited
                if len(self._times) >= RATE_N:
                    raise Rejected("too many commands")
                self._times.append(now)
            if m is None:
                raise Rejected("not JSON")
            if not isinstance(m, dict) or set(m) - {"id", "cmd", "args"}:
                raise Rejected("malformed command")
            rid, cmd, args = m.get("id"), m.get("cmd"), m.get("args", {})
            if not isinstance(rid, int) or isinstance(rid, bool) or not isinstance(cmd, str) or not isinstance(args, dict):
                raise Rejected("malformed command")
            h = self.HANDLERS.get(cmd)
            if h is None:
                raise Rejected(f"command not allowed: {cmd[:40]}")
            self._phase(cmd, args)
            detail = h(args)
            self._done(rid, cmd, True, detail)
        except Rejected as e:
            self._done(rid, cmd, False, str(e))
        except Exception as e:                           # a handler bug never reaches the bot
            log.exception("UI command %s failed", cmd)
            self._done(rid, cmd, False, f"failed: {type(e).__name__}")

    def _phase(self, cmd, args=None):
        if cmd in DROP_ANY_STATE and args == {}:            # C-7: only drops the held import picture (above)
            return
        if cmd not in self.phaseless and self.w is None:
            raise Rejected("open a map first")
        p = self.prompts
        if p is not None and getattr(p, "pending", None) is not None and cmd not in MODAL_OK:
            raise Rejected("a question is open - answer it first")

    def _done(self, rid, cmd, ok, detail):
        self.audit.append((cmd, ok, detail))
        (log.info if ok else log.warning)("UI command %s: %s - %s", cmd, "accepted" if ok else "REJECTED", detail)
        try:
            self.reply({"id": rid, "cmd": cmd, "ok": ok, "detail": detail})
        except Exception:
            log.exception("UI command reply failed")

    # ---------------------------------------------------------------- handlers (non-gameplay only)
    def _log_lines(self, level, query):
        from .log_parse import parse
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
        from .log_parse import parse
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

    def alerts_prefs(self, a):
        """v0.1.7: the phone notification preferences (msbot.run_notices: started, finished, stops, status - true / false
        - and status_min 15 / 30 / 60), any non-empty subset, checked strictly; saved with the app settings next to the
        channel (FarmPanel.save_notify_prefs). Nothing is sent. Allowed during a run: it changes no safety mechanism."""
        if not isinstance(a, dict):
            raise Rejected("expected the preferences")
        try:
            self.w.classic.farm.save_notify_prefs(a)
        except ValueError as e:
            raise Rejected(str(e)) from None
        except OSError as e:
            raise Rejected(f"not saved: {type(e).__name__}") from None
        return "notification settings saved"

    def alerts_test(self, a):
        """As the Qt 'Send test': the same farm.push in a background thread; the result shows on the Alerts screen (and
        is the delivery status's last notification: v0.1.7)."""
        _no_args(a)
        import threading
        from .. import run_notices as RN
        t = self.w.classic.settings_model.alert_topic.strip()
        if not t:
            raise Rejected("no channel set")
        now = self.clock()
        if now - self._last_test < 10.0:
            raise Rejected("a test was sent less than 10 s ago")
        self._last_test = now
        farm, w = self.w.classic.farm, self.w
        push = farm.push
        delivery = getattr(farm, "delivery", None)
        token = delivery.begin(RN.TEST) if delivery is not None else None
        w._alert_test = {"state": "sending", "detail": "", "at": time.strftime("%H:%M:%S")}

        def run():
            try:
                ok, detail = push(t, f"{PRODUCT_NAME} test", "Test alert - phone alerts work.", priority="default", wait=True)
            except Exception as e:                                   # network trouble never reaches the bot
                ok, detail = False, type(e).__name__
            w._alert_test = {"state": "ok" if ok else "failed", "detail": "" if ok else str(detail)[:120],
                             "at": time.strftime("%H:%M:%S")}
            if delivery is not None:
                delivery.done(token, ok, detail)
            log.info("alert test push: %s %s", "sent" if ok else "FAILED", "" if ok else detail)
        threading.Thread(target=run, daemon=True, name="test-push").start()
        return "sending test notification..."

    # The controller's own methods, after this command's reply (unchanged, with their own checks, e.g. "connect
    # first"): the start-up checks (their text is an "info" prompt). DEV_DIALOGS open native / Qt dialogs and are
    # refused in a release build (no native dialog on the customer path): the screenshot file (an OS file dialog) and
    # the lab-only map title wizard (a Qt dialog of the developer interface).
    # Calibration and the Monster Wizard are React screens (extension commands), not dialogs.
    DIALOGS = {"map_title_wizard": "calibrate_map_title", "startup_checks": "diagnostics", "choose_file": "choose_file"}
    DEV_DIALOGS = ("map_title_wizard", "choose_file")

    def open_dialog(self, a):
        if set(a) != {"name"} or a["name"] not in self.DIALOGS:
            raise Rejected("unknown dialog")
        c = self.w.classic
        from .. import release
        if a["name"] in self.DEV_DIALOGS and release.is_release():
            raise Rejected(f"{a['name'].replace('_', ' ')} is not available in this build")
        if a["name"] == "map_title_wizard" and getattr(c, "geometry_chk", None) is None:
            raise Rejected("map title calibration is not available in this setup")
        self._later(getattr(c, self.DIALOGS[a["name"]]))
        return f"opening {a['name'].replace('_', ' ')}"

    # ---------------------------------------------------------------- prompts, the map, the application
    def prompt_answer(self, a):
        """The page's answer to the ONE open prompt: {id: int, key: str | null, text?: str (<= 200)}."""
        if not set(a) <= {"id", "key", "text"} or not {"id", "key"} <= set(a):
            raise Rejected("expected id and key")
        pid, key, text = a["id"], a["key"], a.get("text")
        if not isinstance(pid, int) or isinstance(pid, bool) or not (key is None or (isinstance(key, str)
                                                                                    and 0 < len(key) <= 40)):
            raise Rejected("bad answer")
        if "text" in a and (not isinstance(text, str) or len(text) > TEXT_MAX):
            raise Rejected(f"bad text (at most {TEXT_MAX} characters)")
        if self.prompts is None:
            raise Rejected("no question is open")
        why = self.prompts.answer(pid, key, text)
        if why:
            raise Rejected(why)
        return f"answered {pid}"

    def map_choose(self, a):
        """The chooser's "Open the bot with this map": {id: a chooser row id}."""
        self._chooser(a, ("id",))
        if not isinstance(a["id"], str) or not 0 < len(a["id"]) <= 64:
            raise Rejected("bad map")
        if a["id"] not in self.shell.chooser_ids():
            raise Rejected("not a map of the chooser")
        self._later(self.shell.choose_map, a["id"])
        return f"opening {a['id']}"

    def _chooser(self, a, keys):
        if set(a) != set(keys):
            raise Rejected("expected " + ", ".join(sorted(keys)) if keys else "this command takes no arguments")
        if self.shell is None:
            raise Rejected("no map chooser here")
        if self.w is not None:
            raise Rejected("a map is open - use Change map")

    def map_monsters(self, a):
        """The chooser's monster ticks for one map: {id: a chooser row id, checked: [monster ids of that row]}."""
        self._chooser(a, ("id", "checked"))
        mid, checked = a["id"], a["checked"]
        if not isinstance(mid, str) or mid not in self.shell.chooser_ids():
            raise Rejected("not a map of the chooser")
        if not isinstance(checked, list) or len(checked) > CHECKED_MAX \
                or not all(isinstance(x, str) and 0 < len(x) <= 64 for x in checked) or len(set(checked)) != len(checked):
            raise Rejected("bad monster list")
        known = set(self.shell.monster_ids(mid))
        if not set(checked) <= known:
            raise Rejected("not a monster of this map")
        self.shell.set_monsters(mid, checked)                 # remembered for map.choose; nothing is saved yet
        return f"{len(checked)} monster(s) ticked for {mid}"

    def map_detect(self, a):
        """The chooser's "Find my map": the result arrives on the "app" channel (detected, current_map) and as a
        notice."""
        self._chooser(a, ())
        self._later(self.shell.detect_map)
        return "looking for the map in the game"

    def map_change(self, a):
        """The Change map flow (it stops the bot and asks Save / Discard / Cancel for unsaved changes)."""
        _no_args(a)
        if not self.w.app.can_change_map:
            raise Rejected("change map is not available in this setup")
        self._later(self.w.app.change_map)
        return "change map requested"

    def app_quit(self, a):
        """Close the application as the window's close button does (farming / capture stopped, keys released, saved)."""
        _no_args(a)
        if self.shell is None:
            raise Rejected("not available here")
        self._later(self.shell.quit)
        return "closing"

    # ---------------------------------------------------------------- bot controls (existing methods only)
    # No business logic or safety decision here: every command calls the method the Qt button calls, after the reply
    # (so its warnings / confirmations show as React prompts), and every gate of that method still applies.
    # V1 (2026-12-07): the React UI replaces the customer Qt window, so it offers the same modes (Practice, Walk only,
    # Walk + attack); the former Practice-only rule (R3) is removed. Whether a mode may start is decided ONLY by
    # FarmPanel.start_farm (live game window, input gate, "I'm watching", emergency stop, key-release guard, the
    # movement / attack confirmation). F12 and the emergency-stop latch are engine-side: React is one more trigger.
    SETTINGS = ("mode", "watching", "overlay", "geometry", "rb8_diagnostics", "attack_key", "attack_range_px",
                "platform_tol_px", "game_client",        # game_client: Settings "Game client" (msbot.client), auto /
    #                                                      cosmic / classic; identification only, never authorization
                "sp_minutes", "sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk")
    # F-13 completion: the Smart Patrol session settings (settings_model); refused while a run is active, as below
    RUN_LOCKED = ("mode", "watching", "attack_key", "attack_range_px", "platform_tol_px", "game_client", "sp_minutes",
                  "sp_combat", "sp_hp_potions", "sp_native", "sp_stand_jump_grab", "sp_located_walk")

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
        why = self.shell.farm_blocked() if self.shell is not None and hasattr(self.shell, "farm_blocked") else None
        if why:                                                # a calibration / Monster Wizard screen is open
            raise Rejected(why)
        self._later(self.w.app.start)                         # = the Dashboard's Start (connect if needed, start_farm)
        return f"start requested ({mode})"

    def farm_stop(self, a):
        _no_args(a)
        self._later(self.w.app.stop)                          # = the Dashboard's Stop (keys released, session ends)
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
        if name == "geometry" and getattr(c, "geometry_chk", None) is None:
            raise Rejected("map geometry is not available in this setup")
        if name == "rb8_diagnostics" and getattr(c, "rb8_chk", None) is None:
            raise Rejected("R-B8 diagnostics are not available in this setup")
        why = _keys_refusal(c) if name == "attack_key" else None
        if why:                                         # K-7: one writer while the character's keys file is in force
            raise Rejected(why)                         # (review NIT 6: before the key check, so it is the one text)
        if name == "attack_key" and c.farm.attack_key.findData(value) < 0:
            raise Rejected("unknown attack key")
        f = c.farm                       # watching: the start-time authorization never changes under a running session
        if f.loop is not None and f.loop.snapshot().running and name in self.RUN_LOCKED:
            raise Rejected("stop farming first")
        try:
            from ..settings_model import SPEC
            if not SPEC[name][0](value):
                raise Rejected(f"invalid value for {name}")
        except KeyError:
            raise Rejected("unknown setting")
        self._later(c.settings_model.set, name, value)        # -> the bound Qt widget -> its existing handlers
        return f"{name} set"

    def settings_diagnostics(self, a):
        """0.1.6 D-2: {on: bool, consent?: str} - the user's saved "Detailed run logs" choice (msbot.release; the next
        Start reads it; a running run keeps the mode it started with, so the choice is refused while one is active).
        On needs consent == release.DETAILED_CONSENT, the text the page asked the user to confirm. Saved before the
        reply: "saved" means config.json was written."""
        from .. import release
        if not isinstance(a, dict) or "on" not in a or not set(a) <= {"on", "consent"}:
            raise Rejected("unknown diagnostics setting")
        on = a["on"]
        if on is not True and on is not False:
            raise Rejected("invalid value for detailed run logs")
        if on and a.get("consent") != release.DETAILED_CONSENT:
            raise Rejected(f"detailed run logs need your confirmation: {release.DETAILED_CONSENT}")
        c = self.w.classic; f = c.farm
        if f.loop is not None and f.loop.snapshot().running:
            raise Rejected("stop farming first")
        try:
            release.save_detailed(c.store, on)
        except OSError as e:
            log.warning("detailed run logs setting not saved: %s", e)
            raise Rejected(f"the setting could not be saved ({type(e).__name__})")
        return f"detailed run logs {'on' if on else 'off'} saved"

    def farm_potion(self, a):
        """F-13 completion: the HP potion key ("" = off) and level of the map Smart Patrol runs on, saved in that map's
        settings (FarmPanel.save_sp_potion). MP potions are not settable (not authorized). Refused while running."""
        if set(a) != {"key", "pct"}:
            raise Rejected("unknown potion setting")
        from ..farm.config import POTION_KEY_NAMES
        key, pct = a["key"], a["pct"]
        if not isinstance(key, str) or (key and key not in POTION_KEY_NAMES):
            raise Rejected("unknown potion key")
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 1 <= pct <= 95:
            raise Rejected("the HP potion level must be between 1 and 95 %")
        f = self.w.classic.farm
        if f.loop is not None and f.loop.snapshot().running:
            raise Rejected("stop farming first")
        why = _keys_refusal(self.w.classic)            # K-7: one writer while the character's keys file is in force
        if why:
            raise Rejected(why)
        self._later(f.save_sp_potion, key, float(pct))
        return "potion setting requested"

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
        self._later(self.w.classic.save_profile)                # = the Qt "Save setup" (an error shows as a prompt)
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
