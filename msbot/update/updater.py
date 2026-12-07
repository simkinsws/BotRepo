"""Check, confirm, download and stage an update. Nothing here installs anything (apply is M9; see the package doc).

    updater = Updater("1.0.0", LocalFileSource(folder))          # built-in keys; tests pass their own verifiers
    updater.sweep_stale()                                        # at start-up: staging left by a crashed run
    result = updater.run(confirm)                                # confirm(manifest) -> True only after asking the user
    if result.status == STAGED:
        with result.staged as staged:                            # the staging folder is removed on exit
            ...                                                  # M9: staged.verify(), then apply

Statuses: UP_TO_DATE (the offer is not newer: a downgrade or a replayed old manifest is never offered or staged),
MANUAL_REQUIRED (the installed version is below the offer's min_version), AVAILABLE (check only), DECLINED (the user
did not confirm; nothing downloaded), STAGED. Every refusal raises an UpdateError, and a failed download leaves no
staging folder behind.

run() is the ONLY way to stage: there is no public download. Staging needs a VerifiedManifest (made only by
parse_manifest) and runs only after confirm() returned exactly True; only the staging step makes a StagedPackage."""
import hashlib
import hmac
import logging
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import PackageError, SignatureError
from .keys import trusted_verifiers
from .manifest import MAX_MANIFEST_BYTES, Manifest, is_verified, parse_manifest, parse_version
from .signature import Verifier

log = logging.getLogger("msbot.update")

UP_TO_DATE, MANUAL_REQUIRED, AVAILABLE, DECLINED, STAGED = (
    "up_to_date", "manual_required", "available", "declined", "staged")
STAGING_PREFIX = "msbot-update-"
MARKER = ".msbot-update-staging"           # written first into every staging folder; removal requires it
PART_SUFFIX = ".part"                      # the package's name until its size and SHA-256 are verified
CHUNK_BYTES = 1024 * 1024
FREE_MARGIN_BYTES = 64 * 1024 * 1024       # PROVISIONAL headroom kept free on the staging drive

_STAGED = object()                         # module-private: only Updater._stage passes it to StagedPackage


@dataclass(frozen=True)
class Result:
    status: str
    manifest: Manifest
    staged: "StagedPackage | None" = None


def _hash_stream(src, limit, sink=None):
    """(bytes read, SHA-256 hex) of `src`, reading at most limit + 1 bytes: more than `limit` raises PackageError."""
    digest, total = hashlib.sha256(), 0
    while True:
        chunk = src.read(min(CHUNK_BYTES, limit + 1 - total))
        if not chunk:
            return total, digest.hexdigest()
        total += len(chunk)
        if total > limit:
            raise PackageError("the package is larger than the signed size")
        digest.update(chunk)
        if sink is not None:
            sink.write(chunk)


def _free_bytes(path):
    return shutil.disk_usage(path).free


def _is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def _marked(folder):
    """True if `folder` holds MARKER as a regular file (a link, a junction or a folder named MARKER is no marker)."""
    try:
        return stat.S_ISREG(os.lstat(os.path.join(folder, MARKER)).st_mode)
    except OSError:
        return False


def _remove_staging(folder, parent):
    """Remove ONE staging folder of this module. Nothing is removed (False) unless ALL hold: its name carries
    STAGING_PREFIX; it is a direct child of `parent` (the updater's resolved staging parent); neither it nor `parent`
    is a link or junction; it carries MARKER as a regular file. Exception: a folder that is still EMPTY (the marker
    write itself failed) is removed with os.rmdir, which cannot remove anything else. True if the folder is gone."""
    folder, parent = Path(folder), Path(parent)
    if not folder.name.startswith(STAGING_PREFIX) or folder.parent != parent:
        log.error("refused to remove a folder that is not an update staging folder")
        return False
    if not os.path.lexists(folder):
        return True
    if _is_link(folder) or _is_link(parent):
        log.error("refused to remove an update staging folder through a link or junction")
        return False
    marked = _marked(folder)
    try:
        if marked:
            shutil.rmtree(folder)
        else:
            os.rmdir(folder)                                # only an empty folder; anything else raises
    except OSError as e:
        log.warning("update staging folder not removed: %s", e)
        if marked and os.path.isdir(folder) and not _is_link(folder) and not _marked(folder):
            try:                                            # a partial removal took the marker: put it back, so
                _write_marker(folder)                       # cleanup() or the next sweep_stale() can finish
            except OSError:
                pass
        return False
    return True


def _write_marker(folder):
    """Create MARKER; exclusive ("xb"), so an existing name, or a link planted under it, is refused, never followed."""
    with open(Path(folder) / MARKER, "xb") as f:
        f.write(b"msbot update staging folder\n")


class StagedPackage:
    """A downloaded package whose size and SHA-256 matched the signed manifest, in its own staging folder. Made ONLY
    by the updater's staging step (after the user confirmed): constructing one directly raises PackageError."""

    def __init__(self, path, manifest, folder, parent, *, _token=None):
        if _token is not _STAGED or not is_verified(manifest):
            raise PackageError("a StagedPackage is made only by Updater.run(), from a verified manifest")
        self.path, self.manifest, self.folder = Path(path), manifest, Path(folder)
        self._parent = Path(parent)

    def verify(self):
        """True only if the manifest is a verified one and the staged file still has its signed size and SHA-256. The
        apply step (M9) calls this right before it uses the file: the staging folder is writable by the user's other
        programs."""
        if not is_verified(self.manifest):
            return False
        try:
            with open(self.path, "rb") as f:
                size, digest = _hash_stream(f, self.manifest.size)
        except (OSError, PackageError):
            return False
        return size == self.manifest.size and hmac.compare_digest(digest, self.manifest.sha256)

    def cleanup(self):
        """Remove the staging folder and everything in it (under _remove_staging's checks). True if it is gone."""
        return _remove_staging(self.folder, self._parent)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cleanup()
        return False


class Updater:
    def __init__(self, current_version, source, verifiers=None, staging_parent=None, *, withheld=()):
        """`current_version`: the installed version (MAJOR.MINOR.PATCH). `verifiers`: None = the keys built into the
        application (keys.py: the owner's key from 0.1.2; with none, every manifest is refused); otherwise Verifier
        instances only.
        `staging_parent`: where staging folders are made (default: the user's temporary folder), resolved once here.
        `withheld`: versions never offered or staged (A5: msbot.update.startup.failed_versions(data), the versions a
        rollback recorded); a newer version is offered as usual.

        PRODUCTION builds its Updater with verifiers=None ONLY (R4 section 6 item 10; a static test pins that no
        non-test module passes verifiers): any other value means "verified by the caller's keys", not the built-in
        ones. The verifiers are fixed at construction and read-only afterwards."""
        parse_version(current_version)
        self.current_version = current_version
        self.source = source
        self._verifiers = trusted_verifiers() if verifiers is None else tuple(verifiers)
        if not all(isinstance(v, Verifier) for v in self._verifiers):
            raise SignatureError("every update verifier must be a signature Verifier")
        self.staging_parent = Path(tempfile.gettempdir() if staging_parent is None else staging_parent).resolve()
        if isinstance(withheld, str):
            raise TypeError("withheld is a collection of versions, not one string")
        self.withheld = frozenset(withheld)
        for v in self.withheld:
            parse_version(v)

    @property
    def verifiers(self):
        """The signature verifiers fixed at construction (a tuple; read-only: assigning raises AttributeError)."""
        return self._verifiers

    def check(self):
        """Read and verify the manifest; compare its versions with the installed one. Downloads nothing. A withheld
        version (it failed to start and was rolled back) is reported as UP_TO_DATE: there is nothing to offer."""
        manifest = parse_manifest(self.source.read_manifest(MAX_MANIFEST_BYTES), self.verifiers)
        current = parse_version(self.current_version)
        if manifest.version_key <= current or manifest.version in self.withheld:
            status = UP_TO_DATE
        elif manifest.min_version_key > current:
            status = MANUAL_REQUIRED
        else:
            status = AVAILABLE
        log.info("update check: installed %s, offered %s: %s", self.current_version, manifest.version, status)
        return Result(status, manifest)

    def run(self, confirm):
        """check(); only for AVAILABLE ask confirm(manifest) (the UI shows the version, size and notes). Only an
        answer that is exactly True downloads and stages. An exception from confirm propagates; nothing is staged."""
        result = self.check()
        if result.status != AVAILABLE:
            return result
        if confirm(result.manifest) is not True:
            log.info("update %s declined by the user", result.manifest.version)
            return Result(DECLINED, result.manifest)
        return Result(STAGED, result.manifest, self._stage(result.manifest))

    def _require_offer(self, manifest):
        if not is_verified(manifest):
            raise PackageError("staging needs a manifest whose signature verified (parse_manifest)")
        current = parse_version(self.current_version)
        if manifest.version_key <= current:
            raise PackageError("the offer is not newer than the installed version (no downgrade, no replay)")
        if manifest.version in self.withheld:
            raise PackageError("the offer failed to start before and was rolled back: it is withheld")
        if manifest.min_version_key > current:
            raise PackageError("the installed version is below the offer's min_version: the installer is needed")

    def _stage(self, manifest):
        """Called only by run() after the user confirmed. Copy the package into a NEW staging folder, refusing any
        size or SHA-256 other than the signed ones. On any failure the staging folder is removed before the error
        propagates; an unusable staging parent is a PackageError."""
        self._require_offer(manifest)
        try:
            free = _free_bytes(self.staging_parent)
        except OSError as e:
            raise PackageError(f"the staging folder is not usable ({e.strerror or e})") from e
        if free < manifest.size + FREE_MARGIN_BYTES:
            raise PackageError("not enough free disk space to stage the update")
        try:
            folder = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX, dir=self.staging_parent))
        except OSError as e:
            raise PackageError(f"no staging folder could be made ({e.strerror or e})") from e
        try:
            _write_marker(folder)
            part = folder / (manifest.package + PART_SUFFIX)
            with self.source.open_package(manifest.package) as src, open(part, "xb") as dst:
                size, digest = _hash_stream(src, manifest.size, dst)
            if size != manifest.size:
                raise PackageError(f"the package has {size} bytes, the signed size is {manifest.size}")
            if not hmac.compare_digest(digest, manifest.sha256):
                raise PackageError("the package's SHA-256 does not match the signed manifest")
            final = folder / manifest.package
            os.replace(part, final)
        except OSError as e:
            _remove_staging(folder, self.staging_parent)
            raise PackageError(f"the package could not be staged ({e.strerror or e})") from e
        except BaseException:
            _remove_staging(folder, self.staging_parent)
            raise
        log.info("update %s staged and verified", manifest.version)
        return StagedPackage(final, manifest, folder, self.staging_parent, _token=_STAGED)

    def sweep_stale(self):
        """Remove staging folders a crashed run left in the staging parent: only direct sub-folders named
        STAGING_PREFIX* that carry MARKER as a regular file (never a link). Call at start-up before any update runs:
        the application is single-instance, so no other run's staging is in use. Returns the number removed."""
        removed = 0
        try:
            entries = list(os.scandir(self.staging_parent))
        except OSError:
            return 0
        for entry in entries:
            if (entry.name.startswith(STAGING_PREFIX) and not _is_link(entry.path)
                    and entry.is_dir(follow_symlinks=False) and _marked(entry.path)
                    and _remove_staging(entry.path, self.staging_parent)):
                removed += 1
        return removed
