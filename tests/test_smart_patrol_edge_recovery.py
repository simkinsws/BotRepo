"""Bounded edge recovery (D68, 2026-11-30): a temporary platform ambiguity at the end of a scan does not freeze the session.

Real evidence (M3-G run 2, supervised, The Forest South of Ellinia): scanning the top platform (8) to its far left end,
the coarse position (uncorrected session bias about -1.35 px) fell 0.6 px beyond the platform's stored end; the
registration was valid; the character stood still; the localizer said 'between surfaces' and the bot paused with no
keys - nothing changed for ~20 s until F12. Earlier in the same walk a GENUINE registration mismatch (offset dy -54,
0.58-0.62) correctly paused.
Rule (Controller._edge_recovery): only for 'between surfaces' (registration confirmed or carried), a still map-space
height, patrol mode, and a reading on the same platform at most CARRY_S old. The end is recorded as a physical edge at
that last position (existing mechanism) and the character steps back toward it. Everything else pauses as before."""
import json
import re
import unittest
from pathlib import Path

from msbot import geometry_catalog as GC
from msbot.farm.config import FarmConfig
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import geograph
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.executor import SessionLimits
from msbot.smart_patrol.localize import CARRY_MIN_FE, CARRY_S, FLOOR_OK

OUT = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out")
RUN2 = OUT / "m3g_run2_session_20261130-162159"
RUN1 = OUT / "m3g_run1_session_20261130-161148"
O3A = OUT / "o3_runA_session_20261130-124455"            # Ant Tunnel I, jump-grab attempts at rope 5
FSOE, AT1 = "100040000", "105050000"


def rows(d):
    out = [r for r in map(json.loads, (d / "session.jsonl").read_text(encoding="utf8").splitlines())
           if "t" in r and ((r.get("offset") and r.get("marker")) or r.get("sent", "").startswith("character missing"))]
    for r in out:
        m = re.search(r"(?:floor-on-edge|score) ([0-9.]+)", r.get("reason") or "")
        carried = r.get("loc") and len(r["loc"]) > 5 and r["loc"][5] == "registration carried over"
        r["fe"] = float(m.group(1)) if m else (0.79 if carried else 0.9)          # carried frames: a dip, same offset
    # the score is logged only when the registration is NOT confirmed, and 'carried' only on PLATFORM / ROPE readings.
    # A 'not confirmed' frame at an unchanged offset with a carry-able score proves that the live localizer had no
    # genuine confirmation in the CARRY_S before it: frames at that offset in that window were carried, not confirmed
    # (run 2: the 'between surfaces' frames 23.5-25.5 s, followed by 'not confirmed' at 25.72 s).
    # Only for sessions recorded WITH the carry-over (02e8657+: the log shows carried frames); before it (run 1) a
    # 'not confirmed' frame proves nothing about the frames before it.
    live_carry = any(r.get("loc") and len(r["loc"]) > 5 and r["loc"][5] == "registration carried over" for r in out)
    for r in out if live_carry else ():
        if r.get("offset") and "registration not confirmed" in (r.get("reason") or "") and r["fe"] >= CARRY_MIN_FE:
            for q in out:
                if (q.get("offset") == r["offset"] and r["t"] - CARRY_S < q["t"] < r["t"]
                        and not re.search(r"(?:floor-on-edge|score) [0-9]", q.get("reason") or "")):
                    q["fe"] = min(q["fe"], 0.79)
    return out


def replay(d, until=None, mutate=None, map_id=FSOE, validate=True):
    ctl = Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[map_id]["json"]), FarmConfig(),
                     SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=validate))
    out = []
    for k, r in enumerate(rows(d)):
        if until is not None and r["t"] > until:
            break
        if mutate:
            mutate(ctl, r)
        if not r.get("offset"):                                   # the executor's guard: no controller tick
            ctl.interrupt_observation(keep_s=SessionLimits().stale_s); continue   # (as the executor, character missing)
        o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(r["player_x"], 450.0, (int(r["player_x"]) - 7, 390, int(r["player_x"]) + 8, 405), 1.0, "left"),
                        player_status=Status.OK, marker=tuple(r["marker"]), marker_status=Status.OK, hp=VitalObs(100.0))
        sr = r.get("screen_rope")                                 # the logged screen measurement of that frame
        it = ctl.tick(o, (r["offset"][0], r["offset"][1], r["fe"]), None, r["t"], lambda leg, sr=sr: sr and sr.get("x"))
        out.append((r, it, ctl.last_loc))
    return ctl, out


def fresh(r):
    """The planner's freshness guard uses the observation's age, which the session log does not record (one frame)."""
    return not (r.get("reason") or "").startswith("observation is")


L2_STANDING_PAUSES = ("between surfaces", "position rope", "confirming platform")


def live_differences(out, until):
    """fresh frames before `until` where the replay does not decide as live did: [(t, live, replay)].
    Excepted, and only these (L2, 2026-12-02): live PAUSED because its floor test missed a character who stood or walked
    on a platform - 'between surfaces' on a slope or bridge, a one-frame 'position rope' beside a rope, and the
    re-confirmation after it - while the replay reads PLATFORM on the platform live read (on that frame, else the last
    one before it). Any other difference counts, so the replay still has to follow the live run to the event."""
    bad, last = [], None
    for r, it, loc in out:
        if r["t"] >= until:
            break
        lv = r.get("loc") or ()
        want = lv[1] if lv and lv[0] == "PLATFORM" else last
        standing = (r["state"] == "PAUSED" and any(s in (r.get("reason") or "") for s in L2_STANDING_PAUSES)
                    and loc is not None and loc.status == "PLATFORM" and loc.platform == want)
        if fresh(r) and (it.state, it.action) != (r["state"], r["action"]) and not standing:
            bad.append((r["t"], (r["state"], r["action"]), (it.state, it.action)))
        if lv and lv[0] == "PLATFORM":
            last = lv[1]
    return bad


def edge_frames(out):
    return [(r, it) for r, it, _ in out if it.recovered == "edge"]


@unittest.skipUnless(RUN2.exists(), "M3-G run 2 session log not available")
class TestRecordedStall(unittest.TestCase):
    def test_identical_until_the_stall_then_a_bounded_step_back_and_an_edge(self):
        ctl, out = replay(RUN2)
        first_bs = next(i for i, (r, _, _) in enumerate(out) if r["t"] > 23.0 and "between surfaces" in (r.get("reason") or ""))
        # calibration, the ladder climb 14 -> 8, the scan, the genuine mismatch: as live (L2: one slope frame at 18.2 s)
        self.assertEqual(live_differences(out, out[first_bs][0]["t"]), [])
        self.assertIn("climb done: platform 14 -> 8", [it.reason for _, it, _ in out[:first_bs]])
        rec = edge_frames(out)
        self.assertTrue(rec)
        last_plat = max(r["t"] for r, _, l in out[:first_bs] if l is not None and l.status == "PLATFORM" and l.platform == 8)
        for r, it in rec:
            self.assertLessEqual(r["t"] - last_plat, CARRY_S)                 # never on stale information
            self.assertEqual((it.state, it.action, it.platform), ("SEARCH", "right", 8))   # back toward the platform
            self.assertIn("between surfaces", r["reason"])                    # live: paused here, no keys
        self.assertAlmostEqual(ctl.edges[(8, "left")], 51.5, delta=0.01)      # the scan will not go there again
        self.assertEqual(ctl._span(8, 70.0)[0], 51.5)

    def test_genuine_registration_failures_still_pause(self):
        _, out = replay(RUN2)
        mismatch = [(r, it) for r, it, _ in out if 22.4 <= r["t"] <= 23.3]     # offset dy -54, score 0.58-0.62
        expired = [(r, it) for r, it, _ in out if r["t"] >= 25.7]             # carry-over expired (same offset, 0.78)
        self.assertTrue(mismatch and expired)
        for r, it in mismatch + expired:
            self.assertIn("registration not confirmed", r["reason"])
            self.assertEqual((it.state, it.recovered), ("PAUSED", None), r["t"])

    def test_bounded_even_while_the_registration_stays_confirmed(self):
        def confirmed(ctl, r):                                                # the same frames, genuinely confirmed
            if r["t"] > 23.4:
                r["fe"] = 0.9
        _, out = replay(RUN2, mutate=confirmed)
        rec = edge_frames(out)
        self.assertTrue(rec)
        last = max(r["t"] for r, _ in rec)
        later = [it for r, it, _ in out if r["t"] > last]
        self.assertTrue(later and all(it.state == "PAUSED" and it.recovered is None for it in later))
        self.assertLessEqual(last - 22.24, CARRY_S)                           # the last reading on platform 8: 22.24 s

    def test_no_recovery_from_stale_readings(self):
        def gap(ctl, r):                                                      # no frames for 6 s, then the same picture
            if r["t"] > 23.4:
                r["t"] += 6.0; r["fe"] = 0.9                                  # registration confirmed: only age differs
        _, out = replay(RUN2, mutate=gap)
        self.assertFalse(edge_frames(out))

    def test_no_recovery_outside_patrol(self):
        def travel(ctl, r):
            if r["t"] > 23.4 and ctl.mode == "FARM":
                ctl.mode = "TRAVEL"; ctl.mode_t = r["t"]
        _, out = replay(RUN2, mutate=travel)
        self.assertFalse(edge_frames(out))

    def test_no_recovery_while_the_height_changes(self):
        def bob(ctl, r):                                                      # jumping or falling: never still
            if r["t"] > 23.4 and int(round(r["t"] * 4)) % 2:
                r["marker"] = [r["marker"][0], r["marker"][1] - 1]
        _, out = replay(RUN2, mutate=bob)
        self.assertTrue([l for r, _, l in out if r["t"] > 23.4 and l is not None and l.reason.startswith("between surfaces")])
        self.assertFalse(edge_frames(out))


@unittest.skipUnless(RUN1.exists(), "M3-G run 1 session log not available")
class TestRunOneUnchanged(unittest.TestCase):
    def test_run_one_needs_no_edge_recovery(self):
        _, out = replay(RUN1)
        self.assertFalse([it for _, it, _ in out if it.recovered == "edge"])



@unittest.skipUnless(O3A.exists(), "O3 run A session log not available")
class TestNearMiss(unittest.TestCase):
    def test_horizontal_motion_over_the_platform_is_not_an_edge(self):
        """O3 run A 17.37-17.70 s: 'between surfaces' at a constant height while the character moved 95.5 -> 91.5 over
        the middle of platform 3 (jump-grab). Once the replay leaves the live climb mode, a height-only stillness test
        recorded a false edge there; the rule needs stillness in both axes and a position beyond the platform's end."""
        for validate in (True, False):
            ctl, out = replay(O3A, map_id=AT1, validate=validate)
            self.assertTrue([l for r, _, l in out if 17.3 < r["t"] < 17.75 and l is not None and l.reason.startswith("between surfaces")])
            self.assertFalse(edge_frames(out))
            self.assertFalse([k for k in ctl.edges if k[0] == 3])


if __name__ == "__main__":
    unittest.main()
