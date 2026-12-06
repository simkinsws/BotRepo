"""Which configuration is running: DEVELOPMENT / LAB or CUSTOMER / RELEASE.

Development / lab - a checkout run from source, as every launcher and tool of this repository does today:
    nothing changes. The authorized recording and diagnostic capabilities work as they always did: farm-run
    recordings, alert screenshots, start-up-check snapshots, R-B8 session measurements and evidence frames, the
    environment-controlled diagnostic recorder and decision log, and the lab tools' own (mandatory) evidence.
    Nothing is limited and nothing is ever deleted.

Customer / release - an installed, frozen build:
    privacy first. Frames are processed in RAM. No frame, screenshot or recording is written to disk unless the USER
    consented in THIS session, in the running program:
      - the session setting 'diagnostic_recording' starts False and is never saved;
      - NO environment variable can switch recording on (a variable can be set by accident, by another program or
        for a whole machine - that is not consent):
          MSBOT_DIAGNOSTIC_RECORDING   ignored (the setting starts False whatever it says);
          MSBOT_DIAG_RECORD            ignored (the every-frame recorder is a development / lab tool);
          MSBOT_SMART_PATROL_DRY       ignored (the decision log is a development / lab tool);
          MSBOT_RB8_EVIDENCE           alone writes nothing; it only adds evidence frames to a CONSENTED recording;
          MSBOT_RELEASE=0              does not turn a frozen build into a development one;
      - the setting can be switched on only with the USER_CONSENT token, which the (future) consent control passes
        after asking the user - no other code path can enable it;
      - one recording is bounded (RECORDING_LIMITS) and all recordings together have a storage budget
        (RECORDING_BUDGET_BYTES). The program never deletes a recording: a full budget stops NEW recordings until
        the user removes old ones.

The rule lives in this one module, so the eventual installer needs no setting of its own and cannot forget one: a
frozen build IS the release configuration, whatever the environment says. MSBOT_RELEASE=1 selects it from source, to
exercise it in tests and by hand. Safety mechanisms, gates and authorization do not depend on this module.

WHERE FILES LIVE (R1 runtime API, 2026-12-06). The installer, build and update work (R3, R4) calls these and never
edits the start-up files (config, settings model, entry points):

  data_root()            The user's WRITABLE data. The data folders keep their names below it: data_maps (the
                         map-library launchers; data_lab with MSBOT_LAB=1), data (the classic launcher) and
                         data_test800. Settings, profiles, calibration, logs and consented recordings are inside them.
                           development / lab: SOURCE_ROOT, the checkout - every path is exactly as before;
                           release: user_folder() = %LOCALAPPDATA%\\<APP_DIR_NAME>, never beside the program.
  resource_root()        The READ-ONLY files the program ships. From source: SOURCE_ROOT. A frozen build: its bundle
                         (sys._MEIPASS; without it the EXE's folder). It follows the FROZEN flag only: MSBOT_RELEASE=1
                         from source still reads the checkout's files.
  resource_path(rel)     resource_root() / rel: the one resolver for bundled files. Every path in BUNDLED_RESOURCES is
                         bundled at that same relative place (RB8_CATALOG: the R-B8 catalog, which lives outside the
                         checkout in development). Modules that find their files next to their own package (geometry
                         catalog, assets, native binary) resolve to the same place, because a frozen build keeps the
                         package layout under the bundle.
  migrate_user_data()    Release only, at the first start (the entry points call it): copies settings, profiles and
                         calibration from beside the program (legacy_root()) into data_root(). It copies only: it never
                         moves, deletes or overwrites the user's data, and data already in the per-user folder always
                         wins. Recordings, logs and caches are not copied. The only thing it ever removes is its own
                         incomplete staging copy (a name ending in STAGING) of a unit it was copying.

The program never deletes a recording (F-04 retention is not decided). The per-user folder's name (APP_DIR_NAME) is
PROVISIONAL: the user's decision."""
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

log = logging.getLogger("msbot.release")
SOURCE_ROOT = Path(__file__).resolve().parent.parent   # the folder that holds the msbot package (= config.PROJECT_DIR)
APP_DIR_NAME = "MS Farm Bot"                           # PROVISIONAL name of the per-user folder (the user's decision)
STORE_FOLDERS = ("data", "data_maps", "data_lab", "data_test800")      # the data folders, below data_root()
# What the first release start copies from each data folder: a name is one unit; "name/*" makes each entry inside it
# one unit (one profile, one map's settings, one client's map titles). A unit that already exists is never touched.
MIGRATED = ("config.json", "character", "profiles/*", "map_settings/*", "map_titles/*")
MIGRATION_MARKER = "user_data_migration.json"          # in data_root(): the first-start copy was done
STAGING = ".migrating"                                 # suffix of a unit while it is being copied
RB8_CATALOG = "rb8_catalog"                            # the bundled R-B8 catalog (development: rb8.diagnostics.DEV_CATALOG)
# Read-only files a frozen build must bundle, relative to the bundle root. Fonts: none - the interface uses the
# system's Segoe UI and OpenCV's built-in Hershey fonts.
BUNDLED_RESOURCES = ("maps", "library", "lab_titles", "geometry_catalog", "msbot/assets",
                     "msbot/native/rb8_norm2.dll", RB8_CATALOG)
RELEASE_ENV = "MSBOT_RELEASE"
RECORDING_ENV = "MSBOT_DIAGNOSTIC_RECORDING"     # development / lab only: "0" switches the recordings off
USER_CONSENT = object()                          # passed as `source` by the control that asked the user (release)

# Bounds of ONE consented recording in the release configuration. Development / lab recordings are not limited.
RECORDING_LIMITS = {"series": 100_000,       # samples kept in RAM per measure (R-B8 session measurements)
                    "lines": 500_000,        # lines of one metrics file (about 50 MB)
                    "evidence": 3_000}       # evidence frames of one R-B8 session
# All consented recordings of a release installation together, checked before a NEW one starts (so the total can
# pass the budget by at most the one recording that was running). PROVISIONAL value: one full farm-run recording is
# about 90-135 MB (1,500 crops; measured on lab runs), so the budget holds roughly eight of them.
RECORDING_FOLDERS = ("farm_runs", "alerts", "diagnostics", "rb8_sessions")     # under the data folder
RECORDING_BUDGET_BYTES = 1024 ** 3


def is_frozen(frozen=None):
    """True in a frozen (installed) build."""
    return bool(getattr(sys, "frozen", False) if frozen is None else frozen)


def is_release(env=None, frozen=None):
    """True in the customer / release configuration: a frozen (installed) build - whatever the environment says -
    or MSBOT_RELEASE=1 from source."""
    env = os.environ if env is None else env
    return is_frozen(frozen) or env.get(RELEASE_ENV) == "1"


# ------------------------------------------------------------------ where files live (see the module docstring)
def resource_root(frozen=None):
    """The root of the program's READ-ONLY files: the checkout from source, the bundle in a frozen build."""
    if not is_frozen(frozen):
        return SOURCE_ROOT
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(sys.executable).resolve().parent


def resource_path(rel, frozen=None):
    """A bundled read-only file or folder: resource_root() / rel. `rel` stays inside the root."""
    p = Path(rel)
    if p.is_absolute() or p.drive or p.root or ".." in p.parts:
        raise ValueError(f"a resource path is relative to the program's own files: {rel!r}")
    return resource_root(frozen) / p


def user_folder(env=None):
    """The release configuration's per-user data folder: %LOCALAPPDATA%\\<APP_DIR_NAME>."""
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or ""
    return (Path(base) if os.path.isabs(base) else Path.home() / "AppData" / "Local") / APP_DIR_NAME


def data_root(env=None, frozen=None):
    """The root of the user's WRITABLE data: the checkout in development / lab (every path as before), the per-user
    folder in the release configuration."""
    return user_folder(env) if is_release(env, frozen) else SOURCE_ROOT


def legacy_root():
    """Where the data lived before the per-user folder: beside the program (the folder that holds the msbot package)."""
    return SOURCE_ROOT


def _units(folder):
    """The units of one data folder that the first release start copies (relative paths), in a fixed order."""
    for spec in MIGRATED:
        if not spec.endswith("/*"):
            if (folder / spec).exists():
                yield Path(spec)
            continue
        base = folder / spec[:-2]
        if base.is_dir():
            for child in sorted(base.iterdir(), key=lambda c: c.name):
                if not child.name.endswith((STAGING, ".tmp")):
                    yield child.relative_to(folder)


def _discard_staging(stage):
    """Remove this module's own incomplete copy (a name ending in STAGING). Never anything else."""
    if not stage.name.endswith(STAGING):
        raise ValueError(f"not a staging copy: {stage}")
    if stage.is_dir():
        shutil.rmtree(stage, ignore_errors=True)
    elif stage.exists():
        try:
            stage.unlink()
        except OSError:
            pass


def _copy_unit(src, dst):
    """Copy one unit to a staging name, then rename it into place - so a unit is either complete or absent. Raises
    OSError; the destination is never overwritten."""
    stage = dst.with_name(dst.name + STAGING)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _discard_staging(stage)                                  # left by an interrupted earlier start
    try:
        if src.is_dir():
            shutil.copytree(src, stage, ignore=shutil.ignore_patterns("*.tmp", "*" + STAGING))
        else:
            shutil.copy2(src, stage)
        if dst.exists():                                     # appeared meanwhile: the user's data wins
            raise FileExistsError(f"{dst} exists")
        os.rename(stage, dst)
    except BaseException:
        _discard_staging(stage)
        raise


def migrate_user_data(old_root=None, new_root=None, env=None, frozen=None):
    """Release configuration, first start: copy settings, profiles and calibration (MIGRATED, in every STORE_FOLDERS
    folder) from `old_root` (legacy_root()) into `new_root` (data_root()).
    - Copies only. It never moves, deletes or overwrites the user's data; recordings, logs and caches are not copied.
    - A unit that already exists in the per-user folder is kept as it is (the user's newer data wins) and nothing is
      merged into it.
    - Once: after a complete run MIGRATION_MARKER records it, and later starts copy nothing. A run with a failed unit
      writes no marker, so the next start tries the missing units again (idempotent: what was copied is kept).
    Returns None in development / lab (nothing happens), else {"status", "from", "copied", "kept", "failed"}."""
    if not is_release(env, frozen):
        return None
    old = Path(old_root) if old_root is not None else legacy_root()
    new = Path(new_root) if new_root is not None else data_root(env, frozen)
    marker = new / MIGRATION_MARKER
    out = {"status": "done before", "from": str(old), "copied": [], "kept": [], "failed": []}
    if marker.exists():
        return out
    for folder in STORE_FOLDERS:
        for rel in _units(old / folder):
            unit, dst = f"{folder}/{rel.as_posix()}", new / folder / rel
            if dst.exists() or dst.is_symlink():
                out["kept"].append(unit); continue
            try:
                _copy_unit(old / folder / rel, dst)
                out["copied"].append(unit)
            except OSError as e:
                log.error("user data: %s could not be copied (%s); the next start tries again", unit, e)
                out["failed"].append(unit)
    out["status"] = "incomplete" if out["failed"] else "migrated"
    if not out["failed"]:
        try:
            new.mkdir(parents=True, exist_ok=True)
            tmp = marker.with_name(marker.name + ".tmp")
            tmp.write_text(json.dumps({"done": time.strftime("%Y-%m-%d %H:%M:%S"), **out}, indent=1),
                           encoding="utf-8")
            os.replace(tmp, marker)
        except OSError as e:
            log.error("user data: the copy could not be recorded (%s); the next start checks again", e)
            out["status"] = "incomplete"
    log.info("user data %s: %d unit(s) copied from %s to %s, %d kept, %d failed", out["status"], len(out["copied"]),
             old, new, len(out["kept"]), len(out["failed"]))
    return out


def recording_default(env=None, frozen=None):
    """The start value of the session setting 'diagnostic_recording' (may recordings be written to disk?).
    - release: ALWAYS False. Nothing in the environment changes that.
    - development / lab: True - the existing recording and evidence capabilities stay exactly as they are;
      MSBOT_DIAGNOSTIC_RECORDING=0 switches them off for one run."""
    env = os.environ if env is None else env
    if is_release(env, frozen):
        return False
    return env.get(RECORDING_ENV) != "0"


def may_enable_recording(source, env=None, frozen=None):
    """May 'diagnostic_recording' be switched ON by this caller? Development / lab: always. Release: only with the
    USER_CONSENT token - the control that asked the user."""
    return not is_release(env, frozen) or source is USER_CONSENT


def env_recorders_allowed(env=None, frozen=None):
    """May an environment variable alone start a recorder (MSBOT_DIAG_RECORD, MSBOT_SMART_PATROL_DRY)? Only in the
    development / lab configuration."""
    return not is_release(env, frozen)


def recording_limits(env=None, frozen=None):
    """The bounds of one recording: RECORDING_LIMITS in the release configuration, None (as before) otherwise."""
    return dict(RECORDING_LIMITS) if is_release(env, frozen) else None


def recorded_bytes(root):
    """Bytes of every recording stored under the data folder `root` (the folders the program records into)."""
    total, stack = 0, [os.path.join(str(root), f) for f in RECORDING_FOLDERS]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:                              # a folder that does not exist (yet) or cannot be read
            continue
    return total


def recording_room(root, env=None, frozen=None):
    """(room, detail). Development / lab: always (True, ""): no budget; lab evidence is never limited here.
    Release: True while the recordings already stored are below RECORDING_BUDGET_BYTES. Nothing is deleted by the
    program - when the budget is used up, new recordings do not start until the user removes old ones."""
    if not is_release(env, frozen):
        return True, ""
    used = recorded_bytes(root)
    if used < RECORDING_BUDGET_BYTES:
        return True, ""
    why = (f"recording storage is full ({used / 2 ** 20:.0f} MB of {RECORDING_BUDGET_BYTES / 2 ** 20:.0f} MB): "
           f"remove old recordings to record again")
    log.warning("no new recording: %s", why)
    return False, why
