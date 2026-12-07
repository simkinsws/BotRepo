"""UI-independent CONFIRMATION REQUESTS (UI architecture phase 4, user-approved 2026-11-28).

The controller asks for a decision (confirm) or tells the user something (warn) through a RequestBroker instead of
opening Qt dialogs itself. An "answerer" presents the request. FarmPanel's answerer is msbot.ui.prompts.broker_answerer
(V1 React UI, 2026-12-07): the presenter active when the request is asked -
- in the React shell (the customer interface): a modal prompt in the page (msbot/ui/shell/presenter.py); Python waits
  in a nested event loop for the page's `prompt.answer`; a closed shell, a page that did not take the prompt, another
  open prompt, a stale or unknown answer id or key all end WITHOUT a yes;
- otherwise (developer windows, tests): the Qt adapter (msbot/ui/qt_requests.py), the same QMessageBox dialogs as
  before.

FAIL CLOSED: confirm() is True ONLY for an explicit, timely "yes". It is False in every other case:
- "no" or "cancelled" (the dialog was closed);
- "unanswered" (there is no answerer);
- "error" (the answerer raised);
- "expired" (answered after timeout_s; a late yes no longer matches the situation it was asked for).
An expired request is followed by a warning that nothing was started.

No Qt, no gameplay logic, no safety decision here: the gates in FarmPanel.start_farm are unchanged and only ask this
broker for the confirmation and the warnings. The page only ANSWERS a question Python asked (its yes is one button of
that prompt); it cannot start anything by itself, and every rule above applies to its answer unchanged."""
import itertools
import logging
import time
from collections import deque
from dataclasses import dataclass, field

log = logging.getLogger("msbot.confirmations")
CONFIRM_TIMEOUT_S = 60.0
_ids = itertools.count(1)


@dataclass
class Request:
    kind: str                     # "confirm" | "warn"
    title: str
    text: str
    timeout_s: float = None
    id: int = field(default_factory=lambda: next(_ids))
    created: float = 0.0
    state: str = "pending"        # pending | yes | no | cancelled | unanswered | error | expired | shown


class RequestBroker:
    def __init__(self, answerer=None, clock=time.monotonic, confirm_timeout_s=CONFIRM_TIMEOUT_S, keep=50):
        """answerer(Request) -> True (yes) / False (no) / None (cancelled) for confirm; ignored for warn."""
        self.answerer, self.clock, self.confirm_timeout_s = answerer, clock, confirm_timeout_s
        self.history = deque(maxlen=keep)

    def confirm(self, title, text):
        r = Request("confirm", title, text, self.confirm_timeout_s, created=self.clock())
        self.history.append(r)
        if self.answerer is None:
            r.state = "unanswered"
        else:
            try:
                ans = self.answerer(r)
            except Exception:
                log.exception("confirmation request %s failed - treated as NO", r.id); ans = None; r.state = "error"
            if r.state != "error":
                late = r.timeout_s is not None and self.clock() - r.created > r.timeout_s
                r.state = ("expired" if late and ans is True else "yes" if ans is True
                           else "no" if ans is False else "cancelled")
        log.info("confirmation %s %r: %s", r.id, r.title, r.state)
        if r.state == "expired":
            self.warn(f"The confirmation '{r.title}' expired (no answer within {r.timeout_s:.0f} s). Nothing was "
                      "started - press Start again.")
        return r.state == "yes"

    def warn(self, text, title="Farming"):
        r = Request("warn", title, text, created=self.clock()); self.history.append(r)
        if self.answerer is None:
            r.state = "unanswered"; log.warning("warning (no UI to show it): %s", text); return
        try:
            self.answerer(r); r.state = "shown"
        except Exception:
            r.state = "error"; log.exception("warning %s could not be shown: %s", r.id, text)
