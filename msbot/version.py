"""The program's version: the one source for the build (installer, version folder) and the updater (R4 / M9).

MAJOR.MINOR.PATCH in the update manifest's grammar (msbot.update.manifest.parse_version), so a version folder
(msbot.install_layout.version_dir) and a signed update name versions alike. PROVISIONAL pre-release number: the user
sets the release number (V1 = 1.0.0) at M9."""

VERSION = "0.1.3"   # the local 0.1.3 integration line (ms/v1-013); its first build is an internal diagnostic build
