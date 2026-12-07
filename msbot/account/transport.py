"""HTTP for the account service, standard library only (urllib).

- Only the configured origins (scheme, host, port; config.Endpoints.origins) are contacted: anything else is refused
  before a connection is made. Redirects are never followed (a redirect would be the only way for another host to
  answer). HTTPS uses the default, certificate-verifying TLS context.
- Answers are bounded (MAX_BYTES) and must be JSON.
- Errors never carry a request body: NetworkError says only what kind of failure it was."""
import http.client
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

MAX_BYTES = 1 << 20
TIMEOUT_S = 15.0
USER_AGENT = "MSFarmBot-account/1"


class NetworkError(Exception):
    """No usable answer from the server (no connection, timeout, a redirect, a broken HTTP answer such as
    IncompleteRead / BadStatusLine / LineTooLong, not JSON)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                              # -> the 3xx is returned as an HTTPError, never followed


class HttpTransport:
    def __init__(self, origins, timeout=TIMEOUT_S):
        self.origins = frozenset(origins)
        self.timeout = timeout
        self._opener = urllib.request.build_opener(
            _NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def allowed(self, url):
        s = urllib.parse.urlsplit(url)
        try:
            port = s.port or (443 if s.scheme == "https" else 80)
        except ValueError:
            return False
        return (s.scheme, (s.hostname or "").lower(), port) in self.origins and not s.username and not s.password

    def request(self, method, url, json_body=None, form=None, headers=None):
        """(status, parsed JSON) for any HTTP answer; NetworkError when there is no usable one."""
        if not self.allowed(url):
            raise NetworkError("host not allowed")
        h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8"); h["Content-Type"] = "application/json"
        elif form is not None:
            data = urllib.parse.urlencode(form).encode("ascii"); h["Content-Type"] = "application/x-www-form-urlencoded"
        h.update(headers or {})
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                status, body = r.status, r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            status = e.code
            try:
                body = e.read(MAX_BYTES + 1)
            except Exception:
                body = b""
            finally:
                e.close()
            if 300 <= status < 400:
                raise NetworkError("redirect refused") from None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            raise NetworkError(type(e).__name__) from None             # no connection, TLS, timeout, a broken answer
        if len(body) > MAX_BYTES:
            raise NetworkError("answer too large")
        try:
            parsed = json.loads(body.decode("utf-8")) if body else {}
        except ValueError:
            if 200 <= status < 300:
                raise NetworkError("answer is not JSON") from None
            parsed = {}
        return status, parsed
