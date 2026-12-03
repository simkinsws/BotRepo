"""Phone notifications for the agent lab workflow - SEND ONLY - through the user's EXISTING ntfy channel (msbot.notify).

Kinds (user, 2026-12-01):
  approval   your approval or intervention is required - sent BEFORE the request (a permission prompt in Claude Code,
             a lab grant)
  test       only when the user asks for a test message
  milestone  a milestone is completed and its report is ready
  blocker    a blocker or a safety stop requires attention (lab_batch sends this itself on an abnormal batch end)
Privacy: the channel name is read from the bot's own config (data_lab, data_maps, data: the first valid 'ntfy_topic')
and is never printed, logged or passed on the command line. Messages are short plain text without personal data or
paths. Send only: nothing here subscribes to the channel or acts on anything received - no remote commands.
Anti-spam: the same kind + text is not sent again within REPEAT_S; at most MAX_PER_HOUR messages per hour in total
(the rest are logged as suppressed). Log: data_lab/lab_notify.log.
  python -m tools.lab_notify milestone "Fix cycle 2 done - report ready"
"""
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = [ROOT / "data_lab" / "config.json", ROOT / "data_maps" / "config.json", ROOT / "data" / "config.json"]
STATE = ROOT / "data_lab" / "lab_notify_state.json"
LOG = ROOT / "data_lab" / "lab_notify.log"
KINDS = {"approval": ("MS lab: your approval is needed", "high"),
         "milestone": ("MS lab: milestone report ready", "default"),
         "blocker": ("MS lab: blocker / safety stop", "urgent"),
         "test": ("MS lab: test notification", "default")}
REPEAT_S, MAX_PER_HOUR, MAX_LEN = 1800.0, 12, 200      # 12 / h: user, 2026-12-01 (was 6)


def topic():
    """the first valid channel name of the bot's configs, or None (never printed)."""
    from msbot.notify import valid_topic
    for f in CONFIGS:
        try:
            t = json.loads(f.read_text(encoding="utf-8-sig")).get("ntfy_topic") or ""
        except (OSError, ValueError):
            continue
        if valid_topic(t):
            return t
    return None


def _log(line):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")


def notify(kind, text, now=None, push=None):
    """send ONE notification unless the anti-spam rules suppress it. Returns (sent, detail). Never raises."""
    try:
        if kind not in KINDS:
            return False, f"unknown kind {kind!r}"
        text = " ".join(str(text).split())[:MAX_LEN] or kind
        now = time.time() if now is None else now
        try:
            sent = [e for e in json.loads(STATE.read_text()) if now - e[0] < 3600]
        except (OSError, ValueError):
            sent = []
        key = hashlib.sha256(f"{kind}|{text}".encode()).hexdigest()[:16]
        if any(e[1] == key and now - e[0] < REPEAT_S for e in sent):
            _log(f"SUPPRESSED (repeat) {kind}: {text}"); return False, "repeat suppressed"
        if len(sent) >= MAX_PER_HOUR:
            _log(f"SUPPRESSED (hourly cap) {kind}: {text}"); return False, "hourly cap"
        t = topic()
        if t is None:
            _log(f"NOT SENT (no channel configured) {kind}: {text}"); return False, "no channel configured"
        if push is None:
            from msbot.notify import push
        title, prio = KINDS[kind]
        ok, detail = push(t, title, text, priority=prio, wait=True)
        if ok:
            sent.append([now, key])
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(sent))
        _log(f"{'SENT' if ok else 'FAILED'} {kind}: {text} ({detail})")
        return ok, detail
    except Exception as e:                                              # a notification never costs the caller
        return False, f"notify error: {type(e).__name__}"


BATCH_CATEGORIES = (("killed at the hard limit", "a session was killed at its hard limit"),
                    ("no summary", "a session process failed"),
                    ("input gate refused", "the input gate refused a session"),
                    ("safety / unexpected stop", "safety / unexpected stop"),
                    ("functional stop", "functional stop - recovery exhausted, not a safety stop"),
                    ("authorization ended", "the lab authorization ended"),
                    ("return code", "a session returned an error"),
                    ("without calibration", "two sessions without calibration"),
                    ("key release failed", "KEY RELEASE FAILED"),
                    ("runner stopped", "the batch runner stopped"))


def batch_message(why):
    """a fixed, path-free text for an abnormal lab batch end, or None when no attention is needed (all sessions done,
    the agent's / operator's STOP file, the total time cap)."""
    if not why or str(why).startswith(("operator STOP file", "total time cap")):
        return None
    cats = [c for k, c in BATCH_CATEGORIES if k in str(why)]
    return "Lab batch stopped: " + ("; ".join(cats) if cats else "unexpected end") + ". Details in the batch report."


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if len(a) != 2 or a[0] not in KINDS:
        print(__doc__); return 2
    ok, detail = notify(a[0], a[1])
    print(("sent" if ok else "not sent") + f": {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
