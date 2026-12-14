"""Map architecture step 4: ONE character profile per data folder, independent of maps and map packs.

The data folder is already client-scoped (data_lab = Cosmic lab, data_maps = Classic map library; the old data/ of
run.cmd is never touched). Layout: <data>/character/ is a ConfigStore whose only profile, "character", holds the
character templates (character_left / _right / _name), the CharacterConfig (feet offset, method, thresholds, name tag
offsets), the HP/MP bars (vitals), the minimap settings and monster_interval_s - written by the same save_profile code
as every map profile (character.json = fingerprint + calibration time). Before a different character is stored, the
previous one is copied to <data>/character/backups/<time>/. migration.json records where the first profile came from
and every OTHER character found in the map setups (conflicts: kept untouched, never overwritten, reported).
"""
import base64
import json
import logging
import shutil
import time
from dataclasses import replace
from pathlib import Path

import cv2

from .config import LEGACY_CLIENT, PROVENANCE, ConfigStore, Profile, character_fingerprint

log = logging.getLogger("msbot.character")
NAME = "character"
REFS = ("character_left", "character_right", "character_name")


def root(user_store):
    return Path(user_store.root) / "character"


def enabled(user_store):
    """True once the map-library launcher set this data folder up (the classic run.cmd data/ never is)."""
    return root(user_store).is_dir()


def store(user_store):
    return ConfigStore(root(user_store))


def is_store(s):
    return isinstance(s, ConfigStore) and Path(s.root).name == "character"


def load(user_store):
    """The saved character profile, or None."""
    if not enabled(user_store):
        return None
    cs = store(user_store)
    if NAME not in cs.list_profiles():
        return None
    p, _ = cs.load_profile(NAME)
    return p if character_fingerprint(p) is not None else None


def character_only(p):
    """The map-independent part of a profile (no monsters)."""
    return Profile(name=NAME, character=p.character, minimap=p.minimap, vitals=p.vitals,
                   monster_interval_s=p.monster_interval_s, clients=p.clients,
                   templates={k: v for k, v in p.templates.items() if k.startswith("character_")})


def save(user_store, p, character_time=None, reason="saved"):
    """Store the character of profile p. Unchanged -> False (nothing written). A different stored character is
    backed up first. Returns True when written.
    INV-78 (review MAJOR 1): the head records (config.PROVENANCE) are not part of the fingerprint, so a change of ONLY
    them (e.g. the feet clicked again at the same offset after a new head) is written too, without a backup (the
    calibration itself is unchanged, and so is its calibration time)."""
    fp = character_fingerprint(p)
    if fp is None:
        return False
    cs, d = store(user_store), root(user_store)
    old = load(user_store)
    if old is not None and character_fingerprint(old) == fp:
        if all(getattr(old.character, k, "") == getattr(p.character, k, "") for k in PROVENANCE):
            return False
        cs.save_profile(replace(character_only(p), name=NAME), character_time=character_time)
        log.info("character profile: head records updated (fingerprint %s unchanged)", fp[:8])
        return True
    if old is not None:
        bak = d / "backups" / time.strftime("%Y%m%d-%H%M%S")
        n = 1
        while bak.exists():
            bak = bak.with_name(f"{bak.name.split('_')[0]}_{n}"); n += 1
        shutil.copytree(cs.profiles_dir / NAME, bak)
        log.info("character profile: previous version backed up to %s", bak.relative_to(Path(user_store.root)))
    d.mkdir(parents=True, exist_ok=True)
    cs.save_profile(replace(character_only(p), name=NAME), character_time=character_time)
    log.info("character profile %s (%s, fingerprint %s)", reason, d.relative_to(Path(user_store.root).parent), fp[:8])
    return True


def save_from_window(user_store, p):
    """After the user saved a set-up (Calibrate -> save, or Save setup): keep the character profile in step."""
    if not enabled(user_store) or character_fingerprint(p) is None:
        return False
    return save(user_store, p, reason="updated from the saved set-up")


def plan_migration(user_store, old_store=None):
    """(source (store, profile) or None, report dict) - what migrate() would do. Nothing is written."""
    from . import maplib
    found = []
    for name in user_store.list_profiles():
        pr, _ = user_store.load_profile(name)
        fp = character_fingerprint(pr)
        if fp is not None:
            found.append({"profile": name, "fingerprint": fp, "calibrated": user_store.character_time(name)})
    src = maplib.find_character_source(user_store, old_store, use_character_profile=False)
    chosen = character_fingerprint(src[1]) if src is not None else None
    report = {"created": time.time(),
              "source": None if src is None else {"profile": src[1].name,
                                                  "folder": "old data folder" if src[0] is not user_store else "map setup",
                                                  "fingerprint": chosen},
              "conflicts": [f for f in found if f["fingerprint"] != chosen],
              "rule": "newest calibrated character (as before); other characters are kept in their map setups"}
    return src, report


def migrate(user_store, old_store=None):
    """First start of this version: create <data>/character/ from the newest calibrated character. Idempotent; never
    changes a map setup. Returns the report (also in migration.json)."""
    d = root(user_store); mf = d / "migration.json"
    if load(user_store) is not None:
        return json.loads(mf.read_text(encoding="utf-8")) if mf.is_file() else {"source": None, "conflicts": []}
    src, report = plan_migration(user_store, old_store)
    d.mkdir(parents=True, exist_ok=True)
    if src is not None:
        t = src[0].character_time(src[1].name) if src[0] is user_store else None
        save(user_store, src[1], character_time=t, reason=f"created from '{src[1].name}'")
    mf.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if report["conflicts"]:
        log.warning("character profile: %d other character calibration(s) found in map setups (%s) - kept there, "
                    "not used; recalibrate if the wrong one was chosen", len(report["conflicts"]),
                    ", ".join(c["profile"] for c in report["conflicts"]))
    return report


def _thumb(img):
    ok, buf = cv2.imencode(".png", img)
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode() if ok else None


_cache = {}


def status(user_store, current=None):
    """JSON-safe summary for React (cached by the files' modification times)."""
    d = root(user_store); meta = d / "profiles" / NAME / "character.json"; mf = d / "migration.json"
    key = (str(d), meta.stat().st_mtime_ns if meta.exists() else 0, mf.stat().st_mtime_ns if mf.exists() else 0)
    if _cache.get("key") != key:
        p = load(user_store)
        rep = json.loads(mf.read_text(encoding="utf-8")) if mf.is_file() else None
        backups = sorted(x.name for x in (d / "backups").iterdir()) if (d / "backups").is_dir() else []
        s = {"enabled": enabled(user_store), "calibrated": p is not None}
        if p is not None:
            c, v = p.character, p.vitals
            s.update({"fingerprint": character_fingerprint(p)[:8], "calibrated_at": store(user_store).character_time(NAME),
                      "refs": {k.replace("character_", ""): (_thumb(p.templates[k]) if k in p.templates else None)
                               for k in REFS},
                      "feet_offset": c.feet_offset, "method": c.method, "threshold": c.threshold,
                      "hp_bar": v.hp_rect is not None, "mp_bar": v.mp_rect is not None})
        s.update({"source": (rep or {}).get("source"), "conflicts": [x["profile"] for x in (rep or {}).get("conflicts", [])],
                  "backups": len(backups)})
        bars = {} if p is None else {LEGACY_CLIENT: (p.vitals.hp_rect is not None, p.vitals.mp_rect is not None),
                                     **{n: (c.hp_rect is not None, c.mp_rect is not None) for n, c in p.clients.items()}}
        _cache.update(key=key, value=s, fp=(character_fingerprint(p) if p is not None else None), bars=bars)
    out = dict(_cache["value"])
    if out["calibrated"]:       # 0.1.7 C1: the bars of the client whose calibration applies now (Cosmic: as before)
        from .client import calibration_client
        out["hp_bar"], out["mp_bar"] = _cache["bars"].get(calibration_client(), (False, False))
    cur = character_fingerprint(current) if current is not None else None
    out["in_use"] = cur is not None and cur == _cache["fp"]
    return out
