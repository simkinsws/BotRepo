"""Where a manifest and its package come from.

R4 has ONLY a local file source: no network code exists in this package (a test pins it). The network source comes at
packaging, once the hosting is chosen; it implements the same two methods. Integrity never depends on the source:
every byte is checked against the signed manifest."""
from pathlib import Path

from .errors import ManifestError, PackageError
from .manifest import valid_package_name

MANIFEST_NAME = "update-manifest.json"


class UpdateSource:
    def read_manifest(self, limit):
        """The manifest file's bytes. More than `limit` bytes raises ManifestError (never reads unboundedly)."""
        raise NotImplementedError

    def open_package(self, name):
        """A binary stream of the package `name` (a plain file name from a verified manifest). Closed by the caller."""
        raise NotImplementedError


class LocalFileSource(UpdateSource):
    """A folder holding the manifest file and the package files next to it."""

    def __init__(self, folder, manifest_name=MANIFEST_NAME):
        self.folder = Path(folder)
        self.manifest_name = manifest_name

    def read_manifest(self, limit):
        try:
            with open(self.folder / self.manifest_name, "rb") as f:
                data = f.read(limit + 1)
        except OSError as e:
            raise ManifestError(f"the manifest could not be read ({e.strerror or e})") from e
        if len(data) > limit:
            raise ManifestError(f"the manifest is larger than {limit} bytes")
        return data

    def open_package(self, name):
        if not valid_package_name(name):
            raise PackageError(f"unsafe package file name {name!r}")
        path = self.folder / name
        if not path.is_file():
            raise PackageError(f"the package {name} is not in the update source")
        try:
            return open(path, "rb")
        except OSError as e:
            raise PackageError(f"the package could not be opened ({e.strerror or e})") from e


class NoUpdateSource(UpdateSource):
    """A source that refuses every fetch. The application's start hook (startup.on_application_start) builds its
    Updater with it: at start-up only the sweep of stale staging folders runs, and nothing can be read or downloaded."""

    def read_manifest(self, limit):
        raise ManifestError("no update source at start-up: nothing is fetched")

    def open_package(self, name):
        raise PackageError("no update source at start-up: nothing is fetched")
