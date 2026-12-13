"""Alerts for the user when the bot needs a human (Lie Detector): a loud PC alarm and an optional push message to the
phone through ntfy (https://ntfy.sh - free app for Android/iPhone, no account).

Privacy: only a short fixed text is sent ("Lie Detector on screen - bot stopped"), to the channel name the user typed
in the bot window. Nothing is sent until a channel name is set. Anyone who knows the channel name can read it, so the
bot suggests a long random one.

v0.1.7: a failed push is described in words a user understands (failure_text: no internet connection, timed out after
8 s, ntfy.sh answered HTTP 429, ...), and push() can report its result to on_done(ok, detail) on its own thread (the
Alerts page's delivery status, msbot.run_notices.Delivery). "Sent" means ntfy.sh accepted the message (HTTP 2xx); it
never proves that the phone showed it."""
import logging
import re
import secrets
import socket
import ssl
import threading
import urllib.error
import urllib.request

log = logging.getLogger("msbot.notify")

NTFY_SERVER = "https://ntfy.sh"
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{12,64}$")
TIMEOUT_S = 8                   # the HTTP timeout of one push (seconds)
WAIT_S = 10                     # push(wait=True): how long the caller waits for the result


def failure_text(e):
    """A failed push's reason in plain words (the delivery status, the test result, the log). Never raises."""
    try:
        if isinstance(e, urllib.error.HTTPError):
            if e.code == 429:
                return "ntfy.sh answered HTTP 429 (too many messages - try again later)"
            return f"ntfy.sh answered HTTP {e.code}" + (f" ({e.reason})" if getattr(e, "reason", None) else "")
        reason = e.reason if isinstance(e, urllib.error.URLError) else e
        if isinstance(reason, TimeoutError):                         # socket.timeout is TimeoutError
            return f"timed out after {TIMEOUT_S} s (no answer from ntfy.sh)"
        if isinstance(reason, socket.gaierror):
            return "no internet connection (ntfy.sh could not be found)"
        if isinstance(reason, ssl.SSLError):
            return "the secure connection to ntfy.sh failed"
        if isinstance(reason, ConnectionRefusedError):
            return "ntfy.sh refused the connection"
        if isinstance(reason, (ConnectionResetError, ConnectionAbortedError)):
            return "the connection to ntfy.sh was interrupted"
        if isinstance(reason, OSError):
            return f"no connection to ntfy.sh ({type(reason).__name__})"
        return f"{type(e).__name__}: {e}"
    except Exception:                                                # pragma: no cover - a reason is never lost
        return type(e).__name__


def suggest_topic():
    """A channel name nobody can guess."""
    return "msbot-" + secrets.token_urlsafe(12).replace("_", "").replace("-", "")[:16]


def valid_topic(topic):
    return bool(topic) and bool(TOPIC_RE.match(topic))


def push(topic, title, message, priority="urgent", server=NTFY_SERVER, opener=None, wait=False, tags="rotating_light",
         on_done=None):
    """Send a push message (background thread). Returns the thread (or the result when wait=True: (ok, detail)).
    on_done(ok, detail): called once on the push's own thread with the result (detail: "HTTP 200" when sent, else
    failure_text); an exception in it is logged, never raised. Never blocks the caller (wait=False)."""
    if not valid_topic(topic):
        return (False, "no valid channel name set") if wait else None
    req = urllib.request.Request(f"{server}/{topic}", data=message.encode("utf-8"), method="POST",
                                 headers={"Title": title, "Priority": priority, "Tags": tags})
    result = {}

    def send():
        try:
            with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT_S) as r:
                ok = 200 <= r.status < 300
                result["v"] = (ok, f"HTTP {r.status}" if ok else f"ntfy.sh answered HTTP {r.status}")
        except Exception as e:                       # network trouble (and anything else) never leaves this thread
            result["v"] = (False, failure_text(e))
        ok, detail = result["v"]
        (log.info if ok else log.warning)("phone push %s: %s", "sent" if ok else "FAILED", detail)
        if on_done is not None:
            try:
                on_done(ok, detail)
            except Exception:
                log.exception("phone push result not recorded")

    th = threading.Thread(target=send, daemon=True, name="ntfy-push")
    th.start()
    if wait:
        th.join(WAIT_S)
        return result.get("v", (False, f"no answer within {WAIT_S} s"))
    return th


def alarm(seconds=6.0, beep=None):
    """Loud repeating beep on the PC (background thread)."""
    def run():
        try:
            import winsound
            b = beep or (lambda: winsound.Beep(1400, 350))
        except ImportError:                                  # not Windows (tests)
            b = beep or (lambda: None)
        n = max(1, int(seconds / 0.5))
        for _ in range(n):
            try:
                b()
            except RuntimeError:
                pass
    th = threading.Thread(target=run, daemon=True, name="alarm")
    th.start()
    return th
