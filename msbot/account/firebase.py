"""FirebaseAccount: the Firebase REST calls behind the account service's ONE narrow interface.

    sign_up(email, password) -> Tokens          Identity Toolkit accounts:signUp
    sign_in(email, password) -> Tokens          accounts:signInWithPassword
    send_verification(id_token)                 accounts:sendOobCode VERIFY_EMAIL
    send_password_reset(email)                  accounts:sendOobCode PASSWORD_RESET
    lookup(id_token) -> User                    accounts:lookup (emailVerified from the server)
    refresh(refresh_token) -> Tokens            Secure Token: a new ID token
    read_status(uid, id_token) -> Status        Firestore batchGet roles/{uid} + trials/{email}; its readTime = server
                                                time (the trial only when the token carries a verified email)
    create_trial(id_token) -> (started_at, server_time)
                                                Firestore commit of trials/{email}: currentDocument.exists = false
                                                and startedAt set to the server's REQUEST_TIME (the rules accept
                                                nothing else)

The one-time trial is keyed by the VERIFIED email address (trial_key: the ID token's own email claim, lower case), so
deleting the account and registering the same address again finds the same trial. The key comes from the token sent
with the request (the rules compare exactly that token's claim), never from typed input.

Stateless: the service keeps the tokens. A replacement backend (e.g. the user's own Web API) implements the same
methods with the same results and errors. Errors:
- AccountError(code): the server answered and refused. `code` is Firebase's own code (EMAIL_EXISTS,
  INVALID_LOGIN_CREDENTIALS, TOO_MANY_ATTEMPTS_TRY_LATER, PERMISSION_DENIED, ...), cleaned to [A-Z0-9_];
- transport.NetworkError: no usable answer.
Neither ever contains a password, a token or a request body."""
import base64
import calendar
import json
import re
from dataclasses import dataclass

from .transport import NetworkError

UID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_CODE = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_TS = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?Z$")
ADMIN = "admin"


class AccountError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Tokens:
    uid: str
    email: str | None
    id_token: str
    refresh_token: str
    expires_in: float


@dataclass(frozen=True)
class User:
    uid: str
    email: str | None
    verified: bool


@dataclass(frozen=True)
class Status:
    started_at: float | None      # trials/{email}.startedAt, server epoch seconds; None = no trial (or not readable:
                                  # the token has no verified email)
    role: str | None              # roles/{uid}.role ("admin"), None = no role document
    server_time: float            # Firestore's readTime of this answer (server epoch seconds)


def parse_time(s):
    """An RFC 3339 UTC timestamp as Firestore writes it -> epoch seconds."""
    m = _TS.match(s) if isinstance(s, str) else None
    if not m:
        raise NetworkError("bad timestamp")
    y, mo, d, h, mi, se, frac = m.groups()
    t = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(se), 0, 0, 0))
    return t + (int(frac.ljust(9, "0")) / 1e9 if frac else 0.0)


def claims(id_token):
    """The ID token's payload WITHOUT checking its signature: only used to decide whether a refresh is needed (the
    token's email_verified claim lags behind the account after verification) and for trial_key. Never an access
    decision: the server checks the token and the rules decide."""
    try:
        p = id_token.split(".")[1]
        c = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)).decode("utf-8"))
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def trial_key(id_token):
    """The one-time trial's document id: the token's own email claim in lower case, when the token says it is
    verified (the rules compare exactly this). None without a verified email, or when the address cannot be a
    Firestore document id (then no trial can be read or started)."""
    c = claims(id_token)
    email = c.get("email")
    if c.get("email_verified") is not True or not isinstance(email, str):
        return None
    key = email.lower()
    if not 3 <= len(key) <= 254 or "@" not in key or "/" in key or (key.startswith("__") and key.endswith("__")):
        return None
    return key


def _code(answer, status):
    """Firebase's error code: Identity Toolkit / Secure Token put it first in the message ("WEAK_PASSWORD : ..."),
    Firestore in the status ("PERMISSION_DENIED"). Never the free text."""
    e = answer.get("error") if isinstance(answer, dict) else None
    if isinstance(e, dict):
        for raw in (e.get("message"), e.get("status")):
            head = raw.split(" : ")[0].strip() if isinstance(raw, str) else ""
            if _CODE.fullmatch(head):
                return head
    return f"HTTP_{int(status)}"


def _str(d, k):
    v = d.get(k) if isinstance(d, dict) else None
    if not isinstance(v, str) or not v:
        raise NetworkError("incomplete answer")
    return v


def _seconds(v):
    try:
        return min(max(float(v), 60.0), 86400.0)
    except (TypeError, ValueError):
        return 3600.0


class FirebaseAccount:
    def __init__(self, endpoints, transport):
        self.ep, self.http = endpoints, transport

    # ------------------------------------------------------------ plumbing
    def _call(self, method, url, **kw):
        status, answer = self.http.request(method, url, **kw)
        if not 200 <= status < 300:
            raise AccountError(_code(answer, status))
        return answer

    def _identity(self, name, body):
        return self._call("POST", f"{self.ep.identity}/accounts:{name}?key={self.ep.api_key}", json_body=body)

    def _doc(self, collection, uid):
        if not isinstance(uid, str) or not UID.match(uid):
            raise AccountError("BAD_UID")
        return f"{self.ep.documents}/{collection}/{uid}"

    @staticmethod
    def _bearer(id_token):
        return {"Authorization": f"Bearer {id_token}"}

    @staticmethod
    def _tokens(a, email=None):
        uid = _str(a, "localId")
        if not UID.match(uid):
            raise NetworkError("bad uid")
        return Tokens(uid=uid, email=a.get("email") if isinstance(a.get("email"), str) else email,
                      id_token=_str(a, "idToken"), refresh_token=_str(a, "refreshToken"),
                      expires_in=_seconds(a.get("expiresIn")))

    # ------------------------------------------------------------ the interface
    def sign_up(self, email, password):
        return self._tokens(self._identity("signUp", {"email": email, "password": password,
                                                      "returnSecureToken": True}), email)

    def sign_in(self, email, password):
        return self._tokens(self._identity("signInWithPassword", {"email": email, "password": password,
                                                                  "returnSecureToken": True}), email)

    def send_verification(self, id_token):
        self._identity("sendOobCode", {"requestType": "VERIFY_EMAIL", "idToken": id_token})

    def send_password_reset(self, email):
        self._identity("sendOobCode", {"requestType": "PASSWORD_RESET", "email": email})

    def lookup(self, id_token):
        a = self._identity("lookup", {"idToken": id_token})
        users = a.get("users") if isinstance(a, dict) else None
        if not isinstance(users, list) or len(users) != 1 or not isinstance(users[0], dict):
            raise AccountError("USER_NOT_FOUND")
        u = users[0]
        if u.get("disabled") is True:
            raise AccountError("USER_DISABLED")
        return User(uid=_str(u, "localId"), email=u.get("email") if isinstance(u.get("email"), str) else None,
                    verified=u.get("emailVerified") is True)

    def refresh(self, refresh_token):
        a = self._call("POST", f"{self.ep.securetoken}/token?key={self.ep.api_key}",
                       form={"grant_type": "refresh_token", "refresh_token": refresh_token})
        uid = _str(a, "user_id")
        if not UID.match(uid):
            raise NetworkError("bad uid")
        return Tokens(uid=uid, email=None, id_token=_str(a, "id_token"), refresh_token=_str(a, "refresh_token"),
                      expires_in=_seconds(a.get("expires_in")))

    def _trial_doc(self, id_token):
        key = trial_key(id_token)
        return f"{self.ep.documents}/trials/{key}" if key is not None else None

    def read_status(self, uid, id_token):
        role, trial = self._doc("roles", uid), self._trial_doc(id_token)
        docs = [role] if trial is None else [role, trial]
        a = self._call("POST", f"{self.ep.firestore}/{self.ep.documents}:batchGet", headers=self._bearer(id_token),
                       json_body={"documents": docs})
        if not isinstance(a, list):
            raise NetworkError("bad answer")
        found, times = {}, []
        for item in a:
            if not isinstance(item, dict) or "readTime" not in item:
                continue
            times.append(parse_time(item["readTime"]))
            doc = item.get("found")
            if isinstance(doc, dict) and isinstance(doc.get("name"), str):
                found[doc["name"]] = doc.get("fields") if isinstance(doc.get("fields"), dict) else {}
        if len(times) != len(docs):
            raise NetworkError("incomplete answer")
        started = None
        if trial is not None and trial in found:
            ts = found[trial].get("startedAt")
            if not isinstance(ts, dict) or "timestampValue" not in ts:
                raise NetworkError("trial without startedAt")
            started = parse_time(ts["timestampValue"])
        r = found.get(role, {}).get("role") if role in found else None
        role_value = r.get("stringValue") if isinstance(r, dict) else None
        return Status(started_at=started, role=ADMIN if role_value == ADMIN else None, server_time=max(times))

    def create_trial(self, id_token):
        name = self._trial_doc(id_token)
        if name is None:                         # no verified email in this token: the rules would refuse it anyway
            raise AccountError("NOT_VERIFIED" if claims(id_token).get("email_verified") is not True else "BAD_EMAIL")
        a = self._call("POST", f"{self.ep.firestore}/{self.ep.documents}:commit", headers=self._bearer(id_token),
                       json_body={"writes": [{"update": {"name": name, "fields": {}},
                                              "currentDocument": {"exists": False},
                                              "updateTransforms": [{"fieldPath": "startedAt",
                                                                    "setToServerValue": "REQUEST_TIME"}]}]})
        try:
            started = parse_time(a["writeResults"][0]["transformResults"][0]["timestampValue"])
            server = parse_time(a["commitTime"])
        except (KeyError, IndexError, TypeError):
            raise NetworkError("incomplete answer") from None
        return started, server
