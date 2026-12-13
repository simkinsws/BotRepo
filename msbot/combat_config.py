"""The character's combat skill setting and its Keyboard Mapping lookup (0.1.6 Combat & Job Support, package C1 =
M6.1; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3; owner decisions D-7 /
D-8 / D-9 of COMBAT_SKILL_FEASIBILITY_LUCKY_SEVEN.md).

CONFIGURATION ONLY. Nothing here presses a key, and no run reads combat.json in C1: the bot attacks with the Attack key
exactly as in 0.1.5, with or without the file.

combat.json, beside the character profile (<data>/character/profiles/character/combat.json):
  {"format": 1, "skill": <catalog id> | null, "enabled": true | false, "passive_level": <whole number> | null}
  - A SEPARATE file: 0.1.5 rewrites profile.json and keys.json with their known fields only, so a field added to them
    would be lost when 0.1.5 saves them (rollback). 0.1.5 never reads, writes or removes combat.json.
  - Only the skill's catalog id is stored (D-8). Keyboard Mapping (keys.json `items`) stays the single source of truth
    for keys: the key is looked up, never stored here.
  - Written atomically (config._atomic_write) and confirmed by reading the file back (save: verified / not_saved /
    unverified / refused, the outcomes of character_keys.save), never by a delay.
  - Read tolerantly (read): no file = no skill; a damaged file or an unknown format = off, with a note. Never blocks
    Start. A file of another format (a newer version's, kept for a rollback) is never overwritten: save refuses it.

Lookup (pure functions; D-7: an ambiguity is shown, never guessed):
  skill_lookup     the selected skill's key in keys.json `items` (aliases resolved: character_keys' rule)
  mp_potion_lookup the key(s) whose item is an MP potion (the catalog's "mp_potion" suggestion). Lookup only: nothing
                   uses it.
  Each gives a Lookup with a state and a customer-readable text:
    off              no skill selected, or switched off
    ok               exactly one key the bot can press, with no other job
    not_mapped       on no key
    several          on several keys (listed): never guessed
    unpressable      on a key the bot cannot press (character_keys.BACKEND_CODE: the input layer's keys)
    role_conflict    on a key that already has a job: the Attack key, the HP potion key (keys.json), the jump key Alt
                     and the arrow keys (ExecConfig: D-9, the jump key is fixed), F12 (the emergency stop)
    unknown          an id the item list does not know, or no longer offers
    not_attack_skill not an attack skill in the combat profile (combat_profile)
    keys_unreadable  the keys file (or its item list) cannot be read
  No text claims that the skill (or an MP potion) is used, or that the bot attacks: this version uses neither, and the
  bot may not press keys at all in a given copy. Every skill text but "off" ends with NOT_USED_YET, so fixing a
  problem never reads as "then the skill is used".
  0.1.6 C2: the two endings follow what an app run may press NOW (read at call time): skill_use_text() is USED_TEXT
  only while app_config.skill_live() (SKILL_ATTACK_LIVE_APPROVED AND the run authorization naming "skill"), else
  NOT_USED_YET; mp_use_text() is MP_USED only while app_config.mp_live() (MP_POTION_LIVE_APPROVED AND the run
  authorization naming "mp_potions"), else MP_NOT_USED (pre-flip item 2: never a constant alone). Both constants are
  False (NOT approved) and no app run authorization names either yet.
0.1.6 C3 (jump attacks, smart_patrol/jump_attack.py): an OPTIONAL "jump_attack" field, a list of jump attack kinds
  ("in_place", "advance", "retreat"; none twice). 0.1.6 settings (owner, S3 revision 2): ONE switch, ON BY DEFAULT -
  the field missing = ON; an explicit [] = OFF (a save writes [] when it is switched off); any non-empty list (the
  older per-kind saves) = ON. ON means a run uses ALL kinds (jump_attack.configured; the kinds stay internal). A file
  that cannot be read or used: off (fail closed, its note). jump_on() is that ONE rule. Config.jump_attack None = no
  field (ON) / keep (a save request without it); () = off; check_args takes it only when the request carries it
  ("jump_attack", a list; [] = off), and save keeps the file's own when the request does not (the Farming page's skill
  save never drops it). A file without the field - C1 / C2's and the default - stays byte-identical on a save that
  keeps it. No key is stored: a jump attack presses the fixed jump key Alt (always in the session's keys and every
  release list: session_keys.executor_keys), the arrow keys and the Attack key. jump_attack_text() follows
  app_config.jump_live() (JUMP_ATTACK_LIVE_APPROVED AND the run authorization naming "jump_attack"), never the
  constant alone: JUMP_NOT_USED otherwise. (A C1 / C2 candidate reads a file with the field as damaged - off, with a
  note - and replaces it on its next save: those candidates are internal; 0.1.5 never reads combat.json.)
0.1.6 settings (the Farming page's Combat section): an OPTIONAL boolean "mp_potions" field (unlike "jump_attack",
  OFF by default): missing = off, written only when true (a file without it stays byte-identical); Config.mp_potions
  None = none saved / keep; check_args takes it only when the request carries it (true or false, nothing else); save
  keeps the file's own when the request does not. The switch is the ONLY way a run uses MP potions
  (assembly.combat_extras: the saved switch, fail closed), on top of everything app_config.mp_live() needs.
  mp_use_text(switch) / the MP lookup's ending never say MP potions are used while the saved switch is off
  (MP_SWITCHED_OFF); without a live MP capability the texts are the C2 ones.
0.1.6 key scope P2 (owner 2026-12-13: the MP potion level per character, consistent with HP): an OPTIONAL whole-number
  field "mp_potion_pct" (1 to 95, the FarmConfig.validate range; whole numbers only, like Keyboard Mapping's HP level),
  exactly the "mp_potions" pattern: written only when saved (a file without it stays byte-identical),
  Config.mp_potion_pct None = none saved / keep, check_args takes it only when the request carries it, save keeps the
  file's own when the request does not. Missing = none saved for the character: a run uses the Smart Patrol map's saved
  mp_potion_pct exactly as before (assembly.combat_extras); saved = the character's level, used on every map. 0.1.5
  never reads combat.json; keys.json is unchanged. (An older 0.1.6 build - test builds 1 to 5, whose OPTIONAL_FIELDS
  lack "mp_potion_pct" - reads a file with the field as damaged: the skill, jump attacks and MP potions read as off,
  with a note, and a Farming save from that build replaces the file without the level. Those builds are internal; do
  not run one on a data folder a later build has written.)
skill_range: base range + the passive's bonus at the chosen level, WITH its source label (an estimate stays one; a
level whose bonus the data lacks shows the base only, with a note: never interpolated)."""
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, replace

from . import character_keys as CK
from .config import _atomic_write

log = logging.getLogger("msbot.combat")

FILE = "combat.json"
FORMAT = 1
FIELDS = ("format", "skill", "enabled", "passive_level")
ARGS = ("skill", "enabled", "passive_level")
MAX_BYTES = 4096                    # a format-1 file is never larger
READ_MAX = 1 << 20                  # what is read at all: a newer version's larger file is still known by its "format"
OFF, OK = "off", "ok"
NOT_MAPPED, SEVERAL, UNPRESSABLE, ROLE_CONFLICT = "not_mapped", "several", "unpressable", "role_conflict"
UNKNOWN, NOT_ATTACK_SKILL, KEYS_UNREADABLE = "unknown", "not_attack_skill", "keys_unreadable"
KEY_STATES = (NOT_MAPPED, SEVERAL, UNPRESSABLE, ROLE_CONFLICT, KEYS_UNREADABLE)    # fixed in Keyboard Mapping
PRESSABLE = frozenset(CK.BACKEND_CODE.values())
ESTOP_CODE = "F12"
# the keys the input layer can press that a skill may use, in the page's key words: the arrows and Alt are left out
# (the bot moves and jumps with them, role_keys); L Ctrl and Delete are allowed only when they are not the character's
# Attack key or HP potion key (role_keys: the same rule)
PRESSABLE_TEXT = ("a letter " + " ".join(sorted(c[3:] for c in PRESSABLE if c.startswith("Key"))) + ", a number key, "
                  "L Ctrl, L Shift, Space, Insert, Delete, Home, End, Page Up or Page Down - but not your Attack key "
                  "or your HP potion key")
FARMING = "the Farming page"
UNREADABLE_NOTE = "Your combat skill setting could not be read ({why}), so it is off. Choose it again on the Farming page."
KEPT = "This version leaves it unchanged."
OTHER_FORMAT_NOTE = ("Your combat skill setting was saved by another version of the bot ({why}), so it is off here. "
                     + KEPT)
LOCKED_NOTE = "Your combat skill setting could not be read ({why}), so it is off here. " + KEPT
NOT_USED_YET = "This version does not use the combat skill yet. When the bot attacks, it uses your Attack key."
MP_NOT_USED = "MP potions are not used in this version."
# 0.1.6 C2: only while the live constant is True (smart_patrol/skill.py) - conditional: nothing says the bot attacks
NOT_USED_NOW = "Until then, when the bot attacks, it uses your Attack key."
USED_TEXT = ("When Smart Patrol attacks with combat on, it uses this skill while MP allows; otherwise your Attack key.")
MP_NOT_USED_NOW = "MP potions are not used until then."
MP_USED = "Smart Patrol drinks it below your MP potion level while HP potions are on."
JUMP_FIELD = "jump_attack"          # 0.1.6 C3: the optional field (module docstring)
JUMP_NOT_USED = "This version does not use jump attacks yet. When the bot attacks, it attacks standing."
JUMP_USED = ("When Smart Patrol attacks with combat on, it may jump while attacking (the jump key Alt) where the "
             "platform leaves room; otherwise it attacks standing.")
JUMP_OFF = "Jump attacks are switched off: when the bot attacks, it attacks standing."
MP_FIELD = "mp_potions"             # 0.1.6 settings: the optional MP potion switch (module docstring)
MP_PCT_FIELD = "mp_potion_pct"      # 0.1.6 key scope P2: the optional MP potion level of the character (docstring)
MP_PCT_MIN, MP_PCT_MAX = 1, 95      # FarmConfig.validate's potion level rule (msbot/farm/config.py)
OPTIONAL_FIELDS = frozenset({JUMP_FIELD, MP_FIELD, MP_PCT_FIELD})
MP_SWITCHED_OFF = "MP potions are switched off on the Farming page."
_KEY_NAMES = {"ControlLeft": "L Ctrl", "ControlRight": "R Ctrl", "AltLeft": "L Alt", "AltRight": "R Alt",
              "ShiftLeft": "L Shift", "ShiftRight": "R Shift", "ArrowUp": "Up", "ArrowDown": "Down",
              "ArrowLeft": "Left", "ArrowRight": "Right", "PageUp": "Page Up", "PageDown": "Page Down"}


class ConfigError(ValueError):
    """combat.json exists but cannot be used: the skill is off (read gives a note)."""


class FormatError(ConfigError):
    """combat.json has another (a newer version's) format: off here, and never overwritten (save refuses)."""


@dataclass(frozen=True)
class Config:
    skill: str = None
    enabled: bool = False
    passive_level: int = None
    jump_attack: tuple = None       # 0.1.6 C3 / settings: None = no field (ON by default) / keep; () = off ([] in the
    #                                 file); a non-empty tuple = ON (the saved list; a run uses every kind: jump_on)
    mp_potions: bool = None         # 0.1.6 settings: True = switched on; None = none saved (off) / keep; False = off
    mp_potion_pct: int = None       # 0.1.6 key scope P2: the character's MP potion level (whole %); None = none saved

    def to_json(self):
        d = {"format": FORMAT, "skill": self.skill, "enabled": self.enabled, "passive_level": self.passive_level}
        if self.jump_attack is not None:                        # [] = off; no field = ON (0.1.6 settings)
            d[JUMP_FIELD] = list(self.jump_attack)
        if self.mp_potions:                                     # only when switched on (missing = off)
            d[MP_FIELD] = True
        if self.mp_potion_pct is not None:                      # only when saved (missing = the map's level)
            d[MP_PCT_FIELD] = self.mp_potion_pct
        return d


NONE = Config()


# ------------------------------------------------------------------------------------------ the file
def combat_path(data_root):
    """<data_root>/character/profiles/character/combat.json: beside keys.json and the character profile."""
    return CK.keys_path(data_root).with_name(FILE)


def stamp(data_root):
    """A cache key that changes whenever the file is written: None without a file."""
    try:
        s = os.stat(combat_path(data_root))
    except FileNotFoundError:
        return None
    except OSError as e:
        return ("error", type(e).__name__)
    return (s.st_mtime_ns, s.st_size, s.st_ino)


def _level_ok(x):
    return x is None or (type(x) is int and 0 <= x <= 99)


def mp_pct_ok(x):
    """0.1.6 key scope P2: an MP potion level as stored or requested - a whole number (int, never bool or float, like
    Keyboard Mapping's HP level) from MP_PCT_MIN to MP_PCT_MAX, the FarmConfig.validate range."""
    return type(x) is int and MP_PCT_MIN <= x <= MP_PCT_MAX


def kept(note):
    """True for a note on a file this version leaves unchanged (another version's format, or a file it cannot read):
    nothing the user can change in this version (readiness: unavailable, not action required)."""
    return isinstance(note, str) and note.endswith(KEPT)


def parse(raw):
    """The Config of the file's bytes; ConfigError for anything else (exactly the format-1 fields). Another version's
    format is recognised first, whatever the file's size (FormatError)."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        doc = None
    if isinstance(doc, dict) and type(doc.get("format")) is int and doc["format"] != FORMAT:
        raise FormatError(f"its format {doc['format']} is not known to this version")
    if len(raw) > MAX_BYTES:
        raise ConfigError("the file is too large")
    if not isinstance(doc, dict) or type(doc.get("format")) is not int:
        raise ConfigError("the file is damaged")
    if set(doc) - OPTIONAL_FIELDS != set(FIELDS):              # C3 / 0.1.6 settings: the optional fields
        raise ConfigError("the file has unexpected fields")
    skill, on, level = doc["skill"], doc["enabled"], doc["passive_level"]
    if skill is not None and (not isinstance(skill, str) or not CK.ID_RULE.fullmatch(skill)):
        raise ConfigError("the skill is not an item id")
    if not isinstance(on, bool) or not _level_ok(level):
        raise ConfigError("the file is damaged")
    kinds = None                                            # no field: ON by default (0.1.6 settings)
    if JUMP_FIELD in doc:
        kinds, why = _jump_kinds(doc[JUMP_FIELD])           # [] = off; a list of kinds = ON
        if why is not None:
            raise ConfigError(f"the jump attack setting is damaged ({why})")
    mp = doc.get(MP_FIELD, False)
    if type(mp) is not bool:
        raise ConfigError("the MP potion setting is damaged")
    pct = doc.get(MP_PCT_FIELD)                             # P2: no field = none saved (the map's level)
    if MP_PCT_FIELD in doc and not mp_pct_ok(pct):
        raise ConfigError("the MP potion level is damaged")
    return Config(skill, on, level, kinds, True if mp else None, pct)


def jump_on(cfg, note):
    """0.1.6 settings: the ONE jump attack switch of a read() result - ON unless the file switches them off ([]); a
    file that cannot be read or used (its note): off (fail closed)."""
    return note is None and cfg.jump_attack != ()


def _jump_kinds(value):
    """(kinds, why) of a jump attack list (jump_attack.parse_kinds); only a JSON list (never text) here."""
    if not isinstance(value, list):
        return (), "not a list"
    from .smart_patrol import jump_attack as JA
    return JA.parse_kinds(value)


def _raw(path):
    """The file's bytes, None when it is larger than READ_MAX (not read further); raises what open / read raise."""
    with open(path, "rb") as f:
        raw = f.read(READ_MAX + 1)
    return None if len(raw) > READ_MAX else raw


def read(data_root):
    """(Config, note): NONE and None without a file; NONE (off) and a customer note for a file that cannot be read or
    used. Never raises."""
    try:
        raw = _raw(combat_path(data_root))
    except FileNotFoundError:
        return NONE, None
    except Exception as e:
        log.warning("combat.json unreadable: %s", e)
        return NONE, LOCKED_NOTE.format(why="the file cannot be read")
    if raw is None:
        log.warning("combat.json larger than %d bytes", READ_MAX)
        return NONE, LOCKED_NOTE.format(why="the file is too large")
    try:
        return parse(raw), None
    except FormatError as e:
        log.warning("combat.json of another format: %s", e)
        return NONE, OTHER_FORMAT_NOTE.format(why=str(e))
    except ConfigError as e:
        log.warning("combat.json unusable: %s", e)
        return NONE, UNREADABLE_NOTE.format(why=str(e))
    except Exception as e:
        log.warning("combat.json unusable: %s", e)
        return NONE, UNREADABLE_NOTE.format(why="the file is damaged")


def save(data_root, cfg):
    """Write Config `cfg` atomically and confirm it by reading the file back: {"outcome": "verified", the four
    fields} only when the file now holds exactly them; not_saved when the file is unchanged after a failed write;
    unverified otherwise. Never overwritten (refused, nothing written): a file of another format (FormatError: a newer
    version's; code "other_format"), and an existing file that cannot be read or is larger than READ_MAX (its format
    cannot be checked; code "unreadable"). A damaged file is replaced. Never raises. 0.1.6 C3 / settings:
    cfg.jump_attack None keeps the file's own setting (no field - ON - when there is none or it is damaged); () switches
    them off (written as []); a list is written as it is; the reply carries the field whenever the file has it.
    0.1.6 settings: cfg.mp_potions None keeps the file's own switch; False switches it off, stored as no field; the
    reply carries it only when on. 0.1.6 key scope P2: cfg.mp_potion_pct None keeps the file's own level (none when
    there is none or the file is damaged); a number is written as it is; the reply carries it whenever it is saved."""
    path = combat_path(data_root)
    try:
        try:
            before = _raw(path)
            if before is None:
                raise OSError("larger than READ_MAX")
        except FileNotFoundError:
            before = None
        except OSError as e:
            log.warning("combat.json: not overwritten, the file cannot be read (%s)", e)
            return CK.refused("unreadable", "Your saved combat skill setting cannot be read, so this version does not "
                                            "overwrite it")
        old = None
        if before:
            try:
                old = parse(before)
            except FormatError as e:
                log.warning("combat.json: not overwritten (%s)", e)
                return CK.refused("other_format", f"Your combat skill setting was saved by another version of the bot "
                                                  f"({e}); this version does not overwrite it")
            except ConfigError:
                pass                                    # a damaged file: replaced by the new setting
        if cfg.jump_attack is None:                     # C3: a request without it keeps the file's jump attacks
            cfg = replace(cfg, jump_attack=None if old is None else old.jump_attack)
        cfg = replace(cfg, jump_attack=None if cfg.jump_attack is None else tuple(cfg.jump_attack))   # () = off: []
        if cfg.mp_potions is None:                      # a request without it keeps the file's MP potion switch
            cfg = replace(cfg, mp_potions=None if old is None else old.mp_potions)
        cfg = replace(cfg, mp_potions=True if cfg.mp_potions else None)        # False = off: stored as no field
        if cfg.mp_potion_pct is None:                   # P2: a request without it keeps the file's MP potion level
            cfg = replace(cfg, mp_potion_pct=None if old is None else old.mp_potion_pct)
        data = (json.dumps(cfg.to_json(), indent=1) + "\n").encode("utf-8")
        why = None
        try:
            _atomic_write(path, data)
        except Exception as e:
            log.warning("combat.json: the write failed (%s: %s)", type(e).__name__, e)
            why = f"the combat skill setting could not be written ({type(e).__name__})"
        try:
            got = path.read_bytes()
        except FileNotFoundError:
            got = None
        except Exception as e:
            return CK.unverified(f"the combat skill setting could not be read back ({type(e).__name__})")
        if why is not None and (got is None or got == before):
            return CK.not_saved(why)
        try:
            back = parse(got) if got is not None else None
        except ConfigError as e:
            return CK.unverified(f"the saved combat skill setting is not usable ({e})")
        if back != cfg:
            return CK.unverified("the saved combat skill setting differs from the intended one")
        return {"outcome": "verified", **back.to_json()}
    except Exception as e:
        log.exception("combat.json: save failed")
        return CK.unverified(f"internal error {type(e).__name__}")


# ------------------------------------------------------------------------------------------ the keys
def key_text(code):
    """A layout code in the page's key words: "A", "1", "L Ctrl", "Page Up", "F5"."""
    if code in _KEY_NAMES:
        return _KEY_NAMES[code]
    m = re.fullmatch(r"Key([A-Z])|Digit([0-9])", code)
    if m:
        return m.group(1) or m.group(2)
    m = re.fullmatch(r"Numpad(.+)", code)
    return f"Num {m.group(1)}" if m else code


def _list(codes):
    return ", ".join(key_text(c) for c in codes)


@dataclass(frozen=True)
class KeysView:
    """What the lookup reads from keys.json: {layout code: stored id} and the Roles (None: no keys file)."""
    items: dict
    roles: object = None
    unreadable: bool = False


def read_keys(data_root):
    """KeysView of the character's keys file (character_keys' own parser): no file -> no items; a file the run refuses
    (CharacterKeysError) or with an unreadable item list (page_fields) -> unreadable. Never raises."""
    try:
        raw = CK.read_bytes(data_root)
        if raw is None:
            return KeysView({})
        r, doc = CK.parse(raw)
        items, _, _, _, ok = CK.page_fields(doc)
        return KeysView(items, r) if ok else KeysView({}, r, True)
    except Exception as e:
        log.warning("combat skill: the keys could not be read: %s", e)
        return KeysView({}, None, True)


def role_keys(roles):
    """{layout code: the job it has}: F12 (the emergency stop), the arrow keys and the jump key Alt the bot presses
    (ExecConfig; D-9: the jump key is fixed), and the character's HP potion and Attack keys (keys.json roles)."""
    from .smart_patrol.executor import ExecConfig
    e, code = ExecConfig(), CK.BACKEND_CODE
    out = {ESTOP_CODE: "the emergency stop (F12)"}
    for k in (e.key_left, e.key_right, e.key_up, e.key_down):
        out[code[k]] = "a movement key"
    out[code[e.key_jump]] = "the jump key"
    if roles is not None:
        if roles.hp_potion_key in code:
            out[code[roles.hp_potion_key]] = "your HP potion key"
        if roles.attack_key in code:
            out[code[roles.attack_key]] = "your Attack key"
    return out


def live(i, cat):
    """The offered catalog entry a stored id stands for (an alias: its canonical entry), or None (Keyboard Mapping's
    own rule, character_keys._live)."""
    x = cat.canonical(i) if isinstance(i, str) else None
    return x if x is not None and not x.retired else None


@dataclass(frozen=True)
class Lookup:
    state: str
    item: str = None        # the canonical catalog id (the stored id when unknown)
    name: str = None
    key: str = None         # ok: the input layer's key name (character_keys.BACKEND_CODE)
    codes: tuple = ()       # every layout code the item is on
    role: str = None        # role_conflict: the job the key already has
    text: str = ""

    def to_json(self):
        d = asdict(self)
        d["codes"] = list(self.codes)
        d["keys"] = [key_text(c) for c in self.codes]
        return d


def _codes(items, cat, want, order):
    rank = {c: n for n, c in enumerate(order)}
    found = [c for c, i in items.items() if want(live(i, cat))]
    return tuple(sorted(found, key=lambda c: (rank.get(c, len(rank)), c)))


def _one_key(item, name, codes, roles, what, ok_text):
    """The state of an item found on exactly `codes` (the shared rule of the skill and the MP potion)."""
    if not codes:
        return Lookup(NOT_MAPPED, item, name, text=f"{name} is not on a key yet - put it on a key in Keyboard Mapping.")
    if len(codes) > 1:
        return Lookup(SEVERAL, item, name, codes=codes,
                      text=f"{what} on several keys ({_list(codes)}). The bot does not guess which one is meant: "
                           f"leave it on one key in Keyboard Mapping.")
    c = codes[0]
    role = role_keys(roles).get(c)
    if role:
        return Lookup(ROLE_CONFLICT, item, name, codes=codes, role=role,
                      text=f"{name} is on {key_text(c)}, which is {role}. Give it a key of its own in Keyboard Mapping.")
    if c not in PRESSABLE:
        return Lookup(UNPRESSABLE, item, name, codes=codes,
                      text=f"{name} is on {key_text(c)}, a key the bot cannot press. In Keyboard Mapping, put it on "
                           f"one the bot can press: {PRESSABLE_TEXT}.")
    key = next(k for k, v in CK.BACKEND_CODE.items() if v == c)
    return Lookup(OK, item, name, key=key, codes=codes, text=ok_text.format(name=name, key=key_text(c)))


def _skill_lookup(cfg, prof, cat, keys, order):
    if not cfg.enabled or not cfg.skill:
        return Lookup(OFF)
    x = live(cfg.skill, cat)
    if x is None:
        return Lookup(UNKNOWN, cfg.skill, text="The combat skill chosen earlier is no longer in the item list - choose "
                                               f"it again on {FARMING}.")
    e = prof.entry(x.id)
    if e is None or e["category"] != "attack_skill":
        why = f" {prof.note}" if prof.note else ""
        return Lookup(NOT_ATTACK_SKILL, x.id, x.name,
                      text=f"{x.name} is not a combat skill the bot knows - choose another on {FARMING}.{why}")
    if keys.unreadable:
        return Lookup(KEYS_UNREADABLE, x.id, x.name, text=CK.USER_TEXT + ".")
    codes = _codes(keys.items, cat, lambda y: y is not None and y.id == x.id, order)
    return _one_key(x.id, x.name, codes, keys.roles, x.name + " is", "{name} on key {key} is saved.")


def skill_use_text():
    """0.1.6 C2: USED_TEXT on an ok key only while an app run may press the skill (app_config.skill_live: the live
    constant AND the run authorization naming it; pre-flip item 2); NOT_USED_YET otherwise."""
    from .smart_patrol import app_config
    return USED_TEXT if app_config.skill_live() else NOT_USED_YET


def mp_use_text(switch=None):
    """0.1.6 C2: MP_USED on an ok key only while an app run may drink it (app_config.mp_live: the live constant AND
    the run authorization naming it; pre-flip item 2); MP_NOT_USED otherwise. 0.1.6 settings: switch is the saved MP
    potion switch (combat.json "mp_potions"; None: not considered, the C2 text); False with a live MP capability gives
    MP_SWITCHED_OFF - a run drinks no MP potion then (assembly.combat_extras)."""
    from .smart_patrol import app_config
    if not app_config.mp_live():
        return MP_NOT_USED
    return MP_SWITCHED_OFF if switch is False else MP_USED


def jump_use_text():
    """0.1.6 C3: JUMP_USED only while an app run may jump-attack (app_config.jump_live: JUMP_ATTACK_LIVE_APPROVED AND
    the run authorization naming "jump_attack"; never the constant alone); JUMP_NOT_USED otherwise."""
    from .smart_patrol import app_config
    return JUMP_USED if app_config.jump_live() else JUMP_NOT_USED


def jump_attack_text():
    """0.1.6 C3 / settings: the readiness text of jump attacks switched on (no kind names), ending with
    jump_use_text()."""
    return f"Jump attacks: on. {jump_use_text()}"


def jump_page_text(on):
    """0.1.6 settings: the Farming page's line under the one "Jump attacks" switch - switched on: jump_use_text();
    switched off: JUMP_NOT_USED while an app run may not jump-attack, else JUMP_OFF (never JUMP_USED while off)."""
    if on:
        return jump_use_text()
    return JUMP_OFF if jump_use_text() == JUMP_USED else JUMP_NOT_USED


def skill_lookup(cfg, prof, cat, keys, order=()):
    """The Lookup of the selected skill (module docstring). cfg: Config; prof: combat_profile.Profile; cat: the item
    Catalog; keys: KeysView; order: the layout's codes (the listing order of several keys). Every text but "off" ends
    with NOT_USED_YET (0.1.6 C2: while an app run may not press the skill, skill_use_text; when it may, an ok key ends
    with USED_TEXT and a problem with "the bot uses your Attack key", never USED_TEXT)."""
    r = _skill_lookup(cfg, prof, cat, keys, order)
    if r.state == OFF:
        return r
    end = skill_use_text()
    if end != NOT_USED_YET and r.state != OK:
        end = NOT_USED_NOW
    return replace(r, text=f"{r.text} {end}")


def mp_potion_lookup(cat, keys, order=(), switch=None):
    """The Lookup of the MP potion key: the key(s) whose item suggests "mp_potion". Lookup only - MP potions stay off
    (app_config.MP_NOTE) and nothing uses it: every text ends with MP_NOT_USED (0.1.6 C2: while an app run may not
    drink it, mp_use_text; when it may, an ok key ends with MP_USED and any other state with MP_NOT_USED_NOW). 0.1.6
    settings: switch (the saved MP potion switch, mp_use_text) False ends every text with MP_SWITCHED_OFF."""
    r = _mp_potion_lookup(cat, keys, order)
    end = mp_use_text(switch)
    if end == MP_USED and r.state != OK:
        end = MP_NOT_USED_NOW
    return replace(r, text=f"{r.text} {end}")


def _mp_potion_lookup(cat, keys, order):
    if keys.unreadable:
        return Lookup(KEYS_UNREADABLE, text=CK.USER_TEXT + ".")
    codes = _codes(keys.items, cat, lambda y: y is not None and y.suggests == "mp_potion", order)
    if not codes:
        return Lookup(NOT_MAPPED, text="No MP potion is on a key.")
    names = sorted({live(keys.items[c], cat).name for c in codes})
    name = names[0] if len(names) == 1 else "MP potions"
    item = live(keys.items[codes[0]], cat).id if len(codes) == 1 else None
    return _one_key(item, name, codes, keys.roles, "MP potions are", "{name} on key {key}.")


# ------------------------------------------------------------------------------------------ the range
@dataclass(frozen=True)
class Range:
    """`source` is the kind shown in the short text; `basis` the profile's whole labels of the parts it adds up (where
    each number comes from)."""
    value: float
    source: str
    note: str = ""
    basis: tuple = ()

    @property
    def text(self):
        return f"{'about ' if self.source == 'estimate' else ''}{self.value:g} px ({self.source})"

    def to_json(self):
        return {"value": self.value, "source": self.source, "note": self.note, "text": self.text,
                "basis": list(self.basis)}


def skill_range(prof, skill, passive_level):
    """The Range of attack skill `skill` (a canonical id) at passive level `passive_level`: base + the passive's bonus.
    One part keeps its kind; two parts keep it only when both are data or both built-in, else the sum is an estimate
    (derived). A level the data lacks, or no level, gives the base only, with a note. None when the profile has no
    range for it."""
    from . import combat_profile as P
    e = prof.entry(skill)
    base = P.value(e, "range_px")
    if base is None:
        return None
    pid, pe = prof.passive_of(skill)
    b = (f"base: {base.label}",)
    if pe is None:
        return Range(base.value, base.source, basis=b)
    if passive_level is None:
        return Range(base.value, base.source, f"{pe['name']} level not set: the base range only.", b)
    if passive_level == 0:
        return Range(base.value, base.source, basis=b)
    bonus = P.per_level(pe, "range_bonus_px", passive_level)
    if bonus is None:
        return Range(base.value, base.source, f"{pe['name']} level {passive_level}: its range bonus is not in the bot's "
                                              f"data yet, so only the base range is shown.", b)
    # only data + data and built-in + built-in keep their kind; anything else (measured + measured among them) is derived
    src = base.source if base.source == bonus.source and base.source in ("data", "built-in") else "estimate"
    return Range(base.value + bonus.value, src, basis=(*b, f"{pe['name']} {passive_level}: {bonus.label}"))


def range_table(prof, skill):
    """[{level, value, source, note, text, basis}] for "not set" (level None) and levels 0..max of the skill's passive (one
    row, level None, without a passive): what the page shows for each choice of the level selector."""
    pid, pe = prof.passive_of(skill)
    levels = [None] if pe is None else [None, *range(0, prof.max_level(pid) + 1)]
    out = []
    for lv in levels:
        r = skill_range(prof, skill, lv)
        if r is not None:
            out.append({"level": lv, **r.to_json()})
    return out


# ------------------------------------------------------------------------------------------ the save request
def check_args(a, prof, cat):
    """The Config of a combat.save request ({skill, enabled, passive_level}, exactly; 0.1.6 C3: optionally also
    "jump_attack", a list of kinds - [] switches them off, any kind switches them on (a run uses every kind);
    without it save keeps the saved setting; 0.1.6 settings:
    optionally also "mp_potions", true or false - without it save keeps the saved switch; 0.1.6 key scope P2:
    optionally also "mp_potion_pct", the character's MP potion level, a whole number from 1 to 95 - without it save
    keeps the saved level), the skill stored by its canonical id; raises character_keys.Refusal."""
    if not isinstance(a, dict) or set(a) - OPTIONAL_FIELDS != set(ARGS):
        raise CK.Refusal("args", f"expected exactly {list(ARGS)} (and optionally {JUMP_FIELD!r}, {MP_FIELD!r}, "
                                 f"{MP_PCT_FIELD!r})")
    jump = mp = pct = None
    if JUMP_FIELD in a:
        jump, why = _jump_kinds(a[JUMP_FIELD])
        if why is not None:
            raise CK.Refusal("args", f"jump attacks: {why}")
    if MP_FIELD in a:
        if type(a[MP_FIELD]) is not bool:
            raise CK.Refusal("args", "MP potions must be true or false")
        mp = a[MP_FIELD]
    if MP_PCT_FIELD in a:
        if not mp_pct_ok(a[MP_PCT_FIELD]):
            raise CK.Refusal("args", f"the MP potion level must be a whole number from {MP_PCT_MIN} to {MP_PCT_MAX} %")
        pct = a[MP_PCT_FIELD]
    return replace(_check_skill(a, prof, cat), jump_attack=jump, mp_potions=mp, mp_potion_pct=pct)


def _check_skill(a, prof, cat):
    skill, on, level = a["skill"], a["enabled"], a["passive_level"]
    if not isinstance(on, bool):
        raise CK.Refusal("args", "enabled must be true or false")
    if not _level_ok(level):
        raise CK.Refusal("args", "the passive level must be a whole number or null")
    if skill is None:
        if on:
            raise CK.Refusal("no_skill", "choose a combat skill before switching it on")
        if level is not None:
            raise CK.Refusal("args", "no passive level without a skill")
        return NONE
    x = live(skill, cat) if isinstance(skill, str) else None
    if x is None:
        raise CK.Refusal("unknown", f"{skill!r} is not in the item list")
    e = prof.entry(x.id)
    if e is None or e["category"] != "attack_skill":
        raise CK.Refusal("not_attack_skill", f"{x.name} is not a combat skill the bot knows")
    pid, pe = prof.passive_of(x.id)
    if pe is None and level is not None:
        raise CK.Refusal("args", f"{x.name} has no passive level")
    if pe is not None and level is not None and level > prof.max_level(pid):
        raise CK.Refusal("args", f"{pe['name']} goes from 0 to {prof.max_level(pid)}")
    return Config(x.id, on, level)


# ------------------------------------------------------------------------------------------ the page and readiness
def _choice(prof, cat, keys, order, sid):
    x = live(sid, cat)
    if x is None:
        return None
    codes = _codes(keys.items, cat, lambda y: y is not None and y.id == x.id, order) if not keys.unreadable else ()
    where = (f"key {key_text(codes[0])}" if len(codes) == 1 else f"keys {_list(codes)}" if codes else "not on a key")
    pid, pe = prof.passive_of(x.id)
    return {"id": x.id, "name": x.name, "label": f"{x.name} - {where}", "mapped": bool(codes),
            "passive": None if pe is None else {"id": pid, "name": pe["name"], "max": prof.max_level(pid)},
            "ranges": range_table(prof, x.id)}


def page(data_root, prof, cat, order=()):
    """The Farming page's "Combat skill" data: the saved setting (and the note of a file that cannot be read), its
    lookup, the choices (the profile's attack skills that are on a key, plus the saved one), the basic attack's range
    (INV-79: "Range: automatic") and the MP potion lookup. Read only. 0.1.6 settings: also the one jump attack switch
    ("jump_attacks", jump_on: true by default, false when switched off or the file cannot be used) and its line
    ("jump_text", jump_page_text), the MP potion switch ("mp_potions") and the live texts ("jump_use_text",
    "mp_use_text": what an app run does with them now, never the constants alone). 0.1.6 Farming UI: also
    "skill_use_text" (skill_use_text), the same for the combat skill, sent with or without a saved skill (the status of
    no saved skill is "off" with no text). 0.1.6 key scope P2: also "mp_potion_pct", the character's saved MP potion
    level, or None (none saved: a run uses the Smart Patrol map's level, which the page shows from
    page_data.smart_patrol's "mp_pct", the fallback)."""
    from . import combat_profile as P
    cfg, note = read(data_root)
    keys = read_keys(data_root)
    look = skill_lookup(Config(cfg.skill, True, cfg.passive_level), prof, cat, keys, order) if cfg.skill else Lookup(OFF)
    choices = []
    for sid in prof.attack_skills():
        c = _choice(prof, cat, keys, order, sid)
        if c is not None and (c["mapped"] or (look.item == c["id"])):
            choices.append(c)
    basic = P.value(prof.entry(P.BASIC), "range_px")
    rng = skill_range(prof, look.item, cfg.passive_level) if look.item and prof.entry(look.item) else None
    x = live(cfg.skill, cat)                            # an alias: its canonical id, as the choices carry it
    out = {"skill": x.id if x is not None else cfg.skill, "enabled": cfg.enabled, "passive_level": cfg.passive_level,
           "note": note,
           "profile_note": prof.note, "status": look.to_json(), "choices": choices,
           "range": None if rng is None else rng.to_json(),
           "basic": None if basic is None else {"value": basic.value, "source": basic.source, "label": basic.label},
           "mp_potion": mp_potion_lookup(cat, keys, order, switch=cfg.mp_potions is True).to_json(),
           "jump_attacks": jump_on(cfg, note), "jump_text": jump_page_text(jump_on(cfg, note)),
           "skill_use_text": skill_use_text(), "jump_use_text": jump_use_text(), "mp_potions": cfg.mp_potions is True,
           "mp_use_text": mp_use_text(cfg.mp_potions is True), "mp_potion_pct": cfg.mp_potion_pct}
    return out


def status(data_root, prof, cat, order=()):
    """(Config, note, Lookup, Range or None, MP potion Lookup) for the readiness line."""
    cfg, note = read(data_root)
    keys = read_keys(data_root)
    look = skill_lookup(cfg, prof, cat, keys, order)
    rng = skill_range(prof, look.item, cfg.passive_level) if look.item and prof.entry(look.item) else None
    return cfg, note, look, rng, mp_potion_lookup(cat, keys, order, switch=cfg.mp_potions is True)
