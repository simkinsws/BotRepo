"""Moved to msbot.ui.shell.status_view (V1 React UI, 2026-12-07): the status model is shared by the developer window
and the React shell, and the customer interface must not import msbot.ui.modern (QFluentWidgets). This name stays an
alias of that same module (one module object: a patch through either name affects both)."""
import sys

from ..shell import status_view as _status_view

sys.modules[__name__] = _status_view
