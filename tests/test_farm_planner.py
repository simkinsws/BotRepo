"""Phase 2 Gate A: deterministic planner (pure logic on Observations) + replay of the real 896-frame session."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from msbot.config import MonsterConfig, Profile
from msbot.farm.config import FarmConfig
from msbot.farm.planner import Planner, State, decide
from msbot.observation import CaptureStatus, MonsterObs, Observation, PlayerObs, Status, VitalObs
from msbot.smart_patrol import session_checks as SC

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from replay_planner import check_invariants, replay  # noqa: E402

CFG = FarmConfig(attack_range_px=70, platform_tol_px=20)
ME = PlayerObs(x=600.0, feet_y=544.0, box=(593, 484, 608, 499), confidence=1.0, facing="right")


def mon(x, feet=544.0, name="stump"):
    return MonsterObs(name=name, x=float(x), feet_y=float(feet), box=(x - 5, feet - 44, x + 5, feet - 34),
                      confidence=0.98, facing="left")


def obs(monsters=(), player=ME, fresh=True, t=10.0, marker=(100.0, 60.0), **kw):
    base = dict(frame_id=1, t=t, capture=CaptureStatus.OK, frame_size=(1366, 768), foreground=True, player=player,
                player_status=Status.OK if player else Status.NOT_FOUND, monsters=tuple(monsters),
                monsters_status=Status.OK, monsters_fresh=fresh, monsters_frame_id=1, monsters_age_s=0.0 if fresh else 0.1,
                marker=marker, marker_status=Status.OK if marker else Status.NOT_FOUND,
                hp=VitalObs(100.0), hp_status=Status.OK)    # a normal frame has a readable HP (D47: input needs it)
    base.update(kw)
    return Observation(**base)


NOW = 10.05


class TestPauses(unittest.TestCase):
    def test_every_unsafe_condition_pauses_without_action(self):
        cases = {
            "emergency": (obs([mon(650)]), True),
            "stale": (obs([mon(650)], t=9.0), False),
            "not in front": (obs([mon(650)], foreground=False), False),
            "character not found": (obs([mon(650)], player=None, player_detail="full-frame search throttled"), False),
            "capture": (obs([mon(650)], capture=CaptureStatus.WINDOW_MINIMIZED), False),
            "monsters NOT_CONFIGURED": (obs([], monsters_status=Status.NOT_CONFIGURED), False),
        }
        for want, (o, estop) in cases.items():
            d = decide(o, CFG, NOW, estop)
            self.assertEqual(d.state, State.PAUSED, want); self.assertIsNone(d.action, want)
            self.assertIn(want.split()[0], d.reason, want)
        d = decide(obs([mon(650)], marker=None), replace(CFG, left_bound=10.0), NOW)       # bounds need the marker
        self.assertEqual(d.state, State.PAUSED); self.assertIn("minimap", d.reason)

    def test_cached_monsters_never_cause_an_action(self):
        d = decide(obs([mon(650)], fresh=False), CFG, NOW)
        self.assertEqual(d.state, State.WAIT); self.assertIsNone(d.action); self.assertIn("cached", d.reason)

    def test_cached_list_bar_attack_needs_a_current_frame(self):
        """K1 case B (2026-12-06, K1_ALIGNMENT_PROPOSAL.md) relies on this: on a cached list only an HP bar within
        attack reach counts, and only on a frame at most max_obs_age_s old (older: WAIT; older than stale_pause_s:
        PAUSED). The ATTACK reason is the text session_checks.BAR_REASON parses."""
        bar = (mon(631, name="HP bar"),)
        ok = decide(obs([], fresh=False, t=NOW - CFG.max_obs_age_s + 0.01, monster_bars=bar), CFG, NOW)
        self.assertEqual((ok.state, ok.action), (State.ATTACK, "attack"))
        m = SC.BAR_REASON.match(ok.reason)
        self.assertIsNotNone(m, ok.reason); self.assertEqual((m.group(1), m.group(2)), ("31", "70"))
        old = decide(obs([], fresh=False, t=NOW - CFG.max_obs_age_s - 0.01, monster_bars=bar), CFG, NOW)
        self.assertEqual(old.state, State.WAIT); self.assertIsNone(old.action)
        stale = decide(obs([], fresh=False, t=NOW - CFG.stale_pause_s - 0.01, monster_bars=bar), CFG, NOW)
        self.assertEqual(stale.state, State.PAUSED); self.assertIsNone(stale.action)
        far = decide(obs([], fresh=False, monster_bars=(mon(671, name="HP bar"),)), CFG, NOW)   # 71 > 70 px
        self.assertEqual(far.state, State.WAIT); self.assertIsNone(far.action); self.assertIn("cached", far.reason)


class TestTargeting(unittest.TestCase):
    def test_other_platform_ignored_nearest_chosen_range_respected(self):
        d = decide(obs([mon(620, feet=470), mon(900), mon(450)]), CFG, NOW)    # 620 is on a platform above
        self.assertEqual((d.state, d.action), (State.APPROACH, "left")); self.assertEqual(d.target.x, 450)
        d = decide(obs([mon(660), mon(530)]), CFG, NOW)                         # 60 px right, 70 px left
        self.assertEqual((d.state, d.direction), (State.ATTACK, "right")); self.assertEqual(d.dx, 60)
        d = decide(obs([mon(671)]), CFG, NOW)
        self.assertEqual(d.state, State.APPROACH)                               # 71 > 70: not in range
        d = decide(obs([mon(600, feet=500)]), CFG, NOW)
        self.assertEqual(d.state, State.WAIT); self.assertIn("no monster on this platform", d.reason)

    def test_boundaries_stop_movement(self):
        cfg = replace(CFG, left_bound=100.0, right_bound=180.0)
        d = decide(obs([mon(300)], marker=(100.0, 60.0)), cfg, NOW)       # beyond the left boundary: not a target
        self.assertEqual(d.state, State.WAIT); self.assertIsNone(d.action); self.assertIn("no monster", d.reason)
        d = decide(obs([mon(900)], marker=(180.5, 60.0)), cfg, NOW)       # beyond the right boundary: not a target
        self.assertEqual(d.state, State.WAIT); self.assertIsNone(d.action); self.assertIn("no monster", d.reason)
        d = decide(obs([mon(630)], marker=(180.5, 60.0)), cfg, NOW)
        self.assertEqual(d.state, State.ATTACK)                                 # attacking at a boundary is fine

    def test_engaged_target_in_hit_animation_is_held_not_abandoned(self):
        # regression (Gate A replay, frames 285-299): the stump being hit vanished and a far one was approached
        pl = Planner(CFG)
        self.assertEqual(pl.decide(obs([mon(650), mon(1200)], t=10.0), 10.01).state, State.ATTACK)
        d = pl.decide(obs([mon(1200)], t=10.5), 10.51)
        self.assertEqual(d.state, State.WAIT); self.assertIsNone(d.action); self.assertIn("holding", d.reason)
        d = pl.decide(obs([mon(1200)], t=11.2), 11.21)
        self.assertEqual(d.state, State.APPROACH)                               # hold expired after engage_hold_s
        pl.decide(obs([mon(650)], t=12.0), 12.01)
        pl.decide(obs([mon(650)], player=None, t=12.1), 12.11)                   # a pause ends the engagement
        self.assertEqual(pl.decide(obs([mon(1200)], t=12.2), 12.21).state, State.APPROACH)

    def test_monster_right_beside_the_reach_is_followed_not_waited_for(self):
        # 24 Nov recordings: the knocked-back target (or the next one) 80-110 px away - the bot stood 0.7-0.9 s
        pl = Planner(CFG)
        self.assertEqual(pl.decide(obs([mon(650)], t=10.0), 10.01).state, State.ATTACK)
        d = pl.decide(obs([mon(600 + CFG.attack_range_px + CFG.follow_px - 5)], t=10.3), 10.31)
        self.assertEqual(d.state, State.APPROACH); self.assertEqual(d.action, "right")
        d = pl.decide(obs([mon(600 + CFG.attack_range_px + CFG.follow_px + 30)], t=10.5), 10.51)
        self.assertEqual(d.state, State.WAIT); self.assertIn("holding", d.reason)      # farther: still held
        d = pl.decide(obs([mon(600 - CFG.attack_range_px - 20)], t=10.6), 10.61)
        self.assertEqual(d.state, State.WAIT); self.assertIn("holding", d.reason)      # other side: still held


FIX = Path(__file__).parent / "fixtures" / "live" / "session_20261121-204904.jsonl.gz"


@unittest.skipUnless(FIX.exists(), "session fixture missing")
class TestReplayRealSession(unittest.TestCase):
    def test_896_real_frames_violate_no_safety_rule(self):
        prof = Profile(name="perion_live", monsters=(MonsterConfig("blue_snail", feet_offset=32),
                                                     MonsterConfig("dark_stump", feet_offset=44)))
        pairs = replay(FIX, prof, CFG)
        self.assertEqual(len(pairs), 896)
        self.assertEqual(check_invariants(pairs, CFG), [])
        states = {s: sum(d.state == s for _, d in pairs) for s in State}
        self.assertGreater(states[State.ATTACK], 30); self.assertGreater(states[State.APPROACH], 100)
        self.assertEqual(sum(d.reason.startswith("game window is not in front") for _, d in pairs), 207)


if __name__ == "__main__":
    unittest.main()


class TestSlopes(unittest.TestCase):
    """Live feedback: monsters just up/down a slope were ignored ('no monster on this platform')."""

    def test_height_allowance_grows_with_distance_and_is_capped(self):
        d = decide(obs([mon(900, feet=544 - 60)]), CFG, NOW)              # 300 px away, 60 px up the slope
        self.assertEqual(d.state, State.APPROACH)
        d = decide(obs([mon(630, feet=544 - 60)]), CFG, NOW)              # 30 px away, 60 px higher: other platform
        self.assertEqual(d.state, State.WAIT); self.assertIn("no monster on this platform", d.reason)
        d = decide(obs([mon(1100, feet=544 - 88)]), CFG, NOW)             # never beyond max_platform_dy_px (ledge)
        self.assertEqual(d.state, State.WAIT)

    def test_attack_needs_the_monster_close_in_height_too(self):
        d = decide(obs([mon(660, feet=544 - 30)]), CFG, NOW)
        self.assertEqual(d.state, State.ATTACK)
        d = decide(obs([mon(700, feet=544 - 45)]), CFG, NOW)              # dx 100 -> allowed 55, attack only <= 40
        self.assertEqual(d.state, State.APPROACH)
