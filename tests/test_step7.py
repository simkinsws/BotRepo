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


from tests.test_map_dynamic import HHG1_TITLE, TestDynamic as _Dyn  # noqa: E402
from tests.test_map_display import MG, HHG1, MG_TITLE, WithMG, frame  # noqa: E402
from tests.test_modern_ui import HAVE  # noqa: E402

MG_LABEL = "Mushroom Garden (Hidden Street)"


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestStartupIdentity(_Dyn):
    test_saving_a_title_calibration_updates_everything_without_restart = None
    test_idle_transitions_update_the_observed_map_only = None
    test_without_the_lab_layer_nothing_changes = None

    def test_a1_startup_map_shown_before_connect_then_live(self):
        w, c, svc, pd, _ = self.window()
        c.geometry.catalog = WithMG(GC.ROOT)
        self.assertEqual(svc.extra_fn()["map_identity"]["basis"], None)                 # nothing known yet
        c.set_startup_map("cosmic", MG, MG_LABEL, linked=False)
        x = svc.extra_fn()["map_identity"]
        self.assertEqual((x["id"], x["basis"], x["live"], x["status"]), (MG, "startup", False, "STARTUP"))
        self.assertIsNone(svc.extra_fn()["map_observed"]["id"])                         # never shown as observed
        self.assertEqual(pd.maps()["identity"]["id"], MG); self.assertEqual(pd.farming()["identity"]["id"], MG)
        self.see(c, frame(HHG1, HHG1_TITLE))                                            # a live observation wins
        x = svc.extra_fn()["map_identity"]
        self.assertEqual((x["id"], x["basis"]), (HHG1, "live"))
        c.stop()                                                                        # Disconnect: no stale live map
        self.assertIsNone(c.map_observed()["id"])
        self.assertEqual(c.map_identity()["basis"], "startup")

    def test_a1_connected_but_unrecognised_is_never_the_startup_map(self):
        w, c, svc, pd, _ = self.window()
        c.geometry.catalog = WithMG(GC.ROOT); c.set_startup_map("cosmic", MG, MG_LABEL, linked=False)
        c.worker = mock.Mock(running=True)                                              # connected
        self.addCleanup(setattr, c, "worker", None)
        self.see(c, frame(MG, None))                                                    # title not readable
        x = c.map_identity()
        self.assertEqual((x["id"], x["basis"], x["live"]), (None, None, True))

    def test_a1_session_records_the_startup_identity(self):
        from msbot.maps_app import MapSession
        s = MapSession(mock.Mock(), []); win = mock.Mock()
        s.identity = ("cosmic", MG, MG_LABEL, None); s.apply_identity(win)
        win.set_startup_map.assert_called_once_with("cosmic", MG, MG_LABEL, False)


class TestA2MapCheckAndPreview(unittest.TestCase):
    def test_map_check_tile_keeps_the_guard_values(self):
        from msbot.ui.modern import status as ST
        def tile(ms):
            v = ST.build(False, None, None, None, ms)
            return next(t for t in v.tiles if t.key == "map")
        t = tile(("ok", "Unknown map", None))
        self.assertEqual((t.title, t.value, t.tone, t.sub), ("Map check", "Confirmed", ST.OK, "Setup: Unknown map"))
        t = tile(("wrong", "Henesys Hunting Ground I", "Perion Street Corner"))
        self.assertEqual((t.value, t.tone, t.sub), ("Wrong map", ST.BAD, "Game shows Perion Street Corner"))
        self.assertEqual(tile(("unseen", "x", None)).value, "Not confirmed")
        t = tile(("off", "Henesys Hunting Ground I", None))                   # never the setup name as the value
        self.assertEqual((t.value, t.sub), ("Not checked", "Setup: Henesys Hunting Ground I - not connected"))

    def test_lab_preview_follows_the_identity_never_the_setup_name(self):
        from msbot.ui.map_preview import MapPreview
        hhg = next(p for p in maplib.load_packs() if p.id == "henesys_hunting_ground_1")
        mp = MapPreview(GC.Catalog())
        self.assertEqual(mp.resolve_map(None, hhg)["basis"], "name")           # Classic (no lab layer): as before
        out = mp.resolve_map({"id": None, "status": "NONE", "reason": "not connected"}, hhg)
        self.assertEqual((out["id"], out["reason"]), (None, "Not connected - the map is shown after Connect"))
        out = mp.resolve_map({"id": None, "status": "NONE", "reason": "no title"}, hhg)
        self.assertIsNone(out["id"]); self.assertIn("not recognised right now", out["reason"])
        out = mp.resolve_map({"id": HHG1, "label": "HHG I", "basis": "startup"}, None)
        self.assertEqual((out["id"], out["basis"]), (HHG1, "startup"))
        self.assertIn("not live", out["reason"])


from tests.test_map_settings import Base as _MSBase, EDGES  # noqa: E402
from tests.test_map_dynamic import tree  # noqa: E402


class TestPeek(_MSBase):
    def test_peek_reads_the_map_values_without_writing(self):
        from msbot import map_settings as MS
        cfg, src = MS.peek(self.st, "cosmic", HHG1)                              # linked set-up, nothing saved yet
        self.assertEqual((src, cfg.left_bound), ("linked set-up (read only)", 90.5))
        cfg, src = MS.peek(self.st, "cosmic", "104040001")                       # no settings, no link
        self.assertEqual((src, cfg.left_bound), ("no saved values for this map - defaults", None))
        self.assertIsNone(MS.peek(self.st, "classic", HHG1)[0].left_bound)       # client-scoped link
        self.assertFalse(MS.root(self.st).exists())                              # read only


@unittest.skipUnless(HAVE, "QFluentWidgets not installed")
class TestObservedValues(_Dyn):
    test_saving_a_title_calibration_updates_everything_without_restart = None
    test_idle_transitions_update_the_observed_map_only = None
    test_without_the_lab_layer_nothing_changes = None

    def test_displayed_map_values_follow_the_game_without_switching(self):
        from dataclasses import replace
        from msbot import map_settings as MS
        from msbot.farm.config import FarmConfig
        w, c, svc, pd, st = self.window()
        c.geometry.catalog = WithMG(GC.ROOT); c.use_map_settings(MG, linked=False)      # the bot holds MG's values
        cfg = c.farm.cfg
        MS.save(st, HHG1, replace(FarmConfig(), **EDGES), source="test")                # HHG I saved earlier
        before = tree(st.root)
        self.see(c, frame(MG, MG_TITLE))
        self.assertIsNone(pd.farming()["identity_values"])                              # the held map: nothing extra
        self.see(c, frame(HHG1, HHG1_TITLE))                                            # idle: game moved to HHG I
        iv = pd.farming()["identity_values"]
        self.assertEqual((iv["id"], iv["source"], iv["area"]["left"]), (HHG1, "map settings", 90.5))
        self.assertIs(c.farm.cfg, cfg); self.assertIsNone(c.farm.loop)                  # nothing switched / started
        self.assertEqual(c.settings_map()["id"], MG)
        MS.save(st, HHG1, replace(FarmConfig(), **dict(EDGES, left_bound=80.5)))         # saved again: refreshed
        self.assertEqual(pd.farming()["identity_values"]["area"]["left"], 80.5)
        self.see(c, frame(MG, None))                                                    # not recognised: nothing
        self.assertIsNone(pd.farming()["identity_values"])
        after = tree(st.root); after.pop("map_settings/104040000/farm.json", None)
        before.pop("map_settings/104040000/farm.json", None)
        self.assertEqual({k for k in after if not k.startswith("logs")}, {k for k in before if not k.startswith("logs")})


if __name__ == "__main__":
    unittest.main()
