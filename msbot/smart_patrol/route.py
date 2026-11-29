"""Copy of MAPLE_BOT_CONTEXT/sim_proto/route.py (accepted simulation step 1)."""
"""Deterministic route follower (step 1 of the hybrid design: the planner layer, no observations used).

plan(world, start_platform, goal_platform) -> [(platform, rope), ...] via BFS over verified rope links (fewest ropes;
ties broken by ids -> deterministic). Follower: walk to the rope's x, climb to the other end, repeat; at the goal
walk to a goal x. Patrol: visit every platform of the start's verified region in id order, end to end."""
from collections import deque


def plan(world, start, goal):
    """list of (rope id, next platform) from start to goal, or None if goal is not reachable via verified links."""
    prev = {start: None}; q = deque([start])
    while q:
        p = q.popleft()
        if p == goal:
            break
        for nxt, rope in sorted(world.adj.get(p, ())):
            if nxt not in prev:
                prev[nxt] = (p, rope); q.append(nxt)
    if goal not in prev:
        return None
    out, p = [], goal
    while prev[p] is not None:
        a, rope = prev[p]; out.append((rope, p)); p = a
    return out[::-1]


class Follower:
    """Yields actions that bring the character to (goal platform, goal x). Deterministic."""

    def __init__(self, world, state, goal, goal_x):
        self.w = world; self.goal, self.goal_x = goal, goal_x
        start = state.platform if state.platform is not None else None
        self.legs = plan(world, start, goal) if start is not None else []
        self.done = self.legs is None                                   # unreachable: nothing to do

    def action(self, s):
        if self.done:
            return "IDLE"
        if s.rope is not None:                                         # on a rope: continue to the leg's platform
            r = self.w.links[s.rope]
            return "CLIMB_UP" if self.legs and self.legs[0][1] == r["top_platform"] else "CLIMB_DOWN"
        if self.legs and s.platform == self.legs[0][1]:
            self.legs.pop(0)                                           # leg finished
        if self.legs:
            rope, nxt = self.legs[0]; r = self.w.links[rope]
            if abs(s.x - r["x"]) > 0.5:
                return "WALK_R" if r["x"] > s.x else "WALK_L"
            return "CLIMB_UP" if nxt == r["top_platform"] else "CLIMB_DOWN"
        if abs(s.x - self.goal_x) > 0.5:
            return "WALK_R" if self.goal_x > s.x else "WALK_L"
        self.done = True
        return "IDLE"


def patrol_targets(world, platform):
    """(platform, x) targets: every platform of the verified region, left end then right end, in id order."""
    reg = world.region[platform]
    out = []
    for p in sorted(q for q in world.spans if world.region[q] == reg):
        for a, b in world.spans[p]:
            out += [(p, a), (p, b)]
    return out
