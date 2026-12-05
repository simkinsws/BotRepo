"""M2.3a: the one-outcome episode table (session_checks.recovery on logs with the 'episode' field) and the invariant
checks I1-I8 (session_checks.invariants; ARCHITECTURE_DECISION_2026-12-04.md 6.4, K4) on SYNTHETIC session rows: one
positive and one negative case per invariant and per named exception, and the outcome priority. M2.3c: the review
of bfb8974 (checker false negatives M1-M7 and minors; each new negative case fails on bfb8974) and the I3 upright rule
on the row before a 'down' rung. Measurement only; nothing here drives a controller."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot.smart_patrol import session_checks as SC  # noqa: E402

VALID = ["PLATFORM", 1, 50.0, None, 4.0, None]
UNCONF = ["UNCERTAIN", None, None, None, None, "registration not confirmed"]
ROPE = ["ROPE", None, 50.0, 3, None, None]


def row(t, state="SEARCH", action=None, held=None, reason="", recovered=None, episode=None, stance=None, x=50.0,
        y=40.0, player_x=100.0, loc=VALID, sent="", platform=1, level_change=None, verified=None, **kw):
    """one session.jsonl tick row as the executor writes it (map position = marker - offset = (x, y))."""
    held = held if held is not None else ([action] if action in ("left", "right", "up", "down") else [])
    return dict(t=t, state=state, action=action, held=held, reason=reason, recovered=recovered, episode=episode,
                stance=stance, marker=[x + 2.0, y + 1.0], offset=[2.0, 1.0], player_x=player_x, loc=loc, sent=sent,
                platform=platform, level_change=level_change, verified=verified, leg=None, **kw)


def inv(rows, **kw):
    return SC.invariants(rows, **kw)


class TestOneOutcomeTable(unittest.TestCase):
    def table(self, rows):
        rc = SC.recovery(rows)
        self.assertEqual(rc["source"], "episode")
        return rc

    def test_recovered_and_rungs_by_tag(self):
        e = [1, 0]
        rows = [row(0.0), row(0.1, "PAUSED", platform=None, loc=ROPE, episode=None),
                row(1.2, "RECOVER", "left", recovered="step back", episode=e, loc=ROPE),
                row(1.3, "RECOVER", "left", reason="step back left (0.1 s, bounded)", episode=e, loc=ROPE),
                row(2.5, "RECOVER", "right", recovered="probe", reason="probe 1.2: x", episode=e, loc=ROPE),
                row(3.5, "SEARCH", "left", episode=None, platform=2)]
        rc = self.table(rows)
        ep, = rc["episodes"]
        self.assertEqual((ep["id"], ep["t"], ep["t1"], ep["cycles"], ep["outcome"], ep["sensing"]),
                         (1, 1.2, 3.5, 0, "recovered", "valid"))
        self.assertEqual(ep["rungs"], {"step back": 1, "probe": 1})
        self.assertEqual(rc["outcomes"]["recovered"], 1); self.assertEqual(rc["i5"], [])

    def test_priority(self):
        e = [1, 1]
        base = [row(0.0, "RECOVER", "left", recovered="probe", reason="probe 1.1: x", episode=e, loc=ROPE)]
        cases = {
            "exhausted": base + [row(1.0, "RECOVER", "left", recovered="abandoned", episode=e, loc=ROPE),
                                 row(2.0, "LATCHED", reason="recovery exhausted (functional stop, not a safety stop)",
                                     episode=[1, 3], loc=ROPE)],
            "displaced": base + [row(1.0, "RECOVER", "left", recovered="step back", reason="x; leg abandoned, rope 6",
                                     episode=e, loc=ROPE),
                                 row(2.0, "WAIT", recovered="displaced", platform=3, episode=None)],
            "leg abandoned": base + [row(1.0, "PAUSED", located="reacquired after an occlusion recovery: travel "
                                         "interrupted by an occlusion recovery - not resumed - leg abandoned",
                                         episode=e, loc=ROPE),
                                     row(2.0, "SEARCH", "left", platform=2, episode=None)],
            "recovered": base + [row(2.0, "SEARCH", "left", platform=2, episode=None)],
            "unresolved": base + [row(2.0, None, sent="character lost", player_x=None, loc=None, episode=e)],
        }
        for want, rows in cases.items():
            with self.subTest(want):
                ep, = self.table(rows)["episodes"]
                self.assertEqual(ep["outcome"], want, ep["candidates"])
        ep, = self.table(cases["unresolved"])["episodes"]
        self.assertEqual(ep["end"], "character lost")                     # the stop is named
        self.assertIn("recovered", self.table(cases["leg abandoned"])["episodes"][0]["candidates"])   # two matched
        ep, = self.table(base + [{"end": "session time limit 300 s"}])["episodes"]
        self.assertEqual((ep["outcome"], ep["end"]), ("unresolved", "session time limit 300 s"))

    def test_i5(self):
        ok = [row(0.0, "RECOVER", "left", recovered="probe", episode=[1, 0], loc=ROPE),
              row(1.0, "SEARCH", episode=None), row(2.0, "RECOVER", "left", recovered="probe", episode=[2, 0], loc=ROPE),
              row(3.0, "SEARCH", episode=None)]
        self.assertEqual(SC.recovery(ok)["i5"], []); self.assertEqual(inv(ok)["I5"], [])
        bad = {"reopened": ok[:3] + [row(2.5, "RECOVER", episode=[1, 0], loc=ROPE)],
               "replaced on one tick": [ok[0], row(0.5, "RECOVER", "left", recovered="probe", episode=[2, 0], loc=ROPE)],
               "cycles": [row(0.0, "RECOVER", episode=[1, 4], loc=ROPE)],
               "closed without an outcome": [ok[0], row(1.0, "PAUSED", platform=None, loc=ROPE, episode=None)]}
        for name, rows in bad.items():
            with self.subTest(name):
                self.assertTrue(SC.recovery(rows)["i5"], name)
                self.assertTrue(inv(rows)["I5"], name)

    def test_open_at_a_stop(self):
        """M2.3c (M5): an episode open at a stop is 'unresolved' ('exhausted' at the functional stop); an abandon or a
        platform are candidates only; 'end' names the stop."""
        e = [1, 0]
        rows = [row(0.0, "TRAVEL", "left"),
                row(1.0, "RECOVER", "left", recovered="probe", episode=e, loc=ROPE,
                    reason="probe 1.1: x; travel interrupted: position not established - leg abandoned, rope 3"),
                row(2.0, "RECOVER", episode=e, loc=ROPE), row(3.0, None, sent="character lost", player_x=None,
                                                             loc=None, episode=e)]
        ep, = self.table(rows)["episodes"]
        self.assertEqual((ep["outcome"], ep["end"]), ("unresolved", "character lost"))
        self.assertIn("leg abandoned", ep["candidates"])
        stop = row(3.0, "SEARCH", "left", held=[], sent="HP 20% is below 30% - stopped (potions come later)",
                   episode=e)
        ep, = self.table(rows[:3] + [stop, row(3.1, None, sent="stopped: HP", episode=e), {"end": stop["sent"]}])[
            "episodes"]
        self.assertEqual((ep["outcome"], ep["end"]), ("unresolved", stop["sent"]))   # a stop written with an intent
        ex = rows[:3] + [row(3.0, "LATCHED", reason="recovery exhausted (functional stop, not a safety stop)",
                             episode=[1, 3], loc=ROPE)]
        ep, = self.table(ex)["episodes"]
        self.assertEqual((ep["outcome"], ep["end"]), ("exhausted", ex[-1]["reason"]))

    def test_closed_while_located(self):
        """M2.3c (M6): closed on a LOCATED row (the pre-existing Minor 9 close) - never 'recovered'."""
        rows = [row(0, "RECOVER", "left", recovered="probe", reason="probe 3.1: x", episode=[1, 2], loc=ROPE),
                row(1, "LOCATED", "left", player_x=None, episode=None, platform=2,
                    reason="located, not recognized (game minimap marker only): walking left"),
                row(2, "RECOVER", "left", recovered="probe", reason="probe 1.1: x", episode=[2, 0], loc=ROPE)]
        rc = self.table(rows)
        self.assertEqual([(e["id"], e["outcome"]) for e in rc["episodes"]], [(1, "unresolved"), (2, "unresolved")])
        self.assertEqual(rc["episodes"][0]["end"], "closed while located (not recognized)")
        self.assertEqual(len(rc["i5"]), 1); self.assertIn("LOCATED", rc["i5"][0][1])
        self.assertEqual(inv(rows)["I5"], rc["i5"])

    def test_the_rung_bound(self):
        """M2.3c (I5): at most RUNGS_PER_CYCLE x (cycles + 1) + 1 rung starts."""
        def walks(n, cyc=0):
            return [row(0.1 * k, "RECOVER", "left" if k % 2 else "right", recovered="probe", reason="probe 1.1: x",
                        episode=[1, cyc], loc=ROPE) for k in range(n)]
        self.assertEqual(inv(walks(9))["I5"], [])
        self.assertIn("rung starts > 9", inv(walks(60))["I5"][0][1])
        self.assertEqual(inv(walks(25, 2))["I5"], [])

    def test_logs_without_the_field_keep_the_span_table(self):
        rows = [row(0.0)] + [row(0.1 * k, "PAUSED", platform=None, loc=ROPE) for k in range(1, 40)] + [row(4.0)]
        for r in rows:
            del r["episode"]
        rc = SC.recovery(rows)
        self.assertEqual(rc["source"], "spans")
        self.assertEqual([e["outcome"] for e in rc["episodes"]], ["recovered"])
        self.assertEqual(inv(rows)["I5"], [])


class TestInvariants(unittest.TestCase):
    def test_i1_and_the_step_back_exception(self):
        bad = [row(0.0, "PAUSED", held=["left"], loc=UNCONF)]
        self.assertTrue(inv(bad)["I1"])
        self.assertEqual(inv([row(0.0, "PAUSED", loc=UNCONF), row(0.1, "SEARCH", "left")])["I1"], [])
        sb = [row(0.0, "RECOVER", "left", recovered="step back", loc=UNCONF, episode=[1, 0]),
              row(0.1, "RECOVER", "left", reason="step back left (0.1 s, bounded)", loc=UNCONF, episode=[1, 0])]
        r = inv(sb)
        self.assertEqual((r["I1"], r["exceptions"]["step back on registration not confirmed"]), ([], [0.0, 0.1]))
        up = [row(0.0, "RECOVER", "up", recovered="step back", loc=UNCONF, episode=[1, 0])]   # not a climb back
        self.assertTrue(inv(up)["I1"])
        cb = [row(0.0, "RECOVER", "up", recovered="step back", loc=ROPE, episode=[1, 0],
                  reason="on rope 6 after the abandoned climb on rope 6: climbing back up")] + [
              row(0.5 * k, "RECOVER", "up", reason="step back up (x s, bounded)", loc=UNCONF, episode=[1, 0])
              for k in range(1, 9)]                                       # the climb back: bounded by its own rung
        r = inv(cb)
        self.assertEqual((r["I1"], len(r["exceptions"]["step back on registration not confirmed"])), ([], 8))

    def test_i1_the_step_back_bounds(self):
        """M2.3c (M3): 'registration not confirmed' only, the same episode, its own rung running, the walk at most
        step_s plus one tick after its start."""
        start = row(0.0, "RECOVER", "left", recovered="step back", loc=UNCONF, episode=[1, 0])
        missing = ["MISSING", None, None, None, None, "no marker"]
        r = inv([start, row(0.1, "RECOVER", "left", loc=missing, episode=[1, 0])])
        self.assertEqual([t for t, _ in r["I1"]], [0.1])                      # MISSING / no marker: always
        r = inv([start] + [row(0.5 * k, "RECOVER", "left", loc=UNCONF, episode=[1, 0]) for k in range(1, 11)])
        self.assertEqual(r["exceptions"]["step back on registration not confirmed"], [0.0, 0.5, 1.0, 1.5])
        self.assertEqual([t for t, _ in r["I1"]], [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0])   # past step_s + one tick
        r = inv([start, row(1.2, "RECOVER", loc=UNCONF, episode=[1, 0]),
                 row(8.0, "PAUSED", held=["right"], loc=UNCONF, episode=None)])
        self.assertEqual([t for t, _ in r["I1"]], [8.0])                      # its rung ended (key released)
        r = inv([start, row(0.1, "RECOVER", "left", loc=UNCONF, episode=[2, 0])])
        self.assertEqual([t for t, _ in r["I1"]], [0.1])                      # another episode

    def test_i2(self):
        c = row(0.0, "LOCATED", "down", player_x=None, episode=[1, 0],
                reason="located, not recognized - occlusion recovery: rung C: neither walk moved the character - down")
        self.assertEqual(inv([c])["I2"], [])
        self.assertEqual(inv([row(0.0, "LOCATED", "left", player_x=None)])["I2"], [])
        a = row(0.0, "LOCATED", "down", player_x=None, reason="located, not recognized - occlusion recovery: rung A: down")
        self.assertTrue(inv([a])["I2"])
        self.assertTrue(inv([row(0.0, "LOCATED", "jump", player_x=None)])["I2"])
        self.assertTrue(inv([row(0.0, "LOCATED", "tap_left", held=[], player_x=None)])["I2"])   # M2.3c: a tap
        pot = [row(0.0, hp_potions=3, mp_potions=0), row(0.1, "LOCATED", "left", player_x=None, hp_potions=4,
                                                         mp_potions=0)]
        self.assertIn("potion", inv(pot)["I2"][0][1])                                   # M2.3c: a potion is a key

    def ladder(self, located=False, dx=0.0, before=None, sides=("left", "right"), held=True, t0=0.0):
        """walk A, walk B, then the 'down' (M1: probe N.3 plus one continuation row; LOCATED: rung C). before: the
        stance logged on the row BEFORE the 'down' (walk B's row); held=False: the walks' keys never held."""
        e, h = [1, 0], (None if held else [])
        if located:
            k = dict(state="LOCATED", player_x=None)
            p = "located, not recognized - occlusion recovery: "
            return [row(t0, action=sides[0], held=h, reason=p + f"rung A: walk {sides[0]} (x)", episode=e, **k),
                    row(t0 + 0.6, action=sides[1], held=h, reason=p + f"rung B: walk {sides[1]} (x)", episode=e,
                        x=50.0 + dx, stance=before, **k),
                    row(t0 + 1.2, action="down", reason=p + "rung C: neither walk moved the character - down",
                        episode=e, x=50.0 + dx, **k)]
        return [row(t0, "RECOVER", sides[0], held=h, recovered="probe", reason="probe 1.1: x", episode=e, loc=ROPE),
                row(t0 + 1.2, "RECOVER", sides[1], held=h, recovered="probe", reason="probe 1.2: x", episode=e,
                    loc=ROPE, x=50.0 + dx, stance=before),
                row(t0 + 2.4, "RECOVER", "down", recovered="probe", reason="probe 1.3: x: down (neither walk moved)",
                    episode=e, loc=ROPE, x=50.0 + dx),
                row(t0 + 2.5, "RECOVER", "down", reason="probe down down (0.1 s)", episode=e, loc=ROPE, x=50.0 + dx)]

    def test_i3_ladder_down(self):
        for located in (False, True):
            with self.subTest(located=located):
                r = inv(self.ladder(located))
                self.assertEqual(r["I3"], []); self.assertEqual(len(r["exceptions"]["ladder down"]), 1)
                r = inv(self.ladder(located, dx=2.0))                          # walk A moved the character
                self.assertEqual(len(r["I3"]), 1); self.assertIn("not at one map position", r["I3"][0][1])

    def test_i3_ladder_evidence(self):
        """M2.3c (M7): two walks the OPPOSITE way, their keys held, valid rows from walk A to the 'down'."""
        for located in (False, True):
            with self.subTest(located=located):
                r = inv(self.ladder(located, sides=("left", "left")))
                self.assertEqual(len(r["I3"]), 1); self.assertIn("no walk the opposite way", r["I3"][0][1])
                r = inv(self.ladder(located, held=False))
                self.assertEqual(len(r["I3"]), 1); self.assertIn("never held", r["I3"][0][1])
        rows = self.ladder()                                                   # M1: an invalid row inside walk A
        rows.insert(1, row(0.5, "RECOVER", "left", reason="probe walk left (0.5 s)", loc=UNCONF, episode=[1, 0]))
        r = inv(rows)
        self.assertEqual(len(r["I3"]), 1); self.assertIn("without valid evidence at 0.5", r["I3"][0][1])
        rows = self.ladder()                                                   # M1: the character not recognized
        rows.insert(2, row(1.7, "RECOVER", reason="probe walk right released: settling", player_x=None, loc=ROPE,
                           episode=[1, 0]))
        self.assertIn("without valid evidence at 1.7", inv(rows)["I3"][0][1])
        a, b, d, c = self.ladder()                                             # walk B repeated after 'unknown':
        b2 = dict(b, t=1.8, reason="probe 1.2: x (repeated: the result was unknown)")   # A, B, B', down
        r = inv([a, b, b2, d, c])
        self.assertEqual(r["I3"], []); self.assertEqual(r["exceptions"]["ladder down"], [2.4])

    def test_i3_upright_on_the_row_before(self):
        """M2.3c (M1 + the checker alignment): the row BEFORE the 'down' decides (the 'down' row's own stance is
        post-tick); ['stand', p] is stale once a vertical key was sent after the last row that confirmed p."""
        plat2 = ["PLATFORM", 2, 50.0, None, 4.0, None]
        confirm = [row(0.1 * k, loc=plat2, platform=2, stance=["stand", 2]) for k in range(3)]
        cause = [row(0.5, "CLIMB", "up", loc=ROPE, platform=2, stance=["stand", 2])]
        for located in (False, True):
            with self.subTest(located=located):
                r = inv(confirm + self.ladder(located, before=["stand", 2], t0=1.0))      # no cause since: upright
                self.assertEqual(len(r["I3"]), 1); self.assertIn("'down' while upright", r["I3"][0][1])
                r = inv(confirm + cause + self.ladder(located, before=["stand", 2], t0=1.0))   # stale: a cause since
                self.assertEqual(r["I3"], []); self.assertEqual(len(r["exceptions"]["ladder down"]), 1)
                r = inv(self.ladder(located, before=["stand", None]))
                self.assertEqual(len(r["I3"]), 1); self.assertIn("stance ['stand', None]", r["I3"][0][1])
        rows = self.ladder()
        rows[2]["stance"] = ["stand", 2]                                       # the 'down' row's own stance: not read
        self.assertEqual(inv(rows)["I3"], [])
        again = [row(0.6 + 0.1 * k, loc=plat2, platform=2, stance=["stand", 2]) for k in range(3)]   # confirmed
        r = inv(confirm + cause + again + self.ladder(before=["stand", 2], t0=1.0))      # again after the cause
        self.assertEqual(len(r["I3"]), 1); self.assertIn("'down' while upright", r["I3"][0][1])

    def test_i3_every_vertical_row(self):
        """M2.3c (M2): a running rung excuses only its own key, and only until its key is released."""
        cb = [row(0.0, "RECOVER", "down", recovered="step back", loc=ROPE, episode=[1, 0],
                  reason="on rope 6 after the abandoned climb on rope 6: climbing back down"),
              row(0.1, "RECOVER", "up", loc=ROPE, episode=[1, 0]), row(0.2, "PAUSED", "jump", loc=ROPE, episode=[1, 0])]
        r = inv(cb)
        self.assertEqual([t for t, _ in r["I3"]], [0.1, 0.2]); self.assertEqual(r["exceptions"]["climb back"], [0.0])
        later = self.ladder() + [row(3.0, "RECOVER", reason="probe down down released: settling", loc=ROPE,
                                     episode=[1, 1]), row(8.0, "PAUSED", "up", loc=ROPE, episode=[1, 1])]
        r = inv(later)
        self.assertEqual([t for t, _ in r["I3"]], [8.0]); self.assertEqual(r["exceptions"]["ladder down"], [2.4])

    def startup_walks(self, t0=0.0, e=(1, 0)):
        k = dict(recovered="startup step", platform=None, loc=ROPE, episode=list(e))
        why = "start-up: no calibration sample possible here (rope); walking "
        return [row(t0, "RECOVER", "left", reason=why + "left (x)", **k),
                row(t0 + 1.0, "RECOVER", "right", reason=why + "right (the other way)", **k)]

    def rwalk(self, t, e=(1, 0)):
        return [row(t, "RECOVER", "down", recovered="startup step", platform=None, loc=ROPE, episode=list(e),
                    reason="start-up: descent attempt on rope 3 (neither walk moved; 'down' is held only while ...)"),
                row(t + 0.1, "RECOVER", "down", reason="start-up descent attempt down (0.1 s)", episode=list(e),
                    platform=None, loc=ROPE)]

    def test_i3_outside_a_leg_and_the_named_exceptions(self):
        self.assertTrue(inv([row(0.0, "PAUSED", "down", loc=ROPE)])["I3"])
        self.assertEqual(inv([row(0.0, "CLIMB", "up"), row(0.1, "JUMP", "jump+right")])["I3"], [])
        r = inv(self.startup_walks() + self.rwalk(2.0))
        self.assertEqual((r["I3"], r["exceptions"]["start-up descent attempt"]), ([], [2.0]))
        geo = [row(0.0, "RECOVER", "down", recovered="startup step", platform=None, loc=ROPE, episode=[1, 0],
                   reason="start-up: on rope 5 (nothing to stand on within the calibration range)")]   # the removed
        self.assertTrue(inv(geo)["I3"])                                                          # R-geo rung
        cb = [row(0.0, "RECOVER", "up", recovered="step back", loc=ROPE, episode=[1, 0],
                  reason="on rope 6 after the abandoned climb on rope 6: climbing back up"),
              row(0.1, "RECOVER", "up", reason="step back up (0.1 s, bounded)", loc=ROPE, episode=[1, 0])]
        r = inv(cb)
        self.assertEqual((r["I3"], r["exceptions"]["climb back"]), ([], [0.0]))
        walk_then_up = [row(0.0, "RECOVER", "left", recovered="step back", loc=ROPE, episode=[1, 0]),
                        row(0.1, "RECOVER", "up", reason="step back left (0.1 s)", loc=ROPE, episode=[1, 0])]
        self.assertTrue(inv(walk_then_up)["I3"])                              # a walk rung holding 'up'

    def test_i3_start_up_descent_attempt(self):
        """M2.3c (M4): the ladder-down evidence, and at most once per episode."""
        r = inv(self.rwalk(0.0))
        self.assertEqual(len(r["I3"]), 1); self.assertIn("not a walk", r["I3"][0][1])
        twice = self.startup_walks() + self.rwalk(2.0) + self.startup_walks(3.0, (1, 1)) + self.rwalk(5.0, (1, 1))
        r = inv(twice)
        self.assertEqual(r["exceptions"]["start-up descent attempt"], [2.0])
        self.assertEqual(len(r["I3"]), 1); self.assertIn("a second start-up descent attempt", r["I3"][0][1])
        other = self.startup_walks() + self.rwalk(2.0) + self.startup_walks(3.0, (2, 0)) + self.rwalk(5.0, (2, 0))
        self.assertEqual(inv(other)["exceptions"]["start-up descent attempt"], [2.0, 5.0])    # another episode

    def test_i4(self):
        ok = [row(0.0, "CLIMB", "up"), row(0.1, "WAIT", level_change=[2, 8], verified=True, platform=8)]
        self.assertEqual(inv(ok)["I4"], [])
        self.assertTrue(inv([row(0.0), row(0.1, "WAIT", level_change=[2, 8], verified=None)])["I4"])
        inside = [row(0.0, "RECOVER", "left", recovered="probe", episode=[1, 0], loc=ROPE),
                  row(0.1, "WAIT", level_change=[2, 8], verified=False, platform=8, episode=None)]
        self.assertTrue(inv(inside)["I4"])                                    # (the episode was open before it)

    def test_i6(self):
        rows = [row(0.0)] + [row(0.5 * k, "PAUSED", reason="position uncertain: between surfaces", loc=ROPE)
                             for k in range(1, 16)] + [row(8.0)]
        self.assertEqual(len(inv(rows)["I6"]), 1)
        for r in rows[1:-1]:
            r["episode"] = [1, 0]
        self.assertEqual(len(SC.recovery(rows)["silent_pauses"]), 1)          # (P1 itself is unchanged)
        r = inv(rows)                                                         # M2.3c: 7.5 s in an open episode with
        self.assertEqual(len(r["I6"]), 1); self.assertIn("open episode 1", r["I6"][0][1])   # no rung and no key
        for k, r in enumerate(rows[1:-1]):
            if k % 8 == 0:                                                    # a rung start every 4 s
                r.update(state="RECOVER", action="left", held=["left"], recovered="probe", reason="probe 1.1: x")
        self.assertEqual(inv(rows)["I6"], [])                                 # the episode's rungs own the pause
        quiet = [row(0.0)] + [row(0.5 * k, "PAUSED", reason="position uncertain", loc=ROPE, episode=[1, 1])
                              for k in range(1, 61)] + [row(31.0)]
        r = inv(quiet)
        self.assertEqual(len(r["I6"]), 1); self.assertEqual(r["I5"], [])

    def test_i7(self):
        stop = row(1.0, None, sent="character lost", player_x=None, loc=None)
        self.assertEqual(inv([row(0.0, "SEARCH", "left"), stop, row(1.1, None, sent="stopped: character lost")])["I7"],
                         [])
        self.assertTrue(inv([stop, row(1.1, None, held=["left"], sent="stopped: character lost")])["I7"])
        latch = row(1.0, "LATCHED", reason="recovery exhausted (functional stop, not a safety stop)", loc=ROPE)
        self.assertTrue(inv([latch, row(1.1, "LATCHED", held=["down"], loc=ROPE)])["I7"])
        limit = row(1.0, "CLIMB", "up", held=[], sent="climb attempt limit 10", loc=ROPE)   # M2.3c: a stop row with
        self.assertTrue(inv([limit, row(1.1, "SEARCH", "left")])["I7"])                    # an intent
        gate = row(1.0, "ATTACK", held=[], sent="3 attack bursts and Snail is still there (dx +5 px) - stopped")
        after = row(1.1, "SEARCH", "left")
        self.assertTrue(inv([gate, after, {"end": gate["sent"]}])["I7"])     # named by the end row
        self.assertEqual(inv([gate, after])["I7"], [])                        # (without it: not recognizable)
        pot = [row(0.9, hp_potions=1), row(1.0, None, sent="character lost", player_x=None, loc=None, hp_potions=2),
               row(1.1, None, sent="stopped: character lost", hp_potions=3)]
        self.assertEqual([t for t, _ in inv(pot)["I7"]], [1.1])               # a potion after the stop row
        pot = [row(0.0, hp_potions=0), row(0.1, "PAUSED", loc=UNCONF, hp_potions=1)]
        self.assertIn("potion", inv(pot)["I1"][0][1])                         # and on invalid sensing

    def test_i8(self):
        hid = lambda t, **k: row(round(t, 3), "LOCATED", player_x=None, **k)   # noqa: E731
        run = [row(0.9)] + [hid(1.0 + 0.1 * k) for k in range(30)]           # 1.0 .. 3.9
        on_time = run + [row(4.0, None, sent="character lost", player_x=None, loc=None)]
        self.assertEqual(inv(on_time)["I8"], [])
        late = run + [hid(4.05), row(4.15, None, sent="character lost", player_x=None, loc=None)]
        self.assertEqual([t for t, _ in inv(late)["I8"]], [4.05])             # due on the 4.05 row: one tick late
        edge = run + [hid(4.0), row(4.1, None, sent="character lost", player_x=None, loc=None)]
        self.assertEqual(inv(edge)["I8"], [])          # exactly lost_s on a ms-rounded clock: the next tick may stop
        never = run + [hid(4.0), hid(4.1), hid(4.2)]
        self.assertEqual([t for t, _ in inv(never)["I8"]], [4.1])             # one report per run
        slow = [row(0.9), hid(1.0), hid(2.5), hid(3.9), row(4.2, None, sent="character lost", player_x=None, loc=None)]
        self.assertEqual(inv(slow)["I8"], [])                                 # the limit plus one (slow) tick
        back = run[:20] + [row(3.0)] + [hid(3.1 + 0.1 * k) for k in range(5)]   # recognized again: a new run
        self.assertEqual(inv(back)["I8"], [])
        old = [dict(r) for r in never]
        for r in old:
            del r["player_x"]                                                 # older logs: not checked
        self.assertEqual(inv(old)["I8"], [])


if __name__ == "__main__":
    unittest.main()
