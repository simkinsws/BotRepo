"""Release 0.1.3: the map identity and the chooser on the geometry catalog (installed build, Cosmic). OFFLINE: no game,
no input, no web page (the session with a fake shell, a real hidden MainWindow).

Plan: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RELEASE_0_1_3_PLAN.md, section 2 (M-1 .. M-7) + the lead's D-1 / D-2.
- Frames: tests/fixtures/map_titles, lossless crops (top-left 430 x 215) of RECORDED Cosmic frames, put back at the
  top-left of an 800 x 600 game picture: HHG II = hhg1_to_hhg2_and_back_b_0045 / _0047, HHG I = d49_hhg1_static_0010 /
  _0012 (fixtures.json). FSoE has no recorded fixture: its linked lab title (lab_titles/forest_south_of_ellinia.png)
  is drawn into a frame, as tests/test_startup_identity draws Perion Street Corner.
- A map WITHOUT a title for the installed build: the recorded Mushroom Garden title (mg_title.png, the user's live
  calibration) drawn where it was recorded (its place in mg_band.png, (48, 30)) - a real minimap title the release
  catalog does not know (a real negative, not a black frame).
- The fake grab does what capture.WindowSource.grab does: client.observe(the measured client size), then the picture;
  a failed grab observes None (capture.py, WindowSource.grab).
- The release configuration comes from this module's own patching (release.is_release), never from the environment;
  then maplib.lab_mode() is False whatever the environment says (the start-chain test of finding 6 uses the release
  environment switch of tests/test_f13_app_wiring.TestReleaseStart instead)."""
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from msbot import client as game_client  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot import map_facts as MF  # noqa: E402
from msbot import maplib, release  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402
from msbot.farm import input as inp  # noqa: E402
from msbot.maps_app import MapSession  # noqa: E402
from msbot.ui import prompts as P  # noqa: E402
from tests import synthetic as S  # noqa: E402
from tests.test_f13_app_wiring import InjectedLab, _Panel  # noqa: E402
from tests.test_lab_verification import good  # noqa: E402
from tests.test_react_shell import FakeShell  # noqa: E402
from tests.test_recording_consent import R, configuration  # noqa: E402
from tests.test_ui import pump  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "map_titles"
HHG1, HHG2, MG, FSOE, TOWN, MS1 = "104040000", "104040001", "104030001", "100040000", "100000000", "107000401"
LABEL = {HHG1: "Henesys Hunting Ground I (Victoria Road)", HHG2: "Henesys Hunting Ground II (Victoria Road)",
         MG: "Mushroom Garden (Hidden Street)", FSOE: "The Forest South of Ellinia (Victoria Road)"}
COSMIC, CLASSIC = (800, 600), (1366, 768)
MG_TITLE_AT = (48, 30)                     # where mg_title.png sits in the recorded band mg_band.png (pixel-exact)


def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def img(name):
    return cv2.imread(str(FIX / f"{name}.png"))


def game(crop=None, size=COSMIC):
    """An 800 x 600 (or 1366 x 768) game picture with the recorded crop at its top-left (where it was taken)."""
    f = np.zeros((size[1], size[0], 3), np.uint8)
    if crop is not None:
        f[:crop.shape[0], :crop.shape[1]] = crop
    return f


def fsoe():
    t = cv2.imread(str(ROOT / "lab_titles" / "forest_south_of_ellinia.png"))
    f = game(); f[40:40 + t.shape[0], 60:60 + t.shape[1]] = t
    return f


def mg():
    """Mushroom Garden's recorded minimap title at its recorded place: a map without a title for the release build."""
    t = img("mg_title"); x, y = MG_TITLE_AT
    f = game(); f[y:y + t.shape[0], x:x + t.shape[1]] = t
    return f


class Base(unittest.TestCase):
    release_config = True

    def setUp(self):
        app()
        manual, size = game_client.manual(), game_client.measured()
        self.addCleanup(game_client.observe, size); self.addCleanup(game_client.set_manual, manual)
        game_client.set_manual(game_client.AUTO); game_client.observe(None)        # Automatic, nothing measured yet
        if self.release_config:
            p = mock.patch.object(release, "is_release", return_value=True); p.start(); self.addCleanup(p.stop)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.store = ConfigStore(d); self.store.save_profile(S.profile(name="mine", monsters=()), character_time=1.0)
        self.packs = maplib.load_packs() + [maplib.unknown_pack()]
        self.prompts = []
        for name, value in (("info", None), ("confirm", True), ("notify", None)):
            p = mock.patch.object(P, name, side_effect=lambda *a, _n=name, _v=value, **k: (self.prompts.append((_n,) + a),
                                                                                           self.answer.get(_n, _v))[1])
            p.start(); self.addCleanup(p.stop)
        self.answer = {}

    def window_factory(self, store):
        from msbot.ui.main_window import MainWindow
        w = MainWindow(store, source_factory=lambda: None)
        self.addCleanup(w.deleteLater)
        return w

    def session(self, frames, size=COSMIC):
        """A ShellSession wired as modern_app.main wires it (its catalog and client). frames: the pictures in order (the
        last one repeats); size: the game window's client size the capture measures (None: no game window)."""
        from msbot import modern_app
        from msbot.ui.shell.session import ShellSession
        frames = list(frames)

        def grab():
            game_client.observe(size)
            if size is None or not frames:
                return None
            return frames.pop(0) if len(frames) > 1 else frames[0]
        cat = modern_app.startup_catalog()
        self.shell = FakeShell()
        s = ShellSession(self.shell, self.store, self.packs, grab=grab, catalog=cat,
                         client=modern_app.startup_client(cat), window_factory=self.window_factory)
        s.sleep = mock.Mock()
        return s

    def chooser_notes(self):
        return [c[1] for c in self.shell.calls if c[0] == "chooser"]

    def attached(self):
        return [c for c in self.shell.calls if c[0] == "attach"]

    def texts(self, kind):
        return [p[3] if p[0] == "notify" else p[2] for p in self.prompts if p[0] == kind]

    @staticmethod
    def tiles(w):
        """{tile key: (value, sub)} of the Dashboard's status model (AppFacade.view, the React shell's tiles)."""
        from msbot.ui.shell.facade import AppFacade
        return {t.key: (t.value, t.sub) for t in AppFacade(w).view().tiles}

    @staticmethod
    def maps_page(w):
        """The Maps page's data (PageData.maps, the React Maps screen's source)."""
        from msbot.ui.map_preview import MapPreview
        from msbot.ui.page_data import PageData
        return PageData(SimpleNamespace(classic=w), MapPreview()).maps()


# ---------------------------------------------------------------------------------------------------------- M-1
class TestM1AutomaticIdentityInRelease(Base):
    def test_recorded_hhg2_frames_open_104040001_without_the_chooser(self):
        self.assertTrue(release.is_release()); self.assertFalse(maplib.lab_mode())
        s = self.session([game(img("hhg2_a")), game(img("hhg2_b"))])
        self.assertIsNotNone(s.catalog); self.assertIsNone(s.catalog.user_titles)   # read-only, no user title source
        self.assertIsNone(s.client)                                                 # the first picture decides
        self.assertTrue(s.start())
        self.assertEqual(self.chooser_notes(), [])                                  # no chooser
        self.assertEqual(s.sleep.call_count, 1)                                     # 2 agreeing pictures
        self.assertEqual((s.client, s.catalog_flow, s.identity_chosen), ("cosmic", True, False))
        self.assertEqual(s.identity, ("cosmic", HHG2, LABEL[HHG2], None))           # no linked pack
        self.assertTrue(maplib.is_unknown(s.pack))
        w = s.window
        self.assertEqual(w.map_id, HHG2)                                            # the map's own settings
        self.assertEqual(w.farm.smart_patrol_map(), (HHG2, None))                   # Smart Patrol's map
        self.assertFalse(w.startup_map["chosen"])
        mi = w.map_identity()
        self.assertEqual((mi["id"], mi["basis"], mi["live"]), (HHG2, "startup", False))
        (_, ww, text, current, title), = self.attached()
        self.assertIs(ww, w)
        self.assertEqual((text, current, title), (f"Map: {LABEL[HHG2]} - identified at start-up from the minimap title",
                                                  HHG2, "MS Farm Bot - Henesys Hunting Ground II"))
        self.assertEqual(MF.sp_status(w)["state"], "recognised_startup")
        self.assertEqual(self.store.load_app()["active_profile"], maplib.UNKNOWN_MAP_ID)

    def test_hhg1_and_fsoe_open_their_linked_setups_as_in_the_lab(self):
        for frames, mid, pid in (([game(img("hhg1_a")), game(img("hhg1_b"))], HHG1, "henesys_hunting_ground_1"),
                                 ([fsoe()], FSOE, "forest_south_of_ellinia")):
            s = self.session(frames)
            self.assertTrue(s.start(), mid)
            self.assertEqual((s.pack.id, s.identity), (pid, ("cosmic", mid, LABEL[mid], pid)), mid)
            self.assertEqual(s.window.map_id, mid); self.assertEqual(s.window.farm.smart_patrol_map(), (mid, None))
            self.assertEqual(self.chooser_notes(), [], mid)

    def test_without_a_game_picture_the_chooser_opens_with_the_no_game_notice(self):
        from msbot.ui.shell.session import NO_GAME
        s = self.session([], size=None)
        self.assertTrue(s.start())
        self.assertEqual(self.chooser_notes(), [NO_GAME])       # CHANGED in 0.1.7 (owner): tests/test_start_chooser_017


# ---------------------------------------------------------------------------------------------------------- M-2
class TestM2CatalogChooser(Base):
    def test_the_negative_fixture_is_the_recorded_mushroom_garden_title(self):
        band, t = img("mg_band"), img("mg_title")
        x, y = MG_TITLE_AT
        self.assertTrue(np.array_equal(band[y:y + t.shape[0], x:x + t.shape[1]], t))   # its recorded place
        cat = GC.Catalog(GC.ROOT)
        self.assertTrue(cat.has(MG)); self.assertNotIn(MG, MF.recognition_ids(cat, "cosmic"))   # geometry, no title

    def test_an_untitled_cosmic_frame_opens_the_catalog_chooser_with_the_corrected_note(self):
        s = self.session([mg()])                                                    # Mushroom Garden's real title
        self.assertTrue(s.start())
        note, = self.chooser_notes()
        n = len(MF.recognition_ids(s.catalog, "cosmic"))
        for want in ("not recognised automatically", "minimap open with its title visible",
                     f"works only on the {n} maps with a known minimap title", "Choose your map below",
                     "search by name, street or map id", "not verified", "before it presses any key"):
            self.assertIn(want, note)
        for bad in ("farming setup", "Practice only", "each map needs its own setup"):
            self.assertNotIn(bad, note)
        self.assertEqual(s.sleep.call_count, s.START_TRIES - 1)                     # the start-up rule's 6 pictures

    def test_rows_are_every_valid_catalog_map_with_their_facts_then_not_listed(self):
        s = self.session([mg()])
        rows = s.chooser_rows()
        self.assertEqual([r["id"] for r in rows if r["detected"]], [])               # its title is not known here
        cat, titled, rb8 = s.catalog, MF.recognition_ids(s.catalog, "cosmic"), MF.rb8_maps()
        maps = [r for r in rows if r["kind"] == "catalog"]
        self.assertEqual(sorted(r["id"] for r in maps), cat.valid())
        self.assertEqual(len(rows), len(cat.valid()) + 1)
        self.assertEqual((rows[-1]["id"], rows[-1]["kind"], rows[-1]["facts"]), (maplib.UNKNOWN_MAP_ID, "unknown", []))
        self.assertEqual({r["id"] for r in rows} & {p.id for p in self.packs}, {maplib.UNKNOWN_MAP_ID})   # no pack rows
        self.assertEqual([r["name"].lower() for r in maps], sorted(r["name"].lower() for r in maps))
        for r in maps:
            f = {x["key"]: x for x in r["facts"]}
            self.assertEqual(list(f), ["geometry", "recognition", "monsters", "validated"], r["id"])
            self.assertTrue(f["geometry"]["ok"])
            self.assertEqual(f["recognition"]["ok"], r["id"] in titled, r["id"])
            self.assertEqual(f["monsters"]["ok"], rb8.get(r["id"], 0) > 0, r["id"])
            self.assertEqual(f["validated"]["ok"], r["id"] in MF.LAB_VALIDATED, r["id"])
            self.assertEqual((r["monsters"], r["picture"], r["draft"]), ([], None, False))   # nothing to tick
            self.assertEqual(r["region"], cat.maps[r["id"]].get("street") or "")
        json.dumps(rows)
        self.assertEqual(sum(1 for r in maps if r["facts"][1]["ok"]), len(titled & set(cat.valid())))
        self.assertEqual(s.chooser_summary(), MF.summary(rows))
        self.assertTrue(s.chooser_summary().startswith(f"{len(cat.valid())} maps have geometry data; 2 are validated "
                                                        "in the lab; the others have not been validated."))
        self.assertIsNone(s.last_choice())

    def test_the_page_filter_finds_a_map_by_name_street_or_id(self):
        rows = self.session([game()]).chooser_rows()
        for q in ("henesys hunting ground ii", "victoria road", "104040001", "HUNTING GROUND II"):
            hits = [r["id"] for r in rows if q.lower() in f"{r['name']} {r['region']} {r['id']}".lower()]   # chooser.tsx
            self.assertIn(HHG2, hits, q)

    def test_the_rows_and_find_my_map_follow_the_title_check(self):
        s = self.session([game(img("hhg2_a")), game(img("hhg2_b"))])
        rows = s.chooser_rows()
        self.assertEqual([r["id"] for r in rows if r["detected"]], [HHG2])
        self.assertEqual(s.detect_map(), HHG2)
        self.assertEqual(self.shell.calls[-1], ("detected", HHG2))
        self.assertEqual(self.prompts[-1][1:], ("success", "Find my map",
                                                f"The game shows {LABEL[HHG2]} (recognised from its minimap title)."))
        s = self.session([mg()])                                                    # a map without a title
        s.chooser_rows(); self.assertIsNone(s.detect_map())
        self.assertEqual(self.shell.calls[-1], ("detected", None))
        t = self.prompts[-1][3]
        self.assertIn("minimap title was not recognised", t); self.assertIn("choose it by hand", t)
        self.assertNotIn("each map needs its own setup", t)
        s = self.session([], size=None)
        s._rows_catalog = True
        self.assertIsNone(s.detect_map())
        self.assertIn("windowed 800x600", self.prompts[-1][3])                      # no window: the Cosmic size

    def test_a_pack_chooser_switches_to_the_catalog_once_a_picture_identifies_cosmic(self):
        other = (1024, 768)                        # a picture of a client not identified: pack chooser (0.1.7: with
        s = self.session([game(size=other)], size=other)   # NO picture it is the catalog, tests/test_start_chooser_017)
        rows = s.chooser_rows()
        self.assertTrue(all("kind" not in r for r in rows)); self.assertIsNone(s.chooser_summary())
        frames = [game(img("hhg2_a")), game(img("hhg2_b"))]

        def grab():
            game_client.observe(COSMIC)
            return frames.pop(0) if len(frames) > 1 else frames[0]
        s.grab = grab
        self.shell.show_chooser = lambda note=None: (self.shell.calls.append(("chooser", note)), s.chooser_rows())
        self.assertEqual(s.detect_map(), HHG2)                                      # Find my map
        self.assertTrue(s._rows_catalog)
        self.assertEqual(self.shell.calls[-1], ("detected", HHG2))


# ---------------------------------------------------------------------------------------------------------- M-3
class TestM3ManualChoice(Base):
    def open(self, mid, frames=None):
        s = self.session(frames or [game()])
        s.chooser_rows()
        with mock.patch("msbot.maplib.build_profile", wraps=maplib.build_profile) as bp:
            ok = s.open_choice(mid)
        return s, bp, ok

    def test_a_manual_choice_needs_no_tick_and_is_recorded_chosen_not_verified(self):
        s, bp, ok = self.open(MG)
        self.assertTrue(ok)
        (args, kw), = bp.call_args_list
        self.assertNotIn("enabled", kw); self.assertTrue(maplib.is_unknown(args[1]))   # no legacy monster tick
        self.assertNotIn("Tick at least one monster to hunt.", self.texts("info"))
        self.assertEqual((s.identity, s.identity_chosen), (("cosmic", MG, LABEL[MG], None), True))
        w = s.window
        self.assertEqual(w.map_id, MG); self.assertTrue(w.startup_map["chosen"])
        mi = w.map_identity()
        self.assertEqual((mi["id"], mi["basis"]), (None, None))                    # never shown as recognised
        self.assertEqual(w.farm.sp_identity(), ("off", MG, None))                  # no title: the start gate decides
        self.assertEqual(w.farm.smart_patrol_map(), (MG, None))
        st = MF.sp_status(w)
        self.assertEqual(st["state"], "chosen")
        self.assertEqual(st["text"], "Chosen by hand, not verified - Smart Patrol checks it against the minimap "
                                     "geometry at Start, before any key")
        self.assertEqual(st["tile"], f"{w.farm._map_label(MG)} - chosen by hand, not verified")
        (_, _, text, current, title), = self.attached()
        self.assertEqual((text, current, title), (f"Map: {LABEL[MG]} - chosen by hand", MG,
                                                  "MS Farm Bot - Mushroom Garden"))
        self.assertEqual(s.last_choice(), MG)

    def test_smart_patrol_identity_rules_apply_to_a_hand_choice(self):
        """sp_identity unchanged: a verified other title = wrong map (the guard's 'wrong'); a titled map not seen =
        unconfirmed ('unseen'); the start gate alone for an untitled map ('off', above)."""
        s, _, _ = self.open(HHG2)
        w = s.window
        titled = MF.recognition_ids(w.geometry.catalog, "cosmic")
        self.assertEqual(w.farm.sp_identity(), ("off", HHG2, None))                 # not connected
        self.assertIn("needs to see this map's minimap title at Start", MF.sp_status(w)["text"])
        with mock.patch.object(w, "live_map", return_value=("NONE", None, titled)):
            self.assertEqual(w.farm.sp_identity(), ("unseen", HHG2, None))
            self.assertEqual(MF.sp_status(w)["state"], "chosen")
        with mock.patch.object(w, "live_map", return_value=("MATCH", HHG1, titled)):
            self.assertEqual(w.farm.sp_identity(), ("wrong", HHG2, HHG1))
            st, mid, shown = w.farm._sp_map_status()                                # the run's guard, unchanged
            self.assertEqual((st, mid, shown.id), ("wrong", HHG2, HHG1))
            self.assertEqual(MF.sp_status(w)["state"], "wrong")
        with mock.patch.object(w, "live_map", return_value=("MATCH", HHG2, titled)):
            self.assertEqual(w.farm.sp_identity(), ("ok", HHG2, None))
            self.assertEqual(MF.sp_status(w)["text"], "Recognised from the minimap title (checked live)")

    def test_a_hand_choice_stays_smart_patrols_map_while_the_client_is_not_identified(self):
        """Finding 6: only a client IDENTIFIED as Classic loses Smart Patrol's map. While the client is not identified
        (here the game window is not found: capture.WindowSource.grab observes no size) the hand-chosen map stays Smart
        Patrol's map and the Smart Patrol tile says so ("Map geometry: ready", never "No map geometry"); the later gates
        decide. The same window identified as Classic by its size: refused (SP_CLASSIC)."""
        s, _, ok = self.open(MG)
        self.assertTrue(ok)
        w = s.window
        game_client.observe(None)                                                   # no game window: not identified
        self.assertIsNone(game_client.client()); self.assertFalse(w.titles_on())
        self.assertEqual(w.farm.smart_patrol_map(), (MG, None))
        self.assertEqual(self.tiles(w)["area"], ("Map geometry: ready", f"Map {MG}"))
        game_client.observe(CLASSIC)                                                # identified as Classic by size
        self.assertEqual(w.farm.smart_patrol_map(), (None, w.farm.SP_CLASSIC))

    def test_the_game_showing_another_map_is_asked_and_no_opens_nothing(self):
        self.answer["confirm"] = False
        s, bp, ok = self.open(MG, frames=[game(img("hhg2_a")), game(img("hhg2_b"))])
        self.assertFalse(ok); self.assertEqual(bp.call_count, 0); self.assertIsNone(s.window)
        self.assertIsNone(s.identity); self.assertFalse(s._opening)
        self.assertEqual(self.prompts[-1][1:], ("MS Farm Bot", f"The game shows {LABEL[HHG2]}, but you chose {LABEL[MG]}."
                                                f"\n\nOpen the bot with {LABEL[MG]} anyway? Smart Patrol does not start "
                                                "while the game shows another map."))

    def test_not_listed_opens_the_unknown_setup_without_an_identity(self):
        s, bp, ok = self.open(maplib.UNKNOWN_MAP_ID)
        self.assertTrue(ok); self.assertIsNone(s.identity); self.assertTrue(maplib.is_unknown(s.pack))
        self.assertIsNone(s.window.map_id)
        self.assertEqual(s.window.farm.smart_patrol_map(), (None, s.window.farm.SP_NO_MAP))
        st = MF.sp_status(s.window)
        self.assertEqual((st["state"], st["facts"]), ("none", []))
        self.assertEqual(self.attached()[0][2:4], ("Map: not listed - chosen by hand", maplib.UNKNOWN_MAP_ID))

    def test_only_shown_catalog_rows_open(self):
        s = self.session([game()]); s.chooser_rows()
        for bad in ("999999999", "henesys_hunting_ground_1", ""):
            self.assertFalse(s.open_choice(bad), bad)
        self.assertIsNone(s.window)


# ---------------------------------------------------------------------------------------------------------- M-4
class TestM4ClassicAndUnknownClientKeepThePackPath(Base):
    CLASSIC_NOTE = ("The map was not recognised automatically ({}). The minimap title may be hidden or unreadable - for "
                    "example the minimap is closed or minimised, another window covers the top-left of the game, a "
                    "loading screen - or this map has no farming setup yet. Choose your map below (or Unknown map, "
                    "Practice only).")

    CLASSIC_CATALOG_NOTE = ("The map was not recognised automatically ({}). The minimap title may be hidden or unreadable "
                            "- for example the minimap is closed or minimised, another window covers the top-left of the "
                            "game, a loading screen - or this map has no farming setup yet, or its minimap title is not "
                            "verified for the Classic client (automatic recognition on Classic works only on the 2 maps "
                            "with a verified title). Choose your map below (or Unknown map, Practice only).")

    def check_pack_path(self, size, classic=False):
        """The pack chooser. classic: CHANGED in 0.1.7 (T2) - a client identified as Classic is checked against the
        catalog's verified Classic titles, never the pack titles (tests/test_classic_startup_identity_017); the chooser
        that follows is still the pack chooser."""
        s = self.session([game(size=size)], size=size)
        if classic:
            with mock.patch.object(maplib, "identify", side_effect=AssertionError("pack titles")):
                self.assertTrue(s.start())
            note, = self.chooser_notes()
            self.assertEqual(note, self.CLASSIC_CATALOG_NOTE.format("no map title >= 0.9 (best 0.00)"))
            self.assertIsNone(s.client)
        else:
            with mock.patch.object(s, "_catalog_pack", side_effect=AssertionError("catalog path")):
                self.assertTrue(s.start())
            note, = self.chooser_notes()
            self.assertEqual(note, self.CLASSIC_NOTE.format("best title match 0.00, 0.90 needed"))
        self.assertFalse(s.catalog_flow); self.assertIsNone(s.identity)
        rows = s.chooser_rows()
        self.assertEqual([r["id"] for r in rows], [p.id for p in self.packs])     # the pack chooser
        self.assertTrue(all("kind" not in r and "monsters" in r for r in rows))
        self.assertIsNone(s.chooser_summary())
        return s

    NO_WINDOW_CLASSIC = "The game window was not found. Start MapleStory (windowed 1366x768) and try again."
    NO_WINDOW_BOTH = ("The game window was not found. Start MapleStory in a window (Cosmic 800x600, Classic 1366x768) "
                      "and try again.")

    def no_window(self, s):
        """Find my map when the game window is gone - the real path: capture.WindowSource.grab finds no window,
        observes None (no client size) and gives no picture. -> the notice's text."""
        def grab():
            game_client.observe(None)
            return None
        s.grab = grab
        self.assertIsNone(s.detect_map())
        return self.prompts[-1][3]

    def old_lines(self, s, size):
        """M-4 in a Smart Patrol mode (a release build always is): a set-up opened from the pack chooser (the game
        window back, `size`) shows the legacy lines - the Maps page without a Smart Patrol map status (maps.tsx then
        shows the selected set-up, as in 0.1.2), the Map check tile "Setup: <set-up> - not connected", the F-13 Smart
        Patrol tile and the pack header. The Smart Patrol tile of a client identified as Classic: CHANGED in 0.1.3
        (finding 6) to its own true line, "Cosmic client only" with SP_CLASSIC; a client not identified: as in 0.1.2."""
        s.grab = lambda: (game_client.observe(size), game(size=size))[1]
        pack = next(p for p in self.packs if not maplib.is_unknown(p) and s.monsters(p))
        s.set_ticks(pack.id, [s.monsters(pack)[0]["id"]])
        self.assertTrue(s.open_choice(pack.id))
        w = s.window
        self.assertEqual(w.settings_model.mode, "smart_patrol"); self.assertFalse(w.titles_on())
        self.assertIsNone(w.map_id)
        d = self.maps_page(w)
        self.assertIsNone(d["smart_patrol"]); self.assertIsNone(d["identity"])
        self.assertEqual((d["selected"]["id"], d["selected"]["name"]), (pack.id, pack.name))
        self.assertIsNone(MF.sp_status(w))
        t = self.tiles(w)
        self.assertEqual(t["map"], ("Not checked", f"Setup: {pack.name} - not connected"))     # not "Classic profile"
        if game_client.client() == game_client.CLASSIC:                                         # finding 6
            self.assertEqual(t["area"], ("Cosmic client only", w.farm.SP_CLASSIC))
        else:
            self.assertEqual(t["area"], ("No map geometry", "Smart Patrol cannot run here"))   # F-13, as in 0.1.2
        self.assertEqual(self.attached()[-1][2], f"Map: {pack.name} ({pack.region})" +
                         (maplib.DRAFT_SUFFIX if pack.draft else ""))
        return w

    def test_classic(self):
        s = self.check_pack_path(CLASSIC, classic=True)
        self.assertEqual(game_client.client(), "classic")
        self.assertEqual(self.no_window(s), self.NO_WINDOW_BOTH)    # Automatic: CHANGED in 0.1.3 (accepted) - with no
        self.assertIsNone(game_client.client())                      # window the client is not identified: both sizes
        game_client.set_manual(game_client.CLASSIC)                  # Settings > Game client = Classic
        self.assertEqual(self.no_window(s), self.NO_WINDOW_CLASSIC)  # the Classic text, unchanged
        game_client.set_manual(game_client.AUTO)
        self.old_lines(s, CLASSIC)
        self.assertEqual(game_client.client(), "classic")

    def test_an_unknown_client(self):
        s = self.check_pack_path((1024, 768))
        self.assertIsNone(game_client.client())
        self.assertEqual(self.no_window(s), self.NO_WINDOW_BOTH)    # 0.1.3: both real window sizes
        self.old_lines(s, (1024, 768))
        self.assertIsNone(game_client.client())

    def test_a_manual_classic_choice_wins_over_an_800x600_window(self):
        game_client.save(self.store, game_client.CLASSIC)          # Settings > Game client = Classic (saved: the bot
        s = self.check_pack_path(COSMIC, classic=True)              # window loads it when it opens)
        self.assertFalse(s.cosmic_catalog())
        self.assertEqual(self.no_window(s), self.NO_WINDOW_CLASSIC)
        self.old_lines(s, COSMIC)
        self.assertEqual((game_client.client(), game_client.measured()), ("classic", COSMIC))


# ---------------------------------------------------------------------------------------------------------- M-7
class TestM7LabPathUnchanged(Base):
    release_config = False

    def test_the_lab_launcher_keeps_its_catalog_client_and_pack_chooser(self):
        from msbot import modern_app
        from msbot.map_titles import MapTitleStore
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}), mock.patch.object(release, "is_release", return_value=False):
            self.assertTrue(maplib.lab_mode())
            cat = modern_app.startup_catalog()
            self.assertIsInstance(cat.user_titles, MapTitleStore)                   # the lab's own calibrations
            self.assertEqual(modern_app.startup_client(cat), "cosmic")              # as before
            s = self.session([game()])
            self.assertEqual(s.client, "cosmic")
            self.assertFalse(s.cosmic_catalog())                                    # the lab keeps its own path
            self.assertTrue(all("kind" not in r for r in s.chooser_rows()))

    def test_outside_the_lab_and_release_a_development_checkout_reads_the_catalog_read_only(self):
        from msbot import modern_app
        with mock.patch.object(release, "is_release", return_value=False), mock.patch.object(release, "lab_mode",
                                                                                              return_value=False):
            cat = modern_app.startup_catalog()
            self.assertIsNone(cat.user_titles); self.assertIsNone(modern_app.startup_client(cat))

    def test_a_broken_catalog_never_blocks_the_start(self):
        from msbot import modern_app
        with mock.patch.object(GC, "Catalog", side_effect=OSError("broken")), self.assertLogs("msbot.ui", "WARNING"):
            self.assertIsNone(modern_app.startup_catalog())


# ---------------------------------------------------------------------------------------------------------- D-1
@unittest.skipUnless(MF.rb8_root().is_dir(), "R-B8 monster catalog not available")
class TestD1FourIndependentFacts(unittest.TestCase):
    def setUp(self):
        self.cat = GC.Catalog(GC.ROOT)
        self.titled = MF.recognition_ids(self.cat, "cosmic")
        self.rb8 = MF.rb8_maps()

    def f(self, mid, titled=None, rb8=None):
        return MF.facts(self.cat, mid, self.titled if titled is None else titled, self.rb8 if rb8 is None else rb8)

    def test_pinned_facts(self):
        self.assertFalse(self.rb8.get(TOWN))                                        # a VALID map without R-B8 data
        want = {FSOE: (True, True, 2, True),          # title: the linked lab title
                HHG2: (True, True, 4, True),          # title: the catalog's built-in one
                MG: (True, False, 3, False),          # geometry, no title for the installed build
                TOWN: (True, False, 0, False)}        # geometry, no monster data
        for mid, (g, r, m, v) in want.items():
            self.assertEqual(self.f(mid), {"geometry": g, "recognition": r, "monsters": m, "validated": v}, mid)
        texts = {x["key"]: x["text"] for x in MF.fact_texts(self.f(TOWN))}
        self.assertEqual(texts["monsters"], "No monster data - Smart Patrol cannot recognise monsters to attack here")
        self.assertEqual(texts["recognition"], "Not recognised automatically - choose it by hand")
        self.assertEqual(texts["validated"], "Not validated in the lab")
        self.assertEqual({x["key"]: x["text"] for x in MF.fact_texts(self.f(HHG2))},
                         {"geometry": "Map geometry: yes", "recognition": "Recognised automatically (minimap title)",
                          "monsters": "Monster data: 4 monster types listed",
                          "validated": "Validated in the lab (with known limitations)"})
        self.assertFalse(self.f(maplib.UNKNOWN_MAP_ID)["geometry"])                 # "not listed": no geometry
        one = {x["key"]: x["text"] for x in MF.fact_texts(dict(self.f(HHG2), monsters=1))}
        self.assertEqual(one["monsters"], "Monster data: 1 monster type listed")

    def test_each_fact_follows_only_its_own_source(self):
        base = self.f(HHG2)
        self.assertEqual(self.f(HHG2, titled=frozenset()), dict(base, recognition=False))
        self.assertEqual(self.f(HHG2, rb8={"x": 1}), dict(base, monsters=0))
        with mock.patch.object(MF, "LAB_VALIDATED", frozenset()):
            self.assertEqual(self.f(HHG2), dict(base, validated=False))
        with mock.patch.object(self.cat, "has", return_value=False):
            self.assertEqual(self.f(HHG2), dict(base, geometry=False))

    def test_the_monster_index_is_the_meta_json_map_lists(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        for mon, maps in (("100100", [104040001, "104040001", "x"]), ("100101", ["4040001"]), ("abc", [HHG2])):
            (d / mon).mkdir(); (d / mon / "meta.json").write_text(json.dumps({"frames": [], "maps": maps}), "utf-8")
        (d / "100102").mkdir(); (d / "100102" / "meta.json").write_text("{bad", "utf-8")
        with self.assertLogs("msbot.map_facts", "WARNING"):
            self.assertEqual(MF.rb8_maps(d), {HHG2: 1, "004040001": 1})          # one count per monster, ids normalised
        with self.assertLogs("msbot.map_facts", "WARNING"):
            self.assertEqual(MF.rb8_maps(d / "missing"), {})                     # no catalog: no map has monster data

    def test_the_lab_validated_rule(self):
        """The source is VM2 and V2 (accepted with documented limitations; FSoE also VM4). V3's verdict is FAIL (K1):
        it is named only as NOT the source, never cited as the acceptance."""
        self.assertEqual(MF.LAB_VALIDATED, frozenset({FSOE, HHG2}))
        src = (ROOT / "msbot" / "map_facts.py").read_text(encoding="utf-8")
        for report in ("VM2_LAB_VALIDATION_REPORT.md", "V2_LAB_VALIDATION_REPORT.md", "VM4_LAB_VALIDATION_REPORT.md"):
            self.assertIn(report, src)
        self.assertNotIn("V3_INTEGRATION_VALIDATION_REPORT", src)
        self.assertIn("FAIL (K1), so it is NOT a source", src)


@unittest.skipUnless(MF.rb8_root().is_dir(), "R-B8 monster catalog not available")
class TestD1MonsterFactAgainstTheR8Catalog(unittest.TestCase):
    """Finding 3: the monster fact COUNTS LISTED monster types and says so. Cross-checked against the R-B8 catalog itself
    (rb8.catalog: its map index and its reference rules, built once into a temporary cache - about 10 s; never the
    lab's cache): a "partial" map (Monkey Swamp I: 2 listed, 1 with a usable reference) and a full one (Henesys
    Hunting Ground II: 4 listed, 4 usable). Counting usable references would decode every sprite (no R-B8 cache in a
    release build), so the text never claims recognition."""

    @classmethod
    def setUpClass(cls):
        from rb8 import catalog as RC
        cls.tmp = Path(tempfile.mkdtemp())
        cls.rc = RC.Catalog(MF.rb8_root(), cls.tmp / "rb8_cache").load()
        cls.cat = GC.Catalog(GC.ROOT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def usable(self, mid):
        status, refs = self.rc.references_for_map(mid)
        return status, len(set().union(*(r["monsters"] for r in refs))) if refs else 0

    def text(self, mid):
        f = MF.facts(self.cat, mid, frozenset(), MF.rb8_maps())
        return f["monsters"], next(x["text"] for x in MF.fact_texts(f) if x["key"] == "monsters")

    def test_the_listed_counts_are_the_r8_map_index(self):
        self.assertEqual(MF.rb8_maps(), {m: len(v) for m, v in self.rc.by_map.items()})

    def test_a_partial_and_a_full_map(self):
        for mid, (status, listed, usable) in ((MS1, ("partial", 2, 1)), (HHG2, ("ok", 4, 4))):
            self.assertEqual(self.usable(mid), (status, usable), mid)
            self.assertEqual(len(self.rc.by_map[mid]), listed, mid)
            self.assertEqual(self.text(mid), (listed, f"Monster data: {listed} monster types listed"), mid)

    def test_no_monster_text_claims_recognition(self):
        partial = [m for m in self.rc.by_map if self.rc.references_for_map(m)[0] != "ok"]
        self.assertGreaterEqual(len(partial), 2)                    # 11 partial + 1 without usable reference today
        for mid in partial + [HHG2]:
            n, t = self.text(mid)
            self.assertTrue(t.endswith(" listed"), t)
            self.assertNotRegex(t.lower(), r"recogni[sz]|usable|detect", mid)


# ---------------------------------------------------------------------------------------------------------- M-6 / D-2
class TestM6D2Texts(Base):
    """No text claims verification unless the title check or the start gate verified the map; no text implies full
    support of a map that is not validated in the lab (the chooser rows, the summary, the map status and its tile)."""
    CLAIMS = re.compile(r"\b(supported|fully|guaranteed|ready to farm|works on)\b", re.I)

    def check(self, text, where):
        for m in re.finditer(r"verified", text, re.I):
            self.assertRegex(text[max(0, m.start() - 4):m.end()].lower(), r"not verified", f"{where}: {text}")
        self.assertIsNone(self.CLAIMS.search(text), f"{where}: {text}")

    def test_rows_summary_and_status_texts(self):
        s = self.session([game()])
        self.assertTrue(s.start())
        self.check(self.chooser_notes()[0], "start note")
        rows = s.chooser_rows()
        self.check(s.chooser_summary(), "summary")
        for r in rows:
            for t in [r["name"], r["region"], r.get("note") or ""] + [x["text"] for x in r["facts"]]:
                self.check(t, r["id"])
            if r["id"] not in MF.LAB_VALIDATED:
                self.assertFalse(any(x["key"] == "validated" and x["ok"] for x in r["facts"]), r["id"])
                self.assertNotIn("Validated in", " ".join(x["text"] for x in r["facts"]), r["id"])
        s.detect_map()
        for t in self.texts("notify"):
            self.check(t, "find my map")
        for mid in (MG, HHG2, maplib.UNKNOWN_MAP_ID):
            s.window = None; self.shell.phase = "choose_map"; self.shell.calls.clear()
            self.assertTrue(s.open_choice(mid), mid)
            self.check(self.attached()[0][2], f"window text {mid}")
            st = MF.sp_status(s.window)
            for t in [st["text"], st["tile"]] + [x["text"] for x in st["facts"]]:
                self.check(t, f"status {mid}")
            for key, (value, sub) in self.tiles(s.window).items():
                self.check(f"{value} {sub}", f"tile {key} {mid}")

    def test_the_map_check_and_smart_patrol_tiles_of_a_cosmic_window(self):
        """Finding 2: a Cosmic window in Smart Patrol mode without a Smart Patrol map ("My map is not listed", no live
        title) names its set-up ("Setup: Unknown map - not connected", the 0.1.2 line), never "Classic profile"; with a
        map chosen by hand both tiles name it and the Smart Patrol tile says it is not verified."""
        s = self.session([mg()]); s.chooser_rows()
        self.assertTrue(s.open_choice(maplib.UNKNOWN_MAP_ID))
        w = s.window
        self.assertTrue(w.titles_on()); self.assertEqual(w.settings_model.mode, "smart_patrol")
        self.assertEqual(w.farm.smart_patrol_map(), (None, w.farm.SP_NO_MAP))
        t = self.tiles(w)
        self.assertEqual(t["map"], ("Not checked", "Setup: Unknown map - not connected"))
        self.assertEqual(t["area"], ("No map geometry", "Smart Patrol cannot run here"))
        self.assertNotIn("Classic", " ".join(f"{v} {x}" for v, x in t.values()))
        s.window = None; self.shell.phase = "choose_map"
        self.assertTrue(s.open_choice(MG))
        t = self.tiles(s.window); label = s.window.farm._map_label(MG)
        self.assertEqual(t["map"], ("Not checked", f"Setup: {label} - not connected"))
        self.assertEqual(t["area"], ("Map geometry: ready", f"{label} - chosen by hand, not verified"))

    def test_window_headers_make_no_claim_about_the_current_map(self):
        """Finding 7: the window header is set once, when the bot opens - it says how the window was opened for the map
        and nothing that can turn false later (the current map, its verification, whether Smart Patrol can run)."""
        stale = re.compile(r"verified|recognised from|Smart Patrol|cannot|can run|no map geometry", re.I)
        s = self.session([game(img("hhg2_a")), game(img("hhg2_b"))])
        self.assertTrue(s.start())
        headers = [self.attached()[-1][2]]
        for mid in (MG, maplib.UNKNOWN_MAP_ID):
            s = self.session([mg()]); s.chooser_rows()
            self.assertTrue(s.open_choice(mid), mid)
            headers.append(self.attached()[-1][2])
        self.assertEqual(headers, [f"Map: {LABEL[HHG2]} - identified at start-up from the minimap title",
                                   f"Map: {LABEL[MG]} - chosen by hand", "Map: not listed - chosen by hand"])
        for h in headers:
            self.assertNotRegex(h, stale)

    def test_the_chooser_and_maps_screens_never_claim_verified(self):
        for name in ("chooser.tsx", "maps.tsx"):
            src = (ROOT / "webui" / "src" / "screens" / name).read_text(encoding="utf-8")
            for m in re.finditer(r"verified", src, re.I):
                self.assertRegex(src[max(0, m.start() - 4):m.end()].lower(), r"not verified", name)


# ---------------------------------------------------------------------------------------------------------- finding 6
class TestFinding6ClassicSettingAfterAStartupIdentity(_Panel):
    """Review round 2, finding 6, through the REAL Smart Patrol start chain (FarmPanel.start_farm in the real MainWindow,
    the release configuration; the real lab verification with its Windows values injected, the real S1 gate with the
    window's process injected, the real SmartPatrolRun; fakes only for the capture (FakeApi), the keyboard (a recording
    mock), the key-release guard (never a real one) and R-B8 - tests/test_f13_app_wiring._Panel).

    Case: Henesys Hunting Ground II identified at start-up (apply_identity: the window's map = 104040001), then the user
    sets Settings > Game client = Classic while the game window stays 800x600. titles_on() is then False, live_map() None,
    and sp_identity (unchanged, section 2.3) answers 'off' for the window's map. In 0.1.2 this Start was refused (no Smart
    Patrol map: map_id was never set outside the lab, and the pack link already requires a Cosmic client).

    FIXED (the user approved fixing it): a client IDENTIFIED as Classic - the user's Settings choice or measured by the
    window size - has no Smart Patrol map outside the lab (FarmPanel.smart_patrol_map: SP_CLASSIC, its own true text), so
    this Start is refused before anything is built (Classic stays offline / read-only). A client NOT identified keeps
    its chosen map: TestM3ManualChoice.test_a_hand_choice_stays_smart_patrols_map_while_the_client_is_not_identified."""

    def setUp(self):
        super().setUp()
        c = configuration(**{R: "1"}); c.start(); self.addCleanup(c.stop)          # the release configuration
        self.addCleanup(lambda: (game_client.set_manual(game_client.AUTO), game_client.observe(None)))

    def test_start_after_switching_the_game_client_setting_to_classic(self):
        self.assertTrue(release.is_release()); self.assertFalse(maplib.lab_mode())
        w = self.make(mid=HHG2, lab=InjectedLab(self.calls, **good()), size=COSMIC); f = w.farm
        del w.live_map                                                                 # the REAL title check
        f.input_blocked = lambda hwnd: (self.calls.append("S1"),
                                        inp.input_blocked_reason(hwnd, process_name=lambda h: inp.LAB_GAME_EXE))[1]
        f.sp_run_factory = None                                                        # the REAL SmartPatrolRun
        MapSession.apply_identity(SimpleNamespace(identity=("cosmic", HHG2, LABEL[HHG2], None), identity_chosen=False),
                                  w)                                                   # identified at start-up
        self.assertEqual((w.map_id, w.startup_map["chosen"]), (HHG2, False))
        self.assertTrue(pump(lambda: game_client.client() == game_client.COSMIC, 5))  # Automatic, 800x600
        # Cosmic: the title is not seen on the synthetic scene -> unconfirmed, Start refused (the existing rule)
        self.assertEqual(f.sp_identity()[:2], ("unseen", HHG2))
        f.start_farm()
        self.assertIn("cannot confirm the map", self.warned.call_args[0][0]); self.nothing_built()
        # Settings > Game client = Classic (the settings model -> msbot.client.save), the window stays 800x600
        w.settings_model.set(game_client.KEY, game_client.CLASSIC)
        self.assertEqual((game_client.client(), game_client.measured()), (game_client.CLASSIC, COSMIC))
        self.assertFalse(w.titles_on()); self.assertIsNone(w.live_map())
        self.assertEqual(f.sp_identity(), ("off", HHG2, None))                        # unchanged (the run's guard)
        self.assertEqual(f.smart_patrol_map(), (None, f.SP_CLASSIC))                  # refused (0.1.2: SP_NO_MAP)
        self.assertIsNone(MF.sp_status(w))                                            # the screens: legacy lines
        self.calls.clear(); self.warned.reset_mock()
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], f.SP_CLASSIC)
        self.assertEqual(self.calls, ["lab.verify"])                                   # the pre-check, then refused
        self.nothing_built()                                                           # no guard, keyboard or run
        self.assertEqual(self.downs(), [])

    def test_classic_chosen_while_the_start_confirmation_is_open(self):
        """Re-check finding: the Start confirmation is a question that stays open; the client setting can change
        meanwhile (titles_on() then turns False and the map guard would only read 'off'). After the answer Smart
        Patrol's map is checked again: Settings > Game client = Classic -> refused with SP_CLASSIC before the lab
        verification begins, the guard disarmed, nothing built, no key-down."""
        self.assertTrue(release.is_release()); self.assertFalse(maplib.lab_mode())
        w = self.make(mid=HHG2, lab=InjectedLab(self.calls, **good()), size=COSMIC); f = w.farm
        verified = w.live_map                                                          # the fixture: HHG2 VERIFIED
        w.live_map = lambda: verified() if w.titles_on() else None                     # as MainWindow.live_map
        self.assertEqual(game_client.client(), game_client.COSMIC)
        self.assertEqual(f.smart_patrol_map(), (HHG2, None))

        def confirm(title, text):                                                      # Classic chosen meanwhile
            self.calls.append("confirm"); w.settings_model.set(game_client.KEY, game_client.CLASSIC)
            return True
        f.confirm = confirm
        self.calls.clear(); self.warned.reset_mock()
        f.start_farm()
        self.assertEqual(game_client.client(), game_client.CLASSIC)
        self.assertEqual(self.warned.call_args[0][0], f.SP_CLASSIC)
        self.assertEqual(self.calls[:3], ["lab.verify", "guard.start", "confirm"])
        self.assertNotIn("lab.begin", self.calls)
        self.nothing_built(guard=True)                                                 # the guard armed, then sent away
        self.assertEqual(self.downs(), [])


class TestFinding6ClassicIdentifiedBySize(_Panel):
    """Finding 6, the size half of the rule: Automatic, the game window 1366x768, so msbot.client identifies Classic by
    size - Smart Patrol has no map there (SP_CLASSIC: its Start, the Farming page's refusal line), even with a map the
    window was opened for. The release configuration (never lab mode) with the F-13 fixture's passing lab verification
    (FakeLab), so the Start reaches the map check, as tests/test_f13_app_wiring.TestStartChain checks SP_NO_MAP (the REAL
    lab verification refuses a window that is not 800x600 earlier, by its own size check)."""

    def setUp(self):
        super().setUp()
        c = configuration(**{R: "1"}); c.start(); self.addCleanup(c.stop)          # the release configuration
        self.addCleanup(lambda: (game_client.set_manual(game_client.AUTO), game_client.observe(None)))

    def test_a_client_identified_as_classic_by_its_window_size_is_refused(self):
        self.assertTrue(release.is_release()); self.assertFalse(maplib.lab_mode())
        w = self.make(mid=HHG2, size=CLASSIC); f = w.farm                            # the REAL title check
        self.assertTrue(pump(lambda: game_client.client() == game_client.CLASSIC, 5))
        self.assertEqual((game_client.manual(), game_client.source()), (game_client.AUTO, "automatic"))
        self.assertFalse(w.titles_on()); self.assertIsNone(w.live_map())
        self.assertEqual(w.map_id, HHG2)
        self.assertEqual(f.smart_patrol_map(), (None, f.SP_CLASSIC))
        from msbot.ui.page_data import PageData
        page = PageData(SimpleNamespace(classic=w), SimpleNamespace(catalog=SimpleNamespace(maps={})))
        self.assertEqual(page.smart_patrol()["map_refusal"], f.SP_CLASSIC)           # where SP_NO_MAP shows
        from msbot.ui.shell.facade import AppFacade
        tiles = {t.key: (t.value, t.sub) for t in AppFacade(w).view().tiles}
        self.assertEqual(tiles["area"], ("Cosmic client only", f.SP_CLASSIC))       # the Smart Patrol tile
        self.calls.clear(); self.warned.reset_mock()
        f.start_farm()
        self.assertEqual(self.warned.call_args[0][0], f.SP_CLASSIC)
        self.assertEqual(self.calls, ["lab.verify"])                                   # the pre-check, then refused
        self.nothing_built()
        self.assertEqual(self.downs(), [])


if __name__ == "__main__":
    unittest.main()
