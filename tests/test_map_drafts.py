"""Draft map packs: built from recordings, not tested in the game yet - always marked "Draft", still usable."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from msbot import maplib  # noqa: E402
from msbot.config import ConfigStore  # noqa: E402

app = QApplication.instance() or QApplication([])
HAVE_MODERN = importlib.util.find_spec("qfluentwidgets") is not None


def packs_with_draft(test):
    """A copy of the built-in packs where Perion is a draft (the real files stay unchanged)."""
    d = Path(tempfile.mkdtemp()); test.addCleanup(shutil.rmtree, d, True)
    for p in maplib.MAPS_DIR.iterdir():
        if (p / "map.json").exists():
            shutil.copytree(p, d / p.name)
    f = d / "perion_street_corner" / "map.json"; j = json.loads(f.read_text(encoding="utf-8"))
    j["status"] = "draft"; f.write_text(json.dumps(j), encoding="utf-8")
    return d


class TestPackStatus(unittest.TestCase):
    def test_built_in_maps_are_tested(self):
        for p in maplib.load_packs():
            if p.id in ("forest_of_wisdom", "perion_street_corner"):
                self.assertEqual(p.status, "tested"); self.assertFalse(p.draft); self.assertEqual(p.shown_name, p.name)

    def test_draft_is_loaded_and_marked(self):
        packs = {p.id: p for p in maplib.load_packs(packs_with_draft(self))}
        p = packs["perion_street_corner"]
        self.assertTrue(p.draft); self.assertEqual(p.shown_name, "Perion Street Corner (Draft)")
        self.assertFalse(packs["forest_of_wisdom"].draft)

    def test_missing_status_means_tested_and_bad_status_is_refused(self):
        d = packs_with_draft(self)
        f = d / "forest_of_wisdom" / "map.json"; j = json.loads(f.read_text(encoding="utf-8")); j.pop("status")
        f.write_text(json.dumps(j), encoding="utf-8")
        self.assertEqual(maplib.load_pack(d / "forest_of_wisdom").status, "tested")
        j["status"] = "maybe"; f.write_text(json.dumps(j), encoding="utf-8")
        with self.assertRaises(ValueError):
            maplib.load_pack(d / "forest_of_wisdom")
        self.assertNotIn("forest_of_wisdom", [p.id for p in maplib.load_packs(d)])     # skipped, others still load

    def test_a_draft_map_can_be_opened_like_any_other(self):
        packs = maplib.load_packs(packs_with_draft(self))
        store = ConfigStore(Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        p = next(x for x in packs if x.draft)
        maplib.build_profile(store, p)                                   # same path as choosing a tested map
        self.assertIn(p.id, store.list_profiles())


class TestClassicChooser(unittest.TestCase):
    def test_list_and_details_say_draft(self):
        from msbot.ui.map_chooser import MapChooser
        packs = maplib.load_packs(packs_with_draft(self))
        store = ConfigStore(Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        ch = MapChooser(store, packs, grab=None); self.addCleanup(ch.deleteLater)
        texts = [ch.maps.item(i).text() for i in range(ch.maps.count())]
        self.assertTrue(any("Perion Street Corner (Draft)" in t for t in texts))
        self.assertFalse(any("Forest of Wisdom (Draft)" in t for t in texts))
        ch.maps.setCurrentRow([p.id for p in packs].index("perion_street_corner"))
        self.assertIn("(Draft)", ch.title.text()); self.assertIn("not tested in the game", ch.notes.text())
        ch.maps.setCurrentRow([p.id for p in packs].index("forest_of_wisdom"))
        self.assertNotIn("Draft", ch.title.text() + ch.notes.text())


@unittest.skipUnless(HAVE_MODERN, "QFluentWidgets not installed (.venv-ui)")
class TestModernChooser(unittest.TestCase):
    def test_cards_and_details_mark_drafts_only(self):
        from msbot.ui.modern import theme
        theme.apply(app)
        from msbot.ui.modern.dialogs import ModernMapChooser
        packs = maplib.load_packs(packs_with_draft(self))
        store = ConfigStore(Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        ch = ModernMapChooser(store, packs, grab=None); self.addCleanup(ch.deleteLater)
        ids = [p.id for p in packs]
        self.assertIsNotNone(ch.cards[ids.index("perion_street_corner")].draft)
        self.assertIsNone(ch.cards[ids.index("forest_of_wisdom")].draft)
        ch.cards[ids.index("perion_street_corner")].mousePressEvent(None)
        self.assertTrue(ch.draft_note.isVisibleTo(ch)); self.assertTrue(ch.start_btn.isEnabled())   # still usable
        ch.cards[ids.index("forest_of_wisdom")].mousePressEvent(None)
        self.assertFalse(ch.draft_note.isVisibleTo(ch))

    def test_switching_maps_leaves_only_the_new_maps_monster_cards(self):
        """Old bug (also in ui-modern-stable-3): cards of the previous map stayed visible until deleted later."""
        from msbot.ui.modern import theme
        theme.apply(app)
        from msbot.ui.modern.dialogs import ModernMapChooser, MonsterCard
        store = ConfigStore(Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
        ch = ModernMapChooser(store, maplib.load_packs(), grab=None); self.addCleanup(ch.deleteLater)
        for i in (1, 0, 1):
            ch.cards[i].mousePressEvent(None); app.processEvents()
            shown = [c for c in ch.findChildren(MonsterCard) if c.parent() is not None]
            self.assertEqual(len(shown), ch.mons.count())


if __name__ == "__main__":
    unittest.main()


class TestMinimapFixes(unittest.TestCase):
    """2026-11-25: yellow minimap art (hay bales) and scenery rectangles hid the player's dot on draft maps."""
    def minimap(self, blobs):
        import cv2
        import numpy as np
        from msbot.config import MinimapConfig
        im = np.zeros((120, 160, 3), np.uint8); im[:] = (60, 30, 20)                 # dark minimap background
        for kind, x, y in blobs:
            if kind == "you":                                    # yellow 6x6 dot, corners cut = 24 px like the game's
                im[y - 3:y + 3, x - 3:x + 3] = (0, 220, 255)
                for cx, cy in ((x - 3, y - 3), (x + 2, y - 3), (x - 3, y + 2), (x + 2, y + 2)):
                    im[cy, cx] = (60, 30, 20)
                for cx, cy in ((x - 2, y - 3), (x - 3, y - 2), (x + 1, y - 3), (x + 2, y - 2),
                               (x - 3, y + 1), (x - 2, y + 2), (x + 2, y + 1), (x + 1, y + 2)):
                    im[cy, cx] = (60, 30, 20)
            elif kind == "hay":
                cv2.rectangle(im, (x, y), (x + 4, y + 2), (0, 220, 255), -1)        # flat yellow art, 5x3
            elif kind == "other":
                cv2.circle(im, (x, y), 3, (0, 0, 230), -1)                          # red: another player
        return im, MinimapConfig()

    def test_round_dot_wins_over_flat_yellow_art_and_red_players_never_count(self):
        from msbot.perception.minimap import find_marker
        im, cfg = self.minimap([("you", 40, 60), ("hay", 80, 30), ("hay", 100, 70), ("other", 120, 40), ("other", 20, 20)])
        pos, st, det = find_marker(im, (0, 0, 160, 120), cfg)
        self.assertEqual(st.value, "OK"); self.assertAlmostEqual(pos[0], 40, delta=1.5); self.assertIn("round dot", det)

    def test_two_round_dots_stay_ambiguous_and_one_blob_is_unchanged(self):
        from msbot.perception.minimap import find_marker
        im, cfg = self.minimap([("you", 40, 60), ("you", 100, 60)])
        self.assertEqual(find_marker(im, (0, 0, 160, 120), cfg)[1].value, "AMBIGUOUS")   # never guesses
        im, cfg = self.minimap([("you", 40, 60), ("other", 100, 60)])
        pos, st, det = find_marker(im, (0, 0, 160, 120), cfg)
        self.assertEqual(st.value, "OK"); self.assertNotIn("round dot", det)          # the old single-blob path

    def test_map_minimap_area_is_applied_and_tested_maps_keep_theirs(self):
        packs = {p.id: p for p in maplib.load_packs()}
        for mid in ("henesys_hunting_ground_1", "forest_of_wisdom"):
            store = ConfigStore(Path(tempfile.mkdtemp())); self.addCleanup(shutil.rmtree, store.root, True)
            maplib.build_profile(store, packs[mid]); prof, _ = store.load_profile(mid)
            if packs[mid].minimap_roi:
                self.assertEqual(tuple(prof.minimap.search_roi), packs[mid].minimap_roi)
            else:
                self.assertEqual(tuple(prof.minimap.search_roi), (0, 0, 430, 420))       # unchanged default
        self.assertIsNone(packs["forest_of_wisdom"].minimap_roi); self.assertIsNone(packs["perion_street_corner"].minimap_roi)
        self.assertTrue(all(p.minimap_roi for p in packs.values() if p.draft))
