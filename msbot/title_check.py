"""Display-only map-title confirmation for the lab geometry layer (D49; findings F1/F2, 2026-11-27).

NOT used by the map guard, the vision engine, movement, S1, D47 or any other safety decision: those keep
maplib.identify unchanged. Since map-architecture step 2 (2026-11-28) the start-up identity in maps_app (which map to
open; Practice-only rules unchanged) also uses observe/decide. This module only decides whether the geometry overlay may be drawn, and it is deliberately stricter:

  F1 - full brightness: the template match (TM_CCOEFF_NORMED) ignores brightness, so a dimmed title during a fade or a
       loading screen still scores 0.96-1.00, while maplib's white-pixel rules silently stop working below TITLE_WHITE.
       The screen pixels under the template's letter pixels must therefore reach TITLE_WHITE; otherwise the
       observation is UNRELIABLE (screen transition) and nothing is identified.
  F2 - all letters present: maplib rejects a screen title that CONTINUES past the template ("... Ground II" vs the
       "... Ground I" template). The reverse - a template with letters the screen does not show - is checked here:
       every letter column of the template must show >= TITLE_MIN_PX white pixels on screen.
  Confirmation: an identity is VERIFIED only after the same unique title passed on 2 consecutive checks (CHECK_S
       apart); the first check that does not confirm it drops it at once (the caller hides the geometry).

Existing thresholds only (TITLE_MIN, TITLE_WHITE, TITLE_MIN_PX). No OCR, no models."""
import logging
import time
from dataclasses import dataclass

import cv2

from . import maplib as M

log = logging.getLogger("msbot.title_check")
TIMINGS_MAX = 600             # check timings kept (measurement only; F-13 completion: bounded memory)
CHECK_S = 0.5                 # time between title checks (detection delay); every check can drop the identity
CONFIRMATIONS = 2             # consecutive agreeing checks needed before an identity is VERIFIED


@dataclass(frozen=True)
class TitleObs:
    id: str
    score: float
    peak: int = 0             # brightest screen pixel (min over B, G, R) under the template's letter pixels
    missing: int = 0          # template letter columns without white text on screen (F2)
    continues: bool = False   # maplib rule: the screen title continues past the template

    @property
    def matches(self):
        return self.score >= M.TITLE_MIN

    @property
    def bright(self):
        return self.peak >= M.TITLE_WHITE


BAND_UP, BAND_LEFT, BAND_RIGHT = 48, 24, 460     # title band around the located minimap's header (px)


def title_roi(rect, frame_shape=None):
    """The part of maplib.TITLE_ROI above / around the located minimap rect (x1, y1, x2, y2): where its title is.
    A ~50 px high band instead of the whole 430x420 search area (cost ~1/8)."""
    x1, y1 = int(rect[0]), int(rect[1]); X1, Y1, X2, Y2 = M.TITLE_ROI
    H, W = (frame_shape[:2] if frame_shape is not None else (Y2, X2))
    return (max(X1, x1 - BAND_LEFT), max(Y1, y1 - BAND_UP), min(X2, W, x1 + BAND_RIGHT), min(Y2, H, y1 + 4))


def observe(frame, titles, roi=M.TITLE_ROI):
    """[TitleObs] for titles = [(id, template image)], searched in roi like maplib.identify."""
    x1, y1, x2, y2 = roi
    area = frame[y1:min(y2, frame.shape[0]), x1:min(x2, frame.shape[1]), :3]
    out = []
    for mid, t in titles:
        if t is None or area.shape[0] < t.shape[0] or area.shape[1] < t.shape[1]:
            out.append(TitleObs(mid, 0.0)); continue
        _, mx, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
        h, w = t.shape[:2]
        scr = area[y:y + h, x:x + w]
        ink = t.min(axis=2) >= M.TITLE_WHITE
        peak = int(scr.min(axis=2)[ink].max()) if ink.any() else 0
        tc, sc = M._white_cols(t), M._white_cols(scr)
        missing = sum(1 for i in range(len(tc)) if M.TITLE_MIN_PX <= tc[i] < h - 1 and sc[i] < M.TITLE_MIN_PX)
        cont = bool(mx >= M.TITLE_MIN and M._title_continues(area, x, y, t))
        out.append(TitleObs(mid, float(mx), peak, missing, cont))
    return out


def decide(obs):
    """(status, map id or None, reason). status: MATCH | UNRELIABLE | AMBIGUOUS | NONE (one observation)."""
    matched = [o for o in obs if o.matches]
    if not matched:
        best = max((o.score for o in obs), default=0.0)
        return "NONE", None, f"no map title >= {M.TITLE_MIN} (best {best:.2f})"
    dim = [o for o in matched if not o.bright]
    if dim:
        return "UNRELIABLE", None, f"title dimmed (peak {max(o.peak for o in dim)} < {M.TITLE_WHITE}): screen transition"
    ok = [o for o in matched if not o.continues and o.missing == 0]
    if len(ok) == 1:
        return "MATCH", ok[0].id, f"title {ok[0].score:.2f}"
    if len(ok) > 1:
        return "AMBIGUOUS", None, "titles " + ", ".join(f"{o.id} {o.score:.2f}" for o in ok) + " all match"
    o = max(matched, key=lambda o: o.score)
    why = "continues on screen" if o.continues else f"{o.missing} letter columns missing on screen"
    return "NONE", None, f"title {o.id} {o.score:.2f} rejected: {why}"


@dataclass(frozen=True)
class TitleState:
    status: str = "NONE"      # VERIFIED | PENDING | UNRELIABLE | AMBIGUOUS | NONE
    map_id: str = None        # set only when VERIFIED (or the candidate while PENDING)
    reason: str = "not checked yet"

    @property
    def verified(self):
        return self.status == "VERIFIED"


class TitleConfirmer:
    """Two-check confirmation with immediate drop. update() checks at most every CHECK_S; between checks the last
    state holds (that is the detection delay). A failing check returns a non-VERIFIED state immediately."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.state = TitleState(); self._cand = None; self._n = 0; self._checked = -1e9
        self.timings_ms = []          # bounded to TIMINGS_MAX: the check now runs for the whole session (F-13)

    def reset(self, reason="reset"):
        self._cand = None; self._n = 0; self._checked = -1e9; self._set(TitleState(reason=reason))

    def update(self, frame, titles, rect=None):
        """rect: the located minimap (x1, y1, x2, y2) -> only its title band is searched; None -> whole TITLE_ROI."""
        if frame is None:
            self.reset("no frame"); return self.state
        now = self.clock()
        if now - self._checked < CHECK_S:
            return self.state
        self._checked = now
        roi = M.TITLE_ROI if rect is None else title_roi(rect, frame.shape)
        t0 = time.perf_counter(); status, mid, reason = decide(observe(frame, titles, roi))
        self.timings_ms.append((time.perf_counter() - t0) * 1000)
        if len(self.timings_ms) > TIMINGS_MAX:
            del self.timings_ms[:-TIMINGS_MAX]
        if status != "MATCH":
            self._cand = None; self._n = 0; self._set(TitleState(status, None, reason)); return self.state
        self._n = self._n + 1 if mid == self._cand else 1; self._cand = mid
        if self._n >= CONFIRMATIONS:
            self._set(TitleState("VERIFIED", mid, f"{reason}, confirmed {self._n}x"))
        else:
            self._set(TitleState("PENDING", mid, f"{reason}, check {self._n}/{CONFIRMATIONS}"))
        return self.state

    def _set(self, st):
        if (st.status, st.map_id) != (self.state.status, self.state.map_id):
            log.info("map title (display): %s %s - %s", st.status, st.map_id or "", st.reason)
        self.state = st
