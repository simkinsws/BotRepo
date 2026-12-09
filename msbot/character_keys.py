"""The character's key set (Keyboard Mapping C-3 / C-5, 2026-12-09; spec
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/KEYBOARD_MAPPING_FUNCTIONAL_SPEC.md revision 3.3, owner decisions D-2, D-6 (a)
and D-7 (c)).

ONE file per data folder: <data>/character/profiles/character/keys.json (spec 4.1, 4.3). It lives inside the character
profile folder, so character_profile.save's backup of a changed calibration keeps the previous keys with it, and the
file itself stays in place for the new calibration.

- K-1 loader (parse / roles_in / roles): the runtime reads ONLY `schema`, `rev` and the three role fields (attack key,
  HP potion key, HP potion level), each checked on its own. No file -> None (every map keeps its own keys). Anything
  else, the read itself included (OSError, decode and JSON errors, and any other exception of the read or the check,
  review M1), raises CharacterKeysError, a ValueError, so every caller needs only `except ValueError`. Items, layout,
  catalog and calibration are page-only: never read by a run.
- Resolve at use (D-2): the callers apply the roles where the run, the Start and the displays read the keys
  (smart_patrol.assembly, ui.farm_panel, smart_patrol.session_keys, ui.page_data). No overlay in map_settings, no
  session-key synchronisation, no post-commit step.
- The save (spec 5.3 / 5.4): check_args (the exact wire format, the D-7 label rule) and save (P0 from the file read on:
  the stored revision, the caller's backend checks; P1: quarantine of an unreadable file, one atomic write, the file
  read back even when the write raised; P2: every value compared). Each outcome is a dict with `outcome` refused /
  not_saved / unverified / verified; once the commit has started the outcome is decided by reading the file, never by
  an exception.
- The item catalog and the layout table (msbot/assets/keys/*.json) are PROVISIONAL: copied from the Keyboard Mapping
  preview; C-6 replaces the entries with the owner's list and adds the icons. Python is the single source the page
  receives (keys.catalog).

Nothing here presses a key, reads the screen or changes what a run can press: the roles are keys the run could already
press (FarmConfig's own lists), every combination is checked by the existing rules, and any inconsistency fails closed."""
import functools
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path

from . import release
from .config import _atomic_write
from .farm.config import KEY_NAMES, POTION_KEY_NAMES, FarmConfig

log = logging.getLogger("msbot.character_keys")

SCHEMA = 1
FILE = "keys.json"
PROFILE = "character"                   # character_profile.NAME (not imported: no ConfigStore is ever created here)
SOURCE = "character keys"               # the configuration source named by the run's notes and reports
# K-4 / K-5 (NIT-4): the ONE user text for an unreadable keys file; the parser's detail goes to the log only
USER_TEXT = "Your character's keys could not be read - see Keyboard Mapping"
# K-7: the refusal of the older per-map key writers (settings.set attack_key, farm.potion) while a keys file exists
KEYS_PAGE = "Keys are set on the Keyboard Mapping page"
# spec 7.5: the page's text for an unreadable file (keys.state rev -1)
UNREADABLE_TEXT = ("Your saved keys could not be read; farming will not start. Reset to defaults or correct the keys, "
                   "then Save.")
ATTACK_KEYS = tuple(k for k in KEY_NAMES if k not in ("left", "right"))    # FarmConfig.validate's own rule
MIN_PCT, MAX_PCT = 1, 95                                                   # FarmConfig.validate's potion level range
MAX_N = 9999                                                               # the wire's item index range (spec 5.3)
_DEFAULT = FarmConfig()
DEFAULTS = {"attack_key": _DEFAULT.key_attack, "hp_potion_key": _DEFAULT.hp_potion_key,
            "hp_potion_pct": float(_DEFAULT.hp_potion_pct)}
ARGS = ("target", "layout", "catalog", "base_rev", "attack_key", "hp_potion_key", "hp_potion_pct", "items")
# The backend name of every key the input layer can press (farm.input.SCAN; a test pins the match) -> its layout id
# (KeyboardEvent.code); the same table as the page's state/backendKeys.ts. "ctrl", "alt" and "shift" are the LEFT keys (their scan codes).
BACKEND_CODE = {"left": "ArrowLeft", "right": "ArrowRight", "up": "ArrowUp", "down": "ArrowDown",
                "ctrl": "ControlLeft", "alt": "AltLeft", "shift": "ShiftLeft", "space": "Space",
                **{c: f"Key{c.upper()}" for c in "zxcasdqwerfgvb"}, **{d: f"Digit{d}" for d in "1234567890"},
                "insert": "Insert", "delete": "Delete", "home": "Home", "end": "End", "pageup": "PageUp",
                "pagedown": "PageDown"}


class CharacterKeysError(ValueError):
    """The keys file exists but cannot be used (K-1): every Start refuses, maps still open, edge saves still work."""


@dataclass(frozen=True)
class Roles:
    """The three keys of the character's key set that reach the runtime (K-1), and the file's revision."""
    attack_key: str
    hp_potion_key: str
    hp_potion_pct: float
    rev: int


# ------------------------------------------------------------------------------------------ the file (K-1)
def keys_path(data_root):
    return Path(data_root) / "character" / "profiles" / PROFILE / FILE


def _raw(path):
    """The file's bytes; None when it does not exist. Other OSErrors are raised as they are."""
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def read_bytes(data_root):
    """The keys file's bytes, None when there is none; an unreadable file (permissions, a directory in its place)
    raises CharacterKeysError (NIT-c), and so does any other failure of the read (review M1)."""
    try:
        return _raw(keys_path(data_root))
    except Exception as e:
        raise CharacterKeysError(f"the keys file cannot be read ({type(e).__name__})") from None


def exists(data_root):
    """True while a keys file is in force - present, readable or not. Fails closed: an error other than 'not found'
    counts as present (K-7)."""
    try:
        os.stat(keys_path(data_root))
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def stamp(data_root):
    """A cache key that changes whenever the file is written (K-5, NIT-2): None without a file."""
    try:
        s = os.stat(keys_path(data_root))
    except FileNotFoundError:
        return None
    except OSError as e:
        return ("error", type(e).__name__)
    return (s.st_mtime_ns, s.st_size, s.st_ino)


def _document(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CharacterKeysError("the keys file is not UTF-8 text") from None
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise CharacterKeysError(f"the keys file is not JSON ({e.msg})") from None
    if not isinstance(doc, dict):
        raise CharacterKeysError("the keys file is not a JSON object")
    return doc


def _pct(x):
    return (not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)
            and MIN_PCT <= x <= MAX_PCT)


def parse(raw):
    """(Roles, the whole JSON object) of the file's bytes - the ONE check the run, keys.state and the save's P0 apply
    (MINOR-B). Reads only `schema`, `rev` and the three role fields; raises CharacterKeysError otherwise. Review M1: any
    other exception of the check (RecursionError from deeply nested JSON, OverflowError from an integer too large for
    a float, ...) is raised as CharacterKeysError too, so the file reads as unreadable (rev -1) everywhere."""
    try:
        return _parse(raw)
    except CharacterKeysError:
        raise
    except Exception as e:
        raise CharacterKeysError(f"the keys file cannot be checked ({type(e).__name__})") from None


def _parse(raw):
    doc = _document(raw)
    schema, rev = doc.get("schema"), doc.get("rev")
    if type(schema) is not int or schema != SCHEMA:
        raise CharacterKeysError(f"unknown keys file schema {schema!r}")
    if type(rev) is not int or rev < 1:
        raise CharacterKeysError(f"the keys file's revision {rev!r} is not a whole number >= 1")
    attack, hp, pct = doc.get("attack_key"), doc.get("hp_potion_key"), doc.get("hp_potion_pct")
    if not isinstance(attack, str) or attack not in ATTACK_KEYS:
        raise CharacterKeysError(f"attack key {attack!r} is not one of {ATTACK_KEYS}")
    if not isinstance(hp, str) or (hp and hp not in POTION_KEY_NAMES):
        raise CharacterKeysError(f"HP potion key {hp!r} is not one of the potion keys")
    if hp and hp == attack:
        raise CharacterKeysError("the HP potion key is the attack key")
    if not _pct(pct):
        raise CharacterKeysError(f"HP potion level {pct!r} is not a number between {MIN_PCT} and {MAX_PCT}")
    return Roles(attack, hp, float(pct), rev), doc


def page_fields(doc):
    """The page-only fields of a parsed file: (items {code: id}, layout, catalog, calibration, readable). readable is
    False for a malformed one (spec 4.1): the page shows the items as unreadable and the next Save replaces them; the
    stored revision and the run are unaffected."""
    items, lay, cat, cal = doc.get("items"), doc.get("layout"), doc.get("catalog"), doc.get("calibration")
    ok = (isinstance(items, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in items.items())
          and isinstance(lay, str) and isinstance(cat, str) and (cal is None or isinstance(cal, str)))
    if not ok:
        return {}, lay if isinstance(lay, str) else None, cat if isinstance(cat, str) else None, None, False
    return dict(items), lay, cat, cal, True


def roles_in(data_root):
    """K-1: the character's Roles from <data_root>'s keys file, or None when there is no file."""
    raw = read_bytes(data_root)
    return None if raw is None else parse(raw)[0]


def roles(store):
    """roles_in(store.root): the data folder character_profile uses (character_profile.root)."""
    return roles_in(Path(store.root))


def apply(cfg, r):
    """A FarmConfig with the three role fields of Roles r (nothing else changes)."""
    return replace(cfg, key_attack=r.attack_key, hp_potion_key=r.hp_potion_key, hp_potion_pct=r.hp_potion_pct)


def next_rev(base):
    """The revision a save from `base` writes (MAJOR-3): after an unreadable file (-1) the new file is rev 1."""
    return max(base, 0) + 1


# ------------------------------------------------------------------------------------------ calibration stamp (4.3)
def calibration(data_root):
    """(fingerprint, calibrated_at) of the character calibrated now (character.json written by save_profile), or
    (None, None). Read directly: no ConfigStore is created (it would create the profiles folder). Never raises (review
    M1): a file that cannot be read or checked has no stamp."""
    try:
        j = json.loads((Path(data_root) / "character" / "profiles" / PROFILE / "character.json")
                       .read_text(encoding="utf-8"))
    except Exception:                   # OSError, decode / JSON errors, RecursionError (deep nesting)
        return None, None
    if not isinstance(j, dict):
        return None, None
    fp, t = j.get("fingerprint"), j.get("calibrated")
    try:
        at = float(t) if not isinstance(t, bool) and isinstance(t, (int, float)) and math.isfinite(t) else None
    except Exception:                   # OverflowError: an integer too large for a float
        at = None
    return fp if isinstance(fp, str) else None, at


def calibration_changed(stored, current):
    """D-6 (a): the advisory shows only when BOTH stamps are present and differ (MINOR-11). The keys stay in force."""
    return isinstance(stored, str) and isinstance(current, str) and stored != current


# ------------------------------------------------------------------------------------------ catalog and layout
KINDS = ("function", "skill", "buff", "potion", "other")
SUGGESTS = (None, "attack", "hp_potion", "mp_potion")
CLIENTS = ("cosmic", "classic")
ID_RULE = re.compile(r"[a-z][a-z0-9_]{0,23}")


@dataclass(frozen=True)
class Item:
    n: int
    id: str
    name: str
    kind: str
    icon: str
    suggests: object
    clients: tuple
    retired: bool

    def to_json(self):
        return {"n": self.n, "id": self.id, "name": self.name, "kind": self.kind, "icon": self.icon,
                "suggests": self.suggests, "clients": list(self.clients), "retired": self.retired}


@dataclass(frozen=True)
class Catalog:
    version: str
    items: tuple
    provisional: str

    @functools.cached_property
    def by_n(self):
        return {x.n: x for x in self.items}

    @functools.cached_property
    def by_id(self):
        return {x.id: x for x in self.items}


@dataclass(frozen=True)
class Layout:
    version: str
    codes: tuple
    provisional: str

    @functools.cached_property
    def index(self):
        return {c: i for i, c in enumerate(self.codes)}


def catalog_problems(doc):
    """Everything wrong with a catalog document (empty = usable): a version items.N, unique n 1..9999 and ids, known
    kinds / suggestions / clients, 'attack' only on the function Attack."""
    out = []
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return ["the catalog is not an object with an item list"]
    if not isinstance(doc.get("version"), str) or not re.fullmatch(r"items\.[0-9]+", doc["version"]):
        out.append(f"catalog version {doc.get('version')!r} is not items.N")
    ns, ids = set(), set()
    for x in doc["items"]:
        if not isinstance(x, dict):
            out.append(f"item {x!r} is not an object"); continue
        n, i = x.get("n"), x.get("id")
        if type(n) is not int or not 1 <= n <= MAX_N or n in ns:
            out.append(f"item n {n!r}: not a unique whole number 1..{MAX_N}")
        if not isinstance(i, str) or not ID_RULE.fullmatch(i) or i in ids:
            out.append(f"item id {i!r}: not a unique slug of at most 24 characters")
        ns.add(n); ids.add(i)
        if not isinstance(x.get("name"), str) or not x["name"]:
            out.append(f"item {i!r}: no name")
        if x.get("kind") not in KINDS:
            out.append(f"item {i!r}: unknown kind {x.get('kind')!r}")
        if not isinstance(x.get("icon"), str):
            out.append(f"item {i!r}: no icon id")
        if x.get("suggests") not in SUGGESTS:
            out.append(f"item {i!r}: unknown suggestion {x.get('suggests')!r}")
        if x.get("suggests") == "attack" and (x.get("kind"), i) != ("function", "attack"):
            out.append(f"item {i!r}: only the function Attack suggests the attack role")
        cl = x.get("clients")
        if not isinstance(cl, list) or not cl or any(c not in CLIENTS for c in cl) or len(set(cl)) != len(cl):
            out.append(f"item {i!r}: clients must be a non-empty list of {CLIENTS}")
        if not isinstance(x.get("retired"), bool):
            out.append(f"item {i!r}: retired must be true or false")
    return out


def layout_problems(doc):
    """Everything wrong with a layout table (empty = usable): a version, unique codes, never F12."""
    if not isinstance(doc, dict) or not isinstance(doc.get("codes"), list):
        return ["the layout is not an object with a code list"]
    out, codes = [], doc["codes"]
    if not isinstance(doc.get("version"), str) or not doc["version"]:
        out.append("the layout has no version")
    if not all(isinstance(c, str) and c for c in codes) or len(set(codes)) != len(codes):
        out.append("the layout's codes are not unique names")
    if "F12" in codes:
        out.append("F12 is the emergency stop: never a cell")
    return out


def _resource(text, what):
    try:
        return json.loads(text)
    except ValueError as e:
        raise CharacterKeysError(f"the bundled {what} is not JSON ({e})") from None


@functools.lru_cache(maxsize=1)
def catalog():
    """The bundled item catalog (PROVISIONAL until C-6). A broken one raises CharacterKeysError."""
    doc = _resource(release.resource_path("msbot/assets/keys/catalog.json").read_bytes().decode("utf-8"), "catalog")
    bad = catalog_problems(doc)
    if bad:
        raise CharacterKeysError("the bundled item catalog is not usable: " + "; ".join(bad))
    return Catalog(doc["version"], tuple(Item(x["n"], x["id"], x["name"], x["kind"], x["icon"], x["suggests"],
                                              tuple(x["clients"]), x["retired"]) for x in doc["items"]),
                   str(doc.get("provisional") or ""))


@functools.lru_cache(maxsize=1)
def layout():
    """The bundled layout table ansi104.1: the 103 codes in wire order, F12 excluded (PROVISIONAL)."""
    doc = _resource(release.resource_path("msbot/assets/keys/layout.json").read_bytes().decode("utf-8"), "layout")
    bad = layout_problems(doc)
    if bad:
        raise CharacterKeysError("the bundled layout table is not usable: " + "; ".join(bad))
    return Layout(doc["version"], tuple(doc["codes"]), str(doc.get("provisional") or ""))


# ------------------------------------------------------------------------------------------ D-7: the attack key's label
# Owner decision D-7 (c), 2026-12-09: the ONE Save-time rule for the item LABEL on the attack key. Allowed: no label,
# the function "Attack", or any item of kind "skill" (the generic "Other skill" and a retired skill included). Any other
# label is refused at P0 (and by the page): a potion, a buff, a function other than Attack, or an "other" item. A label
# is the user's own note, NOT a verification of the game's binding; the run never reads items (K-1), so this never
# changes what the bot presses, and a file already stored keeps running.
ATTACK_LABEL_FUNCTIONS = frozenset({"attack"})          # function entries (by id) allowed on the attack key
ATTACK_LABEL_KINDS = frozenset({"skill"})                # kinds allowed on the attack key
_LABEL_KIND = {"function": "game function", "skill": "skill", "buff": "buff", "potion": "potion", "other": "item"}
_LABEL_VERB = {"potion": "drink one", "buff": "cast it", "function": "use it", "other": "use it"}
ATTACK_SKILL_ADVISORY = ("You labelled the attack key {name}. The bot presses this key in bursts as its basic attack; it "
                         "does not manage skill cooldowns, MP, buffs or other skill behaviour.")


def attack_label_refusal(item):
    """None when Item `item` (or None: no label) may label the attack key; else (reason code, user text)."""
    if item is None or item.kind in ATTACK_LABEL_KINDS or (item.kind == "function" and item.id in
                                                           ATTACK_LABEL_FUNCTIONS):
        return None
    kind = item.kind if item.kind in _LABEL_VERB else "other"
    return (f"attack_label_{kind}",
            f"The attack key is labelled {item.name} ({_LABEL_KIND[kind]}): each attack press would "
            f"{_LABEL_VERB[kind]} instead of attacking. Label it Attack or a skill, or clear the label")


# ------------------------------------------------------------------------------------------ the save (spec 5.3 / 5.4)
class Refusal(Exception):
    """A P0 refusal: nothing was written."""

    def __init__(self, code, reason, **extra):
        super().__init__(reason)
        self.code, self.reason, self.extra = code, reason, extra

    def reply(self):
        return refused(self.code, self.reason, **self.extra)


def refused(code, reason, **extra):
    return {"outcome": "refused", "code": code, "reason": reason, **extra}


def not_saved(reason):
    return {"outcome": "not_saved", "reason": reason}


def unverified(reason):
    return {"outcome": "unverified", "reason": reason}


@dataclass(frozen=True)
class Request:
    """One checked keys.save request (check_args)."""
    base_rev: int
    attack_key: str
    hp_potion_key: str
    hp_potion_pct: float
    items: tuple                 # the item index n of every layout cell, in layout order (0 = no item)
    layout: str
    catalog: str


def check_args(a, lay, cat):
    """The exact wire format (spec 5.3) and the D-7 label rule -> Request; Refusal otherwise (nothing written)."""
    if not isinstance(a, dict) or set(a) != set(ARGS):
        raise Refusal("arguments", "expected exactly: " + ", ".join(ARGS))
    if a["target"] != "character":
        raise Refusal("arguments", "the keys are saved for the character only")
    if a["layout"] != lay.version:
        raise Refusal("version", f"the page's keyboard layout is not the current one ({lay.version}); close and "
                                 f"reopen the page")
    if a["catalog"] != cat.version:
        raise Refusal("version", f"the page's item list is not the current one ({cat.version}); close and reopen "
                                 f"the page")
    base = a["base_rev"]
    if type(base) is not int or base < -1:
        raise Refusal("arguments", "base_rev must be a whole number >= -1")
    attack, hp, pct = a["attack_key"], a["hp_potion_key"], a["hp_potion_pct"]
    if not isinstance(attack, str) or attack not in ATTACK_KEYS:
        raise Refusal("keys", f"the attack key {attack!r} is not allowed")
    if not isinstance(hp, str) or (hp and hp not in POTION_KEY_NAMES):
        raise Refusal("keys", f"the HP potion key {hp!r} is not allowed")
    if hp and hp == attack:
        raise Refusal("keys", "the HP potion key must differ from the attack key")
    if not _pct(pct):
        raise Refusal("keys", f"the HP potion level must be between {MIN_PCT} and {MAX_PCT} %")
    items = a["items"]
    if not isinstance(items, list) or len(items) != len(lay.codes):
        raise Refusal("items", f"items must list exactly {len(lay.codes)} keys")
    for i, n in enumerate(items):
        if type(n) is not int or not 0 <= n <= MAX_N:
            raise Refusal("items", f"item {i}: not a whole number 0..{MAX_N}")
        if n and (n not in cat.by_n or cat.by_n[n].retired):
            raise Refusal("items", f"item {i}: entry {n} is not in the item list (or no longer available)")
    cell = lay.index.get(BACKEND_CODE.get(attack))
    n = items[cell] if cell is not None else 0
    why = attack_label_refusal(cat.by_n[n] if n else None)
    if why:
        raise Refusal(*why)
    return Request(base, attack, hp, float(pct), tuple(items), lay.version, cat.version)


def item_map(items, lay, cat):
    """{layout code: catalog id} of the non-empty cells (the file's readable form, spec 4.1)."""
    return {lay.codes[i]: cat.by_n[n].id for i, n in enumerate(items) if n}


def encode(stored, lay, cat):
    """The 103 item indexes of a stored {code: id} map (an unknown or retired id, or a foreign code: 0)."""
    return [cat.by_id[stored[c]].n if c in stored and stored[c] in cat.by_id and not cat.by_id[stored[c]].retired
            else 0 for c in lay.codes]


def marks(stored, lay, cat):
    """{code: mark} of the stored items the page shows as notices (spec 4.1, A15): never a reason to refuse."""
    out = {}
    for c, i in stored.items():
        if c not in lay.index:
            out[c] = "not_on_this_keyboard"
        elif i not in cat.by_id or cat.by_id[i].retired:
            out[c] = "no_longer_available"
    return out


_UNREADABLE = object()                  # P0 could not read the current file's bytes


def _quarantine(path, raw, clock):
    """Keep an unreadable file's bytes under a NEW unique name (MINOR-6): None, or why it failed."""
    if raw is _UNREADABLE:
        return "the unreadable keys file could not be read to keep a copy; remove or rename it"
    if raw is None:
        return None
    base = f"{FILE}.corrupt-{time.strftime('%Y%m%d-%H%M%S', time.localtime(clock()))}"
    p, n = path.with_name(base), 1
    try:
        while True:
            try:
                with open(p, "xb") as fh:
                    fh.write(raw)
                break
            except FileExistsError:
                p, n = path.with_name(f"{base}_{n}"), n + 1
        if p.stat().st_size != len(raw):
            return "the copy of the unreadable keys file is incomplete"
    except OSError as e:
        return f"the unreadable keys file could not be kept aside ({type(e).__name__})"
    log.warning("character keys: the unreadable keys file was kept as %s", p.name)
    return None


def _decide(data_root, path, before, new, why, lay, cat):
    """P1's read and P2: the outcome from the file as it is now."""
    try:
        got = _raw(path)
    except Exception as e:
        return unverified(f"the keys file could not be read back ({type(e).__name__})")
    try:
        if got is None or (before is not _UNREADABLE and got == before):
            return not_saved(why or "the keys file did not change")
        try:
            r, doc = parse(got)
        except CharacterKeysError as e:
            return unverified(str(e))
        diff = sorted(k for k in set(doc) | set(new) if doc.get(k, _UNREADABLE) != new.get(k, _UNREADABLE))
        items, lay_v, cat_v, cal, ok = page_fields(doc)
        if diff or not ok:
            return unverified("the saved values differ from the intended ones: " + ", ".join(diff or ["items"]))
        return {"outcome": "verified", "rev": r.rev, "layout": lay_v, "catalog": cat_v, "attack_key": r.attack_key,
                "hp_potion_key": r.hp_potion_key, "hp_potion_pct": r.hp_potion_pct, "items": encode(items, lay, cat),
                "calibration_changed": calibration_changed(cal, calibration(data_root)[0])}
    except Exception as e:
        log.exception("character keys: the read-back failed")
        return unverified(f"the saved keys could not be compared ({type(e).__name__})")


def save(data_root, req, lay, cat, check=None, first_from=None, clock=time.time):
    """P0 from the file read on, P1 and P2 (spec 5.4). req: check_args' Request. check(Roles) -> None or (code, text):
    the backend's rules on the open map's configuration with these keys. first_from: the label of the keys in use
    before the first save (kept for base 0 only). Returns the outcome dict; never raises."""
    path, before, committing, new = keys_path(data_root), _UNREADABLE, False, None
    try:
        try:
            before = read_bytes(data_root)
        except CharacterKeysError:
            before = _UNREADABLE
        doc = None
        if before is None:
            stored = 0
        elif before is _UNREADABLE:
            stored = -1
        else:
            try:
                r0, doc = parse(before)
                stored = r0.rev
            except CharacterKeysError:
                stored = -1
        if req.base_rev != stored:
            return refused("revision", "the keys were changed in another place", stored_rev=stored)
        rev = next_rev(stored)
        r = Roles(req.attack_key, req.hp_potion_key, req.hp_potion_pct, rev)
        why = check(r) if check is not None else None
        if why:
            return refused(*why)
        if stored == 0:
            ff = first_from if isinstance(first_from, str) else None
        elif stored > 0:
            ff = doc.get("first_from") if isinstance(doc.get("first_from"), str) else None
        else:
            ff = None
        new = {"schema": SCHEMA, "rev": rev, "saved_at": float(clock()), "attack_key": r.attack_key,
               "hp_potion_key": r.hp_potion_key, "hp_potion_pct": r.hp_potion_pct, "layout": req.layout,
               "catalog": req.catalog, "calibration": calibration(data_root)[0], "first_from": ff,
               "items": item_map(req.items, lay, cat)}
        data = (json.dumps(new, indent=1) + "\n").encode("utf-8")
        committing = True
        if stored == -1:
            q = _quarantine(path, before, clock)
            if q:
                return not_saved(q)          # nothing was written to the keys file
        write_err = None
        try:
            _atomic_write(path, data)
        except Exception as e:
            log.warning("character keys: the write failed (%s: %s)", type(e).__name__, e)
            write_err = f"the keys file could not be written ({type(e).__name__})"
        return _decide(data_root, path, before, new, write_err, lay, cat)
    except Exception as e:
        log.exception("character keys: save failed")
        if not committing or new is None:
            return refused("internal", f"internal error {type(e).__name__}; nothing was written")
        return _decide(data_root, path, before, new, f"internal error {type(e).__name__}", lay, cat)


# ------------------------------------------------------------------------------------------ the stored set (keys.state)
def stored_set(data_root, lay, cat):
    """The stored set as read from disk, for keys.state (spec 5.2): rev 0 (no file) / -1 (EXACTLY when K-1 raises on
    the bytes read) / the file's rev; its roles; the full item map with marks; the page-only stamps; D-6's
    calibration_changed. 'detail' is the parser's message, for the log only. lay / cat None (readiness reads only the
    stamps, readiness.keys_advisory): no marks. calibration_changed reads the stored `calibration` itself (review NIT 4,
    spec 4.1): only a malformed calibration stamp suppresses the advisory, not another malformed page-only field."""
    fp, at = calibration(data_root)
    out = {"rev": 0, "attack_key": None, "hp_potion_key": None, "hp_potion_pct": None, "items": {}, "marks": {},
           "items_unreadable": False, "layout": None, "catalog": None, "first_from": None,
           "calibration_changed": False, "calibrated_at": at, "detail": None}
    try:
        raw = read_bytes(data_root)
        if raw is None:
            return out
        r, doc = parse(raw)
    except CharacterKeysError as e:
        out.update(rev=-1, detail=str(e))
        return out
    items, lay_v, cat_v, _, ok = page_fields(doc)
    out.update(rev=r.rev, attack_key=r.attack_key, hp_potion_key=r.hp_potion_key, hp_potion_pct=r.hp_potion_pct,
               items=items, marks=marks(items, lay, cat) if lay is not None and cat is not None else {},
               items_unreadable=not ok, layout=lay_v, catalog=cat_v,
               first_from=doc.get("first_from") if isinstance(doc.get("first_from"), str) else None,
               calibration_changed=calibration_changed(doc.get("calibration"), fp))     # a non-string: False
    return out
