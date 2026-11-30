"""Screen anchor (approach B, ALIGNMENT_ARCHITECTURE_NOTE.md): the coarse rope estimate (whole-pixel marker +
registration) is corrected by the bias the existing screen detector measures, once the hit is identity-checked
(rope_identity) and consistent. Real evidence: the first input-enabled Ant Tunnel I session (2026-11-30 085923), where
the coarse path ("tap right", marker 100.5) and the screen path ("tap left", marker 101.5) fought at rope 5 until the
flip limit abandoned the leg."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smart_patrol_sim as S  # noqa: E402
from msbot import geometry_catalog as GC  # noqa: E402
from msbot.farm.config import FarmConfig  # noqa: E402
from msbot.observation import CaptureStatus, Observation, PlayerObs, Status, VitalObs  # noqa: E402
from msbot.smart_patrol import geograph  # noqa: E402
from msbot.smart_patrol import rope_screen as RS  # noqa: E402
from msbot.smart_patrol.controller import ABOVE_PX, Controller, SmartPatrolConfig, rope_identity  # noqa: E402
from msbot.smart_patrol.localize import Loc  # noqa: E402
from msbot.smart_patrol.navigator import Leg  # noqa: E402

LOG = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\poc_readiness\poc_out\input_session_20261130-085923_at1\session.jsonl")


def rope(i, x, top=20.0, bottom=60.0):
    return dict(i=i, x=x, top=top, bottom=bottom)


class TestRopeIdentity(unittest.TestCase):
    """a hit is used only when the leg's rope is the only rope that can explain it (generic geometry rule)."""
    ROPES = [rope(0, 50.0), rope(1, 51.5), rope(2, 58.0), rope(3, 50.8, 5.0, 30.0)]
    MK, OFF, PX = (51.0, 50.4), (1.0, 0.0), 400.0          # marker y 50.4 -> head at geometry y 50.4, feet 55.0

    def check(self, leg_rope, rope_x):
        hit = self.PX + (rope_x + self.OFF[0] - self.MK[0]) * 16.0
        return rope_identity(self.ROPES, Leg(leg_rope, 0.0, "up", 0, 1, "up"), hit, self.PX, self.MK, self.OFF, 4.6, 16.0)

    def test_neighbour_inside_the_band_makes_it_ambiguous(self):
        self.assertFalse(self.check(0, 50.0)[0])                # rope 1 is 1.5 px away and in the band

    def test_a_hit_on_the_neighbour_is_rejected(self):
        self.assertFalse(self.check(0, 51.5)[0])

    def test_a_hit_on_another_rope_is_not_the_leg(self):
        ok, _, why = self.check(0, 58.0)
        self.assertFalse(ok); self.assertIn("rope 2", why)

    def test_a_scenery_edge_away_from_every_rope_is_rejected(self):
        self.assertFalse(self.check(2, 61.5)[0])

    def test_an_isolated_rope_is_accepted_with_its_bias(self):
        ok, b, _ = self.check(2, 58.0)
        self.assertTrue(ok); self.assertAlmostEqual(b, 0.0)

    def test_a_rope_outside_the_vertical_band_does_not_count(self):
        ok, _, _ = rope_identity([rope(3, 50.8, 5.0, 30.0), rope(2, 50.0)], Leg(2, 0.0, "up", 0, 1, "up"),
                                 self.PX + (50.0 + 1.0 - 51.0) * 16, self.PX, self.MK, self.OFF, 4.6, 16.0)
        self.assertTrue(ok)                                      # rope 3 ends at y 30, above the inspected band


class TestBandMatchesTheDetector(unittest.TestCase):
    def test_above_head_band_is_the_one_entry_hit_inspects(self):
        seen = {}
        with mock.patch.object(RS, "detect", side_effect=lambda img, c, rows, *a, **k: seen.setdefault("rows", rows)):
            obs = SimpleNamespace(player=SimpleNamespace(x=400.0, feet_y=450.0, box=(393, 390, 407, 405)), marker=(50.0, 40.0))
            RS.entry_hit(None, obs, (1, 0), Leg(0, 49.0, "up", 0, 1, "up"), 16.0)
        self.assertEqual(seen["rows"][0][0], 390 - ABOVE_PX)


def log_rows():
    return [json.loads(l) for l in LOG.read_text(encoding="utf8").splitlines() if l.startswith('{"t"')]


def replay(learn=True, hide_after=None, validate=True):
    """the recorded rope-5 approach (t 11.9-14.8) through the production Controller, open loop. Localizer results as
    logged; the detector is replaced by the logged screen positions: it returns the nearest logged rope screen x when
    that lies inside the +-24 px window the controller asks for (the character moved a few px in this interval). The
    logged screen distances are integers of taps (|d| > 4), so the stand-in uses |d| + 0.5."""
    rows = log_rows()
    geo = geograph.load(GC.ROOT / GC.Catalog(GC.ROOT).maps["105050000"]["json"])
    cfg = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=validate)
    ctl = Controller(geo, FarmConfig(), cfg)
    if not learn:
        ctl._learn_anchor = lambda *a, **k: None
    hits = []
    for r in rows:
        sr = r.get("screen_rope")
        if sr and sr.get("x") is not None and "screen (" in (r["reason"] or ""):
            d = int(r["reason"].split("screen (")[1].split(" px")[0])
            d = d + (0.5 if d > 0 else -0.5)
            hits.append((r["t"], sr["x"], sr["x"] - d))
    near = lambda t: min(hits, key=lambda h: abs(h[0] - t))     # noqa: E731
    r5 = ctl.world.links[5]
    ctl.platform, ctl.cand = 3, (3, 3); ctl.nav.arrive(3); ctl.loc.gaps.extend([4.14] * 30)
    ctl.mode, ctl.mode_t, ctl.attempts = "TRAVEL", 11.9, 0
    ctl.leg = Leg(5, r5["x"], "up", 3, r5["top_platform"], "jump_up")
    out, k, offy = [], 0, None
    for r in rows:
        if not 11.9 <= r["t"] <= 14.8 or not r["loc"] or r["loc"][2] is None:
            continue
        k += 1
        _, rx, px = near(r["t"])
        mk = tuple(r["marker"]); offx = round(mk[0] - r["loc"][2])
        if offy is None:                    # the registration offset is an integer and constant in this interval
            offy = round(mk[1] - (ctl.world.surface_y(3, r["loc"][2]) - r["loc"][4]))
        loc = Loc("PLATFORM", platform=3, x=r["loc"][2], offset=(offx, offy), height=r["loc"][4])
        ctl.loc.locate = lambda *a, _l=loc, **kw: _l
        asked = {}

        def fine(leg, _px=px, _rx=rx, _mk=mk, _off=offx, _k=k, _t=r["t"]):
            c = _px + (leg.x + _off - _mk[0]) * 16.0; asked["c"] = c - _px
            if hide_after is not None and _t >= hide_after and _k % 2 == 0:
                return None                                       # rope hidden (monster / effect) on this frame
            return _rx if abs(_rx - c) <= 24 else None
        o = Observation(frame_id=k, t=r["t"], capture=CaptureStatus.OK, foreground=True,
                        player=PlayerObs(px, 450.0, (int(px) - 7, 390, int(px) + 8, 405), 1.0, "left"),
                        player_status=Status.OK, marker=mk, marker_status=Status.OK, hp=VitalObs(100.0))
        it = ctl.tick(o, (offx, offy, 0.9), None, r["t"], fine)
        out.append(dict(t=r["t"], marker=mk[0], state=it.state, action=it.action, reason=it.reason or "",
                        screen=rx - px, anchor=ctl.anchor, asked=asked.get("c"), raw=(r5["x"] + offx - mk[0]) * 16.0))
        if it.state != "TRAVEL":
            break
    return out


def direction(o):
    """walking / entry direction of a decision ('left' / 'right'), or None."""
    return next((t for t in (o["action"] or "").split("+") if t in ("left", "right")), None)


@unittest.skipUnless(LOG.exists(), "recorded Ant Tunnel I input session not available")
class TestRecordedRopeFiveConflict(unittest.TestCase):
    """Real session 085923 replayed open loop. Since M1-prep (D63 / D65) an up entry walks to the rope with up held
    (no taps); the property under test is unchanged: after the anchor, every decision follows the SCREEN."""

    def test_without_the_anchor_the_recorded_conflict_reappears(self):
        out = replay(learn=False)
        against = [o for o in out if direction(o) == "right" and o["screen"] < 0 and o["asked"] is None]
        self.assertTrue(against, "the coarse estimate should send the character right while the rope is on the left")

    def test_the_anchor_is_the_measured_bias_and_the_screen_decides_afterwards(self):
        out = replay()
        anchored = [o for o in out if o["anchor"] is not None]
        self.assertTrue(anchored)
        self.assertAlmostEqual(anchored[0]["anchor"], 0.71, delta=0.12)         # = independent climb anchor +0.7
        for o in anchored:
            self.assertIsNotNone(o["asked"], o)                                  # the screen is consulted every frame
            self.assertEqual(direction(o) == "right", o["screen"] > 0, o)        # and the direction follows it
        self.assertFalse([o for o in out if o["state"] == "WAIT"])               # not abandoned
        entry = [o for o in anchored if o["state"] == "CLIMB"]
        self.assertTrue(entry and entry[0]["action"].endswith("+up+jump"), entry)  # jump-grab while walking, no taps
        self.assertFalse([o for o in out if (o["action"] or "").startswith("tap_")])

    def test_corrected_window_contains_the_rope_where_the_raw_one_did_not(self):
        late = [o for o in replay() if o["anchor"] is not None and o["marker"] == 100.5]
        self.assertTrue(late)
        for o in late:
            self.assertLessEqual(abs(o["asked"] - o["screen"]), 24, o)            # detector window +-24 px
        conflict = [o for o in late if o["screen"] < 0]                          # rope left, coarse said right
        self.assertTrue(conflict)
        for o in conflict:
            self.assertGreater(abs(o["raw"] - o["screen"]), 24, o)                # the uncorrected centre misses it

    def test_hidden_rope_does_not_bring_the_oscillation_back(self):
        """recovery mode (a miss is not fatal): after the anchor the rope is hidden on every second frame. Near the
        rope only the screen may turn the character: no step goes against what the screen last showed."""
        out = replay(hide_after=13.9, validate=False)
        anchored = [o for o in out if o["anchor"] is not None]
        self.assertTrue(anchored)
        last = None
        for o in out:
            if o["state"] == "TRAVEL" and last is not None and o["anchor"] is not None:
                self.assertEqual(direction(o) == "right", last > 0, o)
            last = o["screen"]                    # where the rope really was on this frame (recorded)
        self.assertFalse([o for o in out if o["state"] == "WAIT"])
        self.assertTrue([o for o in out if o["state"] == "CLIMB" and o["action"].endswith("+up+jump")])


def closed_loop(mid, seed, bias, learn=True, seconds=120):
    import test_smart_patrol_stage2 as T
    g = S.SimGame(mid, seed, quantize=True, grab_px=0.15)
    o0 = g.observe

    def obs():
        o, off, mv = o0(); return o, (off[0] + bias, off[1], off[2]), mv
    g.observe = obs

    class C(Controller):
        if not learn:
            def _learn_anchor(self, *a, **k):
                return None
    T.Controller = C
    try:
        cfg = SmartPatrolConfig(enabled=True, movement_only=True, jump_grab=True, validate_transitions=True)
        _, ctl, ses, kb, eng, recs = T.run_keys(mid, seed, seconds, cfg, game=g)
    finally:
        T.Controller = Controller
    return g, ses, recs


class TestClosedLoopWithRegistrationBias(unittest.TestCase):
    """the mock is NOT changed; only the residual x bias measured live is added to the offset the controller sees."""

    def test_bias_no_longer_causes_oscillation_abandons(self):
        g, ses, recs = closed_loop("101010102", 1, 1)
        self.assertFalse([r for r in recs if "cannot line up" in (r["reason"] or "")])
        acc = [r for r in recs if r["level_change"]]
        self.assertTrue(acc)                                                     # was 0 with 2 oscillation abandons
        self.assertFalse([r for r in acc if r["game_platform"] != r["level_change"][1]])
        self.assertFalse([r for r in recs if r["state"] in ("PAUSED", "LATCHED") and r["held"]])
        self.assertFalse(g.violations)

    def test_without_bias_the_behaviour_is_unchanged(self):
        a = [r["level_change"] for r in closed_loop("104030001", 1, 0)[2] if r["level_change"]]
        b = [r["level_change"] for r in closed_loop("104030001", 1, 0, learn=False)[2] if r["level_change"]]
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
