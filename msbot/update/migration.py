"""Migration backup of the user's data files (R4 design A6; OFFLINE, 2026-12-06).

Data formats stay ADDITIVE within V1: an older version ignores the fields and files it does not know. A version that
must nevertheless CHANGE an existing data file calls backup_before_change() for that file first, on its first start
after an update (while current.json's `pending` names it, before startup.mark_started):

    from msbot.update.migration import backup_before_change
    backup_before_change(data_root, previous_version, this_version, "data/config.json")   # then change the file

The copy goes to <data>\\update-backup\\<from>-<to>\\<the file's path below the data root>. A rollback
(startup.choose_version) restores every copy over the changed file; startup.mark_started discards the backup once the
version has proven that it starts (after that no automatic rollback exists, so the copy has no use).

Rules: only regular files below the data root, never through a link or junction (any part of either path below the
data root; the data root itself is resolved once, cleanup.resolved, review m4). An existing
backup copy is never replaced: it holds the content from before the update, also after a crashed first start that had
already changed the file. A file that did not exist is not backed up, and a rollback does not remove it (additive: the
older version ignores it). Every write is atomic (a temporary file in the same folder, then os.replace). Nothing here
writes below the install root."""
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from .cleanup import is_link, remove_confined, resolved
from .errors import ApplyError
from .manifest import parse_version

log = logging.getLogger("msbot.update")

BACKUP_DIR = "update-backup"
RESERVED = (BACKUP_DIR, "update")            # the update's own folders in the data root: never backed up or restored
TMP_SUFFIX = ".tmp"


def pair_name(from_version, to_version):
    """'<from>-<to>', both strict MAJOR.MINOR.PATCH versions (so no path can be built from them)."""
    for v in (from_version, to_version):
        try:
            parse_version(v)
        except ValueError as e:
            raise ApplyError(str(e)) from None
    return f"{from_version}-{to_version}"


def is_pair_name(name):
    if not isinstance(name, str) or name.count("-") != 1:
        return False
    try:
        pair_name(*name.split("-"))
    except ApplyError:
        return False
    return True


def backup_dir(data, from_version, to_version):
    return Path(data) / BACKUP_DIR / pair_name(from_version, to_version)


def _parts(rel):
    """The parts of a data file's path relative to the data root; ApplyError for anything that could leave it."""
    if not isinstance(rel, (str, os.PathLike)):
        raise ApplyError(f"not a data file path: {rel!r}")
    parts = tuple(re.split(r"[\\/]", os.fspath(rel)))
    if any(x in ("", ".", "..") or ":" in x for x in parts):
        raise ApplyError(f"a data file path is relative to the data root, without '.', '..' or a drive: {rel!r}")
    if parts[0].casefold() in RESERVED:
        raise ApplyError(f"{rel!r} is the update's own folder, not a data file")
    return parts


def _no_links(base, parts):
    """ApplyError if `base` or any existing prefix of base / parts is a link or junction."""
    if is_link(base):
        raise ApplyError(f"{base} is a link or junction")
    for i in range(1, len(parts) + 1):
        if is_link(Path(base, *parts[:i])):
            raise ApplyError(f"{Path(base, *parts[:i])} is a link or junction: never followed")


def _copy_atomic(src, dst):
    """Copy the file `src` to `dst` through a temporary file in dst's folder, then os.replace."""
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=dst.name + ".", suffix=TMP_SUFFIX)
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def backup_before_change(data, from_version, to_version, rel):
    """Copy <data>\\<rel> into the backup of <from>-<to> before the caller changes it. Returns the backup copy's path,
    or None when the data file does not exist (nothing to keep). An existing copy is kept as it is."""
    data, parts = resolved(data), _parts(rel)
    pair = pair_name(from_version, to_version)
    _no_links(data, parts)
    src = Path(data, *parts)
    if not os.path.lexists(src):
        return None
    if not src.is_file():
        raise ApplyError(f"{rel!r} is not a regular file; only files are backed up")
    folder = (BACKUP_DIR, pair, *parts[:-1])
    _no_links(data, folder)
    dst = Path(data, *folder, parts[-1])
    if os.path.lexists(dst):
        if is_link(dst) or not dst.is_file():
            raise ApplyError(f"the backup copy {dst} is not a regular file")
        return dst                                           # the pre-update content: never replaced
    dst.parent.mkdir(parents=True, exist_ok=True)
    _no_links(data, folder)
    _copy_atomic(src, dst)
    log.info("update: %s backed up before %s changes it", rel, to_version)
    return dst


def _backup_files(top):
    """(relative parts, path) of every complete backup copy below `top`; ApplyError on a link or junction."""
    out, stack = [], [()]
    while stack:
        rel = stack.pop()
        with os.scandir(Path(top, *rel)) as it:
            for e in it:
                if e.is_symlink() or e.is_junction() or is_link(e.path):
                    raise ApplyError(f"a link or junction in the backup: {e.path}")
                if e.is_dir(follow_symlinks=False):
                    stack.append(rel + (e.name,))
                elif e.is_file(follow_symlinks=False) and not e.name.endswith(TMP_SUFFIX):
                    out.append((rel + (e.name,), Path(e.path)))
    return sorted(out)


def restore_backup(data, from_version, to_version):
    """Copy every backup copy of <from>-<to> back over its data file (rollback). Returns the number restored (0 when
    there is no backup). Restores what it can, then raises ApplyError if any file was refused or failed."""
    data = resolved(data)
    pair = pair_name(from_version, to_version)
    _no_links(data, (BACKUP_DIR, pair))
    top = Path(data, BACKUP_DIR, pair)
    if not top.is_dir():
        return 0
    restored, problems = 0, []
    for parts, copy in _backup_files(top):
        try:
            _parts("/".join(parts))
            _no_links(data, parts)
            target = Path(data, *parts)
            if os.path.lexists(target) and not target.is_file():
                raise ApplyError(f"{target} is not a regular file")
            target.parent.mkdir(parents=True, exist_ok=True)
            _no_links(data, parts)
            _copy_atomic(copy, target)
            restored += 1
        except (ApplyError, OSError) as e:
            problems.append(f"{Path(*parts)}: {e}")
    if problems:
        raise ApplyError(f"{len(problems)} data file(s) not restored from the update backup: {'; '.join(problems)}")
    log.info("update: %d data file(s) restored from the %s backup", restored, pair)
    return restored


def discard_backup(data, from_version, to_version):
    """Remove the backup folder of <from>-<to> (cleanup.remove_confined's rules). True when it is gone."""
    data = resolved(data)
    parent = data / BACKUP_DIR
    if not os.path.lexists(parent):
        return True
    return remove_confined(parent, pair_name(from_version, to_version), is_pair_name)
