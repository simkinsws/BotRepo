"""Registration continuity (2026-11-30): a temporary confidence dip at an unchanged, recently confirmed registration is
carried over for at most CARRY_S; genuine registration failures are not.

Real evidence:
  - M3-G run 1 (supervised, The Forest South of Ellinia): at the left end of the rope bridge the floor-on-edge score
    fell to 0.75-0.79 (FLOOR_OK 0.80) with the offset unchanged ([1, -53]); the bot paused, so the character and the
    score never changed again: 116 frames until F12.
  - O5 recording (same map, manual): 73 unconfirmed frames, ALL at the last confirmed offset, 0.765-0.80, <= 2.9 s while
    moving.
  - Genuine failures: an early recording of the same map (before the registration fix) changes the offset at 0.55-0.62;
    other maps score at most 0.79 at their own best offsets.
The rule lives in Localizer.locate(now=...); without `now` (recorders, replays) the strict rule is unchanged."""
import json
import re
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import CARRY_MIN_FE, CARRY_S, FLOOR_OK, Localizer

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
RUN1 = OUT / "m3g_run1_session_20261130-161148"
O5 = OUT / "movement_100040000_20261130_142419"
OLD = OUT / "movement_100040000_20261130_003507"           # before the registration fix: a genuine failure
FSOE = "100040000"


def geo():
    return geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[FSOE]["json"])


def session_rows():
    rows = [r for r in map(json.loads, (RUN1 / "session.jsonl").read_text(encoding="utf8").splitlines())
            if "t" in r and r.get("offset") and r.get("marker")]                # (the final E-stop row has neither)
    for r in rows:                                   # the score is logged in the reason of unconfirmed frames only
        m = re.search(r"(?:floor-on-edge|score) ([0-9.]+)", (r.get("reason") or ""))
        r["fe"] = float(m.group(1)) if m else 0.9
    return rows


def recording(d):
    return [r for r in map(json.loads, (d / "observations.jsonl").read_text(encoding="utf8").splitlines())
            if r.get("marker") and r.get("registration") and len(r["registration"]) > 2]


class TestRule(unittest.TestCase):
    def setUp(self):
        self.L = Localizer(geo()); self.L.gaps.extend([4.65] * 60)
        self.mk = (83.5, 86.5)                                       # run 1 start, platform 14

    def test_dip_at_the_confirmed_offset_is_carried_but_not_forever(self):
        self.assertEqual(self.L.locate(self.mk, (1, -53, 0.85), prefer=14, now=0.0).status, "PLATFORM")
        dip = self.L.locate(self.mk, (1, -53, 0.78), prefer=14, now=CARRY_S - 0.1)
        self.assertEqual((dip.status, dip.reason), ("PLATFORM", "registration carried over"))
        late = self.L.locate(self.mk, (1, -53, 0.78), prefer=14, now=CARRY_S + 0.1)
        self.assertEqual(late.status, "UNCERTAIN")                          # never indefinitely

    def test_genuine_failures_are_not_carried(self):
        self.L.locate(self.mk, (1, -53, 0.85), prefer=14, now=0.0)
        self.assertEqual(self.L.locate(self.mk, (2, -53, 0.79), prefer=14, now=1.0).status, "UNCERTAIN")    # moved
        self.assertEqual(self.L.locate(self.mk, (1, -53, CARRY_MIN_FE - 0.01), prefer=14, now=1.0).status, "UNCERTAIN")

    def test_without_a_timestamp_the_strict_rule_is_unchanged(self):
        self.L.locate(self.mk, (1, -53, 0.85), prefer=14)
        self.assertEqual(self.L.locate(self.mk, (1, -53, 0.79), prefer=14).status, "UNCERTAIN")

    def test_carried_frames_do_not_refine_the_height(self):
        self.L.locate(self.mk, (1, -53, 0.85), prefer=14, now=0.0)
        n = len(self.L.gaps)
        self.L.locate(self.mk, (1, -53, 0.78), prefer=14, now=1.0)
        self.assertEqual(len(self.L.gaps), n)


@unittest.skipUnless(RUN1.exists(), "M3-G run 1 session log not available")
class TestRecordedStall(unittest.TestCase):
    def test_the_stall_frames_continue_on_platform_14_for_a_bounded_time(self):
        rows = session_rows()
        ctl = Controller(geo(), FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True))
        out = []
        for k, r in enumerate(rows):
            o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                            player=PlayerObs(r["player_x"], 450.0, (int(r["player_x"]) - 7, 390, int(r["player_x"]) + 8, 405), 1.0, "left"),
                            player_status=Status.OK, marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))
            it = ctl.tick(o, (r["offset"][0], r["offset"][1], r["fe"]), None, r["t"], None)
            out.append((r, it, ctl.last_loc))
        first_dip = next(i for i, (r, _, _) in enumerate(out) if r["fe"] < FLOOR_OK and r["t"] > 3.0)
        for r, it, _ in out[:first_dip]:                                     # identical until the first dip
            self.assertEqual((it.state, it.action), (r["state"], r["action"]), r["t"])
        last_ok = max(r["t"] for r, _, _ in out[:first_dip] if r["fe"] >= FLOOR_OK)
        carried = [(r, it, l) for r, it, l in out[first_dip:] if r["t"] - last_ok <= CARRY_S]
        self.assertTrue(carried)
        for r, it, loc in carried:                                            # live: PAUSED from the first dip
            self.assertEqual((loc.status, loc.platform), ("PLATFORM", 14), r["t"])
            self.assertNotEqual(it.state, "PAUSED", r["t"])
        after = [(r, it, l) for r, it, l in out if r["t"] - last_ok > CARRY_S + 0.2]
        self.assertTrue(after and all(l.status == "UNCERTAIN" for _, _, l in after))   # bounded: the frames stayed static


@unittest.skipUnless(O5.exists() and OLD.exists(), "recordings not available")
class TestRecordedDipsAndFailures(unittest.TestCase):
    def relocalize(self, d):
        L = Localizer(geo()); prefer = None; res = []
        for r in recording(d):
            reg = r["registration"]
            loc = L.locate(tuple(r["marker"]), (reg[0], reg[1], reg[2]), prefer=prefer, now=r["elapsed"])
            if loc.status == "PLATFORM":
                prefer = loc.platform
            res.append((r, loc))
        return res

    def test_o5_moving_dips_are_carried_and_confirmed_frames_are_unchanged(self):
        res = self.relocalize(O5)
        dips = [(r, l) for r, l in res if r["registration"][2] < FLOOR_OK]
        carried = [(r, l) for r, l in dips if l.reason == "registration carried over"]
        self.assertGreaterEqual(len(carried), 60, len(carried))              # of 73; the rest: the recorder paused
        for r, l in res:
            if r["registration"][2] >= FLOOR_OK:
                self.assertEqual(l.status, r["status"], r["frame"])           # confirmed frames as recorded

    def test_the_genuine_failure_recording_is_never_carried(self):
        res = self.relocalize(OLD)
        self.assertFalse([l for _, l in res if l.reason == "registration carried over"])


if __name__ == "__main__":
    unittest.main()
