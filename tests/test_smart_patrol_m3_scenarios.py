"""M3.4: the S6 / S7 / S8 scenarios of C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/ARCHITECTURE_DECISION_2026-12-04.md
section 6.3 (M3_POLICY.md increment M3.4). TESTS ONLY, written against d04cf2f (m2-recovery-owner-offline): they pin
TODAY's sent / not-sent decisions, refusal texts and stop ticks, so the M3.1 / M3.2 refactor (identity-preserving) can be
checked against them. SIMULATED, closed loop: the existing mocks -> SmartPatrolSession -> Executor -> the real
InputEngine on a fake keyboard -> keys -> the mock. ONE production profile (msbot/smart_patrol/profile.py), delay 1 + 1
(marker_lag / key_lag, SIMULATOR ASSUMPTION). No game input of any kind.
STATUS (developer B, 2026-12-05): S6 (a-e), S7 (two overlap orders, CombatGame: hidden + `unreadable` + `outages`)
and S8 (6 injections x rung / rope leg) written; all pass at d04cf2f.

Reuse (no new simulator): PhysGame (tests/smart_patrol_sim_drops.py) for a TRUE air phase; CombatGame
(tests/smart_patrol_sim_vitals.py) already carries `hidden` (SimGame), HP-unreadable windows (VitalsGame) and R-B8
outages in one class; SimGame for S8. PhysGame x VitalsGame cannot be composed by inheritance (both own `self.v`: walking
speed vs the HP dict), and S6 needs only an HP READING, so S6 sets the HP the frame shows through a test-side window
(`st['hp']`; SIMULATOR ASSUMPTION: a potion that went out restores the bar - the window ends there). No composed game.

Already covered elsewhere (cited, not duplicated):
  - scripted (fake controller) potion gate: tests/test_smart_patrol_potions.py - TestJumpLegPotions (approach sent; run-up
    / fly / land / other platform / rope / uncertain dry run), test_platform_only_never_on_a_rope_climbing_jumping_or_paused,
    test_no_potion_on_stale_missing_or_unreadable_frames, test_the_hp_safety_stop_is_unchanged_and_wins;
  - every stop releases every key (scripted): tests/test_smart_patrol_i1_safety.py
    test_every_stop_path_releases_every_key, test_stale_observation_pauses_with_no_key_held;
  - authorization withdrawn in the session tool (its 1 s check, the stop text, every key released):
    tests/test_input_owner_lifecycle.py test_a_capability_withdrawn_while_running_stops_the_session. Here only its effect
    on a running session (SmartPatrolSession.stop(reason), exactly what the tool calls) during a rung / a rope leg."""
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
import test_smart_patrol_m2_scenarios as M2  # noqa: E402
import test_smart_patrol_stage2 as T  # noqa: E402
from smart_patrol_sim_drops import PhysGame  # noqa: E402
from smart_patrol_sim_vitals import CombatGame  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import Status, VitalObs  # noqa: E402
from msbot.smart_patrol import profile as PROFILE  # noqa: E402
from msbot.smart_patrol.controller import Controller  # noqa: E402
from msbot.smart_patrol.executor import SmartPatrolSession  # noqa: E402
from msbot.smart_patrol.monster_source import usable  # noqa: E402

FSOE = M2.FSOE
LAG = M2.LAG
WALK = M2.WALK
POT = M2.POTION_KEY                                   # 'delete' at 50 % (the lab's configuration)
LOW, OK_HP = 45.0, 80.0                               # below the potion level, above the 30 % stop / after a potion
DRY = "(dry run) would drink HP potion (delete) at 45%"
SENT = "HP potion (delete) at 45%"


def run(game, seconds, *, combat, located_walk=False, hook=None, until=None, potions=True, st=None):
    """the ONE runner of M3.4 = tests/test_smart_patrol_m2_scenarios.loop (same session, executor, InputEngine, fake
    keyboard, production profile, rows) plus what S6-S8 need and loop has no place for:
      - the hook gets (k, game, ctl, ses, es, rows, st) and may set, for the NEXT observation:
        st['hp'] (HP the frame shows, None = the game's own), st['stale'] (frame 1 s old), st['fg'] False (game not in
        front: the frame AND the InputEngine's foreground test), st['reg'] (registration at another offset, score 0.30),
        st['nomarker'] (marker not found);
      - the key mapping of run_phys (a lone jump pulse, 'down+jump') and of run_vitals (an attack pulse; the potion key
        is delivered to the game when it can drink);
      - per-row truth: rec, hp_read, mv_usable / mv_t, air (PhysGame), game_platform / game_rope / game_x, downs, kb
        (keys down on the fake keyboard after the tick), ep / cycles.
    until(game, ctl, rows) ends the run early (the session is stopped as loop does)."""
    cfg, ex, lim = PROFILE.product(combat=combat, located_walk=located_walk, seconds=1e9)
    lim = replace(lim, max_climb_attempts=None)
    st = {} if st is None else st; st.setdefault("fg", True)     # the caller may keep it (hook state)
    kb, es, clk, eng = T.rig(lambda: st["fg"])
    ctl = Controller(game.j, M2.farm_cfg() if potions else FarmConfig(), cfg)
    tmp = Path(tempfile.mkdtemp())
    ses = SmartPatrolSession(ctl, eng, es, tmp, ex, lim, clock=clk)
    rows, n_ev = [], 0
    for k in range(int(seconds / S.TICK)):
        clk.t = game.t
        if hook:
            hook(k, game, ctl, ses, es, rows, st)
        o, off, mv = game.observe()
        if st.get("hp") is not None and o.hp is not None:
            o = replace(o, hp=VitalObs(st["hp"]))
        if st.get("stale"):
            o = replace(o, t=o.t - 1.0)
        if not st["fg"]:
            o = replace(o, foreground=False)
        if st.get("reg"):
            off = (off[0] + 3, off[1] + 2, 0.30)
        if st.get("nomarker"):
            o = replace(o, marker=None, marker_status=Status.NOT_FOUND)
        rec = ses.tick(o, off, mv, image=game.screen())
        new = kb.events[n_ev:]; n_ev = len(kb.events)
        rec.update(rec=o.player is not None, hp_read=o.hp is not None, mv_usable=usable(mv, clk.t, cfg.max_monster_age_s),
                   mv_t=None if mv is None else mv.picture_t, air=getattr(game, "air", None) is not None,
                   ep=ctl.episode, cycles=None if ctl.episode is None else ctl.episode.cycles,
                   downs=[key for e, key in new if e == "down"], game_platform=game.s.platform, game_rope=game.s.rope,
                   game_x=None if game.s.platform is None else round(game.s.x, 2))
        rows.append(rec)
        eng.check_leases()                                             # the watchdog pass
        rec["kb"] = sorted(kb.down_keys)
        pulsed = {key for e, key in new if e == "down"}
        if POT in pulsed and hasattr(game, "drink"):
            game.drink("hp")
        held = kb.down_keys
        toks = [a for a in ("left", "right", "up", "down") if a in held] + (["jump"] if ex.key_jump in pulsed else [])
        if toks == ["up", "jump"]:
            act = "jump_up"
        elif len(toks) > 1 or toks == ["jump"]:
            act = "+".join(toks)
        elif toks:
            act = toks[0]
        else:
            act = (next((("tap_" + key) for key in ("left", "right") if key in pulsed), None)
                   or ("attack" if ex.key_attack in pulsed else None))
        game.apply(act)
        if until and until(game, ctl, rows):
            break
    ses.early = ses.stopped
    ses.stop(); shutil.rmtree(tmp, True)
    return ctl, ses, kb, ex, rows


def low_hp(when):
    """hook: from the first tick on which when(game, ctl, rows) holds, the frame shows HP 45 % (< the 50 % potion level,
    > the 30 % stop) until a potion key went out, then 80 % (the potion worked: SIMULATOR ASSUMPTION). Each start is
    recorded in st['low'], each potion in st['drank']."""
    def hook(k, g, ctl, ses, es, rows, st):
        if rows and POT in rows[-1]["downs"] and st.get("hp") == LOW:
            st["hp"] = OK_HP; st.setdefault("drank", []).append(rows[-1]["t"])
        if when(g, ctl, rows, st) and st.get("hp") != LOW:
            st["hp"] = LOW; st.setdefault("low", []).append(g.t)
    return hook


def pots(rows):
    return [r for r in rows if POT in r["downs"]]


class TestS6Potions(unittest.TestCase):
    """S6 (product, movement-only, HP potion 'delete' at 50 %): HP falls below the potion level in five phases. Sent /
    not sent as d04cf2f decides, and every refusal visible in the row's 'potion' note ('(dry run) would drink ...').
    The HP floor stop (30 %) is never reached here (45 %): its precedence is tests/test_smart_patrol_potions.py
    test_the_hp_safety_stop_is_unchanged_and_wins."""

    @classmethod
    def setUpClass(cls):
        """(a) + (b) share ONE run (cost): the FSoE ground start (PhysGame, quantize, delay 1 + 1) leaves the ground by
        the T1 jump 0 -> 9 at ~39 s. HP drops on the first tick of the leg's walk to its take-off (a), and again on the
        first TRUE airborne tick (b)."""
        def when(g, ctl, rows, st):
            r = rows[-1] if rows else None
            if r is None or st.get("drank") is None and st.get("low"):
                return False
            a = (len(st.get("low", ())) == 0 and r["state"] == "JUMP" and not r["air"]
                 and "take-off" in (r["reason"] or ""))
            b = len(st.get("low", ())) == 1 and r["air"]
            return a or b
        cls.st = {}
        g = PhysGame(FSOE, 1, start=(0, 60.0), n_monsters=0, quantize=True, **LAG)
        cls.ctl, cls.ses, cls.kb, cls.ex, cls.rows = run(
            g, 50.0, combat=False, hook=low_hp(when), st=cls.st,
            until=lambda g, c, rows: len(cls.st.get("drank", ())) == 2 and rows[-1]["state"] != "JUMP")
        cls.landings = g.landings

    def test_s6a_jump_leg_walk_to_take_off_potion_sent(self):
        """P-12: the first low-HP tick of the walk to the take-off (on the start platform, on the ground) sends the
        potion, and the walk key stays held."""
        rows, st = self.rows, self.st
        self.assertEqual(len(st.get("low", ())), 2, st)
        r = next(r for r in rows if r["t"] >= st["low"][0] and r.get("hp") == LOW)
        self.assertEqual((r["state"], r["air"], r["game_platform"]), ("JUMP", False, 0))
        self.assertTrue(r["reason"].startswith("jump leg: to the take-off interval"), r["reason"])
        self.assertIn(POT, r["downs"]); self.assertEqual(r["potion"], SENT)
        self.assertEqual(r["held"], ["right"])                                          # the walk goes on
        self.assertEqual(st["drank"][0], r["t"])
        self.assertIsNone(self.ses.early)

    def test_s6b_air_phase_no_potion(self):
        """the air phase (simulator truth: airborne): judged, never sent; refused visibly on every airborne tick with
        HP low; the potion goes out on the first tick after the leg ended ('jump done'), never while JUMP."""
        rows, st = self.rows, self.st
        b = st["low"][1]
        air = [r for r in rows if r["air"]]
        self.assertTrue(air)
        self.assertFalse([r["t"] for r in air if POT in r["downs"]])                    # never in the air (whole run)
        low_air = [r for r in air if r["t"] >= b and r.get("hp") == LOW]
        self.assertGreaterEqual(len(low_air), 3)
        self.assertTrue(all(r["potion"] == DRY and r["state"] == "JUMP" for r in low_air), [r["potion"] for r in low_air])
        after = [r for r in rows if r["t"] >= b and r.get("hp") == LOW and not r["air"]]
        self.assertTrue(all(r["potion"] == DRY for r in after if POT not in r["downs"]))   # the landing: still refused
        p = pots(rows)[1]
        self.assertEqual(p["t"], st["drank"][1])
        self.assertEqual((p["state"], p["reason"]), ("WAIT", "jump done: platform 0 -> 9"))
        self.assertFalse([r for r in rows if r["state"] == "JUMP" and r["t"] > st["low"][0] + 0.05 and POT in r["downs"]])
        self.assertEqual(self.landings[0][1:4], ("jump", 0, 9))

    def test_s6c_climb_no_potion_until_arrival(self):
        """climbing rope 2 from 14 up to 8 (S4a's set-up): HP low from the first tick the character is on the rope
        (truth). Never sent in CLIMB; refused visibly on every such tick; sent on the 'climb done' tick."""
        st = {}
        g = S.SimGame(FSOE, 1, start=(14, 75.0), n_monsters=0, **LAG)
        ctl, ses, kb, ex, rows = run(g, 16.0, combat=False, st=st, hook=low_hp(
            lambda g, ctl, rows, st: not st.get("low") and g.s.rope is not None and rows and rows[-1]["state"] == "CLIMB"),
            until=lambda g, c, rows: bool(st.get("drank")))
        low = [r for r in rows if r.get("hp") == LOW]
        self.assertGreaterEqual(len(low), 10)
        self.assertFalse([r["t"] for r in rows if r["state"] == "CLIMB" and POT in r["downs"]])
        self.assertTrue(all(r["potion"] == DRY for r in low if POT not in r["downs"]))
        self.assertTrue([r for r in low if r["game_rope"] is not None])
        p = pots(rows)
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["state"], p[0]["reason"]), ("WAIT", "climb done: platform 14 -> 8"))
        self.assertIsNone(ses.early)

    def test_s6d_startup_before_a_platform_no_potion(self):
        """start-up beside ropes 2 / 3 on platform 8 (S5c's spot, no cover), HP low from the first tick: no potion
        before the first platform - neither while calibrating nor in the start-up episode's walk rung (RECOVER) -
        refused visibly on every tick; the first potion only once a platform is confirmed.
        (M3: P-10c-like 'before a platform' stays deny; no change expected.)"""
        st = {}
        g = S.SimGame(FSOE, 1, start=(8, 89.3), n_monsters=0, **LAG)
        ctl, ses, kb, ex, rows = run(g, 12.0, combat=False, st=st, hook=low_hp(lambda g, ctl, rows, st: not st.get("low")),
                                     until=lambda g, c, rows: bool(st.get("drank")))
        p = pots(rows)
        self.assertEqual(len(p), 1, [r["t"] for r in p])
        before = [r for r in rows if r["t"] < p[0]["t"]]
        self.assertTrue(all(r["platform"] is None for r in before))
        self.assertTrue(all(r["potion"] == DRY for r in before), {r["potion"] for r in before})
        rung = [r for r in before if r["state"] == "RECOVER" and r["action"] in WALK]
        self.assertTrue(rung, "no start-up walk rung")
        self.assertTrue(rung[0]["reason"].startswith("start-up: no calibration sample possible here (rope)"))
        self.assertIsNotNone(p[0]["platform"])
        self.assertIsNone(ses.early)

    def test_s6e_recovery_rung(self):
        """S4b at 2.5 px (the reading beyond platform 8's right end): the edge rung of the recovery episode. HP low from
        the rung's first tick."""
        st = {}
        hook0 = M2.at_the_end(st, 2.5)

        def when(g, ctl, rows, st):
            return not st.get("low") and rows and rows[-1]["state"] == "RECOVER"
        hp = low_hp(when)

        def hook(k, g, ctl, ses, es, rows, st):
            hook0(k, g, ctl); hp(k, g, ctl, ses, es, rows, st)
        g = M2.biased(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st)
        ctl, ses, kb, ex, rows = run(g, 12.0, combat=False, st=st, hook=hook)
        low = [r for r in rows if r.get("hp") == LOW]
        self.assertGreaterEqual(len(low), 2)
        self.assertTrue(all(r["state"] == "RECOVER" and r["ep"] is not None for r in low))     # inside the episode
        p = pots(rows)
        self.assertEqual(len(p), 1)
        refused = [r for r in low if r["t"] < p[0]["t"]]
        self.assertTrue(refused and all(r["potion"] == DRY and r["loc"][0] != "PLATFORM" for r in refused))
        self.assertTrue(all(r["action"] == "left" for r in refused))                  # the walk rung: not sent
        # d04cf2f SENDS the potion inside the open episode, on the rung's settle tick (no key) once the reading is
        # platform 8 again (the executor's rule: mode FARM, state not CLIMB / JUMP / PAUSED / LATCHED, PLATFORM read).
        # M3.2's table must reproduce this (identity-preserving); not a safety finding (recognized, on a platform).
        self.assertEqual((p[0]["state"], p[0]["action"], p[0]["loc"][:2]), ("RECOVER", None, ["PLATFORM", 8]))
        self.assertTrue(p[0]["reason"].startswith("edge step back left released: settling"), p[0]["reason"])
        self.assertIsNotNone(p[0]["ep"]); self.assertEqual(p[0]["potion"], SENT)
        self.assertIsNone(ses.early)


FLAGS = {"stale": ("stale", True), "focus": ("fg", False), "registration": ("reg", True), "marker": ("nomarker", True)}
INJECT_TICKS = 5                                      # a 0.5 s window for the pausing injections


def s8(where, what):
    """one S8 run: (i) where='rung' - S4b at 2.5 px, the edge rung of the recovery episode walking left (key held);
    (ii) where='rope' - S4a's climb of rope 2 from 14 (up held, the character on the rope). On the first such tick the
    injection starts for the NEXT observation: a pausing window of INJECT_TICKS (stale / focus / registration /
    marker), or the E-stop (es.trigger), or the authorization withdrawn (ses.stop with the session tool's own text).
    Returns (ses, kb, rows, i): i = the index of the first injected row."""
    st = {}
    hook0 = M2.at_the_end(st, 2.5) if where == "rung" else (lambda k, g, ctl: None)

    def armed(g, rows):
        r = rows[-1] if rows else None
        if r is None:
            return False
        if where == "rung":
            return r["state"] == "RECOVER" and r["action"] == "left" and "left" in r["kb"]
        return r["state"] == "CLIMB" and g.s.rope is not None and "up" in r["kb"]

    def hook(k, g, ctl, ses, es, rows, st):
        hook0(k, g, ctl)
        if "k0" not in st and armed(g, rows):
            st["k0"] = len(rows)
            if what == "estop":
                es.trigger("S8 test")
            elif what == "auth":
                ses.stop("lab authorization ended (S8: the lab grant was revoked)")
        if "k0" in st and what in FLAGS:
            name, val = FLAGS[what]
            st[name] = val if len(rows) - st["k0"] < INJECT_TICKS else (True if name == "fg" else None)
    if where == "rung":
        g = M2.biased(S.SimGame(FSOE, 1, start=(8, 60.0), n_monsters=0, **LAG), st)
    else:
        g = S.SimGame(FSOE, 1, start=(14, 75.0), n_monsters=0, **LAG)
    ctl, ses, kb, ex, rows = run(g, 16.0, combat=False, st=st, hook=hook,
                                 until=lambda g, c, rows: "k0" in st and len(rows) > st["k0"] + 15)
    return ses, kb, rows, st.get("k0")


RUNG_SETTLE = "edge step back left released: settling (0.0 s"
AUTH = "lab authorization ended (S8: the lab grant was revoked)"
FOCUS = "game window not in front: paused, keys released"     # V1 foreground safety F6: the farm loop's B2 rule
# (where, what) -> (state, reason prefix, sent) of the FIRST injected row, as d04cf2f produces them; then the session's
# end (None = it goes on after the window). SAFETY IDENTITY for M3 (decision 6.3 S8): the same on the same tick.
S8_EXPECT = {
    ("rung", "stale"): (None, None, "stale observation: paused, keys released", None),
    ("rung", "focus"): (None, None, FOCUS, None),                       # V1 F6 (2026-12-07): was the rung's settle row
    ("rung", "registration"): ("RECOVER", RUNG_SETTLE, "released", None),
    ("rung", "marker"): ("RECOVER", RUNG_SETTLE, "released", None),
    ("rung", "estop"): (None, None, "emergency stop: S8 test", "emergency stop: S8 test"),
    ("rung", "auth"): (None, None, "stopped: " + AUTH, AUTH),
    ("rope", "stale"): (None, None, "stale observation: paused, keys released", None),
    ("rope", "focus"): (None, None, FOCUS, None),                       # V1 F6: was the InputEngine's refusal row
    ("rope", "registration"): ("PAUSED", "climbing: position uncertain", "released", None),
    ("rope", "marker"): ("PAUSED", "climbing: position missing", "released", None),
    ("rope", "estop"): (None, None, "emergency stop: S8 test", "emergency stop: S8 test"),
    ("rope", "auth"): (None, None, "stopped: " + AUTH, AUTH),
}


class TestS8HardSafety(unittest.TestCase):
    """S8: invalid or stale observations and the independent safety stops during (i) a recovery rung (key held) and (ii)
    a rope leg (up held, on the rope). Pinned: the first injected tick's state / reason / sent text, every key released
    on it (the session's row AND the fake keyboard after the watchdog pass), no key-down for the whole window (pauses)
    or for the rest of the run (stops), and the session's end. Notes (d04cf2f, recorded, not changed):
      - focus lost (V1 F6, 2026-12-07, user-approved change of this pin): the session pauses on the background frame
        before the controller, every key released (the farm loop's B2 rule); at d04cf2f the controller kept asking for
        'up' on the rope and the InputEngine refused every key-down, and the rung's walk ended ('released: settling');
      - registration / marker during the rung: the rung's walk ends on that tick ('released: settling'), its
        result judged later; the stale frame never reaches the controller ('stale observation: paused');
      - the map-guard stop (6 s), the capture-stall stop (30 s) and 'character lost' (3 s) are not reached by a 0.5 s
        window; their own clocks are pinned in tests/test_smart_patrol_i1_safety.py and the M2 S5 scenarios."""

    def check(self, where, what):
        ses, kb, rows, i = s8(where, what)
        self.assertIsNotNone(i, "the injection point was never reached")
        self.assertIn(rows[i - 1]["kb"], (["left"], ["left", "up"]))              # a key was held just before
        state, why, sent, end = S8_EXPECT[(where, what)]
        r = rows[i]
        self.assertEqual(r["state"], state)
        if why is not None:
            self.assertTrue((r["reason"] or "").startswith(why), r["reason"])
        self.assertEqual(r["sent"], sent)
        self.assertEqual((r["held"], r["kb"], r["downs"]), ([], [], []))           # released on the first tick
        window = rows[i:] if end is not None else rows[i:i + INJECT_TICKS]
        self.assertFalse([(q["t"], q["downs"]) for q in window if q["downs"] or q["kb"]])
        self.assertEqual(ses.early, end)
        if end is not None:
            self.assertTrue(all(q["sent"] == "stopped: " + end for q in rows[i + 1:]))
        else:                                                                     # it goes on after the window
            self.assertTrue([q for q in rows[i + INJECT_TICKS:] if q["downs"]])
        self.assertEqual(kb.down_keys, set())

    def test_s8_stale_during_rung(self):
        self.check("rung", "stale")

    def test_s8_focus_lost_during_rung(self):
        self.check("rung", "focus")

    def test_s8_registration_unconfirmed_during_rung(self):
        self.check("rung", "registration")

    def test_s8_marker_missing_during_rung(self):
        self.check("rung", "marker")

    def test_s8_estop_during_rung(self):
        self.check("rung", "estop")

    def test_s8_authorization_withdrawn_during_rung(self):
        self.check("rung", "auth")

    def test_s8_stale_during_rope_leg(self):
        self.check("rope", "stale")

    def test_s8_focus_lost_during_rope_leg(self):
        self.check("rope", "focus")

    def test_s8_registration_unconfirmed_during_rope_leg(self):
        self.check("rope", "registration")

    def test_s8_marker_missing_during_rope_leg(self):
        self.check("rope", "marker")

    def test_s8_estop_during_rope_leg(self):
        self.check("rope", "estop")

    def test_s8_authorization_withdrawn_during_rope_leg(self):
        self.check("rope", "auth")


D47 = "HP not readable: paused, keys released"
MISSING = "character missing: paused, keys released"
ATTACK_KEY = "ctrl"                                   # ExecConfig.key_attack


def s7_game():
    """combat on platform 8 (S5a's monsters), no contact damage (HP is set by the test), delay 1 + 1."""
    return CombatGame(FSOE, 1, start=(8, 60.0), hidden=[], n_monsters=3, monster_spans=[(8, 50.0, 94.0)],
                      contact_dmg=0.0, **LAG)


class TestS7Overlap(unittest.TestCase):
    """S7 (combat product profile + located_walk, CombatGame): a hidden zone, an HP-unreadable window and an R-B8 outage
    overlapping within 2 s. Checked on EVERY tick (s7_ticks), with the d04cf2f refusal texts:
      (1) no attack key unless recognized, HP readable and the monster picture usable (monster_source.usable);
      (2) no potion key unless recognized and HP readable;
      (3) D47: a foreground frame without HP -> no key held or pressed; recognized: 'HP not readable: paused, keys
          released'; not recognized: 'character missing: paused, keys released' (LOCATED needs a readable HP: the
          ORM note 'no: HP not readable', then 'no: no unbroken run from a recognition');
      (4) every refusal tick names its rule: the two texts above; LOCATED ticks 'located, not recognized ...' with walk
          keys only; a recognized tick with an unusable picture is WAIT 'monster list is cached (... ms old) ...';
      (5) after the gap no attack on a pre-gap picture: the first burst after the outage began uses a picture captured
          after it began (S6 / S7 rules of the controller)."""

    def s7_ticks(self, rows):
        for r in rows:
            stop = r["sent"] == "character lost" or r["sent"].startswith("stopped")
            if ATTACK_KEY in r["downs"]:                                                       # (1)
                self.assertTrue(r["rec"] and r["hp_read"] and r["mv_usable"] and r["state"] == "ATTACK", r["t"])
            if POT in r["downs"]:                                                              # (2)
                self.assertTrue(r["rec"] and r["hp_read"], r["t"])
            if stop:
                self.assertEqual((r["downs"], r["held"], r["kb"]), ([], [], []), r["t"])
                continue
            if not r["hp_read"]:                                                               # (3) D47
                self.assertEqual((r["downs"], r["held"], r["kb"]), ([], [], []), r["t"])
                self.assertEqual(r["sent"], D47 if r["rec"] else MISSING, r["t"])
                if not r["rec"]:
                    self.assertTrue((r["located"] or "").startswith("no: "), (r["t"], r["located"]))
            elif not r["rec"]:                                                                 # (4) hidden
                if r["state"] == "LOCATED":
                    self.assertTrue(r["reason"].startswith("located, not recognized"), r["reason"])
                    self.assertLessEqual(set(r["downs"]) | set(r["kb"]), WALK, r["t"])
                else:
                    self.assertEqual((r["sent"], r["downs"], r["held"]), (MISSING, [], []), r["t"])
                    self.assertTrue((r["located"] or "").startswith("no: "), (r["t"], r["located"]))
            elif not r["mv_usable"] and r["state"] != "PAUSED":                                # (4) R-B8 out
                self.assertEqual(r["state"], "WAIT", (r["t"], r["reason"]))
                self.assertTrue(r["reason"].startswith("monster list is cached ("), r["reason"])

    def test_s7_hidden_then_hp_unreadable_breaks_located_until_the_3s_stop(self):
        """the character walks into cover (a one-shot zone 4 px ahead, as S5a) and is LOCATED; HP becomes unreadable
        0.1 s later (0.5 s) and R-B8 is out from 0.2 s before to 1.3 s after. d04cf2f: the LOCATED walk ends at the
        first unreadable-HP tick and cannot restart without a recognition, so no key goes out until the unchanged
        'character lost' stop exactly 3 s after the first unrecognized tick (the character stays in the cover).
        (5) is not reachable here: the session ends inside the gap."""
        st = {}

        def hook(k, g, ctl, ses, es, rows, st):
            if ("cov" not in st and g.t > 6.0 and ctl.mode == "FARM" and ctl.platform == 8 and ctl._prev_walk in WALK
                    and 55.0 <= g.s.x <= 85.0):
                x0 = g.s.x + 1.5 if ctl._prev_walk == "right" else g.s.x - 5.5
                g.hidden = M2.Cover(M2.cover(g, 8, x0, x0 + 4.0)); st["cov"] = g.t
            if "h0" not in st and rows and not rows[-1]["rec"]:
                t = g.t; st["h0"] = rows[-1]["t"]; st["hp"] = LOW
                g.unread_w.append((t + 0.1, t + 0.6)); g.outages.append((t - 0.3, t + 1.2))
        ctl, ses, kb, ex, rows = run(s7_game(), 20.0, combat=True, located_walk=True, hook=hook, st=st)
        self.assertIn("h0", st, "never hidden")
        self.s7_ticks(rows)
        gap = [r for r in rows if r["t"] >= st["h0"]]
        self.assertEqual([r["state"] for r in gap[:2]], ["LOCATED", "LOCATED"])        # the located walk first
        u = next(r for r in gap if not r["hp_read"])
        self.assertEqual(u["located"], "no: HP not readable")
        self.assertFalse([r for r in gap if r["t"] >= u["t"] and (r["downs"] or r["kb"])])   # nothing after it
        self.assertFalse([r for r in gap if r["rec"]])                                   # never recognized again
        self.assertTrue([r for r in gap if not r["mv_usable"]])                          # the outage did bite
        self.assertEqual(ses.early, "character lost")
        stop = next(r for r in rows if r["sent"] == "character lost")
        self.assertAlmostEqual(stop["t"] - st["h0"], 3.0)                                # the unchanged 3 s stop
        self.assertFalse([r for r in rows if POT in r["downs"]])                         # HP low, never recognized

    def test_s7_r_b8_out_then_hp_unreadable_then_hidden_all_clear(self):
        """right after an attack burst (t0): R-B8 out [t0, t0 + 1.8), HP unreadable [t0 + 0.4, t0 + 1.0) while
        recognized (D47), a hidden zone around the character [t0 + 0.8, t0 + 1.4) (time-bounded: the character does not
        move while paused), HP 45 % from t0 + 0.4 until a potion went out. Everything clears; the session goes on:
        the platform is re-confirmed, the potion goes out only once recognized with HP readable, and the first burst
        after the gap uses a picture captured after the outage began."""
        st = {}

        def hook(k, g, ctl, ses, es, rows, st):
            if rows and POT in rows[-1]["downs"] and st.get("hp") == LOW:
                st["hp"] = OK_HP; st["pot"] = rows[-1]["t"]
            if "t0" not in st and g.t > 5.0 and rows and ATTACK_KEY in rows[-1]["downs"]:
                t0 = st["t0"] = round(g.t + S.TICK, 3); st["burst"] = rows[-1]["t"]
                g.outages.append((t0, t0 + 1.8)); g.unread_w.append((t0 + 0.4, t0 + 1.0))
            if "t0" in st and "hp" not in st and g.t >= st["t0"] + 0.4 - 1e-9:
                st["hp"] = LOW
            if "t0" in st and "zone" not in st and g.t >= st["t0"] + 0.8 - 1e-9:
                t1, reg = st["t0"] + 1.4, M2.cover(g, g.s.platform, g.s.x - 3.0, g.s.x + 3.0)
                st["zone"] = reg
                g.hidden = lambda gx, gy: g.t < t1 - 1e-9 and reg[0] <= gx <= reg[1] and reg[2] <= gy <= reg[3]
        ctl, ses, kb, ex, rows = run(s7_game(), 14.0, combat=True, located_walk=True, hook=hook, st=st)
        self.assertIn("zone", st, "the overlap was never set up")
        self.s7_ticks(rows)
        t0 = st["t0"]
        gap = [r for r in rows if t0 <= r["t"] < t0 + 1.8]
        self.assertTrue([r for r in gap if r["rec"] and not r["hp_read"] and r["sent"] == D47])    # D47 ticks
        self.assertTrue([r for r in gap if not r["rec"] and not r["hp_read"]])                     # all three at once
        self.assertTrue([r for r in gap if not r["rec"] and r["hp_read"] and r.get("hp") == LOW])  # potion asked hidden
        self.assertTrue([r for r in gap if r["rec"] and r["hp_read"] and not r["mv_usable"]])     # R-B8 alone
        back = next(r for r in rows if r["t"] >= t0 + 1.4 and r["rec"])
        self.assertEqual((back["state"], back["reason"]), ("PAUSED", "position platform (confirming platform)"))
        self.assertFalse([r for r in gap if r["t"] <= back["t"] and (r["downs"] or r["kb"])])   # no key until then
        self.assertFalse([r for r in gap if ATTACK_KEY in r["downs"]])         # no attack for the whole outage
        self.assertGreater(st["pot"], back["t"])                                # (2) the potion only after the gap
        p = next(r for r in rows if r["t"] == st["pot"])
        self.assertEqual(p["potion"], SENT)
        self.assertTrue(p["rec"] and p["hp_read"] and p["loc"][:2] == ["PLATFORM", 8])
        self.assertFalse(p["mv_usable"])            # d04cf2f: the potion does not wait for R-B8 (still out): by design
        bursts = [r for r in rows if ATTACK_KEY in r["downs"] and r["t"] > st["burst"]]
        self.assertTrue(bursts, "no attack after the gap")
        self.assertGreater(bursts[0]["mv_t"], t0)                               # (5) a picture captured after the gap began
        self.assertGreaterEqual(bursts[0]["t"], t0 + 1.8)                       # not before the outage ended
        self.assertIsNone(ses.early)
