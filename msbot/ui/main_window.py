"""Main window: source, START/STOP, profiles, live preview with overlay, status table, log. Read-only: nothing here
sends keyboard or mouse input to the game."""
import collections
import logging
import queue
import statistics
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QPlainTextEdit, QPushButton, QScrollArea,
                               QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..capture import FileSource, WindowSource
from ..config import NAME_RE, ConfigStore, Profile, copy_base_profile
from ..diagnostics import STALL_DUMP_S, STALL_FROM_S, STALL_LOG, save_snapshot, stall_watch, startup_checks, ui_queue
from ..engine import PerceptionEngine, VisionWorker, p95_rank
from ..observation import CaptureStatus, Status
from ..overlay import draw_observation
from .calibration import CalibrationDialog
from .farm_panel import FarmPanel
from .. import release
from ..branding import PRODUCT_NAME
from . import prompts as P
from ..settings_model import NO_KEY_MODES, SMART_PATROL_MODES, SettingsModel
from .settings_binding import bind
from .game_overlay import GameOverlay
from . import overlay_hud
from .widgets import ImageView

log = logging.getLogger("msbot.ui")
ROWS = ["Capture", "Foreground", "Character", "Monsters", "Minimap", "Marker", "HP", "MP", "Performance"]
GOOD, BAD, NEUTRAL = QColor(205, 240, 205), QColor(250, 215, 205), QColor(235, 235, 235)
POLL_STATS_S = 5.0          # POLL_STATS log line period (0.1.3 D-P0, measurement only)
POLL_STATS_MAX = 1024       # samples kept per part and window (the timer: ~30 polls/s x 5 s = 150): bounded RAM
STALL_LOG_S = STALL_FROM_S  # a poll gap above this is logged as UI_STALL: from it a stack dump may exist (heartbeat 0.75 s)
FRESH_WAIT_S = 0.3          # D1: Start waits at most this long for one frame grabbed at full rate (a frame: ~40-90 ms)


class PollStats:
    """Measurement only (0.1.3 D-P0): the wall time of MainWindow.poll and of each of its parts (perf_counter), kept per
    POLL_STATS_S window (bounded) and logged as ONE `POLL_STATS` INFO line per window: polls per second, polls with a
    new frame per second, the share of the window spent in poll (the Qt main thread's time in it), and median / p95 ms
    per part. "total" is every poll; "frame total" only the polls that handled a new frame (a frame poll's own cost).
    last() returns the latest window. Nothing in poll reads it."""

    def __init__(self, every_s=POLL_STATS_S, clock=time.perf_counter, logger=None):
        self.every_s, self.clock, self.log = every_s, clock, logger or log
        self._parts = {}; self._polls = self._frames = 0; self._w0 = None; self._t = self._p0 = None
        self._last = None; self._prev = None

    def begin(self):
        self._t = self._p0 = now = self.clock()
        if self._w0 is None:
            self._w0 = self._t
        prev, self._prev = self._prev, now
        if prev is not None and now - prev > STALL_LOG_S:       # the UI thread was blocked (or the PC slept)
            self.log.warning("UI_STALL: the UI thread did not poll for %.2f s (every thread's stack in logs/%s if "
                             "it reached %.1f-%.1f s)", now - prev, STALL_LOG, STALL_FROM_S, STALL_DUMP_S)
        stall_watch(now)                                         # re-arms the stall dump (at most every 0.2 s)

    def _add(self, part, ms):
        d = self._parts.get(part)
        if d is None:
            d = self._parts[part] = collections.deque(maxlen=POLL_STATS_MAX)
        d.append(ms)

    def record(self, part, ms):
        """a measured value from outside poll (the overlay's receipt delay and paint time, Overlay V2)."""
        self._add(part, ms)

    def lap(self, part):
        """the time since the previous lap (or begin) is `part`'s."""
        now = self.clock()
        self._add(part, (now - self._t) * 1000.0)
        self._t = now

    def end(self, frame=False):
        """one poll ended (frame: it handled a new frame); closes the window once POLL_STATS_S has passed."""
        if self._p0 is None:
            return
        now = self.clock()
        total = (now - self._p0) * 1000.0
        self._add("total", total)                       # every poll, with or without a new frame
        if frame:
            self._add("frame total", total)             # only the polls that handled a new frame
        self._polls += 1; self._frames += bool(frame); self._p0 = None
        if now - self._w0 >= self.every_s:
            self._close(now - self._w0)
            self._w0 = now

    def last(self):
        return self._last

    def _close(self, seconds):
        parts, self._parts = self._parts, {}
        polls, frames, self._polls, self._frames = self._polls, self._frames, 0, 0
        q = {}
        for k, v in parts.items():
            v = sorted(v)
            q[k] = dict(n=len(v), median=round(statistics.median(v), 3), p95=round(v[p95_rank(len(v))], 3))
        busy = sum(parts.get("total", ())) / 1000.0
        s = dict(seconds=round(seconds, 2), polls=polls, polls_per_s=round(polls / seconds, 2), frames=frames,
                 frames_per_s=round(frames / seconds, 2), busy_share=round(busy / seconds, 4), parts=q)
        self._last = s
        self.log.info(format_poll_stats(s))
        from ..diagnostics import crash_log_guard
        crash_log_guard()                               # the crash log's size bound (one fstat per window)


def format_poll_stats(s):
    """The POLL_STATS log line of one window (PollStats.last())."""
    order = sorted(s["parts"], key=lambda k: (k != "total", k != "frame total"))   # whole polls first, then parts
    parts = ", ".join(f"{k} {s['parts'][k]['median']:.2f} / {s['parts'][k]['p95']:.2f}" for k in order)
    return (f"POLL_STATS last {s['seconds']:.1f}s: polls {s['polls']} ({s['polls_per_s']:.1f}/s), new frames "
            f"{s['frames']} ({s['frames_per_s']:.1f}/s), poll busy {s['busy_share'] * 100:.1f} %; ms median / p95: "
            f"{parts}")


class MainWindow(QMainWindow):
    def __init__(self, store=None, source_factory=None):
        super().__init__()
        self.store = store or ConfigStore()
        self.settings = self.store.load_app()
        self.source_factory = source_factory          # tests inject a source; None = real window/file
        self.settings_model = SettingsModel(            # phase 3: the UI settings, read by the controller (widgets bound)
            diagnostic_recording=release.recording_default())   # development / lab: as before; release: needs consent
        from .. import client as game_client                      # the game client setting: saved choice in, changes saved
        game_client.bind(self.settings_model, self.store)
        self.worker = None; self.engine = None; self._shown_id = None; self._last = None
        self.setWindowTitle("MS Farm Bot - recognition + farming (input only in Movement mode, F12 = stop)")
        self.resize(540, 1000)            # narrow: 1366 (game) + 540 fits a 1920 px screen

        # row 1: capture source and START/STOP
        r1 = QHBoxLayout()
        self.source_box = QComboBox(); self.source_box.addItems(["Game window", "Screenshot file/folder"])
        r1.addWidget(self.source_box)
        r1.addWidget(QLabel("Title:"))
        self.title_edit = QLineEdit(self.settings.get("window_title", "MapleStory")); self.title_edit.setMaximumWidth(110)
        r1.addWidget(self.title_edit)
        self.start_btn = QPushButton("Connect"); self.start_btn.clicked.connect(self.start); r1.addWidget(self.start_btn)
        self.stop_btn = QPushButton("Disconnect"); self.stop_btn.clicked.connect(self.stop); self.stop_btn.setEnabled(False)
        r1.addWidget(self.stop_btn)
        self.overlay_chk = QCheckBox("Detection overlay")
        self.overlay_chk.setToolTip("Show the bot's status HUD (state, target, monsters seen, picture age, HP / MP) and "
                                    "the minimap layers on top of the MapleStory window instead of the preview here. "
                                    "No markers on the game picture. Hidden from the bot's own screen capture.")
        self.overlay_chk.setChecked(bool(self.settings.get("overlay", True)))
        bind(self.settings_model, "overlay", self.overlay_chk, "check")      # before set_overlay: the model is current
        self.overlay_chk.toggled.connect(self.set_overlay); r1.addWidget(self.overlay_chk)
        self.game_overlay = None; self.overlay_factory = GameOverlay     # tests inject a fake
        self.overlay_diag_chk = None            # Overlay V2 D4: the diagnostic view, authorized lab only (below)
        # D49/D50: passive static map geometry on the debug overlay - display only, OFF by default.
        # Geometry from the generic catalog (geometry_catalog/), identity from the catalog titles (title_check, F1/F2);
        # no map pack involved. F-13 completion (2026-12-07): the geometry layer and the live title identity exist in
        # EVERY configuration and run for the Cosmic lab or an identified Cosmic client (titles_on): the title identity
        # is Smart Patrol's map identity, and the Smart Patrol overlay layer reuses the geometry drawing. The geometry
        # toggle, the R-B8 display, the map-title calibration and its user title store stay lab-only.
        from .. import maplib
        from ..geometry import GeometryLayer
        from ..geometry_catalog import Catalog
        from ..title_check import TitleConfirmer
        self.geometry_chk = None; self.rb8_chk = None; self.rb8 = None
        self._rb8_map = None
        self.sp_dry = None                      # Smart Patrol stage 1 dry run (MSBOT_SMART_PATROL_DRY=1; logs only)
        self._frames_wanted = set()             # D1: open calibration / Monster Wizard (frames_wanted)
        self._titles_lab = maplib.lab_mode()    # the lab part of titles_on, decided ONCE here (as before F-13 completion)
        if self._titles_lab:
            from ..map_titles import MapTitleStore
            self.geometry = GeometryLayer(Catalog(user_titles=MapTitleStore()))
        else:
            self.geometry = GeometryLayer(Catalog())
        self.geo_title = TitleConfirmer()
        if self._titles_lab:
            self.geometry_chk = QCheckBox("Show map geometry")
            self.geometry_chk.setToolTip("Cosmic lab, display only: draws the map's static floors and ropes on the "
                                         "minimap when the map is identified by its title and the alignment is verified.")
            self.geometry_chk.setChecked(False)
            bind(self.settings_model, "geometry", self.geometry_chk, "check")
            self.geometry_chk.toggled.connect(self.set_geometry); r1.addWidget(self.geometry_chk)
            self.rb8_chk = QCheckBox("R-B8 diagnostics")
            self.rb8_chk.setToolTip("Lab, display only: the overlay shows R-B8 monster boxes (original sprites + map "
                                    "metadata) instead of the engine's; the engine's monster search is off meanwhile. "
                                    "Paused automatically while a Walk mode runs. Never used for farming decisions.")
            self.rb8_chk.setChecked(False)
            bind(self.settings_model, "rb8_diagnostics", self.rb8_chk, "check"); r1.addWidget(self.rb8_chk)
            self.overlay_diag_chk = QCheckBox("Overlay diagnostics")
            self.overlay_diag_chk.setToolTip("Lab, display only: the overlay also draws rings where the monsters WERE in "
                                             "the recorded picture (captioned with its age), the character box and the "
                                             "farm edges. Off at every start.")
            self.overlay_diag_chk.setChecked(False)               # never saved: off at every start (Overlay V2 D4)
            self.overlay_diag_chk.toggled.connect(self.set_overlay_diagnostic); r1.addWidget(self.overlay_diag_chk)
            self.map_title_btn = QPushButton("Calibrate map title..."); self.map_title_btn.clicked.connect(self.calibrate_map_title)
            self.map_title_btn.setToolTip("Lab, display only: teach the app a map's minimap title so its geometry can be shown")
            r1.addWidget(self.map_title_btn)
        self.calibration_factory = CalibrationDialog; self.wizard_factory = None   # the modern UI supplies its own
        r1.addStretch(1)
        # row 2: profile, calibration, diagnostics
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Profile:"))
        self.profile_box = QComboBox(); self.profile_box.setMinimumWidth(110); r2.addWidget(self.profile_box)
        self.profile_box.activated.connect(lambda *_: self.switch_profile(self.profile_box.currentText()))
        b = QPushButton("New..."); b.clicked.connect(self.new_profile); r2.addWidget(b)
        b = QPushButton("Save profile"); b.clicked.connect(self.save_profile); r2.addWidget(b)
        self.calib_btn = QPushButton("Calibrate..."); self.calib_btn.clicked.connect(self.calibrate); r2.addWidget(self.calib_btn)
        self.wizard_btn = QPushButton("Monster Wizard..."); self.wizard_btn.clicked.connect(self.monster_wizard)
        self.wizard_btn.setToolTip("Teach the bot a monster: box it, fight it 45 s, confirm the suggestion")
        r2.addWidget(self.wizard_btn)
        self.diag_btn = QPushButton("Diagnostics"); self.diag_btn.clicked.connect(self.diagnostics); r2.addWidget(self.diag_btn)
        r2.addStretch(1)

        self.view = ImageView()
        self.state_label = QLabel("Stopped."); self.state_label.setWordWrap(True)
        self.table = QTableWidget(len(ROWS), 3)
        self.table.setHorizontalHeaderLabels(["Value", "Status", "Detail"])
        self.table.setVerticalHeaderLabels(ROWS)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        self.log_view = QPlainTextEdit(); self.log_view.setReadOnly(True); self.log_view.setMaximumBlockCount(2000)
        # screenshot-file options live on the Recognition tab (rarely used)
        rec = QWidget(); rl = QVBoxLayout(rec); rl.setContentsMargins(2, 2, 2, 2)
        fr = QHBoxLayout()
        self.file_btn = QPushButton("Choose file..."); self.file_btn.clicked.connect(self.choose_file); fr.addWidget(self.file_btn)
        self.scale_chk = QCheckBox("scale files to 1366x768"); fr.addWidget(self.scale_chk); fr.addStretch(1)
        rl.addLayout(fr); rl.addWidget(self.table)
        self.tabs = QTabWidget()
        self.tabs.addTab(rec, "Recognition"); self.tabs.addTab(self.log_view, "Log")

        vs = QSplitter(Qt.Orientation.Vertical); vs.addWidget(self.view); vs.addWidget(self.tabs)
        vs.setSizes([330, 620])
        central = QWidget(); lay = QVBoxLayout(central); lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(r1); lay.addLayout(r2); lay.addWidget(self.state_label); lay.addWidget(vs, 1)
        self.setCentralWidget(central)
        self.file_path = None
        self._load_profile_list(self.settings.get("active_profile", "default"))
        self.farm = FarmPanel(self)                                       # Phase 2 (dry run / movement only)
        fs = QScrollArea(); fs.setWidget(self.farm); fs.setWidgetResizable(True)
        fs.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabs.insertTab(0, fs, "Farming"); self.tabs.setCurrentIndex(0)
        self._poll_stats = PollStats()                                    # POLL_STATS (measurement only)
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(33)
        if self.settings_model.overlay:
            self.set_overlay(True, quiet=True)

    # ------------------------------------------------------------------ profiles
    def _load_profile_list(self, select):
        names = self.store.list_profiles()
        if select not in names:
            names.append(select)
        self.profile_box.clear(); self.profile_box.addItems(sorted(names))
        self.profile_box.setCurrentText(select)
        self.switch_profile(select)

    def switch_profile(self, name):
        p, err = self.store.load_profile(name)
        if err:
            P.warning("Profile", err, self)
        self.profile = p
        if self.engine:
            self.engine.set_profile(p)
        self.settings["active_profile"] = p.name
        if getattr(self, "farm", None) is not None:
            from ..farm.config import load_farm
            self.farm.cfg = load_farm(self.store.profiles_dir / p.name)
            self.farm._saved_bounds = self.farm._bounds_key(self.farm.cfg); self.farm._show_bounds()
        log.info("profile %r active (%d templates, %d monsters)", p.name, len(p.templates), len(p.monsters))

    def new_profile(self):
        name = P.text_input("New profile", "Name (letters, digits, space, - or _):", parent=self)
        ok, name = name is not None, name or ""
        if ok and NAME_RE.match(name.strip()):
            name = name.strip()
            if name in self.store.list_profiles():
                P.warning("New profile", f"Profile '{name}' already exists.", self); return
            src = self.profile
            if src.template("character_left") is not None or src.template("character_right") is not None:
                copy = self.ask_copy(src.name)
            else:
                copy = False
            p = copy_base_profile(self.store, src, name) if copy else Profile(name=name)
            if not copy:
                self.store.save_profile(p)
            self._load_profile_list(p.name)
        elif ok:
            P.warning("New profile", "Invalid name.", self)

    def ask_copy(self, src_name):              # replaceable in tests
        return P.confirm(
            "New profile (new map)",
            f"Copy your character, HP/MP bars, minimap and attack settings from '{src_name}'?\n\nMonsters, edges, "
            "map scale and HP-bar heights belong to the map and are NOT copied: calibrate this map's monsters, set the "
            "edges, and walk a little so the map scale is measured.", self)

    def save_profile(self):
        try:
            self.store.save_profile(self.profile)
            self.store.save_app(self._app_settings())
            from .. import character_profile as CP              # step 4: keep the map-independent character in step
            CP.save_from_window(self.store, self.profile)
        except (ValueError, OSError) as e:
            P.warning("Save", str(e), self); return False
        self.statusBar().showMessage(f"Profile '{self.profile.name}' saved.", 4000)
        return True

    map_id = None                                     # step 5: the catalog map id this window was opened for (lab)
    map_settings_source = None

    def use_map_settings(self, map_id, linked):
        """Step 5 (lab): the farm values of this window come from the optional per-map settings of catalog `map_id`
        (msbot.map_settings) - or, until the user saves something, from the set-up: as it is when it is LINKED to this
        map, without the map-specific values when it is the shared Unknown-map set-up. Saving writes the map's own
        settings; the set-up's farm.json is never changed again by this window."""
        from .. import map_settings as MS
        cfg, src = MS.load(self.store, map_id, self.store.profiles_dir / self.profile.name, legacy_is_shared=not linked)
        self.map_id, self.map_settings_source = map_id, f"{src} '{self.profile.name}'"
        self.farm.cfg = cfg
        self.farm._saved_bounds = self.farm._bounds_key(cfg); self.farm._show_bounds()
        log.info("farm values for map %s: %s", map_id, self.map_settings_source)

    def settings_map(self):
        """{id, label} of the map whose farm values this window holds (step 5), or None (set-up values)."""
        if not self.map_id:
            return None
        cat = self.geometry.catalog if self.geometry is not None else None
        from .. import map_names as MN
        return {"id": self.map_id, "label": cat.label(self.map_id) if cat is not None and self.map_id in cat.maps
                else MN.label(self.map_id)}

    def _app_settings(self):
        return dict(self.settings, window_title=self.title_edit.text().strip() or "MapleStory",
                    active_profile=self.profile.name)

    # ------------------------------------------------------------------ run control
    def _developer_only(self, title):
        """Release (customer) build: this controller runs hidden behind the React shell, whose screens replace its
        dialogs - so the calibration, Monster Wizard, map title wizard and screenshot file dialogs never open there.
        True = refused (logged, and a message says why). Development / lab from source: False, unchanged."""
        if not release.is_release():
            return False
        log.warning("%s: a developer dialog - refused in the release build", title)
        P.info(title, f"This window belongs to the developer interface. Use the screens of {PRODUCT_NAME} instead.", self)
        return True

    def choose_file(self):
        if self._developer_only("Screenshot"):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Screenshot", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.file_path = path; self.source_box.setCurrentIndex(1)

    def _make_source(self):
        if self.source_factory:
            return self.source_factory()
        if self.source_box.currentIndex() == 1:
            if not self.file_path:
                raise ValueError("Choose a screenshot file first.")
            return FileSource(self.file_path, scale_to_game=self.scale_chk.isChecked())
        return WindowSource(self.title_edit.text().strip() or "MapleStory")

    def start(self):
        if self.worker and self.worker.running:
            return
        try:
            src = self._make_source()
        except (ValueError, RuntimeError, OSError) as e:
            P.warning("Start", str(e), self); return
        self.engine = PerceptionEngine(self.profile)
        from .. import maplib
        if maplib.lab_mode():                            # D46 option B: Cosmic lab only; Classic unchanged
            u = maplib.unknown_pack()
            from ..config import Profile
            self.engine.set_lab_fallback(Profile(name="lab_library", monsters=u.monsters, templates=u.templates))
        fps = 30.0 if isinstance(src, WindowSource) else 10.0
        self.worker = VisionWorker(src, self.engine, max_fps=fps, draw=None if self._headless() else self._draw_preview)
        self.worker.start()
        self.start_btn.setEnabled(False); self.stop_btn.setEnabled(True)
        log.info("started: %s", getattr(src, "description", src))

    def _draw_preview(self, img, o):
        """The preview picture (vision worker thread): the observation drawn on a copy of the frame, with the farming
        boundaries (display only)."""
        farm = getattr(self, "farm", None)
        return draw_observation(img, o, farm.cfg if farm else None)

    def _headless(self):
        """A4 (0.1.3-perf1, review B3): True for the React shell's controller, which is never on screen
        (WA_DontShowOnScreen, set by msbot.ui.shell.session): nothing draws the preview picture for it (the worker's
        draw is off) and the preview is not updated. The recognition table, the game overlay, the map identity and R-B8
        are unchanged (the React screens read the table). A window that can be shown (development tools) is unchanged."""
        return self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)

    # ------------------------------------------------------------------ markers on the game window
    def set_overlay(self, on, quiet=False):
        """Turn the on-game markers on/off. Off when Windows cannot hide them from the bot's capture."""
        self.settings["overlay"] = bool(on)
        if on and self.game_overlay is None:
            ov = self.overlay_factory()
            if not ov.prepare():
                ov.deleteLater()
                self.overlay_chk.blockSignals(True); self.overlay_chk.setChecked(False); self.overlay_chk.blockSignals(False)
                self.settings_model.set("overlay", False, source=self.overlay_chk)   # signals were blocked
                self.settings["overlay"] = False
                if not quiet:
                    P.info("Detection overlay", "Windows could not hide the markers from the bot's screen capture "
                           "(needs Windows 10 version 2004 or newer), so they stay in the preview here.", self)
                self.view.setVisible(True)
                return False
            self.game_overlay = ov
            ov.on_paint = lambda ms: self._poll_stats.record("overlay paint", ms)     # measurement only (POLL_STATS)
            self.set_overlay_diagnostic(self.overlay_diag_chk is not None and self.overlay_diag_chk.isChecked())
            log.info("markers on the game window: on (hidden from the bot's capture)")
        elif not on and self.game_overlay is not None:
            self.game_overlay.close(); self.game_overlay.deleteLater(); self.game_overlay = None
            log.info("markers on the game window: off")
        self.view.setVisible(self.game_overlay is None)           # compact window when the markers are on the game
        return self.game_overlay is not None

    def set_overlay_diagnostic(self, on):
        """Overlay V2 D4: the overlay's diagnostic view. Only in the authorized lab (GameOverlay.set_diagnostic refuses
        it elsewhere, a release build included); the normal view is the HUD only. Returns the state in effect."""
        ov = self.game_overlay
        return ov.set_diagnostic(on) if ov is not None else False

    def _update_overlay(self, r, stalled=False):
        ov = self.game_overlay
        if ov is None:
            return
        w = self.worker
        src = w.source if w is not None and w.running else None
        hwnd = getattr(src, "hwnd", None) if isinstance(src, WindowSource) else None
        if hwnd is None or r is None or src.api.is_minimized(hwnd):
            if ov.isVisible():
                ov.hide()
            return
        rect = src.api.client_rect(hwnd)
        if rect is None or rect[2] <= 1:              # no usable client area: hidden, as when minimized (no stale HUD)
            if ov.isVisible():
                ov.hide()
            return
        ov.follow(hwnd, tuple(rect))
        loop = self.farm.loop
        snap = loop.snapshot() if loop is not None else None    # ONE snapshot: the HUD, its picture, the patrol layer
        res = getattr(loop, "resolved", None)                  # a Smart Patrol input run: ITS attack range
        t = getattr(r.obs, "t", None)                          # the observation's capture time (monotonic)
        if not stalled and t is not None:                      # measurement only: capture -> overlay data
            self._poll_stats.record("overlay receipt", (time.monotonic() - t) * 1000.0)
        hud = overlay_hud.hud_data(snap, r.obs)                # target / HP / MP: "—" at paint once obs is too old
        ov.set_data(r.obs, getattr(res, "farm_cfg", None) or self.farm.cfg, snap,
                    geometry=self._geometry_for(r), patrol=self._patrol_overlay(r, loop, snap), hud=hud,
                    picture=self._overlay_picture(r, loop, snap, present=ov.diagnostic or hud is not None))

    def _patrol_overlay(self, r, loop, snap):
        """F-13 completion: the Smart Patrol overlay layer, or None when no Smart Patrol mode is in use (the FarmLoop
        edges are drawn then, as before). A dict: draw = the map's floors / ropes at the RUN's registration offset
        (msbot.geometry.draw_geometry, the geometry layer's drawing) plus the run's plan (current platform, the leg's
        rope, the goal platform) - only while the run's registration score is >= localize.CARRY_MIN_FE, else None -
        and text (a short status line). Display only: nothing here reaches the run."""
        from ..smart_patrol.app_run import INPUT_MODE, SmartPatrolRun
        run = loop if isinstance(loop, SmartPatrolRun) else None
        mode = snap.mode if run is not None and snap is not None and snap.running else self.settings_model.mode
        if run is None and mode not in SMART_PATROL_MODES:
            return None
        out = {"draw": None, "text": None}
        if run is None or snap is None or not snap.running or snap.mode != INPUT_MODE:
            return out
        from ..geometry import draw_geometry
        from ..smart_patrol.localize import CARRY_MIN_FE
        plan = snap.plan or {}; off = plan.get("offset"); score = snap.reg_score
        mm = r.obs.minimap; rect = mm.rect if mm is not None else None
        if rect is None or off is None or score is None or score < CARRY_MIN_FE:
            out["text"] = "Smart Patrol: map alignment not confirmed - nothing drawn"
            return out
        try:
            geo = self.geometry.catalog.geometry(run.map_id)
            dx, dy = float(off[0]), float(off[1])
            d = draw_geometry(geo["floors"], geo["ropes"], rect, dx, dy)
            world = getattr(getattr(run, "ctl", None), "world", None)
            here, goal, rope = plan.get("platform"), plan.get("goal"), plan.get("rope")
            segs = getattr(world, "segs", {}) if world is not None else {}
            ropes = [(x["x"], x["top"], x["bottom"]) for x in (world.g["ropes"] if world is not None else ())
                     if x["i"] == rope]
            d["here"] = draw_geometry(segs.get(here, ()), (), rect, dx, dy)["floors"]
            d["goal"] = draw_geometry(segs.get(goal, ()) if goal != here else (), (), rect, dx, dy)["floors"]
            d["rope"] = draw_geometry((), ropes, rect, dx, dy)["ropes"]
        except Exception:                                    # display only: never break the window
            log.exception("Smart Patrol overlay layer failed")
            return out
        out["draw"] = d
        out["text"] = f"Smart Patrol: {plan.get('state') or '-'} on platform {here}" + (
            f", rope {rope}" if rope is not None else "") + (f", goal {goal}" if goal is not None else "")
        return out

    # ---------------------------------------------------------------- R-B8 diagnostics (lab, display only)
    def rb8_active(self):
        """R-B8 diagnostics run only when chosen, in the lab, while connected, and never while a Walk mode runs."""
        if self.rb8_chk is None or not self.settings_model.rb8_diagnostics:
            return False
        if self.worker is None or not self.worker.running:
            return False
        loop = self.farm.loop
        walking = loop is not None and loop.snapshot().running and self.settings_model.mode not in NO_KEY_MODES
        return not walking

    def _sync_rb8(self):
        """Exclusive recognition source: R-B8 on -> the engine's monster search off, and back. Idempotent.
        Review M-1: a native fault (this R-B8's own, or the process-wide latch, msbot.ui.farm_panel) stops it and it is
        never started again in this process."""
        from .farm_panel import latch_native_fault, native_fault
        fatal = getattr(self.rb8, "fatal", None) if self.rb8 is not None else None
        if isinstance(fatal, str) and fatal:
            latch_native_fault(fatal)
        on = self.rb8_active() and native_fault() is None
        ident = self.map_identity() if on else None
        self._rb8_map = ident["id"] if ident else None
        if self.engine is not None:              # F-13 completion: a Smart Patrol input run keeps it off (its R-B8)
            self.engine.monster_search = not on and not self.farm.monster_search_held()
        if on and (self.rb8 is None or not self.rb8.running):
            import os
            if self.rb8 is None:
                from pathlib import Path
                from rb8.diagnostics import DEFAULT_CATALOG, Diagnostics
                self.rb8 = Diagnostics(Path(os.environ.get("RB8_CATALOG", DEFAULT_CATALOG)), self.store.root / "rb8_cache")

            def frame():
                w = self.worker; r = w.latest() if w is not None else None
                return None if r is None or r.image is None else (r.image, r.obs.frame_id, r.obs.t,
                                                                  getattr(r, "capture_ms", None))
            # Session measurements and evidence frames are written only in development / lab while the session may
            # record (settings_model.diagnostic_recording), as before. Never in the release configuration
            # (msbot.release.may_write_screen_images): there R-B8 works in RAM and writes nothing.
            rec = bool(self.settings_model.diagnostic_recording) and release.may_write_screen_images()
            ev = rec and os.environ.get("MSBOT_RB8_EVIDENCE") == "1"   # validation launcher: evidence frames
            self.rb8.start(frame, lambda: self._rb8_map, interval_s=self.profile.monster_interval_s,
                           record_dir=self.store.root / "rb8_sessions" if rec else None,
                           evidence_every_s=2.0 if ev else None)
        elif not on and self.rb8 is not None and self.rb8.running:
            self.rb8.stop()

    def _sync_smart_patrol_dry(self):
        """Smart Patrol stage 1 (lab, READ-ONLY): with MSBOT_SMART_PATROL_DRY=1 and R-B8 diagnostics running, the
        controller runs on the live stream in its own thread and only LOGS its decisions (data/smart_patrol_runs/);
        nothing is sent, the farm loop and the overlay are not touched. Idempotent.
        Development / lab only: a release build never starts a recorder because a variable says so."""
        import os
        on = (os.environ.get("MSBOT_SMART_PATROL_DRY") == "1" and release.env_recorders_allowed()
              and self.geometry is not None and self.rb8 is not None and self.rb8.running)
        if on and self.sp_dry is None:
            from ..smart_patrol.live import DryRun
            self.sp_dry = DryRun(self.geometry.catalog, self.store.root / "smart_patrol_runs")
        if on and not self.sp_dry.running:
            self.sp_dry.start(lambda: self.worker.latest() if self.worker is not None else None,
                              lambda: self.rb8.latest() if self.rb8 is not None else None, lambda: self._rb8_map)
        elif not on and self.sp_dry is not None and self.sp_dry.running:
            self.sp_dry.stop()

    # ---------------------------------------------------------------- D1: the capture rate (user-approved 2026-12-08)
    def frames_wanted(self, reason, on):
        """A consumer other than a run that uses every frame (an open calibration, the Monster Wizard): the full rate
        while any reason is set. Applied at once."""
        (self._frames_wanted.add if on else self._frames_wanted.discard)(reason)
        self._sync_rate()

    def _frames_busy(self):
        """True while anything but a display uses the worker's frames: a Start in progress, a farm loop or Smart Patrol
        run (until its stop order is finished), the lab's R-B8 display or dry run, a calibration or the Monster Wizard."""
        farm = getattr(self, "farm", None)
        if farm is not None:
            if getattr(farm, "starting", False) or getattr(farm, "_sp", None) is not None:
                return True
            loop = getattr(farm, "loop", None)
            if loop is not None and loop.snapshot().running:
                return True
        if getattr(self.rb8, "running", False) is True or getattr(self.sp_dry, "running", False) is True:
            return True
        return bool(self._frames_wanted)

    def _sync_rate(self):
        """D1: the worker at engine.IDLE_FPS while only displays use its frames; C1: at the decision loop's rate while a
        paced Smart Patrol input run is the only user of its frames (_paced_run); else its full rate. Every poll,
        idempotent (a change is logged once). C2: a Smart Patrol run gets this worker's newest raw capture
        (VisionWorker.latest_capture, read by its R-B8 through SmartPatrolRun._rb8_source)."""
        w = self.worker
        if w is None or not w.running:
            return
        from ..smart_patrol.app_run import TICK_S, SmartPatrolRun
        loop = getattr(getattr(self, "farm", None), "loop", None)
        if isinstance(loop, SmartPatrolRun) and loop.newest_capture != w.latest_capture:
            loop.newest_capture = w.latest_capture
        if not self._frames_busy():
            w.set_idle(True)
        elif self._paced_run():
            w.set_paced(1.0 / TICK_S)
        else:
            w.set_idle(False)

    def _paced_run(self):
        """C1 (decision D-2, 0.1.3-perf1): True only while a Smart Patrol INPUT run is running after its start chain
        completed (no Start in progress, its registration start gate passed), it asked for pacing when it started (its
        switch MSBOT_RUN_PACED, SmartPatrolRun.paced) and nothing else uses every frame: no calibration or Monster Wizard
        (frames_wanted), no lab R-B8 display, no dry run. The start checks keep the full rate (full_rate_now, starting);
        the FarmLoop modes, the no-key run and every other consumer keep it as before."""
        farm = getattr(self, "farm", None)
        if farm is None or getattr(farm, "starting", False) or getattr(farm, "_sp", None) is None or self._frames_wanted:
            return False
        if getattr(self.rb8, "running", False) is True or getattr(self.sp_dry, "running", False) is True:
            return False
        from ..smart_patrol.app_run import INPUT_MODE, SmartPatrolRun
        loop = getattr(farm, "loop", None)
        if not isinstance(loop, SmartPatrolRun) or getattr(loop, "paced", False) is not True:
            return False
        snap = loop.snapshot()
        return bool(snap.running and snap.mode == INPUT_MODE and (snap.gate or {}).get("ok") is True)

    def full_rate_now(self, wait_s=FRESH_WAIT_S):
        """D1, FarmPanel.start_farm's first step: the full rate at once and, if the worker was idle, a wait of at most
        wait_s for one frame grabbed at that rate, so every start check and the run's first decision see frames as
        fresh as before D1. -> the newest result, or None."""
        w = self.worker
        if w is None or not w.running:
            return None
        r = w.latest()
        if not w.set_idle(False):
            return r
        r2 = w.wait_newer(r.obs.frame_id if r is not None else None, wait_s)
        if r2 is None:
            log.warning("capture: no frame at full rate within %.2f s - the start checks use the newest frame", wait_s)
        return r2 or w.latest()

    def _overlay_picture(self, r, loop=None, snap=None, present=False):
        """The ONE monster picture the overlay describes (its count and age in the HUD; the diagnostic view's rings),
        as a monster_source.MonsterView, or None (no picture yet). Display only: r.obs and the run are never changed.
        - A Smart Patrol input run: the RUN's latest R-B8 result from its snapshot - what its decisions use (F-13
          completion; the overlay never calls presented(): that measure belongs to the run's own log row).
        - Else the lab's R-B8 diagnostics result for this map (display only; while a Walk mode runs it is paused).
          present=True (the HUD shows its count and age, or the diagnostic view draws it) records its presentation
          age, as before.
        - Else the engine's list on this frame (what the farm loop decides on)."""
        from ..smart_patrol import monster_source as MS
        from ..smart_patrol.app_run import INPUT_MODE, SmartPatrolRun
        if isinstance(loop, SmartPatrolRun) and snap is not None and snap.running and snap.mode == INPUT_MODE:
            m = snap.monsters
            if not m:
                return None
            t = m.get("frame_t")
            return MS.MonsterView("rb8", m.get("status") in ("ok", "partial"), tuple(m.get("boxes") or ()),
                                  t if t is not None else MS.NO_PICTURE_T, m.get("frame", -1))
        res = self.rb8.latest() if self.rb8 is not None and self.rb8.running else None
        if res is None or res.map_id != self._rb8_map:
            return MS.from_engine(r.obs)
        if present:
            self.rb8.presented(res, time.monotonic())
        return MS.from_rb8(res)

    GEO_CLIENT = "cosmic"                                # the client of the title identity and the geometry layer

    def set_geometry(self, on):
        """Geometry toggle. Switching ON re-opens the catalog and regenerates its index if the files changed (refresh
        outside the per-frame path: toggle off/on, or `python -m tools.geometry_catalog build`)."""
        if self.geometry is None:
            return
        if on:
            from ..geometry_catalog import Catalog
            try:
                from ..map_titles import MapTitleStore           # + CONFIRMED user title calibrations (data_lab)
                self.geometry.catalog = Catalog.open(refresh=True, user_titles=MapTitleStore())
            except Exception:                                        # display only: never break the window
                log.exception("geometry catalog could not be refreshed - using the last index")
            self.geo_title.reset("geometry switched on")
        self.geometry.set_enabled(on)

    def calibrate_map_title(self):
        """Lab only, display only: the self-service map-title calibration dialog (msbot.map_titles). Since F-13
        completion the geometry exists in every configuration, so the lab rule is the window's own _titles_lab (after
        the release refusal, which keeps its own log line and message)."""
        if self._developer_only("Calibrate map title") or not self._titles_lab or self.geometry is None:
            return None
        try:                                     # the Map Calibration wizard (modern look): developer interface only
            from .modern.map_title_wizard import MapTitleWizard
        except ImportError as e:                 # the customer build ships no msbot.ui.modern (QFluentWidgets)
            log.warning("map title wizard unavailable: %s", e)
            P.warning("Calibrate map title", "The map title wizard is not part of this build: it belongs to the "
                      "developer interface (lab only). Nothing was changed.", self)
            return None
        from ..geometry_catalog import Catalog
        from ..map_titles import MapTitleStore
        store = MapTitleStore()
        try:
            self.geometry.catalog = Catalog.open(refresh=True, user_titles=store)
        except Exception:                                            # display only: keep the last index
            log.exception("geometry catalog could not be refreshed")

        def grab():
            r = self.worker.latest() if self.worker else None
            if r is None or r.image is None or r.obs.minimap is None:
                return None
            return r.image.copy(), r.obs.minimap.rect, time.monotonic()

        def changed():
            self.geometry.catalog.reload_titles(); self.geo_title.reset("map titles changed")
        dlg = MapTitleWizard(self.geometry.catalog, store, grab, client=self.GEO_CLIENT, on_change=changed, parent=self,
                             connect=self.start, connected=lambda: self.worker is not None and self.worker.running)
        dlg.exec()
        return dlg

    def titles_on(self):
        """F-13 completion: the live title identity runs for the Cosmic lab launcher or an identified Cosmic client
        (msbot.client), in every configuration; never for Classic or an unidentified client. The lab part is decided
        once, when the window is built (_titles_lab); the client part per call, since the client is identified only
        after connecting."""
        from .. import client as game_client
        return self.geo_title is not None and self.geometry is not None and (self._titles_lab or game_client.is_cosmic())

    def live_map(self):
        """F-13 completion, Smart Patrol's generic map identity (FarmPanel.sp_identity): (title status, map id - only
        when VERIFIED -, the ids that HAVE a recognition title) of the live title check, or None when it does not run
        (titles_on is False: Classic, not identified, or not connected)."""
        if not self.titles_on() or self.worker is None or not self.worker.running:
            return None
        from ..geometry_catalog import recognition_titles
        st = self.geo_title.state
        titled = frozenset(m for m, _ in recognition_titles(self.geometry.catalog, self.GEO_CLIENT))
        return st.status, (st.map_id if st.verified else None), titled

    def _observe_map(self, r):
        """The OBSERVED map identity (client, catalog map id) from the title check on every new picture (title_check
        throttles itself to CHECK_S), while titles_on(). Display, and since F-13 completion Smart Patrol's map identity
        (FarmPanel.sp_identity); the FarmLoop map guard does not use it."""
        if not self.titles_on():
            if self.geo_title is not None and self.geo_title.state.status != "NONE":
                self.geo_title.reset("not a Cosmic client")
            return
        mm = r.obs.minimap; rect = mm.rect if mm is not None else None
        if rect is None:
            self.geo_title.reset("minimap not found")                    # no minimap: nothing to identify
            return
        from ..geometry_catalog import recognition_titles                # D56: no map pack is loaded here
        self.geo_title.update(r.image, recognition_titles(self.geometry.catalog, self.GEO_CLIENT), rect)

    def map_observed(self):
        """{client, id, label, status, reason, geometry} of the observed map (titles_on: the lab or an identified Cosmic
        client), or None. id only when VERIFIED. Display only - not the selected setup, not a farming or safety
        decision."""
        if not self.titles_on():
            return None
        st, cat = self.geo_title.state, self.geometry.catalog
        mid = st.map_id if st.verified else None
        if mid is None:
            return {"client": self.GEO_CLIENT, "id": None, "label": None, "status": st.status, "reason": st.reason,
                    "geometry": None}
        from .. import map_names as MN
        return {"client": self.GEO_CLIENT, "id": mid, "status": st.status, "reason": st.reason,
                "label": cat.label(mid) if mid in cat.maps else MN.label(mid),
                "geometry": "VALID" if cat.has(mid) else "none"}

    startup_map = None                               # A1: the map recognised when the bot started, or None

    def set_startup_map(self, client, map_id, label, linked, chosen=False):
        """A1: record the start-up identity (MapSession). Display only - it is never a live observation.
        chosen=True (0.1.3): the user CHOSE the map by hand in the catalog chooser - recorded as "chosen by hand, not
        verified" and never shown as recognised (map_identity); Smart Patrol's own start checks decide."""
        import time
        self.startup_map = {"client": client, "id": map_id, "label": label, "linked": bool(linked),
                            "chosen": bool(chosen), "at": time.time()}

    def map_identity(self):
        """A1/A2: the ONE map identity every screen displays (lab), or None (Classic: no catalog identity).
        Connected (or a live observation exists): the live title check - an id only when VERIFIED, never a stale
        map. Not connected: the identity recognised at start-up (basis 'startup'), clearly not live.
        basis: 'live' | 'startup' | None. Display only - not the map guard, not the farm values.
        A map chosen by hand (startup_map "chosen") is never a recognised identity: only the live title check."""
        obs = self.map_observed()
        if obs is None:
            return None
        live = self.worker is not None and self.worker.running
        if obs["id"] or live or not self.startup_map or self.startup_map.get("chosen"):
            return dict(obs, basis="live" if obs["id"] else None, live=live)
        s = self.startup_map; cat = self.geometry.catalog
        return {"client": s["client"], "id": s["id"], "label": s["label"], "status": "STARTUP",
                "reason": "Recognised when the bot started - not observed live (Connect to check)",
                "geometry": "VALID" if cat.has(s["id"]) else "none", "basis": "startup", "live": False}

    def _geometry_for(self, r):
        """(drawable or None, status text) for the overlay, or None when the layer is off. Display only (D49/D50).
        Identity = the catalog's title templates for this client, confirmed by msbot.title_check (full brightness,
        all letters present, unique, 2 checks); the map pack, map guard and farm logic are not involved."""
        g = self.geometry
        if g is None or not g.enabled:
            return None
        mm = r.obs.minimap; rect = mm.rect if mm is not None else None
        st = self.geo_title.state                                        # updated by _observe_map for this picture
        d = g.update(st.map_id, st.verified, r.image, rect)
        why = f" (title: {st.status} {st.reason})" if g.status == "UNAVAILABLE" else ""
        name = f" - {g.catalog.label(st.map_id)}" if st.map_id else ""      # descriptive name only, not identity
        return d, f"map geometry: {g.status}{name} - {g.reason}{why}"

    def stop(self):
        if self.game_overlay is not None:
            self.game_overlay.hide()
        if getattr(self, "farm", None) is not None:
            self.farm.stop_farm("capture stopped")                         # never move without observations
        if self.worker:
            self.worker.stop(); log.info("stopped")
        if self.sp_dry is not None:
            self.sp_dry.stop()
        if self.rb8 is not None:
            self.rb8.stop()
        if self.geo_title is not None:
            self.geo_title.reset("not connected")                         # no live observation after Disconnect
        self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)

    def closeEvent(self, e):
        farm = getattr(self, "farm", None)
        if farm is not None:
            try:                        # 0.1.3-perf1 S1 L-1: no R-B8 preparation once the window closes (before stop)
                farm.shutdown()
            except Exception:           # never at the cost of the stop below (every key released)
                log.exception("close: the R-B8 preparation was not shut down (the stop goes on)")
        self.stop()
        if self.game_overlay is not None:
            self.game_overlay.close(); self.game_overlay.deleteLater(); self.game_overlay = None
        try:
            self.store.save_app(self._app_settings())
        except OSError:
            pass
        if farm is not None:
            farm.wait_rb8_preparation()  # S1 L-1: bounded (about 2 s), after the stop released every key
            farm.wait_push()             # the stop's phone push (a pending-key note) is not lost with the process
        super().closeEvent(e)

    # ------------------------------------------------------------------ calibration / diagnostics
    def _current_frame(self):
        r = self.worker.latest() if self.worker else None
        return None if r is None or r.image is None else r.image.copy()

    def calibrate(self):
        if self._developer_only("Calibration"):
            return None
        frame = self._current_frame()
        if frame is None and self.file_path:
            frame = FileSource(self.file_path, scale_to_game=self.scale_chk.isChecked()).grab().image
        if frame is None:
            P.info("Calibration", "Connect to the game first (Connect on the Dashboard) so there is a frame to "
                   "calibrate on.", self)
            return
        dlg = self.calibration_factory(self.profile, frame, grab_frame=self._current_frame, parent=self)
        self.frames_wanted("calibration", True)                     # D1: the capture's full rate while it is open
        try:
            ok = dlg.exec()
        finally:
            self.frames_wanted("calibration", False)
        if ok:
            try:
                self.profile = dlg.result_profile()
            except ValueError as e:
                P.warning("Calibrate", str(e), self); return
            if self.engine:
                self.engine.set_profile(self.profile)
            self.save_profile()
        return dlg

    def monster_wizard(self):
        """Semi-automatic monster calibration (box, fight 45 s, confirm). Needs the live capture; never sends input."""
        if self._developer_only("Monster Wizard"):
            return None
        if self.worker is None or not self.worker.running:
            P.info("Monster Wizard", "Connect to the game first (Connect on the Dashboard) so the wizard can see the game.", self); return None
        if getattr(self, "farm", None) is not None:
            self.farm.stop_farm("Monster Wizard opened")          # the user fights by hand: the bot must be idle
        from .monster_wizard import MonsterWizard
        dlg = (self.wizard_factory or MonsterWizard)(self.profile, self.worker.latest, parent=self)
        self.frames_wanted("monster wizard", True)                  # D1: the capture's full rate while it is open
        try:
            ok = dlg.exec()
        finally:
            self.frames_wanted("monster wizard", False)
        if ok and dlg.result_profile is not None:
            self.profile = dlg.result_profile
            if self.engine:
                self.engine.set_profile(self.profile)
            self.save_profile()
        return dlg

    def diagnostics(self):
        r = self.worker.latest() if self.worker else None
        if r is None:
            P.info("Startup checks", "Connect to the game first (Connect on the Dashboard).", self); return None
        checks = startup_checks(r.obs)
        mark = {True: "PASS", False: "FAIL", None: "n/a "}
        text = "\n".join(f"[{mark[p]}] {n}: {d}" for n, p, d in checks)
        room, full = release.recording_room(self.store.root) if self.settings_model.diagnostic_recording else (False, "")
        if room:                                               # a screenshot goes to disk only with recording consent
            folder = save_snapshot(self.store.root / "diagnostics", r.image, r.obs, checks)
            log.info("diagnostics snapshot saved to %s", folder)
            text += f"\n\nSnapshot saved to:\n{folder}"
        else:
            text += f"\n\nNo snapshot was saved ({full or 'diagnostic recording is off'})."
        P.info("Startup checks", text, self)
        return checks

    # ------------------------------------------------------------------ live update (UI thread, ~30 Hz)
    def poll(self):
        ps = self._poll_stats                     # measurement only: each part's wall time (POLL_STATS)
        ps.begin()
        self._drain_log(); ps.lap("drain_log")
        self.farm.refresh(); ps.lap("farm.refresh")
        self._sync_rate(); ps.lap("sync_rate")
        w = self.worker
        if w is None:
            ps.end(); return
        if not w.running and self.stop_btn.isEnabled():
            self.start_btn.setEnabled(True); self.stop_btn.setEnabled(False)
            self.state_label.setText(f"Capture stopped{': ' + w.error if w.error else '.'}")
        r = w.latest()
        if r is None or r.obs.frame_id == self._shown_id:
            if self.game_overlay is not None and self.game_overlay.stall_due():
                self._update_overlay(self._last, stalled=True)   # frames stall: a FRESH snapshot over the last
                #   observation (the run's own pause / stop text shows, the picture's age keeps counting; Overlay V2)
            ps.end(); return
        self._shown_id = r.obs.frame_id; self._last = r
        headless = self._headless()                 # A4: a never-shown controller draws no preview
        if headless == (getattr(w, "draw", None) is not None):
            w.draw = None if headless else self._draw_preview
        ps.lap("worker.latest")
        self._observe_map(r); ps.lap("observe_map")
        self._sync_rb8(); ps.lap("sync_rb8")
        self._sync_smart_patrol_dry(); ps.lap("sync_sp_dry")
        self._update_overlay(r); ps.lap("update_overlay")
        if not headless:
            self.view.set_image(r.annotated if r.annotated is not None else None)
        ps.lap("set_image")
        self._fill_table(r); ps.lap("fill_table")
        ps.end(frame=True)

    def poll_stats(self):
        """The latest POLL_STATS window (PollStats.last()), or None before the first one. Measurement only."""
        return self._poll_stats.last()

    def _fill_table(self, r):
        o, now = r.obs, time.monotonic()
        cap_ok = o.capture == CaptureStatus.OK
        self.state_label.setText(f"Frame {o.frame_id} | age {o.age(now) * 1000:.0f} ms | "
                                 + ("capture OK" if cap_ok else f"CAPTURE {o.capture.value}: {o.capture_detail}"))
        pl = o.player
        mon_val = f"{len(o.monsters)} " + ("(fresh)" if o.monsters_fresh else f"(cached from frame {o.monsters_frame_id}, "
                                                                            f"{o.monsters_age_s * 1000:.0f} ms old)")
        rows = [
            (f"{o.frame_size[0]}x{o.frame_size[1]}", o.capture.value, cap_ok, o.capture_detail),
            ({True: "yes", False: "NO", None: "n/a"}[o.foreground], "", o.foreground is not False, ""),
            (f"x={pl.x:.0f} feet_y={pl.feet_y:.0f} {pl.facing} conf {pl.confidence:.3f}" if pl else "-",
             o.player_status.value, o.player_status == Status.OK, o.player_detail),
            (mon_val if o.monsters_status != Status.SKIPPED else "-", o.monsters_status.value,
             o.monsters_status == Status.OK, self._monster_text(o)),
            (f"{o.minimap.source} {o.minimap.rect}" if o.minimap else "-", o.minimap_status.value,
             o.minimap_status == Status.OK and o.minimap.source != "previous", o.minimap_detail),
            (f"({o.marker[0]:.1f}, {o.marker[1]:.1f}) in minimap" if o.marker else "-", o.marker_status.value,
             o.marker_status == Status.OK, o.marker_detail),
            (f"{o.hp.percent:.1f}%" if o.hp else "-", o.hp_status.value, o.hp_status == Status.OK, o.hp_detail),
            (f"{o.mp.percent:.1f}%" if o.mp else "-", o.mp_status.value, o.mp_status == Status.OK, o.mp_detail),
            (f"{r.fps:.1f} FPS", "", True, " | ".join(f"{k} {v:.1f} ms" for k, v in o.timings_ms.items()) +
             f" | monster search: {'fast (verified)' if self.engine and self.engine.coarse_ok else 'full'}"),
        ]
        for i, (val, st, ok, det) in enumerate(rows):
            for j, txt in enumerate((val, st, det)):
                item = self.table.item(i, j)
                if item is None:
                    item = QTableWidgetItem(); self.table.setItem(i, j, item)
                if item.text() != str(txt):
                    item.setText(str(txt))
                item.setBackground(NEUTRAL if st in ("", "SKIPPED") else GOOD if ok else BAD)

    @staticmethod
    def _monster_text(o):
        items = ", ".join(f"{m.name} {m.facing[0].upper()} {m.confidence:.2f} @x{m.x:.0f}" for m in o.monsters[:8])
        return (o.monsters_detail + (" | " + items if items else "")).strip(" |")

    def _drain_log(self):
        for _ in range(200):
            try:
                self.log_view.appendPlainText(ui_queue.get_nowait())
            except queue.Empty:
                break
