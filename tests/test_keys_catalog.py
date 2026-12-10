"""Keyboard Mapping C-6 (2026-12-09): the owner's item catalog and its original icon pack in the product.

- tools/km_catalog_export.py: the mapping rules (provisional ids kept or retired, never reused; new entries appended),
  determinism and a no-change second run, byte-identical icons checked against the source pack, other clients' items
  carried over, versions bumped only on a change;
- character_keys.icon_art / load_icon_art: every bundled icon verified; a missing or broken pack, file or hash only
  leaves that icon out, never an error;
- the catalog and the pack carry their version and the client / data they were built from;
- the page's TypeScript sources name no catalog entry (owner requirement: the page renders what the push contains).

OFFLINE: temporary folders and the bundled files; the owner's km_catalog folder only when present (else skipped). No
window, no game, no input."""
import base64
import hashlib
import json
import re
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

from msbot import character_keys as CK
from msbot import release
from tools import km_catalog_export as X

KEYS = Path(release.resource_path("msbot/assets/keys"))
WEB_SRC = Path(release.SOURCE_ROOT) / "webui" / "src"
KM = Path("C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/km_catalog")          # the owner's catalog (lab files, optional)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def png(w, h, seed=0):
    """A small valid RGBA PNG (stdlib only)."""
    rows = b"".join(b"\x00" + bytes([seed % 256, y % 256, 7, 255]) * w for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (X.PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b""))


# (key, name, product kind, suggests, certain, job book, selectable)
ENTRIES = [
    ("function/52", "Attack", "function", "attack", True, None, True),
    ("function/53", "Jump", "function", None, True, None, True),
    ("function/14", "Shortcut", "function", None, True, None, True),
    ("function/30", None, "function", None, True, None, True),                    # no name: never offered
    ("consume/2000000", "Red Potion", "potion", "hp_potion", True, None, True),
    ("consume/2000002", "White Potion", "potion", "hp_potion", True, None, True),
    ("consume/2000016", "White Potion", "potion", "hp_potion", True, None, True),  # a shared name
    ("consume/2002000", "Dexterity Potion", "other", None, True, None, True),
    ("skill/4001003", "Dark Sight", "buff", None, True, "Thief Skills", True),      # a skill in the provisional list
    ("skill/4001334", "Double Stab", "skill", None, True, "Thief Skills", True),
    ("skill/4101004", "Haste", "buff", None, True, "Assassin Skills", True),
    ("skill/4201003", "Haste", "buff", None, True, "Bandit's Tricks", True),
    ("skill/4111002", "Shadow Partner", "buff", None, False, "Hermit", True),      # uncertain classification
    ("skill/4000000", "Nimble Body", "skill", None, True, "Thief Skills", False),   # not selectable (passive)
]
# the same picture as another entry (identical pixels in the game's data: White Potion's two ids, Assassin / Bandit Haste)
TWINS = {"consume/2000016": "consume/2000002", "skill/4201003": "skill/4101004", "skill/14111005": "skill/4121007"}
PREVIOUS = {"version": "items.3", "provisional": "PROVISIONAL", "items": [
    {"n": 1, "id": "attack", "name": "Attack", "kind": "function", "icon": "sword", "suggests": "attack",
     "clients": ["cosmic"], "retired": False},
    {"n": 2, "id": "npc_chat", "name": "NPC / Chat", "kind": "function", "icon": "chat", "suggests": None,
     "clients": ["cosmic"], "retired": False},
    {"n": 3, "id": "red_potion", "name": "Red Potion", "kind": "potion", "icon": "potion-red", "suggests": "hp_potion",
     "clients": ["cosmic"], "retired": False},
    {"n": 4, "id": "white_potion", "name": "White Potion", "kind": "potion", "icon": "potion-white",
     "suggests": "hp_potion", "clients": ["cosmic"], "retired": False},
    {"n": 5, "id": "double_stab", "name": "Double Stab", "kind": "skill", "icon": "skill-ice", "suggests": None,
     "clients": ["cosmic"], "retired": True},
    {"n": 6, "id": "dark_sight", "name": "Dark Sight", "kind": "skill", "icon": "skill-swirl", "suggests": None,
     "clients": ["cosmic"], "retired": False},
    {"n": 7, "id": "haste", "name": "Haste", "kind": "buff", "icon": "skill-flame", "suggests": None,
     "clients": ["cosmic"], "retired": False},
    {"n": 8, "id": "other_skill", "name": "Other skill", "kind": "skill", "icon": "zap", "suggests": None,
     "clients": ["cosmic"], "retired": False},
    {"n": 9, "id": "power_guard", "name": "Power Guard", "kind": "buff", "icon": "skill-shield", "suggests": None,
     "clients": ["classic"], "retired": False}]}


class _Source(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)
        self.write_source(ENTRIES)
        (self.d / "previous.json").write_text(json.dumps(PREVIOUS), "utf-8")

    def write_source(self, entries, client="cosmic (v83)"):
        es, icons = [], {}
        index = {e[0]: i for i, e in enumerate(entries)}
        for i, (key, name, kind, sug, certain, book, sel) in enumerate(entries):
            e = {"key": key, "icon_key": key, "name": name, "product_kind": kind, "suggests": sug, "selectable": sel,
                 "confidence": "certain" if certain else "uncertain"}
            if book:
                e["job"] = {"book": book}
            es.append(e)
            j = index.get(TWINS.get(key), i)
            data = png(10 + j % 5, 12, j)
            f = self.d / "pack" / "icons" / (key + ".png")
            f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(data)
            icons[key] = {"file": f"icons/{key}.png", "sha256": sha(data), "width": 10 + j % 5, "height": 12}
        (self.d / "catalog.json").write_text(json.dumps({"version": "km-catalog.1", "client": client, "generator": "t",
                                                         "entries": es}), "utf-8")
        (self.d / "pack" / "pack.json").write_text(json.dumps({
            "pack_version": "km-icons.1", "catalog_version": "km-catalog.1", "reader": {"package": "r", "commit": "c1"},
            "wz_versions": {"Skill.wz": 83}, "icons": icons}), "utf-8")

    def run_export(self, previous=True, client="cosmic"):
        a = SimpleNamespace(client=client, catalog=str(self.d / "catalog.json"), pack=str(self.d / "pack"),
                            previous=str(self.d / "previous.json") if previous else None,
                            out_catalog=str(self.d / "out" / "catalog.json"), out_icons=str(self.d / "out" / "icons"),
                            report=None)
        return X.export(a)

    def out(self):
        doc = json.loads((self.d / "out" / "catalog.json").read_text("utf-8"))
        return doc, {x["id"]: x for x in doc["items"]}

    def files(self):
        root = self.d / "out"
        return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class TestExporterRules(_Source):
    def test_provisional_ids_are_kept_or_retired_and_new_entries_appended(self):
        r = self.run_export()
        doc, by = self.out()
        self.assertEqual(CK.catalog_problems(doc), [])
        self.assertEqual(doc["version"], "items.4")
        self.assertEqual([x["n"] for x in doc["items"]], list(range(1, 19)))         # 9 kept + 9 new, no gap
        self.assertEqual({k: (v["n"], v["retired"], v.get("source")) for k, v in by.items() if v["n"] <= 9}, {
            "attack": (1, False, "function/52"),                     # exactly one "Attack" function
            "npc_chat": (2, True, None),                             # no entry with exactly that name
            "red_potion": (3, False, "consume/2000000"),
            "white_potion": (4, True, None),                         # two "White Potion": ambiguous
            "double_stab": (5, False, "skill/4001334"),              # was retired, now offered again
            "dark_sight": (6, True, None),                           # the source's Dark Sight is a buff: kind differs
            "haste": (7, True, None),                                # two "Haste" buffs: ambiguous
            "other_skill": (8, False, None),                         # a generic entry: kept, no art
            "power_guard": (9, False, None)})                        # another client's item: untouched
        self.assertEqual(by["power_guard"], PREVIOUS["items"][8])
        for i in ("npc_chat", "white_potion", "dark_sight", "haste"):          # a retired item keeps name, kind, glyph
            old = next(x for x in PREVIOUS["items"] if x["id"] == i)
            self.assertEqual({k: by[i][k] for k in ("name", "kind", "icon", "suggests")},
                             {k: old[k] for k in ("name", "kind", "icon", "suggests")})
            self.assertNotIn("art", by[i])
        self.assertEqual(by["attack"]["icon"], "sword")                          # a mapped item keeps its glyph
        new = [x for x in doc["items"] if x["n"] > 9]
        self.assertEqual([(x["n"], x["id"]) for x in new], list(enumerate([                 # (source, number) order
            "consume_2000002", "consume_2000016", "consume_2002000", "function_14", "function_53",
            "skill_4001003", "skill_4101004", "skill_4111002", "skill_4201003"], start=10)))
        self.assertTrue(all(x["id"] == x["source"].replace("/", "_") and x["art"] == "cosmic/" + x["source"]
                            and x["clients"] == ["cosmic"] for x in new))
        self.assertNotIn("function_30", by); self.assertNotIn("skill_4000000", by)       # nameless / not selectable
        self.assertEqual({e["key"] for e in r["excluded"]}, {"function/30", "skill/4000000"})
        self.assertEqual((by["skill_4111002"]["confirmed"], "confirmed" in by["skill_4101004"]), (False, False))
        self.assertEqual((by["skill_4101004"]["job"], by["skill_4201003"]["job"]), ("Assassin Skills", "Bandit's Tricks"))
        self.assertEqual((by["function_14"]["suggests"], by["function_14"]["icon"]), (None, "hand"))   # generic glyph
        self.assertEqual(by["consume_2002000"]["icon"], "flask")
        rows = {x["id"]: x["outcome"] for x in r["provisional_mapping"]}
        self.assertEqual(rows["double_stab"], "mapped (was retired)")
        self.assertIn("2 entries named 'Haste'", next(x for x in r["provisional_mapping"] if x["id"] == "haste")["reason"])
        # catalog cleanup (2026-12-10): one entry per label; the duplicates are retired aliases that keep their data
        self.assertEqual({i: (x["retired"], x.get("alias_of")) for i, x in by.items() if x.get("alias_of")}, {
            "consume_2000016": (True, "consume_2000002"), "skill_4201003": (True, "skill_4101004"),
            "white_potion": (True, "consume_2000002"), "haste": (True, "skill_4101004")})
        self.assertEqual((by["skill_4201003"]["source"], by["skill_4201003"]["art"]),
                         ("skill/4201003", "cosmic/skill/4201003"))
        self.assertEqual((by["consume_2000002"]["retired"], by["skill_4101004"]["retired"]), (False, False))
        self.assertNotIn("alias_of", by["dark_sight"])            # another kind: a notice, never another item
        self.assertEqual(r["aliases"], 4)
        self.assertEqual({(x["canonical"], tuple(x["aliases"])) for x in r["consolidated"]}, {
            ("consume_2000002", ("consume_2000016",)), ("skill_4101004", ("skill_4201003",)),
            ("consume_2000002", ("white_potion",)), ("skill_4101004", ("haste",))})

    def test_consolidation_merges_one_label_only(self):
        """Never merged: another name, kind or suggestion, a certain with an uncertain classification, another client's
        item (Classic stays separate and untouched), and one label without evidence that the items are the same (review
        MAJOR-1): a different picture and no Cygnus / Explorer counterpart."""
        prev = json.loads(json.dumps(PREVIOUS))
        prev["items"].append({"n": 10, "id": "red_potion_c", "name": "Red Potion", "kind": "potion", "icon": "potion-red",
                              "suggests": "hp_potion", "clients": ["classic"], "retired": False})
        (self.d / "previous.json").write_text(json.dumps(prev), "utf-8")
        self.write_source(ENTRIES + [
            ("consume/2022199", "Russellon's Potion", "potion", None, True, None, True),
            ("consume/2022225", "Russellon's Potion", "other", None, True, None, True),       # another kind
            ("consume/2022004", "Song Pyun", "potion", "hp_potion", True, None, True),
            ("consume/2022100", "Song Pyun", "potion", None, True, None, True),              # another suggestion
            ("skill/5111004", "Energy Drain", "skill", None, True, "Marauder", True),
            ("skill/15111001", "Energy Drain", "skill", None, False, "Thunder Breaker", True),  # certain vs uncertain
            ("consume/2000001", "Orange Potion", "potion", "hp_potion", True, None, True),
            ("consume/2000013", "Orange Potion for Beginners", "potion", "hp_potion", True, None, True),  # another name
            ("skill/4121007", "Triple Throw", "skill", None, True, "Night Lord", True),
            ("skill/14111005", "Triple  throw", "skill", None, True, "Night Walker", True),      # case / spaces only: ONE
            ("skill/4001344", "Lucky Seven", "skill", None, True, "Thief Skills", True),
            ("skill/14001004", "Lucky Seven", "skill", None, True, "Night Walker", True),     # counterpart: ONE
            ("skill/2221007", "Blizzard", "skill", None, True, "Arch Mage (I/L)", True),
            ("skill/3211003", "Blizzard", "skill", None, True, "Sniper", True),              # explorer 2 / 3: two
            ("skill/2111006", "Element Composition", "skill", None, True, "F/P", True),
            ("skill/2211006", "Element Composition", "skill", None, True, "I/L", True),      # explorer / explorer: two
            ("skill/12111006", "Element Composition", "skill", None, True, "Blaze Wizard", True),  # joins ONE, no chain
            ("skill/2321099", "Holy Test", "skill", None, True, "Bishop", True),
            ("skill/12111099", "Holy Test", "skill", None, True, "Blaze Wizard", True),     # Bishop is not mirrored: two
            ("skill/11101002", "Final Attack", "skill", None, True, "Dawn Warrior", True),
            ("skill/13101002", "Final Attack", "skill", None, True, "Wind Archer", True),    # cygnus 1 / 3: two
            ("consume/2020001", "Fried Chicken", "potion", None, True, None, True),
            ("consume/2022096", "Fried Chicken", "potion", None, True, None, True)])          # items, other picture: two
        r = self.run_export()
        doc, by = self.out()
        self.assertEqual(CK.catalog_problems(doc), [])
        for i in ("consume_2022199", "consume_2022225", "consume_2022004", "consume_2022100", "skill_5111004",
                  "skill_15111001", "consume_2000001", "consume_2000013", "red_potion", "skill_2221007", "skill_3211003",
                  "skill_2111006", "skill_2211006", "skill_11101002", "skill_13101002", "consume_2020001",
                  "consume_2022096", "skill_4001344", "skill_2321099", "skill_12111099"):
            self.assertEqual((by[i]["retired"], by[i].get("alias_of")), (False, None), i)
        self.assertEqual(by["red_potion_c"], prev["items"][9])                    # Classic: carried over untouched
        self.assertEqual((by["skill_14111005"]["alias_of"], by["skill_14111005"]["name"]), ("skill_4121007", "Triple  throw"))
        self.assertEqual(by["skill_14001004"]["alias_of"], "skill_4001344")
        self.assertEqual(by["skill_12111006"]["alias_of"], "skill_2111006")       # the first cluster it fits, never both
        self.assertEqual(r["aliases"], 7)               # the base entries' four + Triple Throw + Lucky Seven + Blaze Wizard
        apart = {x["name"]: x["kept_apart"] for x in r["kept_apart"]}
        self.assertEqual(apart, {"Blizzard": [["skill_2221007"], ["skill_3211003"]],
                                 "Element Composition": [["skill_2111006", "skill_12111006"], ["skill_2211006"]],
                                 "Final Attack": [["skill_11101002"], ["skill_13101002"]],
                                 "Fried Chicken": [["consume_2020001"], ["consume_2022096"]],
                                 "Holy Test": [["skill_2321099"], ["skill_12111099"]]})

    def test_icons_are_byte_identical_and_only_the_named_ones(self):
        self.run_export()
        doc, by = self.out()
        pack = json.loads((self.d / "out" / "icons" / "cosmic" / "pack.json").read_text("utf-8"))
        arts = {x["art"].split("/", 1)[1] for x in doc["items"] if x.get("art")}
        self.assertEqual(set(pack["icons"]), arts)
        names = {k for k in self.files() if k.endswith(".png")}
        self.assertEqual(names, {f"icons/cosmic/{k}.png" for k in arts})
        for k, rec in pack["icons"].items():
            got = (self.d / "out" / "icons" / "cosmic" / rec["file"]).read_bytes()
            self.assertEqual(got, (self.d / "pack" / "icons" / f"{k}.png").read_bytes(), k)
            self.assertEqual(sha(got), rec["sha256"])
        self.assertEqual((pack["version"], pack["client"], pack["built_from"]["game"], pack["built_from"]["reader"],
                          pack["built_from"]["source_pack"], pack["built_from"]["wz_versions"]),
                         ("icons.1", "cosmic", "cosmic (v83)", {"package": "r", "commit": "c1"}, "km-icons.1",
                          {"Skill.wz": 83}))
        self.assertEqual((doc["built_from"]["cosmic"]["game"], doc["built_from"]["cosmic"]["source_catalog"]),
                         ("cosmic (v83)", "km-catalog.1"))

    def test_a_second_run_is_identical_and_changes_nothing(self):
        self.run_export()
        first = self.files()
        r = self.run_export(previous=False)                                   # its own output is the previous one
        self.assertEqual(self.files(), first)
        self.assertEqual((r["catalog_changed"], r["catalog_version"], r["pack_version"]), (False, "items.4", "icons.1"))

    def test_a_removed_entry_is_retired_and_a_new_one_appended_never_reused(self):
        self.run_export()
        _, before = self.out()
        self.write_source([e for e in ENTRIES if e[0] != "function/14"] + [("skill/4121006", "Shadow Stars", "buff", None,
                                                                            True, "Night Lord", True)])
        self.run_export(previous=False)
        doc, by = self.out()
        self.assertEqual(doc["version"], "items.5")
        self.assertEqual((by["function_14"]["n"], by["function_14"]["retired"], by["function_14"]["name"]),
                         (before["function_14"]["n"], True, "Shortcut"))
        self.assertEqual(by["skill_4121006"]["n"], max(x["n"] for x in before.values()) + 1)
        self.assertTrue(all(by[i]["n"] == x["n"] for i, x in before.items()))     # every index kept
        self.assertNotIn("icons/cosmic/function/14.png", self.files())          # its PNG is no longer shipped
        pack = json.loads((self.d / "out" / "icons" / "cosmic" / "pack.json").read_text("utf-8"))
        self.assertEqual(pack["version"], "icons.2")

    def test_a_wrong_icon_or_client_is_refused_before_anything_is_written(self):
        f = self.d / "pack" / "icons" / "skill" / "4101004.png"
        f.write_bytes(f.read_bytes() + b"x")
        with self.assertRaisesRegex(X.ExportError, "SHA-256"):
            self.run_export()
        self.assertFalse((self.d / "out").exists())
        self.write_source(ENTRIES)
        with self.assertRaisesRegex(X.ExportError, "not 'classic'"):
            self.run_export(client="classic")
        prev = json.loads((self.d / "previous.json").read_text("utf-8"))
        prev["items"].append(dict(PREVIOUS["items"][8], n=10, id="skill_4101004"))     # a colliding id
        (self.d / "previous.json").write_text(json.dumps(prev), "utf-8")
        with self.assertRaisesRegex(X.ExportError, "collides"):
            self.run_export()


class TestBundledCatalogAndPack(unittest.TestCase):
    def test_versions_and_provenance(self):
        doc = json.loads((KEYS / "catalog.json").read_text("utf-8"))
        b = doc["built_from"]["cosmic"]
        self.assertEqual((doc["version"], b["game"], b["source_catalog"], b["pack"]),
                         ("items.5", "cosmic (v83)", "km-catalog.1", "icons/cosmic"))
        self.assertEqual(set(b["wz_versions"].values()), {83})
        pack = json.loads((KEYS / "icons" / "cosmic" / "pack.json").read_text("utf-8"))
        self.assertEqual((pack["version"], pack["client"], pack["built_from"]["game"], pack["built_from"]["source_pack"]),
                         ("icons.1", "cosmic", "cosmic (v83)", "km-icons.1"))
        self.assertRegex(pack["built_from"]["reader"]["commit"], r"^[0-9a-f]{40}$")

    def test_every_offered_icon_is_verified_and_nothing_else_ships(self):
        cat, art = CK.catalog(), CK.icon_art()
        named = {x.art for x in cat.items if x.art}
        self.assertEqual(set(art), named)
        self.assertEqual(len(named), 871)
        pdir = KEYS / "icons" / "cosmic"
        pack = json.loads((pdir / "pack.json").read_text("utf-8"))
        self.assertEqual({str(p.relative_to(pdir)).replace("\\", "/") for p in pdir.rglob("*.png")},
                         {r["file"] for r in pack["icons"].values()})
        self.assertEqual({p.name for p in (KEYS / "icons").iterdir()}, {"cosmic"})
        for key, url in art.items():
            self.assertTrue(url.startswith(CK.DATA_URL), key)
            data = base64.b64decode(url[len(CK.DATA_URL):], validate=True)
            rec = pack["icons"][key.split("/", 1)[1]]
            self.assertEqual(sha(data), rec["sha256"], key)
            self.assertEqual(data, (pdir / rec["file"]).read_bytes())


class TestIconLoaderFailsSoft(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)

    def pack(self, name, icons):
        (self.d / name).mkdir(parents=True, exist_ok=True)
        table = {}
        for key, data, rec in icons:
            f = self.d / name / f"{key}.png"
            f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(data)
            table[key] = dict({"file": f"{key}.png", "sha256": sha(data), "width": 4, "height": 3}, **rec)
        (self.d / name / "pack.json").write_text(json.dumps({"version": "icons.1", "client": name, "icons": table}))
        return table

    def test_no_folder_no_pack(self):
        self.assertEqual(CK.load_icon_art(self.d / "missing"), {})
        self.assertEqual(CK.load_icon_art(self.d), {})
        (self.d / "cosmic").mkdir()
        with self.assertLogs("msbot.character_keys", "WARNING"):
            self.assertEqual(CK.load_icon_art(self.d), {})                    # a folder without pack.json
        (self.d / "cosmic" / "pack.json").write_bytes(b"{broken")
        with self.assertLogs("msbot.character_keys", "WARNING"):
            self.assertEqual(CK.load_icon_art(self.d), {})

    def test_each_bad_icon_is_left_out_alone(self):
        good, other = png(4, 3, 1), png(4, 3, 2)
        self.pack("cosmic", [("skill/1", good, {}), ("skill/2", good, {"sha256": sha(other)}),     # wrong hash
                             ("skill/3", good, {"width": 5}), ("skill/4", good, {"file": "../x.png"}),
                             ("skill/5", b"not a png", {}), ("skill/6", good, {})])
        (self.d / "cosmic" / "skill" / "6.png").unlink()                       # a missing file
        big = png(4, 3, 3) + b"\0" * CK.MAX_ICON_BYTES
        self.pack("classic", [("skill/1", big, {})])                            # too large
        with self.assertLogs("msbot.character_keys", "WARNING"):
            got = CK.load_icon_art(self.d)
        self.assertEqual(list(got), ["cosmic/skill/1"])
        self.assertEqual(base64.b64decode(got["cosmic/skill/1"][len(CK.DATA_URL):]), good)

    def test_a_second_pack_is_data_only(self):
        """A future pack (another client's) is a folder of data: the loader needs no change to read it."""
        self.pack("cosmic", [("skill/1", png(4, 3, 1), {})])
        self.pack("classic", [("skill/1", png(4, 3, 2), {})])
        self.assertEqual(sorted(CK.load_icon_art(self.d)), ["classic/skill/1", "cosmic/skill/1"])


class TestPageSourcesNameNoEntry(unittest.TestCase):
    """Owner requirement (C-6): the page renders whatever the catalog push contains - no catalog id, source key or
    art key of the pack, and no name of an entry the owner's catalog added, in the page's TypeScript. The provisional
    list's own names (n 1-20: the page's earlier stand-in, which predates C-6 and lives on in preview/mockCatalog.ts,
    never part of the app) are pre-existing and excluded from the NAME check only, as is the preview folder."""

    def test_no_catalog_id_or_name_in_the_web_sources(self):
        if not WEB_SRC.is_dir():
            self.skipTest("no webui sources in this checkout")
        text = {p: p.read_text("utf-8") for p in sorted(WEB_SRC.rglob("*")) if p.suffix in (".ts", ".tsx")}
        self.assertTrue(text)
        pattern = re.compile(r"\b(?:skill|consume|function)[/_][0-9]+\b")
        self.assertEqual([(str(p), m) for p, t in text.items() for m in pattern.findall(t)], [])
        cat = CK.catalog()
        keys = {s for x in cat.items for s in (x.source, x.art) if s} | {x.id for x in cat.items if x.source and x.n > 20}
        self.assertEqual([(str(p), k) for p, t in text.items() for k in keys if k in t], [])
        names = {x.name for x in cat.items if x.n > 20} - {x.name for x in cat.items if x.n <= 20}
        quoted = re.compile(r"[\"'`]([^\"'`\n]{2,64})[\"'`]")
        hits = [(str(p), q) for p, t in text.items() if "preview" not in p.relative_to(WEB_SRC).parts
                for q in quoted.findall(t) if q in names]
        self.assertEqual(hits, [])


@unittest.skipUnless((KM / "catalog" / "catalog.json").exists() and (KM / "icon_pack" / "pack.json").exists(),
                     "the owner's km_catalog folder is not on this machine")
class TestRealExportIsReproducible(unittest.TestCase):
    def test_the_bundled_files_are_exactly_the_exporters_output(self):
        """The exporter's plan over the owner's files, with the bundled catalog as the previous one: no change, and
        byte for byte the bundled catalog, pack.json and PNGs (read only; nothing is written)."""
        a = SimpleNamespace(client="cosmic", catalog=str(KM / "catalog" / "catalog.json"), pack=str(KM / "icon_pack"),
                            previous=None, out_catalog=str(KEYS / "catalog.json"), out_icons=str(KEYS / "icons"),
                            report=None)
        lf = lambda b: b.replace(b"\r\n", b"\n")
        cat_bytes, pack_bytes, pdir, icons, r = X.plan(a)
        self.assertFalse(r["catalog_changed"])
        self.assertEqual(lf(cat_bytes), lf((KEYS / "catalog.json").read_bytes()))
        self.assertEqual(lf(pack_bytes), lf((pdir / "pack.json").read_bytes()))
        shipped = {str(f.relative_to(pdir)).replace("\\", "/") for f in pdir.rglob("*.png")}
        self.assertEqual(shipped, {name for _, name in icons.values()})
        for key, (data, name) in icons.items():
            self.assertEqual(data, (pdir / name).read_bytes(), key)
        self.assertEqual((r["offered"], r["with_art"], r["unconfirmed"], r["retired"]), (742, 739, 62, 141))


if __name__ == "__main__":
    unittest.main()
