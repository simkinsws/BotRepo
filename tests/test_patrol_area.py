"""msbot.patrol_area (Restricted Patrol Area step 2: storage and geometry validation; offline, synthetic geometry)."""
import json
import logging
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot import patrol_area as PA

MID = "100000001"

# Synthetic map, 100 x 60 geometry px. Platform ids follow the floor order (geograph.build):
#   0 ground   y 50, x 0-100        1 ledge   y 30, x 20-50
#   2 step     y 40, x 70-72 (2 px: narrower than MIN_W)
#   3 slope    y 20 -> 25, x 55-80
GEO_J = {"w": 100, "h": 60, "ropes": [[30.0, 30.0, 50.0, 0]],
         "floors": [[0.0, 50.0, 100.0, 50.0], [20.0, 30.0, 50.0, 30.0], [70.0, 40.0, 72.0, 40.0],
                    [55.0, 20.0, 80.0, 25.0]]}


def setUpModule():
    PA.log.disabled = True                     # the module logs every refused / damaged file: expected here


def tearDownModule():
    PA.log.disabled = False


def geo(j=None, mid=MID):
    return PA.prepare(mid, j or GEO_J)


def ids(rect, g):
    return [h.id for h in PA.platforms_in(rect, g)]


class TestRectAndPin(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(PA.normalize((10, 20, 5, 2)), PA.Rect(5, 2, 10, 20))
        self.assertEqual(PA.normalize([1.234567, 0, 2, 3]).x0, 1.23)
        for bad in (None, (1, 2, 3), (1, 2, 3, float("nan")), (1, 2, 3, math.inf), (True, 0, 1, 1), ("1", 0, 1, 1),
                    5):
            self.assertIsNone(PA.normalize(bad), bad)

    def test_pin_covers_size_and_floors_only(self):
        p = PA.geometry_pin(GEO_J)
        self.assertTrue(p.startswith("g1:") and len(p) == 3 + 64)
        reordered = json.loads(json.dumps({k: GEO_J[k] for k in reversed(list(GEO_J))}))
        self.assertEqual(PA.geometry_pin(reordered), p)
        sidecar = dict(GEO_J, x_extent=[0.0, 100.0], ladder=[False], no_fall_down=[1])   # map_data / sidecar keys
        self.assertEqual(PA.geometry_pin(sidecar), p)
        self.assertEqual(PA.geometry_pin(dict(GEO_J, ropes=[])), p)                      # ropes are not in the pin
        self.assertEqual(PA.geometry_pin(dict(GEO_J, w=100.0)), p)                       # 100 == 100.0
        moved = dict(GEO_J, floors=[[0.0, 50.0, 100.0, 50.0], [20.0, 31.0, 50.0, 31.0]] + GEO_J["floors"][2:])
        self.assertNotEqual(PA.geometry_pin(moved), p)
        self.assertNotEqual(PA.geometry_pin(dict(GEO_J, h=61)), p)

    def test_prepare(self):
        g = geo()
        self.assertEqual(g.extent, PA.Rect(0.0, 0.0, 100.0, 60.0))
        self.assertEqual(g.platform_ids(), [0, 1, 2, 3])
        self.assertEqual(g.pin, PA.geometry_pin(GEO_J))
        self.assertAlmostEqual(g.length(0), 100.0)


class TestPlatformsIn(unittest.TestCase):
    def setUp(self):
        self.g = geo()

    def test_full_partial_and_vertical_band(self):
        hits = PA.platforms_in((15, 25, 55, 35), self.g)
        self.assertEqual([(h.id, h.state) for h in hits], [(1, "full")])
        hits = PA.platforms_in((0, 45, 40, 55), self.g)
        self.assertEqual([(h.id, h.state) for h in hits], [(0, "partial")])
        self.assertAlmostEqual(hits[0].inside, 40.0); self.assertEqual(hits[0].x_range, (0.0, 40.0))
        self.assertEqual(ids((0, 0, 100, 49.9), self.g), [1, 2, 3])          # the ground's surface is outside
        self.assertEqual(ids((0, 0, 100, 50), self.g), [0, 1, 2, 3])         # closed bounds: on the edge is inside

    def test_sloped_platform_by_surface(self):
        hits = PA.platforms_in((55, 19, 80, 22.5), self.g)                   # the slope's upper half (y 20 - 22.5)
        self.assertEqual([(h.id, h.state) for h in hits], [(3, "partial")])
        self.assertAlmostEqual(hits[0].inside, 12.5)

    def test_sliver_is_not_counted(self):
        self.assertEqual(ids((98.5, 45, 110, 55), self.g), [])               # 1.5 px of the ground < PART_MIN
        self.assertEqual(ids((97.0, 45, 110, 55), self.g), [0])              # 3 px: counts (partly)
        self.assertEqual(ids((69, 35, 73, 45), self.g), [2])                 # a 2 px platform fully inside counts

    def test_bad_input(self):
        self.assertEqual(PA.platforms_in(None, self.g), [])
        self.assertEqual(PA.platforms_in((0, 0, 10, 10), None), [])


class TestClamp(unittest.TestCase):
    def setUp(self):
        self.g = geo()

    def test_resize_past_the_edge_is_clipped(self):
        self.assertEqual(PA.clamp_to_map((10, 10, 130, 50), self.g), PA.Rect(10, 10, 100, 50))
        self.assertEqual(PA.clamp_to_map((-5, -5, 20, 20), self.g), PA.Rect(0, 0, 20, 20))

    def test_move_keeps_the_size(self):
        self.assertEqual(PA.clamp_to_map((90, 10, 120, 30), self.g, keep_size=True), PA.Rect(70, 10, 100, 30))
        self.assertEqual(PA.clamp_to_map((-10, 50, 10, 70), self.g, keep_size=True), PA.Rect(0, 40, 20, 60))
        self.assertEqual(PA.clamp_to_map((-10, -10, 200, 200), self.g, keep_size=True), PA.Rect(0, 0, 100, 60))

    def test_minimum_size(self):
        r = PA.clamp_to_map((50, 30, 51, 30.2), self.g)
        self.assertEqual((r.w, r.h), (PA.MIN_W, PA.MIN_H)); self.assertEqual((r.x0, r.y0), (48.5, 29.6))
        r = PA.clamp_to_map((99.5, 59.9, 100, 60), self.g)                   # grown, then kept on the picture
        self.assertEqual(r, PA.Rect(96.0, 59.0, 100.0, 60.0))
        r = PA.clamp_to_map((150, 70, 160, 80), self.g)                      # off the picture: its nearest corner
        self.assertEqual(r, PA.Rect(96.0, 59.0, 100.0, 60.0))

    def test_bad_input(self):
        self.assertIsNone(PA.clamp_to_map((0, 0, float("nan"), 1), self.g))
        self.assertIsNone(PA.clamp_to_map((0, 0, 1, 1), None))


class TestAreaForPlatform(unittest.TestCase):
    def test_every_platform_alone_is_a_valid_area(self):
        g = geo()
        for pid in g.platform_ids():
            r = PA.area_for_platform(g, pid)
            v = PA.validate(r, g)
            self.assertEqual(v.status, PA.OK, (pid, r, v.codes))
            self.assertEqual([h.id for h in v.platforms], [pid])
            self.assertEqual(v.platforms[0].state, "full")
            self.assertIn("1 platform is inside", v.findings[-1].text)

    def test_band_and_narrow_platform(self):
        g = geo()
        self.assertEqual(PA.area_for_platform(g, 1), PA.Rect(20, 30 - PA.PICK_ABOVE, 50, 30 + PA.PICK_BELOW))
        r = PA.area_for_platform(g, 2)                                       # the 2 px step: MIN_W wide, centred
        self.assertEqual((r.x0, r.x1, r.w), (69.0, 73.0, PA.MIN_W))
        r = PA.area_for_platform(g, 0)                                       # the ground: kept on the picture
        self.assertEqual((r.y0, r.y1), (46.0, 51.0))

    def test_stacked_floors_are_separated(self):
        j = dict(GEO_J, floors=GEO_J["floors"] + [[25.0, 28.8, 35.0, 28.8], [20.0, 31.5, 30.0, 31.5]])
        g = geo(j)                                                           # 4: 1.2 px above the ledge, 5: 1.5 below
        for pid in (1, 4, 5):
            r = PA.area_for_platform(g, pid)
            v = PA.validate(r, g)
            self.assertEqual((v.status, [h.id for h in v.platforms]), (PA.OK, [pid]), (pid, r))
        r = PA.area_for_platform(g, 1)
        self.assertTrue(28.8 < r.y0 <= 30.0 and 30.0 <= r.y1 < 31.5, r)

    def test_floor_inside_the_bounding_box_cannot_be_excluded(self):
        j = dict(GEO_J, floors=GEO_J["floors"] + [[60.0, 23.0, 63.0, 23.0], [10.0, 5.0, 90.0, 5.0]])
        g = geo(j)                    # 4 lies inside the slope's box (x 55-80, y 20-25); 5 is high above, excludable
        r = PA.area_for_platform(g, 3)
        v = PA.validate(r, g)
        self.assertEqual(v.status, PA.OK)
        self.assertEqual([h.id for h in v.platforms], [3, 4])               # the unavoidable one only
        self.assertIn("2 platforms are inside", v.findings[-1].text)

    def test_unknown_platform(self):
        self.assertIsNone(PA.area_for_platform(geo(), 99))
        self.assertIsNone(PA.area_for_platform(None, 0))


class TestValidate(unittest.TestCase):
    def setUp(self):
        self.g = geo()

    def area(self, rect, **kw):
        kw.setdefault("geometry_pin", self.g.pin)
        return PA.PatrolArea(kw.pop("map_id", MID), *rect, **kw)

    def test_ok(self):
        v = PA.validate(self.area((15, 20, 85, 52)), self.g)
        self.assertEqual((v.status, v.codes), (PA.OK, [PA.PLATFORMS_INSIDE]))
        self.assertEqual([h.id for h in v.platforms], [0, 1, 2, 3])
        self.assertEqual(v.findings[0].text, "4 platforms are inside (1 of them only partly).")
        json.dumps(v.to_json())

    def test_each_error(self):
        cases = [
            (self.area((15, 20, 85, 52)), None, PA.NO_GEOMETRY),
            (self.area((15, 20, 85, 52), map_id="100000002"), self.g, PA.WRONG_MAP),
            (None, self.g, PA.EMPTY),
            ((10, 10, 10, 20), self.g, PA.EMPTY),
            ((10, 10, float("nan"), 20), self.g, PA.EMPTY),
            ("not a rect", self.g, PA.EMPTY),
            ((120, 10, 150, 20), self.g, PA.OUTSIDE_MAP),
            ((100, 10, 150, 20), self.g, PA.OUTSIDE_MAP),                    # touching the edge is no overlap
            ((10, 10, 13, 20), self.g, PA.TOO_SMALL),
            ((10, 10, 20, 10.5), self.g, PA.TOO_SMALL),
            ((0, 0, 15, 15), self.g, PA.NO_PLATFORM),
        ]
        for area, g, code in cases:
            v = PA.validate(area, g)
            self.assertEqual(v.status, PA.ERROR, (area, v.codes))
            self.assertIn(code, v.codes, area)
            self.assertTrue(all(f.text for f in v.findings))

    def test_clipped_is_a_warning_with_the_clipped_rect(self):
        v = PA.validate((60, 30, 140, 55), self.g)
        self.assertEqual(v.status, PA.WARNING)
        self.assertEqual(v.codes, [PA.CLIPPED, PA.PLATFORMS_INSIDE])
        self.assertEqual(v.rect, PA.Rect(60, 30, 100, 55))
        self.assertEqual(PA.validate((97, 10, 140, 20), self.g).codes, [PA.CLIPPED, PA.TOO_SMALL])   # 3 px left

    def test_sliver_warning(self):
        v = PA.validate((15, 25, 51.5, 51), self.g)                          # the ledge + 36.5 px of ground: no sliver
        self.assertEqual(v.codes, [PA.PLATFORMS_INSIDE])
        v = PA.validate((49, 15, 56, 35), self.g)                            # 1 px of the ledge, 1 px of the slope
        self.assertEqual((v.status, v.codes), (PA.ERROR, [PA.NO_PLATFORM, PA.PLATFORM_SLIVER]))
        self.assertIn("2 platforms only touch", v.findings[1].text)
        v = PA.validate((20, 19, 55.5, 31), self.g)                          # the ledge; 0.5 px of the slope
        self.assertEqual((v.status, v.codes), (PA.WARNING, [PA.PLATFORMS_INSIDE, PA.PLATFORM_SLIVER]))
        self.assertIn("1 platform only touches", v.findings[1].text)

    def test_single_platform_is_valid(self):
        v = PA.validate(self.area((65, 35, 75, 45)), self.g)
        self.assertEqual((v.status, [h.id for h in v.platforms]), (PA.OK, [2]))
        self.assertEqual(v.findings[0].text, "1 platform is inside.")
        v = PA.validate((0, 45, 40, 55), self.g)
        self.assertEqual(v.findings[0].text, "1 platform is inside (only partly).")

    def test_pin_changed(self):
        for pin in ("g1:" + "0" * 64, None):
            v = PA.validate(self.area((15, 20, 85, 52), geometry_pin=pin), self.g)
            self.assertEqual((v.status, v.codes), (PA.WARNING, [PA.PLATFORMS_INSIDE, PA.PIN_CHANGED]), pin)
        self.assertNotIn(PA.PIN_CHANGED, PA.validate((15, 20, 85, 52), self.g).codes)   # a bare rect has no pin

    def test_never_raises(self):
        with mock.patch.object(PA, "_validate", side_effect=RuntimeError("boom")):
            v = PA.validate((1, 2, 3, 4), self.g)
        self.assertEqual(v.status, PA.ERROR)


class TestMakeArea(unittest.TestCase):
    def test_make_area(self):
        g = geo()
        a, v = PA.make_area(MID, (60, 55, 140, 30), g, now=1000.0)
        self.assertEqual(v.status, PA.WARNING)
        self.assertEqual((a.rect, a.geometry_pin, a.created, a.updated, a.map_id),
                         (PA.Rect(60, 30, 100, 55), g.pin, 1000.0, 1000.0, MID))
        a, v = PA.make_area(MID, (0, 0, 15, 15), g)
        self.assertIsNone(a); self.assertEqual(v.codes, [PA.NO_PLATFORM])
        a, v = PA.make_area("../x", (15, 20, 85, 52), g)
        self.assertIsNone(a); self.assertEqual(v.status, PA.ERROR)
        a, v = PA.make_area(MID, (15, 20, 85, 52), None)
        self.assertIsNone(a); self.assertEqual(v.codes, [PA.NO_GEOMETRY])


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.g = geo(); self.path = PA.area_path(self.root, MID)
        self.area, _ = PA.make_area(MID, (15, 20, 85, 52), self.g, now=100.0)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))

    def test_path(self):
        from msbot import map_settings as MS
        store = type("Store", (), {"root": self.root})()
        self.assertEqual(self.path, MS.folder(store, MID) / "patrol_area.json")
        for bad in ("../../x", "12345678", "1234567890", "", None, "10000000a"):
            self.assertRaises(ValueError, PA.area_path, self.root, bad)

    def test_round_trip(self):
        out = PA.save(self.root, self.area, now=200.0)
        self.assertEqual(out["outcome"], "verified"); self.assertEqual(out["status"], PA.LOADED)
        r = PA.read(self.root, MID)
        self.assertEqual(r.status, PA.LOADED); self.assertIsNone(r.note)
        self.assertEqual(r.area.rect, self.area.rect)
        self.assertEqual((r.area.geometry_pin, r.area.schema, r.area.map_id), (self.g.pin, 1, MID))
        self.assertEqual((r.area.created, r.area.updated), (200.0, 200.0))
        self.assertEqual(out["area"], r.area.to_json())
        self.assertEqual(PA.validate(r.area, self.g).status, PA.OK)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])     # no temporary file left
        moved = PA.PatrolArea(MID, 20, 25, 55, 35, self.g.pin)
        PA.save(self.root, moved, now=300.0)
        r = PA.read(self.root, MID)
        self.assertEqual((r.area.rect, r.area.created, r.area.updated), (moved.rect, 200.0, 300.0))

    def test_missing_file(self):
        r = PA.read(self.root, MID)
        self.assertEqual((r.status, r.area, r.note), (PA.NONE, None, None))
        self.assertFalse(self.path.parent.exists())                          # reading creates nothing

    def test_damaged_or_partial_files_give_no_area(self):
        good = self.area.to_json()
        cases = [b"", b"\xff\xfe", b"{\"schema\": 1, \"map_id\": \"100000001\", \"rect\": [15",   # truncated write
                 b"[1, 2]", b"null",
                 json.dumps(dict(good, schema="1")).encode(), json.dumps({k: v for k, v in good.items()
                                                                          if k != "schema"}).encode(),
                 json.dumps(dict(good, schema=0)).encode(),
                 json.dumps(dict(good, map_id="100000002")).encode(),
                 json.dumps({k: v for k, v in good.items() if k != "rect"}).encode(),
                 json.dumps(dict(good, rect=[15, 20, 85])).encode(),
                 json.dumps(dict(good, rect=[85, 20, 15, 52])).encode(),
                 json.dumps(dict(good, rect=[15, 20, 15, 52])).encode(),
                 json.dumps(dict(good, rect=[15, 20, "85", 52])).encode(),
                 json.dumps(dict(good, rect=[15, 20, True, 52])).encode(),
                 b'{"schema": 1, "map_id": "100000001", "rect": [15, 20, NaN, 52]}',
                 json.dumps(dict(good, geometry_pin=5)).encode(),
                 json.dumps(dict(good, created="yesterday")).encode(),
                 b" " * (PA.READ_MAX + 1)]
        for raw in cases:
            self.write(raw)
            r = PA.read(self.root, MID)
            self.assertEqual((r.status, r.area), (PA.UNREADABLE, None), raw[:80])
            self.assertTrue(r.note.startswith("The saved patrol area for this map cannot be used"), raw[:80])

    def test_unreadable_path_never_raises(self):
        self.path.mkdir(parents=True)                                        # a folder where the file should be
        r = PA.read(self.root, MID)
        self.assertEqual((r.status, r.area), (PA.UNREADABLE, None))
        out = PA.save(self.root, self.area)
        self.assertEqual((out["outcome"], out["code"]), ("refused", "unreadable"))
        self.assertTrue(self.path.is_dir())
        self.assertEqual(PA.read(self.root, "bad").status, PA.UNREADABLE)

    def test_damaged_file_is_replaced_by_save(self):
        self.write(b"{damaged")
        self.assertEqual(PA.save(self.root, self.area)["outcome"], "verified")
        self.assertEqual(PA.read(self.root, MID).status, PA.LOADED)

    def test_unknown_fields_are_kept(self):
        doc = dict(self.area.to_json(), snap={"to": "floors"}, enabled=True, note="from 0.1.9")
        self.write(doc)
        r = PA.read(self.root, MID)
        self.assertEqual(r.area.extra, {"snap": {"to": "floors"}, "enabled": True, "note": "from 0.1.9"})
        fresh = PA.PatrolArea(MID, 20, 25, 55, 35, self.g.pin)               # the editor's new area: no extra
        self.assertEqual(PA.save(self.root, fresh)["outcome"], "verified")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((on_disk["snap"], on_disk["enabled"], on_disk["note"]), ({"to": "floors"}, True, "from 0.1.9"))
        self.assertEqual(on_disk["rect"], [20, 25, 55, 35])
        self.assertEqual(PA.clear(self.root, MID)["outcome"], "verified")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((on_disk["rect"], on_disk["snap"], on_disk["enabled"]), (None, {"to": "floors"}, True))

    def test_later_schema_is_refused_and_never_overwritten(self):
        raw = json.dumps({"schema": 2, "map_id": MID, "areas": [[1, 2, 3, 4], [5, 6, 7, 8]]}).encode()
        self.write(raw)
        r = PA.read(self.root, MID)
        self.assertEqual((r.status, r.area), (PA.OTHER_SCHEMA, None))
        self.assertIn("newer version", r.note)
        for out in (PA.save(self.root, self.area), PA.clear(self.root, MID)):
            self.assertEqual((out["outcome"], out["code"]), ("refused", "other_schema"))
        self.assertEqual(self.path.read_bytes(), raw)
        self.write(b" " * 10 + raw)                                          # whatever its formatting
        self.assertEqual(PA.read(self.root, MID).status, PA.OTHER_SCHEMA)

    def test_clear(self):
        out = PA.clear(self.root, MID)                                       # nothing saved: nothing to clear
        self.assertEqual((out["outcome"], out["status"]), ("verified", PA.NONE))
        self.assertFalse(self.path.parent.exists())
        PA.save(self.root, self.area, now=100.0)
        out = PA.clear(self.root, MID, now=150.0)
        self.assertEqual((out["outcome"], out["status"]), ("verified", PA.CLEARED))
        r = PA.read(self.root, MID)
        self.assertEqual((r.status, r.area, r.note), (PA.CLEARED, None, None))
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((on_disk["rect"], on_disk["geometry_pin"], on_disk["created"], on_disk["updated"]),
                         (None, None, 100.0, 150.0))
        self.assertEqual(PA.save(self.root, self.area)["outcome"], "verified")   # saved again after a clear
        self.assertEqual(PA.read(self.root, MID).status, PA.LOADED)

    def test_save_refuses_a_non_rectangle(self):
        for bad in (PA.PatrolArea(MID, 10, 10, 10, 20), PA.PatrolArea("x", 1, 2, 3, 4),
                    PA.PatrolArea(MID, 1, 2, float("nan"), 4), None):
            out = PA.save(self.root, bad)
            self.assertEqual((out["outcome"], out["code"]), ("refused", "bad_area"), bad)
        self.assertFalse(self.path.exists())
        self.assertEqual(PA.clear(self.root, "../x")["outcome"], "refused")

    def test_failed_replace_leaves_no_partial_file(self):
        PA.save(self.root, self.area, now=100.0)
        before = self.path.read_bytes()
        moved = PA.PatrolArea(MID, 20, 25, 55, 35, self.g.pin)
        with mock.patch.object(PA.os, "replace", side_effect=OSError("disk full")):
            out = PA.save(self.root, moved)
        self.assertEqual(out["outcome"], "not_saved")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])     # the temporary file was removed
        self.assertEqual(PA.read(self.root, MID).area.rect, self.area.rect)

    def test_failed_first_write_leaves_nothing(self):
        real = Path.write_bytes

        def half(p, data):
            real(p, data[:10])                                               # a partial temporary file, then a crash
            raise OSError("disk full")
        with mock.patch.object(Path, "write_bytes", half):
            out = PA.save(self.root, self.area)
        self.assertEqual(out["outcome"], "not_saved")
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])
        self.assertEqual(PA.read(self.root, MID).status, PA.NONE)

    def test_read_back_mismatch_is_unverified(self):
        with mock.patch.object(PA, "_atomic_write", lambda path, data: (path.parent.mkdir(parents=True, exist_ok=True),
                                                                        path.write_bytes(data.replace(b"85", b"86")))):
            out = PA.save(self.root, self.area)
        self.assertEqual(out["outcome"], "unverified")


class TestCatalog(unittest.TestCase):
    def test_fake_catalog(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "m.json").write_text(json.dumps(GEO_J), encoding="utf-8-sig")
            (Path(d) / "bad.json").write_text("{", encoding="utf-8")
            cat = type("Cat", (), {"root": d, "maps": {MID: {"json": "m.json"}, "100000002": {"json": "bad.json"}},
                                   "has": lambda self, m: m in self.maps})()
            g = PA.geometry_for(cat, MID)
            self.assertEqual((g.map_id, g.pin), (MID, PA.geometry_pin(GEO_J)))
            for mid in ("100000002", "999999999", "../x", None):
                self.assertIsNone(PA.geometry_for(cat, mid), mid)

    def test_real_catalog_read_only(self):
        from msbot import geometry_catalog as GC
        if not (Path(GC.ROOT) / "catalog.json").exists():
            self.skipTest("no geometry catalog")
        cat = GC.Catalog(GC.ROOT)
        mid = cat.valid()[0]
        g = PA.geometry_for(cat, mid)
        self.assertIsNotNone(g)
        self.assertEqual(g.extent[:2], (0.0, 0.0))
        pid = g.platform_ids()[0]
        self.assertIn(pid, [h.id for h in PA.validate(PA.area_for_platform(g, pid), g).platforms])


if __name__ == "__main__":
    unittest.main()
