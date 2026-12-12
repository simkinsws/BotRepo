"""Generic map coverage (2026-12-06): the WZ cross-check and enrichment (msbot.wz_map), the importer's WZ classes
(msbot.map_import with cosmic_root), the catalog's WZ semantics (msbot.geometry_catalog) and Smart Patrol's use of them
(msbot.smart_patrol.map_data: the map scale, ladder flags on the graph's ropes, no drop-through over a forbidFallDown
floor or anywhere on a map whose fieldLimit forbids down-jumps). Synthetic WZ files are written from catalog geometry
(no Cosmic folder needed); the lab server's real WZ data is used where present. Temp catalogs only - the repository
catalog is only read."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import cv2

from msbot import geometry_catalog as GC
from msbot import wz_map as WZ
from msbot.farm.config import FarmConfig
from msbot.map_import import import_maps
from msbot.smart_patrol import geograph as GG
from msbot.smart_patrol import jumps as JM
from msbot.smart_patrol import map_data
from msbot.smart_patrol.controller import Controller, SmartPatrolConfig
from msbot.smart_patrol.world import World

REPO = GC.ROOT
COSMIC = Path(r"C:\GIT\MapleStoryCosmicV83\Cosmic")
FSOE, MG, AT1 = "100040000", "104030001", "105050000"
MF1, HHG2 = "100040101", "104040001"                  # 0.1.6 R1: walled ground ends (MF1 both, HHG II the right one)
# SHA-256 of the 9 development maps' source files at the base of this work (ab2d43b): the import never changes them
DEV = {
    "source/100040000/104040000.json": "67b0b0332c3e188034efdf61cbec9628e2953309a77b15edfe65d08a46292b18",
    "source/100040000/104040000.png": "1f2ad9b8ec16094e04cfe39b20f478d557bb6bfc3a716929e4051f06d582cbef",
    "source/101010102/101010102.json": "4760cce19f8b85b1453f475a15bed74226039e6ae61a2e88683de66fd335f2f3",
    "source/101010102/101010102.png": "c5ce85bd755274402c96c1337fe974d1336c3364e9fd76dc6c7a5d234d061cf6",
    "source/101040001/104040001.json": "8db4534c00f4d948379005be0c5aee4f99628ba2f229bb573ee78792e0608452",
    "source/101040001/104040001.png": "6ec2243dfa19252b3b6564f1c6a4fc98a99fe622e18dc5a25d9272202457195b",
    "source/104030001/104030001.json": "448786cc94b9b6755c05f6b2d5c4b2fa8229d4c9bfba33d2fcb0911f59c08664",
    "source/104030001/104030001.png": "28e1aca6105ad9aba11a418e68ef35426ea069eb1ec1039e49ce4d14ac6362f5",
    "source/104040000/100040000.json": "22ac6089621e5da239c8fe25fcf09f9a28540acc42df3f87104bd98f538a4b1e",
    "source/104040000/100040000.png": "dcb67314e0b5b7df3e060e6e51c3de7d18921dccd7a8c15977081e6e0bffc491",
    "source/104040001/101040001.json": "529c7516f4318957f4daee10a9b2a6423a1dfff622bf1a1a4b6f528aac067bbf",
    "source/104040001/101040001.png": "039a17bc40ba115d781dd085c352f8200fa1826abbb71f6a584c2f52550e4023",
    "source/105050000/105050000.json": "18e53ac7790d160e95c378ee5061d1b64b86d88cd89f493709acc0bfb8c9cdc5",
    "source/105050000/105050000.png": "6e7baafce989e56005ae3e6151b85e9b7a120cac87b6a4233a3dbcfb5d2cbb62",
    "source/105050300/105050300.json": "95e2032e1a062375f777b5b90f51e10a20471bbf36a3fe1059405839ab773705",
    "source/105050300/105050300.png": "c5d655fc1c51de09e82c691eb446ed7758348cdf8320a4bc12cef6577ccde5a0",
    "source/107000401/107000401.json": "2e5df1595aa3e732a1dd5930ea518c3a1445cc61dae864e77cba28d1ee20b8e3",
    "source/107000401/107000401.png": "e00c079754abd649e97670397a1da14f15b2623e78c80a99a45cac5744f78243",
}
DEV_MAPS = sorted({Path(p).stem for p in DEV})


def src(mid):
    return REPO / GC.Catalog(REPO).maps[mid]["json"]


def geo_of(mid):
    return json.loads(src(mid).read_text(encoding="utf-8-sig"))


def fake_wz(geo, png_size, path, mag=4, cx=2000, cy=400, ladders=(), flags=None, walls=0, reverse=(), extra_rope=False,
            no_minimap=False, field_limit=None):
    """a WZ XML whose geometry converts back to `geo` within the dataset's rounding (world = px * 2^mag - center)."""
    s = 2 ** mag; w = lambda v, c: round(v * s - c)                                         # noqa: E731
    fh = []
    for i, (x1, y1, x2, y2) in enumerate(geo["floors"]):
        if i in reverse:
            x1, y1, x2, y2 = x2, y2, x1, y1
        p = "".join(f'<int name="{k}" value="{v}"/>' for k, v in (("forbidFallDown", 1),) if i in (flags or ()))
        a, c = w(x1, cx), w(x2, cx)
        c = c + 1 if a == c else c              # a zero-length floor is a 1 world px foothold in the game data (FSoE)
        fh.append(f'<imgdir name="{i + 1}"><int name="x1" value="{a}"/><int name="y1" value="{w(y1, cy)}"/>'
                  f'<int name="x2" value="{c}"/><int name="y2" value="{w(y2, cy)}"/>'
                  f'<int name="prev" value="{i}"/><int name="next" value="{i + 2}"/>{p}</imgdir>')
    for k in range(walls):
        fh.append(f'<imgdir name="{9000 + k}"><int name="x1" value="{k}"/><int name="y1" value="0"/><int name="x2" '
                  f'value="{k}"/><int name="y2" value="40"/><int name="prev" value="0"/><int name="next" value="0"/></imgdir>')
    ropes = list(geo["ropes"]) + ([[5.0, 5.0, 9.0, 0]] if extra_rope else [])
    lr = "".join(f'<imgdir name="{k + 1}"><int name="l" value="{int(k in ladders)}"/><int name="uf" value="1"/>'
                 f'<int name="x" value="{w(r[0], cx)}"/><int name="y1" value="{w(r[1], cy)}"/>'
                 f'<int name="y2" value="{w(r[2], cy)}"/><int name="page" value="2"/></imgdir>' for k, r in enumerate(ropes))
    mm = "" if no_minimap else (
        f'<imgdir name="miniMap"><canvas name="canvas" width="{png_size[0]}" height="{png_size[1]}"></canvas>'
        f'<int name="width" value="{round(geo["w"] * s)}"/><int name="height" value="{round(geo["h"] * s)}"/>'
        f'<int name="centerX" value="{cx}"/><int name="centerY" value="{cy}"/><int name="mag" value="{mag}"/></imgdir>')
    fl = "" if field_limit is None else f'<int name="fieldLimit" value="{field_limit}"/>'
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><imgdir name="x.img"><imgdir name="info"><int name="version" '
           f'value="10"/>{fl}</imgdir><imgdir name="foothold"><imgdir name="1"><imgdir name="0">{"".join(fh)}</imgdir>'
           f'</imgdir></imgdir><imgdir name="ladderRope">{lr}</imgdir>{mm}</imgdir>')
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(xml, encoding="utf-8")
    return path


def png_size(mid):
    im = cv2.imread(str(src(mid).with_suffix(".png"))); return im.shape[1], im.shape[0]


def one_map_catalog(d, mid, mutate=None, **wz_kw):
    """a temp catalog holding map `mid` (its folder must hold only it, e.g. MG) and a sidecar generated from a synthetic
    WZ with the right source bindings; mutate(sidecar) may change it first (a returned str is written as is)."""
    (d / "source").mkdir(); shutil.copytree(src(mid).parent, d / "source" / "m")
    fake_wz(geo_of(mid), png_size(mid), WZ.wz_file(d / "cosmic", mid), **wz_kw)
    wz = WZ.read(WZ.wz_file(d / "cosmic", mid)); c = WZ.cross_check(geo_of(mid), png_size(mid), wz)
    j, png = d / "source" / "m" / f"{mid}.json", d / "source" / "m" / f"{mid}.png"
    sc = WZ.enrichment(mid, wz, c, "p", "a", WZ.sha256(j), WZ.sha256(png))
    r = mutate(sc) if mutate else None
    sc = r if isinstance(r, str) else sc
    (d / GC.ENRICH_DIR).mkdir()
    (d / GC.ENRICH_DIR / f"{mid}.json").write_text(sc if isinstance(sc, str) else json.dumps(sc), encoding="utf-8")
    return GC.build(d), GC.Catalog(d)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True)

    def wz(self, mid, **kw):
        return WZ.read(fake_wz(geo_of(mid), png_size(mid), self.d / "wz" / f"{mid}.xml", **kw))


class TestCrossCheck(_Tmp):
    def test_a_matching_map_passes_and_its_enrichment_carries_the_lost_semantics(self):
        geo = geo_of(FSOE); wz = self.wz(FSOE, ladders=(2,), flags=(5, 6), walls=3, reverse=(0, 7))
        c = WZ.cross_check(geo, png_size(FSOE), wz)
        self.assertTrue(c["ok"], c["problems"])
        self.assertEqual((c["stats"]["wz_walls"], c["stats"]["scale"]), (3, 16))       # walls: counted, not compared
        self.assertLessEqual(c["stats"]["max_floor_err"], WZ.TOL)
        e = WZ.enrichment(FSOE, wz, c, "wz/x.img.xml", "a" * 64, "b" * 64, "c" * 64)
        self.assertEqual(e["scale"], 16.0); self.assertEqual(e["minimap"]["mag"], 4)
        self.assertEqual([r["ladder"] for r in e["ropes"]], [k == 2 for k in range(len(geo["ropes"]))])
        self.assertEqual(e["floor_flags"], {"5": {"forbidFallDown": 1}, "6": {"forbidFallDown": 1}})
        self.assertEqual(len(e["floors"]), len(geo["floors"])); self.assertEqual(e["walls"], 3)
        self.assertEqual(e["provenance"]["wz"], {"path": "wz/x.img.xml", "sha256": "a" * 64})
        self.assertEqual(WZ.summary(e)["ladders"], [2])
        self.assertEqual((e["field_limit"], WZ.summary(e)["field_limit"]), (0, 0))      # no fieldLimit in the WZ: 0

    def test_the_map_field_limit_is_carried(self):
        geo = geo_of(MG); wz = self.wz(MG, field_limit=0x20000 | 0x2)
        c = WZ.cross_check(geo, png_size(MG), wz)
        e = WZ.enrichment(MG, wz, c, "p", "a", "b", "c")
        self.assertEqual((e["field_limit"], WZ.summary(e)["field_limit"]), (0x20002, 0x20002))
        old = dict(e); del old["field_limit"]                                # a schema-1 sidecar: unknown, not 0
        self.assertIsNone(WZ.summary(old)["field_limit"])

    def test_the_footholds_x_extent_is_carried_walls_included(self):
        """schema 3: the x extent (minimap px, 0.01) of ALL WZ footholds - here the floors', within the dataset's TOL -
        and a wall foothold beyond the floors widens it; a sidecar before schema 3: unknown (None)."""
        geo = geo_of(MG); wz = self.wz(MG)
        c = WZ.cross_check(geo, png_size(MG), wz)
        e = WZ.enrichment(MG, wz, c, "p", "a", "b", "c")
        xs = [v for f in geo["floors"] for v in (f[0], f[2])]
        lo, hi = e["x_extent"]
        self.assertLessEqual(abs(lo - min(xs)), WZ.TOL); self.assertLessEqual(abs(hi - max(xs)), WZ.TOL)
        self.assertEqual((e["schema"], WZ.summary(e)["x_extent"]), (3, [lo, hi]))
        mm = wz["minimap"]; wx = round((hi + 3.0) * 2 ** mm["mag"] - mm["centerX"])         # a wall 3 px beyond
        wz["footholds"].append(dict(layer=1, group=0, id=9999, x1=wx, y1=0, x2=wx, y2=40, prev=0, next=0, flags={}))
        e = WZ.enrichment(MG, wz, c, "p", "a", "b", "c")
        self.assertEqual(e["x_extent"], [lo, round((wx + mm["centerX"]) / 2 ** mm["mag"], 2)])
        old = dict(e); del old["x_extent"]
        self.assertIsNone(WZ.summary(old)["x_extent"])

    def test_the_scale_follows_mag(self):
        geo = geo_of(MG); wz = self.wz(MG, mag=5)
        c = WZ.cross_check(geo, png_size(MG), wz)
        self.assertTrue(c["ok"], c["problems"])
        self.assertEqual(WZ.enrichment(MG, wz, c, "p", "a", "b", "c")["scale"], 32.0)

    def test_every_disagreement_is_a_mismatch_and_gets_no_enrichment(self):
        geo = geo_of(FSOE); size = png_size(FSOE)
        moved = json.loads(json.dumps(geo)); moved["floors"][10][1] += 0.3
        cases = {
            "floor moved 0.3 px": (moved, size, self.wz(FSOE)),
            "rope missing": (dict(geo, ropes=geo["ropes"][1:]), size, self.wz(FSOE)),
            "extra WZ rope": (geo, size, self.wz(FSOE, extra_rope=True)),
            "minimap width": (dict(geo, w=geo["w"] + 2), size, self.wz(FSOE)),
            "PNG vs canvas": (geo, (size[0], size[1] + 1), self.wz(FSOE)),
            "no miniMap": (geo, size, self.wz(FSOE, no_minimap=True)),
            "floor missing": (dict(geo, floors=geo["floors"][:-1]), size, self.wz(FSOE)),
        }
        for name, (g, s, wz) in cases.items():
            c = WZ.cross_check(g, s, wz)
            self.assertFalse(c["ok"], name); self.assertTrue(c["problems"], name)
            with self.assertRaises(ValueError):
                WZ.enrichment(FSOE, wz, c, "p", "a", "b", "c")

    def test_tiny_footholds_that_tie_after_rounding_are_assigned_one_to_one(self):
        """two dataset floors with the same 0.1 px values compete for two WZ footholds (the case of Monkey Swamp I)."""
        geo = dict(w=20, h=20, ropes=[], floors=[[10.6, 5.2, 10.7, 5.2], [10.6, 5.2, 10.8, 5.2]])
        wz = dict(minimap=dict(width=320, height=320, centerX=0, centerY=0, mag=4, canvas=None), ropes=[],
                  footholds=[dict(x1=169.0, y1=84.0, x2=172.0, y2=83.0), dict(x1=169.0, y1=84.0, x2=171.0, y2=84.0)])
        self.assertTrue(WZ.cross_check(geo, None, wz)["ok"])


@unittest.skipUnless((COSMIC / WZ.rel_path(FSOE)).is_file(), "the lab server's WZ data is not on this machine")
class TestLabWz(unittest.TestCase):
    def test_fsoe_against_the_lab_data_rope_2_is_the_ladder(self):
        """WZ_GEOMETRY_COMPARISON_100040000.md: 886 footholds, 7 ropes, WZ #1 (l=1) = our rope 2, mag 4, no flags."""
        wz = WZ.read(WZ.wz_file(COSMIC, FSOE)); c = WZ.cross_check(geo_of(FSOE), png_size(FSOE), wz)
        self.assertTrue(c["ok"], c["problems"])
        self.assertEqual((c["stats"]["floors"], c["stats"]["ropes"], c["stats"]["scale"]), (886, 7, 16))
        self.assertEqual([wz["ropes"][k]["l"] for k in c["rope_wz"]], [0, 0, 1, 0, 0, 0, 0])
        self.assertEqual(wz["ropes"][c["rope_wz"][2]]["id"], 1)
        self.assertFalse(any(f["flags"] for f in wz["footholds"]))

    def test_the_repository_sidecars_are_what_the_lab_data_gives_today(self):
        cat = GC.Catalog(REPO)
        for mid in DEV_MAPS + ["100040001", "222020100"]:
            p = WZ.wz_file(COSMIC, mid); wz = WZ.read(p)
            j, png = REPO / cat.maps[mid]["json"], REPO / cat.maps[mid]["png"]
            c = WZ.cross_check(json.loads(j.read_text(encoding="utf-8-sig")), png_size_of(png), wz)
            e = WZ.enrichment(mid, wz, c, WZ.rel_path(mid).as_posix(), WZ.sha256(p), WZ.sha256(j), WZ.sha256(png))
            self.assertEqual(e, cat.enrichment(mid), mid)


def png_size_of(p):
    im = cv2.imread(str(p)); return im.shape[1], im.shape[0]


class TestImporter(_Tmp):
    """a temp catalog (2 development maps), a temp dataset and a temp Cosmic folder of synthetic WZ files."""

    def setUp(self):
        super().setUp()
        self.root = self.d / "catalog"; (self.root / "source" / "base").mkdir(parents=True)
        shutil.copy(REPO / "map_names.json", self.root)
        for m in (MG,):
            shutil.copy(src(m), self.root / "source" / "base"); shutil.copy(src(m).with_suffix(".png"), self.root / "source" / "base")
        GC.build(self.root)
        self.data, self.cosmic = self.d / "dataset", self.d / "cosmic"
        for m in (MG, FSOE, AT1, "105050300", "101010102"):
            sub = self.data / f"f{m}"; sub.mkdir(parents=True)
            shutil.copy(src(m), sub / f"{m}.json"); shutil.copy(src(m).with_suffix(".png"), sub / f"{m}.png")
        fake_wz(geo_of(MG), png_size(MG), WZ.wz_file(self.cosmic, MG))
        fake_wz(geo_of(FSOE), png_size(FSOE), WZ.wz_file(self.cosmic, FSOE), ladders=(2,), flags=(3,))
        moved = geo_of(AT1); moved["floors"][4][0] += 1.0                                   # the WZ disagrees
        fake_wz(moved, png_size(AT1), WZ.wz_file(self.cosmic, AT1))
        fake_wz(geo_of("101010102"), png_size("101010102"), WZ.wz_file(self.cosmic, "101010102"))
        (self.data / "f101010102" / "101010102.json").write_text('{"w": 0, "h": 0, "floors": [], "ropes": []}')
        # 105050300: no WZ file at all

    def tree(self, d):
        return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(d).rglob("*") if p.is_file()}

    def test_classes_dry_run_writes_nothing(self):
        before = (self.tree(self.root), self.tree(self.data), self.tree(self.cosmic))
        rep = import_maps(self.data, self.root, cosmic_root=self.cosmic)
        st = {r.map_id: r.status for r in rep.rows}
        self.assertEqual(st, {MG: "IDENTICAL", FSOE: "NEW", AT1: "REJECTED_MISMATCH", "105050300": "NO_WZ",
                              "101010102": "INVALID"})
        self.assertEqual(before, (self.tree(self.root), self.tree(self.data), self.tree(self.cosmic)))

    def test_apply_imports_byte_identical_files_with_sidecars_and_rejects_the_rest(self):
        data_before, cosmic_before = self.tree(self.data), self.tree(self.cosmic)
        rep = import_maps(self.data, self.root, apply=True, cosmic_root=self.cosmic)
        self.assertIsNone(rep.error); self.assertEqual(rep.imported, [FSOE]); self.assertEqual(sorted(rep.enriched), [FSOE, MG])
        cat = GC.Catalog(self.root); self.assertFalse(GC.is_stale(self.root))
        self.assertEqual(cat.valid(), [FSOE, MG])                                       # nothing forced through
        for kind in ("json", "png"):
            self.assertEqual((self.root / cat.maps[FSOE][kind]).read_bytes(),
                             (self.data / f"f{FSOE}" / f"{FSOE}.{kind}").read_bytes())    # byte-identical copy
        self.assertEqual(cat.scale(FSOE), 16.0); self.assertEqual(cat.scale(MG), 16.0)
        self.assertEqual([i for i, v in enumerate(cat.ladders(FSOE)) if v], [2])
        self.assertEqual(cat.floor_flags(FSOE), {3: {"forbidFallDown": 1}})
        e = cat.enrichment(FSOE)
        self.assertEqual(e["provenance"]["wz"]["path"], "wz/Map.wz/Map/Map1/100040000.img.xml")
        self.assertEqual(e["provenance"]["dataset"]["json_sha256"], WZ.sha256(self.root / cat.maps[FSOE]["json"]))
        self.assertEqual((self.tree(self.data), self.tree(self.cosmic)), (data_before, cosmic_before))   # only read
        again = import_maps(self.data, self.root, apply=True, cosmic_root=self.cosmic)               # idempotent
        self.assertEqual((again.imported, sorted(again.enriched)), ([], [FSOE, MG]))
        self.assertEqual(GC.Catalog(self.root).index["maps"], cat.index["maps"])

    def test_a_sidecar_of_other_source_bytes_is_ignored_and_reported(self):
        import_maps(self.data, self.root, apply=True, cosmic_root=self.cosmic)
        p = self.root / GC.Catalog(self.root).maps[FSOE]["json"]
        j = json.loads(p.read_text(encoding="utf-8-sig")); j["floors"][0][0] += 0.1; p.write_text(json.dumps(j))
        idx = GC.build(self.root); cat = GC.Catalog(self.root)
        self.assertEqual(idx["report"]["enrichment_stale"], [f"enrichment/{FSOE}.json"])
        self.assertTrue(cat.has(FSOE)); self.assertIsNone(cat.scale(FSOE)); self.assertIsNone(cat.ladders(FSOE))
        self.assertIsNone(cat.floor_flags(FSOE)); self.assertIsNone(cat.enrichment(FSOE))

    def test_without_cosmic_root_the_importer_is_unchanged(self):
        rep = import_maps(self.data, self.root)
        st = {r.map_id: r.status for r in rep.rows}
        self.assertEqual(st[AT1], "NEW"); self.assertEqual(st["105050300"], "NEW")
        self.assertTrue(all(r.sidecar is None and r.wz is None for r in rep.rows))


class TestRepositoryCatalog(unittest.TestCase):
    cat = GC.Catalog(REPO)

    def test_the_development_maps_source_bytes_are_unchanged(self):
        self.assertEqual({p: WZ.sha256(REPO / p) for p in DEV}, DEV)

    def test_every_map_is_valid_cross_checked_and_scaled_by_its_mag(self):
        self.assertFalse(GC.is_stale(REPO))
        self.assertEqual(self.cat.index["summary"]["invalid"], 0)
        self.assertTrue(set(DEV_MAPS) <= set(self.cat.valid()))
        for mid in self.cat.valid():
            w = self.cat.maps[mid]["wz"]
            self.assertEqual(w["scale"], 2.0 ** w["mag"], mid)
            self.assertEqual(len(self.cat.ladders(mid)), self.cat.maps[mid]["ropes"], mid)
            self.assertIsNotNone(self.cat.field_limit(mid), mid)
            self.assertIsNotNone(self.cat.x_extent(mid), mid)
        self.assertEqual([i for i, v in enumerate(self.cat.ladders(FSOE)) if v], [2])

    def test_the_footholds_x_extent_is_the_floors_extent_on_278_maps(self):
        """the real WZ data (schema 3): on 278 of the 299 maps the extent of ALL footholds equals the dataset floors'
        extent within TOL (Monkey Forest I and HHG II included); on 21 the footholds (walls) reach beyond the floors -
        why it is taken from the WZ data, never from the floors."""
        same, beyond = 0, []
        for mid in self.cat.valid():
            xs = [v for f in geo_of(mid)["floors"] for v in (f[0], f[2])]
            lo, hi = self.cat.x_extent(mid)
            self.assertTrue(lo <= min(xs) + WZ.TOL and hi >= max(xs) - WZ.TOL, mid)   # never inside the floors
            if abs(min(xs) - lo) <= WZ.TOL + 1e-9 and abs(max(xs) - hi) <= WZ.TOL + 1e-9:
                same += 1
            else:
                beyond.append(mid)
        self.assertEqual((same, len(beyond)), (278, 21))
        self.assertIn(AT1, beyond)                                           # its left floor end is not the extent
        self.assertEqual((self.cat.x_extent(MF1), self.cat.x_extent(HHG2)), ((2.5, 112.88), (2.56, 114.31)))

    def test_sidecars_name_no_developer_path(self):
        for mid in self.cat.valid():
            e = self.cat.enrichment(mid)
            self.assertEqual(e["provenance"]["wz"]["path"], WZ.rel_path(mid).as_posix(), mid)
        raw = (REPO / "catalog.json").read_text(encoding="utf-8")
        self.assertNotIn(":\\\\", raw); self.assertNotIn(":/", raw)


class TestSmartPatrolUse(unittest.TestCase):
    cat = GC.Catalog(REPO)

    def test_consumers_that_do_not_ask_see_the_geometry_as_before(self):
        j = GG.load(src(FSOE))
        self.assertFalse({"ladder", "no_fall_down", "wall_ends"} & set(j))
        self.assertFalse(any("ladder" in r for r in GG.build(j)["ropes"]))
        self.assertEqual(World(j).no_fall, {}); self.assertEqual(World(j).walled, {})

    def test_map_data_sets_the_scale_and_puts_the_ladder_flag_on_the_ropes(self):
        j, fc, info = map_data.load(self.cat, FSOE, FarmConfig())
        self.assertEqual((fc.screen_px_per_minimap_px, info["scale_source"], info["ladders"]), (16.0, "wz", 1))
        self.assertEqual([r["i"] for r in GG.build(j)["ropes"] if r["ladder"]], [2])
        self.assertEqual(fc, FarmConfig())                                   # mag 4 = the default 16: no change

    def test_without_wz_semantics_the_default_scale_stays_with_a_warning(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        (d / "source").mkdir(); shutil.copytree(src(MG).parent, d / "source" / "m"); GC.build(d)
        cat = GC.Catalog(d)
        with self.assertLogs("msbot.smart_patrol", "WARNING"):
            j, fc, info = map_data.load(cat, MG, FarmConfig())
        self.assertEqual((fc, info["scale_source"]), (FarmConfig(), "default")); self.assertNotIn("ladder", j)

    def test_another_mag_changes_the_scale_and_the_jump_physics(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        (d / "source").mkdir(); shutil.copytree(src(MG).parent, d / "source" / "m")
        fake_wz(geo_of(MG), png_size(MG), WZ.wz_file(d / "cosmic", MG), mag=5)
        wz =WZ.read(WZ.wz_file(d / "cosmic", MG)); c = WZ.cross_check(geo_of(MG), png_size(MG), wz)
        j, png = d / "source" / "m" / f"{MG}.json", d / "source" / "m" / f"{MG}.png"
        (d / GC.ENRICH_DIR).mkdir()
        (d / GC.ENRICH_DIR / f"{MG}.json").write_text(json.dumps(WZ.enrichment(MG, wz, c, "p", "a", WZ.sha256(j), WZ.sha256(png))))
        GC.build(d); cat = GC.Catalog(d)
        geo, fc, info = map_data.load(cat, MG, FarmConfig())
        self.assertEqual((fc.screen_px_per_minimap_px, info["scale_source"]), (32.0, "wz"))
        ctl = Controller(geo, fc, SmartPatrolConfig(enabled=True))
        self.assertAlmostEqual(ctl.jump_px, JM.JUMP_WORLD_PX / 32.0)

    def test_a_sidecar_that_parses_but_is_wrong_degrades_to_no_wz_data_with_a_warning(self):
        """review m4: wrong types or values in a sidecar never reach map_data.load - the catalog ignores that sidecar
        (reported, warning on the map) and the map loads as a map without WZ semantics (default scale, warning)."""
        def put(k, v):
            return lambda sc: sc.__setitem__(k, v)
        for name, mutate in (("scale text", put("scale", "x")), ("scale bool", put("scale", True)),
                             ("scale vs mag", put("scale", 8.0)), ("ladder index", lambda sc: sc["ropes"].append(
                                 dict(wz=1, ladder=True, uf=1, page=1))),
                             ("floor flag key", put("floor_flags", {"x": {"forbidFallDown": 1}})),
                             ("floor flag range", put("floor_flags", {"99999": {"forbidFallDown": 1}})),
                             ("field limit", put("field_limit", "big")), ("x extent order", put("x_extent", [9.0, 1.0])),
                             ("x extent text", put("x_extent", "wide")), ("x extent short", put("x_extent", [1.0])),
                             ("not json", lambda sc: "{not json")):
            with self.subTest(name):
                d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
                idx, cat = one_map_catalog(d, MG, mutate)
                self.assertNotIn("wz", cat.maps[MG])
                self.assertEqual([r[0] for r in idx["report"]["enrichment_unreadable"]], [f"{GC.ENRICH_DIR}/{MG}.json"])
                self.assertTrue(any(w.startswith("WZ enrichment ignored: unreadable")
                                    for w in cat.maps[MG]["warnings"]))
                self.assertIsNone(cat.scale(MG)); self.assertIsNone(cat.field_limit(MG))
                self.assertIsNone(cat.x_extent(MG))
                with self.assertLogs("msbot.smart_patrol", "WARNING"):
                    j, fc, info = map_data.load(cat, MG, FarmConfig())
                self.assertEqual((fc, info["scale_source"]), (FarmConfig(), "default")); self.assertNotIn("ladder", j)
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        idx, cat = one_map_catalog(d, MG)                                    # the unchanged sidecar is served
        self.assertEqual((idx["report"]["enrichment_unreadable"], cat.scale(MG)), ([], 16.0))

    def test_an_unknown_or_unusable_x_extent_is_none(self):
        """a schema-2 sidecar (no x_extent) keeps the rest of its WZ data; the accessor never raises on an index value
        it cannot use (NIT: TypeError / ValueError / KeyError / AttributeError -> None)."""
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        _, cat = one_map_catalog(d, MG, lambda sc: sc.pop("x_extent"))
        self.assertIsNone(cat.x_extent(MG)); self.assertEqual(cat.scale(MG), 16.0)
        bad = ({}, {"wz": None}, {"wz": "text"}, {"wz": {}}, {"wz": {"x_extent": 5}}, {"wz": {"x_extent": ["a", 1]}},
               {"wz": {"x_extent": [2.0, 1.0]}}, {"wz": {"x_extent": [1.0, 2.0, 3.0]}})
        cat.maps = {str(k): v for k, v in enumerate(bad + ({"wz": {"x_extent": [1, 2]}},))}
        self.assertEqual([cat.x_extent(m) for m in sorted(cat.maps)], [None] * 8 + [(1.0, 2.0)])
        self.assertIsNone(cat.x_extent("999999999"))

    def test_an_unknown_field_limit_applies_no_map_wide_limit_and_says_unknown(self):
        """review m3: a schema-1 sidecar (no field_limit) keeps its scale, ladder and foothold flags; the unknown
        fieldLimit is None in info (wz_map.summary's name for unknown), warned, and adds no map-wide drop limit."""
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        def schema_1(sc):
            del sc["field_limit"]
        _, cat = one_map_catalog(d, MG, schema_1, flags=(2,), field_limit=0x20000)
        self.assertIsNone(cat.field_limit(MG)); self.assertEqual(cat.scale(MG), 16.0)   # the rest of the WZ data stays
        with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
            j, fc, info = map_data.load(cat, MG, FarmConfig())
        self.assertTrue(any("fieldLimit is unknown" in m for m in lg.output))
        self.assertEqual((info["scale_source"], info["no_jump_down"], j["no_fall_down"]), ("wz", None, [2]))
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        _, cat = one_map_catalog(d, MG, flags=(2,), field_limit=0x20000)    # known: every floor
        j, _, info = map_data.load(cat, MG, FarmConfig())
        self.assertEqual((info["no_jump_down"], j["no_fall_down"]), (True, list(range(len(j["floors"])))))
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        _, cat = one_map_catalog(d, MG, flags=(2,))                          # known 0: the floor flag only
        j, _, info = map_data.load(cat, MG, FarmConfig())
        self.assertEqual((info["no_jump_down"], j["no_fall_down"]), (False, [2]))

    def test_no_drop_through_take_off_over_a_forbid_fall_down_floor(self):
        """every map with the flag (real WZ data): the raw drop-through candidates never start over a flagged floor;
        the same geometry without the semantics has such candidates (the rule removes them)."""
        flagged = [m for m in self.cat.valid() if self.cat.floor_flags(m)]
        self.assertTrue(flagged)
        jump = JM.rise_px(16.0) - JM.MARGIN; removed = 0
        for mid in flagged:
            j, _, _ = map_data.load(self.cat, mid, FarmConfig()); w = World(j)
            for p, es in JM.drop_edges(w, jump).items():
                for e in es:
                    if e.kind == "drop":
                        x = e.lo
                        while x <= e.hi + 1e-9:
                            self.assertFalse(w.no_fall_at(p, x), (mid, e)); x += 0.5
            plain = World(GG.load(src(mid)))
            removed += sum(1 for p, es in JM.drop_edges(plain, jump).items() for e in es
                           if e.kind == "drop" and any(w.no_fall_at(p, e.lo + 0.5 * k) for k in range(int((e.hi - e.lo) / 0.5) + 1)))
        self.assertGreater(removed, 0)

    def test_a_map_whose_field_limit_forbids_down_jumps_plans_no_drop_through(self):
        """every map whose WZ fieldLimit has CANNOTJUMPDOWN (real WZ data): no drop-through candidate at all, walk-off
        candidates unchanged; the same geometry without the semantics has drop-throughs (the rule removes them)."""
        maps = [m for m in self.cat.valid() if (self.cat.field_limit(m) or 0) & map_data.CANNOT_JUMP_DOWN]
        self.assertTrue(maps)
        self.assertFalse(set(maps) & set(DEV_MAPS))                         # the development maps are not affected
        jump = JM.rise_px(16.0) - JM.MARGIN; removed = 0
        edges = lambda w: {(p, e.to, e.kind, e.lo, e.hi) for p, es in JM.drop_edges(w, jump).items() for e in es}  # noqa: E731
        for mid in maps:
            j, _, info = map_data.load(self.cat, mid, FarmConfig())
            self.assertTrue(info["no_jump_down"], mid)
            a, b = edges(World(GG.load(src(mid)))), edges(World(j))
            self.assertFalse([e for e in b if e[2] == "drop"], mid)
            self.assertEqual({e for e in a if e[2] != "drop"}, {e for e in b if e[2] != "drop"}, mid)
            removed += len(a - b)
        self.assertGreater(removed, 0)
        geo, fc, _ = map_data.load(self.cat, maps[0], FarmConfig())          # the controller's planned and exit drops
        ctl = Controller(geo, fc, SmartPatrolConfig(enabled=True))
        self.assertFalse([e for d in (ctl.drop_edges, ctl.exit_drops) for es in d.values() for e in es if e.kind == "drop"])

    @staticmethod
    def ground(w):
        return max(w.spans, key=lambda p: max(s[1] for s in w.segs[p]))           # the lowest platform

    def test_r1_monkey_forest_i_ground_ends_are_walls_from_the_real_wz_chain(self):
        """0.1.6 R1: the real sidecar's foothold chain (prev of the ground's first floor, next of its last one: a WZ
        wall) - both ends of Monkey Forest I's ground; the per-map orientation check passes."""
        j, _, info = map_data.load(self.cat, MF1, FarmConfig())
        self.assertIn("wall_ends", j); self.assertGreater(info["wall_ends"], 0)
        self.assertFalse([n for n in info["notes"] if "wall data" in n])
        w = World(j); g = self.ground(w); a, b = w.spans[g][0]
        self.assertEqual((w.wall_end(g, 50.0, "left"), w.wall_end(g, 50.0, "right")), ((a, 88.5), (b, 88.5)))
        self.assertEqual((a, b), (2.5, 112.9))
        left = [i for i, f in enumerate(j["floors"]) if (f[0], f[1]) == (a, 88.5)]
        self.assertEqual([j["wall_ends"][i] for i in left], [[True, False]])      # stored order: the x1 end
        self.assertIsNone(World(GG.load(src(MF1))).wall_end(g, 50.0, "left"))     # the plain source: no wall data

    def test_r1_open_ground_ends_stay_uncertain(self):
        """FSoE: no floor of the map continues into a wall (its ground's ends are open: prev / next 0); HHG II's ground
        chain ends in a WZ wall at both ends (the real chain: the first floor's prev and the last floor's next are no
        floor's id)."""
        j, _, info = map_data.load(self.cat, FSOE, FarmConfig())
        self.assertEqual((j["wall_ends"], info["wall_ends"]), ({}, 0))
        w = World(j); g = self.ground(w)
        self.assertEqual([w.wall_end(g, 100.0, s) for s in ("left", "right")], [None, None])
        j, _, _ = map_data.load(self.cat, HHG2, FarmConfig())
        w = World(j); g = self.ground(w); a, b = w.spans[g][0]
        self.assertEqual([w.wall_end(g, (a + b) / 2, s) for s in ("left", "right")], [(a, 105.6), (b, 109.4)])

    def test_r1_the_orientation_check_refuses_the_whole_map(self):
        """a floor stored against its WZ chain (reversed) is caught by its links: no wall data for the map at all."""
        j = GG.load(src(MF1)); chain = self.cat.floor_chain(MF1)
        walls, why = WZ.wall_ends(j["floors"], chain)
        self.assertIsNone(why); self.assertEqual(walls[3], [True, False])
        k = next(i for i, c in enumerate(chain) if c[3] in {d[2] for d in chain} and c[4] in {d[2] for d in chain})
        bad = [list(f) for f in j["floors"]]; bad[k] = bad[k][2:] + bad[k][:2]                 # one floor reversed
        walls, why = WZ.wall_ends(bad, chain)
        self.assertIsNone(walls); self.assertIn("do not join their floors end to start", why)
        for name, ch in (("missing", None), ("short", chain[:-1]), ("not ints", [c[:4] + ["x"] for c in chain]),
                         ("twice", [c[:2] + [chain[0][2]] + c[3:] for c in chain])):
            with self.subTest(name):
                self.assertIsNone(WZ.wall_ends(j["floors"], ch)[0])

    def test_r1_synthetic_chain_walls_and_open_ends(self):
        floors = [[0.0, 5.0, 2.0, 5.0], [2.0, 5.0, 4.0, 5.0], [9.0, 5.0, 7.0, 5.0]]   # the third stored right to left
        chain = [[1, 1, 10, 99, 11], [1, 1, 11, 10, 98], [1, 1, 12, 0, 97]]       # 99 / 98 / 97: walls, 0: open
        self.assertEqual(WZ.wall_ends(floors, chain), ({0: [True, False], 1: [False, True], 2: [False, True]}, None))
        w = World({"w": 10, "h": 10, "floors": floors, "ropes": [], "wall_ends": {0: [True, False], 1: [False, True],
                                                                                   2: [False, True]}})
        p0, p2 = (next(p for p, ss in w.segs.items() if any(s[0] == x for s in ss)) for x in (0.0, 7.0))
        self.assertEqual((w.wall_end(p0, 1.0, "left"), w.wall_end(p0, 1.0, "right")), ((0.0, 5.0), (4.0, 5.0)))
        self.assertEqual((w.wall_end(p2, 8.0, "left"), w.wall_end(p2, 8.0, "right")), ((7.0, 5.0), None))

    def test_r1_no_usable_chain_or_no_enrichment_means_no_wall_data(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        _, cat = one_map_catalog(d, MG, lambda sc: sc.__setitem__("floors", None))
        with self.assertLogs("msbot.smart_patrol", "WARNING") as lg:
            j, _, info = map_data.load(cat, MG, FarmConfig())
        self.assertNotIn("wall_ends", j); self.assertIsNone(info["wall_ends"])
        self.assertEqual(info["scale_source"], "wz")
        self.assertTrue(any("no WZ wall data (no usable WZ foothold chain" in m for m in lg.output))
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        (d / "source").mkdir(); shutil.copytree(src(MG).parent, d / "source" / "m"); GC.build(d)
        with self.assertLogs("msbot.smart_patrol", "WARNING"):
            j, _, info = map_data.load(GC.Catalog(d), MG, FarmConfig())
        self.assertNotIn("wall_ends", j); self.assertIsNone(info["wall_ends"])
        self.assertIsNone(GC.Catalog(d).floor_chain(MG))

    def test_a_rope_top_beside_a_joined_gap_no_longer_crashes_the_drop_planner(self):
        """8 imported maps raised TypeError in jumps.drop_edges (a rope top next to a gap inside a joined span)."""
        for mid in ("100000202", "101020006", "105070400"):
            if self.cat.has(mid):
                Controller(GG.load(src(mid)), FarmConfig(), SmartPatrolConfig(enabled=True))


if __name__ == "__main__":
    unittest.main()
