"""User decisions that a DISTRIBUTABLE build depends on. Only the user records them (by a reviewed commit); no
environment variable, build option or agent sets them.

F-08, the UI library licence (OPEN, the user's decision; APP_SAFETY_PRIVACY_REPORT.md section 5):
  PySide6-Fluent-Widgets (import name qfluentwidgets), the modern interface's control library, declares GPLv3; its
  author sells a commercial licence for commercial use. An installer that contains it distributes it. Options listed in
  that report: buy the commercial licence, replace its controls with plain Qt controls, or ship an interface that does
  not use it. None is chosen here and the library is not removed.

  F08_UI_LIBRARY_DECISION = None means UNRECORDED: release_build/build.py refuses to produce a DISTRIBUTABLE installer
  and labels every installer it makes NOT-FOR-DISTRIBUTION. To record the decision, the user sets a short text naming
  the option chosen and its reference (for example the licence purchase or the replacement change), e.g.
      F08_UI_LIBRARY_DECISION = "<option chosen>, <date>, <reference>"
"""

F08_UI_LIBRARY_DECISION = None


def f08_recorded(value=None):
    """True once the user recorded the F-08 decision (a non-empty text)."""
    v = F08_UI_LIBRARY_DECISION if value is None else value
    return isinstance(v, str) and bool(v.strip())
