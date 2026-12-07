"""Account and free trial (V1, user-approved 2026-12-07): Firebase Authentication (email / password) and a one-time
60-minute trial, with an administrator role. Firebase lives ONLY in this package, behind one narrow interface, so it
can later be replaced (e.g. by the user's own Web API) without touching the rest of the program.

Modules:
- config.py       the PUBLIC Firebase project configuration and the endpoints (a development-only emulator switch,
                  never honoured in a release build);
- transport.py    HTTPS with the standard library (urllib): only the configured hosts, no redirects, no proxies of our
                  own, bounded responses;
- firebase.py     FirebaseAccount: the REST calls (Identity Toolkit, Secure Token, Firestore). The narrow interface:
                  sign_up / sign_in / send_verification / send_password_reset / lookup / refresh / read_status /
                  create_trial. Stateless;
- store.py        the persistent login: ONLY the refresh token, uid and email, encrypted with Windows DPAPI (current
                  user) in data_root()/account. A missing, corrupt or undecryptable file = signed out;
- entitlement.py  entitled(facts) -> (allowed, reason): pure, fail closed;
- service.py      AccountService: the state of this program's account (thread-safe; blocking network calls);
- commands.py     the bridge commands "account.*" and the "account" channel for the React screens.

Rules (user requirements):
- the trial is server-authoritative and one-time per VERIFIED email address: Firestore trials/{email}.startedAt is
  written ONCE with the server's REQUEST_TIME (firebase/firestore.rules); remaining time = startedAt + 60 min minus
  SERVER time, taken from Firestore's own responses and carried forward with time.monotonic - never the local wall
  clock;
- roles/{uid} {role: "admin"} is written only in the Firebase Console; the client can only read its own;
- no password is ever stored, logged, put in a reply, a push or an exception message;
- network or Firebase failures never give NEW access; a running session may continue at most GRACE_S after its last
  successful server check, and never past the expiry computed from the last server time."""
