"""Semi-automatic 'fight to calibrate' (2026-11-22). The user boxes ONE monster, fights that monster type for ~45 s;
this module proposes template patches and validates them. The USER approves a proposal by looking at validation
screenshots - automatic selection alone was not reliable (proof of concept v1-v3, recorded Perion/Ellinia runs).

Evidence the design rests on (proof of concept on the bot's own recordings):
  * HP bars mark real monsters (live detector; 0 false bars in 41 checked Perion detections).
  * Bar-marked examples are always DAMAGED monsters -> a bar-only search learnt the HP bar itself (slime: undamaged
    found 4 %). Hence: candidates never overlap a bar, and 'pre-hit' examples (the same spot ~0.4 s before the bar
    first appeared = the undamaged monster) are scored with equal weight.
  * The search also proposed patches of the character and of the background -> candidates never overlap the
    character, a patch whose matches keep landing on the character or that matches many places per frame is
    dropped, and the remaining ambiguity is resolved by the user looking at the validation screenshots.
  * Every number shown is measured on the LAST part of the recording, which was not used to choose the patch.

Coordinates: samples keep a crop around the character (like the farm recorder) in FULL quality; everything below is
in absolute screen pixels unless named crop_*."""
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..perception.matching import merge_close, peaks
from ..perception.monster_bar import find_bars

CROP_X, CROP_UP, CROP_DOWN = 420, 220, 70
SIZES = [(10, 10), (16, 12)]                      # candidate patch sizes (w, h)
STEP = 4                                          # (3 sizes / step 3 took 202 s on a 45 s recording)
MIN_STD = 15.0
THRESHOLDS = [0.95, 0.90, 0.85, 0.80, 0.75]
STAGE1_KEEP = 40
MAX_PER_SAMPLE = 8.0                              # matches per sample above this = background-like
MAX_ON_CHARACTER = 0.25
MIN_GAIN = 0.05                                   # a further pose must add >= 5 % coverage
NEAR = 25                                         # a detection within this of a bar/pre-hit centre explains it
GROUP_MERGE = 20
BODY_HALF_W = 22                                  # the character's body around its x (the head template is narrower)
TRAIN_FRACTION = 2 / 3


@dataclass
class Sample:
    t: float
    crop: np.ndarray                 # BGR crop (full quality)
    origin: tuple                    # crop top-left in screen pixels
    px: float                        # character x (screen)
    feet: float                      # character feet y (screen)
    pbox: tuple                      # character box (screen)
    bars: list                       # [(cx, top, w)] screen


def make_sample(t, image, player):
    """One recorded sample from a raw frame and the recognised character (None if unusable)."""
    if image is None or player is None:
        return None
    h, w = image.shape[:2]
    x1, y1 = max(0, int(player.x - CROP_X)), max(0, int(player.feet_y - CROP_UP))
    x2, y2 = min(w, int(player.x + CROP_X)), min(h, int(player.feet_y + CROP_DOWN))
    crop = image[y1:y2, x1:x2].copy()
    bars = [(cx + x1, ty + y1, bw) for cx, ty, bw in find_bars(crop)]
    return Sample(t, crop, (x1, y1), float(player.x), float(player.feet_y), tuple(player.box), bars)


# ------------------------------------------------------------------ examples
def bar_box(s, cx, top):
    """Monster box from its HP bar: below the bar, down to the character's ground (screen coords)."""
    return (cx - 28, top + 11, cx + 28, s.feet + 3)


def hit_instances(samples, idx):
    return [(i, bar_box(samples[i], cx, top), cx) for i in idx for cx, top, w in samples[i].bars]


def prehit_instances(samples, idx):
    """A bar not present on the previous sample = first hit; the monster stood there ~0.25-1 s earlier without a bar."""
    out, iset = [], set(idx)
    for i in idx:
        if i == 0 or i - 1 not in iset:
            continue
        for cx, top, w in samples[i].bars:
            if any(abs(cx - pb[0]) <= 30 for pb in samples[i - 1].bars):
                continue
            for j in range(i - 1, -1, -1):
                if j not in iset or samples[i].t - samples[j].t > 1.0:
                    break
                e = samples[j]
                if samples[i].t - e.t < 0.25:
                    continue
                if abs(e.feet - samples[i].feet) <= 6 and not any(abs(cx - eb[0]) <= 40 for eb in e.bars):
                    out.append((j, bar_box(e, cx, top), cx))
                break
    return out


def _to_crop(s, box):
    ox, oy = s.origin
    h, w = s.crop.shape[:2]
    x1, y1, x2, y2 = int(box[0] - ox), int(box[1] - oy), int(box[2] - ox), int(box[3] - oy)
    return max(0, x1), max(0, y1), min(w, x2), min(h, y2)


def _overlaps(a, b):
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


# ------------------------------------------------------------------ candidates and scoring
def candidates(samples, seeds):
    """Patches inside the seed boxes; never on an HP bar or on the character; detailed enough."""
    out = []
    for i, box, _ in seeds:
        s = samples[i]
        x1, y1, x2, y2 = _to_crop(s, box)
        if x2 - x1 < 12 or y2 - y1 < 12:
            continue
        ox, oy = s.origin
        avoid = [(cx - ox - w / 2 - 2, top - oy - 2, cx - ox + w / 2 + 2, top - oy + 12) for cx, top, w in s.bars]
        avoid.append((s.px - BODY_HALF_W - ox, s.pbox[1] - oy - 6, s.px + BODY_HALF_W - ox, s.feet - oy + 4))
        g = cv2.cvtColor(s.crop, cv2.COLOR_BGR2GRAY)
        for w, h in SIZES:
            for y in range(y1, y2 - h + 1, STEP):
                for x in range(x1, x2 - w + 1, STEP):
                    if any(_overlaps((x, y, x + w, y + h), a) for a in avoid):
                        continue
                    if float(g[y:y + h, x:x + w].std()) < MIN_STD:
                        continue
                    out.append(dict(t=s.crop[y:y + h, x:x + w].copy(), src=(i, x + ox, y + oy)))
    return out


def roi_scores(t, samples, inst):
    """Best score of t or its mirror inside each instance box (+12 px)."""
    m = np.ascontiguousarray(t[:, ::-1]); out = np.zeros(len(inst))
    for k, (i, box, _) in enumerate(inst):
        s = samples[i]
        x1, y1, x2, y2 = _to_crop(s, (box[0] - 12, box[1] - 12, box[2] + 12, box[3] + 12))
        r = s.crop[y1:y2, x1:x2]
        if r.shape[0] < t.shape[0] or r.shape[1] < t.shape[1]:
            continue
        out[k] = max(float(cv2.matchTemplate(r, t, cv2.TM_CCOEFF_NORMED).max()),
                     float(cv2.matchTemplate(r, m, cv2.TM_CCOEFF_NORMED).max()))
    return out


def detect(t, thr, s):
    """Matches of t (and its mirror) on one sample: [(cx, top, score)] in screen pixels."""
    m = np.ascontiguousarray(t[:, ::-1]); c = []
    for tt in (t, m):
        c += peaks(cv2.matchTemplate(s.crop, tt, cv2.TM_CCOEFF_NORMED), thr, "x")
    ox, oy = s.origin
    return [(p.x + ox + t.shape[1] / 2.0, p.y + oy, p.score) for p in merge_close(c, 15)]


def _coverage(scores, thr):
    return float((scores >= thr).mean()) if len(scores) else 0.0


@dataclass
class Proposal:
    template: np.ndarray
    threshold: float
    src: tuple
    train_damaged: float = 0.0
    train_undamaged: float = 0.0
    per_sample: float = 0.0
    on_character: float = 0.0
    feet: int = None
    feet_n: int = 0
    feet_iqr: float = None
    hs: np.ndarray = field(default=None, repr=False)     # training scores (damaged instances)
    ps: np.ndarray = field(default=None, repr=False)     # training scores (undamaged instances)


def _gates(t, thr, samples, idx):
    n = on_char = 0
    for i in idx:
        s = samples[i]
        for cx, top, sc in detect(t, thr, s):
            n += 1
            if abs(cx - s.px) <= BODY_HALF_W and s.pbox[1] - 10 <= top <= s.feet:
                on_char += 1
    return n / max(1, len(idx)), on_char / max(1, n)


def _gate_table(t, samples, idx):
    """Matches at the loosest threshold once: [(score, on_character)] - per-threshold counts are read from it."""
    out = []
    for i in idx:
        s = samples[i]
        for cx, top, sc in detect(t, THRESHOLDS[-1], s):
            out.append((sc, abs(cx - s.px) <= BODY_HALF_W and s.pbox[1] - 10 <= top <= s.feet))
    return out


def _feet(t, thr, samples, inst):
    """Character feet - match top, for matches near each example (searched only around it, not the whole crop)."""
    v = []
    m = np.ascontiguousarray(t[:, ::-1])
    for i, box, cx0 in inst:
        s = samples[i]
        if abs(cx0 - s.px) > 150:
            continue
        x1, y1, x2, y2 = _to_crop(s, (cx0 - NEAR - t.shape[1], box[1] - 30, cx0 + NEAR + t.shape[1], s.feet + 10))
        r = s.crop[y1:y2, x1:x2]
        if r.shape[0] < t.shape[0] or r.shape[1] < t.shape[1]:
            continue
        best = None
        for tt in (t, m):
            sc = cv2.matchTemplate(r, tt, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(sc)
            if mx >= thr and (best is None or mx > best[0]):
                best = (mx, loc)
        if best is not None:
            v.append(s.feet - (best[1][1] + y1 + s.origin[1]))
    if len(v) < 3:
        return None, len(v), None
    q1, q3 = np.percentile(v, [25, 75])
    return int(round(float(np.median(v)))), len(v), float(q3 - q1)


class Calibrator:
    """Holds a recording; proposes patches (best first); validates a chosen group on the held-out part."""

    def __init__(self, samples, user_box=None, progress=lambda f, msg: None):
        self.samples = [s for s in samples if s is not None]
        n = len(self.samples)
        cut = int(n * TRAIN_FRACTION)
        self.train_idx, self.val_idx = list(range(cut)), list(range(cut, n))
        self.hit = hit_instances(self.samples, self.train_idx)
        self.pre = prehit_instances(self.samples, self.train_idx)
        if user_box is not None and n:                    # the user's box on the first sample = an undamaged example
            self.pre = [(0, tuple(user_box), (user_box[0] + user_box[2]) / 2.0)] + self.pre
        self.progress = progress
        self.timing = {}
        self._ranked = None

    def enough(self):
        """(ok, reason): is the recording usable at all?"""
        vh = hit_instances(self.samples, self.val_idx)
        if len(self.samples) < 60:
            return False, "the recording is too short - record about 45 seconds"
        if len(self.hit) < 10 or len(vh) < 5:
            return False, (f"too few hits were seen ({len(self.hit)} + {len(vh)}): fight the monster close to your "
                           f"character during the whole recording")
        return True, ""

    def rank(self):
        """All usable proposals, best combined coverage first (computed once)."""
        if self._ranked is not None:
            return self._ranked
        t0 = time.time()
        rng = np.random.default_rng(0)
        pick = lambda lst, k: [lst[j] for j in sorted(rng.choice(len(lst), size=min(k, len(lst)), replace=False))] if lst else []
        hit = pick(self.hit, 40); pre = pick(self.pre[1:], 39) + self.pre[:1] if self.pre else []
        spread = lambda lst, k: [lst[j] for j in np.linspace(0, len(lst) - 1, min(k, len(lst))).astype(int)] if lst else []
        seeds = self.pre[:1] + spread(self.pre[1:], 3) + spread(self.hit, 4)
        cands = candidates(self.samples, seeds)
        self.progress(0.1, f"{len(cands)} candidate patches")
        s_hit, s_pre = pick(hit, 12), pick(pre, 12)                     # stage 1: small subsample
        pre_w = 0.5 if pre else 0.0
        st1, st1h = [], []
        for k, c in enumerate(cands):
            h = roi_scores(c["t"], self.samples, s_hit); p = roi_scores(c["t"], self.samples, s_pre)
            st1.append((1 - pre_w) * _coverage(h, 0.8) + pre_w * _coverage(p, 0.8) + 0.01 * (h.mean() + (p.mean() if len(p) else 0)))
            st1h.append(_coverage(h, 0.8) + 0.01 * h.mean())
            if k % 300 == 0:
                self.progress(0.1 + 0.4 * k / max(1, len(cands)), "scoring candidates")
        # shortlist: best combined AND best on hit monsters (few undamaged examples make the combined score noisy)
        keep = list(dict.fromkeys(list(np.argsort(-np.array(st1))[:STAGE1_KEEP - 15]) +
                                  list(np.argsort(-np.array(st1h))[:15])))
        self.timing["stage1_s"] = round(time.time() - t0, 1)
        gate_idx = self.train_idx[::max(1, len(self.train_idx) // 12)]   # background check: 12 pictures
        props = []
        for n_, ci in enumerate(keep):                                  # stage 2: full training set
            c = cands[ci]
            hs = roi_scores(c["t"], self.samples, hit); ps = roi_scores(c["t"], self.samples, pre)
            comb, gate = {}, {}
            table = _gate_table(c["t"], self.samples, gate_idx)
            for thr in THRESHOLDS:                                       # strict -> loose; looser only adds matches
                m = [oc for sc, oc in table if sc >= thr]
                per, onc = len(m) / max(1, len(gate_idx)), (sum(m) / len(m) if m else 0.0)
                if per > MAX_PER_SAMPLE or onc > MAX_ON_CHARACTER:
                    break                                                # this and every looser threshold fail
                comb[thr] = (1 - pre_w) * _coverage(hs, thr) + pre_w * _coverage(ps, thr); gate[thr] = (per, onc)
            if not comb:
                continue
            best = max(comb.values())
            thr = max(t for t in comb if comb[t] >= 0.95 * best)        # highest passing threshold keeping coverage
            per, onc = gate[thr]
            props.append(Proposal(c["t"], thr, c["src"], _coverage(hs, thr), _coverage(ps, thr), per, onc, hs=hs, ps=ps))
            if n_ % 20 == 0:
                self.progress(0.5 + 0.45 * n_ / len(keep), "checking the best candidates")
        props.sort(key=lambda p: -((1 - pre_w) * p.train_damaged + pre_w * p.train_undamaged))
        distinct = []                                                   # drop near-identical patches
        for p in props:
            if all(not (p.template.shape == q.template.shape and
                        float(cv2.matchTemplate(p.template, q.template, cv2.TM_CCOEFF_NORMED).max()) > 0.9)
                   for q in distinct):
                distinct.append(p)
        distinct = distinct[:10]
        for p in distinct:
            p.feet, p.feet_n, p.feet_iqr = _feet(p.template, p.threshold, self.samples, hit + pre)
        # proposals that already look doubtful (scattered feet, busy) are shown last, never first
        doubtful = lambda p: p.feet is None or (p.feet_iqr or 0) > 20 or p.per_sample > 6
        distinct.sort(key=lambda p: (doubtful(p), -((1 - pre_w) * p.train_damaged + pre_w * p.train_undamaged)))
        self._ranked = distinct[:8]
        self._hit_used, self._pre_used, self._pre_w = hit, pre, pre_w
        self.timing["rank_s"] = round(time.time() - t0, 1)
        self.progress(1.0, "done")
        return self._ranked

    def next_pose(self, chosen):
        """Best further proposal for the instances the chosen poses miss (None if none adds MIN_GAIN)."""
        props = self.rank()
        if not chosen:
            return props[0] if props else None
        ch = np.zeros(len(self._hit_used), bool); cp = np.zeros(len(self._pre_used), bool)
        for p in chosen:
            ch |= p.hs >= p.threshold; cp |= p.ps >= p.threshold
        best, gain_best = None, MIN_GAIN
        for p in props:
            if any(p is q for q in chosen):
                continue
            g = (1 - self._pre_w) * float(((p.hs >= p.threshold) & ~ch).mean() if len(ch) else 0) + \
                self._pre_w * float(((p.ps >= p.threshold) & ~cp).mean() if len(cp) else 0)
            if g >= gain_best:
                best, gain_best = p, g
        return best

    # -------------------------------------------------------------- validation on the held-out part
    def group_detect(self, chosen, s):
        raw = []
        for p in chosen:
            for cx, top, sc in detect(p.template, p.threshold, s):
                raw.append((cx, top + (p.feet or 0), sc, top, p.template.shape))
        merged = []
        for d in sorted(raw, key=lambda r: -r[2]):
            if all(abs(d[0] - m[0]) > GROUP_MERGE or abs(d[1] - m[1]) > GROUP_MERGE for m in merged):
                merged.append(d)
        return merged, len(raw)

    def validate(self, chosen):
        """Metrics on samples NOT used for choosing (last third of the recording)."""
        vh = hit_instances(self.samples, self.val_idx)
        vp = prehit_instances(self.samples, self.val_idx)
        dets = raw = not_near = 0; dmg = und = 0; ferr = []; ms = []
        cache = {}
        for i in self.val_idx:
            s = self.samples[i]
            t0 = time.perf_counter(); merged, r = self.group_detect(chosen, s); ms.append((time.perf_counter() - t0) * 1000)
            cache[i] = merged
            dets += len(merged); raw += r
            for d in merged:
                if not any(abs(d[0] - b[0]) <= NEAR + 5 for b in s.bars):
                    not_near += 1
                if abs(d[0] - s.px) <= 150 and abs(d[1] - s.feet) <= 60:
                    ferr.append(d[1] - s.feet)
        for i, box, cx in vh:
            dmg += any(abs(d[0] - cx) <= NEAR for d in cache.get(i, []))
        for i, box, cx in vp:
            und += any(abs(d[0] - cx) <= NEAR for d in cache.get(i, []))
        n = max(1, len(self.val_idx))
        return dict(val_samples=len(self.val_idx), damaged=dmg / max(1, len(vh)), damaged_n=len(vh),
                    undamaged=und / max(1, len(vp)) if vp else None, undamaged_n=len(vp),
                    per_sample=dets / n, not_near_bar=not_near / n, duplicates_merged=(raw - dets) / max(1, raw),
                    feet_p90=float(np.percentile(np.abs(ferr), 90)) if len(ferr) >= 5 else None, feet_n=len(ferr),
                    feet_med=float(np.median(ferr)) if len(ferr) >= 5 else None,
                    ms=float(np.median(ms)) if ms else None, _cache=cache)

    def verdict(self, chosen, v):
        """(can_save, problems) - nothing is saved when quality or the feet are uncertain. The limits are set so that
        the known-good HAND-MADE Perion/Ellinia templates pass on the same recordings (they find 56-60 % of hit
        monsters - the hit pose is not matched, live the HP bar covers it - and 0-36 % 'just before the first hit')."""
        problems = []
        if v["damaged_n"] < 5:
            problems.append("too few hits in the check part of the recording - record again and keep fighting")
        elif v["damaged"] < 0.5:
            problems.append(f"it found only {v['damaged']:.0%} of the monsters you hit (needs 50 %)")
        if v["undamaged_n"] < 3:
            problems.append("too few fresh (not yet hit) monsters were seen - hit NEW monsters during the recording")
        if v["per_sample"] > 6:
            problems.append(f"{v['per_sample']:.1f} matches per picture - too many, it probably matches the background")
        for p in chosen:
            if p.feet is None or p.feet_n < 5:
                problems.append("the feet height could not be measured (too few matches next to your character)")
            elif p.feet_iqr is not None and p.feet_iqr > 20:
                problems.append(f"the feet height varies too much ({p.feet_iqr:.0f} px) - fight on flat ground")
        if v["feet_med"] is None:
            problems.append("feet could not be checked (too few matches next to your character)")
        elif abs(v["feet_med"]) > 10:
            problems.append(f"the feet are typically {abs(v['feet_med']):.0f} px off the ground")
        return (not problems), problems

    def screenshots(self, chosen, v, n=12, size=(240, 110)):
        """Representative validation crops (around detections) with the detection boxes drawn."""
        cache = v["_cache"]; picks = [i for i in self.val_idx if cache.get(i)]
        if not picks:
            return []
        sel = [picks[k] for k in np.linspace(0, len(picks) - 1, min(n, len(picks))).astype(int)]
        out = []
        for i in sel:
            s = self.samples[i]; img = s.crop.copy(); ox, oy = s.origin
            for cx, feet, sc, top, shp in cache[i]:
                x1, y1 = int(cx - shp[1] / 2 - ox), int(top - oy)
                cv2.rectangle(img, (x1 - 3, y1 - 3), (x1 + shp[1] + 3, y1 + shp[0] + 3), (0, 0, 255), 2)
                cv2.line(img, (int(cx - ox) - 8, int(feet - oy)), (int(cx - ox) + 8, int(feet - oy)), (255, 0, 255), 2)
            d = cache[i][0]
            cx, cy = int(d[0] - ox), int(d[3] - oy)
            x1, y1 = max(0, cx - size[0] // 2), max(0, cy - size[1] // 2)
            tile = img[y1:y1 + size[1], x1:x1 + size[0]]
            out.append(cv2.copyMakeBorder(tile, 0, size[1] - tile.shape[0], 0, size[0] - tile.shape[1],
                                          cv2.BORDER_CONSTANT, value=(40, 40, 40)))
        return out


def mirrored_template(t):
    """The other facing (all hand-made Perion templates: right == mirror of left, match 1.000)."""
    return np.ascontiguousarray(t[:, ::-1])
