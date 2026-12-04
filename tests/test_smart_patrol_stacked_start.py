"""Stacked ropes at the START of a leg (2026-11-30): the M1 ambiguity rule, applied to both junctions of the leg.

Real evidence:
  - M2-V run 1 (supervised, Ant Tunnel I): the rope-5 descent started cleanly (down at +0 px), then the first frame on
    the rope read ladder 3, which is stacked ABOVE rope 5 and meets it at platform 4 = the leg's start. The marker
    is level with both; the uncorrected coarse x was 1.1 px from ladder 3 and 1.4 px from rope 5. -> validation
    latch "on rope 3 instead of rope 5" after 7.4 s.
  - O1 (manual, read-only): ALL 4 recorded rope-5 descents 4 -> 3 read rope 3 for their first 1-2 frames on the rope.
Rule (unchanged principle, M1): a rope that meets the leg's rope at the leg's end OR start platform, within ROPE_X, is
ambiguous - not progress, not arrival, not a latch; the climb key is kept (bounded by the climb timeout). Acceptance
still needs observed climbing on the leg's rope and the confirmed platform (D67). Any other rope still latches."""
import json
import unittest
from pathlib import Path
from unittest import mock

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Loc
from msbot.smart_patrol.navigator import Leg

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
M2V = OUT / "m2v_run1_session_20261130-151324"
O1 = OUT / "movement_105050000_20261130_105044"
DESCENTS = ((380, 392), (416, 428), (448, 460), (479, 490))   # the four recorded rope-5 descents, platform 4 -> 3
AT1 = "105050000"


def controller(validate):
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[AT1]["json"])
    return Controller(geo, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                          validate_transitions=validate))


def obs(k, t, px, mk):
    return Observation(frame_id=k, t=t, capture=CaptureStatus.OK, foreground=True,
                       player=PlayerObs(px, 450.0, (int(px) - 7, 390, int(px) + 8, 405), 1.0, "left"),
                       player_status=Status.OK, marker=tuple(mk), marker_status=Status.OK, hp=VitalObs(100.0))


def replay_m2v(validate):
    """the real session through the REAL localizer, from the rope-5 leg's start to the logged latch (7.40 s)."""
    rows = [r for r in map(json.loads, (M2V / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]
    ctl = controller(validate); r5 = ctl.world.links[5]
    ctl.platform, ctl.cand = 4, (4, 3); ctl.nav.arrive(4); ctl.loc.gaps.extend([4.16] * 30)
    ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", 5.09, 0, Leg(5, r5["x"], "down", 4, 3, "down")
    out = []
    for k, r in enumerate(rows):
        if not 5.09 <= r["t"] <= 7.45:
            continue
        sr = r["screen_rope"]
        it = ctl.tick(obs(k, r["t"], r["player_x"], r["marker"]), (r["offset"][0], r["offset"][1], 0.9), None, r["t"],
                      lambda leg, _sr=sr: _sr["x"] if _sr and _sr.get("x") is not None else None)
        out.append((r, it, ctl.last_loc))
    return out


def replay_o1_descent(a, b, validate, rope_override=None):
    """a recorded manual descent, the logged localization of every frame (as tests/test_smart_patrol_m1prep)."""
    rows = {r["frame"]: r for r in map(json.loads, (O1 / "observations.jsonl").read_text(encoding="utf8").splitlines())}
    ctl = controller(validate); r5 = ctl.world.links[5]
    ctl.platform, ctl.cand = 4, (4, 3); ctl.nav.arrive(4); ctl.loc.gaps.extend([4.6] * 30)
    out = []
    for f in range(a, b + 1):
        r = rows[f]
        if f == a:
            ctl.mode, ctl.mode_t, ctl.leg = "CLIMB", r["elapsed"], Leg(5, r5["x"], "down", 4, 3, "down")
        rope = rope_override if (rope_override and r["status"] == "ROPE" and r.get("rope") == 3) else r.get("rope")
        off = tuple(r["registration"][:2])
        loc = Loc(r["status"], platform=r.get("platform"), x=r.get("loc_x"), rope=rope, y=r.get("loc_y"),
                  verified_link=True if r["status"] == "ROPE" else None, reason=r.get("reason") or "", offset=off,
                  height=r.get("height"))
        ctl.loc.locate = lambda *aa, _l=loc, **kk: _l
        it = ctl.tick(obs(f, r["elapsed"], r["player_x"], r["marker"]), (off[0], off[1], 0.9), None, r["elapsed"])
        out.append((f, r, it))
        if it.state == "LATCHED" or it.accepted_level_change:
            break
    return out


@unittest.skipUnless(M2V.exists(), "M2-V session log not available")
class TestRecordedM2VFailure(unittest.TestCase):
    """M1b (2026-12-04): live, the rope-5 press came at 6.81 s two ticks after a tap (the marker had moved at 6.70);
    M1b presses from rest. Open loop, the recording continues from its own press, so the replays of what followed keep
    that press (Controller._at_rest) - their subject is the stacked reading after it."""

    def test_every_decision_before_the_stacked_reading_is_unchanged(self):
        with mock.patch.object(Controller, "_at_rest", lambda self, now: True):
            out = replay_m2v(True)
        for r, it, _ in out[:-1]:
            self.assertEqual((it.state, it.action), (r["state"], r["action"]), r["t"])

    def test_the_press_now_waits_for_rest(self):
        diff = [(r, it) for r, it, _ in replay_m2v(True) if (it.state, it.action) != (r["state"], r["action"])]
        press = next(k for k, (r, _) in enumerate(diff) if r["state"] == "CLIMB")
        for r, it in diff[:press]:          # before it: taps sent while the character still moved are withheld
            self.assertEqual((r["state"], it.state, it.action), ("TRAVEL", "TRAVEL", None), r["t"])
            self.assertTrue(r["action"].startswith("tap_") and "settling" in it.reason, r["t"])
        r, it = diff[press]
        self.assertEqual((round(r["t"], 2), r["state"], r["action"]), (6.81, "CLIMB", "down"))
        self.assertEqual((it.state, it.action), ("TRAVEL", None))
        self.assertIn("down: standing still under rope 5 (screen +0 px)", it.reason)

    def test_the_stacked_reading_at_the_start_no_longer_latches(self):
        for validate in (True, False):
            with mock.patch.object(Controller, "_at_rest", lambda self, now: True):
                r, it, loc = replay_m2v(validate)[-1]
            self.assertEqual(r["state"], "LATCHED")                                        # what happened live
            self.assertEqual((loc.status, loc.rope), ("ROPE", 3))                        # the stacked reading
            self.assertEqual((it.state, it.action), ("CLIMB", "down"), (validate, it.reason))
            self.assertIn("ambiguous", it.reason)
            self.assertIsNone(it.accepted_level_change)                                   # never success on it


@unittest.skipUnless((O1 / "observations.jsonl").exists(), "O1 recording not available")
class TestRecordedRopeFiveDescents(unittest.TestCase):
    def test_all_four_real_descents_are_accepted_only_on_platform_3(self):
        for a, b in DESCENTS:
            for validate in (True, False):
                out = replay_o1_descent(a, b, validate)
                self.assertTrue([x for x in out if x[1]["status"] == "ROPE" and x[1].get("rope") == 3], a)  # it occurs
                self.assertFalse([x for x in out if "instead of rope" in x[2].reason], (a, validate))     # no wrong-rope latch
                f, r, it = out[-1]
                if validate and a == 479:
                    # the operator walked LEFT before the 3-frame arrival confirmation (keys down+left at f488): the
                    # confirmed position is 3.4 px from the rope, so the UNCHANGED strict arrival rule refuses it
                    self.assertIn("unverified arrival on platform 3", it.reason)
                    continue
                self.assertEqual(it.accepted_level_change, (4, 3), (a, validate, it.reason))
                self.assertEqual(r["status"], "PLATFORM")
                self.assertFalse([x for x in out if x[2].state == "LATCHED"])

    def test_an_unrelated_rope_still_latches(self):
        for a, b in DESCENTS:
            f, r, it = replay_o1_descent(a, b, True, rope_override=1)[-1]
            self.assertEqual(it.state, "LATCHED"); self.assertIn("on rope 1 instead of rope 5", it.reason)


if __name__ == "__main__":
    unittest.main()
