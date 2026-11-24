"""Alerts for the user when the bot needs a human (Lie Detector): a loud PC alarm and an optional push message to the
phone through ntfy (https://ntfy.sh - free app for Android/iPhone, no account).

Privacy: only a short fixed text is sent ("Lie Detector on screen - bot stopped"), to the channel name the user typed
in the bot window. Nothing is sent until a channel name is set. Anyone who knows the channel name can read it, so the
bot suggests a long random one."""
import logging
import re
import secrets
import threading
import urllib.error
import urllib.request

log = logging.getLogger("msbot.notify")

NTFY_SERVER = "https://ntfy.sh"
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{12,64}$")


def suggest_topic():
    """A channel name nobody can guess."""
    return "msbot-" + secrets.token_urlsafe(12).replace("_", "").replace("-", "")[:16]


def valid_topic(topic):
    return bool(topic) and bool(TOPIC_RE.match(topic))


def push(topic, title, message, priority="urgent", server=NTFY_SERVER, opener=None, wait=False):
    """Send a push message (background thread). Returns the thread (or the result when wait=True: (ok, detail))."""
    if not valid_topic(topic):
        return (False, "no valid channel name set") if wait else None
    req = urllib.request.Request(f"{server}/{topic}", data=message.encode("utf-8"), method="POST",
                                 headers={"Title": title, "Priority": priority, "Tags": "rotating_light"})
    result = {}

    def send():
        try:
            with (opener or urllib.request.urlopen)(req, timeout=8) as r:
                result["v"] = (200 <= r.status < 300, f"HTTP {r.status}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            result["v"] = (False, f"{type(e).__name__}: {e}")
        ok, detail = result["v"]
        (log.info if ok else log.warning)("phone push %s: %s", "sent" if ok else "FAILED", detail)

    th = threading.Thread(target=send, daemon=True, name="ntfy-push")
    th.start()
    if wait:
        th.join(10)
        return result.get("v", (False, "timeout"))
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
