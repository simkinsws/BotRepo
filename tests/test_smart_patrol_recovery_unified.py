"""Unified recovery (D68/D70, user-approved plan 2026-11-30; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RECOVERY_UNIFIED_PLAN.md).

Real evidence: M3-G run 4 (first supervised product-mode run, The Forest South of Ellinia): a fall was recovered live
('displaced'), then the session froze for good on 'registration not confirmed' while standing still (23 s until F12).
Before this change three ordinary climb failures also ended a product-mode session by a latch.

Change 1: climb timeout, no progress on the rope and a wrong rope abandon the leg in product mode through the existing
mechanism (rope avoided, re-plan); a rope abandoned twice is avoided for the rest of the session (no endless retry cycle).
Strict validation (--validate) still latches. (M1b completion, 2026-12-04: the session-long avoidance is replaced by a
cooldown that doubles with each abandon since the rope's last verified climb, at most 480 s - TestNoEndlessRetry.)

Change 2: a navigation pause is not permanent. After step_after_s of pause on consecutive fresh frames with the marker
still, ONE bounded step back the way the bot came per episode (until the next genuine platform reading): on a KNOWN rope
right after an abandoned climb, the reverse of that climb; otherwise only within CARRY_S of a GENUINE platform
confirmation with the marker still on that floor, the reverse of the bot's own last walk (the spot becomes the scan's
turn point; in travel the leg is abandoned). Never on a low-confidence match alone, stale or missing observations, a
missing marker or offset, an unknown rope or direction, strict validation or start-up. Replay checks decisions only:
physical recovery needs supervised validation."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol.actions import MockActionSink  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402
from test_smart_patrol_edge_recovery import OUT, live_differences, replay  # noqa: E402
from test_smart_patrol_m1prep import CLIMBS, O1, replay_climb  # noqa: E402

MAP, SEED = "105050000", 2
PRODUCT = SmartPatrolConfig(enabled=True, jump_grab=True)
STRICT = SmartPatrolConfig(enabled=True, jump_grab=True, validate_transitions=True)
MOVE = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True)          # product, patrol / travel / climb only
RUN4 = OUT / "m3g_run4_product_session_20261130-193829"
FREEZE_T, SURE_T, SURE_X = 38.99, 38.651, 160.5    # run 4: first 'registration not confirmed' frame; last genuine reading


def run(cfg, game, seconds, hook=None):
    """tests/smart_patrol_sim.run with the controller visible to the hook (closed loop, mock game, no input)."""
    ctl = Controller(game.j, FarmConfig(), cfg); sink = MockActionSink(); out = []
    for k in range(int(seconds / S.TICK)):
        if hook:
            hook(k, game, ctl)
        o, off, mv = game.observe()

        def fine(leg, o=o, off=off):
            hit = S.entry_hit(game.screen(), o, off, leg, ctl.farm_cfg.screen_px_per_minimap_px)
            return hit.x if hit else None
        it = ctl.tick(o, off, mv, game.t, fine)
        game.apply(sink.apply(it))
        out.append((game.t, it, game.s))
    return ctl, out


def blocked_rope(game, both=True):
    """the first rope the character climbs stops moving it (both ways, or only in the leg's own direction)."""
    real, st = game.apply, {"rope": None, "dir": None}

    def apply(act):
        toks = set((act or "").split("+"))
        if game.s.rope is not None and st["rope"] in (None, game.s.rope) and toks & {"up", "down"}:
            st["rope"] = game.s.rope
            st["dir"] = st["dir"] or ("up" if "up" in toks else "down")
            if both or st["dir"] in toks:
                act = None
        real(act)
    game.apply = apply
    return st


class TestClimbFailuresAbandonInProductMode(unittest.TestCase):
    def test_stuck_on_rope(self):
        g = S.SimGame(MAP, SEED); blocked_rope(g)
        ctl, out = run(PRODUCT, g, 60)
        ab = [it for _, it, _ in out if it.recovered == "abandoned"]
        self.assertTrue(ab and "no progress while climbing - leg abandoned" in ab[0].reason, [it.reason for it in ab])
        # the climb failure itself never latches in product mode (D70); the rope here is blocked BOTH ways, so after the
        # step back Step 1's bounded probes run out: the functional stop (safe termination, not success) - the only
        # latch allowed (before Step 1: a silent pause until the watchdog)
        self.assertFalse([it.reason for _, it, _ in out if it.state == "LATCHED"
                          and not it.reason.startswith("recovery exhausted (functional stop")])
        self.assertTrue((ctl.latched or "").startswith("recovery exhausted (functional stop"), ctl.latched)
        self.assertEqual([it for _, it, _ in out if it.state == "RECOVER" and it.reason.startswith("probe")
                          and ("up" in (it.action or "").split("+") or "jump" in (it.action or ""))], [])
        #                                                                  (a probe never presses up or a jump)

        g = S.SimGame(MAP, SEED); blocked_rope(g)
        ctl, out = run(STRICT, g, 60)                          # strict validation: unchanged latch
        self.assertIn("no progress while climbing", ctl.latched or "")

    def test_climb_timeout(self):
        def overdue(k, g, ctl):
            if ctl.mode == "CLIMB" and not getattr(ctl, "_t_done", False):
                ctl.mode_t -= 1000.0; ctl._t_done = True
        for cfg, latched in ((PRODUCT, False), (STRICT, True)):
            ctl, out = run(cfg, S.SimGame(MAP, SEED), 40, hook=overdue)
            hit = [it for _, it, _ in out if "did not finish within" in it.reason]
            self.assertTrue(hit)
            self.assertEqual(hit[0].state, "LATCHED" if latched else "WAIT", hit[0].reason)
            if not latched:
                self.assertEqual(hit[0].recovered, "abandoned")
                self.assertFalse([it for _, it, _ in out if it.state == "LATCHED"])

    @unittest.skipUnless((O1 / "observations.jsonl").exists(), "O1 recording not available")
    def test_wrong_rope_on_real_climbs(self):
        for a, b in CLIMBS:
            out = replay_climb(a, b, False, rope_override=1)
            ab = [it for _, _, it in out if it.recovered == "abandoned"]
            self.assertTrue(ab, a)
            self.assertIn("on rope 1 instead of rope 5 - leg abandoned", ab[0].reason)
            self.assertFalse([it for _, _, it in out if it.state == "LATCHED" or it.accepted_level_change])
            # strict validation unchanged: tests/test_smart_patrol_m1prep 'an unrelated rope still latches'


class TestNoEndlessRetry(unittest.TestCase):
    def ctl(self, cfg):
        g = S.SimGame(MAP, SEED); c = Controller(g.j, FarmConfig(), cfg); c.platform = 0
        return c

    def test_repeated_abandons_double_the_cooldown_never_for_the_session(self):
        """M1b completion (F-A, 2026-12-04; replaces 240dfb3's 'abandoned twice = avoided for the rest of the session'):
        no endless retry cycle - each abandon in a row doubles the rope's cooldown - but a reachable rope is never
        unusable for the session (the mock stranded a one-exit platform for 220 s and avoided a rope it had climbed
        both ways). v016 N-c: a route that is the only link out of its platform group keeps the plain cooldown
        (tests/test_smart_patrol_sole_links.py); every rope of this map is one, so the doubling is checked here on a
        controller whose sole-link set is emptied (the rule for every other route)."""
        c = self.ctl(PRODUCT)
        c.sole_links = frozenset()
        for k, hold in ((1, 60.0), (2, 120.0), (3, 240.0), (4, 480.0), (5, 480.0), (12, 480.0)):
            c.mode, c.leg = "CLIMB", Leg(3, 10.0, "up", 0, 1, None)
            it = c._climb_failed("stuck on rope 3: no progress while climbing", 1000.0 * k)
            self.assertEqual(it.recovered, "abandoned")
            self.assertEqual(c.nav.blocked[3], 1000.0 * k + hold)
            self.assertIn(f"avoided for {hold:.0f} s", it.reason)
            self.assertNotIn("rest of the session", it.reason)

    def test_a_sole_link_keeps_the_plain_cooldown(self):
        """v016 N-c: rope 3 is the only link between its platforms here - every abandon holds it the plain 60 s."""
        c = self.ctl(PRODUCT)
        self.assertIn(("rope", 3), c.sole_links)
        for k in (1, 2, 3, 4, 5):
            c.mode, c.leg = "CLIMB", Leg(3, 10.0, "up", 0, 1, None)
            it = c._climb_failed("stuck on rope 3: no progress while climbing", 1000.0 * k)
            self.assertEqual(it.recovered, "abandoned")
            self.assertEqual(c.nav.blocked[3], 1000.0 * k + PRODUCT.rope_cooldown_s)

    def test_strict_validation_keeps_the_cooldown(self):
        c = self.ctl(STRICT)
        for k in (1, 2, 3):
            c.mode, c.leg = "TRAVEL", Leg(3, 10.0, "up", 0, 1, None)
            c._abandon("could not reach rope 3", 100.0 * k)
            self.assertEqual(c.nav.blocked[3], 100.0 * k + STRICT.rope_cooldown_s)


def frame(t, marker, player_x=514.5):
    return Observation(frame_id=int(t * 100), t=t, capture=CaptureStatus.OK, foreground=True,
                       player=PlayerObs(player_x, 450.0, (int(player_x) - 7, 390, int(player_x) + 8, 405), 1.0, "left"),
                       player_status=Status.OK, marker=marker, marker_status=Status.OK, hp=VitalObs(100.0))


def steps(out):
    return [(r, it) for r, it, _ in out if it.recovered == "step back"]


@unittest.skipUnless(RUN4.exists(), "M3-G run 4 session log not available")
class TestRunFourFreeze(unittest.TestCase):
    def test_one_bounded_step_back_where_the_live_run_froze(self):
        ctl, out = replay(RUN4, validate=False)
        # bridge, climb 14 -> 8, the fall + 'displaced', the ground scan: as live (L2: platform-8 slope frames excepted)
        self.assertEqual(live_differences(out, FREEZE_T), [])
        st = steps(out)
        self.assertEqual(len(st), 1)                                    # one step per episode
        r, it = st[0]
        self.assertGreaterEqual(r["t"], FREEZE_T + MOVE.step_after_s)   # only after a pause of step_after_s
        self.assertEqual((it.state, it.action), ("RECOVER", "left"))     # back the way it came (it walked right)
        self.assertIn("registration not confirmed", it.reason)
        self.assertLessEqual(r["t"] - SURE_T, 5.0)                       # anchored on a genuine reading <= CARRY_S old
        # M2.1: the step back is the first rung of the ONE recovery episode - its key is bounded as before, then its
        # Response settles without a key (RECOVER, 'released: settling'); on 'registration not confirmed' it can only
        # be 'unknown' (K1), and no further rung starts on that invalid sensing
        rec = [r["t"] for r, it, _ in out if it.state == "RECOVER" and it.action is not None]
        self.assertLessEqual(max(rec) - min(rec), MOVE.step_s)          # bounded
        self.assertEqual(ctl.edges.get((0, "right")), SURE_X)           # the scan turns at the last confirmed spot
        after = [it for r, it, _ in out if r["t"] > max(rec)]           # open-loop: the recorded picture never changes
        self.assertTrue(after and all(it.action is None for it in after))
        self.assertTrue(all(it.state == "PAUSED" or "released: settling" in it.reason for it in after))
        self.assertEqual(after[-1].state, "PAUSED")
        self.assertEqual(ctl.episode.cycles, 0)                         # the one repeat of walk A is pending (unknown)
        self.assertTrue(ctl.episode.retried)
        self.assertFalse([it for r, it, _ in out if r["t"] > FREEZE_T and it.accepted_level_change])

    def test_strict_validation_is_unchanged(self):
        _, out = replay(RUN4, validate=True)
        self.assertFalse([it for _, it, _ in out if it.state == "RECOVER" or it.recovered == "step back"])

    def test_no_step_without_a_recent_genuine_confirmation(self):
        def later(ctl, r):
            if r["t"] > FREEZE_T - 0.01:
                r["t"] += 6.0                                             # the last genuine reading is > CARRY_S old
        _, out = replay(RUN4, validate=False, mutate=later)
        self.assertFalse(steps(out))

    def test_no_step_once_the_marker_left_that_floor(self):
        def fell(ctl, r):
            if r["t"] > FREEZE_T - 0.01:
                r["marker"] = [r["marker"][0], r["marker"][1] + 3]
        _, out = replay(RUN4, validate=False, mutate=fell)
        self.assertFalse(steps(out))

    def test_no_step_without_consecutive_fresh_frames(self):
        def gaps(ctl, r):                                                 # every third frame: character missing
            if r["t"] > FREEZE_T - 0.01 and int(round(r["t"] * 4)) % 3 == 0:
                r["offset"] = None
        _, out = replay(RUN4, validate=False, mutate=gaps)
        self.assertFalse(steps(out))

    def test_no_step_when_the_map_registration_or_the_marker_is_lost(self):
        for lost in (None, "offset", "marker"):                           # None: the positive control
            ctl, _ = replay(RUN4, validate=False, until=FREEZE_T - 0.01)
            its = [ctl.tick(frame(t, None if lost == "marker" else (164.5, 97.5)),
                            None if lost == "offset" else (1, -53, 0.74), None, t)
                   for t in (FREEZE_T + 0.25 * k for k in range(12))]   # 3 s of fresh, still frames
            moved = [it for it in its if it.state == "RECOVER"]
            if lost is None:
                self.assertTrue(moved)
            else:
                self.assertFalse(moved, lost)
                self.assertTrue(all(it.state == "PAUSED" and it.action is None for it in its), lost)

    def test_in_travel_the_step_also_abandons_the_leg(self):
        def travel(ctl, r):
            if abs(r["t"] - FREEZE_T) < 0.01:
                q = next(iter(ctl.world.links.values()))
                ctl.mode, ctl.mode_t = "TRAVEL", r["t"]
                ctl.leg = Leg(q["i"], q["x"], "up", q["bottom_platform"], q["top_platform"], None)
        ctl, out = replay(RUN4, validate=False, mutate=travel)
        st = steps(out)
        self.assertEqual(len(st), 1)
        self.assertIn("leg abandoned", st[0][1].reason)
        self.assertEqual((ctl.mode, ctl.leg), ("FARM", None))
        self.assertTrue(ctl.nav.blocked)


O3A = OUT / "o3_runA_session_20261130-124455"              # Ant Tunnel I, jump-grab attempts at rope 5


@unittest.skipUnless(O3A.exists(), "O3 run A session log not available")
class TestNoStepWhileMoving(unittest.TestCase):
    def test_a_jump_grab_at_constant_height_is_not_standing_still(self):
        """O3 run A 17.4-17.7 s: 'between surfaces' at a constant height while x moved 95.5 -> 91.5 over the middle of
        platform 3. A first version tested the marker height only: it stepped back there and cut platform 3 in half.
        The marker must be still in BOTH axes (as the edge rule learned on the same frames)."""
        for validate in (False, True):
            ctl, out = replay(O3A, map_id="105050000", validate=validate)
            self.assertFalse([r["t"] for r, it, _ in out if it.state == "RECOVER"], validate)
            self.assertFalse([k for k in ctl.edges if k[0] == 3], validate)


class TestRopeStepAfterAnAbandonedClimb(unittest.TestCase):
    def go(self, both):
        """closed loop WITH the executor and the real InputEngine on a fake keyboard (tests/test_smart_patrol_stage2)."""
        g = S.SimGame(MAP, SEED); blocked_rope(g, both=both)
        _, ctl, ses, _, _, recs = T.run_keys(MAP, SEED, 60, MOVE, game=g,
                                            limits=SessionLimits(max_seconds=1e9, max_climb_attempts=None))
        return ctl, ses, recs

    def test_climbs_back_and_navigation_continues(self):
        ctl, ses, recs = self.go(both=False)                              # the rope blocks only the leg's direction
        # climb abandons only: since T2 a planned walk-off may also be tried later in this run, and this base mock (no
        # fall physics: platform ends are walls) ends it as an abandoned attempt - correct, but not this test's subject
        climbs = sum(1 for r in recs if r.get("recovered") == "abandoned"
                     and not (r.get("reason") or "").startswith(("walk-off", "drop")))
        self.assertEqual((climbs, ses.events["step back"]), (1, 1))
        k = next(i for i, r in enumerate(recs) if r.get("recovered") == "step back")
        self.assertIn("climbing back down", recs[k]["reason"]); self.assertEqual(recs[k]["held"], ["down"])
        back = next(i for i in range(k, len(recs)) if recs[i]["game_rope"] is None)
        self.assertLessEqual(recs[back]["t"] - recs[k]["t"], 1.0)
        nxt = next(i for i in range(back, len(recs)) if recs[i]["state"] in ("TRAVEL", "CLIMB"))
        self.assertFalse([r for r in recs[k:nxt] if r["level_change"]])   # nothing accepted from the step
        self.assertFalse([r for r in recs if r["state"] == "LATCHED"]); self.assertIsNone(ses.early)

    def test_stuck_both_ways_one_bounded_step_then_bounded_probes_then_a_functional_stop(self):
        # before Step 1 (2026-12-03) the bot then paused here for good; now bounded probes, then a FUNCTIONAL stop
        ctl, ses, recs = self.go(both=True)
        self.assertEqual(ses.events["step back"], 1)
        step = [r["t"] for r in recs if r.get("recovered") == "step back" or (r["state"] == "RECOVER" and r["held"]
                and "step back" in (r.get("reason") or ""))]           # (M2.1: then its Response settles, no key)
        self.assertLessEqual(max(step) - min(step), MOVE.climb_no_move_s + 0.11)
        # M2.1: ONE episode, ONE budget - the climb back is cycle 1, the probes run cycles 2 and 3 (before: a fresh
        # budget of 3 probe cycles after the step back)
        self.assertEqual(ses.events["probe"], 3 * (MOVE.probe_cycles - 1))
        self.assertFalse([r for r in recs if r["state"] == "RECOVER" and set(r["held"]) - {"left", "right", "down"}])
        stop = [r for r in recs if r["state"] == "LATCHED"]
        self.assertTrue(stop and stop[0]["reason"].startswith("recovery exhausted (functional stop"), stop[:1])
        self.assertFalse([r for r in recs if r["t"] > stop[0]["t"] and r["held"]])

    def test_never_a_blind_climb_up(self):
        """the step back never climbs on an unknown rope or direction; since Step 1 the probe may then press 'down',
        held only while the character moves down - never 'up' (review 2026-12-03: name kept precise)."""
        for forget in ("direction", "stale"):
            def hook(k, g, ctl, forget=forget):
                if ctl.abandoned is not None and ctl.mode == "FARM":
                    if forget == "direction":
                        ctl.abandoned = None                              # which way it came is unknown
                    elif ctl.abandoned_t is not None and ctl.abandoned_t > g.t - 1.0:   # (M2.1 review F1: a rung
                        ctl.abandoned_t -= 10.0                           # consumes it) the abandon is older than CARRY_S
            g = S.SimGame(MAP, SEED); blocked_rope(g, both=False)
            ctl, out = run(MOVE, g, 40, hook=hook)
            self.assertTrue([it for _, it, _ in out if it.recovered == "abandoned"], forget)
            self.assertFalse([it for _, it, _ in out if it.recovered == "step back"], forget)
            # Step 1 (2026-12-03): no longer paused for good on the rope - the probe tries walking, then 'down' held
            # only while the character moves down; never 'up' on a rope the bot is not routed to
            # (M1: None = a rung's Response settling with every key released)
            on_rope = [it for _, it, s in out if it.state == "RECOVER" and s.rope is not None]
            self.assertTrue(on_rope and all(it.action in ("left", "right", "down", None) for it in on_rope), forget)
            self.assertTrue([it for _, it, _ in out if it.state == "RECOVER" and it.action == "down"], forget)
            #   (the mock leaves the rope on the 'down' tick itself, so that tick is not in on_rope)
            self.assertIsNone(out[-1][2].rope, forget)                     # it climbed down off the rope


if __name__ == "__main__":
    unittest.main()
