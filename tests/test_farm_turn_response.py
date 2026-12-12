"""F-1 (owner-approved 2026-12-12; S6, Henesys Hunting Ground II): a run of turn taps whose facing READING never changed
is accepted as taken by the game ONLY on the run's own evidence - the raw minimap marker moved the tapped way by a
tap-sized amount in tap-sized steps on the same floor, with HP readable and steady (never below the run's highest
reading) and no HP potion sent or pending, judged on every observation the gate saw during the run; and at most once
per target until a burst is sent. Every other case latches the existing 'character does not turn' stop unchanged. The
acceptance's note is APPENDED to the burst / interval text (the session checks find bursts by the 'attack burst'
prefix). FAKE keyboard only (tests.test_farm_input): no real key is ever pressed."""
import unittest
from dataclasses import replace

from msbot.farm import loop as L
from msbot.farm.planner import Decision, State
from msbot.observation import MinimapObs, VitalObs
from tests.test_farm_input import CFG, at, ev, loop
from tests.test_farm_planner import ME, mon

LEFT = replace(ME, facing="left")         # S6: the head template kept reading 'left' at one spot
RECT = (10, 20, 210, 120)
TARGET = 650.0                            # +50 screen px right of the character: in reach, the taps go right
S6 = (65.5, 66.5, 67.5, 67.5)             # marker x at taps 1-3 and at the judged observation: +2.0 px right
STOP = "3 turn taps did not turn the character right (still facing left) - the game may not accept the input; stopped"
NOTE = "; facing reading unreliable (taps moved the marker +2.0 px right, HP steady)"
MAX_BURSTS = ("1 attack bursts and stump is still there (dx +50 px) - attacks seem to have no effect (wrong attack "
              "key? not accepted by the game?); stopped")       # the max_bursts_per_target latch, unchanged by F-1


def frame(x=65.5, y=60.0, hp=70.8, player=LEFT, rect=RECT):
    return dict(monsters=[mon(TARGET)], player=player, marker=None if x is None else (x, y),
                hp=None if hp is None else VitalObs(hp), minimap=None if rect is None else MinimapObs(rect, "auto"))


def run(frames, cfg=CFG, dt=0.2):
    """The farm loop's own path (tick -> planner -> gate), one observation per frame."""
    fl, kb, es, clk, notes = loop("attack", cfg=cfg)
    for f in frames:
        if fl.status.running:
            fl.tick(at(clk, f, dt=dt))
    return fl, kb, notes, clk


def gate(fl, clk, f, dt=0.2):
    """Smart Patrol's path: the executor calls the gate directly (executor.py: attack_gate._attack)."""
    o = at(clk, f, dt=dt)
    d = fl.planner.decide(o, clk.t, False, facing=fl._facing(o))
    return fl._attack(o, d, "attack")


class TestS6FalseStop(unittest.TestCase):
    def test_taps_that_moved_the_marker_with_hp_steady_are_taken(self):
        fl, kb, notes, _ = run([frame(x) for x in S6])
        self.assertTrue(fl.status.running, notes)
        self.assertEqual(ev(kb).count(("down", "right")), 3)                 # no 4th tap
        self.assertEqual(ev(kb)[-2:], [("down", "ctrl"), ("up", "ctrl")])    # the next key is the attack
        self.assertEqual(fl.status.facing_assumed, 1); self.assertEqual(fl.status.attacks, 1)
        text = fl.status.attempted                                           # the burst prefix the checks look for
        self.assertTrue(text.startswith("attack burst 1 on stump: sent"), text)
        self.assertTrue(text.endswith(NOTE), text)
        self.assertEqual(fl.snapshot().facing_assumed, 1)
        self.assertEqual(notes, [])

    def test_genuine_input_failure_latches_unchanged(self):
        fl, kb, notes, _ = run([frame(65.5)] * 4)
        self.assertFalse(fl.status.running)
        self.assertEqual(notes, [STOP]); self.assertEqual(fl.status.attempted, "stopped: character does not turn")
        self.assertEqual(ev(kb).count(("down", "right")), 3); self.assertNotIn(("down", "ctrl"), ev(kb))
        self.assertEqual(fl.status.facing_assumed, 0)


class TestEachRejectionAloneLatches(unittest.TestCase):
    def latches(self, frames, cfg=CFG, dt=0.2):
        fl, kb, notes, _ = run(frames, cfg=cfg, dt=dt)
        self.assertFalse(fl.status.running)
        self.assertEqual(notes, [STOP]); self.assertEqual(fl.status.attempted, "stopped: character does not turn")
        self.assertEqual(ev(kb).count(("down", "right")), 3); self.assertNotIn(("down", "ctrl"), ev(kb))
        self.assertEqual(fl.status.facing_assumed, 0)

    def test_hp_drop_knock_back_with_damage(self):
        self.latches([frame(65.5), frame(67.5), frame(69.5, hp=64.0), frame(71.5, hp=64.0)])   # +6 px, damage
        self.latches([frame(x, hp=h) for x, h in zip(S6, (70.8, 70.8, 66.0, 70.8))])           # a dip mid-run
        self.latches([frame(x, hp=h) for x, h in zip(S6, (70.8, 70.8, 70.8, 70.2))])           # 0.6 below at the end

    def test_hp_below_the_runs_highest_reading_after_a_rise(self):
        # regeneration (or a potion landing) lifts HP during the run, then a hit takes it back to about the first
        # tap's value: never below the first reading, but 0.6 below the run's highest
        self.latches([frame(x, hp=h) for x, h in zip(S6, (70.0, 71.0, 70.4, 70.4))])
        fl, kb, notes, _ = run([frame(x, hp=h) for x, h in zip(S6, (70.0, 71.0, 70.6, 70.6))])  # 0.4 below: taken
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)

    def test_hp_potion_during_the_run(self):
        cfg = replace(CFG, hp_potion_key="delete", hp_potion_pct=75.0)      # 70.8 < 75: one potion, judged at 1.5 s
        self.latches([frame(x) for x in S6], cfg=cfg, dt=0.6)               # a 2nd potion goes out before the judgement
        fl, kb, notes, _ = run([frame(x) for x in S6], dt=0.6)              # the same run without potions: taken
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)

    def test_hp_potion_sent_just_before_the_first_tap(self):
        # the review's trace: the potion goes out on tick 1 (45 < 50), then tap 1 on the same tick; the potion lands
        # (75) and a 5-point hit follows (70) - never below the first tap's 45, and no potion sent during the run
        cfg = replace(CFG, hp_potion_key="delete", hp_potion_pct=50.0)
        self.latches([frame(x, hp=h) for x, h in zip(S6, (45.0, 75.0, 70.0, 70.0))], cfg=cfg)

    def test_hp_potion_still_pending_with_hp_flat(self):
        # the potion went out before the first tap and the bar has not moved yet (judged only after potion_check_s):
        # HP flat and no potion sent during the run - the pending potion alone is no evidence
        cfg = replace(CFG, hp_potion_key="delete", hp_potion_pct=50.0)
        self.latches([frame(x, hp=45.0) for x in S6], cfg=cfg)

    def test_marker_missing_at_the_first_tap_or_at_the_judgement(self):
        self.latches([frame(None), frame(66.5), frame(67.5), frame(67.5)])
        self.latches([frame(65.5), frame(66.5), frame(67.5), frame(None)])

    def test_marker_moved_the_other_way(self):
        self.latches([frame(x) for x in (65.5, 64.5, 63.5, 63.5)])

    def test_marker_moved_vertically(self):
        self.latches([frame(65.5), frame(66.5), frame(67.5, y=61.0), frame(67.5, y=61.0)])
        self.latches([frame(65.5), frame(66.5), frame(67.5, y=59.0), frame(67.5, y=59.0)])

    def test_more_than_three_px_per_tap(self):
        self.latches([frame(x) for x in (65.5, 69.5, 73.5, 75.5)])           # +10 px > 3 x 3

    def test_a_single_push_between_two_observations(self):
        self.latches([frame(x) for x in (65.5, 65.5, 65.5, 73.5)])           # +8 px <= 3 x 3 net, but in one step

    def test_a_hop_between_the_ends(self):
        self.latches([frame(65.5), frame(66.5), frame(67.5, y=58.5), frame(67.5, y=60.0)])   # back on the floor

    def test_less_than_one_px(self):
        self.latches([frame(x) for x in (65.5, 65.5, 66.0, 66.0)])           # +0.5 px

    def test_the_one_px_boundary(self):
        fl, kb, notes, _ = run([frame(x) for x in (65.5, 66.0, 66.5, 66.5)])  # exactly +1.0 px: taken
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)
        self.latches([frame(x) for x in (65.5, 66.0, 66.4, 66.4)])           # +0.9 px

    def test_minimap_rectangle_changed(self):
        self.latches([frame(65.5), frame(66.5), frame(67.5), frame(67.5, rect=(12, 20, 212, 120))])

    def test_marker_missing_or_rectangle_changed_only_mid_run(self):
        # review re-check m-1: every sample of the run is evidence, not only the first tap and the judgement
        self.latches([frame(65.5), frame(None), frame(67.5), frame(67.5)])
        self.latches([frame(65.5), frame(66.5, rect=(12, 20, 212, 120)), frame(67.5), frame(67.5)])

    def test_run_longer_than_three_seconds(self):
        self.latches([frame(x) for x in S6], dt=1.1)                          # first tap's frame -> judged: 3.3 s
        fl, kb, notes, _ = run([frame(x) for x in S6], dt=0.9)               # 2.7 s: taken
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)


class TestSmartPatrolPath(unittest.TestCase):
    """Smart Patrol's executor calls the gate itself. In production BOTH callers (the farm loop's tick and the executor,
    combat sessions) pause on an unreadable foreground HP BEFORE the gate (D47), so an unreadable HP at a gate call of
    an open run is reached only by a direct gate call like these: a defence-in-depth rule."""

    def test_one_unreadable_hp_at_a_direct_gate_call_spoils_the_run(self):
        fl, kb, es, clk, notes = loop("attack")
        texts = [gate(fl, clk, frame(x, hp=h)) for x, h in zip(S6, (70.8, None, 70.8, 70.8))]
        self.assertEqual(texts[-1], "stopped: character does not turn"); self.assertEqual(notes, [STOP])
        self.assertEqual(ev(kb).count(("down", "right")), 3)                 # the taps themselves are unchanged

    def test_the_same_path_with_hp_readable_is_taken(self):
        fl, kb, es, clk, notes = loop("attack")
        texts = [gate(fl, clk, frame(x)) for x in S6]
        self.assertTrue(fl.status.running, notes)
        self.assertTrue(texts[-1].startswith("attack burst 1 on stump: sent"), texts[-1])
        self.assertTrue(texts[-1].endswith(NOTE), texts[-1])

    def test_an_hp_potion_pending_at_a_later_gate_call_spoils_the_run(self):
        # the session's potion step (the same helper object, executor.py) sends a potion between two taps; _pot['hp']
        # is set as _potions sets it, the potion counter is left alone here to isolate the pending rule
        fl, kb, es, clk, notes = loop("attack")
        texts = [gate(fl, clk, frame(S6[0]))]
        fl._pot["hp"] = [clk.t, 70.8, 70.8]
        texts += [gate(fl, clk, frame(x)) for x in S6[1:]]
        self.assertEqual(texts[-1], "stopped: character does not turn"); self.assertEqual(notes, [STOP])
        self.assertEqual(ev(kb).count(("down", "right")), 3)

    def test_a_run_that_began_with_a_tap_the_other_way_is_no_evidence(self):
        # the only reachable mixed run: its first tap came from the swing-pose override (facing right, reading
        # 'left', target left), the next ones go right; +2.0 px right with HP steady would otherwise be taken
        fl, kb, es, clk, notes = loop("attack", cfg=replace(CFG, turn_commit_s=0.1, turn_after_burst_s=0.0))
        dec = lambda side: Decision(State.ATTACK, "test", action="attack", direction=side, target=mon(TARGET),
                                    dx=TARGET - 600.0)
        fl._attack(at(clk, frame(65.5, player=ME)), dec("right"), "attack")              # burst right
        for x, side in zip(S6, ("left", "right", "right", "right")):
            fl._attack(at(clk, frame(x), dt=0.2), dec(side), "attack")
        self.assertEqual([k for k in ev(kb) if k[0] == "down"],
                         [("down", "ctrl"), ("down", "left"), ("down", "right"), ("down", "right")])
        self.assertFalse(fl.status.running); self.assertEqual(notes, [STOP])
        self.assertEqual(fl.status.facing_assumed, 0)


class TestRecognitionIsNotEvidence(unittest.TestCase):
    def test_screen_x_moving_the_tapped_way_with_the_marker_still_latches(self):
        fl, kb, notes, _ = run([frame(65.5, player=replace(LEFT, x=px)) for px in (600.0, 610.0, 620.0, 630.0)])
        self.assertFalse(fl.status.running); self.assertEqual(notes, [STOP])

    def test_screen_x_jumping_wildly_with_marker_evidence_is_taken(self):
        screen = (600.0, 625.0, 590.0, 620.0)                                # target at 650: always right, in reach
        fl, kb, notes, _ = run([frame(x, player=replace(LEFT, x=px)) for x, px in zip(S6, screen)])
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)


class TestEachAcceptanceNeedsItsOwnRun(unittest.TestCase):
    def test_second_run_without_marker_movement_latches(self):
        frames = [frame(x) for x in S6]
        fl, kb, es, clk, notes = loop("attack")
        for f in frames:
            fl.tick(at(clk, f, dt=0.2))
        self.assertEqual(fl.status.facing_assumed, 1)
        fl.tick(at(clk, frame(67.5), dt=1.5))           # swing pose and assumed facing over: 'left' again -> run 2
        for _ in range(3):
            if fl.status.running:
                fl.tick(at(clk, frame(67.5), dt=0.2))
        self.assertFalse(fl.status.running); self.assertEqual(notes, [STOP])
        self.assertEqual(ev(kb).count(("down", "right")), 6); self.assertEqual(ev(kb).count(("down", "ctrl")), 1)
        self.assertEqual(fl.status.facing_assumed, 1)

    def test_assumed_facing_expires_after_attack_pose_s_without_a_burst(self):
        cfg = replace(CFG, attack_interval_s=3.0)       # the acceptance falls inside the interval: no burst follows
        fl, kb, es, clk, notes = loop("attack", cfg=cfg)
        fl.tick(at(clk, frame(65.5, player=ME), dt=0.2))                     # read right: burst right
        self.assertEqual(fl.status.attacks, 1)
        fl.tick(at(clk, frame(65.5), dt=1.1))                                # reads 'left' after the swing: tap 1
        for x in S6[1:]:
            fl.tick(at(clk, frame(x), dt=0.2))
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)
        self.assertEqual(fl.status.attempted, "attack interval (3.00s) - next burst soon" + NOTE)
        self.assertEqual(fl.status.attacks, 1)
        t_acc = clk.t
        clk.t = t_acc + cfg.attack_pose_s - 0.05
        self.assertEqual(fl._facing(at(clk, frame(67.5), dt=0.0)), "right")
        clk.t = t_acc + cfg.attack_pose_s + 0.05
        self.assertEqual(fl._facing(at(clk, frame(67.5), dt=0.0)), "left")

    def test_a_walk_ends_the_assumed_facing(self):
        cfg = replace(CFG, attack_interval_s=3.0, engage_hold_s=0.05)     # no engagement hold: the walk comes at once
        fl, kb, es, clk, notes = loop("attack", cfg=cfg)
        fl.tick(at(clk, frame(65.5, player=ME), dt=0.2))
        fl.tick(at(clk, frame(65.5), dt=1.1))
        for x in S6[1:]:
            fl.tick(at(clk, frame(x), dt=0.2))
        self.assertEqual(fl.status.facing_assumed, 1)
        o = at(clk, dict(frame(67.5), monsters=[mon(900)]), dt=0.1)        # out of reach: the bot walks right
        fl.tick(o)
        self.assertEqual(fl.engine.held, {"right"})
        self.assertIsNone(fl._assumed); self.assertEqual(fl._facing(o), "left")   # within attack_pose_s


class TestOneAcceptancePerTargetUntilABurst(unittest.TestCase):
    RUN2 = (67.5, 68.5, 69.5, 69.5)                     # a second run with its own fresh evidence: +2.0 px right

    def test_a_second_acceptance_without_a_burst_in_between_latches(self):
        cfg = replace(CFG, attack_interval_s=3.0)       # the first acceptance falls inside the interval: no burst
        fl, kb, es, clk, notes = loop("attack", cfg=cfg)
        fl.tick(at(clk, frame(65.5, player=ME), dt=0.2))                     # read right: burst right
        fl.tick(at(clk, frame(65.5), dt=1.1))                                # reads 'left' after the swing: tap 1
        for x in S6[1:]:
            fl.tick(at(clk, frame(x), dt=0.2))
        self.assertEqual(fl.status.facing_assumed, 1); self.assertEqual(fl.status.attacks, 1)
        fl.tick(at(clk, frame(self.RUN2[0]), dt=1.1))                        # assumed facing over: run 2, tap 1
        for x in self.RUN2[1:]:
            if fl.status.running:
                fl.tick(at(clk, frame(x), dt=0.2))
        self.assertFalse(fl.status.running); self.assertEqual(notes, [STOP])
        self.assertEqual(fl.status.attempted, "stopped: character does not turn")
        self.assertEqual(ev(kb).count(("down", "right")), 6); self.assertEqual(ev(kb).count(("down", "ctrl")), 1)
        self.assertEqual(fl.status.facing_assumed, 1)

    def test_a_burst_sent_after_the_acceptance_allows_the_next_one(self):
        fl, kb, es, clk, notes = loop("attack")
        for x in S6:
            fl.tick(at(clk, frame(x), dt=0.2))
        self.assertEqual(fl.status.facing_assumed, 1); self.assertEqual(fl.status.attacks, 1)   # the burst went out
        fl.tick(at(clk, frame(self.RUN2[0]), dt=1.5))   # swing pose and assumed facing over: 'left' again -> run 2
        for x in self.RUN2[1:]:
            fl.tick(at(clk, frame(x), dt=0.2))
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 2)
        self.assertEqual(fl.status.attacks, 2)

    def test_a_target_change_allows_the_next_one(self):
        fl, kb, es, clk, notes = loop("attack")
        fl._accept_used = True                          # as left by an acceptance with no burst since
        for x in S6:
            fl.tick(at(clk, frame(x), dt=0.2))          # the first gate call sees a new target (_atk_x None)
        self.assertTrue(fl.status.running, notes); self.assertEqual(fl.status.facing_assumed, 1)
        fl._accept_used = True
        fl._reset_attack()
        self.assertFalse(fl._accept_used)

    def test_max_bursts_per_target_still_latches_unchanged_after_an_acceptance(self):
        fl, kb, es, clk, notes = loop("attack", cfg=replace(CFG, max_bursts_per_target=1))
        fl.tick(at(clk, frame(65.5, player=ME), dt=0.2))                     # read right: burst 1 (the limit)
        fl.tick(at(clk, frame(65.5), dt=1.1))                                # reads 'left' after the swing: tap 1
        for x in S6[1:]:
            fl.tick(at(clk, frame(x), dt=0.2))                               # accepted, then the burst limit
        self.assertEqual(fl.status.facing_assumed, 1)
        self.assertFalse(fl.status.running); self.assertEqual(notes, [MAX_BURSTS])
        self.assertEqual(fl.status.attempted, "stopped: attacks have no visible effect")
        self.assertEqual(ev(kb).count(("down", "ctrl")), 1)


class TestConstants(unittest.TestCase):
    def test_provisional_values(self):
        self.assertEqual((L.TURN_MOVE_MIN_PX, L.TURN_MOVE_MAX_PER_TAP_PX, L.TURN_DY_MAX_PX, L.TURN_HP_TOL,
                          L.TURN_RUN_MAX_S), (1.0, 3.0, 0.5, 0.5, 3.0))


if __name__ == "__main__":
    unittest.main()
