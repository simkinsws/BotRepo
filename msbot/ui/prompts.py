"""Prompts: the ONE way the application asks or tells the user something (V1 React UI, 2026-12-07).

No Qt import here. A PRESENTER shows a prompt and returns the answer:
- the React presenter (msbot/ui/shell/presenter.py) while the React shell runs: the prompt goes to the page (channel
  "prompt"), Python waits in a nested Qt event loop for the page's `prompt.answer` command;
- otherwise the Qt presenter (msbot/ui/qt_requests.py, the DEFAULT): today's QMessageBox / QInputDialog dialogs, for
  the developer windows and the tests.
register(presenter) makes a presenter the active one (the shell, at start); unregister(presenter) restores the default.

Kinds: info / warning / error (a message with OK), confirm (Yes / No), choice (custom buttons, e.g. Save / Discard /
Cancel) and text (one line of text).

FAIL CLOSED: a question has its "no" result unless the user gave an explicit, valid answer in time:
- confirm() is True ONLY for an explicit "yes";
- choice() returns the chosen key, else None;
- text_input() returns the text, else None.
"Else" is: cancelled / dismissed, timed out, the shell closed, another prompt is open ("busy"), the page did not take
the prompt ("undelivered"), or any error (logged). Messages never raise.

The confirmation broker of the farm start (msbot.confirmations.RequestBroker) answers through broker_answerer(): the
active presenter, with the broker's own fail-closed rules unchanged.

Before any window can exist (another bot already runs, the user-data backup failed) native_message() shows a native
Windows message box."""
import itertools
import logging
import os
import sys
from dataclasses import dataclass, field

from ..branding import PRODUCT_NAME

log = logging.getLogger("msbot.ui.prompts")

TITLE = PRODUCT_NAME                                       # display only (msbot.branding)
KINDS = ("info", "warning", "error", "confirm", "choice", "text")
MESSAGES = ("info", "warning", "error")
ROLES = ("primary", "secondary", "destructive", "cancel")
LEVELS = ("info", "success", "warning", "error")          # notify(): a non-blocking notice (React toast)
DECISION_TIMEOUT_S = 60.0                                  # confirm / choice: as msbot.confirmations.CONFIRM_TIMEOUT_S
TEXT_MAX = 200                                             # the bridge's limit for an answer's text
_ids = itertools.count(1)


@dataclass(frozen=True)
class Button:
    key: str
    label: str
    role: str = "secondary"                                # primary | secondary | destructive | cancel


OK_BUTTON = (Button("ok", "OK", "primary"),)
YES_NO = (Button("yes", "Yes", "primary"), Button("no", "No", "cancel"))
OK_CANCEL = (Button("ok", "OK", "primary"), Button("cancel", "Cancel", "cancel"))


@dataclass
class Prompt:
    kind: str
    title: str
    text: str
    buttons: tuple = ()
    default_key: str = None
    input: dict = None                                     # text kind: {"label", "value", "max_len"}
    timeout_s: float = None                                # None: no time limit (the shell closing still ends it)
    parent: object = field(default=None, repr=False)       # the Qt presenter's dialog parent; never sent to the page
    id: int = field(default_factory=lambda: next(_ids))

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown prompt kind {self.kind!r}")
        keys = [b.key for b in self.buttons]
        if not keys or len(set(keys)) != len(keys) or not all(isinstance(k, str) and k for k in keys):
            raise ValueError("a prompt needs buttons with distinct, non-empty keys")
        if any(b.role not in ROLES for b in self.buttons):
            raise ValueError("unknown button role")
        if self.default_key is not None and self.default_key not in keys:
            raise ValueError("the default key is not a button")
        if (self.kind == "text") != (self.input is not None):
            raise ValueError("an input belongs to (and only to) a text prompt")

    @property
    def keys(self):
        return [b.key for b in self.buttons]

    def cancel_key(self):
        return next((b.key for b in self.buttons if b.role == "cancel"), None)

    def payload(self):
        """The "prompt" channel's payload (bridge contract v1). JSON-safe; the parent is never sent."""
        return {"id": self.id, "kind": self.kind, "title": str(self.title), "text": str(self.text),
                "buttons": [{"key": b.key, "label": b.label, "role": b.role} for b in self.buttons],
                "default_key": self.default_key, "input": dict(self.input) if self.input is not None else None,
                "timeout_s": self.timeout_s}


@dataclass(frozen=True)
class Answer:
    state: str                     # answered | cancelled | timeout | closed | busy | undelivered | error
    key: str = None
    text: str = None


# ------------------------------------------------------------------------------------------ the active presenter
_active = None
_qt_default = None


def register(presenter):
    """Make `presenter` the active one (the React shell at its start)."""
    global _active
    _active = presenter
    log.info("prompts: %s is the active presenter", type(presenter).__name__)


def unregister(presenter):
    """The shell closed: back to the default (Qt) presenter - only if `presenter` is still the active one."""
    global _active
    if _active is presenter:
        _active = None


def active():
    """The registered presenter, else the Qt presenter (today's dialogs)."""
    global _qt_default
    if _active is not None:
        return _active
    if _qt_default is None:
        from .qt_requests import QtPresenter
        _qt_default = QtPresenter()
    return _qt_default


def present(prompt, contain=True):
    """Show one prompt with the active presenter. contain: any error -> Answer("error") (logged)."""
    try:
        a = active().present(prompt)
        if not isinstance(a, Answer):
            raise TypeError(f"presenter returned {type(a).__name__}")
        return a
    except Exception:
        if not contain:
            raise
        log.exception("prompt %s %r could not be shown - treated as no answer", prompt.id, prompt.title)
        return Answer("error")


# ------------------------------------------------------------------------------------------ the API
def _message(kind, title, text, parent):
    present(Prompt(kind, title, text, OK_BUTTON, "ok", parent=parent))


def info(title, text, parent=None):
    _message("info", title, text, parent)


def warning(title, text, parent=None):
    _message("warning", title, text, parent)


def error(title, text, parent=None):
    _message("error", title, text, parent)


def ask(title, text, parent=None, timeout_s=DECISION_TIMEOUT_S, contain=True):
    """True (an explicit yes), False (an explicit no) or None (anything else). Default key: "no" (fail closed)."""
    a = present(Prompt("confirm", title, text, YES_NO, "no", timeout_s=timeout_s, parent=parent), contain)
    if a.state != "answered":
        return None
    return True if a.key == "yes" else False if a.key == "no" else None


def confirm(title, text, parent=None, timeout_s=DECISION_TIMEOUT_S):
    """True ONLY for an explicit, timely yes."""
    return ask(title, text, parent, timeout_s) is True


def choice(title, text, buttons, default_key=None, parent=None, timeout_s=DECISION_TIMEOUT_S):
    """The key of the button the user chose, or None (dismissed, timed out, closed, busy, error)."""
    a = present(Prompt("choice", title, text, tuple(buttons), default_key, timeout_s=timeout_s, parent=parent))
    return a.key if a.state == "answered" else None


def text_input(title, label, value="", parent=None, text="", max_len=TEXT_MAX, timeout_s=None):
    """The text the user entered with OK (at most max_len characters), or None."""
    max_len = max(1, min(int(max_len), TEXT_MAX))
    a = present(Prompt("text", title, text, OK_CANCEL, "ok", {"label": label, "value": value, "max_len": max_len},
                       timeout_s=timeout_s, parent=parent))
    if a.state != "answered" or a.key != "ok" or not isinstance(a.text, str) or len(a.text) > max_len:
        return None
    return a.text


def notify(level, title, text):
    """A non-blocking notice (React: a toast). Never raises."""
    if level not in LEVELS:
        level = "info"
    try:
        p = active()
        if hasattr(p, "notify"):
            p.notify(level, title, text)
        else:
            log.info("notice (%s) %s: %s", level, title, text)
    except Exception:
        log.exception("notice could not be shown: %s", text)


# ------------------------------------------------------------------------------------------ the farm start's broker
def answer_request(req, parent=None, presenter=None):
    """A msbot.confirmations.Request through a presenter: confirm -> True / False / None; warn -> None.
    Errors propagate: the broker logs them and fails closed ("error")."""
    p = presenter or active()
    if hasattr(p, "answer_request"):                       # the Qt presenter: exactly the phase-4 dialogs
        return p.answer_request(req, parent)
    if req.kind == "confirm":
        return ask(req.title, req.text, parent, timeout_s=req.timeout_s, contain=False)
    present(Prompt("warning", req.title, req.text, OK_BUTTON, "ok", parent=parent), contain=False)
    return None


def broker_answerer(parent):
    """RequestBroker's answerer: the presenter active WHEN the request is asked (React in the shell, else Qt)."""
    return lambda req: answer_request(req, parent)


# ------------------------------------------------------------------------------------------ before any window
MB = {"error": 0x10, "warning": 0x30, "info": 0x40}        # MB_ICONERROR / MB_ICONWARNING / MB_ICONINFORMATION
MB_SETFOREGROUND, MB_TOPMOST = 0x10000, 0x40000


def native_message(title, text, kind="error"):
    """A native Windows message box (blocking, OK only) for errors before any window can exist. Logged as well.
    Not shown off Windows or on Qt's offscreen platform (no interactive desktop: it would wait unseen).
    Returns True when the box was shown."""
    (log.error if kind == "error" else log.warning if kind == "warning" else log.info)("%s: %s", title, text)
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
        u.MessageBoxW.restype = ctypes.c_int
        u.MessageBoxW(None, str(text), str(title), MB.get(kind, MB["error"]) | MB_SETFOREGROUND | MB_TOPMOST)
        return True
    except Exception:
        log.exception("native message box failed")
        return False
