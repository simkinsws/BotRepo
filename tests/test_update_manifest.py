"""The signed update manifest (msbot.update.manifest): format, signature binding, strict parsing, versions.

Keys: ephemeral CNG test keys (tests.update_helpers), never a release key."""
import base64
import json
import sys
import unittest

from msbot.update import keys
from msbot.update.errors import ManifestError, SignatureError
from msbot.update.manifest import (DOMAIN, FIELDS, FORMAT, MAX_MANIFEST_BYTES, MAX_NOTES_CHARS, MAX_PACKAGE_BYTES,
                                   Manifest, encode_manifest, parse_manifest, parse_version, seal,
                                   valid_package_name)
from msbot.update.signature import CngEcdsaP256Verifier, Verifier

SHA = "ab" * 32


def fields(**kw):
    base = dict(version="1.0.1", min_version="1.0.0", package="MapleBot-1.0.1.zip", size=1234, sha256=SHA,
                notes="Fixes.\nMore fixes.\tDone.")
    base.update(kw)
    return base


def payload_bytes(**kw):
    return json.dumps(fields(**kw)).encode("utf-8")


class Versions(unittest.TestCase):
    def test_parse_and_order(self):
        self.assertEqual(parse_version("1.0.1"), (1, 0, 1))
        self.assertEqual(parse_version("0.0.0"), (0, 0, 0))
        self.assertLess(parse_version("1.9.9"), parse_version("1.10.0"))
        self.assertLess(parse_version("1.0.9"), parse_version("2.0.0"))

    def test_strict_format(self):
        for bad in ("1.0", "1.0.0.0", "01.0.0", "1.00.0", "1.0.0-beta", " 1.0.0", "1.0.0\n", "v1.0.0", "1..0",
                    "\u0661.0.0", "1.0.0" + "\u0660", "1234567890.0.0", "", None, 1, (1, 0, 0), b"1.0.0"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                parse_version(bad)


class PackageNames(unittest.TestCase):
    def test_safe_names(self):
        for good in ("MapleBot-1.0.1.zip", "a", "update_1.0.1.exe", "A.b-c_d"):
            self.assertTrue(valid_package_name(good), good)

    def test_unsafe_names(self):
        for bad in ("../x.zip", "..", "a/b.zip", "a\\b.zip", "C:x.zip", "C:\\x.zip", "/x.zip", ".hidden", "-x",
                    "x.zip.", "x..zip", "CON", "con.zip", "NUL.txt", "COM1.exe", "lpt9", "x" * 101, "x y.zip",
                    "x\x00.zip", "x:stream", "", None, 7):
            self.assertFalse(valid_package_name(bad), repr(bad))


class ManifestFields(unittest.TestCase):
    def test_valid(self):
        m = Manifest(**fields())
        self.assertEqual((m.version_key, m.min_version_key), ((1, 0, 1), (1, 0, 0)))

    def test_invalid_fields_refused(self):
        for kw in (dict(version="1.0"), dict(min_version="x"), dict(min_version="1.0.2"),
                   dict(package="../evil.exe"), dict(package="CON.zip"),
                   dict(size=0), dict(size=-1), dict(size=True), dict(size=1.0), dict(size="12"),
                   dict(size=MAX_PACKAGE_BYTES + 1),
                   dict(sha256=SHA.upper()), dict(sha256=SHA[:-1]), dict(sha256=SHA + "a"), dict(sha256=None),
                   dict(notes="x" * (MAX_NOTES_CHARS + 1)), dict(notes="bell\x07"), dict(notes="esc\x1b[31m"),
                   dict(notes=None), dict(version=101)):
            with self.assertRaises(ManifestError, msg=repr(kw)):
                Manifest(**fields(**kw))

    def test_boundaries_accepted(self):
        Manifest(**fields(size=MAX_PACKAGE_BYTES, notes="x" * MAX_NOTES_CHARS))
        Manifest(**fields(size=1, notes="", min_version="1.0.1"))


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class Signed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.signer, cls.other = CngTestSigner(), CngTestSigner()
        cls.addClassCleanup(cls.signer.close)
        cls.addClassCleanup(cls.other.close)
        cls.trusted = (CngEcdsaP256Verifier(cls.signer.public_key),)
        cls.untrusted = (CngEcdsaP256Verifier(cls.other.public_key),)

    def good(self, **kw):
        return encode_manifest(Manifest(**fields(**kw)), self.signer.sign)

    def reenvelope(self, data, **changes):
        env = json.loads(data)
        env.update(changes)
        return json.dumps(env).encode("utf-8")

    # -- the format -------------------------------------------------------------------------------------------
    def test_round_trip(self):
        m = Manifest(**fields(notes="Ünïcode notes ✓"))
        self.assertEqual(parse_manifest(encode_manifest(m, self.signer.sign), self.trusted), m)

    def test_envelope_layout(self):
        env = json.loads(self.good())
        self.assertEqual(sorted(env), ["format", "payload", "signature"])
        self.assertEqual(env["format"], FORMAT)
        self.assertEqual(len(base64.b64decode(env["signature"])), 64)
        self.assertEqual(sorted(json.loads(base64.b64decode(env["payload"]))), sorted(FIELDS))

    def test_signature_covers_the_domain_prefix(self):
        payload = payload_bytes()
        bare = base64.b64encode(self.signer.sign(payload)).decode()        # signed WITHOUT the domain prefix
        data = self.reenvelope(seal(payload, self.signer.sign), signature=bare)
        with self.assertRaises(SignatureError):
            parse_manifest(data, self.trusted)
        self.assertTrue(DOMAIN.startswith(FORMAT.encode()))

    def test_unknown_payload_fields_ignored(self):
        data = seal(json.dumps(dict(fields(), channel="stable", future={"x": 1})).encode(), self.signer.sign)
        self.assertEqual(parse_manifest(data, self.trusted).version, "1.0.1")

    def test_any_trusted_key_accepts(self):                               # key rotation: several built-in keys
        self.assertEqual(parse_manifest(self.good(), self.untrusted + self.trusted).version, "1.0.1")

    def test_library_verifier_can_replace_cng(self):
        class Recording(Verifier):
            def __init__(self, inner):
                self.inner, self.messages = inner, []

            def verify(self, message, signature):
                self.messages.append(message)
                return self.inner.verify(message, signature)

        rec = Recording(self.trusted[0])
        self.assertEqual(parse_manifest(self.good(), (rec,)).version, "1.0.1")
        self.assertTrue(rec.messages[0].startswith(DOMAIN))

    # -- tampering --------------------------------------------------------------------------------------------
    def test_tampered_payload_refused(self):
        env = json.loads(self.good())
        original = base64.b64decode(env["payload"])
        for old, new in ((b'"1.0.1"', b'"9.0.1"'), (SHA.encode(), b"cd" * 32), (b"1234", b"1235"),
                         (b"Fixes.", b"Fixed!")):
            self.assertIn(old, original)
            tampered = base64.b64encode(original.replace(old, new, 1)).decode()
            with self.assertRaises(SignatureError, msg=new):
                parse_manifest(self.reenvelope(self.good(), payload=tampered), self.trusted)

    def test_tampered_signature_refused(self):
        env = json.loads(self.good())
        sig = bytearray(base64.b64decode(env["signature"]))
        sig[10] ^= 0x80
        with self.assertRaises(SignatureError):
            parse_manifest(self.reenvelope(self.good(), signature=base64.b64encode(sig).decode()), self.trusted)

    def test_wrong_key_refused(self):
        with self.assertRaises(SignatureError):
            parse_manifest(self.good(), self.untrusted)
        with self.assertRaises(SignatureError):
            parse_manifest(encode_manifest(Manifest(**fields()), self.other.sign), self.trusted)

    def test_truncated_or_padded_signature_refused(self):
        sig = base64.b64decode(json.loads(self.good())["signature"])
        for bad in (sig[:-1], sig[:32], b"", sig + b"\x00"):
            data = self.reenvelope(self.good(), signature=base64.b64encode(bad).decode())
            with self.assertRaises(SignatureError, msg=len(bad)):
                parse_manifest(data, self.trusted)

    def test_no_trusted_key_refuses_everything(self):
        with self.assertRaises(SignatureError):
            parse_manifest(self.good(), ())

    def test_built_in_keys_are_empty_before_m9_and_never_a_test_key(self):
        self.assertEqual(keys.TRUSTED_PUBLIC_KEYS, ())
        self.assertEqual(keys.trusted_verifiers(), ())
        for k in keys.TRUSTED_PUBLIC_KEYS:
            self.assertNotIn(bytes.fromhex(k), (self.signer.public_key, self.other.public_key))
        with self.assertRaises(SignatureError):
            parse_manifest(self.good(), keys.trusted_verifiers())

    def test_signer_returning_a_bad_length_is_refused(self):
        with self.assertRaises(SignatureError):
            seal(payload_bytes(), lambda m: self.signer.sign(m)[:63])

    # -- malformed input --------------------------------------------------------------------------------------
    def test_malformed_envelopes_refused(self):
        good = self.good()
        env = json.loads(good)
        cases = [b"", b"not json", b"[]", b"null", b"\xef\xbb\xbf" + good, b"\xff\xfe" + good,
                 json.dumps({k: env[k] for k in ("format", "payload")}).encode(),
                 json.dumps(dict(env, extra=1)).encode(),
                 good.replace(b'"format"', b'"format": "x", "format"', 1),
                 self.reenvelope(good, format="msbot-update-manifest/2"),
                 self.reenvelope(good, payload="***"),
                 self.reenvelope(good, payload=env["payload"][:-1]),
                 self.reenvelope(good, payload=7),
                 b" " * (MAX_MANIFEST_BYTES + 1)]
        for data in cases:
            with self.assertRaises((ManifestError, SignatureError), msg=data[:60]):
                parse_manifest(data, self.trusted)
        for data in (self.reenvelope(good, signature="!!"), self.reenvelope(good, signature=None)):
            with self.assertRaises(SignatureError):
                parse_manifest(data, self.trusted)
        with self.assertRaises(ManifestError):
            parse_manifest(good.decode(), self.trusted)

    def test_signed_but_invalid_payloads_refused(self):
        """A valid signature never makes an invalid payload acceptable."""
        f = fields()
        cases = [b"not json", b"[1, 2]", b'"text"',
                 json.dumps({k: v for k, v in f.items() if k != "sha256"}).encode(),
                 json.dumps(dict(f, size=True)).encode(),
                 json.dumps(dict(f, size=12.0)).encode(),
                 json.dumps(dict(f, package="..\\..\\evil.exe")).encode(),
                 json.dumps(dict(f, min_version="2.0.0")).encode(),
                 json.dumps(f).replace('"size": 1234', '"size": NaN').encode(),
                 json.dumps(f).replace('"size": 1234', '"size": 1234, "size": 1').encode(),
                 b"\xef\xbb\xbf" + json.dumps(f).encode()]
        for payload in cases:
            with self.assertRaises(ManifestError, msg=payload[:80]):
                parse_manifest(seal(payload, self.signer.sign), self.trusted)


if __name__ == "__main__":
    unittest.main()
