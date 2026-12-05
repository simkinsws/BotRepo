"""H1 (2026-12-01): HP/MP recovery in the Smart Patrol session - the farm loop's own potion step (ported from the
`potions` branch) through the session's never-started FarmLoop helper and the same InputEngine (one sender).
Fake keyboards only - no real key is ever sent. Platform only; off by default; the HP safety stop unchanged."""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from test_input_owner import engine, owner_name  # noqa: E402

from msbot.farm.config import FarmConfig, load_farm  # noqa: E402
from msbot.farm.input import InputOwner  # noqa: E402
from msbot.observation import CaptureStatus, MinimapObs, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig, SessionLimits, SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
POT = replace(FarmConfig(), hp_potion_key="delete", hp_potion_pct=50.0, mp_potion_key="end", mp_potion_pct=20.0)
BLANK = np.zeros((600, 800, 3), np.uint8)
WALK = Intent("SEARCH", "right", "searching", 3)
STAND = Intent("WAIT", None, "waiting", 3)            # standing: the session's 3 s no-movement watchdog stays out


def approach(c):
    """M3.2 (was Controller.before_take_off): the activity facts the potion row reads for a jump-leg tick - its
    approach, read on its start platform."""
    a = c.activity(Intent("JUMP"))
    return a.phase == "jump approach" and a.on_platform


UNREAD = object()


def ob(t, hp=90.0, mp=80.0, player=True):
    return Observation(frame_id=int(t * 10), t=t, capture=CaptureStatus.OK, foreground=True,
                       player=PlayerObs(400.0, 450.0, (393, 390, 407, 405), 1.0, "right") if player else None,
                       player_status=Status.OK if player else Status.NOT_FOUND,
                       minimap=MinimapObs((5, 72, 200, 200), "auto"), minimap_status=Status.OK, marker=(50.0, 60.0),
                       marker_status=Status.OK, hp=None if hp is UNREAD else VitalObs(float(hp)),
                       hp_status=Status.NOT_FOUND if hp is UNREAD else Status.OK,
                       mp=None if mp is UNREAD else VitalObs(float(mp)))


def taps(kb, key):
    return sum(1 for e, k in kb.events if e == "down" and k == key)


class Rig:
    """the real SmartPatrolSession; the controller's decisions and its read position are scripted."""

    def __init__(self, cfg=POT, intents=None, loc="PLATFORM", mode="FARM", allow_attack=False, owner=None):
        self.kb, self.es, self.clk, self.eng = engine(owner)
        self.ctl = Controller(S.geojson("104040001"), cfg, SmartPatrolConfig(enabled=True, movement_only=not allow_attack))
        self.intents = list(intents or [WALK] * 400); self.loc, self.mode = loc, mode

        def tick(*a, **k):
            self.ctl.mode = self.mode
            self.ctl.last_loc = Loc(self.loc, platform=3 if self.loc == "PLATFORM" else None, x=50.0)
            return self.intents.pop(0)
        self.ctl.tick = tick
        self.ses = SmartPatrolSession(self.ctl, self.eng, self.es, None, ExecConfig(allow_attack=allow_attack),
                                      SessionLimits(max_seconds=1e9), clock=self.clk)

    def step(self, n=1, dt=0.1, age=0.0, **kw):
        out = []
        for _ in range(n):
            self.clk.t = round(self.clk.t + dt, 3)
            out.append(self.ses.tick(ob(self.clk.t - age, **kw), (2, 1, 0.9), None, image=BLANK))
        return out


class TestDefaultOff(unittest.TestCase):
    def test_no_potion_helper_and_no_new_log_fields_without_a_key(self):
        r = Rig(cfg=FarmConfig())
        recs = r.step(5, hp=40, mp=5)
        self.assertIsNone(r.ses.potion_gate); self.assertIsNone(r.ses.attack_gate)     # movement-only, as before
        self.assertNotIn("potion", recs[-1]); self.assertEqual({k for e, k in r.kb.events}, {"right"})

    def test_the_lab_profiles_farm_json_loads_unchanged_with_potions_off(self):
        f = REPO / "data_lab" / "profiles"
        files = sorted(f.glob("*/farm.json")) if f.exists() else []
        if not files:
            self.skipTest("no lab profiles")
        for p in files:
            raw = json.loads(p.read_text(encoding="utf-8")); c = load_farm(p.parent)
            for k, v in raw.items():
                if hasattr(c, k):
                    self.assertEqual(getattr(c, k), v, (p, k))       # every saved setting kept as it was
            self.assertEqual((c.hp_potion_key, c.mp_potion_key), ("", ""), p)


class TestSessionPotions(unittest.TestCase):
    def test_hp_potion_while_walking_keeps_the_walk_and_counts_on_a_later_frame(self):
        r = Rig()
        r.step(3, hp=90); self.assertEqual(r.kb.down_keys, {"right"})
        rec = r.step(1, hp=45)[0]
        self.assertEqual(taps(r.kb, "delete"), 1); self.assertEqual(r.kb.down_keys, {"right"})   # walk kept (D65)
        self.assertEqual(rec["hp_potions"], 1); self.assertIn("HP potion (delete) at 45%", rec["potion"])
        r.step(3, hp=45)                                                          # no rise yet: waiting, no 2nd tap
        self.assertEqual(taps(r.kb, "delete"), 1)
        r.step(1, hp=80)                                                          # a later frame shows the rise
        self.assertIsNone(r.ses.potion_gate._pot["hp"]); self.assertEqual(r.ses.potion_gate._pot_fails["hp"], 0)
        self.assertIsNone(r.ses.stopped)

    def test_platform_only_never_on_a_rope_climbing_jumping_or_paused(self):
        for loc, mode, intent in (("ROPE", "CLIMB", Intent("CLIMB", "up", "climbing", None)),
                                  ("PLATFORM", "JUMP", Intent("JUMP", "jump", "in the air", 3)),
                                  ("UNCERTAIN", "FARM", Intent("PAUSED", None, "position uncertain", None)),
                                  ("PLATFORM", "FARM", Intent("PAUSED", None, "calibrating", 3))):
            r = Rig(intents=[intent] * 20, loc=loc, mode=mode)
            r.step(5, hp=40)
            self.assertEqual(taps(r.kb, "delete"), 0, (loc, mode)); self.assertIsNone(r.ses.stopped)

    def test_a_pending_potion_is_still_judged_off_the_platform(self):
        r = Rig(intents=[WALK] * 2 + [Intent("CLIMB", "up", "climbing", None)] * 30)
        r.step(1, hp=90); r.step(1, hp=45)
        self.assertEqual(taps(r.kb, "delete"), 1)
        r.loc, r.mode = "ROPE", "CLIMB"
        r.step(2, hp=45); r.step(1, hp=85)                                        # risen while climbing
        self.assertIsNone(r.ses.potion_gate._pot["hp"]); self.assertEqual(r.ses.potion_gate._pot_fails["hp"], 0)
        self.assertEqual(taps(r.kb, "delete"), 1)

    def test_three_ineffective_hp_potions_latch_a_stop_with_every_key_released(self):
        r = Rig(intents=[STAND] * 200)
        for _ in range(80):
            r.step(1, dt=0.3, hp=45)
            if r.ses.stopped:
                break
        self.assertIn("HP potions in a row did not raise HP", r.ses.stopped)
        self.assertEqual(taps(r.kb, "delete"), 3); self.assertEqual(r.kb.down_keys, set())
        n = len(r.kb.events); r.step(5, hp=45)
        self.assertEqual(len(r.kb.events), n)                                     # nothing after the stop

    def test_three_ineffective_mp_potions_only_switch_mp_off(self):
        r = Rig(intents=[STAND] * 200)
        for _ in range(60):
            r.step(1, dt=0.3, hp=90, mp=10)
        self.assertIsNone(r.ses.stopped); self.assertEqual(taps(r.kb, "end"), 3)
        self.assertIn("mp", r.ses.potion_gate._pot_off); self.assertEqual(len(r.ses.potion_notes), 1)
        r.step(1, hp=45, mp=10)                                                   # HP still works
        self.assertEqual(taps(r.kb, "delete"), 1); self.assertEqual(taps(r.kb, "end"), 3)

    def test_no_potion_on_stale_missing_or_unreadable_frames(self):
        for kw in (dict(age=1.0, hp=40), dict(player=False, hp=40), dict(hp=UNREAD)):
            r = Rig()
            r.step(3, **kw)
            self.assertEqual(taps(r.kb, "delete"), 0, kw)

    def test_the_hp_safety_stop_is_unchanged_and_wins(self):
        r = Rig()
        r.step(2, hp=90); r.step(1, hp=25)
        self.assertIn("HP 25% below 30%", r.ses.stopped); self.assertEqual(taps(r.kb, "delete"), 0)
        self.assertEqual(r.kb.down_keys, set())

    def test_estop_with_a_pending_potion_sends_nothing_more(self):
        r = Rig()
        r.step(1, hp=90); r.step(1, hp=40); self.assertEqual(taps(r.kb, "delete"), 1)
        r.es.trigger("I2 test"); r.step(1, hp=40)
        self.assertIn("emergency stop", r.ses.stopped); self.assertEqual(r.kb.down_keys, set())
        n = len(r.kb.events); r.step(5, hp=40); self.assertEqual(len(r.kb.events), n)

    def test_another_owner_refuses_the_potion_and_stops_the_session(self):
        name = owner_name(); other = InputOwner(name); self.assertTrue(other.acquire())
        r = Rig(intents=[Intent("WAIT", None, "waiting", 3)] * 20, owner=InputOwner(name))
        r.step(2, hp=40)
        other.release(); r.eng.release_owner()
        self.assertEqual(r.kb.events, [])                                         # the potion key was never sent
        self.assertIn("owned by another controller", r.ses.stopped)

    def test_potions_and_attacks_share_the_one_helper_and_engine(self):
        from msbot.farm.planner import Decision, State
        from msbot.observation import MonsterObs
        m = MonsterObs("mock", 430.0, 450.0, (410, 410, 450, 450), 0.95, "left")
        d = Decision(State.ATTACK, "in range", "attack", "right", m, 30.0)
        r = Rig(intents=[Intent("ATTACK", "attack", "in range", 3, decision=d)] * 10, allow_attack=True)
        r.step(1, hp=45)
        self.assertIs(r.ses.potion_gate, r.ses.attack_gate)
        downs = [k for e, k in r.kb.events if e == "down"]
        self.assertEqual(downs[:2], ["delete", "ctrl"])                           # potion first, then the burst
        self.assertEqual(r.kb.down_keys, set())


class TestClosedLoopRecovery(unittest.TestCase):
    """the mock game with MOCK HP / MP (tests/smart_patrol_sim_vitals.py: simulator assumptions, labelled)."""

    def run_(self, farm_cfg, seconds=300, attack=False, **game_kw):
        from smart_patrol_sim_vitals import VitalsGame, run_vitals
        g = VitalsGame("104030001", 1, **game_kw)
        return run_vitals("104030001", 1, seconds, farm_cfg=farm_cfg, game=g,
                          cfg=SmartPatrolConfig(enabled=True, movement_only=not attack),
                          exec_cfg=ExecConfig(allow_attack=attack))

    def test_movement_only_hp_off_stops_on_the_guard_on_keeps_going_empty_latches(self):
        g, ctl, ses, kb, recs, truth = self.run_(FarmConfig(), contact_dmg=8.0)
        self.assertIn("below 30%", ses.early)                                   # today's behaviour, unchanged
        g, ctl, ses, kb, recs, truth = self.run_(POT, contact_dmg=8.0)
        self.assertIsNone(ses.early); self.assertGreater(len(g.drinks), 3)
        self.assertTrue(all(d[3] for d in g.drinks))                            # platform only
        self.assertEqual(ses.potion_gate._pot_fails["hp"], 0); self.assertGreater(g.min_hp, 30.0)
        g, ctl, ses, kb, recs, truth = self.run_(POT, contact_dmg=8.0, hp_stock=0)
        self.assertIn("HP potions in a row did not raise HP", ses.early)
        self.assertEqual(len(g.drinks), 3); self.assertEqual(ses.keydowns_after_stop, 0)
        self.assertEqual(ses.keys_held_after_stop, [])

    def test_mp_potions_refill_and_an_empty_stock_only_switches_mp_off(self):
        g, ctl, ses, kb, recs, truth = self.run_(POT, contact_dmg=0.0, mp_per_s=1.0)
        self.assertIsNone(ses.early); self.assertGreater(sum(1 for d in g.drinks if d[1] == "mp"), 1)
        self.assertGreater(min(t[2] for t in truth), 10.0)
        g, ctl, ses, kb, recs, truth = self.run_(POT, contact_dmg=0.0, mp_per_s=1.0, mp_stock=0)
        self.assertIsNone(ses.early); self.assertIn("mp", ses.potion_gate._pot_off)
        self.assertEqual(sum(1 for d in g.drinks if d[1] == "mp"), 3)

    def test_combat_with_hp_potions_keeps_fighting(self):
        g, ctl, ses, kb, recs, truth = self.run_(POT, attack=True, contact_dmg=15.0)   # fewer contacts in combat
        self.assertIsNone(ses.early); self.assertGreater(g.kills, 0); self.assertGreater(len(g.drinks), 0)
        self.assertTrue(all(d[3] for d in g.drinks))

    def test_configured_but_untriggered_potions_change_no_decision(self):
        a = self.run_(FarmConfig(), contact_dmg=0.0)[4]
        b = self.run_(POT, contact_dmg=0.0)[4]                                   # HP / MP never below their levels
        keys = ("state", "action", "reason", "sent", "loc", "held", "level_change")
        self.assertEqual([tuple(r.get(k) for k in keys) for r in a], [tuple(r.get(k) for k in keys) for r in b])


class TestJumpLegPotions(unittest.TestCase):
    """P-12 (2026-12-04; live MS1 batch_20261204-070255: a monster-goal drop leg walked ~2.2 s to its take-off under
    hits, HP 58 -> 29.5 %, 20 / 20 ticks only judged a potion, then the HP < 30 % stop). A jump leg's walk to its
    take-off is ordinary walking on the start platform: a potion is SENT there. Never once the leg has pressed (phase
    fly / land), never off the start platform, never on an uncertain position or a rope."""
    APPROACH = Intent("JUMP", "left", "jump leg: to the take-off interval 76.8..81.8", 3)
    AIR = Intent("JUMP", None, "jump: in the air", 3)

    def rig(self, phase, start=3, loc="PLATFORM", intent=APPROACH):
        r = Rig(intents=[intent] * 30, loc=loc, mode="JUMP")
        r.ctl.jleg, r.ctl.jphase = SimpleNamespace(start=start), phase
        return r

    def test_a_potion_while_walking_to_the_take_off_keeps_the_walk(self):
        r = self.rig("approach")
        rec = r.step(1, hp=40)[0]
        self.assertEqual(taps(r.kb, "delete"), 1); self.assertEqual(r.kb.down_keys, {"left"})
        self.assertIn("HP potion (delete) at 40%", rec["potion"]); self.assertIsNone(r.ses.stopped)

    def test_a_potion_and_an_alignment_tap_in_the_same_tick_both_go_out(self):
        r = self.rig("approach", intent=Intent("JUMP", "tap_left", "jump leg: to the take-off interval 76.8..81.8", 3))
        r.step(1, hp=40)
        self.assertEqual(taps(r.kb, "delete"), 1); self.assertEqual(taps(r.kb, "left"), 1)
        self.assertIsNone(r.ses.stopped)

    def test_never_in_the_run_up_once_pressed_off_the_start_platform_on_a_rope_or_uncertain(self):
        for phase, start, loc in (("run", 3, "PLATFORM"), ("fly", 3, "PLATFORM"), ("land", 3, "PLATFORM"),
                                  ("approach", 7, "PLATFORM"), ("approach", 3, "UNCERTAIN"), ("approach", 3, "ROPE"),
                                  (None, 3, "PLATFORM")):
            r = self.rig(phase, start, loc, self.APPROACH if phase in ("approach", "run") else self.AIR)
            recs = r.step(5, hp=40)
            self.assertEqual(taps(r.kb, "delete"), 0, (phase, start, loc))
            self.assertIn("(dry run) would drink HP potion", recs[0]["potion"], (phase, start, loc))

    @staticmethod
    def real(mid):
        from msbot import geometry_catalog as GC
        from msbot.smart_patrol import geograph
        return Controller(geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps[mid]["json"]), POT,
                          SmartPatrolConfig(enabled=True))

    @staticmethod
    def at(c, x, t, still=False, p=None, y=None):
        """one controller jump-leg tick at map x (the session sets last_loc to the same reading first)."""
        from unittest import mock
        c.last_loc = Loc("PLATFORM", platform=c.jleg.start if p is None else p, x=x, y=y)
        with mock.patch.object(c, "_marker_still", return_value=still):
            return c._jump(None, c.last_loc, None, t)

    def test_the_real_ms1_drop_leg_9_to_6_is_before_take_off_until_its_press_tick(self):
        from msbot.smart_patrol import jumps as JM
        c = self.real("107000401")
        e = next((x for x in JM.drop_edges(c.world, c.jump_px - JM.MARGIN).get(9, ())     # geometry: the edge itself
                  if x.to == 6 and x.kind == "drop"), None)
        self.assertIsNotNone(e, "the live failure's drop-through edge 9 -> 6")
        c._begin_drop(e, 9, Loc("PLATFORM", platform=9, x=107.5), 0.0, e.x)
        it = self.at(c, 107.5, 0.1)                                          # the live failure's walk back to x 79
        self.assertIn(it.action, ("left", "tap_left")); self.assertTrue(approach(c))
        x = (e.lo + e.hi) / 2
        it = self.at(c, x, 2.0)                                               # inside the interval, still moving
        self.assertIsNone(it.action); self.assertTrue(approach(c))
        for other in (Loc("PLATFORM", platform=6, x=x), Loc("UNCERTAIN", x=x), Loc("ROPE", rope=5, x=x)):
            c.last_loc = other; self.assertFalse(approach(c), other)  # approach, but not on the start
        it = self.at(c, x, 2.1, still=True)                                   # the press tick: never
        self.assertEqual(it.action, "down+jump"); self.assertFalse(approach(c))
        self.at(c, x, 2.2); self.assertFalse(approach(c))             # in the air

    def test_the_real_fsoe_side_jump_9_to_13_approach_only_never_the_run_up_or_its_press(self):
        c = self.real("100040000"); c.platform, c.height_trusted, c.walk_speed_steady = 9, True, 8.0
        e = next(x for x in c.jump_edges[9] if x.to == 13)
        tx, _ = c._side_plan(e)                                               # the running side jump (default)
        s = 1 if e.direction == "right" else -1
        c._begin_jump(e, 9, Loc("PLATFORM", platform=9, x=tx + s * 3.0), 0.0, tx)
        it = self.at(c, tx + s * 3.0, 0.1)                                    # past it: walk to the run-up start
        self.assertEqual(c.jphase, "approach"); self.assertTrue(approach(c), it.reason)
        it = self.at(c, tx - s * 1.0, 0.5)                                    # behind it: the run-up starts
        self.assertEqual(c.jphase, "run"); self.assertFalse(approach(c), it.reason)
        it = self.at(c, tx - s * 0.3, 0.6)                                    # under way, at the take-off: press
        self.assertEqual(it.action, f"{e.direction}+jump"); self.assertFalse(approach(c))

    def test_a_real_walk_off_counts_until_its_fall_shows(self):
        from msbot.smart_patrol import jumps as JM
        for mid in ("107000401", "100040000", "104040001"):
            c = self.real(mid)
            e = next((x for es in JM.drop_edges(c.world, c.jump_px - JM.MARGIN).values() for x in es
                      if x.kind == "off"), None)
            if e is None:
                continue
            c._begin_drop(e, e.start, Loc("PLATFORM", platform=e.start, x=e.x), 0.0, e.x)
            it = self.at(c, e.x, 0.1, y=50.0)                                 # walking off, still on the platform
            self.assertEqual(it.action, e.direction); self.assertTrue(approach(c), mid)
            it = self.at(c, e.x, 0.2, y=51.5)                                 # the fall shows: never
            self.assertEqual(c.jphase, "fly"); self.assertFalse(approach(c), mid)
            return
        self.skipTest("no walk-off edge in the catalog maps tried")


if __name__ == "__main__":
    unittest.main()
