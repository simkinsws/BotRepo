"""Account and free trial (msbot.account; V1, 2026-12-07) - OFFLINE: an in-memory fake Firebase behind the transport
interface (its own server clock, the Firestore rules' logic), a fake monotonic clock, real Windows DPAPI.

- entitlement table (fail closed);
- the account flow: register, verify, sign in, start the trial once, admin, restore a stored login;
- expiry by SERVER time: a changed local wall clock changes nothing;
- grace and network failure: no new access without a successful check; a running session at most GRACE_S, never past
  the expiry;
- tokens: an expired ID token is refreshed; a refused refresh = signed out (stored login removed); no answer = not
  signed out; a sign-out during an operation is never undone by it;
- DPAPI store: round trip, nothing in plain text, corrupt / foreign / tampered files = signed out;
- the bridge commands: strict argument checks, preconditions, one action at a time, logout drops a running result;
- the password never appears in a log line, a reply, a push, an error or the stored file;
- configuration: a release build ignores the emulator switch; the transport refuses other hosts and redirects.
No network: every request goes to the fake (production endpoints are never contacted)."""
import base64
import http.server
import itertools
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from msbot.account import commands as C
from msbot.account import config, entitlement as E
from msbot.account.firebase import AccountError, FirebaseAccount, parse_time
from msbot.account.service import RESEND_S, RETRY_S, AccountService, Superseded
from msbot.account.store import MAGIC, TokenStore
from msbot.account.transport import HttpTransport, NetworkError
from msbot.ui.command_bridge import CommandBridge, Rejected

PASSWORD = "Corr3ct-Horse_Battery!"           # never allowed anywhere but the fake server's request bodies
WEAK = "Wk7!q~"                               # too short for a new account: rejected, and never echoed
EMAIL = "player@example.com"
T0 = 1_800_000_000.0                          # the fake server's epoch seconds at the start


def _b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")


def _ts(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(int(t))) + ".%06dZ" % int(round((t % 1) * 1e6))


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeFirebase:
    """Identity Toolkit, Secure Token and Firestore (with firestore.rules' logic) in memory. Its clock (now) is the
    SERVER's: independent of the local wall clock."""
    ID, ST, FS = "https://id.test/v1", "https://st.test/v1", "https://fs.test/v1"
    PROJECT = "demo-test"

    def __init__(self):
        self.now = T0
        self.users, self.refresh, self.ids = {}, {}, {}
        self.trials, self.roles = {}, {}
        self.revoked = set()
        self.down = False
        self.mails, self.requests = [], []
        self.hook = None
        self._n = itertools.count(1)

    @property
    def endpoints(self):
        return config.Endpoints(self.ID, self.ST, self.FS, self.PROJECT, "k")

    @property
    def docs(self):
        return f"projects/{self.PROJECT}/databases/(default)/documents"

    def _mint(self, uid):
        d = self.users[uid]
        tok = f"h.{_b64({'user_id': uid, 'email': d['email'], 'email_verified': d['verified'], 'n': next(self._n)})}.s"
        self.ids[tok] = (uid, self.now + 3600, d["verified"], d["email"])
        return tok

    def _tokens(self, uid):
        rt = f"rt-{uid}-{next(self._n)}"
        self.refresh[rt] = uid
        return {"localId": uid, "email": self.users[uid]["email"], "idToken": self._mint(uid), "refreshToken": rt,
                "expiresIn": "3600"}

    @staticmethod
    def _err(status, code, st=None):
        return status, {"error": {"code": status, "message": code, "status": st or "INVALID_ARGUMENT"}}

    def _id_user(self, tok):
        v = self.ids.get(tok)
        return v[0] if v and v[1] > self.now else None

    def add_user(self, email, password, verified=False):
        uid = f"U{next(self._n):027d}"
        self.users[uid] = {"email": email, "password": password, "verified": verified, "disabled": False}
        return uid

    def uid_of(self, email):
        return next(u for u, d in self.users.items() if d["email"] == email)

    # ---------------------------------------------------------------- the transport interface
    def request(self, method, url, json_body=None, form=None, headers=None):
        self.requests.append((method, url, json.dumps(json_body), json.dumps(form), json.dumps(headers)))
        if self.hook is not None:
            self.hook(method, url)
        if self.down:
            raise NetworkError("URLError")
        b = json_body or {}
        if url.startswith(self.ID + "/accounts:"):
            name = url[len(self.ID + "/accounts:"):].split("?")[0]
            return getattr(self, "_id_" + name)(b)
        if url.startswith(self.ST + "/token"):
            return self._refresh(form or {})
        if url.startswith(self.FS + "/" + self.docs + ":"):
            tok = (headers or {}).get("Authorization", "")[len("Bearer "):]
            uid = self._id_user(tok)
            if uid is None:
                return 401, {"error": {"code": 401, "message": "Request had invalid authentication credentials.",
                                       "status": "UNAUTHENTICATED"}}
            return getattr(self, "_fs_" + url.rsplit(":", 1)[1])(b, uid, tok)
        raise AssertionError(f"unexpected request {method} {url}")

    def _id_signUp(self, b):
        if any(d["email"] == b["email"] for d in self.users.values()):
            return self._err(400, "EMAIL_EXISTS")
        if len(b["password"]) < 6:
            return self._err(400, "WEAK_PASSWORD : Password should be at least 6 characters")
        return 200, self._tokens(self.add_user(b["email"], b["password"]))

    def _id_signInWithPassword(self, b):
        u = next((u for u, d in self.users.items() if d["email"] == b["email"]), None)
        if u is None or self.users[u]["password"] != b["password"]:
            return self._err(400, "INVALID_LOGIN_CREDENTIALS")
        if self.users[u]["disabled"]:
            return self._err(400, "USER_DISABLED")
        return 200, self._tokens(u)

    def _id_sendOobCode(self, b):
        if b["requestType"] == "VERIFY_EMAIL":
            u = self._id_user(b.get("idToken"))
            if u is None:
                return self._err(400, "INVALID_ID_TOKEN")
            self.mails.append(("VERIFY_EMAIL", self.users[u]["email"]))
            return 200, {"email": self.users[u]["email"]}
        if not any(d["email"] == b["email"] for d in self.users.values()):
            return self._err(400, "EMAIL_NOT_FOUND")
        self.mails.append(("PASSWORD_RESET", b["email"]))
        return 200, {"email": b["email"]}

    def _id_lookup(self, b):
        u = self._id_user(b.get("idToken"))
        if u is None:
            return self._err(400, "INVALID_ID_TOKEN")
        d = self.users[u]
        return 200, {"users": [{"localId": u, "email": d["email"], "emailVerified": d["verified"]}]}

    def _refresh(self, form):
        u = self.refresh.get(form.get("refresh_token"))
        if u is None:
            return self._err(400, "INVALID_REFRESH_TOKEN")
        if u in self.revoked:
            return self._err(400, "TOKEN_EXPIRED")
        return 200, {"expires_in": "3600", "token_type": "Bearer", "refresh_token": form["refresh_token"],
                     "id_token": self._mint(u), "user_id": u, "project_id": "1"}

    def _mine(self, coll, doc, uid, tok):
        """firestore.rules: roles/{uid} by its own uid; trials/{email} by its own VERIFIED email (lower case)."""
        _, _, verified, email = self.ids[tok]
        if coll == "roles":
            return doc == uid
        return coll == "trials" and verified and doc == email.lower()

    def _fs_batchGet(self, b, uid, tok):
        out = []
        for name in b["documents"]:
            coll, doc_id = name[len(self.docs) + 1:].split("/")
            if not self._mine(coll, doc_id, uid, tok):   # rules: only one's own documents
                return 403, {"error": {"code": 403, "message": "Missing or insufficient permissions.",
                                       "status": "PERMISSION_DENIED"}}
            store = self.trials if coll == "trials" else self.roles
            if doc_id in store:
                fields = ({"startedAt": {"timestampValue": _ts(store[doc_id])}} if coll == "trials"
                          else {"role": {"stringValue": store[doc_id]}})
                out.append({"found": {"name": name, "fields": fields}, "readTime": _ts(self.now)})
            else:
                out.append({"missing": name, "readTime": _ts(self.now)})
        return 200, out

    def _fs_commit(self, b, uid, tok):
        w = b["writes"][0]
        name = w["update"]["name"]
        key = name.split("/")[-1]
        ok = (name == f"{self.docs}/trials/{key}" and self._mine("trials", key, uid, tok)
              and key not in self.trials and w["update"]["fields"] == {}
              and w.get("currentDocument") == {"exists": False}
              and w["updateTransforms"] == [{"fieldPath": "startedAt", "setToServerValue": "REQUEST_TIME"}])
        if not ok:
            return 403, {"error": {"code": 403, "message": "Missing or insufficient permissions.",
                                   "status": "PERMISSION_DENIED"}}
        self.trials[key] = self.now
        return 200, {"writeResults": [{"updateTime": _ts(self.now),
                                       "transformResults": [{"timestampValue": _ts(self.now)}]}],
                     "commitTime": _ts(self.now)}


class MemStore:
    def __init__(self):
        self.data = None

    def load(self):
        return dict(self.data) if self.data else None

    def save(self, uid, email, refresh_token):
        self.data = {"uid": uid, "email": email, "refresh_token": refresh_token}
        return True

    def clear(self):
        self.data = None


def make(store=None):
    fb, clock = FakeFirebase(), Clock()
    svc = AccountService(FirebaseAccount(fb.endpoints, fb), store if store is not None else MemStore(), clock)
    return fb, clock, svc


def advance(fb, clock, s):
    fb.now += s
    clock.t += s


def verified_user(fb, svc, trial=False):
    fb.add_user(EMAIL, PASSWORD, verified=True)
    svc.sign_in(EMAIL, PASSWORD)
    if trial:
        svc.start_trial()


# ================================================================================================ entitlement
def facts(**kw):
    d = dict(signed_in=True, verified=True, role=None, trial_started=T0, server_now=T0 + 10, check_age=5.0,
             check_failed=False, running=False)
    d.update(kw)
    return E.Facts(**d)


class TestEntitlement(unittest.TestCase):
    def test_table(self):
        cases = [
            (facts(), True, "trial active"),
            (facts(signed_in=False), False, "signed out"),
            (facts(check_age=None), False, "not checked with the server yet"),
            (facts(check_failed=True), False, "the account server could not be reached"),
            (facts(check_age=E.FRESH_S + 1), False, "the account check is too old"),
            (facts(check_failed=True, running=True, check_age=E.GRACE_S - 1), True, "trial active"),
            (facts(check_failed=True, running=True, check_age=E.GRACE_S + 1), False,
             "no successful server check for over 10 minutes"),
            (facts(role="admin", verified=False, trial_started=None), True, "administrator"),
            (facts(role="superuser", trial_started=None), False, "no trial started"),
            (facts(role="admin", check_failed=True), False, "the account server could not be reached"),
            (facts(verified=False), False, "email not verified"),
            (facts(trial_started=None), False, "no trial started"),
            (facts(server_now=T0 + E.TRIAL_S - 0.001), True, "trial active"),
            (facts(server_now=T0 + E.TRIAL_S), False, "trial expired"),
            (facts(server_now=T0 + E.TRIAL_S, running=True), False, "trial expired"),
            (facts(server_now=None), False, "account state unknown"),
            (facts(server_now=float("nan")), False, "account state unknown"),
            (facts(check_age=-1.0), False, "account state unknown"),
            (facts(check_age=float("inf")), False, "account state unknown"),
            (facts(signed_in=1), False, "signed out"),
            (facts(verified=1), False, "email not verified"),
            (None, False, "account state unknown"),
            ({"signed_in": True}, False, "account state unknown"),
        ]
        for f, allowed, reason in cases:
            with self.subTest(f=f):
                self.assertEqual(E.entitled(f), (allowed, reason))

    def test_remaining(self):
        self.assertEqual(E.remaining(T0, T0 + 600), 3000.0)
        self.assertEqual(E.remaining(T0, T0 + 4000), 0.0)
        self.assertIsNone(E.remaining(None, T0))


# ================================================================================================ the service
class TestFlow(unittest.TestCase):
    def test_register_verify_trial(self):
        fb, clock, svc = make()
        svc.register(EMAIL, PASSWORD)
        s = svc.snapshot()
        self.assertEqual((s["state"], s["email"], s["verified"], s["entitled"]), ("verify_email", EMAIL, False, False))
        self.assertEqual(fb.mails, [("VERIFY_EMAIL", EMAIL)])
        self.assertEqual(s["resend_in_s"], RESEND_S)
        self.assertFalse(svc.check_verified())
        with self.assertRaises(AccountError) as e:
            svc.start_trial()
        self.assertEqual(e.exception.code, "NOT_VERIFIED")
        self.assertEqual(fb.trials, {})
        fb.users[fb.uid_of(EMAIL)]["verified"] = True             # the user opened the link
        self.assertTrue(svc.check_verified())
        s = svc.snapshot()
        self.assertEqual((s["state"], s["verified"], s["entitled"], s["reason"]),
                         ("no_trial", True, False, "no trial started"))
        svc.start_trial()
        s = svc.snapshot()
        self.assertEqual((s["state"], s["entitled"]), ("trial", True))
        self.assertEqual(s["trial"], {"remaining_s": 3600, "expires_at": int(T0 + 3600)})

    def test_trial_is_one_time(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        started = fb.trials[EMAIL]
        advance(fb, clock, 10)
        with self.assertRaises(AccountError) as e:
            svc.start_trial()
        self.assertEqual(e.exception.code, "TRIAL_EXISTS")
        # even a direct second create (bypassing the service's own check) is refused by the server
        with self.assertRaises(AccountError) as e:
            svc.backend.create_trial(svc._id_token)
        self.assertEqual(e.exception.code, "PERMISSION_DENIED")
        self.assertEqual(fb.trials, {EMAIL: started})
        # a new login of the same account sees the same trial (no reset by signing in again)
        svc.sign_out()
        advance(fb, clock, 100)
        svc.sign_in(EMAIL, PASSWORD)
        self.assertEqual(svc.snapshot()["trial"]["remaining_s"], 3600 - 110)

    def test_reregistering_the_same_email_does_not_reset_the_trial(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        started, old = fb.trials[EMAIL], fb.uid_of(EMAIL)
        svc.sign_out()
        del fb.users[old]                                          # the account is deleted...
        advance(fb, clock, 100)
        svc.register("Player@Example.COM", PASSWORD)              # ...and the same address registered again
        self.assertNotEqual(svc._uid, old)
        self.assertEqual(svc.snapshot()["state"], "verify_email")
        fb.users[svc._uid]["verified"] = True
        self.assertTrue(svc.check_verified())                     # the token is refreshed: the trial is readable
        s = svc.snapshot()
        self.assertEqual((s["state"], s["trial"]), ("trial", {"remaining_s": 3500, "expires_at": int(started + 3600)}))
        with self.assertRaises(AccountError) as e:
            svc.start_trial()
        self.assertEqual(e.exception.code, "TRIAL_EXISTS")
        with self.assertRaises(AccountError) as e:                 # past the client's check: refused by the server
            svc.backend.create_trial(svc._id_token)
        self.assertEqual(e.exception.code, "PERMISSION_DENIED")
        self.assertEqual(fb.trials, {EMAIL: started})

    def test_the_trial_key_is_the_tokens_verified_email(self):
        from msbot.account.firebase import trial_key

        def tok(**c):
            return f"h.{_b64(c)}.s"
        self.assertEqual(trial_key(tok(email="Player@Example.COM", email_verified=True)), EMAIL)
        for bad in (tok(email=EMAIL, email_verified=False), tok(email=EMAIL), tok(email_verified=True),
                    tok(email=["x"], email_verified=True), tok(email="a/b@example.com", email_verified=True),
                    tok(email="__a@b.c__", email_verified=True), tok(email="no-at-sign", email_verified=True),
                    "not-a-token", "h.W10.s"):
            self.assertIsNone(trial_key(bad), bad)
        fb, clock, svc = make()
        fb.add_user(EMAIL, PASSWORD)                               # not verified: only the role is read
        svc.sign_in(EMAIL, PASSWORD)
        reads = [json.loads(r[2])["documents"] for r in fb.requests if r[1].endswith(":batchGet")]
        self.assertEqual(reads, [[f"{fb.docs}/roles/{svc._uid}"]])
        n = len(fb.requests)
        with self.assertRaises(AccountError) as e:                 # no verified email in the token: no request
            svc.backend.create_trial(svc._id_token)
        self.assertEqual((e.exception.code, len(fb.requests)), ("NOT_VERIFIED", n))

    def test_wrong_password_and_disabled(self):
        fb, clock, svc = make()
        fb.add_user(EMAIL, PASSWORD, verified=True)
        with self.assertRaises(AccountError) as e:
            svc.sign_in(EMAIL, PASSWORD + "x")
        self.assertEqual(e.exception.code, "INVALID_LOGIN_CREDENTIALS")
        self.assertEqual(svc.snapshot()["state"], "signed_out")
        fb.users[fb.uid_of(EMAIL)]["disabled"] = True
        with self.assertRaises(AccountError) as e:
            svc.sign_in(EMAIL, PASSWORD)
        self.assertEqual(e.exception.code, "USER_DISABLED")

    def test_admin(self):
        fb, clock, svc = make()
        uid = fb.add_user(EMAIL, PASSWORD, verified=False)
        fb.roles[uid] = "admin"
        svc.sign_in(EMAIL, PASSWORD)
        s = svc.snapshot()
        self.assertEqual((s["state"], s["role"], s["entitled"], s["reason"]), ("admin", "admin", True, "administrator"))
        with self.assertRaises(AccountError) as e:
            svc.start_trial()
        self.assertEqual(e.exception.code, "ADMIN")
        fb.roles[uid] = "Admin"                                    # anything but exactly "admin" is no role
        svc.sync()
        self.assertEqual((svc.snapshot()["role"], svc.snapshot()["state"]), (None, "verify_email"))

    def test_restore_stored_login(self):
        store = MemStore()
        fb, clock, svc = make(store)
        verified_user(fb, svc, trial=True)
        self.assertEqual(set(store.data), {"uid", "email", "refresh_token"})          # never a password / ID token
        svc2 = AccountService(FirebaseAccount(fb.endpoints, fb), store, clock)
        self.assertTrue(svc2.restore())
        s = svc2.snapshot()
        self.assertEqual((s["state"], s["entitled"]), ("checking", False))
        self.assertTrue(svc2.sync_due())
        svc2.sync()
        self.assertEqual((svc2.snapshot()["state"], svc2.snapshot()["entitled"]), ("trial", True))

    def test_password_reset_does_not_reveal_accounts(self):
        fb, clock, svc = make()
        fb.add_user(EMAIL, PASSWORD)
        svc.reset_password(EMAIL)
        with self.assertRaises(AccountError) as e:                 # one email per minute
            svc.reset_password(EMAIL)
        self.assertEqual(e.exception.code, "COOLDOWN")
        advance(fb, clock, 61)
        svc.reset_password("nobody@example.com")                   # the same result: nothing revealed
        self.assertEqual(fb.mails, [("PASSWORD_RESET", EMAIL)])

    def test_resend_cooldown_and_throttling(self):
        fb, clock, svc = make()
        svc.register(EMAIL, PASSWORD)
        with self.assertRaises(AccountError) as e:
            svc.resend_verification()
        self.assertEqual(e.exception.code, "COOLDOWN")
        advance(fb, clock, RESEND_S)
        orig = fb._id_sendOobCode
        fb._id_sendOobCode = lambda b: fb._err(400, "TOO_MANY_ATTEMPTS_TRY_LATER : Too many attempts")
        with self.assertRaises(AccountError) as e:
            svc.resend_verification()
        self.assertEqual(e.exception.code, "TOO_MANY_ATTEMPTS_TRY_LATER")
        self.assertEqual(svc.snapshot()["resend_in_s"], 300)       # Firebase's throttle: a longer pause
        fb._id_sendOobCode = orig
        advance(fb, clock, 300)
        svc.resend_verification()
        self.assertEqual(len(fb.mails), 2)


class TestServerTime(unittest.TestCase):
    def test_expiry_follows_server_time_not_the_wall_clock(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        for wall in (0.0, T0 - 86400 * 365, T0 + 10 * 3600, 4_000_000_000.0):
            with mock.patch("time.time", return_value=wall):     # the user changes the PC's clock
                s = svc.snapshot()
                self.assertEqual((s["state"], s["trial"]["remaining_s"], s["entitled"]), ("trial", 3600, True))
        advance(fb, clock, 3599)
        svc.sync()
        self.assertEqual((svc.snapshot()["trial"]["remaining_s"], svc.entitled()), (1, (True, "trial active")))
        with mock.patch("time.time", return_value=T0):
            advance(fb, clock, 1)
            self.assertEqual(svc.snapshot()["state"], "expired")
            self.assertEqual(svc.entitled(), (False, "trial expired"))
            self.assertEqual(svc.entitled(running=True), (False, "trial expired"))

    def test_server_time_is_taken_from_each_answer(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        fb.now += 1200                     # the server moved on more than this PC's monotonic clock (suspend, ...)
        clock.t += 60
        self.assertEqual(svc.snapshot()["trial"]["remaining_s"], 3540)
        svc.sync()
        self.assertEqual(svc.snapshot()["trial"]["remaining_s"], 2400)

    def test_parse_time(self):
        self.assertEqual(parse_time("2026-12-07T10:00:00Z"), 1796637600.0)
        self.assertAlmostEqual(parse_time("2026-12-07T10:00:00.123456789Z"), 1796637600.123456789, places=6)
        for bad in ("2026-12-07 10:00:00Z", "2026-12-07T10:00:00+01:00", None, 5):
            with self.assertRaises(NetworkError):
                parse_time(bad)


class TestGraceAndFailures(unittest.TestCase):
    def test_network_failure_running_grace(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        advance(fb, clock, E.SYNC_S)
        self.assertTrue(svc.sync_due())
        fb.down = True
        with self.assertRaises(NetworkError):
            svc.sync()
        s = svc.snapshot()
        self.assertEqual((s["state"], s["offline"], s["entitled"]), ("trial", True, False))
        self.assertEqual(svc.entitled(running=False), (False, "the account server could not be reached"))
        self.assertEqual(svc.entitled(running=True), (True, "trial active"))
        self.assertFalse(svc.sync_due())
        advance(fb, clock, 60)
        self.assertTrue(svc.sync_due())                           # retried every minute
        advance(fb, clock, E.GRACE_S - E.SYNC_S - 60)
        self.assertEqual(svc.entitled(running=True), (True, "trial active"))
        advance(fb, clock, 1)
        self.assertEqual(svc.entitled(running=True), (False, "no successful server check for over 10 minutes"))
        fb.down = False
        svc.sync()
        self.assertEqual(svc.entitled(), (True, "trial active"))

    def test_grace_never_past_expiry(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        advance(fb, clock, E.TRIAL_S - 120)
        svc.sync()
        fb.down = True
        advance(fb, clock, 119)
        self.assertEqual(svc.entitled(running=True), (True, "trial active"))
        advance(fb, clock, 1)
        self.assertEqual(svc.entitled(running=True), (False, "trial expired"))

    def test_first_check_fails(self):
        store = MemStore()
        fb, clock, svc = make(store)
        verified_user(fb, svc, trial=True)
        svc2 = AccountService(FirebaseAccount(fb.endpoints, fb), store, clock)
        svc2.restore()
        fb.down = True
        with self.assertRaises(NetworkError):
            svc2.sync()
        s = svc2.snapshot()
        self.assertEqual((s["state"], s["entitled"]), ("offline", False))
        self.assertEqual(svc2.entitled(running=True), (False, "not checked with the server yet"))
        self.assertIsNotNone(store.data)                          # no answer is not a sign-out

    def test_an_unexpected_failure_is_a_failed_check_retried_after_retry_s(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        verified_user(fb, svc, trial=True)
        advance(fb, clock, E.SYNC_S)

        def broken(method, url):
            if url.endswith(":batchGet"):
                raise KeyError("an answer nobody expected")
        fb.hook = broken
        with self.assertLogs("msbot.account", "WARNING"):
            cmds.tick()                                            # the periodic check fails unexpectedly
        self.assertEqual((ctx.account()[-1]["offline"], ctx.account()[-1]["error"]["code"]), (True, "INTERNAL"))
        n = len(fb.requests)
        for _ in range(RETRY_S - 1):                               # once per second, as the ticker does
            advance(fb, clock, 1)
            cmds.tick()
        self.assertEqual(len(fb.requests), n)                     # no request until RETRY_S has passed
        self.assertEqual(svc.entitled(), (False, "the account server could not be reached"))
        fb.hook = None
        advance(fb, clock, 1)
        cmds.tick()
        self.assertGreater(len(fb.requests), n)
        self.assertEqual(svc.entitled(), (True, "trial active"))

    def test_permission_denied_is_a_failed_check(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        fb._fs_batchGet = lambda b, uid, tok: (403, {"error": {"code": 403, "status": "PERMISSION_DENIED",
                                                               "message": "Missing or insufficient permissions."}})
        with self.assertRaises(AccountError) as e:
            svc.sync()
        self.assertEqual(e.exception.code, "PERMISSION_DENIED")
        self.assertEqual((svc.snapshot()["offline"], svc.entitled()[0]), (True, False))


class TestTokens(unittest.TestCase):
    def _refreshes(self, fb):
        return sum(1 for r in fb.requests if r[1].startswith(fb.ST))

    def test_expired_id_token_is_refreshed(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        self.assertEqual(self._refreshes(fb), 0)
        advance(fb, clock, 3600)
        svc.sync()
        self.assertEqual(self._refreshes(fb), 1)
        self.assertEqual(svc.snapshot()["state"], "expired")

    def test_token_refused_by_firestore_is_refreshed_once(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        fb.ids.clear()                                    # the server no longer accepts the current ID token
        svc.sync()
        self.assertEqual(self._refreshes(fb), 1)
        self.assertEqual(svc.entitled(), (True, "trial active"))

    def test_refused_refresh_signs_out(self):
        store = MemStore()
        fb, clock, svc = make(store)
        verified_user(fb, svc, trial=True)
        fb.revoked.add(fb.uid_of(EMAIL))                  # e.g. the password was changed elsewhere
        advance(fb, clock, 3600)
        with self.assertRaises(AccountError) as e:
            svc.sync()
        self.assertEqual(e.exception.code, "SIGNED_OUT")
        self.assertEqual((svc.snapshot()["state"], svc.entitled(running=True)), ("signed_out", (False, "signed out")))
        self.assertIsNone(store.data)

    def test_refresh_without_answer_does_not_sign_out(self):
        store = MemStore()
        fb, clock, svc = make(store)
        verified_user(fb, svc, trial=True)
        advance(fb, clock, 3600)
        fb.down = True
        with self.assertRaises(NetworkError):
            svc.sync()
        self.assertTrue(svc.signed_in)
        self.assertIsNotNone(store.data)

    def test_signout_during_an_operation_is_kept(self):
        store = MemStore()
        fb, clock, svc = make(store)
        fb.add_user(EMAIL, PASSWORD, verified=True)

        def hook(method, url):
            if "signInWithPassword" in url:
                svc.sign_out()                            # the user pressed Log out meanwhile
        fb.hook = hook
        with self.assertRaises(Superseded):
            svc.sign_in(EMAIL, PASSWORD)
        self.assertEqual(svc.snapshot()["state"], "signed_out")
        self.assertIsNone(store.data)
        fb.hook = None
        verified_user(fb, svc)
        fb.hook = lambda m, u: svc.sign_out() if ":batchGet" in u else None
        with self.assertRaises(Superseded):
            svc.sync()
        self.assertEqual((svc.snapshot()["state"], store.data), ("signed_out", None))

    def test_other_account_token_is_never_taken(self):
        fb, clock, svc = make()
        verified_user(fb, svc, trial=True)
        other = fb.add_user("other@example.com", PASSWORD, verified=True)
        orig = fb._refresh
        fb._refresh = lambda form: (200, dict(orig(form)[1], user_id=other, id_token=fb._mint(other)))
        advance(fb, clock, 3600)
        with self.assertRaises(AccountError) as e:
            svc.sync()
        self.assertEqual((e.exception.code, svc.signed_in), ("SIGNED_OUT", False))


# ================================================================================================ DPAPI store
@unittest.skipUnless(sys.platform == "win32", "Windows DPAPI")
class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.tmp.name, "account")

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_and_nothing_in_plain_text(self):
        s = TokenStore(self.folder)
        self.assertIsNone(s.load())
        self.assertTrue(s.save("U" * 28, EMAIL, "secret-refresh-token-123"))
        self.assertEqual(s.load(), {"uid": "U" * 28, "email": EMAIL, "refresh_token": "secret-refresh-token-123"})
        raw = s.path.read_bytes()
        self.assertTrue(raw.startswith(MAGIC))
        for plain in (b"secret-refresh-token-123", EMAIL.encode(), b"U" * 28):
            self.assertNotIn(plain, raw)
        self.assertEqual(os.listdir(self.folder), ["session.dat"])        # no temporary file left
        s.clear()
        self.assertFalse(os.path.exists(s.path))
        self.assertIsNone(s.load())
        s.clear()                                                         # nothing to remove: fine

    def test_unusable_files_are_signed_out(self):
        s = TokenStore(self.folder)
        s.save("U" * 28, EMAIL, "tok")
        good = s.path.read_bytes()
        tampered = bytearray(good)
        tampered[len(MAGIC) + 40] ^= 0xFF
        from msbot.account import store as ST
        foreign = MAGIC + ST.protect(json.dumps({"v": 1, "uid": "U" * 28, "email": EMAIL,
                                                 "refresh_token": "tok"}).encode(), b"another program")
        bad_content = MAGIC + ST.protect(json.dumps({"v": 1, "uid": "../x", "email": EMAIL,
                                                     "refresh_token": "tok"}).encode())
        for data in (b"", b"garbage", MAGIC, good[:-5], bytes(tampered), foreign, bad_content,
                     b"x" * (70 * 1024), good[len(MAGIC):]):
            with self.subTest(data=data[:12]):
                with open(s.path, "wb") as f:
                    f.write(data)
                self.assertIsNone(s.load())

    def test_save_failure_leaves_nothing(self):
        def broken(_data):
            raise OSError("DPAPI failed")
        s = TokenStore(self.folder, protect_fn=broken)
        self.assertFalse(s.save("U" * 28, EMAIL, "tok"))
        self.assertFalse(os.path.exists(s.path))


# ================================================================================================ commands
class Ctx:
    def __init__(self):
        self.pushes = []

    def push(self, channel, payload):
        self.pushes.append((channel, json.loads(json.dumps(payload))))

    def account(self):
        return [p for c, p in self.pushes if c == "account"]


class Ticker:
    def __init__(self, callback):
        self.callback, self.ms = callback, None

    def start(self, ms):
        self.ms = ms

    def stop(self):
        self.ms = None


def make_cmds(store=None, spawn=None):
    fb, clock, svc = make(store)
    ctx = Ctx()
    cmds = C.AccountCommands(ctx, svc, spawn=spawn or (lambda fn: fn()), post=lambda fn: fn(), ticker=Ticker)
    h = {f"account.{n}": getattr(cmds, f"cmd_{n}") for n in C.COMMANDS}
    return fb, clock, svc, ctx, cmds, h


class TestCommands(unittest.TestCase):
    def test_handlers_and_ticker(self):
        fb, clock, svc = make()
        cmds_h = C.handlers(Ctx(), service=svc, spawn=lambda fn: fn(), post=lambda fn: fn(), ticker=Ticker)
        self.assertEqual(sorted(cmds_h), sorted(f"account.{n}" for n in C.COMMANDS))
        cmds = cmds_h["account.login"].__self__
        self.assertIs(cmds.service, svc)
        self.assertEqual(cmds.ticker.ms, C.TICK_MS)

    def test_argument_checks(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        bad = [
            ("account.login", {}), ("account.login", {"email": EMAIL}), ("account.login", {"password": PASSWORD}),
            ("account.login", {"email": EMAIL, "password": PASSWORD, "x": 1}),
            ("account.login", {"email": "no-at-sign", "password": PASSWORD}),
            ("account.login", {"email": "a@b", "password": PASSWORD}),
            ("account.login", {"email": "a b@c.com", "password": PASSWORD}),
            ("account.login", {"email": "a@@c.com", "password": PASSWORD}),
            ("account.login", {"email": "x" * 250 + "@c.com", "password": PASSWORD}),
            ("account.login", {"email": "a\u0000@c.com", "password": PASSWORD}),
            ("account.login", {"email": 5, "password": PASSWORD}),
            ("account.login", {"email": True, "password": PASSWORD}),
            ("account.login", {"email": EMAIL, "password": ""}),
            ("account.login", {"email": EMAIL, "password": 12345678}),
            ("account.login", {"email": EMAIL, "password": None}),
            ("account.login", {"email": EMAIL, "password": "p" * 129}),
            ("account.login", {"email": EMAIL, "password": "pass\x00word"}),
            ("account.register", {"email": EMAIL, "password": "short7!"}),
            ("account.register", {"email": EMAIL, "password": " " * 10}),
            ("account.register", {"email": EMAIL, "password": PASSWORD, "confirm": PASSWORD}),
            ("account.forgot_password", {}), ("account.forgot_password", {"email": "x"}),
            ("account.forgot_password", {"email": EMAIL, "password": PASSWORD}),
            ("account.state", {"x": 1}), ("account.logout", {"x": 1}), ("account.start_trial", {"now": True}),
            ("account.sync", []), ("account.state", None),
        ]
        for cmd, args in bad:
            with self.subTest(cmd=cmd, args=args):
                with self.assertRaises(Rejected) as e:
                    h[cmd](args)
                self.assertNotIn(PASSWORD, str(e.exception))
                self.assertNotIn("short7!", str(e.exception))
        self.assertEqual(fb.requests, [])                         # nothing was sent anywhere
        self.assertEqual(svc.snapshot()["state"], "signed_out")

    def test_preconditions(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        for cmd in ("account.sync", "account.check_verified", "account.resend_verification", "account.start_trial",
                    "account.logout"):
            with self.subTest(cmd=cmd), self.assertRaises(Rejected):
                h[cmd]({})
        fb.add_user(EMAIL, PASSWORD, verified=False)
        self.assertEqual(h["account.login"]({"email": EMAIL, "password": PASSWORD}), "signing in")
        self.assertEqual(ctx.account()[-1]["state"], "verify_email")
        for cmd, args in (("account.login", {"email": EMAIL, "password": PASSWORD}),
                          ("account.register", {"email": EMAIL, "password": PASSWORD}),
                          ("account.forgot_password", {"email": EMAIL}), ("account.start_trial", {})):
            with self.subTest(cmd=cmd), self.assertRaises(Rejected):
                h[cmd](args)
        self.assertEqual(h["account.resend_verification"]({}), "sending the verification email")
        with self.assertRaises(Rejected) as e:                    # one email per minute
            h["account.resend_verification"]({})
        self.assertIn("wait 60 s", str(e.exception))

    def test_full_flow_through_commands(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        self.assertEqual(h["account.register"]({"email": f"  {EMAIL} ", "password": PASSWORD}),
                         "creating the account")
        last = ctx.account()[-1]
        self.assertEqual((last["state"], last["busy"], last["error"], last["resend_in_s"]),
                         ("verify_email", False, None, RESEND_S))
        self.assertIn(("notify", {"level": "success", "title": "Account created",
                                  "text": "Check your inbox (and the spam folder) for the verification email."}),
                      ctx.pushes)
        with self.assertRaises(Rejected):
            h["account.resend_verification"]({})                  # the cooldown
        h["account.check_verified"]({})
        self.assertEqual(ctx.account()[-1]["error"]["code"], "NOT_VERIFIED")
        fb.users[fb.uid_of(EMAIL)]["verified"] = True
        h["account.check_verified"]({})
        last = ctx.account()[-1]
        self.assertEqual((last["state"], last["error"]), ("no_trial", None))
        h["account.start_trial"]({})
        last = ctx.account()[-1]
        self.assertEqual((last["state"], last["entitled"], last["trial"]["remaining_s"]), ("trial", True, 3600))
        with self.assertRaises(Rejected):
            h["account.start_trial"]({})
        n = len(ctx.account())
        cmds.tick()                                               # nothing changed: no push
        self.assertEqual(len(ctx.account()), n)
        advance(fb, clock, 1)
        cmds.tick()                                               # the countdown
        self.assertEqual(ctx.account()[-1]["trial"]["remaining_s"], 3599)
        advance(fb, clock, 3599)
        cmds.tick()                                               # a periodic check is due, then the push
        self.assertEqual(ctx.account()[-1]["state"], "expired")
        self.assertIn(("notify", {"level": "warning", "title": "Free trial ended",
                                  "text": "Your 60-minute free trial has ended."}), ctx.pushes)
        self.assertEqual(h["account.logout"]({}), "signed out")
        self.assertEqual(ctx.account()[-1]["state"], "signed_out")

    def test_errors_are_shown_on_the_channel(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        fb.add_user(EMAIL, PASSWORD, verified=True)
        h["account.login"]({"email": EMAIL, "password": "wrong-password"})
        self.assertEqual(ctx.account()[-1]["error"], {"code": "INVALID_LOGIN_CREDENTIALS",
                                                     "message": "Wrong email or password."})
        fb.down = True
        h["account.login"]({"email": EMAIL, "password": PASSWORD})
        self.assertEqual(ctx.account()[-1]["error"]["code"], "NETWORK")
        self.assertEqual(ctx.account()[-1]["state"], "signed_out")

    def test_one_action_at_a_time_and_logout_drops_the_result(self):
        pending = []
        fb, clock, svc, ctx, cmds, h = make_cmds(spawn=pending.append)
        fb.add_user(EMAIL, PASSWORD, verified=True)
        h["account.login"]({"email": EMAIL, "password": PASSWORD})
        self.assertEqual((ctx.account()[-1]["busy"], ctx.account()[-1]["action"]), (True, "login"))
        with self.assertRaises(Rejected):
            h["account.forgot_password"]({"email": EMAIL})        # busy
        pending.pop()()                                           # the login completes
        self.assertEqual(ctx.account()[-1]["state"], "no_trial")
        h["account.start_trial"]({})
        h["account.logout"]({})                                   # while the trial start is still running
        self.assertEqual(ctx.account()[-1]["state"], "signed_out")
        pending.pop()()                                           # it ends: its result is not shown or kept
        self.assertEqual(ctx.account()[-1]["state"], "signed_out")
        self.assertFalse(svc.signed_in)
        self.assertEqual(fb.trials, {})

    def test_an_action_never_runs_for_a_later_login(self):
        pending = []
        fb, clock, svc, ctx, cmds, h = make_cmds(spawn=pending.append)
        fb.add_user(EMAIL, PASSWORD, verified=True)
        fb.add_user("second@example.com", PASSWORD, verified=True)
        h["account.login"]({"email": EMAIL, "password": PASSWORD})
        pending.pop()()
        h["account.start_trial"]({})                               # queued for the first account...
        queued = pending.pop()
        h["account.logout"]({})
        h["account.login"]({"email": "second@example.com", "password": PASSWORD})
        pending.pop()()                                            # ...the second account signs in
        queued()                                                   # the old action runs only now: dropped
        self.assertEqual(fb.trials, {})
        self.assertEqual(ctx.account()[-1]["state"], "no_trial")

    def test_spawn_failure(self):
        def broken(fn):
            raise RuntimeError("no threads")
        fb, clock, svc, ctx, cmds, h = make_cmds(spawn=broken)
        with self.assertRaises(Rejected):
            h["account.login"]({"email": EMAIL, "password": PASSWORD})
        self.assertFalse(ctx.account()[-1]["busy"])

    def test_restore_is_checked_on_the_first_tick(self):
        store = MemStore()
        fb, clock, svc = make(store)
        verified_user(fb, svc, trial=True)
        ctx = Ctx()
        svc2 = AccountService(FirebaseAccount(fb.endpoints, fb), store, clock)
        cmds = C.AccountCommands(ctx, svc2, spawn=lambda fn: fn(), post=lambda fn: fn(), ticker=Ticker)
        seen = []
        cmds.listeners.append(seen.append)
        cmds.tick()
        self.assertEqual([p["state"] for p in ctx.account()], ["checking", "trial"])
        self.assertEqual([p["state"] for p in seen], ["checking", "trial"])
        self.assertEqual(cmds.entitled(), (True, "trial active"))
        self.assertEqual(cmds.cmd_state({}), "account state sent")
        self.assertEqual(len(ctx.account()), 3)                    # state: always a full push

    def test_farm_start_blocked(self):
        fb, clock, svc, ctx, cmds, h = make_cmds()
        self.assertEqual(cmds.farm_start_blocked(), "account: signed out")
        verified_user(fb, svc)
        self.assertEqual(cmds.farm_start_blocked(), "account: no trial started")
        svc.start_trial()
        self.assertIsNone(cmds.farm_start_blocked())
        advance(fb, clock, E.SYNC_S)
        fb.down = True
        cmds.tick()                                                 # the check fails: no new start, a run keeps grace
        self.assertEqual(cmds.farm_start_blocked(), "account: the account server could not be reached")
        self.assertEqual(cmds.entitled(running=True), (True, "trial active"))
        fb.down = False
        advance(fb, clock, RETRY_S)                                  # the next retry
        cmds.tick()
        self.assertIsNone(cmds.farm_start_blocked())
        advance(fb, clock, E.TRIAL_S)
        cmds.tick()
        self.assertEqual(cmds.farm_start_blocked(), "account: trial expired")


# ================================================================================================ password hygiene
class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


class TestPasswordNeverLeaks(unittest.TestCase):
    def test_password_appears_nowhere(self):
        cap = _Capture()
        cap.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        root = logging.getLogger()
        old = root.level
        root.addHandler(cap); root.setLevel(logging.DEBUG)
        replies, errors = [], []
        store_dir = tempfile.TemporaryDirectory()
        try:
            store = TokenStore(store_dir.name) if sys.platform == "win32" else MemStore()
            fb, clock, svc, ctx, cmds, h = make_cmds(store=store)
            bridge = CommandBridge(None, None, reply=replies.append)
            bridge.extend("account", h)
            bridge.w = object()                                   # the bridge's phase rule (the shell's wiring)
            send = lambda cmd, args: bridge.handle(json.dumps({"id": 1, "cmd": cmd, "args": args}))
            send("account.register", {"email": EMAIL, "password": WEAK})                 # rejected
            send("account.register", {"email": "bad", "password": PASSWORD})             # rejected
            send("account.register", {"email": EMAIL, "password": PASSWORD})
            send("account.logout", {})
            send("account.login", {"email": EMAIL, "password": PASSWORD + "-wrong"})
            fb.down = True
            send("account.login", {"email": EMAIL, "password": PASSWORD})
            fb.down = False
            boom = FirebaseAccount.sign_in

            def buggy(self, email, password):                     # a bug that puts the password in an exception
                raise RuntimeError(f"failed for {email} with {password}")
            with mock.patch.object(FirebaseAccount, "sign_in", buggy):
                send("account.login", {"email": EMAIL, "password": PASSWORD})
            self.assertIs(FirebaseAccount.sign_in, boom)
            send("account.login", {"email": EMAIL, "password": PASSWORD})
            send("account.forgot_password", {"email": EMAIL})
            for code in ("EMAIL_EXISTS", "INTERNAL", "NETWORK"):
                errors.append(C.message(code))
            try:
                svc.sign_in(EMAIL, PASSWORD + "-wrong")
            except AccountError as e:
                errors.append(str(e)); errors.append(repr(e))
            stored = json.dumps(store.load())
        finally:
            root.removeHandler(cap); root.setLevel(old)
            store_dir.cleanup()
        self.assertTrue(any(PASSWORD in r[2] for r in fb.requests))           # the server did receive it
        self.assertTrue(cap.lines and replies and ctx.pushes)
        for where, text in (("log", "\n".join(cap.lines)), ("replies", json.dumps(replies)),
                            ("pushes", json.dumps(ctx.pushes)), ("errors", "\n".join(errors)),
                            ("audit", repr(list(bridge.audit))), ("store", stored),
                            ("snapshot", json.dumps(svc.snapshot()))):
            with self.subTest(where=where):
                self.assertNotIn(PASSWORD, text)
                self.assertNotIn(WEAK, text)
        self.assertNotIn(EMAIL, "\n".join(cap.lines))             # no email in the log either
        self.assertNotIn(EMAIL, json.dumps(replies))
        self.assertIn("RuntimeError", "\n".join(cap.lines))       # the bug is visible, its text is not


# ================================================================================================ configuration, transport
class TestConfig(unittest.TestCase):
    EMU = {config.EMULATOR_ENV: "127.0.0.1:9099,localhost:8085"}

    def test_release_ignores_the_emulator_switch(self):
        self.assertIs(config.endpoints({}), config.PRODUCTION)
        dev = config.endpoints(self.EMU, frozen=False)
        self.assertTrue(dev.emulator)
        self.assertEqual((dev.project, dev.identity), ("demo-msbot", "http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1"))
        self.assertIs(config.endpoints(self.EMU, frozen=True), config.PRODUCTION)
        self.assertIs(config.endpoints(dict(self.EMU, MSBOT_RELEASE="1"), frozen=False), config.PRODUCTION)

    def test_emulator_is_local_and_demo_only(self):
        for v in ("10.0.0.1:9099,127.0.0.1:8085", "example.com:9099,127.0.0.1:8085", "127.0.0.1,127.0.0.1:8085",
                  "127.0.0.1:9099", "127.0.0.1:0,127.0.0.1:8085", "user@127.0.0.1:1,127.0.0.1:2"):
            with self.subTest(v=v), self.assertRaises(ValueError):
                config.endpoints({config.EMULATOR_ENV: v}, frozen=False)
        self.assertTrue(config.emulator_endpoints("[::1]:9099", "127.0.0.2:8085").emulator)
        with self.assertRaises(ValueError):
            config.emulator_endpoints("127.0.0.1:9099", "127.0.0.1:8085", project="maplestorybot-5226d")

    def test_production_configuration(self):
        p = config.PRODUCTION
        self.assertEqual((p.project, p.api_key, p.emulator), ("maplestorybot-5226d", config.WEB_CONFIG["apiKey"], False))
        self.assertEqual(p.origins, {("https", "identitytoolkit.googleapis.com", 443),
                                     ("https", "securetoken.googleapis.com", 443),
                                     ("https", "firestore.googleapis.com", 443)})

    def test_default_service_folders(self):
        with mock.patch("msbot.release.data_root", side_effect=lambda env=None, frozen=None: Path("D:/x")):
            self.assertEqual(C.default_service({}, frozen=False).store.path.parent.name, "account")
            self.assertEqual(C.default_service(self.EMU, frozen=False).store.path.parent.name, "account-emulator")

    def test_transport_refuses_other_hosts(self):
        t = HttpTransport(config.PRODUCTION.origins)
        with mock.patch.object(t._opener, "open", side_effect=AssertionError("connected")):
            for url in ("https://evil.example.com/v1/x", "http://identitytoolkit.googleapis.com/v1/accounts:lookup",
                        "https://identitytoolkit.googleapis.com:8443/v1", "https://user@firestore.googleapis.com/v1",
                        "https://firestore.googleapis.com.evil.com/v1", "file:///C:/x"):
                with self.subTest(url=url), self.assertRaises(NetworkError):
                    t.request("GET", url)

    def test_redirects_are_not_followed(self):
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/redirect":
                    self.send_response(302); self.send_header("Location", "/target"); self.end_headers()
                else:
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(b'{"ok": true}')

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_address[1]
            t = HttpTransport({("http", "127.0.0.1", port)}, timeout=5)
            self.assertEqual(t.request("GET", f"http://127.0.0.1:{port}/target"), (200, {"ok": True}))
            with self.assertRaises(NetworkError):
                t.request("GET", f"http://127.0.0.1:{port}/redirect")
            self.assertEqual(hits, ["/target", "/redirect"])        # the redirect target was never requested
        finally:
            srv.shutdown(); srv.server_close()

    def test_broken_http_answers_are_network_errors(self):
        import socket
        answers = [  # (the answer, the NetworkError's text)
            (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10\r\n{\"a\"", "IncompleteRead"),
            (b"GARBAGE\r\n\r\n", "BadStatusLine"),
            (b"HTTP/1.1 200 OK\r\nX-Long: " + b"a" * 70000 + b"\r\n\r\n{}", "LineTooLong"),
            (b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{\"a\"", "answer is not JSON")]   # cut short
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(4)
        port = srv.getsockname()[1]

        def serve():
            try:
                for raw, _ in answers:
                    conn, _ = srv.accept()
                    with conn:
                        conn.recv(65536)
                        conn.sendall(raw)
            except OSError:
                pass
        th = threading.Thread(target=serve, daemon=True)
        th.start()
        try:
            t = HttpTransport({("http", "127.0.0.1", port)}, timeout=5)
            for _, kind in answers:
                with self.subTest(kind=kind):
                    with self.assertRaises(NetworkError) as e:
                        t.request("GET", f"http://127.0.0.1:{port}/x")
                    self.assertEqual(str(e.exception), kind)
        finally:
            srv.close(); th.join(5)

    def test_error_codes(self):
        from msbot.account.firebase import _code
        self.assertEqual(_code({"error": {"message": "WEAK_PASSWORD : Password should be at least 6 characters"}},
                               400), "WEAK_PASSWORD")
        self.assertEqual(_code({"error": {"message": "Missing or insufficient permissions.",
                                          "status": "PERMISSION_DENIED"}}, 403), "PERMISSION_DENIED")
        self.assertEqual(_code({"error": {"message": f"oops {PASSWORD}"}}, 500), "HTTP_500")
        self.assertEqual(_code([], 502), "HTTP_502")


class TestQtPost(unittest.TestCase):
    def test_post_runs_on_the_main_thread(self):
        try:
            from PySide6.QtCore import QCoreApplication
        except ImportError:
            self.skipTest("PySide6 not installed")
        app = QCoreApplication.instance() or QCoreApplication([])
        post = C._qt_post()
        ran = []
        th = threading.Thread(target=lambda: post(lambda: ran.append(threading.current_thread())))
        th.start(); th.join()
        deadline = time.monotonic() + 2
        while not ran and time.monotonic() < deadline:
            app.processEvents()
        self.assertEqual(ran, [threading.main_thread()])


if __name__ == "__main__":
    unittest.main()
