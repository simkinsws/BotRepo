"""INSTALL LAYOUT CONTRACT of an installed (frozen) build. R3, 2026-12-06. R4's apply / rollback (M9) builds on it.

The names below are a contract: the installer (release_build/installer.iss), the launcher (release_build/launcher.py)
and the updater all depend on them. Do not rename one without a migration for installed copies.

  <install root>                     install_root(): %LOCALAPPDATA%\\Programs\\<release.APP_DIR_NAME>. PER-USER: the
                                     installer needs no administrator rights (Inno Setup PrivilegesRequired=lowest,
                                     {userpf}) and an update never needs UAC. This is the DEFAULT: a first install may
                                     choose another folder (protected in installer.iss [Code]; user, 2026-12-07), so
                                     code finds the root of a running build from its own EXE (running_install()), never
                                     from this default.
  <root>\\MSFarmBot.exe               LAUNCHER_EXE: the stable start point (the Start-menu shortcut). It reads
                                     STATE_FILE and starts the current APP_EXE (watching a pending one). It keeps no state
                                     and is never an input host (the key-release guard is the application EXE itself).
  <root>\\current.json                STATE_FILE: which version is active (format below). Written only atomically
                                     (write_state(): a temporary file in the same folder, then os.replace).
  <root>\\versions\\<x.y.z>\\           version_dir(): one COMPLETE one-folder build per version, side by side. A version
                                     folder is never changed once complete: a new version is a new folder, so the
                                     previous one stays runnable for a rollback.
      MSFarmBot.exe                  APP_EXE: the application. Started with msbot.farm.release_guard.FROZEN_FLAG it is
                                     also its own key-release guard.
      _internal\\                     BUNDLE_DIR: the bundle (sys._MEIPASS) = msbot.release.resource_root(): read-only.
  <root>\\versions\\<x.y.z>.partial\\   partial_dir(): an extraction in progress (R4 apply). Never started, never named in
                                     STATE_FILE; a leftover is not a version.

current.json, a UTF-8 JSON object with exactly these keys:
  {"format": "msbot-install/1", "current": "1.0.1", "previous": "1.0.0", "pending": "1.0.1"}
  current   the version the launcher starts. MAJOR.MINOR.PATCH in the update manifest's grammar
            (msbot.update.manifest.parse_version), so a version folder and a signed update name versions alike.
  previous  null, or the version kept for a rollback (never == current).
  pending   null, or == current: current was just applied and has not yet proven that it starts (R4 design A4 / A5).
            Set and cleared by the updater (M9); the installer writes null.

USER DATA lives only under msbot.release.data_root() (release: %LOCALAPPDATA%\\<APP_DIR_NAME>): settings, profiles,
calibration, logs and consented recordings. Nothing under the install root is user data, so an update or an uninstall
may replace or remove any file there. separate() refuses two roots of which one contains the other.

NOT HERE (R4 / M9): extraction, moving the pointer between versions, rollback, removal of old versions, the record that
a version started."""
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from . import release
from .update.manifest import parse_version

PROGRAMS = "Programs"                     # %LOCALAPPDATA%\Programs: Windows' per-user program folder ({userpf})
LAUNCHER_EXE = "MSFarmBot.exe"            # in the install root
APP_EXE = "MSFarmBot.exe"                 # in each version folder (the PyInstaller one-folder build)
BUNDLE_DIR = "_internal"                  # PyInstaller 6 one-folder: the bundle beside APP_EXE (sys._MEIPASS)
VERSIONS_DIR = "versions"
PARTIAL_SUFFIX = ".partial"
STATE_FILE = "current.json"
STATE_FORMAT = "msbot-install/1"
STATE_KEYS = ("format", "current", "previous", "pending")
MAX_STATE_BYTES = 4096


class LayoutError(Exception):
    """The install layout or its state file is missing, unreadable or invalid. Callers fail closed: nothing is
    started or changed on a guess."""


def install_root(env=None):
    """The default install root: %LOCALAPPDATA%\\Programs\\<APP_DIR_NAME> (the same %LOCALAPPDATA% rule as the per-user
    data folder, msbot.release.user_folder)."""
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or ""
    local = Path(base) if os.path.isabs(base) else Path.home() / "AppData" / "Local"
    return local / PROGRAMS / release.APP_DIR_NAME


def _version(v):
    try:
        parse_version(v)
    except ValueError as e:
        raise LayoutError(str(e)) from None
    return v


def version_dir(root, version):
    """<root>\\versions\\<version>; the version must be a strict MAJOR.MINOR.PATCH (so no path can be built from it)."""
    return Path(root) / VERSIONS_DIR / _version(version)


def partial_dir(root, version):
    """<root>\\versions\\<version>.partial: where an update is extracted before it becomes a version folder."""
    return Path(root) / VERSIONS_DIR / (_version(version) + PARTIAL_SUFFIX)


def app_exe(root, version):
    return version_dir(root, version) / APP_EXE


def _is_link(p):
    return os.path.islink(p) or getattr(os.path, "isjunction", lambda _p: False)(p)


def startable(root, version):
    """True when <root>\\versions\\<version> is a complete version folder: a real folder (not a link or junction)
    holding APP_EXE as a regular file."""
    try:
        d = version_dir(root, version)
    except LayoutError:
        return False
    exe = d / APP_EXE
    return d.is_dir() and not _is_link(d) and exe.is_file() and not _is_link(exe)


def installed_versions(root):
    """The complete version folders below <root>\\versions, oldest first. Partial extractions, other names, files,
    links and folders without APP_EXE are not versions."""
    d = Path(root) / VERSIONS_DIR
    try:
        names = [p.name for p in d.iterdir()]
    except OSError:
        return ()
    found = []
    for n in names:
        try:
            key = parse_version(n)
        except ValueError:
            continue
        if startable(root, n):
            found.append((key, n))
    return tuple(n for _, n in sorted(found))


@dataclass(frozen=True)
class InstallState:
    """The content of current.json, validated on construction."""
    current: str
    previous: str = None
    pending: str = None

    def __post_init__(self):
        _version(self.current)
        if self.previous is not None:
            _version(self.previous)
            if self.previous == self.current:
                raise LayoutError("previous must differ from current")
        if self.pending is not None and self.pending != self.current:
            raise LayoutError("pending must be null or equal to current")

    def to_json(self):
        return json.dumps({"format": STATE_FORMAT, "current": self.current, "previous": self.previous,
                           "pending": self.pending}, indent=1) + "\n"


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise LayoutError(f"duplicate key in {STATE_FILE}: {k!r}")
        out[k] = v
    return out


def _no_constant(name):
    raise LayoutError(f"{name} is not allowed in {STATE_FILE}")


def parse_state(raw):
    """InstallState from the bytes of current.json; LayoutError for anything but the exact format."""
    if not isinstance(raw, bytes) or len(raw) > MAX_STATE_BYTES:
        raise LayoutError(f"{STATE_FILE} is too large or not bytes")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except UnicodeDecodeError as e:
        raise LayoutError(f"{STATE_FILE} is not UTF-8: {e}") from None
    except ValueError as e:                                  # JSONDecodeError
        raise LayoutError(f"{STATE_FILE} is not JSON: {e}") from None
    if not isinstance(data, dict) or set(data) != set(STATE_KEYS):
        raise LayoutError(f"{STATE_FILE} must be an object with exactly the keys {STATE_KEYS}")
    if data["format"] != STATE_FORMAT:
        raise LayoutError(f"unknown {STATE_FILE} format: {data['format']!r}")
    for k in ("current", "previous", "pending"):
        if data[k] is not None and not isinstance(data[k], str):
            raise LayoutError(f"{k} must be a version string or null")
    if data["current"] is None:
        raise LayoutError("current is required")
    return InstallState(data["current"], data["previous"], data["pending"])


def read_state(root):
    """The validated state of the install at `root`. LayoutError when it is missing, unreadable or invalid."""
    p = Path(root) / STATE_FILE
    try:
        with open(p, "rb") as f:
            raw = f.read(MAX_STATE_BYTES + 1)
    except OSError as e:
        raise LayoutError(f"{p} cannot be read ({type(e).__name__})") from None
    return parse_state(raw)


def write_state(root, state):
    """Replace <root>\\current.json atomically: the new content goes to a temporary file in the same folder, then
    os.replace. On any failure the old file is unchanged and the temporary file is removed."""
    if not isinstance(state, InstallState):
        raise LayoutError("write_state needs an InstallState")
    root = Path(root)
    tmp = root / f"{STATE_FILE}.{os.getpid()}.tmp"
    try:
        with open(tmp, "x", encoding="utf-8", newline="\n") as f:
            f.write(state.to_json()); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, root / STATE_FILE)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def running_install(executable=None, frozen=None):
    """(install root, version) when this process is a frozen build started from <root>\\versions\\<x.y.z>\\APP_EXE;
    None from source, or for a build that does not sit in that layout."""
    if not release.is_frozen(frozen):
        return None
    exe = Path(sys.executable if executable is None else executable)
    vdir = exe.parent
    if exe.name.lower() != APP_EXE.lower() or vdir.parent.name.lower() != VERSIONS_DIR:
        return None
    try:
        parse_version(vdir.name)
    except ValueError:
        return None
    return vdir.parent.parent, vdir.name


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")


def separate(install, data):
    """LayoutError unless the install root and the user's data root are disjoint (neither contains the other):
    user data must never sit in a folder that an update or an uninstall replaces."""
    a, b = _norm(install), _norm(data)
    if a == b or b.startswith(a + os.sep) or a.startswith(b + os.sep):
        raise LayoutError(f"the install folder {install} and the user data folder {data} overlap")
    return True
