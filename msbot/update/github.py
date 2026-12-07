"""The update source of an installed build: the GitHub Releases of the publisher's release repository (V1 Auto Update,
F-14 / M9; 2026-12-07). The ONLY module of msbot.update with network code: tests.test_update_flow.NoNetworkCode
allows it here alone and pins that no other module of msbot.update imports it, so the core and the launcher (which
imports msbot.update.startup) carry no network code. Standard library only (urllib, http.client, ssl). Imported by the
application's update commands (msbot.ui.update_commands) only, and used only by an installed build.

TRUST NEVER COMES FROM HERE. The core checks every byte (msbot.update.updater): the manifest's ECDSA P-256 signature
against the keys built into the application BEFORE its payload is parsed, then the package's exact size and SHA-256
from that signed manifest. Hash-only is refused by the core, whatever this source returns. This module only fetches,
and refuses early what can never be right:
  - https only, port 443, no user name or password in any URL, printable ASCII only;
  - hosts (ALLOWED_HOSTS): github.com for the release URLs, then GitHub's release-asset download hosts. A redirect to
    any other host is refused BEFORE it is followed, and the final URL is checked again;
  - TLS verified: ssl.create_default_context() (the certificate chain against the Windows certificate store, and the
    host name), TLS 1.2 or newer;
  - at most MAX_REDIRECTS redirects; a socket timeout of TIMEOUT_S for every connect and read; a total deadline for the
    manifest (MANIFEST_DEADLINE_S) and for the package (PACKAGE_DEADLINE_S), counted from before the request (connects
    and redirects included) and checked before every read of the body;
  - bounded sizes: the body of a redirect is never read (it is closed before the redirect is followed, so urllib's
    redirect handling reads nothing from it); the final response's body by the core's limit for the manifest (at most
    limit + 1 bytes are read, so more is detected) and by its signed size for the package (the core reads at most
    size + 1 bytes); the final response's Content-Length above that limit is refused before its body is read;
  - HTTP status 200 only, and no content encoding (the bytes read are the file's bytes);
  - no credentials, token or cookie is sent and nothing is kept between requests (a new opener per file, no cookie
    handler); one GET per file; nothing is written here (the core stages the package).
The system's proxy settings are honoured (urllib's ProxyHandler: the environment, then the Windows settings); TLS still
runs end to end with the GitHub host (a CONNECT tunnel), so a proxy cannot change a byte unnoticed.

URLs (the latest published release of REPOSITORY; release_build/PUBLISHING.md):
  manifest  https://github.com/<REPOSITORY>/releases/latest/download/update-manifest.json
  package   https://github.com/<REPOSITORY>/releases/latest/download/<package>     (the name from the verified manifest)
GitHub answers 302 to /<REPOSITORY>/releases/download/<tag>/<name>, then 302 to its asset host. MEASURED 2026-12-07 by
HEAD requests on another project's public release asset: github.com -> github.com -> release-assets.githubusercontent.com.
objects.githubusercontent.com is GitHub's earlier asset host and stays allowed. If the latest release changes between
the check and the download, the core reads a different manifest, the user's confirmation no longer matches it, and
nothing is staged (msbot.ui.update_commands: state "failed", code "changed").

Not verified here: a real download from the publisher's repository (none is published; tests use a fake opener), the
certificate store of a customer's PC, and proxies."""
import http.client
import re
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .errors import ManifestError, PackageError
from .manifest import MAX_PACKAGE_BYTES, valid_package_name
from .source import MANIFEST_NAME, UpdateSource

REPOSITORY = "simkinsws/MapleStoryBot-Releases"
BASE_URL = f"https://github.com/{REPOSITORY}/releases/latest/download/"
ALLOWED_HOSTS = frozenset({"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"})
MAX_REDIRECTS = 5
TIMEOUT_S = 20.0                          # every connect and every read (urllib's socket timeout)
MANIFEST_DEADLINE_S = 60.0
PACKAGE_DEADLINE_S = 2 * 60 * 60.0        # PROVISIONAL: a slow connection still finishes; TIMEOUT_S catches a stall
USER_AGENT = "MSFarmBot-Updater"
REASON_MAX = 200
_URL = re.compile(r"[!-~]+")              # printable ASCII without space


def allowed_url(url):
    """True only for an https URL to one of ALLOWED_HOSTS on port 443, without user name or password."""
    if not isinstance(url, str) or not _URL.fullmatch(url) or "\\" in url:
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS and port in (None, 443)
            and parts.username is None and parts.password is None and "@" not in parts.netloc)


def _host(url):
    """The host of a URL for a message (never the path or query: an asset URL carries a temporary signature)."""
    try:
        return urlsplit(str(url)).hostname or "?"
    except ValueError:
        return "?"


def _reason(e):
    reason = getattr(e, "reason", None) or e
    return (str(reason) or type(reason).__name__)[:REASON_MAX]


class RedirectRefused(urllib.error.URLError):
    """A redirect to a URL that allowed_url refuses: not followed."""


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    """urllib's redirect handling, limited to MAX_REDIRECTS and to allowed_url targets (checked before following). The
    redirect's body is closed here, unread, in both cases: urllib's http_error_302 reads the whole body (no bound)
    before it follows a redirect, and a closed http.client.HTTPResponse reads as b""."""
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            fp.close()
        except Exception:
            pass
        if not allowed_url(newurl):
            raise RedirectRefused(f"a redirect to {_host(newurl)} was refused (GitHub's hosts only)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def tls_context():
    """Certificate and host-name verification (the defaults of create_default_context, asserted), TLS 1.2 or newer."""
    context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise ssl.SSLError("TLS verification is not on")
    return context


def default_opener():
    """A new opener for one file: https only (no http, file, ftp or data handler), the system proxy, GitHub-only
    redirects, errors as HTTPError, no cookie or credential handler."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.UnknownHandler(),
                    urllib.request.HTTPDefaultErrorHandler(), GitHubRedirects(), urllib.request.HTTPErrorProcessor(),
                    urllib.request.HTTPSHandler(context=tls_context())):
        opener.add_handler(handler)
    return opener


class _Body:
    """A response body for the core: every read is bounded by the caller and checked against the deadline; every
    failure is `error` (ManifestError or PackageError)."""

    def __init__(self, response, deadline, error, clock):
        self._response, self._deadline, self._error, self._clock = response, deadline, error, clock

    def read(self, n):
        if type(n) is not int or n < 0:
            raise self._error("only bounded reads are allowed")
        if self._clock() > self._deadline:
            raise self._error("the download took too long")
        try:
            return self._response.read1(n)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise self._error(f"the download failed ({_reason(e)})") from e

    def close(self):
        try:
            self._response.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class GitHubReleasesSource(UpdateSource):
    """The latest published release of REPOSITORY (module docstring). `opener` and `clock` are for tests only (a fake
    opener: nothing is fetched); production makes a new default_opener() for every file."""

    def __init__(self, base_url=BASE_URL, *, opener=None, clock=time.monotonic):
        if not allowed_url(base_url) or not base_url.endswith("/") or "?" in base_url or "#" in base_url:
            raise ValueError("the update source must be an https URL folder on GitHub")
        self.base_url = base_url
        self._opener = opener
        self._clock = clock

    def _get(self, name, error, limit, deadline):
        what = "the update information" if error is ManifestError else "the update package"
        try:
            opener = self._opener if self._opener is not None else default_opener()
            request = urllib.request.Request(self.base_url + name, method="GET", headers={
                "User-Agent": USER_AGENT, "Accept": "application/octet-stream", "Accept-Encoding": "identity"})
            response = opener.open(request, timeout=TIMEOUT_S)
        except RedirectRefused as e:
            raise error(f"{what} was refused: {_reason(e)}") from e
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404:
                raise error(f"{what} is not published on GitHub (HTTP 404)") from e
            raise error(f"GitHub answered HTTP {e.code} for {what}") from e
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise error(f"GitHub could not be reached ({_reason(e)})") from e
        body = _Body(response, deadline, error, self._clock)
        try:
            final = getattr(response, "url", None)
            if not allowed_url(final):
                raise error(f"{what} came from {_host(final)}, not from GitHub: refused")
            if getattr(response, "status", None) != 200:
                raise error(f"GitHub answered HTTP {getattr(response, 'status', '?')} for {what}")
            headers = response.headers
            encoding = (headers.get("Content-Encoding") or "identity").strip().lower()
            if encoding != "identity":
                raise error(f"{what} came with a content encoding ({encoding[:40]}): refused")
            length = headers.get("Content-Length")
            if length is not None:
                length = length.strip()
                if not length.isdigit() or not length.isascii():
                    raise error(f"{what} has an invalid length")
                if int(length) > limit:
                    raise error(f"{what} is larger than {limit} bytes")
        except BaseException:
            body.close()
            raise
        return body

    def read_manifest(self, limit):
        deadline = self._clock() + MANIFEST_DEADLINE_S
        data = bytearray()
        with self._get(MANIFEST_NAME, ManifestError, limit, deadline) as body:
            while len(data) <= limit:
                chunk = body.read(limit + 1 - len(data))
                if not chunk:
                    break
                data += chunk
        if len(data) > limit:
            raise ManifestError(f"the manifest is larger than {limit} bytes")
        return bytes(data)

    def open_package(self, name):
        if not valid_package_name(name):
            raise PackageError(f"unsafe package file name {name!r}")
        deadline = self._clock() + PACKAGE_DEADLINE_S
        return self._get(name, PackageError, MAX_PACKAGE_BYTES, deadline)
