"""The Unknown-map setup must search the whole default minimap area: it serves many maps, so it never inherits the
(smaller) minimap search area of another map's setup. Found live on The Pig Beach (minimap 228 px wide vs an
inherited 208 x 205 search area -> minimap NOT_FOUND)."""
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from msbot import maplib
from msbot.config import ConfigStore, MinimapConfig
from tests import synthetic as S


class TestUnknownMinimapRoi(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.st = ConfigStore(d)
        small = replace(MinimapConfig(), search_roi=(0, 0, 208, 205))          # e.g. from a small-minimap map
        self.st.save_profile(replace(S.profile(name="mine", monsters=()), minimap=small), character_time=1.0)

    def test_unknown_setup_uses_the_default_search_area(self):
        p = maplib.build_profile(self.st, maplib.unknown_pack())
        self.assertEqual(p.minimap.search_roi, MinimapConfig().search_roi)

    def test_a_map_setup_keeps_its_own_area(self):
        pack = next(p for p in maplib.load_packs() if p.minimap_roi is not None)
        self.assertEqual(maplib.build_profile(self.st, pack).minimap.search_roi, tuple(pack.minimap_roi))

    def test_manual_minimap_is_never_changed(self):
        manual = replace(MinimapConfig(), mode="manual", manual_rect=(1, 2, 100, 80), search_roi=(0, 0, 50, 50))
        self.st.save_profile(replace(S.profile(name="mine", monsters=()), minimap=manual), character_time=2.0)
        p = maplib.build_profile(self.st, maplib.unknown_pack())
        self.assertEqual((p.minimap.mode, p.minimap.search_roi), ("manual", (0, 0, 50, 50)))


if __name__ == "__main__":
    unittest.main()
