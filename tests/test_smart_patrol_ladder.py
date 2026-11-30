"""Priority 2 (ladders): a grab at the BOTTOM of a rope / ladder reached by up alone is recognised as hanging on it.

Real failure (O2, Ant Tunnel I, 2026-11-30, supervised input sessions, validation mode):
  - runs 1 and 2, leg 'platform 4 -> ladder 3 (up) -> platform 7': up was held in the final approach and the game
    grabbed the ladder at its bottom (operator screenshot of run 1; the character's screen x then stays at the hanging
    x of run 3's successful climb). The ladder starts at floor level, so the marker y did not change and the position
    still read PLATFORM 4. The screen anchor had been learned from ONE ladder rail (the detector returns a rail, 16-19 px
    from the ladder centre): the coarse target moved out of the 1-px gate and up was released. 'right' alone does nothing
    on a ladder -> 'blocked on the way to rope 3' -> leg abandoned -> edge flip-flop -> no-movement stop.
  - run 3: the first screen reading was the rail itself ('reached' at once) and the same ladder was climbed 4 -> 7.
Fix (controller._travel_up): walking that does not move AT the leg's rope after up was held in the final approach =
hanging on it -> climb. Only for up-only entries, within ROPE_X, once per leg; acceptance rules unchanged.

The session logs are replayed through the REAL localizer (registration offset, marker, player x and the logged screen
hits as the fine measurement); every decision before the stall equals the logged one."""
import json
import unittest
from dataclasses import replace
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.navigator import Leg

O2 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
RUNS = {1: ("o2_run1_session_20261130-115223", 17.95), 2: ("o2_run2_session_20261130-115846", 18.78),
        3: ("o2_run3_session_20261130-120036", 18.39)}
HAVE = all((O2 / n / "session.jsonl").exists() for n, _ in RUNS.values())


def log(run):
    name, t0 = RUNS[run]
    rows = [r for r in map(json.loads, (O2 / name / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]
    return rows, t0


def controller(validate=True, entry="up"):
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["105050000"]["json"])
    ctl = Controller(geo, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True,
                                                          validate_transitions=validate))
    r3 = ctl.world.links[3]
    ctl.platform, ctl.cand = 4, (4, 3); ctl.nav.arrive(4); ctl.loc.gaps.extend([4.14] * 30)    # logged marker height
    return ctl, Leg(3, r3["x"], "up", 4, 7, entry)


def step(ctl, r, k, t=None):
    mk, off, px, sr = tuple(r["marker"]), tuple(r["offset"]), r["player_x"], r["screen_rope"]

    def fine(leg):
        c = px + (leg.x + off[0] - mk[0]) * 16.0                  # the detector window of entry_hit (+-24 px)
        return sr["x"] if sr and abs(sr["x"] - c) <= 24 else None
    o = Observation(frame_id=k, t=r["t"] if t is None else t, capture=CaptureStatus.OK, foreground=True,
                    player=PlayerObs(px, 450.0, (int(px) - 7, 390, int(px) + 8, 405), 1.0, "left"),
                    player_status=Status.OK, marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
    return ctl.tick(o, (off[0], off[1], 0.9), None, r["t"] if t is None else t, fine)


def replay_approach(run, validate=True, entry="up"):
    """the recorded approach of ladder 3 up to the first decision that is not TRAVEL. Returns (ctl, decisions)."""
    rows, t0 = log(run)
    ctl, leg = controller(validate, entry)
    ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", t0, 0, leg
    out = []
    for k, r in enumerate(rows):
        if r["t"] < t0:
            continue
        it = step(ctl, r, k)
        out.append((r, it))
        if it.state != "TRAVEL":
            break
    return ctl, out


def run3_climb():
    """run 3's REAL climb of the same ladder after its grab: from the first frame after 'reached' to platform 7."""
    rows, _ = log(3)
    return [r for r in rows if 19.4 <= r["t"] <= 22.0]


@unittest.skipUnless(HAVE, "O2 session logs not available")
class TestLadderBottomGrabRecorded(unittest.TestCase):
    def test_the_replay_reproduces_every_logged_decision_before_the_stall(self):
        for run in (1, 2):
            ctl, out = replay_approach(run)
            for r, it in out[:-1]:
                self.assertEqual((it.state, it.action), (r["state"], r["action"]), (run, r["t"]))
            self.assertEqual(out[-1][0]["state"], "WAIT")                            # logged: abandoned
            self.assertIn("blocked on the way to rope 3", out[-1][0]["reason"])
            self.assertIsNotNone(ctl.anchor)                                         # learned from the rail
            self.assertLess(ctl.anchor, -0.5)

    def test_the_stall_at_the_ladder_after_up_was_held_is_a_climb(self):
        for run in (1, 2):
            for validate in (True, False):
                ctl, out = replay_approach(run, validate)
                r, it = out[-1]
                self.assertEqual(it.state, "CLIMB", (run, validate, it.reason))
                self.assertEqual(it.action, "right+up")
                self.assertIn("hanging at its bottom", it.reason)
                self.assertEqual(ctl.last_loc.status, "PLATFORM")                    # still reads as standing
                self.assertIsNone(it.recovered)

    def test_hanging_then_climbing_is_accepted_only_on_platform_7(self):
        """ASSUMED continuation: the run-1 / run-2 stall followed by run 3's REAL climb of the same ladder (up held
        after the grab), times shifted. Strict validation rules apply unchanged (observed rope travel, ROPE_X)."""
        for run in (1, 2):
            for validate in (True, False):
                ctl, out = replay_approach(run, validate)
                t = out[-1][0]["t"]
                res = []
                for k, r in enumerate(run3_climb()):
                    t += 0.1
                    it = step(ctl, r, 1000 + k, t)
                    res.append((ctl.last_loc.status, it))
                    if it.accepted_level_change or it.state in ("LATCHED", "WAIT", "PAUSED", "TRAVEL"):
                        break
                status, last = res[-1]
                self.assertEqual(last.accepted_level_change, (4, 7), (run, validate, last.reason))
                self.assertEqual(status, "PLATFORM")
                self.assertTrue(all("up" in (i.action or "") for _, i in res[:-1]), res)
                self.assertTrue([s for s, _ in res if s == "ROPE"])                  # rope travel was observed

    def test_run_3_is_unchanged(self):
        rows, t0 = log(3)
        ctl, leg = controller()
        ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", t0, 0, leg
        for k, r in enumerate(rows):
            if r["t"] < t0:
                continue
            it = step(ctl, r, k)
            self.assertEqual((it.state, it.action), (r["state"], r["action"]), r["t"])
            if it.accepted_level_change:
                self.assertEqual(it.accepted_level_change, (4, 7)); break
        else:
            self.fail("run 3 was not accepted")

    def test_no_climb_follows_then_the_leg_is_abandoned_without_a_latch(self):
        """the stall was NOT a grab (e.g. an obstacle at the rope): the existing grab window, one walk-through retry,
        then the leg is abandoned - bounded, no stop."""
        ctl, out = replay_approach(1, validate=True)
        r = out[-1][0]; t = r["t"]; seen = []
        for k in range(80):
            t += 0.1
            it = step(ctl, r, 2000 + k, t)
            seen.append(it)
            if it.state == "WAIT":
                break
        self.assertEqual(seen[-1].recovered, "abandoned", [i.reason for i in seen][-3:])
        self.assertFalse([i for i in seen if i.state == "LATCHED"])
        self.assertEqual(sum(1 for i in seen if "hanging at its bottom" in i.reason), 0)   # once per leg (the first)
        self.assertLess(t - r["t"], 6.0)


@unittest.skipUnless(HAVE, "O2 session logs not available")
class TestNoHangWithoutTheEvidence(unittest.TestCase):
    def test_a_jump_rope_stall_is_still_blocked(self):
        """a jump rope starts above the floor: hanging on it reads ROPE, so a stall there is not a grab"""
        for run in (1, 2):
            ctl, out = replay_approach(run, entry="jump_up")
            self.assertNotIn("hanging", out[-1][1].reason)

    def test_without_up_held_or_away_from_the_rope_it_is_still_blocked(self):
        rows, t0 = log(1)
        r = next(x for x in rows if x["t"] >= 20.0)                                  # standing still, marker 98.5
        for shift, up_held in ((0.0, False), (3.0, True)):
            ctl, leg = controller(validate=False)
            leg = replace(leg, x=leg.x + shift)
            ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", r["t"], 0, leg
            ctl.anchor, ctl._anchor_key = -1.5 if not shift else None, (leg, 1, -5)  # |dx| 2.4 > 1: up never held
            ctl._up_leg = leg if up_held else None
            t, last = r["t"], None
            for k in range(40):
                t += 0.1
                last = step(ctl, dict(r, screen_rope=None), 3000 + k, t)
                if last.state != "TRAVEL":
                    break
            self.assertEqual(last.recovered, "abandoned", (shift, last.reason))
            self.assertIn("blocked on the way to rope 3", last.reason)


if __name__ == "__main__":
    unittest.main()
