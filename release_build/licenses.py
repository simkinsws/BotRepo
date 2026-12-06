"""Third-party licence notices of a build, generated from the installed packages' metadata (importlib.metadata).

Which packages: the distributions that provide the runtime code's third-party imports (RUNTIME_IMPORTS, matched to
distributions with importlib.metadata.packages_distributions()), plus their Requires-Dist closure for Windows
(requirements with any other marker, such as an extra or another platform, are left out). Then the Python runtime
itself (its LICENSE.txt), the build tool whose bootloader ships in the EXE (PyInstaller, when installed), and the
bundled Lucide icons' licence. Over-inclusion is harmless; a missing notice is not.

Per package: name, version, the declared licence (License-Expression, License or the classifiers), the home page and
the full text of every licence file the package's metadata lists (LICENSE*, LICENCE*, COPYING*, NOTICE*, and anything
in a dist-info `licenses` folder).

REQUIRED_TEXTS: Qt (PySide6) is LGPL-3.0 here, which also needs the GPL-3.0 text; both must appear in the notices. A
distributable build refuses notices with a missing required text or without PyInstaller's own notice."""
import datetime
import importlib.metadata as md
import re
import sys
from pathlib import Path

from msbot import release

# Third-party import roots of the runtime code (msbot/**, rb8/*.py) and of what they load (the frameless window's
# pywin32). tests/test_release_licenses.py checks this list against the code.
RUNTIME_IMPORTS = ("cv2", "numpy", "PIL", "PySide6", "shiboken6", "qfluentwidgets", "qframelesswindow", "darkdetect",
                   "win32api")
BUILD_TOOLS = ("pyinstaller",)
GPL_UI_LIBRARY = "pyside6-fluent-widgets"                          # F-08 (release_build/decisions.py)
REQUIRED_TEXTS = {"LGPL-3.0": "GNU LESSER GENERAL PUBLIC LICENSE", "GPL-3.0": "GNU GENERAL PUBLIC LICENSE"}
LICENCE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$|\.dist-info/licenses/", re.I)
WINDOWS_MARKER = re.compile(r"""^\s*(platform_system\s*==\s*["']Windows["']|sys_platform\s*==\s*["']win32["'])\s*$""")
NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
MAX_FILE_CHARS = 400_000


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


def generate(version, f08_recorded, distributions=None, build_tools=BUILD_TOOLS, extra_files=None):
    """(notice text, report). report: {"packages": [(name, version, licence)], "missing_texts": [...],
    "build_tools_missing": [...], "gpl_ui_library": bool}."""
    dists = runtime_distributions() if distributions is None else distributions
    tools, tools_missing = {}, []
    for t in build_tools:
        try:
            tools[norm(t)] = md.distribution(t)
        except md.PackageNotFoundError:
            tools_missing.append(t)
    rows = [(d.metadata["Name"], d.version, declared_licence(d)) for d in list(dists.values()) + list(tools.values())]
    gpl = GPL_UI_LIBRARY in dists
    head = [f"THIRD-PARTY NOTICES - MS Farm Bot {version}",
            f"Generated {datetime.date.today().isoformat()} from the installed packages' metadata "
            "(release_build/licenses.py). The program itself is not covered by these notices.", ""]
    if gpl:
        head += ["F-08, OPEN USER DECISION" if not f08_recorded else "F-08 (recorded decision)",
                 "  PySide6-Fluent-Widgets (qfluentwidgets) is GPLv3 for non-commercial use; its author sells a "
                 "commercial licence.",
                 "  " + ("UNRECORDED: this build is NOT FOR DISTRIBUTION." if not f08_recorded else
                         "See release_build/decisions.py for the decision."), ""]
    head += ["Qt (PySide6) is used under the LGPL-3.0: its libraries are separate, replaceable files in the program's "
             "folder (_internal\\PySide6). The LGPL-3.0 and GPL-3.0 texts are below.", "",
             "== Packages", *(f"  {n} {v}: {lic}" for n, v, lic in rows)]
    tools_head = [f"  {t}: NOT INSTALLED - its notice is added by the build that uses it" for t in tools_missing]
    body = []
    for d in list(dists.values()) + list(tools.values()):
        body += ["", "=" * 100, f"{d.metadata['Name']} {d.version}", f"Licence: {declared_licence(d)}"]
        if _homepage(d):
            body.append(f"Home page: {_homepage(d)}")
        files = licence_files(d)
        if not files:
            body.append("(the package's metadata lists no licence file)")
        for p, text in files:
            body += ["", f"--- {p}", text.rstrip()]
    py = Path(sys.base_prefix) / "LICENSE.txt"
    body += ["", "=" * 100, f"Python {sys.version.split()[0]} (the runtime inside the program)"]
    body.append(py.read_text(encoding="utf-8", errors="replace").rstrip() if py.is_file()
                else "(LICENSE.txt of this Python was not found)")
    for title, path in (extra_files or {}).items():
        body += ["", "=" * 100, title, Path(path).read_text(encoding="utf-8", errors="replace").rstrip()]
    text = "\n".join(head + tools_head + body) + "\n"
    missing = [k for k, first in REQUIRED_TEXTS.items() if first not in text]
    report = {"packages": rows, "missing_texts": missing, "build_tools_missing": tools_missing,
              "gpl_ui_library": gpl, "python_licence": py.is_file()}
    return text, report


def default_extra_files(src_root=None):
    """Licence files of bundled assets (not Python packages): the Lucide icons (ISC)."""
    root = Path(src_root or release.SOURCE_ROOT)
    return {"Lucide icons (msbot/assets/icons/lucide)": root / "msbot/assets/icons/lucide/LICENSE"}


def distributable_problems(report):
    """Why these notices are not good enough for a distributable build ([] = good)."""
    out = [f"the {k} text is missing from the notices" for k in report["missing_texts"]]
    out += [f"{t} is not installed, so its notice is missing" for t in report["build_tools_missing"]]
    if not report["python_licence"]:
        out.append("the Python runtime's LICENSE.txt was not found")
    return out
