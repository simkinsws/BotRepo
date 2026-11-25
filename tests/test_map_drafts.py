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
