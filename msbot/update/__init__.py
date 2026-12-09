"""Secure Auto Update core (F-14, work package R4). OFFLINE: a local file source only, no network code.

Implemented (updater.py):
  1. check: read the manifest (bounded), verify its ECDSA P-256 / SHA-256 signature against the public keys built into
     the application (keys.py) BEFORE the payload is parsed, validate every field (manifest.py), compare versions.
     Not newer = UP_TO_DATE: a downgrade or a replayed old manifest is never offered or staged.
  2. confirm: only for an AVAILABLE update, the user-confirmation callback; only an answer of exactly True continues.
  3. download: into a NEW staging folder, refusing any size or SHA-256 other than the signed ones. A failure removes
     the staging folder; StagedPackage.cleanup() (or `with`) removes it after use; sweep_stale() removes a crashed
     run's staging at start-up. Removal needs the prefix, the marker (a regular file) and the resolved staging parent,
     and never goes through a link or junction.
Trust is a type: only parse_manifest makes a VerifiedManifest; Updater.run() is the only way to stage (no public
download), only after confirm() is exactly True, and only it makes a StagedPackage.
Every refusal raises an UpdateError (errors.py). Verification is behind the `Verifier` interface (signature.py):
Windows CNG now, replaceable by a library without changing the manifest format. Only Verifier instances are accepted,
and only a result that `is True`.

APPLY AND ROLLBACK: IMPLEMENTED OFFLINE (2026-12-06) on R3's install layout (msbot.install_layout) and R1's per-user
data folder; not validated on a real install. M9 wiring (2026-12-07, offline): the launcher calls choose_version; the
application's start hook (startup.on_application_start) exists, its call in msbot.modern_app.main is still to be
added; apply has no caller yet (UI confirmation and the quiescence facts are M9 / the user's):
  apply.py      apply_update(staged, install_root, data_root, quiesced=Quiesced(...)): A1 (without Authenticode), A2,
                A4, A7; one handle with write sharing denied for the hash and the extraction (R4 section 6 item 9).
  startup.py    choose_version(install_root, data_root): the launcher's start decision and rollback (A5);
                mark_started(install_root, data_root, version): the application's "started" record; failed_versions;
                state_lock (review M2); on_application_start (the application's hook).
  migration.py  backup_before_change / restore_backup / discard_backup (A6).
  cleanup.py    every removal, confined (A7): never a link, the data root, or the current or previous version.
Rationale and open decisions: C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/R4_UPDATE_CORE.md, sections 5 to 7.
  A1 Input: a StagedPackage from this module, re-checked by StagedPackage.verify() immediately before use, and (M9)
     the Authenticode signature of every executable it carries checked against the expected publisher
     (WinVerifyTrust). Authenticode adds to the manifest signature; it never replaces it.
  A2 Never while a farm or Smart Patrol session runs: the application stops its loop, its keys are released and its
     release guard has ended before apply starts; then the application exits.
  A3 Settings, profiles and calibrations live in the per-user data folder (R1), never in the install folder, so apply
     and rollback do not write there (except A6's backup).
  A4 The previous version stays intact and runnable until the new one has proven that it starts. Recommended layout
     (R3 decides): side-by-side version folders and a pointer file read by a small launcher,
        <install>/versions/1.0.0/   <install>/versions/1.0.1/   <install>/current.json {current, previous, pending}
     Apply: extract the verified package into versions/<new>.partial on the same volume (refuse absolute paths, '..'
     and drive letters, as calibration_backup does), rename it to versions/<new>, then replace current.json
     atomically (temporary file + os.replace) with pending = <new>.
  A5 Relaunch: the launcher starts `current`. The new version records "started" only after its start-up checks pass.
     Without that record after a bounded number of counted starts (elapsed time alone never rolls back: owner,
     2026-12-09; startup.py), the launcher rolls back: the pointer
     goes back to `previous` (atomically), A6's backup is restored, the previous version starts, and the failed
     version is not offered again until a newer one exists.
  A6 Data formats stay additive within V1 (older versions ignore unknown fields). A version that must change a data
     file first copies the files it changes into <data>/update-backup/<from>-<to>/; rollback restores them.
  A7 Success: clear `pending`, remove the staging folder and every temporary file, keep exactly one previous version
     folder. Failure: the same cleanup; the failed version's folder is removed once the previous version runs.
  A8 If R3 instead ships the update as a signed installer run silently in upgrade mode: an installer's own rollback
     (to be verified for the chosen tool) does not cover a version that installs but fails to start, so A5 still
     needs a kept copy of the previous version."""
from .errors import ApplyError, ManifestError, PackageError, SignatureError, UpdateError, VerifierUnavailable
from .keys import TRUSTED_PUBLIC_KEYS, trusted_verifiers
from .manifest import Manifest, VerifiedManifest, encode_manifest, is_verified, parse_manifest, parse_version
from .signature import CngEcdsaP256Verifier, Verifier
from .source import LocalFileSource, UpdateSource
from .updater import (AVAILABLE, DECLINED, MANUAL_REQUIRED, STAGED, UP_TO_DATE, Result, StagedPackage, Updater)

__all__ = ["AVAILABLE", "DECLINED", "MANUAL_REQUIRED", "STAGED", "UP_TO_DATE", "ApplyError", "CngEcdsaP256Verifier",
           "LocalFileSource", "Manifest", "ManifestError", "PackageError", "Result", "SignatureError",
           "StagedPackage", "TRUSTED_PUBLIC_KEYS", "UpdateError", "UpdateSource", "Updater", "Verifier",
           "VerifiedManifest", "VerifierUnavailable", "encode_manifest", "is_verified", "parse_manifest",
           "parse_version", "trusted_verifiers"]
