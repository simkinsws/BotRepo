"""The combat profile (0.1.6 Combat & Job Support, package C1 = M6.1; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3, table R3.2).

What the bot knows about the basic attack and the combat skills of one game client: a versioned, replaceable resource
per client, like the item catalog (msbot/assets/combat/combat.<client>.<n>.json; today combat.cosmic.1.json).
Configuration only: nothing here presses a key, and no run reads it in C1.

The file (format 1):
  {"format": 1, "version": "combat.<client>.<n>", "client", "catalog" (the item catalog version it was written for),
   "about", "sources" {kind: what it means}, "entries" {id: entry}}
  An entry is keyed by the item catalog's CANONICAL id (character_keys.catalog; an alias is resolved by the caller with
  Catalog.canonical, as Keyboard Mapping does). A passive skill is never on a key, so it is not in the product catalog:
  its id follows the same skill_<id> scheme (tools/km_catalog_export.py).
  entry = {"name", "category": basic_attack | attack_skill | buff | passive | utility,
           "kind": projectile | magic | melee | null (required for an attack skill),
           "range_px", "band_px", "interval_s" (basic_attack and attack_skill: required),
           "max_level", "passive" (the id of a passive entry that adds range), "mp_cost" / "range_bonus_px" (per-level
           tables), "observed" {name: number}, other fields: labelled numbers only}
  EVERY number is labelled: {"value": n, "source": "<kind>: <where it comes from>", "note"?, "bound"?: lower | upper,
  "provisional"?: bool, "passive_level"? / "level"?: the level it was measured at}. The kind is data | measured |
  estimate | built-in; the text after it says where the number comes from, in plain words a customer may read (e.g.
  "data: game skill data", "measured: lab recording, one character"): no paths, document or file names - the detailed
  provenance stays in the project's documents. A bare kind ("data") breaks the rules. An estimate is never shown or
  logged as measured.
  A per-level table: {"per_level": {"<level>": number, ...}, "gap"?: what is missing}. Levels are 1..max_level; a level
  without a value is a GAP, never interpolated (passive_bonus returns None for it).

Fail-soft: a missing, unreadable or corrupt file, an unknown format or a file that breaks a rule gives the GENERIC
profile (the basic attack only, with the bot's built-in values) plus a note; it never raises and never blocks Start."""
import functools
import json
import logging
import math
import re
from dataclasses import dataclass

from . import release

log = logging.getLogger("msbot.combat")

FORMAT = 1
RESOURCE = "msbot/assets/combat/combat.cosmic.1.json"
VERSION_RULE = re.compile(r"combat\.[a-z][a-z0-9_]{0,23}\.[0-9]+")
ID_RULE = re.compile(r"[a-z][a-z0-9_]{0,23}")              # character_keys.ID_RULE (the catalog's id rule)
CATEGORIES = ("basic_attack", "attack_skill", "buff", "passive", "utility")
KINDS = ("projectile", "magic", "melee")
SOURCES = ("data", "measured", "estimate", "built-in")   # the kinds; a label is "<kind>: <where it comes from>"
SOURCE_RULE = re.compile(r"(data|measured|estimate|built-in): (\S.{0,299})", re.S)
BOUNDS = ("lower", "upper")
BASIC = "attack"                                          # the catalog's function Attack: the basic attack's entry
ATTACKS = ("basic_attack", "attack_skill")
NEEDED = ("range_px", "band_px", "interval_s")            # what an attack entry must carry
TABLES = ("mp_cost", "range_bonus_px")
# Optional labelled numbers checked only where they are used (soft_value: a bad one is None + a note there), never by
# problems(): a bad optional value must not turn the whole profile generic (the skill would be off). 0.1.6:
# close_strike_px (screen px, like range_px): an OWNER-REPORTED mechanic (2026-12-12) with an UNMEASURED distance, a
# placeholder, never a verified game mechanic - with a monster this close the skill's key may give a close-range strike
# that uses no MP (smart_patrol/skill.py's MP check does not count such a use).
SOFT = ("close_strike_px",)
NUMBER_KEYS = {"value", "source", "note", "bound", "provisional", "passive_level", "level"}
GENERIC_VERSION = "combat.generic.0"
BUILT_IN = "built-in: the bot's built-in basic attack"
# The bot's built-in basic attack (FarmConfig.attack_range_px / attack_dy_px, ExecConfig.attack_interval_s; a test
# pins them): the generic profile when the file cannot be used.
GENERIC = {"format": FORMAT, "version": GENERIC_VERSION, "client": None, "catalog": None,
           "about": "the bot's built-in basic attack", "sources": {},
           "entries": {BASIC: {"name": "Attack", "category": "basic_attack", "kind": None,
                               "range_px": {"value": 70, "source": BUILT_IN},
                               "band_px": {"value": 40, "source": BUILT_IN},
                               "interval_s": {"value": 0.6, "source": BUILT_IN}}}}
NOTE = "The bot's combat data could not be used ({why}): only the basic attack is known."


@dataclass(frozen=True)
class Value:
    """One labelled number: `source` is its kind (data / measured / estimate / built-in), `origin` where it comes from;
    `label` is the file's whole label."""
    value: float
    source: str
    note: str = ""
    bound: str = ""
    provisional: bool = False
    origin: str = ""

    @property
    def estimate(self):
        return self.source == "estimate"

    @property
    def label(self):
        return f"{self.source}: {self.origin}" if self.origin else self.source


def split_source(label):
    """(kind, origin) of a label "<kind>: <origin>", or None when it is not one."""
    m = SOURCE_RULE.fullmatch(label) if isinstance(label, str) else None
    return (m.group(1), m.group(2)) if m else None


def _value(x):
    kind, origin = split_source(x["source"])
    return Value(x["value"], kind, x.get("note", ""), x.get("bound", ""), bool(x.get("provisional", False)), origin)


@dataclass(frozen=True)
class Profile:
    version: str
    entries: dict           # id -> entry (as in the file); never changed after the load
    note: str = None        # why the generic profile is in use (None: the file's own)

    @property
    def generic(self):
        return self.version == GENERIC_VERSION

    def entry(self, i):
        return self.entries.get(i) if isinstance(i, str) else None

    def attack_skills(self):
        """The ids of the attack skills, in file order."""
        return [i for i, e in self.entries.items() if e["category"] == "attack_skill"]

    def passive_of(self, i):
        """(passive id, its entry) of an entry that names one, or (None, None)."""
        e = self.entry(i)
        p = e.get("passive") if e else None
        return (p, self.entries[p]) if p else (None, None)

    def max_level(self, i):
        e = self.entry(i)
        return int(e["max_level"]["value"]) if e and "max_level" in e else None


def value(entry, field):
    """The Value of a labelled number of `entry`, or None."""
    x = entry.get(field) if isinstance(entry, dict) else None
    if not isinstance(x, dict) or "value" not in x:
        return None
    return _value(x)


def soft_value(entry, field, positive=True):
    """(Value or None, why) of an OPTIONAL labelled number (SOFT): (None, None) when the entry lacks it; (None, the
    problems) when it breaks the number rule (a positive number with a '<kind>: <where>' source); never raises."""
    x = entry.get(field) if isinstance(entry, dict) else None
    if x is None:
        return None, None
    try:
        bad = _number_problems(field, x, positive=positive)
        return (None, "; ".join(bad)) if bad else (_value(x), None)
    except Exception as e:                                 # a check that cannot run: not used, never raised
        return None, f"{field}: the check failed ({type(e).__name__})"


def per_level(entry, field, level):
    """The Value of `level` in a per-level table of `entry`, or None (no table, or a GAP: never interpolated)."""
    t = entry.get(field) if isinstance(entry, dict) else None
    if not isinstance(t, dict) or type(level) is not int:
        return None
    x = t["per_level"].get(str(level))
    return None if x is None else _value(x)


def gap(entry, field):
    """The per-level table's own note on the levels it lacks, or ""."""
    t = entry.get(field) if isinstance(entry, dict) else None
    return t.get("gap", "") if isinstance(t, dict) else ""


# ------------------------------------------------------------------------------------------ the rules
def _is_num(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def _number_problems(where, x, positive=False, whole=False):
    if not isinstance(x, dict):
        return [f"{where}: not a labelled number"]
    out = []
    v = x.get("value")
    if not _is_num(v) or v < 0 or (positive and v <= 0) or (whole and v != int(v)):
        out.append(f"{where}: value {v!r} is not a{' positive' if positive else ''}{' whole' if whole else ''} number")
    if split_source(x.get("source")) is None:
        out.append(f"{where}: source {x.get('source')!r} is not '<kind>: <where it comes from>' with a kind of {SOURCES}")
    if "note" in x and not isinstance(x["note"], str):
        out.append(f"{where}: note must be a text")
    if "bound" in x and x["bound"] not in BOUNDS:
        out.append(f"{where}: bound {x['bound']!r} is not one of {BOUNDS}")
    if "provisional" in x and not isinstance(x["provisional"], bool):
        out.append(f"{where}: provisional must be true or false")
    for k in ("passive_level", "level"):
        if k in x and (type(x[k]) is not int or x[k] < 0):
            out.append(f"{where}: {k} must be a whole number >= 0")
    extra = sorted(set(x) - NUMBER_KEYS)
    if extra:
        out.append(f"{where}: unknown fields {extra}")
    return out


def _table_problems(where, t, top):
    if not isinstance(t, dict) or not isinstance(t.get("per_level"), dict) or not t["per_level"]:
        return [f"{where}: not a per-level table"]
    out = []
    if set(t) - {"per_level", "gap"}:
        out.append(f"{where}: unknown fields {sorted(set(t) - {'per_level', 'gap'})}")
    if "gap" in t and not isinstance(t["gap"], str):
        out.append(f"{where}: gap must be a text")
    for k, x in t["per_level"].items():
        if not re.fullmatch(r"[1-9][0-9]{0,2}", k) or top is None or int(k) > top:
            out.append(f"{where}: level {k!r} is not 1..max_level")
        out += _number_problems(f"{where} level {k}", x)
    return out


def _entry_problems(i, e):
    if not isinstance(e, dict):
        return [f"entry {i!r} is not an object"]
    out = []
    if not isinstance(e.get("name"), str) or not e["name"].strip():
        out.append(f"entry {i!r}: no name")
    cat = e.get("category")
    if cat not in CATEGORIES:
        out.append(f"entry {i!r}: unknown category {cat!r}")
    if "kind" not in e or (e["kind"] is not None and e["kind"] not in KINDS):
        out.append(f"entry {i!r}: kind must be one of {KINDS} or null")
    if cat == "attack_skill" and e.get("kind") not in KINDS:
        out.append(f"entry {i!r}: an attack skill needs a kind")
    if cat in ATTACKS:
        for f in NEEDED:
            if f not in e:
                out.append(f"entry {i!r}: an attack needs {f}")
    top = None
    if "max_level" in e:
        out += _number_problems(f"entry {i!r} max_level", e["max_level"], positive=True, whole=True)
        if isinstance(e["max_level"], dict) and _is_num(e["max_level"].get("value")):
            top = int(e["max_level"]["value"])
    for f in TABLES:
        if f in e:
            out += _table_problems(f"entry {i!r} {f}", e[f], top)
    if "range_bonus_px" in e and cat != "passive":
        out.append(f"entry {i!r}: only a passive entry adds range")
    if "observed" in e:
        if not isinstance(e["observed"], dict):
            out.append(f"entry {i!r}: observed must be an object")
        else:
            for k, x in e["observed"].items():
                out += _number_problems(f"entry {i!r} observed {k}", x)
    if "passive" in e and not (isinstance(e["passive"], str) and ID_RULE.fullmatch(e["passive"])):
        out.append(f"entry {i!r}: passive {e['passive']!r} is not an id")
    for f, x in e.items():
        if f in ("name", "category", "kind", "passive", "max_level", "observed") or f in TABLES or f in SOFT:
            continue
        out += _number_problems(f"entry {i!r} {f}", x, positive=f == "interval_s")
    return out


def problems(doc):
    """Everything wrong with a format-1 profile document (empty = usable)."""
    if not isinstance(doc, dict):
        return ["the combat profile is not a JSON object"]
    out = []
    if type(doc.get("format")) is not int or doc["format"] != FORMAT:
        return [f"unknown format {doc.get('format')!r}"]
    if not isinstance(doc.get("version"), str) or not VERSION_RULE.fullmatch(doc["version"]):
        out.append(f"version {doc.get('version')!r} is not combat.<client>.<n>")
    for f in ("client", "catalog", "about"):
        if not isinstance(doc.get(f), str):
            out.append(f"{f} must be a text")
    if not isinstance(doc.get("sources"), dict) or set(doc["sources"]) != set(SOURCES):
        out.append(f"sources must explain exactly {SOURCES}")
    entries = doc.get("entries")
    if not isinstance(entries, dict) or not entries:
        return out + ["no entries"]
    for i, e in entries.items():
        if not ID_RULE.fullmatch(i):
            out.append(f"entry id {i!r} is not a catalog id")
        out += _entry_problems(i, e)
    if out:
        return out
    basics = [i for i, e in entries.items() if e["category"] == "basic_attack"]
    if basics != [BASIC]:
        out.append(f"exactly one basic attack, {BASIC!r}, is needed (found {basics})")
    for i, e in entries.items():
        p = e.get("passive")
        if p is not None and (p not in entries or entries[p]["category"] != "passive"
                              or "range_bonus_px" not in entries[p]):
            out.append(f"entry {i!r}: passive {p!r} is not a passive entry with a range bonus")
    return out


# ------------------------------------------------------------------------------------------ loading
def generic(note=None):
    return Profile(GENERIC_VERSION, GENERIC["entries"], note)


def from_bytes(raw):
    """The Profile of a file's bytes (None: no file). Never raises: anything unusable gives generic() + a note."""
    if raw is None:
        return generic(NOTE.format(why="the file is missing"))
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return generic(NOTE.format(why="the file is damaged"))
    try:
        if isinstance(doc, dict) and doc.get("format") != FORMAT:
            return generic(NOTE.format(why=f"its format {doc.get('format')!r} is not known to this version"))
        bad = problems(doc)
    except Exception as e:                                 # a check that cannot run: unusable, never raised
        bad = [f"the check failed ({type(e).__name__})"]
    if bad:
        log.warning("combat profile unusable: %s", "; ".join(bad[:5]))
        return generic(NOTE.format(why="the file breaks its rules"))
    return Profile(doc["version"], doc["entries"])


def load(path):
    """from_bytes of the file at `path`; an unreadable file gives the generic profile + a note. Never raises."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raw = None
    except Exception as e:
        log.warning("combat profile unreadable: %s", e)
        return generic(NOTE.format(why="the file cannot be read"))
    return from_bytes(raw)


# 0.1.7: the clients with their own bundled combat data. Another client never gets the Cosmic data: its skill values
# (range, MP cost, ...) are not verified for it, so it gets the generic profile with this note.
NOT_VERIFIED_WHY = "there is no combat data for the {name} client, and the Cosmic data is not verified for {name}"


@functools.lru_cache(maxsize=4)
def _client_profile(client):
    if client == "cosmic":
        p = load(release.resource_path("msbot/assets/combat/combat.cosmic.1.json"))  # = RESOURCE (literal: bundle)
    else:
        from .client import NAMES
        p = generic(NOTE.format(why=NOT_VERIFIED_WHY.format(name=NAMES.get(client, client))))
    if p.note:
        log.warning("combat profile: %s", p.note)
    return p


def profile(client=None):
    """The bundled combat profile of `client`, read once per process and client. None: the identified game client
    (msbot.client.calibration_client(): Cosmic while not identified, exactly as before). Cosmic: its own file. Another
    client (0.1.7: Classic): its own file once one exists; today the generic profile (the basic attack only) with a
    note that the Cosmic data is not verified for it - never the Cosmic values."""
    if client is None:
        from .client import calibration_client
        client = calibration_client()
    return _client_profile(client)


profile.cache_clear = _client_profile.cache_clear          # tests: one cache for every client
