"""The installed build's update source, GitHub Releases (msbot/update/github.py; V1 Auto Update, F-14 / M9) - OFFLINE.

NOTHING IS FETCHED: urllib's real opener machinery (redirects, error processing) runs with a fake HTTPS handler that
serves canned answers, or the source gets a fake opener. The keys are ephemeral CNG test keys (tests.update_helpers),
passed explicitly; the built-in list (the owner's public key only) is not used here. No network, no game, no input."""
import email.message
import hashlib
import io
import ssl
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import urllib.response
from pathlib import Path
from unittest import mock

from msbot.update import github as G
from msbot.update.errors import ManifestError, PackageError
from msbot.update.manifest import MAX_MANIFEST_BYTES, MAX_PACKAGE_BYTES, Manifest, encode_manifest
from msbot.update.source import MANIFEST_NAME
from msbot.update.updater import STAGED, Updater

REPO = "https://github.com/simkinsws/MapleStoryBot-Releases/releases"
ASSET = "https://release-assets.githubusercontent.com/github-production-release-asset/1/abc?sig=secret&exp=1"


def answer(code=200, body=b"", headers=None, url=None):
    return {"code": code, "body": body, "headers": dict(headers or {}), "url": url}


class Body(io.BytesIO):
    """A response body like http.client.HTTPResponse's: once closed it reads as b"". `unreadable`: any read while it is
    open is a test failure (a redirect's body must never be read; GitHubRedirects closes it unread)."""

    def __init__(self, data=b"", unreadable=False):
        super().__init__(data)
        self.unreadable = unreadable

    def _check(self):
        if not self.closed and self.unreadable:
            raise AssertionError("a redirect's body was read")
        return not self.closed

    def read(self, *a):
        return super().read(*a) if self._check() else b""

    def read1(self, *a):
        return super().read1(*a) if self._check() else b""


REDIRECTS = (301, 302, 303, 307, 308)


class FakeHTTPS(urllib.request.BaseHandler):
    """Stands in for urllib's HTTPSHandler inside the REAL opener: serves `routes` {url: answer}; records every request
    and every body served (`bodies`). An unknown URL is a test failure (nothing is ever fetched)."""

    def __init__(self, routes, seen, bodies=None):
        self.routes, self.seen, self.bodies = routes, seen, bodies if bodies is not None else []

    def https_open(self, req):
        self.seen.append((req.full_url, dict(req.header_items()), req.timeout))
        if req.full_url not in self.routes:
            raise AssertionError(f"unexpected request to {req.full_url}")
        a = self.routes[req.full_url]
        msg = email.message.Message()
        for k, v in a["headers"].items():
            msg[k] = v
        body = Body(a["body"], unreadable=a["code"] in REDIRECTS)
        self.bodies.append((req.full_url, body))
        r = urllib.response.addinfourl(body, msg, req.full_url, a["code"])
        r.msg = "OK" if a["code"] == 200 else "Redirect or error"       # as urllib's HTTPSHandler sets it
        return r


class OpenerCase(unittest.TestCase):
    def setUp(self):
        self.routes, self.seen, self.bodies = {}, [], []
        real_proxy = urllib.request.ProxyHandler
        for name, fake in (("HTTPSHandler", lambda context: FakeHTTPS(self.routes, self.seen, self.bodies)),
                           ("ProxyHandler", lambda: real_proxy({}))):          # no proxy from this PC's settings
            p = mock.patch.object(urllib.request, name, fake)
            p.start(); self.addCleanup(p.stop)

    def redirect(self, url, to, code=302, body=b""):
        self.routes[url] = answer(code, body, headers={"Location": to})

    def serve(self, name, body, tag="v1.0.1", headers=None):
        """GitHub's measured chain: latest/download -> download/<tag> -> the asset host."""
        latest, tagged = f"{REPO}/latest/download/{name}", f"{REPO}/download/{tag}/{name}"
        self.redirect(latest, tagged)
        self.redirect(tagged, ASSET + "&n=" + name)
        self.routes[ASSET + "&n=" + name] = answer(200, body, dict({"Content-Length": str(len(body))}, **(headers or {})))

    def urls(self):
        return [u for u, _h, _t in self.seen]


class TestUrls(unittest.TestCase):
    def test_only_https_to_githubs_hosts(self):
        for url in ("https://github.com/x", "https://GitHub.com/x", "https://github.com:443/x",
                    "https://release-assets.githubusercontent.com/a?b=c", "https://objects.githubusercontent.com/a"):
            self.assertTrue(G.allowed_url(url), url)
        for url in ("http://github.com/x", "https://github.com:8443/x", "https://user@github.com/x",
                    "https://user:pw@github.com/x", "https://github.com.evil.example/x", "https://evil.example/x",
                    "https://raw.githubusercontent.com/x", "https://api.github.com/x", "ftp://github.com/x",
                    "file:///C:/x", "https://github.com/ x", "https://github.com/\\x", "https://github.com/\u00e9",
                    "https://github.com./x", "https://[::1]/x", "https://github.com:x/", "", None, 1, "//github.com/x"):
            self.assertFalse(G.allowed_url(url), url)

    def test_the_source_is_the_publishers_latest_release(self):
        self.assertEqual(G.BASE_URL, "https://github.com/simkinsws/MapleStoryBot-Releases/releases/latest/download/")
        self.assertEqual(G.GitHubReleasesSource().base_url, G.BASE_URL)
        for bad in ("http://github.com/x/", "https://evil.example/x/", "https://github.com/x", "https://github.com/x/?a/"):
            with self.assertRaises(ValueError):
                G.GitHubReleasesSource(bad)

    def test_tls_is_verified(self):
        c = G.tls_context()
        self.assertEqual((c.verify_mode, c.check_hostname), (ssl.CERT_REQUIRED, True))
        self.assertGreaterEqual(c.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_the_opener_has_https_only_and_no_state(self):
        o = G.default_opener()
        kinds = {type(h) for h in o.handlers}
        self.assertIn(urllib.request.HTTPSHandler, kinds)
        self.assertIn(G.GitHubRedirects, kinds)
        self.assertNotIn(urllib.request.HTTPRedirectHandler, kinds)
        for banned in (urllib.request.HTTPHandler, urllib.request.FileHandler, urllib.request.FTPHandler,
                       urllib.request.DataHandler, urllib.request.HTTPCookieProcessor,
                       urllib.request.HTTPBasicAuthHandler, urllib.request.HTTPDigestAuthHandler):
            self.assertFalse([h for h in o.handlers if isinstance(h, banned)], banned)
        https = next(h for h in o.handlers if isinstance(h, urllib.request.HTTPSHandler))
        self.assertEqual(https._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(https._context.check_hostname)
        self.assertEqual(G.GitHubRedirects.max_redirections, G.MAX_REDIRECTS)

    def test_a_redirect_elsewhere_is_refused_before_it_is_followed(self):
        h = G.GitHubRedirects()
        req = urllib.request.Request(G.BASE_URL + MANIFEST_NAME)
        fp = Body(b"x" * 1000, unreadable=True)                  # a redirect's body: never read, closed
        ok = h.redirect_request(req, fp, 302, "Found", {}, ASSET)
        self.assertEqual(ok.full_url, ASSET)
        self.assertTrue(fp.closed)
        for to in ("https://evil.example/x", "http://github.com/x", "https://github.com:8443/x"):
            fp = Body(b"x" * 1000, unreadable=True)
            with self.assertRaisesRegex(G.RedirectRefused, "refused"):
                h.redirect_request(req, fp, 302, "Found", {}, to)
            self.assertTrue(fp.closed)


class TestThroughTheRealOpener(OpenerCase):
    def test_the_manifest_follows_githubs_redirect_chain(self):
        self.serve(MANIFEST_NAME, b"{manifest}")
        self.assertEqual(G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES), b"{manifest}")
        self.assertEqual(self.urls(), [f"{REPO}/latest/download/{MANIFEST_NAME}",
                                       f"{REPO}/download/v1.0.1/{MANIFEST_NAME}", ASSET + "&n=" + MANIFEST_NAME])
        for _url, headers, timeout in self.seen:
            names = {k.lower() for k in headers}
            self.assertEqual(timeout, G.TIMEOUT_S)
            self.assertFalse(names & {"authorization", "cookie", "proxy-authorization"}, headers)
            self.assertEqual(headers.get("User-agent"), G.USER_AGENT)
            self.assertEqual(headers.get("Accept-encoding"), "identity")

    def test_a_redirect_off_github_is_never_requested(self):
        for to in ("https://evil.example/m", "http://github.com/m", "https://user@github.com/m"):
            with self.subTest(to=to):
                self.seen.clear()
                self.redirect(f"{REPO}/latest/download/{MANIFEST_NAME}", f"{REPO}/download/v1/{MANIFEST_NAME}")
                self.redirect(f"{REPO}/download/v1/{MANIFEST_NAME}", to)
                with self.assertRaisesRegex(ManifestError, "refused"):
                    G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES)
                self.assertNotIn(to, self.urls())
                self.assertEqual(len(self.seen), 2)

    def test_a_redirects_body_is_never_read(self):
        """urllib's http_error_302 reads a followed redirect's whole body, unbounded; it is closed unread first."""
        latest, tagged = f"{REPO}/latest/download/{MANIFEST_NAME}", f"{REPO}/download/v1.0.1/{MANIFEST_NAME}"
        self.redirect(latest, tagged, body=b"r" * 100_000)
        self.redirect(tagged, ASSET, body=b"r" * 100_000)
        self.routes[ASSET] = answer(200, b"{manifest}", {"Content-Length": "10"})
        self.assertEqual(G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES), b"{manifest}")
        redirects = [b for u, b in self.bodies if u != ASSET]
        self.assertEqual(len(redirects), 2)
        for b in redirects:                                      # unreadable while open: a read would have failed
            self.assertTrue(b.closed)

    def test_too_many_redirects_are_refused(self):
        urls = [f"https://github.com/r/{i}" for i in range(G.MAX_REDIRECTS + 2)]
        self.redirect(G.BASE_URL + MANIFEST_NAME, urls[0])
        for a, b in zip(urls, urls[1:]):
            self.redirect(a, b)
        self.routes[urls[-1]] = answer(200, b"x")
        with self.assertRaises(ManifestError):
            G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES)
        self.assertLessEqual(len(self.seen), G.MAX_REDIRECTS + 1)

    def test_http_errors_are_manifest_or_package_errors(self):
        self.routes[G.BASE_URL + MANIFEST_NAME] = answer(404)
        with self.assertRaisesRegex(ManifestError, "not published"):
            G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES)
        self.routes[G.BASE_URL + "MSFarmBot-1.0.1.zip"] = answer(503)
        with self.assertRaisesRegex(PackageError, "HTTP 503"):
            G.GitHubReleasesSource().open_package("MSFarmBot-1.0.1.zip")

    def test_the_asset_url_is_never_in_a_message(self):
        self.redirect(G.BASE_URL + MANIFEST_NAME, ASSET)
        self.routes[ASSET] = answer(200, b"x" * 10, {"Content-Length": str(MAX_MANIFEST_BYTES + 1)})
        with self.assertRaises(ManifestError) as cm:
            G.GitHubReleasesSource().read_manifest(MAX_MANIFEST_BYTES)
        self.assertNotIn("secret", str(cm.exception))


class FakeResponse:
    def __init__(self, body=b"", status=200, url=G.BASE_URL + MANIFEST_NAME, headers=None, fail=None):
        self.body, self.status, self.url, self.fail = io.BytesIO(body), status, url, fail
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.closed, self.reads = False, []

    def read1(self, n):
        self.reads.append(n)
        if self.fail:
            raise self.fail
        return self.body.read(min(n, 7))                        # short reads, as a socket gives them

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, result):
        self.result, self.requests = result, []

    def open(self, request, timeout):
        self.requests.append((request.full_url, timeout))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class TestBounds(unittest.TestCase):
    def source(self, result, clock=None):
        self.opener = FakeOpener(result)
        return G.GitHubReleasesSource(opener=self.opener, **({"clock": clock} if clock else {}))

    def test_the_manifest_is_read_to_its_limit_plus_one(self):
        r = FakeResponse(b"a" * 50)
        self.assertEqual(self.source(r).read_manifest(50), b"a" * 50)
        self.assertTrue(r.closed)
        r = FakeResponse(b"a" * 500)                                  # no Content-Length: the body decides
        with self.assertRaisesRegex(ManifestError, "larger than 50"):
            self.source(r).read_manifest(50)
        self.assertEqual(r.body.tell(), 51)                           # never more than limit + 1 bytes
        self.assertTrue(r.closed)
        r = FakeResponse(b"a", headers={"Content-Length": "51"})
        with self.assertRaisesRegex(ManifestError, "larger than 50"):
            self.source(r).read_manifest(50)
        self.assertEqual(r.reads, [])                                 # refused before the body
        self.assertTrue(r.closed)

    def test_the_answer_must_be_200_identity_from_github(self):
        for r, why in ((FakeResponse(b"x", url="https://evil.example/m"), "not from GitHub"),
                       (FakeResponse(b"x", url=None), "not from GitHub"),
                       (FakeResponse(b"x", status=206), "HTTP 206"),
                       (FakeResponse(b"x", headers={"Content-Encoding": "gzip"}), "content encoding"),
                       (FakeResponse(b"x", headers={"Content-Length": "-1"}), "invalid length"),
                       (FakeResponse(b"x", headers={"Content-Length": "1e3"}), "invalid length")):
            with self.subTest(why=why):
                with self.assertRaisesRegex(ManifestError, why):
                    self.source(r).read_manifest(100)
                self.assertTrue(r.closed)

    def test_network_failures_are_refusals(self):
        for exc, why in ((urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed")),
                          "certificate verify failed"),
                         (urllib.error.URLError(OSError("getaddrinfo failed")), "could not be reached"),
                         (TimeoutError("timed out"), "timed out"),
                         (G.RedirectRefused("a redirect to evil.example was refused"), "refused")):
            with self.subTest(why=why):
                with self.assertRaisesRegex(ManifestError, why):
                    self.source(exc).read_manifest(100)
                with self.assertRaisesRegex(PackageError, why):
                    self.source(exc).open_package("MSFarmBot-1.0.1.zip")

    def test_a_failed_or_slow_body_read_is_a_package_error(self):
        body = self.source(FakeResponse(fail=ConnectionResetError("reset"))).open_package("MSFarmBot-1.0.1.zip")
        with self.assertRaisesRegex(PackageError, "download failed"):
            body.read(10)
        now = [0.0]
        body = self.source(FakeResponse(b"x" * 100), clock=lambda: now[0]).open_package("MSFarmBot-1.0.1.zip")
        self.assertEqual(body.read(5), b"xxxxx")
        now[0] = G.PACKAGE_DEADLINE_S + 1
        with self.assertRaisesRegex(PackageError, "too long"):
            body.read(5)
        for n in (-1, None, 1.5):
            with self.assertRaisesRegex(PackageError, "bounded"):
                body.read(n)
        with body:
            pass
        now = [0.0]
        slow = FakeResponse(b"x" * 100)
        src = self.source(slow, clock=lambda: now.__setitem__(0, now[0] + 25.0) or now[0])
        with self.assertRaisesRegex(ManifestError, "too long"):       # every read takes 25 s on this clock
            src.read_manifest(1000)

    def test_package_names_and_size(self):
        for bad in ("../x.zip", "a/b.zip", "CON.zip", "", "x" * 200, "a..zip", "x.zip."):
            with self.subTest(name=bad):
                src = self.source(FakeResponse())
                with self.assertRaisesRegex(PackageError, "unsafe"):
                    src.open_package(bad)
                self.assertEqual(self.opener.requests, [])                # nothing requested
        src = self.source(FakeResponse(b"x", url=G.BASE_URL + "MSFarmBot-1.0.1.zip",
                                       headers={"Content-Length": str(MAX_PACKAGE_BYTES + 1)}))
        with self.assertRaisesRegex(PackageError, "larger than"):
            src.open_package("MSFarmBot-1.0.1.zip")
        self.assertEqual(self.opener.requests, [(G.BASE_URL + "MSFarmBot-1.0.1.zip", G.TIMEOUT_S)])


@unittest.skipUnless(sys.platform == "win32", "Windows CNG (the update core)")
class TestWithTheCore(OpenerCase):
    """The core's check and staging through this source (the real opener, the fake HTTPS answers): the signature and
    the signed size and SHA-256 decide, never the host."""

    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        from msbot.update.signature import CngEcdsaP256Verifier
        cls.signer, cls.other = CngTestSigner(), CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.addClassCleanup(cls.other.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)

    def publish(self, package=b"PK package bytes" * 1000, signer=None, served=None):
        m = Manifest(version="1.0.1", min_version="1.0.0", package="MSFarmBot-1.0.1.zip", size=len(package),
                     sha256=hashlib.sha256(package).hexdigest(), notes="Fixes.")
        self.serve(MANIFEST_NAME, encode_manifest(m, (signer or self.signer).sign))
        self.serve("MSFarmBot-1.0.1.zip", package if served is None else served)
        return package

    def updater(self):
        return Updater("1.0.0", G.GitHubReleasesSource(), self.trusted, self.parent)

    def test_a_signed_update_is_checked_and_staged(self):
        package = self.publish()
        result = self.updater().run(lambda m: m.version == "1.0.1")
        self.assertEqual(result.status, STAGED)
        with result.staged as staged:
            self.assertTrue(staged.verify())
            self.assertEqual(staged.path.read_bytes(), package)

    def test_another_key_or_changed_bytes_are_refused_by_the_core(self):
        from msbot.update.errors import SignatureError
        self.publish(signer=self.other)
        with self.assertRaises(SignatureError):
            self.updater().check()
        self.routes.clear()
        package = b"PK package bytes" * 1000
        self.publish(package, served=package[:-1] + b"X")              # same size, other bytes
        with self.assertRaisesRegex(PackageError, "SHA-256"):
            self.updater().run(lambda m: True)
        self.assertEqual(list(self.parent.iterdir()), [])            # nothing left staged


if __name__ == "__main__":
    unittest.main()
