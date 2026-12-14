"""0.1.7 (owner + lead): the chooser when NO game is on screen (start-up and Change map) - the no-game notice, and the
full catalog chooser (the one a Cosmic identification uses) when the client resolves to Cosmic (Settings Cosmic, or
Automatic), never the legacy pack list; a Settings choice of Classic keeps the packs (with the notice). Unchanged: a
recognised picture opens directly, a Cosmic picture with an unrecognised title gives the catalog chooser with its own
note, a Classic picture keeps the packs, the lab launcher keeps its path, Change map with a picture keeps its rule. A map
chosen there is recorded as CHOSEN BY HAND, never verified.

OFFLINE: no game, no input, no web page - the session and fake shell of tests/test_map_identity_013 (release
configuration patched there, so maplib.lab_mode() is False)."""
import os
import unittest
from unittest import mock

from msbot import client as game_client
from msbot import map_facts as MF
from msbot import maplib, release
from msbot.ui.shell.session import NO_GAME
from tests.test_map_identity_013 import CLASSIC, COSMIC, HHG2, LABEL, MG, Base, game, img, mg


class TestNoGameAtStartUp(Base):
    def start_without_game(self):
        s = self.session([], size=None)                     # capture finds no game window: no size, no picture
        self.assertTrue(s.start())
        self.assertEqual(self.chooser_notes(), [NO_GAME])
        self.assertEqual(s.sleep.call_count, 0)             # no game at all: the chooser at once, as before
        return s, s.chooser_rows()                          # what ReactShell.show_chooser asks next

    def assert_catalog_chooser(self, s, rows):
        self.assertTrue(rows); self.assertTrue(all(r.get("kind") in ("catalog", "unknown") for r in rows))
        self.assertEqual(sorted(r["id"] for r in rows if r["kind"] == "catalog"), s.catalog.valid())
        self.assertEqual({r["id"] for r in rows} & {p.id for p in self.packs}, {maplib.UNKNOWN_MAP_ID})   # no pack row
        self.assertEqual(rows[-1]["id"], maplib.UNKNOWN_MAP_ID)
        self.assertEqual([r["id"] for r in rows if r["detected"]], [])
        self.assertEqual(s.chooser_summary(), MF.summary(rows))
        self.assertTrue(s.chooser_no_game())
        self.assertTrue(s.catalog_flow); self.assertIsNone(s.identity)

    def test_the_notice_text(self):
        self.assertEqual(NO_GAME, "No game detected on screen. Open MapleStory, log in and stand on your map, or "
                                  "choose the map below.")

    def test_automatic_client_gives_the_cosmic_catalog_chooser(self):
        s, rows = self.start_without_game()
        self.assert_catalog_chooser(s, rows)
        self.assertEqual(s.client, "cosmic")
        self.assertIsNone(game_client.client())             # nothing is claimed about a window that is not there
        s.detect_map()                                      # "Find my map" (map.detect) on these rows: no window
        self.assertIn("windowed 800x600", self.prompts[-1][3])

    def test_settings_cosmic_gives_the_cosmic_catalog_chooser(self):
        game_client.set_manual(game_client.COSMIC)          # Settings > Game client = Cosmic
        s, rows = self.start_without_game()
        self.assert_catalog_chooser(s, rows)
        self.assertEqual(s.client, "cosmic")

    def test_settings_classic_keeps_the_pack_chooser_with_the_notice(self):
        game_client.set_manual(game_client.CLASSIC)         # never a Classic identity on a Cosmic catalog id
        s, rows = self.start_without_game()                 # the notice is shown (start_without_game)
        self.assertEqual([r["id"] for r in rows], [p.id for p in self.packs])
        self.assertTrue(all("kind" not in r for r in rows))
        self.assertTrue(s.chooser_no_game())                # the page shows the notice, not "not recognised right now"
        self.assertIsNone(s.chooser_summary()); self.assertFalse(s.catalog_flow); self.assertIsNone(s.client)

    def test_change_map_without_a_game_uses_the_same_rule(self):
        s, _ = self.start_without_game()
        s.choose()                                          # what change_map calls once the bot window is closed
        self.assertEqual(self.chooser_notes(), [NO_GAME, NO_GAME])
        self.assert_catalog_chooser(s, s.chooser_rows())

    def test_change_map_with_a_picture_is_unchanged(self):
        s, _ = self.start_without_game()
        for size, catalog in (((1024, 768), False), (CLASSIC, False), (COSMIC, True)):
            s.grab = lambda size=size: (game_client.observe(size), game(size=size))[1]
            s.choose()
            self.assertIsNone(self.chooser_notes()[-1], size)                       # a picture: no notice
            rows = s.chooser_rows()
            self.assertEqual(all(r.get("kind") in ("catalog", "unknown") for r in rows), catalog, size)
            self.assertFalse(s.chooser_no_game(), size)
            if not catalog:
                self.assertEqual([r["id"] for r in rows], [p.id for p in self.packs], size)

    def test_a_hand_choice_is_recorded_chosen_never_verified(self):
        s, _ = self.start_without_game()
        self.assertTrue(s.open_choice(MG))
        self.assertEqual((s.identity, s.identity_chosen), (("cosmic", MG, LABEL[MG], None), True))
        w = s.window
        self.assertTrue(w.startup_map["chosen"])
        self.assertIsNone(w.map_identity())                 # no game observed: no identity shown (never recognised)
        self.assertEqual(w.farm.sp_identity(), ("off", MG, None))                  # the start gate decides at Start
        self.assertEqual(w.farm.smart_patrol_map(), (MG, None))
        game_client.observe(COSMIC)                         # the game window appears later (800x600)
        st = MF.sp_status(w)
        self.assertEqual(st["state"], "chosen"); self.assertIn("not verified", st["text"])
        (_, _, text, current, _), = self.attached()
        self.assertEqual((text, current), (f"Map: {LABEL[MG]} - chosen by hand", MG))


class TestGameOnScreenUnchanged(Base):
    def test_a_recognised_map_opens_directly(self):
        s = self.session([game(img("hhg2_a")), game(img("hhg2_b"))])
        self.assertTrue(s.start())
        self.assertEqual(self.chooser_notes(), [])
        self.assertEqual((s.identity, s.identity_chosen), (("cosmic", HHG2, LABEL[HHG2], None), False))

    def test_a_cosmic_unrecognised_title_keeps_its_note_and_catalog(self):
        s = self.session([mg()])
        self.assertTrue(s.start())
        note, = self.chooser_notes()
        self.assertNotEqual(note, NO_GAME); self.assertIn("not recognised automatically", note)
        rows = s.chooser_rows()
        self.assertTrue(all(r.get("kind") in ("catalog", "unknown") for r in rows))
        self.assertFalse(s.chooser_no_game())

    def test_a_classic_picture_keeps_the_packs(self):
        s = self.session([game(size=CLASSIC)], size=CLASSIC)
        self.assertTrue(s.start())
        note, = self.chooser_notes()
        self.assertNotEqual(note, NO_GAME); self.assertIn("farming setup", note)
        self.assertEqual([r["id"] for r in s.chooser_rows()], [p.id for p in self.packs])
        self.assertFalse(s.chooser_no_game()); self.assertFalse(s.catalog_flow)


class TestLabNoGameUnchanged(Base):
    release_config = False

    def test_the_lab_launcher_without_a_game_keeps_its_pack_chooser(self):
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}), mock.patch.object(release, "is_release", return_value=False):
            self.assertTrue(maplib.lab_mode())
            s = self.session([], size=None)
            self.assertTrue(s.start())
            self.assertEqual(self.chooser_notes(), [None])                          # as before
            rows = s.chooser_rows()
            self.assertTrue(all("kind" not in r for r in rows)); self.assertFalse(s.chooser_no_game())


if __name__ == "__main__":
    unittest.main()
