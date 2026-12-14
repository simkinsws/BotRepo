"""Smart Patrol readiness (release 0.1.3, package C1; plan C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/RELEASE_0_1_3_PLAN.md,
section 0.3, approved by the user 2026-12-07).

ONE function, evaluate(), tells whether Smart Patrol can start and what the user still has to do. Every item is read
from an EXISTING source and says what was checked (its evidence). Nothing here captures a picture, recognises
anything, sends a key or writes a file: the live items read the observation the application already has.

Report (JSON-able; the onboarding wizard and the Farming page read it; the contract is fixed):
  {"items": [item, ...] in wizard order, "start_ok": bool, "blocking": [item id, ...]}
  item = {"id", "label", "level": mandatory | recommended | optional,
          "status": ready | action_required | unavailable | not_verified,
          "reason" (plain short text), "evidence" (what was checked), "fix" (a wizard step id, or None)}
  The capability rows (cap_<name>) also carry "requested", "approved" and "effective" (bool; None = not verified).
  The keys item also carries "advisory": the recalibration advisory (Keyboard Mapping spec 4.3 item 3, keys_advisory)
  or None. It is INFORMATIONAL (D-6 (a)): it never changes a status, start_ok or "blocking", so it never refuses a
  Start and never opens the onboarding wizard (its first-run rule reads statuses only).
start_ok is False exactly when a MANDATORY item is action_required, or unavailable (only game_input ever is: nothing
a setup step can change); "blocking" lists those items in order. A not_verified item (no current picture, nothing loaded
yet) never blocks: the session's own run-time guards stay the authority (the registration start gate, 'character
lost', 'HP unreadable', 'map not confirmed').

Levels, from the engine's verified behaviour (code read 2026-12-07):
  connection      mandatory    no picture, no Smart Patrol (capture.WindowSource; status_view's Game tile states).
                               Blocks only when the capture is off or a current picture has the wrong window size; a
                               closed / minimized window is reported, not blocking (S1 checks the window at Start)
  map             mandatory    FarmPanel.smart_patrol_map / sp_identity / start_check_map: the existing map rules
  minimap         mandatory    registration and localisation read the minimap and its marker; without them the run's
                               start gate refuses and 'map not confirmed' stops (smart_patrol/executor.py)
  character_head  mandatory    no head template = obs.player None on every frame: 'character missing', then the
                               'character lost' stop after lost_stop_s (perception/character.py _detect_all;
                               smart_patrol/executor.py _tick) - installed 0.1.2 run 1
  character_feet  mandatory    feet_y = head top + feet_offset (perception/character.py): combat's level test
                               (controller._on_platform, level_tol_px), the F1 sightings and the top-entry rope band
                               (rope_screen.top_entry_hit, feet_y + TOP_ROWS) all read it - installed 0.1.2 run 2.
                               It is measured FROM the head box: a head picture changed after the feet point was set
                               (CharacterConfig.feet_head != config.head_print) is action_required (INV-78, owner
                               2026-12-11: outdated calibration never passes silently). No recorded head (set before
                               0.1.5): judged as before, and the evidence says it is not recorded.
  character_name  mandatory    INV-78 (owner D-2, 2026-12-11): Smart Patrol's rope entries take the character's
                               physical x from the name tag (engine.Engine._body, the axis the game mirrors the
                               character around); without it they would use the head-box centre, which moves with the
                               crop (owner's 10x8 crop: 6.5 px). It also supplies the position when the head is lost
                               (engine._name_step) and enables L1b covered-head tracking (character._track_covered).
                               Same head rule as the feet (CharacterConfig.name_head). Live: not_verified (explained,
                               never blocking) while a current picture shows the engine has not measured the position
                               from it on this connection (Observation.body_source "").
  hp_bar          mandatory    HP unreadable for hp_unreadable_s stops the session; combat pauses on every frame
                               without an HP reading (smart_patrol/executor.py _tick)
  mp_bar          mandatory    the approved 0.1.3 acceptance K-2 (HP and MP regions; RELEASE_0_1_3_PLAN.md 0.5).
                               The engine alone would allow recommended: Smart Patrol never reads MP for a decision
                               (executor logs it only) and MP potions are always off (app_config.MP_NOTE) - while an
                               app run may use neither the 0.1.6 C2 combat skill nor MP potions (app_config.skill_live /
                               mp_live: the live constant AND the run authorization naming it); otherwise MP decides
                               (the skill's MP rule, MP potions) and the bar's note says so (_mp_use_note)
  keys            mandatory    app_config.resolve's refusal (the keys the enabled capabilities need)
  monster_data    mandatory with combat, else optional: combat without an R-B8 picture of the map stops the run
                               ('no usable monster picture', monster_source.usable). Read from an already loaded
                               catalog, else read-only from the catalog's map index and cache (catalog_status)
  cap_<name>      optional     the user's switches (app_config.CAPABILITIES): requested / approved / effective
  game_input      mandatory    ONLY when the caller asks (evaluate's game_input; the UI's report: FarmPanel.sp_readiness
                               (check_input=True)), right after connection. Release review M-3 (owner, 2026-12-10:
                               "Customer-facing availability and readiness must be truthful"): whether Smart Patrol may
                               send game input here, from the Start chain's OWN pre-checks (FarmPanel.sp_game_input: the
                               lab verification's new-access check, lab_verification.verify V0-V4, every configuration;
                               then, in development only, S1 msbot.farm.input.input_blocked_reason). Read only:
                               readiness reports, the Start chain refuses (it runs those checks itself BEFORE readiness,
                               so its decisions are unchanged). Available: NO item, so the report is exactly what it was.
                               Refused by V2, the account (V2-E, owner 2026-12-14: not entitled, not signed in, ...):
                               unavailable with the account's own refusal text (GAME_INPUT_ACCOUNT), and the
                               capabilities read "On - NOT READY: <it>", as for the window checks below.
                               Not available, decided WITHOUT the game window (V0-V1, S1's environment): unavailable
                               (blocks: no Fix step), GAME_INPUT_OFF, and every switched-on capability reads
                               CAP_NO_INPUT. Refused by the game window checks (V3 / V4, S1's window checks: minimized,
                               the client size, no server connection, ...; review R-m1): unavailable (blocks: no Fix
                               step) with that gate's own text, and the capabilities read "On - NOT READY: <it>". Only
                               the window checks left (no game window yet: V3 / V4 run once connected): not_verified,
                               never blocking.
  cap_native      the self-test (native_test): "checked at Start" until the process's native matcher has run its
                  start-up self-test (R-B8 load: the Start, or the run's preparation); then its real result.
  combat_skill    optional     0.1.6 C1 (M6.1): INFORMATIONAL ONLY, never blocking (optional: never in "blocking", and no
                               consumer of the report - the wizard's step / first-run / Finish rules, the Dashboard's
                               readiness line and capability rows - reads it). In the report ONLY when keys_root is given
                               and a combat skill is switched on (combat.json) or its setting cannot be read; last, after
                               the capability rows, so every other item keeps its place. Read through combat_config
                               (the saved skill, its Keyboard Mapping key, its range with the source label). Switched on
                               and on exactly one free key the bot can press: unavailable (nothing presses it in this
                               version). Any problem (D-7: several keys, no key, a key the bot cannot press or one with
                               another job, an unknown id, not a combat skill, unreadable keys or a damaged setting):
                               action_required, fix "keys" for a key problem, else None. A setting this version leaves
                               unchanged (another version's format, a file it cannot read: combat_config.kept):
                               unavailable. A check that fails: not_verified. Never raises. No text claims the skill is used or that the bot attacks
                               (combat_config.NOT_USED_YET). 0.1.6 C2: only while an app run may press the skill
                               (app_config.skill_live: SKILL_ATTACK_LIVE_APPROVED - True in 0.1.6 - AND the run
                               authorization naming "skill"; never the constant alone) an ok key is ready
                               (combat_config.USED_TEXT) and the unchecked text says the Attack key is used
                               (combat_skill_unchecked()).
  jump_attack     optional     0.1.6 C3: INFORMATIONAL ONLY, never blocking, last (after combat_skill). In the report
                               ONLY when keys_root is given, jump attacks are switched on (combat_config.jump_on: ON by
                               default - no combat.json or no field -, off by []; a damaged file is combat_skill's
                               line) AND an app run may jump-attack (app_config.jump_live: JUMP_ATTACK_LIVE_APPROVED -
                               True in 0.1.6 - AND the run authorization naming "jump_attack"; never the constant
                               alone): then ready, text combat_config.jump_attack_text. 0.1.6 settings: with the switch
                               ON BY DEFAULT an item whenever it is on would add an "unavailable" line to every report
                               of a build that never jumps, so without jump_live the report is unchanged (the Farming
                               page's line says jump attacks are not used). No key of its own: the fixed jump key Alt,
                               the arrows and the Attack key (the keys / combat items judge those).
"""
import logging
import time

from .config import LEGACY_CLIENT, for_client, head_print
from .perception.auto_template import FEET_RANGE

log = logging.getLogger("msbot.readiness")

MANDATORY, RECOMMENDED, OPTIONAL = "mandatory", "recommended", "optional"
READY, ACTION, UNAVAILABLE, NOT_VERIFIED = "ready", "action_required", "unavailable", "not_verified"
STEPS = ("welcome", "connection", "map", "appearance", "feet", "name", "bars", "keys", "final")   # the wizard's step ids
STEP_TITLES = {"welcome": "Welcome", "connection": "Game connection", "map": "Map", "appearance": "Character head",
               "feet": "Character feet", "name": "Name tag", "bars": "HP and MP bars", "keys": "Keys",
               "final": "Final check"}
# Calibration dependencies (review minor 1; for the wizard, W2). The feet offset is measured from the head template's
# top; the name tag's stored offset from the head centre (name_dx) and from the feet (name_dy). A new head crop moves
# that reference, so after the 'appearance' step both are stale: redo the feet, then the name tag. A feet change alone
# keeps the name tag in place (calibration_flow moves name_dy with it); after a head re-crop that move is NOT a
# correction (the feet moved because the head did). Nothing here changes a profile.
REDO_AFTER = {"appearance": ("feet", "name")}


def redo_after(step):
    """The wizard steps whose stored values a change in `step` makes stale, in the order to redo them."""
    return REDO_AFTER.get(step, ())


CAP_IDS = {"combat": "cap_combat", "hp_potions": "cap_potions", "native": "cap_native",
           "stand_jump_grab": "cap_stand_jump_grab", "located_walk": "cap_located_walk"}
# the items a capability needs beyond Smart Patrol itself (its "NOT READY" reason is the first of them not ready).
# game_input first: no capability of the input run acts without it. It is in the report only when the caller asked and
# game input is not (yet) available, so everywhere else these needs are exactly the earlier ones.
GAME_INPUT = "game_input"
CAP_NEEDS = {"combat": (GAME_INPUT, "character_head", "character_feet", "hp_bar", "monster_data", "keys"),
             "hp_potions": (GAME_INPUT, "hp_bar", "keys"), "native": (GAME_INPUT,), "stand_jump_grab": (GAME_INPUT,),
             "located_walk": (GAME_INPUT,)}
# Review M-3 (customer wording; the Final check's U-5 "Not available in this version"; no developer term). The item's
# evidence keeps the Start chain's exact refusal text.
GAME_INPUT_LABEL = "Game input"
GAME_INPUT_OFF = "Not available in this version: Smart Patrol presses game keys only in authorized testing"
GAME_INPUT_LATER = "Checked once you connect to the game"
# Review R-m1: FarmPanel.sp_game_input's state when the game WINDOW checks refuse now (V3 / V4, S1's window checks):
# the refusal depends on the window's current state, so GAME_INPUT_OFF ("in this version") would be false there.
GAME_INPUT_WINDOW = "window"
# V2-E (owner, 2026-12-14): FarmPanel.sp_game_input's state when V2, the ACCOUNT, refuses (not entitled: an expired /
# missing trial, an unverified email, a stale or failed server check; not signed in; no account): shown with the
# account's own refusal text, like GAME_INPUT_WINDOW - never GAME_INPUT_OFF ("in this version" would be false).
GAME_INPUT_ACCOUNT = "account"
CAP_NO_INPUT = "On - not available in this version"       # a switched-on capability while game input is not available
NATIVE_AT_START = "On - checked at Start"                   # the native row before its start-up self-test
NATIVE_NOT_USED = "On - not available on this computer: the standard recognition is used"   # self-test: not active
NATIVE_FAULT = "Off: a native recognition fault happened - restart the application"      # (the existing text)
# Window states the user can change at any moment. They never block: at Start the existing chain checks the window
# NOW (S1: the window and its process), and a run pauses on focus loss / stops when the window closes. An older
# picture of a closed or minimized window is no reason to refuse a window that is back.
_WINDOW_STATE = {"WINDOW_NOT_FOUND": "MapleStory window not found - start the game",
                 "WINDOW_MINIMIZED": "MapleStory is minimized - restore its window"}
_WRONG_SIZE = "The game window has an unsupported size"
# Owner S2 UX item 6 (2026-12-10; review fix): the capture reads the SCREEN (capture.py: "overlapping windows will
# appear in the capture"), and the game counts as not in front whenever ANY other window is, this app included. The
# title check keeps running on those pictures, so nothing is paused and a finding may be real: the reason of a title
# not seen / a minimap or marker not found keeps its text EXACTLY and only gets this qualifier appended (a verified
# other map is never relabelled). Display text only: the item's status, level and fix - and so Start's blocking
# decision - are exactly what they would be otherwise.
NOT_IN_FRONT_NOTE = " (The game is not in front: if this window covers the minimap, return to the game to check again.)"


def _behind(item, behind):
    """item, or the same item with NOT_IN_FRONT_NOTE appended to its reason when `behind` (the picture was taken while
    the game was not in front) and it is not ready. Only the reason text changes."""
    if not behind or item["status"] == READY:
        return item
    return dict(item, reason=item["reason"] + NOT_IN_FRONT_NOTE)


def _item(id, label, level, status, reason, evidence, fix):
    if fix is not None and fix not in STEPS:
        raise ValueError(f"unknown wizard step {fix!r}")
    return {"id": id, "label": label, "level": level, "status": status, "reason": reason, "evidence": evidence,
            "fix": fix}


def _stale_s():
    from .smart_patrol.executor import SessionLimits
    return SessionLimits().stale_s                      # the session's own limit for a current picture


def _picture(obs, now):
    """(usable, why not): the latest observation is a picture of the game taken within the session's stale limit."""
    if obs is None:
        return False, "no picture from the game yet"
    cap = getattr(obs.capture, "value", obs.capture)
    if cap != "OK":
        return False, f"no usable picture ({cap})"
    age = now - obs.t
    if age > _stale_s():
        return False, f"the latest picture is {age:.1f} s old"
    return True, ""


def _connection(obs, connected, now, client):
    lab = (client or {}).get("label") or "client not identified yet"
    if connected is False or (connected is None and obs is None):
        return _item("connection", "Game connection", MANDATORY, ACTION, "Not connected to the game",
                     "the capture is not running", "connection")
    if obs is None:
        return _item("connection", "Game connection", MANDATORY, NOT_VERIFIED, "Waiting for the first picture",
                     "capture running, no picture yet", "connection")
    cap = getattr(obs.capture, "value", obs.capture)
    ev = f"capture {cap}: {obs.capture_detail}".strip(": ")
    if cap in _WINDOW_STATE:
        return _item("connection", "Game connection", MANDATORY, NOT_VERIFIED, _WINDOW_STATE[cap], ev, "connection")
    if cap == "WRONG_RESOLUTION":                       # like a region that does not fit: only a current picture counts
        current = now - obs.t <= _stale_s()
        return _item("connection", "Game connection", MANDATORY, ACTION if current else NOT_VERIFIED, _WRONG_SIZE,
                     ev if current else f"{ev}; the latest picture is {now - obs.t:.1f} s old", "connection")
    ok, why = _picture(obs, now)
    if not ok:
        return _item("connection", "Game connection", MANDATORY, NOT_VERIFIED, "No current picture from the game",
                     why, "connection")
    w, h = obs.frame_size
    front = "" if obs.foreground is not False else "; the game is not in front"
    return _item("connection", "Game connection", MANDATORY, READY, "Connected to the game",
                 f"{w}x{h} picture, {lab}{front}", None)


def _game_input(state):
    """Review M-3: the game_input item, or None (no item). state: None = not checked here (the Start chain's own report:
    it runs these checks itself before readiness); else (available, why) from FarmPanel.sp_game_input - True: no item
    (the report stays exactly as it was); None: only the game window checks are left (no game window yet);
    GAME_INPUT_WINDOW: the game window checks refuse now (review R-m1: the reason is that refusal's own text);
    GAME_INPUT_ACCOUNT: V2, the account, refuses (V2-E: the reason is the account's own refusal text); False:
    not available, decided without the game window (GAME_INPUT_OFF). why = the Start chain's own refusal text. Never a
    Fix step: no setup step changes it."""
    if state is None:
        return None
    available, why = state
    if available is True:
        return None
    if available is None:
        return _item(GAME_INPUT, GAME_INPUT_LABEL, MANDATORY, NOT_VERIFIED, GAME_INPUT_LATER,
                     f"{why or 'no game window yet'}; the game window checks run once connected", None)
    if available == GAME_INPUT_ACCOUNT:                     # V2-E: the account's own reason
        why = str(why or "the account is not entitled to game input (no reason given)")
        return _item(GAME_INPUT, GAME_INPUT_LABEL, MANDATORY, UNAVAILABLE, why, why, None)
    if available == GAME_INPUT_WINDOW:
        why = str(why or "the game window checks refuse game input (no reason given)")
        return _item(GAME_INPUT, GAME_INPUT_LABEL, MANDATORY, UNAVAILABLE, why, why, None)
    return _item(GAME_INPUT, GAME_INPUT_LABEL, MANDATORY, UNAVAILABLE, GAME_INPUT_OFF,
                 why or "game input is not available (no reason given)", None)


def native_selftest():
    """The native recognition path's START-UP SELF-TEST result in this process, read only: {"state", "reason", ...}
    (NativeNorm.status) of the process-wide matcher that msbot.perception.native_match.get() creates and self-tests
    once, at the first R-B8 load that asks for it (the Start, or the run's preparation), or None while none exists.
    Nothing is created, loaded or tested here (get() is never called), and a module that was never imported means
    nothing was tested. Never raises (None)."""
    import sys
    try:
        nm = sys.modules.get("msbot.perception.native_match")
        inst = getattr(nm, "_instance", None) if nm is not None else None
        st = inst.status() if inst is not None else None
        return st if isinstance(st, dict) and isinstance(st.get("state"), str) else None
    except Exception:
        log.exception("readiness: the native self-test result could not be read (shown as checked at Start)")
        return None


def _map(map_id, geometry, status, label, shown, picture, error=None, behind=False):
    """picture: (usable, why not) of the latest picture (_picture). The title's 'wrong' / 'unseen' refuse only on a
    current, usable picture; a minimized window, an empty frame or no picture is not_verified (the module rule).
    error: the map identity could not be read (its exception) - shown, not_verified (the start chain's own map check
    refuses on it before readiness). behind: that picture was taken while the game was not in front - a title not
    seen on it gets NOT_IN_FRONT_NOTE appended (_behind: text only, the status is unchanged; 'wrong' never)."""
    name = label or map_id
    if error:
        return _item("map", "Map", MANDATORY, NOT_VERIFIED, "The map could not be checked (error)",
                     f"map identity failed: {error}", "map")
    if not map_id or not geometry:
        what = f"map {name}" if map_id else "the map (none chosen or recognised)"
        return _item("map", "Map", MANDATORY, ACTION, "Smart Patrol has no map data for this map",
                     f"no Smart Patrol map data for {what}", "map")
    if status in ("wrong", "unseen") and not picture[0]:
        return _item("map", "Map", MANDATORY, NOT_VERIFIED, f"{name}: the map is checked on a current picture",
                     f"map identity {status}; {picture[1]}", "map")
    if status == "wrong":
        return _item("map", "Map", MANDATORY, ACTION, f"The game shows {shown or 'another map'}, not {name}",
                     "minimap title verified for another map", "map")
    if status == "unseen":
        return _behind(_item("map", "Map", MANDATORY, ACTION,
                             f"The minimap title of {name} is not visible - open the minimap in the game (M)",
                             "map has a title, title not seen", "map"), behind)
    if status == "ok":
        return _item("map", "Map", MANDATORY, READY, f"{name}", "verified by the minimap title; map data present",
                     None)
    if status == "off":
        return _item("map", "Map", MANDATORY, NOT_VERIFIED, f"{name}: confirmed by the minimap when Smart Patrol starts",
                     "no minimap title to check for this map; the registration start gate checks it before any key",
                     "map")
    return _item("map", "Map", MANDATORY, NOT_VERIFIED, f"{name}: the map is not confirmed yet",
                 f"map identity {status or 'unknown'}", "map")


def _for_client(slot):
    """0.1.7 C1: ' for <Client>' in a calibration text when the values are another client's than Cosmic, else ''."""
    from .client import NAMES
    return "" if slot in (None, LEGACY_CLIENT) else f" for {NAMES.get(slot, slot)}"


def _minimap(p, obs, now, slot=None):
    mm = p.minimap
    if mm.mode == "manual" and mm.manual_rect is None:
        return _item("minimap", "Minimap and marker", MANDATORY, ACTION,
                     f"Minimap set to manual{_for_client(slot)}, but its area is not calibrated",
                     "minimap mode manual, no area", "map")
    ok, why = _picture(obs, now)
    if not ok:
        return _item("minimap", "Minimap and marker", MANDATORY, NOT_VERIFIED, "Minimap not checked yet",
                     f"{why}; minimap mode {mm.mode}", "map")
    st = getattr(obs.minimap_status, "value", obs.minimap_status)
    mk = getattr(obs.marker_status, "value", obs.marker_status)
    if st == "OUT_OF_FRAME":
        return _item("minimap", "Minimap and marker", MANDATORY, ACTION,
                     "The calibrated minimap area does not fit the game picture", f"minimap {st}: {obs.minimap_detail}",
                     "map")
    if st == "OK" and mk == "OK":
        src = obs.minimap.source if obs.minimap is not None else "?"
        return _item("minimap", "Minimap and marker", MANDATORY, READY, "Minimap and your marker found",
                     f"minimap ({src}) and marker found on the latest picture", None)
    detail = f"minimap {st} {obs.minimap_detail}".strip() + f"; marker {mk} {obs.marker_detail}".rstrip()
    return _behind(_item("minimap", "Minimap and marker", MANDATORY, NOT_VERIFIED,
                         "Minimap or marker not found on the latest picture - keep the minimap open in the game (M)",
                         f"{detail}; the start gate checks it on new pictures before any key", "map"),
                   obs.foreground is False)


def _head(p):
    have = {f: p.template(f"character_{f}") for f in ("left", "right")}
    missing = [f for f, t in have.items() if t is None]
    if missing:
        return _item("character_head", "Character head (left and right)", MANDATORY, ACTION,
                     "Character head not calibrated" + ("" if len(missing) == 2 else f" (facing {missing[0]} missing)"),
                     f"head templates missing: {', '.join(missing)}", "appearance")
    sizes = ", ".join(f"{f} {t.shape[1]}x{t.shape[0]} px" for f, t in have.items())
    return _item("character_head", "Character head (left and right)", MANDATORY, READY, "Calibrated",
                 f"head templates: {sizes}", None)


def feet_ok(p):
    """The character feet offset is inside the existing plausibility range (auto_template.FEET_RANGE). 0 or missing is
    never valid."""
    off = None if p is None else getattr(p.character, "feet_offset", None)
    return off is not None and FEET_RANGE[0] <= off <= FEET_RANGE[1]


def stale_after_head(p, field):
    """INV-78: the value `field` of CharacterConfig names ("feet_head" / "name_head") was measured against a head
    picture that is no longer the profile's (config.head_print). False when the head it was measured against was not
    recorded (set before 0.1.5): that is judged as before and reported in the evidence (head_ref)."""
    stamp = getattr(p.character, field, "")
    return bool(stamp) and stamp != head_print(p)


def head_ref(p, field):
    """the evidence suffix: which head picture the value was measured against."""
    return ("; measured with the current head pictures" if getattr(p.character, field, "")
            else "; head picture not recorded (set before 0.1.5)")


def _feet(p):
    off = p.character.feet_offset
    ev = f"feet offset {off} px; valid {FEET_RANGE[0]}-{FEET_RANGE[1]} px"
    if feet_ok(p) and stale_after_head(p, "feet_head"):
        return _item("character_feet", "Character feet", MANDATORY, ACTION,
                     "The head picture changed after the feet point was set - click the feet again",
                     ev + "; measured with an earlier head picture", "feet")
    if feet_ok(p):
        return _item("character_feet", "Character feet", MANDATORY, READY, "Calibrated", ev + head_ref(p, "feet_head"),
                     None)
    why = "Character feet not calibrated" if not off else f"Character feet offset {off} px is not plausible"
    return _item("character_feet", "Character feet", MANDATORY, ACTION, why, ev, "feet")


def _name(p, obs=None, now=None):
    from .engine import NAME_WIN_DOWN, NAME_WIN_UP
    c = p.character
    if p.template("character_name") is None:
        return _item("character_name", "Character name tag", MANDATORY, ACTION,
                     "Name tag not calibrated - Smart Patrol needs it to line up with ropes",
                     "no name tag template: the character's position for ropes cannot be measured", "name")
    if stale_after_head(p, "name_head"):
        return _item("character_name", "Character name tag", MANDATORY, ACTION,
                     "The head picture changed after the name tag was set - mark the name tag again",
                     "name tag place measured with an earlier head picture", "name")
    below_head = c.feet_offset + c.name_dy
    if not feet_ok(p):
        return _item("character_name", "Character name tag", MANDATORY, NOT_VERIFIED,
                     "Name tag set; its place is checked once the feet are calibrated",
                     f"name centre {below_head} px below the head top", "feet")
    ev = f"name centre {c.name_dy:+d} px from the feet; the engine looks {-NAME_WIN_UP:+d} to {NAME_WIN_DOWN:+d} px"
    if -NAME_WIN_UP <= c.name_dy <= NAME_WIN_DOWN:
        ev += head_ref(p, "name_head")
        # INV-78 (review MAJOR 3; owner: never report the positioning information as ready when it is missing): the
        # engine's own state on the latest picture (Observation.body_source: what engine._body learned from the name
        # tag on this connection). Not verified never blocks Start (module docstring) - it explains.
        src = getattr(obs, "body_source", None)
        if obs is None or src is None or not _picture(obs, now if now is not None else time.monotonic())[0]:
            return _item("character_name", "Character name tag", MANDATORY, READY, "Calibrated",
                         ev + "; the rope position is measured from it live (not checked: no current picture)", None)
        if src == "mirror":
            return _item("character_name", "Character name tag", MANDATORY, READY, "Calibrated",
                         ev + "; rope position measured on this connection (both facings)", None)
        if src == "name":
            return _item("character_name", "Character name tag", MANDATORY, READY, "Calibrated",
                         ev + "; rope position measured on this connection for one facing (the other is measured "
                         "when the character turns)", None)
        return _item("character_name", "Character name tag", MANDATORY, NOT_VERIFIED,
                     "Name tag not found under the character yet - if this stays while your character is in view, "
                     "mark the name tag again",
                     ev + "; rope position not measured on this connection: until it is, rope entries use the head "
                     "picture", "name")
    return _item("character_name", "Character name tag", MANDATORY, ACTION,
                 "Name tag place does not match the feet - calibrate the name tag again", ev, "name")


MP_BAR_UNUSED = "; Smart Patrol does not use MP (MP potions are off)"
MP_BAR_IN_USE = "; Smart Patrol reads MP while a combat skill or MP potions are in use"


def _mp_use_note():
    """0.1.6 C2, pre-flip item 2: the MP bar's evidence note follows what an app run may use NOW (app_config.skill_live
    / mp_live: the live constant AND the run authorization naming it), never a constant alone."""
    from .smart_patrol import app_config
    return MP_BAR_IN_USE if (app_config.skill_live() or app_config.mp_live()) else MP_BAR_UNUSED


def _bar(p, obs, now, kind, slot=None):
    rect = getattr(p.vitals, f"{kind}_rect")
    iid, label = f"{kind}_bar", f"{kind.upper()} bar"
    level = MANDATORY                                   # HP: the engine's stops; MP: acceptance K-2 (module docstring)
    note = "" if kind == "hp" else _mp_use_note()
    if rect is None:
        if slot not in (None, LEGACY_CLIENT):           # 0.1.7 C1: another client's window: its own bars, never Cosmic's
            return _item(iid, label, level, ACTION, f"{label} not calibrated{_for_client(slot)} - calibrate it for "
                         "this game client", f"no {label} region{_for_client(slot)} (the window sizes differ){note}",
                         "bars")
        return _item(iid, label, level, ACTION, f"{label} not calibrated", f"no {label} region{note}", "bars")
    ok, why = _picture(obs, now)
    if not ok:
        return _item(iid, label, level, NOT_VERIFIED, f"{label} calibrated, not read yet", f"region {tuple(rect)}; "
                     f"{why}{note}", "bars")
    st = getattr(obs, f"{kind}_status")
    st = getattr(st, "value", st)
    detail = getattr(obs, f"{kind}_detail")
    v = getattr(obs, kind)
    if st == "OK" and v is not None:
        return _item(iid, label, level, READY, f"{label} read: {v.percent:.0f} %",
                     f"region {tuple(rect)} read on the latest picture{note}", None)
    if st == "OUT_OF_FRAME":
        return _item(iid, label, level, ACTION, f"The {label} region does not fit the game picture - calibrate it again",
                     f"{st}: {detail}", "bars")
    return _item(iid, label, level, NOT_VERIFIED, f"{label} not readable on the latest picture",
                 f"region {tuple(rect)}: {st} {detail}".rstrip() + note, "bars")


KEYS_UNREADABLE = "Your saved keys could not be read - save them again on the Keyboard Mapping page"
# G-K4 (W1): the reason of a Keys item not checked yet. Keys are the character's, used on every map: no per-map wording.
KEYS_UNCHECKED = "Checked once your map is open"
# W1 fix round item 7: the reason when the open map has no Smart Patrol data (the Map item names it): the keys are
# resolved only for a map Smart Patrol can run on, so "once your map is open" would be wrong there.
KEYS_NO_MAP_DATA = "Checked on a map with Smart Patrol data"
# R-13 (W1, owner decision 4): the initial key configuration needs an explicit confirmation and Save. Keys are Ready only
# from SAVED keys: the character's keys file (Keyboard Mapping's keys.save; source "character keys") or, for setups
# saved before the keys file existed, the map's own saved settings (source "map settings"; existing valid saved
# configurations stay valid). The defaults alone ("defaults": attack 'ctrl', no potion key) never make Keys Ready.
KEYS_SAVED_SOURCES = ("map settings", "character keys")      # session_keys.configuration_report's "source"
# W1 fix round item 10 (M-1, owner option A): map settings count only when their keys were confirmed - the report's
# keys_confirmed (map_settings.keys_confirmed: no field = an earlier version's file, valid; false = created by this
# version through Save farm settings, the map-scale save or the HP potion setting, none of which confirms keys).
KEYS_NOT_SAVED = "Keys not saved yet - check your keys and Save them"
KEYS_MAP_UNREADABLE = "The saved settings of this map could not be read - check your keys and Save them"


def _without_area(resolved):
    """0.1.7: resolve's refusal without the patrol-area part. app_config appends the area refusal LAST (review F3), and
    the Patrol area item reports it under its own label. Fails closed: any other layout keeps the whole text here."""
    ref, area = resolved.refusal, getattr(resolved, "area_refusal", None)
    if not (ref and area):
        return ref
    if ref == area:
        return None
    return ref[: -len(area) - 2] if ref.endswith("; " + area) else ref


def _patrol_area(resolved):
    """0.1.7 Restricted Patrol Area (OD-3): a saved area this version cannot use refuses the Start until the user saves
    it again or clears it. Its own mandatory item, never folded into Keys. No Setup step fixes it (the area is edited on
    the Farming page, which the reason names), so fix is None. None = no item (no area refusal; always while the
    release gate APP_PATROL_AREA_APPROVED is False)."""
    area = getattr(resolved, "area_refusal", None) if resolved is not None else None
    if not area:
        return None
    return _item("patrol_area", "Patrol area", MANDATORY, ACTION, str(area),
                 "app_config.resolve: the saved patrol area cannot be used", None)


def _keys(resolved, unreadable=False, no_data=False):
    """The Keys item. unreadable (review M3): no configuration resolved because the character's keys file cannot be read
    while a map with Smart Patrol data is chosen - only the reason text says so; the item is the same otherwise.
    no_data (W1 fix round item 7): a map is chosen or recognised but has no Smart Patrol data - only the reason text.
    R-13: a resolved configuration whose keys were never saved (resolved.configuration's source, the report app_config
    already builds for the run's notes) is action_required with the Keys step as its fix; fails closed (no report or an
    unknown source counts as not saved)."""
    if resolved is None:
        return _item("keys", "Keys", MANDATORY, NOT_VERIFIED, KEYS_UNREADABLE if unreadable else
                     KEYS_NO_MAP_DATA if no_data else KEYS_UNCHECKED,
                     "no map configuration resolved", "keys")
    key_refusal = _without_area(resolved)
    if key_refusal:
        return _item("keys", "Keys", MANDATORY, ACTION, f"Key or potion settings: {key_refusal}",
                     "app_config.resolve refused", "keys")
    keys = list(resolved.session_keys)
    reserved = [k for k in keys if str(k).lower() == "f12"]
    if reserved:
        return _item("keys", "Keys", MANDATORY, ACTION, "F12 is reserved for the emergency stop",
                     f"session keys {keys}", "keys")
    conf = getattr(resolved, "configuration", None)
    src = conf.get("source") if isinstance(conf, dict) else None
    if src not in KEYS_SAVED_SOURCES:
        why = (KEYS_UNREADABLE if str(src).startswith("character keys unreadable")
               else KEYS_MAP_UNREADABLE if str(src).startswith("unreadable") else KEYS_NOT_SAVED)
        return _item("keys", "Keys", MANDATORY, ACTION, why,
                     f"no saved keys (configuration source {src!r}): the defaults are never a confirmation", "keys")
    if src == "map settings" and conf.get("keys_confirmed") is not True:
        return _item("keys", "Keys", MANDATORY, ACTION, KEYS_NOT_SAVED,
                     "the map's settings were written without a keys confirmation (keys_confirmed false): saving farm "
                     "settings or the map scale never confirms the keys", "keys")
    fc = resolved.farm_cfg
    ev = [f"session keys {', '.join(keys)}"]
    if resolved.combat:
        ev.append(f"attack '{fc.key_attack}'")
    if resolved.hp_potions:
        ev.append(f"HP potion '{fc.hp_potion_key}' below {fc.hp_potion_pct:.0f} %")
    ev.append("F12 reserved for the emergency stop")
    return _item("keys", "Keys", MANDATORY, READY, "Keys set", "; ".join(ev), None)


# Keyboard Mapping spec 4.3 item 3 (D-6 (a), approved by the owner 2026-12-09), word for word; {on} = " on <date>"
RECALIBRATED = ("Your character was calibrated again{on}, after these keys were saved. If this is a different "
                "character, check the keys and Save. The previous keys are kept in the calibration backup.")


def keys_advisory(data_root):
    """The Keys item's recalibration advisory (spec 4.3 item 3), or None. Read through keys.state's own reading,
    character_keys.stored_set (its calibration_changed and calibrated_at; no layout or catalog, so no marks): the page
    and readiness say the same. Shown only when the stamp saved with the keys and the current one in character.json are
    both present and differ (MINOR-11); no keys file, an unreadable one or a malformed calibration stamp: None, as on
    the page (another malformed page-only field keeps the advisory, review NIT 4).
    <date> is the current calibration's local time (YYYY-MM-DD HH:MM); left out when unknown. data_root None: not
    checked. Informational only: the item's status is never changed by it."""
    if data_root is None:
        return None
    from . import character_keys as CK
    s = CK.stored_set(data_root, None, None)
    if not s["calibration_changed"]:
        return None
    on = ""
    if s["calibrated_at"] is not None:
        try:
            on = " on " + time.strftime("%Y-%m-%d %H:%M", time.localtime(s["calibrated_at"]))
        except (OverflowError, OSError, ValueError):    # a time this platform cannot show: no date
            pass
    return RECALIBRATED.format(on=on)


def keys_unreadable(data_root):
    """True when the character's keys file exists and K-1 refuses it (character_keys.roles_in raises
    CharacterKeysError): the reason text of an unresolved Keys item (review M3). data_root None: not checked. Never
    raises: a failing check keeps the existing text."""
    if data_root is None:
        return False
    from . import character_keys as CK
    try:
        CK.roles_in(data_root)
    except CK.CharacterKeysError:
        return True
    except Exception:
        log.exception("readiness: the character's keys file could not be checked (the existing Keys text)")
    return False


def _with_advisory(item, data_root):
    """item (the keys item) with its "advisory". Never raises: an advisory is no reason to refuse a Start (a failing
    evaluate refuses it, farm_panel._sp_not_ready)."""
    try:
        item["advisory"] = keys_advisory(data_root)
    except Exception:
        log.exception("readiness: the keys' calibration stamps could not be compared (no advisory)")
        item["advisory"] = None
    return item


def catalog_status(catalog_dir, cache_dir, map_id):
    """READ-ONLY (status, evidence) of the R-B8 catalog for ONE map, without loading it (rb8.catalog.Catalog.load may
    build and write its cache; the Diagnostics run detection). Statuses as Catalog.references_for_map, plus 'listed'.
      - The map index is the source's <monster id>/meta.json 'maps' lists, read exactly as Catalog._build reads them
        (unreadable or malformed meta.json: skipped, as there). No monster lists the map -> 'unknown_map'.
      - Whether the listed monsters have usable references comes from the cache manifest a previous Catalog.load
        wrote (<cache_dir>/manifest.json: sprites -> ref), used only when it is valid (rb8.catalog._manifest_error),
        has the current reference rules and records the same size + mtime for every meta.json and for the listed
        monsters' sprites (the stats Catalog._read_cache checks first). The npz arrays are never read.
      - No such manifest (never loaded on this computer, or the catalog changed since): 'listed' - monsters list the
        map, their references are checked when Smart Patrol loads the catalog.
    Nothing is decoded, built or written. Raises OSError when the catalog folder cannot be read."""
    import json
    from pathlib import Path
    from rb8 import catalog as RC
    k = RC.map_key(map_id)
    if k is None:
        return "invalid_map_id", f"map id {map_id!r} is not a catalog map id"
    src, metas, stats = Path(catalog_dir), {}, {}
    for d in sorted(src.iterdir()):                     # OSError: the catalog itself cannot be read
        if not (d.is_dir() and d.name.isdigit()):
            continue
        f = d / "meta.json"
        try:
            st = f.stat(); meta = json.loads(f.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError):
            continue
        stats[f"{d.name}/meta.json"] = [st.st_size, st.st_mtime_ns]
        if isinstance(meta, dict) and isinstance(meta.get("maps"), list) and isinstance(meta.get("frames"), list):
            metas[d.name] = meta
    listed = sorted(m for m, meta in metas.items() if k in {RC.map_key(x) for x in meta["maps"]})
    if not listed:
        return "unknown_map", f"R-B8 catalog: no monster lists map {k} ({len(metas)} monsters read)"
    man = None
    try:
        man = json.loads((Path(cache_dir) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if man is not None and RC._manifest_error(man) is None and man["rules"] == RC.RULES:
        files = man["files"]
        need = dict(stats)
        for m in listed:
            for fr in metas[m]["frames"]:
                try:
                    st = (src / m / f"{fr}.png").stat(); need[f"{m}/{fr}.png"] = [st.st_size, st.st_mtime_ns]
                except OSError:
                    need[f"{m}/{fr}.png"] = None
        same = ({f for f in files if f.endswith("/meta.json") and f.split("/")[0].isdigit()} == set(stats)
                and all(st is not None and f in files and files[f][:2] == st and files[f][2] is not None
                        for f, st in need.items()))
        if same:
            usable = {n.split("/")[0] for n, s in man["sprites"].items() if s.get("ref") and n.split("/")[0] in listed}
            ev = f"R-B8 catalog: {len(usable)} of {len(listed)} monster(s) listing map {k} have usable references"
            if not usable:
                return "no_usable_references", ev
            return ("ok" if len(usable) == len(listed) else "partial"), ev
    return "listed", (f"R-B8 catalog: {len(listed)} monster(s) list map {k}; their references are checked when Smart "
                      f"Patrol loads the catalog (no current catalog cache)")


def _monster_data(map_id, combat, rb8, index):
    """index: (status, evidence) from catalog_status, or ('unreadable', why); None = not asked."""
    level = MANDATORY if combat else OPTIONAL
    missing = ACTION if combat else UNAVAILABLE
    if not map_id:
        return _item("monster_data", "Monster data", level, NOT_VERIFIED, "Checked once a map is chosen", "no map",
                     None)
    cat = getattr(rb8, "cat", None) if rb8 is not None else None
    err = getattr(rb8, "error", None) if rb8 is not None else None
    if cat is not None:                                 # an already loaded catalog: its own answer
        status, refs = cat.references_for_map(map_id)
        ev = f"R-B8 catalog (loaded): {len(refs)} reference(s), status {status}"
    elif index is not None and index[0] == "unreadable":
        return _item("monster_data", "Monster data", level, NOT_VERIFIED, "The monster catalog could not be read",
                     index[1], None)
    elif index is not None:
        status, ev = index
    elif err:
        return _item("monster_data", "Monster data", level, missing, "Monster recognition data could not be loaded",
                     str(err), None)
    else:
        return _item("monster_data", "Monster data", level, NOT_VERIFIED,
                     "Checked when Smart Patrol loads monster recognition", "R-B8 catalog not read", None)
    if status in ("ok", "partial"):
        return _item("monster_data", "Monster data", level, READY, "Monster data for this map", ev, None)
    if status == "listed":
        return _item("monster_data", "Monster data", level, NOT_VERIFIED,
                     "Monsters of this map are in the catalog; their pictures are checked when Smart Patrol starts",
                     ev, None)
    why = ("No monster data for this map: combat cannot work here - switch Combat off or choose another map"
           if combat else "No monster data for this map")
    return _item("monster_data", "Monster data", level, missing, why, f"{ev} (status {status})", None)


def _native(test):
    """(status, reason, evidence, effective) of the native row once everything it needs is ready, from its start-up
    self-test (native_selftest): not run yet -> checked at Start; active -> ready; fault -> the latched fault's text;
    any other state -> the Start's R-B8 load uses the original match (the run shows DEGRADED): not available here."""
    if not isinstance(test, dict) or not isinstance(test.get("state"), str):
        return (NOT_VERIFIED, NATIVE_AT_START,
                "requested and approved; its self-test runs at Start (a fallback is shown as DEGRADED)", None)
    if test["state"] == "active":
        return READY, "On - ready", "requested and approved; its start-up self-test passed (native path active)", True
    if test["state"] == "fault":                         # the run cannot use R-B8 at all then (as the latched fault)
        return UNAVAILABLE, NATIVE_FAULT, f"start-up self-test: fault: {test.get('reason')}", False
    return (UNAVAILABLE, NATIVE_NOT_USED, f"start-up self-test: {test['state']}: {test.get('reason')}; the original "
            f"OpenCV match is used (DEGRADED)", False)


def _caps(request, resolved, items, native_fault, native_test=None):
    from .smart_patrol import app_config as AC
    by_id = {i["id"]: i for i in items}
    out = []
    for cap, const, label in AC.CAPABILITIES:
        name = label[0].upper() + label[1:]
        req, ok = bool(getattr(request, cap)), AC.approved(const)
        row = dict(requested=req, approved=ok)
        if not req:
            it = _item(CAP_IDS[cap], name, OPTIONAL, UNAVAILABLE, "Off (your setting)", "switched off", None)
            effective = False
        elif not ok:
            it = _item(CAP_IDS[cap], name, OPTIONAL, UNAVAILABLE, "Off (not approved for the app)",
                       f"{const} is False", None)
            effective = False
        elif cap == "native" and native_fault:
            it = _item(CAP_IDS[cap], name, OPTIONAL, UNAVAILABLE, NATIVE_FAULT, str(native_fault), None)
            effective = False
        else:
            needs = [by_id[n] for n in CAP_NEEDS[cap] if n in by_id]
            bad = next((n for n in needs if n["status"] in (ACTION, UNAVAILABLE)), None)
            open_ = next((n for n in needs if n["status"] == NOT_VERIFIED), None)
            # review M-3: nothing the user can change here - only where game input is off for this build (R-m1: a
            # refusal by the game window checks reads as the generic "NOT READY: <its text>" below)
            if bad is not None and bad["id"] == GAME_INPUT and bad["reason"] == GAME_INPUT_OFF:
                it = _item(CAP_IDS[cap], name, OPTIONAL, UNAVAILABLE, CAP_NO_INPUT,
                           f"needs {bad['label']} ({bad['status']}: {bad['evidence']})", None)
                effective = False
            elif bad is not None:
                it = _item(CAP_IDS[cap], name, OPTIONAL, ACTION, f"On - NOT READY: {bad['reason']}",
                           f"needs {bad['label']} ({bad['status']}: {bad['evidence']})", bad["fix"])
                effective = False
            elif resolved is not None and not getattr(resolved, cap):
                it = _item(CAP_IDS[cap], name, OPTIONAL, ACTION, "On - NOT READY: its settings refuse it",
                           "app_config.resolve turned it off", "keys")
                effective = False
            elif resolved is None or open_ is not None:
                why = (f"needs {open_['label']}: {open_['reason']}" if open_ is not None
                       else "checked once a map with Smart Patrol data is chosen")
                it = _item(CAP_IDS[cap], name, OPTIONAL, NOT_VERIFIED, "On - not verified yet", why,
                           open_["fix"] if open_ is not None else None)
                effective = None
            elif cap == "native":                               # review M-3: ready only after its self-test passed
                status, why, ev, effective = _native(native_test)
                it = _item(CAP_IDS[cap], name, OPTIONAL, status, why, ev, None)
            else:
                it = _item(CAP_IDS[cap], name, OPTIONAL, READY, "On - ready",
                           "requested and approved; every item it needs is ready", None)
                effective = True
        it.update(row, effective=effective)
        out.append(it)
    return out


COMBAT_SKILL = "combat_skill"
COMBAT_SKILL_LABEL = "Combat skill"
COMBAT_SKILL_UNCHECKED = ("Your combat skill setting could not be checked. This version does not use the combat skill "
                          "yet. When the bot attacks, it uses your Attack key.")
COMBAT_SKILL_UNCHECKED_LIVE = ("Your combat skill setting could not be checked, so the bot does not use it. When the bot "
                               "attacks, it uses your Attack key.")


def combat_skill_unchecked():
    """0.1.6 C2: the text of a check that failed, from what an app run may press NOW (app_config.skill_live: the live
    constant AND the run authorization naming the skill; pre-flip item 2; read at call time)."""
    from .smart_patrol import app_config
    return COMBAT_SKILL_UNCHECKED_LIVE if app_config.skill_live() else COMBAT_SKILL_UNCHECKED


def combat_skill(data_root):
    """The optional, informational combat_skill item (module docstring), or None. data_root None: not checked."""
    if data_root is None:
        return None
    from . import character_keys as CK
    from . import combat_config as CC
    from . import combat_profile as CP
    cfg, note = CC.read(data_root)                      # never raises
    if note is None and not (cfg.enabled and cfg.skill):
        return None
    if note is not None:
        # another version's file, or one this version cannot read, is left unchanged: nothing to act on here
        return _item(COMBAT_SKILL, COMBAT_SKILL_LABEL, OPTIONAL, UNAVAILABLE if CC.kept(note) else ACTION, note,
                     "combat.json: not usable", None)
    try:
        cat = CK.catalog()
        _, _, look, rng, mp = CC.status(data_root, CP.profile(), cat, CK.layout().codes)
    except Exception:
        log.exception("readiness: the combat skill could not be checked")
        return _item(COMBAT_SKILL, COMBAT_SKILL_LABEL, OPTIONAL, NOT_VERIFIED, combat_skill_unchecked(),
                     f"combat.json: {cfg.skill} on", None)
    evidence = (f"combat.json: {cfg.skill} on, passive level {cfg.passive_level}; Keyboard Mapping: "
                f"{', '.join(look.codes) or 'no key'}; range {rng.text if rng else 'unknown'}"
                f"{' [' + '; '.join(rng.basis) + ']' if rng and rng.basis else ''}"
                f"{' - ' + rng.note if rng and rng.note else ''}; MP potion key: {mp.text}")
    if look.state == CC.OK:                     # 0.1.6 C2: ready only while an app run may press it (the constant
        from .smart_patrol import app_config    # AND the run authorization naming it: app_config.skill_live)
        return _item(COMBAT_SKILL, COMBAT_SKILL_LABEL, OPTIONAL, READY if app_config.skill_live() else UNAVAILABLE,
                     look.text, evidence, None)
    return _item(COMBAT_SKILL, COMBAT_SKILL_LABEL, OPTIONAL, ACTION, look.text, evidence,
                 "keys" if look.state in CC.KEY_STATES else None)


def _combat_skill(data_root):
    """combat_skill, never raising (an informational line is no reason to refuse a Start: a failing evaluate refuses
    it, farm_panel._sp_not_ready)."""
    try:
        return combat_skill(data_root)
    except Exception:
        log.exception("readiness: the combat skill line failed (left out)")
        return None


JUMP_ATTACK = "jump_attack"
JUMP_ATTACK_LABEL = "Jump attacks"


def jump_attack(data_root):
    """0.1.6 C3: the optional, informational jump_attack item (module docstring), or None. data_root None: not
    checked."""
    if data_root is None:
        return None
    from . import combat_config as CC
    from .smart_patrol import app_config
    cfg, note = CC.read(data_root)                      # never raises
    if not CC.jump_on(cfg, note) or not app_config.jump_live():
        return None
    saved = "on (no setting saved: the default)" if cfg.jump_attack is None else "on"
    return _item(JUMP_ATTACK, JUMP_ATTACK_LABEL, OPTIONAL, READY, CC.jump_attack_text(),
                 f"combat.json: jump attacks {saved}; keys: the jump key Alt (fixed), the arrow keys and the Attack "
                 f"key", None)


def _jump_attack(data_root):
    """jump_attack, never raising (as _combat_skill)."""
    try:
        return jump_attack(data_root)
    except Exception:
        log.exception("readiness: the jump attack line failed (left out)")
        return None


def evaluate(profile, *, obs=None, connected=None, now=None, client=None, map_id=None, map_geometry=False,
             map_status=None, map_label=None, shown_label=None, request=None, resolved=None, rb8=None,
             native_fault=None, monster_catalog=None, map_error=None, keys_root=None, game_input=None,
             native_test=None):
    """The readiness report (module docstring). Read-only; every argument comes from an existing source:
      profile       the profile the engine recognises with (MainWindow.profile: character, HP / MP, minimap);
      obs           the latest Observation the application already has (VisionWorker.latest().obs), or None;
      connected     the capture is running (None: inferred from obs);
      now           time.monotonic() (default: now) - the picture's age;
      client        msbot.client.describe();
      map_id, map_geometry, map_status, map_label, shown_label
                    FarmPanel.sp_identity / smart_patrol_map: the map, whether Smart Patrol has its data, the identity
                    ('ok' | 'wrong' | 'unseen' | 'off' | 'none'), its label and the other map's label when 'wrong';
      map_error     the map identity raised (its text): the map item shows it as not_verified;
      request       app_config.RunRequest (the Farming page's switches; default: resolved.request or the defaults);
      resolved      app_config.resolve() for this map, or None;
      rb8           an R-B8 Diagnostics whose catalog is ALREADY loaded (its .cat), or None (never loaded here);
      native_fault  the process's latched native fault reason, or None;
      monster_catalog
                    (R-B8 catalog folder, R-B8 cache folder) - the run's own (FarmPanel._rb8_dirs): read with
                    catalog_status when no loaded catalog answers; never loaded or written here;
      keys_root     the data folder of the character's keys file, as keys.state reads it (MainWindow.store.root): the
                    Keys item's advisory (keys_advisory) and, with no resolved configuration on a map with Smart
                    Patrol data, whether its reason names an unreadable keys file (keys_unreadable, review M3);
                    None = not checked (advisory None, the existing reason);
      game_input    review M-3: None = not checked here (no game_input item: the Start chain's own call, which runs
                    the same checks itself before readiness); else (available, why) from FarmPanel.sp_game_input
                    (_game_input; available True / None / GAME_INPUT_WINDOW / GAME_INPUT_ACCOUNT / False);
      native_test   the native path's start-up self-test result (native_selftest), or None = not run yet."""
    from .smart_patrol import app_config as AC
    now = time.monotonic() if now is None else now
    if request is None:
        request = resolved.request if resolved is not None else AC.RunRequest()
    picture = _picture(obs, now)                        # (usable, why not): a current OK picture of the game
    if profile is None:
        from .config import Profile
        profile = Profile()
    slot = (client or {}).get("client") or LEGACY_CLIENT      # 0.1.7 C1: the identified client's own calibration
    view = for_client(profile, slot)                        # Cosmic / not identified: the profile itself (as before)
    combat = bool(request.combat) and AC.approved("APP_COMBAT_APPROVED")
    index = None
    if map_id and map_geometry and monster_catalog is not None and getattr(rb8, "cat", None) is None:
        try:
            index = catalog_status(*monster_catalog, map_id)
        except Exception as e:                          # the catalog itself cannot be read
            index = ("unreadable", f"R-B8 catalog {monster_catalog[0]}: {type(e).__name__}: {e}")
    unreadable = resolved is None and bool(map_id and map_geometry) and keys_unreadable(keys_root)   # review M3
    items = [_connection(obs, connected, now, client)]
    gi = _game_input(game_input)                        # review M-3: after the capture, as in the Start chain
    if gi is not None:
        items.append(gi)
    behind = obs is not None and getattr(obs, "foreground", None) is False    # owner S2 UX 6: display text only
    items += [_map(map_id, map_geometry, map_status, map_label, shown_label, picture, map_error, behind),
              _minimap(view, obs, now, slot), _head(profile), _feet(profile), _name(profile, obs, now),
              _bar(view, obs, now, "hp", slot), _bar(view, obs, now, "mp", slot),
              _with_advisory(_keys(resolved, unreadable, bool(map_id) and not map_geometry), keys_root),
              _monster_data(map_id if map_geometry else None, combat, rb8, index)]
    pa = _patrol_area(resolved)                         # 0.1.7: its own item, after Keys and the monster data
    if pa is not None:
        items.append(pa)
    items += _caps(request, resolved, items, native_fault, native_test)
    cs = _combat_skill(keys_root)                       # 0.1.6 C1: optional and informational, last
    if cs is not None:
        items.append(cs)
    ja = _jump_attack(keys_root)                        # 0.1.6 C3: optional and informational, after it
    if ja is not None:
        items.append(ja)
    blocking = [i["id"] for i in items if i["level"] == MANDATORY and i["status"] in (ACTION, UNAVAILABLE)]
    return {"items": items, "start_ok": not blocking, "blocking": blocking}


def refusal(report):
    """(text, fix step id) for the Start refusal: the FIRST blocking item in plain words and where to fix it; None when
    Smart Patrol may start."""
    if report["start_ok"]:
        return None
    first = next(i for i in report["items"] if i["id"] == report["blocking"][0])
    text = f"Smart Patrol cannot start: {first['reason']}"
    if first["fix"]:
        text += f" - open Setup > {STEP_TITLES[first['fix']]}"
    more = len(report["blocking"]) - 1
    if more:
        text += f" ({more} more item{'s' if more > 1 else ''} to fix in Setup)"
    return text + ". No input is sent.", first["fix"]
