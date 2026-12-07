# PyInstaller spec (F-01, R3): the customer build. Run ONLY through release_build/build.py, which checks the tools,
# the F-08 decision and the bundle afterwards, and passes the build inputs (MSBOT_BUILD_INPUTS, a JSON file).
#
# 1. The application: a ONE-FOLDER build, <dist>/MSFarmBot-app/
#        MSFarmBot.exe            msbot.install_layout.APP_EXE (windowed; also its own key-release guard)
#        _internal/               msbot.install_layout.BUNDLE_DIR = sys._MEIPASS = msbot.release.resource_root()
#    One folder, not one file: the LGPL Qt libraries stay separate, replaceable files (_internal/PySide6), the program
#    starts without unpacking to a temporary folder, and the installer still ships it all as ONE setup EXE.
#    Data files come ONLY from the bundle manifest (release_build/bundle_manifest.py); modules of tests, lab tools and
#    the build tooling are refused (check_modules). Qt WebEngine (the lab-only React preview) and Qt Multimedia (not
#    used) are excluded.
# 2. The launcher: a small ONE-FILE EXE, <dist>/MSFarmBot-launcher.exe, installed as <install root>/MSFarmBot.exe
#    (msbot.install_layout.LAUNCHER_EXE). It bundles the layout contract (msbot.install_layout, msbot.release), the
#    update core's start decision (msbot.update.startup with the msbot.update.* modules it imports, and
#    msbot.single_instance) and nothing else of msbot: all of it standard library only; every heavy library is
#    excluded (HEAVY).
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

inputs = json.loads(Path(os.environ["MSBOT_BUILD_INPUTS"]).read_text(encoding="utf-8"))
external = {release.RB8_CATALOG: inputs["rb8_catalog"]}

APP_NAME = L.APP_EXE[:-len(".exe")]
LAUNCHER_NAME = "MSFarmBot-launcher"
NOT_SHIPPED = ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
               "PySide6.QtWebChannel", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
               "qfluentwidgets.multimedia", "tkinter")
HEAVY = ("PySide6", "shiboken6", "cv2", "numpy", "PIL", "qfluentwidgets", "qframelesswindow")

a = Analysis(                                              # noqa: F821
    [str(REPO / "release_build" / "msbot_entry.py")],
    pathex=[str(REPO)],
    datas=BM.pyinstaller_datas(external=external),
    hiddenimports=["msbot.farm.release_guard", "msbot.farm.input"],     # the guard's key-up primitive (lazy import)
    excludes=list(BM.EXCLUDED_MODULES + NOT_SHIPPED),
    noarchive=False,
)
refused = BM.check_modules([entry[0] for entry in a.pure])
if refused:
    raise SystemExit("REFUSED by the bundle manifest: " + "; ".join(refused))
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
lpyz = PYZ(la.pure)                                        # noqa: F821
launcher = EXE(                                            # noqa: F821
    lpyz, la.scripts, la.binaries, la.datas, [],
    name=LAUNCHER_NAME,
    console=False,
    disable_windowed_traceback=True,
    upx=False,
)
