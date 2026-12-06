"""Entry point of the MODERN UI prototype: python -m msbot.modern_app   (run_modern.cmd, test environment .venv-ui)

Same flow and data as the map-library version (run_maps.cmd): choose your map, then the bot - but the bot window is
the redesigned one. The classic window keeps running hidden as the controller and stays available as a fallback."""
import os
import logging
import sys


def main(argv=None):
    from .farm import release_guard
    release_guard.dispatch()                      # a frozen single-EXE build runs its key-release guard as this EXE
    from . import release                         # beside the program from source; the per-user folder in release
    os.environ["MSBOT_DATA_DIR"] = str(release.data_root() / ("data_lab" if os.environ.get("MSBOT_LAB") == "1" else "data_maps"))
    from .capture import WindowSource, enable_dpi_awareness
    from .diagnostics import setup_logging
    from . import maplib
    enable_dpi_awareness()
    store = maplib.user_store()
    setup_logging(store.root / "logs")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from .ui import react_preview
    react_preview.prepare()                    # opt-in read-only React preview (MSBOT_REACT_PREVIEW); else nothing
    app = QApplication(sys.argv if argv is None else argv)
    from .ui.modern import theme
    theme.apply(app)
    from . import single_instance
    if not single_instance.acquire():
        QMessageBox.critical(None, "MS Farm Bot", "MS Farm Bot is already running.\n\nOnly one bot may run at a time.")
        return 1
    release.migrate_user_data()                   # release, first start: copy the user's set-up (development: nothing)
    from .maps_app import prepare_data
    if not prepare_data(store):
        return 1
    settings, old = store.load_app(), maplib.old_store()
    if not settings.get("ntfy_topic") and old is not None and old.load_app().get("ntfy_topic"):
        settings["ntfy_topic"] = old.load_app()["ntfy_topic"]; store.save_app(settings)
    src = WindowSource(settings.get("window_title", "MapleStory"))

    def grab():
        f = src.grab()
        return f.image if f.ok else None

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
            if not react_preview.primary():
                w.show()
            self.preview = react_preview.open_preview(w)      # None unless opted in; read-only, closes with w
            if self.preview is None and not w.isVisible():
                w.show()                                      # React could not open: the Qt window is the fallback

    catalog = None
    if maplib.lab_mode():                         # Cosmic lab: start-up identity = client-scoped catalog map id
        try:
            from . import geometry_catalog as GC
            from .map_titles import MapTitleStore
            catalog = GC.Catalog(GC.ROOT, user_titles=MapTitleStore())
        except Exception as e:                    # a broken catalog never blocks the start: pack titles as before
            logging.getLogger("msbot.ui").warning("map catalog unavailable at start-up (%s) - pack titles used", e)
    from . import character_profile as CP          # step 4: one character profile, independent of maps
    CP.migrate(store, old)
    session = ModernSession(store, maplib.load_packs() + [maplib.unknown_pack()], grab=grab, old_store=old,
                            catalog=catalog, client="cosmic" if catalog is not None else None)
    if not session.start():
        return 0
    rc = app.exec()
    if session.window is not None:
        session.window.deleteLater(); app.processEvents()
    return rc


if __name__ == "__main__":
    sys.exit(main())
