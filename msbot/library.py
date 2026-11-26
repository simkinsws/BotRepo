"""Global Monster Library: every monster template lives ONCE, in library/<id>/, and map packs refer to it.

  library/<id>/left.png, right.png   the template (right = the monster facing right)
  library/<id>/template.json         label (what the user sees), game names, the default detection settings
                                     (threshold, feet/x offset, group, ...), status, provenance, known limitations
  library/<id>/photo.png             optional picture for the monster list
  library/manifest.json              SHA-256 of every file above: an edited or damaged template is refused

A map pack entry {"name": "snail", "template": "snail_perion", "threshold": 0.88} becomes an ordinary
MonsterConfig named "snail" with the library's settings, where any setting written in the pack (a map-level
override, e.g. a pinned threshold) wins. The engine and the detector are unchanged: they still only see a Profile.
"""
import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import cv2

from .config import PROJECT_DIR, MonsterConfig, _build

log = logging.getLogger("msbot.library")

LIBRARY_DIR = PROJECT_DIR / "library"
SETTINGS = ("threshold", "feet_offset", "min_distance", "max_matches", "bar_offset", "group", "x_offset")
FILES = ("left.png", "right.png", "template.json")


@dataclass(frozen=True)
class LibraryTemplate:
    id: str
    label: str
    settings: dict = field(compare=False, hash=False)     # defaults for MonsterConfig (keys in SETTINGS)
    left: object = field(default=None, compare=False, hash=False)
    right: object = field(default=None, compare=False, hash=False)
    photo: object = field(default=None, compare=False, hash=False)
    status: str = ""
    limitations: tuple = ()
    lab_only: bool = False        # Cosmic-lab-validated entry: used by the Unknown map only in lab mode (D42)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path, keep_alpha):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED if keep_alpha else cv2.IMREAD_COLOR)
    return im if im is not None and im.ndim == 3 else None


def load_library(root=None):
    """{id: LibraryTemplate}. Entries whose files are missing or differ from the manifest are left out (logged), so
    a pack that needs them fails with a clear message instead of detecting with a damaged template."""
    root = Path(root) if root else LIBRARY_DIR
    man_path = root / "manifest.json"
    if not man_path.exists():
        return {}
    manifest = json.loads(man_path.read_text(encoding="utf-8")).get("templates", {})
    out = {}
    for tid, hashes in sorted(manifest.items()):
        d = root / tid
        try:
            for f in FILES:
                if sha256(d / f) != hashes.get(f):
                    raise ValueError(f"{f} differs from library/manifest.json")
            if (d / "photo.png").exists() and hashes.get("photo.png") not in (None, sha256(d / "photo.png")):
                raise ValueError("photo.png differs from library/manifest.json")
            j = json.loads((d / "template.json").read_text(encoding="utf-8"))
            left, right = _read(d / "left.png", True), _read(d / "right.png", True)
            if left is None or right is None:
                raise ValueError("template image unreadable")
            settings = {k: v for k, v in j.get("settings", {}).items() if k in SETTINGS}
            out[tid] = LibraryTemplate(id=tid, label=j.get("label", tid), settings=settings, left=left, right=right,
                                       photo=_read(d / "photo.png", False) if (d / "photo.png").exists() else None,
                                       status=j.get("status", ""), limitations=tuple(j.get("limitations", ())),
                                       lab_only=bool(j.get("lab_only", False)))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("library template %s ignored: %s", tid, e)
    return out


def resolve(entry, library, where=""):
    """Pack entry that refers to a library template -> (MonsterConfig, left, right, photo).
    Settings written in the entry are map-level overrides of the template's defaults."""
    tid = entry["template"]
    t = library.get(tid)
    if t is None:
        raise ValueError(f"{where}monster {entry.get('name', '?')!r}: library template {tid!r} not available")
    merged = dict(t.settings)
    merged.update({k: v for k, v in entry.items() if k != "template"})
    return _build(MonsterConfig, merged), t.left, t.right, t.photo


def overrides(cfg, library_template):
    """The map-level overrides needed so that `cfg` (a MonsterConfig) comes out exactly when resolved."""
    base = {k: library_template.settings.get(k, getattr(MonsterConfig, k)) for k in SETTINGS}
    return {k: getattr(cfg, k) for k in SETTINGS if getattr(cfg, k) != base[k]}
