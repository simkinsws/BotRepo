"""The EFFECTIVE key configuration of a Smart Patrol session (2026-12-03) - one source for the session, its key-release
guard and the lab batch supervisor, so the three can never drift apart.

A session presses keys from two configurations:
  - the executor's (msbot.smart_patrol.executor.ExecConfig): walks, rope up / down, jumps;
  - the farm settings (msbot.farm.config.FarmConfig), through the farm loop's own steps: attack bursts and the turn
    taps before them (key_attack, key_left, key_right), and HP / MP potions (hp_potion_key, mp_potion_key);
  - 0.1.6 C2 (M6.2): the combat skill's key (ExecConfig.skill.key), pressed by the same attack step instead of
    key_attack - only in a combat session with a resolved skill (assembly.combat_extras, SKILL_ATTACK_LIVE_APPROVED).
session_keys() is exactly what one configuration can press. release_keys_lab() is the superset the guard and the
supervisor release: every key ANY lab session configuration could press (key-ups are harmless and never gated).
problems() names every inconsistency between the two configurations; a session with a problem must not use the
features concerned (fail closed). Nothing here sends a key."""
import json
from dataclasses import fields, replace
from pathlib import Path

from ..farm.config import FarmConfig
from ..farm.input import SCAN

POTION_FIELDS = tuple(f.name for f in fields(FarmConfig) if "potion" in f.name)


def executor_keys(exec_cfg):
    return {exec_cfg.key_left, exec_cfg.key_right, exec_cfg.key_up, exec_cfg.key_down, exec_cfg.key_jump}


def skill_key(exec_cfg, combat=False):
    """0.1.6 C2: the combat skill's key a session can press (None: no skill, or not a combat session)."""
    sk = getattr(exec_cfg, "skill", None)
    return sk.key if combat and sk is not None else None


def session_keys(exec_cfg, farm_cfg, combat=False, potions=False):
    """Every key a session with these configurations can press (sorted)."""
    keys = executor_keys(exec_cfg)
    if combat:                                       # the farm loop's attack step: bursts and the turn taps before them
        keys |= {farm_cfg.key_attack, farm_cfg.key_left, farm_cfg.key_right}
        if skill_key(exec_cfg, combat):              # 0.1.6 C2: the same step with the combat skill's key
            keys.add(skill_key(exec_cfg, combat))
    if potions:
        keys |= {k for k in (farm_cfg.hp_potion_key, farm_cfg.mp_potion_key) if k}
    return sorted(keys)


def problems(exec_cfg, farm_cfg, combat=False, potions=False):
    """Inconsistencies between the executor's and the farm configuration for the features in use (empty = none)."""
    out = []
    try:
        farm_cfg.validate()
    except ValueError as e:
        out.append(f"farm settings: {e}")
    unknown = [k for k in session_keys(exec_cfg, farm_cfg, combat, potions) if k not in SCAN]
    if unknown:
        out.append(f"keys without a scan code: {unknown}")
    if combat:
        if (farm_cfg.key_left, farm_cfg.key_right) != (exec_cfg.key_left, exec_cfg.key_right):
            out.append(f"turn-tap keys {farm_cfg.key_left}/{farm_cfg.key_right} differ from the walk keys "
                       f"{exec_cfg.key_left}/{exec_cfg.key_right}")
        if farm_cfg.key_attack != exec_cfg.key_attack:
            out.append(f"attack key {farm_cfg.key_attack!r} differs from the executor's {exec_cfg.key_attack!r}")
        if farm_cfg.key_attack in executor_keys(exec_cfg):
            out.append(f"attack key {farm_cfg.key_attack!r} is also a movement or jump key")
        out += skill_problems(exec_cfg, farm_cfg)
    if potions:
        taken = executor_keys(exec_cfg) | {farm_cfg.key_attack, exec_cfg.key_attack}
        for name, k in (("HP", farm_cfg.hp_potion_key), ("MP", farm_cfg.mp_potion_key)):
            if k and k in taken:
                out.append(f"{name} potion key {k!r} is also a movement, jump or attack key")
        if not (farm_cfg.hp_potion_key or farm_cfg.mp_potion_key):
            out.append("no potion key is set")
    return out


def skill_problems(exec_cfg, farm_cfg):
    """0.1.6 C2: why the combat skill's key cannot be pressed in this configuration (empty = none, or no skill): it
    needs a scan code and must not be a movement, jump, basic attack or potion key."""
    k = skill_key(exec_cfg, True)
    if not k:
        return []
    out = []
    if k not in SCAN:
        out.append(f"combat skill key {k!r} has no scan code")
    if k in executor_keys(exec_cfg) or k in (farm_cfg.key_left, farm_cfg.key_right):
        out.append(f"combat skill key {k!r} is also a movement or jump key")
    if k in (farm_cfg.key_attack, exec_cfg.key_attack):
        out.append(f"combat skill key {k!r} is also the basic attack key")
    if k in (farm_cfg.hp_potion_key, farm_cfg.mp_potion_key):
        out.append(f"combat skill key {k!r} is also a potion key")
    return out


def with_potions(farm_cfg, settings):
    """farm_cfg with the potion fields (keys, levels, timing) taken from `settings` - nothing else changes."""
    return replace(farm_cfg, **{f: getattr(settings, f) for f in POTION_FIELDS})


def configuration_report(store, map_id, attack_key=None):
    """What the lab has CONFIGURED for this map's combat and potions, and what is still missing - read-only, from the
    map's saved settings (msbot.map_settings); nothing is assumed or filled in. 'missing' lists the details only the
    user can give; 'to confirm' lists values the session would use that nobody has confirmed for this map.
    K-5 (Keyboard Mapping): while the character's keys file is in force its role keys are reported (source "character
    keys"); attack_key: the key the session presses (None: the executor's default, the lab tool's call)."""
    from .. import character_keys as CK
    from .. import map_settings as MS
    from .executor import ExecConfig
    try:
        saved, src = MS.load(store, map_id)
    except Exception as e:
        return dict(map=str(map_id), source=f"unreadable ({type(e).__name__}: {e})", missing=["readable map settings"],
                    to_confirm=[])
    try:
        roles = CK.roles(store)
    except CK.CharacterKeysError as e:
        return dict(map=str(map_id), source=f"character keys unreadable ({type(e).__name__}: {e})",
                    missing=["a readable character keys file (Keyboard Mapping)"], to_confirm=[])
    if roles is not None:
        saved, src = CK.apply(saved, roles), CK.SOURCE
    pressed = ExecConfig().key_attack if attack_key is None else attack_key
    d, missing, confirm = FarmConfig(), [], []
    if src not in ("map settings", CK.SOURCE):
        confirm.append(f"attack key {d.key_attack!r} (default; no settings saved for this map) is the character's "
                       f"basic attack key")
    elif saved.key_attack != pressed:
        whose = "the map's settings say" if src == "map settings" else "the character's keys say"
        missing.append(f"one attack key: {whose} {saved.key_attack!r}, the session presses {pressed!r}")
    optional = []
    if not saved.hp_potion_key:
        missing.append(f"for potions: the HP potion key (one of the potion key names) and its level, above the "
                       f"{saved.min_hp_pct:.0f} % safety stop")
    if not saved.mp_potion_key:
        optional.append("MP potion key and level (MP potions can stay off)")
    if saved.hp_potion_key or saved.mp_potion_key:
        confirm.append(f"potion effect assumptions: a rise of {saved.potion_rise_pct} % within "
                       f"{saved.potion_check_s} s counts as taken (unvalidated on live gameplay)")
    # W1 fix round item 10 (M-1): the map's settings confirm the keys only when they say so or predate the field
    # (map_settings.keys_confirmed); the character's keys file is Keyboard Mapping's Save, a confirmation itself
    confirmed = src == CK.SOURCE or (src == "map settings" and MS.keys_confirmed(store, map_id))
    return dict(map=str(map_id), source=src, keys_confirmed=confirmed,
                attack_key=saved.key_attack if src in ("map settings", CK.SOURCE) else None,
                hp_potion=(saved.hp_potion_key or None, saved.hp_potion_pct if saved.hp_potion_key else None),
                mp_potion=(saved.mp_potion_key or None, saved.mp_potion_pct if saved.mp_potion_key else None),
                missing=missing, optional=optional, to_confirm=confirm)


def _farm_files(lab_root):
    root = Path(lab_root)
    yield from sorted((root / "map_settings").glob("*/farm.json"))
    yield from sorted((root / "profiles").glob("*/farm.json"))


def release_keys_lab(lab_root, exec_cfg=None):
    """What the key-release guard and the batch supervisor release: the executor's keys, its attack key, every
    attack, turn and potion key set in any lab farm settings (map settings and set-up profiles) and the character's
    role keys (K-6, msbot.character_keys). Unreadable files are skipped - the executor's keys are always in the list.
    0.1.6 C2: plus the character's combat skill key and Keyboard Mapping MP potion key, each only while its live
    constant (skill.py) is True - exactly when a session can press it (skill.resolve_skill / resolve_mp_potion)."""
    from .. import character_keys as CK
    from .executor import ExecConfig
    x = exec_cfg or ExecConfig()
    d = FarmConfig()
    keys = executor_keys(x) | {x.key_attack, d.key_attack, d.key_left, d.key_right}
    for f in _farm_files(lab_root):
        try:
            v = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        keys |= {v.get(k) for k in ("key_attack", "key_left", "key_right", "hp_potion_key", "mp_potion_key")
                 if isinstance(v.get(k), str) and v.get(k)}
    try:
        roles = CK.roles_in(lab_root)
    except CK.CharacterKeysError:                    # unreadable: skipped like a farm file (every Start refuses anyway)
        roles = None
    if roles is not None:
        keys |= {k for k in (roles.attack_key, roles.hp_potion_key) if k}
    from . import skill as SKILL
    if SKILL.skill_live():
        spec, _ = SKILL.resolve_skill(lab_root)
        if spec is not None:
            keys.add(spec.key)
    if SKILL.mp_live():
        mp, _ = SKILL.resolve_mp_potion(lab_root)
        if mp:
            keys.add(mp)
    return sorted(k for k in keys if k in SCAN)
