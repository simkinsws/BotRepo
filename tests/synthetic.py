"""Deterministic synthetic 1366x768 game-like frames for unit tests (no real game needed).

These prove the ALGORITHMS behave as specified (thresholds, ambiguity, cache labelling, ...). They do NOT prove
real-game accuracy: real sprites animate, blend with effects and are compressed differently."""
from dataclasses import replace

import cv2
import numpy as np

from msbot.config import (CharacterConfig, MinimapConfig, MonsterConfig, Profile, VitalsConfig, character_key,
                          monster_key)

W, H = 1366, 768
MAP_RECT = (12, 72, 214, 212)          # inner minimap content rect
HP_RECT = (500, 748, 606, 758)
MP_RECT = (610, 748, 716, 758)
YELLOW = (0, 230, 255)                 # BGR


def background(seed=0):
    rng = np.random.default_rng(seed)
    small = rng.integers(40, 230, (24, 43, 3), dtype=np.uint8)
    bg = cv2.resize(small, (W, H), interpolation=cv2.INTER_CUBIC)
    noise = rng.integers(-12, 12, (H, W, 3))
    return np.clip(bg.astype(np.int32) + noise, 0, 255).astype(np.uint8)


def sprite(seed, w, h):
    """A distinctive textured sprite (blocky random pattern with a dark outline)."""
    rng = np.random.default_rng(1000 + seed)
    s = cv2.resize(rng.integers(0, 255, (max(2, h // 3), max(2, w // 3), 3), dtype=np.uint8), (w, h),
                   interpolation=cv2.INTER_NEAREST)
    cv2.rectangle(s, (0, 0), (w - 1, h - 1), (20, 20, 20), 1)
    return s


CHAR = sprite(1, 40, 64)               # character facing LEFT; facing right = mirrored
MONSTERS = {"snail": sprite(2, 36, 30), "mushroom": sprite(3, 34, 38)}
HEAD = (12, 2, 27, 17)                 # head template region inside CHAR (15x15)
MON_PART = (13, 4, 23, 14)             # 10x10 template region inside each monster sprite
CHAR_FEET = 64 - HEAD[1]               # head-template top -> feet
MON_FEET = {k: v.shape[0] - MON_PART[1] for k, v in MONSTERS.items()}


def paste(frame, img, x, y, facing="left"):
    if facing == "right":
        img = img[:, ::-1]
    frame[y:y + img.shape[0], x:x + img.shape[1]] = img


def head_template(facing):
    s = CHAR if facing == "left" else CHAR[:, ::-1]
    x1, y1, x2, y2 = HEAD
    if facing == "right":                         # the same body region, mirrored
        x1, x2 = CHAR.shape[1] - x2, CHAR.shape[1] - x1
    return s[y1:y2, x1:x2].copy()


def monster_template(name, facing):
    s = MONSTERS[name] if facing == "left" else MONSTERS[name][:, ::-1]
    x1, y1, x2, y2 = MON_PART
    if facing == "right":
        x1, x2 = s.shape[1] - x2, s.shape[1] - x1
    return s[y1:y2, x1:x2].copy()


def draw_minimap(frame, marker=(60, 90), extra_markers=()):
    cv2.rectangle(frame, (4, 4), (224, 224), (205, 190, 160), -1)          # outer window
    cv2.rectangle(frame, (4, 4), (224, 224), (120, 110, 90), 1)
    cv2.putText(frame, "MINI MAP", (10, 20), cv2.FONT_HERSHEY_PLAIN, 0.9, (40, 40, 40), 1)
    x1, y1, x2, y2 = MAP_RECT
    cv2.rectangle(frame, (x1, y1), (x2 - 1, y2 - 1), (80, 30, 20), -1)    # navy map area
    cv2.rectangle(frame, (x1, y1), (x2 - 1, y2 - 1), (235, 235, 235), 1)  # light border
    cv2.rectangle(frame, (x1 + 10, y1 + 100), (x2 - 30, y1 + 110), (170, 170, 170), -1)   # a platform
    for m in ((marker,) if marker else ()) + tuple(extra_markers):
        cv2.circle(frame, (x1 + m[0], y1 + m[1]), 2, YELLOW, -1)


def draw_bars(frame, hp=100.0, mp=100.0):
    for rect, pct, col in ((HP_RECT, hp, (30, 20, 210)), (MP_RECT, mp, (220, 140, 30))):
        x1, y1, x2, y2 = rect
        cv2.rectangle(frame, (x1, y1), (x2 - 1, y2 - 1), (55, 55, 55), -1)
        fill = int(round((x2 - x1) * pct / 100.0))
        if fill > 0:
            cv2.rectangle(frame, (x1, y1), (x1 + fill - 1, y2 - 1), col, -1)


def scene(char=(640, 400, "left"), monsters=(("snail", 900, 430, "left"),), seed=0, marker=(60, 90), hp=100.0,
          mp=100.0, extra_markers=()):
    f = background(seed)
    for name, x, y, facing in monsters:
        paste(f, MONSTERS[name], x, y, facing)
    if char:
        paste(f, CHAR, char[0], char[1], char[2])
    draw_minimap(f, marker, extra_markers)
    draw_bars(f, hp, mp)
    return f


def profile(**over):
    p = Profile(name="test", character=CharacterConfig(feet_offset=CHAR_FEET),
                monsters=tuple(MonsterConfig(n, feet_offset=MON_FEET[n]) for n in MONSTERS),
                minimap=MinimapConfig(), vitals=VitalsConfig(hp_rect=HP_RECT, mp_rect=MP_RECT))
    for f in ("left", "right"):
        p = p.with_template(character_key(f), head_template(f))
        for n in MONSTERS:
            p = p.with_template(monster_key(n, f), monster_template(n, f))
    return replace(p, **over) if over else p


def expected_player(char):
    x, y, facing = char
    hx1 = HEAD[0] if facing == "left" else CHAR.shape[1] - HEAD[2]
    return x + hx1 + (HEAD[2] - HEAD[0]) / 2, y + HEAD[1] + CHAR_FEET
