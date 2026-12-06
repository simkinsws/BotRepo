"""M3.2 policy table (msbot/smart_patrol/policy.py; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M3_POLICY.md). Offline only, no
key is ever sent: one allow and one deny vector per row (walk, vertical, jump, tap, attack, potion), the LOCATED
precondition (M6, P-10c: walks also before the first platform, never 'down' there), 'no key' never refused, the refusal names its row, and a structural
test that the executor's permission code reads no ctl.mode / it.state / last_loc.status (decision K5, F8)."""
import ast
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import smart_patrol_sim as S  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.smart_patrol import policy as P  # noqa: E402
from msbot.smart_patrol.controller import Controller, Intent, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402

REC, LOC, MIS = P.Snapshot(P.RECOGNIZED), P.Snapshot(P.LOCATED), P.Snapshot(P.MISSING)
PATROL = P.Activity("patrol", on_platform=True, verified=True, product=True, located_walk=True)


def ok(snap, action, act=PATROL):
    return P.permit(snap, action, act)[0]


class TestRows(unittest.TestCase):
    def test_walk(self):
        self.assertTrue(ok(REC, "left")); self.assertTrue(ok(LOC, "right"))
        self.assertFalse(ok(MIS, "left"))
        self.assertTrue(ok(LOC, "left", replace(PATROL, verified=False)))       # M6 (P-10c): walks before a platform

    def test_vertical(self):
        self.assertTrue(ok(REC, "up")); self.assertTrue(ok(REC, "down"))
        self.assertTrue(ok(LOC, "down", replace(PATROL, rung_down=True)))       # rung C only
        self.assertFalse(ok(LOC, "down")); self.assertFalse(ok(LOC, "up", replace(PATROL, rung_down=True)))
        self.assertFalse(ok(LOC, "down", replace(PATROL, rung_down=True, verified=False)))   # M6: never before a platform

    def test_jump(self):
        self.assertTrue(ok(REC, "jump")); self.assertTrue(ok(REC, "left+jump"))
        self.assertFalse(ok(LOC, "jump")); self.assertFalse(ok(LOC, "right+up"))

    def test_tap(self):
        self.assertTrue(ok(REC, "tap_left")); self.assertFalse(ok(LOC, "tap_right"))

    def test_attack(self):
        self.assertTrue(ok(REC, "attack", replace(PATROL, combat=True)))
        self.assertFalse(ok(REC, "attack"))                                      # movement-only profile
        self.assertFalse(ok(LOC, "attack", replace(PATROL, combat=True)))

    def test_potion(self):
        for ph in ("patrol", "travel", "recover", "jump approach"):
            self.assertTrue(ok(REC, "potion", replace(PATROL, phase=ph)), ph)
            self.assertFalse(ok(REC, "potion", replace(PATROL, phase=ph, on_platform=False)), ph)
        for ph in ("climb", "jump air", "paused", "latched"):
            self.assertFalse(ok(REC, "potion", replace(PATROL, phase=ph)), ph)
        self.assertFalse(ok(LOC, "potion"))

    def test_no_key_is_never_refused_and_refusals_name_their_row(self):
        for snap in (REC, LOC, MIS):
            self.assertEqual(P.permit(snap, None, P.Activity("latched")), (True, ""))
        for snap, action, row in ((LOC, "jump", "jump"), (LOC, "tap_left", "tap"), (LOC, "up", "vertical"),
                                  (MIS, "left", "walk"), (REC, "attack", "attack"), (LOC, "potion", "potion"),
                                  (REC, "potion", "potion")):
            good, why = P.permit(snap, action, replace(PATROL, phase="climb"))
            self.assertFalse(good, (snap, action)); self.assertIn(row, why)

    def test_asked_records_the_refusal(self):
        """review MINOR-4: the session's permission call keeps the refused row's reason for its session row."""
        refused = []
        self.assertTrue(P.asked(REC, "left", PATROL, refused)); self.assertEqual(refused, [])
        self.assertFalse(P.asked(REC, "attack", PATROL, refused))
        self.assertEqual(refused, ["attack refused: movement-only profile"])

    def test_located_allowed(self):
        self.assertTrue(P.located_allowed(PATROL))
        for k, v in (("located_walk", False), ("product", False), ("phase", "latched")):
            self.assertFalse(P.located_allowed(replace(PATROL, **{k: v})), k)
        self.assertTrue(P.located_allowed(replace(PATROL, verified=False)))   # M6 (P-10c): was DENY before a platform

    def test_filtered(self):
        it = Intent("LOCATED", "jump", "x", 3, decision=object(), keep_walking="left")
        f = P.filtered(it, LOC, PATROL)
        self.assertEqual((f.state, f.action, f.decision, f.keep_walking), ("PAUSED", None, None, None))
        self.assertIn("jump refused", f.reason)
        self.assertIs(P.filtered(Intent("LOCATED", "left"), LOC, PATROL).action, "left")


class TestActivity(unittest.TestCase):
    """Controller.activity: the facts the table reads (the d04cf2f potion conditions, P-12 included)."""

    def test_phases(self):
        c = Controller(S.geojson("104040001"), FarmConfig(), SmartPatrolConfig(enabled=True))
        c.platform, c.last_loc = 3, Loc("PLATFORM", platform=3, x=50.0)
        for mode, state, ph in (("FARM", "SEARCH", "patrol"), ("TRAVEL", "TRAVEL", "travel"),
                                ("FARM", "RECOVER", "recover"), ("TRAVEL", "CLIMB", "climb"), ("CLIMB", "WAIT", "climb"),
                                ("FARM", "PAUSED", "paused"), ("FARM", "LATCHED", "latched"), ("JUMP", "JUMP", "jump air"),
                                ("JUMP", "WAIT", "other")):                  # MINOR-5: a pair no row lists
            c.mode = mode
            a = c.activity(Intent(state))
            self.assertEqual((a.phase, a.on_platform, a.verified, a.product), (ph, True, True, True), (mode, state))
        c.mode, c.jleg, c.jphase = "JUMP", SimpleNamespace(start=3), "approach"
        self.assertEqual(c.activity(Intent("JUMP")).phase, "jump approach")
        self.assertTrue(c.activity(Intent("JUMP")).on_platform)
        c.last_loc = Loc("PLATFORM", platform=4, x=50.0)                          # approach, not on its start
        self.assertFalse(c.activity(Intent("JUMP")).on_platform)


class TestStructure(unittest.TestCase):
    """the executor's permission code reads no mode, intent state or position label; the replaced APIs are gone."""

    def test_executor_permission_code(self):
        src = (ROOT / "msbot/smart_patrol/executor.py").read_text(encoding="utf-8")
        fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "_tick")
        parts = []
        for n in ast.walk(fn):
            if isinstance(n, ast.If) and "potion_gate is not None" in ast.unparse(n.test):
                parts.append(ast.unparse(n))                                   # the whole potion block
            elif isinstance(n, ast.If) and "'attack'" in ast.unparse(n.test):
                parts.append(ast.unparse(n.test))                               # the attack permission conditions
            elif isinstance(n, ast.Call) and getattr(n.func, "id", None) in ("permit", "filtered", "asked"):
                parts.append(ast.unparse(n))
        self.assertGreaterEqual(len(parts), 5)
        for p in parts:
            for bad in ("ctl.mode", "it.state", "last_loc", "L.status", "loc.status", "before_take_off",
                        "located_ready"):
                self.assertNotIn(bad, p, p)

    def test_the_session_reads_one_finalized_record(self):
        """review MINOR-1 / 2 / 4 (closed loop, M3.4 runner, no key leaves the fake keyboard): after the controller's
        tick the session holds the controller's finalized snapshot, and a refused potion row is logged on its row."""
        import test_smart_patrol_m2_scenarios as M2
        import test_smart_patrol_m3_scenarios as M3
        g = S.SimGame(M2.FSOE, 1, start=(14, 75.0), n_monsters=0, **M2.LAG)
        ctl, ses, kb, ex, rows = M3.run(g, 4.0, combat=True)
        self.assertIs(ses.snap, ctl.snap); self.assertIs(ses.snap.sensing, True)
        ref = [w for r in rows for w in r.get("refused", [])]
        self.assertTrue(ref and all(w.startswith("potion refused") for w in ref), ref[:3])

    def test_a_refused_attack_row_never_reaches_the_keyboard(self):
        """K6 / fail closed (lead, M3.3 finding): an attack token the gate did not handle is refused - also when the
        policy's attack row refuses it on a RECOGNIZED tick (simulated: no such refusal exists today). Before the fix a
        refused row fell through to the plain executor, which pulses the attack key whenever allow_attack is set."""
        from unittest import mock
        import test_smart_patrol_m3_scenarios as M3
        from msbot.smart_patrol import executor as E

        def refuse_attack(snap, action, act, out=None):
            return False if action == "attack" else P.asked(snap, action, act, out)
        with mock.patch.object(E, "asked", refuse_attack):
            ctl, ses, kb, ex, rows = M3.run(M3.s7_game(), 6.0, combat=True)
        self.assertTrue(any(r.get("action") == "attack" for r in rows))          # attack intents were produced
        self.assertNotIn(ex.key_attack, {key for e, key in kb.events if e == "down"})

    def test_replaced_apis_are_gone(self):
        from msbot.smart_patrol.occlusion import OcclusionManager
        self.assertFalse(hasattr(Controller, "before_take_off")); self.assertFalse(hasattr(Controller, "located_ready"))
        self.assertFalse(hasattr(OcclusionManager, "authorize"))
        for f in ("executor.py", "controller.py", "occlusion.py"):
            src = (ROOT / "msbot/smart_patrol" / f).read_text(encoding="utf-8")
            for bad in ("before_take_off(", "located_ready(", ".authorize(", "LOCATED_KEYS"):
                self.assertNotIn(bad, src, (f, bad))


if __name__ == "__main__":
    unittest.main()
