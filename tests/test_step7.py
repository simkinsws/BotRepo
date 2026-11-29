"""Map architecture step 7 (D56): legacy cleanup + the A1 / A2 display fixes + the observed map's saved values.
Offline. Recognition and display must not need map packs; the wrong-map guard, the operational set-up and the farm
values are never changed by what is displayed."""
import os
import unittest
from unittest import mock

import numpy as np

from msbot import geometry_catalog as GC
from msbot import maplib


class TestRecognitionWithoutPacks(unittest.TestCase):
    def test_linked_titles_equal_the_old_pack_titles(self):
        """The titles read directly from lab_titles/ are exactly the lab pack titles the old path loaded."""
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}):
            packs = {p.id: p.title for p in maplib.load_packs()}
        GC.reload_linked_titles()
        got = GC.linked_titles(GC.ROOT, "cosmic")
        links = {p: l["cosmic"] for p, l in GC.pack_links().items() if l.get("cosmic")}
        self.assertEqual(sorted(got), sorted(links.values()))
        for p, mid in links.items():
            self.assertTrue(np.array_equal(got[mid], packs[p]), p)
        self.assertEqual(GC.linked_titles(GC.ROOT, "classic"), {})               # client-scoped: no Classic links

    def test_recognition_never_loads_map_packs(self):
        cat = GC.Catalog()
        with mock.patch.object(maplib, "load_packs", side_effect=AssertionError("pack loaded")):
            ids = [m for m, _ in GC.recognition_titles(cat, "cosmic")]
        self.assertIn("104040000", ids); self.assertIn("101040000", ids)        # catalog + linked (no geometry)
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
