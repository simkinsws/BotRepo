"""Structured, immutable observations: the ONLY thing future decision/input engines will consume.

Rule: a value is present only when its status is OK. Failed or ambiguous recognition gives None, never a guess.
Coordinates are client pixels of the 1366x768 game frame (minimap positions are local to the minimap rectangle)."""
from dataclasses import asdict, dataclass, field
from enum import Enum


class Status(str, Enum):
    OK = "OK"
    NOT_CONFIGURED = "NOT_CONFIGURED"        # calibration missing (template / region not set)
    NOT_FOUND = "NOT_FOUND"                  # nothing passed the threshold
    AMBIGUOUS = "AMBIGUOUS"                  # several equally good candidates: refuse to choose
    TOO_MANY = "TOO_MANY"                    # suspiciously many matches: template probably too generic
    OUT_OF_FRAME = "OUT_OF_FRAME"            # configured region does not fit the frame
    EMPTY_OR_MISALIGNED = "EMPTY_OR_MISALIGNED"   # bar has no coloured column: empty or wrong region
    SKIPPED = "SKIPPED"                      # capture invalid: perception not run
    ERROR = "ERROR"                          # unexpected exception (logged)


class CaptureStatus(str, Enum):
    OK = "OK"
    WINDOW_NOT_FOUND = "WINDOW_NOT_FOUND"
    WINDOW_MINIMIZED = "WINDOW_MINIMIZED"
    WRONG_RESOLUTION = "WRONG_RESOLUTION"
    CAPTURE_FAILED = "CAPTURE_FAILED"
    EMPTY_FRAME = "EMPTY_FRAME"              # black / single-colour image (window covered, loading, minimised)
    SOURCE_ENDED = "SOURCE_ENDED"


@dataclass(frozen=True)
class PlayerObs:
    x: float                 # horizontal centre of the matched head template
    feet_y: float            # head top + calibrated head-to-feet offset
    box: tuple               # (x1, y1, x2, y2) of the matched head template
    confidence: float        # template score (NOT a probability)
    facing: str              # "left" | "right"
    # INV-78: the character's PHYSICAL screen x for rope geometry, or None when not known. The head template above is
    # the IDENTITY reference; its centre (x) is offset toward the facing side by an amount that depends on where the
    # head box was cropped. body_x removes that offset (engine.Engine._body: the axis the game mirrors the character
    # around, measured from the name tag, which the game draws centred and never mirrors).
    body_x: float = None


@dataclass(frozen=True)
class MonsterObs:
    name: str
    x: float
    feet_y: float
    box: tuple
    confidence: float
    facing: str


@dataclass(frozen=True)
class MinimapObs:
    rect: tuple              # (x1, y1, x2, y2) of the minimap content area in frame pixels
    source: str              # "auto" (detected in this frame) | "manual" (calibrated) | "previous" (last good auto)
    age_s: float = 0.0       # for source="previous": seconds since it was last detected
    marker_style: str = "classic"   # marker look find_marker used on this frame ("cosmic" in the lab client)


@dataclass(frozen=True)
class VitalObs:
    percent: float           # 0..100


@dataclass(frozen=True)
class Observation:
    frame_id: int
    t: float                 # time.monotonic() when the frame was captured
    capture: CaptureStatus
    capture_detail: str = ""
    frame_size: tuple = (0, 0)
    foreground: bool = None  # game window in front (None = unknown, e.g. screenshot file)
    player: PlayerObs = None
    player_status: Status = Status.SKIPPED
    player_detail: str = ""
    player_source: str = ""             # "head" | "tracked" | "name" (name-tag reference) | "" (none)
    name_box: tuple = None             # best name-tag match (debug overlay), or None
    name_score: float = 0.0
    monsters: tuple = ()
    monsters_status: Status = Status.SKIPPED
    monsters_detail: str = ""
    monsters_fresh: bool = False         # True only if matched on THIS frame
    monsters_frame_id: int = -1          # frame the monster list was matched on
    monsters_age_s: float = 0.0
    monster_bars: tuple = ()             # MonsterObs (name "HP bar") from monster HP bars found in THIS frame near
                                         # the character: fresh evidence of a monster being fought (Gate C)
    minimap: MinimapObs = None
    minimap_status: Status = Status.SKIPPED
    minimap_detail: str = ""
    marker: tuple = None                 # (x, y) local to minimap.rect
    marker_status: Status = Status.SKIPPED
    marker_detail: str = ""
    hp: VitalObs = None
    hp_status: Status = Status.SKIPPED
    hp_detail: str = ""
    mp: VitalObs = None
    mp_status: Status = Status.SKIPPED
    mp_detail: str = ""
    timings_ms: dict = field(default_factory=dict)
    # INV-78, player.body_x: "mirror" (both facings learned) | "name" (this facing only: the name-tag centre) | "" (not
    # known: rope geometry uses the head x). LAST, so no positional construction of the fields above shifts.
    body_source: str = ""

    def age(self, now):
        return now - self.t

    def to_dict(self):
        d = asdict(self)
        for k, v in list(d.items()):
            if isinstance(v, Enum):
                d[k] = v.value
        return d
