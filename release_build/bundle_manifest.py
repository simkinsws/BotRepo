"""F-07: THE bundle manifest. Every runtime asset a frozen build carries, and nothing else (R3, 2026-12-06).

Each entry is bundled at `dest`, relative to the bundle root. A frozen build resolves it through
msbot.release.resource_root() / resource_path(dest) (sys._MEIPASS = <version folder>\\_internal). The package layout
is kept under the bundle, so the modules that find their files beside their own package (geometry catalog, assets,
native binary) resolve to the same place (R1, BUNDLED_RESOURCES).

Sources are relative to the checkout, except the R-B8 catalog: in development it lives outside the checkout
(rb8.diagnostics.DEV_CATALOG), so its folder is a BUILD INPUT (`external`). The manifest itself names no absolute
path. Only the files a runtime loader reads are included (the patterns below), so stray local files in a developer's
checkout are never bundled. Links and junctions are never followed.

NEVER bundled (EXCLUDED_NAMES, RECORDING_SUFFIXES, EXCLUDED_MODULES; verify_bundle() and check_modules() refuse a
build that contains them): user data and settings (data, data_maps, data_lab, data_test800 and their backups: release
data lives in msbot.release.data_root()), recordings, videos, logs and lab evidence, tests, lab tools, the guard hook
(.claude), research and developer documents, virtual environments, the native component's sources and build files,
and the geometry catalog's developer sources (names_source, README).

PENDING: R5's dashboard statistics assets (msbot/assets/stats/*) are not on smart-patrol-v1 yet (R5 is isolated). The
msbot/assets entry has no pattern for them, so they are NOT bundled until R5 is integrated and adds its pattern here
(the coverage test in tests/test_release_bundle.py then has to pass with R5's loader)."""
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from msbot import release

EXTERNAL = "<build input>"                 # the source folder is given to the build, never written into the manifest
NATIVE_DLL = "msbot/native/rb8_norm2.dll"


@dataclass(frozen=True)
class Entry:
    dest: str                    # bundle-relative destination (= release.resource_path(dest) in a frozen build)
    include: tuple = ()          # glob patterns (PurePosixPath.full_match) relative to the source folder; () = one file
    source: str = None           # checkout-relative source; None = dest; EXTERNAL = a build input
    why: str = ""
    pinned_sha256: bool = False  # the file must match msbot.perception.native_match.TESTED_SHA256


ENTRIES = (
    Entry("maps", ("*/map.json", "*/title.png", "*/preview.png", "*/photos/*.png", "*/templates/*.png"),
          why="map packs: msbot.maplib.MAPS_DIR / load_pack"),
    Entry("library", ("manifest.json", "*/template.json", "*/left.png", "*/right.png", "*/photo.png"),
          why="global monster library: msbot.library.LIBRARY_DIR / load_library (hash-checked against manifest.json)"),
    Entry("lab_titles", ("*.png",), why="Cosmic lab minimap titles: msbot.maplib.LAB_TITLES (read with MSBOT_LAB=1)"),
    Entry("geometry_catalog", ("catalog.json", "map_names.json", "pack_links.json", "source/*/*.json",
                               "source/*/*.png", "source/*/*/*.json", "source/*/*/*.png", "enrichment/*.json",
                               "titles/*/*.png", "title_bands/*/*.png"),
          why="map geometry (incl. msbot.map_import's source/imported/<id>/), its WZ enrichment, names and titles: "
              "msbot.geometry_catalog.ROOT, msbot.map_names.ROOT"),
    Entry("msbot/assets", ("lie_detector_header.png", "icons/lucide/*.svg", "icons/lucide/LICENSE"),
          why="Lie Detector template (perception.verification.TEMPLATE), Lucide icons (ui.modern.icons.DIR)"),
    Entry(NATIVE_DLL, why="native R-B8 pre-pass (perception.native_match.DLL), SHA-256 pinned", pinned_sha256=True),
    Entry(release.RB8_CATALOG, ("[0-9]*/meta.json", "[0-9]*/*.png"), source=EXTERNAL,
          why="R-B8 monster catalog: rb8.diagnostics.default_catalog() in a frozen build"),
)

# Recorded for R5: these assets exist only on R5's branch; nothing is bundled for them on this branch.
PENDING = {"msbot/assets/stats": "R5 dashboard statistics reader (F-15): add its file patterns when R5 is integrated"}

# Names never present in a bundle: at its top level and anywhere below msbot/ or rb8/.
EXCLUDED_NAMES = frozenset({
    "data", "data_maps", "data_lab", "data_test800",                  # user data and settings (release: data_root())
    "logs", "farm_runs", "alerts", "diagnostics", "rb8_sessions", "rb8_cache", "exports",      # inside data folders
    "recordings", "videos", "poc_out", "live_runs", "inspect_out",    # recordings and lab evidence
    "tests", "tools", ".claude", "research", "docs", "names_source",  # tests, lab tools, guard hook, developer material
    ".git", ".venv", ".venv-ui", "__pycache__", "release_build"})
EXCLUDED_PREFIXES = ("data_",)                                       # data_*.bak-* backups and any other data folder
RECORDING_SUFFIXES = frozenset({".mp4", ".mkv", ".avi", ".mov", ".gif", ".jsonl", ".log", ".tmp"})
SETTINGS_FILES = frozenset({"config.json", "profile.json", "farm.json", "character.json", "record.json"})
EXCLUDED_MODULES = ("tests", "tools", "rb8.tests", "release_build", "pytest")     # the standard library's own
                                                                                  # unittest stays: libraries may need it


class ManifestError(Exception):
    """The manifest cannot be resolved: a missing source, a missing build input, two files for one destination."""


def _is_link(p):
    return os.path.islink(p) or getattr(os.path, "isjunction", lambda _p: False)(p)


def source_of(entry, src_root=None, external=None):
    """The source folder or file of one entry."""
    if entry.source == EXTERNAL:
        given = (external or {}).get(entry.dest)
        if not given:
            raise ManifestError(f"{entry.dest}: its source folder is a build input and was not given")
        return Path(given)
    return Path(src_root or release.SOURCE_ROOT) / (entry.source or entry.dest)


def entry_files(entry, src_root=None, external=None):
    """{bundle-relative destination: source file} of one entry, in a fixed order. Links and junctions are skipped."""
    src = source_of(entry, src_root, external)
    if not entry.include:
        if not src.is_file() or _is_link(src):
            raise ManifestError(f"{entry.dest}: source file missing: {src}")
        return {entry.dest: src}
    if not src.is_dir() or _is_link(src):
        raise ManifestError(f"{entry.dest}: source folder missing: {src}")
    out = {}
    for d, dirs, names in os.walk(src):                    # followlinks=False; links to folders are pruned below
        dirs[:] = sorted(n for n in dirs if not _is_link(os.path.join(d, n)))
        for n in sorted(names):
            p = Path(d) / n
            if _is_link(p):
                continue
            rel = PurePosixPath(p.relative_to(src).as_posix())
            if any(rel.full_match(pat) for pat in entry.include):
                out[f"{entry.dest}/{rel}"] = p
    if not out:
        raise ManifestError(f"{entry.dest}: no file matched in {src}")
    return out


def files(src_root=None, external=None):
    """{bundle-relative destination: source file} of the whole manifest."""
    out = {}
    for e in ENTRIES:
        for dest, src in entry_files(e, src_root, external).items():
            if dest in out:
                raise ManifestError(f"two sources for {dest}")
            out[dest] = src
    return out


def native_pin():
    """The tested binary's SHA-256 (imported where the loader pins it, so there is one pin)."""
    from msbot.perception.native_match import TESTED_SHA256
    return TESTED_SHA256


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pyinstaller_datas(src_root=None, external=None):
    """The `datas` list of the PyInstaller Analysis: (source file, bundle-relative destination folder) per file."""
    return [(str(src), str(PurePosixPath(dest).parent)) for dest, src in files(src_root, external).items()]


def stage(bundle_root, src_root=None, external=None):
    """Copy the manifest's files into `bundle_root` at their destinations (what PyInstaller does with `datas`).
    Used by the offline tests to simulate a bundle. Returns the destinations."""
    import shutil
    out = files(src_root, external)
    for dest, src in out.items():
        target = Path(bundle_root) / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    return sorted(out)


def measure(src_root=None, external=None):
    """E-11: {dest: (files, bytes)} per entry and "total", measured on the sources the build would bundle."""
    out, n, b = {}, 0, 0
    for e in ENTRIES:
        fs = entry_files(e, src_root, external)
        size = sum(p.stat().st_size for p in fs.values())
        out[e.dest] = (len(fs), size); n += len(fs); b += size
    out["total"] = (n, b)
    return out


# The bundle's own top-level names (everything else at the top level is the Python runtime and its packages).
OWN = frozenset({"msbot", "rb8"} | {e.dest.split("/")[0] for e in ENTRIES})


def _excluded(parts, is_dir):
    """Why a bundle-relative path (its parts) must not be in a bundle, or None. Names are checked at the top level
    and everywhere below the bundle's own folders (OWN); third-party package internals are not ours to judge."""
    own = parts[0] in OWN
    for n in (parts if own else parts[:1]):
        if n in EXCLUDED_NAMES or n.startswith(EXCLUDED_PREFIXES):
            return f"excluded material ({n})"
    if is_dir:
        return None
    if (own or len(parts) == 1) and Path(parts[-1]).suffix.lower() in RECORDING_SUFFIXES:
        return "a recording, log or temporary file"
    if own and parts[-1] in SETTINGS_FILES:
        return "user settings"
    return None


def excluded_in(bundle_root, expected=None):
    """[(bundle-relative path, reason)] of material that must never be in a bundle. Links and junctions are reported
    (never entered). With `expected` (the manifest's destinations), any other file below the bundle's own folders is
    reported as well: there, a bundle holds exactly the manifest."""
    root, out = Path(bundle_root), []
    for d, dirs, names in os.walk(root):
        for n in sorted(dirs) + sorted(names):
            p = Path(d) / n
            rel = p.relative_to(root).as_posix()
            parts, is_dir = PurePosixPath(rel).parts, n in dirs
            why = "a link or junction" if _is_link(p) else _excluded(parts, is_dir)
            if why is None and not is_dir and expected is not None and parts[0] in OWN and rel not in expected:
                why = "not in the bundle manifest"
            if why:
                out.append((rel, why))
                if is_dir:
                    dirs.remove(n)
    return out


def verify_bundle(bundle_root, src_root=None, external=None):
    """Problems of a built (or staged) bundle; [] = good. Run after PyInstaller and before the installer is made:
    - every manifest file is present with the same bytes (SHA-256) as its source;
    - the native binary matches its pinned SHA-256 (a different file would never be loaded: the build must not ship it);
    - no excluded material (user data, settings, recordings, logs, tests, lab tools, developer sources) is present;
    - the geometry catalog's index is current (a stale one would make the program write into the install folder)."""
    root, problems = Path(bundle_root), []
    want = files(src_root, external)
    for dest, src in want.items():
        got = root / dest
        if not got.is_file():
            problems.append(f"missing: {dest}"); continue
        if sha256(got) != sha256(src):
            problems.append(f"differs from its source: {dest}")
    dll = root / NATIVE_DLL
    if dll.is_file() and sha256(dll) != native_pin():
        problems.append(f"{NATIVE_DLL} is not the tested binary (SHA-256 pin)")
    problems += [f"must not be bundled ({why}): {rel}" for rel, why in excluded_in(root, set(want))]
    from msbot import geometry_catalog as GC
    if (root / "geometry_catalog").is_dir() and GC.is_stale(root / "geometry_catalog"):
        problems.append("geometry_catalog/catalog.json is stale: rebuild it in the checkout before the build")
    return problems


def check_modules(names):
    """Problems of the Python modules a build would contain (the Analysis' pure modules): tests, lab tools and the
    build tooling never go into a customer build."""
    bad = sorted(n for n in names for x in EXCLUDED_MODULES if n == x or n.startswith(x + "."))
    return [f"module must not be bundled: {n}" for n in bad]
