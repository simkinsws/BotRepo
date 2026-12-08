"""Plain-language view of the bot's state for the Dashboard (pure: no widgets, unit-tested).

Moved here from msbot/ui/modern/status.py (V1 React UI, 2026-12-07): the customer interface (the React shell) must not
import msbot.ui.modern (QFluentWidgets). msbot.ui.modern.status re-exports this module for the developer window.

Reads what the classic controller already knows (capture, last observation, farm loop snapshot, farm settings, map
guard) and turns it into: one headline with a semantic tone, six simple tiles, and the full technical details for the
collapsible Advanced diagnostics section. Nothing is computed that the bot does not already compute."""
from dataclasses import dataclass, field

from ...farm import input as _inp                # stuck-key Part A: the pending-key texts (the registry, read only)
from ...farm.input import claim_free, live_texts, note_text, release_note, remedy

OK, INFO, WARN, BAD, IDLE = "ok", "info", "warn", "bad", "idle"     # semantic tones -> theme colours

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
FOCUS_CHECK = "Paused — checking MapleStory before resuming"
# The manual recovery procedure's step 3 (stuck_key_20261208/RESIDUAL_RISK_AFTER_PART_A.md section 3), shown after a
# stop whose note names a key that may still be down - the React detail only (the stop note and the phone push carry
# steps 1 and 2: input.remedy).
STILL_MOVES = "If the character still moves, press and release each movement key and the jump key once."
# During a run's focus pause (safety re-check N-3): the run itself sends the pending key's release again as soon as the
# game is in front, before any key-down (input.InputEngine.reconfirm) - no manual step is asked for mid-run (a manual
# press would overlap the re-send: residual risk R1). After the stop, the stop note asks for the manual remedy.
RESENDS = ("The bot sends that release again as soon as MapleStory is in front, before it presses any key, then "
           "resumes by itself.")


def build(capturing, obs, snap, cfg, map_state, estop_reason="", labels=None, table=(), client=None, refocus=False,
          patrol=None, registry=None):
    """capturing: capture thread running; obs: latest Observation or None; snap: FarmLoop snapshot or None;
    cfg: FarmConfig; map_state: (status, expected_name, shown_name) from the map guard; labels: classic farm labels
    {name: text}; table: [(row, value, status, detail)] of the classic recognition table; client: the game client
    (msbot.client.describe()) for the Game tile, or None; refocus: the input mode still withholds keys after a focus
    pause until the game is checked (FarmPanel.focus_check_pending); patrol: a Smart Patrol mode is chosen - the
    FarmPanel.smart_patrol_map() result (map id, refusal or None), shown in the "area" tile instead of the farming
    edges (F-13), optionally with a third item, the tile's line (0.1.3: the map and how it is known); None: a FarmLoop
    mode (the edges tile as before). registry: the stuck-key KeyRegistry (default: the process-wide one) - with
    nothing pending every text below is unchanged."""
    farming = bool(snap is not None and snap.running)
    away = getattr(obs, "foreground", None) is False
    # stuck-key Part A (Level 0): a stopped run whose stop reason names a key whose release may not have reached the
    # game - the note (which key, why, what to press) is shown in full, never cut or hidden, also after the user's Stop.
    # Review MAJOR-1 / the audit: while the registry still has such a key, no text below says the keys are released -
    # during a run (a focus pause included) the detail names the key and the remedy instead, and when no run is active
    # the note stays even after a later no-key run (its snapshot carries no note: it never touches the registry).
    stuck = live_texts(_inp.REGISTRY if registry is None else registry)
    stopped = "" if snap is None or snap.running else (getattr(snap, "stopped_reason", "") or "")
    pending = release_note(stopped)
    base = stopped if pending is None else stopped[:len(stopped) - len(pending)].rstrip(" -")
    if pending is None and not farming and stuck is not None:
        pending = note_text(stuck)
    # ---------------- headline
    if estop_reason:
        head, tone, det = "Emergency stop", BAD, f"{estop_reason} - reset it on the Farming page to continue"
        if pending:
            det += ". " + pending + " " + STILL_MOVES
    elif pending:
        first = "" if not base or base == "stopped by user (STOP FARM)" else simple(base).rstrip(".")
        head, tone, det = "Stopped", BAD, (f"{first}. {pending}" if first else pending) + " " + STILL_MOVES
    elif farming and (away or (not refocus and any(k in (snap.reason or "").lower() for k in NOT_IN_FRONT))):
        head, tone, det = FOCUS_PAUSED, WARN, ("All keys are released. The bot resumes by itself when MapleStory is in "
                                               "front again." if stuck is None else f"{stuck[0]} {RESENDS}")
    elif farming and refocus:
        head, tone, det = FOCUS_CHECK, WARN, "No key is sent until the game is checked."
        if stuck is not None:
            det += f" {stuck[0]} {RESENDS}"
    elif farming:
        t = target_name(snap.target)
        st = snap.state
        if st == "ATTACK" and t:
            head, tone = f"Attacking {t[0]}", OK
        elif st == "APPROACH" and t:
            head, tone = f"Moving to {t[0]}", INFO
        elif st == "SEARCH":
            head, tone = "Searching for monsters", INFO
        elif st == "PAUSED":
            head, tone = "Paused", WARN
        else:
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
    elif capturing and obs is None:
        head, tone, det = "Connecting", INFO, "Looking for the game window..."
    elif capturing and obs.capture.value != "OK":         # the headline follows the real capture state (= Game tile)
        cv = obs.capture.value
        head, tone, det = {
            "WINDOW_NOT_FOUND": ("Game not found", BAD, "MapleStory is not running or its window is closed. Start the "
                                                        "game - the bot keeps looking for it."),
            "WINDOW_MINIMIZED": ("Game is minimized", WARN, "Restore the MapleStory window - the bot keeps watching."),
        }.get(cv, ("No picture from the game", BAD, "The game window was found but no picture could be captured."))
    elif capturing and obs.foreground is False:
        head, tone, det = "Ready", WARN, "Connected, but the game is not in front - click the MapleStory window."
    elif capturing:
        head, tone, det = "Ready", INFO, "Connected to the game. Press Start to farm."
    else:
        head, tone, det = "Ready", IDLE, "Press Start to connect to the game and farm."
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
        for k, title in (("character", "Character"), ("monsters", "Monsters"), ("hp", "HP")):
            tiles.append(Tile(k, title, "Waiting", IDLE, "Shown when the game is visible" if capturing else "Shown after Connect or Start"))
    else:
        p = obs.player
        tiles.append(Tile("character", "Character", "Found" if p else "Not visible", OK if p else WARN,
                          f"Facing {p.facing}" if p else "Behind a window or on a ladder?"))
        n = len(obs.monsters)
        tiles.append(Tile("monsters", "Monsters", f"{n} nearby" if n else "None nearby", INFO if n else IDLE,
                          "Visible around your character"))
        hp = obs.hp.percent if obs.hp is not None else None
        if hp is None:
            tiles.append(Tile("hp", "HP", "Unknown", WARN, "HP bar not read"))
        else:
            lim = cfg.min_hp_pct if cfg is not None else 30
            tiles.append(Tile("hp", "HP", f"{hp:.0f}%", OK if hp >= 50 else WARN if hp >= lim else BAD,
                              f"Stops below {lim:.0f}%", progress=max(0.0, min(1.0, hp / 100))))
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
    else:
        x = obs.marker[0]
        inside = cfg.left_bound - 1 <= x <= cfg.right_bound + 1
        tiles.append(Tile("area", "Farming area", "Inside" if inside else "Outside", OK if inside else WARN,
                          f"{x - cfg.left_bound:.0f} from left, {cfg.right_bound - x:.0f} to right"))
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
    return View(head, tone, det, farming, capturing, tiles, stats, adv, estop_reason)
