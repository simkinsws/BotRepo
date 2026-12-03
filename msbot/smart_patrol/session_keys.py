"""The EFFECTIVE key configuration of a Smart Patrol session (2026-12-03) - one source for the session, its key-release
guard and the lab batch supervisor, so the three can never drift apart.

A session presses keys from two configurations:
  - the executor's (msbot.smart_patrol.executor.ExecConfig): walks, rope up / down, jumps;
  - the farm settings (msbot.farm.config.FarmConfig), through the farm loop's own steps: attack bursts and the turn
    taps before them (key_attack, key_left, key_right), and HP / MP potions (hp_potion_key, mp_potion_key).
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


def session_keys(exec_cfg, farm_cfg, combat=False, potions=False):
    """Every key a session with these configurations can press (sorted)."""
    keys = executor_keys(exec_cfg)
    if combat:                                       # the farm loop's attack step: bursts and the turn taps before them
        keys |= {farm_cfg.key_attack, farm_cfg.key_left, farm_cfg.key_right}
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
    if potions:
        taken = executor_keys(exec_cfg) | {farm_cfg.key_attack, exec_cfg.key_attack}
        for name, k in (("HP", farm_cfg.hp_potion_key), ("MP", farm_cfg.mp_potion_key)):
            if k and k in taken:
                out.append(f"{name} potion key {k!r} is also a movement, jump or attack key")
        if not (farm_cfg.hp_potion_key or farm_cfg.mp_potion_key):
            out.append("no potion key is set")
    return out


def with_potions(farm_cfg, settings):
    """farm_cfg with the potion fields (keys, levels, timing) taken from `settings` - nothing else changes."""
    return replace(farm_cfg, **{f: getattr(settings, f) for f in POTION_FIELDS})


def _farm_files(lab_root):
    root = Path(lab_root)
    yield from sorted((root / "map_settings").glob("*/farm.json"))
    yield from sorted((root / "profiles").glob("*/farm.json"))


def release_keys_lab(lab_root, exec_cfg=None):
    """What the key-release guard and the batch supervisor release: the executor's keys, its attack key, and every
    attack, turn and potion key set in any lab farm settings (map settings and set-up profiles). Unreadable files are
    skipped - the executor's keys are always in the list."""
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
    return sorted(k for k in keys if k in SCAN)
