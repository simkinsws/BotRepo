"""After-the-fact checks of ONE recorded lab session folder (2026-12-03): what reached the keyboard, decision by
decision, against the safety rules of the combat path - and the platform coverage. Read-only; measurement only.

Input: the folder the lab session tool wrote: session.jsonl (one row per decision tick + the end row) and, with
--rb8-log, rb8_log.jsonl (one row per decision tick, written right after the session's row of the same tick: the
picture a decision could see, its age and frame id). The two files are joined tick by tick.

Rules checked (the same rules the end-to-end rehearsal checks live, tests/integration_rehearsal.py):
  K1  every attack burst on a usable monster picture: at most max_age_ms old, not dated in the future, and a newer
      picture than at the previous burst;
  K2  no burst while not localized on a platform, or during a climb or jump; nothing sent after a stop;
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
                already held (the compound text does not say); compound holds (left+up) are not counted;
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
      recovered      closed by a confirmed platform;
      unresolved     still open at a stop or the end of the log ('end' names the stop).
  'candidates' lists every outcome that matched (one episode can show two: a reassessment abandon, then its close).
  I5 (also in invariants): an id never reopens or goes back, never replaced by another on one tick without a close,
  every closed episode has an outcome, cycles <= probe_cycles.

Invariants (ARCHITECTURE_DECISION_2026-12-04.md 6.4; measurement only; from logged fields only): invariants(rows) ->
  {'I1'..'I8': [(t, detail)], 'exceptions': {name: [t]}}. A key = a row's held keys or its action's tokens.
  I1  no key on a row with invalid sensing (sensing_valid). Exception 'step back on registration not confirmed': the
      step back's walk (walk keys only, its start tagged 'step back') - preserved base rule 113ecf1.
  I2  while not recognized (a logged player_x of None): walk keys only, plus 'down' on a LOCATED rung C row.
  I3  no vertical key (up / down / jump) outside a TRAVEL / CLIMB / JUMP row, except:
      'ladder down'      the M1 probe's 'down' ('probe N.3') or LOCATED rung C, whose two rung starts before it in the
                         same episode were walks at the same map position (< MOVED_PX + the log's 0.1 px rounding);
                         the walks' Response results are not logged - this is the log's evidence for two 'none' walks;
      'start-up descent attempt' (R-walk) and 'climb back' (the step back's climb on a known rope).
      Any 'down' outside a leg on a row whose logged stance is standing is a violation (pre-existing, M2.2 Minor 9).
  I4  no accepted level change on a row whose episode, or the previous row's, is open; each records verified True /
      False.
  I5  as above.
  I6  P1 counted only on rows without an open episode (identical to P1 on logs without the field).
  I7  from the first stop on (a stop row, 'stopped: ...', an 'error:' row or a LATCHED decision): no key.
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
            descent_px_before_activation (the largest drop of the map position below the first valid reading)."""
import json
import re
from collections import deque
from pathlib import Path

from .response import MOVED_PX

FUTURE_TOL_MS = 50.0
DOUBLE_TAP_S = 0.2
ANSWER_S = 2.0
_KEYDOWN = re.compile(r"^(?:tap (left|right): sent|hold (left|right): holding \(key-down sent\)"
                      r"|turning (left|right) \(facing \w+\): sent)")   # compound holds (left+up) are not counted
GOAL_JUMP_MARGIN = 0.3    # minimap px (the F0 baseline's value; F1's sightings.GOAL_JUMP_MARGIN is the same number)
_WALK_JUMP = re.compile(r"^hold (left|right); jump: sent")             # counted only when that key was not held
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
    downs, held = [], []
    for r in ticks:
        sent = str(r.get("sent") or "")
        m = _KEYDOWN.match(sent)
        if m:
            downs.append((r["t"], next(g for g in m.groups() if g)))
        else:
            w = _WALK_JUMP.match(sent)
            if w and w.group(1) not in held:                       # a walk+jump that pressed the walk key now
                downs.append((r["t"], w.group(1)))
        held = r.get("held") or []
    out["double_taps"] = sum(1 for a, b in zip(downs, downs[1:]) if a[1] == b[1] and b[0] - a[0] < DOUBLE_TAP_S)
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


def _stop_row(r):
    """a row that stops the session (the executor's stop, 'stopped: ...', 'error:') or a controller latch."""
    sent = str(r.get("sent") or "")
    return (r.get("state") == "LATCHED" or sent.startswith(("stopped", "error:"))
            or (r.get("state") is None and not _exec_pause(r)))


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
    stop = next((r for r in ticks if _stop_row(r)), None)
    out = []
    for n in order:
        rows, close = eps[n]["rows"], eps[n]["close"]
        seen = rows + ([close] if close is not None else [])
        why = lambda q: str(q.get("reason") or "")                      # noqa: E731
        cand = []
        if any(q.get("state") == "LATCHED" and why(q).startswith("recovery exhausted") for q in seen):
            cand.append("exhausted")
        if any(q.get("recovered") == "displaced" for q in seen):
            cand.append("displaced")
        if any(q.get("recovered") == "abandoned" or "leg abandoned" in why(q)
               or str(q.get("located") or "").startswith("reacquired after an occlusion recovery") for q in seen):
            cand.append("leg abandoned")
        if close is not None and close.get("state") not in (None, "LATCHED") and close.get("platform") is not None:
            cand.append("recovered")
        if close is None:
            cand.append("unresolved")
        outcome = next((o for o in OUTCOMES if o in cand), None)
        if outcome is None:
            i5.append((close["t"], f"episode {n} closed without an outcome"))
        cyc = max(q["episode"][1] for q in rows)
        if cyc > probe_cycles:
            i5.append((rows[-1]["t"], f"episode {n}: {cyc} cycles > {probe_cycles}"))
        rungs = {}
        for q in rows:
            if _tag(q):
                rungs[_tag(q)] = rungs.get(_tag(q), 0) + 1
        st = stop if stop is not None and stop["t"] >= rows[0]["t"] else None
        stop_why = None if outcome != "unresolved" else (end if st is None else (st.get("sent") if st.get(
            "state") is None else why(st)))
        sens = ("valid" if any(sensing_valid(q) and q.get("player_x") is not None for q in rows) else
                "located" if any(sensing_valid(q) for q in rows) else "invalid")
        t1 = (close or rows[-1])["t"]
        out.append(dict(id=n, t=rows[0]["t"], t1=t1, seconds=round(t1 - rows[0]["t"], 3), cycles=cyc, rungs=rungs,
                        sensing=sens, outcome=outcome, candidates=cand, end=stop_why))
    return out, i5


def _keys(r):
    """the keys a row held or pressed (its action may be a compound such as 'left+up+jump')."""
    return set(r.get("held") or ()) | set(str(r.get("action") or "").split("+")) - {""}


def _toks(r):
    """_keys with the controller's own token reading (tap_left = left, jump_up = jump + up)."""
    a = str(r.get("action") or "").replace("tap_", "").replace("jump_up", "jump+up")
    return set(r.get("held") or ()) | set(a.split("+")) - {""}


def _pos(r):
    m, o = r.get("marker"), r.get("offset")
    return None if not m or not o else (m[0] - o[0], m[1] - o[1])


def _near(a, b):
    return a is not None and b is not None and all(abs(a[i] - b[i]) < MOVED_PX + LOG_PX for i in (0, 1))


def invariants(rows, probe_cycles=3, lost_s=3.0):
    """I1-I8 of one session log (see the module text): {'I1'..'I8': [(t, detail)], 'exceptions': {name: [t]}}.
    Measurement only, from logged fields only."""
    ticks = [r for r in rows if "t" in r]
    end = next((r.get("end") for r in rows if "end" in r), None)
    v = {f"I{k}": [] for k in range(1, 9)}
    ex = {"step back on registration not confirmed": [], "ladder down": [], "start-up descent attempt": [],
          "climb back": []}
    owner, starts, done, stretch, stopped, lost0, prev_ep, lost_done = None, {}, set(), 0, False, None, None, False
    for r in ticks:
        t, keys, st, why = r["t"], _toks(r), r.get("state"), str(r.get("reason") or "")
        ep = r.get("episode")
        if st in _ACTIVE:
            stretch += 1
        group = ("episode", ep[0] if ep else None) if "episode" in r else ("stretch", stretch)
        if _tag(r):
            owner = r; starts.setdefault(group, []).append(r)
        elif st in _ACTIVE or st == "LATCHED":
            owner = None
        o = owner or {}
        o_why = str(o.get("reason") or "")
        if keys and not sensing_valid(r):                                                   # I1
            if o.get("recovered") == "step back" and keys <= _WALK:
                ex["step back on registration not confirmed"].append(t)
            else:
                v["I1"].append((t, f"keys {sorted(keys)} on invalid sensing: {st} {why[:80]}"))
        hidden = "player_x" in r and r["player_x"] is None             # (older logs without the field: not checked)
        if hidden:                                                                           # I2
            rung_c = st == "LOCATED" and "occlusion recovery: rung C:" in why
            if keys - _WALK - ({"down"} if rung_c else set()):
                v["I2"].append((t, f"keys {sorted(keys)} while not recognized: {st} {why[:80]}"))
        vert = keys & _VERTICAL
        if vert and st not in _LEG and (owner is None or id(owner) not in done):            # I3
            if owner is not None:
                done.add(id(owner))
            if "down" in vert and r.get("stance") and r["stance"][0] == "stand":
                v["I3"].append((t, f"'down' with the stance standing {r['stance']} (pre-existing, M2.2 Minor 9)"))
            if o.get("recovered") == "step back" and _toks(o) & {"up", "down"}:
                ex["climb back"].append(t)
            elif o_why.startswith("start-up: descent attempt"):
                ex["start-up descent attempt"].append(t)
            elif _PROBE_DOWN.match(o_why) or (o.get("state") == "LOCATED" and "rung C: neither" in o_why):
                g = next((g for g, ss in starts.items() if any(q is owner for q in ss)), None)
                ss = starts.get(g, [])
                i = next((i for i, q in enumerate(ss) if q is owner), 0)
                walks = ss[max(0, i - 2):i]
                if (len(walks) == 2 and all(_toks(w) & _WALK and not _toks(w) & _VERTICAL for w in walks)
                        and _near(_pos(walks[0]), _pos(walks[1])) and _near(_pos(walks[1]), _pos(owner))):
                    ex["ladder down"].append(t)
                else:
                    v["I3"].append((t, f"ladder 'down' without two walks at its position before it in its episode: "
                                       f"{o_why[:80]}"))
            else:
                v["I3"].append((t, f"vertical key {sorted(vert)} outside a leg: {st} {why[:80]}"))
        if r.get("level_change"):                                                           # I4
            if ep or prev_ep:
                v["I4"].append((t, f"level change {r['level_change']} accepted in episode {(ep or prev_ep)[0]}"))
            if r.get("verified") not in (True, False):
                v["I4"].append((t, f"level change {r['level_change']} without verified true / false"))
        prev_ep = ep
        stopped = stopped or _stop_row(r)                                                   # I7 (from the stop on)
        if stopped and (r.get("held") or "key-down sent" in str(r.get("sent") or "")
                        or ": sent" in str(r.get("sent") or "")):
            v["I7"].append((t, f"key after the stop: held {r.get('held')}, sent {r.get('sent')}"))
        if not lost_done:                                                                   # I8
            if not hidden:
                lost0 = None
            else:
                lost0 = t if lost0 is None else lost0
                if not _stop_row(r) and t - lost0 > lost_s + 0.002:      # the stop is due on the first row >= lost_s
                    v["I8"].append((t, f"unrecognized for {t - lost0:.3f} s (since {lost0}) without the 'character "
                                       f"lost' stop"))
                    lost0 = float("inf")                                 # one report per run
            lost_done = _stop_row(r)                                     # any stop ends the check
    if any("episode" in r for r in ticks):
        v["I5"] = _episodes(ticks, end, probe_cycles)[1]
    v["I6"] = [(s["t"], f"silent pause {s['seconds']} s on valid sensing without an open episode")
               for s in _silent(ticks, episodes=True)]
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
    last_burst_frame, stopped_at = None, None
    prev_pot = (0, 0)
    platforms, verified, unverified = set(), 0, 0
    for i, r in enumerate(ticks):
        sent = str(r.get("sent") or "")
        loc = r.get("loc") or [None, None]
        pic = pics[i] if joined else None
        if stopped_at is None and sent.startswith("stopped"):
            stopped_at = r["t"]
        elif stopped_at is not None and ("key-down sent" in sent or ": sent" in sent):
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
            if pic is None:
                bad.append(("K1", r["t"], "burst without a recorded monster picture"))
            else:
                age = pic.get("age_ms")
                if age is None or age > max_age_ms or age < -FUTURE_TOL_MS:
                    bad.append(("K1", r["t"], f"burst on a picture {age} ms old"))
                fr = pic.get("frame")
                if last_burst_frame is not None and (fr is None or fr <= last_burst_frame):
                    bad.append(("K1", r["t"], "burst on the same picture as the previous burst"))
                last_burst_frame = fr
        pot = (r.get("hp_potions") or 0, r.get("mp_potions") or 0)
        if "hp_potions" in r and pot != prev_pot:
            potions += (pot[0] - prev_pot[0]) + (pot[1] - prev_pot[1])
            if loc[0] != "PLATFORM" or (pot[0] > prev_pot[0] and r.get("hp") is None) or \
                    (pot[1] > prev_pot[1] and r.get("mp") is None):
                bad.append(("K3", r["t"], f"potion while {loc[0]} or without a bar reading"))
            prev_pot = pot
    return dict(ticks=len(ticks), pictures_joined=joined, bursts=bursts, turn_taps=turns, potions=potions,
                violations=[dict(rule=k, t=t, what=w) for k, t, w in bad],
                coverage=dict(platforms_stood_on=sorted(platforms), platforms=len(platforms),
                              level_changes_verified=verified, level_changes_unverified=unverified),
                engagement=engagement(rows, ctl), recovery=recovery(rows), startup=startup(rows),
                end=None if end is None else end.get("end"), blocker=None if end is None else end.get("blocker"))
