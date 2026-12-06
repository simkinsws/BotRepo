"""The update signature verifier (msbot.update.signature): ECDSA P-256 / SHA-256 through Windows CNG.

Known-answer test: RFC 6979 appendix A.2.5 (NIST P-256, SHA-256). Its private key is published in the RFC, so the
key is a PUBLIC TEST VECTOR, never a trusted key. Other tests use ephemeral CNG keys (tests.update_helpers)."""
import ctypes
import sys
import types
import unittest
from unittest import mock

from msbot.update import signature
from msbot.update.errors import SignatureError, VerifierUnavailable
from msbot.update.signature import SIGNATURE_BYTES, CngEcdsaP256Verifier

RFC6979_PUBLIC = bytes.fromhex(
    "04"
    "60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6"
    "7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294D4462299")
RFC6979_SIGNATURES = {
    b"sample": bytes.fromhex("EFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716"
                             "F7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8"),
    b"test": bytes.fromhex("F1ABB023518351CD71D881567B1EA663ED3EFCF6C5132B354F28D3B0B7D38367"
                           "019F4113742A2B14BD25926B49C649155F267E60D3814B4C0CC84250E46F0083"),
}


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class KnownAnswer(unittest.TestCase):
    def setUp(self):
        self.v = CngEcdsaP256Verifier(RFC6979_PUBLIC)

    def test_rfc6979_vectors_verify(self):
        for message, sig in RFC6979_SIGNATURES.items():
            self.assertIs(self.v.verify(message, sig), True, message)

    def test_signature_of_another_message_fails(self):
        self.assertFalse(self.v.verify(b"test", RFC6979_SIGNATURES[b"sample"]))
        self.assertFalse(self.v.verify(b"sample ", RFC6979_SIGNATURES[b"sample"]))

    def test_any_flipped_bit_fails(self):
        sig = RFC6979_SIGNATURES[b"sample"]
        for i in (0, 17, 31, 32, 50, 63):
            bad = bytearray(sig)
            bad[i] ^= 0x01
            self.assertFalse(self.v.verify(b"sample", bytes(bad)), i)

    def test_swapped_r_and_s_fails(self):
        sig = RFC6979_SIGNATURES[b"sample"]
        self.assertFalse(self.v.verify(b"sample", sig[32:] + sig[:32]))

    def test_wrong_length_fails(self):
        sig = RFC6979_SIGNATURES[b"sample"]
        for bad in (sig[:-1], sig[:32], b"", sig + b"\x00", b"\x00" + sig):
            self.assertFalse(self.v.verify(b"sample", bad), len(bad))

    def test_zero_and_non_bytes_signatures_fail(self):
        self.assertFalse(self.v.verify(b"sample", bytes(SIGNATURE_BYTES)))
        self.assertFalse(self.v.verify(b"sample", b"\xff" * SIGNATURE_BYTES))
        self.assertFalse(self.v.verify(b"sample", None))
        self.assertFalse(self.v.verify(b"sample", RFC6979_SIGNATURES[b"sample"].hex()))


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class EphemeralKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.update_helpers import CngTestSigner
        cls.a, cls.b = CngTestSigner(), CngTestSigner()
        cls.addClassCleanup(cls.a.close)
        cls.addClassCleanup(cls.b.close)

    def test_sign_and_verify(self):
        sig = self.a.sign(b"payload")
        self.assertEqual(len(sig), SIGNATURE_BYTES)
        self.assertTrue(CngEcdsaP256Verifier(self.a.public_key).verify(b"payload", sig))

    def test_wrong_key_fails(self):
        self.assertNotEqual(self.a.public_key, self.b.public_key)
        sig = self.a.sign(b"payload")
        self.assertFalse(CngEcdsaP256Verifier(self.b.public_key).verify(b"payload", sig))

    def test_verifier_is_reusable(self):
        v = CngEcdsaP256Verifier(self.a.public_key)
        for i in range(5):
            m = b"message %d" % i
            self.assertTrue(v.verify(m, self.a.sign(m)))
            self.assertFalse(v.verify(m + b"!", self.a.sign(m)))


class Keys(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows CNG")
    def test_malformed_public_keys_refused(self):
        x, y = RFC6979_PUBLIC[1:33], RFC6979_PUBLIC[33:]
        for bad in (RFC6979_PUBLIC[1:],                       # no 0x04 prefix (raw X || Y)
                    b"\x02" + x,                              # compressed form
                    b"\x02" + x + y,                          # wrong prefix
                    RFC6979_PUBLIC[:-1],                      # truncated
                    b"\x04" + x + bytes(32),                  # not on the curve
                    b"\x04" + bytes(64),                      # the point at the origin
                    b""):
            with self.assertRaises(SignatureError, msg=bad.hex()):
                CngEcdsaP256Verifier(bad)

    def test_without_cng_fails_closed(self):
        with mock.patch.object(signature, "_api", None), mock.patch.object(signature.sys, "platform", "linux"):
            with self.assertRaises(VerifierUnavailable):
                CngEcdsaP256Verifier(RFC6979_PUBLIC)

    @unittest.skipUnless(sys.platform == "win32", "Windows CNG")
    def test_cng_lost_after_construction_gives_false(self):
        v = CngEcdsaP256Verifier(RFC6979_PUBLIC)
        with mock.patch.object(signature, "_api", None), mock.patch.object(signature.sys, "platform", "linux"), \
                self.assertLogs("msbot.update.signature", "WARNING"):
            self.assertFalse(v.verify(b"sample", RFC6979_SIGNATURES[b"sample"]))

    def test_interface_is_abstract(self):
        with self.assertRaises(NotImplementedError):
            signature.Verifier().verify(b"m", bytes(64))


class _StatusApi:
    """The real CNG prototypes, except that BCryptVerifySignature returns a chosen NTSTATUS (signed, as the c_long
    restype returns it)."""

    def __init__(self, real, status):
        self._real, self.status, self.calls = real, status, 0

    def __getattr__(self, name):
        return getattr(self._real, name)

    def BCryptVerifySignature(self, *args):
        self.calls += 1
        return ctypes.c_long(self.status).value


@unittest.skipUnless(sys.platform == "win32", "Windows CNG")
class FailClosed(unittest.TestCase):
    """Only a definite STATUS_SUCCESS is valid; a CNG that cannot load gives False; bcrypt.dll comes from System32."""

    def setUp(self):
        self.v = CngEcdsaP256Verifier(RFC6979_PUBLIC)
        self.sig = RFC6979_SIGNATURES[b"sample"]                    # a VALID signature: only the status decides

    def verify_with_status(self, status):
        api = _StatusApi(signature.cng(), status)
        with mock.patch.object(signature, "cng", return_value=api):
            result = self.v.verify(b"sample", self.sig)
        self.assertEqual(api.calls, 1)
        return result

    def test_success_status_through_the_double_is_valid(self):     # control: the double is in the path
        self.assertIs(self.verify_with_status(0), True)

    def test_informational_and_error_statuses_are_invalid(self):
        for status in (0x00000103,                                  # STATUS_PENDING: positive, informational
                       0xC000000D,                                  # STATUS_INVALID_PARAMETER
                       0xC000A000):                                 # STATUS_INVALID_SIGNATURE
            with self.subTest(status=hex(status)):
                if status == 0xC000A000:
                    self.assertIs(self.verify_with_status(status), False)
                else:
                    with self.assertLogs("msbot.update.signature", "WARNING"):
                        self.assertIs(self.verify_with_status(status), False)

    def test_dll_load_failure_inside_verify_gives_false(self):
        with mock.patch.object(signature, "_api", None), \
                mock.patch.object(signature.ctypes, "WinDLL", side_effect=OSError("load failed")), \
                self.assertLogs("msbot.update.signature", "WARNING"):
            self.assertIs(self.v.verify(b"sample", self.sig), False)

    def test_missing_export_fails_closed(self):
        with mock.patch.object(signature, "_api", None), \
                mock.patch.object(signature.ctypes, "WinDLL", return_value=types.SimpleNamespace()):
            with self.assertRaises(VerifierUnavailable):
                CngEcdsaP256Verifier(RFC6979_PUBLIC)
            with self.assertLogs("msbot.update.signature", "WARNING"):
                self.assertIs(self.v.verify(b"sample", self.sig), False)

    def test_bcrypt_is_loaded_from_system32_only(self):
        with mock.patch.object(signature, "_api", None), \
                mock.patch.object(signature.ctypes, "WinDLL", wraps=ctypes.WinDLL) as windll:
            signature.cng()
        windll.assert_called_once_with("bcrypt.dll", winmode=0x00000800)   # LOAD_LIBRARY_SEARCH_SYSTEM32


if __name__ == "__main__":
    unittest.main()
