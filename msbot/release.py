"""Which configuration is running: DEVELOPMENT / LAB or CUSTOMER / RELEASE.

Development / lab - a checkout run from source, as every launcher and tool of this repository does today:
    nothing changes. The authorized recording and diagnostic capabilities work as they always did: farm-run
    recordings, alert screenshots, start-up-check snapshots, R-B8 session measurements and evidence frames, the
    environment-controlled diagnostic recorder and decision log, and the lab tools' own (mandatory) evidence.
    Nothing is limited and nothing is ever deleted.

Customer / release - an installed, frozen build (V1 product decision of the user, 2026-12-07):
    screen processing stays in memory. NO screen image - frame, crop, screenshot, evidence picture or video - is
    ever written to disk, by any source: no setting, saved file, consent or environment variable can change that
    (may_write_screen_images(), asked by every writer at its write point). There is no consent control, no
    retention and no recording budget in V1:
      - the session setting 'diagnostic_recording' is False and cannot be switched on (it is never saved);
      - every recording variable is ignored: MSBOT_DIAGNOSTIC_RECORDING, MSBOT_DIAG_RECORD, MSBOT_SMART_PATROL_DRY,
        MSBOT_RB8_EVIDENCE; MSBOT_RELEASE=0 does not turn a frozen build into a development one.
    Calibration the user saves explicitly (character head, name tag and monster templates; map titles) is a local
    setting, not a recording, and is unchanged.

Detailed run diagnostics (0.1.6, owner decisions D-2 and option 1): detailed_diagnostics() below is the ONE rule for how
much TEXT a Smart Patrol run writes (detailed per-tick logs, or a summary and a small events log). It never allows an
image. A development checkout is always detailed; a frozen build is detailed only after the user switched it on in
Settings with the recorded consent (off by default).

The rule lives in this one module, so the eventual installer needs no setting of its own and cannot forget one: a
frozen build IS the release configuration, whatever the environment says. MSBOT_RELEASE=1 selects it from source, to
exercise it in tests and by hand. The release configuration only ever REMOVES capabilities: lab_mode() below is the
one rule every lab capability reads (game input's environment gate included), and it is never true in the release
configuration. No safety mechanism, gate or authorization is loosened by anything in this module.

WHERE FILES LIVE (R1 runtime API, 2026-12-06). The installer, build and update work (R3, R4) calls these and never
edits the start-up files (config, settings model, entry points):

  data_root()            The user's WRITABLE data. The data folders keep their names below it: data_maps (the
                         map-library launchers; data_lab when lab_mode(), never in release), data (the classic
                         launcher) and data_test800. Settings, profiles, calibration and logs are inside them.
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
                         calibration from the checkout's data folders (legacy_root()) into data_root(). It copies only:
                         it never moves, deletes or overwrites the user's data, and data already in the per-user folder
                         always wins. Recordings, logs and caches are not copied, and links / junctions are never
                         followed. It never stops the program's start: any error leaves the copy incomplete, for the
                         next start. The only things it ever removes are its own staging copies, in the hidden folder
                         MIGRATION_STAGING below data_root().

The per-user folder's name (APP_DIR_NAME) is PROVISIONAL: the user's decision."""
import contextlib
import json
import logging
import os
import re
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
MIGRATION_MARKER = "user_data_migration.json"          # in data_root(): the first-start copy is complete
# In data_root(): the one hidden folder of the copy's own bookkeeping, which no store or lister scans. It holds the
# lock (one start copies at a time, also across Windows sessions of the same user), the progress of incomplete starts
# (MIGRATION_PROGRESS: units already settled are never copied again) and one staging folder per start (RUN_NAME:
# process id + random part), from which each unit is renamed into place.
MIGRATION_STAGING = ".migration_staging"
MIGRATION_PROGRESS = "progress.json"
RUN_NAME = re.compile(r"\d+-[0-9a-f]{8}")
RB8_CATALOG = "rb8_catalog"                            # the bundled R-B8 catalog (development: rb8.diagnostics.DEV_CATALOG)
WEB_UI = "msbot/ui/web"                                 # the React interface (webui: npm run build; git-ignored)
# Read-only files a frozen build must bundle, relative to the bundle root. Fonts: none - the interface uses the
# system's Segoe UI and OpenCV's built-in Hershey fonts.
BUNDLED_RESOURCES = ("maps", "library", "lab_titles", "geometry_catalog", "msbot/assets",
                     "msbot/native/rb8_norm2.dll", RB8_CATALOG, WEB_UI)
RELEASE_ENV = "MSBOT_RELEASE"
CUSTOMER_UI_ENV = "MSBOT_CUSTOMER_UI"            # source-only presentation flag: never changes release or authorization
RECORDING_ENV = "MSBOT_DIAGNOSTIC_RECORDING"     # development / lab only: "0" switches the recordings off


def is_frozen(frozen=None):
    """True in a frozen (installed) build."""
    return bool(getattr(sys, "frozen", False) if frozen is None else frozen)


def is_release(env=None, frozen=None):
    """True in the customer / release configuration: a frozen (installed) build - whatever the environment says -
    or MSBOT_RELEASE=1 from source."""
    env = os.environ if env is None else env
    return is_frozen(frozen) or env.get(RELEASE_ENV) == "1"


LAB_ENV = "MSBOT_LAB"                 # set by the Cosmic lab launcher (run_modern_lab.cmd) in a development checkout


def lab_mode(env=None, frozen=None):
    """True only in the authorized Cosmic lab: a development checkout started by the lab launcher (MSBOT_LAB=1).
    The ONE rule for every lab capability, game input included (msbot.farm.input's S1 gate). The customer / release
    configuration - an installed (frozen) build, or MSBOT_RELEASE=1 from source - is NEVER lab mode, whatever the
    environment says (user, 2026-12-06: lab capabilities stay separate from customer distribution)."""
    env = os.environ if env is None else env
    return not is_release(env, frozen) and env.get(LAB_ENV) == "1"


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
    """Where the data lived before the per-user folder: the data folders of the checkout (SOURCE_ROOT). In a frozen
    (PyInstaller) build SOURCE_ROOT is the bundle, which holds no user data - so today only a source run with
    MSBOT_RELEASE=1 finds anything to copy. Where an installed build's earlier data lives is the installer's (R3)."""
    return SOURCE_ROOT


def _is_link(p):
    """A symbolic link or a directory junction: never followed (it can lead outside the data folder, or in a loop)."""
    return os.path.islink(p) or getattr(os.path, "isjunction", lambda _p: False)(p)


def _units(folder):
    """The units of one data folder that the first release start copies (relative paths), in a fixed order. Links and
    junctions are skipped: the data folder, its 'name/*' folders and the units themselves."""
    if _is_link(folder):
        log.warning("user data: %s is a link and is not followed", folder); return
    for spec in MIGRATED:
        if not spec.endswith("/*"):
            if _is_link(folder / spec):
                log.warning("user data: %s is a link and is not followed", folder / spec)
            elif (folder / spec).exists():
                yield Path(spec)
            continue
        base = folder / spec[:-2]
        if _is_link(base):
            log.warning("user data: %s is a link and is not followed", base); continue
        if base.is_dir():
            for child in sorted(base.iterdir(), key=lambda c: c.name):
                if _is_link(child):
                    log.warning("user data: %s is a link and is not followed", child)
                elif not child.name.endswith(".tmp"):
                    yield child.relative_to(folder)


def _not_copied(dirname, names):
    """copytree's filter inside a unit: half-written files (*.tmp), and links and junctions, which copytree would
    otherwise follow (symlinks=True alone does not stop it from recursing into a junction)."""
    skip = set()
    for n in names:
        if n.endswith(".tmp"):
            skip.add(n)
        elif _is_link(os.path.join(dirname, n)):
            log.warning("user data: %s is a link and is not followed", os.path.join(dirname, n)); skip.add(n)
    return skip


def _copy_unit(src, stage, dst):
    """Copy one unit to `stage` (inside this start's own staging folder), then rename it into place - so a unit in the
    data folder is either complete or absent. The destination is never overwritten."""
    stage.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, stage, ignore=_not_copied)
    else:
        shutil.copy2(src, stage)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(dst) or _is_link(dst):                # appeared meanwhile: the user's data wins (also a
                                                             # dangling link or junction; review re-check n2)
        raise FileExistsError(f"{dst} exists")
    os.rename(stage, dst)


@contextlib.contextmanager
def _locked(path):
    """True while this process holds the copy's lock (a byte lock on `path`), False while another start holds it. The
    operating system drops the lock when its process ends, however it ends, so a killed start never blocks the next.
    Windows only (the program's platform); elsewhere always True."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    held = True
    try:
        if sys.platform == "win32":
            import msvcrt
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError:
                held = False
        try:
            yield held
        finally:
            if held and sys.platform == "win32":
                with contextlib.suppress(OSError):
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def _clear_leftovers(staging):
    """Remove the staging folders that killed earlier starts left behind (RUN_NAME), never anything else. Called only
    while holding the lock, when no other start is copying."""
    for p in staging.iterdir():
        if RUN_NAME.fullmatch(p.name) and not _is_link(p) and p.is_dir():
            log.info("user data: removing the staging copy left by an interrupted start (%s)", p.name)
            shutil.rmtree(p, ignore_errors=True)


def _settled(progress):
    """The units that earlier, incomplete starts settled (copied, or kept because the user's data was there)."""
    try:
        return set(json.loads(progress.read_text(encoding="utf-8")).get("settled", []))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, AttributeError, TypeError) as e:
        log.warning("user data: the copy's progress is unreadable (%s); every missing unit is copied", e)
        return set()


def _write_json(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **data}, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def migrate_user_data(old_root=None, new_root=None, env=None, frozen=None):
    """Release configuration, first start: copy settings, profiles and calibration (MIGRATED, in every STORE_FOLDERS
    folder) from `old_root` (legacy_root()) into `new_root` (data_root()).
    - Copies only. It never moves, deletes or overwrites the user's data; recordings, logs and caches are not copied;
      links and junctions are never followed.
    - A unit that already exists in the per-user folder is kept as it is (the user's newer data wins) and nothing is
      merged into it.
    - Once: after a complete run MIGRATION_MARKER records it, and later starts copy nothing. A run with a failed unit
      writes no marker but its progress: the next start tries the failed and the new units again, and never copies a
      unit that an earlier start settled (so a unit the user deleted since stays deleted).
    - It never stops the program's start: any error is logged and leaves the copy "incomplete" for the next start.
    Returns None in development / lab (nothing happens), else {"status", "from", "copied", "kept", "settled",
    "failed"}; status is "migrated", "done before", "incomplete" or "busy" (another start is copying)."""
    if not is_release(env, frozen):
        return None
    out = {"status": "incomplete", "from": "", "copied": [], "kept": [], "settled": [], "failed": []}
    try:
        old = Path(old_root) if old_root is not None else legacy_root()
        new = Path(new_root) if new_root is not None else data_root(env, frozen)
        out["from"] = str(old)
        _migrate(old, new, out)
    except Exception as e:                                   # never the reason a start fails (review M1, 2026-12-06)
        log.error("user data: the first-start copy stopped (%s: %s); the next start tries again", type(e).__name__, e)
        out["status"] = "incomplete"
    return out


def _migrate(old, new, out):
    marker, staging = new / MIGRATION_MARKER, new / MIGRATION_STAGING
    if marker.exists():
        out["status"] = "done before"; return
    staging.mkdir(parents=True, exist_ok=True)
    if _is_link(staging) or not staging.is_dir():            # review re-check n1: never clear or copy through a link
        log.error("user data: %s is a link or not a folder; nothing is copied or removed", staging); return
    with _locked(staging / "lock") as held:
        if not held:
            out["status"] = "busy"; log.info("user data: another start is copying; this one copies nothing"); return
        if marker.exists():                                  # another start finished meanwhile
            out["status"] = "done before"; return
        _clear_leftovers(staging)
        settled = _settled(staging / MIGRATION_PROGRESS)
        run = staging / f"{os.getpid()}-{os.urandom(4).hex()}"     # this start's own staging folder (RUN_NAME)
        try:
            for folder in STORE_FOLDERS:
                try:
                    for rel in _units(old / folder):
                        unit, dst = f"{folder}/{rel.as_posix()}", new / folder / rel
                        if unit in settled:
                            out["settled"].append(unit)
                        elif os.path.lexists(dst) or _is_link(dst):
                            out["kept"].append(unit)
                        else:
                            try:
                                _copy_unit(old / folder / rel, run / folder / rel, dst)
                                out["copied"].append(unit)
                            except Exception as e:
                                log.error("user data: %s could not be copied (%s: %s); the next start tries again",
                                          unit, type(e).__name__, e)
                                out["failed"].append(unit)
                except Exception as e:                       # the folder could not be listed (in whole or in part)
                    log.error("user data: %s could not be listed (%s: %s); the next start tries again", folder,
                              type(e).__name__, e)
                    out["failed"].append(folder)
        finally:
            shutil.rmtree(run, ignore_errors=True)           # this start's own staging copies, never anything else
        if out["failed"]:
            _write_json(staging / MIGRATION_PROGRESS, {"settled": sorted(settled | set(out["copied"]) |
                                                                         set(out["kept"])), "failed": out["failed"]})
        else:
            _write_json(marker, {**out, "status": "migrated"})
            out["status"] = "migrated"
    log.info("user data %s: %d unit(s) copied from %s to %s, %d kept, %d settled by an earlier start, %d failed",
             out["status"], len(out["copied"]), old, new, len(out["kept"]), len(out["settled"]), len(out["failed"]))


NO_SCREEN_IMAGES = "the release configuration never writes screen images to disk"


def may_write_screen_images(env=None, frozen=None):
    """THE release rule (V1, the user's decision of 2026-12-07): may a screen image - a frame, crop, screenshot,
    evidence picture or video - be written to disk? Development / lab: yes, exactly as before. Release: NEVER,
    whatever a setting, saved file or environment variable says. Every writer asks this at its write point."""
    return not is_release(env, frozen)


def recording_default(env=None, frozen=None):
    """The start value of the session setting 'diagnostic_recording'.
    - release: False, and it cannot be switched on (settings_model);
    - development / lab: True - the existing recording and evidence capabilities stay exactly as they are;
      MSBOT_DIAGNOSTIC_RECORDING=0 switches them off for one run."""
    env = os.environ if env is None else env
    return may_write_screen_images(env, frozen) and env.get(RECORDING_ENV) != "0"


def env_recorders_allowed(env=None, frozen=None):
    """May an environment variable alone start a recorder (MSBOT_DIAG_RECORD, MSBOT_SMART_PATROL_DRY)? Only in the
    development / lab configuration."""
    return not is_release(env, frozen)


def recording_room(root=None, env=None, frozen=None):
    """(allowed, detail) for the callers that ask before a recording or snapshot starts. There is no storage budget:
    (True, "") in development / lab, as always; (False, NO_SCREEN_IMAGES) in release. `root` is not used."""
    return (True, "") if may_write_screen_images(env, frozen) else (False, NO_SCREEN_IMAGES)


# ------------------------------------------------------------------ detailed run diagnostics (0.1.6, owner D-2)
DETAILED_KEY = "detailed_diagnostics"         # config.json (msbot.config.OWN_APP_KEYS: written only by save_detailed)
# What switching "Detailed run logs" on means, shown by the Settings page before it is saved and saved with the choice.
# Its figures come from msbot.smart_patrol.app_run (tests/test_v016_duration_logs pins them): about half the per-minute
# caps x 60 (the measured rates), detailed_max_bytes(app_config.MAX_SECONDS) (443.4 MB), RUNS_TOTAL_CAP (2 GiB; a
# detailed Start is refused when one more run might not fit: evidence_room). The detailed files are never pictures.
DETAILED_CONSENT = ("Detailed run logs: every Smart Patrol run also writes detailed text logs (each decision, the "
                    "monster detection and its timing) to the smart_patrol_runs folder in the app's data folder on "
                    "this PC. About 45 MB per hour of play; at most 445 MB for a 300-minute run. Text only, never "
                    "pictures. The app never deletes them: delete old runs yourself. When that folder has no room for "
                    "one more run within about 2 GB, Start is refused until you do.")


def detailed_diagnostics(setting=None, env=None, frozen=None):
    """THE rule (0.1.6, owner decisions D-2 and option 1, 2026-12-12): does a Smart Patrol run write DETAILED text
    diagnostics (the per-tick session.jsonl, rb8_log.jsonl and the R-B8 metrics) or only the STANDARD ones
    (summary.json and a small events log)? -> (on, why). In this order:
      1. a development checkout (not is_release) -> on, ALWAYS: development / lab diagnostics are never removed or
         limited (AGENTS.md), so a saved Off is ignored there. MSBOT_RELEASE=1 from source exercises the release rule;
      2. a frozen (customer or test) build, or MSBOT_RELEASE=1: on ONLY when setting is True - the user's saved choice,
         switched on in Settings with its recorded consent (load_detailed). Anything else - a saved Off, never chosen,
         an unreadable saved value (load_detailed gives None) - is off: standard. There is no other way on: no account,
         role or environment variable turns it on.
    Text only in both modes: may_write_screen_images is a separate rule, unchanged. The caller reads this ONCE when a
    run starts; a running run never changes its mode."""
    if not is_release(env, frozen):
        return True, "development checkout"
    if setting is True:
        return True, "your setting"
    if setting is False:
        return False, "your setting"
    return False, "standard (default)"


def _read_detailed(store):
    """-> (choice, value): load_detailed's choice and the saved value it came from (a dict, or None)."""
    try:
        v = store.load_app().get(DETAILED_KEY)
    except Exception as e:
        log.warning("detailed diagnostics setting unreadable (%s: %s): the default applies", type(e).__name__, e)
        return None, None
    if v is None:
        return None, None
    if isinstance(v, dict) and v.get("on") is False:
        return False, v
    if isinstance(v, dict) and v.get("on") is True and isinstance(v.get("consent"), str) and v["consent"].strip():
        return True, v
    log.warning("detailed diagnostics setting %r ignored: the default applies", v)
    return None, None


def load_detailed(store):
    """The user's saved choice in the data folder's config.json: True (switched on, with its consent text), False, or
    None (never chosen; an unreadable value is ignored and logged). Never raises. A value saved before the app version
    was recorded with it (consent without "version") stays valid."""
    return _read_detailed(store)[0]


def detailed_at_start(store, env=None, frozen=None):
    """The Smart Patrol Start's ONE reading of THE rule -> (on, text): the saved choice (load_detailed) through
    detailed_diagnostics, and the ONE log text naming the mode and its reason, e.g. "detailed run logs: on (your
    setting, consented 2026-12-12 10:00:00)", "detailed run logs: on (development checkout)", "standard run logs
    (your setting)", "standard run logs (default)". Never raises for an unreadable saved value (standard)."""
    choice, value = _read_detailed(store)
    on, why = detailed_diagnostics(choice, env, frozen)
    if not on:
        return False, f"standard run logs ({'default' if why == 'standard (default)' else why})"
    when = value.get("time") if why == "your setting" and isinstance(value, dict) else None
    return True, f"detailed run logs: on ({why}" + (f", consented {when})" if isinstance(when, str) else ")")


def save_detailed(store, on):
    """Save the user's choice (config.json, msbot.config.OWN_APP_KEYS: the per-user data folder, which Auto Update keeps
    and the first release start copies from the checkout). Switching on records the consent text the user confirmed
    (DETAILED_CONSENT; the caller checked it); every choice records its time and the app version (msbot.version).
    Raises ValueError for anything but True / False, OSError when the file cannot be written."""
    from .version import VERSION
    if on is not True and on is not False:
        raise ValueError(f"detailed diagnostics: expected True or False, not {on!r}")
    value = {"on": on, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "version": VERSION}
    if on:
        value["consent"] = DETAILED_CONSENT
    store.set_app_value(DETAILED_KEY, value)
    log.info("detailed diagnostics: %s (your setting; used from the next Start)", "on" if on else "off")


def customer_ui(env=None, frozen=None):
    """Source-only customer-presentation mode. It affects only the interface host: never release mode,
    authorization, lab mode, logging, licensing or data configuration."""
    env = os.environ if env is None else env
    return not is_release(env, frozen) and env.get(CUSTOMER_UI_ENV) == "1"


def customer_presentation(env=None, frozen=None):
    """The presentation mode sent to the React shell: actual customer/release builds or the source-only flag.
    It never changes is_release(), lab_mode(), authorization or data configuration."""
    env = os.environ if env is None else env
    return is_release(env, frozen) or customer_ui(env, frozen)
