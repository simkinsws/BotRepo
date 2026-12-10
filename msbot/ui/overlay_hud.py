"""Overlay V2: the status HUD drawn on the game window (display only; never fed back into perception or decisions).

The owner approved this design on 2026-12-08: the V2 HUD, D1 / D3 (revised) / D5, and D2 (the normal view is the HUD
only). Plan, evidence and mockups: MAPLE_BOT_CONTEXT/poc_readiness/OVERLAY_V2_PLAN.md and poc_out/overlay_v2/.

The window it is drawn on (GameOverlay) is a colour-keyed layered window. Every KEY pixel is see-through; every other
pixel is OPAQUE. So:
- nothing translucent can be drawn over the game. The rim's "glow" is two opaque rings, and every anti-aliased outer
  edge blends into a dark outline;
- inside the opaque body, gradients, the inner glow, separators, icons, bars and text blend normally.

Truthfulness rules (owner):
- real data only. A missing value shows "—", never a guess. No totals, no "live", no confidence figures;
- no spatial marker in the normal view. The recorded monster picture is 0.23-0.6 s old when shown, so a marker would
  stand where a monster WAS. The lab-only diagnostic view draws rings, captioned with the picture's age;
- the picture's age is computed at PAINT time as now - capture time, so a waiting display only makes it larger;
- D3 revised: the age has no green. Normal age is neutral ink, delayed is amber, stale is muted, missing is grey;
- safety texts outrank decoration. They are shown in full, word-wrapped, never cut.

Coordinates are the PHYSICAL pixels of the game's client area (GameOverlay.paintEvent scales by 1/dpr), so the layout
is a pure function of (client width, client height, minimap rect).

Caches: the static body per (layout, variant); the brand per size; icons per (name, colour, size, stroke, fill); the
strip's wrapped text per (layout, text). Per frame: one body blit, a few icon blits, up to 8 text runs and 2 bar
fills."""
import math
import re
from dataclasses import dataclass, replace
from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtSvg import QSvgRenderer

from .. import release
from ..farm.input import remedy
from .run_words import OTHER_STATE, STALE_S, STATE_ICON, STATE_WORD, state_word  # noqa: F401 (T-1)

KEY = QColor(1, 1, 1)                     # the window's see-through colour (game_overlay.KEY)
LUCIDE = release.resource_path("msbot/assets/icons/lucide")     # the bundled Lucide icons (ISC, lucide-static 0.469.0)

# ------------------------------------------------------------------ design tokens (the owner's Overlay V2 spec)
T = dict(bg_dark="#080615", bg_primary="#100B23", bg_secondary="#1B1033", purple="#A855F7", purple_bright="#C084FC",
         purple_hi="#E9D5FF", purple_deep="#6D28D9", text="#F8F5FF", text2="#D8CDEE", muted="#9A90B3",
         success="#22C55E", success_bright="#39FF88", warning="#FBBF24", danger="#F43F5E", danger_bright="#FF4567",
         mp="#0EA5E9", mp_bright="#38BDF8")


def c(name, a=None):
    q = QColor(T.get(name, name))
    if a is not None:
        q.setAlphaF(a)
    return q


# ------------------------------------------------------------------ the monster picture's age (D3, revised)
FRESH_MAX_S = 0.60        # above this the age turns "delayed" (measured perf1 per-tick p95: 0.586 s)
FRESH_BACK_S = 0.55       # hysteresis: back to "normal" only below this
FUTURE_TOL_S = 0.05       # a capture time later than now comes from another clock: no age (monster_source C1)
NO_PICTURE_T = -1e9       # monster_source.NO_PICTURE_T: the capture time is unknown
OK_STATUS = ("ok", "partial", "OK", "TOO_MANY")      # monster_source: a source that produced a usable list
# "fresh" means the pipeline's NORMAL age, never real time: neutral ink, no green (owner, D3 revised)
FRESH_COL = {"fresh": "text2", "delayed": "warning", "stale": "#B59A6A", "unavailable": "muted"}

# STALE_S and the run's state words / icons (STATE_WORD, STATE_ICON, OTHER_STATE, state_word) live in
# msbot/ui/run_words.py, shared with the Dashboard (T-1, 2026-12-09), and are imported above unchanged
ICONS = sorted(set(STATE_ICON.values()) | {"activity", "crosshair", "scan-search", "timer", "circle-dashed", "heart",
                                           "droplet", "triangle-alert", "eye"})     # every icon the HUD can draw


def freshness(age, ok, prev="fresh"):
    """The age state of the monster picture. age: seconds or None; ok: the source produced a usable list. prev: the
    state shown before (hysteresis between fresh and delayed only; stale is the decision's exact rule)."""
    if age is None or not ok or age < -FUTURE_TOL_S:
        return "unavailable"
    if age > STALE_S:
        return "stale"
    if age > FRESH_MAX_S:
        return "delayed"
    if prev == "delayed" and age >= FRESH_BACK_S:
        return "delayed"
    return "fresh"


def picture_age(picture, now):
    """now - the picture's capture time, or None (no picture, or an unknown capture time)."""
    if picture is None or picture.picture_t is None or picture.picture_t <= NO_PICTURE_T:
        return None
    return now - picture.picture_t


# ------------------------------------------------------------------ icons and the brand mark
@lru_cache(maxsize=None)
def _svg(name):
    f = LUCIDE / f"{name}.svg"
    if not f.exists():
        raise FileNotFoundError(f"Lucide icon {name!r} is not bundled ({f})")
    return f.read_text(encoding="utf-8")


@lru_cache(maxsize=256)
def icon(name, color, size, stroke=2.0, fill=None):
    """Cached icon image (physical px). fill: a colour for the filled glyphs (heart, droplet)."""
    data = _svg(name).replace("currentColor", color).replace('stroke-width="2"', f'stroke-width="{stroke}"')
    if fill:
        data = data.replace('fill="none"', f'fill="{fill}"', 1)
    r = QSvgRenderer(QByteArray(data.encode("utf-8")))
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.RenderHint.Antialiasing); r.render(p, QRectF(0, 0, size, size)); p.end()
    return img


# an original vector maple leaf (half outline, mirrored), unit radius
_LEAF_R = [(0.0, -1.0), (0.14, -0.70), (0.33, -0.79), (0.23, -0.36), (0.56, -0.52), (0.63, -0.39), (0.99, -0.42),
           (0.80, -0.11), (0.93, 0.01), (0.50, 0.15), (0.61, 0.40), (0.24, 0.30), (0.07, 0.50), (0.05, 0.98)]
LEAF_STOPS = [(0.0, "#F0D5FF"), (0.28, "#C084FC"), (0.55, "#A855F7"), (0.80, "#7C3AED"), (1.0, "#5B21B6")]


def leaf_path(cx, cy, r):
    pts = _LEAF_R + [(-x, y) for x, y in reversed(_LEAF_R[1:])]
    path = QPainterPath(QPointF(cx + pts[0][0] * r, cy + pts[0][1] * r))
    for x, y in pts[1:]:
        path.lineTo(QPointF(cx + x * r, cy + y * r))
    path.closeSubpath()
    return path


def grad145(rect, stops):
    """CSS linear-gradient(145deg, ...) over rect."""
    a = math.radians(145)
    vx, vy = math.sin(a), -math.cos(a)
    half = (abs(rect.width() * vx) + abs(rect.height() * vy)) / 2
    cx, cy = rect.center().x(), rect.center().y()
    g = QLinearGradient(cx - vx * half, cy - vy * half, cx + vx * half, cy + vy * half)
    for pos, col in stops:
        g.setColorAt(pos, QColor(col))
    return g


@lru_cache(maxsize=16)
def brand(size):
    """The brand badge: a dark circle, a controlled inner glow and the gradient leaf. It is drawn ON the opaque body, so
    its glow blends against the body, never against the game."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = size / 2
    rg = QRadialGradient(r, r * 0.9, r)
    rg.setColorAt(0.0, QColor("#2A1650")); rg.setColorAt(0.65, QColor("#130B28")); rg.setColorAt(1.0, QColor("#0A0617"))
    p.setPen(QPen(c("purple_bright", 0.55), max(1.0, size / 30)))
    p.setBrush(QBrush(rg)); p.drawEllipse(QRectF(0.75, 0.75, size - 1.5, size - 1.5))
    glow = QRadialGradient(r, r * 0.95, r * 0.85)
    glow.setColorAt(0.0, c("purple", 0.55)); glow.setColorAt(0.6, c("purple", 0.18)); glow.setColorAt(1.0, c("purple", 0.0))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(glow)); p.drawEllipse(QRectF(r * 0.15, r * 0.1, r * 1.7, r * 1.7))
    lp = leaf_path(r, r * 1.04, r * 0.80)
    p.setPen(QPen(QColor(240, 213, 255, 210), max(0.7, size / 40), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(QBrush(grad145(lp.boundingRect(), LEAF_STOPS)))
    p.drawPath(lp)
    if size >= 40:                                          # the midrib only where it stays crisp
        p.setPen(QPen(QColor(90, 33, 182, 200), size / 36, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(r, r * 1.05 - r * 0.30), QPointF(r, r * 1.05 + r * 0.70))
    p.end()
    return img


_FONTS = {}


def font(px, weight):
    """Cached QFont. Segoe UI: the React UI's stack is Inter -> Segoe UI Variable -> Segoe UI. Inter is not bundled and
    Segoe UI Variable is Windows 11 only, so Windows 10 resolves to Segoe UI."""
    f = _FONTS.get((px, weight))
    if f is None:
        f = QFont("Segoe UI")
        f.setPixelSize(px); f.setWeight(QFont.Weight(weight))
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.1)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        try:
            f.setFeature(QFont.Tag("tnum"), 1)                # tabular numerals (Qt >= 6.7)
        except Exception:
            pass
        _FONTS[(px, weight)] = f
    return f


# ------------------------------------------------------------------ layout
@dataclass(frozen=True)
class Layout:
    W: int
    H: int
    s: float
    compact: bool
    x: float
    y: float
    w: float
    h: float
    slots: tuple          # ((name, x0, x1), ...) in HUD-local coordinates
    seps: tuple           # separator x positions (HUD-local)
    f_primary: int
    f_secondary: int
    f_small: int


REF_W, REF_H = 800, 600                 # the owner's visual reference size (NOT a hard-coded layout)
TOP_FRAC = 48 / 600     # [M] the HUD's top edge: just under the Quest Helper bar (y 23-40 on the recorded 800x600 Cosmic
                        # frames) and under the game's top notices ('Welcome to Scania!', y 8-20)
# INV-68 (owner 2026-12-10: "slightly reduce the Overlay width so it does not overlap the Cosmic minimap; preserve its
# design"): the HUD clears the engine's minimap rect (obs.minimap.rect), which is the map CONTENT. The minimap WINDOW
# can be wider: on Henesys Hunting Ground II at 800x600 the content ends at x 161 but the window (its title, the map
# name) at x 205 [M, tests/fixtures/real/marker_reference/hhg2_stall_frame_45.00.png], so the 576 px HUD, centred in the
# band right of the content, covered the window's right edge (body from x 194). Only the spacing without text is
# narrower (pad 10.5 -> 9, separator gap 6.5 -> 5, the target / monster slots' nominal slack 88 / 62 -> 80 / 60, the
# HP / MP column 84 -> 76): 537 px at 800x600, body from x 213 there. Type, height, radius, icons, colours, every
# worst-case text (each slot is still at least as wide as it) and the placement rule are unchanged.
NOMINAL = dict(pad=9.0, brand=29, gap=5.0, state=98, target=80, mon=60, age=50, vit=76, f12=44, h=44, radius=20,
               primary=13, secondary=11, small=10)
FLOOR = dict(primary=12, secondary=10, small=9)     # the readable minimum (physical px)
RIM = 3                                             # the rim rings outside the body (px)


@lru_cache(maxsize=32)
def layout(W, H, minimap=None):
    """The HUD geometry for a client area of W x H physical px. minimap: (x1, y1, x2, y2) of the game's minimap (the
    engine's obs.minimap.rect) or None.
    - Width, height, radius and type scale with s = min(W / 800, H / 600), clamped to [0.8, 2.0]; type never goes below
      FLOOR.
    - Every slot is as wide as its WORST-CASE text at the chosen type, so nothing jumps when a text changes and nothing
      is clipped.
    - When the free band is too narrow: first compact (drops the 'seen' / 'stop' words and the target distance), then
      the target slot goes, then the HUD moves under the minimap. It never stretches and never covers the minimap."""
    s = max(0.8, min(2.0, min(W / REF_W, H / REF_H)))
    n = {k: v * s for k, v in NOMINAL.items()}
    fp = max(FLOOR["primary"], round(NOMINAL["primary"] * s))
    fs = max(FLOOR["secondary"], round(NOMINAL["secondary"] * s))
    fm = max(FLOOR["small"], round(NOMINAL["small"] * s))
    ic, ic2 = round(16 * s), round(14 * s)
    adv_p = QFontMetricsF(font(fp, 700)).horizontalAdvance
    adv_s = QFontMetricsF(font(fs, 600)).horizontalAdvance
    adv_b = QFontMetricsF(font(fs, 700)).horizontalAdvance
    adv_k = QFontMetricsF(font(fm, 700)).horizontalAdvance
    adv_w = QFontMetricsF(font(fm, 500)).horizontalAdvance
    words = set(STATE_WORD.values()) | {OTHER_STATE}
    full = dict(state=ic + 6 * s + max(adv_p(t) for t in words) + 2,
                target=ic2 + 5 * s + adv_s("Pig · 999 px") + 2,
                mon=ic2 + 5 * s + adv_s("99 seen") + 2, age=ic2 + 5 * s + adv_b("9.99 s") + 2,
                f12=adv_k("F12") + 8 * s + 4 * s + adv_w("stop") + 2)
    tight = dict(target=ic2 + 5 * s + adv_s("No target") + 2, mon=ic2 + 5 * s + adv_s("99") + 2,
                 f12=adv_k("F12") + 8 * s + 2)
    for k, v in full.items():
        n[k] = max(n[k], v)
    margin = round(6 * s)
    h = round(n["h"])
    top = round(TOP_FRAC * H)
    left = margin
    if minimap is not None and minimap[1] < top + h and minimap[3] > top:    # the minimap reaches into the HUD band
        left = minimap[2] + round(8 * s)
    right = W - margin
    band = right - left
    order = ["brand", "state", "target", "mon", "age", "vit", "f12"]
    widths = {k: n[k] for k in order}
    sep_block = 2 * n["gap"] + 1
    total = 2 * n["pad"] + sum(widths.values()) + sep_block * (len(order) - 1)
    compact = False
    if total > band:
        compact = True
        widths.update(tight)
        total = 2 * n["pad"] + sum(widths.values()) + sep_block * (len(order) - 1)
    if total > band:                       # still too narrow: the target slot goes (state, age, HP / MP, F12 stay)
        order.remove("target")
        total = 2 * n["pad"] + sum(widths[k] for k in order) + sep_block * (len(order) - 1)
    if total > band and minimap is not None:   # a very narrow window: under the minimap, full width (never over it)
        top = minimap[3] + margin
        left, band = margin, W - 2 * margin
    w = min(total, band)
    x = left + (band - w) / 2
    slots, seps, cur = [], [], n["pad"]
    for i, k in enumerate(order):
        slots.append((k, cur, cur + widths[k]))
        cur += widths[k]
        if i < len(order) - 1:
            seps.append(cur + n["gap"] + 0.5)
            cur += sep_block
    return Layout(W, H, s, compact, round(x), top, round(w), h, tuple(slots), tuple(seps), fp, fs, fm)


# ------------------------------------------------------------------ the data the HUD is given (real data only)
@dataclass(frozen=True)
class HudData:
    state: str = "-"                       # the run's state word key (snapshot.state), "STOPPED" after a stop
    target: tuple = None                   # (name, distance px) from the decision's own text, or None
    hp: float = None                       # HP % read on the frame the overlay was given, or None (unreadable)
    mp: float = None
    obs_t: float = None                    # capture time (monotonic) of the observation target / HP / MP come from
    old: bool = False                      # set at paint (aged()): that observation is older than STALE_S


def target_from_reason(reason):
    """(name, distance px) of the planner's ATTACK / APPROACH reason (msbot.farm.planner), or None."""
    m = re.match(r"(.+?) in range \((\d+) <=", reason or "") or re.match(r"(.+?) (\d+) px to the (left|right)$",
                                                                       reason or "")
    return (m.group(1), int(m.group(2))) if m else None


def _vital(obs, name):
    v, st = getattr(obs, name, None), getattr(getattr(obs, f"{name}_status", None), "value", None)
    return float(v.percent) if v is not None and st == "OK" else None


def hud_data(snap, obs):
    """The HUD's data from ONE loop snapshot and the observation of the same update, or None when no run has been
    started (no HUD). The decision fields (state, target) come from the snapshot; HP / MP from the observation. obs_t:
    that observation's capture time (aged() decides at paint whether target / HP / MP are still shown)."""
    if snap is None or getattr(snap, "mode", "off") == "off":
        return None
    state = snap.state if snap.running else "STOPPED"
    target = target_from_reason(snap.reason) if snap.running and state in ("ATTACK", "APPROACH") else None
    return HudData(state=state or "-", target=target, hp=_vital(obs, "hp"), mp=_vital(obs, "mp"),
                   obs_t=getattr(obs, "t", None))


def aged(d, now):
    """`d` as the HUD shows it at `now` (paint time, like the picture's age): once the observation is older than
    STALE_S (frames stall), the values taken from it - the target (the decision on it), HP, MP - are unknown ("—"),
    never shown as current. The state is the run's own published state and stays."""
    if d is None or d.obs_t is None or now - d.obs_t <= STALE_S:
        return d
    return replace(d, target=None, hp=None, mp=None, old=True)


def safety_text(s, live):
    """(severity, text) of the snapshot `s` for the warning strip, or (None, None). The text is shown IN FULL (word
    wrapped, never cut). live: input.live_texts() - (reasons, keys) of keys whose release may not have reached the
    game, or None. The overlay's ONE safety-text source (it replaces game_overlay.status_line, same rules: the
    0.1.3-perf1 safety re-check M-1, the stuck-key MAJOR-1 class): while a key's release may not have reached the game
    the text names the key FIRST and nothing says the keys were released (a focus pause's reason does); during a run
    the bot sends the release again when the game is in front, before any key-down; after a stop the remedy
    (input.remedy) follows. Nothing pending: the stop reason / the pause reason in full."""
    if s is None or getattr(s, "mode", "off") == "off":
        return None, None
    if live is not None:
        return "stop", f"KEY MAY STILL BE DOWN: {live[1]}" + ("" if s.running else f". {remedy(live[1])}")
    if not s.running:
        return "stop", s.stopped_reason or "Stopped."
    if s.state == "PAUSED":
        return "pause", s.reason or "Paused."
    if s.state == "LATCHED":
        return "stop", s.reason or "Stopped."
    return None, None


# ------------------------------------------------------------------ painter
VARIANT = {   # rim rings (outer -> inner), border, separator tint
    "normal": ("#1E0C3D", "#7C3AED", (200, 150, 255, 0.95), (192, 132, 252)),
    "stop": ("#3A0712", "#E11D48", (255, 107, 133, 0.85), (255, 120, 150)),
    "pause": ("#3A2604", "#D97706", (251, 191, 36, 0.80), (251, 191, 36)),
}
HIDDEN = {"stop": ("target", "mon", "age"), "pause": ("target",)}    # slots a stop / pause does not talk about
STRIP = {"stop": ("#FF4567", "#2A0812", "#16040A", "#FFE4EA", "triangle-alert"),
         "pause": ("#FBBF24", "#2A1C05", "#140D02", "#FFF3D6", "triangle-alert"),
         "diag": ("#7C5BB5", "#1A1030", "#0D0819", "#D8CDEE", "eye")}


class Hud:
    def __init__(self):
        self._body = {}
        self._wrap = {}

    def body_rect(self, L):
        return QRectF(L.x - RIM, L.y - RIM, L.w + 2 * RIM, L.h + 2 * RIM)

    # ---- the cached static body
    def body(self, L, variant):
        k = (L, variant)
        img = self._body.get(k)
        if img is not None:
            return img
        if len(self._body) > 12:                   # a few layouts x 3 variants; a resize must not pile them up
            self._body.clear()
        pad = RIM
        img = QImage(int(L.w + 2 * pad), int(L.h + 2 * pad), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rad = NOMINAL["radius"] * L.s
        outer, mid, border, sep = VARIANT[variant]
        r0 = QRectF(pad, pad, L.w, L.h)
        # faux glow: two OPAQUE rings outside the border (colour key: no translucent bloom over the game)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(outer)); p.drawRoundedRect(r0.adjusted(-2.2, -2.2, 2.2, 2.2), rad + 2.2, rad + 2.2)
        p.setBrush(QColor(mid)); p.drawRoundedRect(r0.adjusted(-1.1, -1.1, 1.1, 1.1), rad + 1.1, rad + 1.1)
        g = QLinearGradient(0, r0.top(), 0, r0.bottom())
        g.setColorAt(0.0, QColor(32, 20, 57)); g.setColorAt(0.46, QColor(15, 10, 30)); g.setColorAt(1.0, QColor(7, 5, 19))
        p.setBrush(QBrush(g)); p.drawRoundedRect(r0, rad, rad)
        for i in range(1, 7):                      # the inner glow: inset strokes inside the opaque body
            q = QColor(139, 92, 246); q.setAlphaF(0.10 * (1 - i / 7) * 1.6)
            p.setPen(QPen(q, 1.0)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r0.adjusted(i, i, -i, -i), max(1.0, rad - i), max(1.0, rad - i))
        hl = QLinearGradient(r0.left() + rad * 0.6, 0, r0.right() - rad * 0.6, 0)   # the top highlight
        hl.setColorAt(0.0, QColor(255, 255, 255, 0)); hl.setColorAt(0.15, QColor(255, 255, 255, 38))
        hl.setColorAt(0.85, QColor(255, 255, 255, 38)); hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(QBrush(hl), 1.0))
        p.drawLine(QPointF(r0.left() + rad * 0.6, r0.top() + 1.5), QPointF(r0.right() - rad * 0.6, r0.top() + 1.5))
        bc = QColor(border[0], border[1], border[2]); bc.setAlphaF(border[3])
        p.setPen(QPen(bc, 1.0)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r0.adjusted(0.5, 0.5, -0.5, -0.5), rad - 0.5, rad - 0.5)
        hidden = HIDDEN.get(variant, ())
        for i, sx in enumerate(L.seps):           # no separator in front of a slot the variant hides
            if L.slots[i + 1][0] in hidden:
                continue
            sg = QLinearGradient(0, r0.top() + L.h * 0.18, 0, r0.bottom() - L.h * 0.18)
            a, b2 = QColor(*sep, 0), QColor(*sep, 77)
            sg.setColorAt(0.0, a); sg.setColorAt(0.5, b2); sg.setColorAt(1.0, a)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(sg))
            p.drawRect(QRectF(pad + round(sx), r0.top() + L.h * 0.18, 1, L.h * 0.64))
        for name, x0, x1 in L.slots:
            if name == "brand":
                bs = int(round(NOMINAL["brand"] * L.s))
                p.drawImage(QPointF(pad + x0 + (x1 - x0 - bs) / 2, pad + (L.h - bs) / 2), brand(bs))
            elif name == "f12":
                self._keycap(p, L, QRectF(pad + x0, pad, x1 - x0, L.h))
        p.end()
        self._body[k] = img
        return img

    def _keycap(self, p, L, slot):
        f = font(L.f_small, 700)
        fm = QFontMetricsF(f)
        kw, kh = fm.horizontalAdvance("F12") + 8 * L.s, L.f_small + 8 * L.s
        cap = QRectF(slot.left(), slot.center().y() - kh / 2, kw, kh)
        if not L.compact:
            word_w = QFontMetricsF(font(L.f_small, 500)).horizontalAdvance("stop")
            cap.moveLeft(slot.left() + (slot.width() - kw - 4 * L.s - word_w) / 2)
        else:
            cap.moveLeft(slot.left() + (slot.width() - kw) / 2)
        g = QLinearGradient(0, cap.top(), 0, cap.bottom())
        g.setColorAt(0.0, QColor("#2A1C47")); g.setColorAt(1.0, QColor("#140D26"))
        p.setPen(QPen(QColor(154, 144, 179, 170), 1.0)); p.setBrush(QBrush(g))
        p.drawRoundedRect(cap.adjusted(0.5, 0.5, -0.5, -0.5), 4 * L.s, 4 * L.s)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
        p.drawLine(QPointF(cap.left() + 3, cap.top() + 1.5), QPointF(cap.right() - 3, cap.top() + 1.5))
        p.setFont(f); p.setPen(c("text"))
        p.drawText(cap, Qt.AlignmentFlag.AlignCenter, "F12")
        if not L.compact:
            p.setFont(font(L.f_small, 500)); p.setPen(c("muted"))
            p.drawText(QRectF(cap.right() + 4 * L.s, slot.top(), 60, slot.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "stop")

    # ---- per frame
    def paint(self, p, L, d, severity=None, warning=None, seen=None, age=None, fresh="unavailable"):
        """Paint the HUD for `d` (HudData). severity / warning: safety_text(); seen: boxes in the monster picture, or
        None; age: its age at this paint (s) or None; fresh: freshness(). Returns the painted rect (physical px)."""
        variant = severity or "normal"
        p.drawImage(QPointF(L.x - RIM, L.y - RIM), self.body(L, variant))
        ox, oy = L.x, L.y
        ic, ic2 = int(round(16 * L.s)), int(round(14 * L.s))
        hidden = HIDDEN.get(variant, ())
        for name, x0, x1 in L.slots:
            if name in hidden:
                continue
            slot = QRectF(ox + x0, oy, x1 - x0, L.h)
            if name == "state":
                self._state(p, L, slot, d.state, ic)
            elif name == "target":
                self._target(p, L, slot, d.target, ic2, unknown=d.old)
            elif name == "mon":
                self._mon(p, L, slot, seen, fresh, ic2)
            elif name == "age":
                self._age(p, L, slot, age, fresh, ic2)
            elif name == "vit":
                self._vitals(p, L, slot, d)
        rect = self.body_rect(L)
        if warning:
            rect = rect.united(self.strip(p, L, warning, severity))
        return rect

    def _text(self, p, rect, text, px, weight, color, align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft):
        p.setFont(font(px, weight)); p.setPen(color)
        p.drawText(rect, align, text)

    def _state(self, p, L, slot, st, ic):
        word = state_word(st)
        col = "danger_bright" if word == "STOPPED" else "warning" if word == "PAUSED" else "purple_bright"
        p.drawImage(QPointF(slot.left(), slot.center().y() - ic / 2), icon(STATE_ICON.get(st, "activity"), T[col], ic,
                                                                            2.2))
        tc = c("danger_bright") if word == "STOPPED" else c("warning") if word == "PAUSED" else c("text")
        self._text(p, slot.adjusted(ic + 6 * L.s, 0, 0, 0), word, L.f_primary, 700, tc)

    def _target(self, p, L, slot, target, ic, unknown=False):
        y = slot.center().y()
        if target is None:                       # unknown: the observation is too old to say (aged())
            p.drawImage(QPointF(slot.left(), y - ic / 2), icon("crosshair", T["muted"], ic, 2.0))
            self._text(p, slot.adjusted(ic + 5 * L.s, 0, 0, 0), "—" if unknown else "No target", L.f_secondary, 500,
                       c("muted"))
            return
        name, dist = target
        p.drawImage(QPointF(slot.left(), y - ic / 2), icon("crosshair", T["danger_bright"], ic, 2.0))
        txt = name if (L.compact or dist is None) else f"{name} · {dist} px"
        fm = QFontMetricsF(font(L.f_secondary, 600))
        room = slot.width() - ic - 5 * L.s
        if fm.horizontalAdvance(txt) > room:                 # a long monster name: the distance goes first
            txt = fm.elidedText(name, Qt.TextElideMode.ElideRight, room)
        self._text(p, slot.adjusted(ic + 5 * L.s, 0, 0, 0), txt, L.f_secondary, 600, c("text2"))

    def _mon(self, p, L, slot, seen, fresh, ic):
        y = slot.center().y()
        dim = fresh in ("stale", "unavailable")
        p.drawImage(QPointF(slot.left(), y - ic / 2), icon("scan-search", T["muted"] if dim else T["purple_bright"],
                                                            ic, 2.0))
        txt = "—" if seen is None or fresh == "unavailable" else (f"{seen}" if L.compact else f"{seen} seen")
        self._text(p, slot.adjusted(ic + 5 * L.s, 0, 0, 0), txt, L.f_secondary, 600, c("muted") if dim else c("text2"))

    def _age(self, p, L, slot, age, fresh, ic):
        y = slot.center().y()
        fcol = T.get(FRESH_COL[fresh], FRESH_COL[fresh])
        name = "timer" if fresh != "unavailable" else "circle-dashed"
        p.drawImage(QPointF(slot.left(), y - ic / 2), icon(name, fcol, ic, 2.0))
        txt = ("—" if age is None or fresh == "unavailable" else "≥10 s" if age >= 9.995    # never an understated age
               else f"{max(0.0, age):.2f} s")                  # -0.05..0 s (rounding tolerance) reads 0.00 s
        self._text(p, slot.adjusted(ic + 5 * L.s, 0, 0, 0), txt, L.f_secondary, 700, QColor(fcol))

    def _bar(self, p, L, r, pct, kind):
        rad = 5 * L.s
        tg = QLinearGradient(0, r.top(), 0, r.bottom())              # the recessed track
        tg.setColorAt(0.0, QColor("#05030C")); tg.setColorAt(1.0, QColor("#120B22"))
        p.setPen(QPen(QColor("#2B2045"), 1.0)); p.setBrush(QBrush(tg))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        fw = r.width() * max(0.0, min(100.0, pct)) / 100.0 if pct is not None else 0.0
        if pct is not None and fw > 0:
            low = fw < rad * 2                     # below the rounded ends' width: the same fill, CLIPPED to the value
            fr = QRectF(r.left(), r.top(), max(fw, rad * 2), r.height())   # (never a wider bar than the value)
            if low:
                p.save(); p.setClipRect(QRectF(r.left(), r.top(), fw, r.height()), Qt.ClipOperation.IntersectClip)
            g = QLinearGradient(0, fr.top(), 0, fr.bottom())
            stops = ((0, "#FF8199"), (0.24, "#FF4567"), (0.55, "#E11D48"), (1, "#9F1239")) if kind == "hp" else \
                    ((0, "#7DD3FC"), (0.24, "#38BDF8"), (0.55, "#0284C7"), (1, "#075985"))
            for pos, colr in stops:
                g.setColorAt(pos, QColor(colr))
            bc = QColor(255, 140, 170, 166) if kind == "hp" else QColor(125, 211, 252, 166)
            p.setPen(QPen(bc, 1.0)); p.setBrush(QBrush(g))
            p.drawRoundedRect(fr.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
            p.setPen(QPen(QColor(255, 255, 255, 97), 1.0))
            p.drawLine(QPointF(fr.left() + rad * 0.8, fr.top() + 1.5), QPointF(fr.right() - rad * 0.8, fr.top() + 1.5))
            if low:
                p.restore()
        txt = f"{pct:.0f}%" if pct is not None else "—"
        p.setFont(font(max(L.f_small, round(10 * L.s)), 700))
        p.setPen(QColor(0, 0, 0, 150)); p.drawText(r.translated(0, 1), Qt.AlignmentFlag.AlignCenter, txt)
        p.setPen(c("text") if pct is not None else c("muted")); p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)

    def _vitals(self, p, L, slot, d):
        bh, gap = round(12 * L.s), round(4 * L.s)
        top = slot.center().y() - (2 * bh + gap) / 2
        ic = int(round(12 * L.s))
        bx, bw = slot.left() + ic + 4 * L.s, slot.width() - ic - 4 * L.s
        for i, (kind, pct) in enumerate((("hp", d.hp), ("mp", d.mp))):
            y = top + i * (bh + gap)
            colr = T["muted"] if pct is None else "#FF4567" if kind == "hp" else "#38BDF8"
            p.drawImage(QPointF(slot.left(), y + (bh - ic) / 2),
                        icon("heart" if kind == "hp" else "droplet", colr, ic, 1.5, fill=colr))
            self._bar(p, L, QRectF(bx, y, bw, bh), pct, kind)

    # ---- the strip under the HUD: a safety text, or the diagnostic caption
    def _strip_geometry(self, L, text, kind):
        k = (L, text, kind)
        g = self._wrap.get(k)
        if g is None:
            if len(self._wrap) > 32:
                self._wrap.clear()
            f = font(max(L.f_secondary, round(12 * L.s)), 600)
            fm = QFontMetricsF(f)
            pad = 10 * L.s
            ic = int(round(14 * L.s))
            inner_w = L.w - 2 * pad - (ic + 6 * L.s)
            br = fm.boundingRect(QRectF(0, 0, inner_w, 4000), int(Qt.TextFlag.TextWordWrap), text)
            r = QRectF(L.x + 8 * L.s, L.y + L.h + 3 * L.s, L.w - 16 * L.s, br.height() + 12 * L.s)
            g = self._wrap[k] = (f, fm, pad, ic, br.height(), r)
        return g

    def strip_rect(self, L, text, kind):
        """The strip's rect (physical px) including its outline, for the window's update region."""
        r = self._strip_geometry(L, text, kind)[5]
        return r.adjusted(-2, -2, 2, 2)

    def strip(self, p, L, text, kind):
        """An attached strip under the HUD: full width, its height grows with the text (word wrap), never truncated."""
        f, fm, pad, ic, th, r = self._strip_geometry(L, text, kind)
        edge, fill_top, fill_bot, text_col, icon_name = STRIP[kind]
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#08040F"))
        p.drawRoundedRect(r.adjusted(-1.2, -1.2, 1.2, 1.2), 9 * L.s + 1.2, 9 * L.s + 1.2)
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0.0, QColor(fill_top)); g.setColorAt(1.0, QColor(fill_bot))
        p.setPen(QPen(QColor(edge), 1.0)); p.setBrush(QBrush(g))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 9 * L.s, 9 * L.s)
        tx = r.left() + pad - 8 * L.s
        p.drawImage(QPointF(tx, r.top() + 6 * L.s + (fm.height() - ic) / 2), icon(icon_name, edge, ic, 2.2))
        tx += ic + 6 * L.s
        p.setFont(f); p.setPen(QColor(text_col))
        p.drawText(QRectF(tx, r.top() + 6 * L.s, r.right() - tx - pad + 8 * L.s, th),
                   int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft), text)
        return self.strip_rect(L, text, kind)


def diagnostic_caption(age, fresh):
    """The diagnostic view's caption: the monster rings show a RECORDED picture, never the present."""
    if fresh in ("fresh", "delayed") and age is not None:
        return (f"Diagnostic view · monster rings show the recorded picture from {max(0.0, age):.2f} s ago "
                "(where monsters were, not where they are)")
    if fresh == "stale" and age is not None:
        return (f"Diagnostic view · monster rings hidden: the picture is {min(age, 99.99):.2f} s old "
                "(decision limit 0.80 s)")
    return "Diagnostic view · monster rings hidden: no monster picture"


def paint_rings(p, monsters, s=1.0):
    """Diagnostic view only, and only for a usable picture (the caller checks): a ring at each recorded monster's feet.
    No target bracket: no target box is published from the same picture (OVERLAY_V2_PLAN.md section 4)."""
    ring_dark, ring = QColor("#0B3D20"), QColor("#39FF88")
    p.setBrush(Qt.BrushStyle.NoBrush)
    for m in monsters:
        x1, _, x2, _ = m.box
        rx = max(16.0, (x2 - x1) * 0.62)
        ry = max(4.0, rx * 0.22)
        e = QRectF(m.x - rx, m.feet_y - ry, 2 * rx, 2 * ry)
        p.setPen(QPen(ring_dark, 3.2 * s)); p.drawEllipse(e)          # an opaque dark ring under the colour ring
        p.setPen(QPen(ring, 1.6 * s)); p.drawEllipse(e)
