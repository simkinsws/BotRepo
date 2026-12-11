"""User decisions that a DISTRIBUTABLE build depends on. Only the user records them (by a reviewed commit); no
environment variable, build option or agent sets them. Licensing background: V1_LICENSING_STATUS.md (2026-12-07,
section 7; not legal advice).

Each decision is a module constant. None means UNRECORDED: a DISTRIBUTABLE build is refused (release_build/build.py
for F-08 and the map data; for every gate, release_build/licenses.distributable_problems(), which build.py's
--distributable path runs before PyInstaller) and internal builds are labelled NOT-FOR-DISTRIBUTION. To record one, the
user sets a short text naming the option chosen, the date and its reference, e.g.
    LGPL_SOURCE_DECISION = "<option chosen>, <date>, <reference>"
ONLY --distributable and the update packager check the gates: development, tests and internal builds never depend on
any of them. release_build/package_update.py (an update package is a public distribution) refuses while any gate is
open, and packages only a --distributable build (release_build/licenses.py app_folder_distribution_problems).

RECORDED (user, 2026-12-07):

F-08, the UI library (V1_LICENSING_STATUS.md section 4): React is the ONLY customer-facing interface. The legacy
  Classic Qt interface and QFluentWidgets (PySide6-Fluent-Widgets, GPLv3 or its author's commercial licence) are removed
  from the customer distribution. The removal itself is the build's (msbot.spec, bundle_manifest.py); the bans keep
  enforcing it after this record (release_build/licenses.py FORBIDDEN_*, bundle_manifest BANNED_*). Lifting them needs
  a reviewed commit there.

LGPL SOURCE (V1_LICENSING_STATUS.md section 3): no paid commercial library licence. Qt, Qt for Python and Qt WebEngine
  are used under the LGPL; the program's own source stays closed. The Corresponding Source of the LGPL parts is made
  available from the same place as the installer ("equivalent access"), plus a written offer valid for at least three
  years: release_build/lgpl_sources.py (the pinned source archives, their packaging-time fetch and verification) and
  release_build/notices/SOURCE_OFFER.txt (a <CONTACT> placeholder would refuse a distributable build; the owner's
  contact is filled in, 2026-12-10). The hosting place is chosen at packaging (owner, 2026-12-10: the source
  archives are prepared for GitHub Releases).

END-USER TERMS, the licence the installer shows and the customer accepts (V1_LICENSING_STATUS.md sections 0 and 3):
  release_build/notices/END_USER_TERMS.txt, approved by the owner for release preparation (2026-12-10). No legal review
  is claimed. A DRAFT first line or a placeholder would make the licence check and installer.iss refuse it again.

OWNER-MANAGED, NOT VERIFIED (OWNER_MANAGED below): the owner handles these personally. On 2026-12-10 the owner recorded
both gates for release preparation only. On 2026-12-11 the owner confirmed PUBLIC distribution through the existing
GitHub Releases repository (O-7, a persistent owner decision: not asked again unless the distribution method, the
included assets or the legal circumstances materially change) and approved the publication of 0.1.5 as a closed beta
(O-8). That is the owner's confirmation, NOT an independent legal verification and NOT a resolution of any right: no
permission from the game publisher (or the map conversion's author) is on record. Nothing in the code enforces a scope
once a gate is recorded: each release's publication is held back by the owner's approval and the owner-held signing
key (release_build/PUBLISHING.md).
  MAP DATA, the right to distribute the map geometry and its WZ enrichment (map coverage, 2026-12-06,
    MAP_COVERAGE_IMPORT_REPORT.md section 8): the geometry catalog (bundle_manifest entry "geometry_catalog") ships the
    map files of a third-party conversion (MONSTER_INDEX_TEST/Maps: origin, version and licence UNKNOWN) and the
    GENERATED enrichment sidecars (enrichment/*.json) derived from the game's WZ data.
  GAME ASSETS, the right to distribute game-derived images (V1_LICENSING_STATUS.md section 2, row O): the map packs
    (maps/), the monster library (library/), the lab minimap titles (lab_titles/), the R-B8 monster sprites
    (rb8_catalog/), the Lie Detector header and the status-bar statistics labels and glyphs (msbot/assets), the
    Keyboard Mapping item icon pack (msbot/assets/keys/icons/: the game's ORIGINAL item, skill and function icons) and
    its catalog's item names (msbot/assets/keys/catalog.json, from the game's data; Keyboard Mapping C-6, 2026-12-09),
    the Keyboard Mapping Import reference data (msbot/assets/keys/scan/<client>/: the key settings window's anchor,
    empty-cell reference and label mask, cut from lab screenshots; bundled since the internal portable candidate,
    owner Option A, 2026-12-10, and distributed only once this gate is recorded), and the minimap pictures in the
    React interface. They are the game publisher's material, under no open-source licence.
"""

F08_UI_LIBRARY_DECISION = ("React is the only customer-facing UI; the legacy Classic Qt interface and QFluentWidgets "
                           "are removed from the customer distribution. User, 2026-12-07 (V1 final decisions).")
MAP_DATA_DISTRIBUTION_DECISION = ("Publication approved: the owner distributes the map geometry catalog and its "
                                  "WZ enrichment with MS Farm Bot, publicly through the existing GitHub Releases "
                                  "repository, as a closed beta, by the owner's decision and at the owner's risk "
                                  "(public distribution confirmed, O-7; publication of 0.1.5 approved, O-8). The "
                                  "owner's confirmation, not an independent legal verification. Rights NOT "
                                  "verified: no permission from the game publisher or from the conversion's "
                                  "author is on record. Owner (Nir), 2026-12-11 (release 0.1.5; recorded for "
                                  "release preparation on 2026-12-10).")
LGPL_SOURCE_DECISION = ("The LGPL route, no paid commercial licence, own source closed: the corresponding source of "
                        "the LGPL parts is made available from the same place as the installer, plus a written offer "
                        "valid for at least three years (release_build/lgpl_sources.py, notices/SOURCE_OFFER.txt); "
                        "the hosting place is chosen at packaging. User, 2026-12-07 (V1 final decisions).")
END_USER_TERMS_DECISION = ("notices/END_USER_TERMS.txt approved by the owner (Nir) on 2026-12-10 for release "
                           "preparation: governing law Israel; liability cap as proposed, subject to applicable "
                           "law; effective date = the date version 0.1.5 is first published. Lawyer review "
                           "status unknown: no legal review is claimed.")
GAME_ASSET_DISTRIBUTION_DECISION = ("Publication approved: the owner distributes the game-derived images listed "
                                    "above (map packs, "
                                    "monster library, lab titles, R-B8 sprites, statistics glyphs, Lie "
                                    "Detector header, minimap and setup-wizard pictures, the Keyboard Mapping "
                                    "icon pack and item names, the Import reference data) with MS Farm Bot, "
                                    "publicly through the existing GitHub Releases repository, as a closed "
                                    "beta, by the owner's decision and at the owner's risk (public "
                                    "distribution confirmed, O-7; publication of 0.1.5 approved, O-8). The "
                                    "owner's confirmation, not an independent legal verification. Rights NOT "
                                    "verified: no permission from the game publisher is on record. Owner "
                                    "(Nir), 2026-12-11 (release 0.1.5; recorded for release preparation on "
                                    "2026-12-10).")

# (constant, what it decides): every gate refuses a distributable build until the user records it.
GATES = (
    ("F08_UI_LIBRARY_DECISION", "F-08, QFluentWidgets removed from the customer build (verified)"),
    ("MAP_DATA_DISTRIBUTION_DECISION", "the right to distribute the map geometry and its WZ enrichment"),
    ("LGPL_SOURCE_DECISION", "how the source of the LGPL parts (Qt, Qt for Python, Qt WebEngine) is provided"),
    ("END_USER_TERMS_DECISION", "the end-user terms the installer shows"),
    ("GAME_ASSET_DISTRIBUTION_DECISION", "the right to distribute the game-derived images (map packs, monster library, "
                                         "lab titles, R-B8 sprites, statistics glyphs, minimap pictures, the Keyboard "
                                         "Mapping item icon pack and its catalog's item names)"),
)

# Gates the owner handles personally (user, 2026-12-07): {constant: (the owner's words, date)}. Status data only: such a
# gate stays CLOSED until its constant above is recorded, and open_gates() / the notices say "owner-managed, not
# verified". No code reads this as a resolution, and nothing here claims that a right was verified.
OWNER_MANAGED = {
    "GAME_ASSET_DISTRIBUTION_DECISION": ("Game images and map data: the owner handles these personally.", "2026-12-07"),
    "MAP_DATA_DISTRIBUTION_DECISION": ("Game images and map data: the owner handles these personally.", "2026-12-07"),
}
OWNER_MANAGED_LABEL = "owner-managed, not verified"


def _recorded(v):
    return isinstance(v, str) and bool(v.strip())


def recorded(name, value=None):
    """True once the user recorded the decision `name` (one of GATES; a non-empty text)."""
    if name not in dict(GATES):
        raise KeyError(f"no such decision gate: {name}")
    return _recorded(globals()[name] if value is None else value)


def describe(name):
    """What the gate `name` decides, with its status note: "[owner-managed, not verified: <owner's words>, <date>]"
    for an OWNER_MANAGED gate."""
    what = dict(GATES)[name]
    if name in OWNER_MANAGED:
        words, date = OWNER_MANAGED[name]
        what += f" [{OWNER_MANAGED_LABEL}: {words.rstrip('.')}, {date}]"
    return what


def open_gates():
    """[(constant, what it decides)] of every decision still unrecorded ([] = all recorded); an owner-managed gate's
    text carries describe()'s status note."""
    return [(name, describe(name)) for name, _ in GATES if not recorded(name)]


def f08_recorded(value=None):
    """True once the user recorded the F-08 decision (a non-empty text)."""
    return recorded("F08_UI_LIBRARY_DECISION", value)


def map_data_recorded(value=None):
    """True once the user recorded the map data distribution decision (a non-empty text)."""
    return recorded("MAP_DATA_DISTRIBUTION_DECISION", value)
