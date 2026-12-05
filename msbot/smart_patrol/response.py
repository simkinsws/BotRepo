"""Response: what ONE bot action did, judged from the minimap marker in MAP coordinates (marker minus the registration
offset: the minimap scrolls). M1 'start-up readiness' (C:/GIT/MAPLE_BOT_CONTEXT/poc_readiness/
ARCHITECTURE_DECISION_2026-12-04.md section 8 step 3; contract: M1_STARTUP_READINESS_REPORT.md sections 1.2, 1.3, 1.5).

Facts only. A Response never sets a platform, a marker height, a stance, a transition or a verification: its owner
decides what a result may support. 'unknown' is never 'no movement'.

  Response(key, gx, gy, now)   the key ('left' / 'right' / 'down' / 'up') is pressed now, at this map position ('up':
                               M2.1, only the step back's climb back on a known rope)
  feed(gx, gy, valid, now)     EVERY tick, also after the release (once per tick). valid = the owner's validity flag
                               (M1: valid sensing AND a recognized character AND not LOCATED; M2.2: a LOCATED rung's
                               LOCATED ticks are valid, its results tagged by `located`)
  release(now, still=False)    the key is released now: the settle window starts. still = the owner ended the action by
                               its no-movement rule (no response for its whole window)
  located=True (M2.2, at creation; LOCATED rungs of the recovery episode only - default unchanged): judged AT the
                               release (F13: the ladder fits the unchanged 3 s stop). 'none' only if the action ended by
                               the no-movement rule with >= SETTLE_N equal valid readings at its end and the x never
                               moved MOVED_PX (the readings under the key already show the position settled; the marker
                               lag is far below a tick); 'moved' is settled only under the same stillness; else as below
  invalidate(now)              an interruption (stale frame, character missing, another handler took the keys): the
                               result can only be 'unknown'; a key still held counts as released now
  phase                        'acting' | 'settling' | 'done';  result / settled / dx / dy once done

Judged once, at done (settled, or the deadline after the release):
  unknown  any tick of the action or its settle window invalid
  fell     a walk whose net height change is >= FELL_PX
  moved    net change >= MOVED_PX in the key's direction (a walk: x; 'down': y downward; 'up': y upward); `settled`
           says whether an owner may build on it
  none     settled, every tick valid, net change < MOVED_PX in both axes
  unknown  anything else (the deadline expired while the position still changed, or it moved against the key)"""

MOVED_PX = 0.5      # one marker pixel
FELL_PX = 1.5       # = localize.BAND: a walk that changes the height this much fell or was knocked
STILL_PX = 0.25     # 'an unchanged map position': equal quantized readings
SETTLE_N = 3        # consecutive valid readings at an unchanged map position after the release = settled
SETTLE_S = 1.2      # settle deadline after the release. Section 8 said 0.6 s; three readings after a marker lag of
#                     1-2 ticks at the measured tick p95 of 0.21 s (batch_20261204-074140) need about 0.85 s


class Response:
    def __init__(self, key, gx, gy, now, located=False):
        self.key, self.x0, self.y0, self.t0 = key, gx, gy, now
        self.phase, self.valid, self.t_rel, self._now = "acting", True, None, now
        self.last, self.run = (gx, gy), 0                # last valid reading; equal valid readings since the release
        self.result, self.settled, self.dx, self.dy = None, False, 0.0, 0.0
        self.located, self.eq, self.far = located, 1, False   # M2.2: equal valid readings at the end; x ever moved

    def feed(self, gx, gy, valid, now):
        if self.phase == "done" or now == self._now:
            return
        self._now = now
        if not valid or gx is None or gy is None:
            self.valid, self.run, self.eq = False, 0, 0
        else:
            same = abs(gx - self.last[0]) < STILL_PX and abs(gy - self.last[1]) < STILL_PX
            self.last = (gx, gy)
            self.eq, self.far = (self.eq + 1 if same else 1), self.far or abs(gx - self.x0) >= MOVED_PX
            if self.phase == "settling":
                self.run = self.run + 1 if same and self.run else 1
        if self.phase == "settling" and (self.run >= SETTLE_N or now - self.t_rel > SETTLE_S):
            self._judge()

    def release(self, now, still=False):
        if self.phase == "acting":
            self.phase, self.t_rel, self.run = "settling", now, 0
            if self.located:                                  # M2.2: judged now, from the readings under the key
                self.run = SETTLE_N if still and self.eq >= SETTLE_N else 0
                self._judge()

    def invalidate(self, now):
        self.valid = False
        self.release(now)

    def _judge(self):
        self.phase, self.settled = "done", self.run >= SETTLE_N
        self.dx, self.dy = self.last[0] - self.x0, self.last[1] - self.y0
        sign = -1.0 if self.key == "left" else 1.0
        walk = self.key in ("left", "right")
        if not self.valid:
            self.result = "unknown"
        elif walk and abs(self.dy) >= FELL_PX:
            self.result = "fell"
        elif ((walk and self.dx * sign >= MOVED_PX) or (self.key == "down" and self.dy >= MOVED_PX)
              or (self.key == "up" and self.dy <= -MOVED_PX)):
            self.result = "moved"
        elif self.settled and abs(self.dx) < MOVED_PX and abs(self.dy) < MOVED_PX and not (self.located and self.far):
            self.result = "none"
        else:
            self.result = "unknown"
