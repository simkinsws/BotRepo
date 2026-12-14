"""Which game client the bot is looking at: Cosmic (800x600 window) or Classic (1366x768 window). ONE rule for the
whole core (user, 2026-12-07: one installer, one launcher, one UI and one core serve both clients).

client() -> "cosmic" | "classic" | None (not known yet), resolved on every call in this order:
  1. the developer lab launcher forces Cosmic, exactly as before (lab_forced(): msbot.release.lab_mode, the one
     lab-mode rule - an installed build is never lab mode, so there the client is always 2. or 3.);
  2. the user's manual choice (Settings, "Game client": Cosmic or Classic);
  3. automatic: the game window's CLIENT size as the capture layer last measured it (capture.WindowSource.grab calls
     observe(); no second window search): 800x600 = Cosmic, 1366x768 = Classic. Any other size, no window yet, or the
     window gone: None.

Readers use variant(): client(), or the safe default "classic" (today's behaviour) while the client is not known.
Cosmic is never guessed.

What this module decides: how the game LOOKS - the minimap marker style and the minimap title set. What it never
decides (identification is not authorization): game input and its authorization, the Dry-run read-only rules, the
data folder, the lab-only library entries and the Unknown map's species merge, the lab window title, lab tools. Those
keep reading the lab rule themselves, unchanged.

The manual choice is saved in the data folder's config.json ("game_client"), written only by save() (see
msbot.config.OWN_APP_KEYS). load(store) restores it at start; bind(model, store) connects the settings model.

Threads: observe() runs on the capture thread, the setters on the UI thread; each value is ONE atomic assignment and
reads work from any thread. Cheap: a few lookups per call, so readers call it per frame."""
import logging

from . import release
from .config import CLASSIC_SIZE, COSMIC_SIZE

log = logging.getLogger("msbot.client")

COSMIC, CLASSIC, AUTO = "cosmic", "classic", "auto"
CHOICES = (AUTO, COSMIC, CLASSIC)          # the manual setting: Automatic / Cosmic (800x600) / Classic (1366x768)
DEFAULT = CLASSIC                          # what readers do while the client is not known: today's Classic behaviour
BY_SIZE = {tuple(COSMIC_SIZE): COSMIC, tuple(CLASSIC_SIZE): CLASSIC}
KEY = "game_client"                        # config.json key and settings-model name of the manual choice
NAMES = {COSMIC: "Cosmic", CLASSIC: "Classic"}

_manual = AUTO                             # the user's choice (load / set_manual / save)
_size = None                               # (w, h) of the game window's client area, last measured; None = unknown


def lab_forced():
    """True when the developer lab launcher runs this process (a development checkout; never an installed build):
    Cosmic, as before. The one lab reader of this module: msbot.release.lab_mode, the one lab-mode rule."""
    return release.lab_mode()


def observe(size):
    """The capture layer measured the connected game window's client area: (w, h), or None (no window / unknown)."""
    global _size
    _size = None if size is None else (int(size[0]), int(size[1]))


def measured():
    return _size


def manual():
    return _manual


def set_manual(choice):
    """The user's choice in this process (not saved: see save)."""
    global _manual
    if choice not in CHOICES:
        raise ValueError(f"unknown game client choice {choice!r}: expected one of {', '.join(CHOICES)}")
    _manual = choice


def client():
    """'cosmic' | 'classic' | None (not known yet): lab launcher, then the manual choice, then the window size."""
    if lab_forced():
        return COSMIC
    m = _manual
    if m != AUTO:
        return m
    return BY_SIZE.get(_size)


def source():
    """Where client() came from: 'lab' | 'manual' | 'automatic', or None while the client is not known."""
    if lab_forced():
        return "lab"
    if _manual != AUTO:
        return "manual"
    return "automatic" if BY_SIZE.get(_size) is not None else None


def variant():
    """What the game looks like for the readers: client(), or DEFAULT (Classic, as before) while it is not known."""
    return client() or DEFAULT


def is_cosmic():
    return variant() == COSMIC


def calibration_client():
    """0.1.7 C1: whose calibration (msbot.config per-client values: HP / MP bars, minimap area, character search
    area - absolute window pixels) the readers use: client(), or Cosmic (config.LEGACY_CLIENT: the profile's own fields,
    exactly what every build before 0.1.7 used) while the client is not known. Unlike variant() it never picks Classic
    by default: a not-identified client keeps the earlier values, an identified Classic client gets ONLY its own."""
    return client() or COSMIC


def describe():
    """For status displays: the identified client, where it came from, the user's choice and the measured size."""
    c, size = client(), _size
    return {"client": c, "source": source(), "choice": _manual, "size": list(size) if size else None,
            "variant": c or DEFAULT, "label": NAMES.get(c, "Not identified yet")}


# ------------------------------------------------------------------ the saved manual choice
def load(store):
    """Restore the saved choice from the data folder (start-up). An unknown value is ignored: Automatic."""
    v = store.load_app().get(KEY, AUTO)
    if v not in CHOICES:
        log.warning("game client setting %r in %s ignored: Automatic", v, store.root / "config.json")
        v = AUTO
    set_manual(v)
    return v


def save(store, choice):
    """Change and save the choice (config.json, with the other app settings)."""
    set_manual(choice)
    store.set_app_value(KEY, choice)
    log.info("game client: %s (%s)", choice, describe()["label"])


def bind(model, store):
    """Connect a settings model (msbot.settings_model, name KEY) to the saved choice: the model starts with it, and a
    change of the model (a page command, a widget) is saved. Call on the model's owner thread. Returns the token."""
    model.set(KEY, load(store), source=__name__)

    def changed(name, value, src):
        if name == KEY and src != __name__:
            save(store, value)
    return model.subscribe(changed)
