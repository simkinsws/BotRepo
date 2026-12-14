"""The product's DISPLAY name: the one Python constant for the name a customer reads.

Owner decision 2026-12-14: VORQETIX replaces "MS Farm Bot" in the visible branding (provisionally approved for internal
development; formal trademark clearance pending). The React layer has its own constant (webui/src/lib/brand.ts) and the
installer its own define (release_build/installer.iss AppDisplayName); tests pin all three.

DISPLAY TEXT ONLY. Nothing may derive a name, path or key from it. These identifiers keep the old name, so installs,
updates and saved data stay compatible: the executables (msbot.install_layout LAUNCHER_EXE / APP_EXE "MSFarmBot.exe"),
the install folder and the per-user data folder (msbot.release.APP_DIR_NAME "MS Farm Bot"), the single-instance and
input-owner mutexes, the installer's AppId / default folder / shortcut file names, the update assets, the user agents.
The logo is separate (the React ProductMark component); the owner supplies a new one later."""
PRODUCT_NAME = "VORQETIX"
