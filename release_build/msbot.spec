# PyInstaller spec (F-01, R3): the customer build. Run ONLY through release_build/build.py, which checks the tools,
# the F-08 decision and the bundle afterwards, and passes the build inputs (MSBOT_BUILD_INPUTS, a JSON file).
#
# 1. The application: a ONE-FOLDER build, <dist>/MSFarmBot-app/
#        MSFarmBot.exe            msbot.install_layout.APP_EXE (windowed; also its own key-release guard)
#        _internal/               msbot.install_layout.BUNDLE_DIR = sys._MEIPASS = msbot.release.resource_root()
#    One folder, not one file: the LGPL Qt libraries stay separate, replaceable files (_internal/PySide6), the program
#    starts without unpacking to a temporary folder, and the installer still ships it all as ONE setup EXE.
#    Data files come ONLY from the bundle manifest (release_build/bundle_manifest.py); modules of tests, lab tools and
#    the build tooling are refused (check_modules).
#    The interface is the React shell (msbot.ui.shell.host, V1 React UI 2026-12-07): Qt WebEngine ships (its Python
#    bindings are imported lazily, so they are named as hidden imports). QFluentWidgets and msbot.ui.modern (the
#    developer interface) never ship: excluded here and refused by check_modules (BM.BANNED_MODULES); nor do the
#    classic-only launchers and the classic Monster Wizard dialog (BM.CLASSIC_ONLY_MODULES; React is the only
#    customer interface, the hidden classic controller stays as its backend).
#    Licensing (V1_LICENSING_STATUS.md): the Qt bindings the application never imports are excluded (BM.QT_EXCLUDED_MODULES,
#    so their hooks do not collect the QML tree); the collected binaries and data are then filtered (BM.keep:
#    GPL-only Qt modules, the QML tree, Qt Multimedia, Qt PDF, Qt's OpenSSL TLS backend, OpenCV's FFmpeg, debug
#    resources, software OpenGL, Pillow's FreeType, pywin32; and Windows' own Universal C Runtime / API set files,
#    BM.OS_FILES, wherever PATH let PyInstaller find them), modules the program never imports are excluded
#    (BM.UNUSED_MODULES), and a binary from outside this Python / venv / checkout refuses the build
#    (BM.foreign_binaries: the first internal build copied Git for Windows' OpenSSL from PATH). What was kept and
#    dropped (with the reason), with its source, and the archive's module names are written to collected.json beside
#    the build inputs; build.py checks them again after the build (its own bans and licenses.bundle_problems).
#    PySide6 and shiboken6 Python modules are collected as plain files outside the PYZ archive (LGPL: replaceable).
# 2. The launcher: a small ONE-FILE EXE, <dist>/MSFarmBot-launcher.exe, installed as <install root>/MSFarmBot.exe
#    (msbot.install_layout.LAUNCHER_EXE). It bundles the layout contract (msbot.install_layout, msbot.release), the
#    update core's start decision (msbot.update.startup with the msbot.update.* modules it imports, and
#    msbot.single_instance) and nothing else of msbot: all of it standard library only; every heavy library is
#    excluded (HEAVY). Its binaries (this Python's runtime) go through the same keep() and foreign-binary refusal,
#    recorded in collected.json as launcher_binaries / launcher_dropped.
# No UPX (it alters the binaries, including the hash-pinned native DLL's neighbours, and upsets virus scanners). No code
# signing here: final build only (M9).
import json
import os
import sys
from pathlib import Path

REPO = Path(SPECPATH).resolve().parent                     # noqa: F821  (SPECPATH is defined by PyInstaller)
sys.path.insert(0, str(REPO))

from msbot import install_layout as L                      # noqa: E402
from msbot import release                                  # noqa: E402
from release_build import bundle_manifest as BM            # noqa: E402

INPUTS = Path(os.environ["MSBOT_BUILD_INPUTS"])
RECORD = INPUTS.parent / "collected.json"                  # licenses.bundle_problems, build.post_build_problems
inputs = json.loads(INPUTS.read_text(encoding="utf-8"))
external = {release.RB8_CATALOG: inputs["rb8_catalog"], release.WEB_UI: inputs["web_ui"]}

APP_NAME = L.APP_EXE[:-len(".exe")]
LAUNCHER_NAME = "MSFarmBot-launcher"
NOT_SHIPPED = BM.BANNED_MODULES + BM.QT_EXCLUDED_MODULES + BM.UNUSED_MODULES + BM.CLASSIC_ONLY_MODULES + ("tkinter",)
HEAVY = ("PySide6", "shiboken6", "cv2", "numpy", "PIL", "qfluentwidgets", "qframelesswindow")
WEB_ENGINE = ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets")    # imported lazily by msbot.ui.shell.host
# the React shell's extension modules (msbot.ui.shell.host.EXTENSIONS), loaded by name at start: listed here so the
# analysis sees them (their own imports follow statically); a module that is not in the tree is only a build warning
EXTENSION_MODULES = ("msbot.ui.calibration_commands", "msbot.account.commands", "msbot.ui.update_commands",
                     "msbot.ui.dashboard_commands", "msbot.ui.onboarding_commands", "msbot.ui.keys_commands",
                     "msbot.ui.combat_commands", "msbot.ui.patrol_area_commands")

a = Analysis(                                              # noqa: F821
    [str(REPO / "release_build" / "msbot_entry.py")],
    pathex=[str(REPO)],
    datas=BM.pyinstaller_datas(external=external),
    hiddenimports=["msbot.farm.release_guard", "msbot.farm.input", *WEB_ENGINE,    # the guard's key-up primitive
                   *EXTENSION_MODULES],
    excludes=list(BM.EXCLUDED_MODULES + NOT_SHIPPED),
    module_collection_mode={"PySide6": "py", "shiboken6": "py"},        # LGPL: plain files, not inside the PYZ
    noarchive=False,
)
refused = BM.check_modules([entry[0] for entry in a.pure])
if refused:
    raise SystemExit("REFUSED by the bundle manifest: " + "; ".join(refused))
a.binaries, dropped_bin = BM.keep(a.binaries)              # before the foreign check: BM.OS_FILES too
a.datas, dropped_dat = BM.keep(a.datas)
foreign = BM.foreign_binaries(a.binaries)
record = {"roots": list(BM.build_roots()),
          "binaries": [list(e[:3]) for e in a.binaries], "datas": [list(e[:3]) for e in a.datas],
          "dropped": [[*e[:3], BM.banned_reason(e[0])] for e in dropped_bin + dropped_dat],
          "modules": sorted(entry[0] for entry in a.pure)}
RECORD.write_text(json.dumps(record, indent=1), encoding="utf-8")
if foreign:
    raise SystemExit("REFUSED: binaries from outside this Python / venv / checkout: "
                     + "; ".join(f"{d} <- {s}" for d, s in foreign))
pyz = PYZ(a.pure)                                          # noqa: F821
exe = EXE(                                                 # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,                                 # one folder: binaries go into COLLECT
    name=APP_NAME,
    console=False,
    disable_windowed_traceback=True,   # hides the traceback text only: PyInstaller still shows a modal message on an
                                       # unhandled exception, which keeps the process alive (R3 MINOR-1, still OPEN)
    upx=False,
    contents_directory=L.BUNDLE_DIR,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MSFarmBot-app", upx=False)       # noqa: F821

la = Analysis(                                             # noqa: F821
    [str(REPO / "release_build" / "launcher.py")],
    pathex=[str(REPO)],
    excludes=list(BM.EXCLUDED_MODULES + NOT_SHIPPED + HEAVY),
    noarchive=False,
)
refused = BM.check_modules([entry[0] for entry in la.pure])
if refused:
    raise SystemExit("REFUSED by the bundle manifest (launcher): " + "; ".join(refused))
la.binaries, dropped_launcher = BM.keep(la.binaries)      # the same rules for the launcher's Python runtime
foreign = BM.foreign_binaries(la.binaries)
record["launcher_binaries"] = [list(e[:3]) for e in la.binaries]
record["launcher_dropped"] = [[*e[:3], BM.banned_reason(e[0])] for e in dropped_launcher]
RECORD.write_text(json.dumps(record, indent=1), encoding="utf-8")
if foreign:
    raise SystemExit("REFUSED: launcher binaries from outside this Python / venv / checkout: "
                     + "; ".join(f"{d} <- {s}" for d, s in foreign))
lpyz = PYZ(la.pure)                                        # noqa: F821
launcher = EXE(                                            # noqa: F821
    lpyz, la.scripts, la.binaries, la.datas, [],
    name=LAUNCHER_NAME,
    console=False,
    disable_windowed_traceback=True,
    upx=False,
)
