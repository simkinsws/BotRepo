"""The ONE assembly of a Smart Patrol session (F-13 slice 1, 2026-12-07; decision D4 of
C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/F13_SMART_PATROL_START_PLAN.md), shared by the lab session tool
(tools/smart_patrol_session.py, moved onto it mechanically: its gates, CLI, behaviour and summary are unchanged) and the
application's Smart Patrol run (msbot/smart_patrol/app_run.py).

Only the parts both need: the recording keyboard, the map's registration, one frame's registration + reference marker,
and the controller + session construction. Everything lab-only stays in the tool (its lab environment defaults, the
input gates, the key-release guard, the loop, the cleanup and the summary). Nothing here sends a key: the session is
given the InputEngine its caller built. Collaborators are imported inside the functions (resolved at call time), so the
tests' patches of msbot.smart_patrol.controller.Controller / executor.SmartPatrolSession / msbot.map_settings.load
reach them.

F-13 completion (package A1, 2026-12-07): the tool's pure helpers the app's run also needs moved here UNCHANGED - the
registration START gate (registration_gate and its GATE_* constants), the R-B8 log statistics (rb8_stats) and the
effective key configuration (effective_config). The tool re-exports the SAME objects (its behaviour and tests do not
change; no msbot module imports tools). session_limits: the climb test cap's rate for sessions longer than 300 s (the
rule of ms/lab-long-session 45345d9, reused; that branch is not merged). The app run no longer uses it: app runs have NO
climb test cap (app_config.APP_CLIMB_CAP, owner decision 2026-12-10, option A)."""
import time
from collections import deque
from dataclasses import replace

GATE_FRAMES, GATE_NEED = 6, 5      # start gate: registration frames examined after the minimap lock / confirmed ones needed
GATE_LOCK_WAIT_S = 2.0             # start gate: longest wait for the minimap rectangle lock - then refused
GATE_MAX_FRAMES = 120              # backstop: the sampling always ends (a clock that does not advance)
CLIMB_CAP_PER_S = 300.0            # the supervised climb TEST cap was sized for sessions of at most this length


class RecordingKeyboard:
    """DRY keyboard: records, never sends (same InputEngine code path as a real run). maxlen None: every event (the lab
    tool counts them for its summary); a number: only the newest maxlen events (the app's no-key run: bounded memory)."""

    def __init__(self, maxlen=None):
        self.events = [] if maxlen is None else deque(maxlen=maxlen)

    def down(self, key):
        self.events.append(("down", key, time.monotonic()))

    def up(self, key):
        self.events.append(("up", key, time.monotonic()))


class NoGeometry(LookupError):
    """The catalog has no valid geometry for the map (and ONLY that: an error while reading a listed map's files is
    not this - it propagates as before)."""


def registration(catalog, map_id, client=None):
    """(catalog entry, RegistrationOffset) of catalog map `map_id`; NoGeometry if the catalog has no valid geometry.
    0.1.7: `client` = the identified game client (msbot.client), passed to the provider. Only 'classic' adds the
    PROVISIONAL Classic confirmation (localize.CLASSIC_ART_MARGIN_OK); None and 'cosmic' keep today's rule exactly."""
    from .localize import RegistrationOffset
    if not catalog.has(map_id):
        raise NoGeometry(f"map {map_id} has no catalog geometry")
    e = catalog.maps[map_id]
    return e, RegistrationOffset(catalog.root / e["json"], catalog.root / e["png"], client=client)


def register(obs, image, reg, minimap_cfg=None, timed=None):
    """(observation, offset) of one frame: the frozen geometry registered on the frame's minimap and Smart Patrol's
    reference marker (localize.reference_marker), exactly as the session tool's loop did. Without a minimap rectangle
    the observation is returned unchanged and the offset is None. minimap_cfg: the profile's minimap settings;
    timed(name, fn): the caller's profiler (the tool's labels 'map: registration' / 'map: reference marker')."""
    from .localize import reference_marker
    timed = timed or (lambda name, fn: fn())
    off = None
    if obs.minimap is not None:
        x1, y1, x2, y2 = (int(v) for v in obs.minimap.rect)
        off = timed("map: registration", lambda: reg(image[y1:y2, x1:x2]))
        obs = timed("map: reference marker", lambda: reference_marker(obs, image, reg, off, minimap_cfg))
    return obs, off


def build(catalog, map_id, farm_cfg, engine, estop, log_dir, sp_cfg, ex_cfg, limits, controller_cls=None, notify=None,
          clock=None):
    """(session, controller, farm_cfg, map_info): the map's geometry with its WZ semantics (map_data.load: the WZ map
    scale, ladder and foothold flags), the controller (controller_cls, default controller.Controller) and the
    SmartPatrolSession on the caller's InputEngine / emergency stop. log_dir None: no session log. notify / clock: the
    session's optional arguments (left at their defaults when None)."""
    from . import executor as EX
    from . import map_data as MAP_DATA
    if controller_cls is None:
        from . import controller as CTL
        controller_cls = CTL.Controller
    geo, farm_cfg, map_info = MAP_DATA.load(catalog, map_id, farm_cfg)
    ctl = controller_cls(geo, farm_cfg, sp_cfg)
    kw = {k: v for k, v in (("notify", notify), ("clock", clock)) if v is not None}
    ses = EX.SmartPatrolSession(ctl, engine, estop, log_dir, ex_cfg, limits, **kw)
    return ses, ctl, farm_cfg, map_info


def no_key_limits(lim):
    """The app's internal no-key run (decision D3): only the open-loop watchdogs are off - no movement while walking,
    no progress, the climb-attempt cap and the session time cap (nothing moves the character, so they cannot hold);
    every other guard (E-stop, Lie Detector, focus, character lost, HP, stale / stalled capture, map) stays."""
    return replace(lim, max_seconds=1e9, max_climb_attempts=None, no_move_s=1e9, no_progress_s=1e9)


def session_limits(limits, seconds):
    """The supervised climb TEST cap (SessionLimits.max_climb_attempts: a test bound and a normal batch end, not a
    safety stop) counts per session and was sized for sessions of at most CLIMB_CAP_PER_S. A longer session keeps the
    same RATE: the cap once per started CLIMB_CAP_PER_S. Shorter sessions and product behaviour (None) are unchanged,
    and every other limit is untouched. Not used by the app run (app_config.APP_CLIMB_CAP: no climb test cap)."""
    if seconds <= CLIMB_CAP_PER_S or limits.max_climb_attempts is None:
        return limits
    import math
    return replace(limits, max_climb_attempts=limits.max_climb_attempts * math.ceil(seconds / CLIMB_CAP_PER_S))


def registration_gate(frame, floor_ok, clock=time.monotonic):
    """START GATE sampling (read-only): does the frozen geometry of the session's map register on the live minimap?
    frame() -> (capture frame, observation, registration (dx, dy, score) or None), as the session loop uses it.

    Rule: of the GATE_FRAMES frames starting with the first one on which the perception engine reports a LOCKED minimap
    rectangle, at least GATE_NEED must have a registration score >= floor_ok. That is the evidence and the count the
    gate always required (8 start frames, >= 5 confirmed; the rectangle lock needs 3 identical detections, so at most 6
    of the 8 could ever be confirmed: 5 of 6). What changed (2026-12-02, HHG2_START_GATE_INVESTIGATION.md): frames
    taken while the rectangle is still being ACQUIRED are no longer counted as "the map does not match". On HHG II the
    automatic rectangle alternates between candidates at start-up; the lock often came after 3-7 frames and the correct
    map was refused about half the time (recorded starts: 121 of 205 passed).
    Fail closed, as before: no lock within GATE_LOCK_WAIT_S -> refused; another map, a hidden minimap or a scene box
    locked as the minimap never reach the score -> refused. ONE window, no retry; no threshold changed.

    Returns (ok, record). The record is written to summary.json ('gate_check'): the decision, its reason, and for every
    sampled frame the time, the rectangle (or why there is none), the offset, the score and whether it counted - a
    refusal can be explained from the log alone."""
    t0, rows, lock, ended = clock(), [], None, None
    while ended is None:
        _, o, off = frame()
        t = clock() - t0
        mm = getattr(o, "minimap", None)
        ok = bool(mm is not None and off is not None and off[2] >= floor_ok)
        rows.append(dict(t=round(t, 3), rect=None if mm is None else [int(v) for v in mm.rect],
                         detail=None if mm is not None else (getattr(o, "minimap_detail", "") or "")[:100],
                         offset=None if off is None else [int(off[0]), int(off[1])],
                         score=None if off is None else round(float(off[2]), 4), confirmed=ok))
        if lock is None and mm is not None:
            lock = len(rows) - 1
        if lock is not None:
            if len(rows) - lock >= GATE_FRAMES:
                ended = "sampled"
        elif t >= GATE_LOCK_WAIT_S:
            ended = f"no minimap rectangle locked within {GATE_LOCK_WAIT_S:.1f} s"
        elif len(rows) >= GATE_MAX_FRAMES:
            ended = f"no minimap rectangle locked within {GATE_MAX_FRAMES} frames"
    n = sum(r["confirmed"] for r in rows[lock:]) if lock is not None else 0
    passed = ended == "sampled" and n >= GATE_NEED
    reason = (ended if ended != "sampled" else
              f"registration confirmed on {n} of the {GATE_FRAMES} frames after the minimap lock (needs {GATE_NEED})")
    return passed, dict(ok=passed, reason=reason, lock_frame=lock, confirmed=n, need=GATE_NEED, of=GATE_FRAMES,
                        floor_ok=floor_ok, lock_wait_s=GATE_LOCK_WAIT_S, frames=rows)


def effective_config(store, map_id, combat, potions, guard_keys, hp_only=False, attack_key=None):
    """(farm settings, combat, potions, notes, the keys this session can press). Movement-only sessions use the default
    farm settings, exactly as before. Potions take the map's potion settings (msbot.map_settings) and nothing else.
    A feature whose configuration is inconsistent, or whose keys the key-release guard would not release, is turned
    off (fail closed) and the reason is reported. Combat also refuses when the map's SAVED settings name another attack
    key than the session would press (the user's configuration is never overridden silently).
    attack_key (F-13 completion A2; None = the lab tool's call, exactly as before): the key the app's run presses (the
    React setting) - the farm settings and the executor's checks use it instead of the default; every check above
    applies to it unchanged.
    K-2 (Keyboard Mapping, D-2: resolve at use): while the character's keys file is in force
    (msbot.character_keys), its three role keys replace the map's saved ones; an unreadable keys file turns combat
    and potions off with its own note (the app Start then refuses). The saved-attack-key check also applies to them."""
    from dataclasses import replace
    from .. import character_keys as CK
    from .. import map_settings as MS
    from ..farm.config import FarmConfig
    from . import session_keys as SK
    from .executor import ExecConfig
    base = FarmConfig() if attack_key is None else FarmConfig(key_attack=attack_key)
    xkw = {} if attack_key is None else {"key_attack": attack_key}
    cfg, notes, saved, saved_src = base, [], None, None
    if combat or potions:
        try:
            saved, saved_src = MS.load(store, map_id)
        except Exception as e:                                       # unreadable settings: neither feature
            notes.append(f"--combat / --potions off: the map's settings could not be read ({type(e).__name__}: {e})")
            combat = potions = False
        else:
            try:
                roles = CK.roles(store)
            except CK.CharacterKeysError as e:                       # K-2: an unreadable keys file: neither feature
                notes.append(f"--combat / --potions off: the character keys file could not be read "
                             f"({type(e).__name__}: {e})")
                combat = potions = False
            else:
                if roles is not None:
                    saved, saved_src = CK.apply(saved, roles), CK.SOURCE
    if potions:
        cfg = SK.with_potions(cfg, saved)
        if hp_only and cfg.mp_potion_key:            # the real game window: HP potions only (the user's approval)
            notes.append(f"{MAP_MP_OFF} ({cfg.mp_potion_key!r}; MP potions come only from the Keyboard Mapping "
                         f"MP potion key, where approved)")
            cfg = replace(cfg, mp_potion_key="")
    x = ExecConfig(allow_attack=combat, **xkw)
    for feature in ("combat", "potions"):
        if not (combat if feature == "combat" else potions):
            continue
        why = SK.problems(x, cfg, combat=feature == "combat", potions=feature == "potions")
        if feature == "combat" and saved_src == "map settings" and saved.key_attack != cfg.key_attack:
            why.append(f"the map's saved attack key {saved.key_attack!r} differs from the key the session would press "
                       f"({cfg.key_attack!r})")
        if feature == "combat" and saved_src == CK.SOURCE and saved.key_attack != cfg.key_attack:
            why.append(f"the character's attack key {saved.key_attack!r} (Keyboard Mapping) differs from the key the "
                       f"session would press ({cfg.key_attack!r})")
        keys = SK.session_keys(x, cfg, combat=feature == "combat", potions=feature == "potions")
        missing = [k for k in keys if k not in guard_keys]
        if missing:
            why.append(f"keys the key-release guard would not release: {missing}")
        if why:
            notes.append(f"--{feature} off: " + "; ".join(why))
            if feature == "combat":
                combat = False
            else:
                potions = False; cfg = base
    return cfg, combat, potions, notes, SK.session_keys(ExecConfig(allow_attack=combat, **xkw), cfg, combat, potions)


MAP_MP_OFF = "MP potions off: the map's own MP key is not used"    # effective_config's note (hp_only) of an unused map key
MP_SWITCHED_OFF = "MP potions off: switched off on the Farming page"   # 0.1.6 settings: the saved MP switch is off
MP_LEVEL_OWN = "your character's level"                                 # 0.1.6 key scope P2: which MP potion level
MP_LEVEL_MAP = "this map's level, none saved for your character"        # ... a run uses (combat_extras' note)


def no_authorization(cap):
    """combat_extras' default authorize: nothing names a C2 capability (fail closed)."""
    return False, f"no run authorization names {cap!r}"


def _authorized(authorize, cap):
    """(ok, why) from an authorize callable; anything but an explicit (True, ...) refuses (fail closed)."""
    try:
        res = (authorize or no_authorization)(cap)
        ok, why = (res[0], res[1]) if isinstance(res, tuple) and len(res) == 2 else (False, "an invalid answer")
    except Exception as e:                                     # fail closed
        return False, f"the authorization of {cap!r} could not be checked ({type(e).__name__})"
    if ok is True:
        return True, None
    return False, why or f"no run authorization names {cap!r}"


def combat_extras(store, cfg, combat, potions, notes, guard_keys, attack_key=None, authorize=None):
    """0.1.6 C2 (msbot/smart_patrol/skill.py), the step AFTER effective_config (whose result it takes unchanged):
    (farm settings, skill SkillSpec or None, notes, the keys this session can press).
      - combat skill (M6.2): only in a combat session while SKILL_ATTACK_LIVE_APPROVED is True AND the run's
        authorization names skill.CAPABILITY_SKILL: the character's switched-on combat skill on exactly ONE pressable
        key (skill.resolve_skill). It must be usable (skill.unusable: range, cycle vs the attack burst), its key must
        pass session_keys.skill_problems and be released by the key-release guard; otherwise the skill is off with a
        note and the basic attack is used (fail closed: the skill only, never combat).
      - MP potions (M6.3): only in a potions session while MP_POTION_LIVE_APPROVED is True AND the run's authorization
        names skill.CAPABILITY_MP: the ONE key whose Keyboard Mapping item is an MP potion (skill.resolve_mp_potion)
        becomes mp_potion_key (0.1.6 key scope P2: the character's saved MP potion level, skill.mp_level, is the
        level; without one the map's saved mp_potion_pct, as before; the note names which: MP_LEVEL_OWN /
        MP_LEVEL_MAP); it must pass session_keys.problems (FarmConfig.validate's level rule included) and be
        released by the guard, else MP potions are off with a note (HP potions unchanged). A map MP key
        effective_config dropped stays unused. 0.1.6 settings: and only when the character's SAVED combat setting
        switches them on (skill.mp_switched_on; fail closed: missing, unreadable or off = off with MP_SWITCHED_OFF;
        nothing else is then read or asked).
    authorize(capability) -> (ok, why): the caller's run authorization of a C2 capability BY NAME (safety review M1).
    None (the default) refuses both: a constant flip alone never grants them, and an existing combat / potions
    authorization is never asked here. Only an explicit (True, ...) allows; an error refuses.
    With both constants False the result is exactly the input: (cfg, None, notes, the same keys) - the C1 / 0.1.5
    behaviour. Never raises on a bad resource (skill.resolve_*: no skill / no MP potion with a note)."""
    from dataclasses import replace
    from . import session_keys as SK
    from . import skill as SKILL
    from .executor import ExecConfig
    xkw = {} if attack_key is None else {"key_attack": attack_key}
    notes, spec = list(notes), None
    if potions and SKILL.mp_live() and not SKILL.mp_switched_on(store.root):
        notes.append(MP_SWITCHED_OFF)
    elif potions and SKILL.mp_live():
        key, why = SKILL.resolve_mp_potion(store.root)
        ok, refused = _authorized(authorize, SKILL.CAPABILITY_MP) if key else (False, None)
        if key and not ok:
            notes.append(f"MP potions off: {refused}")
        elif key:
            own = SKILL.mp_level(store.root)        # 0.1.6 key scope P2: the character's level, else the map's
            trial = replace(cfg, mp_potion_key=key, **({} if own is None else {"mp_potion_pct": float(own)}))
            bad = SK.problems(ExecConfig(allow_attack=combat, **xkw), trial, combat=False, potions=True)
            missing = [] if key in guard_keys else [key]
            if missing:
                bad.append(f"keys the key-release guard would not release: {missing}")
            if bad:
                notes.append("MP potions off: " + "; ".join(bad))
            else:
                notes = [n for n in notes if not n.startswith(MAP_MP_OFF)]
                which = MP_LEVEL_OWN if own is not None else MP_LEVEL_MAP
                notes.append(f"MP potions: Keyboard Mapping key {key!r} below {trial.mp_potion_pct:g} % MP ({which})")
                cfg = trial
        elif why:
            notes.append(f"MP potions off: {why}")
    if combat and SKILL.skill_live():
        spec, why = SKILL.resolve_skill(store.root)
        ok, refused = _authorized(authorize, SKILL.CAPABILITY_SKILL) if spec is not None else (False, None)
        if spec is not None and not ok:
            notes.append(f"combat skill off (the basic attack is used): {refused}"); spec = None
        elif spec is not None:
            unfit = SKILL.unusable(spec, cfg.attack_burst_s)
            bad = [unfit] if unfit else SK.skill_problems(ExecConfig(allow_attack=True, skill=spec, **xkw), cfg)
            if spec.key not in guard_keys:
                bad.append(f"keys the key-release guard would not release: {[spec.key]}")
            if bad:
                notes.append("combat skill off (the basic attack is used): " + "; ".join(bad)); spec = None
            else:
                notes.append(f"combat skill: {spec.name} on key {spec.key!r}, range {spec.range_text}")
        elif why:
            notes.append(f"combat skill off (the basic attack is used): {why}")
    x = ExecConfig(allow_attack=combat, skill=spec, **xkw)
    return cfg, spec, notes, SK.session_keys(x, cfg, combat, potions)


def rb8_stats(rows, limit_s, ticks):
    """--rb8-log summary. rows: (picture age s or None, R-B8 status or None, detection ms or None) per decision tick."""
    ages = sorted(a * 1000 for a, _, _ in rows if a is not None)
    det = sorted(d for _, _, d in rows if d)
    q = lambda v, p: round(v[min(len(v) - 1, int(p * len(v)))], 1) if v else None                    # noqa: E731
    over = sum(1 for a, _, _ in rows if a is not None and a > limit_s)
    unusable = sum(1 for a, s, _ in rows if a is None or s not in ("ok", "partial") or a > limit_s)
    n = max(1, len(rows))
    return dict(ticks=ticks, logged=len(rows), with_picture=len(ages), limit_ms=round(limit_s * 1000),
                picture_age_ms=dict(median=q(ages, .5), p95=q(ages, .95), max=q(ages, 1.0)),
                over_limit_share=round(over / n, 4), unusable_share=round(unusable / n, 4),
                detection_ms=dict(median=q(det, .5), p95=q(det, .95)))
