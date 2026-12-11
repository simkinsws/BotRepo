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

R5's dashboard statistics assets (msbot/assets/stats/*: the EXP / LV label templates and the digit glyphs) are part of
the msbot/assets entry since R5's integration (67633ae); nothing is pending.

The React interface (V1, 2026-12-07): the web build (webui: `npm run build` writes msbot/ui/web, git-ignored) is a BUILD
INPUT as well: release_build/build.py builds it and passes the folder; the customer window loads it from
release.resource_path(release.WEB_UI).

Licensing bans (V1_LICENSING_STATUS.md, 2026-12-07): never in a customer build, refused by check_modules (modules),
banned_in / verify_bundle (files) and foreign_binaries (where a binary came from):
- QFluentWidgets (GPLv3 or commercial) and its dependencies, and msbot.ui.modern, the developer interface built on it;
- the GPL-only Qt modules PyInstaller's Qt hooks pull in with Qt WebEngine (Qt Quick 3D, Qt Graphs, Qt Quick Timeline,
  Qt Virtual Keyboard, Qt Charts, Qt Data Visualization), the whole QML tree (PySide6/qml, qmltooling), Qt Multimedia,
  the Qt PDF image plugin and Qt PDF, Qt's OpenSSL TLS backend plugin (the page is local; Schannel stays) and the
  OpenSSL DLLs only it needs, Qt WebEngine's debug resources;
- OpenCV's FFmpeg DLL (opencv_videoio_ffmpeg*: LGPL-2.1, unused - no cv2.VideoCapture / VideoWriter in msbot or rb8);
- Qt Positioning's plugins (geolocation sources), Qt Serial Port (only the NMEA position plugin links it) and pywin32's
  extension modules: unused, and no reviewed notice covers them (measured with pefile 2026-12-07, BANNED_FILES);
- any DLL / EXE / PYD collected from outside the Python installation, the build's virtual environment or the checkout
  (the first internal build copied Git for Windows' OpenSSL from PATH).
Qt WebEngine's own link closure stays (Qt6Qml, Qt6QmlMeta, Qt6QmlModels, Qt6Quick, Qt6QuickWidgets, Qt6Positioning,
Qt6WebChannel, Qt6OpenGL, Qt6PrintSupport: LGPLv3, measured with pefile 2026-12-07); only their Python bindings that the
application never imports are excluded (QT_EXCLUDED_MODULES), so the Qt hooks do not collect the QML tree.

Windows' own components (OS_FILES) are never bundled either, from anywhere: the Universal C Runtime (ucrtbase.dll) and
the API set forwarders (api-ms-win-*.dll) are part of Windows 10 and later, which the installer requires. PyInstaller
collects them whenever they are on the build's PATH (the Windows Performance Toolkit puts them there), so keep() drops
them before the foreign-binary check: the build no longer depends on the developer's PATH."""
import fnmatch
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
    Entry("lab_titles", ("*.png",), why="Cosmic lab minimap titles: msbot.maplib.LAB_TITLES (read only in lab mode, "
                                            "msbot.release.lab_mode, which an installed build never is)"),
    Entry("geometry_catalog", ("catalog.json", "map_names.json", "pack_links.json", "source/*/*.json",
                               "source/*/*.png", "source/*/*/*.json", "source/*/*/*.png", "enrichment/*.json",
                               "titles/*/*.png", "title_bands/*/*.png"),
          why="map geometry (incl. msbot.map_import's source/imported/<id>/), its WZ enrichment, names and titles: "
              "msbot.geometry_catalog.ROOT, msbot.map_names.ROOT"),
    Entry("msbot/assets", ("lie_detector_header.png", "icons/lucide/*.svg", "icons/lucide/LICENSE",
                           "stats/exp_label.png", "stats/lv_label.png", "stats/glyphs.json",
                           "keys/catalog.json", "keys/layout.json", "keys/icons/*/pack.json", "keys/icons/*/*/*.png",
                           "keys/scan/*/scan.json", "keys/scan/*/*.png", "combat/combat.*.json"),
          why="Lie Detector template (perception.verification.TEMPLATE), Lucide icons (ui.modern.icons.DIR), R5 status-bar "
              "statistics templates and glyphs (perception.stats.ASSETS), the Keyboard Mapping item catalog (C-6: item "
              "names from the game's data, character_keys.catalog) and its layout table (layout; provisional), and the "
              "item icon packs keys/icons/<pack>/ (character_keys.icon_art: the ORIGINAL GAME ICONS, GAME IMAGES under "
              "the owner-managed GAME_ASSET_DISTRIBUTION_DECISION gate), and the Import reference data keys/scan/<client>/ "
              "(key_scan.data_folder: scan.json and its window anchor, empty-cell reference and label mask, cut from "
              "lab screenshots: GAME IMAGES under the same gate; owner Option A, 2026-12-10: bundled since the internal "
              "portable candidate; the gate records the owner's publication decision of 2026-12-11 (O-7 / O-8), rights not verified, INV-46), "
              "and the combat profile combat/combat.<client>.<n>.json (0.1.6 C1: combat_profile.profile; skill values "
              "from the game's data, measurements and estimates, each labelled)"),
    Entry(NATIVE_DLL, why="native R-B8 pre-pass (perception.native_match.DLL), SHA-256 pinned", pinned_sha256=True),
    Entry(release.RB8_CATALOG, ("[0-9]*/meta.json", "[0-9]*/*.png"), source=EXTERNAL,
          why="R-B8 monster catalog: rb8.diagnostics.default_catalog() in a frozen build"),
    Entry(release.WEB_UI, ("index.html", "THIRD_PARTY_NOTICES.txt", "assets/*.js", "assets/*.css", "assets/*.svg",
                           "assets/*.png", "assets/*.woff2", "onboarding/*.png"), source=EXTERNAL,
          why="the React interface (webui: npm run build): msbot.ui.shell.host.build_dir(), its npm licence notices, "
              "the setup wizard's annotated examples (webui/public/onboarding: GAME IMAGES, under the owner-managed "
              "GAME_ASSET_DISTRIBUTION_DECISION gate)"),
)

# Bundled files still waiting for their feature's integration (none since R5 was integrated).
PENDING = {}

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
# Licensing (see the module text): modules never in a customer build ...
BANNED_MODULES = ("qfluentwidgets", "qframelesswindow", "darkdetect", "msbot.ui.modern")
# ... Python bindings of Qt modules the application never imports (their PyInstaller hooks collect the QML tree and
# GPL-only modules); the Qt libraries Qt WebEngine links against still ship as binaries.
QT_EXCLUDED_MODULES = ("PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuickControls2",
                       "PySide6.QtQuickTest", "PySide6.QtQuick3D", "PySide6.QtGraphs", "PySide6.QtGraphsWidgets",
                       "PySide6.QtWebEngineQuick", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
                       "PySide6.QtSpatialAudio", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtCharts",
                       "PySide6.QtDataVisualization", "PySide6.QtLocation", "PySide6.QtTextToSpeech",
                       "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DLogic",
                       "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras")
# ... and modules the program never imports whose binaries no reviewed notice covers (release_build/licenses.py
# UNMAPPED): Pillow's FreeType binding (no msbot / rb8 code draws text with Pillow) and pywin32 (only QFluentWidgets'
# frameless window used it; msbot / rb8 call the Windows API through ctypes). win32evtlog (with win32evtlogutil) and
# win32pdh reach the analysis only through lazy imports the program never runs: logging.handlers' NTEventLogHandler
# (inside try / except ImportError) and numpy.testing's memusage().
UNUSED_MODULES = ("PIL.ImageFont", "PIL._imagingft", "win32api", "win32con", "win32gui", "win32com", "win32ui",
                  "pythoncom", "pywintypes", "pythonwin", "win32evtlog", "win32evtlogutil", "win32pdh")
# React is the only customer interface (user, 2026-12-07): the classic-only launchers (msbot.app = Classic,
# `python -m msbot`) and the classic Monster Wizard dialog (opened only by the hidden controller's own button; refused
# in a release build by MainWindow._developer_only) never ship. The hidden classic controller (msbot.ui.main_window
# and what it imports at module level) stays: it is the React shell's backend.
CLASSIC_ONLY_MODULES = ("msbot.app", "msbot.__main__", "msbot.ui.monster_wizard")
# Windows' own components, never bundled from anywhere (part of BANNED_FILES, so keep() drops them before the
# foreign-binary check and verify_bundle refuses a bundle that has them). The Universal C Runtime is a system component
# of Windows 10 and later, updated by Windows Update, and Windows loads its own copy even when an application carries
# one; the installer requires Windows 10 (installer.iss MinVersion=10.0). PyInstaller collects ucrtbase.dll and the
# api-ms-win-* forwarders whenever it finds them on the build's PATH: the first 2026-12-07 build took 41 of them from
# the Windows Performance Toolkit folder and was refused as foreign binaries.
OS_COMPONENT = "a Windows 10+ system component (Universal C Runtime / API set; installer.iss MinVersion=10.0)"
OS_FILES = (("api-ms-win-*.dll", OS_COMPONENT), ("ucrtbase.dll", OS_COMPONENT))
# File bans: (pattern, reason). Matched, lower case, against the bundle-relative path (with "/") when the pattern has a
# "/", else against every component of it (a file or folder name). fnmatch syntax.
BANNED_FILES = (
    ("*qfluentwidgets*", "QFluentWidgets (GPLv3)"), ("*qframelesswindow*", "QFluentWidgets dependency"),
    ("*darkdetect*", "QFluentWidgets dependency"),
    ("msbot/ui/modern/*", "the developer interface (QFluentWidgets)"),
    ("pyside6/qml/*", "the QML tree (not used; GPL-only modules inside)"), ("*/qmltooling/*", "QML tooling"),
    ("*virtualkeyboard*", "Qt Virtual Keyboard (GPL-only)"), ("qt6quick3d*", "Qt Quick 3D (GPL-only)"),
    ("qtquick3d*", "Qt Quick 3D (GPL-only)"), ("qt6graphs*", "Qt Graphs (GPL-only)"), ("qtgraphs*", "Qt Graphs (GPL-only)"),
    ("qt6quicktimeline*", "Qt Quick Timeline (GPL-only)"), ("qt6charts*", "Qt Charts (GPL-only)"),
    ("qtcharts*", "Qt Charts (GPL-only)"), ("qt6datavisualization*", "Qt Data Visualization (GPL-only)"),
    ("qtdatavisualization*", "Qt Data Visualization (GPL-only)"),
    ("qt6multimedia*", "Qt Multimedia (not used)"), ("qtmultimedia*", "Qt Multimedia (not used)"),
    ("*/plugins/multimedia/*", "Qt Multimedia plugins (not used)"), ("qt6spatialaudio*", "Qt Spatial Audio (not used)"),
    ("qt6webenginequick*", "Qt WebEngine Quick (QML; not used)"), ("qtwebenginequick*", "Qt WebEngine Quick (QML; not used)"),
    ("qpdf.dll", "the Qt PDF image plugin (not used)"), ("qt6pdf*", "Qt PDF (not used)"),
    ("qopensslbackend.dll", "Qt's OpenSSL TLS backend (not used: the page is local; Schannel stays)"),
    ("libssl-3-x64.dll", "OpenSSL for Qt's TLS backend (not used; once copied from PATH)"),
    ("libcrypto-3-x64.dll", "OpenSSL for Qt's TLS backend (not used; once copied from PATH)"),
    ("opencv_videoio_ffmpeg*", "OpenCV's FFmpeg (LGPL-2.1; not used)"),
    ("avcodec-*.dll", "FFmpeg of Qt Multimedia (not used)"), ("avformat-*.dll", "FFmpeg of Qt Multimedia (not used)"),
    ("avutil-*.dll", "FFmpeg of Qt Multimedia (not used)"), ("swresample-*.dll", "FFmpeg of Qt Multimedia (not used)"),
    ("swscale-*.dll", "FFmpeg of Qt Multimedia (not used)"),
    ("*.debug.pak", "Qt WebEngine debug resources"), ("*.debug.bin", "Qt WebEngine debug resources"),
    ("opengl32sw.dll", "software OpenGL (Mesa llvmpipe; no reviewed notice): Qt's OpenGL fallback only - Qt 6 renders "
                       "Qt Quick / Qt WebEngine through Direct3D 11 on Windows by default (ASSUMED: to be confirmed on "
                       "the real build, also on a PC without a GPU driver)"),
    ("_imagingft*", "Pillow's FreeType binding (not used; no reviewed notice)"),
    ("pywin32_system32", "pywin32 (not used)"), ("pywintypes*", "pywin32 (not used)"), ("pythoncom*", "pywin32 (not used)"),
    ("win32com", "pywin32 (not used)"), ("pythonwin", "pywin32 (not used)"), ("win32api*.pyd", "pywin32 (not used)"),
    ("win32gui*.pyd", "pywin32 (not used)"), ("_win32sysloader*.pyd", "pywin32 (not used)"),
    # Measured on the 2026-12-07 build (pefile, the import tables of every bundled binary): no reviewed notice covered
    # these, and none is needed. Qt6Positioning.dll itself stays (Qt WebEngine links it); its plugins are loaded only
    # for a page's geolocation request, which the interface never makes and the shell never grants.
    ("*/plugins/position/*", "Qt Positioning plugins (geolocation sources; not used, nothing links them)"),
    ("qt6serialport*", "Qt Serial Port (not used: only the NMEA position plugin links it)"),
    ("win32/*", "pywin32's extension modules (not used: reached only through lazy imports the program never runs; "
                "they need pywintypes, which never ships)"),
) + OS_FILES
BINARY_SUFFIXES = (".dll", ".pyd", ".exe")
# The Qt WebEngine runtime the React shell needs (file names, anywhere in the bundle): a build without one of them would
# give the customer a window that cannot show the interface. Qt WebEngine's link closure (see the module text).
WEB_ENGINE_RUNTIME = ("Qt6WebEngineCore.dll", "Qt6WebEngineWidgets.dll", "QtWebEngineProcess.exe",
                      "QtWebEngineCore.pyd", "QtWebEngineWidgets.pyd", "Qt6Qml.dll", "Qt6QmlMeta.dll",
                      "Qt6QmlModels.dll", "Qt6Quick.dll", "Qt6QuickWidgets.dll", "Qt6WebChannel.dll",
                      "Qt6Positioning.dll", "Qt6OpenGL.dll", "Qt6PrintSupport.dll", "icudtl.dat",
                      "qtwebengine_resources.pak", "v8_context_snapshot.bin")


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


def measure(src_root=None, external=None, skip=()):
    """E-11: {dest: (files, bytes)} per entry and "total", measured on the sources the build would bundle. skip: entries
    not measured (build.py --check before the React build exists)."""
    out, n, b = {}, 0, 0
    for e in ENTRIES:
        if e.dest in skip:
            continue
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
    - no licence-banned file (BANNED_FILES: QFluentWidgets, GPL-only Qt modules, the QML tree, OpenCV's FFmpeg ...);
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
    problems += [f"banned from a customer build ({why}): {rel}" for rel, why in banned_in(bundle_files(root))]
    from msbot import geometry_catalog as GC
    if (root / "geometry_catalog").is_dir() and GC.is_stale(root / "geometry_catalog"):
        problems.append("geometry_catalog/catalog.json is stale: rebuild it in the checkout before the build")
    return problems


def check_modules(names):
    """Problems of the Python modules a build would contain (the Analysis' pure modules): tests, lab tools, the build
    tooling, the licence-banned modules (BANNED_MODULES) and the classic-only ones (CLASSIC_ONLY_MODULES) never go
    into a customer build."""
    bad = sorted({n for n in names for x in EXCLUDED_MODULES + BANNED_MODULES + CLASSIC_ONLY_MODULES
                  if n == x or n.startswith(x + ".")})
    return [f"module must not be bundled: {n}" for n in bad]


def banned_reason(rel):
    """Why the bundle-relative file `rel` must never ship (BANNED_FILES), or None."""
    path = PurePosixPath(str(rel).replace("\\", "/")).as_posix().lower()
    parts = path.split("/")
    for pat, why in BANNED_FILES:
        if "/" in pat:
            if fnmatch.fnmatchcase(path, pat) or fnmatch.fnmatchcase("/" + path, pat):
                return why
        elif any(fnmatch.fnmatchcase(x, pat) for x in parts):
            return why
    return None


def banned_in(paths):
    """[(path, reason)] of the banned files among bundle-relative `paths`."""
    return [(p, why) for p in paths for why in (banned_reason(p),) if why]


def keep(toc):
    """A PyInstaller TOC (binaries or datas: (dest, source, typecode)) without the banned files, Windows' own
    components (OS_FILES) among them, wherever they were found. Returns (kept, dropped)."""
    kept, dropped = [], []
    for entry in toc:
        (dropped if banned_reason(entry[0]) else kept).append(entry)
    return kept, dropped


def _inside(path, root):
    p, r = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def build_roots():
    """Where a shipped binary may come from: this Python's installation, the build's virtual environment, the checkout."""
    import sys
    return tuple(dict.fromkeys(str(Path(x).resolve()) for x in (sys.base_prefix, sys.prefix, release.SOURCE_ROOT)))


def foreign_binaries(toc, roots=None):
    """[(dest, source)] of the binaries (.dll / .pyd / .exe) in `toc` whose source lies outside `roots`
    (build_roots()): a DLL picked up from PATH or another program is never shipped."""
    roots = build_roots() if roots is None else roots
    return [(e[0], e[1]) for e in toc if str(e[0]).lower().endswith(BINARY_SUFFIXES) and e[1]
            and not any(_inside(e[1], r) for r in roots)]


def runtime_missing(paths):
    """The WEB_ENGINE_RUNTIME file names absent from bundle-relative `paths`."""
    names = {PurePosixPath(p).name.lower() for p in paths}
    return [n for n in WEB_ENGINE_RUNTIME if n.lower() not in names]


def collected_problems(collected, roots=None):
    """Problems recorded by the spec's collected.json (a dict: roots, binaries, datas, dropped, and the one-file
    launcher's launcher_binaries): a kept binary from outside the build roots, or a kept banned file. [] = good."""
    kept = [tuple(e) for key in ("binaries", "datas", "launcher_binaries") for e in collected.get(key, ())]
    out = [f"binary from outside this Python / venv / checkout: {d} <- {src}"
           for d, src in foreign_binaries(kept, roots if roots is not None else collected.get("roots") or None)]
    out += [f"banned from a customer build ({why}): {d}" for d, why in banned_in([e[0] for e in kept])]
    return out


def bundle_files(bundle_root):
    """Every file below `bundle_root`, bundle-relative with "/" (links are not entered)."""
    root, out = Path(bundle_root), []
    for d, dirs, names in os.walk(root):
        dirs[:] = [n for n in dirs if not _is_link(os.path.join(d, n))]
        out += [(Path(d) / n).relative_to(root).as_posix() for n in names]
    return sorted(out)
