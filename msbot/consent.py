"""Consent to diagnostic recording, independent of any UI framework (R2 foundation, 2026-12-06).

The rule itself lives in msbot.release and msbot.settings_model: in the customer / release configuration the session
setting 'diagnostic_recording' starts off, is never saved, and is switched on only with release.USER_CONSENT. This
module is the ONE place that passes that token, and only after a UI asked the user:

    service = ConsentService(settings_model, store.root)
    service.disclosure()       # the facts a UI must show BEFORE asking (Disclosure.text() renders them)
    service.request(ask)       # ask(disclosure) is the UI's question; only the bool True from an explicit user action
                               # is consent - False, None, 1, "yes", any other value or an exception is a refusal
    service.withdraw()         # switches recording off again (no token needed)
    service.state()            # not asked / given / refused / withdrawn, with the time, for the UI

- A full recording budget refuses WITHOUT asking (and enables nothing).
- Consent lasts for this program session only: the setting is never saved, so the next start asks again.
- The program never deletes a recording; the user removes old ones.
- The service never exposes the token (no attribute, result or argument carries it), writes nothing to disk and logs
  one line per consent event (given, refused, withdrawn), without personal data or paths.
- request() and withdraw() run on the settings model's owner thread (SettingsModel.set requires it).

Not here (M8, the user's decision): the consent control, its wording and its place in the UI, and recording retention
(F-04). No UI may call this service until that control exists; tests/test_recording_consent pins that. Pure Python:
no Qt or other UI import."""
import dataclasses
import logging
import time
from pathlib import Path

from . import release

log = logging.getLogger("msbot.consent")

NOT_ASKED, GIVEN, REFUSED, WITHDRAWN = "not asked", "given", "refused", "withdrawn"
# The bounds of release.recording_limits(), in words. A bound without a label is shown by its name.
LIMIT_LABELS = {"lines": "lines of one measurement file",
                "evidence": "evidence pictures of one recognition session",
                "series": "measurement samples kept in memory per measure"}
CONTENTS = ("Pictures of the game window (screenshots and cut-outs of frames) and logs of what the program measured "
            "and decided.")
SESSION_ONLY = ("Your consent lasts for this program session only. It is never saved: the next start asks again.")
NO_DELETION = ("The program never deletes a recording. You remove old recordings yourself; while the storage is full, "
               "no new recording starts.")
WITHDRAW = ("To withdraw, switch diagnostic recording off with the same control, or close the program. No new "
            "recording starts after that.")


def _mb(n):
    return f"{n / 2 ** 20:,.0f} MB"


def _location(root, env):
    """Where the recordings go, without the user's name: the per-user folder as %LOCALAPPDATA%, the checkout as
    <program folder>, anything else only as "the program's data folder"."""
    root = Path(root).resolve()
    for base, shown in ((release.user_folder(env), "%LOCALAPPDATA%\\" + release.APP_DIR_NAME),
                        (release.SOURCE_ROOT, "<program folder>")):
        try:
            rel = root.relative_to(Path(base).resolve())
        except ValueError:
            continue
        return "\\".join((shown,) + rel.parts)
    return "the program's data folder"


@dataclasses.dataclass(frozen=True)
class Disclosure:
    """What any UI must show before asking for consent. No personal data: folders are shown by placeholder."""
    release: bool                     # the customer / release configuration (consent required)
    contents: str                     # what a recording contains
    location: str                     # the data folder the recordings go to (placeholder form)
    folders: tuple                    # the recording folders below it (release.RECORDING_FOLDERS)
    limits: tuple | None              # ((name, bound), ...) of ONE recording; None = not limited (development / lab)
    budget_bytes: int | None          # all recordings together; None = no budget (development / lab)
    used_bytes: int                   # stored now
    free_bytes: int | None            # left in the budget now; None = no budget
    room: bool                        # may a new recording start now (release.recording_room)
    room_detail: str                  # why not, when room is False
    session_only: str = SESSION_ONLY
    deletion: str = NO_DELETION
    withdraw: str = WITHDRAW

    def text(self):
        """The disclosure as plain text, for any UI."""
        if self.limits is None:
            limits = "none (development / lab configuration)"
        else:
            limits = "; ".join(f"{bound:,} {LIMIT_LABELS.get(name, name)}" for name, bound in self.limits)
        if self.budget_bytes is None:
            budget = "no budget (development / lab configuration)"
        else:
            budget = f"{_mb(self.budget_bytes)}; free now: {_mb(self.free_bytes)}"
        lines = ["Diagnostic recording",
                 f"What is recorded: {self.contents}",
                 f"Where: {self.location}, in the folders {', '.join(self.folders)}.",
                 f"Limits of one recording: {limits}.",
                 f"Storage for all recordings together: {budget}."]
        if not self.room:
            lines.append(f"No new recording can start now: {self.room_detail}.")
        return "\n".join(lines + [self.session_only, self.deletion, self.withdraw])


@dataclasses.dataclass(frozen=True)
class ConsentResult:
    granted: bool                     # recording may be written in this session
    reason: str                       # "given", "already on", "declined", "no room, not asked: ...", "ask failed: ..."


@dataclasses.dataclass(frozen=True)
class ConsentState:
    status: str                       # NOT_ASKED, GIVEN, REFUSED or WITHDRAWN (the last consent event)
    at: float | None                  # the service clock's time of that event; None while not asked
    reason: str                       # the event's reason ("" while not asked)
    recording: bool                   # the setting now: may this session write recordings
    required: bool                    # consent is required (release configuration)


class ConsentService:
    """Asks for, records and withdraws the consent to diagnostic recording of ONE program session. `settings` is the
    session's SettingsModel, `root` its data folder (store.root). env / frozen select the configuration as in
    msbot.release (None: the running program's); production passes neither."""

    def __init__(self, settings, root, env=None, frozen=None, clock=time.monotonic):
        self._settings, self._root, self._env, self._frozen, self._clock = settings, Path(root), env, frozen, clock
        self._status, self._at, self._reason = NOT_ASKED, None, ""
        self._asking = False

    def disclosure(self):
        env, frozen = self._env, self._frozen
        is_release = release.is_release(env, frozen)
        limits = release.recording_limits(env, frozen)
        room, detail = release.recording_room(self._root, env, frozen)
        used = release.recorded_bytes(self._root)
        budget = release.RECORDING_BUDGET_BYTES if is_release else None
        return Disclosure(release=is_release, contents=CONTENTS, location=_location(self._root, env),
                          folders=tuple(release.RECORDING_FOLDERS),
                          limits=None if limits is None else tuple(sorted(limits.items())),
                          budget_bytes=budget, used_bytes=used,
                          free_bytes=None if budget is None else max(0, budget - used),
                          room=room, room_detail=detail)

    def request(self, ask):
        """Ask the user through `ask(disclosure)`. Only `ask(...) is True` is consent; every other answer, and an
        exception raised by `ask`, is a refusal and leaves recording off. A full budget refuses without asking."""
        if self._recording():
            return ConsentResult(True, "already on")
        if self._asking:                                     # one question at a time (a nested call from the dialog)
            return ConsentResult(False, "a consent question is already open")
        d = self.disclosure()
        if not d.room:
            return self._refused(f"no room, not asked: {d.room_detail}")
        self._asking = True
        try:
            answer = ask(d)
        except Exception as e:                               # the type only: a message can carry paths
            return self._refused(f"ask failed: {type(e).__name__}")
        finally:
            self._asking = False
        if answer is not True:
            return self._refused("declined")
        self._settings.set("diagnostic_recording", True, source=release.USER_CONSENT)
        self._event(GIVEN, "given")
        return ConsentResult(True, "given")

    def withdraw(self):
        """Switch recording off. Returns True if it was on."""
        if not self._recording():
            return False
        self._settings.set("diagnostic_recording", False)
        self._event(WITHDRAWN, "withdrawn")
        return True

    def state(self):
        if self._status == GIVEN and not self._recording():  # switched off elsewhere: consent no longer stands
            self._event(WITHDRAWN, "switched off outside the consent service")
        return ConsentState(self._status, self._at, self._reason, self._recording(),
                            release.is_release(self._env, self._frozen))

    # ------------------------------------------------------------------ internals
    def _recording(self):
        return self._settings.get("diagnostic_recording") is True

    def _refused(self, reason):
        self._event(REFUSED, reason)
        return ConsentResult(False, reason)

    def _event(self, status, reason):
        self._status, self._at, self._reason = status, self._clock(), reason
        log.info("diagnostic recording consent %s%s", status, "" if reason == status else f" ({reason})")
