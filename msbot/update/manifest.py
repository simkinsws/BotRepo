"""The signed update manifest.

File (UTF-8 JSON, at most MAX_MANIFEST_BYTES), the envelope:
    {"format": "msbot-update-manifest/1",
     "payload": "<base64 of the payload bytes>",
     "signature": "<base64 of the 64-byte ECDSA P-256 signature r || s>"}
The signature covers DOMAIN + the exact payload bytes (DOMAIN = the format string and a newline), so no JSON
canonicalization is needed and a signature made by the same key for anything else is never a valid manifest.

Payload (UTF-8 JSON object), parsed ONLY after the signature verified:
    version      "MAJOR.MINOR.PATCH" (ASCII digits, no leading zeros) of the offered release
    min_version  the lowest installed version that may update to it directly; below it the user must run the installer
    package      the package's plain file name (no path; letters, digits, '.', '_', '-'; no Windows device name)
    size         the package's exact size in bytes (1 .. MAX_PACKAGE_BYTES)
    sha256       the package's SHA-256, 64 lowercase hex digits
    notes        release notes, plain text (at most MAX_NOTES_CHARS; no control characters except tab and newlines)
Every field is required. Unknown payload fields are ignored, so a later release may add fields without locking out
older updaters; the envelope is exact. Duplicate keys, NaN / Infinity and a BOM are refused.

Two types: `Manifest` is a validated payload with NO trust (encode_manifest signs one); `VerifiedManifest` is one whose
signature a trusted key verified, and parse_manifest is its only producer. The updater accepts nothing else."""
import base64
import binascii
import json
import re
from dataclasses import dataclass

from .errors import ManifestError, SignatureError
from .signature import SIGNATURE_BYTES, Verifier

FORMAT = "msbot-update-manifest/1"
DOMAIN = FORMAT.encode("ascii") + b"\n"
MAX_MANIFEST_BYTES = 256 * 1024
MAX_PACKAGE_BYTES = 2 * 1024 ** 3          # PROVISIONAL: the installed size is measured at R3 (E-11 / F-07)
MAX_NOTES_CHARS = 20_000
FIELDS = ("version", "min_version", "package", "size", "sha256", "notes")
ENVELOPE = ("format", "payload", "signature")

_VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_DEVICES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def parse_version(text):
    """(major, minor, patch) of a strict "MAJOR.MINOR.PATCH" string; ValueError otherwise."""
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(f"not a version (MAJOR.MINOR.PATCH): {text!r}")
    return tuple(int(g) for g in match.groups())


def valid_package_name(name):
    """A plain file name that is safe as a staging file on Windows: no path, no '..', no device name."""
    return (isinstance(name, str) and _NAME.fullmatch(name) is not None and ".." not in name
            and not name.endswith(".") and name.split(".")[0].upper() not in _DEVICES)


@dataclass(frozen=True)
class Manifest:
    """A validated payload. Construction validates every field, so an invalid Manifest cannot exist."""
    version: str
    min_version: str
    package: str
    size: int
    sha256: str
    notes: str

    def __post_init__(self):
        for name in ("version", "min_version", "package", "sha256", "notes"):
            if not isinstance(getattr(self, name), str):
                raise ManifestError(f"{name} must be a string")
        try:
            version, minimum = parse_version(self.version), parse_version(self.min_version)
        except ValueError as e:
            raise ManifestError(str(e)) from None
        if minimum > version:
            raise ManifestError("min_version is above version")
        if not valid_package_name(self.package):
            raise ManifestError(f"unsafe package file name {self.package!r}")
        if type(self.size) is not int or not 0 < self.size <= MAX_PACKAGE_BYTES:
            raise ManifestError("size must be a whole number of bytes, 1 .. MAX_PACKAGE_BYTES")
        if not _SHA256.fullmatch(self.sha256):
            raise ManifestError("sha256 must be 64 lowercase hex digits")
        if len(self.notes) > MAX_NOTES_CHARS or _CONTROL.search(self.notes):
            raise ManifestError("release notes too long or containing control characters")

    @property
    def version_key(self):
        return parse_version(self.version)

    @property
    def min_version_key(self):
        return parse_version(self.min_version)


_SIGNED = object()                         # module-private: only parse_manifest passes it to VerifiedManifest


class VerifiedManifest(Manifest):
    """A Manifest whose signature a trusted key verified. ONLY parse_manifest makes one: construction needs this
    module's private token, so a hand-built object (or dataclasses.replace() of a verified one) raises ManifestError,
    and copy / pickle are refused (re-verify the signed file instead). Check with is_verified(), which also refuses
    subclasses. This stops API-level bypass; no Python check can stop code in the same process that sets out to forge
    one (such code could equally patch the verifier)."""

    def __init__(self, *args, _token=None, **kwargs):
        if _token is not _SIGNED:
            raise ManifestError("a VerifiedManifest is made only by parse_manifest, after its signature verified")
        super().__init__(*args, **kwargs)

    def __reduce_ex__(self, protocol):
        raise TypeError("a VerifiedManifest is not copied or serialised: re-verify the signed manifest file")


def is_verified(manifest):
    """True only for a manifest that parse_manifest produced (the exact type, never a subclass)."""
    return type(manifest) is VerifiedManifest


def _strict_json(data, what):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ManifestError(f"duplicate key {key!r} in the {what}")
            out[key] = value
        return out

    def constant(name):
        raise ManifestError(f"{name} is not allowed in the {what}")

    try:
        return json.loads(bytes(data).decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise ManifestError(f"the {what} is not valid UTF-8 JSON") from e


def _base64(value, what, error):
    if not isinstance(value, str):
        raise error(f"the {what} must be a base64 string")
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as e:
        raise error(f"the {what} is not valid base64") from e


def parse_manifest(data, verifiers):
    """The VerifiedManifest in `data` (the file's bytes) if, and only if, one of `verifiers` (Verifier instances only)
    returns exactly True for its signature and every field is valid. The signature is checked BEFORE the payload is
    parsed. Raises SignatureError / ManifestError."""
    if not isinstance(data, (bytes, bytearray)):
        raise ManifestError("the manifest must be bytes")
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError(f"the manifest is larger than {MAX_MANIFEST_BYTES} bytes")
    envelope = _strict_json(data, "manifest")
    if not isinstance(envelope, dict) or sorted(envelope) != sorted(ENVELOPE):
        raise ManifestError(f"not an update manifest (expected exactly the keys {', '.join(ENVELOPE)})")
    if envelope["format"] != FORMAT:
        raise ManifestError(f"unsupported manifest format {envelope['format']!r}")
    payload = _base64(envelope["payload"], "payload", ManifestError)
    signature = _base64(envelope["signature"], "signature", SignatureError)
    if len(signature) != SIGNATURE_BYTES:
        raise SignatureError(f"the signature has {len(signature)} bytes, not {SIGNATURE_BYTES} (truncated or padded)")
    verifiers = tuple(verifiers)
    if not verifiers:
        raise SignatureError("no trusted update key is built in: every update is refused")
    if not all(isinstance(v, Verifier) for v in verifiers):
        raise SignatureError("a trusted key is not a signature Verifier")
    message = DOMAIN + payload
    if not any(v.verify(message, signature) is True for v in verifiers):
        raise SignatureError("the manifest is not signed by a trusted key")
    fields = _strict_json(payload, "manifest payload")
    if not isinstance(fields, dict):
        raise ManifestError("the manifest payload is not a JSON object")
    missing = [name for name in FIELDS if name not in fields]
    if missing:
        raise ManifestError(f"the manifest payload lacks {', '.join(missing)}")
    return VerifiedManifest(_token=_SIGNED, **{name: fields[name] for name in FIELDS})


def seal(payload, sign):
    """The manifest file's bytes for raw payload bytes. `sign(message) -> 64 bytes r || s` holds the private key (the
    release signing step at M9; a CNG test key in the tests). Used by encode_manifest and by the tests."""
    signature = bytes(sign(DOMAIN + bytes(payload)))
    if len(signature) != SIGNATURE_BYTES:
        raise SignatureError(f"the signer returned {len(signature)} bytes, not {SIGNATURE_BYTES} (r || s)")
    envelope = {"format": FORMAT, "payload": base64.b64encode(bytes(payload)).decode("ascii"),
                "signature": base64.b64encode(signature).decode("ascii")}
    data = json.dumps(envelope, indent=1).encode("utf-8")
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError(f"the manifest would be larger than {MAX_MANIFEST_BYTES} bytes")
    return data


def encode_manifest(manifest, sign):
    """The signed manifest file for a (validated) Manifest: the exact inverse of parse_manifest."""
    payload = json.dumps({name: getattr(manifest, name) for name in FIELDS}, ensure_ascii=False, sort_keys=True,
                         indent=1).encode("utf-8")
    return seal(payload, sign)
