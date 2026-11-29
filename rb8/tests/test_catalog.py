"""Tests for rb8.catalog (frozen R-B8 rbcatalog.py) (offline; temp folders; the user's catalog is only read, in the regression test).
    python -m unittest rb8.tests.test_catalog -v      (from the repository root)"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from rb8 import catalog as RC  # noqa: E402  (packaged copy of the frozen rbcatalog.py)

REAL = Path(os.environ.get("RB8_CATALOG", r"C:\GIT\MAPLE_BOT_CONTEXT\MONSTER_INDEX_TEST\Monster_test"))


def sprite(kind, seed=0, w=40, h=34):
    rng = np.random.default_rng(seed)
    img = np.zeros((h, w, 4), np.uint8); img[..., :3] = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
    if kind == "opaque":
        img[4:h - 4, 4:w - 4, 3] = 255
    elif kind == "semi":
        img[4:h - 4, 4:w - 4, 3] = 200; img[4, 4:w - 4, 3] = 255          # body 78 %, thin opaque outline
    elif kind == "thin":
        img[:, w // 2 - 3:w // 2 + 3, 3] = 255                             # 6 px wide: no 12x12 rectangle
    return img


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src, self.cache = self.tmp / "src", self.tmp / "cache"; self.src.mkdir()

    def monster(self, mid, maps, frames, meta_extra=None, compression=3):
        d = self.src / mid; d.mkdir(exist_ok=True)
        meta = {"name": f"m{mid}", "frames": list(frames), "maps": maps, **(meta_extra or {})}
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        for f, img in frames.items():
            ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, compression]); (d / f"{f}.png").write_bytes(buf)

    def load(self, **kw):
        return RC.Catalog(self.src, self.cache, **kw).load()


class TestCatalog(Base):
    def setUp(self):
        super().setUp()
        self.monster("100", [104030001, 1000000], {"stand_0": sprite("opaque", 1), "move_0": sprite("opaque", 2)})
        self.monster("200", [104030001], {"stand_0": sprite("semi", 3)})

    def test_cold_then_warm_reuse(self):
        a = self.load(); self.assertEqual(a.info["status"], "built")
        b = self.load(); self.assertEqual(b.info["status"], "reused")
        self.assertEqual(set(a.refs), set(b.refs))
        for k in a.refs:
            self.assertTrue(np.array_equal(a.refs[k]["bgr"], b.refs[k]["bgr"]))
            self.assertTrue(np.array_equal(a.refs[k]["gray"], b.refs[k]["gray"]))
        self.assertEqual(b.sprites["200/stand_0"]["kind"], "mostly_opaque")        # approach A cached too

    def test_map_ids_normalised_and_statuses(self):
        c = self.load()
        st, refs = c.references_for_map("104030001"); self.assertEqual((st, len(refs)), ("ok", 3))
        self.assertEqual(c.references_for_map(1000000)[0], "ok")                   # 001000000
        self.assertEqual(c.references_for_map("999")[0], "unknown_map")
        self.assertEqual(c.references_for_map("abc")[0], "invalid_map_id")

    def test_corruption_recovery(self):
        self.load(); man, npz = self.cache / "manifest.json", self.cache / "refs.npz"
        with open(npz, "r+b") as f:
            f.truncate(100)
        c = self.load(); self.assertEqual(c.info["status"], "built"); self.assertIn("refs.npz", c.info["reason"])
        man.write_text('{"rules": {', encoding="utf-8")                             # half-written manifest
        c = self.load(); self.assertEqual(c.info["status"], "built"); self.assertIn("manifest", c.info["reason"])
        npz.unlink(); c = self.load(); self.assertEqual(c.info["status"], "built")
        (self.cache / "manifest.json.tmp").write_text("garbage", encoding="utf-8")  # leftover of an interrupted write
        self.assertEqual(self.load().info["status"], "reused")

    def test_foreign_npz_is_rejected(self):
        self.load(); np.savez(self.cache / "refs.npz", x=np.zeros(3))
        c = self.load(); self.assertEqual((c.info["status"], c.info["reason"]), ("built", "refs.npz does not match the manifest"))

    def test_metadata_change_updates_index_and_reuses_refs(self):
        a = self.load(); self.assertNotIn("100040000", a.by_map)
        meta = json.loads((self.src / "200" / "meta.json").read_text()); meta["maps"].append(100040000)
        (self.src / "200" / "meta.json").write_text(json.dumps(meta))
        b = self.load(); self.assertEqual(b.info["status"], "built"); self.assertIn("meta.json", b.info["reason"])
        self.assertEqual(b.by_map["100040000"], ["200"])
        self.assertEqual(set(a.refs), set(b.refs))
        self.assertEqual(self.load().info["status"], "reused")

    def test_touched_file_is_reused(self):
        self.load(); p = self.src / "100" / "stand_0.png"; os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 10**9))
        self.assertEqual(self.load().info["status"], "reused")
        self.assertEqual(self.load().info["status"], "reused")

    def test_sprite_content_change_rebuilds_that_reference(self):
        a = self.load(); old = a.sprites["100/stand_0"]["ref"]
        cv2.imwrite(str(self.src / "100" / "stand_0.png"), sprite("opaque", 99))
        b = self.load(); self.assertIn("100/stand_0.png", b.info["reason"])
        self.assertNotEqual(b.sprites["100/stand_0"]["ref"], old); self.assertNotIn(old, b.refs)

    def test_rules_change_rebuilds(self):
        self.load(); c = self.load(rules=dict(RC.RULES, alpha_cut=230))
        self.assertEqual((c.info["status"], c.info["reason"]), ("built", "reference rules changed"))
        self.assertEqual(c.sprites["200/stand_0"]["kind"], "unsupported")         # body 200 < 230


class TestBadAssets(Base):
    def test_malformed_and_missing_are_isolated(self):
        self.monster("100", [1], {"stand_0": sprite("opaque", 1)})
        self.monster("300", [1], {"stand_0": sprite("opaque", 2), "gone": sprite("opaque", 3)})
        (self.src / "300" / "gone.png").unlink()
        (self.src / "400").mkdir(); (self.src / "400" / "meta.json").write_text("{not json")
        (self.src / "500").mkdir(); (self.src / "500" / "meta.json").write_text("[1, 2]")
        (self.src / "abc").mkdir()
        self.monster("600", [1, "x"], {"stand_0": sprite("opaque", 4)})
        (self.src / "600" / "bad.png").write_bytes(b"not a png")
        meta = json.loads((self.src / "600" / "meta.json").read_text()); meta["frames"].append("bad")
        (self.src / "600" / "meta.json").write_text(json.dumps(meta))
        c = self.load(); issues = {(p["where"], p["issue"].split(":")[0]) for p in c.problems}
        self.assertIn(("300/gone", "sprite missing or unreadable"), issues)
        self.assertIn(("400", "meta.json unreadable"), issues)
        self.assertIn(("500", "meta.json must be an object with 'frames' and 'maps' lists"), issues)
        self.assertIn(("abc", "folder name is not a numeric monster id"), issues)
        self.assertIn(("600/bad", "not a readable RGBA PNG"), issues)
        self.assertIn(("600", "invalid map id 'x'"), issues)
        self.assertEqual(sorted(c.monsters), ["100", "300", "600"])                 # good assets still loaded
        self.assertEqual(c.monsters["300"]["frames"], ["stand_0"])
        self.assertEqual(self.load().info["status"], "reused")                     # problems persist in the cache
        self.assertEqual(len(self.load().problems), len(c.problems))

    def test_duplicate_identities_share_one_reference(self):
        img = sprite("opaque", 7)
        self.monster("100", [1], {"stand_0": img, "move_0": img}, compression=1)
        self.monster("200", [1, 2], {"stand_0": img}, compression=9)              # same pixels, different file bytes
        c = self.load()
        keys = {c.sprites[n]["ref"] for n in ("100/stand_0", "100/move_0", "200/stand_0")}
        self.assertEqual(len(keys), 1); self.assertEqual(len(c.refs), 1)
        st, refs = c.references_for_map(1); self.assertEqual((st, len(refs)), ("ok", 1))
        self.assertEqual(refs[0]["monsters"], {"100", "200"})                      # associations preserved
        self.assertEqual(c.by_map["000000002"], ["200"])
        self.assertEqual(len(c.sprites), 3)                                        # every identity kept

    def test_unsupported_assets_and_statuses(self):
        self.monster("100", [5], {"stand_0": sprite("thin", 1)})
        self.monster("200", [6], {"stand_0": sprite("thin", 2)})
        self.monster("300", [6], {"stand_0": sprite("opaque", 3)})
        c = self.load()
        self.assertEqual(c.sprites["100/stand_0"]["kind"], "unsupported")
        self.assertEqual(c.references_for_map(5), ("no_usable_references", []))
        self.assertEqual(c.references_for_map(6)[0], "partial")
        self.assertEqual(c.unsupported_monsters(), ["100", "200"])


class TestEdgeCases(Base):
    """R-B8 acceptance: valid JSON with missing / wrongly typed fields, and read failures while scanning / hashing."""
    def setUp(self):
        super().setUp()
        self.monster("100", [1], {"stand_0": sprite("opaque", 1), "move_0": sprite("semi", 2)})
        self.load(); self.man = self.cache / "manifest.json"

    def rewrite(self, fn):
        m = json.loads(self.man.read_text(encoding="utf-8")); m = fn(m)
        self.man.write_text(json.dumps(m), encoding="utf-8")

    def assert_rebuilt(self):
        c = self.load(); self.assertEqual(c.info["status"], "built", c.info)
        self.assertEqual(len(c.sprites), 2); self.assertEqual(self.load().info["status"], "reused")

    def test_missing_required_fields(self):
        for field in ("files", "sprites", "monsters", "by_map", "refs", "problems", "npz_sha1", "rules"):
            with self.subTest(field=field):
                self.rewrite(lambda m: {k: v for k, v in m.items() if k != field}); self.assert_rebuilt()

    def test_invalid_field_types(self):
        cases = {"not an object": lambda m: [1, 2, 3],
                 "files list": lambda m: dict(m, files=[1]),
                 "file entry not a list": lambda m: dict(m, files={k: "x" for k in m["files"]}),
                 "sprites wrong": lambda m: dict(m, sprites={k: 5 for k in m["sprites"]}),
                 "refs list": lambda m: dict(m, refs=[]),
                 "by_map wrong": lambda m: dict(m, by_map={"000000001": "100"}),
                 "problems dict": lambda m: dict(m, problems={}),
                 "sprite ref unknown": lambda m: dict(m, sprites={k: dict(v, ref="feed") for k, v in m["sprites"].items()})}
        for name, fn in cases.items():
            with self.subTest(case=name):
                self.rewrite(fn); self.assert_rebuilt()

    def test_read_failure_while_scanning(self):
        from unittest import mock
        real_stat = Path.stat
        def flaky(p, *a, **k):
            if p.name == "move_0.png":
                raise PermissionError("locked")
            return real_stat(p, *a, **k)
        (self.cache / "manifest.json").unlink()
        with mock.patch.object(Path, "stat", flaky):
            c = self.load()
        self.assertEqual(c.info["status"], "built")
        self.assertIn("stand_0", c.monsters["100"]["frames"])

    def test_read_failure_while_hashing_changed_file(self):
        from unittest import mock
        p = self.src / "100" / "stand_0.png"; os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 10**9))
        real = Path.read_bytes
        def flaky(q):
            if q.name == "stand_0.png":
                raise PermissionError("locked")
            return real(q)
        with mock.patch.object(Path, "read_bytes", flaky):
            c = self.load()
        self.assertEqual(c.info["status"], "built")
        self.assertIn(("100/stand_0", "sprite missing or unreadable"), {(x["where"], x["issue"]) for x in c.problems})
        self.assertEqual(self.load().info["status"], "built")          # readable again -> rebuilt, problem gone
        self.assertEqual(self.load().problems, [])

    def test_read_failure_while_writing_manifest(self):
        from unittest import mock
        (self.src / "100" / "extra.png").write_bytes(b"unlisted")     # unlisted file: hashed only for the manifest
        real = Path.read_bytes
        def flaky(q):
            if q.name == "extra.png":
                raise PermissionError("locked")
            return real(q)
        with mock.patch.object(Path, "read_bytes", flaky):
            c = self.load()
        self.assertEqual(c.info["status"], "built")
        self.assertEqual(self.load().info["status"], "built")          # unknown hash is verified once ...
        self.assertEqual(self.load().info["status"], "reused")         # ... then reused


@unittest.skipUnless(REAL.is_dir(), "user catalog not present")
class TestRegressionOnRealCatalog(Base):
    def test_same_references_as_previous_rules(self):
        """Every sprite of the real catalog gets the same reference as the R-B3 rule (rbcache) / R-B6 approach A."""
        from rb8.tests import reference_rules as rbcache
        c = RC.Catalog(REAL, self.cache).load()
        checked = 0
        for name, s in c.sprites.items():
            mid, f = name.split("/")
            img = cv2.imread(str(REAL / mid / f"{f}.png"), cv2.IMREAD_UNCHANGED); a = img[..., 3]
            x, y, w, h = rbcache.largest_opaque_rect(a)
            if min(w, h) >= rbcache.MIN_SIDE:
                want = ("opaque", img[y:y + h, x:x + w, :3])
            else:
                x, y, w, h = rbcache.largest_opaque_rect(((a >= 179) * 255).astype(np.uint8))
                want = ("mostly_opaque", img[y:y + h, x:x + w, :3]) if min(w, h) >= rbcache.MIN_SIDE else ("unsupported", None)
            self.assertEqual(s["kind"], want[0], name)
            if want[1] is not None:
                self.assertTrue(np.array_equal(c.refs[s["ref"]]["bgr"], want[1]), name); checked += 1
        self.assertGreater(checked, 1000)


if __name__ == "__main__":
    unittest.main()
