# MapleStory Classic World Farming Bot — Master Plan

Standalone Windows desktop bot. Classic computer vision (OpenCV template matching and colour analysis), no ML.
Built incrementally: each phase must be stable and tested before the next one starts.

## Long-term capabilities (in order)

| Phase | Scope | Status |
|---|---|---|
| 1 | **Recognition foundation:** client capture at 1366×768, character and monster templates, minimap and player marker, HP/MP %, calibration UI, profiles, structured observations, logs and diagnostics, tests | **LOCKED 2026-11-21** (live validation: live_runs/20261121-204904) |
| 2 | Single-platform farming loop: planner (APPROACH/ATTACK/WAIT/PAUSED), Windows input engine with foreground check, key release and latched E-stop | **Gate A passed** (replay of 896 frames); **Gate B COMPLETE** (live 2026-11-22 09:28, edges 43.5 (y 59.5) .. 74.5 (y 66.5): turned 3 px before the left edge (46.5) and 2 px before the right edge (72.5), stayed inside after the slide; slopes y 59.5-66.5 with no false stop (also 09:24 run); no walking on cached scans near an edge; F12 latched the stop and released keys); **Gate C COMPLETE** (2026-11-22, approved by the user after supervised live runs 11:41 and 11:47: full loop detect -> approach -> face -> attack -> reassess -> next monster; continuous bursts ~0.65 s on one target (16 in 11 s); stumps on both sides handled with one turn tap per side switch; HP-bar evidence while the template misses the monster being fought; F12, HP stop, edges and fall detection active. Fixes along the way: HP-bar height 80 px, monster search band (frame 169 -> 23 ms), blink tracking, front-first targeting, knockback hops no longer read as falls; 168 tests). Known limits: no potions (runs end at HP < 30%), fall-check hop fix verified on recorded data only |
| 3 | Input engine: key mapping, pulses and bursts, foreground check, release all keys on stop or error, global emergency-stop hotkey, staged modes (recognition-only → movement-only → full) | not started |
| 4 | HP/MP potions (threshold and cooldown), up to 5 timed buffs, pickup interval | not started |
| 5 | Custom routes: nodes, platforms, edges with walk, jump, drop, climb, teleport; JSON import/export | not started |
| 6 | Runtime safety and recovery: stale-observation guards, stuck detection, death and map-change detection, lie-detector/alert stop with sound, session logs | not started |

## Non-negotiable rules (all phases)
- Never invent positions: failed or ambiguous recognition yields `None` plus a status code.
- Fresh and cached data are always labelled (frame id and age).
- Perception never sends input; the decision engine never reads pixels; the input engine is the only code that touches the keyboard.
- No keyboard or mouse automation before Phase 3, and only behind explicit staged modes and an emergency stop.
- Every calibration value is user-visible and persisted locally (JSON plus PNG templates).
- Passing tests ≠ real-game accuracy: every phase lists verified vs unverified behaviour.

## Known lessons from the researched commercial bot
- Template matching needs both facings, a stable distinctive region and recapture after outfit, resolution, client or OS changes.
- Attack range is in screen pixels per class; ranges that are too large target other platforms.
- Patrol endpoints must sit inside platform edges (detection interval and momentum cause overshoot).
- The minimap marker needs an exactly-one rule; colour ranges are per server.
- HP/MP read from bar fill (rightmost valid column), not text; 0% usually means a misaligned region.
- Changes apply on restart of a run; the log is the first source of truth.

Using automation may break the game's rules; the user accepts that risk.

## Generic maps (2026-11-22, after Gate C)
One profile per map. Per-map values are no longer Perion constants:
- map scale (screen px per minimap px): measured automatically while walking (ground phase correlation vs marker);
  Perion = 16.0 (two independent methods; the earlier hand value 9.5 was wrong and affected the beyond-edge check
  and the on-screen edge lines)
- HP-bar height: learned per monster type from bar/template pairs (Perion dark stump 80 px)
- monster search band: derived from the tallest calibrated monster
- New profile copies the character, HP/MP, minimap and attack settings; monsters, edges, scale, bar heights are per map
- Farming tab "Map setup" row = per-map checklist. 176 tests.
Not yet verified on a second map.
- Quick monster setup: one drag per monster type (mirror, feet from the character's ground = median of live frames, background check, live found-rate). One-click auto patch rejected: 22% recall on recorded frames. 180 tests.
- Monster Wizard MVP (semi-automatic fight-to-calibrate): box + 45 s fight + user confirms screenshots from the held-out part; grouping of poses (MonsterConfig.group). Slimes: saveable, 86-88 % of hit slimes on unseen data; stumps: refused -> Quick Setup. 192 tests. Not yet used live by the user.
