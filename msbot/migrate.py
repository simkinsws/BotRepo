"""Safe, repeatable upgrades of the user's data folder (data_maps).

Before the first start of a new storage version, the whole data folder is copied to
<folder>.bak-<step>-<time> next to it and the copy is verified (same files, same sizes). Only then is the step
recorded in <folder>/migrations.json, so it runs once; if the copy fails, nothing is recorded, the bot does not open
a map and the next start tries again. The data folder itself is never deleted or rewritten here.

Restore the previous working state: close the bot, rename the data folder away, rename the backup to the data folder's
name, and (for the code) check out the git tag pre-phase2.
"""
import json
import logging
import os
import shutil
import time
from pathlib import Path

log = logging.getLogger("msbot.migrate")

MARKER = "migrations.json"
PHASE2 = "phase2-library"


def done(root):
    f = Path(root) / MARKER
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


def _files(d):
    return {str(p.relative_to(d)): p.stat().st_size for p in Path(d).rglob("*") if p.is_file()}


def backup_once(root, step=PHASE2, now=None):
    """Back the data folder up once for `step`. Returns the backup folder (None if already done or nothing to keep).
    Raises OSError when the backup cannot be made - the caller must then not continue."""
    root = Path(root)
    record = done(root)
    if step in record:
        return None
    dst = None
    if root.exists() and any(p for p in root.iterdir() if p.name != MARKER):
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        dst = root.parent / f"{root.name}.bak-{step}-{stamp}"
        if dst.exists():
            raise OSError(f"backup folder {dst} already exists")
        shutil.copytree(root, dst)
        if _files(dst) != _files(root):
            raise OSError(f"backup {dst} is incomplete")
        log.info("data folder backed up before %s: %s", step, dst)
    root.mkdir(parents=True, exist_ok=True)
    record[step] = {"done": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
                    "backup": dst.name if dst else None}
    tmp = root / (MARKER + ".tmp")
    tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(tmp, root / MARKER)
    return dst
