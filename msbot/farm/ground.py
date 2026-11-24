"""Fall detection that follows sloped ground (live 2026-11-22: a fixed platform height stopped on normal downhill
slopes). Pure logic on the minimap marker (x, y), y growing DOWNWARD.

Measured in our recordings (live_runs/*): walking down a slope moves the marker at most ~0.8 minimap px down per px
sideways (0.33 .. 0.8); dropping off a ledge is near-vertical (8 .. 24 px down per px sideways). So:

  anchor = the last point known to be on the ground.
  The marker may sit BELOW the anchor only by  slope_max * |x - anchor x| + fall_tol_px.  More than that = a fall
  (or something we cannot explain) -> the caller stops. Never guessed in the other direction.
  The anchor follows the ground: level or uphill/downhill movement that is consistent with a slope over at least
  slope_step_px sideways moves it; a rise with little sideways movement (a hop from knockback) does not, so the
  landing is not mistaken for a fall.
"""


class GroundTracker:
    def __init__(self, slope_max=1.0, fall_tol_px=2.0, slope_step_px=3.0, settle_s=0.3):
        self.slope_max, self.tol, self.step, self.settle_s = slope_max, fall_tol_px, slope_step_px, settle_s
        self.anchor = None; self._pend = None

    def reset(self):
        self.anchor = None; self._pend = None

    def update(self, x, y, walking=True, t=None):
        """Returns None when (x, y) is consistent with walking on connected ground, else a reason string (a fall).
        walking=False (attacking, knocked back): a HIGHER position becomes the ground only after the marker stayed
        there settle_s (live 11:47:37: knockback hops moved the reference up mid-air, the landing looked like a fall)."""
        if self.anchor is None:
            self.anchor = (x, y); return None
        ax, ay = self.anchor
        dx = abs(x - ax)
        if y > ay:                                             # below the anchor
            drop = y - ay
            if drop > self.slope_max * dx + self.tol:
                return (f"marker dropped {drop:.1f} minimap px over only {dx:.1f} px sideways (slopes measured "
                        f"<= {self.slope_max:.1f} px per px)")
            if dx >= self.step and drop <= self.slope_max * dx:     # a real slope: follow it
                self.anchor = (x, y)
        elif y == ay:                                          # level ground
            self.anchor = (x, y); self._pend = None
        elif walking:
            if dx >= self.step and ay - y <= self.slope_max * dx:  # uphill slope (not a hop): follow it
                self.anchor = (x, y)
        elif t is not None:                                    # above the ground while not walking: hop or landed?
            p = self._pend
            if p is None or p[1] != y or abs(p[0] - x) > 1:
                self._pend = (x, y, t)
            elif t - p[2] >= self.settle_s:                    # stayed at this height: it is standing there
                self.anchor = (x, y); self._pend = None
        return None
