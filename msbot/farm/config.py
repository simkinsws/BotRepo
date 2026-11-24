"""Farming settings (Phase 2), stored next to the recognition profile as data/profiles/<name>/farm.json.
Kept separate from the locked Phase 1 Profile so recognition settings are never touched by farming."""
import json
import logging
import os
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

log = logging.getLogger("msbot.farm")

MODES = ("off", "dry_run", "movement_only", "attack")   # "attack" = movement + basic attacks (Gate C)
KEY_NAMES = ("left", "right", "ctrl", "alt", "shift", "space", "z", "x", "c", "a", "s", "d")


@dataclass(frozen=True)
class FarmConfig:
    attack_range_px: int = 70          # |monster x - character x| (screen px) at which ATTACK is chosen; per character
    platform_tol_px: int = 20          # |monster feet_y - character feet_y| allowed right next to the character
    slope_per_px: float = 0.35         # + this much height per px of horizontal distance (sloped ground, live)
    max_platform_dy_px: int = 70       # never more than this (live: slope targets up to 64 px; 88 px was a ledge)
    attack_dy_px: int = 40             # ATTACK also needs the monster within this height
    hold_lease_s: float = 0.5          # a held movement key is released unless a new decision renews it
    no_move_s: float = 0.8             # holding this long without visible movement counts as 'no effect'
    left_bound: float = None           # minimap-local x of the left farming boundary (None = no boundary)
    right_bound: float = None
    left_bound_y: float = None         # minimap y where each edge was set = the farming PLATFORM height
    right_bound_y: float = None
    edge_lookahead_px: float = 3.0     # turn/stop this many minimap px BEFORE an edge (live 08:58: ~2-3 px momentum
                                       # after key-up carried the character off the ledge)
    slope_max: float = 1.0             # fall detection (ground.py): slopes measured 0.33-0.8 px down per px sideways,
    fall_tol_px: float = 2.0           # ledge drops 8-24; a drop > slope_max * sideways + fall_tol_px -> latched stop
    slope_step_px: float = 3.0         # sideways distance before the ground reference follows a slope
    max_obs_age_s: float = 0.35        # older than this: no new decision (a running walk is not renewed) ...
    stale_pause_s: float = 0.8         # ... older than this: PAUSED, keys released (live: slow frames ~0.45 s)
    search_delay_s: float = 1.0        # 'no monster' must last this long before SEARCH (hit-animation flicker)
    screen_px_per_minimap_px: float = 16.0  # map scale; MEASURED automatically per map/profile while walking
                                            # (Perion: 16.0; the earlier hand value 9.5 was wrong)
    scale_samples: int = 0                  # walk segments behind the value (0 = default, not measured here)
    move_pulse_s: float = 0.12         # shortest movement pulse (key held this long, then released)
    max_move_pulse_s: float = 0.45     # longest pulse (far targets): smoother walking, still re-decided after it
    walk_speed_px_s: float = 125.0     # estimated walking speed used to size pulses (screen px per second)
    min_hp_pct: float = 30.0           # HP below this (when read) -> latched stop (no potions yet)
    attack_burst_s: float = 0.10       # Gate C: attack key held this long per burst
    attack_interval_s: float = 0.6     # at least this long between bursts (basic attack animation)
    turn_tap_s: float = 0.08           # direction tap that turns the character (live 09:53: two 0.04 s taps did not)
    side_commit_s: float = 1.2         # a chosen side (walk / attack direction) is kept this long ...
    switch_margin_px: int = 60         # ... unless a monster on the other side is nearer by more than this
    turn_commit_s: float = 1.2         # no turning straight back within this after a turn tap
                                       # (live forest 13:11-13:12: slimes on both sides -> walk/turn ping-pong)
    turn_after_burst_s: float = 0.9    # no turn tap this soon after a burst: the game ignores direction keys during
                                       # the swing (live forest 13:01:20-22: 3 ignored taps -> latched stop)
    turn_settle_s: float = 0.15        # after a turn tap, facing is judged only on frames captured this much later
                                       # (live 10:27:06/43: the next frame still showed the old facing -> 2nd tap)
    attack_pose_s: float = 1.0         # after a burst the swing pose misreads the facing (recorded frames 289/294):
                                       # for this long the facing is the direction of that burst
    max_turn_attempts: int = 3         # turn taps on one target without the facing changing -> latched stop
    max_bursts_per_target: int = 25    # bursts on one target that never disappears -> latched stop (no effect?)
    min_move_px: float = 0.5           # marker must move at least this far for a pulse to count as accepted
    unconfirmed_limit: int = 3         # this many unconfirmed pulses in a row -> latched stop
    lost_stop_s: float = 3.0           # character missing this long while farming -> latched stop + notify
    engage_hold_s: float = 1.0         # after an ATTACK, a target that vanishes (hit animation) is waited for
    follow_px: int = 40                # ...but a monster this far beyond attack reach is followed, not waited for
                                       # (24 Nov recordings: the knocked-back target / the next one right beside)
    key_left: str = "left"
    key_right: str = "right"
    key_attack: str = "ctrl"
    estop_vk: int = 0x7B               # F12 (polled globally)

    def validate(self):
        if self.attack_range_px <= 0 or self.platform_tol_px < 0:
            raise ValueError("attack range must be > 0 and platform tolerance >= 0")
        if not (0.03 <= self.move_pulse_s <= 0.5):
            raise ValueError("movement pulse must be between 0.03 and 0.5 s")
        if not (self.move_pulse_s <= self.max_move_pulse_s <= 0.5):
            raise ValueError("longest pulse must be between the shortest pulse and 0.5 s")
        if self.left_bound is not None and self.right_bound is not None and self.left_bound >= self.right_bound:
            raise ValueError("left boundary must be left of the right boundary")
        if not (0.03 <= self.attack_burst_s <= 0.3):
            raise ValueError("attack burst must be between 0.03 and 0.3 s")
        if self.attack_interval_s < self.attack_burst_s + 0.1:
            raise ValueError("attack interval must be at least the burst + 0.1 s")
        if not (0 <= self.follow_px <= 200):
            raise ValueError("follow distance must be between 0 and 200 px")
        if self.max_bursts_per_target < 1 or self.max_turn_attempts < 1:
            raise ValueError("attack limits must be >= 1")
        if self.key_attack in (self.key_left, self.key_right):
            raise ValueError("the attack key must differ from the movement keys")
        for k in (self.key_left, self.key_right, self.key_attack):
            if k not in KEY_NAMES:
                raise ValueError(f"unsupported key {k!r}; use one of {KEY_NAMES}")
        return self


def load_farm(profile_dir):
    f = Path(profile_dir) / "farm.json"
    if not f.exists():
        return FarmConfig()
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        names = {x.name for x in fields(FarmConfig)}
        return FarmConfig(**{k: v for k, v in d.items() if k in names}).validate()
    except (OSError, ValueError, TypeError) as e:
        log.error("farm.json unreadable (%s); using defaults", e)
        return FarmConfig()


def save_farm(profile_dir, cfg):
    cfg.validate()
    f = Path(profile_dir) / "farm.json"; f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name("farm.json.tmp"); tmp.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    os.replace(tmp, f)
