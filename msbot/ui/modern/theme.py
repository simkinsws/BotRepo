"""Design tokens of the modern UI. Every colour, size, spacing and font used by the modern screens comes from here.

Direction (24 Nov 2026): dark charcoal surfaces, subtle blue accent, semantic green / red / amber for status,
rounded controls and cards, no gradients, glass or decorative animation. Compact (550 px, next to the game) is a
first-class layout."""
import contextlib
import io

# ---------------------------------------------------------------- colours
BG = "#121418"               # window background (charcoal)
SIDEBAR = "#0E1013"          # navigation rail
CARD = "#1A1D23"             # cards
CARD_HOVER = "#20242B"
CARD_BORDER = "#272B33"
FIELD = "#22262E"
DIVIDER = "#262A31"
TEXT = "#E8EBEF"
TEXT_MUTED = "#B4BCC7"        # secondary text (raised contrast, 24 Nov review)
TEXT_FAINT = "#8C95A2"
ACCENT = "#5B8FD0"           # subtle blue (selection, focus, links, info)
ACCENT_SOFT = "#1E2A3A"      # selected nav item background
SUCCESS = "#3FB27F"          # running / OK / Start
SUCCESS_HOVER = "#4CC48E"
DANGER = "#E5484D"           # stopped by a problem / Stop
DANGER_HOVER = "#EE5F63"
WARNING = "#F0A63A"          # paused / attention
NEUTRAL = "#6B7280"          # idle / unknown
ON_COLOR = "#FFFFFF"         # text on green / red buttons

# ---------------------------------------------------------------- shape, spacing, type
RADIUS = 12                  # cards
RADIUS_CONTROL = 8           # buttons / inputs
SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 16, 24
CONTROL_H = 34
ACTION_H = 46                # Start / Stop
FONT = "Segoe UI Variable Text"
FONT_FALLBACK = "Segoe UI"
SIZE_CAPTION, SIZE_BODY, SIZE_TITLE, SIZE_VALUE, SIZE_HEADLINE, SIZE_PAGE = 9, 10, 11, 15, 15, 17   # points
ICON_S, ICON_M, ICON_L, ICON_TILE = 16, 18, 22, 20

# ---------------------------------------------------------------- layout
FIELD_LABEL_W, FIELD_MAX_W = 170, 360   # form rows: label column, widest control
COMPACT_MAX_W = 760          # below: compact layout (2 tiles per row, icon-only sidebar)
SIDEBAR_W, SIDEBAR_RAIL_W = 200, 60
SIDEBAR_AUTO_EXPAND_W = 980  # the sidebar opens by itself only from this window width


def quiet_import():
    with contextlib.redirect_stdout(io.StringIO()):          # the library prints an advert on import
        import qfluentwidgets
    return qfluentwidgets


def apply(app):
    """Dark theme + blue accent for QFluentWidgets controls, base style for everything else."""
    q = quiet_import()
    q.setTheme(q.Theme.DARK)
    q.setThemeColor(ACCENT)
    from PySide6.QtGui import QFont, QFontDatabase
    fam = FONT if FONT in QFontDatabase.families() else FONT_FALLBACK
    app.setFont(QFont(fam, SIZE_BODY))
    app.setStyleSheet(f"""
        QWidget#modernRoot, QWidget#modernPage {{ background: {BG}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QFrame#card {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS}px; }}
        QFrame#tile {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS}px; }}
        QFrame#tile:hover {{ background: {CARD_HOVER}; }}
        QFrame#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {DIVIDER}; }}
        QLabel {{ color: {TEXT}; background: transparent; }}
        QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
        QLabel[role="faint"] {{ color: {TEXT_FAINT}; font-size: {SIZE_CAPTION}pt; }}
        QLabel[role="caption"] {{ color: {TEXT_MUTED}; font-size: {SIZE_CAPTION}pt; }}
        QLabel[role="overline"] {{ color: {TEXT_FAINT}; font-size: {SIZE_CAPTION}pt; font-weight: 600;
                                   letter-spacing: 1px; }}
        QLabel[role="title"] {{ font-size: {SIZE_TITLE}pt; font-weight: 600; }}
        QLabel[role="value"] {{ font-size: {SIZE_VALUE}pt; font-weight: 700; }}
        QLabel[role="chipValue"] {{ font-size: {SIZE_TITLE}pt; font-weight: 700; }}
        QLabel[role="headline"] {{ font-size: {SIZE_HEADLINE}pt; font-weight: 600; }}
        QLabel[role="page"] {{ font-size: {SIZE_PAGE}pt; font-weight: 600; }}
        QLabel[role="brand"] {{ font-size: {SIZE_TITLE}pt; font-weight: 700; }}
        QFrame#divider {{ background: {DIVIDER}; border: none; max-height: 1px; min-height: 1px; }}
        QToolTip {{ background: {FIELD}; color: {TEXT}; border: 1px solid {CARD_BORDER}; padding: 6px; }}
    """)
    return q
