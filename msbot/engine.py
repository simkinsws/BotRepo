"""PerceptionEngine (pure: Frame -> Observation) and VisionWorker (background thread: capture -> perception ->
overlay; the UI reads the newest result and never waits).

Cache rule: monster matching runs at most every `monster_interval_s`. Between runs the Observation carries the last
list with monsters_fresh=False, the frame id it came from and its age. Anything that invalidates it (invalid
capture, profile change, error) clears it instead of keeping an old target alive."""
import logging
import threading
import time
from dataclasses import dataclass, replace

import statistics
from collections import deque

from . import client as game_client
from .observation import CaptureStatus, MinimapObs, MonsterObs, Observation, PlayerObs, Status
from .perception.character import TRACK_R, detect_character
from .perception.minimap import MinimapLock, find_marker
from .perception.map_learn import BarHeightLearner, MapScaleMeter
from .perception.monster_bar import find_bars
from .perception.monsters import detect_monsters, merge_species
from .perception.vitals import bar_percent
from .config import LEGACY_CLIENT, UNKNOWN_MAP_ID, character_key, for_client, monster_key
from .perception.name_tag import centre as name_centre, find_name
from .scheduler import LookScheduler
from .diag_record import DiagRecorder
from . import release

log = logging.getLogger("msbot.engine")
LOCAL_HINT_S = 0.5             # (kept for reference) original hint age
MARKER_HINT_S = 1.0            # last accepted minimap marker is a continuity hint this long
TRACK_HINT_S = 1.5             # last fresh character position is a tracking hint this long (blink after a hit)
TRACK_GROW_PX_S = 60.0         # tracking radius grows by this per second of hint age (knockback measured <= ~50 px)
TRACK_R_MAX = 100.0
CHAR_FULL_EVERY_S = 0.5        # lost character: full-frame search at most this often (live cost ~96 ms) ...
CHAR_FULL_MAX_S = 1.0          # ... skipped on monster-search frames, but never postponed longer than this
PARTIAL_MAX_S = 5.0            # L1: partial-occlusion head tracking only this long after the last DIRECT head match
MAX_CACHE_S = 0.5              # hard upper bound on the age of a cached monster list
NAME_WIN_X, NAME_WIN_UP, NAME_WIN_DOWN = 120, 30, 60   # name search window under a directly matched head
# INV-78: samples per facing for the body position's name offsets (Engine._body). The name step's own 30 (_name_dx)
# follows attack and jump poses closely; for the position correction a median over 30 was off by up to 16 px in combat,
# over 90 by at most 2.8 px (poc_out/inv78_calibration/rolling_check.py, two V3 lab videos, two head crops).
POS_DX_N = 90
NAME_AGREE_PX = 40           # name-derived and tracked head positions further apart than this: trust the name
STATS_EVERY_S = 5.0            # MONSTER_STATS / VISION_STATS diagnostic log line period (vision worker)
VISION_STATS_MAX = 1024        # VISION_STATS: per-frame samples kept per window (30 fps x 5 s = 150): bounded RAM
IDLE_FPS = 5.0                 # D1 (user, 2026-12-08): the worker's rate while only displays use its frames
COARSE_CHECK_EVERY = 10        # the fast monster search is compared with the full search on run 0, 10, 20, ...


MON_BAND_UP = 170           # monster search rows: character feet - 170 ... (templates sit <= 44+10 px above
MON_BAND_DOWN = 100         # ... feet + 100       the feet; slopes allow 70 px)
BAR_SEARCH_X = 300          # px left/right of the character searched for monster HP bars
BAR_SEARCH_UP = 140         # from feet-140 ...
BAR_SEARCH_DOWN = 10        # ... to feet-10 (bars of same-platform monsters: top ~80 px above their feet)
BAR_FEET_OFFSET = 80        # bar top -> monster feet: live run 2026-11-22 10:59, 93 bar/stump pairs, median 80 (74-83).
                            # (37 came from an old recording with outdated monster feet offsets - wrong)


def _new_mon_stats():
    return {"searches": 0, "with_monster": 0, "boxes": 0, "searched": {}, "found": {}}


def format_monster_stats(s, frames, seconds):
    looks = lambda d: ", ".join(f"{k}:{v}" for k, v in sorted(d.items(), key=lambda kv: -kv[1])) or "-"
    return (f"MONSTER_STATS last {seconds:.1f}s: frames {frames}, searches {s['searches']} "
            f"({s['with_monster']} with >=1 monster), boxes {s['boxes']}; found [{looks(s['found'])}]; "
            f"searched [{looks(s['searched'])}]")


def _ms_q(v):
    """median / p95 / max (ms, rounded) of a list of milliseconds; None when empty."""
    if not v:
        return None
    v = sorted(v)
    return dict(median=round(statistics.median(v), 2), p95=round(v[p95_rank(len(v))], 2), max=round(v[-1], 2))


def p95_rank(n):
    """The index of the p95 sample in n sorted samples (n >= 1): int(0.95 (n - 1)), except n = 2, where that formula
    gives the SMALLER sample (below the median); there it is the larger one. Every other n is unchanged."""
    return 1 if n == 2 else int(0.95 * (n - 1))


def format_vision_stats(s):
    """The VISION_STATS log line of one window (VisionWorker.stats())."""
    part = lambda k: "-" if s[k] is None else f"{s[k]['median']:.1f} / {s[k]['p95']:.1f} / {s[k]['max']:.1f}"  # noqa: E731
    return (f"VISION_STATS last {s['seconds']:.1f}s: frames {s['frames']} ({s['fps']:.1f} fps), worker busy "
            f"{s['busy_share'] * 100:.0f} %; ms median / p95 / max: grab {part('grab_ms')}, process "
            f"{part('process_ms')}, draw {part('draw_ms')} ({s['draws']} drawn)")


class PerceptionEngine:
    def __init__(self, profile, clock=time.monotonic):
        self.clock = clock
        self._profile = profile
        self._mon = None                # (frame_id, t, monsters, status, detail) of the last matching run
        # R-B8 diagnostic mode (lab, display only) turns the ENGINE's monster search off so that only one monster
        # recognition runs. Everything else (character, HP, minimap, guards) is unchanged. Default: on.
        self.monster_search = True
        self.profiler = None              # lab sessions: a msbot.stage_profile.StageProfiler (measurement only)
        self._mm_lock = MinimapLock(log)  # stable auto minimap rectangle (locked, verified every frame)
        self._pending = None            # profile handed over by the UI thread, applied at the start of a frame
        self._last_player = None        # (x, y, t) of the last FRESH character detection (search hint only)
        self._fresh = None              # same, but NOT cleared by a miss: tracking hint while the character blinks
        self._last_marker = None        # (pos, t) of the last accepted minimap marker (continuity between blobs)
        self._char_full_t = -1e9        # time of the last full-frame character search (throttled while lost)
        self._head_t = -1e9             # L1: time of the last DIRECT head match (partial-occlusion tracking is bounded)
        self.coarse_ok = True           # fast monster search allowed until a check shows it missed something
        self._mon_runs = 0
        self.scale_meter = MapScaleMeter()     # per-map values learned while running (read by the UI)
        self.scale_learning = True             # D1 review m5: False while the worker runs at IDLE_FPS (the meter's
                                               # frame-to-frame method is validated at the full rate and, C1, at the
                                               # 10 fps run rate: both learn)
        self.bar_learner = BarHeightLearner()
        self.scheduler = LookScheduler()       # unknown map only: active looks + K rotating looks per search
        self.mon_stats = _new_mon_stats()      # diagnostics only (take_monster_stats); never used for decisions
        self._name_dx = {"left": deque(maxlen=30), "right": deque(maxlen=30)}   # name - head x, per facing (learned)
        self._name_dy = deque(maxlen=30)                                           # name - feet y (learned)
        self._pos_dx = {"left": deque(maxlen=POS_DX_N), "right": deque(maxlen=POS_DX_N)}   # INV-78 (_body)
        # D46 option B (Cosmic lab only, read-only Practice): library fallback on KNOWN maps. None = off (Classic).
        self._lab_fallback = None; self.fallback_enabled = True; self._combined = (None, None, None)
        self._last_facing = None

    @property
    def profile(self):
        return self._profile

    def set_profile(self, profile):
        """Thread-safe hand-over: applied at the start of the next frame (never in the middle of one); detections
        made with the old profile are discarded."""
        self._pending = profile

    def process(self, frame):
        if self._pending is not None:
            self._profile, self._pending = self._pending, None
            self._mon = None; self._mm_lock.reset(); self._last_player = None; self._char_full_t = -1e9
            self._fresh = None; self._head_t = -1e9
            self.scheduler.reset(); self._name_dx = {"left": deque(maxlen=30), "right": deque(maxlen=30)}
            self._name_dy = deque(maxlen=30); self._last_facing = None
            self._pos_dx = {"left": deque(maxlen=POS_DX_N), "right": deque(maxlen=POS_DX_N)}
            self.coarse_ok, self._mon_runs = True, 0
            self.scale_meter.reset(); self.bar_learner = BarHeightLearner()     # another profile = another map
            self._last_marker = None
        p = self._for_client(frame)
        base = dict(frame_id=frame.frame_id, t=frame.t, capture=frame.status, capture_detail=frame.detail,
                    foreground=frame.foreground)
        if not frame.ok:
            self._mon = None; self._last_player = None; self._char_full_t = -1e9; self._fresh = None
            return Observation(**base, frame_size=(0, 0) if frame.image is None else frame.image.shape[1::-1],
                               player_detail="capture not usable", monsters_detail="capture not usable")
        img = frame.image
        out, tm = dict(base, frame_size=(img.shape[1], img.shape[0])), {}

        prof = self.profiler

        def run(name, fn):
            t0 = time.perf_counter(); tok = prof.start() if prof is not None else None
            try:
                return fn()
            except Exception as e:                              # one broken detector never stops the others
                log.exception("%s failed", name)
                return e
            finally:
                tm[name] = round((time.perf_counter() - t0) * 1000, 2)
                if tok is not None:
                    prof.stop("perception: " + name, tok)

        # live 10:07 (Gate C): after a hit the character blinks; ONE frame below the tracking threshold used to drop
        # the hint, and the strict full-frame search then failed for the whole blink (0.3-2 s, recorded) -> PAUSED.
        # The last fresh position stays a hint for TRACK_HINT_S; the tracking radius grows with its age (knockback).
        fr = self._fresh
        age = frame.t - fr[2] if fr else None
        near = fr[:2] if fr and age <= TRACK_HINT_S else None
        track_r = min(TRACK_R + TRACK_GROW_PX_S * age, TRACK_R_MAX) if near is not None else TRACK_R
        since_full = frame.t - self._char_full_t
        # L1: a partly covered head (a map object drawn in front of it) may be tracked by one template half, near the
        # last position, for at most PARTIAL_MAX_S after the last DIRECT head match - never indefinitely
        partial = near is not None and frame.t - self._head_t <= PARTIAL_MAX_S
        # L1b: a head covered across the face, within the same bound, only with name-tag offsets LEARNED this session
        name_off = self._learned_name_offsets() if partial else None
        mon_due = self.monster_search and (self._mon is None or frame.t - self._mon[1] >= p.monster_interval_s)
        lost = self._last_player is None                 # throttle only when the LAST search failed, not merely
        throttled = lost and (since_full < CHAR_FULL_EVERY_S or (mon_due and since_full < CHAR_FULL_MAX_S))
        if throttled and near is not None:
            # full search throttled, but a recent position exists: cheap local search + tracking only
            r = run("character", lambda: detect_character(img, p, near, allow_full=False, track_r=track_r,
                                                          partial=partial, name_off=name_off))
            out.update(_split(r, "player"))
        elif throttled:                                                                               # old hint
            # character lost: the expensive full-frame search runs at most once per interval (live: ~96 ms each);
            # frames in between report NOT_FOUND explicitly and never a position
            out.update(player=None, player_status=Status.NOT_FOUND,
                       player_detail="not found recently; full-frame search throttled (runs every "
                                     f"{CHAR_FULL_EVERY_S}s, never together with the monster search)")
            tm["character"] = 0.0
        else:
            if near is None:
                self._char_full_t = frame.t
            r = run("character", lambda: detect_character(img, p, near, track_r=track_r, partial=partial,
                                                          name_off=name_off))
            out.update(_split(r, "player"))
            if out["player"] is None and near is not None:
                self._char_full_t = frame.t              # the local miss already fell back to a full search
        if p.template(character_key("name")) is not None:              # optional name-tag reference
            r = run("name", lambda: self._name_step(img, p, out))
            if isinstance(r, Exception):
                out["player_source"] = self._source(out)
        else:
            out["player_source"] = self._source(out)
        pl = out.get("player")
        if pl is not None:
            bx, out["body_source"] = self._body(out)
            if bx is not None:
                out["player"] = replace(pl, body_x=round(bx, 1))     # identity (x, box, facing) unchanged
        if pl is not None and out.get("player_source") == "head":
            self._head_t = frame.t                       # a DIRECT head match (not tracked, not from the name tag)
        self._last_player = (pl.x, (pl.box[1] + pl.box[3]) / 2, frame.t) if pl is not None else None
        if pl is not None:
            self._fresh = self._last_player
        raw_bars = []
        if pl is not None and p.monsters:
            # every frame, only around the character (Gate C: the monster being hit is often not template-matched)
            offs = self.bar_offsets()
            up = max(BAR_SEARCH_UP, max(offs) + 60)
            r = run("monster_bars", lambda: find_bars(img, (pl.x - BAR_SEARCH_X, pl.feet_y - up,
                                                            pl.x + BAR_SEARCH_X, pl.feet_y - BAR_SEARCH_DOWN)))
            if not isinstance(r, Exception):
                raw_bars = [(cx, ty) for cx, ty, w in r]
                # which monster type a lone bar belongs to is unknown: the bar height that puts it on the
                # character's ground is used (only same-ground monsters can be targets; others fail the dy checks)
                out["monster_bars"] = tuple(
                    MonsterObs(name="HP bar", x=float(cx), feet_y=float(ty + min(offs, key=lambda k: abs(ty + k - pl.feet_y))),
                               box=(int(cx - w / 2), ty, int(cx + w / 2), ty + 10), confidence=1.0, facing="left")
                    for cx, ty, w in r)

        now = frame.t
        due = self._mon is None or now - self._mon[1] >= p.monster_interval_s
        if not self.monster_search:                       # R-B8 diagnostic mode: no engine monster search at all
            self._mon = None; due = False
            out.update(monsters=(), monsters_status=Status.SKIPPED,
                       monsters_detail="engine monster search off (R-B8 diagnostics, display only)")
        if due:
            band = None
            if pl is not None:
                # live 10:59: the full-screen monster search took 148 ms median (460 max) -> ~5 decisions/s and frames
                # 450 ms old. Only monsters on the character's ground can be targets: search a band around its feet
                band = (max(0, int(pl.feet_y - self._band_up(p))), min(img.shape[0], int(pl.feet_y + MON_BAND_DOWN)))
            if p.name == UNKNOWN_MAP_ID:                # whole library: scheduled search (known maps: unchanged)
                sp = self.scheduler.select(p, now)
                r = run("monsters", lambda: self._monsters(img, sp, band))
                if not isinstance(r, Exception):
                    self.scheduler.seen(r[0], now)               # look names (before any merge) drive the rotation
                    self._count_monsters(sp, r[0])
                    if release.lab_mode():                       # Cosmic lab: generic "monster" (D36/D42); Classic unchanged
                        r = (tuple(merge_species(r[0])),) + tuple(r[1:])
            elif self._lab_fallback is not None and self.fallback_enabled:
                cp, always = self._with_fallback(p)       # pack looks every search + K rotating library looks
                sp = self.scheduler.select(cp, now, always=always)
                r = run("monsters", lambda: self._monsters(img, sp, band))
                if not isinstance(r, Exception):
                    self.scheduler.seen(r[0], now)
                    self._count_monsters(sp, r[0])
            else:
                r = run("monsters", lambda: self._monsters(img, p, band))
                if not isinstance(r, Exception):
                    self._count_monsters(p, r[0])
            if isinstance(r, Exception):
                self._mon = None
                out.update(monsters=(), monsters_status=Status.ERROR, monsters_detail=f"{type(r).__name__}: {r}")
            else:
                self._mon = (frame.frame_id, now) + r
        if self._mon is not None and now - self._mon[1] > max(MAX_CACHE_S, 2 * p.monster_interval_s):
            self._mon = None                                  # defensive: never serve an old monster list
        if self._mon is not None:
            fid, t, mons, st, det = self._mon
            out.update(monsters=mons, monsters_status=st, monsters_detail=det, monsters_fresh=(fid == frame.frame_id),
                       monsters_frame_id=fid, monsters_age_s=round(now - t, 3))
            if fid == frame.frame_id and raw_bars:
                self.bar_learner.feed(raw_bars, mons)

        r = run("minimap", lambda: self._minimap(img, now, p.minimap))
        if isinstance(r, Exception):
            out.update(minimap_status=Status.ERROR, minimap_detail=f"{type(r).__name__}: {r}",
                       marker_status=Status.SKIPPED, marker_detail="minimap failed")
        else:
            out.update(r)
        mk = out.get("marker")
        run("map_scale", lambda: self.scale_meter.feed(
            frame.t, img if self.scale_learning and pl is not None and mk is not None else None,
            pl.x if pl is not None else None, pl.feet_y if pl is not None else None, mk[0] if mk is not None else None))
        for kind, rect in (("hp", p.vitals.hp_rect), ("mp", p.vitals.mp_rect)):
            r = run(kind, lambda: bar_percent(img, rect, kind, p.vitals.min_column_fraction))
            v, st, det = (None, Status.ERROR, f"{type(r).__name__}: {r}") if isinstance(r, Exception) else r
            out.update({kind: v, f"{kind}_status": st, f"{kind}_detail": det})
        out["timings_ms"] = tm
        return Observation(**out)

    def set_lab_fallback(self, library_profile):
        """D46 option B (Cosmic lab): library looks searched in rotation on known maps, in addition to the pack's own
        looks (always searched, own thresholds kept). Entries pixel-identical to a pack template are skipped; a name
        that clashes with a pack entry gets the prefix 'lib_'. Classic never calls this."""
        self._lab_fallback = library_profile; self._combined = (None, None, None)

    def _with_fallback(self, p):
        from .scheduler import look_of
        if self._combined[0] is p:
            return self._combined[1], self._combined[2]
        lib = self._lab_fallback
        own = [p.template(monster_key(m.name, "left")) for m in p.monsters]
        names = {m.name for m in p.monsters} | {m.group for m in p.monsters if m.group}
        extra, tpl = [], dict(p.templates)
        for m in lib.monsters:
            t = lib.template(monster_key(m.name, "left"))
            if t is None or any(o is not None and o.shape == t.shape and (o == t).all() for o in own):
                continue
            nm = m.name if m.name not in names else "lib_" + m.name
            gr = None if not m.group else (m.group if m.group not in names else "lib_" + m.group)
            extra.append(replace(m, name=nm, group=gr))
            for f in ("left", "right"):
                tpl[monster_key(nm, f)] = lib.template(monster_key(m.name, f))
        cp = replace(p, monsters=tuple(p.monsters) + tuple(extra), templates=tpl)
        always = {look_of(m) for m in p.monsters if m.enabled}
        self._combined = (p, cp, always)
        return cp, always

    def _learned_name_offsets(self):
        """{facing: (dx, dy)} name-tag centre minus (head x, feet y), the medians learned from DIRECT head matches
        this session (>= 3 each, as _name_step uses them); a facing not learned yet is left out (no profile default)."""
        if len(self._name_dy) < 3:
            return {}
        dy = statistics.median(self._name_dy)
        return {f: (statistics.median(d), dy) for f, d in self._name_dx.items() if len(d) >= 3}

    def _body(self, out):
        """INV-78: the character's PHYSICAL screen x for rope geometry, and its source; (None, "") when not known.
        The game draws the character mirrored around its position when it turns, and draws the name tag centred on that
        position, never mirrored. With dx[f] = name centre - head-template centre, learned per facing from DIRECT head
        matches: the head centre sits c = dx[f] - (dx[left] + dx[right]) / 2 left of the position (negative: right),
        for ANY head crop of a mirrored pair, so the position is head x + c ("mirror"). With one facing learned so far,
        the name-tag centre stands in for it ("name"; about 2 px off on the lab character). When the head is lost and
        the name tag supplied the character (player_source "name"), the same holds from the name centre. No threshold
        and no character value enters it; the head stays the identity reference."""
        pl = out.get("player")
        m = {f: statistics.median(d) for f, d in self._pos_dx.items() if len(d) >= 3}
        name_off = (m["left"] + m["right"]) / 2 if len(m) == 2 else None    # the name centre's offset from the axis
        if out.get("player_source") == "name" and out.get("name_box") is not None:
            nx = name_centre(out["name_box"])[0]
            return (nx - name_off, "mirror") if name_off is not None else (nx, "name")
        if name_off is not None:
            return pl.x + m[pl.facing] - name_off, "mirror"
        if pl.facing in m:
            return pl.x + m[pl.facing], "name"
        return None, ""

    @staticmethod
    def _source(out):
        if out.get("player") is None:
            return ""
        return "tracked" if "tracked" in (out.get("player_detail") or "") else "head"

    def _name_step(self, img, p, out):
        """Complementary name-tag evidence. A DIRECT head match is never changed (it only teaches the per-facing
        head-to-name offsets, which differ with facing and pose). The name supplies the position when the head is
        lost (rope, back view, flash) and overrides head TRACKING only when the two disagree clearly."""
        cfg = p.character
        head, det = out.get("player"), out.get("player_detail") or ""
        src = self._source(out)
        # head matched directly: the name is only looked for right under it (learning + debug box; cheap);
        # head lost or only tracked: the whole frame above the HUD
        rect = (head.x - NAME_WIN_X, head.feet_y - NAME_WIN_UP, head.x + NAME_WIN_X, head.feet_y + NAME_WIN_DOWN)             if src == "head" else None
        score, box = find_name(img, p.template(character_key("name")), rect=rect)
        out["name_score"], out["name_box"] = round(score, 3), box
        if src == "head":
            self._last_facing = head.facing
        if box is None or score < cfg.name_threshold:
            out["player_source"] = src
            return
        nx, ny = name_centre(box)
        if src == "head":
            self._name_dx[head.facing].append(nx - head.x); self._name_dy.append(ny - head.feet_y)
            self._pos_dx[head.facing].append(nx - head.x)
            out["player_source"] = src
            return
        facing = head.facing if head is not None else (self._last_facing or "left")
        dxs = self._name_dx[facing]
        dx = statistics.median(dxs) if len(dxs) >= 3 else cfg.name_dx
        dy = statistics.median(self._name_dy) if len(self._name_dy) >= 3 else cfg.name_dy
        x, feet = nx - dx, ny - dy
        if src == "tracked" and abs(x - head.x) <= NAME_AGREE_PX and abs(feet - head.feet_y) <= NAME_AGREE_PX:
            out["player_detail"] = det + f"; name tag agrees ({score:.2f})"
            out["player_source"] = src
            return
        t = p.template(character_key(facing))
        tw, th = (t.shape[1], t.shape[0]) if t is not None else (15, 15)
        top = feet - cfg.feet_offset
        why = "head not found" if head is None else f"head tracking disagreed at {head.x:.0f},{head.feet_y:.0f}"
        out.update(player=PlayerObs(x=x, feet_y=feet, box=(x - tw / 2, top, x + tw / 2, top + th),
                                    confidence=round(score, 4), facing=facing),
                   player_status=Status.OK, player_detail=f"from name tag {score:.2f} ({why})", player_source="name")

    def _count_monsters(self, searched, found):
        s = self.mon_stats
        s["searches"] += 1; s["with_monster"] += bool(found); s["boxes"] += len(found)
        for m in searched.monsters:
            if m.enabled:
                s["searched"][m.group or m.name] = s["searched"].get(m.group or m.name, 0) + 1
        for o in found:
            s["found"][o.name] = s["found"].get(o.name, 0) + 1

    def take_monster_stats(self):
        """Diagnostics: counts since the last call (searches, searches with >= 1 monster, boxes, looks searched / found
        BEFORE the generic merge) - then reset. Logged periodically by the VisionWorker."""
        s, self.mon_stats = self.mon_stats, _new_mon_stats()
        return s

    def bar_offsets(self):
        """HP-bar heights in use: calibrated/saved per monster, else learned on this map, else the Perion stump value."""
        learned = self.bar_learner.learned()
        offs = [m.bar_offset if m.bar_offset is not None else learned.get(m.group or m.name, (None,))[0]
                for m in self._profile.monsters if m.enabled]
        offs = sorted({o for o in offs if o is not None})
        return offs or [BAR_FEET_OFFSET]

    def _band_up(self, p):
        """Monster search rows above the feet: the tallest calibrated monster template + slope room (generic maps)."""
        tall = 0
        for m in p.monsters:
            t = p.template(f"monster_{m.name}_left")
            if t is None:
                t = p.template(f"monster_{m.name}_right")
            tall = max(tall, m.feet_offset + (t.shape[0] if t is not None else 0))
        return max(MON_BAND_UP, tall + 100)

    def _monsters(self, img, p, band=None):
        """band=(y0, y1): search only these rows (results in full-frame coordinates, detail says so)."""
        if band is None:
            return self._monsters_full(img, p)
        y0, y1 = band
        mons, st, det = self._monsters_full(img[y0:y1], p)
        mons = tuple(replace(m, feet_y=m.feet_y + y0, box=(m.box[0], m.box[1] + y0, m.box[2], m.box[3] + y0))
                     for m in mons)
        return mons, st, f"{det} (rows {y0}-{y1} around the character)"

    def _monsters_full(self, img, p):
        """Fast (coarse-to-fine) search, verified against the exact full search on a schedule. A mismatch switches
        the fast search off for this profile and the exact result is used."""
        n, self._mon_runs = self._mon_runs, self._mon_runs + 1
        if not self.coarse_ok:
            return detect_monsters(img, p)
        fast = detect_monsters(img, p, coarse=True)
        if n % COARSE_CHECK_EVERY:
            return fast
        exact = detect_monsters(img, p)
        if {(m.name, m.box) for m in fast[0]} != {(m.name, m.box) for m in exact[0]} or fast[1] != exact[1]:
            self.coarse_ok = False
            log.warning("fast monster search differed from the full search (%d vs %d found); using the full search "
                        "from now on for this profile", len(fast[0]), len(exact[0]))
        return exact

    def _for_client(self, frame):
        """0.1.7 C1: the profile for the client of THIS frame's window (capture.Frame.client, msbot.client at the grab;
        config.for_client): the profile itself for Cosmic, a file / test picture or a client not identified (exactly as
        before); else its view with that client's own absolute-pixel values, cached per (profile, client) so the
        identity-keyed caches keep working."""
        p, c = self._profile, getattr(frame, "client", None) or LEGACY_CLIENT
        if c == LEGACY_CLIENT:
            return p
        k = getattr(self, "_client_view", None)
        if k is None or k[0] is not p or k[1] != c:
            k = self._client_view = (p, c, for_client(p, c))
        return k[2]

    def _minimap(self, img, now, cfg):
        if cfg.mode == "manual":
            if cfg.manual_rect is None:
                return dict(minimap_status=Status.NOT_CONFIGURED, minimap_detail="manual minimap rectangle not set",
                            marker_status=Status.SKIPPED, marker_detail="no minimap")
            mm, detail = MinimapObs(tuple(cfg.manual_rect), "manual"), "calibrated rectangle"
        else:
            rect, source, age, detail = self._mm_lock.update(img, cfg, now)
            if rect is None:
                return dict(minimap_status=Status.NOT_FOUND, minimap_detail=detail,
                            marker_status=Status.SKIPPED, marker_detail="no minimap")
            mm = MinimapObs(rect, source, age)
        lm = self._last_marker
        near = lm[0] if lm is not None and now - lm[1] <= MARKER_HINT_S else None
        style = game_client.variant()                    # "cosmic" | "classic": the Cosmic marker looks different
        pos, st, det = find_marker(img, mm.rect, cfg, near, style)
        if pos is not None:
            self._last_marker = (pos, now)
        return dict(minimap=replace(mm, marker_style=style), minimap_status=Status.OK, minimap_detail=detail,
                    marker=pos, marker_status=st, marker_detail=det)

def _split(r, key):
    if isinstance(r, Exception):
        return {key: None, f"{key}_status": Status.ERROR, f"{key}_detail": f"{type(r).__name__}: {r}"}
    v, st, det = r
    return {key: v, f"{key}_status": st, f"{key}_detail": det}


# ------------------------------------------------------------------ background worker
@dataclass
class WorkerResult:
    obs: Observation
    image: object            # raw BGR frame (None if capture failed)
    annotated: object        # frame with overlay (None if capture failed)
    fps: float
    capture_ms: float = None # time the frame grab took (measurement only)
    grab_t: float = None     # C1: time.monotonic() when this frame's grab began (the worker paces grab starts)


class VisionWorker:
    """Thread: grab -> process -> draw. publish() keeps only the newest result. Never touches Qt.
    Measurement only (0.1.3 D-P0): its own per-frame cost - grab, engine.process and draw ms (perf_counter) - is kept
    per STATS_EVERY_S window (bounded) and logged as one VISION_STATS line with the frames and the achieved fps, next to
    MONSTER_STATS; stats() returns the latest window. Nothing in the loop's timing or work depends on it."""

    def __init__(self, source, engine, max_fps=30.0, draw=None, on_status_change=None, retry_s=0.5):
        self.source, self.engine, self.max_fps, self.retry_s = source, engine, max_fps, retry_s
        self.draw, self.on_status_change = draw, on_status_change
        self._lock = threading.Lock(); self._stop = threading.Event(); self._latest = None
        self._published = threading.Condition(self._lock)       # D1: notified with every new result (wait_newer)
        self._fps = max_fps; self._wake = threading.Event()     # D1: the rate in force; a rate change wakes the wait
        self._mode = "full"                                     # "full" | "idle" (D1) | "paced" (C1)
        self._capture = None                                    # C2: the newest raw capture (latest_capture)
        self._thread = None; self.error = None; self._prev = {}
        self._stats_t, self._stats_frames = None, 0     # MONSTER_STATS diagnostics (logged every STATS_EVERY_S)
        self._vs = self._new_vision_window(); self._vstats = None   # VISION_STATS: this window's samples, the last one
        self._diag = DiagRecorder.from_env()            # OFF unless MSBOT_DIAG_RECORD is set (supervised validation runs)

    @staticmethod
    def _new_vision_window():
        return {k: deque(maxlen=VISION_STATS_MAX) for k in ("grab", "process", "draw")}

    def stats(self):
        """The latest completed VISION_STATS window (a new dict per window), or None before the first one: seconds,
        frames, fps, grab_ms / process_ms / draw_ms (median, p95, max; None without samples), draws, busy_share (the
        three parts' time / the window)."""
        with self._lock:
            return self._vstats

    def _vision_window(self, seconds, frames):
        """Close one window: its statistics become stats(), one VISION_STATS line is logged, the samples are reset."""
        vs, self._vs = self._vs, self._new_vision_window()
        busy = sum(vs["grab"]) + sum(vs["process"]) + sum(vs["draw"])
        s = dict(seconds=round(seconds, 3), frames=frames, fps=round(frames / seconds, 2) if seconds > 0 else 0.0,
                 grab_ms=_ms_q(vs["grab"]), process_ms=_ms_q(vs["process"]), draw_ms=_ms_q(vs["draw"]),
                 draws=len(vs["draw"]), busy_share=round(busy / 1000.0 / seconds, 3) if seconds > 0 else 0.0)
        with self._lock:
            self._vstats = s
        log.info(format_vision_stats(s))

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def set_idle(self, idle):
        """D1 (user-approved 2026-12-08): idle=True caps the worker at IDLE_FPS while nothing but displays and the
        status use its frames; idle=False restores max_fps, the full rate (also from the run rate, set_paced).
        Restoring wakes the worker AT ONCE (it never sleeps out the rest of an idle period), so the next frame is
        grabbed immediately. The work per frame is unchanged. Idempotent; True when the rate changed."""
        if idle:
            return self._set_rate("idle", IDLE_FPS if not self.max_fps or self.max_fps > IDLE_FPS else self.max_fps)
        return self._set_rate("full", self.max_fps)

    def set_paced(self, fps):
        """C1 (decision D-2, 0.1.3-perf1): the run rate - the worker grabs at most `fps` frames per second (the
        decision loop's rate) while a Smart Patrol input run is the only user of its frames. Never above the full rate.
        Unlike idle, the map-scale meter keeps learning (validated at this rate: tests/test_run_pacing.py). The work
        per frame is unchanged. Idempotent; True when the rate changed."""
        return self._set_rate("paced", fps if not self.max_fps or self.max_fps > fps else self.max_fps)

    def _set_rate(self, mode, fps):
        if fps == self._fps:
            return False
        self._fps, self._mode = fps, mode
        try:                                                # review m5: no map-scale learning at the IDLE rate (an
            self.engine.scale_learning = mode != "idle"     # idle frame breaks its walk segment); full and run rate:
        except AttributeError:                              # learning (C1: not the idle path)
            pass
        self._wake.set()
        log.info("vision worker: %s (%s fps max)", {"idle": "IDLE rate", "paced": "RUN rate (paced)"}.get(
            mode, "FULL rate"), fps or "no")
        return True

    def idle(self):
        return self._mode == "idle"

    def rate_mode(self):
        """"full", "idle" (D1) or "paced" (C1): the rate in force."""
        return self._mode

    def wait_newer(self, frame_id, timeout):
        """D1: wait at most `timeout` s for a result newer than frame_id (None: any result). -> that result, or None
        (timed out, stopped). Measurement-free; the worker's loop never waits on it."""
        def newer():
            r = self._latest
            return self._stop.is_set() or (r is not None and (frame_id is None or r.obs.frame_id != frame_id))
        with self._published:
            self._published.wait_for(newer, timeout)
            r = self._latest
            return r if r is not None and (frame_id is None or r.obs.frame_id != frame_id) else None

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="vision-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout=3.0):
        self._stop.set(); self._wake.set()
        with self._published:
            self._published.notify_all()                    # a waiting wait_newer returns at once
        if self._thread is not None:
            self._thread.join(timeout)
        self.source.close()
        if self._diag is not None:
            self._diag.close()

    def latest(self):
        with self._lock:
            return self._latest

    def latest_capture(self):
        """C2 (decision D-2, 0.1.3-perf1): the newest RAW capture (msbot.capture.Frame: image, status, foreground, its
        true capture time t and frame id - the ids and times its WorkerResult will carry), published right after the
        grab, BEFORE engine.process; None before the first grab. The image is the same object the worker processes
        and publishes: readers never write into it (tests/test_rb8_newest.py). The Smart Patrol run's R-B8 reads it
        (SmartPatrolRun._rb8_source)."""
        with self._lock:
            return self._capture

    def _run(self):
        times = []
        while not self._stop.is_set():
            t0 = time.monotonic()
            period = 1.0 / self._fps if self._fps else 0.0     # D1: read every frame (set_idle may change it)
            try:
                p0 = time.perf_counter()                    # VISION_STATS (measurement only)
                frame = self.source.grab()
                capture_ms = (time.monotonic() - t0) * 1000     # measurement only (R-B8 diagnostics)
                with self._lock:                            # C2: the raw capture first, then the processing
                    self._capture = frame
                p1 = time.perf_counter()
                obs = self.engine.process(frame)
                p2 = time.perf_counter()
                draw = self.draw                            # A4: read once (the UI thread may switch it off)
                drawn = bool(draw and frame.image is not None)
                ann = draw(frame.image, obs) if drawn else None
                p3 = time.perf_counter()
            except Exception as e:                          # report and stop; the UI stays alive
                log.exception("vision worker stopped")
                self.error = f"{type(e).__name__}: {e}"
                return
            times = [t for t in times if t0 - t < 2.0] + [t0]
            fps = (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 else 0.0
            with self._published:                           # = self._lock
                self._latest = WorkerResult(obs, frame.image, ann, fps, capture_ms, t0)
                self._published.notify_all()
            self._log_changes(obs)
            if self._diag is not None:
                self._diag.write(frame, obs)
            vs = self._vs
            vs["grab"].append((p1 - p0) * 1000.0); vs["process"].append((p2 - p1) * 1000.0)
            if drawn:
                vs["draw"].append((p3 - p2) * 1000.0)
            self._stats_frames += 1
            if self._stats_t is None:
                self._stats_t = t0
            elif t0 - self._stats_t >= STATS_EVERY_S:
                log.info(format_monster_stats(self.engine.take_monster_stats(), self._stats_frames, t0 - self._stats_t))
                self._vision_window(t0 - self._stats_t, self._stats_frames)
                self._stats_t, self._stats_frames = t0, 0
            if frame.status == CaptureStatus.SOURCE_ENDED:
                return
            wait = (self.retry_s if not frame.ok else period) - (time.monotonic() - t0)
            if wait > 0:
                self._wake.wait(wait)                       # stop() and a rate change set it: no full idle wait
            self._wake.clear()

    def _log_changes(self, o):
        """Log each component's status only when it changes (a readable log, not 30 lines per second)."""
        cur = {"capture": (o.capture.value, o.capture_detail if o.capture != CaptureStatus.OK else ""),
               "character": (o.player_status.value, ""), "monsters": (o.monsters_status.value, ""),
               "minimap": (o.minimap_status.value, ""), "marker": (o.marker_status.value, ""),
               "hp": (o.hp_status.value, ""), "mp": (o.mp_status.value, "")}
        for k, v in cur.items():
            if self._prev.get(k) != v:
                ok = v[0] in ("OK", "SKIPPED")
                detail = {"character": o.player_detail, "monsters": o.monsters_detail,
                          "marker": o.marker_detail}.get(k, v[1])
                log.log(logging.INFO if ok else logging.WARNING, "%s_RECOGNITION %s %s", k.upper(), v[0], detail or "")
                if self.on_status_change:
                    self.on_status_change(k, v[0])
        self._prev = cur
