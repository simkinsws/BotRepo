"""Third-party licence notices of a build, and the licence checks of a customer build (R3, 2026-12-06; licence
compliance, 2026-12-07, V1_LICENSING_STATUS.md). Not legal advice: this module makes that analysis' requirements
mechanical. Distribution stays blocked until the user records the decisions in release_build/decisions.py.

THE NOTICES (generate): the distributions that provide the runtime code's third-party imports (RUNTIME_IMPORTS,
matched with importlib.metadata.packages_distributions()) and their Requires-Dist closure for Windows (requirements
with any other marker, such as an extra or another platform, are left out); the build tools whose code ships in the
EXEs (PyInstaller's bootloader, its and pyinstaller-hooks-contrib's run-time hooks); the Python runtime (its
LICENSE.txt and the incorporated-software section of its documentation); the pinned texts in release_build/notices;
the bundled assets' licence files (default_extra_files: the Lucide icons, the React interface's npm notices). Per
package: name, version, licence, home page and the full text of every licence file its metadata lists. The head says
NOT FOR DISTRIBUTION, with the reasons, whenever distributable_problems() is not empty.

PINNED TEXTS (release_build/notices, PINNED): the canonical LGPL-3.0, GPL-3.0 (LGPL-3.0 incorporates it) and LGPL-2.1
(parts of Chromium, FFmpeg), the Feather MIT licence (the Lucide icons derived from Feather) and Python's
incorporated-software notices (OpenSSL, expat, libmpdec, zlib, mimalloc, Zstandard, ...). Each file is checked by its
SHA-256 (of the text with LF line ends: Git checks text files out with CRLF here). Provenance is in PINNED.

QT AND CHROMIUM NOTICES (an OPEN ITEM, not generated here): Qt's own third-party notices and Chromium's credits must be
generated from the EXACT source of what ships and placed at notices/QT_NOTICES and notices/CHROMIUM_NOTICES:
  - QT_NOTICES: from the shipped Qt 6.12.0 modules' qt_attribution.json files (or Qt's SPDX SBOM for 6.12.0), with
    Qt WebEngine's own Qt attributions;
  - CHROMIUM_NOTICES: Chromium's credits generator (tools/licenses/licenses.py credits) in the Qt WebEngine 6.12.0
    source tree (Chromium 140.0.7339.225), or the vendor's published licence listing for exactly that release.
Each starts with header lines "<Key> version: <value>" naming what it was generated for (QT_HEADERS) and a line
"Generated from: <source>". The check compares those versions with the build environment's (installed_versions()). A
missing, unversioned or mismatched file refuses a distributable build. Nothing here downloads Qt or Chromium sources.

THE CHECKS:
  - distributable_problems(report): before the build (release_build/build.py --distributable refuses while it lists
    anything): pinned texts, build-tool notices, Python, Qt / Chromium notices, draft end-user terms or source offer,
    missing asset notices, a forbidden distribution in the closure, and every open decision gate (decisions.py).
  - bundle_problems(bundle_root, report, modules): the BUILT bundle (_internal). Every binary (.dll, .pyd, .exe) must
    map to a notice the report has (BINARY_NOTICES; anything unknown is refused, with the reason for the known
    cases); no QFluentWidgets file or module; the React notices file (REACT_NOTICES) present; PySide6 / shiboken6
    Python parts present as plain files (REPLACING_QT.txt promises that). Development / internal builds may only warn.

BANNED: QFluentWidgets (PySide6-Fluent-Widgets: GPLv3 or a commercial licence, F-08) and the packages only it needs
never ship. It is not a runtime import any more (the developer interface msbot.ui.modern alone uses it, and that never
ships: release_build/bundle_manifest.py), and FORBIDDEN_DISTRIBUTIONS / FORBIDDEN_IMPORTS / FORBIDDEN_FILES refuse it
if it ever reaches a customer build. Lifting the ban needs a reviewed commit here, after the user's decision."""
import datetime
import fnmatch
import hashlib
import importlib.metadata as md
import os
import platform
import re
import sys
from pathlib import Path, PurePosixPath

from msbot import release
from release_build import decisions

# Third-party import roots of the shipped runtime code (msbot/**, rb8/*.py, without the developer interface).
# tests/test_release_licenses.py checks this list against the code.
RUNTIME_IMPORTS = ("cv2", "numpy", "PIL", "PySide6", "shiboken6")
BUILD_TOOLS = ("pyinstaller", "pyinstaller-hooks-contrib")
FORBIDDEN_DISTRIBUTIONS = ("pyside6-fluent-widgets",)                       # F-08 (release_build/decisions.py)
FORBIDDEN_IMPORTS = ("qfluentwidgets", "qframelesswindow", "darkdetect")   # QFluentWidgets and what only it needs
FORBIDDEN_FILES = ("*qfluentwidgets*", "pyside6_fluent_widgets*", "*qframelesswindow*",
                   "pysidesix_frameless_window*", "darkdetect*")           # any path component (fnmatch, lower case)
LICENCE_SUMMARY = {      # where the metadata's licence line is incomplete
    "pyinstaller": "GPL-2.0-or-later with the bootloader exception; run-time hooks and modules Apache-2.0",
    "pyinstaller-hooks-contrib": "GPL-2.0-or-later; run-time hooks Apache-2.0"}
LICENCE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$|\.dist-info/licenses/", re.I)
WINDOWS_MARKER = re.compile(r"""^\s*(platform_system\s*==\s*["']Windows["']|sys_platform\s*==\s*["']win32["'])\s*$""")
NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
MAX_FILE_CHARS = 400_000

NOTICES_DIR = Path(__file__).resolve().parent / "notices"
# file in NOTICES_DIR: (title, SHA-256 of its text with LF line ends, provenance). The GNU texts are byte-identical to
# gnu.org's (fetched 2026-12-07) and were taken from copies on the build PC.
PINNED = {
    "LGPL-3.0.txt": ("GNU Lesser General Public License, version 3",
                     "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118",
                     "https://www.gnu.org/licenses/lgpl-3.0.txt; PySideSix-Frameless-Window 0.8.2's LICENSE plus the "
                     "final newline it lacks"),
    "GPL-3.0.txt": ("GNU General Public License, version 3",
                    "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986",
                    "https://www.gnu.org/licenses/gpl-3.0.txt; Git for Windows' xz COPYING.GPLv3"),
    "LGPL-2.1.txt": ("GNU Lesser General Public License, version 2.1",
                     "20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95",
                     "https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt; Git for Windows' libiconv COPYING.LIB"),
    "Feather-MIT.txt": ("Feather (MIT): the Lucide icons derived from Feather, in msbot/assets/icons/lucide and in the "
                        "React interface's lucide-react",
                        "308028e93fcf84972523cdf6e616f73168546b4953895f516d01287f16fe7bee",
                        "https://raw.githubusercontent.com/feathericons/feather/main/LICENSE, fetched 2026-12-07"),
    "Python-incorporated-software.txt": ("Python: licenses and acknowledgements for incorporated software",
                                         "10786818efccbce61d0540cc253fa9b256f18cda42e173c8439750545570bd8b",
                                         "Python 3.14.4 Doc/html/_sources/license.rst.txt, that section to the end "
                                         "(python_incorporated_section())"),
}
PYTHON_NOTICES, PYTHON_NOTICES_VERSION = "Python-incorporated-software.txt", "3.14.4"
PY_SECTION = "Licenses and Acknowledgements for Incorporated Software"
DRAFT_MARKER = "DRAFT - NOT FOR DISTRIBUTION"          # installer.iss checks the end-user terms for it as well
DRAFT_FILES = ("END_USER_TERMS.txt", "SOURCE_OFFER.txt")             # the user's texts; placeholders until decided
OWN_TEXTS = ("REPLACING_QT.txt", "THIRD_PARTY_SUMMARY.txt")          # LGPL 4(d)/(e) instructions; the installer page
QT_NOTICES, CHROMIUM_NOTICES = "qt/QT_THIRD_PARTY_NOTICES.txt", "qt/CHROMIUM_CREDITS.txt"
QT_HEADERS = {QT_NOTICES: ("Qt", "PySide6"), CHROMIUM_NOTICES: ("PySide6-WebEngine", "Chromium")}
CHROMIUM_OF_WEBENGINE = {"6.12.0.140": "140.0.7339.225"}   # MEASURED qWebEngineChromiumVersion(), 2026-12-07
HEADER = re.compile(r"^([A-Za-z0-9-]+) version:\s*(\S+)\s*$")
REACT_NOTICES = "msbot/ui/web/THIRD_PARTY_NOTICES.txt"    # webui/scripts/third-party-notices.mjs; bundle-relative too

# Every bundled binary maps to the notices it needs (bundle-relative, lower case, PurePosixPath.full_match; first
# match wins). Keys: a distribution name (its notice is generated), "lgpl" (LGPL-3.0 + GPL-3.0 texts), "qt" (lgpl + the
# Qt notices), "chromium" (the Chromium credits + LGPL-2.1), "python" (LICENSE.txt + the incorporated software),
# "microsoft" (the Microsoft Distributable Code terms in Python's LICENSE.txt; the end-user terms are a decision gate),
# "msbot" (the program's own). Qt modules and plugins are an ALLOW list of LGPL ones: Qt WebEngine's link closure
# (measured with pefile, 2026-12-07) and the widget interface's; a GPL-only or unknown Qt file maps to nothing.
QT_LGPL_MODULES = ("Core", "Gui", "Widgets", "Network", "Svg", "SvgWidgets", "Xml", "OpenGL", "PrintSupport", "Qml",
                   "QmlMeta", "QmlModels", "QmlWorkerScript", "Quick", "QuickWidgets", "Positioning", "WebChannel",
                   "WebEngineWidgets")
QT_PLUGINS = ("platforms/*.dll", "styles/*.dll", "iconengines/*.dll", "generic/*.dll", "networkinformation/*.dll",
              "imageformats/qgif.dll", "imageformats/qicns.dll", "imageformats/qico.dll", "imageformats/qjpeg.dll",
              "imageformats/qsvg.dll", "imageformats/qtga.dll", "imageformats/qtiff.dll", "imageformats/qwbmp.dll",
              "imageformats/qwebp.dll", "tls/qschannelbackend.dll", "tls/qcertonlybackend.dll")
MICROSOFT_RUNTIME = ("vcruntime140*.dll", "msvcp140*.dll", "concrt140.dll", "vcomp140.dll", "vccorlib140.dll",
                     "vcamp140.dll", "ucrtbase.dll", "api-ms-win-*.dll")
PYTHON_TOP_LEVEL = ("python3.dll", "python3*.dll", "*.pyd", "libssl-3.dll", "libcrypto-3.dll", "libffi-8.dll",
                    "sqlite3.dll", "zlib1.dll", "tcl86t.dll", "tk86t.dll")     # the python.org build's DLLs folder
UNMAPPED = (             # known binaries no notice covers, with the reason (checked before BINARY_NOTICES)
    ("**/*virtualkeyboard*", "Qt Virtual Keyboard is not available under the LGPL (GPL-only)"),
    ("pyside6/opengl32sw.dll", "Mesa llvmpipe (software OpenGL): no notice is generated for it; trim it or add one"),
    ("pil/_imagingft*.pyd", "FreeType: its licence needs a credit line with the FreeType year in the notices"),
    ("**/opencv_videoio_ffmpeg*.dll", "OpenCV's FFmpeg (LGPL-2.1) has no source plan and is unused: exclude it"),
    ("libssl-3-x64.dll", "not Python's OpenSSL (Git for Windows' copy on PATH)"),
    ("libcrypto-3-x64.dll", "not Python's OpenSSL (Git for Windows' copy on PATH)"),
)
BINARY_NOTICES = (
    *((f"**/{n}", ("microsoft",)) for n in MICROSOFT_RUNTIME),
    *((n, ("python",)) for n in PYTHON_TOP_LEVEL),
    ("msbot/native/rb8_norm2.dll", ("msbot",)),
    ("numpy/**", ("numpy",)), ("numpy.libs/libscipy_openblas*.dll", ("numpy",)),
    ("cv2/cv2.pyd", ("opencv-python",)),
    ("pil/*.pyd", ("pillow",)),
    ("pyside6/qt6webenginecore.dll", ("qt", "chromium")), ("pyside6/qtwebengineprocess.exe", ("qt", "chromium")),
    *((f"pyside6/qt6{m.lower()}.dll", ("qt",)) for m in QT_LGPL_MODULES),
    *((f"pyside6/plugins/{p}", ("qt",)) for p in QT_PLUGINS),
    ("pyside6/qtwebengine*.pyd", ("pyside6-webengine", "qt", "chromium")),
    ("pyside6/qt*.pyd", ("pyside6-essentials", "qt")),
    ("pyside6/pyside6*.dll", ("pyside6-essentials", "lgpl")),
    ("shiboken6/*", ("shiboken6", "lgpl")),
)
BINARY_SUFFIXES = (".dll", ".pyd", ".exe")
REPORT_KEYS = ("missing_texts", "build_tools_missing", "python_licence", "python_notices", "qt_notices", "drafts",
               "missing_extra", "forbidden")


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _requires(dist):
    """Names this distribution requires on Windows (no extra, no other platform or Python version)."""
    out = []
    for r in dist.requires or ():
        spec, _, marker = r.partition(";")
        if marker.strip() and not WINDOWS_MARKER.match(marker):
            continue
        m = NAME.match(spec)
        if m:
            out.append(m.group(1))
    return out


def runtime_distributions(imports=RUNTIME_IMPORTS):
    """{normalized name: Distribution} of the runtime imports' distributions and their Windows closure."""
    by_import = md.packages_distributions()
    todo, found = [], {}
    for imp in imports:
        names = by_import.get(imp)
        if not names:
            raise LookupError(f"no installed distribution provides the import {imp!r}")
        todo += names
    while todo:
        n = todo.pop()
        if norm(n) in found:
            continue
        try:
            d = md.distribution(n)
        except md.PackageNotFoundError:
            raise LookupError(f"required distribution {n!r} is not installed") from None
        found[norm(n)] = d
        todo += _requires(d)
    return dict(sorted(found.items()))


def declared_licence(dist):
    m = dist.metadata
    if norm(m["Name"]) in LICENCE_SUMMARY:
        return LICENCE_SUMMARY[norm(m["Name"])]
    lic = m.get("License-Expression") or (m.get("License") or "").strip()
    if lic and len(lic) < 120 and "\n" not in lic:
        return lic
    classifiers = [c.split(" :: ")[-1] for c in m.get_all("Classifier") or () if c.startswith("License ::")]
    return "; ".join(classifiers) or (lic.splitlines()[0][:120] if lic else "not declared")


def licence_files(dist):
    """[(path in the package, text)] of the licence files the distribution's metadata lists."""
    out = []
    for f in dist.files or ():
        p = str(f).replace("\\", "/")
        if LICENCE_FILE.search(p) and not p.endswith((".pyc", ".py", ".pyi", ".h")):
            try:
                text = Path(f.locate()).read_bytes().decode("utf-8", errors="replace")
            except (OSError, ValueError):
                continue
            if text is not None and text.strip():
                out.append((p, text[:MAX_FILE_CHARS]))
    return out


def _homepage(dist):
    m = dist.metadata
    if m.get("Home-page"):
        return m["Home-page"]
    for u in m.get_all("Project-URL") or ():
        label, _, url = u.partition(",")
        if label.strip().lower() in ("homepage", "home", "source", "repository"):
            return url.strip()
    return ""


def _read(path):
    return Path(path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def lf_sha256(path):
    """SHA-256 of a text file with LF line ends (a CRLF checkout hashes the same)."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def python_incorporated_section(base_prefix=None):
    """The incorporated-software section of a Python installation's documentation (LF), or None without it. How
    PYTHON_NOTICES was made: re-pin it from the build's Python whenever that Python's version changes."""
    p = Path(base_prefix or sys.base_prefix) / "Doc" / "html" / "_sources" / "license.rst.txt"
    if not p.is_file():
        return None
    text = _read(p)
    i = text.find("\n" + PY_SECTION + "\n")
    return text[i + 1:].rstrip("\n") + "\n" if i >= 0 else None


def pinned_problems(notices_dir=None):
    """{file: problem} of the PINNED texts that are missing or changed ({} = all good)."""
    nd, out = Path(notices_dir or NOTICES_DIR), {}
    for name, (_, digest, _) in PINNED.items():
        if not (nd / name).is_file():
            out[name] = f"{name} is missing from release_build/notices"
        elif lf_sha256(nd / name) != digest:
            out[name] = f"{name} differs from its pinned text (SHA-256)"
    return out


def installed_versions():
    """The versions the Qt / Chromium notices must name: the build environment's PySide6, Qt, PySide6-WebEngine and
    the Chromium inside it (CHROMIUM_OF_WEBENGINE; an unknown WebEngine release leaves Chromium unknown)."""
    out = {}
    for key, dist in (("PySide6", "pyside6-essentials"), ("PySide6-WebEngine", "pyside6-webengine")):
        try:
            out[key] = md.version(dist)
        except md.PackageNotFoundError:
            pass
    try:
        from PySide6.QtCore import qVersion
        out["Qt"] = qVersion()
    except ImportError:
        pass
    if out.get("PySide6-WebEngine") in CHROMIUM_OF_WEBENGINE:
        out["Chromium"] = CHROMIUM_OF_WEBENGINE[out["PySide6-WebEngine"]]
    return out


def notice_header(path):
    """{key: version} of the "<Key> version: <value>" lines, and "Generated from", in a notices file's first 40
    lines."""
    out = {}
    for line in _read(path).split("\n")[:40]:
        m = HEADER.match(line.strip())
        if m:
            out[m.group(1)] = m.group(2)
        elif line.startswith("Generated from:") and line.split(":", 1)[1].strip():
            out["Generated from"] = line.split(":", 1)[1].strip()
    return out


def qt_notice_problems(notices_dir=None, versions=None):
    """{QT_NOTICES / CHROMIUM_NOTICES: [problems]} (an empty list = that file is good)."""
    nd = Path(notices_dir or NOTICES_DIR)
    versions = installed_versions() if versions is None else versions
    out = {}
    for rel, keys in QT_HEADERS.items():
        p, probs = nd / rel, []
        if not p.is_file():
            probs.append(f"{rel} is missing: generate it from the exact source of what ships (an open item)")
        else:
            h = notice_header(p)
            if not h.get("Generated from"):
                probs.append(f"{rel} does not say what it was generated from")
            for k in keys:
                if not versions.get(k):
                    probs.append(f"{rel}: the build environment's {k} version is unknown")
                elif h.get(k) != versions[k]:
                    probs.append(f"{rel} names {k} {h.get(k) or '(none)'}, the build ships {versions[k]}")
        out[rel] = probs
    return out


def draft_problems(notices_dir=None):
    """Missing user texts or instructions, and the user texts that are still the DRAFT placeholder."""
    nd, out = Path(notices_dir or NOTICES_DIR), []
    for name in DRAFT_FILES + OWN_TEXTS:
        if not (nd / name).is_file():
            out.append(f"{name} is missing from release_build/notices")
        elif name in DRAFT_FILES and DRAFT_MARKER in _read(nd / name):
            out.append(f"{name} is still the DRAFT placeholder: the user's text is needed")
    return out


def generate(version, f08_recorded=None, distributions=None, build_tools=BUILD_TOOLS, extra_files=None,
             notices_dir=None, versions=None):
    """(notice text, report). f08_recorded is accepted for the build script's call and not used: F-08 is a decision
    gate (decisions.open_gates()). report keys: REPORT_KEYS, "packages" [(name, version, licence)], "have" (the notice
    keys the text covers, for bundle_problems) and "gpl_ui_library" (a forbidden distribution is in the closure)."""
    nd = Path(notices_dir or NOTICES_DIR)
    dists = runtime_distributions() if distributions is None else distributions
    tools, tools_missing = {}, []
    for t in build_tools:
        try:
            tools[norm(t)] = md.distribution(t)
        except md.PackageNotFoundError:
            tools_missing.append(t)
    pkgs = list(dists.values()) + list(tools.values())
    rows = [(d.metadata["Name"], d.version, declared_licence(d)) for d in pkgs]
    forbidden = sorted(n for n in dists if n in FORBIDDEN_DISTRIBUTIONS)
    pinned = pinned_problems(nd)
    py = Path(sys.base_prefix) / "LICENSE.txt"
    py_problems = [] if platform.python_version() == PYTHON_NOTICES_VERSION else [
        f"{PYTHON_NOTICES} is pinned for Python {PYTHON_NOTICES_VERSION}, this build runs Python "
        f"{platform.python_version()}: re-pin it from that Python (python_incorporated_section())"]
    qt = qt_notice_problems(nd, versions)
    extras = dict(extra_files or {})
    missing_extra = [title for title, path in extras.items() if not Path(path).is_file()]
    have = {norm(n) for n, _, _ in rows} | {"msbot"}
    if not ({"LGPL-3.0.txt", "GPL-3.0.txt"} & set(pinned)):
        have.add("lgpl")
        if not qt[QT_NOTICES]:
            have.add("qt")
    if not qt[CHROMIUM_NOTICES] and "LGPL-2.1.txt" not in pinned:
        have.add("chromium")
    if py.is_file():
        have.add("microsoft")
        if PYTHON_NOTICES not in pinned and not py_problems:
            have.add("python")
    report = {"packages": rows, "missing_texts": sorted(pinned.values()), "build_tools_missing": tools_missing,
              "python_licence": py.is_file(), "python_notices": py_problems,
              "qt_notices": [p for probs in qt.values() for p in probs], "drafts": draft_problems(nd),
              "missing_extra": missing_extra, "forbidden": forbidden, "gpl_ui_library": bool(forbidden),
              "have": sorted(have)}
    problems = distributable_problems(report)

    def text_of(name):
        return _read(nd / name).rstrip() if (nd / name).is_file() else f"({name} is missing)"

    head = [f"THIRD-PARTY NOTICES - MS Farm Bot {version}",
            f"Generated {datetime.date.today().isoformat()} by release_build/licenses.py from the installed packages' "
            "metadata and the texts in release_build/notices. The program's own code is not covered by these notices.",
            ""]
    if problems:
        head += ["NOT FOR DISTRIBUTION: this build does not meet the licence requirements of a distributable build:",
                 *(f"  - {p}" for p in problems), ""]
    head += ["== Qt and the GNU LGPL",
             "  This program uses Qt 6, Qt for Python (PySide6, shiboken6) and Qt WebEngine (which contains Chromium)",
             "  under the GNU Lesser General Public License version 3 (LGPL-3.0). Qt is Copyright (C) The Qt Company",
             "  Ltd. and other contributors. The LGPL-3.0, the GNU GPL-3.0 it incorporates and the LGPL-2.1 (parts of",
             "  Chromium) are at the end of this file and in the \"licenses\" folder beside it.",
             "  The Qt libraries are separate files you may replace: see \"How to replace the Qt libraries\" below.",
             "  Source code of the LGPL parts: see \"Source code of the LGPL parts\" below.",
             "  Qt's and Chromium's own third-party notices: "
             + ", ".join("licenses\\" + p.replace("/", "\\") for p in QT_HEADERS) + ".",
             "", "== Packages", *(f"  {n} {v}: {lic}" for n, v, lic in rows)]
    head += [f"  {t}: NOT INSTALLED - its notice is added by the build that uses it" for t in tools_missing]
    body = ["", "=" * 100, "How to replace the Qt libraries", text_of("REPLACING_QT.txt"),
            "", "=" * 100, "Source code of the LGPL parts", text_of("SOURCE_OFFER.txt")]
    for d in pkgs:
        body += ["", "=" * 100, f"{d.metadata['Name']} {d.version}", f"Licence: {declared_licence(d)}"]
        if _homepage(d):
            body.append(f"Home page: {_homepage(d)}")
        files = licence_files(d)
        if not files:
            body.append("(the package's metadata lists no licence file)")
        for p, text in files:
            body += ["", f"--- {p}", text.rstrip()]
    body += ["", "=" * 100, f"Python {sys.version.split()[0]} (the runtime inside the program)"]
    body.append(_read(py).rstrip() if py.is_file() else "(LICENSE.txt of this Python was not found)")
    body += ["", "--- " + PINNED[PYTHON_NOTICES][0], text_of(PYTHON_NOTICES)]
    for title, path in extras.items():
        body += ["", "=" * 100, title, _read(path).rstrip() if Path(path).is_file() else "(missing)"]
    body += ["", "=" * 100, PINNED["Feather-MIT.txt"][0], text_of("Feather-MIT.txt")]
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt", "LGPL-2.1.txt"):
        body += ["", "=" * 100, PINNED[name][0], text_of(name)]
    return "\n".join(head + body) + "\n", report


def default_extra_files(src_root=None, web_ui=None):
    """Licence files of bundled assets (not Python packages): the Lucide icons (ISC) and the React interface's npm
    notices (REACT_NOTICES, written by the web build into `web_ui`, default <checkout>/msbot/ui/web)."""
    root = Path(src_root or release.SOURCE_ROOT)
    web = Path(web_ui) if web_ui else root / PurePosixPath(REACT_NOTICES).parent
    return {"Lucide icons (msbot/assets/icons/lucide; ISC)": root / "msbot/assets/icons/lucide/LICENSE",
            "React interface (msbot/ui/web): its npm packages": web / PurePosixPath(REACT_NOTICES).name}


def distributable_problems(report):
    """Why these notices and decisions are not good enough for a distributable build ([] = good). A report without
    the keys generate() writes is refused."""
    absent = [k for k in REPORT_KEYS if k not in report]
    if absent:
        return [f"the licence report lacks {', '.join(absent)} (it must come from licenses.generate)"]
    out = [f"licence text: {p}" for p in report["missing_texts"]]
    out += [f"{t} is not installed, so its notice is missing" for t in report["build_tools_missing"]]
    if not report["python_licence"]:
        out.append("the Python runtime's LICENSE.txt was not found")
    out += list(report["python_notices"]) + list(report["qt_notices"]) + list(report["drafts"])
    out += [f"the notices of {t} are missing" for t in report["missing_extra"]]
    out += [f"{n} is in the runtime closure: it must never ship (GPLv3; F-08)" for n in report["forbidden"]]
    out += [f"unrecorded user decision: {what} (release_build/decisions.py {name} is None)"
            for name, what in decisions.open_gates()]
    return out


def _lower(rel):
    return PurePosixPath(str(rel).replace("\\", "/")).as_posix().lower()


def binary_notice(rel):
    """(notice keys, None) for a bundle-relative binary, or (None, why no notice covers it)."""
    p = PurePosixPath(_lower(rel))
    for pattern, why in UNMAPPED:
        if p.full_match(pattern):
            return None, why
    for pattern, keys in BINARY_NOTICES:
        if p.full_match(pattern):
            return keys, None
    return None, "not on the reviewed list (release_build/licenses.py BINARY_NOTICES): review its licence first"


def forbidden_reason(rel):
    """Why a bundle-relative path must never ship for licence reasons (QFluentWidgets), or None."""
    if any(fnmatch.fnmatchcase(part, pat) for part in _lower(rel).split("/") for pat in FORBIDDEN_FILES):
        return "QFluentWidgets or a package only it needs (F-08)"
    return None


def files_problems(paths, report, modules=()):
    """Licence problems of a built bundle given as bundle-relative `paths` (and, optionally, the module names in its
    archive). [] = good."""
    have, low = set(report.get("have", ())), {_lower(p) for p in paths}
    out = []
    for rel in sorted(paths):
        why = forbidden_reason(rel)
        if why:
            out.append(f"forbidden in a customer build ({why}): {rel}")
        elif _lower(rel).endswith(BINARY_SUFFIXES):
            keys, why = binary_notice(rel)
            if keys is None:
                out.append(f"no notice covers {rel}: {why}")
            elif [k for k in keys if k not in have]:
                lacking = ", ".join(k for k in keys if k not in have)
                out.append(f"{rel} needs the notices of {lacking}, which are missing")
    out += [f"forbidden module in a customer build (F-08): {m}" for m in sorted(modules)
            if m.split(".")[0] in FORBIDDEN_IMPORTS]
    if REACT_NOTICES.lower() not in low:
        out.append(f"the React interface's notices file is missing from the bundle: {REACT_NOTICES}")
    if any(p.startswith("pyside6/") and p.endswith(BINARY_SUFFIXES) for p in low):
        for pkg in ("pyside6", "shiboken6"):
            if not {f"{pkg}/__init__.py", f"{pkg}/__init__.pyc"} & low:
                out.append(f"{pkg}'s Python parts are not plain files in the bundle (LGPL: REPLACING_QT.txt promises "
                           "they are; collect them with module_collection_mode 'py')")
    return out


def bundle_problems(bundle_root, report, modules=()):
    """files_problems() of every file below the built bundle's root (_internal); links are not entered."""
    root, paths = Path(bundle_root), []
    for d, dirs, names in os.walk(root):
        dirs[:] = [n for n in dirs if not (os.path.islink(Path(d) / n) or os.path.isjunction(Path(d) / n))]
        paths += [(Path(d) / n).relative_to(root).as_posix() for n in names]
    return files_problems(paths, report, modules)
