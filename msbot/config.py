"""Local configuration: app settings + named profiles (JSON + PNG templates). No database, no cloud.

data/config.json                    {"window_title": ..., "active_profile": ...}
data/profiles/<name>/profile.json   Profile (below)
data/profiles/<name>/templates/     character_left.png, character_right.png, monster_<name>_<facing>.png

Profiles are immutable snapshots for the vision thread: edit a copy (dataclasses.replace) and hand the new one over.
Saving is atomic (write temp file, then replace). A corrupt profile is backed up and reported, never silently lost."""
import hashlib
import json
import logging
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

import cv2
import numpy as np

from . import release

log = logging.getLogger("msbot.config")

# The program's own READ-ONLY files (maps, library, lab titles): the checkout from source - unchanged - and the bundle
# in a frozen build (msbot.release.resource_root). The user's writable data is NOT here: see data_dir().
PROJECT_DIR = release.resource_root()
GAME_W, GAME_H = 1366, 768
CLASSIC_SIZE = (GAME_W, GAME_H)   # MapleStory Classic's window (client area)
COSMIC_SIZE = (800, 600)          # the Cosmic client's window (client area)


def game_sizes():
    """Client-area sizes the bot accepts, in every configuration: 1366x768 (Classic) and 800x600 (Cosmic). Which
    client a window is follows from its size (msbot.client). Sprites have the same pixel size in both: the smaller
    window only shows less of the map. (Before 2026-12-07 800x600 needed a test switch of run_test_800.cmd.)"""
    return [CLASSIC_SIZE, COSMIC_SIZE]
NAME_RE = re.compile(r"^[A-Za-z0-9_\- ]{1,40}$")
UNKNOWN_MAP_ID = "unknown_map"   # Phase 3: the profile of a map without a pack (whole library, Practice only)


def data_dir():
    """The classic launcher's data folder: MSBOT_DATA_DIR when set, else data/ below msbot.release.data_root() -
    beside the program from source (unchanged), the per-user folder in the release configuration."""
    return Path(os.environ.get("MSBOT_DATA_DIR") or release.data_root() / "data")


@dataclass(frozen=True)
class CharacterConfig:
    # Default measured on 12 real Southperry frames (one 15x15 head template): colour TM_CCOEFF_NORMED scored
    # 0.98-1.00 on the character, <= 0.87 elsewhere (another player 0.83, quest UI 0.87). The researched method
    # ("ccorr_gray", threshold 0.995) is available but its true/false gap was ~3x smaller on those frames.
    method: str = "ccoeff_color"      # "ccoeff_color" | "ccorr_gray"
    threshold: float = 0.90
    feet_offset: int = 0              # head-template top -> feet (px); set by clicking the feet in calibration
    ambiguity_margin: float = 0.005   # two different places scoring within this -> AMBIGUOUS
    search_rect: tuple = None         # optional (x1, y1, x2, y2); None = whole frame
    # NAME TAG reference (template 'character_name'): required for Smart Patrol since INV-78 (readiness); the engine
    # still runs head-only without it
    name_threshold: float = 0.80      # grayscale TM_CCOEFF_NORMED of the name text (measured: 0 false matches at 0.80)
    name_dx: int = 0                  # name centre - head x, measured at calibration (refined per facing while running)
    name_dy: int = 11                 # name centre - feet y, measured at calibration
    # INV-78 consistency (owner, 2026-12-11): the head pictures (head_print) the feet point and the name tag were
    # measured against. Both are measured FROM the head box, so a new head picture leaves them stale until they are set
    # again (readiness: action required). "" = not recorded (set before 0.1.5). Provenance only: not part of
    # character_fingerprint.
    feet_head: str = ""
    name_head: str = ""


@dataclass(frozen=True)
class MonsterConfig:
    name: str
    enabled: bool = True
    threshold: float = 0.88           # TM_CCOEFF_NORMED colour; real Orange Mushroom: matches 0.86-1.00 (occluded
                                      # ones 0.86), best non-mushroom 0.83 on 6 frames. Tune per monster.
    feet_offset: int = 0
    min_distance: int = 15            # duplicate merge distance (px, x OR y), as researched
    max_matches: int = 25             # more than this on one frame -> TOO_MANY (template too generic)
    bar_offset: int = None            # HP-bar top -> feet (px); None = learned automatically while farming
    group: str = None                 # several entries (animation poses) of ONE monster share a group name: their
                                      # detections are merged into one target named after the group
    x_offset: int = 0                 # monster centre - template centre (px) for the LEFT template, mirrored for the
                                      # right one. A face patch sits off-centre (Forest slime: 14 px towards the side
                                      # it faces, measured against the HP-bar centre) -> the reported x was off


@dataclass(frozen=True)
class MinimapConfig:
    mode: str = "auto"                # "auto" (contours in search ROI) | "manual" (rect below)
    search_roi: tuple = (0, 0, 430, 420)
    manual_rect: tuple = None
    marker_hsv_lower: tuple = (18, 120, 170)   # OpenCV HSV (H 0-179); yellow player marker
    marker_hsv_upper: tuple = (40, 255, 255)
    marker_min_size: int = 3          # component width/height limits (px); the real marker measured ~5x6, area ~22
    marker_max_size: int = 10         # (Southperry / Mushroom Garden frames); 2x2 yellow specks in minimap art are
    marker_min_area: int = 12         # rejected by the area limit
    previous_max_age_s: float = 2.0   # a locked rect not verified this long is released (meanwhile "previous")


@dataclass(frozen=True)
class VitalsConfig:
    hp_rect: tuple = None             # (x1, y1, x2, y2) of the HP bar fill area; set in calibration
    mp_rect: tuple = None
    min_column_fraction: float = 0.2  # a column counts if >= this fraction of rows are bar-coloured (min 2)


@dataclass(frozen=True)
class ClientCalibration:
    """0.1.7 C1: the calibration values that are ABSOLUTE window pixels, for one game client other than Cosmic (the
    windows differ: Cosmic 800x600, Classic 1366x768). Same meaning as the profile fields they stand for."""
    hp_rect: tuple = None             # VitalsConfig.hp_rect
    mp_rect: tuple = None             # VitalsConfig.mp_rect
    minimap_mode: str = "auto"        # MinimapConfig.mode (manual needs minimap_rect)
    minimap_rect: tuple = None        # MinimapConfig.manual_rect
    search_rect: tuple = None         # CharacterConfig.search_rect


# 0.1.7 C1 (per-client calibration). The profile's existing fields (vitals.hp_rect / mp_rect, minimap.mode /
# manual_rect, character.search_rect) ARE the Cosmic values: exactly what every build before 0.1.7 saved and read, so a
# 0.1.6 rollback reads them unchanged. Every other client keeps its own in Profile.clients[<client>] (a 0.1.6 build
# ignores that key). Which client applies is msbot.client.calibration_client(); for_client() gives the readers' view.
LEGACY_CLIENT = "cosmic"
OTHER_CLIENTS = ("classic",)


@dataclass(frozen=True)
class Profile:
    name: str = "default"
    character: CharacterConfig = field(default_factory=CharacterConfig)
    monsters: tuple = ()              # tuple[MonsterConfig]
    minimap: MinimapConfig = field(default_factory=MinimapConfig)
    vitals: VitalsConfig = field(default_factory=VitalsConfig)
    monster_interval_s: float = 0.2   # monsters are matched at most this often; cached results are labelled
    templates: dict = field(default_factory=dict, compare=False, hash=False)   # key -> BGR(A) ndarray (not in JSON)
    clients: dict = field(default_factory=dict, hash=False)   # 0.1.7 C1: {client: ClientCalibration}; {} = Cosmic only

    def template(self, key):
        return self.templates.get(key)

    def with_template(self, key, image):
        t = dict(self.templates); t[key] = image
        return replace(self, templates=t)

    def without_template(self, key):
        t = dict(self.templates); t.pop(key, None)
        return replace(self, templates=t)


def copy_base_profile(store, src, name):
    """New profile for another map: the character (templates + settings), HP/MP bars, minimap settings and the
    farm settings that belong to the character (attack key, range, HP limit) are copied; monsters, edges, map scale
    and HP-bar heights are per map and start empty / unmeasured."""
    p = Profile(name=name, character=src.character, minimap=src.minimap, vitals=src.vitals,
                monster_interval_s=src.monster_interval_s, clients=src.clients,
                templates={k: v for k, v in src.templates.items() if k.startswith("character_")})
    store.save_profile(p)
    from .farm.config import FarmConfig, load_farm, save_farm      # farm settings live next to the profile
    f = load_farm(store.profiles_dir / src.name)
    keep = ("attack_range_px", "platform_tol_px", "attack_dy_px", "min_hp_pct", "key_left", "key_right",
            "key_attack", "attack_burst_s", "attack_interval_s", "estop_vk")
    save_farm(store.profiles_dir / name, replace(FarmConfig(), **{k: getattr(f, k) for k in keep}))
    log.info("profile %r created from %r (character, HP/MP, minimap, attack settings copied)", name, src.name)
    return p


def character_key(facing):
    return f"character_{facing}"


def monster_key(name, facing):
    return f"monster_{name}_{facing}"


# ------------------------------------------------------------------ JSON <-> dataclasses
def _tup(v):
    return tuple(_tup(x) for x in v) if isinstance(v, list) else v


def _build(cls, d):
    names = {f.name for f in fields(cls)}
    unknown = set(d) - names
    if unknown:
        log.warning("ignoring unknown %s fields: %s", cls.__name__, sorted(unknown))
    return cls(**{k: _tup(v) for k, v in d.items() if k in names})


def profile_to_dict(p):
    d = asdict(p)
    d.pop("templates")
    if not d.get("clients"):                 # 0.1.7 C1: a Cosmic-only profile is written exactly as before
        d.pop("clients", None)
    return d


def _clients(raw):
    """profile.json "clients" -> {client: ClientCalibration}; an unknown client name is ignored with a warning."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("clients must be an object")
    out = {}
    for name, v in raw.items():
        if name not in OTHER_CLIENTS:
            log.warning("ignoring calibration of unknown game client %r", name)
            continue
        out[name] = _build(ClientCalibration, v if isinstance(v, dict) else {})
    return out


def profile_from_dict(d):
    d = dict(d)
    mons = tuple(_build(MonsterConfig, m) for m in d.pop("monsters", []))
    p = Profile(name=d.pop("name", "default"),
                character=_build(CharacterConfig, d.pop("character", {})),
                minimap=_build(MinimapConfig, d.pop("minimap", {})),
                vitals=_build(VitalsConfig, d.pop("vitals", {})),
                monsters=mons, clients=_clients(d.pop("clients", None)),
                **{k: v for k, v in d.items() if k in ("monster_interval_s",)})
    validate(p)
    return p


def for_client(p, client):
    """0.1.7 C1: the profile as the readers use it for game client `client` (engine, readiness, calibration). Cosmic
    (config.LEGACY_CLIENT) or None: `p` itself, unchanged. Another client: its own ClientCalibration in place of the
    profile's Cosmic fields - None / auto where it has none yet, never the Cosmic values."""
    if p is None or client in (None, LEGACY_CLIENT):
        return p
    c = p.clients.get(client) or ClientCalibration()
    return replace(p, vitals=replace(p.vitals, hp_rect=c.hp_rect, mp_rect=c.mp_rect),
                   minimap=replace(p.minimap, mode=c.minimap_mode, manual_rect=c.minimap_rect),
                   character=replace(p.character, search_rect=c.search_rect))


def from_client(base, view, client):
    """0.1.7 C1, the reverse of for_client: the profile to SAVE after `view` (for_client(base, client), then edited).
    Cosmic / None: `view`. Another client: view's per-client values go to view.clients[client]; the Cosmic fields keep
    base's values, so calibrating one client never overwrites the other."""
    if client in (None, LEGACY_CLIENT):
        return view
    c = ClientCalibration(hp_rect=view.vitals.hp_rect, mp_rect=view.vitals.mp_rect, minimap_mode=view.minimap.mode,
                          minimap_rect=view.minimap.manual_rect, search_rect=view.character.search_rect)
    clients = {k: v for k, v in view.clients.items() if k != client}
    if c != ClientCalibration():
        clients[client] = c
    return replace(view, vitals=replace(view.vitals, hp_rect=base.vitals.hp_rect, mp_rect=base.vitals.mp_rect),
                   minimap=replace(view.minimap, mode=base.minimap.mode, manual_rect=base.minimap.manual_rect),
                   character=replace(view.character, search_rect=base.character.search_rect), clients=clients)


def validate(p):
    """Raise ValueError with a readable message for impossible settings."""
    if not NAME_RE.match(p.name):
        raise ValueError(f"profile name {p.name!r}: use letters, digits, space, - or _ (max 40)")
    if not 0.0 < p.character.threshold <= 1.0:
        raise ValueError("character threshold must be in (0, 1]")
    if p.character.method not in ("ccoeff_color", "ccorr_gray"):
        raise ValueError("character method must be 'ccoeff_color' or 'ccorr_gray'")
    if p.monster_interval_s < 0:
        raise ValueError("monster_interval_s must be >= 0")
    names = [m.name for m in p.monsters]
    if len(set(names)) != len(names):
        raise ValueError("monster names must be unique")
    for m in p.monsters:
        if not NAME_RE.match(m.name):
            raise ValueError(f"monster name {m.name!r}: use letters, digits, space, - or _")
        if not 0.0 < m.threshold <= 1.0:
            raise ValueError(f"monster {m.name}: threshold must be in (0, 1]")
        if not -60 <= m.x_offset <= 60:
            raise ValueError(f"monster {m.name}: x_offset must be within -60..60 px")
        if m.group is not None and not NAME_RE.match(m.group):
            raise ValueError(f"monster {m.name}: group {m.group!r}: use letters, digits, space, - or _")
    if p.minimap.mode not in ("auto", "manual"):
        raise ValueError("minimap mode must be 'auto' or 'manual'")
    rects = [p.minimap.manual_rect, p.vitals.hp_rect, p.vitals.mp_rect, p.character.search_rect, p.minimap.search_roi]
    for name, c in p.clients.items():                       # 0.1.7 C1
        if name not in OTHER_CLIENTS or not isinstance(c, ClientCalibration):
            raise ValueError(f"invalid calibration for game client {name!r}")
        if c.minimap_mode not in ("auto", "manual"):
            raise ValueError(f"{name}: minimap mode must be 'auto' or 'manual'")
        rects += [c.hp_rect, c.mp_rect, c.minimap_rect, c.search_rect]
    for r in rects:
        if r is not None and (len(r) != 4 or r[2] <= r[0] or r[3] <= r[1]):
            raise ValueError(f"invalid rectangle {r}: expected (x1, y1, x2, y2) with x2 > x1 and y2 > y1")


# ------------------------------------------------------------------ store
OWN_APP_KEYS = ("game_client", "onboarding",   # own writers (set_app_value): msbot.client, ui.onboarding_commands,
                "detailed_diagnostics")         # msbot.release.save_detailed (0.1.6 D-2)


class ConfigStore:
    def __init__(self, root=None):
        self.root = Path(root) if root else data_dir()
        self.profiles_dir = self.root / "profiles"
        self.profiles_dir.mkdir(parents=True, exist_ok=True)

    # app settings
    def load_app(self):
        f = self.root / "config.json"
        default = {"window_title": "MapleStory", "active_profile": "default"}
        if not f.exists():
            return default
        try:
            return {**default, **json.loads(f.read_text(encoding="utf-8"))}
        except (OSError, ValueError) as e:
            self._quarantine(f, e)
            return default

    def save_app(self, settings):
        """Write the app settings. Keys in OWN_APP_KEYS keep the file's value: they are written only by set_app_value,
        so a copy of the settings loaded earlier (the controller keeps one for its whole life) never undoes them."""
        cur = self._app_file()
        out = {k: v for k, v in settings.items() if k not in OWN_APP_KEYS}
        out.update({k: cur[k] for k in OWN_APP_KEYS if k in cur})
        _atomic_write(self.root / "config.json", json.dumps(out, indent=2))

    def set_app_value(self, key, value):
        """Write ONE app setting with its own writer (OWN_APP_KEYS), keeping every other value in config.json."""
        if key not in OWN_APP_KEYS:
            raise KeyError(f"{key!r} is saved with the other app settings (save_app)")
        s = self.load_app(); s[key] = value
        _atomic_write(self.root / "config.json", json.dumps(s, indent=2))

    def _app_file(self):
        """config.json as saved ({} when missing or unreadable; load_app reports a broken file)."""
        try:
            d = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    # profiles
    def list_profiles(self):
        return sorted(p.name for p in self.profiles_dir.iterdir() if (p / "profile.json").exists())

    def load_profile(self, name):
        """Returns (profile, error). On a missing/corrupt file: a fresh default profile and the error text."""
        d = self.profiles_dir / name
        f = d / "profile.json"
        if not f.exists():
            return Profile(name=name if NAME_RE.match(name) else "default"), None
        try:
            p = profile_from_dict(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as e:
            self._quarantine(f, e)
            return Profile(name=name if NAME_RE.match(name) else "default"), f"profile {name!r} was unreadable ({e}); a backup was kept"
        tpl = {}
        for png in sorted((d / "templates").glob("*.png")):
            img = cv2.imread(str(png), cv2.IMREAD_UNCHANGED)
            if img is None or img.ndim != 3:
                log.error("template %s unreadable - ignored", png)
                continue
            tpl[png.stem] = img
        return replace(p, templates=tpl), None

    def character_time(self, name):
        """When this profile's character (+ HP/MP bars) was last really calibrated (seconds), or None if unknown."""
        f = self.profiles_dir / name / "character.json"
        try:
            return float(json.loads(f.read_text(encoding="utf-8"))["calibrated"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save_profile(self, p, character_time=None):
        """character_time: when the character in `p` was calibrated - given when it is COPIED from another profile
        (a copy is not a new calibration). Otherwise: a changed character counts as calibrated now."""
        validate(p)
        d = self.profiles_dir / p.name
        new_fp = character_fingerprint(p)
        old_fp, old_time = None, None
        meta = d / "character.json"
        if meta.exists():
            try:
                j = json.loads(meta.read_text(encoding="utf-8")); old_fp, old_time = j.get("fingerprint"), j.get("calibrated")
            except (OSError, ValueError):
                pass
        elif (d / "profile.json").exists():                       # saved before calibration times existed
            prev, _ = self.load_profile(p.name)
            old_fp, old_time = character_fingerprint(prev), (d / "profile.json").stat().st_mtime
        tdir = d / "templates"; tdir.mkdir(parents=True, exist_ok=True)
        keep = set()
        for key, img in p.templates.items():
            out = tdir / f"{key}.png"; keep.add(out.name)
            ok, buf = cv2.imencode(".png", img)
            if not ok:
                raise ValueError(f"could not encode template {key}")
            _atomic_write(out, buf.tobytes())
        for old in tdir.glob("*.png"):                # templates removed in the UI
            if old.name not in keep:
                old.unlink()
        _atomic_write(d / "profile.json", json.dumps(profile_to_dict(p), indent=2))
        if new_fp is not None:
            if character_time is not None:
                t = float(character_time)
            elif new_fp == old_fp and old_time is not None:
                t = float(old_time)                                # unchanged character: keep its time
            else:
                t = time.time()                                    # a (re)calibration
            _atomic_write(meta, json.dumps({"fingerprint": new_fp, "calibrated": t}))
        log.info("profile %r saved (%d templates)", p.name, len(p.templates))

    def delete_profile(self, name):
        shutil.rmtree(self.profiles_dir / name, ignore_errors=True)

    def _quarantine(self, f, err):
        bak = f.with_name(f"{f.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            shutil.copy2(f, bak)
        except OSError:
            pass
        log.error("could not read %s (%s); kept a copy as %s and used defaults", f, err, bak.name)


def head_print(profile):
    """A fingerprint of the head templates (character_left / _right), or None when neither exists. (Moved unchanged
    from ui/onboarding_commands.py: the wizard record's stored prints stay valid.)"""
    if profile is None:
        return None
    imgs = [(k, profile.template(k)) for k in ("character_left", "character_right")]
    if all(t is None for _, t in imgs):
        return None
    h = hashlib.sha256()
    for k, t in imgs:
        h.update(k.encode())
        if t is None:
            h.update(b"-")
        else:
            a = np.ascontiguousarray(t)
            h.update(f"{a.shape}{a.dtype}".encode()); h.update(a.tobytes())
    return h.hexdigest()[:16]


PROVENANCE = ("feet_head", "name_head")   # CharacterConfig fields left out of character_fingerprint


def character_fingerprint(p):
    """Hash of the user's character set-up (character templates + character and HP/MP settings), or None if the
    profile has no character."""
    keys = sorted(k for k in p.templates if k.startswith("character_"))
    if not keys:
        return None
    h = hashlib.sha1()
    for k in keys:
        h.update(k.encode()); h.update(p.templates[k].tobytes()); h.update(str(p.templates[k].shape).encode())
    d = profile_to_dict(p)
    c = {k: v for k, v in (d.get("character") or {}).items() if k not in PROVENANCE}   # the same print as 0.1.4
    s = {"character": c, "vitals": d.get("vitals")}
    if d.get("clients"):                # 0.1.7 C1: another client's bars are calibration too (Cosmic-only: as before)
        s["clients"] = d["clients"]
    h.update(json.dumps(s, sort_keys=True).encode())
    return h.hexdigest()


def _atomic_write(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(data, str):
        tmp.write_text(data, encoding="utf-8")
    else:
        tmp.write_bytes(data)
    os.replace(tmp, path)


def crop(frame, rect):
    """Copy of frame[y1:y2, x1:x2] for a template; None when the rect is empty or outside the frame."""
    if rect is None:
        return None
    x1, y1, x2, y2 = (int(round(v)) for v in rect)
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return np.ascontiguousarray(frame[y1:y2, x1:x2]).copy()
