"""Confined removal for apply and rollback (R4 design A7; OFFLINE, 2026-12-06).

Every folder that the update code removes goes through remove_confined(). It removes NOTHING (ApplyError) unless ALL
of these hold:
  - the name passes the caller's name rule (a version, a partial extraction, a migration-backup pair);
  - neither the parent nor the target is a link, a junction or any other reparse point (lstat, never followed);
  - the resolved target is a DIRECT child of the resolved parent (so strictly inside it), and is a real folder;
  - the resolved target is none of the protected paths, contains none of them and is inside none of them.
remove_version_folder() adds the install rules on top: the parent is <install root>\\versions; the user's data root is
protected; and a version folder that current.json names as `current` or `previous` (read from disk at that moment) is
never removed. Paths are compared in one form (resolved, case-folded, without the \\\\?\\ prefix).

shutil.rmtree does not follow a link or junction that is already there below the target. On Windows it is not the
fd-based variant, so a sub-folder swapped for a junction by another program, between the listing and the descent, is
followed. That needs a concurrent program running as the same user, which this module (like apply) does not defend
against.

prune_versions() is the A7 cleanup: it keeps exactly the current version and at most one previous version (the ones
current.json names) and removes every other version folder and every partial extraction. Names that are not
version-shaped are not the updater's and are left alone."""
import logging
import os
import shutil
import stat
from pathlib import Path

from .. import install_layout as L
from .errors import ApplyError
from .manifest import parse_version

log = logging.getLogger("msbot.update")

_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def is_link(path):
    """True for a symbolic link, a junction or any other reparse point, and (fail closed) for a path whose type cannot
    be read. False only when nothing is there or it is a plain file or folder."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def resolved(data):
    """The user's data root in ONE resolved form, used by the update records and the migration backup (review m4). A
    data root that is itself a junction or link (the user moved the folder and left a link) is followed once, as every
    other use of the data folder follows it, so it works like any other data root. Links BELOW it stay refused by each
    caller; a missing path stays as it is (and its callers refuse it if it is a link). ApplyError when it cannot be
    resolved at all (realpath raises OSError, for example Windows errors 1231 / 59 / 64 for an unreachable junction
    target): every caller treats that as an unusable data root (review M-3), never as an unexpected error."""
    try:
        return Path(os.path.realpath(data))
    except OSError as e:
        raise ApplyError(f"the user's data root {data} cannot be resolved ({e})") from None


def _norm(path):
    """One comparable form of a path: resolved, case-folded, and without the Windows extended-length prefix
    (realpath keeps a \\\\?\\ prefix when the input had one, so two forms of one folder would not compare equal)."""
    p = os.path.normcase(os.path.realpath(str(path)))
    if p.startswith("\\\\?\\unc\\"):
        p = "\\\\" + p[len("\\\\?\\unc\\"):]
    elif p.startswith("\\\\?\\"):
        p = p[len("\\\\?\\"):]
    return p.rstrip("\\/")


def _overlap(a, b):
    """True when the resolved paths a and b are equal or one contains the other."""
    a, b = _norm(a), _norm(b)
    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def version_name(name):
    """(version, partial) for '<x.y.z>' or '<x.y.z>.partial'; None for any other name."""
    if not isinstance(name, str):
        return None
    partial = name.endswith(L.PARTIAL_SUFFIX)
    base = name[:-len(L.PARTIAL_SUFFIX)] if partial else name
    try:
        parse_version(base)
    except ValueError:
        return None
    return base, partial


def remove_confined(parent, name, name_ok, protected=()):
    """Remove the folder <parent>\\<name> under the rules in the module docstring. True when it is gone (or was never
    there); ApplyError when a rule refuses; OSError when the removal itself fails."""
    if (not isinstance(name, str) or name in ("", ".", "..") or os.sep in name or (os.altsep and os.altsep in name)
            or not name_ok(name)):
        raise ApplyError(f"refused to remove {name!r}: not a folder name the updater owns")
    parent = Path(parent)
    if is_link(parent) or not parent.is_dir():
        raise ApplyError(f"refused to remove below {parent}: not a real folder (or a link or junction)")
    target = parent / name
    if not os.path.lexists(target):
        return True
    if is_link(target):
        raise ApplyError(f"refused to remove {target}: a link or junction is never removed or followed")
    if not stat.S_ISDIR(os.lstat(target).st_mode):
        raise ApplyError(f"refused to remove {target}: not a folder")
    real_parent, real_target = _norm(parent), _norm(target)
    if os.path.dirname(real_target) != real_parent or not real_target.startswith(real_parent + os.sep):
        raise ApplyError(f"refused to remove {target}: it does not resolve to a direct child of {parent}")
    for p in protected:
        if p is not None and _overlap(real_target, p):
            raise ApplyError(f"refused to remove {target}: it overlaps a protected folder")
    shutil.rmtree(target)
    return True


def remove_version_folder(root, name, data):
    """Remove <root>\\versions\\<name> (a '<x.y.z>' version folder or a '<x.y.z>.partial' extraction). Refused
    (ApplyError) for anything remove_confined refuses, when the install and data roots overlap (the data root
    resolved, as the update records see it), when the install root or its state cannot be read, and for the version
    current.json names as current or previous."""
    root = Path(root)
    if data is None:
        raise ApplyError("the user's data root is required (it is protected from every removal)")
    data = resolved(data)              # review M-4: the overlap rule sees a data root that is a junction as it resolves
    if is_link(root):
        raise ApplyError(f"refused to remove below {root}: the install root is a link or junction")
    try:
        L.separate(root, data)
        state = L.read_state(root)
    except L.LayoutError as e:
        raise ApplyError(f"refused to remove {name!r}: {e}") from None
    parsed = version_name(name)
    if parsed is None:
        raise ApplyError(f"refused to remove {name!r}: not a version folder or a partial extraction")
    version, partial = parsed
    if not partial and version in (state.current, state.previous):
        raise ApplyError(f"refused to remove version {version}: current.json names it as current or previous")
    return remove_confined(root / L.VERSIONS_DIR, name, lambda n: version_name(n) is not None, protected=(data,))


def prune_versions(root, data):
    """Keep exactly the current version and the previous one (if current.json names one); remove every other version
    folder and every partial extraction below <root>\\versions. Never raises for a single folder: a refusal or a
    failed removal is logged and the folder is listed in `kept`. Returns (removed, kept) as sorted name lists."""
    state = L.read_state(root)
    keep = {state.current, state.previous}
    removed, kept = [], []
    try:
        names = sorted(e.name for e in os.scandir(Path(root) / L.VERSIONS_DIR))
    except OSError as e:
        log.warning("update cleanup: the versions folder cannot be listed (%s)", e)
        return removed, kept
    for name in names:
        parsed = version_name(name)
        if parsed is None or (not parsed[1] and parsed[0] in keep):
            continue
        try:
            remove_version_folder(root, name, data)
            removed.append(name)
        except (ApplyError, OSError) as e:
            log.warning("update cleanup: %s not removed (%s)", name, e)
            kept.append(name)
    return removed, kept
