"""0.1.7 T3: Smart Patrol's map data (msbot.smart_patrol.map_data.load) passes the IDENTIFIED game client
(msbot.client.client()) to the catalog's WZ getters (scale, ladders, field_limit, floor_flags, x_extent).
- not identified (None) and Cosmic: exactly the values of every caller before T3 (the getters without a client), on
  every valid catalog map;
- Classic: the catalog has no Classic WZ data, so the map loads as one without WZ semantics (the default scale, no
  ladder / foothold flags, no foothold extent) with a note naming the client - never Cosmic's values.
Offline; the process-wide client identification is restored after each test."""
import unittest
from unittest import mock

from msbot import client as game_client
from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.smart_patrol import geograph as GG
from msbot.smart_patrol import map_data

class Unnamed:
    """The catalog as map_data called it before T3: every WZ getter without a client (the stored, Cosmic, data)."""

    def __init__(self, cat):
        self.cat, self.calls = cat, []

    def __getattr__(self, name):
        return getattr(self.cat, name)

    def _get(self, name, mid, client):
        self.calls.append((name, client))
        return getattr(self.cat, name)(mid)

    def scale(self, mid, client=None):
        return self._get("scale", mid, client)

    def ladders(self, mid, client=None):
        return self._get("ladders", mid, client)

    def field_limit(self, mid, client=None):
        return self._get("field_limit", mid, client)

    def floor_flags(self, mid, client=None):
        return self._get("floor_flags", mid, client)

    def x_extent(self, mid, client=None):
        return self._get("x_extent", mid, client)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = GC.Catalog(GC.ROOT)
        cls.wz_maps = [m for m in cls.cat.valid() if cls.cat.scale(m) is not None]

    def setUp(self):
        manual, size = game_client.manual(), game_client.measured()
        self.addCleanup(game_client.observe, size); self.addCleanup(game_client.set_manual, manual)
        game_client.set_manual(game_client.AUTO); game_client.observe(None)
        p = mock.patch.object(game_client, "lab_forced", return_value=False); p.start(); self.addCleanup(p.stop)

    def set_client(self, c):
        game_client.set_manual(game_client.AUTO if c is None else c)
        self.assertEqual(game_client.client(), c)


class TestCosmicAndNotIdentifiedUnchanged(Base):
    def test_the_catalog_has_wz_maps(self):
        self.assertGreater(len(self.wz_maps), 100)

    def test_every_valid_map_identical_to_the_unnamed_getters(self):
        for c in (None, game_client.COSMIC):
            self.set_client(c)
            for mid in self.cat.valid():
                ref = Unnamed(self.cat)
                got = map_data.load(self.cat, mid, FarmConfig())
                want = map_data.load(ref, mid, FarmConfig())
                self.assertEqual(got, want, (c, mid))
                self.assertTrue(all(client == c for _, client in ref.calls), (c, mid, ref.calls))

    def test_the_client_reaches_each_getter_used(self):
        mid = self.wz_maps[0]
        for c in (None, game_client.COSMIC, game_client.CLASSIC):
            self.set_client(c)
            ref = Unnamed(self.cat)                     # answers as stored whatever the client: every getter is reached
            map_data.load(ref, mid, FarmConfig())
            self.assertEqual({n for n, _ in ref.calls}, {"scale", "ladders", "field_limit", "floor_flags", "x_extent"}, c)
            self.assertEqual({client for _, client in ref.calls}, {c}, c)


class TestClassicGetsNoCosmicWzData(Base):
    def test_a_classic_client_loads_the_map_without_wz_semantics(self):
        self.set_client(game_client.CLASSIC)
        for mid in self.wz_maps:
            with self.assertLogs("msbot.smart_patrol", "WARNING"):                          # the warning, as before
                j, fc, info = map_data.load(self.cat, mid, FarmConfig())
            self.assertEqual(j,GG.load(self.cat.root / self.cat.maps[mid]["json"]), mid)   # the source file as stored
            self.assertEqual(fc, FarmConfig(), mid)                                          # the default scale
            self.assertEqual((info["scale_source"], info["ladders"], info["no_fall_down"], info["no_jump_down"],
                              info["x_extent"]), ("default", None, None, None, None), mid)
            self.assertEqual(info["notes"], [f"map {mid}: no WZ semantics in the catalog for the Classic client - map "
                                             f"scale {FarmConfig().screen_px_per_minimap_px} (default), ladder and "
                                             f"foothold flags unknown"], mid)

    def test_the_note_of_a_map_without_wz_data_is_unchanged_for_cosmic(self):
        cat = GC.Catalog(GC.ROOT)                                       # its own copy: one map's WZ sidecar left out
        mid = self.wz_maps[0]
        cat.maps[mid] = {k: v for k, v in cat.maps[mid].items() if k != "wz"}
        for c in (None, game_client.COSMIC):
            self.set_client(c)
            with self.assertLogs("msbot.smart_patrol", "WARNING"):
                _, _, info = map_data.load(cat, mid, FarmConfig())
            self.assertEqual(info["notes"], [f"map {mid}: no WZ semantics in the catalog - map scale "
                                             f"{FarmConfig().screen_px_per_minimap_px} (default), ladder and foothold "
                                             f"flags unknown"], c)


if __name__ == "__main__":
    unittest.main()
