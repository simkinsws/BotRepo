"""AccountService: this program's account - the login, the server facts (verified, role, trial) and their timing.

Thread-safe. The network methods BLOCK (run them off the UI thread; msbot.account.commands does); they run one at a
time. The fast methods (restore, sign_out, snapshot, facts, entitled, sync_due) never wait for the network.

Times:
- every duration is measured with the MONOTONIC clock (`clock`), never the wall clock;
- the server time comes only from Firestore's own answers (batchGet readTime, commit commitTime) and is carried
  forward with the monotonic clock from the START of that request (so the estimate is never behind the server);
- the ID token is refreshed TOKEN_MARGIN_S before it expires, or when the server says it is invalid (once per call).

Failures:
- the server refused the stored login (refresh token revoked or expired, user disabled or deleted) -> signed out, and
  the stored login is removed;
- no answer, or another refusal -> the check failed: nothing new is allowed (entitlement.py), what was known stays
  for a running session's grace, and the check is retried after RETRY_S;
- a login that was signed out while an operation ran is never brought back by that operation (Superseded).
Errors are AccountError(code) / NetworkError; `message(code)` is the user's text. None carries a password."""
import logging
import math
import threading
import time

from . import entitlement as E
from .firebase import ADMIN, AccountError, claims
from .transport import NetworkError

log = logging.getLogger("msbot.account")

RETRY_S = 60              # a failed check is retried this often
RESEND_S = 60             # at most one verification email per minute
RESET_S = 60              # at most one password reset email per minute
THROTTLED_S = 5 * 60      # after Firebase's TOO_MANY_ATTEMPTS_TRY_LATER
TOKEN_MARGIN_S = 120      # refresh the ID token this long before it expires
TOO_MANY = "TOO_MANY_ATTEMPTS_TRY_LATER"
# The server refused the login itself: signed out (Secure Token / Identity Toolkit codes).
SIGNED_OUT_CODES = frozenset({"INVALID_REFRESH_TOKEN", "TOKEN_EXPIRED", "USER_DISABLED", "USER_NOT_FOUND",
                              "INVALID_GRANT_TYPE", "MISSING_REFRESH_TOKEN", "PROJECT_NUMBER_MISMATCH",
                              "CREDENTIAL_TOO_OLD_LOGIN_AGAIN", "SIGNED_OUT"})
RETRY_TOKEN_CODES = frozenset({"UNAUTHENTICATED", "INVALID_ID_TOKEN"})     # refresh the ID token once, then retry

MESSAGES = {
    "NETWORK": "Can't reach the account server. Check the internet connection and try again.",
    "EMAIL_EXISTS": "An account with this email already exists. Sign in instead.",
    "INVALID_LOGIN_CREDENTIALS": "Wrong email or password.",
    "EMAIL_NOT_FOUND": "Wrong email or password.",
    "INVALID_PASSWORD": "Wrong email or password.",
    "USER_DISABLED": "This account has been disabled.",
    TOO_MANY: "Too many attempts. The account server is blocking requests from this device for a while - try again "
              "later.",
    "WEAK_PASSWORD": "The password is too weak. Choose a longer one.",
    "PASSWORD_DOES_NOT_MEET_REQUIREMENTS": "The password does not meet the account server's requirements.",
    "INVALID_EMAIL": "That is not a valid email address.",
    "OPERATION_NOT_ALLOWED": "Email sign-in is not enabled on the account server.",
    "SIGNED_OUT": "Your sign-in is no longer valid. Please sign in again.",
    "NOT_VERIFIED": "Your email address is not verified yet. Open the link in the email we sent you, then press "
                    "\"I have verified\".",
    "ALREADY_VERIFIED": "Your email address is already verified.",
    "TRIAL_EXISTS": "The free trial for this email address has already been started. It is one-time and cannot be "
                    "restarted.",
    "BAD_EMAIL": "The free trial is not available for this email address.",
    "ADMIN": "Administrator accounts need no trial.",
    "COOLDOWN": "Please wait a moment before sending another email.",
    "PERMISSION_DENIED": "The account server refused the request (permission denied).",
    "INTERNAL": "Something went wrong with the account check - see the log.",
}


def message(code):
    return MESSAGES.get(code) or f"The account server refused the request ({code})."


class Superseded(Exception):
    """The result belongs to a login that was signed out meanwhile: dropped."""


class AccountService:
    def __init__(self, backend, store=None, clock=time.monotonic):
        self.backend, self.store, self.clock = backend, store, clock
        self._lock = threading.RLock()            # the state; held briefly, never during a network call
        self._op = threading.Lock()               # one network operation at a time
        self._gen = 0                             # +1 on every sign-out: older operations' results are dropped
        self._resend_until = self._reset_until = 0.0
        self._clear()

    def _clear(self):
        self._uid = self._email = self._refresh_token = self._id_token = None
        self._id_exp = 0.0
        self._claim_verified = False
        self._verified, self._role, self._trial = None, None, None
        self._anchor = None                       # (server time, monotonic time) of the last server answer
        self._last_ok = self._last_try = None     # monotonic times of the last successful check / attempt
        self._failed = False

    # ------------------------------------------------------------ fast (any thread)
    @property
    def signed_in(self):
        with self._lock:
            return self._uid is not None

    def restore(self):
        """Load the stored login (no network). True when there is one to check."""
        d = self.store.load() if self.store is not None else None
        with self._lock:
            if d is None or self._uid is not None:
                return False
            self._uid, self._email, self._refresh_token = d["uid"], d["email"], d["refresh_token"]
            return True

    def sign_out(self):
        """Forget the login now (memory and the stored file). A running operation's result is dropped."""
        with self._lock:
            self._gen += 1
            self._clear()
            if self.store is not None:
                self.store.clear()
        log.info("account: signed out")

    def facts(self, running=False, now=None):
        with self._lock:
            now = self.clock() if now is None else now
            server_now = self._anchor[0] + (now - self._anchor[1]) if self._anchor else None
            return E.Facts(signed_in=self._uid is not None, verified=self._verified is True, role=self._role,
                           trial_started=self._trial, server_now=server_now,
                           check_age=(now - self._last_ok) if self._last_ok is not None else None,
                           check_failed=self._failed, running=bool(running))

    def entitled(self, running=False):
        """(allowed, reason): entitlement.entitled for a new session (running=False) or a running one."""
        return E.entitled(self.facts(running))

    def sync_due(self):
        with self._lock:
            if self._uid is None:
                return False
            now = self.clock()
            if self._last_try is None:
                return True
            if self._failed or self._last_ok is None:
                return now - self._last_try >= RETRY_S
            return now - self._last_ok >= E.SYNC_S

    def snapshot(self):
        """The "account" channel's facts (commands.py adds busy / action / error)."""
        with self._lock:
            now = self.clock()
            f = self.facts(False, now)
            allowed, reason = E.entitled(f)
            rem = E.remaining(self._trial, f.server_now) if self._trial is not None else None
            if self._uid is None:
                state = "signed_out"
            elif self._last_ok is None:
                state = "offline" if self._failed else "checking"
            elif self._role == ADMIN:
                state = "admin"
            elif not self._verified:
                state = "verify_email"
            elif self._trial is None:
                state = "no_trial"
            elif rem is None or rem <= 0:
                state = "expired"
            else:
                state = "trial"
            trial = None
            if self._trial is not None:
                trial = {"remaining_s": int(math.ceil(rem)) if rem is not None else None,
                         "expires_at": int(self._trial + E.TRIAL_S)}
            return {"state": state, "email": self._email, "verified": self._verified is True, "role": self._role,
                    "trial": trial, "offline": self._uid is not None and self._failed,
                    "resend_in_s": max(0, int(math.ceil(self._resend_until - now))),
                    "reset_in_s": max(0, int(math.ceil(self._reset_until - now))),
                    "entitled": allowed, "reason": reason}

    # ------------------------------------------------------------ network operations (blocking, one at a time)
    @property
    def generation(self):
        """The login generation: pass it to an operation started for THIS login (a sign-out in between drops it)."""
        with self._lock:
            return self._gen

    def _run(self, fn, gen=None):
        with self._op:
            with self._lock:
                if gen is not None and gen != self._gen:
                    raise Superseded()
                gen = self._gen
            return fn(gen)

    def sign_in(self, email, password, gen=None):
        def run(gen):
            t0 = self.clock()
            gen = self._login(gen, self.backend.sign_in(email, password), t0)
            self._check(gen)
        return self._run(run, gen)

    def register(self, email, password, gen=None):
        """Create the account, sign in, send the verification email."""
        def run(gen):
            t0 = self.clock()
            gen = self._login(gen, self.backend.sign_up(email, password), t0)
            err = None
            try:
                self._send_verification(gen)
            except (AccountError, NetworkError) as e:   # the account exists anyway; "Resend" is offered
                err = e
            self._check(gen)
            if err is not None:
                raise err
        return self._run(run, gen)

    def resend_verification(self, gen=None):
        def run(gen):
            self._need_login()
            with self._lock:
                if self._verified:
                    raise AccountError("ALREADY_VERIFIED")
            self._send_verification(gen)
        return self._run(run, gen)

    def check_verified(self, gen=None):
        """Re-check with the server; True when the email is verified (the ID token is refreshed so its claim says so,
        which the Firestore rules require to start the trial)."""
        def run(gen):
            self._need_login()
            self._check(gen)
            with self._lock:
                verified, claim = self._verified is True, self._claim_verified
            if verified and not claim:
                self._refresh(gen)
            return verified
        return self._run(run, gen)

    def reset_password(self, email, gen=None):
        """Ask Firebase for a reset email. "No such account" is not revealed (same result either way)."""
        def run(gen):
            with self._lock:
                if self.clock() < self._reset_until:
                    raise AccountError("COOLDOWN")
            try:
                self.backend.send_password_reset(email)
            except AccountError as e:
                if e.code == TOO_MANY:
                    with self._lock:
                        self._reset_until = self.clock() + THROTTLED_S
                if e.code != "EMAIL_NOT_FOUND":
                    raise
            with self._lock:
                self._reset_until = self.clock() + RESET_S
        return self._run(run, gen)

    def sync(self, gen=None):
        """Re-check the login, the verification, the trial and the role with the server."""
        def run(gen):
            self._need_login()
            self._check(gen)
        return self._run(run, gen)

    def start_trial(self, gen=None):
        """Start the one-time trial: the server writes startedAt (its own time) once; never updated or reset."""
        def run(gen):
            self._need_login()
            self._check(gen)
            with self._lock:
                role, verified, trial, claim = self._role, self._verified, self._trial, self._claim_verified
            if role == ADMIN:
                raise AccountError("ADMIN")
            if trial is not None:
                raise AccountError("TRIAL_EXISTS")
            if not verified:
                raise AccountError("NOT_VERIFIED")
            if not claim:
                self._refresh(gen)
                with self._lock:
                    claim = self._claim_verified
                if not claim:
                    raise AccountError("NOT_VERIFIED")
            t0 = self.clock()
            try:
                started, server = self._server(gen, self.backend.create_trial)
            except AccountError as e:
                if e.code in SIGNED_OUT_CODES:
                    raise
                self._check(gen)                    # refused: show what the server has (e.g. it exists already)
                with self._lock:
                    if self._trial is not None:
                        raise AccountError("TRIAL_EXISTS") from None
                raise
            with self._lock:
                if gen != self._gen:
                    raise Superseded()
                self._trial, self._anchor, self._last_ok, self._failed = started, (server, t0), t0, False
            log.info("account: free trial started")
        return self._run(run, gen)

    # ------------------------------------------------------------ internals
    def _need_login(self):
        with self._lock:
            if self._uid is None:
                raise AccountError("SIGNED_OUT")

    def _login(self, gen, t, t0):
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            self._clear()
            self._uid, self._email, self._refresh_token, self._id_token = t.uid, t.email, t.refresh_token, t.id_token
            self._id_exp = t0 + t.expires_in - TOKEN_MARGIN_S
            self._claim_verified = claims(t.id_token).get("email_verified") is True
            if self.store is not None:
                self.store.save(t.uid, t.email, t.refresh_token)
        log.info("account: signed in")
        return gen

    def _drop(self, gen):
        """The server refused the login: signed out (unless that login is gone already)."""
        with self._lock:
            if gen != self._gen:
                return
            self._gen += 1
            self._clear()
            if self.store is not None:
                self.store.clear()
        log.info("account: the server refused the stored login - signed out")

    def _token(self, gen):
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            if self._id_token and self.clock() < self._id_exp:
                return self._id_token
        return self._refresh(gen)

    def _refresh(self, gen):
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            rt, uid = self._refresh_token, self._uid
        t0 = self.clock()
        try:
            t = self.backend.refresh(rt)
        except AccountError as e:
            if e.code in SIGNED_OUT_CODES:
                self._drop(gen)
                raise AccountError("SIGNED_OUT") from None
            raise
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            if t.uid != uid:                          # never another account's token
                self._gen += 1; self._clear()
                if self.store is not None:
                    self.store.clear()
                raise AccountError("SIGNED_OUT")
            self._id_token, self._id_exp = t.id_token, t0 + t.expires_in - TOKEN_MARGIN_S
            self._claim_verified = claims(t.id_token).get("email_verified") is True
            if t.refresh_token != self._refresh_token:
                self._refresh_token = t.refresh_token
                if self.store is not None:
                    self.store.save(uid, self._email, t.refresh_token)
            return t.id_token

    def _server(self, gen, call):
        """call(id_token) with a valid token; an invalid one is refreshed once and the call repeated."""
        tok = self._token(gen)
        try:
            return call(tok)
        except AccountError as e:
            if e.code not in RETRY_TOKEN_CODES:
                raise
        tok = self._refresh(gen)
        try:
            return call(tok)
        except AccountError as e:
            if e.code in RETRY_TOKEN_CODES:          # a fresh token refused as well: the login is not valid
                self._drop(gen)
                raise AccountError("SIGNED_OUT") from None
            raise

    def _check(self, gen):
        """lookup (verified) + Firestore (trial, role, server time). Sets the check's outcome."""
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            self._last_try, uid = self.clock(), self._uid
        try:
            t0 = self.clock()
            user = self._server(gen, self.backend.lookup)
            with self._lock:
                lagging = user.verified and not self._claim_verified
            if lagging:                               # the trial is keyed by the token's VERIFIED email: refresh first
                self._refresh(gen)
            t1 = self.clock()
            status = self._server(gen, lambda tok: self.backend.read_status(uid, tok))
        except AccountError as e:
            if e.code in SIGNED_OUT_CODES:
                self._drop(gen)
                raise AccountError("SIGNED_OUT") from None
            self._mark_failed(gen)
            raise
        except Exception:                             # anything else (NetworkError, an unexpected answer): a failed
            self._mark_failed(gen)                    # check, retried after RETRY_S - never once per tick
            raise
        with self._lock:
            if gen != self._gen:
                raise Superseded()
            if user.uid != uid:
                self._gen += 1; self._clear()
                if self.store is not None:
                    self.store.clear()
                raise AccountError("SIGNED_OUT")
            if user.email and user.email != self._email:
                self._email = user.email
                if self.store is not None:
                    self.store.save(uid, user.email, self._refresh_token)
            self._verified = user.verified
            self._role = ADMIN if status.role == ADMIN else None
            self._trial = status.started_at
            self._anchor = (status.server_time, t1)
            self._last_ok, self._failed = t0, False

    def _mark_failed(self, gen):
        with self._lock:
            if gen == self._gen:
                self._failed = True

    def _send_verification(self, gen):
        with self._lock:
            if self.clock() < self._resend_until:
                raise AccountError("COOLDOWN")
        try:
            self._server(gen, self.backend.send_verification)
        except AccountError as e:
            if e.code == TOO_MANY:
                with self._lock:
                    self._resend_until = self.clock() + THROTTLED_S
            raise
        with self._lock:
            self._resend_until = self.clock() + RESEND_S
