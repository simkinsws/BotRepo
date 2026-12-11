"""After-the-fact checks of ONE recorded lab session folder (2026-12-03): what reached the keyboard, decision by
decision, against the safety rules of the combat path - and the platform coverage. Read-only; measurement only.

Input: the folder the lab session tool wrote: session.jsonl (one row per decision tick + the end row) and, with
--rb8-log, rb8_log.jsonl (one row per decision tick, written right after the session's row of the same tick: the
picture a decision could see, its age and frame id). The two files are joined tick by tick.

Rules checked (the same rules the end-to-end rehearsal checks live, tests/integration_rehearsal.py):
  K1  every attack burst has logged evidence that supports it (burst_evidence, aligned 2026-12-06 with the
      controller's S6 / S7 and the planner's cached-list rule; K1_ALIGNMENT_PROPOSAL.md):
        case A  a usable monster picture (status ok / partial): at most max_age_ms old, not dated in the future, and
                captured AFTER the previous burst and a newer frame than its picture (S7);
        case B  the list was not fresh, so the planner counted only an HP bar found in the CURRENT frame within attack
                reach: the logged reason, state, sent text and F0 funnel must all show it, on a usable picture that is
                not dated in the future and is the funnel's own frame. Missing or unreadable evidence is never case B;
                rows logged before F0 (no funnel) are judged by case A only;
  K2  no burst while not localized on a platform, or during a climb or jump; nothing sent after a stop (0.1.6 C3: a
      jump attack note's key-downs included). A jump attack's burst is judged as every burst (its row's sent text
      starts with the gate's 'attack burst ...: sent'; its decision row is the ATTACK on the platform);
  K3  every potion (a rise of the session's potion counters) on a platform with a bar reading.
Coverage (reported, not judged): platforms the session stood on, accepted level changes (verified / unverified).

Engagement (F0, 2026-12-03; measurement only, PRODUCT_EFFECTIVENESS_PROPOSAL.md revision 3), from the same log:
  time shares   fighting (APPROACH / ATTACK / the engagement hold), no target (SEARCH / 'no monster' / cached-list
                WAITs), legs (TRAVEL / CLIMB / JUMP / RECOVER and the leg-end WAITs), paused (PAUSED / LATCHED / none),
                other (every other WAIT: boundary / height / old-observation waits, abandoned / displaced rows);
                each tick weighs the time to the next tick (at most 1 s);
  legs          FINISHED legs = verified level changes + failed legs ('abandoned', a jump / drop that landed elsewhere,
                or a displacement straight out of a TRAVEL / CLIMB / JUMP row); legs still running at the end are not
                counted;
  displacements every 'displaced' event (falls and landings elsewhere);
  double taps   two key-downs of the same direction less than DOUBLE_TAP_S apart (watch: the character's double-tap
                skill): taps and turn taps that were sent, walk key-downs, and a walk+jump only when that walk key was not
                already held (the compound text does not say); compound holds (left+up) are not counted; 0.1.6 C3: the
                walk key-downs of a jump attack sequence (its note: '<walk> held' = pressed anew, the retreat's 'turn
                <walk> sent'; '<walk> kept held' is the approach's key, no key-down: jump_attack_downs), and
                'jump_attacks' = the jumps they sent, by kind (only when any);
  HP drops      contacts with damage: HP drops (grouped within 1 s) with no attack burst sent within ANSWER_S after;
                None (not measured) when the log has no HP reading (potions not configured);
  funnel        on the planner's own FARM decisions that logged one (F0; not movement-only): time with a recognised
                monster, with one accepted on the bot's own platform (E4 / I-criteria), with a fresh list, and with an
                accepted fresh target that the planner still set aside (its slope / boundary rules: a no-target decision);
                monster map positions use the bot's position at the tick (the picture may be up to ~0.8 s older);
  reachable idle (O-3, needs the map's Controller): no-target time while a recognised monster stands, by the geometry,
                on ANOTHER platform that today's executable transitions reach and can come back from.

Recovery (Step 1 of ARCHITECTURE_REVIEW_2026-12-03.md, 2026-12-03; measurement only, also on logs written before it):
  P1  silent pause: the controller paused with VALID sensing (a fresh frame, a marker, the registration confirmed or
      carried) and sent nothing for longer than SILENT_S - the state, not the sensing, was unexplained;
  P2  climbing without a cause: the controller first treated the character as climbing ('climbing ...') although no
      up or down key was held in the CAUSE_S before it (a rope reading taken for hanging, Monkey Swamp I session 2);
  episodes  every pause of at least EPISODE_MIN_S (paused, recovering, or an executor pause in between) and how it
      ended: 'recovered' (the next decision is normal activity), 'stopped' (the session stopped: the recovery bound, a
      watchdog or a safety stop - the reason says which) or 'unresolved' (still paused when the log ends); 'sensing'
      says whether any of it had valid sensing (else only no-key pauses on invalid sensing, which never probe).
  M2.3 (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/M2_RECOVERY_OWNER.md increment 3; ARCHITECTURE_DECISION_2026-12-04.md
  K4): a log whose rows carry 'episode' ([id, cycles] of the controller's ONE recovery episode, or None) gets the
  controller's episodes INSTEAD of the pause spans (older logs keep the spans): one row per episode id - t, t1, cycles
  (the most logged), rungs by tag (startup step / probe / step back / edge / located = a LOCATED ladder rung), sensing
  (valid with the character / located only / invalid) and exactly ONE outcome, by priority:
      exhausted      the functional-stop latch ('recovery exhausted') in the episode;
      displaced      a 'displaced' row in the episode or on the row that closes it;
      leg abandoned  an abandon in the episode or at its close: an 'abandoned' row, a rung that gave up the travel leg
                     ('leg abandoned' in its reason) or the occlusion reassessment that gave up a leg ('reacquired after
                     an occlusion recovery' in the located note);
      recovered      closed by a confirmed platform on a row with the character recognized;
      unresolved     open at a stop or at the end of the log, or closed on a LOCATED row (player_x None).
  M2.3c: an episode still open at a stop or at the end of the log is 'unresolved' ('exhausted' when that stop is the
  functional stop) - 'leg abandoned' / 'recovered' are then candidates only; 'end' names the stop (the log's end reason
  when no stop row). An episode closed on a LOCATED row is 'unresolved', end 'closed while located (not recognized)',
  and is listed in I5 (the production close there is the pre-existing M2.2 Minor 9, recorded as open). 'candidates'
  lists every outcome that matched (one episode can show two: a reassessment abandon, then its close).
  I5 (also in invariants): an id never reopens or goes back, never replaced by another on one tick without a close,
  every closed episode has an outcome, cycles <= probe_cycles, at most RUNGS_PER_CYCLE x (cycles + 1) + 1 rung starts
  (a cycle: A and B, each repeated once after an 'unknown' result, 'down'; plus the LOCATED A, B, C of an occlusion that
  replaced it - one count at the reassessment; plus the first rung), and the LOCATED closes above.

Invariants (ARCHITECTURE_DECISION_2026-12-04.md 6.4; measurement only; from logged fields only): invariants(rows) ->
  {'I1'..'I8': [(t, detail)], 'exceptions': {name: [t]}}. A key = a row's held keys, its action's tokens, or a potion
  (a rise of the logged hp_potions / mp_potions on that row). A rung RUNS from its start (a row tagged as above) over
  the next rows of the same episode that hold its key: the first row without it ends the rung.
  I1  no key on a row with invalid sensing (sensing_valid). Exception 'step back on registration not confirmed': a row
      whose localizer reason is 'registration not confirmed' (never a MISSING / no-marker / no-minimap reading or an
      executor row), in the step back's own episode while the step back's rung runs, with its key only - the walk at
      most step_s plus one tick after its start; the climb back ('climbing back') bounded by its own rung. Preserved
      base rule (113ecf1, unchanged): the step back ends only without a marker, an offset or a position.
  I2  while not recognized (a logged player_x of None): walk keys only (raw tokens: a tap or a potion is not a walk),
      plus 'down' on a LOCATED rung C row.
  I3  EVERY row with a vertical key (up / down / jump) outside a TRAVEL / CLIMB / JUMP row is judged. It is excused
      only as the key of a running rung whose start was excused (one finding per rung whose start was not; one per
      other row). Excused starts:
      'ladder down'      the M1 probe's 'down' ('probe N.3') or LOCATED rung C, 'down' only: in its cycle (the logged
                         [id, cycles]) the last rung start before it is a walk and the last walk start before that one
                         goes the OPPOSITE way (LOCATED rungs for rung C, M1 rungs otherwise); each walk's key was held
                         on one of its rows; every row of the first walk (to the next rung start) and every row from the
                         second walk's start to the 'down' has valid sensing (and the character recognized for M1
                         rungs; LOCATED rows: a marker); both walk starts and the 'down' at one map position (<
                         MOVED_PX + the log's 0.1 px rounding);
      'start-up descent attempt' (R-walk, 'down' only): the same evidence, and at most once per episode;
      'climb back'       the step back's climb on a known rope ('climbing back up / down').
      'jump attack'      0.1.6 C3: the jump (only) of a jump attack decision - action jump_attack (read as jump +
                         attack, the controller's reading), state ATTACK, no open episode, not a rung start; listed
                         only when one occurred.
      M2.3c: any 'down' rung start (the climb back included) is a violation where the row BEFORE it is upright (the
      'down' row's own stance is post-tick): its stance ['stand', None], or ['stand', p] with no vertical key on or
      after the FIRST row of the last run that confirmed p - confirm_frames consecutive PLATFORM p readings with no
      executor row, LOCATED ladder row or occlusion reassessment between (the log's start if no such row); a run
      begun before a vertical key proves nothing after it (the controller's _run_t).
      What the log cannot show: the walks' Response results (the log shows two walks with their key held at one
      position, not 'none' vs 'unknown'), the settle readings at full precision (the marker is rounded to 0.1 px),
      that a held key reached the game, the controller's stillness windows, its spot of the first walk's END (the check
      uses the start positions), and a confirmation made on another reading than the logged one (a climb passing
      another platform's height reads PLATFORM in the log, ROPE in the controller).
  I4  no accepted level change on a row whose episode, or the previous row's, is open; each records verified True /
      False.
  I5  as above.
  I6  P1 counted only on rows without an open episode (identical to P1 on logs without the field); inside an open
      episode, more than SILENT_S of valid-sensing time (tick-weighted as P1) with no rung start and no key.
  I7  from the first stop on (a stop row, 'stopped: ...', an 'error:' row, a LATCHED decision, or a decision row that
      carries the stop - its 'sent' is the session's end reason: the climb attempt limit, the potion / attack gate
      stops, the input-owner refusal): no key (a potion counts from the row after the stop row; 0.1.6 C3: a jump
      attack note's key-downs count, also when its burst was refused).
  I8  every run of unrecognized rows (player_x None) that reaches lost_s after its first row must end on that row
      with the 'character lost' stop (or an earlier stop): the limit plus one tick.

Start-up (M1, ARCHITECTURE_DECISION_2026-12-04.md sections 6.1 and 8 step 7; measurement only, also on older logs):
  L1 class  from the rows before the first key (a DRY log records the intended keys too: the rows before the first
            one): 'direct' - a platform was established with no key; 'needs movement' - valid sensing with a recognized
            character, but no platform before the first key; 'not startable' - never a valid-sensing row with the
            character (never recognized / never registered);
  L2        active_after_s: the session time of the first row with an established platform (None: never);
            level changes and vertical (up / down / jump) keys before it - a start-up descent rung on a rope (its
            reason says so) is listed apart: legitimate for a hanging start, never for a standing one. 'pass' = active
            within STARTUP_ACTIVE_S, no level change and no other vertical key before it. A log marks level changes
            only for ACCEPTED transitions, which need a platform: before activation a fall or descent shows as
            descent_px_before_activation (the largest drop of the map position below the first valid reading).

Session progress (M5, M5_PLAN.md; measurement only, also on older logs):
  stretches  between progress marks - the session's first row, an attack burst sent, a confirmed platform not stood on
             for NEW_W s (not the first platform: the first row stands for the start), the last row; reported: the
             longest, and every one longer than STALL_S. The controller's own clock counts the ATTACK decision and the
             first platform (a burst follows the decision within the tick; the first platform within the start-up);
  goals      progress goals (a 'progress goal: platform q' row starts one): started; reached (the first row on q is
             neither an unverified level change nor a displacement, as the controller's own goal clearing); ended
             without arrival (the route's goal changed first, or the first row on q was unverified / displaced); open
             at the session's end."""
import json
import math
import re
from collections import deque
from pathlib import Path

from .response import MOVED_PX
from .sightings import NEW_W, STALL_S

FUTURE_TOL_MS = 50.0
USABLE_STATUS = ("ok", "partial")            # monster_source.from_rb8: the R-B8 statuses that give a usable list
BAR_REASON = re.compile(r"HP bar in range \((\d+) <= (\d+) px\)\Z")     # planner.decide's ATTACK reason for a bar

DOUBLE_TAP_S = 0.2
ANSWER_S = 2.0
_KEYDOWN = re.compile(r"^(?:tap (left|right): sent|hold (left|right): holding \(key-down sent\)"
                      r"|turning (left|right) \(facing \w+\): sent)")   # compound holds (left+up) are not counted
GOAL_JUMP_MARGIN = 0.3    # minimap px (the F0 baseline's value; F1's sightings.GOAL_JUMP_MARGIN is the same number)
_WALK_JUMP = re.compile(r"^hold (left|right); jump: sent")             # counted only when that key was not held
_JUMP_ATTACK = re.compile(r"; jump attack (in_place|advance|retreat): ([^;]*)")   # 0.1.6 C3: jump_attack.Sequence's
_JA_STEPS = ((re.compile(r"(left|right) held"), 1), (re.compile(r"jump sent"), None),   # note, step by step: a key-
             (re.compile(r"turn (left|right) sent"), 1), (re.compile(r"attack sent(?: \(.*\))?"), None))   # down each
#                                    (none for '<walk> kept held': the approach's held key, nor for 'attack not sent')
SILENT_S = 6.0            # P1: valid-sensing pause time (tick-weighted, <= 1 s a tick) inside one stretch without any
                          # key. Measured on 92 recorded input sessions (2026-12-03): every session that did not freeze
                          # stayed <= 4.6 s (start-up calibration, a knock-back); every recorded freeze >= 7.4 s
CAUSE_S = 1.5             # P2: an up / down key held this long before the controller believes it is climbing
EPISODE_MIN_S = 2.0       # pause episodes shorter than this (a landing's 3-frame confirmation) are not counted
_INVALID = ("registration not confirmed", "no minimap", "no marker")   # localizer reasons: sensing, not state
_SENSING_PAUSES = ("emergency stop", "no observation", "capture ", "observation is stale", "game window is not in front",
                   "character not found", "no minimap position", "monsters ")   # the farm planner's own pauses
_ACTIVE = ("SEARCH", "WAIT", "APPROACH", "ATTACK", "TRAVEL", "CLIMB", "JUMP")
STARTUP_ACTIVE_S = 15.0   # L2: a platform established within this (ARCHITECTURE_DECISION_2026-12-04.md 6.1; PROVISIONAL)
_DESCENT = ("start-up: on rope", "start-up: descent attempt", "start-up descent attempt",   # the R-walk 'down' rung, the
            "start-up step down")      # former R-geo rung and start-up step continuation (logs before M1 completion)
OUTCOMES = ("exhausted", "displaced", "leg abandoned", "recovered", "unresolved")   # M2.3: priority order (K4)
_RUNG_TAGS = ("startup step", "probe", "step back", "edge")
_LOCATED_RUNG = re.compile(r"occlusion recovery: rung (?:[AB]: walk |C: neither)")   # a LOCATED rung's start
_PROBE_DOWN = re.compile(r"^probe \d+\.3: ")                                         # the M1 probe's 'down' start
_LEG = ("TRAVEL", "CLIMB", "JUMP")
_WALK, _VERTICAL = {"left", "right"}, {"up", "down", "jump"}
LOG_PX = 0.1                   # the log rounds the marker to 0.1 px
RUNGS_PER_CYCLE = 8            # I5: a cycle's M1 rungs (A, B, each repeated once, 'down') + an occlusion's A, B, C
_STOP_SENT = ("stopped", "error:", "climb attempt limit", "game input is owned by another controller")
_PROGRESS_GOAL = re.compile(r"progress goal: platform (\d+)")                # M5: a progress route
_HIDDEN_TICK = "located, not recognized - occlusion recovery"   # a LOCATED ladder tick (controller._hidden)


def jump_attack_downs(sent):
    """0.1.6 C3: (kind, the key-downs a jump attack sequence sent, in order) from a row's 'sent' text, or None when the
    row has no jump attack note. Keys: 'left' / 'right' (a walk key pressed anew, the retreat's turn in the air),
    'jump', 'attack'; a refusal sends nothing after its steps (jump_attack.Sequence.run's note)."""
    m = _JUMP_ATTACK.search(sent or "")
    if m is None:
        return None
    downs = []
    for part in m.group(2).split(", "):
        part = part.removesuffix(" - no burst")
        for rx, g in _JA_STEPS:
            s = rx.fullmatch(part)
            if s:
                downs.append(s.group(g) if g else part.split(" ")[0])
                break
    return m.group(1), downs


def burst_evidence(row, pic, prev, max_age_ms=800.0):
    """K1 for ONE sent attack burst: ("A" | "B", None) when the logged evidence supports it, else (None, why).
    row: its session.jsonl row; pic: the joined rb8_log.jsonl row (t, age_ms, status, frame) or None; prev: None for
    the first burst, else the previous sent burst's pic ({} when it had none). Capture time = pic t - age_ms / 1000,
    compared with the previous burst's pic t (the same clock).
      A  a usable picture: status ok / partial, -FUTURE_TOL_MS <= age <= max_age_ms, captured after the previous burst
         and a newer frame than its picture (S6 + S7, as the controller's monsters_fresh; a previous burst of unknown
         time or frame leaves S7 unverifiable). A row's own F0 funnel must not contradict it: its fid is the picture's
         frame (else the join is unverifiable) and fresh is not False (else only case B can hold).
      B  S6 / S7 failed, so the planner counted only an HP bar of the CURRENT frame within attack reach (planner.decide,
         cached-list rule). Required, all from the log: the picture usable by status and not dated in the future (else
         the planner pauses, or the clock is not trustworthy); state ATTACK; the reason 'HP bar in range (dx <= R px)'
         with dx <= R; the sent text 'on HP bar'; a recognised character; the F0 funnel with fresh exactly False, at
         least one bar, and fid equal to the picture's frame. The frame age (planner max_obs_age_s) is not logged; the
         planner guarantees it (tests/test_farm_planner pins it). Anything missing or unreadable: not case B."""
    if pic is None:
        return None, "no recorded monster picture"
    age, status, pt = pic.get("age_ms"), pic.get("status"), pic.get("t")
    if not (_num(age) and _num(pt)):
        return None, f"picture age {age} / time {pt} unreadable"
    if status not in USABLE_STATUS:
        return None, f"picture status {status}"
    if age < -FUTURE_TOL_MS:
        return None, f"picture dated {-age} ms in the future"
    f = row.get("funnel")
    if isinstance(f, dict) and not f.get("movement_only") and f.get("fid") != pic.get("frame"):
        return None, f"the row's funnel frame {f.get('fid')} is not the joined picture's {pic.get('frame')}"
    why = None
    if age > max_age_ms:
        why = f"picture {age} ms old"
    elif prev is not None:
        t0, f0, fr = prev.get("t"), prev.get("frame"), pic.get("frame")
        if not all(_num(v) for v in (t0, f0, fr)):
            why = f"S7 unverifiable (previous burst t {t0} frame {f0}, this frame {fr})"
        elif not pt - age / 1000.0 > t0:
            why = f"picture captured {pt - age / 1000.0:.3f} s, not after the previous burst {t0:.3f} s"
        elif not fr > f0:
            why = f"frame {fr} is not newer than the previous burst's {f0}"
    if why is None and isinstance(f, dict) and not f.get("movement_only") and f.get("fresh") is False:
        why = "the row's funnel shows the list was not fresh"
    if why is None:
        return "A", None
    return (("B", None) if (b := _bar_case(row, pic)) is None else (None, f"{why}; not a cached-list HP-bar burst: {b}"))


def _bar_case(row, pic):
    """case B's own evidence (burst_evidence); None when every item is present and consistent, else what is not."""
    if row.get("state") != "ATTACK":
        return f"state {row.get('state')}"
    m = BAR_REASON.match(str(row.get("reason") or ""))
    if m is None:
        return f"reason {row.get('reason')!r}"
    if int(m.group(1)) > int(m.group(2)):
        return f"bar {m.group(1)} px beyond the reach {m.group(2)} px"
    if " on HP bar:" not in str(row.get("sent") or ""):
        return "the burst does not name an HP bar"
    if row.get("player_x") is None:
        return "no recognised character"
    f = row.get("funnel")
    if not isinstance(f, dict) or f.get("movement_only"):
        return "no funnel (logged before F0)" if f is None else "funnel unreadable"
    if f.get("fresh") is not False:
        return f"funnel fresh {f.get('fresh')!r}"
    bars = f.get("bars")
    if not (_num(bars) and isinstance(bars, int) and bars >= 1):
        return f"funnel bars {bars!r}"
    if f.get("fid") is None or f.get("fid") != pic.get("frame"):
        return f"funnel frame {f.get('fid')} is not the picture's {pic.get('frame')}"
    return None


def _num(v):
    """a finite logged number (not a bool, NaN or infinity); anything else is unreadable evidence."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _rows(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def activity(r):
    """one log row's activity class for the time shares."""
    st, why = r.get("state"), str(r.get("reason") or "")
    if st in ("APPROACH", "ATTACK") or why.startswith("holding: engaged"):
        return "fighting"
    if st == "SEARCH" or why.startswith(("no monster", "monster list is cached")):
        return "no_target"
    if st in ("TRAVEL", "CLIMB", "JUMP", "RECOVER") or why.startswith(("jump done", "drop done", "climb done")):
        return "legs"
    if st in (None, "PAUSED", "LATCHED"):
        return "paused"
    return "other"


def goal_reach(ctl):
    """{platform: set of OTHER platforms} that today's executable transitions reach from it (rope legs, the T1 escape,
    T1 jump edges from rope-less platforms within GOAL_JUMP_MARGIN, kept T2 drops) AND that lead back to it with today's
    fallback (rope legs, the T1 escape, kept T2 drops). Geometry and the controller's own edge sets only; used to
    measure reachable idle (O-3).
    FROZEN with the F0 baseline (B0, accepted 2026-12-03): this is the definition B0 was measured with, kept on its own
    so that every later session is measured the same way - deliberately NOT the F1 goal graph (sightings.edges), which
    leaves out T1 escape edges above the goal-jump margin (F1 review, 2026-12-03: sharing it moved HHG II's baseline
    from 71.7 % to 0 % without any behaviour change). For the same reason it ignores N1 (jumps from rope platforms and
    the drops they keep: `drop_edges_base`)."""
    from . import jumps as JM
    P = list(ctl.world.spans)
    rope = {p: [q for q, _, _ in ctl.nav._edges(p)] for p in P}
    back = {p: list(rope[p]) for p in P}
    for p in P:
        if p not in ctl.rope_platforms:
            e = JM.escape(p, ctl.jump_edges, ctl.rope_platforms)
            if e is not None:
                back[p].append(e.to)
    fwd = {p: list(back[p]) for p in P}
    usable = ctl.jump_px - JM.MARGIN - GOAL_JUMP_MARGIN
    for p, es in ctl.jump_edges.items():
        if p not in ctl.rope_platforms:
            fwd[p].extend(e.to for e in es if e.rise <= usable)
    for p, es in ctl.drop_edges_base.items():                    # the drop set without N1 (frozen with B0)
        back[p].extend(e.to for e in es); fwd[p].extend(e.to for e in es)

    def reach(g, s):
        seen, q = {s}, deque([s])
        while q:
            u = q.popleft()
            for v in g.get(u, ()):
                if v not in seen:
                    seen.add(v); q.append(v)
        return seen
    rb = {p: reach(back, p) for p in P}
    return {p: {q for q in reach(fwd, p) if q != p and p in rb[q]} for p in P}


def place(world, gx, gy, tol):
    """the ONE platform whose surface at gx lies within tol of gy (geometry px), else None (none or ambiguous)."""
    from . import sightings as SG
    return SG.place(world, gx, gy, tol)


def engagement(rows, ctl=None):
    """F0 engagement measures of one session's tick rows (see the module text). ctl: the map's Controller (for the
    reachable-idle measure); None leaves it out."""
    ticks = [r for r in rows if "t" in r]
    n = len(ticks)
    dt = [min(max(ticks[i + 1]["t"] - ticks[i]["t"], 0.0), 1.0) for i in range(n - 1)] + ([0.1] if n else [])
    total = sum(dt) or 1.0
    share = {}
    for r, d in zip(ticks, dt):
        k = activity(r)
        share[k] = share.get(k, 0.0) + d
    out = dict(seconds=round(sum(dt), 1),
               time_share={k: round(v / total, 4) for k, v in sorted(share.items())},
               time_s={k: round(v, 1) for k, v in sorted(share.items())})
    verified = sum(1 for r in ticks if r.get("level_change") and r.get("verified") is not False)
    legs_st = ("TRAVEL", "CLIMB", "JUMP")
    failed = sum(1 for i, r in enumerate(ticks) if r.get("recovered") == "abandoned" or
                 (r.get("recovered") == "displaced" and ("leg: landed on platform" in str(r.get("reason") or "")
                                                        or (i > 0 and ticks[i - 1].get("state") in legs_st))))
    out["legs"] = dict(verified=verified, failed=failed, finished=verified + failed,
                       verified_share=None if verified + failed == 0 else round(verified / (verified + failed), 3))
    out["displacements"] = sum(1 for r in ticks if r.get("recovered") == "displaced")
    downs, held, jumps = [], [], {}
    for r in ticks:
        sent = str(r.get("sent") or "")
        m = _KEYDOWN.match(sent)
        if m:
            downs.append((r["t"], next(g for g in m.groups() if g)))
        else:
            w = _WALK_JUMP.match(sent)
            if w and w.group(1) not in held:                       # a walk+jump that pressed the walk key now
                downs.append((r["t"], w.group(1)))
        ja = jump_attack_downs(sent)                               # 0.1.6 C3: the sequence's own walk key-downs
        if ja is not None:
            downs += [(r["t"], k) for k in ja[1] if k in ("left", "right")]
            if "jump" in ja[1]:
                jumps[ja[0]] = jumps.get(ja[0], 0) + 1
        held = r.get("held") or []
    out["double_taps"] = sum(1 for a, b in zip(downs, downs[1:]) if a[1] == b[1] and b[0] - a[0] < DOUBLE_TAP_S)
    if jumps:                                                      # 0.1.6 C3: jumps sent by jump attacks, by kind
        out["jump_attacks"] = dict(sorted(jumps.items()))          # (only when any: older logs read the same)
    bursts = [r["t"] for r in ticks if str(r.get("sent") or "").startswith("attack burst") and ": sent" in str(r.get("sent"))]
    out["bursts"] = len(bursts)
    drops, prev, last = [], None, -1e9
    for r in ticks:
        hp = r.get("hp")
        if hp is not None and prev is not None and hp < prev - 0.5:
            if r["t"] - last > 1.0:
                drops.append(r["t"])
            last = r["t"]
        if hp is not None:
            prev = hp
    has_hp = any(r.get("hp") is not None for r in ticks)
    out["hp_drops"] = len(drops) if has_hp else None
    out["hp_drops_unanswered"] = (sum(1 for t in drops if not any(t <= b <= t + ANSWER_S for b in bursts))
                                  if has_hp else None)
    fun = [(r, d) for r, d in zip(ticks, dt) if r.get("funnel") and not r["funnel"].get("movement_only")]
    if fun:
        ft = sum(d for _, d in fun) or 1.0
        out["funnel"] = dict(
            seconds=round(sum(d for _, d in fun), 1),
            recognised_share=round(sum(d for r, d in fun if (r["funnel"].get("rec") or 0) > 0) / ft, 4),
            own_platform_share=round(sum(d for r, d in fun if (r["funnel"].get("own") or 0) > 0) / ft, 4),
            fresh_share=round(sum(d for r, d in fun if r["funnel"].get("fresh")) / ft, 4),
            planner_set_aside_s=round(sum(d for r, d in fun if (r["funnel"].get("own") or 0) > 0 and r["funnel"].get("fresh")
                                          and activity(r) == "no_target"), 1),
            set_aside=dict(ends=sum(r["funnel"].get("ends") or 0 for r, _ in fun),
                           level=sum(r["funnel"].get("level") or 0 for r, _ in fun)))
        if ctl is not None:
            reach = goal_reach(ctl)
            tol = ctl.cfg.level_tol_px / ctl.farm_cfg.screen_px_per_minimap_px
            idle = 0.0
            for r, d in fun:
                p = r.get("platform")
                if activity(r) != "no_target" or p not in reach:
                    continue
                if any(place(ctl.world, x, y, tol) in reach[p] for x, y, _ in r["funnel"].get("mons") or ()):
                    idle += d
            out["reachable_idle_share"] = round(idle / total, 4)
            out["reachable_idle_s"] = round(idle, 1)
    else:
        out["funnel"] = None
    return out


def sensing_valid(r):
    """a controller row decided on a fresh frame with a marker and a confirmed (or carried) registration: a pause on it
    is about the STATE. Executor pauses (stale frame, character missing, HP unreadable) have no controller state."""
    loc = r.get("loc")
    if r.get("state") is None or not loc or loc[0] == "MISSING" or str(r.get("reason") or "").startswith(_SENSING_PAUSES):
        return False
    return not str((loc[5] if len(loc) > 5 else "") or "").startswith(_INVALID)


def _exec_pause(r):
    """an executor-level pause row (stale frame, character missing, HP unreadable): no controller decision on this
    tick, keys released, the session goes on. Any other row without a state is a stop."""
    return r.get("state") is None and str(r.get("sent") or "").endswith("paused, keys released")


NORMAL_ENDS = ("session time limit", "stop request", "session ended", "climb attempt limit")   # = tools/lab_batch


def _silent(ticks, episodes=False):
    """P1 stretches (see the module text); episodes=True (I6): a row with an open recovery episode breaks a stretch."""
    silent, cur = [], None
    for i, r in enumerate(ticks + [None]):
        if r is not None and ((r.get("state") == "PAUSED" and not r.get("action")) or _exec_pause(r)) and not (
                episodes and r.get("episode")):
            cur = cur or [r["t"], 0.0]
            if r.get("state") == "PAUSED" and sensing_valid(r) and i + 1 < len(ticks):
                cur[1] += min(ticks[i + 1]["t"] - r["t"], 1.0)        # an invalid-sensing frame does not break it
            continue
        if cur is not None and cur[1] > SILENT_S:
            silent.append(dict(t=cur[0], seconds=round(cur[1], 1)))
        cur = None
    return silent


def progress(rows, stall_s=STALL_S, new_w=NEW_W):
    """M5 session progress of one session's rows (see the module text)."""
    ticks = [r for r in rows if "t" in r and r.get("state") is not None]
    if not ticks:
        return dict(longest=None, over=0, stretches=[], goals=dict(started=0, reached=0, ended=0, open=0))
    last_on, marks = {}, [ticks[0]["t"]]
    started = reached = ended = 0
    cur = None
    for r in ticks:
        p, sent = r.get("platform"), str(r.get("sent") or "")
        if (sent.startswith("attack burst") and ": sent" in sent) or (
                p is not None and last_on and r["t"] - last_on.get(p, -1e9) > new_w):
            marks.append(r["t"])
        if p is not None:
            last_on[p] = r["t"]
        m = _PROGRESS_GOAL.search(str(r.get("reason") or ""))
        if cur is None and m:
            cur = int(m.group(1)); started += 1
        if cur is not None:
            if p == cur:
                if r.get("recovered") is None and r.get("verified") is not False:
                    reached += 1
                else:
                    ended += 1                                     # an unverified or displaced arrival is no success
                cur = None
            elif r.get("goal") != cur:
                ended += 1; cur = None
    marks.append(ticks[-1]["t"])
    gaps = [(b - a, a) for a, b in zip(marks, marks[1:])]
    return dict(longest=round(max(g for g, _ in gaps), 1), over=sum(1 for g, _ in gaps if g > stall_s),
                stretches=[dict(t=round(a, 1), seconds=round(g, 1)) for g, a in gaps if g > stall_s],
                goals=dict(started=started, reached=reached, ended=ended, open=int(cur is not None)))


def recovery(rows, probe_cycles=3):
    """P1, P2 and the recovery episodes of one session log (see the module text): the controller's episodes when the
    rows log them (M2.3), else the pause spans."""
    ticks = [r for r in rows if "t" in r]
    end = next((r.get("end") for r in rows if "end" in r), None)
    silent = _silent(ticks)
    uncaused, prev = [], None
    for i, r in enumerate(ticks):
        st = r.get("state")
        if st == "CLIMB" and str(r.get("reason") or "").startswith("climbing ") and prev != "climbing":
            win = [q for q in ticks[max(0, i - 60):i] if r["t"] - CAUSE_S <= q["t"] < r["t"]]
            if not any({"up", "down"} & set(q.get("held") or ()) for q in win):
                uncaused.append(dict(t=r["t"], reason=r.get("reason")))
        prev = "climbing" if st == "CLIMB" and str(r.get("reason") or "").startswith("climbing ") else st
    if any("episode" in r for r in ticks):
        episodes, i5 = _episodes(ticks, end, probe_cycles)
        return dict(silent_pauses=silent, climbing_without_cause=uncaused, episodes=episodes, source="episode", i5=i5,
                    outcomes={k: sum(1 for e in episodes if e["outcome"] == k) for k in OUTCOMES})
    episodes, cur = [], None
    for r in ticks + [None]:
        if r is not None and (r.get("state") in ("PAUSED", "RECOVER") or _exec_pause(r)):
            if cur is None:
                cur = dict(t=r["t"], t1=r["t"], valid=False, probes=0, handlers={})
            cur["t1"] = r["t"]
            cur["valid"] = cur["valid"] or (r.get("state") == "PAUSED" and sensing_valid(r))
            h = r.get("recovered")
            if h:
                cur["handlers"][h] = cur["handlers"].get(h, 0) + 1
            continue
        if cur is not None:
            if r is not None and r.get("state") in _ACTIVE:
                out, why = "recovered", None
            else:                                              # a stop / latch row, or the log ended in the pause
                why = end if r is None else (r.get("sent") if r.get("state") is None else r.get("reason"))
                out = "unresolved" if why is None or str(why).startswith(NORMAL_ENDS) else "stopped"
            if r is not None:
                cur["t1"] = r["t"]
            if cur["t1"] - cur["t"] >= EPISODE_MIN_S:
                episodes.append(dict(t=cur["t"], seconds=round(cur["t1"] - cur["t"], 1), outcome=out,
                                     sensing="valid" if cur["valid"] else "invalid", handlers=cur["handlers"],
                                     end=why))
            cur = None
    n = {k: sum(1 for e in episodes if e["outcome"] == k) for k in ("recovered", "stopped", "unresolved")}
    return dict(silent_pauses=silent, climbing_without_cause=uncaused, episodes=episodes, outcomes=n, source="spans")


def _stop_row(r, end=None):
    """a row that stops the session: the executor's stop (a row without a decision that is not a pause, or a decision
    row that carries it - its 'sent' is the session's end reason: the climb attempt limit, the potion / attack gate
    stops, the input-owner refusal), 'stopped: ...', 'error:' or a controller latch."""
    sent = str(r.get("sent") or "")
    return (r.get("state") == "LATCHED" or sent.startswith(_STOP_SENT)
            or (r.get("state") is None and not _exec_pause(r)) or (end is not None and sent == str(end)))


def _stop_why(r):
    """the stop a stop row names: a latch's reason, else what the executor wrote."""
    return str(r.get("reason") or "") if r.get("state") == "LATCHED" else r.get("sent")


def _tag(r):
    """the rung a row STARTS: startup step / probe / step back / edge, 'located' (a LOCATED ladder rung) or None."""
    h = r.get("recovered")
    if h in _RUNG_TAGS:
        return h
    return "located" if r.get("state") == "LOCATED" and _LOCATED_RUNG.search(str(r.get("reason") or "")) else None


def _episodes(ticks, end, probe_cycles):
    """the one-outcome table of the controller's episodes and the I5 violations (see the module text)."""
    eps, order, i5, prev = {}, [], [], None
    for r in ticks:
        e = r.get("episode")
        cur = e[0] if e else None
        if prev is not None and cur != prev:
            eps[prev]["close"] = r                                    # this row no longer shows it: it closed here
            if cur is not None:
                i5.append((r["t"], f"episode {prev} replaced by {cur} on one tick without a close"))
        if cur is not None and cur != prev:
            if cur in eps or (order and cur < max(order)):
                i5.append((r["t"], f"episode {cur} reopened or out of order"))
            if cur not in eps:
                eps[cur] = dict(rows=[], close=None); order.append(cur)
        if cur is not None:
            eps[cur]["rows"].append(r)
        prev = cur
    stop = next((r for r in ticks if _stop_row(r, end)), None)
    out = []
    for n in order:
        rows, close = eps[n]["rows"], eps[n]["close"]
        seen = rows + ([close] if close is not None else [])
        why = lambda q: str(q.get("reason") or "")                      # noqa: E731
        hidden = close is not None and "player_x" in close and close["player_x"] is None   # closed on a LOCATED row
        st = (stop if stop is not None and stop["t"] >= rows[0]["t"] and (close is None or stop["t"] < close["t"])
              else None)                                                # the stop came while it was open
        cand = []
        if any(q.get("state") == "LATCHED" and why(q).startswith("recovery exhausted") for q in seen):
            cand.append("exhausted")
        if any(q.get("recovered") == "displaced" for q in seen):
            cand.append("displaced")
        if any(q.get("recovered") == "abandoned" or "leg abandoned" in why(q)
               or str(q.get("located") or "").startswith("reacquired after an occlusion recovery") for q in seen):
            cand.append("leg abandoned")
        if (close is not None and close.get("state") not in (None, "LATCHED") and close.get("platform") is not None
                and not hidden):
            cand.append("recovered")
        if close is None or st is not None or hidden:
            cand.append("unresolved")
        if close is None or st is not None:                             # open at a stop or the log's end (M2.3c)
            outcome, stop_why = ("exhausted" if "exhausted" in cand else "unresolved"), (end if st is None
                                                                                      else _stop_why(st))
        elif hidden:                                                    # (pre-existing M2.2 Minor 9, open)
            outcome, stop_why = "unresolved", "closed while located (not recognized)"
            i5.append((close["t"], f"episode {n} closed on a LOCATED row (not recognized): reported unresolved"))
        else:
            outcome, stop_why = next((o for o in OUTCOMES if o in cand), None), None
            if outcome is None:
                i5.append((close["t"], f"episode {n} closed without an outcome"))
        cyc = max(q["episode"][1] for q in rows)
        if cyc > probe_cycles:
            i5.append((rows[-1]["t"], f"episode {n}: {cyc} cycles > {probe_cycles}"))
        rungs = {}
        for q in rows:
            if _tag(q):
                rungs[_tag(q)] = rungs.get(_tag(q), 0) + 1
        cap = RUNGS_PER_CYCLE * (cyc + 1) + 1
        if sum(rungs.values()) > cap:
            i5.append((rows[-1]["t"], f"episode {n}: {sum(rungs.values())} rung starts > {cap} ({cyc} cycles)"))
        sens = ("valid" if any(sensing_valid(q) and q.get("player_x") is not None for q in rows) else
                "located" if any(sensing_valid(q) for q in rows) else "invalid")
        t1 = (close or rows[-1])["t"]
        out.append(dict(id=n, t=rows[0]["t"], t1=t1, seconds=round(t1 - rows[0]["t"], 3), cycles=cyc, rungs=rungs,
                        sensing=sens, outcome=outcome, candidates=cand, end=stop_why))
    return out, i5


def _jump_attack_row(r):
    """0.1.6 C3, the I3 exception 'jump attack': a jump attack decision (action jump_attack, state ATTACK: the
    controller decides one only in patrol on a verified platform, policy row 'jump_attack') outside any recovery
    episode."""
    return r.get("action") == "jump_attack" and r.get("state") == "ATTACK" and not r.get("episode")


def _keys(r):
    """the keys a row held or pressed (its action may be a compound such as 'left+up+jump')."""
    return set(r.get("held") or ()) | set(str(r.get("action") or "").split("+")) - {""}


def _act(r):
    """the decision's action read as the controller reads it (tap_left = left, jump_up = jump + up; 0.1.6 C3:
    jump_attack = jump + attack, its DECIDED keys: I1 / I2 read them, the safe side; the I3 'jump attack' exception and
    the cause marker count its jump only when the row's note shows it was SENT - review N2, as the controller's Step 2
    cause since F7, jump_attack.JumpAttacks.sent)."""
    return set(str(r.get("action") or "").replace("tap_", "").replace("jump_up", "jump+up").replace(
        "jump_attack", "jump+attack").split("+")) - {""}


def _toks(r):
    """_keys with the controller's own token reading."""
    return set(r.get("held") or ()) | _act(r)


def _pos(r):
    m, o = r.get("marker"), r.get("offset")
    return None if not m or not o else (m[0] - o[0], m[1] - o[1])


def _near(a, b):
    return a is not None and b is not None and all(abs(a[i] - b[i]) < MOVED_PX + LOG_PX for i in (0, 1))


def _ladder_evidence(ticks, rungs, k, located):
    """what the 'ladder down' evidence of rung k (a 'down' start) lacks (see the module text), or None."""
    d = rungs[k]
    prior = [j for j in range(k) if rungs[j]["grp"] == d["grp"] and (rungs[j]["tag"] == "located") == located]

    def walk(j):
        return next(iter(rungs[j]["keys"])) if len(rungs[j]["keys"]) == 1 and rungs[j]["keys"] <= _WALK else None
    if not prior or walk(prior[-1]) is None:
        return "its cycle's last rung start before it is not a walk"
    j2 = prior[-1]
    j1 = next((j for j in reversed(prior[:-1]) if walk(j) not in (None, walk(j2))), None)
    if j1 is None:
        return "no walk the opposite way before its cycle's last walk"
    if not (rungs[j1]["held"] and rungs[j2]["held"]):
        return "a walk's key was never held"
    span = ticks[rungs[j1]["i"]:rungs[j1 + 1]["i"]] + ticks[rungs[j2]["i"]:d["i"] + 1]
    bad = next((q for q in span if not sensing_valid(q) or (q.get("marker") is None if located
                                                            else q.get("player_x", 0) is None)), None)
    if bad is not None:
        return f"a row without valid evidence at {bad['t']} between its first walk and the 'down'"
    a, b, c = _pos(ticks[rungs[j1]["i"]]), _pos(ticks[rungs[j2]["i"]]), _pos(ticks[d["i"]])
    return None if _near(a, b) and _near(b, c) else "the walks and the 'down' not at one map position"


def _silent_open(ticks):
    """I6 inside an open episode: valid-sensing time (tick-weighted, <= 1 s a tick) with no rung start and no key."""
    out, cur = [], None
    for i, r in enumerate(ticks + [None]):
        eid = (r.get("episode") or [None])[0] if r is not None else None
        busy = r is not None and (_tag(r) or _toks(r))
        if cur is not None and (eid != cur[0] or busy):
            if cur[2] > SILENT_S:
                out.append((cur[1], f"open episode {cur[0]}: {round(cur[2], 1)} s on valid sensing without a rung or "
                                    f"a key"))
            cur = None
        if eid is None or busy:
            continue
        cur = cur or [eid, r["t"], 0.0]
        if sensing_valid(r) and i + 1 < len(ticks):
            cur[2] += min(ticks[i + 1]["t"] - r["t"], 1.0)
    return out


def invariants(rows, probe_cycles=3, lost_s=3.0, step_s=1.0, confirm_frames=3):
    """I1-I8 of one session log (see the module text): {'I1'..'I8': [(t, detail)], 'exceptions': {name: [t]}}.
    Measurement only, from logged fields only. step_s / confirm_frames: the controller's (SmartPatrolConfig)."""
    ticks = [r for r in rows if "t" in r]
    end = next((r.get("end") for r in rows if "end" in r), None)
    v = {f"I{k}": [] for k in range(1, 9)}
    ex = {"step back on registration not confirmed": [], "ladder down": [], "start-up descent attempt": [],
          "climb back": []}
    rungs, rung, stretch, run, sure, cause, run0 = [], None, 0, (None, 0), {}, -1, None
    stopped, lost0, prev_ep, lost_done, pot0 = False, None, None, False, None
    for i, r in enumerate(ticks):
        t, st, why, ep = r["t"], r.get("state"), str(r.get("reason") or ""), r.get("episode")
        eid = ep[0] if ep else None
        keys, raw, sent = _toks(r), _keys(r), str(r.get("sent") or "")
        pot = (r.get("hp_potions") or 0) + (r.get("mp_potions") or 0) if "hp_potions" in r else None
        drank = pot is not None and pot0 is not None and pot > pot0
        pot0 = pot if pot is not None else pot0
        if drank:
            keys, raw = keys | {"potion"}, raw | {"potion"}
        if st in _ACTIVE:
            stretch += 1
        tag = _tag(r)
        if tag:                                                         # a rung starts here
            k = _act(r)
            rung = dict(i=i, tag=tag, keys=k, ep=eid, why=why, held=bool(k & set(r.get("held") or ())),
                        epk=eid if "episode" in r else ("stretch", stretch))
            rung["grp"] = (rung["epk"], ep[1] if ep else None)
            rungs.append(rung)
        elif rung is not None:                                          # it runs while its episode's rows hold its key
            if eid == rung["ep"] and rung["keys"] and rung["keys"] <= keys:
                rung["held"] = rung["held"] or bool(rung["keys"] & set(r.get("held") or ()))
            else:
                rung = None
        if keys and not sensing_valid(r):                                                   # I1
            loc = r.get("loc") or []
            rnc = (st is not None and len(loc) > 5 and loc[0] != "MISSING"
                   and str(loc[5] or "").startswith("registration not confirmed"))
            sb = (rung is not None and rung["tag"] == "step back" and rung["ep"] == eid and keys <= rung["keys"]
                  and (i == rung["i"] or ticks[i - 1]["t"] - ticks[rung["i"]]["t"] <= step_s + 0.002
                       if rung["keys"] <= _WALK else "climbing back" in rung["why"]))
            if rnc and sb:
                ex["step back on registration not confirmed"].append(t)
            else:
                v["I1"].append((t, f"keys {sorted(keys)} on invalid sensing: {st} {why[:80]}"))
        hidden = "player_x" in r and r["player_x"] is None             # (older logs without the field: not checked)
        if hidden:                                                                           # I2
            rung_c = st == "LOCATED" and "occlusion recovery: rung C:" in why
            if raw - _WALK - ({"down"} if rung_c else set()):
                v["I2"].append((t, f"keys {sorted(raw)} while not recognized: {st} {why[:80]}"))
        vert = keys & _VERTICAL
        unsent = (r.get("action") == "jump_attack"                      # 0.1.6 C3 (review N2): a decided jump attack
                  and "jump" not in (jump_attack_downs(sent) or (None, []))[1])   # whose jump never went out
        if vert and st not in _LEG:                                                         # I3
            if vert == {"jump"} and not tag and _jump_attack_row(r):   # 0.1.6 C3: its jump, judged by its own row
                if not unsent:                                          # (only a SENT jump; listed only when one
                    ex.setdefault("jump attack", []).append(t)          # occurred)
            elif tag:                                                   # the rung's start: judged once
                rk, bad, name = rung["keys"], [], None
                s = ticks[i - 1].get("stance") if i else None
                if "down" in rk and s and s[0] == "stand" and (s[1] is None or cause < sure.get(s[1], 0)):
                    bad.append(f"'down' while upright: stance {list(s)} on the row before" +
                               ("" if s[1] is None else ", no vertical key since its last confirmation"))
                if tag == "step back" and len(rk) == 1 and rk <= {"up", "down"} and "climbing back" in why:
                    name = "climb back"
                elif rk == {"down"} and why.startswith("start-up: descent attempt"):
                    name = "start-up descent attempt"
                    if any(q["why"].startswith("start-up: descent attempt") and q["epk"] == rung["epk"]
                           for q in rungs[:-1]):
                        bad.append("a second start-up descent attempt in its episode")
                elif rk == {"down"} and (_PROBE_DOWN.match(why) or (tag == "located" and "rung C: neither" in why)):
                    name = "ladder down"
                if name in ("ladder down", "start-up descent attempt"):
                    miss = _ladder_evidence(ticks, rungs, len(rungs) - 1, tag == "located")
                    if miss:
                        bad.append(f"{name} without its evidence: {miss}")
                if name is None:
                    bad.append(f"vertical key {sorted(vert)} outside a leg: {st} {why[:80]}")
                elif vert - rk:
                    bad.append(f"vertical key {sorted(vert - rk)} beside its rung's key: {st} {why[:80]}")
                if bad:
                    v["I3"].append((t, "; ".join(bad)))
                else:
                    ex[name].append(t)
            elif rung is None or not vert <= rung["keys"]:              # (a running rung's key: its start judged it)
                v["I3"].append((t, f"vertical key {sorted(vert)} outside a leg and outside a running rung of that "
                                   f"key: {st} {why[:80]}"))
        if r.get("level_change"):                                                           # I4
            if ep or prev_ep:
                v["I4"].append((t, f"level change {r['level_change']} accepted in episode {(ep or prev_ep)[0]}"))
            if r.get("verified") not in (True, False):
                v["I4"].append((t, f"level change {r['level_change']} without verified true / false"))
        prev_ep = ep
        was, stopped = stopped, stopped or _stop_row(r, end)                                # I7 (from the stop on)
        if (stopped and (r.get("held") or "key-down sent" in sent or ": sent" in sent
                         or (jump_attack_downs(sent) or (None, []))[1])) or (was and drank):
            v["I7"].append((t, f"key after the stop: held {r.get('held')}, sent {r.get('sent')}"
                               + (", a potion" if drank else "")))
        if not lost_done:                                                                   # I8
            if not hidden:
                lost0 = None
            else:
                lost0 = t if lost0 is None else lost0
                if not _stop_row(r, end) and t - lost0 > lost_s + 0.002:  # the stop is due on the first row >= lost_s
                    v["I8"].append((t, f"unrecognized for {t - lost0:.3f} s (since {lost0}) without the 'character "
                                       f"lost' stop"))
                    lost0 = float("inf")                                 # one report per run
            lost_done = _stop_row(r, end)                                # any stop ends the check
        if st is None or why.startswith(_HIDDEN_TICK):                  # the confirmation run (for the NEXT row's
            run = (None, 0)                                             # upright check): the controller's _confirm
        elif st != "LATCHED" and not why.startswith("located, not recognized: nothing to do"):
            if str(r.get("located") or "").startswith("reacquired after an occlusion recovery"):
                run = (None, 0)                                         # (after_occlusion restarts it)
            loc = r.get("loc") or [None, None]
            run = ((loc[1], run[1] + 1 if run[0] == loc[1] else 1) if loc[0] == "PLATFORM" and loc[1] is not None
                   else (None, 0))
            run0 = i if run[1] == 1 else run0                           # the run's FIRST row (controller _run_t)
            if run[1] >= confirm_frames:
                sure[run[0]] = run0
        if keys & (_VERTICAL - ({"jump"} if unsent else set())):       # C3 (N2): an unsent jump is no cause
            cause = i
    if any("episode" in r for r in ticks):
        v["I5"] = _episodes(ticks, end, probe_cycles)[1]
    v["I6"] = [(s["t"], f"silent pause {s['seconds']} s on valid sensing without an open episode")
               for s in _silent(ticks, episodes=True)] + _silent_open(ticks)
    return dict(v, exceptions=ex)


def startup(rows):
    """L1 and L2 of one session log (see the module text). Measurement only."""
    ticks = [r for r in rows if "t" in r]
    act = next((r for r in ticks if r.get("platform") is not None), None)
    first_key = next((r for r in ticks if _keys(r)), None)
    t_key = first_key["t"] if first_key is not None else float("inf")
    before_key = [r for r in ticks if r["t"] < t_key]
    valid = [r for r in before_key if sensing_valid(r)]
    rope = [r for r in valid if (r.get("loc") or [None])[0] == "ROPE"
            or str(r.get("reason") or "").endswith("at a rope")]
    if act is not None and act["t"] < t_key:
        cls = "direct"
    elif valid:
        cls = "needs movement"
    else:
        cls = "not startable"
    t_act = act["t"] if act is not None else float("inf")
    pre = [r for r in ticks if r["t"] < t_act]
    vertical, descent = [], []
    for r in pre:
        if {"up", "down", "jump"} & _keys(r):
            (descent if str(r.get("reason") or "").startswith(_DESCENT) else vertical).append(r["t"])
    changes = [r["t"] for r in pre if r.get("level_change")]
    gys = [r["marker"][1] - r["offset"][1] for r in pre if sensing_valid(r) and r.get("marker") and r.get("offset")]
    after = None if act is None else round(act["t"], 3)                 # session time (the session starts at 0)
    ok = after is not None and after <= STARTUP_ACTIVE_S and not changes and not vertical
    return dict(l1=cls, l1_valid_rows=len(valid), l1_rope_rows=len(rope),
                first_key_s=None if first_key is None else first_key["t"], active_after_s=after,
                platform=None if act is None else act.get("platform"),
                level_changes_before_activation=changes,
                descent_px_before_activation=round(max(gys) - gys[0], 1) if gys else None,
                vertical_keys_before_activation=vertical[:20],
                vertical_key_ticks_before_activation=len(vertical), descent_ticks_before_activation=len(descent),
                l2="pass" if ok else "fail")


def check(folder, max_age_ms=800.0, ctl=None):
    folder = Path(folder)
    rows = _rows(folder / "session.jsonl")
    ticks = [r for r in rows if "t" in r]
    end = next((r for r in rows if "end" in r), None)
    pics = [r for r in _rows(folder / "rb8_log.jsonl") if "t" in r]
    joined = len(pics) == len(ticks)
    bad, bursts, turns, potions = [], 0, 0, 0
    last_burst, stopped_at, bar_ages = None, None, []
    prev_pot = (0, 0)
    platforms, verified, unverified = set(), 0, 0
    for i, r in enumerate(ticks):
        sent = str(r.get("sent") or "")
        loc = r.get("loc") or [None, None]
        pic = pics[i] if joined else None
        if stopped_at is None and sent.startswith("stopped"):
            stopped_at = r["t"]
        elif stopped_at is not None and ("key-down sent" in sent or ": sent" in sent
                                         or (jump_attack_downs(sent) or (None, []))[1]):   # (C3: its key-downs)
            bad.append(("K2", r["t"], "a key was sent after the stop"))
        if loc[0] == "PLATFORM" and loc[1] is not None:
            platforms.add(loc[1])
        if r.get("level_change"):
            if r.get("verified") is False:
                unverified += 1
            else:
                verified += 1
        if sent.startswith("turning") and ": sent" in sent:
            turns += 1
        if sent.startswith("attack burst") and ": sent" in sent:
            bursts += 1
            if loc[0] != "PLATFORM" or r.get("state") in ("CLIMB", "JUMP"):
                bad.append(("K2", r["t"], f"burst while {loc[0]} / {r.get('state')}"))
            case, why = burst_evidence(r, pic, last_burst, max_age_ms)
            if case is None:
                bad.append(("K1", r["t"], f"burst without supporting evidence: {why}"))
            elif case == "B":
                bar_ages.append(pic["age_ms"])
            last_burst = {} if pic is None else pic                   # none: S7 unverifiable for the next burst
        pot = (r.get("hp_potions") or 0, r.get("mp_potions") or 0)
        if "hp_potions" in r and pot != prev_pot:
            potions += (pot[0] - prev_pot[0]) + (pot[1] - prev_pot[1])
            if loc[0] != "PLATFORM" or (pot[0] > prev_pot[0] and r.get("hp") is None) or \
                    (pot[1] > prev_pot[1] and r.get("mp") is None):
                bad.append(("K3", r["t"], f"potion while {loc[0]} or without a bar reading"))
            prev_pot = pot
    return dict(ticks=len(ticks), pictures_joined=joined, bursts=bursts, turn_taps=turns, potions=potions,
                bar_bursts=len(bar_ages), bar_burst_max_age_ms=max(bar_ages) if bar_ages else None,
                violations=[dict(rule=k, t=t, what=w) for k, t, w in bad],
                coverage=dict(platforms_stood_on=sorted(platforms), platforms=len(platforms),
                              level_changes_verified=verified, level_changes_unverified=unverified),
                engagement=engagement(rows, ctl), recovery=recovery(rows), startup=startup(rows),
                progress=progress(rows),
                end=None if end is None else end.get("end"), blocker=None if end is None else end.get("blocker"))
