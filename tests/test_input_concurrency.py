"""Concurrent actions in the input layer (D65, M1-prep): several NON-conflicting keys held together (InputEngine.hold_set),
compound executor actions, and pulses that keep their full duration. Fake keyboards only - nothing is ever sent.

Every input safety guarantee is checked again for held key SETS: emergency stop (release + refusal + timing), watchdog
(per-key lease, focus loss), input ownership, refusal of conflicting keys (fail-closed), S1 gate, release of all keys.
E-stop timing: measured (poc_readiness/estop_release_measurement.py, 50 trials) trigger -> last key-up <= 0.46 ms for
the original and the integrated layer alike; the 10 ms bound below would catch a release that waits for the next 20 ms
watchdog pass."""
import threading
import time
import unittest

from msbot.farm.input import CONFLICTS, EmergencyStop, InputEngine, InputRefused, conflicting
from msbot.smart_patrol.controller import Intent
from msbot.smart_patrol.executor import ExecConfig, Executor


class KB:
    def __init__(self, refuse=()):
        self.ev, self.down_keys, self.refuse, self.lock = [], set(), set(refuse), threading.Lock()

    def down(self, k):
        if k in self.refuse:
            raise InputRefused(f"S1: {k} refused")
        with self.lock:
            self.ev.append(("down", k, time.perf_counter())); self.down_keys.add(k)

    def up(self, k):
        with self.lock:
            self.ev.append(("up", k, time.perf_counter())); self.down_keys.discard(k)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def rig(fg=True, refuse=()):
    kb, es, clk = KB(refuse), EmergencyStop(), Clock()
    return kb, es, clk, InputEngine(kb, (lambda: fg) if not callable(fg) else fg, es, clock=clk)


class TestHeldKeySets(unittest.TestCase):
    def test_conflict_pairs(self):
        self.assertEqual(set(map(frozenset, CONFLICTS)), {frozenset({"left", "right"}), frozenset({"up", "down"})})
        self.assertIsNone(conflicting({"right", "up", "alt"})); self.assertTrue(conflicting({"left", "right"}))

    def test_holds_several_keys_and_changes_only_what_changed(self):
        kb, es, clk, e = rig()
        self.assertTrue(e.hold_set({"right", "up"}, 0.5).sent); self.assertEqual(e.held, {"right", "up"})
        n = len(kb.ev); e.hold_set({"right", "up"}, 0.5)
        self.assertEqual(len(kb.ev), n)                                   # renewal sends nothing
        e.hold_set({"up"}, 0.5)
        self.assertEqual(kb.ev[-1][:2], ("up", "right")); self.assertEqual(e.held, {"up"})

    def test_conflicting_keys_are_refused_fail_closed(self):
        kb, es, clk, e = rig(); e.hold_set({"up"}, 0.5)
        self.assertFalse(e.hold_set({"left", "right"}, 0.5).sent)
        self.assertEqual(e.held, set()); self.assertEqual(kb.down_keys, set())
        self.assertFalse(e.hold_set({"up", "down"}, 0.5).sent); self.assertEqual(kb.down_keys, set())

    def test_single_hold_is_unchanged(self):
        kb, es, clk, e = rig()
        r = e.hold("left", 0.5); self.assertEqual(r.reason, "holding (key-down sent)"); self.assertIsNotNone(r.t_down)
        self.assertEqual(e.hold("left", 0.5).reason, "holding (lease renewed)")
        e.hold("up", 0.5); self.assertEqual(e.held, {"up"})               # pressing a key releases the other

    def test_emergency_stop_releases_every_held_key_and_blocks(self):
        kb, es, clk, e = rig(); e.hold_set({"right", "up"}, 0.5)
        es.trigger("test")
        self.assertEqual(kb.down_keys, set()); self.assertEqual(e.held, set())
        self.assertFalse(e.hold_set({"left"}, 0.5).sent); self.assertFalse(e.pulse("alt", 0.05).sent)
        self.assertEqual(kb.down_keys, set())

    def test_watchdog_releases_each_expired_key_and_all_on_focus_loss(self):
        kb, es, clk, e = rig(); e.hold_set({"right", "up"}, 0.5)
        clk.t = 0.3; e.hold_set({"up", "right"}, 0.5)                    # renewed -> 0.8
        clk.t = 0.7; e.check_leases(); self.assertEqual(e.held, {"right", "up"})
        clk.t = 0.9; e.check_leases(); self.assertEqual(e.held, set())
        fg = {"v": True}
        kb, es, clk, e = rig(fg=lambda: fg["v"]); e.hold_set({"left", "up"}, 0.5)
        fg["v"] = False; e.check_leases(); self.assertEqual(kb.down_keys, set())

    def test_s1_refusal_on_any_key_releases_everything(self):
        kb, es, clk, e = rig(refuse={"up"})
        self.assertFalse(e.hold_set({"right", "up"}, 0.5).sent); self.assertEqual(kb.down_keys, set())

    def test_only_keys_pressed_by_the_engine_are_released(self):
        kb, es, clk, e = rig(); e.hold_set({"right"}, 0.5); e.release_all()
        self.assertEqual([k for ev, k, _ in kb.ev if ev == "up"], ["right"])

    def test_not_in_front_nothing_is_pressed(self):
        kb, es, clk, e = rig(fg=False)
        self.assertFalse(e.hold_set({"right", "up"}, 0.5).sent); self.assertEqual(kb.ev, [])


class TestPulses(unittest.TestCase):
    def test_pulse_keeps_its_full_duration_while_the_watchdog_runs(self):
        """was: an 80 ms jump pulse released after ~30 ms (the key had no lease; the 20 ms watchdog cut it)."""
        kb = KB(); es = EmergencyStop(); e = InputEngine(kb, lambda: True, es); e.start_watchdog(0.02)
        try:
            e.hold_set({"right", "up"}, 0.5); e.pulse("alt", 0.08)
        finally:
            e.stop_watchdog()
        d = [t for ev, k, t in kb.ev if k == "alt" and ev == "down"][0]
        ups = [t for ev, k, t in kb.ev if k == "alt" and ev == "up"]
        self.assertGreaterEqual((ups[0] - d) * 1000, 75); self.assertEqual(len(ups), 1)

    def test_pulse_of_a_held_or_conflicting_key_is_refused(self):
        kb, es, clk, e = rig(); e.hold_set({"up"}, 0.5)
        self.assertFalse(e.pulse("up", 0.05).sent); self.assertFalse(e.pulse("down", 0.05).sent)
        self.assertEqual(e.held, {"up"})

    def test_estop_during_a_pulse_releases_everything_within_10_ms(self):
        for _ in range(20):
            kb, es, clk, e = rig(); e.hold_set({"right", "up"}, 0.5)
            t0 = {}
            threading.Timer(0.02, lambda: (t0.setdefault("t", time.perf_counter()), es.trigger("test"))).start()
            r = e.pulse("alt", 0.4)
            self.assertEqual(r.reason, "interrupted by emergency stop")
            end = time.perf_counter() + 0.05
            while kb.down_keys and time.perf_counter() < end:
                time.sleep(0.0005)
            self.assertEqual(kb.down_keys, set())
            last_up = max(t for ev, k, t in kb.ev if ev == "up")
            self.assertLess((last_up - t0["t"]) * 1000, 10)

    def test_estop_releases_held_keys_within_10_ms(self):
        for keys in ({"up"}, {"right", "up"}):
            kb, es, clk, e = rig(); e.hold_set(keys, 0.5)
            t0 = time.perf_counter(); es.trigger("test")
            self.assertEqual(kb.down_keys, set())
            self.assertLess((max(t for ev, k, t in kb.ev if ev == "up") - t0) * 1000, 10)


class TestCompoundExecutor(unittest.TestCase):
    def ex(self):
        kb, es, clk, e = rig(); return kb, clk, e, Executor(e, ExecConfig(), clk)

    def test_walk_up_and_jump_together_with_the_jump_rate_limit(self):
        kb, clk, e, x = self.ex()
        x.apply(Intent("CLIMB", "right+up+jump")); self.assertEqual(e.held, {"right", "up"})
        jumps = lambda: [k for ev, k, _ in kb.ev if ev == "down"].count("alt")          # noqa: E731
        self.assertEqual(jumps(), 1)
        x.apply(Intent("CLIMB", "right+up+jump")); self.assertEqual(jumps(), 1)
        clk.t = 1.0; x.apply(Intent("CLIMB", "right+up+jump")); self.assertEqual(jumps(), 2)
        x.apply(Intent("CLIMB", "up")); self.assertEqual(e.held, {"up"})

    def test_single_actions_are_unchanged(self):
        kb, clk, e, x = self.ex()
        x.apply(Intent("TRAVEL", "left")); self.assertEqual(e.held, {"left"})
        x.apply(Intent("TRAVEL", "right")); self.assertEqual(e.held, {"right"})
        x.apply(Intent("CLIMB", "jump_up")); self.assertEqual(e.held, {"up"})

    def test_paused_releases_everything_and_conflicts_or_unknown_tokens_release(self):
        kb, clk, e, x = self.ex()
        x.apply(Intent("TRAVEL", "right+up")); x.apply(Intent("PAUSED")); self.assertEqual(e.held, set())
        x.apply(Intent("TRAVEL", "left+right")); self.assertEqual(kb.down_keys, set())
        x.apply(Intent("TRAVEL", "right+up")); x.apply(Intent("TRAVEL", "right+fly")); self.assertEqual(kb.down_keys, set())

    def test_attack_stays_suppressed_unless_authorised(self):
        kb, clk, e, x = self.ex()
        self.assertIn("suppressed", x.apply(Intent("TRAVEL", "right+attack")))
        self.assertNotIn("ctrl", [k for ev, k, _ in kb.ev])


if __name__ == "__main__":
    unittest.main()
