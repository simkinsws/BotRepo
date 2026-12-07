"""Build the customer installer (F-01, R3): a PyInstaller one-folder build wrapped by ONE Inno Setup setup EXE.
Developer tool, run from the checkout with the build environment's Python:

    .venv-ui\\Scripts\\python.exe -m release_build.build --check           report only: tools, F-08, manifest, sizes
    .venv-ui\\Scripts\\python.exe -m release_build.build                   an internal NOT-FOR-DISTRIBUTION installer
    .venv-ui\\Scripts\\python.exe -m release_build.build --distributable   only once the user recorded F-08 and
                                                                         the map data decision

It never downloads or installs anything. It stops with a clear message, and builds nothing, when:
  - PyInstaller (6.10 or later, in this Python) or Inno Setup 6 (ISCC.exe) is missing                  exit 2
  - --distributable while F-08 (release_build/decisions.py F08_UI_LIBRARY_DECISION) is unrecorded      exit 3
  - --distributable while the map data decision (decisions.py MAP_DATA_DISTRIBUTION_DECISION) is open  exit 3
  - the bundle manifest cannot be resolved (for example the R-B8 catalog folder is missing)           exit 4
  - --distributable and the licence notices are incomplete                                           exit 5
  - PyInstaller fails                                                                               exit 6
  - the built bundle fails verify_bundle (missing or changed files, the native DLL's pin, excluded
    material such as user data, recordings, tests or lab tools, a stale geometry catalog)            exit 7
  - Inno Setup fails                                                                                exit 8
Every installer is UNSIGNED (code signing: final build, M9)."""
import argparse
import importlib.metadata as md
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from msbot import install_layout as L
from msbot import release
from msbot.version import VERSION
from release_build import bundle_manifest as BM
from release_build import decisions
from release_build import licenses as LIC

HERE = Path(__file__).resolve().parent
SPEC, ISS = HERE / "msbot.spec", HERE / "installer.iss"
NOTICES = "THIRD_PARTY_NOTICES.txt"
APP_FOLDER, LAUNCHER = "MSFarmBot-app", "MSFarmBot-launcher.exe"
MIN_PYINSTALLER = (6, 10)          # the launcher relies on PYINSTALLER_RESET_ENVIRONMENT (honoured from 6.10)
F08_REFUSAL = ("REFUSED: a DISTRIBUTABLE installer needs the user's F-08 decision (the UI library licence: "
               "PySide6-Fluent-Widgets is GPLv3 or a commercial licence). It is unrecorded: "
               "release_build/decisions.py F08_UI_LIBRARY_DECISION is None. Nothing was built.")
NOT_FOR_DISTRIBUTION = ("NOT FOR DISTRIBUTION: F-08 (the UI library licence) is unrecorded, so this build is an "
                        "internal test build and its installer is named ...-NOT-FOR-DISTRIBUTION.")
MAP_DATA_REFUSAL = ("REFUSED: a DISTRIBUTABLE installer needs the user's map data distribution decision (the geometry "
                    "catalog's third-party map files and their WZ-derived enrichment: rights UNKNOWN). It is "
                    "unrecorded: release_build/decisions.py MAP_DATA_DISTRIBUTION_DECISION is None. Nothing was built.")
MAP_DATA_NOT_FOR_DISTRIBUTION = ("NOT FOR DISTRIBUTION: the map data distribution decision is unrecorded, so this "
                                 "build is an internal test build.")


def default_rb8_catalog():
    """The build input for the R-B8 catalog: the development folder (rb8.diagnostics.DEV_CATALOG)."""
    from rb8.diagnostics import DEV_CATALOG
    return DEV_CATALOG


def find_iscc(env=None):
    env = os.environ if env is None else env
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"),
                 str(Path(env["LOCALAPPDATA"]) / "Programs") if env.get("LOCALAPPDATA") else None):
        if base and (Path(base) / "Inno Setup 6" / "ISCC.exe").is_file():
            return Path(base) / "Inno Setup 6" / "ISCC.exe"
    return None


def pyinstaller_version():
    """(major, minor) of PyInstaller in this Python, or None when it is not installed."""
    if importlib.util.find_spec("PyInstaller") is None:
        return None
    try:
        parts = md.version("pyinstaller").split(".")
        return int(parts[0]), int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    except (md.PackageNotFoundError, ValueError):
        return (0, 0)


def tool_problems(iscc=None):
    """[message] for every missing tool (empty = ready). Nothing is downloaded or installed."""
    out = []
    if sys.platform != "win32" or sys.maxsize <= 2 ** 32:
        out.append("the build needs 64-bit Python on Windows (the customer build is Windows x64)")
    v = pyinstaller_version()
    if v is None:
        out.append("PyInstaller is not installed in this Python. Installing it needs the user's approval; "
                   "nothing was downloaded.")
    elif v < MIN_PYINSTALLER:
        out.append(f"PyInstaller {v[0]}.{v[1]} is too old: 6.10 or later is needed (the launcher resets the frozen environment).")
    if iscc is None:
        out.append("Inno Setup 6 (ISCC.exe) was not found. Installing it needs the user's approval; "
                   "nothing was downloaded.")
    return out


def report_sizes(sizes, out=print):
    out("E-11 bundle manifest, measured on the sources the build would bundle:")
    for dest, (n, b) in sizes.items():
        out(f"  {dest:<30} {n:>6} files {b:>12,} bytes ({b / 2 ** 20:7.2f} MiB)")


def main(argv=None, out=print, run=subprocess.run):
    ap = argparse.ArgumentParser(prog="release_build.build", description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="report only; build nothing")
    ap.add_argument("--distributable", action="store_true",
                    help="refused while F-08 or the map data decision is unrecorded")
    ap.add_argument("--rb8-catalog", default=None, help="the R-B8 catalog folder (default: the development folder)")
    ap.add_argument("--out", default=str(HERE / "out"), help="work and output folder")
    a = ap.parse_args(argv)

    out(f"MS Farm Bot {VERSION}: release build ({'check only' if a.check else 'build'})")
    f08 = decisions.f08_recorded()
    out(f"F-08 UI library licence decision: {'recorded' if f08 else 'UNRECORDED'}")
    maps = decisions.map_data_recorded()
    out(f"Map data distribution decision: {'recorded' if maps else 'UNRECORDED'}")
    if a.distributable and not f08:
        out(F08_REFUSAL); return 3
    if a.distributable and not maps:
        out(MAP_DATA_REFUSAL); return 3
    if not f08:
        out(NOT_FOR_DISTRIBUTION)
    if not maps:
        out(MAP_DATA_NOT_FOR_DISTRIBUTION)

    iscc = find_iscc()
    missing = tool_problems(iscc)
    for m in missing:
        out("MISSING: " + m)
    if not missing:
        out(f"tools: PyInstaller {'.'.join(map(str, pyinstaller_version()))}, Inno Setup at {iscc}")

    rb8 = Path(a.rb8_catalog) if a.rb8_catalog else default_rb8_catalog()
    external = {release.RB8_CATALOG: rb8}
    try:
        sizes = BM.measure(external=external)
    except BM.ManifestError as e:
        out(f"REFUSED: the bundle manifest cannot be resolved: {e}. Nothing was built."); return 4
    report_sizes(sizes, out)
    if a.check:
        out("check only: nothing was built." + (" Missing tools must be installed first (the user's approval)."
                                                if missing else " Ready to build."))
        return 2 if missing else 0
    if missing:
        out("Nothing was built."); return 2

    work = Path(a.out).resolve()
    dist, build_dir = work / "dist", work / "work"
    for d in (dist, build_dir):
        d.mkdir(parents=True, exist_ok=True)
    notices, rep = LIC.generate(VERSION, f08, extra_files=LIC.default_extra_files())
    lic_problems = LIC.distributable_problems(rep)
    if lic_problems and a.distributable:
        out("REFUSED: licence notices incomplete: " + "; ".join(lic_problems)); return 5
    for p in lic_problems:
        out("WARNING (licence notices): " + p)
    inputs = build_dir / "build_inputs.json"
    inputs.write_text(json.dumps({"rb8_catalog": str(rb8), "version": VERSION}), encoding="utf-8")
    env = dict(os.environ, MSBOT_BUILD_INPUTS=str(inputs))
    r = run([sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm", "--clean",
             "--distpath", str(dist), "--workpath", str(build_dir)], cwd=str(release.SOURCE_ROOT), env=env)
    if r.returncode != 0:
        out(f"REFUSED: PyInstaller failed (exit {r.returncode}). No installer was made."); return 6
    app = dist / APP_FOLDER
    problems = BM.verify_bundle(app / L.BUNDLE_DIR, external=external)
    if not (app / L.APP_EXE).is_file():
        problems.append(f"{L.APP_EXE} is missing from {app}")
    if not (dist / LAUNCHER).is_file():
        problems.append(f"{LAUNCHER} is missing from {dist}")
    if problems:
        out("REFUSED: the built bundle failed verification. No installer was made.")
        for p in problems:
            out("  " + p)
        return 7
    (app / NOTICES).write_text(notices, encoding="utf-8")
    defines = [f"/DAppVersion={VERSION}", f"/DAppDir={app}", f"/DLauncherExe={dist / LAUNCHER}",
               f"/DOutputDir={work / 'installer'}"] + (["/DDistributable=1"] if a.distributable else [])
    r = run([str(iscc), *defines, str(ISS)], cwd=str(HERE))
    if r.returncode != 0:
        out(f"REFUSED: Inno Setup failed (exit {r.returncode})."); return 8
    label = "" if a.distributable else "-NOT-FOR-DISTRIBUTION"
    out(f"installer: {work / 'installer' / f'MSFarmBot-Setup-{VERSION}{label}.exe'} (UNSIGNED: code signing is M9)")
    if not f08:
        out(NOT_FOR_DISTRIBUTION)
    if not maps:
        out(MAP_DATA_NOT_FOR_DISTRIBUTION)
    if f08 and maps and not a.distributable:
        out("NOT FOR DISTRIBUTION: an internal build (--distributable was not given).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
