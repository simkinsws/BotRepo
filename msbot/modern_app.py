"""Entry point of the CUSTOMER interface: python -m msbot.modern_app   (run_modern.cmd; the frozen build's
ENTRY_MODULE, release_build/msbot_entry.py)

V1 (2026-12-07): the React shell (msbot/ui/shell): sign in (the account, every configuration), choose your map, then
the bot, in ONE window with the React build (msbot/ui/web, built from webui/ with `npm run build`). The classic
controller window runs hidden behind it. Same flow and data as the map-library version (run_maps.cmd).
The M9 start hook (msbot.update.startup.on_application_start) runs once, after the single-instance lock and the data
preparation, before any window.

- Release / frozen build: the React shell only. A missing web build is a native error box and exit code 1.
  msbot.ui.modern and QFluentWidgets are never imported.
- Development (from source): the React shell when the web build exists (MSBOT_REACT_PREVIEW may name another build
  folder). The former QFluentWidgets window only behind the developer switch MSBOT_LEGACY_QT_UI=1 (LEGACY_ENV),
  never in a release build."""
import logging
import os
import sys
import threading

from .branding import PRODUCT_NAME

LEGACY_ENV = "MSBOT_LEGACY_QT_UI"            # development only: "1" runs the former QFluentWidgets window
CUSTOMER_UI_ENV = "MSBOT_CUSTOMER_UI"        # source-only: the customer React shell, never the legacy Qt window
TITLE = PRODUCT_NAME                         # display only (msbot.branding)


def legacy_requested(env=None):
    """The developer switch: from source only; a release build ignores it."""
    from . import release
    env = os.environ if env is None else env
    return env.get(LEGACY_ENV, "").strip() == "1" and not release.is_release(env)


def customer_ui_requested(env=None):
    """True only for the source-only customer React presentation flag."""
    from . import release
    env = os.environ if env is None else env
    return release.customer_ui(env)


def _start_up(argv):
    """What every interface does first: the guard dispatch, the data folder, logging. -> store"""
    from .farm import release_guard
    release_guard.dispatch()                      # a frozen single-EXE build runs its key-release guard as this EXE
    from . import release                         # beside the program from source; the per-user folder in release
    os.environ["MSBOT_DATA_DIR"] = str(release.data_root() / ("data_lab" if release.lab_mode() else "data_maps"))
    from .capture import enable_dpi_awareness
    from .diagnostics import setup_logging
    from . import maplib
    enable_dpi_awareness()
    store = maplib.user_store()
    setup_logging(store.root / "logs")
    from . import client as game_client
    game_client.load(store)                       # the saved game client choice (Automatic / Cosmic / Classic)
    return store


def _process_diagnostics(store):
    """0.1.3 stability (user-approved 2026-12-08): the fault handler's crash log + the UI stall log (text only), and
    OpenCV's own pool capped (msbot.diagnostics). Fail-soft: neither ever blocks the start."""
    from .diagnostics import enable_crash_log, limit_opencv_threads
    enable_crash_log(store.root / "logs")         # a fatal native error writes every thread's Python stack
    limit_opencv_threads()                        # OpenCV's own pool: 1 thread above 4 (D-7 (a); CPU; results unchanged)


def _prepare_session(store):
    """Single instance, the release data migration, the backup, the phone channel, the game window, the catalog.
    -> (grab, old_store, catalog) or None (a native message was shown)."""
    from . import maplib, release, single_instance
    from .capture import WindowSource
    from .ui import prompts
    if not single_instance.acquire():
        prompts.native_message(TITLE, f"{PRODUCT_NAME} is already running.\n\nOnly one bot may run at a time.")
        return None
    _process_diagnostics(store)                   # after the lock: a refused second start writes nothing
    release.migrate_user_data()                  # release, first start: copy the user's set-up (development: nothing)
    from .maps_app import prepare_data
    if not prepare_data(store):                   # its own native message
        return None
    settings, old = store.load_app(), maplib.old_store()
    if not settings.get("ntfy_topic") and old is not None and old.load_app().get("ntfy_topic"):
        settings["ntfy_topic"] = old.load_app()["ntfy_topic"]; store.save_app(settings)
    src = WindowSource(settings.get("window_title", "MapleStory"))

    def grab():
        f = src.grab()
        return f.image if f.ok else None

    catalog = startup_catalog()
    from . import character_profile as CP          # step 4: one character profile, independent of maps
    CP.migrate(store, old)
    return grab, old, catalog


def startup_catalog():
    """The geometry catalog of the start-up map identity, or None (a broken catalog never blocks the start: the pack
    titles as before).
    - Cosmic lab launcher: with the lab's own title calibrations (MapTitleStore), unchanged.
    - Every other build (release 0.1.3: installed included): READ-ONLY - the generated index as shipped, no index
      refresh, no user title source (as FarmPanel._sp_catalog opens it). It is used only when the first game picture
      identifies a Cosmic client (MapSession.cosmic_catalog); Classic keeps the pack titles."""
    from . import maplib
    try:
        from . import geometry_catalog as GC
        if maplib.lab_mode():                     # Cosmic lab: start-up identity = client-scoped catalog map id
            from .map_titles import MapTitleStore
            return GC.Catalog(GC.ROOT, user_titles=MapTitleStore())
        return GC.Catalog(GC.ROOT)
    except Exception as e:
        logging.getLogger("msbot.ui").warning("map catalog unavailable at start-up (%s) - pack titles used", e)
        return None


def startup_client(catalog):
    """The client the start-up check is given: Cosmic for the lab launcher (as before); None elsewhere - the first game
    picture decides (msbot.client), so Classic keeps the pack path."""
    from . import maplib
    return "cosmic" if catalog is not None and maplib.lab_mode() else None


def missing_build_text(folder, release_build):
    if release_build:
        return f"The {PRODUCT_NAME} interface is missing from this installation.\n\nReinstall {PRODUCT_NAME}."
    return (f"The React interface was not found in {folder}.\n\nBuild it with `npm run build` in webui/ "
            f"(development), or set {LEGACY_ENV}=1 for the former developer window.")


def warm_keys_catalog():
    """INV-75: load the Keyboard Mapping layout, catalog and icon art once, OFF the UI thread, at start-up.

    The first keys.catalog request (the Keyboard Mapping page, the Wizard's key step; allowed during a run) otherwise
    pays the cold icon load on the UI thread (portable S2, 2026-12-10: UI_STALL 1.33 s in character_keys.load_icon_art,
    above the 0.75 s safety heartbeat). Only fills character_keys' lru_caches: no behaviour, safety or threshold
    change. A failure is logged and the next use loads as before (lru_cache keeps no exception). Never raises."""
    def run():
        try:
            from . import character_keys as CK
        except Exception as e:
            logging.getLogger("msbot.ui").warning("keys catalog warm-up failed (%s); it loads at first use",
                                                  type(e).__name__)
            return
        for part in (CK.layout, CK.catalog, CK.icon_art):         # each on its own: one failure never skips the rest
            try:
                part()
            except Exception as e:
                logging.getLogger("msbot.ui").warning("keys catalog warm-up: %s failed (%s); it loads at first use",
                                                      part.__name__, type(e).__name__)
    t = threading.Thread(target=run, name="keys-warm", daemon=True)
    t.start()
    return t


def main(argv=None):
    if legacy_requested() and not customer_ui_requested():
        return _run_legacy(argv)
    store = _start_up(argv)
    prepared = _prepare_session(store)            # single instance, data backup (native messages: no window yet)
    if prepared is None:
        return 1
    grab, old, catalog = prepared
    from . import maplib, release
    from .ui import prompts
    from .ui.shell import host
    folder = host.build_dir()
    if not host.available(folder):
        prompts.native_message(TITLE, missing_build_text(folder, release.is_release()))
        return 1
    from .update.startup import on_application_start
    on_application_start()            # M9 G-1: sweep stale update staging; the start is recorded at readiness (update.ready); never raises
    host.prepare()                               # Qt WebEngine before the QApplication; the page's heap cap
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv if argv is None else argv)
    from .ui import farm_panel
    farm_panel.PREPARE_RB8 = True                 # 0.1.3-perf1 S1: the Smart Patrol run's R-B8 prepared off the UI thread
    from .ui.shell.session import ShellSession
    shell = host.ReactShell(folder, lab=maplib.lab_mode())
    session = ShellSession(shell, store, maplib.load_packs() + [maplib.unknown_pack()], grab=grab, old_store=old,
                           catalog=catalog, client=startup_client(catalog),
                           customerPresentation=release.customer_presentation())
    warm_keys_catalog()                           # INV-75: the cold icon load never on the UI thread
    shell.when_entitled(session.start)            # after the account screens: the start-up map check, then the bot or
                                                  # the chooser (in the shell)
    shell.show()
    rc = app.exec()
    from .diagnostics import stall_watch_stop
    stall_watch_stop()                            # closing may block the UI thread: no stall dump for it
    if session.window is not None:
        session.window.deleteLater(); app.processEvents()
    return rc


def _run_legacy(argv=None):
    """DEVELOPMENT ONLY (LEGACY_ENV): the former QFluentWidgets window, as before V1. Never in a release build."""
    from . import release
    if release.is_release():                      # belt and braces: legacy_requested() already refuses it
        raise SystemExit("the developer interface is not available in a release build")
    store = _start_up(argv)
    prepared = _prepare_session(store)
    if prepared is None:
        return 1
    grab, old, catalog = prepared
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv if argv is None else argv)
    from .ui.modern import theme                  # QFluentWidgets: developer interface only
    theme.apply(app)
    from . import maplib
    from .maps_app import MapSession
    from .ui.modern.window import ModernWindow

    class ModernSession(MapSession):
        def make_chooser(self):
            from .ui.modern.dialogs import ModernMapChooser
            return ModernMapChooser(self.store, self.packs, grab=self.grab, old_store=self.old_store)

        def open_window(self, pack):
            self.pack = pack
            w = ModernWindow(self.store)
            w.setWindowTitle(("[COSMIC LAB] " if maplib.lab_mode() else "") + f"MS Farm Bot - {pack.shown_name}")
            w.set_map(f"Map: {pack.name} ({pack.region})" + (maplib.DRAFT_SUFFIX if pack.draft else ""), self.change_map)
            self.apply_identity(w.classic)
            self.window = w
            w.show()

    if not maplib.lab_mode():
        catalog = None                            # the former developer window: the catalog only in the lab, as before
    session = ModernSession(store, maplib.load_packs() + [maplib.unknown_pack()], grab=grab, old_store=old,
                            catalog=catalog, client="cosmic" if catalog is not None else None)
    if not session.start():
        return 0
    rc = app.exec()
    from .diagnostics import stall_watch_stop
    stall_watch_stop()
    if session.window is not None:
        session.window.deleteLater(); app.processEvents()
    return rc


if __name__ == "__main__":
    sys.exit(main())
