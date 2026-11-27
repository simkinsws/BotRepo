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

# ---------------------------------------------------------------- compact density (Dashboard redesign 2026-11-27; shared
# by the next screens): flatter cards, icon wells, tighter page rhythm
SURFACE_2 = "#22262E"        # raised inner surface: icon wells, switch rows
ICON_WELL = 34               # rounded square behind a tile / card icon
TILE_MIN_H = 72              # compact status tile
PAGE_PAD, PAGE_GAP = 20, 12  # page margins and the gap between cards

# ---------------------------------------------------------------- layout
FIELD_LABEL_W, FIELD_MAX_W = 170, 360   # form rows: label column, widest control
COMPACT_MAX_W = 760          # below: compact layout (2 tiles per row, icon-only sidebar)
SIDEBAR_W, SIDEBAR_RAIL_W = 200, 60
SIDEBAR_AUTO_EXPAND_W = 980  # the sidebar opens by itself only from this window width


# windows built from plain Qt widgets by the classic code (map chooser, calibration, Monster Wizard, message boxes,
# the classic window itself): themed with the same tokens by type-scoped rules, so QFluentWidgets controls (which
# carry their own style) are never touched.
PLAIN_SCOPES = ("MapChooser", "CalibrationDialog", "MonsterWizard", "QMessageBox", "QInputDialog", "MainWindow",
                "ModernMapChooser", "ModernCalibrationDialog", "ModernMonsterWizard", "MapTitleWizard")


CHECK_PNG = None                 # rendered at start-up from the Lucide 'check' icon (QSS needs an image file)


def _check_image():
    import tempfile
    from pathlib import Path
    from .icons import pixmap
    d = Path(tempfile.gettempdir()) / "msbot_ui"; d.mkdir(exist_ok=True)
    f = d / "check.png"
    pm = pixmap("check", "#0E1013", 14, dpr=2.0, stroke=3.0); pm.setDevicePixelRatio(1.0); pm.save(str(f), "PNG")
    return f.as_posix()


def plain_qss(primary=ACCENT, primary_hover=ACCENT, check=None):
    rules = []
    for S in PLAIN_SCOPES:
        rules.append(f"""
        {S} {{ background: {BG}; color: {TEXT}; }}
        {S} QWidget {{ color: {TEXT}; }}
        {S} QPushButton {{ background: {FIELD}; color: {TEXT}; border: 1px solid {CARD_BORDER};
            border-radius: {RADIUS_CONTROL}px; padding: 6px 14px; min-height: 22px; }}
        {S} QPushButton:hover {{ background: {CARD_HOVER}; border-color: {TEXT_FAINT}; }}
        {S} QPushButton:pressed {{ background: {CARD}; }}
        {S} QPushButton:disabled {{ color: {TEXT_FAINT}; border-color: {CARD_BORDER}; background: {CARD}; }}
        {S} QPushButton:default {{ background: {primary}; color: #0E1013; border: 1px solid {primary}; font-weight: 600; }}
        {S} QPushButton:default:hover {{ background: {primary_hover}; }}
        {S} QPushButton[primary="true"] {{ background: {primary}; color: #0E1013; border: 1px solid {primary};
            font-weight: 600; }}
        {S} QPushButton[primary="true"]:hover {{ background: {primary_hover}; }}
        {S} QPushButton[primary="true"]:disabled {{ background: {FIELD}; color: {TEXT_FAINT}; border-color: {CARD_BORDER}; }}
        {S} QScrollArea {{ background: transparent; border: none; }}
        {S} QScrollArea > QWidget > QWidget {{ background: transparent; }}
        {S} QFrame#card {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS}px; }}
        {S} QFrame#tile {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS_CONTROL}px; }}
        {S} QFrame#tile[selected="true"] {{ border: 2px solid {ACCENT}; background: {ACCENT_SOFT}; }}
        {S} QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
        {S} QLabel[role="caption"] {{ color: {TEXT_MUTED}; font-size: {SIZE_CAPTION}pt; }}
        {S} QLabel[role="title"] {{ font-size: {SIZE_TITLE}pt; font-weight: 600; }}
        {S} QLabel[role="page"] {{ font-size: {SIZE_PAGE}pt; font-weight: 600; }}
        {S} QLabel[role="overline"] {{ color: {TEXT_FAINT}; font-size: {SIZE_CAPTION}pt; font-weight: 600; }}
        {S} QLineEdit, {S} QSpinBox, {S} QDoubleSpinBox, {S} QComboBox, {S} QPlainTextEdit, {S} QTextEdit {{
            background: {FIELD}; color: {TEXT}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS_CONTROL - 2}px;
            padding: 4px 8px; selection-background-color: {ACCENT}; selection-color: #0E1013; }}
        {S} QLineEdit:focus, {S} QSpinBox:focus, {S} QDoubleSpinBox:focus, {S} QComboBox:focus {{ border-color: {ACCENT}; }}
        {S} QComboBox QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {CARD_BORDER};
            selection-background-color: {ACCENT_SOFT}; }}
        {S} QListWidget, {S} QTableWidget, {S} QTreeWidget, {S} QListView, {S} QTableView {{ background: {CARD};
            color: {TEXT}; border: 1px solid {CARD_BORDER}; border-radius: {RADIUS_CONTROL}px; gridline-color: {DIVIDER}; }}
        {S} QListWidget::item:selected, {S} QTableWidget::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
        {S} QHeaderView::section {{ background: {FIELD}; color: {TEXT_MUTED}; border: none; padding: 4px 6px; }}
        {S} QTableCornerButton::section {{ background: {FIELD}; border: none; }}
        {S} QGroupBox {{ border: 1px solid {CARD_BORDER}; border-radius: {RADIUS}px; margin-top: 14px;
            padding: 12px 10px 10px 10px; background: {CARD}; }}
        {S} QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {TEXT_MUTED}; }}
        {S} QCheckBox, {S} QRadioButton {{ color: {TEXT}; spacing: 8px; }}
        {S} QCheckBox::indicator, {S} QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid {TEXT_FAINT};
            background: {FIELD}; border-radius: 4px; }}
        {S} QRadioButton::indicator {{ border-radius: 8px; }}
        {S} QCheckBox::indicator:checked, {S} QRadioButton::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
        {S} QCheckBox::indicator:checked {{ image: url({check or ''}); }}
        {S} QTabWidget::pane {{ border: 1px solid {CARD_BORDER}; border-radius: {RADIUS_CONTROL}px; top: -1px; }}
        {S} QTabBar::tab {{ background: {FIELD}; color: {TEXT_MUTED}; padding: 6px 14px; border: none;
            border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }}
        {S} QTabBar::tab:selected {{ background: {CARD}; color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
        {S} QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
        {S} QScrollBar::handle:vertical {{ background: {FIELD}; border-radius: 4px; min-height: 30px; }}
        {S} QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
        {S} QScrollBar::handle:horizontal {{ background: {FIELD}; border-radius: 4px; min-width: 30px; }}
        {S} QScrollBar::add-line, {S} QScrollBar::sub-line {{ width: 0; height: 0; }}
        {S} QScrollBar::add-page, {S} QScrollBar::sub-page {{ background: none; }}
        {S} QProgressBar {{ background: {FIELD}; border: none; border-radius: 4px; color: {TEXT}; text-align: center; }}
        {S} QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
        {S} QSplitter::handle {{ background: {DIVIDER}; }}""")
    # classic status table: rows keep their light green / red backgrounds -> dark text on them
    rules.append(f"MainWindow QTableWidget::item {{ color: #15181D; }}")
    return chr(10).join(rules)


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
    """ + plain_qss(q.ThemeColor.PRIMARY.color().name(), q.ThemeColor.LIGHT_1.color().name(), _check_image()))
    return q
