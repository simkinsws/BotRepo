"""Character -> frozen geometry (port of the accepted offline locator; automatic marker height FROZEN).

Localizer.locate(marker, offset) -> Loc:
  PLATFORM (platform, x) | ROPE (rope, y, verified link or not) | UNCERTAIN (reason) | MISSING (no marker).
`offset` = (dx, dy, floor_on_edge) of the geometry inside the minimap - in the app from the GeometryLayer's verified
registration, offline from RegistrationOffset (existing msbot.geometry.register / floor_on_edge, vote).
Marker height: estimated per session (mode of floor gaps of samples not near a rope, a-priori range 1-10 px);
UNCERTAIN ("calibrating") until established - never forced. Constants are the frozen accepted values."""
import statistics
from collections import Counter, deque
from dataclasses import dataclass

from . import geograph as GG

FLOOR_OK = 0.80                       # = msbot.geometry.FLOOR_OK (registration confirmed)
BAND, ROPE_X = 1.5, 2.5
H_MIN, H_MAX = 1.0, 10.0
HIST, MIN_N, MODE_SHARE = 300, 20, 0.3
CONFIRM_POSITIONS = 3                 # other positions that confirm a start height (= the controller's confirm_frames)
VOTES = 5
# REGISTRATION CONTINUITY (M3-G run 1, The Forest South of Ellinia, 2026-11-30): at some character positions the
# confirmation score dips just below FLOOR_OK while the registration is unchanged; the pause then froze the character
# and the score forever (116 frames). Measured on the recordings: every temporary dip kept the SAME offset as the last
# confirmed one, scored 0.765-0.80 and lasted <= 2.9 s while moving; genuine failures change the offset (old FSoE
# recording: 0.55-0.62) or come from another map (best 0.20-0.79, but not at the same offset). A frame is carried over
# only if its offset equals the last CONFIRMED one, its score is >= CARRY_MIN_FE and the last genuine confirmation is at
# most CARRY_S old - never indefinitely. Carried frames do not refine the marker height. Generic, no map values.
CARRY_S, CARRY_MIN_FE = 5.0, 0.70


@dataclass(frozen=True)
class Loc:
    status: str                       # PLATFORM | ROPE | UNCERTAIN | MISSING
    platform: int = None
    x: float = None                   # geometry px
    rope: int = None
    y: float = None
    verified_link: bool = None
    reason: str = ""
    offset: tuple = None              # (dx, dy): geometry -> minimap-local
    height: float = None

    @property
    def known(self):
        return self.status == "PLATFORM" or (self.status == "ROPE" and self.verified_link)


class RegistrationOffset:
    """Offline / replay / live offset provider: existing registration until an offset is established by vote, then cheap
    re-verification (as the display GeometryLayer does). The returned score is always floor_on_edge AT the returned
    offset (confirmation unchanged: >= FLOOR_OK).
    2026-11-30 (REGISTRATION_ASSESSMENT.md, recorded Mushroom Garden / Ant Tunnel I / Forest South of Ellinia):
      - x by the map ART (geometry.art_corr, +-ART_X px around the edge result): the edge correlation and the floor
        check are nearly flat in x and chose dx 2 where the art and the climbed ropes put it at 1 / ~0;
      - search range from the minimap and map sizes (geometry.search_range): a scrolled / clipped window was outside
        the fixed DY range (Forest South of Ellinia dy -53) and could never be confirmed;
      - a scrolling minimap changes the offset every few frames: first re-register within +-TRACK px of the last
        confirmed offset (~20 ms) before a full coarse-to-fine search (was a full 0.6-0.7 s search per scroll step)."""

    ART_X, TRACK, STEP = 3, 8, 2

    def __init__(self, json_path, png_path):
        from ..geometry import floor_on_edge, load_files, register
        self._fe, self._reg = floor_on_edge, register
        self.geo = load_files(str(json_path), str(png_path)); self.votes = Counter(); self.registrations = 0
        self.last = None                                  # last confirmed offset (local tracking while scrolling)

    def _confirmed(self, crop, dx, dy):
        fe = self._fe(crop, self.geo, dx, dy)
        if fe >= FLOOR_OK:
            self.votes[(dx, dy)] += 1; self.last = (dx, dy)
        return dx, dy, fe

    def __call__(self, crop):
        if crop is None or crop.size == 0:
            return None
        if self.votes and self.votes.most_common(1)[0][1] >= VOTES:
            off = self.votes.most_common(1)[0][0]; fe = self._fe(crop, self.geo, *off)
            if fe >= FLOOR_OK:
                return off[0], off[1], fe
            self.votes.clear()
        if self.last is not None:                         # scrolled a little: track locally first
            lx, ly = self.last
            _, dx, dy = self._reg(crop, self.geo, dxs=range(lx - self.TRACK, lx + self.TRACK + 1),
                                  dys=range(ly - self.TRACK, ly + self.TRACK + 1), art_x=self.ART_X)
            dx, dy, fe = self._confirmed(crop, dx, dy)
            if fe >= FLOOR_OK:
                return dx, dy, fe
            self.last = None
        _, dx, dy = self._reg(crop, self.geo, sized=True, step=self.STEP, art_x=self.ART_X); self.registrations += 1
        return self._confirmed(crop, dx, dy)


class Localizer:
    def __init__(self, geojson):
        self.j = geojson; self.g = GG.build(geojson)
        self.links = {r["i"] for r in self.g["ropes"] if r["top_state"] == r["bottom_state"] == "attached"}
        self.gaps = deque(maxlen=HIST)
        self._confirmed = None                # (dx, dy, t) of the last registration confirmed with floor-on-edge >= FLOOR_OK
        self._start = None                    # PROVISIONAL height: (start position, {other position: gap}) - see locate

    def height(self):
        if len(self.gaps) < MIN_N:
            return None
        bins = Counter(round(g * 2) / 2 for g in self.gaps)
        b, n = bins.most_common(1)[0]
        if n / len(self.gaps) < MODE_SHARE:
            return None
        inside = sorted(g for g in self.gaps if abs(g - b) <= 0.5)
        return inside[len(inside) // 2]

    def floors_below(self, gx, gy):
        """[(gap, platform), ...] of walkable floors under the marker, nearest first."""
        out = []
        for i, (a, b, c, d) in enumerate(self.j["floors"]):
            if a == c:
                continue
            lo, hi = (a, c) if a < c else (c, a)
            if lo <= gx <= hi:
                fy = b + (d - b) * (gx - a) / (c - a)
                if fy >= gy - 1:
                    out.append((fy - gy, self.g["platform_of"][i]))
        return sorted(out)

    def floor_below(self, gx, gy):
        f = self.floors_below(gx, gy)
        return f[0] if f else None

    def near_rope(self, gx, gy):
        """a rope within ROPE_X whose span reaches this height (half a marker pixel beyond its bottom, 6.5 above its
        top: a quantized marker can fall just outside a rope end)"""
        return any(abs(gx - q["x"]) <= ROPE_X and q["top"] - 6.5 <= gy <= q["bottom"] + 0.5 for q in self.g["ropes"])

    def locate(self, marker, offset, prefer=None, now=None):
        """prefer: the platform the character is on now - kept when several floors are at marker height
        (overlapping floor chains, e.g. FSoE); otherwise the longest of them. now: monotonic s; only with it can a
        temporary confidence dip be carried over (CARRY_S); without it (recorders, replays) the strict rule applies."""
        if marker is None:
            return Loc("MISSING", reason="no marker")
        if offset is None:
            return Loc("UNCERTAIN", reason="no minimap / geometry offset")
        dx, dy, fe = offset
        carried = False
        if fe >= FLOOR_OK:
            if now is not None:
                self._confirmed = (dx, dy, now)
        elif (now is not None and self._confirmed is not None and (dx, dy) == self._confirmed[:2]
              and fe >= CARRY_MIN_FE and now - self._confirmed[2] <= CARRY_S):
            carried = True
        else:
            return Loc("UNCERTAIN", reason=f"registration not confirmed (floor-on-edge {fe:.2f})", offset=(dx, dy))
        gx, gy = marker[0] - dx, marker[1] - dy
        below = self.floors_below(gx, gy); best = below[0] if below else None
        nearby = [q for q in self.g["ropes"] if abs(gx - q["x"]) <= ROPE_X]
        rope = [q for q in nearby if q["top"] - 6 <= gy <= q["bottom"]]
        # A quantized marker can fall just outside a rope end. Such a frame cannot
        # teach us the standing marker height, even when it cannot establish a grab.
        near_rope_end = self.near_rope(gx, gy)
        h0 = self.height()
        # Once the height is established, only samples inside its own estimator tolerance (the 0.5 px 'inside' of
        # height()) may refine it. M2-V run 2 (Ant Tunnel I): 4 s standing where the frozen floor is 1.5 px off, after a
        # knock-back, replaced the height 4.16 -> 2.62 and every later position was wrong (a completed ladder descent
        # read 'stuck on the ladder'); on The Forest South of Ellinia floors 1 px off made it wander 4.61 -> 5.65.
        # Unexplained or off-floor observations must not corrupt an established calibration; they are still
        # classified with BAND as before.
        ok = best is not None and not near_rope_end and not carried and H_MIN <= best[0] <= H_MAX
        pos = (int(gx // 1), int(gy // 1))
        if ok and (h0 is None or abs(best[0] - h0) <= 0.5):
            self.gaps.append(best[0])
            if h0 is None:
                self._start = (pos, {})
        # PROVISIONAL START HEIGHT (M3-G runs 3/3b/3c, The Forest South of Ellinia): the height is established standing
        # at the start - one spot sampled MIN_N times is ONE measurement, and a whole-pixel marker on a slope makes it
        # +-1 px (5.65 vs 4.65 at the same start). Protected as above, a wrong start value could never be corrected and
        # the lower rope bridge read 'between surfaces'. Until CONFIRM_POSITIONS other positions on a floor within BAND
        # (the platform-reading tolerance) have been seen, the median of the start and those positions decides; if it
        # differs by more than the estimator's 0.5 px, the height is re-established there. Then the protection applies.
        if ok and h0 is not None and self._start is not None:
            start, seen = self._start
            if pos != start and abs(best[0] - h0) <= BAND:
                seen[pos] = best[0]
                if len(seen) >= CONFIRM_POSITIONS:
                    m = statistics.median([h0] + list(seen.values()))
                    if abs(m - h0) > 0.5:
                        self.gaps = deque([m] * MIN_N, maxlen=HIST)
                    self._start = None
        h = self.height()
        kw = dict(offset=(dx, dy), height=None if h is None else round(h, 2))
        on = {f[1] for f in below if abs(f[0] - h) <= BAND} if h is not None else set()
        if on:          # floors at marker height (a tiny floor piece just above it - HHG II boxes - is skipped)
            p = prefer if prefer in on else max(on, key=lambda q: (self.g["platform_len"][q], -q))
            return Loc("PLATFORM", platform=p, x=gx, reason="registration carried over" if carried else "", **kw)
        if rope:
            q = min(rope, key=lambda q: abs(gx - q["x"]))
            return Loc("ROPE", rope=q["i"], y=gy, verified_link=q["i"] in self.links,
                       reason="registration carried over" if carried else "", **kw)
        if h is None and best is not None:
            return Loc("UNCERTAIN", reason="calibrating marker height", x=gx, y=gy, **kw)
        return Loc("UNCERTAIN", reason="between surfaces (jump / fall?)" if best else "no surface below", x=gx, y=gy, **kw)
