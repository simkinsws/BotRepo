"""Third-party licence notices, the licence checks of a customer build, the user's decision gates and the LGPL
source manifest (release_build/licenses.py, decisions.py, lgpl_sources.py, installer.iss; R3 2026-12-06, licence
compliance 2026-12-07) - OFFLINE: the installed packages' metadata, the pinned texts, fake file lists, small archives
made here and a fake network. Nothing is built, downloaded or installed."""
import ast
import hashlib
import importlib.metadata as md
import io
import json
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from msbot import release
from release_build import decisions, lgpl_sources as SRC, licenses as LIC
from tests.test_release_build import iss_sections

ROOT = release.SOURCE_ROOT
RUNTIME = sorted(list((ROOT / "msbot").rglob("*.py")) + list((ROOT / "rb8").glob("*.py")))
DEVELOPER_UI = ("msbot/ui/modern/",)          # the developer interface: never ships (bundle_manifest bans it)
RECORDED = "decided, 2026-12-10, ref"
CONTACT = "nir.simkin@gmail.com"                  # the owner's public contact (2026-12-10)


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
# files. Never Windows' own Universal C Runtime (ucrtbase.dll, api-ms-win-*.dll: bundle_manifest.OS_FILES).
GOOD_BUNDLE = (
    "python314.dll", "python3.dll", "_ssl.pyd", "libssl-3.dll", "libcrypto-3.dll", "libffi-8.dll", "VCRUNTIME140.dll",
    "base_library.zip",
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
    VERSIONS = {"Qt": "6.12.1", "PySide6": "6.12.1", "shiboken6": "6.12.1", "PySide6-WebEngine": "6.12.1.140",
                "Chromium": "140.0.7339.264"}

    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.nd = self.t / "notices"
        shutil.copytree(LIC.NOTICES_DIR, self.nd)
        for name in LIC.DRAFT_FILES:
            (self.nd / name).write_text(f"The user's final {name}.\n", encoding="utf-8")
        (self.nd / "qt").mkdir(exist_ok=True)
        (self.nd / LIC.QT_NOTICES).write_text("Qt version: 6.12.1\nPySide6 version: 6.12.1\nGenerated from: "
                                              "qt_attribution.json of the Qt 6.12.1 sources\n\nzlib ...\n", "utf-8")
        (self.nd / LIC.CHROMIUM_NOTICES).write_text("PySide6-WebEngine version: 6.12.1.140\nChromium version: "
                                                    "140.0.7339.264\nGenerated from: tools/licenses/licenses.py "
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

    def test_the_owners_texts_are_final_and_the_instructions_exist(self):
        """Owner, 2026-12-10: the end-user terms are approved for release preparation (END_USER_TERMS_DECISION) and
        both texts carry the owner's details, so neither refuses a distributable build any more."""
        self.assertEqual(LIC.draft_problems(), [])
        terms = (LIC.NOTICES_DIR / "END_USER_TERMS.txt").read_text(encoding="utf-8")
        self.assertEqual(terms.split("\n")[0], "MS Farm Bot - END-USER TERMS")   # installer.iss reads the first line
        flat = " ".join(terms.split())
        for fact in ("Effective date: the date version 0.1.5 is first published.", 'between you and Nir ("we", "us")',
                     "governed by the law of Israel", "is limited to the greater of the amount you paid us for the "
                     "Program in the twelve months before the claim and 50 US dollars, subject to applicable law.",
                     f"Questions and requests about your data: {CONTACT}.", f"Contact: {CONTACT}"):
            self.assertIn(fact, flat)
        qt = (LIC.NOTICES_DIR / "REPLACING_QT.txt").read_text(encoding="utf-8")
        for fact in (r"versions\<version>", r"_internal\PySide6\Qt6*.dll", "QtWebEngineProcess.exe", "shiboken6",
                     "does not check the Qt files' hashes", "SOURCE_OFFER.txt", "Visual C++ 2022", "Qt 6.12.1",
                     "LGPL-3.0 section 4", "LGPL-2.1 section 6", "reverse\nengineering MS Farm Bot for debugging",
                     "Qt WebEngine 6.140.0,", "Chromium 140.0.7339.264"):
            self.assertIn(fact, qt)

    def test_the_draft_end_user_terms_carry_what_the_licences_require(self):
        terms = (LIC.NOTICES_DIR / "END_USER_TERMS.txt").read_text(encoding="utf-8")
        flat = " ".join(terms.split())
        for fact in ("Nothing in these terms restricts the rights those licences give you",
                     "reverse engineer the Program to debug such modifications", "REPLACING_QT.txt",
                     "SOURCE_OFFER.txt", "THIRD_PARTY_NOTICES.txt", "Microsoft Distributable Code",
                     "alter any copyright, trademark or patent notice", "malicious, deceptive or unlawful programs",
                     "one free trial of 60 minutes", "no payment is requested", "Firebase",
                     "does not save screen recordings, frames or screenshots to disk",
                     "your email address, your account identifier, when your trial started and your account role",
                     "terms of service", "without warranty of any kind", "LIMITATION OF LIABILITY", "TERMINATION",
                     "closed source", "This section is the Program's privacy notice",
                     "kept in memory only and is never saved", "github.com", "ntfy.sh",
                     "downloaded and installed only after you confirm it", "with both map names", "why a run stopped",
                     "log files", "kept by your email address even if your account is deleted",
                     "when you signed up and last signed in", "Microsoft's trademarks in the names of programs"):
            self.assertIn(fact, flat)
        left = set(LIC.PLACEHOLDER.findall(terms))            # only the owner's facts are left while it is a DRAFT
        if terms.split("\n")[0] == LIC.DRAFT_MARKER:
            self.assertEqual(left, {"<OWNER_NAME>", "<CONTACT>", "<GOVERNING_LAW>", "<EFFECTIVE_DATE>",
                                    "<LIABILITY_CAP>"})
        else:                                                   # approved: nothing left, no review notes
            self.assertEqual(left, set()); self.assertNotIn("Review notes", terms)
        self.assertNotIn("reverse engineer", flat.split("3. THIRD-PARTY")[0])    # no reverse-engineering ban

    def test_the_source_offer_names_every_pinned_archive_and_both_ways(self):
        offer = (LIC.NOTICES_DIR / "SOURCE_OFFER.txt").read_text(encoding="utf-8")
        flat = " ".join(offer.split())
        self.assertNotIn(LIC.DRAFT_MARKER, offer)
        for s in SRC.SOURCES:
            self.assertIn(s.archive, offer); self.assertIn(s.sha256, offer)
        self.assertEqual(LIC.PLACEHOLDER.findall(offer), [])
        for fact in ("from the same place as the installer", "at least three years", "Written offer", CONTACT,
                     "free of charge", "no more than our cost of physically performing that distribution",
                     "Chromium 140.0.7339.264", "FFmpeg", "LGPL-2.1.txt", "LGPL-3.0.txt", "REPLACING_QT.txt",
                     "its own source code is not offered"):
            self.assertIn(fact, flat)
        offer.encode("ascii")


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
        with mock.patch.object(decisions, "END_USER_TERMS_DECISION", None):     # one open gate
            text, report = LIC.generate("0.1.0", extra_files=LIC.default_extra_files())
            problems = LIC.distributable_problems(report)
        self.assertTrue(problems)
        head = text.split("== Qt and the GNU LGPL")[0]
        self.assertIn("NOT FOR DISTRIBUTION", head)
        for p in problems:
            self.assertIn(p, head)
        today = self.text.split("== Qt and the GNU LGPL")[0]                    # the mark follows the problems
        self.assertEqual("NOT FOR DISTRIBUTION" in today, bool(LIC.distributable_problems(self.report)))

    def test_the_update_packager_reuses_the_same_decision_problems_and_head(self):
        """INV-46 (2026-12-10): decision_problems() is the decision part of distributable_problems(), and the notices'
        head is NOT_DISTRIBUTABLE_HEAD, which the update packager looks for."""
        problems = LIC.distributable_problems(self.report)
        self.assertEqual(LIC.decision_problems(), [p for p in problems if p.startswith("unrecorded user decision")])
        self.assertEqual(len(LIC.decision_problems()), len(decisions.open_gates()))
        self.assertEqual(problems[-len(LIC.decision_problems()):] if LIC.decision_problems() else [],
                         LIC.decision_problems())
        self.assertEqual(LIC.NOT_DISTRIBUTABLE_HEAD in self.text.split("== Qt and the GNU LGPL")[0], bool(problems))
        with mock.patch.multiple(decisions, **{name: "TEST ONLY" for name, _ in decisions.GATES}):
            self.assertEqual(LIC.decision_problems(), [])

    def test_the_distribution_check_of_shipped_files(self):
        record = LIC.distributable_record("0.1.5").encode("utf-8")
        with mock.patch.multiple(decisions, **{name: "TEST ONLY" for name, _ in decisions.GATES}):
            self.assertEqual(LIC.shipped_distribution_problems({LIC.DISTRIBUTABLE_RECORD: record,
                                                                LIC.NOTICES_FILE: b"notices"}, "0.1.5"), [])
            self.assertEqual(LIC.shipped_distribution_problems({LIC.DISTRIBUTABLE_RECORD: lambda: record.replace(
                b"\n", b"\r\n")}, "0.1.5"), [])                                       # a CRLF checkout is the same
            for files, why in (({}, "is missing"),
                               ({LIC.DISTRIBUTABLE_RECORD: record}, None),
                               ({LIC.DISTRIBUTABLE_RECORD: LIC.distributable_record("0.1.4").encode()},
                                "of version 0.1.5"),
                               ({LIC.DISTRIBUTABLE_RECORD: record,
                                 LIC.NOTICES_FILE: LIC.NOT_DISTRIBUTABLE_HEAD.encode()}, "says NOT FOR DISTRIBUTION")):
                problems = LIC.shipped_distribution_problems(files, "0.1.5")
                if why is None:
                    self.assertEqual(problems, [])
                else:
                    self.assertEqual(len(problems), 1, problems); self.assertIn(why, problems[0])
        with mock.patch.object(decisions, "GAME_ASSET_DISTRIBUTION_DECISION", None):
            self.assertTrue(any("GAME_ASSET_DISTRIBUTION_DECISION is None" in p for p in
                                LIC.shipped_distribution_problems({LIC.DISTRIBUTABLE_RECORD: record}, "0.1.5")))

    def test_nothing_but_the_environment_is_open(self):
        """The engineering texts are complete and the Qt notices and Chromium credits exact (INV-50: generated from the
        verified source archives); the owner recorded every gate and filled in the texts (2026-12-10)."""
        problems = LIC.distributable_problems(self.report)
        for name, _ in decisions.GATES:
            self.assertEqual(sum(name in p for p in problems), 0 if decisions.recorded(name) else 1, name)
        self.assertEqual([p for p in problems if LIC.QT_NOTICES in p], [])
        if self.report["packages"] and LIC.installed_versions().get("Chromium") == "140.0.7339.264":
            self.assertEqual([p for p in problems if LIC.CHROMIUM_NOTICES in p], [])  # the same Chromium, exact
        self.assertEqual([p for p in problems if "lgpl_sources" in p], [])         # the manifest matches this venv
        for name in LIC.DRAFT_FILES:
            self.assertEqual(sum(name in p for p in problems), 0, name)
        rest = [p for p in problems if not any(k in p for k in [n for n, _ in decisions.GATES] + list(LIC.QT_HEADERS)
                                               + list(LIC.DRAFT_FILES))]
        allowed = ["the notices of React interface", f"{LIC.PYTHON_NOTICES} is pinned for Python"]   # environment
        self.assertEqual([p for p in rest if not any(a in p for a in allowed)], [])
        self.assertIn("qt", self.report["have"]); self.assertIn("chromium", self.report["have"])      # INV-50: exact
        self.assertTrue({"lgpl", "microsoft", "msbot", "numpy"} <= set(self.report["have"]))
        head = self.text.split("== Qt and the GNU LGPL")[0]
        self.assertEqual(head.count(decisions.OWNER_MANAGED_LABEL), 0)          # recorded (preparation only)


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
                    "somepkg/tool.exe", "PySide6/qml/QtQuick/Controls/qtquickcontrols2plugin.dll",
                    "ucrtbase.dll", "api-ms-win-crt-heap-l1-1-0.dll", "PySide6/api-ms-win-core-synch-l1-2-0.dll")
        for f in unmapped:
            problems = LIC.files_problems(GOOD_BUNDLE + (f,), rep)
            self.assertEqual(len(problems), 1, (f, problems))
            self.assertTrue(problems[0].startswith(f"no notice covers {f}"))
        self.assertIn("GPL-only", LIC.binary_notice("PySide6/Qt6VirtualKeyboard.dll")[1])
        self.assertIn("PATH", LIC.binary_notice("libssl-3-x64.dll")[1])
        self.assertEqual(LIC.binary_notice("PySide6/Qt6WebEngineCore.dll")[0], ("qt", "chromium"))
        self.assertEqual(LIC.binary_notice("shiboken6/MSVCP140.dll")[0], ("microsoft",))
        self.assertEqual(LIC.binary_notice("VCRUNTIME140_1.dll")[0], ("microsoft",))
        for f in ("ucrtbase.dll", "numpy.libs/API-MS-WIN-CRT-RUNTIME-L1-1-0.DLL"):     # Windows' own: never bundled
            self.assertIn("Windows 10+ system component", LIC.binary_notice(f)[1], f)
            self.assertIn("OS_FILES", LIC.binary_notice(f)[1], f)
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
        manifest = "the LGPL source manifest (release_build/lgpl_sources.py) is pinned for"
        newer = {**self.VERSIONS, "Qt": "6.12.2", "PySide6": "6.12.2"}
        with all_recorded():
            self.assertEqual(LIC.distributable_problems(self.report(versions=newer)),
                             [f"{LIC.QT_NOTICES} names Qt 6.12.1, the build ships 6.12.2",
                              f"{LIC.QT_NOTICES} names PySide6 6.12.1, the build ships 6.12.2",
                              f"{manifest} Qt 6.12.1, the build ships 6.12.2: pin the matching source archives",
                              f"{manifest} PySide6 6.12.1, the build ships 6.12.2: pin the matching source archives"])
            unknown = {**self.VERSIONS, "PySide6-WebEngine": "6.13.0.150"}
            unknown.pop("Chromium")
            self.assertEqual(LIC.distributable_problems(self.report(versions=unknown)),
                             [f"{LIC.CHROMIUM_NOTICES} names PySide6-WebEngine 6.12.1.140, the build ships 6.13.0.150",
                              f"{LIC.CHROMIUM_NOTICES}: the build environment's Chromium version is unknown",
                              f"{manifest} PySide6-WebEngine 6.12.1.140, the build ships 6.13.0.150: pin the matching "
                              "source archives",
                              f"{manifest} Chromium 140.0.7339.264; the build environment's Chromium version is "
                              "unknown"])

    def test_the_installed_versions_name_the_measured_chromium(self):
        v = LIC.installed_versions()
        self.assertEqual(v.get("PySide6"), md.version("pyside6-essentials"))
        self.assertEqual(v.get("Qt"), v.get("PySide6"))                    # the PySide6 wheels carry their own Qt
        if v.get("PySide6-WebEngine") == "6.12.1.140":
            self.assertEqual(v["Chromium"], "140.0.7339.264")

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
        draft = {"END_USER_TERMS.txt": (LIC.DRAFT_MARKER + "\n\nTerms. Contact: <CONTACT>\n",
                                        "END_USER_TERMS.txt is still the DRAFT placeholder: the user's text is needed"),
                 "SOURCE_OFFER.txt": ("Offer. Ask:\n    <CONTACT>\n",
                                      "SOURCE_OFFER.txt still has the owner's placeholders to fill in: <CONTACT>")}
        for name in LIC.DRAFT_FILES:
            shutil.copy(LIC.NOTICES_DIR / name, self.nd / name)             # the owner's final text (2026-12-10)
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()), [], name)
            (self.nd / name).write_text(draft[name][0], encoding="utf-8")   # a draft still refuses
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()), [draft[name][1]])
            (self.nd / name).write_text("Final text. Ask <CONTACT> or <OWNER_NAME>.\n", encoding="utf-8")
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()),
                                 [f"{name} still has the owner's placeholders to fill in: <CONTACT>, <OWNER_NAME>"])
            (self.nd / name).write_text("Final text, versions\\<version>\\licenses, a <b> tag.\n", encoding="utf-8")
            with all_recorded():
                self.assertEqual(LIC.distributable_problems(self.report()), [], name)   # not placeholders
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
    def test_the_users_decisions_as_recorded(self):
        """F-08 (React only) and the LGPL route (2026-12-07); the end-user terms, map data and game images (owner,
        2026-12-10; publication confirmed and approved 2026-12-11, O-7 / O-8): the owner's decision, the rights NOT
        verified, never a legal verification."""
        self.assertEqual({n for n, _ in decisions.GATES},
                         {"F08_UI_LIBRARY_DECISION", "MAP_DATA_DISTRIBUTION_DECISION", "LGPL_SOURCE_DECISION",
                          "END_USER_TERMS_DECISION", "GAME_ASSET_DISTRIBUTION_DECISION"})
        for name, words in (("F08_UI_LIBRARY_DECISION", ("React is the only customer-facing UI", "QFluentWidgets",
                                                          "Classic", "removed", "2026-12-07")),
                            ("LGPL_SOURCE_DECISION", ("LGPL route", "no paid commercial licence", "own source closed",
                                                      "same place as the installer", "at least three years",
                                                      "2026-12-07"))):
            self.assertTrue(decisions.recorded(name), name)
            for w in words:
                self.assertIn(w, getattr(decisions, name), (name, w))
        self.assertEqual(decisions.open_gates(), [])
        for name in decisions.OWNER_MANAGED:                                # never a claim that a right was verified
            text = getattr(decisions, name)
            for w in ("Publication approved", "GitHub Releases", "closed beta", "O-7", "O-8",
                      "not an independent legal verification", "Rights NOT verified",
                      "no permission from the game publisher", "Owner (Nir), 2026-12-11"):
                self.assertIn(w, text, (name, w))
            self.assertEqual(text.count("verified"), 1, name)               # only "NOT verified"
        terms = decisions.END_USER_TERMS_DECISION
        for w in ("approved by the owner (Nir) on 2026-12-10 for release preparation", "governing law Israel",
                  "first published", "no legal review is claimed"):
            self.assertIn(w, terms)

    def test_owner_managed_gates_stay_closed_and_say_not_verified(self):
        self.assertEqual(set(decisions.OWNER_MANAGED),
                         {"GAME_ASSET_DISTRIBUTION_DECISION", "MAP_DATA_DISTRIBUTION_DECISION"})
        self.assertEqual(decisions.OWNER_MANAGED_LABEL, "owner-managed, not verified")
        st = ExitStack(); self.addCleanup(st.close)                       # their status note while open
        for name in decisions.OWNER_MANAGED:
            st.enter_context(mock.patch.object(decisions, name, None))
        gates = dict(decisions.open_gates())
        for name, (words, date) in decisions.OWNER_MANAGED.items():
            self.assertIn(name, dict(decisions.GATES)); self.assertFalse(decisions.recorded(name))
            self.assertEqual(date, "2026-12-07"); self.assertIn("the owner handles these personally", words)
            self.assertIn(f"[owner-managed, not verified: {words.rstrip('.')}, {date}]", gates[name])
            self.assertNotIn("verified", words)                         # never claims a verified right
        self.assertNotIn("owner-managed", decisions.describe("END_USER_TERMS_DECISION"))
        with mock.patch.object(decisions, "MAP_DATA_DISTRIBUTION_DECISION", "rights established, 2026-12-20, ref"):
            self.assertNotIn("MAP_DATA_DISTRIBUTION_DECISION", dict(decisions.open_gates()))   # recorded = resolved
        problems = LIC.distributable_problems(self.report())
        self.assertEqual(sum(decisions.OWNER_MANAGED_LABEL in p for p in problems), 2)

    def test_each_gate_refuses_a_distributable_build_until_recorded(self):
        rep = self.report()
        for name, _ in decisions.GATES:
            with all_recorded(), mock.patch.object(decisions, name, None):
                self.assertEqual(LIC.distributable_problems(rep),
                                 [f"unrecorded user decision: {decisions.describe(name)} (release_build/decisions.py "
                                  f"{name} is None)"])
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
        self.assertNotIn(LIC.DRAFT_MARKER, first)         # approved 2026-12-10: a distributable compile reads them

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


# ------------------------------------------------------------------------------------- the LGPL source manifest
def make_tar(path, top, files):
    """A .tar.xz with `files` {relative path: text} under the folder `top`."""
    with tarfile.open(path, "w:xz") as t:
        for rel, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(f"{top}/{rel}"); info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return path


class FakeNet:
    """urllib's urlopen for lgpl_sources: {url: bytes}; HEAD answers Content-Length. Records the URLs asked."""

    def __init__(self, pages):
        self.pages, self.asked = dict(pages), []

    def __call__(self, url, method="GET", timeout=None):
        self.asked.append((method, url))
        if url not in self.pages:
            raise OSError(f"404 {url}")
        body = self.pages[url]
        r = io.BytesIO(b"" if method == "HEAD" else body)
        r.headers = {"Content-Length": str(len(body))}
        return _Ctx(r)


class _Ctx:
    def __init__(self, r):
        self.r = r

    def __enter__(self):
        return self.r

    def __exit__(self, *a):
        return False


def fake_source(key, data, md5sums=True):
    url = f"https://download.qt.io/official_releases/x/{key}.tar.xz"
    return SRC.Source(key, "1.0", hashlib.sha256(data).hexdigest(), (url,),
                      "https://download.qt.io/official_releases/x/md5sums.txt" if md5sums else "", "v1.0", "test")


def published(sources, payloads, md5=True):
    pages = {}
    for s, data in zip(sources, payloads):
        pages[s.urls[0]] = data
        pages[s.urls[0] + ".sha256"] = f"{hashlib.sha256(data).hexdigest()}  {s.archive}\n".encode()
    if md5:
        pages["https://download.qt.io/official_releases/x/md5sums.txt"] = "".join(
            f"{hashlib.md5(d).hexdigest()}  {s.archive}\n" for s, d in zip(sources, payloads)).encode()
    return pages


class TestSourceManifest(unittest.TestCase):
    def test_the_manifest_matches_this_build_environment(self):
        """Fails when the venv's Qt / PySide6 / WebEngine change: pin the matching archives (and regenerate the
        notices) in the same change."""
        self.assertEqual(SRC.manifest_problems(LIC.installed_versions()), [])
        self.assertEqual(SRC.BUILT_FOR["Chromium"], LIC.CHROMIUM_OF_WEBENGINE[SRC.BUILT_FOR["PySide6-WebEngine"]])
        self.assertEqual(SRC.BY_KEY["qtwebengine"].version, "6.140.0")             # the Chromium .264 release
        problems = SRC.manifest_problems({**SRC.BUILT_FOR, "Qt": "6.12.2", "Chromium": None})
        self.assertEqual(len(problems), 2)
        self.assertIn("pinned for Qt 6.12.1, the build ships 6.12.2", problems[0])
        self.assertIn("Chromium version is unknown", problems[1])

    def test_every_pin_is_an_official_archive_with_its_published_checksum(self):
        names = [s.archive for s in SRC.SOURCES]
        self.assertEqual(len(names), len(set(names)))
        for s in SRC.SOURCES:
            self.assertRegex(s.sha256, r"^[0-9a-f]{64}$")
            self.assertTrue(s.archive.endswith(".tar.xz") and s.archive.startswith(s.key + "-everywhere-src-"), s)
            for u in s.urls:
                self.assertTrue(u.startswith("https://download.qt.io/") and u.endswith("/" + s.archive), u)
            self.assertIn(s.version, s.archive)
        self.assertEqual({s.key for s in SRC.SOURCES},
                         {"qtbase", "qtdeclarative", "qtsvg", "qtimageformats", "qtpositioning", "qtwebchannel",
                          "qttranslations", "qtwebengine", "pyside-setup"})

    def test_every_allowed_qt_binary_and_lgpl_wheel_has_its_source(self):
        self.assertEqual(set(SRC.QT_MODULE_SOURCE), set(LIC.QT_LGPL_MODULES) | {"WebEngineCore"})
        self.assertEqual(set(SRC.QT_PLUGIN_SOURCE), set(LIC.QT_PLUGINS))
        for key in list(SRC.QT_MODULE_SOURCE.values()) + list(SRC.QT_PLUGIN_SOURCE.values()):
            self.assertIn(key, SRC.BY_KEY)
        for wheel, keys in SRC.LGPL_WHEELS.items():
            for key in keys or ():
                self.assertIn(key, SRC.BY_KEY, wheel)
        lgpl = {n for n, d in LIC.runtime_distributions().items() if "LGPL" in LIC.declared_licence(d)}
        self.assertTrue({"pyside6-essentials", "pyside6-webengine", "shiboken6"} <= lgpl, lgpl)
        self.assertEqual(SRC.wheel_problems(lgpl), [])
        self.assertEqual(SRC.wheel_problems({"somelgpl"}),
                         ["somelgpl is an LGPL distribution with no pinned source (release_build/lgpl_sources.py "
                          "LGPL_WHEELS)"])


class TestFetchAndCheck(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.data = [b"qt source " * 1000, b"pyside source " * 700]
        self.sources = (fake_source("qtbase-everywhere-src-1.0", self.data[0]),
                        fake_source("pyside-setup-everywhere-src-1.0", self.data[1], md5sums=False))

    def test_fetch_downloads_verifies_and_writes_the_published_folder(self):
        net, lines = FakeNet(published(self.sources, self.data)), []
        dest = SRC.fetch(self.t / "out", opener=net, out=lines.append, sources=self.sources)
        for s, d in zip(self.sources, self.data):
            self.assertEqual((dest / s.archive).read_bytes(), d)
        self.assertEqual((dest / "SHA256SUMS.txt").read_bytes(),          # exact bytes, LF: sha256sum -c can read it
                         "".join(f"{s.sha256}  {s.archive}\n" for s in self.sources).encode("utf-8"))
        self.assertIn(self.sources[0].sha256, (dest / "README.txt").read_text("utf-8"))
        self.assertEqual(sorted(p.name for p in dest.iterdir()),
                         sorted([s.archive for s in self.sources] + ["SHA256SUMS.txt", "README.txt"]))
        gets = len([a for a in net.asked if a[1] in (s.urls[0] for s in self.sources)])
        SRC.fetch(dest, opener=net, out=lines.append, sources=self.sources)          # verified files are kept
        self.assertEqual(len([a for a in net.asked if a[1] in (s.urls[0] for s in self.sources)]), gets)

    def test_a_wrong_download_or_publication_is_refused_and_nothing_is_kept(self):
        pages = published(self.sources, self.data)
        pages[self.sources[0].urls[0]] = b"tampered"                     # the download differs from the pin
        with self.assertRaises(SRC.SourceError):
            SRC.fetch(self.t / "a", opener=FakeNet(pages), out=lambda *_: None, sources=self.sources)
        self.assertEqual(list((self.t / "a").iterdir()), [])
        pages = published(self.sources, self.data)
        pages[self.sources[0].urls[0] + ".sha256"] = f"{'0' * 64}  {self.sources[0].archive}\n".encode()
        net = FakeNet(pages)
        with self.assertRaises(SRC.SourceError):                         # refused before downloading
            SRC.fetch(self.t / "b", opener=net, out=lambda *_: None, sources=self.sources)
        self.assertNotIn(("GET", self.sources[0].urls[0]), net.asked)
        pages = published(self.sources, self.data)
        pages["https://download.qt.io/official_releases/x/md5sums.txt"] = f"{'0' * 32}  {self.sources[0].archive}\n".encode()
        with self.assertRaises(SRC.SourceError):                         # Qt's own md5sums.txt disagrees
            SRC.fetch(self.t / "c", opener=FakeNet(pages), out=lambda *_: None, sources=self.sources)
        self.assertEqual(list((self.t / "c").iterdir()), [])

    def test_fetch_refuses_a_folder_inside_the_checkout(self):
        net = FakeNet(published(self.sources, self.data))
        with self.assertRaises(SRC.SourceError):
            SRC.fetch(ROOT / "release_build" / "sources_here", opener=net, out=lambda *_: None, sources=self.sources)
        self.assertFalse((ROOT / "release_build" / "sources_here").exists()); self.assertEqual(net.asked, [])

    def test_check_heads_every_pinned_archive_and_compares_the_published_checksums(self):
        pages = {}                                                          # only HEAD and the checksums
        for s in SRC.SOURCES:
            pages[s.urls[0]] = b"x" * 10
            pages[s.urls[0] + ".sha256"] = f"{s.sha256}  {s.archive}\n".encode()
            if s.md5sums:
                pages.setdefault(s.md5sums, b"")
                pages[s.md5sums] += f"{'a' * 32}  {s.archive}\n".encode()
        net, lines = FakeNet(pages), []
        self.assertEqual(SRC.check(opener=net, out=lines.append), [])
        self.assertEqual(len(lines), len(SRC.SOURCES))
        self.assertFalse([a for a in net.asked if a[0] == "GET" and a[1] in [s.urls[0] for s in SRC.SOURCES]])
        pages[SRC.SOURCES[0].urls[0] + ".sha256"] = f"{'1' * 64}  {SRC.SOURCES[0].archive}\n".encode()
        self.assertEqual(len(SRC.check(opener=FakeNet(pages), out=lambda *_: None)), 1)


class TestNoticeGenerators(unittest.TestCase):
    """The generators read only text out of archives (nothing is extracted or run) and never invent a text."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)

    def qt_tar(self, extra=None):
        attribution = [{"Id": "zlib", "Name": "zlib", "QDocModule": "qtcore", "License": "zlib License",
                        "LicenseId": "Zlib", "LicenseFile": "LICENSE", "Copyright": "(C) Jean-loup Gailly",
                        "Version": "1.3"},
                       {"Id": "md4", "Name": "MD4", "QDocModule": "qtcore", "License": "Public Domain",
                        "LicenseId": "CC0-1.0", "Copyright": ["Written by\tSolar Designer"]},
                       {"Id": "demo", "Name": "Demo icons", "QDocModule": "qtcore", "QtParts": ["examples"],
                        "LicenseId": "MIT", "License": "MIT"},
                       {"Id": "sqlite", "Name": "SQLite", "QDocModule": "qtsql", "LicenseId": "blessing",
                        "License": "Public Domain"}]
        files = {"src/3rdparty/zlib/qt_attribution.json": json.dumps(attribution).replace("Written by\\t",
                                                                                          "Written by\t"),
                 "src/3rdparty/zlib/LICENSE": "zlib licence text\n", "LICENSES/CC0-1.0.txt": "CC0 text\n",
                 ".cmake.conf": 'set(QT_REPO_MODULE_VERSION "6.12.1")\n', "src/corelib/qstring.cpp": "code"}
        files.update(extra or {})
        return SRC.TarArchive(make_tar(self.t / "qtbase.tar.xz", "qtbase-everywhere-src-6.12.1", files),
                              SRC._qt_wanted, "qtbase-everywhere-src-6.12.1.tar.xz")

    def test_qt_notices_come_from_the_attributions_of_the_shipped_modules(self):
        text = SRC.qt_notices([self.qt_tar()], "test archives")
        self.assertEqual(LIC.HEADER.match(text.split("\n")[0]).groups(), ("Qt", "6.12.1"))
        self.assertIn("PySide6 version: 6.12.1\n", text); self.assertIn("Generated from: test archives\n", text)
        self.assertIn("zlib licence text", text); self.assertIn("--- LICENSES/CC0-1.0.txt\nCC0 text", text)
        self.assertIn("Written by\tSolar Designer", text)                      # Qt's JSON has raw control characters
        self.assertIn("Components: 2", text)
        self.assertNotIn("Demo icons", text); self.assertNotIn("SQLite", text)  # examples; a module that never ships
        self.assertNotIn("qstring", text)

    def test_a_missing_licence_file_is_refused_not_invented(self):
        tar = self.qt_tar()
        tar._texts.pop("src/3rdparty/zlib/LICENSE"); tar._names.discard("src/3rdparty/zlib/LICENSE")
        with self.assertRaises(SRC.SourceError):
            SRC.qt_notices([tar], "test archives")
        with self.assertRaises(SRC.SourceError):
            SRC.qt_notices([SRC.TarArchive(make_tar(self.t / "x.tar.xz", "x", {"a.txt": "a"}), SRC._qt_wanted)], "x")

    def webengine_tar(self, version="140.0.7339.264"):
        root = SRC.CHROMIUM_ROOT
        major, minor, build, patch = version.split(".")
        files = {root + "LICENSE": "Chromium BSD\n",
                 root + "chrome/VERSION": f"MAJOR={major}\nMINOR={minor}\nBUILD={build}\nPATCH={patch}\n",
                 root + "third_party/ffmpeg/README.chromium": "Name: ffmpeg\nURL: https://ffmpeg.org\nLicense: "
                 "LGPL-2.1\nLicense File: COPYING.LGPLv2.1, /third_party/ffmpeg/LICENSE.md\nShipped: yes\n"
                 "Description:\nLicense File: not-a-field\n",
                 root + "third_party/ffmpeg/COPYING.LGPLv2.1": "LGPL 2.1 text\n",
                 root + "third_party/ffmpeg/LICENSE.md": "FFmpeg licence summary\n",
                 root + "third_party/two/README.chromium": "Name: one\nLicense: MIT\nLicense File: a/ONE_TERMS\n"
                 "------------------- DEPENDENCY DIVIDER -------------------\nName: two\nLicense: ISC\n"
                 "License File: TWO_TERMS\n",
                 root + "third_party/two/a/ONE_TERMS": "one terms\n", root + "third_party/two/TWO_TERMS": "two terms\n",
                 root + "third_party/hidden/README.chromium": "Name: hidden\nLicense File: LICENSE\nShipped: no\n",
                 root + "third_party/hidden/LICENSE": "hidden\n",
                 root + "third_party/nolic/README.chromium": "Name: nolic\nLicense File: NOT_SHIPPED\n",
                 root + "testing/thing/README.chromium": "Name: testthing\nLicense File: LICENSE\n",
                 root + "testing/thing/LICENSE": "test\n",
                 root + "third_party/gone/README.chromium": "Name: gone\nLicense: MIT\nLicense File: LICENSE\n"}
        return SRC.TarArchive(make_tar(self.t / f"we{version}.tar.xz", "qtwebengine-everywhere-src-6.140.0", files),
                              lambda rel: SRC._qt_wanted(rel) or rel.endswith("/README.chromium")
                              or rel == SRC.CHROMIUM_ROOT + "chrome/VERSION", "qtwebengine-everywhere-src-6.140.0")

    def test_exact_chromium_credits_from_the_qt_webengine_source(self):
        text = SRC.chromium_credits_from_source(self.webengine_tar())
        self.assertTrue(text.startswith("PySide6-WebEngine version: 6.12.1.140\nChromium version: 140.0.7339.264\n"))
        for s in ("Chromium BSD", "LGPL 2.1 text", "FFmpeg licence summary", "one terms", "two terms", "Components: 5",
                  "--- third_party/gone/LICENSE: named by the README.chromium, NOT in the Qt WebEngine source",
                  "Licence files named but not in the source: 1"):
            self.assertIn(s, text)                                   # a missing text is reported, never invented
        for s in ("hidden", "nolic", "testthing"):
            self.assertNotIn(s, text)
        with self.assertRaises(SRC.SourceError):                     # another Chromium than the build's
            SRC.chromium_credits_from_source(self.webengine_tar("140.0.7339.225"))

    def test_the_documentation_listing_is_labelled_and_refused_by_the_check(self):
        base = "https://doc.example/"
        listing = ('<title>Qt WebEngine Licensing | Qt WebEngine 6.140.0</title><table><tr class="odd topAlign">'
                   '<td class="tblName" translate="no"><p><a href="qtwebengine-3rdparty-ffmpeg.html">ffmpeg</a></p>'
                   '</td><td class="tblDescr"><p>lgpl-2.1, mit</p></td></tr></table>')
        detail = ('<div class="descr" id="details"><p><a href="https://git.ffmpeg.org/ffmpeg.git">Project Homepage</a>'
                  '</p><div class="pre"><pre class="cpp plain"><code class="text">FFmpeg &amp;lt;LGPL&amp;gt; '
                  'Ty Coon&amp;#x27;s</code></pre></div></div><!-- @@@x -->')
        sub = json.dumps({"sha": "abc"}).encode()
        net = FakeNet({base + "qtwebengine-licensing.html": listing.encode(),
                       base + "qtwebengine-3rdparty-ffmpeg.html": detail.encode(),
                       SRC.GITHUB_API + "qtwebengine/contents/src/3rdparty?ref=v6.140.0": sub,
                       SRC.GITHUB_RAW + "qtwebengine-chromium/abc/chromium/chrome/VERSION":
                           b"MAJOR=140\nMINOR=0\nBUILD=7339\nPATCH=264\n"})
        text = SRC.chromium_credits_from_docs(opener=net, base=base)
        self.assertIn("FFmpeg <LGPL> Ty Coon's", text); self.assertIn("Home page: https://git.ffmpeg.org", text)
        self.assertIn("NOT THE EXACT CREDITS OF THIS PROGRAM", text)
        nd = self.t / "n"; (nd / "qt").mkdir(parents=True)
        (nd / LIC.CHROMIUM_NOTICES).write_text(text, encoding="utf-8")
        self.assertIn("The vendor documents the same release: Qt WebEngine 6.140.0 (Chromium 140.0.7339.264)", text)
        probs = LIC.qt_notice_problems(nd, _Notices.VERSIONS)[LIC.CHROMIUM_NOTICES]       # the same Chromium
        self.assertEqual(probs, [f"{LIC.CHROMIUM_NOTICES} names PySide6-WebEngine (none), the build ships 6.12.1.140"])
        older = {**_Notices.VERSIONS, "Chromium": "140.0.7339.225"}                         # another Chromium
        self.assertEqual(LIC.qt_notice_problems(nd, older)[LIC.CHROMIUM_NOTICES],
                         [f"{LIC.CHROMIUM_NOTICES} names PySide6-WebEngine (none), the build ships 6.12.1.140",
                          f"{LIC.CHROMIUM_NOTICES} names Chromium 140.0.7339.264, the build ships 140.0.7339.225"])

    def test_the_committed_qt_notices_are_generated_for_this_build(self):
        qt = LIC.notice_header(LIC.NOTICES_DIR / LIC.QT_NOTICES)
        self.assertEqual((qt["Qt"], qt["PySide6"]), ("6.12.1", "6.12.1"))
        self.assertIn("qt_attribution.json", qt["Generated from"])
        self.assertIn("qtbase-everywhere-src-6.12.1.tar.xz", qt["Generated from"])      # INV-50: from the archives
        self.assertEqual(LIC.qt_notice_problems(versions=_Notices.VERSIONS)[LIC.QT_NOTICES], [])
        text = (LIC.NOTICES_DIR / LIC.QT_NOTICES).read_text(encoding="utf-8")
        for component in ("zlib", "PCRE2", "HarfBuzz", "libpng", "libjpeg", "FreeType", "libtiff", "libwebp"):
            self.assertIn(component.lower(), text.lower())
        self.assertNotIn("(the source has no licence file", text)
        credits = (LIC.NOTICES_DIR / LIC.CHROMIUM_NOTICES).read_text(encoding="utf-8")       # INV-50: exact
        head = LIC.notice_header(LIC.NOTICES_DIR / LIC.CHROMIUM_NOTICES)
        self.assertEqual((head["PySide6-WebEngine"], head["Chromium"]), ("6.12.1.140", "140.0.7339.264"))
        self.assertIn("qtwebengine-everywhere-src-6.140.0.tar.xz", head["Generated from"])
        self.assertNotIn("NOT THE EXACT CREDITS OF THIS PROGRAM", credits)
        for component in ("The Chromium Project", "FFmpeg", "ICU", "BoringSSL", "V8"):
            self.assertIn(component.lower(), credits.lower(), component)
        self.assertEqual(LIC.qt_notice_problems(versions=_Notices.VERSIONS)[LIC.CHROMIUM_NOTICES], [])   # accepted
        absent = re.findall(r"^--- (.+): named by the README\.chromium, NOT in the Qt WebEngine source$", credits, re.M)
        self.assertEqual(absent, REVIEWED_ABSENT_LICENCE_FILES)   # a new gap needs a new review (2026-12-10: 22)


# The licence files the README.chromium metadata names that are NOT in Qt's WebEngine source, reviewed 2026-12-10
# (INV-50): trees Qt strips from its archive (so not compiled into the shipped library), Chromium's own BSD licence
# (the file's first text) or "Not Included" / "N/A" upstream. A regeneration that adds one needs a new review.
REVIEWED_ABSENT_LICENCE_FILES = [
            "third_party/angle/src/common/base/LICENSE in Chromium/src",
            "third_party/angle/third_party/EGL-Registry/Not Included",
            "third_party/angle/third_party/OpenCL-Docs/Not Included",
            "third_party/angle/third_party/OpenCL-ICD-Loader/LICENSE",
            "third_party/angle/third_party/OpenGL-Registry/Not Included",
            "third_party/angle/third_party/astc-encoder/src/LICENSE.txt",
            "third_party/angle/third_party/cpu_features/src/LICENSE",
            "third_party/angle/third_party/llvm-libc/src/LICENSE.TXT",
            "third_party/angle/third_party/vulkan-loader/src/LICENSE.txt",
            "third_party/catapult/common/py_vulcanize/N/A",
            "third_party/dawn/third_party/vulkan-loader/src/LICENSE.txt",
            "third_party/devtools-frontend/src/front_end/third_party/chromium/LICENSE",
            "third_party/fuchsia-sdk/sdk/LICENSE",
            "third_party/openscreen/src/third_party/abseil/src/LICENSE",
            "third_party/openscreen/src/third_party/googleurl/src/LICENSE",
            "third_party/openscreen/src/third_party/jsoncpp/src/LICENSE",
            "third_party/openscreen/src/third_party/llvm-libc/src/LICENSE.TXT",
            "third_party/openscreen/src/third_party/quiche/src/LICENSE",
            "third_party/openxr/src/LICENSE",
            "third_party/openxr/src/src/external/jnipp/LICENSE",
            "third_party/openxr/src/LICENSES/Apache-2.0.txt",
            "third_party/vulkan-deps/vulkan-loader/src/LICENSE.txt",
]


class TestLicencesFolder(unittest.TestCase):
    """The licences folder reaches every install: the installer's and an update's (the package carries it)."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.app = self.t / "MSFarmBot-app"; (self.app / "_internal").mkdir(parents=True)
        (self.app / "MSFarmBot.exe").write_bytes(b"MZ"); (self.app / LIC.NOTICES_FILE).write_text("notices\n")

    def zip_of(self, folder):
        z = self.t / "pkg.zip"
        z.unlink(missing_ok=True)
        with zipfile.ZipFile(z, "w") as zf:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(folder).as_posix())
        return z

    def test_a_build_folder_with_the_copied_licences_passes_and_so_does_its_package(self):
        self.assertIn(f"{LIC.LICENCES_FOLDER}/SOURCE_OFFER.txt is missing", LIC.app_folder_problems(self.app))
        LIC.copy_licences(self.app)
        self.assertEqual(LIC.app_folder_problems(self.app), [])
        self.assertEqual(LIC.package_problems(self.zip_of(self.app)), [])
        for rel in ("SOURCE_OFFER.txt", "LGPL-3.0.txt", LIC.QT_NOTICES, LIC.CHROMIUM_NOTICES, "REPLACING_QT.txt"):
            self.assertIn(rel, LIC.licence_folder())

    def test_the_update_package_builder_carries_the_folder_once_the_build_folder_has_it(self):
        """release_build/package_update.py packs every file of the build folder: with copy_licences() in the build
        folder (build.py, F1), an update installs the same licences folder as the installer."""
        from release_build import package_update
        (self.app / "_internal" / "x.pyd").write_bytes(b"x")
        z = self.t / "MSFarmBot-1.0.1.zip"
        package_update.build_zip(self.app, z)
        self.assertIn(f"{LIC.LICENCES_FOLDER}/SOURCE_OFFER.txt is missing", LIC.package_problems(z))
        z.unlink()
        LIC.copy_licences(self.app)
        package_update.build_zip(self.app, z)
        self.assertEqual(LIC.package_problems(z), [])

    def test_a_package_without_the_folder_or_with_a_changed_or_extra_file_is_refused(self):
        self.assertTrue(LIC.package_problems(self.zip_of(self.app)))            # today's package builder: no folder
        LIC.copy_licences(self.app)
        lic = self.app / LIC.LICENCES_FOLDER
        crlf = (lic / "SOURCE_OFFER.txt").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")  # any checkout
        (lic / "SOURCE_OFFER.txt").write_bytes(crlf)
        self.assertEqual(LIC.package_problems(self.zip_of(self.app)), [])       # line ends do not matter
        (lic / "SOURCE_OFFER.txt").write_text("changed\n", encoding="utf-8")
        (lic / "extra.txt").write_text("x\n", encoding="utf-8")
        (self.app / LIC.NOTICES_FILE).unlink()
        self.assertEqual(LIC.package_problems(self.zip_of(self.app)),
                         [f"{LIC.NOTICES_FILE} is missing from the root",
                          f"{LIC.LICENCES_FOLDER}/SOURCE_OFFER.txt differs from release_build/notices/SOURCE_OFFER.txt",
                          f"{LIC.LICENCES_FOLDER}/extra.txt is not in release_build/notices"])


if __name__ == "__main__":
    unittest.main()
