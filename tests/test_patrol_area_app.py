"""Restricted Patrol Area in the app's start chain (0.1.7; owner OD-3, OD-9, OD-10 of 2026-12-14):
  - app_config.APP_PATROL_AREA_APPROVED is committed False: nothing is read, no note, no refusal (tests inject True);
  - with it True: no file / cleared = the whole map; a valid area = its rectangle, a note and the Start-confirmation
    line; a changed map (pin_changed), an invalid area, a damaged file or a newer version's file REFUSE the Start with
    what to do - never the whole map in its place (Resolved.area_refusal; FarmPanel's start chain shows it);
  - SmartPatrolRun._prepare_input: the constant again, a refused area never builds, the run's controller gets the area.
Nothing here sends a key: the fake keyboard of the stage-2 tests, the run is only prepared."""
import json
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import test_smart_patrol_app_run_input as RI  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot import patrol_area as PA  # noqa: E402
from msbot.farm.input import InputEngine  # noqa: E402
from msbot.smart_patrol import app_config as AC  # noqa: E402
from msbot.smart_patrol import app_run as AR  # noqa: E402
from msbot.smart_patrol import profile as PROFILE  # noqa: E402

FSOE = "100040000"
CAT = GC.Catalog(GC.ROOT)
GEO = PA.geometry_for(CAT, FSOE)
FIX = "open Patrol area on the Farming page, then save the area again or clear it"


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="msbot-patrol-area-app-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.store = types.SimpleNamespace(root=self.root)

    def resolve(self, approved=True, request=None):
        with ExitStack() as st:
            for c in RI.CONSTS:
                st.enter_context(mock.patch.object(AC, c, True))
            st.enter_context(mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", approved))
            st.enter_context(mock.patch("msbot.map_settings.load", return_value=(RI.SAVED, "map settings")))
            return AC.resolve(self.store, FSOE, request or AC.RunRequest(), "z", RI.GUARD, catalog=CAT)

    def save(self, platform=13):
        area, v = PA.make_area(FSOE, PA.area_for_platform(GEO, platform), GEO)
        self.assertEqual(PA.save(self.root, area)["outcome"], "verified")
        return area

    def write(self, doc):
        p = PA.area_path(self.root, FSOE)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode("utf-8"))

    def doc(self, **kw):
        d = {"schema": 1, "map_id": FSOE, "rect": list(PA.area_for_platform(GEO, 13)), "geometry_pin": GEO.pin}
        d.update(kw)
        return d


class TestResolve(Base):
    def test_the_committed_constant_is_false(self):
        self.assertIs(AC.APP_PATROL_AREA_APPROVED, False)
        self.assertIsNone(PROFILE.product(combat=True)[0].patrol_area)    # every other caller: the whole map

    def test_without_the_approval_nothing_is_read(self):
        self.write(self.doc(geometry_pin="g1:changed"))                    # would be refused if it were read
        with mock.patch.object(PA, "read", side_effect=AssertionError("read")):
            res = self.resolve(approved=False)
        self.assertEqual((res.patrol_area, res.area_refusal, res.area_platforms), (None, None, ()))
        self.assertFalse([n for n in res.notes if "patrol area" in n])
        f = res.as_features()
        self.assertEqual((f["patrol_area"], f["patrol_area_approved"], f["patrol_area_refusal"]), (None, False, None))

    def test_no_area_or_a_cleared_one_is_the_whole_map(self):
        res = self.resolve()
        self.assertEqual((res.patrol_area, res.area_refusal), (None, None))
        self.save()
        self.assertEqual(PA.clear(self.root, FSOE)["outcome"], "verified")
        res = self.resolve()
        self.assertEqual((res.patrol_area, res.area_refusal), (None, None))
        self.assertFalse([n for n in res.notes if "patrol area" in n])

    def test_a_valid_area_is_used_with_a_note(self):
        area = self.save(13)
        res = self.resolve()
        self.assertIsNone(res.refusal); self.assertIsNone(res.area_refusal)
        self.assertEqual(res.patrol_area, tuple(area.rect))
        self.assertEqual(res.area_platforms, (13,))
        self.assertIn("patrol area: on (1 platform)", res.notes)
        with mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", True):     # (read when the summary is written)
            f = res.as_features()
        self.assertEqual((f["patrol_area"], f["patrol_area_platforms"], f["patrol_area_approved"]),
                         (list(area.rect), [13], True))

    def test_an_area_that_cannot_be_used_refuses_the_start(self):
        cases = {"pin_changed": (self.doc(geometry_pin="g1:changed"), "the map data changed since the patrol area was "
                                                                      f"saved - {FIX}"),
                 "no pin": (self.doc(geometry_pin=None), f"the map data changed since the patrol area was saved - {FIX}"),
                 "invalid": (self.doc(rect=[180.0, 1.0, 200.0, 3.0]),
                             "the saved patrol area cannot be used (No platform is inside the rectangle. Include at "
                             f"least one platform) - {FIX}"),
                 "damaged": (b"{not json", f"the saved patrol area of this map cannot be read - {FIX}"),
                 "newer": (self.doc(schema=2), "the patrol area of this map was saved by a newer version of the bot, "
                                               "and this version can neither use nor change it - use the newer version")}
        for name, (doc, text) in cases.items():
            with self.subTest(name):
                self.write(doc)
                res = self.resolve()
                self.assertEqual(res.area_refusal, text)
                self.assertIsNone(res.patrol_area)                       # never the whole map in its place
                self.assertIsNone(res.refusal)                           # (keys / potions: their own field)
                self.assertEqual(res.as_features()["patrol_area_refusal"], text)

    def test_a_check_that_fails_is_a_refusal(self):
        self.save()
        with mock.patch.object(PA, "validate", side_effect=RuntimeError("boom")):
            res = self.resolve()
        self.assertEqual(res.area_refusal, f"the saved patrol area could not be checked (RuntimeError) - {FIX}")
        self.assertIsNone(res.patrol_area)


class TestRun(Base):
    def prepare(self, res, approved=True):
        run = AR.SmartPatrolRun(lambda: None, CAT, FSOE, T.FastEStop())
        self.addCleanup(run.stop, "test end")
        with mock.patch.object(AC, "APP_PATROL_AREA_APPROVED", approved):
            run.prepare(AR.INPUT_MODE, engine=InputEngine(T.FakeKeyboard(), lambda: True, T.FastEStop()), resolved=res,
                        rb8=RI.FakeRb8() if res.combat else None)
        return run

    def test_the_run_patrols_the_area(self):
        self.save(13)
        run = self.prepare(self.resolve())
        self.assertEqual(run.ctl.area.allowed_set, {13})
        self.assertEqual(run.ctl.nav.targets, {13})

    def test_the_whole_map_without_an_area(self):
        run = self.prepare(self.resolve())
        self.assertIsNone(run.ctl.area); self.assertIsNone(run.ctl.cfg.patrol_area)

    def test_never_without_the_approval_or_with_a_refused_area(self):
        self.save(13)
        res = self.resolve()
        with self.assertRaisesRegex(ValueError, "the patrol area is not approved for this build - nothing was built"):
            self.prepare(res, approved=False)
        bad = replace(res, patrol_area=None, area_refusal="the map data changed")
        with self.assertRaisesRegex(ValueError, "Smart Patrol refused: the map data changed"):
            self.prepare(bad)


class TestFarmPanel(Base):
    def confirm(self, res):
        from msbot.ui.farm_panel import FarmPanel
        return FarmPanel.sp_confirm_text(types.SimpleNamespace(_map_label=lambda mid: "a map"), FSOE, res)

    def test_the_start_confirmation_names_the_area(self):
        line = ("Patrol area: ON - 1 platform; other platforms are only crossed on the way, and outside the area Smart "
                "Patrol returns first.")
        self.assertNotIn("Patrol area", self.confirm(self.resolve()))      # the whole map: no line
        self.save(13)
        self.assertIn(line, self.confirm(self.resolve()).split("\n"))
        self.assertNotIn("Patrol area", self.confirm(self.resolve(approved=False)))

    def test_the_start_chain_shows_the_refusal_and_builds_nothing(self):
        from msbot.ui.farm_panel import FarmPanel
        self.write(self.doc(geometry_pin="g1:changed"))
        res = self.resolve()
        shown = []
        panel = types.SimpleNamespace(smart_patrol_map=lambda: (FSOE, None), _sp_resolve=lambda mid: (RI.GUARD, res),
                                      _sp_refuse=shown.append, _sp_detailed=mock.Mock(side_effect=AssertionError))
        FarmPanel._start_smart_patrol(panel, None, None, None)
        self.assertEqual(shown, [f"Smart Patrol cannot start: the map data changed since the patrol area was saved - "
                                 f"{FIX}. No input is sent."])


if __name__ == "__main__":
    unittest.main()
