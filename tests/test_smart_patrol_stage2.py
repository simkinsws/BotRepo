"""Smart Patrol stage 2 PREPARATION (offline, mocked input): the real InputEngine + watchdog leases + latched E-stop
with a FAKE keyboard, the Executor, the session guards, rope accessibility (jump-grab) and the closed loop in the
mock game. No real key is ever sent: FakeKeyboard records events only."""
import shutil
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.farm.input import EmergencyStop, InputEngine  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, Executor, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.navigator import Navigator  # noqa: E402

MAPS = ["104030001", "104040001", "104040000", "105050000", "101040001", "100040000", "101010102", "105050300"]


class FakeKeyboard:
    def __init__(self):
        self.events = []; self.down_keys = set()

    def down(self, key):
        self.events.append(("down", key)); self.down_keys.add(key)

    def up(self, key):
        self.events.append(("up", key)); self.down_keys.discard(key)


class FastEStop(EmergencyStop):
    def wait(self, seconds):                       # pulses do not sleep in tests (the E-stop still interrupts)
        return self.latched


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def rig(fg=True):
    kb, es, clk = FakeKeyboard(), FastEStop(), Clock()
    eng = InputEngine(kb, (lambda: fg) if not callable(fg) else fg, es, clock=clk)
    return kb, es, clk, eng


def run_keys(mid, seed, seconds, cfg=None, exec_cfg=ExecConfig(), limits=SessionLimits(max_seconds=1e9), game=None,
             hook=None, fg=True, use_fine=True):
    """closed loop: mock game -> controller -> executor -> real InputEngine(FakeKeyboard) -> keys -> mock game."""
    g = game or S.SimGame(mid, seed)
    kb, es, clk, eng = rig(fg)
    ctl = Controller(g.j, FarmConfig(), cfg or SmartPatrolConfig(enabled=True))
    tmp = Path(tempfile.mkdtemp())
    ses = SmartPatrolSession(ctl, eng, es, tmp, exec_cfg, limits, clock=clk)
    recs, n_ev = [], 0
    for k in range(int(seconds / S.TICK)):
        clk.t = g.t
        if hook:
            hook(k, g, es)
        o, off, mv = g.observe()
        rec = ses.tick(o, off, mv, image=g.screen() if use_fine else None)
        rec.update(game_platform=g.s.platform, game_rope=g.s.rope)
        recs.append(rec)
        eng.check_leases()                                             # the watchdog pass
        new = kb.events[n_ev:]; n_ev = len(kb.events)
        pulsed = {k_ for e, k_ in new if e == "down"}
        held = kb.down_keys
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if exec_cfg.key_jump in pulsed else [])
        act = ("+".join(toks) if len(toks) > 1 and toks != ["up", "jump"] else       # concurrent keys (D65)
               "jump_up" if toks == ["up", "jump"] else
               next((a for a, key in (("left", "left"), ("right", "right"), ("up", "up"), ("down", "down")) if key in held), None)
               or next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
               or ("attack" if exec_cfg.key_attack in pulsed else None))
        g.apply(act)
    ses.early = ses.stopped                                            # stopped BEFORE the end of the run?
    ses.stop(); shutil.rmtree(tmp, True)
    return g, ctl, ses, kb, eng, recs


class TestExecutor(unittest.TestCase):
    def ex(self, **kw):
        kb, es, clk, eng = rig(**kw); return kb, es, clk, eng, Executor(eng, ExecConfig(), clk)

    def test_intent_to_keys(self):
        kb, es, clk, eng, ex = self.ex()
        ex.apply(Intent("APPROACH", "left")); self.assertEqual(eng.held, {"left"})
        ex.apply(Intent("TRAVEL", "right")); self.assertEqual(eng.held, {"right"})        # other key released first
        ex.apply(Intent("CLIMB", "up")); self.assertEqual(eng.held, {"up"})
        ex.apply(Intent("TRAVEL", "tap_left")); self.assertEqual(eng.held, set())
        self.assertIn(("down", "left"), kb.events); self.assertEqual(kb.events[-1], ("up", "left"))
        ex.apply(Intent("PAUSED")); self.assertEqual(eng.held, set())

    def test_jump_grab_holds_up_and_rate_limits_the_jump(self):
        kb, es, clk, eng, ex = self.ex()
        ex.apply(Intent("CLIMB", "jump_up")); ex.apply(Intent("CLIMB", "jump_up"))
        self.assertEqual([e for e in kb.events if e[1] == "alt"], [("down", "alt"), ("up", "alt")])   # one jump
        self.assertEqual(eng.held, {"up"})
        clk.t = 1.0; ex.apply(Intent("CLIMB", "jump_up"))
        self.assertEqual(sum(1 for e in kb.events if e == ("down", "alt")), 2)

    def test_attack_is_suppressed_unless_authorised(self):
        kb, es, clk, eng, ex = self.ex()
        self.assertIn("suppressed", ex.apply(Intent("ATTACK", "attack")))
        self.assertNotIn(("down", "ctrl"), kb.events)
        ex2 = Executor(eng, ExecConfig(allow_attack=True), clk); ex2.apply(Intent("ATTACK", "attack"))
        self.assertIn(("down", "ctrl"), kb.events)

    def test_nothing_is_sent_when_the_game_is_not_in_front(self):
        kb, es, clk, eng, ex = self.ex(fg=False)
        for a in ("left", "up", "tap_right", "jump_up"):
            ex.apply(Intent("TRAVEL", a))
        self.assertFalse([e for e in kb.events if e[0] == "down"])

    def test_emergency_stop_releases_and_blocks(self):
        kb, es, clk, eng, ex = self.ex()
        ex.apply(Intent("APPROACH", "right")); es.trigger("test")
        self.assertEqual(eng.held, set())
        ex.apply(Intent("APPROACH", "right")); ex.apply(Intent("CLIMB", "jump_up"))
        self.assertEqual(sum(1 for e in kb.events if e[0] == "down"), 1)

    def test_leases_expire_without_new_decisions(self):
        kb, es, clk, eng, ex = self.ex()
        ex.apply(Intent("APPROACH", "left")); clk.t = 0.6; eng.check_leases()
        self.assertEqual(eng.held, set())


class TestRopeAccess(unittest.TestCase):
    def test_access_rules_on_mushroom_garden(self):
        w = Controller(S.geojson("104030001"), FarmConfig(), SmartPatrolConfig(enabled=True)).world
        off, on = Navigator(w), Navigator(w, jump_grab=True)
        for r in (0, 4):                                                # bottoms 2.6 / 4.6 px above the ground
            self.assertEqual(off.entry(r, "down"), "down"); self.assertIsNone(off.entry(r, "up"))
            self.assertEqual(on.entry(r, "up"), "jump_up")

    def test_without_jump_grab_only_downward_legs_are_used(self):
        for m in MAPS[:4]:
            g, ctl, sink, out, _ = S.run(m, 1, 200, cfg=SmartPatrolConfig(enabled=True))      # jump-grab OFF
            for i in out:
                if i.leg is not None and i.leg.direction == "up":
                    self.assertEqual(i.leg.entry, "up", m)               # never a rope that needs a jump
            self.assertEqual(g.jumps, 0); self.assertIsNone(ctl.latched, m)

    def test_jump_grab_reaches_the_top_in_the_mock(self):
        g, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 240, SmartPatrolConfig(enabled=True, jump_grab=True,
                                                                                         movement_only=True))
        ups = [r for r in recs if r["level_change"] and r["state"] == "WAIT"]
        self.assertGreaterEqual(g.grabs["jump_up"], 1); self.assertGreaterEqual(len(ups), 2)
        self.assertIsNone(ses.early)

    def test_failed_jump_grab_is_a_safe_stop_not_a_movement_pass(self):
        g = S.SimGame("104030001", 1, jump_truth=1.5)                   # the jump does not reach in this mock
        g2, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 240, SmartPatrolConfig(enabled=True, jump_grab=True,
                                                                                         movement_only=True, recovery=False), game=g)
        latched = [r for r in recs if r["state"] == "LATCHED"]
        self.assertGreater(g.jumps, 0)
        self.assertEqual(g.grabs["jump_up"], 0)
        self.assertIn("did not get onto rope", ses.early)
        self.assertTrue(latched)
        self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]])


class TestSessionGuards(unittest.TestCase):
    def guard(self, hook, seconds=30, **lim):
        return run_keys("104040001", 1, seconds, SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True),
                        limits=SessionLimits(**lim) if lim else SessionLimits(max_seconds=1e9), hook=hook)

    def test_emergency_stop_mid_walk(self):
        at = {}

        def hook(k, g, es):
            if k == 150:
                at["held"] = set(hook.eng.held) if hasattr(hook, "eng") else None
                es.trigger("F12 test"); at["n"] = len(hook.kb.events)
        import tests.test_smart_patrol_stage2 as me
        orig = me.rig

        def spy(fg=True):
            kb, es, clk, eng = orig(fg); hook.kb, hook.eng = kb, eng; return kb, es, clk, eng
        me.rig = spy
        try:
            g, ctl, ses, kb, eng, recs = self.guard(hook)
        finally:
            me.rig = orig
        self.assertIn("emergency stop", ses.early); self.assertEqual(eng.held, set())
        after = kb.events[at["n"]:]
        self.assertFalse([e for e in after if e[0] == "down"])                    # nothing pressed after F12
        self.assertEqual(kb.down_keys, set())

    def test_character_lost_stops(self):
        def hook(k, g, es):
            if k >= 100:
                g.observe = (lambda o=g.observe: (lambda r: (replace(r[0], player=None), r[1], r[2]))(o()))
        g, ctl, ses, kb, eng, recs = self.guard(hook, seconds=20)
        self.assertEqual(ses.early, "character lost"); self.assertEqual(eng.held, set())

    def test_climb_attempt_limit(self):
        g, ctl, ses, kb, eng, recs = self.guard(None, seconds=300, max_seconds=1e9, max_climb_attempts=2)
        self.assertIn("climb attempt limit", ses.early); self.assertEqual(eng.held, set())

    def test_session_time_limit(self):
        g, ctl, ses, kb, eng, recs = self.guard(None, seconds=20, max_seconds=5.0)
        self.assertIn("time limit", ses.early); self.assertEqual(eng.held, set())

    def test_uncertain_observations_release_at_once(self):
        def hook(k, g, es):
            if k == 0:
                orig = g.observe
                def obs():
                    o, off, mv = orig()
                    return (replace(o, marker=None) if int(g.t * 10) % 10 == 3 else o), off, mv
                g.observe = obs
        g, ctl, ses, kb, eng, recs = self.guard(hook, seconds=60)
        paused = [r for r in recs if r["state"] == "PAUSED"]
        self.assertTrue(paused); self.assertFalse([r for r in paused if r["held"]])
        self.assertIsNone(ses.early)

    def test_exceptions_fail_closed(self):
        def hook(k, g, es):
            if k == 120:
                ctl_tick = None
                raise_once = {"n": 0}
                def boom(*a):
                    raise RuntimeError("boom")
                hook.ses.ctl.tick = boom
        g = S.SimGame("104040001", 1)
        kb, es, clk, eng = rig(); ctl = Controller(g.j, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
        ses = SmartPatrolSession(ctl, eng, es, None, ExecConfig(), SessionLimits(max_seconds=1e9, no_move_s=1e9), clock=clk)
        for k in range(200):
            clk.t = g.t
            if k == 120:
                ctl.tick = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
            o, off, mv = g.observe(); ses.tick(o, off, mv); g.apply(None)
        self.assertIn("error", ses.stopped); self.assertEqual(eng.held, set())

    def test_stop_cleans_up(self):
        g, ctl, ses, kb, eng, recs = self.guard(None, seconds=10)
        self.assertEqual(eng.held, set()); self.assertTrue(ses.log is None or ses.log.closed)
        self.assertFalse([t for t in threading.enumerate() if t.name == "input-watchdog"])


class TestPhysicalEdges(unittest.TestCase):
    """live 2c finding: the game stopped the character before the geometry's right end of the MG ground."""

    def test_turns_at_a_physical_edge_and_keeps_patrolling(self):
        g = S.SimGame("104030001", 1, start=(0, 80.0), walls={(0, "right"): 140.0})
        g2, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 120, SmartPatrolConfig(enabled=True, movement_only=True),
                                                 game=g)
        self.assertIsNone(ses.early); self.assertEqual(g.violations, [])
        self.assertAlmostEqual(ctl.edges.get((0, "right")), 140.0, delta=0.5)
        edge_t = next(r["t"] for r in recs if r["reason"] and r["reason"].startswith("physical edge"))
        after = [r for r in recs if r["t"] > edge_t + 1 and r["state"] == "SEARCH"]
        self.assertTrue(any(r["action"] == "left" for r in after))                 # it turned around
        self.assertTrue(all(r["marker"] is None or r["marker"][0] <= 140.0 + 2 + 0.6 for r in recs))   # offset dx 2

    def test_backstop_stops_a_walk_that_never_moves(self):
        g = S.SimGame("104030001", 1, start=(0, 80.0), walls={(0, "right"): 140.0})
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, edge_stuck_s=1e9)        # edge detection disabled
        g2, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 120, cfg, game=g)
        self.assertIn("no movement", ses.early); self.assertEqual(eng.held, set())

    def test_session_log_records_marker_and_localisation(self):
        g, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 10, SmartPatrolConfig(enabled=True, movement_only=True))
        r = recs[-1]
        self.assertIsNotNone(r["marker"]); self.assertEqual(r["loc"][0], "PLATFORM")


class TestRopeAlignmentLive2c(unittest.TestCase):
    """live 2c finding: marker in whole pixels + a knock-back on the first attempt -> endless left / right taps."""

    def test_knock_back_then_retry_with_a_pixel_marker(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True)
        state = {"pushed": False}

        def hook(k, g_, es):
            if not state["pushed"] and g_.s.platform == 1 and abs(g_.s.x - 17.9) <= 0.6 and k > 50:
                g_.s = S.State(platform=1, x=g_.s.x + 1.2); state["pushed"] = True        # monster knock-back
        g2, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 150, SmartPatrolConfig(enabled=True, movement_only=True),
                                                 game=g, hook=hook)
        self.assertTrue(state["pushed"])
        self.assertTrue([r for r in recs if r["level_change"] and tuple(r["level_change"]) == (1, 0)], "never got down after the knock-back")
        self.assertIsNone(ses.early)

    def test_fine_screen_alignment_grabs_first_time(self):
        """the marker shows whole pixels; the screen rope position lines the character up (no blind tries)."""
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15)
        _, _, ses, _, _, recs = run_keys("104030001", 1, 150, cfg, game=g, limits=SessionLimits())
        arrivals = [r for r in recs if r["level_change"]]
        self.assertEqual([(r["level_change"], r["game_platform"]) for r in arrivals], [((1, 0), 0)])
        self.assertEqual({r["game_rope"] for r in recs if r["game_rope"] is not None}, {0})
        self.assertTrue(any(r["screen_rope"] and r["screen_rope"]["x"] is not None for r in recs))
        self.assertEqual(ses.attempts, 1)
        self.assertFalse([r for r in recs if r["recovered"]], "needed recovery although the rope was visible")
        self.assertIsNone(ses.early)

    def test_rope_hidden_on_screen_falls_back_and_recovers_without_stopping(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15, rope_visible=0.0)
        cfg = SmartPatrolConfig(enabled=True, movement_only=True)
        _, _, ses, _, _, recs = run_keys("104030001", 1, 200, cfg, game=g, limits=SessionLimits())
        measurements = [r["screen_rope"] for r in recs if r["screen_rope"]]
        self.assertTrue(measurements)
        self.assertTrue(all(m["x"] is None for m in measurements))
        # the failed grab is recovered on platform 1: retried closer (2026-11-30, one bounded retry) or abandoned
        self.assertTrue(any(r["game_platform"] == 1 and (r["recovered"] == "abandoned" or "lining up again" in (r["reason"] or ""))
                            for r in recs))
        arrivals = [r for r in recs if r["level_change"]]
        self.assertEqual([(r["level_change"], r["game_platform"]) for r in arrivals], [((1, 0), 0)])
        self.assertIsNone(ses.early)                                       # a failed grab is not fatal
        self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]])

    def test_validation_abandons_an_occluded_entrance_on_the_original_platform(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15, rope_visible=0.0)
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        _, _, ses, _, _, rows = run_keys("104030001", 1, 150, cfg, game=g, limits=SessionLimits())
        misses = [r for r in rows if r["screen_rope"]]
        self.assertTrue(misses)
        for r in misses:
            self.assertIsNone(r["screen_rope"]["x"])
        # M1b (2026-12-04): the screen is asked on every lining-up tick (before: only within 1 minimap px of the
        # rope); validation still abandons where the press would come - no screen measurement, no key held
        abandons = [r for r in rows if r["recovered"] == "abandoned"]
        self.assertTrue(abandons)
        for r in abandons:
            self.assertEqual(r["held"], [])
            self.assertIn("no screen measurement", r["reason"])
        self.assertTrue(all(r["game_platform"] == 1 and r["level_change"] is None for r in rows))
        self.assertFalse(any(r["state"] == "CLIMB" for r in rows))
        self.assertIsNone(ses.early)

    def test_oscillation_backstop(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, refuse_climb=True)
        cfg = SmartPatrolConfig(enabled=True, movement_only=True)
        g2, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 200, cfg, game=g, use_fine=False,
                                                 limits=SessionLimits(max_seconds=150))
        flips = 0; last = None
        for r in recs:
            if r["action"] in ("tap_left", "tap_right"):
                flips += last is not None and r["action"] != last; last = r["action"]
        self.assertLess(flips, 60)                                             # bounded: no endless dance
        self.assertTrue([r for r in recs if r["recovered"] == "abandoned"])     # failed operations are abandoned
        self.assertEqual(eng.held, set())


class TestRecoveryCategories(unittest.TestCase):
    """temporary perception failure -> pause + resume; failed local operation -> abandon the leg, keep patrolling;
    unexpected KNOWN position -> re-plan; genuine failure -> safety stop (unchanged)."""

    def test_displaced_to_another_known_platform_replans(self):
        def push(k, g, es):
            if k == 150:
                p = [q for q in g.region if q != g.s.platform][0]; a, b = g.w.spans[p][0]
                g.s = S.State(platform=p, x=(a + b) / 2)                    # knocked / fallen onto another platform
        g, ctl, ses, kb, eng, recs = run_keys("104040001", 1, 60, SmartPatrolConfig(enabled=True, movement_only=True,
                                                                                      jump_grab=True), hook=push)
        self.assertTrue([r for r in recs if r["recovered"] == "displaced"])
        self.assertIsNone(ses.early)
        later = [r for r in recs if r["t"] > 20 and r["state"] in ("SEARCH", "TRAVEL", "CLIMB", "WAIT")]
        self.assertTrue(later)                                                 # it carried on

    def test_temporary_perception_failure_pauses_and_resumes(self):
        def blind(k, g, es):
            if k == 0:
                orig = g.observe
                def obs():
                    o, off, mv = orig()
                    return (replace(o, marker=None) if 100 <= int(g.t * 10) < 140 else o), off, mv
                g.observe = obs
        g, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 40, SmartPatrolConfig(enabled=True, movement_only=True),
                                                hook=blind)
        dark = [r for r in recs if 10.0 <= r["t"] < 14.0]
        self.assertTrue(all(r["state"] == "PAUSED" and not r["held"] for r in dark))
        self.assertTrue([r for r in recs if r["t"] > 15 and r["state"] in ("SEARCH", "TRAVEL", "CLIMB")])
        self.assertIsNone(ses.early)

    def test_no_progress_watchdog_is_a_genuine_stop(self):
        def blind(k, g, es):
            if k == 0:
                orig = g.observe
                g.observe = lambda: (lambda r: (replace(r[0], marker=None), r[1], r[2]))(orig())
        g, ctl, ses, kb, eng, recs = run_keys("104030001", 1, 30, SmartPatrolConfig(enabled=True, movement_only=True),
                                                limits=SessionLimits(max_seconds=1e9, no_progress_s=10.0), hook=blind)
        self.assertIn("no progress", ses.early); self.assertEqual(eng.held, set())

    def test_strict_mode_keeps_the_old_latching(self):
        def push(k, g, es):
            if k == 150:
                p = [q for q in g.region if q != g.s.platform][0]; a, b = g.w.spans[p][0]
                g.s = S.State(platform=p, x=(a + b) / 2)
        g, ctl, ses, kb, eng, recs = run_keys("104040001", 1, 40, SmartPatrolConfig(enabled=True, movement_only=True,
                                                                                      jump_grab=True, recovery=False), hook=push)
        self.assertIn("unsanctioned level change", ses.early)

    def test_validation_latches_a_fall_onto_the_destination_before_a_grab(self):
        g = S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15)
        def fall(k, game, es):
            if game.s.rope is not None:
                r = game.w.links[game.s.rope]
                game.s = S.State(platform=r["bottom_platform"], x=r["x"])
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        _, _, ses, kb, _, recs = run_keys("104030001", 1, 40, cfg, game=g, hook=fall)
        self.assertIn("unverified arrival", ses.early)
        self.assertFalse(any(r["level_change"] for r in recs))
        self.assertEqual(kb.down_keys, set())

    def test_validation_latches_a_confirmed_displacement_with_local_recovery_enabled(self):
        def fall(k, game, es):
            if k == 100:
                game.s = S.State(platform=0, x=80.0)
        g = S.SimGame("104030001", 1, start=(1, 60.0))
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, validate_transitions=True)
        _, _, ses, kb, _, recs = run_keys("104030001", 1, 25, cfg, game=g, hook=fall)
        self.assertIn("unsanctioned level change", ses.early)
        self.assertFalse(any(r["recovered"] or r["level_change"] for r in recs))
        self.assertEqual(kb.down_keys, set())


class TestClosedLoopWithKeys(unittest.TestCase):
    """movement-only patrol + jump-grab through the real InputEngine on all 8 maps (mock game)."""

    def test_movement_and_platform_transitions(self):
        full, climbs = 0, 0
        for m in MAPS:
            g, ctl, ses, kb, eng, recs = run_keys(m, 1, 300, SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True),
                                                  limits=SessionLimits(max_seconds=1e9, max_climb_attempts=1000))
            self.assertEqual(g.violations, [], m); self.assertIsNone(ses.early, m)
            for r in recs:
                if r["level_change"]:
                    self.assertEqual(r["game_platform"], r["level_change"][1], m)
            self.assertFalse(g.s.rope is not None and recs[-1]["state"] not in ("CLIMB", "PAUSED"), m)
            self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]], m)
            self.assertFalse([r for r in recs if r["state"] == "ATTACK"], m)                 # movement-only
            visited = {r["platform"] for r in recs if r["platform"] is not None}
            full += visited == set(g.region); climbs += sum(1 for r in recs if r["level_change"])
        self.assertGreaterEqual(full, 5); self.assertGreater(climbs, 20)

    def test_monster_heavy_platform_is_kept_while_productive(self):
        g0 = S.SimGame("104040001", 1)
        p = g0.s.platform; spans = [(p, a, b) for a, b in g0.w.spans[p] if b - a >= 4]
        g = S.SimGame("104040001", 1, n_monsters=8, monster_spans=spans)
        g2, ctl, ses, kb, eng, recs = run_keys("104040001", 1, 120, SmartPatrolConfig(enabled=True),
                                                 exec_cfg=ExecConfig(allow_attack=True), game=g)
        self.assertGreater(g.kills, 10); self.assertIsNone(ses.early)
        self.assertFalse([r for r in recs if r["level_change"]])          # stays on the productive platform
        self.assertFalse([r for r in recs if r["state"] in ("TRAVEL", "CLIMB")])


class TestRopeEndQuantization(unittest.TestCase):
    """Hanging at the climb's own rope end, the whole-pixel marker can read half a pixel beyond it (HHG II rope 0:
    bottom 103.0, marker 103.5). The localizer keeps that UNCERTAIN (no grab, no height learning); the controller
    keeps the leg's climb key for a bounded time instead of pausing until the climb times out."""

    def ctl_on_leg(self):
        from msbot.smart_patrol.navigator import Leg
        ctl = Controller(S.geojson("104040001"), FarmConfig(),
                         SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=True))
        ctl.loc.gaps.extend([4.5] * 30)
        r = ctl.world.links[0]
        ctl.mode, ctl.mode_t, ctl.platform = "CLIMB", 0.0, r["bottom_platform"]
        ctl.leg = Leg(0, r["x"], "up", r["bottom_platform"], r["top_platform"], "jump_up")
        return ctl

    def test_hold_at_the_rope_end_is_bounded(self):
        ctl = self.ctl_on_leg()
        loc = ctl.loc.locate((44.5, 104.5), (2, 1, 0.9))
        self.assertEqual(loc.status, "UNCERTAIN")
        it = ctl._climb(None, loc, 1.0)
        self.assertEqual((it.state, it.action), ("CLIMB", "up"))
        self.assertIsNone(it.accepted_level_change)
        self.assertFalse(ctl.climb_advanced)                     # never counts as rope progress
        it = ctl._climb(None, loc, 1.0 + ctl.cfg.climb_no_move_s + 0.1)
        self.assertEqual(it.state, "PAUSED")

    def test_other_uncertain_positions_still_pause(self):
        ctl = self.ctl_on_leg()
        for marker in ((44.5, 106.5), (52.5, 104.5)):            # 2.5 px below the end / beside another column
            it = ctl._climb(None, ctl.loc.locate(marker, (2, 1, 0.9)), 1.0)
            self.assertEqual(it.state, "PAUSED", marker)

    def test_closed_loop_jump_grab_climb_no_longer_times_out(self):
        g = S.SimGame("104040001", 1, quantize=True, grab_px=0.15)
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=True)
        g, ctl, ses, kb, eng, recs = run_keys("104040001", 1, 120, cfg, game=g)
        acc = [r for r in recs if r["level_change"]]
        self.assertTrue(acc)
        self.assertFalse([r for r in acc if r["game_platform"] != r["level_change"][1]])     # scored vs mock truth
        self.assertNotIn("did not finish", ses.early or "")
        self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]])
        self.assertFalse(g.violations)


class TestMovementOnlyIgnoresMonsterBars(unittest.TestCase):
    """live dry run, Ant Tunnel I (2026-11-30): movement-only still APPROACHed a monster HP bar found in the frame
    (obs.monster_bars), so the platform was never scanned and no leg was ever chosen."""

    def test_hp_bar_in_the_frame_is_not_approached(self):
        from msbot.observation import MonsterObs
        g = S.SimGame("104030001", 1, start=(0, 40.0))
        ctl = Controller(g.j, FarmConfig(), SmartPatrolConfig(enabled=True, movement_only=True))
        bar = MonsterObs("HP bar", S.SCREEN_X + 100, S.SCREEN_FEET, (490, 400, 510, 450), 1.0, "left")
        states = []
        for _ in range(40):
            o, off, mv = g.observe()
            it = ctl.tick(replace(o, monster_bars=(bar,)), off, mv, g.t)
            states.append(it.state); g.apply(it.action); g.t = round(g.t + S.TICK, 3)
        self.assertNotIn("APPROACH", states); self.assertNotIn("ATTACK", states)


if __name__ == "__main__":
    unittest.main()
