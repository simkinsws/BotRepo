"""The map session of the React shell: the launcher flow of msbot.maps_app.MapSession (start-up map check, chooser,
bot, Change map) with the shell as its only window.

- choose(note): the shell's phase "choose_map" (rows: picture, detection, the monsters to hunt with their ticks; the
  reason it opened); returns at once - the page continues with `map.monsters` (set_ticks), `map.detect` (detect_map:
  the chooser's "Find my map") and `map.choose` (open_choice);
- open_choice(id): what the chooser's "Open the bot" did - at least one monster ticked, the "the game shows another
  map" question, the profile (maplib.build_profile with the ticked monsters), the active profile saved, the bot opened,
  the "character not set up" notice; questions are prompts (answered in the page), plain text (no HTML);
- open_window(pack): the classic controller (MainWindow) is created HIDDEN, marked never to show on screen
  (WA_DontShowOnScreen) and attached to the shell (phase "main"); in a release build its developer dialogs refuse to
  open (MainWindow._developer_only);
- Change map: MapSession.change_map unchanged (stop, the save question, close) - the shell detaches from the
  controller before it closes (_closing), then the chooser shows again.

Release 0.1.3 (user, 2026-12-07), a COSMIC client outside the lab launcher (MapSession.cosmic_catalog): the chooser's
rows are the geometry catalog's VALID maps (name, street, id; the page's text filter), each with its four separate
facts (msbot.map_facts), plus "My map is not listed" (the Unknown map setup). A legacy pack is reached only through its
reviewed link (pack_links), never as an extra row. Choosing a row ticks no monster (no legacy monster list):
the map's identity is recorded as CHOSEN BY HAND, NOT VERIFIED, and its own settings are used (apply_identity) -
Smart Patrol's identity rules and the registration start gate decide at Start. Classic, an unidentified client and
the lab launcher keep the pack chooser above, unchanged.

0.1.7 (owner): NO game picture (start-up or Change map; outside the lab launcher) - the chooser shows the NO_GAME
notice, and its rows are the catalog above when the client resolves to Cosmic (the Settings choice, or Automatic, which
is Cosmic here); a Settings choice of Classic keeps the pack chooser. A map chosen there is recorded as CHOSEN BY HAND,
as above. With a game picture nothing changes."""
import logging

from ... import maplib
from ...branding import PRODUCT_NAME
from .. import prompts as P
from ...maps_app import MapSession

log = logging.getLogger("msbot.ui")
PICTURE_W, PICTURE_H = 240, 160
MONSTER_PX = 56
NOT_LISTED = "My map is not listed"
NO_GAME = "No game detected on screen. Open MapleStory, log in and stand on your map, or choose the map below."


class ShellSession(MapSession):
    def __init__(self, shell, *args, customerPresentation=None, **kwargs):
        super().__init__(*args, **kwargs)
        from ... import release
        self.customerPresentation = (release.customer_presentation() if customerPresentation is None
                                     else bool(customerPresentation))
        self.shell = shell
        shell.session = self
        self._pictures = {}                          # pack id / (pack id, monster) -> data URI (encoded once)
        self._ticks = {}                             # pack id -> [monster names] the page ticked (map.monsters)
        self._opening = False
        self._rows_catalog = False                   # 0.1.3: the rows shown are the catalog's (not the packs)
        self._found = None                           # 0.1.3: the catalog map the rows' detection recognised
        self._last_catalog = None                    # 0.1.3: the row last opened (this process; preselected)
        self._summary = None
        self._rows_no_game = False                   # 0.1.7: the rows shown were built without a game picture

    # ------------------------------------------------------------ the chooser (phase "choose_map")
    def choose(self, note=None):
        self.identity = None                         # chosen by hand: no recognised catalog identity (step 5)
        self._ticks = {}                             # every opening starts from the saved choice (as the Qt dialog)
        if note is None and (not maplib.lab_mode() or self.customerPresentation) and (self.grab() if self.grab else None) is None:
            note = NO_GAME                           # 0.1.7 / customer presentation: no-game notice, not a lab legacy chooser
        self.shell.show_chooser(note)
        return True                                  # the page answers later (map.choose / app.quit)

    def _picture(self, key, img, w, h):
        if key not in self._pictures:
            uri = None
            if img is not None:
                try:
                    from ..page_data import _png_uri
                    uri = _png_uri(img, w, h)
                except Exception as e:
                    log.warning("picture %s not encoded: %s", key, e)
            self._pictures[key] = uri
        return self._pictures[key]

    def monsters(self, pack):
        """[{id, name, picture, checked}] of one map: the Qt chooser's list (map_chooser.monster_rows) with the ticks
        the page set since the chooser opened."""
        from ..map_chooser import monster_rows
        ticked = self._ticks.get(pack.id)
        return [{"id": name, "name": label, "picture": self._picture((pack.id, name), pic, MONSTER_PX, MONSTER_PX),
                 "checked": bool(on) if ticked is None else name in ticked}
                for name, label, pic, on in monster_rows(self.store, pack)]

    def chooser_rows(self):
        """The catalog rows for a Cosmic client (0.1.3: identified by the picture or the Settings choice; 0.1.7: no game
        picture and the client resolves to Cosmic - not identified, Automatic), else the pack rows."""
        from ... import client as game_client
        frame = self.grab() if self.grab else None
        self._summary, self._rows_no_game = None, frame is None and (not maplib.lab_mode() or self.customerPresentation)
        self._rows_catalog = self.cosmic_catalog() or (self._rows_no_game and self.catalog is not None
                                                       and (game_client.client() is None
                                                            or (self.customerPresentation and maplib.lab_mode())))
        if self._rows_catalog:
            return self.catalog_rows()
        found = self.detect(frame)
        self.catalog_flow = False                    # the pack chooser: its own texts, unchanged
        return [{"id": p.id, "name": p.shown_name, "region": p.region, "draft": bool(p.draft),
                 "picture": self._picture(p.id, p.preview, PICTURE_W, PICTURE_H), "detected": p.id == found,
                 "monsters": self.monsters(p)} for p in self.packs]

    def catalog_rows(self):
        """0.1.3: the catalog chooser's rows - every VALID catalog map (sorted by name), then "My map is not listed".
        Each map row: id (the catalog map id), name, region (street), detected (the title check of catalog_seen, the
        start-up rule), kind "catalog" and its four facts in words (map_facts.fact_texts; never one merged label). No
        picture and no monster list (nothing to tick)."""
        from ... import client as game_client
        from ... import map_facts as MF
        from ... import title_check as TC
        cat = self.catalog
        self.client = self.client or game_client.COSMIC
        self.catalog_flow = True
        titled, rb8 = MF.recognition_ids(cat, self.client), MF.rb8_maps()
        self._found, _ = self.catalog_seen(TC.CONFIRMATIONS)
        rows = []
        for mid in cat.valid():
            e = cat.maps.get(mid) or {}
            rows.append({"id": mid, "name": e.get("name") or cat.label(mid), "region": e.get("street") or "",
                         "draft": False, "picture": None, "detected": mid == self._found, "monsters": [],
                         "kind": "catalog", "facts": MF.fact_texts(MF.facts(cat, mid, titled, rb8))})
        rows.sort(key=lambda r: (r["name"].lower(), r["id"]))
        self._summary = MF.summary(rows)
        rows.append({"id": maplib.UNKNOWN_MAP_ID, "name": NOT_LISTED,
                     "region": "Unknown map - no map geometry, so Smart Patrol cannot run there", "draft": False,
                     "picture": None, "detected": False, "monsters": [], "kind": "unknown", "facts": [],
                     "note": "Smart Patrol runs only on a map with map geometry. You can open the bot, but Smart Patrol "
                             "will not start on a map that is not listed."})
        log.info("map chooser: %d catalog maps (%s)", len(rows) - 1, self._summary)
        return rows

    def chooser_summary(self):
        """The catalog chooser's summary line (map_facts.summary), or None for the pack chooser."""
        return self._summary if self._rows_catalog else None

    def chooser_no_game(self):
        """0.1.7: True while the chooser shows rows built without a game picture (the page then shows only the
        NO_GAME notice, not its "not recognised right now" line)."""
        return self._rows_no_game

    def set_ticks(self, pack_id, names):
        """map.monsters (validated by the bridge): the monsters to hunt on that map, remembered until it is opened."""
        self._ticks[pack_id] = list(names)

    def last_choice(self):
        if self._rows_catalog:                       # 0.1.3: the catalog map last opened in this process
            return self._last_catalog
        return self.store.load_app().get("active_profile")

    def detect(self, frame):
        """The id of the pack whose minimap title the game picture `frame` shows (the pack rows' detection), or None."""
        if frame is None:
            return None
        found = maplib.recognised(frame, self.packs)
        return found.id if found is not None else None

    def _no_window_text(self):
        """Find my map without a game window: the window size of the identified client (msbot.client). Classic (the
        user's Settings choice, or the last measured window): the Classic text, unchanged. Cosmic, or the catalog rows
        (shown only for a Cosmic client): 800x600. Not identified (Automatic, no window measured - a failed grab
        observes None): both sizes."""
        from ... import client as game_client
        c = game_client.client()
        if self.catalog is None or c == game_client.CLASSIC:          # unchanged
            return "The game window was not found. Start MapleStory (windowed 1366x768) and try again."
        if c == game_client.COSMIC or self._rows_catalog:
            return "The game window was not found. Start MapleStory (windowed 800x600) and try again."
        return ("The game window was not found. Start MapleStory in a window (Cosmic 800x600, Classic 1366x768) and "
                "try again.")

    def _detect_catalog(self, found):
        """0.1.3 Find my map's notice for the catalog rows (`found`: catalog_seen's map id or None)."""
        from ... import title_check as TC
        self.shell.set_detected(found)
        if found is None:
            n = len(self.recognition_titles())
            P.notify("warning", "Find my map", "The minimap title was not recognised. Open the minimap in the game (M) "
                     "with its title visible - not covered by another window, no loading screen - and try again. "
                     f"Automatic recognition works only on the {n} maps with a known minimap title; for any other map, "
                     "search for it below and choose it by hand (it is not verified until Smart Patrol checks it at "
                     "Start).")
            return None
        label = self.catalog.label(found) if found in self.catalog.maps else found
        log.info("map recognised from the minimap title (catalog, %d pictures): %s %s", TC.CONFIRMATIONS, found, label)
        if not self.catalog.has(found):
            P.notify("warning", "Find my map", f"The game shows {label} (recognised from its minimap title), but there "
                     "is no map geometry for it, so Smart Patrol cannot run there.")
            return None
        P.notify("success", "Find my map", f"The game shows {label} (recognised from its minimap title).")
        return found

    def detect_map(self):
        """The chooser's "Find my map": the rows' detection and the selected map follow the game; the result is a
        notice (no modal). 0.1.3: catalog rows - the start-up title rule (catalog_seen); a picture that identifies a
        Cosmic client switches the pack chooser to the catalog rows."""
        if self._rows_catalog:
            from ... import title_check as TC
            found, pictures = self.catalog_seen(TC.CONFIRMATIONS + 1)
            if pictures == 0:
                P.notify("warning", "Find my map", self._no_window_text())
                return None
            return self._detect_catalog(found)
        frame = self.grab() if self.grab else None
        if frame is None:
            P.notify("warning", "Find my map", self._no_window_text())
            return None
        if self.cosmic_catalog():                    # this picture identified a Cosmic client: the catalog rows
            self.shell.show_chooser(getattr(self.shell, "note", None))
            return self._detect_catalog(self._found)
        found = maplib.recognised(frame, self.packs)
        self.shell.set_detected(found.id if found is not None else None)
        if found is None:
            P.notify("warning", "Find my map", "This map is not in the list, or the minimap is closed or covered. Open "
                     "the minimap in the game (M) and try again. If the map is really new, choosing a similar map is "
                     "NOT enough - each map needs its own setup.")
            return None
        log.info("map recognised from the minimap title: %s", found.label)
        P.notify("success", "Find my map", f"The game shows {found.shown_name}.")
        return found.id

    def open_choice(self, pack_id):
        """The chooser's "Open the bot with this map" for pack `pack_id`. False: not opened (nothing changed).
        0.1.3: catalog rows -> _open_catalog."""
        if self._rows_catalog:
            return self._open_catalog(pack_id)
        pack = next((p for p in self.packs if p.id == pack_id), None)
        if pack is None or self._opening or self.window is not None:
            return False
        names = [m["id"] for m in self.monsters(pack) if m["checked"]]
        if not names:
            P.info(PRODUCT_NAME, "Tick at least one monster to hunt.")
            return False
        self._opening = True
        try:
            frame = self.grab() if self.grab else None
            if frame is not None:
                shown = maplib.recognised(frame, self.packs)
                if shown is not None and shown.id != pack.id:
                    if not P.confirm(PRODUCT_NAME, f"The game shows {shown.name}, but you chose {pack.name}.\n\n"
                                     f"Open the bot with {pack.name} anyway?"):
                        return False
            if self.window is not None or self.shell.phase != "choose_map":
                return False
            self.identity = None
            profile = maplib.build_profile(self.store, pack, enabled=set(names), old_store=self.old_store)
            s = self.store.load_app(); s["active_profile"] = pack.id; self.store.save_app(s)
            log.info("map chosen: %s", pack.label)
            self.open_window(pack)
        finally:
            self._opening = False
        self._character_notice(profile)
        return True

    @staticmethod
    def _character_notice(profile):
        if "character_left" not in profile.templates:
            P.info(PRODUCT_NAME, "Your character is not set up yet.\n\nCalibrate your character (both facings), then "
                   "save. This is needed once; other maps reuse it.")

    def _open_catalog(self, row_id):
        """0.1.3, a catalog row's "Open the bot": no monster tick (Smart Patrol does not use the legacy monster list);
        the "the game shows another map" question (the start-up title rule); the setup = the map's linked pack
        (pack_links), else the Unknown map setup; the identity (client, map id, label, linked pack) recorded as CHOSEN
        BY HAND, NOT VERIFIED - apply_identity gives the window the map's own settings. "My map is not listed": the
        Unknown map setup without an identity. False: not opened (nothing changed)."""
        from ... import geometry_catalog as GC
        from ... import title_check as TC
        unknown = next((p for p in self.packs if maplib.is_unknown(p)), None)
        if row_id == maplib.UNKNOWN_MAP_ID:
            pack, identity = unknown, None
        elif self.catalog is not None and self.catalog.has(row_id):
            links = {v[self.client]: p for p, v in GC.pack_links(self.catalog.root).items() if v.get(self.client)}
            linked = next((p for p in self.packs if p.id == links.get(row_id)), None)
            pack = linked or unknown
            identity = (self.client, row_id, self.catalog.label(row_id), linked.id if linked is not None else None)
        else:
            return False
        if pack is None or self._opening or self.window is not None:
            return False
        self._opening = True
        try:
            if identity is not None:
                shown, _ = self.catalog_seen(TC.CONFIRMATIONS)
                if shown is not None and shown != row_id:
                    other = self.catalog.label(shown) if shown in self.catalog.maps else shown
                    if not P.confirm(PRODUCT_NAME, f"The game shows {other}, but you chose {identity[2]}.\n\n"
                                     f"Open the bot with {identity[2]} anyway? Smart Patrol does not start while the "
                                     "game shows another map."):
                        return False
            if self.window is not None or self.shell.phase != "choose_map":
                return False
            self.identity, self.identity_chosen, self.catalog_flow = identity, identity is not None, True
            profile = maplib.build_profile(self.store, pack, old_store=self.old_store)   # no legacy monster tick
            s = self.store.load_app(); s["active_profile"] = pack.id; self.store.save_app(s)
            log.info("map chosen by hand (not verified): %s -> setup '%s'",
                     f"{identity[1]} {identity[2]}" if identity else NOT_LISTED, pack.id)
            self.open_window(pack)
        finally:
            self._opening = False
        self._character_notice(profile)
        return True

    # ------------------------------------------------------------ the bot (phase "main")
    def open_window(self, pack):
        self.pack = pack
        w = self.window_factory(self.store)          # the controller: never shown
        if hasattr(w, "setAttribute"):               # ... and never on screen, even if something called show()
            from PySide6.QtCore import Qt
            w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        name, text, current = pack.shown_name, None, pack.id
        if self.catalog_flow:                        # 0.1.3: the catalog map and how the window was OPENED for it - a
            if self.identity is not None:            # static line that stays true (no claim about the current map, its
                _, mid, label, _ = self.identity     # verification or whether Smart Patrol can run: the screens'
                e = (self.catalog.maps.get(mid) or {}) if self.catalog is not None else {}   # live status says that)
                name, current = e.get("name") or label, mid
                text = f"Map: {label} - " + ("chosen by hand" if self.identity_chosen
                                             else "identified at start-up from the minimap title")
            elif maplib.is_unknown(pack):
                name, current = NOT_LISTED, maplib.UNKNOWN_MAP_ID
                text = "Map: not listed - chosen by hand"
            self._last_catalog = current
        title = (("[COSMIC LAB] " if maplib.lab_mode() and not getattr(self, "customerPresentation", False) else "")
                 + f"{PRODUCT_NAME} - {name}")
        w.setWindowTitle(title)
        self.window = w
        self.apply_identity(w)
        if text is None:
            text = f"Map: {pack.name} ({pack.region})" + (maplib.DRAFT_SUFFIX if pack.draft else "")
        self.shell.attach(w, text, current, title)
        log.info("bot opened for map %r (React shell)", name)

    def _closing(self, w):
        self.shell.detach()                          # no status read or command reaches the closing controller

    def cosmic_catalog(self):
        """Customer presentation reuses the Cosmic catalog; runtime lab and Classic behavior stay unchanged."""
        from ... import client as game_client
        if not getattr(self, "customerPresentation", False):
            return super().cosmic_catalog()
        if self.catalog is None:
            return False
        client = game_client.client()
        return client in (None, game_client.COSMIC)
