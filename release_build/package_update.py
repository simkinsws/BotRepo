"""Build an update package and its signed manifest from a one-folder build (M9, F-14). Developer tool, never bundled
(release_build is excluded from every build). OFFLINE: it reads a build folder and writes two files.

    python -m release_build.package_update --app-dir dist\\MSFarmBot-app --out update-out --key <private key file>
        --min-version 1.0.0 --notes-file notes.txt [--version 1.0.1]      (the owner's step; release_build/PUBLISHING.md)

    from release_build.package_update import build_update
    files = build_update(r"...\\dist\\MSFarmBot-app", r"...\\update-out", version="1.0.1", min_version="1.0.0",
                         notes="...", sign=signer)      # signer(message) -> 64-byte ECDSA P-256 r || s

Output, in `out` (created if missing; existing files are never replaced):
  MSFarmBot-<version>.zip   the package (msbot.update.apply's contract): APP_EXE and BUNDLE_DIR/ at the archive root,
                            every other file of the build folder too (for example the licence notices), '/' separators,
                            stored or deflated, a fixed timestamp (the same build folder gives the same bytes).
  update-manifest.json      msbot.update.manifest's signed manifest: version, min_version, the package's name, exact
                            size and SHA-256, the notes; signed by `sign`.
Both go to the update source: as assets of a GitHub release of the publisher's release repository
(msbot.update.github reads exactly these two names from the latest release), or a folder for LocalFileSource. The names
are stable per version: MANIFEST_NAME always, package_name(version) for the package.

Licences: every package carries THIRD_PARTY_NOTICES.txt at its root and the licenses/ folder equal to
release_build/notices (release_build/build.py copies both into the build folder). The archive is checked with
release_build.licenses.package_problems before it is signed; any problem refuses the package and removes it.

DISTRIBUTION (INV-46, 2026-12-10): a package goes to the public release repository, so it is a distribution. It is
refused, before anything is written and before the key is used, unless every decision gate in release_build/decisions.py
is recorded and the build folder is a --distributable build of the package's version; the package itself is checked
again before it is signed (release_build.licenses app_folder_distribution_problems / package_distribution_problems,
which reuse the build's own gate list and records). An internal or portable NOT-FOR-DISTRIBUTION build never becomes a
package.

Refused (PackageError / ManifestError / SignatureError; nothing is left behind): a build folder without APP_EXE or
BUNDLE_DIR, a link, junction or other reparse point anywhere in it, an entry name or a size that apply would refuse
(the archive is checked with apply's own plan_entries before it is signed), missing or changed licence texts, an output
folder inside the build folder, an existing output file, a signer that does not return 64 bytes. A `<package>.part`
file left over from an interrupted build is reported (delete it by hand); the builder never removes a file it did not
create in the same call.

THE KEY: build_update's `sign` is the caller's; build_update reads, stores and generates no key. The command line is
such a caller: it opens the owner's key file with release_build.release_key.Signer and refuses a key that is not
built into the application (release_key.built_in; no installed build would accept the package). Since 0.1.2 the list
holds the owner's public key; builds made before it (0.1.0, 0.1.1) list none and accept no package. The tests sign
with ephemeral CNG test keys. NOT here: Authenticode, manifest freshness (expires / sequence), uploading."""
import argparse
import hashlib
import os
import shutil
import sys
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
from release_build import licenses as LIC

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


def licence_refusal(problems):
    """The PackageError for licence problems of a package (at most five named)."""
    more = f" (and {len(problems) - 5} more)" if len(problems) > 5 else ""
    return PackageError("the package lacks its licence texts, so it is not built: " + "; ".join(problems[:5]) + more +
                        ". Build with release_build/build.py, which copies THIRD_PARTY_NOTICES.txt and the "
                        f"{LIC.LICENCES_FOLDER} folder into the build folder")


class DistributionRefused(PackageError):
    """The package may not be distributed (INV-46): the command line's exit 5."""


def distribution_refusal(problems):
    """The DistributionRefused of a package that may not be distributed (at most five problems named)."""
    more = f" (and {len(problems) - 5} more)" if len(problems) > 5 else ""
    return DistributionRefused("the update package is not prepared: it would be a public distribution, and "
                        + "; ".join(problems[:5]) + more + ". Record the decisions in release_build/decisions.py "
                        "(the owner, by a reviewed commit) and package a release_build/build.py --distributable build")


def build_update(app_dir, out, *, sign, version=VERSION, min_version, notes, method=zipfile.ZIP_DEFLATED,
                 notices_dir=None):
    """The package and its signed manifest in `out` (module docstring). `sign(message) -> 64 bytes r || s` holds the
    caller's private key. `version` defaults to msbot.version.VERSION, the version the build was made from.
    `notices_dir`: the licence texts the package must carry (default release_build/notices; tests give their own).
    Returns UpdateFiles; on any failure nothing new is left in `out`."""
    out = Path(out)
    manifest_file = out / MANIFEST_NAME
    name = package_name(version)
    Manifest(version=version, min_version=min_version, package=name, size=1, sha256="0" * 64, notes=notes)  # early
    refused = LIC.app_folder_distribution_problems(app_dir, version)
    if refused:                                              # before any file is written or `sign` is called
        raise distribution_refusal(refused)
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
    try:
        problems = LIC.package_problems(part, notices_dir)
        refused = LIC.package_distribution_problems(part, version)      # what the package itself carries
    except BaseException:
        _remove(part)
        raise
    if problems:
        _remove(part)
        raise licence_refusal(problems)
    if refused:
        _remove(part)
        raise distribution_refusal(refused)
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


def main(argv=None, out=print):
    """The owner's command (module docstring): package and sign one build folder with his key file."""
    ap = argparse.ArgumentParser(prog="python -m release_build.package_update",
                                 description="Package and sign an update (see release_build/PUBLISHING.md).")
    ap.add_argument("--app-dir", required=True, help="the one-folder build (dist\\MSFarmBot-app)")
    ap.add_argument("--out", required=True, help="a new or empty folder for the two release files")
    ap.add_argument("--key", required=True, help="the owner's private key file (release_build.release_key)")
    ap.add_argument("--min-version", required=True, help="the oldest installed version that may update directly")
    ap.add_argument("--notes-file", required=True, help="the release notes, a UTF-8 text file")
    ap.add_argument("--version", default=VERSION, help=f"the build's version (default {VERSION})")
    a = ap.parse_args(argv)
    from msbot.update.errors import UpdateError
    from release_build import release_key
    refused = LIC.app_folder_distribution_problems(a.app_dir, a.version)
    if refused:                                              # before the notes or the key file are read
        out(f"REFUSED: {distribution_refusal(refused)}")
        return 5
    try:
        notes = Path(a.notes_file).read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip("\n")
    except (OSError, UnicodeDecodeError) as e:
        out(f"REFUSED: the notes file could not be read ({e})")
        return 2
    try:
        with release_key.Signer(a.key) as signer:
            if not release_key.built_in(signer.public_key):
                out("REFUSED: this key's public key is not in msbot/update/keys.py TRUSTED_PUBLIC_KEYS, so no installed "
                    "build would accept the package. Add it by a reviewed commit and build again.")
                return 3
            files = build_update(a.app_dir, a.out, sign=signer.sign, version=a.version, min_version=a.min_version,
                                 notes=notes)
    except release_key.ReleaseKeyError as e:
        out(f"REFUSED: {e}")
        return 2
    except DistributionRefused as e:                         # the package re-check (INV-46)
        out(f"REFUSED: {e}")
        return 5
    except UpdateError as e:
        out(f"REFUSED: {e}")
        return 4
    m = files.manifest
    out(f"Update {m.version} (installs over {m.min_version} or newer): {m.size} bytes, SHA-256 {m.sha256}")
    out(f"Upload exactly these two files to the GitHub release tagged v{m.version}:")
    out(f"  {files.package}")
    out(f"  {files.manifest_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
