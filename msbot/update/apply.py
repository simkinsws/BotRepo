"""Apply a staged update to an installed build (R4 design A1, A2, A4, A7; OFFLINE, 2026-12-06). Windows only.

    proof = Quiesced(loop_stopped=..., keys_released=..., guard_ended=...)   # the caller's facts, just checked (A2)
    with result.staged as staged:                                           # from Updater.run(); STAGED
        new_state = apply_update(staged, install_root, data_root, quiesced=proof)
    # then the application exits; the launcher starts current.json's `current` (msbot.update.startup)

The package is a ZIP of the one-folder build: APP_EXE and BUNDLE_DIR at the archive's root (install_layout).

What apply does, in order. Any refusal raises an UpdateError and leaves current.json and every existing version folder
unchanged:
  1. Quiescence (A2): `quiesced` must be a Quiesced made by the caller within QUIESCE_MAX_AGE_S, with all three facts
     exactly True. Apply never asks the bot runtime itself. Refused here, the staged package is NOT consumed.
  2. Input (A1): only a StagedPackage from Updater.run(), whose manifest is a VerifiedManifest. The install state must
     be settled (pending null: the running version has proven that it starts), the offer newer than `current`,
     `current` at or above min_version, `current` a complete folder, and the offer not a version that a rollback
     recorded as failed (A5, startup.failed_versions). The user's data root is resolved ONCE (a data root that is a
     junction is followed, as the launcher follows it; review M-4) and must not overlap the install root.
  3. ONE handle (R4 section 6 item 9): the staged file is opened once with CreateFile, share mode read only (no write,
     no delete or rename by any other program while it is open), and never through a link. Its size and SHA-256 are
     checked against the signed manifest from that handle, and the ZIP is extracted from that SAME handle.
  4. Extraction into <root>\\versions\\<new>.partial (the install volume). Every entry is checked first: no absolute
     path, drive letter, ':' (also alternate data streams), backslash, '..' or '.' part, Windows device name or
     character Windows does not allow, no trailing dot or space, no duplicate (case-insensitive), no link, device or
     reparse-point entry, no encryption, only stored or deflated data, and APP_EXE at the root. Bounds: at most
     MAX_ENTRIES entries and MAX_EXTRACT_BYTES (= the manifest's MAX_PACKAGE_BYTES) in total, both checked before and
     while writing; free space for the declared total plus the updater's FREE_MARGIN_BYTES. Files are created
     exclusively ('xb') in folders this call made, each resolving inside the partial folder; afterwards the tree is
     checked for links. A leftover partial folder and an unreferenced leftover <new> folder are removed first
     (cleanup.remove_version_folder's rules).
  5. os.rename(<new>.partial, <new>), then current.json is replaced atomically (install_layout.write_state):
     current = new, previous = the old current, pending = new; under the state lock (startup.state_lock), only if
     current.json still holds the state read in step 2. If that write fails or is refused the new folder is removed.
  6. Success or failure after step 1 and the StagedPackage type check, the staging folder is removed (a staged
     package is used once).

NOT here (M9 / the user's): the Authenticode check of the executables (A1, needs the certificate decision), manifest
freshness, the relaunch itself, any UI. A program running as the same user can change files in a per-user install
folder at any time; these checks protect against a damaged or malformed package, not against such a program."""
import ctypes
import hmac
import logging
import os
import stat
import sys
import time
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .. import install_layout as L
from .cleanup import is_link, remove_version_folder, resolved
from .errors import ApplyError, PackageError
from .manifest import _DEVICES, MAX_PACKAGE_BYTES, is_verified, parse_version
from .startup import failed_versions, state_lock
from .updater import FREE_MARGIN_BYTES, StagedPackage, _free_bytes, _hash_stream

log = logging.getLogger("msbot.update")

QUIESCE_MAX_AGE_S = 30.0               # PROVISIONAL: a quiescence proof older than this is stale
MAX_ENTRIES = 100_000                  # PROVISIONAL: entries in one package (R3 measures the bundle, E-11 / F-07)
MAX_EXTRACT_BYTES = MAX_PACKAGE_BYTES  # PROVISIONAL: the extracted total, the same bound as the package itself
CHUNK_BYTES = 1024 * 1024
_FORBIDDEN = set('<>:"|?*\\/')
_DEVICE_NAMES = _DEVICES | {"CONIN$", "CONOUT$"}
_REPARSE_ATTR = 0x400                  # FILE_ATTRIBUTE_REPARSE_POINT in a ZIP entry's MS-DOS attributes
_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


@dataclass(frozen=True)
class Quiesced:
    """The caller's explicit statement, built from the facts it has just checked, that no session can send input
    while apply runs (A2):
      loop_stopped   the farm / Smart Patrol loop has stopped (and the UI cannot start another one),
      keys_released  every key the loop pressed has been released,
      guard_ended    its key-release guard process has ended (msbot.farm.release_guard).
    Each must be exactly True. `at` is time.monotonic() when the statement was made; apply refuses one older than
    QUIESCE_MAX_AGE_S, so a statement cannot be kept and reused later."""
    loop_stopped: bool
    keys_released: bool
    guard_ended: bool
    at: float = field(default_factory=time.monotonic)


def _require_quiesced(proof):
    if type(proof) is not Quiesced:
        raise ApplyError("apply needs a Quiesced statement: the loop stopped, keys released and the guard ended")
    if not (proof.loop_stopped is True and proof.keys_released is True and proof.guard_ended is True):
        raise ApplyError("apply refused: a session may still be running (loop, keys or key-release guard)")
    age = time.monotonic() - proof.at if isinstance(proof.at, (int, float)) else -1.0
    if not 0.0 <= age <= QUIESCE_MAX_AGE_S:
        raise ApplyError("apply refused: the quiescence statement is stale; check the session again")


# ------------------------------------------------------------------ one handle, write sharing denied (item 9)
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_kernel32 = None


def _k32():
    global _kernel32
    if _kernel32 is None:
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p)
        k.CreateFileW.restype = ctypes.c_void_p
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
        k.CloseHandle.restype = wintypes.BOOL
        _kernel32 = k
    return _kernel32


@contextmanager
def open_exclusive_read(path):
    """A binary file object for `path`, opened ONCE with share mode read only: while it is open no other program can
    open the file for writing, delete it or rename it (Windows refuses with a sharing violation), so the bytes read
    through it are the bytes that were checked. A link or any other reparse point is opened as itself and refused."""
    if sys.platform != "win32":
        raise ApplyError("apply needs Windows (CreateFile share modes)")
    import msvcrt
    k = _k32()
    handle = k.CreateFileW(str(path), _GENERIC_READ, _FILE_SHARE_READ, None, _OPEN_EXISTING,
                           _FILE_ATTRIBUTE_NORMAL | _FILE_FLAG_OPEN_REPARSE_POINT, None)
    if handle is None or handle == _INVALID_HANDLE:
        err = ctypes.get_last_error()
        raise PackageError(f"the staged package could not be opened for apply (Windows error {err}; another program "
                           "may have it open for writing)")
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        k.CloseHandle(handle)
        raise
    f = os.fdopen(fd, "rb")
    try:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise PackageError("the staged package is not a regular file (a link or reparse point is never used)")
        yield f
    finally:
        f.close()


def _check_handle(f, manifest):
    """The signed size and SHA-256, read from the open handle."""
    f.seek(0)
    size, digest = _hash_stream(f, manifest.size)
    if size != manifest.size or not hmac.compare_digest(digest, manifest.sha256):
        raise PackageError("the staged package no longer matches the signed manifest (size or SHA-256)")
    f.seek(0)


# ------------------------------------------------------------------ the entries of the package
def entry_parts(name):
    """(parts, is_dir) for a safe ZIP entry name; PackageError for anything else (see the module docstring)."""
    if not isinstance(name, str) or not name or len(name) > 4096:
        raise PackageError(f"unsafe package entry {name!r}")
    if name.startswith("/") or "\\" in name or ":" in name:
        raise PackageError(f"unsafe package entry {name!r}: absolute path, drive, stream or backslash")
    is_dir = name.endswith("/")
    parts = (name[:-1] if is_dir else name).split("/")
    for p in parts:
        if p in ("", ".", ".."):
            raise PackageError(f"unsafe package entry {name!r}: empty, '.' or '..' part")
        if len(p) > 255 or any(ord(c) < 32 or c in _FORBIDDEN for c in p) or p[-1] in ". ":
            raise PackageError(f"unsafe package entry {name!r}: a name Windows does not keep as written")
        if p.split(".")[0].rstrip(" ").upper() in _DEVICE_NAMES or os.path.isreserved(p):   # incl. COM¹ / LPT¹
            raise PackageError(f"unsafe package entry {name!r}: a Windows device name")
    return tuple(parts), is_dir


def plan_entries(z):
    """The validated entries of ZipFile `z` as (info, parts, is_dir), and the declared total size. PackageError for an
    unsafe name or type, a duplicate, a file that is also a folder, too many entries, a declared total above
    MAX_EXTRACT_BYTES, or no APP_EXE at the root."""
    infos = z.infolist()
    if len(infos) > MAX_ENTRIES:
        raise PackageError(f"the package has more than {MAX_ENTRIES} entries")
    plan, total, seen, files, folders = [], 0, set(), set(), set()
    for info in infos:
        if info.orig_filename != info.filename:              # zipfile rewrote it (a backslash or a NUL byte)
            raise PackageError(f"unsafe package entry {info.orig_filename!r}: backslash or NUL byte")
        parts, is_dir = entry_parts(info.filename)
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode) or (mode and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
            raise PackageError(f"package entry {info.filename!r} is a link or a special file")
        if info.external_attr & _REPARSE_ATTR:
            raise PackageError(f"package entry {info.filename!r} is a reparse point")
        if stat.S_ISDIR(mode) and not is_dir:
            raise PackageError(f"package entry {info.filename!r} is a folder without a trailing '/'")
        if info.flag_bits & 0x1:
            raise PackageError(f"package entry {info.filename!r} is encrypted")
        if info.compress_type not in _METHODS:
            raise PackageError(f"package entry {info.filename!r} uses an unsupported compression method")
        if is_dir and info.file_size:
            raise PackageError(f"package entry {info.filename!r} is a folder with data")
        key = tuple(p.casefold() for p in parts)
        if key in seen:
            raise PackageError(f"package entry {info.filename!r} is a duplicate (names are case-insensitive)")
        seen.add(key)
        (folders if is_dir else files).add(key)
        folders.update(key[:i] for i in range(1, len(key)))
        total += info.file_size
        if total > MAX_EXTRACT_BYTES:
            raise PackageError(f"the package would extract to more than {MAX_EXTRACT_BYTES} bytes")
        plan.append((info, parts, is_dir))
    if files & folders:
        raise PackageError("the package has a file and a folder of the same name")
    if (L.APP_EXE.casefold(),) not in files:
        raise PackageError(f"the package has no {L.APP_EXE} at its root")
    return plan, total


def _inside(path, folder_real):
    real = os.path.normcase(os.path.realpath(path))
    return real.startswith(folder_real + os.sep)


def _copy_entry(z, info, target, budget):
    """Write one entry to `target` (created exclusively); return the bytes written. More than the declared size, or
    more than `budget`, raises PackageError."""
    limit = min(info.file_size, budget)
    written = 0
    with z.open(info) as src, open(target, "xb") as dst:
        while True:
            chunk = src.read(CHUNK_BYTES)
            if not chunk:
                break
            written += len(chunk)
            if written > limit:
                raise PackageError(f"package entry {info.filename!r} is larger than declared or than the bound")
            dst.write(chunk)
    if written != info.file_size:
        raise PackageError(f"package entry {info.filename!r} is shorter than declared")
    return written


def _extract(z, plan, partial):
    """Extract `plan` into the (new, empty) folder `partial`. Folders are made here, one at a time, and never reused if
    something else put them there; every file must resolve inside `partial`."""
    partial_real = os.path.normcase(os.path.realpath(partial))
    made = {()}

    def folder(parts):
        for i in range(1, len(parts) + 1):
            sub = tuple(parts[:i])
            if sub in made:
                continue
            os.mkdir(Path(partial, *sub))                      # FileExistsError if anything else is there
            made.add(sub)
        return Path(partial, *parts)

    budget = MAX_EXTRACT_BYTES
    for info, parts, is_dir in plan:
        if is_dir:
            folder(parts)
            continue
        parent = folder(parts[:-1])
        if is_link(parent) or not (parent == Path(partial) or _inside(parent, partial_real)):
            raise PackageError(f"package entry {info.filename!r} would be written outside the new version folder")
        budget -= _copy_entry(z, info, parent / parts[-1], budget)


def _no_links(folder):
    """PackageError if any entry below `folder` is a link, junction or other reparse point."""
    stack = [folder]
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                if e.is_symlink() or e.is_junction() or is_link(e.path):
                    raise PackageError("a link appeared in the new version folder during extraction")
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)


# ------------------------------------------------------------------ apply
def _require_settled(root, data, manifest):
    """The install state apply starts from; `data` is the data root as apply_update resolved it."""
    try:
        L.separate(root, data)
        state = L.read_state(root)
    except L.LayoutError as e:
        raise ApplyError(f"apply refused: {e}") from None
    if state.pending is not None:
        raise ApplyError("apply refused: the current version has not yet recorded that it starts (pending)")
    current = parse_version(state.current)
    if manifest.version_key <= current:
        raise ApplyError("apply refused: the package is not newer than the installed version (no downgrade)")
    if manifest.min_version_key > current:
        raise ApplyError("apply refused: the installed version is below the package's min_version")
    if manifest.version in failed_versions(data):
        raise ApplyError(f"apply refused: {manifest.version} failed to start before and was rolled back (A5)")
    if not L.startable(root, state.current):
        raise ApplyError("apply refused: the current version's folder is incomplete, so no rollback would be possible")
    versions = Path(root) / L.VERSIONS_DIR
    if is_link(root) or is_link(versions) or not versions.is_dir():
        raise ApplyError("apply refused: the install root or its versions folder is missing or a link")
    return state


def _discard(root, name, data):
    """Remove an extraction this call made, after a failure; a refusal or error is logged, never raised over the
    original error."""
    try:
        remove_version_folder(root, name, data)
    except (ApplyError, OSError) as e:
        log.error("update: %s could not be removed after a failed apply (%s)", name, e)


def apply_update(staged, root, data, *, quiesced):
    """Install `staged` as a new version folder and make it the pending current version (module docstring). Returns
    the new InstallState. Raises ApplyError / PackageError; nothing the launcher starts changes on a refusal."""
    _require_quiesced(quiesced)
    if type(staged) is not StagedPackage or not is_verified(staged.manifest):
        raise ApplyError("apply needs a StagedPackage from Updater.run(), with a verified manifest")
    manifest, root = staged.manifest, Path(root)
    try:
        if data is None:
            raise ApplyError("apply refused: the user's data root is required")
        # ONCE (review M-4), and used for everything below: a data root that is a junction is checked for overlap
        # with the install root as choose_version and mark_started see it, so apply never flips the pointer of an
        # install whose every launch the launcher would then refuse. ApplyError when it cannot be resolved.
        data = resolved(data)
        state = _require_settled(root, data, manifest)
        partial = L.partial_dir(root, manifest.version)
        final = L.version_dir(root, manifest.version)
        remove_version_folder(root, partial.name, data)        # a crashed apply's leftovers (never current / previous)
        remove_version_folder(root, final.name, data)
        with open_exclusive_read(staged.path) as f:
            _check_handle(f, manifest)
            try:
                with zipfile.ZipFile(f) as z:
                    plan, total = plan_entries(z)
                    if _free_bytes(root / L.VERSIONS_DIR) < total + FREE_MARGIN_BYTES:
                        raise PackageError("not enough free disk space to extract the update")
                    os.mkdir(partial)
                    try:
                        _extract(z, plan, partial)
                        _no_links(partial)
                        if not (partial / L.APP_EXE).is_file():
                            raise PackageError(f"the extracted package has no {L.APP_EXE}")
                    except BaseException:
                        _discard(root, partial.name, data)
                        raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, NotImplementedError,
                    RuntimeError, ValueError) as e:
                raise PackageError(f"the package is not a usable ZIP archive ({e})") from e
        try:
            os.rename(partial, final)
        except BaseException:
            _discard(root, partial.name, data)
            raise
        new = L.InstallState(manifest.version, state.current, manifest.version)
        try:
            with state_lock(data):                             # compare-and-swap with the launcher (review M2)
                if L.read_state(root) != state:
                    raise ApplyError("apply refused: current.json changed while the update was extracted")
                L.write_state(root, new)
        except BaseException:
            _discard(root, final.name, data)
            raise
        log.info("update %s applied; pending its first start (previous %s)", manifest.version, state.current)
        return new
    except L.LayoutError as e:
        raise ApplyError(f"apply failed: {e}; the installed version is unchanged") from None
    except OSError as e:
        raise ApplyError(f"apply failed ({e.strerror or e}); the installed version is unchanged") from e
    finally:
        if not staged.cleanup():
            log.warning("update staging folder not removed; the next start's sweep removes it")
