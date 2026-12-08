"""Markers drawn ON TOP of the MapleStory window (display only; never fed back into perception).

How it stays out of the bot's own capture (measured 24 Nov 2026, Windows 10 build 19045):
  - Windows can exclude a window from screen capture (SetWindowDisplayAffinity WDA_EXCLUDEFROMCAPTURE, Win10 2004+):
    with it the bot's capture contained 0 overlay pixels, without it 4,682;
  - that call FAILS (error 8) on windows with per-pixel alpha (Qt's translucent windows), so the overlay is a layered
    window with a COLOUR KEY: every pixel of KEY becomes see-through (anti-aliased edges blend into a dark outline);
  - if the exclusion cannot be set, the overlay is NOT shown at all (the bot must never see its own markers).
The window is click-through (WS_EX_TRANSPARENT) and never takes focus (WS_EX_NOACTIVATE). It is NOT owned by the
game window (a cross-process owner links the bot's and the game's input state: the game then hid the cursor over the
bot and blocked its buttons - live 2026-11-27). Instead: topmost while the game is the foreground window, otherwise
placed directly above the game in the z-order (never above other programs).

What it shows (Overlay V2, owner-approved 2026-12-08; msbot.ui.overlay_hud):
- the NORMAL view: the status HUD, plus the minimap geometry layers (D49 geometry, the Smart Patrol layer). No marker
  in the game picture: the recorded monster picture is 0.23-0.6 s old when shown, and the owner prefers no marker to an
  inaccurate or visibly delayed one;
- the DIAGNOSTIC view (authorized lab only, off by default, refused in a release build): additionally rings at the
  recorded monsters of a usable picture (captioned with the picture's age), the character box, the name-tag box with
  the attack range, and the farm loop's edges.
Partial repaint: in the normal view only the region of the HUD, its strip and the minimap layers (separate rects)
is repainted."""
import ctypes
import logging
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QRegion
from PySide6.QtWidgets import QWidget

from .. import release
from ..farm.input import live_texts
from . import overlay_hud as V


log = logging.getLogger("msbot.ui")

KEY = QColor(1, 1, 1)                          # see-through colour (never drawn on purpose)
GWL_EXSTYLE, GWLP_HWNDPARENT = -20, -8
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
LWA_COLORKEY, WDA_EXCLUDEFROMCAPTURE, GW_OWNER, GW_HWNDPREV = 1, 0x11, 4, 3
SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_NOSIZE, SWP_NOMOVE = 0x10, 0x40, 0x1, 0x2
HWND_TOPMOST, HWND_NOTOPMOST, WS_EX_TOPMOST = -1, -2, 0x8

YOU, EDGE, TEXT = QColor(255, 220, 0), QColor(255, 80, 255), QColor(255, 255, 255)
GEO_FLOOR, GEO_ROPE, GEO_WARN = QColor(0, 255, 255), QColor(255, 90, 90), QColor(255, 190, 60)   # D49 geometry
SP_HERE, SP_GOAL, SP_ROPE = QColor(255, 220, 0), QColor(60, 230, 90), QColor(255, 80, 255)   # Smart Patrol plan
STALL_REPAINT_S = 0.25                         # no new frame for this long: refresh so the picture's age keeps counting


def _u32():
    return ctypes.WinDLL("user32", use_last_error=True)


class GameOverlay(QWidget):
    def __init__(self, win32=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.win32 = win32 if win32 is not None else (_u32() if hasattr(ctypes, "WinDLL") else None)
        self.capture_hidden = False             # True only after Windows confirmed the capture exclusion
        self.obs = None; self.farm = None; self.status = None; self.geometry = None
        self.patrol = None                      # F-13 completion: the Smart Patrol layer (None: a FarmLoop mode)
        self.hud = None                         # overlay_hud.HudData, or None: no run started (no HUD)
        self.picture = None                     # the monster picture the HUD describes (monster_source.MonsterView)
        self.diagnostic = False                 # the lab-only diagnostic view (set_diagnostic); off by default
        self._hud = V.Hud(); self._fresh = "fresh"; self._mm = None
        self._region = None                     # the last update region (QRegion, logical px); None: repaint everything
        self._asked_t = None                    # when the last repaint was asked for (set_data / a stall refresh)
        self._painted = []                      # the rects the last paint drew in the normal view (physical px)
        self.on_paint = None                    # measurement only: on_paint(ms) after each paint (POLL_STATS)
        self._owner = None; self._rect = None; self._top = None

    def set_diagnostic(self, on):
        """The diagnostic view: ONLY in the authorized lab (release.lab_mode(); a release build never). Returns the
        state now in effect."""
        on = bool(on) and release.lab_mode()
        if on != self.diagnostic:
            self.diagnostic = on; self._region = None
            self.update()
        return self.diagnostic

    # ------------------------------------------------------------------ Windows setup
    def prepare(self):
        """Make the window layered/click-through/no-focus and hidden from capture. False = must not be shown."""
        u = self.win32
        if u is None:
            return False
        h = ctypes.c_void_p(int(self.winId()))
        ex = u.GetWindowLongW(h, GWL_EXSTYLE)
        u.SetWindowLongW(h, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        if not u.SetLayeredWindowAttributes(h, 0x010101, 0, LWA_COLORKEY):
            log.warning("overlay: colour key failed (error %s) - overlay off", ctypes.get_last_error())
            return False
        if not u.SetWindowDisplayAffinity(h, WDA_EXCLUDEFROMCAPTURE):
            log.warning("overlay: Windows refused to hide it from screen capture (error %s, needs Windows 10 2004 or "
                        "newer) - overlay off so the bot never sees its own markers", ctypes.get_last_error())
            return False
        self.capture_hidden = True
        return True

    def follow(self, game_hwnd, client_rect):
        """Sit exactly on the game's client area (physical pixels): topmost while the game has focus, otherwise just
        above the game window. Never owned by the game (see module doc)."""
        if not self.capture_hidden:
            return False
        u = self.win32; h = ctypes.c_void_p(int(self.winId()))
        if not self.isVisible():
            self.show(); self._top = None                  # z-order is re-established after every show
        if (u.GetWindow(h, GW_OWNER) or 0) & 0xFFFFFFFF:            # an owner (e.g. from an older build): remove it
            u.SetWindowLongPtrW(h, GWLP_HWNDPARENT, ctypes.c_void_p(0))
        self._owner = game_hwnd
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        top = (u.GetForegroundWindow() or 0) & 0xFFFFFFFF == int(game_hwnd) & 0xFFFFFFFF
        if top and self._top is not True:
            u.SetWindowPos(h, ctypes.c_void_p(HWND_TOPMOST), 0, 0, 0, 0, flags)
        elif not top:
            above = (u.GetWindow(ctypes.c_void_p(game_hwnd), GW_HWNDPREV) or 0) & 0xFFFFFFFF
            if above != int(h.value) & 0xFFFFFFFF or self._top is not False:
                # insert directly above the game: after the window that is above it (losing topmost), or at the top
                # of the normal windows when the game is the top normal window
                if above and not (u.GetWindowLongW(ctypes.c_void_p(above), GWL_EXSTYLE) & WS_EX_TOPMOST):
                    u.SetWindowPos(h, ctypes.c_void_p(above), 0, 0, 0, 0, flags)
                else:
                    u.SetWindowPos(h, ctypes.c_void_p(HWND_NOTOPMOST), 0, 0, 0, 0, flags)
        self._top = top
        if client_rect != self._rect:
            x, y, w, hh = client_rect                      # physical pixels; Qt geometry is in logical pixels
            dpr = self.devicePixelRatioF() or 1.0
            self.setGeometry(round(x / dpr), round(y / dpr), round(w / dpr), round(hh / dpr))
            u.SetWindowPos(h, None, int(x), int(y), int(w), int(hh), SWP_NOACTIVATE | 0x4)   # exact placement, z kept
            self._rect = client_rect
        return True

    def set_data(self, obs, farm=None, status=None, geometry=None, patrol=None, hud=None, picture=None):
        """obs: the observation of this update (minimap rect; the diagnostic view's character / name tag / edges).
        status: the loop's snapshot (the safety texts), or None. geometry: None (layer off) or (drawable | None,
        status text) from msbot.geometry (D49, display only). patrol (F-13 completion): None in the FarmLoop modes; in
        a Smart Patrol mode a dict - draw: the map at the run's registration (msbot.geometry.draw_geometry) + here /
        goal / rope of its plan, or None; text: a status line or None. hud: overlay_hud.hud_data() of the SAME
        snapshot, or None (no HUD). picture: the monster picture the HUD describes (its count and age; the diagnostic
        view's rings), or None."""
        self.obs, self.farm, self.status = obs, farm, status
        self.geometry, self.patrol, self.hud, self.picture = geometry, patrol, hud, picture
        mm = getattr(obs, "minimap", None) if obs is not None else None
        if mm is not None and getattr(mm, "rect", None) is not None:
            self._mm = tuple(mm.rect)        # the last minimap seen: a missed minimap must not move the HUD
        self._repaint()

    def stall_due(self, now=None):
        """True when frames stall and the HUD should be refreshed. The caller (the UI poll, no new frame) then calls
        set_data again with a FRESH loop snapshot over the last observation (MainWindow._update_overlay), so the run's
        own pause / stop text appears and the ages keep counting. Due:
        - at once when the observation's target / HP / MP turn unknown (older than STALE_S, overlay_hud.aged) and the
          last repaint still showed them - running or stopped, so a stopped HUD never keeps them;
        - every STALL_REPAINT_S while a run is running (or the lab's diagnostic view is on).
        No timer of its own; nothing is guessed ahead."""
        now = time.monotonic() if now is None else now
        if not self.isVisible() or (self.hud is None and not self.diagnostic):
            return False
        t = self.hud.obs_t if self.hud is not None else None
        if t is not None and self._asked_t is not None and self._asked_t - t <= V.STALE_S < now - t:
            return True
        live = self.hud is not None and getattr(self.status, "running", False)
        return (live or self.diagnostic) and (self._asked_t is None or now - self._asked_t >= STALL_REPAINT_S)

    # ------------------------------------------------------------------ the update region
    def _dpr(self):
        return self.devicePixelRatioF() or 1.0

    def _layout(self):
        dpr = self._dpr()
        return V.layout(int(round(self.width() * dpr)), int(round(self.height() * dpr)), self._mm)

    def _label_rect(self, text, x, y, size=9, bold=True):
        f = QFont("Segoe UI", size); f.setBold(bold)
        fm = QFontMetricsF(f)
        w, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
        return f, QRectF(x, y - h, w, h)

    def _label_y(self):
        o = self.obs
        return (o.minimap.rect[3] + 16) if o is not None and getattr(o, "minimap", None) is not None else 220

    def _expected(self):
        """What the normal view will draw (physical px, a list of rects), from the data alone: the HUD and its strip, the
        minimap layers. The strip's text is read again at paint; a longer text extends the region there (paintEvent)."""
        rects = []
        L = self._layout()
        if self.hud is not None:
            rects.append(self._hud.body_rect(L))
            sev, warn = V.safety_text(self.status, live_texts())
            if warn:
                rects.append(self._hud.strip_rect(L, warn, sev))
        for layer in (self.geometry, self.patrol):
            if not layer:
                continue
            d, text = layer if layer is self.geometry else (layer.get("draw"), layer.get("text"))
            if d is not None:
                x1, y1, x2, y2 = d["clip"]
                rects.append(QRectF(x1, y1, x2 - x1, y2 - y1))
            if text and (d is None or layer is self.patrol):
                rects.append(self._label_rect(text[:90], 6, self._label_y(), size=8, bold=False)[1])
        return rects

    def _logical(self, r):
        dpr = self._dpr()
        return QRectF(r.left() / dpr, r.top() / dpr, r.width() / dpr, r.height() / dpr).toAlignedRect().adjusted(
            -2, -2, 2, 2)

    def _region_of(self, rects):
        reg = QRegion()
        for r in rects:
            reg = reg.united(QRegion(self._logical(r)))
        return reg

    def _repaint(self):
        """Normal view: repaint only the rects drawn now or last time (a region, not their bounding box). Diagnostic
        view: everything."""
        self._asked_t = time.monotonic()
        if self.diagnostic or self._region is None:
            self._region = QRegion() if self.diagnostic else self._region_of(self._expected())
            self.update()
            return
        new = self._region_of(self._expected())
        self.update(new.united(self._region))
        self._region = new

    # ------------------------------------------------------------------ drawing
    def paintEvent(self, e):
        t0 = time.perf_counter()
        p = QPainter(self)
        p.fillRect(e.rect(), KEY)                    # clipped by Qt to the update region
        dpr = self._dpr()
        if dpr != 1:
            p.scale(1 / dpr, 1 / dpr)                # observations are in physical game pixels
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        drawn = self.paint_markers(p)
        p.end()
        if drawn is not None and not self.diagnostic and self._region is not None:
            got = self._region_of(self._painted)
            if not got.subtracted(self._region).isEmpty():   # the strip grew since the region was planned: paint it too
                self._region = self._region.united(got)
                self.update(got)
        if self.on_paint is not None:
            self.on_paint((time.perf_counter() - t0) * 1000.0)

    def _label(self, p, text, x, y, col, size=9, bold=True):
        f, r = self._label_rect(text, x, y, size, bold)
        p.setFont(f)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(20, 20, 20)); p.drawRoundedRect(r, 3, 3)
        p.setPen(col); p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def paint_geometry(self, p):
        """D49 passive map geometry: floors + ropes on the minimap, ONLY when the layer confirmed the alignment;
        otherwise a short status line under the minimap (never misleading geometry)."""
        g = self.geometry
        if not g:
            return
        d, text = g
        if d is not None:
            x1, y1, x2, y2 = d["clip"]
            p.save(); p.setClipRect(QRectF(x1, y1, x2 - x1, y2 - y1))
            p.setPen(QPen(GEO_FLOOR, 1))
            for a, b, c, e in d["floors"]:
                p.drawLine(QPointF(a, b), QPointF(c, e))
            p.setPen(QPen(GEO_ROPE, 1))
            for a, b, c, e in d["ropes"]:
                p.drawLine(QPointF(a, b), QPointF(c, e))
            p.restore()
        else:
            self._label(p, text[:90], 6, self._label_y(), GEO_WARN, size=8, bold=False)

    def paint_patrol(self, p):
        """F-13 completion: the Smart Patrol layer - the geometry layer's floors / ropes at the run's registration and
        the run's plan on top (current platform, the leg's rope, the goal platform). The caller gives a drawing only
        while the run's registration score is >= localize.CARRY_MIN_FE; otherwise its status line."""
        sp = self.patrol
        if not sp:
            return
        d = sp.get("draw")
        if d is not None:
            x1, y1, x2, y2 = d["clip"]
            p.save(); p.setClipRect(QRectF(x1, y1, x2 - x1, y2 - y1))
            for key, col, width in (("floors", GEO_FLOOR, 1), ("ropes", GEO_ROPE, 1), ("here", SP_HERE, 2),
                                    ("goal", SP_GOAL, 2), ("rope", SP_ROPE, 3)):
                p.setPen(QPen(col, width))
                for a, b, c, e in d.get(key) or ():
                    p.drawLine(QPointF(a, b), QPointF(c, e))
            p.restore()
        if sp.get("text"):
            self._label(p, sp["text"][:90], 6, self._label_y(), GEO_WARN if d is None else TEXT, size=8, bold=False)

    def paint_markers(self, p):
        """Everything the overlay shows (physical px): the minimap layers, the diagnostic markers (that view only), the
        HUD with its strip. Returns the rect of the HUD and its strip, or None."""
        self.paint_geometry(p)                       # under everything else (display only)
        self.paint_patrol(p)
        now = time.monotonic()
        age = V.picture_age(self.picture, now)
        ok = self.picture is not None and self.picture.ok
        fresh = self._fresh = V.freshness(age, ok, self._fresh)
        L = self._layout()
        sev, warn = V.safety_text(self.status, live_texts()) if self.hud is not None else (None, None)
        if self.diagnostic:                          # rings only beside their age caption: a safety text outranks it
            self._paint_diagnostic(p, fresh, L.s, rings=not warn)
        self._painted = []
        if self.hud is None:
            if self.diagnostic:
                return self._hud.strip(p, L, V.diagnostic_caption(age, fresh), "diag")
            return None
        seen = len(self.picture.monsters) if ok else None
        drawn = self._hud.paint(p, L, V.aged(self.hud, now), sev, warn, seen, age, fresh)
        self._painted = [self._hud.body_rect(L)] + ([self._hud.strip_rect(L, warn, sev)] if warn else [])
        if self.diagnostic and not warn:             # a safety text outranks the caption
            drawn = drawn.united(self._hud.strip(p, L, V.diagnostic_caption(age, fresh), "diag"))
        return drawn

    def _paint_diagnostic(self, p, fresh, s, rings=True):
        """The lab's diagnostic view: rings at the recorded monsters of a USABLE picture only (never a stale or missing
        one) and only while their age caption shows (rings=False under a safety text), the character box, the name-tag
        box with the attack range, the farm loop's edges (FarmLoop modes)."""
        if rings and fresh in ("fresh", "delayed"):
            V.paint_rings(p, self.picture.monsters, s)
        o = self.obs
        if o is None:
            return
        pl = o.player
        if pl is not None:
            x1, y1, x2, y2 = pl.box
            p.setPen(QPen(YOU, 2)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(x1 - 3, y1 - 3, x2 - x1 + 6, y2 - y1 + 6))
            p.drawLine(QPointF(pl.x - 18, pl.feet_y), QPointF(pl.x + 18, pl.feet_y))
            src = getattr(o, "player_source", "") or "head"
            self._label(p, "YOU" if src == "head" else f"YOU ({src})", x1 - 4, y1 - 6, YOU)
        nb = getattr(o, "name_box", None)
        if nb is not None and getattr(o, "name_score", 0.0) >= 0.80:   # optional name-tag reference: its own box
            x1, y1, x2, y2 = nb
            p.setPen(QPen(QColor(0, 220, 255), 1)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(x1 - 2, y1 - 2, x2 - x1 + 4, y2 - y1 + 4))
            if pl is not None and self.farm is not None and getattr(self.status, "running", False):
                rng = self.farm.attack_range_px          # the configured attack range, both sides
                p.setPen(QPen(QColor(255, 220, 0, 255), 1, Qt.PenStyle.DotLine))
                p.drawLine(QPointF(pl.x - rng, pl.feet_y + 4), QPointF(pl.x + rng, pl.feet_y + 4))
        if self.patrol is None:                      # Smart Patrol modes have no farming edges (F-13 completion)
            self._paint_edges(p, o)

    def _paint_edges(self, p, o):
        f = self.farm
        if f is None or o.minimap is None:
            return
        x1, y1, x2, y2 = o.minimap.rect
        pen = QPen(EDGE, 3)
        for b, by in ((f.left_bound, f.left_bound_y), (f.right_bound, f.right_bound_y)):
            if b is not None:
                bx = x1 + b; cy = y1 + (by if by is not None else (y2 - y1) / 2)
                p.setPen(pen); p.drawLine(QPointF(bx, cy - 8), QPointF(bx, cy + 3))
        pl, m = o.player, o.marker
        if pl is None or m is None:
            return
        W, H = self.width() * self.devicePixelRatioF(), self.height() * self.devicePixelRatioF()
        for side, b in (("LEFT EDGE", f.left_bound), ("RIGHT EDGE", f.right_bound)):
            if b is None:
                continue
            sx = pl.x + (b - m[0]) * f.screen_px_per_minimap_px
            if 0 <= sx < W:
                p.setPen(QPen(EDGE, 3, Qt.PenStyle.DashLine)); p.drawLine(QPointF(sx, y2 + 30), QPointF(sx, H - 60))
                self._label(p, side, sx - 34, H - 64, EDGE)
            else:
                y = pl.feet_y - 90
                tx = 8 if sx < 0 else W - 130
                self._label(p, ("<- " if sx < 0 else "") + side + (" ->" if sx >= 0 else ""), tx, y, EDGE)
