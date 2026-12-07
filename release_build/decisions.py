"""User decisions that a DISTRIBUTABLE build depends on. Only the user records them (by a reviewed commit); no
environment variable, build option or agent sets them. Licensing background: V1_LICENSING_STATUS.md (2026-12-07,
section 7; not legal advice).

Each decision is a module constant. None means UNRECORDED: a DISTRIBUTABLE build is refused (release_build/build.py
for F-08 and the map data; for every gate, release_build/licenses.distributable_problems(), which build.py's
--distributable path runs before PyInstaller) and internal builds are labelled NOT-FOR-DISTRIBUTION. To record one, the
user sets a short text naming the option chosen, the date and its reference, e.g.
    LGPL_SOURCE_DECISION = "<option chosen>, <date>, <reference>"
Development and internal builds do not depend on any of them.

F-08, QFluentWidgets in the customer build (OPEN; APP_SAFETY_PRIVACY_REPORT.md section 5, V1_LICENSING_STATUS.md
section 4):
  PySide6-Fluent-Widgets (import name qfluentwidgets) declares GPLv3; its author sells a commercial licence. The V1
  interface is React (user, F-08), so the library is to be REMOVED from the customer build. The user records F-08 once
  the removal is verified: no shipped module imports it and the build's bans pass (release_build/licenses.py
  FORBIDDEN_*, release_build/bundle_manifest.py). The bans stay in force after the record; lifting them (for example
  after buying the commercial licence) needs a reviewed commit there.

MAP DATA, the right to distribute the map geometry and its WZ enrichment (OPEN; map coverage, 2026-12-06,
MAP_COVERAGE_IMPORT_REPORT.md section 8):
  The geometry catalog (bundle_manifest entry "geometry_catalog") ships the map files of a third-party conversion
  (MONSTER_INDEX_TEST/Maps: origin, version and licence UNKNOWN; the 9 development maps and, since the map coverage
  import, 290 more under source/imported/) and the GENERATED enrichment sidecars (enrichment/*.json), which are derived
  from the game's WZ data (foothold ids, links and flags, ladder flags, fieldLimit). Options: establish the rights and
  ship them, or exclude them from a distributable bundle. Nothing is removed here.

LGPL SOURCE, how the Corresponding Source of the LGPL parts is provided (OPEN; V1_LICENSING_STATUS.md section 3):
  Qt 6.12.0, Qt for Python (PySide6, shiboken6) 6.12.0 and Qt WebEngine 6.12.0 (Chromium 140, FFmpeg inside) ship as
  LGPL binaries. Options: a copy of the exact source next to the installer download (the analysis' recommendation), a
  written offer valid for at least three years naming who answers, or a Qt commercial licence (Chromium's notices are
  needed either way). The customer-facing text is release_build/notices/SOURCE_OFFER.txt, a DRAFT until written; the
  licence check refuses a draft as well.

END-USER TERMS, the licence the installer shows and the customer accepts (OPEN; V1_LICENSING_STATUS.md sections 0
and 3):
  Wording, governing law and a lawyer's review are the user's. The terms must protect the Microsoft Distributable Code
  (the Visual C++ runtime) at least as much as Microsoft's own terms, and must not restrict modifying the LGPL parts or
  reverse engineering for debugging such modifications. The text is release_build/notices/END_USER_TERMS.txt, a DRAFT
  until written; the licence check and installer.iss refuse a draft.

GAME ASSETS, the right to distribute game-derived images (OPEN; V1_LICENSING_STATUS.md section 2, row O):
  The map packs (maps/: title, preview, photos and templates), the monster library (library/), the lab minimap titles
  (lab_titles/), the R-B8 monster sprites (rb8_catalog/), the Lie Detector header and the status-bar statistics
  labels and glyphs (msbot/assets), and the minimap pictures in the React interface. They are the game publisher's
  material, under no open-source licence. Options: establish the rights, or exclude them. The map data decision above
  stays separate and unchanged.
"""

F08_UI_LIBRARY_DECISION = None
MAP_DATA_DISTRIBUTION_DECISION = None
LGPL_SOURCE_DECISION = None
END_USER_TERMS_DECISION = None
GAME_ASSET_DISTRIBUTION_DECISION = None

# (constant, what it decides): every gate refuses a distributable build until the user records it.
GATES = (
    ("F08_UI_LIBRARY_DECISION", "F-08, QFluentWidgets removed from the customer build (verified)"),
    ("MAP_DATA_DISTRIBUTION_DECISION", "the right to distribute the map geometry and its WZ enrichment"),
    ("LGPL_SOURCE_DECISION", "how the source of the LGPL parts (Qt, Qt for Python, Qt WebEngine) is provided"),
    ("END_USER_TERMS_DECISION", "the end-user terms the installer shows"),
    ("GAME_ASSET_DISTRIBUTION_DECISION", "the right to distribute the game-derived images (map packs, monster library, "
                                         "lab titles, R-B8 sprites, statistics glyphs, minimap pictures)"),
)


def _recorded(v):
    return isinstance(v, str) and bool(v.strip())


def recorded(name, value=None):
    """True once the user recorded the decision `name` (one of GATES; a non-empty text)."""
    if name not in dict(GATES):
        raise KeyError(f"no such decision gate: {name}")
    return _recorded(globals()[name] if value is None else value)


def open_gates():
    """[(constant, what it decides)] of every decision still unrecorded ([] = all recorded)."""
    return [(name, what) for name, what in GATES if not recorded(name)]


def f08_recorded(value=None):
    """True once the user recorded the F-08 decision (a non-empty text)."""
    return recorded("F08_UI_LIBRARY_DECISION", value)


def map_data_recorded(value=None):
    """True once the user recorded the map data distribution decision (a non-empty text)."""
    return recorded("MAP_DATA_DISTRIBUTION_DECISION", value)
