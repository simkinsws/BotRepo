"""Design tokens of the modern UI (redesign prototype, branch ui-redesign-prototype). Every colour, size and spacing
used by the modern screens comes from here; nothing is hard-coded in the pages.

Direction (approved reference, 24 Nov 2026): premium dark mode - near-black and charcoal surfaces, subtle steel-blue
accent, rounded controls and cards, no gradients, glass or decorative animation."""
import contextlib
import io

# ---------------------------------------------------------------- colours
BG = "#0B0C0F"              # window background (near-black)
SIDEBAR = "#0F1115"         # navigation sidebar
CARD = "#15181D"            # cards (charcoal)
CARD_BORDER = "#23272F"
FIELD = "#1B1F25"           # inputs inside cards
DIVIDER = "#1F232A"
TEXT = "#E6E9ED"
TEXT_MUTED = "#98A1AC"
TEXT_FAINT = "#6B7380"
ACCENT = "#6E9BC5"          # steel blue
ACCENT_HOVER = "#82ABD2"
ACCENT_PRESSED = "#5B88B2"
SUCCESS = "#5DB487"
WARNING = "#D9A35B"
DANGER = "#D96B6B"
STATE = {"ATTACK": DANGER, "APPROACH": ACCENT, "SEARCH": ACCENT, "WAIT": TEXT_MUTED, "PAUSED": WARNING,
         "STOPPED": TEXT_FAINT}

# ---------------------------------------------------------------- shape, spacing, type
RADIUS = 10                 # cards
RADIUS_CONTROL = 6          # buttons / inputs (QFluentWidgets default look)
SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 16, 24
CONTROL_H = 34
FONT = "Segoe UI"
FONT_BODY, FONT_TITLE, FONT_PAGE = 10, 12, 16    # points
COMPACT_MAX_W = 760         # below this width: compact layout (stacked rows, overlay sidebar)
SIDEBAR_EXPANDED_MIN_W = 1100   # from this width the sidebar may stay open next to the content


def apply(app):
    """Dark theme + steel-blue accent for QFluentWidgets, base style for plain Qt widgets."""
    with contextlib.redirect_stdout(io.StringIO()):          # the library prints an advert on import
        import qfluentwidgets as q
    q.setTheme(q.Theme.DARK)
    q.setThemeColor(ACCENT)
    from PySide6.QtGui import QFont
    f = QFont(FONT, FONT_BODY); app.setFont(f)
    app.setStyleSheet(f"""
        QWidget#modernRoot, QWidget#modernPage {{ background: {BG}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QFrame#card {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS}px; }}
        QLabel {{ color: {TEXT}; background: transparent; }}
        QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
        QLabel[role="faint"] {{ color: {TEXT_FAINT}; }}
        QLabel[role="cardTitle"] {{ font-size: {FONT_TITLE}pt; font-weight: 600; }}
        QLabel[role="pageTitle"] {{ font-size: {FONT_PAGE}pt; font-weight: 600; }}
        QFrame#divider {{ background: {DIVIDER}; border: none; max-height: 1px; min-height: 1px; }}
    """)
    return q


def quiet_import():
    with contextlib.redirect_stdout(io.StringIO()):
        import qfluentwidgets
    return qfluentwidgets
