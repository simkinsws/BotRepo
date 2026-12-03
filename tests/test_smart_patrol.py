"""Smart Patrol V1 stage 0 (offline; mock game + recordings; NO input): localisation, navigation across platforms,
existing farm Planner per platform, climb state machine and the safety rules S1-S8 of msbot.smart_patrol.controller."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import smart_patrol_sim as S  # noqa: E402

from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, MonsterObs, Observation, Status  # noqa: E402
from msbot.smart_patrol.actions import MockActionSink  # noqa: E402
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig  # noqa: E402
from msbot.smart_patrol.localize import CAL_MAX, CAL_MIN, Localizer, RegistrationOffset, VOTES  # noqa: E402
from msbot.smart_patrol.monster_source import MonsterView, from_engine, from_rb8  # noqa: E402
from msbot.smart_patrol.world import State  # noqa: E402

MAPS = ["104030001", "104040001", "104040000", "105050000", "101040001", "100040000", "101010102", "105050300"]
ON = SmartPatrolConfig(enabled=True)
STRICT = SmartPatrolConfig(enabled=True, jump_grab=True, recovery=False)


class TestSafety(unittest.TestCase):
    def test_s1_disabled_by_default_sends_nothing(self):
        g, ctl, sink, out, _ = S.run("104030001", 1, 20, cfg=SmartPatrolConfig())
        self.assertEqual({i.state for i in out}, {"PAUSED"}); self.assertFalse([e for e in sink.log if e[0] == "send"])

    def test_s2_unknown_position_pauses_and_releases(self):
        g = S.SimGame("104030001", 1); ctl = Controller(g.j, FarmConfig(), ON); sink = MockActionSink()
        for k in range(80):
            o, off, mv = g.observe()
            if 40 <= k < 50:
                o = o.__class__(**{**o.__dict__, "marker": None})
            it = ctl.tick(o, off, mv, g.t); sink.apply(it); g.apply(sink.held if it.state != "PAUSED" else None)
            if 40 <= k < 50:
                self.assertEqual(it.state, "PAUSED"); self.assertIsNone(sink.held)

    def test_start_at_a_rope_steps_clear_and_calibrates(self):
        """was a permanent pause ('start on open ground'); since the start-up step (roadmap step 3) the bot walks to the
        nearest spot where the unchanged calibration can sample, then localizes."""
        g = S.SimGame("104030001", 1, start=(0, 91.5))                   # 1.1 px from rope 3
        _, ctl, sink, out, _ = S.run("104030001", 1, 10, game=g)
        k = next(i for i, it in enumerate(out) if it.recovered == "startup step")
        self.assertEqual(out[k].action, "right" if 91.5 >= [q for q in ctl.loc.g["ropes"] if q["i"] == 3][0]["x"] else "left")
        self.assertEqual({it.state for it in out[:k]}, {"PAUSED"})       # nothing before the start-up step
        self.assertIsNotNone(ctl.loc.height()); self.assertEqual(ctl.platform, 0)

    def test_s4_unsanctioned_level_change_latches(self):
        def teleport(k, g):
            if k == 120:
                p = [q for q in g.w.spans if q != g.s.platform and g.w.region[q] == g.w.region[g.s.platform]][0]
                a, b = g.w.spans[p][0]; g.s = State(platform=p, x=(a + b) / 2)
        g, ctl, sink, out, _ = S.run("104040001", 1, 30, cfg=STRICT, hook=teleport)
        self.assertEqual(out[-1].state, "LATCHED"); self.assertIn("unsanctioned level change", ctl.latched)
        self.assertTrue(sink.latched); self.assertIsNone(sink.held)

    def test_s5_failed_climbs_retry_then_latch(self):
        g = S.SimGame("104030001", 1, refuse_climb=True)
        _, ctl, sink, out, _ = S.run("104030001", 1, 200, cfg=STRICT, game=g)
        self.assertIn("did not get onto rope", ctl.latched); self.assertTrue(sink.latched)

    def test_s6_old_monster_pictures_never_cause_attacks(self):
        g = S.SimGame("104030001", 2, delay_ticks=12)                  # 1.2 s > max_monster_age_s 0.8
        _, _, _, out, _ = S.run("104030001", 2, 120, game=g)
        self.assertFalse([i for i in out if i.state in ("ATTACK", "APPROACH")])

    def test_s7_next_attack_needs_a_picture_after_the_last_attack(self):
        g = S.SimGame("104030001", 1); ctl = Controller(g.j, FarmConfig(), ON)
        o, _, _ = g.observe(); ctl.last_attack_t = 10.0
        m = MonsterObs("x", 420.0, 450.0, (400, 410, 440, 450), 0.9, "left")
        before = ctl._obs_for_planner(o, MonsterView("rb8", True, (m,), 9.9), 10.2)
        after = ctl._obs_for_planner(o, MonsterView("rb8", True, (m,), 10.1), 10.2)
        self.assertFalse(before.monsters_fresh); self.assertTrue(after.monsters_fresh)

    def test_s8_latched_stays_latched_until_reset(self):
        g = S.SimGame("104030001", 1, refuse_climb=True)
        _, ctl, _, out, _ = S.run("104030001", 1, 220, cfg=STRICT, game=g)
        k = next(i for i, x in enumerate(out) if x.state == "LATCHED")
        self.assertEqual({x.state for x in out[k:]}, {"LATCHED"})


class TestClosedLoop(unittest.TestCase):
    """mock game on the 8 in-app catalog maps: multi-platform patrol inside the verified region."""

    @classmethod
    def setUpClass(cls):
        cls.runs = {m: S.run(m, 1, 300) for m in MAPS}

    def test_no_invariant_violation_no_latch_no_false_arrival(self):
        for m, (g, ctl, sink, out, _) in self.runs.items():
            self.assertEqual(g.violations, [], m); self.assertIsNone(ctl.latched, m)
            self.assertFalse(g.s.rope is not None and ctl.mode == "FARM", m)

    def test_multi_platform_coverage_of_the_verified_region(self):
        full = 0
        for m, (g, ctl, sink, out, _) in self.runs.items():
            visited = {i.platform for i in out if i.platform is not None}
            self.assertLessEqual(len({ctl.world.region[p] for p in visited}), 1, m)   # never leaves its verified region
            full += visited == set(g.region)
        self.assertGreaterEqual(full, 6)                                  # 6 of 8 maps (2 documented limitations)

    def test_level_changes_only_over_verified_links(self):
        n = 0
        for m, (g, ctl, sink, out, _) in self.runs.items():
            pairs = {frozenset((r["top_platform"], r["bottom_platform"])) for r in g.w.links.values()}
            for i in out:
                if i.accepted_level_change:
                    self.assertIn(frozenset(i.accepted_level_change), pairs, m); n += 1
        self.assertGreater(n, 50)

    def test_combat_happens_on_several_platforms(self):
        g, ctl, sink, out, _ = self.runs["104040001"]
        self.assertGreater(g.kills, 5)
        self.assertGreater(len({i.platform for i in out if i.state == "ATTACK"}), 2)

    def test_deterministic(self):
        self.assertEqual(S.run("105050000", 4, 60)[4], S.run("105050000", 4, 60)[4])


class TestParts(unittest.TestCase):
    def test_registration_returns_the_art_peak_and_its_confidence(self):
        """the offset is the colour-art peak near the edge search's candidate; confirmed (>= FLOOR_OK) only when that peak
        beats its four one-pixel neighbours by ART_MARGIN_OK; a flat art response is never confirmed."""
        import numpy as np
        from msbot.smart_patrol.localize import ART_MARGIN_OK, FLOOR_OK

        def sharp(at, top=0.8, rest=0.3):
            return lambda crop, geo, dx, dy: top if (dx, dy) == at else rest
        with mock.patch("msbot.geometry.load_files"), mock.patch("msbot.geometry.register") as register, \
                mock.patch("msbot.geometry.art_corr") as art, \
                mock.patch("msbot.geometry.art_candidates", return_value=[]):     # no art-stage candidates here
            reg = RegistrationOffset("geometry", "minimap")
            crop = np.zeros((8, 8), dtype=np.uint8)
            ret = [(1, 0, 0)]                                              # the full search asks for its regions (a list)
            register.side_effect = lambda *a, regions=False, **k: [ret[0]] if regions else ret[0]
            art.side_effect = sharp((0, -1))                             # the art peak is one row above the candidate
            for _ in range(VOTES):
                self.assertEqual(reg(crop), (0, -1, 1.0))
            art.side_effect = sharp((0, -1), top=0.3 + ART_MARGIN_OK)       # exactly the provisional margin
            self.assertEqual(reg(crop), (0, -1, FLOOR_OK))
            ret[0] = (1, 2, 1)                                             # the view scrolled: re-registered at the new peak
            art.side_effect = sharp((2, 1))
            self.assertEqual(reg(crop)[:2], (2, 1))
            art.side_effect = lambda crop, geo, dx, dy: 0.3                 # flat: no unique peak
            self.assertLess(reg(crop)[2], FLOOR_OK)

    def test_ambiguous_rope_endpoint_cannot_recalibrate_standing_height(self):
        loc = Localizer(S.geojson("104040001"))
        loc.gaps.extend([4.5] * 30)
        for _ in range(300):
            result = loc.locate((44.5, 104.5), (2, 1, 0.9))
            self.assertEqual(result.status, "UNCERTAIN")
        self.assertEqual(list(loc.gaps), [4.5] * 30)

    def test_localizer_skips_tiny_floor_pieces_and_keeps_the_current_platform(self):
        g = S.SimGame("104040001", 1, start=(0, 25.75))                   # under a 0.8 px box piece
        loc = Localizer(g.j); loc.gaps.extend([4.5] * 30)                 # height already calibrated elsewhere
        o, off, _ = g.observe(); x = loc.locate(o.marker, off, prefer=0)
        self.assertEqual((x.status, x.platform), ("PLATFORM", 0))

    def test_a_start_under_a_tiny_floor_piece_calibrates_on_its_platform(self):
        """was a documented start limitation (permanent pause): the calibration used the nearest floor, here a piece at
        the marker's height, and needed a start-up step out from under it. L2 (2026-12-02): the calibration measures
        the nearest floor in the marker-height band, so it calibrates in place on the floor it stands on - the true
        platform with the true marker height, and every patrol decision is made on the platform it is really on."""
        g = S.SimGame("104040001", 1, start=(0, 25.75))
        truth = []
        _, ctl, sink, out, _ = S.run("104040001", 1, 10, game=g,
                                     hook=lambda k, g: truth.append(g.s.platform if g.s.rope is None else None))
        self.assertFalse([it for it in out if it.recovered == "startup step"])
        self.assertTrue(CAL_MIN <= ctl.loc.height() <= CAL_MAX)
        self.assertAlmostEqual(ctl.loc.height(), g.h, delta=0.5)                  # the true marker height, not a piece
        active = [(it.platform, p) for it, p in zip(out, truth) if it.state in ("SEARCH", "TRAVEL")]
        self.assertTrue(active)                                                   # it patrols
        self.assertEqual(active[0][0], 0)                                         # calibrated on its own platform
        # (F1, 2026-12-03: the bot may then leave platform 0 by a monster goal - this mock enables the rope jump-grab -
        #  so the platform at the END of the run is no longer the calibration's result; the check below still holds)
        self.assertFalse([a for a in active if a[0] != a[1]])                     # never on a wrong platform

    def test_monster_sources_share_one_interface(self):
        from rb8.diagnostics import Result
        m = (MonsterObs("pig", 410.0, 452.0, (400, 420, 420, 452), 0.9, "left"),)
        r = from_rb8(Result(5, 100.3, "104030001", "ok", 19, m, {}, 280.0, frame_t=100.0))
        e = from_engine(Observation(frame_id=7, t=100.0, capture=CaptureStatus.OK, monsters=m, monsters_status=Status.OK,
                                    monsters_age_s=0.2, monsters_frame_id=6))
        self.assertEqual((r.monsters, r.picture_t, r.ok), (m, 100.0, True))
        self.assertEqual((e.monsters, round(e.picture_t, 3), e.ok), (m, 99.8, True))


REC = Path(r"C:\GIT\sprite_check\d46\live_session")
HHG2 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\hhg2\replay.json")


@unittest.skipUnless(REC.exists() and HHG2.exists(), "HHG II recording not available")
class TestReplayHHG2(unittest.TestCase):
    """the controller on the recorded HHG II session (human play; decisions are not executed)."""

    def test_replay(self):
        import cv2
        from msbot import geometry_catalog as GC
        from msbot.smart_patrol.localize import RegistrationOffset
        c = GC.Catalog(GC.ROOT); e = c.maps["104040001"]
        ctl = Controller(S.geojson("104040001"), FarmConfig(), ON)
        reg = RegistrationOffset(GC.ROOT / e["json"], GC.ROOT / e["png"])
        frames = json.loads(HHG2.read_text())["frames"]; states = {}; latches = 0
        for r in frames:
            img = cv2.imread(str(REC / "frames" / r["frame"]))
            x1, y1, x2, y2 = (int(v) for v in r["rect"]) if r["rect"] else (0, 0, 0, 0)
            off = reg(img[y1:y2, x1:x2]) if r["rect"] else None
            from msbot.observation import PlayerObs
            pl = PlayerObs(r["player"][0], r["player"][1], tuple(r["player"][2]), 1.0, "left") if r["player"] else None
            o = Observation(frame_id=r["i"], t=r["t"], capture=CaptureStatus.OK, foreground=True, player=pl,
                            player_status=Status.OK if pl else Status.NOT_FOUND, marker=tuple(r["marker"]) if r["marker"] else None)
            mons = tuple(MonsterObs(n, (b[0] + b[2]) / 2, b[3], tuple(b), s, "left") for n, b, s in r["monsters"])
            mv = MonsterView("engine", True, mons, r["t"] - r["age_s"], r["i"])
            it = ctl.tick(o, off, mv, r["t"]); states[it.state] = states.get(it.state, 0) + 1
            if it.leg is not None:
                self.assertIn(it.leg.rope, ctl.world.links)                   # only verified ropes, ever
            if it.state == "LATCHED":
                latches += 1; ctl.reset()                                      # human level changes are expected
        self.assertGreater(states.get("PAUSED", 0) + states.get("WAIT", 0), 0)
        self.assertGreater(sum(v for k, v in states.items() if k not in ("PAUSED", "LATCHED")), len(frames) // 2)


if __name__ == "__main__":
    unittest.main()
