"""Capture of the MapleStory client area (Windows) or of screenshot files. Read-only: no input is ever sent.

Every grab returns a Frame with a CaptureStatus. Only status OK frames (1366x768 or 800x600, not minimized, not
blank) are passed to perception; anything else is shown in the UI with the reason and perception is SKIPPED."""
import ctypes
import itertools
import logging
import os
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import client as game_client
from .config import GAME_H, GAME_W, game_sizes
from .observation import CaptureStatus

log = logging.getLogger("msbot.capture")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
_ids = itertools.count(1)


@dataclass
class Frame:
    image: object                 # BGR uint8 ndarray, or None when nothing could be captured
    status: CaptureStatus
    detail: str
    t: float                      # time.monotonic() of the grab
    frame_id: int
    foreground: bool = None       # None = not applicable (file)
    source: str = ""
    client: str = None            # 0.1.7 C1: the game client identified for THIS window at the grab (msbot.client);
                                  # None = not a game window (file, test) or not identified: the profile's own values

    @property
    def ok(self):
        return self.status == CaptureStatus.OK


def _frame(image, status, detail, foreground=None, source="", client=None):
    return Frame(image, status, detail, time.monotonic(), next(_ids), foreground, source, client)


def check_image(image, expect=None):
    """(status, detail) for a captured image. expect: one (w, h); default = the accepted game sizes (game_sizes())."""
    if image is None or image.ndim != 3 or image.shape[0] < 2 or image.shape[1] < 2:
        return CaptureStatus.CAPTURE_FAILED, "empty image"
    h, w = image.shape[:2]
    allowed = [tuple(expect)] if expect is not None else game_sizes()
    if (w, h) not in allowed:
        return CaptureStatus.WRONG_RESOLUTION, (f"client area is {w}x{h}, expected "
                                                f"{' or '.join(f'{a}x{b}' for a, b in allowed)}")
    small = image[::8, ::8]
    if float(small.std()) < 2.0:
        return CaptureStatus.EMPTY_FRAME, "frame is a single colour (loading screen, covered or minimised window?)"
    return CaptureStatus.OK, ""


# ------------------------------------------------------------------ Win32 (ctypes, no extra dependency)
GAME_EXE = "maplestory.exe"


def window_process_name(hwnd):
    """Lower-case executable name of the process owning `hwnd` (e.g. 'maplestory.exe'), or None if unknown."""
    if sys.platform != "win32" or not hwnd:
        return None
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    pid = wintypes.DWORD(); u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid.value)                 # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024); n = wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return None
        return os.path.basename(buf.value).lower()
    finally:
        k.CloseHandle(h)


class Win32Api:
    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("window capture needs Windows")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._pid = os.getpid()

    def find(self, title_part):
        """[(hwnd, title)] of visible top-level windows whose title contains title_part (case-insensitive),
        excluding this program's own windows."""
        out = []
        u = self.user32
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _):
            if not u.IsWindowVisible(hwnd):
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != self._pid and title_part.lower() in buf.value.lower():
                out.append((int(hwnd), buf.value))
            return True
        u.EnumWindows(proto(cb), 0)
        return out

    def process_name(self, hwnd):
        return window_process_name(hwnd)

    def exists(self, hwnd):
        return bool(self.user32.IsWindow(hwnd))

    def is_minimized(self, hwnd):
        return bool(self.user32.IsIconic(hwnd))

    def is_foreground(self, hwnd):
        return int(self.user32.GetForegroundWindow() or 0) == int(hwnd)

    def client_rect(self, hwnd):
        """(left, top, width, height) of the client area in screen pixels, or None."""
        r = wintypes.RECT()
        if not self.user32.GetClientRect(hwnd, ctypes.byref(r)):
            return None
        pt = wintypes.POINT(0, 0)
        if not self.user32.ClientToScreen(hwnd, ctypes.byref(pt)):
            return None
        return pt.x, pt.y, r.right - r.left, r.bottom - r.top

    def grab(self, bbox):
        """BGR screen pixels of bbox. GDI BitBlt (measured live: ~16 ms vs ~62 ms for Pillow ImageGrab, pixel-identical
        on static regions); Pillow ImageGrab is the fallback if GDI fails."""
        try:
            return _gdi_grab(*bbox)
        except Exception as e:                                       # pragma: no cover - depends on the desktop
            if not getattr(self, "_gdi_warned", False):
                log.warning("GDI capture failed (%s); using Pillow ImageGrab", e); self._gdi_warned = True
            from PIL import ImageGrab
            img = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
            return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_GDI = None


def _gdi():
    global _GDI
    if _GDI is None:
        u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        sig = [(g.CreateCompatibleDC, [wintypes.HDC], wintypes.HDC),
               (g.CreateCompatibleBitmap, [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP),
               (g.SelectObject, [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ),
               (g.DeleteObject, [wintypes.HGDIOBJ], wintypes.BOOL), (g.DeleteDC, [wintypes.HDC], wintypes.BOOL),
               (g.BitBlt, [wintypes.HDC] + [ctypes.c_int] * 4 + [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD],
                wintypes.BOOL),
               (g.GetDIBits, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                              ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
               (u.GetDC, [wintypes.HWND], wintypes.HDC), (u.ReleaseDC, [wintypes.HWND, wintypes.HDC], ctypes.c_int)]
        for f, args, res in sig:
            f.argtypes, f.restype = args, res
        _GDI = (u, g)
    return _GDI


_gdi_cleanup_failed = 0        # A3: GDI cleanup calls that reported failure (a leak would otherwise be silent)


def gdi_cleanup_failures():
    """A3: how many GDI cleanup calls (restoring the old bitmap, DeleteObject, DeleteDC, ReleaseDC) failed in this
    process. Measurement only."""
    return _gdi_cleanup_failed


def _gdi_grab(x1, y1, x2, y2):
    """A3 (0.1.3-perf1; review B2): every creation result is checked; the bitmap is deselected (the old one restored)
    BEFORE GetDIBits, as its documentation requires; every handle is released on every path, the bitmap only once it
    is no longer selected; a failed cleanup call is counted (gdi_cleanup_failures) and logged once. The pixels returned
    are unchanged."""
    u, g = _gdi()
    w, h = x2 - x1, y2 - y1
    sdc = u.GetDC(None)
    if not sdc:
        raise OSError("GetDC failed")
    mdc = bmp = old = None
    try:
        mdc = g.CreateCompatibleDC(sdc)
        if not mdc:
            raise OSError("CreateCompatibleDC failed")
        bmp = g.CreateCompatibleBitmap(sdc, w, h)
        if not bmp:
            raise OSError("CreateCompatibleBitmap failed")
        old = g.SelectObject(mdc, bmp)
        if not old:
            old = None
            raise OSError("SelectObject failed")
        if not g.BitBlt(mdc, 0, 0, w, h, sdc, x1, y1, 0x00CC0020):          # SRCCOPY
            raise OSError("BitBlt failed")
        if not g.SelectObject(mdc, old):                                     # deselect BEFORE GetDIBits
            raise OSError("SelectObject (restore) failed")                   # (old kept: the cleanup tries again)
        old = None
        bi = _BIH(); bi.biSize = ctypes.sizeof(_BIH); bi.biWidth = w; bi.biHeight = -h; bi.biPlanes = 1; bi.biBitCount = 32
        buf = np.empty((h, w, 4), np.uint8)
        if g.GetDIBits(mdc, bmp, 0, h, buf.ctypes.data, ctypes.byref(bi), 0) != h:
            raise OSError("GetDIBits failed")
        return np.ascontiguousarray(buf[:, :, :3])
    finally:
        _gdi_release(u, g, sdc, mdc, bmp, old)


def _gdi_release(u, g, sdc, mdc, bmp, old):
    """Release what _gdi_grab created, in order: the old bitmap back into the memory DC (only if it is still out), the
    bitmap, the memory DC, the screen DC. Never raises; each failed call is counted."""
    global _gdi_cleanup_failed
    failed = []
    if old is not None and mdc and not g.SelectObject(mdc, old):
        failed.append("SelectObject (restore)")
    if bmp and not g.DeleteObject(bmp):
        failed.append("DeleteObject")
    if mdc and not g.DeleteDC(mdc):
        failed.append("DeleteDC")
    if not u.ReleaseDC(None, sdc):
        failed.append("ReleaseDC")
    if failed:
        first = _gdi_cleanup_failed == 0
        _gdi_cleanup_failed += len(failed)
        if first:
            log.warning("GDI cleanup failed (%s); later failures are only counted", ", ".join(failed))


def enable_dpi_awareness():
    """Per-monitor DPI awareness so client rectangles are real pixels (otherwise 125% scaling breaks 1366x768)."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


class WindowSource:
    """Captures the client area of the game window. The window is re-found when it disappears."""

    def __init__(self, title="MapleStory", hwnd=None, api=None):
        self.title, self.hwnd = title, hwnd
        self.api = api or Win32Api()

    @property
    def description(self):
        return f"window '{self.title}'" + (f" (0x{self.hwnd:X})" if self.hwnd else "")

    def grab(self):
        """One frame of the client area. The measured client size also identifies the game client (msbot.client):
        no window = unknown; a minimized window keeps the last measurement (the same window is still there)."""
        api = self.api
        if self.hwnd is None or not api.exists(self.hwnd):
            found = api.find(self.title)
            if not found:
                self.hwnd = None
                game_client.observe(None)
                return _frame(None, CaptureStatus.WINDOW_NOT_FOUND, f"no visible window with '{self.title}' in its title",
                              source=self.description)
            self.hwnd = self._choose(found)
        if api.is_minimized(self.hwnd):
            return _frame(None, CaptureStatus.WINDOW_MINIMIZED, "game window is minimized", False, self.description)
        rect = api.client_rect(self.hwnd)
        fg = api.is_foreground(self.hwnd)
        if rect is None or rect[2] <= 1 or rect[3] <= 1:
            game_client.observe(None)
            return _frame(None, CaptureStatus.CAPTURE_FAILED, f"client area unavailable ({rect})", fg, self.description)
        game_client.observe(rect[2:])
        left, top, w, h = rect
        try:
            img = api.grab((left, top, left + w, top + h))
        except Exception as e:                                   # screen locked, display change, ...
            return _frame(None, CaptureStatus.CAPTURE_FAILED, f"{type(e).__name__}: {e}", fg, self.description)
        status, detail = check_image(img)
        if status == CaptureStatus.OK and not fg:
            detail = "game window is not in front: overlapping windows will appear in the capture"
        return _frame(img, status, detail, fg, self.description, game_client.client())

    def _choose(self, found):
        """Several windows can contain the title (e.g. a browser tab 'MapleStory guide - Edge'). Prefer an exact title,
        then a 1366x768 client area, then a title that starts with the text; log the choice."""
        pname = getattr(self.api, "process_name", lambda h: None)

        def rank(w):
            hwnd, t = w
            rect = self.api.client_rect(hwnd) if not self.api.is_minimized(hwnd) else None
            return (pname(hwnd) == GAME_EXE,                    # the real game process first (live: bot consoles,
                    t.strip().lower() == self.title.strip().lower(),   # browser tabs also contain 'MapleStory')
                    rect is not None and tuple(rect[2:]) in game_sizes(),
                    t.lower().startswith(self.title.lower()))
        best = max(found, key=rank)
        if len(found) > 1:
            log.warning("%d windows contain %r; using %r (others: %s)", len(found), self.title, best[1],
                        ", ".join(repr(t[:40]) for h, t in found if h != best[0]))
        return best[0]

    def close(self):
        pass


class FileSource:
    """Screenshot file, or a folder of them (looped). Optional scaling to 1366x768 for e.g. Game Bar recordings,
    clearly reported in the frame detail."""

    def __init__(self, path, scale_to_game=False):
        p = Path(path)
        self.files = sorted(f for f in p.iterdir() if f.suffix.lower() in IMAGE_EXT) if p.is_dir() else [p]
        self.scale_to_game = scale_to_game
        self._i = 0
        self.path = p

    @property
    def description(self):
        return f"file {self.path}"

    def grab(self):
        if not self.files:
            return _frame(None, CaptureStatus.SOURCE_ENDED, "no image files", source=self.description)
        f = self.files[self._i % len(self.files)]; self._i += 1
        img = cv2.imread(str(f), cv2.IMREAD_COLOR)
        if img is None:
            return _frame(None, CaptureStatus.CAPTURE_FAILED, f"cannot read {f.name}", source=self.description)
        note = ""
        if self.scale_to_game and (img.shape[1], img.shape[0]) != (GAME_W, GAME_H):
            note = f" (scaled from {img.shape[1]}x{img.shape[0]})"
            img = cv2.resize(img, (GAME_W, GAME_H), interpolation=cv2.INTER_AREA)
        status, detail = check_image(img)
        return _frame(img, status, (detail + note).strip() or f.name, None, f"file {f.name}{note}")

    def close(self):
        pass
