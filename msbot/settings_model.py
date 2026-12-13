"""UI-independent SETTINGS MODEL (UI architecture phase 3, user-approved 2026-11-27).

The session settings the user chooses in a UI, held once, without Qt:
- mode (Smart Patrol, the customer mode; development / lab also Practice / Walk only / Walk + attack and the no-key
  Smart Patrol run);
- "I'm watching the game";
- detection overlay and map geometry display;
- attack key, attack range, platform tolerance;
- phone alert channel;
- the game client (Automatic / Cosmic / Classic; saved by msbot.client).

The controller (FarmPanel / MainWindow) reads these values from here. The existing Qt widgets are BOUND to the
model (msbot/ui/settings_binding.py) and remain the only writers: a widget change updates the model synchronously,
so every value the controller reads is exactly what the widget shows, as before.

What did not change:
- The safety logic (S1, D47, emergency stop / F12, map guard, Lie Detector, HP guard) and every start gate: only
  where the values are read from.
- Farming edges stay in FarmConfig (the profile's saved farm settings).
- React stays read-only: nothing outside the Qt widgets writes here (phase 5 would need its own approval).

Threads:
- set() / subscribe() only on the owner thread (the Qt main thread). Subscribers update widgets, so they run there.
- get(), values() and attribute reads work from any thread.
- A failing subscriber is logged and skipped."""
import logging
import threading

log = logging.getLogger("msbot.settings")

MODES = ("dry_run", "movement_only", "attack", "smart_patrol", "smart_patrol_dry")
# F-13 slice 1 (2026-12-07, user): Smart Patrol is the SINGLE customer mode. Practice, Walk, Walk + attack and the
# no-key Smart Patrol run are internal development / lab tools: the release configuration accepts only CUSTOMER_MODES.
# F-13 completion: "smart_patrol" runs with game input through every gate of FarmPanel.start_farm (the lab verification
# included, in every configuration).
CUSTOMER_MODES = ("smart_patrol",)
SMART_PATROL_MODES = ("smart_patrol", "smart_patrol_dry")
NO_KEY_MODES = ("dry_run", "smart_patrol_dry")        # never send a key (no input gate, no guard, no keyboard)
INPUT_MODES = ("movement_only", "attack", "smart_patrol")   # go through every existing input gate


def mode_allowed(v):
    """A known mode that this configuration offers: release (msbot.release.is_release) -> CUSTOMER_MODES only;
    development / lab -> every mode."""
    if v not in MODES:
        return False
    from . import release
    return v in CUSTOMER_MODES or not release.is_release()


def start_mode():
    """The mode a new session starts in: Smart Patrol in the release configuration, Practice in development."""
    from . import release
    return CUSTOMER_MODES[0] if release.is_release() else "dry_run"


def _is_bool(v):
    return isinstance(v, bool)


def _int_in(lo, hi):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _sp_minutes(v):
    """0.1.6 D-1: a whole number of minutes in the app run's own range (msbot.smart_patrol.app_config: 1-300 minutes,
    no unlimited mode); anything else - 0, 301, a decimal, a bool, text - is refused."""
    from .smart_patrol.app_config import MAX_SECONDS, MIN_SECONDS
    return _int_in(int(MIN_SECONDS // 60), int(MAX_SECONDS // 60))(v)


# name -> (validator, default). Ranges are the existing widget ranges (FarmPanel spin boxes).
SPEC = {
    "mode": (mode_allowed, "dry_run"),      # the start value is start_mode() (release: "smart_patrol")
    "watching": (_is_bool, False),
    "overlay": (_is_bool, True),
    "geometry": (_is_bool, False),
    "rb8_diagnostics": (_is_bool, False),   # lab: overlay monster boxes from R-B8 (display only), engine search off
    "attack_key": (lambda v: isinstance(v, str) and v != "", "z"),
    "attack_range_px": (_int_in(5, 600), 120),
    "platform_tol_px": (_int_in(0, 100), 12),
    "alert_topic": (lambda v: isinstance(v, str), ""),
    # F-13 completion (2026-12-07): the Smart Patrol session settings (msbot.smart_patrol.app_config.RunRequest). The
    # defaults ARE the validated lab configuration (B19): every capability on, 5 minutes. Switching one off is the
    # user's explicit choice and is named in the Start confirmation and the summary. The HP potion key and level live
    # in the map's settings (msbot.map_settings), the source the run reads; MP potions are never settable here.
    # 0.1.6 D-1: 1-300 whole minutes (app_config), the default stays 5.
    "sp_minutes": (_sp_minutes, 5),
    "sp_combat": (_is_bool, True),
    "sp_hp_potions": (_is_bool, True),
    "sp_native": (_is_bool, True),
    "sp_stand_jump_grab": (_is_bool, True),
    "sp_located_walk": (_is_bool, True),
    # Which game client: "auto" (by the game window's size: 800x600 Cosmic, 1366x768 Classic) or the user's manual
    # choice. The rule, its persistence (config.json) and the binding are msbot.client (CHOICES, bind); this entry only
    # holds the value for the pages. It decides how the game looks, never whether input is allowed.
    "game_client": (lambda v: v in ("auto", "cosmic", "classic"), "auto"),
    # May this session write diagnostic recordings to disk (screenshots, frame crops, session measurements)?
    # Never saved to a file. Its start value comes from msbot.release.recording_default(): True in the development /
    # lab configuration (recordings as before). In the customer / release configuration it is False and nothing can
    # switch it on (see _check; user decision 2026-12-07). The bare default here is the privacy-preserving one.
    "diagnostic_recording": (_is_bool, False),
}


class SettingsModel:
    def __init__(self, **initial):
        self._owner = threading.get_ident()
        self._lock = threading.Lock()
        self._v = {k: d for k, (_, d) in SPEC.items()}
        self._v["mode"] = start_mode()
        self._subs = {}
        self._next = 0
        for k, v in initial.items():
            self._check(k, v); self._v[k] = v

    @staticmethod
    def _check(name, value):
        if name not in SPEC:
            raise KeyError(f"unknown setting {name!r}")
        if not SPEC[name][0](value):
            raise ValueError(f"invalid value for {name}: {value!r}")
        if name == "diagnostic_recording" and value is True:
            # Customer / release configuration: never on - no start value, source, saved file, page command, widget
            # binding or environment variable can switch it on. Development / lab: unrestricted, as before.
            from . import release
            if not release.may_write_screen_images():
                raise PermissionError(f"diagnostic recording is off: {release.NO_SCREEN_IMAGES}")

    def get(self, name):
        with self._lock:
            return self._v[name]

    def __getattr__(self, name):
        if name in SPEC:
            return self.get(name)
        raise AttributeError(name)

    def values(self):
        """A copy of all settings (any thread)."""
        with self._lock:
            return dict(self._v)

    def set(self, name, value, source=None):
        """Change one setting; returns True if it changed. Invalid values raise and change nothing.
        'diagnostic_recording' = True raises PermissionError in the release configuration, whatever the source."""
        if threading.get_ident() != self._owner:
            raise RuntimeError("SettingsModel.set must be called on the thread that created it (Qt main thread)")
        self._check(name, value)
        with self._lock:
            if self._v[name] == value and type(self._v[name]) is type(value):
                return False
            self._v[name] = value
        for token, cb in list(self._subs.items()):
            try:
                cb(name, value, source)
            except Exception:
                log.exception("settings subscriber %s failed (skipped)", token)
        return True

    def subscribe(self, callback):
        """callback(name, value, source) after every change (owner thread). Returns a token."""
        if threading.get_ident() != self._owner:
            raise RuntimeError("SettingsModel.subscribe must be called on the owner thread")
        self._next += 1; self._subs[self._next] = callback
        return self._next

    def unsubscribe(self, token):
        self._subs.pop(token, None)
