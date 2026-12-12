"""0.1.6 "Combat & Job Support", package C2 = M6.2 (standing skill attack) + M6.3 (MP potions), OFFLINE
(C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3; R2.1 range, R2.2, R2.3;
revision 1 design 3.3-3.6). LIVE USE IS NOT APPROVED: both constants below are False.

The two live locks (changed only by a reviewed commit, after the owner's approval and the independent safety review):
  SKILL_ATTACK_LIVE_APPROVED  the character's combat skill (combat.json + its ONE Keyboard Mapping key) may replace the
                              basic attack key in Smart Patrol's gated attack;
  MP_POTION_LIVE_APPROVED     the MP potion on its Keyboard Mapping key may be used on the existing potion path.
They are read where a session's keys are decided - assembly.combat_extras (the lab session tool AND the app's
app_config.resolve), session_keys.release_keys_lab (the lab key-release guard) and the texts (combat_config,
readiness, app_config) - so with both False NO session, real game window or not, ever gets a skill key or a Keyboard
Mapping MP potion key: behaviour is the C1 / 0.1.5 one (the basic attack, HP potions). Tests patch them.
A constant flip ALONE never grants either one on the real game window (safety review M1): there each also needs a run
authorization that NAMES its own capability - CAPABILITY_SKILL ("skill") / CAPABILITY_MP ("mp_potions") - checked
through combat_extras' authorize callable. An existing combat or potions authorization (the lab grant's flags, an
operator-confirmed batch, the operator console's YES) never covers them, and no run authorization can name them yet,
so on the real game window they stay refused even with the constants True (fail-closed). Adding them to the lab grant
is a separate, owner-approved change.

M6.2, SkillAttack (one per session; only when a skill resolved): per decision tick, BEFORE the controller decides,
  choose() says whether this tick's attack is the skill or the unchanged basic attack, and the session gives the
  planner the matching range (the skill's DATA range, combat_config.skill_range: base + the passive's bonus at the
  saved level, the base alone at a level the data lacks; the basic attack's own 70 px otherwise). The vertical band is
  unchanged. The gated attack (the farm loop's _attack, the ONLY attack path) then presses that key; its interval is
  the cycle of the key the LAST burst pressed. Basic attack whenever:
    - MP is not read on this tick's fresh observation (age <= the session's stale_s);
    - MP is below MP_MIN_PCT, until it is back at MP_RESUME_PCT (hysteresis);
    - the cast check paused the skill (for the rest of the session), or is waiting for its judgement.
  Cast check (fail-safe, revision 1 3.5): the MP reading of each skill cast's tick (taken before the press) is kept;
  every CAST_CHECK_N casts, however far apart (no time window: safety review m1), are judged on the first fresh MP
  reading captured >= JUDGE_AFTER_S after the last of them, BEFORE any further cast: MP at the first cast minus that
  reading >= MIN_DROP_PCT -> it fires (a new window starts); less -> the skill is paused for the rest of the session and
  the basic attack carries on (logged, PAUSED_TEXT). So a skill that does not fire is paused within CAST_CHECK_N casts
  whatever their spacing. An MP potion clears the window, and for MP_POTION_HOLD_S after it the basic attack is used
  (the bar rises then), so every skill cast is counted. Deviations from 3.5, both toward pausing: the engine reads the
  MP BAR in percent only (no maximum MP), so "the data cost of 3 casts" is a fixed MIN_DROP_PCT; there is no hit
  evidence (no "OR a hit" clause). Known limits: an MP drop from another cause (the double-tap movement skill, an
  MP-draining monster) reads as firing; a very large MP pool, or MP regeneration across widely spaced casts, can make 6
  casts smaller than MIN_DROP_PCT (then the skill pauses: the safe direction).
  A skill whose data range is below MIN_RANGE_PX or whose cycle is shorter than the basic attack's burst +
  MIN_CYCLE_MARGIN_S is not used at all (unusable(); safety review m3; the session gets a note).
M6.3: the MP potion key (combat_config.mp_potion_lookup: exactly one key whose item is an MP potion) goes into the farm
  settings' mp_potion_key; the session's EXISTING potion step drinks it (same freshness, one key per frame, judged on
  later frames, 3 without effect -> MP potions off) through the policy's mp_potion row (the potion row without a
  recovery episode). The level is the settings' mp_potion_pct (default 20 %). Nothing when no MP potion is mapped.
Every number marked PROVISIONAL is an assumption from ONE character's recordings, never a measurement of this one."""
import logging
import math
from dataclasses import dataclass

log = logging.getLogger("msbot.smart_patrol")

SKILL_ATTACK_LIVE_APPROVED = False   # the combat skill in Smart Patrol's gated attack: NOT approved (owner, later)
MP_POTION_LIVE_APPROVED = False      # MP potions from Keyboard Mapping: NOT approved (own safety review + authorization)

CAPABILITY_SKILL = "skill"          # the run authorization's name for the combat skill (M1; none can name it yet)
CAPABILITY_MP = "mp_potions"        # ... and for the Keyboard Mapping MP potion

CAST_CHECK_N = 6            # R2.3: a non-firing skill is paused within 6 casts (any spacing)
MIN_DROP_PCT = 3.0          # PROVISIONAL: the MP bar must drop at least this much over the window. Lab character [M,
                            # one character]: 16 MP per throw, max MP 944-969 (~1.7 % per throw: 3 throws ~5 %, 6 ~10 %),
                            # regeneration ~+23 MP per 10 s (~1 % over a 6-cast window); the bar saw one throw in 16/32
JUDGE_AFTER_S = 0.3         # PROVISIONAL: the judging reading is captured at least this long after the last cast
MP_MIN_PCT = 15.0           # PROVISIONAL (revision 1, 3.6): below this MP the basic attack ...
MP_RESUME_PCT = 25.0        # PROVISIONAL: ... until MP is back at this (hysteresis)
MP_POTION_HOLD_S = 2.5      # PROVISIONAL: after an MP potion its rise (judged within potion_check_s 1.5 s) settles
MIN_RANGE_PX = 1            # m3: a data range below this is no usable range (the skill is off)
MIN_CYCLE_MARGIN_S = 0.1    # m3: the skill's cycle must exceed the basic attack's burst by at least this
PAUSED_TEXT = "{name} does not seem to fire: check its key in the game, MP and throwing stars"   # revision 1, 3.5
SAVING_TEXT = "Saving MP: basic attack"                                                            # revision 1, 3.6


def skill_live():
    """SKILL_ATTACK_LIVE_APPROVED now (read at call time: a reviewed change - or a test's patch - counts)."""
    return bool(SKILL_ATTACK_LIVE_APPROVED)


def mp_live():
    """MP_POTION_LIVE_APPROVED now (read at call time)."""
    return bool(MP_POTION_LIVE_APPROVED)


def unusable(spec, burst_s):
    """m3: None when the skill can be used with this basic-attack burst (seconds), else the customer text why not: a
    data range below MIN_RANGE_PX, or a cycle shorter than the burst + MIN_CYCLE_MARGIN_S (the gate's interval would
    otherwise let a burst start while the last one is still held)."""
    if spec is None:
        return "no combat skill"
    try:
        rng, iv, burst = float(spec.range_px), float(spec.interval_s), float(burst_s)
    except (TypeError, ValueError):
        return f"{getattr(spec, 'name', 'the skill')}: its range or cycle is not a number"
    if not math.isfinite(rng) or rng < MIN_RANGE_PX:
        return f"{spec.name}: its range ({spec.range_text}) is below {MIN_RANGE_PX} px"
    if not math.isfinite(iv) or not math.isfinite(burst) or iv < burst + MIN_CYCLE_MARGIN_S:
        return (f"{spec.name}: its cycle ({iv:.2f} s) is shorter than the attack burst ({burst:.2f} s) + "
                f"{MIN_CYCLE_MARGIN_S:.1f} s")
    return None


@dataclass(frozen=True)
class SkillSpec:
    """The resolved combat skill of one session: its ONE Keyboard Mapping key and its profile values."""
    key: str                  # the input layer's key name (character_keys.BACKEND_CODE)
    item: str                 # the canonical catalog id
    name: str
    range_px: int             # the data range (base + the passive's bonus at the saved level), whole px (floor)
    range_text: str           # with its source kind ("about 90 px (estimate)")
    interval_s: float         # the profile's cycle (PROVISIONAL for Lucky Seven)
    passive_level: object = None

    def to_json(self):
        return dict(key=self.key, item=self.item, name=self.name, range_px=self.range_px, range=self.range_text,
                    interval_s=self.interval_s, passive_level=self.passive_level)


def _status(data_root):
    from .. import character_keys as CK
    from .. import combat_config as CC
    from .. import combat_profile as CP
    prof = CP.profile()
    return prof, CC.status(data_root, prof, CK.catalog(), CK.layout().codes)


def resolve_skill(data_root):
    """(SkillSpec or None, why): the character's switched-on combat skill on exactly ONE key the bot may press
    (combat_config.skill_lookup state ok) with a range and a cycle in the combat profile. why: None without a chosen
    skill (nothing to report), else the customer text of what is missing. Never raises (an error: None + why)."""
    from .. import combat_config as CC
    from .. import combat_profile as CP
    try:
        prof, (cfg, note, look, rng, _) = _status(data_root)
        if note is not None:
            return None, note
        if look.state == CC.OFF:
            return None, None
        if look.state != CC.OK:
            return None, look.text
        iv = CP.value(prof.entry(look.item), "interval_s")
        if rng is None or iv is None or not rng.value > 0 or not iv.value > 0:
            return None, f"{look.name}: the bot's combat data has no range or cycle for it"
        return SkillSpec(look.key, look.item, look.name, int(math.floor(rng.value)), rng.text, float(iv.value),
                         cfg.passive_level), None
    except Exception as e:                                   # fail closed: no skill
        log.exception("combat skill: could not be resolved")
        return None, f"the combat skill could not be checked ({type(e).__name__})"


def resolve_mp_potion(data_root):
    """(key or None, why): the ONE key whose Keyboard Mapping item is an MP potion (combat_config.mp_potion_lookup
    state ok). why: None when no MP potion is on a key (nothing to report), else the customer text. Never raises."""
    from .. import combat_config as CC
    try:
        _, (_, _, _, _, mp) = _status(data_root)
        if mp.state == CC.OK:
            return mp.key, None
        return None, None if mp.state == CC.NOT_MAPPED else mp.text
    except Exception as e:
        log.exception("MP potion: could not be resolved")
        return None, f"the MP potion key could not be checked ({type(e).__name__})"


def mp_switched_on(data_root):
    """0.1.6 settings: True only when the saved combat setting switches MP potions on (combat.json "mp_potions" true,
    combat_config.read). Fail closed: no file, a file that cannot be read or used, the switch off or any error are
    False. Called only while MP potions are live (assembly.combat_extras). Never raises."""
    from .. import combat_config as CC
    try:
        cfg, note = CC.read(data_root)
        return note is None and cfg.mp_potions is True
    except Exception:
        log.exception("MP potion switch: could not be read")
        return False


class SkillAttack:
    """M6.2's choice between the skill and the basic attack, the cast check and the MP hysteresis (module docstring).
    Pure bookkeeping: it never sends a key; the session presses through the unchanged gate."""

    def __init__(self, spec, basic_range, basic_interval, stale_s):
        self.spec, self.basic_range, self.basic_interval, self.stale_s = spec, basic_range, basic_interval, stale_s
        self.low = False              # MP hysteresis: below MP_MIN_PCT, not yet back at MP_RESUME_PCT
        self.paused = None            # the cast check's verdict: the skill is off for the rest of the session (text)
        self.casts = []               # the window: [(time sent, MP % on the cast's tick)]
        self.last_iv = None           # the cycle of the key the last burst pressed (None: no burst yet)
        self.hold_until = -1e9        # the basic attack until then (an MP potion's rise): every skill cast is counted
        self.use = False; self.why = "no decision yet"
        self.casts_sent = self.basic_sent = self.confirmed = 0

    # ------------------------------------------------------------------ per tick
    def _mp(self, obs, now):
        v = getattr(obs, "mp", None)
        return v.percent if v is not None and now - obs.t <= self.stale_s else None

    def choose(self, obs, now):
        """True: this tick's attack is the skill (its range and key); False: the basic attack. self.why says why."""
        mp = self._mp(obs, now)
        self._judge(obs, mp)
        if mp is not None:
            if self.low and mp >= MP_RESUME_PCT:
                self.low = False
            elif not self.low and mp < MP_MIN_PCT:
                self.low = True
        if self.paused:
            self.use, self.why = False, "basic attack: " + self.paused
        elif mp is None:
            self.use, self.why = False, "basic attack: MP not read on a fresh frame"
        elif self.low:
            self.use, self.why = False, (f"{SAVING_TEXT} (MP {mp:.0f} %; {self.spec.name} again from "
                                         f"{MP_RESUME_PCT:.0f} %)")
        elif now < self.hold_until:
            self.use, self.why = False, "basic attack: an MP potion's rise settles first"
        elif len(self.casts) >= CAST_CHECK_N:
            self.use, self.why = False, f"basic attack: checking that {self.spec.name} fires (MP after {CAST_CHECK_N} casts)"
        else:
            self.use, self.why = True, f"{self.spec.name} (key {self.spec.key}, {self.spec.range_text})"
        return self.use

    def range_px(self):
        return self.spec.range_px if self.use else self.basic_range

    def key(self):
        """(key, interval_s) for the gate: this tick's key; the least time since the last burst = the LAST burst's
        cycle (None before the first burst: the gate's own interval then never applies)."""
        return (self.spec.key if self.use else None), self.last_iv

    def sent(self, obs, now):
        """a burst went out on this tick (the gate's count rose)."""
        if self.use:
            self.casts_sent += 1; self.last_iv = self.spec.interval_s
            mp = self._mp(obs, now)
            if mp is not None:                     # choose() used the skill only on a fresh MP reading
                self.casts.append((now, mp))
        else:
            self.basic_sent += 1; self.last_iv = self.basic_interval

    def mp_potion(self, now):
        """an MP potion went out: the window cannot be judged across its rise."""
        self.casts = []; self.hold_until = now + MP_POTION_HOLD_S

    # ------------------------------------------------------------------ the cast check
    def _judge(self, obs, mp):
        if self.paused or not self.casts:
            return
        # no time window (m1): CAST_CHECK_N casts are judged however far apart they are, so a skill that does not
        # fire is paused within CAST_CHECK_N casts (regeneration over wide spacing errs toward pausing)
        if len(self.casts) < CAST_CHECK_N or mp is None or obs.t < self.casts[-1][0] + JUDGE_AFTER_S:
            return
        first = self.casts[0][1]
        if first - mp >= MIN_DROP_PCT:
            self.confirmed += 1; self.casts = []
            return
        self.casts = []
        self.paused = (PAUSED_TEXT.format(name=self.spec.name) + f" (MP {first:.0f} % -> {mp:.0f} % over "
                       f"{CAST_CHECK_N} casts) - paused for this session")
        log.warning("combat skill paused: %s", self.paused)

    def note(self):
        """the session row's 'skill' field."""
        return self.why

    def summary(self):
        return dict(skill=self.spec.to_json(), casts=self.casts_sent, basic=self.basic_sent,
                    confirmed_windows=self.confirmed, paused=self.paused)
