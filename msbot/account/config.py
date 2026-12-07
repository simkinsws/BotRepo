"""The Firebase project and the endpoints the account service may talk to.

The Web SDK configuration below is PUBLIC: a Firebase web API key identifies the project, it is not a secret (access is
decided by Firebase Authentication and the Firestore rules). Verified on 2026-12-07 with ONE read-only request to the
Identity Toolkit project-config endpoint: the key is valid and belongs to project number 695387486233 (=
messagingSenderId); its authorized domains are localhost, maplestorybot-5226d.firebaseapp.com and
maplestorybot-5226d.web.app.

Endpoints:
- production: Identity Toolkit, Secure Token and Firestore on googleapis.com, HTTPS only. ALWAYS in a release build;
- development only: EMULATOR_ENV = "<auth host:port>,<firestore host:port>" points the service at a local Firebase
  Emulator Suite with the project EMULATOR_PROJECT (a "demo-" project: it can never reach a real one). Loopback hosts
  only. A release build ignores it (msbot.release.is_release), like every other development switch."""
import ipaddress
import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .. import release

# The user's Firebase project (Spark plan). Public values, transcribed from the Firebase console's Web SDK snippet.
WEB_CONFIG = {
    "apiKey": "AIzaSyDPwhIO53vTmvA3QokR9gRJcKtaQQleiCg",
    "authDomain": "maplestorybot-5226d.firebaseapp.com",
    "projectId": "maplestorybot-5226d",
    "storageBucket": "maplestorybot-5226d.firebasestorage.app",
    "messagingSenderId": "695387486233",
    "appId": "1:695387486233:web:3ad93426ea1858a237d288",
}
DATABASE = "(default)"

EMULATOR_ENV = "MSBOT_ACCOUNT_EMULATOR"           # development only, see the module text
EMULATOR_PROJECT = "demo-msbot"
EMULATOR_KEY = "demo-key"                         # the emulators accept any key
_HOSTPORT = re.compile(r"^(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+):(\d{1,5})$")


@dataclass(frozen=True)
class Endpoints:
    identity: str            # .../v1  (accounts:signUp, ...)
    securetoken: str         # .../v1  (token)
    firestore: str           # .../v1  (projects/.../documents)
    project: str
    api_key: str
    emulator: bool = False

    @property
    def documents(self):
        return f"projects/{self.project}/databases/{DATABASE}/documents"

    @property
    def origins(self):
        """(scheme, host, port) of every endpoint: the transport sends nothing anywhere else."""
        out = set()
        for u in (self.identity, self.securetoken, self.firestore):
            s = urlsplit(u)
            out.add((s.scheme, (s.hostname or "").lower(), s.port or (443 if s.scheme == "https" else 80)))
        return frozenset(out)


PRODUCTION = Endpoints(identity="https://identitytoolkit.googleapis.com/v1",
                       securetoken="https://securetoken.googleapis.com/v1",
                       firestore="https://firestore.googleapis.com/v1",
                       project=WEB_CONFIG["projectId"], api_key=WEB_CONFIG["apiKey"])


def _loopback(hostport):
    """'host:port' of a LOCAL emulator, else ValueError."""
    m = _HOSTPORT.match(hostport.strip())
    if not m or not 0 < int(m.group(2)) < 65536:
        raise ValueError("emulator address: host:port")
    host = m.group(1).strip("[]")
    if host.lower() != "localhost":
        try:
            ok = ipaddress.ip_address(host).is_loopback
        except ValueError:                       # a name: only "localhost"
            ok = False
        if not ok:
            raise ValueError("emulator address: a loopback host only")
    return hostport.strip()


def emulator_endpoints(auth, firestore, project=EMULATOR_PROJECT):
    """The Firebase Emulator Suite on this PC (tests and development). The project must be a 'demo-' one."""
    if not project.startswith("demo-"):
        raise ValueError("emulator project: a 'demo-' project only")
    a, f = _loopback(auth), _loopback(firestore)
    return Endpoints(identity=f"http://{a}/identitytoolkit.googleapis.com/v1",
                     securetoken=f"http://{a}/securetoken.googleapis.com/v1",
                     firestore=f"http://{f}/v1", project=project, api_key=EMULATOR_KEY, emulator=True)


def endpoints(env=None, frozen=None):
    """PRODUCTION, or - in development only, when EMULATOR_ENV is set and valid - the local emulators."""
    env = os.environ if env is None else env
    if release.is_release(env, frozen):
        return PRODUCTION                        # a release build never honours an override
    v = env.get(EMULATOR_ENV, "").strip()
    if not v:
        return PRODUCTION
    parts = v.split(",")
    if len(parts) != 2:
        raise ValueError(f"{EMULATOR_ENV}: '<auth host:port>,<firestore host:port>'")
    return emulator_endpoints(parts[0], parts[1])
