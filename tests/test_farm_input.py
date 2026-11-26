"""Phase 2 Gate B: input engine + farm loop with a FAKE keyboard (no real key is ever pressed in these tests)."""
import threading
import time
import unittest
from dataclasses import replace

from msbot.farm.config import FarmConfig
from msbot.farm.input import EmergencyStop, InputEngine, MAX_PULSE_S
from msbot.farm.loop import FarmLoop
from msbot.observation import Status
from tests.test_farm_planner import ME, mon, obs


class FakeKeyboard:
    def __init__(self, fail_down=False):
        self.events = []; self.fail_down = fail_down

    def down(self, key):
        if self.fail_down:
            raise OSError("SendInput failed")
        self.events.append(("down", key, time.monotonic()))

    def up(self, key):
        self.events.append(("up", key, time.monotonic()))


def engine(fg=True, clock=time.monotonic, **kw):
    kb, es = FakeKeyboard(**kw), EmergencyStop()
    return InputEngine(kb, lambda: fg if not callable(fg) else fg(), es, clock=clock), kb, es


class TestInputEngine(unittest.TestCase):
    def test_pulse_is_down_then_up_for_the_requested_time(self):
        eng, kb, _ = engine()
        r = eng.pulse("right", 0.1)
        self.assertTrue(r.sent); self.assertEqual([e[:2] for e in kb.events], [("down", "right"), ("up", "right")])
        self.assertAlmostEqual(kb.events[1][2] - kb.events[0][2], 0.1, delta=0.05)
        self.assertEqual(eng.held, set())
        eng.pulse("left", 5.0)                                       # clamped
        self.assertLessEqual(kb.events[3][2] - kb.events[2][2], MAX_PULSE_S + 0.05)

    def test_nothing_is_sent_when_the_game_is_not_in_front_or_stop_is_latched(self):
        eng, kb, es = engine(fg=False)
        r = eng.pulse("right", 0.1)
        self.assertFalse(r.sent); self.assertIn("not in front", r.reason); self.assertEqual(kb.events, [])
        eng, kb, es = engine()
        es.trigger("test")
        self.assertFalse(eng.pulse("right", 0.1).sent); self.assertEqual(kb.events, [])
        self.assertTrue(es.latched)
        es.reset(); self.assertTrue(eng.pulse("right", 0.05).sent)

    def test_emergency_stop_interrupts_a_pulse_and_releases_the_key(self):
        eng, kb, es = engine()
        threading.Timer(0.05, es.trigger, args=("UI button",)).start()
        t0 = time.monotonic(); r = eng.pulse("left", 0.5)
        self.assertLess(time.monotonic() - t0, 0.25)
        self.assertIn("interrupted", r.reason); self.assertEqual(kb.events[-1][:2], ("up", "left"))
        self.assertEqual(eng.held, set())

    def test_failed_key_down_leaves_nothing_held(self):
        eng, kb, _ = engine(fail_down=True)
        with self.assertRaises(OSError):
            eng.pulse("right", 0.1)
        self.assertEqual(eng.held, set())

    def test_global_hotkey_latches_within_100_ms(self):
        es = EmergencyStop(); pressed = [False]
        es.start_hotkey(is_pressed=lambda: pressed[0]); self.addCleanup(es.stop_hotkey)
        time.sleep(0.05); self.assertFalse(es.latched)
        pressed[0] = True; t0 = time.monotonic()
        self.assertTrue(es.wait(0.2)); self.assertLess(time.monotonic() - t0, 0.1)
        pressed[0] = False; time.sleep(0.05)
        self.assertTrue(es.latched)                                  # stays latched after the key is released


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


CFG = FarmConfig(attack_range_px=70, move_pulse_s=0.03, lost_stop_s=3.0, unconfirmed_limit=3)


def loop(mode="movement_only", fg=True, cfg=CFG):
    clk = Clock(); notes = []
    eng, kb, es = engine(fg=fg, clock=clk)       # one clock for observations and key timestamps, as in the app
    fl = FarmLoop(lambda: None, cfg, engine=eng, estop=es, notify=notes.append, clock=clk)
    fl.status.mode, fl.status.running = mode, True
    fl._last_seen = clk.t
    return fl, kb, es, clk, notes


def at(clk, o_kw, dt=0.1):
    """Observation captured 'now' (after any previous key-up)."""
    clk.t += dt
    return obs(t=clk.t - 0.01, **o_kw)


def ev(kb):
    return [e[:2] for e in kb.events]


class TestFarmLoop(unittest.TestCase):
    def test_dry_run_never_sends_anything(self):
        fl, kb, *_ , clk, _ = loop("dry_run")
        for _ in range(5):
            fl.tick(at(clk, dict(monsters=[mon(900)])))
        self.assertEqual(kb.events, []); self.assertIn("would walk right", fl.status.attempted)

    def test_walking_holds_the_key_across_decisions_and_is_confirmed(self):
        # live feedback: separate pulses looked stop-and-go; now ONE key-down for the whole approach
        fl, kb, es, clk, _ = loop()
        for i, x in enumerate((100.0, 101.0, 102.0, 103.0)):
            fl.tick(at(clk, dict(monsters=[mon(900 - 40 * i)], marker=(x, 60.0))))
        self.assertEqual(ev(kb), [("down", "right")])                        # held, never re-pressed
        self.assertEqual(fl.status.pulses, 1); self.assertGreaterEqual(fl.status.confirmed, 2)
        self.assertTrue(fl.status.latency_ms)
        fl.tick(at(clk, dict(monsters=[mon(640)], marker=(104.0, 60.0))))   # in range -> ATTACK: release at once
        self.assertEqual(ev(kb), [("down", "right"), ("up", "right")]); self.assertEqual(fl.engine.held, set())

    def test_direction_change_releases_the_other_key_first(self):
        fl, kb, es, clk, _ = loop()
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        fl.tick(at(clk, dict(monsters=[mon(300)], marker=(101.0, 60.0))))
        self.assertEqual(ev(kb), [("down", "right"), ("up", "right"), ("down", "left")])

    def test_cached_scan_keeps_walking_but_only_until_the_lease_ends(self):
        fl, kb, es, clk, _ = loop()
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        fl.tick(at(clk, dict(monsters=[mon(880)], marker=(101.0, 60.0), fresh=False)))
        self.assertEqual(fl.engine.held, {"right"}); self.assertIn("still walking", fl.status.attempted)
        clk.t += CFG.hold_lease_s + 0.01; fl.engine.check_leases()           # no new decision renewed it
        self.assertEqual(fl.engine.held, set()); self.assertEqual(ev(kb)[-1], ("up", "right"))

    def test_any_pause_releases_immediately(self):
        from msbot.observation import CaptureStatus
        for kw in (dict(player=None, player_status=Status.NOT_FOUND, player_detail="full-frame search throttled"),
                   dict(foreground=False), dict(capture=CaptureStatus.EMPTY_FRAME)):
            fl, kb, es, clk, _ = loop()
            fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
            fl.tick(at(clk, dict(monsters=[mon(900)], marker=(101.0, 60.0), **kw)))
            self.assertEqual(fl.engine.held, set(), kw); self.assertEqual(ev(kb)[-1], ("up", "right"), kw)

    def test_not_in_front_or_attack_sends_nothing(self):
        fl, kb, es, clk, _ = loop()
        fl.tick(at(clk, dict(monsters=[mon(640)])))                          # ATTACK: Gate C, nothing sent
        self.assertEqual(kb.events, []); self.assertIn("Gate C", fl.status.attempted)
        fl2, kb2, *_, clk2, _ = loop(fg=False)
        fl2.tick(at(clk2, dict(monsters=[mon(900)])))
        self.assertEqual(kb2.events, []); self.assertIn("not in front", fl2.status.attempted)

    def test_no_movement_while_holding_latches_after_three_periods(self):
        fl, kb, es, clk, notes = loop()
        for _ in range(40):
            if fl.status.running:
                fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))   # marker never moves
        self.assertFalse(fl.status.running); self.assertIn("no visible effect", notes[0])
        self.assertEqual(fl.engine.held, set())

    def test_knockback_while_walking_is_not_counted(self):
        fl, kb, es, clk, notes = loop()
        for i in range(30):                                                 # walking left, pushed right
            fl.tick(at(clk, dict(monsters=[mon(200)], marker=(100.0 + 0.6 * i, 60.0))))
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.unconfirmed_streak, 0)

    def test_screen_movement_counts_when_the_minimap_does_not_change(self):
        from msbot.observation import PlayerObs
        fl, kb, es, clk, _ = loop()
        for i in range(12):
            me = PlayerObs(x=600.0 + 3 * i, feet_y=544.0, box=(593 + 3 * i, 484, 608 + 3 * i, 499), confidence=1.0,
                           facing="right")
            fl.tick(at(clk, dict(monsters=[mon(1300)], marker=(100.0, 60.0), player=me)))
        self.assertTrue(fl.status.running); self.assertGreaterEqual(fl.status.confirmed, 1)

    def test_lost_character_latches_a_stop_and_notifies(self):
        fl, kb, es, clk, notes = loop()
        for _ in range(40):
            fl.tick(at(clk, dict(monsters=[mon(900)], player=None, player_status=Status.NOT_FOUND)))
            if not fl.status.running:
                break
        self.assertFalse(fl.status.running); self.assertIn("verification window", notes[0])
        self.assertEqual(kb.events, [])

    def test_emergency_stop_releases_a_held_key_and_latches(self):
        fl, kb, es, clk, notes = loop()
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        self.assertEqual(fl.engine.held, {"right"})
        es.trigger("F12")                                                    # released by the trigger itself
        self.assertEqual(fl.engine.held, set()); self.assertEqual(ev(kb)[-1], ("up", "right"))
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(101.0, 60.0))))
        self.assertFalse(fl.status.running); self.assertIn("emergency stop", fl.status.stopped_reason)
        self.assertEqual(ev(kb).count(("down", "right")), 1)

    def test_low_hp_latches_a_stop_and_releases(self):
        from msbot.observation import VitalObs
        fl, kb, es, clk, notes = loop()
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(101.0, 60.0), hp=VitalObs(22.0), hp_status=Status.OK)))
        self.assertFalse(fl.status.running); self.assertIn("HP 22%", notes[0]); self.assertEqual(fl.engine.held, set())

    # ---- B2 (live 2026-11-27): an obscured game read as "HP 0 %" latched a stop
    def test_b2_focus_loss_obscured_hp_is_unavailable_not_zero(self):
        from msbot.observation import VitalObs
        for mode in ("dry_run", "movement_only"):
            fl, kb, es, clk, notes = loop(mode)
            fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
            d = fl.tick(at(clk, dict(foreground=False, player=None, hp=VitalObs(0.0), hp_status=Status.OK)))
            self.assertTrue(fl.status.running, mode); self.assertEqual(notes, [])            # no latch
            self.assertEqual(d.state.value, "PAUSED"); self.assertEqual(fl.engine.held if fl.engine else set(), set())

    def test_b2_long_background_does_not_trigger_the_lost_character_stop(self):
        fl, kb, es, clk, notes = loop("dry_run")
        for _ in range(60):                                                                # 6 s > lost_stop_s 3 s
            fl.tick(at(clk, dict(foreground=False, player=None)))
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])

    def test_b2_focus_recovery_rechecks_on_the_first_fresh_foreground_frame(self):
        from msbot.observation import VitalObs
        fl, kb, es, clk, notes = loop()
        fl.tick(at(clk, dict(foreground=False, player=None, hp=VitalObs(0.0), hp_status=Status.OK)))
        self.assertTrue(fl.status.running)
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0), hp=VitalObs(20.0), hp_status=Status.OK)))
        self.assertFalse(fl.status.running); self.assertIn("HP 20% is below 30%", notes[0])   # genuine low HP

    def test_b2_lost_timer_restarts_after_focus_returns(self):
        fl, kb, es, clk, notes = loop("dry_run")
        for _ in range(60):
            fl.tick(at(clk, dict(foreground=False, player=None)))
        for _ in range(20):                                                                # 2 s in front, no character
            fl.tick(at(clk, dict(player=None)))
        self.assertTrue(fl.status.running)
        for _ in range(15):                                                                # > 3 s since focus returned
            fl.tick(at(clk, dict(player=None)))
        self.assertFalse(fl.status.running); self.assertIn("character not seen", notes[0])

    def test_b2_stale_frame_is_paused_and_never_moves(self):
        fl, kb, es, clk, notes = loop()
        clk.t += 5.0
        d = fl.tick(obs(t=clk.t - 3.0, monsters=[mon(900)], marker=(100.0, 60.0)))         # 3 s old frame
        self.assertEqual(d.state.value, "PAUSED"); self.assertEqual(kb.events, [])

    def test_b2_genuine_low_hp_in_front_still_latches_at_the_unchanged_30_percent(self):
        from msbot.observation import VitalObs
        self.assertEqual(CFG.min_hp_pct, 30.0)
        fl, kb, es, clk, notes = loop()
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0), hp=VitalObs(29.0), hp_status=Status.OK)))
        self.assertFalse(fl.status.running)
        fl.tick(at(clk, dict(foreground=False, player=None)))                              # never cleared automatically
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(101.0, 60.0), hp=VitalObs(90.0), hp_status=Status.OK)))
        self.assertFalse(fl.status.running); self.assertIn("HP 29%", fl.status.stopped_reason)

    def test_b2_unreadable_hp_behaviour_is_unchanged(self):
        """Dry run: unreadable HP with the game in front gives no HP verdict and the loop continues (the D47 latch
        applies to the input modes only; see TestD47UnreadableHp)."""
        fl, kb, es, clk, notes = loop("dry_run")
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0), hp=None, hp_status=Status.NOT_FOUND)))
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])

    def test_search_walks_between_boundaries_only_when_both_are_set(self):
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=50.0, right_bound=150.0))
        fl.tick(at(clk, dict(monsters=[], marker=(100.0, 60.0))))
        self.assertEqual(fl.status.state, "WAIT"); self.assertEqual(kb.events, [])   # not before search_delay_s
        for _ in range(11):
            fl.tick(at(clk, dict(monsters=[], marker=(100.0, 60.0))))
        self.assertEqual(fl.status.state, "SEARCH"); self.assertEqual(fl.engine.held, {"right"})
        fl.tick(at(clk, dict(monsters=[], marker=(150.5, 60.0))))            # reached the right boundary: turn
        self.assertEqual(fl.engine.held, {"left"})
        fl2, kb2, *_, clk2, _ = loop()                                       # no boundaries: never walks blindly
        for _ in range(12):
            fl2.tick(at(clk2, dict(monsters=[], marker=(100.0, 60.0))))
        self.assertEqual(kb2.events, []); self.assertIn("set LEFT and RIGHT boundaries", fl2.status.reason)

    def test_thread_error_releases_keys_and_stops(self):
        eng, kb, es = engine()
        calls = [0]

        def get_obs():
            calls[0] += 1
            if calls[0] > 2:
                raise RuntimeError("boom")
            return None
        fl = FarmLoop(get_obs, CFG, engine=eng, estop=es)
        fl.start("movement_only")
        end = time.monotonic() + 2
        while fl.status.running and time.monotonic() < end:
            time.sleep(0.01)
        self.assertFalse(fl.status.running); self.assertIn("boom", fl.status.stopped_reason)
        self.assertEqual(eng.held, set())
        fl.stop()

    def test_attack_mode_is_not_available_yet(self):
        fl, *_ = loop()
        with self.assertRaises(ValueError):
            fl.start("full")


class TestLeaseWatchdog(unittest.TestCase):
    def test_real_watchdog_thread_releases_an_unrenewed_key(self):
        eng, kb, es = engine()
        eng.start_watchdog(); self.addCleanup(eng.stop_watchdog)
        self.assertTrue(eng.hold("right", 0.1).sent)
        time.sleep(0.25)
        self.assertEqual(eng.held, set()); self.assertEqual(ev(kb), [("down", "right"), ("up", "right")])

    def test_focus_loss_releases_at_once(self):
        fg = [True]
        eng, kb, es = engine(fg=lambda: fg[0])
        eng.hold("left", 5.0); fg[0] = False; eng.check_leases()
        self.assertEqual(eng.held, set())


class TestInputStructure(unittest.TestCase):
    def test_input_struct_has_the_windows_size(self):
        # regression: a 36-byte INPUT made every real SendInput fail with ERROR_INVALID_PARAMETER (87)
        import ctypes
        from msbot.farm.input import Win32Keyboard
        self.assertEqual(ctypes.sizeof(Win32Keyboard.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)



class TestLiveLog2324(unittest.TestCase):
    """Regressions from the live run at 23:23-23:25 (Perion, boundaries 2.1 .. 203.5)."""

    def test_no_bouncing_at_the_right_boundary(self):
        # character AT the right boundary, stump beyond it: used to alternate walk-left (search) / walk-right / stop
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=2.1, right_bound=203.5))
        for _ in range(25):
            fl.tick(at(clk, dict(monsters=[mon(1100)], marker=(203.5, 60.0))))
        downs = [k for e, k in ev(kb) if e == "down"]
        self.assertNotIn("right", downs)                                     # never walks toward the stump beyond
        self.assertLessEqual(len(downs), 1)                                  # at most one walk (back inside)

    def test_outside_the_area_walks_back_in(self):
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=2.1, right_bound=203.5))
        fl.tick(at(clk, dict(monsters=[mon(1100)], marker=(225.5, 60.0))))
        self.assertEqual(fl.status.state, "SEARCH"); self.assertEqual(fl.engine.held, {"left"})
        self.assertIn("outside the farming area", fl.status.reason)

    def test_one_empty_frame_does_not_flip_the_walk(self):
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=2.1, right_bound=203.5))
        fl.tick(at(clk, dict(monsters=[mon(1000)], marker=(100.0, 60.0))))   # approach right
        fl.tick(at(clk, dict(monsters=[], marker=(101.0, 60.0))))            # stump in hit animation: not seen
        fl.tick(at(clk, dict(monsters=[mon(960)], marker=(102.0, 60.0))))
        self.assertEqual(ev(kb), [("down", "right")])                        # one continuous walk

    def test_slightly_old_frames_do_not_stop_the_walk(self):
        fl, kb, es, clk, _ = loop()
        fl.tick(at(clk, dict(monsters=[mon(1000)], marker=(100.0, 60.0))))
        clk.t += 0.1; o = obs(t=clk.t - 0.45, monsters=[mon(980)], marker=(101.0, 60.0))   # 450 ms old (seen live)
        fl.tick(o)
        self.assertEqual(fl.engine.held, {"right"}); self.assertIn("still walking", fl.status.attempted)
        clk.t += 0.1; fl.tick(obs(t=clk.t - 0.9, monsters=[mon(980)], marker=(101.0, 60.0)))  # 900 ms: pause
        self.assertEqual(fl.engine.held, set())

    def test_small_camera_drift_is_not_knockback(self):
        from msbot.observation import PlayerObs
        fl, kb, es, clk, _ = loop()
        for i, (mx, sx) in enumerate(((100.0, 554), (100.0, 548), (99.0, 546))):     # walking left, drift +6 px
            me = PlayerObs(x=float(sx), feet_y=544.0, box=(sx - 7, 484, sx + 8, 499), confidence=1.0, facing="left")
            fl.tick(at(clk, dict(monsters=[mon(100)], marker=(mx, 60.0), player=me)))
        self.assertGreaterEqual(fl.status.confirmed, 1)



class TestMonstersBeyondTheEdge(unittest.TestCase):
    """Live (your description, 23:23-23:25): a monster beyond the RIGHT edge made the bot go left/right/left until a
    monster appeared left of the edge. It must ignore monsters outside the area and scan back to the other edge."""

    def test_monster_beyond_the_edge_is_ignored_even_away_from_the_edge(self):
        cfg = replace(CFG, left_bound=2.1, right_bound=203.5)
        fl, kb, es, clk, _ = loop(cfg=cfg)
        for _ in range(15):                                  # 13 minimap px inside the edge, stump 300 px further right
            fl.tick(at(clk, dict(monsters=[mon(900)], marker=(190.0, 60.0))))   # est. map x 190 + 300/9.5 = 221.6
        self.assertNotIn(("down", "right"), ev(kb))
        self.assertEqual(fl.status.state, "SEARCH"); self.assertEqual(fl.engine.held, {"left"})   # scans back left

    def test_monster_inside_the_edge_is_still_approached(self):
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=2.1, right_bound=203.5))
        fl.tick(at(clk, dict(monsters=[mon(700)], marker=(190.0, 60.0))))    # est. 190 + 100/9.5 = 200.5: inside
        self.assertEqual(fl.status.state, "APPROACH"); self.assertEqual(fl.engine.held, {"right"})

    def test_search_goes_all_the_way_to_the_other_edge(self):
        fl, kb, es, clk, _ = loop(cfg=replace(CFG, left_bound=2.1, right_bound=203.5))
        x = 203.5
        for _ in range(40):                                  # no monster inside the area: walk left, keep scanning
            fl.tick(at(clk, dict(monsters=[mon(1200)], marker=(x, 60.0))))
            x -= 1.0 if fl.engine.held == {"left"} else 0.0
        downs = [k for e, k in ev(kb) if e == "down"]
        self.assertEqual(downs, ["left"])                    # ONE continuous walk left, no back-and-forth
        self.assertLess(x, 180.0)


class TestPlatformEdges(unittest.TestCase):
    """Live 08:58: edges set on the TOP platform; the search walked left, momentum carried the character ~2-3 minimap
    px past the left edge, it dropped to the platform below and kept farming there (edges were x-only)."""

    def cfg(self):
        return replace(CFG, left_bound=125.0, right_bound=195.0, left_bound_y=59.5, right_bound_y=59.5)

    def test_search_turns_before_the_edge(self):
        fl, kb, es, clk, _ = loop(cfg=self.cfg())
        x = 140.0
        for _ in range(60):
            fl.tick(at(clk, dict(monsters=[], marker=(x, 59.5))))
            x += -1.0 if fl.engine.held == {"left"} else (1.0 if fl.engine.held == {"right"} else 0.0)
            if ("down", "right") in ev(kb):
                break
        self.assertIn(("down", "right"), ev(kb))
        self.assertGreaterEqual(x, 125.0 + 3.0 - 1.0)        # turned ~3 px before the edge, never at/after it

    def test_falling_below_the_platform_latches_a_stop(self):
        fl, kb, es, clk, notes = loop(cfg=self.cfg())
        fl.tick(at(clk, dict(monsters=[mon(450)], marker=(160.0, 59.5))))   # stump 150 px left, inside the area
        self.assertEqual(fl.engine.held, {"left"})
        fl.tick(at(clk, dict(monsters=[mon(450)], marker=(158.0, 66.5))))   # dropped to the level below (7 px)
        self.assertFalse(fl.status.running); self.assertIn("dropped off the ground", notes[0])
        self.assertEqual(fl.engine.held, set())

    def test_slope_and_jumps_on_the_platform_do_not_stop(self):
        fl, kb, es, clk, notes = loop(cfg=self.cfg())
        for y in (59.5, 57.5, 55.5, 61.5, 59.5, 51.5):        # up a slope / jump (y smaller), small dip (+2)
            fl.tick(at(clk, dict(monsters=[mon(900)], marker=(150.0, y))))
        self.assertTrue(fl.status.running, notes)

    def test_old_edges_without_height_keep_working(self):
        fl, kb, es, clk, notes = loop(cfg=replace(CFG, left_bound=125.0, right_bound=195.0))
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(150.0, 80.0))))
        self.assertTrue(fl.status.running)



class TestGateCAttacks(unittest.TestCase):
    """Gate C: basic attacks with a FAKE keyboard - facing, range, bursts, reassessment, limits, safety."""

    def test_burst_only_in_range_and_facing_then_reassess_and_interval(self):
        fl, kb, es, clk, _ = loop("attack")
        o1 = at(clk, dict(monsters=[mon(650)]))                     # 50 px right, character faces right
        fl.tick(o1)
        self.assertEqual(ev(kb), [("down", "ctrl"), ("up", "ctrl")]); self.assertEqual(fl.status.attacks, 1)
        fl.tick(o1)                                                  # same (older) observation: never acts again
        clk.t += 0.05; fl.tick(obs(t=clk.t - 0.2, monsters=[mon(650)]))   # captured BEFORE the burst
        self.assertIn("reassessing", fl.status.attempted)
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.1))          # fresh, but inside the interval
        self.assertIn("interval", fl.status.attempted); self.assertEqual(fl.status.attacks, 1)
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.6))
        self.assertEqual(fl.status.attacks, 2); self.assertEqual(fl.status.target_bursts, 2)

    def test_out_of_range_or_other_platform_is_never_attacked(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(680, feet=470)])))        # in reach but on the platform above
        fl.tick(at(clk, dict(monsters=[mon(671)])))                   # 71 px: walk, not attack
        self.assertNotIn(("down", "ctrl"), ev(kb)); self.assertEqual(fl.status.attacks, 0)

    def test_walk_key_is_released_before_the_burst(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(900)], marker=(100.0, 60.0))))
        fl.tick(at(clk, dict(monsters=[mon(650)], marker=(101.0, 60.0))))
        self.assertEqual(ev(kb), [("down", "right"), ("up", "right"), ("down", "ctrl"), ("up", "ctrl")])

    def test_facing_away_turns_first_and_never_attacks_backwards(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(560)])))                   # target left, character faces right
        self.assertEqual(ev(kb), [("down", "left"), ("up", "left")]); self.assertEqual(fl.status.turns, 1)
        self.assertIn("turning left", fl.status.attempted)
        from msbot.observation import PlayerObs
        me_left = replace(ME, facing="left")
        fl.tick(at(clk, dict(monsters=[mon(560)], player=me_left), dt=0.2))   # turned (frame after the settle)
        self.assertEqual(ev(kb)[-2:], [("down", "ctrl"), ("up", "ctrl")])

    def test_character_that_does_not_turn_latches_a_stop(self):
        fl, kb, es, clk, notes = loop("attack")
        for _ in range(6):
            if fl.status.running:
                fl.tick(at(clk, dict(monsters=[mon(560)]), dt=0.2))
        self.assertFalse(fl.status.running); self.assertIn("did not turn", notes[0])
        self.assertEqual(ev(kb).count(("down", "left")), 3); self.assertNotIn(("down", "ctrl"), ev(kb))

    def test_target_that_never_disappears_latches_a_stop(self):
        cfg = replace(CFG, max_bursts_per_target=3)
        fl, kb, es, clk, notes = loop("attack", cfg=cfg)
        for _ in range(6):
            if fl.status.running:
                fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))
        self.assertFalse(fl.status.running); self.assertIn("no effect", notes[0])
        self.assertEqual(ev(kb).count(("down", "ctrl")), 3)

    def test_new_target_resets_the_burst_count(self):
        fl, kb, es, clk, _ = loop("attack", cfg=replace(CFG, max_bursts_per_target=2))
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7)); fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))
        fl.tick(at(clk, dict(monsters=[mon(540)], player=replace(ME, facing="left")), dt=1.5))   # another stump
        # (dt 1.5: within attack_pose_s of a burst the facing is the burst's direction - swing pose misreads it)
        self.assertTrue(fl.status.running); self.assertEqual(fl.status.target_bursts, 1)

    def test_safety_gates_still_apply(self):
        fl, kb, es, clk, notes = loop("attack", fg=False)              # game not in front
        fl.tick(at(clk, dict(monsters=[mon(650)])))
        self.assertEqual(kb.events, [])
        fl, kb, es, clk, notes = loop("attack")
        es.trigger("F12"); fl.tick(at(clk, dict(monsters=[mon(650)])))
        self.assertEqual(kb.events, []); self.assertFalse(fl.status.running)
        fl, kb, es, clk, notes = loop("attack")                        # cached monster list: no burst
        fl.tick(at(clk, dict(monsters=[mon(650)], fresh=False)))
        self.assertEqual(kb.events, [])

    def test_movement_only_and_dry_run_never_attack(self):
        for mode, want in (("movement_only", "Gate C"), ("dry_run", "would attack right (ctrl)")):
            fl, kb, es, clk, _ = loop(mode)
            fl.tick(at(clk, dict(monsters=[mon(650)])))
            self.assertEqual(kb.events, [], mode); self.assertIn(want, fl.status.attempted)

    def test_attack_key_is_configurable_and_validated(self):
        fl, kb, es, clk, _ = loop("attack", cfg=replace(CFG, key_attack="z"))
        fl.tick(at(clk, dict(monsters=[mon(650)])))
        self.assertEqual(ev(kb), [("down", "z"), ("up", "z")])
        with self.assertRaises(ValueError):
            replace(CFG, key_attack="left").validate()
        with self.assertRaises(ValueError):
            replace(CFG, attack_interval_s=0.1).validate()

    def test_attack_mode_needs_an_engine(self):
        with self.assertRaises(ValueError):
            FarmLoop(lambda: None, CFG).start("attack")



class TestSlopesVersusFalls(unittest.TestCase):
    """User question (2026-11-22): a single platform with hills/downhill sections must not look like a fall.
    The old fixed platform height stopped on the 0.6-gradient slope recorded at x 124 -> 114 (y 59.5 -> 65.5)."""

    def run_marker(self, pts, mode="movement_only"):
        fl, kb, es, clk, notes = loop(mode)
        for x, y in pts:
            if fl.status.running:
                fl.tick(at(clk, dict(monsters=[mon(100)], marker=(x, y)), dt=0.033))
        return fl, notes

    @staticmethod
    def q(v):                                                    # the marker is quantised to whole minimap px (.5)
        return int(v) + 0.5

    def test_recorded_downhill_slope_does_not_stop(self):
        pts = [(self.q(124.5 - 0.4 * i), self.q(59.5 + 0.24 * i)) for i in range(26)]   # 10 px left, 6 px down
        fl, notes = self.run_marker(pts)
        self.assertTrue(fl.status.running, notes)

    def test_long_slope_down_and_up_and_down_does_not_stop(self):
        pts, x, y = [], 100.0, 50.0
        for g in (0.8, -0.8, 0.5, 0.0, 0.8):                    # hills and valleys on ONE platform, 30 fps
            for _ in range(40):
                x += 0.4; y += 0.4 * g; pts.append((self.q(x), self.q(y)))
        fl, notes = self.run_marker(pts)
        self.assertTrue(fl.status.running, notes)

    def test_ledge_drop_stops_within_a_few_px(self):
        pts = [(self.q(80 - 0.4 * i), 47.5) for i in range(10)] + [(76.5, 47.5 + k) for k in range(1, 20)]
        fl, notes = self.run_marker(pts)
        self.assertFalse(fl.status.running); self.assertIn("dropped off the ground", notes[0])
        self.assertIn("dropped 3.0", notes[0])                   # caught at the 3rd px of the drop, not later

    def test_knockback_hop_is_not_a_fall(self):
        pts = [(100.5, 59.5), (100.5, 58.5), (99.5, 57.5), (99.5, 58.5), (98.5, 59.5), (98.5, 59.5)]
        fl, notes = self.run_marker(pts)
        self.assertTrue(fl.status.running, notes)

    def test_gap_in_data_then_much_lower_pauses_safely(self):
        fl, notes = self.run_marker([(100.5, 59.5), (101.5, 59.5), (102.5, 66.5)])   # unexplained 7 px drop
        self.assertFalse(fl.status.running)

    def test_dry_run_never_latches_on_the_users_own_jumps(self):
        fl, notes = self.run_marker([(100.5, 47.5), (100.5, 66.5)], mode="dry_run")
        self.assertTrue(fl.status.running)

    def test_detector_on_all_recordings(self):
        import glob, json
        from msbot.farm.ground import GroundTracker
        files = sorted(glob.glob("live_runs/*/observations.jsonl"))
        if not files:
            self.skipTest("no recordings")
        flagged = []
        for f in files:
            g = GroundTracker()
            for line in open(f):
                d = json.loads(line); m = d.get("marker")
                if m and g.update(m[0], m[1]):
                    flagged.append((f[-40:], m[0], m[1])); g.reset(); g.update(m[0], m[1])
        # 4 flags, all real: the 47.5 -> 66.5 ledge drop, the 47.5 -> 59.5 drop (seen twice) and a jump down to a
        # lower level; no slope (gradients 0.33 - 0.8) and no same-level jump is flagged
        self.assertEqual([(x, y) for _, x, y in flagged], [(86.5, 65.5), (42.5, 50.5), (42.5, 59.5), (48.5, 61.5)])



class TestNoBlindWalkingNearAnEdge(unittest.TestCase):
    def test_old_frame_near_the_edge_releases_instead_of_walking_on(self):
        cfg = replace(CFG, left_bound=125.0, right_bound=199.5)
        fl, kb, es, clk, _ = loop(cfg=cfg)
        fl.tick(at(clk, dict(monsters=[], marker=(150.0, 59.5))))
        for _ in range(11):
            fl.tick(at(clk, dict(monsters=[], marker=(150.0 + _, 59.5))))
        self.assertEqual(fl.engine.held, {"right"})                     # searching right
        clk.t += 0.1; fl.tick(obs(t=clk.t - 0.45, monsters=[], marker=(170.0, 59.5)))   # old frame, far: walks on
        self.assertEqual(fl.engine.held, {"right"})
        clk.t += 0.1; fl.tick(obs(t=clk.t - 0.45, monsters=[], marker=(194.5, 59.5)))   # old frame, 5 px from edge
        self.assertEqual(fl.engine.held, set())



class TestAttackFirstLiveTest(unittest.TestCase):
    """First supervised attack test (2026-11-22 09:52) + recorded frames 285-305: the stump being fought is matched in
    ~1 of 4 frames, the swing pose misreads the facing, and 0.04 s turn taps were ignored."""

    def bar(self, x):
        from msbot.observation import MonsterObs
        return MonsterObs(name="HP bar", x=float(x), feet_y=544.0, box=(x - 24, 507, x + 24, 517), confidence=1.0,
                          facing="left")

    def test_hp_bar_keeps_attacking_when_the_template_misses_the_stump(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))                        # matched: burst 1
        for _ in range(4):                                                         # template misses, bar is there
            fl.tick(at(clk, dict(monsters=[mon(1200)], monster_bars=(self.bar(645),)), dt=0.7))
        self.assertEqual(ev(kb).count(("down", "ctrl")), 5)
        self.assertNotIn(("down", "right"), ev(kb))                               # never walked off to the far one

    def test_bar_counts_on_a_cached_scan_frame_only_within_reach(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(1200)], fresh=False, monster_bars=(self.bar(650),))))
        self.assertEqual(ev(kb), [("down", "ctrl"), ("up", "ctrl")])
        fl2, kb2, *_, clk2, _ = loop("attack")
        fl2.tick(at(clk2, dict(monsters=[mon(1200)], fresh=False, monster_bars=(self.bar(900),))))
        self.assertEqual(kb2.events, []); self.assertIn("cached", fl2.status.reason)

    def test_bar_of_a_monster_on_another_platform_is_ignored(self):
        from msbot.observation import MonsterObs
        high = MonsterObs(name="HP bar", x=650.0, feet_y=470.0, box=(626, 433, 674, 443), confidence=1.0, facing="left")
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[], monster_bars=(high,))))
        self.assertNotIn(("down", "ctrl"), ev(kb))

    def test_swing_pose_facing_misread_does_not_cause_a_turn(self):
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))                        # burst right
        fl.tick(at(clk, dict(monsters=[mon(650)], player=replace(ME, facing="left")), dt=0.7))   # reads 'left' mid-swing
        self.assertEqual(ev(kb).count(("down", "ctrl")), 2); self.assertEqual(fl.status.turns, 0)
        fl.tick(at(clk, dict(monsters=[mon(650)], player=replace(ME, facing="left")), dt=1.5))   # long after: real
        self.assertEqual(fl.status.turns, 1)

    def test_turn_tap_is_long_enough(self):
        self.assertGreaterEqual(FarmConfig().turn_tap_s, 0.08)


class TestHpBarsOnRecordedFrames(unittest.TestCase):
    def test_engine_reports_the_bar_of_the_stump_being_fought(self):
        import cv2, os
        from msbot.config import ConfigStore
        from msbot.perception.monster_bar import find_bars
        f = "live_runs/20261121-204904/frames/000294.png"
        if not os.path.exists(f):
            self.skipTest("recording missing")
        img = cv2.imread(f)
        bars = find_bars(img, (380, 544 - 140, 980, 544 - 10))
        self.assertEqual(len(bars), 1); self.assertAlmostEqual(bars[0][0], 680, delta=3)



class TestSecondAttackTest(unittest.TestCase):
    """Live 10:07-10:08 (second supervised attack test)."""

    def test_turn_tap_ends_the_burst_direction_override(self):
        # 10:08:00: after a burst right, 3 left taps in a row because 'facing right' was still assumed
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.7))                                 # burst right
        fl.tick(at(clk, dict(monsters=[mon(550)], player=replace(ME, facing="right")), dt=0.95))  # target now left
        self.assertEqual(fl.status.turns, 1)                                             # (after the swing)
        fl.tick(at(clk, dict(monsters=[mon(550)], player=replace(ME, facing="left")), dt=0.4))    # turned
        self.assertEqual(fl.status.turns, 1); self.assertEqual(ev(kb)[-2:], [("down", "ctrl"), ("up", "ctrl")])

    def test_target_in_front_is_kept_over_a_nearer_one_behind(self):
        # 10:07:47: stumps on both sides, the nearest flipped -> turn, attack, turn back...
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(645), mon(550)]), dt=0.7))                       # +45 nearest: burst right
        for _ in range(4):                                                                   # now -48 is nearer
            fl.tick(at(clk, dict(monsters=[mon(655), mon(552)]), dt=0.7))
        self.assertEqual(fl.status.turns, 0)
        self.assertEqual(ev(kb).count(("down", "ctrl")), 5); self.assertNotIn(("down", "left"), ev(kb))

    def test_rhythm_follows_the_attack_interval(self):
        fl, kb, es, clk, notes = loop("attack")
        for _ in range(8):
            fl.tick(at(clk, dict(monsters=[mon(650)]), dt=0.35))                             # frames every 0.35 s
        # bursts at least attack_interval_s apart, but not 2 frames later than needed: 8*0.35 s -> 4 bursts
        self.assertEqual(ev(kb).count(("down", "ctrl")), 4)



class TestThirdAttackTest(unittest.TestCase):
    """Live 10:19-10:20: 3 stumps around the character -> turn taps instead of attacks; a knockback past the edge
    made the bot walk away mid-fight."""

    def test_three_monsters_attack_whatever_is_in_front_without_turning(self):
        fl, kb, es, clk, notes = loop("attack")                                   # ME faces right at x 600
        for i in range(6):
            behind = mon(570 + (i % 2) * 8)                                       # nearer, BEHIND, jittering
            fl.tick(at(clk, dict(monsters=[behind, mon(645 + (i % 3) * 5), mon(665)]), dt=0.7))
        self.assertEqual(fl.status.turns, 0)
        self.assertEqual(ev(kb).count(("down", "ctrl")), 6)
        self.assertNotIn(("down", "left"), ev(kb))

    def test_turns_only_when_nothing_is_in_front(self):
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(560), mon(900)]), dt=0.7))               # -40 behind, +300 not in reach
        self.assertEqual(fl.status.turns, 1)

    def test_overlapping_monster_is_attacked_without_turning(self):
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(592)]), dt=0.7))                         # 8 px behind = overlapping
        self.assertEqual(fl.status.turns, 0); self.assertEqual(ev(kb), [("down", "ctrl"), ("up", "ctrl")])

    def test_knockback_just_past_the_edge_does_not_end_the_fight(self):
        fl, kb, es, clk, notes = loop("attack", cfg=replace(CFG, left_bound=4.5, right_bound=40.5))
        fl.tick(at(clk, dict(monsters=[mon(645)], marker=(5.5, 60.0)), dt=0.7))     # burst right
        fl.tick(at(clk, dict(monsters=[], marker=(2.1, 60.0)), dt=0.3))             # knocked 2 px past the edge,
        self.assertEqual(fl.engine.held, set())                                     # stump in hit pose: holds
        self.assertIn("holding", fl.status.reason)
        fl.tick(at(clk, dict(monsters=[mon(640)], marker=(2.1, 60.0)), dt=0.4))
        self.assertEqual(ev(kb).count(("down", "ctrl")), 2)



class TestFourthAttackTest(unittest.TestCase):
    """Live 10:26-10:28."""

    def test_search_starts_one_second_after_the_kill_not_two(self):
        # 10:27:14 / 10:28:03: hold (1 s) and search delay (1 s) ran one after the other -> 2-3 s idle after a kill
        cfg = replace(CFG, left_bound=10.0, right_bound=150.0)
        fl, kb, es, clk, notes = loop("attack", cfg=cfg)
        fl.tick(at(clk, dict(monsters=[mon(645)], marker=(80.0, 60.0)), dt=0.7))   # last burst: the stump dies
        t_kill = clk.t
        while clk.t - t_kill < 3.0 and not fl.engine.held:
            fl.tick(at(clk, dict(monsters=[], marker=(80.0, 60.0)), dt=0.1))
        self.assertTrue(fl.engine.held)                                             # searching
        self.assertLess(clk.t - t_kill, 1.3)

    def test_turn_is_judged_only_after_it_can_show(self):
        # 10:27:06 / 10:27:43: the frame right after the tap still showed the old facing -> second tap
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(at(clk, dict(monsters=[mon(550)]), dt=0.7))                         # behind: tap left
        fl.tick(at(clk, dict(monsters=[mon(550)]), dt=0.05))                         # still 'right' 50 ms later
        self.assertEqual(fl.status.turns, 1); self.assertIn("turn to show", fl.status.attempted)
        fl.tick(at(clk, dict(monsters=[mon(550)], player=replace(ME, facing="left")), dt=0.2))
        self.assertEqual(ev(kb)[-2:], [("down", "ctrl"), ("up", "ctrl")])


class TestFarmRecorder(unittest.TestCase):
    def test_records_crops_and_trace_at_the_set_rate(self):
        import json, shutil, tempfile
        from pathlib import Path
        import numpy as np
        from msbot.farm.loop import FarmStatus
        from msbot.farm.recorder import FarmRecorder
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        clk = Clock(); r = FarmRecorder(d, period_s=0.2, clock=clk); r.start()
        img = np.zeros((768, 1366, 3), np.uint8)
        st = FarmStatus(state="ATTACK", reason="x", attempted="attack burst 1")
        saved = 0
        for i in range(10):
            saved += r.feed(img, obs([mon(650)]), st); clk.t += 0.11
        folder = r.dir; r.stop()
        self.assertEqual(saved, 5)
        self.assertEqual(len(list((folder / "frames").glob("*.jpg"))), 5)
        rec = json.loads((folder / "trace.jsonl").read_text().splitlines()[0])
        self.assertEqual(rec["monsters"][0][1], 50); self.assertEqual(rec["state"], "ATTACK")



class TestBarHeight(unittest.TestCase):
    """Live 10:59 (recorded): the bar sits ~80 px above its stump's feet (93 pairs, 74-83), not 37 - every bar next to
    the character looked 43 px 'higher' and was refused ('HP bar is in reach horizontally but 41 px higher')."""

    def test_bar_on_recorded_fight_frames_lands_on_the_characters_ground(self):
        import os, time
        from msbot.capture import FileSource
        from msbot.config import ConfigStore
        from msbot.engine import PerceptionEngine
        if not os.path.exists("live_runs/20261121-204904/frames/000294.png") or not os.path.exists("data/profiles/perion_live"):
            self.skipTest("recording / live profile missing")
        prof, _ = ConfigStore("data").load_profile("perion_live")
        for fid in (287, 294, 299):                                   # the stump's template is missed in all three
            eng = PerceptionEngine(prof); src = FileSource(f"live_runs/20261121-204904/frames/{fid:06d}.png")
            for _ in range(3):
                o = eng.process(src.grab()); time.sleep(0.03)
            self.assertEqual(len(o.monster_bars), 1, fid)
            self.assertLess(abs(o.monster_bars[0].feet_y - o.player.feet_y), 10, fid)

    def test_live_situation_now_attacks(self):
        # frame 000006 of farm_20261122-105957: character feet 579 facing left, stump's bar top 497 at +26 px
        from msbot.engine import BAR_FEET_OFFSET
        from msbot.observation import MonsterObs, PlayerObs
        me = PlayerObs(x=640.0, feet_y=579.0, box=(633, 519, 648, 534), confidence=1.0, facing="right")
        bar = MonsterObs(name="HP bar", x=666.0, feet_y=497.0 + BAR_FEET_OFFSET, box=(642, 497, 690, 507),
                         confidence=1.0, facing="left")
        fl, kb, es, clk, _ = loop("attack")
        fl.tick(at(clk, dict(monsters=[], player=me, monster_bars=(bar,)), dt=0.7))
        self.assertEqual(ev(kb), [("down", "ctrl"), ("up", "ctrl")])



class TestMonsterBand(unittest.TestCase):
    """Live 10:59: the full-screen monster search took 148 ms median -> ~5 decisions/s. It now searches a band around
    the character's feet; no monster the planner could target may be lost (checked on recorded frames)."""

    def test_band_keeps_every_targetable_monster(self):
        import glob
        from msbot.capture import FileSource
        from msbot.config import ConfigStore
        from msbot.engine import PerceptionEngine
        from msbot.farm.planner import allowed_dy
        files = sorted(glob.glob("live_runs/20261121-204904/frames/*.png"))[::5]
        if not files or not __import__("os").path.exists("data/profiles/perion_live"):
            self.skipTest("recording / live profile missing")
        prof, _ = ConfigStore("data").load_profile("perion_live")
        checked = 0
        for f in files:
            fr = FileSource(f).grab(); eng = PerceptionEngine(prof); o = eng.process(fr)
            if o.player is None or not o.monsters_fresh:
                continue
            full, _, _ = eng._monsters_full(fr.image, prof)
            want = {(m.name, round(m.x)) for m in full if abs(m.feet_y - o.player.feet_y) <= allowed_dy(CFG, m.x - o.player.x)}
            self.assertLessEqual(want, {(m.name, round(m.x)) for m in o.monsters}, f)
            checked += 1
        self.assertGreater(checked, 10)



class TestKnockbackHopIsNotAFall(unittest.TestCase):
    """Live 11:47:37 (recorded farm_20261122-114719, samples 58-79): while attacking, knockbacks pushed the character
    up the slope and then into the air (marker y 66.5 -> 60.5); the ground reference followed it up, the landing
    looked like '6 px dropped over 2 px sideways' and latched a stop."""

    MARKERS = [(111.5, 65.5), (113.5, 66.5), (113.5, 66.5), (113.5, 66.5), (113.5, 66.5), (113.5, 66.5), (113.5, 66.5),
               (115.5, 65.5), (116.5, 64.5), (116.5, 64.5), (116.5, 64.5), (116.5, 64.5), (116.5, 64.5), (116.5, 64.5),
               (118.5, 63.5), (117.5, 63.5), (117.5, 63.5), (117.5, 63.5), (116.5, 64.5), (114.5, 61.5), (114.5, 61.5),
               (111.5, 60.5), (113.5, 66.5), (113.5, 66.5)]                       # recorded every 0.2 s, then landing

    def test_recorded_knockback_sequence_does_not_stop(self):
        from msbot.farm.ground import GroundTracker
        g = GroundTracker(); t = 0.0
        for x, y in self.MARKERS:
            self.assertIsNone(g.update(x, y, walking=False, t=t), (x, y)); t += 0.2

    def test_a_real_drop_while_attacking_still_stops(self):
        from msbot.farm.ground import GroundTracker
        g = GroundTracker(); t = 0.0
        for _ in range(5):
            g.update(113.5, 59.5, walking=False, t=t); t += 0.2
        self.assertIsNotNone(g.update(113.5, 66.5, walking=False, t=t))           # 7 px straight down

    def test_standing_higher_after_knockback_becomes_the_ground(self):
        from msbot.farm.ground import GroundTracker
        g = GroundTracker(); t = 0.0
        g.update(113.5, 66.5, walking=False, t=t)
        for _ in range(4):                                                         # knocked up the slope, stays
            t += 0.1; g.update(117.5, 63.5, walking=False, t=t)
        self.assertEqual(g.anchor, (117.5, 63.5))
        t += 0.1
        self.assertIsNotNone(g.update(117.5, 70.5, walking=False, t=t))            # then dropping 7 px = a fall


class TestD47UnreadableHp(unittest.TestCase):
    """D47: the D39 unreadable-HP fail-safe in the app's FarmLoop (input modes): a foreground frame without an HP
    reading releases every key at once and pauses; > 1.0 s of continuously unreadable foreground HP latches a stop.
    Fake keyboard only - no real key is ever pressed."""
    NO_HP = dict(hp=None, hp_status=Status.NOT_FOUND)

    def frame(self, clk, t, **kw):
        clk.t = t                                                  # exact times for the 1.0 s boundary
        return obs(t=t - 0.01, **kw)

    def walking(self, mode="movement_only"):
        fl, kb, es, clk, notes = loop(mode)
        clk.t = 200.0
        fl.tick(self.frame(clk, 200.0, monsters=[mon(900)], marker=(100.0, 60.0)))
        self.assertEqual(fl.engine.held, {"right"})
        return fl, kb, es, clk, notes

    def test_unreadable_foreground_hp_releases_at_once_and_pauses(self):
        fl, kb, es, clk, notes = self.walking()
        d = fl.tick(self.frame(clk, 200.1, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertEqual(fl.engine.held, set()); self.assertEqual(ev(kb), [("down", "right"), ("up", "right")])
        self.assertEqual(d.state.value, "PAUSED"); self.assertIsNone(d.action)
        self.assertEqual(fl.status.state, "PAUSED"); self.assertIn("HP not readable", fl.status.reason)
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])

    def test_latches_only_after_more_than_one_second(self):
        fl, kb, es, clk, notes = self.walking()
        for t in (201.0, 201.5, 202.0):                            # unreadable since 201.0: exactly 1.0 s -> no latch
            fl.tick(self.frame(clk, t, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])
        fl.tick(self.frame(clk, 202.125, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))     # > 1.0 s
        self.assertFalse(fl.status.running); self.assertIn("HP unreadable for > 1.0s", notes[0])
        self.assertIn("NOT_FOUND", fl.status.stopped_reason); self.assertEqual(fl.engine.held, set())

    def test_latched_stop_is_never_cleared_automatically(self):
        fl, kb, es, clk, notes = self.walking()
        for t in (201.0, 202.5):
            fl.tick(self.frame(clk, t, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertFalse(fl.status.running)
        n = len(kb.events)
        for t in (202.6, 202.7, 202.8):                            # valid HP again: still stopped, nothing sent
            fl.tick(self.frame(clk, t, monsters=[mon(900)], marker=(102.0, 60.0)))
        self.assertFalse(fl.status.running); self.assertEqual(len(kb.events), n)
        self.assertIn("HP unreadable", fl.status.stopped_reason)

    def test_resumes_only_on_a_fresh_valid_foreground_frame_and_the_run_restarts(self):
        fl, kb, es, clk, notes = self.walking()
        fl.tick(self.frame(clk, 200.1, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        fl.tick(self.frame(clk, 200.9, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertEqual(fl.engine.held, set())
        stale = replace(self.frame(clk, 201.0, monsters=[mon(900)], marker=(101.0, 60.0)), t=199.0)    # readable, 2 s old
        d = fl.tick(stale)
        self.assertEqual(d.state.value, "PAUSED"); self.assertEqual(fl.engine.held, set())    # stale: not a resume
        fl.tick(self.frame(clk, 201.05, monsters=[mon(900)], marker=(101.0, 60.0)))         # fresh + readable
        self.assertEqual(fl.engine.held, {"right"})
        for t in (201.1, 201.6, 202.05):                           # a NEW run of 0.95 s: no latch
            fl.tick(self.frame(clk, t, monsters=[mon(900)], marker=(102.0, 60.0), **self.NO_HP))
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])

    def test_background_frames_are_unavailable_not_unreadable(self):
        fl, kb, es, clk, notes = self.walking()
        for k in range(50):                                        # 5 s with the game NOT in front, no HP
            fl.tick(self.frame(clk, 200.1 + 0.1 * k, foreground=False, player=None, **self.NO_HP))
        self.assertTrue(fl.status.running); self.assertEqual(notes, []); self.assertEqual(fl.engine.held, set())

    def test_a_background_gap_breaks_the_continuous_run(self):
        fl, kb, es, clk, notes = self.walking()
        fl.tick(self.frame(clk, 201.0, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        fl.tick(self.frame(clk, 201.6, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        fl.tick(self.frame(clk, 202.5, foreground=False, player=None, **self.NO_HP))
        fl.tick(self.frame(clk, 203.0, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        fl.tick(self.frame(clk, 203.9, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertTrue(fl.status.running); self.assertEqual(notes, [])
        fl.tick(self.frame(clk, 204.05, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))   # > 1 s in front
        self.assertFalse(fl.status.running); self.assertIn("HP unreadable", notes[0])

    def test_unreadable_capture_in_front_counts_as_unreadable(self):
        """Loading screen / covered game while it is the foreground window: no HP reading -> same fail-safe."""
        from msbot.observation import CaptureStatus
        fl, kb, es, clk, notes = self.walking()
        bad = dict(capture=CaptureStatus.EMPTY_FRAME, player=None, monsters=[], marker=None, **self.NO_HP)
        fl.tick(self.frame(clk, 200.5, **bad)); self.assertEqual(fl.engine.held, set())
        fl.tick(self.frame(clk, 201.6, **bad))
        self.assertFalse(fl.status.running); self.assertIn("HP unreadable", notes[0])

    def test_attack_mode_sends_no_burst_while_hp_is_unreadable(self):
        fl, kb, es, clk, notes = loop("attack")
        fl.tick(self.frame(clk, 200.0, monsters=[mon(640)], marker=(100.0, 60.0), **self.NO_HP))
        self.assertEqual(kb.events, []); self.assertEqual(fl.status.attacks, 0)
        fl.tick(self.frame(clk, 200.2, monsters=[mon(640)], marker=(100.0, 60.0)))             # readable: attacks
        self.assertEqual(fl.status.attacks, 1)

    def test_dry_run_is_unchanged(self):
        fl, kb, es, clk, notes = loop("dry_run")
        for k in range(30):                                        # 3 s unreadable: no latch, nothing sent
            fl.tick(self.frame(clk, 200.0 + 0.1 * k, monsters=[mon(900)], marker=(100.0, 60.0), **self.NO_HP))
        self.assertTrue(fl.status.running); self.assertEqual(kb.events, []); self.assertEqual(notes, [])
        self.assertIn("would walk right", fl.status.attempted)

    def test_low_hp_threshold_unchanged_and_emergency_stop_still_first(self):
        from msbot.observation import VitalObs
        self.assertEqual(CFG.min_hp_pct, 30.0)
        fl, kb, es, clk, notes = self.walking()
        fl.tick(self.frame(clk, 200.1, monsters=[mon(900)], marker=(101.0, 60.0), hp=VitalObs(30.0), hp_status=Status.OK))
        self.assertTrue(fl.status.running)                         # 30 % is not below 30 %
        fl.tick(self.frame(clk, 200.2, monsters=[mon(900)], marker=(102.0, 60.0), hp=VitalObs(29.9), hp_status=Status.OK))
        self.assertFalse(fl.status.running); self.assertIn("is below 30%", notes[0])
        fl2, kb2, es2, clk2, notes2 = self.walking()
        es2.trigger("F12")
        fl2.tick(self.frame(clk2, 200.1, monsters=[mon(900)], marker=(101.0, 60.0), **self.NO_HP))
        self.assertIn("emergency stop", fl2.status.stopped_reason); self.assertEqual(fl2.engine.held, set())


if __name__ == "__main__":
    unittest.main()
