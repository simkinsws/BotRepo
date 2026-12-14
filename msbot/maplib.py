"""Built-in map library.

Each map is a read-only *map pack* in maps/<id>/:
  map.json      name, region, version, the monsters (threshold, feet, HP-bar height, group), the map's own farm
                values (default edges, map scale)
  title.png     the map-name line of the in-game minimap window (used to recognise which map the game shows)
  preview.png   the minimap window, for the map list
  photos/       <monster>.png, a picture of each monster for the list (optional)
  templates/    monster_<name>_left/right.png

The user's own things - character templates, keys, HP limit, attack settings, edges they set themselves, monsters
they add with the Monster Wizard / Quick Setup, values learned while farming - live in the user's data folder as an
ordinary profile named after the map. A pack never overwrites them; the bot itself (engine, farming) only ever sees
that ordinary profile, exactly as before.
"""
import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from . import client as game_client, library, release
from .config import (UNKNOWN_MAP_ID, PROJECT_DIR, CharacterConfig, ConfigStore, MinimapConfig, MonsterConfig, Profile, VitalsConfig,
                     _build, monster_key)

log = logging.getLogger("msbot.maps")

MAPS_DIR = PROJECT_DIR / "maps"
TITLE_MIN = 0.90                      # title match score needed to say "the game shows this map"
TITLE_ROI = (0, 0, 430, 420)          # where the minimap window can be (same as the minimap search area)
MAP_FARM_KEYS = ("left_bound", "right_bound", "left_bound_y", "right_bound_y",
                 "screen_px_per_minimap_px", "scale_samples")
USER_FARM_KEYS = ("attack_range_px", "platform_tol_px", "attack_dy_px", "min_hp_pct", "key_left", "key_right",
                  "key_attack", "attack_burst_s", "attack_interval_s", "turn_tap_s", "estop_vk",
                  "hp_potion_key", "hp_potion_pct", "mp_potion_key", "mp_potion_pct")   # H1: the character's own keys


LAB_TITLES = PROJECT_DIR / "lab_titles"   # Cosmic (v83) lab only: minimap titles of the local test client


def lab_mode():
    """The Cosmic lab launcher (run_modern_lab.cmd) sets MSBOT_LAB=1: packs then use the lab's own minimap titles
    (lab_titles/<pack id>.png) instead of the Classic ones; a pack without a lab title has none (map not confirmed:
    the farm panel then allows Dry run only). Normal launchers never set it. An installed (customer) build is never
    lab mode, whatever the environment says: the rule is msbot.release.lab_mode."""
    return release.lab_mode()


DRAFT_SUFFIX ="  ·  Draft - not tested in the game yet"


@dataclass(frozen=True)
class MapPack:
    id: str
    name: str
    region: str = ""
    version: int = 1
    notes: str = ""
    monsters: tuple = ()                                   # tuple[MonsterConfig]
    farm: dict = field(default_factory=dict, compare=False, hash=False)
    templates: dict = field(default_factory=dict, compare=False, hash=False)
    titles: dict = field(default_factory=dict, compare=False, hash=False)  # client ("cosmic" / "classic") -> title
    title_client: str = field(default=None, compare=False, hash=False)    # set: this client's title only (lab launcher)
    preview: object = field(default=None, compare=False, hash=False)
    photos: dict = field(default_factory=dict, compare=False, hash=False)     # monster name -> photo for the list
    status: str = "tested"                                 # "draft" = built from recordings, not tested in the game
    minimap_roi: tuple = None                              # (x1, y1, x2, y2): where this map's minimap window is, so
                                                           # scenery near it is never taken for the minimap (optional)

    @property
    def title(self):
        """The minimap title of the game client the bot is looking at (msbot.client.variant(), read now: a window
        identified after the packs were loaded still gets its own titles): Cosmic = lab_titles/<id>.png, Classic =
        the pack's title.png; None = none for that client. A pack loaded by the lab launcher keeps the Cosmic title
        (title_client): the launcher's forcing holds for the whole process."""
        return self.titles.get(self.title_client or game_client.variant())

    @property
    def label(self):
        return f"{self.region} - {self.name}" if self.region else self.name

    @property
    def draft(self):
        return self.status == "draft"

    @property
    def shown_name(self):
        """The name as shown to the user: drafts are always marked."""
        return f"{self.name} (Draft)" if self.draft else self.name


def _img(path, keep_alpha=False):
    if not Path(path).exists():
        return None
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED if keep_alpha else cv2.IMREAD_COLOR)
    return im if im is not None and im.ndim == 3 else None


def load_pack(d, lib=None):
    """A pack's monsters either refer to the global library ({"name", "template", optional overrides}) or - the
    older form, still supported - carry their own templates in templates/."""
    d = Path(d)
    j = json.loads((d / "map.json").read_text(encoding="utf-8"))
    mons, tpl, lib_photos = [], {}, {}
    for entry in j.get("monsters", []):
        if "template" in entry:
            if lib is None:
                lib = library.load_library()
            m, left, right, photo = library.resolve(entry, lib, where=f"map {d.name}: ")
            tpl[monster_key(m.name, "left")], tpl[monster_key(m.name, "right")] = left, right
            if photo is not None:
                lib_photos[m.name] = photo
        else:
            m = _build(MonsterConfig, entry)
            for facing in ("left", "right"):
                im = _img(d / "templates" / f"{monster_key(m.name, facing)}.png", keep_alpha=True)
                if im is None:
                    raise ValueError(f"map {d.name}: template {monster_key(m.name, facing)}.png missing")
                tpl[monster_key(m.name, facing)] = im
        mons.append(m)
    mons = tuple(mons)
    if len({m.name for m in mons}) != len(mons):
        raise ValueError(f"map {d.name}: two monsters share a name")
    farm = {k: v for k, v in j.get("farm", {}).items() if k in MAP_FARM_KEYS}
    status = j.get("status", "tested")
    roi = j.get("minimap_roi")
    if roi is not None:
        if not (isinstance(roi, list) and len(roi) == 4 and roi[0] < roi[2] and roi[1] < roi[3]):
            raise ValueError(f"map {d.name}: minimap_roi must be [x1, y1, x2, y2]")
        roi = tuple(int(v) for v in roi)
    if status not in ("draft", "tested"):
        raise ValueError(f"map {d.name}: status must be 'draft' or 'tested', not {status!r}")
    titles = {game_client.COSMIC: _img(LAB_TITLES / f"{d.name}.png"), game_client.CLASSIC: _img(d / "title.png")}
    return MapPack(id=d.name, name=j["name"], region=j.get("region", ""), version=int(j.get("version", 1)),
                   notes=j.get("notes", ""), monsters=mons, farm=farm, templates=tpl,
                   titles=titles, title_client=game_client.COSMIC if game_client.lab_forced() else None,
                   preview=_img(d / "preview.png"),
                   photos={m.name: im for m in mons
                           if (im := _img(d / "photos" / f"{m.name}.png")) is not None or
                           (im := lib_photos.get(m.name)) is not None},
                   status=status, minimap_roi=roi)


def load_packs(root=None, lib=None):
    root = Path(root) if root else MAPS_DIR
    out = []
    for d in sorted(p for p in root.iterdir() if (p / "map.json").exists()) if root.exists() else []:
        try:
            if lib is None:
                lib = library.load_library()                # once for all packs
            out.append(load_pack(d, lib))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("map pack %s ignored: %s", d.name, e)
    return out


def unknown_pack(lib=None):
    """Phase 3: the pseudo-pack of a map without its own pack - every library template, no title, no edges.
    Its profile is searched with the recognition scheduler and runs in Practice only (no gameplay input)."""
    lib = library.load_library() if lib is None else lib
    mons, tpl, photos = [], {}, {}
    for tid in sorted(lib):
        if lib[tid].lab_only and not lab_mode():          # Cosmic-lab entries never reach Classic (D25/D38)
            continue
        m, left, right, photo = library.resolve({"name": tid, "template": tid, "enabled": True}, lib)
        mons.append(m); tpl[monster_key(tid, "left")], tpl[monster_key(tid, "right")] = left, right
        if photo is not None:
            photos[tid] = photo
    return MapPack(id=UNKNOWN_MAP_ID, name="Unknown map", region="Automatic - Practice only", monsters=tuple(mons),
                   templates=tpl, photos=photos, status="tested")


def is_unknown(pack):
    return pack is not None and pack.id == UNKNOWN_MAP_ID


TITLE_WHITE, TITLE_MIN_PX, TITLE_GAP, TITLE_OUT_ROWS = 250, 3, 8, 3


def _white_cols(img):
    return (img.min(axis=2) >= TITLE_WHITE).sum(axis=0)


def _title_continues(area, x, y, t):
    """True if the title text on screen CONTINUES right after the template's last letter: the screen shows a longer
    title that starts with this one ("Henesys Hunting Ground II" / "Ant Tunnel III" vs "... I"), so it is NOT this
    map. Independent of how the template was cropped. A window border (bright also above and below the title rows) and
    a border inside the template itself are not text."""
    h = t.shape[0]; tc = _white_cols(t)
    letters = [i for i in range(len(tc)) if TITLE_MIN_PX <= tc[i] < h - 1]       # >= h-1 white rows = a border
    if not letters:
        return False
    X1 = x + letters[-1] + 2; X2 = min(area.shape[1], X1 + TITLE_GAP)
    sc = _white_cols(area[y:y + h, X1:X2])
    for i in range(len(sc)):
        X = X1 + i
        if sc[i] < TITLE_MIN_PX or (X - x < len(tc) and tc[X - x] >= h - 1):
            continue
        out = np.concatenate([area[max(0, y - TITLE_OUT_ROWS):y, X], area[y + h:y + h + TITLE_OUT_ROWS, X]])
        if out.size and (out.min(axis=1) >= 200).all():                      # window border, not a letter
            continue
        return True
    return False


def identify(frame, packs, roi=TITLE_ROI):
    """[(score, pack)] best first: how well each map's minimap title appears in the frame (needs the minimap open).
    A title that continues on screen (a longer map name with the same start) scores 0."""
    x1, y1, x2, y2 = roi
    area = frame[y1:min(y2, frame.shape[0]), x1:min(x2, frame.shape[1]), :3]
    out = []
    for p in packs:
        t = p.title
        if t is None or area.shape[0] < t.shape[0] or area.shape[1] < t.shape[1]:
            out.append((0.0, p)); continue
        _, mx, _, (lx, ly) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
        if mx >= TITLE_MIN and _title_continues(area, lx, ly, t):
            log.debug("map %s: title matches %.3f but continues on screen (longer map name) -> not this map", p.id, mx)
            mx = 0.0
        out.append((float(mx), p))
    return sorted(out, key=lambda x: -x[0])


def recognised(frame, packs):
    """The pack whose title is in the frame, or None."""
    best = identify(frame, packs)
    return best[0][1] if best and best[0][0] >= TITLE_MIN else None


# ------------------------------------------------------------------ user side
def _has_character(p):
    return p is not None and "character_left" in p.templates and "character_right" in p.templates


def character_time(store, name):
    """When the character in this profile was calibrated (older set-ups without a record: the file time)."""
    t = store.character_time(name)
    return t if t is not None else (store.profiles_dir / name / "profile.json").stat().st_mtime


def find_character_source(store, old_store=None, exclude=None, use_character_profile=True):
    """The profile to take the user's character from. Step 4: the map-independent character profile
    (msbot.character_profile) when it exists. Otherwise, as before: the one in the user's folder with the most
    RECENTLY CALIBRATED character (not the most recently saved file - opening a map saves it); otherwise the active
    profile of the old (pre-library) data folder; otherwise None."""
    if use_character_profile:
        from . import character_profile as CP
        cp = CP.load(store)
        if cp is not None:
            return CP.store(store), cp
    best, best_t = None, -1.0
    for name in store.list_profiles():
        if name == exclude:
            continue
        t = character_time(store, name)
        if t > best_t:
            p, _ = store.load_profile(name)
            if _has_character(p):
                best, best_t = (store, p), t
    if best is None and old_store is not None:
        name = old_store.load_app().get("active_profile")
        if name in old_store.list_profiles():
            p, _ = old_store.load_profile(name)
            if _has_character(p):
                best = (old_store, p)
    return best


def pack_monster_names(pack):
    return {m.name for m in pack.monsters}


def build_profile(store, pack, enabled=None, old_store=None):
    """Create or refresh the user's profile for this map and return it.

    - monsters and their templates come from the pack (a newer pack version is picked up automatically); an HP-bar
      height the user's bot already learned is kept;
    - monsters the user added themselves (not in the pack) are kept untouched;
    - enabled: set of monster names to hunt (None = keep the previous choice / the pack default);
    - character, HP/MP bars and minimap settings: kept if the profile already has a character, otherwise taken
      from the user's newest profile (or the old data folder on first use);
    - farm.json: the user's edges / keys / learned scale are kept; map values from the pack fill what is missing.
    """
    from .farm.config import FarmConfig, load_farm, save_farm
    existing = None
    if pack.id in store.list_profiles():
        existing, _ = store.load_profile(pack.id)
    # the character (+ HP/MP bars) is the user's, not the map's: ONE set-up for every map - the most recently
    # calibrated one wins, so a re-calibration (new hair) reaches every map the next time it is opened
    newest = find_character_source(store, old_store, exclude=pack.id)
    from . import character_profile as CP
    if newest is not None and CP.is_store(newest[0]):
        src_store, src = newest                    # step 4: the character profile is authoritative for every map
    elif _has_character(existing) and (newest is None or newest[0] is not store
                                       or character_time(store, pack.id) >= character_time(store, newest[1].name)):
        src_store, src = store, existing
    else:
        src_store, src = newest or (None, None)
    src_time = (character_time(src_store, src.name) if src is not None and (src_store is store or CP.is_store(src_store))
                else None)

    old = {m.name: m for m in (existing.monsters if existing else ())}
    mons, tpl = [], {}
    for m in pack.monsters:
        prev = old.get(m.name)
        on = (m.name in enabled) if enabled is not None else (prev.enabled if prev else m.enabled)
        bar = prev.bar_offset if prev is not None and prev.bar_offset is not None else m.bar_offset
        mons.append(replace(m, enabled=on, bar_offset=bar))
        for f in ("left", "right"):
            tpl[monster_key(m.name, f)] = pack.templates[monster_key(m.name, f)]
    names = pack_monster_names(pack)
    for m in (existing.monsters if existing else ()):
        if m.name in names:
            continue
        on = (m.name in enabled) if enabled is not None else m.enabled
        mons.append(replace(m, enabled=on))                                 # added by the user
        for f in ("left", "right"):
            k = monster_key(m.name, f)
            if k in existing.templates:
                tpl[k] = existing.templates[k]

    if src is not None:
        tpl.update({k: v for k, v in src.templates.items() if k.startswith("character_")})
        base = dict(character=src.character, minimap=src.minimap, vitals=src.vitals,
                    monster_interval_s=src.monster_interval_s, clients=src.clients)   # 0.1.7 C1: + other clients
    else:
        base = dict(character=CharacterConfig(), minimap=MinimapConfig(), vitals=VitalsConfig())
    if pack.minimap_roi is not None and base["minimap"].mode == "auto":     # this map's own minimap window only
        base["minimap"] = replace(base["minimap"], search_roi=pack.minimap_roi)
    elif is_unknown(pack) and base["minimap"].mode == "auto":
        # the Unknown-map setup serves many maps: never inherit another map's (smaller) minimap search area
        base["minimap"] = replace(base["minimap"], search_roi=MinimapConfig().search_roi)
    p = Profile(name=pack.id, monsters=tuple(mons), templates=tpl, **base)
    store.save_profile(p, character_time=src_time)

    d = store.profiles_dir / pack.id
    if (d / "farm.json").exists():
        f = load_farm(d)
        fill = {k: v for k, v in pack.farm.items()
                if getattr(f, k) is None and k not in ("screen_px_per_minimap_px", "scale_samples")}
        if pack.farm.get("scale_samples", 0) > (f.scale_samples or 0):          # the pack measured the map better
            fill.update({k: pack.farm[k] for k in ("screen_px_per_minimap_px", "scale_samples") if k in pack.farm})
        f = replace(f, **fill)
    else:
        f = FarmConfig()
        fsrc = ((src_store, src) if src_store is not None and not CP.is_store(src_store)
                else find_character_source(store, old_store, exclude=pack.id, use_character_profile=False))
        if fsrc is not None:                       # the user's keys / attack values: from their newest set-up, as before
            uf = load_farm(fsrc[0].profiles_dir / fsrc[1].name)
            f = replace(f, **{k: getattr(uf, k) for k in USER_FARM_KEYS})
        f = replace(f, **pack.farm)
    save_farm(d, f)
    (d / "map_pack.json").write_text(json.dumps({"pack": pack.id, "version": pack.version}), encoding="utf-8")
    log.info("map %r ready (pack v%d): %d monsters (%d hunted), character %s", pack.name, pack.version, len(mons),
             sum(m.enabled for m in mons), "from " + src.name if src is not None else "NOT SET - use Calibrate")
    return p


def user_data_dir():
    """data_maps (normal) or data_lab (Cosmic lab launcher: isolated, never mixed with the Classic set-ups), below
    msbot.release.data_root(): beside the program from source (unchanged), the per-user folder in release."""
    return release.data_root() / ("data_lab" if lab_mode() else "data_maps")


def user_store(root=None):
    """The data folder of the map-library launcher (separate from the old data/ folder, which stays untouched)."""
    return ConfigStore(root or user_data_dir())


def old_store():
    """Read-only source of an existing character set-up: data/ (normal) or data_test800/ (the Cosmic test client's
    calibration, lab only)."""
    d = release.data_root() / ("data_test800" if lab_mode() else "data")
    return ConfigStore(d) if (d / "profiles").exists() else None
