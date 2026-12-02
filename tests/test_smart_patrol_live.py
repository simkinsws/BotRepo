"""Smart Patrol stage 1 (READ-ONLY dry run): DryRun on recorded live data, lifecycle, and the main-window switch.
Nothing is ever sent: the dry run has no action sink and never imports msbot.farm.input."""
import json
import shutil
import tempfile
import time
import types
import unittest
from pathlib import Path

import cv2

from msbot import geometry_catalog as GC
from msbot.observation import CaptureStatus, MinimapObs, MonsterObs, Observation, PlayerObs, Status
from msbot.smart_patrol import live

REC = Path(r"C:\GIT\sprite_check\d46\live_session")
HHG2 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\hhg2\replay.json")
MGS = Path(__file__).resolve().parents[1] / "data_lab" / "rb8_sessions" / "20261129-150013"
MGR = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\replay.json")


def rb8_result(fid, t, mid, boxes):
    from rb8.diagnostics import Result
    ms = tuple(MonsterObs(n, float(x), float(f), tuple(b), 1.0, "left") for n, b, x, f in boxes)
    return Result(fid, t + 0.3, mid, "ok", 19, ms, {}, 280.0, frame_t=t)


class Frame:
    def __init__(self, obs, image):
        self.obs, self.image = obs, image


def obs_of(fid, t, rect, marker, player):
    pl = PlayerObs(player[0], player[1], tuple(int(v) for v in player[2]), 1.0, "left") if player else None
    return Observation(frame_id=fid, t=t, capture=CaptureStatus.OK, foreground=True, player=pl,
                       player_status=Status.OK if pl else Status.NOT_FOUND,
                       minimap=MinimapObs(tuple(int(v) for v in rect), "auto") if rect else None,
                       minimap_status=Status.OK if rect else Status.NOT_FOUND,
                       marker=tuple(marker) if marker else None, marker_status=Status.OK if marker else Status.NOT_FOUND)


class TestDryRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cat = GC.Catalog(GC.ROOT)

    def test_never_imports_or_sends_input(self):
        src = Path(live.__file__).read_text(encoding="utf-8")
        self.assertNotIn("farm.input", src.replace("never imports or calls msbot.farm.input", ""))
        self.assertNotIn("ActionSink", src)

    def test_no_map_identity_pauses(self):
        d = live.DryRun(self.cat, self.tmp); d.stats = dict(ticks=0, states={}, loc={}, ages=[], tick_ms=[], cpu_thread=[],
                                                            cpu_proc=[], ram=[], latches=[], climbs=0, maps=set(), t0=0.0)
        rec = d.tick(Frame(obs_of(1, 1.0, None, None, None), None), None, None, 1.0)
        self.assertEqual(rec["state"], "PAUSED")

    @unittest.skipUnless(MGS.exists() and MGR.exists(), "MG R-B8 session not available")
    def test_mg_session_with_the_real_r_b8_results(self):
        """the 25-min MG session: recorded frames + the R-B8 boxes logged live for those frames."""
        frames = json.loads(MGR.read_text())["frames"][:120]
        d = live.DryRun(self.cat, self.tmp); recs = self._run(d, frames, "104030001",
                                                              lambda r: (r["ev"], r["boxes"]), MGS / "evidence")
        self._check(d, recs)

    @unittest.skipUnless(REC.exists() and HHG2.exists(), "HHG II recording not available")
    def test_hhg2_recording(self):
        frames = json.loads(HHG2.read_text())["frames"][:300]
        boxes = lambda r: (r["frame"], [dict(name=n, box=b, x=(b[0] + b[2]) / 2, feet=b[3]) for n, b, s in r["monsters"]])
        d = live.DryRun(self.cat, self.tmp); recs = self._run(d, frames, "104040001", boxes, REC / "frames")
        self._check(d, recs)
        located = sum(1 for x in recs if x.get("loc") and x["loc"][0] == "PLATFORM") / len(recs)
        self.assertGreater(located, 0.8)

    def _run(self, d, frames, mid, pick, folder):
        d.stats = dict(ticks=0, states={}, loc={}, ages=[], tick_ms=[], cpu_thread=[], cpu_proc=[], ram=[], latches=[],
                       climbs=0, maps=set(), t0=0.0)
        d.dir = self.tmp; d._fh = open(self.tmp / "decisions.jsonl", "w", encoding="utf-8"); recs = []
        for k, r in enumerate(frames):
            name, bx = pick(r); img = cv2.imread(str(folder / name))
            o = obs_of(k, r["t"], r["rect"], r["marker"], r.get("player") and
                       ([r["player"]["x"], r["player"]["feet"], r["player"]["box"]] if isinstance(r["player"], dict) else r["player"]))
            res = rb8_result(k, r["t"] - 0.4, mid, [(b["name"], b["box"], b["x"], b["feet"]) for b in bx])
            recs.append(d.tick(Frame(o, img), res, mid, r["t"]))
        d._fh.close()
        return recs

    def _check(self, d, recs):
        for x in recs:
            if x["state"] in ("PAUSED", "LATCHED"):
                self.assertIsNone(x.get("would_send"), x)
            if x.get("leg"):
                self.assertIn(x["leg"][0], d.ctl.world.links)                 # verified ropes only
        s = d.summary()
        self.assertEqual(s["ticks"], len(recs)); self.assertIsNotNone(s["monster_picture_age_s"]["median"])
        self.assertLess(s["tick_ms"]["median"], 50)

    def test_thread_lifecycle_writes_a_summary(self):
        d = live.DryRun(self.cat, self.tmp, interval_s=0.02)
        o = obs_of(1, time.monotonic(), None, None, None)
        d.start(lambda: Frame(o, None), lambda: None, lambda: None); time.sleep(0.3); d.stop()
        self.assertTrue((d.dir / "summary.json").exists()); self.assertFalse(d.running)


class TestMainWindowSwitch(unittest.TestCase):
    """the dry run starts only with MSBOT_SMART_PATROL_DRY=1 and R-B8 running; it stops otherwise."""

    def _ns(self, rb8_running):
        class Rb8:
            running = rb8_running

            def latest(self):
                return None
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        return types.SimpleNamespace(geometry=types.SimpleNamespace(catalog=GC.Catalog(GC.ROOT)), rb8=Rb8(), sp_dry=None,
                                     worker=None, _rb8_map=None, store=types.SimpleNamespace(root=tmp))

    def test_switch(self):
        import os
        from unittest import mock
        from msbot.ui.main_window import MainWindow
        ns = self._ns(True)
        os.environ.pop("MSBOT_SMART_PATROL_DRY", None)
        MainWindow._sync_smart_patrol_dry(ns); self.assertIsNone(ns.sp_dry)                       # off by default
        os.environ["MSBOT_SMART_PATROL_DRY"] = "1"
        try:
            with mock.patch.dict(os.environ, {"MSBOT_RELEASE": "1"}):                             # a release build:
                MainWindow._sync_smart_patrol_dry(ns); self.assertIsNone(ns.sp_dry)               # never by a variable
            MainWindow._sync_smart_patrol_dry(ns); self.assertTrue(ns.sp_dry.running)
            ns.rb8.running = False
            MainWindow._sync_smart_patrol_dry(ns); self.assertFalse(ns.sp_dry.running)            # R-B8 off -> stops
        finally:
            os.environ.pop("MSBOT_SMART_PATROL_DRY", None)
            if ns.sp_dry is not None and ns.sp_dry.running:
                ns.sp_dry.stop()


if __name__ == "__main__":
    unittest.main()
