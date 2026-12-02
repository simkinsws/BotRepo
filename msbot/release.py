"""Which configuration is running: DEVELOPMENT / LAB or CUSTOMER / RELEASE.

Development / lab - a checkout run from source, as every launcher and tool of this repository does today:
    nothing changes. The authorized recording and diagnostic capabilities work as they always did: farm-run
    recordings, alert screenshots, start-up-check snapshots, R-B8 session measurements and evidence frames, the
    environment-controlled diagnostic recorder, and the lab tools' own (mandatory) evidence.

Customer / release - an installed, frozen build:
    privacy first. Frames are processed in RAM. No frame, screenshot or recording is written to disk unless the user
    consented in THIS session (settings 'diagnostic_recording'; never saved, so every start begins without it), and a
    consented recording is bounded.

The rule lives in one function, so the eventual installer needs no setting of its own and cannot forget one: a frozen
build IS the release configuration. MSBOT_RELEASE=1 selects it from source, to exercise it in tests and by hand.
Safety mechanisms, gates and authorization are not part of this module and do not depend on it."""
import os
import sys

RELEASE_ENV = "MSBOT_RELEASE"
RECORDING_ENV = "MSBOT_DIAGNOSTIC_RECORDING"

# Bounds of ONE consented recording in the release configuration. Development / lab recordings are not limited here.
RECORDING_LIMITS = {"series": 100_000,       # samples kept in RAM per measure (R-B8 session measurements)
                    "lines": 500_000,        # lines of one metrics file (about 50 MB)
                    "evidence": 3_000,       # evidence frames of one R-B8 session
                    "diag_frames": 18_000}   # frames of one diagnostic recording (about 20 min at 15 per second)


def is_release(env=None, frozen=None):
    """True in the customer / release configuration: a frozen (installed) build, or MSBOT_RELEASE=1."""
    env = os.environ if env is None else env
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    return bool(frozen) or env.get(RELEASE_ENV) == "1"


def recording_default(env=None, frozen=None):
    """The start value of the session setting 'diagnostic_recording' (may recordings be written to disk?).
    - MSBOT_DIAGNOSTIC_RECORDING=1 or =0: the explicit choice of whoever starts the program, in either configuration;
    - otherwise development / lab: True - the existing recording and evidence capabilities stay exactly as they are;
    - otherwise release: False - nothing is persisted without the user's consent."""
    env = os.environ if env is None else env
    choice = env.get(RECORDING_ENV)
    if choice in ("0", "1"):
        return choice == "1"
    return not is_release(env, frozen)


def recording_limits(env=None, frozen=None):
    """The bounds of one recording: RECORDING_LIMITS in the release configuration, None (as before) otherwise."""
    return dict(RECORDING_LIMITS) if is_release(env, frozen) else None
