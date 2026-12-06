"""User decisions that a DISTRIBUTABLE build depends on (F-08, the map data). Only the user records them (by a
reviewed commit); no environment variable, build option or agent sets them.

F-08, the UI library licence (OPEN, the user's decision; APP_SAFETY_PRIVACY_REPORT.md section 5):
  PySide6-Fluent-Widgets (import name qfluentwidgets), the modern interface's control library, declares GPLv3; its
  author sells a commercial licence for commercial use. An installer that contains it distributes it. Options listed in
  that report: buy the commercial licence, replace its controls with plain Qt controls, or ship an interface that does
  not use it. None is chosen here and the library is not removed.

  F08_UI_LIBRARY_DECISION = None means UNRECORDED: release_build/build.py refuses to produce a DISTRIBUTABLE installer
  and labels every installer it makes NOT-FOR-DISTRIBUTION. To record the decision, the user sets a short text naming
  the option chosen and its reference (for example the licence purchase or the replacement change), e.g.
      F08_UI_LIBRARY_DECISION = "<option chosen>, <date>, <reference>"

MAP DATA, the right to distribute the map geometry and its WZ enrichment (OPEN, the user's decision; map coverage,
2026-12-06, MAP_COVERAGE_IMPORT_REPORT.md section 8):
  The geometry catalog (bundle_manifest entry "geometry_catalog") ships the map files of a third-party conversion
  (MONSTER_INDEX_TEST/Maps: origin, version and licence UNKNOWN; the 9 development maps and, since the map coverage
  import, 290 more under source/imported/) and the GENERATED enrichment sidecars (enrichment/*.json), which are derived
  from the game's WZ data (foothold ids, links and flags, ladder flags, fieldLimit). Options: establish the rights and
  ship them, or exclude them from a distributable bundle. None is chosen here and nothing is removed.

  MAP_DATA_DISTRIBUTION_DECISION = None means UNRECORDED: release_build/build.py refuses a DISTRIBUTABLE installer,
  exactly as for F-08; internal NOT-FOR-DISTRIBUTION builds are still made (and say why). To record it, the user
  sets a short text naming the option chosen and its reference, e.g.
      MAP_DATA_DISTRIBUTION_DECISION = "<option chosen>, <date>, <reference>"
"""

F08_UI_LIBRARY_DECISION = None
MAP_DATA_DISTRIBUTION_DECISION = None


def _recorded(v):
    return isinstance(v, str) and bool(v.strip())


def f08_recorded(value=None):
    """True once the user recorded the F-08 decision (a non-empty text)."""
    return _recorded(F08_UI_LIBRARY_DECISION if value is None else value)


def map_data_recorded(value=None):
    """True once the user recorded the map data distribution decision (a non-empty text)."""
    return _recorded(MAP_DATA_DISTRIBUTION_DECISION if value is None else value)
