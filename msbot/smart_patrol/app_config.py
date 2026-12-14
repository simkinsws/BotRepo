"""The application's Smart Patrol run configuration (F-13 completion, package A2, user-approved 2026-12-07; plan
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md, section "F-13 completion").

The app runs the VALIDATED lab configuration (B19, V3 / VM4: product mode with M5 progress goals; combat on R-B8 WITH the
native pre-pass, and with it F1 monster goals and N1 rope jumps; HP potions; J2, the standing jump-grab; the located
walk). A capability is off in exactly two cases, and both are NAMED in the notes (the Start confirmation and the summary
show them):
  (a) the user switched it off in the React settings ("off (your setting)");
  (b) its app approval constant below is False ("off (not approved for the app ...)").
A capability that was requested AND approved but cannot run (a configuration conflict, a missing key) REFUSES the
Start with its reason (Resolved.refusal); it never silently drops out.
MP potions (0.1.6 C2, M6.3) are used only while skill.MP_POTION_LIVE_APPROVED is True, and the combat skill (C2, M6.2)
only while skill.SKILL_ATTACK_LIVE_APPROVED is True. Both through assembly.combat_extras, after effective_config: with
both False every result here is the C1 one. Each ALSO needs the app's run authorization naming it (c2_authorize;
safety review M1). A skill or MP potion that cannot be used is a note, never a refusal.
0.1.6 C3: jump attacks (jump_attack.py) likewise: the character's saved kinds (jump_attack.configured, their one
reader) are used only while jump_attack.JUMP_ATTACK_LIVE_APPROVED is True AND c2_authorize names "jump_attack", with
combat and every key they press (Alt, fixed; the arrows; the attack key) in the session keys and the guard's list
(jump_attack.setup); otherwise off with a note - and while the constant is False nothing is read and no note is added.
INV-80: exploration trips (SmartPatrolConfig.explore_unseen) follow from combat while APP_EXPLORE_UNSEEN_APPROVED is
True. No key or setting.
0.1.6 release (owner D-a, 2026-12-13): the three constants, the authorization and exploration are on (they were the
combat test builds' only, S3-S9); TEST_BUILD is None.

Nothing here sends a key or reads the screen: resolve() only reads the map's saved settings (msbot.map_settings, through
the shared assembly.effective_config, the lab session tool's own rule)."""
import math
from dataclasses import dataclass, field

# App capability approvals (P3 of the F-13 completion milestone): for the authorized private Cosmic lab only. Changed
# only by a reviewed commit. False: the capability is off with a named note, never a refusal.
APP_COMBAT_APPROVED = True
APP_POTIONS_APPROVED = True              # HP potions; MP potions only through mp_live() (0.1.6 C2)
APP_NATIVE_APPROVED = True
APP_STAND_JUMP_GRAB_APPROVED = True
APP_LOCATED_WALK_APPROVED = True
# A TEST BUILD text (0.1.6 combat test builds 1-6, owner 2026-12-12): when set, it is the FIRST note of every Resolved
# and its own field in as_features (summary.json), and release_build refuses every installer and distributable build
# (only a portable --no-installer build, marked TEST BUILD - NOT FOR DISTRIBUTION). None: a release checkout.
# 0.1.6 release candidate (owner D-a, 2026-12-13): None.
TEST_BUILD = None
# The C2 / C3 capabilities the app's run authorization grants (c2_authorize): EXACTLY these names. 0.1.6 release (owner
# D-a, 2026-12-13, after the test builds' S3-S9 evidence): granted in the app; they were test-build-only before.
APP_C2_CAPABILITIES = ("skill", "mp_potions", "jump_attack")
TEST_BUILD_CAPABILITIES = APP_C2_CAPABILITIES      # (the test builds' name for the same list)
# INV-80 (look where you cannot see; SmartPatrolConfig.explore_unseen, sightings.py): exploration trips toward the
# platform out of view longest. Not a user setting and no key: it follows from combat (monster goals). False: off,
# nothing read, no note and no Start-confirmation line. Test build 6 only until the owner's D-a (2026-12-13, after S9:
# lower floors in every 5-minute window, no collapse): on in the 0.1.6 release.
APP_EXPLORE_UNSEEN_APPROVED = True       # 0.1.6 release (owner D-a, 2026-12-13)
EXPLORE_NOTE = "exploration of platforms out of view (INV-80): on"
# Restricted Patrol Area (0.1.7, SmartPatrolConfig.patrol_area, area.py; owner OD-10, 2026-12-14): the run uses the map's
# saved area (msbot.patrol_area) only while this is True. False: nothing is read, no note, no refusal - the whole map, as
# before. 0.1.7 release (owner, 2026-12-14: acceptance closed on lab sessions PA1 + PA3, C1 merged): True. No saved
# area (or a cleared one) = the whole map, unchanged.
APP_PATROL_AREA_APPROVED = True
AREA_FIX = "open Patrol area on the Farming page, then save the area again or clear it"

MAX_SECONDS = 18000.0                    # 0.1.6 D-1 (owner, 2026-12-12): the longest app session, 300 minutes (was P4's
                                         # 40-minute lab sizing). There is NO unlimited mode.
DEFAULT_SECONDS = 300.0                  # P4: the default length = the validated lab sessions' length (D-1: kept)
MIN_SECONDS = 60.0                       # the shortest: shorter requests are raised to it (named in the notes)
# 0.1.6 D-1: the Farming page's duration choices in minutes (page_data sends this ONE list; the page adds "Custom", a
# whole number of minutes from MIN_SECONDS to MAX_SECONDS). The default (5 minutes) is a custom value.
PRESET_MINUTES = (15, 30, 60, 120, 180, 240, 300)
# The session-wide climb-attempt cap (SessionLimits.max_climb_attempts) is a SUPERVISED TEST bound of the lab tool, not a
# safety stop (executor.SessionLimits: "None = product behaviour"). It counted every climb, successful or not, so it
# ended a long app run that was not stuck (RC2, 2026-12-10: 32.3 of 40 min). Owner decision 2026-12-10 (option A): app
# runs use product behaviour. Every other limit stays: the session time limit, character lost, HP stop, HP unreadable,
# stale data, no movement, no progress, perception stall, F12, focus, Lie Detector, lab verification. The lab session
# tool (tools/smart_patrol_session.py) keeps its cap.
APP_CLIMB_CAP = None

# Classic input capability (2026-12-14): one 0.1.7 app approval shared by source and frozen builds.
# This is not a bypass: process identity, 1366x768 resolution, account, foreground,
# input ownership, key-release guard and every Start/stop gate remain mandatory.
APP_CLASSIC_INPUT_APPROVED = True


def classic_input_authorized(env=None):
    """True when Classic input is approved for this Windows build."""
    import sys
    return APP_CLASSIC_INPUT_APPROVED is True and sys.platform == "win32"


# (request / Resolved field, approval constant, the name shown to the user)
CAPABILITIES = (("combat", "APP_COMBAT_APPROVED", "combat"),
                ("hp_potions", "APP_POTIONS_APPROVED", "HP potions"),
                ("native", "APP_NATIVE_APPROVED", "native R-B8 pre-pass"),
                ("stand_jump_grab", "APP_STAND_JUMP_GRAB_APPROVED", "standing jump-grab (J2)"),
                ("located_walk", "APP_LOCATED_WALK_APPROVED", "located walk (occlusion recovery)"))
MP_NOTE = "MP potions off: not authorized (outstanding V1 requirement)"     # while MP_POTION_LIVE_APPROVED is False
MP_UNUSED_NOTE = ("MP potions off: they need the MP potion switch on (the Farming page), HP potions on and exactly one "
                  "MP potion on a key in Keyboard Mapping")
COMBAT_FOLLOWERS = "monster goals, rope jumps and progress goals: off (they follow from combat)"


@dataclass(frozen=True)
class RunRequest:
    """What the user asked for in React. The defaults ARE the validated configuration (B19): never weaker."""
    combat: bool = True
    hp_potions: bool = True
    native: bool = True
    stand_jump_grab: bool = True
    located_walk: bool = True
    seconds: float = DEFAULT_SECONDS


@dataclass(frozen=True)
class Resolved:
    """The effective configuration of one app run (resolve()). refusal None: it may start; else the Start is refused
    with that text and nothing may be built."""
    farm_cfg: object                     # msbot.farm.config.FarmConfig the session uses (the React attack key; HP only)
    combat: bool
    hp_potions: bool
    native: bool
    stand_jump_grab: bool
    located_walk: bool
    seconds: float
    climb_cap: object                    # always None: an app run has NO session-wide climb TEST cap (APP_CLIMB_CAP)
    session_keys: tuple                  # every key this configuration can press (sorted)
    notes: tuple                         # every capability that is off and why; MP potions always named
    refusal: object = None               # str: the Start is refused with it
    map_id: str = ""
    request: RunRequest = RunRequest()
    attack_key: str = ""
    release_keys: tuple = ()             # the key-release guard's keys this was checked against
    approvals: tuple = ()                # ((approval constant, value at resolve time), ...)
    configuration: dict = field(default=None, compare=False)   # session_keys.configuration_report (read-only)
    skill: object = None                 # 0.1.6 C2: the combat skill the run presses (skill.SkillSpec) or None
    jump_attack: tuple = ()              # 0.1.6 C3: the jump attack kinds the run uses (jump_attack.setup) or ()
    explore_unseen: bool = False         # INV-80: combat AND APP_EXPLORE_UNSEEN_APPROVED (the 0.1.6 release: True with combat)
    patrol_area: tuple = None            # the saved patrol area's rectangle the run uses (APP_PATROL_AREA_APPROVED), or
                                         # None: the whole map (no area saved, or the constant False)
    area_refusal: object = None          # str: the saved area cannot be used - the Start is refused (OD-3: never the
                                         # whole map in its place); also in `refusal`, so readiness is "not ready"
    area_platforms: tuple = ()           # the area's platform ids (validated on the map's geometry) - for the notes

    def as_features(self):
        """The summary's 'features', in the lab session tool's field names (plus the app's own capabilities)."""
        ap = dict(self.approvals)
        r = self.request
        return dict(combat_requested=r.combat, potions_requested=r.hp_potions, native_requested=r.native,
                    combat=self.combat, potions=self.hp_potions, native=self.native, notes=list(self.notes),
                    session_keys=list(self.session_keys), release_keys=list(self.release_keys),
                    combat_live_approved=ap.get("APP_COMBAT_APPROVED"),
                    potions_live_approved=ap.get("APP_POTIONS_APPROVED"),
                    native_live_approved=ap.get("APP_NATIVE_APPROVED"),
                    configuration=self.configuration,
                    stand_jump_grab_requested=r.stand_jump_grab, stand_jump_grab=self.stand_jump_grab,
                    located_walk_requested=r.located_walk, located_walk=self.located_walk,
                    hp_potions=self.hp_potions, mp_potions=bool(self.farm_cfg.mp_potion_key), approvals=ap,
                    attack_key=self.attack_key, seconds_requested=r.seconds, seconds=self.seconds,
                    climb_cap=self.climb_cap, refusal=self.refusal,
                    skill=None if self.skill is None else self.skill.to_json(),
                    skill_attack_live_approved=_skill().skill_live(), mp_potion_live_approved=_skill().mp_live(),
                    jump_attack=list(self.jump_attack), jump_attack_live_approved=_jump().live(),
                    explore_unseen=self.explore_unseen,
                    explore_unseen_approved=approved("APP_EXPLORE_UNSEEN_APPROVED"),
                    patrol_area=None if self.patrol_area is None else list(self.patrol_area),
                    patrol_area_platforms=list(self.area_platforms), patrol_area_refusal=self.area_refusal,
                    patrol_area_approved=approved("APP_PATROL_AREA_APPROVED"),
                    test_build=TEST_BUILD)                     # 0.1.6 combat test build only


def _skill():
    from . import skill
    return skill


def _jump():
    from . import jump_attack
    return jump_attack


def c2_authorize(cap):
    """0.1.6 C2, safety review M1: the app's run authorization of a C2 capability BY NAME (skill.CAPABILITY_SKILL /
    CAPABILITY_MP, jump_attack.CAPABILITY) -> (ok, why).
    It grants EXACTLY "skill", "mp_potions" and "jump_attack" (APP_C2_CAPABILITIES) and refuses every other name: in
    the combat test builds only until the owner's D-a (2026-12-13); in the 0.1.6 release since. The grant is not an
    enable: the user's own Farming page switches (the combat skill switched on, the MP potion switch, the saved jump
    attack kinds) and every existing check still decide, fail closed - and game input itself stays behind every
    existing gate (the app's input authorization, focus, the guard, the stops). The lab session tool keeps its own
    authorization (no lab grant names these)."""
    if isinstance(cap, str) and cap in APP_C2_CAPABILITIES:
        return True, f"0.1.6: {cap} as set on the Farming page"
    return False, f"no run authorization names {cap!r} in the app (not available yet)"


def skill_live():
    """0.1.6 C2: the combat skill usable in an app run NOW: skill.SKILL_ATTACK_LIVE_APPROVED AND the app's
    authorization naming skill.CAPABILITY_SKILL (c2_authorize). Pre-flip item 2: the combat skill / MP potion texts
    and readiness follow this and mp_live(), never a constant alone, so no text says the skill is used when a run may
    not press it."""
    return _skill().skill_live() and c2_authorize(_skill().CAPABILITY_SKILL)[0] is True


def mp_live():
    """0.1.6 C2: MP potions usable in an app run NOW: skill.MP_POTION_LIVE_APPROVED AND the app's authorization naming
    skill.CAPABILITY_MP (c2_authorize). False: MP potions off, MP_NOTE."""
    return _skill().mp_live() and c2_authorize(_skill().CAPABILITY_MP)[0] is True


def jump_live():
    """0.1.6 C3: jump attacks usable in an app run NOW: jump_attack.JUMP_ATTACK_LIVE_APPROVED AND the app's
    authorization naming jump_attack.CAPABILITY (c2_authorize through jump_attack.authorized: only an explicit
    (True, ...); any other answer or an error is no). The jump attack texts and readiness follow this, never the
    constant alone."""
    return _jump().live() and _jump().authorized(c2_authorize)[0] is True


def mp_text():
    """The Farming page's MP potion text (page_data), from mp_live() (the live constant AND the run authorization)."""
    return ("not enabled in this build" if not mp_live()
            else "Keyboard Mapping's MP potion key, while switched on under Potions and HP potions are on")


def approved(const):
    """The value of one approval constant NOW (read at call time, so a reviewed change - or a test's patch - counts)."""
    return bool(globals()[const])


def duration_text(seconds):
    """0.1.6 D-1: a session length as the Start confirmation says it - "5 minutes", "1 minute", "2 h", "4 h 15 min";
    a length that is not a whole number of minutes keeps its decimal minutes ("1.5 minutes")."""
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        return str(seconds)
    if not math.isfinite(s) or s < 0 or s % 60:
        return f"{s / 60:g} minutes"
    m = int(s // 60)
    if m < 60:
        return f"{m} minute" + ("" if m == 1 else "s")
    h, m = divmod(m, 60)
    return f"{h} h" + (f" {m} min" if m else "")


def _refusals(notes):
    """effective_config's fail-closed notes, as the reasons a requested AND approved capability cannot run."""
    out = []
    for n in notes:
        for prefix, what in (("--combat / --potions off: ", "combat and HP potions cannot run: "),
                             ("--combat off: ", "combat cannot run: "), ("--potions off: ", "HP potions cannot run: ")):
            if n.startswith(prefix):
                out.append(what + n[len(prefix):]); break
    return out


def patrol_area(store, map_id, catalog=None):
    """(rectangle or None, platform ids, note or None, refusal or None) of the map's saved patrol area for a run (owner
    OD-3, 2026-12-14). Only while APP_PATROL_AREA_APPROVED (else nothing is read: the whole map, no note):
      no file / cleared               -> the whole map (today's behaviour), no note;
      a valid area on today's data    -> its (clipped) rectangle, "patrol area: on (N platforms)";
      the map data changed (pin_changed), the area is invalid (no platform, ...), the file is damaged or of a newer
      version                         -> a REFUSAL naming why and what to do - never silently the whole map.
    catalog: the geometry catalog the run loads (msbot.geometry_catalog.Catalog), default the bot's own. Never writes or
    repairs the file. Never raises: a failure here is a refusal."""
    if not approved("APP_PATROL_AREA_APPROVED"):
        return None, (), None, None
    from .. import patrol_area as PA
    try:
        rr = PA.read(store.root, map_id)
        if rr.status in (PA.NONE, PA.CLEARED):
            return None, (), None, None
        if rr.status == PA.OTHER_SCHEMA:
            return None, (), None, ("the patrol area of this map was saved by a newer version of the bot; it is kept "
                                    "unchanged, and Smart Patrol does not start on this map until the newer version "
                                    "changes or clears it")
        if rr.status != PA.LOADED or rr.area is None:
            return None, (), None, f"the saved patrol area of this map cannot be read - {AREA_FIX}"
        if catalog is None:
            from .. import geometry_catalog as GC
            catalog = GC.Catalog(GC.ROOT)
        v = PA.validate(rr.area, PA.geometry_for(catalog, map_id))
        codes = [f.code for f in v.findings]
        if PA.PIN_CHANGED in codes:
            return None, (), None, f"the map data changed since the patrol area was saved - {AREA_FIX}"
        if v.status == PA.ERROR or not v.platforms or v.rect is None:
            why = next((f.text for f in v.findings if f.level == PA.ERROR), "no platform is inside it")
            return None, (), None, f"the saved patrol area cannot be used ({why.rstrip('.')}) - {AREA_FIX}"
        ids = tuple(h.id for h in v.platforms)
        n = len(ids)
        return tuple(v.rect), ids, f"patrol area: on ({n} platform{'' if n == 1 else 's'})", None
    except Exception as e:                                  # noqa: BLE001 - fail closed: a refusal, never the whole map
        return None, (), None, f"the saved patrol area could not be checked ({type(e).__name__}) - {AREA_FIX}"


def resolve(store, map_id, request, attack_key, guard_keys, catalog=None):
    """The effective configuration of an app run on catalog map `map_id` (Resolved). store: the ConfigStore whose
    map settings hold the saved keys; request: RunRequest; attack_key: the attack key chosen in React (the session
    presses exactly it); guard_keys: the keys the key-release guard releases. Order:
      1. the approval constants: a capability the user switched off, or one not approved, is off WITH a named note;
      2. assembly.effective_config(hp_only=True) with the React attack key (the lab session tool's own rule);
      3. a capability requested and approved that cannot run REFUSES the Start: the attack key is the jump key, the
         potion key is the attack key, the HP potion level is at or below the HP safety stop, the React attack key
         differs from the map's SAVED attack key, no HP potion key is saved, a key the guard would not release;
      4. the length clamped to [MIN_SECONDS, MAX_SECONDS]; no climb test cap (APP_CLIMB_CAP: product behaviour).
    0.1.6 C2: assembly.combat_extras adds the combat skill and the Keyboard Mapping MP potion, each only while its live
    constant (skill.py) is True AND c2_authorize names it (safety review M1; 0.1.6: all three); their problems are notes
    (the basic attack / HP potions only), never a refusal. MP potions are off and named (MP_NOTE) while mp_live() is
    False. 0.1.6 C3: the saved jump attacks (jump_attack.configured) through jump_attack.setup, only while
    JUMP_ATTACK_LIVE_APPROVED is True (else nothing is read): a note, never a refusal.
    0.1.7 patrol area (patrol_area(), only while APP_PATROL_AREA_APPROVED): the map's saved area, its note, or its
    refusal in Resolved.area_refusal AND in `refusal` (review F3: readiness reports `refusal`, so the area makes it
    "not ready" with its text, as the Start does; catalog: the run's geometry catalog)."""
    from dataclasses import replace
    from . import assembly
    from . import session_keys as SK
    from .executor import ExecConfig, SessionLimits
    approvals = tuple((const, approved(const)) for _, const, _ in CAPABILITIES)
    on, notes = {}, []
    for cap, const, label in CAPABILITIES:
        if not getattr(request, cap):
            on[cap] = False; notes.append(f"{label}: off (your setting)")
        elif not approved(const):
            on[cap] = False; notes.append(f"{label}: off (not approved for the app: {const} is False)")
        else:
            on[cap] = True
    if not on["combat"]:
        notes.append(COMBAT_FOLLOWERS)
    mp_at = len(notes)                                      # where the MP potion note goes (decided below)
    guard = tuple(sorted(set(guard_keys)))
    cfg, combat, potions, fc_notes, keys = assembly.effective_config(store, map_id, on["combat"], on["hp_potions"],
                                                                     list(guard), hp_only=True, attack_key=attack_key)
    cfg, skill, fc_notes, keys = assembly.combat_extras(store, cfg, combat, potions, fc_notes, list(guard),
                                                        attack_key=attack_key,       # 0.1.6 C2 (inert while False;
                                                        authorize=c2_authorize)      # M1: named by c2_authorize)
    if cfg.mp_potion_key and not mp_live():                 # hp_only already did it; never an MP key unless approved
        cfg = replace(cfg, mp_potion_key="")                # (defence in depth)
        xkw = {} if attack_key is None else {"key_attack": attack_key}
        keys = SK.session_keys(ExecConfig(allow_attack=combat, skill=skill, **xkw), cfg, combat, potions)
    if not cfg.mp_potion_key:
        notes.insert(mp_at, MP_NOTE if not mp_live() else MP_UNUSED_NOTE)
    jump = ()
    if combat and _jump().live():                           # 0.1.6 C3 (inert while False: nothing read, no note)
        xkw = {} if attack_key is None else {"key_attack": attack_key}
        jump, jn = _jump().setup(_jump().configured(store.root), combat, keys, guard, c2_authorize,
                                 ExecConfig(allow_attack=True, **xkw))
        if jn:
            notes.append(jn)
    explore = bool(combat and approved("APP_EXPLORE_UNSEEN_APPROVED"))   # INV-80 (0.1.6 release, owner D-a)
    if explore:
        notes.append(EXPLORE_NOTE)
    notes += [n for n in fc_notes if not n.startswith("--")]   # e.g. the map's MP key that is not used
    refusals = _refusals(fc_notes)          # (no HP potion key saved: "no potion key is set" - the MP key is dropped)
    lim = SessionLimits()                   # the session's own HP stop (FarmConfig.validate checks the farm one)
    if potions and cfg.hp_potion_key and cfg.hp_potion_pct <= lim.min_hp_pct:
        refusals.append(f"HP potions cannot run: the HP potion level ({cfg.hp_potion_pct:.0f} %) is at or below the "
                        f"HP safety stop ({lim.min_hp_pct:.0f} %)")
    missing = [k for k in keys if k not in guard]
    if missing:
        refusals.append(f"keys the key-release guard would not release: {missing}")
    try:
        seconds = float(request.seconds)
    except (TypeError, ValueError):
        seconds = DEFAULT_SECONDS
    if math.isnan(seconds):
        seconds = DEFAULT_SECONDS
    clamped = min(MAX_SECONDS, max(MIN_SECONDS, seconds))
    if clamped != seconds:
        notes.append(f"session length {seconds:g} s set to {clamped:g} s (allowed {MIN_SECONDS:g}-{MAX_SECONDS:g} s)")
    cap = APP_CLIMB_CAP
    area, area_ids, area_note, area_refusal = patrol_area(store, map_id, catalog)   # 0.1.7 (inert while False)
    if area_note:
        notes.append(area_note)
    if area_refusal:
        refusals = refusals + [area_refusal]
    if TEST_BUILD:                          # a combat test build only: the FIRST note of every run (release: None)
        notes.insert(0, TEST_BUILD)
    return Resolved(farm_cfg=cfg, combat=combat, hp_potions=potions, native=on["native"],
                    stand_jump_grab=on["stand_jump_grab"], located_walk=on["located_walk"], seconds=clamped,
                    climb_cap=cap, session_keys=tuple(keys), notes=tuple(notes),
                    refusal="; ".join(refusals) if refusals else None, map_id=str(map_id), request=request,
                    attack_key=str(attack_key), release_keys=guard, approvals=approvals,
                    configuration=SK.configuration_report(store, map_id, attack_key=attack_key),
                    skill=skill if combat else None, jump_attack=jump if combat else (), explore_unseen=explore,
                    patrol_area=area, area_refusal=area_refusal, area_platforms=area_ids)
