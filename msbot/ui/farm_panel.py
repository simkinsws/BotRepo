"""Phase 2 farming panel (Gate A/B): dry run and movement-only. Attacks are not available in this build.

Movement-only needs an explicit user action every time: capture running on the real game window, the "I am watching"
box ticked, and a confirmation dialog. F12 (global) or the button latches the emergency stop.

F-13 slice 1 (2026-12-07): Smart Patrol is the ONE customer mode (settings_model.CUSTOMER_MODES). "smart_patrol" goes
through every input gate above and is then refused before anything is built (input from the app is slice 2);
"smart_patrol_dry" (development / lab) runs msbot.smart_patrol.app_run.SmartPatrolRun, which sends no key."""
import logging
import statistics
import threading
import time
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox)

from .. import client as game_client
from .. import notify
from ..perception.verification import THRESHOLD as LD_THRESHOLD, find_lie_detector

from ..capture import WindowSource
from ..farm.config import KEY_NAMES, load_farm, save_farm
from ..farm.input import (SCAN, EmergencyStop, InputEngine, Win32Keyboard, authorized_foreground,
                          input_blocked_reason)
from ..farm.loop import FarmLoop
from ..farm.recorder import FarmRecorder
from ..farm.release_guard import ReleaseGuard

log = logging.getLogger("msbot.ui")
STATE_COL = {"APPROACH": "#0050c0", "ATTACK": "#c00000", "WAIT": "#555", "PAUSED": "#b35900", "-": "#555"}
GUARD_LOG_MAX = 256_000         # bytes of the key-release guard's own log before it is rotated (one older file kept)


def guard_keys(cfg):
    """Every key the farm loop can press with this configuration, read from the configuration itself (no second list
    to drift): what the key-release guard sends key-UP for if the application dies while a key is down."""
    names = {getattr(cfg, f) for f in vars(cfg) if f.startswith("key_") or f.endswith("_key")}
    return sorted(k for k in names if k in SCAN)


from ..confirmations import RequestBroker
from .. import release
from ..settings_model import INPUT_MODES, NO_KEY_MODES, SettingsModel, mode_allowed
from . import prompts as P
from .settings_binding import bind

class FarmPanel(QGroupBox):
    def __init__(self, main):
        super().__init__("Farming")
        self.main = main
        self.estop = EmergencyStop(); self.estop.on_trigger(self._on_estop)
        self.loop = None; self._note = None
        self.guard = None                               # key-release guard of an input mode (a separate process)
        self.release_guard = lambda keys, log_file: ReleaseGuard(keys, log=log_file)     # replaceable in tests
        self.cfg = load_farm(self._profile_dir())
        self._saved_bounds = self._bounds_key(self.cfg)
        # phase 4: decisions / notices go through a UI-independent broker (fail closed); Qt shows the same dialogs
        self.requests = RequestBroker(P.broker_answerer(self))    # the active presenter: React page or Qt dialog
        self.confirm = self.requests.confirm            # True only for an explicit, timely Yes
        self.warn = self.requests.warn
        self.input_blocked = input_blocked_reason                   # replaceable in tests
        self.input_authorized = authorized_foreground               # S1 per-check gate; replaceable in tests
        self.recorder = FarmRecorder(self.main.store.root / "farm_runs")   # evidence for live tests
        self.clock = time.monotonic                                  # replaceable in tests
        self._ld_checked = 0.0; self._ld_alerted = None
        self.alarm, self.push = notify.alarm, notify.push            # replaceable in tests
        # V1 foreground safety (2026-12-07): the input mode's pinned (source, window handle) (F1 / F2), and the time of
        # the last focus pause still waiting for a fresh map confirmation (F3; time.monotonic, any thread)
        self._pin = None; self._refocus = None; self._map_frame_t = None; self._focus_lock = threading.Lock()
        self._refocus_first = None          # (pause, id of the first frame seen stamped after it): never confirms (m2)
        self._ro_note = None                # the read-only Practice note shown in this session (once, MINOR 2)

        g = QGridLayout(self); g.setColumnStretch(1, 1)
        self.mode = QComboBox()
        if release.is_release():                        # F-13: Smart Patrol is the ONE customer mode (user 2026-12-07)
            self.mode.addItem("Smart Patrol", "smart_patrol")
        else:                                           # development / lab: the internal tools as before, + Smart Patrol
            self.mode.addItem("Practice (no keys are pressed)", "dry_run")
            self.mode.addItem("Walk only (no attacks)", "movement_only")
            self.mode.addItem("Walk + attack", "attack")    # approved by the user 2026-11-22; never default
            self.mode.addItem("Smart Patrol", "smart_patrol")
            self.mode.addItem("Smart Patrol - no keys (internal)", "smart_patrol_dry")
        g.addWidget(QLabel("Mode:"), 0, 0); g.addWidget(self.mode, 0, 1)
        self.watching = QCheckBox("I'm watching the game (F12 = emergency stop)"); g.addWidget(self.watching, 1, 0, 1, 2)
        row = QHBoxLayout()
        self.start_btn = QPushButton("Start farming"); self.start_btn.clicked.connect(self.start_farm); row.addWidget(self.start_btn)
        self.stop_btn = QPushButton("Stop farming"); self.stop_btn.clicked.connect(lambda: self.stop_farm("stopped by user (STOP FARM)")); row.addWidget(self.stop_btn)
        g.addLayout(row, 2, 0, 1, 2)
        row = QHBoxLayout()
        self.estop_btn = QPushButton("Emergency stop (F12)"); self.estop_btn.setStyleSheet("color: white; background: #b00000;")
        self.estop_btn.clicked.connect(lambda: self.estop.trigger("UI button")); row.addWidget(self.estop_btn)
        b = QPushButton("Reset emergency stop"); b.clicked.connect(self.reset_estop); row.addWidget(b)
        g.addLayout(row, 3, 0, 1, 2)
        self.range = QSpinBox(); self.range.setRange(5, 600); self.range.setValue(self.cfg.attack_range_px)
        self.tol = QSpinBox(); self.tol.setRange(0, 100); self.tol.setValue(self.cfg.platform_tol_px)
        row = QHBoxLayout()
        row.addWidget(QLabel("Attack range px:")); row.addWidget(self.range)
        row.addWidget(QLabel("Platform tolerance px:")); row.addWidget(self.tol); row.addStretch(1)
        self.attack_key = QComboBox()
        for k in KEY_NAMES:
            if k not in ("left", "right"):
                self.attack_key.addItem(k, k)
        self.attack_key.setCurrentIndex(max(0, self.attack_key.findData(self.cfg.key_attack)))
        row.insertWidget(row.count() - 1, QLabel("Attack key:")); row.insertWidget(row.count() - 1, self.attack_key)
        g.addLayout(row, 4, 0, 1, 2)
        row = QHBoxLayout()
        for text, side in (("Set LEFT edge here", "left"), ("Set RIGHT edge here", "right")):
            b = QPushButton(text); b.clicked.connect(lambda _=False, s=side: self.set_bound(s)); row.addWidget(b)
        g.addLayout(row, 5, 0, 1, 2)
        row = QHBoxLayout()
        b = QPushButton("Clear edges"); b.clicked.connect(self.clear_bounds); row.addWidget(b)
        b = QPushButton("Save farm settings"); b.clicked.connect(self.save); row.addWidget(b)
        g.addLayout(row, 6, 0, 1, 2)
        row = QHBoxLayout()                    # Lie Detector: the bot stops; this tells YOU (phone, via ntfy)
        row.addWidget(QLabel("Phone alert (ntfy):"))
        self.alert_topic = QLineEdit(str(self.main.settings.get("ntfy_topic", "")))
        self.alert_topic.setPlaceholderText("channel name - empty = no phone alerts")
        self.alert_topic.setToolTip("Free 'ntfy' app on your phone -> subscribe to this channel name. When a Lie "
                                    "Detector appears the bot stops, beeps and sends a push here.")
        self.alert_topic.editingFinished.connect(self.save_topic); row.addWidget(self.alert_topic, 1)
        b = QPushButton("New"); b.setToolTip("Make a private random channel name"); b.clicked.connect(self.new_topic)
        row.addWidget(b)
        b = QPushButton("Test"); b.setToolTip("Send a test push to your phone"); b.clicked.connect(self.test_push)
        row.addWidget(b)
        g.addLayout(row, 7, 0, 1, 2)
        self.labels = {}
        for i, k in enumerate(("State", "Reason / pause", "Target", "Attempted input", "Pulses", "Attacks",
                               "Input latency", "Boundaries", "Map setup", "Stopped")):
            g.addWidget(QLabel(k + ":"), 8 + i, 0, Qt.AlignmentFlag.AlignTop)
            lab = QLabel("-"); lab.setWordWrap(True); g.addWidget(lab, 8 + i, 1, Qt.AlignmentFlag.AlignTop)
            self.labels[k] = lab
        g.setRowStretch(18, 1)                 # keep the status rows compact at the top
        # phase 3: the controller reads these settings from the UI-independent model; the widgets stay the editors
        self.settings_model = getattr(main, "settings_model", None) or SettingsModel(
            diagnostic_recording=release.recording_default())        # (mode: settings_model.start_mode())
        for name, w, kind in (("mode", self.mode, "combo_data"), ("watching", self.watching, "check"),
                              ("attack_key", self.attack_key, "combo_data"), ("attack_range_px", self.range, "spin"),
                              ("platform_tol_px", self.tol, "spin"), ("alert_topic", self.alert_topic, "text")):
            bind(self.settings_model, name, w, kind)
        self._show_bounds()

    # ---- Lie Detector: stop, alarm, phone push (the bot never touches the window - you pass it by hand)
    def save_topic(self):
        t = self.settings_model.alert_topic.strip()
        if t and not notify.valid_topic(t):
            self.warn("Channel name: 12-64 letters, digits, - or _ (press New for a private one).")
            return False
        self.main.settings["ntfy_topic"] = t
        try:
            self.main.store.save_app(self.main._app_settings())
        except OSError as e:
            log.warning("alert channel not saved: %s", e)
        return True

    def new_topic(self):
        self.alert_topic.setText(notify.suggest_topic())
        if self.save_topic():
            nl = chr(10)
            P.info("Phone alerts", "1. Install the free app 'ntfy' on your phone." + nl +
                   "2. Tap + (subscribe to topic) and type exactly:" + nl + nl +
                   self.settings_model.alert_topic + nl + nl +
                   "3. Press Test here. Keep the name private: anyone who knows it can read the alerts.", self)

    def test_push(self):
        if not self.save_topic():
            return
        t = self.settings_model.alert_topic.strip()
        if not t:
            self.warn("Set a channel name first (press New)."); return
        ok, detail = self.push(t, "MS Farm Bot test", "Test alert - phone alerts work.", priority="default", wait=True)
        (P.info if ok else P.warning)(
            "Phone alerts", "Test sent - did your phone show it?" if ok else f"Sending failed: {detail}", self)

    def check_lie_detector(self):
        """Twice a second while the farm loop runs: is the Lie Detector window on screen? A Smart Patrol run also checks
        it itself and may stop first: that stop gets this alarm and push too, once (F-13 review M1)."""
        if self.loop is None:
            return False
        if not self.loop.snapshot().running:
            image = self._run_lie_detector()
            if image is None:
                return False
            self.on_lie_detector(image, None, None)
            return True
        now = self.clock()
        if now - self._ld_checked < 0.5:
            return False
        self._ld_checked = now
        w = self.main.worker; r = w.latest() if w is not None else None
        if r is None or r.image is None:
            return False
        score, loc = find_lie_detector(r.image)
        if score < LD_THRESHOLD:
            return False
        self.on_lie_detector(r.image, score, loc)
        return True

    def _run_lie_detector(self):
        """The frame on which a Smart Patrol run's OWN Lie Detector check stopped it (SmartPatrolRun.take_lie_detector),
        taken once; None for a FarmLoop (it has no check of its own) or when there is none."""
        from ..smart_patrol.app_run import SmartPatrolRun
        return self.loop.take_lie_detector() if isinstance(self.loop, SmartPatrolRun) else None

    def on_lie_detector(self, image, score, loc):
        """score / loc: the panel's own detection; None when a Smart Patrol run's own check stopped it first."""
        msg = "LIE DETECTOR on screen - bot STOPPED. Pass it yourself in the game, then start again."
        self.stop_farm(msg)                                        # releases every key at once
        self._run_lie_detector()                                   # the run may ALSO have stopped for it: one alert
        self._note = msg
        log.warning("Lie Detector window detected (%s) - farm stopped, alerting",
                    "by the Smart Patrol run's own check" if score is None else f"score {score:.3f} at {loc}")
        self.alarm()
        t = self.settings_model.alert_topic.strip()
        if t:
            self.push(t, "MapleStory: Lie Detector!", "Lie Detector on screen - bot stopped. Pass it by hand now.")
        else:
            log.warning("no phone alert channel set - only the PC alarm sounded")
        # The screenshot is evidence only, never in the release configuration (msbot.release); development / lab: while
        # diagnostic recording is on, as before. The stop, the alarm and the push above happen in every configuration.
        if self.recording_consent() and release.may_write_screen_images():
            try:
                import cv2
                d = self.main.store.root / "alerts"; d.mkdir(parents=True, exist_ok=True)
                f = d / f"lie_detector_{time.strftime('%Y%m%d-%H%M%S')}.png"
                cv2.imwrite(str(f), image); log.info("screenshot kept: %s", f)
            except Exception as e:                                   # evidence only: never block the stop
                log.warning("screenshot not saved: %s", e)
        self._ld_alerted = self.clock()

    def recording_consent(self):
        """May this session write diagnostic recordings to disk (settings_model.diagnostic_recording)? Development /
        lab configuration: yes, as always. Customer / release configuration: only with the user's consent in this
        session (msbot.release) - without it frames are processed in RAM and nothing of them is persisted."""
        return bool(self.settings_model.diagnostic_recording)

    def recording_room(self):
        """May a NEW recording start now? Customer / release configuration: only while the recordings already stored
        are below the storage budget - the program never deletes one. Development / lab: always."""
        return release.recording_room(self.main.store.root)[0]

    # ---- key-release guard (msbot.farm.release_guard): a separate process that sends key-UP for the loop's keys if
    # the application dies while one is down. It is armed before an input mode may send a key - no guard, no input -
    # and told to go, without sending anything, once the loop has stopped and released its own keys.
    def _guard_log(self):
        """The guard's own small log: after the application died it is the only witness of a release. Bounded."""
        f = self.main.store.root / "logs" / "release_guard.jsonl"
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists() and f.stat().st_size > GUARD_LOG_MAX:
                f.replace(f.with_name(f.name + ".1"))
        except OSError:
            pass
        return f

    def _disarm_guard(self):
        g, self.guard = self.guard, None
        if g is not None and g.alive() and not g.disarm(2.0):
            log.warning("key-release guard did not confirm the clean stop (%s)", g.status()["state"])

    # ---- map guard: the profile must belong to the map the game shows (map-library profiles only)
    MAP_CHECK_S = 2.0           # how often the minimap title is read while farming
    MAP_UNSEEN_STOP_S = 6.0     # title of the chosen map not visible this long -> stop (minimap closed / other map)

    def expected_map(self):
        """The map pack this profile was made from (data_maps/profiles/<id>/map_pack.json), or None (classic
        profiles: no guard, behaviour unchanged)."""
        name = self.main.profile.name
        cached = getattr(self, "_map_cache", None)
        if cached is not None and cached[0] == name:
            return cached[1]
        pack = None
        f = self._profile_dir() / "map_pack.json"
        if f.exists():
            try:
                import json
                from .. import maplib
                pid = json.loads(f.read_text(encoding="utf-8"))["pack"]
                packs = maplib.load_packs()
                pack = next((p for p in packs if p.id == pid), None)
                if pack is None and pid == maplib.UNKNOWN_MAP_ID:
                    pack = maplib.unknown_pack()          # Phase 3: no pack for this map (Practice only)
                self._all_packs = packs
            except (OSError, ValueError, KeyError) as e:
                log.warning("map guard: %s unreadable (%s) - not checked", f, e)
        self._map_cache = (name, pack)
        return pack

    def map_status(self, image):
        """('ok' | 'wrong' | 'unseen' | 'off', shown pack or None)."""
        pack = self.expected_map()
        from .. import maplib
        if maplib.is_unknown(pack):                    # unknown map: a KNOWN map's title means the map changed
            shown = maplib.recognised(image, getattr(self, "_all_packs", []))
            return ("wrong", shown) if shown is not None else ("ok", None)
        if pack is not None and pack.title is None and (maplib.lab_mode() or game_client.is_cosmic()):
            return "unseen", None                       # lab / Cosmic map without a title for it: never confirmed
        if pack is None or pack.title is None:
            return "off", None
        best = maplib.identify(image, getattr(self, "_all_packs", [pack]))
        shown = best[0][1] if best and best[0][0] >= maplib.TITLE_MIN else None
        if shown is None:
            return "unseen", None
        return ("ok" if shown.id == pack.id else "wrong"), shown

    def check_map(self):
        """Every MAP_CHECK_S while the farm loop runs: is the game still on the chosen map?
        F4 (V1 foreground safety): a frame taken with the game NOT in front is unavailable (B2, as the farm loop): it
        neither confirms nor counts toward MAP_UNSEEN_STOP_S; the unseen time restarts on foreground frames.
        F3: after a focus pause the check runs at once on the first frame taken after it with the game in front, and an
        input mode sends no key until a check confirms afresh (the foreground test of start_farm). WindowSource.grab
        tests the foreground BEFORE the grab and stamps the frame AFTER it, so the first frame seen stamped after the
        pause may have seen the game in front before it: only a frame with a greater id (grabbed after that one was
        stamped) confirms, and a confirmation clears only the pause it was checked against (review m2)."""
        if self.loop is None or not self.loop.snapshot().running:
            self._map_unseen_since = None
            return None
        w = self.main.worker; r = w.latest() if w is not None else None
        if r is not None and r.obs.foreground is False:            # F4: unavailable information, no verdict
            self._focus_pause(r.obs.t); self._map_unseen_since = None
            return None
        now = self.clock()
        p = self._refocus                                          # F3: a pause not yet checked on a later frame
        due = p is not None and (self._map_frame_t is None or self._map_frame_t <= p)
        if not due and now - getattr(self, "_map_checked", -1e9) < self.MAP_CHECK_S:
            return None
        if p is not None:                                          # F3: only a frame taken after the pause confirms
            if r is None or r.image is None or r.obs.t <= p:
                return None
            k = self._refocus_first
            if k is None or k[0] != p:
                k = self._refocus_first = (p, r.obs.frame_id)      # stamped after the pause, tested maybe before it
            if r.obs.frame_id <= k[1] or r.obs.foreground is not True:
                return None
        self._map_checked = now
        if r is None or r.image is None:
            return None
        self._map_frame_t = r.obs.t
        from .. import maplib
        if maplib.is_unknown(self.expected_map()) and self.loop.snapshot().mode not in NO_KEY_MODES:
            self.stop_farm(self.UNKNOWN_NOTE); self._note = self.UNKNOWN_NOTE      # defensive: never input here
            return "wrong"
        st, shown = self.map_status(r.image)
        if st == "wrong":
            self.on_wrong_map(r.image, shown)
        elif st == "unseen" and self._lab_read_only():
            self._read_only_note()                        # lab / Cosmic Dry run: warn only, no input is ever sent
        elif st == "unseen":
            since = getattr(self, "_map_unseen_since", None)
            if since is None:
                self._map_unseen_since = now
            elif now - since >= self.MAP_UNSEEN_STOP_S:
                self.on_wrong_map(r.image, None)
        else:
            self._map_unseen_since = None
            if p is not None:
                self._focus_confirmed(p)                           # 'ok' / 'off' (no guard): as at the start
        return st

    def focus_check_pending(self):
        """F3, read only (the React status): the input mode withholds every key until a map check after a focus pause
        confirms. Practice has no pinned window, so never."""
        return self._pin is not None and self._refocus is not None

    def _focus_pause(self, t):
        """F3: the game was not in front at time t (a frame's or a key check's time.monotonic; any thread). An input
        mode sends no key until a map check on a frame taken after t confirms (check_map)."""
        with self._focus_lock:
            if self._refocus is None or t > self._refocus:
                self._refocus = t

    def _focus_confirmed(self, p):
        with self._focus_lock:                                     # a newer pause (recorded since) stays (m2)
            if self._refocus == p:
                self._refocus = None

    def _loop_obs(self):
        """The input loop's frames (farm thread): a frame taken with the game not in front is a focus pause (F3)."""
        o = self._obs()
        if o is not None and o.foreground is False:
            self._focus_pause(o.t)
        return o

    def on_wrong_map(self, image, shown):
        exp = self.expected_map()
        from .. import maplib
        if maplib.is_unknown(exp) and shown is not None:
            msg = (f"MAP CHANGED - the game now shows {shown.name}, which has its own setup. Practice STOPPED. "
                   f"Use Change map to open {shown.name}.")
            push = f"Map changed to {shown.name} - Practice stopped."
        elif shown is not None:
            msg = (f"WRONG MAP - the game shows {shown.name}, but the bot is set up for {exp.name}. Bot STOPPED. "
                   f"Use Change map (or go back to {exp.name}).")
            push = f"Wrong map: game shows {shown.name}, bot is set for {exp.name} - stopped."
        else:
            msg = (f"MAP NOT CONFIRMED - the minimap title of {exp.name} is not visible (minimap closed or covered, "
                   f"or another map). Bot STOPPED. Open the minimap (M) / check the map, then start again.")
            push = f"Map not confirmed ({exp.name}) - bot stopped."
        self.stop_farm(msg)
        self._note = msg; self._map_unseen_since = None
        log.warning("map guard: %s", msg)
        self.alarm()
        t = self.settings_model.alert_topic.strip()
        if t:
            self.push(t, "MapleStory: wrong map", push)

    def start_check_map(self):
        """Before START FARM: None = OK (or no guard), else the reason to refuse."""
        w = self.main.worker; r = w.latest() if w is not None else None
        if r is None or r.image is None:
            return None
        st, shown = self.map_status(r.image)
        exp = self.expected_map()
        if st == "wrong":
            from .. import maplib
            if maplib.is_unknown(exp):                     # F4: "go to Unknown map" is not a place in the game
                return (f"The game shows {shown.name}, but this bot was opened without a known map.\n\nUse Change map "
                        f"and choose {shown.name}.")
            return (f"The game shows {shown.name}, but this bot is set up for {exp.name}.\n\nUse Change map and choose "
                    f"{shown.name}, or go to {exp.name} in the game first.")
        if st == "unseen" and self._lab_read_only():
            self._read_only_note()
            return None
        if st == "unseen":
            return (f"The bot cannot confirm the map: the minimap title of {exp.name} is not visible.\n\nOpen the "
                    f"minimap in the game (M) so its title shows, then start again.")
        return None

    UNKNOWN_NOTE = ("Unknown map: Practice only. The bot shows what it would do but sends no input. Movement and "
                    "attacks need a known map (use Change map).")
    UNKNOWN_RELEASE_NOTE = "Unknown map: the bot needs a known map (use Change map). No input is sent."

    LAB_NOTE = ("LAB: map not confirmed (no Cosmic title for this map) - Practice only, no keys are pressed. "
                "Movement and attacks need a confirmed map.")
    COSMIC_NOTE = "Map not confirmed for this map - Practice only, no keys are pressed."

    def _read_only_note(self):
        """Practice on an unconfirmed map: the lab's text in the lab, the customer text otherwise (an identified Cosmic
        client). Shown - beep and log - ONCE per session, or again only when the text changes (review MINOR 2: the
        2 s map check set it every time)."""
        from .. import maplib
        note = self.LAB_NOTE if maplib.lab_mode() else self.COSMIC_NOTE
        if note != self._ro_note:
            self._ro_note = self._note = note

    def _lab_read_only(self):
        """Cosmic lab launcher or an identified Cosmic client (msbot.client; its title-less packs read 'unseen', see
        map_status), Dry run selected: an unconfirmed map only warns (read-only diagnostics). Every other case keeps
        the normal guard: Movement / attacks are refused or stopped exactly as before. The internal no-key Smart Patrol
        run (settings_model.NO_KEY_MODES) sends no key either: read-only like Practice."""
        from .. import maplib
        if not (maplib.lab_mode() or game_client.is_cosmic()):
            return False
        if self.loop is not None and self.loop.snapshot().running:   # the RUNNING loop's mode, not the combo box
            return self.loop.snapshot().mode in NO_KEY_MODES
        return self.settings_model.mode in NO_KEY_MODES

    # ---- helpers
    def _profile_dir(self):
        return self.main.store.profiles_dir / self.main.profile.name

    def _save_cfg(self, cfg):
        """Step 5: the farm values belong to the map the window was opened for (catalog id) when it has one (lab);
        otherwise to the set-up profile, as before."""
        mid = getattr(self.main, "map_id", None)
        if mid:
            from .. import map_settings as MS
            MS.save(self.main.store, mid, cfg, source=getattr(self.main, "map_settings_source", None))
        else:
            save_farm(self._profile_dir(), cfg)

    def _current_cfg(self):
        s = self.settings_model
        return replace(self.cfg, attack_range_px=s.attack_range_px, platform_tol_px=s.platform_tol_px,
                       key_attack=s.attack_key).validate()

    def _obs(self):
        w = self.main.worker
        r = w.latest() if w is not None else None
        return r.obs if r is not None else None

    @staticmethod
    def _bounds_key(c):
        return (c.left_bound, c.right_bound, c.left_bound_y, c.right_bound_y)

    def bounds_text(self, marker_x=None):
        c = self.cfg
        if c.left_bound is None and c.right_bound is None:
            return "none set (searching needs LEFT and RIGHT)"
        f = lambda v: "-" if v is None else f"{v:.1f}"
        saved = "saved" if self._bounds_key(c) == self._saved_bounds else "NOT saved - press Save"
        t = f"LEFT {f(c.left_bound)} .. RIGHT {f(c.right_bound)} (minimap x, {saved})"
        if c.left_bound_y is not None or c.right_bound_y is not None:
            t += f"\nplatform height: minimap y {f(c.left_bound_y)} / {f(c.right_bound_y)} (where the edges were set; slopes are followed, drops stop the bot)"
        if marker_x is not None:
            parts = [f"you are at {marker_x:.1f}"]
            if c.left_bound is not None:
                parts.append(f"{marker_x - c.left_bound:+.1f} from LEFT")
            if c.right_bound is not None:
                parts.append(f"{c.right_bound - marker_x:+.1f} to RIGHT")
            inside = ((c.left_bound is None or marker_x >= c.left_bound - 1) and
                      (c.right_bound is None or marker_x <= c.right_bound + 1))
            t += "\n" + ", ".join(parts) + (" - inside the area" if inside else " - OUTSIDE the area")
        return t

    def _show_bounds(self):
        o = self._obs() if getattr(self.main, "worker", None) is not None else None
        mx = float(o.marker[0]) if o is not None and o.marker is not None else None
        self.labels["Boundaries"].setText(self.bounds_text(mx))
        self.labels["Boundaries"].setStyleSheet("color: #a000a0; font-weight: bold;"
                                                if self.cfg.left_bound is not None or self.cfg.right_bound is not None
                                                else "")

    # ---- actions
    def set_bound(self, side):
        o = self._obs()
        if o is None or o.marker is None:
            self.warn("No minimap position right now: start the capture and make sure the marker is found."); return
        x, y = round(float(o.marker[0]), 1), round(float(o.marker[1]), 1)
        try:
            self.cfg = replace(self.cfg, **{f"{side}_bound": x, f"{side}_bound_y": y}).validate()
        except ValueError as e:
            self.warn(str(e)); return
        self.save()                       # live 09:10: edges were set but never saved (the top 'Save' is the profile)
        self._show_bounds()

    def clear_bounds(self):
        self.cfg = replace(self.cfg, left_bound=None, right_bound=None, left_bound_y=None, right_bound_y=None)
        self._show_bounds()

    def save(self):
        try:
            self.cfg = self._current_cfg(); self._save_cfg(self.cfg)
        except (ValueError, OSError) as e:
            self.warn(str(e)); return False
        self._saved_bounds = self._bounds_key(self.cfg); self._show_bounds()
        return True

    def start_farm(self):
        if self.loop is not None:                        # never two loops (bug seen live: both sent pulses)
            self.loop.stop("restarted")
            image = self._run_lie_detector()
            if image is not None:                        # a run's own Lie Detector stop not yet alerted: alert, no start
                self.on_lie_detector(image, None, None); return
            self.loop = None
        self._disarm_guard()                             # the previous loop has released its keys
        mode = self.settings_model.mode
        if not mode_allowed(mode):                       # F-13: release offers Smart Patrol only (fail closed)
            log.warning("START FARM refused: mode %r is not available in this configuration", mode)
            self.warn("This mode is not available in this version."); return
        w = self.main.worker
        if w is None or not w.running:
            self.warn("Press START (capture) first."); return
        try:
            self.cfg = self._current_cfg()
        except ValueError as e:
            self.warn(str(e)); return
        from .. import maplib
        if maplib.is_unknown(self.expected_map()) and mode not in NO_KEY_MODES:
            # Phase 3: unknown maps are Practice only, no input (release: no Practice to offer, D6)
            self.warn(self.UNKNOWN_RELEASE_NOTE if release.is_release() else self.UNKNOWN_NOTE); return
        self._ro_note = None                             # a new session: its read-only note is shown once
        wrong = self.start_check_map()                 # map-library profiles: the game must show this map
        if wrong:
            log.warning("START FARM refused (map guard): %s", wrong.replace("\n", " ")); self.warn(wrong); return
        self._map_unseen_since = None; self._map_checked = self.clock()
        self._pin = self._refocus = None                 # a new start: confirmed by the start checks above
        if getattr(self.main, "engine", None) is not None:
            self.main.engine.fallback_enabled = mode == "dry_run"   # D46 lab fallback: read-only Practice only
        engine = None
        if mode in INPUT_MODES:
            if not isinstance(w.source, WindowSource):
                self.warn("Movement only / attacks need the live game window as the source (not a screenshot)."); return
            src, hwnd_gate = w.source, w.source.hwnd          # the window this gate checks (F1: pinned below)
            blocked = self.input_blocked(hwnd_gate)
            if blocked:
                self.warn(blocked); return
            if not self.settings_model.watching:
                self.warn("Tick 'I am watching the game' first."); return
            if self.estop.latched:
                self.warn(f"Emergency stop is latched ({self.estop.reason}). Reset it first."); return
            if mode == "smart_patrol":
                # F-13 slice 1: every gate above passed, and still NOTHING is built - no guard, keyboard, F12 poller or
                # loop. Smart Patrol with game input from the app is slice 2 (D5).
                _, why = self.smart_patrol_map()
                log.warning("START FARM refused (Smart Patrol): %s", why or self.SP_INPUT_LATER)
                self.warn(why or self.SP_INPUT_LATER); return
            # No guard, no input: armed here, before the confirmation, so that everything after the user's Yes is
            # exactly as before (the confirmation dialog keeps the UI-side safety checks running; arming takes ~0.2 s).
            guard = self.release_guard(guard_keys(self.cfg), self._guard_log())
            if not guard.start():
                log.error("START FARM refused: key-release guard %s", guard.status()["state"])
                self.warn("The key-release guard could not be started, so no keys are sent. (It is the separate "
                          "process that releases the keys if this program stops unexpectedly.) Practice mode still "
                          "works. Try Start again; if it keeps failing, restart the program."); return
            self.guard = guard
            text = ("This holds LEFT/RIGHT keys in MapleStory (walking) while it is in front, released after every "
                    "decision that stops walking. No attacks.")
            if mode == "attack":
                text = (f"Gate C: walking as in Movement only PLUS basic attacks with the '{self.cfg.key_attack}' key: "
                        f"one {self.cfg.attack_burst_s:.2f}s burst at most every {self.cfg.attack_interval_s:.1f}s, only "
                        f"when a monster on this platform is within {self.cfg.attack_range_px} px and the character "
                        f"faces it. Check that '{self.cfg.key_attack}' IS your attack key in the game.")
            if not self.confirm("Movement + attacks" if mode == "attack" else "Movement only",
                                text + " F12 or the red button stops it at once." + chr(10) + chr(10) + "Start?"):
                self._disarm_guard(); return
            if self.guard is not guard or not guard.alive():        # lost (or replaced) while the question was open
                self._disarm_guard(); self.warn("The key-release guard stopped. No keys are sent. Press Start again.")
                return
            if w.source is not src or src.hwnd != hwnd_gate:          # another window while the question was open
                log.warning("START FARM refused: the game window changed during the confirmation")
                self._disarm_guard(); self.warn("The game window changed - no keys are sent. Press Start again.")
                return
            hwnd0, size0 = hwnd_gate, game_client.measured()
            # S1: "in front" for input = the game window is in front AND it is still the authorized Cosmic lab client
            # (re-verified on every check; Win32Keyboard verifies the foreground process again on every key-down).
            # V1 foreground safety (2026-12-07): F1 the window the start gate checked (pinned: never a window of the
            # same title found later), F3 with the client size measured at the start, and no focus pause waiting for
            # its fresh map confirmation (check_map).
            def fg():
                if hwnd0 is None or src.hwnd != hwnd0 or size0 is None or game_client.measured() != size0:
                    return False
                if not src.api.is_foreground(hwnd0):
                    self._focus_pause(time.monotonic()); return False
                return self.input_authorized(hwnd0) and self._refocus is None
            pinned = lambda: hwnd0 is not None and authorized_foreground(hwnd0)     # noqa: E731 (F1, every key-down)
            try:
                engine = InputEngine(Win32Keyboard(authorize=pinned), fg, self.estop)
            except RuntimeError as e:
                self._disarm_guard(); self.warn(str(e)); return
            self._pin = (src, hwnd0)
            self.estop.start_hotkey(self.cfg.estop_vk)
        if mode == "smart_patrol_dry":                   # F-13: the internal no-key Smart Patrol run (never a FarmLoop)
            self.loop = self._smart_patrol_run()
            if self.loop is not None:
                self.main.profile_box.setEnabled(False); self.main.calib_btn.setEnabled(False)
            return
        hb = lambda: None if getattr(self, "_safety_hb", None) is None else self.clock() - self._safety_hb   # noqa: E731
        self.loop = FarmLoop(self._obs if engine is None else self._loop_obs, self.cfg, engine=engine, estop=self.estop,
                             notify=self._notify, safety_age=hb)
        self.loop.start(mode)
        if mode in ("movement_only", "attack") and self.recording_consent() and self.recording_room():
            try:                                                    # release: only with consent and room to store it
                self.recorder.start()
            except OSError as e:
                log.warning("farm recorder not started: %s", e)
        self.main.profile_box.setEnabled(False); self.main.calib_btn.setEnabled(False)

    # ---- Smart Patrol (F-13 slice 1; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md)
    SP_NO_MAP = "Smart Patrol has no map data for this map yet. No input is sent."
    SP_INPUT_LATER = "Smart Patrol with game input from the app is not available yet. No keys are sent."

    def _sp_catalog(self):
        """The geometry catalog Smart Patrol reads: the window's own (lab), else one opened once here."""
        cat = getattr(getattr(self.main, "geometry", None), "catalog", None)
        if cat is None:
            cat = getattr(self, "_sp_cat", None)
            if cat is None:
                from .. import geometry_catalog as GC
                cat = self._sp_cat = GC.Catalog(GC.ROOT)
        return cat

    def smart_patrol_map(self):
        """(catalog map id, None) when Smart Patrol has geometry for the open map, else (None, SP_NO_MAP) (D1: refused,
        never a silent FarmLoop fallback). The map (D2): the catalog id this window was opened for (main.map_id), else
        the reviewed pack link (geometry_catalog/pack_links.json) of the open map-library pack for the Cosmic client
        (lab launcher or an identified Cosmic client; Classic has no links, D8). Read-only; any error -> refused."""
        try:
            mid = getattr(self.main, "map_id", None)
            if not mid:
                from .. import maplib
                pack = self.expected_map()
                if pack is not None and not maplib.is_unknown(pack) and (maplib.lab_mode() or game_client.is_cosmic()):
                    from .. import geometry_catalog as GC
                    mid = GC.pack_links(GC.ROOT).get(pack.id, {}).get("cosmic")
            if mid and self._sp_catalog().has(mid):
                return str(mid), None
        except Exception:
            log.exception("Smart Patrol map check failed - refused")
        return None, self.SP_NO_MAP

    def _smart_patrol_run(self):
        """The internal no-key run (msbot.smart_patrol.app_run), started; None when refused (the reason was shown)."""
        mid, why = self.smart_patrol_map()
        if why:
            log.warning("START FARM refused (Smart Patrol): %s", why); self.warn(why); return None
        from ..smart_patrol.app_run import SmartPatrolRun

        def latest():
            w = self.main.worker
            return w.latest() if w is not None else None
        logs = self.main.store.root / "smart_patrol_runs" if self.recording_consent() else None
        run = SmartPatrolRun(latest, self._sp_catalog(), mid, self.estop, minimap_cfg=self.main.profile.minimap,
                             notify=self._notify, log_root=logs)
        try:
            run.start("smart_patrol_dry")
        except Exception as e:                           # nothing runs: the run ends, the reason is shown
            log.exception("Smart Patrol run not started")
            run.stop(f"not started: {e}")
            self.warn(f"Smart Patrol could not start: {e}"); return None
        return run

    def stop_farm(self, reason="stopped by user"):
        if self.loop is not None:
            self.loop.stop(reason)
        self._disarm_guard()                             # after the loop released its keys: the guard sends nothing
        self.recorder.stop()
        self.estop.stop_hotkey()
        self.main.profile_box.setEnabled(True); self.main.calib_btn.setEnabled(True)

    def reset_estop(self):
        self.estop.reset()

    def _on_estop(self):                       # any thread: the loop latches itself; keys are released by the engine
        self._note = f"EMERGENCY STOP: {self.estop.reason}"

    def _notify(self, msg):                    # farm thread: no Qt calls here
        self._note = msg

    # ---- UI refresh (main thread, called from MainWindow.poll)
    def learn_map_values(self):
        """Store what the engine measured on this map (map scale, HP-bar height per monster) in the profile, so the
        next session starts with it. Saved only when a value is new or moved noticeably."""
        eng = getattr(self.main, "engine", None)
        if eng is None or not hasattr(eng, "scale_meter"):
            return
        est, n = eng.scale_meter.estimate
        c = self.cfg
        if est is not None and n >= 5 and getattr(self, "_scale_checked", None) is not eng:
            self._scale_checked = eng                # once per capture session: evidence that it is measured
            log.info("map scale check: measured %.2f screen px per minimap px this session (%d walks); saved %.2f "
                     "(%d walks)", est, n, c.screen_px_per_minimap_px, c.scale_samples)
        base = getattr(self, "_scale_base", None)
        if base is None or base[0] is not eng:                  # value saved before this capture session
            base = self._scale_base = (eng, c.screen_px_per_minimap_px, c.scale_samples)
        if est is not None and n >= 5 and n != getattr(self, "_scale_saved_n", None) and (n % 5 == 0 or base[2] == 0):
            # live 12:14: 5 new walks REPLACED a value from 17 walks. Combine them, weighted by walks.
            _, v0, n0 = base
            merged = round((v0 * n0 + est * n) / (n0 + n), 2) if n0 else est
            self._scale_saved_n = n
            if merged != c.screen_px_per_minimap_px or n0 + n != c.scale_samples:
                self.cfg = replace(c, screen_px_per_minimap_px=merged, scale_samples=n0 + n)
                try:
                    self._save_cfg(self.cfg)
                    log.info("map scale measured: %.2f screen px per minimap px (%d walks: %d before + %d this "
                             "session at %.2f) - saved", merged, n0 + n, n0, n, est)
                except (OSError, ValueError) as e:
                    log.warning("map scale not saved: %s", e)
        learned = eng.bar_learner.learned()
        seen = getattr(self, "_bars_logged", None)
        if seen is None or seen[0] is not eng:
            seen = self._bars_logged = (eng, set())
        for name, (off, cnt) in learned.items():
            if name not in seen[1]:
                seen[1].add(name)
                log.info("HP-bar height check: %s %d px measured this session (%d pairs)", name, off, cnt)
        prof = self.main.profile
        mons, changed = [], []
        for m in prof.monsters:
            v = learned.get(m.group or m.name)                # grouped poses are detected under the group name
            if v is not None and (m.bar_offset is None or abs(m.bar_offset - v[0]) > 3):
                m = replace(m, bar_offset=v[0]); changed.append(f"{m.name} {v[0]} px ({v[1]} pairs)")
            mons.append(m)
        if changed and prof.name == eng.profile.name:
            self.main.profile = replace(prof, monsters=tuple(mons))
            try:
                self.main.store.save_profile(self.main.profile)
                log.info("HP-bar height learned: %s - saved", ", ".join(changed))
            except (OSError, ValueError) as e:
                log.warning("HP-bar heights not saved: %s", e)

    def setup_text(self):
        """Per-map checklist: monsters calibrated, HP-bar heights, map scale, edges."""
        prof, c = self.main.profile, self.cfg
        eng = getattr(self.main, "engine", None)
        learned = eng.bar_learner.learned() if eng is not None and hasattr(eng, "bar_learner") else {}
        mons = []
        for m in prof.monsters:
            has = prof.template(f"monster_{m.name}_left") is not None or prof.template(f"monster_{m.name}_right") is not None
            key = m.group or m.name
            bar = (f"bar {m.bar_offset}" if m.bar_offset is not None else
                   f"bar {learned[key][0]} (learning)" if key in learned else "bar ? (learns while fighting)")
            mons.append(f"{m.name} {'OK' if has else 'NO TEMPLATE'}, {bar}")
        est, n = eng.scale_meter.estimate if eng is not None and hasattr(eng, "scale_meter") else (None, 0)
        scale = (f"map scale {c.screen_px_per_minimap_px:.1f} (measured, {c.scale_samples} walks)" if c.scale_samples >= 5
                 else f"map scale NOT measured yet ({n} walks so far; walk ~20 minimap px) - using {c.screen_px_per_minimap_px:.1f}")
        edges = "edges OK" if c.left_bound is not None and c.right_bound is not None else "edges NOT set"
        return ("monsters: " + ("; ".join(mons) if mons else "NONE - calibrate this map's monsters") +
                f"\n{scale}\n{edges}")

    def refresh(self):
        self.check_lie_detector()              # first: a Lie Detector stops everything else
        self.check_map()                       # then: still on the map this profile belongs to?
        self._safety_hb = self.clock()         # both safety checks have run (read by the farm loop: SAFETY_STALE_S)
        self.learn_map_values()
        self.labels["Map setup"].setText(self.setup_text())
        self._show_bounds()                    # live: where you are relative to the edges
        if self._note:
            note, self._note = self._note, None
            QApplication.beep(); self.labels["Stopped"].setText(note)
            log.warning("farm: %s", note)
        if self.loop is None:
            return
        s = self.loop.snapshot()
        if self.guard is not None and s.running and not self.guard.alive():     # no guard, no input
            msg = "KEY-RELEASE GUARD LOST - bot STOPPED, all keys released. Press Start to continue."
            self.stop_farm(msg); self._note = msg
            s = self.loop.snapshot()
        pin = self._pin                                     # F2: the input mode's game window was closed (or replaced)
        if pin is not None and s.running and (pin[0].hwnd != pin[1] or not pin[0].api.exists(pin[1])):
            msg = "game window closed - bot STOPPED, all keys released. Open the game, then press Start to continue."
            self.stop_farm(msg); self._note = msg
            s = self.loop.snapshot()
        if self.recorder.active:
            if s.running and self.recording_consent():           # consent withdrawn mid-run: the recording ends
                w = self.main.worker; r = w.latest() if w is not None else None
                if r is not None:
                    try:
                        self.recorder.feed(r.image, r.obs, s)
                    except OSError as e:
                        log.warning("farm recorder stopped: %s", e); self.recorder.stop()
            else:
                self.recorder.stop()
        if not s.running and self.estop._poller is not None:
            self.estop.stop_hotkey(); self.main.profile_box.setEnabled(True); self.main.calib_btn.setEnabled(True)
        if not s.running and s.mode == "smart_patrol_dry":  # the no-key run stopped by itself (it has no F12 poller)
            self.main.profile_box.setEnabled(True); self.main.calib_btn.setEnabled(True)
        self.labels["State"].setText(f"{s.state}  ({s.mode}, {'running' if s.running else 'stopped'})")
        self.labels["State"].setStyleSheet(f"font-weight: bold; color: {STATE_COL.get(s.state, '#555')};")
        self.labels["Reason / pause"].setText(s.reason)
        self.labels["Target"].setText(s.target)
        att = s.attempted                                   # F3: in front again, keys held until the map check (m4)
        if (pin is not None and s.running and self._refocus is not None and "not in front" in att
                and pin[0].api.is_foreground(pin[1])):
            att = "nothing sent: waiting for the map check after a focus pause"
        self.labels["Attempted input"].setText(att)
        self.labels["Attacks"].setText(f"bursts sent {s.attacks} | on current target {s.target_bursts} | turn taps "
                                       f"{s.turns}" if s.mode == "attack" else "- (attacks only in Gate C mode)")
        self.labels["Pulses"].setText(f"walks started {s.pulses} | movement confirmed {s.confirmed} | "
                                      f"no-movement periods in a row {s.unconfirmed_streak}")
        lat = list(s.latency_ms)
        self.labels["Input latency"].setText(f"observation -> key-down: median {statistics.median(lat):.0f} ms, max "
                                             f"{max(lat):.0f} ms ({len(lat)} pulses)" if lat else "-")
        if s.stopped_reason and not s.running:
            self.labels["Stopped"].setText(s.stopped_reason)
