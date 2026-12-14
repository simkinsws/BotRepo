"""Phase 2 farming panel (Gate A/B): dry run and movement-only. Attacks are not available in this build.

Movement-only needs an explicit user action every time: capture running on the real game window, the "I am watching"
box ticked, and a confirmation dialog. F12 (global) or the button latches the emergency stop.

F-13 slice 1 (2026-12-07): Smart Patrol is the ONE customer mode (settings_model.CUSTOMER_MODES); "smart_patrol_dry"
(development / lab) runs msbot.smart_patrol.app_run.SmartPatrolRun, which sends no key.
F-13 completion (2026-12-07; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md, package C):
"smart_patrol" runs Smart Patrol WITH GAME INPUT (the validated lab configuration, msbot.smart_patrol.app_config)
through this start chain, each refusal shown and nothing built after it: mode -> worker -> settings -> unknown map
(Smart Patrol: its own identity below) -> start map check -> window source -> lab verification pre-check
(msbot.farm.lab_verification.verify, in EVERY configuration) -> S1 (input_blocked; development only: in release S1
opens only while the verification is active) -> watching -> E-stop latch -> map identity (sp_identity: the verified
live title, else the map the window was opened for, else the reviewed pack link; any catalog map with geometry) ->
app_config.resolve (its refusal shown) -> evidence room -> readiness (0.1.3 C1, msbot.readiness: the first blocking
item and its Setup step) -> key-release guard (the session keys + guard_keys) -> the
confirmation naming every capability -> guard alive / window unchanged -> lab_verification.begin -> S1 again,
unchanged, in EVERY configuration (a refusal at begin or here: verification ended, guard disarmed, nothing else built)
-> InputEngine (exactly the Walk path's: _input_engine) -> pin -> F12 -> R-B8 built and loaded for the run -> engine
monster search off -> SmartPatrolRun.start. Stop order (stop_farm, every stop path): run (keys released) -> guard
disarmed -> lab verification ended -> F12 stopped -> R-B8 stopped -> monster search restored.
0.1.3-perf1 S1 (user decision D-4; on in the React application only, PREPARE_RB8): the run's R-B8 is prepared off the UI
thread (msbot.ui.rb8_prepare) and handed to the R-B8 step when it matches; a Start while it is still being prepared
waits BEFORE every gate above (no UI block; Stop / F12 end the wait), then runs the whole chain, unchanged.
M3 (C-7 security review, 2026-12-10): in the React shell, every start - the deferred one after that wait included - first
asks the shell's start veto (start_blocked: the account, an update install, a keys scan in progress, a calibration /
Monster Wizard screen) and asks it again after each confirmation; a refusal is shown and nothing is built or sent."""
import logging
import statistics
import threading
import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox)

from .. import character_keys as CK
from .. import client as game_client
from ..branding import PRODUCT_NAME
from .. import notify
from .. import run_notices as RN
from ..perception.verification import THRESHOLD as LD_THRESHOLD, find_lie_detector

from ..capture import WindowSource
from ..farm import lab_verification
from ..farm.config import KEY_NAMES, load_farm, save_farm
from ..farm.input import (ESTOP_VK, SCAN, EmergencyStop, InputEngine, Win32Keyboard, authorized_foreground,
                          claim_free, input_blocked_reason, live_texts, push_text, release_note)
from ..farm.loop import FarmLoop
from ..farm.recorder import FarmRecorder
from ..farm.release_guard import ReleaseGuard

log = logging.getLogger("msbot.ui")
STATE_COL = {"APPROACH": "#0050c0", "ATTACK": "#c00000", "WAIT": "#555", "PAUSED": "#b35900", "-": "#555"}
GUARD_LOG_MAX = 256_000         # bytes of the key-release guard's own log before it is rotated (one older file kept)
LD_WATCH_S = 0.45               # D2: the panel's Lie Detector check, one attempt per this period (it was 0.5 s on the UI
                                # thread, plus up to one poll; the run still acts on a hit within the same deadline)
LD_MSG = "LIE DETECTOR on screen - bot STOPPED. Pass it yourself in the game, then start again."
LD_JOIN_S = 0.2                 # D2 review m2: where the panel lets go of a watch, it waits at most this long for an
                                # attempt in flight (one match takes ~30-60 ms), so a detection it makes is not lost


class LieDetectorWatch:
    """D2 (user-approved 2026-12-08 on condition that every safety guarantee, independent safeguard, detection
    coverage and response deadline is preserved): the farm panel's OWN Lie Detector check, unchanged in what it checks
    (the capture's newest frame, find_lie_detector, LD_THRESHOLD), moved off the UI thread to its own thread
    ("lie-detector-watch"), one per running loop. The run's own check is untouched: both stay independent.
    - One attempt every LD_WATCH_S (no frame counts as an attempt, as before). An exception is NOT an attempt.
    - A hit is stored for the UI first (take(): the alarm, push and stop order, once), then stop_now(LD_MSG) stops the
      run AT ONCE from this thread when the run allows it (a Smart Patrol run: any thread, as the lab verifier does).
    - One detection per watch (review m1): the watch ends at its first hit, so one Lie Detector gets one alarm.
    - beat(): the last finished attempt (or the start) + LD_WATCH_S. FarmPanel.refresh caps the loop's safety
      heartbeat with it, so a stuck or dead watch stops the run through the UNCHANGED SAFETY_STALE_S rule.
    - stop(wait_s): an event; with wait_s, it also waits (bounded) for an attempt in flight, so its hit can be taken
      (review m2). The thread ends after its current attempt."""

    def __init__(self, owner, frame, clock, stop_now=None, period=LD_WATCH_S):
        self.owner, self.frame, self.clock, self.stop_now, self.period = owner, frame, clock, stop_now, period
        self._ev = threading.Event(); self._lock = threading.Lock()
        self._hit = None; self.attempts = 0; self.errors = 0; self._err_logged = -1e9
        self._done = None; self._t0 = None; self._thread = None

    def start(self):
        self._t0 = self.clock()
        self._thread = threading.Thread(target=self._run, name="lie-detector-watch", daemon=True)
        self._thread.start()
        return self

    def stop(self, wait_s=0.0):
        self._ev.set()
        th = self._thread
        if wait_s > 0 and th is not None and th is not threading.current_thread():
            th.join(wait_s)

    @property
    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def beat(self):
        """The time up to which the panel's check is covered: the last finished attempt (or the start) + period."""
        with self._lock:
            t = self._done if self._done is not None else self._t0
        return t + self.period

    def take(self):
        """(image, score, loc) of a detection, ONCE; else None."""
        with self._lock:
            hit, self._hit = self._hit, None
        return hit

    def _run(self):
        while not self._ev.is_set():
            t = time.monotonic()
            try:
                self._attempt()
            except Exception:                           # not an attempt: the heartbeat ages (fail-closed)
                self.errors += 1
                if t - self._err_logged >= 5.0:
                    self._err_logged = t; log.exception("Lie Detector check failed")
            self._ev.wait(max(0.0, self.period - (time.monotonic() - t)))

    def _attempt(self):
        image = self.frame()
        hit = None
        if image is not None:
            score, loc = find_lie_detector(image)        # the module's name (tests replace it), as the UI check did
            if score >= LD_THRESHOLD:
                hit = (image, score, loc)
        with self._lock:
            self.attempts += 1; self._done = self.clock()
            if hit is not None and self._hit is None:
                self._hit = hit
        if hit is not None and not self._ev.is_set():
            self._ev.set()                              # one detection, then this watch ends (review m1)
            if self.stop_now is not None:
                self.stop_now(LD_MSG)                   # one stop, at once


def guard_keys(cfg):
    """Every key the farm loop can press with this configuration, read from the configuration itself (no second list
    to drift): what the key-release guard sends key-UP for if the application dies while a key is down."""
    names = {getattr(cfg, f) for f in vars(cfg) if f.startswith("key_") or f.endswith("_key")}
    return sorted(k for k in names if k in SCAN)


# Review M-1 (2026-12-07): ONE process-wide latch of an unrecoverable native fault. AGENTS.md: a fault inside native
# code is NEVER treated as safe to continue (the lab session tool exits with code 5). It is set the moment the
# application sees one: the Smart Patrol run's own native-fault stop (app_run.NATIVE_FAULT_STOP), the run's R-B8 (built,
# loaded or running: Diagnostics.fatal / on_fatal), or the display R-B8 (MainWindow._sync_rb8). Nothing clears it within
# the process: every later input Start (all input modes) and every R-B8 (re)start is refused; restart the application.
_native_lock = threading.Lock()
_native_fault = None


def latch_native_fault(reason):
    """Latch the process-wide native fault (any thread). True for the first call only."""
    global _native_fault
    with _native_lock:
        if _native_fault is not None:
            return False
        _native_fault = str(reason or "native fault")
    log.critical("NATIVE FAULT latched for this process (%s): no game input and no R-B8 until the application is "
                 "restarted", _native_fault)
    return True


def native_fault():
    """The reason of the latched native fault, or None."""
    with _native_lock:
        return _native_fault


class _NotStarted(Exception):
    """A refusal inside the Smart Patrol start after the guard was armed; why = the text shown (None: nothing)."""

    def __init__(self, why):
        super().__init__(why); self.why = why


def native_fault_refusal(reason):
    return (f"An unrecoverable fault happened inside the native recognition code ({reason}). Game input and R-B8 "
            f"monster recognition stay off: restart the application. No input is sent.")


# 0.1.3-perf1 S1 (user decision D-4, 2026-12-08): the next Smart Patrol input run's R-B8 Diagnostics is prepared OFF the
# UI thread (msbot.ui.rb8_prepare), once per process; the production React application (msbot.modern_app.main) turns
# it on. Off (tests, every other host): the start chain loads R-B8 inline on the UI thread, exactly as before.
PREPARE_RB8 = False
RB8_PREPARING = "Preparing recognition ..."
RB8_NOT_STARTED = "Smart Patrol was not started"  # + why: the Start's wait ended without a start (Stop, F12, ...)
RB8_POLL_MS = 100                               # the Start's wait for the preparation polls on the UI thread
RB8_CLOSE_WAIT_S = 2.0                          # L-1: the window's close waits at most this long for a running one
PUSH_CLOSE_WAIT_S = 5.0                         # the close waits at most this long for the stop's phone push in flight
# INV-65 (review m6): an input run whose F12 watch thread is no longer alive is stopped (refresh: the guard-lost path)
F12_WATCH_LOST = "F12 EMERGENCY STOP WATCH LOST - bot STOPPED, all keys released. Press Start to continue."
_rb8_prep, _rb8_prep_lock = None, threading.Lock()


def rb8_preparation():
    """The process-wide R-B8 preparation (one prepared instance for every window of this process; a window that
    closed closed it - a later window gets a new one)."""
    global _rb8_prep
    from .rb8_prepare import Preparation
    with _rb8_prep_lock:
        if _rb8_prep is None or _rb8_prep.closed:
            _rb8_prep = Preparation(on_fault=latch_native_fault)
        return _rb8_prep


from ..confirmations import RequestBroker
from .. import release
from .. import diagnostics
from ..settings_model import INPUT_MODES, NO_KEY_MODES, SettingsModel, mode_allowed
SP_INPUT = "smart_patrol"                       # the Smart Patrol run WITH game input (app_run.INPUT_MODE)
from . import prompts as P
from .settings_binding import bind
from .shell.status_view import SP_CLASSIC as SP_CLASSIC_TEXT     # pure module (no widgets): one copy of the text
from .shell.status_view import NOT_IN_FRONT     # v0.1.7: the focus-pause reasons (the periodic status: "paused")

class FarmPanel(QGroupBox):
    def __init__(self, main):
        super().__init__("Farming")
        self.main = main
        self.estop = EmergencyStop(); self.estop.on_trigger(self._on_estop)
        self.loop = None; self._note = None
        self.starting = 0                               # D1: > 0 while start_farm runs (the capture keeps its full rate)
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
        self.start_blocked = None                       # M3: () -> reason or None, the React shell's start veto (None:
        #                                                 no shell - the developer window, tools: no extra check)
        self.recorder = FarmRecorder(self.main.store.root / "farm_runs")   # evidence for live tests
        self.clock = time.monotonic                                  # replaceable in tests
        self._ld_alerted = None
        self._ld_watch = None                           # D2: the panel's Lie Detector check of the running loop
        self.alarm, self.push = notify.alarm, notify.push            # replaceable in tests
        # V1 foreground safety (2026-12-07): the input mode's pinned (source, window handle) (F1 / F2), and the time of
        # the last focus pause still waiting for a fresh map confirmation (F3; time.monotonic, any thread)
        self._pin = None; self._refocus = None; self._map_frame_t = None; self._focus_lock = threading.Lock()
        self._refocus_first = None          # (pause, id of the first frame seen stamped after it): never confirms (m2)
        self._ro_note = None                # the read-only Practice note shown in this session (once, MINOR 2)
        # F-13 completion: the Smart Patrol input run. lab: the lab verification (msbot.farm.lab_verification: verify /
        # begin / end); rb8_factory(native) -> the run's R-B8 Diagnostics; sp_run_factory: the run class - all three
        # replaceable in tests. _sp: the running input run's resources {run, rb8, search, lost} (UI thread; "lost" and
        # "run" are also read / written by the verifier thread's on_lost), None when no input run is up.
        self.lab = lab_verification
        self.rb8_factory = self._new_rb8
        self.sp_run_factory = None
        self._sp = None
        self.rb8_prep = rb8_preparation() if PREPARE_RB8 else None    # S1; None: the inline load, as before
        self._rb8_wait = None                           # S1: the Start's wait for the preparation (a QTimer)
        self._closing = False                           # S1 L-1: the window is closing (shutdown): nothing prepared
        self._push_lock = threading.Lock()              # one phone push per Smart Patrol run (_sp_push)
        self._stop_pushes = []                          # phone pushes still being sent (wait_push at the window's close)
        self._pushes_lock = threading.Lock()            # guards _stop_pushes only (UI, run and loop threads add to it)
        self._note_pushed = None                        # stuck-key review MINOR-3: the loop whose pending-key note
        #                                                 was pushed (once per stop; under _push_lock)
        self.delivery = RN.Delivery()                   # v0.1.7: the last phone notification's kind, time and result
        self.session_stats = None                       # v0.1.7: () -> the Dashboard's session figures or None (the
        #                                                 React shell sets it; run_notices.dashboard_figures)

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
        if self.rb8_prep is not None:                   # S1: after the window's own set-up, never during it
            QTimer.singleShot(0, self, self.prepare_rb8)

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
        token = self.delivery.begin(RN.TEST)
        ok, detail = self.push(t, f"{PRODUCT_NAME} test", "Test alert - phone alerts work.", priority="default", wait=True)
        self.delivery.done(token, ok, detail)
        (P.info if ok else P.warning)(
            "Phone alerts", "Test sent: ntfy.sh accepted it. Check that your phone shows it." if ok
            else f"Sending failed: {detail}", self)

    def check_lie_detector(self):
        """While the farm loop runs: is the Lie Detector window on screen? The panel's own check runs on its own thread
        (LieDetectorWatch, D2), one per running loop; here, on the UI thread, its detection gets the alarm, the push and
        the stop order, once. A Smart Patrol run also checks it itself and may stop first: that stop gets this alarm and
        push too, once (F-13 review M1)."""
        loop = self.loop
        running = loop is not None and loop.snapshot().running
        watch = self._ld_watch
        if watch is not None and (not running or watch.owner is not loop):
            self._ld_watch = None; watch.stop(LD_JOIN_S)    # an attempt in flight finishes first (review m2)
        hit = watch.take() if watch is not None else None   # after `running`: a hit stored before the watch's own
        if hit is not None:                                  # stop of the run is seen here
            self.on_lie_detector(*hit)
            return True
        if loop is None:
            return False
        if not running:
            image = self._run_lie_detector()
            if image is None:
                return False
            self.on_lie_detector(image, None, None)
            return True
        if self._ld_watch is None:
            from ..smart_patrol.app_run import SmartPatrolRun
            self._ld_watch = LieDetectorWatch(loop, self._ld_frame, lambda: self.clock(),
                                              stop_now=loop.stop if isinstance(loop, SmartPatrolRun) else None).start()
        return False

    def _ld_frame(self):
        """The capture's newest frame (the watch's thread; the worker's own lock), or None."""
        w = self.main.worker; r = w.latest() if w is not None else None
        return None if r is None else r.image

    def _safety_beat(self):
        """The safety heartbeat (SAFETY_STALE_S, read by the loop): now, capped by the panel's Lie Detector check while it
        watches a loop (D2: a stuck or dead check makes it stale, as a stuck UI thread did)."""
        now = self.clock()
        w = self._ld_watch
        return now if w is None else min(now, w.beat())

    def _run_lie_detector(self):
        """The frame on which a Smart Patrol run's OWN Lie Detector check stopped it (SmartPatrolRun.take_lie_detector),
        taken once; None for a FarmLoop (it has no check of its own) or when there is none."""
        from ..smart_patrol.app_run import SmartPatrolRun
        return self.loop.take_lie_detector() if isinstance(self.loop, SmartPatrolRun) else None

    def on_lie_detector(self, image, score, loc):
        """score / loc: the panel's own detection; None when a Smart Patrol run's own check stopped it first."""
        msg = LD_MSG
        mine = self._claim_note()                                  # this alert carries the stop's pending-key note
        self.stop_farm(msg)                                        # releases every key at once
        self._run_lie_detector()                                   # the run may ALSO have stopped for it: one alert
        self._note = msg
        log.warning("Lie Detector window detected (%s) - farm stopped, alerting",
                    "by the Smart Patrol run's own check" if score is None else f"score {score:.3f} at {loc}")
        self.alarm()
        t = self.settings_model.alert_topic.strip()
        if t:
            self._track_push(self.push(t, "MapleStory: Lie Detector!",
                                       self._with_note("Lie Detector on screen - bot stopped. Pass it by hand now.",
                                                       mine), on_done=self._on_done(RN.LIE_DETECTOR)))
        else:
            log.warning("no phone alert channel set - only the PC alarm sounded")
            self.delivery.failed(RN.LIE_DETECTOR, RN.NO_CHANNEL)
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
        """('ok' | 'wrong' | 'unseen' | 'off', shown pack or None). F-13 completion: for the Smart Patrol input mode
        (running, or chosen while nothing runs) the generic Smart Patrol identity instead (_sp_map_status; shown: an
        object with id / name)."""
        if self._sp_guarded():
            st, _, shown = self._sp_map_status()
            return st, shown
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
        sp = self.loop.snapshot().mode == SP_INPUT        # F-13 completion: its own generic identity, not the pack
        if not sp and maplib.is_unknown(self.expected_map()) and self.loop.snapshot().mode not in NO_KEY_MODES:
            self.stop_farm(self.UNKNOWN_NOTE); self._note = self.UNKNOWN_NOTE      # defensive: never input here
            return "wrong"
        if sp:
            st, mid, shown = self._sp_map_status()
        else:
            st, shown = self.map_status(r.image)
        if st == "wrong" and sp:
            self._sp_wrong_map(r.image, "wrong", mid, shown)
        elif st == "wrong":
            self.on_wrong_map(r.image, shown)
        elif st == "unseen" and self._lab_read_only():
            self._read_only_note()                        # lab / Cosmic Dry run: warn only, no input is ever sent
        elif st == "unseen":
            since = getattr(self, "_map_unseen_since", None)
            if since is None:
                self._map_unseen_since = now
            elif now - since >= self.MAP_UNSEEN_STOP_S and sp:
                self._sp_wrong_map(r.image, "unseen", mid, None)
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

    def on_wrong_map(self, image, shown, texts=None):
        """texts: (message, push) given by the caller (the Smart Patrol identity, _sp_wrong_map), else the pack's."""
        exp = self.expected_map()
        from .. import maplib
        if texts is not None:
            msg, push = texts
        elif maplib.is_unknown(exp) and shown is not None:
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
        mine = self._claim_note()                         # this alert carries the stop's pending-key note
        self.stop_farm(msg)
        self._note = msg; self._map_unseen_since = None
        log.warning("map guard: %s", msg)
        self.alarm()
        t = self.settings_model.alert_topic.strip()
        if t:
            self._track_push(self.push(t, "MapleStory: wrong map", self._with_note(push, mine),
                                       on_done=self._on_done(RN.WRONG_MAP)))
        else:
            self.delivery.failed(RN.WRONG_MAP, RN.NO_CHANNEL)

    def start_check_map(self):
        """Before START FARM: None = OK (or no guard), else the reason to refuse."""
        w = self.main.worker; r = w.latest() if w is not None else None
        if r is None or r.image is None:
            return None
        if self.settings_model.mode == SP_INPUT:          # F-13 completion: the generic Smart Patrol identity
            st, mid, shown = self._sp_map_status()
            if st == "wrong":
                return (f"The game shows {shown.name}, but this bot is set up for {self._map_label(mid)}.\n\nUse Change "
                        f"map and choose {shown.name}, or go to {self._map_label(mid)} in the game first.")
            if st == "unseen":
                return (f"The bot cannot confirm the map: the minimap title of {self._map_label(mid)} is not visible."
                        f"\n\nOpen the minimap in the game (M) so its title shows, then start again.")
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

    def window_cfg(self):
        """This window's farm values (the map's settings + the session's range, tolerance and attack key), not
        validated: the base the Start, the window save and the Keyboard Mapping save's check build on (K-4)."""
        s = self.settings_model
        return replace(self.cfg, attack_range_px=s.attack_range_px, platform_tol_px=s.platform_tol_px,
                       key_attack=s.attack_key)

    def _current_cfg(self, fallback=False):
        """K-4 (Keyboard Mapping, D-2): window_cfg() with the character's three role keys while a keys file is in
        force (msbot.character_keys), validated. An unreadable keys file raises CharacterKeysError (a ValueError) with
        the user text only (the parser's detail goes to the log) - every Start refuses; fallback=True (the window save
        only) keeps this window's values instead, so an edge save never fails on it."""
        cfg = self.window_cfg()
        try:
            roles = CK.roles(self.main.store)
        except CK.CharacterKeysError as e:
            if fallback:
                log.warning("character keys unreadable (%s): the window save keeps this window's key values", e)
                return cfg.validate()
            log.error("character keys unreadable (%s): nothing starts", e)
            raise CK.CharacterKeysError(CK.USER_TEXT) from None
        return (cfg if roles is None else CK.apply(cfg, roles)).validate()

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
            self.cfg = self._current_cfg(fallback=True); self._save_cfg(self.cfg)
        except (ValueError, OSError) as e:
            self.warn(str(e)); return False
        self._saved_bounds = self._bounds_key(self.cfg); self._show_bounds()
        return True

    def start_farm(self):
        """D1 (user-approved 2026-12-08): the capture's existing full rate is restored BEFORE the first check (and one
        frame grabbed at that rate is awaited, bounded), and kept while the start runs; afterwards the running loop keeps
        it (MainWindow._frames_busy). Every gate below is unchanged (_start_farm). `starting` counts, so a start run
        inside another start's confirmation never ends the outer one's full rate (review m4)."""
        self.starting += 1
        try:
            full = getattr(self.main, "full_rate_now", None)
            if callable(full):
                full()
            return self._start_farm()
        finally:
            self.starting -= 1

    def _vetoed(self):
        """M3 (C-7 security review): why the React shell refuses a farm start now (start_blocked = its farm_blocked():
        the account, an update install, the keys file dialog, a calibration / Monster Wizard screen), or None. Asked
        where the start actually begins: the top of the chain - which the deferred S1 start after the R-B8 wait also
        enters - and after each confirmation (the question runs in a nested event loop). It only refuses. Fails
        closed. The reason is returned as text (review S-n2: warn() shows it, whatever the provider returned)."""
        if self.start_blocked is None:
            return None
        try:
            why = self.start_blocked()
            return str(why) if why else None
        except Exception:
            log.exception("START FARM refused: the start check failed")
            return "the start check failed"

    def _start_farm(self):
        why = self._vetoed()                             # M3: before anything is stopped, checked or built
        if why:
            log.warning("START FARM refused: %s", why); self.warn(why); return
        watch, self._ld_watch = self._ld_watch, None     # D2: the panel's check of the previous loop ends here; a
        if watch is not None:                            # detection it made and the UI has not acted on yet: alert,
            watch.stop(LD_JOIN_S)                        # no start (as the synchronous check never let one through)
            hit = watch.take()
            if hit is not None:
                self.on_lie_detector(*hit); return
        if self.loop is not None:                        # never two loops (bug seen live: both sent pulses)
            self.loop.stop("restarted")
            image = self._run_lie_detector()
            if image is not None:                        # a run's own Lie Detector stop not yet alerted: alert, no start
                self.on_lie_detector(image, None, None); return
            self.loop = None
        self._disarm_guard()                             # the previous loop has released its keys
        if self._sp is not None:                         # a previous Smart Patrol input run: the rest of its stop order
            self.stop_farm("restarted")
        mode = self.settings_model.mode
        if self._rb8_waiting(mode):                      # S1: the run's R-B8 is still being prepared: nothing checked
            return                                       # or built yet; start_farm runs again, from the top, when ready
        if not mode_allowed(mode):                       # F-13: release offers Smart Patrol only (fail closed)
            log.warning("START FARM refused: mode %r is not available in this configuration", mode)
            self.warn("This mode is not available in this version."); return
        fault = native_fault()
        if fault is not None and mode in INPUT_MODES:   # M-1: never input again in this process after a native fault
            log.error("START FARM refused: native fault latched (%s)", fault)
            self.warn(native_fault_refusal(fault)); return
        w = self.main.worker
        if w is None or not w.running:
            self.warn("Press START (capture) first."); return
        try:
            self.cfg = self._current_cfg()
        except ValueError as e:
            self.warn(str(e)); return
        from .. import maplib
        if maplib.is_unknown(self.expected_map()) and mode not in NO_KEY_MODES and mode != SP_INPUT:
            # Phase 3: unknown maps are Practice only, no input (release: no Practice to offer, D6). F-13 completion:
            # Smart Patrol's map is its own generic identity (sp_identity: a catalog map with geometry, confirmed by
            # the registration start gate), not the map-library pack: it is checked below.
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
            if mode == SP_INPUT:                            # F-13 completion: the lab verification, new access (V0-V4)
                why = self._lab_precheck(hwnd_gate)
                if why:
                    log.warning("START FARM refused (lab verification): %s", why); self.warn(why); return
            # S1. Release Smart Patrol: S1 opens only while the lab verification is active, so there it runs only after
            # lab_verification.begin (_start_smart_patrol) and the pre-check above is the early environment check.
            if not (mode == SP_INPUT and release.is_release()):
                blocked = self.input_blocked(hwnd_gate)
                if blocked:
                    self.warn(blocked); return
            if not self.settings_model.watching:
                self.warn("Tick 'I am watching the game' first."); return
            if self.estop.latched:
                self.warn(f"Emergency stop is latched ({self.estop.reason}). Reset it first."); return
            if mode == SP_INPUT:
                self._start_smart_patrol(w, src, hwnd_gate); return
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
            why = self._vetoed()                                      # M3: e.g. the account changed meanwhile
            if why:
                log.warning("START FARM refused: %s", why); self._disarm_guard(); self.warn(why); return
            hwnd0 = hwnd_gate
            try:
                engine = self._input_engine(src, hwnd0)
            except RuntimeError as e:
                self._disarm_guard(); self.warn(str(e)); return
            self._pin = (src, hwnd0)
            self.estop.start_hotkey(ESTOP_VK)            # S4: always F12 (never a setting)
        if mode == "smart_patrol_dry":                   # F-13: the internal no-key Smart Patrol run (never a FarmLoop)
            self.loop = self._smart_patrol_run()
            if self.loop is not None:
                self.main.profile_box.setEnabled(False); self.main.calib_btn.setEnabled(False)
            return
        self.loop = FarmLoop(self._obs if engine is None else self._loop_obs, self.cfg, engine=engine, estop=self.estop,
                             notify=self._notify, safety_age=self._safety_age)
        self.loop.start(mode)
        if mode in ("movement_only", "attack") and self.recording_consent() and self.recording_room():
            try:                                                    # release: only with consent and room to store it
                self.recorder.start()
            except OSError as e:
                log.warning("farm recorder not started: %s", e)
        self.main.profile_box.setEnabled(False); self.main.calib_btn.setEnabled(False)

    def _input_engine(self, src, hwnd0):
        """The input mode's InputEngine for the pinned window hwnd0 (the Walk path's, shared by Smart Patrol unchanged).
        RuntimeError when the keyboard cannot be built."""
        size0 = game_client.measured()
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
        from ..farm.input import PinnedGame      # stuck-key Part A: the pinned window + the game's PID, recorded now
        return InputEngine(Win32Keyboard(authorize=pinned), fg, self.estop, game=PinnedGame(hwnd0))

    def _safety_age(self):
        """Seconds since refresh() last ran the Lie Detector and map checks, or None (the input loop's heartbeat)."""
        return None if getattr(self, "_safety_hb", None) is None else self.clock() - self._safety_hb

    # ---- Smart Patrol (F-13 slice 1 + completion; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md)
    SP_NO_MAP = "Smart Patrol has no map data for this map yet. No input is sent."
    SP_CLASSIC = SP_CLASSIC_TEXT                       # a client identified as Classic (status_view: its own tile)

    def _sp_catalog(self):
        """The geometry catalog Smart Patrol reads: the window's own (lab), else one opened once here."""
        cat = getattr(getattr(self.main, "geometry", None), "catalog", None)
        if cat is None:
            cat = getattr(self, "_sp_cat", None)
            if cat is None:
                from .. import geometry_catalog as GC
                cat = self._sp_cat = GC.Catalog(GC.ROOT)
        return cat

    def _sp_chosen(self):
        """The map the window was opened for: main.map_id (the catalog id), else the reviewed pack link
        (geometry_catalog/pack_links.json) of the open map-library pack for the Cosmic client (lab launcher or an
        identified Cosmic client; Classic has no links, D8). None when there is none."""
        mid = getattr(self.main, "map_id", None)
        if not mid:
            from .. import maplib
            pack = self.expected_map()
            if pack is not None and not maplib.is_unknown(pack) and (maplib.lab_mode() or game_client.is_cosmic()):
                from .. import geometry_catalog as GC
                mid = GC.pack_links(GC.ROOT).get(pack.id, {}).get("cosmic")
        return str(mid) if mid else None

    def sp_identity(self, expect=None):
        """F-13 completion, Smart Patrol's GENERIC map identity (user: "Reuse the generic map infrastructure"):
        (status, map id, shown map id). In order of preference: the VERIFIED live title identity (MainWindow.live_map:
        title_check over geometry_catalog.recognition_titles for the Cosmic client, every configuration); else the map
        the window was opened for / the pack link (_sp_chosen); `expect` (a running run's map id) replaces the latter.
          'ok'     - the title is verified and agrees (or nothing else was chosen): id = the verified map;
          'wrong'  - the title is verified and names ANOTHER map: id = the chosen / expected map, shown = the other;
          'unseen' - not verified, and the chosen map HAS a recognition title (the existing unseen rule applies);
          'off'    - not verified, and the chosen map has no title the check could see: only the registration start
                     gate (and the run's own registration map guard) can confirm it;
          'none'   - no identity at all.
        Whether the map has geometry is smart_patrol_map's question. Read-only; never a key."""
        chosen = expect or self._sp_chosen()
        fn = getattr(self.main, "live_map", None)
        live = fn() if callable(fn) else None
        if live is not None and live[1]:
            if chosen and str(live[1]) != chosen:
                return "wrong", chosen, str(live[1])
            return "ok", str(live[1]), None
        if not chosen:
            return "none", None, None
        if live is not None and chosen in live[2]:
            return "unseen", chosen, None
        return "off", chosen, None

    def smart_patrol_map(self):
        """(catalog map id, None) when Smart Patrol has geometry for the identified map (sp_identity: the verified live
        title, else main.map_id, else the pack link), else (None, SP_NO_MAP) (D1: refused, never a silent FarmLoop
        fallback). Any catalog map WITH geometry is accepted: the registration start gate confirms it before any key.
        0.1.3 review round 2, finding 6: a client IDENTIFIED as Classic (msbot.client: the user's Settings choice, or
        measured by the window size) has no Smart Patrol map outside the lab: (None, SP_CLASSIC), whatever map the
        window was opened for (Classic stays offline / read-only). A client not identified yet keeps its map (the later
        gates decide). The rule is here, not in sp_identity / _sp_chosen: this is the one answer Start, the no-key run,
        the potion setting, the Farming page and the status tile read, and sp_identity (the running run's map guard)
        stays unchanged. Read-only; any error -> refused."""
        try:
            from .. import maplib
            if game_client.client() == game_client.CLASSIC and not maplib.lab_mode():
                return None, self.SP_CLASSIC
            _, mid, _ = self.sp_identity()
            if mid and self._sp_catalog().has(mid):
                return str(mid), None
        except Exception:
            log.exception("Smart Patrol map check failed - refused")
        return None, self.SP_NO_MAP

    def _map_label(self, mid):
        try:
            cat = self._sp_catalog()
            if mid in cat.maps:
                return f"{cat.label(mid)} ({mid})"
            from .. import map_names as MN
            return f"{MN.label(mid)} ({mid})"
        except Exception:
            return str(mid)

    def _sp_guarded(self):
        """map_status follows the Smart Patrol identity: an input run runs, or nothing runs and it is chosen."""
        loop = self.loop
        if loop is not None and loop.snapshot().running:
            return loop.snapshot().mode == SP_INPUT
        return self.settings_model.mode == SP_INPUT

    def _sp_map_status(self):
        """('ok' | 'wrong' | 'unseen' | 'off', map id, shown) of the Smart Patrol identity for the map guard: against
        the RUNNING input run's map, else the map Start would use. shown: an object with id and name, or None."""
        from types import SimpleNamespace
        loop = self.loop
        expect = loop.map_id if loop is not None and loop.snapshot().running and getattr(loop, "map_id", None) else None
        st, mid, shown = self.sp_identity(expect)
        if st == "none":
            st = "off"
        return st, mid, (SimpleNamespace(id=shown, name=self._map_label(shown)) if shown else None)

    def _sp_wrong_map(self, image, st, mid, shown):
        """The map guard's stop for a running Smart Patrol input run (on_wrong_map: stop, alarm, push), with its map."""
        if st == "wrong":
            msg = (f"WRONG MAP - the game shows {shown.name}, but Smart Patrol runs on {self._map_label(mid)}. Bot "
                   f"STOPPED. Use Change map (or go back to {self._map_label(mid)}).")
            push = f"Wrong map: game shows {shown.name}, Smart Patrol was on {self._map_label(mid)} - stopped."
        else:
            msg = (f"MAP NOT CONFIRMED - the minimap title of {self._map_label(mid)} is not visible (minimap closed or "
                   f"covered, or another map). Bot STOPPED. Open the minimap (M) / check the map, then start again.")
            push = f"Map not confirmed ({self._map_label(mid)}) - bot stopped."
        self.on_wrong_map(image, shown, texts=(msg, push))

    def sp_request(self):
        """The React / settings-model Smart Patrol choices as app_config.RunRequest (defaults = the validated
        configuration)."""
        from ..smart_patrol.app_config import RunRequest
        s = self.settings_model
        return RunRequest(combat=s.sp_combat, hp_potions=s.sp_hp_potions, native=s.sp_native,
                          stand_jump_grab=s.sp_stand_jump_grab, located_walk=s.sp_located_walk,
                          seconds=float(s.sp_minutes) * 60.0)

    def sp_confirm_text(self, mid, res):
        """The Start confirmation of the Smart Patrol input run: it NAMES the map (label + id), the movement keys,
        every capability on / off with why, the MP potions line, the duration and F12. A capability that
        is not named as ON here is not active (Resolved).
        0.1.6 settings (review MAJOR-1): a TEST BUILD (app_config.TEST_BUILD) names itself on the FIRST line, in
        capitals; jump attacks set up for a combat run get their ON line (the fixed jump key, no kind names); a combat
        skill or jump attacks that resolve() switched off get their note's line; INV-80 exploration, when on, its ON
        line. The 0.1.6 release (owner D-a) has no TEST_BUILD line; the other lines appear as resolved. 0.1.7: a run
        with a saved patrol area (app_config.APP_PATROL_AREA_APPROVED) gets its ON line; the whole map gets none."""
        from ..smart_patrol import app_config as AC
        fc, nl = res.farm_cfg, chr(10)
        used = {fc.key_attack} if res.combat else set()
        used |= {fc.hp_potion_key} if res.hp_potions and fc.hp_potion_key else set()
        skill = getattr(res, "skill", None) if res.combat else None             # 0.1.6 C2 (None while not approved)
        used |= ({skill.key} if skill is not None else set()) | ({fc.mp_potion_key} if fc.mp_potion_key else set())
        move = [k for k in res.session_keys if k not in used]

        def why_off(label):
            n = next((n for n in res.notes if n.startswith(label + ": off")), None)
            return n[len(label) + 2:] if n else "off"
        def off_line(prefix):                     # 0.1.6 (MAJOR-1): resolve()'s own note, as one sentence
            n = next((n for n in res.notes if n.startswith(prefix)), None)
            return None if n is None else n[0].upper() + n[1:] + ("" if n.endswith(".") else ".")
        test_build = getattr(AC, "TEST_BUILD", None)
        lines = ([f"{str(test_build).upper()}."] if test_build else [])            # 0.1.6: a TEST BUILD only
        lines += [f"Smart Patrol WITH GAME INPUT on {self._map_label(mid)} for {AC.duration_text(res.seconds)}.",
                  f"Movement keys: {', '.join(move)}."]
        for cap, _, label in AC.CAPABILITIES:
            on = getattr(res, cap)
            if cap == "combat":
                text = (f"ON - attack key '{fc.key_attack}', monsters from R-B8 (with monster goals, rope jumps and "
                        f"progress goals)" if on else why_off(label))
            elif cap == "hp_potions":
                text = (f"ON - key '{fc.hp_potion_key}' below {fc.hp_potion_pct:.0f} % HP" if on else why_off(label))
            else:
                text = "ON" if on else why_off(label)          # BL-07 (0.1.7): no "approved for the lab" claim
            lines.append(f"{label[0].upper() + label[1:]}: {text}.")
        if skill is not None:                                                      # 0.1.6 C2: only when resolved
            lines.append(f"Combat skill: ON - {skill.name} on key '{skill.key}', range {skill.range_text}; the attack "
                         f"key when MP is low or unread.")
        elif off_line("combat skill off"):                                         # 0.1.6 (MAJOR-1): why not
            lines.append(off_line("combat skill off"))
        kinds = tuple(getattr(res, "jump_attack", ()) or ()) if res.combat else ()
        if kinds:                                                                  # 0.1.6 C3: only when set up
            lines.append("Jump attacks: ON (jump key Alt).")
        elif off_line("jump attacks off"):                                         # 0.1.6 (MAJOR-1): why not
            lines.append(off_line("jump attacks off"))
        if res.combat and getattr(res, "explore_unseen", False):                   # INV-80 (0.1.6, owner D-a)
            lines.append("Exploration of platforms out of view (INV-80): ON.")
        if getattr(res, "patrol_area", None) is not None:                          # 0.1.7 patrol area (OD-9)
            n = len(getattr(res, "area_platforms", ()) or ())
            lines.append(f"Patrol area: ON - {n} platform{'' if n == 1 else 's'}; other platforms are only crossed on "
                         f"the way, and outside the area Smart Patrol returns first.")
        if fc.mp_potion_key:                                                       # 0.1.6 C2: only when resolved
            # round 4 MINOR-4: the same number as the run note (assembly.combat_extras, :g); the character's level is a
            # whole number, a map's may keep a decimal - printed as it is, never rounded to another value
            lines.append(f"MP potions: ON - key '{fc.mp_potion_key}' below {fc.mp_potion_pct:g} % MP.")
        elif not AC.mp_live():
            lines.append("MP potions: off (not authorized - outstanding V1 requirement).")
        else:
            lines.append("MP potions: off (" + AC.MP_UNUSED_NOTE[len("MP potions off: "):] + ").")
        lines.append(f"It stops by itself after {AC.duration_text(res.seconds)}. F12 or the red button stops it at once and "
                     f"sends a release for every held key.")
        return nl.join(lines) + nl + nl + "Start?"

    def _lab_precheck(self, hwnd):
        """F-13 completion: the lab verification's NEW-ACCESS pre-check (V0-V4, msbot.farm.lab_verification.verify,
        running=False) for the Smart Patrol input run, in every configuration. None = passed, else the reason shown."""
        try:
            why = self.lab.verify(hwnd)
        except Exception as e:                          # fail closed
            why = f"the lab verification failed ({type(e).__name__})"
        return None if why is None else f"Smart Patrol cannot send game input here: {why}. No input is sent."

    def _new_rb8(self, native):
        """The R-B8 Diagnostics of ONE Smart Patrol input run (the lab tool's: the catalog, the cache, native as
        resolved). Refused after a native fault (M-1); its own native fault latches it at once (on_fatal)."""
        fault = native_fault()
        if fault is not None:
            raise RuntimeError(native_fault_refusal(fault))
        from rb8.diagnostics import Diagnostics
        d = Diagnostics(*self._rb8_dirs(), native=bool(native))
        d.on_fatal = latch_native_fault
        return d

    def _rb8_dirs(self):
        """(R-B8 catalog folder, R-B8 cache folder) of a Smart Patrol run: the run's Diagnostics loads these, and the
        readiness check reads the same ones (read-only)."""
        import os
        from pathlib import Path
        from rb8.diagnostics import DEFAULT_CATALOG
        return Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG)), self.main.store.root / "rb8_cache"

    # ---- 0.1.3-perf1 S1 (user decision D-4): the run's R-B8 prepared off the UI thread (msbot.ui.rb8_prepare)
    def _sp_native(self):
        """The native setting a Smart Patrol run resolves now (app_config.resolve's rule: the choice AND its approval)."""
        from ..smart_patrol import app_config as AC
        return bool(self.settings_model.sp_native) and AC.approved("APP_NATIVE_APPROVED")

    def prepare_rb8(self):
        """S1: prepare the next run's R-B8 in the background - rb8_factory(native) + its load(), the run's folders and
        native setting - unless one is prepared or being prepared for them. Never blocks, never after a native fault,
        never once the window is closing (L-1: the stop chain at close ends here too). No capture, no key."""
        prep = self.rb8_prep
        if prep is None or self._closing or native_fault() is not None:
            return
        try:
            dirs, native = self._rb8_dirs(), self._sp_native()
        except Exception:                               # the Start then loads inline, as before
            log.exception("R-B8 preparation: the run's settings could not be read")
            return
        prep.ensure(self.rb8_factory, dirs, native)

    def shutdown(self):
        """S1 fix L-1: the window is closing (MainWindow.closeEvent, BEFORE its stop() - whose stop_farm would otherwise
        start a new catalog load and native self-test during shutdown). From now on nothing is prepared (prepare_rb8)
        or handed over; a Start's wait ends (no start); the prepared instance is released; a running preparation's
        result is dropped when it ends. Never blocks: wait_rb8_preparation is the bounded wait, AFTER the stop (every
        key released first). Idempotent. PREPARE_RB8 off: nothing to do (the inline load, as before)."""
        self._closing = True
        self._end_rb8_wait("the window is closing")
        if self.rb8_prep is not None:
            self.rb8_prep.close()

    def wait_rb8_preparation(self, timeout=None):
        """L-1: at close, wait at most RB8_CLOSE_WAIT_S for a running preparation (no native self-test or catalog load
        left running into interpreter shutdown when it ends in time; logged when it does not)."""
        if self.rb8_prep is not None:
            self.rb8_prep.join(RB8_CLOSE_WAIT_S if timeout is None else timeout)

    def _run_rb8(self, native):
        """The run's R-B8: the prepared instance when it was prepared for exactly these folders and this native
        setting (no load on the UI thread), else rb8_factory(native), built here as before. The start chain's checks
        after it are unchanged."""
        d = self.rb8_prep.take(self._rb8_dirs(), native) if self.rb8_prep is not None else None
        if d is None:
            return self.rb8_factory(native)
        fault = native_fault()
        if fault is not None:                           # as _new_rb8: never an R-B8 after a native fault (M-1)
            raise RuntimeError(native_fault_refusal(fault))
        return d

    def _rb8_waiting(self, mode):
        """S1: True while a Smart Patrol Start waits for the R-B8 preparation (the wait starts here). The UI thread is
        not blocked: a timer polls it (RB8_POLL_MS); F12 is watched and, with the red button, latches the emergency stop
        and ends the wait; Stop (stop_farm) ends it. When the preparation ends (done or failed), start_farm runs again
        from the top: every gate unchanged and in the same order. Another mode's Start ends the wait. A latched
        emergency stop is not waited for: the chain refuses it with its own text."""
        if mode != SP_INPUT:
            self._end_rb8_wait("another mode was started")
            return False
        if self._rb8_wait is not None:                  # one wait: a second Start while waiting starts nothing else
            return True
        prep = self.rb8_prep
        if prep is None or not prep.busy() or self.estop.latched:
            return False
        t = self._rb8_wait = QTimer(self)
        t.setInterval(RB8_POLL_MS); t.timeout.connect(self._rb8_poll); t.start()
        self.estop.start_hotkey(ESTOP_VK)              # F12 during the wait: the emergency stop, latched as always
        log.info("START FARM: waiting for the R-B8 preparation (nothing checked or built yet)")
        P.notify("info", "Smart Patrol", RB8_PREPARING)
        return True

    def _rb8_poll(self):
        if self._rb8_wait is None:
            return
        if self.estop.latched:                          # F12 or the red button: no start (its note is shown)
            self._end_rb8_wait(f"emergency stop: {self.estop.reason}")
            return
        if self.rb8_prep is not None and self.rb8_prep.busy():
            return
        self._end_rb8_wait()
        if self.settings_model.mode != SP_INPUT:
            log.warning("START FARM: not continued - the mode changed while recognition was prepared")
            P.notify("warning", "Smart Patrol", "Not started: the mode changed while recognition was prepared.")
            return
        self.start_farm()                               # the chain from the top, unchanged

    def _end_rb8_wait(self, why=None):
        """End the Start's wait (no start); its F12 watch ends with it. True when a wait was running. why: the wait
        ended WITHOUT a start (Stop, F12, another mode): logged and told (a notice) - not when the window closes."""
        t, self._rb8_wait = self._rb8_wait, None
        if t is None:
            return False
        t.stop(); t.deleteLater()
        self.estop.stop_hotkey()
        poller = getattr(self.estop, "_poller", None)
        if poller is not None and poller is not threading.current_thread():
            poller.join(0.2)                            # it ends within one poll period; the chain may start its own
        if why:
            log.info("START FARM: the wait for the R-B8 preparation ended (%s)", why)
            if not self._closing:
                P.notify("info", "Smart Patrol", f"{RB8_NOT_STARTED}: {why}.")
        return True

    def _sp_resolve(self, mid):
        """(guard keys, app_config.Resolved) of the Farming page's Smart Patrol choices on map `mid`. The guard releases
        every key this configuration can press: its session keys + the farm keys. Raises on unreadable settings."""
        from ..smart_patrol import app_config as AC
        roles = CK.roles(self.main.store)               # K-3: the character's attack key while its keys file is in force
        req = self.sp_request()
        attack = self.settings_model.attack_key if roles is None else roles.attack_key
        cat = self._sp_catalog()                        # 0.1.7: the run's geometry (the patrol area is checked on it)
        keys = sorted(set(AC.resolve(self.main.store, mid, req, attack, sorted(SCAN), catalog=cat).session_keys)
                      | set(guard_keys(self.cfg)))
        return keys, AC.resolve(self.main.store, mid, req, attack, keys, catalog=cat)

    def sp_readiness(self, res=None, mid=None, check_input=False):
        """0.1.3 C1: the Smart Patrol readiness report (msbot.readiness.evaluate) from this panel's own sources: the
        engine's profile, the capture's latest observation, the client detection, the Smart Patrol map identity, the
        Farming page's switches resolved for that map, an R-B8 catalog if one is ALREADY loaded (the running run's,
        else the display one), else the run's R-B8 folders read without loading them (readiness.catalog_status), the
        native-fault latch and the native self-test result (readiness.native_selftest). mid / res: the start chain's
        map (smart_patrol_map passed) and its app_config.resolve result; None: found here. Read-only: no capture, no
        key, nothing loaded or written.
        check_input (review M-3; the UI's report - the Dashboard, the Farming switches, the setup wizard - asks with
        True): whether game input is available here (sp_game_input), as the readiness item game_input. The Start chain
        asks without it: it runs those same checks itself BEFORE readiness, so its decisions and order are unchanged."""
        from .. import readiness as RD
        w = self.main.worker
        running = w is not None and w.running
        r = w.latest() if running else None
        map_error = None
        try:
            st, ident, shown = self.sp_identity()
        except Exception as e:                          # shown as the map item's error (not_verified), never hidden
            log.exception("Smart Patrol readiness: map identity failed")
            st, ident, shown, map_error = None, None, None, f"{type(e).__name__}: {e}"
        geometry = mid is not None
        if mid is None:
            mid, why = self.smart_patrol_map()
            geometry = why is None
        mid = mid or ident
        if res is None and geometry:
            try:
                res = self._sp_resolve(mid)[1]
            except Exception:                           # the keys item stays not verified
                log.exception("Smart Patrol readiness: the map's settings or the character's keys could not be read")
        rb8 = (self._sp or {}).get("rb8") or getattr(self.main, "rb8", None)
        if getattr(rb8, "cat", None) is None and self.rb8_prep is not None:     # S1: the prepared catalog (read only)
            rb8 = self.rb8_prep.ready(self._rb8_dirs(), self._sp_native()) or rb8
        return RD.evaluate(self.main.profile, obs=r.obs if r is not None else None, connected=running,
                           client=game_client.describe(), map_id=mid, map_geometry=geometry, map_status=st,
                           map_label=self._map_label(mid) if mid else None,
                           shown_label=self._map_label(shown) if shown else None,
                           request=self.sp_request() if res is None else res.request, resolved=res, rb8=rb8,
                           native_fault=native_fault(), monster_catalog=self._rb8_dirs(), map_error=map_error,
                           keys_root=self.main.store.root,
                           game_input=self.sp_game_input() if check_input else None,
                           native_test=RD.native_selftest())

    NO_GAME_WINDOW = "no game window is selected"   # the V3 / S1 refusal without a window (pinned by the M-3 tests)

    def sp_game_input(self):
        """Review M-3 (display only: sp_readiness(check_input=True)). Whether the Smart Patrol run may send game input
        here NOW, from the Start chain's OWN pre-checks, read only and in its order, on the capture's game window: the
        lab verification's new-access pre-check (_lab_precheck: lab_verification.verify, V0-V4, every configuration),
        then S1 (input_blocked; development only - in release S1 opens only after lab_verification.begin, at Start).
        Nothing is begun, armed or sent; no check is changed or repeated by the Start, which runs its own.
        Before Connect (no game window) only what needs no window is decided: V0 Windows, V1 the agent session, V2 the
        signed-in account (entitled, server-verified) and, in development, S1's environment (the lab launcher).
        V3 (the Cosmic lab client's process and 800x600 size) and V4 (its private server on loopback) need the window.
        -> (True, None): available (both pass for this window);
           (None, why): only the window checks are left (no game window yet): they run once connected;
           (readiness.GAME_INPUT_WINDOW, why): the window checks refuse NOW (review R-m1: minimized, the client size, no
             server connection, the target process, ...), why = the Start chain's own refusal text;
           (readiness.GAME_INPUT_ACCOUNT, why): V2, the account, refuses (V2-E: not entitled, not signed in, ...),
             why = its own refusal text - something the user's account can change, never "not in this version";
           (False, why): not available, decided WITHOUT the window (V0-V1, S1's environment), why = its refusal text.
        Which: on a refusal the same checks are asked again without a window (V0-V2 and S1's environment decide, else
        both stop at their own no-window text); the available path asks each check once, as before."""
        from .. import readiness as RD
        w = self.main.worker
        src = w.source if w is not None and w.running else None
        hwnd = src.hwnd if isinstance(src, WindowSource) else None
        refused = self._input_refusals(hwnd)
        if not refused:
            return True, None
        free = [r for r in (self._input_refusals(None) if hwnd else refused) if self.NO_GAME_WINDOW not in r]
        if free:
            if lab_verification.is_account_refusal(free[0]):              # V2-E: the account's own reason (expired
                return RD.GAME_INPUT_ACCOUNT, free[0]                     # trial, not signed in, ...), never "not
            return False, free[0]                                         # available in this version"
        return (RD.GAME_INPUT_WINDOW, refused[0]) if hwnd else (None, refused[0])

    def _input_refusals(self, hwnd):
        """The Start chain's input pre-check refusals for `hwnd`, in its order (sp_game_input): the lab verification's
        new-access check, then S1 outside release. Texts; empty = both pass."""
        refused = [self._lab_precheck(hwnd)]
        if not release.is_release():
            refused.append(self.input_blocked(hwnd))
        return [str(r) for r in refused if r]

    def _sp_not_ready(self, res, mid):
        """0.1.3 C1: the ONE readiness refusal of the Smart Patrol start (msbot.readiness.refusal): the first blocking
        item in plain words and its Setup step, or None. Fails closed."""
        from .. import readiness as RD
        try:
            out = RD.refusal(self.sp_readiness(res, mid))
        except Exception as e:
            log.exception("Smart Patrol readiness check failed - refused")
            return f"Smart Patrol could not check its readiness ({type(e).__name__}). No input is sent."
        return None if out is None else out[0]

    def _sp_refuse(self, why):
        log.warning("START FARM refused (Smart Patrol): %s", str(why).replace(chr(10), " ")); self.warn(why)

    def _sp_abort(self, why, run=None):
        """A refusal or failure after the guard was armed (review minor 6): everything built so far goes through the
        ONE stop path, stop_farm (the run if one was built, keys released, the guard disarmed, the verification ended,
        F12 stopped, R-B8 stopped, the monster search restored), then the reason is shown (None: the operator's No,
        nothing to show). Start is possible again."""
        reason = f"not started: {why}" if why else "not started"
        if run is not None and self.loop is not run:    # built (maybe started), not yet the panel's loop: its own stop
            try:                                        # first (keys released), as the stop path does with its loop
                run.stop(reason)
            except Exception:
                log.exception("Smart Patrol run stop failed")
        self.stop_farm(reason)
        self._pin = None
        if why:
            self._sp_refuse(why)

    def _sp_failure(self, step, e):
        """The text shown for an exception at `step` of the Smart Patrol start (fail closed)."""
        from ..perception.native_match import NativeFault
        if isinstance(e, NativeFault):                  # M-1: never continue after a fault inside native code
            latch_native_fault(e)
            return native_fault_refusal(e)
        if step == "R-B8":
            return f"R-B8 monster recognition could not be loaded ({type(e).__name__}: {e}). No input is sent."
        if step == "the run":
            return f"Smart Patrol could not start: {e}"
        if step == "the keyboard" and isinstance(e, RuntimeError):
            return str(e)                               # the Walk path's own text
        if step == "the lab verification":
            return f"Smart Patrol cannot send game input here: the lab verification failed ({type(e).__name__}). No " \
                   f"input is sent."
        if step == "the input check":
            return f"the input check failed ({type(e).__name__}). No input is sent."
        return f"Smart Patrol could not start ({step}: {type(e).__name__}: {e}). No input is sent."

    def _sp_detailed(self):
        """0.1.6 D-2 (owner option 1): the Smart Patrol input run's evidence mode, read ONCE per Start by THE rule
        (msbot.release.detailed_at_start: a development checkout always detailed; a frozen build detailed only when the
        user switched it on in Settings with the recorded consent, else standard). ONE log line names the mode and its
        reason. A failure here gives standard (never detailed logs without a reason)."""
        try:
            on, text = release.detailed_at_start(self.main.store)
        except Exception as e:
            log.exception("Smart Patrol run logs: the mode could not be read")
            on, text = False, f"standard run logs (the mode could not be read: {type(e).__name__})"
        log.info("Smart Patrol run: %s", text)
        return on is True

    def _start_smart_patrol(self, w, src, hwnd_gate):
        """F-13 completion: the start chain of the Smart Patrol run WITH GAME INPUT after the window source, the lab
        verification pre-check, S1 (development), watching and the E-stop latch (module docstring). Each refusal is
        shown and builds nothing after it. After the guard is armed, every refusal and every exception goes through ONE
        handler and the one stop path (_sp_abort -> stop_farm): no run, no key, the guard disarmed, the verification
        ended, F12 stopped, R-B8 stopped, the monster search restored. No keyboard exists before begin succeeded AND S1
        passed after it."""
        from ..smart_patrol import app_run as AR
        mid, why = self.smart_patrol_map()                              # map identity (generic)
        if why:
            return self._sp_refuse(why)
        try:
            keys, res = self._sp_resolve(mid)
        except Exception as e:                          # fail closed
            log.exception("Smart Patrol configuration failed")
            if isinstance(e, CK.CharacterKeysError):    # K-3: the user text; the parser's detail is in the log
                return self._sp_refuse(f"{CK.USER_TEXT}. No input is sent.")
            return self._sp_refuse(f"Smart Patrol could not read this map's settings ({type(e).__name__}: {e}). "
                                   f"No input is sent.")
        if res.refusal:
            return self._sp_refuse(f"Smart Patrol cannot start: {res.refusal}. No input is sent.")
        if getattr(res, "area_refusal", None):          # 0.1.7 patrol area (OD-3): the user decides, never the whole map
            return self._sp_refuse(f"Smart Patrol cannot start: {res.area_refusal}. No input is sent.")
        root = self.main.store.root / "smart_patrol_runs"   # text-only, bounded evidence (app_run), every configuration
        detailed = self._sp_detailed()                  # 0.1.6 D-2: the run's evidence mode, decided ONCE, here
        ok, why = AR.evidence_room(root, detailed=detailed, seconds=res.seconds)
        if not ok:
            return self._sp_refuse(why)
        why = self._sp_not_ready(res, mid)              # 0.1.3 C1: readiness, the last check before the guard
        if why:
            return self._sp_refuse(why)
        guard = self.release_guard(keys, self._guard_log())
        if not guard.start():
            log.error("START FARM refused: key-release guard %s", guard.status()["state"])
            return self._sp_refuse("The key-release guard could not be started, so no keys are sent. (It is the "
                                   "separate process that releases the keys if this program stops unexpectedly.) Try "
                                   "Start again; if it keeps failing, restart the program.")
        self.guard = guard
        sp = {"run": None, "rb8": None, "search": None, "lost": None}

        def on_lost(reason):                            # the verifier thread, once: the run stops AT ONCE (any thread);
            msg = (f"LAB VERIFICATION LOST ({reason}) - bot STOPPED, all keys released. Press Start to continue.")
            sp["lost"] = msg                            # refresh() (UI thread) finishes the stop order
            run = sp["run"]
            if run is not None:
                try:
                    run.stop(msg)
                except Exception:
                    log.exception("Smart Patrol stop after the lost lab verification failed")

        def latest():
            w2 = self.main.worker
            return w2.latest() if w2 is not None else None
        # Review minor 6: from the armed guard on, ONE handler. Every refusal (_NotStarted) and every exception at any
        # step goes through _sp_abort, i.e. the one stop path (stop_farm); nothing stays active or armed.
        run, step = None, "the confirmation"
        try:
            if not self.confirm("Smart Patrol", self.sp_confirm_text(mid, res)):
                raise _NotStarted(None)                 # the operator's No: nothing to show
            if self.guard is not guard or not guard.alive():        # lost (or replaced) while the question was open
                raise _NotStarted("The key-release guard stopped. No keys are sent. Press Start again.")
            if w.source is not src or src.hwnd != hwnd_gate:          # another window while the question was open
                log.warning("START FARM refused: the game window changed during the confirmation")
                raise _NotStarted("The game window changed - no keys are sent. Press Start again.")
            now_mid, now_why = self.smart_patrol_map()  # finding 6: the map / client again (e.g. Settings > Game
            if now_mid != mid:                          # client = Classic while the question was open)
                log.warning("START FARM refused: Smart Patrol's map changed during the confirmation")
                raise _NotStarted(now_why or "Smart Patrol's map changed - no keys are sent. Press Start again.")
            why = self._vetoed()                        # M3: the shell's veto again (e.g. the account changed meanwhile)
            if why:
                raise _NotStarted(why)
            step = "the lab verification"
            self._sp = sp
            why = self.lab.begin(hwnd_gate, on_lost=on_lost)        # the ONLY opener of the release S1 gate
            if why is not None:
                raise _NotStarted(f"Smart Patrol cannot send game input here: {why}. No input is sent.")
            step = "the input check"                    # S1, unchanged, in EVERY configuration: after begin (release:
            blocked = self.input_blocked(hwnd_gate)     # S1 opens only while the verification is active), before any
            if blocked:                                 # keyboard, engine, F12, R-B8 or run
                raise _NotStarted(blocked)
            step = "the keyboard"
            engine = self._input_engine(src, hwnd_gate)             # exactly the Walk path's
            self._pin = (src, hwnd_gate)
            step = "the emergency stop key"
            self.estop.start_hotkey(ESTOP_VK)                       # S4: always F12 (never a setting)
            step = "R-B8"                               # R-B8 for the run, loaded before Start completes (no keys yet)
            shown = getattr(self.main, "rb8", None)
            if shown is not None and getattr(shown, "running", False):
                shown.stop()                            # the display-only R-B8 pauses: the run owns one (rb8_active)
            rb8 = sp["rb8"] = self._run_rb8(res.native)    # S1: the prepared one when it matches, else built here
            loaded = rb8.load()                         # (prepared: already loaded - the same checks below)
            fatal = getattr(rb8, "fatal", None)
            if fatal:                                   # M-1: a native fault while loading (the self-test)
                latch_native_fault(fatal)
                raise _NotStarted(native_fault_refusal(fatal))
            if loaded is None:
                raise RuntimeError(getattr(rb8, "error", None) or "R-B8 catalog unavailable")
            rb8.map_profile(mid)
            eng = getattr(self.main, "engine", None)
            if eng is not None:                         # the engine's own monster search: off during the run (CPU)
                sp["search"] = (eng, eng.monster_search); eng.monster_search = False
            step = "the run"
            run = (self.sp_run_factory or AR.SmartPatrolRun)(
                latest, self._sp_catalog(), mid, self.estop, minimap_cfg=self.main.profile.minimap,
                notify=self._sp_notify, log_root=root, rb8_interval_s=self.main.profile.monster_interval_s,
                safety_age=self._safety_age, profile=self.main.profile,   # measurement only: summary.json's calibration
                detailed=detailed)                      # 0.1.6 D-2 / D-3: detailed or standard evidence
            diagnostics.set_detailed_log(detailed)      # msbot.log: standard filters only its periodic lines
            sp["t0"] = self.clock()                     # v0.1.7: no later than the session's own clock (its time limit)
            run.start(AR.INPUT_MODE, engine=engine, resolved=res, rb8=rb8)
        except _NotStarted as e:
            return self._sp_abort(e.why, run)
        except Exception as e:                          # fail closed
            log.exception("Smart Patrol not started (%s)", step)
            return self._sp_abort(self._sp_failure(step, e), run)
        sp["run"] = run
        self.loop = run
        if sp["lost"]:                                  # lost before the run existed: it ends at once
            run.stop(sp["lost"])
        self.main.profile_box.setEnabled(False); self.main.calib_btn.setEnabled(False)
        self._started_push(sp, run, res)                # v0.1.7: after the whole start chain, never before

    def monster_search_held(self):
        """True while a Smart Patrol input run keeps the engine's own monster search off (MainWindow._sync_rb8)."""
        sp = self._sp
        return sp is not None and sp.get("search") is not None

    PUSH_NOT = ("session time limit", "LIE DETECTOR", "emergency stop")   # the time limit, the Lie Detector (its own
    #                                                                       push) and the user's F12 are not pushed -
    #                                                 unless the stop names a key that may still be down (MINOR-3)
    PUSH_OWN = ("LIE DETECTOR",)                      # its own alert (on_lie_detector) carries that note itself
    TIME_LIMIT = "session time limit"                 # v0.1.7: the run's normal end -> its completion push instead
    SP_TITLE, BOT_TITLE = "MapleStory: Smart Patrol stopped", "MapleStory: bot stopped"

    def _sp_notify(self, why):
        """The Smart Patrol input run stopped BY ITSELF (the run thread): the panel's notice and ONE phone push for an
        abnormal stop - not the user's Stop (never own), the time limit, the Lie Detector (on_lie_detector pushes) or
        the emergency stop, unless the stop names a key that may still be down (stuck-key MINOR-3: _sp_push). Short
        text, no path. v0.1.7: the time limit (the normal end) sends the completion push instead (_sp_push)."""
        self._note = why
        text = str(why or "")
        from ..smart_patrol.app_run import NATIVE_FAULT_STOP
        if text.startswith(NATIVE_FAULT_STOP):          # M-1: latched the moment the run reports it
            sp = self._sp
            latch_native_fault((getattr(sp.get("rb8"), "fatal", None) if sp else None) or text)
        self._sp_push(text)

    def _panel_stop(self, msg):
        """A stop the panel itself decides (refresh: guard lost, window closed, native fault, lab verification lost):
        the stop path, the notice, and for a Smart Patrol input run its ONE phone push (review minor 4). Stuck-key
        Part A: the messages' "all keys released" holds only with nothing pending - after the stop released the keys,
        the notice and the push name a key whose release may not have reached the game instead (input.stop_text; the
        run's own stop reason is made conditional the same way by its stop path)."""
        from ..farm.input import stop_text
        sp = self._sp
        self.stop_farm(msg); msg = stop_text(msg, getattr(self.loop, "engine", None)); self._note = msg
        if sp is not None:
            self._sp_push(msg, sp)

    def _sp_push(self, text, sp=None, title=None):
        """The ONE phone push of an abnormal Smart Patrol stop: the run's own (_sp_notify) or the panel's (review
        minor 4: lab verification lost, guard lost, window closed, the native-fault latch; the map guard and the Lie
        Detector push through their own alerts). Never the user's Stop, the time limit, the Lie Detector here or the
        emergency stop. At most once per run (sp: that run's resources), short text, no path.
        Stuck-key review MINOR-3 / the audit: a stop text that names a key whose release may not have reached the game
        is pushed WHATEVER the stop (the time limit and the emergency stop included; the Lie Detector's own alert
        carries it instead) with the key and the remedy FIRST, never cut (input.push_text) - once per stop (the loop:
        _note_pushed) and still at most once per run. title: default SP_TITLE (a farm-loop stop: BOT_TITLE).
        v0.1.7: the run's normal end (TIME_LIMIT, nothing pending named) of a running input run takes that ONE push as
        its completion push (_finished_push), so a completion and a stop push never both fire for one end. The
        unexpected-stop push follows the user's "stops" preference; a pending-key note is always pushed."""
        text = str(text or "")
        import re
        short = re.sub(r"[A-Za-z]:[\\/]\S*|\\\\\S*|(?<!\w)/[^\s/]+/\S*", "<path>", text)
        first = push_text(short)                        # None: nothing pending was named - exactly as before
        done = first is None and text.startswith(self.TIME_LIMIT)       # v0.1.7: the normal end
        if not done and (text.startswith(self.PUSH_NOT) if first is None else text.startswith(self.PUSH_OWN)):
            return
        sp = self._sp if sp is None else sp
        if done and sp is None:
            return                                      # a completion belongs to a running input run
        with self._push_lock:                           # the run thread and the UI thread: one push per run
            if sp is not None and sp.get("pushed"):
                return
            if first is not None and not self._claim_note_locked():
                return                                  # this stop's note was pushed already (one push per stop)
            if sp is not None:
                sp["pushed"] = True
        if done:
            return self._finished_push(sp)
        kind = RN.STOPPED if first is None else RN.KEY
        if not RN.wanted(self._notify_settings(), kind):
            return
        t = self.settings_model.alert_topic.strip()
        if not t:
            self.delivery.failed(kind, RN.NO_CHANNEL)
            return
        if first is None and len(short) > 140:
            short = short[:137] + "..."
        try:
            self._track_push(self.push(t, title or self.SP_TITLE, short if first is None else first,
                                       on_done=self._on_done(kind)))
        except Exception:
            log.exception("Smart Patrol stop push failed")

    # ---- v0.1.7: run notifications (started, finished, periodic status), preferences, delivery status
    def _notify_settings(self):
        s = getattr(self.main, "settings", None)
        return s if isinstance(s, dict) else {}

    def notify_prefs(self):
        """The phone notification preferences (run_notices.prefs: defaults for anything not saved)."""
        return RN.prefs(self._notify_settings())

    def save_notify_prefs(self, args):
        """The Alerts page's preferences {name: value} (run_notices.setting_changes), saved with the app settings next to
        the channel. ValueError (nothing changed) for a value not understood; OSError when the file cannot be written."""
        new = RN.setting_changes(args)
        self.main.settings.update(new)
        self.main.store.save_app(self.main._app_settings())
        log.info("phone notification preferences saved: %s", ", ".join(f"{k}={v}" for k, v in new.items()))
        return self.notify_prefs()

    def _on_done(self, kind):
        """A phone push of `kind` is about to be sent through self.push (the transport, replaceable in tests): it becomes
        the delivery status's last notification. -> the push's on_done(ok, detail), which keeps its result there (on
        the push's own thread)."""
        token = self.delivery.begin(kind)
        return lambda ok, detail: self.delivery.done(token, ok, detail)

    def _notice(self, kind, text):
        """A run notification (started / finished / status): only when the user wants it; without a channel nothing is
        sent (the delivery status says so). Tracked for the bounded close wait as every push. Never raises."""
        try:
            if not RN.wanted(self._notify_settings(), kind):
                return
            t = self.settings_model.alert_topic.strip()
            if not t:
                self.delivery.failed(kind, RN.NO_CHANNEL)
                return
            self._track_push(self.push(t, RN.TITLES[kind], text, priority=RN.PRIORITY[kind], tags=RN.TAGS[kind],
                                       on_done=self._on_done(kind)))
        except Exception:
            log.exception("phone notification (%s) failed", kind)

    def _stats(self):
        """The Dashboard's session figures (session_stats), or None."""
        f = self.session_stats
        try:
            return f() if callable(f) else None
        except Exception:
            log.exception("session statistics not read for a notification")
            return None

    def _started_push(self, sp, run, res):
        """ONE 'started' push per Smart Patrol input run (UI thread), at the end of the start chain: the guard, the
        verification, the input check, F12, R-B8 and run.start all succeeded. Not when the run is already over (e.g.
        its verification was lost meanwhile). The run's start time for the finished / status texts was kept just before
        run.start (sp["t0"]), so a run ended by its time limit never reads shorter than that limit."""
        try:
            sp.setdefault("t0", self.clock())
            if sp.get("lost") or not run.snapshot().running:
                return
            with self._push_lock:
                if sp.get("pushed") or sp.get("start_pushed"):
                    return
                sp["start_pushed"] = True
            self._notice(RN.STARTED, RN.started_text(getattr(res, "seconds", None)))
        except Exception:
            log.exception("Smart Patrol start notification failed")

    def _finished_push(self, sp):
        """The run ended by its session time limit (the run thread, after its keys were released - where the stop push
        is sent): its ONE completion push, with the time it ran and the EXP as the Dashboard shows it. Never raises."""
        try:
            t0 = sp.get("t0")
            elapsed = None if t0 is None else max(0.0, self.clock() - t0)
            self._notice(RN.FINISHED, RN.finished_text(elapsed, self._stats()))
        except Exception:
            log.exception("Smart Patrol completion notification failed")

    def _status_push(self, sp):
        """The optional periodic status of the running Smart Patrol input run (refresh, UI thread; off by default):
        every 15 / 30 / 60 minutes from its start. Never during the start chain (sp["run"] is set at its end) or the
        stop sequence (the run is not running, a stop push claimed it, or the panel already let it go). Never raises."""
        try:
            run, t0 = sp.get("run"), sp.get("t0")
            if run is None or t0 is None or self._sp is not sp or self.loop is not run:
                return
            p = RN.prefs(self._notify_settings())
            now = self.clock()
            if not p["status"] or not RN.status_due(now, t0, sp.get("status_at"), p["status_min"]):
                return
            s = run.snapshot()
            if not s.running:
                return
            with self._push_lock:
                if sp.get("pushed"):
                    return
                sp["status_at"] = now
            w = self.main.worker
            r = w.latest() if w is not None else None
            away = getattr(getattr(r, "obs", None), "foreground", None) is False
            paused = away or any(k in str(s.reason or "").lower() for k in NOT_IN_FRONT)
            self._notice(RN.STATUS, RN.status_text(now - t0, paused, self._stats()))
        except Exception:
            log.exception("Smart Patrol status notification failed")

    def _track_push(self, th):
        """A stop's or an alert's phone push thread (notify.push), kept for wait_push at the window's close; the ones
        already sent are dropped. Anything else (a test's mock, None) is ignored. Called from the UI, run and loop
        threads: one small lock (re-check R-4; never held while anything else runs)."""
        if isinstance(th, threading.Thread):
            with self._pushes_lock:
                self._stop_pushes = [x for x in self._stop_pushes if x.is_alive()] + [th]

    def _live_pushes(self):
        with self._pushes_lock:
            return [th for th in self._stop_pushes if th.is_alive()]

    def wait_push(self, timeout=None):
        """At the window's close, AFTER its stop: wait at most PUSH_CLOSE_WAIT_S in all for the phone pushes still
        being sent - the stops' (_sp_push) and the Lie Detector / map guard alerts' (safety re-check m-3). notify.push
        sends on a daemon thread, which ends with the process: a note naming a key that may still be down would be lost
        exactly when the app closes. The list is read again after every short join, so a push started during the wait
        is waited for too (re-check R-4). Nothing in flight: returns at once. Never sends."""
        limit = PUSH_CLOSE_WAIT_S if timeout is None else timeout
        end = time.monotonic() + limit
        left = self._live_pushes()
        while left and time.monotonic() < end:
            left[0].join(max(0.0, min(0.05, end - time.monotonic())))
            left = self._live_pushes()
        if left:
            log.warning("%d phone push(es) still being sent after %.1f s at close: not waited for longer",
                        len(left), limit)
        return not left

    def _claim_note_locked(self):
        """(_push_lock held) True once per loop: the caller's push carries that stop's pending-key note."""
        loop = self.loop
        if loop is None or getattr(self, "_note_pushed", None) is loop:
            return False
        self._note_pushed = loop
        return True

    def _claim_note(self):
        """An alert that pushes by itself (Lie Detector, map guard), BEFORE its stop: True when its push carries the
        stop's pending-key note (no other push of this stop did)."""
        with self._push_lock:
            return self._claim_note_locked()

    def _with_note(self, body, mine):
        """An own alert's push text: the stopped loop's pending-key note FIRST, never cut, then `body` - only when this
        alert claimed the note (mine) and the stop reason names a pending key; else `body` unchanged."""
        try:
            s = self.loop.snapshot() if mine and self.loop is not None else None
            first = None if s is None or s.running else push_text(f"{body} {release_note(s.stopped_reason) or ''}",
                                                                  limit=None)
            return body if first is None else first
        except Exception:                               # an alert's push is never lost to the note
            log.exception("pending-key note not added to the alert")
            return body

    def _push_stop_note(self):
        """Stuck-key review MINOR-3 / the audit: after a stop, a stop reason that names a key that may still be down is
        pushed - once per stop, the note first - also for the stops that push nothing otherwise (the user's Stop and
        the panel's other stops, a farm-loop stop). Every stop path reaches it (stop_farm); never raises."""
        try:
            loop = self.loop
            s = loop.snapshot() if loop is not None else None
            if s is None or s.running or release_note(s.stopped_reason) is None:
                return
            self._sp_push(s.stopped_reason, self._sp, None if s.mode == SP_INPUT else self.BOT_TITLE)
        except Exception:
            log.exception("stop push failed")

    def save_sp_potion(self, key, pct):
        """F-13 completion: the HP potion key and level of the map Smart Patrol would run on, saved in THAT map's
        settings (msbot.map_settings: the source app_config.resolve reads). key "" = HP potions off. MP potions are
        never set here (not authorized). True when saved; else the reason is shown."""
        if self.loop is not None and self.loop.snapshot().running:
            self.warn("Stop farming first."); return False
        if CK.exists(self.main.store.root):             # K-7: one writer while the character's keys file is in force
            self.warn(CK.KEYS_PAGE); return False
        mid, why = self.smart_patrol_map()
        if why:
            self.warn(why); return False
        from .. import map_settings as MS
        from ..farm.config import FarmConfig
        try:
            if MS.exists(self.main.store, mid):
                base = MS.load(self.main.store, mid)[0]
            elif str(getattr(self.main, "map_id", None) or "") == mid:
                base = self._current_cfg()                  # this window's values, as Save farm settings writes them
            else:
                base = replace(FarmConfig(), key_attack=self.settings_model.attack_key)
            cfg = replace(base, hp_potion_key=str(key), hp_potion_pct=float(pct)).validate()
            MS.save(self.main.store, mid, cfg, source="Smart Patrol settings")
        except (ValueError, OSError) as e:
            self.warn(str(e)); return False
        if str(getattr(self.main, "map_id", None) or "") == mid:
            self.cfg = replace(self.cfg, hp_potion_key=cfg.hp_potion_key, hp_potion_pct=cfg.hp_potion_pct)
        log.info("Smart Patrol HP potion for map %s: %s at %.0f %%", mid, cfg.hp_potion_key or "off", cfg.hp_potion_pct)
        return True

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
        """Every stop path ends here. Order: the loop / run stops (every key released; a Smart Patrol run also stops
        its R-B8 and writes its evidence) -> the key-release guard is disarmed -> the lab verification ends (Smart
        Patrol input) -> F12 stops -> the run's R-B8 is stopped -> the engine's monster search is restored. Stuck-key
        MINOR-3: right after the loop's stop, a stop reason that names a key that may still be down is pushed (once per
        stop, the note first; _push_stop_note)."""
        if self.loop is not None:
            self.loop.stop(reason)
            self._push_stop_note()                       # stuck-key MINOR-3: a pending key is pushed, once per stop
        if self._ld_watch is not None:                   # D2: its thread ends; a detection it made is still taken
            self._ld_watch.stop()                        # by the next check_lie_detector (alerted once)
        self._disarm_guard()                             # after the loop released its keys: the guard sends nothing
        sp, self._sp = self._sp, None
        if sp is not None:
            fatal = getattr(sp.get("rb8"), "fatal", None)
            from ..smart_patrol.app_run import NATIVE_FAULT_STOP
            if fatal or str(reason).startswith(NATIVE_FAULT_STOP):   # M-1: the run's native-fault stop
                latch_native_fault(fatal or reason)
            try:
                self.lab.end()
            except Exception:
                log.exception("lab verification end failed")
        self.recorder.stop()
        self.estop.stop_hotkey()
        if sp is not None:
            if sp.get("rb8") is not None:
                try:
                    sp["rb8"].stop()                     # idempotent: the run's teardown normally stopped it already
                except Exception:
                    log.exception("Smart Patrol R-B8 stop failed")
            if sp.get("search") is not None:
                eng, was = sp["search"]
                eng.monster_search = was
        self.main.profile_box.setEnabled(True); self.main.calib_btn.setEnabled(True)
        self._end_rb8_wait(reason)                       # S1: a Start waiting for the preparation: not started
        self.prepare_rb8()                               # S1: the next run's R-B8, in the background (idempotent)

    def reset_estop(self):
        self.estop.reset()

    def _on_estop(self):                       # any thread: the loop latches itself; keys are released by the engine
        self._note = f"EMERGENCY STOP: {self.estop.reason}"

    def _notify(self, msg):                    # farm thread: no Qt calls here
        self._note = msg
        if release_note(msg) is not None:      # stuck-key MINOR-3: a farm loop's own stop naming a pending key: pushed
            self._sp_push(msg, None, self.BOT_TITLE)        # (no-key runs never name one)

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
        self._safety_hb = self._safety_beat()  # both safety checks have run (read by the farm loop: SAFETY_STALE_S)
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
        if not s.running and self.check_lie_detector():     # D2 review M1: the watch (or the run's own check) stopped the
            s = self.loop.snapshot()                         # run during this refresh: its alarm and push come WITH the
                                                             # stop order, before "the run ended by itself" below
        if self.guard is not None and s.running and not self.guard.alive():     # no guard, no input
            self._panel_stop("KEY-RELEASE GUARD LOST - bot STOPPED, all keys released. Press Start to continue.")
            s = self.loop.snapshot()
        if s.running and s.mode in INPUT_MODES and self.estop.watch_lost and not self.estop.latched:
            self._panel_stop(F12_WATCH_LOST)    # INV-65: no F12 watch, no input - the guard's stop path. A latched stop
            s = self.loop.snapshot()            # (a failed watch latches) already owns the run's stop. Never in the
                                                # R-B8 wait: it sends no keys.
        pin = self._pin                                     # F2: the input mode's game window was closed (or replaced)
        if pin is not None and s.running and (pin[0].hwnd != pin[1] or not pin[0].api.exists(pin[1])):
            self._panel_stop("game window closed - bot STOPPED, all keys released. Open the game, then press Start to "
                             "continue.")
            s = self.loop.snapshot()
        fault = native_fault()                              # M-1: never input after a native fault (any input mode)
        if fault is not None and s.running and s.mode in INPUT_MODES:
            from ..smart_patrol.app_run import NATIVE_FAULT_STOP
            self._panel_stop(f"{NATIVE_FAULT_STOP} ({fault}) - bot STOPPED, all keys released. Restart the "
                             f"application.")
            s = self.loop.snapshot()
        sp = self._sp                                       # F-13 completion: the Smart Patrol input run
        if sp is not None and sp.get("lost"):               # the lab verification was lost (its thread stopped the run)
            self._panel_stop(sp["lost"])
            s = self.loop.snapshot()
        elif sp is not None and not s.running:              # the run ended by itself: the rest of the stop order
            self.stop_farm(s.stopped_reason or "stopped")
            s = self.loop.snapshot()
        elif sp is not None and s.running:                  # v0.1.7: the optional periodic status (after the checks)
            self._status_push(sp)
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
        live = live_texts()                                 # stuck-key audit: no "keys released" with a key pending
        self.labels["Reason / pause"].setText(claim_free(s.reason, live))
        self.labels["Target"].setText(s.target)
        att = s.attempted                                   # F3: in front again, keys held until the map check (m4)
        if (pin is not None and s.running and self._refocus is not None and "not in front" in att
                and pin[0].api.is_foreground(pin[1])):
            att = "nothing sent: waiting for the map check after a focus pause"
        self.labels["Attempted input"].setText(claim_free(att, live))
        self.labels["Attacks"].setText(f"bursts sent {s.attacks} | on current target {s.target_bursts} | turn taps "
                                       f"{s.turns}" if s.mode in ("attack", SP_INPUT) else
                                       "- (attacks only in Gate C mode)")
        self.labels["Pulses"].setText(f"walks started {s.pulses} | movement confirmed {s.confirmed} | "
                                      f"no-movement periods in a row {s.unconfirmed_streak}")
        lat = list(s.latency_ms)
        self.labels["Input latency"].setText(f"observation -> key-down: median {statistics.median(lat):.0f} ms, max "
                                             f"{max(lat):.0f} ms ({len(lat)} pulses)" if lat else "-")
        if s.stopped_reason and not s.running:
            self.labels["Stopped"].setText(s.stopped_reason)
