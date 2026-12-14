"""The program's version: the one source for the build (installer, version folder) and the updater (R4 / M9).

MAJOR.MINOR.PATCH in the update manifest's grammar (msbot.update.manifest.parse_version), so a version folder
(msbot.install_layout.version_dir) and a signed update name versions alike. PROVISIONAL pre-release number: the user
sets the release number (V1 = 1.0.0) at M9."""

VERSION = "0.1.7"   # 0.1.7: VORQETIX - Restricted Patrol Area, notifications, session history, Classic compatibility
# 0.1.6: combat & job support (closed beta), delivered through Auto Update from 0.1.5
# 0.1.5: the integrated update, delivered through Auto Update from 0.1.4 (owner decision A3, 2026-12-10)
# 0.1.4: the manually installed Auto Update baseline (perf1 + the Auto Update work, ms/v1-014-baseline)
