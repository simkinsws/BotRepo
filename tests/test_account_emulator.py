"""Account and free trial against the Firebase Emulator Suite (Auth + Firestore with firebase/firestore.rules).

Skipped unless the emulators run, i.e. started through (from the repository root):
    firebase\\node_modules\\.bin\\firebase emulators:exec --config firebase/firebase.json --only auth,firestore
        --project demo-msbot "<python> -m unittest tests.test_account_emulator"
which sets FIREBASE_AUTH_EMULATOR_HOST / FIRESTORE_EMULATOR_HOST / GCLOUD_PROJECT. Only a "demo-" project on
loopback hosts is ever contacted (config.emulator_endpoints refuses anything else): no login, no real project.

The emulator's own administrator credential ("Bearer owner", which bypasses the rules like the Firebase Console) is
used only to set up and inspect: roles written "in the Console", the stored startedAt.

Shown here: register, verification by the emulator's oobCodes, sign in, start the trial; a second start refused (no
reset); deleting the account and registering the same address again (another UID, other letter case) finds the same
trial and cannot create or reset it; a trial for another address refused; a client-chosen startedAt refused; update /
delete refused; another user's trial / role unreadable; listing and collection-group queries refused; writing one's
own role refused; an unverified start refused; unauthenticated access refused; expiry by server time (computed 60 min
later, not waited for); token refresh; administrator role. The trial is keyed by the verified email in lower case
(trials/{email}); the role by the UID (roles/{uid})."""
import json
import os
import unittest
import urllib.error
import urllib.request
import uuid
from unittest import mock

from msbot.account import config, entitlement as E
from msbot.account.firebase import AccountError, FirebaseAccount, parse_time
from msbot.account.service import AccountService, message
from msbot.account.transport import HttpTransport

AUTH = os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "")
FS = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
PROJECT = os.environ.get("GCLOUD_PROJECT", "")
RUNNING = bool(AUTH and FS and PROJECT.startswith("demo-"))
PASSWORD = "Emulator-Passw0rd!"
REFUSED = {"PERMISSION_DENIED"}
REFUSED_CREATE = {"PERMISSION_DENIED", "ALREADY_EXISTS", "FAILED_PRECONDITION"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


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


def _http(method, url, body=None, headers=None):
    """Test plumbing to the LOCAL emulators only (their admin endpoints)."""
    assert url.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")), url
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        with e:
            raw = e.read()
        return e.code, json.loads(raw) if raw else {}


@unittest.skipUnless(RUNNING, "the Firebase emulators are not running (see the module text)")
class TestEmulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ep = config.emulator_endpoints(AUTH, FS, PROJECT)
        cls.http = HttpTransport(cls.ep.origins)
        cls.fb = FirebaseAccount(cls.ep, cls.http)
        cls.docs_url = f"{cls.ep.firestore}/{cls.ep.documents}"

    def setUp(self):
        _http("DELETE", f"http://{AUTH}/emulator/v1/projects/{PROJECT}/accounts")
        _http("DELETE", f"http://{FS}/emulator/v1/projects/{PROJECT}/databases/(default)/documents")

    # ---------------------------------------------------------------- helpers
    def owner(self, method, path, body=None):
        """The emulator's administrator credential: bypasses the rules, as the Firebase Console does."""
        return _http(method, f"{self.docs_url}/{path}", body, {"Authorization": "Bearer owner"})

    def as_user(self, method, url_suffix, token=None, body=None):
        h = {"Authorization": f"Bearer {token}"} if token else {}
        return self.http.request(method, f"{self.docs_url}{url_suffix}", json_body=body, headers=h)

    def service(self):
        return AccountService(self.fb, MemStore(), Clock())

    def email(self):
        return f"u{uuid.uuid4().hex[:12]}@example.com"

    def verify(self, email):
        st, codes = _http("GET", f"http://{AUTH}/emulator/v1/projects/{PROJECT}/oobCodes")
        self.assertEqual(st, 200)
        mine = [c for c in codes.get("oobCodes", []) if str(c.get("email")).lower() == email.lower()
                and c.get("requestType") == "VERIFY_EMAIL"]
        self.assertTrue(mine, "no verification email was sent")
        st, _ = _http("POST", f"{self.ep.identity}/accounts:update?key={self.ep.api_key}", {"oobCode": mine[-1]["oobCode"]})
        self.assertEqual(st, 200)

    def verified_user(self, trial=False):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)
        self.verify(email)
        self.assertTrue(svc.check_verified())
        if trial:
            svc.start_trial()
        return svc, email

    def stored_started(self, email):
        st, doc = self.owner("GET", f"trials/{email.lower()}")
        self.assertEqual(st, 200)
        return doc["fields"]["startedAt"]["timestampValue"]

    def commit(self, token, write):
        return self.as_user("POST", ":commit", token, {"writes": [write]})

    def trial_write(self, key, fields=None, transform=True, precondition=True):
        w = {"update": {"name": f"{self.ep.documents}/trials/{key}", "fields": fields or {}}}
        if precondition:
            w["currentDocument"] = {"exists": False}
        if transform:
            w["updateTransforms"] = [{"fieldPath": "startedAt", "setToServerValue": "REQUEST_TIME"}]
        return w

    # ---------------------------------------------------------------- tests
    def test_register_verify_sign_in_start_trial(self):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)
        s = svc.snapshot()
        self.assertEqual((s["state"], s["verified"], s["entitled"]), ("verify_email", False, False))
        self.assertFalse(svc.check_verified())
        self.verify(email)
        self.assertTrue(svc.check_verified())
        self.assertEqual(svc.snapshot()["state"], "no_trial")
        svc.start_trial()
        s = svc.snapshot()
        self.assertEqual((s["state"], s["entitled"]), ("trial", True))
        self.assertTrue(3590 <= s["trial"]["remaining_s"] <= 3600, s["trial"])
        stored = parse_time(self.stored_started(email))
        self.assertEqual(s["trial"]["expires_at"], int(stored + E.TRIAL_S))
        other = self.service()                                  # signing in again: the same trial
        other.sign_in(email, PASSWORD)
        self.assertEqual((other.snapshot()["state"], other._trial), ("trial", stored))

    def test_wrong_password(self):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)
        svc.sign_out()
        with self.assertRaises(AccountError) as e:
            svc.sign_in(email, PASSWORD + "x")
        self.assertEqual(message(e.exception.code), "Wrong email or password.", e.exception.code)

    def test_second_start_refused(self):
        svc, email = self.verified_user(trial=True)
        first = self.stored_started(email)
        with self.assertRaises(AccountError) as e:
            svc.start_trial()
        self.assertEqual(e.exception.code, "TRIAL_EXISTS")
        with self.assertRaises(AccountError) as e:               # the same create again, past the client's check
            self.fb.create_trial(svc._id_token)
        self.assertIn(e.exception.code, REFUSED_CREATE)
        st, _ = self.commit(svc._id_token, self.trial_write(email, precondition=False))   # overwrite = an update
        self.assertEqual(st, 403)
        self.assertEqual(self.stored_started(email), first)

    def test_reregistering_the_same_email_cannot_create_or_reset_the_trial(self):
        a, email = self.verified_user(trial=True)
        first, old_uid = self.stored_started(email), a._uid
        st, _ = _http("POST", f"{self.ep.identity}/accounts:delete?key={self.ep.api_key}", {"idToken": a._id_token})
        self.assertEqual(st, 200)                                 # the account is deleted (the Console disables this)
        b = self.service()
        b.register(email.upper(), PASSWORD)                       # the same address again, other letter case
        self.verify(email)
        self.assertTrue(b.check_verified())
        self.assertNotEqual(b._uid, old_uid)
        s = b.snapshot()
        self.assertEqual((s["state"], b._trial), ("trial", parse_time(first)))      # the SAME trial, not a new one
        with self.assertRaises(AccountError) as e:
            b.start_trial()
        self.assertEqual(e.exception.code, "TRIAL_EXISTS")
        with self.assertRaises(AccountError) as e:                # past the client's check: the server refuses
            self.fb.create_trial(b._id_token)
        self.assertIn(e.exception.code, REFUSED_CREATE)
        for w in (self.trial_write(email.lower(), precondition=False),               # overwrite = an update
                  self.trial_write(email.upper()),                                    # a second key, other case
                  {"delete": f"{self.ep.documents}/trials/{email.lower()}"}):
            st, _ = self.commit(b._id_token, w)
            self.assertEqual(st, 403, w)
        st, _ = self.as_user("PATCH", f"/trials/{email.lower()}", b._id_token,
                             {"fields": {"startedAt": {"timestampValue": "2099-01-01T00:00:00Z"}}})
        self.assertEqual(st, 403)
        self.assertEqual(self.stored_started(email), first)
        st, _ = self.owner("GET", f"trials/{email.upper()}")
        self.assertEqual(st, 404)

    def test_a_trial_for_another_address_is_refused(self):
        a, a_email = self.verified_user()                         # no trial yet
        c, c_email = self.verified_user()
        for w in (self.trial_write(a_email), self.trial_write(a_email.upper())):
            st, _ = self.commit(c._id_token, w)
            self.assertEqual(st, 403, w)
        st, _ = self.as_user("GET", f"/trials/{a_email}", c._id_token)
        self.assertEqual(st, 403)
        st, _ = self.owner("GET", f"trials/{a_email}")
        self.assertEqual(st, 404)
        a.start_trial()                                           # its own address: accepted
        self.assertEqual(a.snapshot()["state"], "trial")
        self.assertEqual(c.snapshot()["state"], "no_trial")

    def test_client_chosen_started_at_refused(self):
        svc, email = self.verified_user()
        tok = svc._id_token
        past = {"startedAt": {"timestampValue": "2020-01-01T00:00:00Z"}}
        for w in (self.trial_write(email, fields=past, transform=False),
                  self.trial_write(email, fields={"x": {"booleanValue": True}}),
                  self.trial_write(email, fields={"startedAt": {"timestampValue": "2099-01-01T00:00:00Z"}},
                                   transform=False)):
            st, ans = self.commit(tok, w)
            self.assertEqual((st, ans.get("error", {}).get("status")), (403, "PERMISSION_DENIED"))
        st, _ = self.owner("GET", f"trials/{email}")
        self.assertEqual(st, 404)
        svc.start_trial()                                       # the server-time create is accepted
        self.assertEqual(svc.snapshot()["state"], "trial")

    def test_update_and_delete_refused(self):
        svc, email = self.verified_user(trial=True)
        tok, first = svc._id_token, self.stored_started(email)
        name = f"{self.ep.documents}/trials/{email}"
        for w in ({"update": {"name": name, "fields": {}}, "currentDocument": {"exists": True},
                   "updateTransforms": [{"fieldPath": "startedAt", "setToServerValue": "REQUEST_TIME"}]},
                  {"update": {"name": name, "fields": {"startedAt": {"timestampValue": "2099-01-01T00:00:00Z"}}}},
                  {"delete": name}):
            st, _ = self.commit(tok, w)
            self.assertEqual(st, 403, w)
        st, _ = self.as_user("PATCH", f"/trials/{email}", tok, {"fields": {"startedAt": {"timestampValue": "2099-01-01T00:00:00Z"}}})
        self.assertEqual(st, 403)
        st, _ = self.as_user("DELETE", f"/trials/{email}", tok)
        self.assertEqual(st, 403)
        self.assertEqual(self.stored_started(email), first)

    def test_other_users_documents_unreadable(self):
        a, a_email = self.verified_user(trial=True)
        self.owner("PATCH", f"roles/{a._uid}", {"fields": {"role": {"stringValue": "admin"}}})
        b, _ = self.verified_user()
        for path in (f"/trials/{a_email}", f"/roles/{a._uid}"):
            st, _ = self.as_user("GET", path, b._id_token)
            self.assertEqual(st, 403, path)
        with self.assertRaises(AccountError) as e:
            self.fb.read_status(a._uid, b._id_token)
        self.assertIn(e.exception.code, REFUSED)
        for coll in ("/trials", "/roles"):                        # listing a collection: refused
            st, _ = self.as_user("GET", coll, b._id_token)
            self.assertEqual(st, 403, coll)
        for coll in ("trials", "roles"):                          # queries, collection group included: refused
            for group in (False, True):
                st, _ = self.as_user("POST", ":runQuery", b._id_token,
                                     {"structuredQuery": {"from": [{"collectionId": coll, "allDescendants": group}]}})
                self.assertEqual(st, 403, (coll, group))

    def test_role_escalation_refused(self):
        svc, email = self.verified_user()
        uid, tok = svc._uid, svc._id_token
        role_doc = f"{self.ep.documents}/roles/{uid}"
        admin = {"role": {"stringValue": "admin"}}
        st, _ = self.commit(tok, {"update": {"name": role_doc, "fields": admin}, "currentDocument": {"exists": False}})
        self.assertEqual(st, 403)
        st, _ = self.as_user("PATCH", f"/roles/{uid}", tok, {"fields": admin})
        self.assertEqual(st, 403)
        self.owner("PATCH", f"roles/{uid}", {"fields": {"role": {"stringValue": "user"}}})     # the Console
        st, _ = self.as_user("PATCH", f"/roles/{uid}", tok, {"fields": admin})
        self.assertEqual(st, 403)
        st, _ = self.as_user("DELETE", f"/roles/{uid}", tok)
        self.assertEqual(st, 403)
        svc.sync()
        self.assertEqual((svc.snapshot()["role"], svc.entitled()), (None, (False, "no trial started")))

    def test_admin_role_from_the_console(self):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)                             # not even verified
        st, _ = self.owner("PATCH", f"roles/{svc._uid}", {"fields": {"role": {"stringValue": "admin"}}})
        self.assertEqual(st, 200)
        svc.sync()
        s = svc.snapshot()
        self.assertEqual((s["state"], s["role"], s["entitled"], s["reason"]), ("admin", "admin", True, "administrator"))

    def test_unverified_start_refused(self):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)
        with self.assertRaises(AccountError) as e:                # the client's own check
            svc.start_trial()
        self.assertEqual(e.exception.code, "NOT_VERIFIED")
        with self.assertRaises(AccountError) as e:                # the backend: no verified email in the token
            self.fb.create_trial(svc._id_token)
        self.assertEqual(e.exception.code, "NOT_VERIFIED")
        st, _ = self.commit(svc._id_token, self.trial_write(email))          # and the server's, past the client
        self.assertEqual(st, 403)
        st, _ = self.as_user("GET", f"/trials/{email}", svc._id_token)       # not even readable while unverified
        self.assertEqual(st, 403)
        st, _ = self.owner("GET", f"trials/{email}")
        self.assertEqual(st, 404)

    def test_unauthenticated_access_refused(self):
        svc, email = self.verified_user(trial=True)
        uid = svc._uid
        st, _ = self.as_user("GET", f"/trials/{email}")
        self.assertEqual(st, 403)
        st, _ = self.as_user("POST", ":batchGet", None, {"documents": [f"{self.ep.documents}/trials/{email}",
                                                                      f"{self.ep.documents}/roles/{uid}"]})
        self.assertEqual(st, 403)
        other = self.service()
        other_email = self.email()
        other.register(other_email, PASSWORD)
        st, _ = self.commit(None, self.trial_write(other_email))
        self.assertEqual(st, 403)
        for coll in ("anything", "users", "trials"):              # no public collection, signed in or not
            st, _ = self.as_user("POST", f"/{coll}?documentId=x{uuid.uuid4().hex[:6]}", svc._id_token,
                                 {"fields": {"a": {"booleanValue": True}}})
            self.assertEqual(st, 403, coll)
            st, _ = self.as_user("GET", f"/{coll}")
            self.assertEqual(st, 403, coll)

    def test_expiry_by_server_time(self):
        svc, email = self.verified_user(trial=True)
        status = self.fb.read_status(svc._uid, svc._id_token)
        self.assertIsNotNone(status.started_at)
        self.assertGreaterEqual(status.server_time, status.started_at)
        self.assertLess(status.server_time - status.started_at, 120)
        base = dict(signed_in=True, verified=True, role=None, trial_started=status.started_at, check_age=1.0,
                    check_failed=False, running=False)
        later = status.started_at + E.TRIAL_S                     # the server's time 60 minutes after startedAt
        self.assertEqual(E.entitled(E.Facts(server_now=later - 1, **base)), (True, "trial active"))
        self.assertEqual(E.entitled(E.Facts(server_now=later, **base)), (False, "trial expired"))
        self.assertEqual(E.entitled(E.Facts(server_now=later, **dict(base, running=True))), (False, "trial expired"))
        # the service, 60 monotonic minutes after its last server answer: expired by the server's time, without
        # waiting (its estimate = the server's readTime + the monotonic time since that request)
        svc.sync()
        anchor_server, anchor_mono = svc._anchor
        svc.clock.t = anchor_mono + (status.started_at + E.TRIAL_S - anchor_server)
        s = svc.snapshot()
        self.assertEqual((s["state"], s["trial"]["remaining_s"], s["entitled"]), ("expired", 0, False))
        self.assertGreaterEqual(svc.facts().server_now, status.started_at + E.TRIAL_S)
        self.assertFalse(svc.entitled(running=True)[0])
        svc.clock.t -= 1.5                                        # 1.5 s before: still running
        self.assertEqual(svc.snapshot()["state"], "trial")

    def test_token_refresh(self):
        svc, email = self.verified_user()
        t = self.fb.refresh(svc._refresh_token)
        self.assertEqual(t.uid, svc._uid)
        self.assertNotEqual(t.id_token, "")
        with self.assertRaises(AccountError) as e:
            self.fb.refresh("not-a-refresh-token")
        self.assertEqual(e.exception.code, "INVALID_REFRESH_TOKEN")
        calls = []
        real = self.fb.refresh
        with mock.patch.object(self.fb, "refresh", side_effect=lambda rt: calls.append(1) or real(rt)):
            svc.sync()                                            # the ID token is still valid: no refresh
            self.assertEqual(calls, [])
            svc.clock.t += 3600                                   # expired by our clock: refreshed first
            svc.sync()
            self.assertEqual(calls, [1])
        self.assertEqual(svc.snapshot()["state"], "no_trial")

    def test_password_reset(self):
        svc, email = self.service(), self.email()
        svc.register(email, PASSWORD)
        svc.sign_out()
        svc.reset_password(email)
        st, codes = _http("GET", f"http://{AUTH}/emulator/v1/projects/{PROJECT}/oobCodes")
        self.assertTrue(any(c.get("email") == email and c.get("requestType") == "PASSWORD_RESET"
                            for c in codes.get("oobCodes", [])))
        svc.clock.t += 61
        svc.reset_password("nobody-" + email)                     # unknown address: the same (silent) result


if __name__ == "__main__":
    unittest.main()
