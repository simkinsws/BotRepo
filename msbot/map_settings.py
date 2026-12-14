"""Map architecture step 5: OPTIONAL per-map settings keyed by the client-scoped catalog map id.

<data>/map_settings/<map id>/farm.json - the existing FarmConfig format (farming edges, keys, attack values, the learned
minimap scale, tuning). The data folder is already client-scoped (data_lab = Cosmic lab); only the lab launcher, which
knows the catalog identity, uses it - the Classic data (data_maps, data/) is never written.

Optional by design: recognition and display never need it, and nothing is written until the user saves something for
that map. Until then the values come from the legacy set-up (read only, never changed):
- a map whose set-up is LINKED to it (pack_links.json, e.g. HHG I): that set-up's farm.json as it is (edges included);
- a map opened with the shared Unknown-map set-up (e.g. Mushroom Garden): its farm.json WITHOUT the map-specific values
  (edges, learned minimap scale), so another map's edges are never used here.
This is not a map pack: no title, no monsters, no metadata - only the user's own values for that map.
"""
import json
import logging
import time
from dataclasses import replace
from pathlib import Path

from .farm.config import FarmConfig, load_farm, save_farm

log = logging.getLogger("msbot.map_settings")
MAP_SPECIFIC = ("left_bound", "right_bound", "left_bound_y", "right_bound_y", "screen_px_per_minimap_px",
                "scale_samples")
# W1 fix round item 10 (review M-1, owner option A): whether the keys in the map's farm.json were CONFIRMED. save() is
# the one writer of map settings (Save farm settings and the edges through FarmPanel._save_cfg, the automatic map-scale
# save through it too, the HP potion setting FarmPanel.save_sp_potion): none of them is a keys confirmation - that is
# Keyboard Mapping's Save (the character keys file). So a farm.json this version CREATES gets keys_confirmed: false,
# and a rewrite keeps the field exactly as it was, or keeps it absent: a file an earlier version wrote has no field and
# stays valid. readiness counts map settings as saved keys only when the field is absent or true (keys_confirmed()).
KEYS_CONFIRMED = "keys_confirmed"


def root(user_store):
    return Path(user_store.root) / "map_settings"


def folder(user_store, map_id):
    return root(user_store) / str(map_id)


def exists(user_store, map_id):
    return (folder(user_store, map_id) / "farm.json").is_file()


def load(user_store, map_id, legacy_dir=None, legacy_is_shared=False):
    """(FarmConfig, source) - source: 'map settings' | 'linked set-up (read only)' | 'shared set-up without map
    values' | 'defaults'. Never writes."""
    if exists(user_store, map_id):
        return load_farm(folder(user_store, map_id)), "map settings"
    if legacy_dir is not None and (Path(legacy_dir) / "farm.json").is_file():
        cfg = load_farm(legacy_dir)
        if legacy_is_shared:
            defaults = FarmConfig()
            return replace(cfg, **{k: getattr(defaults, k) for k in MAP_SPECIFIC}), "shared set-up without map values"
        return cfg, "linked set-up (read only)"
    return FarmConfig(), "defaults"


def _read(d):
    """The map's farm.json as a dict, or None when it cannot be read as one."""
    try:
        raw = json.loads((Path(d) / "farm.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def keys_confirmed(user_store, map_id):
    """True when the map's farm.json has no keys_confirmed field (written by an earlier version: its keys stay valid)
    or has it true; False when it is false or anything else, or when the file cannot be read (fails closed). Only
    asked for a map whose settings exist (load's source 'map settings')."""
    raw = _read(folder(user_store, map_id))
    return raw is not None and raw.get(KEYS_CONFIRMED, True) is True


def save(user_store, map_id, cfg, source=None):
    """Write the map's settings (atomic, existing FarmConfig format); records where the first values came from.
    keys_confirmed (KEYS_CONFIRMED): false on a file created here; a rewrite keeps the field as it was or keeps it
    absent; an existing file that cannot be read gets false (fails closed)."""
    d = folder(user_store, map_id)
    first = not exists(user_store, map_id)
    old = None if first else _read(d)
    keep = ({KEYS_CONFIRMED: False} if first or old is None
            else {KEYS_CONFIRMED: old[KEYS_CONFIRMED]} if KEYS_CONFIRMED in old else {})
    save_farm(d, cfg, keep)
    if first:
        (d / "source.json").write_text(json.dumps({"created": time.time(), "from": source}, indent=2), encoding="utf-8")
        log.info("map settings for %s created (first values from: %s)", map_id, source)
    return d


LINKED_SETUP_CLIENTS = ("cosmic",)


def linked_dir(user_store, client, map_id, links_root=None):
    """The legacy set-up folder LINKED to (client, map_id) in pack_links.json, if it has a farm.json, else None.
    Cosmic only (0.1.7 C3): a Classic link gives the map's identity (title, pack) only. A legacy set-up's map values
    (edges, learned minimap scale) are not known to be the Classic client's, so a Classic id never reads them (before
    0.1.7 no Classic link existed, so nothing changes)."""
    if client not in LINKED_SETUP_CLIENTS:
        return None
    from . import geometry_catalog as GC
    links = GC.pack_links(links_root) if links_root is not None else GC.pack_links()
    for pack, l in links.items():
        d = Path(user_store.profiles_dir) / pack
        if l.get(client) == str(map_id) and (d / "farm.json").is_file():
            return d
    return None


def peek(user_store, client, map_id, links_root=None):
    """READ ONLY: (FarmConfig, source) of the values `map_id` would get if the bot were opened for it - the map's own
    settings, else its linked set-up, else defaults for the map values. Used to DISPLAY another map's values; it never
    changes the active configuration."""
    d = None if exists(user_store, map_id) else linked_dir(user_store, client, map_id, links_root)
    cfg, src = load(user_store, map_id, d)
    return cfg, ("no saved values for this map - defaults" if src == "defaults" else src)

