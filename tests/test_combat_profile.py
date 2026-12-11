"""0.1.6 Combat & Job Support, package C1 (M6.1): the combat profile resource (msbot/assets/combat/combat.cosmic.1.json)
and its loader / validator msbot.combat_profile (proposal revision 3, table R3.2).

- the bundled file loads and carries exactly the R3.2 values with their source labels (an estimate is never labelled
  measured; per-level game data only where the project has it, the rest a named GAP, never interpolated);
- the basic attack's values are the bot's built-in ones (FarmConfig / ExecConfig defaults), in the file and in the
  generic fallback;
- every entry a key can carry is a live, canonical item catalog id of the right kind; the passive is not in the product
  catalog (passives are never on a key) and uses the same id scheme;
- the schema accepts the other jobs' entries (a Bowman projectile skill with its passive, a Mage magic skill, a buff,
  a utility) without any change;
- a missing, damaged or unknown-format file, or one that breaks a rule (a number without its source among them), gives
  the generic profile plus a note and never raises;
- the file is in the release bundle. Offline; nothing presses a key."""
import json
import math
import unittest
from pathlib import Path

from msbot import character_keys as CK
from msbot import combat_profile as P
from msbot import release
from msbot.farm.config import FarmConfig
from msbot.smart_patrol.executor import ExecConfig
from release_build import bundle_manifest as BM

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "msbot/assets/combat/combat.cosmic.1.json"
LUCKY7, KEEN = "skill_4001344", "skill_4000001"


def raw():
    return json.loads(FILE.read_text(encoding="utf-8"))


def labelled_numbers(x, path=""):
    """Every number of a document: (path, the dict that holds it as "value" or a qualifier, or None = a bare number)."""
    if isinstance(x, dict):
        for k, v in x.items():
            if not isinstance(v, bool) and isinstance(v, (int, float)):
                yield f"{path}.{k}", (x if k in ("value", "passive_level", "level") and "source" in x else None)
            else:
                yield from labelled_numbers(v, f"{path}.{k}")
    elif isinstance(x, list):
        for n, v in enumerate(x):
            yield from labelled_numbers(v, f"{path}[{n}]")


def number(v, kind, origin="a design example", **kw):
    return {"value": v, "source": f"{kind}: {origin}", **kw}


class TestBundledProfile(unittest.TestCase):
    def setUp(self):
        P.profile.cache_clear(); self.addCleanup(P.profile.cache_clear)
        self.p = P.profile()

    def test_it_loads_as_itself(self):
        self.assertEqual((self.p.version, self.p.note, self.p.generic), ("combat.cosmic.1", None, False))
        self.assertEqual(P.problems(raw()), [])
        self.assertEqual(raw()["catalog"], CK.catalog().version)              # written for the bundled item catalog
        self.assertEqual(self.p.attack_skills(), [LUCKY7])
        self.assertEqual(set(self.p.entries), {P.BASIC, LUCKY7, KEEN})        # no Bowman / Mage / buff entry yet

    def test_every_number_carries_a_source_label(self):
        found = list(labelled_numbers(raw()["entries"]))           # ("format" is the file's schema number)
        self.assertGreater(len(found), 15)
        self.assertEqual([p for p, holder in found if holder is None], [])
        for p, holder in found:
            kind, origin = P.split_source(holder["source"])                 # "<kind>: <where it comes from>"
            self.assertIn(kind, P.SOURCES, p)
            want = {"data": "game skill data", "measured": "lab recording, one character",
                    "built-in": "the bot's built-in basic attack"}.get(kind)
            if want:                                                        # generic words (the details: the documents)
                self.assertEqual(origin, want, p)
            else:
                self.assertRegex(origin, r"^(derived from|a measured)", p)
        self.assertEqual(set(raw()["sources"]), set(P.SOURCES))
        for bare in P.SOURCES:                                              # a bare kind names no source
            self.assertIsNone(P.split_source(bare)); self.assertIsNone(P.split_source(bare + ": "))

    def test_the_r3_2_values_and_labels(self):
        L, K = self.p.entry(LUCKY7), self.p.entry(KEEN)
        self.assertEqual((L["name"], L["category"], L["kind"], L["passive"]), ("Lucky Seven", "attack_skill", "projectile", KEEN))
        r = P.value(L, "range_px")
        self.assertEqual((r.value, r.source, r.note), (90, "estimate", L["range_px"]["note"]))      # ESTIMATE
        self.assertTrue(r.estimate)
        self.assertEqual(r.label, L["range_px"]["source"])
        self.assertEqual(r.origin, "derived from a measured lower bound and game data")
        self.assertEqual((P.value(L, "band_px").value, P.value(L, "band_px").source), (40, "built-in"))
        iv = P.value(L, "interval_s")
        self.assertEqual((iv.value, iv.source, iv.provisional), (0.85, "estimate", True))   # 0.80-0.83 + margin
        o = L["observed"]
        self.assertEqual((o["cycle_min_s"]["value"], o["cycle_max_s"]["value"]), (0.8, 0.83))
        self.assertEqual({P.split_source(o[k]["source"])[0] for k in o}, {"measured"})
        self.assertEqual((o["hit_px"]["value"], o["hit_px"]["bound"], o["hit_px"]["passive_level"]), (290, "lower", 8))
        self.assertEqual((o["flight_px"]["value"], o["flight_px"]["bound"]), (350, "lower"))
        self.assertEqual((o["mp_per_throw"]["value"], o["mp_per_throw"]["level"]), (16, 20))
        L7 = "game skill data"
        self.assertEqual(self.p.max_level(LUCKY7), 20); self.assertEqual(L["max_level"]["source"], "data: " + L7)
        self.assertEqual(P.per_level(L, "mp_cost", 1), P.Value(8, "data", origin=L7))
        self.assertEqual(P.per_level(L, "mp_cost", 20), P.Value(16, "data", origin=L7))
        self.assertEqual(P.per_level(L, "mp_cost", 20).label, "data: " + L7)
        self.assertEqual(P.value(L, "range_px").value + P.per_level(K, "range_bonus_px", 8).value,
                         o["hit_px"]["value"])                                 # 90 = 290 - 200: the estimate's derivation
        self.assertEqual((K["category"], K["kind"], self.p.max_level(KEEN)), ("passive", None, 8))
        KE = "game skill data"
        self.assertEqual(P.per_level(K, "range_bonus_px", 1), P.Value(25, "data", origin=KE))
        self.assertEqual(P.per_level(K, "range_bonus_px", 8), P.Value(200, "data", origin=KE))
        self.assertEqual(K["max_level"]["source"], "data: " + KE)

    def test_no_internal_path_document_or_lab_file_name_in_the_shipped_resource(self):
        """m7: the bundled file says where a number comes from in plain words; the detailed provenance (documents,
        recordings, lab files) stays in the project's documents, never in the bundle or the page."""
        text = FILE.read_text(encoding="utf-8")
        for bad in ("/", "\\", ".md", ".py", ".img", ".wz", "Skill", "poc_out", "MAPLE_BOT", "COMBAT_", "owner", "Owner",
                    "msbot", "FarmConfig", "ExecConfig", "E1", "E3", "server", "C:"):
            self.assertNotIn(bad, text, bad)
        self.assertNotIn("/", json.dumps(P.GENERIC)); self.assertNotIn("Config", json.dumps(P.GENERIC))

    def test_the_levels_the_data_lacks_are_a_named_gap_never_interpolated(self):
        L, K = self.p.entry(LUCKY7), self.p.entry(KEEN)
        for lv in range(2, 20):
            self.assertIsNone(P.per_level(L, "mp_cost", lv), lv)
        for lv in range(2, 8):
            self.assertIsNone(P.per_level(K, "range_bonus_px", lv), lv)
        self.assertIn("levels 2-19", P.gap(L, "mp_cost")); self.assertIn("levels 2-7", P.gap(K, "range_bonus_px"))
        for bad in (0, 9, None, "8", 8.0):
            self.assertIsNone(P.per_level(K, "range_bonus_px", bad), bad)

    def test_the_basic_attack_is_the_bots_built_in_one(self):
        fc, ec = FarmConfig(), ExecConfig()
        for prof in (self.p, P.generic()):
            a = prof.entry(P.BASIC)
            self.assertEqual((a["category"], a["kind"]), ("basic_attack", None))
            got = {f: (P.value(a, f).value, P.value(a, f).source) for f in P.NEEDED}
            self.assertEqual(got, {"range_px": (fc.attack_range_px, "built-in"), "band_px": (fc.attack_dy_px, "built-in"),
                                   "interval_s": (ec.attack_interval_s, "built-in")})
            self.assertEqual(ec.attack_interval_s, fc.attack_interval_s)

    def test_the_entries_a_key_can_carry_are_live_canonical_catalog_ids(self):
        cat = CK.catalog()
        for i, e in self.p.entries.items():
            if e["category"] == "passive":
                self.assertIsNone(cat.by_id.get(i), i)                 # passives are never on a key (not selectable)
                self.assertRegex(i, r"^skill_[0-9]+$")
                continue
            x = cat.by_id[i]
            self.assertIs(cat.canonical(i), x, i)
            self.assertFalse(x.retired, i)
            self.assertEqual(x.name, e["name"], i)
            self.assertEqual(x.kind, "function" if e["category"] == "basic_attack" else "skill", i)
        self.assertIs(cat.canonical("lucky_seven"), cat.by_id[LUCKY7])          # the alias resolves to the entry

    def test_the_file_is_in_the_release_bundle(self):
        self.assertEqual(release.resource_path(P.RESOURCE, frozen=False), FILE)
        assets = next(e for e in BM.ENTRIES if e.dest == "msbot/assets")
        self.assertEqual(sorted(k for k in BM.entry_files(assets) if k.startswith("msbot/assets/combat/")),
                         ["msbot/assets/combat/combat.cosmic.1.json"])
        self.assertEqual(sorted(p.name for p in FILE.parent.iterdir()), ["combat.cosmic.1.json"])


class TestSchema(unittest.TestCase):
    def doc(self, **entries):
        d = raw(); d["entries"].update(entries)
        return d

    def test_the_other_jobs_fit_without_a_change(self):
        """Design only (no entry ships): a Bowman projectile skill with its passive range bonus, a Mage magic skill, a
        warrior's melee skill, a buff and a utility."""
        d = self.doc(
            skill_3001005={"name": "Double Shot", "category": "attack_skill", "kind": "projectile",
                           "range_px": number(150, "estimate"), "band_px": number(40, "built-in"),
                           "interval_s": number(0.9, "estimate", provisional=True), "passive": "skill_3000002"},
            skill_3000002={"name": "The Eye of Amazon", "category": "passive", "kind": None, "max_level": number(8, "data"),
                           "range_bonus_px": {"per_level": {"1": number(15, "data"), "8": number(120, "data")}}},
            skill_2001005={"name": "Magic Claw", "category": "attack_skill", "kind": "magic",
                           "range_px": number(200, "measured", bound="lower"), "band_px": number(40, "built-in"),
                           "interval_s": number(0.8, "measured"), "mp_cost": {"per_level": {"1": number(10, "data")}},
                           "max_level": number(20, "data")},
            skill_1001004={"name": "Power Strike", "category": "attack_skill", "kind": "melee",
                           "range_px": number(80, "estimate"), "band_px": number(40, "built-in"),
                           "interval_s": number(0.7, "estimate")},
            skill_4101004={"name": "Haste", "category": "buff", "kind": None, "duration_s": number(200, "data")},
            skill_4001003={"name": "Dark Sight", "category": "utility", "kind": None})
        self.assertEqual(P.problems(d), [])
        prof = P.from_bytes(json.dumps(d).encode())
        self.assertIsNone(prof.note)
        self.assertEqual(prof.attack_skills(), [LUCKY7, "skill_3001005", "skill_2001005", "skill_1001004"])
        self.assertEqual(prof.passive_of("skill_3001005")[0], "skill_3000002")

    def test_rule_breaks_give_the_generic_profile_and_a_note(self):
        L = raw()["entries"][LUCKY7]
        cases = {
            "bare number": dict(L, range_px=90),
            "no source": dict(L, range_px={"value": 90}),
            "unknown source": dict(L, range_px=number(90, "guess")),
            "a bare kind": dict(L, range_px={"value": 90, "source": "estimate"}),
            "a bare data label": dict(L, max_level={"value": 20, "source": "data"}),
            "an empty origin": dict(L, range_px={"value": 90, "source": "estimate: "}),
            "no space": dict(L, range_px={"value": 90, "source": "estimate:x"}),
            "a source that is not text": dict(L, range_px={"value": 90, "source": 3}),
            "unknown field in a number": dict(L, range_px=dict(number(90, "estimate"), sorce="data")),
            "negative": dict(L, range_px=number(-1, "estimate")),
            "nan": dict(L, range_px=number(math.nan, "estimate")),
            "zero interval": dict(L, interval_s=number(0, "estimate")),
            "no kind": dict(L, kind=None),
            "unknown kind": dict(L, kind="laser"),
            "unknown category": dict(L, category="ultimate"),
            "missing range": {k: v for k, v in L.items() if k != "range_px"},
            "passive not passive": dict(L, passive=P.BASIC),
            "passive unknown": dict(L, passive="skill_9"),
            "level beyond max": dict(L, mp_cost={"per_level": {"21": number(17, "data")}}),
            "level without max": {**{k: v for k, v in L.items() if k != "max_level"}},
            "bonus on a skill": dict(L, range_bonus_px={"per_level": {"1": number(1, "data")}}),
            "no name": dict(L, name=""),
        }
        for name, entry in cases.items():
            with self.subTest(name), self.assertLogs("msbot.combat", "WARNING"):
                prof = P.from_bytes(json.dumps(self.doc(**{LUCKY7: entry}), allow_nan=True).encode())
                self.assertTrue(prof.generic); self.assertEqual(prof.attack_skills(), [])
                self.assertEqual(prof.note, P.NOTE.format(why="the file breaks its rules"))
        for name, d in {"second basic": self.doc(skill_1={"name": "x", "category": "basic_attack", "kind": None,
                                                           "range_px": number(1, "data"), "band_px": number(1, "data"),
                                                           "interval_s": number(1, "data")}),
                        "bad id": self.doc(**{"Lucky7": L}), "version": dict(raw(), version="cosmic"),
                        "no sources": dict(raw(), sources={}),
                        "no basic": dict(raw(), entries={LUCKY7: {k: v for k, v in L.items() if k != "passive"}})}.items():
            with self.subTest(name), self.assertLogs("msbot.combat", "WARNING"):
                self.assertTrue(P.from_bytes(json.dumps(d).encode()).generic)

    def test_missing_damaged_or_unknown_format_never_raises(self):
        G = P.generic()
        for data, why in ((None, "the file is missing"), (b"\xff\xfe", "the file is damaged"),
                          (b"{not json", "the file is damaged"), (b"[" * 100000, "the file is damaged"),
                          (json.dumps(dict(raw(), format=2)).encode(), "its format 2 is not known to this version"),
                          (json.dumps(dict(raw(), format="1")).encode(), "its format '1' is not known to this version")):
            prof = P.from_bytes(data)
            self.assertEqual((prof.version, prof.entries, prof.note), (G.version, G.entries, P.NOTE.format(why=why)))
        with self.assertLogs("msbot.combat", "WARNING"):
            self.assertTrue(P.from_bytes(b"[]").generic)
        self.assertEqual(P.load(FILE.parent / "nope.json").note, P.NOTE.format(why="the file is missing"))
        with self.assertLogs("msbot.combat", "WARNING"):
            self.assertEqual(P.load(FILE.parent).note, P.NOTE.format(why="the file cannot be read"))   # a folder


if __name__ == "__main__":
    unittest.main()
