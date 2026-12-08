"""Monster recognition: per monster type, left/right colour templates with TM_CCOEFF_NORMED (researched approach),
local maxima above the threshold, duplicates merged by distance. Many monsters per frame are expected.

Overall status:
  NOT_CONFIGURED  no enabled monster has a template
  OK              all enabled types were searched (the list may be empty = no monsters visible)
  TOO_MANY        at least one type produced more than max_matches hits and was DROPPED (template too generic);
                  the other types are still listed, detail names the dropped ones"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import cv2

from ..config import monster_key
from ..observation import MonsterObs, Status
from .matching import find, merge_close, split_mask

METHOD = cv2.TM_CCOEFF_NORMED


def _merge_groups(found, profile):
    """Entries sharing a group are poses of ONE monster: their detections within the group's merge distance (x AND
    feet y) are one target (best score kept), named after the group. Entries without a group are unchanged."""
    cfg = {m.name: m for m in profile.monsters}
    out, groups = [], {}
    for o in found:
        g = cfg[o.name].group if o.name in cfg else None
        (groups.setdefault(g, []) if g else out).append(o)
    for g, lst in groups.items():
        dist = max(cfg[o.name].min_distance for o in lst)
        kept = []
        for o in sorted(lst, key=lambda o: -o.confidence):
            if all(abs(o.x - k.x) > dist or abs(o.feet_y - k.feet_y) > dist for k in kept):
                kept.append(o)
        out += [replace(o, name=g) for o in kept]
    return out


GENERIC_MERGE_PX = 20      # Cosmic lab generic detection (D36): detections closer than this (x AND feet) are ONE monster


def merge_species(found, dist=GENERIC_MERGE_PX):
    """Species-agnostic merge (validated frozen MVP, sprite_check/generic/demo.py generic()): detections of ANY looks
    within `dist` px (x and feet y) are one monster, named "monster"; best score and its position kept, box = union.
    Used only for the Unknown map in the Cosmic lab (engine); known maps and Classic keep species names."""
    out = []
    for o in sorted(found, key=lambda o: -o.confidence):
        for i, k in enumerate(out):
            if abs(o.x - k.x) <= dist and abs(o.feet_y - k.feet_y) <= dist:
                b, c = k.box, o.box
                out[i] = replace(k, box=(min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3])))
                break
        else:
            out.append(replace(o, name="monster"))
    return out


MONSTER_THREADS = 2        # 0.1.3-perf1 B1 (user decision D-1, 2026-12-08): was 3


def _workers():
    """Bounded parallel search (Phase 2): OpenCV's matching releases the GIL, so monster types are searched in up to
    this many threads. Default MONSTER_THREADS = 2 (0.1.3-perf1 B1, user decision D-1; before: 3, the Phase 2
    benchmark's latency/CPU balance): measured offline, 2 threads with the perf1 search changes cost about a quarter
    less CPU per R-B8 detection at a similar wall time (IMAGE_PROCESSING_ARCHITECTURE_ASSESSMENT L3). The same default
    also applies to every other caller of detect_monsters: the engine's idle monster search and the calibration -
    identical output, different wall time. MSBOT_MONSTER_THREADS (read on every call) overrides it, exactly as before:
    the rollback switch (3 = the former default). 1 = the old sequential search. Results are identical either way
    (collected in profile order)."""
    try:
        n = int(os.environ.get("MSBOT_MONSTER_THREADS", str(MONSTER_THREADS)))
    except ValueError:
        n = MONSTER_THREADS
    return max(1, min(n, (os.cpu_count() or 1)))


_POOL, _POOL_N = None, 0
_POOL_LOCK = threading.Lock()


def _pool(n):
    global _POOL, _POOL_N
    with _POOL_LOCK:
        if _POOL is None or _POOL_N != n:
            if _POOL is not None:
                _POOL.shutdown(wait=False)
            _POOL, _POOL_N = ThreadPoolExecutor(max_workers=n, thread_name_prefix="msbot-monsters"), n
        return _POOL


def _search(frame, gray, m, tpls, native=None, prepared=None):
    cands, size = [], {}
    for facing, t in tpls.items():
        bgr, mask = split_mask(t)
        size[facing] = bgr.shape[:2]
        cands += find(frame, bgr, METHOD, m.threshold, mask=mask, gray=gray, facing=facing, native=native, prepared=prepared)
    return merge_close(cands, m.min_distance), size


def detect_monsters(frame, profile, coarse=False, native=None):
    """coarse=True: grayscale pre-pass + colour re-scoring (~2x faster). Exact only if the pre-pass does not miss;
    the engine verifies it against the full colour search (see engine.COARSE_CHECK_EVERY).
    native (optional; only with coarse): a native_match.NativeNorm. The frame is then prepared ONCE for this
    detection and every template's pre-pass score map comes from the native path instead of OpenCV's normalised
    match (same bits, one path per template - see native_match). Without it, or when it is not active, nothing is
    prepared and the search is exactly the original one. A native fault raises native_match.NativeFault.
    With the native path (0.1.3-perf1 A2) the search jobs are grouped by template size, and the prepared Frame and the
    search threads' reused score buffers are finished with before this returns (native_match: buffer lifetime); the
    results are collected per monster in profile order exactly as before, so the output is the same."""
    found, notes, dropped, searched = [], [], [], 0
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if coarse else None
    prepared = native.frame(gray) if (native is not None and gray is not None) else None
    jobs = []                                                    # (monster, its templates) in profile order
    for m in profile.monsters:
        if not m.enabled:
            continue
        tpls = {f: profile.template(monster_key(m.name, f)) for f in ("left", "right")}
        tpls = {f: t for f, t in tpls.items() if t is not None}
        jobs.append((m, tpls))
    n = _workers()
    todo = [(m, t) for m, t in jobs if t]
    if prepared is not None:                # 0.1.3-perf1 A2 (L2): one search job per template SIZE (first-seen order),
        groups = {}                         # so a thread prepares the native window statistics once per size
        for m, t in todo:
            groups.setdefault(next(iter(t.values())).shape[:2], []).append((m, t))
        tasks = list(groups.values())
    else:                                   # no native path: one job per monster, exactly as before
        tasks = [[mt] for mt in todo]

    def run(lst):
        return [(id(m), _search(frame, gray, m, t, native, prepared)) for m, t in lst]
    if n > 1 and len(tasks) > 1:
        futures = [_pool(n).submit(run, lst) for lst in tasks]
        results = dict(kv for f in futures for kv in f.result())
    else:
        results = dict(kv for lst in tasks for kv in run(lst))
    for m, tpls in jobs:
        if not tpls:
            notes.append(f"{m.name}: no template")
            continue
        searched += 1
        kept, size = results[id(m)]
        if len(kept) > m.max_matches:
            dropped.append(f"{m.name} ({len(kept)} hits > {m.max_matches})")
            continue
        for c in kept:
            h, w = size[c.facing]
            dx = m.x_offset if c.facing == "left" else -m.x_offset        # right template = mirrored left
            found.append(MonsterObs(name=m.name, x=c.x + w / 2.0 + dx, feet_y=float(c.y + m.feet_offset),
                                    box=(c.x, c.y, c.x + w, c.y + h), confidence=round(c.score, 4), facing=c.facing))
        notes.append(f"{m.name}: {len(kept)}")
    if searched == 0 and not dropped:
        return (), Status.NOT_CONFIGURED, "; ".join(notes) or "no monsters configured"
    found = _merge_groups(found, profile)
    found.sort(key=lambda o: o.x)
    if dropped:
        return tuple(found), Status.TOO_MANY, "dropped: " + ", ".join(dropped) + ("; " + "; ".join(notes) if notes else "")
    return tuple(found), Status.OK, "; ".join(notes)
