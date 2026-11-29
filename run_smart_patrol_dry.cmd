@echo off
rem SMART PATROL STAGE 1 DRY RUN (Cosmic lab, READ-ONLY): same as run_rb8_validation.cmd plus the Smart Patrol
rem controller on the live stream while R-B8 diagnostics are on. Decisions are only LOGGED to
rem data_lab\smart_patrol_runs\DATE-TIME\decisions.jsonl (+ summary.json); nothing is sent to the game.
set MSBOT_SMART_PATROL_DRY=1
call "%~dp0run_rb8_validation.cmd"
