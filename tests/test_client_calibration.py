"""0.1.7 C1: per-client calibration (Cosmic 800x600, Classic 1366x768). The profile's existing absolute-pixel fields
stay the Cosmic values; Classic keeps its own in Profile.clients["classic"]. Offline: synthetic frames, temp data
folders, the 0.1.6 reader read from git (release-0.1.6); no game, no input."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np

from msbot import character_profile as CP
from msbot import client, readiness as RD, release
from msbot.calibration_flow import CalibrationFlow
from msbot.capture import _frame, check_image
from msbot.config import (LEGACY_CLIENT, ClientCalibration, ConfigStore, Profile, character_fingerprint, for_client,
                          from_client, profile_from_dict, profile_to_dict)
from msbot.engine import PerceptionEngine
from msbot.observation import Status
from tests import synthetic as S

ROOT = Path(__file__).resolve().parents[1]
CLASSIC_HP, CLASSIC_MP = (503, 751, 608, 765), (611, 751, 716, 765)
COSMIC_HP, COSMIC_MP = (300, 580, 400, 590), (410, 580, 510, 590)


def reset():
    client.observe(None); client.set_manual(client.AUTO)


def load_016(name):
    """The 0.1.6 module `msbot.<name>` from the release tag (git show). Its `.config` import is the 0.1.6 config read
    the same way; its other relative imports are this msbot's (unchanged modules)."""
    key = f"msbot._{name}_016"
    if key in sys.modules:
        return sys.modules[key]
    try:
        src = subprocess.run(["git", "show", f"release-0.1.6:msbot/{name}.py"], cwd=ROOT, capture_output=True,
                             text=True, encoding="utf-8", check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    if name != "config":
        if load_016("config") is None:
            return None
        src = src.replace("from .config import", "from msbot._config_016 import")
    spec = importlib.util.spec_from_loader(key, loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "msbot"
    sys.modules[key] = mod
    exec(compile(src, f"release-0.1.6:msbot/{name}.py", "exec"), mod.__dict__)
    return mod


def profile_016_json():
    """A profile.json as 0.1.6 writes it (Cosmic bars, manual minimap, a search area)."""
    p = replace(S.profile(), vitals=replace(S.profile().vitals, hp_rect=COSMIC_HP, mp_rect=COSMIC_MP),
                minimap=replace(S.profile().minimap, mode="manual", manual_rect=(10, 10, 200, 150)),
                character=replace(S.profile().character, search_rect=(0, 0, 800, 600)))
    return p


class Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        os.environ.pop("MSBOT_LAB", None); os.environ.pop(release.RELEASE_ENV, None)
        reset(); self.addCleanup(reset)
        self.tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.tmp, True)


class TestModel(Base):
    def test_cosmic_is_the_profile_itself(self):
        p = profile_016_json()
        self.assertIs(for_client(p, LEGACY_CLIENT), p)
        self.assertIs(for_client(p, None), p)
        self.assertIs(from_client(p, p, LEGACY_CLIENT), p)

    def test_classic_never_sees_the_cosmic_values(self):
        p = profile_016_json()
        v = for_client(p, "classic")
        self.assertEqual((v.vitals.hp_rect, v.vitals.mp_rect, v.minimap.mode, v.minimap.manual_rect,
                          v.character.search_rect), (None, None, "auto", None, None))
        self.assertEqual(v.character.feet_offset, p.character.feet_offset)    # sprite-scale values are shared
        self.assertEqual(v.templates.keys(), p.templates.keys())

    def test_calibrating_one_client_keeps_the_other(self):
        base = profile_016_json()
        v = for_client(base, "classic")
        v = replace(v, vitals=replace(v.vitals, hp_rect=CLASSIC_HP, mp_rect=CLASSIC_MP))
        saved = from_client(base, v, "classic")
        self.assertEqual((saved.vitals.hp_rect, saved.vitals.mp_rect), (COSMIC_HP, COSMIC_MP))
        self.assertEqual(saved.minimap, base.minimap); self.assertEqual(saved.character, base.character)
        self.assertEqual(saved.clients, {"classic": ClientCalibration(hp_rect=CLASSIC_HP, mp_rect=CLASSIC_MP)})
        self.assertEqual(for_client(saved, "classic").vitals.hp_rect, CLASSIC_HP)
        # and back: a Cosmic recalibration leaves the Classic values alone
        c = replace(saved, vitals=replace(saved.vitals, hp_rect=(1, 2, 30, 12)))
        self.assertEqual(from_client(saved, c, LEGACY_CLIENT).clients, saved.clients)

    def test_round_trip_and_cosmic_only_file_unchanged(self):
        p = profile_016_json()
        d = profile_to_dict(p)
        self.assertNotIn("clients", d)                          # written exactly as before 0.1.7
        self.assertEqual(profile_from_dict(json.loads(json.dumps(d))), p)
        q = replace(p, clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP, minimap_mode="manual",
                                                             minimap_rect=(4, 4, 300, 200))})
        dq = json.loads(json.dumps(profile_to_dict(q)))
        self.assertEqual(dq["clients"]["classic"]["hp_rect"], list(CLASSIC_HP))
        self.assertEqual(profile_from_dict(dq), q)

    def test_bad_values_refused(self):
        for raw in ({"classic": {"hp_rect": [10, 10, 5, 20]}}, {"classic": {"minimap_mode": "x"}}, [1]):
            d = profile_to_dict(profile_016_json()); d["clients"] = raw
            with self.assertRaises(ValueError):
                profile_from_dict(d)
        d = profile_to_dict(profile_016_json()); d["clients"] = {"future_client": {"hp_rect": [1, 1, 9, 9]}}
        with self.assertLogs("msbot.config", "WARNING"):
            self.assertEqual(profile_from_dict(d).clients, {})   # an unknown client is ignored, not an error

    def test_fingerprint_unchanged_for_cosmic_only(self):
        p = profile_016_json()
        q = replace(p, clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP)})
        self.assertNotEqual(character_fingerprint(p), character_fingerprint(q))   # Classic bars are calibration
        old = load_016("config")
        if old is None:
            self.skipTest("release-0.1.6 not available")
        p16 = old.profile_from_dict(profile_to_dict(p)).with_template("x", np.zeros((2, 2, 3), np.uint8))
        p16 = replace(p16, templates=p.templates)
        self.assertEqual(old.character_fingerprint(p16), character_fingerprint(p))


class TestRollback016(Base):
    """A 0.1.6 rollback (Auto Update) reads both the profiles it wrote and those written by 0.1.7."""

    def setUp(self):
        super().setUp()
        self.old = load_016("config")
        if self.old is None:
            self.skipTest("release-0.1.6 not available")

    def test_016_profile_loads_unchanged_as_cosmic(self):
        p = profile_016_json()
        self.old.ConfigStore(self.tmp).save_profile(self.old.profile_from_dict(profile_to_dict(p)))
        raw = (Path(self.tmp) / "profiles" / "test" / "profile.json").read_bytes()
        got, err = ConfigStore(self.tmp).load_profile("test")
        self.assertIsNone(err)
        self.assertEqual((got.vitals, got.minimap, got.character, got.clients), (p.vitals, p.minimap, p.character, {}))
        ConfigStore(self.tmp).save_profile(got)                  # 0.1.7 saves it back: byte-identical file
        self.assertEqual((Path(self.tmp) / "profiles" / "test" / "profile.json").read_bytes(), raw)

    def test_017_profile_read_by_016(self):
        p = replace(profile_016_json(), clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP, mp_rect=CLASSIC_MP)})
        ConfigStore(self.tmp).save_profile(p)
        got, err = self.old.ConfigStore(self.tmp).load_profile("test")
        self.assertIsNone(err)                                   # read, not quarantined as damaged
        self.assertEqual((got.vitals.hp_rect, got.vitals.mp_rect), (COSMIC_HP, COSMIC_MP))   # the Cosmic values
        self.assertEqual(got.minimap.manual_rect, (10, 10, 200, 150))
        self.assertFalse(list((Path(self.tmp) / "profiles" / "test").glob("*.corrupt-*")))

    def test_017_character_profile_read_by_016(self):
        old_cp = load_016("character_profile")
        self.assertIs(old_cp.ConfigStore, self.old.ConfigStore)        # the 0.1.6 reader, not this one
        p = replace(profile_016_json(), clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP)})
        (Path(self.tmp) / "character").mkdir()
        CP.save(ConfigStore(self.tmp), p)
        got = old_cp.load(ConfigStore(self.tmp))
        self.assertIsNotNone(got)
        self.assertEqual(got.vitals.hp_rect, COSMIC_HP)


class TestSaveAndCopy(Base):
    def test_classic_only_change_is_saved_in_the_character_profile(self):
        us = ConfigStore(self.tmp); (Path(self.tmp) / "character").mkdir()
        p = profile_016_json()
        self.assertTrue(CP.save(us, p))
        q = replace(p, clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP)})
        self.assertTrue(CP.save(us, q))
        self.assertEqual(CP.load(us).clients, q.clients)
        self.assertEqual(CP.character_only(q).clients, q.clients)

    def test_status_bars_follow_the_client(self):
        us = ConfigStore(self.tmp); (Path(self.tmp) / "character").mkdir()
        CP.save(us, profile_016_json())
        self.assertEqual((CP.status(us)["hp_bar"], CP.status(us)["mp_bar"]), (True, True))   # not identified: Cosmic
        client.observe((800, 600))
        self.assertEqual((CP.status(us)["hp_bar"], CP.status(us)["mp_bar"]), (True, True))
        client.observe((1366, 768))
        self.assertEqual((CP.status(us)["hp_bar"], CP.status(us)["mp_bar"]), (False, False))


class TestEngine(Base):
    def _run(self, p, frame, cl=None):
        eng = PerceptionEngine(p, clock=lambda: 0.0)
        st, det = check_image(frame)
        fr = _frame(frame, st, det, True, "test", cl)
        return eng, eng.process(fr), fr

    def test_not_identified_and_cosmic_read_the_profile_fields(self):
        p, f = S.profile(), S.scene(hp=40)
        _, before, _ = self._run(p, f)
        self.assertEqual(before.hp_status, Status.OK)
        client.observe((1366, 768))                             # a picture not from a game window: as before
        _, o, _ = self._run(p, f)
        self.assertEqual((o.hp, o.hp_status), (before.hp, before.hp_status))
        eng, o, fr = self._run(p, f, "cosmic")                  # Cosmic identified: the very same profile object
        self.assertIs(eng._for_client(fr), p)
        self.assertEqual((o.hp, o.hp_status, o.mp, o.minimap, o.marker), (before.hp, before.hp_status, before.mp,
                                                                         before.minimap, before.marker))

    def test_classic_uses_only_its_own_bars(self):
        p, f = S.profile(), S.scene(hp=40)
        _, o, _ = self._run(p, f, "classic")
        self.assertEqual((o.hp_status, o.mp_status), (Status.NOT_CONFIGURED, Status.NOT_CONFIGURED))
        q = replace(p, vitals=replace(p.vitals, hp_rect=(1, 1, 20, 10)),     # Cosmic values elsewhere ...
                    clients={"classic": ClientCalibration(hp_rect=S.HP_RECT, mp_rect=S.MP_RECT)})   # ... Classic here
        _, o, _ = self._run(q, f, "classic")
        self.assertEqual(o.hp_status, Status.OK); self.assertAlmostEqual(o.hp.percent, 40, delta=1.5)
        self.assertEqual(o.mp_status, Status.OK)

    def test_classic_manual_minimap_is_its_own(self):
        p = replace(S.profile(), minimap=replace(S.profile().minimap, mode="manual", manual_rect=None))
        _, o, _ = self._run(p, S.scene(), "classic")            # Cosmic "manual, no area" does not reach Classic
        self.assertNotEqual(o.minimap_status, Status.NOT_CONFIGURED)


class TestReadiness(Base):
    def test_cosmic_report_unchanged(self):
        p = replace(S.profile(), vitals=replace(S.profile().vitals, hp_rect=None))
        a = RD.evaluate(p, obs=None, connected=None)
        b = RD.evaluate(p, obs=None, connected=None, client={"client": "cosmic", "label": "Cosmic"})
        self.assertEqual([i for i in a["items"] if i["id"] != "connection"],
                         [i for i in b["items"] if i["id"] != "connection"])

    def test_classic_needs_its_own_bars(self):
        p = S.profile()                                         # Cosmic bars calibrated
        rep = RD.evaluate(p, obs=None, connected=None, client={"client": "classic", "label": "Classic"})
        hp = next(i for i in rep["items"] if i["id"] == "hp_bar")
        self.assertEqual((hp["status"], hp["fix"]), (RD.ACTION, "bars"))
        self.assertIn("for Classic", hp["reason"]); self.assertIn("calibrate it for this game client", hp["reason"])
        q = replace(p, clients={"classic": ClientCalibration(hp_rect=CLASSIC_HP, mp_rect=CLASSIC_MP)})
        rep = RD.evaluate(q, obs=None, connected=None, client={"client": "classic", "label": "Classic"})
        self.assertEqual(next(i for i in rep["items"] if i["id"] == "hp_bar")["status"], RD.NOT_VERIFIED)


class TestCalibrationFlow(Base):
    def test_classic_bars_go_to_the_classic_slot(self):
        base = S.profile()
        self.assertIs(CalibrationFlow(base, S.scene()).profile, base)      # client not given: as before
        fl = CalibrationFlow(base, S.scene(), client="classic")
        self.assertIsNone(fl.profile.vitals.hp_rect)
        fl.target = "hp"; fl.select_rect(*CLASSIC_HP)
        self.assertIn("for the Classic client", fl.apply().text)
        out = fl.collect()
        self.assertEqual(out.vitals, base.vitals)                # the Cosmic values are untouched
        self.assertEqual(out.clients["classic"].hp_rect, CLASSIC_HP)
        fl.target = "mp"; fl.select_rect(*S.MP_RECT); fl.apply()
        fl.target = "hp"; fl.select_rect(*S.HP_RECT); fl.apply()
        res = fl.test().extra["result"]                          # Test on this frame reads the Classic bars
        self.assertEqual(res["hp"]["status"], "OK")

    def test_cosmic_flow_unchanged(self):
        base = S.profile()
        fl = CalibrationFlow(base, S.scene(), client="cosmic")
        self.assertIs(fl.profile, base)
        fl.target = "hp"; fl.select_rect(*COSMIC_HP)
        self.assertEqual(fl.apply().text, f"HP bar region set to {COSMIC_HP}.")
        out = fl.collect()
        self.assertEqual((out.vitals.hp_rect, out.clients), (COSMIC_HP, {}))


if __name__ == "__main__":
    unittest.main()


class TestDashboardBars(unittest.TestCase):
    """The Dashboard's HP / MP reader uses the identified client's own bars (lead, 0.1.7 C1 wiring)."""

    def tearDown(self):
        from msbot import client as CL
        CL.set_manual(CL.AUTO)

    def test_cosmic_keeps_the_profile_bars_and_classic_gets_its_own(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from msbot import client as CL, config as CF
        from msbot.ui import dashboard_commands as DC
        p = CF.Profile()
        p = replace(p, vitals=replace(p.vitals, hp_rect=(1, 2, 3, 4)),
                    clients={CL.CLASSIC: CF.ClientCalibration(hp_rect=(5, 6, 7, 8))})
        c = SimpleNamespace(profile=p)
        CL.set_manual(CL.COSMIC)
        self.assertIs(DC._vitals(c), p.vitals)
        CL.set_manual(CL.CLASSIC)
        self.assertEqual(DC._vitals(c).hp_rect, (5, 6, 7, 8))
        CL.set_manual(CL.CLASSIC)
        empty = SimpleNamespace(profile=replace(p, clients={}))
        self.assertIsNone(DC._vitals(empty).hp_rect)          # never the Cosmic bars for Classic
        self.assertIsNone(DC._vitals(SimpleNamespace(profile=None)))
