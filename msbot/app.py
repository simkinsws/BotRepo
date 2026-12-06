"""Entry point: python -m msbot"""
import sys

from .capture import enable_dpi_awareness
from .config import ConfigStore
from .diagnostics import setup_logging


def main(argv=None):
    from .farm import release_guard
    release_guard.dispatch()                      # a frozen single-EXE build runs its key-release guard as this EXE
    enable_dpi_awareness()                        # before any window exists, so capture uses real pixels
    store = ConfigStore()
    setup_logging(store.root / "logs")
    from PySide6.QtWidgets import QApplication
    from .ui.main_window import MainWindow
    app = QApplication(sys.argv if argv is None else argv)
    from . import single_instance
    if not single_instance.acquire():             # never two bots sending keys (live: duplicate consoles)
        import logging
        logging.getLogger("msbot.ui").error("another MS Farm Bot is already running - this one exits")
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, "MS Farm Bot", "MS Farm Bot is already running.\n\nOnly one bot may run at a time "
                             "(two could both send keys). Use the open one, or close it first.")
        return 1
    from . import release
    release.migrate_user_data()                   # release, first start: copy the user's set-up (development: nothing)
    w = MainWindow(store)
    w.show()
    rc = app.exec()
    w.deleteLater(); app.processEvents()     # destroy Qt objects before interpreter shutdown (clean exit)
    del w
    return rc


if __name__ == "__main__":
    sys.exit(main())
