"""React presenter for msbot.ui.prompts: the page shows the prompt, Python waits for the page's answer.

present(prompt):
1. sends the prompt on the "prompt" channel, and only counts it as shown when the page's window.__msbotPush took it
   (else "undelivered");
2. waits in a nested Qt event loop - as a modal Qt dialog did: timers, the UI-side safety checks and the bridge keep
   running - until ONE of: the page answers this prompt id (CommandBridge `prompt.answer` -> answer()), the prompt's
   timeout_s passes ("timeout"), the shell closes ("closed");
3. sends "prompt_closed" {id, state} and returns the Answer.

Fail closed: only the ONE pending prompt id can be answered, only with one of its own button keys (a text prompt's OK
also needs its text, at most input.max_len characters); a stale or unknown id or key is refused and changes nothing.
One prompt at a time: while one is open, another QUESTION is not asked ("busy": its caller gets the no answer), and
another MESSAGE is shown as a "notify" notice instead. Main thread only (any other thread: "error").
No Qt at import time; QEventLoop / QTimer are imported on first use."""
import logging
import threading

from ..prompts import MESSAGES, Answer

log = logging.getLogger("msbot.ui.prompts")
LEVEL = {"info": "info", "warning": "warning", "error": "error"}


class ReactPresenter:
    def __init__(self, push, deliver, ready=lambda: True):
        """push(channel, payload): one fire-and-forget message to the page.
        deliver(channel, payload, done): the same, then done(True) only if the page's window.__msbotPush took it.
        ready(): the page is loaded."""
        self.push, self.deliver, self.ready = push, deliver, ready
        self.pending = None                    # the one open Prompt
        self.closed = False
        self._thread = threading.get_ident()
        self._loop = self._result = None
        self.history = []                      # (id, kind, title, state) - the latest 50, for diagnostics and tests

    # ---------------------------------------------------------------- msbot.ui.prompts presenter API
    def present(self, prompt):
        if threading.get_ident() != self._thread:
            log.error("prompt %s %r asked from another thread - not shown", prompt.id, prompt.title)
            return self._done(prompt, Answer("error"), sent=False)
        if self.closed:
            return self._done(prompt, Answer("closed"), sent=False)
        if self.pending is not None:
            if prompt.kind in MESSAGES:                         # never lost: a notice instead of a second modal
                self.notify(LEVEL[prompt.kind], prompt.title, prompt.text)
            log.warning("prompt %s %r while prompt %s is open: not asked", prompt.id, prompt.title, self.pending.id)
            return self._done(prompt, Answer("busy"), sent=False)
        if not self.ready():
            log.warning("prompt %s %r: the page is not loaded - not shown", prompt.id, prompt.title)
            return self._done(prompt, Answer("undelivered"), sent=False)
        from PySide6.QtCore import QEventLoop, QTimer
        self.pending, self._result, self._loop = prompt, None, QEventLoop()
        timer = None
        try:
            if prompt.timeout_s:
                timer = QTimer(); timer.setSingleShot(True)
                timer.timeout.connect(lambda pid=prompt.id: self._finish(pid, Answer("timeout")))
                timer.start(max(1, int(prompt.timeout_s * 1000)))
            self.deliver("prompt", prompt.payload(),
                         lambda ok, pid=prompt.id: None if ok is True else self._finish(pid, Answer("undelivered")))
            if self._result is None:
                self._loop.exec()
        except Exception:
            log.exception("prompt %s failed - treated as no answer", prompt.id)
            if self._result is None:
                self._result = Answer("error")
        finally:
            if timer is not None:
                timer.stop()
            answer = self._result or Answer("error")
            self.pending = self._loop = self._result = None
        return self._done(prompt, answer, sent=True)

    def notify(self, level, title, text):
        try:
            self.push("notify", {"level": level, "title": str(title), "text": str(text)})
        except Exception:
            log.exception("notice could not be sent: %s", text)

    # ---------------------------------------------------------------- the page's answer (CommandBridge)
    def answer(self, pid, key, text=None):
        """The page answered prompt `pid` with button `key` (None: dismissed). None = accepted; else the reason it was
        refused (nothing changes)."""
        p = self.pending
        if p is None or self._result is not None or pid != p.id:
            return "no open question with this id"
        if key is None:
            self._finish(pid, Answer("cancelled"))
            return None
        if key not in p.keys:
            return "not an answer to this question"
        if p.kind == "text" and key != p.cancel_key():
            if not isinstance(text, str) or len(text) > p.input["max_len"]:
                return f"expected the text (at most {p.input['max_len']} characters)"
            self._finish(pid, Answer("answered", key, text))
            return None
        if text is not None and p.kind != "text":
            return "this question takes no text"
        self._finish(pid, Answer("answered", key))
        return None

    def close(self):
        """The shell closes: the open prompt ends as "closed"; later prompts are not shown."""
        self.closed = True
        if self.pending is not None:
            self._finish(self.pending.id, Answer("closed"))

    # ---------------------------------------------------------------- internal
    def _finish(self, pid, answer):
        if self.pending is None or self.pending.id != pid or self._result is not None:
            return False                                         # stale (an earlier prompt) or already decided
        self._result = answer
        if self._loop is not None:
            self._loop.quit()
        return True

    def _done(self, prompt, answer, sent):
        if sent:
            try:
                self.push("prompt_closed", {"id": prompt.id, "state": answer.state})
            except Exception:
                log.exception("prompt_closed could not be sent")
        self.history.append((prompt.id, prompt.kind, prompt.title, answer.state)); del self.history[:-50]
        log.info("prompt %s %r (%s): %s%s", prompt.id, prompt.title, prompt.kind, answer.state,
                 f" -> {answer.key}" if answer.key is not None else "")
        return answer
