"""0.1.7 Classic technical compatibility, per-client DATA (offline): the bot's game data is Cosmic's; the Classic
client never gets it silently.
- combat profile (msbot.combat_profile.profile): Cosmic its bundled file, exactly as before; Classic the generic profile
  (the basic attack only) with a note that the Cosmic data is not verified for Classic; not named = the identified
  client (Cosmic while not identified, as before);
- session EXP (msbot.perception.stats.ExpTracker, msbot.dashboard_stats.DashboardStats): Cosmic, and a host that
  names no client, identical to before; Classic assumes no Cosmic EXP rule (a fall: a lower bound, levels unknown);
- WZ enrichment (msbot.geometry_catalog.Catalog): unknown (None) for Classic when the client is named; as before
  otherwise."""
import unittest

from msbot import client as CL
from msbot import combat_profile as P
from msbot import dashboard_stats as DS
from msbot import geometry_catalog as GC
from msbot.observation import Status
from msbot.perception import stats


def reading(exp, pct_h, level=None):
    return stats.StatsReading(exp, pct_h, level, Status.OK, "")


def at(exp, need, level=None):
    return exp, exp * 10000 // need, level


def feed(seq, client=None, confirm=2, dt=0.5, keyword=True):
    tr = stats.ExpTracker(confirm, client=client) if keyword else stats.ExpTracker(confirm)
    t = 0.0
    for item in seq:
        for _ in range(confirm):
            tr.update(t, reading(*item))
            t += dt
    return tr.summary()


# sequences that exercise every EXP rule: rises; a death decided by S6; a level-up by S4 (the other client's real
# readings, need(8) 840); an open fall; a gap break decided as no level change
NEED = 10_000
SEQS = {
    "rises": [at(e, NEED, 30) for e in (5000, 5100, 5300)],
    "deaths": [at(e, NEED, 30) for e in (5000, 4500, 4700, 4200, 4300)],
    "level_up": [(827, 9845, 8), (835, 9940, 8), (26, 209, 9), (77, 620, 9)],
    "open_fall": [at(336, 840, 8), (0, 0, 9)],
    "deep_gain": [(420, 5000, 8), at(80, 1242, 9)],
}


class TestCombatProfile(unittest.TestCase):
    def setUp(self):
        P.profile.cache_clear(); self.addCleanup(P.profile.cache_clear)
        self.addCleanup(CL.observe, CL.measured()); self.addCleanup(CL.set_manual, CL.manual())
        CL.set_manual(CL.AUTO)

    def test_cosmic_is_the_bundled_file_as_before(self):
        p = P.profile("cosmic")
        self.assertEqual((p.version, p.note, p.generic), ("combat.cosmic.1", None, False))
        self.assertIs(P.profile("cosmic"), p)                                   # read once per process and client
        self.assertEqual(p, P.load(P.release.resource_path(P.RESOURCE)))       # exactly the file

    def test_classic_never_gets_the_cosmic_values(self):
        p = P.profile("classic")
        self.assertTrue(p.generic)
        self.assertEqual(p.attack_skills(), [])                                 # no Lucky Seven, no Cosmic numbers
        self.assertEqual(p.entries, P.GENERIC["entries"])
        self.assertIn("not verified for Classic", p.note)
        self.assertIn("no combat data for the Classic client", p.note)

    def test_not_named_follows_the_identified_client(self):
        if CL.lab_forced():
            self.skipTest("the lab launcher forces Cosmic")
        CL.observe(None)                                                        # not identified: Cosmic, as before
        self.assertEqual(P.profile().version, "combat.cosmic.1")
        CL.observe((800, 600))
        self.assertEqual(P.profile().version, "combat.cosmic.1")
        CL.observe((1366, 768))
        self.assertTrue(P.profile().generic)
        CL.set_manual(CL.COSMIC)                                                # the user's choice wins
        self.assertEqual(P.profile().version, "combat.cosmic.1")


class TestExpRulesPerClient(unittest.TestCase):
    def test_cosmic_and_unnamed_identical_to_before(self):
        for name, seq in SEQS.items():
            before = feed(seq, keyword=False)                                   # the pre-0.1.7 call
            self.assertEqual(feed(seq, client=None), before, name)
            self.assertEqual(feed(seq, client="cosmic"), before, name)

    def test_classic_rises_are_exact(self):
        s = feed(SEQS["rises"], client="classic")
        self.assertEqual((s.exp_gained, s.partial, s.levels_gained), (300, False, 0))

    def test_classic_a_fall_is_a_lower_bound_never_a_cosmic_rule(self):
        for name in ("deaths", "level_up", "open_fall", "deep_gain"):
            cosmic, s = feed(SEQS[name]), feed(SEQS[name], client="classic")
            self.assertTrue(s.partial, name)
            self.assertIsNone(s.exp_gained, name)
            self.assertIsNone(s.levels_gained, name)
            self.assertEqual(s.levels_gained_min, 0, name)
            self.assertIsNone(s.exp_gained_range[1], name)
            self.assertLessEqual(s.exp_gained_range[0], cosmic.exp_gained_range[0], name)   # never above Cosmic's
            self.assertIn(stats.UNVERIFIED_FALL, s.unresolved, name)
        # the deaths: only the visible rises count (5000 -> 4500 -> 4700 -> 4200 -> 4300: 200 + 100)
        self.assertEqual(feed(SEQS["deaths"], client="classic").exp_gained_range, (300, None))

    def test_reset_keeps_the_client_unless_given(self):
        tr = stats.ExpTracker(client="classic")
        tr.reset()
        self.assertEqual((tr.client, tr.server_data), ("classic", False))
        tr.reset("cosmic", keep=False)
        self.assertEqual((tr.client, tr.server_data), ("cosmic", True))
        tr.reset(None, keep=False)
        self.assertEqual((tr.client, tr.server_data), (None, True))

    def test_dashboard_session_names_the_client(self):
        d = DS.DashboardStats()
        d.start(0.0)
        self.assertEqual((d._tracker.client, d._tracker.server_data), (None, True))        # as before
        with self.assertLogs("msbot.dashboard_stats", "INFO") as logs:
            d.start(0.0, client="classic")
        self.assertFalse(d._tracker.server_data)
        self.assertIn("not verified for the classic client", logs.output[0])
        d.start(0.0, client="cosmic")
        self.assertTrue(d._tracker.server_data)
        d.reset()
        self.assertEqual(d._tracker.client, None)


class TestWzEnrichmentPerClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = GC.Catalog(GC.ROOT)
        cls.ids = [m for m in cls.cat.valid() if cls.cat.scale(m) is not None]

    def test_the_catalog_has_wz_data(self):
        self.assertGreater(len(self.ids), 100)

    def test_cosmic_and_unnamed_identical(self):
        for mid in self.ids[:40] + ["100040000", "104040000"]:
            for getter in ("scale", "ladders", "floor_flags", "field_limit", "x_extent", "enrichment"):
                f = getattr(self.cat, getter)
                self.assertEqual(f(mid, "cosmic"), f(mid), (mid, getter))

    def test_classic_gets_unknown(self):
        for mid in self.ids[:40] + ["100040000", "104040000"]:
            for getter in ("scale", "ladders", "floor_flags", "field_limit", "x_extent", "enrichment"):
                self.assertIsNone(getattr(self.cat, getter)(mid, "classic"), (mid, getter))


if __name__ == "__main__":
    unittest.main()
