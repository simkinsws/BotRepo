"""0.1.7 T2 (owner, 2026-12-14): the app's start-up map recognition of a client identified as CLASSIC uses the catalog
path - the catalog's verified Classic titles (geometry_catalog.recognition_titles(catalog, "classic"): 104040000 and
100040000, C3) and the title_check rule (2 agreeing pictures) - instead of the legacy pack titles.
- a verified Classic title opens its pack linked for Classic (pack_links), the identity recorded as ("classic", id, ...);
  the window keeps its set-up's values (no map settings: they are keyed by the map id alone, shared with Cosmic);
- a Classic map without a verified title stays unrecognised (the pack chooser, manual choice): never guessed, even where
  the legacy pack title would have matched;
- a client not identified and a session without a catalog keep the pack titles; Cosmic is tested unchanged by
  tests/test_map_identity_013, tests/test_start_chooser_017 and tests/test_startup_identity;
- the session's client is not left at Classic: the 0.1.7 no-game chooser rule (session.py) keeps working.
OFFLINE: no game, no input, no web page - the session and fake shell of tests/test_map_identity_013 (release
configuration patched there). The stored Classic recordings are read in place (skipped when absent)."""
import glob
import json
import unittest
from pathlib import Path
from unittest import mock

import cv2

from msbot import client as game_client
from msbot import geometry_catalog as GC
from msbot import maplib
from msbot.ui.shell.session import NO_GAME
from tests.test_map_identity_013 import CLASSIC, FSOE, HHG1, LABEL, ROOT, Base, game

RECORDINGS = Path("C:/GIT/MapleStoryFarmingBot/research/l1_coverage/classic")
C0 = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/poc_out/v017_classic_compat/c0_before_46d0873.json")
LINKED = {HHG1: "henesys_hunting_ground_1", FSOE: "forest_south_of_ellinia"}
UNVERIFIED = ("perion_street_corner", "forest_of_wisdom", "snail_garden", "mushroom_garden", "dangerous_forest",
              "a_split_road", "field_west_of_amherst")
NOTE = ("The map was not recognised automatically ({}). The minimap title may be hidden or unreadable - for example the "
        "minimap is closed or minimised, another window covers the top-left of the game, a loading screen - or this "
        "map has no farming setup yet, or its minimap title is not verified for the Classic client (automatic "
        "recognition on Classic works only on the 2 maps with a verified title). Choose your map below (or Unknown "
        "map, Practice only).")


def classic_band(mid):
    """A 1366 x 768 picture with the catalog's Classic reference band of `mid` (a lossless crop of a recorded Classic
    frame, C3) at its top-left."""
    band = GC.Catalog(GC.ROOT).title_band("classic", mid)
    f = game(size=CLASSIC); f[:band.shape[0], :band.shape[1]] = band
    return f


def pack_title(pack, size=CLASSIC, folder=None):
    """A picture of `size` with a pack's own Classic title (maps/<pack>/title.png; folder: another title file)."""
    t = cv2.imread(str(folder or (ROOT / "maps" / pack / "title.png")))
    f = game(size=size); f[40:40 + t.shape[0], 60:60 + t.shape[1]] = t
    return f


class TestClassicStartUp(Base):
    def test_a_verified_classic_title_opens_its_linked_setup(self):
        for mid, pid in LINKED.items():
            s =self.session([classic_band(mid)], size=CLASSIC)
            self.assertTrue(s.start(), mid)
            self.assertEqual(self.chooser_notes(), [], mid)                         # no chooser
            self.assertEqual(s.sleep.call_count, 1, mid)                            # 2 agreeing pictures
            self.assertEqual((s.pack.id, s.identity, s.identity_chosen), (pid, ("classic", mid, LABEL[mid], pid), False))
            self.assertIsNone(s.client); self.assertFalse(s.catalog_flow)           # not the Cosmic catalog flow
            w = s.window
            self.assertIsNone(w.map_id); self.assertIsNone(w.startup_map)         # no map settings, no Cosmic display
            self.assertEqual(w.farm.smart_patrol_map(), (None, w.farm.SP_CLASSIC))  # Smart Patrol still refuses Classic
            self.assertEqual(self.attached()[-1][2], f"Map: {s.pack.name} ({s.pack.region})" +     # the pack header
                             (maplib.DRAFT_SUFFIX if s.pack.draft else ""))
            self.assertEqual(self.store.load_app()["active_profile"], pid)

    def test_the_classic_check_uses_only_the_verified_classic_titles(self):
        s = self.session([classic_band(HHG1)], size=CLASSIC)
        seen = []
        real = s._title_run
        with mock.patch.object(s, "_title_run", side_effect=lambda titles, *a, **k: (seen.append(
                [m for m, _ in titles]), real(titles, *a, **k))[1]), \
                mock.patch.object(maplib, "identify", side_effect=AssertionError("pack titles")):
            self.assertTrue(s.start())
        self.assertEqual(seen, [sorted(LINKED)])
        self.assertEqual(seen[0], [m for m, _ in GC.recognition_titles(s.catalog, "classic")])

    def test_a_classic_map_without_a_verified_title_is_never_guessed(self):
        for pack in UNVERIFIED:
            f = pack_title(pack)
            game_client.observe(CLASSIC)
            self.assertEqual(maplib.recognised(f, self.packs).id, pack)            # the legacy pack titles would match
            s = self.session([f], size=CLASSIC)
            self.assertTrue(s.start(), pack)
            note, = self.chooser_notes()
            self.assertTrue(note.startswith("The map was not recognised automatically ("), pack)
            self.assertEqual(note, NOTE.format(note[len("The map was not recognised automatically ("):
                                               note.index("). The minimap")]), pack)
            self.assertIsNone(s.identity, pack); self.assertIsNone(s.window, pack); self.assertIsNone(s.client, pack)
            rows = s.chooser_rows()                                                 # the pack chooser: a manual choice
            self.assertEqual([r["id"] for r in rows], [p.id for p in self.packs], pack)

    def test_a_cosmic_title_in_a_classic_window_is_not_recognised(self):
        f = pack_title("forest_south_of_ellinia", folder=ROOT / "lab_titles" / "forest_south_of_ellinia.png")
        s = self.session([f], size=CLASSIC)
        self.assertTrue(s.start())
        self.assertEqual(len(self.chooser_notes()), 1); self.assertIsNone(s.identity)

    def test_settings_classic_over_an_800x600_window_uses_the_classic_titles(self):
        game_client.set_manual(game_client.CLASSIC)                                 # the user's choice wins
        s = self.session([classic_band(HHG1)], size=(800, 600))
        self.assertTrue(s.start())
        self.assertEqual(s.identity, ("classic", HHG1, LABEL[HHG1], LINKED[HHG1]))

    def test_the_chooser_rules_after_a_classic_start_up(self):
        """The session's client is not left at Classic: without a game picture the 0.1.7 rule gives the Cosmic catalog
        rows for Automatic (Cosmic ids, Cosmic client) and the packs for Settings Classic, as without the Classic start."""
        s = self.session([game(size=CLASSIC)], size=CLASSIC)
        self.assertTrue(s.start())
        self.assertIsNone(s.client)
        s.grab = lambda: (game_client.observe(None), None)[1]                       # the game window is gone
        s.choose()
        self.assertEqual(self.chooser_notes()[-1], NO_GAME)
        rows = s.chooser_rows()
        self.assertTrue(all(r.get("kind") in ("catalog", "unknown") for r in rows))
        self.assertEqual(s.client, "cosmic")
        s.client = None
        game_client.set_manual(game_client.CLASSIC)
        s.choose()
        self.assertEqual([r["id"] for r in s.chooser_rows()], [p.id for p in self.packs])
        self.assertIsNone(s.client)


class TestUnidentifiedAndNoCatalogUnchanged(Base):
    def test_a_client_not_identified_keeps_the_pack_titles(self):
        for pack in ("henesys_hunting_ground_1", "perion_street_corner"):
            s = self.session([pack_title(pack, size=(1024, 768))], size=(1024, 768))
            with mock.patch.object(s, "_catalog_pack", side_effect=AssertionError("catalog path")):
                self.assertTrue(s.start(), pack)
            self.assertIsNone(game_client.client())
            self.assertEqual((s.pack.id, s.identity, s.client), (pack, None, None), pack)

    def test_without_a_catalog_a_classic_client_keeps_the_pack_titles(self):
        from msbot.ui.shell.session import ShellSession
        from tests.test_react_shell import FakeShell
        f = pack_title("perion_street_corner")
        self.shell = FakeShell()
        s = ShellSession(self.shell, self.store, self.packs, grab=lambda: (game_client.observe(CLASSIC), f)[1],
                         catalog=None, client=None, window_factory=self.window_factory)
        s.sleep = mock.Mock()
        self.assertFalse(s.classic_catalog())
        self.assertTrue(s.start())
        self.assertEqual((s.pack.id, s.identity), ("perion_street_corner", None))


@unittest.skipUnless(RECORDINGS.is_dir() and C0.is_file(), "the stored Classic recordings are not present")
class TestOnTheStoredClassicRecordings(Base):
    """Two consecutive located frames (the C0 run's minimap) of each stored Classic recording, whole 1366 x 768 pictures
    read in place: the start-up check opens the verified map's linked set-up."""

    def test_each_recording_opens_its_verified_map(self):
        rows = json.loads(C0.read_text(encoding="utf-8"))
        for rec, pack in (("dev_hhg1_omw_stump", "henesys_hunting_ground_1"), ("val_hhg1", "henesys_hunting_ground_1"),
                          ("val_ellinia_south", "forest_south_of_ellinia")):
            files = sorted(glob.glob(str(RECORDINGS / rec / "frame_*.png")))[::2]
            located = [f for f, r in zip(files, rows[f"{rec} as {pack}"]) if r["minimap"]][:2]
            frames = [cv2.imread(f) for f in located]
            self.assertEqual([fr.shape[:2] for fr in frames], [(768, 1366)] * 2, rec)
            s = self.session(frames, size=CLASSIC)
            self.assertTrue(s.start(), rec)
            mid = {v: k for k, v in LINKED.items()}[pack]
            self.assertEqual((s.pack.id, s.identity), (pack, ("classic", mid, LABEL[mid], pack)), rec)
            self.assertEqual(self.chooser_notes(), [], rec)


if __name__ == "__main__":
    unittest.main()
