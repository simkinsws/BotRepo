"""Monster recognition: per monster type, left/right colour templates with TM_CCOEFF_NORMED (researched approach),
local maxima above the threshold, duplicates merged by distance. Many monsters per frame are expected.

Overall status:
  NOT_CONFIGURED  no enabled monster has a template
  OK              all enabled types were searched (the list may be empty = no monsters visible)
  TOO_MANY        at least one type produced more than max_matches hits and was DROPPED (template too generic);
                  the other types are still listed, detail names the dropped ones"""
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


def detect_monsters(frame, profile, coarse=False):
    """coarse=True: grayscale pre-pass + colour re-scoring (~2x faster). Exact only if the pre-pass does not miss;
    the engine verifies it against the full colour search (see engine.COARSE_CHECK_EVERY)."""
    found, notes, dropped, searched = [], [], [], 0
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if coarse else None
    for m in profile.monsters:
        if not m.enabled:
            continue
        tpls = {f: profile.template(monster_key(m.name, f)) for f in ("left", "right")}
        tpls = {f: t for f, t in tpls.items() if t is not None}
        if not tpls:
            notes.append(f"{m.name}: no template")
            continue
        searched += 1
        cands, size = [], {}
        for facing, t in tpls.items():
            bgr, mask = split_mask(t)
            size[facing] = bgr.shape[:2]
            cands += find(frame, bgr, METHOD, m.threshold, mask=mask, gray=gray, facing=facing)
        kept = merge_close(cands, m.min_distance)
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
