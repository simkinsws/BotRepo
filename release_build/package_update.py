"""Build an update package and its signed manifest from a one-folder build (M9, F-14). Developer tool, never bundled
(release_build is excluded from every build). OFFLINE: it reads a build folder and writes two files.

    from release_build.package_update import build_update
    files = build_update(r"...\\dist\\MSFarmBot-app", r"...\\update-out", version="1.0.1", min_version="1.0.0",
                         notes="...", sign=signer)      # signer(message) -> 64-byte ECDSA P-256 r || s

Output, in `out` (created if missing; existing files are never replaced):
  MSFarmBot-<version>.zip   the package (msbot.update.apply's contract): APP_EXE and BUNDLE_DIR/ at the archive root,
                            every other file of the build folder too (for example the licence notices), '/' separators,
                            stored or deflated, a fixed timestamp (the same build folder gives the same bytes).
  update-manifest.json      msbot.update.manifest's signed manifest: version, min_version, the package's name, exact
                            size and SHA-256, the notes; signed by `sign`.
Both go to the update source (msbot.update.source.LocalFileSource reads exactly this pair).

Refused (PackageError / ManifestError / SignatureError; nothing is left behind): a build folder without APP_EXE or
BUNDLE_DIR, a link, junction or other reparse point anywhere in it, an entry name or a size that apply would refuse
(the archive is checked with apply's own plan_entries before it is signed), an output folder inside the build folder,
an existing output file, a signer that does not return 64 bytes. A `<package>.part` file left over from an interrupted
build is reported (delete it by hand); the builder never removes a file it did not create in the same call.

THE KEY: `sign` is the caller's. No key is read, stored or generated here. The release key's custody is open (R4
section 6 item 2, the user's decision) and msbot.update.keys.TRUSTED_PUBLIC_KEYS stays EMPTY until then, so no
installed build accepts a package signed today; the tests sign with an ephemeral CNG test key. NOT here: Authenticode,
manifest freshness (expires / sequence), hosting."""
import hashlib
import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path

from msbot import install_layout as L
from msbot.update.apply import entry_parts, plan_entries
from msbot.update.cleanup import is_link
from msbot.update.errors import PackageError
from msbot.update.manifest import Manifest, encode_manifest
from msbot.update.source import MANIFEST_NAME
from msbot.version import VERSION

DATE_TIME = (1980, 1, 1, 0, 0, 0)          # the ZIP format's earliest time: the same input gives the same archive
FILE_ATTR = 0o100644 << 16                 # a regular file (Unix mode in the high word)
DIR_ATTR = (0o40755 << 16) | 0x10          # a folder (and MS-DOS FILE_ATTRIBUTE_DIRECTORY)
CHUNK = 1024 * 1024
METHODS = (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)


@dataclass(frozen=True)
class UpdateFiles:
    package: Path                          # <out>\\MSFarmBot-<version>.zip
    manifest_file: Path                    # <out>\\update-manifest.json
    manifest: Manifest                     # what was signed (not a VerifiedManifest: verify the file to trust it)


def package_name(version):
    return f"{L.APP_EXE[:-len('.exe')]}-{version}.zip"


def _entries(app_dir):
    """[(archive name, path, is_dir)] of the build folder, sorted; PackageError on a link or an unsafe name."""
    out, stack = [], [()]
    while stack:
        rel = stack.pop()
        with os.scandir(Path(app_dir, *rel)) as it:
            for e in it:
                parts = rel + (e.name,)
                if e.is_symlink() or e.is_junction() or is_link(e.path):
                    raise PackageError(f"the build folder holds a link or junction: {'/'.join(parts)}")
                if e.is_dir(follow_symlinks=False):
                    out.append(("/".join(parts) + "/", Path(e.path), True))
                    stack.append(parts)
                elif e.is_file(follow_symlinks=False):
                    out.append(("/".join(parts), Path(e.path), False))
                else:
                    raise PackageError(f"the build folder holds a special file: {'/'.join(parts)}")
    for name, _path, _is_dir in out:
        entry_parts(name)                                    # apply's own name rules
    return sorted(out, key=lambda e: e[0])


def build_zip(app_dir, zip_path, method=zipfile.ZIP_DEFLATED):
    """Write the package ZIP of the one-folder build `app_dir` to the NEW file `zip_path`. Returns (size, sha256).
    The archive is re-read and checked with msbot.update.apply.plan_entries; on any failure the file is removed."""
    app_dir, zip_path = Path(app_dir), Path(zip_path)
    if method not in METHODS:
        raise PackageError("the package is stored or deflated")
    if is_link(app_dir) or not app_dir.is_dir():
        raise PackageError(f"{app_dir} is not a build folder (or it is a link)")
    if not (app_dir / L.APP_EXE).is_file() or is_link(app_dir / L.APP_EXE):
        raise PackageError(f"the build folder has no {L.APP_EXE}")
    if not (app_dir / L.BUNDLE_DIR).is_dir() or is_link(app_dir / L.BUNDLE_DIR):
        raise PackageError(f"the build folder has no {L.BUNDLE_DIR} folder")
    entries = _entries(app_dir)
    try:
        with zipfile.ZipFile(zip_path, "x", compression=method) as z:
            for name, path, is_dir in entries:
                info = zipfile.ZipInfo(name, date_time=DATE_TIME)
                info.compress_type = zipfile.ZIP_STORED if is_dir else method
                info.external_attr = DIR_ATTR if is_dir else FILE_ATTR
                if is_dir:
                    z.writestr(info, b"")
                    continue
                info.file_size = os.stat(path).st_size
                with open(path, "rb") as src, z.open(info, "w", force_zip64=info.file_size > 0x7FFFFFFF) as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
    except FileExistsError:
        raise PackageError(f"{zip_path} already exists: an existing package is never replaced") from None
    except BaseException:
        _remove(zip_path)
        raise
    try:
        with zipfile.ZipFile(zip_path) as z:
            plan_entries(z)                                  # exactly what apply will check
        digest, size = hashlib.sha256(), 0
        with open(zip_path, "rb") as f:
            while chunk := f.read(CHUNK):
                size += len(chunk)
                digest.update(chunk)
    except BaseException:
        _remove(zip_path)
        raise
    return size, digest.hexdigest()


def _remove(path):
    try:
        if os.path.isfile(path) and not is_link(path):
            os.remove(path)
    except OSError:
        pass


def _inside(child, parent):
    a = os.path.normcase(os.path.realpath(child))
    b = os.path.normcase(os.path.realpath(parent))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def build_update(app_dir, out, *, sign, version=VERSION, min_version, notes, method=zipfile.ZIP_DEFLATED):
    """The package and its signed manifest in `out` (module docstring). `sign(message) -> 64 bytes r || s` holds the
    caller's private key. `version` defaults to msbot.version.VERSION, the version the build was made from. Returns
    UpdateFiles; on any failure nothing new is left in `out`."""
    out = Path(out)
    manifest_file = out / MANIFEST_NAME
    name = package_name(version)
    Manifest(version=version, min_version=min_version, package=name, size=1, sha256="0" * 64, notes=notes)  # early
    if _inside(out, app_dir):
        raise PackageError("the output folder is inside the build folder")
    out.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(manifest_file):
        raise PackageError(f"{manifest_file} already exists: an existing manifest is never replaced")
    part = out / (name + ".part")
    if os.path.lexists(part):                                # never removed here: it is not this call's file
        raise PackageError(f"{part} is left over from an interrupted package build; it is not a package. Delete it "
                           "by hand, then build again")
    size, sha256 = build_zip(app_dir, part, method)
    package = out / name
    try:
        manifest = Manifest(version=version, min_version=min_version, package=name, size=size, sha256=sha256,
                            notes=notes)
        data = encode_manifest(manifest, sign)
        os.rename(part, package)                             # never over an existing file (Windows refuses)
    except FileExistsError:
        _remove(part)
        raise PackageError(f"{package} already exists: an existing package is never replaced") from None
    except BaseException:
        _remove(part)
        raise
    created = False
    try:
        with open(manifest_file, "xb") as f:
            created = True
            f.write(data)
    except BaseException:
        _remove(package)
        if created:                                          # only the file this call made
            _remove(manifest_file)
        raise
    return UpdateFiles(package, manifest_file, manifest)
