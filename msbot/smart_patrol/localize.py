"""Character -> frozen geometry (port of the accepted offline locator; automatic marker height FROZEN).

Localizer.locate(marker, offset) -> Loc:
  PLATFORM (platform, x) | ROPE (rope, y, verified link or not) | UNCERTAIN (reason) | MISSING (no marker).
`offset` = (dx, dy, confidence) of the geometry inside the minimap, from RegistrationOffset (existing edge search, then
the colour-art peak; confirmed when the confidence is >= FLOOR_OK - see RegistrationOffset).
Marker height: estimated per session (mode of floor gaps of samples not near a rope, a-priori range 1-10 px);
UNCERTAIN ("calibrating") until established - never forced. Constants are the frozen accepted values."""
import statistics
import time
from collections import Counter, deque
from dataclasses import dataclass, replace

from ..config import MinimapConfig
from ..perception.minimap import find_marker_ref
from . import geograph as GG

FLOOR_OK = 0.80                       # = msbot.geometry.FLOOR_OK (registration confirmed)
BAND, ROPE_X = 1.5, 2.5
H_MIN, H_MAX = 1.0, 10.0
# L2 (2026-12-02) CALIBRATION BAND: a standing calibration sample measures the NEAREST floor whose gap lies in the
# measured marker-height band, not simply the nearest floor. The marker height is a property of the minimap marker and
# its scale, not of the map: 44 recorded sessions on 4 maps established 3.93-5.65 minimap px (one whole-pixel sample
# varies +-1 px on slopes); the only outliers were the two floor-piece sessions (1.2), where a small floor piece
# 0.4-1.6 px under the marker was taken for the floor the character stood on (the patrol was then confined to it).
# 1,426 recorded positions as starts: wrong start platforms 27 -> 0 (the remaining 14 'differences' are positions whose
# recorded label came from that faulty calibration; the band calibrates them on the ground, heights 3.76-4.95).
CAL_MIN, CAL_MAX = 2.5, 6.5
# STEP 2 (architectural review 2026-12-03, section 8): the coarse x is biased by 0.7-1.4 minimap px, with a sign and
# size that differ per map (measured: Ant Tunnel I, FSoE, Monkey Swamp I), while platform ends have zero tolerance in
# locate(). A character KNOWN to stand on a platform (Controller stance) is therefore tested against that platform's
# floor with the ends extended by END_TOL (stand_fit). locate() itself is unchanged.
END_TOL = 1.5
HIST, MIN_N, MODE_SHARE = 300, 20, 0.3
CONFIRM_POSITIONS = 3                 # other positions that confirm a start height (= the controller's confirm_frames)
VOTES = 5
# REGISTRATION CONTINUITY (M3-G run 1, The Forest South of Ellinia, 2026-11-30): at some character positions the
# confirmation score dips just below FLOOR_OK while the registration is unchanged; the pause then froze the character
# and the score forever (116 frames). Measured on the recordings: every temporary dip kept the SAME offset as the last
# confirmed one, scored 0.765-0.80 and lasted <= 2.9 s while moving; genuine failures change the offset (old FSoE
# recording: 0.55-0.62) or come from another map (best 0.20-0.79 with the floor-on-edge share, but not at the same
# offset; with the art-peak confirmation below, wrong maps score <= FLOOR_OK * 0.057 / ART_MARGIN_OK ~= 0.30 and every
# frame of two lab videos registered against another map scored < CARRY_MIN_FE, I1 2026-12-01). A frame is carried over
# only if its offset equals the last CONFIRMED one, its score is >= CARRY_MIN_FE and the last genuine confirmation is at
# most CARRY_S old - never indefinitely. Carried frames do not refine the marker height. Generic, no map values.
CARRY_S, CARRY_MIN_FE = 5.0, 0.70
# ART-PEAK CONFIRMATION (2026-11-30, poc_readiness/REGISTRATION_METRIC_FINDINGS.md): the floor-on-edge share rejected the
# correct alignment on a translucent minimap (its pass mark is the 85th percentile of the whole crop, which the game scene
# behind the minimap moves: FSoE ground 0.85 -> 0.73, alignment unchanged) and favours the row below the walking surface.
# The colour-art correlation peaked at the same offset in every recorded FSoE frame and separates maps: its margin over the
# four one-pixel neighbours was 0.25-0.36 at the correct alignment (Mushroom Garden, Ant Tunnel I, FSoE incl. cluttered
# backgrounds) and <= 0.057 for every wrong catalog map. ART_MARGIN_OK is PROVISIONAL: inside that measured gap, supported
# by the current evidence, not a universally proven value. Generic, no map values.
ART_MARGIN_OK = 0.15
# CLASSIC CONFIRMATION (0.1.7, owner-approved 2026-12-14; poc_out/v017_classic_compat/REGISTRATION_ROOT_CAUSE.md and
# README section 13): the Classic client draws its minimap with a smoother horizontal fine structure than the catalog art
# (and than Cosmic). The art peak is at the correct offset on every recorded Classic crop, but its margin over the x
# neighbours is only 0.083-0.101, so ART_MARGIN_OK never confirms. A lower art limit alone does not separate maps on
# Classic: a wrong map (105040305) has a margin of about 0.13 there, but its floors do not fit. So, for the CLASSIC
# client ONLY, a peak also confirms when BOTH hold at that peak:
#   - art margin >= CLASSIC_ART_MARGIN_OK;
#   - geometry.floor_on_edge >= FLOOR_OK.
# The correct maps measured margin 0.083-0.101 and floor_on_edge 0.855-0.944 on all 90 recorded crops.
# Cosmic and an unidentified client (client None) keep the rule above exactly; nothing else changes (search, tracking,
# votes, carry-over). PROVISIONAL: measured on 2 Classic maps, 3 recordings, one character and one client build only.
# To be re-validated on more diverse Classic recordings before it is relied on. Generic, no map values.
# 0.068 (owner, 2026-12-14; was 0.06): the middle of the measured gap. The highest wrong-map margin with
# floor_on_edge >= FLOOR_OK was 0.0574; the lowest right-map margin was 0.0785. The stored scores give the same
# right-map confirmations at 0.068 as at 0.06, and a higher limit can only remove confirmations.
CLASSIC_ART_MARGIN_OK = 0.068
CLASSIC_RULE_CLIENTS = ("classic",)
# CLASSIC FLOOR DIP (0.1.7 latency, 2026-12-14; evidence poc_out/v017_classic_latency/: rc_seq_fsoe.json, ab_seq*.json,
# t5after_*.json): while the Classic minimap scrolls, its floor check dips below FLOOR_OK on some frames (FSoE:
# floor_on_edge 0.665-0.798 on 11 of 118 frames) while the art peak stays at the correct offset with a passing margin
# (0.087-0.101). Each such frame used to run a full search in the decision tick (~350 ms) that ended at the same
# unconfirmed peak, and the next confirmable frame ran another one (the tracking anchor had been dropped).
# For CLASSIC_RULE_CLIENTS only, a "floor dip" (a peak that passes the Classic
# art criterion but not the floor check) becomes the local-tracking anchor instead, without a full search, for at most
# CARRY_S after the provider's last genuine confirmation. Nothing is confirmed by it: the dip stays unconfirmed, and a
# confirmation still needs the complete rule on its own frame. A provider that never confirmed (a wrong map) never
# anchors, so it behaves exactly as before. Cosmic and an unidentified client: unchanged.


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
        confirmed offset (~20 ms) before a full coarse-to-fine search (was a full 0.6-0.7 s search per scroll step).
    2026-11-30 (REGISTRATION_METRIC_FINDINGS.md): the final offset is the colour-art peak within +-1 x / +-2 y of the edge
    search's candidate, and it is confirmed by that peak's margin over its four one-pixel neighbours (ART_MARGIN_OK),
    replacing the floor-on-edge share. The returned confidence keeps the localizer's contract unchanged:
    confidence = FLOOR_OK * margin / ART_MARGIN_OK (capped at 1), i.e. >= FLOOR_OK exactly when the margin reaches
    ART_MARGIN_OK; the carry-over (>= CARRY_MIN_FE) then needs a margin >= 0.131 (wrong maps measured <= 0.057).
    2026-12-04 (REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md): a FULL search whose edge winner scores below CARRY_MIN_FE also
    gives the other distinct coarse regions (geometry.register regions=True) the same art_x step and art-peak
    confirmation; a confirmed alternative is used only when all confirmed alternatives name one offset. When none of
    them confirms, the distinct peaks of the art correlation itself over the same search range (geometry.art_candidates)
    are the candidates, with the same confirmation and the same one-offset rule. Thresholds, the vote / tracking paths
    and every result with a winner >= CARRY_MIN_FE are unchanged.
    0.1.7: `client` = the identified game client of the frames (msbot.client: "cosmic" / "classic"), None = not
    identified. Only CLASSIC_RULE_CLIENTS add the PROVISIONAL Classic confirmation (CLASSIC_ART_MARGIN_OK + floor_on_edge,
    see the constants); its confidence is then FLOOR_OK. None and "cosmic" are today's provider exactly.
    0.1.7 latency: Classic floor dips anchor the local tracking for at most CARRY_S (CLASSIC FLOOR DIP, see the
    constants); `clock` = the time source of that bound (time.monotonic)."""

    ART_X, TRACK, STEP = 3, 8, 2

    def __init__(self, json_path, png_path, client=None, clock=time.monotonic):
        from ..geometry import art_candidates, art_corr, art_x_peak, floor_on_edge, load_files, register
        self._art, self._reg, self._art_x, self._art_cands = art_corr, register, art_x_peak, art_candidates
        self._fe, self.client = floor_on_edge, client
        self.geo = load_files(str(json_path), str(png_path)); self.votes = Counter(); self.registrations = 0
        self.last = None                                  # last confirmed offset (local tracking while scrolling) or,
        #                                                   Classic only, a floor dip's offset (CLASSIC FLOOR DIP)
        self.clock, self.confirmed_t, self._dips = clock, None, set()   # last genuine confirmation; this frame's dips

    def _peak(self, crop, dx0, dy0, rx=1, ry=2):
        """(dx, dy, confidence): the colour-art peak within +-rx / +-ry of a candidate and its margin over the four
        one-pixel neighbours (a unique sharp peak occurs only at the correct alignment of the correct map)."""
        memo = {}

        def art(dx, dy):
            if (dx, dy) not in memo:
                v = self._art(crop, self.geo, dx, dy); memo[(dx, dy)] = -1.0 if v is None else v
            return memo[(dx, dy)]
        dx, dy = max(((x, y) for y in range(dy0 - ry, dy0 + ry + 1) for x in range(dx0 - rx, dx0 + rx + 1)),
                     key=lambda o: art(*o))
        margin = art(dx, dy) - max(art(dx - 1, dy), art(dx + 1, dy), art(dx, dy - 1), art(dx, dy + 1))
        conf = round(max(0.0, min(1.0, FLOOR_OK * margin / ART_MARGIN_OK)), 6)
        if conf < FLOOR_OK and self.client in CLASSIC_RULE_CLIENTS and margin >= CLASSIC_ART_MARGIN_OK:
            if self._fe(crop, self.geo, dx, dy) >= FLOOR_OK:
                conf = FLOOR_OK                           # Classic only: both conditions at this peak (see the constants)
            else:
                self._dips.add((dx, dy))                  # Classic only: a floor dip at this peak (CLASSIC FLOOR DIP)
        return dx, dy, conf

    def _confirmed(self, crop, dx, dy, rx=1, ry=2):
        dx, dy, conf = self._peak(crop, dx, dy, rx, ry)
        if conf >= FLOOR_OK:
            self.votes[(dx, dy)] += 1; self.last = (dx, dy); self.confirmed_t = self.clock()
        return dx, dy, conf

    def _dip_anchor(self, dx, dy):
        """CLASSIC FLOOR DIP: True, and (dx, dy) becomes the local-tracking anchor, when this frame's peak at (dx, dy)
        was a Classic floor dip and the last genuine confirmation is at most CARRY_S old. Never for another client
        (no dip is recorded) and never before a first confirmation. Confirms nothing."""
        if (dx, dy) in self._dips and self.confirmed_t is not None and self.clock() - self.confirmed_t <= CARRY_S:
            self.last = (dx, dy)
            return True
        return False

    def __call__(self, crop):
        if crop is None or crop.size == 0:
            return None
        self._dips.clear()
        if self.votes and self.votes.most_common(1)[0][1] >= VOTES:
            off = self.votes.most_common(1)[0][0]
            dx, dy, conf = self._peak(crop, *off, rx=0, ry=0)                  # cheap re-check: still the sharp peak?
            if conf >= FLOOR_OK:
                self.confirmed_t = self.clock()
                return dx, dy, conf
            self.votes.clear()
        if self.last is not None:                         # scrolled a little: track locally first
            lx, ly = self.last
            _, dx, dy = self._reg(crop, self.geo, dxs=range(lx - self.TRACK, lx + self.TRACK + 1),
                                  dys=range(ly - self.TRACK, ly + self.TRACK + 1), art_x=self.ART_X)
            dx, dy, fe = self._confirmed(crop, dx, dy)
            if fe >= FLOOR_OK:
                return dx, dy, fe
            if self._dip_anchor(dx, dy):                  # Classic floor dip near the anchor: no full search
                return dx, dy, fe
            self.last = None
        cands = self._reg(crop, self.geo, sized=True, step=self.STEP, art_x=self.ART_X, regions=True)
        self.registrations += 1
        dx, dy, conf = self._peak(crop, *cands[0][1:])                 # today's single edge winner, unchanged
        if conf < CARRY_MIN_FE:
            # 2026-12-04 (REGISTRATION_SPAWN_TIE_DIAGNOSTIC.md): the edge correlation can tie between two map positions
            # (MS1 spawn: gap 0.000-0.002). The winner is only confirmed around itself, so the true region, which the art
            # confirms at 1.0, was never checked. The other distinct coarse regions now get the SAME art steps and
            # confirmation (ART_MARGIN_OK unchanged). Fail-closed: only when the winner is below the carry-over level
            # (a 0.70-0.80 winner stays exactly as before for the registration continuity), and only when every
            # confirmed alternative names ONE offset (two different confirmed offsets = ambiguous -> the old result).
            alts = [p for c in cands[1:]
                    if (p := self._peak(crop, self._art_x(crop, self.geo, c[1], c[2], self.ART_X), c[2]))[2] >= FLOOR_OK]
            if not alts:
                # Second stage, same rules: on some translucent minimaps the edge correlation is not discriminative at
                # all (MS1: the true region ranked 13th-34th of the edge grid, outside every region above, while the art
                # peaked there at 0.83-0.89). The distinct art-correlation peaks over the same search range (the edge
                # search's overlap rule) become the candidates, confirmed by the SAME art-peak confirmation.
                alts = [p for c in self._art_cands(crop, self.geo, step=self.STEP)
                        if (p := self._peak(crop, c[1], c[2]))[2] >= FLOOR_OK]
            if len({a[:2] for a in alts}) == 1:
                dx, dy, conf = max(alts, key=lambda o: o[2])
        if conf >= FLOOR_OK:
            self.votes[(dx, dy)] += 1; self.last = (dx, dy); self.confirmed_t = self.clock()
        else:
            self._dip_anchor(dx, dy)                      # Classic floor dip: the next frame tracks around it
        return dx, dy, conf


def reference_marker(obs, image, reg, off, cfg=None):
    """Smart Patrol's marker on one frame (2026-12-01, MARKER_ALTERNATIVES_REPORT.md). With a CONFIRMED registration
    (off[2] >= FLOOR_OK) of the map's catalog art on this frame's minimap, the marker comes from find_marker_ref: the
    map's own art left out, the unchanged rules, the engine's marker of the same frame as the continuity hint and the
    engine's marker style. That result is authoritative, also when it finds no marker (the engine may have taken map
    art for it). Without a confirmed reference (no registration, below FLOOR_OK, no minimap, no overlap) the
    observation is returned UNCHANGED. Stateless. reg: the RegistrationOffset that produced `off`; cfg: the profile's
    MinimapConfig (default values if None)."""
    if obs is None or off is None or off[2] < FLOOR_OK or obs.minimap is None or image is None:
        return obs
    x1, y1, x2, y2 = (int(v) for v in obs.minimap.rect)
    crop = image[y1:y2, x1:x2]
    if crop.size == 0:
        return obs
    r = find_marker_ref(crop, reg.geo["art"], off[:2], cfg or MinimapConfig(), obs.marker, obs.minimap.marker_style)
    if r is None:
        return obs
    return replace(obs, marker=r[0], marker_status=r[1], marker_detail=r[2])


class Localizer:
    def __init__(self, geojson):
        self.j = geojson; self.g = GG.build(geojson)
        self.links = {r["i"] for r in self.g["ropes"] if r["top_state"] == r["bottom_state"] == "attached"}
        self.gaps = deque(maxlen=HIST)
        self.sample_t = None                  # M1: when the last marker-height sample was taken (the owner of calibration
        #                                       progress; the controller's start-up wait reads it)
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

    def calibration_floor(self, gx, gy):
        """L2: the floor a standing calibration sample measures here - the NEAREST floor below whose gap lies in the
        measured marker-height band CAL_MIN..CAL_MAX (a floor piece just under the marker is not what it stands on),
        or None. One rule for the calibration (locate) and the start-up step (Controller._calibratable)."""
        return next((f for f in self.floors_below(gx, gy) if CAL_MIN <= f[0] <= CAL_MAX), None)

    def floors_in_pixel(self, gx, gy):
        """[(gap, platform), ...] of the floors below the marker PIXEL, over its x extent [gx - 0.5, gx + 0.5]. The
        marker is drawn on whole minimap pixels, so the true position lies anywhere in that pixel: on a steep slope the
        floor height changes across it, and at a platform's stored end a character standing on the end can read just
        past it (no floor under the centre). One rule for floors_at_height and the controller's stance judge (M1)."""
        return [f for x in (gx - 0.5, gx, gx + 0.5) for f in self.floors_below(x, gy)]

    def floors_at_height(self, gx, gy, h):
        """L2: {platform: smallest |gap - h|} over the marker pixel's x extent [gx - 0.5, gx + 0.5]. The marker is drawn
        on whole minimap pixels, so the true position lies anywhere in that pixel; on a steep slope (FSoE platform 14
        beside ladder rope 2: ~45 degrees) the floor height changes by up to 0.5 px across it, which pushed a STANDING
        character's gap 1.51 px from the height - just outside BAND - for one frame ('between surfaces': the bot paused
        exactly where the ladder covers the character's head, T2 and L1 live). On level floors this equals the centre."""
        best = {}
        for g, p in self.floors_in_pixel(gx, gy):
            d = abs(g - h)
            if p not in best or d < best[p]:
                best[p] = d
        return best

    def stand_fit(self, p, gx, gy, h, tol=END_TOL):
        """Step 2: how well 'standing on platform p' explains this marker - the smallest |gap - h| over p's floors whose
        x span, extended by tol at both ends, contains gx (the floor height taken at the span's nearest point); None if
        no floor of p is that close in x. A candidate test for a stance the controller already holds, never a label."""
        best = None
        for i, (a, b, c, d) in enumerate(self.j["floors"]):
            if a == c or self.g["platform_of"][i] != p:
                continue
            lo, hi = (a, c) if a < c else (c, a)
            if not lo - tol <= gx <= hi + tol:
                continue
            x = min(max(gx, lo), hi)
            e = abs((b + (d - b) * (x - a) / (c - a)) - gy - h)
            best = e if best is None else min(best, e)
        return best

    def samples_here(self, gx, gy, standing=False):
        """the calibration's sample rule at a map position: a floor in the marker-height band below (calibration_floor),
        and no rope zone there unless the controller's stance says the character stands (a quantized marker can fall
        just outside a rope end; such a frame cannot teach the standing height, even when it cannot establish a grab).
        ONE rule: locate samples by it, and the controller's start-up recovery waits while it holds (M1 completion: on
        the tick a walk's result sets the stance, locate has already run; the next tick samples). locate also needs a
        registration not merely carried, sample=True and the established height's tolerance: the start-up wait asks
        only where those hold (a confirmed registration, not LOCATED, no height yet)."""
        return self.calibration_floor(gx, gy) is not None and (standing or not self.near_rope(gx, gy))

    def near_rope(self, gx, gy):
        """a rope within ROPE_X whose span reaches this height (half a marker pixel beyond its bottom, 6.5 above its
        top: a quantized marker can fall just outside a rope end)"""
        return any(abs(gx - q["x"]) <= ROPE_X and q["top"] - 6.5 <= gy <= q["bottom"] + 0.5 for q in self.g["ropes"])

    def locate(self, marker, offset, prefer=None, now=None, sample=True, standing=False):
        """prefer: the platform the character is on now - kept when several floors are at marker height
        (overlapping floor chains, e.g. FSoE); otherwise the longest of them. now: monotonic s; only with it can a
        temporary confidence dip be carried over (CARRY_S); without it (recorders, replays) the strict rule applies.
        sample=False (P-10 option (b), a LOCATED tick): the reading is classified as usual, but it never becomes a
        marker-height sample.
        standing=True (M1, start-up only): the CONTROLLER's evidence that the character stands (its stance 'standing,
        surface not yet known': a walk that moved and settled; the controller passes it only before the height is
        established). A standing character cannot hang, so a rope zone no longer blocks the calibration sample there,
        and a reading at a rope is 'calibrating marker height', not ROPE. No constant changes; nothing changes once the
        height is established."""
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
            return Loc("UNCERTAIN", reason=f"registration not confirmed (score {fe:.2f})", offset=(dx, dy))
        gx, gy = marker[0] - dx, marker[1] - dy
        below = self.floors_below(gx, gy); best = below[0] if below else None
        nearby = [q for q in self.g["ropes"] if abs(gx - q["x"]) <= ROPE_X]
        rope = [q for q in nearby if q["top"] - 6 <= gy <= q["bottom"]]
        h0 = self.height()
        # Once the height is established, only samples inside its own estimator tolerance (the 0.5 px 'inside' of
        # height()) may refine it. M2-V run 2 (Ant Tunnel I): 4 s standing where the frozen floor is 1.5 px off, after a
        # knock-back, replaced the height 4.16 -> 2.62 and every later position was wrong (a completed ladder descent
        # read 'stuck on the ladder'); on The Forest South of Ellinia floors 1 px off made it wander 4.61 -> 5.65.
        # Unexplained or off-floor observations must not corrupt an established calibration; they are still
        # classified with BAND as before.
        cal = self.calibration_floor(gx, gy)                 # L2: the floor a standing sample measures (band)
        ok = self.samples_here(gx, gy, standing) and not carried and sample
        pos = (int(gx // 1), int(gy // 1))
        if ok and (h0 is None or abs(cal[0] - h0) <= 0.5):
            self.gaps.append(cal[0])
            if now is not None:
                self.sample_t = now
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
            if pos != start and abs(cal[0] - h0) <= BAND:
                seen[pos] = cal[0]
                if len(seen) >= CONFIRM_POSITIONS:
                    m = statistics.median([h0] + list(seen.values()))
                    if abs(m - h0) > 0.5:
                        self.gaps = deque([m] * MIN_N, maxlen=HIST)
                    self._start = None
        h = self.height()
        kw = dict(offset=(dx, dy), height=None if h is None else round(h, 2))
        on = ({p for p, d in self.floors_at_height(gx, gy, h).items() if d <= BAND}   # L2: the marker pixel's x extent
              if h is not None else set())
        if on:          # floors at marker height (a tiny floor piece just above it - HHG II boxes - is skipped)
            p = prefer if prefer in on else max(on, key=lambda q: (self.g["platform_len"][q], -q))
            return Loc("PLATFORM", platform=p, x=gx, reason="registration carried over" if carried else "", **kw)
        if rope and not (standing and h is None):
            q = min(rope, key=lambda q: abs(gx - q["x"]))
            return Loc("ROPE", rope=q["i"], y=gy, verified_link=q["i"] in self.links,
                       reason="registration carried over" if carried else "", **kw)
        if h is None and best is not None:
            return Loc("UNCERTAIN", reason="calibrating marker height", x=gx, y=gy, **kw)
        return Loc("UNCERTAIN", reason="between surfaces (jump / fall?)" if best else "no surface below", x=gx, y=gy, **kw)
