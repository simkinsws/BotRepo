"""Entry point of the map-library version: python -m msbot.maps_app  (run_maps.cmd)

Same bot as `python -m msbot`, but it starts with 'choose your map', has a 'Change map...' button, and keeps its own
data in data_maps/. The old launcher (run.cmd) and its data/ folder are not touched; on first use the character is
copied from the old data folder's active profile."""
import logging
import os
import sys

import numpy as np

log = logging.getLogger("msbot.ui")


def unsaved_changes(store, p):
    """True when the bot window's profile differs from what is saved (calibration not saved yet)."""
    saved, err = store.load_profile(p.name)
    if err or saved != p or set(saved.templates) != set(p.templates):
        return True
    return any(saved.templates[k].shape != v.shape or not np.array_equal(saved.templates[k], v)
               for k, v in p.templates.items())


def hide_profile_switch(w):
    """Map-library windows: the map IS the profile. Switching profiles by hand (no map check) is hidden; only
    'Change map...' (which checks the minimap title) changes it. The classic run.cmd window keeps its dropdown."""
    from PySide6.QtWidgets import QLabel, QPushButton
    w.profile_box.hide()
    for x in w.centralWidget().findChildren(QLabel):
        if x.text() == "Profile:":
            x.hide()
    for x in w.centralWidget().findChildren(QPushButton):
        if x.text() == "New...":
            x.hide()


def prepare_data(store, parent=None):
    """Back the data folder up once before the global-library storage is first used (msbot.migrate). False = the
    backup failed: tell the user and do not open a map (nothing was changed)."""
    from . import migrate
    try:
        migrate.backup_once(store.root)
        return True
    except OSError as e:
        logging.getLogger("msbot.maps").error("data backup failed: %s", e)
        from .ui import prompts                   # before any window exists: a native message box
        from .branding import PRODUCT_NAME
        prompts.native_message(PRODUCT_NAME, "Your setup could not be backed up before this update, so the bot will "
                               f"not start.\n\n{e}\n\nFree some disk space and start the bot again. Nothing was "
                               "changed.")
        return False


class MapSession:
    """Chooser -> bot window -> 'Change map...' (stop everything, back to the chooser) -> bot window ..."""

    def __init__(self, store, packs, grab=None, old_store=None, window_factory=None, ask_save=None, catalog=None,
                 client=None):
        """catalog + client (Cosmic lab): the start-up map check identifies the client-scoped CATALOG map id (catalog
        titles + calibrations; no map pack needed). catalog without client (release 0.1.3, every build outside the
        lab): the same catalog check once the first game picture identifies a Cosmic client (msbot.client); 0.1.7 (T2):
        a Classic client, the catalog's verified Classic titles; a client not identified: the pack titles. Without a
        catalog: the pack titles, unchanged."""
        from .ui.main_window import MainWindow
        self.store, self.packs, self.grab, self.old_store = store, packs, grab, old_store
        self.catalog, self.client = catalog, client
        self.identity = None                        # (client, map id, label, linked pack id or None) once recognised
        self.window_factory = window_factory or MainWindow
        self.ask_save = ask_save                    # tests: callable(text) -> "save" | "discard" | "cancel"
        self.window = None; self.pack = None

    start_note = None
    identity_chosen = False      # 0.1.3: the identity was CHOSEN BY HAND (never verified), not recognised from a title
    catalog_flow = False         # 0.1.3: this session identified a Cosmic client outside the lab (the catalog path)

    @staticmethod
    def _show_note(ch, note):
        from PySide6.QtWidgets import QLabel
        lbl = QLabel(note); lbl.setWordWrap(True); lbl.setObjectName("startNote")
        lbl.setStyleSheet("color: #F5B94A; padding: 6px 2px;")
        lay = ch.layout()
        if lay is not None and hasattr(lay, "insertWidget"):
            lay.insertWidget(0, lbl)
        ch.start_note_label = lbl

    def make_chooser(self):                         # replaceable in tests
        from .ui.map_chooser import MapChooser
        return MapChooser(self.store, self.packs, grab=self.grab, old_store=self.old_store)

    START_TRIES, START_GAP_S = 6, 0.5               # F2: up to ~3 s of pictures before asking the user

    def start(self):
        """Phase 3 start-up: open the map the game shows without asking (known title -> its pack). F2: the title is
        checked on up to START_TRIES pictures (every score is logged); if no known title is recognised - or there is
        no game picture - the chooser opens with the reason (Unknown map stays selectable there). 'Change map' always
        shows the chooser."""
        pack = self.auto_pack()
        if pack is None:
            return self.choose(note=self.start_note)
        from . import maplib
        maplib.build_profile(self.store, pack, old_store=self.old_store)
        s = self.store.load_app(); s["active_profile"] = pack.id; self.store.save_app(s)
        log.info("map identified automatically: %s", pack.label)
        self.open_window(pack)
        return True

    def cosmic_catalog(self):
        """Release 0.1.3: True when this session uses the geometry catalog for a Cosmic client outside the lab launcher
        - a catalog is open and msbot.client identifies Cosmic (the game window's 800x600 picture, or the user's
        Settings choice). The lab launcher keeps its own path (client given at start, its pack chooser); Classic and a
        client not identified yet keep the pack path."""
        from . import client as game_client
        from . import maplib
        return (self.catalog is not None and not maplib.lab_mode()
                and game_client.client() == game_client.COSMIC)

    def classic_catalog(self):
        """0.1.7 (T2): True when this session checks the catalog's VERIFIED Classic titles - a catalog is open, not the
        lab launcher, and msbot.client identifies Classic (the 1366x768 window, or the user's Settings choice). Only the
        maps verified offline for Classic have a Classic catalog title (geometry_catalog titles/classic); any other
        Classic map stays unrecognised and the user chooses it - never guessed from a pack title or another client's."""
        from . import client as game_client
        from . import maplib
        return (self.catalog is not None and not maplib.lab_mode()
                and game_client.client() == game_client.CLASSIC)

    def auto_pack(self):
        """The pack to open, or None with self.start_note set (-> the chooser). Bounded retries; pictures only.
        Catalog path (self.catalog + self.client, the lab): see _catalog_pack. Release 0.1.3, every build outside the
        lab: once a picture identifies a Cosmic client (cosmic_catalog), the same catalog path from that picture on.
        0.1.7 (T2): once a picture identifies a Classic client (classic_catalog), the same rule over the catalog's
        verified Classic titles (_classic_pack). Pack path (a client not identified, or no catalog): the pack whose
        title scores >= maplib.TITLE_MIN on one picture - unchanged."""
        import time
        from . import maplib
        if self.catalog is not None and self.client:
            return self._catalog_pack()
        known = [p for p in self.packs if not maplib.is_unknown(p)]
        sleep = getattr(self, "sleep", time.sleep)
        best, pictures = 0.0, 0
        for i in range(self.START_TRIES):
            frame = self.grab() if self.grab else None
            if frame is None:
                log.info("startup map check %d/%d: no game picture", i + 1, self.START_TRIES)
            elif self.cosmic_catalog():                   # the picture identified a Cosmic client: the catalog check
                from . import client as game_client
                self.client, self.catalog_flow = game_client.COSMIC, True
                log.info("startup map check: Cosmic client identified - the geometry catalog's titles are checked")
                return self._catalog_pack(first=frame)
            elif self.classic_catalog():                  # 0.1.7 T2: a Classic client - its verified catalog titles
                return self._classic_pack(frame)
            else:
                pictures += 1
                sc = maplib.identify(frame, known)
                top = sc[0] if sc else (0.0, None)
                nxt = sc[1][0] if len(sc) > 1 else 0.0
                best = max(best, top[0])
                log.info("startup map check %d/%d: best %.3f (%s), next %.3f, needed %.2f", i + 1, self.START_TRIES,
                         top[0], top[1].id if top[1] is not None else "-", nxt, maplib.TITLE_MIN)
                if top[0] >= maplib.TITLE_MIN:
                    return top[1]
            if self.grab is None or (frame is None and pictures == 0):
                break                                # no game at all: the chooser at once, as before
            if i < self.START_TRIES - 1:
                sleep(self.START_GAP_S)
        return self._not_recognised(pictures, "best title match %.2f, %.2f needed" % (best, maplib.TITLE_MIN))

    def recognition_titles(self):
        """[(map id, title image)] for self.client: catalog titles (built-in + confirmed calibrations) plus the
        legacy lab titles linked to an id the catalog has no title for (geometry_catalog.linked_titles; no map pack is
        loaded). One title per id (the catalog one wins)."""
        from . import geometry_catalog as GC
        return GC.recognition_titles(self.catalog, self.client)

    def _catalog_pack(self, first=None):
        """Step 2 (map architecture): identity = (client, catalog map id). Each picture: title_check observe/decide
        (TITLE_MIN, full brightness, all letters, no continuation, unique); the same id on CONFIRMATIONS consecutive
        pictures = recognised. Recognised + linked pack -> that pack (as before); recognised without a pack -> the
        Unknown map setup (Practice only, unchanged rules) with the identity recorded - never a guessed pack.
        first: the picture that identified the client (auto_pack, 0.1.3) - the first of the START_TRIES pictures."""
        mid, pictures, last = self._title_run(self.recognition_titles(), self.START_TRIES, first=first)
        return self._pack_for(mid) if mid is not None else self._not_recognised(pictures, last)

    def _classic_pack(self, first):
        """0.1.7 (T2): the start-up check of a client identified as Classic - _catalog_pack over the catalog's verified
        Classic titles (geometry_catalog.recognition_titles(catalog, "classic")); a recognised map opens its pack LINKED
        for Classic (pack_links), as the pack path did for those maps. The identity is recorded with client "classic".
        self.client is the session's start-up client only for this check: the chooser and Change map keep their own
        rules (the pack chooser for Classic; no Classic id ever reaches the Cosmic catalog rows)."""
        from . import client as game_client
        prev, self.client = self.client, game_client.CLASSIC
        log.info("startup map check: Classic client identified - the geometry catalog's verified Classic titles are "
                 "checked")
        try:
            return self._catalog_pack(first=first)
        finally:
            self.client = prev

    def _title_run(self, titles, tries, first=None, early=False, what="startup map check"):
        """The start-up title rule over up to `tries` pictures (the one place maps_app uses title_check): observe/decide
        on each picture (TITLE_MIN, full brightness, all letters, no continuation, unique); the same id on CONFIRMATIONS
        consecutive pictures = recognised. A missing picture resets the run; no picture at all ends it. early: stop as
        soon as the rule can no longer be met (the chooser's checks, 0.1.3). -> (map id or None, pictures, last reason)."""
        import time
        from . import title_check as TC
        sleep = getattr(self, "sleep", time.sleep)
        cand, n, pictures, last = None, 0, 0, "no picture"
        for i in range(tries):
            frame = first if (i == 0 and first is not None) else (self.grab() if self.grab else None)
            if frame is None:
                log.info("%s %d/%d: no game picture", what, i + 1, tries)
                cand, n = None, 0
            else:
                pictures += 1
                status, mid, last = TC.decide(TC.observe(frame, titles))
                n = n + 1 if (status == "MATCH" and mid == cand) else (1 if status == "MATCH" else 0)
                cand = mid if status == "MATCH" else None
                log.info("%s %d/%d (%s catalog, %d titles): %s %s - %s", what, i + 1, tries, self.client, len(titles),
                         status, mid or "-", last)
                if n >= TC.CONFIRMATIONS:
                    return cand, pictures, last
            if self.grab is None or (frame is None and pictures == 0):
                break
            if early and tries - i - 1 < TC.CONFIRMATIONS - n:
                break
            if i < tries - 1:
                sleep(self.START_GAP_S)
        return None, pictures, last

    def catalog_seen(self, tries):
        """0.1.3 (the catalog chooser's detection, "Find my map" and its "the game shows another map" question):
        (the catalog map id the game shows, pictures taken). The start-up rule, unchanged (_title_run), over at most
        `tries` pictures, stopping as soon as it can no longer be met. (None, 0): no game picture. Pictures only; no
        side effects (no identity is recorded)."""
        from . import client as game_client
        from . import geometry_catalog as GC
        titles = GC.recognition_titles(self.catalog, self.client or game_client.COSMIC)
        mid, pictures, _ = self._title_run(titles, tries, early=True, what="map title check")
        return mid, pictures

    def _pack_for(self, mid):
        from . import geometry_catalog as GC
        from . import maplib
        from . import map_names as MN
        rev = {v[self.client]: p for p, v in GC.pack_links(self.catalog.root).items() if v.get(self.client)}
        pack = next((p for p in self.packs if p.id == rev.get(mid)), None)
        label = self.catalog.label(mid) if mid in self.catalog.maps else MN.label(mid)
        self.identity = (self.client, mid, label, pack.id if pack is not None else None)
        self.identity_chosen = False                 # recognised from its minimap title
        if pack is not None:
            log.info("startup map check: recognised %s %s %s -> linked setup '%s'", self.client, mid, label, pack.id)
            return pack
        log.info("startup map check: recognised %s %s %s - no farming setup linked: Unknown map setup (Practice "
                 "only)", self.client, mid, label)
        return next((p for p in self.packs if maplib.is_unknown(p)), None)

    def apply_identity(self, classic_window):
        """Step 5: a catalog identity (recognised at start-up, or - 0.1.3 - a catalog map chosen by hand) -> that map's
        own settings (msbot.map_settings: the one place for its farm values, which Smart Patrol reads too); otherwise
        nothing changes. The start-up record says how it is known: a hand choice is recorded as CHOSEN (never as
        recognised or verified).
        0.1.7 (T2): a Classic identity is NOT applied to the window: the map settings are keyed by the map id alone (one
        folder for both clients, so Cosmic's edges and learned scale would reach Classic), and the window's identity
        displays are Cosmic's (MainWindow.GEO_CLIENT). The Classic window keeps its set-up's values, as before T2."""
        if self.identity is not None and self.identity[0] == "classic":
            log.info("startup map check: Classic identity %s - the set-up's own values are used (no map settings)",
                     self.identity[1])
            return
        if self.identity is not None and hasattr(classic_window, "use_map_settings"):
            classic_window.use_map_settings(self.identity[1], linked=self.identity[3] is not None)
        if self.identity is not None and hasattr(classic_window, "set_startup_map"):   # A1: shown before Connect
            client, mid, label, pack = self.identity
            if self.identity_chosen:
                classic_window.set_startup_map(client, mid, label, pack is not None, chosen=True)
            else:
                classic_window.set_startup_map(client, mid, label, pack is not None)

    def _not_recognised(self, pictures, detail):
        if pictures == 0:
            self.start_note = None                   # no game picture: the chooser as before
        elif self.catalog_flow:                      # 0.1.3: a Cosmic client outside the lab - the catalog chooser
            n = len(self.recognition_titles())
            self.start_note = ("The map was not recognised automatically (%s). Automatic recognition needs the "
                               "minimap open with its title visible (not covered by another window, no loading "
                               "screen), and it works only on the %d maps with a known minimap title. Choose your map "
                               "below - search by name, street or map id. A map you choose by hand is not "
                               "verified: Smart Patrol checks it in the game at Start, before it presses any key."
                               % (detail, n))
        elif self.client == "classic":               # 0.1.7 T2: the Classic catalog check - the pack chooser follows
            n = len(self.recognition_titles())
            self.start_note = ("The map was not recognised automatically (%s). The minimap title may be hidden or "
                               "unreadable - for example the minimap is closed or minimised, another window covers the "
                               "top-left of the game, a loading screen - or this map has no farming setup yet, or its "
                               "minimap title is not verified for the Classic client (automatic recognition on Classic "
                               "works only on the %d maps with a verified title). Choose your map below (or Unknown "
                               "map, Practice only)." % (detail, n))
        else:
            self.start_note = ("The map was not recognised automatically (%s). The minimap title may be hidden or "
                               "unreadable - for example the minimap is closed or minimised, another window covers the "
                               "top-left of the game, a loading screen - or this map has no farming setup yet. Choose "
                               "your map below (or Unknown map, Practice only)." % detail)
        log.warning("startup map check: no known map title recognised (%d picture(s), %s) - asking the user",
                    pictures, detail)
        return None

    def choose(self, note=None):
        """Show the chooser; on 'Open the bot' open the bot window for that map. False = the user quit. note: why it
        opened (F2), shown at the top of the chooser."""
        from PySide6.QtWidgets import QDialog
        self.identity = None                         # chosen by hand: no recognised catalog identity (step 5)
        ch = self.make_chooser()
        if note:
            self._show_note(ch, note)
        ok = ch.exec() == QDialog.DialogCode.Accepted
        pack = ch.pack; ch.deleteLater()
        if not ok:
            return False
        self.open_window(pack)
        return True

    def open_window(self, pack):
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton
        self.pack = pack
        w = self.window_factory(self.store)
        w.setWindowTitle(f"MS Farm Bot - {pack.shown_name} (F12 = stop)")
        btn = QPushButton("Change map..."); btn.setToolTip("Stop the bot and choose another map")
        btn.clicked.connect(self.change_map)
        row = QHBoxLayout()
        from .maplib import DRAFT_SUFFIX
        lbl = QLabel(f"Map: <b>{pack.name}</b> ({pack.region})" + (DRAFT_SUFFIX if pack.draft else ""))
        lbl.setStyleSheet("font-size: 13px")
        row.addWidget(lbl); row.addStretch(1); row.addWidget(btn)
        w.centralWidget().layout().insertLayout(0, row)                     # new top row; the rest is unchanged
        w.change_map_btn, w.map_label = btn, lbl
        hide_profile_switch(w)
        self.window = w
        self.apply_identity(w)
        w.show()
        log.info("bot window opened for map %r", pack.name)

    def _ask(self, text):
        if self.ask_save:
            return self.ask_save(text)
        from .ui import prompts as P              # the active presenter: a Qt box, or the React shell's page
        B = P.Button
        r = P.choice("Change map", text, (B("save", "Save", "primary"), B("discard", "Discard", "destructive"),
                                          B("cancel", "Cancel", "cancel")), default_key="save", parent=self.window)
        return r if r in ("save", "discard") else "cancel"    # closed, timed out, unanswered: cancel (nothing lost)

    def _closing(self, w):
        """Change map: the window `w` is about to close (stopped, saved if asked). A shell detaches from it here."""

    def change_map(self):
        """Stop farming and capture, offer to save unsaved calibration, close the window, show the chooser again."""
        from PySide6.QtWidgets import QApplication
        w = self.window
        if w is None:
            return False
        if unsaved_changes(self.store, w.profile):
            a = self._ask(f"The settings of {self.pack.name} have changes that are not saved yet "
                          "(e.g. a new calibration).\n\nSave them before changing the map?")
            if a == "cancel" or (a == "save" and not w.save_profile()):
                return False
        farm = getattr(w, "farm", None)
        if farm is not None:                         # 0.1.3-perf1 (safety re-check m-1, the L-1 class): the window
            try:                                     # closes next - its stop must not start an R-B8 preparation
                farm.shutdown()
            except Exception:
                log.exception("change map: the R-B8 preparation was not shut down (the stop goes on)")
        w.stop()                                     # stops the farm loop (keys released) and the capture first
        log.info("change map: bot stopped, leaving %r", self.pack.name)
        app = QApplication.instance()
        app.setQuitOnLastWindowClosed(False)         # the chooser comes next; closing this window must not quit
        try:
            self._closing(w)
            w.close(); w.deleteLater(); self.window = None
            if not self.choose():
                app.quit()
                return False
        finally:
            app.setQuitOnLastWindowClosed(True)
        return True


def main(argv=None):
    from .farm import release_guard
    release_guard.dispatch()                      # a frozen single-EXE build runs its key-release guard as this EXE
    from . import release                         # beside the program from source; the per-user folder in release
    os.environ["MSBOT_DATA_DIR"] = str(release.data_root() / ("data_lab" if release.lab_mode() else "data_maps"))   # before anything reads the data folder
    from .capture import WindowSource, enable_dpi_awareness
    from .diagnostics import setup_logging
    from . import maplib
    enable_dpi_awareness()
    store = maplib.user_store()
    setup_logging(store.root / "logs")
    from . import client as game_client
    game_client.load(store)                       # the saved game client choice (Automatic / Cosmic / Classic)
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv if argv is None else argv)
    from . import single_instance
    if not single_instance.acquire():                              # same lock as the old launcher: never two bots
        from .ui import prompts
        prompts.native_message("MS Farm Bot", "MS Farm Bot is already running.\n\nOnly one bot may run at a time.")
        return 1
    release.migrate_user_data()                   # release, first start: copy the user's set-up (development: nothing)
    if not prepare_data(store):
        return 1
    settings, old = store.load_app(), maplib.old_store()
    if not settings.get("ntfy_topic") and old is not None and old.load_app().get("ntfy_topic"):
        settings["ntfy_topic"] = old.load_app()["ntfy_topic"]       # phone alerts: same channel as the old bot
        store.save_app(settings)
    src = WindowSource(settings.get("window_title", "MapleStory"))

    def grab():
        f = src.grab()
        return f.image if f.ok else None

    from . import character_profile as CP          # step 4: one character profile, independent of maps
    CP.migrate(store, maplib.old_store())
    session = MapSession(store, maplib.load_packs() + [maplib.unknown_pack()], grab=grab, old_store=maplib.old_store())
    if not session.start():
        return 0
    rc = app.exec()
    if session.window is not None:
        session.window.deleteLater(); app.processEvents()
    return rc


if __name__ == "__main__":
    sys.exit(main())
