"""M2.3b: the S4 / S5 scenarios of C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_DECISION_2026-12-04.md section 6.3
(M2_RECOVERY_OWNER.md increment 3). SIMULATED, closed loop, acceptance evidence (not tuning targets): the mock game
(tests/smart_patrol_sim.SimGame, The Forest South of Ellinia geometry, marker_lag 1 + key_lag 1, its `hidden` cover)
-> SmartPatrolSession -> Executor -> the real InputEngine on a fake keyboard -> keys -> the mock game, in the ONE
production profile (msbot/smart_patrol/profile.py). No game input of any kind.

S4 recovery completion: (a) a displacement during a rope leg, (b) the reading just beyond a platform end while standing
still (M3-G run 2), (c) the same unexplained position cycle after cycle -> the functional stop inside ONE budget.
S5 recognition loss (located_walk on): (a) patrol walks into cover, (b) a travel leg's approach lies in cover, (c) no
platform yet and the start-up walk enters cover (P-10c; M6: the walk rungs act, no 'down'), (d) never recognized.
Every S5 run is checked from the session's own rows and the fake keyboard: 'character lost' at its limit from the first
unrecognized tick (I8); while not recognized only left / right and the ladder's 'down' (I2); nothing accepted or
verified while hidden (I4); never an attack or a potion key."""
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import VitalObs  # noqa: E402
from msbot.smart_patrol import profile as PROFILE  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol.controller import Controller  # noqa: E402
from msbot.smart_patrol.executor import SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402

FSOE = "100040000"
LAG = dict(marker_lag=1, key_lag=1)                    # delay 1 + 1 (SIMULATOR ASSUMPTION, section 6.2)
WALK = {"left", "right"}
POTION_KEY = "delete"                                  # the lab's HP potion key (configured: the gate is armed)


def farm_cfg():
    return FarmConfig(hp_potion_key=POTION_KEY, hp_potion_pct=50.0)


def loop(game, seconds, *, combat, located_walk, hook=None, low_hp_hidden=False):
    """closed loop = tests/test_smart_patrol_stage2.run_keys (same session, executor, InputEngine, fake keyboard and the
    same keys -> mock mapping), in the production profile. A thin local variant because run_keys' hook does not receive
    the controller (S4 / S5 place a disturbance when a leg is in a given state) and its rows do not carry the open
    recovery episode or the tick's key presses (one outcome per episode; keys while not recognized).
    Each row is the session's own log row plus: rec (recognized on that tick), ep (the controller's open episode after
    the tick), cycles, downs (keys pressed down on that tick), game_platform / game_rope. (The session's own row
    carries M2.3a's 'episode' [id, cycles] and 'stance': session_checks reads those.)
    low_hp_hidden: HP reads 45 % (< the potion level 50 %, > the 30 % stop) on unrecognized ticks - the potion gate is
    then asked on exactly the ticks where it must not send."""
    cfg, ex, lim = PROFILE.product(combat=combat, located_walk=located_walk, seconds=1e9)
    lim = replace(lim, max_climb_attempts=None)          # product behaviour (the supervised tool's cap is a test bound)
    kb, es, clk, eng = T.rig()
    ctl = Controller(game.j, farm_cfg(), cfg)
    tmp = Path(tempfile.mkdtemp())
    ses = SmartPatrolSession(ctl, eng, es, tmp, ex, lim, clock=clk)
    rows, n_ev = [], 0
    for k in range(int(seconds / S.TICK)):
        clk.t = game.t
        if hook:
            hook(k, game, ctl)
        o, off, mv = game.observe()
        if low_hp_hidden and o.player is None:
            o = replace(o, hp=VitalObs(45.0))
        rec = ses.tick(o, off, mv, image=game.screen())
        new = kb.events[n_ev:]; n_ev = len(kb.events)
        rec.update(rec=o.player is not None, ep=ctl.episode, cycles=None if ctl.episode is None else ctl.episode.cycles,
                   downs=[key for e, key in new if e == "down"], game_platform=game.s.platform, game_rope=game.s.rope)
        rows.append(rec)
        eng.check_leases()                                             # the watchdog pass
        pulsed = {key for e, key in new if e == "down"}
        held = kb.down_keys
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if ex.key_jump in pulsed else [])
        act = ("+".join(toks) if len(toks) > 1 and toks != ["up", "jump"] else
               "jump_up" if toks == ["up", "jump"] else
               next((a for a in ("left", "right", "up", "down") if a in held), None)
               or next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
               or ("attack" if ex.key_attack in pulsed else None))
        game.apply(act)
    ses.early = ses.stopped                                            # stopped BEFORE the end of the run?
    ses.stop(); shutil.rmtree(tmp, True)
    return ctl, ses, kb, ex, rows


def cover(g, p, x0, x1):
    """a `hidden` region over platform p between x0 and x1 (its surface +-2 px; FSoE platforms are sloped)."""
    ys = [g.w.surface_y(p, x0 + (x1 - x0) * i / 20.0) for i in range(21)]
    return (x0, x1, min(ys) - 2.0, max(ys) + 2.0)


class Cover:
    """a ONE-SHOT `hidden` region (SimGame's callable form): it hides the character inside it until the character first
    leaves it again, then never (one occlusion per scenario)."""

    def __init__(self, region):
        self.region, self.entered, self.done = region, False, False

    def __call__(self, gx, gy):
        x0, x1, y0, y1 = self.region
        inside = not self.done and x0 <= gx <= x1 and y0 <= gy <= y1
        self.entered = self.entered or inside
        self.done = self.done or (self.entered and not inside)
        return inside


def biased(g, st):
    """the mock with st['bias'] (minimap px) added to the marker x - the coarse x bias of the M3-G run 2 class."""
    real = g.observe

    def observe():
        o, off, mv = real()
        if st.get("bias"):
            o = replace(o, marker=(o.marker[0] + st["bias"], o.marker[1]))
        return o, off, mv
    g.observe = observe
    return g


def frozen(g, st):
    """the mock in which no key moves the character while st['frozen'] (nothing answers the ladder's rungs)."""
    real = g.apply
    g.apply = lambda act: real(None if st.get("frozen") else act)
    return g


def runs(rows, pred):
    """[(first index, last index)] of the maximal runs of rows that satisfy pred."""
    out, a = [], None
    for i, r in enumerate(rows):
        if pred(r) and a is None:
            a = i
        elif not pred(r) and a is not None:
            out.append((a, i - 1)); a = None
    if a is not None:
        out.append((a, len(rows) - 1))
    return out


def episodes(rows):
    """[(episode, first row, last row, outcomes)] from the rows (what the intents and rows show today, before M2.3a's
    episode table): 'exhausted' = the functional stop on one of its rows; 'leg abandoned' = an abandon while it is open
    (or on its opening row); at its close (the first row without it): 'displaced' on a displaced row, else 'recovered'
    on a confirmed platform; still open at the end: 'open'."""
    out, seen = [], {}
    for i, r in enumerate(rows):
        e = r["ep"]
        if e is not None and id(e) not in seen:
            seen[id(e)] = len(out); out.append([e, i, i, []])
        if e is not None:
            out[seen[id(e)]][2] = i
    for item in out:
        e, a, b, oc = item
        mine = rows[a:b + 1]
        if [r for r in mine + rows[b + 1:b + 2] if r["recovered"] == "abandoned" or "leg abandoned" in
                (r["reason"] or "") + (r.get("located") or "")]:          # (the ORM's reassessment: the 'located' note)
            oc.append("leg abandoned")
        if [r for r in mine if r["state"] == "LATCHED" and (r["reason"] or "").startswith("recovery exhausted")]:
            oc.append("exhausted")
        elif b + 1 < len(rows):
            close = rows[b + 1]
            oc.append("displaced" if close["recovered"] == "displaced" else
                      "recovered" if close["platform"] is not None and close["ep"] is None else "other")
        else:
            oc.append("open")
    return [tuple(x) for x in out]


class Checks(unittest.TestCase):
    def checker(self, rows, outcomes):
        """M2.3a's checker on the session's own rows: I1-I8 and I5 with 0 violations, and the episode table's outcomes
        (source 'episode'). SubTests, so the scenario's own assertions still run when one fails."""
        inv = SC.invariants(rows, probe_cycles=3, lost_s=3.0)
        rec = SC.recovery(rows, probe_cycles=3)
        with self.subTest("I1-I8 and I5: 0 violations"):
            self.assertEqual({k: x for k, x in inv.items() if k != "exceptions" and x}, {})
            self.assertEqual(rec["i5"], [])
        with self.subTest("episode table"):
            self.assertEqual(rec["source"], "episode")
            self.assertEqual([(e["outcome"], e["candidates"]) for e in rec["episodes"]], outcomes)
        return inv, rec

    def s5_invariants(self, rows, kb, ex, lim_s=3.0):
        """I8, I2, I4 and no attack / potion key, from the session's rows and the fake keyboard; returns the runs of
        unrecognized ticks."""
        hid = runs(rows, lambda r: not r["rec"])
        self.assertTrue(hid, "never unrecognized: the scenario did not run")
        stops = [i for i, r in enumerate(rows) if r["sent"] == "character lost"]
        for a, b in hid:
            t0 = rows[a]["t"]
            lost = [i for i in stops if a <= i <= b]
            if rows[b]["t"] - t0 >= lim_s:                                   # recognition stayed lost: the stop, at its
                self.assertTrue(lost, (t0, rows[b]["t"]))                    # limit from the first unrecognized tick
                self.assertGreaterEqual(rows[lost[0]]["t"] - t0, lim_s - 1e-9)        # (I8: within the limit + 1 tick)
                self.assertLess(rows[lost[0]]["t"] - t0, lim_s + S.TICK - 1e-9)
            else:
                self.assertFalse(lost, (t0, rows[b]["t"]))
        for r in rows:
            if r["rec"]:
                continue
            self.assertLessEqual(set(r["downs"]) | set(r["held"]), WALK | {"down"}, (r["t"], r["reason"]))   # I2
            if "down" in r["downs"]:
                self.assertIn("rung C", r["reason"], r["t"])                           # the ladder's 'down' only
            self.assertNotIn(ex.key_attack, r["downs"], r["t"])
            self.assertNotIn(POTION_KEY, r["downs"], r["t"])
            self.assertFalse(r["level_change"] or r["verified"], (r["t"], r["reason"]))            # I4
        for r in rows:                                                                             # I4: inside an episode
            if r["ep"] is not None:
                self.assertFalse(r["level_change"], (r["t"], r["reason"]))
        return hid


MONSTERS_8 = dict(n_monsters=3, monster_spans=[(8, 50.0, 94.0)])     # combat has targets where the bot is hidden
MONSTERS_14 = dict(n_monsters=3, monster_spans=[(14, 66.0, 96.0)])   # ... or below it (platform 8 empty: it travels)


class TestS5RecognitionLoss(Checks):
    """S5: the character not recognized while the marker, registration and HP stay valid (combat + located walk)."""

    def test_a_patrol_walks_into_cover(self):
        """(a) patrolling platform 8, cover 4 px ahead of the walking character: the located walk only (no rung, no
        episode), reacquired by sight, the patrol resumed."""
        st = {}

        def hook(k, g, ctl):
            if ("t" not in st and g.t > 6.0 and ctl.mode == "FARM" and ctl.platform == 8 and ctl._prev_walk in WALK
                    and 55.0 <= g.s.x <= 85.0):
                x0 = g.s.x + 1.5 if ctl._prev_walk == "right" else g.s.x - 5.5
                g.hidden = Cover(cover(g, 8, x0, x0 + 4.0)); st["t"] = g.t
        g = S.SimGame(FSOE, 1, start=(8, 60.0), hidden=[], **MONSTERS_8, **LAG)
        ctl, ses, kb, ex, rows = loop(g, 30.0, combat=True, located_walk=True, hook=hook, low_hp_hidden=True)
        hid = self.s5_invariants(rows, kb, ex)
        self.assertEqual(len(hid), 1)
        a, b = hid[0]
        self.assertGreaterEqual(b - a + 1, 3)                                         # hidden for several ticks
        self.assertTrue(all(r["state"] == "LOCATED" and r["action"] in WALK | {None} for r in rows[a:b + 1]))
        self.assertTrue([r for r in rows[a:b + 1] if r["action"] in WALK])            # it walked
        self.assertEqual((ses.orm.rungs, ses.events["occlusion rung"]), (0, 0))       # the located walk, no ladder rung
        self.assertFalse([r for r in rows if r["ep"] is not None and r["t"] >= st["t"]])   # no episode
        after = rows[b + 1:]
        self.assertTrue(after and after[0]["rec"])                                    # reacquired by sight
        self.assertTrue([r for r in after if r["state"] in ("SEARCH", "APPROACH", "ATTACK")])   # the patrol resumed
        self.assertTrue([r for r in after if ex.key_attack in r["downs"]])            # (combat goes on afterwards)
        self.assertIsNone(ses.early)
        self.checker(rows, [])                                   # the located walk: no episode

    def test_b_travel_approach_in_cover(self):
        """(b) platform 8 empty, the travel leg to rope 2 (down to 14), cover over its last 4 px before the rope and 2 px
        past it: no key until still and START_S, LOCATED rungs inside 3 s, reacquired; at reacquisition the leg is
        abandoned through the existing path and the episode reassessed (closed by a confirmed platform); nothing
        verified."""
        st = {}

        def hook(k, g, ctl):
            if "t" not in st and ctl.mode == "TRAVEL" and ctl.leg is not None and ctl.leg.start == 8:
                rx = ctl.world.links[ctl.leg.rope]["x"]
                z = (rx - 4.0, rx + 2.0) if g.s.x < rx else (rx - 2.0, rx + 4.0)
                g.hidden = Cover(cover(g, 8, *z)); st.update(t=g.t, rope=ctl.leg.rope)
        g = S.SimGame(FSOE, 1, start=(8, 60.0), hidden=[], **MONSTERS_14, **LAG)
        ctl, ses, kb, ex, rows = loop(g, 40.0, combat=True, located_walk=True, hook=hook, low_hp_hidden=True)
        self.assertIn("t", st, "no travel leg from platform 8")
        hid = self.s5_invariants(rows, kb, ex)
        a, b = hid[0]
        t0 = rows[a]["t"]
        self.assertTrue(all(r["state"] == "LOCATED" for r in rows[a:b + 1]))
        rungs = [r for r in rows[a:b + 1] if r["action"] is not None]
        self.assertTrue(rungs and all(r["t"] - t0 < 3.0 for r in rungs))            # LOCATED rungs inside 3 s
        self.assertTrue(all("rung" in r["reason"] for r in rungs))
        self.assertGreaterEqual(rungs[0]["t"] - rows[a - 1]["t"], 0.8 - 1e-9)        # START_S after the last recognition
        self.assertGreater(ses.events["occlusion rung"], 0)
        self.assertLess(rows[b]["t"] - t0, 3.0)                                       # reacquired before the stop
        re = rows[b + 1]
        self.assertTrue(re["rec"])
        self.assertIn("reacquired after an occlusion recovery", re.get("located") or "")
        self.assertIn("travel interrupted by an occlusion recovery - not resumed - leg abandoned", re["located"])
        eps = [e for e in episodes(rows) if a <= e[1] <= b]
        self.assertEqual(len(eps), 1)                                                 # one episode: the LOCATED rungs
        e, ea, eb, oc = eps[0]
        self.assertTrue(rows[eb + 1]["platform"] == 8 and rows[eb + 1]["ep"] is None)   # closed by the confirmed platform
        self.assertEqual(oc, ["leg abandoned", "recovered"])     # TODAY: two outcomes (M2.2 Minor 10; M2.3a's table)
        self.assertFalse([r for r in rows[a:eb + 2] if r["level_change"] or r["verified"]])   # nothing verified
        self.assertIsNone(ses.early)
        inv, rec = self.checker(rows, [("leg abandoned", ["leg abandoned", "recovered"])])
        self.assertEqual(rec["episodes"][0]["rungs"], {"located": 1})                 # rung A walked out of cover

    def test_c_startup_walk_into_cover(self):
        """(c) beside ropes 2 / 3 on platform 8 before any platform: the start-up walk left enters cover. M6 (P-10c,
        user-approved 2026-12-06; was: no key while hidden): LOCATED before the first platform too - the start-up
        episode's ladder walks rung A (the start-up walk's side) and B the other way, walk keys only, never 'down'
        before a platform. Here A goes deeper into the cover and B back, so the unchanged stop 3 s after the first
        unrecognized tick ends the session; nothing is accepted or verified while hidden."""
        g = S.SimGame(FSOE, 1, start=(8, 89.3), hidden=[], **MONSTERS_8, **LAG)
        g.hidden = [cover(g, 8, 80.0, 88.8)]
        ctl, ses, kb, ex, rows = loop(g, 10.0, combat=True, located_walk=True, low_hp_hidden=True)
        hid = self.s5_invariants(rows, kb, ex)
        a, b = hid[0]
        self.assertTrue([r for r in rows[:a] if r["recovered"] == "startup step"])   # the start-up walk led there
        self.assertIsNone(rows[a]["platform"])
        walks = [r for r in rows[a:] if r["downs"]]
        self.assertEqual([(r["downs"], r["reason"].split(": ")[1][:6]) for r in walks],
                         [(["left"], "rung A"), (["right"], "rung B")])             # walk keys only, A then B
        self.assertIn("toward the nearest spot where a sample is possible", walks[0]["reason"])   # the start-up side
        self.assertTrue(all(r["t"] - rows[a]["t"] < 3.0 for r in walks))             # inside the 3 s
        self.assertFalse([r for r in rows[a:] if set(r["held"]) - WALK])            # never a vertical key
        self.assertTrue(all(r["platform"] is None for r in rows[a:]))                # nothing confirmed while hidden
        self.assertEqual(ses.early, "character lost")
        self.assertAlmostEqual(next(r["t"] for r in rows if r["sent"] == "character lost") - rows[a]["t"], 3.0)
        inv, rec = self.checker(rows, [("unresolved", ["unresolved"])])   # the start-up episode, open at the stop
        self.assertEqual(rec["episodes"][0]["end"], "character lost")

    def test_d_never_recognized(self):
        g = S.SimGame(FSOE, 1, start=(8, 60.0), hidden=lambda gx, gy: True, **MONSTERS_8, **LAG)
        ctl, ses, kb, ex, rows = loop(g, 6.0, combat=True, located_walk=True, low_hp_hidden=True)
        self.s5_invariants(rows, kb, ex)
        self.assertFalse([e for e in kb.events if e[0] == "down"])
        self.assertEqual(ses.early, "character lost")
        self.assertAlmostEqual(next(r["t"] for r in rows if r["sent"] == "character lost"), 3.0)
        self.checker(rows, [])


END_8 = 94.6                                          # platform 8's right end (geometry px)


def at_the_end(st, bias):
    """hook (movement-only patrol on platform 8): walking right near its right end, the character is put AT that end
    and the marker x gets `bias` (the reading then lies bias px beyond the end: the M3-G run 2 class); records the
    hook time and the last on-platform reading."""
    def hook(k, g, ctl):
        if ("t" not in st and g.t > 4.0 and ctl.mode == "FARM" and ctl.platform == 8 and ctl._prev_walk == "right"
                and g.s.x > END_8 - 8.0):
            g.s = State(platform=8, x=END_8); st.update(t=g.t, bias=bias)
    return hook


class TestS4RecoveryCompletion(Checks):
    """S4: one episode per pause, one outcome, the existing re-plan / abandon paths (movement-only product profile:
    the M3-G sessions' configuration; delay 1 + 1)."""

    def test_a_displacement_during_a_rope_leg(self):
        """(a) climbing rope 2 / 3 from platform 14 up to 8 (observed climbing), the character lands on the ground
        (platform 0): never the leg's arrival, re-planned from the landing platform. Knocked 4 px sideways: the
        displaced path at once; straight down at the rope's x: the climb's no-progress abandon first (the 'still at the
        rope's x' rule reads the ground there as the rope), then displaced - two separate events, no episode."""
        for name, dx, expect in (("knocked sideways", -4.0, ["displaced"]),
                                 ("straight down", 0.0, ["abandoned", "displaced"])):
            with self.subTest(name):
                st = {}

                def hook(k, g, ctl, st=st, dx=dx):
                    if "t" not in st and ctl.mode == "CLIMB" and g.s.rope is not None and ctl.climb_advanced:
                        st.update(t=g.t, leg=(ctl.leg.start, ctl.leg.to))
                        g.s = State(platform=0, x=g.w.links[g.s.rope]["x"] + dx)
                g = S.SimGame(FSOE, 1, start=(14, 75.0), n_monsters=0, **LAG)
                ctl, ses, kb, ex, rows = loop(g, 20.0, combat=False, located_walk=False, hook=hook)
                self.assertEqual(st.get("leg"), (14, 8), st)
                after = [r for r in rows if r["t"] >= st["t"]]
                ev = [r for r in after if r["recovered"]]
                self.assertEqual([r["recovered"] for r in ev], expect, [(r["t"], r["reason"]) for r in ev])
                d = ev[-1]
                self.assertEqual(d["platform"], 0)
                self.assertIn("displaced, re-planning from platform 0", d["reason"])
                self.assertLess(d["t"] - st["t"], 2.0)
                self.assertFalse([r for r in after if r["level_change"]])                  # never counted
                self.assertFalse([r for r in after if r["ep"] is not None and r["t"] <= d["t"]])   # no episode
                self.assertTrue(all(r["platform"] == 0 for r in after if r["t"] > d["t"]))   # re-planned from 0
                self.assertTrue([r for r in after if r["t"] > d["t"] and r["state"] in ("SEARCH", "JUMP", "TRAVEL")])
                self.assertIsNone(ses.early)
                self.checker(rows, [])                       # the displaced path: no episode

    def test_b_reading_beyond_a_platform_end(self):
        """(b) the character at platform 8's right end, standing; the reading beyond that end.
        0.6 px (M3-G run 2): Step 2's stance holds the reading as platform 8 (END_TOL 1.5) - no pause, no episode,
        the patrol turns there; the edge rung is NOT reached. 2.5 px (beyond END_TOL): the pause, then the edge rung at
        once - the edge recorded at the last platform reading, the walk back, one episode closed by the confirmed
        platform (recovered)."""
        st = {}
        g = biased(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st)
        ctl, ses, kb, ex, rows = loop(g, 12.0, combat=False, located_walk=False, hook=at_the_end(st, 0.6))
        after = [r for r in rows if r["t"] > st["t"]]
        beyond = [r for r in after if r["marker"] and r["offset"] and r["marker"][0] - r["offset"][0] > END_8 + 0.5]
        self.assertTrue(beyond, "the reading never lay beyond the end")
        self.assertTrue(all(r["loc"][0] == "PLATFORM" and r["loc"][1] == 8 for r in beyond))
        self.assertIn("stance: standing on platform 8", beyond[0]["loc"][5])
        self.assertFalse([r for r in after if r["state"] in ("PAUSED", "RECOVER", "LATCHED") or r["ep"] is not None])
        self.assertFalse(ctl.edges)
        self.assertIsNone(ses.early)
        self.checker(rows, [])                                   # held by the stance: no episode

        st = {}
        g = biased(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st)
        ctl, ses, kb, ex, rows = loop(g, 12.0, combat=False, located_walk=False, hook=at_the_end(st, 2.5))
        k = next(i for i, r in enumerate(rows) if r["recovered"] == "edge")
        r = rows[k]
        self.assertEqual((r["state"], r["action"]), ("RECOVER", "left"))
        self.assertIn("just beyond the right end of platform 8 (standing still): edge recorded", r["reason"])
        self.assertLess(r["t"] - st["t"], ctl.cfg.step_after_s)                       # at once, not after a pause
        last = next(q for q in reversed(rows[:k]) if q["loc"] and q["loc"][0] == "PLATFORM" and q["loc"][1] == 8)
        self.assertAlmostEqual(ctl.edges[(8, "right")], last["loc"][2], delta=0.051)  # the last platform reading
        eps = episodes(rows)
        self.assertEqual([e[3] for e in eps], [["recovered"]])                       # one episode, one outcome
        e, a, b, _ = eps[0]
        self.assertEqual(rows[b + 1]["platform"], 8)
        self.assertEqual([q["recovered"] for q in rows[a:b + 2] if q["recovered"]], ["edge"])   # one rung
        self.assertFalse([q for q in rows if q["state"] == "LATCHED"])
        self.assertIsNone(ses.early)
        inv, rec = self.checker(rows, [("recovered", ["recovered"])])
        self.assertEqual(rec["episodes"][0]["rungs"], {"edge": 1})

    def test_c_the_same_unexplained_position_until_the_functional_stop(self):
        """(c) as (b) at 2.5 px, but nothing the ladder does moves the character (frozen): the edge rung is walk A of
        cycle 1, then B; cycles 2 and 3 (A, B); the functional stop at the same spot - ONE episode, ONE budget
        (probe_cycles), no other handler opens a second episode or resets it. The lead's I3 decision (b1ec5b1): no
        recovery 'down' while the stance is upright - here ('stand', 8), no up / down / jump since its confirmation -
        so each cycle ends after its two walks (before b1ec5b1: a third rung, 'down', in every cycle; M2.2 Minor 9)."""
        st = {}
        hook0 = at_the_end(st, 2.5)

        def hook(k, g, ctl):
            hook0(k, g, ctl)
            st["frozen"] = "t" in st and g.t > st["t"] + 0.15
        g = frozen(biased(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st), st)
        ctl, ses, kb, ex, rows = loop(g, 30.0, combat=False, located_walk=False, hook=hook)
        eps = episodes(rows)
        self.assertEqual(len(eps), 1, [(rows[e[1]]["t"], e[3]) for e in eps])
        e, a, b, oc = eps[0]
        self.assertEqual(oc, ["exhausted"])
        tags = [q["reason"].split(":")[0] for q in rows if q["recovered"] in ("edge", "probe", "step back")]
        self.assertEqual(tags[1:], [f"probe {c}.{r}" for c in (1, 2, 3) for r in (1, 2)][1:])   # A and B only
        self.assertEqual(rows[a]["recovered"], "edge")                                # walk A of cycle 1
        stop = next(q for q in rows if q["state"] == "LATCHED")
        self.assertTrue(stop["reason"].startswith("recovery exhausted (functional stop, not a safety stop)"))
        self.assertIn(f"after {ctl.cfg.probe_cycles} probe cycles", stop["reason"])
        self.assertEqual(ses.early, stop["reason"])
        self.assertTrue(all(q["ep"] is e for q in rows[a:] ))                         # never a second episode
        self.assertEqual(max(q["cycles"] for q in rows[a:]), ctl.cfg.probe_cycles)
        self.assertFalse([q for q in rows if q["t"] > stop["t"] and q["downs"]])
        upright = [q for q in rows[a:] if q["stance"] == ["stand", 8]]
        self.assertEqual(len(upright), len(rows[a:]))                                 # upright the whole episode ...
        self.assertFalse([q["t"] for q in upright if "down" in q["downs"] or "down" in q["held"]
                          or "down" in (q["action"] or "").split("+")])              # ... so never a 'down' key (I3)
        self.assertFalse([q["t"] for q in rows if "down" in q["downs"]])              # (none at all in the run)
        self.assertEqual(stop["marker"], rows[a]["marker"])                           # the stop at the same spot
        inv, rec = self.checker(rows, [("exhausted", ["exhausted", "unresolved"])])
        self.assertEqual(rec["episodes"][0]["rungs"], {"edge": 1, "probe": 5})


if __name__ == "__main__":
    unittest.main()
