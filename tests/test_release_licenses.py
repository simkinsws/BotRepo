"""Third-party licence notices and the F-08 flag (release_build/licenses.py, decisions.py; R3, 2026-12-06) - OFFLINE:
the installed packages' metadata only. Nothing is built, downloaded or installed."""
import ast
import sys
import unittest
from pathlib import Path
from unittest import mock

from msbot import release
from release_build import decisions, licenses as LIC

ROOT = release.SOURCE_ROOT
RUNTIME = sorted(list((ROOT / "msbot").rglob("*.py")) + list((ROOT / "rb8").glob("*.py")))


def third_party_imports():
    """Top-level names the runtime code imports that are neither the standard library nor the program itself."""
    out = set()
    for p in RUNTIME:
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
            for n in names:
                top = n.split(".")[0]
                if top not in sys.stdlib_module_names and top not in ("msbot", "rb8"):
                    out.add(top)
    return out


class Dist:
    """A stand-in distribution for the requirement filter."""
    def __init__(self, requires):
        self.requires = requires


class TestRuntimePackages(unittest.TestCase):
    def test_every_third_party_import_of_the_runtime_is_listed(self):
        used = third_party_imports()
        self.assertTrue({"cv2", "numpy", "PySide6", "qfluentwidgets", "PIL"} <= used, used)
        self.assertEqual(sorted(used - set(LIC.RUNTIME_IMPORTS)), [])

    def test_only_windows_requirements_join_the_closure(self):
        d = Dist(['numpy>=2; python_version >= "3.9"', 'pywin32 ; platform_system == "Windows"', "PySide6",
                  'pyobjc ; platform_system == "Darwin"', "scipy ; extra == 'full'", "darkdetect",
                  "x; sys_platform == 'win32'"])
        self.assertEqual(LIC._requires(d), ["pywin32", "PySide6", "darkdetect", "x"])

    def test_the_closure_holds_the_locked_runtime_packages(self):
        lock = {}
        for line in (ROOT / "requirements-ui-lock.txt").read_text(encoding="utf-8").splitlines():
            if "==" in line and not line.startswith("#"):
                n, v = line.split("==")
                lock[LIC.norm(n)] = v.strip()
        dists = LIC.runtime_distributions()
        for n in ("numpy", "opencv-python", "pillow", "pyside6-essentials", "shiboken6", "pyside6-fluent-widgets",
                  "pysidesix-frameless-window", "darkdetect", "pywin32"):
            self.assertIn(n, dists)
            self.assertEqual(dists[n].version, lock[n], n)


class TestNotices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text, cls.report = LIC.generate("0.1.0", f08_recorded=False, extra_files=LIC.default_extra_files())

    def test_every_package_with_its_licence_and_texts(self):
        names = {LIC.norm(n) for n, _, _ in self.report["packages"]}
        self.assertTrue({"numpy", "opencv-python", "pillow", "pyside6-essentials", "pyside6-fluent-widgets"} <= names)
        for n, v, lic in self.report["packages"]:
            self.assertIn(f"{n} {v}", self.text)
            self.assertTrue(lic and lic != "not declared", n)
        self.assertEqual(self.report["missing_texts"], [])                  # the LGPL-3.0 and GPL-3.0 texts are there
        self.assertTrue(self.report["python_licence"])
        self.assertIn("PYTHON SOFTWARE FOUNDATION LICENSE", self.text.upper())
        self.assertIn("ISC License", self.text)                             # the bundled Lucide icons
        self.assertIn("LICENSE-3RD-PARTY", self.text)                       # OpenCV's own third-party notices

    def test_the_gpl_ui_library_is_flagged_while_f08_is_unrecorded(self):
        self.assertTrue(self.report["gpl_ui_library"])
        self.assertIn("F-08, OPEN USER DECISION", self.text)
        self.assertIn("NOT FOR DISTRIBUTION", self.text)
        text, _ = LIC.generate("0.1.0", f08_recorded=True)
        self.assertNotIn("NOT FOR DISTRIBUTION", text)

    def test_missing_texts_or_build_tool_notices_block_a_distributable_build(self):
        self.assertEqual(LIC.distributable_problems({**self.report, "build_tools_missing": []}), [])
        bad = {**self.report, "missing_texts": ["LGPL-3.0"], "build_tools_missing": ["pyinstaller"],
               "python_licence": False}
        self.assertEqual(len(LIC.distributable_problems(bad)), 3)
        with mock.patch.dict(LIC.REQUIRED_TEXTS, {"X-1.0": "A LICENCE TEXT THAT IS NOT INSTALLED"}):
            _, rep = LIC.generate("0.1.0", f08_recorded=False, distributions={}, build_tools=())
        self.assertIn("X-1.0", rep["missing_texts"])


class TestF08Flag(unittest.TestCase):
    def test_only_a_recorded_text_counts(self):
        for v in ("", "   ", 1, True, ["buy"]):
            self.assertFalse(decisions.f08_recorded(v), v)
        self.assertTrue(decisions.f08_recorded("commercial licence bought, 2026-12-10, order 123"))
        with mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", None):
            self.assertFalse(decisions.f08_recorded())              # unrecorded: the default on this branch
        with mock.patch.object(decisions, "F08_UI_LIBRARY_DECISION", "replace the controls, 2026-12-10, abc1234"):
            self.assertTrue(decisions.f08_recorded())


if __name__ == "__main__":
    unittest.main()
