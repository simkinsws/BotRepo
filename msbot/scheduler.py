"""Recognition scheduler for the UNKNOWN MAP profile and (Cosmic lab, D46 option B) the library fallback on known maps.

Every monster search covers the looks seen recently (active) plus K looks taken in turn from the rest of the library.
A look is a monster group (several poses) or a single entry. A look that is on screen is therefore found within about
(number of looks / K) searches, and every search stays small. Deterministic; no learning."""
from dataclasses import replace

K = 3                 # rotating looks per search (Phase 1: K = 3 keeps scans under ~120 ms up to 100 species)
ACTIVE_S = 3.0        # a look stays active this long after it was last detected


def look_of(m):
    return m.group or m.name


class LookScheduler:
    def __init__(self, k=K, active_s=ACTIVE_S):
        self.k, self.active_s = k, active_s
        self._last_seen = {}          # look -> time last detected
        self._next = 0                # rotation position

    def reset(self):
        self._last_seen.clear(); self._next = 0

    def select(self, profile, now, always=()):
        """The profile restricted to the active looks + the next K looks of the rotation (same templates dict).
        always: looks searched every time and never part of the rotation (a known map's own pack, D46 option B)."""
        looks = []
        for m in profile.monsters:
            if m.enabled and look_of(m) not in looks:
                looks.append(look_of(m))
        always = set(always) & set(looks)
        active = {lk for lk, t in self._last_seen.items() if now - t <= self.active_s and lk in looks} | always
        rest = [lk for lk in looks if lk not in active]
        chosen = set(active)
        if rest:
            start = self._next % len(rest)
            chosen |= {rest[(start + i) % len(rest)] for i in range(min(self.k, len(rest)))}
            self._next = start + min(self.k, len(rest))
        return replace(profile, monsters=tuple(m for m in profile.monsters if look_of(m) in chosen))

    def seen(self, monsters, now):
        """Detections of a search (names are look names after group merging)."""
        for o in monsters:
            self._last_seen[o.name] = now
