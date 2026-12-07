"""May this program be used now? entitled(facts) -> (allowed, reason). Pure: no clock, no network, no state.

Rules (user requirement, 2026-12-07), in this order:
1. signed out -> refused;
2. the server check (all times by the MONOTONIC clock, never the wall clock):
   - NEW access (starting a session, leaving the account screens) needs a successful server check: the latest attempt
     succeeded and it is at most FRESH_S old;
   - a RUNNING session may continue at most GRACE_S after its last successful check, even while checks fail;
3. administrator (roles/{uid}.role == "admin", read from the server) -> allowed;
4. email not verified -> refused;
5. no trial started -> refused;
6. trial expired -> refused. Expiry = startedAt + TRIAL_S, compared with the SERVER time: the server's own time at the
   last successful check plus the monotonic time since (so never past the expiry computed from the last server
   time, whatever the local clock says);
7. otherwise allowed (an active trial).
Anything unknown, missing, negative or not finite is refused (fail closed). Being allowed never bypasses any other
safety or authorization control of the program."""
import math
from dataclasses import dataclass

TRIAL_S = 60 * 60          # the one-time free trial
SYNC_S = 5 * 60            # the account service re-checks with the server this often
FRESH_S = SYNC_S + 60      # new access: the last successful check at most this old
GRACE_S = 10 * 60          # a running session: at most this long after the last successful check


@dataclass(frozen=True)
class Facts:
    signed_in: bool
    verified: bool
    role: str | None
    trial_started: float | None      # server epoch seconds (trials/{email}.startedAt); None = no trial
    server_now: float | None         # the server time now (last server time + monotonic seconds since)
    check_age: float | None          # monotonic seconds since the last successful server check; None = never
    check_failed: bool               # the latest check attempt failed
    running: bool                    # True: a running session asks to continue; False: new access


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def entitled(facts):
    try:
        return _entitled(facts)
    except Exception:                            # never an exception into the caller, never a "yes" by accident
        return False, "account state unknown"


def _entitled(f):
    if not isinstance(f, Facts):
        return False, "account state unknown"
    if f.signed_in is not True:
        return False, "signed out"
    if f.check_age is None:
        return False, "not checked with the server yet"
    if not _finite(f.check_age) or f.check_age < 0:
        return False, "account state unknown"
    if f.running is True:
        if f.check_age > GRACE_S:
            return False, f"no successful server check for over {GRACE_S // 60} minutes"
    else:
        if f.check_failed is not False:
            return False, "the account server could not be reached"
        if f.check_age > FRESH_S:
            return False, "the account check is too old"
    if f.role == "admin":
        return True, "administrator"
    if f.verified is not True:
        return False, "email not verified"
    if f.trial_started is None:
        return False, "no trial started"
    if not _finite(f.trial_started) or not _finite(f.server_now):
        return False, "account state unknown"
    if f.server_now >= f.trial_started + TRIAL_S:
        return False, "trial expired"
    return True, "trial active"


def remaining(trial_started, server_now):
    """Seconds left of the trial (0 when expired); None when unknown."""
    if not _finite(trial_started) or not _finite(server_now):
        return None
    return max(0.0, trial_started + TRIAL_S - server_now)
