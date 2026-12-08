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
placed directly above the game in the z-order (never above other programs)."""
import ctypes
import logging
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..farm.input import live_texts, remedy


def status_line(s, live):
    """The overlay's status line for the loop snapshot `s` (mode not off). live: input.live_texts() - (reasons, keys)
    of keys whose release may not have reached the game, or None. Nothing pending: exactly the line as before. A key
    pending (0.1.3-perf1 safety re-check M-1, the stuck-key MAJOR-1 class): the line never says the keys are released
    (a focus pause's reason does) and names the key first, never cut - during a run the bot sends the release again
    when the game is in front, before any key-down; after the stop the remedy (input.remedy)."""
    if live is None:
        text = f"{s.state}  {s.reason[:70]}" if s.running else f"STOPPED  {(s.stopped_reason or '')[:70]}"
    elif s.running:
        text = f"{s.state}  KEY MAY STILL BE DOWN: {live[1]}"
    else:
        text = f"STOPPED  KEY MAY STILL BE DOWN: {live[1]}. {remedy(live[1])}"
    return text + "   (F12 = stop)"

log = logging.getLogger("msbot.ui")

KEY = QColor(1, 1, 1)                          # see-through colour (never drawn on purpose)
GWL_EXSTYLE, GWLP_HWNDPARENT = -20, -8
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
LWA_COLORKEY, WDA_EXCLUDEFROMCAPTURE, GW_OWNER, GW_HWNDPREV = 1, 0x11, 4, 3
SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_NOSIZE, SWP_NOMOVE = 0x10, 0x40, 0x1, 0x2
HWND_TOPMOST, HWND_NOTOPMOST, WS_EX_TOPMOST = -1, -2, 0x8

YOU, MON, CACHED, BAR, TARGET, EDGE, TEXT = (QColor(255, 220, 0), QColor(60, 230, 90), QColor(170, 170, 170),
                                            QColor(255, 150, 0), QColor(255, 60, 60), QColor(255, 80, 255),
                                            QColor(255, 255, 255))
GEO_FLOOR, GEO_ROPE, GEO_WARN = QColor(0, 255, 255), QColor(255, 90, 90), QColor(255, 190, 60)   # D49 geometry
SP_HERE, SP_GOAL, SP_ROPE = QColor(255, 220, 0), QColor(60, 230, 90), QColor(255, 80, 255)   # Smart Patrol plan
STATE_COL = {"ATTACK": QColor(255, 80, 80), "APPROACH": QColor(90, 170, 255), "WAIT": QColor(220, 220, 220),
             "PAUSED": QColor(255, 170, 60), "SEARCH": QColor(150, 220, 255)}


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
        self.obs = None; self.farm = None; self.status = None; self.heights = {}; self.geometry = None
        self.patrol = None                      # F-13 completion: the Smart Patrol layer (None: a FarmLoop mode)
        self._owner = None; self._rect = None; self._top = None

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

    def set_data(self, obs, farm=None, status=None, heights=None, geometry=None, patrol=None):
        """geometry: None (layer off) or (drawable | None, status text) from msbot.geometry (D49, display only).
        patrol (F-13 completion): None in the FarmLoop modes; in a Smart Patrol mode a dict - draw: the map at the
        run's registration (msbot.geometry.draw_geometry) + here / goal / rope of its plan, or None; text: a status
        line or None. A Smart Patrol mode draws NO farming edges (it has none); the attack-range line stays."""
        self.obs, self.farm, self.status = obs, farm, status
        self.geometry = geometry
        self.patrol = patrol
        if heights is not None:
            self.heights = heights
        self.update()

    # ------------------------------------------------------------------ drawing
    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), KEY)
        dpr = self.devicePixelRatioF()
        if dpr != 1:
            p.scale(1 / dpr, 1 / dpr)                # observations are in physical game pixels
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint_markers(p)
        p.end()

    def _label(self, p, text, x, y, col, size=9, bold=True):
        f = QFont("Segoe UI", size); f.setBold(bold); p.setFont(f)
        fm = p.fontMetrics(); w, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
        r = QRectF(x, y - h, w, h)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(20, 20, 20)); p.drawRoundedRect(r, 3, 3)
        p.setPen(col); p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _box(self, p, x, feet, hgt, col, width, text):
        """Square around the whole monster (from its feet up by its height) with a thick feet line, name on top -
        the Botview look."""
        x1, y1 = x - 30, feet - hgt
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, width)); p.drawRect(QRectF(x1, y1, 60, hgt))
        p.setPen(QPen(col, width + 2)); p.drawLine(QPointF(x1 - 4, feet), QPointF(x1 + 64, feet))
        self._label(p, text, x1, y1 - 3, col)

    def target_x(self):
        """x of the farm loop's current target (its text holds 'dx +30 px'), or None."""
        s, o = self.status, self.obs
        if s is None or o is None or o.player is None or not getattr(s, "target", None):
            return None
        m = re.search(r"dx ([+-]?\d+)", s.target)
        return o.player.x + int(m.group(1)) if m else None

    def paint_geometry(self, p):
        """D49 passive map geometry: floors + ropes on the minimap, ONLY when the layer confirmed the alignment;
        otherwise a short status line under the minimap (never misleading geometry)."""
        g = self.geometry
        if not g:
            return
        d, text = g
        o = self.obs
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
            y = (o.minimap.rect[3] + 16) if o is not None and o.minimap is not None else 220
            self._label(p, text[:90], 6, y, GEO_WARN, size=8, bold=False)

    def paint_patrol(self, p):
        """F-13 completion: the Smart Patrol layer - the geometry layer's floors / ropes at the run's registration and
        the run's plan on top (current platform, the leg's rope, the goal platform). The caller gives a drawing only
        while the run's registration score is >= localize.CARRY_MIN_FE; otherwise its status line."""
        sp = self.patrol
        if not sp:
            return
        d, o = sp.get("draw"), self.obs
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
            y = (o.minimap.rect[3] + 16) if o is not None and o.minimap is not None else 220
            self._label(p, sp["text"][:90], 6, y, GEO_WARN if d is None else TEXT, size=8, bold=False)

    def paint_markers(self, p):
        o = self.obs
        self.paint_geometry(p)                       # under every detection marker (display only)
        self.paint_patrol(p)
        if o is None:
            return
        tx = self.target_x()
        for b in getattr(o, "monster_bars", ()):
            x1, y1, x2, y2 = b.box
            p.setPen(QPen(BAR, 2)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawRect(QRectF(x1 - 2, y1 - 2, x2 - x1 + 4, y2 - y1 + 4))
        stale = not o.monsters_fresh and getattr(o, "monsters_age_s", 0.0) > 0.5   # scans run 5x/s: no flicker
        for m in o.monsters:
            col = CACHED if stale else MON
            hgt = self.heights.get(m.name, 50)
            is_t = tx is not None and abs(m.x - tx) <= 6
            self._box(p, m.x, m.feet_y, hgt, TARGET if is_t else col, 4 if is_t else 2,
                      ("TARGET " if is_t else "") + m.name.replace("_", " "))
        if tx is not None and not any(abs(m.x - tx) <= 6 for m in o.monsters) and o.player is not None:
            # target is an HP bar (monster being hit, template missed): box from the bar down to the feet line
            b = min(getattr(o, "monster_bars", ()), key=lambda b: abs(b.x - tx), default=None)
            feet = b.feet_y if b is not None and abs(b.x - tx) <= 6 else o.player.feet_y
            self._box(p, tx, feet, 56, TARGET, 4, "TARGET (HP bar)")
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
            if self.farm is not None and self.status is not None and getattr(self.status, "running", False):
                rng = self.farm.attack_range_px          # attack reach, both sides
                p.setPen(QPen(QColor(255, 220, 0, 255), 1, Qt.PenStyle.DotLine))
                p.drawLine(QPointF(pl.x - rng, pl.feet_y + 4), QPointF(pl.x + rng, pl.feet_y + 4))
        if self.patrol is None:                      # Smart Patrol modes have no farming edges (F-13 completion)
            self._paint_edges(p, o)
        s = self.status
        if s is not None and getattr(s, "mode", "off") != "off":
            text = status_line(s, live_texts())
            col = STATE_COL.get(s.state, TEXT) if s.running else STATE_COL["PAUSED"]
            f = QFont("Segoe UI", 10); f.setBold(True); p.setFont(f)
            W = self.width() * self.devicePixelRatioF()
            self._label(p, text, max(190, (W - p.fontMetrics().horizontalAdvance(text)) / 2), 26, col, size=10)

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


def heights_for(profile):
    """Monster height for the circles: from the learned HP-bar height (bar top -> feet), else 50 px."""
    out = {}
    for m in profile.monsters:
        h = (m.bar_offset - 8) if m.bar_offset else 50
        out[m.name] = h
        if m.group:
            out.setdefault(m.group, h)
    return out
