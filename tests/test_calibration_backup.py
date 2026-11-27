"""Backup / restore of confirmed user map-title calibrations (msbot.calibration_backup). Temp catalogs and temp stores
built from the lossless fixtures; the user's real data_lab calibrations are never touched."""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from unittest import mock

from msbot import calibration_backup as CB
from msbot import geometry_catalog as GC
from msbot.map_titles import MapTitleStore
from tests.test_map_titles import HHG1, HHG2, MG, REPO, T, Base, Clock


class TestBackup(Base):
    builtin = (HHG1,)

    def setUp(self):
        super().setUp()
        _, v = self.submit(HHG2, "hhg2_a", T[HHG2])
        self.assertTrue(self.store.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), True).ok)
        self.zip = self.d / "backup.zip"
        self.man = CB.export(self.store, self.cat, self.zip)

    def fresh(self, name="other"):
        return MapTitleStore(self.d / name, clock=Clock())                  # "another computer"

    def rewrite(self, edit):
        """Copy the backup with an edited manifest (checksum recomputed) or members."""
        self.n_edit = getattr(self, "n_edit", 0) + 1; out = self.d / f"edited{self.n_edit}.zip"
        with zipfile.ZipFile(self.zip) as zi, zipfile.ZipFile(out, "w") as zo:
            files = {n: zi.read(n) for n in zi.namelist()}
            edit(files)
            for n, b in files.items():
                zo.writestr(n, b)
        return out

    def test_backup_contains_versioned_manifest_images_and_checksums(self):
        self.assertEqual((self.man["format"], self.man["version"]), (CB.FORMAT, CB.VERSION))
        e = self.man["entries"]; self.assertEqual([(x["client"], x["map_id"]) for x in e], [("cosmic", HHG2)])
        with zipfile.ZipFile(self.zip) as z:
            self.assertEqual(sorted(z.namelist()), ["calibrations/cosmic/104040001/band.png",
                                                    "calibrations/cosmic/104040001/title.png", "manifest.json", "manifest.sha256"])
            self.assertEqual(hashlib.sha256(z.read("manifest.json")).hexdigest(), z.read("manifest.sha256").decode())
        self.assertTrue(e[0]["geometry"]["json_sha256"]); self.assertEqual(e[0]["record"]["state"], "confirmed")

    def test_restore_on_another_computer_is_active_and_survives_a_restart(self):
        other = self.fresh()
        c, _ = CB.check(self.zip, other, self.cat)
        self.assertTrue(c.ok, c.errors); self.assertEqual(c.entries[0]["plan"], "ACTIVE")
        self.assertEqual(other.active("cosmic"), {})                                           # check writes nothing
        c, written = CB.restore(self.zip, other, self.cat)
        self.assertEqual(written, [("cosmic", HHG2, "confirmed")])
        self.assertEqual(list(MapTitleStore(other.root).active("cosmic")), [HHG2])            # restart
        rec = MapTitleStore(other.root).record("cosmic", HHG2)["versions"][-1]
        self.assertIn("restored", rec)

    def test_changed_local_geometry_needs_re_verification(self):
        j = next((self.cat.root / "source").rglob(f"{HHG2}.json")); d = json.loads(j.read_text(encoding="utf-8-sig"))
        d["floors"].append([1, 1, 4, 1]); j.write_text(json.dumps(d)); cat = GC.Catalog.open(self.cat.root)
        other = self.fresh(); c, written = CB.restore(self.zip, other, cat)
        self.assertEqual(c.entries[0]["plan"], "PENDING"); self.assertIn("geometry differs", c.entries[0]["why"])
        self.assertEqual(written, [("cosmic", HHG2, "pending")]); self.assertEqual(other.active("cosmic"), {})

    def test_title_no_longer_unique_locally_needs_re_verification(self):
        root = self.cat.root                                              # a local map now carries the same evidence
        for sub, src in (("titles", self.store.active("cosmic")[HHG2][0]), ("title_bands", self.store.active("cosmic")[HHG2][1])):
            import cv2
            cv2.imwrite(str(root / sub / "cosmic" / f"{MG}.png"), src)
        cat = GC.Catalog.open(root); c, _ = CB.check(self.zip, self.fresh(), cat)
        self.assertEqual(c.entries[0]["plan"], "PENDING"); self.assertIn("re-verification", c.entries[0]["why"])

    def test_missing_local_geometry_is_skipped(self):
        for f in (self.cat.root / "source").rglob(f"{HHG2}.*"):
            f.unlink()
        cat = GC.Catalog.open(self.cat.root); other = self.fresh()
        c, written = CB.restore(self.zip, other, cat)
        self.assertTrue(c.ok); self.assertEqual(c.entries[0]["plan"], "SKIP"); self.assertIn("no local geometry", c.entries[0]["why"])
        self.assertEqual(written, [])

    def test_existing_confirmed_calibrations_are_never_overwritten(self):
        c, written = CB.restore(self.zip, self.store, self.cat)                                # same data: present
        self.assertEqual((c.entries[0]["plan"], written), ("SKIP", [])); self.assertEqual(c.entries[0]["why"], "already present")
        other = self.fresh(); _, v = MapTitleStore.submit(other, self.cat, "cosmic", HHG2, *self._wide("hhg2_b"))
        self.assertTrue(other.confirm(self.cat, "cosmic", HHG2, v, self.live("hhg2_a", "hhg2_b"), True).ok)
        before = other.record("cosmic", HHG2)
        c, written = CB.restore(self.zip, other, self.cat)
        self.assertIn("CONFLICT", c.entries[0]["why"]); self.assertEqual(written, [])
        self.assertEqual(other.record("cosmic", HHG2), before)

    def _wide(self, name):
        from tests.test_map_titles import fx, title_rect
        from msbot.map_titles import tighten_title_rect
        frame, rect, _ = fx(name); x1, y1, x2, y2 = title_rect(frame, rect, T[HHG2])
        return frame, rect, tighten_title_rect(frame, (x1 - 2, y1 - 2, x2 - 4, y2 + 2))   # a different, valid crop

    def test_corrupted_unsafe_and_incompatible_backups_are_rejected_before_writing(self):
        other = self.fresh()
        bad = self.d / "bad.zip"; raw = bytearray(self.zip.read_bytes()); raw[len(raw) // 3] ^= 0xFF; bad.write_bytes(bytes(raw))
        cases = {   # case -> (backup, expected reason)
            "corrupted bytes": (bad, ""),
            "not an archive": (self.d / "x.zip", "not a readable backup archive"),
            "image changed": (self.rewrite(lambda f: f.__setitem__("calibrations/cosmic/104040001/title.png",
                                                                   f["calibrations/cosmic/104040001/band.png"])), "checksum mismatch"),
            "manifest edited": (self.rewrite(lambda f: f.__setitem__("manifest.json", f["manifest.json"].replace(b"20", b"19", 1))),
                                "manifest checksum mismatch"),
            "unsafe path": (self.rewrite(lambda f: f.__setitem__("../evil.png", b"x")), "unsafe or unexpected paths"),
            "incompatible client": (self.rewrite(lambda f: _set_manifest(f, lambda m: [e.__setitem__("client", "kms")
                                                                                       for e in m["entries"]])), "incompatible entry"),
            "incompatible version": (self.rewrite(lambda f: _set_manifest(f, lambda m: m.__setitem__("version", 99))),
                                     "incompatible backup format"),
        }
        (self.d / "x.zip").write_text("hello")
        for name, (path, why) in cases.items():
            c, written = CB.restore(path, other, self.cat)
            self.assertFalse(c.ok, name); self.assertEqual(written, [], name)
            self.assertIn(why, " ".join(c.errors), name)
        self.assertFalse(other.root.exists() and any(other.root.rglob("*.png")))

    def test_a_failed_restore_is_rolled_back_and_keeps_existing_data(self):
        other = self.fresh(); _, v = other.submit(self.cat, "cosmic", HHG2, *self._wide("hhg2_b"))   # pending only
        before = other.record("cosmic", HHG2); calls = {"n": 0}
        real = CB._write_png

        def flaky(p, img):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full")
            real(p, img)
        with mock.patch.object(CB, "_write_png", side_effect=flaky):
            c, written = CB.restore(self.zip, other, self.cat)
        self.assertFalse(c.ok); self.assertIn("rolled back", c.errors[-1]); self.assertEqual(written, [])
        self.assertEqual(other.record("cosmic", HHG2), before)
        self.assertEqual(sorted(p.name for p in (other.root / "cosmic" / HHG2).glob("v*")), [f"v{v}"])


def _set_manifest(files, edit):
    m = json.loads(files["manifest.json"]); edit(m); raw = json.dumps(m).encode()
    files["manifest.json"] = raw; files["manifest.sha256"] = hashlib.sha256(raw).hexdigest().encode()


if __name__ == "__main__":
    import unittest
    unittest.main()
