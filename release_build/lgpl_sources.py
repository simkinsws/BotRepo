"""The Corresponding Source of the LGPL parts, and the Qt / Chromium notices generated from it (LGPL_SOURCE_DECISION,
user 2026-12-07: the LGPL route, no paid commercial licence, the program's own source closed). Not legal advice.

WHAT SHIPS UNDER THE LGPL (V1_LICENSING_STATUS.md sections 2 and 3), unmodified, from the PyPI wheels the build
environment installs: Qt 6.12.1 (the modules and plugins release_build/licenses.py allows: QT_LGPL_MODULES,
QT_PLUGINS), Qt WebEngine (Chromium 140.0.7339.264 with FFmpeg and Chromium's other LGPL-2.1 parts, inside
Qt6WebEngineCore.dll) and Qt for Python 6.12.1 (PySide6, shiboken6). No other LGPL component ships: OpenCV's FFmpeg DLL
and Qt PDF are banned (bundle_manifest.BANNED_FILES), PySideSix-Frameless-Window never ships (F-08), and the LGPL text in
Pillow's notices is xz's command line tools' (not shipped; Pillow's liblzma is 0BSD). LGPL_WHEELS ties every LGPL
distribution of the runtime closure to its sources; an unknown one refuses a distributable build.

SOURCES, the pinned manifest: each archive's exact upstream file, its official download.qt.io URLs and the SHA-256
download.qt.io publishes for it (MirrorBrain's <url>.sha256; Qt's md5sums.txt as well where the folder has one), read
2026-12-07 for the Qt 6.12.1 / Qt WebEngine 6.140.0 / Qt for Python 6.12.1 pins (the WebEngine security patch re-pin;
before it: Qt 6.12.0 and Qt WebEngine 6.140.0-rc). The archives under official_releases and archive/ publish the same
SHA-256. BUILT_FOR names the build environment the manifest matches; manifest_problems() refuses a distributable
build when the installed versions differ (licenses.generate reports it with the Qt notices).

Qt WebEngine: PySide6-WebEngine 6.12.1.140 (PyPI, uploaded 2026-12-01) runs Chromium 140.0.7339.264 (MEASURED,
licenses.CHROMIUM_OF_WEBENGINE; qWebEngineVersion() 6.140.0). That is the final Qt WebEngine 6.140.0 of 2026-11-13: git
tag v6.140.0 on Qt's GitHub mirror, its src/3rdparty = qtwebengine-chromium commit WEBENGINE_CHROMIUM_COMMIT, whose
chromium/chrome/VERSION is 140.0.7339.264 (read 2026-12-07). The pin is matched by the Chromium version, the only
release marker the binary reports. The archive is an official release (official_releases/qtwebengine/6.140/6.140.0/src/,
with md5sums.txt; the same file under archive/, where Qt keeps releases it moves out of official_releases), not a
development release that Qt prunes. Fallback: git tag v6.140.0 of qtwebengine with qtwebengine-chromium commit
WEBENGINE_CHROMIUM_COMMIT (an archive made from git, not the release file). The git tags (Source.git_tag) were read
2026-12-07: v6.12.1 of the Qt repositories and v6.140.0 of qtwebengine on Qt's GitHub mirror; pyside-setup's v6.12.1 on
code.qt.io (pyside/pyside-setup.git: Qt's GitHub mirror has no pyside-setup).

PACKAGING TIME (the owner runs these; network; nothing here runs code from a downloaded file, it only reads text):
  python -m release_build.lgpl_sources check
      HEAD every archive URL and compare the SHA-256 download.qt.io publishes with the pin. Downloads nothing.
  python -m release_build.lgpl_sources fetch <folder>
      <folder> must be outside the checkout. Downloads every archive, verifies it against the pin, the published
      SHA-256 and md5sums.txt, then writes SHA256SUMS.txt and README.txt. Publish that folder next to the installer
      (SOURCE_OFFER.txt: "from the same place as the installer") and keep it for at least three years.
  python -m release_build.lgpl_sources notices --from-sources <folder> [--out <dir>]
      The EXACT notices from the fetched archives: qt/QT_THIRD_PARTY_NOTICES.txt (the qt_attribution.json files of the
      shipped modules) and qt/CHROMIUM_CREDITS.txt (every README.chromium of the Qt WebEngine source not marked
      "Shipped: no", after checking its chrome/VERSION). Default --out <folder>/notices; copy the two files to
      release_build/notices/qt by a reviewed commit.
  python -m release_build.lgpl_sources notices --from-git --out <dir>
      What made the committed files: Qt's notices from the qt_attribution.json files at the exact git tags on Qt's
      official GitHub mirror (exact); Chromium's from the Qt WebEngine documentation, the closest listing the vendor
      publishes (NOT exact, labelled so in the file: the licence check refuses it until the packaging step replaces it).
"""
import argparse
import datetime
import hashlib
import html
import json
import os
import posixpath
import re
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from msbot import release

BUILT_FOR = {"Qt": "6.12.1", "PySide6": "6.12.1", "shiboken6": "6.12.1", "PySide6-WebEngine": "6.12.1.140",
             "Chromium": "140.0.7339.264"}
WEBENGINE_VERSION, WEBENGINE_TAG = "6.140.0", "v6.140.0"
WEBENGINE_CHROMIUM_COMMIT = "e2b413ea3e2dc3c533335e12297abfda95b26cfa"     # qtwebengine v6.140.0's src/3rdparty
_QT = "https://download.qt.io/{}/qt/6.12/6.12.1/submodules/"
_WEBENGINE = "https://download.qt.io/{}/qtwebengine/6.140/6.140.0/src/"
_PYSIDE = "https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/"
GITHUB_API, GITHUB_RAW = "https://api.github.com/repos/qt/", "https://raw.githubusercontent.com/qt/"
WEBENGINE_DOCS = "https://doc.qt.io/qt-6/"            # Qt WebEngine's current documentation (redirects to its own)
USER_AGENT = "msbot-release-build"


@dataclass(frozen=True)
class Source:
    key: str            # the repository name; also the archive's stem
    version: str
    sha256: str         # published by download.qt.io (<url>.sha256), read 2026-12-07
    urls: tuple         # official download URLs, tried in order
    md5sums: str        # the folder's md5sums.txt, where Qt publishes one ("" = none)
    git_tag: str        # the tag on Qt's mirror the archive was made from
    covers: str         # what in the program it is the source of

    @property
    def archive(self):
        return PurePosixPath(self.urls[0]).name


def _qt(key, sha256, covers):
    name = f"{key}-everywhere-src-6.12.1.tar.xz"
    return Source(key, "6.12.1", sha256, (_QT.format("official_releases") + name, _QT.format("archive") + name),
                  _QT.format("official_releases") + "md5sums.txt", "v6.12.1", covers)


_WEBENGINE_ARCHIVE = f"qtwebengine-everywhere-src-{WEBENGINE_VERSION}.tar.xz"
SOURCES = (
    _qt("qtbase", "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53",
        "Qt Core, Gui, Widgets, Network, Xml, OpenGL, Print Support; the platform, style, TLS (Schannel), network "
        "information, generic and gif / ico / jpeg image plugins"),
    _qt("qtdeclarative", "91853e52d7ba958bfd85ea46b5efcf4a3b28b02e7bcd0e7c97a7b797ed6d1ecc",
        "Qt Qml, QmlMeta, QmlModels, QmlWorkerScript, Quick, Quick Widgets (Qt WebEngine links them)"),
    _qt("qtsvg", "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1",
        "Qt SVG, SVG Widgets; the svg image and icon plugins"),
    _qt("qtimageformats", "20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608",
        "the icns, tga, tiff, wbmp and webp image plugins"),
    _qt("qtpositioning", "8d8a27660c52c45ad71ab552968c1b073912cd09a4eb864ef67b7d6133e74fef",
        "Qt Positioning (Qt WebEngine links it)"),
    _qt("qtwebchannel", "1bbaf9a23f807f3d1dd749b85bd9c145e8ee9ca9361e00b2321897904209d09e", "Qt WebChannel"),
    _qt("qttranslations", "5d537a0b849df9a0586fb20435ce232bc3e21e95025134f6ea8f5cc19622158a",
        "Qt's translation files (*.qm), where the build ships them"),
    Source("qtwebengine", WEBENGINE_VERSION, "82352854a1d01dfe6abeefaf023554e4722c1d7df48ba3ce0078f6c0a9c7e1a3",
           (_WEBENGINE.format("official_releases") + _WEBENGINE_ARCHIVE,
            _WEBENGINE.format("archive") + _WEBENGINE_ARCHIVE),
           _WEBENGINE.format("official_releases") + "md5sums.txt", WEBENGINE_TAG,
           "Qt WebEngine Core, Widgets, QtWebEngineProcess.exe and their data files, with Chromium 140.0.7339.264 "
           "(FFmpeg and the other LGPL-2.1 parts inside)"),
    Source("pyside-setup", "6.12.1", "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300",
           (_PYSIDE + "pyside-setup-everywhere-src-6.12.1.tar.xz",), "", "v6.12.1",
           "Qt for Python: PySide6 (the *.pyd modules, pyside6.abi3.dll, its Python files) and shiboken6"),
)
BY_KEY = {s.key: s for s in SOURCES}

# Every Qt binary licenses.py allows, by the archive that is its source (tests check both lists against licenses.py).
QT_MODULE_SOURCE = {"Core": "qtbase", "Gui": "qtbase", "Widgets": "qtbase", "Network": "qtbase", "Xml": "qtbase",
                    "OpenGL": "qtbase", "PrintSupport": "qtbase", "Svg": "qtsvg", "SvgWidgets": "qtsvg",
                    "Qml": "qtdeclarative", "QmlMeta": "qtdeclarative", "QmlModels": "qtdeclarative",
                    "QmlWorkerScript": "qtdeclarative", "Quick": "qtdeclarative", "QuickWidgets": "qtdeclarative",
                    "Positioning": "qtpositioning", "WebChannel": "qtwebchannel", "WebEngineCore": "qtwebengine",
                    "WebEngineWidgets": "qtwebengine"}
QT_PLUGIN_SOURCE = {"platforms/*.dll": "qtbase", "styles/*.dll": "qtbase", "iconengines/*.dll": "qtsvg",
                    "generic/*.dll": "qtbase", "networkinformation/*.dll": "qtbase",
                    "imageformats/qgif.dll": "qtbase", "imageformats/qico.dll": "qtbase",
                    "imageformats/qjpeg.dll": "qtbase", "imageformats/qsvg.dll": "qtsvg",
                    "imageformats/qicns.dll": "qtimageformats", "imageformats/qtga.dll": "qtimageformats",
                    "imageformats/qtiff.dll": "qtimageformats", "imageformats/qwbmp.dll": "qtimageformats",
                    "imageformats/qwebp.dll": "qtimageformats", "tls/qschannelbackend.dll": "qtbase",
                    "tls/qcertonlybackend.dll": "qtbase"}
# LGPL distributions of the runtime closure: the archives that are their source, or None with why it never ships.
LGPL_WHEELS = {"pyside6": ("pyside-setup",), "pyside6-essentials": ("pyside-setup", "qtbase", "qtdeclarative", "qtsvg",
                                                                     "qtimageformats", "qttranslations"),
               "pyside6-addons": ("pyside-setup", "qtdeclarative", "qtpositioning", "qtwebchannel"),
               "pyside6-webengine": ("pyside-setup", "qtwebengine"), "shiboken6": ("pyside-setup",),
               "pyside6-pdf": None}                           # Qt PDF: banned (bundle_manifest.BANNED_FILES)
# The notices: the Qt documentation modules the program ships, and the repositories that hold their attributions.
QT_DOC_MODULES = ("qtcore", "qtgui", "qtwidgets", "qtnetwork", "qtxml", "qtopengl", "qtprintsupport", "qtsvg", "qtqml",
                  "qtquick", "qtpositioning", "qtwebchannel", "qtimageformats", "qtwebengine")
QT_NOTICE_REPOS = ("qtbase", "qtdeclarative", "qtsvg", "qtimageformats", "qtpositioning", "qtwebchannel",
                   "qttranslations", "qtwebengine")
CHROMIUM_ROOT = "src/3rdparty/chromium/"
CHROMIUM_SKIP = {"test", "tests", "testing", "testdata", "test_data", "examples", "docs", "demo", "demos"}
NOTICE_NAME = re.compile(r"(licen[cs]e|copying|copyright|notice|patents)", re.I)
MAX_TEXT = 2_000_000
CHUNK = 1 << 20


class SourceError(Exception):
    """A source archive, a checksum or a notice input is missing, different or unreadable: nothing is guessed."""


# ------------------------------------------------------------------------------------------------- the manifest
def manifest_problems(versions):
    """Why the pinned manifest does not match the build environment's `versions` (licenses.installed_versions())."""
    out = []
    for key, pinned in BUILT_FOR.items():
        have = versions.get(key)
        if not have:
            out.append(f"the LGPL source manifest (release_build/lgpl_sources.py) is pinned for {key} {pinned}; the "
                       f"build environment's {key} version is unknown")
        elif have != pinned:
            out.append(f"the LGPL source manifest (release_build/lgpl_sources.py) is pinned for {key} {pinned}, the "
                       f"build ships {have}: pin the matching source archives")
    return out


def wheel_problems(lgpl_distributions):
    """The LGPL distributions of the runtime closure ({normalized name}) without pinned sources."""
    return [f"{n} is an LGPL distribution with no pinned source (release_build/lgpl_sources.py LGPL_WHEELS)"
            for n in sorted(lgpl_distributions) if n not in LGPL_WHEELS]


# ------------------------------------------------------------------------------------------------- the network
def _open(url, method="GET", timeout=120):
    return urllib.request.urlopen(urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT}),
                                  timeout=timeout)


def _text(url, opener, limit=MAX_TEXT):
    with opener(url) as r:
        return r.read(limit).decode("utf-8", errors="replace")


def published_sha256(url, opener=_open):
    """The SHA-256 download.qt.io publishes for `url` (MirrorBrain's '<url>.sha256': '<hex>  <file name>')."""
    m = re.match(r"\s*([0-9a-f]{64})\s+\*?(\S+)", _text(url + ".sha256", opener, 4096))
    if not m or m.group(2) != PurePosixPath(url).name:
        raise SourceError(f"no published SHA-256 for {url}")
    return m.group(1)


def published_md5(source, opener=_open):
    """The MD5 Qt's md5sums.txt lists for the source's archive, or None where the folder has no md5sums.txt."""
    if not source.md5sums:
        return None
    for line in _text(source.md5sums, opener).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == source.archive:
            return parts[0].lower()
    raise SourceError(f"{source.md5sums} does not list {source.archive}")


def check(opener=_open, out=print):
    """HEAD every archive and compare its published SHA-256 (and MD5) with the pin. [] = all good."""
    problems = []
    for s in SOURCES:
        try:
            with opener(s.urls[0], "HEAD") as r:
                size = int(r.headers.get("Content-Length") or 0)
            if published_sha256(s.urls[0], opener) != s.sha256:
                raise SourceError(f"{s.archive}: the published SHA-256 differs from the pin")
            published_md5(s, opener)
        except (OSError, ValueError, SourceError) as e:
            problems.append(f"{s.archive}: {e}")
            continue
        out(f"OK  {s.archive}  {size / 2 ** 20:.1f} MiB  sha256 {s.sha256}")
    return problems


def _inside(child, parent):
    a, b = os.path.normcase(os.path.realpath(child)), os.path.normcase(os.path.realpath(parent))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def file_digests(path):
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            sha.update(chunk)
            md5.update(chunk)
    return sha.hexdigest(), md5.hexdigest()


def _download(source, part, opener, out):
    last = None
    for url in source.urls:
        try:
            with opener(url) as r, open(part, "wb") as f:
                while chunk := r.read(CHUNK):
                    f.write(chunk)
            return
        except OSError as e:
            last = e
            out(f"  {url}: {e}")
    raise SourceError(f"{source.archive} could not be downloaded: {last}")


def fetch(dest, opener=_open, out=print, sources=SOURCES):
    """Download every archive into `dest` (outside the checkout) and verify it: the pinned SHA-256, the SHA-256
    download.qt.io publishes, and Qt's md5sums.txt where there is one. Writes SHA256SUMS.txt and README.txt. An archive
    already there is kept if it verifies. Raises SourceError (a failed file is never kept)."""
    dest = Path(dest)
    if _inside(dest, release.SOURCE_ROOT):
        raise SourceError(f"{dest} is inside the checkout: give a folder outside it")
    dest.mkdir(parents=True, exist_ok=True)
    for s in sources:
        target = dest / s.archive
        if published_sha256(s.urls[0], opener) != s.sha256:
            raise SourceError(f"{s.archive}: the SHA-256 download.qt.io publishes differs from the pin")
        md5 = published_md5(s, opener)
        if not (target.is_file() and file_digests(target)[0] == s.sha256):
            part = target.with_name(target.name + ".part")
            out(f"downloading {s.archive}")
            _download(s, part, opener, out)
            sha, got_md5 = file_digests(part)
            if sha != s.sha256 or (md5 and got_md5 != md5):
                part.unlink()
                raise SourceError(f"{s.archive}: the download does not match the pinned / published checksums")
            os.replace(part, target)
        elif md5 and file_digests(target)[1] != md5:
            raise SourceError(f"{s.archive}: does not match the MD5 in {s.md5sums}")
        out(f"verified {s.archive}")
    (dest / "SHA256SUMS.txt").write_text("".join(f"{s.sha256}  {s.archive}\n" for s in sources), encoding="utf-8",
                                         newline="\n")      # LF: sha256sum -c reads a CR as part of the file name
    (dest / "README.txt").write_text(readme(sources), encoding="utf-8")
    return dest


def readme(sources=SOURCES):
    """README.txt of the published source folder."""
    lines = ["MS Farm Bot - source code of the LGPL parts", "",
             "These are the unmodified upstream source archives of the Qt, Qt WebEngine and Qt for Python libraries that",
             "MS Farm Bot contains (see SOURCE_OFFER.txt in the program's licenses folder). SHA256SUMS.txt lists their",
             "checksums.", ""]
    for s in sources:
        lines += [f"{s.archive}", f"    {s.covers}", f"    SHA-256 {s.sha256}", f"    upstream: {s.urls[0]}", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------- readers
class GitMirror:
    """A repository at a tag on Qt's official GitHub mirror (network; small text files only)."""

    def __init__(self, repo, tag, opener=_open):
        self.repo, self.tag, self.opener = repo, tag, opener
        self.label = f"{repo} (git tag {tag})"
        self._paths = None

    def paths(self):
        if self._paths is None:
            tree = json.loads(_text(f"{GITHUB_API}{self.repo}/git/trees/{self.tag}?recursive=1", self.opener,
                                    50_000_000))
            if tree.get("truncated") or "tree" not in tree:
                raise SourceError(f"the file list of {self.label} is incomplete")
            self._paths = {e["path"] for e in tree["tree"] if e.get("type") == "blob"}
        return self._paths

    def read(self, path):
        if path not in self.paths():
            return None
        return _text(f"{GITHUB_RAW}{self.repo}/{self.tag}/{path}", self.opener)


class TarArchive:
    """A source archive (.tar.xz) read without extracting anything: the text files `wanted(path)` accepts, up to
    MAX_TEXT bytes each, paths relative to the archive's top folder. read_more() takes a second pass for named
    paths."""

    def __init__(self, path, wanted, label=None):
        self.path, self.label = Path(path), label or Path(path).name
        self._names, self._texts = set(), {}
        self._scan(wanted, record=True)

    def _scan(self, wanted, record):
        with tarfile.open(self.path, "r|xz") as tar:
            for m in tar:
                rel = m.name.split("/", 1)[1] if "/" in m.name else ""
                if not m.isfile() or not rel:
                    continue
                if record:
                    self._names.add(rel)
                if rel not in self._texts and wanted(rel) and m.size <= MAX_TEXT:
                    self._texts[rel] = tar.extractfile(m).read().decode("utf-8", errors="replace")

    def paths(self):
        return self._names

    def read(self, path):
        return self._texts.get(path)

    def read_more(self, paths):
        missing = {p for p in paths if p in self._names and p not in self._texts}
        if missing:
            self._scan(lambda rel: rel in missing, record=False)


def _qt_wanted(rel):
    name = PurePosixPath(rel).name
    return (name == "qt_attribution.json" or rel.startswith("LICENSES/") or name == ".cmake.conf"
            or bool(NOTICE_NAME.search(name)))


# ------------------------------------------------------------------------------------------------- Qt notices
def licence_ids(expression):
    """The SPDX identifiers of a licence expression (AND / OR / WITH and parentheses removed)."""
    return [t for t in re.findall(r"[A-Za-z0-9.+-]+", expression or "") if t not in ("AND", "OR", "WITH")]


def qt_attributions(reader):
    """[(attribution file, entry)] of the LIBRARY attributions (QtParts 'libs', the default) of the shipped Qt modules
    (QT_DOC_MODULES) in one repository."""
    out = []
    for p in sorted(x for x in reader.paths() if PurePosixPath(x).name == "qt_attribution.json"):
        try:
            data = json.loads(reader.read(p) or "", strict=False)
        except ValueError as e:
            raise SourceError(f"{reader.label}: {p} is not readable JSON ({e})") from None
        for e in data if isinstance(data, list) else [data]:
            if "libs" in (e.get("QtParts") or ["libs"]) and e.get("QDocModule") in QT_DOC_MODULES:
                out.append((p, e))
    return out


def _texts(reader, files):
    out = []
    for path in files:
        text = reader.read(path)
        if text is None:
            raise SourceError(f"{reader.label}: {path} is missing: no licence text is invented")
        out.append((path, text))
    return out


def qt_section(reader, path, entry):
    """The notice of one attribution: its texts come only from the source (its LicenseFile(s), else the repository's
    LICENSES/<id>.txt for each identifier of its LicenseId)."""
    base = PurePosixPath(path).parent
    named = entry.get("LicenseFiles") or ([entry["LicenseFile"]] if entry.get("LicenseFile") else [])
    files = [posixpath.normpath(str(base / f)) for f in named]
    if not files:
        files = [f"LICENSES/{i}.txt" for i in licence_ids(entry.get("LicenseId"))
                 if f"LICENSES/{i}.txt" in reader.paths()]
    if hasattr(reader, "read_more"):
        reader.read_more(files + ([posixpath.normpath(str(base / entry["CopyrightFile"]))]
                                  if entry.get("CopyrightFile") else []))
    copyright_ = entry.get("Copyright") or ""
    if isinstance(copyright_, list):
        copyright_ = "\n".join(copyright_)
    if not copyright_ and entry.get("CopyrightFile"):
        copyright_ = _texts(reader, [posixpath.normpath(str(base / entry["CopyrightFile"]))])[0][1]
    name = entry.get("Name") or entry.get("Id")
    lines = ["", "=" * 100, f"{name}" + (f", version {entry['Version']}" if entry.get("Version") else ""),
             f"Qt module: {entry.get('QDocModule')}; in the source: {reader.label}, {base}",
             f"Licence: {entry.get('License') or ''} ({entry.get('LicenseId') or ''})"]
    if entry.get("Homepage"):
        lines.append(f"Home page: {entry['Homepage']}")
    if copyright_.strip():
        lines += ["Copyright:", *("  " + c.rstrip() for c in copyright_.strip().splitlines())]
    for p, text in _texts(reader, files):
        lines += ["", f"--- {p}", text.rstrip()]
    if not files:
        lines.append("(the source has no licence file for this component; its licence is named above)")
    return lines


def qt_notices(readers, generated_from, versions=BUILT_FOR):
    """QT_THIRD_PARTY_NOTICES.txt from one reader per QT_NOTICE_REPOS repository (GitMirror or TarArchive)."""
    head = [f"Qt version: {versions['Qt']}", f"PySide6 version: {versions['PySide6']}",
            f"Qt-WebEngine version: {WEBENGINE_VERSION}", f"Generated from: {generated_from}",
            f"Generated: {datetime.date.today().isoformat()} by release_build/lgpl_sources.py",
            "", "QT THIRD-PARTY NOTICES",
            "Qt libraries and plugins contain code from third parties under their own licences. Listed: every "
            "component Qt attributes (qt_attribution.json) to a module MS Farm Bot ships ("
            + ", ".join(QT_DOC_MODULES) + "), library code only. Some apply only to other platforms. Chromium's "
            "components (inside Qt WebEngine) are in CHROMIUM_CREDITS.txt."]
    body, count = [], 0
    for reader in readers:
        for path, entry in qt_attributions(reader):
            body += qt_section(reader, path, entry)
            count += 1
    if not count:
        raise SourceError("no Qt attribution was found: the inputs are not the Qt sources")
    return "\n".join(head + [f"Components: {count}"] + body) + "\n"


# ------------------------------------------------------------------------------------------------- Chromium credits
FIELD = re.compile(r"^([A-Z][A-Za-z ]{0,30}):\s*(.*)$")
DIVIDER = re.compile(r"^-{5,}\s*DEPENDENCY DIVIDER\s*-{5,}\s*$", re.M)


def readme_entries(text):
    """[{field: [values]}] of a README.chromium: one per dependency (DEPENDENCY DIVIDER), the "Key: value" lines
    before "Description:"."""
    out = []
    for part in DIVIDER.split(text):
        fields = {}
        for line in part.splitlines():
            if line.startswith("Description:"):
                break
            m = FIELD.match(line)
            if m:
                fields.setdefault(m.group(1).strip(), []).append(m.group(2).strip())
        if fields:
            out.append(fields)
    return out


def chromium_components(archive):
    """[(name, licence, url, [licence file paths])] of the Qt WebEngine source's Chromium components: every
    README.chromium entry under CHROMIUM_ROOT not marked "Shipped: no" and outside test / example / doc folders (a
    superset of what Qt WebEngine links: no build-graph filter), Chromium's own LICENSE first."""
    comps = [("The Chromium Project", "BSD-3-Clause", "https://www.chromium.org", [CHROMIUM_ROOT + "LICENSE"])]
    for p in sorted(x for x in archive.paths() if x.startswith(CHROMIUM_ROOT) and x.endswith("/README.chromium")):
        if CHROMIUM_SKIP & set(PurePosixPath(p).parts):
            continue
        base = PurePosixPath(p).parent
        for f in readme_entries(archive.read(p) or ""):
            if any(v.lower().startswith("no") for v in f.get("Shipped", [])):
                continue
            files = [x.strip() for v in f.get("License File", []) for x in v.split(",") if x.strip()]
            if not files or any(x.upper() == "NOT_SHIPPED" for x in files):
                continue
            paths = [CHROMIUM_ROOT + x.lstrip("/") if x.startswith("/") else posixpath.normpath(str(base / x))
                     for x in files]
            comps.append(((f.get("Name") or [str(base)])[0], ", ".join(f.get("License", [])) or "(not stated)",
                          (f.get("URL") or [""])[0], paths))
    return comps


def chromium_version(archive):
    text = archive.read(CHROMIUM_ROOT + "chrome/VERSION") or ""
    f = dict(line.split("=", 1) for line in text.split() if "=" in line)
    return ".".join(f.get(k, "?") for k in ("MAJOR", "MINOR", "BUILD", "PATCH"))


def chromium_credits_from_source(archive, versions=BUILT_FOR):
    """CHROMIUM_CREDITS.txt, exact, from the Qt WebEngine source archive (TarArchive); refused unless its Chromium is
    the build's."""
    found = chromium_version(archive)
    if found != versions["Chromium"]:
        raise SourceError(f"{archive.label} holds Chromium {found}, the build ships {versions['Chromium']}")
    comps = chromium_components(archive)
    archive.read_more([p for c in comps for p in c[3]])
    if archive.read(CHROMIUM_ROOT + "LICENSE") is None:
        raise SourceError(f"{archive.label} has no Chromium LICENSE: it is not the Qt WebEngine source")
    body, absent = [], []
    for name, lic, url, paths in comps:
        body += ["", "=" * 100, name, f"Licence: {lic}"] + ([f"Home page: {url}"] if url else [])
        for p in paths:
            text, short = archive.read(p), p[len(CHROMIUM_ROOT):] if p.startswith(CHROMIUM_ROOT) else p
            if text is None:                                   # reported, never invented
                absent.append(short)
                body += ["", f"--- {short}: named by the README.chromium, NOT in the Qt WebEngine source"]
            else:
                body += ["", f"--- {short}", text.rstrip()]
    head = [f"PySide6-WebEngine version: {versions['PySide6-WebEngine']}", f"Chromium version: {found}",
            f"Qt-WebEngine version: {WEBENGINE_VERSION}",
            f"Generated from: README.chromium metadata and licence files of {archive.label} (src/3rdparty/chromium)",
            f"Generated: {datetime.date.today().isoformat()} by release_build/lgpl_sources.py", "",
            "CHROMIUM CREDITS: the third-party components of Chromium inside Qt WebEngine. Listed: every component of "
            "the Qt WebEngine source not marked 'Shipped: no' (a superset of what is linked).",
            f"Components: {len(comps)}",
            f"Licence files named but not in the source: {len(absent)} (marked in place; review them)"]
    return "\n".join(head + body) + "\n"


def _strip(fragment):
    """Text of an HTML fragment; the Qt WebEngine pages escape their texts twice."""
    return html.unescape(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def chromium_credits_from_docs(opener=_open, base=WEBENGINE_DOCS):
    """CHROMIUM_CREDITS.txt from the Qt WebEngine documentation's "Third-Party Licenses" (the closest listing the
    vendor publishes; NOT the exact credits of the shipped release, and its header says so)."""
    page = _text(base + "qtwebengine-licensing.html", opener)
    title = re.search(r"<title>[^<]*?Qt WebEngine ([0-9][0-9.a-z-]*)\s*</title>", page)
    if not title:
        raise SourceError("the Qt WebEngine licensing page does not name its release")
    release_ = title.group(1)
    rows = re.findall(r'<td class="tblName"[^>]*><p><a href="(qtwebengine-3rdparty-[^"]+\.html)">(.*?)</a></p></td>'
                      r'<td class="tblDescr"><p>(.*?)</p></td>', page, re.S)
    if not rows:
        raise SourceError("the Qt WebEngine licensing page lists no third-party component")
    chromium = chromium_of_tag("v" + release_, opener)
    same = release_ == WEBENGINE_VERSION and chromium == BUILT_FOR["Chromium"]
    listing = (f"The vendor documents the same release: Qt WebEngine {release_} (Chromium {chromium}). This listing "
               "comes from its documentation, not from the README.chromium files of the shipped source, so it can "
               "differ from them." if same else
               f"This is the closest listing the vendor publishes: Qt WebEngine {release_} (Chromium {chromium}).")
    refused = "this file names no PySide6-WebEngine version" + (
        "" if chromium == BUILT_FOR["Chromium"] else " and another Chromium version")
    body = []
    for href, name, lic in rows:
        detail = _text(base + href, opener)
        descr = detail.split('id="details"', 1)[-1].split("<!-- @@@", 1)[0]
        home = re.search(r'<a href="([^"]+)">Project Homepage</a>', descr)
        texts = [_strip(t) for t in re.findall(r"<pre[^>]*>(.*?)</pre>", descr, re.S)]
        body += ["", "=" * 100, _strip(name), f"Licence: {_strip(lic)}"]
        body += [f"Home page: {home.group(1)}"] if home else []
        body += [t.strip("\n") for t in texts] or ["(the documentation shows no licence text for this component)"]
    head = [f"Qt-WebEngine version: {release_}", f"Chromium version: {chromium}",
            f"Generated from: the Qt WebEngine {release_} documentation, Qt WebEngine Licensing, Third-Party Licenses "
            f"({base}qtwebengine-licensing.html and its {len(rows)} component pages), read "
            f"{datetime.date.today().isoformat()} by release_build/lgpl_sources.py",
            "", "NOT THE EXACT CREDITS OF THIS PROGRAM. MS Farm Bot ships Qt WebEngine from PySide6-WebEngine "
            f"{BUILT_FOR['PySide6-WebEngine']} (Chromium {BUILT_FOR['Chromium']}, the Qt WebEngine {WEBENGINE_VERSION} "
            f"source). {listing}",
            "The exact credits are generated from the source archive at packaging time (python -m "
            "release_build.lgpl_sources notices --from-sources <folder>); until then the licence check refuses a",
            f"distributable build: {refused}.",
            f"Components: {len(rows)}"]
    return "\n".join(head + body) + "\n"


def chromium_of_tag(tag, opener=_open):
    """The Chromium version of a Qt WebEngine git tag (its src/3rdparty submodule's chromium/chrome/VERSION)."""
    sub = json.loads(_text(f"{GITHUB_API}qtwebengine/contents/src/3rdparty?ref={tag}", opener))
    sha = sub.get("sha") if isinstance(sub, dict) else None
    if not sha:
        raise SourceError(f"qtwebengine {tag}: no src/3rdparty submodule")
    text = _text(f"{GITHUB_RAW}qtwebengine-chromium/{sha}/chromium/chrome/VERSION", opener)
    f = dict(line.split("=", 1) for line in text.split() if "=" in line)
    return ".".join(f.get(k, "?") for k in ("MAJOR", "MINOR", "BUILD", "PATCH"))


def write_notices(out_dir, qt_text, chromium_text):
    d = Path(out_dir) / "qt"
    d.mkdir(parents=True, exist_ok=True)
    for name, text in (("QT_THIRD_PARTY_NOTICES.txt", qt_text), ("CHROMIUM_CREDITS.txt", chromium_text)):
        with open(d / name, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return d


def notices_from_sources(folder):
    """(Qt notices, Chromium credits), exact, from the archives fetch() put in `folder` (verified again here)."""
    folder, readers = Path(folder), []
    for key in QT_NOTICE_REPOS:
        s = BY_KEY[key]
        if not (folder / s.archive).is_file() or file_digests(folder / s.archive)[0] != s.sha256:
            raise SourceError(f"{s.archive} is missing from {folder} or differs from the pin: run fetch first")
    for key in QT_NOTICE_REPOS[:-1]:
        readers.append(TarArchive(folder / BY_KEY[key].archive, _qt_wanted))
    webengine = TarArchive(folder / BY_KEY["qtwebengine"].archive,
                           lambda rel: _qt_wanted(rel) or rel.endswith("/README.chromium")
                           or rel == CHROMIUM_ROOT + "chrome/VERSION")
    readers.append(webengine)
    qt = qt_notices(readers, "the qt_attribution.json files of the source archives "
                    + ", ".join(BY_KEY[k].archive for k in QT_NOTICE_REPOS) + " (release_build/lgpl_sources.py SOURCES)")
    return qt, chromium_credits_from_source(webengine)


def notices_from_git(opener=_open):
    """(Qt notices, Chromium credits) from Qt's git mirror (exact tags) and the Qt WebEngine documentation."""
    readers = [GitMirror(k, BY_KEY[k].git_tag, opener) for k in QT_NOTICE_REPOS]
    qt = qt_notices(readers, "the qt_attribution.json files at the exact git tags on Qt's official mirror "
                    "(github.com/qt: " + ", ".join(r.label for r in readers) + ")")
    return qt, chromium_credits_from_docs(opener)


def main(argv=None, out=print):
    ap = argparse.ArgumentParser(prog="release_build.lgpl_sources", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="HEAD every source archive and compare the published checksums with the pins")
    f = sub.add_parser("fetch", help="download and verify every source archive into FOLDER (outside the checkout)")
    f.add_argument("folder")
    n = sub.add_parser("notices", help="generate qt/QT_THIRD_PARTY_NOTICES.txt and qt/CHROMIUM_CREDITS.txt")
    g = n.add_mutually_exclusive_group(required=True)
    g.add_argument("--from-sources", metavar="FOLDER", help="exact, from the archives fetch put in FOLDER")
    g.add_argument("--from-git", action="store_true", help="Qt's from the git tags, Chromium's from the documentation")
    n.add_argument("--out", help="output folder (default: FOLDER/notices; required with --from-git)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            problems = check(out=out)
            for p in problems:
                out("PROBLEM: " + p)
            return 1 if problems else 0
        if a.cmd == "fetch":
            out(f"sources verified in {fetch(a.folder, out=out)}")
            return 0
        if a.from_git and not a.out:
            ap.error("--out is required with --from-git")
        qt, chromium = notices_from_sources(a.from_sources) if a.from_sources else notices_from_git()
        out(f"notices written to {write_notices(a.out or Path(a.from_sources) / 'notices', qt, chromium)}")
        for line in chromium.splitlines()[:12]:
            if line.startswith("Licence files named"):
                out(line)
        return 0
    except (OSError, SourceError) as e:
        out(f"REFUSED: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
