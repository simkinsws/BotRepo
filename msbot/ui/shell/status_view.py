"""Plain-language view of the bot's state for the Dashboard (pure: no widgets, unit-tested).

Moved here from msbot/ui/modern/status.py (V1 React UI, 2026-12-07): the customer interface (the React shell) must not
import msbot.ui.modern (QFluentWidgets). msbot.ui.modern.status re-exports this module for the developer window.

Reads what the classic controller already knows (capture, last observation, farm loop snapshot, farm settings, map
guard) and turns it into: one headline with a semantic tone, six simple tiles, and the full technical details for the
collapsible Advanced diagnostics section. Nothing is computed that the bot does not already compute.

Display honesty (Dashboard WP2, owner-approved 2026-12-09; C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
DASHBOARD_REDESIGN_PREP.md section 3). Presentation only: nothing here feeds a decision, a key or a safety stop (those
read the engine observation and the executor, never these tiles).
- The instantaneous readings HP, MP and Monsters carry one of four states (Tile.kind): "fresh", "stale" (older than
  run_words.STALE_S, the Overlay's 0.8 s rule), "unavailable" (no usable value, or an unknown capture time; the reason
  is named) and "paused" (the game is not in front). Only "fresh" shows a value; the others show "—" and say why.
  The Character tile and the farm loop's Farming area tile (Inside / Outside, from the minimap marker) are readings of
  the same picture and follow the same rule (WP2 review m4); "Not calibrated" is a setup fact, not a reading.
- During a Smart Patrol input run Monsters is the run's own monster picture (R-B8, SmartPatrolStatus.monsters), judged
  by monster_source's rules, not the engine's per-frame list.
- View.kind names the situation in one word beside the unchanged texts (G5); View.mp is the MP reading (G1), kept out
  of the six tiles so that the tile grids stay as they are.
- The run's state words come from run_words (shared with Overlay V2, G8)."""
import math
import time
from dataclasses import dataclass, field
from functools import lru_cache
from types import SimpleNamespace

from ...farm import input as _inp                # stuck-key Part A: the pending-key texts (the registry, read only)
from ...farm.input import claim_free, live_texts, note_text, release_note, remedy
from ...smart_patrol.monster_source import FUTURE_TOL_S, NO_PICTURE_T, from_engine, from_rb8
from ..run_words import STALE_S, STATE_WORD

OK, INFO, WARN, BAD, IDLE = "ok", "info", "warn", "bad", "idle"     # semantic tones -> theme colours
FRESH, STALE, UNAVAILABLE, PAUSED = "fresh", "stale", "unavailable", "paused"    # a reading's state (Tile.kind)
UNKNOWN = "—"                                    # a value that is not known now: never 0, never the last value
PAUSED_SUB = "Paused — MapleStory is not in focus"   # one wording with FOCUS_PAUSED (WP2 review n4)
STALE_SUB = f"Stale — no new reading for over {STALE_S:g} s"
SP_MODES = ("smart_patrol", "smart_patrol_dry")  # settings_model.SMART_PATROL_MODES
RB8_MODE = "smart_patrol"                        # the input run: its monster picture is SmartPatrolStatus.monsters

# 0.1.3 finding 6: Smart Patrol's refusal for a client identified as Classic (FarmPanel.SP_CLASSIC is this text). It is
# defined here, in the pure status model, so the Smart Patrol tile can tell it from the other refusals without Qt.
SP_CLASSIC = ("Smart Patrol runs only on the Cosmic client. The game client is set to or identified as Classic "
              "(Settings > Game client). No input is sent.")


@dataclass
class Tile:
    key: str
    title: str
    value: str
    tone: str = IDLE
    sub: str = ""
    progress: float = None        # 0..1 for a small bar (HP)
    kind: str = ""                # a reading's state (FRESH / STALE / UNAVAILABLE / PAUSED); "" for the other tiles


@dataclass
class View:
    headline: str
    tone: str
    detail: str
    farming: bool
    capturing: bool
    tiles: list = field(default_factory=list)
    stats: list = field(default_factory=list)          # [(label, value)]
    advanced: list = field(default_factory=list)       # [(label, full technical text)]
    estop: str = ""
    kind: str = ""        # idle / connecting / ready / running / paused_focus / checking / stopped / stopped_safety /
                          # key_pending / estop: the situation the headline describes (G5)
    mp: Tile = None       # the MP reading (G1): the same rules as the HP tile; not one of the six tiles


SIMPLE = (                                             # technical reason prefix -> plain sentence
    ("game window is not in front", "Game window is not in front - click the game"),
    ("character not found", "Character not visible"),
    ("character not seen", "Character not visible"),
    ("monster list is cached", "Scanning for monsters"),
    ("holding: engaged target", "Waiting for the target to reappear"),
    ("no monster", "No monsters nearby"),
    ("observation is stale", "Waiting for a fresh picture"),
    ("no minimap position", "Minimap not visible"),
    ("outside the farming area", "Walking back into the farming area"),
    ("at the left boundary", "At the left edge"),
    ("at the right boundary", "At the right edge"),
    ("emergency stop", "Emergency stop"),
)


def simple(reason):
    r = (reason or "").strip()
    low = r.lower()
    for k, v in SIMPLE:
        if low.startswith(k) or k in low[:60]:
            return v
    if "LIE DETECTOR" in r:
        return "Lie Detector on screen - pass it by hand"
    if "WRONG MAP" in r:
        return "Wrong map - use Change map"
    if "MAP NOT CONFIRMED" in r:
        return "Map not confirmed - open the minimap"
    first = r.split(" - ")[0].split(". ")[0]
    return (first[:70] + "...") if len(first) > 70 else first


def target_name(target):
    """'slime dx +30 px (right)' -> ('slime', 30, 'right'); '-' -> None."""
    if not target or target == "-":
        return None
    parts = target.split()
    name = parts[0] if parts[0] != "HP" else "monster"
    try:
        dx = int(target.split("dx ")[1].split()[0])
    except (IndexError, ValueError):
        dx = None
    return name.replace("_", " "), dx


SOURCES = {"automatic": "Automatic", "manual": "Manual", "lab": "Lab"}


def client_text(client):
    """The game client for the Game tile: 'Cosmic (Automatic)', 'Classic (Manual)', 'Not identified yet'; '' without
    a msbot.client.describe() dict."""
    if not isinstance(client, dict):
        return ""
    if not client.get("client"):
        return client.get("label") or "Not identified yet"
    how = SOURCES.get(client.get("source"))
    return f"{client.get('label')} ({how})" if how else str(client.get("label"))


NOT_IN_FRONT = ("game window is not in front", "game window not in front")   # farm loop / Smart Patrol pause reasons
FOCUS_PAUSED = "Paused — MapleStory is not in focus"                      # V1 foreground safety (user, 2026-12-07)
FOCUS_BEGIN = "Click the MapleStory window to begin. "                    # W1 (F7): after Start the run waits for it
# (fix round item 6: only while the run has not started acting - SmartPatrolStatus.started is False; a focus pause
# later in the run, or a snapshot without that fact, keeps the earlier pause text)
FOCUS_CHECK = "Paused — checking MapleStory before resuming"
# The manual recovery procedure's step 3 (stuck_key_20261208/RESIDUAL_RISK_AFTER_PART_A.md section 3), shown after a
# stop whose note names a key that may still be down - the React detail only (the stop note and the phone push carry
# steps 1 and 2: input.remedy).
STILL_MOVES = "If the character still moves, press and release each movement key and the jump key once."


# ---------------------------------------------------------------- the instantaneous readings (G1, G7)
def _name(v):
    """A Status (or its name, or None) -> its name, or None."""
    return getattr(v, "value", v)


def _age(t, now):
    """now - t in seconds, or None when the time is unknown, not a finite number or later than now beyond rounding
    (another clock: monster_source C1)."""
    if t is None or isinstance(t, bool):
        return None
    try:
        a = float(now) - float(t)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(a) or a < -FUTURE_TOL_S:
        return None
    return max(0.0, a)


def reading_state(away, age, usable):
    """The state of one instantaneous reading. away: the game is not in front (its pixels are another window's);
    age: seconds since the capture of the picture it was read on, or None (unknown); usable: a value was read.
    FRESH exactly when monster_source.usable(...) would accept the picture at STALE_S (the decision's own rule)."""
    if away:
        return PAUSED
    if age is None:
        return UNAVAILABLE
    if age > STALE_S:
        return STALE
    return FRESH if usable else UNAVAILABLE


def picture_state(obs, now):
    """The state of a reading that is valid whenever it was taken (the character found or not, the minimap marker):
    the picture's own age and the game's focus decide (WP2 review m4)."""
    return reading_state(getattr(obs, "foreground", None) is False, _age(getattr(obs, "t", None), now), True)


BAR_WHY = {"NOT_CONFIGURED": "{} bar not calibrated", "EMPTY_OR_MISALIGNED": "{} bar not readable now",
           "OUT_OF_FRAME": "{} bar outside the game picture", "ERROR": "{} bar could not be read",
           "SKIPPED": "No game picture"}


def _not_shown(key, title, state, why, tone=IDLE):
    sub = PAUSED_SUB if state == PAUSED else STALE_SUB if state == STALE else why
    return Tile(key, title, UNKNOWN, tone if state == UNAVAILABLE else IDLE, sub, kind=state)


def vital_tile(key, title, obs, now, limit=None):
    """HP (limit: the run's stop level) or MP (limit None) from the observation: a value only when it was read (its
    status OK), on a picture at most STALE_S old, with the game in front."""
    v, st = getattr(obs, key, None), _name(getattr(obs, f"{key}_status", None))
    pct = getattr(v, "percent", None)
    age = _age(getattr(obs, "t", None), now)
    state = reading_state(getattr(obs, "foreground", None) is False, age, pct is not None and st in (None, "OK"))
    if state != FRESH:
        why = "Reading time unknown" if age is None else BAR_WHY.get(st, "{} bar not read").format(title)
        return _not_shown(key, title, state, why, WARN if limit is not None else IDLE)
    pct = float(pct)
    bar = max(0.0, min(1.0, pct / 100))
    if limit is None:
        return Tile(key, title, f"{pct:.0f}%", INFO, "", progress=bar, kind=FRESH)
    return Tile(key, title, f"{pct:.0f}%", OK if pct >= 50 else WARN if pct >= limit else BAD,
                f"Stops below {limit:.0f}%", progress=bar, kind=FRESH)


MONSTER_WHY = {"NOT_CONFIGURED": "No monsters set up for this map", "SKIPPED": "Monster scan not running",
               "ERROR": "The monster scan failed"}


# W1 C.5, the F1 hint (installed 0.1.2: an uncalibrated feet offset read every monster as "not on your level", so combat
# never fired). Display only, from the run's own figure (SmartPatrolStatus.off_level_s, app_run.off_level_stretch);
# nothing here is read by a decision. Shown on a current picture with monsters in it.
OFF_LEVEL_HINT_S = 20.0
OFF_LEVEL_HINT = "Recognised, none on your level for 20 s - check the feet calibration"


def monster_tile(obs, snap, now):
    """Monsters: during a Smart Patrol input run the run's own monster picture (R-B8: SmartPatrolStatus.monsters,
    monster_source.from_rb8), otherwise the engine's list (monster_source.from_engine); counted only when that picture
    is usable at STALE_S."""
    away = getattr(obs, "foreground", None) is False
    if snap is not None and getattr(snap, "running", False) and getattr(snap, "mode", None) == RB8_MODE:
        m = getattr(snap, "monsters", None)
        if not isinstance(m, dict):
            return _not_shown("monsters", "Monsters", PAUSED if away else UNAVAILABLE,
                              "No monster picture from the run yet")
        mv = from_rb8(SimpleNamespace(frame_t=m.get("frame_t"), status=m.get("status"),
                                      monsters=tuple(m.get("boxes") or ()), frame_id=m.get("frame", -1)))
        sub, why = "Seen by the run's monster scan", "The run's monster scan gave no usable list"
        off = getattr(snap, "off_level_s", None)
    else:
        if getattr(obs, "t", None) is None:
            return _not_shown("monsters", "Monsters", PAUSED if away else UNAVAILABLE, "Reading time unknown")
        st = _name(getattr(obs, "monsters_status", None))
        mv = from_engine(SimpleNamespace(monsters_status=st, monsters=tuple(getattr(obs, "monsters", ()) or ()),
                                         t=obs.t, monsters_age_s=getattr(obs, "monsters_age_s", 0.0),
                                         monsters_frame_id=getattr(obs, "monsters_frame_id", -1)))
        sub, why = "Visible around your character", MONSTER_WHY.get(st, "No usable monster scan")
        off = None
    age = _age(mv.picture_t, now) if mv.picture_t is not None and mv.picture_t > NO_PICTURE_T else None
    state = reading_state(away, age, mv.ok)
    if state != FRESH:
        return _not_shown("monsters", "Monsters", state, why if age is not None else "Picture time unknown")
    n = len(mv.monsters)
    if n and isinstance(off, (int, float)) and off >= OFF_LEVEL_HINT_S:     # W1 C.5: the F1 feet hint (display only)
        return Tile("monsters", "Monsters", OFF_LEVEL_HINT, WARN, f"{n} nearby - {sub.lower()}", kind=FRESH)
    return Tile("monsters", "Monsters", f"{n} nearby" if n else "None nearby", INFO if n else IDLE, sub, kind=FRESH)


@lru_cache(maxsize=1)
def _sp_min_hp():
    from ...smart_patrol.executor import SessionLimits      # lazily, as msbot.readiness: the session's own HP stop
    return SessionLimits().min_hp_pct


def hp_limit(cfg, snap, patrol):
    """The HP stop level of the run the HP tile talks about (G16): Smart Patrol's session limit in a Smart Patrol mode
    (the running run's mode, else the chosen mode: patrol is not None), the farm loop's otherwise."""
    running = snap is not None and getattr(snap, "running", False)
    if (getattr(snap, "mode", None) in SP_MODES) if running else patrol is not None:
        return _sp_min_hp()
    return cfg.min_hp_pct if cfg is not None else 30


def build(capturing, obs, snap, cfg, map_state, estop_reason="", labels=None, table=(), client=None, refocus=False,
          patrol=None, registry=None, now=None):
    """capturing: capture thread running; obs: latest Observation or None; snap: FarmLoop snapshot or None;
    cfg: FarmConfig; map_state: (status, expected_name, shown_name) from the map guard; labels: classic farm labels
    {name: text}; table: [(row, value, status, detail)] of the classic recognition table; client: the game client
    (msbot.client.describe()) for the Game tile, or None; refocus: the input mode still withholds keys after a focus
    pause until the game is checked (FarmPanel.focus_check_pending); patrol: a Smart Patrol mode is chosen - the
    FarmPanel.smart_patrol_map() result (map id, refusal or None), shown in the "area" tile instead of the farming
    edges (F-13), optionally with a third item, the tile's line (0.1.3: the map and how it is known); None: a FarmLoop
    mode (the edges tile as before). registry: the stuck-key KeyRegistry (default: the process-wide one) - with
    nothing pending every text below is unchanged. now: the host's monotonic clock (the observations' t), default
    time.monotonic() - the readings' age is judged at this moment."""
    now = time.monotonic() if now is None else now
    farming = bool(snap is not None and snap.running)
    away = getattr(obs, "foreground", None) is False
    # stuck-key Part A (Level 0): a stopped run whose stop reason names a key whose release may not have reached the
    # game - the note (which key, why, what to press) is shown in full, never cut or hidden, also after the user's Stop.
    # Review MAJOR-1 / the audit: while the registry still has such a key, no text below says the keys are released -
    # during a run (a focus pause included) the detail names the key and the remedy instead, and when no run is active
    # the note stays even after a later no-key run (its snapshot carries no note: it never touches the registry).
    # The focus-pause details name the manual remedy, not the run's own re-send (0.1.3-perf1 safety re-check R-5): the
    # re-send reaches only this run's game process, and a pending key of another game process is never re-sent.
    stuck = live_texts(_inp.REGISTRY if registry is None else registry)
    stopped = "" if snap is None or snap.running else (getattr(snap, "stopped_reason", "") or "")
    pending = release_note(stopped)
    base = stopped if pending is None else stopped[:len(stopped) - len(pending)].rstrip(" -")
    if pending is None and not farming and stuck is not None:
        pending = note_text(stuck)
    # ---------------- headline
    if estop_reason:
        head, tone, det, kind = "Emergency stop", BAD, f"{estop_reason} - reset it on the Farming page to continue", "estop"
        if pending:
            det += ". " + pending + " " + STILL_MOVES
    elif pending:
        first = "" if not base or base == "stopped by user (STOP FARM)" else simple(base).rstrip(".")
        head, tone, det = "Stopped", BAD, (f"{first}. {pending}" if first else pending) + " " + STILL_MOVES
        kind = "key_pending"
    elif farming and (away or (not refocus and any(k in (snap.reason or "").lower() for k in NOT_IN_FRONT))):
        begin = FOCUS_BEGIN if getattr(snap, "started", None) is False else ""
        head, tone, det = FOCUS_PAUSED, WARN, (begin + "All keys are released. The bot resumes by itself when "
                                               "MapleStory is in front again." if stuck is None else
                                               f"{stuck[0]} {remedy(stuck[1])} The bot resumes by itself when "
                                               f"MapleStory is in front again.")
        kind = "paused_focus"
    elif farming and refocus:
        head, tone, det, kind = FOCUS_CHECK, WARN, "No key is sent until the game is checked.", "checking"
        if stuck is not None:
            det += f" {stuck[0]} {remedy(stuck[1])}"
    elif farming:
        t = target_name(snap.target)
        st = snap.state
        kind = "running"
        if st == "ATTACK" and t:
            head, tone = f"Attacking {t[0]}", OK
        elif st == "APPROACH" and t:
            head, tone = f"Moving to {t[0]}", INFO
        elif st == "SEARCH":
            head, tone = "Searching for monsters", INFO
        elif st == "PAUSED":
            head, tone = "Paused", WARN
        elif st == "LATCHED":                   # Smart Patrol's functional stop (the Overlay's stop strip)
            head, tone, kind = STATE_WORD[st].capitalize(), BAD, "stopped"
        elif st in STATE_WORD and st != "-":    # G8: the run's own state in the Overlay's words (Traveling, Climbing...)
            head, tone = STATE_WORD[st].capitalize(), WARN if st == "LOCATED" else OK
        else:                                   # before the first decision, or a state the table does not know
            head, tone = "Farming", OK
        det = simple(snap.reason)
        if t and t[1] is not None and st in ("ATTACK", "APPROACH"):
            det = f"{t[0].capitalize()} {abs(t[1])} px to the {'right' if t[1] > 0 else 'left'}"
        if stuck is not None:                   # a key may still be down (from an earlier run): say so, not the reason
            tone, det = (WARN if tone in (OK, INFO) else tone), f"{stuck[0]} {remedy(stuck[1])}"
        if snap.mode == "dry_run":
            det += "  (Practice - no keys are pressed)"
        elif snap.mode == "smart_patrol_dry":
            det += "  (no-key run - no keys are pressed)"
    elif snap is not None and snap.stopped_reason and snap.stopped_reason != "stopped by user (STOP FARM)":
        msg = snap.stopped_reason
        bad = any(k in msg for k in ("LIE DETECTOR", "WRONG MAP", "MAP NOT CONFIRMED", "HP", "fell", "dropped",
                                     "character not seen", "latched",
                                     "character lost", "map not confirmed", "capture stalled",    # (Smart Patrol's)
                                     "LAB VERIFICATION LOST", "KEY-RELEASE GUARD LOST", "native fault"))   # (F-13)
        head, tone, det = "Stopped", BAD if bad else WARN, simple(msg)
        kind = "stopped_safety" if bad else "stopped"
    elif capturing and obs is None:
        head, tone, det, kind = "Connecting", INFO, "Looking for the game window...", "connecting"
    elif capturing and obs.capture.value != "OK":         # the headline follows the real capture state (= Game tile)
        cv = obs.capture.value
        head, tone, det = {
            "WINDOW_NOT_FOUND": ("Game not found", BAD, "MapleStory is not running or its window is closed. Start the "
                                                        "game - the bot keeps looking for it."),
            "WINDOW_MINIMIZED": ("Game is minimized", WARN, "Restore the MapleStory window - the bot keeps watching."),
        }.get(cv, ("No picture from the game", BAD, "The game window was found but no picture could be captured."))
        kind = "connecting"                               # the bot keeps looking / watching (the texts say so)
    elif capturing and obs.foreground is False:
        head, tone, det, kind = "Ready", WARN, "Connected, but the game is not in front - click the MapleStory window.", \
            "ready"
    elif capturing:
        head, tone, det, kind = "Ready", INFO, "Connected to the game. Press Start to farm.", "ready"
    else:
        head, tone, det, kind = "Ready", IDLE, "Press Start to connect to the game and farm.", "idle"
    # ---------------- tiles
    tiles = []
    if not capturing or obs is None:
        tiles.append(Tile("game", "Game", "Not connected", IDLE, "Connect to watch the game (no keys pressed)"))
    elif obs.capture.value != "OK":
        tiles.append(Tile("game", "Game", "Not found" if obs.capture.value == "WINDOW_NOT_FOUND" else "No picture", BAD,
                          {"WINDOW_MINIMIZED": "Game is minimized"}.get(obs.capture.value, "Is MapleStory running?")))
    elif obs.foreground is False:
        tiles.append(Tile("game", "Game", "Not in front", WARN, "Click the game window"))
    else:
        size = "%d x %d" % tuple(obs.frame_size) if getattr(obs, "frame_size", None) else "1366 x 768"
        which = client_text(client)
        tiles.append(Tile("game", "Game", "Connected", OK, f"{size} · {which}" if which else size))
    live = capturing and obs is not None and obs.capture.value == "OK"
    if not live:
        wait = "Shown when the game is visible" if capturing else "Shown after Connect or Start"
        tiles.append(Tile("character", "Character", "Waiting", IDLE, wait))
        for k, title in (("monsters", "Monsters"), ("hp", "HP")):
            tiles.append(Tile(k, title, "Waiting", IDLE, wait, kind=UNAVAILABLE))
        mp = Tile("mp", "MP", "Waiting", IDLE, wait, kind=UNAVAILABLE)
    else:
        p = obs.player
        seen = picture_state(obs, now)        # m4: "Found" / "Not visible" is a reading of this picture
        if p is None and _name(getattr(obs, "player_status", None)) == "NOT_CONFIGURED":     # G6: not set up, not hidden
            tiles.append(Tile("character", "Character", "Not calibrated", WARN, "Calibrate the character first"))
        elif seen != FRESH:
            tiles.append(_not_shown("character", "Character", seen, "Reading time unknown"))
        else:
            tiles.append(Tile("character", "Character", "Found" if p else "Not visible", OK if p else WARN,
                              f"Facing {p.facing}" if p else "Behind a window or on a ladder?", kind=FRESH))
        tiles.append(monster_tile(obs, snap, now))
        tiles.append(vital_tile("hp", "HP", obs, now, hp_limit(cfg, snap, patrol)))
        mp = vital_tile("mp", "MP", obs, now)
    # A2: this tile is the OPERATIONAL map check (the wrong-map guard against the selected setup) - unchanged values
    # and meaning. It never names the observed map; the screens show that separately (map_identity).
    ms, exp, shown = map_state if map_state else ("off", None, None)
    setup = f"Setup: {exp}" if exp else ""
    if ms == "ok":
        tiles.append(Tile("map", "Map check", "Confirmed", OK, setup))
    elif ms == "wrong":
        tiles.append(Tile("map", "Map check", "Wrong map", BAD, f"Game shows {shown}"))
    elif ms == "unseen":
        tiles.append(Tile("map", "Map check", "Not confirmed", WARN, "Open the minimap (M)"))
    else:
        tiles.append(Tile("map", "Map check", "Not checked", IDLE,
                          "Classic profile" if not exp else f"{setup} - not connected"))
    if patrol is not None:                    # F-13: Smart Patrol has no farming edges - the map's geometry instead
        mid, why = patrol[:2]
        note = patrol[2] if len(patrol) > 2 else None        # 0.1.3: the map and how it is known (map_facts.sp_status)
        if mid:
            tiles.append(Tile("area", "Smart Patrol", "Map geometry: ready", OK, note or f"Map {mid}"))
        elif why == SP_CLASSIC:                # finding 6: the client, not the map, is the reason - say so
            tiles.append(Tile("area", "Smart Patrol", "Cosmic client only", BAD, why))
        else:
            tiles.append(Tile("area", "Smart Patrol", "No map geometry", BAD, "Smart Patrol cannot run here"))
    elif cfg is None or cfg.left_bound is None or cfg.right_bound is None:
        tiles.append(Tile("area", "Farming area", "Edges not set", WARN, "Set LEFT and RIGHT on the Farming page"))
    elif not live or obs.marker is None:
        tiles.append(Tile("area", "Farming area", "Edges set", IDLE, f"Minimap x {cfg.left_bound:.0f}-{cfg.right_bound:.0f}"))
    elif picture_state(obs, now) != FRESH:        # m4: the marker is a reading of this picture
        tiles.append(_not_shown("area", "Farming area", picture_state(obs, now), "Reading time unknown"))
    else:
        x = obs.marker[0]
        inside = cfg.left_bound - 1 <= x <= cfg.right_bound + 1
        tiles.append(Tile("area", "Farming area", "Inside" if inside else "Outside", OK if inside else WARN,
                          f"{x - cfg.left_bound:.0f} from left, {cfg.right_bound - x:.0f} to right", kind=FRESH))
    stats = []
    if snap is not None and snap.mode == "smart_patrol":     # F-13 completion: the Smart Patrol input run's counters
        age = getattr(snap, "rb8_age_ms", None)
        native = str(getattr(snap, "native", "") or "-")
        stats = [("Verified level changes", str(getattr(snap, "verified", 0))),
                 ("Unverified", str(getattr(snap, "unverified", 0))), ("Attacks", str(snap.attacks)),
                 ("HP potions", str(getattr(snap, "hp_potions", 0))),
                 ("Native", native if len(native) <= 60 else native[:57] + "..."),   # DEGRADED / FAULT shown plainly
                 ("R-B8 picture", "-" if age is None else f"{age:.0f} ms")]
    elif snap is not None and snap.mode != "off":
        stats = [("Attacks", str(snap.attacks)), ("Walks", str(snap.pulses)), ("Turns", str(snap.turns))]
    adv = [(k, claim_free(v, stuck)) for k, v in (labels or {}).items() if v and v != "-"]
    adv += [(f"Recognition: {r}", " - ".join(x for x in (v, s, d) if x)) for r, v, s, d in table]
    return View(head, tone, det, farming, capturing, tiles, stats, adv, estop_reason, kind, mp)
