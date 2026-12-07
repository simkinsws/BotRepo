"""F-07 bundle manifest (release_build/bundle_manifest.py, R3, 2026-12-06) - OFFLINE: the checkout, temporary folders
and a simulated frozen build only. No PyInstaller, no installer, no game, no input.

- STATIC: every asset path the runtime code anchors (Path(__file__) chains, PROJECT_DIR / SOURCE_ROOT, resource_path)
  is covered by the manifest, and the scanner is shown to catch an uncovered one; the manifest excludes user data,
  settings, recordings, logs, tests, lab tools, developer material and developer-specific absolute paths.
- FUNCTIONAL: a bundle staged from the manifest alone serves the runtime loaders (geometry catalog without a rewrite,
  map packs, the hash-checked library, titles, the Lie Detector template, icons, the R-B8 catalog's files), and
  verify_bundle() refuses a bundle with a tampered native binary, a missing file, a stale catalog or excluded
  material."""
import ast
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

import cv2
import numpy as np

from msbot import geometry_catalog as GC
from msbot import library, maplib, release
from msbot.perception import native_match as NM
from release_build import bundle_manifest as BM

ROOT = release.SOURCE_ROOT
DEV_RB8 = Path(r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test")    # rb8.diagnostics.DEV_CATALOG
HAVE_RB8 = DEV_RB8.is_dir()
RUNTIME = sorted(p for p in list((ROOT / "msbot").rglob("*.py")) + list((ROOT / "rb8").glob("*.py")))
# The only Path(__file__) chains that name a ROOT (not an asset): the program folder and the guard's working folder.
ROOT_ANCHORS = {("msbot/release.py", ""), ("msbot/farm/release_guard.py", "")}
# Hash-pinned library metadata that records where a template was cut from (provenance text, never opened at runtime).
PROVENANCE_PATHS = {"library/orange_mushroom_pose1/template.json", "library/orange_mushroom_pose2/template.json"}
DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\Users\\|/Users/|MAPLE_BOT_CONTEXT|MapleStoryFarmingBot")


@contextlib.contextmanager
def frozen_build(bundle):
    with mock.patch.object(sys, "frozen", True, create=True), \
            mock.patch.object(sys, "_MEIPASS", str(bundle), create=True):
        yield


def fake_rb8_catalog(folder):
    """A tiny R-B8 catalog (one monster, one RGBA frame) for tests that do not need the real one."""
    d = Path(folder) / "100100"; d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"name": "Snail", "frames": ["stand_0"], "maps": [100000000]}), "utf-8")
    img = np.zeros((20, 20, 4), np.uint8); img[4:16, 4:16] = (40, 90, 200, 255)
    (d / "stand_0.png").write_bytes(cv2.imencode(".png", img)[1].tobytes())
    (Path(folder) / "index.json").write_text("{}", "utf-8")                    # not read by the loader: not bundled
    return Path(folder)


def fake_web_build(folder):
    """A tiny React build (what `npm run build` writes to msbot/ui/web) for tests that do not need the real one."""
    d = Path(folder); (d / "assets").mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text('<!doctype html><script type="module" src="./assets/index-x.js"></script>', "utf-8")
    (d / "THIRD_PARTY_NOTICES.txt").write_text("THIRD-PARTY SOFTWARE NOTICES\nreact (MIT)\n", "utf-8")
    (d / "assets" / "index-x.js").write_text("console.log(1)", "utf-8")
    (d / "assets" / "index-x.css").write_text("body{}", "utf-8")
    (d / "assets" / "index-x.js.map").write_text("{}", "utf-8")                # a source map: not bundled
    return d


# ------------------------------------------------------------------------------------------ static anchor scanner
def _evaluate(node, module):
    """The path a static expression names, or None. Understands Path(__file__) with .resolve(), .parent, .parents[n]
    and '/' with string constants; PROJECT_DIR, SOURCE_ROOT and release.SOURCE_ROOT name the program folder."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path" \
            and len(node.args) == 1 and isinstance(node.args[0], ast.Name) and node.args[0].id == "__file__":
        return module
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "resolve" \
            and not node.args:
        return _evaluate(node.func.value, module)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        v = _evaluate(node.value, module)
        return v.parent if v is not None else None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" \
            and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int):
        v = _evaluate(node.value.value, module)
        return v.parents[node.slice.value] if v is not None else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        v = _evaluate(node.left, module)
        if v is not None and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
            return v / node.right.value
        return v                                                   # a dynamic part: the static prefix is the anchor
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in ("PROJECT_DIR", "SOURCE_ROOT"):
        return ROOT
    if isinstance(node, ast.Attribute) and node.attr == "SOURCE_ROOT" and isinstance(node.value, ast.Name) \
            and node.value.id == "release":
        return ROOT
    return None


def scan(path, text=None):
    """(anchors, problems) of one runtime module. anchors: [(module, checkout-relative path or '' for the root)]."""
    text = Path(path).read_text(encoding="utf-8") if text is None else text
    tree, module = ast.parse(text), Path(path).resolve()
    parent = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    rel_mod = Path(path).resolve().relative_to(ROOT).as_posix()
    anchors, covered_file, problems = [], set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (getattr(node.func, "attr", None) == "resource_path"
                                           or getattr(node.func, "id", None) == "resource_path") and node.args:
            a = node.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                anchors.append((rel_mod, a.value))
            elif isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name) and a.value.id == "release":
                anchors.append((rel_mod, getattr(release, a.attr)))
            else:
                problems.append(f"{rel_mod}:{node.lineno}: resource_path with a non-constant argument")
            continue
        v = _evaluate(node, module)
        if v is None:
            continue
        up, inner = parent.get(node), False
        while isinstance(up, (ast.Attribute, ast.Call, ast.Subscript, ast.BinOp)):    # the rest of the expression
            if _evaluate(up, module) is not None:
                inner = True; break
            up = parent.get(up)
        if inner:
            continue                                                         # only the outermost chain is an anchor
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id == "__file__":
                covered_file.add(id(sub))
        try:
            rel = v.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            problems.append(f"{rel_mod}:{node.lineno}: a path outside the program folder: {v}"); continue
        anchors.append((rel_mod, "" if rel == "." else rel))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "__file__" and id(node) not in covered_file:
            problems.append(f"{rel_mod}:{node.lineno}: __file__ used in a way the scanner does not understand")
    return anchors, problems


def covered(rel, dests):
    return any(d == rel or d.startswith(rel + "/") for d in dests)


class _Bundle(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.t, True)
        self.ext = {release.RB8_CATALOG: fake_rb8_catalog(self.t / "rb8src"),
                    release.WEB_UI: fake_web_build(self.t / "websrc")}
        self.bundle = self.t / "bundle"

    def stage(self):
        return BM.stage(self.bundle, external=self.ext)


# ------------------------------------------------------------------------------------------ the manifest itself
class TestManifest(_Bundle):
    def test_one_list_of_what_a_build_bundles(self):
        """The manifest's destinations are exactly R1's BUNDLED_RESOURCES, each a safe relative resource path."""
        dests = [e.dest for e in BM.ENTRIES]
        self.assertEqual(sorted(dests), sorted(release.BUNDLED_RESOURCES))
        for e in BM.ENTRIES:
            self.assertEqual(release.resource_path(e.dest, frozen=False), ROOT / e.dest)     # refuses unsafe paths
            self.assertTrue(e.source is None or e.source == BM.EXTERNAL, e.dest)
            self.assertTrue(e.why, e.dest)
        self.assertEqual([e.dest for e in BM.ENTRIES if e.source == BM.EXTERNAL], [release.RB8_CATALOG, release.WEB_UI])

    def test_the_manifest_names_no_absolute_path(self):
        text = (ROOT / "release_build" / "bundle_manifest.py").read_text(encoding="utf-8")
        self.assertIsNone(DRIVE_PATH.search(text.split('"""', 2)[2]))        # code part (the docstring may explain)
        for e in BM.ENTRIES:
            for s in (e.dest, e.source or "") + e.include:
                self.assertFalse(PurePosixPath(s).is_absolute() or ":" in s or ".." in s, s)

    def test_without_its_build_input_the_r_b8_catalog_is_refused_not_skipped(self):
        with self.assertRaises(BM.ManifestError):
            BM.files()
        with self.assertRaises(BM.ManifestError):
            BM.files(external={release.RB8_CATALOG: self.t / "missing"})

    def test_the_react_build_is_a_build_input_and_only_its_shipped_files_are_bundled(self):
        with self.assertRaises(BM.ManifestError):                           # not given / missing: refused, not skipped
            BM.files(external={release.RB8_CATALOG: self.ext[release.RB8_CATALOG]})
        with self.assertRaises(BM.ManifestError):
            BM.files(external=dict(self.ext, **{release.WEB_UI: self.t / "missing"}))
        got = sorted(k for k in BM.files(external=self.ext) if k.startswith(release.WEB_UI + "/"))
        self.assertEqual(got, [f"{release.WEB_UI}/{n}" for n in ("THIRD_PARTY_NOTICES.txt", "assets/index-x.css",
                                                                 "assets/index-x.js", "index.html")])
        m = BM.measure(external={release.RB8_CATALOG: self.ext[release.RB8_CATALOG]}, skip=(release.WEB_UI,))
        self.assertNotIn(release.WEB_UI, m)                                  # build.py --check before the React build

    def test_lab_and_developer_material_is_excluded(self):
        got = BM.files(external=self.ext)
        for dest, src in got.items():
            parts = PurePosixPath(dest).parts
            self.assertFalse(set(parts) & BM.EXCLUDED_NAMES, dest)
            self.assertFalse(any(p.startswith(BM.EXCLUDED_PREFIXES) for p in parts), dest)
            self.assertNotIn(PurePosixPath(dest).suffix, BM.RECORDING_SUFFIXES, dest)
            self.assertNotIn(parts[-1], BM.SETTINGS_FILES, dest)
            if not dest.startswith((release.RB8_CATALOG + "/", release.WEB_UI + "/")):
                srel = src.resolve().relative_to(ROOT).as_posix()
                self.assertFalse(srel.split("/")[0] in ("tests", "tools", "data", "data_maps", "data_lab",
                                                        "data_test800", "research", "docs", ".claude"), srel)
        for never in ("geometry_catalog/README.md", "geometry_catalog/names_source/Map.img.xml",
                      "geometry_catalog/names_source/SOURCE.json", "msbot/native/rb8_norm2.c",
                      "msbot/native/build.cmd", "msbot/native/BINARY.json", "msbot/native/test_native.c",
                      "msbot/native/README.md", "rb8_catalog/index.json"):
            self.assertNotIn(never, got)
        self.assertIn("msbot/assets/icons/lucide/LICENSE", got)               # the icons' licence ships with them

    def test_a_stray_local_file_in_the_checkout_is_not_bundled(self):
        src = self.t / "src"
        for e in BM.ENTRIES:
            if e.source is None:
                s, d = ROOT / e.dest, src / e.dest
                if s.is_dir():
                    shutil.copytree(s, d)
                else:
                    d.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(s, d)
        base = BM.files(src_root=src, external=self.ext)
        for stray in ("maps/mushroom_garden/screenshot.png", "maps/notes.txt", "library/my_capture.png",
                      "geometry_catalog/source/backup.json", "msbot/assets/session.mp4", "lab_titles/old/x.png"):
            (src / stray).parent.mkdir(parents=True, exist_ok=True); (src / stray).write_bytes(b"local")
        self.assertEqual(BM.files(src_root=src, external=self.ext), base)

    def test_bundled_text_names_no_developer_path_except_recorded_provenance(self):
        hits = set()
        for dest, src in BM.files(external=self.ext).items():
            if src.suffix.lower() in (".json", ".svg", ".txt", ".md", "") and DRIVE_PATH.search(
                    src.read_text(encoding="utf-8", errors="replace")):
                hits.add(dest)
        self.assertEqual(hits, PROVENANCE_PATHS)          # hash-pinned library metadata (library/manifest.json)

    @unittest.skipUnless(HAVE_RB8, "the R-B8 catalog (lab folder) is not on this machine")
    def test_the_real_r_b8_catalog_bundles_what_its_loader_reads_and_names_no_developer_path(self):
        got = BM.entry_files([e for e in BM.ENTRIES if e.dest == release.RB8_CATALOG][0],
                             external={release.RB8_CATALOG: DEV_RB8})
        need = set()
        for d in DEV_RB8.iterdir():
            if d.is_dir() and d.name.isdigit() and (d / "meta.json").is_file():
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8-sig"))
                need.add(f"{release.RB8_CATALOG}/{d.name}/meta.json")
                need |= {f"{release.RB8_CATALOG}/{d.name}/{f}.png" for f in meta["frames"]
                         if (d / f"{f}.png").is_file()}
        self.assertTrue(need <= set(got), sorted(need - set(got))[:5])
        self.assertEqual(sorted({PurePosixPath(k).parts[-1] for k in got if not k.endswith(".png")}), ["meta.json"])
        for dest, src in got.items():
            if src.suffix == ".json":
                self.assertIsNone(DRIVE_PATH.search(src.read_text(encoding="utf-8-sig")), dest)

    def test_r5_statistics_assets_are_bundled(self):
        self.assertEqual(BM.PENDING, {})
        got = sorted(k for k in BM.files(external=self.ext) if k.startswith("msbot/assets/stats/"))
        self.assertEqual(got, ["msbot/assets/stats/exp_label.png", "msbot/assets/stats/glyphs.json",
                               "msbot/assets/stats/lv_label.png"])
        self.assertEqual(sorted(p.name for p in (ROOT / "msbot/assets/stats").iterdir()),
                         ["exp_label.png", "glyphs.json", "lv_label.png"])          # nothing in the folder left out

    def test_the_native_binary_has_one_pin(self):
        man = json.loads((ROOT / "msbot/native/BINARY.json").read_text(encoding="utf-8"))
        self.assertEqual(BM.native_pin(), NM.TESTED_SHA256)
        self.assertEqual(man["sha256"], NM.TESTED_SHA256)
        self.assertEqual(BM.sha256(ROOT / BM.NATIVE_DLL), NM.TESTED_SHA256)
        self.assertTrue([e for e in BM.ENTRIES if e.dest == BM.NATIVE_DLL][0].pinned_sha256)

    def test_e11_measure_adds_up(self):
        m = BM.measure(external=self.ext)
        fs = BM.files(external=self.ext)
        self.assertEqual(m["total"], (len(fs), sum(p.stat().st_size for p in fs.values())))
        self.assertEqual(set(m) - {"total"}, {e.dest for e in BM.ENTRIES})


# ------------------------------------------------------------------------------------------ runtime coverage (static)
class TestRuntimeCoverage(_Bundle):
    def test_every_asset_the_runtime_code_anchors_is_in_the_manifest(self):
        dests = set(BM.files(external=self.ext))
        found, problems = [], []
        for p in RUNTIME:
            a, pr = scan(p)
            found += a; problems += pr
        self.assertEqual(problems, [])
        roots = {(m, r) for m, r in found if r == ""}
        self.assertEqual(roots, ROOT_ANCHORS)
        assets = {(m, r) for m, r in found if r}
        uncovered = sorted((m, r) for m, r in assets if not covered(r, dests))
        self.assertEqual(uncovered, [])
        names = {r for _, r in assets}                 # the scanner sees every known anchor (it is not vacuous)
        for known in ("maps", "library", "lab_titles", "geometry_catalog", "msbot/assets/lie_detector_header.png",
                      "msbot/assets/icons/lucide", "msbot/native/rb8_norm2.dll", release.RB8_CATALOG):
            self.assertIn(known, names)

    def test_the_scanner_catches_an_uncovered_asset(self):
        dests = set(BM.files(external=self.ext))
        fake = ROOT / "msbot" / "perception" / "fake_reader.py"
        for src, want in (('from pathlib import Path\nT = Path(__file__).resolve().parent.parent / "assets" / '
                           '"stats" / "digits.png"\n', "msbot/assets/stats/digits.png"),
                          ('from .config import PROJECT_DIR\nX = PROJECT_DIR / "fonts"\n', "fonts"),
                          ('from msbot import release\nY = release.resource_path("models/x.onnx")\n', "models/x.onnx")):
            anchors, problems = scan(fake, src)
            self.assertEqual(problems, [])
            self.assertIn(("msbot/perception/fake_reader.py", want), anchors)
            self.assertFalse(covered(want, dests), want)
        _, problems = scan(fake, "import os\nD = os.path.join(os.path.dirname(__file__), 'x.png')\n")
        self.assertTrue(problems)                       # an unknown way of finding a file is not silently passed

    def test_every_icon_the_interface_names_is_bundled(self):
        lucide = {PurePosixPath(d).stem for d in BM.files(external=self.ext) if d.endswith(".svg")}
        used = set()
        for p in sorted((ROOT / "msbot" / "ui" / "modern").glob("*.py")):
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) in (
                        "icon", "pixmap", "_svg") and node.args:
                    used |= {c.value for c in ast.walk(node.args[0])
                             if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        self.assertGreater(len(used), 10)
        self.assertEqual(sorted(used - lucide), [])


# ------------------------------------------------------------------------------------------ a staged bundle
class TestStagedBundle(_Bundle):
    def test_a_bundle_staged_from_the_manifest_verifies(self):
        self.stage()
        self.assertEqual(BM.verify_bundle(self.bundle, external=self.ext), [])
        with frozen_build(self.bundle):
            for e in BM.ENTRIES:
                self.assertTrue(release.resource_path(e.dest).exists(), e.dest)

    def test_the_runtime_loaders_work_from_the_staged_bundle(self):
        self.stage()
        cat_dir = self.bundle / "geometry_catalog"
        before = ((cat_dir / "catalog.json").read_bytes(), (cat_dir / "catalog.json").stat().st_mtime_ns)
        self.assertFalse(GC.is_stale(cat_dir))
        with mock.patch.object(GC, "build", side_effect=AssertionError("the bundled catalog was rebuilt")):
            cat = GC.Catalog.open(cat_dir, refresh=True)
        self.assertEqual(((cat_dir / "catalog.json").read_bytes(), (cat_dir / "catalog.json").stat().st_mtime_ns),
                         before)                        # nothing is written into the (read-only) install folder
        self.assertEqual(cat.valid(), GC.Catalog(GC.ROOT).valid())
        for mid in cat.valid():
            self.assertIsNotNone(cat.geometry(mid), mid)
        for client in cat.index.get("clients", []):
            self.assertEqual([m for m, _ in cat.titles(client)], [m for m, _ in GC.Catalog(GC.ROOT).titles(client)])
        self.assertEqual(cat.names(), GC.Catalog(GC.ROOT).names())
        self.assertEqual(GC.pack_links(cat_dir), GC.pack_links())
        lib, src_lib = library.load_library(self.bundle / "library"), library.load_library()
        self.assertEqual(sorted(lib), sorted(src_lib))                      # every template passes its hash check
        self.assertGreater(len(lib), 10)
        self.assertEqual({k: v.photo is None for k, v in lib.items()}, {k: v.photo is None for k, v in src_lib.items()})
        packs, src_packs = maplib.load_packs(self.bundle / "maps", lib), maplib.load_packs(lib=src_lib)
        def look(ps):                                   # what the interface shows and what detection uses
            return [(p.id, p.title is None, p.preview is None, {k: v.tobytes() for k, v in p.photos.items()},
                     sorted(p.templates)) for p in ps]
        self.assertEqual(look(packs), look(src_packs))
        with mock.patch.dict(os.environ, {"MSBOT_LAB": "1"}), mock.patch.object(maplib, "LAB_TITLES",
                                                                                 self.bundle / "lab_titles"):
            lab = maplib.load_packs(self.bundle / "maps", lib)
        self.assertEqual(sum(p.title is not None for p in lab), len(list((ROOT / "lab_titles").glob("*.png"))))
        self.assertIsNotNone(cv2.imread(str(self.bundle / "msbot/assets/lie_detector_header.png")))

    def test_verify_refuses_a_tampered_native_binary(self):
        self.stage()
        dll = self.bundle / BM.NATIVE_DLL
        dll.write_bytes(dll.read_bytes() + b"\0")
        problems = BM.verify_bundle(self.bundle, external=self.ext)
        self.assertIn("msbot/native/rb8_norm2.dll is not the tested binary (SHA-256 pin)", problems)
        with mock.patch.object(BM, "native_pin", return_value="0" * 64):     # a source that is not the pinned file
            shutil.copy2(ROOT / BM.NATIVE_DLL, dll)
            self.assertIn("msbot/native/rb8_norm2.dll is not the tested binary (SHA-256 pin)",
                          BM.verify_bundle(self.bundle, external=self.ext))

    def test_verify_refuses_a_missing_or_changed_file_and_a_stale_catalog(self):
        self.stage()
        (self.bundle / "msbot/assets/lie_detector_header.png").unlink()
        src_json = sorted((self.bundle / "geometry_catalog" / "source").rglob("*.json"))[0]
        src_json.write_text(src_json.read_text(encoding="utf-8") + " ", encoding="utf-8")
        problems = BM.verify_bundle(self.bundle, external=self.ext)
        self.assertIn("missing: msbot/assets/lie_detector_header.png", problems)
        self.assertTrue(any(p.startswith("differs from its source: geometry_catalog/source/") for p in problems))
        self.assertIn("geometry_catalog/catalog.json is stale: rebuild it in the checkout before the build", problems)

    def test_verify_refuses_excluded_material(self):
        self.stage()
        bad = ("data_lab/config.json", "data_maps/profiles/p/profile.json", "tests/test_x.py", "tools/lab_batch.py",
               "rb8/tests/test_frozen.py", "poc_out/run/video.mp4", ".claude/settings.json", "msbot/assets/extra.png",
               "geometry_catalog/README.md", "maps/a_split_road/farm.json", "session.jsonl", "research/x.png",
               "data_maps.bak-phase2-library/config.json", "msbot/logs/a.log")
        for rel in bad:
            (self.bundle / rel).parent.mkdir(parents=True, exist_ok=True); (self.bundle / rel).write_bytes(b"x")
        (self.bundle / "PySide6" / "plugins").mkdir(parents=True)                   # the runtime's own files are fine
        (self.bundle / "PySide6" / "plugins" / "qwindows.dll").write_bytes(b"x")
        (self.bundle / "python314.dll").write_bytes(b"x")
        problems = BM.verify_bundle(self.bundle, external=self.ext)
        flagged = {p.split(": ", 1)[1] for p in problems if p.startswith("must not be bundled")}
        for rel in bad:
            top = PurePosixPath(rel).parts[0]
            self.assertTrue(rel in flagged or top in flagged or any(rel.startswith(f + "/") for f in flagged), rel)
        self.assertFalse(any("PySide6" in p or "python314" in p for p in problems), problems)

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows only")
    def test_verify_never_enters_a_junction(self):
        import _winapi
        self.stage()
        outside = self.t / "outside"; (outside / "data_lab").mkdir(parents=True)
        _winapi.CreateJunction(str(outside), str(self.bundle / "maps" / "linked"))
        problems = BM.verify_bundle(self.bundle, external=self.ext)
        self.assertIn("must not be bundled (a link or junction): maps/linked", problems)
        self.assertFalse(any("outside" in p or "linked/data_lab" in p for p in problems))

    def test_tests_lab_tools_and_build_tooling_are_never_bundled_as_modules(self):
        bad = ["tests", "tests.test_x", "tools.lab_batch", "rb8.tests.test_frozen", "release_build.build",
               "release_build", "pytest", "pytest.mark"]
        good = ["msbot", "msbot.release", "msbot.farm.release_guard", "rb8.catalog", "rb8.diagnostics", "cv2",
                "numpy", "toolsx", "testsuite", "PySide6.QtCore", "unittest", "unittest.mock"]
        self.assertEqual(BM.check_modules(good), [])
        self.assertEqual(BM.check_modules(bad), [f"module must not be bundled: {n}" for n in sorted(bad)])

    def test_the_developer_interface_and_qfluentwidgets_are_never_bundled_as_modules(self):
        bad = ["qfluentwidgets", "qfluentwidgets.components", "qframelesswindow", "darkdetect", "msbot.ui.modern",
               "msbot.ui.modern.window"]
        self.assertEqual(BM.check_modules(bad), [f"module must not be bundled: {n}" for n in sorted(bad)])
        self.assertEqual(BM.check_modules(["msbot.ui.modernity", "msbot.ui.shell.host", "msbot.ui.web_x"]), [])

    def test_the_classic_only_launchers_and_dialogs_are_never_bundled(self):
        self.assertEqual(BM.CLASSIC_ONLY_MODULES, ("msbot.app", "msbot.__main__", "msbot.ui.monster_wizard"))
        bad = ["msbot.app", "msbot.__main__", "msbot.ui.monster_wizard"]
        self.assertEqual(BM.check_modules(bad), [f"module must not be bundled: {n}" for n in sorted(bad)])
        # what the hidden classic controller of the React shell imports stays
        self.assertEqual(BM.check_modules(["msbot.maps_app", "msbot.ui.main_window", "msbot.ui.farm_panel",
                                           "msbot.ui.calibration", "msbot.monster_flow", "msbot.ui.map_chooser"]), [])

    def test_the_installed_smart_patrol_run_reaches_only_bundled_modules(self):
        """F-13 completion: everything the installed app's Smart Patrol run imports (also inside functions - the
        analysis follows those) is reached statically from the farming panel, and none of it is a module the build
        refuses (tests, lab tools, the build tooling, licence-banned or classic-only). Its data (geometry catalog,
        titles, the R-B8 catalog, the native binary) is covered by the manifest tests above."""
        def module_file(m):
            p = ROOT.joinpath(*m.split("."))
            return next((c for c in (p.with_suffix(".py"), p / "__init__.py") if c.is_file()), None)
        tops = ("msbot", "rb8", "tools", "tests", "release_build")
        # the farming panel (the start chain and the run) and what the window adds for it: the live title identity
        # and the overlay's geometry drawing (the window itself also reaches the classic-only Monster Wizard, which
        # the build excludes by design: test above)
        seen, todo = set(), ["msbot.ui.farm_panel", "msbot.title_check", "msbot.geometry", "msbot.geometry_catalog"]
        while todo:
            m = todo.pop()
            f = module_file(m)
            if m in seen or f is None:
                continue
            seen.add(m)
            parts = m.split(".")
            todo += [".".join(parts[:i]) for i in range(1, len(parts))]
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = node.module or ""
                    if node.level:
                        pkg = m if f.name == "__init__.py" else m.rsplit(".", 1)[0]
                        for _ in range(node.level - 1):
                            pkg = pkg.rsplit(".", 1)[0]
                        base = pkg + ("." + base if base else "")
                    names = [base] + [f"{base}.{a.name}" for a in node.names]
                else:
                    continue
                todo += [n for n in names if n.split(".")[0] in tops]
        needed = {"msbot.smart_patrol.app_run", "msbot.smart_patrol.app_config", "msbot.smart_patrol.assembly",
                  "msbot.smart_patrol.session_keys", "msbot.farm.lab_verification", "msbot.farm.release_guard",
                  "msbot.title_check", "msbot.geometry", "rb8.diagnostics", "msbot.perception.native_match",
                  "msbot.account.entitlement"}
        self.assertEqual(needed - seen, set())
        self.assertEqual(BM.check_modules(sorted(seen)), [])


# ------------------------------------------------------------------------------------------ licensing bans (files)
# The Qt WebEngine runtime as PyInstaller lays it out (bundle-relative), with Python's own OpenSSL.
QT_KEPT = ("PySide6/Qt6Core.dll", "PySide6/Qt6Gui.dll", "PySide6/Qt6Widgets.dll", "PySide6/Qt6Network.dll",
           "PySide6/Qt6WebEngineCore.dll", "PySide6/Qt6WebEngineWidgets.dll", "PySide6/QtWebEngineProcess.exe",
           "PySide6/Qt6Qml.dll", "PySide6/Qt6QmlMeta.dll", "PySide6/Qt6QmlModels.dll", "PySide6/Qt6Quick.dll",
           "PySide6/Qt6QuickWidgets.dll", "PySide6/Qt6WebChannel.dll", "PySide6/Qt6Positioning.dll",
           "PySide6/Qt6OpenGL.dll", "PySide6/Qt6PrintSupport.dll", "PySide6/QtWebEngineCore.pyd",
           "PySide6/QtWebEngineWidgets.pyd", "PySide6/resources/icudtl.dat",
           "PySide6/resources/qtwebengine_resources.pak", "PySide6/resources/v8_context_snapshot.bin",
           "PySide6/plugins/platforms/qwindows.dll", "PySide6/plugins/tls/qschannelbackend.dll",
           "PySide6/plugins/imageformats/qjpeg.dll", "libssl-3.dll", "libcrypto-3.dll", "_ssl.pyd",
           "PIL/_imaging.cp314-win_amd64.pyd", "cv2/cv2.pyd", "msbot/ui/web/index.html")
BANNED = {"qfluentwidgets/__init__.pyc": "QFluentWidgets", "msbot/ui/modern/window.pyc": "developer interface",
          "PySide6/qml/QtQuick3D/qmldir": "QML tree", "PySide6/plugins/qmltooling/qmldbg_debugger.dll": "QML tooling",
          "PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll": "Virtual Keyboard",
          "PySide6/Qt6VirtualKeyboard.dll": "Virtual Keyboard", "PySide6/Qt6Quick3D.dll": "Quick 3D",
          "PySide6/Qt6Graphs.dll": "Graphs", "PySide6/Qt6QuickTimeline.dll": "Quick Timeline",
          "PySide6/Qt6Charts.dll": "Charts", "PySide6/Qt6Multimedia.dll": "Multimedia",
          "PySide6/plugins/multimedia/ffmpegmediaplugin.dll": "Multimedia", "PySide6/avcodec-61.dll": "FFmpeg",
          "PySide6/plugins/imageformats/qpdf.dll": "PDF", "PySide6/Qt6Pdf.dll": "PDF",
          "PySide6/plugins/tls/qopensslbackend.dll": "OpenSSL", "libssl-3-x64.dll": "OpenSSL",
          "libcrypto-3-x64.dll": "OpenSSL", "cv2/opencv_videoio_ffmpeg4110_64.dll": "FFmpeg",
          "PySide6/resources/qtwebengine_devtools_resources.debug.pak": "debug",
          "PySide6/opengl32sw.dll": "OpenGL", "PIL/_imagingft.cp314-win_amd64.pyd": "FreeType",
          "pywin32_system32/pywintypes314.dll": "pywin32", "win32/win32api.pyd": "pywin32",
          "PySide6/plugins/position/qtposition_nmea.dll": "Positioning",
          "PySide6/plugins/position/qtposition_positionpoll.dll": "Positioning",
          "PySide6/plugins/position/qtposition_winrt.dll": "Positioning", "PySide6/Qt6SerialPort.dll": "Serial",
          "win32/win32evtlog.pyd": "pywin32", "win32/win32pdh.pyd": "pywin32",
          "darkdetect/__init__.pyc": "QFluentWidgets dependency"}
# The first 2026-12-07 build's refusal (poc_out/v1_install_smoke/build_log_attempt1_refused.txt), in its order: Windows'
# Universal C Runtime and API set forwarders, found in the Windows Performance Toolkit folder on the developer's PATH.
WPT = r"C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit"
REFUSED_ATTEMPT_1 = tuple(
    [f"api-ms-win-crt-{n}-l1-1-0.dll" for n in ("process locale filesystem time string environment convert heap "
                                                 "stdio runtime conio math utility private").split()]
    + ["ucrtbase.dll"]
    + [f"api-ms-win-core-{n}.dll" for n in (
        "synch-l1-2-0 handle-l1-1-0 interlocked-l1-1-0 profile-l1-1-0 localization-l1-2-0 processthreads-l1-1-0 "
        "processthreads-l1-1-1 memory-l1-1-0 debug-l1-1-0 timezone-l1-1-0 datetime-l1-1-0 processenvironment-l1-1-0 "
        "console-l1-1-0 synch-l1-1-0 fibers-l1-1-0 file-l2-1-0 file-l1-2-0 string-l1-1-0 errorhandling-l1-1-0 "
        "sysinfo-l1-1-0 util-l1-1-0 file-l1-1-0 namedpipe-l1-1-0 heap-l1-1-0 rtlsupport-l1-1-0 "
        "libraryloader-l1-1-0").split()])


class TestLicensingBans(unittest.TestCase):
    def test_banned_files_and_the_kept_web_engine_runtime(self):
        for rel in QT_KEPT:
            self.assertIsNone(BM.banned_reason(rel), rel)
            self.assertIsNone(BM.banned_reason(rel.replace("/", "\\")), rel)
        for rel, word in BANNED.items():
            why = BM.banned_reason(rel)
            self.assertIsNotNone(why, rel)
            self.assertIn(word.split()[0].lower(), (why + " " + rel).lower(), rel)
            self.assertIsNotNone(BM.banned_reason(rel.upper()), rel)            # case does not matter (Windows)
        self.assertEqual(BM.runtime_missing(QT_KEPT), [])
        self.assertEqual(BM.runtime_missing([r for r in QT_KEPT if "Quick" not in r]),
                         ["Qt6Quick.dll", "Qt6QuickWidgets.dll"])

    def test_unused_binaries_without_a_reviewed_notice_are_dropped(self):
        """The 2026-12-07 build's licence check found six binaries no reviewed notice covers (BANNED above). None is
        needed - pefile on the built bundle: only the NMEA position plugin links Qt6SerialPort.dll, nothing links the
        position plugins, and the two pywin32 modules import pywintypes, which never ships - and the runtime code
        imports none of them. Qt Positioning itself stays: Qt WebEngine links it."""
        for rel in ("PySide6/Qt6Positioning.dll", "PySide6/QtPositioning.pyd", "PySide6/plugins/platforms/qwindows.dll",
                    "PySide6/translations/qtlocation_de.qm", "numpy/win32/x.pyd", "msbot/win32_helper.py"):
            self.assertIsNone(BM.banned_reason(rel), rel)
        self.assertIn("Qt6Positioning.dll", BM.WEB_ENGINE_RUNTIME)
        self.assertTrue({"win32evtlog", "win32evtlogutil", "win32pdh"} <= set(BM.UNUSED_MODULES))
        unused = {"win32evtlog", "win32evtlogutil", "win32pdh", "win32api", "pywintypes", "PySide6.QtPositioning",
                  "PySide6.QtSerialPort", "PySide6.QtLocation"}
        imported = set()
        for p in RUNTIME:
            for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    imported |= {a.name for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    imported |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
        self.assertEqual(sorted(imported & unused), [])

    def test_keep_drops_banned_entries_of_a_toc(self):
        toc = [(rel, "src/" + rel, "BINARY") for rel in QT_KEPT] + [(rel, "src/" + rel, "DATA") for rel in BANNED]
        kept, dropped = BM.keep(toc)
        self.assertEqual([e[0] for e in kept], list(QT_KEPT)); self.assertEqual([e[0] for e in dropped], list(BANNED))

    def test_a_binary_from_outside_the_build_roots_is_foreign(self):
        t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, t, True)
        venv, other = t / "venv", t / "Git" / "mingw64" / "bin"
        toc = [("PySide6/Qt6Core.dll", str(venv / "Lib/site-packages/PySide6/Qt6Core.dll"), "BINARY"),
               ("libssl-3.dll", str(other / "libssl-3.dll"), "BINARY"),
               ("cv2/cv2.pyd", str(other / ".." / ".." / "x" / "cv2.pyd"), "EXTENSION"),
               ("msbot/ui/web/index.html", str(other / "index.html"), "DATA"),          # data: the manifest's own rule
               ("python3.dll", "", "BINARY")]
        self.assertEqual(BM.foreign_binaries(toc, roots=(str(venv),)),
                         [("libssl-3.dll", str(other / "libssl-3.dll")),
                          ("cv2/cv2.pyd", str(other / ".." / ".." / "x" / "cv2.pyd"))])
        self.assertEqual(BM.foreign_binaries(toc[:1], roots=(str(venv / "Lib"),)), [])
        roots = BM.build_roots()
        self.assertIn(str(Path(sys.prefix).resolve()), roots); self.assertIn(str(ROOT.resolve()), roots)

    def test_windows_own_c_runtime_is_dropped_wherever_it_was_found(self):
        """The first 2026-12-07 build (build_log_attempt1_refused.txt) was refused: PyInstaller took these 41 files from
        the Windows Performance Toolkit folder on the developer's PATH. They are Windows 10+ components (OS_FILES):
        keep() drops them before the foreign-binary check, which still refuses every other foreign binary."""
        t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, t, True)
        python, venv = t / "python", t / "venv"
        ours = [("python314.dll", str(python / "python314.dll"), "BINARY"),
                ("VCRUNTIME140.dll", str(python / "VCRUNTIME140.dll"), "BINARY"),
                ("PySide6/Qt6Core.dll", str(venv / "Lib/site-packages/PySide6/Qt6Core.dll"), "BINARY")]
        roots = (str(python), str(venv))
        ucrt = [(n, WPT + "\\" + n, "BINARY") for n in REFUSED_ATTEMPT_1]
        self.assertEqual(len(ucrt), 41)
        self.assertEqual(BM.foreign_binaries(ours + ucrt, roots), [(d, s) for d, s, _ in ucrt])   # what refused it
        kept, dropped = BM.keep(ours + ucrt)
        self.assertEqual((kept, dropped), (ours, ucrt))
        self.assertEqual({BM.banned_reason(e[0]) for e in dropped}, {BM.OS_COMPONENT})
        self.assertEqual(BM.foreign_binaries(kept, roots), [])
        for rel in ("UCRTBASE.DLL", "numpy.libs/api-ms-win-crt-heap-l1-1-0.dll",
                    "PySide6\\api-ms-win-core-file-l1-1-0.dll"):
            self.assertEqual(BM.banned_reason(rel), BM.OS_COMPONENT, rel)              # from anywhere, any case
        for rel in ("VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "MSVCP140.dll", "PySide6/MSVCP140_2.dll"):
            self.assertIsNone(BM.banned_reason(rel), rel)                             # the Visual C++ runtime ships
        stray = [(n, WPT + "\\" + n, "BINARY") for n in ("perfcore.dll", "xperf.exe")] + \
                [("zlib1.dll", r"C:\Program Files\Git\mingw64\bin\zlib1.dll", "BINARY")]
        kept, dropped = BM.keep(ours + ucrt + stray)
        self.assertEqual(dropped, ucrt)
        self.assertEqual(BM.foreign_binaries(kept, roots), [(d, s) for d, s, _ in stray])     # still refused
        # the record check after the build: one in the application or in the one-file launcher is refused
        rec = {"roots": [str(ROOT)], "binaries": [["ucrtbase.dll", str(ROOT / "ucrtbase.dll"), "BINARY"]], "datas": [],
               "launcher_binaries": [["api-ms-win-crt-heap-l1-1-0.dll", str(ROOT / "x.dll"), "BINARY"],
                                     ["zlib1.dll", r"Z:\Git\bin\zlib1.dll", "BINARY"]]}
        problems = BM.collected_problems(rec)
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(problems[0].startswith("binary from outside this Python / venv / checkout: zlib1.dll"))
        self.assertEqual(problems[1:], [f"banned from a customer build ({BM.OS_COMPONENT}): {n}"
                                        for n in ("ucrtbase.dll", "api-ms-win-crt-heap-l1-1-0.dll")])

    def test_the_spec_record_is_checked_again_after_the_build(self):
        good = {"roots": [str(ROOT)], "binaries": [["msbot/native/rb8_norm2.dll", str(ROOT / BM.NATIVE_DLL), "BINARY"]],
                "datas": [["msbot/ui/web/index.html", str(ROOT / "x"), "DATA"]], "dropped": [], "modules": []}
        self.assertEqual(BM.collected_problems(good), [])
        bad = dict(good, binaries=good["binaries"] + [["libssl-3.dll", r"Z:\Git\bin\libssl-3.dll", "BINARY"]],
                   datas=good["datas"] + [["PySide6/qml/QtQuick/qmldir", str(ROOT / "q"), "DATA"]])
        problems = BM.collected_problems(bad)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(problems[0].startswith("binary from outside this Python / venv / checkout: libssl-3.dll"))
        self.assertTrue(problems[1].startswith("banned from a customer build (the QML tree"))

    def test_verify_refuses_a_banned_file_in_the_bundle(self):
        t = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, t, True)
        ext = {release.RB8_CATALOG: fake_rb8_catalog(t / "rb8"), release.WEB_UI: fake_web_build(t / "web")}
        bundle = t / "bundle"; BM.stage(bundle, external=ext)
        self.assertEqual(BM.verify_bundle(bundle, external=ext), [])
        for rel in ("qfluentwidgets/__init__.pyc", "PySide6/opengl32sw.dll"):
            (bundle / rel).parent.mkdir(parents=True, exist_ok=True); (bundle / rel).write_bytes(b"x")
        problems = [p for p in BM.verify_bundle(bundle, external=ext) if p.startswith("banned")]
        self.assertEqual(len(problems), 2, problems)


if __name__ == "__main__":
    unittest.main()
