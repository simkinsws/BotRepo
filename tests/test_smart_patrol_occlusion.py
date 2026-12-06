"""P-10: the Occlusion Recovery Manager (msbot/smart_patrol/occlusion.py; switch SmartPatrolConfig.located_walk, OFF by
default; user-approved architecture 2026-12-04; M2.2: its ladder runs in the controller's recovery episode). Offline
only: the real controller with a stand-in position reading for the ladder's own rules (driven through the executor's
one call path), the mock game with the real InputEngine on a FAKE keyboard, and open-loop replays of recorded P-10-class
stops. No real key is ever sent.

Covered: the 3 s budget (the character-loss stop itself is unchanged); the authorization table (walks, 'down' only as
rung C; never up, a jump, a tap, an attack or a compound); the ladder (no key while the marker moves; rung A / B bounded
by time, by no movement and by the platform's turn margin; a side with no room is skipped; 'down' only after BOTH walks
ran without moving, held only while the marker moves down; then no key; no 'down' after a walk that fell or answered
'unknown'; the table's 'down' permission lives only while rung C runs); ONE budget count per occlusion (the LOCATED
cycle replaces an interrupted M1 cycle, counted at the reassessment; no key once the budget is used, never a latch on a
LOCATED tick); the reassessment runs only after a rung acted;
a MISSING tick ends the LOCATED run; brief gaps in travel / climb legs are decision-identical to the switch off (same
keys, same climbs, same verification); a climb arrival reached while hidden is never verified; an interrupted travel /
climb / jump leg is given up through the existing paths (a rope interrupted twice is avoided for the session); the
recorded MS1 TRAVEL stop and the FSoE patrol stop: the ORM acts inside the 3 s, only authorized keys, the stop moment is
unchanged (MS1 CLIMB and patrol stops: test_smart_patrol_located.TestRecordedStops). M6 (P-10c): hidden before the first
platform - walk rungs A / B only (A toward the start-up walk's side), never 'down'; no first platform confirmed on a
LOCATED tick; the reassessment; every negative MISSING; the recorded MS1 start-up stop (batch_20261204-064300)."""
import sys
import types
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402
from test_smart_patrol_located import ROOT, WALK, Rig, hide, replay_session  # noqa: E402
from test_smart_patrol_stage2 import run_keys  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import occlusion as O  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol.controller import Controller, Episode, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import SessionLimits  # noqa: E402
from msbot.smart_patrol.located import JX  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402
from msbot.smart_patrol.response import Response  # noqa: E402

OFF = (2.0, 1.0, 0.9)                     # a confirmed registration
TICK = 0.115                              # live median tick period (MS1, 2026-12-04)
LIVE_P95 = 0.218                          # live tick period p95 (the same session)


def ob(t, x, y=40.0, **kw):
    return replace(Observation(frame_id=int(t * 1000), t=t, capture=CaptureStatus.OK, foreground=True, player=None,
                               player_status=Status.NOT_FOUND, marker=(x, y), marker_status=Status.OK,
                               hp=VitalObs(100.0)), **kw)


def fake_ctl(mode="TRAVEL", bounds=None, side="left"):
    """the real controller (M2.2: the episode runs the ladder) with a stand-in position reading - a PLATFORM reading at
    the marker with the turn points `bounds` ((a, b), None or f(gx, gy)) - and walk A's side; it records the keep_s of
    every missed-character interrupt and counts the reassessments."""
    c = Controller(S.geojson("104030001"), FarmConfig(), SmartPatrolConfig(enabled=True, located_walk=True))
    c.platform, c.mode, c.interrupts, c.reassessed = 1, mode, [], 0
    interrupt, after = c.interrupt_observation, c.after_occlusion

    def position(obs, offset, now):
        gx, gy = obs.marker[0] - offset[0], obs.marker[1] - offset[1]
        return (types.SimpleNamespace(status="PLATFORM", x=gx, reason=""), gx, gy,
                bounds(gx, gy) if callable(bounds) else bounds)

    def interrupt_observation(keep_s=0.0):
        c.interrupts.append(keep_s); interrupt(keep_s)

    def after_occlusion(now):
        c.reassessed += 1
        return after(now)
    c.occlusion_position, c.occlusion_side = position, lambda gx, gy, loc: (side, "test")
    c.interrupt_observation, c.after_occlusion = interrupt_observation, after_occlusion
    return c


class View:
    """the ORM, plus the episode's LOCATED rungs read as the ORM's ladder recorded them before M2.2: done = [(name,
    key, moved)] - 'moved' True, 'none' False, not run None, any other result ('unknown', 'fell') as is; acted."""

    def __init__(self, orm, ctl):
        self.orm, self.ctl = orm, ctl

    def __getattr__(self, a):
        return getattr(self.orm, a)

    @property
    def done(self):
        ep = self.ctl.episode
        return [(n, k, {"moved": True, "none": False}.get(r, r)) for n, k, r in (ep.hid or [] if ep else [])]

    @property
    def acted(self):
        return self.ctl.episode is not None and self.ctl.episode.hid is not None


def located_tick(orm, ctl, o, t):
    """the executor's one call path for a LOCATED tick (executor.py): the controller, then the table."""
    it = ctl.tick(o, OFF, None, t, None, located=orm, keep_s=0.8)
    return P.filtered(it, ctl.snap, ctl.activity(it))


def authorize(orm, it):
    """the policy's LOCATED row (M3.2; was OcclusionManager.authorize) with the ORM's rung-C flag."""
    return P.filtered(it, P.Snapshot(P.LOCATED), P.Activity("patrol", verified=True, rung_down=orm.down,
                                                            product=True, located_walk=True))


def drive(path, ctl=None, orm=None, start=(50.0, 40.0), tick=TICK):
    """recognized at t=0, then one LOCATED tick per `tick` along path [(x, y)]; returns (actions, orm, ctl)."""
    ctl = ctl or fake_ctl(); orm = orm or O.OcclusionManager(0.8)
    orm.recognized(ctl, ob(0.0, *start, player=object()), OFF, 0.0)
    acts = []
    for k, (x, y) in enumerate(path, 1):
        o = ob(k * tick, x, y)
        assert orm.unrecognized(ctl, o, OFF), orm.note
        acts.append(located_tick(orm, ctl, o, k * tick).action)
    return acts, View(orm, ctl), ctl


def closed(tick, walk_px, n, down_px=0.0):
    """a stand-in for the game: each walk key moves the marker walk_px per tick, 'down' down_px; [(t, action)]."""
    ctl = fake_ctl(); orm = O.OcclusionManager(0.8)
    orm.recognized(ctl, ob(0.0, 50.0, 40.0, player=object()), OFF, 0.0)
    x, y, out = 50.0, 40.0, []
    for k in range(1, n + 1):
        o = ob(k * tick, x, y)
        assert orm.unrecognized(ctl, o, OFF)
        a = located_tick(orm, ctl, o, k * tick).action
        out.append((k * tick, a))
        x += {"left": -walk_px, "right": walk_px}.get(a, 0.0); y += down_px if a == "down" else 0.0
    return out, View(orm, ctl)


class TestBudgetAndTable(unittest.TestCase):
    def test_the_ladder_fits_the_unchanged_3_s_budget(self):
        """time since the last RECOGNIZED tick, at the live median and p95 tick periods: both walks (moving all the
        time) end before the unchanged 3 s stop; walks that do not move leave rung C at least NO_MOVE_S."""
        lim = SessionLimits()
        self.assertEqual(lim.lost_stop_s, 3.0)                                 # the safety stop is unchanged
        self.assertLess(O.NO_MOVE_S, O.RUNG_S)
        for tick in (TICK, LIVE_P95):
            with self.subTest(tick=tick):
                out, orm = closed(tick, 0.8, int(3.0 / tick))                  # a standing character: walks move
                walks = [t for t, a in out if a in WALK]
                self.assertEqual([d[:3] for d in orm.done], [("A", "left", True), ("B", "right", True)])
                self.assertLess(walks[-1] + tick, lim.lost_stop_s)              # B released before the stop
                self.assertGreaterEqual(min(walks), O.START_S)
                out, orm = closed(tick, 0.0, int(3.0 / tick))                  # a hanging character: nothing moves
                t_down = next(t for t, a in out if a == "down")
                self.assertLess(t_down, lim.lost_stop_s - O.NO_MOVE_S)
                out, orm = closed(tick, 0.0, int(3.0 / tick), down_px=1.0)     # ... and 'down' moves it
                self.assertTrue(all(a == "down" for t, a in out if t >= t_down))

    def test_a_brief_gap_never_gets_a_rung(self):
        """still or not, no key before START_S since the last recognition (fast ticks reach the 5-frame stillness
        sooner): every recorded gap under START_S resumes exactly as before."""
        for tick in (0.05, TICK):
            acts, orm, _ = drive([(50.0, 40.0)] * int(O.START_S / tick - 1e-9), tick=tick)
            self.assertEqual(set(acts), {None}); self.assertFalse(orm.acted)

    def test_authorization_table(self):
        orm = O.OcclusionManager(0.8)
        for a in (None, "left", "right"):
            self.assertEqual(authorize(orm, Intent("LOCATED", a)).action, a)
        for a in ("down", "up", "jump", "jump_up", "tap_left", "tap_right", "attack", "right+up", "left+jump"):
            it = authorize(orm, Intent("LOCATED", a, "x"))
            self.assertEqual((it.state, it.action, it.decision, it.keep_walking), ("PAUSED", None, None, None), a)
            self.assertIn("refused", it.reason)
        orm.down = True                                                          # (M2.2: rung C in progress)
        self.assertEqual(authorize(orm, Intent("LOCATED", "down")).action, "down")
        self.assertIsNone(authorize(orm, Intent("LOCATED", "up")).action)


class TestLadder(unittest.TestCase):
    def test_no_key_while_the_marker_moves(self):
        """in flight, falling, climbing or knocked back: no key - the suspended intent waits for a recognition."""
        acts, orm, ctl = drive([(50.0 + 0.6 * k, 40.0) for k in range(1, 15)])
        self.assertEqual(set(acts), {None}); self.assertEqual(orm.rungs, 0)
        self.assertTrue(all(k == 0.8 for k in ctl.interrupts))                # as at a missed character (keep_s)
        acts, orm, _ = drive([(50.0, 40.0 + 0.7 * k) for k in range(1, 15)])   # falling / sliding down
        self.assertEqual(set(acts), {None})

    def test_hanging_walks_do_not_move_then_down(self):
        acts, orm, _ = drive([(50.0, 40.0)] * 30)
        self.assertEqual(acts[:O.STILL_FRAMES - 1], [None] * (O.STILL_FRAMES - 1))   # stillness first
        seq = [a for k, a in enumerate(acts) if k == 0 or a != acts[k - 1]]
        self.assertEqual(seq, [None, "left", "right", "down", None])          # A, B (the other way), C, then nothing
        self.assertEqual([d[:3] for d in orm.done], [("A", "left", False), ("B", "right", False),
                                                     ("C", "down", False)])
        n_left = acts.count("left")
        self.assertLessEqual(n_left * TICK, O.NO_MOVE_S + 2 * TICK)            # a walk without movement ends early

    def test_down_is_held_only_while_the_marker_moves_down(self):
        path = [(50.0, 40.0)] * 20
        acts, _, _ = drive(path)
        k = acts.index("down")
        path = path[:k + 1] + [(50.0, 40.0 + j) for j in range(1, 6)] + [(50.0, 45.0)] * 12
        acts, orm, _ = drive(path)
        last = max(i for i, a in enumerate(acts) if a == "down")
        self.assertEqual(set(acts[k:k + 6]), {"down"})
        self.assertLessEqual((last - (k + 5)) * TICK, O.NO_MOVE_S + TICK)      # released NO_MOVE_S after the last step
        self.assertEqual(orm.done[-1], ("C", "down", True))

    def test_a_walk_that_moves_rules_out_down(self):
        acts, _, _ = drive([(50.0, 40.0)] * 10)
        k = acts.index("left")
        path = [(50.0, 40.0)] * k + [(50.0 - 0.8 * j, 40.0) for j in range(1, 5)]
        x = path[-1][0]
        acts, orm, _ = drive(path + [(x, 40.0)] * 20)
        self.assertNotIn("down", acts)
        self.assertEqual([d[:3] for d in orm.done], [("A", "left", True), ("B", "right", False)])
        n_a = sum(1 for a in acts[k:] if a == "left")
        self.assertLessEqual(n_a * TICK, O.RUNG_S + TICK)                       # bounded by RUNG_S
        acts, orm, _ = drive([(50.0, 40.0)] * k + [(50.0 - 0.8 * j, 40.0) for j in range(1, 20)])
        self.assertLessEqual(sum(1 for a in acts if a == "left") * TICK, O.RUNG_S + TICK)   # ... even while it moves

    def test_a_walk_stops_at_the_turn_margin_and_a_side_without_room_is_skipped(self):
        k = drive([(50.0, 40.0)] * 20, fake_ctl(bounds=(40.0, 60.0), side="right"))[0].index("right")
        ctl = fake_ctl(bounds=(40.0, 49.0), side="right")                      # world x 48 (marker 50 - offset 2)
        path = [(50.0, 40.0)] * (k + 1) + [(50.0 + 0.5 * j, 40.0) for j in range(1, 6)] + [(52.5, 40.0)] * 20
        acts, orm, _ = drive(path, ctl)
        self.assertEqual(acts[k], "right")
        self.assertEqual(orm.done[0][:2], ("A", "right"))
        self.assertNotIn("right", acts[k + 2:])                                 # ended at world x 49 (the bound)
        ctl = fake_ctl(bounds=(40.0, 48.0), side="right")                       # already at the right bound
        acts, orm, _ = drive([(50.0, 40.0)] * 20, ctl)
        self.assertNotIn("right", acts)
        self.assertEqual(orm.done[0], ("A", "right", None))                    # not run: no room
        self.assertNotIn("down", acts, "'down' only after BOTH walks ran without moving")

    def test_a_walk_rung_ends_at_a_fall_or_knock_back(self):
        """review m1: no walk key while falling - the rung ends when the reading leaves its platform or the marker steps
        down FALL_PX; the next rung waits until the marker is still again."""
        k = drive([(50.0, 40.0)] * 20, fake_ctl(bounds=(40.0, 60.0)))[0].index("left")
        on_plat = lambda gx, gy: (40.0, 60.0) if gy < 40.0 else None            # noqa: E731  (world y 39 on it)
        fall = [(50.0, 40.0)] * (k + 1) + [(49.4, 42.5), (49.0, 45.0), (48.8, 47.5)] + [(48.8, 47.5)] * 12
        acts, orm, _ = drive(fall, fake_ctl(bounds=on_plat))
        self.assertEqual(acts[k], "left")
        self.assertEqual(acts[k + 1:k + 4], [None] * 3)                         # released at the first fall tick
        self.assertEqual(orm.done[0][:2], ("A", "left"))
        self.assertIn("right", acts[k + 4:])                                    # rung B once still again
        drop = [(50.0, 40.0)] * (k + 1) + [(49.4, 40.0)] + [(49.4, 40.0)] * 3   # only the platform reading is lost
        acts, orm, _ = drive(drop, fake_ctl(bounds=lambda gx, gy: (40.0, 60.0) if gx > 47.6 else None))
        self.assertNotEqual(acts[k + 1], "left")                                # A ends there (B may walk back)
        self.assertEqual(orm.done[0][:2], ("A", "left"))
        acts, orm, _ = drive([(50.0, 40.0)] * (k + 1) + [(49.4, 42.5)] + [(49.4, 42.5)] * 3)   # no bounds: the
        self.assertIsNone(acts[k + 1])                                                         # step down alone

    def test_no_down_after_a_walk_that_fell_or_is_unknown(self):
        """review (b): rung C needs BOTH walks 'none'. A walk ended by a FALL_PX step ('fell'), or judged 'unknown' - a
        y flicker under the key (fewer than SETTLE_N equal readings at its end), or a slow tick (> NO_MOVE_S: the
        no-move rule ends it after one more reading) - is followed by NO 'down'."""
        k = drive([(50.0, 40.0)] * 20)[0].index("left")                        # walk A starts on path[k]
        s = [(50.0, 40.0)]
        cases = [("fall step", s * (k + 1) + [(50.0, 40.0 + O.FALL_PX)] * 14, TICK, ["fell", False]),
                 ("flicker under A", s * (k + 1) + [(50.0, 41.0), (50.0, 40.0)] * 2 + s * 14, TICK, ["unknown", False]),
                 ("flicker under B", s * 14 + [(50.0, 41.0)] + s * 15, TICK, [False, "unknown"]),
                 ("slow tick", s * 14, 0.55, ["unknown", "unknown"])]
        for name, path, tick, results in cases:
            with self.subTest(name):
                acts, orm, _ = drive(path, tick=tick)
                self.assertEqual([d[:3] for d in orm.done], [("A", "left", results[0]), ("B", "right", results[1])])
                self.assertNotIn("down", acts)
                self.assertIsNone(acts[-1])                                     # then no key
        acts, orm, _ = drive(s * 30)                                            # control: both 'none' -> 'down'
        self.assertIn("down", acts)

    def test_the_rung_c_flag_lives_only_while_rung_c_runs(self):
        """review (d): occ.down (the table's 'down' permission) is set only while rung C runs, cleared at the next
        LOCATED ladder tick and at a recognition; no 'down' is authorized on a LOCATED tick outside rung C."""
        for moving, n in ((False, 30), (True, 19)):                            # C ends by no movement / still moving
            with self.subTest(moving=moving):
                ctl = fake_ctl(); orm = O.OcclusionManager(0.8)
                orm.recognized(ctl, ob(0.0, 50.0, 40.0, player=object()), OFF, 0.0)
                x, y, rows = 50.0, 40.0, []
                for k in range(1, n + 1):
                    o = ob(k * TICK, x, y)
                    self.assertTrue(orm.unrecognized(ctl, o, OFF))
                    a = located_tick(orm, ctl, o, k * TICK).action
                    ep = ctl.episode
                    rows.append((a, orm.down, ep is not None and ep.resp is not None and ep.act[2] == "down"))
                    y += 0.6 if moving and a == "down" else 0.0
                self.assertTrue(any(c for _, _, c in rows))                     # rung C ran
                self.assertEqual([d for _, d, _ in rows], [c for _, _, c in rows])        # the flag = rung C runs
                self.assertEqual([a == "down" for a, _, _ in rows], [c for _, _, c in rows])   # 'down' only there
                if moving:
                    self.assertTrue(rows[-1][1])                                # still in rung C ...
                    orm.recognized(ctl, ob(n * TICK + 0.1, x, y, player=object()), OFF, n * TICK + 0.1)
                else:
                    self.assertFalse(rows[-1][1])                               # rung C over: cleared on the next tick
                self.assertFalse(orm.down)                                      # ... cleared at the recognition
                self.assertIsNone(authorize(orm, Intent("LOCATED", "down")).action)

    def test_reassessment_only_after_a_rung_acted(self):
        acts, orm, ctl = drive([(50.0, 40.0)] * 3)                             # a brief gap: no rung
        self.assertIsNone(orm.recognized(ctl, ob(1.0, 50.0, 40.0, player=object()), OFF, 1.0))
        self.assertEqual(ctl.reassessed, 0)
        acts, orm, ctl = drive([(50.0, 40.0)] * 9)                             # rung A acted
        self.assertIn("left", acts)
        it = orm.recognized(ctl, ob(2.0, 50.0, 40.0, player=object()), OFF, 2.0)
        self.assertEqual((ctl.reassessed, it.recovered, ctl._last_walk[0]), (1, "abandoned", "left"))
        self.assertEqual((orm.acted, orm.done), (False, []))                   # a new occlusion (M2.2: the episode
        self.assertEqual(ctl.episode.cycles, 1)                                # stays open; its LOCATED cycle counts)
        self.assertIsNone(orm.recognized(ctl, ob(2.1, 50.0, 40.0, player=object()), OFF, 2.1))

    @staticmethod
    def interrupted(variant, cycles=0):
        """an M1 cycle the occlusion interrupts: walk A acting, walk A 'unknown' awaiting its one repeat, or between
        rungs (A answered 'none', B next)."""
        ctl = fake_ctl(); ep = ctl.episode = Episode(0.0, cycles=cycles, side_a="left")
        if variant == "acting":
            ep.act = ["pause", "walk", "left", 0.0, 1.0, (48.0, 39.0), 0.0, None, None]
            ep.resp = Response("left", 48.0, 39.0, 0.0)
        elif variant == "retry":
            ep.retried = True
        else:
            ep.rung, ep.none_at = "B", (48.0, 39.0, None)
        return ctl, ep

    def test_the_interrupted_m1_cycle_is_counted_once(self):
        """review Important 2: the LOCATED cycle takes the place of the M1 cycle the occlusion interrupted - ONE count
        per occlusion, at the reassessment, whatever state that cycle was in (ec5857c: twice when acting)."""
        for variant in ("acting", "retry", "between"):
            with self.subTest(variant):
                ctl, ep = self.interrupted(variant)
                acts, orm, _ = drive([(50.0, 40.0)] * 12, ctl)
                self.assertIn("left", acts)                                     # the LOCATED ladder acted
                self.assertIs(ctl.episode, ep)
                self.assertEqual(ep.cycles, 0, "nothing counted while hidden")
                orm.recognized(ctl, ob(2.0, 50.0, 40.0, player=object()), OFF, 2.0)
                self.assertIs(ctl.episode, ep)                                  # the episode stays open
                self.assertEqual((ep.cycles, ep.rung, ep.side_a, ep.retried, ep.hid, ep.resp),
                                 (1, "A", None, False, None, None))

    def test_no_located_key_once_the_budget_is_used_and_never_a_latch(self):
        n = SmartPatrolConfig().probe_cycles
        for variant in ("acting", "retry"):
            with self.subTest(variant):
                ctl, ep = self.interrupted(variant, cycles=n)
                acts, orm, _ = drive([(50.0, 40.0)] * 30, ctl)
                self.assertEqual((set(acts), orm.acted, orm.rungs, ctl.latched), ({None}, False, 0, None))
                ctl, ep = self.interrupted(variant, cycles=n - 1)               # the last cycle: replaced by the
                acts, orm, _ = drive([(50.0, 40.0)] * 12, ctl)                  # LOCATED one
                self.assertIn("left", acts)
                orm.recognized(ctl, ob(2.0, 50.0, 40.0, player=object()), OFF, 2.0)
                self.assertEqual((ep.cycles, ctl.latched), (n, None))          # (M1 decides on the next tick)

    def test_a_missing_tick_ends_the_located_run(self):
        ctl = fake_ctl(); orm = O.OcclusionManager(0.8)
        orm.recognized(ctl, ob(0.0, 50.0, 40.0, player=object()), OFF, 0.0)
        self.assertTrue(orm.unrecognized(ctl, ob(0.1, 50.0, 40.0), OFF))
        self.assertFalse(orm.unrecognized(ctl, ob(0.2, 50.0, 40.0, marker_status=Status.AMBIGUOUS), OFF))
        self.assertFalse(orm.unrecognized(ctl, ob(0.3, 50.0, 40.0), OFF))       # until the next recognition
        self.assertEqual(orm.note, "no: no unbroken run from a recognition")
        ctl.platform = None                                    # M6 (P-10c): no platform is no refusal any more -
        self.assertFalse(orm.unrecognized(ctl, ob(0.4, 50.0, 40.0), OFF))       # the broken run still is
        self.assertEqual(orm.note, "no: no unbroken run from a recognition")


def hiding(g, windows):
    """the mock game, with the character unrecognized inside the given game-time windows [(t0, t1)]."""
    real = g.observe

    def observe():
        o, off, mv = real()
        if any(a <= g.t < b for a, b in windows):
            o = replace(o, player=None, player_status=Status.NOT_FOUND)
        return o, off, mv
    g.observe = observe
    return g


def mg(on, windows=()):
    """Mushroom Garden mock: start on platform 1, the patrol travels to the rope and descends to platform 0."""
    g = hiding(S.SimGame("104030001", 1, start=(1, 60.0), quantize=True, grab_px=0.15), windows)
    cfg = SmartPatrolConfig(enabled=True, movement_only=True, located_walk=on)
    return run_keys(None, None, 40, cfg=cfg, game=g, limits=SessionLimits(max_seconds=1e9, no_progress_s=1e9))


class TestClosedLoop(unittest.TestCase):
    """closed loop: the mock game -> session -> real InputEngine(FakeKeyboard) -> keys -> the mock game."""

    @classmethod
    def setUpClass(cls):
        g, ctl, ses, kb, eng, recs = mg(False)
        cls.ctl, cls.base = ctl, recs                          # session time = mock time (both clocks start at 0)
        cls.t_travel = next(r["t"] for r in recs if r["state"] == "TRAVEL")
        cls.t_climb = next(r["t"] for r in recs if r["state"] == "CLIMB")
        cls.arrival = next(r for r in recs if r["level_change"])

    def test_the_scenario_climbs(self):
        self.assertEqual(tuple(self.arrival["level_change"]), (1, 0))
        self.assertTrue(self.arrival["verified"])

    def test_the_real_position_bounds_and_no_calibration_sample(self):
        """review m7: Controller.occlusion_position gives the platform's turn points with the patrol's speed-aware
        margin on a platform reading and None elsewhere, and never samples the marker height."""
        ctl = self.ctl
        r = next(r for r in reversed(self.base) if r["loc"] and r["loc"][0] == "PLATFORM" and not r["loc"][5])
        off = (r["offset"][0], r["offset"][1], 0.9)
        g0 = list(ctl.loc.gaps)
        loc, gx, gy, b = ctl.occlusion_position(ob(99.0, *r["marker"]), off, 99.0)
        a0, b0 = ctl._span(loc.platform, loc.x)
        la = max(ctl.farm_cfg.edge_lookahead_px, ctl.walk_speed * ctl.cfg.turn_stop_s)
        self.assertEqual((loc.status, b), ("PLATFORM", (a0 + la, b0 - la)))
        loc2, _, _, b2 = ctl.occlusion_position(ob(99.1, r["marker"][0], r["marker"][1] - 3.0), off, 99.1)
        self.assertNotEqual(loc2.status, "PLATFORM"); self.assertIsNone(b2)
        self.assertEqual(list(ctl.loc.gaps), g0)                               # no marker-height sample

    def test_brief_gaps_in_travel_and_climb_are_unchanged(self):
        """hidden for fewer than STILL_FRAMES ticks in the travel leg (2) and in the middle of the climb (3): no ORM
        key, no reassessment - the same keys, the same climb and the same verification as with the switch off."""
        w = [(self.t_travel + 0.5 * S.TICK, self.t_travel + 2.5 * S.TICK),   # (the first TRAVEL tick is decided in
             #                                                                 patrol: hidden there, the located walk)
             (self.t_climb + 2.0, self.t_climb + 2.0 + 2.5 * S.TICK)]
        _, _, ses_off, kb_off, _, off = mg(False, w)
        _, _, ses_on, kb_on, _, on = mg(True, w)
        self.assertEqual(kb_off.events, kb_on.events)
        hidden = [k for k, r in enumerate(on) if r.get("located") is not None and r["player_x"] is None]
        self.assertEqual(len(hidden), 5)
        self.assertEqual({on[k]["platform"] for k in hidden}, {1})
        self.assertTrue(all(on[k]["located"] == "located" and on[k]["action"] is None for k in hidden))
        key = lambda r: (r["state"], r["action"], r["level_change"], r["verified"], r["recovered"])  # noqa: E731
        self.assertEqual([key(r) for k, r in enumerate(off) if k not in hidden],
                         [key(r) for k, r in enumerate(on) if k not in hidden])
        self.assertEqual(ses_on.orm.rungs, 0)
        arr = [r for r in on if r["level_change"]]
        self.assertTrue(arr and arr[0]["verified"], "the climb is still accepted and verified")

    def test_a_climb_arrival_reached_while_hidden_is_never_verified(self):
        """hidden on the rope just before the arrival for 2.5 s: the ORM's rungs (walks do not move on the rope, then
        'down') bring the character down; recognized again, the climb is given up and the new platform is 'displaced' -
        never an accepted level change."""
        t0 = self.arrival["t"] - 0.5
        g, ctl, ses, kb, eng, recs = mg(True, [(t0, t0 + 2.5)])
        self.assertIsNone(ses.early)
        hidden = [r for r in recs if t0 <= r["t"] < t0 + 2.5]
        self.assertTrue(hidden and all(r["state"] == "LOCATED" for r in hidden))
        self.assertTrue(all(set(r["held"]) <= WALK | {"down"} for r in hidden))
        acted = [r["action"] for r in hidden if r["action"]]
        self.assertIn(acted[0], WALK); self.assertIn("down", acted)            # walks first, 'down' only after them
        after = [r for r in recs if r["t"] >= t0]
        self.assertFalse(any(r["level_change"] for r in after[:60]), "never an accepted (verified) arrival")
        self.assertEqual(ses.events["abandoned"], 1)
        self.assertTrue(any(r["recovered"] == "displaced" and r["platform"] == 0 for r in after))
        self.assertTrue(any("reacquired after an occlusion recovery" in (r.get("located") or "") for r in after))


class TestReassessment(unittest.TestCase):
    """Controller.after_occlusion: an interrupted leg is given up through the existing failure paths."""

    def ctl(self, mid="104030001"):
        c = Controller(S.geojson(mid), FarmConfig(), SmartPatrolConfig(enabled=True, located_walk=True))
        c.platform = 1
        return c

    def test_travel_interrupted_twice_avoids_the_rope(self):
        c = self.ctl()
        leg = Leg(0, 50.0, "down", 1, 0, "down")
        for n in (1, 2):
            c.mode, c.leg, c.goal, c.climb_advanced = "TRAVEL", leg, ("goal",), True
            it = c.after_occlusion(10.0 * n)
            self.assertEqual((it.recovered, c.mode, c.leg, c.goal, c.climb_advanced), ("abandoned", "FARM", None,
                                                                                        None, False))
            self.assertIn("interrupted by an occlusion recovery", it.reason)
            self.assertEqual(c.abandon_count[0], n)
        self.assertEqual(c.nav.blocked[0], 20.0 + 2 * c.cfg.rope_cooldown_s)   # the second in a row: twice the cooldown
        #                                    (M1b completion F-A: never avoided for the rest of the session)

    def test_climb_is_failed_and_its_evidence_dropped(self):
        c = self.ctl()
        c.mode, c.leg, c.climb_advanced, c.stance = "CLIMB", Leg(0, 50.0, "down", 1, 0, "down"), True, ("hang", 0)
        it = c.after_occlusion(5.0)
        self.assertEqual((it.recovered, c.mode, c.climb_advanced, c.stance), ("abandoned", "FARM", False, None))
        c2 = Controller(S.geojson("104030001"), FarmConfig(),
                        SmartPatrolConfig(enabled=True, located_walk=True, validate_transitions=True))
        self.assertFalse(P.located_allowed(c2.activity()))                                   # strict validation: never LOCATED

    def test_jump_leg_ends_without_a_retry(self):
        c = self.ctl("100040000")
        e = next(e for es in c.jump_edges.values() for e in es)
        c.mode, c.jleg, c.jphase = "JUMP", e, "air"
        it = c.after_occlusion(5.0)
        self.assertEqual((it.recovered, c.mode, c.jleg), ("abandoned", "FARM", None))
        self.assertEqual(c.jump_fail[c._ekey(e)], 1)

    def test_patrol_needs_no_leg_decision(self):
        c = self.ctl()
        c.mode, c.climb_advanced = "FARM", True
        self.assertIsNone(c.after_occlusion(1.0))
        self.assertFalse(c.climb_advanced)


class TestStartupOcclusion(unittest.TestCase):
    """M6, P-10c (user-approved 2026-12-06): hidden BEFORE the first platform. Only on LOCATED ticks (the unchanged
    LocatedTrack evidence) and only the recovery episode's WALK rungs A / B (rung A toward the start-up walk's side);
    never 'down', up, a jump, a tap, an attack or a potion; nothing on a LOCATED tick confirms the first platform; the
    3 s 'character lost' stop is unchanged. Every negative (no prior recognition, discontinuity, registration < 0.80,
    an ambiguous marker, stale data, strict validation, the switch off) is MISSING: no key."""

    def startup(self, on=True, cfg=None):
        r = Rig(on=on, warm=False, cfg=cfg)                                   # the session's first tick: recognized,
        rec = r.step()                                                         # no platform yet
        self.assertIsNone(r.ctl.platform); self.assertTrue(rec["player_x"] is not None)
        return r

    def test_walk_rungs_only_and_the_3_s_stop_is_unchanged(self):
        stops = {}
        for on in (False, True):
            r = self.startup(on)
            n0 = len(r.kb.events)
            recs = r.run(5.0, hide)
            stop = next(x for x in recs if x["sent"] == "character lost")
            stops[on] = round(stop["t"] - recs[0]["t"], 3)
            hidden = recs[:recs.index(stop)]
            downs = {k for e, k in r.kb.events[n0:] if e == "down"}
            self.assertTrue(all(x["platform"] is None for x in recs))         # nothing confirmed while hidden
            self.assertFalse(any(x["level_change"] or x["verified"] for x in recs))
            if not on:
                self.assertEqual(downs, set()); continue
            self.assertTrue(all(x["located"] == "located" and x["state"] == "LOCATED" for x in hidden))
            self.assertLessEqual(downs, WALK)                                  # walk keys only: never a vertical key
            self.assertTrue(downs, "a walk rung inside the 3 s")
            self.assertTrue(all(set(x["held"]) <= WALK for x in recs))
            self.assertTrue(any("rung A: walk" in x["reason"] for x in hidden))
            self.assertEqual(r.ses.events["occlusion rung"], 2)               # rungs A and B, no C
        self.assertEqual(stops[False], stops[True])                            # same tick: lost_stop_s unchanged

    def test_no_down_before_the_first_platform(self):
        """both walks answer 'none' (a hanging-like stillness): rung C would follow on a platform - never before one."""
        for platform, want in ((1, ["left", "right", "down"]), (None, ["left", "right"])):
            ctl = fake_ctl(mode="FARM"); ctl.platform = platform
            acts, orm, _ = drive([(50.0, 40.0)] * 30, ctl)
            self.assertEqual([a for k, a in enumerate(acts) if a and a != acts[k - 1]], want, platform)
            self.assertEqual(ctl.platform, platform)
        self.assertEqual([d[:3] for d in orm.done], [("A", "left", False), ("B", "right", False)])
        act = replace(ctl.activity(), rung_down=True)                          # and the table refuses it there too
        self.assertFalse(P.permit(P.Snapshot(P.LOCATED), "down", act)[0])

    def test_rung_a_takes_the_start_up_walk_side(self):
        c = Controller(S.geojson("100040000"), FarmConfig(), SmartPatrolConfig(enabled=True, located_walk=True))
        gx, gy = 89.3, c.world.surface_y(8, 89.3) - 4.5                         # beside ropes 2 / 3 (S5c's start)
        loc = types.SimpleNamespace(status="ROPE", reason="")
        side, dist = c._startup_side(gx, gy, False)
        self.assertEqual(c.occlusion_side(gx, gy, loc)[0], side)
        self.assertIn("a sample is possible", c.occlusion_side(gx, gy, loc)[1])
        c.platform = 8                                                         # after the first platform: unchanged
        self.assertNotIn("a sample is possible", c.occlusion_side(gx, gy, loc)[1])

    def test_a_located_tick_never_confirms_the_first_platform(self):
        r = self.startup()
        while r.ctl.cand[1] < r.ctl.cfg.confirm_frames - 1:                    # one PLATFORM frame short
            r.step(); self.assertIsNone(r.ctl.platform)
        rec = r.step(hide)
        self.assertEqual((rec["located"], r.ctl.platform, r.ctl.cand), ("located", None, (None, 0)))
        r.step()
        self.assertIsNone(r.ctl.platform)                                      # the confirmation restarted

    def test_reassessment_before_the_first_platform(self):
        ctl = fake_ctl(mode="FARM"); ctl.platform = None
        acts, orm, _ = drive([(50.0, 40.0)] * 9, ctl)
        self.assertIn("left", acts)
        self.assertIsNone(orm.recognized(ctl, ob(2.0, 50.0, 40.0, player=object()), OFF, 2.0))   # no leg to give up
        self.assertEqual((ctl.reassessed, ctl.episode.cycles, ctl.platform, ctl.stance), (1, 1, None, None))

    def test_negatives_are_missing(self):
        miss = "character missing: paused, keys released"
        cases = {
            "discontinuity": lambda o, off: (replace(o, marker=(o.marker[0] + JX + 1, o.marker[1])), off),
            "registration < 0.80": lambda o, off: (o, (off[0], off[1], 0.79)),
            "more than one marker": lambda o, off: (replace(o, marker_status=Status.AMBIGUOUS), off),
            "frame gap": lambda o, off: (replace(o, t=o.t + 1.0), off),
        }
        for why, m in cases.items():
            with self.subTest(why):
                r = self.startup()
                rec = r.step(lambda o, off: m(*hide(o, off)))
                self.assertEqual((rec["sent"], r.eng.held), (miss, set()), why)
                self.assertTrue(rec["located"].startswith("no: "), why)
        r = Rig(warm=False)                                                    # no prior recognition
        rec = r.step(hide)
        self.assertEqual((rec["sent"], rec["located"]), (miss, "no: no unbroken run from a recognition"))
        r = self.startup()                                                     # stale data
        rec = r.step(lambda o, off: (replace(o, t=o.t - 2.0, player=None), off))
        self.assertEqual((rec["sent"], r.eng.held), ("stale observation: paused, keys released", set()))
        for name, cfg in (("validate", SmartPatrolConfig(enabled=True, movement_only=True, located_walk=True,
                                                         validate_transitions=True)),
                          ("switch off", SmartPatrolConfig(enabled=True, movement_only=True))):
            with self.subTest(name):
                r = self.startup(cfg=cfg)
                n0 = len(r.kb.events)
                recs = r.run(4.0, hide)
                self.assertTrue(all(x["sent"].startswith(("character missing", "character lost", "stopped"))
                                    for x in recs), name)
                self.assertEqual(r.eng.held, set(), name)
                self.assertFalse([k for e, k in r.kb.events[n0:] if e == "down"], name)   # no key at all


STOP_C = ROOT / "data_lab/lab_batches/batch_20261204-011308/s01/session_20261204-011309"     # MS1 TRAVEL, rope 5
STOP_F = ROOT / "data_lab/lab_batches/batch_20261202-094928/s01/session_20261202-094929"     # FSoE patrol, platform 14
STOP_G = ROOT / "data_lab/lab_batches/batch_20261204-064300/s01/session_20261204-064302"     # MS1 start-up (P-10c)


class TestRecordedStops(unittest.TestCase):
    """open loop: the recorded character never follows the ORM's keys, so the replays show that the ORM acts inside
    the 3 s with authorized keys and that the stop moment and every earlier decision are unchanged - not that the
    character is recognized again (that needs a live session)."""

    def check(self, d, t_hide, map_id, cfg):
        off = replay_session(d, False, map_id=map_id, cfg=cfg)
        on = replay_session(d, True, map_id=map_id, cfg=cfg)
        self.assertEqual(off[-1][1]["sent"], "character lost")
        self.assertEqual(on[-1][1]["sent"], "character lost")
        self.assertEqual(off[-1][0]["t"], on[-1][0]["t"])                       # the stop moment is unchanged
        t1 = next(r["t"] for r, x in on if x.get("located") == "located")       # every decision before the first
        before = lambda out: [x["sent"] for r, x in out if r["t"] < t1]        # noqa: E731   LOCATED tick
        self.assertEqual(before(off), before(on))                              # (decision identity after it: the
        #                                                                         recorded-session evidence script)
        hidden = [x for r, x in on if r["t"] >= t_hide and x["sent"] != "character lost"]
        self.assertTrue(all(x["located"] == "located" for x in hidden))
        self.assertTrue(all(x["downs"] <= WALK | {"down"} for x in hidden))
        self.assertTrue(all(not x["level_change"] for x in hidden))
        acted = [x for x in hidden if x["downs"]]
        self.assertTrue(acted, "the ORM acts before the stop")
        return hidden

    @unittest.skipUnless(STOP_C.exists(), "the recorded MS1 TRAVEL stop is not available")
    def test_stop_c_travel(self):
        hidden = self.check(STOP_C, 129.195, "107000401", dict(movement_only=False, jump_grab=True,
                                                               stand_jump_grab=True))
        first = next(x for x in hidden if x["downs"])
        self.assertIn("rung A: walk left", first["reason"])                    # the bot's own last walk (the taps)
        self.assertIn("TRAVEL suspended", first["reason"])

    @unittest.skipUnless(STOP_F.exists(), "the recorded FSoE stop is not available")
    def test_stop_fsoe_patrol(self):
        self.check(STOP_F, 204.187, "100040000", dict(movement_only=True))

    @unittest.skipUnless(STOP_G.exists(), "the recorded MS1 start-up occlusion is not available")
    def test_stop_g_startup_before_a_platform(self):
        """M6 (P-10c): batch_20261204-064300, hidden in the swamp grass before any platform (was: no key, 'no platform
        yet'). Rungs A (the start-up walk's side) and B inside the 3 s; walk keys only; no platform while hidden."""
        hidden = self.check(STOP_G, 3.174, "107000401", dict(movement_only=True, jump_grab=True, stand_jump_grab=True))
        walks = [x for x in hidden if x["downs"]]
        self.assertEqual([sorted(x["downs"]) for x in walks], [["right"], ["left"]])
        self.assertIn("rung A: walk right (toward the nearest spot where a sample is possible", walks[0]["reason"])
        self.assertLess(walks[-1]["t"] - 3.174, 3.0)
        self.assertTrue(all(set(x["held"]) <= WALK and x["platform"] is None for x in hidden))


if __name__ == "__main__":
    unittest.main()
