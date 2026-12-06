"""Errors of the update core. Every one of them means: refused, nothing installed, nothing left staged."""


class UpdateError(Exception):
    """Base: the update was refused or failed."""


class SignatureError(UpdateError):
    """The manifest's signature is missing, malformed or not made by a trusted key, or a key is unusable."""


class VerifierUnavailable(SignatureError):
    """The signature verifier cannot run here (no Windows CNG). Fail closed: no update is accepted."""


class ManifestError(UpdateError):
    """The manifest is unreadable, malformed, too large or inconsistent."""


class PackageError(UpdateError):
    """The package is missing, has the wrong size or SHA-256, is not newer, or could not be staged."""


class ApplyError(UpdateError):
    """Apply, rollback or a removal was refused or failed (install layout, state, quiescence, confinement). The
    installed version that the launcher starts is unchanged."""
