"""Which configuration is running: DEVELOPMENT / LAB or CUSTOMER / RELEASE.

Development / lab - a checkout run from source, as every launcher and tool of this repository does today:
    nothing changes. The authorized recording and diagnostic capabilities work as they always did: farm-run
    recordings, alert screenshots, start-up-check snapshots, R-B8 session measurements and evidence frames, the
    environment-controlled diagnostic recorder and decision log, and the lab tools' own (mandatory) evidence.
    Nothing is limited and nothing is ever deleted.

Customer / release - an installed, frozen build:
    privacy first. Frames are processed in RAM. No frame, screenshot or recording is written to disk unless the USER
    consented in THIS session, in the running program:
      - the session setting 'diagnostic_recording' starts False and is never saved;
      - NO environment variable can switch recording on (a variable can be set by accident, by another program or
        for a whole machine - that is not consent):
          MSBOT_DIAGNOSTIC_RECORDING   ignored (the setting starts False whatever it says);
          MSBOT_DIAG_RECORD            ignored (the every-frame recorder is a development / lab tool);
          MSBOT_SMART_PATROL_DRY       ignored (the decision log is a development / lab tool);
          MSBOT_RB8_EVIDENCE           alone writes nothing; it only adds evidence frames to a CONSENTED recording;
          MSBOT_RELEASE=0              does not turn a frozen build into a development one;
      - the setting can be switched on only with the USER_CONSENT token, which the (future) consent control passes
        after asking the user - no other code path can enable it;
      - one recording is bounded (RECORDING_LIMITS) and all recordings together have a storage budget
        (RECORDING_BUDGET_BYTES). The program never deletes a recording: a full budget stops NEW recordings until
        the user removes old ones.

The rule lives in this one module, so the eventual installer needs no setting of its own and cannot forget one: a
frozen build IS the release configuration, whatever the environment says. MSBOT_RELEASE=1 selects it from source, to
exercise it in tests and by hand. Safety mechanisms, gates and authorization do not depend on this module."""
import logging
import os
import sys

log = logging.getLogger("msbot.release")
RELEASE_ENV = "MSBOT_RELEASE"
RECORDING_ENV = "MSBOT_DIAGNOSTIC_RECORDING"     # development / lab only: "0" switches the recordings off
USER_CONSENT = object()                          # passed as `source` by the control that asked the user (release)

# Bounds of ONE consented recording in the release configuration. Development / lab recordings are not limited.
RECORDING_LIMITS = {"series": 100_000,       # samples kept in RAM per measure (R-B8 session measurements)
                    "lines": 500_000,        # lines of one metrics file (about 50 MB)
                    "evidence": 3_000}       # evidence frames of one R-B8 session
# All consented recordings of a release installation together, checked before a NEW one starts (so the total can
# pass the budget by at most the one recording that was running). PROVISIONAL value: one full farm-run recording is
# about 90-135 MB (1,500 crops; measured on lab runs), so the budget holds roughly eight of them.
RECORDING_FOLDERS = ("farm_runs", "alerts", "diagnostics", "rb8_sessions")     # under the data folder
RECORDING_BUDGET_BYTES = 1024 ** 3


def is_release(env=None, frozen=None):
    """True in the customer / release configuration: a frozen (installed) build - whatever the environment says -
    or MSBOT_RELEASE=1 from source."""
    env = os.environ if env is None else env
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    return bool(frozen) or env.get(RELEASE_ENV) == "1"


def recording_default(env=None, frozen=None):
    """The start value of the session setting 'diagnostic_recording' (may recordings be written to disk?).
    - release: ALWAYS False. Nothing in the environment changes that.
    - development / lab: True - the existing recording and evidence capabilities stay exactly as they are;
      MSBOT_DIAGNOSTIC_RECORDING=0 switches them off for one run."""
    env = os.environ if env is None else env
    if is_release(env, frozen):
        return False
    return env.get(RECORDING_ENV) != "0"


def may_enable_recording(source, env=None, frozen=None):
    """May 'diagnostic_recording' be switched ON by this caller? Development / lab: always. Release: only with the
    USER_CONSENT token - the control that asked the user."""
    return not is_release(env, frozen) or source is USER_CONSENT


def env_recorders_allowed(env=None, frozen=None):
    """May an environment variable alone start a recorder (MSBOT_DIAG_RECORD, MSBOT_SMART_PATROL_DRY)? Only in the
    development / lab configuration."""
    return not is_release(env, frozen)


def recording_limits(env=None, frozen=None):
    """The bounds of one recording: RECORDING_LIMITS in the release configuration, None (as before) otherwise."""
    return dict(RECORDING_LIMITS) if is_release(env, frozen) else None


def recorded_bytes(root):
    """Bytes of every recording stored under the data folder `root` (the folders the program records into)."""
    total, stack = 0, [os.path.join(str(root), f) for f in RECORDING_FOLDERS]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:                              # a folder that does not exist (yet) or cannot be read
            continue
    return total


def recording_room(root, env=None, frozen=None):
    """(room, detail). Development / lab: always (True, ""): no budget; lab evidence is never limited here.
    Release: True while the recordings already stored are below RECORDING_BUDGET_BYTES. Nothing is deleted by the
    program - when the budget is used up, new recordings do not start until the user removes old ones."""
    if not is_release(env, frozen):
        return True, ""
    used = recorded_bytes(root)
    if used < RECORDING_BUDGET_BYTES:
        return True, ""
    why = (f"recording storage is full ({used / 2 ** 20:.0f} MB of {RECORDING_BUDGET_BYTES / 2 ** 20:.0f} MB): "
           f"remove old recordings to record again")
    log.warning("no new recording: %s", why)
    return False, why
