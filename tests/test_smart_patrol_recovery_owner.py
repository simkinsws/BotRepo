"""M2.1 'one recovery owner' (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M2_RECOVERY_OWNER.md, increment 1;
ARCHITECTURE_DECISION_2026-12-04.md K1 / K4, S4): the edge rule and the step back are CHOICES of the one recovery
episode's first rung (Controller._recover); the rung runs through Response; one episode, one budget.

Closed-loop mock (tests/smart_patrol_sim, Ant Tunnel I geometry, no input) with sensing disturbances injected into the
mock's observations: a coarse x bias that puts the reading just past a platform end (M3-G run 2 class), a registration
score below the carry-over (M3-G runs 4 / 5 class), a rope that stops answering. Decisions only - the physical effect
needs lab evidence."""
import copy
import pickle
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol.actions import MockActionSink  # noqa: E402
from msbot.smart_patrol import policy as PL  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402
from msbot.smart_patrol.occlusion import OcclusionManager  # noqa: E402
from msbot.smart_patrol.response import MOVED_PX, Response  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402

MAP, SEED = "105050000", 2
MOVE = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True)          # product mode
STRICT = replace(MOVE, validate_transitions=True)
P, END = 2, 141.1                  # platform 2 of the mock map: (84.9, 141.1)
ROPE = 6                           # verified link 2 -> 8, x 124.6, y 79.5 .. 98.0


class Mock:
    """the mock game with injected sensing disturbances: bias (marker x), score (registration), frozen (no key moves)."""

    def __init__(self, start=(P, 133.0), start_rope=None):
        self.g = S.SimGame(MAP, SEED, start=start, start_rope=start_rope)
        self.bias, self.score, self.frozen = 0.0, None, False
        real_obs, real_apply = self.g.observe, self.g.apply

        def observe():
            o, off, mv = real_obs()
            if self.bias:
                o = replace(o, marker=(o.marker[0] + self.bias, o.marker[1]))
            return o, (off if self.score is None else (off[0], off[1], self.score)), mv

        def apply(act):
            real_apply(None if self.frozen else act)
        self.g.observe, self.g.apply = observe, apply

    def run(self, cfg, seconds, hook=None, ctl=None, hide=None):
        """closed loop; returns the controller and [(t, intent, episode after the tick, Rung snapshot or None)]. hide(k):
        the character is not recognized on tick k - the executor's P-10 routing (executor.py): every such tick must be
        LOCATED (the ORM's one call path); a recognized tick first lets the ORM reassess (self.re: (t, Intent, episode,
        its cycles then))."""
        ctl = ctl or Controller(self.g.j, FarmConfig(), cfg); sink = MockActionSink(); out = []
        orm, self.re = OcclusionManager(0.8), []
        for k in range(int(seconds / S.TICK)):
            if hook:
                hook(k, self, ctl)
            o, off, mv = self.g.observe()
            t = self.g.t
            if hide is not None and hide(k):
                o = replace(o, player=None)
                assert orm.unrecognized(ctl, o, off), orm.note
                it = ctl.tick(o, off, None, t, None, located=orm, keep_s=0.8)
                it = PL.filtered(it, ctl.snap, ctl.activity(it))       # the executor's call path (M3.2)
            else:
                if cfg.located_walk:
                    due = ctl.episode is not None and ctl.episode.hid is not None
                    it0 = orm.recognized(ctl, o, off, t)
                    if due:
                        self.re.append((t, it0, ctl.episode, ctl.episode and ctl.episode.cycles))
                it = ctl.tick(o, off, mv, t)
            ep = ctl.episode
            out.append((t, it, ep, None if ep is None or ep.act is None else
                        Rung(ep.resp, tuple(ep.act[:3]), ep.cycles, ep.side_a)))
            self.g.apply(sink.apply(it))
        return ctl, out


class Rung:
    """the episode's rung as it was on that tick (the Episode object itself moves on)."""

    def __init__(self, resp, act, cycles, side_a):
        self.resp, self.act, self.cycles, self.side_a = resp, act, cycles, side_a


def ready(ctl, k):
    """calibrated and patrolling platform P, walking right (the bot's own last walk, as the step back needs)."""
    w = ctl._last_walk
    return (k > 30 and ctl.platform == P and ctl.loc.height() is not None and ctl.mode == "FARM" and w is not None
            and w[0] == "right")


def past_the_end(travel=False):
    """hook: once ready (walking right on P), the character stands 0.5 px inside P's right end and the reading (a coarse
    x bias of +2.5, beyond Step 2's END_TOL) lies past that end; travel=True: a rope leg from P is in progress there (the
    edge rule is patrol-only). Records the last reading on P (`lp`) and the last genuine one (`sure`) before it."""
    st = {}

    def hook(k, m, ctl):
        if "k" not in st and ready(ctl, k) and m.g.s.x > END - 8:          # (walking right, near that end)
            st.update(k=k, t=m.g.t, lp=ctl._last_plat[1], sure=ctl._sure[1])
            m.g.s = State(platform=P, x=END - 0.5)
            m.bias = 2.5
            if travel:
                q = ctl.world.links[ROPE]
                ctl.mode, ctl.mode_t = "TRAVEL", m.g.t
                ctl.leg = Leg(ROPE, q["x"], "up", q["bottom_platform"], q["top_platform"], None)
    return st, hook


def tagged(out, tag):
    return [(t, it, ep, r) for t, it, ep, r in out if it.recovered == tag]


class TestResponseUp(unittest.TestCase):
    """K1 for the climb back (M2.1): 'up' moved = map y decreasing by >= MOVED_PX; 'unknown' is never 'none'."""

    def judge(self, key, ys, valid=True):
        r = Response(key, 50.0, ys[0], 0.0)
        for k, y in enumerate(ys[1:], 1):
            r.feed(50.0, y, valid, 0.1 * k)
        r.release(0.1 * len(ys))
        for k in range(1, 16):                                # past SETTLE_S: an invalid action is judged at the deadline
            r.feed(50.0, ys[-1], valid, 0.1 * (len(ys) + k))
        return r

    def test_an_action_opened_on_an_invalid_tick_is_unknown(self):
        """review F2 (K1): a step back opened on 'registration not confirmed' (the run 4 / 5 class), then valid ticks at
        another offset (the dy -52 / -53 flip): dx / dy would mix two offsets - the result can only be 'unknown'. The
        later ticks are a valid unexplained reading two rows off (the localizer stubbed: the mock re-establishes the
        height, so its readings close the episode before the Response is judged); the character does not move."""
        m = Mock(); ctl = Controller(m.g.j, FarmConfig(), MOVE); sink = MockActionSink()
        lost = None
        for k in range(200):                                          # until the step back opens
            if lost is None and ready(ctl, k) and m.g.s.x < END - 6:
                lost = m.score = 0.5                                  # registration not confirmed (opening tick)
            o, off, mv = m.g.observe()
            it = ctl.tick(o, off, mv, m.g.t)
            m.g.apply(sink.apply(it))
            if it.recovered == "step back":
                break
        self.assertEqual(it.recovered, "step back", it.reason)
        resp = ctl.episode.resp
        dx, dy = off[0], off[1] + 2                                   # valid again, at another offset
        ctl.loc.locate = lambda *a, **kw: Loc("UNCERTAIN", reason="between surfaces (jump / fall?)", offset=(dx, dy))
        for k in range(40):
            m.g.apply(None)                                           # (the character does not move)
            o, _off, mv = m.g.observe()
            ctl.tick(o, (dx, dy, 0.95), mv, m.g.t)
            if resp.phase == "done":
                break
        self.assertEqual(resp.phase, "done")
        self.assertEqual(resp.result, "unknown")                      # (6fd1d32: 'fell', dy mixed two offsets)

    def test_a_located_rung_is_judged_at_the_release(self):
        """M2.2 (K1 evidence rule, LOCATED rungs only): 'none' at the release only after the no-move end with >= SETTLE_N
        equal valid readings and an x that never moved; 'moved' settled only under the same stillness; an invalid tick
        stays 'unknown'; the default Response is unchanged (it waits for the settle)."""
        def rung(xs, still, valid=True, located=True):
            r = Response("left", xs[0], 40.0, 0.0, located=located)
            for k, x in enumerate(xs[1:], 1):
                r.feed(x, 40.0, valid, 0.1 * k)
            r.release(0.1 * len(xs), still)
            return r
        self.assertEqual((rung([50.0] * 4, True).result, rung([50.0] * 4, True).settled), ("none", True))
        self.assertEqual(rung([50.0] * 2, True).result, "unknown")                 # < SETTLE_N equal readings
        self.assertEqual(rung([50.0] * 4, False).result, "unknown")                # ended by another rule
        self.assertEqual(rung([50.0, 49.0, 50.0, 50.0, 50.0], True).result, "unknown")   # x moved and came back
        r = rung([50.0, 49.0, 48.0, 47.0], False)
        self.assertEqual((r.result, r.settled), ("moved", False))
        r = rung([50.0, 49.0, 49.0, 49.0, 49.0], True)
        self.assertEqual((r.result, r.settled), ("moved", True))
        self.assertEqual(rung([50.0] * 4, True, valid=False).result, "unknown")
        self.assertEqual(rung([50.0] * 4, True, located=False).phase, "settling")  # M1: unchanged

    def test_up_and_down(self):
        self.assertEqual(self.judge("up", [80.0, 79.5, 79.0]).result, "moved")
        self.assertEqual(self.judge("down", [80.0, 80.5, 81.0]).result, "moved")
        self.assertEqual(self.judge("up", [80.0, 80.0, 80.0]).result, "none")
        self.assertEqual(self.judge("up", [80.0, 80.5, 81.0]).result, "unknown")      # against the key
        self.assertEqual(self.judge("up", [80.0, 79.0, 78.0], valid=False).result, "unknown")
        r = self.judge("up", [80.0, 80.0 - MOVED_PX * 0.8])
        self.assertNotEqual(r.result, "moved")


class TestClimbBackThroughResponse(unittest.TestCase):
    """the step back's climb back on a KNOWN rope within CARRY_S of an abandoned climb (113ecf1's rule, unchanged): the
    first rung of the episode, judged by Response ('up' and 'down'); it closes cycle 1 whatever its result."""

    def go(self, abandoned_dir, answers, cause_t=None, stand=False):
        q_y = 89.0
        m = Mock(start_rope=(ROPE, q_y))
        ctl = Controller(m.g.j, FarmConfig(), MOVE)
        q = ctl.world.links[ROPE]
        ctl.platform = q["bottom_platform"]
        ctl.abandoned = Leg(ROPE, q["x"], abandoned_dir, q["bottom_platform"] if abandoned_dir == "up"
                            else q["top_platform"], q["top_platform"] if abandoned_dir == "up" else q["bottom_platform"])
        ctl.abandoned_t = 0.0
        if stand:                                             # M2.3c: Step 2's stance confirmed at -1.0 s
            ctl.stance, ctl._stand_t, ctl._cause_t = ("stand", ctl.platform), -1.0, cause_t
        n = {"moves": 0}
        real = m.g.apply

        def apply(act):                                       # the rope answers `answers` climbing ticks, then stops
            if act in ("up", "down") and m.g.s.rope is not None:
                n["moves"] += 1
                if n["moves"] > answers:
                    act = None
            real(act)
        m.g.apply = apply
        ctl, out = m.run(MOVE, 6.0, ctl=ctl)
        return ctl, out

    def check(self, abandoned_dir, answers, result):
        ctl, out = self.go(abandoned_dir, answers)
        st = tagged(out, "step back")
        self.assertEqual(len(st), 1, [it.reason for _, it, _, _ in out[:40]])
        t, it, ep, rung = st[0]
        back = "down" if abandoned_dir == "up" else "up"
        self.assertEqual((it.state, it.action), ("RECOVER", back))
        self.assertIn(f"climbing back {back}", it.reason)
        self.assertGreaterEqual(t, MOVE.step_after_s)
        self.assertEqual((rung.act, rung.cycles), (("step", "climb", back), 0))   # the episode's first rung ...
        resp = rung.resp
        self.assertEqual(resp.key, back)                                    # ... through Response
        self.assertEqual(resp.result, result)                               # judged once settled
        if result == "moved":
            self.assertGreaterEqual(resp.dy * (1 if back == "down" else -1), MOVED_PX)
        later = [(i, e) for u, i, e, _r in out if u > t and i.recovered == "probe"]
        self.assertTrue(later and all(e is ep for _i, e in later))          # the same episode goes on ...
        self.assertTrue(later[0][0].reason.startswith("probe 2.1:"), later[0][0].reason)   # ... cycle 1 is used
        self.assertFalse([i for u, i, e, _r in out if "up" in (i.action or "").split("+")
                          and not (e is ep and _r.act[0] == "step")])                 # 'up': the climb back only

    def test_climbing_back_down(self):
        self.check("up", 3, "moved")

    def test_climbing_back_up(self):
        self.check("down", 3, "moved")

    def test_a_rope_that_does_not_answer(self):
        self.check("up", 0, "none")

    def test_never_while_upright(self):
        # M2.3c (I3): standing confirmed with no up / down / jump since - the character cannot hang, so neither climb
        # back is chosen and no vertical key is sent (the probe's walks only, its 'down' refused as well)
        for d in ("up", "down"):
            ctl, out = self.go(d, 3, cause_t=None, stand=True)
            self.assertEqual(tagged(out, "step back"), [], d)
            self.assertFalse([i for _u, i, _e, _r in out if {"up", "down"} & set((i.action or "").split("+"))], d)

    def test_a_cause_since_leaves_the_stance_stale(self):
        # the same stance with the bot's own up after its confirmation (the abandoned climb): the climb back as before
        ctl, out = self.go("up", 3, cause_t=0.0, stand=True)
        st = tagged(out, "step back")
        self.assertEqual([(i.state, i.action) for _t, i, _e, _r in st], [("RECOVER", "down")])


class TestStepBackIsTheFirstRung(unittest.TestCase):
    """the walk form: a genuine confirmation <= CARRY_S ago, the marker on that floor, the bot's own walk <= CARRY_S
    ago -> the reverse of that walk, step_s, an edge at the last confirmed spot, the travel leg abandoned."""

    def test_recovered_in_one_episode(self):
        st, hook = past_the_end(travel=True)
        m = Mock()
        ctl, out = m.run(MOVE, 20.0, hook)
        t, it, ep, rung = tagged(out, "step back")[0]
        self.assertGreaterEqual(t - st["t"], MOVE.step_after_s)
        self.assertEqual((it.state, it.action), ("RECOVER", "left"))                # the reverse of its walk right
        self.assertIn("leg abandoned", it.reason)                                   # travel: the existing abandon
        self.assertEqual((rung.act, rung.resp.key, rung.side_a, rung.cycles),
                         (("step", "walk", "left"), "left", "left", 0))           # walk A of the episode's cycle 1
        self.assertAlmostEqual(ctl.edges.get((P, "right")), st["sure"], places=6)   # the last confirmed spot
        held = [u for u, i, e, _ in out if e is ep and i.action]
        self.assertLessEqual(max(held) - min(held), MOVE.step_s)
        closed, plat = next((u, i.platform) for u, i, e, _ in out if u > t and e is None)   # a confirmed platform
        self.assertEqual(plat, P)                                                   # closed it (recovered)
        win = [i for u, i, _, _ in out if st["t"] <= u <= closed + 2.0]            # (the bias stays on afterwards)
        self.assertEqual([i.recovered for i in win if i.recovered], ["step back"])  # no edge (patrol-only), no probe
        self.assertFalse([i for i in win if i.accepted_level_change or i.state == "LATCHED"])
        self.assertTrue([i for u, i, _, _ in out if closed < u <= closed + 2.0 and i.state in ("SEARCH", "WAIT")])

    def budget_run(self, cause=False):
        """S4 (c): the same unexplained position past P's end, nothing answers; cause=True: a bot up / down / jump
        after P's last confirmation (the clock Controller._cause_t, set as tick() sets it for those keys)."""
        st, hook0 = past_the_end(travel=True)

        def hook(k, m, ctl):
            hook0(k, m, ctl)
            m.frozen = m.frozen or ("k" in st and k > st["k"] + 1)
            if cause and "k" in st and k == st["k"] + 2:
                ctl._cause_t = m.g.t
        m = Mock()
        ctl, out = m.run(MOVE, 50.0, hook)
        return ctl, out, tagged(out, "step back"), tagged(out, "probe")

    def test_one_budget_then_the_functional_stop(self):
        """ONE episode (no fresh budget after the step back): the step back is walk A of cycle 1, then the ladder's walk
        B, cycles 2 and 3, the functional stop. M2.3c (I3): the stance is ('stand', P) with no up / down / jump since
        P was confirmed - upright - so NO 'down' (was: B, down; then 2 x (A, B, down))."""
        ctl, out, sb, pr = self.budget_run()
        self.assertEqual(len(sb), 1)
        ep = sb[0][2]
        self.assertEqual(sb[0][3].resp.result, "none")                              # judged: no movement
        self.assertEqual(ctl.stance, ("stand", P))
        self.assertEqual([i.action for _, i, _, _ in pr], ["right"] + ["left", "right"] * (MOVE.probe_cycles - 1))
        self.assertFalse([i for _, i, _, _ in out if i.action == "down"])
        self.assertTrue(all(e is ep for _, _, e, _ in pr))                          # one episode, one budget
        self.assertEqual(pr[0][1].reason.split(":")[0], "probe 1.2")                # walk B of the SAME cycle 1
        self.assertEqual(pr[0][1].action, "right")                                  # the other way
        stop = [(u, i) for u, i, _, _ in out if i.state == "LATCHED"]
        self.assertTrue(stop and stop[0][1].reason.startswith("recovery exhausted (functional stop"), stop[:1])
        self.assertIn(f"after {MOVE.probe_cycles} probe cycles", stop[0][1].reason)
        self.assertFalse([i for u, i, _, _ in out if u > stop[0][0] and i.action])
        eps = {id(e) for u, _, e, _ in out if e is not None and u >= sb[0][0] and u < stop[0][0]}
        self.assertEqual(eps, {id(ep)})                                            # never a second episode

    def test_a_cause_since_the_confirmation_allows_the_down(self):
        """M2.3c: the same run with a bot vertical key after P's last confirmation: ('stand', P) is stale, the ladder
        keeps its 'down' (B, down; then 2 x (A, B, down)), then the functional stop."""
        ctl, out, sb, pr = self.budget_run(cause=True)
        self.assertEqual(ctl.stance, ("stand", P))                                 # (stale: a cause since)
        self.assertEqual([i.action for _, i, _, _ in pr], ["right", "down"] + ["left", "right", "down"] * 2)
        self.assertTrue([i for _, i, _, _ in out if i.state == "LATCHED"
                         and i.reason.startswith("recovery exhausted (functional stop")])

    def test_episode_ids_survive_a_copy(self):
        """M2.3c: the episode number is a plain int (Python 3.14 can neither copy nor pickle itertools.count): a
        copied or pickled controller numbers its next episode on from the last one."""
        ctl, _, sb, _ = self.budget_run()
        self.assertEqual((sb[0][2].id, ctl._ep_n), (1, 1))
        for twin in (copy.deepcopy(ctl), pickle.loads(pickle.dumps(ctl))):
            self.assertEqual((twin._ep_n, twin.episode.id), (1, 1))

    def test_upright(self):
        """the one rule for both 'down' rungs (Controller._upright)."""
        ctl = Controller(Mock().g.j, FarmConfig(), MOVE)
        ctl.platform, ctl._stand_t = P, 5.0
        for stance, cause, want in ((("stand", None), None, True), (("stand", P), None, True),
                                    (("stand", P), 4.9, True), (("stand", P), 5.0, False), (("stand", P), 6.0, False),
                                    (("stand", P + 1), None, False), (("hang", ROPE), None, False), (None, None, False)):
            with self.subTest(stance=stance, cause=cause):
                ctl.stance, ctl._cause_t = stance, cause
                self.assertEqual(ctl._upright(), want)
        ctl.platform, ctl.stance = None, ("stand", None)                           # start-up: = today's 'standing'
        self.assertTrue(ctl._upright())


class TestEdgeRung(unittest.TestCase):
    """the edge rule (ab53f16, unchanged conditions): at once, in patrol, the reading just past the end of the platform
    read <= CARRY_S ago, standing still -> the end recorded at that reading, the walk back - now the episode's first
    rung through Response (product); strict validation keeps its own SEARCH step and no episode."""

    def test_product_records_the_edge_and_steps_back_in_one_episode(self):
        st, hook = past_the_end()
        m = Mock()
        ctl, out = m.run(MOVE, 16.0, hook)
        t, it, ep, rung = tagged(out, "edge")[0]
        self.assertEqual((it.state, it.action), ("RECOVER", "left"))                # back toward the platform
        self.assertIn(f"just beyond the right end of platform {P}", it.reason)
        self.assertLess(t - st["t"], MOVE.step_after_s)                             # at once, not after a pause
        self.assertEqual((rung.act, rung.resp.key, rung.cycles), (("edge", "walk", "left"), "left", 0))
        self.assertAlmostEqual(ctl.edges.get((P, "right")), st["lp"], places=6)    # where P was last read
        closed, plat = next((u, i.platform) for u, i, e, _ in out if u > t and e is None)   # closed by the confirmed
        self.assertEqual(plat, P)                                                   # platform (recovered)
        win = [i for u, i, _, _ in out if st["t"] <= u <= closed + 2.0]            # (the bias stays on afterwards)
        self.assertEqual([i.recovered for i in win if i.recovered], ["edge"])       # one rung, no step back or probe
        self.assertFalse([i for i in win if i.state == "LATCHED"])
        self.assertAlmostEqual(ctl._span(P, 120.0)[1], st["lp"], places=6)        # the scan turns there now

    def test_strict_keeps_its_own_step(self):
        st, hook = past_the_end()
        m = Mock()
        ctl, out = m.run(STRICT, 16.0, hook)
        ed = [x for x in tagged(out, "edge") if x[0] < st["t"] + 3.0]
        self.assertTrue(ed)
        self.assertTrue(all(it.state == "SEARCH" and it.action == "left" and ep is None for _, it, ep, _ in ed))
        self.assertAlmostEqual(ctl.edges.get((P, "right")), st["lp"], places=6)
        self.assertFalse([it for _, it, _, _ in out if it.state == "RECOVER"])
        self.assertIsNone(ctl.episode)


class TestAfterOcclusion(unittest.TestCase):
    """after_occlusion (the ORM's reassessment, unchanged otherwise): no step back may reverse a walk from before the
    occlusion until the next genuine platform reading (review m2) - kept without the flag _stepped."""

    def scenario(self, occlusion, second_drop=False):
        st = {}

        def hook(k, m, ctl):
            if "k" not in st and ready(ctl, k) and m.g.s.x < END - 6:
                st["k"], st["t"] = k, m.g.t
                if occlusion:
                    ctl.after_occlusion(m.g.t)                       # the ORM acted; the first recognized tick
                m.score = 0.5                                        # registration not confirmed (not carried)
            if second_drop and "k" in st:
                if k == st["k"] + 40:
                    m.score = None                                   # confirmed again: genuine platform readings
                elif k == st["k"] + 60:
                    st["t2"] = m.g.t; m.score = 0.5
        m = Mock()
        ctl, out = m.run(MOVE, 20.0, hook)
        return st, ctl, out

    def test_positive_control(self):
        st, ctl, out = self.scenario(False)
        sb = tagged(out, "step back")
        self.assertEqual(len(sb), 1)
        t, it, ep, rung = sb[0]
        self.assertGreaterEqual(t - st["t"], MOVE.step_after_s)
        self.assertEqual(it.action, "left")                                        # the reverse of its walk right
        self.assertEqual(rung.resp.result, "unknown")                              # K1: invalid sensing, never 'none'

    def test_no_step_back_until_a_genuine_reading(self):
        st, ctl, out = self.scenario(True)
        self.assertFalse(tagged(out, "step back"))
        self.assertFalse([it for u, it, _, _ in out if u >= st["t"] and it.action])   # invalid sensing: no key at all
        st, ctl, out = self.scenario(True, second_drop=True)
        sb = tagged(out, "step back")
        self.assertEqual(len(sb), 1)                                                # after a genuine reading: again
        self.assertGreaterEqual(sb[0][0], st["t2"] + MOVE.step_after_s)

    def test_no_second_step_back_on_a_carried_confirmation(self):
        """review F1 (113ecf1 / SF1): after a step back (or any rung) no further step back until the next GENUINE
        platform reading. Registration lost, the step back ('unknown'), a CARRIED confirmation (score 0.75 at the same
        offset, < CARRY_S) closes the episode, the patrol walks, registration lost again < CARRY_S after the last
        genuine reading -> no second step back, no key at all (invalid sensing)."""
        st = {}

        def hook(k, m, ctl):
            if "k" not in st and ready(ctl, k) and m.g.s.x < END - 6:
                st["k"], st["t"] = k, m.g.t
                m.score = 0.5                                        # registration not confirmed
            elif "k" in st and k == st["k"] + 20:
                m.score = 0.75                                       # carried over (same offset, CARRY_MIN_FE)
            elif "k" in st and k == st["k"] + 28:
                st["t2"], st["closed"] = m.g.t, ctl.episode is None
                st["carried"] = ctl.last_loc is not None and ctl.last_loc.reason == "registration carried over"
                m.score = 0.5                                        # lost again
        m = Mock()
        ctl, out = m.run(MOVE, 14.0, hook)
        sb = tagged(out, "step back")
        self.assertTrue(sb and sb[0][0] < st["t2"])                                # the first step back ...
        self.assertTrue(st["closed"] and st["carried"], st)                       # ... its episode closed (carried)
        self.assertTrue([i for u, i, _, _ in out if sb[0][0] < u < st["t2"] and i.state in ("SEARCH", "WAIT", "TRAVEL")
                         and i.action in ("left", "right")])                       # the patrol walked
        self.assertEqual(len(sb), 1, [(round(u, 1), i.reason) for u, i, _, _ in sb])   # no second step back
        self.assertFalse([(u, i.action) for u, i, _, _ in out if u >= st["t2"] and i.action])   # nothing sent

    def test_the_episode_stays_open_after_the_reassessment(self):
        """review (c), M2.2 pinned: hidden at the unexplained reading past P's end in a travel leg (nothing answers), the
        LOCATED ladder acts; recognized again with the position still unexplained, the episode STAYS OPEN with that
        cycle counted ONCE - also when it replaced the step back's walk A in progress (ec5857c: twice) - the next M1 rung
        follows at once (no probe_after_s opening wait), no edge or step back is chosen while it is open, and after the
        budget the functional stop comes on a RECOGNIZED tick."""
        cfg = replace(MOVE, located_walk=True)
        for start in ("before the step back", "step back acting"):
            with self.subTest(start):
                st, hook0 = past_the_end(travel=True)

                def hook(k, m, ctl, start=start, st=st, hook0=hook0):
                    hook0(k, m, ctl)
                    m.frozen = "k" in st
                    ep = ctl.episode
                    if "h" not in st and "k" in st and (k == st["k"] + 2 if start == "before the step back" else
                                                        ep is not None and ep.act is not None and ep.act[0] == "step"):
                        st["h"] = k
                m = Mock()
                ctl, out = m.run(cfg, 30.0, hook, hide=lambda k, st=st: "h" in st and st["h"] <= k < st["h"] + 28)
                hid = [(u, i) for u, i, _, _ in out if i.state == "LOCATED"]
                self.assertEqual(len(hid), 28)
                self.assertTrue([i for _, i in hid if i.action])                # the LOCATED ladder acted
                self.assertEqual(len(m.re), 1)
                t_r, it0, ep, cycles = m.re[0]
                self.assertEqual((it0 and it0.recovered, cycles),
                                 ("abandoned" if start == "before the step back" else None, 1))   # counted once
                stop = next(u for u, i, _, _ in out if i.state == "LATCHED")
                self.assertTrue(all(e is ep for u, _, e, _ in out if t_r <= u < stop))   # the episode stays open
                pr = [(u, i.reason.split(":")[0]) for u, i, _, _ in tagged(out, "probe") if u > t_r]
                self.assertEqual([x for _, x in pr], [f"probe {c}.{r}" for c in (2, 3) for r in (1, 2, 3)])
                self.assertLess(pr[0][0] - t_r, cfg.probe_after_s)               # no opening wait
                self.assertEqual([i.recovered for u, i, _, _ in out if i.recovered in ("edge", "step back")],
                                 [] if start == "before the step back" else ["step back"])   # none after t_r
                self.assertTrue(stop > t_r and next(i for u, i, _, _ in out if u == stop).reason.startswith(
                    f"recovery exhausted (functional stop, not a safety stop)"))
                self.assertIn(f"after {cfg.probe_cycles} probe cycles", next(i for u, i, _, _ in out
                                                                             if u == stop).reason)

    def test_no_climb_back_of_an_occlusion_interrupted_climb(self):
        m = Mock(start_rope=(ROPE, 89.0))
        ctl = Controller(m.g.j, FarmConfig(), MOVE)
        q = ctl.world.links[ROPE]
        ctl.platform, ctl.mode, ctl.mode_t = q["bottom_platform"], "CLIMB", 0.0
        ctl.leg = Leg(ROPE, q["x"], "up", q["bottom_platform"], q["top_platform"])
        it = ctl.after_occlusion(0.0)
        self.assertEqual(it.recovered, "abandoned")                                 # the leg given up as before
        ctl, out = m.run(MOVE, 4.0, ctl=ctl)
        self.assertFalse(tagged(out, "step back"))
        self.assertTrue(tagged(out, "probe"))                                       # the probe after probe_after_s


class TestStandingEvidenceDatesFromTheRunStart(unittest.TestCase):
    """M2.3c (S9 smoke, Ant Tunnel 105050000 seed 1, production profile, delay 1 + 1): the mock grabs rope 1 at its
    bottom, the readings stay PLATFORM 5 through the 'up' presses, the leg is abandoned ('did not get onto rope 1')
    and the reading turns ROPE. A confirmation run begun BEFORE the bot's own 'up' is no standing evidence after it:
    the climb back (the character hangs) goes out as before 81664ba, and the session reaches no functional stop."""

    def test_climb_back_while_hanging(self):
        import test_smart_patrol_stage2 as T
        from msbot.smart_patrol import profile
        cfg, ecfg, lim = profile.product(combat=True, stand_jump_grab=True, located_walk=True, seconds=300.0)
        g = S.SimGame("105050000", 1, quantize=True, marker_lag=1, key_lag=1)
        g, ctl, ses, kb, eng, recs = T.run_keys("105050000", 1, 56.0, cfg=cfg, exec_cfg=ecfg, limits=lim, game=g)
        back = [r for r in recs if "climbing back down" in (r.get("reason") or "")]
        self.assertTrue(back, "no climb back")
        self.assertIsNotNone(back[0]["game_rope"])                                  # the mock: hanging on the rope
        self.assertEqual(back[0]["held"], ["down"])
        self.assertFalse([r for r in recs if r["state"] == "LATCHED"])


if __name__ == "__main__":
    unittest.main()
