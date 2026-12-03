"""F0 (2026-12-03, PRODUCT_EFFECTIVENESS_PROPOSAL.md revision 3): product measurement - measurement only, no behaviour
change. Covers:
  - the monster funnel: the platform test keeps exactly what it kept before and names why each monster was set aside;
    the session row carries the funnel on FARM ticks only; computing it never changes a decision (closed-loop mock);
  - session_checks.engagement: time shares, legs, displacements, the double-tap watch, unanswered HP drops, the funnel
    shares and reachable idle (O-3) with the map's own edge sets;
  - on the two recorded FSoE sessions of 2026-12-03 (when present): the figures of the independent review."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
from smart_patrol_sim_vitals import CombatGame, run_vitals  # noqa: E402

from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import MonsterObs  # noqa: E402
from msbot.smart_patrol import geograph as GG  # noqa: E402
from msbot.smart_patrol import session_checks as SC  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.executor import ExecConfig  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView  # noqa: E402

FSOE = "100040000"
COMBAT = SmartPatrolConfig(enabled=True, movement_only=False)
ROOT = Path(__file__).resolve().parents[1]
RECORDED = [ROOT / "data_lab/lab_batches/batch_20261203-094841/s01/session_20261203-094842",
            ROOT / "data_lab/lab_batches/batch_20261203-095714/s01/session_20261203-095715"]


def fsoe():
    e = GC.Catalog(GC.ROOT).maps[FSOE]
    return Controller(GG.load(GC.ROOT / e["json"]), FarmConfig(), COMBAT)


def mon(x, feet):
    return MonsterObs("m", float(x), float(feet), (int(x) - 20, int(feet) - 40, int(x) + 20, int(feet)), 0.9, "left")


class TestFunnel(unittest.TestCase):
    def test_the_platform_test_keeps_the_same_monsters_and_names_the_reasons(self):
        c = fsoe(); c.platform = 0
        obs = SimpleNamespace(player=SimpleNamespace(x=400.0, feet_y=450.0))
        loc = SimpleNamespace(x=10.0)                                   # ground (platform 0) spans 4.1 .. 213.1
        mv = MonsterView("rb8", True, (mon(450, 452), mon(430, 300), mon(100, 450)), 1.0, 7)
        plain = c._on_platform(obs, loc, mv)
        seen = []
        kept = c._on_platform(obs, loc, mv, seen)
        self.assertEqual(kept, plain)                                   # what is kept is unchanged
        self.assertEqual([m.x for m in kept.monsters], [450.0])
        self.assertEqual([w for _, _, w in seen], ["own", "level", "ends"])
        sc = c.farm_cfg.screen_px_per_minimap_px
        self.assertAlmostEqual(seen[1][1] - seen[0][1], (300 - 452) / sc, places=6)   # map y from the screen height

    def combat(self, seconds=60, patch_funnel=False):
        g = CombatGame("104030001", 1, contact_dmg=8.0, **CombatGame.MEASURED)
        p = mock.patch.object(Controller, "_funnel", lambda *a, **k: None) if patch_funnel else mock.patch.dict({})
        with p:
            return run_vitals("104030001", 1, seconds, game=g, cfg=COMBAT, exec_cfg=ExecConfig(allow_attack=True))

    def test_the_session_row_carries_the_funnel_on_farm_ticks_only(self):
        recs = self.combat()[4]
        farm = [r for r in recs if r.get("funnel")]
        self.assertTrue(farm)
        for r in recs:
            if r.get("state") in ("TRAVEL", "CLIMB", "JUMP", "RECOVER", "PAUSED", "LATCHED", None):
                self.assertIsNone(r.get("funnel"), r)
        for r in farm:
            f = r["funnel"]
            self.assertEqual(f["own"] + f["ends"] + f["level"], len(f["mons"]))
            self.assertLessEqual(len(f["mons"]), f["rec"])
        self.assertTrue(any(r["funnel"]["rec"] for r in farm))          # the mock's monsters were seen

    def test_computing_the_funnel_never_changes_a_decision(self):
        a, b = self.combat(), self.combat(patch_funnel=True)
        key = lambda recs: [(r.get("state"), r.get("action"), r.get("reason"), r.get("sent")) for r in recs]   # noqa: E731
        self.assertEqual(key(a[4]), key(b[4]))


def row(t, state="SEARCH", reason="no monster visible: searching left", sent="hold left: holding (lease renewed)", **kw):
    p = kw.pop("platform", 0)
    return dict(t=t, state=state, reason=reason, sent=sent, platform=p, loc=["PLATFORM", p, 10.0], **kw)


class TestEngagement(unittest.TestCase):
    def test_time_shares_legs_displacements(self):
        rows = [row(0.0), row(1.0, state="ATTACK", reason="Slime in range (8 <= 70 px)",
                                sent="attack burst 1 on Slime: sent (not yet confirmed by the game)"),
                row(2.0, state="WAIT", reason="holding: engaged target not visible for 0.2s"),
                row(3.0, state="JUMP", reason="jump leg: platform 0 -> 9 (stand jump, ...)"),
                row(4.0, state="WAIT", reason="jump done: platform 0 -> 9", level_change=[0, 9], verified=True),
                row(5.0, state="WAIT", reason="on rope 3 instead of rope 2 - leg abandoned", recovered="abandoned"),
                row(6.0, state="WAIT", reason="jump leg: landed on platform 0, not verified as platform 13 - displaced",
                    recovered="displaced"),
                row(7.0, state="WAIT", reason="unsanctioned level change: platform 14 -> 0 - displaced", recovered="displaced"),
                row(8.0, state="PAUSED", reason="position uncertain")]
        e = SC.engagement(rows)
        self.assertEqual(e["time_s"]["fighting"], 2.0); self.assertEqual(e["time_s"]["no_target"], 1.0)
        self.assertEqual(e["time_s"]["legs"], 2.0)
        self.assertEqual(e["legs"], dict(verified=1, failed=2, finished=3, verified_share=0.333))
        self.assertEqual(e["displacements"], 2); self.assertEqual(e["bursts"], 1)

    def test_double_taps_and_unanswered_hp_drops(self):
        tap = "tap left: sent (not yet confirmed by the game)"
        rows = [row(0.00, sent=tap, hp=100.0), row(0.15, sent=tap, hp=100.0),           # a double tap
                row(1.00, sent="hold left: holding (key-down sent)", hp=100.0),
                row(1.30, sent="hold left: holding (key-down sent)", hp=100.0),          # 0.3 s apart: not counted
                row(2.00, sent="hold left+up", hp=100.0), row(2.10, sent="hold left+up", hp=100.0),   # compound: not counted
                row(3.00, hp=92.0), row(3.20, hp=90.0),                                   # one contact (grouped)
                row(10.0, hp=85.0),
                row(10.5, state="ATTACK", reason="Pig in range (10 <= 70 px)",
                    sent="attack burst 1 on Pig: sent (not yet confirmed by the game)", hp=85.0)]
        e = SC.engagement(rows)
        self.assertEqual(e["double_taps"], 1)
        self.assertEqual((e["hp_drops"], e["hp_drops_unanswered"]), (2, 1))

    def test_funnel_shares_and_reachable_idle(self):
        c = fsoe()
        reach = SC.goal_reach(c)
        self.assertTrue({24, 26} <= reach[0])                           # the ground loop could add 24 and 26
        self.assertFalse({21, 5} & reach[0])                            # no way back from these (open issue P-3)
        tol = c.cfg.level_tol_px / c.farm_cfg.screen_px_per_minimap_px
        x26 = 140.0; y26 = c.world.surface_y(26, x26)
        x21 = 150.0; y21 = c.world.surface_y(21, x21)
        self.assertEqual(SC.place(c.world, x26, y26, tol), 26)
        f = lambda mons, own=0: dict(rec=len(mons), own=own, ends=0, level=len(mons) - own, fresh=True, bars=0,   # noqa: E731
                                     mons=[[x, y, "level"] for x, y in mons])
        rows = [row(0.0, funnel=f([(x26, y26)])), row(1.0, funnel=f([(x21, y21)])), row(2.0, funnel=f([])),
                row(3.0, state="ATTACK", reason="Slime in range (8 <= 70 px)", funnel=f([(140.0, 150.0)], own=1)),
                row(4.0, funnel=None)]
        e = SC.engagement(rows, c)
        self.assertEqual(e["reachable_idle_s"], 1.0)                    # only the monster on 26 counts
        self.assertEqual(e["funnel"]["own_platform_share"], 0.25)
        self.assertEqual(e["funnel"]["recognised_share"], 0.75)
        self.assertNotIn("reachable_idle_s", SC.engagement(rows))       # without the map: not measured

    def test_the_check_report_includes_engagement(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        (d / "session.jsonl").write_text("\n".join(json.dumps(r) for r in [row(0.0), row(1.0), {"end": "session ended"}]))
        r = SC.check(d)
        self.assertEqual(r["engagement"]["time_s"]["no_target"], 1.1)
        self.assertEqual(r["violations"], [])


@unittest.skipUnless(all((d / "session.jsonl").exists() for d in RECORDED), "the 2026-12-03 FSoE recordings are not here")
class TestRecordedSessions(unittest.TestCase):
    """The independent review's figures, from the logs alone (the old sessions have no funnel)."""

    def test_the_review_figures(self):
        want = [dict(fighting=0.0345, no_target=0.753, legs=(14, 17), displacements=2, double_taps=5, bursts=7, unanswered=1),
                dict(fighting=0.0178, no_target=0.7586, legs=(15, 16), displacements=1, double_taps=2, bursts=5, unanswered=0)]
        for d, w in zip(RECORDED, want):
            e = SC.check(d)["engagement"]
            self.assertAlmostEqual(e["time_share"]["fighting"], w["fighting"], places=3)
            self.assertAlmostEqual(e["time_share"]["no_target"], w["no_target"], places=3)
            self.assertEqual((e["legs"]["verified"], e["legs"]["finished"]), w["legs"])
            self.assertEqual((e["displacements"], e["double_taps"], e["bursts"], e["hp_drops_unanswered"]),
                             (w["displacements"], w["double_taps"], w["bursts"], w["unanswered"]))
            self.assertIsNone(e["funnel"])


if __name__ == "__main__":
    unittest.main()
