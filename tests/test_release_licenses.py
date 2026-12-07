"""Third-party licence notices, the licence checks of a customer build and the user's decision gates
(release_build/licenses.py, decisions.py, installer.iss; R3 2026-12-06, licence compliance 2026-12-07) - OFFLINE: the
installed packages' metadata, the pinned texts and fake file lists. Nothing is built, downloaded or installed."""
import ast
import importlib.metadata as md
import platform
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from msbot import release
from release_build import decisions, licenses as LIC
from tests.test_release_build import iss_sections

ROOT = release.SOURCE_ROOT
RUNTIME = sorted(list((ROOT / "msbot").rglob("*.py")) + list((ROOT / "rb8").glob("*.py")))
DEVELOPER_UI = ("msbot/ui/modern/",)          # the developer interface: never ships (bundle_manifest bans it)
RECORDED = "decided, 2026-12-10, ref"


def third_party_imports():
    """{top-level name: [files]} the runtime code imports that are neither the standard library nor the program."""
    out = {}
    for p in RUNTIME:
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
            for n in names:
                top = n.split(".")[0]
                if top not in sys.stdlib_module_names and top not in ("msbot", "rb8"):
                    out.setdefault(top, []).append(p.relative_to(ROOT).as_posix())
    return out


def all_recorded(value=RECORDED):
    """Patches every decision gate to `value`."""
    st = ExitStack()
    for name, _ in decisions.GATES:
        st.enter_context(mock.patch.object(decisions, name, value))
    return st


class Dist:
    """A stand-in distribution for the requirement filter."""
    def __init__(self, requires):
        self.requires = requires


# A bundle (_internal) as the React build ships it: one of each kind of binary, the React notices, PySide6's plain
# files.
GOOD_BUNDLE = (
    "python314.dll", "python3.dll", "_ssl.pyd", "libssl-3.dll", "libcrypto-3.dll", "libffi-8.dll", "VCRUNTIME140.dll",
    "ucrtbase.dll", "api-ms-win-crt-heap-l1-1-0.dll", "base_library.zip",
    "numpy/_core/_multiarray_umath.cp314-win_amd64.pyd", "numpy.libs/libscipy_openblas64_-4e39871015dc.dll",
    "numpy.libs/msvcp140-a4c2229bdc2a.dll", "cv2/cv2.pyd", "PIL/_imaging.cp314-win_amd64.pyd",
    "PySide6/Qt6Core.dll", "PySide6/Qt6Widgets.dll", "PySide6/Qt6WebEngineCore.dll", "PySide6/Qt6WebEngineWidgets.dll",
    "PySide6/Qt6WebChannel.dll", "PySide6/QtWebEngineProcess.exe", "PySide6/QtCore.pyd",
    "PySide6/QtWebEngineWidgets.pyd", "PySide6/pyside6.abi3.dll", "PySide6/MSVCP140.dll", "PySide6/__init__.py",
    "PySide6/plugins/platforms/qwindows.dll", "PySide6/plugins/tls/qschannelbackend.dll",
    "PySide6/plugins/imageformats/qjpeg.dll", "PySide6/resources/icudtl.dat",
    "shiboken6/__init__.py", "shiboken6/Shiboken.pyd", "shiboken6/shiboken6.abi3.dll", "shiboken6/MSVCP140.dll",
    "msbot/native/rb8_norm2.dll", "msbot/ui/web/index.html", "msbot/ui/web/THIRD_PARTY_NOTICES.txt")


class _Notices(unittest.TestCase):
    """A complete notices folder in a temporary place: the pinned texts, the user's final texts and the generated Qt /
    Chromium notices for VERSIONS, plus a React notices file."""
    VERSIONS = {"Qt": "6.12.0", "PySide6": "6.12.0", "PySide6-WebEngine": "6.12.0.140", "Chromium": "140.0.7339.225"}

    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.nd = self.t / "notices"
        shutil.copytree(LIC.NOTICES_DIR, self.nd)
        for name in LIC.DRAFT_FILES:
            (self.nd / name).write_text(f"The user's final {name}.\n", encoding="utf-8")
        (self.nd / "qt").mkdir(exist_ok=True)
        (self.nd / LIC.QT_NOTICES).write_text("Qt version: 6.12.0\nPySide6 version: 6.12.0\nGenerated from: "
                                              "qt_attribution.json of the Qt 6.12.0 sources\n\nzlib ...\n", "utf-8")
        (self.nd / LIC.CHROMIUM_NOTICES).write_text("PySide6-WebEngine version: 6.12.0.140\nChromium version: "
                                                    "140.0.7339.225\nGenerated from: tools/licenses/licenses.py "
                                                    "credits\n\nFFmpeg ...\n", "utf-8")
        self.react = self.t / "web" / "THIRD_PARTY_NOTICES.txt"
        self.react.parent.mkdir(); self.react.write_text("THIRD-PARTY SOFTWARE NOTICES\nreact 18.3.1 (MIT)\n", "utf-8")

    @classmethod
    def setUpClass(cls):
        cls.closure = LIC.runtime_distributions()

    def report(self, distributions=None, versions=None, extra=None):
        with mock.patch.object(LIC, "PYTHON_NOTICES_VERSION", platform.python_version()):
            return LIC.generate("0.1.0", distributions=self.closure if distributions is None else distributions,
                                extra_files=extra if extra is not None else {"React": self.react},
                                notices_dir=self.nd, versions=self.VERSIONS if versions is None else versions)[1]


class TestRuntimePackages(unittest.TestCase):
    def test_every_third_party_import_of_the_runtime_is_listed(self):
        used = third_party_imports()
        self.assertTrue({"cv2", "numpy", "PySide6", "PIL"} <= set(used), used)
        self.assertEqual(sorted(set(used) - set(LIC.RUNTIME_IMPORTS) - set(LIC.FORBIDDEN_IMPORTS)), [])

    def test_qfluentwidgets_is_no_runtime_import_and_only_the_developer_interface_uses_it(self):
        self.assertFalse(set(LIC.FORBIDDEN_IMPORTS) & set(LIC.RUNTIME_IMPORTS))
        for name, files in third_party_imports().items():
            if name in LIC.FORBIDDEN_IMPORTS:
                self.assertEqual([f for f in files if not f.startswith(DEVELOPER_UI)], [], name)

    def test_only_windows_requirements_join_the_closure(self):
        d = Dist(['numpy>=2; python_version >= "3.9"', 'pywin32 ; platform_system == "Windows"', "PySide6",
                  'pyobjc ; platform_system == "Darwin"', "scipy ; extra == 'full'", "darkdetect",
                  "x; sys_platform == 'win32'"])
        self.assertEqual(LIC._requires(d), ["pywin32", "PySide6", "darkdetect", "x"])

    def test_the_closure_holds_the_locked_runtime_packages_and_no_forbidden_one(self):
        lock = {}
        for line in (ROOT / "requirements-ui-lock.txt").read_text(encoding="utf-8").splitlines():
            if "==" in line and not line.startswith("#"):
                n, v = line.split("==")
                lock[LIC.norm(n)] = v.strip()
        dists = LIC.runtime_distributions()
        for n in ("numpy", "opencv-python", "pillow", "pyside6-essentials", "pyside6-webengine", "shiboken6"):
            self.assertIn(n, dists)
            self.assertEqual(dists[n].version, lock[n], n)
        for n in ("pyside6-fluent-widgets", "pysidesix-frameless-window", "darkdetect", "pywin32"):
            self.assertNotIn(n, dists)


class TestPinnedTexts(unittest.TestCase):
    def test_every_pinned_text_is_present_and_unchanged(self):
        self.assertEqual(LIC.pinned_problems(), {})
        heads = {n: (LIC.NOTICES_DIR / n).read_text(encoding="utf-8").split("\n")[:2] for n in LIC.PINNED}
        self.assertEqual([h.strip() for h in heads["LGPL-3.0.txt"]],
                         ["GNU LESSER GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"])
        self.assertEqual([h.strip() for h in heads["GPL-3.0.txt"]],
                         ["GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"])
        self.assertEqual([h.strip() for h in heads["LGPL-2.1.txt"]],
                         ["GNU LESSER GENERAL PUBLIC LICENSE", "Version 2.1, February 1999"])
        self.assertIn("Cole Bemis", (LIC.NOTICES_DIR / "Feather-MIT.txt").read_text(encoding="utf-8"))
        py = (LIC.NOTICES_DIR / LIC.PYTHON_NOTICES).read_text(encoding="utf-8")
        for lib in ("OpenSSL", "expat", "libffi", "zlib", "libmpdec", "mimalloc", "Zstandard"):
            self.assertIn(lib, py)

    def test_a_crlf_checkout_hashes_the_same(self):
        t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, t, True)
        src = LIC.NOTICES_DIR / "LGPL-3.0.txt"
        (t / "crlf.txt").write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(LIC.lf_sha256(t / "crlf.txt"), LIC.PINNED["LGPL-3.0.txt"][1])

    def test_the_python_notices_are_this_pythons_documentation(self):
        section = LIC.python_incorporated_section()
        if section is None or platform.python_version() != LIC.PYTHON_NOTICES_VERSION:
            self.skipTest(f"Python {LIC.PYTHON_NOTICES_VERSION} with its documentation is needed")
        self.assertEqual(section, LIC._read(LIC.NOTICES_DIR / LIC.PYTHON_NOTICES))
        self.assertTrue(section.startswith(LIC.PY_SECTION))

    def test_the_users_texts_are_drafts_and_the_instructions_exist(self):
        problems = LIC.draft_problems()
        self.assertEqual(sorted(problems), sorted(f"{n} is still the DRAFT placeholder: the user's text is needed"
                                                  for n in LIC.DRAFT_FILES))
        for name in LIC.DRAFT_FILES:
            first = (LIC.NOTICES_DIR / name).read_text(encoding="utf-8").split("\n")[0]
            self.assertEqual(first, LIC.DRAFT_MARKER)                         # installer.iss reads the first line
        qt = (LIC.NOTICES_DIR / "REPLACING_QT.txt").read_text(encoding="utf-8")
        for fact in (r"versions\<version>", r"_internal\PySide6\Qt6*.dll", "QtWebEngineProcess.exe", "shiboken6",
                     "does not check the Qt files' hashes", "SOURCE_OFFER.txt", "Visual C++ 2022", "Qt 6.12.0"):
            self.assertIn(fact, qt)


class TestNotices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text, cls.report = LIC.generate("0.1.0", extra_files=LIC.default_extra_files())

    def test_every_package_with_its_licence_and_texts(self):
        names = {LIC.norm(n) for n, _, _ in self.report["packages"]}
        self.assertTrue({"numpy", "opencv-python", "pillow", "pyside6-essentials", "pyside6-webengine", "shiboken6",
                         "pyinstaller", "pyinstaller-hooks-contrib"} <= names, names)
        self.assertFalse({"pyside6-fluent-widgets", "pysidesix-frameless-window"} & names)
        for n, v, lic in self.report["packages"]:
            self.assertIn(f"{n} {v}", self.text)
            self.assertTrue(lic and lic != "not declared", n)
        self.assertIn(f"{md.version('pyinstaller')}: GPL-2.0-or-later with the bootloader exception", self.text)
        self.assertEqual(self.report["missing_texts"], [])
        self.assertTrue(self.report["python_licence"])
        for s in ("PYTHON SOFTWARE FOUNDATION LICENSE", "Additional Conditions for this Windows binary build",
                  LIC.PY_SECTION, "ISC License", "Cole Bemis", "LICENSE-3RD-PARTY",
                  "Version 3, 29 June 2007", "Version 2.1, February 1999", "HOW TO REPLACE THE QT LIBRARIES",
                  "under the GNU Lesser General Public License version 3", "The Qt Company"):
            self.assertIn(s, self.text)

    def test_the_head_says_not_for_distribution_with_every_reason(self):
        problems = LIC.distributable_problems(self.report)
        self.assertTrue(problems)
        head = self.text.split("== Qt and the GNU LGPL")[0]
        self.assertIn("NOT FOR DISTRIBUTION", head)
        for p in problems:
            self.assertIn(p, head)

    def test_today_only_the_users_items_and_the_qt_notices_are_open(self):
        """The engineering texts are complete; what is open is the user's or the Qt / Chromium generation."""
        problems = LIC.distributable_problems(self.report)
        for name, _ in decisions.GATES:
            self.assertEqual(sum(name in p for p in problems), 1, name)
        for rel in (LIC.QT_NOTICES, LIC.CHROMIUM_NOTICES):
            self.assertTrue(any(p.startswith(f"{rel} is missing") for p in problems), rel)
        for name in LIC.DRAFT_FILES:
            self.assertTrue(any(name in p and "DRAFT" in p for p in problems), name)
        rest = [p for p in problems if not any(k in p for k in [n for n, _ in decisions.GATES] + list(LIC.QT_HEADERS)
                                               + list(LIC.DRAFT_FILES))]
        allowed = ["the notices of React interface", f"{LIC.PYTHON_NOTICES} is pinned for Python"]   # environment
        self.assertEqual([p for p in rest if not any(a in p for a in allowed)], [])
        self.assertFalse({"qt", "chromium"} & set(self.report["have"]))
        self.assertTrue({"lgpl", "microsoft", "msbot", "numpy"} <= set(self.report["have"]))


class TestDistributableCheck(_Notices):
    def test_a_complete_build_with_every_decision_recorded_passes(self):
        rep = self.report()
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(rep), [])
            self.assertEqual(LIC.files_problems(GOOD_BUNDLE, rep), [])
        self.assertTrue({"qt", "chromium", "python", "lgpl"} <= set(rep["have"]))

    def test_a_bundled_qfluentwidgets_fails_the_check(self):
        try:
            fluent = md.distribution("PySide6-Fluent-Widgets")
        except md.PackageNotFoundError:
            fluent = None
        if fluent is not None:
            rep = self.report(distributions={**self.closure, "pyside6-fluent-widgets": fluent})
            self.assertEqual(rep["forbidden"], ["pyside6-fluent-widgets"])
            with all_recorded():
                self.assertEqual(len(LIC.distributable_problems(rep)), 1)
                self.assertIn("pyside6-fluent-widgets", LIC.distributable_problems(rep)[0])
        rep = self.report()
        for f in ("qfluentwidgets/__init__.pyc", "qfluentwidgets/_rc/resource.py",
                  "pyside6_fluent_widgets-1.11.3.dist-info/LICENSE", "qframelesswindow/windows/__init__.py",
                  "darkdetect/_windows_detect.py"):
            problems = LIC.files_problems(GOOD_BUNDLE + (f,), rep)
            self.assertEqual(len(problems), 1, f); self.assertIn("forbidden", problems[0])
        problems = LIC.files_problems(GOOD_BUNDLE, rep, modules=["msbot.ui.shell.host", "qfluentwidgets.components"])
        self.assertEqual(problems, ["forbidden module in a customer build (F-08): qfluentwidgets.components"])

    def test_a_missing_or_changed_required_text_fails_the_check(self):
        for name in ("LGPL-3.0.txt", "GPL-3.0.txt", "LGPL-2.1.txt"):
            (self.nd / name).unlink()
            rep = self.report()
            with all_recorded():
                self.assertTrue(any(name in p for p in LIC.distributable_problems(rep)), name)
            shutil.copy(LIC.NOTICES_DIR / name, self.nd / name)
        with (self.nd / "LGPL-3.0.txt").open("a", encoding="utf-8") as f:
            f.write("an edited licence\n")
        rep = self.report()
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(rep),
                             ["licence text: LGPL-3.0.txt differs from its pinned text (SHA-256)"])
        self.assertFalse({"lgpl", "qt"} & set(rep["have"]))
        problems = LIC.files_problems(GOOD_BUNDLE, rep)
        self.assertTrue(any(p.startswith("PySide6/Qt6Core.dll needs the notices of qt") for p in problems), problems)
        self.assertTrue(any(p.startswith("shiboken6/Shiboken.pyd needs the notices of lgpl") for p in problems))

    def test_a_dll_without_a_notice_fails_the_check(self):
        rep = self.report()
        unmapped = ("PySide6/Qt6VirtualKeyboard.dll",
                    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
                    "libssl-3-x64.dll", "libcrypto-3-x64.dll", "cv2/opencv_videoio_ffmpeg510_64.dll",
                    "PySide6/opengl32sw.dll", "PIL/_imagingft.cp314-win_amd64.pyd", "PySide6/Qt6Charts.dll",
                    "PySide6/Qt6Quick3D.dll", "PySide6/plugins/tls/qopensslbackend.dll",
                    "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.DLL", "somepkg/helper.dll",
                    "somepkg/tool.exe", "PySide6/qml/QtQuick/Controls/qtquickcontrols2plugin.dll")
        for f in unmapped:
            problems = LIC.files_problems(GOOD_BUNDLE + (f,), rep)
            self.assertEqual(len(problems), 1, (f, problems))
            self.assertTrue(problems[0].startswith(f"no notice covers {f}"))
        self.assertIn("GPL-only", LIC.binary_notice("PySide6/Qt6VirtualKeyboard.dll")[1])
        self.assertIn("PATH", LIC.binary_notice("libssl-3-x64.dll")[1])
        self.assertEqual(LIC.binary_notice("PySide6/Qt6WebEngineCore.dll")[0], ("qt", "chromium"))
        self.assertEqual(LIC.binary_notice("shiboken6/MSVCP140.dll")[0], ("microsoft",))
        self.assertEqual(LIC.binary_notice("_ssl.pyd")[0], ("python",))
        self.assertIsNone(LIC.binary_notice("numpy/x/_ssl.pyd")[1])                 # numpy's, not Python's
        self.assertEqual(LIC.binary_notice("numpy/x/_ssl.pyd")[0], ("numpy",))
        for keep in ("PySide6/resources/qtwebengine_resources.pak", "maps/x/title.png", "msbot/ui/web/assets/a.js"):
            self.assertEqual(LIC.files_problems(GOOD_BUNDLE + (keep,), rep), [], keep)   # not binaries

    def test_a_notice_a_binary_needs_must_be_in_the_report(self):
        rep = self.report(distributions={k: v for k, v in self.closure.items() if k != "pillow"})
        self.assertEqual(LIC.files_problems(GOOD_BUNDLE, rep),
                         ["PIL/_imaging.cp314-win_amd64.pyd needs the notices of pillow, which are missing"])

    def test_a_missing_or_mismatched_qt_or_chromium_notice_fails_the_check(self):
        for rel in (LIC.QT_NOTICES, LIC.CHROMIUM_NOTICES):
            text = (self.nd / rel).read_text(encoding="utf-8")
            (self.nd / rel).unlink()
            rep = self.report()
            with all_recorded():
                self.assertEqual(len(LIC.distributable_problems(rep)), 1, rel)
                self.assertIn(f"{rel} is missing", LIC.distributable_problems(rep)[0])
            key = "qt" if rel == LIC.QT_NOTICES else "chromium"
            self.assertNotIn(key, rep["have"])
            self.assertTrue(any(p.startswith("PySide6/Qt6WebEngineCore.dll needs the notices of")
                                for p in LIC.files_problems(GOOD_BUNDLE, rep)))
            (self.nd / rel).write_text(text.replace("Generated from:", "Made from"), encoding="utf-8")
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()),
                                 [f"{rel} does not say what it was generated from"])
            (self.nd / rel).write_text(text, encoding="utf-8")
        newer = {**self.VERSIONS, "Qt": "6.12.1", "PySide6": "6.12.1"}
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(self.report(versions=newer)),
                             [f"{LIC.QT_NOTICES} names Qt 6.12.0, the build ships 6.12.1",
                              f"{LIC.QT_NOTICES} names PySide6 6.12.0, the build ships 6.12.1"])
            unknown = {**self.VERSIONS, "PySide6-WebEngine": "6.13.0.150"}
            unknown.pop("Chromium")
            self.assertEqual(LIC.distributable_problems(self.report(versions=unknown)),
                             [f"{LIC.CHROMIUM_NOTICES} names PySide6-WebEngine 6.12.0.140, the build ships 6.13.0.150",
                              f"{LIC.CHROMIUM_NOTICES}: the build environment's Chromium version is unknown"])

    def test_the_installed_versions_name_the_measured_chromium(self):
        v = LIC.installed_versions()
        self.assertEqual(v.get("PySide6"), md.version("pyside6-essentials"))
        self.assertEqual(v.get("Qt"), v.get("PySide6"))                    # the PySide6 wheels carry their own Qt
        if v.get("PySide6-WebEngine") == "6.12.0.140":
            self.assertEqual(v["Chromium"], "140.0.7339.225")

    def test_a_missing_react_notices_file_fails_the_check(self):
        self.react.unlink()
        rep = self.report()
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(rep), ["the notices of React are missing"])
        problems = LIC.files_problems([f for f in GOOD_BUNDLE if not f.endswith("THIRD_PARTY_NOTICES.txt")],
                                      self.report())
        self.assertEqual(problems,
                         [f"the React interface's notices file is missing from the bundle: {LIC.REACT_NOTICES}"])
        extra = LIC.default_extra_files(web_ui=self.t / "web")
        self.assertIn(self.react, extra.values())
        self.assertEqual(LIC.default_extra_files()["React interface (msbot/ui/web): its npm packages"],
                         ROOT / LIC.REACT_NOTICES)

    def test_draft_end_user_terms_or_source_offer_fail_the_check(self):
        for name in LIC.DRAFT_FILES:
            shutil.copy(LIC.NOTICES_DIR / name, self.nd / name)
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()),
                                 [f"{name} is still the DRAFT placeholder: the user's text is needed"])
            (self.nd / name).unlink()
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()),
                                 [f"{name} is missing from release_build/notices"])
            (self.nd / name).write_text("final\n", encoding="utf-8")

    def test_pyside_python_parts_must_be_plain_files(self):
        rep = self.report()
        for pkg in ("PySide6", "shiboken6"):
            files = [f for f in GOOD_BUNDLE if f != f"{pkg}/__init__.py"]
            self.assertEqual(len(LIC.files_problems(files, rep)), 1, pkg)
            self.assertEqual(LIC.files_problems(files + [f"{pkg}/__init__.pyc"], rep), [], pkg)

    def test_the_bundle_check_walks_a_folder(self):
        root = self.t / "_internal"
        for f in GOOD_BUNDLE + ("PySide6/Qt6VirtualKeyboard.dll",):
            (root / f).parent.mkdir(parents=True, exist_ok=True); (root / f).write_bytes(b"x")
        problems = LIC.bundle_problems(root, self.report())
        self.assertEqual(len(problems), 1); self.assertIn("PySide6/Qt6VirtualKeyboard.dll", problems[0])

    def test_a_report_that_is_not_generated_is_refused(self):
        with all_recorded():
            self.assertEqual(len(LIC.distributable_problems({"packages": []})), 1)
            self.assertIn("lacks", LIC.distributable_problems({"packages": []})[0])
        self.assertTrue(LIC.files_problems(["PySide6/Qt6Core.dll"], {}))       # no notices known: refused


class TestDecisionGates(_Notices):
    def test_every_gate_is_open_on_this_branch(self):
        """No decision is recorded here: only the user records one, by a reviewed commit."""
        self.assertEqual([n for n, _ in decisions.open_gates()], [n for n, _ in decisions.GATES])
        self.assertEqual({n for n, _ in decisions.GATES},
                         {"F08_UI_LIBRARY_DECISION", "MAP_DATA_DISTRIBUTION_DECISION", "LGPL_SOURCE_DECISION",
                          "END_USER_TERMS_DECISION", "GAME_ASSET_DISTRIBUTION_DECISION"})
        for name, _ in decisions.GATES:
            self.assertIsNone(getattr(decisions, name), name)

    def test_each_gate_refuses_a_distributable_build_until_recorded(self):
        rep = self.report()
        for name, what in decisions.GATES:
            with all_recorded(), mock.patch.object(decisions, name, None):
                self.assertEqual(LIC.distributable_problems(rep),
                                 [f"unrecorded user decision: {what} (release_build/decisions.py {name} is None)"])
            with all_recorded(), mock.patch.object(decisions, name, "  "):
                self.assertEqual(len(LIC.distributable_problems(rep)), 1, name)
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(rep), [])

    def test_only_a_recorded_text_counts(self):
        for v in ("", "   ", 1, True, ["buy"]):
            self.assertFalse(decisions.f08_recorded(v), v)
            self.assertFalse(decisions.recorded("LGPL_SOURCE_DECISION", v), v)
        self.assertTrue(decisions.f08_recorded("removed from the customer build, 2026-12-10, abc1234"))
        with mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", None):
            self.assertFalse(decisions.f08_recorded())
        with mock.patch.object(decisions, "END_USER_TERMS_DECISION", "terms v1, 2026-12-10, reviewed by counsel"):
            self.assertTrue(decisions.recorded("END_USER_TERMS_DECISION"))
            self.assertNotIn("END_USER_TERMS_DECISION", [n for n, _ in decisions.open_gates()])
        with self.assertRaises(KeyError):
            decisions.recorded("NO_SUCH_DECISION")


class TestInstallerLicences(unittest.TestCase):
    """installer.iss, read as text (Inno Setup is not installed and never runs here)."""

    @classmethod
    def setUpClass(cls):
        cls.text = (LIC.NOTICES_DIR.parent / "installer.iss").read_text(encoding="utf-8")
        cls.sec = iss_sections(cls.text)
        cls.setup = dict(line.split("=", 1) for line in cls.sec["Setup"])
        cls.defines = dict(re.findall(r'^#define (\w+) "([^"]*)"', cls.text, re.M))

    def expand(self, s):
        for k, v in self.defines.items():
            s = s.replace("{#%s}" % k, v)
        return s.replace("{#AppVersion}", "1.2.3")

    def test_an_end_user_terms_page_and_a_third_party_summary_page(self):
        terms, summary = self.expand(self.setup["LicenseFile"]), self.expand(self.setup["InfoBeforeFile"])
        self.assertEqual((terms, summary), (r"notices\END_USER_TERMS.txt", r"notices\THIRD_PARTY_SUMMARY.txt"))
        for f in (terms, summary):
            self.assertTrue((LIC.NOTICES_DIR.parent / f.replace("\\", "/")).is_file(), f)
        text = (LIC.NOTICES_DIR / "THIRD_PARTY_SUMMARY.txt").read_text(encoding="utf-8")
        for s in ("LGPL-3.0", "REPLACING_QT.txt", "SOURCE_OFFER.txt", r"versions\<version>\licenses", "Microsoft"):
            self.assertIn(s, text)
        for f in (terms, summary):                       # shown by Inno Setup: plain ASCII, no encoding surprises
            (LIC.NOTICES_DIR.parent / f.replace("\\", "/")).read_bytes().decode("ascii")

    def test_a_distributable_installer_refuses_the_draft_terms(self):
        self.assertEqual(self.defines["DraftMarker"], LIC.DRAFT_MARKER)
        block = self.text.split("#ifdef Distributable", 2)[2].split("#endif\n#endif")[0]
        for s in ("FileOpen(AddBackslash(SourcePath) + TermsFile)", "#if TermsHandle == 0", "FileRead(TermsHandle)",
                  "#if Pos(DraftMarker, TermsFirstLine) > 0", "#error"):
            self.assertIn(s, block)
        first = (LIC.NOTICES_DIR / "END_USER_TERMS.txt").read_text(encoding="utf-8").split("\n")[0]
        self.assertIn(LIC.DRAFT_MARKER, first)            # so today a distributable compile stops

    def test_the_licence_texts_are_installed_with_each_version(self):
        files = [self.expand(f) for f in self.sec["Files"]]
        lic = [f for f in files if f.startswith(r'Source: "notices\*"')]
        self.assertEqual(len(lic), 1)
        self.assertIn(r'DestDir: "{app}\versions\1.2.3\licenses"', lic[0])
        self.assertIn("recursesubdirs", lic[0])
        for name in list(LIC.PINNED) + list(LIC.DRAFT_FILES) + list(LIC.OWN_TEXTS):
            self.assertTrue((LIC.NOTICES_DIR / name).is_file(), name)

    def test_still_per_user_and_writable_by_the_user(self):
        self.assertEqual(self.setup["PrivilegesRequired"], "lowest")
        self.assertNotIn("Permissions:", self.text)                # no ACL that would stop the Qt files' replacement


if __name__ == "__main__":
    unittest.main()
