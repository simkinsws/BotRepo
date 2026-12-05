"""STEP 0 jump observation (user-approved 2026-12-01; poc_readiness/TRANSITIONS_MILESTONE_PROPOSAL.md): a bounded
EXPERIMENT controller for one lab session - measure what a jump looks like on the minimap marker and on the screen
before any jump transition (T1) is designed further. Not product behaviour.

Run through the normal session tool and lab batch (`--probe jumps`): every key still goes through the unchanged
executor, session guards and input engine (lab client in front per key-down, leases + watchdog, F12, STOP file, grant
re-check, key release on exit). Decisions use ONLY the confirmed map registration, the raw marker and the frozen
geometry - never the marker-height calibration, so the accepted floor-piece start-up limitation cannot mislead it.

Sequence (bounded):
  1. wait for a confirmed registration and a still marker (>= 1 s);
  2. SAFE SPOT (generic geometry test at the marker's height): one floor height below within the calibration range,
     no floor within CLEAR_PX above, no rope within ROPE_X + 1, the same floor for >= SIDE_PX on both sides. If the
     current spot is not safe, walk to the nearest safe spot <= SEARCH_PX away along the LOWEST floor in range below
     (no gap): if the character stood on a small piece above that floor, it steps down onto it - only when the floors
     differ by <= STEP_DOWN_MAX px, and only on the first walk (the ambiguous localization is never trusted). At most
     2 walks of <= 3 s each; none -> no jumps;
  3. N_STAND standing jumps ('jump': other keys released, one jump-key pulse), each followed by SETTLE_S without keys;
     the marker must be back over the same floor (same platform, gap within BAND), otherwise no further jumps;
  3b. J1 (2026-12-03): N_SDIR standing DIRECTIONAL jumps - from the same still, safe spot, the direction key and the
     jump pulse together ('left+jump' / 'right+jump', alternating), the direction held CARRY_S, released, settle, same
     check; only where a straight safe run of RUN_PX lies in that direction. Each records the marker track ('track':
     (s since the press, x, y)) and the horizontal travel 'dx' - how far a side jump from a standstill carries;
  4. up to N_WALK walking jumps, only where a straight safe run of RUN_PX lies ahead (sized for <= ~12 px/s): walk
     RUNUP_S, 'left+jump' / 'right+jump', keep walking CARRY_S, release, settle, same check. An observation gap during
     the run-up restarts it (never a jump from a standstill); gaps in the air are counted ('gaps');
  5. idle without keys until the session ends.
The per-jump apex rise is written to the log reason and the summary (a lower bound when frames were missed in the air;
a refused pulse shows in the row's 'sent'). The analysis uses the logged rows (exact jump times = the rows whose action
is a jump) and the MP4 (30 FPS; synchronised to the rows by the marker track - the recorder keeps no per-frame times)."""
from collections import deque

from msbot.smart_patrol.controller import Controller, Intent
from msbot.smart_patrol.localize import BAND, FLOOR_OK, H_MAX, H_MIN, ROPE_X

N_STAND, N_WALK, N_SDIR = 4, 2, 4
# Spans sized for walking speeds up to ~12 px/s (Haste, runs 7/8: 11.7) incl. ~3 px glide after release (review):
# a walking jump holds the key RUNUP_S + CARRY_S (+ tick rounding) -> <= ~17 px + glide < RUN_PX; a walk to the safe
# spot can overshoot ~1.2 px per tick + glide < SIDE_PX.
CLEAR_PX, SIDE_PX, SEARCH_PX, RUN_PX, STEP_DOWN_MAX = 10.0, 5.0, 25.0, 24.0, 3.0   # SEARCH 25: lab run 1 (13:29) found none within 15
STILL_S, SETTLE_S, WALK_MAX_S, RUNUP_S, CARRY_S, GAP_S = 1.0, 2.0, 3.0, 0.6, 0.6, 0.25


class JumpProbe(Controller):
    def reset(self):
        super().reset()
        self.phase, self.t_phase, self.hist = "WAIT", None, deque(maxlen=40)
        self.base = None; self.stand_j = []; self.walk_j = []; self.walks = 0; self.target = None; self.dir = None
        self.walk_dirs = []; self.notes = []; self.last_t = None
        self.sdir_j = []; self.cur = None                    # J1: standing directional jumps; the list being measured

    # --- geometry at the marker's height (generic; no calibration) -----------------------------------------------
    def _heights(self, gx, gy):
        return sorted(d for d, _ in self.loc.floors_below(gx, gy) if H_MIN <= d <= H_MAX)

    def _floor(self, gx, gy):
        """the gap to the ONE floor height below (None if there is none or several heights: ambiguous)."""
        g = self._heights(gx, gy)
        return min(g) if g and max(g) - min(g) <= BAND else None

    def _floor_id(self, gx, gy):
        """(gap, platforms) of the ONE floor height below, or None."""
        f = [(d, p) for d, p in self.loc.floors_below(gx, gy) if H_MIN <= d <= H_MAX]
        return (min(d for d, _ in f), {p for _, p in f}) if f and max(d for d, _ in f) - min(d for d, _ in f) <= BAND else None

    def _clear_above(self, gx, gy):
        return not [d for x in (gx - 1.5, gx, gx + 1.5) for d, _ in self.loc.floors_below(x, gy - CLEAR_PX)
                    if d < CLEAR_PX - 0.5]

    def _no_rope(self, gx, gy):
        return not any(abs(gx - q["x"]) <= ROPE_X + 1 and q["top"] - CLEAR_PX <= gy <= q["bottom"] + 2
                       for q in self.loc.g["ropes"])

    def _ok(self, gx, gy, h):
        f = self._floor(gx, gy)
        return f is not None and abs(f - h) <= BAND and self._clear_above(gx, gy) and self._no_rope(gx, gy)

    def _span_ok(self, gx, gy, h, a, b):
        return all(self._ok(gx + 0.5 * k, gy, h) for k in range(int(round(a * 2)), int(round(b * 2)) + 1))

    def safe(self, gx, gy):
        h = self._floor(gx, gy)
        return h is not None and self._span_ok(gx, gy, h, -SIDE_PX, SIDE_PX)

    def nearest_safe(self, gx, gy):
        """the nearest safe spot along the LOWEST floor in range below the marker (if the character stands on a piece
        above it, any step off the piece lands on that floor), or None."""
        hs = self._heights(gx, gy)
        if not hs or hs[-1] - hs[0] > STEP_DOWN_MAX or (hs[-1] - hs[0] > BAND and self.walks):
            return None                                       # a possible drop: <= STEP_DOWN_MAX px and only once
        h = hs[-1]
        for k in range(1, int(SEARCH_PX * 2) + 1):
            for s in (-1, 1):
                x = gx + s * 0.5 * k
                path = all(any(abs(d - h) <= BAND for d in self._heights(gx + s * 0.5 * i, gy)) for i in range(k + 1))
                f = self._floor(x, gy)
                if path and f is not None and abs(f - h) <= BAND and self.safe(x, gy):
                    return x
        return None

    # --- the experiment ----------------------------------------------------------------------------------------
    def _probe_still(self, now):
        pts = [(t, m) for t, m in self.hist if now - t <= STILL_S]
        return (len(pts) >= 4 and now - pts[0][0] >= STILL_S * 0.8
                and max(abs(m[0] - pts[0][1][0]) + abs(m[1] - pts[0][1][1]) for _, m in pts) < 0.25)

    def _goto(self, phase, now):
        self.phase, self.t_phase = phase, now

    def tick(self, obs, offset, monsters, now, fine=None, snap=None):    # snap: the session's (M3.1), kept as its ONE
        self.snap = snap or self.snap; mk = obs.marker if obs is not None else None  # record; the probe's rules ignore it
        self.last_loc = self.loc.locate(mk, offset, now=now) if mk is not None else None
        if self.latched:
            return Intent("LATCHED", None, self.latched)
        if mk is None or offset is None or offset[2] < FLOOR_OK:
            self.hist.clear()
            hold = self.phase in ("RUNUP", "CARRY")
            return Intent("PAUSED", None, "probe: waiting for a confirmed registration and the marker"
                          + (" (walking jump interrupted)" if hold else ""))
        self.hist.append((now, mk))
        gx, gy = mk[0] - offset[0], mk[1] - offset[1]
        gap = self.last_t is not None and now - self.last_t > GAP_S    # frames the session did not pass on (review)
        self.last_t = now
        if self.t_phase is None:
            self.t_phase = now
        if gap and self.phase == "RUNUP":                          # keys were released: never jump from a standstill
            self._goto("WALKJ", now); self.hist.clear()
            return Intent("WAIT", None, "probe: run-up interrupted by an observation gap - restarting later")
        if gap and self.phase in ("CARRY", "SCARRY", "SETTLE") and self.cur:
            self.cur[-1]["gaps"] = self.cur[-1].get("gaps", 0) + 1
        dt = now - self.t_phase
        P = self.phase
        if P == "WAIT":
            if not self._probe_still(now):
                return Intent("WAIT", None, "probe: waiting for a still marker")
            if self.safe(gx, gy):
                self.base = gy; self._goto("STAND", now)
                return Intent("WAIT", None, f"probe: safe spot at x {gx:.1f} - standing jumps next")
            if self.walks >= 2 or (t := self.nearest_safe(gx, gy)) is None:
                self.notes.append("no safe spot"); self._goto("DONE", now)
                return Intent("WAIT", None, "probe: no safe spot within reach - no jumps")
            self.target, self.dir, self.walks = t, ("left" if t < gx else "right"), self.walks + 1
            self._goto("WALK", now)
        if self.phase == "WALK":
            arrived = (self.dir == "left" and gx <= self.target + 0.25) or (self.dir == "right" and gx >= self.target - 0.25)
            if arrived or now - self.t_phase > WALK_MAX_S:
                self._goto("WAIT", now); self.hist.clear()
                return Intent("WAIT", None, f"probe: walk to x {self.target:.1f} ended at {gx:.1f}")
            return Intent("TRAVEL", self.dir, f"probe: walking {self.dir} to the safe spot x {self.target:.1f}")
        if P == "STAND":
            if len(self.stand_j) >= N_STAND:
                self._goto("SDIR", now); return Intent("WAIT", None, "probe: standing jumps done")
            if not self.safe(gx, gy) or not self._probe_still(now):  # re-checked before every jump (knock-back)
                self._goto("WAIT", now); return Intent("WAIT", None, "probe: spot no longer safe / still - re-checking")
            self.stand_j.append({"t": now, "base": gy, "min": gy, "f": self._floor_id(gx, gy)}); self._goto("SETTLE", now)
            self.cur = self.stand_j
            return Intent("RECOVER", "jump", f"probe: standing jump {len(self.stand_j)} of {N_STAND}")
        if P == "SDIR":                                             # J1: standing directional jumps
            if len(self.sdir_j) >= N_SDIR:
                self._goto("WALKJ", now); return Intent("WAIT", None, "probe: standing directional jumps done")
            if not self.safe(gx, gy) or not self._probe_still(now):  # re-checked before every jump (knock-back)
                self._goto("WAIT", now); return Intent("WAIT", None, "probe: spot no longer safe / still - re-checking")
            h = self._floor(gx, gy)
            for d, s in (("right", 1), ("left", -1)) if len(self.sdir_j) % 2 == 0 else (("left", -1), ("right", 1)):
                if h is not None and self._span_ok(gx, gy, h, min(0.0, s * RUN_PX), max(0.0, s * RUN_PX)):
                    self.dir = d
                    self.sdir_j.append({"t": now, "base": gy, "min": gy, "dir": d, "x0": gx, "track": [],
                                        "f": self._floor_id(gx, gy)})
                    self.cur = self.sdir_j; self._goto("SCARRY", now)
                    return Intent("RECOVER", f"{d}+jump",
                                  f"probe: standing directional jump {len(self.sdir_j)} of {N_SDIR} ({d})")
            self.notes.append("no clear run for a standing directional jump"); self._goto("WALKJ", now)
            return Intent("WAIT", None, "probe: no clear run - no standing directional jumps")
        if P == "SCARRY":
            j = self.sdir_j[-1]
            j["min"] = min(j["min"], gy); j["track"].append((round(now - j["t"], 3), gx, gy))
            if dt < CARRY_S:
                return Intent("TRAVEL", self.dir, "probe: holding the direction through the standing jump")
            self._goto("SETTLE", now)
            return Intent("WAIT", None, "probe: standing directional jump released, settling")
        if P == "SETTLE":
            j = self.cur[-1]
            kind = {id(self.walk_j): "walking", id(self.sdir_j): "standing directional"}.get(id(self.cur), "standing")
            j["min"] = min(j["min"], gy)
            if "track" in j:
                j["track"].append((round(now - j["t"], 3), gx, gy))
            if dt < SETTLE_S:
                return Intent("WAIT", None, "probe: in the air / settling")
            rise = round(j["base"] - j["min"], 2); j["rise"] = rise; j["end"] = gy
            if "x0" in j:
                j["dx"] = round(gx - j["x0"], 2)
            f, f0 = self._floor_id(gx, gy), j.pop("f")                # the same floor under the marker again?
            back = f is not None and f0 is not None and bool(f[1] & f0[1]) and abs(f[0] - f0[0]) <= BAND
            if not back:
                self.notes.append(f"unexpected landing after a {kind} jump (dy {gy - j['base']:+.1f})")
                self._goto("DONE", now)
                return Intent("WAIT", None, f"probe: {kind} jump landed {gy - j['base']:+.1f} px away - no more jumps")
            self._goto({"walking": "WALKJ", "standing directional": "SDIR"}.get(kind, "STAND"), now)
            return Intent("WAIT", None, f"probe: {kind} jump apex rise {rise:.1f} px (marker), back on the same floor")
        if P == "WALKJ":
            if len(self.walk_j) >= N_WALK:
                self._goto("DONE", now); return Intent("WAIT", None, "probe: all jumps done")
            h = self._floor(gx, gy)
            for d, s in (("left", -1), ("right", 1)) if len(self.walk_j) % 2 == 0 else (("right", 1), ("left", -1)):
                if h is not None and self._span_ok(gx, gy, h, min(0.0, s * RUN_PX), max(0.0, s * RUN_PX)):
                    self.dir = d; self.walk_dirs.append(d); self._goto("RUNUP", now)
                    return Intent("TRAVEL", d, f"probe: run-up {d} for a walking jump")
            self.notes.append("no clear run for a walking jump"); self._goto("DONE", now)
            return Intent("WAIT", None, "probe: no clear run - no walking jumps")
        if P == "RUNUP":
            if dt < RUNUP_S:
                return Intent("TRAVEL", self.dir, f"probe: run-up {self.dir}")
            self.walk_j.append({"t": now, "base": gy, "min": gy, "dir": self.dir, "f": self._floor_id(gx, gy)})
            self.cur = self.walk_j; self._goto("CARRY", now)
            return Intent("RECOVER", f"{self.dir}+jump", f"probe: walking jump {len(self.walk_j)} of {N_WALK} ({self.dir})")
        if P == "CARRY":
            self.walk_j[-1]["min"] = min(self.walk_j[-1]["min"], gy)
            if dt < CARRY_S:
                return Intent("TRAVEL", self.dir, "probe: walking through the jump")
            self._goto("SETTLE", now)
            return Intent("WAIT", None, "probe: walking jump released, settling")
        return Intent("WAIT", None, "probe: done - " + ("; ".join(self.notes) or "all jumps measured"))
