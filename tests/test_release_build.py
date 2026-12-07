"""F-01 build definitions (release_build/: msbot.spec, installer.iss, build.py, msbot_entry.py, launcher.py; R3,
2026-12-06) - OFFLINE. PyInstaller and Inno Setup are NOT installed and are never run: the spec is executed with
recording stand-ins for PyInstaller's classes, the installer script is read as text, and the build script runs with
its tool runner replaced. Nothing is downloaded, installed or started."""
import ast
import contextlib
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
from tests.test_release_bundle import fake_rb8_catalog

HERE = release.SOURCE_ROOT / "release_build"


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.rb8 = fake_rb8_catalog(self.t / "rb8src")


# ------------------------------------------------------------------------------------------ the PyInstaller spec
class Recorder:
    """Stands in for PyInstaller's Analysis / PYZ / EXE / COLLECT: records the arguments."""
    calls = []

    def __init__(self, kind, *args, **kw):
        self.kind, self.args, self.kw = kind, args, kw
        self.pure, self.scripts, self.binaries, self.datas = list(Recorder.pure), ["script"], ["bin"], kw.get("datas", [])
        Recorder.calls.append(self)

    pure = [("msbot.modern_app", "x", "PYMODULE"), ("cv2", "x", "PYMODULE")]


class TestSpec(_Tmp):
    def run_spec(self, pure=None):
        inputs = self.t / "inputs.json"
        inputs.write_text(json.dumps({"rb8_catalog": str(self.rb8)}), encoding="utf-8")
        Recorder.calls = []
        g = {"SPECPATH": str(HERE), "__name__": "__spec__"}
        for k in ("Analysis", "PYZ", "EXE", "COLLECT"):
            g[k] = (lambda kind: lambda *a, **kw: Recorder(kind, *a, **kw))(k)
        code = compile((HERE / "msbot.spec").read_text(encoding="utf-8"), str(HERE / "msbot.spec"), "exec")
        with mock.patch.dict(os.environ, {"MSBOT_BUILD_INPUTS": str(inputs)}), \
                mock.patch.object(Recorder, "pure", pure if pure is not None else Recorder.pure), \
                mock.patch.object(sys, "path", list(sys.path)):
            exec(code, g)
        return Recorder.calls

    def test_one_folder_application_and_one_file_launcher(self):
        calls = self.run_spec()
        kinds = [c.kind for c in calls]
        self.assertEqual(kinds, ["Analysis", "PYZ", "EXE", "COLLECT", "Analysis", "PYZ", "EXE"])
        app_a, _, app_exe, coll, la, _, lexe = calls
        self.assertEqual(app_a.args[0], [str(HERE / "msbot_entry.py")])
        self.assertEqual(sorted(app_a.kw["datas"]), sorted(BM.pyinstaller_datas(external={release.RB8_CATALOG: self.rb8})))
        self.assertTrue(set(BM.EXCLUDED_MODULES) <= set(app_a.kw["excludes"]))
        for qt in ("PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia"):
            self.assertIn(qt, app_a.kw["excludes"])
        self.assertIn("msbot.farm.release_guard", app_a.kw["hiddenimports"])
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
        for bad in ("tests.test_x", "tools.lab_batch", "rb8.tests.test_frozen"):
            with self.assertRaises(SystemExit) as e:
                self.run_spec(pure=[("msbot.release", "x", "PYMODULE"), (bad, "x", "PYMODULE")])
            self.assertIn(bad, str(e.exception.code))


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
        self.assertEqual(self.setup["DisableDirPage"], "yes")
        self.assertEqual(L.install_root({"LOCALAPPDATA": r"C:\U\L"}), Path(r"C:\U\L") / L.PROGRAMS / release.APP_DIR_NAME)
        self.assertEqual(self.setup["ArchitecturesInstallIn64BitMode"], "x64compatible")
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", self.setup)
        for admin in ("{pf}", "{commonpf}", "{autopf}", "{commonappdata}", "{localappdata}", "{userappdata}",
                      "{sys}", "{win}", "HKLM", "SignTool"):
            self.assertNotIn(admin, self.text, admin)        # nothing outside {app}, no machine-wide write, no signing

    def test_the_application_cannot_be_running_while_setup_changes_it(self):
        self.assertEqual(self.setup["AppMutex"], single_instance.NAME)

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
class FakeRun:
    """Stands in for subprocess.run: 'PyInstaller' stages a bundle from the manifest, 'ISCC' writes nothing."""

    def __init__(self, external, extra=None, pyinstaller_rc=0):
        self.calls, self.external, self.extra, self.rc = [], external, extra or {}, pyinstaller_rc

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[1:3] == ["-m", "PyInstaller"] and self.rc == 0:
            dist = Path(cmd[cmd.index("--distpath") + 1])
            app = dist / B.APP_FOLDER
            BM.stage(app / L.BUNDLE_DIR, external=self.external)
            (app / L.APP_EXE).write_bytes(b"MZ"); (dist / B.LAUNCHER).write_bytes(b"MZ")
            for rel, data in self.extra.items():
                (app / L.BUNDLE_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
                (app / L.BUNDLE_DIR / rel).write_bytes(data)
        return mock.Mock(returncode=self.rc if cmd[1:3] == ["-m", "PyInstaller"] else 0)


class TestBuildScript(_Tmp):
    def build(self, argv, tools=True, f08=None, run=None, notices_ok=None, maps=None):
        lines = []
        run = run or FakeRun({release.RB8_CATALOG: self.rb8})
        patches = [mock.patch.object(B, "find_iscc", return_value=Path(r"C:\Inno\ISCC.exe") if tools else None),
                   mock.patch.object(B, "pyinstaller_version", return_value=(6, 11) if tools else None),
                   mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", f08),
                   mock.patch.object(decisions, "MAP_DATA_DISTRIBUTION_DECISION", maps)]
        if notices_ok is not None:
            rep = {"packages": [], "missing_texts": [], "build_tools_missing": [] if notices_ok else ["pyinstaller"],
                   "gpl_ui_library": True, "python_licence": True}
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
        for v in (None, "", "  ", 0, True):
            self.assertFalse(decisions.map_data_recorded(v), v)
        self.assertTrue(decisions.map_data_recorded("rights established, 2026-12-10, ref"))
        self.assertFalse(decisions.map_data_recorded())                 # unrecorded: the default on this branch

    def test_an_internal_build_is_still_made_while_the_map_data_decision_is_open(self):
        rc, text, run = self.build([], f08="decided, 2026-12-10, ref", maps=None)
        self.assertEqual(rc, 0, text); self.assertIn(B.MAP_DATA_NOT_FOR_DISTRIBUTION, text)
        self.assertNotIn("/DDistributable=1", run.calls[1][0])

    def test_an_internal_build_is_labelled_not_for_distribution(self):
        rc, text, run = self.build([])
        self.assertEqual(rc, 0, text)
        self.assertIn(B.NOT_FOR_DISTRIBUTION, text); self.assertIn("UNSIGNED", text)
        pyi, iscc = run.calls
        self.assertEqual(pyi[0][1:4], ["-m", "PyInstaller", str(B.SPEC)])
        inputs = json.loads(Path(pyi[1]["env"]["MSBOT_BUILD_INPUTS"]).read_text(encoding="utf-8"))
        self.assertEqual(inputs, {"rb8_catalog": str(self.rb8), "version": VERSION})
        self.assertIn(f"/DAppVersion={VERSION}", iscc[0]); self.assertNotIn("/DDistributable=1", iscc[0])
        self.assertEqual(iscc[0][-1], str(B.ISS))
        self.assertTrue((self.t / "out" / "dist" / B.APP_FOLDER / B.NOTICES).is_file())
        self.assertIn("NOT FOR DISTRIBUTION", (self.t / "out" / "dist" / B.APP_FOLDER / B.NOTICES).read_text("utf-8"))

    def test_a_distributable_build_needs_the_decision_and_complete_notices(self):
        rc, text, run = self.build(["--distributable"], f08="decided, 2026-12-10, ref", notices_ok=False,
                                   maps="decided, 2026-12-10, ref")
        self.assertEqual(rc, 5); self.assertEqual(run.calls, [])
        rc, text, run = self.build(["--distributable"], f08="decided, 2026-12-10, ref", notices_ok=True,
                                   maps="decided, 2026-12-10, ref")
        self.assertEqual(rc, 0, text)
        self.assertIn("/DDistributable=1", run.calls[1][0]); self.assertNotIn("NOT FOR DISTRIBUTION", text)

    def test_a_bundle_that_fails_verification_makes_no_installer(self):
        for extra in ({"tests/test_x.py": b"x"}, {"data_lab/config.json": b"{}"}, {"poc_out/v.mp4": b"x"},
                      {BM.NATIVE_DLL: b"not the tested binary"}):
            run = FakeRun({release.RB8_CATALOG: self.rb8}, extra=extra)
            rc, text, _ = self.build([], run=run)
            self.assertEqual(rc, 7, extra); self.assertIn("No installer was made", text)
            self.assertEqual(len(run.calls), 1)                              # ISCC never ran
            shutil.rmtree(self.t / "out")

    def test_a_pyinstaller_failure_makes_no_installer(self):
        run = FakeRun({release.RB8_CATALOG: self.rb8}, pyinstaller_rc=1)
        rc, text, _ = self.build([], run=run)
        self.assertEqual(rc, 6); self.assertEqual(len(run.calls), 1)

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
        self.assertTrue(mods <= {"os", "subprocess", "sys", "pathlib", "ctypes", "msbot", "msbot.update.startup"},
                        mods)
        code = ("import sys, release_build.launcher; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in "
                "('PySide6', 'cv2', 'numpy', 'PIL', 'qfluentwidgets', 'rb8') or m.startswith('msbot.ui')))")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(release.SOURCE_ROOT), capture_output=True,
                             text=True, timeout=60)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "[]"), out.stderr)


if __name__ == "__main__":
    unittest.main()
