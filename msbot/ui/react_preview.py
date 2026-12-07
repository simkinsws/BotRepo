"""Compatibility names only (V1 React UI, 2026-12-07). The read-only React preview and its "React primary" mode are
REPLACED by the React shell (msbot/ui/shell/host.py), the customer window: there is ONE React host. Nothing here opens
a window; the names below point at the shell host and the status service."""
from .shell.host import ENV, JS_HEAP_MB, build_dir, prepare, to_js  # noqa: F401
from .status_service import log_tail, parse_log  # noqa: F401
