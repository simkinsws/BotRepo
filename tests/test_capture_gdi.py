"""A3 (0.1.3-perf1, the review's B2): msbot.capture._gdi_grab against a FAKE user32 / gdi32 that behaves like Windows
in the two points that matter (a bitmap selected into a DC cannot be deleted; GetDIBits must not be called on a selected
bitmap). No screen, no real GDI call.

- Success: the call order (the old bitmap restored BEFORE GetDIBits), every handle released once, the pixels unchanged
  (the first three bytes of each 32-bit pixel, as before).
- BitBlt fails / GetDIBits returns fewer lines / a creation call fails: OSError, and every handle created so far is
  released - the bitmap only after it is deselected, so it is really deleted (before A3 it leaked).
- A cleanup call that fails is counted (gdi_cleanup_failures) and logged once."""
import ctypes
import unittest
from unittest import mock

import numpy as np

from msbot import capture as C

SCREEN_DC, MEM_DC, BITMAP, STOCK = 11, 22, 33, 44


class FakeUser32:
    def __init__(self, log, get_dc=SCREEN_DC):
        self.log, self.get_dc, self.released = log, get_dc, []

    def GetDC(self, hwnd):
        self.log.append(("GetDC",)); return self.get_dc

    def ReleaseDC(self, hwnd, dc):
        self.log.append(("ReleaseDC", dc)); self.released.append(dc); return 1


class FakeGdi32:
    """Tracks what is selected into the memory DC and which handles exist. Knobs: bitblt (BitBlt result), lines (what
    GetDIBits returns; None = all), mem_dc / bitmap (creation results), delete_ok (DeleteObject result override)."""

    def __init__(self, log, bitblt=True, lines=None, mem_dc=MEM_DC, bitmap=BITMAP, delete_ok=None):
        self.log, self.bitblt, self.lines, self.mem_dc, self.bitmap, self.delete_ok = (
            log, bitblt, lines, mem_dc, bitmap, delete_ok)
        self.selected = {}                       # dc -> selected bitmap
        self.alive = set()                       # created, not yet deleted
        self.dibits_while_selected = None

    def CreateCompatibleDC(self, dc):
        self.log.append(("CreateCompatibleDC", dc))
        if self.mem_dc:
            self.alive.add(self.mem_dc); self.selected[self.mem_dc] = STOCK
        return self.mem_dc

    def CreateCompatibleBitmap(self, dc, w, h):
        self.log.append(("CreateCompatibleBitmap", dc, w, h))
        if self.bitmap:
            self.alive.add(self.bitmap)
        return self.bitmap

    def SelectObject(self, dc, obj):
        self.log.append(("SelectObject", dc, obj))
        prev = self.selected.get(dc)
        self.selected[dc] = obj
        return prev

    def BitBlt(self, *a):
        self.log.append(("BitBlt",)); return self.bitblt

    def GetDIBits(self, dc, bmp, start, lines, ptr, bi, usage):
        self.log.append(("GetDIBits", dc, bmp))
        self.dibits_while_selected = bmp in self.selected.values()
        w = bi._obj.biWidth
        pattern = (np.arange(lines * w * 4) % 251).astype(np.uint8)
        ctypes.memmove(ptr, pattern.ctypes.data, pattern.nbytes)
        return lines if self.lines is None else self.lines

    def DeleteObject(self, obj):
        self.log.append(("DeleteObject", obj))
        if self.delete_ok is not None:
            ok = self.delete_ok
        else:
            ok = obj in self.alive and obj not in self.selected.values()     # Windows: a selected bitmap stays
        if ok:
            self.alive.discard(obj)
        return int(ok)

    def DeleteDC(self, dc):
        self.log.append(("DeleteDC", dc))
        ok = dc in self.alive
        self.alive.discard(dc); self.selected.pop(dc, None)
        return int(ok)


class TestGdiGrab(unittest.TestCase):
    def grab(self, w=6, h=4, **kw):
        log = []
        u, g = FakeUser32(log, kw.pop("get_dc", SCREEN_DC)), FakeGdi32(log, **kw)
        with mock.patch.object(C, "_gdi", return_value=(u, g)):
            try:
                out, err = C._gdi_grab(10, 20, 10 + w, 20 + h), None
            except OSError as e:
                out, err = None, e
        return out, err, log, u, g

    def assertAllReleased(self, u, g):
        self.assertEqual(g.alive, set(), "a GDI object was not deleted")
        self.assertEqual(u.released, [SCREEN_DC])

    def test_success_order_release_and_pixels(self):
        before = C.gdi_cleanup_failures()
        out, err, log, u, g = self.grab()
        self.assertIsNone(err)
        self.assertEqual([e[0] for e in log], ["GetDC", "CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject",
                                              "BitBlt", "SelectObject", "GetDIBits", "DeleteObject", "DeleteDC",
                                              "ReleaseDC"])
        self.assertEqual(log[3], ("SelectObject", MEM_DC, BITMAP))
        self.assertEqual(log[5], ("SelectObject", MEM_DC, STOCK))          # the old bitmap back, BEFORE GetDIBits
        self.assertFalse(g.dibits_while_selected)
        self.assertAllReleased(u, g)
        self.assertEqual(C.gdi_cleanup_failures(), before)
        expect = (np.arange(4 * 6 * 4) % 251).astype(np.uint8).reshape(4, 6, 4)[:, :, :3]   # unchanged result
        self.assertTrue(np.array_equal(out, expect)); self.assertTrue(out.flags.c_contiguous)
        self.assertEqual(out.shape, (4, 6, 3)); self.assertEqual(out.dtype, np.uint8)

    def test_bitblt_failure_releases_every_handle(self):
        out, err, log, u, g = self.grab(bitblt=False)
        self.assertIn("BitBlt failed", str(err))
        self.assertNotIn("GetDIBits", [e[0] for e in log])
        names = [e[0] for e in log]
        self.assertLess(names.index("SelectObject", 4), names.index("DeleteObject"))   # deselected, THEN deleted
        self.assertAllReleased(u, g)

    def test_short_getdibits_releases_every_handle(self):
        out, err, log, u, g = self.grab(lines=2)
        self.assertIn("GetDIBits failed", str(err))
        self.assertAllReleased(u, g)
        self.assertEqual([e[0] for e in log].count("SelectObject"), 2)    # restored once, before GetDIBits

    def test_creation_failures(self):
        out, err, log, u, g = self.grab(mem_dc=0)
        self.assertIn("CreateCompatibleDC failed", str(err))
        self.assertNotIn("CreateCompatibleBitmap", [e[0] for e in log]); self.assertAllReleased(u, g)
        out, err, log, u, g = self.grab(bitmap=0)
        self.assertIn("CreateCompatibleBitmap failed", str(err))
        self.assertNotIn("DeleteObject", [e[0] for e in log]); self.assertAllReleased(u, g)
        out, err, log, u, g = self.grab(get_dc=0)
        self.assertIn("GetDC failed", str(err)); self.assertEqual(len(log), 1)

    def test_a_failed_cleanup_is_counted_and_logged_once(self):
        before = C.gdi_cleanup_failures()
        with mock.patch.object(C, "_gdi_cleanup_failed", 0), self.assertLogs("msbot.capture", "WARNING") as logs:
            self.grab(delete_ok=False)
            self.grab(delete_ok=False)
            self.assertEqual(C.gdi_cleanup_failures(), 2)
        self.assertEqual(len(logs.output), 1); self.assertIn("DeleteObject", logs.output[0])
        self.assertEqual(C.gdi_cleanup_failures(), before)


if __name__ == "__main__":
    unittest.main()
