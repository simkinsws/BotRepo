"""React is the ONLY customer interface (user, 2026-12-07; V1 React UI). OFFLINE, no game, no input:

- the customer entry (release_build/msbot_entry.py -> msbot.modern_app -> the React shell) reaches no developer
  interface (msbot.ui.modern, QFluentWidgets) and no classic-only module (the Classic launcher, the Qt Monster
  Wizard), by a static import graph and by a release-mode import in a subprocess;
- the classic Qt modules the entry still reaches are exactly the hidden controller's (listed below, with why);
- in a release build the controller's developer dialogs refuse (calibration, Monster Wizard, map title wizard,
  screenshot file dialog), the controller is never on screen, and the developer interface cannot be started;
- every module outside msbot/ui/modern that can open a Qt dialog is listed with the reason it never opens one on a
  customer path. (The one customer dialog once approved, Keyboard Mapping C-7's import file dialog, D-3 (b), is
  REMOVED with the customer From file source: INV-67, owner 2026-12-10.)
Development / lab from source is unchanged (each dialog opens as before)."""
import ast
import os
import subprocess
import sys
import tempfile
import shutil
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from release_build import bundle_manifest as BM  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OWN = ("msbot", "release_build")

# Import sites never on a customer path: (module, qualified scope). Each is guarded in release (see the tests below).
SKIP = {("msbot.modern_app", "_run_legacy"),                      # the developer interface: refuses in release
        ("msbot.ui.main_window", "MainWindow.calibrate_map_title"),   # map title wizard: refused in release
        ("msbot.ui.main_window", "MainWindow.monster_wizard")}        # Qt Monster Wizard: refused in release

# The classic Qt widget modules (any QtWidgets class but QApplication) the customer entry reaches, and why: the hidden
# controller (MainWindow) of the React shell is the backend of every screen; it is never shown.
CLASSIC_KEPT = {
    "msbot.maps_app": "MapSession / prepare_data: the shell's ShellSession is a MapSession (map list, profile build)",
    "msbot.ui.main_window": "MainWindow: the hidden controller (capture, engine, farm, settings, profiles)",
    "msbot.ui.farm_panel": "FarmPanel: the farm loop, its start gates and the key-release guard",
    "msbot.ui.calibration": "imported by main_window (CalibrationDialog); the dialog itself is refused in release",
    "msbot.ui.map_chooser": "monster_rows / map pictures for the shell's chooser rows (the Qt dialog is not used)",
    "msbot.ui.widgets": "ImageView inside the hidden controller's layout",
    "msbot.ui.game_overlay": "the detection overlay over the game window (unchanged product behaviour)",
    "msbot.ui.qt_requests": "the Qt prompt presenter: the default before the shell registers its own",
}

# Every module outside msbot/ui/modern that imports a Qt dialog class, and why none opens on a customer path.
DIALOG_USERS = {
    "msbot/app.py": "the Classic launcher: not bundled (CLASSIC_ONLY_MODULES)",
    "msbot/maps_app.py": "MapSession.choose (the Qt chooser of the classic launcher); ShellSession replaces it",
    "msbot/ui/calibration.py": "CalibrationDialog: MainWindow.calibrate refuses it in release",
    "msbot/ui/main_window.py": "QFileDialog in choose_file: refused in release",
    "msbot/ui/map_chooser.py": "MapChooser (classic launcher); the shell uses only its monster_rows",
    "msbot/ui/monster_wizard.py": "the Qt Monster Wizard: refused in release and not bundled (CLASSIC_ONLY_MODULES)",
    "msbot/ui/qt_requests.py": "the Qt presenter of msbot.ui.prompts: development and classic launchers; the shell "
                               "registers the React presenter before any question",
}
DIALOGS = {"QMessageBox", "QInputDialog", "QFileDialog", "QDialog", "QColorDialog", "QFontDialog", "QProgressDialog",
           "QErrorMessage", "QWizard"}
DEVELOPER = ("msbot.ui.modern", "qfluentwidgets", "qframelesswindow", "darkdetect")


def mod_file(name):
    p = ROOT.joinpath(*name.split("."))
    if (p / "__init__.py").is_file():
        return p / "__init__.py", True
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py"), False
    return None, False


def import_sites(name, skip=SKIP):
    """[(imported module, scope)] of one own module (relative imports resolved); `skip` sites left out."""
    f, pkg = mod_file(name)
    if f is None:
        return []
    out = []

    def visit(node, scope):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(ch, scope + [ch.name]); continue
            if isinstance(ch, (ast.Import, ast.ImportFrom)):
                q = ".".join(scope)
                if any(name == n and (q == s or q.startswith(s + ".")) for n, s in skip):
                    continue
                if isinstance(ch, ast.Import):
                    out.extend((a.name, q) for a in ch.names)
                else:
                    if ch.level:
                        base = name.split(".") if pkg else name.split(".")[:-1]
                        base = base[:len(base) - (ch.level - 1)]
                        mod = ".".join(base + ([ch.module] if ch.module else []))
                    else:
                        mod = ch.module
                    out.append((mod, q))
                    out.extend((mod + "." + a.name, q) for a in ch.names)
            visit(ch, scope)
    visit(ast.parse(f.read_text(encoding="utf-8")), [])
    return out


def reachable(roots):
    """Every module name (own and third-party) statically reachable from `roots`."""
    seen, todo = set(), list(roots)
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        if m.split(".")[0] not in OWN or mod_file(m)[0] is None:
            continue
        for i, _ in import_sites(m):
            parts = i.split(".")
            todo.extend(".".join(parts[:k]) for k in range(1, len(parts) + 1))
    return seen


def customer_roots():
    from msbot.ui.shell import host
    ext = [m for m, _ in host.EXTENSIONS if mod_file(m)[0] is not None]     # loaded by name (importlib) at start
    return ["release_build.msbot_entry", "msbot.modern_app", "msbot.ui.shell.host", "msbot.ui.shell.session",
            "msbot.ui.shell.facade", "msbot.ui.command_bridge", "msbot.ui.page_data", "msbot.ui.status_service"] + ext


class TestCustomerImportGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = reachable(customer_roots())

    def test_no_developer_interface_and_no_classic_only_module(self):
        bad = sorted(m for m in self.seen for x in DEVELOPER + BM.CLASSIC_ONLY_MODULES + BM.BANNED_MODULES
                     if (m == x or m.startswith(x + ".")) and (m.split(".")[0] not in OWN or mod_file(m)[0]))
        self.assertEqual(bad, [])

    def test_the_classic_qt_modules_that_remain_are_the_hidden_controller(self):
        qt_widgets = sorted(m for m in self.seen if m.split(".")[0] == "msbot" and mod_file(m)[0]
                            and not m.startswith("msbot.ui.shell")
                            and any(i.startswith("PySide6.QtWidgets.") and i != "PySide6.QtWidgets.QApplication"
                                    for i, _ in import_sites(m)))
        self.assertEqual(qt_widgets, sorted(CLASSIC_KEPT))

    def test_the_developer_interface_is_imported_only_at_the_guarded_sites(self):
        sites = set()
        for f in (ROOT / "msbot").rglob("*.py"):
            rel = f.relative_to(ROOT).with_suffix("")
            if rel.parts[:3] == ("msbot", "ui", "modern"):
                continue
            name = ".".join(rel.parts[:-1] if rel.name == "__init__" else rel.parts)
            sites |= {(name, q) for i, q in import_sites(name, skip=set())
                      if i == "msbot.ui.modern" or i.startswith("msbot.ui.modern.") or i.split(".")[0] in DEVELOPER}
        self.assertEqual({(n, q.split(".")[0] if n == "msbot.modern_app" else q) for n, q in sites},
                         {("msbot.modern_app", "_run_legacy"), ("msbot.ui.main_window", "MainWindow.calibrate_map_title")})

    def test_every_qt_dialog_user_is_listed_with_its_reason(self):
        users = set()
        for f in (ROOT / "msbot").rglob("*.py"):
            rel = f.relative_to(ROOT).as_posix()
            if rel.startswith("msbot/ui/modern/"):
                continue
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("PySide6.QtWidgets") and \
                        any(a.name in DIALOGS for a in node.names):
                    users.add(rel)
        self.assertEqual(users, set(DIALOG_USERS))


class TestReleaseEntry(unittest.TestCase):
    def test_a_release_import_of_the_customer_entry_loads_no_developer_or_classic_only_module(self):
        names = ["msbot.modern_app", "msbot.ui.shell.host", "msbot.ui.shell.session", "msbot.ui.main_window",
                 "msbot.maps_app", "msbot.ui.command_bridge"]
        code = ("import sys; " + "; ".join(f"import {n}" for n in names) + "; "
                f"bad = {list(DEVELOPER + BM.CLASSIC_ONLY_MODULES)!r}; "
                "print(sorted(m for m in sys.modules for b in bad if m == b or m.startswith(b + '.')))")
        env = dict(os.environ, MSBOT_RELEASE="1", MSBOT_OS_INPUT_TEST="0")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        self.assertEqual(r.stdout.strip().splitlines()[-1:], ["[]"], r.stderr[-2000:])

    def test_the_update_start_hook_runs_once_before_any_window(self):
        """M9 G-1: after the single-instance lock and the data preparation (_prepare_session) and the web build check,
        before Qt WebEngine and the QApplication; never when the interface is missing."""
        from msbot import modern_app as M
        from msbot.ui.shell import host as H

        class Stop(Exception):
            pass
        order = []
        for available in (False, True):
            order.clear()
            with mock.patch.object(M, "legacy_requested", return_value=False), \
                    mock.patch.object(M, "_start_up", side_effect=lambda argv: order.append("start_up") or "store"), \
                    mock.patch.object(M, "_prepare_session",
                                      side_effect=lambda s: order.append("prepared") or (None, None, None)), \
                    mock.patch.object(H, "build_dir", return_value=Path("web")), \
                    mock.patch.object(H, "available", side_effect=lambda f: order.append("web") or available), \
                    mock.patch("msbot.ui.prompts.native_message", side_effect=lambda *a: order.append("message")), \
                    mock.patch("msbot.update.startup.on_application_start",
                               side_effect=lambda: order.append("update hook")), \
                    mock.patch.object(H, "prepare", side_effect=lambda: (order.append("web engine"), 1 / 0)):
                if available:
                    with self.assertRaises(ZeroDivisionError):              # stops the start at the web engine
                        M.main([])
                else:
                    self.assertEqual(M.main([]), 1)
            self.assertEqual(order, ["start_up", "prepared", "web", "update hook", "web engine"] if available else
                             ["start_up", "prepared", "web", "message"])

    def test_the_developer_interface_cannot_start_in_release(self):
        from msbot import modern_app as M
        self.assertTrue(M.legacy_requested({M.LEGACY_ENV: "1"}))                 # development: on request
        self.assertFalse(M.legacy_requested({M.LEGACY_ENV: "1", "MSBOT_RELEASE": "1"}))
        with mock.patch("msbot.release.is_release", return_value=True):
            with self.assertRaises(SystemExit):
                M._run_legacy([])


class TestHiddenController(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from msbot.config import ConfigStore
        from msbot.ui.main_window import MainWindow
        from tests import synthetic as S
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        st = ConfigStore(self.t); st.save_profile(S.profile())
        self.w = MainWindow(st, source_factory=lambda: None)
        self.addCleanup(self.w.deleteLater)

    def test_the_developer_dialogs_refuse_in_release(self):
        from msbot.ui import main_window as MW
        from msbot.ui import prompts as P
        w, told = self.w, []
        w.calibration_factory = w.wizard_factory = mock.Mock(side_effect=AssertionError("a dialog opened"))
        w.geometry = object()                                   # a lab map with geometry: the title wizard's case
        with mock.patch("msbot.release.is_release", return_value=True), \
                mock.patch.object(P, "info", side_effect=lambda t, *a, **k: told.append(t)), \
                mock.patch.object(MW.QFileDialog, "getOpenFileName", side_effect=AssertionError("file dialog")), \
                self.assertLogs("msbot", "WARNING"):
            self.assertIsNone(w.calibrate()); self.assertIsNone(w.monster_wizard())
            self.assertIsNone(w.calibrate_map_title()); self.assertIsNone(w.choose_file())
        self.assertEqual(told, ["Calibration", "Monster Wizard", "Calibrate map title", "Screenshot"])
        with mock.patch("msbot.release.is_release", return_value=False):
            self.assertFalse(w._developer_only("Calibration"))   # development / lab: unchanged

    def test_the_shell_session_keeps_the_controller_off_screen(self):
        from PySide6.QtCore import Qt
        from msbot.ui.shell.session import ShellSession
        attached = []
        shell = mock.Mock(session=None, attach=lambda *a: attached.append(a))
        s = ShellSession(shell, self.w.store, [], grab=lambda: None, window_factory=lambda st: self.w)
        pack = mock.Mock(id="m1", shown_name="Map One", region="R", draft=False)
        pack.name = "Map One"
        with mock.patch("msbot.maplib.lab_mode", return_value=False):
            s.open_window(pack)
        self.assertTrue(self.w.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
        self.assertFalse(self.w.isVisible()); self.assertEqual(attached[0][0], self.w)


    def test_customer_ui_flag_is_source_only_and_forces_react(self):
        from msbot import modern_app as M
        from msbot import release
        from msbot.ui.shell import host as H

        env = {M.CUSTOMER_UI_ENV: "1"}
        self.assertTrue(release.customer_ui(env, frozen=False))
        self.assertTrue(release.customer_presentation(env, frozen=False))
        self.assertFalse(release.customer_ui({M.CUSTOMER_UI_ENV: "1", release.RELEASE_ENV: "1"}, frozen=False))
        self.assertFalse(release.customer_ui(env, frozen=True))
        self.assertTrue(release.customer_presentation({}, frozen=True))
        self.assertTrue(release.customer_presentation({release.RELEASE_ENV: "1"}, frozen=False))

        preview = ROOT / "outside" / "preview"
        env[H.ENV] = str(preview)
        self.assertEqual(H.build_dir(env), release.resource_path(release.WEB_UI))

        with mock.patch.object(M, "legacy_requested", return_value=True), \
                mock.patch.object(M, "customer_ui_requested", return_value=True), \
                mock.patch.object(M, "_run_legacy", side_effect=AssertionError("legacy UI started")), \
                mock.patch.object(M, "_start_up", return_value="store"), \
                mock.patch.object(M, "_prepare_session", return_value=None):
            self.assertEqual(M.main([]), 1)

    def test_customer_ui_launcher_and_vscode_task_are_present(self):
        import json
        launcher = ROOT / "run_modern_customer_ui.cmd"
        task_file = ROOT / ".vscode" / "tasks.json"
        self.assertTrue(launcher.is_file())
        self.assertTrue(task_file.is_file())
        text = launcher.read_text(encoding="utf-8")
        self.assertIn("set MSBOT_CUSTOMER_UI=1", text)
        self.assertIn("set MSBOT_LEGACY_QT_UI=0", text)
        self.assertIn("set MSBOT_RELEASE=0", text)
        tasks = json.loads(task_file.read_text(encoding="utf-8"))
        names = [t.get("label") for t in tasks.get("tasks", [])]
        self.assertIn("Customer UI (Cosmic lab)", names)


if __name__ == "__main__":
    unittest.main()
