"""Descents (2026-11-30, O3 + O4, Ant Tunnel I, real game): ladder top entry and descent alignment.

Measured:
  - O3: every ladder descent was abandoned, "no screen measurement" (ladders 1, 3, 3). The rope criteria of the top
    entry need one unbroken line; a ladder rail is broken for 1-2 rows by the rung ends and the name tag.
  - O4 (manual, read-only, operator's own presses): down grabs ladder 3 at +7.5 px from its centre, NOT at +14.5 /
    +35 px; rope 5 at -1.7 px, NOT at +7 / +24 px. A rail (16-19 px off centre) is outside the ladder's window.
  - O3 run C: the rope-5 descent tapped back and forth. The screen showed the rope 8-28 px LEFT, then the coarse estimate
    (+1.4 px registration bias) took over one marker pixel later and tapped RIGHT; 8 changes -> abandoned.
  - O3 rope 2: 7/7 descents with the first screen reading inside +-4 px (must stay unchanged).
Changes: controller._travel (a down leg keeps asking the screen inside the top-entry window once it has seen the rope).
The ladder rule rope_screen.ladder_top_hit of d93ffcc was removed again after the second-map observation (O5)."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import cv2

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol import rope_screen as RS
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.localize import Localizer
from msbot.smart_patrol.navigator import Leg

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
R2 = OUT / "movement_105050000_20261130_083611"          # labelled ladder windows below the feet
O4 = OUT / "movement_105050000_20261130_134117"          # manual down presses at the ladder-3 / rope-5 tops
MG = [OUT / "top_entry_20261129_222229_131227", OUT / "top_entry_20261129_231440_133349"]
RUN_C = OUT / "o3_runC_session_20261130-131632"
HAVE = R2.exists() and O4.exists() and RUN_C.exists()


def rows(d):
    return {r["frame"]: r for r in map(json.loads, (d / "observations.jsonl").read_text(encoding="utf8").splitlines())}


def ropes(mid):
    return {r["i"]: r for r in Localizer(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"])).g["ropes"]}


def top(img, r, rope_x):
    obs = NS(player=NS(x=r["player_x"], feet_y=r["feet_y"]), marker=tuple(r["marker"]))
    return RS.entry_hit(img, obs, tuple(r["registration"][:2]), NS(x=rope_x, direction="down"), 16.0)


def strict(img, r, rope_x):
    """the REMOVED down-only rule (before v016 N-b): one pair continuous over half of the band."""
    c = r["player_x"] + (rope_x + r["registration"][0] - r["marker"][0]) * 16.0
    a, b = r["feet_y"] + RS.TOP_ROWS[0], r["feet_y"] + RS.TOP_ROWS[1]
    n = int(min(img.shape[0], b) - max(0, a))
    return RS.detect(img, c, [(a, b)], half_window=RS.TOP_COARSE_UNCERTAINTY_MINIMAP_PX * 16.0,
                     min_run=max(RS.MIN_RUN, int(0.5 * n)))


@unittest.skipUnless(HAVE, "recorded Ant Tunnel I stills not available")
class TestLadderTopEntryOnRealStills(unittest.TestCase):
    def test_ladder_tops_give_a_rail_hint_at_most(self):
        """The art-specific ladder rule (d93ffcc) was REMOVED after O5: on a second map it paired tree-bark texture and
        lost to a neighbouring rope (0/5). v016 N-b (one climbable rule): the down entry now uses the general run, so a
        ladder top can read ONE RAIL - a hint 14.5-20 px from the centre (MEASURED on these stills), outside the down-grab
        window (O4: +7.5 yes, +14.5 no). A hint only chooses the first press; after a miss the press moves to another
        marker cell around the climb-calibrated estimate (tests/test_smart_patrol_entry_feedback.py)."""
        rr, rp = rows(R2), ropes("105050000")
        cases = [(R2, rr[f], rp[rope]["x"], t) for f, rope, t in ((116, 0, 370.5), (327, 0, 372.5), (325, 0, 372.5),
                                                                   (420, 1, 372.0))]
        r4 = rows(O4)
        cases += [(O4, r4[f], next(q for q in r4[f]["ropes"] if q["i"] == 3)["x"], r4[f]["player_x"] + o)
                  for f, o in ((27, -7.5), (48, -14.5), (61, -35.5))]
        for d, r, x, centre in cases:
            h = top(cv2.imread(str(d / r["still"])), r, x)
            self.assertTrue(h is None or 14.0 <= abs(h.x - centre) <= 22.0, (r["frame"], h))

    def test_rope_tops_are_unchanged(self):
        rr = rows(R2); rp = ropes("105050000")
        cases = [(R2, rr[f], rp[5]["x"]) for f in (439, 440, 468)]
        r4 = rows(O4)
        cases += [(O4, r4[f], next(q for q in r4[f]["ropes"] if q["i"] == 5)["x"]) for f in (117, 133, 141)]
        mg = ropes("104030001")[0]["x"]
        for d in MG:
            if d.exists():
                rm = rows(d)
                cases += [(d, rm[f], mg) for f in rm if (d / f"frame_{f:04d}.png").exists() and rm[f].get("registration")
                          and rm[f].get("marker") and rm[f].get("player_x") is not None][:40]
        self.assertGreater(len(cases), 20)
        for d, r, x in cases:
            img = cv2.imread(str(d / (r.get("still") or f"frame_{r['frame']:04d}.png")))
            s, n = strict(img, r, x), top(img, r, x)
            if s is not None:
                self.assertEqual(n.x, s.x, (d.name, r["frame"]))                    # the rope result is kept


def withheld_tap(r, it):
    """M1b: the recording tapped while the character still moved; M1b sends no key and waits for rest."""
    return (r["state"] == it.state == "TRAVEL" and (r["action"] or "").startswith("tap_") and it.action is None
            and "settling" in it.reason)


def replay(run_dir, t0, t1, leg, platform, fine_at=None):
    """a recorded session through the REAL localizer; the logged screen hits are the fine measurement. fine_at(t, asked)
    may override the measurement at frames the original code did not probe. Returns [(row, intent, asked)]."""
    rs = [r for r in map(json.loads, (run_dir / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["105050000"]["json"])
    ctl = Controller(geo, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=True))
    ctl.platform, ctl.cand = platform, (platform, 3); ctl.nav.arrive(platform); ctl.loc.gaps.extend([4.14] * 30)
    ctl.mode, ctl.mode_t, ctl.attempts, ctl.leg = "TRAVEL", t0, 0, leg
    out = []
    for k, r in enumerate(rs):
        if not t0 <= r["t"] <= t1:
            continue
        mk, off, px, sr = tuple(r["marker"]), tuple(r["offset"]), r["player_x"], r["screen_rope"]
        asked = {}

        def fine(lg, _r=r):
            asked["yes"] = True
            if fine_at is not None and fine_at(_r) is not None:
                return fine_at(_r)
            return sr["x"] if sr and sr.get("x") is not None else None
        o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(px, 450.0, (int(px) - 7, 390, int(px) + 8, 405), 1.0, "left"),
                        player_status=Status.OK, marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
        it = ctl.tick(o, (off[0], off[1], 0.9), None, r["t"], fine)
        out.append((r, it, bool(asked)))
        if it.state not in ("TRAVEL",):
            break
    return out


@unittest.skipUnless(HAVE, "O3 session logs not available")
class TestDescentAlignmentRecorded(unittest.TestCase):
    def leg5(self):
        r5 = ropes("105050000")[5]
        return Leg(5, r5["x"], "down", 4, 3, "down")

    def test_replay_matches_the_log_until_the_coarse_estimate_took_over(self):
        """M1b (2026-12-04): a tap acts only from rest. Where the recording tapped again while the character still
        moved, M1b withholds the tap (open loop: the recording moves on anyway) - never another key or direction."""
        out = replay(RUN_C, 4.97, 6.55, self.leg5(), 4)
        withheld = 0
        for r, it, _ in out:
            if (it.state, it.action) != (r["state"], r["action"]):
                self.assertTrue(withheld_tap(r, it), (r["t"], r["action"], it.action, it.reason))
                withheld += 1
        self.assertGreater(withheld, 0)
        self.assertGreater(len(out) - withheld, withheld)

    def test_after_the_screen_saw_the_rope_the_coarse_estimate_no_longer_turns_the_character(self):
        """6.62 s: logged tap_RIGHT by the coarse estimate (+1.4 px) one tick after the screen showed the rope 8 px LEFT."""
        out = replay(RUN_C, 4.97, 6.62, self.leg5(), 4)
        r, it, asked = out[-1]
        self.assertEqual((round(r["t"], 2), r["action"]), (6.62, "tap_right"))     # what happened
        self.assertTrue(asked)                                                     # now the screen is asked
        # ASSUMED measurement at 6.62 (not probed live): the rope inside +-4 px -> the descent starts here, from rest
        # (M1b: the press waits until the character stands still - the recording tapped on the tick before)
        out = replay(RUN_C, 4.97, 6.62, self.leg5(), 4, fine_at=lambda row: row["player_x"] - 2 if round(row["t"], 2) == 6.62 else None)
        self.assertEqual((out[-1][1].state, out[-1][1].action), ("TRAVEL", None))
        self.assertIn("down: standing still under rope 5 (screen -2 px)", out[-1][1].reason)
        # ASSUMED: the rope still left of the character -> at rest a tap TOWARD it (M1b), never away; while the
        # character still moves, no key ('settling')
        nine = lambda row: row["player_x"] - 9 if round(row["t"], 2) == 6.62 else None   # noqa: E731
        with mock.patch.object(Controller, "_at_rest", lambda self, now: True):
            out = replay(RUN_C, 4.97, 6.62, self.leg5(), 4, fine_at=nine)
        self.assertEqual(out[-1][1].action, "tap_left", out[-1][1].reason)
        with mock.patch.object(Controller, "_at_rest", lambda self, now: False):
            out = replay(RUN_C, 4.97, 6.62, self.leg5(), 4, fine_at=nine)
        self.assertIsNone(out[-1][1].action, out[-1][1].reason)
        self.assertIn("lining up on rope 5 by screen (-9 px): settling", out[-1][1].reason)

    def test_rope_2_descents_are_unchanged(self):
        """M1b (2026-12-04): rope 2 hangs 3.0 px from platform 6's left end. The only differences allowed are the
        platform-end bound's: a wait while the character still glides toward that end (a walk, then no room for a
        momentum tap), and a walk where the SCREEN shows the rope beyond tap_px (both sources move alike); and the
        fine phase from rest: a tap the recording sent while the character still moved is withheld, and where the
        recording pressed while moving, M1b waits until it stands still (open loop: the recording then continues
        from its own press, so the comparison ends there). No other key and no other direction is ever sent."""
        r2 = ropes("105050000")[2]
        leg = Leg(2, r2["x"], "down", 6, 7, "down")
        checked = same = waited = 0
        for name in ("o3_runB3_session_20261130-131242", "o3_runC_session_20261130-131632", "o3_runB_session_20261130-130512"):
            rs = [r for r in map(json.loads, (OUT / name / "session.jsonl").read_text(encoding="utf8").splitlines()) if "t" in r]
            starts = [r["t"] for i, r in enumerate(rs) if r["state"] == "TRAVEL" and r["leg"] and r["leg"][0] == 2
                      and r["leg"][1] == "down" and (i == 0 or rs[i - 1]["state"] != "TRAVEL")]
            for t0 in starts:
                for r, it, _ in replay(OUT / name, t0, t0 + 3.0, leg, 6):
                    if (it.state, it.action) == (r["state"], r["action"]):
                        same += 1
                        continue
                    where = (name, r["t"], it.reason)
                    if r["state"] == "CLIMB":                               # the live press, taken while moving
                        self.assertEqual((it.state, it.action), ("TRAVEL", None), where)
                        self.assertIn("down: standing still under rope 2", it.reason, where)
                        waited += 1
                        break
                    self.assertEqual((it.state, r["state"]), ("TRAVEL", "TRAVEL"), where)
                    if it.action is None:                                   # a tap withheld until rest
                        self.assertTrue(withheld_tap(r, it) or r["action"] == "left", where)
                        self.assertIn("settling", it.reason, where)
                    else:                                                   # the screen saw the rope beyond tap_px
                        self.assertEqual((r["action"], it.action), ("tap_left", "left"), where)
                        self.assertIn("by screen (-3", it.reason, where)
                checked += 1
        self.assertGreaterEqual(checked, 6)
        self.assertGreater(same, 40)
        self.assertGreater(waited, 0)


if __name__ == "__main__":
    unittest.main()
