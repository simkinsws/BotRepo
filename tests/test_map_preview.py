"""Passive map preview for read-only consumers: selected map -> exactly one catalog entry by name + street, the payload
is the catalog's own PNG + floors / ropes (same pixel space), cached; ambiguity and gaps give no picture with a reason.
Uses the real local geometry catalog; display only."""
import base64
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from msbot import geometry_catalog as GC
from msbot.ui.map_preview import MapPreview


def pack(name, region, pid="p"):
    return SimpleNamespace(id=pid, name=name, region=region)


class TestMapPreview(unittest.TestCase):
    def setUp(self):
        self.cat = GC.Catalog(GC.ROOT); self.mp = MapPreview(self.cat)

    def test_selected_map_resolves_to_its_catalog_entry(self):
        r = self.mp.resolve(pack("Henesys Hunting Ground I", "Victoria Road"))
        self.assertEqual((r["id"], r["basis"]), ("104040000", "name"))
        self.assertEqual(self.mp.last_id, "104040000")
        self.assertEqual(self.mp.resolve(pack("  henesys hunting ground i ", "VICTORIA ROAD"))["id"], "104040000")
        self.assertEqual(self.mp.resolve(pack("Henesys Hunting Ground II", "Victoria Road"))["id"], "104040001")

    def test_no_or_ambiguous_match_gives_no_picture(self):
        r = self.mp.resolve(pack("Henesys Hunting Ground I", "Hidden Street"))      # name alone is not enough
        self.assertIsNone(r["id"]); self.assertIn("No catalog picture", r["reason"])
        r = self.mp.resolve(None); self.assertIsNone(r["id"]); self.assertIsNone(self.mp.last_id)
        twin = SimpleNamespace(maps={"1": {"name": "A", "street": "B"}, "2": {"name": "A", "street": "B"}},
                               valid=lambda: ["1", "2"], label=lambda m: m)
        r = MapPreview(twin).resolve(pack("A", "B")); self.assertIsNone(r["id"]); self.assertIn("2 catalog maps", r["reason"])
        r = MapPreview(SimpleNamespace(valid=lambda: 1 / 0)).resolve(pack("A", "B"))   # a broken catalog is contained
        self.assertIsNone(r["id"]); self.assertIn("unavailable", r["reason"])

    def test_payload_is_the_catalog_picture_and_geometry(self):
        mid = "104040000"; e = self.cat.maps[mid]
        p = self.mp.payload(mid)
        png = base64.b64decode(p["png"].split(",", 1)[1])
        self.assertEqual(png, (Path(self.cat.root) / e["png"]).read_bytes())          # the file itself, unchanged
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual((img.shape[1], img.shape[0]), (p["img_w"], p["img_h"]))       # the picture's real size
        self.assertLessEqual(max(abs(p["img_w"] - p["w"]), abs(p["img_h"] - p["h"])), 1)  # same pixel space (catalog rule)
        g = json.loads((Path(self.cat.root) / e["json"]).read_text(encoding="utf-8"))
        self.assertEqual((p["floors"], p["ropes"]), (g["floors"], g["ropes"]))
        self.assertEqual((len(p["floors"]), len(p["ropes"])), (e["floors"], e["ropes"]))
        self.assertIs(self.mp.payload(mid), p)                                          # built once, cached
        self.assertIsNone(self.mp.payload(None)); self.assertIsNone(self.mp.payload("999999999"))
        self.assertTrue(json.dumps(p, ensure_ascii=True).isascii())


if __name__ == "__main__":
    unittest.main()
