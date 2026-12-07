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
  controller before it closes (_closing), then the chooser shows again."""
import logging

from ... import maplib
from .. import prompts as P
from ...maps_app import MapSession

log = logging.getLogger("msbot.ui")
PICTURE_W, PICTURE_H = 240, 160
MONSTER_PX = 56


class ShellSession(MapSession):
    def __init__(self, shell, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.shell = shell
        shell.session = self
        self._pictures = {}                          # pack id / (pack id, monster) -> data URI (encoded once)
        self._ticks = {}                             # pack id -> [monster names] the page ticked (map.monsters)
        self._opening = False

    # ------------------------------------------------------------ the chooser (phase "choose_map")
    def choose(self, note=None):
        self.identity = None                         # chosen by hand: no recognised catalog identity (step 5)
        self._ticks = {}                             # every opening starts from the saved choice (as the Qt dialog)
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
        found = self.detect()
        return [{"id": p.id, "name": p.shown_name, "region": p.region, "draft": bool(p.draft),
                 "picture": self._picture(p.id, p.preview, PICTURE_W, PICTURE_H), "detected": p.id == found,
                 "monsters": self.monsters(p)} for p in self.packs]

    def set_ticks(self, pack_id, names):
        """map.monsters (validated by the bridge): the monsters to hunt on that map, remembered until it is opened."""
        self._ticks[pack_id] = list(names)

    def last_choice(self):
        return self.store.load_app().get("active_profile")

    def detect(self):
        """The id of the pack whose minimap title the game shows now (the chooser's "Find my map"), or None."""
        frame = self.grab() if self.grab else None
        if frame is None:
            return None
        found = maplib.recognised(frame, self.packs)
        return found.id if found is not None else None

    def detect_map(self):
        """The chooser's "Find my map": the rows' detection and the selected map follow the game; the result is a
        notice (no modal)."""
        frame = self.grab() if self.grab else None
        if frame is None:
            P.notify("warning", "Find my map", "The game window was not found. Start MapleStory (windowed 1366x768) "
                     "and try again.")
            return None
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
        """The chooser's "Open the bot with this map" for pack `pack_id`. False: not opened (nothing changed)."""
        pack = next((p for p in self.packs if p.id == pack_id), None)
        if pack is None or self._opening or self.window is not None:
            return False
        names = [m["id"] for m in self.monsters(pack) if m["checked"]]
        if not names:
            P.info("MS Farm Bot", "Tick at least one monster to hunt.")
            return False
        self._opening = True
        try:
            frame = self.grab() if self.grab else None
            if frame is not None:
                shown = maplib.recognised(frame, self.packs)
                if shown is not None and shown.id != pack.id:
                    if not P.confirm("MS Farm Bot", f"The game shows {shown.name}, but you chose {pack.name}.\n\n"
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
        if "character_left" not in profile.templates:
            P.info("MS Farm Bot", "Your character is not set up yet.\n\nCalibrate your character (both facings), then "
                   "save. This is needed once; other maps reuse it.")
        return True

    # ------------------------------------------------------------ the bot (phase "main")
    def open_window(self, pack):
        self.pack = pack
        w = self.window_factory(self.store)          # the controller: never shown
        if hasattr(w, "setAttribute"):               # ... and never on screen, even if something called show()
            from PySide6.QtCore import Qt
            w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        title = ("[COSMIC LAB] " if maplib.lab_mode() else "") + f"MS Farm Bot - {pack.shown_name}"
        w.setWindowTitle(title)
        self.window = w
        self.apply_identity(w)
        text = f"Map: {pack.name} ({pack.region})" + (maplib.DRAFT_SUFFIX if pack.draft else "")
        self.shell.attach(w, text, pack.id, title)
        log.info("bot opened for map %r (React shell)", pack.name)

    def _closing(self, w):
        self.shell.detach()                          # no status read or command reaches the closing controller
