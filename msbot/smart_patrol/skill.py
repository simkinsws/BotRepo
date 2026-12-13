"""0.1.6 "Combat & Job Support", package C2 = M6.2 (standing skill attack) + M6.3 (MP potions), OFFLINE
(C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/V016_COMBAT_JOB_SUPPORT_PROPOSAL.md, revision 3; R2.1 range, R2.2, R2.3;
revision 1 design 3.3-3.6). Both constants below are True: the 0.1.6 test builds and, since the owner's D-a
(2026-12-13), the 0.1.6 release; an app run still needs app_config.c2_authorize naming the capability.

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
    - MP is not read on this tick's fresh observation (age <= the session's stale_s): unreliable MP, that tick only;
    - MP is below MP_MIN_PCT, until it is back at MP_RESUME_PCT (hysteresis): insufficient MP;
    - the MP check is resting the skill after "no MP use seen" (RETRY_S, then the skill again; never session-long).
  MP check (S3 diagnostic revision 2, owner 2026-12-12; replaces the 6-cast check that paused the skill for the whole
  session): a WINDOW opens at a skill use whose tick has a fresh MP reading; its reference = that reading. Every later
  fresh reading raises the reference when higher (regeneration and potions only raise it); a fresh reading at or below
  reference - FALL_PCT = "MP use seen": the window closes as confirmed and the next use opens a new one. Verdict "no MP
  use seen": >= CHECK_USES counted uses in the window AND a fresh reading captured at or after the CHECK_USES-th use +
  SETTLE_S with still no fall -> the skill rests RETRY_S (the basic attack, REST_TEXT in the app log), then a new window.
  There is no "checking" phase: the skill is used while the window is open and during SETTLE_S. Not judged (the window
  is DISCARDED, no verdict): an MP potion went out (its rise), or no fresh MP reading for UNREAD_S (unreliable MP). So
  insufficient MP (the hysteresis, the MP potion path), a skill that shows no MP use and unreadable MP stay apart.
  Close strike: an OWNER-REPORTED mechanic (2026-12-12), NOT a verified game mechanic - for an Assassin, Lucky Seven
  pressed with a monster very close may give a close-range strike that uses no MP. Data-driven: SkillSpec.close_px from
  the combat profile's optional close_strike_px (an UNMEASURED placeholder distance; None for every skill without it).
  For such a skill a use is NOT counted toward CHECK_USES and never brings the verdict when either
    - a monster on the player's level lies within close_px on either side (the decided target's dx and the planner's
      own monster list of that decision, when available) - "close (N px), not counted"; or
    - being hit (the detector misses overlapping monsters and monsters on top of the character): the use tick's fresh
      HP reading is below the highest fresh HP reading of the previous CONTACT_S - "contact (HP a -> b %), not
      counted".
  A fall after such a use still counts as "MP use seen" (MP is evidence either way). Without monster or HP evidence a
  use counts. Existing readings only: no new perception. Skills without close_px are unchanged.
  Row note (diagnostics, no log line per tick): every skill use with its MP reading ("use at MP 97.2 %"), "MP use seen
  (ref -> reading)" every time, uncounted uses with their evidence, discards, and the open window's state.
  Known limits: an MP drop from another cause (the double-tap movement skill, an MP-draining monster) reads as "seen";
  regeneration between widely spaced uses can hide a real one (then a rest of RETRY_S: the safe direction, bounded).
  A one-step jitter of the MP bar also reads as "seen", so a skill that never fires may rarely rest on a noisy bar;
  HP jitter can mark uses of a close_px skill as "contact". Both follow the owner's choice never to disable the skill
  on an inconclusive reading.
  A skill whose data range is below MIN_RANGE_PX or whose cycle is shorter than the basic attack's burst +
  MIN_CYCLE_MARGIN_S is not used at all (unusable(); safety review m3; the session gets a note).
M6.3: the MP potion key (combat_config.mp_potion_lookup: exactly one key whose item is an MP potion) goes into the farm
  settings' mp_potion_key; the session's EXISTING potion step drinks it (same freshness, one key per frame, judged on
  later frames, 3 without effect -> MP potions off) through the policy's mp_potion row (the potion row without a
  recovery episode). The level is the settings' mp_potion_pct (default 20 %); 0.1.6 key scope P2: the character's
  saved level (combat.json "mp_potion_pct", mp_level) replaces the map's when there is one. Nothing when no MP potion
  is mapped.
Every number marked PROVISIONAL is an assumption from ONE character's recordings, never a measurement of this one."""
import logging
import math
from dataclasses import dataclass

log = logging.getLogger("msbot.smart_patrol")

SKILL_ATTACK_LIVE_APPROVED = True    # 0.1.6 release (owner D-a 2026-12-13; test builds since 2026-12-12)
MP_POTION_LIVE_APPROVED = True       # 0.1.6 release (owner D-a 2026-12-13; test builds since 2026-12-12)

CAPABILITY_SKILL = "skill"          # the run authorization's name for the combat skill (M1; app_config.APP_C2_CAPABILITIES)
CAPABILITY_MP = "mp_potions"        # ... and for the Keyboard Mapping MP potion

# The MP check (module docstring; S3_DIAGNOSTIC.md revision 2). Every value PROVISIONAL, from ONE lab character:
CHECK_USES = 10             # PROVISIONAL: counted uses before "no MP use seen" can be judged. Owner 2026-12-12: the old
                            # 6-use window was too short (S3 run 2: a real use hidden by two regeneration steps)
SETTLE_S = 1.5              # PROVISIONAL: the judging reading is captured at least this long after the CHECK_USES-th use;
                            # the MP bar showed a use up to 1.1 s late [M, S3 run 2 and the lab recordings]
FALL_PCT = 0.5              # PROVISIONAL: any one-step fall of the MP bar below the reference = MP use seen; one bar step
                            # ~0.93 % [M]; one throw ~1.7 % on the lab character [M, character-dependent: 16 MP of ~950]
RETRY_S = 60.0              # PROVISIONAL: after "no MP use seen" the basic attack for this long, then the skill again
                            # (owner: never disable the skill for the whole session on a short or inconclusive reading)
UNREAD_S = 5.0              # PROVISIONAL: an open window with no fresh MP reading for this long is discarded (not judged);
                            # lab regeneration ~+1.9 % per 10 s [M] would move the reference by ~1 % over it
MP_MIN_PCT = 15.0           # PROVISIONAL (revision 1, 3.6): below this MP the basic attack ...
MP_RESUME_PCT = 25.0        # PROVISIONAL: ... until MP is back at this (hysteresis)
MIN_RANGE_PX = 1            # m3: a data range below this is no usable range (the skill is off)
MIN_CYCLE_MARGIN_S = 0.1    # m3: the skill's cycle must exceed the basic attack's burst by at least this
CLOSE_FIELD = "close_strike_px"   # the combat profile's optional field: an owner-reported mechanic (2026-12-12), its
                                  # distance UNMEASURED - a placeholder, never a verified game mechanic (screen px)
CONTACT_S = 1.0             # PROVISIONAL (owner 2026-12-12): a close_px skill's use is not counted when the use tick's HP
                            # is below the highest fresh HP reading of the previous CONTACT_S (being hit = touching)
REST_TEXT = ("{name}: no MP use seen in its last {n} uses - basic attack for {s:.0f} s, then {name} again. Check its key "
             "in the game, MP and any item it uses.")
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
    close_px: float = None    # the profile's close_strike_px (screen px; owner-reported, UNMEASURED placeholder): a use
    #                           this close may use no MP; None: the skill has none (every use counts)

    def to_json(self):
        return dict(key=self.key, item=self.item, name=self.name, range_px=self.range_px, range=self.range_text,
                    interval_s=self.interval_s, passive_level=self.passive_level, close_px=self.close_px)


def _status(data_root):
    from .. import character_keys as CK
    from .. import combat_config as CC
    from .. import combat_profile as CP
    prof = CP.profile()
    return prof, CC.status(data_root, prof, CK.catalog(), CK.layout().codes)


def close_px(entry, name="the skill"):
    """the entry's optional close_strike_px (screen px, a labelled number checked by the profile's own number rule:
    combat_profile.soft_value), or None - none in the entry, or a bad value (logged; never blocks the skill)."""
    from .. import combat_profile as CP
    v, why = CP.soft_value(entry, CLOSE_FIELD)
    if why is not None:
        log.warning("combat skill %s: its close-strike distance is not used (%s)", name, why)
    return None if v is None else float(v.value)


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
                         cfg.passive_level, close_px(prof.entry(look.item), look.name)), None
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


def mp_level(data_root):
    """0.1.6 key scope P2: the character's saved MP potion level (combat.json "mp_potion_pct", combat_config.read), or
    None - none saved, or a file that cannot be read or used: the run then uses the map's saved level, exactly as before
    (assembly.combat_extras). Read only after mp_switched_on. Never raises."""
    from .. import combat_config as CC
    try:
        cfg, note = CC.read(data_root)
        return cfg.mp_potion_pct if note is None else None
    except Exception:
        log.exception("MP potion level: could not be read")
        return None


class _Window:
    """one open MP check window (SkillAttack): the counted use times, the close uses, the reference (the highest fresh
    MP reading since it opened), the lowest reading, the first reading and when the last fresh reading came."""
    __slots__ = ("uses", "close", "ref", "low", "first", "read_t")

    def __init__(self, mp, now):
        self.uses, self.close, self.ref, self.low, self.first, self.read_t = [], 0, mp, mp, mp, now


class SkillAttack:
    """M6.2's choice between the skill and the basic attack, the MP check and the MP hysteresis (module docstring).
    Pure bookkeeping: it never sends a key; the session presses through the unchanged gate. band_px: the attack's height
    band (FarmConfig.attack_dy_px), for the close strike's "on the player's level"."""

    def __init__(self, spec, basic_range, basic_interval, stale_s, band_px=None):
        self.spec, self.basic_range, self.basic_interval, self.stale_s = spec, basic_range, basic_interval, stale_s
        self.band_px = band_px
        self.low = False              # MP hysteresis: below MP_MIN_PCT, not yet back at MP_RESUME_PCT
        self.win = None               # the open MP check window (_Window), or None
        self.rest_until = None        # after "no MP use seen": the basic attack until then (None: not resting)
        self.rest_why = None
        self.last_iv = None           # the cycle of the key the last burst pressed (None: no burst yet)
        self.use = False; self.why = "no decision yet"
        self.events = []              # this tick's MP check events, for the row note (note() takes them)
        self.casts_sent = self.basic_sent = 0
        self.seen = self.not_seen = self.discarded = self.close_uses = 0
        self.hps = []                 # close_px skills only: (time, fresh HP %) of the last CONTACT_S (being hit)

    # ------------------------------------------------------------------ per tick
    def _mp(self, obs, now):
        v = getattr(obs, "mp", None)
        return v.percent if v is not None and now - obs.t <= self.stale_s else None

    def choose(self, obs, now):
        """True: this tick's attack is the skill (its range and key); False: the basic attack. self.why says why."""
        mp = self._mp(obs, now)
        self._check(obs, mp, now)
        if self.spec.close_px is not None:             # the HP history the contact rule reads (existing readings only)
            hp = getattr(obs, "hp", None)
            self.hps = [x for x in self.hps if now - x[0] <= CONTACT_S]
            if hp is not None and now - obs.t <= self.stale_s and (not self.hps or self.hps[-1][0] < now):
                self.hps.append((now, hp.percent))
        if mp is not None:
            if self.low and mp >= MP_RESUME_PCT:
                self.low = False
            elif not self.low and mp < MP_MIN_PCT:
                self.low = True
        if self.rest_until is not None and now >= self.rest_until:
            self.rest_until = self.rest_why = None
            self.events.append(f"rest over: {self.spec.name} again")
        if self.rest_until is not None:
            self.use, self.why = False, f"basic attack: resting {self.rest_until - now:.0f} s: {self.rest_why}"
        elif mp is None:
            self.use, self.why = False, "basic attack: MP not read on a fresh frame"
        elif self.low:
            self.use, self.why = False, (f"{SAVING_TEXT} (MP {mp:.0f} %; {self.spec.name} again from "
                                         f"{MP_RESUME_PCT:.0f} %)")
        else:
            self.use, self.why = True, f"{self.spec.name} (key {self.spec.key}, {self.spec.range_text})"
        return self.use

    def range_px(self):
        return self.spec.range_px if self.use else self.basic_range

    def key(self):
        """(key, interval_s) for the gate: this tick's key; the least time since the last burst = the LAST burst's
        cycle (None before the first burst: the gate's own interval then never applies)."""
        return (self.spec.key if self.use else None), self.last_iv

    def sent(self, obs, now, decision=None, seen=None):
        """a burst went out on this tick (the gate's count rose). decision: the farm-loop Decision it was sent for;
        seen: the planner's observation of that decision (its monster list), or None - the close strike's evidence."""
        if not self.use:
            self.basic_sent += 1; self.last_iv = self.basic_interval
            return
        self.casts_sent += 1; self.last_iv = self.spec.interval_s
        mp = self._mp(obs, now)
        if mp is None:                             # choose() used the skill only on a fresh MP reading
            return
        if self.win is None:
            self.win = _Window(mp, now)            # the reference: this use's reading (taken before the press)
        self.events.append(f"use at MP {mp:.1f} %")
        why = self._uncounted(obs, now, decision, seen) if self.spec.close_px is not None else None
        if why is not None:                        # may be the close strike: no MP - never counted
            self.win.close += 1; self.close_uses += 1
            self.events.append(why)
        else:
            self.win.uses.append(now)

    def _uncounted(self, obs, now, decision, seen):
        """a close_px skill's use that may be the close strike (module docstring), its note; else None."""
        near = self._nearest(obs, decision, seen)
        if near is not None and near <= self.spec.close_px:
            return f"close ({near:.0f} px), not counted"
        now_hp = self.hps[-1][1] if self.hps and self.hps[-1][0] == now else None    # this tick's fresh HP
        before = [h for t, h in self.hps if t < now]
        if now_hp is not None and before and now_hp < max(before):
            return f"contact (HP {max(before):.1f} -> {now_hp:.1f} %), not counted"
        return None

    def _nearest(self, obs, decision, seen):
        """the nearest monster on the player's level in screen px, either side: the decided target's dx and the planner's
        own list of that decision (the R-B8 list when it was fresh, and the HP bars), within the attack band; None
        without monster information."""
        ds = []
        dx = getattr(decision, "dx", None)
        if isinstance(dx, (int, float)) and math.isfinite(dx):
            ds.append(abs(dx))
        p = getattr(obs, "player", None)
        if seen is not None and p is not None:
            ms = list(getattr(seen, "monsters", None) or ()) if getattr(seen, "monsters_fresh", None) is True else []
            ms += list(getattr(seen, "monster_bars", None) or ())
            band = self.band_px
            ds += [abs(m.x - p.x) for m in ms if band is None or abs(m.feet_y - p.feet_y) <= band]
        return min(ds) if ds else None

    def mp_potion(self, now):
        """an MP potion went out: the open window is not judged across its rise (discarded); the rising reference covers
        any later use."""
        if self.win is not None:
            self._discard("MP potion")

    # ------------------------------------------------------------------ the MP check
    def _discard(self, why):
        w, self.win = self.win, None
        self.discarded += 1
        self.events.append(f"window discarded: {why}")
        log.info("combat skill %s: MP check window discarded (%s) after %d uses (%d close)", self.spec.name, why,
                 len(w.uses), w.close)

    def _check(self, obs, mp, now):
        w = self.win
        if w is None:
            return
        if now - w.read_t > UNREAD_S:              # no fresh reading for UNREAD_S: unreliable MP, never judged
            self._discard("MP not readable - not judged")
            return
        if mp is None:
            return
        w.read_t = now
        if mp <= w.ref - FALL_PCT:                 # MP use seen (also after a close use: MP is evidence either way)
            self.win = None; self.seen += 1
            self.events.append(f"MP use seen ({w.ref:.1f} % -> {mp:.1f} %)")
            if self.seen == 1:
                log.info("combat skill %s: MP use seen (%.1f %% -> %.1f %% after %d uses, %d close)", self.spec.name,
                         w.ref, mp, len(w.uses), w.close)
            return
        w.ref, w.low = max(w.ref, mp), min(w.low, mp)
        if len(w.uses) >= CHECK_USES and obs.t >= w.uses[CHECK_USES - 1] + SETTLE_S:
            self.win = None; self.not_seen += 1
            n = len(w.uses)
            self.rest_until = now + RETRY_S
            self.rest_why = f"no MP use seen in {n} uses ({w.ref:.0f} % -> {mp:.0f} %)"
            log.warning("%s (MP %.1f %% at the first use, highest %.1f %%, now %.1f %%; %d close uses not counted)",
                        REST_TEXT.format(name=self.spec.name, n=n, s=RETRY_S), w.first, w.ref, mp, w.close)

    def note(self):
        """the session row's 'skill' field: the decision reason, this tick's MP check events and the open window."""
        parts, self.events = [self.why] + self.events, []
        w = self.win
        if w is not None:
            parts.append(f"MP check: {len(w.uses)} uses" + (f" (+{w.close} close)" if w.close else "")
                         + f", ref {w.ref:.0f} %, low {w.low:.0f} %")
        return " | ".join(parts)

    def summary(self):
        return dict(skill=self.spec.to_json(), casts=self.casts_sent, basic=self.basic_sent, windows_seen=self.seen,
                    verdicts_not_seen=self.not_seen, windows_discarded=self.discarded, close_uses=self.close_uses,
                    confirmed_windows=self.seen,        # (the C2 name of windows_seen, kept for existing readers)
                    resting=self.rest_why)
