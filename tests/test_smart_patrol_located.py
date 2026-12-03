"""P-10 option (b): LOCATED, never RECOGNIZED (msbot/smart_patrol/located.py; SmartPatrolConfig.located_walk, OFF by
default). Offline only: the mock game, the real InputEngine with a FAKE keyboard, and open-loop replays of the two
recorded P-10 stops (Monkey Swamp I, 3 December). No real key is ever sent.

Covered: the switch is off by default (unchanged behaviour); the 3 s character-loss stop fires at the same moment with
the switch on and off; only walk keys while located; refusals on a missing or ambiguous marker, an unconfirmed
registration, an unreadable HP bar, death, the game not in front / a lost minimap (disconnect), a marker jump
(knock-back), a fall, no prior recognition, travel mode and strict validation; scrolling minimaps (world continuity);
the calibration is never refined by a located tick; a closed-loop occlusion in the mock; both recorded stops."""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from test_smart_patrol_stage2 import rig  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import Status, VitalObs  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.located import JX, LocatedTrack  # noqa: E402

MAP = "100040000"                       # The Forest South of Ellinia (mock geometry)
WALK = {"left", "right"}


def hide(o, off):
    return replace(o, player=None, player_status=Status.NOT_FOUND), off


class Rig:
    """mock game -> session -> real InputEngine(FakeKeyboard) -> keys -> mock game (closed loop)."""

    def __init__(self, on=True, seed=3, cfg=None, exec_cfg=ExecConfig(), limits=None, warm=True, farm=FarmConfig()):
        self.g = S.SimGame(MAP, seed)
        self.kb, self.es, self.clk, self.eng = rig()
        self.ctl = Controller(self.g.j, farm, cfg or SmartPatrolConfig(enabled=True, movement_only=True,
                                                                       located_walk=on))
        self.ses = SmartPatrolSession(self.ctl, self.eng, self.es, None, exec_cfg,
                                      limits or SessionLimits(max_seconds=1e9, no_progress_s=1e9), clock=self.clk)
        self.n = 0
        if warm:
            self.warm()

    def step(self, mutate=None):
        self.clk.t = self.g.t
        o, off, mv = self.g.observe()
        if mutate is not None:
            o, off = mutate(o, off)
        rec = self.ses.tick(o, off, mv)
        self.eng.check_leases()
        new = self.kb.events[self.n:]; self.n = len(self.kb.events)
        rec["downs"] = {k for e, k in new if e == "down"}
        held = self.kb.down_keys
        act = next((a for a in ("left", "right", "up", "down") if a in held), None)
        self.g.apply(act)
        return rec

    def warm(self, limit=30.0):
        """until the patrol walks on a confirmed platform (FARM, SEARCH)."""
        while self.g.t < limit:
            rec = self.step()
            if rec["state"] in ("SEARCH", "APPROACH") and self.ctl.mode == "FARM" and self.eng.held & WALK:
                return rec
        raise AssertionError("the mock patrol never started")

    def run(self, seconds, mutate=None):
        out = []
        t_end = self.g.t + seconds
        while self.g.t < t_end and not self.ses.stopped:
            out.append(self.step(mutate))
        return out


class TestLocatedTrack(unittest.TestCase):
    """the evidence chain alone (located.py)."""

    def obs(self, t, marker=(50.0, 40.0), **kw):
        o, _, _ = S.SimGame(MAP, 1).observe()
        return replace(o, t=t, marker=marker, **kw)

    def test_refusals(self):
        off = (2, 1, 0.9)
        cases = [("no run", None, {}, off), ("game not in front", 1, {"foreground": False}, off),
                 ("marker", 1, {"marker": None, "marker_status": Status.NOT_FOUND}, off),
                 ("ambiguous", 1, {"marker_status": Status.AMBIGUOUS}, off),
                 ("registration", 1, {}, (2, 1, 0.79)), ("no offset", 1, {}, None),
                 ("HP unreadable", 1, {"hp": None}, off), ("death", 1, {"hp": VitalObs(0.0)}, off)]
        for name, anchor, kw, o2 in cases:
            tr = LocatedTrack()
            if anchor:
                tr.recognized(self.obs(0.0), off)
            self.assertFalse(tr.step(self.obs(0.1, **kw), o2), name)
            self.assertIsNone(tr.prev, name)                                   # a refusal ends the run

    def test_continuity_in_world_coordinates(self):
        tr = LocatedTrack(); off = (2, 1, 0.9)
        tr.recognized(self.obs(0.0), off)
        self.assertTrue(tr.step(self.obs(0.1, marker=(52.0, 40.0)), off))       # walking
        self.assertFalse(tr.step(self.obs(0.2, marker=(52.0 + JX + 1, 40.0)), off))   # knock-back: run ends
        self.assertFalse(tr.step(self.obs(0.3, marker=(56.0, 40.0)), off))      # ... until the next recognition
        tr.recognized(self.obs(0.4, marker=(56.0, 40.0)), off)
        self.assertTrue(tr.step(self.obs(0.5, marker=(56.0, 41.0)), off))
        self.assertFalse(tr.step(self.obs(1.5, marker=(56.0, 41.0)), off), "a frame gap over 0.8 s ends the run")

    def test_scrolling_minimap(self):
        """the raw marker stands still while the minimap scrolls: the WORLD position decides, both ways."""
        tr = LocatedTrack()
        tr.recognized(self.obs(0.0), (2, 1, 0.9))
        for k in range(1, 6):                                                  # world x 48 -> 43, raw marker fixed
            self.assertTrue(tr.step(self.obs(0.1 * k), (2 + k, 1, 0.9)), k)
        self.assertFalse(tr.step(self.obs(0.6), (2 + 5 + 4, 1, 0.9)))          # a re-registration jump of 4 px
        tr.recognized(self.obs(0.7), (2, 1, 0.9))
        self.assertFalse(tr.step(self.obs(0.8, marker=(56.0, 40.0)), (2, 1, 0.9)),
                         "a raw marker step that the offset does not explain is a jump")


class TestSessionLocated(unittest.TestCase):
    def test_off_by_default_is_unchanged(self):
        self.assertFalse(SmartPatrolConfig().located_walk)
        r = Rig(on=False)
        rec = r.step(hide)
        self.assertEqual(rec["sent"], "character missing: paused, keys released")
        self.assertNotIn("located", rec); self.assertNotIn("located", r.ses.events)
        self.assertEqual(r.eng.held, set())

    def test_walks_only_and_the_3_s_stop_is_unchanged(self):
        stops = {}
        for on in (False, True):
            r = Rig(on=on)
            t0 = r.g.t
            recs = r.run(5.0, hide)
            stop = next(x for x in recs if x["sent"] == "character lost")
            stops[on] = round(stop["t"] - recs[0]["t"], 3)
            if on:
                located = [x for x in recs[:-1]]
                self.assertTrue(all(x["located"] == "located" for x in located))
                self.assertTrue(all(x["downs"] <= WALK for x in recs), "walk keys only while located")
                self.assertTrue(any(x["state"] == "LOCATED" and x["held"] for x in recs))
                self.assertEqual(r.ses.events["located"], len(located))
            self.assertEqual(r.eng.held, set())
            self.assertLess(r.g.t - t0, 4.0)
        self.assertEqual(stops[False], stops[True])                            # same moment: lost_stop_s unchanged
        self.assertAlmostEqual(stops[True], SessionLimits().lost_stop_s, delta=0.11)

    def check_refused(self, mutate, why, on=True, **kw):
        r = Rig(on=on, **kw)
        r.step(hide)                                                           # a located tick first
        rec = r.step(lambda o, off: mutate(*hide(o, off)))
        self.assertIn(rec["sent"].split(":")[0], ("character missing", "HP 0% below 30%"), why)
        self.assertEqual(r.eng.held, set(), why)
        if "located" in rec and rec["sent"].startswith("character missing"):
            self.assertTrue(rec["located"].startswith("no:"), why)
        return r, rec

    def test_refusals_release_every_key(self):
        cases = {
            "marker loss": lambda o, off: (replace(o, marker=None, marker_status=Status.NOT_FOUND), off),
            "ambiguous marker": lambda o, off: (replace(o, marker_status=Status.AMBIGUOUS), off),
            "registration dip": lambda o, off: (o, (off[0], off[1], 0.75)),
            "HP unreadable": lambda o, off: (replace(o, hp=None), off),
            "knock-back": lambda o, off: (replace(o, marker=(o.marker[0] + JX + 1, o.marker[1])), off),
            "disconnect: not in front": lambda o, off: (replace(o, foreground=False), off),
            "disconnect: minimap lost": lambda o, off: (replace(o, marker=None, marker_status=Status.SKIPPED,
                                                                minimap=None), None),
        }
        for why, m in cases.items():
            with self.subTest(why):
                r, rec = self.check_refused(m, why)
                nxt = r.step(hide)                                              # the run stays broken ...
                self.assertEqual(nxt["sent"], "character missing: paused, keys released", why)
                r.step()                                                        # ... until a recognition
                self.assertEqual(r.step(hide)["located"], "located", why)

    def test_death_stops_as_before(self):
        r, rec = self.check_refused(lambda o, off: (replace(o, hp=VitalObs(0.0)), off), "death")
        self.assertEqual(r.ses.stopped, "HP 0% below 30%")

    def test_stale_frames_pause_as_before(self):
        r = Rig()
        r.step(hide)
        rec = r.step(lambda o, off: (replace(o, t=o.t - 2.0, player=None), off))
        self.assertEqual(rec["sent"], "stale observation: paused, keys released")
        self.assertEqual(r.eng.held, set())

    def test_never_before_a_recognition(self):
        r = Rig(warm=False)
        recs = r.run(1.0, hide)
        self.assertTrue(all(x["sent"].startswith(("character missing", "character lost")) for x in recs))
        self.assertTrue(all(not x["downs"] for x in recs))

    def test_only_in_patrol_or_a_climb(self):
        r = Rig()
        r.ctl.mode = "TRAVEL"
        rec = r.step(hide)
        self.assertEqual(rec["sent"], "character missing: paused, keys released")
        self.assertEqual(rec["located"], "no: not in this state (TRAVEL)")
        r2 = Rig(cfg=SmartPatrolConfig(enabled=True, movement_only=True, located_walk=True, validate_transitions=True))
        self.assertFalse(r2.ctl.located_ready())
        self.assertEqual(r2.step(hide)["sent"], "character missing: paused, keys released")

    def test_a_fall_while_located_stops_walking(self):
        r = Rig()
        r.step(hide)
        recs = [r.step(lambda o, off, k=k: hide(replace(o, marker=(o.marker[0], o.marker[1] + 2.0 * k)), off))
                for k in range(1, 4)]
        self.assertTrue(all(x["state"] != "LOCATED" for x in recs[1:]))
        self.assertTrue(all(not (x["downs"] - WALK) for x in recs))

    def test_located_ticks_never_refine_the_calibration(self):
        r = Rig()
        n = len(r.ctl.loc.gaps)
        r.run(2.0, hide)
        self.assertEqual(len(r.ctl.loc.gaps), n)

    def test_turns_before_the_platform_end(self):
        """walking stays inside the platform: the walk turns with the patrol's margin (closed loop, 2.9 s)."""
        r = Rig()
        p = r.ctl.platform
        recs = r.run(2.9, hide)
        self.assertTrue(any(x["state"] == "LOCATED" for x in recs))
        self.assertEqual(r.g.s.platform, p)                                     # never walked off the platform

    def test_combat_session_sends_no_attack_or_potion_while_located(self):
        """HP 40 % (below the potion level 50 %, above the stop at 30 %): recognized, the potion goes out (control);
        located, nothing but walk keys - no attack, no potion."""
        farm = FarmConfig(hp_potion_key="delete", hp_potion_pct=50.0)
        cfg = SmartPatrolConfig(enabled=True, movement_only=False, located_walk=True)
        low = VitalObs(40.0)
        r = Rig(cfg=cfg, exec_cfg=ExecConfig(allow_attack=True), farm=farm)
        recs = r.run(2.5, lambda o, off: hide(replace(o, hp=low), off))
        self.assertTrue(any(x["state"] == "LOCATED" for x in recs))
        self.assertTrue(all(x["downs"] <= WALK for x in recs))
        self.assertTrue(all(x.get("action") in (None, "left", "right") for x in recs))
        r2 = Rig(cfg=cfg, exec_cfg=ExecConfig(allow_attack=True), farm=farm)
        ctrl = r2.run(1.0, lambda o, off: (replace(o, hp=low), off))
        self.assertTrue(any("delete" in x["downs"] for x in ctrl), "control: the potion is sent when recognized")


class TestClosedLoopOcclusion(unittest.TestCase):
    """the P-10 trap in the mock: inside a zone the character is hidden whenever it stands still and on 2 of 3 ticks
    while it moves (recorded swamp ground: recognized 15 / 23 ticks moving, 14 / 47 standing). The patrol phase only:
    LOCATED does not cover travel, jump or drop legs (a hidden leg pauses and stops as before - documented scope)."""

    def run_zone(self, on):
        r = Rig(on=on, seed=5)
        p, x0 = r.ctl.platform, r.g.s.x
        side = 1 if "right" in r.eng.held else -1
        zone = (min(x0, x0 + side * 6.0), max(x0, x0 + side * 6.0))
        state = {"k": 0, "x": r.g.s.x}

        def occlude(o, off):
            s = r.g.s
            moving = abs(s.x - state["x"]) > 1e-6 if s.x is not None and state["x"] is not None else False
            state["x"] = s.x; state["k"] += 1
            inside = s.platform == p and s.x is not None and zone[0] <= s.x <= zone[1]
            if inside and (not moving or state["k"] % 3):
                return hide(o, off)
            return o, off
        recs = []
        while r.g.t < 30.0 and not r.ses.stopped and r.ctl.mode == "FARM":
            recs.append(r.step(occlude))
        return r, recs, zone

    def test_trap_without_and_escape_with_located(self):
        r_off, recs_off, _ = self.run_zone(False)
        self.assertEqual(r_off.ses.stopped, "character lost")                 # stood still in the zone: the trap
        self.assertEqual(r_off.ctl.mode, "FARM")
        r_on, recs, zone = self.run_zone(True)
        self.assertIsNone(r_on.ses.stopped)
        self.assertGreater(recs[-1]["t"], recs_off[-1]["t"])                    # patrolled past the moment of the trap
        loc = [k for k, x in enumerate(recs) if x.get("located") == "located"]
        self.assertGreater(len(loc), 4)
        self.assertTrue(all(recs[k]["downs"] <= WALK for k in loc))
        crossings = sum(1 for k in loc if k + 1 < len(recs) and recs[k + 1]["player_x"] is not None)
        self.assertGreater(crossings, 1, "recognized again after located ticks")


ROOT = Path(__file__).resolve().parents[1]
STOP_A = ROOT / "data_lab/lab_batches/batch_20261203-224103/s01/session_20261203-224104"   # descent into the grass
STOP_B = ROOT / "data_lab/lab_batches/batch_20261203-212958/s01/session_20261203-212959"   # knocked onto the ground


@unittest.skipUnless(STOP_A.exists() and STOP_B.exists(), "the recorded Monkey Swamp I stops are not available")
class TestRecordedStops(unittest.TestCase):
    """open-loop session replays of both recorded P-10 stops: the recorded character never follows the replay's keys,
    so only decisions are compared (the physical effect needs a live session)."""

    def replay(self, d, on):
        import f1_replay as F
        from msbot import geometry_catalog as GC
        from msbot.observation import CaptureStatus, Observation, PlayerObs
        from msbot.smart_patrol import geograph
        rs = [r for r in map(json.loads, (d / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]
        ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["107000401"]["json"]), FarmConfig(),
                         SmartPatrolConfig(enabled=True, movement_only=False, jump_grab=True, stand_jump_grab=True,
                                           located_walk=on))
        kb, es, clk, eng = rig()
        ses = SmartPatrolSession(ctl, eng, es, None, ExecConfig(),
                                 SessionLimits(max_seconds=1e9, no_move_s=1e9, no_progress_s=1e9), clock=clk)
        vs = F.views(ctl, rs)
        out, mv, off, n = [], None, None, 0
        for k, r in enumerate(rs):
            if r.get("offset"):
                off = tuple(r["offset"][:2])         # missing rows log no offset: the minimap did not scroll here
            mv = vs.get(k, mv); clk.t = r["t"]
            p = r.get("player_x")
            o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                            player=None if p is None else PlayerObs(p, F.FEET, (int(p) - 7, 390, int(p) + 8, 405), 1.0,
                                                                    "left"),
                            player_status=Status.OK if p is not None else Status.NOT_FOUND,
                            marker=None if r.get("marker") is None else tuple(r["marker"]),
                            marker_status=Status.OK if r.get("marker") else Status.NOT_FOUND,
                            hp=VitalObs(r["hp"] if r.get("hp") is not None else 100.0))
            sr = r.get("screen_rope")
            rec = ses.tick(o, None if off is None else (off[0], off[1], r.get("reg_score") or 0.9), mv,
                           lambda leg, sr=sr: sr and sr.get("x"))
            eng.check_leases()
            rec["downs"] = {key for e, key in kb.events[n:] if e == "down"}; n = len(kb.events)
            out.append((r, rec))
            if ses.stopped:
                break
        return out

    def test_switch_off_replays_the_live_decisions(self):
        for d in (STOP_A, STOP_B):
            out = self.replay(d, False)
            self.assertEqual([r["sent"] for r, _ in out[-40:]], [x["sent"] for _, x in out[-40:]], d.name)

    def check_on(self, d, first_missing):
        live = self.replay(d, False); on = self.replay(d, True)
        self.assertEqual(live[-1][1]["sent"], "character lost")
        self.assertEqual(on[-1][1]["sent"], "character lost")
        self.assertEqual(live[-1][0]["t"], on[-1][0]["t"])                     # the stop moment is unchanged
        window = [(r, x) for r, x in on if r["t"] >= first_missing]
        self.assertTrue(all(x.get("located") == "located" for _, x in window[:-1]))
        self.assertTrue(all(x["downs"] <= WALK for _, x in window))
        self.assertTrue(any(x["state"] == "LOCATED" for _, x in window))
        return window

    def test_stop_b_patrol_walks_on(self):
        self.check_on(STOP_B, 99.68)

    def test_stop_a_arrival_by_the_marker_then_walks(self):
        w = self.check_on(STOP_A, 13.12)
        acc = [x for _, x in w if x["level_change"]]
        self.assertEqual([tuple(x["level_change"]) for x in acc], [(13, 0)])
        self.assertIs(acc[0]["verified"], True)                                # observed climbing + arrival at its x
        self.assertTrue(all("down" not in x["downs"] for _, x in w))           # the climb key was released


if __name__ == "__main__":
    unittest.main()
