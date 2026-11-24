"""See what the bot sees - on screenshots and recordings, no game needed. Uses the bot's own detection code.

  python tools/botview.py detect  <image | recording frame>  --map forest_of_wisdom
  python tools/botview.py sheet   <recording folder>        --map forest_of_wisdom [--tiles 12] [--from 10 --to 40]
  python tools/botview.py hsv     <image> --rect x1 y1 x2 y2 [--range h1 s1 v1 h2 s2 v2]
  python tools/botview.py pack-check forest_of_wisdom --runs "data/farm_runs/farm_20261122-13*"
  python tools/botview.py maps

Pictures are written next to --out (default: live_runs/botview/). In the pictures:
  green box + name + score  monster found (score >= its threshold)
  grey dashed box           "almost": scored a bit under the threshold (why a monster was missed)
  yellow box                your character            orange bar   a monster HP bar (= a monster being hit)
  cyan triangle             where the bot saw a monster at that moment (recordings only)
  top banner                what the bot was doing then (recordings only)
"""
import argparse
import glob
import json
import sys
from pathlib import Path

from dataclasses import replace

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from msbot import maplib                                                   # noqa: E402
from msbot.config import PROJECT_DIR, ConfigStore, Profile, monster_key     # noqa: E402
from msbot.perception.character import detect_character                    # noqa: E402
from msbot.perception.matching import find, split_mask                     # noqa: E402
from msbot.perception.monster_bar import find_bars                         # noqa: E402
from msbot.perception.monsters import METHOD, detect_monsters              # noqa: E402

GREEN, GREY, YELLOW, ORANGE, CYAN, RED, WHITE = (60, 220, 60), (170, 170, 170), (0, 230, 255), (0, 140, 255), \
    (255, 255, 0), (60, 60, 255), (255, 255, 255)
ALMOST = 0.08                                       # "almost" = within this much under the threshold
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ------------------------------------------------------------------ loading
def load_profile(map_id=None, profile=None, data="data"):
    """A profile with the map's monsters and YOUR character (from your newest profile)."""
    if profile:
        p, err = ConfigStore(PROJECT_DIR / data).load_profile(profile)
        if err:
            sys.exit(err)
        return p, profile
    packs = {p.id: p for p in maplib.load_packs()}
    if map_id not in packs:
        sys.exit(f"unknown map {map_id!r}; maps: {', '.join(packs)}")
    pk = packs[map_id]
    tpl = dict(pk.templates)
    src = maplib.find_character_source(maplib.user_store(), maplib.old_store())
    base = {}
    if src is not None:
        _, cp = src
        tpl.update({k: v for k, v in cp.templates.items() if k.startswith("character_")})
        base = dict(character=cp.character)
    return Profile(name=pk.id, monsters=pk.monsters, templates=tpl, **base), pk.name


def recording_info(frame_path):
    """(trace line, recording dir) for a frame of data/farm_runs/<run>/frames/, else (None, None)."""
    f = Path(frame_path)
    tr = f.parent.parent / "trace.jsonl"
    if f.parent.name != "frames" or not tr.exists():
        return None, None
    for line in tr.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("frame") == f.name:
            return d, f.parent.parent
    return None, f.parent.parent


# ------------------------------------------------------------------ analysis
def analyse(img, prof):
    """Everything the bot's recognition finds on one image (+ near misses)."""
    player, pst, pdet = detect_character(img, prof) if "character_left" in prof.templates else (None, None, "no character")
    mons, mst, mdet = detect_monsters(img, prof)
    bars = find_bars(img)
    almost = []
    for m in prof.monsters:
        if not m.enabled:
            continue
        for facing in ("left", "right"):
            t = prof.template(monster_key(m.name, facing))
            if t is None:
                continue
            bgr, mask = split_mask(t)
            for c in find(img, bgr, METHOD, m.threshold - ALMOST, mask=mask, facing=facing):
                if c.score >= m.threshold:
                    continue
                h, w = bgr.shape[:2]
                cx = c.x + w / 2
                if any(abs(cx - o.x) < 20 and abs(c.y + m.feet_offset - o.feet_y) < 20 for o in mons):
                    continue
                if any(abs(cx - a["x"]) < 15 for a in almost):
                    continue
                almost.append(dict(name=m.name, x=cx, box=(c.x, c.y, c.x + w, c.y + h), score=c.score, need=m.threshold))
    heights = {}
    for m in prof.monsters:
        h = (m.bar_offset - 8) if m.bar_offset else 50
        heights[m.name] = h
        if m.group:
            heights.setdefault(m.group, h)
    return dict(player=player, player_detail=pdet, monsters=mons, monster_detail=mdet, bars=bars, almost=almost,
                heights=heights)


# ------------------------------------------------------------------ drawing
def text(img, s, x, y, col, scale=0.42, bg=(0, 0, 0)):
    (tw, th), _ = cv2.getTextSize(s, FONT, scale, 1)
    x = int(max(0, min(x, img.shape[1] - tw - 4))); y = int(max(th + 4, y))
    cv2.rectangle(img, (x, y - th - 4), (x + tw + 4, y + 2), bg, -1)
    cv2.putText(img, s, (x + 2, y - 2), FONT, scale, col, 1, cv2.LINE_AA)


def dashed_rect(img, box, col):
    x1, y1, x2, y2 = (int(v) for v in box)
    for a, b in (((x1, y1), (x2, y1)), ((x1, y2), (x2, y2)), ((x1, y1), (x1, y2)), ((x2, y1), (x2, y2))):
        n = max(1, int(np.hypot(b[0] - a[0], b[1] - a[1]) // 6))
        for i in range(0, n, 2):
            p = (int(a[0] + (b[0] - a[0]) * i / n), int(a[1] + (b[1] - a[1]) * i / n))
            q = (int(a[0] + (b[0] - a[0]) * (i + 1) / n), int(a[1] + (b[1] - a[1]) * (i + 1) / n))
            cv2.line(img, p, q, col, 1)


def draw(img, r, trace=None, banner=True):
    out = img.copy()
    heights = r.get("heights", {})
    for a in r["almost"]:
        dashed_rect(out, a["box"], GREY)
        text(out, f"almost {a['name']} {a['score']:.2f}<{a['need']:.2f}", a["box"][0] - 10, a["box"][3] + 14, GREY)
    for cx, top, w in r["bars"]:
        cv2.rectangle(out, (int(cx - w / 2), int(top)), (int(cx + w / 2), int(top + 10)), ORANGE, 2)
    for m in r["monsters"]:
        x1, y1, x2, y2 = (int(v) for v in m.box)
        cv2.rectangle(out, (x1, y1), (x2, y2), GREEN, 1)                    # the matched patch
        h = heights.get(m.name, 50)                                         # whole monster (from feet + its height)
        bx1, by1, bx2, by2 = int(m.x - 30), int(m.feet_y - h), int(m.x + 30), int(m.feet_y)
        cv2.rectangle(out, (bx1, by1), (bx2, by2), GREEN, 2)
        cv2.line(out, (bx1 - 4, by2), (bx2 + 4, by2), GREEN, 3)             # feet = where the bot thinks it stands
        text(out, f"{m.name} {m.confidence:.2f}", bx1, by1 - 4, GREEN)
    p = r["player"]
    if p is not None:
        cv2.rectangle(out, (int(p.box[0]), int(p.box[1])), (int(p.box[2]), int(p.box[3])), YELLOW, 2)
        cv2.line(out, (int(p.x - 16), int(p.feet_y)), (int(p.x + 16), int(p.feet_y)), YELLOW, 2)
        text(out, f"you ({p.facing})", p.box[0] - 10, p.box[1] - 4, YELLOW)
    if trace is not None:
        ox, oy = trace.get("origin", (0, 0))
        pl = trace.get("player")
        if pl:
            for name, rel, feet in trace.get("monsters", []):
                x, y = pl["x"] + rel - ox, feet - oy
                pts = np.array([[x, y + 3], [x - 6, y + 13], [x + 6, y + 13]], np.int32)
                cv2.fillPoly(out, [pts], CYAN)
        if banner:
            st = trace.get("state", "?"); tg = trace.get("target", "-"); why = trace.get("reason", "")
            hp = trace.get("hp")
            s = f"bot then: {st}" + (f" -> {trace.get('attempted')}" if trace.get("attempted") not in (None, "-") else "") \
                + (f" | target {tg}" if tg not in (None, "-") else "") + (f" | HP {hp:.0f}%" if hp is not None else "")
            text(out, s, 4, 16, WHITE, 0.45, (40, 40, 40))
            if why:
                text(out, why[:90], 4, 34, WHITE, 0.4, (40, 40, 40))
    return out


def summary(r):
    p = r["player"]
    lines = [f"character: {'found at x=%d feet=%d (%s)' % (p.x, p.feet_y, p.facing) if p else 'NOT found - ' + r['player_detail']}",
             f"monsters found: {len(r['monsters'])}  " + ", ".join(f"{m.name}@{m.x:.0f} ({m.confidence:.2f})" for m in r["monsters"]),
             f"HP bars (monsters being hit): {len(r['bars'])}",
             f"almost (missed by a little): {len(r['almost'])}  " +
             ", ".join(f"{a['name']}@{a['x']:.0f} {a['score']:.2f}<{a['need']:.2f}" for a in r["almost"])]
    return "\n".join(lines)


def fit(img, w, h):
    """Scale img to fit a w x h tile (same size for every tile), centred on black."""
    s = min(w / img.shape[1], h / img.shape[0])
    im = cv2.resize(img, (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))), interpolation=cv2.INTER_AREA)
    out = np.zeros((h, w, 3), np.uint8)
    y, x = (h - im.shape[0]) // 2, (w - im.shape[1]) // 2
    out[y:y + im.shape[0], x:x + im.shape[1]] = im
    return out


def grid(tiles, cols):
    rows = [np.hstack(tiles[i:i + cols] + [np.zeros_like(tiles[0])] * (cols - len(tiles[i:i + cols])))
            for i in range(0, len(tiles), cols)]
    return np.vstack(rows)


def outpath(o, name):
    d = Path(o.out); d.mkdir(parents=True, exist_ok=True)
    return d / name


# ------------------------------------------------------------------ commands
def cmd_detect(o):
    prof, label = load_profile(o.map, o.profile, o.data)
    img = cv2.imread(o.image)
    if img is None:
        sys.exit(f"cannot read {o.image}")
    trace, _ = recording_info(o.image)
    r = analyse(img, prof)
    out = draw(img, r, trace)
    f = outpath(o, f"detect_{Path(o.image).parent.parent.name if trace else ''}{Path(o.image).stem}.png")
    cv2.imwrite(str(f), out)
    print(f"map: {label}\n{summary(r)}")
    if trace:
        print(f"bot then: {trace.get('state')} | target {trace.get('target')} | {trace.get('reason')}")
    print(f"picture: {f}")
    return f


def cmd_sheet(o):
    prof, label = load_profile(o.map, o.profile, o.data)
    run = Path(o.recording)
    lines = [json.loads(x) for x in (run / "trace.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    if not lines:
        sys.exit("empty recording")
    t0 = lines[0]["t"]
    lines = [d for d in lines if (o.start is None or d["t"] - t0 >= o.start) and (o.end is None or d["t"] - t0 <= o.end)]
    pick = [lines[int(i)] for i in np.linspace(0, len(lines) - 1, min(o.tiles, len(lines)))]
    tiles = []
    for d in pick:
        img = cv2.imread(str(run / "frames" / d["frame"]))
        if img is None:
            continue
        r = analyse(img, prof)
        t = draw(img, r, d)
        text(t, f"{d['t'] - t0:5.1f}s  found {len(r['monsters'])}  bars {len(r['bars'])}  almost {len(r['almost'])}",
             4, t.shape[0] - 6, WHITE, 0.45, (40, 40, 40))
        tiles.append(fit(t, o.width, int(o.width * 0.36)))
    sheet = grid(tiles, o.cols)
    f = outpath(o, f"sheet_{run.name}.png"); cv2.imwrite(str(f), sheet)
    print(f"map: {label} | recording {run.name}: {len(lines)} frames, {len(tiles)} shown\npicture: {f}")
    return f


def cmd_hsv(o):
    img = cv2.imread(o.image)
    if img is None:
        sys.exit(f"cannot read {o.image}")
    x1, y1, x2, y2 = o.rect
    crop = img[y1:y2, x1:x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    bgr = crop.reshape(-1, 3)
    for name, a in (("B G R", bgr), ("H S V", hsv)):
        print(f"{name}:  min {tuple(int(v) for v in a.min(0))}  median {tuple(int(v) for v in np.median(a, 0))}"
              f"  max {tuple(int(v) for v in a.max(0))}")
    if o.range:
        lo, hi = np.array(o.range[:3]), np.array(o.range[3:])
    else:
        # the area's MAIN colour: the most common hue among clearly coloured pixels (ignores outline/background)
        vivid = hsv[(hsv[:, 1] >= 80) & (hsv[:, 2] >= 80)]
        if len(vivid) < 3:
            vivid = hsv
        hist = np.bincount(vivid[:, 0] // 5, minlength=36)
        k = int(hist.argmax())
        main = vivid[np.abs(vivid[:, 0].astype(int) - (k * 5 + 2)) <= 7]
        lo = np.maximum(np.percentile(main, 5, 0) - (3, 20, 20), 0).astype(int)
        hi = np.minimum(np.percentile(main, 95, 0) + (3, 20, 20), (179, 255, 255)).astype(int)
        print(f"main colour: {len(main)} of {len(hsv)} pixels in your area")
        print(f"suggested range: lower {tuple(int(v) for v in lo)}  upper {tuple(int(v) for v in hi)}")
    mask = cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), lo, hi)
    inside = int(cv2.countNonZero(mask[y1:y2, x1:x2])); total = int(cv2.countNonZero(mask))
    print(f"pixels in range: {inside} inside your rectangle, {total - inside} elsewhere in the picture")
    zoom = cv2.resize(crop, None, fx=max(1, 240 // max(crop.shape[:2])), fy=max(1, 240 // max(crop.shape[:2])),
                      interpolation=cv2.INTER_NEAREST)
    shown = img.copy(); shown[mask > 0] = (255, 0, 255)
    cv2.rectangle(shown, (x1, y1), (x2, y2), CYAN, 2)
    rng = f"{tuple(int(v) for v in lo)}..{tuple(int(v) for v in hi)}"
    text(shown, f"magenta = pixels in HSV range {rng}: {inside} in your box, {total - inside} elsewhere", 4, 18, WHITE, 0.5,
         (40, 40, 40))
    pad = np.zeros((shown.shape[0], zoom.shape[1] + 20, 3), np.uint8)
    pad[10:10 + zoom.shape[0], 10:10 + zoom.shape[1]] = zoom
    text(pad, "your area (zoomed)", 10, zoom.shape[0] + 30, WHITE)
    f = outpath(o, f"hsv_{Path(o.image).stem}.png"); cv2.imwrite(str(f), np.hstack([pad, shown]))
    print(f"picture: {f}")
    return f


def cmd_pack_check(o):
    prof, label = load_profile(o.map, getattr(o, "profile", None), o.data)
    runs = sorted(Path(p) for p in glob.glob(o.runs) if (Path(p) / "trace.jsonl").exists())
    if not runs:
        sys.exit(f"no recordings match {o.runs}")
    names = list(dict.fromkeys(m.group or m.name for m in prof.monsters))   # poses of one monster count as one
    tot = dict(frames=0, boxes=0, bars=0, bars_ok=0, almost=0, ms=[])
    per = {n: 0 for n in names}
    misses = []
    offs = {}                                                       # entry -> [x error vs HP-bar centre, as LEFT]
    poses = replace(prof, monsters=tuple(replace(m, group=None) for m in prof.monsters))
    import time
    for run in runs:
        files = sorted((run / "frames").glob("*.jpg"))[::o.every]
        for f in files:
            img = cv2.imread(str(f))
            t0 = time.perf_counter(); r = analyse(img, prof); tot["ms"].append((time.perf_counter() - t0) * 1000)
            tot["frames"] += 1; tot["boxes"] += len(r["monsters"]); tot["almost"] += len(r["almost"])
            for m in r["monsters"]:
                per[m.name] = per.get(m.name, 0) + 1
            if r["bars"]:
                for m in detect_monsters(img, poses)[0]:
                    for cx, top, w in r["bars"]:
                        if abs(m.x - cx) < 30 and 0 < m.feet_y - top < 140:
                            offs.setdefault(m.name, []).append((m.x - cx) * (1 if m.facing == "left" else -1))
            for cx, top, w in r["bars"]:
                tot["bars"] += 1
                if any(abs(m.x - cx) < 30 and 0 < m.feet_y - top < 140 for m in r["monsters"]):
                    tot["bars_ok"] += 1
                else:
                    misses.append((f, r))
    n = max(1, tot["frames"])
    hit = tot["bars_ok"] / tot["bars"] if tot["bars"] else None
    print(f"map: {label} | {len(runs)} recordings, {tot['frames']} frames checked")
    print(f"monsters found per frame: {tot['boxes'] / n:.2f}   (" + ", ".join(f"{k} {v}" for k, v in per.items()) + ")")
    print("monsters being hit (HP bar) that were also found: " +
          (f"{hit:.0%} of {tot['bars']}" if hit is not None else "no HP bars in these recordings"))
    print(f"'almost' per frame: {tot['almost'] / n:.2f}   (tool time {np.median(tot['ms']):.0f} ms per frame - includes the "
          "extra 'almost' search, not the bot's speed)")
    cfg = {m.name: m for m in prof.monsters}
    off_bad = []
    for name, v in sorted(offs.items()):
        if len(v) >= 8:
            med = float(np.median(v))
            print(f"position of {name}: {med:+.0f} px from the HP-bar centre (n {len(v)}, x_offset now "
                  f"{cfg[name].x_offset}){'  <- set x_offset ' + str(int(round(cfg[name].x_offset - med))) if abs(med) > 5 else ''}")
            if abs(med) > 5:
                off_bad.append(name)
    ok = hit is None or hit >= 0.5
    ok = ok and not off_bad
    ok = ok and tot["boxes"] / n <= 6 and all(per.get(k, 0) > 0 for k in names)
    print("VERDICT: " + ("OK" if ok else "CHECK - see the picture of missed frames") +
          ("" if all(per.get(k, 0) > 0 for k in names) else
           "  (never found: " + ", ".join(k for k in names if not per.get(k)) + ")"))
    if misses:
        pick = [misses[int(i)] for i in np.linspace(0, len(misses) - 1, min(6, len(misses)))]
        tiles = []
        for f, r in pick:
            t = draw(cv2.imread(str(f)), r, recording_info(f)[0], banner=False)
            text(t, f"{f.parent.parent.name}/{f.name}: HP bar without a found monster", 4, t.shape[0] - 6, WHITE, 0.45,
                 (40, 40, 40))
            tiles.append(fit(t, 620, int(620 * 0.36)))
        f = outpath(o, f"packcheck_{o.map}.png"); cv2.imwrite(str(f), grid(tiles, 2))
        print(f"picture of missed frames: {f}")
    return ok


def cmd_maps(o):
    for p in maplib.load_packs():
        print(f"{p.id:24s} {p.label}: " + ", ".join(m.name + (f" (pose of {m.group})" if m.group and m.group != m.name
                                                                else "") for m in p.monsters))


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest="cmd", required=True)

    def common(s, need_map=True):
        s.add_argument("--map", required=need_map and False, help="map pack id (see: maps)")
        s.add_argument("--profile", help="use a profile of the old bot instead of a map pack")
        s.add_argument("--data", default="data", help="data folder for --profile")
        s.add_argument("--out", default=str(PROJECT_DIR / "live_runs" / "botview"))
    s = sub.add_parser("detect", help="what the bot sees on one picture"); s.add_argument("image"); common(s)
    s = sub.add_parser("sheet", help="contact sheet of a recording"); s.add_argument("recording"); common(s)
    s.add_argument("--tiles", type=int, default=12); s.add_argument("--cols", type=int, default=3)
    s.add_argument("--width", type=int, default=560)
    s.add_argument("--from", dest="start", type=float); s.add_argument("--to", dest="end", type=float)
    s = sub.add_parser("hsv", help="colour values of an area"); s.add_argument("image")
    s.add_argument("--rect", type=int, nargs=4, required=True); s.add_argument("--range", type=int, nargs=6)
    s.add_argument("--out", default=str(PROJECT_DIR / "live_runs" / "botview"))
    s = sub.add_parser("pack-check", help="test a map pack on recordings"); s.add_argument("map")
    s.add_argument("--runs", required=True); s.add_argument("--every", type=int, default=5)
    s.add_argument("--profile", help="check an old-bot profile instead of the map pack (give any map id)")
    s.add_argument("--data", default="data"); s.add_argument("--out", default=str(PROJECT_DIR / "live_runs" / "botview"))
    sub.add_parser("maps", help="list the built-in maps")
    o = a.parse_args(argv)
    if o.cmd in ("detect", "sheet") and not (o.map or o.profile):
        a.error("give --map <id> (see: maps) or --profile <name>")
    return {"detect": cmd_detect, "sheet": cmd_sheet, "hsv": cmd_hsv, "pack-check": cmd_pack_check,
            "maps": cmd_maps}[o.cmd](o)


if __name__ == "__main__":
    main()
