"""M2.3a: the one-outcome episode table (session_checks.recovery on logs with the 'episode' field) and the invariant
checks I1-I8 (session_checks.invariants; ARCHITECTURE_DECISION_2026-12-04.md 6.4, K4) on SYNTHETIC session rows: one
positive and one negative case per invariant and per named exception, and the outcome priority. Measurement only;
nothing here drives a controller."""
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
        up = [row(0.0, "RECOVER", "up", recovered="step back", loc=UNCONF, episode=[1, 0])]   # not a walk: no exception
        self.assertTrue(inv(up)["I1"])

    def test_i2(self):
        c = row(0.0, "LOCATED", "down", player_x=None, episode=[1, 0],
                reason="located, not recognized - occlusion recovery: rung C: neither walk moved the character - down")
        self.assertEqual(inv([c])["I2"], [])
        self.assertEqual(inv([row(0.0, "LOCATED", "left", player_x=None)])["I2"], [])
        a = row(0.0, "LOCATED", "down", player_x=None, reason="located, not recognized - occlusion recovery: rung A: down")
        self.assertTrue(inv([a])["I2"])
        self.assertTrue(inv([row(0.0, "LOCATED", "jump", player_x=None)])["I2"])

    def ladder(self, located=False, dx=0.0, stance=None):
        e = [1, 0]
        if located:
            k = dict(state="LOCATED", player_x=None)
            p = "located, not recognized - occlusion recovery: "
            return [row(0.0, action="left", reason=p + "rung A: walk left (x)", episode=e, **k),
                    row(0.6, action="right", reason=p + "rung B: walk right (x)", episode=e, x=50.0 + dx, **k),
                    row(1.2, action="down", reason=p + "rung C: neither walk moved the character - down", episode=e,
                        x=50.0 + dx, stance=stance, **k)]
        return [row(0.0, "RECOVER", "left", recovered="probe", reason="probe 1.1: x", episode=e, loc=ROPE),
                row(1.2, "RECOVER", "right", recovered="probe", reason="probe 1.2: x", episode=e, loc=ROPE, x=50.0 + dx),
                row(2.4, "RECOVER", "down", recovered="probe", reason="probe 1.3: x: down (neither walk moved)",
                    episode=e, loc=ROPE, x=50.0 + dx, stance=stance),
                row(2.5, "RECOVER", "down", reason="probe down down (0.1 s)", episode=e, loc=ROPE, x=50.0 + dx)]

    def test_i3_ladder_down(self):
        for located in (False, True):
            with self.subTest(located=located):
                r = inv(self.ladder(located))
                self.assertEqual(r["I3"], []); self.assertEqual(len(r["exceptions"]["ladder down"]), 1)
                r = inv(self.ladder(located, dx=2.0))                          # walk A moved the character
                self.assertEqual(len(r["I3"]), 1); self.assertIn("without two walks", r["I3"][0][1])
                r = inv(self.ladder(located, stance=["stand", 2]))             # M2.2 Minor 9 (pre-existing)
                self.assertEqual(len(r["I3"]), 1); self.assertIn("stance standing", r["I3"][0][1])

    def test_i3_outside_a_leg_and_the_named_exceptions(self):
        self.assertTrue(inv([row(0.0, "PAUSED", "down", loc=ROPE)])["I3"])
        self.assertEqual(inv([row(0.0, "CLIMB", "up"), row(0.1, "JUMP", "jump+right")])["I3"], [])
        rw = [row(0.0, "RECOVER", "down", recovered="startup step", platform=None, loc=ROPE, episode=[1, 0],
                  reason="start-up: descent attempt on rope 3 (neither walk moved; 'down' is held only while ...)"),
              row(0.1, "RECOVER", "down", reason="start-up descent attempt down (0.1 s)", episode=[1, 0], loc=ROPE)]
        r = inv(rw)
        self.assertEqual((r["I3"], r["exceptions"]["start-up descent attempt"]), ([], [0.0]))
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
        self.assertEqual(inv(rows)["I6"], [])                                 # an open episode owns the pause
        self.assertEqual(len(SC.recovery(rows)["silent_pauses"]), 1)          # (P1 itself is unchanged)

    def test_i7(self):
        stop = row(1.0, None, sent="character lost", player_x=None, loc=None)
        self.assertEqual(inv([row(0.0, "SEARCH", "left"), stop, row(1.1, None, sent="stopped: character lost")])["I7"],
                         [])
        self.assertTrue(inv([stop, row(1.1, None, held=["left"], sent="stopped: character lost")])["I7"])
        latch = row(1.0, "LATCHED", reason="recovery exhausted (functional stop, not a safety stop)", loc=ROPE)
        self.assertTrue(inv([latch, row(1.1, "LATCHED", held=["down"], loc=ROPE)])["I7"])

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
