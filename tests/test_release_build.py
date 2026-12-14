"""F-01 build definitions (release_build/: msbot.spec, installer.iss, build.py, msbot_entry.py, launcher.py; R3,
2026-12-06) - OFFLINE. PyInstaller and Inno Setup are NOT installed and are never run: the spec is executed with
recording stand-ins for PyInstaller's classes, the installer script is read as text, and the build script runs with
its tool runner replaced. Nothing is downloaded, installed or started."""
import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from msbot import install_layout as L
from msbot import release, single_instance
from msbot.farm import release_guard as RG
from msbot.update import startup as US
from msbot.update.manifest import parse_version
from msbot.version import VERSION
from release_build import build as B
from release_build import bundle_manifest as BM
from release_build import decisions, launcher
from release_build import licenses as LIC
from tests.test_release_bundle import fake_rb8_catalog, fake_web_build

GAP = "PySide6/Example.dll needs the notices of example, which are missing"   # an injected bundle licence gap

HERE = release.SOURCE_ROOT / "release_build"
LICENSING_GATES = ("LGPL_SOURCE_DECISION", "END_USER_TERMS_DECISION", "GAME_ASSET_DISTRIBUTION_DECISION")


class _Tmp(unittest.TestCase):
    def setUp(self):
        from msbot.smart_patrol import app_config     # the release state: no TEST_BUILD (0.1.6 settings A5; a test-build
        p = mock.patch.object(app_config, "TEST_BUILD", None, create=True)   # commit sets it - TestTestBuild patches
        p.start(); self.addCleanup(p.stop)                                   # its own value)
        # INV-80's APP_EXPLORE_UNSEEN_APPROVED keeps its committed value: True in the 0.1.6 release (owner D-a), and no
        # longer a test-build mark (TestTestBuild.test_exploration_alone_never_marks_a_test_build)
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.rb8 = fake_rb8_catalog(self.t / "rb8src")
        self.web = fake_web_build(self.t / "websrc")


# ------------------------------------------------------------------------------------------ the PyInstaller spec
class Recorder:
    """Stands in for PyInstaller's Analysis / PYZ / EXE / COLLECT: records the arguments."""
    calls = []

    def __init__(self, kind, *args, **kw):
        self.kind, self.args, self.kw = kind, args, kw
        self.pure, self.scripts = list(Recorder.pure), ["script"]
        launcher = kind == "Analysis" and str(args[0][0]).endswith("launcher.py")
        own = Recorder.launcher_binaries if launcher and Recorder.launcher_binaries is not None else Recorder.binaries
        self.binaries, self.datas = list(own), list(kw.get("datas", [])) + list(Recorder.extra_datas)
        Recorder.calls.append(self)

    pure = [("msbot.modern_app", "x", "PYMODULE"), ("cv2", "x", "PYMODULE")]
    SITE = Path(sys.prefix) / "Lib" / "site-packages"
    binaries = [("PySide6/Qt6WebEngineCore.dll", str(SITE / "PySide6/Qt6WebEngineCore.dll"), "BINARY"),
                ("PySide6/Qt6Quick.dll", str(SITE / "PySide6/Qt6Quick.dll"), "BINARY"),            # WebEngine links it
                ("PySide6/Qt6Quick3D.dll", str(SITE / "PySide6/Qt6Quick3D.dll"), "BINARY"),        # GPL-only: dropped
                ("cv2/opencv_videoio_ffmpeg4110_64.dll", str(SITE / "cv2/opencv_videoio_ffmpeg4110_64.dll"), "BINARY")]
    extra_datas = [("PySide6/qml/QtQuick/qmldir", str(SITE / "PySide6/qml/QtQuick/qmldir"), "DATA")]
    launcher_binaries = None                       # the launcher's Analysis; None: the same as `binaries`


class TestSpec(_Tmp):
    def run_spec(self, pure=None, binaries=None):
        inputs = self.t / "inputs.json"
        inputs.write_text(json.dumps({"rb8_catalog": str(self.rb8), "web_ui": str(self.web)}), encoding="utf-8")
        Recorder.calls = []
        g = {"SPECPATH": str(HERE), "__name__": "__spec__"}
        for k in ("Analysis", "PYZ", "EXE", "COLLECT"):
            g[k] = (lambda kind: lambda *a, **kw: Recorder(kind, *a, **kw))(k)
        code = compile((HERE / "msbot.spec").read_text(encoding="utf-8"), str(HERE / "msbot.spec"), "exec")
        with mock.patch.dict(os.environ, {"MSBOT_BUILD_INPUTS": str(inputs)}), \
                mock.patch.object(Recorder, "pure", pure if pure is not None else Recorder.pure), \
                mock.patch.object(Recorder, "binaries", binaries if binaries is not None else Recorder.binaries), \
                mock.patch.object(sys, "path", list(sys.path)):
            exec(code, g)
        return Recorder.calls

    def test_one_folder_application_and_one_file_launcher(self):
        calls = self.run_spec()
        kinds = [c.kind for c in calls]
        self.assertEqual(kinds, ["Analysis", "PYZ", "EXE", "COLLECT", "Analysis", "PYZ", "EXE"])
        app_a, _, app_exe, coll, la, _, lexe = calls
        self.assertEqual(app_a.args[0], [str(HERE / "msbot_entry.py")])
        self.assertEqual(sorted(app_a.kw["datas"]), sorted(BM.pyinstaller_datas(
            external={release.RB8_CATALOG: self.rb8, release.WEB_UI: self.web})))       # the React build ships
        self.assertTrue(set(BM.EXCLUDED_MODULES) <= set(app_a.kw["excludes"]))
        for group in (BM.BANNED_MODULES, BM.QT_EXCLUDED_MODULES, BM.UNUSED_MODULES,    # licensing (V1 React UI)
                      BM.CLASSIC_ONLY_MODULES):                                      # React is the only customer UI
            self.assertTrue(set(group) <= set(app_a.kw["excludes"]), group)
        self.assertIn("msbot.ui.modern", app_a.kw["excludes"]); self.assertIn("qfluentwidgets", app_a.kw["excludes"])
        for qt in ("PySide6.QtMultimedia", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf"):
            self.assertIn(qt, app_a.kw["excludes"])
        for qt in ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel"):
            self.assertNotIn(qt, app_a.kw["excludes"])                  # the React shell's Qt WebEngine ships
        self.assertIn("msbot.farm.release_guard", app_a.kw["hiddenimports"])
        from msbot.ui.shell import host                                  # the shell loads its extensions by name
        for mod, _ in host.EXTENSIONS:
            self.assertIn(mod, app_a.kw["hiddenimports"])
        for qt in ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"):          # imported lazily by the shell
            self.assertIn(qt, app_a.kw["hiddenimports"])
        self.assertEqual(app_a.kw["module_collection_mode"], {"PySide6": "py", "shiboken6": "py"})   # LGPL: plain files
        self.assertEqual([e[0] for e in app_a.binaries], ["PySide6/Qt6WebEngineCore.dll", "PySide6/Qt6Quick.dll"])
        self.assertNotIn("PySide6/qml/QtQuick/qmldir", [e[0] for e in app_a.datas])
        rec = json.loads((self.t / "collected.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(e[0] for e in rec["dropped"]), ["PySide6/Qt6Quick3D.dll", "PySide6/qml/QtQuick/qmldir",
                                                                "cv2/opencv_videoio_ffmpeg4110_64.dll"])
        self.assertEqual(rec["modules"], ["cv2", "msbot.modern_app"])          # for licenses.bundle_problems
        self.assertEqual(BM.collected_problems(rec), [])
        self.assertEqual((app_exe.kw["name"] + ".exe", app_exe.kw["exclude_binaries"], app_exe.kw["console"],
                          app_exe.kw["upx"], app_exe.kw["contents_directory"]), (L.APP_EXE, True, False, False, "_internal"))
        self.assertIs(coll.args[0], app_exe); self.assertEqual(coll.kw["name"], B.APP_FOLDER); self.assertFalse(coll.kw["upx"])
        self.assertEqual(la.args[0], [str(HERE / "launcher.py")])
        for heavy in ("PySide6", "cv2", "numpy", "qfluentwidgets"):
            self.assertIn(heavy, la.kw["excludes"])
        self.assertNotIn("exclude_binaries", lexe.kw)                       # one file: binaries inside the EXE
        self.assertEqual((lexe.kw["name"] + ".exe", lexe.kw["console"], lexe.kw["upx"]), (B.LAUNCHER, False, False))
        # review MINOR-1: a windowed traceback dialog would keep a crashed host (held keys) or a dead guard alive
        self.assertIs(app_exe.kw["disable_windowed_traceback"], True)
        self.assertIs(lexe.kw["disable_windowed_traceback"], True)

    def test_build_tool_minimum_and_no_setup_log(self):
        self.assertGreaterEqual(B.MIN_PYINSTALLER, (6, 10))                 # PYINSTALLER_RESET_ENVIRONMENT (launcher)
        iss = (HERE / "installer.iss").read_text(encoding="utf-8")
        self.assertIn("SetupLogging=no", iss)                               # no log with profile paths left in %TEMP%

    def test_the_spec_refuses_tests_and_lab_tools(self):
        for bad in ("tests.test_x", "tools.lab_batch", "rb8.tests.test_frozen", "qfluentwidgets", "msbot.ui.modern.window"):
            with self.assertRaises(SystemExit) as e:
                self.run_spec(pure=[("msbot.release", "x", "PYMODULE"), (bad, "x", "PYMODULE")])
            self.assertIn(bad, str(e.exception.code))

    def test_the_spec_refuses_a_binary_from_outside_this_python(self):
        """The first internal build copied Git for Windows' OpenSSL from PATH (V1_LICENSING_STATUS.md)."""
        stray = str(self.t / "Git" / "mingw64" / "bin" / "zlib1.dll")
        with self.assertRaises(SystemExit) as e:
            self.run_spec(binaries=Recorder.binaries + [("zlib1.dll", stray, "BINARY")])
        self.assertIn("outside this Python", str(e.exception.code)); self.assertIn(stray, str(e.exception.code))
        rec = json.loads((self.t / "collected.json").read_text(encoding="utf-8"))   # recorded before the refusal
        self.assertIn(["zlib1.dll", stray, "BINARY"], rec["binaries"])

    def test_windows_own_c_runtime_found_on_path_is_dropped_not_refused(self):
        """The first 2026-12-07 build was refused: PyInstaller took Windows' Universal C Runtime from the Windows
        Performance Toolkit folder on the developer's PATH. A Windows 10+ component (BM.OS_FILES): the application and
        the launcher drop it, with the reason in the record, and the build goes on as without that folder on PATH."""
        wpt = self.t / "Windows Kits" / "10" / "Windows Performance Toolkit"
        ucrt = [(n, str(wpt / n), "BINARY") for n in ("api-ms-win-crt-runtime-l1-1-0.dll", "ucrtbase.dll",
                                                     "api-ms-win-core-synch-l1-2-0.dll")]
        without = self.run_spec()
        calls = self.run_spec(binaries=Recorder.binaries + ucrt)
        kept = ["PySide6/Qt6WebEngineCore.dll", "PySide6/Qt6Quick.dll"]
        for i in (0, 4):                                                # the application's and the launcher's Analysis
            self.assertEqual(calls[i].binaries, without[i].binaries)
            self.assertEqual([e[0] for e in calls[i].binaries], kept)
        self.assertIs(calls[6].args[2], calls[4].binaries)               # the one-file launcher gets the kept list
        rec = json.loads((self.t / "collected.json").read_text(encoding="utf-8"))
        self.assertEqual([e[0] for e in rec["launcher_binaries"]], kept)
        for key in ("dropped", "launcher_dropped"):
            reasons = {e[0]: e[3] for e in rec[key]}
            self.assertEqual({n: reasons.get(n) for n, _, _ in ucrt}, {n: BM.OS_COMPONENT for n, _, _ in ucrt}, key)
            self.assertIn("Quick 3D", reasons["PySide6/Qt6Quick3D.dll"])             # every drop says why
        self.assertEqual(BM.collected_problems(rec), [])

    def test_the_launcher_refuses_a_binary_from_outside_this_python(self):
        stray = str(self.t / "Git" / "mingw64" / "bin" / "zlib1.dll")
        with mock.patch.object(Recorder, "launcher_binaries", Recorder.binaries + [("zlib1.dll", stray, "BINARY")]):
            with self.assertRaises(SystemExit) as e:
                self.run_spec()
        self.assertIn("launcher binaries from outside this Python", str(e.exception.code))
        self.assertIn(stray, str(e.exception.code))
        self.assertEqual([c.kind for c in Recorder.calls], ["Analysis", "PYZ", "EXE", "COLLECT", "Analysis"])  # no EXE
        rec = json.loads((self.t / "collected.json").read_text(encoding="utf-8"))   # recorded before the refusal
        self.assertIn(["zlib1.dll", stray, "BINARY"], rec["launcher_binaries"])
        self.assertTrue(BM.collected_problems(rec)[0].startswith("binary from outside this Python / venv / checkout: "
                                                                 "zlib1.dll"))


# ------------------------------------------------------------------------------------------ the installer script
def iss_sections(text):
    out, cur = {}, None
    for line in text.splitlines():
        s = line.strip()
        if re.fullmatch(r"\[[A-Za-z]+\]", s):
            cur = s[1:-1]; out[cur] = []
        elif cur and s and not s.startswith(";"):
            out[cur].append(s)
    return out


class TestInstallerScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (HERE / "installer.iss").read_text(encoding="utf-8")
        cls.sec = iss_sections(cls.text)
        cls.setup = dict(line.split("=", 1) for line in cls.sec["Setup"])
        cls.defines = dict(re.findall(r'^#define (\w+) "([^"]*)"', cls.text, re.M))

    def expand(self, s, version="1.2.3"):
        s = s.replace("{#AppVersion}", version)
        for k, v in self.defines.items():
            s = s.replace("{#%s}" % k, v)
        return s

    def test_per_user_without_administrator_rights_at_the_contract_path(self):
        self.assertEqual(self.setup["PrivilegesRequired"], "lowest")
        self.assertEqual(self.expand(self.setup["DefaultDirName"]), r"{userpf}\%s" % release.APP_DIR_NAME)
        self.assertEqual(self.setup["DisableDirPage"], "auto")     # a first install may choose (protected, below)
        self.assertEqual(L.install_root({"LOCALAPPDATA": r"C:\U\L"}), Path(r"C:\U\L") / L.PROGRAMS / release.APP_DIR_NAME)
        self.assertEqual(self.setup["ArchitecturesInstallIn64BitMode"], "x64compatible")
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", self.setup)
        for admin in ("{pf}", "{commonpf}", "{autopf}", "{commonappdata}", "{localappdata}", "{userappdata}",
                      "{sys}", "{win}", "HKLM", "SignTool"):
            self.assertNotIn(admin, self.text, admin)        # nothing outside {app}, no machine-wide write, no signing

    def test_a_chosen_folder_is_protected(self):
        """User, 2026-12-07: the folder page with protection. The script's Pascal code cannot run here, so this pins
        its parts; the compile check and the review cover the rest."""
        code = self.text.split("[Code]", 1)[1]
        # checked on the folder page AND right before installing (silent installs, /DIR, a previous installation)
        self.assertRegex(code, r"if CurPageID = wpSelectDir then\s+begin\s+Problem := DirProblem\(WizardDirValue\);")
        self.assertIn("Result := False;", code.split("function NextButtonClick", 1)[1])
        self.assertRegex(code, r"function PrepareToInstall\(var NeedsRestart: Boolean\): String;\s+begin\s+"
                               r"Result := DirProblem\(ExpandConstant\('\{app\}'\)\);")
        # the per-user data folder by the app's own rule (release.user_folder: LOCALAPPDATA + APP_DIR_NAME)
        self.assertIn("DataDirName = '%s';" % release.APP_DIR_NAME, code)
        self.assertIn("GetEnv('LOCALAPPDATA')", code)
        # an existing installation = the launcher and the versions folder of the layout contract, or the folder Setup
        # recorded for this AppId with one of our files (an interrupted reinstall stays repairable; review MAJOR-1)
        inst = code.split("function IsInstallation", 1)[1].split("end;", 1)[0]
        self.assertIn("FileExists(D + '{#AppExe}') and DirExists(D + '{#VersionsDir}')", inst)
        self.assertIn("NormDir(Dir) = NormDir(WizardForm.PrevAppDir)", inst)
        # an unlistable folder counts as NOT empty (fail closed; review MINOR-1); case folding beyond ASCII (MINOR-2)
        empty = code.split("function DirIsEmpty", 1)[1].split("finally", 1)[0]
        self.assertRegex(empty, r"begin\s+Result := False;\s+if not FindFirst\(.*\) then\s+Exit;")
        self.assertIn("AnsiLowercase(ExpandFileName(", code)
        # a source checkout = a folder holding the marker file, which this checkout has
        marker = re.search(r"CheckoutMarker = '([^']+)';", code).group(1)
        self.assertTrue((release.SOURCE_ROOT / marker.replace("\\", "/")).is_file(), marker)
        # the three refusals, in this order: overlap with the data folder, a checkout, a foreign non-empty folder
        body = code.split("function DirProblem", 1)[1]
        order = [body.index(s) for s in ("(Pos(B, A) = 1) or (Pos(A, B) = 1)", "InCheckout(Dir)",
                                         "(not DirIsEmpty(Dir)) and (not IsInstallation(Dir))")]
        self.assertEqual(order, sorted(order))
        # read-only: the folder checks write, move or delete nothing
        checks = code.split("(* The folder page", 1)[1]
        for w in ("DeleteFile", "DelTree", "RemoveDir", "RenameFile", "MoveFileExW(", "SaveStringToFile", "CreateDir",
                  "ForceDirectories", "FileCopy", "Exec("):
            self.assertNotIn(w, checks, w)

    def test_the_application_cannot_be_running_while_setup_changes_it(self):
        self.assertEqual(self.setup["AppMutex"], single_instance.NAME)

    def test_the_shown_name_is_the_brand_and_the_identifiers_are_unchanged(self):
        """Owner, 2026-12-14: VORQETIX is the DISPLAY name (wizard, Add/Remove Programs, folder-page messages, and the
        Start-menu / desktop shortcuts: no existing installation is migrated). The AppId, the default folder, the EXE
        and the setup file name keep the former names, so an upgrade and Auto Update find the existing installation."""
        from msbot.branding import PRODUCT_NAME
        self.assertEqual(self.defines["AppDisplayName"], PRODUCT_NAME)
        for key in ("AppName", "UninstallDisplayName"):
            self.assertEqual(self.expand(self.setup[key]), PRODUCT_NAME, key)
        self.assertEqual(self.expand(self.setup["AppVerName"]), PRODUCT_NAME + " 1.2.3{#Label}")
        self.assertEqual(self.setup["AppId"], "{{6E1B7C2A-3F4D-4B8E-9A51-2C7D0E5F8B13}")
        self.assertEqual(self.defines["AppName"], release.APP_DIR_NAME)
        self.assertEqual(self.expand(self.setup["DefaultDirName"]), r"{userpf}\MS Farm Bot")
        self.assertEqual(self.expand(self.setup["DefaultGroupName"]), "MS Farm Bot")
        self.assertEqual([i.split(";", 1)[0] for i in map(self.expand, self.sec["Icons"])],
                         [r'Name: "{autoprograms}\VORQETIX"', r'Name: "{autodesktop}\VORQETIX"'])
        self.assertEqual((self.defines["AppExe"], self.setup["SetupMutex"]), ("MSFarmBot.exe", "MSFarmBotSetup"))
        self.assertEqual(self.setup["OutputBaseFilename"], "MSFarmBot-Setup-{#AppVersion}{#Label}")
        self.assertIn(f'Description: "Start {PRODUCT_NAME}"', self.expand(self.sec["Run"][0]))
        shown = self.text.split("function DirProblem", 1)[1].split("function NextButtonClick", 1)[0]
        self.assertNotIn("MS Farm Bot", shown)                                 # the messages the user reads
        self.assertEqual(shown.count("{#AppDisplayName}"), 2)                  # the two folder-page messages

    def test_versions_side_by_side_the_launcher_and_the_record(self):
        files = [self.expand(f) for f in self.sec["Files"]]
        self.assertIn(r'DestDir: "{app}\%s\1.2.3"' % L.VERSIONS_DIR, files[0])
        self.assertIn("recursesubdirs", files[0])
        self.assertIn(f'DestDir: "{{app}}"; DestName: "{L.LAUNCHER_EXE}"', files[1])
        self.assertEqual(self.defines["AppExe"], L.LAUNCHER_EXE)
        self.assertEqual((self.defines["VersionsDir"], self.defines["StateFile"], self.defines["StateFormat"]),
                         (L.VERSIONS_DIR, L.STATE_FILE, L.STATE_FORMAT))
        icons = [self.expand(i) for i in self.sec["Icons"]]
        self.assertTrue(icons and all(r'Filename: "{app}\%s"' % L.LAUNCHER_EXE in i for i in icons))

    def test_the_record_it_writes_is_the_contract_format(self):
        m = re.search(r"Json := '(.*?)'", self.text)
        state = L.parse_state(self.expand(m.group(1), "1.2.3").encode("utf-8"))
        self.assertEqual(state, L.InstallState("1.2.3"))
        self.assertIn("MoveFileExW", self.text)                             # replaced in one step, as write_state does
        self.assertIn("MOVEFILE_REPLACE_EXISTING", self.text)

    def test_it_never_touches_user_data(self):
        for sec in ("InstallDelete", "UninstallDelete", "Files", "Dirs"):
            for line in self.sec.get(sec, []):
                names = re.findall(r'(?<![A-Za-z])(?:Name|DestDir): "([^"]*)"', line)
                self.assertTrue(names and all(self.expand(n).startswith("{app}") for n in names), line)
        data = release.user_folder({"LOCALAPPDATA": r"C:\U\L"})
        self.assertTrue(L.separate(L.install_root({"LOCALAPPDATA": r"C:\U\L"}), data))

    def test_without_the_distributable_define_the_installer_is_labelled(self):
        self.assertIn('#ifdef Distributable', self.text)
        self.assertIn('#define Label "-NOT-FOR-DISTRIBUTION"', self.text)
        self.assertEqual(self.setup["OutputBaseFilename"], "MSFarmBot-Setup-{#AppVersion}{#Label}")
        for d in ("AppVersion", "AppDir", "LauncherExe", "OutputDir"):
            self.assertIn(f"#ifndef {d}", self.text)


# ------------------------------------------------------------------------------------------ the build script
# The Qt WebEngine runtime of a bundle (bundle-relative) and the Python parts of PySide6 / shiboken6 as plain files.
QT_RUNTIME = tuple(("PySide6/resources/" if not n.lower().endswith(BM.BINARY_SUFFIXES) else "PySide6/") + n
                   for n in BM.WEB_ENGINE_RUNTIME) + ("PySide6/__init__.py", "shiboken6/__init__.py")
ALL_NOTICES = sorted({k for _, keys in LIC.BINARY_NOTICES for k in keys})


class FakeRun:
    """Stands in for subprocess.run: 'npm run build' writes a React build into web_out; 'PyInstaller' stages a bundle
    from the manifest plus the Qt WebEngine runtime, and writes the spec's record (collected.json, `collected`
    overrides it; None: not written); 'ISCC' writes nothing."""

    def __init__(self, external, extra=None, pyinstaller_rc=0, npm_rc=0, collected=(), web_out=None):
        self.calls, self.external, self.extra, self.rc = [], external, extra or {}, pyinstaller_rc
        self.npm_rc, self.collected, self.web_out = npm_rc, collected, web_out

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[1:] == ["run", "build"]:
            if self.npm_rc == 0 and self.web_out is not None:
                fake_web_build(self.web_out)
            return mock.Mock(returncode=self.npm_rc)
        if cmd[1:3] == ["-m", "PyInstaller"] and self.rc == 0:
            dist = Path(cmd[cmd.index("--distpath") + 1])
            app = dist / B.APP_FOLDER
            BM.stage(app / L.BUNDLE_DIR, external=self.external)
            for rel in QT_RUNTIME:
                (app / L.BUNDLE_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
                (app / L.BUNDLE_DIR / rel).write_bytes(b"MZ")
            (app / L.APP_EXE).write_bytes(b"MZ"); (dist / B.LAUNCHER).write_bytes(b"MZ")
            for rel, data in self.extra.items():
                (app / L.BUNDLE_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
                (app / L.BUNDLE_DIR / rel).write_bytes(data)
            record = {"roots": [str(release.SOURCE_ROOT)], "binaries": [], "datas": [], "dropped": [],
                      "modules": ["msbot.modern_app"]} if self.collected == () else self.collected
            if record is not None:
                (Path(cmd[cmd.index("--workpath") + 1]) / B.COLLECTED).write_text(json.dumps(record), encoding="utf-8")
        return mock.Mock(returncode=self.rc if cmd[1:3] == ["-m", "PyInstaller"] else 0)


def pyinstaller_calls(run):
    """The PyInstaller runs a FakeRun recorded (a refusal before the build makes none)."""
    return [c for c in run.calls if c[0][1:3] == ["-m", "PyInstaller"]]


def npm_calls(run):
    return [c for c in run.calls if c[0][1:] == ["run", "build"]]


def iscc_calls(run):
    return [c for c in run.calls if str(c[0][0]).endswith("ISCC.exe")]


class TestBuildScript(_Tmp):
    def setUp(self):
        super().setUp()
        self.webui, self.web_out = self.t / "webui", self.t / "web_out"          # the build's own React folders
        (self.webui / "node_modules").mkdir(parents=True); (self.webui / "package.json").write_text("{}", "utf-8")

    def fake_run(self, **kw):
        return FakeRun({release.RB8_CATALOG: self.rb8, release.WEB_UI: self.web_out}, web_out=self.web_out, **kw)

    def build(self, argv, tools=True, f08=None, run=None, notices_ok=None, maps=None, licensing=None, npm=True):
        """licensing: the value of the licence decision gates (LGPL source, end-user terms, game assets), or a dict
        {gate: value}. npm: Node.js found (the React build's tool)."""
        lines = []
        run = run or self.fake_run()
        patches = [mock.patch.object(B, "find_iscc", return_value=Path(r"C:\Inno\ISCC.exe") if tools else None),
                   mock.patch.object(B, "pyinstaller_version", return_value=(6, 11) if tools else None),
                   mock.patch.object(B, "find_npm", return_value=Path(r"C:\node\npm.cmd") if npm else None),
                   mock.patch.object(B, "WEBUI", self.webui), mock.patch.object(B, "WEB_OUT", self.web_out),
                   mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", f08),
                   mock.patch.object(decisions, "MAP_DATA_DISTRIBUTION_DECISION", maps)]
        values = licensing if isinstance(licensing, dict) else dict.fromkeys(LICENSING_GATES, licensing)
        patches += [mock.patch.object(decisions, name, values.get(name)) for name in LICENSING_GATES]
        if notices_ok is not None:
            rep = {"packages": [], "missing_texts": [], "build_tools_missing": [] if notices_ok else ["pyinstaller"],
                   "gpl_ui_library": False, "python_licence": True, "python_notices": [], "qt_notices": [],
                   "drafts": [], "missing_extra": [], "forbidden": [], "have": ALL_NOTICES if notices_ok else []}
            patches.append(mock.patch.object(LIC, "generate", return_value=("notices\n", rep)))
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            rc = B.main(argv + ["--rb8-catalog", str(self.rb8), "--out", str(self.t / "out")], out=lines.append,
                        run=run)
        return rc, "\n".join(lines), run

    def test_missing_tools_stop_with_a_clear_message_and_nothing_is_built(self):
        rc, text, run = self.build([], tools=False)
        self.assertEqual(rc, 2)
        self.assertIn("MISSING: PyInstaller is not installed in this Python", text)
        self.assertIn("MISSING: Inno Setup 6 (ISCC.exe) was not found", text)
        self.assertIn("nothing was downloaded", text); self.assertIn("Nothing was built.", text)
        self.assertEqual(run.calls, []); self.assertFalse((self.t / "out").exists())

    def test_check_reports_without_building(self):
        rc, text, run = self.build(["--check"], tools=False)
        self.assertEqual(rc, 2); self.assertIn("E-11 bundle manifest", text); self.assertIn("check only", text)
        for e in BM.ENTRIES:
            self.assertIn(e.dest, text)
        self.assertEqual(run.calls, [])
        rc, text, _ = self.build(["--check"], tools=True)
        self.assertEqual(rc, 0); self.assertIn("Ready to build.", text)

    def test_a_distributable_build_is_refused_while_f08_is_unrecorded(self):
        for tools in (False, True):
            rc, text, run = self.build(["--distributable"], tools=tools, f08=None)
            self.assertEqual(rc, 3); self.assertIn(B.F08_REFUSAL, text)
            self.assertIn("F08_UI_LIBRARY_DECISION is None", text)
            self.assertEqual(run.calls, [])

    def test_a_distributable_build_is_refused_while_the_map_data_decision_is_open(self):
        """map coverage: the geometry catalog ships third-party map files and WZ-derived sidecars (rights UNKNOWN)."""
        for tools in (False, True):
            rc, text, run = self.build(["--distributable"], tools=tools, f08="decided, 2026-12-10, ref", maps=None,
                                       notices_ok=True)
            self.assertEqual(rc, 3); self.assertIn(B.MAP_DATA_REFUSAL, text)
            self.assertIn("MAP_DATA_DISTRIBUTION_DECISION is None", text); self.assertNotIn(B.F08_REFUSAL, text)
            self.assertEqual(run.calls, [])
        for v in ("", "  ", 0, True):                      # (None means "the file's value": recorded below)
            self.assertFalse(decisions.map_data_recorded(v), v)
        with mock.patch.object(decisions, "MAP_DATA_DISTRIBUTION_DECISION", None):
            self.assertFalse(decisions.map_data_recorded())
        self.assertTrue(decisions.map_data_recorded("rights established, 2026-12-10, ref"))
        self.assertTrue(decisions.map_data_recorded())        # owner, 2026-12-10: recorded for release preparation

    def test_an_internal_build_is_still_made_while_the_map_data_decision_is_open(self):
        rc, text, run = self.build([], f08="decided, 2026-12-10, ref", maps=None)
        self.assertEqual(rc, 0, text); self.assertIn(B.MAP_DATA_NOT_FOR_DISTRIBUTION, text)
        self.assertNotIn("/DDistributable=1", run.calls[-1][0])

    def test_an_internal_build_is_labelled_not_for_distribution(self):
        with mock.patch.object(LIC, "bundle_problems", return_value=[GAP]):  # INV-50: the real notices are exact now
            rc, text, run = self.build([])
        self.assertEqual(rc, 0, text)
        self.assertIn(B.NOT_FOR_DISTRIBUTION, text); self.assertIn("UNSIGNED", text)
        npm, pyi, iscc = run.calls                                         # the React build first
        self.assertEqual((npm[0], npm[1]["cwd"]), ([str(Path(r"C:\node\npm.cmd")), "run", "build"], str(self.webui)))
        self.assertEqual(pyi[0][1:4], ["-m", "PyInstaller", str(B.SPEC)])
        inputs = json.loads(Path(pyi[1]["env"]["MSBOT_BUILD_INPUTS"]).read_text(encoding="utf-8"))
        self.assertEqual(inputs, {"rb8_catalog": str(self.rb8), "web_ui": str(self.web_out), "version": VERSION})
        self.assertIn(f"WARNING (licence check of the bundle): {GAP}", text)   # internal: a gap only warns
        app = self.t / "out" / "dist" / B.APP_FOLDER / L.BUNDLE_DIR
        self.assertTrue((app / "msbot/ui/web/index.html").is_file())
        self.assertTrue((app / LIC.REACT_NOTICES).is_file())
        self.assertIn(f"/DAppVersion={VERSION}", iscc[0]); self.assertNotIn("/DDistributable=1", iscc[0])
        self.assertEqual(iscc[0][-1], str(B.ISS))
        self.assertTrue((self.t / "out" / "dist" / B.APP_FOLDER / B.NOTICES).is_file())
        self.assertIn("NOT FOR DISTRIBUTION", (self.t / "out" / "dist" / B.APP_FOLDER / B.NOTICES).read_text("utf-8"))
        self.assertTrue((self.t / "out" / "dist" / B.APP_FOLDER / LIC.LICENCES_FOLDER).is_dir())   # the texts too
        self.assertEqual(LIC.app_folder_problems(self.t / "out" / "dist" / B.APP_FOLDER), [])
        self.assertFalse((self.t / "out" / "dist" / B.APP_FOLDER / LIC.DISTRIBUTABLE_RECORD).exists())

    def test_only_a_distributable_build_that_passed_every_gate_carries_the_distributable_record(self):
        """INV-46 (2026-12-10): release_build/package_update.py packages only a build with this record. A refused
        --distributable build never writes it, and an internal build removes one left in its app folder."""
        decided = "decided, 2026-12-10, ref"
        record = self.t / "out" / "dist" / B.APP_FOLDER / LIC.DISTRIBUTABLE_RECORD
        run = self.fake_run(extra={"PySide6/Qt6Unknown.dll": b"MZ"})        # the bundle licence check fails
        rc, text, _ = self.build(["--distributable"], f08=decided, notices_ok=True, maps=decided, licensing=decided,
                                 run=run)
        self.assertEqual(rc, 5, text); self.assertFalse(record.exists())
        record.write_text(LIC.distributable_record(VERSION), encoding="utf-8")   # an earlier distributable build's
        run = self.fake_run(extra={"PySide6/Qt6Unknown.dll": b"MZ"})        # (the fake PyInstaller keeps the folder)
        rc, text, _ = self.build(["--distributable"], f08=decided, notices_ok=True, maps=decided, licensing=decided,
                                 run=run)
        self.assertEqual(rc, 5, text); self.assertFalse(record.exists())   # removed before PyInstaller runs
        record.write_text(LIC.distributable_record(VERSION), encoding="utf-8")   # again, before a failing PyInstaller
        rc, text, _ = self.build(["--distributable"], f08=decided, notices_ok=True, maps=decided, licensing=decided,
                                 run=self.fake_run(pyinstaller_rc=1))
        self.assertEqual(rc, 6, text); self.assertFalse(record.exists())   # a failed PyInstaller keeps no record
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(LIC.distributable_record(VERSION), encoding="utf-8")   # left over from an earlier build
        rc, text, _ = self.build([], f08=decided, notices_ok=True, maps=decided, licensing=decided)
        self.assertEqual(rc, 0, text); self.assertFalse(record.exists())   # internal: never carried over
        self.assertTrue(LIC.app_folder_distribution_problems(record.parent, VERSION))

    def test_the_build_folder_must_carry_its_licence_texts(self):
        """An update package packs only the build folder: without its licenses folder no installer is made."""
        with mock.patch.object(LIC, "copy_licences"):
            rc, text, run = self.build([])
        self.assertEqual(rc, 7, text); self.assertIn("REFUSED: the built bundle failed verification", text)
        self.assertIn(f"{LIC.LICENCES_FOLDER}/", text); self.assertEqual(iscc_calls(run), [])

    def test_a_distributable_build_needs_the_decision_and_complete_notices(self):
        rc, text, run = self.build(["--distributable"], f08="decided, 2026-12-10, ref", notices_ok=False,
                                   maps="decided, 2026-12-10, ref", licensing="decided, 2026-12-10, ref")
        self.assertEqual(rc, 5); self.assertEqual(pyinstaller_calls(run), [])
        rc, text, run = self.build(["--distributable"], f08="decided, 2026-12-10, ref", notices_ok=True,
                                   maps="decided, 2026-12-10, ref", licensing="decided, 2026-12-10, ref")
        self.assertEqual(rc, 0, text)
        self.assertIn("/DDistributable=1", run.calls[-1][0]); self.assertNotIn("NOT FOR DISTRIBUTION", text)
        record = self.t / "out" / "dist" / B.APP_FOLDER / LIC.DISTRIBUTABLE_RECORD     # INV-46: the update packager's
        self.assertEqual(record.read_bytes(), LIC.distributable_record(VERSION).encode("utf-8"))  # proof (LF only)

    def test_a_distributable_build_is_refused_while_a_licence_decision_is_open(self):
        """V1_LICENSING_STATUS.md section 7: the LGPL source delivery, the end-user terms and the game-derived images
        are the user's; each refuses before PyInstaller runs (licenses.distributable_problems, exit 5)."""
        for name in LICENSING_GATES:
            values = {n: None if n == name else "decided, 2026-12-10, ref" for n in LICENSING_GATES}
            rc, text, run = self.build(["--distributable"], f08="decided, 2026-12-10, ref", notices_ok=True,
                                       maps="decided, 2026-12-10, ref", licensing=values)
            self.assertEqual(rc, 5, name); self.assertEqual(pyinstaller_calls(run), [], name)
            self.assertIn(f"release_build/decisions.py {name} is None", text)
        rc, text, run = self.build([], f08="decided, 2026-12-10, ref", maps="decided, 2026-12-10, ref",
                                   notices_ok=True, licensing=None)          # an internal build is still made
        self.assertEqual(rc, 0, text); self.assertNotIn("/DDistributable=1", run.calls[-1][0])

    def test_with_the_decisions_of_2026_12_07_only_a_distributable_build_is_refused(self):
        """User, 2026-12-07: F-08 and the LGPL route recorded, the end-user terms open, game images and map data
        owner-managed (not verified) with their gates closed. Only --distributable checks the gates: an internal build
        is made, a distributable one is refused before anything runs and names the owner-managed gates."""
        recorded = dict(f08=decisions.F08_UI_LIBRARY_DECISION, maps=None,
                        licensing={"LGPL_SOURCE_DECISION": decisions.LGPL_SOURCE_DECISION,
                                   "END_USER_TERMS_DECISION": None, "GAME_ASSET_DISTRIBUTION_DECISION": None})
        self.assertTrue(decisions.f08_recorded())
        rc, text, run = self.build([], **recorded)
        self.assertEqual(rc, 0, text); self.assertNotIn("/DDistributable=1", iscc_calls(run)[-1][0])
        self.assertNotIn(B.NOT_FOR_DISTRIBUTION, text); self.assertIn(B.MAP_DATA_NOT_FOR_DISTRIBUTION, text)
        rc, text, run = self.build(["--distributable"], **recorded)
        self.assertEqual(rc, 3); self.assertIn(B.MAP_DATA_REFUSAL, text); self.assertEqual(run.calls, [])
        self.assertEqual(text.count(decisions.OWNER_MANAGED_LABEL), 2)      # map data, game images
        rc, text, run = self.build(["--distributable"], notices_ok=True,
                                   **{**recorded, "maps": "rights established, 2026-12-20, ref"})
        self.assertEqual(rc, 5); self.assertEqual(pyinstaller_calls(run), [])
        for name in ("END_USER_TERMS_DECISION", "GAME_ASSET_DISTRIBUTION_DECISION"):
            self.assertIn(f"release_build/decisions.py {name} is None", text)
        self.assertNotIn("F08_UI_LIBRARY_DECISION is None", text); self.assertNotIn("LGPL_SOURCE_DECISION is None", text)

    def test_with_the_decisions_as_recorded_a_distributable_build_is_made(self):
        """Owner, 2026-12-10 / 2026-12-11: every gate recorded (map data and game images by the owner's publication
        decision, O-7 / O-8, the rights NOT verified), so --distributable passes the gates and the licence check and builds the installer."""
        self.assertEqual(decisions.open_gates(), [])
        real = dict(f08=decisions.F08_UI_LIBRARY_DECISION, maps=decisions.MAP_DATA_DISTRIBUTION_DECISION,
                    licensing={n: getattr(decisions, n) for n in LICENSING_GATES})
        rc, text, run = self.build(["--distributable"], notices_ok=True, **real)
        self.assertEqual(rc, 0, text)
        self.assertIn("/DDistributable=1", run.calls[-1][0]); self.assertNotIn("NOT FOR DISTRIBUTION", text)

    def test_a_bundle_that_fails_verification_makes_no_installer(self):
        for extra in ({"tests/test_x.py": b"x"}, {"data_lab/config.json": b"{}"}, {"poc_out/v.mp4": b"x"},
                      {BM.NATIVE_DLL: b"not the tested binary"}):
            run = self.fake_run(extra=extra)
            rc, text, _ = self.build([], run=run)
            self.assertEqual(rc, 7, extra); self.assertIn("No installer was made", text)
            self.assertEqual(len(pyinstaller_calls(run)), 1); self.assertEqual(iscc_calls(run), [])   # ISCC never ran
            shutil.rmtree(self.t / "out")

    def test_the_post_build_licence_bans_refuse_every_build(self):
        """V1 licensing: banned files, a binary from outside this Python / venv / checkout, a missing record and an
        incomplete Qt WebEngine runtime refuse an internal build too (exit 7), before any installer."""
        outside = {"roots": [str(release.SOURCE_ROOT)], "dropped": [], "datas": [], "modules": [],
                   "binaries": [["libssl-3.dll", r"C:\Program Files\Git\mingw64\bin\libssl-3.dll", "BINARY"]]}
        cases = [(dict(extra={"PySide6/qml/QtQuick3D/qmldir": b"x"}), "the QML tree"),
                 (dict(extra={"qfluentwidgets/__init__.pyc": b"x"}), "QFluentWidgets"),
                 (dict(extra={"cv2/opencv_videoio_ffmpeg4110_64.dll": b"MZ"}), "FFmpeg"),
                 (dict(extra={"PySide6/opengl32sw.dll": b"MZ"}), "software OpenGL"),
                 (dict(collected=outside), "outside this Python / venv / checkout: libssl-3.dll"),
                 (dict(collected=None), "did not record where its binaries came from")]
        for kw, word in cases:
            run = self.fake_run(**kw)
            rc, text, _ = self.build([], run=run)
            self.assertEqual(rc, 7, word); self.assertIn(word, text); self.assertEqual(iscc_calls(run), [], word)
            shutil.rmtree(self.t / "out")
        with mock.patch.object(BM, "WEB_ENGINE_RUNTIME", BM.WEB_ENGINE_RUNTIME + ("Qt6Missing.dll",)):
            rc, text, run = self.build([])
        self.assertEqual(rc, 7); self.assertIn("Qt WebEngine runtime file missing (the interface could not start): "
                                               "Qt6Missing.dll", text)

    def test_the_bundle_licence_check_refuses_only_a_distributable_build(self):
        decided = "decided, 2026-12-10, ref"
        run = self.fake_run(extra={"PySide6/Qt6Unknown.dll": b"MZ"})             # a binary no reviewed notice covers
        rc, text, _ = self.build(["--distributable"], f08=decided, notices_ok=True, maps=decided, licensing=decided,
                                 run=run)
        self.assertEqual(rc, 5, text); self.assertIn("failed the licence check", text)
        self.assertIn("no notice covers PySide6/Qt6Unknown.dll", text); self.assertEqual(iscc_calls(run), [])
        shutil.rmtree(self.t / "out")
        run = self.fake_run(extra={"PySide6/Qt6Unknown.dll": b"MZ"})
        rc, text, _ = self.build([], run=run)                                 # internal: a warning, the installer is made
        self.assertEqual(rc, 0, text); self.assertEqual(len(iscc_calls(run)), 1)
        self.assertIn("WARNING (licence check of the bundle): no notice covers PySide6/Qt6Unknown.dll", text)

    def test_the_react_build_runs_first_and_refuses_on_failure(self):
        run = self.fake_run(npm_rc=1)
        rc, text, _ = self.build([], run=run)
        self.assertEqual(rc, 9); self.assertIn("the React build failed (npm exit 1)", text)
        self.assertEqual((len(npm_calls(run)), pyinstaller_calls(run)), (1, []))
        run = FakeRun({}, web_out=None)                                       # npm "succeeds" but writes nothing
        rc, text, _ = self.build([], run=run)
        self.assertEqual(rc, 9); self.assertIn("wrote no", text); self.assertEqual(pyinstaller_calls(run), [])

    def test_the_react_build_needs_npm_and_installed_web_dependencies_and_installs_nothing(self):
        rc, text, run = self.build([], npm=False)
        self.assertEqual(rc, 2); self.assertIn("MISSING: npm (Node.js) was not found", text)
        self.assertEqual(run.calls, [])
        shutil.rmtree(self.webui / "node_modules")
        rc, text, run = self.build([])
        self.assertEqual(rc, 2); self.assertIn("webui/node_modules is missing", text)
        self.assertIn("nothing was downloaded", text); self.assertEqual(run.calls, [])
        self.assertTrue(all("ci" not in c[0] and "install" not in c[0] for c in run.calls))
        self.assertEqual(B.web_problems(self.t / "nowhere", npm=Path("npm.cmd")),
                         [f"the React sources are missing ({self.t / 'nowhere' / 'package.json'})"])

    def test_a_check_before_the_react_build_reports_it_unmeasured(self):
        rc, text, run = self.build(["--check"])
        self.assertEqual(rc, 0, text); self.assertEqual(run.calls, [])         # --check never runs npm
        self.assertIn(f"{release.WEB_UI:<30} not built yet", text)
        fake_web_build(self.web_out)
        rc, text, _ = self.build(["--check"])
        self.assertNotIn("not built yet", text); self.assertIn(release.WEB_UI, text)

    def test_a_distributable_refusal_lists_the_open_decisions(self):
        rc, text, _ = self.build(["--distributable"], f08=None)
        self.assertEqual(rc, 3)
        self.assertIn("Open decisions: F08_UI_LIBRARY_DECISION (", text)
        for name in LICENSING_GATES:
            self.assertIn(name, text)

    def test_a_pyinstaller_failure_makes_no_installer(self):
        run = self.fake_run(pyinstaller_rc=1)
        rc, text, _ = self.build([], run=run)
        self.assertEqual(rc, 6); self.assertEqual(len(pyinstaller_calls(run)), 1); self.assertEqual(iscc_calls(run), [])

    def test_a_missing_r_b8_catalog_is_refused(self):
        lines = []
        with mock.patch.object(B, "find_iscc", return_value=None), mock.patch.object(B, "pyinstaller_version",
                                                                                      return_value=None):
            rc = B.main(["--check", "--rb8-catalog", str(self.t / "missing")], out=lines.append, run=None)
        self.assertEqual(rc, 4); self.assertIn("cannot be resolved", "\n".join(lines))

    def test_the_real_tool_check_downloads_nothing(self):
        """Without mocks: on this machine the tools are absent; the check only looks (no network, no install)."""
        with mock.patch("subprocess.run", side_effect=AssertionError("no process may run")), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("no download")):
            problems = B.tool_problems(B.find_iscc())
        self.assertIsInstance(problems, list)


# ------------------------------------------------------------------------------------------ --no-installer (portable)
class PortableRun(FakeRun):
    """FakeRun that also answers the read-only git questions of a --no-installer build: `head` for rev-parse, `status`
    for the first `git status --porcelain` and `status_after` (when given) for the later one."""
    HEAD = "0123456789abcdef0123456789abcdef01234567"

    def __init__(self, external, head=HEAD, status="", status_after=None, **kw):
        super().__init__(external, **kw)
        self.head, self.status, self.status_after = head, status, status_after

    def __call__(self, cmd, **kw):
        if cmd[0] != "git":
            return super().__call__(cmd, **kw)
        self.calls.append((cmd, kw))
        if cmd[1] == "rev-parse":
            return mock.Mock(returncode=0, stdout=self.head + "\n")
        later = len(git_calls(self, "status")) > 1 and self.status_after is not None
        return mock.Mock(returncode=0, stdout=self.status_after if later else self.status)


def git_calls(run, what=None):
    return [c for c in run.calls if c[0][0] == "git" and (what is None or c[0][1] == what)]


def record_lines(path):
    """The file lines of bundle_sha256.txt (not the '#' lines) as (path, size, sha256)."""
    return [tuple(ln.split("\t")) for ln in Path(path).read_text(encoding="utf-8").splitlines()
            if not ln.startswith("#")]


class TestPortableBuild(_Tmp):
    """--no-installer (owner, 2026-12-10: ONE frozen portable build of 0.1.5, no installer): every gate of an internal
    build, Inno Setup never looked up, required or run, and two records of what was built."""

    def setUp(self):
        super().setUp()
        self.webui, self.web_out = self.t / "webui", self.t / "web_out"
        (self.webui / "node_modules").mkdir(parents=True); (self.webui / "package.json").write_text("{}", "utf-8")
        self.out = self.t / "out"

    def portable_run(self, **kw):
        return PortableRun({release.RB8_CATALOG: self.rb8, release.WEB_UI: self.web_out}, web_out=self.web_out, **kw)

    def build(self, argv, pyinstaller=True, iscc=False, npm=True, run=None, f08=None, maps=None):
        """Inno Setup is absent unless iscc; `find` (returned) is the stand-in of find_iscc, to prove it is unused."""
        lines, run = [], run or self.portable_run()
        find = mock.Mock(return_value=Path(r"C:\Inno\ISCC.exe") if iscc else None)
        with mock.patch.object(B, "find_iscc", find), \
                mock.patch.object(B, "pyinstaller_version", return_value=(6, 11) if pyinstaller else None), \
                mock.patch.object(B, "find_npm", return_value=Path(r"C:\node\npm.cmd") if npm else None), \
                mock.patch.object(B, "WEBUI", self.webui), mock.patch.object(B, "WEB_OUT", self.web_out), \
                mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", f08), \
                mock.patch.object(decisions, "MAP_DATA_DISTRIBUTION_DECISION", maps):
            rc = B.main(argv + ["--rb8-catalog", str(self.rb8), "--out", str(self.out)], out=lines.append, run=run)
        return rc, "\n".join(lines), run, find

    def assert_no_setup(self, run, find):
        find.assert_not_called()
        self.assertEqual(iscc_calls(run), [])
        self.assertFalse([c for c in run.calls if any("ISCC" in str(x) or str(x).endswith(".iss") for x in c[0])])
        self.assertFalse((self.out / "installer").exists())

    def test_the_flag_is_documented(self):
        self.assertEqual(B.NO_INSTALLER_HELP, "build and verify the app folder and launcher only; no Setup EXE "
                                              "(internal, NOT FOR DISTRIBUTION)")
        self.assertRegex(B.__doc__, r"--no-installer together with --distributable .*exit 10")

    def test_every_build_step_runs_and_inno_setup_is_never_looked_up_or_run(self):
        for iscc in (False, True):                                       # absent, or installed: never used
            with mock.patch.object(LIC, "bundle_problems", return_value=[GAP]):   # INV-50: the notices are exact
                rc, text, run, find = self.build(["--no-installer"], iscc=iscc)
            self.assertEqual(rc, 0, text)
            self.assert_no_setup(run, find)
            kinds = ["git " + c[0][1] if c[0][0] == "git" else "npm" if c[0][1:] == ["run", "build"] else c[0][2]
                     for c in run.calls]
            self.assertEqual(kinds, ["git rev-parse", "git status", "npm", "PyInstaller", "git rev-parse",
                                     "git status"])
            self.assertEqual([c[0] for c in git_calls(run)][:2], [["git", "rev-parse", "HEAD"],
                                                                 ["git", "status", "--porcelain"]])   # read-only
            self.assertTrue(all(c[1]["cwd"] == str(release.SOURCE_ROOT) for c in git_calls(run)))
            self.assertNotIn("MISSING", text); self.assertIn("Inno Setup not needed (--no-installer)", text)
            self.assertIn(B.PORTABLE_NOT_FOR_DISTRIBUTION, text); self.assertIn(B.NOT_FOR_DISTRIBUTION, text)
            self.assertIn(f"WARNING (licence check of the bundle): {GAP}", text)   # the internal check still ran
            app = self.out / "dist" / B.APP_FOLDER
            self.assertTrue((app / L.BUNDLE_DIR / "msbot/ui/web/index.html").is_file())
            self.assertEqual(LIC.app_folder_problems(app), [])           # the notices and licence texts are there
            self.assertFalse((app / LIC.DISTRIBUTABLE_RECORD).exists())  # never a distributable build (INV-46)
            shutil.rmtree(self.out)

    def test_a_missing_inno_setup_is_no_refusal_but_every_other_tool_problem_is(self):
        rc, text, run, find = self.build(["--no-installer", "--check"])
        self.assertEqual(rc, 0, text); self.assertIn("Ready to build.", text); self.assertNotIn("MISSING", text)
        self.assertEqual(run.calls, []); find.assert_not_called()
        for kw, word in ((dict(pyinstaller=False), "MISSING: PyInstaller is not installed in this Python"),
                         (dict(npm=False), "MISSING: npm (Node.js) was not found")):
            for check in ([], ["--check"]):
                rc, text, run, find = self.build(["--no-installer"] + check, **kw)
                self.assertEqual(rc, 2, word); self.assertIn(word, text); self.assertNotIn("Inno Setup 6", text)
                self.assertEqual(run.calls, []); find.assert_not_called()
                self.assertFalse(self.out.exists())
        shutil.rmtree(self.webui / "node_modules")
        rc, text, run, _ = self.build(["--no-installer"])
        self.assertEqual(rc, 2); self.assertIn("webui/node_modules is missing", text); self.assertEqual(run.calls, [])
        with mock.patch.object(B, "pyinstaller_version", return_value=(6, 11)):
            self.assertFalse(any("Inno Setup" in p for p in B.tool_problems(None, need_iscc=False)))
            self.assertTrue(any("Inno Setup 6" in p for p in B.tool_problems(None)))      # the default still needs it
            with mock.patch.object(sys, "platform", "linux"):
                self.assertTrue(any("64-bit Python on Windows" in p for p in B.tool_problems(None, need_iscc=False)))
        with mock.patch.object(B, "pyinstaller_version", return_value=(6, 9)):
            self.assertTrue(any("too old" in p for p in B.tool_problems(None, need_iscc=False)))

    def test_with_distributable_it_is_refused_with_its_own_code(self):
        decided = "decided, 2026-12-10, ref"
        for f08, maps in ((None, None), (decided, decided)):
            for extra in ([], ["--check"]):
                for iscc in (False, True):
                    rc, text, run, find = self.build(["--no-installer", "--distributable"] + extra, iscc=iscc,
                                                     f08=f08, maps=maps)
                    self.assertEqual(rc, 10, text); self.assertIn(B.NO_INSTALLER_REFUSAL, text)
                    self.assertEqual(run.calls, []); find.assert_not_called(); self.assertFalse(self.out.exists())
                    self.assertNotIn(B.F08_REFUSAL, text)

    def test_a_failed_gate_still_refuses_and_leaves_no_records(self):
        """A record left by an earlier portable build must never describe a refused one."""
        cases = [(dict(extra={"tests/test_x.py": b"x"}), 7, "failed verification"),
                 (dict(extra={BM.NATIVE_DLL: b"not the tested binary"}), 7, "failed verification"),
                 (dict(extra={"qfluentwidgets/__init__.pyc": b"x"}), 7, "QFluentWidgets"),
                 (dict(collected=None), 7, "did not record where its binaries came from"),
                 (dict(pyinstaller_rc=1), 6, "PyInstaller failed")]
        for kw, code, word in cases:
            self.out.mkdir(parents=True, exist_ok=True)
            for name in (B.PORTABLE_RECORD, B.BUNDLE_HASHES):
                (self.out / name).write_text("an earlier build", encoding="utf-8")
            rc, text, run, find = self.build(["--no-installer"], run=self.portable_run(**kw))
            self.assertEqual(rc, code, word); self.assertIn(word, text); self.assert_no_setup(run, find)
            self.assertFalse((self.out / B.PORTABLE_RECORD).exists(), word)
            self.assertFalse((self.out / B.BUNDLE_HASHES).exists(), word)
            self.assertNotIn("portable build (NOT an installer", text)
            shutil.rmtree(self.out)
        with mock.patch.object(LIC, "copy_licences"):                    # the build folder without its licence texts
            rc, text, run, find = self.build(["--no-installer"])
        self.assertEqual(rc, 7, text); self.assertIn(f"{LIC.LICENCES_FOLDER}/", text)
        self.assertFalse((self.out / B.PORTABLE_RECORD).exists())
        rc, text, run, find = self.build(["--no-installer"], run=self.portable_run(npm_rc=1))
        self.assertEqual(rc, 9); self.assertEqual(pyinstaller_calls(run), [])

    def test_the_records_name_the_build_and_hash_every_file(self):
        rc, text, run, _ = self.build(["--no-installer"])
        self.assertEqual(rc, 0, text)
        record = (self.out / B.PORTABLE_RECORD).read_text(encoding="utf-8").splitlines()
        self.assertEqual(record[0], f"INTERNAL. NOT FOR DISTRIBUTION. Not an installer. Built from {PortableRun.HEAD} "
                                    f"(clean tree: yes), VERSION {VERSION}")
        dist = self.out / "dist"
        expected = sorted([p.relative_to(dist).as_posix() for p in (dist / B.APP_FOLDER).rglob("*") if p.is_file()]
                          + [B.LAUNCHER])
        raw = (self.out / B.BUNDLE_HASHES).read_bytes()
        self.assertNotIn(b"\r\n", raw)                                   # LF: the tree hash is reproducible
        rows = record_lines(self.out / B.BUNDLE_HASHES)
        self.assertEqual([r[0] for r in rows], expected)                 # every file, sorted, nothing else
        self.assertIn(f"{B.APP_FOLDER}/{B.NOTICES}", expected); self.assertIn(B.LAUNCHER, expected)
        self.assertIn(f"{B.APP_FOLDER}/{L.APP_EXE}", expected)
        for rel, size, digest in rows:
            data = (dist / rel).read_bytes()
            self.assertEqual((int(size), digest), (len(data), hashlib.sha256(data).hexdigest()), rel)
        file_lines = [ln for ln in raw.decode("utf-8").splitlines() if not ln.startswith("#")]
        tree = hashlib.sha256("".join(ln + "\n" for ln in file_lines).encode("utf-8")).hexdigest()
        last = raw.decode("utf-8").splitlines()[-1]
        self.assertEqual(last, f"# tree ({len(rows)} files): {tree}")
        self.assertIn(f"Bundle: {len(rows)} files, tree SHA-256 {tree} ({B.BUNDLE_HASHES}).", record)
        for shown in (self.out / B.PORTABLE_RECORD, self.out / B.BUNDLE_HASHES, dist / B.APP_FOLDER, dist / B.LAUNCHER,
                      f"tree SHA-256 {tree}"):
            self.assertIn(str(shown), text)
        self.assertNotIn("installer:", text)

    def test_the_clean_tree_record_is_honest(self):
        def first_line(run):
            rc, text, _, _ = self.build(["--no-installer"], run=run)
            self.assertEqual(rc, 0, text)
            lines = (self.out / B.PORTABLE_RECORD).read_text(encoding="utf-8").splitlines()
            shutil.rmtree(self.out)
            return lines[0], lines[1]
        head = PortableRun.HEAD
        line, note = first_line(self.portable_run(status=" M msbot/x.py\n?? new.txt\n"))
        self.assertIn(f"Built from {head} (clean tree: no)", line)
        self.assertEqual(note, "Changed or untracked entries (git status --porcelain): 2 before, 2 after the build.")
        line, note = first_line(self.portable_run(status="", status_after=" M msbot/x.py\n"))   # changed meanwhile
        self.assertIn("(clean tree: no)", line); self.assertIn("0 before, 1 after", note)
        line, _ = first_line(self.portable_run(head="not a commit"))
        self.assertIn("Built from an unknown commit (clean tree: unknown)", line)
        line, _ = first_line(self.fake_run_without_git_answers())
        self.assertIn("Built from an unknown commit (clean tree: unknown)", line)
        base = self.portable_run()

        def no_git(cmd, **kw):
            if cmd[0] == "git":
                raise FileNotFoundError(2, "git")
            return base(cmd, **kw)
        line, _ = first_line(no_git)
        self.assertIn("(clean tree: unknown)", line)
        other = "f" * 40
        self.assertEqual(B.revision_record((head, 0), (other, 0)),
                         (head, "no", [f"HEAD changed during the build: {head} before, {other} after."]))
        self.assertEqual(B.revision_record((head, 0), (head, 0)), (head, "yes", []))
        self.assertEqual(B.revision_record((head, 0), (head, None))[1], "unknown")

    def fake_run_without_git_answers(self):
        """The plain FakeRun: a git question gets a Mock, not text."""
        return FakeRun({release.RB8_CATALOG: self.rb8, release.WEB_UI: self.web_out}, web_out=self.web_out)

    def test_the_default_build_asks_no_git_and_writes_no_record(self):
        rc, text, run, find = self.build([], iscc=True)
        self.assertEqual(rc, 0, text); find.assert_called_once_with(); self.assertEqual(len(iscc_calls(run)), 1)
        self.assertEqual(git_calls(run), [])
        self.assertFalse((self.out / B.PORTABLE_RECORD).exists()); self.assertFalse((self.out / B.BUNDLE_HASHES).exists())
        self.assertIn(f"MS Farm Bot {VERSION}: release build (build)", text)
        rc, text, run, find = self.build([])                             # and it still needs Inno Setup
        self.assertEqual(rc, 2); self.assertIn("MISSING: Inno Setup 6 (ISCC.exe) was not found", text)
        self.assertEqual(run.calls, [])


class TestTestBuild(_Tmp):
    """0.1.6 settings (A5): while msbot.smart_patrol.app_config carries a truthy TEST_BUILD (a test-build-only commit),
    every installer, distributable or --check of one is refused before anything runs (exit 11); only --no-installer
    builds, and its output carries the "TEST BUILD - NOT FOR DISTRIBUTION" marker (in --out, dist and the app folder,
    covered by the bundle hashes). Without TEST_BUILD (getattr default None) nothing changes and an earlier marker is
    removed."""
    TB = "0.1.6 combat test build - not for distribution"
    portable_run, build = TestPortableBuild.portable_run, TestPortableBuild.build          # the portable build's rig
    assert_no_setup = TestPortableBuild.assert_no_setup

    def setUp(self):                                    # TestPortableBuild.setUp (its tests are not run again here)
        super().setUp()
        self.webui, self.web_out = self.t / "webui", self.t / "web_out"
        (self.webui / "node_modules").mkdir(parents=True); (self.webui / "package.json").write_text("{}", "utf-8")
        self.out = self.t / "out"

    def marked(self, value=TB):
        from msbot.smart_patrol import app_config
        return mock.patch.object(app_config, "TEST_BUILD", value, create=True)

    def markers(self):
        dist = self.out / "dist"
        return [d for d in (self.out, dist, dist / B.APP_FOLDER) if (d / B.TEST_BUILD_MARKER).exists()]

    def test_the_marker_names_it(self):
        self.assertEqual(B.TEST_BUILD_MARKER, "TEST BUILD - NOT FOR DISTRIBUTION.txt")
        self.assertIsNone(B.marked_test_build())                        # the release state: no TEST_BUILD
        with self.marked():
            self.assertEqual(B.marked_test_build(), self.TB)
        for falsy in (None, "", 0, False):
            with self.marked(falsy):
                self.assertIsNone(B.marked_test_build())

    def explore(self, value=True):
        from msbot.smart_patrol import app_config
        return mock.patch.object(app_config, "APP_EXPLORE_UNSEEN_APPROVED", value)

    def test_exploration_alone_never_marks_a_test_build(self):
        """0.1.6 release (owner D-a, 2026-12-13): exploration (INV-80) is ON in the release, so the INV-80 re-check
        MINOR-B rule (725fcbd: APP_EXPLORE_UNSEEN_APPROVED True alone marked a TEST BUILD) is withdrawn.
        APP_EXPLORE_UNSEEN_APPROVED True without TEST_BUILD (the committed release state) builds an installer with no
        marker; TEST_BUILD's own rule is unchanged: set, it refuses every installer, distributable or --check of one
        (exit 11) with exploration on or off."""
        from msbot.smart_patrol import app_config
        self.assertIs(app_config.APP_EXPLORE_UNSEEN_APPROVED, True)        # the 0.1.6 release state
        self.assertFalse(hasattr(B, "EXPLORE_MARK"))                        # the withdrawn rule's text is gone
        for value in (True, False, 1, "on", None):
            with self.subTest(explore=value), self.explore(value):
                self.assertIsNone(B.marked_test_build())
                with self.marked():
                    self.assertEqual(B.marked_test_build(), self.TB)
        with self.explore(True):
            rc, text, run, find = self.build([], iscc=True)                 # an installer build of the release checkout
            self.assertEqual(rc, 0, text); find.assert_called_once_with()
            self.assertEqual(self.markers(), []); self.assertNotIn("TEST BUILD", text)
            rc, text, run, find = self.build(["--no-installer"])
            self.assertEqual(rc, 0, text); self.assertEqual(self.markers(), [])
            for argv in ([], ["--check"], ["--distributable"]):
                with self.subTest(argv=argv), self.marked():              # TEST_BUILD set: still refused
                    rc, text, run, find = self.build(argv, iscc=True, f08="decided, ref", maps="decided, ref")
                    self.assertEqual(rc, 11, text)
                    self.assertIn(B.TEST_BUILD_REFUSAL.format(what=self.TB), text)
                    self.assertEqual(run.calls, []); find.assert_not_called()

    def test_every_installer_distributable_or_check_of_one_is_refused_and_nothing_runs(self):
        decided = "decided, 2026-12-12, ref"
        for argv in ([], ["--check"], ["--distributable"], ["--distributable", "--check"]):
            for iscc in (False, True):
                with self.subTest(argv=argv, iscc=iscc), self.marked():
                    rc, text, run, find = self.build(argv, iscc=iscc, f08=decided, maps=decided)
                    self.assertEqual(rc, 11, text)
                    self.assertIn(B.TEST_BUILD_REFUSAL.format(what=self.TB), text)
                    self.assertEqual(run.calls, []); find.assert_not_called(); self.assertFalse(self.out.exists())
        with self.marked():                                              # portable + distributable: its own refusal
            rc, text, run, _ = self.build(["--no-installer", "--distributable"])
        self.assertEqual(rc, 10); self.assertEqual(run.calls, [])
        package = (release.SOURCE_ROOT / "release_build" / "package_update.py").read_text(encoding="utf-8")
        self.assertIn("app_folder_distribution_problems", package)        # an update package needs a distributable

    def test_the_portable_build_carries_the_marker_covered_by_the_hashes(self):
        with self.marked():
            rc, text, run, find = self.build(["--no-installer"])
        self.assertEqual(rc, 0, text); self.assert_no_setup(run, find)
        dist = self.out / "dist"
        self.assertEqual(self.markers(), [self.out, dist, dist / B.APP_FOLDER])
        body = (dist / B.APP_FOLDER / B.TEST_BUILD_MARKER).read_text(encoding="utf-8").splitlines()
        self.assertEqual(body, ["TEST BUILD - NOT FOR DISTRIBUTION", self.TB, f"VERSION {VERSION}"])
        self.assertIn(f"{B.APP_FOLDER}/{B.TEST_BUILD_MARKER}", [r[0] for r in record_lines(self.out / B.BUNDLE_HASHES)])
        self.assertIn("TEST BUILD - NOT FOR DISTRIBUTION: " + self.TB, text)
        self.assertFalse((dist / B.APP_FOLDER / LIC.DISTRIBUTABLE_RECORD).exists())

    def test_without_test_build_no_marker_and_an_earlier_one_is_removed(self):
        with self.marked():
            self.assertEqual(self.build(["--no-installer"])[0], 0)
        self.assertEqual(len(self.markers()), 3)
        rc, text, _, _ = self.build(["--no-installer"])                 # the release state
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.markers(), []); self.assertNotIn("TEST BUILD", text)
        with self.marked():
            self.assertEqual(self.build(["--no-installer"])[0], 0)
        rc, text, run, find = self.build([], iscc=True)                  # an installer build of a release checkout
        self.assertEqual(rc, 0, text); self.assertEqual(self.markers(), [])


# ------------------------------------------------------------------------------------------ entry point and launcher
class TestEntryScript(unittest.TestCase):
    def test_the_guard_is_dispatched_before_anything_else(self):
        tree = ast.parse((HERE / "msbot_entry.py").read_text(encoding="utf-8"))
        top = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        self.assertIsInstance(top[0], ast.Import); self.assertEqual([a.name for a in top[0].names], ["sys"])
        run = [n for n in top if isinstance(n, ast.FunctionDef) and n.name == "run"][0]
        first, second = run.body[0], run.body[1]
        self.assertEqual((first.module, [a.name for a in first.names]), ("msbot.farm", ["release_guard"]))
        self.assertEqual(ast.unparse(second), "release_guard.dispatch()")
        self.assertTrue(all(isinstance(n, (ast.Import, ast.Assign, ast.FunctionDef, ast.If)) for n in top))
        self.assertFalse([n for n in top if isinstance(n, ast.ImportFrom)])   # nothing heavy at module level

    def test_a_guard_start_never_reaches_the_application(self):
        from release_build import msbot_entry
        argv = [L.APP_EXE, RG.FROZEN_FLAG, "--pid", "4242", "--keys", "left,right"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(RG, "main", return_value=3) as guard, \
                mock.patch("msbot.modern_app.main", side_effect=AssertionError("the application started")):
            with self.assertRaises(SystemExit) as stop:
                msbot_entry.run()
        self.assertEqual(stop.exception.code, 3); guard.assert_called_once_with(argv[2:])
        with mock.patch.object(sys, "argv", [L.APP_EXE]), mock.patch("msbot.modern_app.main", return_value=0) as app:
            self.assertEqual(msbot_entry.run(), 0)
        app.assert_called_once_with()
        self.assertEqual(msbot_entry.ENTRY_MODULE, "msbot.modern_app")

    def test_the_version_is_one_strict_version(self):
        parse_version(VERSION)
        self.assertEqual(L.version_dir(r"C:\x", VERSION).name, VERSION)


class TestLauncher(_Tmp):
    """The launcher with a fake install tree, a temporary data root and an injected process starter: nothing is ever
    started. The application is not running unless a test says so (the update core's app_running is patched)."""

    def setUp(self):
        super().setUp()
        self.data = self.t / "data root"
        patcher = mock.patch.object(US, "app_running", return_value=False)
        patcher.start(); self.addCleanup(patcher.stop)
        # never a real message box, and never the real watch of a pending version (it polls the started process for
        # up to START_DEADLINE_S, the watch's bound - never a rollback trigger; tests/test_update_launcher.py and
        # test_update_recovery.py test it)
        for name, attr, kw in (("message", "_message", {}), ("watch", "watch_pending", {"return_value": 0})):
            patcher = mock.patch.object(launcher, attr, **kw)
            setattr(self, name, patcher.start()); self.addCleanup(patcher.stop)

    def install(self, version="1.0.0", state=True):
        root = self.t / "Programs" / release.APP_DIR_NAME
        (root / "versions" / version / "_internal").mkdir(parents=True)
        (root / "versions" / version / L.APP_EXE).write_bytes(b"MZ")
        if state:
            L.write_state(root, L.InstallState(version))
        return root

    def launch(self, root, argv=(), **kw):
        popen = mock.Mock()
        self.assertEqual(launcher.main(list(argv), root=root, popen=popen, data=self.data, **kw), 0)
        cmd, kwargs = popen.call_args
        return Path(cmd[0][0]), cmd[0][1:], kwargs

    def test_it_starts_the_current_version_with_the_same_arguments(self):
        root = self.install()
        exe, args, kw = self.launch(root, ["--x", "y"])
        self.assertEqual(exe, root / "versions" / "1.0.0" / L.APP_EXE)
        self.assertEqual(args, ["--x", "y"])
        self.assertEqual(kw["cwd"], str(exe.parent)); self.assertEqual(kw["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertFalse((self.data / US.RECORDS_DIR).exists())                # a settled install records nothing

    def test_a_broken_install_starts_nothing_and_says_reinstall(self):
        cases = [self.install(state=False)]                                     # no record
        r2 = self.t / "two"; (r2).mkdir(); L.write_state(r2, L.InstallState("2.0.0")); cases.append(r2)   # no folder
        r3 = self.t / "three"; r3.mkdir(); (r3 / L.STATE_FILE).write_text("{bad", encoding="utf-8"); cases.append(r3)
        r4 = self.t / "four" / "Programs"; r4.mkdir(parents=True); L.write_state(r4, L.InstallState("1.0.0"))
        (r4 / "versions" / "1.0.0").mkdir(parents=True); (r4 / "versions" / "1.0.0" / L.APP_EXE).write_bytes(b"MZ")
        cases.append(r4)                                                        # the data root inside the install
        for root in cases:
            popen = mock.Mock()
            data = root / "data" if root == r4 else self.data
            with mock.patch.object(launcher, "_message") as msg:
                self.assertEqual(launcher.main([], root=root, popen=popen, data=data), 2, root)
            popen.assert_not_called(); self.assertIn("reinstall", msg.call_args[0][0])

    def test_a_pending_update_is_counted_and_rolled_back_by_the_update_core(self):
        """M9 launcher wiring: choose_version decides. N launches start the pending version, the next one rolls back
        to the previous version (R4 A5), and the version that failed is recorded."""
        root = self.install("1.0.0")
        self.install("1.0.1", state=False)
        L.write_state(root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        for k in range(1, US.MAX_START_ATTEMPTS + 1):
            exe, _args, _kw = self.launch(root)
            self.assertEqual(exe, root / "versions" / "1.0.1" / L.APP_EXE, k)
        with self.assertLogs("msbot.update", "ERROR"):
            exe, _args, _kw = self.launch(root)
        self.assertEqual(exe, root / "versions" / "1.0.0" / L.APP_EXE)
        self.assertEqual(L.read_state(root), L.InstallState("1.0.0"))
        self.assertEqual(US.failed_versions(self.data), {"1.0.1"})
        # each counted launch is watched; the rollback starts the previous version and tells the user
        self.assertEqual([c.args[3].version for c in self.watch.call_args_list], ["1.0.1"] * US.MAX_START_ATTEMPTS)
        self.message.assert_called_once_with(launcher.rolled_back_text("1.0.1", "1.0.0"), launcher._MB_ICONWARNING)

    def test_a_launch_while_the_application_runs_is_not_counted(self):
        root = self.install("1.0.0")
        self.install("1.0.1", state=False)
        L.write_state(root, L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        with mock.patch.object(US, "app_running", return_value=True), self.assertLogs("msbot.update", "WARNING"):
            for _ in range(US.MAX_START_ATTEMPTS + 2):
                exe, _args, _kw = self.launch(root)
                self.assertEqual(exe, root / "versions" / "1.0.1" / L.APP_EXE)
        self.assertEqual(L.read_state(root), L.InstallState("1.0.1", "1.0.0", "1.0.1"))
        self.assertFalse((self.data / US.RECORDS_DIR / US.START_RECORD).exists())

    def test_the_data_root_is_the_release_data_root(self):
        root = self.install()
        popen = mock.Mock()
        with mock.patch.object(launcher.release, "data_root", return_value=self.data) as data_root, \
                mock.patch.object(launcher, "choose_version", wraps=US.choose_version) as choose:
            self.assertEqual(launcher.main([], root=root, popen=popen), 0)
        data_root.assert_called_once_with()
        choose.assert_called_once_with(root, self.data)
        popen.assert_called_once()

    def test_a_data_folder_that_cannot_be_found_or_resolved_still_starts(self):
        """Review M-3, both inputs: release.data_root() raises RuntimeError (no LOCALAPPDATA and no profile folder), or
        the data root cannot be resolved (realpath raises OSError: an unreachable junction target, here simulated).
        A settled install starts its current version as before M9; a pending one starts it WITHOUT counting the
        launch; nothing is written and no message is shown."""
        from tests.update_helpers import unreachable
        root = self.install("1.0.0")
        self.install("1.0.1", state=False)
        inputs = {
            "data_root raises": lambda: (mock.patch.object(launcher.release, "data_root",
                                                           side_effect=RuntimeError("Could not determine home "
                                                                                    "directory.")), None),
            "unresolvable": lambda: (unreachable(self.data), self.data),
        }
        for name, make in inputs.items():
            for state in (L.InstallState("1.0.1", "1.0.0"), L.InstallState("1.0.1", "1.0.0", "1.0.1")):
                with self.subTest(input=name, pending=state.pending):
                    L.write_state(root, state)
                    patch, data = make()
                    popen = mock.Mock()
                    with patch, mock.patch.object(launcher, "_message") as msg, \
                            self.assertLogs("msbot.update", "WARNING"):
                        self.assertEqual(launcher.main([], root=root, popen=popen, data=data), 0)
                    msg.assert_not_called()
                    self.assertEqual(Path(popen.call_args[0][0][0]), root / "versions" / "1.0.1" / L.APP_EXE)
                    self.assertEqual(L.read_state(root), state)                  # not counted, nothing rolled back
                    self.assertFalse(self.data.exists())                         # no record anywhere

    def test_the_launcher_is_never_a_guard(self):
        self.assertEqual(launcher.GUARD_FLAG, RG.FROZEN_FLAG)
        popen = mock.Mock()
        with mock.patch.object(launcher, "_message"):
            self.assertEqual(launcher.main([RG.FROZEN_FLAG, "--pid", "1", "--keys", "x"], root=self.install(),
                                           popen=popen, data=self.data), 2)
        popen.assert_not_called()

    def test_the_launcher_imports_no_heavy_library(self):
        tree = ast.parse((HERE / "launcher.py").read_text(encoding="utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
            {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertTrue(mods <= {"os", "subprocess", "sys", "time", "pathlib", "ctypes", "msbot",   # time: the watch
                                 "msbot.update.startup"}, mods)
        code = ("import sys, release_build.launcher; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in "
                "('PySide6', 'cv2', 'numpy', 'PIL', 'qfluentwidgets', 'rb8') or m.startswith('msbot.ui')))")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(release.SOURCE_ROOT), capture_output=True,
                             text=True, timeout=60)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "[]"), out.stderr)


if __name__ == "__main__":
    unittest.main()
